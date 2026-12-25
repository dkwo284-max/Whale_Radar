import re

from sec import clean_name, compare, event_from_13dg, events, parse_form4, parse_index_parties, parse_infotable, parse_stake, same_company, stake_event

INFO = """<?xml version="1.0" encoding="UTF-8"?>
<ns1:informationTable xmlns:ns1="http://www.sec.gov/edgar/document/thirteenf/informationtable" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
 <ns1:infoTable><ns1:nameOfIssuer>APPLE INC</ns1:nameOfIssuer><ns1:titleOfClass>COM</ns1:titleOfClass><ns1:cusip>037833100</ns1:cusip>
  <ns1:value>1000000</ns1:value><ns1:shrsOrPrnAmt><ns1:sshPrnamt>5000</ns1:sshPrnamt><ns1:sshPrnamtType>SH</ns1:sshPrnamtType></ns1:shrsOrPrnAmt></ns1:infoTable>
 <ns1:infoTable><ns1:nameOfIssuer>APPLE INC</ns1:nameOfIssuer><ns1:cusip>037833100</ns1:cusip>
  <ns1:value>200000</ns1:value><ns1:shrsOrPrnAmt><ns1:sshPrnamt>1000</ns1:sshPrnamt><ns1:sshPrnamtType>SH</ns1:sshPrnamtType></ns1:shrsOrPrnAmt></ns1:infoTable>
 <ns1:infoTable><ns1:nameOfIssuer>APPLE INC</ns1:nameOfIssuer><ns1:cusip>037833100</ns1:cusip><ns1:putCall>Put</ns1:putCall>
  <ns1:value>999</ns1:value><ns1:shrsOrPrnAmt><ns1:sshPrnamt>9</ns1:sshPrnamt><ns1:sshPrnamtType>SH</ns1:sshPrnamtType></ns1:shrsOrPrnAmt></ns1:infoTable>
</ns1:informationTable>"""


def test_parse_infotable_aggregates_and_skips_options():
    h = parse_infotable(INFO, "2026-08-14")
    assert h == {"037833100": {"issuer": "Apple Inc", "value": 1200000.0, "shares": 6000.0}}
    assert parse_infotable(INFO, "2022-11-14")["037833100"]["value"] == 1200000000.0   # 천 달러 단위 시절
    thousands = INFO.replace("<ns1:value>1000000</ns1:value>", "<ns1:value>1000</ns1:value>").replace("<ns1:value>200000</ns1:value>", "<ns1:value>200</ns1:value>")
    assert parse_infotable(thousands, "2026-08-14")["037833100"]["value"] == 1200000.0   # 2023 이후에도 천 달러 단위로 낸 경우


def test_compare_signals():
    cur = {"A": {"issuer": "A", "value": 110, "shares": 11}, "B": {"issuer": "B", "value": 100, "shares": 10},
           "N": {"issuer": "N", "value": 50, "shares": 5}}
    prev = {"A": {"issuer": "A", "value": 100, "shares": 10}, "B": {"issuer": "B", "value": 102, "shares": 10.2},
            "S": {"issuer": "S", "value": 80, "shares": 8}}
    got = {p["cusip"]: p for p in compare(cur, prev, 5)}
    assert (got["A"]["signal"], got["A"]["label"], got["A"]["change_pct"], got["A"]["flow"]) == ("BUY", "비중 확대", 10.0, 10)
    assert got["B"]["signal"] == "HOLD" and got["N"]["label"] == "신규 편입" and got["N"]["change_pct"] is None
    assert (got["S"]["signal"], got["S"]["label"], got["S"]["value"], got["S"]["flow"]) == ("SELL", "전량 매도", 0, -80)
    assert round(sum(p["weight"] for p in got.values())) == 100


F4 = """<?xml version="1.0"?><ownershipDocument>
 <issuer><issuerCik>0000797468</issuerCik><issuerName>OCCIDENTAL PETROLEUM CORP</issuerName><issuerTradingSymbol>OXY</issuerTradingSymbol></issuer>
 <reportingOwner><reportingOwnerId><rptOwnerCik>0001067983</rptOwnerCik></reportingOwnerId></reportingOwner>
 <nonDerivativeTable>
  <nonDerivativeTransaction><transactionCoding><transactionCode>P</transactionCode></transactionCoding>
   <transactionAmounts><transactionShares><value>1000000</value></transactionShares><transactionPricePerShare><value>46.00</value></transactionPricePerShare></transactionAmounts></nonDerivativeTransaction>
  <nonDerivativeTransaction><transactionCoding><transactionCode>P</transactionCode></transactionCoding>
   <transactionAmounts><transactionShares><value>250000</value></transactionShares><transactionPricePerShare><value>46.50</value></transactionPricePerShare></transactionAmounts></nonDerivativeTransaction>
 </nonDerivativeTable></ownershipDocument>"""


def test_parse_form4_buy_and_issuer_filter():
    ev = parse_form4(F4, 1067983)
    assert ev["signal"] == "BUY" and ev["ticker"] == "OXY" and ev["detail"] == "1,250,000주 매수 · 평균 $46.10"
    assert parse_form4(F4, 797468) is None      # 투자자가 발행사인 신고
    assert parse_form4(F4, 1336528) is None     # 투자자가 보고자가 아님


IDX = """<div class="companyInfo"><span class="companyName">UBER TECHNOLOGIES, INC (Subject)
 <acronym title="Central Index Key">CIK</acronym>: <a href="/cgi-bin/browse-edgar?CIK=0001543151">0001543151 (see all company filings)</a></span></div>
<div class="companyInfo"><span class="companyName">PERSHING SQUARE CAPITAL MANAGEMENT, L.P. (Filed by)
 <acronym title="Central Index Key">CIK</acronym>: <a href="/cgi-bin/browse-edgar?CIK=0001336528">0001336528 (see all company filings)</a></span></div>"""


def test_parse_index_parties_and_event():
    p = parse_index_parties(IDX)
    assert p["Subject"] == {"name": "Uber Technologies, Inc", "cik": 1543151} and p["Filed by"]["cik"] == 1336528
    assert event_from_13dg("SC 13D", p["Subject"])["title"] == "Uber Technologies, Inc 5% 이상 지분 취득(경영 참여 가능)"
    assert event_from_13dg("SCHEDULE 13G/A", p["Subject"])["signal"] is None


# ── 이름 정리 · 회사 번호 변경 · 지분율 (2026-12) ─────────────

def test_clean_name_unescapes_and_drops_state_suffix():
    assert clean_name("TELEPHONE &amp; DATA SYSTEMS INC /DE/") == "Telephone & Data Systems Inc"
    assert clean_name("TELEPHONE &amp;amp; DATA SYSTEMS INC /DE/") == "Telephone & Data Systems Inc"
    assert clean_name("VERISIGN INC/CA") == "Verisign Inc" and clean_name("Pershing Square SPARC Holdings, Ltd./DE") == "Pershing Square Sparc Holdings, Ltd."
    assert clean_name("MCDONALD'S CORP") == "Mcdonald's Corp" and clean_name("QUAD/GRAPHICS, INC.") == "Quad/Graphics, Inc."
    idx = IDX.replace("UBER TECHNOLOGIES, INC", "TELEPHONE &amp; DATA SYSTEMS INC /DE/")
    assert parse_index_parties(idx)["Subject"]["name"] == "Telephone & Data Systems Inc"


def test_compare_joins_a_company_whose_number_changed():
    """테바: ADR 이 없어지고 보통주로 바뀌어 번호가 달라짐 — '새로 삼 + 전부 팖'이 아니라 비중 변화로."""
    prev = {"881624209": {"issuer": "Teva Pharmaceutical Inds Ltd", "value": 3400, "shares": 100}, "116794108": {"issuer": "Bruker Corp", "value": 1000, "shares": 25}}
    cur = {"M8769Q102": {"issuer": "Teva Pharmaceutical Inds Ltd", "value": 5940, "shares": 150}, "116794207": {"issuer": "Bruker Corp", "value": 1300, "shares": 5}}
    got = {p["cusip"]: p for p in compare(cur, prev, 5)}
    assert set(got) == {"M8769Q102", "116794108", "116794207"}
    assert (got["M8769Q102"]["label"], got["M8769Q102"]["change_pct"], got["M8769Q102"]["prev_value"]) == ("비중 확대", 50.0, 3400)
    assert got["116794207"]["label"] == "신규 편입" and got["116794108"]["label"] == "전량 매도"   # 보통주 → 우선주는 다른 종목(한 주 값이 크게 다름)
    assert same_company({"a": {"issuer": "X Corp"}, "b": {"issuer": "X Inc"}}, {"c": {"issuer": "X Ltd"}}) == {}   # 짝이 하나로 정해지지 않으면 잇지 않는다


G13 = """<?xml version="1.0" encoding="UTF-8"?><edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13g"><formData>
 <coverPageHeaderReportingPersonDetails><reportingPersonName>A</reportingPersonName>
  <reportingPersonBeneficiallyOwnedAggregateNumberOfShares>41000000.00</reportingPersonBeneficiallyOwnedAggregateNumberOfShares><classPercent>6.3</classPercent></coverPageHeaderReportingPersonDetails>
 <coverPageHeaderReportingPersonDetails><reportingPersonName>B</reportingPersonName>
  <reportingPersonBeneficiallyOwnedAggregateNumberOfShares>1000000</reportingPersonBeneficiallyOwnedAggregateNumberOfShares><classPercent>0.2</classPercent></coverPageHeaderReportingPersonDetails>
</formData></edgarSubmission>"""
D13 = """<?xml version="1.0" encoding="UTF-8"?><edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13D"><formData><reportingPersons><reportingPersonInfo>
 <aggregateAmountOwned>12,345,678.00</aggregateAmountOwned><percentOfClass>14.1</percentOfClass></reportingPersonInfo></reportingPersons></formData></edgarSubmission>"""


def test_parse_stake_reads_new_forms_and_old_pages():
    assert parse_stake(G13) == {"pct": 6.3, "sh": 41000000}
    assert parse_stake(D13) == {"pct": 14.1, "sh": 12345678}
    old = "<html><p>PERCENT OF CLASS REPRESENTED BY AMOUNT IN ROW (9)</p><p>7.25%</p><p>TYPE OF REPORTING PERSON</p></html>"
    assert parse_stake(old)["pct"] == 7.25 and parse_stake("<html>nothing</html>") == {"pct": None, "sh": None}


def test_parse_stake_does_not_read_dates_as_percent():
    """글렌뷰의 정리 신고: 넷째 항목 칸에 문장을 적음 → 'June 30' 의 30 을 지분율로 읽으면 안 된다."""
    said = "<item4><classPercent>As of June 30, 2026, each Reporting Person may be deemed to own approximately {}% of the Shares.</classPercent></item4></formData>"
    doc = G13.replace("41000000.00", "0").replace("1000000<", "0<").replace(">6.3<", ">0<").replace(">0.2<", ">0.0<")
    assert parse_stake(doc.replace("</formData>", said.format("0"))) == {"pct": 0.0, "sh": 0}
    only = re.sub(r"<classPercent>[\d.]+</classPercent>", "", G13).replace("</formData>", said.format("7.5"))
    assert parse_stake(only)["pct"] == 7.5
    assert parse_stake(doc.replace(">0.0<", ">8.38<")) == {"pct": 8.38, "sh": None}                     # 0주인데 8.38% → 주식 수는 모르는 것으로


def test_stake_percent_moves_without_a_trade():
    """아이칸의 CVI: 주식 수는 그대로인데 회사가 주식을 더 발행해 비율만 낮아짐 → 매도가 아니다."""
    s = {"name": "Cvr Energy Inc", "cik": 1}
    ev = stake_event("SCHEDULE 13D/A", s, {"pct": 58.0, "sh": 71201875}, {"pct": 64.1, "sh": 71201875, "d": "2026-11-06"})
    assert ev["signal"] is None and ev["same_sh"] and ev["title"].endswith("64.1% → 58%") and "주식 수는 그대로" in ev["detail"]
    assert stake_event("SCHEDULE 13D/A", s, {"pct": 9.8, "sh": 64}, {"pct": 8.7, "sh": 57, "d": "x"})["signal"] == "BUY"
    assert stake_event("SCHEDULE 13D/A", s, {"pct": 6.0, "sh": 10}, {"pct": 5.0, "sh": 100, "d": "x"})["signal"] is None   # 병합처럼 방향이 엇갈리면 말하지 않는다
    assert stake_event("SCHEDULE 13G/A", s, {"pct": 0.0, "sh": 0}, None)["signal"] == "SELL"
    assert "지분 거의 모두 정리 (6.67% → 0%)" in stake_event("SCHEDULE 13G/A", s, {"pct": 0.0, "sh": 611}, {"pct": 6.67, "sh": 7119390, "d": "x"})["title"]


def test_stake_event_shows_the_change():
    s = {"name": "Uber Technologies, Inc", "cik": 1}
    ev = stake_event("SCHEDULE 13G/A", s, {"pct": 7.4, "sh": 10}, {"pct": 6.1, "d": "2026-08-14"})
    assert (ev["signal"], ev["title"]) == ("BUY", "Uber Technologies, Inc 지분 6.1% → 7.4%") and "+1.3%p" in ev["detail"] and "2026-08-14" in ev["detail"]
    assert stake_event("SCHEDULE 13D/A", s, {"pct": 0.0, "sh": 0}, {"pct": 9.0, "d": "2026-08-14"})["signal"] == "SELL"
    assert stake_event("SCHEDULE 13G/A", s, {"pct": 5.0, "sh": 1}, {"pct": 5.05, "d": "x"})["title"].endswith("5% 유지")
    first = stake_event("SCHEDULE 13G", s, {"pct": 5.2, "sh": 1}, None)
    assert first["signal"] == "BUY" and first["title"].endswith("지분 5.2% 취득")
    assert stake_event("SCHEDULE 13G/A", s, {"pct": 5.2, "sh": 1}, None)["signal"] is None   # 직전 신고를 모르면 방향을 말하지 않는다


class FakeSEC:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def text(self, url):
        self.calls.append(url)
        return next(v for k, v in self.pages.items() if url.endswith(k))


def test_events_compares_with_the_previous_filing_and_reads_each_once():
    from datetime import date, timedelta
    day = lambda n: (date.today() - timedelta(days=n)).isoformat()  # noqa: E731
    row = lambda acc, n, form: {"accessionNumber": acc, "filingDate": day(n), "form": form, "primaryDocument": "xslSCHEDULE_13G_X01/primary_doc.xml"}  # noqa: E731
    rows = [row("0-26-3", 3, "SCHEDULE 13G/A"), row("0-26-2", 200, "SCHEDULE 13G/A"), row("0-25-1", 400, "SCHEDULE 13G")]
    pages = {"0-26-3-index.htm": IDX, "0-26-2-index.htm": IDX, "0-25-1-index.htm": IDX,
             "0263/primary_doc.xml": G13, "0262/primary_doc.xml": G13.replace("6.3", "5.1"), "0251/primary_doc.xml": G13.replace("6.3", "9.9")}
    sec, seen = FakeSEC(pages), {}
    evs = events(sec, 1336528, rows, 180, 10, {1543151: "UBER"}, seen, budget=[5])
    assert len(evs) == 1 and evs[0]["title"] == "Uber Technologies, Inc 지분 5.1% → 6.3%" and evs[0]["ticker"] == "UBER" and evs[0]["form"] == "SC 13G/A"
    n = len(sec.calls)
    assert set(seen) == {"0-26-3", "0-26-2"} and n == 4                                   # 바로 앞 신고까지만 읽는다
    assert events(sec, 1336528, rows, 180, 10, {}, seen, budget=[5])[0]["prev_pct"] == 5.1 and len(sec.calls) == n   # 두 번째 실행은 다시 받지 않는다
    assert events(FakeSEC(pages), 1336528, rows, 180, 10, {}, {}, budget=[0])[0]["title"].endswith("지분 6.3% 신고")   # 이번 몫을 다 쓰면 다음 실행에서
