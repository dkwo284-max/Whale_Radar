"""공시 지연 보정 데이터: 분기말·공시일·지금 종가"""
import perf
from perf import Series, since_filing


def test_since_filing():
    per = {"x": [{"period": "2026-06-30", "filed": "2026-08-14", "h": {}},
                 {"period": "2026-09-30", "filed": "2026-11-14", "h": {"C1": {"v": 10}, "C2": {"v": 5}, "C3": {"v": 1}}}]}
    tickers = {"C1": "AAA", "C2": "BBB", "C3": None}
    px = {"AAA": Series(["2026-09-30", "2026-11-13", "2026-12-04"], [100.0, 110.0, 121.0])}
    out = since_filing(per, tickers, px, "2026-12-04")
    assert out["inv"]["x"] == {"period": "2026-09-30", "filed": "2026-11-14"}
    assert out["px"]["AAA"] == {"now": 121.0, "at": {"2026-09-30": 100.0, "2026-11-14": 110.0}}   # 공시일(토)은 직전 종가
    assert "BBB" not in out["px"]
