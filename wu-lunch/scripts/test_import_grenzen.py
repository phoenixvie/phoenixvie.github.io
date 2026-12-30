"""Import: Ein Lokal darf die anderen nicht mitreißen, und fremder Text bleibt Text (Durchsicht 23.12.2026)."""
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import menu_sanity as sanity  # noqa: E402
import report_problems as report  # noqa: E402
import test_jeden_tag_ein_menue as ausfall  # noqa: E402
import update_menus as menus  # noqa: E402

MONDAY = date(2026, 11, 16)


class EinLokal(unittest.TestCase):
    def test_bad_portion_names_only_hold_back_one_restaurant(self):
        def week(*items):
            days = menus.blank_days(MONDAY)
            days[MONDAY.isoformat()] = [dict(i) for i in items]
            return days, (MONDAY, date(2026, 11, 20))
        campus = week(menus.make_item("Curry (klein)", 1, "Menü 1"), menus.make_item("Curry (groß)", 1, "Menü 2"))
        huette = week(menus.make_item("Rindsgulasch", 11.9, "Hauptgericht"))
        with tempfile.TemporaryDirectory() as folder:
            data = menus.load_data()
            root = Path(folder)
            (root / "menus.json").write_text(json.dumps(data), encoding="utf-8")
            with patch.object(menus, "JSON_PATH", root / "menus.json"), patch.object(menus, "DATA_PATH", root / "data.js"), \
                    patch.object(menus, "STATUS_PATH", root / "status.json"), patch.object(menus, "safe_get", return_value=b"x"), \
                    patch.object(menus, "get_lia", return_value=b"x"), \
                    patch.object(menus, "parse_campus", return_value=campus), \
                    patch.object(menus, "parse_gruenehuette", return_value=huette):
                menus.run(MONDAY)
            result = json.loads((root / "menus.json").read_text(encoding="utf-8"))
            status = json.loads((root / "status.json").read_text(encoding="utf-8"))
        rows = {r["id"]: r for r in result["restaurants"]}
        self.assertEqual(rows["gruenehuette"]["days"]["2026-11-16"][0]["name"], "Rindsgulasch")
        self.assertFalse(any(rows["campus"]["days"].values()))
        self.assertEqual(status["sources"]["campus"]["state"], "error")
        self.assertEqual(status["sources"]["campus"]["consecutive_failures"], 1)


class Zweitpruefung(ausfall.FreigabeAusfall):
    def check(self, message):
        self.setUp()   # jede Meldung mit frischer Karte
        report_, by_id, _ = self.run_sanity(side_effect=ValueError(message))
        return report_, by_id["finn"]["days"]["2026-11-16"]

    def test_no_verdict_is_not_an_outage(self):
        for message in ("Claude hat die Antwort abgelehnt",
                        "menu_sanity/finn: heute bereits 2-mal an Claude geschickt (Claude hat die Antwort abgelehnt); neuer Versuch"):
            report_, days = self.check(message)
            self.assertEqual(days, [], message)
            self.assertIn("finn", report_["withheld"])

    def test_real_outage_still_shows_the_card(self):
        for message in ("Claude API HTTP 429: Grenze erreicht", "Claude API nicht erreichbar: APIConnectionError",
                        "Modellantwort nicht vollständig (Längengrenze erreicht)", "KI-Plausibilitätsprüfung unvollständig"):
            self.assertEqual(self.check(message)[1], self.NEW)

    def test_markup_is_rejected_in_every_field(self):
        row = {"name": "Curry", "price": 9.9, "category": "<img src=x>"}
        self.assertTrue(any("HTML" in issue for issue in sanity.row_issues([row])))


class Browserstart(unittest.TestCase):
    def test_sandbox_first_then_visible_fallback(self):
        import update_topf_browser as topf
        starts = []

        class Chromium:
            def launch(self, **options):
                starts.append(options)
                if options.get("chromium_sandbox"):
                    raise RuntimeError("keine Sandbox")
                return "browser"
        with patch("builtins.print") as output:
            self.assertEqual(topf.start_browser(Chromium()), "browser")
        self.assertEqual([o.get("chromium_sandbox") for o in starts], [True, None])
        self.assertIn("ohne Sandbox", output.call_args.args[0])
        for options in starts:
            self.assertIn("--host-resolver-rules=", options["args"][0])
            self.assertFalse([name for name in options["env"] if "KEY" in name or "TOKEN" in name])


class Meldung(unittest.TestCase):
    def test_source_text_stays_plain(self):
        problem = {"name": "Glashaus", "place": "WU", "url": "", "detail": "x",
                   "message": "Textanfang: `\n@phoenixvie [hier](https://boese.example) <b>"}
        body = report.issue_body("wu:glashaus", problem)
        line = next(x for x in body.splitlines() if x.startswith("- Meldung"))
        self.assertEqual(line.count("`"), 2)
        self.assertNotIn("https://", line)
        self.assertFalse(report.alerted({"title": "Import-Störung", "body": body}))


if __name__ == "__main__":
    unittest.main()
