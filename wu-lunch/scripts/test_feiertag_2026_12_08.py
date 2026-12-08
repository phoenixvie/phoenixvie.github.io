"""Feiertag 8.12.2026: erste Woche mit Feiertag, im täglichen Import-Check am 7.12.2026 gefunden.

- Topf & Deckel: Der Dienstag-Reiter zeigt nur „Dieser Tag ist ein Feiertag — an diesem Tag geschlossen.“
  Der Browser-Import brach daran ab (Vorspeisen fehlen) – online stand nur die Montagskarte.
- Topf & Deckel: „Balsamico Linsen“ (Donnerstag) war für den Leser zu kurz und fehlte.
- Karma Food: „Happy Feiertag!“ in der Gerichtzeile wäre als Gericht zu 10,50 € übernommen worden.
- Glashaus: Die Wahl-Vorspeise „Salat“ wurde bei „Erdäpfel-Mayo-Salat“ gestrichen; die Freigabe hing.
- Hannibal (Wels): „Hascheeknödel“ blieb ohne Preis.
- Topf & Deckel (Check 8.12.): Beilagenzeile neu „mit Semmelknödeln. Allergene: …“ statt „Beilage: …“ –
  „Balsamico Linsen“ fehlte deshalb im Live-Import wieder.
- La lina (Wels, Check 8.12.): Am „Feiertag- a la carte“ stand zusätzlich das vegetarische Wochengericht zu 14,90 €.
- Dok Khun (Wels, Check 8.12.): Der Link heißt jetzt „Menü 50“ (Menu-50.pdf) statt „Menü KW 50“ – die Woche fehlte.
- Sorry Mama (Wels, Check 8.12.): Die zwei Bildlesungen unterschieden sich nur in Leerzeichen
  („Filet-“/„Filet -“, „mit Ei“/„mitEi“) – die Wochenkarte blieb leer.
- Grüne Hütte (Check 8.12.): „DI: GROSSE SPEISEKARTE“ wurde als Tagesteller zu 13,50 € samt Suppe übernommen.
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


    def test_topf_side_line_starting_with_mit_marks_a_short_dish(self):
        thursday = lines("topfdeckel-2026-12-10-donnerstag-mit-beilage.main.html")
        items = menus.topf_main_items(thursday)
        self.assertEqual([x["name"] for x in items],
                         ["Indisches Cashew Beef in cremiger Kormasauce",
                          "Köfte-Braten mit orientalischem Bulgur & Tahini-Paprika Sauce",
                          "Kürbis-Miso-Pasta mit Sesamcrunch", "Balsamico Linsen"])
        self.assertTrue(all(x["price_small"] == 7.5 and x["price_large"] == 11.9 for x in items))
        # Beilagenzeilen bleiben Beilagen, auch ohne Allergene.
        section = ["Hauptspeisen", "KLEIN", "€7.50", "/ GROSS", "€11.90",
                   "Marokanische Karfiol-Pfanne mit Couscous & Joghurt-Knoblauch Sauce", "mit Couscous.",
                   "Rindsgeschnetzeltes in cremiger Pilzrahmsauce", "mit Spätzle. Allergene: A, C, F, G, L, M, O"]
        self.assertEqual([x["name"] for x in menus.topf_main_items(section)],
                         ["Marokanische Karfiol-Pfanne mit Couscous & Joghurt-Knoblauch Sauce",
                          "Rindsgeschnetzeltes in cremiger Pilzrahmsauce"])

    def test_lalina_holiday_has_no_weekly_dish(self):
        text = (FIXTURES / "wels" / "lalina-2026-12-08.txt").read_text(encoding="utf-8")
        days = wels.check(wels.parse_lalina(text, MONDAY), MONDAY)
        self.assertEqual([(r["name"], r["price"]) for r in days["2026-12-08"]], [("Feiertag- a la carte", None)])
        self.assertEqual([(r["name"], r["price"]) for r in days["2026-12-09"]],
                         [("Fisolencremesuppe – Gefüllte Hühnerbrust mit Reis", 14.9),
                          ("Sellerieschnitzel mit Kartoffeln", 14.9)])

    def test_dokkhun_week_pdf_link_without_kw(self):
        page = (b'<a href="https://cdn.website.dish.co/media/58/d7/9064879/Mittagskarte.pdf">Mittagskarte</a>'
                b'<a href="https://cdn.website.dish.co/media/00/57/9928415/Abendkarte.pdf">Abendkarte </a>'
                b'<a href="https://cdn.website.dish.co/media/88/3c/10335651/Menu-50.pdf">Men\xc3\xbc 50</a>')
        link = wels.find_dokkhun_pdf(page, "https://dok-khun.metro.biz/?lang=de")
        self.assertTrue(link.endswith("/Menu-50.pdf"))
        self.assertEqual(wels.dokkhun_week(link), 50)
        self.assertEqual(wels.dokkhun_week("x/Menu-KW-48.pdf"), 48)
        self.assertIsNone(wels.dokkhun_week("x/Mittagskarte.pdf"))
        with self.assertRaises(wels.NotThisWeek):
            wels.find_dokkhun_pdf(page.split(b"<a href=\"https://cdn.website.dish.co/media/88")[0], "https://dok-khun.metro.biz/")
        text = (FIXTURES / "wels" / "dokkhun-kw50.txt").read_text(encoding="utf-8")
        days = wels.check(wels.parse_dokkhun(text, MONDAY, 50), MONDAY)
        self.assertEqual(sorted(days), ["2026-12-09", "2026-12-10", "2026-12-11"])  # Dienstag: Feiertag, à la carte
        self.assertEqual([r["price"] for r in days["2026-12-09"]], [15.5, 14.5])
        self.assertTrue(days["2026-12-09"][0]["name"].startswith("Pad Ped Nuea"))

    def test_sorrymama_readings_differing_only_in_spaces_agree(self):
        texts = {n: (FIXTURES / "wels" / f"sorrymama-2026-12-07-ocr-{n}.txt").read_text(encoding="utf-8") for n in (1, 2)}
        days = wels.check(wels.read_sorrymama(b"bild", MONDAY, read=lambda image, scale: texts[scale]), MONDAY)
        self.assertEqual(len(days), 5)
        self.assertEqual([(r["name"], r["price"]) for r in days["2026-12-09"]], [
            ("Suppe oder Menü Salat – Kartoffel-Lauch-Cremesuppe", 5.2),
            ("Tiroler Gröstl – Spiegelei", 15.9),
            ("Zander Filet – Babykartoffel | Grillgemüse", 15.9),
            ("Geröstete Knödel mit Ei – grüner Salat", 14.9)])
        # Ein anderer Preis oder ein anderer Buchstabe bleibt eine Uneinigkeit.
        for wrong in (texts[2].replace("15,90", "16,90", 1), texts[2].replace("Spiegelei", "Spiegelai", 1)):
            with self.assertRaisesRegex(ValueError, "stimmen nicht überein"):
                wels.read_sorrymama(b"bild", MONDAY, read=lambda image, scale: {1: texts[1], 2: wrong}[scale])

    def test_gruenehuette_holiday_big_menu_is_a_notice_not_a_dish(self):
        days, _ = menus.parse_gruenehuette((FIXTURES / "gruenehuette-2026-12-07-feiertag.html").read_bytes(), MONDAY)
        tuesday = days["2026-12-08"]
        self.assertEqual(len(tuesday), 1)
        self.assertEqual(tuesday[0]["category"], "Hinweis")
        self.assertIsNone(tuesday[0]["price"])
        self.assertIn("Speisekarte", tuesday[0]["name"])
        # Die anderen Tage bleiben vollständig, mit Suppe gegen Aufpreis.
        self.assertEqual([x["price"] for x in days["2026-12-09"]], [13.5, 13.5, 2.0])
        self.assertEqual(days["2026-12-11"][0]["name"], "Frischer Kabeljau gebacken mit Erdäpfelsalat")
        self.assertEqual(days["2026-12-11"][0]["price"], 14.5)


if __name__ == "__main__":
    unittest.main()
