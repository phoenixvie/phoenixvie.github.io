"""Stichprobe 28.12.2026 (Woche mit Silvester und Neujahr), Welser Ausgabe.

- Sorry Mama: Die Karte galt nur 28.12.–31.12., stand aber auch am Feiertag 1.1. in der App.
- OX: „Silvester A la carte ab 11 Uhr und Silvestermenü“ und „Ab 16 Uhr geöffnet“ standen als Gerichte zu 13,90 €.
"""
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
import update_wels as wels

FIXTURES = Path(__file__).parent / "fixtures" / "wels"
WEEK = date(2026, 12, 28)


def page(period):
    return (f'<h2>Mittagskarte</h2><p>{period}</p><img src="https://www.sorrymama.at/wp-content/uploads/2026/12/'
            'Mittagskarte-28.12-31.12-724x1024.png">').encode("utf-8")


class ImportCheck20261228Tests(unittest.TestCase):
    def test_sorrymama_card_ends_with_the_last_day_named_on_the_page(self):
        text = (FIXTURES / "sorrymama-2026-12-07-ocr-1.txt").read_text(encoding="utf-8").replace("07.12", "28.12")
        original = wels.read_sorrymama
        for period, count in (("28.12 – 31.12", 4), ("28.12. – 01.01.", 5), ("28.12 – 31.11", 5)):
            with self.subTest(period), mock.patch.object(
                    wels, "read_sorrymama", lambda image, monday: original(image, monday, read=lambda *_: text)):
                days = wels.check(wels.fetch("sorrymama", "https://www.sorrymama.at/mittagskarte/", WEEK,
                                             get=lambda url: b"bild" if url.endswith(".png") else page(period)), WEEK)
                self.assertEqual(len(days), count)
                self.assertEqual("2027-01-01" in days, count == 5)

    def test_ox_opening_hours_are_notices_without_price(self):
        days = wels.check(wels.parse_ox((FIXTURES / "ox-2026-12-28.txt").read_text(encoding="utf-8"), WEEK), WEEK)
        self.assertEqual([[row["price"] for row in days[day]] for day in sorted(days)],
                         [[13.9, 13.9], [13.9, 13.9], [13.9, 13.9], [None], [None]])
        for day in ("2026-12-31", "2027-01-01"):
            self.assertEqual(days[day][0]["priceLabel"], " ")
            self.assertNotIn("€", str(days[day][0]))

    def test_dishes_are_not_mistaken_for_opening_hours(self):
        for name in ("Filet à la carte", "Uhrmacher-Schnitzel", "Geöffnete Ofenkartoffel mit Sauerrahm"):
            self.assertIsNone(wels.OPENING.search(name))


if __name__ == "__main__":
    unittest.main()
