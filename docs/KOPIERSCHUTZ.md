# Kopierschutz und Falle (WU Food, wufood.at)

Auftrag des Eigentümers 16.12.2026: „Schutz UND Fallen sollen in die anderen Projekte, wo es sinnvoll ist.“ Vorbild: mittagsmenueheute.at (Repository tischfinder-wien, `docs/KOPIERSCHUTZ.md`). Der KI-Schutz (robots.txt, `/.well-known/tdmrep.json`, Meta auf jeder Seite, Impressum „Nutzung der Inhalte“) ist immer an.

Diese Datei und die Skripte der Falle werden nicht auf wufood.at ausgeliefert (`_config.yml`, exclude). Achtung: Das Repository ist öffentlich, Name und Gerichte der Falle sind dort lesbar.

**Schalter:** `FALLEN_AN` in `wu-lunch/scripts/fallen.py`, Vorgabe **aus** (`False`). Danach `python3 wu-lunch/scripts/fallen.py` ausführen: bringt die Dateien auf den Stand des Schalters. `--pruefen` prüft nur (läuft auch im Test `test_fallen.py`). Einschalten erst nach dem Ja des Eigentümers.

## Was eingebaut ist (wirkt nur mit `FALLEN_AN = True`)

| Teil | Wo | Was es tut |
|---|---|---|
| Kontrolleintrag | `FALLE` in `fallen.py` | erfundenes Lokal **„Krieauer Suppenkuchl“** (Krieau, 1020 Wien) mit den Gerichten **„Kürbis-Grießnockerlsuppe mit Kernöl-Schaum“** und **„Krieauer Erdäpfel-Stelze mit Kren-Rahmkraut“**. Steht nur auf der Fallen-Seite (sichtbar und als JSON-LD `Restaurant`/`Menu`). |
| Nicht in den Menüdaten | `menus.json`, `data.js`, Supabase, `restaurant-contact.json` | bewusst **kein** Kontrolleintrag: diese Daten lesen Webseite, Verwaltung und die schon installierten Apps (ältere Fassungen ohne Filter) direkt, und die Import-Läufe schreiben sie täglich neu. Unsichtbarkeit wäre dort nicht sicher. |
| Bot-Falle | versteckter Link im Fuß von `wu-lunch/index.html` (`hidden`, `aria-hidden="true"`, `tabindex="-1"`, `rel="nofollow"`) → `/wu-lunch/lokal/krieauer-suppenkuchl/`; Pfad in robots.txt allen verboten | Seite noindex, Text „Kontrolleintrag – gibt es nicht“. Programme, die robots.txt missachten und Seiten absaugen, übernehmen das Lokal. |
| Sperre | – | **nicht möglich**: GitHub Pages, kein eigener Server und kein Speicher. Abrufe der Falle werden nicht gespeichert, darum ist auch kein Abschnitt in der Datenschutzerklärung nötig. |
| Wächter | `wu-lunch/scripts/kopier_waechter.py` | ohne Schalter Trockenlauf (keine Kosten). `--live`: Google-Suche über DataForSEO nach Name und Gerichten (≈ 0,006 $ je Lauf), schreibt `wu-lunch/data/kopierschutz.json`, Ende mit Code 3 bei neuem Fund. **Nicht eingeplant.** |

Name und Gerichte nie ändern (sonst passen alte Beweise nicht mehr), nur ergänzen.

Grenzen: Wer nur `menus.json` oder die App-Daten abgreift, übernimmt die Falle nicht. Wer kopierte Menüs nur in einer App oder hinter einem Login zeigt, bleibt unentdeckt.

## Für den Livegang nötig

1. Ja des Eigentümers (im LOG von domain-portfolio vermerken).
2. `FALLEN_AN = True`, `python3 wu-lunch/scripts/fallen.py`, Tests (`python3 -m unittest discover -s wu-lunch/scripts -p 'test_*.py'`), auf `main` zusammenführen (GitHub Pages veröffentlicht von selbst).
3. Prüfen: robots.txt enthält `Disallow: /wu-lunch/lokal/krieauer-suppenkuchl/`, die Fallen-Seite zeigt „Kontrolleintrag – gibt es nicht“, auf der Startseite ist nichts zu sehen.
4. Wächter wöchentlich einplanen (`python3 wu-lunch/scripts/kopier_waechter.py --live`), erst nach Freigabe der Kosten.

## Bei einem Fund

1. **Beweis sichern**: Seite im Internet-Archiv sichern (web.archive.org/save/…), Bildschirmfoto mit Datum, Quelltext speichern; dort nach „Krieauer Suppenkuchl“ und den Gerichten suchen.
2. **Betreiber feststellen**: Impressum der Seite, sonst Domain-Abfrage (nic.at bzw. whois) und Hosting-Firma.
3. **Aufforderung an den Betreiber**, Frist 7 Tage (schickt der Eigentümer), dann **Meldung an die Hosting-Firma**, dann **Antrag bei Google** (support.google.com/legal), zuletzt Anwalt (Datenbankrecht §§ 76c ff. UrhG, § 1 UWG).

Vorlagen A (Betreiber), B (Hosting-Firma) und C (Google): im Vorbild `tischfinder-wien/docs/KOPIERSCHUTZ.md`; dort „mittagsmenueheute.at“ durch „WU Food (wufood.at)“, den Link zu den Nutzungsbedingungen durch https://wufood.at/wu-lunch/impressum.html#nutzung und die Kontaktadresse durch die aus dem Impressum ersetzen.
