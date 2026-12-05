/*
 * 프리미엄 잠금 — 세션 확인.
 *
 * gate.js 가 페이지를 열 때마다 "이 브라우저는 프리미엄 세션을 갖고 있나?" 만 물어봅니다.
 * HttpOnly 쿠키는 자바스크립트가 읽을 수 없으므로, 확인은 이 함수가 대신 합니다.
 *
 * 응답
 *   200 { ok:true,  expires }  세션 유효
 *   401 { ok:false, mode }     세션 없음/만료/위조
 *   503 { ok:false, configured:false, mode:"off" } 비밀번호를 확인할 재료가 없음
 *
 * mode 는 배포 점검용 표시입니다(비밀 값 아님).
 *   "hash"   = PREMIUM_PASS_HASH 로 동작 (DB 를 읽지 않음)
 *   "legacy" = 예전 premium_pass 표에서 읽는 중
 *   "off"    = 둘 다 없음
 * → supabase/premium_auth.sql 은 mode 가 "hash" 일 때만 실행하세요.
 *   "legacy" 인 채로 표를 지우면 로그인이 503 이 됩니다.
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

  const mode = await auth.mode();

  if (mode === "off") {
    response.statusCode = 503;
    response.end(JSON.stringify({ ok: false, configured: false, mode: "off", error: "unconfigured" }));
    return;
  }

  if (!(await auth.verifySession(auth.tokenFromRequest(request)))) {
    response.statusCode = 401;
    response.end(JSON.stringify({ ok: false, mode: mode }));
    return;
  }

  response.statusCode = 200;
  response.end(JSON.stringify({ ok: true, mode: mode }));
};
