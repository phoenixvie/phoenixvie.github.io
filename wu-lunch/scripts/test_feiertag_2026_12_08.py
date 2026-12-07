"""Feiertag 8.12.2026: erste Woche mit Feiertag, im täglichen Import-Check am 7.12.2026 gefunden.

- Topf & Deckel: Der Dienstag-Reiter zeigt nur „Dieser Tag ist ein Feiertag — an diesem Tag geschlossen.“
  Der Browser-Import brach daran ab (Vorspeisen fehlen) – online stand nur die Montagskarte.
- Topf & Deckel: „Balsamico Linsen“ (Donnerstag) war für den Leser zu kurz und fehlte.
- Karma Food: „Happy Feiertag!“ in der Gerichtzeile wäre als Gericht zu 10,50 € übernommen worden.
- Glashaus: Die Wahl-Vorspeise „Salat“ wurde bei „Erdäpfel-Mayo-Salat“ gestrichen; die Freigabe hing.
- Hannibal (Wels): „Hascheeknödel“ blieb ohne Preis.
"""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True
import update_menus as menus
import update_new_restaurants as new
import update_topf_browser as topf
import update_wels as wels
import menu_sanity

FIXTURES = Path(__file__).parent / "fixtures"
MONDAY = date(2026, 12, 7)


def lines(name):
    return menus.html_lines((FIXTURES / name).read_bytes())


class Feiertag20261208Tests(unittest.TestCase):
    def test_topf_holiday_tab_is_closed_not_an_error(self):
        tuesday = lines("topfdeckel-2026-12-07-dienstag.main.html")
        topf.verify_week(" ".join(tuesday), MONDAY)
        self.assertTrue(topf.closed_tab(tuesday))
        with self.assertRaisesRegex(ValueError, "Menübereich fehlt"):
            menus.topf_starters(tuesday)  # genau daran brach der Abruf vorher ab
        monday = lines("topfdeckel-2026-12-07-montag.main.html")
        self.assertFalse(topf.closed_tab(monday))
        self.assertEqual(len(menus.topf_main_items(monday)), 4)
        # Ein Menübereich schlägt jeden Feiertagshinweis: kein Tag mit Gerichten wird geleert.
        self.assertFalse(topf.closed_tab(monday + ["Am Dienstag ist Feiertag – geschlossen."]))

    def test_topf_short_dish_name_with_side_line_is_read(self):
        thursday = lines("topfdeckel-2026-12-07-donnerstag.main.html")
        names = [x["name"] for x in menus.topf_main_items(thursday)]
        self.assertEqual(names, ["Indisches Cashew Beef in cremiger Kormasauce",
                                 "Köfte-Braten mit orientalischem Bulgur & Tahini-Paprika Sauce",
                                 "Kürbis-Miso-Pasta mit Sesamcrunch", "Balsamico Linsen"])
        self.assertTrue(all(x["price_small"] == 7.5 and x["price_large"] == 11.9 for x in menus.topf_main_items(thursday)))

    def test_karma_holiday_line_is_no_dish(self):
        days, pdf = new.parse_karma_html((FIXTURES / "karmafood-2026-12-07-feiertag.html").read_bytes(), MONDAY)
        self.assertEqual([len(days[d]) for d in sorted(days)], [3, 0, 3, 3, 3])
        self.assertFalse(any("feiertag" in x["name"].casefold() for rows in days.values() for x in rows))
        self.assertTrue(pdf.endswith("KW50.pdf?v=1796625952") or "KW50.pdf" in pdf)
        self.assertFalse(new.KARMA_CLOSED.search("Feiertagsbraten mit Knödel"))

    def test_glashaus_keeps_soup_or_salad_choice_next_to_compound_salad(self):
        days, _ = menus.parse_glashaus((FIXTURES / "glashaus-2026-12-07.html").read_bytes(), MONDAY)
        self.assertEqual([len(days[d]) for d in sorted(days)], [2, 0, 2, 2, 2])
        friday = days["2026-12-11"][1]
        self.assertEqual(friday["name"], "Gebackenes Seelachsfilet mit Erdäpfel-Mayo-Salat")
        self.assertEqual(menu_sanity.clean_item(friday)["included_choices"], ["Suppe", "Salat"])
        self.assertEqual(menu_sanity.row_issues([menu_sanity.clean_item(x) for x in days["2026-12-11"]]), [])
        # Wörtliche Wiederholung wird weiterhin erkannt.
        self.assertTrue(menu_sanity.contains("Schnitzel mit Salat", "Salat"))
        self.assertFalse(menu_sanity.contains("Schnitzel mit Blattsalat", "Salat"))

    def test_hannibal_haschee_is_meat(self):
        text = (FIXTURES / "wels" / "hannibal-2026-12-07.txt").read_text(encoding="utf-8")
        days = wels.check(wels.parse_hannibal(text, MONDAY), MONDAY)
        self.assertEqual([row["price"] for row in days["2026-12-09"]], [12.0, 11.5])
        self.assertEqual([row["price"] for row in days["2026-12-10"]], [12.0, 11.5])
        # Bolognese bleibt bewusst offen (gibt es auch vegetarisch): Tarif als Hinweis, kein geratener Preis.
        self.assertEqual([row["price"] for row in days["2026-12-07"]], [None, None])


if __name__ == "__main__":
    unittest.main()
