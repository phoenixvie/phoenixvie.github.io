"""Störungsmeldung: genau ein Issue je anhaltender Störung, selbsttätiges Schließen, kein Lärm bei Netzfehlern."""
import json
import re
import sys
import unittest
from datetime import datetime

sys.dont_write_bytecode = True
import report_problems as report


class FakeGitHub:
    def __init__(self, issues=()):
        self.issues, self.calls = list(issues), []

    def __call__(self, method, path, fields=None):
        self.calls.append((method, path, fields))
        return self.issues if method == "GET" else None


def wels(state, message="", days=None, ident="ox"):
    return {"restaurants": [{"id": ident, "name": "OX", "url": "https://www.ox-wels.at/",
                             "days": days or {"2026-11-23": []}, "import": {"state": state, "message": message}}]}


class ReportProblemsTests(unittest.TestCase):
    def test_wu_reports_only_persistent_errors(self):
        status = {"sources": {
            "karmafood": {"state": "error", "consecutive_failures": 29, "note": "Karma Food: ungewöhnliches Enddatum",
                          "last_success": "2026-11-17T17:25:04+01:00"},
            "lia": {"state": "error", "consecutive_failures": 1, "note": "Zeitüberschreitung"},
            "finn": {"state": "not_published", "consecutive_failures": 0, "note": "noch nicht veröffentlicht"},
            "mensa": {"state": "cached", "consecutive_failures": 0}}}
        data = {"restaurants": [{"id": "karmafood", "name": "Karma Food", "url": "https://karmafood.at/x"}]}
        problems = report.wu_problems(status, data)
        self.assertEqual(list(problems), ["wu:karmafood"])
        self.assertEqual((problems["wu:karmafood"]["name"], problems["wu:karmafood"]["url"]), ("Karma Food", "https://karmafood.at/x"))
        self.assertIn("29 Abrufe", problems["wu:karmafood"]["detail"])

    def test_wels_reports_reader_failures_and_fallback_but_no_network_noise_or_old_weeks(self):
        self.assertEqual(list(report.wels_problems(wels("error", "ValueError: OX: keine Tage erkannt"))), ["wels:ox"])
        self.assertEqual(list(report.wels_problems(wels("fallback", "ValueError: OX: neue Form"))), ["wels:ox"])
        for state, message in (("error", "OSError: offline"), ("error", "HTTPError: 503 Server Error"),
                               ("not_published", "OX zeigt noch die Karte der Vorwoche"), ("ok", "")):
            self.assertEqual(report.wels_problems(wels(state, message)), {}, (state, message))

    def test_restaurants_without_any_menu_are_reported_from_tuesday_morning(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        at = lambda day, hour: datetime(2026, 11, day, hour, 0, tzinfo=ZoneInfo("Europe/Vienna"))
        week = {f"2026-11-{day}": [] for day in range(23, 28)}
        data = {"weekStart": "2026-11-23", "restaurants": [
            {"id": "inshaas", "name": "In's Haas", "url": "https://x", "days": dict(week),
             "import": {"state": "not_published", "message": "In's Haas zeigt 2026-11-16"}},
            {"id": "linde", "name": "Linde", "days": {**week, "2026-11-25": [{"name": "Schnitzel mit Reis"}]},
             "import": {"state": "ok", "message": ""}}]}
        self.assertEqual(report.wels_problems(data, at(23, 11)), {})                       # Montag: normal
        self.assertEqual(report.wels_problems(data, at(24, 7)), {})                        # Dienstag früh: noch still
        tuesday = report.wels_problems(data, at(24, 9))
        self.assertEqual(list(tuesday), ["wels:inshaas"])                                  # Linde hat eine Karte
        self.assertIn("keine Karte", tuesday["wels:inshaas"]["detail"])
        self.assertEqual(list(report.wels_problems(data, at(26, 9))), ["wels:inshaas"])    # Tageskarten bleiben still
        self.assertEqual(report.wels_problems(data, at(28, 9)), {})                        # Samstag: neue Woche
        self.assertEqual(report.wels_problems({**data, "weekStart": "2026-11-16"}, at(24, 9)), {})
        # WU: Saisonkarte und Dauerangebot haben bewusst keine Tageskarte; zurückgehaltene Freigabe wird gemeldet.
        wu = {"weekStart": "2026-11-23", "restaurants": [
            {"id": "gruenehuette", "name": "Grüne Hütte", "status": "not_published", "days": dict(week)},
            {"id": "losteria", "name": "L'Osteria", "status": "seasonal", "days": dict(week)},
            {"id": "mensa", "name": "Mensa", "status": "verified", "days": {day: [{"name": "x"}] for day in week}}]}
        status = {"sources": {"gruenehuette": {"state": "not_published", "note": "Grüne Hütte: Datumsüberschrift fehlt"},
                              "mensa": {"state": "withheld", "note": "doppeltes Gericht"}}}
        self.assertEqual(list(report.wu_problems(status, wu, at(23, 11))), ["wu:mensa"])
        found = report.wu_problems(status, wu, at(24, 9))
        self.assertEqual(sorted(found), ["wu:gruenehuette", "wu:mensa"])
        self.assertIn("Datumsüberschrift fehlt", found["wu:gruenehuette"]["message"])

    def test_one_issue_per_problem_and_closing_after_recovery(self):
        problems = report.wels_problems(wels("error", "ValueError: OX: keine Tage erkannt"))
        github = FakeGitHub()
        self.assertEqual(report.sync(problems, "wels", run=github), (["wels:ox"], []))
        fields = next(call[2] for call in github.calls if call[:2] == ("POST", "issues"))
        self.assertEqual((fields["title"], fields["labels[]"]), ("Import-Störung: OX (Wels)", "import-stoerung"))
        self.assertIn(report.marker("wels:ox"), fields["body"])
        self.assertIn("keine Tage erkannt", fields["body"])
        # Beim nächsten Lauf existiert das Issue schon: kein zweites.
        existing = FakeGitHub([{"number": 7, "body": fields["body"]}])
        self.assertEqual(report.sync(problems, "wels", run=existing), ([], []))
        self.assertEqual([call[0] for call in existing.calls], ["GET"])
        # Störung behoben: Issue wird geschlossen – aber nur im eigenen Bereich.
        recovered = FakeGitHub([{"number": 7, "body": fields["body"]}, {"number": 8, "body": report.marker("wu:karmafood")}])
        self.assertEqual(report.sync({}, "wels", run=recovered), ([], ["wels:ox"]))
        self.assertEqual([call[:2] for call in recovered.calls if call[0] != "GET"],
                         [("POST", "issues/7/comments"), ("PATCH", "issues/7")])
        self.assertEqual(recovered.calls[-1][2], {"state": "closed"})

    def test_owner_is_mentioned_once_and_only_after_24_hours(self):
        problems = report.wels_problems(wels("error", "ValueError: OX: keine Tage erkannt"))
        github = FakeGitHub()
        report.sync(problems, "wels", run=github)
        fields = next(call[2] for call in github.calls if call[:2] == ("POST", "issues"))
        self.assertNotIn("@", fields["body"].replace("import-stoerung", ""))              # neu: keine Mail
        issue = {"number": 7, "title": fields["title"], "body": fields["body"], "created_at": "2026-12-22T10:00:00Z"}
        at = lambda text: datetime.fromisoformat(text)
        young = FakeGitHub([issue])
        report.sync(problems, "wels", run=young, now=at("2026-12-23T10:59:00+01:00"))      # 23:59 Stunden
        self.assertEqual([call[0] for call in young.calls], ["GET"])
        old = FakeGitHub([issue])
        report.sync(problems, "wels", run=old, now=at("2026-12-23T11:01:00+01:00"))
        self.assertEqual([call[:2] for call in old.calls[1:]], [("PATCH", "issues/7"), ("POST", "issues/7/comments")])
        self.assertEqual(old.calls[1][2], {"title": "Import-Störung (failed): OX (Wels)"})  # Betreff der Mail
        self.assertIn("@phoenixvie", old.calls[2][2]["body"])
        # Scheitert die Erwähnung, gilt die Störung nicht als gemeldet.
        class NoComments(FakeGitHub):
            def __call__(self, method, path, fields=None):
                result = super().__call__(method, path, fields)
                if path.endswith("/comments"):
                    raise report.subprocess.CalledProcessError(1, "gh")
                return result
        lost = NoComments([issue])
        with self.assertRaises(report.subprocess.CalledProcessError):
            report.sync(problems, "wels", run=lost, now=at("2026-12-23T11:01:00+01:00"))
        self.assertEqual(lost.calls[-1][2], {"title": "Import-Störung: OX (Wels)"})
        # Danach keine zweite Mail; beim Schließen kein Kommentar und kein "failed" mehr im Titel.
        told = {**issue, "title": "Import-Störung (failed): OX (Wels)"}
        again = FakeGitHub([told])
        report.sync(problems, "wels", run=again, now=at("2026-12-26T11:01:00+01:00"))
        self.assertEqual([call[0] for call in again.calls], ["GET"])
        done = FakeGitHub([told])
        self.assertEqual(report.sync({}, "wels", run=done), ([], ["wels:ox"]))
        self.assertEqual(done.calls[1:], [("PATCH", "issues/7", {"title": "Import-Störung: OX (Wels)"}),
                                          ("PATCH", "issues/7", {"state": "closed"})])
        # Alte Issues mit Erwähnung im Text gelten als gemeldet.
        legacy = FakeGitHub([{**issue, "body": issue["body"] + " @phoenixvie"}])
        report.sync(problems, "wels", run=legacy, now=at("2026-12-26T11:01:00+01:00"))
        self.assertEqual([call[0] for call in legacy.calls], ["GET"])

    def test_card_waiting_for_the_claude_batch_is_no_problem(self):
        now = datetime.fromisoformat("2026-12-22T12:12:00+01:00")
        empty = {"2026-12-21": [], "2026-12-22": []}
        data = {"weekStart": "2026-12-21", "restaurants": [{"id": i, "name": i, "days": empty} for i in ("mensa", "finn", "lia")]}
        status = {"sources": {"mensa": {"state": "review_pending", "note": "Freigabeprüfung läuft"},
                              "finn": {"state": "ok", "note": "KI-Lesung wartet auf den Claude-Stapel"},
                              "lia": {"state": "not_published"}}}
        self.assertEqual(list(report.wu_problems(status, data, now)), ["wu:lia"])

    def test_standstill_of_the_whole_wu_import_is_reported_once_and_closed(self):
        now = datetime.fromisoformat("2026-12-18T14:00:00+01:00")
        self.assertEqual(report.wu_standstill({"checked_at": "2026-12-17T17:30:00+01:00"}, now), {})  # normale Nacht
        self.assertEqual(report.wu_standstill({}, now), {})
        problems = report.wu_standstill({"checked_at": "2026-12-17T10:31:00+01:00"}, now)
        self.assertEqual(list(problems), ["wels:wu-import-steht"])
        github = FakeGitHub()
        report.sync(problems, "wels", run=github)
        body = next(call[2] for call in github.calls if call[:2] == ("POST", "issues"))["body"]
        self.assertIn("Der gesamte WU-Import steht", body)
        self.assertIn("@phoenixvie", body)  # dauert schon über einen Tag: sofort melden
        self.assertIn("(failed)", next(call[2] for call in github.calls if call[:2] == ("POST", "issues"))["title"])
        # Der WU-Lauf lässt das Issue in Ruhe, der Wels-Lauf schließt es, sobald wieder importiert wird.
        issue = [{"number": 9, "body": body}]
        self.assertEqual(report.sync({}, "wu", run=FakeGitHub(issue)), ([], []))
        self.assertEqual(report.sync({}, "wels", run=FakeGitHub(issue)), ([], ["wels:wu-import-steht"]))

    def test_data_tests_never_block_the_import(self):
        folder = report.ROOT / "wu-lunch/scripts"
        workflow = (report.ROOT / ".github/workflows/wu-lunch-menus.yml").read_text(encoding="utf-8")
        self.assertIn("WU_TESTS_OHNE_LIVEDATEN", workflow)
        marked = [name for path in folder.glob("test_*.py")
                  for name in re.findall(r"@braucht_live_daten\n    def (\w+)", path.read_text(encoding="utf-8"))]
        self.assertGreaterEqual(len(marked), 4)
        for name in marked:  # jeder ausgenommene Test läuft im Workflow getrennt weiter
            self.assertIn("-k " + name, workflow)

    def test_dry_run_changes_nothing(self):
        github = FakeGitHub([{"number": 8, "body": report.marker("wels:old")}])
        report.sync(report.wels_problems(wels("fallback", "x")), "wels", run=github, dry_run=True)
        self.assertEqual([call[0] for call in github.calls], ["GET"])

    def test_workflows_run_the_report_after_every_import(self):
        for name, scope in (("wu-lunch-menus.yml", "wu"), ("wels-mittag.yml", "wels")):
            text = (report.ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
            self.assertIn(f"report_problems.py --scope {scope}", text, name)
            self.assertIn("issues: write", text, name)


if __name__ == "__main__":
    unittest.main()
