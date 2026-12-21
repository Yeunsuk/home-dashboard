"""초경량 정적 서빙 + 공지사항 프록시 서버. 외부 라이브러리 없음(표준 라이브러리만 사용)."""
import html
import http.client
import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", 5173))
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; HomeDashboard/1.0)"}
LIMIT = 5
MAX_PAGE_BYTES = 5 * 1024 * 1024
ROOT = os.path.dirname(os.path.abspath(__file__))
# 이 목록에 있는 파일만 서빙 (임의 파일 읽기 방지)
STATIC_FILES = {
    "index.html": "text/html; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
}


# 컨테이너에서는 DATA_DIR로 이미지 밖 폴더를 지정해 재배포해도 목록을 유지한다
DATA_DIR = os.environ.get("DATA_DIR", ROOT)
# 화면에서 추가/삭제하는 목록: API 경로 -> 저장 파일
LISTS = {
    "/api/services": "services.json",
    "/api/notices": "notices.json",
}


def load_list(filename):
    try:
        with open(os.path.join(DATA_DIR, filename), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def clean_list(data):
    if not isinstance(data, list):
        raise ValueError("list required")
    cleaned = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("object required")
        name, url, icon = (str(item.get(k, "")).strip() for k in ("name", "url", "icon"))
        # javascript: 같은 주소가 저장되지 않게 http/https만 허용
        parsed = urllib.parse.urlparse(url)
        if not name or parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("invalid name or url")
        cleaned.append({"name": name, "url": url, "icon": icon})
    return cleaned


def save_list(filename, items):
    path = os.path.join(DATA_DIR, filename)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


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


# file:, ftp: 처리기와 프록시 없이 http/https만 다룬다
opener = urllib.request.OpenerDirector()
for handler in (
    PublicHTTPHandler,
    PublicHTTPSHandler,
    urllib.request.HTTPRedirectHandler,
    urllib.request.HTTPDefaultErrorHandler,
    urllib.request.HTTPErrorProcessor,
    urllib.request.UnknownHandler,
):
    opener.add_handler(handler())


def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with opener.open(req, timeout=20) as resp:
        return resp.read(MAX_PAGE_BYTES).decode("utf-8", errors="replace")


def parse_board(page, base_url):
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
        if len(items) >= LIMIT:
            break
    return items


def parse_widget(page, base_url):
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
            if len(items) >= LIMIT:
                return items
    return items


def parse_program(page, base_url):
    # 비교과 프로그램 목록
    pattern = re.compile(
        r'<a href="(/ko/program/all/view/\d+)"[^>]*data-idx="\d+">'
        r'.*?<span class="institution">(.*?)</span>'
        r'.*?<b class="title">(.*?)</b>',
        re.S,
    )
    items = []
    for href, dept, title in pattern.findall(page)[:LIMIT]:
        items.append(
            {
                "title": f"[{dept.strip()}] {html.unescape(title).strip()}",
                "date": "",
                "link": urllib.parse.urljoin(base_url, href),
            }
        )
    return items


PARSERS = (parse_board, parse_widget, parse_program)


def parse_notice(page, base_url):
    # 사이트를 코드에 적지 않고, 페이지 모양에 맞는 파서를 찾는다
    for parser in PARSERS:
        items = parser(page, base_url)
        if items:
            return items
    return []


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

    def send_file(self, path, content_type):
        try:
            with open(path, "rb") as f:
                body = f.read()
        except FileNotFoundError:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_PUT(self):
        filename = LISTS.get(urllib.parse.urlparse(self.path).path)
        if not filename:
            self.send_json(404, {"error": "not found"})
            return
        # JSON 타입만 받아서 다른 웹사이트가 몰래 요청하는 것(CSRF) 차단
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": "json required"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 65536:
                raise ValueError("bad length")
            items = clean_list(json.loads(self.rfile.read(length)))
        except ValueError as e:
            self.send_json(400, {"error": str(e)})
            return
        save_list(filename, items)
        self.send_json(200, items)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path in LISTS:
            self.send_json(200, load_list(LISTS[parsed.path]))
            return

        if parsed.path == "/api/notice":
            url = urllib.parse.parse_qs(parsed.query).get("url", [""])[0]
            # 등록된 공지 주소만 가져온다
            if url not in (item["url"] for item in load_list(LISTS["/api/notices"])):
                self.send_json(400, {"error": "unknown notice"})
                return
            try:
                page = fetch(url)
            except (OSError, ValueError, http.client.HTTPException):
                self.send_json(502, {"error": "불러오기 실패"})
                return
            items = parse_notice(page, url)
            if items:
                self.send_json(200, {"items": items})
            else:
                self.send_json(422, {"error": "공지가 없거나 지원하지 않는 게시판"})
            return

        # 정적 파일 서빙
        name = parsed.path[1:] or "index.html"
        if name not in STATIC_FILES:
            self.send_response(404)
            self.end_headers()
            return
        self.send_file(os.path.join(ROOT, name), STATIC_FILES[name])


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"http://localhost:{PORT}")
    server.serve_forever()
