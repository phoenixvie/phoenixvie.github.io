"""Karma Food: gleiche Karte ergibt gleichen Prüf-Fingerabdruck, Urlaubshinweise sind keine Gerichte (22.12.2026)."""
from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import menu_sanity as sanity
import update_new_restaurants as new

MONDAY = date(2026, 12, 7)
PAGE = (Path(__file__).resolve().parent / "fixtures" / "karmafood-2026-12-07-feiertag.html").read_bytes()


class KarmaFingerprintTests(unittest.TestCase):
    def fetch(self, page, pdf=b"%PDF Karte", prices=(10.5, 11.5)):
        with patch.object(new.legacy, "safe_get", side_effect=[page, pdf]), \
             patch.object(new, "karma_pdf_prices", return_value=(*prices, "")), \
             patch.object(new, "validate_karma_pdf_matches"):
            days, digest, _ = new.fetch_karma(MONDAY)
        return digest, sanity.restaurant_digest({"id": "karmafood", "days": days}, MONDAY.isoformat())

    def test_changing_page_code_keeps_the_fingerprint(self):
        self.assertEqual(self.fetch(PAGE + b"<!-- token 1 -->"), self.fetch(PAGE + b"<!-- token 2 -->"))

    def test_changed_menu_price_or_pdf_needs_a_new_approval(self):
        base = self.fetch(PAGE)
        name = next(x["name"] for rows in new.parse_karma_html(PAGE, MONDAY)[0].values() for x in rows)
        changed = PAGE.replace(name.split()[0].encode(), b"Ersatz")
        self.assertNotEqual(changed, PAGE)
        self.assertNotEqual(self.fetch(changed), base)
        self.assertNotEqual(self.fetch(PAGE, pdf=b"%PDF neu"), base)
        self.assertNotEqual(self.fetch(PAGE, prices=(10.9, 11.5))[1], base[1])

    def test_holiday_notes_are_no_dishes(self):
        for note in ("Happy Holidays!", "Am 07. Jänner sind wieder wieder für euch da!", "Schöne Feiertage"):
            self.assertTrue(new.KARMA_CLOSED.search(note), note)
        for dish in ("Tofu Tikka Masala Veggie Curry", "Dal Tadka mit roten Linsen", "Feiertagsbraten mit Knödel"):
            self.assertFalse(new.KARMA_CLOSED.search(dish), dish)


if __name__ == "__main__":
    unittest.main()
