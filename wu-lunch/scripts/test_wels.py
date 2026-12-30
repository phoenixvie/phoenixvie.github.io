"""Wels-Ausgabe: Die Parser lesen die echten Seiten vom 17.11.2026 richtig und erfinden nichts.

Die Vorlagen unter fixtures/wels/ sind der sichtbare Text bzw. die Textpositionen
der Originalquellen dieses Tages.
"""
from datetime import date, datetime
from pathlib import Path
import json
import re
import unittest
from unittest import mock

import update_wels as wels
from live_daten import braucht_live_daten

FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'wels'
MONDAY = date(2026, 11, 16)
read = lambda name: (FIXTURES / name).read_text(encoding='utf-8')
names = lambda rows: [row['name'] for row in rows]


class ParserTests(unittest.TestCase):
    def test_naschmarkt_two_daily_dishes_plus_weekly_star(self):
        days = wels.check(wels.parse_naschmarkt(read('naschmarkt-2026-11-17.txt'), MONDAY), MONDAY)
        self.assertEqual(len(days), 5)
        tuesday = days['2026-11-17']
        self.assertEqual([(row['name'], row['price']) for row in tuesday[:2]], [
            ('Hirschragout mit Kroketten und Rotkraut', 15.9),
            ('Gefüllte Zucchini mit Mozzarella gratiniert auf Tomatenragout dazu Erdäpfel', 12.9)])
        self.assertEqual((tuesday[2]['name'], tuesday[2]['price'], tuesday[2]['description']),
                         ('Schupfnudeln „Süß-Sauer“ mit Asiagemüse', 12.9, 'Star der Woche'))
        self.assertFalse(any('Wahlweise' in name for rows in days.values() for name in names(rows)))

    def test_inshaas_prices_follow_the_tariff_only_for_the_usual_pattern(self):
        days = wels.check(wels.parse_inshaas(read('inshaas-2026-11-17.txt'), MONDAY), MONDAY)
        self.assertEqual([(row['name'], row['price']) for row in days['2026-11-20']], [
            ('Ofenkabeljau / Kürbisgemüse / Kartoffelpüree', 12.5),
            ('Geschmorte Melanzani / Kirschtomatenragout / Basilikum / Parmesan', 11.9),
            ('Eiernudelsalat / Tempura Gemüse / Sprossen', 11.5),
            ('Tagessuppe', 4.9)])
        # Vertauschte Reihenfolge: lieber kein Einzelpreis als ein falsch zugeordneter.
        swapped = read('inshaas-2026-11-17.txt').replace(
            'Ofenkabeljau / Kürbisgemüse / Kartoffelpüree\nGeschmorte Melanzani / Kirschtomatenragout / Basilikum / Parmesan',
            'Geschmorte Melanzani / Kirschtomatenragout / Basilikum / Parmesan\nOfenkabeljau / Kürbisgemüse / Kartoffelpüree')
        friday = wels.parse_inshaas(swapped, MONDAY)['2026-11-20']
        self.assertEqual([row['price'] for row in friday[:3]], [None, None, None])
        self.assertIn('Vegetarisch 11,90 €', friday[0]['description'])

    def test_linde_shows_last_week_so_nothing_is_taken_for_this_week(self):
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_linde(read('linde-2026-11-17.txt'), MONDAY)
        previous = date(2026, 11, 9)
        days = wels.check(wels.parse_linde(read('linde-2026-11-17.txt'), previous), previous)
        self.assertEqual(sorted(days), ['2026-11-10', '2026-11-11', '2026-11-12', '2026-11-13'])
        friday = days['2026-11-13'][0]   # die Seite lässt das Kürzel "Fr." weg
        self.assertEqual((friday['name'], friday['price'], friday['included_soup']),
                         ('Pochiertes Seehechtfilet auf Kürbis-Kartoffelgemüse mit Dillsauce', 14.8,
                          'Nudelsuppe oder Tagessuppe'))

    def test_linde_refuses_a_plan_whose_days_cannot_be_counted(self):
        broken = read('linde-2026-11-17.txt').replace('€ 14,80', '', 1)
        with self.assertRaises(ValueError):
            wels.parse_linde(broken, date(2026, 11, 9))

    def test_dokkhun_weekly_pdf_with_misspelled_weekday(self):
        days = wels.check(wels.parse_dokkhun(read('dokkhun-kw47.txt'), MONDAY), MONDAY)
        self.assertEqual(sorted(days), ['2026-11-17', '2026-11-18', '2026-11-19', '2026-11-20'])
        thursday = days['2026-11-19']    # in der Karte steht "Donnertag"
        self.assertEqual([row['price'] for row in thursday], [14.5, 14.5])
        self.assertTrue(thursday[0]['name'].startswith('Spagetti Med Mamuang Gai'))
        self.assertEqual(thursday[0]['included_starter'], 'Gemischter Salat')
        self.assertEqual(thursday[0]['description'], 'Nur Hauptspeise: 1,00 € günstiger')
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_dokkhun(read('dokkhun-kw47.txt'), date(2026, 11, 23))

    def test_billa_poster_is_read_by_position_for_the_right_week(self):
        pages = json.loads(read('billa-kw47-48.json'))
        days = wels.check(wels.parse_billa(pages, MONDAY), MONDAY)
        self.assertEqual([(row['name'], row['price']) for row in days['2026-11-17']], [
            ('Gnocchi in Blattspinatrahmsauce dazu Kirschtomaten & frischer Parmesan', 8.4),
            ('Gefüllte Zucchini mit Faschiertem & Käse überbacken, dazu Petersilerdäpfel', 9.9)])
        self.assertEqual(days['2026-11-18'][1]['name'], 'Gebackenes Schnitzel vom Schwein, mit Reis')
        self.assertIn('Gericht kann je Filiale abweichen', days['2026-11-18'][1]['description'])
        self.assertEqual(days['2026-11-16'][0]['description'], 'Mit Suppe oder Dessert')
        following = wels.parse_billa(pages, date(2026, 11, 23))
        self.assertEqual(names(following['2026-11-27']), ['Kürbisstrudel mit Salatbouquet & Knoblauch-Rahm-Dip',
                                                          'Seelachs gebacken mit Erdäpfel-Vogerlsalat'])
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_billa(pages, date(2026, 11, 30))

    def test_billa_holiday_notice_across_the_row_is_shown_without_price(self):
        # KW 50/2026: Am 8.12. (Feiertag) stand quer über die Zeile nur ein Hinweis statt zweier Menüs.
        monday = date(2026, 12, 7)
        pages = json.loads(read('billa-kw50-51.json'))
        days = wels.check(wels.parse_billa(pages, monday), monday)
        self.assertEqual(len(days), 5)
        holiday = days['2026-12-08']
        self.assertEqual(len(holiday), 1)
        self.assertEqual(holiday[0]['name'], 'Wir wünschen Ihnen einen erholsamen Feiertag!')
        self.assertIsNone(holiday[0]['price'])
        self.assertEqual([(row['name'], row['price']) for row in days['2026-12-07']], [
            ('Gebackener Emmentaler mit Preiselbeeren & Salatbouquet', 8.4),
            ('Huhn süß-sauer in fruchtig-pikanter Sauce, auf Basmatireis, in der Bowl serviert', 9.9)])
        self.assertEqual(names(days['2026-12-11']), ['Holzhacker Schupfnudeln mit würzigem Speck & Krautsalat',
                                                     'Gebratenes Fischfilet mit Petersilerdäpfeln & Kräutersauce'])
        following = wels.check(wels.parse_billa(pages, date(2026, 12, 14)), date(2026, 12, 14))
        self.assertEqual(all(len(rows) == 2 for rows in following.values()), True)

    def test_billa_row_with_a_single_dish_is_still_an_error(self):
        monday = date(2026, 12, 7)
        page = json.loads(read('billa-kw50-51.json'))[0]
        page['blocks'] = [block for block in page['blocks'] if 'Feiertag' not in block[4] and 'Matrosen' not in block[4]
                          and not block[4].startswith('vom österreichischen')]
        with self.assertRaisesRegex(ValueError, 'nicht genau zwei'):
            wels.parse_billa_page(page, monday)

    def test_menu_links_are_found_on_the_real_pages(self):
        links = read('links.html').encode('utf-8')
        self.assertTrue(wels.find_dokkhun_pdf(links, 'https://dok-khun.metro.biz/').endswith('/Menu-KW-47.pdf'))
        self.assertIn('Mittagsmenue_KW_47_48', wels.find_billa_pdf(links.split(b'<div id="billa">')[1], 'https://www.billa.at/'))
        with self.assertRaises(wels.NotThisWeek):
            wels.find_dokkhun_pdf(b'<a href="/Abendkarte.pdf">Abendkarte</a>', 'https://dok-khun.metro.biz/')


class SecondListTests(unittest.TestCase):
    """Zweite Liste des Betreibers (17.11.2026): neun weitere Restaurants."""

    def test_no_restaurant_twice_and_list_is_alphabetical(self):
        ids = [row['id'] for row in wels.RESTAURANTS]
        labels = [row['name'] for row in wels.RESTAURANTS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(labels), len(set(labels)))
        self.assertEqual(len(ids), 10)  # 14 Lokale, vier bis zur Zustimmung pausiert (PAUSED)
        self.assertEqual({row['id'] for row in wels.PAUSED}, {'billa', 'naschmarkt', 'linde', 'denns'})
        self.assertFalse(set(ids) & {row['id'] for row in wels.PAUSED})
        self.assertEqual(labels, sorted(labels, key=lambda name: name.replace("'", '').casefold()))

    def test_imturm_one_price_covers_soup_main_salad_and_dessert(self):
        days = wels.check(wels.parse_imturm(read('imturm-2026-11-17.txt'), MONDAY), MONDAY)
        tuesday = days['2026-11-17']
        self.assertEqual(names(tuesday), ['Paprikahenderl / Gemüsevariation / Butterreis', 'Fleckerlspeis',
                                          'Kürbisknödel / Nussbutter'])
        self.assertEqual({(row['price'], row['included_soup'], row['description']) for row in tuesday},
                         {(13.4, 'Kartoffelcremesuppe', 'Mit Salatbuffet und Dessert')})
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_imturm(read('imturm-2026-11-17.txt'), date(2026, 11, 23))

    def test_hannibal_tariff_prices_and_friday_burgers(self):
        days = wels.check(wels.parse_hannibal(read('hannibal-2026-11-17.txt'), MONDAY), MONDAY)
        self.assertEqual([(row['name'], row['price']) for row in days['2026-11-17']], [
            ('Geschmorter Rindsbraten | Butterspätzle | Ofengemüse', 12.0), ('Polentaknödel | Peperonata', 11.5)])
        self.assertEqual([row['price'] for row in days['2026-11-20']], [13.9, 13.9])
        self.assertFalse(any('Lammrücken' in name for rows in days.values() for name in names(rows)))  # Abendkarte
        swapped = read('hannibal-2026-11-17.txt').replace(
            'Geschmorter Rindsbraten | Butterspätzle | Ofengemüse\noder\nPolentaknödel | Peperonata',
            'Polentaknödel | Peperonata\noder\nGeschmorter Rindsbraten | Butterspätzle | Ofengemüse')
        unsure = wels.parse_hannibal(swapped, MONDAY)['2026-11-17']
        self.assertEqual([row['price'] for row in unsure], [None, None])
        self.assertIn('Fleischgericht 12,00 €', unsure[0]['description'])

    def test_lalina_takes_only_the_newest_lunch_block(self):
        days = wels.check(wels.parse_lalina(read('lalina-2026-11-17.txt'), MONDAY), MONDAY)
        self.assertEqual(sorted(days), ['2026-11-17', '2026-11-18', '2026-11-19', '2026-11-20'])
        self.assertEqual([(row['name'], row['price']) for row in days['2026-11-20']], [
            ('Hühnerkeule mit Kartoffeln – Zimtwaffeln', 14.9),
            ('Gefüllte Palatschinken in Tomatensauce dazu Kartoffeln', 14.9)])
        self.assertFalse(any('Emmentaler-Burger' in name for rows in days.values() for name in names(rows)))  # Vorwoche

    def test_ox_card_without_date_is_read_once_although_the_page_repeats_it(self):
        days = wels.check(wels.parse_ox(read('ox-2026-11-17.txt'), MONDAY), MONDAY)
        self.assertEqual(sorted(days), ['2026-11-16', '2026-11-17', '2026-11-18', '2026-11-19'])
        self.assertEqual([(row['name'], row['price'], row['included_starter']) for row in days['2026-11-18']], [
            ('Cheeseburger | Wedges', 12.9, 'Tagessuppe oder Salat'),
            ('Gemüsereis | Eis | Soja | Ingwer', 12.9, 'Tagessuppe oder Salat')])

    def test_dokkhun_period_without_year_week_starting_on_tuesday_and_dessert(self):
        # KW 48/2026: "(24. November – 27. November)" ohne Jahreszahl – die Karte fiel deshalb ganz aus.
        week = date(2026, 11, 23)
        days = wels.check(wels.parse_dokkhun(read('dokkhun-kw48.txt'), week), week)
        self.assertEqual(sorted(days), ['2026-11-24', '2026-11-25', '2026-11-26', '2026-11-27'])
        self.assertEqual([(row['name'][:22], row['price']) for row in days['2026-11-24']],
                         [('Gai Pad Kratherm (gebr', 14.5), ('Bla Pad Künchai (Buntb', 15.5)])
        thursday = days['2026-11-26']
        self.assertTrue(all('Schoko-Kirschkuchen' in row['description'] and 'Kirschkuchen' not in row['name'] for row in thursday))
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_dokkhun(read('dokkhun-kw48.txt'), date(2026, 11, 30))

    def test_dokkhun_without_any_period_uses_the_calendar_week_of_the_file_name(self):
        week = date(2026, 11, 23)
        text = read('dokkhun-kw48.txt').replace('(24. November – 27. November)', '')
        self.assertEqual(wels.dokkhun_week('https://cdn.website.dish.co/media/10/2c/10307750/Menu-KW-48.pdf'), 48)
        self.assertEqual(len(wels.parse_dokkhun(text, week, 48)), 4)
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_dokkhun(text, week, 47)
        with self.assertRaisesRegex(ValueError, 'Zeitraum'):
            wels.parse_dokkhun(text, week)

    def test_period_without_year_and_across_new_year(self):
        self.assertEqual(wels.period_of('24. November – 27. November', date(2026, 11, 23)), (date(2026, 11, 24), date(2026, 11, 27)))
        self.assertEqual(wels.period_of('28. Dezember – 3. Jänner', date(2026, 12, 28)), (date(2026, 12, 28), date(2027, 1, 3)))
        self.assertEqual(wels.period_of('28. Dezember – 3. Jänner 2027', date(2026, 12, 28)), (date(2026, 12, 28), date(2027, 1, 3)))
        self.assertIsNone(wels.period_of('Montag – Freitag von 11:30 bis 14:00 Uhr', date(2026, 11, 23)))
        self.assertEqual(wels.period_of('24. Nov. – 27. Nov.', date(2026, 11, 23)), (date(2026, 11, 24), date(2026, 11, 27)))
        self.assertEqual(wels.long_date('4. Jänner 2027'), date(2027, 1, 4))

    def test_ox_dated_card_with_one_price_in_the_head(self):
        # Seit KW 48/2026: Zeitraum und "ab € 13,90" im Kopf, kein Preis mehr je Tag – vorher "keine Tage erkannt".
        week = date(2026, 11, 23)
        days = wels.check(wels.parse_ox(read('ox-2026-11-23.txt'), week), week)
        # Donnerstag: "OMÁS Karottenschnitte" ist die Nachspeise zum Cordon Bleu, kein eigenes Gericht (seit 3.12.2026).
        self.assertEqual([len(days[day]) for day in sorted(days)], [2, 2, 2, 1, 1])
        self.assertEqual([(row['name'], row['included_starter'], row['included_dessert']) for row in days['2026-11-26']],
                         [('Cordon Bleu vom Hühnerfilet mit Reis und Kartoffeln', 'Broccolicremesuppe', 'OMÁS Karottenschnitte')])
        self.assertEqual([(row['name'], row['price'], row['included_starter'], row['description']) for row in days['2026-11-27']],
                         [('Gegrilltes Lachsfilet auf Tomaten-Basilikum-Risotto', 13.9, 'Klare Rindsuppe mit Profiteroles', 'Mittagsmenü ab € 13,90')])
        self.assertFalse(any('Steaks' in row['name'] or row['name'] == 'OX' for rows in days.values() for row in rows))
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_ox(read('ox-2026-11-23.txt'), date(2026, 11, 30))

    def test_ox_soup_without_the_word_suppe_and_a_dessert_do_not_end_the_card(self):
        # KW 49/2026 (3.12.): Donnerstag "Minestrone" + Hauptspeise + "Marmorkuchen" zu € 14,90. Der Leser hielt
        # "Minestrone" für das Ende der Karte; Donnerstag und Freitag fehlten, ohne dass eine Störung gemeldet wurde.
        week = date(2026, 11, 30)
        days = wels.check(wels.parse_ox(read('ox-2026-12-03.txt'), week), week)
        self.assertEqual(sorted(days), ['2026-11-30', '2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04'])
        self.assertEqual([(row['name'], row['price'], row['included_starter'], row.get('included_dessert')) for row in days['2026-12-03']],
                         [('Grillteller mit Pommes frites und Gemüse', 14.9, 'Minestrone', 'Marmorkuchen')])
        self.assertEqual([(row['name'], row['price'], row['included_starter']) for row in days['2026-12-04']], [
            ('Backfisch mit Erdäpfelsalat', 13.9, 'Klare Rindsuppe mit Nudeln'),
            ('Gegrillte Truthahnbrust auf marinierte Blattsalate', 13.9, 'Klare Rindsuppe mit Nudeln')])
        self.assertEqual(names(days['2026-12-01']), ['Burgerbuffet mit Wedges', 'Penne Cabonara'])
        self.assertFalse(any(row['name'] in ('OX', 'Steaks & Grill') for rows in days.values() for row in rows))

    def test_ox_never_drops_later_days_silently(self):
        # Eine unlesbare Zeile mitten in der Woche ist ein Lesefehler (Ersatzleser + Störungsmeldung), kein Kartenende.
        week = date(2026, 11, 30)
        broken = read('ox-2026-12-03.txt').replace('Grillteller mit Pommes frites und Gemüse\nMarmorkuchen\n€ 14,90',
                                                   'Grill\nMarmorkuchen')
        self.assertNotEqual(broken, read('ox-2026-12-03.txt'))
        with self.assertRaisesRegex(ValueError, 'Donnerstag nicht lesbar'):
            wels.parse_ox(broken, week)

    def test_inshaas_fish_named_welsfilet_gets_the_fish_price(self):
        # 3.12.2026: Freitag "Gebackenes Welsfilet" wurde nicht als Fisch erkannt – alle drei Freitagspreise fehlten.
        week = date(2026, 11, 30)
        days = wels.check(wels.parse_inshaas(read('inshaas-2026-12-03.txt'), week), week)
        self.assertEqual([(row['name'].split(' / ')[0], row['price']) for row in days['2026-12-04']], [
            ('Gebackenes Welsfilet', 12.5), ('Pasta Arrabbiata', 11.9), ('Mediterraner Nudelsalat', 11.5), ('Tagessuppe', 4.9)])

    def test_fallback_reader_reads_dated_cards_of_any_layout_and_refuses_without_week_proof(self):
        # Maßstab: die echten Seiten vom 17.11. und 23.11.2026, gelesen ohne Wissen über das jeweilige Lokal.
        week47, week48 = date(2026, 11, 16), date(2026, 11, 23)
        ox = wels.check(wels.generic_week(read('ox-2026-11-23.txt'), week48), week48)
        self.assertEqual([names(ox[day]) for day in sorted(ox)][-1],
                         ['Klare Rindsuppe mit Profiteroles', 'Gegrilltes Lachsfilet auf Tomaten-Basilikum-Risotto'])
        self.assertEqual(len(ox), 5)
        market = wels.generic_week(read('naschmarkt-2026-11-17.txt'), week47)
        self.assertEqual([(row['name'], row['price']) for row in market['2026-11-17']], [
            ('Hirschragout mit Kroketten und Rotkraut', 15.9),
            ('Gefüllte Zucchini mit Mozzarella gratiniert auf Tomatenragout dazu Erdäpfel', 12.9)])
        thai = wels.generic_week(read('dokkhun-kw48.txt'), week48)
        self.assertEqual([(row['name'][:16], row['price']) for row in thai['2026-11-24']],
                         [('Gemischter Salat', None), ('Gai Pad Kratherm', 14.5), ('Bla Pad Künchai ', 15.5)])
        self.assertTrue(thai['2026-11-24'][1]['name'].endswith('Knoblauchsauce, Gemüse, Reis)'))  # umbrochene Zeile
        self.assertEqual([(row['name'][:20], row['price']) for row in thai['2026-11-26']][:2],
                         [('Pad Krapao Pak Ruam ', 15.5), ('Kauw Pad Kiaw Wan Ga', 14.5)])   # Preis vor dem Gericht
        linde = wels.generic_week(read('linde-2026-11-17.txt'), date(2026, 11, 9))
        self.assertEqual((linde['2026-11-10'][1]['name'], linde['2026-11-10'][1]['price']),
                         ('Surbraten vom Schopf mit Kartoffeln und Krautsalat', 14.8))
        self.assertEqual(len(wels.generic_week(read('dokkhun-kw47.txt'), week47)), 4)        # "Donnertag"
        everything = [name for text, week in ((read('ox-2026-11-23.txt'), week48), (read('imturm-2026-11-17.txt'), week47),
                                              (read('inshaas-2026-11-17.txt'), week47), (read('hannibal-2026-11-17.txt'), week47))
                      for rows in wels.generic_week(text, week).values() for name in names(rows)]
        self.assertFalse([name for name in everything if re.search(r'@|Uhr|reserv|©|Steaks & Grill|Öffnungs', name, re.I)])
        # Ohne Datum oder Zeitraum wird nichts gezeigt; eine andere Woche wird als solche erkannt.
        with self.assertRaisesRegex(ValueError, 'kein Beleg'):
            wels.generic_week(read('ox-2026-11-17.txt'), week47)
        with self.assertRaises(wels.NotThisWeek):
            wels.generic_week(read('ox-2026-11-23.txt'), date(2026, 11, 30))
        with self.assertRaises(wels.NotThisWeek):
            wels.generic_week(read('naschmarkt-2026-11-17.txt'), week48)
        with self.assertRaises(ValueError):
            wels.generic_week(read('huber-2026-11-17.txt'), week47)

    def test_fallback_reader_puts_dish_before_heading_to_the_day_behind_it_only_when_unambiguous(self):
        # Leseübung 7.12.2026: Gericht, MONTAG, Gericht, DIENSTAG, … – drei Wochen lang um einen Tag verschoben gelesen.
        week = date(2026, 12, 7)
        before = ("Wochenmenü (07.12-11.12.26)\nAlle Menüs inkl. Salat\nPenne mit Tomaten und Speck\nMONTAG\n"
                  "Schweinesteak mit Polenta\nDIENSTAG\nRUHETAG\nMITTWOCH\nGnocchi mit Gorgonzola\nDONNERSTAG\n"
                  "Lachs mit Reis und Gemüse\nFREITAG\nZUR SPEISEKARTE\n")
        days = wels.generic_week(before, week)
        self.assertEqual(names(days['2026-12-07']), ['Penne mit Tomaten und Speck'])
        self.assertEqual(names(days['2026-12-08']), ['Schweinesteak mit Polenta'])
        self.assertNotIn('2026-12-09', days)   # Ruhetag
        self.assertEqual(names(days['2026-12-11']), ['Lachs mit Reis und Gemüse'])
        # Steht auch hinter dem letzten Tag ein Gericht, ist es die übliche Form: Gericht unter der Überschrift.
        after = before.replace("ZUR SPEISEKARTE", "Fischfilet mit Erdäpfeln")
        days = wels.generic_week(after, week)
        self.assertEqual(names(days['2026-12-07']), ['Schweinesteak mit Polenta'])
        self.assertEqual(names(days['2026-12-11']), ['Fischfilet mit Erdäpfeln'])

    def test_fallback_reader_reads_two_columns_that_alternate_day_by_day(self):
        # Leseübung 16.12.2026: zweispaltiges PDF, Menü 1 / Menü 2 je Tag abwechselnd, Do/Fr der zweiten Spalte zuletzt.
        week = date(2026, 12, 14)
        card = ("WOCHENMENÜ KW 51\nMontag\nRindsuppe mit Frittaten\nMontag\nKnödel mit Ei und\nBlattsalat\n"
                "Dienstag\nSchweinskotelett mit Pilzsauce\nDienstag\nPasta mit Gemüse\nMittwoch\nHirschravioli mit Rotkraut\n"
                "Mittwoch\nLinsenlasagne mit Salat\nDonnerstag\nFaschierte Laibchen mit Püree\nFreitag\nZanderfilet auf\n"
                "Gemüserisotto\nDonnerstag\nSpinatravioli mit Bergkäse\nFreitag\nKartoffelrösti mit Schafkäse\n")
        days = wels.generic_week(card, week)
        self.assertEqual(names(days['2026-12-14']), ['Rindsuppe mit Frittaten', 'Knödel mit Ei und Blattsalat'])
        self.assertEqual(names(days['2026-12-17']), ['Faschierte Laibchen mit Püree', 'Spinatravioli mit Bergkäse'])
        self.assertEqual(names(days['2026-12-18']), ['Zanderfilet auf Gemüserisotto', 'Kartoffelrösti mit Schafkäse'])
        # Ein einzelnes doppeltes "Mo" (Öffnungszeiten über der Karte) bleibt eine eigene Folge; der Wochenbeleg muss
        # weiter direkt über den Tagen stehen.
        hours = "Mo. - Sa. 11 - 23 Uhr\n" + "\n".join(f"Zeile {n}" for n in range(14)) + "\n"
        single = hours + card.replace("WOCHENMENÜ KW 51\n", "WOCHENMENÜ KW 50\n")
        with self.assertRaises(wels.NotThisWeek):
            wels.generic_week(single, week)

    def test_fallback_reader_counts_days_the_card_itself_calls_closed(self):
        # Leseübung 23.12.2026: Weihnachtswoche, nur ein oder zwei Tage mit Gerichten, der Rest "Ruhetag"/"Geschlossen".
        week = date(2026, 12, 21)
        card = ("Mittagsmenü vom 21.12.2026 bis 25.12.2026\nMontag\nSuppe | Fleckerlspeise mit Haschee | ab 15:00 Uhr geschlossen!\n"
                "Dienstag\nRuhetag\nMittwoch\nRuhetag\nDonnerstag\nGeschlossen | Frohe Weihnachten!\n"
                "Freitag\nGeöffnet von 11 Uhr bis 16 Uhr\nImpressum\n")
        days = wels.generic_week(card, week)
        self.assertEqual(names(days['2026-12-21']), ['Suppe | Fleckerlspeise mit Haschee'])
        self.assertNotIn('2026-12-22', days)
        # Der Wochenbeleg bleibt nötig, und eine andere Woche bleibt eine andere Woche.
        with self.assertRaises(wels.NotThisWeek):
            wels.generic_week(card, date(2026, 12, 14))
        with self.assertRaises(ValueError):
            wels.generic_week(card.replace("Mittagsmenü vom 21.12.2026 bis 25.12.2026", "Mittagsmenü"), week)
        # Leere Tage ohne Erklärung zählen nicht mit.
        with self.assertRaises(ValueError):
            wels.generic_week(card.replace("Ruhetag", "–"), week)
        # Öffnungszeiten neben einem Urlaubszeitraum: hinter dem letzten Tag beginnt der Seitentext, das ist keine Karte.
        hours = ("Urlaub 21.12. bis 25.12.2026\nMontag\ngeschlossen\nDienstag\ngeschlossen\nMittwoch\ngeschlossen\n"
                 "Donnerstag\n11:00 - 22:00\nFreitag\n11:00 - 22:00\nWir kochen mit Liebe und Sorgfalt\n")
        with self.assertRaises(ValueError):
            wels.generic_week(hours, week)

    def test_fallback_reader_accepts_one_differing_heading_when_dishes_are_named_twice(self):
        # Leseübung 23.12.2026: jedes Gericht vor und unter seinem Tag, nur am Freitag steht ein anderer Hinweis.
        week = date(2026, 12, 21)
        card = ("Menüplan für KW 52\nSchnitzel mit Petersilerdäpfeln\nMontag\nSchnitzel mit Petersilerdäpfeln\n"
                "Ragout mit Serviettenknödel\nDienstag\nRagout mit Serviettenknödel\nGrillteller mit Pommes\n"
                "Mittwoch\nGrillteller mit Pommes\nFrohe Weihnachten\nDonnerstag\nGeschlossen\nFrohe Weihnachten\n"
                "Freitag\nAb 28. Dezember geöffnet\n")
        days = wels.generic_week(card, week)
        self.assertEqual(names(days['2026-12-21']), ['Schnitzel mit Petersilerdäpfeln'])
        self.assertEqual(names(days['2026-12-22']), ['Ragout mit Serviettenknödel'])
        self.assertEqual(names(days['2026-12-23']), ['Grillteller mit Pommes'])
        # Gleiche Beilage an jedem Tag ist keine Wiederholung: Vor dem ersten Tag steht sie nicht.
        side = ("Menü KW 52\nMontag\nGulasch mit Nockerl\nGrüner Salat\nDienstag\nFischfilet mit Reis\nGrüner Salat\n"
                "Mittwoch\nLinsen mit Knödel\nGrüner Salat\nDonnerstag\nHuhn mit Curry\nGrüner Salat\n")
        self.assertEqual(names(wels.generic_week(side, week)['2026-12-21']), ['Gulasch mit Nockerl', 'Grüner Salat'])

    def test_fallback_reader_keeps_a_one_word_dish_name_with_its_description(self):
        # Leseübung 23.12.2026: "Mixspieß" fiel weg, die Beschreibung hing an der Suppe darüber.
        week = date(2026, 12, 21)
        card = ("21.12. - 23.12.2026\nMontag\nZwiebel Suppe\nMixspieß\ngegrilltes Fleisch mit Pommes\n"
                "Dienstag\nFritatten Suppe\nKebab-Teller\nvom Huhn mit Reis\nMittwoch\nGemüse-Erdäpfelgröstel\n"
                "Donnerstag\nChristtag\n")
        days = wels.check(wels.generic_week(card, week), week)
        self.assertEqual(names(days['2026-12-21']), ['Zwiebel Suppe', 'Mixspieß gegrilltes Fleisch mit Pommes'])
        self.assertEqual(names(days['2026-12-22']), ['Fritatten Suppe', 'Kebab-Teller vom Huhn mit Reis'])
        self.assertEqual(names(days['2026-12-23']), ['Gemüse-Erdäpfelgröstel'])

    def test_fallback_reader_joins_a_price_split_over_two_lines(self):
        # Leseübung 30.12.2026: "€" und "28.90" standen in zwei Zeilen, der Preis fehlte.
        week = date(2026, 12, 28)
        card = ("WOCHE KW 53\nMontag\nPasta mit Thunfisch € 19.90\nDienstag\nKalbsgulasch mit Nockerln\n€\n28.90\n"
                "Mittwoch\nHuhn mit Erbsenreis\n€\nund ein Gruß\nDonnerstag\nSugo mit Bandnudeln\n22 Sorten Eis\n")
        days = wels.generic_week(card, week)
        self.assertEqual([days[f"2026-12-{day}"][0]["price"] for day in (28, 29, 30, 31)], [19.9, 28.9, None, None])

    def test_fallback_reader_does_not_take_opening_days_for_a_dish(self):
        # Leseübung 30.12.2026: "Wir haben ab 4. Jänner" / "GEÖFFNET" stand als Gericht am Freitag.
        week = date(2026, 12, 28)
        card = ("Menüplan für KW 53\nMontag\nWürstel mit Pommes\nDienstag\nSchnitzel mit Erbsenreis\nMittwoch\n"
                "Käsespätzle mit Salat\nDonnerstag\nWir haben am 4., 5. und 6. Jänner GEÖFFNET\nFreitag\n"
                "Wir haben ab 4. Jänner\nGEÖFFNET\n")
        self.assertEqual(sorted(wels.generic_week(card, week)), ["2026-12-28", "2026-12-29", "2026-12-30"])
        # Ein Urlaubshinweis bleibt dagegen als Hinweis stehen.
        holiday = card.replace("Wir haben am 4., 5. und 6. Jänner GEÖFFNET", "Wir sind bis 4. Jänner auf Urlaub")
        self.assertEqual(names(wels.generic_week(holiday, week)["2026-12-31"]), ["Wir sind bis 4. Jänner auf Urlaub"])
        self.assertFalse(wels.OPENING_DAYS.search("Wir haben heute Schnitzel mit Salat"))

    def test_fallback_steps_in_when_the_own_reader_fails_and_never_replaces_a_good_state(self):
        now = datetime(2026, 11, 23, 9, 0, tzinfo=wels.TZ)
        page = ('<html><body><h1>Mittagsmenü</h1><p>23. November – 27. November 2026</p>'
                + ''.join(f'<h3>{day}</h3><p>Tagessuppe</p><p>Gericht {index} mit Beilage</p>' for index, day in enumerate(wels.DAY_NAMES))
                + '<p>OX</p></body></html>').encode()

        def get(url):
            if 'ox-wels' in url:
                return page
            raise OSError('offline')

        original = wels.parse_ox
        try:
            wels.parse_ox = lambda text, monday: (_ for _ in ()).throw(ValueError('OX: neue Form'))
            result = wels.build(None, date(2026, 11, 23), now, get)
            ox = next(row for row in result['restaurants'] if row['id'] == 'ox')
            self.assertEqual((ox['import']['state'], ox['import']['message']), ('fallback', 'ValueError: OX: neue Form'))
            self.assertEqual(names(ox['days']['2026-11-25']), ['Tagessuppe', 'Gericht 2 mit Beilage'])
            # Ein guter Stand derselben Woche bleibt stehen – der Ersatzleser überschreibt ihn nicht.
            good = json.loads(json.dumps(result))
            for row in good['restaurants']:
                if row['id'] == 'ox':
                    row['days'] = {day: [wels.dish('Vom eigenen Leser', 12.9)] for day in row['days']}
                    row['import'] = {'state': 'ok', 'message': ''}
            again = wels.build(good, date(2026, 11, 23), now, get)
            ox = next(row for row in again['restaurants'] if row['id'] == 'ox')
            self.assertEqual((ox['import']['state'], names(ox['days']['2026-11-25'])), ('error', ['Vom eigenen Leser']))
        finally:
            wels.parse_ox = original

    def test_closed_notice_is_shown_without_a_price(self):
        days = wels.check({'2026-11-23': [wels.dish('Restaurant geschlossen.', 13.4)],
                           '2026-11-24': [wels.dish('Schweinebraten / Kartoffeln / Kraut', 13.4)]}, date(2026, 11, 23))
        self.assertEqual((days['2026-11-23'][0]['price'], days['2026-11-23'][0]['priceLabel']), (None, ' '))
        self.assertEqual(days['2026-11-24'][0]['price'], 13.4)

    def test_imturm_closed_party_day_is_a_notice_without_price(self):
        # Live-Seite 14.12.2026: Mittwoch "€ 13,40 / Restaurant geschlossen. / Geschlossene Gesellschaft."
        week = date(2026, 12, 14)
        days = wels.check(wels.parse_imturm(read('imturm-2026-12-14.txt'), week), week)
        self.assertEqual([(row['name'], row['price']) for row in days['2026-12-16']],
                         [('Restaurant geschlossen.', None), ('Geschlossene Gesellschaft.', None)])
        self.assertEqual([row['price'] for row in days['2026-12-17']], [13.4, 13.4, 13.4])

    def test_celery_schnitzel_is_vegetarian_for_tariff_prices(self):
        # Live-Seiten 14.12.2026: "Sellerieschnitzel" galt wegen "schnitzel" als Fleisch, der Tag blieb ohne Preise.
        week = date(2026, 12, 14)
        hannibal = wels.check(wels.parse_hannibal(read('hannibal-2026-12-14.txt'), week), week)
        self.assertEqual([row['price'] for row in hannibal['2026-12-15']], [12.0, 11.5])
        inshaas = wels.check(wels.parse_inshaas(read('inshaas-2026-12-14.txt'), week), week)
        self.assertEqual([row['price'] for row in inshaas['2026-12-18']], [12.5, 11.9, 11.5, 4.9])
        self.assertTrue(wels.meat_or_fish('Hühnerschnitzel mit Reis'))
        self.assertTrue(wels.meat_or_fish('Wiener Schnitzel vom Freilandhuhn'))
        self.assertFalse(wels.meat_or_fish('Knuspriges Sellerieschnitzel / Sauce Tatare'))

    def test_ai_reader_keeps_only_what_stands_word_for_word_in_the_card(self):
        week = date(2026, 11, 23)
        card = ("Unsere Mittagsteller\nKW 48 / 23.11. - 27.11.\nZu Wochenbeginn: Krautfleckerl mit\nSpeck 11,90\n"
                "Dann: Gebackener Karpfen mit Erdäpfelsalat 14,50\nMitte der Woche: Linsen mit Knödel\n")
        good = {"week_evidence": "KW 48 / 23.11. - 27.11.", "days": [
            {"date": "2026-11-23", "dishes": [{"name": "Krautfleckerl mit Speck", "price": 11.9}]},
            {"date": "2026-11-24", "dishes": [{"name": "Gebackener Karpfen mit Erdäpfelsalat", "price": 14.5},
                                              {"name": "Linsen mit Knödel", "price": 9.9}]},
            {"date": "2026-12-01", "dishes": [{"name": "Linsen mit Knödel", "price": None}]}]}
        calls = []

        def answering(result):
            def send(key, params):
                calls.append((key, params))
                return wels.claude_ai.fake_answer(result)
            return send

        days = wels.check(wels.ai_week(card, week, "geheim", answering(good)), week)
        self.assertEqual(sorted(days), ['2026-11-23', '2026-11-24'])                        # fremde Woche fällt weg
        self.assertEqual([(row['name'], row['price']) for row in days['2026-11-24']],
                         [('Gebackener Karpfen mit Erdäpfelsalat', 14.5), ('Linsen mit Knödel', None)])  # 9,90 steht nirgends
        self.assertEqual(days['2026-11-23'][0]['name'], 'Krautfleckerl mit Speck')           # umbrochene Zeile
        self.assertEqual(calls[0][0], 'geheim')
        self.assertNotIn('geheim', json.dumps(calls[0][1]))
        self.assertEqual(calls[0][1]['model'], wels.claude_ai.HARD)
        invented = json.loads(json.dumps(good))
        invented['days'][0]['dishes'] = [{"name": "Wiener Schnitzel vom Kalb", "price": 11.9}]
        with self.assertRaisesRegex(ValueError, 'nicht wörtlich'):
            wels.ai_week(card, week, "geheim", answering(invented))
        with self.assertRaisesRegex(ValueError, 'kein wörtlicher Beleg'):
            wels.ai_week(card, week, "geheim", answering({**good, "week_evidence": "gültig von 23.11. bis 27.11."}))
        with self.assertRaisesRegex(ValueError, 'kein wörtlicher Beleg'):
            wels.ai_week(card, week, "geheim", answering({**good, "week_evidence": ""}))
        with self.assertRaises(wels.NotThisWeek):
            wels.ai_week(card, date(2026, 11, 30), "geheim", answering(good))
        with self.assertRaisesRegex(ValueError, 'nennt kein Datum'):
            wels.ai_week(card, week, "geheim", answering({**good, "week_evidence": "Unsere Mittagsteller"}))

    def test_ai_reader_is_the_last_resort_and_is_asked_once_per_card(self):
        now, week = datetime(2026, 11, 23, 9, 0, tzinfo=wels.TZ), date(2026, 11, 23)
        card = "Mittagsteller KW 48 / 23.11. - 27.11.\nZu Wochenbeginn: Krautfleckerl mit Speck 11,90\nDann: Linsen mit Knödel 10,90"
        answer = {"week_evidence": "KW 48 / 23.11. - 27.11.", "days": [
            {"date": "2026-11-23", "dishes": [{"name": "Krautfleckerl mit Speck", "price": 11.9}]},
            {"date": "2026-11-24", "dishes": [{"name": "Linsen mit Knödel", "price": 10.9}]}]}
        asked = []

        def post(key, params):
            asked.append(params['model'])
            return wels.claude_ai.fake_answer(answer)

        def get(url):
            if 'ox-wels' in url:
                return ('<html><body>' + ''.join(f'<p>{line}</p>' for line in card.splitlines()) + '</body></html>').encode()
            raise OSError('offline')

        ox = lambda result: next(row for row in result['restaurants'] if row['id'] == 'ox')
        original = wels.parse_ox
        try:
            wels.parse_ox = lambda text, monday: (_ for _ in ()).throw(ValueError('OX: neue Form'))
            without_key = wels.build(None, week, now, get)
            self.assertEqual((ox(without_key)['import']['state'], asked), ('error', []))       # ohne Schlüssel kein Aufruf
            first = wels.build(without_key, week, now, get, ai_key='geheim', ai_send=post)
            self.assertEqual((ox(first)['import']['state'], ox(first)['import']['reader'], len(asked)), ('fallback', 'ki', 1))
            self.assertEqual(names(ox(first)['days']['2026-11-24']), ['Linsen mit Knödel'])
            second = wels.build(first, week, now, get, ai_key='geheim', ai_send=post)
            self.assertEqual((ox(second)['import'], len(asked)), (ox(first)['import'], 1))       # gleiche Karte: kein neuer Aufruf
            self.assertEqual(second['updatedAt'], first['updatedAt'])
            # Antwort ohne Beleg: nichts wird gezeigt, und dieselbe Karte wird nicht noch einmal gesendet.
            answer['week_evidence'] = ''
            failed = wels.build(None, week, now, get, ai_key='geheim', ai_send=post)
            self.assertEqual((ox(failed)['import']['state'], names(ox(failed)['days']['2026-11-24']), len(asked)), ('error', [], 2))
            wels.build(failed, week, now, get, ai_key='geheim', ai_send=post)
            self.assertEqual(len(asked), 2)
        finally:
            wels.parse_ox = original

    def test_fallback_asks_both_readers_and_the_checked_ai_reading_wins_a_disagreement(self):
        # Leseübung 23.11.2026: Steht das Gericht VOR der Tagesüberschrift, ordnet der Ersatzleser es dem falschen Tag zu.
        now, week = datetime(2026, 11, 23, 9, 0, tzinfo=wels.TZ), date(2026, 11, 23)
        dishes = ["Cannelloni mit Ricotta und Spinat", "Tagliatelle al Ragu Bolognese", "Risotto mit Steinpilzen",
                  "Bistecca vom Rind mit Pommes", "Spaghetti frutti di mare"]
        card = "Mittagsmenü 23.11. - 27.11.\n" + "\n".join(f"{dish}\n{day}" for dish, day in zip(dishes, wels.DAY_NAMES)) + "\nGemischter Salat vom Buffet"
        shifted = wels.generic_week(card, week)
        self.assertEqual(names(shifted["2026-11-23"]), ["Tagliatelle al Ragu Bolognese"])     # falscher Tag, aber ohne Fehler gelesen
        right = {"week_evidence": "23.11. - 27.11.", "days": [
            {"date": day.isoformat(), "dishes": [{"name": dish, "price": None}]} for day, dish in zip(wels.week_dates(week), dishes)]}
        same = {"week_evidence": "23.11. - 27.11.", "days": [
            {"date": day, "dishes": [{"name": row["name"], "price": None} for row in rows]} for day, rows in shifted.items()]}
        answer, asked = {}, []

        def post(key, params):
            asked.append(params['model'])
            return wels.claude_ai.fake_answer(answer)

        def get(url):
            if 'ox-wels' in url:
                return ('<html><body>' + ''.join(f'<p>{line}</p>' for line in card.splitlines()) + '</body></html>').encode()
            raise OSError('offline')

        ox = lambda result: next(row for row in result['restaurants'] if row['id'] == 'ox')
        original = wels.parse_ox
        try:
            wels.parse_ox = lambda text, monday: (_ for _ in ()).throw(ValueError('OX: neue Form'))
            answer.update(right)
            result = wels.build(None, week, now, get, ai_key='geheim', ai_send=post)
            self.assertEqual((ox(result)['import']['state'], ox(result)['import']['reader'], len(asked)), ('fallback', 'ki', 1))
            self.assertEqual(names(ox(result)['days']['2026-11-23']), ["Cannelloni mit Ricotta und Spinat"])
            # Sind sich beide einig, gilt der Ersatzleser.
            answer.clear(); answer.update(same)
            agreed = wels.build(None, week, now, get, ai_key='geheim', ai_send=post)
            self.assertEqual((ox(agreed)['import']['state'], ox(agreed)['import']['reader']), ('fallback', 'ersatzleser'))
            # Ohne Schlüssel bleibt es beim Ersatzleser allein.
            alone = wels.build(None, week, now, get)
            self.assertEqual((ox(alone)['import']['state'], ox(alone)['import']['reader']), ('fallback', 'ersatzleser'))
            # Belegt die KI-Lesung eine andere Woche, wird nichts gezeigt – auch nicht das Ergebnis des Ersatzlesers.
            with mock.patch.object(wels, 'ai_week', side_effect=wels.NotThisWeek('KI-Leser: Karte gilt für eine andere Woche')):
                other = wels.build(None, week, now, get, ai_key='geheim', ai_send=post)
            self.assertEqual((ox(other)['import']['state'], names(ox(other)['days']['2026-11-23'])), ('error', []))
        finally:
            wels.parse_ox = original

    def test_meat_words_cover_dishes_that_do_not_name_the_animal(self):
        # Hannibal, 25.11.2026: "Tafelspitz | Kräuterkruste …" blieb ohne Preis, weil kein Fleischwort erkannt wurde.
        for name in ('Tafelspitz | Kräuterkruste | Kartoffelschmarrn', 'Zwiebelrostbraten mit Braterdäpfeln',
                     'Fleischlaibchen mit Püree', 'Spare Ribs & Chicken Wings', 'Cordon Bleu mit Reis', 'Gebratener Saibling'):
            self.assertTrue(wels.MEAT_OR_FISH.search(name), name)
        for name in ('Kürbis-Lauchstrudel | Kräutersauce', 'Überbackene Gnocchi | Kürbis | Zucchini', 'Kürbisrisotto | Parmesan | Rucola',
                     'Gebackene Champignons | Kartoffeln | Sauce Tatar', 'Geschmorte Melanzani / Kirschtomatenragout',
                     'Linsen-Bolognese mit Spaghetti', 'Salat mit Fleischtomaten und Mozzarella'):
            self.assertFalse(wels.MEAT_OR_FISH.search(name), name)

    def test_goesser_monthly_plan_without_prices_and_without_allergen_letters(self):
        days = wels.check(wels.parse_goesser(read('goesser-november.txt'), MONDAY), MONDAY)
        self.assertEqual(len(days), 5)
        self.assertEqual([(row['name'], row.get('description')) for row in days['2026-11-16']], [
            ('Zigeunerschnitzerl mit Spätzle', None), ('Cremespinat mit Röstkartoffel und Spiegelei', 'Vegetarisch')])
        self.assertEqual(names(days['2026-11-18']), ['1/2 Grill Hendl mit Pommes Frites', 'Fisolengulasch mit Erdäpfel'])
        self.assertTrue(all(row['price'] is None and row['priceLabel'] == ' ' for rows in days.values() for row in rows))
        following = wels.parse_goesser(read('goesser-november.txt'), date(2026, 11, 23))
        self.assertEqual(names(following['2026-11-27']), [
            'gebackenes Buntbarschfilet mit Kartoffelsalat u. Sc.Tartar', 'Gemüseomelette mit Kartoffel'])
        links = wels.find_goesser_pdfs(read('links2.html').encode('utf-8'))
        self.assertEqual([link.rsplit('/', 1)[1] for link in links],
                         ['MONATSPLAN-10-Oktober-2026.pdf', 'MONATSPLAN-11-November-26.pdf'])

    def test_huber_daily_card_stops_before_the_standing_recommendations(self):
        days = wels.check(wels.parse_huber(read('huber-2026-11-17.txt'), MONDAY), MONDAY)
        self.assertEqual(list(days), ['2026-11-17'])
        self.assertEqual([(row['name'], row['price'], row.get('included_soup'), row.get('category')) for row in days['2026-11-17']], [
            ('Lebernetzbraten mit Kartoffeln und Sauerkraut', 13.5, 'Tagessuppe', None),
            ('Käsespätzle mit Blattsalat', 12.9, 'Tagessuppe', None),
            ('Apfelschnitte oder Eierlikörtorte', 4.5, None, 'Nachspeise')])
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_huber(read('huber-2026-11-17.txt'), date(2026, 11, 23))

    def test_denns_structured_data_with_weekly_soup(self):
        days = wels.check(wels.parse_denns(json.loads(read('denns-kw47.json')), MONDAY), MONDAY)
        self.assertEqual([(row['name'], row['price'], row.get('description')) for row in days['2026-11-17']], [
            ('Tagessuppe', 4.5, None), ('Pastinaken-Gulasch', 6.9, 'Vegan'), ('Zwiebelfleisch mit Hörnchen', 7.9, None)])
        self.assertEqual(len(days), 5)
        with self.assertRaises(wels.NotThisWeek):
            wels.parse_denns(json.loads(read('denns-kw47.json')), date(2026, 11, 23))

    def test_sorrymama_image_needs_two_identical_readings(self):
        texts = {1: read('sorrymama-ocr-1.txt'), 2: read('sorrymama-ocr-2.txt')}   # echte Texterkennung beider Größen
        days = wels.check(wels.read_sorrymama(b'bild', MONDAY, read=lambda image, scale: texts[scale]), MONDAY)
        self.assertEqual(len(days), 5)
        self.assertEqual([(row['name'], row['price']) for row in days['2026-11-18']], [
            ('Suppe oder Menü Salat – Kürbis-Kokos-Cremesuppe', 5.2),
            ('Hühnergeschnetzeltes – Champignons | Reis', 13.9),
            ('Gebackenes Seelachsfilet – Petersilienkartoffeln | Sauce Tartare', 13.9),
            ('Fusilli all’Arrabbiata – Tomatensauce | Chili | Knoblauch | Parmesan', 13.9)])
        misread = {1: texts[1], 2: texts[2].replace('13,90', '18,90', 1)}
        with self.assertRaises(ValueError):
            wels.read_sorrymama(b'bild', MONDAY, read=lambda image, scale: misread[scale])
        with self.assertRaises(wels.NotThisWeek):
            wels.read_sorrymama(b'bild', date(2026, 11, 23), read=lambda image, scale: texts[scale])
        page = read('links2.html').split('<div id="sorrymama">')[1].encode('utf-8')
        self.assertTrue(wels.find_sorrymama(page, MONDAY).endswith('Mittagskarte-16.11-20.11-724x1024.png'))
        with self.assertRaises(wels.NotThisWeek):
            wels.find_sorrymama(page, date(2026, 11, 23))

    def test_sorrymama_stray_quote_before_a_dish_does_not_split_the_readings(self):
        # 01.12.2026: Die kleine Lesung sah "‚Gefüllte Ravioli", die große nicht; die Karte blieb leer.
        texts = {1: read('sorrymama-2026-11-30-ocr-1.txt'), 2: read('sorrymama-2026-11-30-ocr-2.txt')}
        monday = date(2026, 11, 30)
        days = wels.check(wels.read_sorrymama(b'bild', monday, read=lambda image, scale: texts[scale]), monday)
        self.assertEqual(len(days), 5)
        self.assertEqual([(row['name'], row['price']) for row in days['2026-12-02']], [
            ('Suppe oder Menü Salat – Brokkolicremesuppe', 5.2),
            ('Gebratene ausgelöste Hühnerkeule – Teryakigemüse | Reis | Sesam', 15.9),
            ('Gebackenes Schollenfilet – Kartoffel-Vogerlsalat | Sauce Tartare', 15.9),
            ('Gefüllte Ravioli – Feige | Pecorino | Parmesansauce | Rucola', 13.9)])

    def test_huber_notice_above_the_first_dish_is_not_part_of_its_name(self):
        days = wels.check(wels.parse_huber(read('huber-2026-12-01.txt'), date(2026, 11, 30)), date(2026, 11, 30))
        self.assertEqual([(row['name'], row['price']) for row in days['2026-12-01']], [
            ('Surschnitzel gebacken mit Kartoffeln und gem.Salat', 14.9),
            ('Spaghetti Bolognese mit Parmesan und Blattsalat', 12.7)])

    def test_huber_closed_day_is_a_notice_not_an_import_error(self):
        # 08.12.2026 (Feiertag): Die Tageskarte enthielt nur "Heute geschlossen".
        monday = date(2026, 12, 7)
        days = wels.check(wels.parse_huber(read('huber-2026-12-08.txt'), monday), monday)
        self.assertEqual([(row['name'], row['price']) for row in days['2026-12-08']], [('Heute geschlossen', None)])

    def test_huber_daily_dishes_without_price_are_shown(self):
        # 09.12.2026: Die zwei Tagesgerichte standen ohne Preis auf der Karte; der Leser verwarf sie
        # ("keine Gerichte erkannt"), die ständigen Empfehlungen darunter dürfen weiter nicht hinein.
        monday = date(2026, 12, 7)
        days = wels.check(wels.parse_huber(read('huber-2026-12-09.txt'), monday), monday)
        self.assertEqual([(row['name'], row['price']) for row in days['2026-12-09']], [
            ('Cordon Bleu vom Schwein mit Kartoffeln und Reis und gem. Salat', None),
            ('Riesenrösti mit Grillgemüse und Sauerrahmdip und Blattsalat', None)])

    def test_huber_notice_about_another_day_is_not_a_closure_of_the_card_day(self):
        # 09.12.2026 früh zeigte die App für Mittwoch "Wir haben am Montag 7. Dez 2026 geschlossen".
        monday = date(2026, 12, 7)
        text = read('huber-2026-12-09.txt').replace(
            'Mittwoch, 09.12.2026\n', 'Mittwoch, 09.12.2026\nZur Info !!\nWir haben am Montag 14. Dez 2026 geschlossen\n')
        days = wels.parse_huber(text, monday)
        self.assertEqual([row['name'] for row in days['2026-12-09']][:1], ['Cordon Bleu vom Schwein mit Kartoffeln und Reis und gem. Salat'])
        only_notice = 'Tagesmenü Mittwoch, 09.12.2026\nZur Info !!\nWir haben am Montag 14. Dez 2026 geschlossen\n'
        self.assertEqual(wels.parse_huber(only_notice, monday), {})

    def test_hayashi_standing_card_is_bound_to_the_exact_image(self):
        import hashlib
        from unittest.mock import patch
        image = b'lunchkarte'
        with patch.object(wels, 'HAYASHI_SHA256', hashlib.sha256(image).hexdigest()):
            days = wels.check(wels.hayashi_days(image, MONDAY), MONDAY)
            self.assertEqual(sorted(days), ['2026-11-17', '2026-11-18', '2026-11-19', '2026-11-20'])   # Lunch Di–Fr
            self.assertEqual((days['2026-11-17'][0]['name'], days['2026-11-17'][0]['price']), ('Black Pepper Chicken', 13.9))
            with self.assertRaises(wels.Outdated):                 # geändertes Bild: lieber nichts als Veraltetes
                wels.hayashi_days(image + b'!', MONDAY)

    def test_changed_hayashi_image_removes_what_was_shown_before(self):
        # Anders als ein Abruffehler: Die hinterlegte Karte ist nachweislich überholt.
        from unittest.mock import patch
        hayashi = lambda result: next(row for row in result['restaurants'] if row['id'] == 'hayashi')
        def run(previous, outcome):
            def fake(identifier, url, week, get):
                if identifier != 'hayashi':
                    raise OSError('offline')
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome
            with patch.object(wels, 'fetch', side_effect=fake):
                return wels.build(previous, MONDAY, datetime(2026, 11, 18, 9, tzinfo=wels.TZ))
        shown = run(None, {'2026-11-18': [{'name': 'Black Pepper Chicken', 'price': 13.9}]})
        offline = run(shown, OSError('Zeitüberschreitung'))
        self.assertEqual(names(hayashi(offline)['days']['2026-11-18']), ['Black Pepper Chicken'])   # Ausfall: bleibt
        changed = run(shown, wels.Outdated('Karte geändert'))
        self.assertEqual((hayashi(changed)['days']['2026-11-18'], hayashi(changed)['import']['state']), ([], 'error'))

    def test_undated_card_counts_as_new_only_after_it_changed(self):
        from unittest.mock import patch
        card = lambda monday, dish: {(monday.isoformat()): [{'name': dish, 'price': 12.9}]}
        now = datetime(2026, 11, 17, 9, tzinfo=wels.TZ)
        ox = lambda result: next(row for row in result['restaurants'] if row['id'] == 'ox')
        def run(previous, monday, dish, moment=now):
            def fake(identifier, url, week, get):
                if identifier != 'ox':
                    raise OSError('offline')
                return card(week, dish)
            with patch.object(wels, 'fetch', side_effect=fake):
                return wels.build(previous, monday, moment)
        first = run(None, MONDAY, 'Cheeseburger | Wedges')
        self.assertEqual(ox(first)['import']['state'], 'ok')
        next_week = date(2026, 11, 23)
        weekend = run(first, next_week, 'Cheeseburger | Wedges')            # Samstag: Seite zeigt noch die alte Karte
        self.assertEqual((ox(weekend)['import']['state'], ox(weekend)['days']['2026-11-23']), ('not_published', []))
        monday_morning = run(weekend, next_week, 'Cheeseburger | Wedges')   # weiterhin unverändert
        self.assertEqual(ox(monday_morning)['import']['state'], 'not_published')
        updated = run(monday_morning, next_week, 'Wiener Schnitzel | Kartoffelsalat')
        self.assertEqual((ox(updated)['import']['state'], names(ox(updated)['days']['2026-11-23'])),
                         ('ok', ['Wiener Schnitzel | Kartoffelsalat']))
        again = run(updated, next_week, 'Wiener Schnitzel | Kartoffelsalat') # bleibt in derselben Woche gültig
        self.assertEqual(ox(again)['import']['state'], 'ok')

    def test_undated_baseline_survives_failed_fetches_and_weeks_without_a_new_card(self):
        from unittest.mock import patch
        ox = lambda result: next(row for row in result['restaurants'] if row['id'] == 'ox')
        def run(previous, monday, dish):
            def fake(identifier, url, week, get):
                if identifier != 'ox' or dish is None:
                    raise OSError('offline')
                return {week.isoformat(): [{'name': dish, 'price': 12.9}]}
            with patch.object(wels, 'fetch', side_effect=fake):
                return wels.build(previous, monday, datetime(2026, 11, 17, 9, tzinfo=wels.TZ))
        old = 'Cheeseburger | Wedges'
        week1 = run(None, MONDAY, old)
        week2, week3 = date(2026, 11, 23), date(2026, 11, 30)
        # Erster Abruf der neuen Woche scheitert – danach darf die alte Karte trotzdem nicht als neu gelten.
        failed = run(week1, week2, None)
        after_failure = run(failed, week2, old)
        self.assertEqual((ox(after_failure)['import']['state'], ox(after_failure)['days']['2026-11-23']), ('not_published', []))
        # Eine ganze Woche ohne neue Karte, dann wieder Wochenwechsel: weiterhin die alte Karte.
        third = run(after_failure, week3, old)
        self.assertEqual((ox(third)['import']['state'], ox(third)['days']['2026-11-30']), ('not_published', []))
        fresh = run(third, week3, 'Backhendl | Salat')
        self.assertEqual((ox(fresh)['import']['state'], names(ox(fresh)['days']['2026-11-30'])), ('ok', ['Backhendl | Salat']))
        # Ausfall mitten in der Woche: gezeigte Karte und beide Merkmale bleiben erhalten.
        outage = run(fresh, week3, None)
        self.assertEqual(names(ox(outage)['days']['2026-11-30']), ['Backhendl | Salat'])
        self.assertEqual({key: ox(outage)['import'].get(key) for key in ('fingerprint', 'stale')},
                         {key: ox(fresh)['import'].get(key) for key in ('fingerprint', 'stale')})

    def test_daily_card_adds_today_and_keeps_earlier_days_of_the_week(self):
        from unittest.mock import patch
        huber = lambda result: next(row for row in result['restaurants'] if row['id'] == 'huber')
        def run(previous, day, dish):
            def fake(identifier, url, week, get):
                if identifier != 'huber':
                    raise OSError('offline')
                return {day: [{'name': dish, 'price': 13.5}]}
            with patch.object(wels, 'fetch', side_effect=fake):
                return wels.build(previous, MONDAY, datetime(2026, 11, 18, 9, tzinfo=wels.TZ))
        tuesday = run(None, '2026-11-17', 'Lebernetzbraten')
        wednesday = run(tuesday, '2026-11-18', 'Backhendl')
        self.assertEqual([names(rows) for rows in huber(wednesday)['days'].values()],
                         [[], ['Lebernetzbraten'], ['Backhendl'], [], []])


class SafetyTests(unittest.TestCase):
    def test_week_shown_matches_the_app(self):
        at = lambda day, hour=12: datetime(2026, 11, day, hour, tzinfo=wels.TZ)
        self.assertEqual(wels.target_week(at(17)), MONDAY)                 # Dienstag
        self.assertEqual(wels.target_week(at(20, 23)), MONDAY)             # Freitagabend
        self.assertEqual(wels.target_week(at(21, 1)), date(2026, 11, 23))  # Samstag: kommende Woche

    def test_implausible_results_are_rejected(self):
        good = {'2026-11-17': [{'name': 'Hirschragout', 'price': 15.9}]}
        self.assertEqual(wels.check(good, MONDAY), good)
        for bad in ({}, {'2026-11-24': good['2026-11-17']}, {'2026-11-17': []},
                    {'2026-11-17': [{'name': '12', 'price': 9.0}]}, {'2026-11-17': [{'name': 'Hirschragout', 'price': 159.0}]}):
            with self.assertRaises(ValueError):
                wels.check(bad, MONDAY)

    def build(self, previous, pages, now=datetime(2026, 11, 17, 9, tzinfo=wels.TZ)):
        def get(url):
            if url not in pages:
                raise OSError('nicht erreichbar: ' + url)
            return pages[url]
        return wels.build(previous, MONDAY, now, get)

    def test_failed_fetch_keeps_the_good_state_of_the_same_week_and_never_blocks_others(self):
        from unittest.mock import patch
        # Naschmarkt ist derzeit pausiert, dient hier aber weiter als Beispiel.
        example = patch.object(wels, 'RESTAURANTS', [r for r in wels.PAUSED if r['id'] == 'naschmarkt'] + wels.RESTAURANTS)
        example.start(); self.addCleanup(example.stop)
        url = {row['id']: row['url'] for row in wels.RESTAURANTS}
        html = lambda name: ('<html><body><main>' + ''.join(
            f'<p>{line}</p>' for line in read(name).splitlines()) + '</main></body></html>').encode('utf-8')
        pages = {url['naschmarkt']: html('naschmarkt-2026-11-17.txt'), url['inshaas']: html('inshaas-2026-11-17.txt')}
        first = self.build(None, pages)
        by_id = lambda result: {row['id']: row for row in result['restaurants']}
        self.assertEqual([row['id'] for row in first['restaurants']], [row['id'] for row in wels.RESTAURANTS])
        self.assertEqual(by_id(first)['naschmarkt']['import']['state'], 'ok')
        self.assertEqual(len(by_id(first)['inshaas']['days']['2026-11-18']), 4)
        self.assertEqual(by_id(first)['dokkhun']['import']['state'], 'error')    # nicht erreichbar: bleibt leer
        self.assertEqual(by_id(first)['dokkhun']['days']['2026-11-17'], [])
        self.assertNotIn('billa', by_id(first))  # BILLA bis zur Zustimmung nicht angezeigt (13.12.2026)
        # Zweiter Lauf: Naschmarkt fällt aus – der gute Stand derselben Woche bleibt stehen.
        second = self.build(first, {url['inshaas']: pages[url['inshaas']]}, datetime(2026, 11, 17, 11, tzinfo=wels.TZ))
        self.assertEqual(by_id(second)['naschmarkt']['days'], by_id(first)['naschmarkt']['days'])
        self.assertEqual(by_id(second)['naschmarkt']['import']['state'], 'error')
        # Unveränderter Inhalt: Zeitstempel bleibt, damit kein leerer Commit entsteht.
        third = self.build(second, {url['inshaas']: pages[url['inshaas']]}, datetime(2026, 11, 17, 13, tzinfo=wels.TZ))
        self.assertEqual(third, second)
        # Neue Woche: alte Gerichte werden nicht in die neue Woche getragen.
        with patch.object(wels, 'fetch', side_effect=OSError('offline')):
            fresh = wels.build(second, date(2026, 11, 23), datetime(2026, 11, 21, 9, tzinfo=wels.TZ))
        self.assertTrue(all(not rows for row in fresh['restaurants'] for rows in row['days'].values()))
        self.assertEqual(sorted(fresh['restaurants'][0]['days'])[0], '2026-11-23')

    @braucht_live_daten
    def test_published_file_is_valid_for_the_app(self):
        data = json.loads(wels.OUTPUT.read_text(encoding='utf-8'))
        self.assertRegex(data['weekStart'], r'^\d{4}-\d{2}-\d{2}$')
        self.assertEqual([row['id'] for row in data['restaurants']], [row['id'] for row in wels.RESTAURANTS])
        for row in data['restaurants']:
            self.assertEqual(len(row['days']), 5)
            self.assertTrue(row['url'].startswith('https://'))

    def test_page_reuses_the_shared_app_code_instead_of_copying_it(self):
        folder = wels.OUTPUT.parent
        page = (folder / 'index.html').read_text(encoding='utf-8')
        self.assertIn('window.WU_FOOD_SITE', page)
        self.assertIn('src="../app.js', page)
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ['index.html', 'menus.json'])
        self.assertNotIn('supabase', page.lower())


if __name__ == '__main__':
    unittest.main()
