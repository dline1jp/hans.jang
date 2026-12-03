/* 방문자 카운터 (오늘 몇 명 들어왔는지)
   이제 브라우저가 외부 서비스를 직접 부르지 않고, 우리 서버(/api/visits)만 부릅니다.
   - /api/visits?hit=1 : 오늘 처음 온 브라우저만 +1 (하루 한 번, localStorage 로 중복 방지)
   - /api/visits       : 숫자만 읽기 (읽기 전용 JSON, 항상 최신)
   - 서버가 hitscounter.dev + abacus 두 곳에 동시에 기록하므로, 한 곳이 죽어도 0명이 되지 않습니다.
   - 통신이 실패하면 마지막으로 성공한 숫자를 보여 주고, "0명"이라고 거짓 표시하지 않습니다.
   - "오늘" 기준 시간대는 한국 시간(Asia/Seoul)입니다. */
(function () {
  var ENDPOINT = "/api/visits";
  var SENT = "hansjang_visit_sent"; /* 오늘 집계를 올렸는지 */
  var LAST = "hansjang_visit_last"; /* 마지막으로 성공한 숫자 */

  var CSS =
    ".visit-counter{display:inline-flex;align-items:center;gap:6px;padding:7px 14px;border-radius:999px;" +
    'font-size:14px;font-weight:700;line-height:1;white-space:nowrap;letter-spacing:.2px;' +
    'font-family:"Malgun Gothic","Apple SD Gothic Neo",Arial,sans-serif;' +
    "background:#fffdf8;color:#2c2824;border:2px solid #c9c1b4;box-shadow:0 2px 8px rgba(0,0,0,.14);}" +
    ".visit-counter b{color:#008C95;font-weight:800;}" +
    ".visit-counter--inline{margin-left:auto;}" +
    ".visit-counter--fixed{position:fixed;right:12px;bottom:12px;z-index:9000;}" +
    ".visit-counter--dark{background:#1b1b1b;color:#e8e8e8;border-color:#4a4a4a;box-shadow:0 2px 10px rgba(0,0,0,.5);}" +
    ".visit-counter--dark b{color:#7dd3c0;}" +
    "@media (max-width:700px){.visit-counter{font-size:13px;padding:6px 11px;}}";

  function injectCss() {
    if (document.getElementById("visit-counter-css")) return;
    var style = document.createElement("style");
    style.id = "visit-counter-css";
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  /* 오늘 날짜(한국 시간)를 YYYY-MM-DD 로 */
  function kstToday() {
    var d = new Date(Date.now() + 9 * 60 * 60 * 1000);
    var m = d.getUTCMonth() + 1;
    var day = d.getUTCDate();
    return d.getUTCFullYear() + "-" + (m < 10 ? "0" : "") + m + "-" + (day < 10 ? "0" : "") + day;
  }

  function comma(n) {
    return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  }

  function nodes() {
    return document.querySelectorAll("[data-visit-counter]");
  }

  function paint(today, total) {
    Array.prototype.forEach.call(nodes(), function (el) {
      el.innerHTML =
        "오늘 방문 <b>" + (today == null ? "–" : comma(today)) + "</b>명 · 전체 <b>" +
        (total == null ? "–" : comma(total)) + "</b>명";
    });
  }

  function alreadySent() {
    try {
      return localStorage.getItem(SENT) === kstToday();
    } catch (e) {
      return false;
    }
  }

  function markSent() {
    try {
      localStorage.setItem(SENT, kstToday());
    } catch (e) {}
  }

  function readCache() {
    try {
      var raw = localStorage.getItem(LAST);
      if (!raw) return null;
      var json = JSON.parse(raw);
      if (!json || typeof json.today !== "number") return null;
      return json;
    } catch (e) {
      return null;
    }
  }

  function writeCache(json) {
    try {
      localStorage.setItem(
        LAST,
        JSON.stringify({ date: kstToday(), today: json.today, total: json.total || 0 })
      );
    } catch (e) {}
  }

  function request(hit) {
    var url = ENDPOINT + (hit ? "?hit=1" : "?t=" + Date.now());
    return fetch(url, { cache: "no-store" })
      .then(function (res) {
        if (!res.ok) throw new Error("http " + res.status);
        return res.json();
      })
      .then(function (json) {
        if (!json || typeof json.today !== "number") throw new Error("bad payload");
        return json;
      });
  }

  function apply(json) {
    var cached = readCache();
    /* 서버가 전체 숫자를 못 받아 왔으면(0) 마지막으로 성공한 전체 숫자를 그대로 씁니다. */
    var total = json.total || (cached && cached.total) || 0;
    paint(json.today, total);
    writeCache({ today: json.today, total: total });
    return json;
  }

  function fail() {
    var cached = readCache();
    if (!cached) {
      paint(null, null);
      return;
    }
    /* 어제 숫자를 오늘 숫자로 보여 주지 않습니다. 전체 숫자는 그대로 씁니다. */
    paint(cached.date === kstToday() ? cached.today : null, cached.total || null);
  }

  function load(hit) {
    return request(hit)
      .then(function (json) {
        if (json.ok !== false) {
          apply(json);
          if (hit) markSent();
          return;
        }
        throw new Error("count failed");
      })
      .catch(function () {
        /* 한 번만 더 시도하고, 그래도 안 되면 마지막 성공 숫자(없으면 –)를 보여 줍니다. */
        return new Promise(function (resolve) {
          setTimeout(resolve, 2000);
        })
          .then(function () {
            return request(hit);
          })
          .then(function (json) {
            if (json.ok === false) throw new Error("count failed");
            apply(json);
            if (hit) markSent();
          })
          .catch(function () {
            fail();
          });
      });
  }

  function run() {
    if (!nodes().length) return;
    injectCss();
    paint(null, null);
    load(!alreadySent());
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", run);
  } else {
    run();
  }
})();

