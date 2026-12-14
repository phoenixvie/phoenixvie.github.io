"""Message Batches: Abschicken, Abholen, Fehler, Tagesdeckel, Kostenbuch. API vollständig gemockt."""
import csv
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import ai_stapel
import claude_ai
import menu_sanity as sanity
import test_menu_sanity as tms

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
          "additionalProperties": False}
T0 = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


class FakeBatches:
    """Nachbau von client.messages.batches (create/retrieve/results/cancel)."""

    def __init__(self):
        self.created, self.status, self.outcome, self.cancelled = [], {}, {}, []
        self.ended_at = {}

    def create(self, requests):
        batch_id = f"msgbatch_{len(self.created) + 1}"
        self.created.append((batch_id, requests))
        self.status[batch_id] = "in_progress"
        return SimpleNamespace(id=batch_id, processing_status="in_progress")

    def retrieve(self, batch_id):
        return SimpleNamespace(id=batch_id, processing_status=self.status[batch_id],
                               ended_at=self.ended_at.get(batch_id))

    def results(self, batch_id):
        requests = dict(self.created)[batch_id]
        for request in requests:
            kind, payload = self.outcome.get(request["custom_id"], ("succeeded", {"ok": True}))
            if kind == "succeeded":
                message = claude_ai.fake_answer(payload, usage={"input_tokens": 1000, "output_tokens": 200,
                                                                "cache_read_input_tokens": 3000,
                                                                "cache_creation_input_tokens": 0})
                message["model"] = request["params"]["model"]
                result = SimpleNamespace(type="succeeded", message=SimpleNamespace(model_dump=lambda mode=None, m=message: m))
            else:
                result = SimpleNamespace(type=kind, error=SimpleNamespace(error=SimpleNamespace(message="overloaded")))
            yield SimpleNamespace(custom_id=request["custom_id"], result=result)

    def cancel(self, batch_id):
        self.cancelled.append(batch_id)

    def finish(self, batch_id, ended=None):
        self.status[batch_id] = "ended"
        if ended is not None:
            self.ended_at[batch_id] = ended.isoformat()


class StapelBasis:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.state = self.dir / "ai_batches.json"
        self.ledger = self.dir / "metrics" / "api_kosten.csv"
        self.batches = FakeBatches()
        self.client = SimpleNamespace(messages=SimpleNamespace(batches=self.batches))
        self.now = T0
        self.env = patch.dict(os.environ, {"CLAUDE_STAPEL": "an", "CLAUDE_STAPEL_DATEI": str(self.state),
                                           "CLAUDE_KOSTENBUCH": str(self.ledger), "GITHUB_WORKFLOW": "Test"})
        self.env.start()
        self.new_run()

    def tearDown(self):
        ai_stapel.reset(None)
        self.env.stop()
        self.tmp.cleanup()

    def new_run(self, minutes_later=0):
        """Neuer Workflow-Lauf: frischer Prozesszustand aus der gespeicherten Datei."""
        ai_stapel.flush()
        self.now = self.now + timedelta(minutes=minutes_later)
        ai_stapel.reset(ai_stapel.Store(self.state, client_factory=lambda key: self.client, clock=lambda: self.now))

    def ask(self, text="Karte", **context):
        with claude_ai.kontext(**{"schritt": "test", "lokal": "mensa", **context}):
            return claude_ai.ask_json("key", claude_ai.HARD, "Prüfe.", [{"role": "user", "content": [
                claude_ai.text_block(text)]}], SCHEMA)

    def ledger_rows(self):
        with self.ledger.open(encoding="utf-8") as handle:
            return list(csv.DictReader(handle))



class StapelTest(StapelBasis, unittest.TestCase):
    def test_submit_then_collect_next_run(self):
        with self.assertRaises(claude_ai.StapelOffen):
            self.ask()
        with self.assertRaises(claude_ai.StapelOffen):   # dieselbe Eingabe nie doppelt in den Stapel
            self.ask()
        ai_stapel.flush()
        self.assertEqual(len(self.batches.created), 1)
        batch_id, requests = self.batches.created[0]
        self.assertEqual(len(requests), 1)
        params = requests[0]["params"]
        # Batches-API: ohne fallbacks/Beta; Prompt-Caching bleibt, mit 1 h Lebensdauer.
        self.assertNotIn("fallbacks", params)
        self.assertNotIn("betas", params)
        self.assertEqual(params["system"][0]["cache_control"], {"type": "ephemeral", "ttl": "1h"})
        saved = json.loads(self.state.read_text())
        self.assertEqual(saved["stapel"][batch_id]["status"], "offen")
        self.assertEqual(next(iter(saved["anfragen"].values()))["stapel"], batch_id)
        # Nächster Lauf, Stapel noch nicht fertig: weiter warten, nichts Neues schicken.
        self.new_run(60)
        with self.assertRaises(claude_ai.StapelOffen):
            self.ask()
        ai_stapel.flush()
        self.assertEqual(len(self.batches.created), 1)
        # Fertig: Antwort kommt aus dem Stapel, Kostenbuch und Dauer sind vermerkt.
        self.batches.finish(batch_id, self.now + timedelta(minutes=42))
        self.new_run(60)
        result, usage = self.ask()
        self.assertEqual(result, {"ok": True})
        self.assertEqual(usage["input_tokens"], 1000)
        rows = self.ledger_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["workflow"], rows[0]["schritt"], rows[0]["lokal"], rows[0]["batch"]),
                         ("Test", "test", "mensa", "ja"))
        # Sonnet 5.5: (1000*2 + 200*10 + 3000*0.10) / 1e6 = 0.0043 $, Stapel halb = 0.00215 $
        self.assertAlmostEqual(float(rows[0]["usd_geschaetzt"]), 0.00215, places=6)
        ai_stapel.flush()
        saved = json.loads(self.state.read_text())
        self.assertEqual(saved["dauer"][-1]["minuten"], 102.0)   # abgeschickt T0, fertig T0+60+42 min
        # Wiederholte Nutzung derselben Antwort kostet nichts und schreibt keine neue Zeile.
        self.new_run(5)
        self.assertEqual(self.ask()[0], {"ok": True})
        self.assertEqual(len(self.ledger_rows()), 1)
        self.assertEqual(len(self.batches.created), 1)

    def test_batch_finished_after_midnight_is_used_not_paid_twice(self):
        self.now = datetime(2026, 12, 14, 21, 15, tzinfo=timezone.utc)   # 22:15 in Wien, letzter Lauf des Tages
        self.new_run()
        with self.assertRaises(claude_ai.StapelOffen):
            self.ask()
        ai_stapel.flush()
        batch_id = self.batches.created[0][0]
        self.batches.finish(batch_id, self.now + timedelta(hours=2))
        self.new_run(6 * 60)                                              # nächster Morgen
        self.assertEqual(self.ask()[0], {"ok": True})
        self.assertEqual(len(self.batches.created), 1)

    def test_answer_used_on_an_earlier_day_is_asked_again_next_day(self):
        with self.assertRaises(claude_ai.StapelOffen):
            self.ask()
        ai_stapel.flush()
        self.batches.finish(self.batches.created[0][0], self.now + timedelta(minutes=30))
        self.new_run(60)
        self.assertEqual(self.ask()[0], {"ok": True})   # genutzt, Schritt fragt am selben Tag wieder: gleiche Antwort
        self.new_run(60)
        self.assertEqual(self.ask()[0], {"ok": True})
        self.assertEqual(len(self.batches.created), 1)
        self.new_run(24 * 60)                            # am nächsten Tag noch einmal gefragt = Prüfung nicht bestanden
        with self.assertRaises(claude_ai.StapelOffen):
            self.ask()
        ai_stapel.flush()
        self.assertEqual(len(self.batches.created), 2)

    def test_interrupted_result_download_keeps_batch_collectable(self):
        with self.assertRaises(claude_ai.StapelOffen):
            self.ask()
        ai_stapel.flush()
        batch_id = self.batches.created[0][0]
        self.batches.finish(batch_id, self.now + timedelta(minutes=20))
        original = self.batches.results

        def broken(batch):
            yield from ()
            raise ConnectionError("Abbruch beim Herunterladen")
        self.batches.results = broken
        self.new_run(60)
        with self.assertRaises(claude_ai.StapelOffen):
            self.ask()
        ai_stapel.flush()
        self.assertEqual(json.loads(self.state.read_text())["stapel"][batch_id]["status"], "offen")
        self.assertFalse(self.ledger.exists())
        self.batches.results = original
        self.new_run(60)
        self.assertEqual(self.ask()[0], {"ok": True})
        self.assertEqual(len(self.ledger_rows()), 1)
        self.assertEqual(len(self.batches.created), 1)

    def test_changed_input_and_variants_are_separate_requests(self):
        for text, variant in (("Karte A", "lesung-1"), ("Karte A", "lesung-2"), ("Karte B", "lesung-1")):
            with self.assertRaises(claude_ai.StapelOffen):
                self.ask(text, variante=variant)
        ai_stapel.flush()
        self.assertEqual(len(self.batches.created[0][1]), 3)

    def test_collect_pending_puts_all_calls_into_one_batch(self):
        calls = [lambda n=n: self.ask(f"Karte {n}", variante=str(n)) for n in range(3)]
        with self.assertRaises(claude_ai.StapelOffen):
            claude_ai.collect_pending(calls)
        ai_stapel.flush()
        self.assertEqual(len(self.batches.created), 1)
        self.assertEqual(len(self.batches.created[0][1]), 3)

    def test_errors_are_retried_at_most_twice_a_day_then_reported(self):
        with self.assertRaises(claude_ai.StapelOffen):
            self.ask()
        ai_stapel.flush()
        for attempt in range(2):
            batch_id, requests = self.batches.created[-1]
            self.batches.outcome[requests[0]["custom_id"]] = ("errored", None)
            self.batches.finish(batch_id)
            self.new_run(60)
            if attempt == 0:
                with self.assertRaises(claude_ai.StapelOffen):   # zweiter Versuch erlaubt
                    self.ask()
                ai_stapel.flush()
        with self.assertRaises(ValueError) as caught:
            self.ask()
        self.assertIn("heute bereits 2-mal", str(caught.exception))
        self.assertIn("errored", str(caught.exception))
        self.assertEqual(len(self.batches.created), 2)
        self.assertFalse(self.ledger.exists())   # Fehler werden nicht berechnet

    def test_batch_not_finished_after_24_hours_is_a_failure(self):
        with self.assertRaises(claude_ai.StapelOffen):
            self.ask()
        ai_stapel.flush()
        self.new_run(25 * 60)
        # Neuer Kalendertag: die Anfrage gilt als gescheitert und darf heute noch einmal geschickt werden.
        saved_store = ai_stapel.store()
        saved_store.key = "key"
        saved_store.collect()
        entry = next(iter(saved_store.data["anfragen"].values()))
        self.assertEqual(entry["status"], "fehler")
        self.assertIn("24", entry["fehler"])
        self.assertEqual(self.batches.cancelled, ["msgbatch_1"])

    def test_refused_answer_is_discarded_not_reused(self):
        with self.assertRaises(claude_ai.StapelOffen):
            self.ask()
        ai_stapel.flush()
        batch_id, requests = self.batches.created[0]
        original = self.batches.results

        def refusing(batch):
            for item in original(batch):
                item.result.message.model_dump(mode="json")["stop_reason"] = "refusal"
                yield item
        self.batches.results = refusing
        self.batches.finish(batch_id)
        self.new_run(60)
        with self.assertRaises(ValueError):
            self.ask()
        self.new_run(60)
        with self.assertRaises(claude_ai.StapelOffen):   # neuer Versuch statt ewig dieselbe Ablehnung
            self.ask()

    def test_direct_mode_records_cost_without_batch(self):
        with patch.dict(os.environ, {"CLAUDE_STAPEL": ""}), patch.object(claude_ai, "send", return_value=claude_ai.fake_answer(
                {"ok": True}, usage={"input_tokens": 100, "output_tokens": 10})) as send:
            self.assertEqual(self.ask()[0], {"ok": True})
        send.assert_called_once()
        row = self.ledger_rows()[0]
        self.assertEqual(row["batch"], "nein")
        self.assertEqual(row["modell"], "test")

    def test_month_summary(self):
        for when, usd_model in ((T0, claude_ai.HARD), (T0 - timedelta(days=30), claude_ai.HARD)):
            ai_stapel.record_cost(schritt="menu_sanity", lokal="finn", model=usd_model, batch=True, when=when,
                                  usage={"input_tokens": 1_000_000, "output_tokens": 0})
        summary = ai_stapel.month_summary("2026-12", self.ledger)
        self.assertEqual(summary["aufrufe"], 1)
        self.assertAlmostEqual(summary["usd"], 1.0)   # 1 Mio. Eingabe-Token Sonnet 5.5 = 2 $, im Stapel 1 $
        self.assertIn("Test / menu_sanity", summary["je_schritt"])


class MeldungTest(unittest.TestCase):
    def test_expired_batch_becomes_an_issue(self):
        import report_problems
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ai_batches.json"
            path.write_text(json.dumps({"stapel": {"msgbatch_9": {"status": "abgelaufen", "fertig_am": T0.isoformat(),
                                                                  "fehler": "nicht innerhalb von 24 Stunden fertig"}}}))
            found = report_problems.batch_problems([path], "wu", T0 + timedelta(hours=3))
            self.assertIn("wu:claude-stapel", found)
            self.assertIn("msgbatch_9", found["wu:claude-stapel"]["message"])
            self.assertEqual(report_problems.batch_problems([path], "wu", T0 + timedelta(days=3)), {})


class FinnStapelTest(StapelBasis, unittest.TestCase):
    def test_finn_reads_go_into_one_batch_and_do_not_count_as_failure(self):
        import hashlib
        import importlib.util
        import test_new_restaurants_import as finn_test
        spec = importlib.util.spec_from_file_location("finn_batch", Path(finn_test.__file__).with_name(
            "update_new_restaurants.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        from datetime import date
        monday = date(2026, 11, 16)
        image = bytes([255, 216, 255]) + (b"X" * 9000)
        html = finn_test.finn_fixture(monday.isocalendar().week, monday)
        previous = {}
        with patch.object(module.legacy, "safe_get", side_effect=lambda url, *a: html if url == module.FINN_URL else image):
            with self.assertRaises(claude_ai.StapelOffen):
                module.fetch_finn(monday, key="key", previous=previous,
                                  now=datetime(2026, 11, 16, 9, 0, tzinfo=module.TZ))
        ai_stapel.flush()
        # Zwei unabhängige Lesungen + zwei Lesungen der Zusatzangebote: ein Stapel, vier Anfragen.
        self.assertEqual(len(self.batches.created), 1)
        self.assertEqual(len(self.batches.created[0][1]), 4)
        variants = sorted(e["variante"] for e in json.loads(self.state.read_text())["anfragen"].values())
        self.assertEqual(variants, ["lesung-1", "lesung-2", "zusatz-1", "zusatz-2"])
        self.assertEqual(hashlib.sha256(image).hexdigest(), previous["last_attempt_sha256"])


class FreigabeStapelTest(StapelBasis, unittest.TestCase):
    """Freigabeprüfung als Stapel: wartende Karte bleibt beim alten Stand, Tagesdeckel je Karte."""

    def run_sanity(self, root, published):
        helper = tms.MenuSanityTests()
        with patch.object(sanity, "ROOT", root), patch.object(sanity, "REPORT", root / "data/report.json"), \
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}), \
                patch.object(sanity, "published_menu", return_value=helper.published(published)):
            report = sanity.run()
        ai_stapel.flush()
        return report

    def write_candidate(self, root, finn_rows):
        data = json.loads((root / "data/menus.json").read_text())
        data["restaurants"][0]["days"]["2026-11-16"] = [tms.meal(included_choices=[], description="")]
        data["restaurants"][1]["days"]["2026-11-16"] = finn_rows
        (root / "data/menus.json").write_text(json.dumps(data), encoding="utf-8")

    def test_waiting_review_keeps_published_menu_and_cap_holds_card_back(self):
        new_finn = [{"name": "Neues Finn Gericht", "price": 9.9, "category": "Fleisch"}]
        old_finn = [{"name": "Bisheriges Finn Gericht", "price": 9.5, "category": "Fleisch"}]
        tmp, root = tms.MenuSanityTests().two_restaurants(new_finn)
        with tmp:
            report = self.run_sanity(root, old_finn)
            # Beide Karten liegen im Stapel: online bleibt der letzte freigegebene Stand, keine Störung.
            self.assertEqual(sorted(report["waiting"]), ["finn", "mensa"])
            self.assertNotIn("withheld", report)
            live = {r["id"]: r for r in json.loads((root / "data/menus.json").read_text())["restaurants"]}
            self.assertEqual(live["finn"]["days"]["2026-11-16"], old_finn)
            status = json.loads((root / "status.json").read_text())
            self.assertEqual(status["sources"]["finn"]["state"], "review_pending")
            self.assertIsNone(status["sources"]["finn"]["content_sha256"])
            self.assertFalse(any(sanity.WITHHELD_MARK in p for p in status["problems"]))
            batch_id, requests = self.batches.created[0]
            self.assertEqual(len(requests), 2)   # je Karte eine Anfrage
            # Mensa besteht, Finns Prüfung scheitert zweimal: danach Tagesdeckel → zurückgehalten + Meldung.
            by_lokal = {e["custom_id"]: e["lokal"] for e in json.loads(self.state.read_text())["anfragen"].values()}
            for request in requests:
                if by_lokal[request["custom_id"]] == "mensa":
                    self.batches.outcome[request["custom_id"]] = ("succeeded",
                                                                  {"reviewed_restaurants": ["mensa"], "issues": []})
                else:
                    self.batches.outcome[request["custom_id"]] = ("errored", None)
            self.batches.finish(batch_id)
            self.new_run(60)
            self.write_candidate(root, new_finn)
            report = self.run_sanity(root, old_finn)
            self.assertEqual(sorted(report["waiting"]), ["finn"])   # zweiter Versuch für Finn
            self.assertIn("mensa", report["reviewed"])
            batch_id, requests = self.batches.created[-1]
            self.assertEqual(len(requests), 1)
            self.batches.outcome[requests[0]["custom_id"]] = ("errored", None)
            self.batches.finish(batch_id)
            self.new_run(60)
            self.write_candidate(root, new_finn)
            report = self.run_sanity(root, old_finn)
            self.assertEqual(sorted(report["withheld"]), ["finn"])
            self.assertIn("heute bereits 2-mal", " ".join(report["withheld"]["finn"]["issues"]))
            self.assertEqual(len(self.batches.created), 2)   # kein dritter Versuch am selben Tag
            status = json.loads((root / "status.json").read_text())
            self.assertEqual(status["sources"]["finn"]["state"], "withheld")
            self.assertTrue(any(sanity.WITHHELD_MARK in p for p in status["problems"]))
            live = {r["id"]: r for r in json.loads((root / "data/menus.json").read_text())["restaurants"]}
            self.assertEqual(live["finn"]["days"]["2026-11-16"], old_finn)


if __name__ == "__main__":
    unittest.main()
