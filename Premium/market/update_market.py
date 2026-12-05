# -*- coding: utf-8 -*-
"""홈페이지 '시장 개요' 표(주요뉴스 바로 위) 데이터를 매시간 갱신합니다.

- investing.com 시장 개요(https://kr.investing.com/)와 같은 종목군을
  야후파이낸스 차트 API(https://query1.finance.yahoo.com/v8/finance/chart/...)로 받아
  종가·시가·고가·저가·변동·변동%·거래량·기준시각을 뽑습니다.
  (investing.com 본문은 Cloudflare 로 막혀 403 이 오지만, 두 사이트가 쓰는 시세 원본은 같습니다.)
- 미국 국채 금리(10년·5년·6개월·3개월)는 CNBC 시세(Tradeweb)를 씁니다.
  investing.com 도 같은 Tradeweb·ICAP 호가라 값과 갱신 시각이 거의 같습니다.
  (야후 ^IRX 는 할인율 기준이라 3개월이 0.1%p 낮게 나오고, ^TNX·^FVX 는 시각이 한 시간쯤 늦습니다)
  CNBC 가 막히면 야후로, 6개월은 야후에 종목이 없어 미국 재무부 일별 금리로 대신합니다.
- 코스피·코스닥만 네이버 금융 지수 시세를 씁니다. 야후(^KS11·^KQ11)는 하루치
  일봉이 통째로 비는 일이 있어 전일 종가를 잘못 잡고 변동률이 두 배가 됩니다.
- 국기 이미지는 flagcdn.com 주소를 넣어 두고, 그림은 index.html 에서 불러옵니다.
- 결과를 Premium/market/market-data.js(window.HANS_MARKET)와 market-data.json 으로 저장합니다.
- GitHub Actions(.github/workflows/update-market.yml)에서 매시간(05분) 실행합니다.
  (같은 시각에 도는 다른 갱신 작업과 커밋이 겹치지 않도록 분을 나눠 둡니다)
  페이지는 이 파일을 먼저 그리고, 방문할 때마다 /api/market 에서 실시간 값을 다시 받습니다.
"""
import csv
import datetime
import io
import json
import pathlib
import time
from urllib.parse import quote as url_quote

import requests

HERE = pathlib.Path(__file__).resolve().parent
OUT_JS = HERE / "market-data.js"
OUT_JSON = HERE / "market-data.json"

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/%s"
NAVER_INDEX_URL = "https://api.stock.naver.com/chart/domestic/index/%s/day"
NAVER_LIVE_URL = "https://polling.finance.naver.com/api/realtime/domestic/index/%s"
# CNBC 시세(미국 국채 금리). symbols=A|B|C 로 여러 종목을 한 번에 받습니다.
CNBC_URL = (
    "https://quote.cnbc.com/quote-html-webservice/quote.htm"
    "?requestMethod=quick&noform=1&partnerId=2&fund=1&exthrs=1&output=json&symbols=%s"
)
# 미국 재무부 일별 국채금리 CSV (6개월 금리의 예비값)
TREASURY_CSV_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/%d/all?type=daily_treasury_yield_curve"
    "&field_tdr_date_value=%d&page&_format=csv"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

KST = datetime.timezone(datetime.timedelta(hours=9))

# investing.com 시장 개요와 같은 순서·이름입니다. (symbol 은 야후 기준)
# flag 는 flagcdn.com 국기 코드, icon 은 국기 대신 쓰는 코인 아이콘입니다.
# cnbc 가 있는 종목(미국 국채 금리)은 CNBC 실시간 시세를 먼저 쓰고, 실패하면 야후로 넘어갑니다.
ROWS = [
    {"name": "미국 10년 국채 금리", "code": "US10Y", "symbol": "^TNX", "cnbc": "US10Y", "flag": "us", "digits": 3, "group": "global"},
    {"name": "미국 5년 국채 금리", "code": "US5Y", "symbol": "^FVX", "cnbc": "US5Y", "flag": "us", "digits": 3, "group": "global"},
    {"name": "미국 6개월 국채 금리", "code": "US6M", "cnbc": "US6M", "treasury": "6 Mo", "flag": "us", "digits": 3, "group": "global"},
    {"name": "미국 3개월 금리", "code": "US3M", "symbol": "^IRX", "cnbc": "US3M", "flag": "us", "digits": 3, "group": "global"},
    {"name": "미국 달러 지수", "code": "DXY", "symbol": "DX-Y.NYB", "flag": "us", "digits": 3, "group": "global"},
    {"name": "WTI 원유", "code": "WTI", "symbol": "CL=F", "flag": "us", "digits": 2, "group": "global"},
    {"name": "US Tech 100", "code": "USTECH", "symbol": "^NDX", "flag": "us", "digits": 2, "group": "global"},
    {"name": "나스닥 종합지수", "code": "IXIC", "symbol": "^IXIC", "flag": "us", "digits": 2, "group": "global"},
    {"name": "S&P 500", "code": "US500", "symbol": "^GSPC", "flag": "us", "digits": 2, "group": "global"},
    {"name": "다우존스", "code": "DJI", "symbol": "^DJI", "flag": "us", "digits": 2, "group": "global"},
    {"name": "VIX 공포지수", "code": "VIX", "symbol": "^VIX", "flag": "us", "digits": 2, "group": "global"},
    {"name": "코스피", "code": "KOSPI", "symbol": "^KS11", "naver": "KOSPI", "flag": "kr", "digits": 2, "group": "asia"},
    {"name": "코스닥", "code": "KOSDAQ", "symbol": "^KQ11", "naver": "KOSDAQ", "flag": "kr", "digits": 2, "group": "asia"},
    {"name": "닛케이 225", "code": "JP225", "symbol": "^N225", "flag": "jp", "digits": 2, "group": "asia"},
    {"name": "달러/엔", "code": "USD/JPY", "symbol": "JPY=X", "flag": "jp", "digits": 3, "group": "asia"},
    {"name": "달러/원", "code": "USD/KRW", "symbol": "KRW=X", "flag": "kr", "digits": 2, "group": "asia"},
    {"name": "비트코인", "code": "BTCUSD", "symbol": "BTC-USD", "icon": "btc", "digits": 2, "group": "asia"},
    {"name": "이더리움", "code": "ETHUSD", "symbol": "ETH-USD", "icon": "eth", "digits": 2, "group": "asia"},
]

GROUPS = [
    {"id": "global", "title": "미국 · 글로벌"},
    {"id": "asia", "title": "아시아 · 환율 · 코인"},
]



def log(message):
    print(message, flush=True)


def http_json(url, params=None, tries=4, timeout=25):
    """JSON 을 읽어 옵니다. 야후는 429(요청 과다)가 가끔 나와 몇 번 다시 시도합니다."""
    for attempt in range(tries):
        try:
            response = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
            if response.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.0 * (attempt + 1))
                continue
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError):
            time.sleep(0.8 * (attempt + 1))
    return None


def http_text(url, params=None, tries=3, timeout=30):
    """CSV·텍스트 응답을 읽어 옵니다."""
    for attempt in range(tries):
        try:
            response = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
            if response.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.0 * (attempt + 1))
                continue
            response.raise_for_status()
            return response.text
        except requests.RequestException:
            time.sleep(0.8 * (attempt + 1))
    return None


def kst_label(stamp):
    """유닉스 시각을 한국시간 'MM/DD HH:MM' 로 바꿉니다."""
    if not isinstance(stamp, (int, float)):
        return ""
    return datetime.datetime.fromtimestamp(float(stamp), KST).strftime("%m/%d %H:%M")


def fetch_quote(symbol):
    """야후 차트 API 한 종목을 {price, open, high, low, previousClose, volume, stamp} 로 정리합니다.

    5일치 일봉을 받아 '마지막으로 종가가 있는 봉'의 시가·고가·저가를 씁니다.
    (장 마감 직후에는 값이 비어 있는 봉이 하나 더 붙기 때문입니다.)
    """
    url = CHART_URL % url_quote(symbol, safe="")
    payload = http_json(url, params={"range": "5d", "interval": "1d", "includePrePost": "false"})
    results = ((payload or {}).get("chart") or {}).get("result") or []
    if not results:
        return None
    item = results[0] if isinstance(results[0], dict) else {}
    meta = item.get("meta") or {}
    quotes = (item.get("indicators") or {}).get("quote") or [{}]
    bar = quotes[0] if isinstance(quotes[0], dict) else {}

    def column(name):
        values = bar.get(name)
        return values if isinstance(values, list) else []

    closes = column("close")
    last = None
    for index in range(len(closes) - 1, -1, -1):
        if isinstance(closes[index], (int, float)) and not isinstance(closes[index], bool):
            last = index
            break

    def at(name, index):
        values = column(name)
        if index is None or index >= len(values):
            return None
        value = values[index]
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return None

    price = meta.get("regularMarketPrice")
    if not isinstance(price, (int, float)) or isinstance(price, bool):
        price = at("close", last)
    if not isinstance(price, (int, float)) or isinstance(price, bool):
        return None

    previous = at("close", last - 1) if isinstance(last, int) and last > 0 else None
    if not previous:
        previous = meta.get("previousClose")
    if not isinstance(previous, (int, float)) or isinstance(previous, bool):
        previous = meta.get("chartPreviousClose")
    if not isinstance(previous, (int, float)) or isinstance(previous, bool):
        previous = None

    high = meta.get("regularMarketDayHigh") or at("high", last)
    low = meta.get("regularMarketDayLow") or at("low", last)
    volume = meta.get("regularMarketVolume")
    if not isinstance(volume, (int, float)) or isinstance(volume, bool):
        volume = at("volume", last)

    open_price = at("open", last)

    # 마지막 일봉(전일)의 고·저를 0.2% 넘게 벗어난 가격은 '아직 일봉에 들어오지 않은
    # 다음 거래일' 값입니다. 그대로 두면 전일 종가를 잘못 잡아 변동률이 두 배가 됩니다
    # (예: 2026-11-30 코스피 실제 +6.21% 가 +10.82% 로 표시됨). 이때는 마지막 봉
    # 종가를 전일 종가로 쓰고, 그 거래일의 시·고·저는 비웁니다.
    last_close = at("close", last)
    if (
        isinstance(high, (int, float))
        and not isinstance(high, bool)
        and isinstance(low, (int, float))
        and not isinstance(low, bool)
        and high > 0
        and low > 0
        and last_close
        and last_close != price
        and (price > high * 1.002 or price < low * 0.998)
    ):
        previous = last_close
        open_price = None
        high = None
        low = None

    return {
        "price": float(price),
        "open": open_price,
        "high": float(high) if isinstance(high, (int, float)) and high else None,
        "low": float(low) if isinstance(low, (int, float)) and low else None,
        "previousClose": float(previous) if previous else None,
        "volume": int(volume) if isinstance(volume, (int, float)) and not isinstance(volume, bool) else 0,
        "stamp": meta.get("regularMarketTime"),
    }


def fetch_cnbc_quotes(symbols):
    """CNBC 실시간 시세(Tradeweb) 여러 종목을 한 번에 받습니다. {symbol: 원본} 을 돌려줍니다.

    investing.com 의 '미국 10년·5년·6개월·3개월' 은 Tradeweb(ICAP) 호가이고 CNBC 도 같은
    호가를 줍니다. 갱신 시각(last_time)이 분 단위로 찍혀 야후보다 최신입니다.
    """
    if not symbols:
        return {}
    url = CNBC_URL % "%7C".join(url_quote(symbol, safe="") for symbol in symbols)
    payload = http_json(url)
    rows = ((payload or {}).get("QuickQuoteResult") or {}).get("QuickQuote") or []
    result = {}
    for item in rows:
        if isinstance(item, dict) and item.get("symbol"):
            result[item["symbol"]] = item
    return result


def cnbc_quote(item):
    """CNBC 시세 한 종목을 fetch_quote 와 같은 모양으로 정리합니다.

    금리는 '%' 없이 문자열로 옵니다(예: '4.518'). 갱신 시각은 last_time_msec(유닉스 ms)을 씁니다.
    """
    price = pick_number(item.get("last"))
    if not price or price <= 0:
        return None
    previous = pick_number(item.get("previous_day_closing"))
    if previous is None:
        change = pick_number(item.get("change"))
        if change is not None:
            previous = price - change
    stamp = None
    msec = pick_number(item.get("last_time_msec"))
    if msec and msec > 0:
        stamp = msec / 1000.0
    return {
        "price": float(price),
        "open": pick_number(item.get("open")),
        "high": pick_number(item.get("high")),
        "low": pick_number(item.get("low")),
        "previousClose": float(previous) if previous else None,
        "volume": 0,
        "stamp": stamp,
    }


def treasury_day(text):
    """'12/03/2026' → '20261203' (build_row 의 day_label 이 '12/03' 로 바꿉니다)"""
    try:
        month, day, year = [part.strip() for part in str(text).split("/")]
        return "%04d%02d%02d" % (int(year), int(month), int(day))
    except (ValueError, TypeError):
        return ""


def fetch_treasury_yield(spec):
    """미국 재무부 일별 국채금리 CSV 에서 한 만기(예: '6 Mo')를 읽습니다.

    6개월 금리는 야후에 종목이 없습니다. CNBC 가 막힐 때 쓰는 예비값입니다.
    (하루 한 번 갱신이지만 값은 공식 확정치입니다)
    """
    today = datetime.datetime.now(KST)
    for back in range(2):
        year = today.year - back
        payload = http_text(TREASURY_CSV_URL % (year, year))
        if not payload:
            continue
        rows = [row for row in csv.reader(io.StringIO(payload)) if row]
        if len(rows) < 3:
            continue
        header = [cell.strip() for cell in rows[0]]
        if spec["treasury"] not in header:
            continue
        index = header.index(spec["treasury"])
        price = pick_number(rows[1][index]) if len(rows[1]) > index else None
        previous = pick_number(rows[2][index]) if len(rows[2]) > index else None
        if not price or price <= 0:
            continue
        return {
            "price": float(price),
            "open": None,
            "high": None,
            "low": None,
            "previousClose": float(previous) if previous else None,
            "volume": 0,
            "stamp": treasury_day(rows[1][0]),
            "day": True,
        }
    return None


def pick_number(value):
    """'5,221.17' 처럼 쉼표·문자열로 오는 값도 숫자로 바꿉니다. ('-' 는 None)"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", ""))
        except ValueError:
            return None
    return None


def fetch_naver_index(spec):
    """코스피·코스닥 지수를 네이버 금융에서 받아 fetch_quote 와 같은 모양으로 돌려줍니다.

    야후(^KS11·^KQ11)는 하루치 일봉이 통째로 비는 일이 있어, 종가는 최신인데
    전일 종가는 전전 거래일이 되어 변동률이 두 배로 부풀려집니다.
    네이버는 KRX 지수를 한 표로 주고, 인베스팅닷컴도 같은 KRX 값을 씁니다.
    """
    code = spec["naver"]
    today = datetime.datetime.now(KST)
    start = (today - datetime.timedelta(days=20)).strftime("%Y%m%d")
    end = (today + datetime.timedelta(days=1)).strftime("%Y%m%d")
    chart = http_json(
        NAVER_INDEX_URL % url_quote(code, safe=""),
        params={"startDateTime": start + "0000", "endDateTime": end + "0000"},
    )
    series = []
    if isinstance(chart, list):
        for item in chart:
            if not isinstance(item, dict):
                continue
            close = pick_number(item.get("closePrice"))
            if not close or close <= 0:
                continue
            series.append(
                {
                    "date": str(item.get("localDate") or ""),
                    "close": close,
                    "open": pick_number(item.get("openPrice")),
                    "high": pick_number(item.get("highPrice")),
                    "low": pick_number(item.get("lowPrice")),
                }
            )
    if len(series) < 2:
        return None

    live = http_json(NAVER_LIVE_URL % url_quote(code, safe=""))
    datas = (live or {}).get("datas") if isinstance(live, dict) else None
    live_row = datas[0] if isinstance(datas, list) and datas and isinstance(datas[0], dict) else None
    live_price = pick_number((live_row or {}).get("closePrice"))

    last = series[-1]
    previous_bar = series[-2]
    # 실시간 값이 마지막 봉 종가와 다르면 일봉이 하루 늦은 것이므로 봉을 하나 밀어 씁니다.
    shifted = bool(live_price) and live_price != last["close"]
    price = live_price if live_price else last["close"]
    previous = last["close"] if shifted else previous_bar["close"]
    same_day = None if shifted else last

    open_price = same_day["open"] if same_day else None
    high = same_day["high"] if same_day else None
    low = same_day["low"] if same_day else None
    if live_row:
        live_open = pick_number(live_row.get("openPrice"))
        live_high = pick_number(live_row.get("highPrice"))
        live_low = pick_number(live_row.get("lowPrice"))
        if live_open is not None and live_high is not None and live_low is not None:
            open_price, high, low = live_open, live_high, live_low

    stamp = None
    if shifted and live_row:
        traded_at = str(live_row.get("localTradedAt") or "")
        if len(traded_at) >= 16:
            stamp = traded_at[:16]
    elif len(last["date"]) == 8:
        stamp = last["date"]

    return {
        "price": float(price),
        "open": open_price,
        "high": high,
        "low": low,
        "previousClose": float(previous),
        "volume": 0,
        "stamp": stamp,
        "day": True,
    }


def day_label(value):
    """'20261130' → '11/30', '2026-12-01T08:26:03+09:00' → '12/01 08:26'"""
    text = str(value or "")
    if len(text) >= 16 and text[4] == "-":
        return text[5:7] + "/" + text[8:10] + " " + text[11:13] + ":" + text[14:16]
    if len(text) == 8 and text.isdigit():
        return text[4:6] + "/" + text[6:8]
    return ""


def build_row(spec, quote):
    """종목 정의(spec)와 시세(quote)를 화면에서 그대로 쓸 딕셔너리로 합칩니다."""
    digits = spec["digits"]
    price = round(quote["price"], digits)
    previous = quote["previousClose"]
    change = None
    change_pct = None
    if previous:
        change = round(price - previous, digits)
        change_pct = round((price - previous) / previous * 100.0, 3)
    row = {
        "name": spec["name"],
        "code": spec["code"],
        "group": spec["group"],
        "digits": digits,
        "price": price,
        "open": round(quote["open"], digits) if quote["open"] else None,
        "high": round(quote["high"], digits) if quote["high"] else None,
        "low": round(quote["low"], digits) if quote["low"] else None,
        "previousClose": round(previous, digits) if previous else None,
        "change": change,
        "changePct": change_pct,
        "volume": quote["volume"],
        "time": day_label(quote["stamp"]) if quote.get("day") else kst_label(quote["stamp"]),
    }
    if spec.get("flag"):
        row["flag"] = spec["flag"]
    if spec.get("icon"):
        row["icon"] = spec["icon"]
    return row


def load_previous():
    """지난번 결과(종목 코드 → 행)를 읽습니다. 일부 종목이 실패해도 이전 값을 유지하려는 용도입니다."""
    if not OUT_JSON.exists():
        return {}
    try:
        payload = json.loads(OUT_JSON.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    rows = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return {}
    return dict((row.get("code"), row) for row in rows if isinstance(row, dict) and row.get("code"))


def main():
    previous = load_previous()
    # 국채 금리는 CNBC 에서 한 번에 받아 옵니다. (실패하면 종목별로 야후·재무부로 넘어감)
    cnbc = fetch_cnbc_quotes([spec["cnbc"] for spec in ROWS if spec.get("cnbc")])
    rows = []
    failed = []
    for spec in ROWS:
        quote = None
        if spec.get("cnbc") and cnbc.get(spec["cnbc"]):
            quote = cnbc_quote(cnbc[spec["cnbc"]])
        if not quote and spec.get("naver"):
            quote = fetch_naver_index(spec)
        if not quote and spec.get("symbol"):
            quote = fetch_quote(spec["symbol"])
        if not quote and spec.get("treasury"):
            quote = fetch_treasury_yield(spec)
        if quote:
            rows.append(build_row(spec, quote))
            continue
        old = previous.get(spec["code"])
        if old:
            rows.append(old)
            failed.append("%s(이전 값 유지)" % spec["code"])
        else:
            failed.append(spec["code"])
    if not rows:
        raise SystemExit("시세를 하나도 받지 못했습니다.")

    payload = {
        "updated": datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "source": "Yahoo Finance · 국채 금리는 CNBC(Tradeweb) 실시간 (investing.com 시장 개요와 같은 종목)",
        "groups": GROUPS,
        "rows": rows,
    }
    OUT_JS.write_text(
        "window.HANS_MARKET = %s;\n" % json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    log("저장 완료: %s" % OUT_JS)
    log("%d개 종목 · 기준 %s" % (len(rows), payload["updated"]))
    for row in rows:
        log("  %-16s %-10s %s (%s%%)" % (row["name"], row["code"], row["price"], row["changePct"]))
    if failed:
        log("받지 못한 종목: %s" % ", ".join(failed))


if __name__ == "__main__":
    main()
