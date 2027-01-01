"""Import-Check 1.1.2027 (Neujahr), Originalseiten vom selben Tag.

- Karma Food: Die Karte nach der Winterpause beginnt am Donnerstag ("07.01-08.01"). Der Leser verlangte den Montag und
  drei gefüllte Tage; die Woche ab 4.1. wäre leer geblieben. Dazu "Special 11.50" ohne Eurozeichen und ein
  Gesundheitshinweis in einer Gerichtzeile.
- L'Osteria: Das Lokal zeigt zwischen zwei Saisonkarten keine Gerichte, die App zeigte noch die Karte vom 22.12.
"""
import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.dont_write_bytecode = True
import report_problems as report
import update_menus as legacy
import update_new_restaurants as new

FIXTURES = Path(__file__).parent / "fixtures"
KARMA = (FIXTURES / "karmafood-2027-01-01-winterpause.html").read_bytes()
LOSTERIA = (FIXTURES / "losteria-2027-01-01-zwischen-karten.html").read_bytes()
LOSTERIA_ALT = (FIXTURES / "losteria-2026-12-29.html").read_bytes()
MONDAY = date(2027, 1, 4)
IDENTS = ("mensa", "campus", "glashaus", "baschly", "losteria", "omakueche", "topfdeckel", "gruenehuette", "lia",
          "karmafood", "finn")
CARD = [{"name": "Crema Di Patate Con Tartufo", "price": 7.9, "category": "Saisonkarte"}]


class KarmaAfterTheBreak(unittest.TestCase):
    def test_card_starting_on_thursday_belongs_to_its_week(self):
        days, _ = new.parse_karma_html(KARMA, MONDAY)
        self.assertEqual({day: [row["name"] for row in rows] for day, rows in days.items()}, {
            "2027-01-04": [], "2027-01-05": [], "2027-01-06": [],
            "2027-01-07": ["Kokos Satay Veggie Curry", "Protein Chili sin Carne mit Quinoa", "Karotten Linsen Dal"],
            "2027-01-08": ["Zitronen Veggie Biryani mit Salzzitronen Raita", "Cremiges Korma Veggie Curry"]})

    def test_special_without_euro_sign_keeps_its_own_price(self):
        days, _ = new.parse_karma_html(KARMA, MONDAY)
        self.assertEqual([row["is_special"] for row in days["2027-01-07"]], [False, True, False])

    def test_other_weeks_stay_rejected(self):
        for monday in (date(2026, 12, 28), date(2027, 1, 11), date(2026, 7, 6)):
            with self.subTest(monday=monday), self.assertRaisesRegex(ValueError, "andere Woche"):
                new.parse_karma_html(KARMA, monday)

    def test_monday_card_still_needs_three_days(self):
        with self.assertRaisesRegex(ValueError, "unvollständig"):
            new.parse_karma_html(KARMA.replace(b"Karma Food 07.01-08.01", b"Karma Food 04.01-08.01"), MONDAY)


class LosteriaBetweenTwoCards(unittest.TestCase):
    def run_import(self, seasonal, page, last_success, today=date(2027, 1, 1)):
        monday = today - timedelta(days=today.weekday())
        days = {(monday + timedelta(days=i)).isoformat(): [] for i in range(5)}
        rows = [{"id": i, "status": "empty", "days": dict(days), "validFrom": None, "validUntil": None} for i in IDENTS]
        rows[IDENTS.index("losteria")].update(status="seasonal", seasonal=seasonal)
        data = {"weekStart": monday.isoformat(), "restaurants": rows, "sources": [{"id": i, "status": "empty"} for i in IDENTS]}
        status = {"sources": {"losteria": {"state": "cached", "last_success": last_success}}}

        def get(url, *args, **kwargs):
            if url == legacy.URLS["losteria"]:
                return page
            raise RuntimeError("offline")

        with TemporaryDirectory() as tmp:
            paths = [Path(tmp) / name for name in ("menus.json", "data.js", "status.json")]
            paths[0].write_text(json.dumps(data), encoding="utf-8")
            paths[2].write_text(json.dumps(status), encoding="utf-8")
            with patch.multiple(legacy, JSON_PATH=paths[0], DATA_PATH=paths[1], STATUS_PATH=paths[2]), \
                 patch.object(legacy, "safe_get", side_effect=get), patch.object(legacy.time, "sleep"), \
                 patch.dict("os.environ", {"WU_RECHECK_ALL": "0", "ANTHROPIC_API_KEY": ""}):
                legacy.run(today)
            result, state = (json.loads(paths[i].read_text(encoding="utf-8")) for i in (0, 2))
        return legacy.restaurant(result, "losteria"), state["sources"]["losteria"]

    def test_removed_card_disappears(self):
        card, state = self.run_import(CARD, LOSTERIA, "2026-12-22T12:11:35+01:00")
        self.assertEqual((card["status"], card["seasonal"], state["state"]), ("not_published", [], "not_published"))

    def test_new_card_is_found_in_the_next_run(self):
        card, state = self.run_import([], LOSTERIA_ALT, "2026-12-22T12:11:35+01:00")
        self.assertEqual((card["status"], len(card["seasonal"]), state["state"]), ("seasonal", 4, "ok"))

    def test_unreadable_page_is_no_reason_to_drop_the_card(self):
        card, state = self.run_import(CARD, b"<h1>Wartung</h1>", "2026-12-22T12:11:35+01:00")
        self.assertEqual((card["status"], card["seasonal"], state["state"]), ("seasonal", CARD, "error"))

    def test_checked_weekly_and_after_a_new_month(self):
        seen = "2026-12-22T12:11:35+01:00"
        self.assertEqual([legacy.losteria_due(seen, day) for day in (
            date(2026, 12, 28), date(2026, 12, 29))], [False, True])
        self.assertTrue(legacy.losteria_due("2026-12-31T12:00:00+01:00", date(2027, 1, 1)))

    def test_waiting_for_the_new_card_is_no_disturbance(self):
        from datetime import datetime
        now = datetime(2027, 1, 7, 12, tzinfo=legacy.TZ)
        days = {(MONDAY + timedelta(days=i)).isoformat(): [] for i in range(5)}
        data = {"weekStart": MONDAY.isoformat(), "restaurants": [{"id": i, "status": "not_published", "days": days}
                                                                 for i in ("losteria", "campus")]}
        self.assertEqual(list(report.wu_problems({"sources": {}}, data, now)), ["wu:campus"])


if __name__ == "__main__":
    unittest.main()
