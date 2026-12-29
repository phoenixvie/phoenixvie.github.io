"""Stichprobe 29.12.2026 (Woche mit Silvester und Neujahr).

- Gösserbräu: Der Jänner-Plan hieß „Menueplan-Jaenner27.pdf“ (sonst „MONATSPLAN-…“) und schrieb das Jahr vierstellig.
  Er wurde nicht gefunden; ab 1.1. wäre das Lokal leer geblieben.
- Gösserbräu: „… in Schinkenrahmsauce oder vegetarisch“ stand abgeschnitten und als „Vegetarisch“ in der App.
- L'Osteria: Das letzte Gericht der Saisonkarte fehlte, weil direkt danach lange Hinweise folgen.
"""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True
import update_menus as legacy
import update_wels as wels

FIXTURES = Path(__file__).parent / "fixtures"
SITE = "https://www.goesserbraeu.at/wp-content/uploads/"
PAGE = (f'{SITE}2022/03/MONATSPLAN-12-Dezember2026-1.pdf&quot; {SITE}2023/04/Menueplan-Jaenner27.pdf&quot; '
        f'{SITE}2021/08/Gasthaus_Menue.jpg&quot; {SITE}2024/01/Speisekarte.pdf').replace("/", "\\/").encode("utf-8")


def goesser(monday):
    texts = {name: (FIXTURES / "wels" / f"goesser-{name}.txt").read_text(encoding="utf-8") for name in ("dezember", "jaenner")}
    days = {}
    for text in texts.values():
        days.update(wels.parse_goesser(text, monday))
    return wels.check(days, monday)


class ImportCheck20261229Tests(unittest.TestCase):
    def test_goesser_finds_the_plan_under_both_names(self):
        self.assertEqual([link.rsplit("/", 1)[1] for link in wels.find_goesser_pdfs(PAGE)],
                         ["MONATSPLAN-12-Dezember2026-1.pdf", "Menueplan-Jaenner27.pdf"])

    def test_goesser_reads_four_digit_years_and_dashes_before_vegetarisch(self):
        days = goesser(date(2027, 1, 4))
        self.assertEqual(sorted(days), [f"2027-01-0{day}" for day in range(4, 9)])
        self.assertEqual([(row["name"], row.get("description")) for row in days["2027-01-05"]], [
            ("Piccata Milanese mit Spaghetti", None), ("Gebackene Kafiol mit grünen Salat", "Vegetarisch")])

    def test_goesser_week_across_the_year_uses_both_plans(self):
        days = goesser(date(2026, 12, 28))
        self.assertEqual(len(days), 5)
        self.assertEqual([row["name"] for row in days["2027-01-01"]], ["geschlossen", "Feiertag"])

    def test_oder_vegetarisch_is_a_choice_and_not_a_vegetarian_dish(self):
        row = goesser(date(2026, 12, 28))["2026-12-28"][1]
        self.assertEqual((row["name"], row.get("description")), ("Spinatspätzle in Schinkenrahmsauce oder vegetarisch", None))

    def test_losteria_keeps_the_last_dish_before_the_long_notes(self):
        items = legacy.parse_losteria((FIXTURES / "losteria-2026-12-29.html").read_text(encoding="utf-8"))
        self.assertEqual([item["price"] for item in items], [7.9, 21.95, 17.9, 8.5])
        self.assertEqual(items[-1]["name"], "Tortina Di Mandorle")
        self.assertTrue(items[-1]["description"].endswith("Pistazien (8,50)"))


if __name__ == "__main__":
    unittest.main()
