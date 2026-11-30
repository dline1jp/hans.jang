/*
 * CME FedWatch 확률 표 API (Vercel 서버리스 함수)
 *
 * 왜 필요한가:
 *   지금까지는 GitHub Actions(.github/workflows/update-fedwatch.yml)가 매시간
 *   Premium/market/fedwatch.png 를 다시 그려 주는 방식이었습니다. 그런데
 *   깃허브 예약(schedule) 실행이 멈추면 표가 옛날 값에 그대로 머무릅니다.
 *   이 함수는 페이지를 열 때 브라우저가 /api/fedwatch 를 부르면 서버가
 *   CME QuikStrike 의 'Aggregated' 확률 표를 직접 받아 돌려줍니다.
 *   (브라우저에서는 CME 페이지가 Referer/쿠키를 확인해 직접 부를 수 없습니다)
 *
 * - Premium/market/update_fedwatch.py 와 같은 경로를 씁니다.
 *   1) 페이지를 받아 숨은 필드(__VIEWSTATE 등)와 'Aggregated' 탭의
 *      __doPostBack 대상을 읽고
 *   2) 그 값을 그대로 POST 해서 회의일 × 금리구간 확률 표를 받습니다.
 * - 응답: { updated, source, title, columns, rows:[[날짜,[확률..]]..] }
 *   PNG 대신 브라우저가 HTML 표로 그리므로 Pillow 가 필요 없습니다.
 * - 5분은 CDN 캐시(s-maxage), 그 뒤 30분은 옛 값을 먼저 보여 주며 새로 받습니다.
 * - CME 가 잠시 막아도(429 등) 마지막으로 성공한 값을 그대로 돌려줍니다.
 */

const BASE_URL =
  "https://cmegroup-tools.quikstrike.net/User/QuikStrikeView.aspx?viewitemid=IntegratedFedWatchTool";
const REFERER = "https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html";

const HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " +
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
  Accept: "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
  "Accept-Language": "en-US,en;q=0.9",
  Referer: REFERER,
};

const KST_OFFSET_MS = 9 * 60 * 60 * 1000;

// CME 가 잠시 막아도 페이지가 비지 않도록, 마지막 성공 값을 함수 메모리에 둡니다.
let lastGood = null;

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function decodeEntities(text) {
  return String(text).replace(/&(#x?[0-9a-fA-F]+|[a-zA-Z]+);/g, function (whole, body) {
    if (body.charAt(0) === "#") {
      const code =
        body.charAt(1).toLowerCase() === "x"
          ? parseInt(body.slice(2), 16)
          : parseInt(body.slice(1), 10);
      return isFinite(code) ? String.fromCharCode(code) : whole;
    }
    const named = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };
    const key = body.toLowerCase();
    return Object.prototype.hasOwnProperty.call(named, key) ? named[key] : whole;
  });
}

// 태그를 지우고 눈에 보이는 글자만 남깁니다. (표의 칸 값을 읽을 때 사용)
function textOf(html) {
  return decodeEntities(String(html).replace(/<[^>]*>/g, " "))
    .replace(/\s+/g, " ")
    .trim();
}

// 태그 문자열에서 속성 하나를 꺼냅니다. (name/value/action …)
// CME 는 href 안의 따옴표를 &#39; 로 적어 보내므로 엔티티를 풀어서 돌려줍니다.
function attr(tag, name) {
  const pattern = new RegExp("\\s" + name + "\\s*=\\s*(?:\"([^\"]*)\"|'([^']*)'|([^\\s>]+))", "i");
  const match = pattern.exec(tag);
  if (!match) {
    return null;
  }
  const raw = match[1] !== undefined ? match[1] : match[2] !== undefined ? match[2] : match[3];
  return decodeEntities(raw);
}

// 쿠키를 주는 사이트라면 다음 요청에 그대로 붙여 줍니다.
function readCookie(response) {
  try {
    if (typeof response.headers.getSetCookie === "function") {
      const list = response.headers.getSetCookie();
      if (list && list.length) {
        return list.map((item) => String(item).split(";")[0]).join("; ");
      }
    }
    const single = response.headers.get("set-cookie");
    return single ? String(single).split(";")[0] : "";
  } catch (error) {
    return "";
  }
}

async function fetchText(url, options, tries) {
  let lastError = null;
  for (let attempt = 0; attempt < tries; attempt += 1) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(url, Object.assign({}, options, { signal: controller.signal }));
      clearTimeout(timer);
      if (response.status === 429 || response.status >= 500) {
        lastError = new Error("HTTP " + response.status);
        await sleep(1200 * (attempt + 1));
        continue;
      }
      if (!response.ok) {
        throw new Error("HTTP " + response.status);
      }
      const text = await response.text();
      return { text: text, url: response.url || url, cookie: readCookie(response) };
    } catch (error) {
      clearTimeout(timer);
      lastError = error;
      await sleep(1200 * (attempt + 1));
    }
  }
  throw new Error("FedWatch 페이지를 읽지 못했습니다: " + ((lastError && lastError.message) || lastError));
}


// 'Aggregated' 처럼 __doPostBack 으로 이동하는 탭의 이벤트 대상을 찾습니다.
function findPostbackTarget(html, label) {
  const anchorRe = /<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi;
  const wanted = String(label).toLowerCase();
  let match;
  while ((match = anchorRe.exec(html)) !== null) {
    if (textOf(match[2]).toLowerCase() !== wanted) {
      continue;
    }
    const postback = /__doPostBack\('([^']+)'/.exec(decodeEntities(match[1]));
    if (postback) {
      return postback[1];
    }
  }
  return null;
}

// 겹친 표까지 정확히 잘라 내기 위해 <table> 깊이를 세며 안쪽 HTML 만 모읍니다.
function tableBlocks(html) {
  const blocks = [];
  const tagRe = /<(\/?)table\b[^>]*>/gi;
  let depth = 0;
  let startInner = -1;
  let match;
  while ((match = tagRe.exec(html)) !== null) {
    if (match[1] !== "/") {
      if (depth === 0) {
        startInner = tagRe.lastIndex;
      }
      depth += 1;
    } else if (depth > 0) {
      depth -= 1;
      if (depth === 0 && startInner >= 0) {
        blocks.push(html.slice(startInner, match.index));
        startInner = -1;
      }
    }
  }
  return blocks;
}

// 칸 안에 들어 있는 또 다른 표는 이 표의 줄이 아니므로 먼저 지웁니다.
function dropNestedTables(inner) {
  let output = inner;
  while (/<table\b/i.test(output)) {
    const next = output.replace(/<table\b[^>]*>[\s\S]*?<\/table\s*>/i, "");
    if (next === output) {
      break;
    }
    output = next;
  }
  return output;
}

function tableRows(inner) {
  // CME 표는 </tr> 을 생략한 줄이 있습니다(브라우저가 알아서 닫아 줌).
  // 그래서 </tr> 을 기다리지 않고 <tr> 로 잘라 읽습니다.
  const source = dropNestedTables(inner);
  const parts = source.split(/<tr\b[^>]*>/i).slice(1);
  const rows = [];
  for (let index = 0; index < parts.length; index += 1) {
    const body = parts[index].split(/<\/tr\s*>/i)[0];
    const cells = [];
    const cellRe = /<t[hd]\b[^>]*>([\s\S]*?)<\/t[hd]\s*>/gi;
    let cell;
    while ((cell = cellRe.exec(body)) !== null) {
      cells.push(textOf(cell[1]));
    }
    rows.push(cells);
  }
  return rows;
}

function pad2(value) {
  return ("0" + value).slice(-2);
}

// update_fedwatch.py 의 format_date 와 같은 표기(YYYY/MM/DD)로 맞춥니다.
function formatDate(raw) {
  const text = String(raw || "").trim();
  let match = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(text);
  if (match) {
    return match[3] + "/" + pad2(match[1]) + "/" + pad2(match[2]);
  }
  match = /^(\d{1,2})\/(\d{1,2})\/(\d{2})$/.exec(text);
  if (match) {
    return "20" + match[3] + "/" + pad2(match[1]) + "/" + pad2(match[2]);
  }
  return text;
}

// POST 로 받은 페이지에서 'Aggregated Meeting Probabilities' 표만 골라냅니다.
function parseTable(html) {
  const blocks = tableBlocks(String(html));
  for (let index = 0; index < blocks.length; index += 1) {
    const rows = tableRows(blocks[index]);
    let title = "";
    for (let r = 0; r < rows.length && !title; r += 1) {
      for (let c = 0; c < rows[r].length; c += 1) {
        if (rows[r][c].indexOf("Aggregated Meeting Probabilities") >= 0) {
          title = rows[r][c];
          break;
        }
      }
    }
    if (!title) {
      continue;
    }

    let headerIndex = -1;
    for (let r = 0; r < rows.length; r += 1) {
      if (rows[r].length && /^meeting date/i.test(rows[r][0])) {
        headerIndex = r;
        break;
      }
    }
    if (headerIndex < 0) {
      continue;
    }

    const columns = rows[headerIndex]
      .slice(1)
      .map((cell) => cell.trim())
      .filter((cell) => cell.length > 0);
    if (!columns.length) {
      continue;
    }

    const data = [];
    for (let r = headerIndex + 1; r < rows.length; r += 1) {
      const row = rows[r];
      if (row.length !== columns.length + 1) {
        continue;
      }
      const values = [];
      for (let c = 1; c < row.length; c += 1) {
        const match = /(\d+(?:\.\d+)?)\s*%/.exec(row[c]);
        if (!match) {
          break;
        }
        values.push(Math.round(parseFloat(match[1]) * 100) / 100);
      }
      if (values.length !== columns.length) {
        continue;
      }
      data.push([formatDate(row[0]), values]);
    }
    if (!data.length) {
      continue;
    }
    return { title: title, columns: columns, rows: data };
  }
  throw new Error("Aggregated 확률 표를 찾지 못했습니다.");
}


// 숨은 필드(__VIEWSTATE 등)를 모으고 'Aggregated' 탭으로 POST 합니다.
async function fetchTable() {
  const first = await fetchText(BASE_URL, { headers: HEADERS }, 3);
  const page = first.text;

  const formTag = /<form\b[^>]*>/i.exec(page);
  if (!formTag) {
    throw new Error("QuikStrike 폼을 찾지 못했습니다.");
  }
  const postUrl = new URL(attr(formTag[0], "action") || BASE_URL, first.url).toString();

  const fields = new URLSearchParams();
  const inputRe = /<input\b[^>]*>/gi;
  let input;
  while ((input = inputRe.exec(page)) !== null) {
    const tag = input[0];
    const name = attr(tag, "name");
    if (!name) {
      continue;
    }
    const type = (attr(tag, "type") || "").toLowerCase();
    if (type === "submit" || type === "button" || type === "image") {
      continue;
    }
    fields.set(name, attr(tag, "value") || "");
  }

  const target = findPostbackTarget(page, "Aggregated");
  if (!target) {
    throw new Error("'Aggregated' 탭을 찾지 못했습니다.");
  }
  fields.set("__EVENTTARGET", target);
  fields.set("__EVENTARGUMENT", "");

  const headers = Object.assign({}, HEADERS, {
    "Content-Type": "application/x-www-form-urlencoded",
    Origin: "https://cmegroup-tools.quikstrike.net",
  });
  if (first.cookie) {
    headers.Cookie = first.cookie;
  }
  const posted = await fetchText(
    postUrl,
    { method: "POST", headers: headers, body: fields.toString() },
    3
  );
  return parseTable(posted.text);
}

// 표에는 시각이 없으므로, 받아 온 시점을 한국시간으로 적습니다.
function kstStamp(date) {
  const shifted = new Date(date.getTime() + KST_OFFSET_MS);
  return (
    shifted.getUTCFullYear() +
    "-" +
    pad2(shifted.getUTCMonth() + 1) +
    "-" +
    pad2(shifted.getUTCDate()) +
    " " +
    pad2(shifted.getUTCHours()) +
    ":" +
    pad2(shifted.getUTCMinutes())
  );
}

module.exports = async function handler(request, response) {
  try {
    const table = await fetchTable();
    const payload = {
      updated: kstStamp(new Date()),
      source: "CME Group FedWatch",
      title: table.title,
      columns: table.columns,
      rows: table.rows,
    };
    lastGood = payload;
    response.setHeader("Content-Type", "application/json; charset=utf-8");
    // 5분은 CDN 이 그대로 주고, 그 뒤 30분은 옛 값을 먼저 보여 주며 새로 받습니다.
    response.setHeader("Cache-Control", "public, s-maxage=300, stale-while-revalidate=1800");
    response.status(200).send(JSON.stringify(payload));
  } catch (error) {
    response.setHeader("Content-Type", "application/json; charset=utf-8");
    if (lastGood) {
      response.setHeader("Cache-Control", "public, s-maxage=60, stale-while-revalidate=1800");
      response.status(200).send(JSON.stringify(lastGood));
      return;
    }
    response.setHeader("Cache-Control", "no-store");
    response.status(502).send(JSON.stringify({ error: String((error && error.message) || error) }));
  }
};

// 검증용: 표 파서만 따로 시험할 수 있게 열어 둡니다.
module.exports.parseTable = parseTable;
module.exports.findPostbackTarget = findPostbackTarget;
module.exports.formatDate = formatDate;
