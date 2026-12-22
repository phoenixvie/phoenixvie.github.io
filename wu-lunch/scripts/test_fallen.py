"""Kopierschutz-Falle (fallen.py): mit Schalter aus keine Änderung; mit Schalter an nur versteckter Link, Fallen-Seite und
robots.txt-Zeile, das erfundene Lokal erscheint in keiner Besucher-Ansicht und in keinen Daten der Webseite oder App (ohne Netz)."""
import contextlib
import io
import pathlib
import re
import shutil
import tempfile
import unittest

import fallen
import kopier_waechter
from live_daten import braucht_live_daten

WURZEL = pathlib.Path(__file__).resolve().parents[2]
SPUREN = [fallen.FALLE["name"], fallen.FALLE["id"], *[n for n, _ in fallen.FALLE["gerichte"]]]


class FallenTest(unittest.TestCase):
    def test_dateien_passen_zum_schalter(self):
        # Seit 16.12.2026 an (Freigabe des Eigentümers „Ja, beides live“): Dateien müssen zum Schalter passen
        self.assertEqual(fallen.abweichungen(), [])
        self.assertEqual(fallen.SEITE.exists(), fallen.FALLEN_AN)

    @braucht_live_daten
    def test_daten_von_webseite_und_app_enthalten_die_falle_nie(self):
        dateien = [WURZEL / "wu-lunch/data/menus.json", WURZEL / "wu-lunch/data.js", WURZEL / "wu-lunch/data/restaurant-contact.json",
                   WURZEL / "sitemap.xml", WURZEL / "wu-lunch/index.html", WURZEL / "wu-lunch/admin.html",
                   *(WURZEL / "wu-lunch-app").glob("preview/**/*.json"), *(WURZEL / "wu-lunch-app").glob("preview/**/*.html"),
                   *(WURZEL / "wu-lunch-app/src").glob("*.ts*")]
        for d in dateien:
            text = d.read_text(encoding="utf-8").replace(fallen.LINK, "")  # der versteckte Link selbst ist erlaubt
            for s in SPUREN:
                self.assertNotIn(s, text, d)

    def test_schalter_an_nur_versteckter_link_seite_und_robots(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            index, robots, seite = t / "index.html", t / "robots.txt", t / "lokal" / fallen.FALLE["id"] / "index.html"
            shutil.copy(fallen.INDEX, index)
            shutil.copy(fallen.ROBOTS, robots)
            fallen.anwenden(False, index, robots, seite)  # vom Stand „aus“ ausgehen, egal wie der Schalter steht
            vorher_index, vorher_robots = index.read_text(encoding="utf-8"), robots.read_text(encoding="utf-8")
            fallen.anwenden(True, index, robots, seite)
            self.assertEqual(fallen.abweichungen(True, index, robots, seite), [])
            neu = index.read_text(encoding="utf-8")
            # Link: genau einmal, im Fuß, versteckt für Menschen und Bildschirmleser, nicht per Tab erreichbar, nofollow
            self.assertEqual(neu.count(fallen.LINK), 1)
            fuss = neu[neu.index('<footer class="site-footer">'):neu.index("</footer>", neu.index('<footer class="site-footer">'))]
            self.assertIn(fallen.LINK, fuss)
            for attr in ("hidden", 'aria-hidden="true"', 'tabindex="-1"', 'rel="nofollow"'):
                self.assertIn(attr, fallen.LINK)
            # sonst bleibt die Seite gleich; Name und Gerichte stehen nicht in der Startseite
            self.assertEqual(neu.replace(fallen.LINK, ""), vorher_index)
            for s in SPUREN[:1] + SPUREN[2:]:
                self.assertNotIn(s, neu)
            # robots.txt: Pfad im Block für alle verboten
            rob = robots.read_text(encoding="utf-8")
            self.assertRegex(rob, r"User-agent: \*\nAllow: /\n" + re.escape(fallen.ROBOTS_ZEILE) + "\n")
            self.assertEqual(fallen.ROBOTS_ZEILE, "Disallow: /wu-lunch/lokal/krieauer-suppenkuchl/")
            # Fallen-Seite: noindex, Hinweis, Lokal auch maschinenlesbar
            html = seite.read_text(encoding="utf-8")
            self.assertIn('<meta name="robots" content="noindex, nofollow">', html)
            self.assertIn("Kontrolleintrag – gibt es nicht.", html)
            self.assertIn('"@type": "Restaurant"', html)
            for s in SPUREN[:1] + SPUREN[2:]:
                self.assertIn(s, html)
            # wieder aus: alles wie vorher
            fallen.anwenden(False, index, robots, seite)
            self.assertEqual(index.read_text(encoding="utf-8"), vorher_index)
            self.assertEqual(robots.read_text(encoding="utf-8"), vorher_robots)
            self.assertFalse(seite.exists())

    def test_waechter_trockenlauf_und_trefferfilter(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(kopier_waechter.main([]), 0)
        self.assertIn("Trockenlauf", out.getvalue())
        self.assertEqual(kopier_waechter.begriffe()[0], "Krieauer Suppenkuchl")
        antwort = {"tasks": [{"status_code": 20000, "cost": 0.002, "result": [{"items": [
            {"type": "organic", "url": "https://fremd.example/a", "breadcrumb": "https://fremd.example › a", "title": "Krieauer Suppenkuchl – Mittagsmenü"},
            {"type": "organic", "url": "https://wufood.at/x", "breadcrumb": "https://wufood.at", "title": "Krieauer Suppenkuchl"},
            {"type": "organic", "url": "https://andere.example/", "breadcrumb": "https://andere.example", "title": "Suppenküche Wien"}]}]}]}
        liste, kosten, fehler = kopier_waechter.treffer(antwort, "Krieauer Suppenkuchl")
        self.assertIsNone(fehler)
        self.assertEqual([x["host"] for x in liste if not kopier_waechter.eigen(x["host"])], ["fremd.example"])


if __name__ == "__main__":
    unittest.main()
