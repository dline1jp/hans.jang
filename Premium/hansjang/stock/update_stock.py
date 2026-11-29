# -*- coding: utf-8 -*-
"""한스장 종목 정보: 종목명·티커로 검색해 투자 정보와 간략 차트를 본다.

    python Premium/hansjang/stock/update_stock.py                  # 미국 + 한국 전체
    python Premium/hansjang/stock/update_stock.py --kr-only        # 한국(KOSPI·KOSDAQ) 전체
    python Premium/hansjang/stock/update_stock.py --us-only --us-all
    python Premium/hansjang/stock/update_stock.py --only MARA,041190.KQ
    python Premium/hansjang/stock/update_stock.py --max-age 3      # 최근 3일 내 갱신분은 건너뜀
    python Premium/hansjang/stock/update_stock.py --index-only     # 네트워크 없이 index.json 만 재생성

Yahoo Finance 에서 시세·지표·애널 목표주가를 받아
  Premium/hansjang/stock/data/<티커>.json
  Premium/hansjang/stock/index.json
을 쓴다. 페이지(stock/index.html, ../index.html)는 이 파일들만 읽는다.

종목 범위
  · 한국: KRX 상장법인 목록(KOSPI + KOSDAQ) 전체. 한글 종목명을 KRX 에서 그대로 받아 쓴다.
  · 미국: S&P 500 + 나스닥 100 + 인기 종목(비트코인 채굴주·신규 상장주 등) + ETF.
          --us-all 을 주면 나스닥 트레이더 심볼 디렉터리(미국 상장 전체)까지 받는다.
"""
import argparse
import datetime
import html
import json
import re
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
INDEX_FILE = ROOT / "index.json"
SP500_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
NASDAQ_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
OTHER_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"
KRX_URL = "http://kind.krx.co.kr/corpgeneral/corpList.do?method=download&searchType=13"
QUOTE_URL = "https://query1.finance.yahoo.com/v10/finance/quoteSummary/{ticker}?modules={modules}&crumb={crumb}"
CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1d&range=2y"
WEEKLY_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1wk&range=10y"
EXISTING = {}
VALID_KR = set()
TRANS_URL = "https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=ko&dt=t&q={text}"
TRANS_CACHE = {}
MODULES = ("price,summaryDetail,defaultKeyStatistics,financialData,assetProfile,"
           "earnings,earningsTrend,recommendationTrend")
UA = {"User-Agent": "Mozilla/5.0"}
KR_SUFFIX = {"유가": ".KS", "코스닥": ".KQ"}

# 나스닥 100 (구성 종목이 바뀌어도 없는 티커는 그냥 건너뛴다)
NDX = [
    "ADBE", "ADI", "ADP", "ADSK", "AEP", "AMAT", "AMD", "AMGN", "AMZN", "ANSS",
    "APP", "ARM", "ASML", "AVGO", "AXON", "AZN", "BIIB", "BKNG", "BKR", "CCEP",
    "CDNS", "CDW", "CEG", "CHTR", "CMCSA", "COST", "CPRT", "CRWD", "CSCO", "CSGP",
    "CSX", "CTAS", "CTSH", "DASH", "DDOG", "DXCM", "EA", "EXC", "FANG", "FAST",
    "FTNT", "GEHC", "GFS", "GILD", "GOOG", "GOOGL", "HON", "IDXX", "INTC", "INTU",
    "ISRG", "KDP", "KHC", "KLAC", "LIN", "LRCX", "MAR", "MCHP", "MDLZ", "MELI",
    "META", "MNST", "MRVL", "MSFT", "MSTR", "MU", "NFLX", "NVDA", "NXPI", "ODFL",
    "ON", "ORLY", "PANW", "PAYX", "PCAR", "PDD", "PEP", "PLTR", "PYPL", "QCOM",
    "REGN", "ROP", "ROST", "SBUX", "SHOP", "SNPS", "TEAM", "TMUS", "TSLA", "TTD",
    "TTWO", "TXN", "VRSK", "VRTX", "WBD", "WDAY", "XEL", "ZS",
]

# 지수 편입 여부와 상관없이 자주 찾는 종목 (비트코인·광산·신규 상장 등)
HOT = [
    "MARA", "RIOT", "CLSK", "HUT", "BITF", "CIFR", "IREN", "WULF", "CORZ", "BTBT",
    "COIN", "HOOD", "SOFI", "AFRM", "UPST", "TOST", "RDDT", "RKLB", "IONQ", "ACHR",
    "JOBY", "LUNR", "OKLO", "SMR", "NNE", "TEM", "RXRX", "CRSP", "NTLA", "BEAM",
    "HIMS", "OSCR", "RIVN", "LCID", "NIO", "XPEV", "LI", "PSNY", "PLUG", "FCEL",
    "BLDP", "RUN", "ENPH", "SEDG", "FSLR", "NEE", "VST", "TLN", "NRG", "CEG",
    "SMCI", "DELL", "HPQ", "WDC", "STX", "SNDK", "MRVL", "MPWR", "ALAB", "CRDO",
    "NBIS", "GLXY", "BULL", "OPEN", "CVNA", "CHPT", "EVGO", "QS", "MVST", "PLTR",
    "GTLB", "IOT", "S", "NET", "MDB", "ESTC", "CFLT", "SNOW", "U", "RBLX", "DKNG",
    "UBER", "LYFT", "ABNB", "CVNA", "ETSY", "EBAY", "W", "CHWY", "WBA", "T",
    "PARA", "WBD", "SPOT", "PINS", "SNAP", "ZG", "Z", "TRIP", "EXPE", "BKNG",
    "KO", "MCD", "NKE", "SBUX", "LULU", "TPR", "RL", "DG", "DLTR", "TGT", "WMT",
    "BRK-B", "JPM", "BAC", "WFC", "C", "GS", "MS", "SCHW", "BLK", "AXP", "V",
    "MA", "COF", "USB", "PNC", "TFC", "MTB", "KEY", "RF", "CFG", "HBAN",
]

# 자주 찾는 ETF · 지수 · 환율
EXTRA = [
    "QQQ", "QQQM", "SPY", "VOO", "IVV", "VTI", "VT", "SOXX", "SOXL", "SOXS", "SMH",
    "TQQQ", "SQQQ", "UPRO", "SPXU", "TLT", "TMF", "EDV", "IEF", "SHY", "LQD", "HYG",
    "BND", "AGG", "TIP", "GLD", "IAU", "SLV", "GDX", "GDXJ", "USO", "UNG", "DBC",
    "IWM", "IWN", "IWO", "DIA", "MDY", "SCHD", "VYM", "VIG", "VUG", "VTV", "VGT",
    "ARKK", "ARKG", "ARKW", "ARKF", "ARKQ", "IBIT", "FBTC", "GBTC", "BITO", "ETHA",
    "XLK", "XLE", "XLF", "XLV", "XLI", "XLU", "XLP", "XLY", "XLB", "XLRE", "XLC",
    "EEM", "EFA", "EWY", "EWJ", "FXI", "MCHI", "INDA", "VGK", "EWZ", "EWT", "VNQ",
    "JEPI", "JEPQ", "DIVO", "SCHG", "SCHX", "SPLG", "SPTM", "ITOT", "RSP", "COWZ",
    "BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD", "DOGE-USD",
    "^GSPC", "^IXIC", "^DJI", "^SOX", "^TNX", "^VIX", "^KS11", "^KQ11", "KRW=X",
]

NAME_SUFFIX = [
    ", Inc.", " Inc.", " Inc", ", Ltd.", " Ltd.", " Ltd", " Co., Ltd.", " Co.,Ltd.", " Co.,Ltd",
    " Corporation", " Corp.", " Company", " Limited", " PLC", " plc", " S.A.", " N.V.",
    " 주식회사", "주식회사", "(주)", "㈜", " 코퍼레이션", " 코포레이션",
]

# 번역이 실패할 때를 대비한 잘 알려진 이름
NAME_FALLBACK = {
    "Doosan Enerbility Co., Ltd.": "두산에너빌리티",
    "NC Corporation": "엔씨소프트",
    "Global Standard Technology, Limited": "지에스티",
    "Woori Technology Investment Co., Ltd.": "우리기술투자",
    "MARA Holdings, Inc.": "마라 홀딩스",
}

OPTIONS = {"translate": "names", "workers": 10, "us_all": False}



def raw(node):
    if isinstance(node, dict):
        value = node.get("raw")
        return value if isinstance(value, (int, float)) else None
    if isinstance(node, (int, float)):
        return node
    return None


def num(node, digits=2):
    value = raw(node)
    if value is None:
        return None
    if digits is None:
        return value
    return round(value, digits)


def http_get(session, url, timeout=30, tries=3):
    """Yahoo·KRX 가 가끔 429/5xx 를 돌려주므로 짧게 쉬었다 다시 시도한다."""
    for attempt in range(tries):
        try:
            response = session.get(url, timeout=timeout)
        except Exception:  # noqa: BLE001
            time.sleep(0.5 * (attempt + 1))
            continue
        if response.status_code == 200:
            return response
        if response.status_code in (429, 500, 502, 503, 504):
            time.sleep(0.8 * (attempt + 1))
            continue
        return response
    return None


def sp500_tickers():
    try:
        response = requests.get(SP500_URL, headers=UA, timeout=40)
        response.raise_for_status()
    except Exception as error:  # noqa: BLE001
        print("S&P 500 list failed:", error)
        return []
    out = []
    for line in response.text.splitlines()[1:]:
        symbol = line.split(",")[0].strip().strip('"')
        if symbol:
            out.append(symbol.replace(".", "-"))
    return out


def us_symbol_dir():
    """나스닥 트레이더 심볼 디렉터리: 미국 상장 종목 전체(약 6천). --us-all 일 때만 쓴다."""
    out = []
    skip_words = ("Warrant", "Right", "Unit", "Preferred", "Depositary", "% Notes",
                  "Notes", "Convertible", "Fund", "Acquisition")
    for url, columns in ((NASDAQ_LISTED_URL, ("Symbol", "Security Name", "Test Issue")),
                         (OTHER_LISTED_URL, ("ACT Symbol", "Security Name", "Test Issue"))):
        response = http_get(requests, url, timeout=40)
        if not response:
            print("symbol dir failed:", url)
            continue
        lines = response.text.splitlines()
        header = [part.strip() for part in lines[0].split("|")]
        try:
            sym_at = header.index(columns[0])
            name_at = header.index(columns[1])
            test_at = header.index(columns[2])
        except ValueError:
            continue
        for line in lines[1:]:
            cells = line.split("|")
            if len(cells) <= max(sym_at, name_at, test_at):
                continue
            symbol = cells[sym_at].strip()
            name = cells[name_at].strip()
            if not symbol or cells[test_at].strip().upper() == "Y":
                continue
            if not re.match(r"^[A-Z][A-Z0-9.\-]{0,9}$", symbol):
                continue
            if any(word.lower() in name.lower() for word in skip_words):
                continue
            out.append(symbol.replace(".", "-"))
    return out


def us_tickers():
    out = []
    for ticker in sp500_tickers() + NDX + HOT + EXTRA:
        if ticker not in out:
            out.append(ticker)
    if OPTIONS["us_all"]:
        for ticker in us_symbol_dir():
            if ticker not in out:
                out.append(ticker)
    return out


def krx_list():
    """KRX 상장법인 목록에서 (티커, 한글 종목명) 을 받는다. 코넥스는 뺀다."""
    response = http_get(requests, KRX_URL, timeout=40)
    if not response:
        print("KRX list failed")
        return []
    text = response.content.decode("euc-kr", "replace")
    out = []
    for chunk in re.findall(r"<tr>(.*?)</tr>", text, re.S):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()
                 for cell in re.findall(r"<td[^>]*>(.*?)</td>", chunk, re.S)]
        if len(cells) < 3:
            continue
        name, market, code = cells[0], cells[1], cells[2]
        suffix = KR_SUFFIX.get(market)
        if not suffix or not re.match(r"^\d{6}$", code):
            continue
        out.append((code + suffix, name))
    return out


def make_session():
    session = requests.Session()
    session.headers["User-Agent"] = UA["User-Agent"]
    try:
        session.get("https://fc.yahoo.com", timeout=20)
    except Exception:  # noqa: BLE001
        pass
    crumb = http_get(session, "https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=20)
    crumb = crumb.text.strip() if crumb is not None else ""
    if not crumb or crumb.startswith("<") or crumb.startswith("{"):
        raise SystemExit("Yahoo crumb 를 받지 못했습니다.")
    return session, crumb


def quote(session, crumb, ticker):
    """(quoteSummary result, HTTP status) 를 돌려준다. 401/403 이면 부른 쪽에서 세션을 새로 만든다."""
    url = QUOTE_URL.format(ticker=urllib.parse.quote(ticker, safe=""), modules=MODULES, crumb=crumb)
    response = http_get(session, url)
    if response is None:
        return None, 0
    if response.status_code != 200:
        return None, response.status_code
    try:
        payload = response.json()
    except ValueError:
        return None, 0
    result = ((payload.get("quoteSummary") or {}).get("result") or [])
    return (result[0] if result else None), 200


class Client(object):
    """Yahoo 세션·crumb 을 스레드마다 하나씩 들고 있는다.

    한 세션을 여러 스레드가 같이 쓰면 Yahoo 가 이따금 401(쿠키·crumb 만료)을 돌려주고,
    그 세션을 쓰던 스레드가 전부 멈춘다. 그래서 스레드별로 세션을 만들고,
    401 이 오면 그 스레드만 쿠키와 crumb 을 새로 받아 다시 시도한다.
    """

    def __init__(self, workers=1):
        self.local = threading.local()
        self.workers = workers
        self.renewals = 0
        self.renew_lock = threading.Lock()

    def _state(self):
        state = getattr(self.local, "state", None)
        if state is None:
            state = make_session()
            self.local.state = state
        return state

    def renew(self):
        self.local.state = make_session()
        with self.renew_lock:
            self.renewals += 1
            count = self.renewals
        print("  세션 재발급 %d" % count, flush=True)

    def warm_up(self):
        self._state()

    def quote(self, ticker):
        for attempt in range(3):
            session, crumb = self._state()
            data, status = quote(session, crumb, ticker)
            if status in (401, 403) and attempt < 2:
                time.sleep(0.4 * (attempt + 1))
                self.renew()
                continue
            return data
        return None

    def chart(self, ticker, url_template):
        session, _ = self._state()
        return chart(session, ticker, url_template)


def chart(session, ticker, url_template=CHART_URL):
    url = url_template.format(ticker=urllib.parse.quote(ticker, safe=""))
    response = http_get(session, url)
    if response is None or response.status_code != 200:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    result = ((payload.get("chart") or {}).get("result") or [])
    if not result:
        return None
    block = result[0]
    meta = block.get("meta") or {}
    stamps = block.get("timestamp") or []
    quotes = ((block.get("indicators") or {}).get("quote") or [{}])[0]
    adjusted = ((block.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose")
    closes = quotes.get("close") or []
    volumes = quotes.get("volume") or []
    days = []
    values = []
    vols = []
    for index, stamp in enumerate(stamps):
        close = closes[index] if index < len(closes) else None
        if not isinstance(close, (int, float)) or close <= 0:
            continue
        factor = 1.0
        if adjusted and index < len(adjusted) and isinstance(adjusted[index], (int, float)):
            factor = adjusted[index] / close
        volume = volumes[index] if index < len(volumes) else 0
        days.append(datetime.datetime.utcfromtimestamp(stamp).strftime("%Y-%m-%d"))
        values.append(round(close * factor, 2))
        vols.append(int(volume) if isinstance(volume, (int, float)) else 0)
    if not days:
        return None
    base = datetime.datetime.strptime(days[0], "%Y-%m-%d")
    offsets = [int((datetime.datetime.strptime(day, "%Y-%m-%d") - base).days) for day in days]
    return {"d0": days[0], "dd": offsets, "c": values, "v": vols, "m": meta}


def clean_name(text):
    """번역된 회사명에서 법인격 접미사를 떼어 검색하기 좋게 만든다."""
    text = (text or "").strip()
    changed = True
    while changed and text:
        changed = False
        for suffix in NAME_SUFFIX:
            if text.endswith(suffix) and len(text) > len(suffix):
                text = text[:-len(suffix)].strip()
                changed = True
    return text or None


def tr(text):
    """영문 회사 정보를 한국어로 옮긴다. 실패하면 None 을 돌려주고 영문을 그대로 쓴다."""
    text = (text or "").strip()
    if not text:
        return None
    if text in TRANS_CACHE:
        return TRANS_CACHE[text]
    out = None
    for attempt in range(3):
        try:
            url = TRANS_URL.format(text=urllib.parse.quote(text[:1600]))
            response = requests.get(url, headers=UA, timeout=25)
            if response.status_code == 200:
                data = response.json()
                out = "".join(part[0] for part in data[0] if part and part[0]).strip() or None
                if out:
                    break
        except Exception:  # noqa: BLE001
            out = None
        time.sleep(1.5 * (attempt + 1))
    TRANS_CACHE[text] = out
    time.sleep(0.1)
    return out


def build_profile(profile, old):
    profile = profile or {}
    old = old or {}
    summary = (profile.get("longBusinessSummary") or "").strip()[:800]
    translate = OPTIONS["translate"] == "all"

    def keep(key, source, original):
        """이미 번역해 둔 값이 있고 원문이 같으면 그대로 쓴다 (번역 API 호출 절약)."""
        if source and old.get(original) == source and old.get(key):
            return old.get(key)
        return None

    def to_ko(key, source, original):
        # 번역을 끄면 영문 그대로 두고, 페이지에서 필요할 때 브라우저가 옮긴다.
        return keep(key, source, original) or (tr(source) if (translate and source) else None)

    return {
        "c": profile.get("country"),
        "cKo": to_ko("cKo", profile.get("country"), "c"),
        "s": profile.get("sector"),
        "sKo": to_ko("sKo", profile.get("sector"), "s"),
        "i": profile.get("industry"),
        "iKo": to_ko("iKo", profile.get("industry"), "i"),
        "city": profile.get("city"),
        "emp": profile.get("fullTimeEmployees"),
        "web": profile.get("website"),
        "sum": summary,
        "sumKo": to_ko("sumKo", summary, "sum"),
    }


def build_financials(earnings):
    earnings = earnings or {}
    charts = earnings.get("financialsChart") or {}
    annual = []
    for row in charts.get("yearly") or []:
        annual.append({"y": row.get("date"), "rev": num(row.get("revenue"), 0), "ni": num(row.get("earnings"), 0)})
    quarterly = []
    for row in charts.get("quarterly") or []:
        quarterly.append({"q": row.get("date"), "rev": num(row.get("revenue"), 0), "ni": num(row.get("earnings"), 0)})
    eps = []
    for row in (earnings.get("earningsChart") or {}).get("quarterly") or []:
        eps.append({"q": row.get("date"), "act": num(row.get("actual"), 3), "est": num(row.get("estimate"), 3)})
    return {"annual": annual, "quarterly": quarterly, "eps": eps}


def build_trend(earnings_trend):
    out = []
    for row in (earnings_trend or {}).get("trend") or []:
        estimate = row.get("earningsEstimate") or {}
        revenue = row.get("revenueEstimate") or {}
        out.append({
            "p": row.get("period"),
            "eps": num(estimate.get("avg"), 3),
            "n": num(estimate.get("numberOfAnalysts"), 0),
            "rev": num(revenue.get("avg"), 0),
            "growth": num(row.get("growth"), 4),
        })
    return out


def build_rec(rec, financial):
    current = {}
    for row in (rec or {}).get("trend") or []:
        if row.get("period") == "0m":
            current = row
    financial = financial or {}
    return {
        "sb": current.get("strongBuy"), "b": current.get("buy"), "h": current.get("hold"),
        "s": current.get("sell"), "ss": current.get("strongSell"),
        "key": financial.get("recommendationKey"),
        "mean": num(financial.get("recommendationMean"), 2),
        "n": num(financial.get("numberOfAnalystOpinions"), 0),
        "tgt": num(financial.get("targetMeanPrice"), 2),
        "tgtH": num(financial.get("targetHighPrice"), 2),
        "tgtL": num(financial.get("targetLowPrice"), 2),
    }


def build_entry(ticker, summary, old, nko=None):
    price = summary.get("price") or {}
    detail = summary.get("summaryDetail") or {}
    stats = summary.get("defaultKeyStatistics") or {}
    financial = summary.get("financialData") or {}
    old = old or {}
    name = price.get("longName") or price.get("shortName") or ticker
    if nko:
        korean = nko
    else:
        korean = old.get("nKo") if old.get("n") == name else None
        if not korean and OPTIONS["translate"] in ("names", "all"):
            korean = clean_name(tr(name))
        korean = korean or NAME_FALLBACK.get(name)
    return {
        "t": ticker,
        "n": name,
        "nKo": korean,
        "ex": price.get("exchangeName"),
        "cur": price.get("currency") or detail.get("currency"),
        "px": num(price.get("regularMarketPrice")),
        "chg": num(price.get("regularMarketChange")),
        "chgPct": num(price.get("regularMarketChangePercent"), 5),
        "prev": num(detail.get("regularMarketPreviousClose") or detail.get("previousClose")),
        "dayH": num(detail.get("regularMarketDayHigh") or detail.get("dayHigh")),
        "dayL": num(detail.get("regularMarketDayLow") or detail.get("dayLow")),
        "w52H": num(detail.get("fiftyTwoWeekHigh")),
        "w52L": num(detail.get("fiftyTwoWeekLow")),
        "vol": num(price.get("regularMarketVolume") or detail.get("volume"), 0),
        "avgVol": num(price.get("averageDailyVolume10Day") or detail.get("averageVolume"), 0),
        "mcap": num(detail.get("marketCap"), 0),
        "pe": num(detail.get("trailingPE")),
        "fpe": num(detail.get("forwardPE") or stats.get("forwardPE")),
        "eps": num(stats.get("trailingEps")),
        "feps": num(stats.get("forwardEps")),
        "pb": num(stats.get("priceToBook")),
        "div": num(detail.get("dividendRate")),
        "divY": num(detail.get("dividendYield"), 5),
        "beta": num(detail.get("beta") or stats.get("beta")),
        "short": num(stats.get("sharesShort"), 0),
        "shortPct": num(stats.get("shortPercentOfFloat"), 5),
        "shortRatio": num(stats.get("shortRatio")),
        "prof": build_profile(summary.get("assetProfile"), old.get("prof")),
        "fin": build_financials(summary.get("earnings")),
        "trend": build_trend(summary.get("earningsTrend")),
        "rec": build_rec(summary.get("recommendationTrend"), financial),
        "growth": {
            "rev": num(financial.get("revenueGrowth"), 5),
            "earn": num(financial.get("earningsGrowth"), 5),
            "margin": num(financial.get("profitMargins"), 5),
            "gross": num(financial.get("grossMargins"), 5),
            "roe": num(financial.get("returnOnEquity"), 5),
            "debt": num(financial.get("debtToEquity")),
            "current": num(financial.get("currentRatio")),
        },
    }


def safe_name(ticker):
    return ticker.replace(".", "_").replace("^", "IDX_").replace("-", "_") + ".json"


def job(item, client):
    """(티커, 한글명) 을 받아 데이터 파일 하나를 만든다."""
    ticker, korean = item
    old = EXISTING.get(ticker)
    try:
        summary = client.quote(ticker)
        if not summary:
            return None
        entry = build_entry(ticker, summary, old, korean)
        daily = client.chart(ticker, CHART_URL)
        if daily:
            entry["ch"] = {"d0": daily["d0"], "dd": daily["dd"], "c": daily["c"], "v": daily["v"]}
            if daily["m"].get("longName") and entry["n"] == ticker:
                entry["n"] = daily["m"]["longName"]
        weekly = client.chart(ticker, WEEKLY_URL)
        if weekly:
            entry["cw"] = {"d0": weekly["d0"], "dd": weekly["dd"], "c": weekly["c"], "v": weekly["v"]}
        return entry
    except Exception as error:  # noqa: BLE001
        print("  fail", ticker, error)
        return None


def write_entry(entry):
    (DATA_DIR / safe_name(entry["t"])).write_text(
        json.dumps(entry, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def index_row(record):
    """검색 페이지가 쓰는 한 줄. 목표주가(g)·상승여력(u)·애널 수(a)까지 담는다."""
    rec = record.get("rec") or {}
    price = record.get("px")
    target = rec.get("tgt")
    upside = None
    if isinstance(price, (int, float)) and isinstance(target, (int, float)) and price > 0:
        upside = round(target / price - 1, 4)
    row = {
        "t": record.get("t"), "n": record.get("n"), "k": record.get("nKo"),
        "m": record.get("cur"), "e": record.get("ex"), "p": price,
        "g": target, "u": upside, "a": rec.get("n"), "mc": record.get("mcap"),
    }
    return dict((key, value) for key, value in row.items() if value not in (None, ""))


def write_index():
    rows = []
    for path in DATA_DIR.glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not record.get("t"):
            continue
        rows.append(index_row(record))
    rows.sort(key=lambda item: item["t"])
    INDEX_FILE.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    korean = sum(1 for row in rows if row["t"].endswith((".KS", ".KQ")))
    with_target = sum(1 for row in rows if row.get("g"))
    print("index rows", len(rows), "· 한국", korean, "· 목표주가", with_target, flush=True)
    return rows


def build_targets(args, limit):
    """갱신할 (티커, 한글명) 목록을 만든다."""
    if args.only:
        return [(part.strip(), (EXISTING.get(part.strip()) or {}).get("nKo"))
                for part in args.only.split(",") if part.strip()]

    targets = []
    if not args.kr_only:
        us = us_tickers()
        if limit:
            us = us[:limit]
        targets += [(ticker, None) for ticker in us]
        print("US", len(us), flush=True)
    if not args.us_only:
        kr = krx_list()
        # KRX 목록에 있는 티커만 남기고, 시장이 바뀐 옛 .KS/.KQ 파일은 정리한다.
        VALID_KR.update(ticker for ticker, _ in kr)
        if args.kr_market != "ALL":
            suffix = ".KS" if args.kr_market == "KOSPI" else ".KQ"
            kr = [item for item in kr if item[0].endswith(suffix)]
        if not kr:
            # KRX 목록을 못 받아도 이미 받아 둔 한국 종목은 계속 갱신한다.
            kr = [(ticker, (old or {}).get("nKo") or ticker)
                  for ticker, old in sorted(EXISTING.items()) if ticker.endswith((".KS", ".KQ"))]
        if limit:
            kr = kr[:limit]
        targets += kr
        print("KR", len(kr), flush=True)
    return targets


def prune_kr():
    """KRX 목록에 없는 한국 종목 파일을 지운다 (상장폐지·시장 변경으로 남은 옛 파일)."""
    removed = []
    for path in DATA_DIR.glob("*.json"):
        if not path.name[:6].isdigit():
            continue
        ticker = path.stem.replace("_", ".")
        if ticker.endswith((".KS", ".KQ")) and ticker not in VALID_KR:
            path.unlink()
            removed.append(ticker)
    return removed


def run_batch(pending, client):
    done = 0
    failed = []
    total = len(pending)

    def work(item):
        return item[0], job(item, client)

    with ThreadPoolExecutor(max_workers=max(1, OPTIONS["workers"])) as pool:
        for ticker, entry in pool.map(work, pending):
            done += 1
            if entry:
                write_entry(entry)
            else:
                failed.append(ticker)
            if done % 50 == 0 or done == total:
                print("  %d/%d · 실패 %d" % (done, total, len(failed)), flush=True)
    return failed


def parse_args(argv):
    parser = argparse.ArgumentParser(description="한스장 종목 정보 데이터 갱신")
    parser.add_argument("limit", nargs="?", type=int, default=0, help="앞에서 N 개만 받는다")
    parser.add_argument("--limit", dest="limit_opt", type=int, default=0, help="앞에서 N 개만 받는다")
    parser.add_argument("--kr-only", action="store_true", help="한국 종목만")
    parser.add_argument("--us-only", action="store_true", help="미국 종목만")
    parser.add_argument("--us-all", action="store_true", help="미국 상장 전체(심볼 디렉터리)까지")
    parser.add_argument("--kr-market", default="ALL", choices=["ALL", "KOSPI", "KOSDAQ"])
    parser.add_argument("--only", default="", help="쉼표로 구분한 티커만 갱신 (예: MARA,041190.KQ)")
    parser.add_argument("--max-age", type=float, default=0, help="최근 N일 내 갱신한 파일은 건너뛴다")
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--translate", default="names", choices=["names", "all", "none"],
                        help="names: 회사명만 번역(기본) · all: 회사 정보까지 · none")
    parser.add_argument("--index-only", action="store_true", help="네트워크 없이 index.json 만 다시 쓴다")
    args = parser.parse_args(argv)
    if args.kr_only and args.us_only:
        parser.error("--kr-only 와 --us-only 는 함께 쓸 수 없습니다.")
    return args


def main():
    args = parse_args(sys.argv[1:])
    OPTIONS["translate"] = args.translate
    OPTIONS["workers"] = args.workers
    OPTIONS["us_all"] = args.us_all

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for path in DATA_DIR.glob("*.json"):
        try:
            previous = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if previous.get("t"):
            EXISTING[previous["t"]] = previous
    print("existing", len(EXISTING), flush=True)

    if args.index_only:
        write_index()
        return

    client = Client(args.workers)
    client.warm_up()
    targets = build_targets(args, args.limit_opt or args.limit)
    if VALID_KR:
        dropped = prune_kr()
        if dropped:
            print("정리 %d 개: %s" % (len(dropped), ", ".join(sorted(dropped)[:20])), flush=True)

    now = time.time()
    pending = []
    skipped = 0
    for ticker, korean in targets:
        path = DATA_DIR / safe_name(ticker)
        if args.max_age > 0 and path.exists():
            age = (now - path.stat().st_mtime) / 86400.0
            if age < args.max_age:
                skipped += 1
                continue
        pending.append((ticker, korean))
    print("refresh %d · skip %d (max-age %s일)" % (len(pending), skipped, args.max_age), flush=True)

    failed = run_batch(pending, client)
    if failed:
        print("실패 %d 개:" % len(failed), ", ".join(failed[:30]), flush=True)
    write_index()


if __name__ == "__main__":
    main()
