# -*- coding: utf-8 -*-
"""'돈 될 수 있는 새이슈 · 새기술'(한스장 프리미엄) 근거 기사를 하루 한 번 갱신합니다.

    python Premium/news/update_newissue.py

무엇을 하나
  테마(예: ai-hack, quantum, nuclear)마다 대표 미국 종목을 정해 두고,
  그 종목의 야후파이낸스 헤드라인 RSS(feeds.finance.yahoo.com)를 모아
  테마별 최신 기사 3건을 골라 newissue-data.json 으로 저장합니다.

왜 야후 RSS 인가
  기사 링크를 누르면 Premium/news/article.html 이 /api/article 로 본문을 한글로
  번역해 보여 줍니다. 그 API 는 '이미 모아 오는 매체'만 허용합니다(api/article.js
  의 ALLOWED_HOSTS). 그래서 목록에 없는 매체(MSN·CFO·코리아헤럴드 등)를 링크하면
  "본문 번역을 불러오지 못했습니다"만 나옵니다. 아래 SAFE_HOSTS 는 그 허용 목록과
  같은 매체만 남기므로, 이 파일이 만든 링크는 전부 번역이 됩니다.

출력
  - newissue-data.json : {updated, generated, source, themes:{<테마id>:[{t,s,d,u,k}]}}
    t = 영문 원제목, k = 한국어 제목, s = 매체, d = 날짜, u = 원문 주소
    (index.html 의 섹션 스크립트가 이 파일을 읽어 기사 목록만 바꿔 끼웁니다.
     테마 설명·종목·주의 문구는 index.html 에 그대로 둡니다.)

제목 번역
  영문 제목은 본문 번역과 같은 구글 무료 번역 주소(clients5 / translate.googleapis)로
  한글로 바꿔 k 에 넣습니다. 직전 파일에 같은 주소의 번역이 있으면 그대로 재사용하고,
  번역이 실패한 제목만 영문(t)으로 남겨 화면에서 영문 제목이 보이게 합니다.

한 테마에서 새 기사를 못 찾으면 직전 파일의 기사를 그대로 유지합니다.
"""
import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

from update_news import KST, NOW, log, parse_dt, rss_items

HERE = Path(__file__).resolve().parent
OUT_JSON = HERE / "newissue-data.json"

YAHOO_RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%s&region=US&lang=en-US"

# api/article.js 의 본문 번역과 같은 주소·같은 방식(GET + q 여러 개)을 씁니다.
TRANSLATE_HOSTS = [
    "https://clients5.google.com/translate_a/t",
    "https://translate.googleapis.com/translate_a/t",
]

TRANSLATE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
}

HANGUL = re.compile(r"[\uAC00-\uD7A3]")

# api/article.js 의 ALLOWED_HOSTS 와 같은 매체만 남깁니다. (여기 없는 매체는 번역 불가)
SAFE_HOSTS = [
    "yahoo.com",
    "fool.com",
    "trefis.com",
    "stocktwits.com",
    "investorshub.advfn.com",
    "intellinews.com",
    "coingape.com",
    "unchainedcrypto.com",
    "ccn.com",
    "tikr.com",
    "247wallst.com",
    "decrypt.co",
    "moneylion.com",
    "coinspeaker.com",
    "nypost.com",
]

# 화면에 보여 줄 매체 이름
SOURCE_NAMES = {
    "yahoo.com": "Yahoo Finance",
    "fool.com": "Motley Fool",
    "trefis.com": "Trefis",
    "stocktwits.com": "Stocktwits",
    "247wallst.com": "24/7 Wall St.",
    "decrypt.co": "Decrypt",
    "coingape.com": "CoinGape",
    "ccn.com": "CCN",
    "coinspeaker.com": "CoinSpeaker",
    "nypost.com": "New York Post",
    "tikr.com": "TIKR",
    "moneylion.com": "MoneyLion",
    "investorshub.advfn.com": "InvestorsHub",
    "intellinews.com": "bne IntelliNews",
    "unchainedcrypto.com": "Unchained",
}

LIMIT = 3          # 테마별로 보여 줄 기사 수
MAX_AGE_DAYS = 7   # 이보다 오래된 기사는 새 기사로 치지 않습니다.
MIN_TITLE = 25     # 너무 짧은 제목(속보 조각)은 건너뜁니다.
TITLE_BATCH = 8    # 한 번에 번역할 제목 수 (구글 번역 주소 길이를 넘지 않게)


# 테마 id → 대표 미국 종목 (야후 RSS 는 종목별로 헤드라인을 줍니다)
THEME_SYMBOLS = {
    "ai-hack": ["CRWD", "PANW", "ZS", "FTNT", "PLTR"],
    "quantum": ["IONQ", "RGTI", "QBTS", "IBM"],
    "power": ["GEV", "ETN", "VRT", "CEG", "PWR"],
    "memory": ["MU", "WDC", "STX", "SNDK"],
    "cooling": ["VRT", "MOD", "NVT", "JCI"],
    "humanoid": ["TSLA", "SYM", "NVDA", "OUST"],
    "robotaxi": ["TSLA", "GOOGL", "UBER", "PONY"],
    "agents": ["CRM", "NOW", "MSFT", "ORCL"],
    "glp1": ["LLY", "NVO", "VKTX", "PFE"],
    "stablecoin": ["COIN", "CRCL", "HOOD", "MSTR"],
    "nuclear": ["OKLO", "SMR", "CCJ", "LEU", "NNE"],
    "space": ["RKLB", "ASTS", "LUNR", "RDW"],
    "chips": ["NVDA", "AMD", "AVGO", "TSM", "INTC"],
}

# 그 테마에 어울리는 제목 (정렬에만 씁니다 — 없으면 최신 순)
THEME_HINTS = {
    "ai-hack": r"cyber|hack|breach|ransom|malware|security|encrypt|phish|zero.?trust",
    "quantum": r"quantum|qubit|pqc|post-quantum",
    "power": r"power|electric|grid|utility|energy demand|electricity",
    "memory": r"memory|dram|nand|hbm|hynix|micron|samsung",
    "cooling": r"cooling|liquid cool|thermal|immersion",
    "humanoid": r"humanoid|robot|optimus|figure|bipedal",
    "robotaxi": r"robotaxi|autonomous|self-driving|waymo|cybercab|\bfsd\b",
    "agents": r"agent|agentic|ai software|copilot|salesforce",
    "glp1": r"glp-?1|obesity|weight|wegovy|ozempic|zepbound|semaglutide|tirzepatide",
    "stablecoin": r"stablecoin|usdc|usdt|circle|crypto|bitcoin|token",
    "nuclear": r"nuclear|smr|reactor|uranium|fusion",
    "space": r"space|rocket|satellite|launch|starship|spacex|orbit",
    "chips": r"chip|semiconductor|nvidia|export|gpu|foundry|tsmc|micron",
}


def safe_host(url):
    """번역 리더가 읽을 수 있는 매체면 그 매체 키를, 아니면 빈 값을 돌려줍니다."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""
    for allowed in SAFE_HOSTS:
        if host == allowed or host.endswith("." + allowed):
            return allowed
    return ""


def source_name(url):
    return SOURCE_NAMES.get(safe_host(url), "")


def clean_url(url):
    """야후 RSS 가 붙이는 추적용 꼬리(?.tsrc=rss)를 뗍니다."""
    for tail in ("?.tsrc=rss", "&.tsrc=rss"):
        if url.endswith(tail):
            url = url[: -len(tail)]
    return url.strip()


def row_of(item):
    dt = item.get("_dt")
    return {
        "t": item["title"],
        "u": item["url"],
        "s": source_name(item["url"]) or "원문",
        "d": dt.astimezone(KST).strftime("%Y-%m-%d") if dt else "",
        "k": "",  # 한국어 제목 (localize 에서 채웁니다)
    }


def fetch_theme(theme_id, used):
    """테마 대표 종목들의 야후 헤드라인에서 가장 알맞은 기사 LIMIT 건을 고릅니다."""
    hint = re.compile(THEME_HINTS.get(theme_id, r"."), re.I)
    oldest = NOW - timedelta(days=MAX_AGE_DAYS)
    items = []
    for symbol in THEME_SYMBOLS.get(theme_id, []):
        try:
            rows = rss_items(YAHOO_RSS % quote(symbol))
        except Exception as exc:  # noqa: BLE001 - 종목 하나가 죽어도 나머지는 살림
            log("  ! %s 피드 실패 (%s): %s" % (theme_id, symbol, exc))
            continue
        for row in rows:
            url = clean_url(row.get("link") or "")
            title = (row.get("title") or "").strip()
            if not url or len(title) < MIN_TITLE:
                continue
            if not safe_host(url) or url in used:
                continue
            dt = parse_dt(row.get("date"))
            if dt and dt < oldest:
                continue
            items.append(
                {
                    "title": title,
                    "url": url,
                    "_dt": dt,
                    "hint": bool(hint.search(title)),
                }
            )
    # 테마에 맞는 제목 → 최신 순
    items.sort(key=lambda item: (item["hint"], item["_dt"] or oldest), reverse=True)
    picked = []
    for item in items:
        if len(picked) >= LIMIT:
            break
        if any(item["url"] == other["url"] for other in picked):
            continue
        picked.append(item)
    return picked


def load_previous():
    """직전에 저장한 테마별 기사(새 기사가 없을 때 그대로 이어 쓰려고)."""
    try:
        with OUT_JSON.open(encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    themes = data.get("themes") if isinstance(data, dict) else None
    return themes if isinstance(themes, dict) else {}


def top_up(rows, old_rows):
    """새 기사가 모자라면 직전 파일의 기사로 채웁니다."""
    for old in old_rows or []:
        if len(rows) >= LIMIT:
            break
        if not isinstance(old, dict):
            continue
        url = clean_url(str(old.get("u") or ""))
        if not url or not safe_host(url):
            continue
        if any(row["u"] == url for row in rows):
            continue
        rows.append(
            {
                "t": str(old.get("t") or ""),
                "u": url,
                "s": str(old.get("s") or source_name(url) or "원문"),
                "d": str(old.get("d") or ""),
                "k": str(old.get("k") or ""),  # 이미 번역해 둔 제목은 그대로
            }
        )
    return rows


def translate_group(texts):
    """영문 제목 묶음을 한글로 번역합니다. 한 곳이 막히면 다른 주소로 다시 시도합니다."""
    params = [("client", "dict-chrome-ex"), ("sl", "en"), ("tl", "ko")]
    params += [("q", text) for text in texts]
    query = urlencode(params)
    for base in TRANSLATE_HOSTS:
        try:
            request = Request(base + "?" + query, headers=TRANSLATE_HEADERS)
            with urlopen(request, timeout=25) as response:
                data = json.loads(response.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 - 번역 실패는 영문 유지로 처리
            log("  ! 제목 번역 실패 (%s): %s" % (urlparse(base).hostname, exc))
            time.sleep(0.8)
            continue
        if not isinstance(data, list) or len(data) != len(texts):
            continue
        out = []
        for row in data:
            if isinstance(row, str):
                out.append(row.strip())
            elif isinstance(row, list) and row and isinstance(row[0], str):
                out.append(row[0].strip())
            else:
                out.append("")
        return out
    return None


def localize(themes, previous):
    """제목을 한국어(k)로 채웁니다. 번역이 안 되는 제목은 비워 두어 영문이 그대로 보이게 합니다."""
    cached = {}
    for old_rows in previous.values():
        for old in old_rows or []:
            if not isinstance(old, dict):
                continue
            url = clean_url(str(old.get("u") or ""))
            if url and old.get("k"):
                cached[url] = str(old["k"])

    already = reused = 0
    todo = []
    for rows in themes.values():
        for row in rows:
            if HANGUL.search(row["t"]):
                row["k"] = row["t"]          # 원래 한글 제목
                already += 1
            elif cached.get(row["u"]):
                row["k"] = cached[row["u"]]  # 어제 번역해 둔 같은 기사
                reused += 1
            else:
                todo.append(row)

    done = 0
    for start in range(0, len(todo), TITLE_BATCH):
        group = todo[start:start + TITLE_BATCH]
        texts = translate_group([row["t"] for row in group])
        if texts:
            for row, text in zip(group, texts):
                if text and HANGUL.search(text):
                    row["k"] = text
                    done += 1
        time.sleep(0.3)  # 연달아 부르면 막히므로 조금씩 쉬어 갑니다
    log(
        "  제목 한글화: 새로 번역 %d건 · 이전 번역 재사용 %d건 · 한글 제목 %d건 · 영문 유지 %d건"
        % (done, reused, already, len(todo) - done)
    )
    return done + reused + already


def main():
    previous = load_previous()
    themes = {}
    used = set()
    fresh_total = 0
    for theme_id in THEME_SYMBOLS:
        fresh = fetch_theme(theme_id, used)
        for item in fresh:
            used.add(item["url"])
        rows = top_up([row_of(item) for item in fresh], previous.get(theme_id))
        themes[theme_id] = rows[:LIMIT]
        fresh_total += len(fresh)
        log("  %-11s 새 기사 %d건 · 저장 %d건" % (theme_id, len(fresh), len(themes[theme_id])))

    if not fresh_total and not any(themes.values()):
        log("새 기사도 이전 기사도 없습니다. 파일을 그대로 둡니다.")
        return 1

    localize(themes, previous)

    payload = {
        "updated": NOW.date().isoformat(),
        "generated": NOW.strftime("%Y-%m-%d %H:%M KST"),
        "source": "Yahoo Finance RSS",
        "themes": themes,
    }
    OUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    log(
        "저장 완료: %s (테마 %d개 · 기사 %d건)"
        % (OUT_JSON.name, len(themes), sum(len(rows) for rows in themes.values()))
    )
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    sys.exit(main())
