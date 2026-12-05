/*
 * '미국 주요 경제일정' 실시간 API (Vercel 서버리스 함수)
 *
 * 왜 필요한가:
 *   이 일정표는 GitHub Actions(.github/workflows/update-econ-calendar.yml)가
 *   Premium/calendar/econ-calendar.json 을 하루 한 번만 다시 써 주는 방식이었습니다.
 *   그래서 한국시간 밤 10시 30분에 발표된 비농업 고용지수의 '결과'가
 *   다음 날 아침까지 빈칸으로 남았습니다(예약 실행이 밀리면 이틀도 밀림).
 *   이 함수는 페이지를 열 때 브라우저가 /api/econ 을 부르면 서버에서 곧바로
 *   TradingView 경제 캘린더를 읽어 발표 결과(actual)까지 채워 돌려줍니다.
 *
 * - 응답 형식은 Premium/calendar/econ-calendar.json 과 같습니다.
 *   { updated, source, weeks:[{id,title,range,events:[...]}] }
 *   그래서 페이지는 스냅샷과 실시간 값을 같은 그리기 코드로 그립니다.
 * - 이번 주(월~일)·다음 주의 미국(US) ★★★(minImportance=1) 지표만 담고,
 *   시각은 한국시간(KST)으로 바꿉니다.
 * - 30초 동안은 CDN 캐시를 쓰고(s-maxage), 그 뒤에는 다시 받아 옵니다.
 *   페이지는 1분마다 이 주소를 다시 부르므로 발표 결과가 1분 안에 들어옵니다.
 * - TradingView 가 잠시 막히면(429 등) 마지막 성공 값 → 배포된 스냅샷
 *   (/Premium/calendar/econ-calendar.json) 순서로 넘어갑니다.
 */

const EVENTS_URL = "https://economic-calendar.tradingview.com/events";
const CALENDAR_URL = "https://www.tradingview.com/economic-calendar/";
const SYMBOL_URL = "https://www.tradingview.com/symbols/";
const SNAPSHOT_PATH = "/Premium/calendar/econ-calendar.json";

const HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " +
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
  Accept: "application/json,text/plain,*/*",
  "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
  Origin: "https://www.tradingview.com",
  Referer: "https://www.tradingview.com/",
};

const DAY_MS = 24 * 3600 * 1000;
// 한국은 서머타임이 없어 항상 UTC+9 입니다.
const KST_MS = 9 * 3600 * 1000;
const DAYS = ["일", "월", "화", "수", "목", "금", "토"];
const MONTHS = {
  jan: "01", feb: "02", mar: "03", apr: "04", may: "05", jun: "06",
  jul: "07", aug: "08", sep: "09", oct: "10", nov: "11", dec: "12",
};

// 지표 이름을 한국어로 옮깁니다. 앞쪽(구체적인) 항목이 먼저 맞습니다.
// (update_econ_calendar.py 의 KO_NAMES 와 같게 유지합니다)
const KO_NAMES = [
  ["core pce price index", "근원 PCE 물가지수"],
  ["pce price index", "PCE 물가지수"],
  ["core cpi", "근원 소비자물가지수"],
  ["core consumer price", "근원 소비자물가지수"],
  ["cpi", "소비자물가지수"],
  ["core ppi", "근원 생산자물가지수"],
  ["ppi", "생산자물가지수"],
  ["non farm payrolls", "비농업 고용자수"],
  ["nonfarm payrolls", "비농업 고용자수"],
  ["adp employment change", "ADP 민간고용"],
  ["average hourly earnings", "시간당 평균임금"],
  ["unemployment rate", "실업률"],
  ["initial jobless claims", "신규 실업수당 청구건수"],
  ["continuing jobless claims", "계속 실업수당 청구건수"],
  ["jolts job openings", "JOLTs 구인건수"],
  ["fed interest rate decision", "연준 기준금리 결정"],
  ["interest rate decision", "연준 기준금리 결정"],
  ["interest rate", "연준 기준금리"],
  ["core inflation rate", "근원 소비자물가지수"],
  ["inflation rate", "소비자물가지수"],
  ["fomc economic projections", "FOMC 경제전망"],
  ["fomc minutes", "FOMC 의사록"],
  ["fomc", "FOMC"],
  ["fed chair", "연준 의장 발언"],
  ["ism manufacturing pmi", "ISM 제조업 PMI"],
  ["ism services pmi", "ISM 서비스업 PMI"],
  ["ism manufacturing", "ISM 제조업지수"],
  ["ism services", "ISM 서비스업지수"],
  ["s&p global manufacturing pmi", "S&P 글로벌 제조업 PMI"],
  ["s&p global services pmi", "S&P 글로벌 서비스업 PMI"],
  ["gdp growth rate", "GDP 성장률"],
  ["gdp price index", "GDP 물가지수"],
  ["retail sales", "소매판매"],
  ["durable goods orders", "내구재 주문"],
  ["personal spending", "개인소비지출"],
  ["personal income", "개인소득"],
  ["michigan consumer sentiment", "미시건 소비자심리지수"],
  ["cb consumer confidence", "CB 소비자신뢰지수"],
  ["consumer confidence", "소비자신뢰지수"],
  ["existing home sales", "기존주택판매"],
  ["new home sales", "신규주택판매"],
  ["pending home sales", "잠정 주택판매"],
  ["building permits", "건축허가"],
  ["housing starts", "주택착공"],
  ["trade balance", "무역수지"],
  ["industrial production", "산업생산"],
  ["capacity utilization", "설비가동률"],
  ["empire state", "엠파이어스테이트 제조업지수"],
  ["philadelphia fed", "필라델피아 연준 제조업지수"],
  ["chicago pmi", "시카고 PMI"],
  ["eia crude oil inventories", "EIA 원유재고"],
  ["wholesale inventories", "도매재고"],
  ["business inventories", "기업재고"],
  ["factory orders", "공장주문"],
  ["import price", "수입물가지수"],
  ["export price", "수출물가지수"],
];

const SUFFIXES = [
  [String.raw`\bMoM\b`, "전월비"],
  [String.raw`\bQoQ\b`, "전분기비"],
  [String.raw`\bYoY\b`, "전년비"],
  [String.raw`\bPrel\b`, "예비치"],
  [String.raw`\bFinal\b`, "확정치"],
  [String.raw`\bAdv\b`, "속보치"],
  [String.raw`\b2nd Est\b`, "2차 추정"],
  [String.raw`\b3rd Est\b`, "3차 추정"],
  [String.raw`\b1st Est\b`, "1차 추정"],
];

// TradingView 가 잠시 막아도 페이지가 비지 않도록, 마지막 성공 값을 함수 메모리에 둡니다.
let lastGood = null;

function pad(n) {
  return String(n).padStart(2, "0");
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isNumber(value) {
  return typeof value === "number" && isFinite(value);
}


// 'Core CPI MoM' 처럼 영어로 된 지표명을 '근원 소비자물가지수 (전월비)' 로 옮깁니다.
function koreanName(title) {
  let text = String(title || "");
  const tags = [];
  for (const [pattern, word] of SUFFIXES) {
    if (new RegExp(pattern, "i").test(text)) {
      tags.push(word);
      text = text.replace(new RegExp(pattern, "gi"), " ");
    }
  }
  text = text.replace(/\s+/g, " ").trim();
  const lowered = text.toLowerCase();
  let name = text;
  for (const [key, value] of KO_NAMES) {
    if (lowered.indexOf(key) !== -1) {
      name = value;
      break;
    }
  }
  if (tags.length) {
    name = name + " (" + tags.join("·") + ")";
  }
  return name;
}

// 'Oct. 2026' -> '2026.10', 'Dec. 9, 2026' -> '2026.12.9', 'Q3 2026' -> '2026 Q3'
function koreanPeriod(period) {
  const text = String(period || "").trim();
  let match = /^([A-Za-z]{3})\.?\s*(\d{4})$/.exec(text);
  if (match && MONTHS[match[1].toLowerCase()]) {
    return match[2] + "." + MONTHS[match[1].toLowerCase()];
  }
  match = /^([A-Za-z]{3})\.?\s*(\d{1,2}),\s*(\d{4})$/.exec(text);
  if (match && MONTHS[match[1].toLowerCase()]) {
    return match[3] + "." + MONTHS[match[1].toLowerCase()] + "." + Number(match[2]);
  }
  match = /^(Q[1-4])\s*(\d{4})$/i.exec(text);
  if (match) {
    return match[2] + " " + match[1].toUpperCase();
  }
  return text;
}

// 숫자 + 단위(K, %, 없음)를 화면에 보이기 좋게 만듭니다. (예: -6 + K -> '-6K')
function fmtValue(value, unit, scale) {
  if (value === null || value === undefined || value === "") {
    return "";
  }
  let text;
  if (isNumber(value)) {
    text = Number.isInteger(value) ? String(value) : String(Number(value.toFixed(4)));
  } else {
    text = String(value);
  }
  return text + (scale || "") + (unit || "");
}

// '2026-12-04T13:30:00.000Z' -> 한국시간 기준 날짜·시각 조각
function kstOf(stamp) {
  const ms = Date.parse(String(stamp || ""));
  if (!isFinite(ms)) {
    return null;
  }
  const date = new Date(ms + KST_MS);
  const ymd = date.getUTCFullYear() + "-" + pad(date.getUTCMonth() + 1) + "-" + pad(date.getUTCDate());
  return {
    ymd: ymd,
    date: date.getUTCMonth() + 1 + "/" + date.getUTCDate(),
    day: DAYS[date.getUTCDay()],
    time: pad(date.getUTCHours()) + ":" + pad(date.getUTCMinutes()),
  };
}

// 'ECONOMICS:USBCOI' -> 지표 상세 페이지 주소. 지표 정보가 없으면 캘린더 주소.
function detailLink(ticker) {
  const symbol = String(ticker || "").trim().toUpperCase();
  if (!/^[A-Z0-9:_-]+$/.test(symbol)) {
    return CALENDAR_URL;
  }
  return SYMBOL_URL + symbol.split(":").join("-") + "/";
}

function buildEvent(item) {
  const when = kstOf(item.date);
  if (!when) {
    return null;
  }
  const unit = item.unit || "";
  const scale = item.scale || "";
  return {
    id: String(item.id === null || item.id === undefined ? "" : item.id),
    dt: when.ymd + " " + when.time,
    date: when.date,
    day: when.day,
    time: when.time,
    dayKey: when.ymd,
    title: item.title || "",
    name: koreanName(item.title),
    period: koreanPeriod(item.period),
    actual: fmtValue(item.actual, unit, scale),
    forecast: fmtValue(item.forecast, unit, scale),
    previous: fmtValue(item.previous, unit, scale),
    stars: 3,
    link: detailLink(item.ticker),
  };
}

// 한국시간 기준 이번 주 월요일 00:00 부터 다음 주 일요일까지의 경계(ms, KST 로 옮긴 값)
function weekBounds() {
  const now = new Date(Date.now() + KST_MS);
  const mondayOffset = (now.getUTCDay() + 6) % 7; // 월=0 … 일=6
  const mondayMs =
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()) - mondayOffset * DAY_MS;
  return {
    thisStart: mondayMs,
    thisEnd: mondayMs + 6 * DAY_MS,
    nextStart: mondayMs + 7 * DAY_MS,
    nextEnd: mondayMs + 13 * DAY_MS,
  };
}

// KST 로 옮긴 ms -> 'YYYY-MM-DD' (날짜끼리 비교할 때 씁니다)
function isoDay(ms) {
  return new Date(ms).toISOString().slice(0, 10);
}

function rangeLabel(startMs, endMs) {
  const start = new Date(startMs);
  const end = new Date(endMs);
  return (start.getUTCMonth() + 1) + "/" + start.getUTCDate() +
    "~" + (end.getUTCMonth() + 1) + "/" + end.getUTCDate();
}

function weekEvents(events, startMs, endMs) {
  const from = isoDay(startMs);
  const to = isoDay(endMs);
  return events
    .filter((event) => from <= event.dayKey && event.dayKey <= to)
    .sort((a, b) => (a.dt < b.dt ? -1 : a.dt > b.dt ? 1 : 0));
}

async function fetchJson(url, tries, headers) {
  for (let attempt = 0; attempt < tries; attempt += 1) {
    try {
      const response = await fetch(url, { headers: headers || HEADERS, cache: "no-store" });
      if (response.status === 429 || response.status >= 500) {
        await sleep(400 * (attempt + 1));
        continue;
      }
      if (!response.ok) {
        return null;
      }
      return await response.json();
    } catch (error) {
      await sleep(300 * (attempt + 1));
    }
  }
  return null;
}

function kstStamp() {
  const now = new Date(Date.now() + KST_MS);
  return now.getUTCFullYear() + "-" + pad(now.getUTCMonth() + 1) + "-" + pad(now.getUTCDate()) +
    " " + pad(now.getUTCHours()) + ":" + pad(now.getUTCMinutes()) + " KST";
}

function buildPayload(events, bounds) {
  return {
    updated: kstStamp(),
    source: "TradingView 경제 캘린더 · 미국 ★★★ · 발표 결과 실시간",
    live: true,
    weeks: [
      {
        id: "this",
        title: "이번 주",
        range: rangeLabel(bounds.thisStart, bounds.thisEnd),
        events: weekEvents(events, bounds.thisStart, bounds.thisEnd),
      },
      {
        id: "next",
        title: "다음 주",
        range: rangeLabel(bounds.nextStart, bounds.nextEnd),
        events: weekEvents(events, bounds.nextStart, bounds.nextEnd),
      },
    ],
  };
}

// 이번 주 월요일 하루 전 ~ 다음 주 일요일 하루 뒤까지 넉넉히 받은 뒤 날짜로 다시 걸러냅니다.
async function fetchEvents(bounds) {
  const from = new Date(bounds.thisStart - DAY_MS - KST_MS).toISOString();
  const to = new Date(bounds.nextEnd + DAY_MS - KST_MS).toISOString();
  const url = EVENTS_URL +
    "?from=" + encodeURIComponent(from) +
    "&to=" + encodeURIComponent(to) +
    "&countries=US&minImportance=1";
  const payload = await fetchJson(url, 3);
  const list = Array.isArray(payload) ? payload : ((payload || {}).result || []);
  return Array.isArray(list) ? list : [];
}

// TradingView 가 막혔을 때: 같은 배포에 올라가 있는 스냅샷(econ-calendar.json)을 그대로 씁니다.
async function fetchSnapshot(request) {
  const headers = request && request.headers ? request.headers : {};
  const host = String(headers["x-forwarded-host"] || headers.host || "").split(",")[0].trim();
  if (!host) {
    return null;
  }
  const proto = String(headers["x-forwarded-proto"] || "https").split(",")[0].trim();
  const payload = await fetchJson(proto + "://" + host + SNAPSHOT_PATH, 2, {
    Accept: "application/json",
  });
  return payload && payload.weeks ? payload : null;
}

function send(response, payload, cacheControl) {
  response.setHeader("Content-Type", "application/json; charset=utf-8");
  response.setHeader("Cache-Control", cacheControl);
  response.status(200).send(JSON.stringify(payload));
}

module.exports = async function handler(request, response) {
  const bounds = weekBounds();
  try {
    const raw = await fetchEvents(bounds);
    const events = [];
    for (const item of raw) {
      if (String(item.country || "").toUpperCase() !== "US") {
        continue;
      }
      const event = buildEvent(item);
      if (event) {
        events.push(event);
      }
    }
    if (!events.length) {
      throw new Error("경제일정을 하나도 받지 못했습니다.");
    }
    const payload = buildPayload(events, bounds);
    lastGood = payload;
    // 30초는 CDN 이 그대로 주고, 그 뒤 5분은 옛 값을 먼저 보여 주며 새로 받습니다.
    send(response, payload, "public, s-maxage=30, stale-while-revalidate=300");
  } catch (error) {
    if (lastGood) {
      send(response, lastGood, "public, s-maxage=30, stale-while-revalidate=600");
      return;
    }
    const snapshot = await fetchSnapshot(request);
    if (snapshot) {
      send(response, snapshot, "public, s-maxage=30, stale-while-revalidate=600");
      return;
    }
    response.setHeader("Content-Type", "application/json; charset=utf-8");
    response.setHeader("Cache-Control", "no-store");
    response.status(502).send(JSON.stringify({ error: String((error && error.message) || error) }));
  }
};

