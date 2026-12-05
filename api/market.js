/*
 * '시장 개요' 실시간 시세 API (Vercel 서버리스 함수)
 *
 * 왜 필요한가:
 *   지금까지는 GitHub Actions(.github/workflows/update-market.yml)가 매시간
 *   Premium/market/market-data.json 을 다시 써 주는 방식이었습니다. 그런데
 *   깃허브 예약(schedule) 실행이 멈추면 표가 옛날 값에 그대로 머무릅니다.
 *   이 함수는 페이지를 열 때 브라우저가 /api/market 을 부르면 서버에서
 *   야후파이낸스 시세를 바로 받아 돌려줍니다. (브라우저에서는 CORS 때문에
 *   야후 API 를 직접 부를 수 없어 서버가 대신 받아 옵니다)
 *
 * - 응답 형식은 Premium/market/market-data.json 과 같습니다.
 *   { updated, source, groups, rows } — 그래서 index.html 은 같은 코드로 그립니다.
 * - 종목 목록(ROWS)은 Premium/market/update_market.py 의 ROWS 와 같게 유지합니다.
 * - 미국 국채 금리(10년·5년·6개월·3개월)는 CNBC 시세(Tradeweb)를 씁니다.
 *   investing.com 도 같은 Tradeweb·ICAP 호가를 쓰기 때문에 값과 갱신 시각이 거의 같습니다.
 *   (야후의 ^IRX 는 할인율 기준이라 3개월 금리가 인베스팅보다 0.1%p 낮게 나오고,
 *    ^TNX·^FVX 는 체결 시각이 1시간쯤 늦게 찍히기도 합니다)
 *   CNBC 가 막히면 야후로, 6개월은 야후에 종목이 없어 미국 재무부 일별 금리로 대신합니다.
 * - 미국·환율·코인은 야후파이낸스, 코스피·코스닥은 네이버 금융 지수 시세를 씁니다.
 *   (야후는 국내 지수 일봉이 하루 비는 일이 있어 변동률이 틀리게 나옵니다)
 * - 30초 동안은 CDN 캐시를 쓰고(s-maxage), 그 뒤에는 다시 받아 옵니다.
 * - 야후·CNBC 가 잠시 막아도(429 등) 마지막으로 성공한 값을 그대로 돌려줍니다.
 */

const CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/";
const NAVER_INDEX_URL = "https://api.stock.naver.com/chart/domestic/index/";
const NAVER_LIVE_URL = "https://polling.finance.naver.com/api/realtime/domestic/index/";
// CNBC 시세(미국 국채 금리). symbols=A|B|C 로 여러 종목을 한 번에 받습니다.
const CNBC_URL = "https://quote.cnbc.com/quote-html-webservice/quote.htm" +
  "?requestMethod=quick&noform=1&partnerId=2&fund=1&exthrs=1&output=json&symbols=";
// 미국 재무부 일별 국채금리 CSV (6개월 금리의 예비값)
const TREASURY_CSV_URL =
  "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/" +
  "daily-treasury-rates.csv/%d/all?type=daily_treasury_yield_curve" +
  "&field_tdr_date_value=%d&page&_format=csv";

const HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " +
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
  Accept: "application/json,text/plain,*/*",
  "Accept-Language": "en-US,en;q=0.9",
};

// update_market.py 의 ROWS 와 같은 순서·이름입니다. (symbol 은 야후 기준)
// cnbc 가 있는 종목(미국 국채 금리)은 CNBC 실시간 시세를 먼저 쓰고, 실패하면 야후로 넘어갑니다.
const ROWS = [
  { name: "미국 10년 국채 금리", code: "US10Y", symbol: "^TNX", cnbc: "US10Y", flag: "us", digits: 3, group: "global" },
  { name: "미국 5년 국채 금리", code: "US5Y", symbol: "^FVX", cnbc: "US5Y", flag: "us", digits: 3, group: "global" },
  { name: "미국 6개월 국채 금리", code: "US6M", cnbc: "US6M", treasury: "6 Mo", flag: "us", digits: 3, group: "global" },
  { name: "미국 3개월 금리", code: "US3M", symbol: "^IRX", cnbc: "US3M", flag: "us", digits: 3, group: "global" },
  { name: "미국 달러 지수", code: "DXY", symbol: "DX-Y.NYB", flag: "us", digits: 3, group: "global" },
  { name: "WTI 원유", code: "WTI", symbol: "CL=F", flag: "us", digits: 2, group: "global" },
  { name: "US Tech 100", code: "USTECH", symbol: "^NDX", flag: "us", digits: 2, group: "global" },
  { name: "나스닥 종합지수", code: "IXIC", symbol: "^IXIC", flag: "us", digits: 2, group: "global" },
  { name: "S&P 500", code: "US500", symbol: "^GSPC", flag: "us", digits: 2, group: "global" },
  { name: "다우존스", code: "DJI", symbol: "^DJI", flag: "us", digits: 2, group: "global" },
  { name: "VIX 공포지수", code: "VIX", symbol: "^VIX", flag: "us", digits: 2, group: "global" },
  // 코스피·코스닥은 네이버 금융 지수 시세를 씁니다(아래 fetchNaverIndex 설명 참고).
  { name: "코스피", code: "KOSPI", symbol: "^KS11", naver: "KOSPI", flag: "kr", digits: 2, group: "asia" },
  { name: "코스닥", code: "KOSDAQ", symbol: "^KQ11", naver: "KOSDAQ", flag: "kr", digits: 2, group: "asia" },
  { name: "닛케이 225", code: "JP225", symbol: "^N225", flag: "jp", digits: 2, group: "asia" },
  { name: "달러/엔", code: "USD/JPY", symbol: "JPY=X", flag: "jp", digits: 3, group: "asia" },
  { name: "달러/원", code: "USD/KRW", symbol: "KRW=X", flag: "kr", digits: 2, group: "asia" },
  { name: "비트코인", code: "BTCUSD", symbol: "BTC-USD", icon: "btc", digits: 2, group: "asia" },
  { name: "이더리움", code: "ETHUSD", symbol: "ETH-USD", icon: "eth", digits: 2, group: "asia" },
];

const GROUPS = [
  { id: "global", title: "미국 · 글로벌" },
  { id: "asia", title: "아시아 · 환율 · 코인" },
];

// 야후가 잠시 막아도 페이지가 비지 않도록, 마지막 성공 값을 함수 메모리에 둡니다.
let lastGood = null;

function isNumber(value) {
  return typeof value === "number" && isFinite(value);
}

function pad(n) {
  return String(n).padStart(2, "0");
}

function kstParts() {
  const date = new Date(Date.now() + 9 * 3600 * 1000);
  return {
    ymd: date.getUTCFullYear() + "-" + pad(date.getUTCMonth() + 1) + "-" + pad(date.getUTCDate()),
    hm: pad(date.getUTCHours()) + ":" + pad(date.getUTCMinutes()),
  };
}

function kstLabel(stamp) {
  if (!isNumber(stamp)) { return ""; }
  const date = new Date((stamp + 9 * 3600) * 1000);
  return pad(date.getUTCMonth() + 1) + "/" + pad(date.getUTCDate()) + " " +
    pad(date.getUTCHours()) + ":" + pad(date.getUTCMinutes());
}

function round(value, digits) {
  if (!isNumber(value)) { return null; }
  return Number(value.toFixed(digits));
}

function parseQuote(spec, item) {
  const meta = item.meta || {};
  const quotes = ((item.indicators || {}).quote) || [{}];
  const bar = quotes[0] || {};

  const column = (name) => (Array.isArray(bar[name]) ? bar[name] : []);
  const closes = column("close");
  let last = null;
  for (let index = closes.length - 1; index >= 0; index -= 1) {
    if (isNumber(closes[index])) { last = index; break; }
  }

  const at = (name, index) => {
    const values = column(name);
    if (index === null || index >= values.length) { return null; }
    return isNumber(values[index]) ? Number(values[index]) : null;
  };

  let price = meta.regularMarketPrice;
  if (!isNumber(price)) { price = at("close", last); }
  if (!isNumber(price)) { return null; }

  let previous = last !== null && last > 0 ? at("close", last - 1) : null;
  if (!isNumber(previous)) { previous = meta.previousClose; }
  if (!isNumber(previous)) { previous = meta.chartPreviousClose; }
  if (!isNumber(previous)) { previous = null; }

  const digits = spec.digits;
  let high = isNumber(meta.regularMarketDayHigh) && meta.regularMarketDayHigh > 0
    ? meta.regularMarketDayHigh
    : at("high", last);
  let low = isNumber(meta.regularMarketDayLow) && meta.regularMarketDayLow > 0
    ? meta.regularMarketDayLow
    : at("low", last);
  let open = at("open", last);
  let volume = meta.regularMarketVolume;
  if (!isNumber(volume)) { volume = at("volume", last); }

  // 마지막 일봉(전일)의 고·저를 0.2% 넘게 벗어난 가격은 '아직 일봉에 들어오지 않은
  // 다음 거래일' 값입니다. 이때 그 앞 봉을 전일 종가로 쓰면 변동률이 두 배로
  // 부풀려집니다(예: 코스피가 하루치 봉이 비어 +6.2% 가 +10.8% 로 표시됨).
  // 그런 경우에는 마지막 봉의 종가를 전일 종가로 쓰고, 그 거래일의 시·고·저는 비웁니다.
  const lastClose = at("close", last);
  if (isNumber(high) && isNumber(low) && high > 0 && low > 0 &&
      isNumber(lastClose) && lastClose !== price &&
      (price > high * 1.002 || price < low * 0.998)) {
    previous = lastClose;
    open = null;
    high = null;
    low = null;
  }

  const roundedPrice = round(price, digits);
  const change = isNumber(previous) ? round(roundedPrice - previous, digits) : null;
  const changePct = isNumber(previous) && previous !== 0
    ? round(((roundedPrice - previous) / previous) * 100, 3)
    : null;

  const row = {
    name: spec.name,
    code: spec.code,
    group: spec.group,
    digits: digits,
    price: roundedPrice,
    open: round(open, digits),
    high: round(high, digits),
    low: round(low, digits),
    previousClose: isNumber(previous) ? round(previous, digits) : null,
    change: change,
    changePct: changePct,
    volume: isNumber(volume) ? Math.round(volume) : 0,
    time: kstLabel(meta.regularMarketTime),
  };
  if (spec.flag) { row.flag = spec.flag; }
  if (spec.icon) { row.icon = spec.icon; }
  return row;
}

async function fetchQuote(spec) {
  const url = CHART_URL + encodeURIComponent(spec.symbol) +
    "?range=5d&interval=1d&includePrePost=false";
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      const response = await fetch(url, { headers: HEADERS });
      if (response.status === 429 || response.status >= 500) {
        await new Promise((resolve) => setTimeout(resolve, 400 * (attempt + 1)));
        continue;
      }
      if (!response.ok) { return null; }
      const payload = await response.json();
      const results = (((payload || {}).chart || {}).result) || [];
      if (!results.length) { return null; }
      return parseQuote(spec, results[0] || {});
    } catch (error) {
      await new Promise((resolve) => setTimeout(resolve, 300 * (attempt + 1)));
    }
  }
  return null;
}

/*
 * CNBC 시세 (미국 국채 금리)
 *
 * investing.com 의 '미국 10년·5년·6개월·3개월' 은 Tradeweb(ICAP) 호가입니다.
 * CNBC 도 같은 Tradeweb 호가를 주고, 갱신 시각(last_time)이 분 단위로 찍힙니다.
 * (야후 ^TNX·^FVX 는 체결 시각이 한 시간쯤 늦게 찍히고, ^IRX 는 할인율 기준이라
 *  3개월 금리가 인베스팅닷컴보다 0.1%p 낮게 나옵니다)
 * symbols=A|B|C 로 여러 종목을 한 번에 받습니다.
 */
async function fetchCnbcQuotes(symbols) {
  const map = {};
  if (!symbols.length) { return map; }
  const url = CNBC_URL + symbols.map((symbol) => encodeURIComponent(symbol)).join("%7C");
  const payload = await fetchJson(url);
  const list = (((payload || {}).QuickQuoteResult || {}).QuickQuote) || [];
  for (const item of list) {
    if (item && item.symbol) { map[item.symbol] = item; }
  }
  return map;
}

// CNBC 는 시각을 "2026-12-04T17:05:00.000-0500" 로 줍니다. last_time_msec(유닉스 ms)를 먼저 씁니다.
function cnbcStamp(item) {
  const msec = Number(item.last_time_msec);
  if (isNumber(msec) && msec > 0) { return msec / 1000; }
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?([+-])(\d{2})(\d{2})$/
    .exec(String(item.last_time || ""));
  if (!match) { return null; }
  const offset = (match[7] === "-" ? -1 : 1) * (Number(match[8]) * 60 + Number(match[9]));
  const utc = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]),
    Number(match[4]), Number(match[5]), Number(match[6])) - offset * 60000;
  return utc / 1000;
}

function parseCnbcQuote(spec, item) {
  // 금리는 '%' 없이 숫자만 문자열로 옵니다. (예: "4.518")
  const price = pickNumber(item.last);
  if (!isNumber(price) || price <= 0) { return null; }
  const digits = spec.digits;
  let previous = pickNumber(item.previous_day_closing);
  if (!isNumber(previous)) {
    const change = pickNumber(item.change);
    if (isNumber(change)) { previous = price - change; }
  }
  const roundedPrice = round(price, digits);
  const row = {
    name: spec.name,
    code: spec.code,
    group: spec.group,
    digits: digits,
    price: roundedPrice,
    open: round(pickNumber(item.open), digits),
    high: round(pickNumber(item.high), digits),
    low: round(pickNumber(item.low), digits),
    previousClose: isNumber(previous) ? round(previous, digits) : null,
    change: isNumber(previous) ? round(roundedPrice - previous, digits) : null,
    changePct: isNumber(previous) && previous !== 0
      ? round(((roundedPrice - previous) / previous) * 100, 3)
      : null,
    volume: 0,
    time: kstLabel(cnbcStamp(item)),
  };
  if (spec.flag) { row.flag = spec.flag; }
  if (spec.icon) { row.icon = spec.icon; }
  return row;
}

/*
 * 미국 재무부 일별 국채금리 (6개월 금리의 예비값)
 *
 * 6개월 금리는 야후에 종목이 없습니다. CNBC 가 막히면 미국 재무부가 매일 발표하는
 * 일별 금리(6 Mo)를 씁니다. 하루 한 번 갱신이지만 값은 공식 확정치입니다.
 */
function splitCsvLine(line) {
  const cells = [];
  let cell = "";
  let quoted = false;
  for (const ch of line) {
    if (quoted) {
      if (ch === '"') { quoted = false; } else { cell += ch; }
    } else if (ch === '"') {
      quoted = true;
    } else if (ch === ",") {
      cells.push(cell);
      cell = "";
    } else {
      cell += ch;
    }
  }
  cells.push(cell);
  return cells;
}

// "12/03/2026" → "12/03"
function treasuryTime(text) {
  const match = /^(\d{1,2})\/(\d{1,2})\//.exec(String(text || ""));
  if (!match) { return ""; }
  return ("0" + match[1]).slice(-2) + "/" + ("0" + match[2]).slice(-2);
}

async function fetchTreasuryYield(spec) {
  const now = new Date(Date.now() + 9 * 3600 * 1000);
  for (let back = 0; back < 2; back += 1) {
    const year = now.getUTCFullYear() - back;
    const url = TREASURY_CSV_URL.replace("%d", String(year)).replace("%d", String(year));
    let text = "";
    try {
      const response = await fetch(url, { headers: HEADERS });
      if (!response.ok) { continue; }
      text = await response.text();
    } catch (error) {
      continue;
    }
    const lines = String(text || "").split(/\r?\n/).filter((line) => line.trim());
    if (lines.length < 3) { continue; }
    const header = splitCsvLine(lines[0]).map((cell) => cell.trim());
    const index = header.indexOf(spec.treasury);
    if (index < 0) { continue; }
    const newest = splitCsvLine(lines[1]);
    const older = splitCsvLine(lines[2]);
    const price = pickNumber(newest[index]);
    const previous = pickNumber(older[index]);
    if (!isNumber(price) || price <= 0) { continue; }
    const digits = spec.digits;
    const roundedPrice = round(price, digits);
    const row = {
      name: spec.name,
      code: spec.code,
      group: spec.group,
      digits: digits,
      price: roundedPrice,
      open: null,
      high: null,
      low: null,
      previousClose: isNumber(previous) ? round(previous, digits) : null,
      change: isNumber(previous) ? round(roundedPrice - previous, digits) : null,
      changePct: isNumber(previous) && previous !== 0
        ? round(((roundedPrice - previous) / previous) * 100, 3)
        : null,
      volume: 0,
      time: treasuryTime(newest[0]),
    };
    if (spec.flag) { row.flag = spec.flag; }
    return row;
  }
  return null;
}

// 한국시간 기준 'YYYYMMDD' (offsetDays 만큼 더하거나 뺀 날)
function kstDay(offsetDays) {
  const date = new Date(Date.now() + 9 * 3600 * 1000 + offsetDays * 86400000);
  return date.getUTCFullYear() + pad(date.getUTCMonth() + 1) + pad(date.getUTCDate());
}

// "5,221.17" 처럼 쉼표·문자열로 오는 값도 숫자로 바꿉니다. ("-" 는 null)
function pickNumber(value) {
  const number = typeof value === "string" ? Number(value.replace(/,/g, "")) : value;
  return isNumber(number) ? number : null;
}

function dateLabel(ymd) {
  return /^\d{8}$/.test(String(ymd)) ? String(ymd).slice(4, 6) + "/" + String(ymd).slice(6, 8) : "";
}

// "2026-12-01T08:26:03+09:00" → "12/01 08:26"
function stampLabel(iso) {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(String(iso || ""));
  return match ? match[2] + "/" + match[3] + " " + match[4] + ":" + match[5] : "";
}

async function fetchJson(url) {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      const response = await fetch(url, { headers: HEADERS });
      if (response.status === 429 || response.status >= 500) {
        await new Promise((resolve) => setTimeout(resolve, 400 * (attempt + 1)));
        continue;
      }
      if (!response.ok) { return null; }
      return await response.json();
    } catch (error) {
      await new Promise((resolve) => setTimeout(resolve, 300 * (attempt + 1)));
    }
  }
  return null;
}

/*
 * 코스피·코스닥: 네이버 금융 지수 시세
 *
 * 야후 일봉(^KS11·^KQ11)은 하루치 봉이 통째로 비는 일이 있습니다. 그런 날에는
 * 종가(regularMarketPrice)는 최신인데 일봉은 전전 거래일에서 끊겨, 전일 종가를
 * 잘못 잡아 변동률이 두 배로 부풀려집니다(2026-11-30 코스피: 실제 +6.21% 가 +10.82%).
 * 네이버는 KRX 지수를 종가·시가·고가·저가·전일 종가와 함께 한 표로 주고,
 * 인베스팅닷컴도 같은 KRX 값을 쓰므로 숫자가 일치합니다.
 *
 * - 일봉(localDate·closePrice)으로 그날 종가와 전일 종가를 짝지어 변동률을 냅니다.
 * - 실시간 시세(closePrice)가 마지막 봉 종가와 다르면 일봉이 하루 늦은 것이므로
 *   봉을 하나 밀어 전일 종가를 잡습니다(장중에도 어긋나지 않게).
 */
async function fetchNaverIndex(spec) {
  const code = encodeURIComponent(spec.naver);
  const chart = await fetchJson(
    NAVER_INDEX_URL + code + "/day?startDateTime=" + kstDay(-20) + "0000&endDateTime=" + kstDay(1) + "0000"
  );
  const series = [];
  if (Array.isArray(chart)) {
    for (const item of chart) {
      const close = pickNumber(item && item.closePrice);
      if (!isNumber(close) || close <= 0) { continue; }
      series.push({
        date: String((item && item.localDate) || ""),
        close: close,
        open: pickNumber(item && item.openPrice),
        high: pickNumber(item && item.highPrice),
        low: pickNumber(item && item.lowPrice),
      });
    }
  }
  if (series.length < 2) { return null; }

  const live = await fetchJson(NAVER_LIVE_URL + code);
  const liveRow = live && Array.isArray(live.datas) && live.datas.length ? live.datas[0] : null;
  const livePrice = liveRow ? pickNumber(liveRow.closePrice) : null;

  const last = series[series.length - 1];
  const previousBar = series[series.length - 2];
  const shifted = isNumber(livePrice) && livePrice > 0 && livePrice !== last.close;
  const price = isNumber(livePrice) && livePrice > 0 ? livePrice : last.close;
  const previousClose = shifted ? last.close : previousBar.close;
  const sameDay = shifted ? null : last;

  const digits = spec.digits;
  const roundedPrice = round(price, digits);
  const previous = round(previousClose, digits);

  let open = sameDay ? sameDay.open : null;
  let high = sameDay ? sameDay.high : null;
  let low = sameDay ? sameDay.low : null;
  if (liveRow) {
    const liveOpen = pickNumber(liveRow.openPrice);
    const liveHigh = pickNumber(liveRow.highPrice);
    const liveLow = pickNumber(liveRow.lowPrice);
    if (isNumber(liveOpen) && isNumber(liveHigh) && isNumber(liveLow)) {
      open = liveOpen;
      high = liveHigh;
      low = liveLow;
    }
  }

  const row = {
    name: spec.name,
    code: spec.code,
    group: spec.group,
    digits: digits,
    price: roundedPrice,
    open: round(open, digits),
    high: round(high, digits),
    low: round(low, digits),
    previousClose: previous,
    change: round(roundedPrice - previous, digits),
    changePct: previous !== 0 ? round(((roundedPrice - previous) / previous) * 100, 3) : null,
    volume: 0,
    time: shifted && liveRow ? stampLabel(liveRow.localTradedAt) : dateLabel(last.date),
  };
  if (spec.flag) { row.flag = spec.flag; }
  if (spec.icon) { row.icon = spec.icon; }
  return row;
}

// 종목별로 받아 올 곳을 고릅니다. (CNBC 국채 금리 / 네이버 지수 / 야후 / 재무부)
function fetchRow(spec, cnbc) {
  if (spec.cnbc && cnbc[spec.cnbc]) {
    const quote = parseCnbcQuote(spec, cnbc[spec.cnbc]);
    if (quote) { return Promise.resolve(quote); }
  }
  if (spec.naver) { return fetchNaverIndex(spec); }
  if (spec.symbol) { return fetchQuote(spec); }
  if (spec.treasury) { return fetchTreasuryYield(spec); }
  return Promise.resolve(null);
}

function buildPayload(rows) {
  const now = kstParts();
  return {
    updated: now.ymd + " " + now.hm + " KST",
    source: "Yahoo Finance · 국채 금리는 CNBC(Tradeweb) 실시간 (investing.com 시장 개요와 같은 종목)",
    groups: GROUPS,
    rows: rows,
  };
}

module.exports = async function handler(request, response) {
  try {
    // 국채 금리는 CNBC 에서 한 번에 받아 옵니다. (실패하면 종목별로 야후·재무부로 넘어감)
    const cnbc = await fetchCnbcQuotes(ROWS.filter((spec) => spec.cnbc).map((spec) => spec.cnbc));
    const quotes = await Promise.all(ROWS.map((spec) => fetchRow(spec, cnbc)));
    const rows = [];
    for (let index = 0; index < ROWS.length; index += 1) {
      const spec = ROWS[index];
      const quote = quotes[index];
      if (quote) {
        rows.push(quote);
        continue;
      }
      // 한 종목이 잠시 안 받아지면 지난 값(마지막 성공 값)을 그대로 씁니다.
      const old = lastGood && lastGood.rows
        ? lastGood.rows.find((row) => row.code === spec.code)
        : null;
      if (old) { rows.push(old); }
    }
    if (!rows.length) {
      throw new Error("시세를 하나도 받지 못했습니다.");
    }
    const payload = buildPayload(rows);
    lastGood = payload;
    response.setHeader("Content-Type", "application/json; charset=utf-8");
    // 30초는 CDN 이 그대로 주고, 그 뒤 5분은 옛 값을 먼저 보여 주며 새로 받습니다.
    response.setHeader("Cache-Control", "public, s-maxage=30, stale-while-revalidate=300");
    response.status(200).send(JSON.stringify(payload));
  } catch (error) {
    response.setHeader("Content-Type", "application/json; charset=utf-8");
    if (lastGood) {
      response.setHeader("Cache-Control", "public, s-maxage=30, stale-while-revalidate=600");
      response.status(200).send(JSON.stringify(lastGood));
      return;
    }
    response.setHeader("Cache-Control", "no-store");
    response.status(502).send(JSON.stringify({ error: String((error && error.message) || error) }));
  }
};
