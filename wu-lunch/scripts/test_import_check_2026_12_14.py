"""Import-Check 14.12.2026.

- Baschly (Lunch Special mit Fleisch): Die Allergenangabe steht teils in derselben Zeile wie das Gericht
  ("Butter Chicken Masala mit Basmatireis Allergene: Glutenfrei, Laktosefrei", "… Allergene:") und landete
  im Gerichtsnamen. Fixture: Ausschnitt der Live-Seite vom 14.12.2026 (Preis und Wochenabschnitt).
"""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True
import update_menus as menus

FIXTURES = Path(__file__).parent / "fixtures"
WEEK = date(2026, 12, 14)


class BaschlyAllergenLineTest(unittest.TestCase):
    def test_live_page_allergens_not_in_dish_names(self):
        raw = (FIXTURES / "baschly-2026-12-14-mit-fleisch.html").read_bytes()
        data = menus.parse_baschly(raw, WEEK, meat=True)
        names = {day: [row["name"] for row in rows] for day, rows in data.items()}
        self.assertEqual(names, {
            "2026-12-14": ["Butter Chicken Masala mit Basmatireis"],
            "2026-12-15": ["Hühnerschnitzel und Preiselbeeren mit Kartoffel Salat"],
            "2026-12-16": ["Crispy Chicken mit gebratenem Eierreis"],
            "2026-12-17": ["Chicken Manchurian mit Basmatireis"],
            "2026-12-18": ["Tandoori Chicken Tikka Masala mit Basmatireis"],
        })
        self.assertTrue(all(rows[0]["price"] == 9.5 for rows in data.values()))

    def test_allergen_only_line_before_dish_is_no_dish(self):
        text = '<h2>Lunch Special Veggie</h2><p>€9,50</p><h3>Angebot der Woche</h3>'
        for d in ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag"):
            text += f'<h3>{d}</h3><p>Allergene: Glutenfrei, Laktosefrei</p><p>Linsen Gemüse Curry mit Basmatireis</p>'
        data = menus.parse_baschly(text.encode(), WEEK)
        self.assertEqual(data["2026-12-16"][0]["name"], "Linsen Gemüse Curry mit Basmatireis")


if __name__ == "__main__":
    unittest.main()
