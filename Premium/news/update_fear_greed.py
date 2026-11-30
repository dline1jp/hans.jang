# -*- coding: utf-8 -*-
"""홈페이지 '공포·탐욕 지수' 카드용 데이터를 매일 갱신합니다.

- CNN 공포·탐욕 지수(https://edition.cnn.com/markets/fear-and-greed)의 데이터 API 를 읽어
  현재 점수·등급과 지난 종가/1주 전/1달 전/1년 전 값을 뽑습니다.
- 크립토 공포·탐욕 지수(https://alternative.me/crypto/fear-and-greed-index/)의 API 를 읽어
  현재·어제·1주 전·1달 전 값을 뽑습니다.
- 결과를 Premium/news/fear-greed.js 의 window.HANS_FEAR_GREED 로 심습니다. (index.html 이 읽습니다)
- GitHub Actions(.github/workflows/update-fear-greed.yml)에서 매시간 실행합니다.
- 한쪽(CNN 또는 크립토)만 받아 오지 못하면 직전 파일의 그 값을 그대로 유지합니다.
  두 값이 모두 지난 실행과 같으면 파일을 다시 쓰지 않습니다.

두 사이트 모두 게이지를 자바스크립트로 그려서 고정 이미지 주소가 없기 때문에,
원본과 같은 모양의 게이지를 index.html 에서 직접 그리도록 수치만 내려 줍니다.
"""
import datetime
import json
import pathlib
import time

import requests

try:  # 파이썬 3.9+ (GitHub Actions 는 3.12)
    from zoneinfo import ZoneInfo
except ImportError:  # 3.8 이하 로컬 환경
    ZoneInfo = None

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "fear-greed.js"

CNN_URL = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata"
CRYPTO_URL = "https://api.alternative.me/fng/"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.cnn.com/",
}

KST = datetime.timezone(datetime.timedelta(hours=9))
CRYPTO_KO = {
    "extreme fear": "극단적 공포",
    "fear": "공포",
    "neutral": "중립",
    "greed": "탐욕",
    "extreme greed": "극단적 탐욕",
}


def log(message):
    print(message, flush=True)


def http_json(url, params=None, tries=5, timeout=30):
    """JSON 을 읽어 옵니다. CNN 은 봇 차단(418·429)이 잦아 몇 번 다시 시도합니다."""
    for attempt in range(tries):
        try:
            response = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
            if response.status_code in (418, 429, 500, 502, 503):
                time.sleep(1.5 * (attempt + 1))
                continue
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError):
            time.sleep(1.0 * (attempt + 1))
    return None


def cnn_grade(value):
    """CNN 구간표: 0~24 극단적 공포 / 25~44 공포 / 45~55 중립 / 56~75 탐욕 / 76~100 극단적 탐욕."""
    if value <= 24:
        return "extreme fear", "극단적 공포"
    if value <= 44:
        return "fear", "공포"
    if value <= 55:
        return "neutral", "중립"
    if value <= 75:
        return "greed", "탐욕"
    return "extreme greed", "극단적 탐욕"


def crypto_grade(label):
    key = str(label or "").strip().lower()
    return key, CRYPTO_KO.get(key, str(label or "").strip())


def cnn_point(value):
    """지수 값 하나를 {value, rating, ratingKo} 로 만듭니다."""
    if not isinstance(value, (int, float)):
        return None
    score = round(float(value), 1)
    rating, rating_ko = cnn_grade(score)
    return {"value": score, "rating": rating, "ratingKo": rating_ko}


def et_label(stamp):
    """CNN 기준시각(UTC)을 미국 동부시간 문자열로 바꿉니다."""
    if not stamp:
        return ""
    try:
        moment = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    try:
        local = moment.astimezone(ZoneInfo("America/New_York")) if ZoneInfo else None
    except Exception:  # tzdata 가 없는 환경
        local = None
    if local is None:  # 윈도 등 tzdata 가 없으면 고정 -5시간으로 계산합니다.
        local = moment.astimezone(datetime.timezone(datetime.timedelta(hours=-5)))
    return local.strftime("%Y-%m-%d %H:%M ET")


def build_cnn():
    payload = http_json(CNN_URL)
    if not isinstance(payload, dict):
        return None
    current = payload.get("fear_and_greed") or {}
    score = current.get("score")
    if not isinstance(score, (int, float)):
        return None
    score = round(float(score), 1)
    rating, rating_ko = cnn_grade(score)
    api_rating = str(current.get("rating") or "").strip().lower()
    return {
        "score": score,
        "rating": api_rating or rating,
        "ratingKo": CRYPTO_KO.get(api_rating, rating_ko),
        "asof": et_label(current.get("timestamp")),
        "previousClose": cnn_point(current.get("previous_close")),
        "previous1Week": cnn_point(current.get("previous_1_week")),
        "previous1Month": cnn_point(current.get("previous_1_month")),
        "previous1Year": cnn_point(current.get("previous_1_year")),
    }


def build_crypto():
    payload = http_json(CRYPTO_URL, params={"limit": "32"})
    rows = (payload or {}).get("data") or []
    if not rows:
        return None

    def point(index):
        if index >= len(rows):
            return None
        row = rows[index]
        try:
            value = int(row.get("value"))
        except (TypeError, ValueError):
            return None
        rating, rating_ko = crypto_grade(row.get("value_classification"))
        return {"value": value, "rating": rating, "ratingKo": rating_ko}

    now = point(0)
    if not now:
        return None
    try:
        asof = datetime.datetime.fromtimestamp(
            int(rows[0].get("timestamp")), datetime.timezone.utc
        ).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        asof = datetime.datetime.now(KST).strftime("%Y-%m-%d")
    return {
        "value": now["value"],
        "rating": now["rating"],
        "ratingKo": now["ratingKo"],
        "asof": asof,
        "now": now,
        "yesterday": point(1),
        "lastWeek": point(7),
        "lastMonth": point(30),
    }


def load_previous():
    """직전에 저장한 fear-greed.js 를 읽습니다. 한쪽 수집이 실패해도 그 값을 유지하려는 용도입니다."""
    try:
        text = OUT.read_text(encoding="utf-8")
    except OSError:
        return {}
    marker = text.find("window.HANS_FEAR_GREED")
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
    previous = load_previous()
    cnn = build_cnn()
    crypto = build_crypto()
    if not cnn and isinstance(previous.get("cnn"), dict):
        cnn = previous["cnn"]
        log("CNN 지수를 받지 못해 직전 값을 유지합니다.")
    if not crypto and isinstance(previous.get("crypto"), dict):
        crypto = previous["crypto"]
        log("크립토 지수를 받지 못해 직전 값을 유지합니다.")
    if not cnn and not crypto:
        raise SystemExit("공포·탐욕 지수를 하나도 받지 못했습니다.")
    if previous.get("cnn") == cnn and previous.get("crypto") == crypto:
        log("변경 없음 - 파일을 그대로 둡니다.")
        return

    payload = {
        "updated": datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "cnn": cnn,
        "crypto": crypto,
    }
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    OUT.write_text("window.HANS_FEAR_GREED = %s;\n" % body, encoding="utf-8")

    log("저장 완료: %s" % OUT)
    if cnn:
        log("CNN  %s (%s) · 기준 %s" % (cnn["score"], cnn["ratingKo"], cnn["asof"]))
    if crypto:
        log("크립토 %s (%s) · 기준 %s" % (crypto["value"], crypto["ratingKo"], crypto["asof"]))


if __name__ == "__main__":
    main()
