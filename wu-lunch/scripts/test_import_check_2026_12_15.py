"""Import-Check 15.12.2026: drei Störfälle mit Originalquellen (kein Netzwerk, keine Modellkosten).

1. Wels, In's Haas: Die robots.txt war in einzelnen Läufen nicht erreichbar (URLError). Das galt wie ein Verbot,
   die schon gelesene Karte der Woche verschwand und kam im nächsten Lauf wieder (mehrmals täglich).
2. Finn KW 51: Zwei gleichlautende Bildlesungen; eine schrieb „Jahr 2026 ist im Bild nicht sichtbar“ und
   „Hauptgericht mit Suppe (€ 11,00) wurde nicht als Preis verwendet.“ – beides galt als Zweifel, Finn blieb leer.
3. Baschly: Der verbesserte Leser (14.12.) kam bei unveränderter Karte nie zum Zug; Montag stand weiter
   „… Allergene: Glutenfrei, Laktosefrei“ im Namen und das Donnerstags-Fleischgericht fehlte.
"""
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import hashlib
import unittest

import robots_check
import update_menus as legacy
import update_new_restaurants as newer
import update_wels as wels

FIXTURES = Path(__file__).resolve().parent / "fixtures"
MON = date(2026, 12, 14)


class RobotsUnreachableKeepsTheWeek(unittest.TestCase):
    def setUp(self):
        robots_check._cache.clear()
        self.addCleanup(robots_check._cache.clear)

    def test_network_error_is_unreachable_not_a_ban(self):
        def offline(_url, _timeout):
            raise OSError("URLError")
        with self.assertRaises(robots_check.RobotsUnreachable):
            robots_check.ensure_allowed("https://www.inshaas.at/mittagskarte/", fetch=offline)

    def test_server_error_is_unreachable(self):
        with self.assertRaises(robots_check.RobotsUnreachable):
            robots_check.ensure_allowed("https://www.inshaas.at/mittagskarte/", fetch=lambda _u, _t: (503, b""))

    def test_real_ban_stays_a_ban(self):
        body = b"User-agent: *\nDisallow: /\n"
        with self.assertRaises(robots_check.RobotsBlocked) as caught:
            robots_check.ensure_allowed("https://www.inshaas.at/mittagskarte/", fetch=lambda _u, _t: (200, body))
        self.assertNotIsInstance(caught.exception, robots_check.RobotsUnreachable)

    def test_one_short_outage_is_retried(self):
        calls = []
        def flaky(_url, _timeout):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("URLError")
            return 200, b"User-agent: *\nDisallow:\n"
        robots_check.ensure_allowed("https://www.inshaas.at/mittagskarte/", fetch=flaky)
        self.assertEqual(len(calls), 2)

    def test_wels_keeps_the_good_week_when_robots_is_unreachable(self):
        page = (FIXTURES / "wels" / "inshaas-2026-12-15.html").read_bytes()
        now = datetime(2026, 12, 15, 9, 30, tzinfo=wels.TZ)

        def good(url):
            if "inshaas" in url:
                return page
            raise OSError("offline")

        first = wels.build(None, MON, now, good)
        inshaas = next(row for row in first["restaurants"] if row["id"] == "inshaas")
        self.assertEqual(inshaas["import"]["state"], "ok")
        self.assertEqual(sum(len(rows) for rows in inshaas["days"].values()), 20)

        def unreachable(url):
            if "inshaas" in url:
                raise robots_check.RobotsUnreachable("nicht abrufbar: robots.txt nicht erreichbar (URLError) (www.inshaas.at)")
            raise OSError("offline")

        again = wels.build(json.loads(json.dumps(first)), MON, now, unreachable)
        inshaas = next(row for row in again["restaurants"] if row["id"] == "inshaas")
        self.assertEqual(inshaas["import"]["state"], "error")
        self.assertEqual(sum(len(rows) for rows in inshaas["days"].values()), 20)   # Karte bleibt stehen

        def banned(url):
            if "inshaas" in url:
                raise robots_check.RobotsBlocked("nicht abrufbar: robots.txt verbietet den Abruf (www.inshaas.at)")
            raise OSError("offline")

        banned_run = wels.build(json.loads(json.dumps(first)), MON, now, banned)
        inshaas = next(row for row in banned_run["restaurants"] if row["id"] == "inshaas")
        self.assertEqual(sum(len(rows) for rows in inshaas["days"].values()), 0)    # echtes Verbot: nichts zeigen


class FinnBenignWarnings(unittest.TestCase):
    def setUp(self):
        self.readings = json.loads((FIXTURES / "finn-2026-12-15-lesungen.json").read_text(encoding="utf-8"))

    def test_kw51_readings_agree_despite_harmless_notes(self):
        first, second = self.readings["lesung-1"], self.readings["lesung-2"]
        self.assertTrue(any("nicht sichtbar" in w for w in first["warnings"]))
        days = newer.validate_finn_pair(first, second, MON, self.readings["bild"])
        self.assertEqual([len(days[(MON + timedelta(days=i)).isoformat()]) for i in range(5)], [2, 2, 2, 2, 2])
        self.assertEqual({row["price"] for rows in days.values() for row in rows}, {10.0})

    def test_real_doubts_still_block(self):
        first, second = self.readings["lesung-1"], self.readings["lesung-2"]
        for doubt in ("Jahr unklar, Datum widersprüchlich.", "Preis Hauptgericht mit Suppe fehlt.",
                      "Der Preis für Mittwoch ist unlesbar.", "Mittwoch: Gericht teilweise verdeckt."):
            changed = json.loads(json.dumps(first))
            changed["warnings"] = [doubt]
            with self.assertRaisesRegex(ValueError, "nicht eindeutig"):
                newer.validate_finn_pair(changed, second, MON, self.readings["bild"])


class BaschlyNewReaderReadsUnchangedCard(unittest.TestCase):
    def run_importer(self, parser_version):
        veg = (FIXTURES / "baschly-2026-12-15-veggie.html").read_bytes()
        meat = (FIXTURES / "baschly-2026-12-15-mit-fleisch.html").read_bytes()
        digest = hashlib.sha256((legacy.menu_fingerprint(veg) + legacy.menu_fingerprint(meat)).encode()).hexdigest()
        old_days = {(MON + timedelta(days=i)).isoformat(): [legacy.make_item(
            "Butter Chicken Masala mit Basmatireis Allergene: Glutenfrei, Laktosefrei" if i == 0 else f"Altes Gericht {i}",
            9.5, "Fleisch", "meat")] for i in range(5)}
        # Alle anderen Lokale: geprüft veröffentlichte Woche (werden nicht abgerufen), wie in test_published_week.
        filled = {(MON + timedelta(days=i)).isoformat(): [legacy.make_item("Tagesgericht mit Beilage", 9.9, "Menü")]
                  for i in range(5)}
        states = {"baschly": "undated", "losteria": "seasonal", "omakueche": "recurring", "finn": "ai_crosschecked"}
        restaurants, sources, records = [], [], {}
        for ident in ("mensa", "campus", "glashaus", "baschly", "losteria", "omakueche", "topfdeckel",
                      "gruenehuette", "lia", "karmafood", "finn"):
            state = states.get(ident, "verified")
            dated = state not in ("undated", "seasonal", "recurring")
            restaurants.append({"id": ident, "status": state,
                                "days": old_days if ident == "baschly" else json.loads(json.dumps(filled)),
                                "validFrom": MON.isoformat() if dated else None,
                                "validUntil": (MON + timedelta(days=4)).isoformat() if dated else None,
                                "browser_verified_at": "2026-12-15T06:08:36+01:00",
                                **({"seasonal": [{"name": "Saisonpizza"}]} if ident == "losteria" else {})})
            sources.append({"id": ident, "status": state})
            records[ident] = {"state": "ok", "last_success": "2026-12-15T06:08:36+01:00",
                              "content_sha256": "hash-" + ident, "parser_version": 4}
        records["baschly"] = {"state": "cached", "last_success": "2026-12-14T13:49:46+01:00",
                              "content_sha256": digest, "shown_week": MON.isoformat(), "parser_version": parser_version}
        data = {"weekStart": MON.isoformat(), "weekEnd": (MON + timedelta(days=4)).isoformat(),
                "restaurants": restaurants, "sources": sources}
        status = {"sources": records, "problems": []}

        def get(url, *args, **kwargs):
            if url == legacy.URLS["baschly_veg"]:
                return veg
            if url == legacy.URLS["baschly_meat"]:
                return meat
            raise RuntimeError("offline")

        with TemporaryDirectory() as tmp:
            paths = {name: Path(tmp) / name for name in ("menus.json", "data.js", "status.json")}
            paths["menus.json"].write_text(json.dumps(data), encoding="utf-8")
            paths["status.json"].write_text(json.dumps(status), encoding="utf-8")
            with patch.multiple(legacy, JSON_PATH=paths["menus.json"], DATA_PATH=paths["data.js"],
                                STATUS_PATH=paths["status.json"]), \
                 patch.object(legacy, "safe_get", side_effect=get), patch.object(legacy.time, "sleep"), \
                 patch.dict("os.environ", {"WU_RECHECK_ALL": "0", "ANTHROPIC_API_KEY": ""}):
                legacy.run(MON + timedelta(days=1))
            result = json.loads(paths["menus.json"].read_text(encoding="utf-8"))
            record = json.loads(paths["status.json"].read_text(encoding="utf-8"))["sources"]["baschly"]
        return legacy.restaurant(result, "baschly")["days"], record

    def test_older_reader_version_reads_the_unchanged_card_once(self):
        days, record = self.run_importer(None)
        names = {day: [row["name"] for row in rows] for day, rows in days.items()}
        self.assertIn("Butter Chicken Masala mit Basmatireis", names["2026-12-14"])
        self.assertIn("Chicken Manchurian mit Basmatireis", names["2026-12-17"])
        self.assertFalse(any("Allergene" in name for rows in names.values() for name in rows))
        self.assertEqual(record["parser_version"], legacy.BASCHLY_PARSER_VERSION)

    def test_current_reader_version_keeps_the_cached_card(self):
        days, record = self.run_importer(legacy.BASCHLY_PARSER_VERSION)
        self.assertEqual(days["2026-12-17"][0]["name"], "Altes Gericht 3")
        self.assertEqual(record["state"], "cached")


if __name__ == "__main__":
    unittest.main()
