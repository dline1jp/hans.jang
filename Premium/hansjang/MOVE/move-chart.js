/* 무브 채권 공포지수(MOVE) 요약 타일 · 일별 등락 표 · 주봉 5년 차트
 * - window.HANS_MOVE: { asof, updated, weekly:{dates,closes}, daily:[{d,c,chg,pct}], stats:{...} }
 * - 값이 높을수록 채권시장 공포가 큰 지수라서, 주봉 종가(회색)와 50주선(보라)·200주선(빨강)을 함께 봅니다.
 */
(function () {
  var C = {
    close: "#e6e6e6",
    ma50: "#d8c0ff",
    ma200: "#E53935",
    rsi: "#dddddd",
    grid: "#262626",
    sep: "#3a3a3a",
    axis: "#9a9a9a",
    level: "#3f3f3f"
  };
  var VIEW_WEEKS = 260;          // 차트에 보여 줄 주봉 개수(약 5년)
  var LEVELS = [80, 100, 120];   // 채권시장 안정/경계/공포 기준선

  function average(values, length, index) {
    if (index + 1 < length) return null;
    var sum = 0;
    for (var i = index - length + 1; i <= index; i++) sum += values[i];
    return sum / length;
  }

  function rsi(values, length) {
    var out = [];
    var gain = 0;
    var loss = 0;
    for (var i = 0; i < values.length; i++) {
      if (i === 0) {
        out.push(null);
        continue;
      }
      var diff = values[i] - values[i - 1];
      var up = diff > 0 ? diff : 0;
      var down = diff < 0 ? -diff : 0;
      if (i <= length) {
        gain += up;
        loss += down;
        if (i < length) {
          out.push(null);
          continue;
        }
        gain /= length;
        loss /= length;
      } else {
        gain = (gain * (length - 1) + up) / length;
        loss = (loss * (length - 1) + down) / length;
      }
      out.push(loss === 0 ? 100 : 100 - 100 / (1 + gain / loss));
    }
    return out;
  }

  function num(value, digits) {
    if (typeof value !== "number" || !isFinite(value)) return "-";
    return Number(value).toFixed(typeof digits === "number" ? digits : 2);
  }

  function pctText(value) {
    if (typeof value !== "number" || !isFinite(value)) return "-";
    return (value > 0 ? "+" : "") + num(value, 2) + "%";
  }

  function tone(value) {
    if (typeof value !== "number" || !isFinite(value) || value === 0) return "mv-flat";
    return value > 0 ? "mv-up" : "mv-down";
  }

  function shortDay(iso) {
    return String(iso || "").slice(5).replace("-", "/");
  }

  function tile(label, value, note, toneClass) {
    return '<div class="mv-tile">' +
      '<span class="mv-label">' + label + "</span>" +
      '<span class="mv-value ' + (toneClass || "") + '">' + value + "</span>" +
      (note ? '<span class="mv-note">' + note + "</span>" : "") +
      "</div>";
  }

  function renderStats(data) {
    var host = document.getElementById("move-stats");
    var s = data.stats || {};
    if (!host) return;
    host.innerHTML = [
      tile("현재 MOVE", num(s.last, 2), "기준일 " + (data.asof || "-"), ""),
      tile("전일 대비", (s.chg > 0 ? "+" : "") + num(s.chg, 2) + " (" + pctText(s.pct) + ")",
        "전일 " + num(s.prev, 2), tone(s.pct)),
      tile("1주 변동", pctText(s.w1pct), "5거래일 전 " + num(s.w1, 2), tone(s.w1pct)),
      tile("1달 변동", pctText(s.m1pct), "21거래일 전 " + num(s.m1, 2), tone(s.m1pct)),
      tile("3달 변동", pctText(s.m3pct), "63거래일 전 " + num(s.m3, 2), tone(s.m3pct)),
      tile("1년 변동", pctText(s.y1pct), "252거래일 전 " + num(s.y1, 2), tone(s.y1pct)),
      tile("52주 최고 / 최저", num(s.hi52, 2) + " / " + num(s.lo52, 2),
        (s.hi52day || "-") + " / " + (s.lo52day || "-"), ""),
      tile("200주선 대비", pctText(s.ma200pct),
        "200주선 " + num(s.ma200, 2) + " · 10년 백분위 " + num(s.percentile10y, 0) + "%", tone(s.ma200pct))
    ].join("");
  }

  function renderDaily(data) {
    var host = document.getElementById("move-daily");
    if (!host) return;
    var rows = (data.daily || []).slice().reverse();
    var html = "<thead><tr><th>기준일</th><th>종가</th><th>변동</th><th>변동%</th></tr></thead><tbody>";
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      var cls = tone(row.chg);
      html += "<tr" + (i === 0 ? ' class="mv-today"' : "") + ">" +
        "<td>" + shortDay(row.d) + "</td>" +
        '<td class="mv-num">' + num(row.c, 2) + "</td>" +
        '<td class="mv-num ' + cls + '">' + (row.chg > 0 ? "+" : "") + num(row.chg, 2) + "</td>" +
        '<td class="mv-num ' + cls + '">' + pctText(row.pct) + "</td>" +
        "</tr>";
    }
    host.innerHTML = html + "</tbody>";
  }

  function draw(canvas) {
    var data = window.HANS_MOVE || {};
    var weekly = data.weekly || {};
    var closes = weekly.closes || [];
    var dates = weekly.dates || [];
    var n = closes.length;
    if (!n || dates.length !== n) return;

    var ma50 = [];
    var ma200 = [];
    var rsiLine = rsi(closes, 14);
    var i;
    for (i = 0; i < n; i++) {
      ma50.push(average(closes, 50, i));
      ma200.push(average(closes, 200, i));
    }

    var start = Math.max(0, n - VIEW_WEEKS);
    var width = Math.max(320, Math.round(canvas.clientWidth || canvas.parentNode.clientWidth || 680));
    var height = Math.max(260, Math.round(canvas.clientHeight || 320));
    var dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "#0c0c0c";
    ctx.fillRect(0, 0, width, height);

    var padLeft = width < 640 ? 40 : 48;
    var padRight = width < 640 ? 34 : 42;
    var padTop = 12;
    var padBottom = 22;
    var plotW = width - padLeft - padRight;
    var innerH = height - padTop - padBottom;
    var gap = 12;
    var mainH = Math.round(innerH * 0.72);
    var rsiH = innerH - mainH - gap;
    var mainTop = padTop;
    var rsiTop = mainTop + mainH + gap;

    var lo = Infinity;
    var hi = -Infinity;
    for (i = start; i < n; i++) {
      var candidates = [closes[i], ma50[i], ma200[i]];
      for (var k = 0; k < candidates.length; k++) {
        var value = candidates[k];
        if (typeof value === "number" && isFinite(value)) {
          if (value < lo) lo = value;
          if (value > hi) hi = value;
        }
      }
    }
    for (i = 0; i < LEVELS.length; i++) {
      if (LEVELS[i] > hi && LEVELS[i] < hi + (hi - lo) * 0.25) hi = LEVELS[i];
    }
    if (!isFinite(lo) || !isFinite(hi)) return;
    var pad = (hi - lo) * 0.08 || 1;
    lo -= pad;
    hi += pad;

    var count = n - start;
    function x(index) {
      return padLeft + (count <= 1 ? 0 : ((index - start) / (count - 1)) * plotW);
    }
    function yPrice(value) {
      return mainTop + mainH * (1 - (value - lo) / (hi - lo));
    }
    function yRsi(value) {
      return rsiTop + rsiH * (1 - value / 100);
    }

    ctx.font = "12px Arial";
    var g;
    for (g = 0; g <= 4; g++) {
      var gy = mainTop + (mainH * g) / 4;
      ctx.strokeStyle = C.grid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(padLeft, gy);
      ctx.lineTo(width - padRight, gy);
      ctx.stroke();
      ctx.textAlign = "right";
      ctx.fillStyle = C.axis;
      ctx.fillText(num(hi - ((hi - lo) * g) / 4, 0), padLeft - 6, gy + 4);
    }

    for (var level = 0; level < LEVELS.length; level++) {
      var levelY = yPrice(LEVELS[level]);
      if (levelY < mainTop || levelY > mainTop + mainH) continue;
      ctx.strokeStyle = C.level;
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(padLeft, levelY);
      ctx.lineTo(width - padRight, levelY);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = C.axis;
      ctx.textAlign = "left";
      ctx.fillText(String(LEVELS[level]), width - padRight + 5, levelY + 4);
    }

    var lastYear = Number(String(dates[start]).slice(0, 4));
    for (i = start + 1; i < n; i++) {
      var year = Number(String(dates[i]).slice(0, 4));
      if (year === lastYear) continue;
      lastYear = year;
      var gx = x(i);
      if (gx < padLeft + 26) continue;
      ctx.strokeStyle = "#1f1f1f";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(gx, mainTop);
      ctx.lineTo(gx, rsiTop + rsiH);
      ctx.stroke();
      ctx.fillStyle = C.axis;
      ctx.textAlign = "center";
      ctx.fillText(String(year), gx, height - 6);
    }

    ctx.strokeStyle = C.sep;
    ctx.beginPath();
    ctx.moveTo(padLeft, mainTop + mainH);
    ctx.lineTo(width - padRight, mainTop + mainH);
    ctx.stroke();

    function stroke(values, yOf, color, lineWidth) {
      ctx.beginPath();
      ctx.strokeStyle = color;
      ctx.lineWidth = lineWidth;
      ctx.lineJoin = "round";
      var started = false;
      for (var index = start; index < n; index++) {
        var value = values[index];
        if (typeof value !== "number" || !isFinite(value)) {
          started = false;
          continue;
        }
        if (!started) {
          ctx.moveTo(x(index), yOf(value));
          started = true;
        } else {
          ctx.lineTo(x(index), yOf(value));
        }
      }
      ctx.stroke();
    }

    stroke(ma200, yPrice, C.ma200, 1.8);
    stroke(ma50, yPrice, C.ma50, 1.2);
    stroke(closes, yPrice, C.close, 1.4);

    var lastClose = closes[n - 1];
    if (typeof lastClose === "number" && isFinite(lastClose)) {
      var lastY = yPrice(lastClose);
      ctx.fillStyle = C.close;
      ctx.beginPath();
      ctx.arc(x(n - 1), lastY, 3, 0, Math.PI * 2);
      ctx.fill();
      ctx.textAlign = "right";
      ctx.fillStyle = "#fff";
      ctx.font = "bold 13px Arial";
      ctx.fillText(num(lastClose, 2), width - padRight - 4, mainTop + 14);
      ctx.font = "12px Arial";
    }

    ctx.fillStyle = C.axis;
    ctx.textAlign = "left";
    ctx.fillText("RSI(14) " + num(rsiLine[n - 1], 1), padLeft + 2, rsiTop + 12);
    [70, 30].forEach(function (line) {
      var lineY = yRsi(line);
      ctx.strokeStyle = "#333";
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(padLeft, lineY);
      ctx.lineTo(width - padRight, lineY);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = C.axis;
      ctx.textAlign = "right";
      ctx.fillText(String(line), padLeft - 6, lineY + 4);
    });
    stroke(rsiLine, yRsi, C.rsi, 1.1);
  }

  function drawAll() {
    var canvases = document.querySelectorAll("canvas.move-canvas");
    for (var i = 0; i < canvases.length; i++) draw(canvases[i]);
  }

  function init() {
    var data = window.HANS_MOVE;
    if (data) {
      renderStats(data);
      renderDaily(data);
    }
    drawAll();
    var timer = null;
    window.addEventListener("resize", function () {
      if (timer) clearTimeout(timer);
      timer = setTimeout(drawAll, 150);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
