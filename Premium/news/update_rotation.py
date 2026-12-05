# -*- coding: utf-8 -*-
"""'새이슈 · 새기술 상승 후 다음 순환주' 지도를 하루 한 번 갱신합니다.

    python Premium/news/update_rotation.py

무엇을 하나
  index.html 안의 ROT_DATA(chains 목록)를 그대로 읽어, 단계별 종목의 야후파이낸스
  3개월 차트로 '그 단계가 이미 얼마나 올랐는지'를 계산하고, 사슬마다 근거 기사를
  2건씩 모아 rotation-data.json 으로 저장합니다.

  · 지도의 순서·설명·종목은 index.html 에 그대로 두고 숫자(수익률)와 기사만 새로 고칩니다.
    → 단계를 고치거나 종목을 추가하면 이 스크립트가 다음 날 자동으로 따라갑니다.
  · 수익률은 각 단계 종목의 평균입니다. 한국 종목(6자리 코드)은
    Premium/hansjang/stock/index.json 의 실제 심볼(267260.KS · 033100.KQ)로 바꿔 받습니다.
  · 기사는 update_newissue.py 와 같은 방식(야후 RSS + 구글 번역 + 번역 리더가 읽을 수 있는
    매체만)으로 골라 담습니다. 새 기사가 없으면 직전 파일의 기사를 그대로 씁니다.

출력
  Premium/news/rotation-data.json
    {updated, generated, source, chains:{<사슬id>:{news:[{t,k,s,d,u}], steps:[{r1,r3,n}]}}}
    steps 는 index.html 의 steps 와 같은 순서입니다. (r1 = 1개월, r3 = 3개월, n = 표본 수)
"""
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

from update_news import NOW, http_get, log, parse_dt, rss_items
from update_newissue import (
    MAX_AGE_DAYS,
    MIN_TITLE,
    YAHOO_RSS,
    clean_url,
    localize,
    row_of,
    safe_host,
    top_up,
)

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "hansjang" / "index.html"
STOCK_DATA = HERE.parent / "hansjang" / "stock" / "data"
STOCK_INDEX = HERE.parent / "hansjang" / "stock" / "index.json"
OUT_JSON = HERE / "rotation-data.json"

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=1d&range=6mo"
WORKERS = 6           # 야후 차트 요청 동시 수 (너무 높이면 429)
SESSION_1M = 21       # 1개월 ≈ 21거래일
SESSION_3M = 63       # 3개월 ≈ 63거래일
NEWS_LIMIT = 2        # 사슬 하나에 보여 줄 기사 수

# 사슬 id → 근거 기사를 찾을 때 볼 대표 미국 종목 (야후 RSS 는 종목별 헤드라인을 줍니다)
NEWS_SYMBOLS = {
    "power": ["GEV", "ETN", "VRT", "CEG", "FCX"],
    "hbm": ["MU", "NVDA", "AMAT", "KLAC"],
    "security": ["CRWD", "PANW", "FTNT", "ZS"],
    "robot": ["TSLA", "SYM", "ISRG", "TER"],
    "market": ["SPY", "QQQ", "IWM", "TLT"],
}

# 사슬 id → 그 사슬에 어울리는 제목 (정렬에만 씁니다 — 없으면 최신 순)
NEWS_HINTS = {
    "power": r"power|electric|grid|transformer|utility|copper|cable|uranium|nuclear|data.?center|capacity",
    "hbm": r"hbm|memory|dram|nand|chip|semiconductor|equipment|substrate|foundry|micron|hynix|samsung|packag",
    "security": r"cyber|hack|breach|ransom|malware|security|quantum|encrypt|phish|zero.?trust|pqc",
    "robot": r"robot|humanoid|optimus|actuator|autonom|factory|automation|machine vision",
    "market": r"fed|rate cut|inflation|treasury|yield|rotation|rally|selloff|kospi|dollar|earnings|manufactur",
}


# ─────────────────────────────────────────────── index.html 에서 사슬·단계 읽기
def bracket_end(text, open_index):
    """[ 로 시작하는 지점에서 짝이 맞는 ] 위치를 찾습니다 (문자열 안의 괄호는 무시)."""
    depth = 0
    in_str = False
    quote_char = ""
    i = open_index
    while i < len(text):
        ch = text[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == quote_char:
                in_str = False
        elif ch in "\"'":
            in_str = True
            quote_char = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def read_steps(chunk):
    """사슬 하나(chunk) 안의 steps 를 순서대로 읽어 단계별 종목 코드 목록을 돌려줍니다."""
    steps = []
    for match in re.finditer(r"tickers:\s*\[", chunk):
        end = bracket_end(chunk, match.end() - 1)
        if end < 0:
            continue
        inner = chunk[match.end():end]
        codes = [code for code, _name in re.findall(r'\[\s*"([^"]*)"\s*,\s*"([^"]*)"\s*\]', inner)]
        steps.append([code for code in codes if code])
    return steps


def read_chains():
    """index.html 의 ROT_DATA 를 읽어 [{id, steps}] 를 돌려줍니다."""
    try:
        text = PAGE.read_text(encoding="utf-8")
    except OSError as exc:
        raise SystemExit("index.html 을 읽지 못했습니다: %s" % exc)
    start = text.find("var ROT_DATA")
    if start < 0:
        raise SystemExit("index.html 에서 ROT_DATA 를 찾지 못했습니다.")
    stop = text.find("\n};", start)
    block = text[start:stop if stop > 0 else len(text)]
    marks = [(m.start(), m.group(1)) for m in re.finditer(r'\bid:\s*"([a-zA-Z0-9_-]+)"', block)]
    chains = []
    for index, (pos, chain_id) in enumerate(marks):
        end = marks[index + 1][0] if index + 1 < len(marks) else len(block)
        chains.append({"id": chain_id, "steps": read_steps(block[pos:end])})
    if not chains:
        raise SystemExit("ROT_DATA 에서 사슬을 하나도 읽지 못했습니다.")
    return chains


# ─────────────────────────────────────────────────────── 수익률 (야후 차트)
def symbol_map():
    """종목 페이지가 쓰는 index.json 에서 6자리 코드 → 실제 심볼(033100.KQ 등)을 만듭니다."""
    try:
        rows = json.loads(STOCK_INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log("  ! stock/index.json 을 읽지 못했습니다: %s" % exc)
        return {}
    out = {}
    if not isinstance(rows, list):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("t") or "")
        code = symbol.split(".")[0]
        if re.match(r"^\d{5,6}$", code) and code not in out:
            out[code] = symbol
    return out


def yahoo_symbol(code, symbols):
    """6자리 한국 코드면 KOSPI(.KS)·KOSDAQ(.KQ)까지 붙인 실제 심볼로 바꿉니다."""
    code = code.strip()
    if not code:
        return ""
    if not re.match(r"^\d{5,6}$", code):
        return code
    if code in symbols:
        return symbols[code]
    for suffix in (".KS", ".KQ"):
        if (STOCK_DATA / (code + suffix + ".json")).exists():
            return code + suffix
    return code + ".KS"


def returns(code, symbols):
    """종목 하나의 1개월·3개월 수익률. 실패하면 None."""
    symbol = yahoo_symbol(code, symbols)
    if not symbol:
        return None
    try:
        response = http_get(CHART_URL % quote(symbol), timeout=20)
        data = response.json()
    except Exception as exc:  # noqa: BLE001 - 종목 하나가 죽어도 나머지는 살림
        log("  ! %s 차트 실패: %s" % (symbol, exc))
        time.sleep(0.4)
        return None
    try:
        closes = data["chart"]["result"][0]["indicators"]["quote"][0]["close"]
    except (KeyError, IndexError, TypeError):
        return None
    values = [value for value in closes if isinstance(value, (int, float))]
    if len(values) < SESSION_1M + 2:
        return None
    last = values[-1]

    def back(sessions):
        if len(values) <= sessions or not values[-1 - sessions]:
            return None
        return last / values[-1 - sessions] - 1

    return {"r1": back(SESSION_1M), "r3": back(SESSION_3M)}


def average(rows):
    """단계 하나의 평균 수익률."""
    r1 = [row["r1"] for row in rows if isinstance(row.get("r1"), (int, float))]
    r3 = [row["r3"] for row in rows if isinstance(row.get("r3"), (int, float))]
    out = {"n": len(r3)}
    if r1:
        out["r1"] = round(sum(r1) / len(r1), 4)
    if r3:
        out["r3"] = round(sum(r3) / len(r3), 4)
    return out


def step_perf(chains):
    """(사슬, 단계, 종목) 차트를 한꺼번에 받아 단계별 평균으로 묶습니다."""
    symbols = symbol_map()
    jobs = []
    for chain in chains:
        for index, codes in enumerate(chain["steps"]):
            for code in codes:
                jobs.append((chain["id"], index, code))
    log("  차트 요청 %d건 (동시 %d)" % (len(jobs), WORKERS))
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(returns, code, symbols): (chain_id, index)
                   for chain_id, index, code in jobs}
    got = {}
    for future, key in futures.items():
        try:
            row = future.result()
        except Exception:  # noqa: BLE001
            row = None
        if row:
            got.setdefault(key, []).append(row)
    out = {}
    for chain in chains:
        out[chain["id"]] = [average(got.get((chain["id"], index), []))
                            for index in range(len(chain["steps"]))]
    return out


# ─────────────────────────────────────────────────────────────── 근거 기사
def fetch_news(chain_id, used):
    """사슬 대표 종목들의 야후 헤드라인에서 가장 알맞은 기사 NEWS_LIMIT 건을 고릅니다."""
    hint = re.compile(NEWS_HINTS.get(chain_id, r"."), re.I)
    oldest = NOW - timedelta(days=MAX_AGE_DAYS)
    items = []
    for symbol in NEWS_SYMBOLS.get(chain_id, []):
        try:
            rows = rss_items(YAHOO_RSS % quote(symbol))
        except Exception as exc:  # noqa: BLE001 - 종목 하나가 죽어도 나머지는 살림
            log("  ! %s 피드 실패 (%s): %s" % (chain_id, symbol, exc))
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
            items.append({"title": title, "url": url, "_dt": dt,
                          "hint": bool(hint.search(title))})
    items.sort(key=lambda item: (item["hint"], item["_dt"] or oldest), reverse=True)
    picked = []
    for item in items:
        if len(picked) >= NEWS_LIMIT:
            break
        if any(item["url"] == other["url"] for other in picked):
            continue
        picked.append(item)
    return picked


def load_previous():
    """직전 파일 — 새 기사가 없을 때 그대로 이어 쓰려고 읽어 둡니다."""
    try:
        with OUT_JSON.open(encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    chains = data.get("chains") if isinstance(data, dict) else None
    if not isinstance(chains, dict):
        return {}
    out = {}
    for chain_id, row in chains.items():
        if isinstance(row, dict) and isinstance(row.get("news"), list):
            out[chain_id] = row["news"]
    return out


def chain_news(chains, previous):
    """사슬마다 기사 NEWS_LIMIT 건 (새 기사 우선, 모자라면 직전 기사로 채움)."""
    news = {}
    used = set()
    fresh_total = 0
    for chain in chains:
        fresh = fetch_news(chain["id"], used)
        for item in fresh:
            used.add(item["url"])
        rows = top_up([row_of(item) for item in fresh], previous.get(chain["id"]))
        news[chain["id"]] = rows[:NEWS_LIMIT]
        fresh_total += len(fresh)
        log("  %-9s 새 기사 %d건 · 저장 %d건"
            % (chain["id"], len(fresh), len(news[chain["id"]])))
    if fresh_total:
        localize(news, previous)   # 제목 한글화 (실패한 제목은 영문 유지)
    return news


# ─────────────────────────────────────────────────────────────────── 실행
def pick_now(step_rows):
    """단계 평균 3개월 수익률이 가장 높은 단계 — 페이지의 빨강 표시와 같은 규칙."""
    best, best_value = -1, None
    for index, row in enumerate(step_rows):
        value = row.get("r3") if isinstance(row, dict) else None
        if isinstance(value, (int, float)) and (best_value is None or value > best_value):
            best, best_value = index, value
    return best, best_value


def log_picks(chains, perf):
    """페이지가 칠할 빨강('지금 돈이 몰리는 곳')·파랑('다음 순환 후보')을 로그로 남깁니다."""
    for chain in chains:
        rows = perf.get(chain["id"]) or []
        best, value = pick_now(rows)
        if best < 0:
            log("  %-9s 수익률 표본이 없어 자동 표시를 건너뜁니다" % chain["id"])
            continue
        nxt = (best + 1) % len(rows)
        log("  %-9s 지금 %d단계(3개월 %+.1f%%) → 다음 %d단계"
            % (chain["id"], best + 1, value * 100, nxt + 1))


def main():
    chains = read_chains()
    log("사슬 %d개 · 단계 %d개"
        % (len(chains), sum(len(chain["steps"]) for chain in chains)))

    previous = load_previous()
    news = chain_news(chains, previous)
    if not any(news.values()):
        log("새 기사도 이전 기사도 없습니다. 수익률만 갱신합니다.")

    perf = step_perf(chains)
    log_picks(chains, perf)

    payload = {
        "updated": NOW.date().isoformat(),
        "generated": NOW.strftime("%Y-%m-%d %H:%M KST"),
        "source": "Yahoo Finance RSS + 일봉 차트(3개월)",
        "chains": {},
    }
    for chain in chains:
        payload["chains"][chain["id"]] = {
            "news": news.get(chain["id"], []),
            "steps": perf.get(chain["id"], []),
        }

    OUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    log("저장 완료: %s (사슬 %d개 · 기사 %d건)"
        % (OUT_JSON.name, len(payload["chains"]),
           sum(len(row["news"]) for row in payload["chains"].values())))
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    sys.exit(main())
