"""마켓 레이더 · NZ 주식 → web/data/nz.json (목록·지표), web/data/nz-series.json (종목 상세 5년 주간 시세·배당)

    python scripts/build_nz.py            # 전체 (설정: nz.yaml)
    python scripts/build_nz.py --no-info  # 회사 정보(시가총액·PER·배당성향) 없이

데이터
- 시세·배당: Yahoo Finance 차트 API(v8, 키 불필요). 배당은 배당락일 기준 1주당 현금 배당(세액공제 크레딧 제외).
- 회사 정보: yfinance(GitHub Actions 에서만 됨) → cache/nz_info.json 에 14일 보관, 한 번에 30종목까지 새로 받음.
AI 는 쓰지 않습니다. 받은 종목이 nz.yaml 의 min_rows 보다 적으면 지난 파일을 그대로 둡니다.
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import date, datetime, timedelta, timezone

import httpx
import yaml

from common import CACHE, DATA, ROOT, log, read_json, write_json
from nz import NZ_PER, classify_dividends, make_nz_row, parse_chart, returns, spark, tidy, weekly_prices

HOSTS = ["https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"]
UA = "Mozilla/5.0 (compatible; MarketRadar/1.0; +https://github.com/dkwo284-max/Whale_Radar)"
INFO_DAYS = 14
INFO_BUDGET = 30


def load_cfg() -> dict:
    return yaml.safe_load((ROOT / "nz.yaml").read_text(encoding="utf-8"))


def fetch_chart(client: httpx.Client, sym: str, rng: str = "6y") -> dict | None:
    for attempt in range(4):
        host = HOSTS[attempt % len(HOSTS)]
        url = f"{host}/v8/finance/chart/{sym}?range={rng}&interval=1d&events=div%7Csplit&includeAdjustedClose=true"
        try:
            r = client.get(url)
            if r.status_code == 200:
                return parse_chart(r.json())
            if r.status_code == 404:
                return None
            log.warning("chart %s: HTTP %s", sym, r.status_code)
        except Exception as e:  # noqa: BLE001
            log.warning("chart %s: %s", sym, e)
        time.sleep(2 * (attempt + 1))
    return None


def fetch_info(sym: str) -> dict | None:
    """시가총액·PER·배당성향·업종·직원 수·누리집·회사 소개(영문). 실패하면 None."""
    try:
        import yfinance as yf
        i = yf.Ticker(sym).info or {}
    except Exception as e:  # noqa: BLE001
        log.info("info %s: %s", sym, e)
        return None
    if not i or not (i.get("marketCap") or i.get("longBusinessSummary")):
        return None
    po = i.get("payoutRatio")
    biz = (i.get("longBusinessSummary") or "").strip()
    if len(biz) > 520:
        cut = biz[:520]
        biz = cut[: cut.rfind(". ") + 1] if ". " in cut else cut + "…"
    return {
        "mc": i.get("marketCap"), "pe": i.get("trailingPE"), "po": round(po * 100, 1) if isinstance(po, (int, float)) else None,
        "ind": i.get("industry") or "", "emp": i.get("fullTimeEmployees"), "web": i.get("website") or "", "biz": biz,
    }


def refresh_info(syms: list[str], cache: dict, budget: int, enabled: bool) -> dict:
    if not enabled:
        return cache
    now = date.today()
    old = [s for s in syms if not cache.get(s) or cache[s].get("at", "") < (now - timedelta(days=INFO_DAYS)).isoformat()]
    fails = ok = 0
    for s in old[:budget]:
        inf = fetch_info(s)
        if inf is None:
            fails += 1
            if fails >= 3 and ok == 0:  # 처음 3번이 모두 실패 → 이 환경에선 회사 정보를 못 받음
                log.info("company info unavailable here; skipping the rest")
                break
            continue
        ok += 1
        cache[s] = {**{k: v for k, v in inf.items() if v not in (None, "")}, "at": now.isoformat()}
        time.sleep(0.6)
    return cache


def build(cfg: dict, use_info: bool = True) -> tuple[dict, dict]:
    warnings: list[str] = []
    items = [(x, "i" if x.get("s") == "투자회사" else "s") for x in cfg["stocks"]] + [(x, "e") for x in cfg.get("etfs", [])]
    glob = cfg.get("global", {}) or {}
    order = {t: k + 1 for k, t in enumerate(glob)}
    rows, series = [], {}
    with httpx.Client(timeout=30, headers={"User-Agent": UA, "Accept": "application/json"}, follow_redirects=True) as client:
        for k, (it, kind) in enumerate(items):
            parsed = fetch_chart(client, it["t"] + ".NZ")
            if not parsed:
                warnings.append(f"{it['t']}: 시세를 받지 못함")
                continue
            parsed = tidy(parsed)
            row = make_nz_row(it, parsed, kind)
            if not row:
                warnings.append(f"{it['t']}: 거래 기록이 짧음")
                continue
            if it["t"] in glob:
                row["g"] = order[it["t"]]
                row["w"], row["w_en"] = glob[it["t"]].get("w", ""), glob[it["t"]].get("w_en", "")
            rows.append(row)
            since = (date.fromisoformat(parsed["dates"][-1]) - timedelta(days=5 * 365 + 7)).isoformat()
            fx = parsed["fx"]
            for d in parsed["sx"]:
                warnings.append(f"{it['t']}: {d} 주식 분할·병합이 시세에 반영되지 않아 이전 시세를 맞춤")
            for d in fx:
                if d >= since:
                    new = dict(parsed["divs"]).get(d)
                    warnings.append(f"{it['t']}: {d} 배당 {fx[d]:g} → " + (f"{new:g} (주가 하락폭으로 보정)" if new else "뺌 (주가가 내리지 않음)"))
            # 주간 시세 + 5년 배당 [날짜, 금액(, s 특별 · f 보정)]
            series[row["y"]] = {**weekly_prices(parsed["dates"], parsed["close"]),
                                "dv": [[d, round(a, 6)] + ([("s" if s else "") + ("f" if d in fx else "")] if s or d in fx else [])
                                       for d, a, s in classify_dividends(parsed["divs"]) if d >= since]}
            time.sleep(0.35)
            if (k + 1) % 20 == 0:
                log.info("nz %d/%d", k + 1, len(items))
        ix_cfg = cfg.get("index") or {}
        ix = None
        if ix_cfg.get("y"):
            p = fetch_chart(client, ix_cfg["y"], "6y")
            if p and len(p["dates"]) > 20:
                ix = {"y": ix_cfg["y"], "n": ix_cfg.get("n", ix_cfg["y"]), "p": round(p["close"][-1], 2), "d": p["dates"][-1],
                      "r": returns(p["dates"], p["close"]), "sp": spark(p["close"], 120)}
                series[ix_cfg["y"]] = weekly_prices(p["dates"], p["close"])
            else:
                warnings.append("NZX 50 지수를 받지 못함")

    # 기준일과 멈춘 종목(거래 정지 등): 가장 최근 거래일보다 7일 넘게 오래된 종목은 순위에서 뺀다
    as_of = max((r["d"] for r in rows), default=None)
    if as_of:
        cut = (date.fromisoformat(as_of) - timedelta(days=7)).isoformat()
        for r in rows:
            if r["d"] < cut:
                r["st"] = True
                warnings.append(f"{r['t']}: 마지막 거래 {r['d']}")

    cache = read_json(CACHE / "nz_info.json", {})
    cache = refresh_info([r["y"] for r in rows if r["k"] != "e"], cache, INFO_BUDGET, use_info)
    write_json(CACHE / "nz_info.json", cache)
    for r in rows:
        inf = cache.get(r["y"])
        if inf:
            r["inf"] = {k: inf[k] for k in ("mc", "pe", "po", "ind", "emp", "web", "biz") if inf.get(k) not in (None, "")}

    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "as_of": as_of, "periods": NZ_PER, "index": ix,
        "rules": {"min_turnover_rank": cfg.get("min_turnover_rank", 50000)},
        "counts": {"s": sum(1 for r in rows if r["k"] == "s"), "i": sum(1 for r in rows if r["k"] == "i"), "e": sum(1 for r in rows if r["k"] == "e")},
        "rows": rows, "warnings": warnings,
    }
    return data, {"generated_at": data["generated_at"], "w": series}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-info", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = load_cfg()
    data, ser = build(cfg, use_info=not a.no_info)
    out = ROOT / a.out if a.out else DATA
    if len(data["rows"]) < int(cfg.get("min_rows", 50)):
        log.error("NZ 종목이 %d개뿐이라 지난 데이터를 덮어쓰지 않습니다.", len(data["rows"]))
        return 1
    write_json(out / "nz.json", data)
    write_json(out / "nz-series.json", ser)
    log.info("nz rows=%d as_of=%s warnings=%d", len(data["rows"]), data["as_of"], len(data["warnings"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
