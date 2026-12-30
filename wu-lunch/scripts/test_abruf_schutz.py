"""Fremde Seiten führen unsere Leser nie zu Diensten mit eigenen Zugängen (22.12.2026, ohne Netz)."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import abruf_schutz as schutz
import robots_check
import update_wels as wels

START = "https://lokal.example/karte"


class Antwort:
    def __init__(self, ziel=None):
        self.is_redirect, self.headers, self.closed = bool(ziel), {"Location": ziel} if ziel else {}, False

    def __enter__(self): return self
    def __exit__(self, *args): self.closed = True
    def close(self): self.closed = True
    def raise_for_status(self): pass
    def iter_content(self, size): return [b"Karte"]


class AbrufSchutzTests(unittest.TestCase):
    def test_own_services_are_blocked_and_restaurants_and_assets_are_not(self):
        for url in ("https://api.cloudflare.com/client/v4", "https://statistik.startit.at/api/v1/meta", "http://STARTIT.AT./x",
                    "https://api.dataforseo.com/", "https://places.googleapis.com/v1", "https://api.elevenlabs.io/v1",
                    "https://api.github.com/repos", "https://api.anthropic.com/v1", "https://user@api.cloudflare.com:443/"):
            self.assertTrue(schutz.gesperrt(url), url)
        for url in [row["url"] for row in wels.RESTAURANTS] + ["https://cdnjs.cloudflare.com/x.js", "https://cdn.shopify.com/a.pdf",
                    "https://fonts.googleapis.com/css", "https://notstartit.at/", "https://startit.at.example.com/"]:
            self.assertFalse(schutz.gesperrt(url), url)

    def test_reader_never_calls_a_blocked_or_internal_redirect_target(self):
        for ziel in ("https://api.cloudflare.com/client/v4/zones", "//statistik.startit.at/api", "http://127.0.0.1/", "http://localhost/"):
            calls = []

            def get(url, **options):
                calls.append(url)
                self.assertFalse(options["allow_redirects"])
                return Antwort(ziel)
            with patch("requests.get", get), patch.object(wels, "ensure_allowed"), self.assertRaises(ValueError):
                wels.http_get(START)
            self.assertEqual(calls, [START], ziel)

    def test_normal_redirect_still_works_and_robots_is_checked_for_each_step(self):
        answers = iter([Antwort("/karte-neu"), Antwort()])
        with patch("requests.get", lambda url, **options: next(answers)), patch.object(wels, "ensure_allowed") as robots:
            self.assertEqual(wels.http_get(START), b"Karte")
        self.assertEqual([call.args[0] for call in robots.call_args_list], [START, START + "-neu"])
        with patch("requests.get", lambda url, **options: Antwort("/kreis")), patch.object(wels, "ensure_allowed"), \
             self.assertRaisesRegex(ValueError, "Zu viele"):
            wels.http_get(START)

    def test_robots_txt_redirect_is_checked_too(self):
        class Seite(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", "https://api.cloudflare.com/client/v4")
                self.end_headers()

            def log_message(self, *args): pass
        server = HTTPServer(("127.0.0.1", 0), Seite)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with patch.object(urllib.request, "getproxies", return_value={}), self.assertRaises(schutz.GesperrtesZiel):
                robots_check._fetch_robots(f"http://127.0.0.1:{server.server_port}/robots.txt", 5)
        finally:
            server.shutdown()
            server.server_close()

    def test_browser_cannot_reach_own_services_with_or_without_proxy(self):
        rules = schutz.browser_optionen({})["args"][0]
        self.assertNotIn("proxy", schutz.browser_optionen({}))
        options = schutz.browser_optionen({"HTTPS_PROXY": "http://proxy:1", "NO_PROXY": "localhost"})
        proxy = options["proxy"]
        self.assertEqual(proxy["server"], f"http://{schutz.PROXY_NAME}:1")
        self.assertTrue(options["args"][0].startswith(f"--host-resolver-rules=MAP {schutz.PROXY_NAME} proxy,MAP "))
        for name in schutz.GESPERRT:
            for pattern in (name, "*." + name):
                self.assertIn(f"MAP {pattern} ~NOTFOUND", rules)
                self.assertIn(pattern, proxy["bypass"].split(","))
        for pattern in ("localhost", "127.*", "169.254.*", "192.168.*", "172.31.*", "[::1]"):
            self.assertIn(f"MAP {pattern} ~NOTFOUND", rules)
        source = (Path(__file__).resolve().parent / "update_topf_browser.py").read_text(encoding="utf-8")
        self.assertEqual(source.count("chromium.launch("), source.count("**browser_optionen()"))

    def test_browser_gets_only_what_it_needs_to_start(self):
        umgebung = {"PATH": "/usr/bin", "HOME": "/home/x", "BEISPIEL_KEY": "geheim", "BEISPIEL_TOKEN": "geheim"}
        self.assertEqual(schutz.browser_optionen(umgebung)["env"], {"PATH": "/usr/bin", "HOME": "/home/x"})
        for name in schutz.BROWSER_UMGEBUNG:
            self.assertNotRegex(name, "KEY|TOKEN|SECRET|PASS")


if __name__ == "__main__":
    unittest.main()
