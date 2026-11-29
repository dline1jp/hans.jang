# -*- coding: utf-8 -*-
"""홈페이지 '미국 섹터 · 주식'(현재 경기 상태 위) 데이터를 매일 갱신합니다.

보시는 곳은 야후파이낸스 시장 페이지(https://finance.yahoo.com/markets/)입니다.
그 화면의 'Sectors'(11개 섹터, 일간/YTD 수익률)와 'Stocks'(Most Active 등)를
심플하게 옮겨 담습니다.

- 섹터: SPDR 섹터 ETF 11개(XLK·XLF·XLV·XLI·XLY·XLC·XLP·XLE·XLB·XLRE·XLU)를
  한 번에 받아(spark API) 일간 등락률과 연초 대비(YTD) 등락률을 계산합니다.
  (야후 화면의 섹터 수익률은 지수 구성종목 가중 평균이라 ETF 값과 소수점 단위에서
   조금 다릅니다. 화면에는 'ETF 기준'이라고 적어 둡니다.)
- 주식: 야후 스크리너(predefined/saved)의 most_actives / day_gainers / day_losers
  상위 6종목씩(가격·등락률·거래량)을 담습니다.
- 급락주: day_losers 를 10종목까지 받아 '미국 급락주' 섹션용으로 따로 담습니다.
  (야후 화면의 Change·Avg Vol·52Wk Change 열은 쓰지 않습니다.)
- 결과를 Premium/market/sectors-stocks.js(window.HANS_SECTORS_STOCKS)와 .json 으로 저장합니다.
- GitHub Actions(.github/workflows/update-sectors.yml)에서 매일 한 번 실행합니다.
"""
import datetime
import json
import pathlib
import re
import time

import requests

HERE = pathlib.Path(__file__).resolve().parent
OUT_JS = HERE / "sectors-stocks.js"
OUT_JSON = HERE / "sectors-stocks.json"

SPARK_URL = "https://query1.finance.yahoo.com/v8/finance/spark"
SCREENER_URL = "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
    "Referer": "https://finance.yahoo.com/markets/",
}

KST = datetime.timezone(datetime.timedelta(hours=9))

# 야후 섹터 이름 -> (ETF 티커, 한국어 이름)
SECTORS = [
    ("Technology", "XLK", "기술"),
    ("Financial Services", "XLF", "금융"),
    ("Healthcare", "XLV", "헬스케어"),
    ("Industrials", "XLI", "산업재"),
    ("Consumer Cyclical", "XLY", "경기소비재"),
    ("Communication Services", "XLC", "커뮤니케이션"),
    ("Consumer Defensive", "XLP", "필수소비재"),
    ("Energy", "XLE", "에너지"),
    ("Basic Materials", "XLB", "소재"),
    ("Real Estate", "XLRE", "부동산"),
    ("Utilities", "XLU", "유틸리티"),
]

# 야후 스크리너 -> 화면 탭 이름
SCREENS = [
    ("active", "most_actives", "많이 거래"),
    ("gainers", "day_gainers", "상승"),
    ("losers", "day_losers", "하락"),
]
PER_LIST = 6
LOSER_TOP = 10

NAME_SUFFIX = re.compile(
    r"[\s,]+(?:Incorporated|Inc|Corporation|Corp|Company|Co|Ltd|Limited|plc|"
    r"N\.?V|S\.?A|AG|SE)\.?$",
    re.IGNORECASE,
)


def log(message):
    print("[sectors] " + message, flush=True)


def http_json(url, params, tries=4, timeout=30):
    last_error = None
    for attempt in range(1, tries + 1):
        try:
            response = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
            if response.status_code == 200:
                return response.json()
            last_error = "HTTP %s" % response.status_code
        except Exception as error:  # noqa: BLE001 - 재시도 후 마지막 오류만 보고
            last_error = str(error)
        log("요청 실패(%d/%d) %s: %s" % (attempt, tries, url, last_error))
        time.sleep(2 * attempt)
    raise RuntimeError("데이터를 받지 못했습니다: %s (%s)" % (url, last_error))


def pairs_of(row):
    """(타임스탬프, 종가) 목록에서 값이 빈 곳을 걸러 냅니다."""
    stamps = row.get("timestamp") or []
    closes = row.get("close") or []
    return [(int(stamp), float(close)) for stamp, close in zip(stamps, closes) if close is not None]


def pct(new, old):
    if not old:
        return None
    return round((new / old - 1) * 100, 2)


def day_label(stamp):
    return datetime.datetime.fromtimestamp(stamp, KST).strftime("%m/%d")


def build_sector(name, ticker, ko_name, row):
    series = pairs_of(row)
    if not series:
        return None
    stamp, last = series[-1]
    prev = series[-2][1] if len(series) > 1 else row.get("chartPreviousClose")
    year = datetime.datetime.fromtimestamp(stamp, KST).year
    # 연초 대비(YTD): 올해 첫 봉 바로 앞(작년 마지막 종가)을 기준으로 삼습니다.
    base = None
    for index, (bar_stamp, _close) in enumerate(series):
        if datetime.datetime.fromtimestamp(bar_stamp, KST).year == year:
            base = series[index - 1][1] if index else row.get("chartPreviousClose")
            break
    if base is None:
        base = row.get("chartPreviousClose")
    return {
        "name": ko_name,
        "en": name,
        "ticker": ticker,
        "price": round(last, 2),
        "day": pct(last, prev),
        "ytd": pct(last, base),
        "date": day_label(stamp),
        "stamp": stamp,
    }


def clean_name(text):
    name = " ".join(str(text or "").split())
    name = re.sub(r"\s*\([^)]*\)\s*$", "", name)
    for _ in range(2):
        trimmed = NAME_SUFFIX.sub("", name).strip(" ,.")
        if trimmed == name:
            break
        name = trimmed
    return name or str(text or "")


def build_stock(quote):
    price = quote.get("regularMarketPrice")
    change_pct = quote.get("regularMarketChangePercent")
    pe = quote.get("trailingPE")
    return {
        "symbol": quote.get("symbol") or "",
        "name": clean_name(quote.get("longName") or quote.get("shortName")),
        "price": None if price is None else round(float(price), 2),
        "chg": round(float(change_pct), 2) if change_pct is not None else None,
        "volume": quote.get("regularMarketVolume") or 0,
        "cap": quote.get("marketCap") or 0,
        "pe": None if pe is None else round(float(pe), 1),
    }


def fetch_screener(scr_id, count):
    payload = http_json(
        SCREENER_URL,
        {
            "scrIds": scr_id,
            "count": str(count),
            "start": "0",
            "formatted": "false",
            "lang": "en-US",
            "region": "US",
        },
    )
    quotes = ((payload.get("finance") or {}).get("result") or [{}])[0].get("quotes") or []
    return [build_stock(quote) for quote in quotes[:count]]


def fetch_sectors():
    symbols = ",".join(ticker for _, ticker, _ in SECTORS)
    payload = http_json(
        SPARK_URL,
        {"symbols": symbols, "range": "1y", "interval": "1d", "lang": "en-US", "region": "US"},
    )
    rows = []
    for name, ticker, ko_name in SECTORS:
        built = build_sector(name, ticker, ko_name, payload.get(ticker) or {})
        if built:
            rows.append(built)
    rows.sort(key=lambda item: (item["day"] is None, -(item["day"] or 0)))
    return rows


def fetch_stocks():
    result = {}
    top_losers = []
    for key, scr_id, label in SCREENS:
        rows = fetch_screener(scr_id, LOSER_TOP if key == "losers" else PER_LIST)
        result[key] = {"label": label, "rows": rows[:PER_LIST]}
        if key == "losers":
            top_losers = rows
        log("%s %d종목" % (label, len(rows)))
    return result, top_losers


def main():
    sectors = fetch_sectors()
    stocks, top_losers = fetch_stocks()

    now = datetime.datetime.now(KST)
    newest = max((item["stamp"] for item in sectors if item.get("stamp")), default=None)
    session = day_label(newest) if newest else now.strftime("%m/%d")

    data = {
        "updated": now.strftime("%Y-%m-%d %H:%M KST"),
        "session": session,
        "source": "Yahoo Finance · 섹터는 SPDR 섹터 ETF 기준",
        "sectors": [
            {key: item[key] for key in ("name", "en", "ticker", "price", "day", "ytd")}
            for item in sectors
        ],
        "stocks": stocks,
        "topLosers": [
            {key: item[key] for key in ("symbol", "name", "price", "chg", "volume", "cap", "pe")}
            for item in top_losers
        ],
    }
    if not sectors:
        raise SystemExit("섹터 데이터가 비었습니다.")

    text = json.dumps(data, ensure_ascii=False, indent=1)
    OUT_JSON.write_text(text + "\n", encoding="utf-8")
    OUT_JS.write_text("window.HANS_SECTORS_STOCKS = " + text + ";\n", encoding="utf-8")
    log("섹터 %d개 · %s 마감 · 저장 완료 (%s)" % (len(sectors), session, OUT_JS.name))


if __name__ == "__main__":
    main()
