/* 한스장 종목 검색 엔진 — stock/index.html 과 ../index.html 이 같이 쓴다.
 *
 * index.json 한 줄: t 티커 · n 영문명 · k 한글명 · m 통화 · e 거래소
 *                   p 현재가 · g 평균 목표주가 · u 상승여력 · a 애널 수 · mc 시가총액
 *
 * 티커·한글명·영문명·종목코드로 찾고, 정식 이름과 다른 별칭(마라디지털·구글·삼전자)도
 * ALIAS/ALSO 표에 있으면 같이 찾는다.
 *
 * 쓰는 법
 *   HansStockSearch.load("stock/index.json").then(...);
 *   HansStockSearch.attach({ input: el, url: "stock/index.json" });
 */
(function (global) {
  "use strict";

  // 자주 쓰는 줄임말. 한글 정식 명칭은 index 의 k 로도 잡히므로 여기엔 별칭만 둔다.
  var ALIAS = {
    "삼전": "005930.KS", "하닉": "000660.KS", "현대차": "005380.KS", "기아차": "000270.KS",
    "엘지": "003550.KS", "엘지화학": "051910.KS", "엘지전자": "066570.KS", "두산": "000150.KS",
    "삼바": "207940.KS", "한전": "015760.KS", "쌍용차": "003620.KS", "포스코": "005490.KS",
    "네이버": "035420.KS", "카카오": "035720.KS", "우리기술": "041190.KQ", "마라": "MARA",
    "엔비디아": "NVDA", "애플": "AAPL", "테슬라": "TSLA", "마이크론": "MU",
    "브로드컴": "AVGO", "비트코인": "BTC-USD", "이더리움": "ETH-USD",
    "반도체": "SOXX", "나스닥": "QQQ", "에스앤피": "SPY", "코인": "COIN",
  };

  /* 티커별로 사람들이 더 자주 쓰는 이름. 정식 한글명(k)과 달라도 여기 있으면 찾힌다.
   * 예) MARA 의 k 는 "마라홀딩스"지만 "마라디지털"·"마라톤디지털"로도 찾힌다. */
  var ALSO = {
    /* 미국 — 이름이 바뀌었거나 줄여 부르는 종목 */
    "MARA": ["마라디지털", "마라톤디지털", "마라디지털홀딩스", "마라톤디지털홀딩스",
             "Marathon Digital", "Marathon Digital Holdings"],
    "MSTR": ["마이크로스트래티지", "MicroStrategy", "비트코인전략"],
    "COIN": ["코인베이스"], "CLSK": ["클린스파크"], "RIOT": ["라이엇", "라이엇블록체인"],
    "HUT": ["허트8", "허트에잇"], "CORZ": ["코어사이언티픽"], "CIFR": ["사이퍼", "사이퍼마이닝"],
    "BTBT": ["비트디지털"], "WULF": ["테라울프"], "IREN": ["아이렌"], "BITF": ["비트팜스"],
    "GOOGL": ["구글", "Google", "알파벳"], "GOOG": ["구글", "Google", "알파벳"],
    "MSFT": ["마이크로소프트"], "AMZN": ["아마존"], "META": ["메타", "페이스북", "Facebook"],
    "NFLX": ["넷플릭스"], "AMD": ["에이엠디", "어드밴스드마이크로"], "INTC": ["인텔"],
    "QCOM": ["퀄컴"], "ASML": ["에이에스엠엘"], "ORCL": ["오라클"], "CRM": ["세일즈포스"],
    "ADBE": ["어도비"], "UBER": ["우버"], "ABNB": ["에어비앤비"], "SHOP": ["쇼피파이"],
    "SNOW": ["스노우플레이크"], "CRWD": ["크라우드스트라이크"], "SMCI": ["슈퍼마이크로"],
    "ARM": ["암", "암홀딩스"], "PLTR": ["팔란티어"], "IONQ": ["아이온큐"], "RKLB": ["로켓랩"],
    "ACHR": ["아처", "아처에비에이션"], "JOBY": ["조비", "조비에비에이션"], "SOFI": ["소파이"],
    "HOOD": ["로빈후드"], "OKLO": ["오클로"], "SMR": ["뉴스케일", "뉴스케일파워"],
    "NNE": ["나노핵", "나노뉴클리어"], "TEM": ["템퍼스"],
    "NIO": ["니오"], "XPEV": ["샤오펑"], "LI": ["리오토"], "PYPL": ["페이팔"],
    "JPM": ["제이피모건", "JP모건"], "GS": ["골드만삭스"], "XOM": ["엑슨모빌", "엑손모빌"],
    "CVX": ["셰브론"], "OXY": ["옥시덴탈"], "WMT": ["월마트"], "COST": ["코스트코"],
    "LLY": ["일라이릴리"], "PFE": ["화이자"], "MRNA": ["모더나"], "SBUX": ["스타벅스"],
    "NKE": ["나이키"], "DIS": ["디즈니"], "BA": ["보잉"], "LMT": ["록히드마틴"],
    "F": ["포드"], "RIVN": ["리비안"], "LCID": ["루시드"], "PLUG": ["플러그파워"],
    "BRK-B": ["버크셔", "버크셔해서웨이", "워런버핏"], "V": ["비자"], "MA": ["마스터카드"],

    /* 한국 — 정식 명칭과 줄임말이 다른 종목 */
    "005930.KS": ["삼전자", "삼성전자보통주"], "000660.KS": ["에스케이하이닉스", "하이닉스"],
    "005380.KS": ["현차", "현대자동차"], "000270.KS": ["기아자동차", "기아"],
    "051910.KS": ["엘지화학", "lg화학"], "066570.KS": ["엘지전자", "lg전자"],
    "003550.KS": ["엘지", "lg"], "005490.KS": ["포스코홀딩스"],
    "207940.KS": ["삼성바이오로직스", "삼성바이오"], "068270.KS": ["셀트리온"],
    "373220.KS": ["엘지에너지솔루션", "lg엔솔"], "012450.KS": ["한화에어로", "한화에어로스페이스"],
    "035420.KS": ["네이버"], "035720.KS": ["카카오"], "041190.KQ": ["우리기술"],
  };

  var LIMIT = 8;
  var STATE = { rows: null, byTicker: {}, loading: null };

  function norm(text) {
    return String(text === null || text === undefined ? "" : text)
      .toLowerCase()
      .replace(/[\s._,·\-^()\[\]{}]+/g, "");
  }

  /* 별칭을 정규화해서 티커별 목록(NICK)과 이름→티커 표(FLAT)를 만든다. */
  var NICK = {};
  var FLAT = {};

  function addNick(ticker, name) {
    var key = norm(name);
    if (!ticker || !key) { return; }
    if (!NICK[ticker]) { NICK[ticker] = []; }
    if (NICK[ticker].indexOf(key) < 0) { NICK[ticker].push(key); }
    FLAT[key] = ticker;
  }

  (function buildAliases() {
    var name, ticker, list, i;
    for (name in ALIAS) {
      if (Object.prototype.hasOwnProperty.call(ALIAS, name)) { addNick(ALIAS[name], name); }
    }
    for (ticker in ALSO) {
      if (!Object.prototype.hasOwnProperty.call(ALSO, ticker)) { continue; }
      list = ALSO[ticker];
      for (i = 0; i < list.length; i++) { addNick(ticker, list[i]); }
    }
  }());

  function isNum(value) {
    return value !== null && value !== undefined && value !== "" && !isNaN(value);
  }

  function digits(value) {
    return String(value === null || value === undefined ? "" : value).replace(/\D+/g, "");
  }

  function fmtMoney(value, currency) {
    if (!isNum(value)) { return ""; }
    var n = Number(value);
    var dp = Math.abs(n) >= 1000 ? 0 : 2;
    var text = n.toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });
    return text + (currency ? " " + currency : "");
  }

  function fmtPct(value) {
    if (!isNum(value)) { return ""; }
    var n = Number(value) * 100;
    return (n > 0 ? "+" : "") + n.toFixed(1) + "%";
  }

  function upsideOf(row) {
    if (isNum(row.u)) { return Number(row.u); }
    if (isNum(row.g) && isNum(row.p) && Number(row.p) > 0) { return Number(row.g) / Number(row.p) - 1; }
    return null;
  }

  function tickerOf(text) {
    var raw = String(text === null || text === undefined ? "" : text).trim();
    return FLAT[norm(raw)] || null;
  }

  /* 점수가 높을수록 잘 맞는 검색어. 0 이면 결과에서 뺀다. */
  function scoreRow(row, raw, q) {
    var ticker = String(row.t || "").toUpperCase();
    var tnorm = norm(ticker);
    var knorm = norm(row.k);
    var nnorm = norm(row.n);
    var best = 0;
    var i, key;

    if (ticker === raw) { return 1200; }
    if (tnorm === q) { best = 1100; }
    else if (tnorm.indexOf(q) === 0) { best = 1000; }
    else if (q.length >= 2 && tnorm.indexOf(q) > 0) { best = 760; }

    if (knorm) {
      if (knorm === q) { best = Math.max(best, 1060); }
      else if (knorm.indexOf(q) === 0) { best = Math.max(best, 960); }
      else if (q.length >= 2 && knorm.indexOf(q) > 0) { best = Math.max(best, 700); }
    }
    if (nnorm) {
      if (nnorm === q) { best = Math.max(best, 900); }
      else if (nnorm.indexOf(q) === 0) { best = Math.max(best, 860); }
      else if (q.length >= 3 && nnorm.indexOf(q) > 0) { best = Math.max(best, 620); }
    }
    // 별칭(마라디지털·구글·삼전자 …)도 견주되, 정식 이름(k·n)보다는 한 단계 낮게 둔다.
    // 그래야 "마라톤" 은 마라톤석유가, "마라디지털" 은 MARA 가 먼저 나온다.
    var nick = NICK[ticker];
    if (nick) {
      for (i = 0; i < nick.length; i++) {
        key = nick[i];
        if (key === q) { best = Math.max(best, 1150); }
        else if (q.length >= 2 && key.indexOf(q) === 0) { best = Math.max(best, 940); }
        else if (q.length >= 2 && key.indexOf(q) > 0) { best = Math.max(best, 660); }
        // "마라디지털코인" 처럼 별칭이 검색어 안에 들어 있어도 찾는다(가장 낮은 점수).
        else if (key.length >= 2 && q.indexOf(key) >= 0) { best = Math.max(best, 500); }
      }
    }
    var code = digits(raw);
    if (code.length >= 4 && digits(ticker).indexOf(code) === 0) {
      best = Math.max(best, 980);
    }
    return best;
  }

  function search(query, options) {
    var rows = (options && options.rows) || STATE.rows || [];
    var raw = String(query === null || query === undefined ? "" : query).trim();
    if (!raw) { return []; }
    var q = norm(raw);
    if (!q) { return []; }
    var limit = (options && options.limit) || LIMIT;
    var wanted = tickerOf(raw);
    var pool = [];
    var row, score, i;

    for (i = 0; i < rows.length; i++) {
      row = rows[i];
      if (!row || !row.t) { continue; }
      score = scoreRow(row, raw.toUpperCase(), q);
      if (wanted && row.t === wanted) { score = Math.max(score, 1300); }
      if (score > 0) { pool.push({ row: row, score: score }); }
    }
    pool.sort(function (a, b) {
      if (b.score !== a.score) { return b.score - a.score; }
      var ka = norm(a.row.k), kb = norm(b.row.k);
      if (ka.length !== kb.length) { return ka.length - kb.length; }
      return (Number(b.row.mc) || 0) - (Number(a.row.mc) || 0);
    });
    var out = [];
    for (i = 0; i < pool.length && out.length < limit; i++) { out.push(pool[i].row); }
    return out;
  }

  function resolve(input, options) {
    var raw = String(input === null || input === undefined ? "" : input).trim();
    if (!raw) { return raw; }
    var m = /\(([^)]+)\)\s*$/.exec(raw);
    if (m) { raw = m[1].trim(); }
    var hit = search(raw, { limit: 1, rows: options && options.rows });
    if (hit.length) { return hit[0].t; }
    return FLAT[norm(raw)] || raw;
  }

  function load(url) {
    if (STATE.rows) { return Promise.resolve(STATE.rows); }
    if (STATE.loading) { return STATE.loading; }
    STATE.loading = fetch(url).then(function (response) {
      if (!response.ok) { throw new Error("index"); }
      return response.json();
    }).then(function (rows) {
      STATE.rows = rows || [];
      STATE.byTicker = {};
      STATE.rows.forEach(function (row) { if (row && row.t) { STATE.byTicker[row.t] = row; } });
      return STATE.rows;
    }).catch(function () {
      STATE.rows = [];
      STATE.byTicker = {};
      return STATE.rows;
    });
    return STATE.loading;
  }

  function byTicker(ticker) {
    return STATE.byTicker[ticker] || null;
  }

  var CSS = [
    ".hs-wrap { position: relative; flex: 1 1 auto; min-width: 0; display: block; }",
    ".hs-wrap > input { width: 100%; box-sizing: border-box; }",
    ".hs-box { position: absolute; left: 0; right: 0; top: calc(100% + 6px); background: #141414;",
    "  border: 1px solid #4d4d4d; border-radius: 10px; box-shadow: 0 12px 28px #000c; z-index: 40;",
    "  overflow: hidden; display: none; text-align: left; }",
    ".hs-box.open { display: block; }",
    ".hs-item { display: flex; justify-content: space-between; align-items: center; gap: 10px; width: 100%;",
    "  background: none; border: 0; border-bottom: 1px solid #262626; color: #fff; padding: 9px 12px;",
    "  font-family: inherit; text-align: left; cursor: pointer; }",
    ".hs-item:last-child { border-bottom: 0; }",
    ".hs-item.on, .hs-item:hover { background: #1f3559; }",
    ".hs-left { min-width: 0; }",
    ".hs-name { display: block; font-size: 15px; font-weight: 700; color: #FFFFE0;",
    "  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }",
    ".hs-sub { display: block; font-size: 12px; color: #9aa8b4; margin-top: 2px;",
    "  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }",
    ".hs-right { flex: 0 0 auto; text-align: right; }",
    ".hs-px { display: block; font-size: 14px; font-weight: 700; color: #fff; }",
    ".hs-tag { display: block; font-size: 12px; margin-top: 2px; color: #8a8a8a; white-space: nowrap; }",
    ".hs-tag.up { color: #7dcea0; }",
    ".hs-tag.down { color: #f1948a; }",
    ".hs-empty { padding: 11px 12px; color: #8a8a8a; font-size: 13px; line-height: 1.5; }",
  ].join("\n");

  function ensureStyle() {
    if (document.getElementById("hs-style")) { return; }
    var style = document.createElement("style");
    style.id = "hs-style";
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  function renderItem(row, active) {
    var item = document.createElement("button");
    item.type = "button";
    item.className = "hs-item" + (active ? " on" : "");
    item.setAttribute("role", "option");

    var left = document.createElement("span");
    left.className = "hs-left";
    var name = document.createElement("span");
    name.className = "hs-name";
    name.textContent = row.k || row.n || row.t;
    var sub = document.createElement("span");
    sub.className = "hs-sub";
    sub.textContent = [row.t, row.n && row.n !== row.k ? row.n : "", row.e || ""]
      .filter(function (part) { return !!part; }).join(" · ");
    left.appendChild(name);
    left.appendChild(sub);

    var right = document.createElement("span");
    right.className = "hs-right";
    var price = document.createElement("span");
    price.className = "hs-px";
    price.textContent = isNum(row.p) ? fmtMoney(row.p, row.m) : "";
    var tag = document.createElement("span");
    var up = upsideOf(row);
    tag.className = "hs-tag" + (up === null ? "" : up >= 0 ? " up" : " down");
    if (isNum(row.g)) {
      tag.textContent = "목표 " + fmtMoney(row.g, row.m) + (up === null ? "" : " · " + fmtPct(up));
    } else {
      tag.textContent = isNum(row.p) ? "목표주가 없음" : "";
    }
    right.appendChild(price);
    right.appendChild(tag);

    item.appendChild(left);
    item.appendChild(right);
    return item;
  }

  /* 입력창 하나에 검색 드롭다운을 붙인다. 고르면 form 을 그대로 제출한다. */
  function attach(options) {
    ensureStyle();
    var input = options.input;
    if (!input) { return null; }
    var parent = input.parentNode;
    var wrap = document.createElement("div");
    wrap.className = "hs-wrap";
    parent.insertBefore(wrap, input);
    wrap.appendChild(input);
    var box = document.createElement("div");
    box.className = "hs-box";
    box.setAttribute("role", "listbox");
    wrap.appendChild(box);

    var rows = [];
    var active = -1;

    function close() {
      box.classList.remove("open");
      active = -1;
    }

    function paint() {
      while (box.firstChild) { box.removeChild(box.firstChild); }
      if (!rows.length) {
        var empty = document.createElement("div");
        empty.className = "hs-empty";
        empty.textContent = "맞는 종목이 없습니다. 티커(예: MARA, 041190)나 회사명으로 다시 검색해 보세요.";
        box.appendChild(empty);
        box.classList.add("open");
        return;
      }
      rows.forEach(function (row, index) {
        var item = renderItem(row, index === active);
        item.addEventListener("mousedown", function (event) {
          event.preventDefault();
          choose(index);
        });
        box.appendChild(item);
      });
      box.classList.add("open");
    }

    function choose(index) {
      var row = rows[index];
      if (!row) { return; }
      input.value = row.t;
      close();
      if (typeof options.onPick === "function") {
        options.onPick(row);
        return;
      }
      if (input.form) {
        if (input.form.requestSubmit) { input.form.requestSubmit(); }
        else { input.form.submit(); }
      }
    }

    function refresh() {
      var query = input.value || "";
      if (!query.trim()) { rows = []; close(); return; }
      rows = search(query, { limit: options.limit || LIMIT });
      active = rows.length ? 0 : -1;
      paint();
    }

    input.addEventListener("input", refresh);
    input.addEventListener("focus", function () {
      if ((input.value || "").trim() && !box.classList.contains("open")) { refresh(); }
    });
    input.addEventListener("keydown", function (event) {
      var key = event.key;
      if (key === "ArrowDown" || key === "ArrowUp") {
        if (!rows.length) { return; }
        event.preventDefault();
        var step = key === "ArrowDown" ? 1 : -1;
        active = (active + step + rows.length) % rows.length;
        paint();
      } else if (key === "Enter") {
        if (active >= 0 && rows.length && box.classList.contains("open")) {
          event.preventDefault();
          choose(active);
        }
      } else if (key === "Escape") {
        close();
      }
    });
    input.addEventListener("blur", function () { global.setTimeout(close, 120); });
    document.addEventListener("click", function (event) {
      if (!parent.contains(event.target)) { close(); }
    });

    load(options.url || "index.json").then(function () {
      if (!rows.length && (input.value || "").trim()) { refresh(); }
    });
    return { close: close, search: function (query) { return search(query); } };
  }

  global.HansStockSearch = {
    load: load,
    search: search,
    resolve: resolve,
    attach: attach,
    byTicker: byTicker,
    upsideOf: upsideOf,
    fmtMoney: fmtMoney,
    fmtPct: fmtPct,
    rowCount: function () { return (STATE.rows || []).length; },
  };
})(window);
