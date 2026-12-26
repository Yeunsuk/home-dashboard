import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from unittest import mock
from urllib.parse import quote

import server

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def panel(**change):
    return {"id": "main", "name": "기본", "items": [], **change}


def board(services=None, notices=None, **extra):
    return {"servicePanels": services or [panel()], "noticePanels": notices or [panel()], **extra}


def old_panel(**change):
    # 서비스와 공지가 한 패널에 있던 예전 형식
    return {"id": "main", "name": "기본", "services": [], "notices": [], **change}


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data_dir = tmp.name
        patcher = mock.patch.object(server, "DATA_DIR", tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=5)
        self.addCleanup(conn.close)
        conn.request(method, path, body, headers or {})
        resp = conn.getresponse()
        return resp.status, resp.read()

    def put(self, dashboard, content_type="application/json"):
        return self.request("PUT", "/api/dashboard", json.dumps(dashboard), {"Content-Type": content_type})

    def dashboard(self):
        return json.loads(self.request("GET", "/api/dashboard")[1])

    def test_static_files(self):
        for path in ("/", "/index.html", "/style.css", "/app.js"):
            self.assertEqual(self.request("GET", path)[0], 200, path)

    def test_other_files_are_not_served(self):
        for path in ("/server.py", "/dashboard.json", "/../server.py", "/icons/../server.py"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_default_dashboard(self):
        dashboard = self.dashboard()
        self.assertEqual([p["name"] for p in dashboard["servicePanels"]], ["기본"])
        self.assertEqual([p["name"] for p in dashboard["noticePanels"]], ["기본"])

    def test_old_lists_move_into_default_panels(self):
        with open(os.path.join(self.data_dir, "services.json"), "w", encoding="utf-8") as f:
            json.dump([{"name": "영화", "url": "http://192.168.0.10:8096", "icon": "https://x/i.png"}], f)
        with open(os.path.join(self.data_dir, "notices.json"), "w", encoding="utf-8") as f:
            json.dump([{"name": "공지", "url": "https://example.com/n"}, {"name": "", "url": "bad"}], f)
        dashboard = self.dashboard()
        self.assertEqual(
            dashboard["servicePanels"][0]["items"], [{"name": "영화", "url": "http://192.168.0.10:8096", "icon": ""}]
        )
        self.assertEqual(
            dashboard["noticePanels"][0]["items"], [{"name": "공지", "url": "https://example.com/n", "limit": 5, "skip": 0}]
        )

    def test_old_settings_panels_are_kept(self):
        for name, data in (
            ("services.json", [{"name": "영화", "url": "http://a"}, {"name": "DNS", "url": "http://b"}]),
            ("notices.json", [{"name": "공지", "url": "https://example.com/n"}]),
            ("settings.json", {"fontSize": 14, "panels": [
                {"id": "main", "name": "기본", "services": ["http://b"], "notices": [], "serviceSize": "s"},
                {"id": "p-2", "name": "학교", "services": [], "notices": ["https://example.com/n"]},
            ]}),
        ):
            with open(os.path.join(self.data_dir, name), "w", encoding="utf-8") as f:
                json.dump(data, f)
        dashboard = self.dashboard()
        self.assertEqual(dashboard["fontSize"], 14)
        main, school = dashboard["servicePanels"]
        # 예전 '작게'는 px로 바뀐다
        self.assertEqual(([s["name"] for s in main["items"]], main["width"], main["height"]), (["DNS"], 150, 100))
        self.assertEqual((school["name"], school["items"]), ("학교", []))
        main, school = dashboard["noticePanels"]
        self.assertEqual((main["items"], main["width"]), ([], 260))
        self.assertEqual([n["name"] for n in school["items"]], ["공지"])

    def test_combined_panels_are_split(self):
        with open(os.path.join(self.data_dir, "dashboard.json"), "w", encoding="utf-8") as f:
            json.dump({"fontSize": 16, "panels": [
                old_panel(serviceWidth=180, notices=[{"name": "공지", "url": "https://example.com/n"}]),
                old_panel(id="p-2", name="학교", serviceSize="l", noticeSize="s"),
            ]}, f)
        dashboard = self.dashboard()
        self.assertNotIn("panels", dashboard)
        services = dashboard["servicePanels"]
        notices = dashboard["noticePanels"]
        self.assertEqual([(p["id"], p["name"], p["width"], p["height"]) for p in services],
                         [("main", "기본", 180, 130), ("p-2", "학교", 300, 170)])
        self.assertEqual([(p["id"], p["width"], p["height"], len(p["items"])) for p in notices],
                         [("main", 260, 200, 1), ("p-2", 200, 180, 0)])

    def test_dashboard_is_saved(self):
        dashboard = board(
            services=[panel(width=180, height=90, balance=True, items=[{"name": "영화", "url": "http://192.168.0.10:8096"}])],
            notices=[
                panel(),
                panel(id="p-2", name="학교", items=[{"name": "공지", "url": "https://example.com/n", "limit": 3, "skip": 2}]),
            ],
            fontSize=18,
        )
        status, body = self.put(dashboard)
        self.assertEqual(status, 200)
        saved = self.dashboard()
        self.assertEqual(saved, json.loads(body))
        service = saved["servicePanels"][0]
        self.assertEqual((service["width"], service["height"], service["balance"]), (180, 90, True))
        self.assertEqual(service["items"][0]["icon"], "")
        self.assertFalse(saved["noticePanels"][0]["balance"])
        self.assertEqual([p["name"] for p in saved["noticePanels"]], ["기본", "학교"])
        self.assertEqual(
            saved["noticePanels"][1]["items"][0], {"name": "공지", "url": "https://example.com/n", "limit": 3, "skip": 2}
        )

    def test_bad_dashboard_is_rejected(self):
        notice = {"name": "공지", "url": "https://example.com/n"}
        for bad in (
            [],
            board(fontSize=40),
            {"servicePanels": [], "noticePanels": [panel()]},
            board(services=[panel(id="Bad id")]),
            board(notices=[panel(), panel()]),
            board(services=[panel(width=50)]),
            board(notices=[panel(height=900)]),
            board(services=[panel(height="120")]),
            board(services=[panel(balance=1)]),
            board(services=[panel(items=[{"name": "x", "url": "javascript:alert(1)"}])]),
            board(services=[panel(items=[{"name": "x", "url": "http://a", "icon": "https://evil/i.png"}])]),
            board(notices=[panel(items=[{**notice, "limit": 0}])]),
            board(notices=[panel(items=[{**notice, "skip": 21}])]),
            board(notices=[panel(items=[{**notice, "limit": "5"}])]),
            board(notices=[panel(items=[{"url": "https://example.com/n"}])]),
        ):
            self.assertEqual(self.put(bad)[0], 400, bad)
        self.assertEqual(self.put(board(), "text/plain")[0], 415)

    def test_unregistered_notice_is_not_fetched(self):
        self.put(board(notices=[panel(items=[{"name": "공지", "url": "https://example.com/n"}])]))
        with mock.patch.object(server, "fetch") as fetch:
            for query in ("panel=main&url=https://example.com/other", "panel=nope&url=https://example.com/n"):
                self.assertEqual(self.request("GET", "/api/notice?" + query)[0], 400, query)
        fetch.assert_not_called()

    def test_notice_limit_and_skip(self):
        url = "https://example.com/n"
        self.put(board(notices=[panel(items=[{"name": "공지", "url": url, "limit": 2, "skip": 1}])]))
        page = "".join(
            f'<a href="?mode=view&amp;no={i}" title="t"><span>T{i}</span></a><span class="b-date">2026.12.2{i}</span>'
            for i in range(5)
        )
        with mock.patch.object(server, "fetch", return_value=page):
            status, body = self.request("GET", f"/api/notice?panel=main&url={url}")
        self.assertEqual((status, [item["title"] for item in json.loads(body)["items"]]), (200, ["T1", "T2"]))
        with mock.patch.object(server, "fetch", return_value="<html></html>"):
            self.assertEqual(self.request("GET", f"/api/notice?panel=main&url={url}")[0], 422)

    def test_read_notices(self):
        url = "https://example.com/n"
        dashboard = board(notices=[panel(items=[{"name": "공지", "url": url, "limit": 2}])])
        self.put(dashboard)

        def notices(*titles):
            # 링크가 같아도 제목이 다르면 다른 글이다
            items = [{"title": t, "date": "", "link": "https://example.com/"} for t in titles]
            with mock.patch.object(server, "fetch"), mock.patch.object(server, "parse_notice", return_value=items):
                return json.loads(self.request("GET", f"/api/notice?panel=main&url={url}")[1])["items"]

        def mark(item, read=True, **change):
            data = {"panel": "main", "url": url, "id": item["id"], "read": read, **change}
            return self.request("PUT", "/api/read", json.dumps(data), {"Content-Type": "application/json"})[0]

        def saved():
            return server.load_json(server.READ_FILE, {})

        a, b = notices("A", "B")
        self.assertEqual((a["read"], b["read"]), (False, False))
        self.assertEqual((mark(a), mark(b), mark(a, False)), (200, 200, 200))
        self.assertEqual([n["read"] for n in notices("A", "B")], [False, True])

        # 새 글이 올라와 순서가 밀려도 유지되고, 화면에서 사라진 글은 저장한 것도 지워진다
        self.assertEqual([n["read"] for n in notices("C", "B")], [False, True])
        self.assertEqual(saved(), {"main": {url: [b["id"]]}})
        d, c = notices("D", "C")
        self.assertEqual(saved(), {"main": {url: []}})

        # 오래 열어 둔 화면에서 눌러도 표시 개수보다 많이 저장하지 않는다
        for item in (a, c, d):
            mark(item)
        self.assertEqual(saved(), {"main": {url: [c["id"], d["id"]]}})

        for bad in ({"id": "../x"}, {"read": 1}, {"url": "https://example.com/other"}, {"panel": "nope"}, {"panel": []}):
            self.assertEqual(mark(a, **bad), 400, bad)

        self.put(board())
        self.assertEqual(saved(), {"main": {}})

    def test_private_address_is_blocked_for_notices(self):
        # 자기 자신은 실제로 열려 있으므로, 실패하면 주소 검사 때문이다
        with self.assertRaisesRegex(OSError, "private address"):
            server.fetch(f"http://127.0.0.1:{self.httpd.server_port}/")

    def test_icon_is_cached_and_unused_icons_removed(self):
        site = self.icon_site()
        status, body = self.request(
            "POST", "/api/icon", json.dumps({"url": site}), {"Content-Type": "application/json"}
        )
        icon = json.loads(body)["icon"]
        self.assertRegex(icon, r"^/icons/[0-9a-f]{16}\.png$")
        status, body = self.request("GET", icon)
        self.assertEqual((status, body), (200, PNG))

        self.put(board(services=[panel(items=[{"name": "s", "url": site, "icon": icon}])]))
        self.assertEqual(self.request("GET", icon)[0], 200)
        self.put(board())
        self.assertEqual(self.request("GET", icon)[0], 404)

    def test_icon_must_be_an_image(self):
        site = self.icon_site()
        status, body = self.request(
            "POST", "/api/icon", json.dumps({"url": site, "icon": site + "page"}), {"Content-Type": "application/json"}
        )
        self.assertEqual((status, json.loads(body)), (200, {"icon": ""}))

    def memos(self):
        return json.loads(self.request("GET", "/api/memos")[1])["items"]

    def add_text(self, text):
        return self.request("POST", "/api/memos", json.dumps({"text": text}), {"Content-Type": "application/json"})[0]

    def add_file(self, name, body):
        return self.request("POST", "/api/memos/file", body, {"X-File-Name": quote(name)})[0]

    def test_memo_text(self):
        self.assertEqual(self.memos(), [])
        self.assertEqual(self.add_text("https://example.com\n둘째 줄 "), 200)
        memo = self.memos()[0]
        self.assertEqual((memo["type"], memo["text"]), ("text", "https://example.com\n둘째 줄 "))
        for bad in ("", "  ", None, "x" * (server.MAX_MEMO_TEXT + 1), "\ud800"):
            self.assertEqual(self.add_text(bad), 400)
        self.assertEqual(self.request("POST", "/api/memos", '{"text":"x"}', {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.request("DELETE", f"/api/memos/{memo['id']}")[0], 200)
        self.assertEqual(self.memos(), [])

    def test_memo_file(self):
        self.assertEqual(self.add_file("../../사진 1.png", PNG), 200)
        self.assertEqual(self.add_file("page.html", b"<script>1</script>"), 200)
        image, page = self.memos()
        self.assertEqual((image["name"], image["size"], image["image"]), ("사진 1.png", len(PNG), "png"))
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", f"/api/memos/{page['id']}")
        resp = conn.getresponse()
        self.assertEqual(resp.read(), b"<script>1</script>")
        self.assertEqual(resp.headers["Content-Type"], "application/octet-stream")
        self.assertEqual(resp.headers["Content-Disposition"], "attachment; filename*=UTF-8''page.html")

        self.request("DELETE", f"/api/memos/{image['id']}")
        self.assertEqual(self.request("GET", f"/api/memos/{image['id']}")[0], 404)
        self.assertEqual(os.listdir(os.path.join(self.data_dir, "memos")), [page["id"]])

    def test_memo_limits(self):
        for i in range(server.MEMO_SLOTS):
            self.assertEqual(self.add_text(str(i)), 200)
        self.assertEqual(self.add_text("more"), 409)
        self.assertEqual(self.add_file("a.txt", b"a"), 409)
        self.assertEqual(os.listdir(os.path.join(self.data_dir, "memos")), [])
        self.assertEqual(self.request("POST", "/api/memos/file", b"a")[0], 400)
        big = {"X-File-Name": "a", "Content-Length": str(server.MAX_MEMO_BYTES + 1)}
        self.assertEqual(self.request("POST", "/api/memos/file", None, big)[0], 413)

    def test_unused_memo_files_are_removed(self):
        self.add_file("a.txt", b"a")
        folder = os.path.join(self.data_dir, "memos")
        with open(os.path.join(folder, "0" * 32), "wb") as f:
            f.write(b"partial")
        server.remove_unused_memo_files()
        self.assertEqual(os.listdir(folder), [self.memos()[0]["id"]])

    def icon_site(self):
        # <link rel="icon">을 가진 내부망 사이트
        class Site(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                body = PNG if self.path == "/logo.png" else b'<html><link rel="shortcut icon" href="/logo.png"></html>'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        site = server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        return f"http://127.0.0.1:{site.server_port}/"

    def test_parse_board(self):
        page = (
            '<a href="?mode=view&amp;articleNo=1" title="t"><span>A &amp; B</span></a>'
            '<span class="b-date"> 2026.12.20 </span>'
        )
        self.assertEqual(
            server.parse_notice(page, "https://example.com/notice.do"),
            [{"title": "A & B", "date": "2026.12.20", "link": "https://example.com/notice.do?mode=view&articleNo=1"}],
        )

    def test_parse_widget_and_program(self):
        widget = (
            '<div class="box notice"><h4>학습</h4><span class="title">B</span>'
            '<time data-format="Y-m-d">2026-12-20</time></div>'
        )
        self.assertEqual(
            server.parse_notice(widget, "https://example.com/main"),
            [{"title": "[학습] B", "date": "2026-12-20", "link": "https://example.com/"}],
        )
        program = (
            '<a href="/ko/program/all/view/7" class="x" data-idx="7">'
            '<span class="institution">부서</span><b class="title">C</b></a>'
        )
        self.assertEqual(
            server.parse_notice(program, "https://example.com/ko/program/all/list"),
            [{"title": "[부서] C", "date": "", "link": "https://example.com/ko/program/all/view/7"}],
        )


if __name__ == "__main__":
    unittest.main()
