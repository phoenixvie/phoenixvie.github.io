"""Regression 7./8.12.2026: Die Mensa-Wochenkarte KW50 wurde von jeder KI-Lesung
verworfen, weil das deutsche PDF die Donnerstagssuppe englisch druckt
("Creamy vegetable soup") und die Plausibilitätsprüfung nur deutsche Suppenwörter
kannte. Originaldaten: Text-Auszug des PDF und die damals verworfene KI-Antwort.
Kein Netzwerk, keine Modellkosten.
"""
import json
from datetime import date
from pathlib import Path
import unittest

import update_mensa_ai as mensa
import update_menus as menus

FIXTURES = Path(__file__).parent / 'fixtures'
MON = date(2026, 12, 7)
TEXT = (FIXTURES / 'mensa-2026-12-07.text.txt').read_text(encoding='utf-8')
ANSWER = json.loads((FIXTURES / 'mensa-2026-12-07.rejected-answer.json').read_text(encoding='utf-8'))


class EnglishSoupTest(unittest.TestCase):
    def test_english_soup_names_are_soups(self):
        for soup in ("Creamy vegetable soup", "Chicken broth", "Clam chowder", "Cream of mushroom"):
            self.assertTrue(menus.SOUP_WORD.search(soup), soup)
        for dish in ("tter Chicken", "Mango Chicken", "Spinat-Feta-Strudel"):
            self.assertFalse(menus.SOUP_WORD.search(dish), dish)

    def test_week_with_english_soup_passes_the_dish_checks(self):
        days = mensa.validate_menu(ANSWER['result'], TEXT, MON, ANSWER['source']['url'])
        soups = [r['name'] for r in days['2026-12-10'] if r['category'] == 'Tagessuppe']
        self.assertEqual(soups, ['Creamy vegetable soup'])
        # Feiertag am Dienstag: kein Tagesgericht, die anderen vier Tage vollständig.
        self.assertFalse(any(r['category'] == 'Meaty' for r in days['2026-12-08']))
        for day in ('2026-12-07', '2026-12-09', '2026-12-10', '2026-12-11'):
            self.assertTrue(any(r['category'] == 'Meaty' for r in days[day]), day)

    def test_a_non_soup_in_the_soup_row_is_still_rejected(self):
        result = json.loads(json.dumps(ANSWER['result']))
        row = next(i for i in result['items'] if i['date'] == '2026-12-10' and i['category'] == 'Tagessuppe')
        row['name'] = 'Mango Chicken'
        with self.assertRaisesRegex(ValueError, 'Tagessuppe nicht plausibel'):
            mensa.validate_menu(result, TEXT, MON, ANSWER['source']['url'])


if __name__ == '__main__':
    unittest.main()
