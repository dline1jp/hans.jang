# -*- coding: utf-8 -*-
"""한스장랩 홈(index.html) 상단 '주요 뉴스' 링크를 매시간 갱신합니다.

    python Premium/news/update_news.py

수집처
1. 연합인포맥스  https://news.einfomax.co.kr/news/articleList.html
   - 해외주식(S1N21)·국제뉴스(S1N23) RSS 에서 오늘 주요 미국 뉴스 5개
   - 증권(S1N2) RSS 에서 오늘 주요 한국 뉴스 2개
2. 블록미디어    https://www.blockmedia.co.kr/feed/  → 오늘 주요 뉴스 7개
3. 인베스팅닷컴  https://kr.investing.com/rss/news.rss → 오늘 주요 뉴스 7개
4. 머니투데이    https://www.mt.co.kr/stock            → 오늘 주요 뉴스 7개
5. 네이버증권    https://stock.naver.com/news          → 많이 본 뉴스 4개 + 해외 뉴스 3개
6. 야후파이낸스  https://feeds.finance.yahoo.com/rss/2.0/headline → 뉴스 7개 (제목 한글 번역)
7. 한국경제      https://www.hankyung.com/             → 헤드라인(주요뉴스) 9개

출력
- news-data.json : 페이지가 fetch 로 다시 읽는 데이터 (매시간 새로고침)
- news-data.js   : 위와 같은 내용을 window.HANS_NEWS 로 감싼 파일 (첫 렌더링용)

한 곳이라도 수집에 실패하면 직전 파일의 해당 묶음을 그대로 유지합니다.
"""
import html
import json
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
DATA_JSON = HERE / "news-data.json"
DATA_JS = HERE / "news-data.js"
CACHE_JSON = HERE / "translation-cache.json"

KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST)
TODAY = NOW.date()

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
}
TIMEOUT = 25

# 미국 뉴스로 볼 만한 제목 키워드
US_HINT = re.compile(
    r"미국|美\b|美 |뉴욕|월가|연준|FOMC|나스닥|다우|S&P|달러|엔비디아|테슬라|애플|"
    r"마이크로소프트|구글|아마존|메타|브로드컴|마이크론|팔란티어|월스트리트|백악관|트럼프|"
    r"국채|고용|물가|CPI|실업|관세|비트코인"
)


def log(message):
    """콘솔/액션 로그에 진행 상황을 남깁니다."""
    print(message)
    sys.stdout.flush()


def http_get(url, params=None, timeout=TIMEOUT, tries=3, headers=None):
    """실패하면 잠시 쉬었다가 다시 시도합니다. headers 를 넘기면 기본 헤더를 대신합니다."""
    last_error = None
    for attempt in range(tries):
        try:
            response = requests.get(url, params=params, headers=headers or HEADERS, timeout=timeout)
            if response.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError("HTTP %s" % response.status_code)
            response.raise_for_status()
            return response
        except Exception as exc:  # noqa: BLE001 - 어떤 오류든 재시도
            last_error = exc
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError("%s 요청 실패: %s" % (url, last_error))


def clean_text(raw):
    """HTML 엔티티/태그/공백을 정리합니다."""
    text = raw or ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = unicodedata.normalize("NFC", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_dt(raw):
    """여러 형식의 날짜 문자열을 KST aware datetime 으로 바꿉니다."""
    text = (raw or "").strip()
    if not text:
        return None
    try:
        dt = parsedate_to_datetime(text)  # RSS RFC822
        if dt:
            return dt.astimezone(KST) if dt.tzinfo else dt.replace(tzinfo=KST)
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.astimezone(KST) if dt.tzinfo else dt.replace(tzinfo=KST)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y.%m.%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=KST)
        except ValueError:
            continue
    return None


def time_label(dt):
    """오늘이면 시:분, 아니면 월/일 시:분 으로 표시합니다."""
    if not dt:
        return ""
    local = dt.astimezone(KST)
    if local.date() == TODAY:
        return local.strftime("%H:%M")
    return local.strftime("%m/%d %H:%M")


def is_today(dt):
    return bool(dt) and dt.astimezone(KST).date() == TODAY


def make_item(title, url, dt=None, meta=""):
    title = clean_text(title)
    if not title or not url:
        return None
    return {
        "title": title,
        "url": url,
        "time": time_label(dt),
        "meta": clean_text(meta),
        "_dt": dt,
    }


def dedupe(items):
    """같은 제목/주소는 한 번만 남깁니다."""
    out = []
    seen_title = set()
    seen_url = set()
    for item in items:
        if not item:
            continue
        key_title = re.sub(r"[\s\"'“”‘’·…\-\[\]()]", "", item["title"]).lower()
        if key_title in seen_title or item["url"] in seen_url:
            continue
        seen_title.add(key_title)
        seen_url.add(item["url"])
        out.append(item)
    return out


def order(items, hint=None):
    """오늘 기사 → (힌트 키워드 일치) → 최신 순으로 정렬합니다."""
    return sorted(
        items,
        key=lambda item: (
            is_today(item.get("_dt")),
            bool(hint and hint.search(item["title"])),
            item.get("_dt") or datetime(1970, 1, 1, tzinfo=KST),
        ),
        reverse=True,
    )


def strip_private(items):
    """_dt 처럼 내부에서만 쓰는 키를 빼고 돌려줍니다."""
    return [
        {key: value for key, value in item.items() if not key.startswith("_")}
        for item in items
    ]


def pick(items, limit, hint=None):
    """오늘 기사 우선으로 limit 개를 고르고, 모자라면 최신 기사로 채웁니다."""
    return strip_private(order(dedupe(items), hint)[:limit])


def rss_items(url, headers=None):
    """RSS/Atom 피드를 [{title, link, date}] 로 파싱합니다."""
    response = http_get(url, headers=headers)
    root = ET.fromstring(response.content)
    out = []
    for node in root.iter():
        if node.tag.split("}")[-1] not in ("item", "entry"):
            continue
        title = ""
        link = ""
        date = ""
        for child in node:
            name = child.tag.split("}")[-1]
            if name == "title" and child.text:
                title = child.text
            elif name == "link":
                link = child.get("href") or (child.text or "")
            elif name in ("pubDate", "published", "updated", "date") and child.text:
                date = child.text
        if title and link:
            out.append({"title": title, "link": link.strip(), "date": date})
    return out


# ---------------------------------------------------------------- 연합인포맥스
EINFOMAX_RSS = "https://news.einfomax.co.kr/rss/%s.xml"
EINFOMAX_US_FEEDS = ["S1N21", "S1N23"]  # 해외주식, 국제뉴스
EINFOMAX_KR_FEEDS = ["S1N2"]  # 증권


def einfomax_feed(code):
    items = []
    for row in rss_items(EINFOMAX_RSS % code):
        items.append(
            make_item(row["title"], row["link"], parse_dt(row["date"]), "연합인포맥스")
        )
    return dedupe(items)


def fetch_einfomax():
    us = []
    for code in EINFOMAX_US_FEEDS:
        us.extend(einfomax_feed(code))
    kr = []
    for code in EINFOMAX_KR_FEEDS:
        kr.extend(einfomax_feed(code))
    log("  연합인포맥스: 미국 후보 %d건 / 한국 후보 %d건" % (len(us), len(kr)))
    return [
        {"name": "오늘 주요 미국 뉴스", "items": pick(us, 5, US_HINT)},
        {"name": "오늘 주요 한국 뉴스", "items": pick(kr, 2)},
    ]


# ------------------------------------------------------------------ 블록미디어
def fetch_blockmedia():
    rows = rss_items("https://www.blockmedia.co.kr/feed/")
    items = [
        make_item(row["title"], row["link"].split("?utm_")[0], parse_dt(row["date"]), "블록미디어")
        for row in rows
    ]
    log("  블록미디어: 후보 %d건" % len(items))
    return [{"name": "오늘 주요 뉴스", "items": pick(items, 7)}]


# ---------------------------------------------------------------- 인베스팅닷컴
def fetch_investing():
    rows = rss_items("https://kr.investing.com/rss/news.rss")
    items = [
        make_item(row["title"], row["link"], parse_dt(row["date"]), "인베스팅닷컴")
        for row in rows
    ]
    log("  인베스팅닷컴: 후보 %d건" % len(items))
    return [{"name": "오늘 주요 뉴스", "items": pick(items, 7)}]


# ------------------------------------------------------------------ 머니투데이
MT_ITEM = re.compile(
    r'<h[23][^>]*class="[^"]*title[^"]*"[^>]*>\s*'
    r'<a[^>]*href="(https://www\.mt\.co\.kr/stock/\d{4}/\d{2}/\d{2}/\d+)"[^>]*>(.*?)</a>',
    re.S,
)


def fetch_mt():
    text = http_get("https://www.mt.co.kr/stock").text
    items = []
    for link, raw_title in MT_ITEM.findall(text):
        # 기사번호 14자리가 발행 시각(YYYYMMDDHHMMSS)입니다.
        stamp = re.search(r"/stock/\d{4}/\d{2}/\d{2}/(\d{14})", link)
        if not stamp:
            continue
        raw = stamp.group(1)
        try:
            published = datetime(
                int(raw[0:4]),
                int(raw[4:6]),
                int(raw[6:8]),
                int(raw[8:10]),
                int(raw[10:12]),
                int(raw[12:14]),
                tzinfo=KST,
            )
        except ValueError:
            continue
        items.append(make_item(raw_title, link, published, "머니투데이"))
    items = dedupe(items)
    todays = [item for item in items if is_today(item["_dt"])]
    log("  머니투데이: 후보 %d건 (오늘 %d건)" % (len(items), len(todays)))
    return [{"name": "오늘 주요 뉴스", "items": pick(items, 7)}]


# ------------------------------------------------------------------ 네이버증권
NAVER_RANK_API = "https://stock.naver.com/api/domestic/news/list"
NAVER_WORLD_API = "https://stock.naver.com/api/foreign/news/v1/foreign"


def fetch_naver():
    rank_items = []
    payload = http_get(
        NAVER_RANK_API,
        params={
            "category": "RANKNEWS",
            "page": 1,
            "pageSize": 10,
            "date": TODAY.strftime("%Y%m%d"),
        },
    ).json()
    for row in payload.get("articles") or []:
        office = row.get("officeId") or ""
        article = row.get("articleId") or ""
        if not office or not article:
            continue
        rank_items.append(
            make_item(
                row.get("title"),
                "https://n.news.naver.com/article/%s/%s" % (office, article),
                parse_dt(row.get("datetime")),
                row.get("officeHname") or "네이버증권",
            )
        )
    rank_items = dedupe(rank_items)

    world_items = []
    world_payload = http_get(
        NAVER_WORLD_API, params={"size": 10, "date": TODAY.strftime("%Y-%m-%d")}
    ).json()
    for row in world_payload.get("items") or []:
        article = row.get("articleId") or ""
        office = row.get("officeId") or ""
        if not article:
            continue
        world_items.append(
            make_item(
                row.get("title"),
                "https://stock.naver.com/news/worldnews/%s?officeId=%s" % (article, office),
                parse_dt(row.get("datetime")),
                row.get("officeName") or "네이버증권",
            )
        )
    world_items = dedupe(world_items)

    log("  네이버증권: 많이본 %d건 / 해외 %d건" % (len(rank_items), len(world_items)))
    return [
        {"name": "많이 본 뉴스", "items": pick(rank_items, 4)},
        {"name": "해외 뉴스", "items": pick(world_items, 3)},
    ]


# ---------------------------------------------------------------- 야후파이낸스
YAHOO_FEEDS = [
    "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EGSPC&region=US&lang=en-US",
    "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EIXIC&region=US&lang=en-US",
    "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EDJI&region=US&lang=en-US",
]


def fetch_yahoo():
    items = []
    for feed in YAHOO_FEEDS:
        for row in rss_items(feed):
            items.append(make_item(row["title"], row["link"], parse_dt(row["date"]), "야후파이낸스"))
    items = dedupe(items)
    log("  야후파이낸스: 후보 %d건" % len(items))
    return [{"name": "뉴스 (제목 한글 번역)", "items": pick(items, 7)}]


# ------------------------------------------------------------------- 한국경제
HANKYUNG_MAIN = "https://www.hankyung.com/"
HANKYUNG_RSS = "https://www.hankyung.com/feed/all-news"
HANKYUNG_LIMIT = 9  # 카드에 보여줄 기사 수
# 브라우저 UA 는 봇 차단(403)에 걸리고, 피드리더 UA 는 통과합니다.
HANKYUNG_HEADERS = {
    "User-Agent": "Feedly/1.0 (+http://www.feedly.com/fetcher.html; 1 subscriber)",
    "Accept": "text/html,application/xhtml+xml,application/rss+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9",
}
HANKYUNG_HEADLINE = re.compile(
    r'<h2 class="news-tit">\s*<a href="(https://www\.hankyung\.com/article/(\d{8})\d+)"[^>]*>(.*?)</a>',
    re.S,
)
HANKYUNG_PUBLISHED = re.compile(r'"datePublished"\s*:\s*"([0-9T:+\-]{16,32})"')


def hankyung_article_time(url):
    """기사 페이지의 datePublished 로 발행 시각을 읽습니다."""
    try:
        page = http_get(url, headers=HANKYUNG_HEADERS, tries=2).text
    except Exception:  # noqa: BLE001 - 시각을 못 읽어도 기사는 넣습니다.
        return None
    match = HANKYUNG_PUBLISHED.search(page)
    return parse_dt(match.group(1)) if match else None


def hankyung_headline_rows():
    """메인 상단 헤드라인 블록의 기사를 화면 순서대로 읽습니다."""
    text = http_get(HANKYUNG_MAIN, headers=HANKYUNG_HEADERS).text
    start = text.find('<div class="headline">')
    if start < 0:
        return []
    end = text.find('class="module-tit', start)
    block = text[start:end if end > start else len(text)]
    rows = []
    seen = set()
    for url, day, raw in HANKYUNG_HEADLINE.findall(block):
        if url in seen:
            continue
        seen.add(url)
        rows.append({"url": url, "day": day, "title": clean_text(raw)})
    return rows


def fetch_hankyung():
    rows = hankyung_headline_rows()
    # RSS 는 최근 50건의 시각을 알려주므로 먼저 활용하고, 없으면 기사 페이지를 봅니다.
    feed_rows = []
    try:
        feed_rows = rss_items(HANKYUNG_RSS, headers=HANKYUNG_HEADERS)
    except Exception as exc:  # noqa: BLE001 - 시각을 못 채워도 기사는 넣습니다.
        log("  한국경제: RSS 조회 실패 (%s)" % exc)
    feed_times = {row["link"]: parse_dt(row["date"]) for row in feed_rows}

    items = []
    for row in rows:
        published = feed_times.get(row["url"]) or hankyung_article_time(row["url"])
        item = make_item(row["title"], row["url"], published, "한국경제")
        if not item:
            continue
        item["_today"] = is_today(published) or row["day"] == TODAY.strftime("%Y%m%d")
        items.append(item)

    todays = [item for item in items if item["_today"]]
    rest = [item for item in items if not item["_today"]]
    log("  한국경제: 헤드라인 %d건 (오늘 %d건)" % (len(items), len(todays)))
    # 헤드라인은 편집자가 고른 순서라 시간 정렬 대신 화면 순서를 지킵니다.
    chosen = (todays + rest)[:HANKYUNG_LIMIT]

    # 헤드라인이 모자라면 최신 뉴스로 채워 카드 개수를 맞춥니다.
    if len(chosen) < HANKYUNG_LIMIT and feed_rows:
        seen = {item["url"] for item in chosen}
        extra = []
        for row in feed_rows:
            link = row["link"].split("?")[0]
            if link in seen:
                continue
            seen.add(link)
            extra.append(make_item(row["title"], link, parse_dt(row["date"]), "한국경제"))
        extra = [item for item in dedupe(extra) if item]
        extra_today = [item for item in extra if is_today(item["_dt"])]
        extra_rest = [item for item in extra if not is_today(item["_dt"])]
        chosen += (extra_today + extra_rest)[: HANKYUNG_LIMIT - len(chosen)]

    return [{"name": "오늘 주요 뉴스", "items": strip_private(chosen)}]


# -------------------------------------------------------------------- 번역
TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
HANGUL = re.compile(r"[가-힣]")


def load_cache():
    try:
        with CACHE_JSON.open(encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return {key: value for key, value in data.items() if isinstance(value, str)}
    except (OSError, ValueError):
        pass
    return {}


def save_cache(cache):
    rows = dict(list(cache.items())[-500:])
    with CACHE_JSON.open("w", encoding="utf-8") as handle:
        json.dump(rows, handle, ensure_ascii=False, indent=1)


def translate(text, cache):
    """영문 제목을 구글 번역으로 한글화합니다. 실패하면 원문을 그대로 씁니다."""
    source = clean_text(text)
    if not source or HANGUL.search(source):
        return source
    if source in cache:
        return cache[source]
    for attempt in range(3):
        try:
            response = requests.get(
                TRANSLATE_URL,
                params={"client": "gtx", "sl": "en", "tl": "ko", "dt": "t", "q": source},
                headers=HEADERS,
                timeout=20,
            )
            if response.status_code == 200:
                data = response.json()
                translated = "".join(part[0] for part in data[0] if part and part[0]).strip()
                if translated:
                    cache[source] = translated
                    return translated
            elif response.status_code in (429, 500, 503):
                time.sleep(2.0 * (attempt + 1))
                continue
        except Exception:  # noqa: BLE001 - 번역 실패는 치명적이지 않음
            time.sleep(1.5 * (attempt + 1))
    return source


def translate_groups(groups, cache):
    """영문 제목(주로 야후파이낸스)만 한글로 바꾸고 원문은 original 에 남깁니다."""
    for group in groups:
        for block in group["blocks"]:
            for item in block["items"]:
                if HANGUL.search(item["title"]):
                    continue
                original = item["title"]
                item["title"] = translate(original, cache)
                item["original"] = original


# -------------------------------------------------------------------- 실행
SOURCES = [
    ("einfomax", "연합인포맥스", "https://news.einfomax.co.kr/news/articleList.html", fetch_einfomax),
    ("blockmedia", "블록미디어", "https://www.blockmedia.co.kr/", fetch_blockmedia),
    ("investing", "인베스팅닷컴", "https://kr.investing.com/news/", fetch_investing),
    ("mt", "머니투데이", "https://www.mt.co.kr/stock", fetch_mt),
    ("hankyung", "한국경제", "https://www.hankyung.com/", fetch_hankyung),
    ("naver", "네이버증권", "https://stock.naver.com/news", fetch_naver),
    ("yahoo", "야후파이낸스", "https://finance.yahoo.com/", fetch_yahoo),
]


def load_previous():
    try:
        with DATA_JSON.open(encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def write_output(payload):
    DATA_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    DATA_JS.write_text(
        "/* Premium/news/update_news.py 가 매시간 다시 만듭니다. 직접 고치지 마세요. */\n"
        "window.HANS_NEWS = "
        + json.dumps(payload, ensure_ascii=False, indent=1)
        + ";\n",
        encoding="utf-8",
    )


def main():
    log("주요 뉴스 갱신 시작 (%s KST)" % NOW.strftime("%Y-%m-%d %H:%M"))
    previous = load_previous()
    previous_groups = {
        group.get("id"): group
        for group in previous.get("groups") or []
        if isinstance(group, dict)
    }
    cache = load_cache()

    groups = []
    for key, name, url, fetcher in SOURCES:
        try:
            blocks = fetcher()
        except Exception as exc:  # noqa: BLE001 - 한 곳이 죽어도 나머지는 살림
            log("  ! %s 수집 실패: %s" % (name, exc))
            blocks = []
        blocks = [block for block in blocks if block.get("items")]
        if not blocks:
            old = previous_groups.get(key)
            if old and old.get("blocks"):
                log("  · %s: 직전 수집분 유지" % name)
                blocks = old["blocks"]
            else:
                log("  · %s: 표시할 기사 없음" % name)
        groups.append({"id": key, "name": name, "url": url, "blocks": blocks})

    translate_groups(groups, cache)
    save_cache(cache)

    total = sum(len(block["items"]) for group in groups for block in group["blocks"])
    log("  기사 합계: %d건" % total)

    if previous.get("groups") == groups:
        log("변경 없음 - 파일을 그대로 둡니다.")
        return 0

    payload = {
        "updated": NOW.isoformat(timespec="minutes"),
        "updatedLabel": NOW.strftime("%Y-%m-%d %H:%M"),
        "groups": groups,
    }
    write_output(payload)
    log("저장 완료: %s, %s" % (DATA_JSON.name, DATA_JS.name))
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    sys.exit(main())



