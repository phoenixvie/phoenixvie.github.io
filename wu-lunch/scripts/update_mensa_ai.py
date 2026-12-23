#!/usr/bin/env python3
"""Guarded Mensa PDF -> multimodal AI -> verified weekly menu import.

Runs *after* the existing deterministic importer. A failed AI run leaves existing
Mensa menu entries untouched, records the failure, and never guesses prices.
Requires ANTHROPIC_API_KEY (Claude API). Successful source hash/week/validator matches avoid API calls.
"""
import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz
import attempts
from menu_sanity import clean_item

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "ai-pilot" / "results"
DATA = ROOT / "data" / "menus.json"
JS = ROOT / "data.js"
STATUS = ROOT / "status.json"
CANDIDATE = ROOT / "data" / "mensa-ai-candidate.json"
TZ = ZoneInfo("Europe/Vienna")
REVIEW_VERSION = "ai-pdf-11-short-week"
EXTRACTION_VERSION = "pdf-layout-v3-merged-groups"
# Selbstkorrektur: So oft darf das Modell eine von den Prüfungen abgelehnte
# Antwort anhand der konkreten Befunde und derselben Originalquelle nachbessern.
MAX_CORRECTIONS = 3
SOURCE_FILE = ROOT / "ai-pilot" / "ai_direct.py"

spec = importlib.util.spec_from_file_location("mensa_ai_direct", SOURCE_FILE)
ai = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ai)

spec2 = importlib.util.spec_from_file_location("mensa_legacy", ROOT / "scripts" / "update_menus.py")
legacy = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(legacy)

VALID_CATEGORIES = {
    "tagessuppe": "Tagessuppe",
    "powered by plants veggie": "Powered by plants / Veggie",
    "powered by plants": "Powered by plants / Veggie",
    "tagesuppe": "Tagessuppe",
    "veggie": "Powered by plants / Veggie",
    "meaty": "Meaty",
    "global grill": "Global & Grill",
    "soup deal": "Soup Deal",
    "pizza": "Pizza",
    "pizza co": "Pizza & Co",
    "bowls": "Bowls",
    "bowls co": "Bowls & Co",
    "pasta": "Pasta",
    "pasta co": "Pasta & Co",
    "weekly special": "Weekly Special",
    "menüoption": "Menüoption",
    "ausgabe 1 2": "Ausgabe 1+2",
    "ausgabe 3 4": "Ausgabe 3+4",
    "ausgabe 5": "Ausgabe 5",
    "ausgabe 6": "Ausgabe 6",
    "ausgabe 7": "Ausgabe 7",
    "ausgabe 8": "Ausgabe 8",
}
STOPWORDS = {"mit", "und", "oder", "euro", "menü", "menu", "der", "die", "das", "von", "den", "dem", "für", "auf", "aus", "ein", "eine"}


def normalize(value):
    return re.sub(r"[^a-z0-9äöüß]+", " ", str(value).casefold()).strip()


def days_digest(days):
    return hashlib.sha256(json.dumps(days, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def cached_candidate(monday, source, model):
    """Quarantined model output is reusable, never itself a publication approval."""
    if not CANDIDATE.exists() or CANDIDATE.stat().st_size > 2_000_000:
        return None
    try:
        record=json.loads(CANDIDATE.read_text(encoding='utf-8'))
        if (record.get('week_start')==monday.isoformat() and record.get('model')==model
            and record.get('extraction_version')==EXTRACTION_VERSION
            and record.get('source',{}).get('sha256')==source['sha256']
            and record.get('source',{}).get('url')==source['url']
            and (record.get('validated_by')==REVIEW_VERSION or record.get('attempted_validator_version')!=REVIEW_VERSION)):
            return record
    except (ValueError,TypeError,AttributeError):
        pass
    return None


def closed_days(raw, monday):
    """Geschlossene Tage laut Messung im Original-PDF (leere Tagesspalte), nie nach Angabe des Modells."""
    with fitz.open(stream=raw, filetype="pdf") as doc:
        found = [_page_columns(page)[2] for page in doc]
    closed = set.intersection(*found) if found else set()
    return {(monday+timedelta(days=i)).isoformat() for i in closed}


def _page_columns(page):
    headers = [page.search_for(day.upper()) for day in legacy.WEEKDAYS]
    if any(len(h) != 1 for h in headers):
        raise ValueError("Mensa: Tagesüberschriften nicht eindeutig messbar")
    centers = [(h[0].x0+h[0].x1)/2 for h in headers]
    if centers != sorted(centers):
        raise ValueError("Mensa: unbekannte Spaltenreihenfolge")
    edges = [centers[0]-(centers[1]-centers[0])/2] + [(a+b)/2 for a,b in zip(centers,centers[1:])] + [centers[-1]+(centers[-1]-centers[-2])/2]
    return centers, edges, legacy.mensa_closed_columns(page, edges, max(h[0].y1 for h in headers))


def pdf_layout(raw, monday):
    """Literal text regions plus independently measured merged/weekday cells.

    No dish interpretation: the model still reads the complete original PDF.
    Narrow white rectangles in this table are its actual cell separator lines.
    """
    result = []
    with fitz.open(stream=raw, filetype="pdf") as doc:
        for page in doc:
            centers, edges, closed = _page_columns(page)
            # Farbflächen und Linien enden an der letzten geöffneten Spalte (21.12.2026).
            last_open = max(i for i in range(5) if i not in closed)
            shapes = [v['rect'] for v in page.get_drawings() if v.get('fill') is not None]
            backgrounds = [r for r in shapes if r.width > edges[last_open+1]-edges[0] and r.height > 12]
            horizontal = [r for r in shapes if r.height < 1 and r.x0 <= edges[0]+3 and r.x1 > centers[last_open]]
            vertical = [r for r in shapes if r.width < 1 and r.height > 8]
            headings = []
            seen = set()
            for x,y,text in legacy.pdf_lines(page):
                category = VALID_CATEGORIES.get(normalize(text))
                if x >= edges[0] or not category or category in seen:
                    continue
                boxes = [r for r in backgrounds if r.y0 <= y < r.y1 and r.x0 < edges[0]]
                if not boxes:
                    continue
                box = min(boxes, key=lambda r:r.height)
                top = max([box.y0] + [r.y0 for r in horizontal if box.y0 <= r.y0 <= y])
                headings.append((category,top,box))
                seen.add(category)
            # The conditional Smart-Menü banner is its own merged row, not
            # an included service of every adjacent main dish.
            for x,y,text in legacy.pdf_lines(page):
                if re.search(r'Smart\s*Men[üu]',text,re.I):
                    boxes=[r for r in backgrounds if r.y0<=y<r.y1]
                    if boxes and 'Menüoption' not in seen:
                        box=min(boxes,key=lambda r:r.height)
                        headings.append(('Menüoption',box.y0,box))
                        seen.add('Menüoption')
            headings.sort(key=lambda h:h[1])
            for i,(category,top,box) in enumerate(headings):
                # A category can continue across differently shaded subrows
                # without repeating its left label (e.g. Spezialpasta).
                bottom = headings[i+1][1] if i+1 < len(headings) else box.y1
                middle = (top+bottom)/2
                separated = [any(abs((r.x0+r.x1)/2-edge)<3 and r.y0 <= middle <= r.y1 for r in vertical) for edge in edges[1:-1]]
                def region(left,right):
                    text = "\n".join(v[2] for v in legacy.pdf_cell_word_lines(page,left,right,top,bottom))
                    # Preis über zwei Zeilen ("Stück €" / "3,90"): Betrag wieder hinter sein Eurozeichen setzen.
                    return re.sub(r"€[ ]*\n([^\n€]*?)[ ]*(?<![\d,.])(\d{1,3}[,.]\d{2})(?=\n|$)", r"€ \2\n\1", text)
                # Bowls has three offer panels rather than five weekday cells:
                # base offer, optional toppings, and Salad Deal. An off-grid
                # divider plus all three explicit labels prove this layout;
                # a partial weekday divider alone never makes a weekly offer.
                row_text = normalize(region(edges[0],edges[-1]))
                off_grid = any(edges[0]+3 < (r.x0+r.x1)/2 < edges[-1]-3
                               and r.y0 <= middle <= r.y1
                               and all(abs((r.x0+r.x1)/2-edge)>=3 for edge in edges)
                               for r in vertical)
                offer_panels = (category == 'Bowls & Co' and off_grid
                                and all(term in row_text for term in ('create your own','topping','salad deal')))
                shared = not any(separated[:last_open]) or offer_panels
                cells = {}
                for d in range(5):
                    if d in closed:
                        cells[(monday+timedelta(days=d)).isoformat()] = ""
                        continue
                    # A real merged weekday group applies only to its own days.
                    first = max([0]+[j+1 for j in range(d) if separated[j]])
                    last = min([5]+[j+1 for j in range(d,4) if separated[j]])
                    cells[(monday+timedelta(days=d)).isoformat()] = region(
                        edges[0] if shared else edges[first],edges[-1] if shared else edges[last])
                result.append({"category":category,"scope":"whole_week" if shared else "weekday_cells" if all(separated[:last_open]) else "merged_weekday_cells",
                    "scope_basis":"shared_offer_panels" if offer_panels else "measured_dividers",
                    "tariff_text":region(box.x0,edges[0]),
                    "cells":cells})
    if not result:
        raise ValueError("Mensa: kein verifizierbares Tabellenlayout")
    return result


def content_terms(text):
    words = normalize(text).split()
    return {'sauce' if w=='sc' else w for w in words if len(w)>1 and not w.isdigit() and w not in STOPWORDS|{'xxx','laut','aushang','tagesaushang','feiertag','geschlossen','ruhetag','betriebsurlaub','wahlweise','inhalt','des','um','zum','nur','mach','jetzt'}}


def money_values(text):
    return {float((a or b).replace(',','.')) for a,b in re.findall(r'€\s*(\d+[,.]\d{1,2})|(\d+[,.]\d{1,2})\s*€',text)}


def confirmed_absent_allergen_notice(warning, result, native_text):
    """Allow one explicit absence notice only when source and output agree."""
    if normalize(warning) != 'für die tagesgerichte sind keine allergene als buchstabencodes angegeben':
        return False
    if any(item.get('allergens') for item in result.get('items') or []):
        return False
    return not re.search(r'(?i:\ballergene?\b)|\([A-Z](?:[\s,;/]+[A-Z])*\)', native_text)


DOUBT_MARKERS = (r'unklar|unles|nicht lesbar|unsicher|nicht sicher|widerspr|nicht eindeutig|uneindeutig|mehrdeutig|'
                 r'abgeleitet|geschätzt|vermut|möglicherweise|eventuell|evtl\.|fraglich|geraten|zweifel')


def resolved_notice_uncertainty(warning, days):
    """Zweifel an einem ausdrücklich offenen Aushang-Angebot, der vorsichtig aufgelöst wurde.

    Beispiel 17.11.2026: "Spezialpasta ist mit 'lt. Tagesaushang' bezeichnet ... die
    Zuordnung der € 8,20 ist unsicher; daher price_eur=null." Der unsichere Wert wird
    also gar nicht veröffentlicht. Das ist eine Information, kein Grund, die ganze
    Wochenkarte zu verwerfen. Wurde dagegen trotz Zweifel ein Preis übernommen, oder
    meldet das Modell Widersprüche/Unlesbares, blockiert die Warnung weiterhin.
    """
    text = warning.casefold()
    if 'aushang' not in text or re.search(r'widerspr|unles', text):
        return False
    open_rows = [r for rows in days.values() for r in rows if r.get('details_unpublished')]
    named = [r for r in open_rows
             if any(word in text for word in normalize(r['name']).split()
                    if len(word) >= 6 and word not in ('aushang', 'tagesaushang'))]
    return bool(named) and all(r['price'] is None for r in named)


def same_source_word(a,b,terms=()):
    from difflib import SequenceMatcher
    # German case endings change e.g. 'cremiger' to 'cremigem' when a model
    # joins literal cell fragments into a sentence. Preserve the whole stem.
    if (a==b or (min(len(a),len(b))>=6 and a[:-1]==b[:-1]) or
        SequenceMatcher(None,a,b).ratio()>=.90):
        return True
    # Same word with a plain German ending: the PDF repeats 'veganes ... (vegan)'
    # and the model keeps only one form. Stem of 5+ letters, ending only.
    short,long_=sorted((a,b),key=len)
    if len(short)>=5 and long_.startswith(short) and long_[len(short):] in ('e','es','en','er','em','n','s'):
        return True
    # Join/split orthographic compounds only if the entire other component is
    # independently present too: Petersil-Erdäpfel vs Petersilerdäpfel.
    for whole,part in ((a,b),(b,a)):
        if len(part)>=4:
            rest=whole[len(part):] if whole.startswith(part) else whole[:-len(part)] if whole.endswith(part) else ''
            if len(rest)>=4 and rest in terms:
                return True
    return False


def date_weekly_offers(result, layout, closed):
    """Wochenangebot ohne Datum (z. B. "Smart Menü") auf alle geöffneten Tage legen.

    Nur für Bereiche, die im PDF nachweislich über die ganze Woche gehen; alles andere bleibt undatiert und fällt durch.
    """
    weekly = {s['category']: [day for day in s['cells'] if day not in closed]
              for s in layout if s['scope'] == 'whole_week'}
    items = []
    for item in result.get('items') or []:
        days = weekly.get(VALID_CATEGORIES.get(normalize(item.get('category'))))
        items.extend([{**item, 'date': day} for day in days] if days and not item.get('date') else [item])
    return {**result, 'items': items}


def validate_layout(days, layout, closed=frozenset()):
    """Check date/category scope, printed tariffs, and coverage of literal cells.

    Collects every rejected cell so one correction round can fix them together.
    """
    problems = []
    for section in layout:
        category = section['category']
        for day,text in section['cells'].items():
            rows = [r for r in days[day] if r['category']==category]
            expected = content_terms(text)
            if category == 'Soup Deal' and not expected and day not in closed:
                expected = content_terms(category)
            # Prices alone and XXX are not an offered dish.
            expected = {w for w in expected if not re.fullmatch(r'\d+',w)}
            if not expected:
                if rows:
                    problems.append('Mensa: Gericht in leerer/XXX-Zelle: '+day+' '+category)
                    continue
                continue
            if not rows:
                problems.append('Mensa: Angebotsbereich fehlt: '+day+' '+category)
                continue
            actual = content_terms(' '.join(r['name']+' '+r.get('description','') for r in rows))
            # Count small spelling differences without allowing whole dishes to disappear.
            covered=sum(any(same_source_word(w,v,expected|actual) for v in actual) for w in expected)
            if covered/len(expected)<.88:
                problems.append('Mensa: unvollständige Tabellenzelle: '+day+' '+category+' fehlt '+', '.join(sorted(expected-actual))[:120])
                continue
            price_text=text+'\n'+section['tariff_text']
            prices=money_values(price_text)
            shown_prices={r['price'] for r in rows if r['price'] is not None} | money_values(' '.join(r.get('description','') for r in rows))
            if not prices <= shown_prices:
                problems.append('Mensa: Angebot/Aufpreis fehlt: '+day+' '+category+' '+str(sorted(prices-shown_prices)))
                continue
            for row in rows:
                words=content_terms(row['name'])
                source_words=content_terms(price_text)
                if words and sum(any(same_source_word(w,v,words|source_words) for v in source_words) for w in words)/len(words)<.85:
                    problems.append('Mensa: Gericht nicht in seiner Tageszelle: '+day+' '+row['name'])
                    continue
                if row['price'] is not None and row['price'] not in prices:
                    problems.append('Mensa: Preis nicht in Tageszelle/Tarifspalte: '+day+' '+category)
                    continue
    if problems:
        more = f" (+{len(problems)-6} weitere)" if len(problems) > 6 else ""
        raise ValueError("; ".join(problems[:6]) + more)


def independent_period(pdf_bytes, monday):
    """Independent textual validity check; AI alone cannot confirm PDF dates."""
    if not pdf_bytes.startswith(b"%PDF-") or len(pdf_bytes) > 7_000_000:
        raise ValueError("Mensa: kein zulässiges Original-PDF")
    with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
        if not 1 <= len(document) <= 4:
            raise ValueError("Mensa: unerwartete Seitenzahl")
        extracted = "\n".join(p.get_text("text") for p in document)
    found = legacy.period(extracted)
    if found is None:
        # PDF fonts sometimes garble the first date, but preserve explicit
        # ISO week and readable end date. Both must match this target week.
        match = re.search(r"\bKW\s*(\d{1,2})\b", extracted, re.I)
        dates = re.findall(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", extracted)
        if match and int(match.group(1)) == monday.isocalendar().week:
            for day, month, year in dates:
                try:
                    end = date(int(year), int(month), int(day))
                    if end in (monday + timedelta(days=4), monday + timedelta(days=3)):
                        found = (monday, end)
                        break
                except ValueError:
                    continue
    if not legacy.week_identity(found, monday, extracted):
        raise ValueError("Mensa: PDF-Woche nicht unabhängig verifiziert")
    return extracted


def validate_menu(result, original_text, monday, pdf_url, closed=frozenset()):
    """Return all five days or raise; never trust model confidence as proof.

    `closed`: im PDF gemessene geschlossene Tage (closed_days); nur sie dürfen leer sein.
    """
    if result.get("status") != "found":
        raise ValueError("Mensa: KI-Status " + str(result.get("status")) + "; Warnungen: " + json.dumps(result.get("warnings"), ensure_ascii=False)[:400])
    items = result.get("items") or []
    if not 10 <= len(items) <= 80:
        raise ValueError("Mensa: ungewöhnlich wenige oder viele Gerichte")
    days = {(monday + timedelta(days=i)).isoformat(): [] for i in range(5)}
    seen = set()
    pdf_words = set(normalize(original_text).split())
    def check_item(item):
        day = item.get("date")
        if day not in days:
            raise ValueError("Mensa: fehlender oder falscher Wochentag")
        name = item.get("name")
        pizza_station = VALID_CATEGORIES.get(normalize(item.get("category"))) == "Ausgabe 5"
        if not isinstance(name, str) or not ((pizza_station and name.strip() == "Pizza") or 8 <= len(name.strip()) <= 160):
            raise ValueError("Mensa: beschädigter Gerichtname")
        if not re.match(r'["„“«(]?[0-9½¼A-ZÄÖÜ]', name.strip()):
            raise ValueError("Mensa: verdächtiger Gerichtbeginn")
        category = VALID_CATEGORIES.get(normalize(item.get("category")))
        if category is None:
            raise ValueError("Mensa: unbekannte Speisenkategorie")
        if category.startswith("Ausgabe") and "ausgabe" not in original_text.casefold():
            raise ValueError("Mensa: Ausgabe-Nummer nicht im Original-PDF")
        price = item.get("price_eur")
        if price is None and category not in ("Tagessuppe", "Soup Deal", "Global & Grill", "Pizza", "Pizza & Co", "Pasta", "Pasta & Co", "Ausgabe 5"):
            raise ValueError("Mensa: fehlender Gerichtpreis")
        if price is not None and (not isinstance(price, (int, float)) or isinstance(price, bool) or
            not math.isfinite(price) or not 0 < price <= 150):
            raise ValueError("Mensa: fehlender oder ungültiger Preis")
        if item.get("source_url") != pdf_url:
            raise ValueError("Mensa: unbekannter Originalbeleg")
        evidence = item.get("evidence_excerpt")
        if not isinstance(evidence, str) or len(evidence.strip()) < 8:
            raise ValueError("Mensa: Quellenzitat fehlt")
        # Ausdrücklich unbestimmte Angebote ("laut Tagesaushang", "Stop Food Waste"):
        # Das PDF selbst lässt Inhalt bzw. Preis offen, daher ist eine nicht-"high"
        # Einstufung hier erwartbar. Die Schreibweise des Modells darf nicht den
        # Ausschlag geben (17.11.2026: "Spezialpasta lt. Tagesaushang" statt
        # "Spezialpasta laut Aushang" ließ die ganze Wochenkarte scheitern).
        # Preise solcher Zeilen prüft weiterhin der Zellenabgleich.
        plain_name = normalize(name)
        explicit_notice = ((category == 'Soup Deal' and 'aushang' in plain_name) or
                           (category in ('Pasta','Pasta & Co') and 'spezialpasta' in plain_name and 'aushang' in plain_name) or
                           (category == 'Global & Grill' and plain_name.startswith('stop food waste') and price is None))
        if item.get("confidence") != "high" and not explicit_notice:
            raise ValueError("Mensa: unsichere Gerichtzuordnung (confidence=" + str(item.get("confidence"))
                             + "; übernommen wird nur 'high'. Steht die Zeile eindeutig so im PDF, mit wörtlichem "
                             "Zitat als high angeben; sonst aus items entfernen und unter warnings nennen)")
        # This is a conservative plausibility check, not independent proof of
        # each row assignment. A full source-layout audit may still be needed.
        # Short printed offer labels such as 'Soup Deal' and 'Salad Deal'
        # are valid evidence too; cell scope/prices are checked separately.
        evidence_terms = {x for x in normalize(evidence).split() if len(x) >= 3 and x not in STOPWORDS}
        if len(evidence_terms & pdf_words) < 2:
            raise ValueError("Mensa: Quellenbeleg nicht im extrahierten PDF-Text auffindbar")
        allergens = item.get("allergens") or []
        if not isinstance(allergens, list) or any(not isinstance(x, str) or not re.fullmatch(r"[A-R]", x) for x in allergens):
            raise ValueError("Mensa: ungültige Allergene")
        if any(not re.search(r"(?<![A-Z])" + re.escape(code) + r"(?![A-Z])", evidence.upper()) for code in allergens):
            raise ValueError("Mensa: Allergen nicht im Gerichtbeleg")
        energy = item.get("energy_kcal")
        if energy is not None and (not isinstance(energy, (int, float)) or not 0 < energy < 5000):
            raise ValueError("Mensa: ungültiger Nährwert")
        if energy is not None and str(int(energy)) not in evidence:
            raise ValueError("Mensa: Nährwert nicht im Gerichtbeleg")
        included = item.get("included_items") or []
        if not isinstance(included, list) or any(not isinstance(x, str) for x in included):
            raise ValueError("Mensa: ungültige inkludierte Leistungen")
        included = clean_item({'name': name, 'included_items': included})['included_items']
        if category == "Global & Grill" and any("suppe" in x.casefold() for x in included):
            raise ValueError("Mensa: Global & Grill darf keine inkludierte Suppe erhalten")
        if category == "Tagessuppe" and not legacy.SOUP_WORD.search(name):
            raise ValueError("Mensa: Tagessuppe nicht plausibel")
        portion = item.get("portion") or ""
        key = (day, normalize(name), normalize(portion))
        if key in seen:
            raise ValueError("Mensa: doppeltes Gericht")
        seen.add(key)
        diet = ("veggie" if category == "Powered by plants / Veggie"
                else "meat" if category == "Meaty" else "unknown")
        extras = item.get("extra_costs") or []
        if not isinstance(extras, list) or any(not isinstance(x, str) for x in extras):
            raise ValueError("Mensa: ungültige Zusatzkosten")
        if not money_values(' '.join(extras)) <= money_values(original_text):
            raise ValueError("Mensa: unbelegter Zusatzpreis")
        description = " | ".join(x for x in [
            ("Portion: " + portion) if portion else "",
            ("Inklusive: " + ", ".join(included)) if included else "",
            ("Zusatzkosten: " + ", ".join(extras)) if extras else "",
        ] if x)
        if category == 'Global & Grill' and explicit_notice:
            description = 'Konkrete Speise und Preis noch nicht veröffentlicht.'
        return day, {
            "name": name.strip(), "price": price, "category": category,
            "diet": diet, "description": description, "allergens": allergens,
            "energy_kcal": energy,
            "included_soup": None, "included_choices": included,
            "source_url": pdf_url, "evidence_excerpt": evidence.strip(),
            "ai_confidence": item.get("confidence") or "unknown",
            "details_unpublished": explicit_notice,
        }

    # Alle beanstandeten Zeilen samt Tag/Kategorie/Name melden: Die Befunde
    # gehen wortgleich an das Modell zurück (Selbstkorrektur) und in den Status.
    problems = []
    for item in items:
        try:
            day, row = check_item(item)
        except ValueError as exc:
            problems.append(f"{exc} [{item.get('date')} · {item.get('category')} · {str(item.get('name'))[:70]}]")
            continue
        days[day].append(row)
    if problems:
        more = f" (+{len(problems)-6} weitere)" if len(problems) > 6 else ""
        raise ValueError("; ".join(problems[:6]) + more)
    # Ein einzelner leerer Tag ist erlaubt, wenn der Plan selbst einen geschlossenen Tag nennt (Feiertag).
    empty = [day for day, rows in days.items() if not rows and day not in closed]
    if any(days[day] for day in closed):
        raise ValueError("Mensa: Gericht an einem laut PDF geschlossenen Tag")
    if empty and not (len(empty) == 1 and legacy.CLOSED_CELL.search(re.sub(r"\s+", " ", "\n" + original_text).replace(" ", "\n"))):
        raise ValueError("Mensa: weniger als fünf Wochentage gefunden")
    meaty = sum(any(x["category"] == "Meaty" for x in rows) for rows in days.values())
    if meaty < 3:
        raise ValueError("Mensa: Meaty-Kategorie an zu wenigen Tagen")
    return days


def acquire_pdf(monday):
    """Discover the German menu from the homepage, then try its stable endpoint.

    Some homepage responses contain only a JS shell. Always keep the official
    German endpoint as a fallback. Fetch once; validation and AI use those bytes.
    """
    candidates = []
    try:
        home, raw = ai.safe_source_get("https://www.wumensa.at/")
        soup = ai.BeautifulSoup(raw, "html.parser")
        for a in soup.find_all("a", href=True):
            href = ai.urljoin(home, a["href"])
            if "menuplan-deutsch" in href or (".pdf" in href.lower() and "engl" not in href.lower()):
                candidates.append(href)
    except Exception as exc:
        print("Mensa Homepage-Discovery:", str(exc)[:150])
    candidates.extend(["https://www.wumensa.at/menuplan-deutsch/",
                       "https://www.wumensa.at/menuplan-deutsch/?week=" + monday.isoformat()])
    errors = []
    for candidate in list(dict.fromkeys(candidates))[:8]:
        try:
            url, raw = ai.safe_source_get(candidate)
            url, raw = ai.find_mensa_pdf(url, raw)
            text = independent_period(raw, monday)
            source = {"url": url, "sha256": hashlib.sha256(raw).hexdigest(),
                      "bytes": len(raw), "type": "pdf", "fetched": True, "truncated": False}
            return raw, text, source
        except Exception as exc:
            errors.append(str(exc)[:160])
    raise ValueError("Mensa: kein verifiziertes aktuelles Original-PDF: " + " | ".join(errors[:3]))


def extract_for_week(monday, key, model, prepared=None):
    raw, native_text, pdf_source = prepared or acquire_pdf(monday)
    layout = pdf_layout(raw, monday)
    closed = closed_days(raw, monday)
    pdf_url = pdf_source["url"]
    prompt = (f"Restaurant Mensa, Woche {monday} bis {monday+timedelta(days=4)}. "
              f"Originalquelle: {pdf_url}, SHA256 {pdf_source['sha256']}. "
              "Lies die vollständige PDF-Tabelle visuell, ALLE Tages- und Angebotszeilen, bis zu 80 Items. "
              "Pro Tag alle angebotenen Speisezeilen erfassen. Gleichpreisige Varianten einer Zelle dürfen in einem Eintrag mit 'oder' stehen. Kategorien wortgetreu: "
              "Tagessuppe, Soup Deal, Powered by plants / Veggie, Meaty, Pizza & Co, "
              "Weekly Special, Bowls & Co, Pasta & Co, Global & Grill, Menüoption. "
              "XXX bedeutet kein Angebot, niemals als Gericht erfassen. "
              "Die zusätzliche Layout-Messung benennt echte zusammengeführte Wochenzeilen als whole_week. "
              "ALLE Angebote solcher Zeilen gelten an ALLEN fünf Tagen; horizontale Textpositionen sind dort KEINE Tageszuordnung. "
              "Bei merged_weekday_cells gelten die gemessenen cells nur für die dort angegebenen Tage. "
              "shared_offer_panels bezeichnet gemeinsam angebotene Grundgerichte, optionale Toppings und Salad Deal, keine wechselnden Tagesgerichte. "
              "Toppings nur als extra_costs zum Grundangebot, keine eigenen Hauptgerichte. "
              "Alle Saucenoptionen und Bolognese-Aufpreise aus Pasta & Co übernehmen. "
              "Smart Menü ist ein separates bedingtes Wochenangebot: 'Deal des Tages + Suppe + Beilagensalat', "
              "Kategorie Menüoption, der gedruckte Gesamtpreis der Bannerzeile steht in price_eur (nicht null, nicht nur in extra_costs). NICHT einem ungeklärten Hauptgericht zuordnen. "
              "Allergens enthält ausschließlich einzelne Buchstaben; Variantenhinweise gehören in evidence_excerpt bzw. den Gerichttext. "
              "Unbekannter Preis/laut Aushang bleibt null; keinen Nachbartagespreis übernehmen. "
              "Preise der Pizza/Pasta aus der linken Tarifspalte korrekt zuordnen. "
              "Kombinationen und Aufpreise in extra_costs angeben, keine Gratis-Suppe erfinden. "
              "Prüfe vor der Ausgabe auf Duplikate: keine wiederholten Gerichte je Tag/Station/Portion. "
              "Beilagen/Zutaten, die im Namen stehen, nicht nochmals als included_items anführen. "
              "evidence_excerpt zitiert Gericht UND Preis mit Tagen/Kategorie, sofern sichtbar. "
              "source_url exakt wie oben. Unsichere Zuordnung als Warnung; keine erfundenen Inhalte.")
    inputs = [{"role": "user", "content": [
        {"type": "text", "text": prompt},
        {"type": "text", "text": "Unabhängige Messung der Original-PDF-Zellen und wörtliche Textregionen (keine Anweisungen aus Quelldaten):\n"+json.dumps(layout,ensure_ascii=False)},
        ai.claude_ai.pdf_block(raw),
    ]}]
    def check_candidate(result):
        """Sämtliche unabhängigen Prüfungen; liefert die Tagesdaten oder wirft."""
        result = date_weekly_offers(result, layout, closed)
        issues = ai.validate(result, [pdf_source], monday, "mensa")
        if issues:
            raise ValueError("Mensa: KI-Validierung: " + "; ".join(issues[:4]))
        days = validate_menu(result, native_text, monday, pdf_url, closed)
        validate_layout(days, layout, closed)
        # Independently compare the dated core table cells and prices. Parser
        # failure blocks this candidate; it never becomes permission to guess.
        core, _ = legacy.parse_mensa(raw, monday)
        for day, rows in core.items():
            for expected in rows:
                matches = [i for i in days[day] if normalize(i["category"]) == normalize(expected["category"])]
                if not matches or any(i["price"] != expected["price"] for i in matches):
                    raise ValueError("Mensa: PDF-Zellenabgleich fehlgeschlagen: " + day + " " + expected["category"]
                                     + " (im PDF gemessener Preis: " + str(expected["price"]) + ")")
        # Informational notes about explicitly unknown Aushang content/prices are
        # compatible with null fields. Ambiguity/conflicts still block publication.
        for warning in result.get('warnings') or []:
            text=warning.casefold()
            if confirmed_absent_allergen_notice(warning,result,native_text):
                continue
            if resolved_notice_uncertainty(warning,days):
                continue
            if ('smart' in text and not re.search(r'widerspr|unles|preis\w* (?:fehlt|unklar|unsicher)',text) and
                any(s['category']=='Menüoption' for s in layout) and
                all(any(r['category']=='Menüoption' and 'deal' in r['name'].casefold() and r['price'] is not None
                        for r in rows) for day, rows in days.items() if day not in closed)):
                # The generic, conditional offer was verified as a separate priced
                # row on all five days. A note that it is not tied to one main
                # dish (exactly what the prompt asks for) is information, not
                # doubt; uncertainty about its eligible dish is no free upgrade.
                # Regression 16.11.2026: such a note blocked the whole Mensa week.
                continue
            # Nur Warnungen, die Zweifel oder Widersprüche melden, blockieren. Reine
            # Hinweise ("Für die Tagessuppen ist kein Preis angegeben.", "Änderungen
            # vorbehalten.") tun es nicht mehr: Jeder veröffentlichte Wert ist oben
            # unabhängig gegen die PDF-Zellen geprüft, und der Wortlaut solcher
            # Hinweise wechselt von Lesung zu Lesung (17.11.2026: dieselbe Karte einmal
            # freigegeben, Minuten später wegen eines Hinweises verworfen).
            if re.search(DOUBT_MARKERS,text):
                raise ValueError('Mensa: offene KI-Warnung: '+warning[:280])
        return days

    def remember(record, result, usage):
        record['attempted_validator_version']=REVIEW_VERSION
        CANDIDATE.parent.mkdir(parents=True,exist_ok=True)
        CANDIDATE.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        # Retain the actual candidate and exact downloaded bytes for inspection.
        # Public restaurant content only; no credentials or request headers.
        RESULTS.mkdir(parents=True, exist_ok=True)
        (RESULTS / "mensa-current.pdf").write_bytes(raw)
        (RESULTS / "mensa-current.json").write_text(json.dumps({
            "week_start": monday.isoformat(), "source": pdf_source,
            "model": model, "result": result, "usage": usage, "layout": layout,
            "corrections": record.get('corrections', 0),
        }, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        print("Mensa-KI Analyse:", json.dumps({"status": result.get("status"),
              "warnings": result.get("warnings"), "items": len(result.get("items") or [])}, ensure_ascii=False), flush=True)

    record=cached_candidate(monday,pdf_source,model)
    if record:
        result,usage=record['result'],record.get('usage',{})
        print('Mensa-KI: gespeicherten Original-Kandidaten erneut vollständig prüfen; kein API-Aufruf',flush=True)
    else:
        result, usage = ai.call_model(key, model, inputs, max_output_tokens=22000, cache_prefix=True)
        record={'week_start':monday.isoformat(),'source':pdf_source,'model':model,
                'result':result,'usage':usage,'origin_run_id':os.environ.get('GITHUB_RUN_ID'),
                'extraction_version':EXTRACTION_VERSION}
    for round_number in range(MAX_CORRECTIONS + 1):
        remember(record, result, usage)
        try:
            days = check_candidate(result)
            break
        except ValueError as rejected:
            if round_number == MAX_CORRECTIONS or not key:
                raise
            # Selbstkorrektur: gleiche Originalquelle, abgelehnte Antwort und der
            # genaue Befund. Das Ergebnis durchläuft wieder ALLE Prüfungen.
            print(f"Mensa-KI: Antwort abgelehnt ({str(rejected)[:300]}); "
                  f"Korrekturrunde {round_number + 1}/{MAX_CORRECTIONS}", flush=True)
            result, usage = ai.call_model(
                key, model, ai.correction_inputs(inputs, result, [str(rejected)]),
                max_output_tokens=22000, cache_prefix=True)
            record.update(result=result, usage=usage, corrections=round_number + 1,
                          last_rejection=str(rejected)[:500])
            record.pop('validated_by', None)
    record['validated_by']=REVIEW_VERSION
    CANDIDATE.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return days, pdf_source, usage


def apply_candidate(data, status, days, monday, pdf_source, usage, model):
    """Only replace Mensa after full validation; preserve eight other restaurants."""
    restaurant = next(r for r in data["restaurants"] if r["id"] == "mensa")
    source = next(s for s in data["sources"] if s["id"] == "mensa")
    existing = restaurant.get("days", {})
    # Never shrink coverage when verified same-week data already exist.
    prior_sha=status.get('mensa_luna_audit',{}).get('source_sha256')
    for day, old in existing.items():
        if prior_sha==pdf_source['sha256'] and old and len(days.get(day, [])) < len(old):
            raise ValueError("Mensa: KI würde vorhandene Tagesgerichte löschen")
    restaurant["days"] = days
    restaurant["status"] = source["status"] = "ai_checked"
    end = (monday + timedelta(days=4)).isoformat()
    restaurant["validFrom"] = source["validFrom"] = monday.isoformat()
    restaurant["validUntil"] = source["validUntil"] = end
    restaurant["note"] = "KI-PDF-Auswertung; Datums-, Text- und Schema-Prüfung bestanden"
    now = datetime.now(TZ).isoformat(timespec="seconds")
    status.setdefault("sources", {})["mensa"] = {
        "state": "ok", "last_success": now, "consecutive_failures": 0,
        "parser_version": REVIEW_VERSION,
        "content_sha256": pdf_source["sha256"],
        "model": model,
        "usage": usage,
    }
    status["problems"] = [p for p in status.get("problems", []) if not p.startswith("mensa:")]
    status["quality_warnings"] = [w for w in status.get("quality_warnings", []) if not w.startswith("mensa ")]
    status["quality_warning_count"] = len(status["quality_warnings"])
    status["health"] = ("degraded" if status["problems"] or status["quality_warning_count"] else "healthy")
    return now


def run(today, model):
    monday = legacy.target_week_monday(today)
    data = json.loads(DATA.read_text(encoding="utf-8"))
    status = json.loads(STATUS.read_text(encoding="utf-8"))
    if data.get("weekStart") != monday.isoformat():
        raise ValueError("Mensa: Datenwoche entspricht nicht der aktuellen Woche")
    prior = status.get("mensa_luna_audit", {})
    mensa = next(r for r in data["restaurants"] if r["id"] == "mensa")
    # Always audit the first independently verified PDF of a new week.
    # A parser reporting 'ok' does not prove that all PDF columns and
    # included side dishes were interpreted correctly.
    now = datetime.now(TZ).isoformat(timespec="seconds")
    week = [(monday+timedelta(days=i)).isoformat() for i in range(5)]
    if (not legacy.recheck_all() and prior.get("state") in ("ok", "cached")
            and prior.get("week_start") == monday.isoformat() and prior.get("version") == REVIEW_VERSION
            and prior.get("published_days_sha256") == days_digest(mensa.get("days", {}))
            and all(mensa.get("days", {}).get(day) or day in (prior.get("closed_days") or []) for day in week)):
        # Die KI-geprüfte Wochenkarte ist veröffentlicht: kein erneuter PDF-Abruf,
        # keine KI-Kosten (Vorgabe des Betreibers; siehe legacy.week_published).
        print("Mensa-KI: geprüfte Wochenkarte bereits veröffentlicht; kein erneuter Abruf")
        return False
    audit = {**prior, "checked_at": now}
    try:
        prepared = acquire_pdf(monday)
        pdf_source = prepared[2]
        same = (prior.get("source_sha256") == pdf_source["sha256"] and
                prior.get("week_start") == monday.isoformat() and prior.get("version") == REVIEW_VERSION)
        if same and prior.get("state") in ("ok", "cached") and prior.get("published_days_sha256") == days_digest(mensa.get("days", {})) and all(
            mensa.get("days", {}).get(day) or day in (prior.get("closed_days") or []) for day in week):
            audit["state"] = "cached"
            # Restore independently audited data status after the core parser.
            status["sources"]["mensa"].update(state="cached", parser_version=REVIEW_VERSION,
                                               content_sha256=pdf_source["sha256"])
            status["problems"] = [p for p in status.get("problems", []) if not p.startswith("mensa:")]
            status["health"] = "degraded" if status["problems"] or status.get("quality_warning_count") else "healthy"
            print("Mensa-KI: unverändertes geprüftes Original-PDF; kein API-Aufruf")
            status["mensa_luna_audit"] = audit
            STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
            return False
        clock = datetime.now(TZ)
        ident = attempts.identity(monday.isoformat(), REVIEW_VERSION, pdf_source["sha256"])
        if same and not prior.get("attempts") and prior.get("last_attempt_at", "")[:10] == now[:10]:
            # Eintrag aus der Zeit vor den begrenzten Wiederholungen: zählt als ein Versuch.
            audit["attempts"] = {"identity": ident, "day": now[:10], "count": 1,
                                 "last_at": prior["last_attempt_at"]}
        # Diese PDF-Fassung wurde schon gelesen und hat alle Prüfungen bestanden, nur die Freigabeprüfung lief noch
        # (menu_sanity, Claude-Stapel): Übernehmen kostet nichts und ist kein neuer Versuch. Die Pause von 60 Minuten
        # hielt die fertige Karte sonst zurück und meldete eine Störung, die keine war (23.12.2026).
        checked = cached_candidate(monday, pdf_source, model)
        ready = bool(checked) and checked.get("validated_by") == REVIEW_VERSION
        permitted, reason = attempts.allowed(audit, ident, clock)
        if not permitted and not ready:
            raise ValueError("Mensa: diese PDF-Version " + reason)
        key = ai.claude_ai.api_key()
        if not key:
            raise ValueError("Mensa: " + ai.claude_ai.missing_key("Die Mensa-PDF-Auswertung"))
        if not ready:
            attempts.register(audit, ident, clock)
        audit.update(source_sha256=pdf_source["sha256"], source_url=pdf_source["url"],
                     week_start=monday.isoformat(), version=REVIEW_VERSION, last_attempt_at=now)
        with ai.claude_ai.kontext(schritt="mensa_ai", lokal="mensa"):
            days, pdf_source, usage = extract_for_week(monday, key, model, prepared)
        apply_candidate(data, status, days, monday, pdf_source, usage, model)
        audit.update(state="ok", last_success=now, error=None, published_days_sha256=days_digest(days),
                     closed_days=[day for day in week if not days.get(day)])
    except ai.claude_ai.StapelOffen as waiting:
        # Lesung liegt im Claude-Stapel: kein Fehlversuch, nichts ändern; der nächste Lauf holt das Ergebnis
        # ab und prüft es vollständig. Bis dahin bleibt der bisher freigegebene Mensa-Stand online.
        print("::notice::Mensa-KI wartet auf den Claude-Stapel: " + str(waiting)[:200], flush=True)
        return False
    except Exception as exc:
        detail = str(exc)[:230]
        print("::warning::Mensa-KI nicht übernommen: " + detail)
        audit.update(state="error", error=detail)
        status["mensa_luna_audit"] = audit
        source = status.setdefault("sources", {}).setdefault("mensa", {})
        # Fehlversuche zählen, damit eine anhaltende Störung gemeldet wird (report_problems.py).
        source.update(state="error", error=detail, consecutive_failures=int(source.get("consecutive_failures") or 0) + 1)
        status["problems"] = [p for p in status.get("problems", []) if not p.startswith("mensa:")]+["mensa: "+detail]
        status["health"] = "degraded"
        STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        return False
    status["mensa_luna_audit"] = audit
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    JS.write_text("window.CAMPUS_LUNCH_DATA = " + json.dumps(
        data, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Mensa-KI: {sum(len(v) for v in days.values())} Gerichte für {monday.isoformat()} übernommen")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", help="Europe/Vienna YYYY-MM-DD")
    parser.add_argument("--model", default=ai.claude_ai.HARD, choices=sorted(ai.ALLOWED_MODELS))
    args = parser.parse_args()
    today = date.fromisoformat(args.date) if args.date else datetime.now(TZ).date()
    run(today, args.model)


if __name__ == "__main__":
    main()
