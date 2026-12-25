"""주 1회 카카오톡 요약: 최근 7일 새 공시를 200자 안의 짧은 글로 미리 만들어 web/data/weekly.json 에 둔다. AI 를 쓰지 않는다.

보내는 일은 Claude 예약 작업이 일요일 아침(뉴질랜드)에 한다 — messages 를 순서대로 그대로 보내기만 하고, 비어 있으면 보내지 않는다.
누가 무엇을 들고 있는지 같은 개인 정보는 여기에 넣지 않는다(보유·관심 종목은 각자의 기기에만 있음).
"""
from __future__ import annotations

from datetime import date, timedelta

from common import CACHE, DATA, load_config, read_json, write_json
from flows import _name

LIMIT = 200     # 카카오톡 나에게 보내기 한 건의 글자 수
DAYS = 7
SEASON = 7      # 13F 마감이 이만큼 남았을 때 한 번 알린다


def size(s: str) -> int:
    """카카오톡이 세는 글자 수 (그림 글자는 2자)."""
    return len(s.encode("utf-16-le")) // 2


def short(name: str) -> str:
    last = name.split()[-1] if name else ""
    return last if len(last) > 1 else name


def usd(v: float) -> str:
    return f"${v / 1e9:.1f}B" if v >= 1e9 else f"${v / 1e6:.0f}M" if v >= 1e6 else f"${v / 1e3:.0f}K"


def events(dashboard: dict, today: date) -> list[dict]:
    """최근 7일 공시를 대가·종목마다 한 줄로. 여러 날 나눠 사고판 Form 4 와 잇따른 지분 신고는 합친다. 큰 일 먼저."""
    since = (today - timedelta(days=DAYS - 1)).isoformat()
    names = {i["id"]: short(i["name"]) for i in dashboard.get("investors", [])}
    trades: dict[tuple, dict] = {}
    stakes: dict[tuple, dict] = {}
    quarter: list[dict] = []
    for t in sorted(dashboard.get("timeline", []), key=lambda t: t.get("date", "")):
        if not since <= t.get("date", "") <= today.isoformat() or t.get("own"):
            continue
        who, form = names.get(t["investor"], t["investor"]), t.get("form", "")
        if form.startswith("13F"):
            quarter.append({"who": who, "date": t["date"]})
            continue
        key = (t["investor"], (t.get("ticker") or t.get("issuer") or "").lower())
        if form.startswith("Form 4"):
            o = trades.setdefault((*key, t.get("signal")), {"who": who, "t": _name(t), "sig": t.get("signal"), "usd": 0.0, "n": 0})
            o["usd"] += t.get("usd") or 0
            o["n"] += 1
        else:
            o = stakes.setdefault(key, {"who": who, "t": _name(t), "from": t.get("prev_pct"), "to": None, "n": 0, "same": True})
            o["n"] += 1
            o["same"], o["left"] = o["same"] and bool(t.get("same_sh")), bool(t.get("left"))
            if t.get("pct") is not None:
                o["to"] = t["pct"]
    out = []
    if quarter:
        who = [q["who"] for q in quarter]
        out.append({"k": 9e18, "x": f"13F 도착 {len(who)}명: {'·'.join(who[:3])}{' 등' if len(who) > 3 else ''}"})
    for o in trades.values():
        verb = {"BUY": "장내 매수", "SELL": "장내 매도"}.get(o["sig"], "거래 신고")
        out.append({"k": 1e6 + o["usd"], "x": f"{o['who']} {o['t']} {verb}" + (f" {usd(o['usd'])}" if o["usd"] else "")})
    for o in stakes.values():
        a, b = o["from"], o["to"]
        if b is None:
            out.append({"k": 0, "x": f"{o['who']} {o['t']} 지분 변동 신고"})
        elif b == 0:
            out.append({"k": 9e5, "x": f"{o['who']} {o['t']} 지분 {'거의 ' if o['left'] else ''}모두 정리" + (f" ({a:g}%→0%)" if a else "")})
        elif a is None:
            out.append({"k": 8e5 + b, "x": f"{o['who']} {o['t']} 지분 {b:g}% 신고"})
        elif o["same"] or abs(b - a) < 0.1:
            out.append({"k": 1 + abs(b - a), "x": f"{o['who']} {o['t']} 지분 {b:g}% (주식 수 그대로)" if o["same"] else f"{o['who']} {o['t']} 지분 {b:g}% 유지"})
        else:
            out.append({"k": 7e5 + abs(b - a), "x": f"{o['who']} {o['t']} 지분 {a:g}%→{b:g}%"})
    return sorted(out, key=lambda o: -o["k"])


def fit(head: str, lines: list[str], tail: str) -> str:
    """머리말 + 들어가는 만큼의 줄 + '외 N건' + 꼬리말. 200자를 넘지 않는다."""
    for n in range(len(lines), -1, -1):
        rest = len(lines) - n
        s = "\n".join([head, *[f"· {x}" for x in lines[:n]], (f"외 {rest}건 " if rest else "") + tail])
        if size(s) <= LIMIT:
            return s
    return ""


def build_weekly(dashboard: dict, strategy: dict, state: dict, today: date, url: str) -> tuple[dict, dict]:
    """(weekly.json 내용, 다음 실행에 넘길 state). state = {"periods": {추천 조합의 분기: 처음 본 날}}"""
    since = today - timedelta(days=DAYS - 1)
    ev = events(dashboard, today)
    msgs = []
    if ev:
        msgs.append(fit(f"🐋 이번 주 대가 공시 {len(ev)}건 ({since.month}/{since.day}~{today.month}/{today.day})", [e["x"] for e in ev], f"{url}#timeline"))
    now = ((strategy.get("bases") or {}).get("follow") or {}).get("now") or {}
    pick, period = (strategy.get("recommend") or {}).get("pick"), now.get("period")
    periods = dict(state.get("periods") or {})
    if period and period not in periods:
        periods[period] = today.isoformat() if periods else "2000-01-01"   # 처음 만들 때 이미 있던 분기는 새 소식이 아니다
    if period and pick and periods[period] >= since.isoformat():
        ch = (now.get("changes") or {}).get(pick) or {}
        row = lambda k: "·".join(r["t"] for r in ch.get(k, [])[:6]) + ("…" if len(ch.get(k, [])) > 6 else "")  # noqa: E731
        lines = [x for x in (f"넣음 {row('in')}" if ch.get("in") else "", f"뺌 {row('out')}" if ch.get("out") else "") if x]
        msgs.append(fit(f"🧭 추천 조합({(strategy.get('labels') or {}).get(pick, pick)})이 새 13F로 바뀌었어요", lines, f"과거 계산 참고용이에요. {url}#follow"))
    se = dashboard.get("season") or {}
    nxt = se.get("next") or {}
    for q in (se, nxt):
        if q.get("deadline") and 1 <= (date.fromisoformat(q["deadline"]) - today).days <= SEASON:
            d = date.fromisoformat(q["deadline"])
            msgs.append(f"📅 이번 주 {d.month}/{d.day}이 13F 마감이에요. 대가들의 지난 분기 보유 종목이 이때 몰려 나옵니다.\n{url}#timeline")
    return ({"generated_at": dashboard.get("generated_at"), "from": since.isoformat(), "to": today.isoformat(), "n": len(ev), "messages": [m for m in msgs if m]},
            {"periods": periods})


def write_weekly(out_dir, dashboard: dict | None = None, today: date | None = None) -> dict:
    cfg = load_config()
    data, state = build_weekly(dashboard or read_json(out_dir / "dashboard.json", {}), read_json(DATA / "strategy.json", {}),
                               read_json(CACHE / "weekly-state.json", {}), today or date.today(), cfg.get("app_url", ""))
    write_json(out_dir / "weekly.json", data)
    if out_dir == DATA:
        write_json(CACHE / "weekly-state.json", state)
    return data


if __name__ == "__main__":
    print("\n---\n".join(write_weekly(DATA)["messages"]) or "보낼 것 없음")
