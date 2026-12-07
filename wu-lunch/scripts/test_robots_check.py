"""Offene Kennung und robots.txt: keine vorgetäuschte Browser-Kennung, Verbote werden beachtet (ohne Netz)."""
import json
import unittest
from datetime import date, datetime
from pathlib import Path

import robots_check
import update_wels as wels

SCRIPTS = Path(__file__).resolve().parent


class RobotsCheckTest(unittest.TestCase):
    def setUp(self):
        robots_check._cache.clear()

    def tearDown(self):
        robots_check._cache.clear()

    def test_open_user_agent_names_us_and_a_contact(self):
        self.assertTrue(robots_check.USER_AGENT.startswith(robots_check.ROBOTS_TOKEN + "/"))
        self.assertIn("https://wufood.at/wu-lunch/impressum.html", robots_check.USER_AGENT)
        self.assertNotIn("Mozilla", robots_check.USER_AGENT)

    def test_no_import_pretends_to_be_a_browser(self):
        for path in [*SCRIPTS.glob("*.py"), SCRIPTS.parent / "ai-pilot/ai_direct.py"]:
            if path.name.startswith("test_"):
                continue
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("Mozilla/5.0", text, path.name)
            self.assertNotIn("Chrome/1", text, path.name)
        self.assertEqual(wels.USER_AGENT, robots_check.USER_AGENT)

    def test_rules_follow_rfc_9309(self):
        rules = b"User-agent: *\nDisallow: /privat/\n\nUser-agent: WU-Lunch-Menu-Indexer\nDisallow: /karte.pdf\n"
        fetch = lambda url, timeout: (200, rules)
        robots_check.ensure_allowed("https://a.example/mittag", fetch)
        robots_check.ensure_allowed("https://a.example/privat/x", fetch)  # eigene Gruppe gilt statt "*"
        with self.assertRaises(robots_check.RobotsBlocked):
            robots_check.ensure_allowed("https://a.example/karte.pdf", fetch)
        with self.assertRaises(robots_check.RobotsBlocked):
            robots_check.ensure_allowed("https://b.example/", lambda url, timeout: (200, b"User-agent: *\nDisallow: /\n"))
        robots_check.ensure_allowed("https://c.example/", lambda url, timeout: (404, b""))
        with self.assertRaises(robots_check.RobotsBlocked):
            robots_check.ensure_allowed("https://d.example/", lambda url, timeout: (503, b""))

        def offline(url, timeout):
            raise OSError("offline")
        with self.assertRaises(robots_check.RobotsBlocked):
            robots_check.ensure_allowed("https://e.example/", offline)

    def test_blocked_wels_restaurant_is_listed_as_not_fetchable_without_old_dishes(self):
        now = datetime(2026, 11, 23, 9, 0, tzinfo=wels.TZ)

        def get(url):
            raise robots_check.RobotsBlocked("nicht abrufbar: robots.txt verbietet den Abruf (ox-wels.at)")

        previous = wels.build(None, date(2026, 11, 23), now, lambda url: (_ for _ in ()).throw(OSError("offline")))
        previous = json.loads(json.dumps(previous))
        for row in previous["restaurants"]:
            row["days"] = {day: [wels.dish("Alter Stand", 9.9)] for day in row["days"]}
        result = wels.build(previous, date(2026, 11, 23), now, get)
        for row in result["restaurants"]:
            self.assertEqual(row["import"]["state"], "error")
            self.assertIn("nicht abrufbar", row["import"]["message"])
            self.assertFalse(any(row["days"].values()), row["id"])


if __name__ == "__main__":
    unittest.main()
