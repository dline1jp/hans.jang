# -*- coding: utf-8 -*-
"""홈페이지 '미국 주요 경제일정'(현재 경기 상태 위) 데이터를 매일 갱신합니다.

- 보시는 곳은 investing.com 경제 캘린더(https://kr.investing.com/economic-calendar)입니다.
  다만 investing.com 은 Cloudflare 로 자동 접속을 막아(403) 서버에서 직접 읽을 수 없어,
  같은 미국 지표와 중요도를 쓰는 TradingView 경제 캘린더 API 를 대신 읽습니다.
- 이번 주(월~일)와 다음 주의 미국(US) 지표 중 중요도 최상위(★★★, importance=1)만 남깁니다.
- 시각은 한국시간(KST)으로 바꾸고, 발표가 끝난 지표는 실제값까지 담습니다.
- 지표마다 상세 페이지 주소(link)를 함께 담아, 화면에서 지표명을 눌러 열 수 있게 합니다.
- 결과를 Premium/calendar/econ-calendar.js(window.HANS_ECON_CALENDAR)와 .json 으로 저장합니다.
- GitHub Actions(.github/workflows/update-econ-calendar.yml)에서 매일 한 번 실행합니다.
"""
import datetime
import json
import pathlib
import re
import time

import requests

HERE = pathlib.Path(__file__).resolve().parent
OUT_JS = HERE / "econ-calendar.js"
OUT_JSON = HERE / "econ-calendar.json"

API_URL = "https://economic-calendar.tradingview.com/events"

# 지표별 상세 페이지(차트·설명·과거 발표값)와, 지표 정보가 없을 때 쓸 캘린더 주소입니다.
CALENDAR_URL = "https://www.tradingview.com/economic-calendar/"
SYMBOL_URL = "https://www.tradingview.com/symbols/%s/"


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
    "Origin": "https://www.tradingview.com",
    "Referer": "https://www.tradingview.com/",
}

KST = datetime.timezone(datetime.timedelta(hours=9))
DAYS = ["월", "화", "수", "목", "금", "토", "일"]
MONTHS = {
    "jan": "01", "feb": "02", "mar": "03", "apr": "04", "may": "05", "jun": "06",
    "jul": "07", "aug": "08", "sep": "09", "oct": "10", "nov": "11", "dec": "12",
}

# 지표 이름을 한국어로 옮깁니다. 앞쪽(구체적인) 항목이 먼저 맞습니다.
KO_NAMES = [
    ("core pce price index", "근원 PCE 물가지수"),
    ("pce price index", "PCE 물가지수"),
    ("core cpi", "근원 소비자물가지수"),
    ("core consumer price", "근원 소비자물가지수"),
    ("cpi", "소비자물가지수"),
    ("core ppi", "근원 생산자물가지수"),
    ("ppi", "생산자물가지수"),
    ("non farm payrolls", "비농업 고용자수"),
    ("nonfarm payrolls", "비농업 고용자수"),
    ("adp employment change", "ADP 민간고용"),
    ("average hourly earnings", "시간당 평균임금"),
    ("unemployment rate", "실업률"),
    ("initial jobless claims", "신규 실업수당 청구건수"),
    ("continuing jobless claims", "계속 실업수당 청구건수"),
    ("jolts job openings", "JOLTs 구인건수"),
    ("fed interest rate decision", "연준 기준금리 결정"),
    ("interest rate decision", "연준 기준금리 결정"),
    ("interest rate", "연준 기준금리"),
    ("core inflation rate", "근원 소비자물가지수"),
    ("inflation rate", "소비자물가지수"),
    ("fomc economic projections", "FOMC 경제전망"),
    ("fomc minutes", "FOMC 의사록"),
    ("fomc", "FOMC"),
    ("fed chair", "연준 의장 발언"),
    ("ism manufacturing pmi", "ISM 제조업 PMI"),
    ("ism services pmi", "ISM 서비스업 PMI"),
    ("ism manufacturing", "ISM 제조업지수"),
    ("ism services", "ISM 서비스업지수"),
    ("s&p global manufacturing pmi", "S&P 글로벌 제조업 PMI"),
    ("s&p global services pmi", "S&P 글로벌 서비스업 PMI"),
    ("gdp growth rate", "GDP 성장률"),
    ("gdp price index", "GDP 물가지수"),
    ("retail sales", "소매판매"),
    ("durable goods orders", "내구재 주문"),
    ("personal spending", "개인소비지출"),
    ("personal income", "개인소득"),
    ("michigan consumer sentiment", "미시건 소비자심리지수"),
    ("cb consumer confidence", "CB 소비자신뢰지수"),
    ("consumer confidence", "소비자신뢰지수"),
    ("existing home sales", "기존주택판매"),
    ("new home sales", "신규주택판매"),
    ("pending home sales", "잠정 주택판매"),
    ("building permits", "건축허가"),
    ("housing starts", "주택착공"),
    ("trade balance", "무역수지"),
    ("industrial production", "산업생산"),
    ("capacity utilization", "설비가동률"),
    ("empire state", "엠파이어스테이트 제조업지수"),
    ("philadelphia fed", "필라델피아 연준 제조업지수"),
    ("chicago pmi", "시카고 PMI"),
    ("eia crude oil inventories", "EIA 원유재고"),
    ("wholesale inventories", "도매재고"),
    ("business inventories", "기업재고"),
    ("factory orders", "공장주문"),
    ("import price", "수입물가지수"),
    ("export price", "수출물가지수"),
]

SUFFIXES = [
    (r"\bMoM\b", "전월비"),
    (r"\bQoQ\b", "전분기비"),
    (r"\bYoY\b", "전년비"),
    (r"\bPrel\b", "예비치"),
    (r"\bFinal\b", "확정치"),
    (r"\bAdv\b", "속보치"),
    (r"\b2nd Est\b", "2차 추정"),
    (r"\b3rd Est\b", "3차 추정"),
    (r"\b1st Est\b", "1차 추정"),
]


def log(message):
    print(message, flush=True)


def http_json(url, params, tries=4, timeout=30):
    """JSON 을 읽어 옵니다. 잠깐 막힐 때를 대비해 몇 번 다시 시도합니다."""
    last_error = None
    for attempt in range(tries):
        try:
            response = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
            if response.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as error:
            last_error = error
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("경제 캘린더를 읽지 못했습니다: %s" % last_error)


def korean_name(title):
    """'Core CPI MoM' 처럼 영어로 된 지표명을 '근원 소비자물가지수 (전월비)' 로 옮깁니다."""
    text = title or ""
    tags = []
    for pattern, word in SUFFIXES:
        if re.search(pattern, text, flags=re.I):
            tags.append(word)
            text = re.sub(pattern, " ", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip()
    lowered = text.lower()
    name = text
    for key, value in KO_NAMES:
        if key in lowered:
            name = value
            break
    if tags:
        name = "%s (%s)" % (name, "·".join(tags))
    return name


def korean_period(period):
    """'Oct. 2026' -> '2026.10', 'Dec. 9, 2026' -> '2026.12.9', 'Q3 2026' -> '2026 Q3'."""
    text = (period or "").strip()
    match = re.match(r"^([A-Za-z]{3})\.?\s*(\d{4})$", text)
    if match:
        month = MONTHS.get(match.group(1).lower())
        if month:
            return "%s.%s" % (match.group(2), month)
    match = re.match(r"^([A-Za-z]{3})\.?\s*(\d{1,2}),\s*(\d{4})$", text)
    if match:
        month = MONTHS.get(match.group(1).lower())
        if month:
            return "%s.%s.%d" % (match.group(3), month, int(match.group(2)))
    match = re.match(r"^(Q[1-4])\s*(\d{4})$", text, flags=re.I)
    if match:
        return "%s %s" % (match.group(2), match.group(1).upper())
    return text


def fmt_value(value, unit, scale):
    """숫자 + 단위(K, %, 없음)를 화면에 보이기 좋게 만듭니다."""
    if value is None or value == "":
        return ""
    if isinstance(value, float):
        if value == int(value):
            text = str(int(value))
        else:
            text = ("%.4f" % value).rstrip("0").rstrip(".")
    else:
        text = str(value)
    return "%s%s%s" % (text, scale or "", unit or "")


def parse_utc(stamp):
    """'2026-11-25T13:30:00.000Z' -> 한국시간 datetime."""
    cleaned = (stamp or "").replace("Z", "+00:00")
    try:
        moment = datetime.datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment.astimezone(KST)


def detail_link(ticker):
    """'ECONOMICS:USBCOI' -> 지표 상세 페이지 주소. 지표 정보가 없으면 캘린더 주소."""
    symbol = (ticker or "").strip().upper()
    if not re.match(r"^[A-Z0-9:_-]+$", symbol):
        return CALENDAR_URL
    return SYMBOL_URL % symbol.replace(":", "-")


def build_event(item):
    moment = parse_utc(item.get("date"))
    if moment is None:
        return None
    unit = item.get("unit") or ""
    scale = item.get("scale") or ""
    return {
        "id": str(item.get("id") or ""),
        "dt": moment.strftime("%Y-%m-%d %H:%M"),
        "date": "%d/%d" % (moment.month, moment.day),
        "day": DAYS[moment.weekday()],
        "time": moment.strftime("%H:%M"),
        "dayKey": moment.strftime("%Y-%m-%d"),
        "title": item.get("title") or "",
        "name": korean_name(item.get("title")),
        "period": korean_period(item.get("period")),
        "actual": fmt_value(item.get("actual"), unit, scale),
        "forecast": fmt_value(item.get("forecast"), unit, scale),
        "previous": fmt_value(item.get("previous"), unit, scale),
        "stars": 3,
        "link": detail_link(item.get("ticker")),
    }



def week_events(events, start, end):
    rows = [event for event in events if start.isoformat() <= event["dayKey"] <= end.isoformat()]
    rows.sort(key=lambda event: event["dt"])
    return rows


def range_label(start, end):
    return "%d/%d~%d/%d" % (start.month, start.day, end.month, end.day)


def main():
    now = datetime.datetime.now(KST)
    monday = (now - datetime.timedelta(days=now.weekday())).date()
    this_start = monday
    this_end = monday + datetime.timedelta(days=6)
    next_start = monday + datetime.timedelta(days=7)
    next_end = monday + datetime.timedelta(days=13)

    # 한국시간 기준 이번 주 월요일 ~ 다음 주 일요일을 조금 넉넉히 조회한 뒤 날짜로 다시 걸러냅니다.
    query_from = datetime.datetime.combine(
        this_start - datetime.timedelta(days=1), datetime.time(0, 0), tzinfo=KST
    )
    query_to = datetime.datetime.combine(
        next_end + datetime.timedelta(days=1), datetime.time(0, 0), tzinfo=KST
    )

    payload = http_json(API_URL, {
        "from": query_from.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "to": query_to.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "countries": "US",
        "minImportance": "1",  # 1 = 중요도 최상위(★★★)
    })
    raw = payload.get("result") if isinstance(payload, dict) else payload

    events = []
    for item in raw or []:
        if (item.get("country") or "").upper() != "US":
            continue
        event = build_event(item)
        if event is not None:
            events.append(event)

    data = {
        "updated": now.strftime("%Y-%m-%d %H:%M KST"),
        "source": "TradingView 경제 캘린더 · 미국 ★★★",
        "weeks": [
            {
                "id": "this",
                "title": "이번 주",
                "range": range_label(this_start, this_end),
                "events": week_events(events, this_start, this_end),
            },
            {
                "id": "next",
                "title": "다음 주",
                "range": range_label(next_start, next_end),
                "events": week_events(events, next_start, next_end),
            },
        ],
    }

    OUT_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    OUT_JS.write_text(
        "window.HANS_ECON_CALENDAR = %s;\n"
        % json.dumps(data, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    for week in data["weeks"]:
        log("%s(%s): %d건" % (week["title"], week["range"], len(week["events"])))
        for event in week["events"]:
            log(
                "  %s(%s) %s %s / 실제 %s 예상 %s 이전 %s"
                % (
                    event["date"],
                    event["day"],
                    event["time"],
                    event["name"],
                    event["actual"] or "-",
                    event["forecast"] or "-",
                    event["previous"] or "-",
                )
            )
    log("저장: %s" % OUT_JS)


if __name__ == "__main__":
    main()
