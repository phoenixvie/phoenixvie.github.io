"""Import-Check 17.12.2026: Finn KW 51 blieb die ganze Woche leer, obwohl das Wochenbild online war.

Am 16.12. lagen drei vollständige, inhaltlich gleiche Bildlesungen vor (10 Hauptgerichte, je € 10,00).
Jede trug aber einen harmlosen Hinweis, der als Zweifel galt:
- Lesung 1: „Im Bild ist kein Jahr sichtbar …“
- Lesung 2: „Allergenkürzel im Bild nicht übernommen …“, „Energiewerte nicht angegeben“
- Lesung 3: „Das Jahr ist im Bild nicht lesbar …“
Ergebnis: „drei Bildanalysen widersprechen sich; keine Veröffentlichung“.

Dazu Wels, OX (Stichprobe): Dienstag „Tortellini „Ricotta““ galt als Dessert („Torte“ in „Tortellini“) und fehlte
als zweites Hauptgericht. Kein Netzwerk, keine Modellkosten.
"""
import copy
import json
import unittest
from datetime import date
from pathlib import Path

import update_new_restaurants as newer
import update_wels as wels

FIXTURES = Path(__file__).resolve().parent / "fixtures"
MON = date(2026, 12, 14)


class FinnHarmlessHints(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((FIXTURES / "finn-2026-12-17-harmlose-hinweise.json").read_text(encoding="utf-8"))
        self.url = self.data["bild"]

    def read(self, name):
        return copy.deepcopy(self.data[name])

    def test_every_pair_of_recorded_readings_publishes_the_week(self):
        for a, b in (("lesung-1", "lesung-2"), ("lesung-1", "lesung-3"), ("lesung-2", "lesung-3")):
            with self.subTest(pair=(a, b)):
                days = newer.validate_finn_pair(self.read(a), self.read(b), MON, self.url)
                self.assertEqual([len(v) for v in days.values()], [2, 2, 2, 2, 2])
                self.assertEqual({row["price"] for v in days.values() for row in v}, {10.0})
        thursday = newer.validate_finn_pair(self.read("lesung-1"), self.read("lesung-2"), MON, self.url)["2026-12-17"]
        self.assertEqual(sorted(row["name"] for row in thursday),
                         ["Paprika mit Reis-Rindfleischfüllung auf Tomatensauce", "Rote-Linsen-Dal mit Reis"])

    def test_three_reads_resolve(self):
        days = newer.resolve_finn_three_reads(self.read("lesung-1"), self.read("lesung-2"), self.read("lesung-3"),
                                              MON, self.url)
        self.assertEqual(sum(len(v) for v in days.values()), 10)

    def test_real_doubts_still_block(self):
        for warning in ("Preis am Freitag unklar", "Jahr unklar, Datum Freitag abweichend",
                        "Allergene und Preis stimmen nicht überein", "Donnerstag: Gericht unlesbar"):
            with self.subTest(warning=warning):
                first = self.read("lesung-1")
                first["warnings"] = [warning]
                with self.assertRaises(ValueError):
                    newer.validate_finn_pair(first, self.read("lesung-2"), MON, self.url)

    def test_week_evidence_stays_strict(self):
        # Harmlose Hinweise machen eine falsche Woche nicht gültig.
        later = date(2026, 12, 21)
        with self.assertRaises(ValueError):
            newer.validate_finn_pair(self.read("lesung-1"), self.read("lesung-2"), later, self.url)


class OxTortelliniIsNoDessert(unittest.TestCase):
    def test_tuesday_has_two_mains(self):
        text = (FIXTURES / "wels" / "ox-2026-12-17.txt").read_text(encoding="utf-8")
        days = wels.check(wels.parse_ox(text, MON), MON)
        self.assertEqual([row["name"] for row in days["2026-12-15"]],
                         ["Spare Ribs & Chicken Wings mit Wedges", "Tortellini „Ricotta“"])
        self.assertTrue(all(not row.get("included_dessert") for row in days["2026-12-15"]))
        # Echte Desserts bleiben Beilage zum Menü.
        self.assertEqual([(row["name"], row["price"], row.get("included_dessert")) for row in days["2026-12-17"]],
                         [("Rinderhuftstreifen „Stroganoff“ mit Butternudeln", 14.9, "OX-Dessertvariation")])
        self.assertEqual(sum(len(v) for v in days.values()), 9)
        for name in ("Sachertorte", "Topfentorten", "Marmorkuchen"):
            self.assertTrue(wels.OX_DESSERT.search(name), name)


if __name__ == "__main__":
    unittest.main()
