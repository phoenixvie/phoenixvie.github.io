#!/usr/bin/env python3
"""Import Karma Food HTML+PDF and Finn image-based weekly menus.

Original source evidence is mandatory. A week mismatch or incomplete extraction
never replaces good menu data. Runs after the conventional WU Lunch importer.
"""
from __future__ import annotations
import argparse
import copy
from datetime import date, datetime, timedelta, timezone
import hashlib
from difflib import SequenceMatcher
import importlib.util
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse, parse_qs
from zoneinfo import ZoneInfo

import fitz
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import update_menus as legacy
import attempts
from claude_ai import StapelOffen

DATA = ROOT / "data" / "menus.json"
FRONT = ROOT / "data.js"
STATUS = ROOT / "status.json"
TZ = ZoneInfo("Europe/Vienna")
KARMA_URL = "https://karmafood.at/pages/wochenmenu-karma-food-wien"
FINN_URL = "https://finn.wien/blogs/news/mittagsmenu"
DAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag")
FINN_IMG = re.compile(r"FINN_kw(\d{1,2})(e)?(?:_\d+x\d+)?\.jpe?g$", re.I)
FINN_REVIEW_VERSION = "image-v2-year-warning"


def normal(value):
    return re.sub(r"\s+", " ", str(value).casefold()).strip()


def data_days(monday):
    return {(monday + timedelta(days=i)).isoformat(): [] for i in range(5)}


def karma_start(soup, monday):
    """Starttag laut Wochenkopf, wenn er in der gesuchten Arbeitswoche liegt, sonst None.

    1.1.2027: Nach der Winterpause hieß der Kopf "Karma Food 07.01-08.01" (Donnerstag bis Freitag). Der Leser verlangte
    den Montag und hätte die Karte der Woche ab 4.1. als "andere Woche" abgelehnt.
    """
    m = re.search(r"Karma\s+Food\s+(\d{1,2})\.\s*(\d{1,2})\b", " ".join(soup.stripped_strings), re.I)
    if not m:
        raise ValueError("Karma Food: datierter Wochenkopf fehlt")
    found = tuple(int(x) for x in m.groups())
    return next((day for day in (monday + timedelta(days=i) for i in range(5)) if (day.day, day.month) == found), None)


def period_karma(html, monday):
    soup = BeautifulSoup(html, "html.parser")
    # The page uses "Karma Food 02.11.-07.11." (no year); the explicit
    # month/day interval must agree with the requested calendar week.
    if karma_start(soup, monday) is None:
        raise ValueError("Karma Food: nur ein Plan für eine andere Woche veröffentlicht")
    # Das Startdatum belegt die Woche. Das Enddatum wird von Hand getippt und stimmt nicht immer
    # ("23.11.-25.11." in KW 48/2026 bei vollständiger Karte Montag bis Freitag): Es darf die Karte nicht
    # sperren. Vollständigkeit und Inhalt sichern die Tagesprüfung und der Abgleich mit dem PDF.
    return soup


def karma_pdf_prices(pdf_bytes):
    if not pdf_bytes.startswith(b"%PDF-") or len(pdf_bytes) > 6_000_000:
        raise ValueError("Karma Food: kein gültiges Original-PDF")
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        if not 1 <= len(doc) <= 3:
            raise ValueError("Karma Food: ungewöhnliche PDF-Länge")
        text = "\n".join(page.get_text("text") for page in doc)
    a = re.search(r"Main\s*Dish\s*€\s*(\d{1,2}[,.]\d{2})", text, re.I)
    b = re.search(r"Special\s*€\s*(\d{1,2}[,.]\d{2})", text, re.I)
    if not a or not b:
        raise ValueError("Karma Food: Standard- oder Special-Preis im PDF nicht belegbar")
    regular = float(a.group(1).replace(",", "."))
    special = float(b.group(1).replace(",", "."))
    if not 5 <= regular < special <= 25:
        raise ValueError("Karma Food: PDF-Tarife unplausibel")
    return regular, special, text


# 22.12.2026 (KW 52): "Happy Holidays!" und "Am 07. Jänner sind wieder wieder für euch da!" wurden als Gerichte zu 10,50 € gelesen.
KARMA_CLOSED = re.compile(r"\b(?:feiertage?|geschlossen|ruhetag|betriebsurlaub|closed|holidays?|(?:winter|sommer|weihnachts)?pause|(?:für|fuer) (?:euch|sie) da)\b", re.I)

# 1.1.2027: Ein Gesundheitshinweis stand in einer Gerichtzeile ("Nicht geeignet bei Kälte-Symptomatik (…)").
KARMA_NOTE = re.compile(r"^\s*(?:nicht\s+)?geeignet\s+(?:bei|für)\b", re.I)


def parse_karma_html(raw, monday):
    soup = period_karma(raw, monday)
    day_index = {name.casefold(): idx for idx, name in enumerate(DAYS)}
    result = data_days(monday)
    current = None
    pdf_link = None
    for anchor in soup.find_all("a", href=True):
        if "menü als pdf" in normal(anchor.get_text(" ", strip=True)) or "menu als pdf" in normal(anchor.get_text(" ", strip=True)):
            target = urljoin(KARMA_URL, anchor["href"])
            if urlparse(target).hostname == "cdn.shopify.com" and urlparse(target).path.lower().endswith(".pdf"):
                pdf_link = target
                break
    if not pdf_link:
        raise ValueError("Karma Food: offizieller PDF-Link nicht gefunden")
    tags = soup.find_all(["h2", "h3"])
    specials = set()
    for heading in tags:
        name = heading.get_text(" ", strip=True)
        if heading.name == "h2":
            current = day_index.get(normal(name))
            continue
        if current is None or heading.name != "h3":
            continue
        name = legacy.tidy(name)
        if not 4 <= len(name) <= 160:
            continue  # ein einzelner unbrauchbarer Eintrag sperrt nicht die Woche
        if KARMA_CLOSED.search(name):
            # 7.12.2026: Statt eines Gerichts stand am Dienstag (Feiertag 8.12.) "Happy Feiertag!" in der
            # Gerichtzeile. Der Leser hätte das als Gericht zu 10,50 € übernommen. Der Tag bleibt leer.
            continue
        if KARMA_NOTE.search(name):
            continue
        fragment = []
        for el in heading.next_elements:
            if getattr(el, "name", None) in ("h2", "h3"):
                break
            if isinstance(el, str):
                fragment.append(el)
        info = " ".join(fragment)
        is_special = bool(re.search(r"\bSpecial\s*€?\s*\d", info, re.I))
        is_vegan = bool(re.search(r"\bVegan\b", info, re.I))
        is_vegetarian = bool(re.search(r"\bVegetarisch\b", info, re.I))
        # Fehlt die Kennzeichnung bei einem Gericht, bleibt nur dessen Symbol weg – nicht die ganze Woche.
        day = (monday + timedelta(days=current)).isoformat()
        if any(normal(x["name"]) == normal(name) for x in result[day]):
            continue  # doppelt aufgeführtes Gericht nur einmal zeigen
        result[day].append({
            "name": name, "price": None, "category": "Special" if is_special else "Hauptgericht",
            "diet": "vegan" if is_vegan else "veggie" if is_vegetarian else "", "description": "",
            "allergens": [], "included_soup": None, "included_choices": [],
            "source_url": KARMA_URL, "is_special": is_special,
        })
        if is_special:
            specials.add((day, normal(name)))
    # Ein geschlossener Tag (Feiertag) oder ein Gericht mehr oder weniger darf die Woche nicht sperren;
    # eine Karte mit weniger als drei gefüllten Tagen gilt als unvollständig gelesen. Beginnt die Karte laut Kopf
    # später in der Woche, müssen alle verbleibenden Tage gefüllt sein (höchstens drei).
    filled = [items for items in result.values() if items]
    needed = min(3, 5 - karma_start(soup, monday).weekday())
    if len(specials) > 5 or len(filled) < needed or any(len(items) > 6 for items in filled):
        raise ValueError("Karma Food: Wochenmenü unvollständig")
    return result, pdf_link


def validate_karma_pdf_matches(days, pdf_text):
    # PDF sometimes lays out days column-wise; check dish tokens rather than
    # relying on linear text ordering.
    tokens = set(re.findall(r"\w+", normal(pdf_text), re.UNICODE))
    matches = 0
    entries = [item for day in days.values() for item in day]
    for item in entries:
        words = [w for w in re.findall(r"\w+", normal(item["name"]), re.UNICODE)
                 if len(w) >= 5 and w not in {"curry", "veggie", "linsen", "mit", "salat"}]
        if words and len(set(words) & tokens) >= min(2, len(words)):
            matches += 1
    # Mindestens 70 % der Gerichte (aufgerundet) müssen im PDF stehen, bei kleinen Karten mindestens drei.
    if matches < min(len(entries), max(3, -(-len(entries) * 7 // 10))):
        raise ValueError(f"Karma Food: PDF und HTML weichen voneinander ab ({matches}/{len(entries)} Treffer)")


def karma_pdf_diets(pdf_text):
    """Gerichtblöcke der PDF mit ihrer Kennzeichnung: [(Wörter der Zeilen davor, "vegan" | "veggie")]."""
    blocks, lines = [], []
    for line in (x.strip() for x in pdf_text.splitlines()):
        label = re.match(r"(VEGAN|VEGGIE)(?=$|\s)", line)
        if label:
            blocks.append((set(re.findall(r"\w+", normal(" ".join(lines[-4:])))), label.group(1).lower()))
            lines = []
        elif len(line) > 1:
            lines.append(line)
    return blocks


def cautious_karma_diets(days, pdf_text):
    """Sagt die PDF nur "VEGGIE", zeigen wir nie "vegan" – auch wenn die Webseite des Lokals es schreibt.

    KW 51/2026: Webseite "Vegan", PDF "VEGGIE" bei Butter Gemüse Curry, Veggie (M)eatballs mit Parmesan ("VEGAN OHNE
    TOPPING") und Gelbem Thai Curry. Bei widersprüchlichen Angaben des Lokals gilt die vorsichtigere.
    """
    blocks = karma_pdf_diets(pdf_text)
    for item in (item for rows in days.values() for item in rows if item["diet"] == "vegan"):
        words = set(re.findall(r"\w+", normal(item["name"])))
        score, label = max(((len(words & block) / len(words), label) for block, label in blocks), default=(0, ""))
        if score >= 0.75 and label == "veggie":
            item["diet"] = "veggie"


def fetch_karma(monday):
    raw = legacy.safe_get(KARMA_URL)
    days, pdf_url = parse_karma_html(raw, monday)
    pdf = legacy.safe_get(pdf_url, 6_000_000)
    regular, special, pdf_text = karma_pdf_prices(pdf)
    validate_karma_pdf_matches(days, pdf_text)
    cautious_karma_diets(days, pdf_text)
    # Fingerabdruck aus den gelesenen Gerichten und der PDF, nicht aus dem rohen HTML: Shopify liefert bei jedem Abruf
    # leicht anderes HTML. Am 22.12.2026 passte deshalb das Ergebnis der Freigabeprüfung (Claude-Stapel, erst im
    # nächsten Lauf fertig) nie zur neu gelesenen, gleichen Karte – Karma Food wäre nie freigegeben worden.
    digest = hashlib.sha256(json.dumps(days, sort_keys=True, ensure_ascii=False).encode() + pdf).hexdigest()
    for items in days.values():
        for item in items:
            item["price"] = special if item.pop("is_special") else regular
            item["price_source"] = pdf_url
            item["source_sha256"] = digest
            item["description"] = "Preis laut offizieller Wochenmenü-PDF; Lunch-Combo mit Lassi separat erhältlich."
    return days, digest, pdf_url


def select_finn_image(html, monday):
    soup = BeautifulSoup(html, "html.parser")
    candidates = []
    for img in soup.find_all("img"):
        urls = [img.get("src", "")]
        for attr in ("data-src", "srcset"):
            if img.get(attr):
                urls.extend(v.strip().split(" ")[0] for v in img[attr].split(","))
        for candidate in urls:
            target = urljoin(FINN_URL, candidate)
            parsed = urlparse(target)
            if parsed.scheme != "https" or parsed.hostname != "cdn.shopify.com":
                continue
            found = FINN_IMG.search(Path(parsed.path).name)
            if not found or found.group(2):
                continue  # Prefer original German menu, not the English duplicate.
            week = int(found.group(1))
            if week != monday.isocalendar().week:
                continue
            versions = parse_qs(parsed.query).get("v", [])
            if len(versions) != 1 or not versions[0].isdigit():
                continue
            uploaded = datetime.fromtimestamp(int(versions[0]), timezone.utc).date()
            # Prevent reusing a same-numbered week from a previous year.
            if not monday - timedelta(days=15) <= uploaded <= monday + timedelta(days=7):
                continue
            candidates.append(target)
    # One unambiguous official German image is required.
    unique = list(dict.fromkeys(candidates))
    if not unique:
        raise ValueError("Finn: aktuelle deutschsprachige Wochenkarte noch nicht veröffentlicht")
    # Shopify may expose srcset variants; choose the original link with v=.
    originals = [u for u in unique if not re.search(r"_\d+x\d+\.jpe?g", urlparse(u).path, re.I)]
    if len(originals) != 1:
        raise ValueError("Finn: Bildquelle mehrdeutig; nicht automatisch veröffentlichen")
    return originals[0]


def _norm_item(item):
    return (item.get("date"), normal(item.get("name")),
            normal(item.get("category")), normal(item.get("portion")),
            item.get("price_eur"))


def validate_finn_pair(first, second, monday, img_url):
    """Two independent model reads must agree completely on all five days."""
    results = [first, second]
    closed_noted = False
    for result in results:
        warnings = [normal(w) for w in (result.get("warnings") or [])]
        # Finn images omit a year; validated ISO week AND recent Shopify
        # version timestamp independently anchor the source year.
        # 15.12.2026: auch "Jahr 2026 ist im Bild nicht sichtbar" (Finn KW 51; sonst dritte Lesung, Tag ohne Menü).
        benign_year = lambda w: (bool(re.search(r"\bjahr(?:es(?:zahl|angabe))?\b", w)) and
                                 any(x in w for x in ("nicht angegeben", "fehlt", "nicht genannt", "keine jahreszahl",
                                                      "keine jahresangabe", "nicht sichtbar", "nicht erkennbar",
                                                      "nicht ersichtlich", "nicht gedruckt", "nicht vorhanden",
                                                      # 17.12.2026 (Finn KW 51): "Im Bild ist kein Jahr sichtbar",
                                                      # "Das Jahr ist im Bild nicht lesbar".
                                                      "kein jahr", "nicht lesbar", "nicht abgedruckt")) and
                                 not any(x in w for x in ("unklar", "widerspruch", "abweich", "preis", "unlesbar", "nicht überein")))
        # 17.12.2026 (Finn KW 51): "Allergenkürzel im Bild nicht übernommen …", "Energiewerte nicht angegeben".
        # Allergene und Energiewerte übernimmt der Code ohnehin nicht (siehe unten: allergens=[]); ein Hinweis
        # dazu ist kein Zweifel an Gericht, Tag oder Preis.
        benign_meta = lambda w: (any(x in w for x in ("allergen", "energiewert", "kcal", "kalorien", "nährwert")) and
                                 not any(x in w for x in ("unklar", "widerspruch", "abweich", "preis", "unlesbar",
                                                          "nicht überein", "datum", "gericht fehlt", "fehlt ein")))
        # Hinweis, dass der gedruckte Kombipreis ("Hauptgericht mit Suppe € 11,00") bewusst nicht als Gerichtpreis
        # gilt: Das ist die gewünschte Lesart, kein Zweifel. Die Zusatzangebote prüft eine eigene Doppellesung.
        benign_combo = lambda w: (any(x in w for x in ("mit suppe", "kombi", "menüpreis", "suppe/salat")) and
                                  any(x in w for x in ("nicht als preis", "nicht als gerichtpreis", "nicht als hauptgerichtpreis",
                                                       "nicht verwendet", "nicht übernommen", "nicht erfasst")) and
                                  not any(x in w for x in ("unklar", "widerspruch", "abweich", "unlesbar", "nicht überein", "fehlt")))
        benign = lambda w: benign_year(w) or benign_combo(w) or benign_meta(w)
        # Ein ausdrücklich als geschlossen genannter Tag ist kein Lesefehler.
        closed = lambda w: (any(x in w for x in ("geschlossen", "feiertag", "ruhetag", "kein mittagsmen")) and
                            not any(x in w for x in ("unklar", "widerspruch", "abweich", "preis", "unlesbar", "nicht überein")))
        closed_noted = closed_noted or any(closed(w) for w in warnings)
        if (result.get("status") != "found" or
            any(not (benign(w) or closed(w)) for w in warnings) or not result.get("items")):
            raise ValueError("Finn: Bildanalyse unvollständig oder nicht eindeutig")
        if len(result["items"]) > 20:
            raise ValueError("Finn: zu viele Einträge")
    x = sorted((_norm_item(i) for i in first["items"]), key=str)
    y = sorted((_norm_item(i) for i in second["items"]), key=str)
    if len(x) != len(y):
        raise ValueError("Finn: unterschiedliche Anzahl an Hauptgerichten")
    # Accept only tiny spelling variants, never different menus, prices,
    # categories or dates. Prefer the stronger second reading for typos.
    for lhs, rhs in zip(x, y):
        d1, name1, cat1, portion1, price1 = lhs
        d2, name2, cat2, portion2, price2 = rhs
        if (d1, cat1, portion1, price1) != (d2, cat2, portion2, price2):
            raise ValueError("Finn: Zwei KI-Bildanalysen widersprechen sich")
        if SequenceMatcher(None, name1, name2, autojunk=False).ratio() < 0.96:
            raise ValueError("Finn: Gerichtnamen unterscheiden sich zu stark")
        if name1 != name2:
            print("Finn: minimaler Schreibunterschied, verwende zweiten Bildabgleich:",
                  name1, "->", name2, flush=True)
    days = data_days(monday)
    for item in second["items"]:
        # Neither reader may assert free soup/included extras.
        other = next((x for x in first["items"]
                      if x.get("date") == item.get("date")
                      and normal(x.get("category")) == normal(item.get("category"))
                      and SequenceMatcher(None, normal(x.get("name")),
                                          normal(item.get("name"))).ratio() >= 0.96), None)
        if other is None or other.get("included_items"):
            raise ValueError("Finn: Inklusivleistungen oder Zeilenzuordnung widersprüchlich")
        d = item.get("date")
        if d not in days:
            raise ValueError("Finn: Gerichte außerhalb der aktuellen Woche")
        name = item.get("name", "")
        price = item.get("price_eur")
        if not isinstance(name, str) or not 5 <= len(name) <= 160:
            raise ValueError("Finn: ungewöhnlicher Gerichtname")
        if isinstance(price, bool) or not isinstance(price, (int, float)) or not 2 <= price <= 30:
            raise ValueError("Finn: Hauptgerichtpreis fehlt/ungültig")
        if item.get("confidence") != "high" or item.get("source_url") != img_url:
            raise ValueError("Finn: Originalquelle oder Konfidenz unklar")
        if item.get("included_items"):
            raise ValueError("Finn: Inklusivleistung nicht unabhängig belegt")
        cat = normal(item.get("category"))
        # Eine unbekannte Spaltenbezeichnung ("Vegetarisch/Vegan") sperrt nicht die Woche: ohne Symbol zeigen.
        if any(normal(old["name"]) == normal(name) for old in days[d]):
            raise ValueError("Finn: doppeltes Gericht")
        diet = "vegan" if cat == "vegan" else "veggie" if cat in ("veggie", "vegetarisch") else "meat" if cat in ("fleisch", "meat", "fisch", "fish") else "unknown"
        days[d].append({
            "name": name.strip(), "price": price, "category": item["category"],
            "diet": diet, "description": "",
            "allergens": [], "included_soup": None, "included_choices": [],
            "source_url": img_url, "evidence_excerpt": item.get("evidence_excerpt", ""),
            "ai_confidence": "two-model-agreement",
        })
    # Ein leerer Tag ist nur erlaubt, wenn die Bildlesung ihn ausdrücklich als geschlossen nennt (Feiertag);
    # mindestens drei Tage müssen je zwei Hauptgerichte haben. Fehlt ein Tag ohne solchen Hinweis, wird nichts übernommen.
    filled = [v for v in days.values() if v]
    if (len(filled) < 5 and not closed_noted) or len(filled) < 3 or not all(2 <= len(v) <= 4 for v in filled):
        raise ValueError("Finn: nicht alle fünf Tage mit zwei Hauptgerichten vorhanden")
    return days


def resolve_finn_three_reads(first, second, third, monday, image_url):
    """Allow publication only if the independent third reading agrees with another."""
    for original in (first, second):
        try:
            return validate_finn_pair(original, third, monday, image_url)
        except ValueError:
            pass
    raise ValueError("Finn: drei Bildanalysen widersprechen sich; keine Veröffentlichung")


FINN_EXTRAS_DOUBT = ("unklar", "unsicher", "widersprech", "widerspruch", "unlesbar", "schwer lesbar", "kaum lesbar",
                     "abweich", "nicht überein", "verdeckt", "abgeschnitten", "geschätzt", "vermut", "möglicherweise",
                     "nicht eindeutig", "vorwoche", "andere woche", "datum")


def finn_extras_warning_harmless(warning):
    """Hinweise der Zusatz-Lesung nach Thema freigeben (Import-Check 18.12.2026).

    Am 17.12.2026 lasen beide Zusatz-Lesungen Suppe/Salat 3,50 € und Hauptgericht mit Suppe 11,00 € gleich und
    richtig, trugen aber Hinweise wie „Keine Nachspeisen auf dem Wochenbild“, „Allergene laut Tagesaushang“ oder
    „Sorte des Salats nicht angegeben“ – damit fielen die Zusatzangebote die ganze Woche weg. Frei sind nur Themen,
    die der Code ohnehin nicht übernimmt (Nachspeise fehlt, Allergene/Energiewerte, Sorte/Bezeichnung, Jahr);
    ein Zweifelswort sperrt weiterhin. Die Preise selbst sichert die Übereinstimmung beider Lesungen.
    """
    w = normal(warning)
    if not w:
        return True
    if any(x in w for x in FINN_EXTRAS_DOUBT):
        return False
    year = "jahr" in w and any(x in w for x in ("nicht angegeben", "nicht sichtbar", "nicht gedruckt", "nicht ersichtlich",
                                                "kein jahr", "keine jahreszahl", "nicht lesbar", "nicht abgedruckt"))
    if "lesbar" in w and not year:
        return False
    no_dessert = (any(x in w for x in ("nachspeise", "dessert")) and
                  any(x in w for x in ("keine", "nicht beworben", "nicht angeboten", "nicht vorhanden")))
    meta = any(x in w for x in ("allergen", "energiewert", "kcal", "kalorien", "nährwert"))
    label = (any(x in w for x in ("sorte", "bezeichnung")) and
             any(x in w for x in ("nicht angegeben", "nicht genannt", "vorgegeben", "nicht näher")))
    return year or no_dessert or meta or label


def verify_finn_weekly_extras(first, second, image_url):
    """Validate a separate image scan for menu sides and combo prices."""
    aliases = {
        "suppe/salat": "Tagessuppe oder Salat",
        "tagessuppe oder salat": "Tagessuppe oder Salat",
        "menüoption": "Hauptgericht mit Suppe",
        "hauptgericht mit suppe": "Hauptgericht mit Suppe",
        "dessert": "Nachspeise",
        "nachspeise": "Nachspeise",
    }
    def extract(result):
        if result.get("status") != "found" or not all(map(finn_extras_warning_harmless, result.get("warnings") or [])):
            raise ValueError("Finn: Zusatzpreise nicht klar lesbar")
        prices={}
        for row in result.get("items") or []:
            if row.get("date") is not None or row.get("source_url") != image_url or row.get("confidence") not in ("high","medium"):
                raise ValueError("Finn: Zusatzpreis nicht aus aktuellem Originalbild")
            name=aliases.get(normal(row.get("category"))) or aliases.get(normal(row.get("name")))
            if name is None:
                raise ValueError("Finn: unbekannte oder spekulative Menüoption")
            amount=row.get("price_eur")
            if isinstance(amount, bool) or not isinstance(amount,(int,float)) or not 0.5 <= amount <= 30:
                raise ValueError("Finn: fehlender Zusatzpreis")
            # 22.12.2026: Eine Lesung nannte Suppe/Salat nur "medium" (obwohl beide gleich und richtig lasen); damit fiel
            # auch der Kombipreis 11 € weg und Finn stand die Woche ohne Preis ("X €") da. "medium" genügt, wenn der
            # Betrag im Bildzitat steht; dass beide Lesungen übereinstimmen, wird unten wie bisher verlangt.
            if row["confidence"] == "medium" and f"{amount:.2f}".replace(".",",") not in (row.get("evidence_excerpt") or "").replace(".",","):
                raise ValueError("Finn: Zusatzpreis unsicher und nicht im Bildzitat")
            included=[normal(x) for x in row.get("included_items") or []]
            # Der Kombipreis "Hauptgericht mit Suppe" enthält die Suppe schon dem Namen nach (17.12.2026: beide
            # Lesungen nannten included_items ["Suppe"]); alles andere bleibt gesperrt.
            if name == "Hauptgericht mit Suppe" and all(x in ("suppe", "tagessuppe") for x in included):
                included=[]
            if name in prices or len(row.get("evidence_excerpt") or "") < 8 or included:
                raise ValueError("Finn: doppelter/unbelegter Menüpreis")
            prices[name]=round(float(amount),2)
        if not prices:
            raise ValueError("Finn: keine Zusatzangebote erkannt")
        return prices
    prices=extract(first)
    if prices != extract(second):
        raise ValueError("Finn: Zusatzpreise widersprechen sich")
    return prices


def attach_finn_weekly_extras(days, prices, image_url):
    """Keep standalone sides distinct from included sides and combos."""
    for day, rows in days.items():
        for label in ("Tagessuppe oder Salat", "Nachspeise"):
            if label not in prices:continue
            rows.insert(0, {
                "name":label,"price":prices[label],
                "category":"Suppe/Salat" if label.startswith("Tagessuppe") else "Nachspeise",
                "diet":"unknown","description":"Separat erhältlich; nicht im Hauptgerichtpreis enthalten.",
                "allergens":[],"included_soup":None,"included_choices":[],
                "source_url":image_url,"ai_confidence":"two-model-price-agreement",
            })
        if "Hauptgericht mit Suppe" in prices:
            combo=prices["Hauptgericht mit Suppe"]
            for item in rows:
                if item["category"] in ("Suppe/Salat","Nachspeise"):continue
                if item.get("price") is not None and combo > item["price"]:
                    item["menu_options"]=[{"label":"Hauptgericht mit Suppe", "total_price":combo}]
    return days


def finn_extras_payload(ai, image, image_url):
    # Independently scan the SAME image for sides and full menu prices.
    # This is separate from the mains-only model extraction and is required
    # to avoid dropping the soup/salad section of a valid weekly board.
    extras_prompt=(
        f"Prüfe ausschließlich separat bestellbare Suppen, Salate, Nachspeisen "
        f"und ausdrücklich gedruckte Menü-Kombipreise auf DIESEM Wochenbild. "
        f"Quelle exakt {image_url}. Verwende JSON-Schema. "
        "Für einen einheitlichen Preis 'TAGESSUPPE ODER SALAT' genau EIN Objekt "
        "mit date=null, name='Tagessuppe oder Salat', category='Suppe/Salat', "
        "price_eur=gedruckter Einzelpreis. "
        "Für 'HAUPTGERICHT MIT SUPPE' genau EIN Objekt mit date=null, "
        "name='Hauptgericht mit Suppe', category='Menüoption', "
        "price_eur=gedruckter GESAMTPREIS. "
        "Nachspeisen nur wenn konkret mit Preis auf dem Wochenbild beworben. "
        "Keine erfundenen Sorten; keine kostenlosen Inklusivleistungen. "
        "Jeder Eintrag braucht ein kurzes wörtliches evidence_excerpt aus dem Bild. "
        "Bei fehlenden/unklaren Zusatzpreisen status=unclear, nie raten."
    )
    return [{"role":"user","content":[
        {"type":"text","text":extras_prompt},
        ai.claude_ai.image_block(image),
    ]}]


def fetch_finn(monday, *, key, previous, now=None):
    with legacy.frist(legacy.LOKAL_SEKUNDEN):
        raw = legacy.safe_get(FINN_URL)
    image_url = select_finn_image(raw, monday)
    # Download every time: publishers can replace bytes under the same URL.
    with legacy.frist(legacy.LOKAL_SEKUNDEN):
        image = legacy.safe_get(image_url, 5_000_000)
    if not image.startswith(b"\xff\xd8\xff") or len(image) < 8_000:
        raise ValueError("Finn: ungültige oder zu kleine Speisekarten-JPEG")
    sha = hashlib.sha256(image).hexdigest()
    if (previous.get("content_sha256") == sha and previous.get("state") in ("ok", "cached")
        and previous.get("review_version") == FINN_REVIEW_VERSION
        and previous.get("review_week_start") == monday.isoformat()):
        return None, sha, image_url
    if not key:
        raise ValueError("Finn: ANTHROPIC_API_KEY fehlt für die Originalbild-Analyse (Secret für die Claude API)")
    clock = now or datetime.now(TZ)
    now = clock.isoformat(timespec="seconds")
    # Begrenzte Wiederholungen statt "erst morgen wieder": Eine einzelne
    # gescheiterte Bildlesung soll sich am selben Vormittag selbst beheben,
    # ohne dass ein unlesbares Bild stündlich Kosten verursacht.
    ident = attempts.identity(monday.isoformat(), FINN_REVIEW_VERSION, sha)
    if (not previous.get("attempts") and previous.get("last_attempt_sha256") == sha and
        previous.get("last_attempt_version") == FINN_REVIEW_VERSION and
        previous.get("last_attempt_week_start") == monday.isoformat() and
        previous.get("last_attempt_at", "")[:10] == now[:10]):
        previous["attempts"] = {"identity": ident, "day": now[:10], "count": 1,
                                "last_at": previous["last_attempt_at"]}
    permitted, reason = attempts.allowed(previous, ident, clock)
    if not permitted:
        raise ValueError("Finn: diese Bildversion " + reason)
    attempts.register(previous, ident, clock)
    # Mark an attempt BEFORE the paid model call. The caller retains this
    # record even if the models disagree or the API returns an error.
    previous.update({"last_attempt_sha256": sha, "last_attempt_at": now,
                     "last_attempt_version": FINN_REVIEW_VERSION,
                     "last_attempt_week_start": monday.isoformat(),
                     "source_image": image_url})
    spec = importlib.util.spec_from_file_location("finn_visual_ai", ROOT / "ai-pilot" / "ai_direct.py")
    ai = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ai)
    prompt = (
        f"Extrahiere ausschließlich die HAUPTGERICHTE des offiziellen Finn-Wochenbilds "
        f"für {monday.isoformat()} bis {(monday+timedelta(days=4)).isoformat()}. "
        "Lies sichtbare Wochentage und Tagesdaten im Bild. Übernimm die Gerichtsnamen wortgetreu, " 
        "nicht paraphrasieren oder übersetzen. Zwei Hauptgerichte je Tag, "
        "keine Tagessuppe, keine Getränke, keine Werbung, kein Menü-Upgrade als eigenes Gericht. "
        "Setze price_eur nur auf den regulären ausdrücklich im Bild gedruckten Preis "
        "HAUPTGERICHT, NICHT den Kombipreis mit Suppe. "
        "category aus der Bildspalte: Veggie, Vegan, Fleisch oder Fisch. "
        "included_items ist leer (Suppe ist nicht kostenlos). "
        f"source_url muss exakt {image_url} sein. "
        "Steht bei einem Wochentag ausdrücklich, dass geschlossen oder Feiertag ist, gib für diesen Tag keine "
        "Gerichte aus und nenne es in warnings (z. B. 'Dienstag: geschlossen (Feiertag)'); das ist kein Grund für "
        "status=unclear. Fehlt ein Wochentag sonst, fehlt ein Preis oder ist die Woche unklar: status=unclear; "
        "keine erfundenen Inhalte. "
        "Verwende das Bild selbst, nicht Metadaten als Beweis für Gerichtnamen."
    )
    payload = [{"role": "user", "content": [
        {"type": "text", "text": prompt},
        ai.claude_ai.image_block(image),
    ]}]
    # Zwei unabhängige Lesungen der schwierigen Bildkarte, beide mit dem starken Modell
    # (zentral in ai-models.json); sie müssen übereinstimmen.
    strong = small = ai.claude_ai.HARD
    # Zusatzangebote (Suppe/Salat, Kombipreis) werden gleich mitgefragt, damit alle Lesungen im selben
    # Claude-Stapel liegen (sonst je Runde ein Lauf Wartezeit).
    extras_payload = finn_extras_payload(ai, image, image_url)

    # Wartet dieselbe Bildversion nur noch auf die Freigabeprüfung (menu_sanity, Claude-Stapel), haben die
    # Lesungen ihre eigene Prüfung schon bestanden: dann auch an Folgetagen wiederverwenden statt neu zu
    # bezahlen und einen weiteren Lauf zu warten (16.12.2026: Freigabe kam abends, nächster Lauf erst am
    # Folgetag – die Lesungen galten nicht mehr, Finn fehlte einen weiteren Tag).
    # Die Freigabeprüfung löscht content_sha256; welche Bildversion gelesen wurde, steht in "gelesen_sha256".
    reuse = (previous.get("state") == "review_pending" and previous.get("gelesen_sha256") == sha and
             previous.get("review_version") == FINN_REVIEW_VERSION and
             previous.get("review_week_start") == monday.isoformat())

    def reading(variant, model, request):
        # Gleiche Anfrage, bewusst getrennte Lesungen: "variante" hält sie im Stapel auseinander.
        def call():
            with ai.claude_ai.kontext(schritt="finn_ai", lokal="finn", variante=variant, ueber_tage=reuse):
                return ai.call_model(key, model, request)[0]
        return call
    first, second, extra_a, extra_b = ai.claude_ai.collect_pending([
        reading("lesung-1", strong, payload), reading("lesung-2", small, payload),
        reading("zusatz-1", small, extras_payload), reading("zusatz-2", strong, extras_payload)])
    for value in (first, second):
        if isinstance(value, Exception):
            raise value
    for label, res in (("Lesung 1", first), ("Lesung 2", second)):
        print("Finn analysis", label, "status", res.get("status"),
              "items", len(res.get("items") or []),
              "warnings", (res.get("warnings") or [])[:4],
              "notes", (res.get("notes") or "")[:170], flush=True)
    for res in (first, second):
        issues = ai.validate(res, [{"url": image_url, "fetched": True}], monday, "finn")
        if issues:
            raise ValueError("Finn: KI-Validierung: "+"; ".join(issues[:3]))
    try:
        days = validate_finn_pair(first, second, monday, image_url)
    except ValueError as initial_error:
        # One bounded escalation, not repeated hourly retries: stronger
        # reader independently rescans the original image. Require two
        # sufficiently agreeing full reads, not a single model's assertion.
        print("Finn: Widerspruch in der Doppelanalyse, dritte Kontrolle:", str(initial_error)[:120], flush=True)
        third = reading("lesung-3", strong, payload)()
        issues = ai.validate(third, [{"url": image_url, "fetched": True}], monday, "finn")
        if issues:
            raise ValueError("Finn: dritte KI-Validierung fehlgeschlagen: "+"; ".join(issues[:3]))
        days = resolve_finn_three_reads(first, second, third, monday, image_url)
    try:
        for value in (extra_a, extra_b):
            if isinstance(value, Exception):
                raise value
        extras=verify_finn_weekly_extras(extra_a,extra_b,image_url)
        days=attach_finn_weekly_extras(days,extras,image_url)
        print("Finn: bestätigte Zusatzangebote",extras,flush=True)
    except Exception as exc:
        # A missing/unclear side offer must never delete confirmed main courses.
        print("::warning::Finn Zusatzangebote nicht freigegeben: "+str(exc)[:180],flush=True)
    return days, sha, image_url


def run(today, *, karma_only=False):
    monday = legacy.target_week_monday(today)
    data = json.loads(DATA.read_text(encoding="utf-8"))
    status = json.loads(STATUS.read_text(encoding="utf-8"))
    if data.get("weekStart") != monday.isoformat():
        raise ValueError("Neue Restaurants: Datenbank enthält andere Woche")
    now = datetime.now(TZ).isoformat(timespec="seconds")
    key = __import__("os").environ.get("ANTHROPIC_API_KEY", "").strip()
    source_states = status.setdefault("sources", {})
    previous_problems = [p for p in status.get("problems", [])
                         if not p.startswith(("karmafood:", "finn:"))]
    errors = []
    for ident in (("karmafood",) if karma_only else ("karmafood", "finn")):
        previous = source_states.get(ident, {})
        restaurant = legacy.restaurant(data, ident)
        if legacy.week_published(data, ident, monday) and previous.get("state") in ("ok", "cached"):
            # Wochenkarte bereits geprüft veröffentlicht: kein erneuter Abruf, keine KI-Kosten.
            source_states[ident] = {**previous, "state": "cached",
                                    "note": "Wochenkarte bereits geprüft veröffentlicht; kein erneuter Abruf"}
            continue
        untouched = copy.deepcopy(previous)
        try:
            if ident == "karmafood":
                with legacy.frist(legacy.LOKAL_SEKUNDEN):
                    days, digest, source_url = fetch_karma(monday)
            else:
                days, digest, source_url = fetch_finn(monday, key=key, previous=previous)
            if days is None:
                if ident == 'finn':
                    for rows in restaurant.get('days',{}).values():
                        for item in rows:
                            if item.get('description') == 'Optionales Suppen-/Salat-Menü laut Originalbild (Aufpreis separat).':
                                item['description']=''
                source_states[ident] = {**previous, "state": "cached", "checked_at": now}
                continue
            legacy.candidate_quality_gate(ident, restaurant.get("days", {}), days)
            restaurant["days"] = days
            restaurant["status"] = "verified" if ident == "karmafood" else "ai_crosschecked"
            restaurant["validFrom"] = monday.isoformat()
            restaurant["validUntil"] = (monday+timedelta(days=4)).isoformat()
            restaurant["note"] = ("HTML-Tageskarte + unabhängiger Original-PDF-Tarifabgleich"
                                  if ident == "karmafood" else
                                  "Wochenbild, Wochenkennzeichnung und zwei KI-Modellprüfungen")
            src = legacy.source(data, ident)
            src["status"] = restaurant["status"]
            src["validFrom"] = restaurant["validFrom"]
            src["validUntil"] = restaurant["validUntil"]
            source_states[ident] = {
                "state": "ok", "last_success": now, "checked_at": now,
                "consecutive_failures": 0, "content_sha256": digest, "gelesen_sha256": digest,
                "source_image": source_url if ident == "finn" else None,
                "review_version": FINN_REVIEW_VERSION if ident == "finn" else None,
                "review_week_start": monday.isoformat(),
                "source_pdf": source_url if ident == "karmafood" else None,
            }
        except StapelOffen as pending:
            # Lesungen liegen im Claude-Stapel: kein Fehlversuch (Zähler unverändert), Karte bleibt wie sie ist;
            # der nächste Lauf holt die Ergebnisse ab und prüft sie wie bisher.
            source_states[ident] = {**untouched, "checked_at": now,
                                    "note": "KI-Lesung wartet auf den Claude-Stapel"}
            print(f"::notice::{ident}: wartet auf den Claude-Stapel – {str(pending)[:180]}", flush=True)
        except Exception as exc:
            msg = str(exc)[:220]
            waiting = ("andere Woche" in msg or "noch nicht veröffentlicht" in msg)
            if ident == "finn" and "Bildquelle mehrdeutig" in msg:
                waiting = False
            source_states[ident] = {
                **previous, "state": "not_published" if waiting else "error",
                "checked_at": now,
                "last_success": previous.get("last_success"),
                "consecutive_failures": 0 if waiting else previous.get("consecutive_failures", 0)+1,
                "note": msg,
            }
            if not waiting:
                errors.append(f"{ident}: {type(exc).__name__}: {msg}")
            if not sum(len(x) for x in restaurant.get("days", {}).values()):
                restaurant["status"] = "not_published" if waiting else "empty"
            print(f"::warning::{ident}: {msg}", flush=True)
    legacy.validate_meal_components(data)
    status["problems"] = previous_problems + errors
    status["quality_warnings"] = legacy.quality_warnings(data, today)
    status["quality_warning_count"] = len(status["quality_warnings"])
    status["health"] = ("degraded" if status["problems"] or status["quality_warning_count"]
                        else "healthy")
    status["next_run"] = ("Wachlauf Fr-Nacht bis Mo-Abend (Sa/So je 3x, Mo vormittags alle 15 Minuten, "
                          "solange Menüs fehlen), sonst nach GitHub-Zeitplan (Europe/Vienna)")
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    FRONT.write_text("window.CAMPUS_LUNCH_DATA = "+
                     json.dumps(data, ensure_ascii=False, separators=(",", ":"))+";\n", encoding="utf-8")
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return len(errors)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="YYYY-MM-DD")
    ap.add_argument("--karma-only", action="store_true", help="No image-model calls on code pushes")
    args = ap.parse_args()
    today = date.fromisoformat(args.date) if args.date else datetime.now(TZ).date()
    return run(today, karma_only=args.karma_only)


if __name__ == "__main__":
    sys.exit(main())
