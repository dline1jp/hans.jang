/*
 * 미국 증시 기사 본문 번역 API (Vercel 서버리스 함수)
 *
 * 왜 필요한가:
 *   Premium/news/article.html 은 지금까지 news-articles.json(매시간 깃허브 액션이
 *   미리 번역해 둔 본문)에 있는 기사만 한글로 보여 줬습니다. 그래서 실시간 톱에서
 *   방금 뜬 기사를 누르면 "본문 번역이 아직 준비되지 않았습니다" 만 나왔습니다.
 *   이 함수는 기사를 누른 그 순간 서버가 원문을 읽어 문단별로 한글로 바꿔 줍니다.
 *   (브라우저에서는 CORS 때문에 야후 기사를 직접 읽을 수 없습니다)
 *
 * - 입력: GET /api/article?u=<기사 주소>
 *   주소는 사이트가 이미 모아 오는 매체(아래 ALLOWED_HOSTS: 야후파이낸스·모틀리풀·
 *   트레피스·스탁트위츠 등)만 받습니다. (남의 서버를 대신 읽어 주는 통로가 되지 않도록)
 * - 하는 일
 *   1) 기사 HTML 을 받아 <h1> 제목·바이라인·대표 이미지·본문 문단을 뽑고
 *   2) 제목+문단을 구글 번역(clients5)에 여러 개씩 묶어 POST 로 보내 한글로 바꿉니다.
 *   3) 번역이 막히면 영문 본문(raw)을 그대로 돌려주어 화면이 비지 않게 합니다.
 * - 응답: { url, title, originalTitle, source, byline, image, updated,
 *           paras:[한글 문단], raw:[영문 문단], translated }
 * - 본문은 한 번 번역하면 거의 바뀌지 않으므로 1일 CDN 캐시 + 7일 stale 을 씁니다.
 * - 프리미엄 전용: 페이지가 localStorage 의 비밀번호를 X-Premium-Pass 헤더로 보냅니다.
 *   (gate.js 와 같은 premium_pass 표에서 확인하고, 확인이 불가능하면 통과시킵니다)
 */

const TRANSLATE_URL = "https://clients5.google.com/translate_a/t";
// 한 곳이 막히면 같은 방식으로 다른 주소도 시도합니다.
const TRANSLATE_HOSTS = [TRANSLATE_URL, "https://translate.googleapis.com/translate_a/t"];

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

// 비밀번호 확인용 (gate.js 와 같은 Supabase 표·키)
const SUPABASE_URL = "https://vlvblacfffkalojefjwp.supabase.co";
const SUPABASE_ANON_KEY = "sb_publishable_C4BZUGCN_QyMZkVe3PIysQ_ZkqosPCL";

const KST_OFFSET_MS = 9 * 60 * 60 * 1000;
const HANGUL = /[\uAC00-\uD7A3]/;

// 본문에서 잘라낼 구간의 끝 표시. 기사 끝(관련 기사·댓글)은 번역하지 않습니다.
const STOPS = ['class="article-footer', "</article>", "<footer", 'data-testid="article-comments"'];

// 한 문단이 너무 길면 번역기가 잘라 버리므로 문장 단위로 나눠 보냅니다.
const MAX_PIECE = 1200;
const MAX_URL_CHARS = 8000; // 한 번에 보내는 q 길이 합(주소 길이) 상한 — 구글은 1만 자까지 받습니다
const MAX_ITEMS = 10; // 한 번에 보낼 문단 수
const MAX_PARAS = 20; // 번역할 최대 문단 수 (함수 실행 시간 10초 안에 끝나도록)
const MAX_CHARS = 7000;
const MIN_PARA = 40; // 이보다 짧은 줄은 캡션·버튼 글자로 보고 건너뜁니다.

// 본문이 아닌 안내 문구·광고 줄. (매체마다 표현이 달라 아는 것만 걸러 냅니다)
const NOISE =
  /^(read more|more from|related|advertisement|advertise|photo|image|credit:|story continues|subscribe|sign up|sign in|log in|share|share on|summarize|key points|terms of|privacy|follow us|download the|get the|listen to|stock advisor|the motley fool|fool\.com|by\s+[A-Z][\w.'-]+\s+[A-Z][\w.'-]+.*\b(19|20)\d{2}\b)/i;

// 본문이 끝나는 줄(저작권·광고·연락처·기자 소개). 이 줄을 만나면 문단 모으기를 멈춥니다.
const STOP_LINE =
  /^(©|copyright|all rights reserved|disclosure|stocktwits, inc|the motley fool|this article was originally|if you have (any )?questions?|for (any )?questions|questions? or corrections|contact\b|follow\b|when our analyst team|\*?stock advisor)/i;

// "Sam Daodu is a crypto analyst and the editor of ..." 처럼 끝에 붙는 기자 소개 줄.
const BIO_LINE =
  /^[A-Z][\w.'-]+\s+[A-Z][\w.'-]+\s+is\s+(a|an|the)\s+[^.]{0,80}(editor|analyst|writer|reporter|correspondent|columnist)/;

// '다음 기사' 링크에 붙는 화살표(› »)로 끝나는 줄은 본문이 아닙니다.
const LINK_PROMO = /[›»]\s*$/;

// 번역 결과를 잠깐 들고 있어, 같은 기사를 다시 열면 바로 돌려줍니다.
const memo = new Map();
const MEMO_MAX = 40;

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
// (문장 안의 링크 <a> 는 글자 사이에 끼어 있으므로 공백 대신 그냥 붙여 줍니다)
function textOf(html) {
  return decodeEntities(
    String(html)
      .replace(/<\/?a\b[^>]*>/gi, "")
      .replace(/<[^>]*>/g, " ")
  )
    .replace(/\s+/g, " ")
    .trim();
}

function pad2(value) {
  return ("0" + value).slice(-2);
}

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

// 요청에서 값 하나를 꺼냅니다. (Vercel 은 req.query 를 채워 주지만, 직접 파싱해도 되게)
function queryOf(request, name) {
  const fromQuery = request && request.query && request.query[name];
  if (typeof fromQuery === "string" && fromQuery) {
    return fromQuery;
  }
  const raw = String((request && request.url) || "");
  const index = raw.indexOf("?");
  if (index < 0) {
    return "";
  }
  return new URLSearchParams(raw.slice(index + 1)).get(name) || "";
}

function headerOf(request, name) {
  const headers = (request && request.headers) || {};
  const value = headers[name] || headers[name.toLowerCase()];
  return typeof value === "string" ? value : "";
}

// '오늘의 미국증시 핫이슈'·'주요 뉴스'가 모아 오는 매체만 받습니다.
// (아무 주소나 받으면 남의 서버를 대신 읽어 주는 통로가 되므로 목록으로 막습니다)
const ALLOWED_HOSTS = [
  "yahoo.com", // finance.yahoo.com 등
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
];

function hostAllowed(host) {
  const name = String(host || "").toLowerCase();
  return ALLOWED_HOSTS.some(function (allowed) {
    return name === allowed || name.endsWith("." + allowed);
  });
}

// 번역할 기사 주소인지 확인합니다. (모아 오는 매체가 아니면 null)
function articleUrl(raw) {
  let parsed;
  try {
    parsed = new URL(String(raw || ""));
  } catch (error) {
    return null;
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    return null;
  }
  if (!hostAllowed(parsed.hostname)) {
    return null;
  }
  return parsed.toString();
}

// 매체 이름을 못 읽었을 때 화면에 보여 줄 주소(www 는 뗍니다).
function hostOf(url) {
  try {
    return new URL(String(url || "")).hostname.replace(/^www\./i, "");
  } catch (error) {
    return "";
  }
}

async function fetchHtml(url) {
  let lastError = null;
  for (let attempt = 0; attempt < 2; attempt += 1) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(url, { headers: HEADERS, signal: controller.signal });
      clearTimeout(timer);
      if (response.status === 429 || response.status >= 500) {
        lastError = new Error("HTTP " + response.status);
        await sleep(700 * (attempt + 1));
        continue;
      }
      if (!response.ok) {
        throw new Error("HTTP " + response.status);
      }
      return await response.text();
    } catch (error) {
      clearTimeout(timer);
      lastError = error;
      await sleep(500 * (attempt + 1));
    }
  }
  throw new Error("기사를 읽지 못했습니다: " + ((lastError && lastError.message) || lastError));
}

function metaContent(html, property) {
  const pattern = new RegExp(
    '<meta[^>]+(?:property|name)="' + property + '"[^>]+content="([^"]*)"',
    "i"
  );
  const match = pattern.exec(html);
  return match ? decodeEntities(match[1]) : "";
}

function extractTitle(html) {
  const heading = /<h1\b[^>]*>([\s\S]*?)<\/h1\s*>/i.exec(html);
  const fromHeading = heading ? textOf(heading[1]) : "";
  return fromHeading || metaContent(html, "og:title");
}

// "Updated Mon, November 30, 2026 at 1:39 PM EST" 처럼 사람 이름이 아니라
// 날짜만 적힌 줄은 화면에 함께 보여 줄 필요가 없어 건너뜁니다.
const DATE_LINE = /(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}/i;

function extractByline(html) {
  const byline = /<div class="byline[^"]*"[^>]*>([\s\S]{0,600}?)<\/div>/i.exec(html);
  if (!byline) {
    return "";
  }
  const text = textOf(byline[1]).replace(/\s*\d+\s*min read\s*$/i, "").trim().slice(0, 160);
  if (!text || DATE_LINE.test(text) || /^updated\b/i.test(text)) {
    return "";
  }
  return text;
}

// 문단 태그를 훑어 본문으로 볼 만한 줄만 골라냅니다.
function collectParas(markup) {
  const paras = [];
  const seen = new Set();
  let chars = 0;
  const paraRe = /<p\b[^>]*>([\s\S]*?)<\/p\s*>/gi;
  let match;
  while ((match = paraRe.exec(markup)) !== null) {
    const text = textOf(match[1]);
    // 저작권·연락처·기자 소개 줄을 만나면 거기서 멈춥니다. 다만 본문이 나오기 전의
    // 사진 출처·저작권 표시는 그냥 건너뜁니다. (기사 맨 앞에 © 표시가 붙는 매체가 있습니다)
    if (STOP_LINE.test(text) || BIO_LINE.test(text)) {
      if (paras.length >= 2) {
        break;
      }
      continue;
    }
    if (text.length < MIN_PARA || NOISE.test(text) || LINK_PROMO.test(text)) {
      continue;
    }
    const key = text.slice(0, 120);
    if (seen.has(key)) {
      continue;
    }
    if (paras.length >= MAX_PARAS || chars + text.length > MAX_CHARS) {
      break;
    }
    seen.add(key);
    chars += text.length;
    paras.push(text);
  }
  return paras;
}

// 야후는 본문을 data-testid="article-body" 안에 그려 보내므로 그 구간만 잘라 씁니다.
function yahooChunk(html) {
  const start = html.indexOf('data-testid="article-body"');
  if (start < 0) {
    return "";
  }
  let end = html.length;
  for (const stop of STOPS) {
    const index = html.indexOf(stop, start);
    if (index > start) {
      end = Math.min(end, index);
    }
  }
  return html.slice(start, end);
}

const ARTICLE_TAG = /<article\b[\s\S]*?<\/article>/i;
const CAAS_BLOCK = /<div class="caas-body">([\s\S]*?)<\/div>\s*<\/div>/i;

// 기사 본문 문단을 뽑습니다.
// 매체마다 본문을 담는 그릇이 달라서(야후 article-body · 모틀리풀 caas-body ·
// 트레피스/더스트리트 <article>) 아는 그릇부터 차례로 확인하고,
// 두 문단 이상 나오는 곳을 본문으로 봅니다. 다 실패하면 페이지 전체에서 고릅니다.
function extractParas(html) {
  const tried = [];
  const chunk = yahooChunk(html);
  if (chunk) {
    tried.push(collectParas(chunk));
  }
  const article = ARTICLE_TAG.exec(html);
  if (article) {
    tried.push(collectParas(article[0]));
  }
  const caas = CAAS_BLOCK.exec(html);
  if (caas) {
    tried.push(collectParas(caas[1]));
  }
  for (const paras of tried) {
    if (paras.length >= 2) {
      return paras;
    }
  }
  if (tried.length && tried[0].length) {
    return tried[0];
  }
  return collectParas(html);
}

// 긴 문단을 번역기가 받아 주는 길이로 자릅니다.
function pieces(text) {
  if (text.length <= MAX_PIECE) {
    return [text];
  }
  const out = [];
  let rest = text;
  while (rest.length > MAX_PIECE) {
    const window = rest.slice(0, MAX_PIECE);
    let cut = Math.max(
      window.lastIndexOf(". "),
      window.lastIndexOf("! "),
      window.lastIndexOf("? ")
    );
    if (cut < MAX_PIECE * 0.5) {
      cut = MAX_PIECE - 1;
    }
    out.push(rest.slice(0, cut + 1).trim());
    rest = rest.slice(cut + 1).trim();
  }
  if (rest) {
    out.push(rest);
  }
  return out;
}

// 문단 여러 개를 한 번에 번역합니다. (주소에 q 를 여러 개 붙여 GET)
// POST 는 구글 쪽에서 429 로 막는 경우가 많아 GET 만 씁니다.
async function translateGet(base, texts) {
  const params = new URLSearchParams();
  params.set("client", "dict-chrome-ex");
  params.set("sl", "en");
  params.set("tl", "ko");
  for (const text of texts) {
    params.append("q", text);
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 9000);
  try {
    const response = await fetch(base + "?" + params.toString(), {
      headers: TRANSLATE_HEADERS,
      signal: controller.signal,
    });
    clearTimeout(timer);
    if (!response.ok) {
      return { rows: null, status: response.status };
    }
    const data = await response.json();
    if (!Array.isArray(data) || data.length !== texts.length) {
      return { rows: null, status: 0 };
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
    return { rows: rows, status: 200 };
  } catch (error) {
    clearTimeout(timer);
    return { rows: null, status: -1 };
  }
}

// 한 묶음을 번역합니다. 막히면(429·414 등) 더 잘게 쪼개 다시 시도합니다.
async function translateGroup(texts, depth) {
  for (const base of TRANSLATE_HOSTS) {
    const result = await translateGet(base, texts);
    if (result.rows) {
      return result.rows;
    }
    if (result.status === 429) {
      await sleep(600); // 잠시 쉬었다가 다음 주소로
    }
  }
  if (depth < 2 && texts.length > 1) {
    const middle = Math.ceil(texts.length / 2);
    const head = await translateGroup(texts.slice(0, middle), depth + 1);
    const tail = await translateGroup(texts.slice(middle), depth + 1);
    if (head && tail) {
      return head.concat(tail);
    }
  }
  return null;
}

// 순서대로 번역합니다. 한 묶음이라도 끝내 실패하면 null(영문 그대로 표시).
async function translateAll(texts) {
  const groups = [];
  let current = [];
  let size = 0;
  for (const text of texts) {
    const weight = encodeURIComponent(text).length + 8;
    if (current.length && (size + weight > MAX_URL_CHARS || current.length >= MAX_ITEMS)) {
      groups.push(current);
      current = [];
      size = 0;
    }
    current.push(text);
    size += weight;
  }
  if (current.length) {
    groups.push(current);
  }

  const out = [];
  for (const group of groups) {
    const rows = await translateGroup(group, 0);
    if (!rows || rows.length !== group.length) {
      return null;
    }
    for (let index = 0; index < group.length; index += 1) {
      const text = rows[index];
      out.push(text && HANGUL.test(text) ? text : group[index]);
    }
    await sleep(120); // 연달아 부르면 막히므로 조금씩 쉬어 갑니다.
  }
  return out;
}

// 제목과 문단을 한글로 바꿉니다. (긴 문단은 조각내어 번역한 뒤 다시 붙입니다)
async function localize(title, paras) {
  const items = paras.map(function (para) {
    return pieces(para);
  });
  const queue = [title];
  for (const parts of items) {
    for (const part of parts) {
      queue.push(part);
    }
  }
  const translated = await translateAll(queue);
  if (!translated) {
    return null;
  }
  const out = [];
  let cursor = 1;
  for (const parts of items) {
    out.push(translated.slice(cursor, cursor + parts.length).join(" ").trim());
    cursor += parts.length;
  }
  return { title: translated[0], paras: out };
}

function remember(url, payload) {
  if (memo.has(url)) {
    memo.delete(url);
  }
  memo.set(url, payload);
  while (memo.size > MEMO_MAX) {
    memo.delete(memo.keys().next().value);
  }
}


// 프리미엄 비밀번호 확인 (gate.js 와 같은 표). 확인이 불가능하면 통과시킵니다.
let passCache = { value: "", at: 0 };

async function premiumPass() {
  if (passCache.value && Date.now() - passCache.at < 300000) {
    return passCache.value;
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const response = await fetch(
      SUPABASE_URL + "/rest/v1/premium_pass?select=pass&order=created_at.desc&limit=1",
      {
        headers: { apikey: SUPABASE_ANON_KEY, Authorization: "Bearer " + SUPABASE_ANON_KEY },
        signal: controller.signal,
      }
    );
    clearTimeout(timer);
    if (!response.ok) {
      return null;
    }
    const rows = await response.json();
    const pass = rows && rows[0] && rows[0].pass;
    if (!pass) {
      return null;
    }
    passCache = { value: String(pass), at: Date.now() };
    return passCache.value;
  } catch (error) {
    clearTimeout(timer);
    return null;
  }
}

async function build(url) {
  const html = await fetchHtml(url);
  const title = extractTitle(html);
  const paras = extractParas(html);
  if (!title && !paras.length) {
    throw new Error("기사 본문을 찾지 못했습니다.");
  }
  const localized = await localize(title, paras);
  return {
    url: url,
    title: (localized && localized.title) || title,
    originalTitle: title,
    source: metaContent(html, "og:site_name") || hostOf(url) || "원문",
    byline: extractByline(html),
    image: metaContent(html, "og:image"),
    updated: kstStamp(new Date()),
    paras: (localized && localized.paras) || [],
    raw: localized ? [] : paras,
    translated: Boolean(localized),
  };
}

module.exports = async function handler(request, response) {
  const url = articleUrl(queryOf(request, "u") || queryOf(request, "url"));
  response.setHeader("Content-Type", "application/json; charset=utf-8");
  if (!url) {
    response.setHeader("Cache-Control", "no-store");
    response.status(400).send(JSON.stringify({ error: "번역할 기사 주소(?u=...)가 필요합니다." }));
    return;
  }

  // 프리미엄 비밀번호 확인 (확인이 안 되는 상황이면 그대로 진행합니다)
  // 주소(?pass=)로 받은 경우에만 CDN 캐시를 씁니다. (비밀번호별로 따로 캐시되도록)
  const queryPass = queryOf(request, "pass");
  const given = queryPass || headerOf(request, "x-premium-pass");
  const expected = await premiumPass();
  if (expected && given !== expected) {
    response.setHeader("Cache-Control", "no-store");
    response.status(403).send(JSON.stringify({ error: "프리미엄 전용입니다." }));
    return;
  }
  const cacheControl = queryPass
    ? "public, s-maxage=86400, stale-while-revalidate=604800"
    : "private, no-store";

  const cached = memo.get(url);
  if (cached) {
    response.setHeader("Cache-Control", cacheControl);
    response.status(200).send(JSON.stringify(cached));
    return;
  }

  try {
    const payload = await build(url);
    remember(url, payload);
    response.setHeader("Cache-Control", cacheControl);
    response.status(200).send(JSON.stringify(payload));
  } catch (error) {
    response.setHeader("Cache-Control", "no-store");
    response.status(502).send(JSON.stringify({ error: String((error && error.message) || error) }));
  }
};

// 검증용: 본문 파서만 따로 시험할 수 있게 열어 둡니다.
module.exports.extractParas = extractParas;
module.exports.extractTitle = extractTitle;
module.exports.extractByline = extractByline;
module.exports.articleUrl = articleUrl;

