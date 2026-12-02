"""Topf & Deckel: Vorwochen-Karte unter neuem Datum ist noch nicht veröffentlicht (Vorfall 30.11.2026)."""
import unittest
from datetime import date

import update_topf_browser as topf

MONDAY = date(2026, 11, 30)


def week(*names):
    return {"2026-11-30": [{"name": "Karfiolsuppe", "category": "Suppe"}] +
            [{"name": n, "category": "Hauptgericht"} for n in names]}


LAST = week("Grünes Thai Curry mit Huhn", "Hühnerpfanne mit Bratkartoffeln", "Kürbis-Feta Lasagne", "Kichererbsen-Tofu-Curry")


class LastWeekGuard(unittest.TestCase):
    def test_same_dishes_as_last_week_are_rejected(self):
        previous = set(topf.main_dishes(LAST))
        with self.assertRaises(topf.LastWeekMenu):
            topf.reject_last_week(MONDAY, LAST, previous)

    def test_new_dishes_pass_even_when_a_classic_repeats(self):
        new = week("Quesadillas mit Faschiertem", "Kalbsrahmgulasch", "Zitronen Zucchini Risotto", "Kichererbsen-Tofu-Curry")
        topf.reject_last_week(MONDAY, new, set(topf.main_dishes(LAST)))

    def test_previous_week_comes_from_status_or_from_the_stored_days(self):
        stored = {"topf_week_mains": {"week": "2026-11-23", "mains": ["a", "b"]}}
        self.assertEqual(topf.previous_mains(MONDAY, stored, {}), {"a", "b"})
        restaurant = {"validFrom": "2026-11-23", "days": LAST}
        self.assertEqual(topf.previous_mains(MONDAY, {}, restaurant), set(topf.main_dishes(LAST)))
        # Ein erneutes Lesen derselben Woche vergleicht nicht mit sich selbst.
        self.assertEqual(topf.previous_mains(MONDAY, {"topf_week_mains": {"week": "2026-11-30", "mains": ["a"]}},
                                             {"validFrom": "2026-11-30", "days": LAST}), set())

    def test_not_published_is_not_counted_as_a_failure(self):
        import json, tempfile
        from pathlib import Path
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "status.json"
            path.write_text(json.dumps({"topf_browser_attempt": {"failures": 1}}), encoding="utf-8")
            with mock.patch.object(topf, "STATUS", path):
                topf.record_failed_attempt(topf.LastWeekMenu("alt"), count=False)
                self.assertEqual(json.loads(path.read_text())["topf_browser_attempt"]["failures"], 1)
                topf.record_failed_attempt(ValueError("kaputt"))
                self.assertEqual(json.loads(path.read_text())["topf_browser_attempt"]["failures"], 2)


if __name__ == "__main__":
    unittest.main()
