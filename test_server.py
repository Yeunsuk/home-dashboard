import http.client
import json
import tempfile
import threading
import unittest
from unittest import mock

import server


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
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

    def put(self, items, content_type="application/json", path="/api/services"):
        return self.request("PUT", path, json.dumps(items), {"Content-Type": content_type})

    def test_static_files(self):
        for path in ("/", "/index.html", "/style.css", "/app.js"):
            self.assertEqual(self.request("GET", path)[0], 200, path)

    def test_other_files_are_not_served(self):
        for path in ("/server.py", "/services.json", "/notices.json", "/../server.py"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_services_are_saved(self):
        self.assertEqual(json.loads(self.request("GET", "/api/services")[1]), [])
        services = [{"name": "영화", "url": "http://192.168.0.10:8096", "icon": ""}]
        self.assertEqual(self.put(services)[0], 200)
        self.assertEqual(json.loads(self.request("GET", "/api/services")[1]), services)

    def test_bad_services_are_rejected(self):
        self.assertEqual(self.put([{"name": "x", "url": "javascript:alert(1)"}])[0], 400)
        self.assertEqual(self.put([], "text/plain")[0], 415)

    def test_lists_are_separate(self):
        notices = [{"name": "공지", "url": "https://example.com/notice.do", "icon": ""}]
        self.assertEqual(self.put(notices, path="/api/notices")[0], 200)
        self.assertEqual(json.loads(self.request("GET", "/api/notices")[1]), notices)
        self.assertEqual(json.loads(self.request("GET", "/api/services")[1]), [])

    def test_unregistered_notice_is_not_fetched(self):
        with mock.patch.object(server, "fetch") as fetch:
            self.assertEqual(self.request("GET", "/api/notice?url=https://example.com/")[0], 400)
        fetch.assert_not_called()

    def test_registered_notice(self):
        url = "https://example.com/notice.do"
        self.put([{"name": "공지", "url": url}], path="/api/notices")
        page = '<a href="?mode=view&amp;no=1" title="t"><span>A</span></a><span class="b-date">2026.12.20</span>'
        with mock.patch.object(server, "fetch", return_value=page):
            status, body = self.request("GET", "/api/notice?url=" + url)
        self.assertEqual((status, json.loads(body)["items"][0]["title"]), (200, "A"))
        with mock.patch.object(server, "fetch", return_value="<html></html>"):
            self.assertEqual(self.request("GET", "/api/notice?url=" + url)[0], 422)

    def test_private_address_is_blocked(self):
        # 자기 자신은 실제로 열려 있으므로, 실패하면 주소 검사 때문이다
        with self.assertRaisesRegex(OSError, "private address"):
            server.fetch(f"http://127.0.0.1:{self.httpd.server_port}/")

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
