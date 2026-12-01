/*
 * 주요 뉴스 보드 렌더러 (메인 페이지 · 프리미엄 한스장 타점 페이지 공용)
 *
 * - 야후파이낸스 기사 제목/본문 번역은 저작권 문제로 프리미엄(한스장 타점) 페이지에서만 보여 줍니다.
 * - 메인 페이지: renderNewsBoard({ exclude: ["yahoo"] }) → 수집한 매체 카드를 모두 보여 줍니다.
 * - 프리미엄 페이지: renderNewsBoard({ only: ["yahoo"], apiUrl: "/api/news" })
 *     → 서버리스 API 가 지금 야후파이낸스 첫 화면(실시간 톱)에서 읽은 기사를 보여 줍니다.
 *     → API 가 실패하면 정적 자료(news-data.json)로 그대로 그립니다.
 */
(function (window, document) {
  "use strict";

  function make(tag, className, text) {
    var node = document.createElement(tag);
    if (className) { node.className = className; }
    if (text !== undefined && text !== null) { node.textContent = text; }
    return node;
  }

  function makeLink(text, url) {
    var link = make("a", null, text);
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener";
    return link;
  }

  function renderBlock(group, block, articleUrl) {
    var wrap = make("div", "news-block");
    var items = block.items || [];
    if (block.name) { wrap.appendChild(make("p", "news-block-name", block.name)); }
    if (!items.length) {
      wrap.appendChild(make("p", "news-empty", "표시할 기사가 없습니다."));
      return wrap;
    }
    var list = make("ul", "news-list");
    for (var i = 0; i < items.length; i += 1) {
      var item = items[i];
      if (!item || !item.title || !item.url) { continue; }
      var row = make("li", item.lead ? "news-lead" : null);
      // 머리기사(실시간 톱 첫 기사)는 야후 첫 화면처럼 사진을 함께 보여 줍니다.
      if (item.lead && item.image) {
        var thumb = make("img", "news-thumb");
        thumb.src = item.image;
        thumb.alt = "";
        thumb.loading = "lazy";
        thumb.referrerPolicy = "no-referrer";
        row.appendChild(thumb);
      }
      var link = makeLink(item.title, item.url);
      if (item.original) { link.title = item.original; }
      if (!item.direct && (item.body || group.id === "yahoo")) {
        // 야후파이낸스 기사는 본문 번역이 준비되지 않았더라도 한글 제목을 보여 주는
        // 사이트 안 번역 페이지로 엽니다. (원문 링크는 그 페이지에 함께 있습니다)
        link.href = articleUrl + encodeURIComponent(item.url) + "&t=" + encodeURIComponent(item.title);
        link.title = (item.original || item.title) + (item.body ? " — 본문 한글 번역" : " — 한글 제목");
      }
      row.appendChild(link);
      var time = make("span", "news-time");
      // 매체(야후 첫 화면의 publisher)와 시각, 종목 배지를 한 줄로 붙입니다.
      if (item.source) {
        time.appendChild(make("span", "news-src", item.source));
        time.appendChild(document.createTextNode(" · "));
      } else if (group.id === "naver" && item.meta) {
        time.appendChild(make("span", "news-src", item.meta));
        time.appendChild(document.createTextNode(" "));
      }
      time.appendChild(document.createTextNode(item.time || ""));
      var tickers = item.tickers || [];
      for (var t = 0; t < tickers.length; t += 1) {
        var ticker = tickers[t];
        if (!ticker || !ticker.symbol) { continue; }
        if (time.textContent) { time.appendChild(document.createTextNode(" ")); }
        var chip = make("span", "news-ticker " + (ticker.tone || "flat"));
        chip.textContent = ticker.symbol + (ticker.change ? " " + ticker.change : "");
        time.appendChild(chip);
      }
      row.appendChild(time);
      list.appendChild(row);
    }
    wrap.appendChild(list);
    return wrap;
  }

  window.renderNewsBoard = function (options) {
    var opts = options || {};
    var grid = document.getElementById(opts.grid || "news-grid");
    if (!grid) { return; }
    var stamp = document.getElementById(opts.stamp || "news-stamp");
    var errorBox = document.getElementById(opts.error || "news-error");
    var dataUrl = opts.dataUrl || "/Premium/news/news-data.json";
    var articleUrl = opts.articleUrl || "/Premium/news/article.html?u=";
    var only = opts.only || null;
    var exclude = opts.exclude || null;
    var apiUrl = opts.apiUrl || null;
    var refreshMs = opts.refreshMs || 1800000;
    var shown = false;
    var liveOk = false;
    var staticTried = false;

    function pick(groups) {
      return (groups || []).filter(function (group) {
        if (!group || !group.id) { return false; }
        if (only && only.indexOf(group.id) === -1) { return false; }
        if (exclude && exclude.indexOf(group.id) !== -1) { return false; }
        return true;
      });
    }

    function render(data) {
      if (!data) { return false; }
      var groups = pick(data.groups);
      if (!groups.length) { return false; }
      while (grid.firstChild) { grid.removeChild(grid.firstChild); }
      for (var g = 0; g < groups.length; g += 1) {
        var group = groups[g];
        var compact = group.id === "yahoo" || group.id === "einfomax" || group.id === "blockmedia";
        var card = make("article", compact ? "news-card news-card-compact" : "news-card");
        var head = make("h3");
        head.appendChild(makeLink(group.name, group.url));
        head.appendChild(make("span", "news-go", "사이트로 ↗"));
        card.appendChild(head);
        var blocks = group.blocks || [];
        if (!blocks.length) {
          card.appendChild(make("p", "news-empty", "표시할 기사가 없습니다."));
        }
        for (var b = 0; b < blocks.length; b += 1) {
          card.appendChild(renderBlock(group, blocks[b], articleUrl));
        }
        grid.appendChild(card);
      }
      if (stamp && data.updatedLabel) { stamp.textContent = data.updatedLabel + " 기준"; }
      shown = true;
      return true;
    }

    function fetchJson(url) {
      if (!window.fetch) { return Promise.reject(new Error("no fetch")); }
      var join = url.indexOf("?") >= 0 ? "&" : "?";
      return fetch(url + join + "ts=" + new Date().getTime(), { cache: "no-store" })
        .then(function (response) {
          if (!response.ok) { throw new Error("HTTP " + response.status); }
          return response.json();
        });
    }

    // API 가 없거나 실패했을 때 쓰는 정적 자료(매시간 깃허브 액션이 만들던 파일).
    function loadStatic() {
      if (staticTried) { return; }
      staticTried = true;
      fetchJson(dataUrl)
        .then(function (data) {
          if (liveOk) { return; }
          if (render(data) && errorBox) { errorBox.hidden = true; }
        })
        .catch(function () {
          if (!shown && errorBox) { errorBox.hidden = false; }
        });
    }

    // 방문할 때마다 서버에서 최신 목록을 받아 다시 그립니다.
    function loadLive() {
      if (!apiUrl) { loadStatic(); return; }
      fetchJson(apiUrl)
        .then(function (data) {
          if (render(data)) {
            liveOk = true;
            if (errorBox) { errorBox.hidden = true; }
          } else {
            loadStatic();
          }
        })
        .catch(function () {
          // 실패하면 정적 스냅샷으로 한 번만 채우고, 지금 보이는 값은 그대로 둡니다.
          loadStatic();
          if (!shown && errorBox) { errorBox.hidden = false; }
        });
    }

    if (window.HANS_NEWS) { render(window.HANS_NEWS); }
    loadLive();
    window.setInterval(loadLive, refreshMs);
  };
})(window, document);
