# WU Lunch – automatisierte Qualitätskontrolle und KI-Reparatur

## Betriebsmodus (Stand: 9. November 2026; 11 Restaurants)

Wann geprüft wird, steht seit 17. November 2026 in `IMPORT.md` (Taktgeber zum
Wochenstart plus Auffangnetz nach GitHub-Zeitplan); die früheren festen
Zeitfenster gelten nicht mehr.
Nach den Parsern prüft Mensa bei jedem freigegebenen Lauf das Original-PDF.
Danach folgen Finn/Karma, der Topf-Browserimport (nach Bedarf, nicht mehr nach
Uhrzeit) und der Restaurant-Repair-Agent. Die zusätzliche 11-Uhr-Sperre für
Mensa entfällt.

Mensa lädt die Originaldatei bei jeder Prüfung erneut. Ein erfolgreicher Cache
gilt nur für denselben PDF-Hash, dieselbe Woche, Prüfversion und unveränderte
veröffentlichte Gerichte. Nur dann entfällt der bezahlte Modellaufruf. Finn
prüft ebenfalls die Bildbytes und nicht nur die Bild-URL. Fehlgeschlagene
Versuche sind pro Inhalt/Prüfversion/Woche auf einen Versuch am Tag begrenzt.

Mensa bekommt zusätzlich zum Original-PDF wörtliche Zelltexte und gemessene
Tabellenlinien. Zusammengeführte Wochenzeilen dürfen nicht anhand der
horizontalen Textposition einzelnen Tagen zugeordnet werden. Die Freigabe
kontrolliert Tageszellen, Wochenangebote, Preise und Aufpreise sowie die
Vollständigkeit. Unklare Zuordnung bleibt gesperrt. Original und KI-Kandidat
stehen 14 Tage im Actions-Artefakt `mensa-source-and-candidate` bereit.

`data/mensa-ai-candidate.json` hält die unveränderte Modellantwort getrennt von
den veröffentlichten Menüs. Sie wird nur bei passender Woche, Quell-URL,
Datei-Prüfsumme, Modell- und Extraktionsversion erneut verwendet und durchläuft
die vollständige aktuelle Freigabeprüfung. Das spart erneute Modellaufrufe bei
reinen Prüferkorrekturen. Ein Kandidat ist niemals allein eine Freigabe.
Niedrige Konfidenz ist nur bei ausdrücklich unbestimmten Originalhinweisen
(„laut Aushang“, „Stop Food Waste Day“ ohne Speise/Preis) zulässig; konkrete
unsichere Gerichte bleiben gesperrt. Fehlende Speisen oder Preise werden nicht
ergänzt. Der bedingte Smart-Menü-Tarif ist ein eigener Eintrag für den „Deal des
Tages“, kein Aufpreis/Gratis-Upgrade zu jedem Hauptgericht.

Der Agent ruft die vorhandene `ai-pilot/ai_direct.py`-Extraktion mit den direkt
heruntergeladenen Originalquellen auf. Er verwendet die GitHub-Actions-Secret
`ANTHROPIC_API_KEY` (Claude API von Anthropic) und für Reparaturen das starke
Modell (siehe „Modellwahl und Kosten“). **Ohne Secret werden keine KI-Anfragen
durchgeführt**; der reguläre Import bleibt bestehen, und die fehlende Prüfung wird
wie jede andere Störung gemeldet.

### Behandlung aller elf Restaurants

| Restaurant | Primärer Abruf | KI und Repair |
| --- | --- | --- |
| Mensa | Original-PDF | `scripts/update_mensa_ai.py` prüft das PDF separat |
| Topf & Deckel | Playwright (alle fünf Tabs) | Browser-Import; KI-Audit zeigt offene Probleme, keine HTML-Tab-Fantasie |
| Lia | HTML-Parser | KI prüft und ergänzt ausschließlich direkt belegte Preise |
| Das Campus | HTML-Parser | KI prüft und ergänzt ausschließlich direkt belegte Preise |
| Glashaus | HTML-Parser | KI prüft und ergänzt ausschließlich direkt belegte Preise |
| Grüne Hütte | HTML-Parser | KI prüft und ergänzt ausschließlich direkt belegte Preise |
| Baschly | Zwei Produktseiten | KI prüft; nur bestätigte Preise automatisch ergänzbar |
| L’Osteria | Saisonkarte | KI-Vergleich; keine automatische Umschreibung der Saisonkarte |
| Oma Küche | Wiederkehrendes Angebot/Foto | Datenqualität überwachen; Foto-/Aushangpreise erfordern manuellen Beleg |
| Karma Food (Messe/Prater) | Datierte HTML-Tage und offizielle Preis-PDF | HTML/PDF-Abgleich, getrennte Hauptgericht-/Special-/Lunch-Combo-Preise; keine Veröffentlichung für falsche Woche |
| Finn | Offizielle Shopify-Wochenkarte als Bild | Erst richtige ISO-KW, Bildversion und Datum prüfen; dann zwei unabhängige Bildanalysen mit kompletter Übereinstimmung, sonst keine Veröffentlichung |

Pro normalem Lauf werden höchstens **sieben** HTML-Restaurants mit der KI analysiert.
Dringende Fehler werden priorisiert, wiederkehrende Fehler rotiert, übrige Quellen
stichprobenartig geprüft. Mensa, Topf & Deckel, Karma Food und Finn folgen ihren dedizierten Abläufen;
die kostenpflichtigen Mensa-PDF-Aufrufe sind an neue/geänderte Originaldateien
oder eine geänderte Prüfversion gebunden. Die Campus-Tarife 13,90 € (Fleisch)
und 12,90 € (vegetarisch) sind ausdrücklich Betreiberangaben (`admin_tariff`).

### Automatische Änderung – bewusst eng begrenzt

Ein bestehendes Gericht mit `price: null` darf **nur** dann einen Preis erhalten,
wenn *alle* Prüfungen erfüllt sind:

1. Exakter Restaurant-, Tages-, Gerichts- und Portionsabgleich.
2. Echte, vollständig abgerufene und unveränderte offizielle HTML-Quelle.
3. Von der KI benanntes Zitat steht normalisiert **wörtlich** im Quelltext.
4. Zitat nennt das konkrete Gericht und genau **einen** eindeutigen EUR-Preis;
   nicht bloß einen allgemeinen, möglicherweise fremden Tarif.
5. Gültigkeit der Kalenderwoche wird **unabhängig von der KI** aus dem Original
   oder über einen Parser mit eigener Datumsprüfung festgestellt.
6. Keine Duplikate, kein existierender bestätigter Preis, keine
   unklaren Modellwarnungen; Schema und Menüoptionen bleiben intakt.

Quelle, Textbeleg, Quell-Hash und Prüfungstyp werden im Gericht protokolliert.
Der nachgelagerte Standardparser übernimmt dokumentierte Preise bei
`price: null` nicht erneut als `null` (gleiches Datum, gleicher Name).
Eine neue **explizite** Preisangabe aus der offiziellen Quelle hat Vorrang.

Alles andere ist **nur Diagnostik**: neue Gerichte, fehlende Wochentage,
abweichende Preise, Suppen, Salate, Inklusivleistungen, Saisonkarten,
Fotos und Layoutänderungen werden **nicht** auf Basis einer einzelnen
KI-Antwort in der Live-Datenbank geändert. Bei unklaren Ergebnissen
bleibt die aktuelle Woche erhalten; eine alte Woche wird nicht umetikettiert.

### Reports

- `wu-lunch/status.json`: `ai_repair` mit letztem Datum, Modell,
  Aktion, Anzahl Ergänzungen und etwaigem Fehler; bestehende
  `sources`-Fehlerhistorie bleibt unverändert.
- `wu-lunch/data/repair-report.json`: letzter detaillierter Lauf,
  erkannte Probleme, KI-/Parser-Differenzen, geprüfte Quellen-Hashes,
  Reparaturen und Tokenverbrauch (nur öffentliche Speisekarten).
- Die bestehenden Warnungen bleiben aktiv; insbesondere `source_error`,
  fehlende Preise und Tage.
- Automatische Codeänderungen oder selbstständige GitHub-PR-Merges
  erfolgen **nicht**. Für echte Parserdefekte ist ein separat getesteter
  und freigegebener Patch erforderlich.

### Tests und manueller Betrieb

Offline-Tests:

```bash
pip install -r wu-lunch/requirements.txt
python -m unittest discover -s wu-lunch/scripts -p 'test_*.py' -v
```

Ein bestimmtes Restaurant prüfen (kostet bei HTML eine Modellanfrage):

```bash
ANTHROPIC_API_KEY=... python wu-lunch/scripts/repair_menus_ai.py --restaurant lia --max-calls 1
```

Alle elf im Bericht prüfen (höchstens sechs reguläre HTML-KI-Analysen,
die anderen folgen dem PDF-/Browser-/Aushangpfad):

```bash
ANTHROPIC_API_KEY=... python wu-lunch/scripts/repair_menus_ai.py --restaurant all --max-calls 9
```

**Grenze:** Eine exakt wiedergefundene Textpassage beweist nicht jede visuelle
Tabellen- oder Preiszuordnung. Deshalb veröffentlicht der Agent nicht
ungeprüft vollständige Menükarten. Unabhängige stichprobenartige Sichtkontrollen
bleiben sinnvoll. Kosten/Qualität anhand realer Läufe kontrollieren,
bevor der Einsatz ausgeweitet wird.

### Häufigere Montagsprüfungen

- **Überholt (17.11.2026):** Die hier früher genannten festen Fenster (Mo 06:15–18:15, Di–Fr 08:15–12:15) wurden von GitHub in der Praxis nicht eingehalten – geplante Läufe starteten nur etwa zweimal täglich und rund acht Stunden verspätet. Aktueller Ablauf: `IMPORT.md`.
- Die Quellen werden mehrfach abgefragt, **KI nicht automatisch in jedem Lauf**: Finn nur bei neuem eindeutig aktuellem Bild; Mensa-KI nur bei neuem/geändertem PDF. Eine gescheiterte KI-Lesung wird am selben Tag höchstens einmal wiederholt (frühestens nach 60 Minuten).
- Vorab veröffentlichte Menüs der *Folgewoche* werden nicht der laufenden Woche zugewiesen. Das ist bei Karma Food am Freitag, 06.11.2026 bereits vorgekommen (09.–13.11.2026).

### Modellwahl und Kosten (Umstellung auf die Claude API, 6.12.2026)

Seit 6.12.2026 laufen alle KI-Schritte über die Claude API von Anthropic (vorher OpenAI;
dort scheiterten die Aufrufe mit HTTP 401). Gemeinsamer Zugang: `scripts/claude_ai.py`.
Die Modellnamen stehen an **einer** Stelle: `scripts/ai-models.json` (Python und Node lesen sie).

Grundsatz des Eigentümers: **sparsam, aber die Ergebnisse müssen sehr gut sein.** Gespart wird über
Caching, keine doppelten Aufrufe und nur geänderte Karten – nicht über schwächere Modelle.

| Rolle | Modell | Verwendet für |
| --- | --- | --- |
| `schwierig` | Claude Sonnet 5.5 | alles, was Karten liest oder prüft: Mensa-PDF mit Korrekturrunden, HTML-Reparatur (`repair_menus_ai.py`), Finn-Wochenbild (zwei unabhängige Lesungen), Topf-Kontrolllesung, Plausibilitätsprüfung vor der Freigabe (`menu_sanity.py`), Wels-KI-Leser, KI-Pilot |
| `einfach` | Claude Haiku 5.5 | nur die Übersetzung ins Englische und deren Prüfung – am 6.12.2026 an 16 echten Gerichten mit Sonnet verglichen: gleichwertige Ergebnisse |

- **Prompt-Caching:** Die gleichbleibenden Anweisungen werden bei jedem Aufruf gecacht. Bei der
  Mensa wird zusätzlich die Originalquelle (PDF und Layout-Messung) gecacht, sodass eine
  Korrekturrunde sie zum Zehntel des Preises wiederverwendet (im Probelauf bestätigt).
- **Denktiefe:** Übersetzung mit niedriger, Kartenlesen mit mittlerer Stufe (Kosten vs. Gründlichkeit).
- **Ablehnungen:** Bei Einzelaufrufen (nur noch KI-Pilot und Wels-Probelauf) beantwortet der Dienst eine
  abgelehnte Anfrage automatisch mit einem Ersatzmodell. Im Stapel gibt es diese Weiterleitung nicht: Eine
  Ablehnung gilt als gescheiterte Lesung (keine Veröffentlichung) und wird im Rahmen des Tagesdeckels neu gefragt.
- **Fehlender oder ungültiger Schlüssel:** Die Skripte brechen nicht ab, sondern vermerken
  „ANTHROPIC_API_KEY fehlt …“ bzw. bei HTTP 401 „Anthropic-Schlüssel abgelaufen – neuen Schlüssel
  ins Secret ANTHROPIC_API_KEY eintragen“ im Status (der aktuelle Schlüssel läuft am 5.1.2027 ab); daraus entsteht wie bisher ein Issue
  mit dem Etikett `import-stoerung`. Neue Menüs gehen dann nicht ungeprüft live.

**Grobe Monatsschätzung** (Listenpreise in US-Dollar je Million Token: Sonnet 5.5 2 $ Eingabe /
10 $ Ausgabe, Haiku 5.5 0,10 $ / 0,50 $; Mengen aus den Läufen im November 2026):

| Schritt | Annahme pro Monat | ca. Kosten |
| --- | --- | --- |
| Mensa-PDF (Sonnet) | ~4 neue PDFs × bis 3 Aufrufe à ~15 000 Eingabe- / ~10 000 Ausgabe-Token (inkl. Denken); Korrekturen lesen das PDF aus dem Cache | 2–4 $ |
| HTML-Reparatur (Sonnet) | ~50 Aufrufe à ~20 000 / ~6 000 Token (höchstens 7 je Lauf, nur bei geänderter Quelle) | 4–8 $ |
| Plausibilitätsprüfung (Sonnet) | ~30–60 Läufe mit geänderten Karten à ~30 000 / ~4 000 Token | 3–6 $ |
| Topf-Kontrolllesung (Sonnet) | ~8–12 geänderte Wochenstände à ~50 000 / ~10 000 Token | 2–3 $ |
| Finn-Bild (Sonnet) | ~4 Wochen × 4–5 Aufrufe | 1–2 $ |
| Wels-KI-Leser (Sonnet) | nur bei Leser-Störung, ~10 Aufrufe | < 1 $ |
| Übersetzung (Haiku) | einige kurze Stapel täglich | < 1 $ |
| **Summe** | | **etwa 13–25 $ im Monat**, Obergrenze bei vielen Störungen/Wiederholungen ~35 $ |

**Guthaben (Stand 6.12.2026):** 95,38 $, davon 91,05 $ Aktionsguthaben bis 29.12.2026 – das reicht für
Dezember gut. Danach bleiben 4,31 $ (Auto-Aufladen aus); das deckt nur wenige Tage. **Vor Jahresende
aufladen**, sonst scheitern die KI-Schritte ab etwa Anfang Jänner (Meldung „Claude API HTTP 400 …
credit balance“ im Issue) und neue Menüs werden nicht freigegeben.

Die tatsächlichen Werte stehen je Aufruf im Feld `usage` der Berichte (`input_tokens`,
`output_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`) und in der
Kostenübersicht der Anthropic-Konsole; ein Ausgabenlimit dort ist empfehlenswert.

### Message Batches, Kostenbuch und Tagesdeckel (seit 14.12.2026)

Auftrag des Eigentümers: **alle** Claude-Aufrufe als Message Batch (halber Preis). Umgesetzt in
`scripts/ai_stapel.py` (Python) und `scripts/claude_stapel.mjs` (Übersetzung); eingeschaltet über
`CLAUDE_STAPEL=an` in den Workflows. Nur der manuelle KI-Pilot und der Wels-Probelauf fragen weiter einzeln.

- **Ablauf:** Ein Lauf legt jede fällige Anfrage in einen Stapel und speichert Stapel-ID und Eingabe-Hash
  (`data/ai_batches.json`; Wels `ai_batches_wels.json`, Übersetzung `ai_batches_english.json`, Leseübung
  `practice/ai_batches.json`). Der nächste Lauf holt fertige Stapel ab; dieselbe Eingabe bekommt dann die
  gespeicherte Antwort und durchläuft **genau dieselben Prüfungen** wie früher (Wochen-, Zitat-, Preis-,
  Doppelprüfung, Freigabeprüfung). Bis dahin bleibt der zuletzt freigegebene Stand online; eine neue Karte
  erscheint erst nach bestandener Prüfung – also meist ein bis zwei Läufe (1–2 Stunden) später als bisher.
  Mehrstufige Lesungen (Mensa-Korrekturrunde, dritte Finn-Lesung, Freigabeprüfung danach) brauchen je Stufe
  einen weiteren Lauf.
- **Nie doppelt bezahlt:** Der Hash umfasst die ganze Anfrage (bzw. bei Topf & Deckel und der Freigabeprüfung
  den Karteninhalt). Gleiche Eingabe = keine neue Anfrage, auch wenn ein abends abgeschickter Stapel erst nach
  Mitternacht fertig wird. Eine Antwort gilt an dem Tag, an dem sie zuerst genutzt wird; besteht sie eine
  Prüfung nicht, wird sie – wie bisher – frühestens am nächsten Tag neu gefragt. Bewusst getrennte Lesungen
  (Finn: zwei unabhängige Lesungen) tragen eine eigene „Variante“.
- **Prompt-Caching** bleibt: gleicher Anweisungsteil vorn, im Stapel mit 1 Stunde Lebensdauer.
- **Störungen:** Liefert ein Stapel einen Fehler oder ist er nach 24 Stunden nicht fertig, gilt die Anfrage
  als gescheitert – wie früher ein Fehler der Direktabfrage (gleiche Meldung als Issue). Je Eingabe höchstens
  zwei Versuche am Tag; ein nie fertiger Stapel erzeugt zusätzlich das Issue „Claude-Stapel“.
- **Tagesdeckel der Freigabeprüfung:** je Karte (Lokal + Woche + Inhalt) höchstens 2 Prüfungen am Tag. Danach
  bleibt die Karte zurückgehalten und es entsteht bzw. bleibt die Meldung „Freigabe zurückgehalten“ mit dem
  Text „heute bereits 2-mal an Claude geschickt … neuer Versuch erst morgen oder bei geänderter Karte“.
  Eine Prüfung, die nur auf den Stapel wartet, ist **keine** Störung (Zustand `review_pending`, keine Meldung).
- **Stapeldauer:** steht je Stapel in der Zustandsdatei (`dauer`, Minuten) und im Lauf-Protokoll
  („Claude-Stapel … fertig nach … Minuten“). Laut Anthropic meist unter einer Stunde, höchstens 24 Stunden.
  Eine echte Messung ohne Veröffentlichung: `python wu-lunch/scripts/ai_stapel.py probe` mit eigenem Schlüssel
  (2 kleine Anfragen, deutlich unter 0,01 $).

**Kostenbuch** `data/metrics/api_kosten.csv` – je abgeschlossenem Aufruf eine Zeile: Zeit (UTC), Workflow,
Schritt, Lokal, Modell, batch ja/nein, Eingabe-, Ausgabe-, Cache-Lese- und Cache-Schreib-Token und die
geschätzten US-Dollar (Listenpreise aus `scripts/ai-models.json`, im Stapel halber Preis). Es wird mit dem
normalen Daten-Commit veröffentlicht; mehrere Workflows hängen an dieselbe Datei an (`.gitattributes`:
`merge=union`). Fehlgeschlagene Stapel-Anfragen kosten nichts und stehen nicht drin.

**Monatssumme auslesen:**

```bash
python3 wu-lunch/scripts/ai_stapel.py summe 2026-12
# Claude-API 2026-12: 412 Aufrufe, geschätzt 9.84 $
#   WU Lunch – Speisepläne aktualisieren / menu_sanity: 120 Aufrufe, 3.10 $
#   ...
# Stapeldauer (letzte 57): Median 6.5 min, längste 41.0 min
```

Ohne Python: die CSV in einer Tabellenkalkulation öffnen, nach Monat in der Spalte `zeit` filtern und die
Spalte `usd_geschaetzt` summieren. Einmal im Monat mit der Kostenübersicht in platform.claude.com vergleichen
(die Schätzung kennt keine Sonderpreise, z. B. Haiku über 100 000 Eingabe-Token).

**Erwartete Ersparnis:** Die Token-Preise halbieren sich für alle Workflow-Aufrufe; bei bisher 1–3 $ am Tag
also etwa 0,5–1,5 $ am Tag (rund 15–45 $ im Monat weniger). Der Cache mit 1 Stunde Lebensdauer kostet beim
Schreiben etwas mehr, wird aber bei Korrekturrunden und Folgeprüfungen öfter getroffen.
