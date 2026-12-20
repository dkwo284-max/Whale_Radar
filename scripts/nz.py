"""NZ 주식 지표 — scripts/build_nz.py 가 쓰는 순수 함수(네트워크 없음). 테스트: tests/test_nz.py

- 시세: Yahoo Finance 차트 API(v8) 응답. close = 분할 반영 종가.
- 배당: 이벤트 날짜는 배당락일, 금액은 1주당 현금 배당(NZ 세액공제(임퓨테이션) 크레딧 제외).
- 총수익: Yahoo 수정종가(adjclose)는 큰 자본환급 금액이 틀린 경우가 있어(예: 0.13 → 1.3175) 쓰지 않고,
  큰 배당을 배당락 뒤 주가 하락폭으로 검증(check_dividends)한 다음 종가+배당으로 직접 계산(total_return).
"""
from __future__ import annotations

import math
import time
from bisect import bisect_left
from datetime import date, datetime, timedelta, timezone
from statistics import median

from etf import _base_index, period_returns

NZ_PER = ["1d", "30d", "90d", "180d", "ytd", "1y", "3y", "5y"]
_YEARS = {"3y": 3, "5y": 5}

try:  # 배당락일·거래일을 오클랜드 날짜로 (Yahoo 타임스탬프는 장 시작 시각 UTC)
    from zoneinfo import ZoneInfo
    _AKL = ZoneInfo("Pacific/Auckland")
except Exception:  # noqa: BLE001
    _AKL = None


def _day(ts: int, gmtoffset: int = 0) -> str:
    if _AKL is not None:
        return datetime.fromtimestamp(ts, _AKL).date().isoformat()
    return datetime.fromtimestamp(ts + gmtoffset, timezone.utc).date().isoformat()


def parse_chart(js, now: float | None = None) -> dict | None:
    """Yahoo 차트 응답 → {meta, dates, close, adj, vol, divs:[(날짜, 금액)], splits:[(날짜, 배수)]}. 종가가 빈 날은 뺀다.
    splits 배수는 분할·병합 전 가격에 곱해야 할 값(40:1 병합이면 40, 2:1 분할이면 0.5).
    장중에 받으면 마지막 봉이 그날 미완성 값이라, 정규장이 아직 안 끝났으면(meta.currentTradingPeriod) 그날 봉은 뺀다."""
    try:
        r = js["chart"]["result"][0]
    except (KeyError, IndexError, TypeError):
        return None
    meta = r.get("meta") or {}
    off = int(meta.get("gmtoffset") or 0)
    ts = r.get("timestamp") or []
    ind = r.get("indicators") or {}
    q = (ind.get("quote") or [{}])[0] or {}
    closes = q.get("close") or []
    vols = q.get("volume") or []
    adjs = ((ind.get("adjclose") or [{}])[0] or {}).get("adjclose") or []
    dates, close, adj, vol = [], [], [], []
    for k, t in enumerate(ts):
        c = closes[k] if k < len(closes) else None
        if c is None or c != c or c <= 0:
            continue
        a = adjs[k] if k < len(adjs) else None
        d = _day(t, off)
        if dates and dates[-1] == d:  # 같은 날 두 번(장중 마지막 값)이면 뒤 값으로
            dates.pop(); close.pop(); adj.pop(); vol.pop()
        dates.append(d)
        close.append(float(c))
        adj.append(float(a) if a is not None and a == a and a > 0 else float(c))
        v = vols[k] if k < len(vols) else 0
        vol.append(float(v) if v is not None and v == v else 0.0)
    reg = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    try:
        if dates and (time.time() if now is None else now) < reg["end"] and dates[-1] == _day(int(reg["start"]), off):
            dates.pop(); close.pop(); adj.pop(); vol.pop()
    except (KeyError, TypeError, ValueError):
        pass
    divs = []
    for ev in ((r.get("events") or {}).get("dividends") or {}).values():
        try:
            amt = float(ev.get("amount"))
            if amt > 0:
                divs.append((_day(int(ev["date"]), off), amt))
        except (TypeError, ValueError, KeyError):
            continue
    divs.sort()
    splits = []
    for ev in ((r.get("events") or {}).get("splits") or {}).values():
        try:
            num, den = float(ev.get("numerator")), float(ev.get("denominator"))
            if num > 0 and den > 0:
                splits.append((_day(int(ev["date"]), off), den / num))
        except (TypeError, ValueError, KeyError):
            continue
    splits.sort()
    return {"meta": meta, "dates": dates, "close": close, "adj": adj, "vol": vol, "divs": divs, "splits": splits}


def fix_splits(dates: list[str], close: list[float], vol: list[float], divs: list[tuple[str, float]],
               splits: list[tuple[str, float]]) -> tuple[list[float], list[float], list[tuple[str, float]], list[str]]:
    """Yahoo 가 분할·병합을 종가에 반영하지 않은 경우(예: MPG 2026.3 40:1 병합인데 0.04 → 1.56) 이전 시세·배당을 맞춘다.
    배수가 1.5배 넘게 크거나 작고, 분할일 앞뒤 5거래일 안에 하루 동안 그 배수(±25%)만큼 움직인 날이 있을 때만 → (종가, 거래량, 배당, 맞춘 분할일)."""
    close, vol, done = list(close), list(vol), []
    for d, m in splits:
        if not m or abs(math.log(m)) < math.log(1.5):
            continue
        k = bisect_left(dates, d)
        for j in range(max(1, k - 5), min(len(dates), k + 6)):
            if abs(math.log(close[j] / close[j - 1]) - math.log(m)) < math.log(1.25):
                close[:j] = [c * m for c in close[:j]]
                vol[:j] = [v / m for v in vol[:j]]
                divs = [(x, a * m) if x < dates[j] else (x, a) for x, a in divs]
                done.append(d)
                break
    return close, vol, divs, done


# ---------------------------------------------------------------- 배당

def check_dividends(dates: list[str], close: list[float], vol: list[float], divs: list[tuple[str, float]],
                    big: float = 0.08, keep: float = 0.7) -> list[tuple[str, float, bool]]:
    """(배당락일, 금액, 보정 여부). 직전 종가의 8%가 넘는 배당은 배당락 뒤 첫 거래일(거래량 > 0, 거래 정지일은 건너뜀)
    주가 하락폭과 맞춰 본다. 하락폭이 배당의 70%에 못 미치면 Yahoo 금액 오류로 보고 하락폭으로 바꾼다(0 이하면 뺀다)."""
    out = []
    for d, a in divs:
        k = bisect_left(dates, d)
        if 0 < k < len(dates) and a > close[k - 1] * big:
            m = next((j for j in range(k, min(len(dates), k + 10)) if vol[j] > 0), None)
            if m is not None:
                drop = close[k - 1] - close[m]
                if drop < a * keep:
                    if drop > 0:
                        out.append((d, round(drop, 6), True))
                    continue
        out.append((d, a, False))
    return out


def tidy(parsed: dict) -> dict:
    """parse_chart 결과 정리: 반영 안 된 분할·병합을 맞추고(fix_splits → sx 맞춘 분할일), 큰 배당을 주가 하락폭으로 검증
    (check_dividends → divs 는 쓸 금액, fx 는 {보정한 배당락일: Yahoo 원래 금액})."""
    close, vol, divs, sx = fix_splits(parsed["dates"], parsed["close"], parsed["vol"], parsed["divs"], parsed.get("splits") or [])
    raw = dict(divs)
    chk = check_dividends(parsed["dates"], close, vol, divs)
    fixed = {d for d, _, f in chk if f} | {d for d in raw if d not in {x for x, _, _ in chk}}
    return {**parsed, "close": close, "vol": vol, "divs": [(d, a) for d, a, _ in chk],
            "fx": {d: raw[d] for d in sorted(fixed)}, "sx": sx}


def total_return(dates: list[str], close: list[float], divs: list[tuple[str, float]]) -> list[float]:
    """종가 + 배당(배당락일 종가에 재투자) → 총수익 지수(첫 값 = 첫 종가). 거래일이 아닌 배당락일은 다음 거래일에 붙인다."""
    add: dict[int, float] = {}
    for d, a in divs:
        k = bisect_left(dates, d)
        if 0 < k < len(dates):
            add[k] = add.get(k, 0.0) + a
    tr = [close[0]] if close else []
    for k in range(1, len(close)):
        tr.append(tr[-1] * (close[k] + add.get(k, 0.0)) / close[k - 1])
    return tr


def classify_dividends(divs: list[tuple[str, float]]) -> list[tuple[str, float, bool]]:
    """(배당락일, 금액, 특별배당 여부).

    중간·기말 배당 금액이 크게 다른 회사가 많아서(예: 기말이 중간의 2배 넘음) 같은 시기끼리 비교한다:
    1~3년 전후 같은 철(±45일)에 받은 배당의 중앙값보다 2.2배 넘게 크고, 앞뒤 2년 모든 배당의 중앙값보다도
    1.8배 이상 크면 특별배당으로 본다(배당을 한 해 크게 올린 경우를 특별배당으로 잘못 보지 않게).
    같은 철 기록이 없으면 앞뒤 2년 배당 중앙값의 3배를 넘을 때만(배당이 3번 넘게 있을 때).
    """
    ds = sorted((d, a) for d, a in divs if a and a > 0)
    days = [date.fromisoformat(d) for d, _ in ds]
    out = []
    for i, (d, a) in enumerate(ds):
        peers = []
        for j, (_, a2) in enumerate(ds):
            if j == i:
                continue
            gap = abs((days[j] - days[i]).days)
            k = round(gap / 365.25)
            if 1 <= k <= 3 and abs(gap - k * 365.25) <= 45:
                peers.append(a2)
        near = [a2 for j, (_, a2) in enumerate(ds) if j != i and abs((days[j] - days[i]).days) <= 730]
        if peers:
            special = a > median(peers) * 2.2 and (not near or a >= median(near) * 1.8)
        else:
            special = len(near) >= 3 and a > median(near) * 3
        out.append((d, a, special))
    return out


def trailing(reg: list[tuple[str, float]], end: str) -> list[tuple[str, float]]:
    """최근 12개월 정규 배당. 배당락일이 해마다 조금씩 당겨져 같은 배당이 두 번 잡히면(첫째와 마지막이 345일 넘게 떨어짐) 오래된 것부터 뺀다."""
    d_end = date.fromisoformat(end)
    y1 = (d_end - timedelta(days=365)).isoformat()
    xs = sorted((d, a) for d, a in reg if y1 < d <= end)
    while len(xs) >= 2 and (date.fromisoformat(xs[-1][0]) - date.fromisoformat(xs[0][0])).days > 345:
        xs.pop(0)
    return xs


def freq_of(n: int) -> str | None:
    """최근 12개월 정규 배당 횟수 → 주기: 1 연, 2 반기, 3~5 분기, 6번 이상 월."""
    return None if n <= 0 else "a" if n == 1 else "h" if n == 2 else "q" if n <= 5 else "m"


def div_stats(dates: list[str], close: list[float], divs: list[tuple[str, float]], fx: dict | None = None) -> dict | None:
    """배당 지표 (배당 기록이 없으면 None).

    dy  최근 12개월 정규 배당 ÷ 현재가(%) — 특별배당 제외
    dys 최근 12개월 특별배당 ÷ 현재가(%), spx 그 배당 [[날짜, 금액(, "f" 주가 하락폭으로 보정)]]
    fq  주기(m·q·h·a), dn 최근 12개월 정규 배당 횟수
    chg 정규 배당 합계, 그 전 12개월 대비 변화(%) — 2년 기록이 있고, 그 2년 안에 특별·보정 배당이 없을 때(구분이 불확실해서)
    ex  최근 12개월 정규 배당 [[배당락일, 금액]] (배당 달력용)
    ld·lx 최근 정규 배당 금액·배당락일, nx 작년 이맘때를 기준으로 본 앞으로 120일 안 배당락 예상 [[날짜, 금액]]
    """
    if not dates or not close or not divs:
        return None
    cls = classify_dividends(divs)
    d_end = date.fromisoformat(dates[-1])
    end = dates[-1]
    y1 = (d_end - timedelta(days=365)).isoformat()
    y2 = (d_end - timedelta(days=730)).isoformat()
    reg = [(d, a) for d, a, s in cls if not s and d <= end]
    reg12 = trailing(reg, end)
    prev12 = trailing([x for x in reg if x[0] <= y1], y1)
    sp12 = [(d, a) for d, a, s in cls if s and y1 < d <= end]
    px = close[-1]
    out: dict = {"dy": 0.0, "fq": freq_of(len(reg12)), "dn": len(reg12)}
    if reg12:
        out["dy"] = round(sum(a for _, a in reg12) / px * 100, 2)
        out["ex"] = [[d, round(a, 6)] for d, a in reg12]
    if sp12:
        out["dys"] = round(sum(a for _, a in sp12) / px * 100, 2)
        out["spx"] = [[d, round(a, 6), "f"] if d in (fx or {}) else [d, round(a, 6)] for d, a in sp12]
    unsure = any(s or d in (fx or {}) for d, _, s in cls if y2 < d <= end)
    if reg12 and prev12 and not unsure and dates[0] <= y2 and len(prev12) >= len(reg12) - 1:
        a, b = sum(x for _, x in reg12), sum(x for _, x in prev12)
        out["chg"] = round((a / b - 1) * 100, 1) if b > 0 else None
    if reg:
        out["ld"], out["lx"] = round(reg[-1][1], 6), reg[-1][0]
    nx = []
    for d, a in reg:
        dd = date.fromisoformat(d)
        guess = dd + timedelta(days=364)
        # 올해 같은 철 배당이 이미 나왔으면(예상일 60일 전 안쪽) 예상하지 않음
        if d_end < guess <= d_end + timedelta(days=120) and not any(x > (guess - timedelta(days=60)).isoformat() for x, _ in reg):
            nx.append([guess.isoformat(), round(a, 6)])
    if nx and out["fq"]:
        out["nx"] = nx[:2]
    return {k: v for k, v in out.items() if v is not None}


# ---------------------------------------------------------------- 수익률·위험

def returns(dates: list[str], series: list[float]) -> list[float | None]:
    """NZ_PER 기간 수익률(%) — 1일~1년은 etf.period_returns, 3년·5년은 누적."""
    base = period_returns(dates, series)
    out = {p: base.get(p) for p in NZ_PER if p in base}
    if len(dates) >= 2:
        d_end = date.fromisoformat(dates[-1])
        last = series[-1]
        for p, n in _YEARS.items():
            target = (d_end - timedelta(days=round(365.25 * n))).isoformat()
            out[p] = None
            if dates[0] <= target and last > 0:
                i = _base_index(dates, len(dates) - 1, target)
                if i is not None and series[i] > 0:
                    out[p] = round((last / series[i] - 1) * 100, 2)
    return [out.get(p) for p in NZ_PER]


def turnover(close: list[float], vol: list[float], n: int = 60) -> float:
    """최근 n 거래일 평균 거래대금(NZ$)."""
    pairs = [(c, v) for c, v in zip(close[-n:], vol[-n:]) if c and v]
    return sum(c * v for c, v in pairs) / len(pairs) if pairs else 0.0


def window(dates: list[str], close: list[float], days: int = 365) -> list[float]:
    if not dates:
        return []
    since = (date.fromisoformat(dates[-1]) - timedelta(days=days)).isoformat()
    return [c for d, c in zip(dates, close) if d > since]


def max_drawdown(xs: list[float]) -> float | None:
    """고점 대비 가장 크게 떨어진 폭(%, 음수)."""
    if len(xs) < 2:
        return None
    peak, worst = xs[0], 0.0
    for x in xs:
        peak = max(peak, x)
        worst = min(worst, x / peak - 1)
    return round(worst * 100, 1)


def spike(close: list[float], limit: float = 0.6) -> bool:
    """하루 60% 넘게 움직였다가 사흘 안에 대부분 되돌아오면 시세 오류로 본다(실제 급등락은 그대로 둠)."""
    for i in range(1, len(close)):
        a, b = close[i - 1], close[i]
        if not a or not b or abs(b / a - 1) <= limit:
            continue
        for j in range(i + 1, min(len(close), i + 4)):
            if close[j] and abs(close[j] / a - 1) < 0.15:
                return True
    return False


def spark(close: list[float], n: int = 60) -> list[int]:
    """최근 n 거래일 종가를 첫 값=1000 인 정수로."""
    xs = [c for c in close[-n:] if c]
    if len(xs) < 2:
        return []
    return [round(c / xs[0] * 1000) for c in xs]


def weekly_prices(dates: list[str], close: list[float], weeks: int = 262) -> dict:
    """마지막 날부터 7일 간격으로 거슬러 올라간 주간 종가(실제 가격, 오래된 → 최신)."""
    if not dates:
        return {"end": None, "v": []}
    end = len(dates) - 1
    d_end = date.fromisoformat(dates[end])
    vals = []
    for k in range(weeks):
        target = (d_end - timedelta(days=7 * k)).isoformat()
        if dates[0] > target:
            break
        vals.append(close[_base_index(dates, end, target)])
    vals.reverse()
    return {"end": dates[end], "v": [round(v, 4 if v < 10 else 2) for v in vals]}


def clean_name(name: str) -> str:
    """'Fisher & Paykel Healthcare Corporation Limited' → 'Fisher & Paykel Healthcare'."""
    n = (name or "").split(",")[0].strip()
    for suf in (" Corporation Limited", " Group Holdings Limited", " Holdings Limited", " Group Limited", " Limited", " Ltd", " Corporation"):
        if n.endswith(suf):
            n = n[: -len(suf)]
            break
    return n.strip().rstrip(",")


def make_nz_row(item: dict, parsed: dict, kind: str = "s") -> dict | None:
    """item: nz.yaml 한 줄 {t, s, d, e, ...}, parsed: parse_chart 결과. kind: s 주식, e ETF, i 투자회사."""
    ds, cl, vol = parsed["dates"], parsed["close"], parsed["vol"]
    if len(ds) < 20:
        return None
    meta = parsed.get("meta") or {}
    divs = parsed.get("divs") or []
    y1 = window(ds, cl)
    px = returns(ds, cl)
    row = {
        "t": item["t"], "y": item["t"] + ".NZ", "n": clean_name(meta.get("longName") or meta.get("shortName") or item["t"]),
        "k": kind, "s": item.get("s", ""), "ds": item.get("d", ""), "ds_en": item.get("e", ""),
        "p": round(cl[-1], 4), "d": ds[-1],
        "r": returns(ds, total_return(ds, cl, divs)),   # 총수익(배당 재투자, tidy 로 정리한 배당)
        "pr": [px[NZ_PER.index("1y")], px[NZ_PER.index("5y")]],   # 주가만(배당 빼고)
        "tv": round(turnover(cl, vol)),
        "sp": spark(cl),
        "hi": round(max(y1), 4) if y1 else None, "lo": round(min(y1), 4) if y1 else None,
        "mdd": max_drawdown(y1),
        "since": ds[0],
    }
    dv = div_stats(ds, cl, divs, parsed.get("fx"))
    if dv:
        row["dv"] = dv
    if spike(cl[-260:]):
        row["gl"] = True
    return row
