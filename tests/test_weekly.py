import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from weekly import LIMIT, build_weekly, events, fit, short, size, usd  # noqa: E402

INV = [{"id": "buffett", "name": "그렉 에이블"}, {"id": "icahn", "name": "칼 아이칸"}, {"id": "lilu", "name": "리 루"}]
URL = "https://dkwo284-max.github.io/Whale_Radar/"


def tl(**k):
    return {"investor": "icahn", "form": "Form 4", "ticker": "CTRI", "issuer": "Centuri Holdings", "signal": "SELL", "date": "2026-12-20", **k}


def test_names_and_money():
    assert short("그렉 에이블") == "에이블" and short("리 루") == "리 루"
    assert usd(308_428_042) == "$308M" and usd(1.24e9) == "$1.2B" and usd(45_000) == "$45K"


def test_events_join_and_order():
    d = {"investors": INV, "timeline": [
        tl(date="2026-12-19", usd=8e6), tl(date="2026-12-21", usd=59e6),                                   # 나눠 판 거래는 한 줄
        tl(investor="buffett", ticker="DAL", signal="BUY", usd=308e6),
        tl(form="SC 13D/A", ticker="MNRO", pct=17.1, prev_pct=20.0, date="2026-12-19"),
        tl(form="SC 13D/A", ticker="MNRO", pct=9.8, prev_pct=17.1, date="2026-12-22"),                     # 잇따른 신고는 처음 → 끝
        tl(form="SC 13G", investor="lilu", ticker="AAA", pct=5.2, prev_pct=None),
        tl(form="SC 13G/A", investor="lilu", ticker="BBB", pct=0.0, prev_pct=6.1),
        tl(form="SC 13G/A", investor="lilu", ticker="CCC"),
        tl(ticker="IEP", usd=9e9, own=True), tl(ticker="OLD", date="2026-12-01", usd=9e9), tl(ticker="NEW", date="2026-12-29", usd=9e9)]}
    assert [e["x"] for e in events(d, date(2026, 12, 25))] == [
        "에이블 DAL 장내 매수 $308M", "아이칸 CTRI 장내 매도 $67M", "리 루 BBB 지분 모두 정리 (6.1%→0%)", "리 루 AAA 지분 5.2% 신고",
        "아이칸 MNRO 지분 20%→9.8%", "리 루 CCC 지분 변동 신고"]


def test_fit_stays_within_limit():
    s = fit("🐋 머리말", [f"아이칸 종목{i} 장내 매도 $20M" for i in range(30)], URL + "#timeline")
    assert size(s) <= LIMIT and "외 " in s and s.endswith("#timeline")
    assert "외 " not in fit("머리말", ["한 줄"], URL)


def test_quiet_week_sends_nothing():
    d = {"investors": INV, "timeline": [], "season": {"deadline": "2026-11-16", "next": {"deadline": "2027-02-16"}}}
    data, _ = build_weekly(d, {}, {}, date(2026, 12, 25), URL)
    assert data["messages"] == [] and data["n"] == 0


def test_season_and_new_portfolio_once():
    d = {"investors": INV, "timeline": [], "season": {"deadline": "2026-11-16", "next": {"deadline": "2027-02-16"}}}
    st = {"labels": {"conviction": "확신 종목"}, "recommend": {"pick": "conviction"}, "bases": {"follow": {"now": {
        "period": "2026-12-31", "changes": {"conviction": {"in": [{"t": "NTRA"}], "out": [{"t": "ELV"}]}}}}}}
    msgs, s1 = build_weekly(d, st, {}, date(2027, 2, 14), URL)
    assert len(msgs["messages"]) == 1 and "2/16" in msgs["messages"][0]                                   # 처음 만들 때 있던 분기는 새 소식이 아님
    st["bases"]["follow"]["now"]["period"] = "2027-03-31"
    a, s2 = build_weekly(d, st, s1, date(2027, 5, 20), URL)
    assert "NTRA" in a["messages"][0] and s2["periods"]["2027-03-31"] == "2027-05-20"
    b, _ = build_weekly(d, st, s2, date(2027, 5, 30), URL)
    assert b["messages"] == [] and all(size(m) <= LIMIT for m in a["messages"])
