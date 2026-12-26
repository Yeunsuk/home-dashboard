"""초경량 정적 서빙 + 공지사항 프록시 서버. 외부 라이브러리 없음(표준 라이브러리만 사용)."""
import hashlib
import html
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", 5173))
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; HomeDashboard/1.0)"}
MAX_PAGE_BYTES = 5 * 1024 * 1024
MAX_BODY_BYTES = 256 * 1024
ROOT = os.path.dirname(os.path.abspath(__file__))
# 이 목록에 있는 파일만 서빙 (임의 파일 읽기 방지)
STATIC_FILES = {
    "index.html": "text/html; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
}

# 컨테이너에서는 DATA_DIR로 이미지 밖 폴더를 지정해 재배포해도 목록을 유지한다
DATA_DIR = os.environ.get("DATA_DIR", ROOT)
DASHBOARD_FILE = "dashboard.json"
# 예전 버전이 쓰던 파일. dashboard.json이 없을 때 읽어서 옮긴다
OLD_FILES = ("services.json", "notices.json", "settings.json")

# 카드 가로, 세로(px). 예전 작게/보통/크게(s/m/l)는 이 값으로 바꾼다
CARD_WIDTHS = range(80, 801)
CARD_HEIGHTS = range(60, 801)
OLD_SIZES = {
    "service": {"s": (150, 100), "m": (220, 130), "l": (300, 170)},
    "notice": {"s": (200, 180), "m": (260, 200), "l": (340, 240)},
}
FONT_SIZES = range(12, 23)
NOTICE_LIMITS = range(1, 21)
NOTICE_SKIPS = range(0, 21)
MAX_PANELS = 20
MAX_ITEMS = 100

# 아이콘은 내용의 해시를 이름으로 저장한다
ICON_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "gif": "image/gif",
    "ico": "image/x-icon",
    "webp": "image/webp",
    "svg": "image/svg+xml",
}
ICON_PATH = re.compile(r"/icons/([0-9a-f]{16}\.(?:%s))" % "|".join(ICON_TYPES))
MAX_ICON_BYTES = 1024 * 1024

# 기기 사이에 텍스트와 파일을 잠깐 옮기는 메모. 목록은 memos.json, 파일은 memos/<id>에 둔다
MEMO_FILE = "memos.json"
MEMO_SLOTS = 4
MAX_MEMO_TEXT = 50000
MAX_MEMO_BYTES = 200 * 1024 * 1024
MEMO_PATH = re.compile(r"/api/memos/([0-9a-f]{32})")
memo_lock = threading.Lock()

# 읽은 글: {패널 id: {공지 주소: [글 id]}}. 공지마다 화면에 보이는 글만 남긴다
READ_FILE = "read.json"
READ_ID = re.compile(r"[0-9a-f]{16}")
read_lock = threading.Lock()


def data_path(*names):
    return os.path.join(DATA_DIR, *names)


def load_json(filename, default):
    try:
        with open(data_path(filename), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write_file(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


# ---- 대시보드 데이터 검사 ----


def clean_name(value, max_len=60):
    name = str(value or "").strip()
    if not 0 < len(name) <= max_len:
        raise ValueError("invalid name")
    return name


def clean_url(value):
    # javascript: 같은 주소가 저장되지 않게 http/https만 허용
    url = str(value or "").strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or len(url) > 2048:
        raise ValueError("invalid url")
    return url


def clean_choice(value, allowed, default):
    value = default if value is None else value
    if type(value) not in (int, str) or value not in allowed:
        raise ValueError("invalid option")
    return value


def clean_service(item):
    if not isinstance(item, dict):
        raise ValueError("object required")
    icon = str(item.get("icon") or "")
    if icon and not ICON_PATH.fullmatch(icon):
        raise ValueError("invalid icon")
    return {"name": clean_name(item.get("name")), "url": clean_url(item.get("url")), "icon": icon}


def clean_notice(item):
    if not isinstance(item, dict):
        raise ValueError("object required")
    return {
        "name": clean_name(item.get("name")),
        "url": clean_url(item.get("url")),
        "limit": clean_choice(item.get("limit"), NOTICE_LIMITS, 5),
        "skip": clean_choice(item.get("skip"), NOTICE_SKIPS, 0),
    }


def clean_flag(value, default=False):
    value = default if value is None else value
    if not isinstance(value, bool):
        raise ValueError("invalid option")
    return value


def clean_items(data, clean):
    if not isinstance(data, list) or len(data) > MAX_ITEMS:
        raise ValueError("invalid items")
    return [clean(item) for item in data]


# 서비스 패널과 공지 패널은 따로 있다. 대시보드 키 -> (카드 종류, 항목 검사)
PANEL_KINDS = {
    "servicePanels": ("service", clean_service),
    "noticePanels": ("notice", clean_notice),
}


def split_old_panels(panels):
    # 예전에는 한 패널에 서비스와 공지가 함께 있었다. 같은 이름의 서비스 패널, 공지 패널로 나눈다
    if not isinstance(panels, list):
        raise ValueError("invalid panels")
    split = {key: [] for key in PANEL_KINDS}
    for panel in panels:
        if not isinstance(panel, dict):
            raise ValueError("object required")
        for key, (kind, _) in PANEL_KINDS.items():
            size = panel.get(f"{kind}Size", "m")
            width, height = OLD_SIZES[kind].get(size if isinstance(size, str) else "m", OLD_SIZES[kind]["m"])
            split[key].append(
                {
                    "id": panel.get("id"),
                    "name": panel.get("name"),
                    "width": panel.get(f"{kind}Width", width),
                    "height": panel.get(f"{kind}Height", height),
                    "items": panel.get(f"{kind}s", []),
                }
            )
    return split


def clean_panels(panels, kind, clean):
    if not isinstance(panels, list) or not 0 < len(panels) <= MAX_PANELS:
        raise ValueError("invalid panels")
    width, height = OLD_SIZES[kind]["m"]
    cleaned, ids = [], set()
    for panel in panels:
        if not isinstance(panel, dict):
            raise ValueError("object required")
        panel_id = str(panel.get("id", ""))
        if not re.fullmatch(r"[a-z0-9-]{1,32}", panel_id) or panel_id in ids:
            raise ValueError("invalid panel id")
        ids.add(panel_id)
        cleaned.append(
            {
                "id": panel_id,
                "name": clean_name(panel.get("name"), 40),
                "width": clean_choice(panel.get("width"), CARD_WIDTHS, width),
                "height": clean_choice(panel.get("height"), CARD_HEIGHTS, height),
                # 켜면 줄마다 카드 개수를 고르게 나눈다
                "balance": clean_flag(panel.get("balance")),
                "items": clean_items(panel.get("items", []), clean),
            }
        )
    return cleaned


def clean_dashboard(data):
    # 글자 크기는 화면 전체에, 카드 크기와 항목은 패널마다 둔다
    if not isinstance(data, dict):
        raise ValueError("object required")
    if "panels" in data and not any(key in data for key in PANEL_KINDS):
        data = {**data, **split_old_panels(data["panels"])}
    return {
        "fontSize": clean_choice(data.get("fontSize"), FONT_SIZES, 16),
        **{key: clean_panels(data.get(key), kind, clean) for key, (kind, clean) in PANEL_KINDS.items()},
    }


def old_items(filename, clean):
    items = []
    for item in load_json(filename, []):
        try:
            # 예전에는 아이콘을 외부 주소로 저장했으므로 버린다
            items.append(clean({**item, "icon": ""} if isinstance(item, dict) else item))
        except ValueError:
            pass
    return items[:MAX_ITEMS]


def old_dashboard():
    # 예전에는 목록이 하나였고 settings.json의 패널이 주소로 항목을 골랐다
    services = old_items(OLD_FILES[0], clean_service)
    notices = old_items(OLD_FILES[1], clean_notice)
    fallback = {"panels": [{"id": "main", "name": "기본", "services": services, "notices": notices}]}
    settings = load_json(OLD_FILES[2], None)
    if not isinstance(settings, dict) or not isinstance(settings.get("panels"), list):
        return clean_dashboard(fallback)

    def pick(items, urls):
        return [item for item in items if isinstance(urls, list) and item["url"] in urls]

    panels = [
        {**panel, "services": pick(services, panel.get("services")), "notices": pick(notices, panel.get("notices"))}
        for panel in settings["panels"]
        if isinstance(panel, dict)
    ]
    try:
        return clean_dashboard({"fontSize": settings.get("fontSize"), "panels": panels})
    except ValueError:
        return clean_dashboard(fallback)


def load_dashboard():
    data = load_json(DASHBOARD_FILE, None)
    if data is None:
        return old_dashboard()
    try:
        # 예전 형식(한 패널에 서비스와 공지, 카드 크기 s/m/l)도 지금 형식으로 맞춘다
        return clean_dashboard(data)
    except ValueError:
        return data


def save_dashboard(dashboard):
    body = json.dumps(dashboard, ensure_ascii=False, indent=2).encode("utf-8")
    write_file(data_path(DASHBOARD_FILE), body)
    remove_unused_icons(dashboard)
    remove_unused_read(dashboard)


def remove_unused_icons(dashboard):
    used = {
        ICON_PATH.fullmatch(service["icon"]).group(1)
        for panel in dashboard["servicePanels"]
        for service in panel["items"]
        if service["icon"]
    }
    try:
        names = os.listdir(data_path("icons"))
    except FileNotFoundError:
        return
    for name in names:
        if name not in used:
            os.remove(data_path("icons", name))


# ---- 메모 ----


class MemoFull(Exception):
    pass


def memo_list():
    return {"items": load_json(MEMO_FILE, []), "slots": MEMO_SLOTS, "maxBytes": MAX_MEMO_BYTES}


def save_memos(items):
    write_file(data_path(MEMO_FILE), json.dumps(items, ensure_ascii=False, indent=2).encode("utf-8"))


def add_memo(memo):
    with memo_lock:
        items = load_json(MEMO_FILE, [])
        if len(items) >= MEMO_SLOTS:
            raise MemoFull
        save_memos([*items, {**memo, "created": int(time.time())}])


def delete_memo(memo_id):
    with memo_lock:
        items = load_json(MEMO_FILE, [])
        save_memos([item for item in items if item["id"] != memo_id])
    remove_memo_file(memo_id)


def remove_memo_file(name):
    try:
        os.remove(data_path("memos", name))
    except OSError:
        pass  # 텍스트 메모이거나 내려받는 중. 남은 파일은 서버를 켤 때 지운다


def remove_unused_memo_files():
    # 올리다 끊긴 파일과 지우지 못한 파일을 정리한다
    used = {item["id"] for item in load_json(MEMO_FILE, [])}
    if os.path.isdir(data_path("memos")):
        for name in os.listdir(data_path("memos")):
            if name not in used:
                remove_memo_file(name)


def clean_memo_text(data):
    text = data.get("text") if isinstance(data, dict) else None
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_MEMO_TEXT:
        raise ValueError("invalid text")
    return text


def clean_file_name(value):
    # 경로와 제어 문자를 뺀 이름만 쓴다. 저장할 때는 id를 쓰고, 이 이름은 보여 주고 내려받을 때만 쓴다
    name = re.split(r"[\\/]", urllib.parse.unquote(value))[-1]
    return re.sub(r"[\x00-\x1f\x7f]", "", name).strip()[-200:] or "파일"


# ---- 외부 연결 ----


# 공지 주소는 화면에서 입력받으므로, 서버를 통해 내부망을 들여다보지 못하게 공인 주소에만 연결한다.
# 실제로 연결된 주소를 검사하므로 리다이렉트와 DNS 변조도 막힌다.
def public_connection(*args, **kwargs):
    sock = socket.create_connection(*args, **kwargs)
    if not ipaddress.ip_address(sock.getpeername()[0]).is_global:
        sock.close()
        raise OSError("private address not allowed")
    return sock


class PublicHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = public_connection


class PublicHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = public_connection


class PublicHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(PublicHTTPConnection, req)


class PublicHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(PublicHTTPSConnection, req)


def make_opener(http_handler, https_handler):
    # file:, ftp: 처리기와 프록시 없이 http/https만 다룬다
    opener = urllib.request.OpenerDirector()
    for handler in (
        http_handler,
        https_handler,
        urllib.request.HTTPRedirectHandler,
        urllib.request.HTTPDefaultErrorHandler,
        urllib.request.HTTPErrorProcessor,
        urllib.request.UnknownHandler,
    ):
        opener.add_handler(handler())
    return opener


opener = make_opener(PublicHTTPHandler, PublicHTTPSHandler)
# 서비스는 대부분 내부망에 있으므로 아이콘은 내부 주소에서도 받는다. 이미지로 확인된 것만 저장한다
icon_opener = make_opener(urllib.request.HTTPHandler, urllib.request.HTTPSHandler)


def read_url(url_opener, url, limit, timeout=20):
    req = urllib.request.Request(url, headers=HEADERS)
    with url_opener.open(req, timeout=timeout) as resp:
        data = resp.read(limit + 1)
        if len(data) > limit:
            raise ValueError("too large")
        return data, resp.geturl()


def fetch(url):
    data, _ = read_url(opener, url, MAX_PAGE_BYTES)
    return data.decode("utf-8", errors="replace")


# ---- 아이콘 ----


def image_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"GIF8"):
        return "gif"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "ico"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    head = data[:2048].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head):
        return "svg"
    return None


def is_public_host(hostname):
    try:
        infos = socket.getaddrinfo(hostname, None)
    except OSError:
        return False
    return all(ipaddress.ip_address(info[4][0].split("%")[0]).is_global for info in infos)


def page_icons(site_url):
    # 첫 화면의 <link rel="icon"> 들
    try:
        data, final_url = read_url(icon_opener, site_url, MAX_PAGE_BYTES, timeout=8)
    except (OSError, ValueError, http.client.HTTPException):
        return []
    page = data.decode("utf-8", errors="replace")
    icons = []
    for tag in re.findall(r"<link\b[^>]*>", page, re.I):
        rel = re.search(r"""\brel\s*=\s*["']?([^"'>]+)""", tag, re.I)
        href = re.search(r"""\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", tag, re.I)
        if rel and href and "icon" in rel.group(1).lower():
            icons.append(urllib.parse.urljoin(final_url, html.unescape(next(filter(None, href.groups()), ""))))
    return icons[:5]


def icon_candidates(site_url, icon_url):
    if icon_url:
        yield icon_url
        return
    yield from page_icons(site_url)
    yield urllib.parse.urljoin(site_url, "/favicon.ico")
    # 내부망과 Tailscale 주소는 구글에 보내지 않는다
    host = urllib.parse.urlparse(site_url).hostname
    if is_public_host(host):
        yield "https://www.google.com/s2/favicons?" + urllib.parse.urlencode({"domain": host, "sz": 64})


def cache_icon(site_url, icon_url=""):
    """아이콘을 한 번 내려받아 DATA_DIR/icons에 저장하고 화면에서 쓸 경로를 돌려준다. 못 찾으면 빈 문자열."""
    for candidate in icon_candidates(site_url, icon_url):
        if urllib.parse.urlparse(candidate).scheme not in ("http", "https"):
            continue
        try:
            data, _ = read_url(icon_opener, candidate, MAX_ICON_BYTES, timeout=8)
        except (OSError, ValueError, http.client.HTTPException):
            continue
        kind = image_type(data)
        if not kind:
            continue
        name = f"{hashlib.sha256(data).hexdigest()[:16]}.{kind}"
        os.makedirs(data_path("icons"), exist_ok=True)
        write_file(data_path("icons", name), data)
        return f"/icons/{name}"
    return ""


# ---- 공지 파서 ----


def parse_board(page, base_url, count):
    # 글 주소가 ?mode=view로 시작하는 게시판
    pattern = re.compile(
        r'<a href="(\?mode=view[^"]+)"[^>]*title="[^"]*">.*?<span>(.*?)</span>'
        r'.*?class="b-date">\s*([\d.]+)\s*</span>',
        re.S,
    )
    items = []
    seen = set()
    for href, title, date in pattern.findall(page):
        href = html.unescape(href)
        if href in seen:
            continue
        seen.add(href)
        link = urllib.parse.urljoin(base_url, href)
        items.append({"title": html.unescape(title).strip(), "date": date.strip(), "link": link})
        if len(items) >= count:
            break
    return items


def parse_widget(page, base_url, count):
    # 첫 화면의 공지 위젯. 상세글은 로그인이 필요할 수 있어 링크는 첫 화면으로 연결
    items = []
    for pos in (m.start() for m in re.finditer(r'class="box notice"', page)):
        chunk = page[pos : pos + 2500]
        heading_m = re.search(r"<h4[^>]*>(.*?)</h4>", chunk, re.S)
        heading = re.sub("<[^>]+>", "", heading_m.group(1)).strip() if heading_m else ""
        for title, date in re.findall(
            r'<span class="title">(.*?)</span>.*?data-format="Y-m-d"[^>]*>(.*?)</time>', chunk, re.S
        ):
            items.append(
                {
                    "title": f"[{heading}] {html.unescape(title).strip()}",
                    "date": date.strip(),
                    "link": urllib.parse.urljoin(base_url, "/"),
                }
            )
            if len(items) >= count:
                return items
    return items


def parse_program(page, base_url, count):
    # 비교과 프로그램 목록
    pattern = re.compile(
        r'<a href="(/ko/program/all/view/\d+)"[^>]*data-idx="\d+">'
        r'.*?<span class="institution">(.*?)</span>'
        r'.*?<b class="title">(.*?)</b>',
        re.S,
    )
    items = []
    for href, dept, title in pattern.findall(page)[:count]:
        items.append(
            {
                "title": f"[{dept.strip()}] {html.unescape(title).strip()}",
                "date": "",
                "link": urllib.parse.urljoin(base_url, href),
            }
        )
    return items


PARSERS = (parse_board, parse_widget, parse_program)


def parse_notice(page, base_url, limit=5, skip=0):
    # 사이트를 코드에 적지 않고, 페이지 모양에 맞는 파서를 찾는다. 위에서 skip개는 뺀다(고정 공지 등)
    for parser in PARSERS:
        items = parser(page, base_url, skip + limit)
        if items:
            return items[skip:]
    return []


def notice_id(item):
    # 위젯형 공지는 링크가 모두 같으므로 제목도 넣는다. 제목이 고쳐지면 다시 안 읽은 공지가 된다
    return hashlib.sha256(f"{item['link']}\n{item['title']}".encode("utf-8")).hexdigest()[:16]


def save_read(read):
    write_file(data_path(READ_FILE), json.dumps(read, ensure_ascii=False, indent=2).encode("utf-8"))


def with_read(panel_id, url, items):
    items = [{**item, "id": notice_id(item)} for item in items]
    shown = {item["id"] for item in items}
    with read_lock:
        read = load_json(READ_FILE, {})
        ids = read.get(panel_id, {}).get(url, [])
        # 새 글에 밀려 화면에서 사라진 글은 지운다
        kept = [i for i in ids if i in shown]
        if kept != ids:
            read[panel_id][url] = kept
            save_read(read)
    return [{**item, "read": item["id"] in kept} for item in items]


def set_read(data):
    if not isinstance(data, dict):
        raise ValueError("object required")
    panel_id, url, item_id = (str(data.get(key) or "") for key in ("panel", "url", "id"))
    notice = find_notice(panel_id, url)
    if not notice or not READ_ID.fullmatch(item_id):
        raise ValueError("unknown notice")
    value = clean_flag(data.get("read"))
    with read_lock:
        read = load_json(READ_FILE, {})
        urls = read.setdefault(panel_id, {})
        ids = [i for i in urls.get(url, []) if i != item_id]
        if value:
            ids.append(item_id)
        urls[url] = ids[-notice["limit"]:]
        save_read(read)
    return {"id": item_id, "read": value}


def remove_unused_read(dashboard):
    # 지운 패널과 공지의 읽음 표시를 지운다
    used = {panel["id"]: {item["url"] for item in panel["items"]} for panel in dashboard["noticePanels"]}
    with read_lock:
        read = load_json(READ_FILE, {})
        kept = {
            panel_id: {url: ids for url, ids in urls.items() if url in used[panel_id]}
            for panel_id, urls in read.items()
            if panel_id in used
        }
        if kept != read:
            save_read(kept)


def find_notice(panel_id, url):
    for panel in load_dashboard()["noticePanels"]:
        if panel["id"] == panel_id:
            return next((notice for notice in panel["items"] if notice["url"] == url), None)
    return None


# ---- HTTP ----


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # 조용히

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, content_type, headers=()):
        try:
            f = open(path, "rb")
        except FileNotFoundError:
            self.send_response(404)
            self.end_headers()
            return
        # 큰 파일도 있으므로 메모리에 한 번에 올리지 않고 나눠 보낸다
        with f:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            shutil.copyfileobj(f, self.wfile)

    def read_json(self):
        # JSON 타입만 받아서 다른 웹사이트가 몰래 요청하는 것(CSRF) 차단
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": "json required"})
            return None
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= MAX_BODY_BYTES:
                raise ValueError("bad length")
            return json.loads(self.rfile.read(length))
        except ValueError as e:
            self.send_json(400, {"error": str(e)})
            return None

    def do_PUT(self):
        path = urllib.parse.urlparse(self.path).path
        if path not in ("/api/dashboard", "/api/read"):
            self.send_json(404, {"error": "not found"})
            return
        data = self.read_json()
        if data is None:
            return
        try:
            if path == "/api/read":
                self.send_json(200, set_read(data))
                return
            dashboard = clean_dashboard(data)
        except ValueError as e:
            self.send_json(400, {"error": str(e)})
            return
        save_dashboard(dashboard)
        self.send_json(200, dashboard)

    def do_DELETE(self):
        memo = MEMO_PATH.fullmatch(urllib.parse.urlparse(self.path).path)
        if not memo:
            self.send_json(404, {"error": "not found"})
            return
        delete_memo(memo.group(1))
        self.send_json(200, memo_list())

    def finish_memo(self, memo):
        try:
            add_memo(memo)
        except (MemoFull, ValueError, OSError) as e:
            # 응답하기 전에 받아 둔 파일부터 지운다
            remove_memo_file(memo["id"])
            if isinstance(e, MemoFull):
                self.send_json(409, {"error": "빈 칸이 없음"})
            elif isinstance(e, ValueError):
                self.send_json(400, {"error": str(e)})
            else:
                self.send_json(500, {"error": "저장 실패"})
            return
        self.send_json(200, memo_list())

    def post_memo_text(self):
        data = self.read_json()
        if data is None:
            return
        try:
            text = clean_memo_text(data)
        except ValueError as e:
            self.send_json(400, {"error": str(e)})
            return
        self.finish_memo({"id": uuid.uuid4().hex, "type": "text", "text": text})

    def post_memo_file(self):
        # 다른 웹사이트는 허락 없이 이 헤더를 붙일 수 없으므로 몰래 올리는 것(CSRF)도 막힌다
        name = self.headers.get("X-File-Name")
        length = self.headers.get("Content-Length", "")
        if not name or not re.fullmatch(r"[0-9]{1,15}", length):
            self.send_json(400, {"error": "file required"})
            return
        size = int(length)
        if size > MAX_MEMO_BYTES:
            self.send_json(413, {"error": "파일이 너무 큼"})
            return
        memo_id = uuid.uuid4().hex
        path = data_path("memos", memo_id)
        try:
            self.connection.settimeout(60)
            os.makedirs(data_path("memos"), exist_ok=True)
            with open(path, "wb") as f:
                left = size
                while left:
                    chunk = self.rfile.read(min(left, 64 * 1024))
                    if not chunk:
                        raise OSError("upload interrupted")
                    f.write(chunk)
                    left -= len(chunk)
            with open(path, "rb") as f:
                kind = image_type(f.read(2048))
        except OSError:
            remove_memo_file(memo_id)
            self.send_json(500, {"error": "파일 저장 실패"})
            return
        self.finish_memo(
            {"id": memo_id, "type": "file", "name": clean_file_name(name), "size": size, "image": kind or ""}
        )

    def get_memo_file(self, memo_id):
        memo = next((m for m in load_json(MEMO_FILE, []) if m["id"] == memo_id and m["type"] == "file"), None)
        if not memo:
            self.send_json(404, {"error": "not found"})
            return
        # 올린 HTML 등이 대시보드 주소에서 열려 실행되지 않게 항상 내려받게 한다
        self.send_file(
            data_path("memos", memo_id),
            ICON_TYPES.get(memo["image"], "application/octet-stream"),
            (
                ("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(memo["name"], safe="")),
                ("Cache-Control", "private, max-age=86400"),
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox"),
            ),
        )

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/memos":
            self.post_memo_text()
            return
        if path == "/api/memos/file":
            self.post_memo_file()
            return
        if path != "/api/icon":
            self.send_json(404, {"error": "not found"})
            return
        data = self.read_json()
        if data is None:
            return
        try:
            site_url = clean_url(data.get("url") if isinstance(data, dict) else None)
            icon_url = clean_url(data["icon"]) if data.get("icon") else ""
        except ValueError as e:
            self.send_json(400, {"error": str(e)})
            return
        self.send_json(200, {"icon": cache_icon(site_url, icon_url)})

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path == "/api/dashboard":
            self.send_json(200, load_dashboard())
            return

        if parsed.path == "/api/memos":
            self.send_json(200, memo_list())
            return

        memo = MEMO_PATH.fullmatch(parsed.path)
        if memo:
            self.get_memo_file(memo.group(1))
            return

        if parsed.path == "/api/notice":
            query = urllib.parse.parse_qs(parsed.query)
            url = query.get("url", [""])[0]
            # 패널에 등록된 공지만 가져온다
            notice = find_notice(query.get("panel", [""])[0], url)
            if not notice:
                self.send_json(400, {"error": "unknown notice"})
                return
            try:
                page = fetch(url)
            except (OSError, ValueError, http.client.HTTPException):
                self.send_json(502, {"error": "불러오기 실패"})
                return
            items = parse_notice(page, url, notice["limit"], notice["skip"])
            if items:
                self.send_json(200, {"items": with_read(query["panel"][0], url, items)})
            else:
                self.send_json(422, {"error": "공지가 없거나 지원하지 않는 게시판"})
            return

        icon = ICON_PATH.fullmatch(parsed.path)
        if icon:
            name = icon.group(1)
            # 이름이 내용의 해시라 바뀌지 않는다. SVG 안의 스크립트는 막는다
            self.send_file(
                data_path("icons", name),
                ICON_TYPES[name.rsplit(".", 1)[1]],
                (
                    ("Cache-Control", "public, max-age=31536000, immutable"),
                    ("X-Content-Type-Options", "nosniff"),
                    ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox"),
                ),
            )
            return

        # 정적 파일 서빙
        name = parsed.path[1:] or "index.html"
        if name not in STATIC_FILES:
            self.send_response(404)
            self.end_headers()
            return
        self.send_file(os.path.join(ROOT, name), STATIC_FILES[name])


if __name__ == "__main__":
    remove_unused_memo_files()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"http://localhost:{PORT}")
    server.serve_forever()
