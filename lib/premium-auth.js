/*
 * 프리미엄 잠금 검증 헬퍼 (Vercel 서버리스 함수 전용)
 *
 * 이 파일은 서버에서만 실행됩니다. 브라우저로는 아무 값도 내려가지 않습니다.
 * (정적 파일로도 배포되지만 안에는 비밀번호도 키도 없습니다. 값은 Vercel 환경변수에만 있습니다.)
 *
 * 환경변수
 *   PREMIUM_PASS_HASH      = scrypt$N$r$p$<saltHex>$<keyHex>   (make_premium_env.py 가 만들어 줍니다)
 *   PREMIUM_SESSION_SECRET = 64자리 16진수 (세션 쿠키 HMAC 서명 키)
 *
 * 세션 쿠키 (HttpOnly 라서 자바스크립트에서 읽을 수 없습니다)
 *   이름: hp_session
 *   값  : <만료시각ms>.<비번지문>.<HMAC-SHA256(앞 두 값)>
 *   - 비번지문 = sha256(PREMIUM_PASS_HASH) 앞 8자리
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

function configured() {
  return Boolean(parseHash(envHash())) && envSecret().length >= 32;
}

// 입력한 비밀번호를 scrypt 로 파생시켜 저장된 해시와 비교합니다 (타이밍 안전 비교).
function verifyPassword(input) {
  const spec = parseHash(envHash());
  if (!spec) {
    return false;
  }
  const text = String(input == null ? "" : input);
  if (!text || text.length > 200) {
    return false;
  }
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

function fingerprint() {
  return crypto.createHash("sha256").update(envHash()).digest("hex").slice(0, 8);
}

function sign(payload) {
  return crypto.createHmac("sha256", envSecret()).update(payload).digest("hex");
}

function createSession() {
  const expiresAt = Date.now() + sessionDays() * 86400000;
  const payload = expiresAt + "." + fingerprint();
  return { token: payload + "." + sign(payload), expiresAt: expiresAt };
}

function verifySession(token) {
  const text = String(token || "");
  const parts = text.split(".");
  if (parts.length !== 3) {
    return false;
  }
  const expiresAt = Number(parts[0]);
  if (!Number.isFinite(expiresAt) || expiresAt <= Date.now()) {
    return false;
  }
  if (!configured() || parts[1] !== fingerprint()) {
    return false;
  }
  const expected = sign(expiresAt + "." + parts[1]);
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
  configured: configured,
  verifyPassword: verifyPassword,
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
