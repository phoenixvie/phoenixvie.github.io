"""Import-Check 9.12.2026.

- Lia Coffee WU (Issue #140): Die Wochenkarte steht nicht mehr auf der Startseite, sondern auf der Filialseite
  /pages/lia-coffee-1020 (Baustein "lia-table-menu") und auf /pages/menu ("lia-menu"). Kopf und Tagesüberschriften
  stehen in <header>-Elementen und in Großbuchstaben; der Leser fand den Abschnitt nicht.
- Gasthaus Huber (Wels): Die zwei Tagesgerichte standen ohne Preis auf der Karte (nur die ständigen Empfehlungen
  hatten Preise) – der Leser verwarf sie; morgens zeigte die App für Mittwoch einen Hinweis auf Montag als Schließtag.
  Tests dazu in test_wels.py.
"""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True
import update_menus as menus

FIXTURES = Path(__file__).parent / "fixtures"
WEEK = date(2026, 12, 7)


def read(name):
    return (FIXTURES / name).read_bytes()


class LiaTableTest(unittest.TestCase):
    def check_week(self, days):
        self.assertEqual([(row['name'], row['price'], row['diet']) for row in days['2026-12-09']], [
            ('Rindergeschnetzeltes Stroganoff, klassisch und cremig, dazu Reis', 10.0, 'meat'),
            ('Cremiges Spinat-Gemüse-Risotto mit Parmesan, dazu bunter Blattsalat', 10.0, 'veggie')])
        # Kein englischer Text als eigenes Gericht, keine Allergenzeile im Namen.
        self.assertFalse(any(row['name'].startswith('/') for rows in days.values() for row in rows))
        self.assertEqual(days['2026-12-09'][0]['allergens'], ['A', 'G', 'L', 'M'])
        # Montag: das vegetarische Gericht steht ohne Preis auf der Seite und bleibt ohne Preis.
        self.assertEqual([row['price'] for row in days['2026-12-07']], [10.0, None])
        # Feiertag ist ein Hinweis ohne Preis.
        self.assertEqual([(row['name'], row['price'], row['category']) for row in days['2026-12-08']],
                         [('Feiertag', None, 'Hinweis')])
        self.assertEqual(sum(len(rows) for rows in days.values()), 9)

    def test_branch_page(self):
        days, validity = menus.parse_lia_week(read('lia-2026-12-07-filialseite.html'), WEEK)
        self.assertEqual(validity, (WEEK, date(2026, 12, 11)))
        self.check_week(days)

    def test_menu_page_takes_only_the_wu_section(self):
        days, _ = menus.parse_lia_week(read('lia-2026-12-07-menu.html'), WEEK)
        self.check_week(days)

    def test_other_week_is_never_shown(self):
        with self.assertRaises(ValueError):
            menus.parse_lia_week(read('lia-2026-12-07-filialseite.html'), date(2026, 12, 14))

    def test_branch_page_is_used_when_the_homepage_lacks_the_menu(self):
        calls = []

        def fake_get(url):
            calls.append(url)
            return b'<html><body>Lia Coffee Shop</body></html>' if url == menus.URLS['lia'] else read('lia-2026-12-07-filialseite.html')

        raw = menus.get_lia(fake_get)
        self.assertEqual(calls, [menus.URLS['lia'], menus.LIA_WU_PAGE])
        self.assertIn(b'lia-table-menu', raw)

    def test_homepage_with_the_menu_is_kept(self):
        home = b'<html><body><h1>Tagesm\xc3\xa4nu</h1><h2>Tagesmen\xc3\xbc Lia Coffee am WU Campus</h2></body></html>'
        self.assertEqual(menus.get_lia(lambda url: home), home)


if __name__ == "__main__":
    unittest.main()
