from meta import sic_sector
from news import home_slice, parse_feed, skip_ai_this_run, summarize

RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Buffett's Berkshire trims Apple stake again - Reuters</title><link>https://news.google.com/a</link>
<pubDate>Mon, 26 Oct 2026 10:00:00 GMT</pubDate><description>&lt;a href="x"&gt;Buffett's Berkshire trims Apple stake again&lt;/a&gt;&amp;nbsp;&amp;nbsp;&lt;font&gt;Reuters&lt;/font&gt;</description>
<source url="https://reuters.com">Reuters</source></item>
<item><title>Old story - CNBC</title><link>https://news.google.com/b</link><pubDate>Mon, 01 Jan 2024 10:00:00 GMT</pubDate><source url="https://cnbc.com">CNBC</source></item>
</channel></rss>"""


def test_sic_sector():
    assert sic_sector(3571) == "IT" and sic_sector(2834) == "헬스케어" and sic_sector(1311) == "에너지"
    assert sic_sector(6022) == "금융" and sic_sector(6798) == "부동산" and sic_sector(None) == "ETF·기타"
    assert sic_sector(4911) == "유틸리티" and sic_sector(2080) == "필수소비재" and sic_sector(5812) == "경기소비재"


def test_parse_feed():
    from datetime import date
    # 고정 기사 날짜(2026-10-26)가 늘 기간 안에 들도록 오늘 기준으로 계산 — 2024 년 기사는 계속 빠져야 함
    items = parse_feed(RSS, "buffett", (date.today() - date(2026, 10, 26)).days + 30)
    assert len(items) == 1
    x = items[0]
    assert x["title"] == "Buffett's Berkshire trims Apple stake again" and x["source"] == "Reuters" and x["desc"] == ""


class FakeLLM:
    enabled = True

    def json_call(self, system, user, schema, max_tokens=16000, task="collect"):
        return {"items": [{"id": "a1", "relevant": True, "kind": "news", "title_ko": "버크셔, 애플 지분 또 축소",
                           "summary": ["애플 보유 수량을 줄였다."], "calls": [{"ticker": "$aapl", "stance": "SELL", "note": "지분 축소", "sector": "IT"}]},
                          {"id": "a2", "relevant": False, "kind": "news", "title_ko": "x", "summary": [], "calls": []}]}


def test_summarize_filters_irrelevant():
    cfg = {"investors": [{"id": "buffett", "name": "워런 버핏", "firm": "Berkshire"}], "news": {}}
    items = [{"id": "a1", "investor": "buffett", "title": "t", "source": "s", "url": "u", "date": "2026-10-26", "desc": ""},
             {"id": "a2", "investor": "buffett", "title": "t2", "source": "s", "url": "u2", "date": "2026-10-26", "desc": ""}]
    out, warn, dropped = summarize(items, cfg, FakeLLM())
    assert [x["id"] for x in out] == ["a1"] and dropped == ["a2"] and warn is None
    assert out[0]["calls"] == [{"ticker": "AAPL", "stance": "SELL", "note": "지분 축소", "sector": "IT"}] and out[0]["basis"] == "제목"


def test_skip_ai_only_for_small_extra_runs():
    assert skip_ai_this_run(0, False, 6) is False       # 새 기사가 없으면 애초에 AI 호출이 없음
    assert skip_ai_this_run(3, True, 6) is False        # 그날 첫 실행은 적어도 쓴다
    assert skip_ai_this_run(3, False, 6) is True        # 같은 날 추가 실행 + 새 기사 적음 → 건너뜀
    assert skip_ai_this_run(6, False, 6) is False       # 충분히 쌓였으면 다시 씀


def test_fair_order_round_robin_prefers_sparse_investors():
    import news
    fresh = [{"id": f"a{i}", "investor": "a"} for i in range(3)] + [{"id": "b0", "investor": "b"}]
    stored = [{"investor": "a", "date": "2999-01-01"}] * 5
    got = [x["id"] for x in news.fair_order(fresh, stored)]
    assert got == ["b0", "a0", "a1", "a2"]


def test_season_lists_arrived_and_waiting():
    from datetime import date
    import build
    inv = [{"id": "x", "period": "2026-09-30", "filed": "2026-11-10", "stale": False}, {"id": "y", "period": "2026-06-30", "filed": "2026-08-14", "stale": False},
           {"id": "z", "period": "2025-09-30", "filed": "2025-11-03", "stale": True}]
    s = build.season(inv, date(2026, 11, 10))
    assert s["period"] == "2026-09-30" and s["deadline"] == "2026-11-16" and s["days_left"] == 6   # 45일째(11/14)가 토요일이라 월요일로
    assert [a["id"] for a in s["arrived"]] == ["x"] and s["waiting"] == ["y"]
    assert s["next"]["period"] == "2026-12-31"


def test_13f_deadline_moves_to_the_next_business_day():
    from datetime import date
    import build
    due = lambda y, m, d: build.due_date(date(y, m, d)).isoformat()  # noqa: E731
    assert due(2026, 12, 31) == "2027-02-16"   # 2/14 일요일, 2/15 대통령의 날
    assert due(2025, 12, 31) == "2026-02-17"   # 2/14 토요일, 2/16 대통령의 날
    assert due(2024, 12, 31) == "2025-02-14" and due(2026, 3, 31) == "2026-05-15" and due(2026, 6, 30) == "2026-08-14"
    s = build.season([], date(2026, 12, 25))
    assert s["period"] == "2026-09-30" and s["next"] == {"period": "2026-12-31", "deadline": "2027-02-16", "days_left": 53}
    assert build.season([], date(2026, 12, 31))["next"]["period"] == "2026-12-31"


def test_sector_lookup_retries_and_uses_known_foreign_stocks(monkeypatch, tmp_path):
    import meta
    monkeypatch.setattr(meta, "CACHE", tmp_path)

    class S:
        def __init__(self):
            self.n = 0

        def json(self, url):
            if "company_tickers" in url:
                return {"0": {"ticker": "MCO", "cik_str": 1}, "1": {"ticker": "GLD", "cik_str": 2}}
            self.n += 1
            return {"sic": "7323"}
    sec = S()
    m = meta.Meta(sec, client=object())
    m.sector = {"MCO": "ETF·기타", "GLD": "ETF·기타"}                       # 예전에 조회가 실패해 기타로 남은 값
    assert m.sector_for("MCO", "Moodys Corp") == "금융" and m.sector_for("MCO", "Moodys Corp") == "금융" and sec.n == 1
    assert m.sector_for("GLD", "Spdr Gold Tr") == "ETF·기타" and sec.n == 1   # 펀드는 다시 찾지 않는다
    assert m.sector_for(None, "Heineken Holding Nv", "N39338194") == "필수소비재" and m.sector_for(None, "?", "x") == "ETF·기타"
    m.cusip = {"M8769Q102": None, "881624209": "TEVAN", "x": "WBD*"}
    assert m.tickers_for({"M8769Q102", "881624209", "x"}) == {"M8769Q102": "TEVA", "881624209": "TEVA", "x": "WBD"}


def test_notify_diff_only_new_filings():
    import notify
    old = {"investors": [{"id": "a", "name": "A", "period": "2026-06-30"}, {"id": "b", "name": "B", "period": "2026-09-30"}],
           "timeline": [{"url": "u1", "investor": "a", "form": "Form 4", "title": "old"}]}
    new = {"investors": [{"id": "a", "name": "A", "period": "2026-09-30", "counts": {"BUY": 2, "SELL": 1},
                          "positions": [{"label": "신규 편입", "ticker": "NVDA", "value": 5}, {"label": "전량 매도", "ticker": "KO", "prev_value": 3}]},
                         {"id": "b", "name": "B", "period": "2026-09-30", "counts": {}, "positions": []},
                         {"id": "c", "name": "C", "period": "2026-09-30", "counts": {}, "positions": []}],
           "timeline": [{"url": "u1", "investor": "a", "form": "Form 4", "title": "old"}, {"url": "u2", "investor": "b", "form": "SC 13D/A", "title": "지분 변경", "ticker": "XYZ"},
                        {"url": "u3", "investor": "a", "form": "13F-HR", "title": "13F"}]}
    lines = notify.diff_lines(old, new)
    assert len(lines) == 2 and "A 2026 Q3 13F" in lines[0] and "신규 NVDA" in lines[0] and "전량 매도 KO" in lines[0] and "B SC 13D/A" in lines[1] and "(XYZ)" in lines[1]
    assert notify.diff_lines(old, new, only=["b"]) == [lines[1]]
    assert notify.notify(old, new, {"notify": {"telegram": {"enabled": False}}}) == 0


def test_llm_picks_model_by_role(monkeypatch):
    import httpx
    import yaml
    from pathlib import Path
    from llm import Gemini
    cfg = yaml.safe_load(open(Path(__file__).resolve().parent.parent / "config.yaml", encoding="utf-8"))
    seen = []

    def handler(req):
        seen.append(str(req.url).split("/models/")[1].split(":")[0])
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})

    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.delenv("AI_PROFILE", raising=False)
    g = Gemini(cfg, httpx.Client(transport=httpx.MockTransport(handler)))
    g.json_call("s", "u", {}); g.json_call("s", "u", {}, task="insight")
    assert seen == ["gemini-3.8-flash-lite", "gemini-3.8-flash-lite"]          # 테스트 실행: 모두 Flash-Lite
    monkeypatch.setenv("AI_PROFILE", "production")
    seen.clear()
    g = Gemini(cfg, httpx.Client(transport=httpx.MockTransport(handler)))
    g.json_call("s", "u", {}); g.json_call("s", "u", {}, task="insight")
    assert seen == ["gemini-3.8-flash", "gemini-4-hydrogen"]                  # 실제 실행: 수집 Flash, 요약·인사이트 Hydrogen


def test_home_slice_keeps_newest_calls_and_each_investor():
    from datetime import date, timedelta
    today = date(2026, 12, 25)
    day = lambda n: (today - timedelta(days=n)).isoformat()  # noqa: E731
    items = [{"id": f"n{i:03d}", "investor": "buffett", "date": day(i // 5), "calls": []} for i in range(60)]
    items += [{"id": "old1", "investor": "burry", "date": day(50), "calls": []}, {"id": "old2", "investor": "burry", "date": day(51), "calls": []}]
    items += [{"id": "c1", "investor": "buffett", "date": day(20), "calls": [{"ticker": "OXY"}, {"ticker": "OXY"}, {"ticker": "KO"}]},
              {"id": "c2", "investor": "buffett", "date": day(40), "calls": [{"ticker": "OXY"}]}]
    h = home_slice({"generated_at": "g", "ai": "gemini", "items": items}, today, top=10)
    got = [x["id"] for x in h["items"]]
    assert len(got) == 10 + 2 + 2 and {"old1", "old2", "c1", "c2"} <= set(got)
    assert got[0] == "n004" and h["total"] == 64                     # 같은 날은 번호가 큰 것부터 (원래 정렬과 같음)
    assert h["tk"] == {"KO": 1, "OXY": 1}                            # 기사마다 한 번, 30일 안만
    assert sum(len(v) for v in h["ids"].values()) == 61 and day(50) not in h["ids"]
