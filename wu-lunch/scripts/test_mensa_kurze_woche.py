"""Mensa in der Weihnachtswoche: Donnerstag und Freitag sind im PDF eine graue Fläche ohne Text.

Originaldaten vom 22.12.2026: das veröffentlichte PDF und die damals abgelehnte KI-Antwort. Kein Netzwerk, keine Kosten.
"""
import copy
import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import update_mensa_ai as mensa

FIXTURES = Path(__file__).parent / 'fixtures'
MON = date(2026, 12, 21)
RAW = (FIXTURES / 'mensa-2026-12-21.pdf').read_bytes()
ANSWER = json.loads((FIXTURES / 'mensa-2026-12-21.rejected-answer.json').read_text(encoding='utf-8'))
OPEN, CLOSED = ['2026-12-21', '2026-12-22', '2026-12-23'], ['2026-12-24', '2026-12-25']


def extract(result):
    with TemporaryDirectory() as tmp, patch.object(mensa, 'CANDIDATE', Path(tmp) / 'candidate.json'), \
         patch.object(mensa, 'RESULTS', Path(tmp) / 'results'), \
         patch.object(mensa.ai, 'call_model', side_effect=lambda *a, **k: (copy.deepcopy(result), {})):
        return mensa.extract_for_week(MON, None, 'modell', (RAW, mensa.independent_period(RAW, MON), ANSWER['source']))[0]


class ShortWeekTests(unittest.TestCase):
    def test_closed_days_are_measured_in_the_pdf(self):
        self.assertEqual(sorted(mensa.closed_days(RAW, MON)), CLOSED)
        for name in ('mensa-2026-11-16.pdf', 'mensa-2026-11-16-monday.pdf'):  # volle Wochen: nichts geschlossen
            self.assertEqual(mensa.closed_days((FIXTURES / name).read_bytes(), date(2026, 11, 16)), set(), name)

    def test_real_answer_of_the_week_is_accepted(self):
        days = extract(ANSWER['result'])
        self.assertEqual([len(days[day]) for day in OPEN], [9, 8, 8])
        self.assertEqual([days[day] for day in CLOSED], [[], []])
        for day in OPEN:  # Wochenangebot ohne Datum: an jedem geöffneten Tag genau einmal
            self.assertEqual([r['price'] for r in days[day] if r['category'] == 'Menüoption'], [7.6], day)
        self.assertIn(3.9, [r['price'] for r in days['2026-12-21']])  # Preis über zwei Zeilen

    def test_nothing_may_be_invented_for_a_closed_day(self):
        result = copy.deepcopy(ANSWER['result'])
        result['items'].append({**result['items'][9], 'date': '2026-12-24'})
        with self.assertRaisesRegex(ValueError, 'geschlossenen Tag'):
            extract(result)

    def test_a_missing_open_day_or_undated_daily_dish_is_still_rejected(self):
        result = copy.deepcopy(ANSWER['result'])
        result['items'] = [item for item in result['items'] if item['date'] != '2026-12-23']
        with self.assertRaises(ValueError):
            extract(result)
        result = copy.deepcopy(ANSWER['result'])
        next(item for item in result['items'] if item['category'] == 'Meaty')['date'] = None
        with self.assertRaisesRegex(ValueError, 'Tageszuordnung fehlt'):
            extract(result)

    def test_core_reader_no_longer_shows_footer_text_as_a_dish(self):
        core, _ = mensa.legacy.parse_mensa(RAW, MON)
        text = json.dumps(core, ensure_ascii=False)
        self.assertNotIn('VORBEHALTEN', text)
        self.assertNotIn('Stück €', text)
        monday = {row['category']: (row['name'], row['price']) for row in core['2026-12-21']}
        self.assertEqual(monday['Global & Grill'], ('American Hot Dog Toppings nach Wahl', 3.9))
        self.assertEqual([len(core[day]) for day in CLOSED], [0, 0])


if __name__ == '__main__':
    unittest.main()
