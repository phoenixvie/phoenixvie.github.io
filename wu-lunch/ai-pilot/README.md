# Gemeinsamer KI-Leser

`ai_direct.py` enthält Aufruf, Antwortschema und Prüfungen für die Claude API. Der Import nutzt diese Datei
(Mensa, Finn, Topf & Deckel, Reparatur). Der Ordnername stammt vom Vergleichstest im November 2026.

- `source/`: Text und Prüfsumme des zuletzt gesicherten Mensa-PDF (Workflow `wu-lunch-mensa-pdf.yml`)
- `results/`: entsteht nur während eines Imports (letzte Mensa-Lesung zur Fehlersuche), nicht im Repository
- Tests ohne Netz und ohne Kosten: `python -m unittest discover -s wu-lunch/ai-pilot -p 'test_*.py'`

Am 23.12.2026 entfernt, weil im Betrieb nicht mehr nötig: der KI-Vergleich von Hand samt Ergebnisseite, die
Stapel-Probe und die Browserdiagnose für Topf & Deckel. Ablauf und Regeln stehen in `../IMPORT.md` und `../AI-REPAIR.md`.
