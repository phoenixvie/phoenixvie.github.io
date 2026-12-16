# WU Food – Betriebsstand der automatischen Läufe

Gedächtnis der Sitzung „⚙ WU Food – automatische Läufe“ (täglicher Import-Check werktags 09:47,
Leseübung mittwochs). Wird bei Bedarf aktualisiert. Stand: 16.12.2026.

## Stichproben der letzten Import-Checks (nächstes Mal andere Lokale nehmen)
- 07.12. Karma Food, Baschly
- 08.12. Glashaus, Das Campus
- 09.12. Zur Grünen Hütte, Naschmarkt Wels
- 10.12. Hannibal, Denns BioMarkt
- 11.12. Karma Food, Inshaas
- 14.12. Topf & Deckel, Im Turm
- 15.12. Mensa, Sorry Mama
- 16.12. Glashaus, Gösserbräu (dazu gezielt: Finn, Baschly, In's Haas, Topf & Deckel, Das Campus, Gasthaus Huber)
- Finn und Lia verlangen eine Browser-Bestätigung – nicht umgehen, nur vermerken.

## Offene Pull Requests (Zusammenführen nur nach ausdrücklicher Freigabe des Eigentümers)
- #PRNR (16.12.): Finn-Lesungen über den Tageswechsel behalten, solange nur die Freigabeprüfung wartet.
- Ältere offene PRs (#168, #151, #2, #1) stammen nicht aus diesen Läufen.

## Zuletzt zusammengeführt
- #143, #145, #146 (Leser, Leseübung), #157 (Baschly, Im Turm, Sellerieschnitzel),
  #163 (alle Claude-Aufrufe als Message Batch, Kostenbuch wu-lunch/data/metrics/api_kosten.csv,
  Tagesdeckel Freigabeprüfung 2× je Karte und Tag), #169 (Topf & Deckel werktags täglich neu lesen), #171 (In's Haas Aussetzer, Finn-Hinweise, Baschly neu lesen; 15.12.).

## Claude-API-Schlüssel (nur Namen, nie Werte)
- Secret ANTHROPIC_API_KEY = Schlüssel „wu-food-2“ im Arbeitsbereich „wu-food“ (40 $/Monat), seit 14.12. 13:46, funktioniert.
- Alle Schlüssel der Console beginnen mit „sk-ant-usr-“ – das ist normal, kein Fehlerhinweis.
- Ungenutzter Schlüssel „wu-food“ kann deaktiviert werden; „wu-food-github“ (Arbeitsbereich Default) erst abschalten,
  wenn wu-food-2 einige Tage sauber lief. Ein Schlüsselwert stand am 14.12. in einem Chat → beim Eigentümer offen,
  welcher es war; ggf. ersetzen (neuen anlegen, Secret tauschen, Lauf prüfen, dann alten deaktivieren).
- Kosten laut Kostenbuch: 0,09 $ (14.12.), 0,37 $ (15.12., davon Topf-Browserlesung 0,13 $), 16.12. bis 9 Uhr 0,05 $ (Leseübung). Stapel brauchen 1–2,5 Minuten.

## Offene Fragen an den Eigentümer
- Mensa am Feiertag: Wochenangebote ausblenden? (keine Antwort bisher)

## Technische Hinweise für Helfer
- Git-Historie am 7.12.2026 umgeschrieben: nur `git fetch` + `git checkout -B <zweig> origin/<zweig>`,
  kein `git pull --rebase`, kein Force-Push (wird verweigert). claude/arbeit nicht verwenden, je Lauf eigener Zweig
  claude/import-check-<datum>.
- `gh api` auf actions/* ist aus den Sitzungen gesperrt; Laufzeiten aus status.json / git log ablesen.
- Vor Tests `python3 -m pip install -q pymupdf`.
- Lia zeigt dieselben Gerichte wie das Finn-Wochenbild; KW 51 ohne Preis („Preis nicht bestätigt“), Lia-Seite selbst
  nur mit Browser-Bestätigung prüfbar (Finn-Bild nennt Hauptgericht 10,00 €).
- Seit 15.12. nachmittags kaum geplante GitHub-Läufe; Stapel-Ergebnisse warten dann bis zum nächsten Lauf (16.12. 07:00).
