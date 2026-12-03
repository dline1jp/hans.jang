/*
 * 방문자 카운터 API (Vercel 서버리스 함수)
 *
 * 왜 서버를 거치게 바꿨나:
 *   기존에는 방문자의 브라우저가 hitscounter.dev 를 직접 불렀습니다. 그런데
 *   1) 광고 차단기·방화벽·브라우저 정책 때문에 그 요청이 조용히 실패하면
 *      그 방문은 영영 집계되지 않고(서버 로그에도 안 남음),
 *   2) 서비스가 잠깐 죽으면 화면에는 "오늘 방문 0명"이 그대로 떠 버립니다.
 *   (2026-12-03 실제로 하루 종일 0명으로 보였습니다)
 *   그래서 집계는 우리 서버에서 하고, 두 곳(hitscounter.dev + abacus)에
 *   동시에 기록합니다. 한쪽이 죽어도 0명으로 보이지 않게 하기 위해서입니다.
 *
 * - GET /api/visits         : 읽기만 (JSON)
 * - GET /api/visits?hit=1   : 오늘 처음 온 브라우저만 +1 (브라우저가 하루 한 번 호출)
 * - "오늘"의 기준은 한국 시간(Asia/Seoul)이고, 날짜는 이 서버가 직접 계산합니다.
 *   (외부 서비스의 날짜 묶음 방식이 바뀌어도 화면이 0명이 되지 않습니다)
 * - 응답: { ok, date, today, total, sources:{ hitscounter:{ok,today,total}, abacus:{ok,today} } }
 * - 캐시 금지: 항상 최신 숫자를 읽습니다.
 */

const SITE = "https://hansjang.com/";
const TZ = "Asia/Seoul";

const HC_HIT =
  "https://hitscounter.dev/api/hit?url=" +
  encodeURIComponent(SITE) +
  "&label=visits&tz=" +
  encodeURIComponent(TZ);
const HC_HISTORY = "https://hitscounter.dev/api/history?url=" + encodeURIComponent(SITE);

const ABACUS = "https://abacus.jasoncameron.dev";
const ABACUS_NS = "hansjang-com";

const TIMEOUT_MS = 4500;

const HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " +
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
  Accept: "application/json,text/plain,*/*",
};

/* 오늘 날짜(한국 시간)를 YYYY-MM-DD 로 */
function kstToday() {
  const d = new Date(Date.now() + 9 * 60 * 60 * 1000);
  const m = String(d.getUTCMonth() + 1).padStart(2, "0");
  const day = String(d.getUTCDate()).padStart(2, "0");
  return d.getUTCFullYear() + "-" + m + "-" + day;
}

async function getJson(url, asJson) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(url, { headers: HEADERS, signal: ctl.signal });
    if (!res.ok) {
      const err = new Error("HTTP " + res.status);
      err.status = res.status;
      throw err;
    }
    if (asJson === false) {
      await res.text();
      return null;
    }
    return await res.json();
  } finally {
    clearTimeout(timer);
  }
}

/* 1순위: hitscounter.dev — 전체 방문수(total)까지 알려 줍니다. */
async function hitscounter(hit, date) {
  if (hit) {
    /* 조회수 +1 (응답은 배지 SVG 라서 본문은 버립니다) */
    await getJson(HC_HIT, false);
  }
  const json = await getJson(HC_HISTORY + "&_=" + Date.now());
  const rows = Array.isArray(json && json.history) ? json.history : [];
  let today = Number(json && json.today_hits) || 0;
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    if (row && row.hit_date === date) today = Math.max(today, Number(row.hit_count) || 0);
  }
  return { ok: true, today: today, total: Number(json && json.total_hits) || 0 };
}

/* 2순위: abacus — 날짜별 키(visits-YYYY-MM-DD)로 세므로 "오늘"이 정확합니다. */
async function abacus(hit, date) {
  const key = "visits-" + date;
  if (!hit) {
    try {
      const json = await getJson(ABACUS + "/get/" + ABACUS_NS + "/" + key);
      return { ok: true, today: Number(json && json.value) || 0 };
    } catch (e) {
      /* 키가 아직 없으면(오늘 첫 방문 전) 404 → 0명 */
      if (e && e.status === 404) return { ok: true, today: 0 };
      throw e;
    }
  }
  const json = await getJson(ABACUS + "/hit/" + ABACUS_NS + "/" + key);
  return { ok: true, today: Number(json && json.value) || 0 };
}

module.exports = async function handler(req, res) {
  let hit = false;
  try {
    const url = new URL(req.url, "https://hansjang.com");
    hit = url.searchParams.get("hit") === "1";
  } catch (e) {}

  const date = kstToday();

  const [primary, fallback] = await Promise.all([
    hitscounter(hit, date).catch((e) => ({ ok: false, today: 0, total: 0, error: String(e && e.message) })),
    abacus(hit, date).catch((e) => ({ ok: false, today: 0, error: String(e && e.message) })),
  ]);

  const body = {
    ok: primary.ok || fallback.ok,
    date: date,
    today: Math.max(primary.today || 0, fallback.today || 0),
    total: primary.total || 0,
    sources: { hitscounter: primary, abacus: fallback },
  };

  res.statusCode = 200;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store, max-age=0");
  res.end(JSON.stringify(body));

  console.log("[visits]", date, hit ? "hit" : "read", JSON.stringify(body));
};
