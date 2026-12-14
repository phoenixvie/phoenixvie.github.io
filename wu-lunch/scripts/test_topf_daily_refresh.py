"""Topf & Deckel: tägliche Auffrischung einer schon geprüften Woche (Betreiber 14.12.2026).

Am 14.12.2026 tauschte Topf & Deckel das Mittwochsgericht (Käsespätzle statt Hamshuka); die App
zeigte die alte Fassung, weil eine geprüfte Woche nicht neu geladen wurde.
"""
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import update_topf_browser as topf

MONDAY = date(2026, 12, 14)
WEDNESDAY = "2026-12-16"


def dish(day, name, digest):
    return {"name": name, "category": "Hauptgericht", "price_small": 7.5, "price_large": 11.9,
            "source_url": topf.URL, "source_day": day, "source_sha256": digest}


def week(digest="alt", wednesday="Hamshuka mit cremigem Hummus & Salat"):
    days = {}
    for i in range(5):
        day = (MONDAY + timedelta(days=i)).isoformat()
        second = wednesday if day == WEDNESDAY else f"Gericht {i}b"
        days[day] = [dish(day, f"Gericht {i}a", digest + day), dish(day, second, digest + day)]
    return days


def hashes(days, digest):
    return {day: digest + day for day in days}


class MergeWeek(unittest.TestCase):
    def setUp(self):
        self.old = week("alt")
        self.restaurant = {"validFrom": MONDAY.isoformat(), "browser_verified_at": "2026-12-14T07:00:00+01:00",
                           "days": self.old}

    def test_changed_wednesday_is_taken_over_other_days_stay(self):
        new = week("neu", wednesday="Käsespätzle aus dem Ofen mit geriebenem Bergkäse")
        days, digests, changed, refresh = topf.merge_week(
            MONDAY, MONDAY, self.restaurant, hashes(self.old, "alt"), new, hashes(new, "neu"))
        self.assertTrue(refresh)
        self.assertEqual(changed, [WEDNESDAY])
        self.assertIn("Käsespätzle aus dem Ofen mit geriebenem Bergkäse", [x["name"] for x in days[WEDNESDAY]])
        self.assertEqual(digests[WEDNESDAY], "neu" + WEDNESDAY)
        # Unveränderte Tage behalten Einträge und Prüfsumme (kein neuer KI-Fingerabdruck).
        self.assertIs(days["2026-12-15"], self.old["2026-12-15"])
        self.assertEqual(digests["2026-12-15"], "alt2026-12-15")

    def test_past_days_are_never_changed(self):
        new = week("neu", wednesday="Käsespätzle")
        new["2026-12-14"][0]["name"] = "Anderes Montagsgericht"
        days, _, changed, _ = topf.merge_week(MONDAY, date(2026, 12, 15), self.restaurant,
                                              hashes(self.old, "alt"), new, hashes(new, "neu"))
        self.assertEqual(changed, [WEDNESDAY])
        self.assertIs(days["2026-12-14"], self.old["2026-12-14"])

    def test_week_not_yet_verified_is_taken_completely(self):
        new = week("neu")
        days, digests, changed, refresh = topf.merge_week(MONDAY, MONDAY, {"validFrom": "2026-12-07", "days": {}},
                                                          {}, new, hashes(new, "neu"))
        self.assertFalse(refresh)
        self.assertEqual(days, new)
        self.assertEqual(len(changed), 5)


class DailyRefreshRun(unittest.TestCase):
    """Ganzer Lauf von main() mit nachgebildetem Browser: KI nur bei geändertem Inhalt."""

    def run_main(self, new_days):
        old = week("alt")
        data = {"weekStart": MONDAY.isoformat(),
                "restaurants": [{"id": "topfdeckel", "validFrom": MONDAY.isoformat(),
                                 "browser_verified_at": "2026-12-14T07:00:00+01:00", "days": old}],
                "sources": [{"id": "topfdeckel"}]}
        status = {"sources": {"topfdeckel": {"day_sha256": hashes(old, "alt")}},
                  "topf_luna_audit": {"state": "ok", "fingerprint": "vorher"}}
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            paths = {"DATA": folder / "menus.json", "FRONTEND": folder / "data.js", "STATUS": folder / "status.json"}
            paths["DATA"].write_text(json.dumps(data), encoding="utf-8")
            paths["STATUS"].write_text(json.dumps(status), encoding="utf-8")
            audit = mock.Mock(return_value={"state": "ok", "fingerprint": "neu"})
            fixed_today = mock.Mock(wraps=topf.datetime)
            fixed_today.now.return_value = topf.datetime(2026, 12, 15, 8, 0, tzinfo=topf.ZoneInfo("Europe/Vienna"))
            with mock.patch.multiple(topf, **paths), \
                    mock.patch.object(topf, "datetime", fixed_today), \
                    mock.patch.object(topf, "collect_week",
                                      return_value=(new_days, hashes(new_days, "neu"), {d: "<main/>" for d in new_days})), \
                    mock.patch.object(topf, "audit_with_luna", audit), \
                    mock.patch.object(topf, "validate_meal_components"), \
                    mock.patch.object(topf, "quality_warnings", return_value=[]):
                topf.main()
            return (json.loads(paths["DATA"].read_text()), json.loads(paths["STATUS"].read_text()), audit)

    def test_source_changes_wednesday_dish_and_it_is_taken_over(self):
        data, status, audit = self.run_main(week("neu", wednesday="Käsespätzle aus dem Ofen mit geriebenem Bergkäse"))
        names = [x["name"] for x in data["restaurants"][0]["days"][WEDNESDAY]]
        self.assertIn("Käsespätzle aus dem Ofen mit geriebenem Bergkäse", names)
        self.assertNotIn("Hamshuka mit cremigem Hummus & Salat", names)
        self.assertEqual(audit.call_count, 1)  # geänderter Inhalt: eine KI-Kontrolllesung
        self.assertEqual(status["sources"]["topfdeckel"]["day_sha256"]["2026-12-15"], "alt2026-12-15")
        self.assertEqual(status["sources"]["topfdeckel"]["day_sha256"][WEDNESDAY], "neu" + WEDNESDAY)

    def test_unchanged_source_makes_no_ai_request(self):
        data, status, audit = self.run_main(week("neu"))  # anderes HTML, gleicher Inhalt
        audit.assert_not_called()
        self.assertEqual(status["topf_luna_audit"], {"state": "ok", "fingerprint": "vorher"})
        self.assertEqual(status["sources"]["topfdeckel"]["day_sha256"], hashes(week("alt"), "alt"))
        self.assertEqual(data["restaurants"][0]["days"], week("alt"))


if __name__ == "__main__":
    unittest.main()
