# -*- coding: utf-8 -*-
"""홈페이지 '공포·탐욕 지수' 오른쪽에 넣는 CME FedWatch 표 이미지를 매일 갱신합니다.

- CME FedWatch(https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html)는
  QuikStrike 위젯을 iframe 으로 띄우고, 표는 서버에서 HTML 로 그려 줍니다.
- QuikStrike 는 CME 페이지에서 온 Referer 를 확인하므로 Referer 를 붙여 접속한 뒤,
  'Aggregated' 탭(postback)을 눌러 회의일 × 금리구간 확률 표를 받습니다.
- 표를 Pillow 로 그림(Premium/market/fedwatch.png)으로 그려 index.html 에서 보여 줍니다.
  · 가장 높은 확률 = 파랑, 나머지 0% 초과 확률 = 노랑 (CME 화면과 같은 색)
- 표 내용(회의일·확률)을 fedwatch-data.json 에 함께 남겨, 지난 실행과 같으면 그림을 다시 그리지 않습니다.
  (1시간마다 돌아도 바뀐 것이 없을 때 불필요한 커밋이 쌓이지 않습니다)
- GitHub Actions(.github/workflows/update-fedwatch.yml)에서 매시간 실행합니다.
"""
import datetime
import io
import json
import pathlib
import re
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont

HERE = pathlib.Path(__file__).resolve().parent
OUT_PNG = HERE / "fedwatch.png"
SNAPSHOT_JSON = HERE / "fedwatch-data.json"

BASE_URL = "https://cmegroup-tools.quikstrike.net/User/QuikStrikeView.aspx?viewitemid=IntegratedFedWatchTool"
REFERER = "https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": REFERER,
}

KST = datetime.timezone(datetime.timedelta(hours=9))

TITLE_BG = "#f2f2f2"
HEAD_BG = "#ffffff"
BLUE = "#b7e6f9"
YELLOW = "#fff9c4"
WHITE = "#ffffff"
BORDER = "#cccccc"
OUTER = "#333333"
TEXT = "#111111"
MUTED = "#777777"

PAD_X = 18          # 셀 좌우 여백(2배 해상도 기준)
TITLE_H = 66
HEAD_H = 54
ROW_H = 52
FOOT_H = 34
TITLE_FONT = 28
HEAD_FONT = 24
BODY_FONT = 26
DATE_FONT = 24
FOOT_FONT = 18

FONT_PATHS = [
    ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf"),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
]


def log(message):
    print(message, flush=True)


def load_fonts():
    """굵은 글꼴/보통 글꼴 경로를 찾습니다. 없으면 Pillow 기본 글꼴을 씁니다."""
    for bold_path, regular_path in FONT_PATHS:
        if pathlib.Path(bold_path).exists() and pathlib.Path(regular_path).exists():
            return bold_path, regular_path
    return None, None


def font_pair(size):
    bold_path, regular_path = load_fonts()
    if bold_path:
        return (
            ImageFont.truetype(bold_path, size),
            ImageFont.truetype(regular_path, size),
        )
    default = ImageFont.load_default()
    return default, default


def http_get(session, url, tries=4, timeout=40):
    last_error = None
    for attempt in range(tries):
        try:
            response = session.get(url, timeout=timeout)
            if response.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            response.raise_for_status()
            return response
        except requests.RequestException as error:
            last_error = error
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("FedWatch 페이지를 읽지 못했습니다: %s" % last_error)


def http_post(session, url, data, tries=3, timeout=40):
    last_error = None
    for attempt in range(tries):
        try:
            response = session.post(url, data=data, timeout=timeout)
            if response.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            response.raise_for_status()
            return response
        except requests.RequestException as error:
            last_error = error
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("FedWatch 표를 읽지 못했습니다: %s" % last_error)


def fetch_table():
    """Aggregated 탭의 표를 (제목, 금리구간 목록, [(회의일, [확률...])...]) 으로 돌려줍니다."""
    session = requests.Session()
    session.headers.update(HEADERS)

    response = http_get(session, BASE_URL)
    soup = BeautifulSoup(response.text, "html.parser")
    form = soup.find("form")
    if form is None:
        raise RuntimeError("QuikStrike 폼을 찾지 못했습니다.")

    # 'Aggregated' 탭의 __doPostBack 대상 이름을 그대로 읽습니다.
    link = soup.find("a", string=re.compile(r"^\s*Aggregated\s*$"))
    postback = re.search(r"__doPostBack\('([^']+)'", link.get("href", "")) if link else None
    if postback is None:
        raise RuntimeError("'Aggregated' 탭을 찾지 못했습니다.")
    event_target = postback.group(1)

    data = {}
    for field in form.find_all("input"):
        name = field.get("name")
        if not name:
            continue
        if (field.get("type") or "").lower() in ("submit", "button", "image"):
            continue
        data[name] = field.get("value", "")
    data["__EVENTTARGET"] = event_target
    data["__EVENTARGUMENT"] = ""

    action = urljoin(response.url, form.get("action"))
    response = http_post(session, action, data)
    soup = BeautifulSoup(response.text, "html.parser")

    for table in soup.find_all("table"):
        rows = [
            [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"], recursive=False)]
            for tr in table.find_all("tr")
        ]
        title = ""
        for row in rows:
            for cell in row:
                if "Aggregated Meeting Probabilities" in cell:
                    title = cell
                    break
            if title:
                break
        if not title:
            continue

        header_index = None
        for index, row in enumerate(rows):
            if row and row[0].strip().lower().startswith("meeting date"):
                header_index = index
                break
        if header_index is None:
            continue

        columns = [cell.strip() for cell in rows[header_index][1:] if cell.strip()]
        data_rows = []
        for row in rows[header_index + 1:]:
            if len(row) != len(columns) + 1:
                continue
            date_text = row[0].strip()
            values = []
            for cell in row[1:]:
                match = re.search(r"(\d+(?:\.\d+)?)\s*%", cell)
                if not match:
                    break
                values.append(float(match.group(1)))
            if len(values) != len(columns):
                continue
            data_rows.append((date_text, values))
        if data_rows:
            return title, columns, data_rows

    raise RuntimeError("Aggregated 확률 표를 찾지 못했습니다.")


def format_date(text):
    for pattern in ("%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.datetime.strptime(text.strip(), pattern).strftime("%Y/%m/%d")
        except ValueError:
            pass
    return text.strip()


def text_size(font, text):
    """Pillow 7~10 모두에서 쓸 수 있게 글자 폭·높이를 잽니다."""
    if hasattr(font, "getbbox"):
        box = font.getbbox(text)
        return box[2] - box[0], box[3] - box[1]
    return font.getsize(text)


def text_width(text, font):
    return text_size(font, text)[0]


def draw_center(draw, cx, cy, text, font, fill):
    width, height = text_size(font, text)
    draw.text((cx - width / 2, cy - height / 2), text, font=font, fill=fill)


def draw_left_middle(draw, x, cy, text, font, fill):
    width, height = text_size(font, text)
    draw.text((x, cy - height / 2), text, font=font, fill=fill)



def render(title, columns, rows, updated):
    """CME 화면과 같은 모양의 표를 PNG 로 그립니다."""
    bold_title, _ = font_pair(TITLE_FONT)
    bold_head, _ = font_pair(HEAD_FONT)
    _, regular_body = font_pair(BODY_FONT)
    _, regular_date = font_pair(DATE_FONT)
    _, foot = font_pair(FOOT_FONT)

    dates = [(format_date(text), values) for text, values in rows]
    header_labels = ["Meeting Date"] + columns

    date_width = max(
        text_width("Meeting Date", bold_head),
        max(text_width(d, regular_date) for d, _ in dates),
        text_width("0000/00/00", regular_date),
    ) + PAD_X * 2
    col_width = max(
        max(text_width(label, bold_head) for label in columns),
        text_width("100.00%", regular_body),
    ) + PAD_X * 2

    width = date_width + col_width * len(columns)
    title_width = text_width(title.upper(), bold_title) + PAD_X * 2
    if title_width > width:
        # 제목이 잘리지 않도록 남는 폭을 금리구간 열에 나눠 줍니다.
        col_width += (title_width - width) / len(columns)
        width = date_width + col_width * len(columns)
    width = int(round(width))
    height = TITLE_H + HEAD_H + ROW_H * len(dates) + FOOT_H

    image = Image.new("RGB", (width, height), WHITE)
    draw = ImageDraw.Draw(image)

    # 제목 줄
    draw.rectangle([0, 0, width, TITLE_H], fill=TITLE_BG)
    draw_center(draw, width / 2, TITLE_H / 2, title.upper(), bold_title, TEXT)

    # 열 제목 줄
    top = TITLE_H
    draw.rectangle([0, top, width, top + HEAD_H], fill=HEAD_BG)
    x = 0
    for index, label in enumerate(header_labels):
        cell_width = date_width if index == 0 else col_width
        draw_center(
            draw, x + cell_width / 2, top + HEAD_H / 2, label, bold_head, TEXT
        )
        x += cell_width

    # 데이터 줄
    top += HEAD_H
    for date_text, values in dates:
        maximum = max(values) if values else 0.0
        draw.rectangle([0, top, width, top + ROW_H], fill=WHITE)
        for index, value in enumerate(values):
            color = WHITE
            if value > 0 and value == maximum:
                color = BLUE
            elif value > 0:
                color = YELLOW
            cell_left = date_width + index * col_width
            draw.rectangle(
                [cell_left, top, cell_left + col_width, top + ROW_H], fill=color
            )
            draw_center(
                draw, cell_left + col_width / 2, top + ROW_H / 2,
                "%.2f%%" % value, regular_body, TEXT,
            )
        draw_center(
            draw, date_width / 2, top + ROW_H / 2, date_text, regular_date, TEXT
        )
        top += ROW_H

    # 안내 줄
    draw_left_middle(
        draw, PAD_X, top + FOOT_H / 2,
        "Source: CME Group FedWatch  ·  As of %s KST" % updated,
        foot, MUTED,
    )

    # 격자
    draw.line([0, TITLE_H, width, TITLE_H], fill=OUTER, width=2)
    for index in range(len(dates) + 1):
        y = TITLE_H + HEAD_H + index * ROW_H
        draw.line(
            [0, y, width, y],
            fill=OUTER if index in (0, len(dates)) else BORDER, width=1,
        )
    draw.line([0, height - FOOT_H, width, height - FOOT_H], fill=BORDER, width=1)

    x = 0
    for index in range(len(header_labels) + 1):
        draw.line(
            [x, TITLE_H, x, height - FOOT_H],
            fill=OUTER if index in (0, len(header_labels)) else BORDER, width=1,
        )
        if index < len(header_labels):
            x += date_width if index == 0 else col_width

    draw.rectangle([0, 0, width - 1, height - 1], outline=OUTER, width=2)

    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    OUT_PNG.write_bytes(buffer.getvalue())
    return width, height


def load_snapshot():
    """직전에 그린 표의 내용(회의일·확률)을 읽습니다. 내용이 같으면 그림을 다시 그리지 않습니다."""
    try:
        data = json.loads(SNAPSHOT_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        return None
    return data


def main():
    title, columns, rows = fetch_table()
    rows = [(text, [round(float(value), 2) for value in values]) for text, values in rows]
    snapshot = {
        "title": title,
        "columns": columns,
        "rows": [[text, values] for text, values in rows],
    }
    previous = load_snapshot()
    if previous and all(previous.get(key) == snapshot[key] for key in snapshot):
        log("FedWatch 표가 지난 실행과 같아 이미지를 그대로 둡니다.")
        return

    updated = datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    width, height = render(title, columns, rows, updated)
    snapshot["updated"] = updated
    SNAPSHOT_JSON.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    log("FedWatch 표 저장: %s (%dx%d, %d개 회의, %d개 구간)"
        % (OUT_PNG.name, width, height, len(rows), len(columns)))
    for date_text, values in rows:
        log("  %s  %s  (합계 %.2f%%)"
            % (format_date(date_text),
               "  ".join("%.2f%%" % value for value in values),
               sum(values)))


if __name__ == "__main__":
    main()

