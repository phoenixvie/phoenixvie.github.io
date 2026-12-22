"""Import-Check 21.12.2026 (Wels, Weihnachtswoche).

Live-Seiten vom 21.12.2026 unter fixtures/wels/*-2026-12-21.txt (sichtbarer Text, wie html_text ihn liefert):
- OX und Im Turm: Am 24./25.12. steht statt eines Gerichts ein Gruß ("Wir wünschen Ihnen frohe Weihnachten!").
  Er stand in der App mit 13,90 € bzw. 13,40 € – ein Gruß ist ein Hinweis ohne Preis.
- La lina: Kopf "Mittagslunch 22.-25.Dezember" ohne Jahreszahl, Wochentage in normaler Schreibung, statt
  Gerichten "a la carte". Der Leser nahm den Block der Vorwoche und meldete "zeigt die Woche ab 2026-12-15".
"""
from datetime import date
from pathlib import Path
import unittest

import update_wels as wels

FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'wels'
WEEK = date(2026, 12, 21)
read = lambda name: (FIXTURES / name).read_text(encoding='utf-8')
pairs = lambda rows: [(row['name'], row['price']) for row in rows]


class ChristmasWeekTests(unittest.TestCase):
    def test_ox_greeting_is_a_notice_without_price(self):
        days = wels.check(wels.parse_ox(read('ox-2026-12-21.txt'), WEEK), WEEK)
        self.assertEqual(pairs(days['2026-12-24']), [('Wir wünschen Ihnen frohe Weihnachten!', None)])
        self.assertEqual(pairs(days['2026-12-25']), [('Wir wünschen Ihnen frohe Weihnachten!', None)])
        self.assertTrue(all(row['price'] == 13.9 for day in ('2026-12-21', '2026-12-22', '2026-12-23')
                            for row in days[day]))

    def test_imturm_greeting_and_closed_day_without_price(self):
        days = wels.check(wels.parse_imturm(read('imturm-2026-12-21.txt'), WEEK), WEEK)
        self.assertEqual(pairs(days['2026-12-24']),
                         [('Restaurant geschlossen.', None), ('Wir wünschen Frohe Weihnachten', None)])
        self.assertEqual(pairs(days['2026-12-25']), [('Restaurant geschlossen.', None)])
        # Das Weihnachtsbuffet am 23.12. ist ein echtes Angebot zum Brunch-Preis.
        self.assertEqual(pairs(days['2026-12-23'])[0], ('Weihnachtliches Spezialitätenbuffet', 13.4))

    def test_greeting_pattern_leaves_dishes_alone(self):
        for name in ('Weihnachtliches Spezialitätenbuffet', 'Weihnachtskarte', 'Festtagsbraten mit Knödel',
                     'Truthahn frisch tranchiert und vieles mehr...'):
            self.assertIsNone(wels.GREETING.search(name), name)

    def test_lalina_header_without_year_and_a_la_carte_days(self):
        days = wels.check(wels.parse_lalina(read('lalina-2026-12-21.txt'), WEEK), WEEK)
        self.assertEqual(sorted(days), ['2026-12-22', '2026-12-23', '2026-12-24', '2026-12-25'])
        self.assertEqual(pairs(days['2026-12-22']), [('a la carte', None)])
        self.assertEqual(pairs(days['2026-12-24']), [('geschlossen', None)])
        self.assertEqual(days['2026-12-25'][0].get('priceLabel'), ' ')

    def test_lalina_header_without_year_still_rejects_other_weeks(self):
        # Wochenbeleg bleibt streng: Die Karte 22.-25.12. gilt nicht für die Woche davor.
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_lalina(read('lalina-2026-12-21.txt'), date(2026, 12, 14))

    def test_lalina_header_without_year_across_new_year(self):
        text = 'Lunch\n€ 14,90\nMittagslunch 05.-08.Jänner\nMittagslunch\nDIENSTAG\nGulasch mit Knödel\n'
        if 'jänner' not in wels.MONTHS:
            text = text.replace('Jänner', 'Januar')
        days = wels.parse_lalina(text, date(2027, 1, 4))
        self.assertEqual(pairs(days['2027-01-05']), [('Gulasch mit Knödel', 14.9)])


if __name__ == '__main__':
    unittest.main()
