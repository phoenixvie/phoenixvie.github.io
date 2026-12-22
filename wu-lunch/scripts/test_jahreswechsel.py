"""Woche 28.12.2026 – 1.1.2027: Die Jahreszahl im Kopf gehört zum Freitag, der Montag liegt im alten Jahr.

Die Karten sind aus echten Vorlagen umdatiert; geprüft wird nur die Datumsrechnung.
"""
import re
import unittest
from datetime import date
from pathlib import Path

import update_menus as menus
import update_topf_browser as topf
import update_wels as wels

FIX = Path(__file__).with_name('fixtures')
WEEK = date(2026, 12, 28)
DAYS = ['2026-12-28', '2026-12-29', '2026-12-30', '2026-12-31', '2027-01-01']


def umdatieren(text, alt, form):
    """Ersetzt die Tagesdaten der Vorlage (erst durch Marken, damit nichts doppelt ersetzt wird)."""
    neu = [(28, 12), (29, 12), (30, 12), (31, 12), (1, 1)]
    for i, tag in enumerate(alt):
        text = text.replace(tag, f'@@{i}@@')
    for i, (d, m) in enumerate(neu):
        text = text.replace(f'@@{i}@@', form.format(d=d, m=m))
    return text


class Jahreswechsel(unittest.TestCase):
    def test_lia_tabelle_mit_freitag_im_neuen_jahr(self):
        raw = (FIX / 'lia-2026-12-07-filialseite.html').read_text(encoding='utf-8')
        raw = umdatieren(raw, ['Montag, 7.12.', 'Dienstag, 8.12.', 'Mittwoch, 9.12.', 'Donnerstag, 10.12.', 'Freitag, 11.12.'], '{d}.{m}.')
        for tag, name in zip(('28.12.', '29.12.', '30.12.', '31.12.', '1.1.'), menus.WEEKDAYS):
            raw = raw.replace(tag, f'{name}, {tag}')
        days, _ = menus.parse_lia_week(raw.encode(), WEEK)
        self.assertEqual(list(days), DAYS)
        self.assertTrue(days['2027-01-01'], 'Freitag, 1.1. fehlt')
        with self.assertRaises(ValueError):  # Die Woche bleibt streng belegt.
            menus.parse_lia_week(raw.encode(), date(2027, 1, 4))

    def test_lia_textfassung_mit_freitag_im_neuen_jahr(self):
        raw = ('<main><h2>Tagesmenü Lia Coffee am WU Campus</h2><p>Hauptgericht € 10,00</p>'
               '<h3>Donnerstag, 31.12.</h3><p>Gebackene Hühnerbrust mit Reis</p>'
               '<h3>Freitag, 1.1.</h3><p>Gemüselasagne mit Tomatensauce</p></main>').encode()
        days, _ = menus.parse_lia_week(raw, WEEK)
        self.assertEqual([row['name'] for row in days['2027-01-01']], ['Gemüselasagne mit Tomatensauce'])

    def test_naschmarkt(self):
        text = (FIX / 'wels/naschmarkt-2026-11-17.txt').read_text(encoding='utf-8')
        text = text.replace('16.11.–20.11.2026', '28.12.–01.01.2027')
        text = umdatieren(text, ['16.11.', '17.11.', '18.11.', '19.11.', '20.11.'], '{d:02}.{m:02}.')
        self.assertEqual(sorted(wels.parse_naschmarkt(text, WEEK)), DAYS)
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_naschmarkt(text, date(2027, 1, 4))

    def test_hannibal(self):
        text = (FIX / 'wels/hannibal-2026-12-14.txt').read_text(encoding='utf-8')
        kopf = '14. Dezember bis 18. Dezember 2026'
        self.assertIn(kopf, text)
        neu = text.replace(kopf, '28. Dezember bis 1. Jänner 2027')
        self.assertIn('2026-12-28', wels.parse_hannibal(neu, WEEK))
        gleich = text.replace(kopf, '28. Dezember bis 31. Dezember 2026')
        self.assertIn('2026-12-28', wels.parse_hannibal(gleich, WEEK))
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_hannibal(text, WEEK)

    def test_topf_und_deckel(self):
        self.assertIsNone(topf.verify_week('28. Dezember – 1. Jänner 2027', WEEK))
        self.assertIsNone(topf.verify_week('4. Jänner – 8. Jänner 2027', date(2027, 1, 4)))
        with self.assertRaises(ValueError):
            topf.verify_week('28. Dezember – 31. Dezember 2027', WEEK)

    def test_uebrige_leser_konnten_es_schon(self):
        self.assertEqual(menus.period('28.12 bis 01.01.2027'), (WEEK, date(2027, 1, 1)))
        self.assertEqual(menus.period('28. Dez - 1. Jän 2027'), (WEEK, date(2027, 1, 1)))
        self.assertEqual(wels.near_date(1, 1, WEEK), date(2027, 1, 1))


if __name__ == '__main__':
    unittest.main()
