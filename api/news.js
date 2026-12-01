/*
 * 야후파이낸스 '실시간 톱' 뉴스 API (Vercel 서버리스 함수)
 *
 * 왜 필요한가:
 *   지금까지는 GitHub Actions(.github/workflows/update-news.yml)가 매시간
 *   Premium/news/news-data.json 을 다시 써 주는 방식이었습니다. 그런데
 *   깃허브 예약(schedule) 실행이 멈추면 목록이 옛 기사에 그대로 머무릅니다.
 *   이 함수는 페이지를 열 때 브라우저가 /api/news 를 부르면 서버가
 *   finance.yahoo.com 첫 화면을 직접 읽어, 지금 톱에 떠 있는 기사를 돌려줍니다.
 *   (브라우저에서는 CORS 때문에 야후 첫 화면을 직접 읽을 수 없습니다)
 *
 * - 읽는 곳: https://finance.yahoo.com/ 첫 화면 가운데 hero 영역
 *     머리기사 + 그 아래 불릿 링크  → 실시간 톱
 *     Top Stories / Markets & Economy / Tech & AI 세 칸 → 각 묶음
 * - 응답 형식은 Premium/news/news-data.json 과 같습니다.
 *   { updated, updatedLabel, source, groups:[{id, name, url, blocks:[{name, items}]}] }
 *   그래서 페이지는 같은 렌더러(news-board.js)로 그립니다.
 * - 제목은 구글 번역으로 한글화하고(실패하면 영문 그대로), 원문은 item.original 에 남깁니다.
 * - 5분은 CDN 캐시(s-maxage), 그 뒤 30분은 옛 값을 먼저 보여 주며 새로 받습니다.
 * - 야후가 잠시 막아도(429 등) 마지막으로 성공한 값을 그대로 돌려줍니다.
 */

const HOME_URL = "https://finance.yahoo.com/";
const TRANSLATE_URL = "https://clients5.google.com/translate_a/t";

const HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " +
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
  Accept: "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
  "Accept-Language": "en-US,en;q=0.9",
};

const TRANSLATE_HEADERS = {
  "User-Agent": HEADERS["User-Agent"],
  Accept: "application/json,text/plain,*/*",
};

const KST_OFFSET_MS = 9 * 60 * 60 * 1000;
const HANGUL = /[\uAC00-\uD7A3]/;

// 첫 화면에 보여 줄 묶음. Yahoo 첫 화면의 칸 이름과 순서를 그대로 씁니다.
// limit 은 한 묶음에 넣을 기사 수입니다(머리기사는 따로 1건).
const BLOCKS = [
  { name: "실시간 톱", limit: 3 },
  { name: "Top Stories", limit: 4 },
  { name: "Markets & Economy", limit: 4 },
  { name: "Tech & AI", limit: 4 },
];

// 야후가 잠시 막아도 페이지가 비지 않도록, 마지막 성공 값을 함수 메모리에 둡니다.
let lastGood = null;

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function decodeEntities(text) {
  return String(text).replace(/&(#x?[0-9a-fA-F]+|[a-zA-Z]+);/g, function (whole, body) {
    if (body.charAt(0) === "#") {
      const code =
        body.charAt(1).toLowerCase() === "x"
          ? parseInt(body.slice(2), 16)
          : parseInt(body.slice(1), 10);
      return isFinite(code) ? String.fromCharCode(code) : whole;
    }
    const named = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };
    const key = body.toLowerCase();
    return Object.prototype.hasOwnProperty.call(named, key) ? named[key] : whole;
  });
}

// 태그를 지우고 눈에 보이는 글자만 남깁니다.
function textOf(html) {
  return decodeEntities(String(html).replace(/<[^>]*>/g, " "))
    .replace(/\s+/g, " ")
    .trim();
}

// 태그 문자열에서 속성 하나를 꺼냅니다.
function attr(tag, name) {
  const pattern = new RegExp("\\s" + name + "\\s*=\\s*(?:\"([^\"]*)\"|'([^']*)'|([^\\s>]+))", "i");
  const match = pattern.exec(tag);
  if (!match) {
    return null;
  }
  const raw = match[1] !== undefined ? match[1] : match[2] !== undefined ? match[2] : match[3];
  return decodeEntities(raw);
}

function pad2(value) {
  return ("0" + value).slice(-2);
}

// 받아 온 시점을 한국시간 문자열로 적습니다.
function kstStamp(date) {
  const shifted = new Date(date.getTime() + KST_OFFSET_MS);
  return (
    shifted.getUTCFullYear() +
    "-" +
    pad2(shifted.getUTCMonth() + 1) +
    "-" +
    pad2(shifted.getUTCDate()) +
    " " +
    pad2(shifted.getUTCHours()) +
    ":" +
    pad2(shifted.getUTCMinutes())
  );
}


// 야후가 적어 보내는 "3h ago" 를 "3시간 전" 으로 바꿉니다.
const RELATIVE = { m: "분", h: "시간", d: "일", w: "주" };
const NAMED_TIME = { "just now": "방금", yesterday: "어제", today: "오늘" };

function relativeLabel(raw) {
  const text = String(raw || "").trim();
  if (!text) {
    return "";
  }
  const named = NAMED_TIME[text.toLowerCase()];
  if (named) {
    return named;
  }
  const match = /^(\d+)\s*(m|h|d|w)\s*ago$/i.exec(text);
  if (!match) {
    return text;
  }
  return match[1] + RELATIVE[match[2].toLowerCase()] + " 전";
}

async function fetchText(url, tries) {
  let lastError = null;
  for (let attempt = 0; attempt < tries; attempt += 1) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(url, { headers: HEADERS, signal: controller.signal });
      clearTimeout(timer);
      if (response.status === 429 || response.status >= 500) {
        lastError = new Error("HTTP " + response.status);
        await sleep(1200 * (attempt + 1));
        continue;
      }
      if (!response.ok) {
        throw new Error("HTTP " + response.status);
      }
      return await response.text();
    } catch (error) {
      clearTimeout(timer);
      lastError = error;
      await sleep(1200 * (attempt + 1));
    }
  }
  throw new Error(
    "야후파이낸스 첫 화면을 읽지 못했습니다: " + ((lastError && lastError.message) || lastError)
  );
}

// 기사 한 건(<li> 안쪽)에서 제목·주소·매체·시각·종목 배지를 뽑습니다.
// 제목 링크는 <a> 안에 <h3> 를 품고 있고, 이미지 링크(<a><img></a>)는 먼저 지나갑니다.
function parseItem(chunk) {
  const anchorRe = /<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi;
  let match;
  let found = null;
  while ((match = anchorRe.exec(chunk)) !== null) {
    const heading = /<h3\b[^>]*>([\s\S]*?)<\/h3\s*>/i.exec(match[2]);
    const href = attr(match[1], "href");
    if (!heading || !href || href.indexOf("finance.yahoo.com") < 0) {
      continue;
    }
    const title = textOf(heading[1]);
    if (title) {
      found = { title: title, url: href };
      break;
    }
  }
  if (!found) {
    return null;
  }

  const item = { title: found.title, url: found.url };

  const publisher = /<span class="publisher">([\s\S]*?)<\/span\s*>/i.exec(chunk);
  if (publisher) {
    const name = textOf(publisher[1]);
    if (name) {
      item.source = name;
    }
  }

  const published = /<span class="published-date">([\s\S]*?)<\/span\s*>/i.exec(chunk);
  if (published) {
    item.time = relativeLabel(textOf(published[1]));
  }

  const tickers = [];
  const tickerRe = /<span class="symbol">([^<]*)<\/span\s*>\s*<span class="([^"]*)">([^<]*)<\/span\s*>/gi;
  let ticker;
  while ((ticker = tickerRe.exec(chunk)) !== null) {
    const symbol = textOf(ticker[1]);
    if (!symbol) {
      continue;
    }
    tickers.push({
      symbol: symbol,
      change: textOf(ticker[3]),
      tone: /positive/i.test(ticker[2]) ? "up" : /negative/i.test(ticker[2]) ? "down" : "flat",
    });
    if (tickers.length >= 2) {
      break;
    }
  }
  if (tickers.length) {
    item.tickers = tickers;
  }

  const image = /<img\b[^>]*class="[^"]*story-img[^"]*"[^>]*\ssrc="([^"]+)"/i.exec(chunk);
  if (image) {
    item.image = decodeEntities(image[1]);
  }

  return item;
}

// 머리기사 아래 불릿 링크(제목이 <a> 안에 그대로 있는 경우)를 읽습니다.
function parseSidekicks(leadChunk) {
  const start = leadChunk.indexOf("hero-v2-lead-sidekicks");
  if (start < 0) {
    return [];
  }
  const end = leadChunk.indexOf("</ul>", start);
  if (end < 0) {
    return [];
  }
  const list = leadChunk.slice(start, end);
  const items = [];
  const anchorRe = /<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi;
  let match;
  while ((match = anchorRe.exec(list)) !== null) {
    const href = attr(match[1], "href");
    const title = textOf(match[2]);
    if (!href || href.indexOf("finance.yahoo.com") < 0 || !title) {
      continue;
    }
    items.push({ title: title, url: href });
  }
  return items;
}

// 목록 한 칸(<div class="story-column">)에서 기사를 순서대로 읽습니다.
function parseListItems(chunk, limit) {
  const items = [];
  const liRe = /<li\b[^>]*class="[^"]*list-item[^"]*"[^>]*>([\s\S]*?)<\/li\s*>/gi;
  let match;
  while ((match = liRe.exec(chunk)) !== null && items.length < limit) {
    const item = parseItem(match[1]);
    if (item) {
      items.push(item);
    }
  }
  return items;
}

// 첫 화면 가운데 hero 영역을 머리기사·불릿·세 칸으로 나눕니다.
function parseHome(html) {
  const page = String(html);
  const start = page.indexOf('data-testid="hero-v2-container"');
  if (start < 0) {
    throw new Error("야후파이낸스 첫 화면에서 톱 뉴스 영역을 찾지 못했습니다.");
  }
  let end = page.indexOf('data-testid="module-news-stream"', start);
  if (end < 0) {
    end = Math.min(page.length, start + 300000);
  }
  const hero = page.slice(start, end);

  // 머리기사 묶음은 '모바일용 목록' 또는 첫 번째 칸이 시작되기 전까지입니다.
  const leadStart = hero.indexOf('class="lead-story');
  const stops = [];
  const mobileCol = hero.indexOf('class="section mobile-col');
  const firstColumn = hero.indexOf('<div class="story-column');
  if (mobileCol > 0) {
    stops.push(mobileCol);
  }
  if (firstColumn > 0) {
    stops.push(firstColumn);
  }
  const leadEnd = stops.length ? Math.min.apply(null, stops) : hero.length;
  const leadChunk = leadStart >= 0 ? hero.slice(leadStart, leadEnd) : "";

  const live = [];
  const leadItem = leadChunk ? parseItem(leadChunk) : null;
  if (leadItem) {
    leadItem.lead = true;
    live.push(leadItem);
  }
  for (const row of parseSidekicks(leadChunk)) {
    live.push(row);
  }

  const blocks = [{ name: BLOCKS[0].name, items: live.slice(0, BLOCKS[0].limit + 1) }];

  const columns = hero.split('<div class="story-column').slice(1);
  for (let index = 0; index < columns.length && index < BLOCKS.length - 1; index += 1) {
    const spec = BLOCKS[index + 1];
    const heading = /<h2\b[^>]*>([\s\S]*?)<\/h2\s*>/i.exec(columns[index]);
    const name = (heading && textOf(heading[1])) || spec.name;
    blocks.push({ name: name, items: parseListItems(columns[index], spec.limit) });
  }

  return blocks;
}

// 같은 기사가 여러 칸에 나오면 한 번만 남깁니다.
function dedupe(blocks) {
  const seenUrl = new Set();
  const seenTitle = new Set();
  const out = [];
  for (const block of blocks) {
    const items = [];
    for (const item of block.items) {
      const key = String(item.url || "").split("#")[0];
      const title = String(item.title || "").toLowerCase().replace(/[^a-z0-9\uAC00-\uD7A3]+/g, "");
      if (!key || seenUrl.has(key) || seenTitle.has(title)) {
        continue;
      }
      seenUrl.add(key);
      seenTitle.add(title);
      items.push(item);
    }
    if (items.length) {
      out.push({ name: block.name, items: items });
    }
  }
  return out;
}

// 제목 여러 개를 한 번에 한글로 바꿉니다. 한 건이라도 어긋나면 null(영문 유지).
async function translateTitles(titles) {
  const params = new URLSearchParams();
  params.set("client", "dict-chrome-ex");
  params.set("sl", "en");
  params.set("tl", "ko");
  for (const title of titles) {
    params.append("q", title);
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 9000);
  try {
    const response = await fetch(TRANSLATE_URL + "?" + params.toString(), {
      headers: TRANSLATE_HEADERS,
      signal: controller.signal,
    });
    clearTimeout(timer);
    if (!response.ok) {
      return null;
    }
    const data = await response.json();
    if (!Array.isArray(data)) {
      return null;
    }
    const rows = data.map(function (row) {
      if (typeof row === "string") {
        return row.trim();
      }
      if (Array.isArray(row) && typeof row[0] === "string") {
        return row[0].trim();
      }
      return "";
    });
    if (rows.length !== titles.length) {
      return null;
    }
    return rows.map((text, index) => text || titles[index]);
  } catch (error) {
    clearTimeout(timer);
    return null;
  }
}

const TRANSLATE_BATCH = 10;

// 화면에 보여 줄 모든 기사 제목을 한글로 바꿔 item.title 에 넣고, 원문은 item.original 에 남깁니다.
async function localize(blocks) {
  const queue = [];
  for (const block of blocks) {
    for (const item of block.items) {
      item.original = item.title;
      if (!HANGUL.test(item.title)) {
        queue.push(item);
      }
    }
  }
  for (let index = 0; index < queue.length; index += TRANSLATE_BATCH) {
    const slice = queue.slice(index, index + TRANSLATE_BATCH);
    const titles = slice.map((item) => item.title);
    const translated = await translateTitles(titles);
    if (!translated) {
      continue;
    }
    for (let position = 0; position < slice.length; position += 1) {
      const text = translated[position];
      if (text && HANGUL.test(text)) {
        slice[position].title = text;
      }
    }
  }
  return blocks;
}

async function buildGroups() {
  const html = await fetchText(HOME_URL, 3);
  const blocks = dedupe(parseHome(html));
  const total = blocks.reduce((sum, block) => sum + block.items.length, 0);
  if (total < 4) {
    throw new Error("야후파이낸스 첫 화면에서 기사를 충분히 읽지 못했습니다(" + total + "건).");
  }
  await localize(blocks);
  return [
    {
      id: "yahoo",
      name: "야후파이낸스",
      url: HOME_URL,
      blocks: blocks,
    },
  ];
}

module.exports = async function handler(request, response) {
  const stamp = new Date();
  try {
    const groups = await buildGroups();
    const payload = {
      updated: kstStamp(stamp),
      updatedLabel: kstStamp(stamp),
      source: "Yahoo Finance",
      groups: groups,
    };
    lastGood = payload;
    response.setHeader("Content-Type", "application/json; charset=utf-8");
    // 5분은 CDN 이 그대로 주고, 그 뒤 30분은 옛 값을 먼저 보여 주며 새로 받습니다.
    response.setHeader("Cache-Control", "public, s-maxage=300, stale-while-revalidate=1800");
    response.status(200).send(JSON.stringify(payload));
  } catch (error) {
    response.setHeader("Content-Type", "application/json; charset=utf-8");
    if (lastGood) {
      response.setHeader("Cache-Control", "public, s-maxage=60, stale-while-revalidate=1800");
      response.status(200).send(JSON.stringify(lastGood));
      return;
    }
    response.setHeader("Cache-Control", "no-store");
    response.status(502).send(JSON.stringify({ error: String((error && error.message) || error) }));
  }
};

// 검증용: 첫 화면 파서만 따로 시험할 수 있게 열어 둡니다.
module.exports.parseHome = parseHome;
module.exports.parseItem = parseItem;
module.exports.relativeLabel = relativeLabel;
