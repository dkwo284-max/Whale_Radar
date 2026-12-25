"""종목 정보: 13F 의 CUSIP → 티커(OpenFIGI, 키 불필요), 티커 → 섹터(SEC 업종코드 SIC). 결과는 cache/ 에 쌓아 다시 묻지 않는다."""
from __future__ import annotations

import re
import time

import httpx

from common import CACHE, SEC, log, read_json, write_json

FIGI = "https://api.openfigi.com/v3/mapping"
TICKERS = "https://www.sec.gov/files/company_tickers.json"

# SEC 업종코드 분류와 GICS 가 다른 대표 종목은 직접 지정
SECTOR_OVERRIDE = {
    "GOOGL": "커뮤니케이션", "GOOG": "커뮤니케이션", "META": "커뮤니케이션", "NFLX": "커뮤니케이션", "DIS": "커뮤니케이션",
    "AMZN": "경기소비재", "TSLA": "경기소비재", "COST": "필수소비재", "WMT": "필수소비재", "V": "금융", "MA": "금융",
    "PYPL": "금융", "UBER": "산업재", "BRK.B": "금융", "BRK.A": "금융", "ABNB": "경기소비재", "DHR": "헬스케어", "HTZ": "산업재",
}
# 티커가 없는 해외 상장 주식의 업종 (13F 에 이름만 나오는 것)
SECTOR_BY_CUSIP = {
    "H25662182": "경기소비재", "N39338194": "필수소비재", "L31839134": "헬스케어", "F72027109": "필수소비재", "B639CJ108": "필수소비재",
    "T3508H102": "경기소비재", "K3008M105": "헬스케어", "X4550J108": "산업재", "K03294137": "헬스케어", "G8402N125": "경기소비재",
    "B5783H102": "필수소비재", "F58149133": "필수소비재", "H49983176": "필수소비재", "D2617N114": "경기소비재", "D6349P107": "산업재",
    "E52619108": "산업재", "E8S64T107": "필수소비재", "N24565108": "필수소비재",
}
_FUND = re.compile(r"\b(etf|etfs|trust|trusts|tr|fund|funds|fds|index|ishares|spdr|vanguard|proshares|direxion|invesco|vaneck|global x|ark)\b", re.I)


def sic_sector(sic: int | None, name: str = "") -> str:
    """SEC SIC 업종코드 → 한국어 섹터 (GICS 에 가깝게 근사)."""
    if not sic:
        return "ETF·기타"
    s = int(sic)
    if 1300 <= s <= 1399 or 2900 <= s <= 2999 or s in (4610, 4612, 4613, 4922, 4923):
        return "에너지"
    if 2830 <= s <= 2836 or 3840 <= s <= 3851 or 8000 <= s <= 8099 or s in (5122, 6324, 8731):
        return "헬스케어"
    if 4800 <= s <= 4899 or 2700 <= s <= 2799 or 7810 <= s <= 7841 or s in (7812, 7822):
        return "커뮤니케이션"
    if 3570 <= s <= 3579 or 3600 <= s <= 3699 or 3670 <= s <= 3679 or 7370 <= s <= 7379 or s in (3825, 3826, 3827, 3829):
        return "IT"
    if 4900 <= s <= 4949 or 4960 <= s <= 4991:
        return "유틸리티"
    if s in (6798,) or 6500 <= s <= 6553:
        return "부동산"
    if 6000 <= s <= 6799 or 7320 <= s <= 7323:   # 7320~7323 신용평가·신용정보 (무디스, S&P 글로벌)
        return "ETF·기타" if s in (6221, 6726) else "금융"
    if 100 <= s <= 999 or 2000 <= s <= 2199 or 2840 <= s <= 2844 or 5400 <= s <= 5499 or s in (5141, 5149, 5331, 5399, 5912):
        return "필수소비재"
    if 1000 <= s <= 1499 or 2400 <= s <= 2450 or 2600 <= s <= 2699 or 3050 <= s <= 3089 or 2800 <= s <= 2829 or 2850 <= s <= 2899 or 3200 <= s <= 3399:
        return "소재"
    if 2451 <= s <= 2599 or s in (3011, 3873) or 7500 <= s <= 7699 or 3910 <= s <= 3999 or 5000 <= s <= 5999 or 7000 <= s <= 7299 or 7900 <= s <= 7999 or 2200 <= s <= 2399 or 3711 <= s <= 3716 or s in (3021, 3140, 3630, 3651, 3942, 3944, 3949, 8200):
        return "경기소비재"
    if 7330 <= s <= 7369 or 3820 <= s <= 3829 or 1500 <= s <= 1799 or 3400 <= s <= 3569 or 3580 <= s <= 3599 or 3700 <= s <= 3799 or 4000 <= s <= 4799 or 4950 <= s <= 4959 or 7380 <= s <= 7389 or 8700 <= s <= 8748 or s == 3812:
        return "산업재"
    return "ETF·기타"


def figi_lookup(cusips: list[str], client: httpx.Client, pause: float = 2.6) -> dict[str, str | None]:
    """OpenFIGI: CUSIP 10개씩, 키 없이 분당 25회까지. 미국 상장 보통주 티커를 고른다."""
    out: dict[str, str | None] = {}
    for i in range(0, len(cusips), 10):
        chunk = cusips[i:i + 10]
        try:
            r = client.post(FIGI, json=[{"idType": "ID_CUSIP", "idValue": c} for c in chunk])
            if r.status_code == 429:
                time.sleep(30)
                r = client.post(FIGI, json=[{"idType": "ID_CUSIP", "idValue": c} for c in chunk])
            r.raise_for_status()
            for c, res in zip(chunk, r.json()):
                rows = res.get("data") or []
                us = [x for x in rows if x.get("exchCode") == "US"] or rows
                t = (us[0].get("ticker") if us else None)
                out[c] = t.replace("/", ".") if t else None
        except Exception as e:  # noqa: BLE001
            log.warning("OpenFIGI failed for %d cusips: %s", len(chunk), e)
        time.sleep(pause)
    return out


class Meta:
    def __init__(self, sec: SEC, client: httpx.Client | None = None):
        self.sec = sec
        self.client = client or httpx.Client(timeout=40, headers={"Content-Type": "application/json"})
        self.cusip: dict[str, str | None] = read_json(CACHE / "cusip_ticker.json", {})
        self.sector: dict[str, str] = read_json(CACHE / "ticker_sector.json", {})
        self._tickers: dict[str, int] | None = None
        self._cik_ticker: dict[int, str] | None = None
        self._retried: set[str] = set()

    def _load_tickers(self) -> None:
        if self._tickers is None:
            try:
                rows = self.sec.json(TICKERS).values()
            except Exception as e:  # noqa: BLE001
                log.warning("company_tickers failed: %s", e)
                rows = []
            self._tickers = {r["ticker"].upper().replace("-", "."): int(r["cik_str"]) for r in rows}
            self._cik_ticker = {}
            for t, c in self._tickers.items():
                self._cik_ticker.setdefault(c, t)

    def cik_to_ticker(self) -> dict[int, str]:
        self._load_tickers()
        return self._cik_ticker or {}

    # OpenFIGI 가 못 찾는 해외 등록(CINS: G·H·N·Y·M 으로 시작) 미국 상장 종목 — 직접 확인한 것만
    MANUAL = {"H1467J104": "CB", "G0896C103": "TBBB", "G7997R103": "STX", "N62509109": "NAMS", "G11448100": "BTDR", "G25508105": "CRH",
              "N07059210": "ASML", "N6596X109": "NXPI", "G25457105": "CRDO", "Y2573F102": "FLEX", "G0403H108": "AON", "G66721104": "NCLH",
              "G4412G101": "HLF", "G61188127": "LBTYK", "G0750C108": "AXTA", "H17182108": "CRSP", "G16910120": "BLSH", "G5509L101": "LIVN",
              "G48833118": "WFRD", "Y2065G121": "DHT", "N00985106": "AER", "G3934V109": "GENI", "G0593M107": "AZN", "G6359F137": "NBR",
              "M6158M104": "ITRN", "N53745100": "LYB", "M6191J100": "FROG", "M2197Q107": "CLBT", "N3167Y103": "RACE", "G51502105": "JCI",
              "G7997W102": "SDRL",
              # 2026-12 추가: 해외로 본사를 옮겼거나 ADR 이 보통주로 바뀐 종목, 새로 상장한 종목 (시세 검색으로 이름을 맞춰 봄)
              "H01301128": "ALC", "M8769Q102": "TEVA", "881624209": "TEVA", "G9600F104": "VGNT", "T19377109": "BSP", "N3168P101": "FER",
              "G2004J103": "CCL", "143658300": "CCL", "G93A5A101": "VIK", "G1890L107": "CPRI", "N20944109": "CNH", "G76279101": "ROIV", "G61188101": "LBTYA",
              # 번호가 바뀌기 전의 옛 번호 — 시세는 지금 티커에 이어져 있다
              "44267D107": "HHH", "512807108": "LRCX", "369604103": "GE", "12626K203": "CRH", "27616P103": "DEA", "82968B103": "SIRI", "984121608": "XRX"}

    def tickers_for(self, cusips: set[str]) -> dict[str, str | None]:
        todo = sorted(c for c in cusips if c not in self.cusip)
        if todo:
            log.info("OpenFIGI: %d new cusip(s)", len(todo))
            self.cusip.update(figi_lookup(todo, self.client))
            write_json(CACHE / "cusip_ticker.json", self.cusip)
        # OpenFIGI 가 가끔 해외 거래소 표기("WBD*")를 돌려준다 — 끝의 * 만 떼면 미국 티커와 같다
        clean = lambda t: t[:-1] if t and t.endswith("*") and t[:-1].isalpha() else t  # noqa: E731
        return {c: self.MANUAL.get(c) or clean(self.cusip.get(c)) for c in cusips}   # 직접 확인한 것이 먼저

    def sector_for(self, ticker: str | None, name: str = "", cusip: str = "") -> str:
        if not ticker:
            return SECTOR_BY_CUSIP.get(cusip, "ETF·기타")
        if ticker in SECTOR_OVERRIDE:
            return SECTOR_OVERRIDE[ticker]
        # 'ETF·기타' 로 남은 일반 회사는 다시 찾아본다 — 조회가 한 번 실패하면 영원히 기타로 남던 문제
        if ticker not in self.sector or (self.sector[ticker] == "ETF·기타" and not _FUND.search(name) and ticker not in self._retried):
            self._retried.add(ticker)
            self._load_tickers()
            cik = (self._tickers or {}).get(ticker)
            sic = None
            if cik:
                try:
                    sic = self.sec.json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").get("sic")
                except Exception as e:  # noqa: BLE001
                    log.warning("sic %s failed: %s", ticker, e)
            self.sector[ticker] = sic_sector(int(sic) if sic else None, name)
        return self.sector[ticker]

    def save(self) -> None:
        write_json(CACHE / "ticker_sector.json", self.sector)
