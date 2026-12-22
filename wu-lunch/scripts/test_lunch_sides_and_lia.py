"""Cross-restaurant side ordering and Lia WU price regression (offline)."""
import importlib.util
import json
from datetime import date
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from live_daten import braucht_live_daten

ROOT=Path(__file__).resolve().parents[1]
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
menus=load("menus_lunch",ROOT/"scripts"/"update_menus.py")
new=load("new_lunch",ROOT/"scripts"/"update_new_restaurants.py")
WEEK=date(2026,11,2)
SOURCE="https://cdn.shopify.com/files/FINN_kw45.jpg?v=1793577600"

def ai_side(name,cat,price):
    return {"date":None,"name":name,"category":cat,"price_eur":price,
            "source_url":SOURCE,"confidence":"high",
            "evidence_excerpt":name+" 3,50 €","included_items":[]}

class SideAndPriceTests(unittest.TestCase):
    def test_lia_price_after_allergens(self):
        raw=('<html><body><div>Tagesmenü Lia Coffee am WU Campus</div>'
             '<p>Donnerstag 05.11.</p>'
             '<span>Lasagne klassisch – mit Schwein & Rind (A, G)</span>'
             '<span>€ 10,00</span>'
             '<p>Tagesmenü Lia Bistro</p></body></html>').encode()
        days,_=menus.parse_lia_week(raw,WEEK)
        item=days["2026-11-05"][0]
        self.assertAlmostEqual(item["price"],10)
        self.assertIn("Lasagne klassisch",item["name"])

    def test_lia_price_at_end_of_dish(self):
        raw=('<html><body>Tagesmenü Lia Coffee am WU Campus'
             '<div>Donnerstag 05.11.</div>'
             '<p>Lasagne klassisch – mit Schwein & Rind (A,G) € 10,00</p>'
             '<div>Tagesmenü Lia Bistro</div></body></html>').encode()
        days,_=menus.parse_lia_week(raw,WEEK)
        self.assertAlmostEqual(days["2026-11-05"][0]["price"],10)

    def test_lia_isolated_prices_stay_with_preceding_dish(self):
        raw=('<html><body>Tagesmenü Lia Coffee am WU Campus'
             '<div>Donnerstag 05.11.</div>'
             '<p>Lasagne klassisch – mit Schwein &amp; Rind (A,G)</p><b>€ 10,00</b>'
             '<p>Gemüselasagne (A,G) Veggie</p><b>€ 10,00</b>'
             '<div>Tagesmenü Lia Bistro</div></body></html>').encode()
        days,_=menus.parse_lia_week(raw,WEEK)
        self.assertEqual([(x["name"],x["price"]) for x in days["2026-11-05"]], [
            ("Lasagne klassisch – mit Schwein & Rind",10.0), ("Gemüselasagne",10.0)])

    def test_lia_li_price_overrides_flattened_translation_ambiguity(self):
        raw=('<html><body>Tagesmenü Lia Coffee am WU Campus'
             '<div>Donnerstag 05.11.</div>'
             '<ul><li>Lasagne klassisch – mit Schwein &amp; Rind / '
             '<em>Lasagne classic style with beef and pork (A,G)</em> <b>€ 10,00</b></li>'
             '<li>Gemüselasagne / <em>Vegetable lasagna (A,G)</em> Veggie <b>€ 10,00</b></li></ul>'
             '<div>Tagesmenü Lia Bistro</div></body></html>').encode()
        days,_=menus.parse_lia_week(raw,WEEK)
        self.assertEqual([x["price"] for x in days["2026-11-05"]],[10.0,10.0])

    def test_lia_li_price_normalizes_html_entities(self):
        raw=('<html><body>Tagesmenü Lia Coffee am WU Campus'
             '<div>Donnerstag 05.11.</div><ul>'
             '<li>Lasagne klassisch – mit Schwein &#038; Rind / '
             '<em>Lasagne classic (A,G)</em> <b>€ 10,00</b></li></ul>'
             '<div>Tagesmenü Lia Bistro</div></body></html>').encode()
        days,_=menus.parse_lia_week(raw,WEEK)
        self.assertEqual(days["2026-11-05"][0]["price"],10.0)

    def test_topf_publishes_salad_and_dessert_with_source_prices(self):
        lines=["Vorspeisen","Klein €3.90 / Groß €5.90","Kürbiscremesuppe","Haussalat",
               "Hauptspeisen","Linsen-Curry mit Reis und Gemüse","Gemüsepfanne mit Couscous",
               "Dessert","Dessert des Tages","€ 2.90"]
        starters=menus.topf_starters(lines)
        desserts=menus.topf_desserts(lines)
        self.assertEqual([(x["name"],x["category"],x["price_small"],x["price_large"]) for x in starters], [
            ("Kürbiscremesuppe","Suppe",3.9,5.9), ("Haussalat","Salat",3.9,5.9)])
        self.assertEqual([(x["name"],x["price"],x["category"]) for x in desserts],
                         [("Dessert des Tages",2.9,"Nachspeise")])

    def test_topf_newsletter_gift_is_not_a_dessert_for_sale(self):
        lines=["Dessert","Dessert des Tages","€ 2.90","Gratis-Dessert zum Start",
               "Dein erstes Dessert geht auf uns."]
        self.assertEqual([item["name"] for item in menus.topf_desserts(lines)],
                         ["Dessert des Tages"])

    def test_finn_verified_sides_and_combo(self):
        first={"status":"found","warnings":[],"items":[
            ai_side("Tagessuppe oder Salat","Suppe/Salat",3.5),
            ai_side("Hauptgericht mit Suppe","Menüoption",11),
        ]}
        second=json.loads(json.dumps(first))
        prices=new.verify_finn_weekly_extras(first,second,SOURCE)
        self.assertEqual(prices["Tagessuppe oder Salat"],3.5)
        self.assertEqual(prices["Hauptgericht mit Suppe"],11)
        days={"2026-11-05":[{"name":"Lasagne","category":"Fleisch","price":10}]}
        new.attach_finn_weekly_extras(days,prices,SOURCE)
        self.assertEqual(days["2026-11-05"][0]["price"],3.5)
        self.assertEqual(days["2026-11-05"][1]["menu_options"][0]["total_price"],11)

    def test_finn_mismatched_sides_never_apply(self):
        first={"status":"found","warnings":[],"items":[ai_side("Tagessuppe oder Salat","Suppe/Salat",3.5)]}
        second={"status":"found","warnings":[],"items":[ai_side("Tagessuppe oder Salat","Suppe/Salat",4)]}
        with self.assertRaisesRegex(ValueError,"widersprechen"):
            new.verify_finn_weekly_extras(first,second,SOURCE)

    @braucht_live_daten
    def test_finn_soup_not_included_without_claim(self):
        # Prüft nur die feste Regel an den veröffentlichten Daten: Suppe/Salat ist nie im Hauptgericht enthalten.
        # Bis 17.12.2026 verlangte der Test hier auch Suppe/Salat 3,50 € in den Live-Daten. Fehlten die
        # Zusatzangebote (Lesung nicht freigegeben), scheiterte der Testjob – und damit blieb jeder WU-Import
        # aus (17.12. 10:31 bis 18.12.). Die Zusatzangebote selbst prüfen die Fixture-Tests unten.
        raw=json.loads((ROOT/"data"/"menus.json").read_text())
        finn=next(r for r in raw["restaurants"] if r["id"]=="finn")
        for meals in finn["days"].values():
            for item in meals:
                if item.get("category") in ("Suppe/Salat","Nachspeise"):
                    self.assertIn("nicht im Hauptgerichtpreis enthalten",item.get("description",""))
                    continue
                self.assertFalse(item.get("included_choices"))
                self.assertFalse(item.get("included_soup"))

    def finn_extras_fixture(self):
        raw=json.loads((ROOT/"scripts"/"fixtures"/"finn-2026-12-17-zusatzangebote.json").read_text(encoding="utf-8"))
        return raw["quelle"],raw["lesungen"]["zusatz-1"],raw["lesungen"]["zusatz-2"]

    def test_finn_extras_harmless_warnings_2026_12_17(self):
        source,first,second=self.finn_extras_fixture()
        prices=new.verify_finn_weekly_extras(first,second,source)
        self.assertEqual(prices,{"Tagessuppe oder Salat":3.5,"Hauptgericht mit Suppe":11.0})
        days={"2026-12-18":[{"name":"Tofu-Gemüse-Wok mit Reis","category":"Veggie","price":10.0},
                            {"name":"Rindfleisch-Gemüse-Wok mit Reis","category":"Fleisch","price":10.0}]}
        new.attach_finn_weekly_extras(days,prices,source)
        meals=days["2026-12-18"]
        self.assertEqual((meals[0]["category"],meals[0]["price"]),("Suppe/Salat",3.5))
        self.assertEqual([m["menu_options"][0]["total_price"] for m in meals[1:]],[11.0,11.0])

    def test_finn_extras_doubt_still_blocks(self):
        source,first,second=self.finn_extras_fixture()
        for doubt in ("Preis für Suppe/Salat unklar, Ziffer teilweise verdeckt",
                      "Kombipreis schwer lesbar",
                      "Datum der Karte weicht ab"):
            changed=json.loads(json.dumps(second)); changed["warnings"]=changed["warnings"]+[doubt]
            with self.assertRaisesRegex(ValueError,"nicht klar lesbar"):
                new.verify_finn_weekly_extras(first,changed,source)
        changed=json.loads(json.dumps(second)); changed["items"][0]["price_eur"]=4.0
        with self.assertRaisesRegex(ValueError,"widersprechen"):
            new.verify_finn_weekly_extras(first,changed,source)

    def test_finn_extras_warning_topics(self):
        ok=new.finn_extras_warning_harmless
        self.assertTrue(ok("Keine Nachspeisen auf dem Wochenbild beworben."))
        self.assertTrue(ok("Allergene der Tagessuppe: 'laut Tagesaushang', daher nicht angegeben."))
        self.assertTrue(ok("Das Jahr ist im Bild nicht lesbar."))
        self.assertFalse(ok("Suppenpreis nicht lesbar"))
        self.assertFalse(ok("Möglicherweise gilt der Kombipreis nur für Fleisch"))

    def test_shared_frontend_sorting(self):
        html=(ROOT/"index.html").read_text()
        self.assertIn("function mealPosition(item)",html)
        self.assertIn("const sorted=[...raw].sort((a,b)=>rank(a)-rank(b));",html)
        self.assertIn("menu_options||[]",html)

if __name__=="__main__":
    unittest.main()
