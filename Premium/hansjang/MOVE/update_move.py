# -*- coding: utf-8 -*-
"""무브 채권 공포지수(ICE BofA MOVE Index, ^MOVE) 차트·일별 등락 데이터를 갱신합니다.

- 야후 파이낸스에서 주봉 10년(차트용)과 일봉 2년(등락 계산용) 종가를 읽어
  Premium/hansjang/MOVE/move-data.js (window.HANS_MOVE) 를 새로 심습니다.
- Premium/hansjang/index.html 의 기준일 안내문(<!-- MOVE_NOTE_START -->)도 함께 갱신합니다.
- GitHub Actions(.github/workflows/update-move.yml)에서 매시간 실행합니다.
  (주봉·일봉 종가가 지난 실행과 같으면 move-data.js 는 다시 쓰지 않습니다)
"""
import datetime
import json
import pathlib
import re
import time
import urllib.parse

import requests

HERE = pathlib.Path(__file__).resolve().parent
PAGE = HERE.parent / "index.html"
DATA_JS = HERE / "move-data.js"

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
HEADERS = {"User-Agent": "Mozilla/5.0"}
TICKER = "^MOVE"
WEEKLY_RANGE = "10y"   # 차트에 쓰는 주봉 (5년 구간 표시, 200주선 계산에 충분)
DAILY_RANGE = "2y"     # 일별 등락·52주 최고/최저 계산용
DAILY_ROWS = 10        # 표에 보여 줄 최근 거래일 수


def bars(ticker, interval, span):
    """야후 종가를 [(date, close), ...] 로 돌려줍니다."""
    for attempt in range(4):
        try:
            response = requests.get(
                CHART_URL.format(ticker=urllib.parse.quote(ticker, safe="")),
                params={
                    "interval": interval,
                    "range": span,
                    "events": "div,splits",
                    "includeAdjustedClose": "true",
                },
                headers=HEADERS,
                timeout=30,
            )
            if response.status_code in (429, 500, 502, 503):
                time.sleep(1.4 * (attempt + 1))
                continue
            response.raise_for_status()
            payload = response.json()
            result = (payload.get("chart") or {}).get("result") or []
            if not result:
                time.sleep(0.8 * (attempt + 1))
                continue
            stamps = result[0].get("timestamp") or []
            indicators = result[0].get("indicators") or {}
            adj = (indicators.get("adjclose") or [{}])[0].get("adjclose") or []
            raw = (indicators.get("quote") or [{}])[0].get("close") or []
            rows = []
            for index, stamp in enumerate(stamps):
                value = raw[index] if index < len(raw) else None
                if not isinstance(value, (int, float)):
                    value = adj[index] if index < len(adj) else None
                if not isinstance(value, (int, float)):
                    continue
                stamp_date = datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc).date()
                rows.append((stamp_date, round(float(value), 2)))
            if rows:
                return rows
        except (requests.RequestException, ValueError, KeyError):
            time.sleep(0.8 * (attempt + 1))
    return None


def pct(new, old):
    if not isinstance(new, (int, float)) or not isinstance(old, (int, float)) or not old:
        return None
    return round((new - old) / old * 100.0, 2)


def load_previous():
    """직전 move-data.js 를 읽습니다. 값이 그대로면 파일을 다시 쓰지 않으려는 용도입니다."""
    try:
        text = DATA_JS.read_text(encoding="utf-8")
    except OSError:
        return {}
    marker = text.find("window.HANS_MOVE")
    if marker < 0:
        return {}
    start = text.find("{", marker)
    end = text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def main():
    weekly = bars(TICKER, "1wk", WEEKLY_RANGE)
    daily = bars(TICKER, "1d", DAILY_RANGE)
    if not weekly or len(weekly) < 210:
        raise SystemExit("%s 주봉 데이터를 받지 못했습니다." % TICKER)
    if not daily or len(daily) < 30:
        raise SystemExit("%s 일봉 데이터를 받지 못했습니다." % TICKER)

    daily_closes = [close for _day, close in daily]
    weekly_closes = [close for _day, close in weekly]
    last_day, last = daily[-1]
    prev = daily_closes[-2]

    def back(offset):
        index = len(daily_closes) - 1 - offset
        return daily_closes[index] if index >= 0 else None

    window = daily_closes[-252:]
    hi52 = max(window)
    lo52 = min(window)
    hi52_day = next(day for day, close in reversed(daily[-252:]) if close == hi52)
    lo52_day = next(day for day, close in reversed(daily[-252:]) if close == lo52)

    ma50 = round(sum(weekly_closes[-50:]) / 50.0, 2)
    ma200 = round(sum(weekly_closes[-200:]) / 200.0, 2)
    percentile = round(100.0 * sum(1 for value in weekly_closes if value <= last) / len(weekly_closes), 1)

    stats = {
        "last": last,
        "prev": prev,
        "chg": round(last - prev, 2),
        "pct": pct(last, prev),
        "w1": back(5),
        "w1pct": pct(last, back(5)),
        "m1": back(21),
        "m1pct": pct(last, back(21)),
        "m3": back(63),
        "m3pct": pct(last, back(63)),
        "y1": back(252),
        "y1pct": pct(last, back(252)),
        "hi52": hi52,
        "hi52day": hi52_day.isoformat(),
        "lo52": lo52,
        "lo52day": lo52_day.isoformat(),
        "ma50": ma50,
        "ma200": ma200,
        "ma200pct": pct(last, ma200),
        "percentile10y": percentile,
        "min10y": min(weekly_closes),
        "max10y": max(weekly_closes),
    }

    rows = []
    for index in range(max(1, len(daily) - DAILY_ROWS), len(daily)):
        day, close = daily[index]
        before = daily_closes[index - 1]
        rows.append({
            "d": day.isoformat(),
            "c": close,
            "chg": round(close - before, 2),
            "pct": pct(close, before),
        })

    updated = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M")
    payload = {
        "asof": last_day.isoformat(),
        "updated": updated,
        "source": "Yahoo Finance ^MOVE",
        "weekly": {
            "dates": [day.isoformat() for day, _close in weekly],
            "closes": weekly_closes,
        },
        "daily": rows,
        "stats": stats,
    }
    body = "window.HANS_MOVE = %s;\n" % json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    previous = load_previous()
    changed = True
    if previous:
        old = dict(previous)
        current = dict(payload)
        old.pop("updated", None)
        current.pop("updated", None)
        changed = old != current
    if changed:
        with open(str(DATA_JS), "w", encoding="utf-8", newline="") as handle:
            handle.write(body.replace("<", "\\u003c"))
    else:
        print("MOVE 데이터가 지난 실행과 같아 %s 는 그대로 둡니다." % DATA_JS.name)

    note = (
        '<p class="move-sub" id="move-note">기준일 %s. ICE BofA 미국 국채 옵션 변동성 지수(MOVE)입니다. '
        "값이 높을수록 채권시장의 공포가 큽니다. 차트는 주봉 5년이며, 데이터는 매시간 자동으로 확인합니다.</p>"
        % last_day.isoformat()
    )
    text = PAGE.read_text(encoding="utf-8")
    pattern = re.compile(r"<!-- MOVE_NOTE_START -->.*?<!-- MOVE_NOTE_END -->", re.S)
    if not pattern.search(text):
        raise SystemExit("MOVE_NOTE_START / MOVE_NOTE_END 표시가 없습니다.")
    text = pattern.sub(lambda _match: "<!-- MOVE_NOTE_START -->\n" + note + "\n<!-- MOVE_NOTE_END -->", text, count=1)
    with open(str(PAGE), "w", encoding="utf-8", newline="") as handle:
        handle.write(text)

    print("%s bars weekly=%d daily=%d %s ~ %s" % (TICKER, len(weekly), len(daily), daily[0][0], last_day))
    print("현재 %.2f · 전일 %+.2f (%+.2f%%) · 52주 %.2f~%.2f · 200주선 %.2f · 10년 백분위 %.1f%%"
          % (last, stats["chg"], stats["pct"] or 0, lo52, hi52, ma200, percentile))
    print("갱신 완료: %s" % DATA_JS)
    print("갱신 완료: %s" % PAGE)


if __name__ == "__main__":
    main()
