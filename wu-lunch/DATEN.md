# Datendateien von WU Food (Stand 23.12.2026)

Eine Datei, ein Zweck. Alle Dateien schreibt der Import auf GitHub Actions; von Hand nur, wo es dabeisteht.

| Datei | Inhalt | Herkunft | Geschrieben von |
|---|---|---|---|
| `data/menus.json` | Menüs der laufenden Woche, **maßgeblich** für Webseite und App | eigene Webseiten der Lokale | `update_menus.py`, danach `update_mensa_ai.py`, `update_new_restaurants.py`, `update_topf_browser.py`, `repair_menus_ai.py`; Freigabe durch `menu_sanity.py` |
| `data/update-status.json` | je Lokal: letzter Abruf, Zustand, Fehlertext | Import | dieselben Skripte |
| `data/mensa-ai-candidate.json` | letzte KI-Lesung der Mensa, noch keine Freigabe | PDF der WU Mensa | `update_mensa_ai.py` |
| `data/menu-sanity-report.json` | Ergebnis der Plausibilitätsprüfung | `menus.json` | `menu_sanity.py` |
| `data/repair-report.json` | was die KI-Reparatur geprüft oder geändert hat | Webseiten der Lokale | `repair_menus_ai.py` |
| `data/ai_batches.json`, `data/ai_batches_english.json` | offene und beantwortete Claude-Stapel (spart doppelte Anfragen) | Claude API | `ai_stapel.py`, `claude_stapel.mjs` |
| `data/metrics/api_kosten.csv` | Kostenbuch, eine Zeile je Stapel | Claude API | Import |
| `data/publication-observations.json` | wann sich eine Quelle geändert hat (nur beobachtet) | Webseiten der Lokale | `observe_publication.py` |
| `data/restaurant-contact.json` | Telefon, E-Mail, Öffnungszeiten als Reserve; **maßgeblich ist die Admin-Seite** (Supabase) | Webseiten der Lokale, Quelle je Lokal | von Hand, geprüft 23.11.2026 |
| `data/kopierschutz.json` | Ergebnis der Suche nach Kopien | Websuche | `kopier_waechter.py` |
| `../wu-lunch-app/preview/wels/menus.json` | Menüs der Wels-Ausgabe | eigene Webseiten der Lokale | `update_wels.py` |

In Supabase, nicht hier: Handänderungen an Menüs, Restaurantdaten, Übersetzungen, App-Texte, Archiv, Meet-to-eat-Anmeldungen.

Geprüft wird im Testlauf vor jedem Import (`wu-lunch/scripts/test_*.py`) und durch `menu_sanity.py` (doppelte Angebote, ungültige
Preise, falsche Woche). Quellen, die wir nur mit Zustimmung lesen dürfen: `PAUSED` in `update_wels.py` und die Zustimmungsliste
der Leitung.
