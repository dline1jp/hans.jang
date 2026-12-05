/*
 * 프리미엄 잠금 (브라우저 쪽).
 *
 * 비밀번호는 이제 브라우저로 내려오지 않습니다. 확인은 서버가 합니다.
 *   확인  POST /api/premium-login    비밀번호를 보내면 서버가 대조하고 HttpOnly 쿠키를 심습니다
 *   확인  GET  /api/premium-session  그 쿠키가 살아 있는지만 물어봅니다
 *
 * 쿠키(HttpOnly)는 자바스크립트가 읽을 수 없으므로, 이 파일에도 저장소에도 비밀번호가 남지 않습니다.
 * 예전에 localStorage 에 평문으로 저장하던 값(hans-premium)은 지웁니다.
 */
var PREMIUM_LOGIN_API = "/api/premium-login";
var PREMIUM_SESSION_API = "/api/premium-session";
var LEGACY_PASS_KEY = "hans-premium";

function forgetLegacyPass() {
  try {
    localStorage.removeItem(LEGACY_PASS_KEY);
  } catch (e) {}
}

function hasSession() {
  return fetch(PREMIUM_SESSION_API, {
    cache: "no-store",
    credentials: "same-origin"
  }).then(function (res) {
    return res.ok;
  });
}

function login(pass) {
  return fetch(PREMIUM_LOGIN_API, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pass: pass }),
    cache: "no-store",
    credentials: "same-origin"
  }).then(function (res) {
    return res.json().catch(function () {
      return {};
    }).then(function (data) {
      return { status: res.status, data: data || {} };
    });
  });
}

function safeNext(raw) {
  if (!raw || raw.indexOf("\\") !== -1) return "";
  try {
    var u = new URL(raw, location.origin);
    if (u.origin !== location.origin) return "";
    if (u.pathname.indexOf("/Premium/") !== 0) return "";
    if (u.pathname === "/Premium/" || u.pathname === "/Premium/index.html") return "";
    return u.pathname + u.search + u.hash;
  } catch (e) {
    return "";
  }
}

function showMenu() {
  var gate = document.getElementById("gate");
  var menu = document.getElementById("menu");
  if (gate) gate.style.display = "none";
  if (menu) menu.style.display = "block";
}

function gateButton() {
  var gate = document.getElementById("gate");
  return gate ? gate.querySelector("button") : null;
}

function unlockPremium() {
  var input = document.getElementById("pw");
  var button = gateButton();
  if (button) button.disabled = true;
  login(input ? String(input.value || "") : "").then(function (result) {
    if (button) button.disabled = false;
    if (result.status === 200 && result.data.ok) {
      forgetLegacyPass();
      var next = safeNext(new URLSearchParams(location.search).get("next"));
      location.href = next || "/Premium/";
      return;
    }
    if (result.status === 400) {
      alert("비밀번호를 입력해 주세요.");
      return;
    }
    if (result.status === 401) {
      alert("비밀번호가 틀립니다");
      return;
    }
    if (result.status === 429) {
      var wait = Number(result.data.retryAfter || 0);
      alert(wait > 0
        ? "시도가 너무 많습니다. " + Math.ceil(wait / 60) + "분 뒤에 다시 시도해 주세요."
        : "잠시 후 다시 입력해 주세요.");
      return;
    }
    if (result.status === 503) {
      alert("프리미엄 잠금이 아직 설정되지 않았습니다. (관리자: Vercel 환경변수 확인)");
      return;
    }
    alert("잠시 후 다시 입력해 주세요.");
  }).catch(function () {
    if (button) button.disabled = false;
    alert("잠시 후 다시 입력해 주세요.");
  });
}

(function () {
  var path = location.pathname;
  var gate = path === "/Premium" || path === "/Premium/" || path === "/Premium/index.html";
  forgetLegacyPass();
  if (!gate) {
    if (path.indexOf("/Premium/") !== 0) return;
    document.documentElement.style.visibility = "hidden";
    hasSession().then(function (ok) {
      if (!ok) {
        location.replace("/Premium/?next=" + encodeURIComponent(path + location.search + location.hash));
        return;
      }
      document.documentElement.style.visibility = "";
    }).catch(function () {
      location.replace("/Premium/");
    });
    return;
  }
  document.addEventListener("DOMContentLoaded", function () {
    var input = document.getElementById("pw");
    if (input) {
      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") unlockPremium();
      });
    }
    hasSession().then(function (ok) {
      if (ok) showMenu();
    }).catch(function () {});
  });
})();
