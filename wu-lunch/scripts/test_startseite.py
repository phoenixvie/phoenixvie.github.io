"""Menüs direkt unter wufood.at: beide Adressen zeigen dieselbe Seite, alte und geteilte Links bleiben gültig."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import startseite as start


class Startseite(unittest.TestCase):
    def setUp(self):
        self.start = start.ZIEL.read_text(encoding="utf-8")
        self.menue = start.QUELLE.read_text(encoding="utf-8")

    def test_start_page_matches_the_menu_page(self):
        self.assertEqual(self.start, start.startseite(self.menue))

    def test_both_addresses_name_the_same_main_address(self):
        for seite in (self.start, self.menue):
            self.assertEqual(re.findall(r'rel="canonical" href="([^"]*)"', seite), ["https://wufood.at/"])
            self.assertIn("inoffiziell", re.search(r'name="description" content="([^"]*)"', seite)[1])
        self.assertIn("<loc>https://wufood.at/</loc>", (start.WURZEL / "sitemap.xml").read_text(encoding="utf-8"))

    def test_shared_links_are_forwarded_before_anything_loads(self):
        kopf = self.start[:self.start.index("<title>")]
        self.assertIn('<base href="/wu-lunch/">', kopf)
        self.assertIn("location.replace('/wu-lunch-app/preview/'+location.search+location.hash)", kopf)
        self.assertNotIn("<base", self.menue)


if __name__ == "__main__":
    unittest.main()
