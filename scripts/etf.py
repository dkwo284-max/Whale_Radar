"""ETF 등락 레이더의 순수 계산부 (네트워크·pandas 없이 테스트 가능).

- 이름으로 레버리지·인버스·VIX(변동성) ETF 를 걸러내고
- 미국 상장 ETF 를 미국 / 중국 / 인도 / 기타(해외) 로 나누고
- 종가 시계열로 1일·7일·14일·30일·90일·180일·YTD·1년 수익률(오늘 기준, 하루 전 기준)을 계산하고
- 화면용 행(row)·스파크라인·주간 시계열을 만든다.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

PERIODS = ["1d", "7d", "14d", "30d", "90d", "180d", "ytd", "1y"]
_DAYS = {"7d": 7, "14d": 14, "30d": 30, "90d": 90, "180d": 180, "1y": 365}

# ---------------------------------------------------------------- 제외 규칙 (이름 기준)

# 채권형 '단기(Short-Term)·초단기(Ultra-Short)' 는 인버스·레버리지가 아니다
_BONDISH = r"(income|bond|treasury|treasuries|duration|term|municipal|muni|maturity|government|gov't|credit|floating|t-bill|bill|cash|corporate|high yield|tips|inflation|mortgage|fixed)"
_LEV = re.compile(
    r"(?<![\w.])(1\.25|1\.5|1\.75|2|3|4|5)\s?x\b|\b-\s?[1-3]\s?x\b|\b(2x|3x)\b|\bultra\s?pro\b|\bultrapro\b|\bultrashort\b|"
    r"\bleveraged?\b|\blevered\b|\bdaily target\b|\bdirexion daily\b|\bproshares ultra\b|\bt-rex\b|\btradr\b|"
    r"\b(bull|bear)\s(2|3)x\b|\b(2|3)x\s(long|short)\b|\bdaily\s(2|3)x\b|\bmicrosectors\b.*\b(2|3)x\b",
    re.I,
)
_INV = re.compile(r"\binverse\b|\bbear\b|\bultrashort\b|\bdecliners?\b|\bshort\b|\bhedged? short\b|\b-1x\b", re.I)
_VIX = re.compile(r"\bvix\b|\bvolatility\b|\bvol futures\b|\bvixy\b", re.I)
_VOL_OK = re.compile(r"(low|min(imum)?|managed|reduced|lower|minimum)[\s-]+vol(atility)?|volatility[\s-]+(weighted|wtd|adjusted|controlled|managed)|\bmin vol\b", re.I)


def exclusion_reason(name: str) -> str | None:
    """레버리지 / 인버스 / VIX 면 이유를, 아니면 None."""
    n = " " + (name or "") + " "
    if _VIX.search(n) and not _VOL_OK.search(n):
        return "vix"
    if _LEV.search(n):
        # '1.5X' 같은 표기가 없는 채권 'Ultra-Short Income' 은 레버리지가 아님
        if re.search(r"\bultra[\s-]?short\b", n, re.I) and re.search(_BONDISH, n, re.I) and not re.search(r"\bultrashort\b", n, re.I):
            pass
        else:
            return "leveraged"
    m = _INV.search(n)
    if m:
        word = m.group(0).lower()
        if word == "short":
            after = n[m.end():m.end() + 30]
            before = n[max(0, m.start() - 12):m.start()]
            if re.match(r"[\s-]*" + _BONDISH, after, re.I) or re.search(r"ultra[\s-]*$", before, re.I) or re.search(r"(long|long/)\s*$", before, re.I):
                return None
            if re.search(r"\blong[/\s-]+short\b|\bshort[/\s-]+long\b|\bshort[\s-]+interest\b|\bshort[\s-]+(&|and)\s+long", n, re.I):
                return None  # 롱숏 전략은 인버스가 아님
        return "inverse"
    return None


# ---------------------------------------------------------------- 나라 분류 (미국 상장 ETF)

_FAMILIES = re.compile(r"^\s*(global x|globalx)\s+", re.I)
_EX_CHINA = re.compile(r"\bex[\s-]?china\b", re.I)
_EX_INDIA = re.compile(r"\bex[\s-]?india\b", re.I)
_CHINA = re.compile(r"\bchina\b|\bchinese\b|\bhong kong\b|\bcsi\b|\bshanghai\b|\bshenzhen\b|\brenminbi\b|\byuan\b|\bchinext\b|\bhang seng\b|\bstar\s?50\b", re.I)
_INDIA = re.compile(r"\bindia\b|\bindian\b|\bnifty\b|\bsensex\b", re.I)
_FOREIGN = re.compile(
    r"international|\bintl\b|\bglobal\b|\bworld\b|\bemerging\b|\bdeveloped\b|\bex[\s-]?u\.?s\.?\b|\beafe\b|\bacwi\b|all[\s-]country|"
    r"\bforeign\b|\bnon[\s-]?u\.?s\.?\b|\beurope\b|\beuro\b|\beurozone\b|\bjapan\b|\bnikkei\b|\bkorea\b|\btaiwan\b|\bbrazil\b|\bmexico\b|\bcanada\b|"
    r"\baustralia\b|\bgermany\b|\bgerman\b|\bfrance\b|\bitaly\b|\bspain\b|united kingdom|\bu\.?k\.?\b|\bswitzerland\b|\bswiss\b|\bsweden\b|"
    r"\bnetherlands\b|\bisrael\b|\bsaudi\b|\buae\b|\bqatar\b|\bafrica\b|\basia\b|\basian\b|\bpacific\b|\blatin\b|\bfrontier\b|"
    r"\bvietnam\b|\bindonesia\b|\bmalaysia\b|\bthailand\b|\bphilippines\b|\bsingapore\b|\bchile\b|\bperu\b|\bcolombia\b|"
    r"\bargentina\b|\bpoland\b|\bturkey\b|\bgreece\b|\bnordic\b|\bireland\b|\bbelgium\b|\baustria\b|\bnorway\b|"
    r"\bdenmark\b|\bfinland\b|\bnew zealand\b|\bkuwait\b|\begypt\b|\bnigeria\b|\bbric\b|\bmiddle east\b|\bgulf\b",
    re.I,
)


def us_listed_country(name: str) -> str:
    """미국 상장 ETF 가 어느 나라를 담는지: 'cn' | 'in' | 'us' | 'other'."""
    n = _FAMILIES.sub("", name or "")
    if _CHINA.search(n) and not _EX_CHINA.search(n):
        return "cn"
    if _INDIA.search(n) and not _EX_INDIA.search(n):
        return "in"
    if _FOREIGN.search(n):
        return "other"
    return "us"


# ---------------------------------------------------------------- 테마 (영문 이름 기준, 순서가 우선순위)

# 채권·현금은 이름에 '빚'이나 '현금성'이 분명히 드러날 때만. 이름에 income 이 있다고 채권이 아니다
# (JEPI·SPYI·DIVO 같은 주식 배당 ETF 가 채권으로 묶여 배당 순위에서 빠지던 문제)
_DEBT = (r"treasury|treasuries|\bbonds?\b|municipal|\bmuni|\bcredit\b|aggregate|\btips\b|t-bill|\bbills?\b|floating|corporate(?!\s+culture)|"
         r"high[\s-]yield(?!\s+(equity|dividend|stock))|\bfixed\b|money market|\bcash\b(?!\s*(cow|flow))|\bloans?\b|matur|\bclos?\b|investment grade|"
         r"inflation[\s-](protected|linked)|ultra[\s-]short|short[\s-](term|duration)|duration|mortgage(?!\s+(real|reit))|\bmbs\b|\bdebt\b|core plus|securitized|total return(?!.*equit)|fallen angel|\bmonth box\b|\b(tlt|lqd|hyg)\b|"
         r"(flexible|strategic|multi-?sector|short|asset-based)\s+income")
_PAYOUT = (r"dividend|covered call|buy-?write|options? income|autocall|yieldmax|nestyield|barrier|income (advantage|growth|equity|builder)|\byield\b|payout|weeklypay|distribution|target (15|20)|"
           r"(premium|equity|eq|target|enhanced|quality|cef|bdc|multi-asset|daily|growth (&|and)|derivative|select)\s+(income|yield)|"
           r"(s&p|nasdaq|russell|equity|stocks?|infrastructure)\b.*\bincome\b")

THEMES = [
    ("크립토", r"bitcoin|\bbtc\b|\bether(eum)?\b|crypto|blockchain|onchain|digital transformation|solana|\bxrp\b|digital asset|zcash|hyperliquid|chainlink|\bdoge(coin)?\b|litecoin|cardano|avalanche|polkadot|hedera"),
    ("채권·현금", _DEBT),
    ("배당·인컴", r"\bpreferred\b"),
    ("반도체", r"semiconductor|\bsemi(s|conductors?)?\b|\bchips?\b"),
    ("AI·로봇", r"artificial intelligence|\bai\b|robot|automation|machine learning"),
    ("인터넷·소프트웨어", r"internet|software|cloud|cyber|e-?commerce|social media|\bsaas\b|digital|video gam|esports|metaverse"),
    ("기술", r"tech|nasdaq(?!.*\b(oil|bank|biotech|pharma|transport|food)\b)|\bqqq\b|innovation|information|fintech|5g|communication|\bdata\b|quantum|\bspace\b"),
    ("금·귀금속", r"\bgold\b|silver|platinum|palladium|precious"),
    ("원자재", r"commodit|agricult|copper|metal|natural resources|lithium|uranium|rare earth|steel|timber|\boil\b|natural gas|crude|mining|miners"),
    ("클린에너지·EV", r"clean|solar|wind|renewable|battery|hydrogen|\bev\b|electric vehicle|new energy|carbon|sustainab|esg|climate|photovoltaic"),
    ("에너지", r"energy|\bmlp\b|pipeline|midstream|nuclear|coal|power"),
    ("부동산", r"\breit|real estate|property|homebuild|housing"),
    ("헬스케어", r"health|biotech|pharma|medical|genomic|life science|drug"),
    ("금융", r"financ|\bbank|insur|capital market|broker|securities"),
    ("소비재", r"consumer|retail|staples|discretionary|luxury|leisure|travel|restaurant|liquor|food|beverage|consumption|gaming|media"),
    ("산업재·방산", r"industrials?\b(?!\s+average)|aerospace|defen[cs]e|infrastructure|transport|airline|machinery|construction|military|shipping|manufactur"),
    ("유틸리티", r"utilit"),
    ("소재", r"material|chemical"),
    ("배당·인컴", _PAYOUT),
    ("채권·현금", r"\bincome\b"),   # 배당 상품이라는 말이 없는 income 은 대부분 채권 펀드 (JPMorgan Income 등)
    ("시장 대표지수", r"cash cow|cash flow|s&p|total (stock )?market|russell|\bdow\b|\b500\b|large[\s-]?cap|mid[\s-]?cap|small[\s-]?cap|equal weight|growth|value|momentum|quality|core|broad|composite|msci|ftse|csi 300|nifty 50|hang seng index|tracker|a50|sse 50|index"),
]
_THEME_RX = [(k, re.compile(rx, re.I)) for k, rx in THEMES]


def theme_of(name: str) -> str:
    n = _FAMILIES.sub("", name or "")
    for k, rx in _THEME_RX:
        if rx.search(n):
            return k
    return "기타"


# ---------------------------------------------------------------- 같은 자산 묶기 (순위에서 한 줄로)

# 한 가지 자산을 그대로 담는 ETF 가 여러 개일 때 순위를 다 차지하지 않게 묶는 이름표. 채굴·관련 기업 주식은 다른 자산이라 섞지 않는다.
# 코인은 상품이 워낙 많아 '여러 코인을 담은 지수'(coins)와 '코인 관련 기업 주식'(coinco)도 각각 한 묶음으로 본다.
_COMPANY = re.compile(r"miner|mining|econom|industry|compan|blockchain|producer|explor|royalt|equit|innovat|\bplus\b|stock|treasur|streaming", re.I)
_COIN_CO = re.compile(r"crypto|blockchain|bitcoin|onchain|digital transformation", re.I)
_NOT_COIN_CO = re.compile(r"income|stacked|fintech|\bgold\b|treasur|\bplus\b", re.I)
_COINS = [("btc", r"bitcoin|\bbtc\b"), ("eth", r"\bether(eum)?\b"), ("sol", r"solana"), ("xrp", r"\bxrp\b"), ("doge", r"\bdoge(coin)?\b"), ("ltc", r"litecoin"), ("link", r"chainlink"),
          ("ada", r"cardano"), ("avax", r"avalanche"), ("dot", r"polkadot"), ("hbar", r"hedera"), ("zec", r"zcash"), ("hype", r"hyperliquid")]
_METALS = [("gold", r"\bgold\b"), ("silver", r"\bsilver\b"), ("platinum", r"\bplatinum\b"), ("palladium", r"\bpalladium\b")]
_FUELS = [("oil", r"crude|\boil fund\b|\bbrent\b|\bwti\b"), ("gas", r"natural gas (fund|12 month)")]


def fund_name(raw: str) -> str:
    """상장 목록의 법률식 이름에서 펀드 이름만. 'Common Shares of Beneficial Interest of Bitwise NEAR ETF' → 'Bitwise NEAR ETF'"""
    return re.sub(r"^(common|ordinary)?\s*(shares|units|stock)\s+(of|in)\s+(fractional undivided )?beneficial (interest|ownership)s?\s+(of|in)\s+(the\s+)?", "", (raw or "").strip(), flags=re.I) or (raw or "").strip()


def asset_of(name: str) -> str | None:
    """코인·금속·원유처럼 한 가지 자산만 담는 ETF 면 그 자산 이름표, 아니면 None."""
    n = name or ""
    if _COIN_CO.search(n) and not _NOT_COIN_CO.search(n) and (_COMPANY.search(n) or re.search(r"thematic|onchain|digital transformation", n, re.I)):
        return "coinco"
    if _COMPANY.search(n):
        return None
    coins = [k for k, rx in _COINS if re.search(rx, n, re.I)]
    if len(coins) > 1 or re.search(r"\bcrypto\b.*(\b\d+\b|\bindex\b)|\b\d+ crypto\b", n, re.I):
        return "coins"
    if coins:
        return coins[0]
    if re.search(r"income|covered call|strategy|target", n, re.I):   # 옵션을 섞은 금속·원유 상품은 움직임이 달라 묶지 않는다
        return None
    metals = [k for k, rx in _METALS if re.search(rx, n, re.I)]
    if metals:
        return metals[0] if len(metals) == 1 else None
    return next((k for k, rx in _FUELS if re.search(rx, n, re.I)), None)


def one_per_asset(rows: list[dict], n: int) -> list[dict]:
    """순위 순 rows 에서 같은 자산은 한 줄로 쳐서 n 줄이 될 때까지 담는다. 묶인 ETF 도 모두 돌려준다."""
    out, lines = [], set()
    for r in rows:
        k = r.get("g") or r["y"]
        if k not in lines:
            if len(lines) == n:
                continue
            lines.add(k)
        out.append(r)
    return out


# ---------------------------------------------------------------- 수익률

def _base_index(dates: list[str], end: int, target: str) -> int | None:
    """end 이하 위치 중 날짜가 target 이하인 마지막 위치. 없으면 None."""
    lo, hi, ans = 0, end, None
    while lo <= hi:
        mid = (lo + hi) // 2
        if dates[mid] <= target:
            ans, lo = mid, mid + 1
        else:
            hi = mid - 1
    return ans


def period_returns(dates: list[str], closes: list[float], end: int | None = None) -> dict[str, float | None]:
    """dates(오름차순 ISO)·closes 로 end 위치 기준 기간 수익률(%) — 기준가가 없으면 None."""
    if end is None:
        end = len(dates) - 1
    out: dict[str, float | None] = {p: None for p in PERIODS}
    if end < 1 or end >= len(dates):
        return out
    last = closes[end]
    if not last or last <= 0:
        return out

    def pct(i):
        b = closes[i]
        return None if i is None or not b or b <= 0 else round((last / b - 1) * 100, 2)

    out["1d"] = pct(end - 1)
    d_end = date.fromisoformat(dates[end])
    for p, n in _DAYS.items():
        target = (d_end - timedelta(days=n)).isoformat()
        if dates[0] > target:  # 이력이 기간보다 짧음
            continue
        i = _base_index(dates, end, target)
        if i is not None and i < end:
            out[p] = pct(i)
    ytd_target = date(d_end.year - 1, 12, 31).isoformat()
    if dates[0] <= ytd_target:
        i = _base_index(dates, end, ytd_target)
        if i is not None and i < end:
            out["ytd"] = pct(i)
    return out


def avg_turnover(closes: list[float], volumes: list[float], n: int = 20) -> float:
    """최근 n 거래일 평균 거래대금(현지 통화)."""
    pairs = [(c, v) for c, v in zip(closes[-n:], volumes[-n:]) if c and v]
    return sum(c * v for c, v in pairs) / len(pairs) if pairs else 0.0


def spark(closes: list[float], n: int = 30) -> list[int]:
    """최근 n 개 종가를 첫 값=1000 인 정수로."""
    xs = [c for c in closes[-n:] if c]
    if len(xs) < 2:
        return []
    b = xs[0]
    return [round(c / b * 1000) for c in xs]


def weekly(dates: list[str], closes: list[float], weeks: int = 53) -> dict:
    """마지막 날부터 7일 간격으로 거슬러 올라간 주간 종가(첫 값=1000). {'end': 마지막 날, 'v': [...] (오래된 → 최신)}"""
    if not dates:
        return {"end": None, "v": []}
    end = len(dates) - 1
    d_end = date.fromisoformat(dates[end])
    vals = []
    for k in range(weeks):
        target = (d_end - timedelta(days=7 * k)).isoformat()
        if dates[0] > target:
            break
        i = _base_index(dates, end, target)
        vals.append(closes[i])
    vals.reverse()
    if not vals or not vals[0]:
        return {"end": dates[end], "v": []}
    b = vals[0]
    return {"end": dates[end], "v": [round(v / b * 1000) for v in vals]}


# ---------------------------------------------------------------- 분할 보정

_SPLIT_K = [2, 3, 4, 5, 6, 8, 10, 15, 20, 25, 50, 100]


def fix_splits(closes: list[float], volumes: list[float], tol: float = 0.04) -> tuple[list[float], list[float]]:
    """Yahoo 가 분할(병합)을 아직 반영하지 않은 날을 찾아 그 이전 가격을 맞춘다.
    레버리지를 뺀 ETF 가 하루에 35% 넘게, 그것도 정수배(1/2, 1/3, 2, 3 …)에 가깝게 움직이면 분할로 본다."""
    cs, vs = list(closes), list(volumes)
    for i in range(1, len(cs)):
        if not cs[i - 1] or not cs[i]:
            continue
        ratio = cs[i] / cs[i - 1]
        if 0.65 < ratio < 1.35:
            continue
        for k in _SPLIT_K:
            for target in (1 / k, float(k)):
                if abs(ratio / target - 1) <= tol:
                    for j in range(i):
                        cs[j] *= target
                        vs[j] /= target
                    break
            else:
                continue
            break
    return cs, vs


def has_glitch(closes: list[float], limit: float = 0.45) -> bool:
    """분할 보정 뒤에도 하루 45% 넘게 움직인 날이 있으면 시세 오류로 본다(레버리지를 뺀 ETF 기준)."""
    return any(a and b and abs(b / a - 1) > limit for a, b in zip(closes, closes[1:]))


# ---------------------------------------------------------------- 행 만들기

FREQ = {"w": "주", "m": "월", "q": "분기", "h": "반기", "a": "연"}


def dividend_stats(dates: list[str], raw: list[float], divs: list[tuple[str, float]]) -> dict:
    """배당 지표: 연배당률(최근 12개월 배당 ÷ 현재가, %), 지급 주기, 최근 배당, 상장 1년 미만이면 연환산(추정).

    divs: [(배당락일 ISO, 1주당 배당액)] — 원가격(raw)과 같은 통화·같은 분할 기준.
    """
    out = {"dy": None, "fq": None, "dn": 0, "ld": None, "lx": None, "ya": False}
    divs = sorted((d, a) for d, a in divs if a and a > 0)
    if not dates or not raw or not raw[-1] or not divs:
        return out
    d_end = date.fromisoformat(dates[-1])
    since = (d_end - timedelta(days=365)).isoformat()
    last12 = [(d, a) for d, a in divs if since < d <= dates[-1]]
    out["ld"], out["lx"] = round(divs[-1][1], 6), divs[-1][0]
    out["dn"] = len(last12)
    # 주기: 지급 간격의 중앙값(2회 이상), 1회뿐이면 연
    recent = [d for d, _ in divs if d > (d_end - timedelta(days=550)).isoformat()]
    if len(recent) >= 2:
        gaps = sorted((date.fromisoformat(b) - date.fromisoformat(a)).days for a, b in zip(recent, recent[1:]))
        g = gaps[len(gaps) // 2]
        out["fq"] = "w" if g <= 10 else "m" if g <= 45 else "q" if g <= 120 else "h" if g <= 240 else "a"
    elif len(recent) == 1:
        out["fq"] = "a"
    if not last12:
        out["fq"] = None if divs[-1][0] < (d_end - timedelta(days=400)).isoformat() else out["fq"]
        return out
    total = sum(a for _, a in last12)
    history_days = (d_end - date.fromisoformat(dates[0])).days
    if history_days < 330 and out["fq"] in ("w", "m", "q"):
        # 상장 1년 미만: 받은 기간만큼 연환산
        span = max(30, (d_end - date.fromisoformat(max(dates[0], since))).days)
        total = total * 365 / span
        out["ya"] = True
    out["dy"] = round(total / raw[-1] * 100, 2)
    return out


def make_row(meta: dict, dates: list[str], closes: list[float], volumes: list[float],
             raw: list[float] | None = None, divs: list[tuple[str, float]] | None = None):
    """meta: {t, y, n, c, l, x, cur, th?}. closes=배당 반영 수정종가, raw=원래 종가(주가 수익률·배당률용).
    이력이 20일 미만이면 None, 시세 오류면 "glitch"."""
    raw = raw if raw is not None else closes
    pts = [(d, c, v, rc) for d, c, v, rc in zip(dates, closes, volumes, raw)
           if c is not None and c == c and c > 0 and rc is not None and rc == rc and rc > 0]
    if len(pts) < 20:
        return None
    ds = [p[0] for p in pts]
    cs, vs = fix_splits([float(p[1]) for p in pts], [float(p[2] or 0) for p in pts])
    rs, _ = fix_splits([float(p[3]) for p in pts], [0.0] * len(pts))
    if has_glitch(cs):
        return "glitch"
    now = period_returns(ds, cs)
    prev = period_returns(ds, cs, len(ds) - 2)
    price = period_returns(ds, rs)
    row = {
        "t": meta["t"], "y": meta.get("y", meta["t"]), "n": meta["n"], "c": meta["c"], "l": meta["l"],
        "x": meta.get("x", ""), "cur": meta.get("cur", "USD"),
        "th": meta.get("th") or theme_of(meta.get("en") or meta["n"]),
        "p": round(rs[-1], 4), "d": ds[-1],
        "r": [now[p] for p in PERIODS], "rp": [prev[p] for p in PERIODS],
        "pr": [price["ytd"], price["1y"]],  # 배당 빼고 주가만 움직인 몫
        "tv": round(avg_turnover(rs, vs)),
        "sp": spark(cs),
    }
    if g := asset_of(meta.get("en") or meta["n"]):
        row["g"] = g
    dv = dividend_stats(ds, rs, divs or [])
    if dv["dy"] is not None or dv["lx"]:
        row["dv"] = {k: v for k, v in dv.items() if v not in (None, False)}
    recent_divs = [[d, round(a, 6)] for d, a in sorted(divs or []) if a and a > 0][-24:]
    return row, {**weekly(ds, cs), "dv": recent_divs}


def drop_stale(rows: list[dict], max_lag_days: int = 7) -> tuple[list[dict], int]:
    """시장(c,l)별 최신 날짜보다 max_lag_days 넘게 멈춘 ETF 를 뺀다."""
    latest: dict[tuple, str] = {}
    for r in rows:
        k = (r["c"], r["l"])
        latest[k] = max(latest.get(k, ""), r["d"])
    keep, dropped = [], 0
    for r in rows:
        lim = (date.fromisoformat(latest[(r["c"], r["l"])]) - timedelta(days=max_lag_days)).isoformat()
        if r["d"] < lim:
            dropped += 1
        else:
            keep.append(r)
    return keep, dropped


def rank_union(rows: list[dict], n: int = 25) -> set[str]:
    """나라 × 상장(전체/미국/현지) × 기간 × 상승/하락 조합마다 상위 n 줄(같은 자산은 한 줄) — 상세정보를 받을 후보."""
    out: set[str] = set()
    for c in ("us", "cn", "in"):
        for lst in ("all", "us", "local"):
            sub = [r for r in rows if r["c"] == c and (lst == "all" or r["l"] == lst)]
            for i in range(len(PERIODS)):
                have = [r for r in sub if r["r"][i] is not None]
                have.sort(key=lambda r: r["r"][i])
                out.update(r["y"] for r in one_per_asset(have, n))
                out.update(r["y"] for r in one_per_asset(have[::-1], n))
    return out


def is_div_etf(r: dict, min_yield: float = 2.0) -> bool:
    """배당 순위 대상: 최근 12개월 연배당률 2% 이상인 주식형(채권·현금 테마 제외)."""
    dy = (r.get("dv") or {}).get("dy")
    return dy is not None and dy >= min_yield and r.get("th") != "채권·현금"


def div_union(rows: list[dict], n: int = 25) -> set[str]:
    """나라 × 상장별 배당률·1년 총수익·1년 주가 수익률 상위 n — 상세정보 후보."""
    out: set[str] = set()
    for c in ("us", "cn", "in"):
        for lst in ("all", "us", "local"):
            sub = [r for r in rows if r["c"] == c and (lst == "all" or r["l"] == lst) and is_div_etf(r)]
            for key in (lambda r: r["dv"]["dy"], lambda r: r["r"][7] if r["r"][7] is not None else -1e9,
                        lambda r: (r.get("pr") or [None, None])[1] if (r.get("pr") or [None, None])[1] is not None else -1e9):
                out.update(r["y"] for r in sorted(sub, key=key, reverse=True)[:n])
    return out


def market_as_of(rows: list[dict]) -> dict[str, str]:
    out: dict[str, str] = {}
    for r in rows:
        k = f"{r['c']}-{r['l']}"
        out[k] = max(out.get(k, ""), r["d"])
    return out
