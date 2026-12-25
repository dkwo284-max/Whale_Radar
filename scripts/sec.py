"""SEC EDGAR 공시 읽기: 13F(분기 보유종목), Form 4(대주주 장내매매), 13D·13G(5% 이상 지분).

모두 공개 데이터이며 키가 필요 없다. 투자자 기관 번호(CIK)의 제출 목록(submissions JSON)에서 출발한다.
"""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta

from common import SEC, log

SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}"
BROWSE = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type={form}&dateb=&owner=include&count=40"
FORMS_13DG = ("SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A", "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G", "SCHEDULE 13G/A")


def filings(sub: dict) -> list[dict]:
    """submissions JSON 의 최근 제출 목록을 행 단위로."""
    r = sub.get("filings", {}).get("recent", {})
    keys = ("accessionNumber", "filingDate", "reportDate", "form", "primaryDocument")
    return [dict(zip(keys, row)) for row in zip(*(r.get(k, []) for k in keys))]


def _strip_ns(xml: str) -> ET.Element:
    """네임스페이스(ns1: 등)를 지워 태그 이름만으로 찾을 수 있게."""
    xml = re.sub(r"^\s*<\?xml[^>]*\?>", "", xml)
    xml = re.sub(r'\sxmlns(:\w+)?="[^"]*"', "", xml)
    xml = re.sub(r'\s\w+:\w+="[^"]*"', "", xml)  # xsi:schemaLocation 같은 접두어 속성
    xml = re.sub(r"<(/?)\w+:", r"<\1", xml)
    return ET.fromstring(xml)


def _t(el: ET.Element | None, path: str, default: str = "") -> str:
    if el is None:
        return default
    x = el.find(path)
    return (x.text or "").strip() if x is not None and x.text else default


def _num(s: str) -> float:
    try:
        return float(s.replace(",", ""))
    except (AttributeError, ValueError):
        return 0.0


# ── 13F ──────────────────────────────────────────────────────

def parse_infotable(xml: str, filed: str = "") -> dict[str, dict]:
    """정보표(informationTable) → CUSIP 별 {issuer, value(USD), shares}. 옵션(PUT/CALL)·채권(PRN) 행은 뺀다.
    2023-01-03 이전 제출분은 금액이 천 달러 단위라 1000 을 곱한다. 그 뒤에도 천 달러 단위로 내는 곳이 있어
    (예: Duquesne, Baupost) 주당 가격 중앙값이 1달러 미만이면 천 달러 단위로 본다."""
    root = _strip_ns(xml)
    mult = 1000 if filed and filed < "2023-01-03" else 1
    out: dict[str, dict] = {}
    for row in root.iter("infoTable"):
        if _t(row, "putCall") or _t(row, "shrsOrPrnAmt/sshPrnamtType", "SH").upper() != "SH":
            continue
        cusip = _t(row, "cusip").upper()
        if not cusip:
            continue
        o = out.setdefault(cusip, {"issuer": _t(row, "nameOfIssuer").title(), "value": 0.0, "shares": 0.0})
        o["value"] += _num(_t(row, "value")) * mult
        o["shares"] += _num(_t(row, "shrsOrPrnAmt/sshPrnamt"))
    if mult == 1:
        prices = sorted(o["value"] / o["shares"] for o in out.values() if o["shares"] > 0 and o["value"] > 0)
        if prices and prices[len(prices) // 2] < 1:
            for o in out.values():
                o["value"] *= 1000
    return out


_SUFFIX = re.compile(r"\s*/\s*[A-Za-z]{2,3}\s*/?\s*$")   # "Bank Of America Corp /De/", "Verisign Inc/Ca" — 등록한 주를 적은 꼬리표
_LEGAL = re.compile(r"\b(inc|incorporated|corp|corporation|company|co|ltd|limited|plc|nv|n v|sa|s a|ag|se|spa|lp|l p|llc|the|new|del|de|cl|class|com|shs|adr|"
                    r"hldgs?|holdings?|grp|group|sponsored)\b")


def clean_name(raw: str) -> str:
    """공시에 적힌 회사 이름 → 화면용. HTML 기호(&amp;)를 풀고, 끝의 등록 주 꼬리표를 뗀다."""
    name = _SUFFIX.sub("", html.unescape(html.unescape(raw or "")).strip())
    return re.sub(r"(?<=[a-z])'S\b", "'s", re.sub(r"\s+", " ", name).title())


def issuer_key(name: str) -> str:
    """같은 회사인지 보려고 이름에서 법인 꼬리말·기호를 뗀 것."""
    n = re.sub(r"[^a-z0-9 ]", " ", html.unescape(name or "").lower())
    return " ".join(_LEGAL.sub(" ", n).split())


def same_company(cur: dict[str, dict], prev: dict[str, dict], name: str = "issuer") -> dict[str, str]:
    """회사 번호(CUSIP)만 바뀐 종목 {새 번호: 옛 번호}: 이름이 같은데 한쪽에만 있는 짝. 본사 이전·주식 병합·ADR 폐지 때 생긴다.
    그대로 두면 '새로 삼'과 '전부 팖'으로 두 번 잡힌다."""
    gone: dict[str, list[str]] = {}
    for c, x in prev.items():
        if c not in cur:
            gone.setdefault(issuer_key(x[name]), []).append(c)
    fresh: dict[str, list[str]] = {}
    for c, x in cur.items():
        if c not in prev:
            fresh.setdefault(issuer_key(x[name]), []).append(c)
    return {cs[0]: gone[k][0] for k, cs in fresh.items() if k and len(cs) == 1 and len(gone.get(k, [])) == 1}


def find_infotable(sec: SEC, cik: int, acc: str) -> str | None:
    base = ARCHIVE.format(cik=cik, acc=acc.replace("-", ""))
    items = sec.json(f"{base}/index.json").get("directory", {}).get("item", [])
    xmls = [i for i in items if i["name"].lower().endswith(".xml") and i["name"].lower() != "primary_doc.xml"]
    if not xmls:
        return None
    best = next((i for i in xmls if "info" in i["name"].lower()), None) or max(xmls, key=lambda i: int(i.get("size") or 0))
    return f"{base}/{best['name']}"


def latest_13f(sec: SEC, cik: int, rows: list[dict]) -> list[dict]:
    """가장 최근 13F-HR 두 건(서로 다른 기준 분기). 정정(/A)은 쓰지 않는다."""
    picked, periods = [], set()
    for f in rows:
        if f["form"] != "13F-HR" or f["reportDate"] in periods:
            continue
        url = find_infotable(sec, cik, f["accessionNumber"])
        if not url:
            continue
        f = {**f, "holdings": parse_infotable(sec.text(url), f["filingDate"]),
             "url": f"{ARCHIVE.format(cik=cik, acc=f['accessionNumber'].replace('-', ''))}/{f['accessionNumber']}-index.htm"}
        picked.append(f)
        periods.add(f["reportDate"])
        if len(picked) == 2:
            break
    return picked


def compare(cur: dict[str, dict], prev: dict[str, dict], threshold: float) -> list[dict]:
    """두 분기 보유 비교 → 종목별 BUY/HOLD/SELL. flow = 수량 변화 × 분기말 주가(추정 순매수)."""
    total = sum(v["value"] for v in cur.values()) or 1
    out = []
    unit = lambda x: x["value"] / x["shares"] if x.get("shares") else 0  # noqa: E731
    # 번호만 바뀐 종목은 옛 번호의 보유를 이어 붙인다 — 한 주 값이 비슷할 때만 (보통주를 팔고 우선주를 산 경우는 다른 종목)
    renamed = {new: old for new, old in same_company(cur, prev).items() if unit(prev[old]) and 0.5 <= unit(cur[new]) / unit(prev[old]) <= 2}
    prev = {c: x for c, x in prev.items() if c not in set(renamed.values())} | {new: prev[old] for new, old in renamed.items()}
    for cusip in set(cur) | set(prev):
        c, p = cur.get(cusip), prev.get(cusip)
        shares, pshares = (c or {}).get("shares", 0.0), (p or {}).get("shares", 0.0)
        value, pvalue = (c or {}).get("value", 0.0), (p or {}).get("value", 0.0)
        price = value / shares if shares else (pvalue / pshares if pshares else 0.0)
        if not pshares:
            sig, label, chg = "BUY", "신규 편입", None
        elif not shares:
            sig, label, chg = "SELL", "전량 매도", -100.0
        else:
            chg = round((shares / pshares - 1) * 100, 1)
            sig, label = ("BUY", "비중 확대") if chg >= threshold else ("SELL", "비중 축소") if chg <= -threshold else ("HOLD", "유지")
        out.append({"cusip": cusip, "issuer": (c or p)["issuer"], "ticker": None, "sector": "",
                    "value": round(value), "prev_value": round(pvalue), "shares": round(shares), "prev_shares": round(pshares),
                    "change_pct": chg, "flow": round((shares - pshares) * price), "signal": sig, "label": label,
                    "weight": round(value / total * 100, 2)})
    return out


# ── Form 4 ───────────────────────────────────────────────────

def parse_form4(xml: str, investor_cik: int) -> dict | None:
    """투자자가 '보고자'인 장내 매매만. 투자자 회사 자체가 발행사인 신고(다른 임원의 매매)는 건너뛴다."""
    root = _strip_ns(xml)
    issuer_cik = int(_t(root, "issuer/issuerCik", "0") or 0)
    owners = {int(_t(o, "reportingOwnerId/rptOwnerCik", "0") or 0) for o in root.iter("reportingOwner")}
    if issuer_cik == investor_cik or investor_cik not in owners:
        return None
    buy = sell = 0.0
    bval = sval = 0.0
    for tx in root.iter("nonDerivativeTransaction"):
        code = _t(tx, "transactionCoding/transactionCode")
        sh = _num(_t(tx, "transactionAmounts/transactionShares/value"))
        px = _num(_t(tx, "transactionAmounts/transactionPricePerShare/value"))
        if code == "P":
            buy += sh
            bval += sh * px
        elif code == "S":
            sell += sh
            sval += sh * px
    name = clean_name(_t(root, "issuer/issuerName"))
    ticker = _t(root, "issuer/issuerTradingSymbol").upper() or None
    if ticker in ("NONE", "N/A", "NA", "-"):   # 상장 기호가 없는 회사(비상장 펀드 등)
        ticker = None
    if buy >= sell and buy:
        return {"ticker": ticker, "issuer": name, "signal": "BUY", "title": f"{name} 장내 매수", "sh": round(buy), "usd": round(bval),
                "detail": f"{buy:,.0f}주 매수" + (f" · 평균 ${bval / buy:,.2f}" if bval else "")}
    if sell:
        return {"ticker": ticker, "issuer": name, "signal": "SELL", "title": f"{name} 장내 매도", "sh": round(sell), "usd": round(sval),
                "detail": f"{sell:,.0f}주 매도" + (f" · 평균 ${sval / sell:,.2f}" if sval else "")}
    return {"ticker": ticker, "issuer": name, "signal": None, "title": f"{name} 지분 변동", "detail": "장내 매매가 아닌 변동(증여·전환 등)"}


def form4_xml_url(cik: int, f: dict) -> str:
    doc = f["primaryDocument"].split("/")[-1]  # xslF345X05/xxx.xml → xxx.xml (원본 XML)
    return f"{ARCHIVE.format(cik=cik, acc=f['accessionNumber'].replace('-', ''))}/{doc}"


# ── 13D · 13G ────────────────────────────────────────────────

def parse_index_parties(page: str) -> dict:
    """공시 목차 페이지에서 (Subject)·(Filed by) 회사 이름과 CIK."""
    out = {}
    for name, role, cik in re.findall(r'class="companyName">\s*([^<(]+?)\s*\((Subject|Filed by|Reporting)\)[\s\S]*?CIK[^\d]*(\d{4,10})', page):
        out.setdefault(role, {"name": clean_name(name), "cik": int(cik)})
    return out


_PCT_TAG = re.compile(r"^(percentOfClass|classPercent|percentOfClassRepresented\w*)$", re.I)
_SH_TAG = re.compile(r"^(aggregateAmountOwned|reportingPersonBeneficiallyOwnedAggregateNumberOfShares|aggregateAmountBeneficiallyOwned)$", re.I)
_NUM = re.compile(r"^\s*(?:less than|approximately|approx\.?|<|~)?\s*(\d[\d,]*(?:\.\d+)?)\s*%?\s*$", re.I)
_PCT_HTML = re.compile(r"percent\s+of\s+class\s+represented[\s\S]{0,260}?(\d{1,3}(?:\.\d+)?)\s*%", re.I)


def stake_cells(doc: str) -> list[tuple[bool, str]]:
    """정해진 양식(XML)에서 지분율 칸(True)과 주식 수 칸(False)의 글."""
    return [(bool(_PCT_TAG.match(el.tag)), el.text or "") for el in _strip_ns(doc).iter() if _PCT_TAG.match(el.tag) or _SH_TAG.match(el.tag)]


def _is_form(doc: str) -> bool:
    return doc.lstrip()[:5].lower().startswith("<?xml") or "<edgarsubmission" in doc[:2000].lower()


def parse_stake(doc: str) -> dict:
    """13D·13G 본문에서 지분율(%)과 주식 수. 2024-12 부터 정해진 양식(XML)으로 내고, 그 전 문서는 글에서 찾는다.
    여러 명이 함께 낸 신고는 가장 큰 값(모회사·대표자)을 쓴다. 못 찾으면 None.
    같은 칸에 숫자 대신 문장을 적은 신고가 있다('As of June 30, 2026 … 0%') → 숫자만 적힌 칸을 먼저 믿고, 없을 때만 문장 속 'N%' 를 쓴다."""
    pct: list[float] = []
    sh: list[float] = []
    said: list[float] = []
    if _is_form(doc):
        for is_pct, text in stake_cells(doc):
            m = _NUM.match(text)
            if not m:
                said += [float(x) for x in re.findall(r"(\d{1,3}(?:\.\d+)?)\s*%", text)] if is_pct else []
                continue
            v = float(m.group(1).replace(",", ""))
            if not is_pct:
                sh.append(v)
            elif v <= 100:
                pct.append(v)
        pct = pct or [x for x in said if x <= 100]
    else:
        text = html.unescape(re.sub(r"<[^>]+>", " ", doc))
        pct = [float(x) for x in _PCT_HTML.findall(text) if float(x) <= 100]
    top, n = max(pct) if pct else None, round(max(sh)) if sh else None
    return {"pct": top, "sh": None if top and n == 0 else n}   # 지분은 있는데 0주라고 적힌 칸은 믿지 않는다


def stake_event(form: str, subject: dict, now: dict, before: dict | None) -> dict:
    """지분율을 읽은 13D·13G 신고 → '6.1% → 7.4%'. before = 같은 회사에 대한 직전 신고."""
    name, pct, was = subject["name"], now["pct"], (before or {}).get("pct")
    kind = "경영 참여 목적(13D)" if "13D" in form else "단순 투자 목적(13G)"
    ev = {"issuer": name, "pct": pct, "prev_pct": was, "signal": None}
    if now.get("sh") is not None:
        ev["sh"] = now["sh"]
    gone = "지분 모두 정리"
    if pct == 0 and now.get("sh"):   # 비율은 0% 로 적었지만 몇 주가 남은 신고
        ev["left"], gone = True, "지분 거의 모두 정리"
    if was is None:
        if pct == 0:
            ev.update(signal="SELL", title=f"{name} {gone} (0%)")
        elif form.endswith("/A"):
            ev["title"] = f"{name} 지분 {pct:g}% 신고"
        else:
            ev.update(signal="BUY", title=f"{name} 지분 {pct:g}% 취득")
        ev["detail"] = kind
        return ev
    d = round(pct - was, 2)
    if pct == 0:
        ev.update(signal="SELL", title=f"{name} {gone} ({was:g}% → 0%)")
    elif abs(d) < 0.1:
        ev["title"] = f"{name} 지분 {pct:g}% 유지"
    else:
        # 비율은 회사가 주식을 더 찍거나 자사주를 사도 움직인다. 주식 수가 함께 움직였을 때만 산 것·판 것으로 본다.
        r = now["sh"] / before["sh"] - 1 if now.get("sh") and before.get("sh") else None
        ev["title"] = f"{name} 지분 {was:g}% → {pct:g}%"
        if r is None or r * d > 0 and abs(r) >= 0.005:
            ev["signal"] = "BUY" if d > 0 else "SELL"
        elif abs(r) < 0.005:
            ev["same_sh"] = True
    ev["detail"] = f"{kind} · 직전 신고 {before['d']}" + (f" · {d:+.1f}%p" if abs(d) >= 0.1 else "") + (" · 주식 수는 그대로" if ev.get("same_sh") else "")
    return ev


def event_from_13dg(form: str, subject: dict) -> dict:
    name = subject["name"]
    amend = form.endswith("/A")
    if amend:
        return {"issuer": name, "signal": None, "title": f"{name} 지분 변동 신고",
                "detail": "13D는 경영 참여 목적, 13G는 단순 투자 목적 신고 (정정)"}
    active = "13D" in form
    return {"issuer": name, "signal": "BUY", "title": f"{name} 5% 이상 지분 취득" + ("(경영 참여 가능)" if active else "(단순 투자)"),
            "detail": "13D는 경영 참여 목적, 13G는 단순 투자 목적 신고"}


def doc_url(cik: int, f: dict) -> str:
    """신고 본문 주소. 정해진 양식은 화면용(xsl…/primary_doc.xml)이 아니라 원본 XML 을 읽는다."""
    return f"{ARCHIVE.format(cik=cik, acc=f['accessionNumber'].replace('-', ''))}/{f['primaryDocument'].split('/')[-1]}"


def read_stake(sec: SEC, cik: int, f: dict, seen: dict) -> dict | None:
    """13D·13G 한 건 {d, f, s: 대상 회사 CIK, n: 이름, pct, sh}. 한 번 읽은 것은 seen(cache/stakes.json)에 남겨 다시 받지 않는다."""
    acc = f["accessionNumber"]
    if acc not in seen:
        base = ARCHIVE.format(cik=cik, acc=acc.replace("-", ""))
        subj = parse_index_parties(sec.text(f"{base}/{acc}-index.htm")).get("Subject")
        row = {"d": f["filingDate"], "f": f["form"], "s": subj["cik"] if subj else None, "n": subj["name"] if subj else "", "pct": None, "sh": None}
        if subj and subj["cik"] != cik:   # 투자자 회사 자체에 대한 남의 신고는 본문을 읽지 않는다
            try:
                doc = sec.text(doc_url(cik, f))
                row.update(parse_stake(doc))
                if row["pct"] is None or row["pct"] and row["sh"] is None:   # 양식이 바뀌었거나 드문 신고 — 원문 칸을 기록에 남겨 확인한다
                    log.info("stake %s (%s) %s: pct %s, shares %s %s", acc, f["form"], row["n"], row["pct"], row["sh"],
                             [("%" if p else "sh") + "=" + " ".join(x.split())[:110] for p, x in stake_cells(doc)][:14] if _is_form(doc) else "no form")
            except Exception as e:  # noqa: BLE001 — 본문을 못 읽어도 신고 자체는 보여 준다
                log.warning("stake %s: %s", acc, e)
        seen[acc] = row
    row = seen[acc]
    return row if row["s"] and row["s"] != cik else None


def events(sec: SEC, cik: int, rows: list[dict], days: int, limit: int, ticker_of_cik: dict[int, str], seen: dict | None = None,
           history_days: int = 730, budget: list[int] | None = None) -> list[dict]:
    """최근 days 일 Form 4·13D/G 를 타임라인 항목으로 (최대 limit 건).
    13D/G 는 같은 회사에 대한 직전 신고를 찾아 지분율 변화를 적는다 — 직전 신고는 history_days 안에서, 한 번 실행에 budget 건까지만 새로 읽는다."""
    seen = {} if seen is None else seen
    budget = [0] if budget is None else budget
    since = (date.today() - timedelta(days=days)).isoformat()
    oldest = (date.today() - timedelta(days=history_days)).isoformat()
    dg = [f for f in rows if f["form"] in FORMS_13DG and f["filingDate"] >= oldest]   # 최신 순
    out, read = [], 0
    for f in rows:
        if f["filingDate"] < since:
            break
        if read >= limit:
            break
        form = f["form"]
        try:
            if form == "4":
                read += 1
                ev = parse_form4(sec.text(form4_xml_url(cik, f)), cik)
                if not ev:
                    continue
                form_label = "Form 4"
            elif form in FORMS_13DG:
                read += 1
                row = read_stake(sec, cik, f, seen)
                if not row:
                    continue
                subj, form_label = {"name": row["n"], "cik": row["s"]}, form.replace("SCHEDULE ", "SC ")
                if row["pct"] is None:
                    ev = event_from_13dg(form, subj)
                else:
                    # 첫 신고(정정이 아닌 것)는 이미 읽어 둔 것에서만 직전 신고를 찾는다 — 없는 것을 찾느라 옛 신고를 다 읽지 않게
                    ev = stake_event(form, subj, row, _before(sec, cik, f, row["s"], dg, seen, budget if form.endswith("/A") else [0]))
                ev["ticker"] = ticker_of_cik.get(row["s"])
            else:
                continue
        except Exception as e:  # noqa: BLE001 — 한 건 실패로 전체를 멈추지 않게
            log.warning("filing %s %s failed: %s", form, f["accessionNumber"], e)
            continue
        out.append({"date": f["filingDate"], "form": form_label, **ev,
                    "url": f"{ARCHIVE.format(cik=cik, acc=f['accessionNumber'].replace('-', ''))}/{f['accessionNumber']}-index.htm"})
    return out


def _before(sec: SEC, cik: int, f: dict, subject: int, dg: list[dict], seen: dict, budget: list[int]) -> dict | None:
    """같은 회사에 대한 직전 13D·13G (지분율을 읽은 것). dg 는 최신 순이라 f 뒤쪽이 더 옛날 신고다."""
    i = next((k for k, x in enumerate(dg) if x["accessionNumber"] == f["accessionNumber"]), None)
    for old in dg[i + 1:] if i is not None else []:
        if old["accessionNumber"] not in seen:
            if budget[0] <= 0:
                return None   # 다음 실행에서 이어 읽는다
            budget[0] -= 1
        try:
            row = read_stake(sec, cik, old, seen)
        except Exception as e:  # noqa: BLE001
            log.warning("older stake %s failed: %s", old["accessionNumber"], e)
            continue
        if row and row["s"] == subject and row["pct"] is not None:
            return row
    return None
