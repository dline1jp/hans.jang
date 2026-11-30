# -*- coding: utf-8 -*-
"""한스장랩 홈(index.html) 상단 '주요 뉴스' 링크를 매시간 갱신합니다.

    python Premium/news/update_news.py

수집처 (카드에 보이는 순서)
1. 야후파이낸스  https://feeds.finance.yahoo.com/rss/2.0/headline → 뉴스 10개 (제목·본문 한글 번역)
2. 연합인포맥스  https://news.einfomax.co.kr/news/articleList.html
   - 해외주식(S1N21)·국제뉴스(S1N23) RSS 에서 오늘 주요 미국 뉴스 10개
3. 블록미디어    https://www.blockmedia.co.kr/feed/  → 오늘 주요 뉴스 10개
4. 인베스팅닷컴  https://kr.investing.com/rss/news.rss → 오늘 주요 뉴스 7개
5. 한국경제      https://www.hankyung.com/             → 헤드라인(주요뉴스) 9개
6. 네이버증권    https://stock.naver.com/news          → 많이 본 뉴스 4개 + 해외 뉴스 3개

출력
- news-data.json     : 페이지가 fetch 로 다시 읽는 데이터 (매시간 새로고침)
- news-data.js       : 위와 같은 내용을 window.HANS_NEWS 로 감싼 파일 (첫 렌더링용)
- news-articles.json : 야후파이낸스 기사 본문 번역 (article.html 이 읽어 갑니다)
- hotissue-data.js   : '오늘의 미국증시 핫이슈' 단어구름용 헤드라인(한글) 묶음
- hotissue-data.json : 위와 같은 내용의 json 판

기사 등급
- 기사마다 grade 를 붙입니다. (제목에 걸린 핫이슈 키워드 2개 이상 = 핫이슈, 1개 = 주요, 0개 = 일반)
- 메인(index.html)은 '핫이슈' 등급만 보여 주고, 그 기사가 3건보다 적으면 '주요' 등급으로 채웁니다.
- 프리미엄(한스장 타점) 페이지는 등급과 상관없이 야후파이낸스 기사를 모두 보여 줍니다.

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
from urllib.parse import urlparse

import requests

HERE = Path(__file__).resolve().parent
DATA_JSON = HERE / "news-data.json"
DATA_JS = HERE / "news-data.js"
CACHE_JSON = HERE / "translation-cache.json"
ARTICLES_JSON = HERE / "news-articles.json"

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
    """RSS/Atom 피드를 [{title, link, date, desc}] 로 파싱합니다."""
    response = http_get(url, headers=headers)
    root = ET.fromstring(response.content)
    out = []
    for node in root.iter():
        if node.tag.split("}")[-1] not in ("item", "entry"):
            continue
        title = ""
        link = ""
        date = ""
        desc = ""
        for child in node:
            name = child.tag.split("}")[-1]
            if name == "title" and child.text:
                title = child.text
            elif name == "link":
                link = child.get("href") or (child.text or "")
            elif name in ("pubDate", "published", "updated", "date") and child.text:
                date = child.text
            elif name in ("description", "summary") and child.text:
                desc = child.text
        if title and link:
            out.append(
                {
                    "title": title,
                    "link": link.strip(),
                    "date": date,
                    "desc": clean_text(desc)[:300],
                }
            )
    return out


# ---------------------------------------------------------------- 연합인포맥스
EINFOMAX_RSS = "https://news.einfomax.co.kr/rss/%s.xml"
EINFOMAX_US_FEEDS = ["S1N21", "S1N23"]  # 해외주식, 국제뉴스
EINFOMAX_LIMIT = 10  # 오늘 주요 미국 뉴스 카드에 보여줄 기사 수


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
    log("  연합인포맥스: 미국 후보 %d건" % len(us))
    return [{"name": "오늘 주요 미국 뉴스", "items": pick(us, EINFOMAX_LIMIT, US_HINT)}]


# ------------------------------------------------------------------ 블록미디어
BLOCKMEDIA_LIMIT = 10  # 오늘 주요 뉴스 카드에 보여줄 기사 수


def fetch_blockmedia():
    rows = rss_items("https://www.blockmedia.co.kr/feed/")
    items = [
        make_item(row["title"], row["link"].split("?utm_")[0], parse_dt(row["date"]), "블록미디어")
        for row in rows
    ]
    log("  블록미디어: 후보 %d건" % len(items))
    return [{"name": "오늘 주요 뉴스", "items": pick(items, BLOCKMEDIA_LIMIT)}]


# ---------------------------------------------------------------- 인베스팅닷컴
def fetch_investing():
    rows = rss_items("https://kr.investing.com/rss/news.rss")
    items = [
        make_item(row["title"], row["link"], parse_dt(row["date"]), "인베스팅닷컴")
        for row in rows
    ]
    log("  인베스팅닷컴: 후보 %d건" % len(items))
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
YAHOO_LIMIT = 10  # 뉴스 카드에 보여줄 기사 수


def fetch_yahoo():
    items = []
    for feed in YAHOO_FEEDS:
        for row in rss_items(feed):
            items.append(make_item(row["title"], row["link"], parse_dt(row["date"]), "야후파이낸스"))
    items = dedupe(items)
    log("  야후파이낸스: 후보 %d건" % len(items))
    return [{"name": "뉴스 (본문 한글 번역)", "items": pick(items, YAHOO_LIMIT)}]


# ------------------------------------------------- 오늘의 미국증시 핫이슈 자료
# 첫 화면의 '오늘의 미국증시 핫이슈' 단어구름은 예전에 브라우저가 r.jina.ai 로
# 야후 RSS 를 긁었지만, r.jina.ai 가 API 키를 요구하면서 막혔습니다.
# 이제는 이 스크립트가 헤드라인을 모아 hotissue-data.js 로 미리 만들어 두고,
# 화면은 그 파일만 읽습니다. (번역도 여기서 미리 끝냅니다)
HOT_FEEDS = YAHOO_FEEDS + [
    "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5ETNX&region=US&lang=en-US",
    "https://feeds.finance.yahoo.com/rss/2.0/headline?s=CL%3DF&region=US&lang=en-US",
    "https://feeds.finance.yahoo.com/rss/2.0/headline?s=DX-Y.NYB&region=US&lang=en-US",
    "https://feeds.finance.yahoo.com/rss/2.0/headline?s=BTC-USD&region=US&lang=en-US",
]
HOT_LIMIT = 90  # 단어구름에 쓸 헤드라인 수
HOT_JSON = HERE / "hotissue-data.json"
HOT_JS = HERE / "hotissue-data.js"


def fetch_hot_rows():
    """핫이슈 단어구름에 쓸 야후파이낸스 헤드라인을 최신 순으로 모읍니다."""
    items = []
    for feed in HOT_FEEDS:
        try:
            rows = rss_items(feed)
        except Exception as exc:  # noqa: BLE001 - 피드 하나가 죽어도 나머지는 살림
            log("  ! 핫이슈 피드 실패 (%s): %s" % (feed[-24:], exc))
            continue
        for row in rows:
            item = make_item(row["title"], row["link"], parse_dt(row["date"]), "")
            if item:
                item["desc"] = row.get("desc", "")
            items.append(item)
    items = order(dedupe(items))[:HOT_LIMIT]
    log("  핫이슈 후보: %d건" % len(items))
    return items


def load_hot_previous():
    try:
        with HOT_JSON.open(encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data
    except (OSError, ValueError):
        pass
    return {}


def build_hotissue(cache):
    """헤드라인과 한 줄 요약을 한글로 바꿔 화면용 목록을 만듭니다."""
    rows = fetch_hot_rows()
    items = []
    for row in rows:
        original = row["title"]
        summary = row.get("desc") or ""
        items.append(
            {
                "t": translate(original, cache),  # 한글 제목
                "o": original,  # 원문 제목
                "u": row["url"],
                "d": row["time"],
                "s": (translate(summary, cache) if summary else "")[:300],  # 한글 요약
            }
        )
    return items


def save_hotissue(items, previous):
    if not items:
        log("  핫이슈: 새 헤드라인이 없어 직전 자료를 유지합니다.")
        return False
    if previous.get("items") == items:
        log("  핫이슈: 변경 없음")
        return False
    payload = {
        "updated": NOW.isoformat(timespec="minutes"),
        "updatedLabel": NOW.strftime("%Y-%m-%d %H:%M"),
        "source": "Yahoo Finance RSS",
        "items": items,
    }
    body = json.dumps(payload, ensure_ascii=False, indent=1) + "\n"
    HOT_JSON.write_text(body, encoding="utf-8")
    HOT_JS.write_text(
        "/* Premium/news/update_news.py 가 매시간 다시 만듭니다. 직접 고치지 마세요. */\n"
        "window.HANS_HOTISSUE = "
        + body
        + ";\n",
        encoding="utf-8",
    )
    log("저장 완료: %s, %s (%d건)" % (HOT_JSON.name, HOT_JS.name, len(items)))
    return True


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
DICT_TRANSLATE_URL = "https://clients5.google.com/translate_a/t"  # gtx 가 429 로 막힐 때 쓰는 보조 경로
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
    """영문을 구글 번역으로 한글화합니다. 실패하면 원문을 그대로 씁니다."""
    source = clean_text(text)
    if not source or HANGUL.search(source):
        return source
    if source in cache:
        return cache[source]
    for attempt in range(3):
        for translate_fn in (translate_gtx, translate_dict):
            translated = translate_fn(source)
            if translated:
                cache[source] = translated
                return translated
        time.sleep(1.5 * (attempt + 1))
    return source


def translate_gtx(text):
    """기본 번역 경로(translate.googleapis.com). 막히면 빈 문자열."""
    try:
        response = requests.get(
            TRANSLATE_URL,
            params={"client": "gtx", "sl": "en", "tl": "ko", "dt": "t", "q": text},
            headers=HEADERS,
            timeout=20,
        )
        if response.status_code == 200:
            data = response.json()
            return "".join(part[0] for part in data[0] if part and part[0]).strip()
    except Exception:  # noqa: BLE001 - 번역 실패는 치명적이지 않음
        pass
    return ""


def translate_dict(text):
    """gtx 가 429 로 막힐 때 쓰는 보조 경로(clients5, 크롬 사전용). 실패하면 빈 문자열."""
    try:
        response = requests.get(
            DICT_TRANSLATE_URL,
            params={"client": "dict-chrome-ex", "sl": "en", "tl": "ko", "q": text},
            headers=HEADERS,
            timeout=20,
        )
        if response.status_code != 200:
            return ""
        data = response.json()
    except Exception:  # noqa: BLE001
        return ""
    parts = []
    if isinstance(data, list):
        for row in data:
            if isinstance(row, str):
                parts.append(row)
            elif isinstance(row, list) and row and isinstance(row[0], str):
                parts.append(row[0])
    return " ".join(part.strip() for part in parts if part and part.strip()).strip()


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


# ------------------------------------------------------------------- 뉴스 등급
# 화면 코드(index.html) 의 TERMS 와 같은 취지의 키워드입니다. 여기서는 기사 등급만 정합니다.
# 제목에 걸린 키워드 개수 → 2개 이상 '핫이슈', 1개 '주요', 0개 '일반'
HOT_KEYWORDS = [
    ("연준", re.compile(r"연준|federal reserve|\bfed\b|\bfomc\b|파월|powell", re.I)),
    ("금리", re.compile(r"금리|interest rate|rate (cut|hike|decision)|\byields?\b", re.I)),
    ("물가", re.compile(r"물가|인플레|inflation|\bcpi\b|\bpce\b", re.I)),
    ("고용", re.compile(r"고용|실업|payroll|unemployment|jobless", re.I)),
    ("경기", re.compile(r"\bgdp\b|경기침체|recession|consumer confidence|소비자심리", re.I)),
    ("관세", re.compile(r"관세|tariff|무역|trade (deal|war)", re.I)),
    ("실적", re.compile(r"실적|earnings|guidance|가이던스|매출|revenue", re.I)),
    (
        "반도체",
        re.compile(
            r"반도체|semiconductor|\bchips?\b|파운드리|nvidia|엔비디아|hynix|하이닉스|"
            r"micron|마이크론|broadcom|브로드컴|\btsmc\b|\bamd\b",
            re.I,
        ),
    ),
    ("인공지능", re.compile(r"인공지능|artificial intelligence|\bai\b|openai|앤트로픽|anthropic", re.I)),
    (
        "빅테크",
        re.compile(
            r"빅테크|big tech|\bapple\b|애플|microsoft|마이크로소프트|alphabet|구글|google|"
            r"\bamazon\b|아마존|\bmeta\b|메타|tesla|테슬라|palantir|팔란티어",
            re.I,
        ),
    ),
    ("국채", re.compile(r"국채|treasury|\bbond\b", re.I)),
    ("유가", re.compile(r"유가|원유|\bcrude\b|\boil\b|\bopec\b", re.I)),
    ("달러", re.compile(r"달러|\bdollar\b|환율|\bdxy\b", re.I)),
    ("비트코인", re.compile(r"비트코인|bitcoin|이더리움|ethereum|크립토|crypto", re.I)),
    ("중국", re.compile(r"중국|china|홍콩|hong kong", re.I)),
    ("지정학", re.compile(r"이란|\biran\b|전쟁|\bwar\b|제재|sanction|대만|taiwan|우크라이나|ukraine", re.I)),
]
GRADE_HOT = "핫이슈"
GRADE_MAJOR = "주요"
GRADE_NORMAL = "일반"


def grade_label(title):
    """제목에 걸린 핫이슈 키워드 개수로 등급을 정합니다."""
    hits = sum(1 for _label, pattern in HOT_KEYWORDS if pattern.search(title or ""))
    if hits >= 2:
        return GRADE_HOT
    if hits == 1:
        return GRADE_MAJOR
    return GRADE_NORMAL


def grade_groups(groups):
    """기사마다 grade 를 붙입니다. (화면이 등급으로 걸러 보여 줍니다)"""
    counts = {GRADE_HOT: 0, GRADE_MAJOR: 0, GRADE_NORMAL: 0}
    for group in groups:
        for block in group["blocks"]:
            for item in block["items"]:
                item["grade"] = grade_label(item.get("title"))
                counts[item["grade"]] += 1
    log(
        "  등급: %s %d건 / %s %d건 / %s %d건"
        % (GRADE_HOT, counts[GRADE_HOT], GRADE_MAJOR, counts[GRADE_MAJOR], GRADE_NORMAL, counts[GRADE_NORMAL])
    )


# --------------------------------------------------------------- 기사 본문 번역
# 야후파이낸스 링크는 매체가 제각각(fool.com, yahoo 자체 기사 등)이라
# <article> 안의 <p> 를 우선 쓰고, 없으면 caas-body, 그래도 없으면 페이지 전체를 씁니다.
ARTICLE_KEEP = 60        # 저장해 둘 기사 수(최근 순)
ARTICLE_NEW_LIMIT = 24   # 한 번 실행에서 새로 번역할 기사 수
ARTICLE_PARA_LIMIT = 30  # 기사당 문단 상한
ARTICLE_PARA_CHARS = 900  # 문단 길이 상한
ARTICLE_CHUNK = 1000     # 한 요청에 묶어 보낼 글자 수
ARTICLE_BLOCK = re.compile(r'<div class="caas-body">(.*?)</div>\s*</div>', re.S)
ARTICLE_TAG = re.compile(r"<article\b.*?</article>", re.S)
PARA_TAG = re.compile(r"<p\b[^>]*>(.*?)</p>", re.S)
MARKUP_TAG = re.compile(r"<[^>]+>")
# 본문이 아닌 안내 문구/광고 줄
ARTICLE_JUNK = re.compile(
    r"^(share|share on|summarize|key points|image source|read more|advertisement|advertise|"
    r"subscribe|sign up|sign in|log in|terms of|privacy|follow us|more from|related|"
    r"download the|get the|listen to|they just revealed|stock advisor|the motley fool|fool\.com)",
    re.I,
)
# 본문이 끝나는 지점(저작권·광고 안내). 여기서부터는 문단을 모으지 않습니다.
ARTICLE_STOP = re.compile(
    r"^(©|copyright|all rights reserved|disclosure|stocktwits, inc|the motley fool|fool\.com|"
    r"this article was originally|image: |photo: )",
    re.I,
)
# 문단 어디에 있든 빼야 하는 광고/구독 유도 문구
ARTICLE_PROMO = re.compile(r"stock advisor|motley fool|fool\.com|disclosure policy|has a disclosure", re.I)
# 봇 차단(403)으로 본문을 못 받거나, 야후가 재배포한 기사는 원문 주소를 찾아 다시 시도합니다.
CANONICAL_LINK = re.compile(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']', re.I)


def article_key(url):
    """추적용 쿼리(?tsrc=rss 등)를 떼어 캐시 키로 씁니다."""
    return url.split("?")[0].split("#")[0]


def html_paragraphs(markup):
    """마크업에서 읽을 만한 문단만 골라냅니다."""
    paragraphs = []
    seen = set()
    for raw in PARA_TAG.findall(markup):
        text = html.unescape(MARKUP_TAG.sub(" ", raw))
        text = re.sub(r"\s+", " ", text).strip()
        if ARTICLE_STOP.match(text):
            break
        if len(text) < 80 or ARTICLE_JUNK.match(text) or ARTICLE_PROMO.search(text) or text in seen:
            continue
        seen.add(text)
        paragraphs.append(text[:ARTICLE_PARA_CHARS])
    return paragraphs


def article_paragraphs(url):
    """기사 페이지에서 본문 문단을 뽑습니다. 실패하면 빈 목록."""
    try:
        page = http_get(url, tries=2).text
    except Exception as exc:  # noqa: BLE001 - 본문을 못 읽어도 링크는 살립니다.
        log("    본문 조회 실패: %s" % exc)
        return []
    paragraphs = []
    block = ARTICLE_BLOCK.search(page)
    if block:
        paragraphs = html_paragraphs(block.group(1))
    if not paragraphs:
        tag = ARTICLE_TAG.search(page)
        if tag:
            paragraphs = html_paragraphs(tag.group(0))
    if not paragraphs:
        paragraphs = html_paragraphs(page)
    return paragraphs[:ARTICLE_PARA_LIMIT]


def canonical_url(url):
    """야후가 재배포한 기사에서 원문(발행사) 주소를 찾습니다. 없으면 빈 문자열."""
    try:
        page = http_get(url, tries=1).text
    except Exception:  # noqa: BLE001 - 원문 주소를 못 찾아도 괜찮습니다.
        return ""
    match = CANONICAL_LINK.search(page)
    if not match:
        return ""
    target = html.unescape(match.group(1)).strip()
    if not target.startswith("http"):
        return ""
    if urlparse(target).netloc == urlparse(url).netloc:
        return ""
    return target


def article_body(url, title=""):
    """본문 문단을 모읍니다. 본문이 거의 없으면 발행사 원문 주소로 한 번 더 시도합니다."""
    paragraphs = article_paragraphs(url)
    if len(paragraphs) < 2:
        source = canonical_url(url)
        if source:
            log("    원문 주소로 재시도: %s" % urlparse(source).netloc)
            more = article_paragraphs(source)
            if len(more) > len(paragraphs):
                paragraphs = more
    # 본문 첫머리에 제목이 한 번 더 나오는 경우가 있어 걸러냅니다.
    head = clean_text(title)[:40]
    return [para for para in paragraphs if not head or clean_text(para)[:40] != head]


def translate_chunk(paragraphs, cache):
    """문단 여러 개를 한 번에 번역합니다. 문단 수가 안 맞으면 하나씩 다시 합니다."""
    if not paragraphs:
        return []
    if len(paragraphs) == 1:
        return [translate(paragraphs[0], cache)]
    joined = "\n\n".join(paragraphs)
    result = translate(joined, cache)
    parts = [part.strip() for part in result.split("\n") if part.strip()]
    if len(parts) == len(paragraphs) and result != joined:
        return parts
    return [translate(paragraph, cache) for paragraph in paragraphs]


def translate_paragraphs(paragraphs, cache):
    """요청 수를 줄이려고 1000자 안팎으로 묶어 번역합니다."""
    translated = []
    chunk = []
    size = 0
    for paragraph in paragraphs:
        if size and size + len(paragraph) > ARTICLE_CHUNK:
            translated.extend(translate_chunk(chunk, cache))
            chunk = []
            size = 0
        chunk.append(paragraph)
        size += len(paragraph) + 2
    translated.extend(translate_chunk(chunk, cache))
    # 같은 문단이 두 번 나오는 매체(요약 + 본문)가 있어 번역 결과에서 한 번 더 걸러냅니다.
    unique = []
    seen = set()
    for paragraph in translated:
        marker = clean_text(paragraph)
        if marker and marker not in seen:
            seen.add(marker)
            unique.append(paragraph)
    return unique


def load_articles():
    try:
        data = json.loads(ARTICLES_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rows = data.get("articles") if isinstance(data, dict) else None
    if not isinstance(rows, dict):
        return {}
    return {key: value for key, value in rows.items() if isinstance(value, dict)}


def save_articles(articles):
    """바뀐 내용이 있을 때만 파일을 다시 씁니다(불필요한 커밋 방지)."""
    rows = dict(list(articles.items())[-ARTICLE_KEEP:])
    try:
        previous = json.loads(ARTICLES_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    if isinstance(previous, dict) and previous.get("articles") == rows:
        return False
    payload = {
        "updated": NOW.isoformat(timespec="minutes"),
        "updatedLabel": NOW.strftime("%Y-%m-%d %H:%M"),
        "articles": rows,
    }
    ARTICLES_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    return True


def prepare_articles(groups, hot_items, cache, articles):
    """야후파이낸스 카드와 핫이슈 기사 본문을 번역해 모아 둡니다. 이미 있는 기사는 건너뜁니다.

    문단 번역은 제목용 번역 캐시(translation-cache.json)를 부풀리지 않도록
    매번 새 사전을 씁니다. 번역 결과는 news-articles.json 에 기사별로 남습니다.

    본문이 준비된 기사에는 화면이 사이트 안 번역 페이지로 링크할 수 있도록
    표시를 남깁니다(카드: body, 핫이슈: tr).
    """
    queue = []
    for group in groups:
        if group.get("id") != "yahoo":
            continue
        for block in group["blocks"]:
            for item in block["items"]:
                queue.append((item, "url", "title", "original", "body"))
    for row in hot_items or []:
        queue.append((row, "u", "t", "o", "tr"))

    fresh = 0
    for holder, url_field, title_field, original_field, flag in queue:
        url = holder.get(url_field) or ""
        key = article_key(url)
        if not key:
            continue
        title = holder.get(title_field) or ""
        original = holder.get(original_field) or ""
        entry = articles.get(key)
        if entry and entry.get("paras"):
            if flag == "body":
                # 카드(야후파이낸스 뉴스) 제목을 우선하고, 핫이슈는 본문만 붙입니다.
                entry["title"] = title
                entry["original"] = original or entry.get("original") or title
            holder[flag] = True
            continue
        if fresh >= ARTICLE_NEW_LIMIT:
            continue
        fresh += 1
        paragraphs = article_body(url, original or title)
        if not paragraphs:
            log("    본문 없음: %s" % title[:28])
            continue
        translated = translate_paragraphs(paragraphs, {})
        if not translated:
            continue
        articles[key] = {
            "title": title,
            "original": original or title,
            "source": urlparse(url).netloc,
            "fetched": NOW.strftime("%Y-%m-%d %H:%M"),
            "paras": translated,
        }
        holder[flag] = True
        log("    본문 번역: %s (%d문단)" % (title[:28], len(translated)))


# -------------------------------------------------------------------- 실행
SOURCES = [
    ("yahoo", "야후파이낸스", "https://finance.yahoo.com/", fetch_yahoo),
    ("einfomax", "연합인포맥스", "https://news.einfomax.co.kr/news/articleList.html", fetch_einfomax),
    ("blockmedia", "블록미디어", "https://www.blockmedia.co.kr/", fetch_blockmedia),
    ("investing", "인베스팅닷컴", "https://kr.investing.com/news/", fetch_investing),
    ("hankyung", "한국경제", "https://www.hankyung.com/", fetch_hankyung),
    ("naver", "네이버증권", "https://stock.naver.com/news", fetch_naver),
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
    articles = load_articles()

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
    grade_groups(groups)
    hot_items = build_hotissue(cache)
    prepare_articles(groups, hot_items, cache, articles)
    save_hotissue(hot_items, load_hot_previous())
    save_cache(cache)
    if save_articles(articles):
        log("저장 완료: %s" % ARTICLES_JSON.name)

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



