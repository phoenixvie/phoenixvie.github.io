#!/usr/bin/env python3
"""Mittagsmenüs rund um die Lerchenfelder Straße (Wien 7. und 8. Bezirk) – dritte Ausgabe neben WU und Wels.

Die Webseite liegt unter wufood.at/wien/ (wien/index.html) und liest nur wien/menus.json, das dieses Skript schreibt.
Bewusst getrennt von WU und Wels: eigene Ausgabedatei, eigener Workflow (wien-mittag.yml). Ein Fehler hier stört
die anderen Ausgaben nicht. Hilfsfunktionen (Abruf, Textaufbereitung, Preise) kommen aus update_wels.py.

Grundsätze (wie bei WU Food):
- Nichts erfinden. Gerichte und Preise nur so, wie sie auf der Karte des Lokals stehen.
- Datierte Karten (Lana, Marks, Kantine) gelten nur für ihre Woche bzw. ihren Tag.
- Feste Karten (Chili & Pfeffer, Pars, Nguyen's) gelten jede Woche an ihren Tagen, aber nicht an Feiertagen.
- Westpol zeigt eine Wochenkarte OHNE Datum. Sie wird angezeigt, mit einem Hinweis, der sich aus den beobachteten
  Änderungen ergibt: Ändert sich die Karte, ist das die neue Wochenkarte; bleibt sie über einen Wochenwechsel gleich,
  ist sie vermutlich veraltet. Dafür merkt sich der Import einen Fingerabdruck der Karte und den Tag, an dem er
  diesen Inhalt zum ersten Mal gesehen hat.
- Ein gescheiterter Abruf überschreibt keinen guten Stand derselben Woche. Geschrieben wird nur bei Änderung.

Kantine der Österreichischen Hagelversicherung: Sie hat keine Webseite. Ihr Plan steht in wien/kantine.txt (Text aus
dem internen Bestellsystem, ohne persönliche Bestellangaben). Neue Wochen: Text unten anfügen, fertig.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import update_wels as w

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "wien/menus.json"
KANTINE = ROOT / "wien/kantine.txt"
DAY_NAMES = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag")
PRICE = r"(\d{1,2})[.,](\d{1,2})"

# Stammdaten laut den Webseiten der Lokale (geprüft am 2.12.2026), Koordinaten aus Google Maps/OpenStreetMap.
# lunch_days: an welchen Wochentagen (0 = Montag) es laut Lokal Mittagsmenü gibt; closed: Hinweis je Wochentag.
RESTAURANTS = [
    # Lage laut OpenStreetMap (Knoten "Österreichische Hagelversicherung", Lerchengasse 3–5). Der Link führt auf die
    # interne SharePoint-Seite des Mittagstischs (nur mit ÖHV-Anmeldung).
    {"id": "kantine", "name": "ÖHV Kantine", "restaurantType": "Interne Kantine · nur für Mitarbeitende",
     "url": "https://hagelversicherung.sharepoint.com/SitePages/Mittagstisch.aspx", "linkLabel": "Mittagstisch",
     "extraLinks": [{"label": "Business Gourmet", "url": "https://alaclickneu.gourmet.at/de/startseite/"}],
     "address": "Lerchengasse 3–5, 1080 Wien", "latitude": 48.2076237, "longitude": 16.3455568,
     "hours": ["Mittagstisch 11:30–13:00 Uhr an den angegebenen Tagen"], "brandColor": "#1b5e3b"},
    {"id": "westpol", "name": "Westpol", "restaurantType": "Levantinisch",
     "url": "https://www.westpol-wien.at/mittagsmen%C3%BC", "address": "Lerchenfelder Straße 71, 1070 Wien",
     "latitude": 48.2069418, "longitude": 16.3457546, "phone": "01 9443895",
     "hours": ["Montag 11–17 Uhr", "Dienstag bis Freitag 11–23 Uhr", "Mittagsmenü wochentags 11:30–16 Uhr"],
     "brandColor": "#2f6f8f"},
    {"id": "lana", "name": "Pizzeria Lana", "restaurantType": "Pizzeria",
     "url": "https://www.lana-pizza.at/wochenkarte/", "address": "Zieglergasse 96, 1070 Wien",
     "latitude": 48.2065532, "longitude": 16.3451665, "phone": "01 5231278",
     "hours": ["Montag bis Freitag 11–22 Uhr", "Samstag 16–22 Uhr", "Sonn- und Feiertag geschlossen"],
     "brandColor": "#2e8b57"},
    {"id": "chilipfeffer", "name": "Chili & Pfeffer", "restaurantType": "Chinesisch (Sichuan)",
     "url": "https://www.chilipfeffer.at/mittagsmenu.html", "address": "Schottenfeldgasse 86, 1070 Wien",
     "latitude": 48.2063336, "longitude": 16.343306, "phone": "01 9444090",
     "hours": ["Mittagskarte Dienstag bis Freitag 11:30–14:30 Uhr (außer Feiertag)", "Montag geschlossen"],
     "brandColor": "#c0392b"},
    {"id": "pars", "name": "Restaurant Pars", "restaurantType": "Persisch",
     "url": "https://www.pars.at/", "address": "Lerchenfelder Straße 148, 1080 Wien",
     "latitude": 48.2082665, "longitude": 16.3407624,
     "hours": ["Dienstag bis Samstag 11:30–22 Uhr", "Tagesspezialitäten 11:30–14:30 Uhr", "Montag Ruhetag"],
     "brandColor": "#1f7a6d"},
    {"id": "nguyen", "name": "Nguyen's Pho House", "restaurantType": "Vietnamesisch",
     "url": "https://nguyensphohouse-wien.at/unsermenu/", "address": "Lerchenfelder Straße 46, 1080 Wien",
     "latitude": 48.2066391, "longitude": 16.3485413,
     "hours": ["Mittagsmenü Mittwoch bis Freitag 11:30–15 Uhr (laut Webseite, außer Feiertag)", "Dienstag Ruhetag"],
     "brandColor": "#d4a017"},
    {"id": "matchakomachi", "name": "Matcha Komachi", "restaurantType": "Japanisch",
     "url": "https://www.matchakomachi.com/", "address": "1080 Wien (Josefstadt)",
     "latitude": 48.2105535, "longitude": 16.3446973, "phone": "0678 1291207",
     "hours": ["Montag bis Samstag 11–21:30 Uhr", "Sonntag 11:30–21 Uhr"], "brandColor": "#4f7a3a"},
    {"id": "mitalles", "name": "Mit Alles", "restaurantType": "Döner",
     "url": "https://mitalles.at/", "address": "Lerchenfelder Straße 88–90, 1080 Wien",
     "latitude": 48.2072993, "longitude": 16.3451989,
     "hours": ["Montag bis Samstag 11–22 Uhr"], "brandColor": "#e0442e"},
    {"id": "kimizu", "name": "Kimizu", "restaurantType": "Asiatisch · Business Lunch",
     "url": "https://kimizu.at/", "address": "Lerchenfelder Straße 86, 1080 Wien",
     "latitude": 48.2072197, "longitude": 16.3455441,
     "hours": ["Business Lunch Dienstag bis Freitag 11–17 Uhr (außer Feiertage)"], "brandColor": "#b5463a"},
    {"id": "ditta", "name": "ditta", "restaurantType": "Vegetarisch · vegan",
     "url": "https://ditta.at/", "address": "Lerchenfelder Straße 94–98/6–7, 1080 Wien",
     "latitude": 48.2074556, "longitude": 16.3444383,
     "hours": ["Mittag Montag bis Freitag 11:30–15:30 Uhr (solange der Vorrat reicht)"], "brandColor": "#7a8f3a"},
    {"id": "radatz", "name": "Radatz Josefstädter Straße", "restaurantType": "Fleischerei · Wiener Küche",
     "url": "https://www.radatz.at/tagesmenue/fleischerei-radatz-josefstaedter-strasse-wien",
     "address": "Josefstädter Straße 65, 1080 Wien", "latitude": 48.2102305, "longitude": 16.3452121,
     "phone": "01 4092243", "hours": ["Tagesgerichte ab 10:30 Uhr"], "brandColor": "#c8102e"},
    {"id": "bombay", "name": "Bombay", "restaurantType": "Indisch",
     "url": "https://www.restaurant-bombay.net/tagesmen%C3%BC-updates", "address": "Neubaugasse 75, 1070 Wien",
     "latitude": 48.2053507, "longitude": 16.3489667, "phone": "01 5234450",
     "hours": ["Mittagsmenüs Dienstag bis Freitag 11:30–14:30 Uhr", "Montag Ruhetag"], "brandColor": "#d9822b"},
    {"id": "froemmel", "name": "froemmel's", "restaurantType": "Conditorei · Café",
     "url": "https://www.froemmel.at/mittagsteller/", "address": "Zieglergasse 70, 1070 Wien",
     "latitude": 48.2041947, "longitude": 16.3451655, "phone": "01 5267898",
     "hours": ["Mittagsteller Montag bis Freitag ab 12 Uhr", "Sonn- und Feiertage geschlossen"], "brandColor": "#8c5a3c"},
    {"id": "lin", "name": "Lin", "restaurantType": "Asiatisch",
     "url": "https://www.lin8.at/", "address": "Albertgasse 30, 1080 Wien",
     "latitude": 48.2111711, "longitude": 16.3441342,
     "hours": ["Mittagsmenü Montag bis Freitag 11–16 Uhr (außer an Feiertagen)"], "brandColor": "#3b6e8f"},
    {"id": "marks", "name": "Marks", "restaurantType": "Österreichisch · Fusion",
     "url": "https://www.restaurant-marks.at/", "address": "Neustiftgasse 82, 1070 Wien",
     "latitude": 48.2057938, "longitude": 16.3447451,
     "hours": ["Dienstag bis Samstag 10–24 Uhr", "Sonntag 9:30–15 Uhr", "Montag Ruhetag"], "brandColor": "#34495e"},
]
# Reihenfolge auf der Seite: die Kantine zuerst, danach nach Entfernung zur ÖHV (Lerchengasse 3–5).
OEHV = (48.2076237, 16.3455568)


def distance_m(row):
    import math
    return math.hypot((row["latitude"] - OEHV[0]) * 111320, (row["longitude"] - OEHV[1]) * 111320 * math.cos(math.radians(OEHV[0])))


# Reihenfolge laut Betreiber (2.12.2026): Kantine, Westpol, Radatz, Marks; danach österreichische Küche zuerst,
# dann die übrigen; Bombay und Lin ganz unten. Neue Lokale ohne Platz in der Liste kommen vor Bombay und Lin.
ORDER = ("kantine", "westpol", "radatz", "marks", "froemmel", "lana", "ditta", "mitalles", "matchakomachi", "kimizu",
         "chilipfeffer", "nguyen", "pars", "bombay", "lin")
RESTAURANTS.sort(key=lambda row: (ORDER.index(row["id"]) if row["id"] in ORDER else ORDER.index("bombay") - 0.5, distance_m(row)))
SOURCES = {
    "westpol": "https://www.westpol-wien.at/mittagsmen%C3%BC",
    "lana": "https://www.lana-pizza.at/wochenkarte/",
    "lana-tag": "https://www.lana-pizza.at/mittagesmen%C3%BC/",
    "marks": "https://www.restaurant-marks.at/",
    "chilipfeffer": "https://www.chilipfeffer.at/mittagsmenu.html",
    "pars": "https://www.pars.at/wp-content/uploads/2025/09/Pars_Speisekarte_2025_Neu.pdf",
    # Die Mittagskarte von Nguyen's liegt als PDF in Google Drive (verlinkt auf der eigenen Webseite).
    "nguyen": "https://drive.google.com/uc?export=download&id=1qMGQqZf-UZ5Bl-xY-_FXhzQIvsvUOfWe",
    # Die Business-Lunch-Karte liegt als PDF auf der eigenen Seite; der Dateiname kann sich ändern (siehe kimizu_pdf).
    "kimizu": "https://kimizu.at/",
    "matchakomachi": "https://www.matchakomachi.com/",
    "mitalles": "https://mitalles.at/",
    "ditta": "https://ditta.at/",
    "radatz": "https://www.radatz.at/wochenkarte/fleischerei-radatz-josefstaedter-strasse-wien",
    "bombay": "https://www.restaurant-bombay.net/tagesmen%C3%BC-updates",
    "froemmel": "https://www.froemmel.at/mittagsteller/",
    "lin": "https://www.lin8.at/speisekarte/",
}
# Feste Wochentage und Ruhetage, die nicht auf der Mittagskarte selbst stehen (Webseite des Lokals).
CLOSED_DAYS = {"chilipfeffer": {0: "Montag geschlossen. Mittagskarte Dienstag bis Freitag."},
               "pars": {0: "Montag Ruhetag."},
               "nguyen": {0: "Mittagsmenü laut Webseite Mittwoch bis Freitag.", 1: "Dienstag Ruhetag."},
               "kimizu": {0: "Montag kein Business Lunch."},
               "bombay": {0: "Montag Ruhetag."}}
NGUYEN_DAYS = (2, 3, 4)
# Karten ohne Datum bzw. feste Karten: Fingerabdruck merken; an Feiertagen nicht anzeigen.
UNDATED_OR_STANDING = ("westpol", "chilipfeffer", "pars", "nguyen", "kimizu", "bombay", "lin", "matchakomachi", "mitalles")


class NotThisWeek(w.NotThisWeek):
    """Die Quelle ist erreichbar, zeigt aber (noch) nicht die gesuchte Woche."""


# ---------------------------------------------------------------------------
# Feiertage (Österreich)
# ---------------------------------------------------------------------------

def easter(year):
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    return date(year, month, (h + l - 7 * m + 114) % 31 + 1)


def holiday(day):
    """Name des gesetzlichen Feiertags in Österreich oder None."""
    fixed = {(1, 1): "Neujahr", (1, 6): "Heilige Drei Könige", (5, 1): "Staatsfeiertag", (8, 15): "Mariä Himmelfahrt",
             (10, 26): "Nationalfeiertag", (11, 1): "Allerheiligen", (12, 8): "Mariä Empfängnis", (12, 25): "Christtag",
             (12, 26): "Stefanitag"}
    if (day.month, day.day) in fixed:
        return fixed[(day.month, day.day)]
    offset = (day - easter(day.year)).days
    return {1: "Ostermontag", 39: "Christi Himmelfahrt", 50: "Pfingstmontag", 60: "Fronleichnam"}.get(offset)


# ---------------------------------------------------------------------------
# Hilfen
# ---------------------------------------------------------------------------

def euro(text):
    whole, cents = re.search(PRICE, text).groups()
    return round(int(whole) + int(cents.ljust(2, "0")) / 100, 2)


def rows_between(text, start, end=None):
    rows = w.lines_of(text)
    first = next((i for i, row in enumerate(rows) if re.search(start, row, re.I)), None)
    if first is None:
        raise ValueError("Kartenbereich nicht gefunden: " + start)
    last = next((i for i in range(first + 1, len(rows)) if end and re.search(end, rows[i], re.I)), len(rows))
    return rows[first:last]


def mark(content):
    return hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def joined(text):
    """Am Zeilenende getrennte Wörter wieder verbinden ("Kürbiskernöl- Sauce" → "Kürbiskernöl-Sauce")."""
    return re.sub(r"(?<=[a-zäöüß])- (?=[A-ZÄÖÜ])", "-", w.clean(text))


def titled(text):
    """'VIETNAMESISCHES MANGORIND' → 'Vietnamesisches Mangorind' (kleine Wörter bleiben klein)."""
    small = {"in", "mit", "und", "auf", "an", "vom", "von", "der", "die", "das"}
    words = text.lower().split()
    return " ".join(word if (index and word in small) else word[:1].upper() + word[1:] for index, word in enumerate(words))


# ---------------------------------------------------------------------------
# Leser
# ---------------------------------------------------------------------------

def parse_lana_week(text, monday):
    """Wochenkarte: "Mo bis Fr: 29.11- 04.12." (Startdatum manchmal der Sonntag), darunter "Gericht 13,90"."""
    rows = rows_between(text, r"^Mo\w*\.?\s*bis\s*Fr", r"^Informationen über Zutaten")
    period = re.search(r"(\d{1,2})\.(\d{1,2})\.?\s*[-–]\s*(\d{1,2})\.(\d{1,2})", rows[0])
    if not period:
        raise ValueError("Lana: Zeitraum der Wochenkarte fehlt")
    start = w.near_date(int(period.group(1)), int(period.group(2)), monday)
    end = w.near_date(int(period.group(3)), int(period.group(4)), monday)
    if end != monday + timedelta(days=4) and start not in (monday - timedelta(days=1), monday):
        raise NotThisWeek(f"Lana zeigt die Woche {start.isoformat()} bis {end.isoformat()}")
    items, label, pending = [], "Wochenkarte", []
    for row in rows[1:]:
        if re.match(r"weitere empfehlungen", row, re.I):
            label, pending = "Weitere Empfehlung der Woche", []
            continue
        price = re.search(r"(?:^|\s)" + PRICE + r"\s*(?:€)?$", row)
        if price:
            name = joined(" ".join(pending + [row[:price.start()]]))
            if name:
                items.append(w.dish(name, euro(price.group(0)), description=label))
            pending = []
        else:
            pending.append(row)
    if len(items) < 2:
        raise ValueError("Lana: Wochenkarte nicht sicher gelesen")
    return {day.isoformat(): [dict(item) for item in items] for day in w.week_dates(monday)}


def parse_lana_day(text, monday):
    """Tages-Mittagsmenü: "02 .12. Tagessuppe Hühnerfilet … 14,90" (Suppe und Hauptgang)."""
    body = joined(" ".join(rows_between(text, r"^Gaumenfreuden", r"^Informationen über Zutaten")))
    stamp = re.search(r"(?<![\d,])(\d{1,2})\s*\.\s*(\d{1,2})\s*\.", body)
    price = re.search(r"\s" + PRICE + r"\s*€?(?:\s|$)", body[stamp.end():] if stamp else "")
    if not stamp or not price:
        raise ValueError("Lana: Tagesmenü nicht sicher gelesen")
    day = w.near_date(int(stamp.group(1)), int(stamp.group(2)), monday)
    if day not in w.week_dates(monday):
        raise NotThisWeek(f"Lana zeigt das Tagesmenü vom {day.isoformat()}")
    rest = body[stamp.end():stamp.end() + price.start()].strip()
    soup, dish_name = (("Tagessuppe", rest[len("Tagessuppe"):].strip()) if rest.lower().startswith("tagessuppe") else ("", rest))
    if len(dish_name) < 4:
        raise ValueError("Lana: Tagesmenü ohne Hauptgang")
    return {day.isoformat(): [w.dish(dish_name, euro(price.group(0)), included_soup=soup, description="Mittagsmenü")]}


def parse_marks(text, monday):
    """Mittagsangebote "01.-04. 12.2026": Tagesgericht je Wochentag, zwei Wochenteller, Preise darunter."""
    rows = rows_between(text, r"^mittagsangebote", r"^Uns allen eine schöne Woche")
    period = re.search(r"(\d{1,2})\.\s*(?:(\d{1,2})\.)?\s*[-–]\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", rows[0])
    if not period:
        raise ValueError("Marks: Zeitraum fehlt")
    end = date(int(period.group(5)), int(period.group(4)), int(period.group(3)))
    start = date(end.year, int(period.group(2) or period.group(4)), int(period.group(1)))
    friday = monday + timedelta(days=4)
    if not (monday <= start <= friday and monday <= end <= friday):
        raise NotThisWeek(f"Marks zeigt {start.isoformat()} bis {end.isoformat()}")
    allergens = re.compile(r"\s+[A-R]{1,9}(?=\s*(?:€|$))")
    prices, label, fish_extra = {}, "", 0
    tail = rows[next((i for i, row in enumerate(rows) if row == "Preise"), len(rows)):]
    for row in tail[1:]:
        found = re.fullmatch(r"€\s*" + PRICE, row)
        if found:
            prices.setdefault(label.lower(), euro(row))
        elif re.search(r"fisch.*€\s*\+\s*(\d+)", row, re.I):
            fish_extra = int(re.search(r"€\s*\+\s*(\d+)", row).group(1))
        else:
            label = row
    main, starter = prices.get("hauptspeise"), prices.get("aufpreis vorspeise mittagsmenü")
    days, notes, weekly, current, plate = {}, {}, [], None, None
    for row in rows[1:]:
        if row in DAY_NAMES:
            current, plate = DAY_NAMES.index(row), None
            continue
        plate_label = re.fullmatch(r"Wochenteller(\s+I{1,3})?", row)
        if plate_label:
            current, plate = None, row
            continue
        if row == "Preise":
            break  # darunter steht nur noch die Preisliste
        if re.match(r"(Vorspeise|WOCHENDESSERT)\b", row, re.I):
            current, plate = None, None
            continue
        if current is not None:
            day = monday + timedelta(days=current)
            if re.search(r"ruhetag|geschlossen", row, re.I):
                notes[day.isoformat()] = w.clean(row).rstrip(".") + "."
            elif start <= day <= end:
                name = allergens.sub("", row).strip()
                value = (main + fish_extra) if (main and fish_extra and current == 4 and "fisch" in name.lower()) else main
                detail = "Mittagsmenü" + (f" · Vorspeise (Tagessuppe oder Salat) + {starter:.2f} €".replace(".", ",") if starter else "")
                days.setdefault(day.isoformat(), []).append(w.dish(name, value, description=detail))
            current = None
        elif plate:
            own = re.search(r"€\s*" + PRICE + r"\s*$", row)
            name = allergens.sub("", row[:own.start()] if own else row).strip()
            # "Wochenteller I" steht in der Preisliste nur als "Wochenteller".
            value = euro(own.group(0)) if own else prices.get(plate.lower(), prices.get(re.sub(r"\s+i$", "", plate.lower())))
            weekly.append(w.dish(name, value, description=plate))
            plate = None
    for day in w.week_dates(monday):
        if start <= day <= end and day.isoformat() not in notes:
            days.setdefault(day.isoformat(), []).extend(dict(item) for item in weekly)
    if not any(days.values()):
        raise ValueError("Marks: keine Gerichte erkannt")
    return days, notes


WESTPOL_DAY = re.compile(r"(.+?)\s+-\s+€\s*(\d+,\d{2})\s*")


def parse_westpol(text, monday):
    """Wochenkarte ohne Datum: je Tag Suppe, Menü 1 (vegetarisch) und Menü 2; dazu die festen Mittags-Bowls."""
    rows = w.lines_of(text)
    start = next((i for i, row in enumerate(rows) if row == "Montag"), None)
    stop = next((i for i, row in enumerate(rows) if row == "Mittags-Bowls"), None)
    if start is None or stop is None or stop < start:
        raise ValueError("Westpol: Wochenkarte nicht gefunden")
    blocks, current = {}, None
    for row in rows[start:stop]:
        if row in DAY_NAMES:
            current = row
            blocks[current] = []
        elif current:
            blocks[current].append(row)
    if list(blocks) != list(DAY_NAMES):
        raise ValueError("Westpol: nicht alle Wochentage gefunden")
    tail = rows[stop + 1:]
    tail = tail[:next((i for i, row in enumerate(tail) if row == "Speisen"), len(tail))]
    marks_at = [i for i, row in enumerate(tail) if re.fullmatch(r"€\s*\d+,\d{2}", row)]
    is_allergen = lambda row: bool(re.fullmatch(r"[A-R](,\s*[A-R])*", row))
    bowls = []
    for n, p in enumerate(marks_at):
        name_at = p - 2 if is_allergen(tail[p - 1]) else p - 1
        following = (marks_at[n + 1] - (2 if is_allergen(tail[marks_at[n + 1] - 1]) else 1)) if n + 1 < len(marks_at) else len(tail)
        bowls.append(w.dish(tail[name_at], euro(tail[p]), description="Mittags-Bowl · " + w.clean(" ".join(tail[p + 1:following]))))
    days = {}
    for index, name in enumerate(DAY_NAMES):
        text_of_day = w.clean(" ".join(blocks[name]))
        soup, _, rest = text_of_day.partition(" - Dazu ")
        found = WESTPOL_DAY.findall(rest)
        if not soup or len(found) < 2:
            raise ValueError(f"Westpol: {name} nicht sicher gelesen")
        days[(monday + timedelta(days=index)).isoformat()] = [
            w.dish(dish_name, euro(value), included_soup=soup, description=f"Menü {number}")
            for number, (dish_name, value) in enumerate(found, start=1)] + [dict(bowl) for bowl in bowls]
    return days


def westpol_hint(record, today):
    """Hinweis zur Karte ohne Datum aus den beobachteten Änderungen (siehe Kopf der Datei)."""
    monday = today - timedelta(days=today.weekday())
    first = date.fromisoformat(record["first_seen"])
    short = lambda day: f"{day.day}.{day.month}."
    if record.get("changed") and first >= monday - timedelta(days=2):
        return (f"Die Karte auf der Webseite hat kein Datum. Sie hat sich am {short(first)} geändert "
                "und ist damit die Karte dieser Woche.", "current")
    if first < monday - timedelta(days=2):
        return (f"Die Karte auf der Webseite hat kein Datum und ist seit {short(first)} unverändert. "
                "Sie ist vermutlich nicht mehr aktuell – bitte im Lokal nachfragen.", "stale")
    return (f"Die Karte auf der Webseite hat kein Datum. WU Food hat sie am {short(first)} zum ersten Mal gesehen. "
            "Sobald sie sich ändert, ist klar, dass die neue Wochenkarte online ist.", "unknown")


def parse_chili(text, monday):
    """Feste Mittagskarte: "Di.-Fr.", Gericht und Preis in eigenen Zeilen; Suppe oder Salat inklusive."""
    rows = rows_between(text, r"^Mittagskarte$", r"^Getränke")
    included = any("inklusi" in row.lower() for row in rows)
    items, pending = [], []
    for row in rows[1:]:
        if re.fullmatch(PRICE, row):
            name = w.clean(" ".join(pending))
            pending = []
            if re.search(r"suppe|salat|dessert", name, re.I) and not re.search(r"\b(mit|auf)\b", name, re.I):
                continue  # Suppe/Salat (inklusive) und Tagesdessert sind keine Hauptgerichte
            items.append(w.dish(name, euro(row), description="Mittagskarte" + (" · Tagessuppe oder Grünsalat inklusive" if included else "")))
        elif not re.search(r"inklusi|\d{1,2}:\d{2}|feiertag\)?$|^\(?außer", row, re.I):
            pending.append(row)
    if len(items) < 3:
        raise ValueError("Chili & Pfeffer: Mittagskarte nicht sicher gelesen")
    days_text = " ".join(rows[:3])
    open_days = (1, 2, 3, 4) if re.search(r"Di\.?\s*[-–]\s*Fr", days_text) else tuple(range(5))
    return {(monday + timedelta(days=i)).isoformat(): [dict(item) for item in items] for i in open_days}


def parse_pars(text, monday):
    """Tagesspezialitäten je Wochentag aus der Speisekarte (PDF): Name, Preis "¤ 17,-", Beschreibung."""
    rows = [row for row in rows_between(text, r"^Tagesspezialitäten", r"^Vorspeisen$") if row.strip()]
    days, current, entries = {}, None, []
    for row in rows:
        heading = re.fullmatch(r"(Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag):?", row)
        if heading:
            current = heading.group(1)
            continue
        entries.append((current, row))
    prices = [i for i, (_, row) in enumerate(entries) if re.fullmatch(r"[¤€]\s*\d+,(?:\d{2}|-)", row)]
    for n, p in enumerate(prices):
        day_name, raw = entries[p]
        if day_name not in DAY_NAMES:
            continue
        name = entries[p - 1][1]
        following = prices[n + 1] - 1 if n + 1 < len(prices) else len(entries)
        detail = w.clean(" ".join(row for _, row in entries[p + 1:following]))
        detail = re.sub(r"\s*\([A-R](,\s*[A-R])*\)", "", detail)
        value = float(re.search(r"(\d+),(\d{2}|-)", raw).group(1)) + (int(raw[-2:]) / 100 if raw[-1].isdigit() else 0)
        day = monday + timedelta(days=DAY_NAMES.index(day_name))
        days.setdefault(day.isoformat(), []).append(w.dish(f"{w.clean(name)} – {detail}", round(value, 2),
                                                           description=f"Tagesspezialität (jeden {day_name})"))
    if len(days) < 3:
        raise ValueError("Pars: Tagesspezialitäten nicht sicher gelesen")
    return days


def nguyen_blocks(raw):
    import fitz  # PyMuPDF (in requirements)
    document = fitz.open(stream=raw, filetype="pdf")
    return [[round(b[0], 1), round(b[1], 1), round(b[2], 1), round(b[3], 1), b[4]] for b in document[0].get_text("blocks")]


def parse_nguyen(blocks, monday):
    """Mittagsmenü aus dem PDF: nur die Spalte unter der Überschrift "MITTAGSMENÜ" (der reine Text mischt Spalten)."""
    heading = next((b for b in blocks if b[4].strip().startswith("MITTAGSMENÜ")), None)
    if not heading:
        raise ValueError("Nguyen's: Mittagsmenü im PDF nicht gefunden")
    price = re.search(r"MITTAGSMENÜ\s+(\d{1,2})(?:[.,](\d{2}))?", heading[4])
    if not price:
        raise ValueError("Nguyen's: Preis des Mittagsmenüs fehlt")
    value = int(price.group(1)) + int(price.group(2) or 0) / 100
    column = [b for b in blocks if heading[0] - 5 <= b[0] <= heading[0] + 60 and b[1] > heading[1]]
    column.sort(key=lambda b: b[1])
    stop = next((b[1] for b in column if b[4].strip().startswith("Alle vegetarischen")), heading[1] + 260)
    names = [b[4].strip() for b in column if b[1] < stop and re.fullmatch(r"[A-ZÄÖÜ ]{4,}", b[4].strip())]
    info = " ".join(b[4] for b in column if b[1] < stop)
    if len(names) < 5:
        raise ValueError("Nguyen's: Gerichte des Mittagsmenüs nicht sicher gelesen")
    detail = "Mittagsmenü" + (" · Gemüsesuppe und Sommerrolle inklusive" if "Sommerrolle" in info else "")
    items = [w.dish(titled(name), round(value, 2), description=detail) for name in names]
    return {(monday + timedelta(days=i)).isoformat(): [dict(item) for item in items] for i in NGUYEN_DAYS}


def pdf_link(raw, base, label):
    """Link auf das aktuelle Karten-PDF über die Beschriftung oder den Dateinamen (Dateinamen ändern sich)."""
    from urllib.parse import urljoin
    page = raw.decode("utf-8", "replace")
    for href, text in re.findall(r'<a[^>]+href="([^"]+\.pdf)"[^>]*>(.*?)</a>', page, re.S):
        if re.search(label, re.sub(r"<[^>]+>", " ", text) + " " + href, re.I):
            return urljoin(base, href)
    raise ValueError("Karten-PDF nicht verlinkt: " + label)


def strip_codes(text):
    """Allergen- und Ernährungskürzel am Ende entfernen: "(A,C,E)", " A,F", "(v gf)", "(gf, opt. v)"."""
    text = re.sub(r"\s*\((?:[A-R](?:\s*,\s*[A-R])*|v|gf|v\s*gf|gf,\s*opt\.\s*v|opt\.\s*v)\)", "", text)
    return w.clean(re.sub(r"\s+[A-R](?:,[A-R])*\s*$", "", text))


def parse_kimizu(blocks, monday):
    """Business Lunch (PDF, mehrspaltig): nur die mittlere Spalte unter "BUSINESS LUNCH", gegliedert nach Überschriften."""
    head = next((b for b in blocks if b[4].strip().startswith("BUSINESS LUNCH")), None)
    if not head:
        raise ValueError("Kimizu: Business Lunch im PDF nicht gefunden")
    column = sorted((b for b in blocks if head[0] - 75 <= b[0] <= head[0] + 100 and b[1] > head[1]), key=lambda b: b[1])
    section, items = "", []
    for block in column:
        for line in (x.strip() for x in block[4].splitlines()):
            if not line or line.startswith("Gerne erhalten"):
                continue
            if re.fullmatch(r"[A-ZÄÖÜ&\s]{6,}", line):
                section = line.title()
                continue
            found = re.match(r"(.+?)\s+(\d{1,2})\.(\d{2})\b(.*)$", line)
            if not found or re.search(r"\d+\s*Stk\.|0,\d+L", line):
                continue
            name, price = w.clean(found.group(1)), int(found.group(2)) + int(found.group(3)) / 100
            more = [f"{n.strip()} {a},{c}" for n, a, c in re.findall(r"\|\s*([^|\d]+?)\s+(\d{1,2})\.(\d{2})", found.group(4))]
            if section.startswith("Ramen"):
                name = "Ramen " + name
            items.append(w.dish(name + (f" (auch {' / '.join(more)} €)" if more else ""), round(price, 2)))
    if len(items) < 8:
        raise ValueError("Kimizu: Business Lunch nicht sicher gelesen")
    text = " ".join(b[4] for b in blocks)
    detail = "Salat und Obst inklusive (Obst nur vor Ort)" if re.search(r"MIT SALAT UND OBST", text) else ""
    open_days = (1, 2, 3, 4) if re.search(r"DI\s*[–-]\s*FR", text) else tuple(range(5))
    return {(monday + timedelta(days=i)).isoformat(): [dict(item, description=detail) if detail else dict(item) for item in items]
            for i in open_days}


def parse_ditta(text, monday):
    """Wochenkarte "MITTAG 30.11.-4.12.": je Tag Suppe und Tagesspeise, dazu Eintopf und Salat der Woche."""
    rows = w.lines_of(text)
    period = re.search(r"MITTAG\s+(\d{1,2})\.(\d{1,2})\.?\s*[-–]\s*(\d{1,2})\.(\d{1,2})\.?", text)
    if not period:
        raise ValueError("ditta: Zeitraum fehlt")
    start = w.near_date(int(period.group(1)), int(period.group(2)), monday)
    if start != monday:
        raise NotThisWeek(f"ditta zeigt die Woche ab {start.isoformat()}")
    price = lambda label: euro(re.search(label + r"\s+" + PRICE, text).group(0))
    daily, small_soup = price(r"Tagesspeise"), price(r"Suppe klein")
    weekly_small, weekly_large = price(r"klein"), price(r"groß")
    def block(start_label, end_label):
        first = next(i for i, r in enumerate(rows) if r.upper().startswith(start_label))
        last = next((i for i in range(first + 1, len(rows)) if end_label and rows[i].upper().startswith(end_label)), len(rows))
        return rows[first + 1:last]
    def dish_text(lines):
        return strip_codes(" ".join(l for l in lines if not re.fullmatch(r"(WOCHE|klein.*|groß.*|MENÜ)", l)))
    weekly = [w.dish(dish_text(block("EINTOPF", "SALAT")), weekly_large, description=f"Eintopf der Woche · klein {weekly_small:.2f} €".replace(".", ",")),
              w.dish(dish_text(block("SALAT", "WOCHE")), weekly_large, description=f"Salat der Woche · klein {weekly_small:.2f} €".replace(".", ","))]
    days = {}
    names = ("MONTAG", "DIENSTAG", "MITTWOCH", "DONNERSTAG", "FREITAG")
    for index, name in enumerate(names):
        lines = block(name, names[index + 1] if index < 4 else "SUPPE KLEIN")
        soup = strip_codes(lines[0]) if lines and re.search(r"suppe", lines[0], re.I) else ""
        main = dish_text(lines[1:] if soup else lines)
        if len(main) < 4:
            continue
        days[(monday + timedelta(days=index)).isoformat()] = [
            w.dish(main, daily, included_soup=soup, description="Tagesspeise")] + [dict(x) for x in weekly]
    if len(days) < 3:
        raise ValueError("ditta: Tagesspeisen nicht sicher gelesen")
    return days


def parse_radatz(text, monday):
    """Wochenkarte der Filiale: "30.11.2026 - 06.12.2026", je Tag Gerichte mit Beilage, Allergenen und Preis."""
    period = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})\s*-\s*(\d{1,2})\.(\d{1,2})\.(\d{4})", text)
    if not period:
        raise ValueError("Radatz: Zeitraum fehlt")
    start = date(int(period.group(3)), int(period.group(2)), int(period.group(1)))
    if start != monday:
        raise NotThisWeek(f"Radatz zeigt die Woche ab {start.isoformat()}")
    rows = w.lines_of(text[period.end():])
    days, current, pending = {}, None, []
    for row in rows:
        heading = re.fullmatch(r"(Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag),\s*\d{1,2}\.\d{1,2}\.", row)
        if heading:
            current = DAY_NAMES.index(heading.group(1)) if heading.group(1) in DAY_NAMES else None
            pending = []
            continue
        if re.match(r"Saisonale|Unsere Tagesgerichte", row):
            break
        if current is None:
            continue
        if re.fullmatch(r"\d{1,2},\d{1,2}", row):
            if pending:
                day = (monday + timedelta(days=current)).isoformat()
                days.setdefault(day, []).append(w.dish(strip_codes(" ".join(pending)), euro(row)))
            pending = []
        elif not re.fullmatch(r"\([A-R](,\s*[A-R])*\)", row):
            pending.append(row)
    if len(days) < 3:
        raise ValueError("Radatz: Wochenkarte nicht sicher gelesen")
    return days


def parse_bombay(text, monday):
    """Feste Mittagsmenüs (Dienstag bis Freitag): "Chicken Curry mit Reis - 10,90 €", davor die Tagessuppe."""
    found = re.findall(r"([A-ZÄÖÜ][^\n*]+?)\s+-\s+" + PRICE + r"\s*€", text)
    if len(found) < 3:
        raise ValueError("Bombay: Mittagsmenüs nicht sicher gelesen")
    soup = "Tagessuppe" if re.search(r"Tagessuppe\s*\n?\s*\*\*\*", text) else ""
    items = [w.dish(w.clean(name), euro(f"{a},{b}"), included_soup=soup) for name, a, b in found]
    open_days = (1, 2, 3, 4) if re.search(r"Dienstag\s*-\s*Freitag", text) else tuple(range(5))
    return {(monday + timedelta(days=i)).isoformat(): [dict(item) for item in items] for i in open_days}


def parse_froemmel(text, monday):
    """Mittagstisch "Mo 30.11.2026 – Fr 04.12.2026": je Tag zwei Gerichte mit "EUR 10,90"."""
    period = re.search(r"Mo\s+(\d{1,2})\.(\d{1,2})\.(\d{4})", text)
    if not period:
        raise ValueError("froemmel's: Zeitraum fehlt")
    if date(int(period.group(3)), int(period.group(2)), int(period.group(1))) != monday:
        raise NotThisWeek("froemmel's zeigt eine andere Woche")
    rows = w.lines_of(text[period.end():])
    days, current, pending = {}, None, ""
    for row in rows:
        if row in DAY_NAMES:
            current, pending = DAY_NAMES.index(row), ""
            continue
        if row.startswith("Vorbestellungen"):
            break
        cost = re.fullmatch(r"EUR\s+" + PRICE, row)
        if cost and current is not None and pending:
            days.setdefault((monday + timedelta(days=current)).isoformat(), []).append(w.dish(strip_codes(pending), euro(row)))
            pending = ""
        elif current is not None:
            pending = row
    if len(days) < 3:
        raise ValueError("froemmel's: Mittagstisch nicht sicher gelesen")
    return days


def parse_lin(text, monday):
    """Mittagsmenü-Karte (PDF): M1–M17 mit Preis; Suppe oder Mini-Frühlingsrollen inklusive."""
    rows = w.lines_of(text)
    items, group, pending = [], "", None
    for row in rows:
        number = re.match(r"M\d{1,2}\.\s*(.+)$", row)
        if number:
            pending = number.group(1)
            if group and re.match(r"Mit\b", pending):
                pending = group + " " + pending[0].lower() + pending[1:]
            continue
        if re.fullmatch(PRICE, row) and pending:
            items.append(w.dish(strip_codes(pending), euro(row)))
            pending = None
        elif re.fullmatch(r"(Gebratene[rn]?\s+\w+)", row):
            group = row
    if len(items) < 8:
        raise ValueError("Lin: Mittagsmenü nicht sicher gelesen")
    detail = ("Miso Suppe, pikante Suppe oder Mini-Frühlingsrollen inklusive"
              if re.search(r"Menüs mit Miso Suppe", text) else "")
    return {(monday + timedelta(days=i)).isoformat(): [dict(item, description=detail) for item in items] for i in range(5)}


CJK = re.compile(r"[\u3000-\u30ff\u4e00-\u9fff]")


def parse_matchakomachi(text, monday):
    """Speisekarte (PDF): Bento des Tages (wechselt Mo/Di, Mi/Do, Fr–So) und die Ramen."""
    rows = w.lines_of(text)
    price_line = re.compile(r"^(\d{1,2}),(\d{2})$")
    start = next((i for i, r in enumerate(rows) if r.replace(" ", "") == "BENTO" and i + 1 < len(rows) and "Bentos" in rows[i + 1]), None)
    if start is None:
        raise ValueError("Matcha Komachi: Bento-Teil nicht gefunden")
    included = "Misosuppe, Reis und 3 Beilagen inklusive" if re.search(r"Misosuppe, Reis und\s+3 verschiedenen Beilagen", text) else ""
    groups = {"MO・DI": (0, 1), "MI・DO": (2, 3), "FR・SA・SO": (4,)}
    days, current, pending = {}, None, None
    for row in rows[start + 1:]:
        key = row.replace(" ", "")
        if key in groups:
            current, pending = groups[key], None
            continue
        if re.fullmatch(r"[A-Z]{6,}\*?", row) or row.startswith("DESSERT"):
            break
        if current is None or CJK.search(row):
            continue
        cost = price_line.match(row)
        if cost and pending:
            for i in current:
                days.setdefault((monday + timedelta(days=i)).isoformat(), []).append(
                    w.dish(pending, euro(row), description=included))
            pending = None
        elif row.endswith("Bento"):
            pending = row
    ramen, pending = [], None
    for row in rows[next((i for i, r in enumerate(rows) if r.replace(" ", "") == "RAMEN"), 0):]:
        name = re.match(r"((?:Miso|Shoyu|Chili) Ramen)\s", row)
        if name:
            pending = name.group(1)
        elif pending and price_line.match(row):
            ramen.append(w.dish(pending, euro(row)))
            pending = None
        if len(ramen) == 3:
            break
    if len(days) < 5:
        raise ValueError("Matcha Komachi: Bentos nicht für alle Tage gelesen")
    for rows_of_day in days.values():
        rows_of_day.extend(dict(item) for item in ramen)
    return days


def parse_mitalles(text, monday):
    """Döner-Karte auf der Startseite (gilt Montag bis Samstag): Hausbrot/Dürüm/Tombik, Falafel, Teller."""
    def block(title, following):
        found = re.search(re.escape(title) + r"\n(.*?)\n" + following, text, re.S)
        if not found:
            raise ValueError("Mit Alles: Abschnitt fehlt: " + title)
        return found.group(1)
    def sizes(part, meat):
        found = re.search(meat + r"\n(\d{1,2},\d{2}) / (\d{1,2},\d{2}) €", part)
        if not found:
            raise ValueError("Mit Alles: Preis fehlt: " + meat)
        return euro(found.group(1)), found.group(2)
    bread = block("Hausbrot\nA, G", "Dürüm")
    plate = block("Teller\nA, G, L**", "Alexander der Große")
    falafel = re.search(r"Hippie Hummus Falafel\n.*?\nHausbrot\n(\d{1,2},\d{2}) €", text, re.S)
    sauces = "2 Saucen nach Wahl inklusive" if re.search(r"Döner Saucen \(2 nach Wahl inklusive\)", text) else ""
    items = []
    for meat in ("Hendl", "Rind"):
        small, large = sizes(bread, meat)
        items.append(w.dish(f"Döner {meat} im Hausbrot, Dürüm oder Tombik-Sandwich (120 g, 170 g: {large} €)", small, description=sauces))
    if falafel:
        items.append(w.dish("Hippie Hummus Falafel im Hausbrot, Dürüm oder Sandwich", euro(falafel.group(1))))
    for meat in ("Hendl", "Rind"):
        small, large = sizes(plate, meat)
        items.append(w.dish(f"Döner-Teller {meat} mit Salat und Pommes oder Reis (150 g, 200 g: {large} €)", small))
    return {day.isoformat(): [dict(item) for item in items] for day in w.week_dates(monday)}


KANTINE_INFO = {}  # Hinweise je Tag der zuletzt gelesenen Kantinenwoche
KANTINE_COURSES = {"🍲": "Suppe", "🍽": "Hauptspeise", "🥗": "Salat"}


def parse_kantine(text):
    """Pläne aus dem internen Bestellsystem (Text): {Datum: {"dishes": [...], "note": "..."}}.

    Persönliche Angaben (eigene Bestellungen, gesperrte Woche) werden nicht übernommen.
    """
    plan, day, entry, label, course, sides = {}, None, None, "", "", []

    def close():
        if day and entry is not None:
            if sides:
                for row in entry["dishes"]:
                    row["description"] = " · ".join(part for part in (row.get("description"), "Dazu " + " oder ".join(sides)) if part)
            plan[day] = entry

    lines = [line.strip() for line in text.splitlines()]
    index = 0
    while index < len(lines):
        line = lines[index]
        found = re.fullmatch(r"(Montag|Dienstag|Mittwoch|Donnerstag|Freitag),\s*(\d{1,2})\.(\d{1,2})\.(\d{2,4})", line)
        if found:
            close()
            year = int(found.group(4)) + (2000 if len(found.group(4)) == 2 else 0)
            day, entry, label, course, sides = date(year, int(found.group(3)), int(found.group(2))).isoformat(), {"dishes": []}, "", "", []
        elif day is None or not line or re.match(r"(Mittagstisch-Bestellungen|KW\s*\d+|Diese Woche|Noch keine Bestellungen|🔒)", line):
            pass
        elif line == "Kein Angebot":
            entry["note"] = "Kein Angebot."
        elif line.startswith("ⓘ"):
            entry["info"] = w.clean(line.lstrip("ⓘ"))
        elif re.fullmatch(r"\d{1,2}:\d{2}\s*[–-]\s*\d{1,2}:\d{2}", line):
            entry["hours"] = line
        elif line[:1] in KANTINE_COURSES:
            course = KANTINE_COURSES[line[:1]]
        elif re.fullmatch(r"Bio .*Buffet", line):
            course = w.clean(line)
        elif line.startswith("🌿"):
            label = "Vegan"
        elif line.startswith("🥩"):
            label = "Traditionell"
        elif line.startswith("Allergene") or line in ("- oder -", "oder") or line.startswith("hergestellt mit"):
            pass
        elif line.startswith("Gebäckkorb"):
            sides.append("Gebäckkorb (Bio)")
        elif line.startswith("Aus dem Obstkorb"):
            sides.append("Obst")
        elif line.startswith("Bio-Fruchtjoghurt"):
            sides.append("Bio-Fruchtjoghurt")
        elif label:
            name = w.clean(line)
            # Fortsetzungszeile ("dazu Bulgur") gehört zum vorigen Gericht.
            if entry["dishes"] and entry["dishes"][-1].get("_label") == label and re.match(r"(dazu|mit|und)\b", name):
                entry["dishes"][-1]["name"] += " " + name
            else:
                entry["dishes"].append({"name": name, "price": None, "_label": label,
                                        "description": " · ".join(part for part in (label, course) if part)})
        index += 1
    close()
    for entry in plan.values():
        for row in entry["dishes"]:
            row.pop("_label", None)
            row["priceLabel"] = " "
    return plan


def kantine_days(monday, text=None):
    text = KANTINE.read_text(encoding="utf-8") if text is None else text
    plan = parse_kantine(text)
    days, notes, info = {}, {}, {}
    for day in w.week_dates(monday):
        entry = plan.get(day.isoformat())
        if entry is None:
            continue
        if entry["dishes"]:
            days[day.isoformat()] = entry["dishes"]
            if entry.get("info"):
                info[day.isoformat()] = entry["info"]  # Hinweis zum Tag ("Suppen-Buffet am Montag")
        else:
            notes[day.isoformat()] = entry.get("note") or "Gerichte noch nicht angegeben."
    if not days and not notes:
        raise NotThisWeek("Kantine: für diese Woche ist noch kein Plan hinterlegt")
    KANTINE_INFO.clear()
    KANTINE_INFO.update(info)
    return days, notes


# ---------------------------------------------------------------------------
# Zusammenführen
# ---------------------------------------------------------------------------

def html(get, key):
    return w.html_text(get(SOURCES[key]))


def read(identifier, monday, get):
    """(Tage, Hinweise je Tag) eines Lokals für die gesuchte Woche."""
    if identifier == "kantine":
        return kantine_days(monday)
    if identifier == "westpol":
        return parse_westpol(html(get, "westpol"), monday), {}
    if identifier == "lana":
        days = parse_lana_week(html(get, "lana"), monday)
        try:
            for day, rows in parse_lana_day(html(get, "lana-tag"), monday).items():
                days[day] = rows + days.get(day, [])
        except Exception as error:  # das Tagesmenü ist eine Ergänzung; die Wochenkarte gilt auch ohne
            print(f"Lana: Tagesmenü – {error}", flush=True)
        return days, {}
    if identifier == "marks":
        return parse_marks(html(get, "marks"), monday)
    if identifier == "chilipfeffer":
        return parse_chili(html(get, "chilipfeffer"), monday), {}
    if identifier == "pars":
        return parse_pars(w.pdf_text(get(SOURCES["pars"])), monday), {}
    if identifier == "nguyen":
        return parse_nguyen(nguyen_blocks(get(SOURCES["nguyen"])), monday), {}
    if identifier == "matchakomachi":
        page = get(SOURCES["matchakomachi"])
        return parse_matchakomachi(w.pdf_text(get(pdf_link(page, SOURCES["matchakomachi"], r"\.pdf"))), monday), {}
    if identifier == "mitalles":
        return parse_mitalles(html(get, "mitalles"), monday), {}
    if identifier == "kimizu":
        return parse_kimizu(nguyen_blocks(get(pdf_link(get(SOURCES["kimizu"]), SOURCES["kimizu"], r"LUNCH"))), monday), {}
    if identifier == "ditta":
        return parse_ditta(w.pdf_text(get(pdf_link(get(SOURCES["ditta"]), SOURCES["ditta"], r"MITTAGSKARTE"))), monday), {}
    if identifier == "radatz":
        return parse_radatz(html(get, "radatz"), monday), {}
    if identifier == "bombay":
        return parse_bombay(html(get, "bombay"), monday), {}
    if identifier == "froemmel":
        return parse_froemmel(html(get, "froemmel"), monday), {}
    if identifier == "lin":
        return parse_lin(w.pdf_text(get(pdf_link(get(SOURCES["lin"]), SOURCES["lin"], r"Mittagsmen"))), monday), {}
    raise KeyError(identifier)


def plausible(days, monday):
    allowed = {day.isoformat() for day in w.week_dates(monday)}
    for day, rows in days.items():
        if day not in allowed:
            raise ValueError(f"Tag {day} liegt außerhalb der Woche")
        for row in rows:
            if not 4 <= len(row["name"]) <= 300 or not re.search(r"[A-Za-zÄÖÜäöü]{3}", row["name"]):
                raise ValueError(f"unplausibler Gerichtname am {day}: {row['name'][:60]!r}")
            if row.get("price") is not None and not 2 <= row["price"] <= 60:
                raise ValueError(f"unplausibler Preis am {day}: {row['price']}")
    return days


def build(previous, monday, now, get=w.http_get):
    today = now.astimezone(w.TZ).date()
    same_week = (previous or {}).get("weekStart") == monday.isoformat()
    earlier = {row["id"]: row for row in (previous or {}).get("restaurants", [])}
    restaurants = []
    for base in RESTAURANTS:
        identifier = base["id"]
        old = earlier.get(identifier, {})
        record = {key: value for key, value in (old.get("import") or {}).items() if key in ("fingerprint", "first_seen", "changed")}
        state, message, days, notes, extra = "ok", "", {}, {}, {}
        try:
            days, notes = read(identifier, monday, get)
            days = plausible(days, monday)
            if identifier == "lana" and same_week:  # Tagesmenüs vergangener Tage dieser Woche behalten
                for day, rows in (old.get("days") or {}).items():
                    daily = [row for row in rows if row.get("description") == "Mittagsmenü"]
                    if daily and day < today.isoformat() and not any(r.get("description") == "Mittagsmenü" for r in days.get(day, [])):
                        days[day] = daily + days.get(day, [])
            if identifier in UNDATED_OR_STANDING:
                # Fingerabdruck des Karteninhalts ohne Datum: wann hat er sich zuletzt geändert?
                content = mark([[r["name"], r.get("price"), r.get("included_soup", "")] for _, rows in sorted(days.items())
                                for r in rows] if identifier == "westpol" else sorted({r["name"] for rows in days.values() for r in rows}))
                if record.get("fingerprint") != content:
                    record = {"fingerprint": content, "first_seen": today.isoformat(), "changed": bool(record.get("fingerprint"))}
                record = {key: record[key] for key in ("fingerprint", "first_seen", "changed") if key in record}
            if identifier == "westpol":
                hint, hint_state = westpol_hint(record, today)
                extra = {"menuHint": hint, "menuHintState": hint_state}
            if identifier == "kantine" and KANTINE_INFO:
                extra = {"dayNotes": dict(KANTINE_INFO)}
        except NotThisWeek as reason:
            state, message = "not_published", str(reason)
            days, notes = (old.get("days") or {}, old.get("emptyNotes") or {}) if same_week else ({}, {})
            record = {key: record[key] for key in ("fingerprint", "first_seen", "changed") if key in record}
        except Exception as error:  # Abruf- oder Lesefehler: guten Stand derselben Woche behalten
            state, message = "error", f"{type(error).__name__}: {error}"[:240]
            days, notes = (old.get("days") or {}, old.get("emptyNotes") or {}) if same_week else ({}, {})
            extra = {key: old[key] for key in ("menuHint", "menuHintState", "dayNotes") if key in old and same_week}
            record = {key: record[key] for key in ("fingerprint", "first_seen", "changed") if key in record}
        # Ruhetage laut Webseite und Feiertage. Feste Karten und die Karte ohne Datum gelten an Feiertagen nicht;
        # datierte Karten (Lana-Tagesmenü, Marks, Kantine) nur, wenn sie für den Feiertag ausdrücklich etwas nennen.
        for offset, text in CLOSED_DAYS.get(identifier, {}).items():
            day = (monday + timedelta(days=offset)).isoformat()
            days.pop(day, None)
            notes.setdefault(day, text)
        for day in w.week_dates(monday):
            name = holiday(day)
            if name and identifier != "kantine":
                if identifier in UNDATED_OR_STANDING or identifier in ("lana", "froemmel"):
                    days.pop(day.isoformat(), None)
                if not days.get(day.isoformat()):
                    notes[day.isoformat()] = f"Feiertag ({name}) – kein Mittagsmenü angegeben."
        complete = {day.isoformat(): days.get(day.isoformat(), []) for day in w.week_dates(monday)}
        entry = {**base, "days": complete, **({"emptyNotes": notes} if notes else {}), **extra,
                 "import": {"state": state, "message": message, **record}}
        restaurants.append(entry)
        print(f"{base['name']}: {state}" + (f" – {message}" if message else "")
              + " | Gerichte je Tag: " + ", ".join(str(len(rows)) for rows in complete.values()), flush=True)
    content = {"title": "Mittag Lerchenfelder Straße", "weekStart": monday.isoformat(), "restaurants": restaurants}
    unchanged = previous and {key: previous.get(key) for key in content} == content
    return {**content, "updatedAt": previous["updatedAt"] if unchanged else now.isoformat(timespec="seconds")}


def main():
    now = datetime.now(w.TZ)
    previous = json.loads(OUTPUT.read_text(encoding="utf-8")) if OUTPUT.exists() else None
    result = build(previous, w.target_week(now), now)
    if result == previous:
        print("Wien: keine Änderung")
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("Wien: Stand geschrieben")
    return 0


if __name__ == "__main__":
    sys.exit(main())
