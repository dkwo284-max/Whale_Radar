import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from flows import build_flows  # noqa: E402


def pos(t, sec, v, pv, flow, label):
    return {"ticker": t, "issuer": t, "sector": sec, "value": v, "prev_value": pv, "flow": flow, "label": label}


def test_build_flows_tags_and_consensus():
    dash = {"generated_at": "x", "timeline": [], "consensus": [
        {"ticker": "AAA", "issuer": "A", "sector": "IT", "buyers": [{"investor": "a"}, {"investor": "b"}, {"investor": "c"}], "sellers": []},
        {"ticker": "BBB", "issuer": "B", "sector": "IT", "buyers": [{"investor": "a"}, {"investor": "b"}], "sellers": [{"investor": "c"}, {"investor": "d"}]}],
        "investors": [
            {"id": "a", "name": "A", "period": "2026-09-30", "total_value": 200, "positions": [pos("X", "IT", 150, 50, 90, "비중 확대"), pos("Y", "금융", 50, 50, 0, "유지")]},
            {"id": "b", "name": "B", "period": "2026-09-30", "total_value": 60, "positions": [pos("X", "IT", 0, 50, -50, "전량 매도"), pos("Z", "금융", 60, 50, 0, "유지")]},
            {"id": "c", "name": "C", "period": "2026-09-30", "total_value": 100, "positions": [pos("Q", "IT", 100, 100, 1, "유지")]},
        ]}
    f = build_flows(dash, {"items": []}, None, date(2026, 11, 21))
    tags = {r["id"]: r["tag"] for r in f["investors"]}
    assert tags == {"a": "적극 매수", "b": "비중 축소", "c": "관망"}
    assert [x["t"] for x in f["agree_buy"]] == ["AAA"] and [x["t"] for x in f["split"]] == ["BBB"]
    a = next(r for r in f["investors"] if r["id"] == "a")
    assert a["buys"][0]["t"] == "X" and a["net"] == 90 and "IT" in a["line"]
    assert f["counts"]["n"] == 3 and "3분기" in f["lead"]


def test_own_company_stock_is_not_a_purchase():
    """애크먼이 자기 회사(PS) 주식을 새로 신고한 것은 '금융을 많이 샀다'가 아니다."""
    own = {**pos("PS", "금융", 900, 0, 900, "신규 편입"), "issuer": "Pershing Square Inc", "own": True}
    dash = {"generated_at": "x", "timeline": [{"investor": "a", "form": "Form 4", "date": "2026-11-20", "ticker": None, "own": True}], "consensus": [], "investors": [
        {"id": "a", "name": "A", "period": "2026-09-30", "total_value": 1000, "positions": [own, pos("X", "IT", 100, 150, -50, "비중 축소")]}]}
    f = build_flows(dash, {"items": []}, None, date(2026, 11, 21))
    r = f["investors"][0]
    assert (r["tag"], r["net"], r["total"], r["n_now"]) == ("비중 축소", -50, 100, 1) and r["new"] == [] and r["form4"] == []
    assert r["own"] == [{"t": "PS", "v": 900}] and "PS" not in r["line"]
    assert [s["s"] for s in f["sectors"]] == ["IT"] and "금융" not in f["heat"]["cols"]
    assert "Financials" not in f["lead_en"] and "most left IT (" in f["lead_en"]


def test_old_ai_note_is_dropped_when_the_rules_change():
    dash = {"generated_at": "x", "timeline": [], "consensus": [], "investors": [{"id": "a", "name": "A", "period": "2026-09-30", "total_value": 1, "positions": [pos("X", "IT", 1, 1, 0, "유지")]}]}
    ai = {"period": "2026-09-30", "market": "옛 해설", "market_en": "old", "n": 1}
    d = date(2026, 11, 21)
    assert "ai" not in build_flows(dash, {"items": []}, {"ai": ai}, d)
    kept = build_flows(dash, {"items": []}, {"rules": 2, "ai": ai}, d)
    assert kept["ai"] is ai


def test_names_without_a_ticker_are_not_cut_mid_word():
    dash = {"generated_at": "x", "timeline": [], "consensus": [], "investors": [{"id": "a", "name": "A", "period": "2026-09-30", "total_value": 200, "positions": [
        {**pos(None, "IT", 100, 0, 100, "신규 편입"), "issuer": "Bending Spoons Spa"}, {**pos(None, "소비", 100, 0, 90, "신규 편입"), "issuer": "Compagnie Financiere Richemont"}]}]}
    r = build_flows(dash, {"items": []}, None, date(2026, 11, 21))["investors"][0]
    assert r["new"] == ["Bending Spoons Spa", "Compagnie Financiere"]


def test_recent_filings_keep_their_form_name():
    """13D·13G 를 'Form 4'(장내 매매)로 부르지 않게 공시 종류를 함께 보낸다."""
    tl = [{"investor": "a", "form": "SC 13D/A", "date": "2026-11-20", "ticker": "X", "signal": "BUY", "detail": "경영 참여 목적(13D)", "url": "u", "pct": 7.0, "prev_pct": 5.0},
          {"investor": "a", "form": "13F-HR", "date": "2026-11-16", "ticker": None}]
    dash = {"generated_at": "x", "timeline": tl, "consensus": [], "investors": [{"id": "a", "name": "A", "period": "2026-09-30", "total_value": 1, "positions": [pos("X", "IT", 1, 1, 0, "유지")]}]}
    row = build_flows(dash, {"items": []}, None, date(2026, 11, 21))["investors"][0]["form4"]
    assert [(f["f"], f["prev_pct"], f["pct"]) for f in row] == [("SC 13D/A", 5.0, 7.0)]
