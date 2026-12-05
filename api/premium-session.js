/*
 * 프리미엄 잠금 — 세션 확인.
 *
 * gate.js 가 페이지를 열 때마다 "이 브라우저는 프리미엄 세션을 갖고 있나?" 만 물어봅니다.
 * HttpOnly 쿠키는 자바스크립트가 읽을 수 없으므로, 확인은 이 함수가 대신 합니다.
 *
 * 응답
 *   200 { ok:true,  expires }  세션 유효
 *   401 { ok:false }           세션 없음/만료/위조
 *   503 { ok:false, configured:false } 환경변수 미설정
 */
const auth = require("../lib/premium-auth");

module.exports = async function handler(request, response) {
  response.setHeader("Content-Type", "application/json; charset=utf-8");
  response.setHeader("Cache-Control", "no-store, max-age=0");
  response.setHeader("X-Robots-Tag", "noindex");

  const method = String((request && request.method) || "GET").toUpperCase();
  if (method !== "GET" && method !== "HEAD") {
    response.setHeader("Allow", "GET");
    response.statusCode = 405;
    response.end(JSON.stringify({ ok: false, error: "method" }));
    return;
  }

  if (!(await auth.ready())) {
    response.statusCode = 503;
    response.end(JSON.stringify({ ok: false, configured: false, error: "unconfigured" }));
    return;
  }

  if (!(await auth.verifySession(auth.tokenFromRequest(request)))) {
    response.statusCode = 401;
    response.end(JSON.stringify({ ok: false }));
    return;
  }

  response.statusCode = 200;
  response.end(JSON.stringify({ ok: true }));
};
