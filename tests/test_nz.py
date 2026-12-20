from datetime import date, datetime, timedelta, timezone

import pytest

import build_nz
from nz import (NZ_PER, check_dividends, classify_dividends, clean_name, div_stats, fix_splits, freq_of, make_nz_row,
                max_drawdown, parse_chart, returns, spark, spike, tidy, total_return, trailing, weekly_prices)


def days(start: str, n: int) -> list[str]:
    d0 = date.fromisoformat(start)
    return [(d0 + timedelta(days=k)).isoformat() for k in range(n)]


def ts(iso: str, hour_utc: int = 21) -> int:
    """NZX 장 시작(오클랜드 오전 10시 = 전날 UTC 21시) 타임스탬프."""
    d = date.fromisoformat(iso) - timedelta(days=1)
    return int(datetime(d.year, d.month, d.day, hour_utc, tzinfo=timezone.utc).timestamp())


# ---------------------------------------------------------------- 응답 읽기

def test_parse_chart_uses_auckland_dates_and_skips_gaps():
    js = {"chart": {"result": [{
        "meta": {"symbol": "MEL.NZ", "gmtoffset": 46800, "longName": "Meridian Energy Limited"},
        "timestamp": [ts("2026-12-16"), ts("2026-12-17"), ts("2026-12-18")],
        "indicators": {"quote": [{"close": [5.6, None, 5.67], "volume": [100, 200, None]}],
                       "adjclose": [{"adjclose": [5.5, None, None]}]},
        "events": {"dividends": {"1": {"amount": 0.161, "date": ts("2026-09-03")}, "2": {"amount": 0, "date": ts("2026-03-04")}},
                   "splits": {"3": {"date": ts("2026-03-04"), "numerator": 1, "denominator": 40, "splitRatio": "1:40"}}},
    }]}}
    p = parse_chart(js)
    assert p["dates"] == ["2026-12-16", "2026-12-18"]          # UTC 로는 전날이지만 오클랜드 날짜로
    assert p["close"] == [5.6, 5.67] and p["adj"] == [5.5, 5.67]  # 수정종가가 비면 종가로
    assert p["vol"] == [100.0, 0.0]
    assert p["divs"] == [("2026-09-03", 0.161)]                 # 0원 배당은 버림
    assert p["splits"] == [("2026-03-04", 40.0)]                # 40:1 병합 → 이전 가격 × 40
    assert parse_chart({"chart": {"result": None}}) is None


def test_parse_chart_drops_unfinished_session():
    start, end = ts("2026-12-18"), ts("2026-12-18") + 7 * 3600          # 오클랜드 10시 ~ 17시
    js = {"chart": {"result": [{
        "meta": {"gmtoffset": 46800, "currentTradingPeriod": {"regular": {"start": start, "end": end}}},
        "timestamp": [ts("2026-12-17"), start],
        "indicators": {"quote": [{"close": [5.6, 5.7], "volume": [100, 5]}]},
    }]}}
    assert parse_chart(js, now=start + 600)["dates"] == ["2026-12-17"]       # 장중 → 미완성 봉 뺌
    assert parse_chart(js, now=end + 60)["dates"] == ["2026-12-17", "2026-12-18"]


# ---------------------------------------------------------------- 배당

def test_big_dividend_checked_against_price_drop():
    ds = ["2025-03-14", "2025-03-17", "2025-03-18", "2025-03-19", "2025-03-20", "2025-03-21"]
    cl = [1.6167, 1.5889, 1.5889, 1.5889, 1.45, 1.475]
    vol = [212842, 84549, 0, 0, 372448, 2246668]             # 18·19일 거래 정지(값만 반복)
    # 자릿수가 틀린 자본환급(실제 0.13 안팎) → 정지 뒤 첫 거래일 하락폭으로
    assert check_dividends(ds, cl, vol, [("2025-03-18", 1.3175)]) == [("2025-03-18", 0.1389, True)]
    # 하락폭이 금액의 70% 이상이면 그대로 (Fonterra 2026 자본환급 2.00 → 8.40 에서 6.15)
    assert check_dividends(["a", "b", "c"], [8.4, 8.4, 6.15], [1, 0, 1], [("b", 2.0)]) == [("b", 2.0, False)]
    # 작은 배당은 검사하지 않음, 주가가 안 내렸으면 뺌
    assert check_dividends(ds, cl, vol, [("2025-03-17", 0.05)]) == [("2025-03-17", 0.05, False)]
    assert check_dividends(["a", "b"], [1.0, 1.01], [1, 1], [("b", 0.5)]) == []


def test_unadjusted_consolidation_is_fixed_once():
    ds = ["2026-02-26", "2026-02-27", "2026-03-02", "2026-03-03", "2026-03-04"]
    cl = [0.041, 0.04, 1.56, 1.55, 1.57]
    close, vol, divs, done = fix_splits(ds, cl, [100.0] * 5, [("2026-02-01", 0.001)], [("2026-03-04", 40.0)])
    assert close[:2] == pytest.approx([1.64, 1.6]) and close[2:] == cl[2:] and vol[0] == 2.5
    assert divs == [("2026-02-01", 0.04)] and done == ["2026-03-04"]
    # 이미 반영된 시세(뛴 날이 없음)·작은 배수(10:9 병합)는 그대로
    assert fix_splits(ds, [1.6, 1.6, 1.56, 1.55, 1.57], [1.0] * 5, [], [("2026-03-04", 40.0)])[3] == []
    assert fix_splits(ds, cl, [1.0] * 5, [], [("2026-03-04", 10 / 9)])[0] == cl


def test_tidy_and_total_return():
    p = tidy({"dates": ["a", "b", "c", "d"], "close": [10.0, 10.0, 9.0, 9.0], "vol": [1, 1, 1, 1],
              "divs": [("c", 5.0), ("z", 0.1)]})
    assert p["divs"] == [("c", 1.0), ("z", 0.1)] and p["fx"] == {"c": 5.0} and p["sx"] == []
    # 배당락일 종가 + 배당을 재투자: 10 → 10 → (9+1)/10 → 9/9
    assert total_return(["a", "b", "c", "d"], [10.0, 10.0, 9.0, 9.0], [("c", 1.0)]) == [10.0, 10.0, 10.0, 10.0]
    # 거래일이 아닌 배당락일은 다음 거래일에, 첫 거래일 이전 배당은 무시
    tr = total_return(["2026-01-02", "2026-01-05"], [2.0, 2.0], [("2025-12-01", 9.0), ("2026-01-03", 0.2)])
    assert tr == [2.0, 2.2]


MEL = [("2024-03-07", 0.0615), ("2024-09-03", 0.1485), ("2025-03-05", 0.0615), ("2025-09-03", 0.1485),
       ("2026-03-04", 0.064), ("2026-09-02", 0.161)]


def test_interim_and_final_of_different_size_are_regular():
    assert [s for _, _, s in classify_dividends(MEL)] == [False] * 6


def test_one_off_large_payment_is_special():
    pct = [("2025-03-05", 0.01793), ("2025-05-20", 0.01793), ("2025-09-03", 0.01785), ("2025-11-26", 0.01785),
           ("2026-03-04", 0.01793), ("2026-05-19", 0.01793), ("2026-09-02", 0.01793), ("2026-11-04", 0.055551), ("2026-11-25", 0.01625)]
    flags = {d: s for d, _, s in classify_dividends(pct)}
    assert flags["2026-11-04"] is True
    assert sum(flags.values()) == 1


def test_raised_dividend_is_not_special():
    # 같은 철 대비 2.2배 넘게 올랐어도 다른 배당들과 비슷한 크기면 정규 배당
    xs = [("2024-03-27", 0.15), ("2024-10-01", 0.40), ("2025-03-26", 0.15), ("2025-10-01", 0.35), ("2026-03-27", 0.40)]
    assert classify_dividends(xs)[-1][2] is False


def test_trailing_drops_double_counted_annual_payment():
    reg = [("2025-12-19", 0.2), ("2026-12-10", 0.22)]
    assert trailing(reg, "2026-12-18") == [("2026-12-10", 0.22)]
    q = [("2026-01-15", 1), ("2026-04-15", 1), ("2026-07-15", 1), ("2026-10-15", 1)]
    assert len(trailing(q, "2026-12-18")) == 4


@pytest.mark.parametrize("n,fq", [(0, None), (1, "a"), (2, "h"), (3, "q"), (4, "q"), (5, "q"), (12, "m")])
def test_freq_of(n, fq):
    assert freq_of(n) == fq


def test_div_stats_semiannual_cut_and_next_expected():
    ds = days("2024-01-01", 1083)          # 2024-01-01 ~ 2026-12-18
    close = [2.28] * len(ds)
    spk = [("2025-03-19", 0.125), ("2025-09-08", 0.125), ("2026-03-18", 0.08), ("2026-09-09", 0.08)]
    dv = div_stats(ds, close, spk)
    assert ds[-1] == "2026-12-18"
    assert dv["fq"] == "h" and dv["dn"] == 2
    assert dv["dy"] == round(0.16 / 2.28 * 100, 2)
    assert dv["chg"] == -36.0
    assert dv["ex"] == [["2026-03-18", 0.08], ["2026-09-09", 0.08]]
    assert dv["ld"] == 0.08 and dv["lx"] == "2026-09-09"
    assert dv["nx"] == [["2027-03-17", 0.08]]   # 작년 3월 배당락 + 364일


def test_div_stats_special_kept_apart():
    ds = days("2025-01-01", 717)
    close = [1.0] * len(ds)
    xs = [("2025-03-05", 0.018), ("2025-06-05", 0.018), ("2025-09-05", 0.018), ("2025-12-05", 0.018),
          ("2026-03-05", 0.018), ("2026-06-05", 0.018), ("2026-09-05", 0.018), ("2026-11-05", 0.06)]
    dv = div_stats(ds, close, xs)
    assert dv["dy"] == 5.4 and dv["fq"] == "q"            # 정규 3번(12/5 은 12개월 밖) … 특별 제외
    assert dv["dys"] == 6.0 and dv["spx"] == [["2026-11-05", 0.06]]
    assert div_stats(ds, close, xs, {"2026-11-05": 0.6})["spx"] == [["2026-11-05", 0.06, "f"]]
    # 2년 안에 특별배당이 끼면 배당 변화(chg)는 계산하지 않음
    ds3 = days("2024-01-01", 1083)
    assert "chg" not in div_stats(ds3, [1.0] * len(ds3), [("2024-06-05", 0.018), ("2024-12-05", 0.018)] + xs)
    assert "chg" in div_stats(ds3, [1.0] * len(ds3), [("2024-06-05", 0.018), ("2024-12-05", 0.018)] + xs[:-1])


def test_div_stats_suspended():
    ds = days("2023-01-01", 1400)
    dv = div_stats(ds, [3.0] * len(ds), [("2023-09-14", 0.155)])
    assert dv["dy"] == 0.0 and dv["dn"] == 0 and "fq" not in dv
    assert dv["lx"] == "2023-09-14"
    assert div_stats(ds, [3.0] * len(ds), []) is None


# ---------------------------------------------------------------- 수익률·위험·모양

def test_returns_long_periods():
    ds = days("2020-01-01", 2550)
    s = [100 * (1.0003 ** k) for k in range(len(ds))]
    r = dict(zip(NZ_PER, returns(ds, s)))
    assert r["1y"] == pytest.approx((1.0003 ** 365 - 1) * 100, abs=0.05)
    assert r["5y"] == pytest.approx((1.0003 ** 1826 - 1) * 100, abs=0.2)
    short = dict(zip(NZ_PER, returns(ds[-500:], s[-500:])))
    assert short["3y"] is None and short["5y"] is None


def test_drawdown_spike_spark_weekly_name():
    assert max_drawdown([10, 12, 6, 9, 13]) == -50.0
    assert max_drawdown([1]) is None
    assert spike([1, 1, 2.0, 1.02, 1]) is True            # 하루 튀었다가 제자리 → 시세 오류
    assert spike([1, 1, 0.3, 0.31, 0.3]) is False          # 진짜 폭락은 그대로
    assert spark([2, 3, 4], 60) == [1000, 1500, 2000]
    w = weekly_prices(days("2026-01-01", 30), [1.0 + k / 100 for k in range(30)], 3)
    assert w["end"] == "2026-01-30" and w["v"] == [1.15, 1.22, 1.29]
    assert clean_name("Precinct Properties New Zealand Limited, Precinct Properties Investments") == "Precinct Properties New Zealand"
    assert clean_name("Air New Zealand Limited") == "Air New Zealand"
    assert clean_name("Fisher & Paykel Healthcare Corporation Limited") == "Fisher & Paykel Healthcare"


def test_make_nz_row_fields():
    ds = days("2024-01-01", 1083)
    p = {"meta": {"longName": "Spark New Zealand Limited"}, "dates": ds, "close": [2.0 + k / 10000 for k in range(len(ds))],
         "adj": [9.0] * len(ds), "vol": [1000.0] * len(ds), "divs": [("2026-09-09", 0.08)]}     # Yahoo 수정종가는 안 씀
    r = make_nz_row({"t": "SPK", "s": "통신", "d": "이동·유선 통신", "e": "Telecoms"}, p)
    assert r["y"] == "SPK.NZ" and r["n"] == "Spark New Zealand" and r["k"] == "s"
    assert r["ds"] == "이동·유선 통신" and r["ds_en"] == "Telecoms"
    assert len(r["r"]) == len(NZ_PER) and r["r"][NZ_PER.index("1y")] > r["pr"][0] > 0   # 총수익 > 주가 수익
    assert r["dv"]["fq"] == "a" and r["tv"] > 0 and len(r["sp"]) == 60 and "gl" not in r
    assert make_nz_row({"t": "X"}, {**p, "dates": ds[:5], "close": [1] * 5, "adj": [1] * 5, "vol": [0] * 5}) is None


# ---------------------------------------------------------------- 조립

def fake_parsed(last: str, n: int = 400, px: float = 1.0):
    ds = days((date.fromisoformat(last) - timedelta(days=n - 1)).isoformat(), n)
    return {"meta": {"longName": "Test Limited"}, "dates": ds, "close": [px] * n, "adj": [px] * n, "vol": [10.0] * n,
            "divs": [(ds[-30], 0.05)]}


def test_build_marks_stale_and_global(monkeypatch):
    cfg = {"stocks": [{"t": "AAA", "s": "IT", "d": "가", "e": "a"}, {"t": "BBB", "s": "투자회사", "d": "나", "e": "b"},
                      {"t": "CCC", "s": "IT", "d": "다", "e": "c"}],
           "etfs": [{"t": "FNZ", "d": "NZ 상위 50", "e": "NZ top 50"}], "global": {"CCC": {"w": "이유", "w_en": "why"}},
           "index": {"y": "^NZ50", "n": "S&P/NZX 50"}}
    last = {"AAA.NZ": "2026-12-18", "BBB.NZ": "2026-12-18", "CCC.NZ": "2026-11-20", "FNZ.NZ": "2026-12-18", "^NZ50": "2026-12-18"}
    monkeypatch.setattr(build_nz, "fetch_chart", lambda client, sym, rng="6y": fake_parsed(last[sym]))
    monkeypatch.setattr(build_nz.time, "sleep", lambda s: None)
    monkeypatch.setattr(build_nz, "write_json", lambda path, data, indent=None: None)
    monkeypatch.setattr(build_nz, "read_json", lambda path, default: {})
    data, ser = build_nz.build(cfg, use_info=False)
    R = {r["t"]: r for r in data["rows"]}
    assert data["as_of"] == "2026-12-18"
    assert R["CCC"].get("st") is True and R["CCC"]["g"] == 1 and R["CCC"]["w_en"] == "why"
    assert R["BBB"]["k"] == "i" and R["FNZ"]["k"] == "e" and data["counts"] == {"s": 2, "i": 1, "e": 1}
    assert data["index"]["n"] == "S&P/NZX 50" and "^NZ50" in ser["w"]
    assert ser["w"]["AAA.NZ"]["dv"] == [[R["AAA"]["dv"]["lx"], 0.05]]
    assert data["warnings"] == ["CCC: 마지막 거래 2026-11-20"]


def test_main_refuses_to_overwrite_with_too_few_rows(monkeypatch):
    monkeypatch.setattr(build_nz, "build", lambda cfg, use_info=True: ({"rows": [], "as_of": None, "warnings": []}, {}))
    written = []
    monkeypatch.setattr(build_nz, "write_json", lambda path, data, indent=None: written.append(path))
    assert build_nz.main(["--no-info"]) == 1 and written == []
