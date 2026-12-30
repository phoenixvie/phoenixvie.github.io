"""Ein einzelnes Lokal hält den Import der anderen nicht auf; Abrufe bleiben bei gewöhnlichen Adressen (26.12.2026)."""
import http.server
import re
import signal
import threading
import time
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import requests
import urllib3

import abruf_schutz
import repair_menus_ai
import test_jeden_tag_ein_menue as ausfall
import update_menus as menus
import update_wels as wels

ai_direct = repair_menus_ai.ai
MONDAY = date(2026, 11, 16)


class Zuordnung(unittest.TestCase):
    setUp, run_sanity, NEW = ausfall.FreigabeAusfall.setUp, ausfall.FreigabeAusfall.run_sanity, ausfall.FreigabeAusfall.NEW

    def test_review_note_always_belongs_to_the_reviewed_restaurant(self):
        for name in ("Finn Bistro", "campus", ""):
            self.setUp()
            notes = [{"restaurant": name, "day": "2026-11-16", "index": 0, "reason": "doppelt"}]
            report, by_id, _ = self.run_sanity(return_value=notes)
            self.assertNotEqual(report["state"], "blocked", name)
            self.assertEqual(sorted(report["withheld"]), ["finn", "mensa"], name)


class Text(unittest.TestCase):
    def test_long_text_is_read_quickly(self):
        page = """<h2>TAGESTELLER / LUNCH SPECIAL 16.11.2026</h2><p>MO: %s</p><p>DI: Gebratenes Rindfleisch mit Gemüse</p>
        <p>MI: Faschierter Braten mit Kartoffelpüree</p><p>DO: Putenschnitzel mit Reis</p><p>FR: Gebackener Fisch mit Salat</p>"""
        days, _ = menus.parse_gruenehuette((page % "geschlossen ( bis 15:30 )").encode(), MONDAY)
        self.assertEqual(days["2026-11-16"][0]["name"], "geschlossen (bis 15:30)")
        start = time.monotonic()
        menus.parse_gruenehuette((page % ("geschlossen " + "( " * 30000)).encode(), MONDAY)
        self.assertLess(time.monotonic() - start, 3)


class Frist(unittest.TestCase):
    def drip(self, seconds):
        """Server, der eine Antwort verspricht und dann nur alle 50 ms ein Zeichen schickt."""
        class Tropfen(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "1000000")
                self.end_headers()
                try:
                    for _ in range(int(seconds * 20)):
                        self.wfile.write(b"x")
                        time.sleep(0.05)
                except OSError:
                    pass

            def log_message(self, *a):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Tropfen)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/"

    def test_dripping_server_is_cut_off(self):
        session = requests.Session()
        session.trust_env = False
        start = time.monotonic()
        with self.assertRaises(abruf_schutz.ZuLange), abruf_schutz.frist(1):
            with session.get(self.drip(15), stream=True, timeout=10) as answer:
                list(answer.iter_content(65536))
        self.assertLess(time.monotonic() - start, 5)

    def test_every_download_ends_in_time(self):
        session = requests.Session()
        session.trust_env = False
        start = time.monotonic()
        with self.assertRaises(ValueError), session.get(self.drip(15), stream=True, timeout=10) as answer:
            b"".join(abruf_schutz.stuecke(answer, 1))
        self.assertLess(time.monotonic() - start, 5)
        scripts = Path(__file__).resolve().parent
        for name in ("update_menus.py", "update_wels.py", "source_archive.py", "../ai-pilot/ai_direct.py"):
            self.assertNotIn("iter_content", (scripts / name).read_text(encoding="utf-8"), name)

    def test_inner_limit_never_extends_the_outer_one(self):
        start = time.monotonic()
        with self.assertRaises(abruf_schutz.ZuLange), abruf_schutz.frist(1):
            with abruf_schutz.frist(0.1):
                pass
            with abruf_schutz.frist(30):
                time.sleep(20)
        self.assertLess(time.monotonic() - start, 5)
        with abruf_schutz.frist(30):
            with abruf_schutz.frist(5):
                pass
            self.assertGreater(signal.getitimer(signal.ITIMER_REAL)[0], 25)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0, 0))

    def test_broken_connection_is_a_requests_error(self):
        class Raw:
            def read1(self, *a, **k):
                raise urllib3.exceptions.ProtocolError("abgerissen")
        with self.assertRaises(requests.RequestException):
            list(abruf_schutz.stuecke(type("R", (), {"raw": Raw()})()))

    def test_dripping_headers_are_cut_off(self):
        def drip(*a, **k):
            time.sleep(20)
        start = time.monotonic()
        with patch.object(ai_direct, "_source_get", drip), patch.object(ai_direct, "frist", lambda s: abruf_schutz.frist(1)):
            with self.assertRaises(ValueError):
                ai_direct.safe_source_get("https://www.wumensa.at/")
        self.assertLess(time.monotonic() - start, 5)

    def test_endless_expression_is_cut_off_and_nothing_fires_later(self):
        start = time.monotonic()
        with self.assertRaises(abruf_schutz.ZuLange), abruf_schutz.frist(1):
            re.search(r"(a+)+$", "a" * 60 + "b")
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0, 0))

    def test_wels_goes_on_with_the_next_restaurant(self):
        now = datetime(2026, 11, 16, 9, tzinfo=wels.TZ)
        first = wels.RESTAURANTS[0]["id"]

        def fetch(identifier, *_):
            if identifier == first:
                time.sleep(30)
            raise ValueError("nächstes")
        start = time.monotonic()
        with patch.object(wels, "LOKAL_SEKUNDEN", 1), patch.object(wels, "fetch", fetch):
            result = wels.build(None, MONDAY, now)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(len(result["restaurants"]), len(wels.RESTAURANTS))
        self.assertIn("ZuLange", result["restaurants"][0]["import"]["message"])


class Adressen(unittest.TestCase):
    def test_only_plain_host_names(self):
        for url in ("https://api%2ecloudflare.com/x", "http://127%2e0%2e0%2e1/", "https://api.cloudflare.com./", "https://api。cloudflare.com/", "https:///x", "https://api.cloudflare.com\\@lokal.at/", "https://lokal.at@api.cloudflare.com/"):
            self.assertTrue(abruf_schutz.gesperrt(url), url)
        for url in ("https://www.naschmarkt-wels.at/karte.pdf?x=%2e", "https://gasthof-süß.at/", "https://cdnjs.cloudflare.com/a"):
            self.assertFalse(abruf_schutz.gesperrt(url), url)


if __name__ == "__main__":
    unittest.main()
