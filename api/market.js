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
 * - 60초 동안은 CDN 캐시를 쓰고(s-maxage), 그 뒤에는 다시 받아 옵니다.
 * - 야후가 잠시 막아도(429 등) 마지막으로 성공한 값을 그대로 돌려줍니다.
 */

const CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/";

const HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " +
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
  Accept: "application/json,text/plain,*/*",
  "Accept-Language": "en-US,en;q=0.9",
};

// update_market.py 의 ROWS 와 같은 순서·이름입니다. (symbol 은 야후 기준)
const ROWS = [
  { name: "미국 10년 국채 금리", code: "US10Y", symbol: "^TNX", flag: "us", digits: 3, group: "global" },
  { name: "미국 5년 국채 금리", code: "US5Y", symbol: "^FVX", flag: "us", digits: 3, group: "global" },
  { name: "미국 3개월 금리", code: "US3M", symbol: "^IRX", flag: "us", digits: 3, group: "global" },
  { name: "미국 달러 지수", code: "DXY", symbol: "DX-Y.NYB", flag: "us", digits: 3, group: "global" },
  { name: "WTI 원유", code: "WTI", symbol: "CL=F", flag: "us", digits: 2, group: "global" },
  { name: "US Tech 100", code: "USTECH", symbol: "^NDX", flag: "us", digits: 2, group: "global" },
  { name: "나스닥 종합지수", code: "IXIC", symbol: "^IXIC", flag: "us", digits: 2, group: "global" },
  { name: "S&P 500", code: "US500", symbol: "^GSPC", flag: "us", digits: 2, group: "global" },
  { name: "다우존스", code: "DJI", symbol: "^DJI", flag: "us", digits: 2, group: "global" },
  { name: "VIX 공포지수", code: "VIX", symbol: "^VIX", flag: "us", digits: 2, group: "global" },
  { name: "코스피", code: "KOSPI", symbol: "^KS11", flag: "kr", digits: 2, group: "asia" },
  { name: "코스닥", code: "KOSDAQ", symbol: "^KQ11", flag: "kr", digits: 2, group: "asia" },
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
  const high = isNumber(meta.regularMarketDayHigh) ? meta.regularMarketDayHigh : at("high", last);
  const low = isNumber(meta.regularMarketDayLow) ? meta.regularMarketDayLow : at("low", last);
  const open = at("open", last);
  let volume = meta.regularMarketVolume;
  if (!isNumber(volume)) { volume = at("volume", last); }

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

function buildPayload(rows) {
  const now = kstParts();
  return {
    updated: now.ymd + " " + now.hm + " KST",
    source: "Yahoo Finance (investing.com 시장 개요와 같은 종목)",
    groups: GROUPS,
    rows: rows,
  };
}

module.exports = async function handler(request, response) {
  try {
    const quotes = await Promise.all(ROWS.map((spec) => fetchQuote(spec)));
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
    // 60초는 CDN 이 그대로 주고, 그 뒤 10분은 옛 값을 먼저 보여 주며 새로 받습니다.
    response.setHeader("Cache-Control", "public, s-maxage=60, stale-while-revalidate=600");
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
