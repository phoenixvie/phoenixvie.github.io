"""Import-Check 16.12.2026: Finn-Lesungen gelten über den Tageswechsel, solange nur die Freigabe wartet.

Fall (fixtures/finn-2026-12-16-freigabe-tageswechsel.json): Am 15.12. bestanden beide Finn-Lesungen, die
Freigabeprüfung lag im Claude-Stapel und war um 13:50 UTC fertig (issues=[]). Der nächste Import lief erst am
16.12. um 06:00 UTC. Weil die Lesungen am Vortag schon genutzt waren, galten sie nicht mehr: Finn wurde neu
gelesen (vier neue Anfragen) und blieb einen weiteren Tag leer.
"""
import copy
import hashlib
import importlib.util
import json
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import ai_stapel
import claude_ai
import test_new_restaurants_import as finn_test
from test_ai_stapel import StapelBasis

FIXTURE = Path(__file__).with_name("fixtures") / "finn-2026-12-16-freigabe-tageswechsel.json"


def load_finn_module():
    spec = importlib.util.spec_from_file_location("finn_tageswechsel", Path(finn_test.__file__).with_name(
        "update_new_restaurants.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FixtureTest(unittest.TestCase):
    def test_fixture_shows_the_loop(self):
        case = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(case["status_finn_15_12_abends"]["state"], "review_pending")
        self.assertIsNone(case["status_finn_15_12_abends"]["content_sha256"])
        self.assertEqual(case["freigabe_finn_15_12"]["status"], "fertig")
        self.assertEqual(sorted(e["variante"] for e in case["anfragen_finn_16_12"]),
                         ["lesung-1", "lesung-2", "zusatz-1", "zusatz-2"])
        self.assertEqual(sum(case["menus_finn_16_12"].values()), 0)


class UeberTageTest(StapelBasis, unittest.TestCase):
    def test_flag_keeps_answer_valid_on_next_day(self):
        with self.assertRaises(claude_ai.StapelOffen):
            self.ask()
        ai_stapel.flush()
        self.batches.finish(self.batches.created[0][0], self.now + timedelta(minutes=30))
        self.new_run(60)
        self.assertEqual(self.ask()[0], {"ok": True})
        self.new_run(24 * 60)
        self.assertEqual(self.ask(ueber_tage=True)[0], {"ok": True})
        ai_stapel.flush()
        self.assertEqual(len(self.batches.created), 1)   # nichts neu bezahlt


class FinnTageswechselTest(StapelBasis, unittest.TestCase):
    MONDAY = date(2026, 11, 16)

    def setUp(self):
        super().setUp()
        self.module = load_finn_module()
        self.image = bytes([255, 216, 255]) + (b"Y" * 9000)
        self.html = finn_test.finn_fixture(self.MONDAY.isocalendar().week, self.MONDAY)
        self.sha = hashlib.sha256(self.image).hexdigest()

    def fetch(self, previous, when):
        module = self.module
        with patch.object(module.legacy, "safe_get",
                          side_effect=lambda url, *a: self.html if url == module.FINN_URL else self.image):
            return module.fetch_finn(self.MONDAY, key="key", previous=previous, now=when)

    def read_on_day_one(self):
        """Tag 1: Lesungen in den Stapel, Stapel fertig, Lesungen am selben Tag genutzt."""
        self.now = datetime(2026, 11, 16, 8, 0, tzinfo=timezone.utc)
        self.new_run()
        with self.assertRaises(claude_ai.StapelOffen):
            self.fetch({}, self.now.astimezone(self.module.TZ))
        ai_stapel.flush()
        self.assertEqual(len(self.batches.created[0][1]), 4)
        self.batches.finish(self.batches.created[0][0], self.now + timedelta(minutes=2))
        self.new_run(60)
        with self.assertRaises(Exception) as caught:   # Testantworten bestehen die Prüfung nicht; genutzt ist genutzt
            self.fetch({}, self.now.astimezone(self.module.TZ))
        self.assertNotIsInstance(caught.exception, claude_ai.StapelOffen)
        ai_stapel.flush()
        saved = json.loads(self.state.read_text())
        self.assertTrue(all(e.get("genutzt_tag") == "2026-11-16" for e in saved["anfragen"].values()
                            if e.get("variante", "").startswith("lesung")))

    def previous_waiting_for_release(self, state="review_pending", read_sha=None):
        case = json.loads(FIXTURE.read_text(encoding="utf-8"))
        previous = copy.deepcopy(case["status_finn_15_12_abends"])
        previous.update(state=state, review_week_start=self.MONDAY.isoformat(),
                        review_version=self.module.FINN_REVIEW_VERSION,
                        gelesen_sha256=read_sha or self.sha)
        return previous

    def test_waiting_release_reuses_readings_next_day(self):
        self.read_on_day_one()
        self.new_run(22 * 60)   # nächster Morgen
        with self.assertRaises(Exception) as caught:   # Antworten kamen aus dem Stapel (Prüfung scheitert hier)
            self.fetch(self.previous_waiting_for_release(), self.now.astimezone(self.module.TZ))
        self.assertNotIsInstance(caught.exception, claude_ai.StapelOffen)
        ai_stapel.flush()
        self.assertEqual(len(self.batches.created), 1)   # keine neuen Lesungen bezahlt

    def test_withheld_or_changed_image_is_read_again(self):
        self.read_on_day_one()
        self.new_run(22 * 60)
        for previous in (self.previous_waiting_for_release(state="withheld"),
                         self.previous_waiting_for_release(read_sha="0" * 64)):
            with self.assertRaises(claude_ai.StapelOffen):
                self.fetch(previous, self.now.astimezone(self.module.TZ))
        ai_stapel.flush()
        self.assertEqual(len(self.batches.created), 2)

    def test_successful_read_records_read_hash(self):
        source = (Path(finn_test.__file__).with_name("update_new_restaurants.py")).read_text(encoding="utf-8")
        self.assertIn('"gelesen_sha256": digest', source)


if __name__ == "__main__":
    unittest.main()
