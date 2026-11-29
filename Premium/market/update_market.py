# -*- coding: utf-8 -*-
"""홈페이지 '시장 개요' 표(주요뉴스 바로 위) 데이터를 매일 갱신합니다.

- investing.com 시장 개요(https://kr.investing.com/)와 같은 종목군을
  야후파이낸스 차트 API(https://query1.finance.yahoo.com/v8/finance/chart/...)로 받아
  종가·시가·고가·저가·변동·변동%·거래량·기준시각을 뽑습니다.
  (investing.com 본문은 Cloudflare 로 막혀 403 이 오지만, 두 사이트가 쓰는 시세 원본은 같습니다.)
- 국기 이미지는 flagcdn.com 주소를 넣어 두고, 그림은 index.html 에서 불러옵니다.
- 결과를 Premium/market/market-data.js(window.HANS_MARKET)와 market-data.json 으로 저장합니다.
- GitHub Actions(.github/workflows/update-market.yml)에서 매일 06:05 KST(21:05 UTC)에 한 번 실행합니다.
  (뉴스 갱신과 같은 시각이라 아침에 사이트를 열면 '시장 개요'와 '주요 뉴스'가 함께 새로 갱신되어 있습니다.)
"""
import datetime
import json
import pathlib
import time
from urllib.parse import quote as url_quote

import requests

HERE = pathlib.Path(__file__).resolve().parent
OUT_JS = HERE / "market-data.js"
OUT_JSON = HERE / "market-data.json"

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/%s"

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
ROWS = [
    {"name": "미국 10년 국채 금리", "code": "US10Y", "symbol": "^TNX", "flag": "us", "digits": 3, "group": "global"},
    {"name": "미국 5년 국채 금리", "code": "US5Y", "symbol": "^FVX", "flag": "us", "digits": 3, "group": "global"},
    {"name": "미국 3개월 금리", "code": "US3M", "symbol": "^IRX", "flag": "us", "digits": 3, "group": "global"},
    {"name": "미국 달러 지수", "code": "DXY", "symbol": "DX-Y.NYB", "flag": "us", "digits": 3, "group": "global"},
    {"name": "WTI 원유", "code": "WTI", "symbol": "CL=F", "flag": "us", "digits": 2, "group": "global"},
    {"name": "US Tech 100", "code": "USTECH", "symbol": "^NDX", "flag": "us", "digits": 2, "group": "global"},
    {"name": "나스닥 종합지수", "code": "IXIC", "symbol": "^IXIC", "flag": "us", "digits": 2, "group": "global"},
    {"name": "S&P 500", "code": "US500", "symbol": "^GSPC", "flag": "us", "digits": 2, "group": "global"},
    {"name": "다우존스", "code": "DJI", "symbol": "^DJI", "flag": "us", "digits": 2, "group": "global"},
    {"name": "VIX 공포지수", "code": "VIX", "symbol": "^VIX", "flag": "us", "digits": 2, "group": "global"},
    {"name": "코스피", "code": "KOSPI", "symbol": "^KS11", "flag": "kr", "digits": 2, "group": "asia"},
    {"name": "코스닥", "code": "KOSDAQ", "symbol": "^KQ11", "flag": "kr", "digits": 2, "group": "asia"},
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

    return {
        "price": float(price),
        "open": at("open", last),
        "high": float(high) if isinstance(high, (int, float)) and high else None,
        "low": float(low) if isinstance(low, (int, float)) and low else None,
        "previousClose": float(previous) if previous else None,
        "volume": int(volume) if isinstance(volume, (int, float)) and not isinstance(volume, bool) else 0,
        "stamp": meta.get("regularMarketTime"),
    }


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
        "time": kst_label(quote["stamp"]),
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
    rows = []
    failed = []
    for spec in ROWS:
        quote = fetch_quote(spec["symbol"])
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
        "source": "Yahoo Finance (investing.com 시장 개요와 같은 종목)",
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
