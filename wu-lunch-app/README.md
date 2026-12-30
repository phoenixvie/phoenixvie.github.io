# WU Lunch für Android

Die App zeigt die Restaurantliste, eine OpenStreetMap-Karte über MapLibre, Tagesmenüs und Kontaktmöglichkeiten. Restaurantdaten kommen von `wu-lunch/data/menus.json` auf GitHub Pages. Sichtbarkeit, Reihenfolge, Stammdaten und manuelle Tagesmenüs kommen aus den öffentlich lesbaren, durch Schreibregeln geschützten Supabase-Tabellen. Der Adminbereich bleibt auf der Website; in der App ist kein Admin-Login erforderlich.

Das App-Symbol ist `assets/icon.png` (Gabel, Messer, Löffel auf blauen Streifen). Für Android gibt es zusätzlich `assets/adaptive-icon.png`: Android schneidet Symbole je nach Gerät rund oder als abgerundetes Quadrat zu und zeigt nur die Mitte der Vorlage. Dort ist das Besteck groß herangezoomt: Oben bleibt es vollständig sichtbar, unten wird es vom Rand des Symbols knapp abgeschnitten (Vorgabe des Betreibers vom 17.11.2026); die Streifen laufen bis zum Rand weiter. Erzeugt wird die Datei mit `python3 scripts/make-adaptive-icon.py` (nur nötig, wenn sich `icon.png` ändert); ein Test prüft die Lage des Motivs. Ein nachträglicher Innenabstand wird nicht mehr verwendet. `assets/icon-original.webp` ist das frühere Motiv und wird nicht mehr eingebunden.

Die App fragt Daten beim Start, beim Wechsel zurück in den Vordergrund und alle 15 Sekunden im Vordergrund erneut ab. Admin-Änderungen sind deshalb üblicherweise binnen 15 Sekunden sichtbar. Neue automatisch importierte Menüs erscheinen nach dem GitHub-Pages-Deployment. Ohne Netzverbindung zeigt die App eine Fehlermeldung; bereits geladene Daten bleiben während eines vorübergehenden Fehlers sichtbar.

## Android-Testversion

Der GitHub-Workflow **WU Lunch Android APK** erstellt bei Änderungen unter `wu-lunch-app/` ein eigenständig startbares Test-APK mit eingebettetem App-Code. Nach einem erfolgreichen Lauf unter **Actions → WU Lunch Android APK** den Anhang `wu-lunch-android-apk` herunterladen und `app-release.apk` auf einem Android-Gerät öffnen. Android kann dabei die Freigabe für Installationen aus dem Browser/Dateimanager verlangen. Dieses Test-APK wird vorläufig mit dem Android-Entwicklerschlüssel signiert und ist nicht für den Play Store bestimmt.

Für eine Veröffentlichung im Play Store braucht die App später ein signiertes AAB, Store-Eintrag, Datenschutzhinweise und Tests auf echten Geräten. Das enthaltene `production`-Profil in `eas.json` ist dafür vorbereitet; Signierschlüssel und Store-Zugang sind bewusst nicht im Repository.

## Entwicklung

Node.js 24, npm und für lokale Android-Builds Android Studio/JDK 17 installieren. Dann in diesem Ordner `npm ci`, `npm run test`, `npx tsc --noEmit`, `npx expo run:android` ausführen. MapLibre benötigt einen nativen Android-Build; Expo Go reicht nicht aus. Das GitHub-APK kann ohne lokales Android Studio gebaut werden.

Adressen und Kartenkoordinaten lassen sich im Web-Adminbereich je Restaurant ändern. Wo noch keine geprüften Koordinaten vorliegen, wird kein Kartenmarker erfunden. Die Standardstandorte stammen aus der bisherigen Website und geprüften OpenStreetMap-Einträgen.
# Gemeinsame Designquelle (seit Android 0.2.0)

Die Android-Oberfläche wird aus den lokalen Dateien unter `preview/` eingebettet. `npm run bundle:preview` erstellt daraus `src/previewHtml.ts`; Tests und CI generieren die Datei erneut. Die APK enthält das Layout und die Google-Material-Symbole selbst, lädt Menüs, Adminänderungen und Kartendaten weiterhin online. Die Menüquellen öffnen sich über eine separate native WebView ohne privilegierte Nachrichtenbrücke.

APK-Builds starten nur manuell oder für Pull Requests mit `[APK]` im Titel. Die CI prüft den Design-Fingerabdruck innerhalb der tatsächlichen APK und installiert sie für Oberflächenprüfungen auf einem Android-Emulator. Das Downloadpaket heißt `wu-food-android-<Version>` (aktuell `wu-food-android-0.5.2`) und enthält `WU-Food-<Version>.apk` sowie `build-info.json`. Die Version steht in `app.json`, `package.json` und `package-lock.json`; ein Test stellt sicher, dass alle drei übereinstimmen.


## Was ohne neue APK ankommt – und was nicht

Die installierte App zeigt die **beim Bau eingebettete Oberfläche** (`src/previewHtml.ts`). Sie lädt die Oberfläche nicht von der Webseite
nach. Eine frühere Fassung dieser Datei behauptete das Gegenteil; der aktuelle Code tut das nicht (geprüft am 17.11.2026).

| Änderung | Kommt auf dem Handy an |
| --- | --- |
| Menüs, Preise, Reihenfolge und Sichtbarkeit der Restaurants, Restaurantdaten, manuelle Menüs | sofort (alle drei Sekunden abgefragt, solange die App sichtbar ist; beim Zurückkehren in die App sofort) |
| App-Texte und englische Übersetzungen aus dem Admin | sofort |
| Bilder, die von der Webseite geladen werden (z. B. Treffpunktfoto) | sobald sie auf der Webseite liegen |
| Layout, Navigation, neue Funktionen, Meet-to-eat-Ablauf, App-Symbol | erst mit einer neuen APK |

Die Webvorschau unter https://phoenixvie.github.io/wu-lunch-app/preview/ zeigt den Stand des Hauptzweigs und damit das, was die nächste APK
enthalten würde. Restaurantseiten und PDF-Dateien öffnen in der App intern mit einem einzigen Zurück-Button unten.

## Zweit-Ausgabe „Mittag in Wels" (Zwischenprojekt, 17.11.2026)

Unter `preview/wels/` läuft dieselbe App für 14 Restaurants in Wels – für den Vater des Betreibers. Der Schwerpunkt bleibt WU Food.

- **Kein kopierter Code:** `preview/wels/index.html` setzt nur `window.WU_FOOD_SITE` (eigene Menüdatei, Titel, Kartenmitte) und lädt `../app.js` und `../style.css`. Ohne diese Angabe verhält sich `app.js` unverändert wie WU Food. In der Wels-Ausgabe gibt es keine Admin-Daten, kein Meet to eat und keine Sprachumschaltung.
- **Daten:** `wu-lunch/scripts/update_wels.py` liest die Mittagsmenüs direkt von den Restaurantseiten (Text, PDF-Text, beim BILLA-Plakat über die Textposition) und schreibt `preview/wels/menus.json`. Keine KI, keine Zugangsschlüssel. Zeigt eine Quelle eine andere Woche, bleibt der Tag leer.
- **Ablauf:** Workflow `wels-mittag.yml`, getrennt vom WU-Import; er läuft nach jedem WU-Import mit und zusätzlich nach GitHub-Zeitplan.
- **Besonderheiten einzelner Quellen:** Sorry Mama veröffentlicht die Wochenkarte nur als Bild – sie wird per Texterkennung (tesseract) zweimal gelesen und nur übernommen, wenn beide Lesungen übereinstimmen. Hayashi hat eine feste Mittagskarte als Bild; ihr Inhalt ist im Skript hinterlegt und an genau diese Bilddatei gebunden (ändert sich das Bild, wird nichts mehr gezeigt, bis die Karte nachgezogen ist). OX nennt kein Datum; die Karte gilt erst als neue Woche, wenn sie sich gegenüber der Vorwoche geändert hat. Gasthaus Huber veröffentlicht nur die Tageskarte; frühere Tage der Woche bleiben stehen. Gösserbräu nennt im Monatsplan keine Preise.
- **Bis zur Zustimmung pausiert (`PAUSED` in `update_wels.py`):** BILLA PLUS, Denns BioMarkt (große Ketten), Naschmarkt Wels, Gasthaus zur Linde (Vorbehalt im Impressum).
- **Nicht aufgenommen (Stand 17.11.2026):** Agape (auf der Webseite gibt es kein Mittagsmenü mehr, die genannte Seite existiert nicht), Rex Lounge (unter der Adresse erscheint ein fremdes Online-Casino) und Interspar Restaurant (die Seite sperrt automatische Abrufe).
- **In der Android-App nicht enthalten:** Die Wels-Ausgabe ist nur eine Webseite.

## iOS und App Store (Stand 18.11.2026)

- Bundle-ID `at.startit.wufood`, nur iPhone, Version aus `expo.version`, Build-Nummer `expo.ios.buildNumber` (bei jedem Upload erhöhen).
- Symbol `assets/icon-ios.png` (1024 px, herangezoomt wie Android) aus `scripts/make-ios-icon.py`; das Skript erzeugt auch `store-listing/app-icon-512.png`.
- Datenschutz-Manifest und `ITSAppUsesNonExemptEncryption: false` stehen in `app.json` (keine Exportfrage bei jedem Upload).
- Workflow „WU Lunch iOS" (macOS-Runner):
  - `ios-pruefen`: ohne Apple-Konto. Simulator-Build, Start im iPhone-Simulator, App-Store-Screenshots (6,9 Zoll, 1320 × 2868) als Artefakt `wu-food-ios-screenshots`, unsignierter Geräte-Build. Die Nutzungsstatistik ist dabei abgeschaltet.
  - `testflight`: signiert automatisch über den App-Store-Connect-API-Schlüssel und lädt zu App Store Connect hoch. Secrets: `APPLE_TEAM_ID`, `APP_STORE_CONNECT_KEY_ID`, `APP_STORE_CONNECT_ISSUER_ID`, `APP_STORE_CONNECT_KEY` (Inhalt der .p8-Datei).
- Für Screenshots öffnet die iOS-App per Startargument `-wuStartScreen map|meet|restaurant:<id>|info:<id>` direkt eine Ansicht (nur bekannte Werte).
- Store-Grafiken für iOS liegen in `store-listing/app-store/`.

## Google Play: Signatur und App-Bundle (Stand 17.11.2026)

- Workflow „WU Lunch Android APK", Eingabe `aufgabe`:
  - `upload-schluessel-erzeugen`: einmalig. Erzeugt den Upload-Schlüssel und speichert ihn als Secrets `ANDROID_UPLOAD_KEYSTORE_BASE64` und `ANDROID_UPLOAD_KEYSTORE_PASSWORD`. Braucht das Secret `SECRETS_TOKEN` (Fine-grained Token, nur dieses Repository, „Secrets: Read and write"), das danach wieder gelöscht wird. Ein vorhandener Schlüssel wird nie überschrieben.
  - `app-bauen` (Standard): APK und – sobald der Schlüssel existiert – App-Bundle `WU-Food-<Version>.aab` für Google Play, beide mit dem Upload-Schlüssel signiert. Ohne Schlüssel nur ein Test-APK mit dem öffentlichen Debug-Schlüssel.
  - `signatur-testen`: Probelauf mit Wegwerf-Schlüssel, ohne Ergebnis-Dateien.
- `scripts/verify-apk.py` prüft Paketname, Version, Berechtigungen (nur Internet) und Signatur von APK und App-Bundle.
- Store-Grafiken und Screenshots liegen in `store-listing/`.

## Google Play: automatischer Upload in den internen Test (Stand 22.11.2026)

- Workflow „WU Lunch Android APK", Eingabe `aufgabe`:
  - `play-zugang-pruefen`: prüft nur, ob das Dienstkonto auf die App zugreifen darf. Baut nichts, ändert nichts.
  - `app-bauen-und-play-intern`: wie `app-bauen`; nach bestandener Prüfung (auch im Emulator) lädt `scripts/upload-play.py` das App-Bundle in den Track „Interne Tests". Ohne diese ausdrückliche Auswahl wird nie hochgeladen.
- Zugang: Secret `PLAY_SERVICE_ACCOUNT_JSON` (gesamter Inhalt der Schlüsseldatei eines Google-Cloud-Dienstkontos). Das Dienstkonto wird in der Play Console unter „Nutzer und Berechtigungen" eingeladen, nur für WU Food und nur mit dem Recht für Test-Tracks. Im Cloud-Projekt muss die „Google Play Android Developer API" aktiviert sein. Der Schlüssel steht nie im Quellcode und wird nie ausgegeben.
- Versionshinweise je Sprache: `store-listing/release-notes.json` (höchstens 500 Zeichen), vor jedem Build anpassen.
- Vor dem nächsten iOS-Update: die Schlüsselwörter aus `store-listing/app-store/keywords.json` in App Store Connect eintragen (Wunsch des Betreibers vom 27.11.2026), danach den Hinweis in der Datei entfernen.
- Solange die App bei Google im Entwurf ist, legt das Skript den Release als Entwurf an; die Einführung wird dann einmal in der Play Console bestätigt. Geschlossener Test und Produktion bleiben Handarbeit in der Play Console.
- Regel des Betreibers: vor jedem Upload nachfragen.
- Tests: `wu-lunch/scripts/test_upload_play.py` (nachgestellte Google-Schnittstelle, kein Netz).

## Paketname für Google Play (Stand 17.11.2026)

- Der Android-Paketname ist ab Version 0.5.5 `at.startit.wufood` (so im Google Play Console angelegt). Bis 0.5.4 hieß er `at.startit.wulunch`.
- Android behandelt das als neue App: Eine installierte 0.5.4 oder älter wird nicht aktualisiert, sondern muss vorher deinstalliert werden.
- Nach dem ersten Upload zu Google Play ist der Paketname endgültig.

## Oberfläche nachladen (Stand 23.11.2026, ab App-Version 0.5.9)

Ziel: Änderungen an Aufbau, Texten und Links wirken ohne neuen Build und ohne Store.

- `npm run bundle:preview` erzeugt neben `src/previewHtml.ts` (eingebaute Oberfläche) dieselbe Seite als
  `ui/app.html` und dazu `ui/manifest.json` (Kennung `design`, Prüfsumme `sha256`, `min_native`). Beides wird mit
  dem Zusammenführen über GitHub Pages veröffentlicht.
- Die App (`src/remoteUi.ts`, eingebunden in `App.tsx`) sieht beim Start und bei der Rückkehr in den Vordergrund
  nach (höchstens alle fünf Minuten), lädt eine neue Fassung herunter, prüft die Prüfsumme und zeigt sie beim
  nächsten Start bzw. nach mindestens 30 Sekunden im Hintergrund.
- Sicherungen: Die eingebaute Oberfläche bleibt die Reserve. Eine nachgeladene Fassung muss sich innerhalb von
  12 Sekunden melden (`ui-ready`, gesendet nach dem ersten Zeichnen); sonst wird sie verworfen, nie wieder versucht
  und die eingebaute gezeigt. Beschädigte oder falsch beschriftete Dateien werden nicht übernommen.
- `ui/min-native.json`: älteste App-Version, die die Oberfläche laden darf. Erhöhen, wenn die Oberfläche etwas
  braucht, das erst eine neuere App kann (z. B. eine neue Nachricht an die App) – ältere Apps behalten dann ihre
  eingebaute bzw. zuletzt bewährte Fassung.
- Abschalten für alle: Admin, „App-Oberfläche nachladen" (Einstellung `remote_ui` in `lunch_settings`; dafür einmal
  `wu-lunch/supabase/20261123_remote_ui.sql` ausführen). Ohne Eintrag ist das Nachladen eingeschaltet.
- Weiterhin nur per Build: App-Symbol, App-Name, Zurück-Leiste, PDF-Betrachter, Berechtigungen und alles andere
  außerhalb der Oberfläche.
- Folge für die Arbeit: Jede zusammengeführte Änderung an `preview/` erreicht sofort alle Apps ab 0.5.9. Vor dem
  Zusammenführen deshalb immer die Tests und die Browser-Prüfung der Vorschau laufen lassen.
- Tests: `scripts/remote-ui.test.mjs`.

## Einstellungen ohne App-Update (Stand 22.11.2026)

- Tabelle `lunch_settings` in Supabase (`wu-lunch/supabase/20261122_settings.sql`), im Admin der Webseite bearbeitbar; die App lädt sie beim Start, alle fünf Minuten und beim Zurückkehren in den Vordergrund.
- `meet_weekdays`: Wochentage von Meet to eat (1 = Montag … 5 = Freitag, Vorgabe Mittwoch). Termine, Einleitung („Findet jeden … statt.") und der Hinweis unter dem Menü („Mittwochs gemeinsam essen gehen.") folgen der Einstellung; die Datenbank prüft den Wochentag gegen dieselbe Einstellung.
- `update_notice`: manuell ausgelöster Update-Hinweis. Er erscheint nur in der installierten App (ab 0.5.6, sie nennt ihre Version in `window.WU_APP`) und nur, wenn die Version älter ist als `min_version`. „Jetzt aktualisieren" öffnet den Store (fester Link in `App.tsx`), „Später" blendet bis zum nächsten Start aus.
- Fehlt die Tabelle, gelten die Vorgaben und es erscheint kein Hinweis.

## UX-Test (Stand 22.11.2026)

- Testskript für eine KI mit acht Personas: `UX-TEST.md`. Der erste Lauf gegen die Web-Vorschau ergab 25 Befunde; umgesetzt wurden u. a. größere Kleinschrift, Kennzeichnung vegetarisch/vegan, Teilen-Knopf, eingepasste Karte mit Zoom-Knöpfen, eine aktive Meet-to-eat-Anmeldung pro Gerät (`preview/meet-preview-eine-anmeldung.sql`) und eine Offline-Meldung mit „Erneut versuchen".

## Meet to eat: Anmeldung nur mit Vornamen (Stand 17.11.2026)

- Angemeldet wird direkt auf der Seite von Meet to eat: Vorname eingeben, „Teilnehmen" tippen. Die Vornamen-Prüfung (Form und Sperrliste) gilt weiter.
- Im Hintergrund meldet die App ein anonymes Konto an (Supabase „Anonymous sign-ins"); so sieht und löscht jede Person nur ihre eigene Anmeldung.
- Die Bestätigung per E-Mail-Code ist pausiert, nicht gelöscht: Schalter `emailVerification` in `preview/meet-live.js`.
- Voraussetzung in Supabase: „Allow anonymous sign-ins" einschalten und `preview/meet-preview-ohne-email.sql` ausführen (Anmelderegel ohne E-Mail-Pflicht, verbindliche Vornamen-Form).

## Meet to eat: Kontrolle im Admin (Stand 17.11.2026)

- Im Admin der Webseite (`wu-lunch/admin.html`) gibt es den Bereich „Meet to eat: Anmeldungen": alle Vornamen ab heute, nach Termin gruppiert, je Eintrag ein Knopf „Löschen".
- Voraussetzung ist die Datenbank-Freigabe `wu-lunch/supabase/20261117_meet_admin.sql` (einmal in Supabase ausführen). Fehlt sie, zeigt der Bereich einen klaren Hinweis statt einer scheinbar leeren Liste.
- Eine Deinstallation der App kann technisch nicht erkannt werden (Android meldet sie weder der App noch dem Server). Anmeldungen gelten immer nur für einen Termin und verschwinden danach von selbst; bis dahin lässt sich ein Name im Admin entfernen.

## Treffpunkt-Foto und Symbole in der installierten App (Stand 17.11.2026)

- Das Treffpunkt-Foto (`preview/meeting-point.webp`) wird beim Bündeln (`npm run bundle:preview`) fest in die App eingebaut. Früher lud die installierte App es von der Webseite und zeigte deshalb das Bild des dort veröffentlichten Stands statt des eigenen.
- Die App enthält nur eine kleine Auswahl der Symbolschrift (`assets/material-symbols-font.json`). Jedes weitere Symbol muss als Zeichnung in `meetIcons` (`preview/app.js`) stehen, sonst erscheint sein Name als Text (so stand in 0.5.3 „CLOSE" statt des Kreuzes). Ein Test prüft das.

## Nutzungsstatistik (Stand 17.11.2026)

Die installierte Android-App zählt anonym über Aptabase (EU), ohne Cookies und ohne dauerhafte Gerätekennung. Die Webseite, die Web-Vorschau und die Wels-Ausgabe messen nichts. Auswertung: im Aptabase-Konto des Betreibers.

Gesendet werden nur Ereignisnamen mit festen Wertelisten (`src/usage.ts` weist alles andere ab) – nie Namen, E-Mail-Adressen, Codes, Gerichte oder Linkziele. Jedes Ereignis trägt zusätzlich die App-Sprache.

| Ereignis | Bedeutung | Angaben |
|---|---|---|
| `app_open` | App geöffnet | Kaltstart oder Rückkehr aus dem Hintergrund |
| `restaurant_open` | Restaurant geöffnet | Restaurant, Einstieg (Liste, Karte, weiter/zurück), Ansicht |
| `restaurant_view` | Wechsel Menü ↔ Restaurant-Info | Restaurant, Ansicht |
| `menu_day_changed` | anderer Wochentag | Restaurant, Tag, getippt oder gewischt |
| `home_view` | Wechsel Liste ↔ Karte | Ansicht |
| `map_pin_selected` | Punkt auf der Karte angetippt | Restaurant |
| `restaurant_link` | Link angetippt | Restaurant, Art (Telefon, E-Mail, Webseite, Mittagsmenü-Seite, Google Maps, Hinweis unter dem Menü) |
| `restaurant_shared` | „Teilen" benutzt | Restaurant |
| `footer_link` | Link in der Fußzeile | Impressum, Kontakt oder Webseite |
| `language_changed` | Sprache gewechselt | – |
| `meet_open` | Meet to eat geöffnet | über die Liste oder den Hinweis unter dem Menü |
| `meet_date_changed` | anderer Termin gewählt | nächster oder übernächster Termin |
| `meet_signup_started` | „Teilnehmen" angetippt | Termin |
| `meet_input_rejected` | Eingabe abgelehnt | Grund (Name fehlt, Namensform, gesperrter Name, E-Mail ungültig, keine WU-Adresse) |
| `meet_code_requested` | Code angefordert | erstmals oder erneut |
| `meet_code_result` | Code eingegeben | gültig oder ungültig |
| `meet_joined` | Anmeldung abgeschlossen | Termin, Montag oder Mittwoch |
| `meet_left` | Abmeldung | Termin |
| `meet_maps_opened` | Google Maps zum Treffpunkt | über die Übersicht oder den Knopf |

Neue Ereignisse kommen erst mit einer neuen APK in die Statistik. Der Datenschutztext (Impressum-Seite, `wu-lunch/i18n.js`) nennt diese Kategorien und muss bei Erweiterungen mitgezogen werden.
