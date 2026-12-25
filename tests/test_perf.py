import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import perf  # noqa: E402


def days(start: str, n: int) -> list[str]:
    d0 = date.fromisoformat(start)
    return [(d0 + timedelta(days=i)).isoformat() for i in range(n)]


def test_weights_top_n_merge_and_skip_unknown():
    h = {"A1": {"v": 600}, "A2": {"v": 200}, "B": {"v": 200}, "X": {"v": 100}}
    w = perf.weights(h, {"A1": "AAA", "A2": "AAA", "B": "BBB", "X": None}, n=4)
    assert w == {"AAA": 0.8, "BBB": 0.2}


def test_window_return_contrib_and_coverage():
    ds = days("2025-01-01", 11)
    px = {"AAA": perf.Series(ds, [100 + i * 2 for i in range(11)]),   # +20%
          "BBB": perf.Series(ds, [50 - i for i in range(11)])}        # -20%
    w = perf.window({"AAA": 0.5, "BBB": 0.3, "ZZZ": 0.2}, px, "2025-01-01", "2025-01-11")
    assert abs(w["cov"] - 0.8) < 1e-9                                   # 시세 없는 ZZZ 는 빼고 다시 나눔
    assert abs(w["ret"] - (0.625 * 0.2 + 0.375 * -0.2)) < 1e-9
    assert w["contrib"]["AAA"] > 0 > w["contrib"]["BBB"]
    assert abs(w["vals"][-1] - 1 - w["ret"]) < 1e-9


def test_chain_metrics_mdd():
    a = {"days": ["d1", "d2"], "vals": [1.1, 1.2]}
    b = {"days": ["d3", "d4"], "vals": [0.5, 1.0]}
    d, v = perf.chain([a, b])
    assert d == ["d1", "d2", "d3", "d4"] and [round(x, 3) for x in v] == [1.1, 1.2, 0.6, 1.2]
    assert round(perf.mdd(v), 3) == -0.5
    assert perf.turnover([{"A": 1.0}, {"A": 0.5, "B": 0.5}]) == 0.5


def test_investor_perf_end_to_end():
    ds = days("2024-01-01", 500)
    px = {"AAA": perf.Series(ds, [100 * (1.001 ** i) for i in range(500)]),
          "SPY": perf.Series(ds, [100 * (1.0005 ** i) for i in range(500)])}
    qs = [{"period": "2024-03-31", "filed": "2024-05-15", "total": 100, "h": {"C": {"v": 100, "n": "A"}}},
          {"period": "2024-06-30", "filed": "2024-08-14", "total": 100, "h": {"C": {"v": 100, "n": "A"}}},
          {"period": "2024-09-30", "filed": "2024-11-14", "total": 100, "h": {"C": {"v": 100, "n": "A"}}}]
    out = perf.investor_perf(qs, {"C": "AAA"}, px, "2025-04-15")
    q = out["quarters"]
    assert len(q) == 3 and q[-1]["partial"] and not q[0]["partial"]
    assert all(r["ret"] > r["spy"] for r in q[:2])                     # 매일 0.1% vs 0.05%
    m = out["metrics"]
    assert m["win"] == 1.0 and m["quarters"] == 2 and m["r1y"] > 0 and m["ex1y"] > 0
    assert out["curve"]["d"] and len(out["curve"]["d"]) == len(out["curve"]["inv"]) == len(out["curve"]["spy"])
    assert out["curve"]["follow"] and out["follow"]["mdd"] is not None


def test_stale_investor_window_is_capped():
    ds = days("2023-01-01", 1000)
    px = {"AAA": perf.Series(ds, [100 + i for i in range(1000)]), "SPY": perf.Series(ds, [100 + i * 0.5 for i in range(1000)])}
    qs = [{"period": "2023-03-31", "filed": "2023-05-15", "total": 1, "h": {"C": {"v": 1, "n": "A"}}}]
    out = perf.investor_perf(qs, {"C": "AAA"}, px, ds[-1])
    assert out["stale"] and out["until"] <= "2023-07-01" and not out["quarters"][-1]["partial"]


def test_weight_history_tracks_top_tickers():
    import perf
    qs = [{"period": "2026-03-31", "total": 100, "h": {"A": {"v": 60}, "B": {"v": 40}}},
          {"period": "2026-06-30", "total": 200, "h": {"A": {"v": 50}, "C": {"v": 150}}}]
    h = perf.weight_history(qs, {"A": "AAA", "B": "BBB", "C": "CCC"})
    assert h["periods"] == ["2026-03-31", "2026-06-30"]
    assert h["series"][0] == {"t": "CCC", "w": [0, 75.0]} and h["series"][1] == {"t": "AAA", "w": [60.0, 25.0]}


def test_pick_fuller_prefers_the_complete_filing_for_a_quarter():
    qs = [{"period": "2026-03-31", "total": 5, "h": {"a": 1}}, {"period": "2026-03-31", "total": 900, "h": {"b": 1}}, {"period": "2025-12-31", "total": 7, "h": {"c": 1}}]
    out = perf.pick_fuller(qs)
    assert [q["period"] for q in out] == ["2025-12-31", "2026-03-31"] and out[1]["total"] == 900


def test_split_ratio_only_picks_real_splits():
    assert perf.split_ratio(10.04) == 10 and perf.split_ratio(2.01) == 2 and perf.split_ratio(1.51) == 1.5
    assert perf.split_ratio(1 / 8 * 1.01) == 1 / 8                      # 8:1 병합
    assert perf.split_ratio(1.0) == perf.split_ratio(1.02) == perf.split_ratio(1.281) == 1   # 배당·분사는 분할이 아님
    assert perf.split_ratio(0.001) == 1 and perf.split_ratio(0) == 1    # 단위가 잘못된 값


def _q(period, h, total=None):
    return {"period": period, "filed": period, "total": total or sum(v for v, _ in h.values()),
            "h": {c: {"v": v, "n": c, "s": s} for c, (v, s) in h.items()}}


def test_stock_history_new_buy_exit_and_split():
    P = ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    tick = {"A": "AAA", "B": "BBB", "Z": "ZZZ"}
    per = {"x": [_q(P[0], {"Z": (1000, 10)}), _q(P[1], {"A": (400_000, 1000), "Z": (600_000, 10)}),
                 _q(P[2], {"A": (420_000, 10_000), "Z": (580_000, 10)}), _q(P[3], {"A": (880_000, 20_000)})],   # A: 4월에 10:1 분할, 3분기에 두 배로
           "y": [_q(P[0], {"B": (50, 5)}), _q(P[1], {"A": (400, 1), "B": (600, 60)}), _q(P[2], {"B": (1000, 100)}), _q(P[3], {"B": (900, 90)})]}
    px = {"AAA": perf.Series(P, [38, 40, 42, 44]), "BBB": perf.Series(P, [10, 10, 10, 10])}
    out = perf.stock_history(per, tick, px)
    assert out["q"] == P
    a = out["t"]["AAA"]
    assert a["x"][0] == 1 and a["x"][1] == [40, 42, 100]
    assert a["x"][2] == [10, 10, 20]                                   # 천 주, 분할 뒤 기준: 그대로 → 두 배
    assert a["y"] == [1, [40, 0, 0], [0.01, 0, 0]]                     # 예전에 들고 있던 대가도 나온다
    assert out["t"]["ZZZ"]["x"][1][-1] == 0                            # 이번 분기에 다 판 종목
    assert out["t"]["BBB"]["y"][2] == [0.005, 0.06, 0.1, 0.09]


def test_stock_history_unknown_when_list_is_full():
    full = {f"F{i}": (100, 1) for i in range(perf.KEEP - 1)}
    P = ["2026-06-30", "2026-09-30"]
    per = {"x": [_q("2026-03-31", {"A": (500, 5), **full}), _q(P[0], {"B": (100, 1), **full}), _q(P[1], {"A": (500, 5), **full})],
           "y": [_q(P[1], {"A": (10, 1)})]}
    out = perf.stock_history(per, {"A": "AAA", "B": "BBB"}, {})
    assert out["t"]["AAA"]["x"][2] == [0.005, None, 0.005]             # 상위 60종목이 꽉 찬 분기에 안 보이면 '모름'
    assert out["t"]["AAA"]["y"][0] == 2


def test_holdings_rereads_old_cache_once(tmp_path, monkeypatch):
    monkeypatch.setattr(perf, "CACHE13F", tmp_path)
    row = {"accessionNumber": "0001-26-000001", "filingDate": "2026-11-14", "reportDate": "2026-09-30"}
    perf.write_json(tmp_path / "7" / "0001-26-000001.json", {"period": "2026-09-30", "filed": "2026-11-14", "total": 10, "h": {"A": {"v": 10, "n": "Acme"}}})
    calls = []
    monkeypatch.setattr(perf, "find_infotable", lambda *a: calls.append(a) or "u")
    monkeypatch.setattr(perf, "parse_infotable", lambda *a: {"A": {"value": 10.0, "issuer": "Acme", "shares": 5.0}})

    class S:
        def text(self, url):
            return ""
    assert perf.holdings(S(), 7, row)["h"]["A"]["s"] == 5
    assert perf.holdings(S(), 7, row)["h"]["A"]["s"] == 5 and len(calls) == 1

    def boom(*a):
        raise RuntimeError("503")
    perf.write_json(tmp_path / "7" / "0001-26-000001.json", {"period": "2026-09-30", "filed": "2026-11-14", "total": 10, "h": {"A": {"v": 10, "n": "Acme"}}})
    monkeypatch.setattr(perf, "find_infotable", boom)
    assert perf.holdings(S(), 7, row)["total"] == 10                    # 다시 읽기에 실패하면 예전 파일을 그대로 쓴다
