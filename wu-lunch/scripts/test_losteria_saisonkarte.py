"""Saisonkarte von L'Osteria übersteht den Wochenwechsel (22.12.2026, ohne Netz)."""
from datetime import date, timedelta
import copy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import menu_sanity as sanity
import update_menus as legacy

MONDAY = date(2026, 12, 21)
WEEK = MONDAY.isoformat()
CARD = [{"name": "Crema Di Patate Con Tartufo", "price": 7.9, "category": "Saisonkarte"}]
NEW = [{"name": "Neues, noch ungeprüftes Gericht", "price": 9.9, "category": "Saisonkarte"}]


def losteria(status, seasonal, monday=MONDAY):
    return {"id": "losteria", "status": status, "seasonal": copy.deepcopy(seasonal), "validFrom": None, "validUntil": None,
            "days": {(monday + timedelta(days=i)).isoformat(): [] for i in range(5)}}


class SeasonalCardTests(unittest.TestCase):
    def test_approved_card_stays_visible_while_the_new_week_waits_for_approval(self):
        published = {"weekStart": "2026-12-14", "restaurants": [losteria("seasonal", CARD, date(2026, 12, 14))]}
        restored = sanity.restore_published(losteria("seasonal", NEW), published, WEEK)
        self.assertEqual((restored["status"], restored["seasonal"]), ("seasonal", CARD))  # nie das Ungeprüfte

    def test_without_an_approved_card_nothing_is_shown(self):
        restored = sanity.restore_published(losteria("seasonal", NEW), None, WEEK)
        self.assertEqual((restored["status"], restored["seasonal"]), ("empty", []))

    def test_lost_status_is_repaired_without_fetching_the_page(self):
        idents = ("mensa", "campus", "glashaus", "baschly", "losteria", "omakueche", "topfdeckel", "gruenehuette",
                  "lia", "karmafood", "finn")
        rows = [losteria("empty", CARD) if i == "losteria" else {**losteria("empty", []), "id": i} for i in idents]
        data = {"weekStart": WEEK, "weekEnd": (MONDAY + timedelta(days=4)).isoformat(), "restaurants": rows,
                "sources": [{"id": i, "status": "empty"} for i in idents]}
        status = {"sources": {"losteria": {"state": "cached", "last_success": WEEK + "T12:00:00+01:00"}}, "problems": []}
        fetched = []

        def offline(url, *args, **kwargs):
            fetched.append(url)
            raise RuntimeError("offline")

        with TemporaryDirectory() as tmp:
            paths = {name: Path(tmp) / name for name in ("menus.json", "data.js", "status.json")}
            paths["menus.json"].write_text(json.dumps(data), encoding="utf-8")
            paths["status.json"].write_text(json.dumps(status), encoding="utf-8")
            with patch.multiple(legacy, JSON_PATH=paths["menus.json"], DATA_PATH=paths["data.js"],
                                STATUS_PATH=paths["status.json"]), \
                 patch.object(legacy, "safe_get", side_effect=offline), patch.object(legacy.time, "sleep"), \
                 patch.dict("os.environ", {"WU_RECHECK_ALL": "0", "ANTHROPIC_API_KEY": ""}):
                legacy.run(MONDAY + timedelta(days=1))
            result = json.loads(paths["menus.json"].read_text(encoding="utf-8"))
        card = legacy.restaurant(result, "losteria")
        self.assertEqual((card["status"], card["seasonal"]), ("seasonal", CARD))
        self.assertNotIn(legacy.URLS["losteria"], fetched)


if __name__ == "__main__":
    unittest.main()
