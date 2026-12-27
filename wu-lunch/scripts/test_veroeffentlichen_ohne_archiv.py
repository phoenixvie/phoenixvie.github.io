"""Ein gestörtes Archiv darf das Veröffentlichen der Menüs weder verhindern noch aufhalten."""
import http.server
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github/workflows/wu-lunch-menus.yml").read_text(encoding="utf-8")
STEPS = re.split(r"\n(?=      - )", WORKFLOW[WORKFLOW.index("\n  update:") if "\n  update:" in WORKFLOW else 0:])


def step(text):
    return next(part for part in STEPS if text in part.split("\n        run:")[0])


class ArchiveNeverBlocksPublishing(unittest.TestCase):
    def test_side_steps_before_publishing_are_bounded_and_optional(self):
        for name in ("Geprüfte Wochenkarte ins Admin-Archiv sichern", "Verwendete Originalquellen bei Menüänderung",
                     "Tatsächliche Abrufe und Datenänderungen", "Mensa-Original und KI-Kandidat"):
            self.assertIn("continue-on-error: true", step(name))
            self.assertRegex(step(name), r"timeout-minutes: \d\n")
        self.assertRegex(step("Topf Wochenkarte – Browser"), r"timeout-minutes: \d+\n")

    def test_half_written_line_does_not_stop_the_log(self):
        import source_archive
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(source_archive, "STAGING", Path(folder)):
            Path(folder, "requests.jsonl").write_text('{"a": 1}\n{"b": ', encoding="utf-8")
            self.assertEqual(source_archive.requests(), [{"a": 1}])

    @unittest.skipUnless(shutil.which("jq") and shutil.which("curl"), "jq oder curl fehlt")
    def test_large_week_reaches_the_archive_completely(self):
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(201)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        script = textwrap.dedent(step("Geprüfte Wochenkarte ins Admin-Archiv sichern").split("run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder, "wu-lunch/data")
            data.mkdir(parents=True)
            (data / "menus.json").write_text('{"weekStart":"2026-12-28","x":"' + "ä" * 100_000 + '"}', encoding="utf-8")
            env = {"PATH": os.environ["PATH"], "GITHUB_SHA": "probe", "SUPABASE_SERVICE_ROLE_KEY": "probe",
                   "SUPABASE_URL": f"http://127.0.0.1:{server.server_port}"}
            result = subprocess.run(["bash", "-c", script], cwd=folder, env=env, capture_output=True, text=True, timeout=30)
        server.shutdown()
        server.server_close()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(len(seen[0]), 200_000)


if __name__ == "__main__":
    unittest.main()
