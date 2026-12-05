/*
 * 프리미엄 잠금 검증 헬퍼 (Vercel 서버리스 함수 전용)
 *
 * 이 파일은 서버에서만 실행됩니다. 브라우저로는 아무 값도 내려가지 않습니다.
 * (정적 파일로도 배포되지만 안에는 비밀번호도 키도 없습니다. 값은 Vercel 환경변수에만 있습니다.)
 *
 * 비밀번호를 아는 곳 (위에서부터 먼저 맞는 것을 씁니다)
 *   1) PREMIUM_PASS_HASH      = scrypt$N$r$p$<saltHex>$<keyHex>  (make_premium_env.py 가 만들어 줍니다)
 *   2) premium_pass 표        = 예전 평문. 환경변수를 아직 못 넣었을 때를 위한 대체 경로.
 *                               **서버가 읽어서 비교만** 하고 브라우저로는 절대 내보내지 않습니다.
 *   PREMIUM_SESSION_SECRET = 64자리 16진수 (세션 쿠키 HMAC 서명 키, 없으면 1)/2) 값에서 파생)
 *
 * 세션 쿠키 (HttpOnly 라서 자바스크립트에서 읽을 수 없습니다)
 *   이름: hp_session
 *   값  : <만료시각ms>.<비번지문>.<HMAC-SHA256(앞 두 값)>
 *   - 비번지문 = sha256(비밀 재료) 앞 8자리
 *     → 비밀번호를 바꾸면 지문이 달라져 기존 세션이 자동으로 모두 무효가 됩니다.
 *   - HttpOnly · Secure · SameSite=Lax · Path=/
 *
 * 비밀번호는 절대 응답에 담지 않습니다. 성공/실패 여부만 돌려줍니다.
 */
const crypto = require("crypto");

const SESSION_COOKIE = "hp_session";
const DEFAULT_DAYS = 30;
const MAX_FAILS = 8; // 같은 IP가 10분에 8번 실패하면 잠금
const GLOBAL_FAILS = 300; // 전체 실패가 10분에 300번이면 잠금 (분산 대입 방어)
const WINDOW_MS = 10 * 60 * 1000;

function envHash() {
  return String(process.env.PREMIUM_PASS_HASH || "").trim();
}

function envSecret() {
  return String(process.env.PREMIUM_SESSION_SECRET || "").trim();
}

function sessionDays() {
  const days = Number(process.env.PREMIUM_SESSION_DAYS || DEFAULT_DAYS);
  return Number.isFinite(days) && days > 0 && days <= 365 ? days : DEFAULT_DAYS;
}

function maxAgeSeconds() {
  return Math.round(sessionDays() * 86400);
}

// PREMIUM_PASS_HASH 문자열을 해석합니다. 형식이 어긋나면 null.
function parseHash(raw) {
  const parts = String(raw || "").split("$");
  if (parts.length !== 6 || parts[0] !== "scrypt") {
    return null;
  }
  const n = Number(parts[1]);
  const r = Number(parts[2]);
  const p = Number(parts[3]);
  if (!Number.isFinite(n) || !Number.isFinite(r) || !Number.isFinite(p)) {
    return null;
  }
  if (n < 1024 || n > 1048576 || r < 1 || r > 32 || p < 1 || p > 16) {
    return null;
  }
  const salt = Buffer.from(parts[4], "hex");
  const key = Buffer.from(parts[5], "hex");
  if (salt.length < 8 || key.length < 16) {
    return null;
  }
  return { n: n, r: r, p: p, salt: salt, key: key };
}

// ── 비밀 재료(material) ───────────────────────────────────────────────
//  1순위  PREMIUM_PASS_HASH  : scrypt 해시 (권장)
//  2순위  premium_pass 표    : 예전 평문. **서버에서만** 읽고 브라우저로는 내보내지 않습니다.
//         → 환경변수를 아직 넣지 않아도 회원들이 지금 쓰는 비밀번호로 그대로 들어올 수 있게 한 장치.
//         → PREMIUM_PASS_HASH 를 넣는 순간 2순위는 영원히 쓰이지 않습니다(자동 전환).
const LEGACY_TTL_MS = 60000;
let legacyCache = { at: 0, pass: "" };

function legacyUrl() {
  return String(process.env.SUPABASE_URL || "https://vlvblacfffkalojefjwp.supabase.co").replace(/\/+$/, "");
}

function legacyKey() {
  return String(process.env.SUPABASE_ANON_KEY || "sb_publishable_C4BZUGCN_QyMZkVe3PIysQ_ZkqosPCL");
}

// 예전 표에서 지금 쓰는 비밀번호를 읽습니다 (60초 메모리 캐시). 못 읽으면 "".
async function legacyPass() {
  if (legacyCache.pass && Date.now() - legacyCache.at < LEGACY_TTL_MS) {
    return legacyCache.pass;
  }
  const key = legacyKey();
  const controller = new AbortController();
  const timer = setTimeout(function () {
    controller.abort();
  }, 5000);
  try {
    const response = await fetch(
      legacyUrl() + "/rest/v1/premium_pass?select=pass&order=created_at.desc&limit=1",
      {
        headers: { apikey: key, Authorization: "Bearer " + key },
        signal: controller.signal,
        cache: "no-store",
      }
    );
    if (!response.ok) {
      return "";
    }
    const rows = await response.json();
    const pass = rows && rows[0] && rows[0].pass ? String(rows[0].pass) : "";
    if (pass) {
      legacyCache = { at: Date.now(), pass: pass };
    }
    return pass;
  } catch (error) {
    return "";
  } finally {
    clearTimeout(timer);
  }
}

// 지금 유효한 비밀 재료. 해시가 있으면 "h:<해시>", 없으면 "l:<평문>", 둘 다 없으면 "".
async function material() {
  const spec = parseHash(envHash());
  if (spec) {
    return "h:" + envHash();
  }
  const pass = await legacyPass();
  return pass ? "l:" + pass : "";
}

function fingerprintOf(unit) {
  return crypto.createHash("sha256").update(unit).digest("hex").slice(0, 8);
}

// 서명 키: 환경변수가 있으면 그것, 없으면 재료에서 파생(임시). 재료가 바뀌면 세션도 끊깁니다.
function secretOf(unit) {
  const env = envSecret();
  if (env.length >= 32) {
    return env;
  }
  return crypto.createHash("sha256").update("hans-premium-session|" + unit).digest("hex");
}

function sign(payload, secret) {
  return crypto.createHmac("sha256", secret).update(payload).digest("hex");
}

// 길이가 달라도 안전하게 비교합니다.
function safeEqual(a, b) {
  const left = crypto.createHash("sha256").update(String(a)).digest();
  const right = crypto.createHash("sha256").update(String(b)).digest();
  return crypto.timingSafeEqual(left, right);
}

function scryptMatch(text, spec) {
  let derived;
  try {
    derived = crypto.scryptSync(text, spec.salt, spec.key.length, {
      N: spec.n,
      r: spec.r,
      p: spec.p,
      maxmem: 256 * 1024 * 1024,
    });
  } catch (error) {
    return false;
  }
  if (derived.length !== spec.key.length) {
    return false;
  }
  return crypto.timingSafeEqual(derived, spec.key);
}

// 쓸 수 있는 상태인가 (환경변수 또는 예전 표를 읽을 수 있는가)
async function ready() {
  return Boolean(await material());
}

// 지금 어느 재료를 쓰고 있는지 (배포 점검용, 비밀 값은 아닙니다)
//   "hash"   = PREMIUM_PASS_HASH 로 동작 → DB 를 안 읽습니다. 표를 잠가도 됩니다.
//   "legacy" = 예전 표에서 읽는 중 → **표를 지우면 로그인이 503 이 됩니다.**
//   "off"    = 둘 다 없음 → 로그인 불가(503)
async function mode() {
  if (parseHash(envHash())) {
    return "hash";
  }
  return (await legacyPass()) ? "legacy" : "off";
}

// "ok" | "deny" | "unavailable"(확인 자체를 못 함 → 503)
async function verifyPass(input) {
  const text = String(input == null ? "" : input);
  if (!text || text.length > 200) {
    return "deny";
  }
  const spec = parseHash(envHash());
  if (spec) {
    return scryptMatch(text, spec) ? "ok" : "deny";
  }
  const expected = await legacyPass();
  if (!expected) {
    return "unavailable";
  }
  return safeEqual(text, expected) ? "ok" : "deny";
}

async function createSession() {
  const unit = await material();
  if (!unit) {
    return null;
  }
  const expiresAt = Date.now() + sessionDays() * 86400000;
  const payload = expiresAt + "." + fingerprintOf(unit);
  return { token: payload + "." + sign(payload, secretOf(unit)), expiresAt: expiresAt };
}

async function verifySession(token) {
  const text = String(token || "");
  const parts = text.split(".");
  if (parts.length !== 3) {
    return false;
  }
  const expiresAt = Number(parts[0]);
  if (!Number.isFinite(expiresAt) || expiresAt <= Date.now()) {
    return false;
  }
  const unit = await material();
  if (!unit || parts[1] !== fingerprintOf(unit)) {
    return false;
  }
  const expected = sign(expiresAt + "." + parts[1], secretOf(unit));
  const given = parts[2];
  if (given.length !== expected.length) {
    return false;
  }
  try {
    return crypto.timingSafeEqual(Buffer.from(given, "hex"), Buffer.from(expected, "hex"));
  } catch (error) {
    return false;
  }
}

function cookieHeader(token) {
  return (
    SESSION_COOKIE + "=" + token + "; Path=/; HttpOnly; Secure; SameSite=Lax; " +
    "Max-Age=" + maxAgeSeconds()
  );
}

// 요청 헤더의 Cookie 에서 세션 토큰만 꺼냅니다. (Vercel req.cookies 없이도 동작)
function tokenFromRequest(request) {
  const headers = (request && request.headers) || {};
  const raw = String(headers.cookie || headers.Cookie || "");
  if (!raw) {
    return "";
  }
  const items = raw.split(";");
  for (let i = 0; i < items.length; i += 1) {
    const pair = items[i].trim();
    const at = pair.indexOf("=");
    if (at > 0 && pair.slice(0, at) === SESSION_COOKIE) {
      return pair.slice(at + 1).trim();
    }
  }
  return "";
}

function clientIp(request) {
  const headers = (request && request.headers) || {};
  const forwarded = String(headers["x-forwarded-for"] || headers["x-real-ip"] || "");
  const first = forwarded ? forwarded.split(",")[0].trim() : "";
  return first ? first.slice(0, 64) : "unknown";
}

// ── 실패 제한 (함수 인스턴스 메모리 기준, 최선 노력) ──────────────────
const fails = new Map();
let globalFails = [];

function pruneFail(ip) {
  const now = Date.now();
  const stamps = (fails.get(ip) || []).filter(function (at) {
    return now - at < WINDOW_MS;
  });
  if (stamps.length) {
    fails.set(ip, stamps);
  } else {
    fails.delete(ip);
  }
  globalFails = globalFails.filter(function (at) {
    return now - at < WINDOW_MS;
  });
  return stamps;
}

// 잠겨 있으면 남은 초를, 아니면 0 을 돌려줍니다.
function retryAfter(ip) {
  const stamps = pruneFail(ip);
  if (stamps.length >= MAX_FAILS || globalFails.length >= GLOBAL_FAILS) {
    const pool = stamps.length ? stamps : globalFails;
    let oldest = pool[0];
    for (let i = 1; i < pool.length; i += 1) {
      if (pool[i] < oldest) {
        oldest = pool[i];
      }
    }
    return Math.max(1, Math.round((WINDOW_MS - (Date.now() - oldest)) / 1000));
  }
  return 0;
}

function noteFail(ip) {
  pruneFail(ip);
  const stamps = fails.get(ip) || [];
  stamps.push(Date.now());
  fails.set(ip, stamps);
  globalFails.push(Date.now());
  if (fails.size > 5000) {
    fails.clear();
  }
}

function clearFails(ip) {
  fails.delete(ip);
}

module.exports = {
  SESSION_COOKIE: SESSION_COOKIE,
  ready: ready,
  mode: mode,
  verifyPass: verifyPass,
  createSession: createSession,
  verifySession: verifySession,
  cookieHeader: cookieHeader,
  tokenFromRequest: tokenFromRequest,
  clientIp: clientIp,
  retryAfter: retryAfter,
  noteFail: noteFail,
  clearFails: clearFails,
  maxAgeSeconds: maxAgeSeconds,
};
