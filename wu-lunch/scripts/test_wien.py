"""Wien-Ausgabe (update_wien.py): Leser an echten Karten vom 2.12.2026, Karte ohne Datum, Kantine, Feiertage."""
import json
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

import update_wien as wien
import update_wels as wels

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "wien"
MONDAY = date(2026, 11, 30)
read = lambda name: (FIXTURES / name).read_text(encoding="utf-8")
names = lambda rows: [(row["name"], row.get("price")) for row in rows]


class Readers(unittest.TestCase):
    def test_lana_weekly_card_starts_on_sunday_but_belongs_to_this_week(self):
        days = wien.parse_lana_week(read("lana-woche-2026-11-30.txt"), MONDAY)
        self.assertEqual(len(days), 5)
        self.assertEqual(names(days["2026-12-01"]), [
            ("Gnocchi in pikanter Tomatensauce mit Rucola und Grana", 13.9),
            ("Geschnetzeltes Hühnerfilet in Paprikasauce dazu Penne", 16.9),
            ("Penne al Forno mit Spinat und Schafskäse", 16.9),
            ("Hühnerfilet mit Zwiebeln, Speck und Ei dazu Kartoffeln", 18.9),   # Preis in eigener Zeile
            ("Fischauflauf mit frischem Gemüse und Mozzarella", 26.9)])
        with self.assertRaises(wien.NotThisWeek):
            wien.parse_lana_week(read("lana-woche-2026-11-30.txt"), MONDAY + timedelta(days=7))

    def test_lana_daily_menu_with_soup(self):
        days = wien.parse_lana_day(read("lana-tag-2026-12-02.txt"), MONDAY)
        self.assertEqual(list(days), ["2026-12-02"])
        row = days["2026-12-02"][0]
        self.assertEqual((row["name"], row["price"], row["included_soup"]),
                         ("Hühnerfilet in Kürbiskernöl-Sauce dazu Kartoffeln", 14.9, "Tagessuppe"))

    def test_marks_daily_dishes_weekly_plates_prices_and_closed_days(self):
        days, notes = wien.parse_marks(read("marks-2026-12-01.txt"), MONDAY)
        self.assertEqual(sorted(days), ["2026-12-01", "2026-12-02", "2026-12-04"])
        self.assertEqual(notes, {"2026-11-30": "Ruhetag.", "2026-12-03": "Geschlossen – exklusive Weihnachtsfeier."})
        self.assertEqual(names(days["2026-12-02"]), [
            ("Butter-Chicken mit Basmatireis", 10.5),                                 # Allergene "G" entfernt
            ("Zucchini-Quinoa-Laibchen auf Rote Rüben-Salat mit Feta", 11.9),          # "Wochenteller I" = Preis "Wochenteller"
            ("Schweinsbraten mit Sauerkraut und Serviettenknödel", 12.9),
            ("Boeuf stroganoff mit Baby-Braterdäpfeln", 13.9)])                       # eigener Preis in der Zeile
        self.assertEqual(days["2026-12-04"][0]["price"], 11.5)                         # "Freitags - Fisch. €+1"
        with self.assertRaises(wien.NotThisWeek):
            wien.parse_marks(read("marks-2026-12-01.txt"), MONDAY + timedelta(days=7))

    def test_westpol_undated_week_with_soup_two_menus_and_bowls(self):
        days = wien.parse_westpol(read("westpol-2026-12-02.txt"), MONDAY)
        self.assertEqual(len(days), 5)
        wednesday = days["2026-12-02"]
        self.assertEqual([(r["name"], r["price"], r.get("included_soup")) for r in wednesday[:2]], [
            ("Falafel mit Rote Rüben Hummus und Süßkartoffelpüree dazu Pitabrot", 14.5, "Sellerie-Krenn-Suppe"),
            ('"Stefanirolle": Faschierter Braten mit Gemüse dazu Kartoffeln', 16.5, "Sellerie-Krenn-Suppe")])
        self.assertEqual([r["name"] for r in wednesday[2:]],
                         ["Hühnergyros Bowl", "Damaskusköfte Bowl", "Halloumi Bowl", "Orientalische Bowl", "Lachs Bowl"])
        self.assertEqual(days["2026-12-04"][1]["price"], 16.9)

    def test_chili_standing_card_without_soup_and_dessert(self):
        days = wien.parse_chili(read("chilipfeffer-2026-12-02.txt"), MONDAY)
        self.assertEqual(sorted(days), ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"])   # Di–Fr
        self.assertEqual([r["price"] for r in days["2026-12-01"]], [11.6, 12.8, 12.9, 13.4, 13.2])
        self.assertTrue(all("inklusive" in r["description"] for r in days["2026-12-01"]))

    def test_pars_daily_specials_per_weekday(self):
        days = wien.parse_pars(read("pars-2025-09.txt"), MONDAY)
        self.assertEqual(sorted(days), ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"])
        self.assertEqual([r["price"] for r in days["2026-12-02"]], [23.0, 15.9])
        self.assertTrue(days["2026-12-01"][0]["name"].startswith("Sabzipolo – Korianderreis"))
        self.assertNotIn("(A,C", days["2026-12-01"][0]["name"])                   # Allergene nicht im Namen

    def test_nguyen_reads_only_the_lunch_column_of_the_pdf(self):
        days = wien.parse_nguyen(json.loads(read("nguyen-blocks-2025-10.json")), MONDAY)
        self.assertEqual(sorted(days), ["2026-12-02", "2026-12-03", "2026-12-04"])
        self.assertEqual([r["name"] for r in days["2026-12-02"]], [
            "Tofu in Tomatensauce", "Tofu mit Zitronengras", "Tofu mit Gemüse", "Tofucurry", "Zitronengrashuhn",
            "Hühnercurry", "Vietnamesisches Rindsgulasch", "Vietnamesisches Mangorind", "Knusprige Ente",
            "Geschmortes Schweinefleisch"])
        self.assertEqual({r["price"] for r in days["2026-12-02"]}, {11.0})


class NearbyReaders(unittest.TestCase):
    """Die fünf nächstgelegenen Lokale mit Mittagskarte (innerhalb von 5 Gehminuten) und Radatz, Stand 2.12.2026."""

    def test_kimizu_business_lunch_column_only(self):
        days = wien.parse_kimizu(json.loads(read("kimizu-blocks-2026-12.json")), MONDAY)
        self.assertEqual(sorted(days), ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"])   # Di–Fr
        rows = days["2026-12-02"]
        self.assertEqual(names(rows[:2]), [("Ramen Chicken", 13.9), ("Ramen Beef", 15.9)])
        self.assertIn(("Thai Basil Chicken (auch Beef 11,90 / Garnelen 11,90 €)", 10.9), names(rows))
        self.assertFalse(any("Tee" in r["name"] or "Coca" in r["name"] or "Gyoza" in r["name"] for r in rows))   # Getränke/Extras nicht
        self.assertEqual(rows[0]["description"], "Salat und Obst inklusive (Obst nur vor Ort)")

    def test_ditta_daily_dish_with_soup_and_weekly_dishes(self):
        days = wien.parse_ditta(read("ditta-2026-12-02.txt"), MONDAY)
        wednesday = days["2026-12-02"]
        self.assertEqual((wednesday[0]["name"], wednesday[0]["price"], wednesday[0]["included_soup"]),
                         ("Kartoffel-Sellerie Gratin mit Äpfeln, Bergkäse, rosa Zwiebel und Salat", 12.3, "Tomaten-Salbei Suppe"))
        self.assertEqual([r["price"] for r in wednesday[1:]], [11.3, 11.3])
        with self.assertRaises(wien.NotThisWeek):
            wien.parse_ditta(read("ditta-2026-12-02.txt"), MONDAY + timedelta(days=7))

    def test_radatz_branch_week_without_saturday(self):
        days = wien.parse_radatz(read("radatz-2026-12-02.txt"), MONDAY)
        self.assertEqual(sorted(days), ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"])
        self.assertEqual(names(days["2026-11-30"]), [("Szegediner Krautfleisch mit Kümmelerdäpfel", 7.9),
                                                     ("Hascheenudeln mit Blattsalat", 7.6), ("Topfen-Marillen-Strudel", 3.6)])

    def test_bombay_and_lin_standing_cards(self):
        bombay = wien.parse_bombay(read("bombay-2026-12-02.txt"), MONDAY)
        self.assertEqual(sorted(bombay), ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"])
        self.assertEqual(names(bombay["2026-12-01"])[0], ("Chicken Curry mit Reis", 10.9))
        lin = wien.parse_lin(read("lin-2026-12-02.txt"), MONDAY)
        self.assertEqual(len(lin["2026-11-30"]), 17)
        self.assertIn(("Gebratene Nudeln mit knuspriger Entenbrust", 10.8), names(lin["2026-11-30"]))

    def test_froemmel_week_without_allergens(self):
        days = wien.parse_froemmel(read("froemmel-2026-12-02.txt"), MONDAY)
        self.assertEqual(names(days["2026-12-04"]), [("Topfenstrudel mit Vanillesoße", 9.5),
                                                     ("Zanderfilet natur mit Petersilerdäpfeln", 11.9)])

    def test_pdf_links_are_found_by_label(self):
        page = b'<a href="/wp-content/uploads/2026/06/FRUeHSTUeCK.pdf">FR\xc3\x9cHST\xc3\x9cCK</a><a href="/wp/MITTAGSKARTE-5.pdf">MITTAGSKARTE</a>'
        self.assertEqual(wien.pdf_link(page, "https://ditta.at/", "MITTAGSKARTE"), "https://ditta.at/wp/MITTAGSKARTE-5.pdf")

    def test_order_follows_the_operator_list(self):
        ids = [r["id"] for r in wien.RESTAURANTS]
        self.assertEqual(ids[:4], ["kantine", "westpol", "radatz", "marks"])          # Wunsch des Betreibers
        self.assertEqual(ids[-2:], ["bombay", "lin"])
        self.assertTrue(all(wien.distance_m(r) < 450 for r in wien.RESTAURANTS))       # alle innerhalb von 5 Gehminuten


class OnTopOfTheList(unittest.TestCase):
    def test_matcha_komachi_bento_of_the_day_and_ramen(self):
        days = wien.parse_matchakomachi(read("matchakomachi-2026-12-02.txt"), MONDAY)
        self.assertEqual(names(days["2026-11-30"])[:2], [("Lachs Bento", 16.9), ("Sushi Bento", 15.9)])      # Mo/Di
        self.assertEqual(names(days["2026-12-03"])[:2], [("Hühnerspieß Bento", 15.9), ("Kürbiskroketten Bento", 14.9)])
        self.assertEqual(names(days["2026-12-04"])[:2], [("Rindfleisch Bento", 15.9), ("Curry Gyoza Bento", 14.9)])
        self.assertEqual([r["name"] for r in days["2026-12-04"][2:]], ["Miso Ramen", "Shoyu Ramen", "Chili Ramen"])
        self.assertEqual(days["2026-11-30"][0]["description"], "Misosuppe, Reis und 3 Beilagen inklusive")

    def test_mit_alles_doener_card(self):
        days = wien.parse_mitalles(read("mitalles-2026-12-02.txt"), MONDAY)
        self.assertEqual(len(days), 5)
        self.assertEqual([r["price"] for r in days["2026-12-01"]], [8.9, 9.9, 7.9, 14.9, 15.9])
        self.assertIn("170 g: 12,80 €", days["2026-12-01"][0]["name"])


class Kantine(unittest.TestCase):
    def test_plan_from_the_order_system_text(self):
        text = wien.KANTINE.read_text(encoding="utf-8")
        days, notes = wien.kantine_days(MONDAY, text)
        self.assertEqual(sorted(days), ["2026-11-30", "2026-12-02", "2026-12-03"])
        self.assertEqual(notes, {"2026-12-01": "Kein Angebot.", "2026-12-04": "Kein Angebot."})
        self.assertEqual([(r["name"], r["description"]) for r in days["2026-12-02"]], [
            ("Gemüseeintopf mit Süßkartoffeln, Kürbis und gelben Linsen dazu Bulgur",   # Fortsetzungszeile angehängt
             "Vegan · Hauptspeise · Dazu Obst oder Bio-Fruchtjoghurt"),
            ("Faschierter Braten mit Gemüse und Kartoffelpüree dazu Joghuirtdip",
             "Traditionell · Hauptspeise · Dazu Obst oder Bio-Fruchtjoghurt")])
        self.assertEqual(wien.KANTINE_INFO, {"2026-11-30": "Suppen-Buffet am Montag, AR am Dienstag"})

    def test_personal_order_lines_are_ignored_and_empty_day_is_marked(self):
        text = ("Mittagstisch-Bestellungen\nKW 51 · 14.12. – 18.12.2026\nDiese Woche ausgewählte Mahlzeiten (3)\n"
                "Mittwoch, 16.12.26\n11:30–13:00\nⓘ Hauptspeisen-Buffet am Montag\n🍽 Hauptspeise\n")
        days, notes = wien.kantine_days(date(2026, 12, 14), text)
        self.assertEqual((days, notes), ({}, {"2026-12-16": "Gerichte noch nicht angegeben."}))
        with self.assertRaises(wien.NotThisWeek):
            wien.kantine_days(date(2027, 3, 1), text)


class Rules(unittest.TestCase):
    def test_austrian_holidays(self):
        self.assertEqual(wien.holiday(date(2026, 12, 8)), "Mariä Empfängnis")
        self.assertEqual(wien.holiday(date(2027, 3, 29)), "Ostermontag")
        self.assertEqual(wien.holiday(date(2027, 5, 27)), "Fronleichnam")
        self.assertIsNone(wien.holiday(date(2026, 12, 9)))

    def test_undated_card_hint_follows_observed_changes(self):
        first = {"fingerprint": "a", "first_seen": "2026-12-02", "changed": False}
        self.assertEqual(wien.westpol_hint(first, date(2026, 12, 2))[1], "unknown")
        self.assertEqual(wien.westpol_hint(first, date(2026, 12, 7))[1], "stale")      # über den Wochenwechsel gleich
        changed = {"fingerprint": "b", "first_seen": "2026-12-06", "changed": True}
        self.assertEqual(wien.westpol_hint(changed, date(2026, 12, 7))[1], "current")  # am Sonntag geändert
        self.assertIn("6.12.", wien.westpol_hint(changed, date(2026, 12, 7))[0])


class Build(unittest.TestCase):
    PAGES = {
        "westpol": "westpol-2026-12-02.txt", "lana": "lana-woche-2026-11-30.txt", "lana-tag": "lana-tag-2026-12-02.txt",
        "marks": "marks-2026-12-01.txt", "chilipfeffer": "chilipfeffer-2026-12-02.txt",
        "radatz": "radatz-2026-12-02.txt", "bombay": "bombay-2026-12-02.txt", "froemmel": "froemmel-2026-12-02.txt",
    }

    def get(self, url):
        pdfs = {"kimizu.pdf": b"%PDF-kimizu", "ditta.pdf": b"%PDF-ditta", "lin.pdf": b"%PDF-lin"}
        if url.split("/")[-1] in pdfs:
            return pdfs[url.split("/")[-1]]
        if url in (wien.SOURCES["kimizu"], wien.SOURCES["ditta"], wien.SOURCES["lin"]):
            name = {wien.SOURCES["kimizu"]: "kimizu", wien.SOURCES["ditta"]: "ditta", wien.SOURCES["lin"]: "lin"}[url]
            return f'<a href="/files/{name}.pdf">LUNCH MITTAGSKARTE Mittagsmenüs</a>'.encode("utf-8")
        key = next(k for k, v in wien.SOURCES.items() if v == url)
        if key == "pars":
            return b"%PDF-pars"
        if key == "nguyen":
            return b"%PDF-nguyen"
        return ("<html><body><pre>" + read(self.PAGES[key]) + "</pre></body></html>").encode("utf-8")

    def run_build(self, previous, now, monday=MONDAY):
        original = (wels.pdf_text, wien.nguyen_blocks, wels.html_text)
        texts = {b"%PDF-ditta": "ditta-2026-12-02.txt", b"%PDF-lin": "lin-2026-12-02.txt"}
        wels.pdf_text = lambda raw: read(texts.get(raw, "pars-2025-09.txt"))
        wien.nguyen_blocks = lambda raw: json.loads(read("kimizu-blocks-2026-12.json" if raw == b"%PDF-kimizu" else "nguyen-blocks-2025-10.json"))
        wels.html_text = lambda raw: raw.decode("utf-8").replace("<html><body><pre>", "").replace("</pre></body></html>", "")
        try:
            return wien.build(previous, monday, now, get=self.get)
        finally:
            wels.pdf_text, wien.nguyen_blocks, wels.html_text = original

    def test_full_week_with_closed_days_and_undated_hint(self):
        result = self.run_build(None, datetime(2026, 12, 2, 10, 0, tzinfo=wels.TZ))
        by_id = {r["id"]: r for r in result["restaurants"]}
        self.assertEqual(result["restaurants"][0]["id"], "kantine")                     # Kantine ganz oben
        self.assertEqual(by_id["pars"]["emptyNotes"]["2026-11-30"], "Montag Ruhetag.")
        self.assertEqual(by_id["chilipfeffer"]["days"]["2026-11-30"], [])
        self.assertEqual(by_id["westpol"]["menuHintState"], "unknown")
        self.assertEqual(by_id["westpol"]["import"]["first_seen"], "2026-12-02")
        # Nächste Woche, Karte unverändert: dieselben Gerichte, aber Hinweis "vermutlich veraltet".
        later = self.run_build(result, datetime(2026, 12, 9, 10, 0, tzinfo=wels.TZ), MONDAY + timedelta(days=7))
        westpol = next(r for r in later["restaurants"] if r["id"] == "westpol")
        self.assertEqual(westpol["menuHintState"], "stale")
        # Feiertag 8.12.: feste Karten und die Karte ohne Datum gelten nicht.
        self.assertEqual(westpol["days"]["2026-12-08"], [])
        self.assertIn("Mariä Empfängnis", westpol["emptyNotes"]["2026-12-08"])
        self.assertEqual(next(r for r in later["restaurants"] if r["id"] == "chilipfeffer")["days"]["2026-12-08"], [])

    def test_unchanged_content_keeps_the_timestamp(self):
        now = datetime(2026, 12, 2, 10, 0, tzinfo=wels.TZ)
        first = self.run_build(None, now)
        again = self.run_build(first, now + timedelta(hours=1))
        self.assertEqual(again["updatedAt"], first["updatedAt"])


if __name__ == "__main__":
    unittest.main()
