# WU Food – Betriebsstand der automatischen Läufe

Gedächtnis der Sitzung „⚙ WU Food – automatische Läufe“ (täglicher Import-Check werktags 09:47,
Leseübung mittwochs). Wird bei Bedarf aktualisiert. Stand: 16.12.2026 abends (Übergabe an die neue Sitzung für die automatischen Läufe).

## Stichproben der letzten Import-Checks (nächstes Mal andere Lokale nehmen)
- 07.12. Karma Food, Baschly
- 08.12. Glashaus, Das Campus
- 09.12. Zur Grünen Hütte, Naschmarkt Wels
- 10.12. Hannibal, Denns BioMarkt
- 11.12. Karma Food, Inshaas
- 14.12. Topf & Deckel, Im Turm
- 15.12. Mensa, Sorry Mama
- 16.12. Glashaus, Gösserbräu
- 17.12. La lina, OX
- Finn und Lia verlangen eine Browser-Bestätigung – nicht umgehen, nur vermerken.

## Offene Pull Requests (Zusammenführen nur nach ausdrücklicher Freigabe des Eigentümers)
- #209 (App-Links im Fuß, Entwurf) und #210 (Meet to eat: tägliches Aufräumen, SQL) – warten auf Freigabe.
- #168, #2 und #1 sind überholt; Schließen ist dem Eigentümer vorgeschlagen.

## Zuletzt zusammengeführt
- 22.12. (Freigabe des Eigentümers „Alle neun zusammenführen“): #151, #174, #175, #176, #178, #207, #208, #211, #213.
- #143, #145, #146 (Leser, Leseübung), #157 (Baschly, Im Turm, Sellerieschnitzel),
  #163 (alle Claude-Aufrufe als Message Batch, Kostenbuch wu-lunch/data/metrics/api_kosten.csv,
  Tagesdeckel Freigabeprüfung 2× je Karte und Tag), #169 (Topf & Deckel werktags täglich neu lesen), #171 (In's Haas Aussetzer, Finn-Hinweise, Baschly neu lesen; 15.12.).

## Claude-API-Schlüssel (nur Namen, nie Werte)
- Secret ANTHROPIC_API_KEY = Schlüssel „wu-food-2“ im Arbeitsbereich „wu-food“ (40 $/Monat), seit 14.12. 13:46, funktioniert.
- Alle Schlüssel der Console beginnen mit „sk-ant-usr-“ – das ist normal, kein Fehlerhinweis.
- Ungenutzter Schlüssel „wu-food“ kann deaktiviert werden; „wu-food-github“ (Arbeitsbereich Default) erst abschalten,
  wenn wu-food-2 einige Tage sauber lief. Ein Schlüsselwert stand am 14.12. in einem Chat → beim Eigentümer offen,
  welcher es war; ggf. ersetzen (neuen anlegen, Secret tauschen, Lauf prüfen, dann alten deaktivieren).
- Kosten laut Kostenbuch: 0,09 $ (14.12.), 0,09 $ (15.12.). Stapel brauchen 1–2,5 Minuten.

## Offene Fragen an den Eigentümer
- Mensa am Feiertag: Wochenangebote ausblenden? (keine Antwort bisher)
- 16.12.: Eigentümer gebeten, den WU-Import „WU Lunch – Speisepläne aktualisieren“ von Hand zu starten (Lauf seit 07:00 ausgeblieben, Stapel-Ergebnisse warteten). Rückmeldung offen.
- Leseübung 16.12.: Punktestand Woche 14.12. 12/14 (vorher 11/14); 23.11. 14/16, 30.11. 12/15, 7.12. 8/12.
- Leseübung 23.12.: Punktestand Woche 21.12. 13/15 (vorher 9/15), ältere Wochen unverändert. Offen: Adler Zirl (PDF verwürfelt), Eckel (Zeitraum fehlt im Ausschnitt, seit fünf Wochen).
- Leseübung 30.12.: Woche 28.12. 8/10 (vorher 7/10; fünf weitere Lokale zeigen noch die alte Karte), ältere Wochen unverändert. In #229 ergänzt. Eckel durch Gasthaus Karlich ersetzt.

## Technische Hinweise für Helfer
- Git-Historie am 7.12.2026 umgeschrieben: nur `git fetch` + `git checkout -B <zweig> origin/<zweig>`,
  kein `git pull --rebase`, kein Force-Push (wird verweigert). claude/arbeit nicht verwenden, je Lauf eigener Zweig
  claude/import-check-<datum>.
- `gh api` auf actions/* ist aus den Sitzungen gesperrt; Laufzeiten aus status.json / git log ablesen.
- Vor Tests `python3 -m pip install -q pymupdf`.
