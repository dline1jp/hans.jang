/*
 * 프리미엄 잠금 — 서버 쪽 비밀번호 확인.
 *
 * 브라우저는 비밀번호를 여기로 보내기만 하고, 확인은 이 함수 안에서만 일어납니다.
 * 맞으면 HttpOnly 세션 쿠키(hp_session)를 심고 { ok: true } 만 돌려줍니다.
 * 비밀번호·해시·키는 어떤 경우에도 응답에 담기지 않습니다.
 *
 * 필요한 환경변수(Vercel → Settings → Environment Variables):
 *   PREMIUM_PASS_HASH      make_premium_env.py 가 만든 scrypt 해시
 *   PREMIUM_SESSION_SECRET 64자리 16진수 서명 키
 *
 * 응답
 *   200 { ok:true,  expires }      비밀번호 일치 → 쿠키 발급
 *   400 { ok:false, error:"pass" } 비밀번호를 안 보냄
 *   401 { ok:false, error:"deny" } 불일치
 *   405 { ok:false, error:"method" }
 *   429 { ok:false, error:"rate", retryAfter } 실패 반복
 *   503 { ok:false, configured:false }  환경변수 미설정
 */
const auth = require("../lib/premium-auth");

function sleep(ms) {
  return new Promise(function (resolve) {
    setTimeout(resolve, ms);
  });
}

function passOf(request) {
  let body = null;
  try {
    body = request.body;
  } catch (error) {
    return "";
  }
  if (typeof body === "string") {
    try {
      body = JSON.parse(body);
    } catch (error) {
      return "";
    }
  }
  if (!body || typeof body !== "object") {
    return "";
  }
  const pass = body.pass != null ? body.pass : body.password;
  return typeof pass === "string" ? pass : "";
}

module.exports = async function handler(request, response) {
  response.setHeader("Content-Type", "application/json; charset=utf-8");
  response.setHeader("Cache-Control", "no-store, max-age=0");
  response.setHeader("X-Robots-Tag", "noindex");

  const method = String((request && request.method) || "GET").toUpperCase();
  if (method !== "POST") {
    response.setHeader("Allow", "POST");
    response.statusCode = 405;
    response.end(JSON.stringify({ ok: false, error: "method" }));
    return;
  }

  if (!(await auth.ready())) {
    console.log("[premium-login] 비밀번호를 확인할 수단 없음: PREMIUM_PASS_HASH 또는 premium_pass 표");
    response.statusCode = 503;
    response.end(JSON.stringify({ ok: false, configured: false, error: "unconfigured" }));
    return;
  }

  const ip = auth.clientIp(request);
  const wait = auth.retryAfter(ip);
  if (wait > 0) {
    response.setHeader("Retry-After", String(wait));
    response.statusCode = 429;
    response.end(JSON.stringify({ ok: false, error: "rate", retryAfter: wait }));
    return;
  }

  const pass = passOf(request);
  if (!pass) {
    response.statusCode = 400;
    response.end(JSON.stringify({ ok: false, error: "pass" }));
    return;
  }

  const verdict = await auth.verifyPass(pass);
  if (verdict === "unavailable") {
    console.log("[premium-login] 비밀번호를 읽지 못했습니다(설정/DB)");
    response.statusCode = 503;
    response.end(JSON.stringify({ ok: false, configured: false, error: "unconfigured" }));
    return;
  }

  if (verdict !== "ok") {
    auth.noteFail(ip);
    await sleep(350); // 대입 속도를 늦춥니다
    console.log("[premium-login] 불일치", ip);
    response.statusCode = 401;
    response.end(JSON.stringify({ ok: false, error: "deny" }));
    return;
  }

  const session = await auth.createSession();
  if (!session) {
    response.statusCode = 503;
    response.end(JSON.stringify({ ok: false, configured: false, error: "unconfigured" }));
    return;
  }

  auth.clearFails(ip);
  response.setHeader("Set-Cookie", auth.cookieHeader(session.token));
  response.statusCode = 200;
  response.end(JSON.stringify({ ok: true, expires: session.expiresAt }));
  console.log("[premium-login] 통과", ip);
};
