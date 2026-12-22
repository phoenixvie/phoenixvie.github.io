"""Import-Check 22.12.2026 (Weihnachtswoche, Feiertag 25.12.).

Der WU-Import stand seit 17.12.; ein Probelauf gegen die Live-Seiten zeigte, was er in dieser Woche
veröffentlichen würde:

- Glashaus: Donnerstag und Freitag leer (Feiertag) – der Wix-Seitenrand „bottom of page“ wurde am Freitag
  als Gericht zu 14,90 € gelesen.
- Zur Grünen Hütte: „DO: A LA CARTE ( geöffnet bis 15:30 )“ und „FR: FEIERTAG geschlossen“ wurden als
  Tagesteller zu 13,50 bzw. 14,50 € gelesen (mit Suppenaufpreis), statt als Hinweis.
- Baschly: Nur Montag ein Gericht, Dienstag/Mittwoch „!!Inventur!!“ (teils in der Wochentagszeile),
  Donnerstag „!!Kosher-Pop-Up!!“. Der ganze Wochenplan wurde verworfen („weniger als vier Wochentage“);
  auf der Fleisch-Seite wäre „!!Inventur!!“ sonst ein Gericht zu 9,50 € gewesen.

Wels:
- In's Haas: „Tessa’s Cevapčići“ galt wegen č/ć nicht als Fleisch – der ganze Dienstag (heute) blieb ohne Preise.
  Am 24./25.12. steht dreimal derselbe Satz („Heute Mittag à la carte!“, Feiertagsgruß) – er stand dreifach
  und mit Tagessuppe 4,90 € da.

Fixtures: Live-Seiten vom 22.12.2026 (Glashaus ohne <script>/<style>; In's Haas als sichtbarer Text unter
fixtures/wels/inshaas-2026-12-22.txt).
"""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True
import update_menus as menus
import update_wels as wels

FIXTURES = Path(__file__).parent / "fixtures"
WEEK = date(2026, 12, 21)


class GlashausHolidayTest(unittest.TestCase):
    def test_page_edge_is_no_dish(self):
        raw = (FIXTURES / "glashaus-2026-12-22-feiertag.html").read_bytes()
        days, validity = menus.parse_glashaus(raw, WEEK)
        names = {day: [row["name"] for row in rows] for day, rows in days.items()}
        self.assertEqual(names["2026-12-22"], [
            "Kürbis-Ravioli",
            "Putenbrustrolle mit Zwetschken und Walnüssen, dazu Erdäpfel-Sellerie-Püree",
        ])
        self.assertEqual(names["2026-12-24"], [])
        self.assertEqual(names["2026-12-25"], [])
        self.assertEqual([row["price"] for row in days["2026-12-23"]], [14.9, 15.9])


class GrueneHuetteHolidayTest(unittest.TestCase):
    def test_notice_with_extra_text_is_not_a_dish(self):
        raw = (FIXTURES / "gruenehuette-2026-12-22-weihnachten.html").read_bytes()
        days, validity = menus.parse_gruenehuette(raw, WEEK)
        thursday, friday = days["2026-12-24"], days["2026-12-25"]
        self.assertEqual([(x["name"], x["category"], x["price"]) for x in thursday],
                         [("A LA CARTE (geöffnet bis 15:30)", "Hinweis", None)])
        self.assertEqual([(x["name"], x["category"], x["price"]) for x in friday],
                         [("FEIERTAG geschlossen", "Hinweis", None)])
        self.assertEqual(days["2026-12-22"][0]["name"],
                         "Schweinsbraten mit Erdäpfelknödel, Bratensaftl und Gabelkraut")
        self.assertEqual(days["2026-12-22"][0]["price"], 13.5)

    def test_dish_starting_with_feiertag_word_stays_a_dish(self):
        html = ("<p>TAGESTELLER / LUNCH SPECIAL 21. 12. 2026</p>"
                "<p>MO: Feiertagsbraten mit Knödel</p><p>DI: Schweinsbraten mit Knödel</p>"
                "<p>MI: Gulasch mit Semmel</p>")
        days, _ = menus.parse_gruenehuette(html.encode(), WEEK)
        self.assertEqual(days["2026-12-21"][0]["category"], "Tagesteller")


class BaschlyInventoryTest(unittest.TestCase):
    def test_remarks_are_notices_and_week_stays_visible(self):
        veg = menus.parse_baschly((FIXTURES / "baschly-2026-12-22-veggie.html").read_bytes(), WEEK)
        meat = menus.parse_baschly((FIXTURES / "baschly-2026-12-22-mit-fleisch.html").read_bytes(), WEEK, True)
        self.assertEqual([x["name"] for x in veg["2026-12-21"]], ["Gemüse-Wok mit Frühlingsrollen"])
        self.assertEqual([x["name"] for x in meat["2026-12-21"]], ["Butter Chicken Masala mit Basmatireis"])
        for data in (veg, meat):
            self.assertEqual([(x["name"], x["category"], x["price"]) for x in data["2026-12-22"]],
                             [("Inventur", "Hinweis", None)])
            self.assertEqual(data["2026-12-24"][0]["name"], "Kosher-Pop-Up")
            self.assertEqual(data["2026-12-25"], [])

    def test_only_remarks_without_any_dish_is_still_an_error(self):
        text = '<h2>Lunch Special Veggie</h2><p>€9,50</p><h3>Angebot der Woche</h3>'
        for d in ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag"):
            text += f'<h3>{d}</h3><p>!!Betriebsurlaub!!</p>'
        with self.assertRaises(ValueError):
            menus.parse_baschly(text.encode(), WEEK)


class InsHaasChristmasWeekTest(unittest.TestCase):
    def setUp(self):
        text = (FIXTURES / "wels" / "inshaas-2026-12-22.txt").read_text(encoding="utf-8")
        self.days = wels.check(wels.parse_inshaas(text, WEEK), WEEK)

    def test_cevapcici_with_diacritics_is_meat_and_day_keeps_prices(self):
        self.assertEqual([row["price"] for row in self.days["2026-12-22"]], [12.5, 11.9, 11.5, 4.9])

    def test_repeated_sentence_is_one_notice_without_soup(self):
        self.assertEqual([(r["name"], r["price"]) for r in self.days["2026-12-24"]],
                         [("Heute Mittag à la carte!", None)])
        self.assertEqual(len(self.days["2026-12-25"]), 1)
        self.assertIsNone(self.days["2026-12-25"][0]["price"])

    def test_umlauts_still_count_as_meat(self):
        self.assertTrue(wels.meat_or_fish("Döner mit Salat"))
        self.assertFalse(wels.meat_or_fish("Selleriesuppe mit Croutons"))


if __name__ == "__main__":
    unittest.main()
