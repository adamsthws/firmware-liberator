"""A page's form filled in and sent as a browser sends it (tools/repo/page_form.py),
against a page served on this computer - the helper's own among them, as its
source has it."""
import http.server
import re
import threading
import unittest
import urllib.parse
from pathlib import Path

from tools.repo import page_form

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "firmware/helper/core/helper_core.c"


def helper_page() -> str:
    """The helper's page as helper_core.c's root_handler serves it with
    nothing of its platform's: its head, then its Wi-Fi form."""
    source = CORE.read_text(encoding="utf-8")

    def literal(name: str) -> str:
        found = re.search(rf"static const char {name}\[\] =\s*((?:\"[^\"]*\"\s*)+);", source)
        return "".join(re.findall(r'"([^"]*)"', found.group(1)))
    return literal("INDEX_HEAD") + literal("INDEX_WIFI")


class Page(http.server.BaseHTTPRequestHandler):
    body, content_type, sent = b"", "text/html", []

    def do_GET(self):
        if self.path != "/":
            Page.sent.append(("GET", self.path, b""))
        self.send_response(200)
        self.send_header("Content-Type", Page.content_type)
        self.send_header("Content-Length", str(len(Page.body)))
        self.end_headers()
        self.wfile.write(Page.body)

    def do_POST(self):
        data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        Page.sent.append(("POST", self.path, data, self.headers.get("Content-Type")))
        self.send_response(202)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Trying them")

    def log_message(self, *args):
        pass


class FillTests(unittest.TestCase):
    def setUp(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)   # a port of its own
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}/"
        Page.sent, Page.content_type = [], "text/html"

    def fill(self, page: str | bytes, values: dict[str, str], **kwargs):
        Page.body = page.encode("utf-8") if isinstance(page, str) else page
        return page_form.fill(self.url, values, **kwargs)

    def test_the_helpers_page_sends_a_utf8_wifi_name_to_wifi(self):
        status, said = self.fill(helper_page(), {"ssid": "Café ☕ Wi-Fi", "password": "a made-up password"})
        self.assertEqual((status, said), (202, "Trying them"))
        method, path, data, kind = Page.sent[0]
        self.assertEqual((method, path, kind), ("POST", "/wifi", "application/x-www-form-urlencoded"))
        self.assertEqual(urllib.parse.parse_qs(data.decode("ascii"), encoding="utf-8"),
                         {"ssid": ["Café ☕ Wi-Fi"], "password": ["a made-up password"]})
        self.assertIn(b"ssid=Caf%C3%A9+%E2%98%95+Wi-Fi", data)

    def test_its_password_left_empty_is_sent_empty(self):
        self.fill(helper_page(), {"ssid": "PICSimLabWifi"})
        self.assertEqual(Page.sent[0][2], b"ssid=PICSimLabWifi&password=")

    def test_a_page_naming_no_charset_sends_it_as_a_browser_would(self):
        # windows-1252, the character it lacks as a numeric reference: a page
        # that lost its <meta charset> sends another name than the one typed.
        page = helper_page().replace("<meta charset=utf-8>", "")
        self.fill(page, {"ssid": "Café ☕"})
        self.assertEqual(Page.sent[0][2], b"ssid=Caf%E9+%26%239749%3B&password=")

    def test_the_content_type_charset_comes_before_the_pages_own(self):
        Page.content_type = "text/html; charset=iso-8859-1"
        self.fill(helper_page(), {"ssid": "Café"})
        self.assertEqual(Page.sent[0][2], b"ssid=Caf%E9&password=")

    def test_a_meta_http_equiv_names_it_too(self):
        page = ("<meta http-equiv=Content-Type content='text/html; charset=utf-8'>"
                "<form method=post action=/wifi><input name=ssid></form>")
        self.fill(page, {"ssid": "é"})
        self.assertEqual(Page.sent[0][2], b"ssid=%C3%A9")

    def test_the_forms_accept_charset_comes_first(self):
        page = "<meta charset=utf-8><form method=post action=/wifi accept-charset=iso-8859-1><input name=ssid></form>"
        self.fill(page, {"ssid": "é"})
        self.assertEqual(Page.sent[0][2], b"ssid=%E9")

    def test_a_get_form_sends_its_fields_in_the_query(self):
        page = "<meta charset=utf-8><form action='join?old=1#top'><input name=ssid></form>"
        self.fill(page, {"ssid": "a b"})
        self.assertEqual(Page.sent[0][:2], ("GET", "/join?ssid=a+b"))

    def test_hidden_fields_and_defaults_are_kept_and_what_a_browser_leaves_out_left_out(self):
        page = ("<meta charset=utf-8><form method=post action=/wifi>"
                "<input type=hidden name=token value=t1><input name=ssid value=Old>"
                "<input type=checkbox name=keep checked><input type=checkbox name=other>"
                "<input name=gone value=x disabled><input type=submit name=go value=Go>"
                "<select name=band><option value=2g>2.4<option value=5g selected>5</select>"
                "<textarea name=note>hi</textarea></form>")
        self.fill(page, {"ssid": "New"})
        self.assertEqual(Page.sent[0][2], b"token=t1&ssid=New&keep=on&band=5g&note=hi")

    def test_a_page_cut_off_before_its_form_is_a_clear_failure(self):
        cut = helper_page()[:helper_page().index("<form")]
        with self.assertRaisesRegex(page_form.PageError, "no form on the page"):
            self.fill(cut, {"ssid": "PICSimLabWifi"})
        self.assertEqual(Page.sent, [])

    def test_a_field_the_form_lacks_is_refused(self):
        with self.assertRaisesRegex(page_form.PageError, "no field 'name'"):
            self.fill(helper_page(), {"name": "PICSimLabWifi"})

    def test_what_a_person_could_not_send_is_refused(self):
        with self.assertRaisesRegex(page_form.PageError, "'ssid' is required"):
            self.fill(helper_page(), {"password": "a made-up password"})
        with self.assertRaisesRegex(page_form.PageError, "at most 32"):
            self.fill(helper_page(), {"ssid": "x" * 33})
        self.assertEqual(Page.sent, [])

    def test_what_the_page_must_say_before_it_is_filled_in(self):
        page = helper_page() + "<p>The last details given: not joined: no network of that name"
        self.fill(page, {"ssid": "PICSimLabWifi"}, shows=["no network of that name"])
        with self.assertRaisesRegex(page_form.PageError, "does not say"):
            self.fill(helper_page(), {"ssid": "PICSimLabWifi"}, shows=["no network of that name"])

    def test_a_page_not_answering_is_waited_for_then_given_up_on(self):
        with self.assertRaises(OSError):
            page_form.fill("http://127.0.0.1:9/", {"ssid": "x"}, wait=0)


if __name__ == "__main__":
    unittest.main()
