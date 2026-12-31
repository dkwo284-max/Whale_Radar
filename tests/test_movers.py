import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build_movers as B  # noqa: E402
from perf import Series  # noqa: E402


def test_moves_use_common_last_day():
    px = {"A": Series(["2026-12-29", "2026-12-30"], [100.0, 105.0]), "B": Series(["2026-12-29", "2026-12-30"], [50.0, 49.0]),
          "OLD": Series(["2026-12-20", "2026-12-22"], [1.0, 2.0]), "SPLIT": Series(["2026-12-29", "2026-12-30"], [10.0, 100.0])}
    day, mv = B.moves(px)
    assert day == "2026-12-30" and mv == {"A": [105.0, 5.0], "B": [49.0, -2.0]}


def test_universe_and_names():
    d = {"investors": [{"positions": [{"ticker": "AAPL", "issuer": "Apple Inc", "shares": 1}, {"ticker": "N/A", "issuer": "x", "shares": 1}]}, {"stale": True, "positions": [{"ticker": "AAPL", "issuer": "Apple Inc", "shares": 1}]}]}
    ts, names, held = B.universe(d, {"t": {"GOOD": {}}})
    assert "GOOD" in ts and "N/A" not in ts and held == {"AAPL": 1}
    assert B.short_name("Meta Platforms Inc") == "Meta Platforms" and B.short_name("COCA COLA CO") == "COCA COLA"


def test_headlines_skip_generic_and_stop_when_blocked():
    from email.utils import format_datetime
    from datetime import datetime, timezone
    now = format_datetime(datetime.now(timezone.utc))
    item = lambda t: f"<item><title>{t} - Src</title><link>https://n/{len(t)}</link><pubDate>{now}</pubDate><source url='https://s'>Src</source></item>"   # noqa: E731
    xml = "<rss version='2.0'><channel><title>x</title>" + item("Acme stock price today") + item("Big fund trims position in Acme shares") + item("Why Acme shares plunged after guidance cut") + item("Other news") + "</channel></rss>"
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=xml)))
    out = B.headlines(["ACM"], {"ACM": "Acme Inc"}, c, lambda s: None)
    assert [x["t"] for x in out["ACM"]] == ["Why Acme shares plunged after guidance cut"]
    n = []
    c = httpx.Client(transport=httpx.MockTransport(lambda r: (n.append(1), httpx.Response(429))[1]))
    assert B.headlines(list("ABCDEFGH"), {}, c, lambda s: None) == {} and len(n) == 4


class L:
    enabled = True

    def json_call(self, *a, **k):
        return {"items": [{"id": "0", "ko": "애크미 5% 급락"}, {"id": "1", "ko": "애크미 7% 급락"}]}


def test_translate_rejects_new_numbers():
    news = {"A": [{"t": "Acme falls 5%"}, {"t": "Acme falls 6%"}]}
    B.translate(news, L())
    assert news["A"][0]["ko"] and "ko" not in news["A"][1]


def test_reason_needs_the_same_direction_and_size():
    r = B.reason
    assert r("Why Are Conduent Shares Up 34% After a Funding Deal?", "x", -7.5) == 0        # 반대 방향
    assert r("Lucid Stock Falls 1.4%", "x", -4.6) == 0 and r("Archer Stock Drops 65% as Cash Burn", "x", -4.6) == 0   # 다른 날·긴 기간
    assert r("Skydance retreats 7% as peers trade lower", "Seeking Alpha", -6.3) == 3
    assert r("TeraWulf Shares Drop After CEO Stock Sale", "Benzinga", -7.7) == 3 and r("Shares drop after sale", "MarketBeat", -7.7) == 0
    assert r("ASTS Dec 2028 70.000 call interactive stock chart", "Yahoo", -4.8) == 0
    assert r("Tesla to recall 100,000 cars", "Reuters", -5) == 1 and r("Tesla to recall 100,000 cars", "Blog", -5) == 0
