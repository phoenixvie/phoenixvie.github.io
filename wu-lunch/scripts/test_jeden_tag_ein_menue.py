"""Ausfälle vom 9. bis 23.12.2026: Kein Lokal darf leer bleiben, nur weil Technik um die Karte herum ausfällt."""
import copy
import json
import re
import sys
import types
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ai_stapel  # noqa: E402
import claude_ai  # noqa: E402
import menu_sanity as sanity  # noqa: E402
import report_problems  # noqa: E402
import test_menu_sanity as tms  # noqa: E402
import update_menus as menus  # noqa: E402
import update_new_restaurants as new  # noqa: E402

FIXTURES = HERE / "fixtures"
WORKFLOW = (HERE.parents[1] / ".github/workflows/wu-lunch-menus.yml").read_text(encoding="utf-8")


class FreigabeAusfall(unittest.TestCase):
    NEW = [{"name": "Neues Finn Gericht", "price": 9.9, "category": "Fleisch"}]
    OLD = [{"name": "Bisheriges Finn Gericht", "price": 9.5, "category": "Fleisch"}]

    def setUp(self):
        self.helper = tms.MenuSanityTests()
        tmp, self.root = self.helper.two_restaurants(self.NEW)
        self.addCleanup(tmp.cleanup)
        self.live = self.helper.published([], week="2026-11-09")   # neue Woche: noch nichts online

    def run_sanity(self, **review):
        with patch.object(sanity, "ROOT", self.root), patch.object(sanity, "REPORT", self.root / "data/report.json"), \
                patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test"}), \
                patch.object(sanity, "published_menu", return_value=copy.deepcopy(self.live)), \
                patch.object(sanity, "review_with_luna", **review):
            report = sanity.run()
        data = json.loads((self.root / "data/menus.json").read_text())
        return report, {r["id"]: r for r in data["restaurants"]}, data

    def status(self):
        return json.loads((self.root / "status.json").read_text())

    def test_outage_shows_the_card_when_nothing_else_is_online_and_checks_it_later(self):
        report, by_id, data = self.run_sanity(side_effect=RuntimeError("HTTP 401"))
        self.assertEqual(by_id["finn"]["days"]["2026-11-16"], self.NEW)
        self.assertEqual(sorted(report["unreviewed"]), ["finn", "mensa"])
        self.assertNotIn("withheld", report)
        self.assertEqual(report["reviewed"], {})
        self.assertIs(by_id["finn"]["unreviewed"], True)     # Hinweis für Besucher
        found = report_problems.wu_problems(self.status(), data)
        self.assertIn("HTTP 401", found["wu:finn"]["message"])
        self.assertIn("ist online", found["wu:finn"]["detail"])
        # Prüfung geht wieder: bestanden, Hinweis verschwindet.
        self.live = data
        report, by_id, data = self.run_sanity(return_value=[])
        self.assertEqual(report["state"], "passed")
        self.assertIn("finn", report["reviewed"])
        self.assertNotIn("unreviewed", by_id["finn"])
        self.assertNotIn("unreviewed", self.status())
        self.assertEqual(report_problems.wu_problems(self.status(), data), {})

    def test_card_disappears_when_the_late_check_objects(self):
        _, _, self.live = self.run_sanity(side_effect=RuntimeError("HTTP 401"))
        review = lambda rows, *_: ([{"restaurant": "finn", "day": "2026-11-16", "index": 0, "reason": "falsch"}]
                                   if rows[0]["id"] == "finn" else [])
        report, by_id, _ = self.run_sanity(side_effect=review)
        self.assertEqual(by_id["finn"]["days"], {"2026-11-16": []})
        self.assertEqual(sorted(report["withheld"]), ["finn"])
        self.assertNotIn("unreviewed", by_id["finn"])
        self.assertTrue(by_id["mensa"]["days"]["2026-11-16"])

    def test_outage_never_replaces_an_approved_card(self):
        self.live = self.helper.published(self.OLD)
        report, by_id, _ = self.run_sanity(side_effect=RuntimeError("HTTP 401"))
        self.assertEqual(by_id["finn"]["days"]["2026-11-16"], self.OLD)
        self.assertNotIn("unreviewed", by_id["finn"])
        self.assertEqual(sorted(report["withheld"]), ["finn", "mensa"])

    def test_hard_finding_is_never_published(self):
        data = json.loads((self.root / "data/menus.json").read_text())
        data["restaurants"][1]["days"]["2026-11-16"] = self.NEW * 2
        (self.root / "data/menus.json").write_text(json.dumps(data))
        report, by_id, _ = self.run_sanity(side_effect=RuntimeError("HTTP 401"))
        self.assertEqual(by_id["finn"]["days"], {"2026-11-16": []})
        self.assertEqual(report["withheld"]["finn"]["source"], "hard")

    def test_waiting_batch_is_brief_then_the_card_is_shown(self):
        candidate = (self.root / "data/menus.json").read_text()
        pending = claude_ai.StapelOffen("im Stapel")
        report, by_id, _ = self.run_sanity(side_effect=pending)
        self.assertEqual(by_id["finn"]["days"], {"2026-11-16": []})
        self.assertEqual(self.status()["sources"]["finn"]["state"], "review_pending")
        path = self.root / "data/report.json"
        stored = json.loads(path.read_text())
        for entry in stored["waiting"].values():
            entry["since"] = (datetime.now(timezone.utc) - timedelta(minutes=61)).isoformat()
        path.write_text(json.dumps(stored))
        (self.root / "data/menus.json").write_text(candidate)
        report, by_id, _ = self.run_sanity(side_effect=pending)
        self.assertEqual(by_id["finn"]["days"]["2026-11-16"], self.NEW)
        self.assertEqual(sorted(report["unreviewed"]), ["finn", "mensa"])


class Folgelauf(unittest.TestCase):
    def data(self, step="menu_sanity"):
        return {"anfragen": {"a": {"status": "offen", "schritt": step, "stapel": "b1"}}, "stapel": {"b1": {"status": "offen"}}}

    def client(self, answers):
        answers = iter(answers)

        def retrieve(_):
            value = next(answers)
            if isinstance(value, Exception):
                raise value
            return types.SimpleNamespace(processing_status=value)
        return types.SimpleNamespace(messages=types.SimpleNamespace(batches=types.SimpleNamespace(retrieve=retrieve)))

    def wait(self, data, answers, minutes=10, key="k"):
        clock = [0]
        result = ai_stapel.follow_up(minutes, key=key, data=data, client=self.client(answers),
                                     sleep=lambda s: clock.__setitem__(0, clock[0] + s), clock=lambda: clock[0])
        return result, clock[0]

    def test_waits_until_finished_and_survives_network_errors(self):
        self.assertEqual(self.wait(self.data(), ["in_progress", OSError("weg"), "ended"]), (True, 60))

    def test_still_open_after_the_limit_asks_for_another_run(self):
        self.assertEqual(self.wait(self.data(), ["in_progress"] * 9, minutes=1), (True, 60))

    def test_nothing_to_wait_for(self):
        self.assertEqual(self.wait(self.data("html_ai"), [])[0], False)
        self.assertEqual(self.wait({"anfragen": {}, "stapel": {}}, [])[0], False)
        self.assertEqual(self.wait(self.data(), [], key="")[0], False)

    def test_workflow_starts_a_bounded_follow_up_and_scheduled_runs_survive_red_tests(self):
        self.assertIn("ai_stapel.py folgelauf 10", WORKFLOW)
        self.assertIn("-f folge=$((FOLGE + 1))", WORKFLOW)
        self.assertIn("FOLGE >= 6", WORKFLOW)
        self.assertGreater(WORKFLOW.index("ai_stapel.py folgelauf"), WORKFLOW.index("publish_data.sh"))
        self.assertRegex(WORKFLOW, r"needs\.test\.result == 'failure' && github\.event_name != 'push'")
        self.assertRegex(re.sub(r"\s+", " ", WORKFLOW), r"always\(\) && github\.ref == 'refs/heads/master' && !cancelled\(\)")


class FinnPreis(unittest.TestCase):
    def setUp(self):
        raw = json.loads((FIXTURES / "finn-2026-12-22-zusatzangebote.json").read_text(encoding="utf-8"))
        self.url, self.first, self.second = raw["quelle"], raw["lesungen"]["zusatz-1"], raw["lesungen"]["zusatz-2"]

    def test_agreeing_medium_reading_keeps_the_combo_price(self):
        self.assertEqual(new.verify_finn_weekly_extras(self.first, self.second, self.url),
                         {"Tagessuppe oder Salat": 3.5, "Hauptgericht mit Suppe": 11.0})

    def test_low_or_unproven_reading_is_still_rejected(self):
        for change in ({"confidence": "low"}, {"evidence_excerpt": "SUPPE/SALAT: unlesbar"}):
            second = copy.deepcopy(self.second)
            second["items"][0].update(change)
            with self.assertRaises(ValueError):
                new.verify_finn_weekly_extras(self.first, second, self.url)


class BaschlyPause(unittest.TestCase):
    RAW = (FIXTURES / "baschly-2026-12-23-winterpause.html").read_bytes()

    def names(self, monday, today, raw=None):
        days = menus.baschly_pause(raw or self.RAW, monday, today)
        return days and {d[5:]: [x["name"] for x in rows] for d, rows in days.items() if rows}

    def test_notice_from_today_until_the_shop_is_back(self):
        text = ["Winterpause – wieder da ab 4. Jänner"]
        self.assertEqual(self.names(date(2026, 12, 21), date(2026, 12, 23)), {d: text for d in ("12-23", "12-24", "12-25")})
        self.assertEqual(len(self.names(date(2026, 12, 28), date(2026, 12, 28))), 5)
        self.assertIsNone(self.names(date(2027, 1, 4), date(2027, 1, 4)))   # ab dann wieder die Karte verlangen
        item = menus.baschly_pause(self.RAW, date(2026, 12, 21), date(2026, 12, 23))["2026-12-23"][0]
        self.assertEqual((item["price"], item["priceLabel"], item["category"]), (None, " ", "Hinweis"))

    def test_a_real_card_or_unknown_page_is_no_pause(self):
        card = b"<p>Wir machen im Sommer Betriebsurlaub.</p><p>Angebot dieser Woche</p><p>Montag</p>"
        self.assertIsNone(self.names(date(2026, 12, 21), date(2026, 12, 23), card))
        self.assertIsNone(self.names(date(2026, 12, 21), date(2026, 12, 23), b"<p>Wird bald er\xc3\xb6ffnet</p>"))


class KarmaVegan(unittest.TestCase):
    PDF = """FRIDAY\nVegetarisches\nButter Gemüse\nCurry\nVEGGIE · GF\nCURRY\nDal mit Punjabi\nGewürz Tadka\nVEGAN · GF\nDAL
Veggie (M)eatballs\nmit Parmesan\nVEGGIE · (VEGAN OHNE TOPPING)\nSPECIAL\nGelbes Thai Veggie\nCurry\nVEGGIE\nCURRY
Vindaloo Veggie\nCurry\nVEGAN · GF\nCURRY"""

    def test_pdf_veggie_beats_website_vegan_but_never_the_other_way(self):
        rows = [{"name": name, "diet": diet} for name, diet in (
            ("Vegetarisches Butter Gemüse Curry", "vegan"), ("Dal mit Punjabi Gewürz Tadka", "vegan"),
            ("Veggie (M)eatballs mit Parmesan", "vegan"), ("Gelbes Thai Veggie Curry", "vegan"),
            ("Vindaloo Veggie Curry", "vegan"), ("Vindaloo Veggie Curry", "veggie"), ("Unbekanntes Gericht", "vegan"))]
        new.cautious_karma_diets({"2026-12-15": rows}, self.PDF)
        self.assertEqual([r["diet"] for r in rows], ["veggie", "vegan", "veggie", "veggie", "vegan", "veggie", "vegan"])


if __name__ == "__main__":
    unittest.main()
