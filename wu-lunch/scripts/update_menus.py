#!/usr/bin/env python3
"""WU-Lunch: quellenbewusster, fehlertoleranter Wochen-Import für data.js.
Keine externen Zugangsdaten nötig. GitHub Actions führt das Skript aus.
"""
from __future__ import annotations
import argparse
import hashlib
from difflib import SequenceMatcher
import json
import logging
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import fitz
import requests
from bs4 import BeautifulSoup
from abruf_schutz import frist, frist_ende, frist_start, stuecke
from source_archive import capture, failure
from robots_check import USER_AGENT, RobotsBlocked, ensure_allowed

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data.js"
JSON_PATH = ROOT / "data" / "menus.json"
STATUS_PATH = ROOT / "status.json"
TZ = ZoneInfo("Europe/Vienna")
WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag")
ALLOWED = {"shop.baschly.com", "www.wumensa.at", "wumensa.at", "www.dascampus.at",
           "dascampus.at", "www.dasglashaus.at", "dasglashaus.at", "losteria.net", "www.losteria.net", "xn--omakche-q2a.at", "www.xn--omakche-q2a.at", "topfdeckel.at", "www.topfdeckel.at", "www.zurgruenenhuette.com", "zurgruenenhuette.com", "lia.coffee", "www.lia.coffee", "karmafood.at", "www.karmafood.at", "finn.wien", "www.finn.wien", "cdn.shopify.com"}
MONTHS = {"jan":1,"jän":1,"jänner":1,"feb":2,"mär":3,"maer":3,"apr":4,"mai":5,"jun":6,"jul":7,
          "aug":8,"sep":9,"okt":10,"nov":11,"dez":12}
URLS = {
    "mensa":"https://www.wumensa.at/menuplan-deutsch/",
    "campus":"https://www.dascampus.at/dc-mittagsmenues",
    "glashaus":"https://www.dasglashaus.at/menues",
    "baschly_veg":"https://shop.baschly.com/collections/lunch-special/products/lunch-special-veggie",
    "baschly_meat":"https://shop.baschly.com/collections/lunch-special/products/lunch-special-mit-fleisch",
    "losteria":"https://losteria.net/at/menue/menu-della-casa/",
    "omakueche":"https://www.xn--omakche-q2a.at/",
    "topfdeckel":"https://topfdeckel.at/",
    "gruenehuette":"https://www.zurgruenenhuette.com/mittags-menu",
    "lia":"https://lia.coffee/",
    "karmafood":"https://karmafood.at/pages/wochenmenu-karma-food-wien",
    "finn":"https://finn.wien/blogs/news/mittagsmenu",
}
# 07.12.2026: Lia zeigt das WU-Wochenmenü nicht mehr auf der Startseite, sondern auf der Filialseite
# (und auf /pages/menu). Die Startseite bleibt erste Adresse; fehlt dort der WU-Abschnitt, gilt die Filialseite.
LIA_WU_PAGE="https://lia.coffee/pages/lia-coffee-1020"
LIA_HEAD=re.compile(r"Tagesmenü\s+Lia\s+Coffee\s+am\s+WU\s+Campus",re.I)


def get_lia(get=None):
    get=get or safe_get
    raw=get(URLS["lia"])
    text=raw.decode("utf-8","replace") if isinstance(raw,bytes) else str(raw)
    return raw if LIA_HEAD.search(text) else get(LIA_WU_PAGE)
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

def tidy(text):
    return re.sub(r"\s+", " ", str(text).replace("\xa0"," ").replace("¦"," | ")).strip(" \n\t•|-")

def euros(s):
    m = re.search(r"(?:€\s*)?(\d{1,3}[,.]\d{2})\s*€?", str(s))
    return float(m.group(1).replace(",", ".")) if m else None

def _span(start, end):
    """Zeitraum mit eigenständig datiertem Start. Ein unmögliches Enddatum (Tippfehler: davor oder Wochen
    später) macht den Plan nicht unlesbar – dann gilt die Arbeitswoche ab dem Start. Ob der Start zur
    gesuchten Woche passt, prüfen die Aufrufer."""
    return (start, end) if 0 <= (end-start).days <= 14 else (start, start+timedelta(days=4))

def week_identity(p, monday, text=""):
    """Wochenbeleg: Der Plan beginnt am Montag der gesuchten Woche. Das handgetippte Enddatum zählt nicht
    (Karma Food, 23.11.2026: "23.11.-25.11." sperrte eine vollständige Karte). Beginnt der Plan wegen eines
    Feiertags später in derselben Woche, genügt das zusammen mit der passenden Kalenderwoche im Text."""
    if p is None:
        return False
    if p[0] == monday:
        return True
    week = re.search(r"\bKW\s*(\d{1,2})\b", text or "", re.I)
    return bool(week and int(week.group(1)) == monday.isocalendar().week and monday < p[0] <= monday+timedelta(days=4))

def period(text):
    m = re.search(r"(\d{1,2})\s*[./]\s*(\d{1,2})\s*[./]\s*(\d{2,4})\s*[-–—]\s*(\d{1,2})\s*[./]\s*(\d{1,2})\s*[./]\s*(\d{2,4})", text)
    if m:
        a,b,y,c,d,z = map(int,m.groups())
        try:
            x=date(y if y>99 else y+2000,b,a); q=date(z if z>99 else z+2000,d,c)
            return _span(x,q)
        except ValueError: pass
    m=re.search(r"(\d{1,2})\.\s*([a-zäöü]{3,})\.?\s*(\d{4})\s*[-–—]\s*(\d{1,2})\.\s*([a-zäöü]{3,})\.?\s*(\d{4})", text, re.I)
    if m:
        a,mo,y,b,mn,z=m.groups()
        try:
            x=date(int(y),MONTHS[mo.lower()[:3]],int(a))
            q=date(int(z),MONTHS[mn.lower()[:3]],int(b))
            return _span(x,q)
        except (KeyError,ValueError): pass
    # Webseiten mit Jahreszahl nur am Ende: "03.08 bis 07.08.2026".
    m=re.search(r"(\d{1,2})\s*[./]\s*(\d{1,2})\s*(?:[-–—]|bis)\s*(\d{1,2})\s*[./]\s*(\d{1,2})\s*[./]\s*(\d{4})",text,re.I)
    if m:
        a,b,d,e,y=map(int,m.groups())
        try:
            end=date(y,e,d); start=date(y-(1 if b>e else 0),b,a)
            return (start,end) if 0 <= (end-start).days <=14 else None
        except ValueError: pass
    # Monatsnamen mit nur einer Jahreszahl: "2. Nov - 6. Nov 2026".
    m=re.search(r"(\d{1,2})\.\s*([a-zäöü]{3,})\.?\s*(?:[-–—]|bis)\s*(\d{1,2})\.\s*([a-zäöü]{3,})\.?\s*(\d{4})",text,re.I)
    if m:
        a,ma,b,mb,y=m.groups()
        try:
            end=date(int(y),MONTHS[mb.lower()[:3]],int(b))
            start=date(int(y)-(1 if MONTHS[ma.lower()[:3]]>end.month else 0),MONTHS[ma.lower()[:3]],int(a))
            return (start,end) if 0 <= (end-start).days <=14 else None
        except (ValueError,KeyError): pass
    # Wix stellt die beiden Gültigkeitsdaten teils ohne sichtbaren Bindestrich dar.
    # Nur eng benachbarte Daten derselben Woche akzeptieren.
    dates=list(re.finditer(r"(\d{1,2})\.\s*([a-zäöü]{3,})\.?\s*(\d{4})",text,re.I))
    for i in range(len(dates)-1):
        a,b=dates[i],dates[i+1]
        if b.start()-a.end()>35:continue
        try:
            x=date(int(a.group(3)),MONTHS[a.group(2).lower()[:3]],int(a.group(1)))
            y=date(int(b.group(3)),MONTHS[b.group(2).lower()[:3]],int(b.group(1)))
            if 0 <= (y-x).days <=7:return x,y
        except (ValueError,KeyError):pass
    return None

def load_data():
    if JSON_PATH.exists():
        try: return json.loads(JSON_PATH.read_text(encoding="utf-8"))
        except (ValueError,OSError): pass
    s=DATA_PATH.read_text(encoding="utf-8").strip()
    prefix="window.CAMPUS_LUNCH_DATA ="
    if not s.startswith(prefix): raise ValueError("Unbekanntes data.js-Format; nicht überschreiben")
    return json.loads(s[len(prefix):].strip().rstrip(";"))

def load_status():
    try: return json.loads(STATUS_PATH.read_text(encoding="utf-8"))
    except (OSError,ValueError): return {"sources":{}}

LOKAL_SEKUNDEN=180   # je Lokal für alle Abrufe samt Wiederholungen und das Lesen

def safe_get(url, max_size=4_000_000):
    """Nur explizit erlaubte Hosts; Redirects, Größen, Timeouts und Versuche begrenzt."""
    session=requests.Session()
    session.headers.update({"User-Agent":USER_AGENT,
                            "Accept":"application/pdf,text/html;q=0.9,*/*;q=0.1"})
    last_error=None
    for attempt in range(3):
        u=url
        try:
            for _ in range(4):
                p=urlparse(u)
                if p.scheme!="https" or p.hostname not in ALLOWED or p.port not in (None,443) or p.username:
                    raise ValueError("Unzulässiges Abrufziel")
                ensure_allowed(u)   # robots.txt beachten; verbietet sie den Abruf, nichts umgehen
                with session.get(u,timeout=(6,20),allow_redirects=False,stream=True) as r:
                    if r.is_redirect:
                        u=urljoin(u,r.headers.get("Location",""))
                        continue
                    r.raise_for_status()
                    body=bytearray()
                    for chunk in stuecke(r):   # Gesamtzeit 60 s; timeout gilt nur je Lesevorgang
                        body.extend(chunk)
                        if len(body)>max_size: raise ValueError("Datei über Größenlimit")
                    if not body: raise ValueError("Leere Antwort")
                    capture(u,bytes(body))
                    return bytes(body)
            raise ValueError("Zu viele Redirects")
        except RobotsBlocked as exc:   # kein erneuter Versuch: das Lokal ist nicht abrufbar
            last_error=exc
            break
        except (requests.RequestException, ValueError) as exc:
            last_error=exc
            if attempt<2: time.sleep(1+2*attempt)
    failure(url,last_error)
    raise RuntimeError(f"Abruf fehlgeschlagen: {str(last_error)[:180]}")

def html_lines(raw):
    soup=BeautifulSoup(raw,"html.parser")
    for el in soup(["script","style","noscript","svg","footer","header","nav","template"]): el.decompose()
    return [t for v in soup.stripped_strings if (t:=tidy(v))]

def day_blocks(lines):
    out={}
    current=None
    for text in lines:
        normal=tidy(text).lower().rstrip(":")
        if normal in (x.lower() for x in WEEKDAYS):
            current=WEEKDAYS[[x.lower() for x in WEEKDAYS].index(normal)]
            out[current]=[]
        elif current is not None:
            out[current].append(text)
    return out

def weekday_dates(monday):
    return [(monday+timedelta(days=i),WEEKDAYS[i]) for i in range(5)]

def blank_days(monday):
    return {(monday+timedelta(days=i)).isoformat():[] for i in range(5)}

def make_item(name, price, category, diet="unknown", description="", allergens=None,
              included_soup=None, included_choices=None):
    """Behalte Hauptgericht, Suppe und Menüoptionen als getrennte Daten.
    Die Anzeige darf kein Bestandteil eines Menüs stillschweigend ausblenden.
    """
    return {"name":tidy(name),"price":price,"category":category,"diet":diet,
            "description":description,"allergens":allergens or [],
            "included_soup":tidy(included_soup) if included_soup else None,
            "included_choices":included_choices or []}

def apply_campus_prices(days):
    """Owner-specified menu tariffs; do not claim website price evidence."""
    for rows in days.values():
        for item in rows:
            category=tidy(item.get("category", "")).casefold()
            if category in {"menü 1", "menü mit fleisch", "regulär", "fleisch"}:
                item.update(price=13.90,category="Menü mit Fleisch",diet="meat",price_source="admin_tariff")
            elif category in {"menü 2", "vegetarisches menü", "vegetarisch", "vegan"}:
                item.update(price=12.90,category="Vegetarisches Menü",diet="veggie",price_source="admin_tariff")
    return days


def parse_campus(raw,monday):
    lines=html_lines(raw)
    all_text="\n".join(lines)
    p=period(all_text)
    if p and p[1]<monday:
        # Seite zeigt noch die Vorwoche (29.11.2026: Sonntag, Karte bis 26.11.): noch nicht veröffentlicht, kein Lesefehler.
        raise ValueError(f"Campus: Plan nicht von aktueller Woche (zeigt {p[0].isoformat()} bis {p[1].isoformat()})")
    if not p or not (p[0]<=monday<=p[1]):
        raise ValueError(f"Campus: Plan nicht für KW {monday}: {p}")
    marker=next((i for i,s in enumerate(lines) if re.search("Mittagsmenüs",s,re.I)),0)
    blocks=day_blocks(lines[marker:])
    result=blank_days(monday)
    for d,name in weekday_dates(monday):
        if not p[0]<=d<=p[1]: continue
        picks=[]
        for ln in blocks.get(name,[]):
            lo=ln.lower()
            if lo in {"regulär","vegetarisch","vegan","fleisch","menü 1","menü 2"}:continue
            if re.fullmatch(r"[ACDEFGHLMNOPR,\s]{1,30}",ln,re.I):continue
            if len(ln)<17 or re.search(r"^([0-9., €]+|telefon|kontakt|öffnungszeiten)",lo):continue
            if ln not in picks:picks.append(ln)
        result[d.isoformat()]=[make_item(t,None,f"Menü {i+1}") for i,t in enumerate(picks[:2])]
    if sum(len(v) for v in result.values())<4:
        raise ValueError("Campus: zu wenige Speisen erkannt")
    return apply_campus_prices(result),p

def parse_glashaus(raw,monday):
    lines=html_lines(raw); whole="\n".join(lines)
    p=period(whole)
    if p and p[1]<monday:
        raise ValueError(f"Glashaus: Plan nicht von aktueller Woche (zeigt {p[0].isoformat()} bis {p[1].isoformat()})")
    if not p or not (p[0]<=monday<=p[1]):
        raise ValueError(f"Glashaus: Plan nicht für KW {monday}: {p}; Textanfang: {whole[:230]!r}")
    blocks=day_blocks(lines)
    mt=re.search(r"Vegetarisch\s*€\s*(\d+[,\.]\d{2}).{0,300}?Fisch\s*&\s*Fleisch\s*€\s*(\d+[,\.]\d{2})",whole,re.I|re.S)
    costs=[float(c.replace(",",".")) for c in mt.groups()] if mt else [None,None]
    result=blank_days(monday)
    for d,name in weekday_dates(monday):
        if not p[0]<=d<=p[1]:continue
        picks=[]
        for ln in blocks.get(name,[]):
            if tidy(ln).lower() in {"feiertag","regulär","vegan","vegetarisch"}:continue
            # 22.12.2026: Am leeren Freitag (Feiertag) landete der Wix-Seitenrand "bottom of page" mit
            # 14,90 € als Gericht. Seitenränder und Bedienelemente sind nie Gerichte.
            if re.fullmatch(r"(?:top|bottom) of page|scroll(?: to top)?|nach oben",tidy(ln),re.I):continue
            if re.fullmatch(r"[ACDEFGHLMNOPR,\s]{1,30}",ln,re.I):continue
            if len(ln)<8:continue
            if ln not in picks:picks.append(ln)
        result[d.isoformat()]=[
            make_item(t,costs[i],"Vegetarisch" if i==0 else "Fisch / Fleisch",
                      "veggie" if i==0 else "meat", "Mit Suppe oder Salat",
                      included_choices=["Suppe", "Salat"]) for i,t in enumerate(picks[:2])
        ]
    if sum(len(v) for v in result.values())<6:
        raise ValueError("Glashaus: zu wenige Speisen erkannt")
    return result,p

# Fassung des Baschly-Lesers. Erhöhen, wenn sich das Leseergebnis einer unveränderten Karte ändert: Dann wird
# die Karte derselben Woche einmal neu gelesen (sonst gilt sie als unverändert und bleibt, wie sie war).
BASCHLY_PARSER_VERSION=2

BASCHLY_PAUSE=re.compile(r"\b((?:Winter|Weihnachts|Sommer|Oster|Betriebs)(?:pause|urlaub|ferien|sperre))\b",re.I)

def baschly_pause(raw,monday,today):
    """Hinweis je Tag, wenn der Shop selbst eine Pause ankündigt, sonst None.

    23.12.2026: Statt der Karte stand nur "Unser Onlineshop macht eine kurze Winterpause. Ab dem 4. Jänner 2027 sind
    wir wieder … da!". Das ist kein Lesefehler; ohne Hinweis stand in der App tagelang "Noch nicht veröffentlicht".
    """
    txt=" ".join(html_lines(raw))
    if re.search(r"Angebot (?:dieser|der) Woche",txt,re.I): return None
    found=BASCHLY_PAUSE.search(txt)
    if not found: return None
    back=re.search(r"\bab(?:\s+dem)?\s+(\d{1,2})\.\s*([A-Za-zä]+)\s+(20\d\d)",txt[found.start():found.start()+250],re.I)
    until=None
    if back:
        months=["jänner","februar","märz","april","mai","juni","juli","august","september","oktober","november","dezember"]
        name=back.group(2).lower().replace("januar","jänner")
        if name in months:
            until=date(int(back.group(3)),months.index(name)+1,int(back.group(1)))
    if until is None and back: return None
    word=found.group(1)
    text=word+(f" – wieder da ab {until.day}. {back.group(2)}" if until else "")
    result=blank_days(monday)
    for d,_ in weekday_dates(monday):
        if d<today or (until and d>=until): continue
        notice=make_item(text,None,"Hinweis","unknown","Kein Lunch Special laut Baschly")
        notice["priceLabel"]=" "
        result[d.isoformat()]=[notice]
    return result if any(result.values()) else None

def parse_baschly(raw,monday,meat=False):
    """Auch neue Produktseiten mit 'Tagessuppe:' und 'Hauptgericht:' korrekt lesen."""
    lines=html_lines(raw); txt="\n".join(lines)
    m=re.search(r"(?:Das\s+)?Angebot (?:dieser|der) Woche",txt,re.I)
    if not m: raise ValueError("Baschly: Wochenabschnitt fehlt – möglicherweise Seitendesign geändert")
    # 22.12.2026: Statt eines Gerichts steht ein Hinweis beim Tag ("Dienstag !!Inventur!!", "!!Kosher-Pop-Up!!"),
    # teils in derselben Zeile wie der Wochentag. Der Hinweis ist kein Gericht zu 9,50 €, erklärt aber den Tag.
    week_lines=[]
    for ln in txt[m.end():].splitlines():
        head=re.match(r"^\s*(Montag|Dienstag|Mittwoch|Donnerstag|Freitag)\s+(\S.*)$",ln)
        week_lines.extend([head.group(1),head.group(2)] if head else [ln])
    blocks=day_blocks(week_lines)
    result=blank_days(monday)
    notices={}
    # Shopify-Header können mehrere Tausend Zeichen lang sein. Nicht nur den Anfang prüfen.
    cost=euros(txt)
    if cost is None: raise ValueError("Baschly: Produktpreis fehlt")
    for d,w in weekday_dates(monday):
        options=[]
        soup_name=None
        for raw_line in blocks.get(w,[]):
            line=tidy(raw_line)
            if re.search(r"^(beilage|mit kleinem salat|mit suppe|take away|in den warenkorb|ändern|zum hier)",line,re.I):
                break
            if re.fullmatch(r"[ACDEFGHLMNOPR,\s]{1,35}",line,re.I):continue
            remark=re.fullmatch(r"!+\s*([^!]{3,60}?)\s*!+",line)
            if remark:
                notices.setdefault(d.isoformat(),tidy(remark.group(1)))
                continue
            if line.lower().startswith(("tagessuppe:", "tagessuppe :")):
                soup_name=tidy(line.split(":",1)[1])
                continue
            # 14.12.2026: Die Allergenangabe steht teils in derselben Zeile wie das Gericht
            # ("… mit Basmatireis Allergene: Glutenfrei, Laktosefrei" bzw. "… Allergene:"). Sie gehört nie
            # zum Gerichtsnamen; eine Zeile, die nur aus der Allergenangabe besteht, ist kein Gericht.
            line=tidy(re.sub(r"\s*\bAllergene\s*:.*$","",line,flags=re.I))
            if not line:continue
            if line.lower().startswith("hauptgericht:"):
                line=tidy(line.split(":",1)[1])
                if line:options.insert(0,line)
            elif len(line)>=12 and not line.lower().startswith(("täglich neue suppe","glutenfrei","vegan")):
                options.append(line)
        if options:
            result[d.isoformat()]=[make_item(options[0],cost,"Fleisch" if meat else "Veggie",
                "meat" if meat else "veggie","Mit Tagessuppe oder kleinem Salat",
                included_soup=soup_name, included_choices=["Tagessuppe","kleiner Salat"])]
        elif d.isoformat() in notices:
            notice=make_item(notices[d.isoformat()],None,"Hinweis","unknown","Kein Lunch Special laut Baschly")
            notice["priceLabel"]=" "  # kein "X €" für einen Hinweis
            result[d.isoformat()]=[notice]
    dish_days=sum(any(x["category"]!="Hinweis" for x in v) for v in result.values())
    # Ein vom Lokal selbst erklärter Tag (Inventur, Pop-Up) zählt mit; ohne jedes Gericht bleibt es ein Lesefehler.
    if dish_days<1 or sum(bool(v) for v in result.values())<4: raise ValueError("Baschly: weniger als vier Wochentage")
    # Wenn die Quelle Tagessuppen nennt, müssen sie vollständig ankommen.
    if re.search(r"Tagessuppe\s*:",txt,re.I):
        dishes={d:[x for x in items if x["category"]!="Hinweis"] for d,items in result.items()}
        missing=[d for d,items in dishes.items() if items and not items[0].get("included_soup")]
        # Fehlt die Suppe an einzelnen Tagen, bleibt nur die Suppenangabe weg; fehlt sie überall, obwohl die
        # Seite Suppen nennt, wurde die Karte falsch gelesen.
        if missing and len(missing)==sum(bool(items) for items in dishes.values()):
            raise ValueError(f"Baschly: Tagessuppen fehlen für {missing}")
    return result

def pdf_lines(page):
    lines=[]
    for b in page.get_text("dict")["blocks"]:
        if b.get("type")!=0:continue
        for line in b.get("lines",[]):
            spans=line.get("spans",[])
            if spans:
                x=min(s["bbox"][0] for s in spans); y=min(s["bbox"][1] for s in spans)
                lines.append((x,y,tidy(" ".join(s["text"] for s in spans))))
    return sorted(lines,key=lambda v:(v[1],v[0]))

def pdf_cell_word_lines(page, left, right, top, bottom):
    """Extrahiere innerhalb einer echten Tabellenzelle anhand der Wort-Bounding-Boxes.
    Verhindert, dass eine PyMuPDF-Zeile an einer benachbarten Tagesspalte klebt.
    """
    words=[]
    for word in page.get_text("words",sort=False):
        x0,y0,x1,y1,txt,*_=word
        cx=(x0+x1)/2
        cy=(y0+y1)/2
        if left<=cx<right and top<=cy<bottom:
            value=tidy(txt)
            if value: words.append((cy,x0,value))
    words.sort(key=lambda x:(round(x[0]/3),x[1]))
    lines=[]
    for y,x,value in words:
        if not lines or abs(y-lines[-1][0])>3.2:
            lines.append([y,[(x,value)]])
        else:
            lines[-1][1].append((x,value))
    return [(min(x for x,_ in tokens),y,tidy(" ".join(value for x,value in sorted(tokens))))
            for y,tokens in lines]


def mensa_closed_columns(page,edges,below):
    """Tagesspalten (0 = Montag), in denen unter der Kopfzeile kein einziges Wort steht.

    21.12.2026: Donnerstag und Freitag waren eine graue Fläche mit Weihnachtsbaum. An einem Betriebstag steht in jeder
    Spalte etwas (mindestens "XXX" und die Wochenangebote), eine leere Spalte belegt deshalb einen geschlossenen Tag.
    Bleiben weniger als drei Tage übrig, gilt die Messung nicht; die Karte wird dann wie bisher abgelehnt.
    """
    counts=[0]*5
    for x0,y0,x1,y1,*_ in page.get_text("words"):
        if y0<below-1:continue
        for i in range(5):
            if edges[i]<=(x0+x1)/2<edges[i+1]:counts[i]+=1
    closed={i for i,count in enumerate(counts) if not count}
    # Bei wenig Text könnte eine leere Spalte auch zu einer verbundenen Zelle des Nachbartags gehören.
    full=[count for count in counts if count]
    return closed if len(full)>=3 and min(full)>=15 else set()


def parse_mensa(raw,monday):
    if not raw.startswith(b"%PDF-"): raise ValueError("Mensa: PDF nicht gefunden")
    if len(raw)>12_000_000: raise ValueError("Mensa-PDF zu groß")
    result=blank_days(monday)
    with fitz.open(stream=raw,filetype="pdf") as doc:
        if not 1<=len(doc)<=4: raise ValueError("Mensa: unerwartete Seitenanzahl")
        text="\n".join(p.get_text("text") for p in doc)
        p=period(text)
        if p is None:
            # PDF-Schriftarten können das Startdatum als "02..2026" extrahieren.
            # Fallback nur, wenn Kalenderwoche UND vollständig lesbares Enddatum passen.
            kw=re.search(r"(?:SPEISEPLAN|MENÜPLAN)?\s*KW\s*(\d{1,2})",text,re.I)
            ends=re.findall(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b",text)
            if kw and int(kw.group(1))==monday.isocalendar().week:
                for dd,mm,yyyy in ends[:6]:
                    try:
                        end=date(int(yyyy),int(mm),int(dd))
                        if end in (monday+timedelta(days=4), monday+timedelta(days=3)):
                            p=(monday,end)
                            break
                    except ValueError:pass
        if not week_identity(p,monday,text):
            raise ValueError(f"Mensa: PDF ist nicht aus aktueller Woche: {p}; Textlänge={len(text)}, Textanfang={text[:165]!r}")
        cats=[("Tagessuppe",r"^Tagess?uppe$"),
              ("Powered by plants / Veggie",r"^Powered by plants|^100% plant based|^Veggie$"),
              ("Meaty",r"^Meaty$"),("Global & Grill",r"^Global\s*&\s*Grill$"),
              ("Soup Deal",r"^Soup Deal$"),("Pizza",r"^Pizza\s*&\s*Co$"),
              ("Bowls",r"^Bowls\s*&\s*Co$"),("Pasta",r"^Pasta\s*&\s*Co$")]
        for page in doc:
            rows=pdf_lines(page)
            headers=[]
            for b in page.get_text("dict")["blocks"]:
                if b.get("type")!=0:continue
                for line in b.get("lines",[]):
                    spans=line.get("spans",[])
                    label=tidy(" ".join(s["text"] for s in spans))
                    if not spans or label.upper() not in (w.upper() for w in WEEKDAYS):continue
                    left=min(s["bbox"][0] for s in spans)
                    right=max(s["bbox"][2] for s in spans)
                    cy=min(s["bbox"][1] for s in spans)
                    headers.append(((left+right)/2,cy,label))
            # Tabellenspalten sind um die Mitte der Überschrift zentriert.
            # Am linken Textrand zu schneiden vermischt die Nachbarspalten.
            headers.sort(key=lambda v:v[0])
            if len(headers)<5:continue
            unique=[]
            for h in headers:
                if not any(abs(h[0]-k[0])<8 for k in unique):unique.append(h)
            headers=unique[:5]
            if len(headers)<5:continue
            centers=[v[0] for v in headers]
            boundary=[]
            for x,y,t in rows:
                if x >= centers[0]-(centers[1]-centers[0])/2:continue
                for label,pat in cats:
                    if re.search(pat,t,re.I) and not any(v[1]==label for v in boundary):
                        boundary.append((y,label))
            boundary.sort()
            if not boundary:continue
            edges=([centers[0]-(centers[1]-centers[0])/2]+[(a+b)/2 for a,b in zip(centers,centers[1:])]
                   +[centers[4]+(centers[4]-centers[3])/2])
            header_words=[w for w in page.get_text("words") if w[4].upper() in {x.upper() for x in WEEKDAYS}]
            closed=mensa_closed_columns(page,edges,max((w[3] for w in header_words),default=0))
            last_open=max(i for i in range(5) if i not in closed)
            for d,w in weekday_dates(monday):
                matching=next((i for i,entry in enumerate(headers) if entry[2].upper()==w.upper()),None)
                if matching is None or matching in closed:continue
                left=(centers[matching-1]+centers[matching])/2 if matching else max(0,centers[0]-(centers[1]-centers[0])/2)
                right=(centers[matching]+centers[matching+1])/2 if matching<4 else min(page.rect.width,centers[4]+(centers[4]-centers[3])/2)
                for j,(sy,label) in enumerate(boundary):
                    if label not in {"Tagessuppe","Powered by plants / Veggie","Meaty","Global & Grill"}:continue
                    bottom=boundary[j+1][0] if j+1<len(boundary) else page.rect.height
                    # Category labels are vertically centred in coloured rows,
                    # not their upper edge. Reading from label y drops the first
                    # dish lines. Prefer the actual vector row rectangle.
                    row_top=sy+1
                    backgrounds=[v["rect"] for v in page.get_drawings()
                                 if v.get("fill") is not None and v["rect"].height>12
                                 and v["rect"].x0<left and v["rect"].x1>centers[last_open]
                                 and v["rect"].y0<=sy<v["rect"].y1]
                    if backgrounds:
                        row=min(backgrounds,key=lambda r:r.height)
                        row_top=row.y0
                        bottom=row.y1
                    # Die Mensa legt einen roten Smart-Menü-Werbebanner direkt
                    # unter „Meaty“. Er ist kein Bestandteil des Tagesgerichts.
                    promo=[y for x,y,labeltext in rows
                           if sy<y<bottom and re.search(r"Mach den Deal|Smart Men[üu]",labeltext,re.I)]
                    if promo:
                        bottom=min(bottom,min(promo)-2)
                    if bottom<=sy+4:continue
                    # Volle PDF-Textzeilen verwenden statt get_text(clip=...):
                    # Clipping schneidet am Spaltenrand Wörter ab und mischt Nachbarzellen.
                    # Wortzentren statt linkem Zeilenanfang verwenden:
                    # die fünf Tages-Spalten enthalten stark unterschiedlich breite Zeilen.
                    cell=pdf_cell_word_lines(page,left,right,row_top,bottom-1)
                    if not cell:
                        cell=[(x,y,text) for x,y,text in rows
                              if left-1<=x<right-1 and sy+1<=y<bottom-1]
                    cell.sort(key=lambda v:(round(v[1]/3),v[0]))
                    content="\n".join(v[2] for v in cell)
                    cost=euros(content)
                    names=[]
                    for _,_,line in cell:
                        if re.fullmatch(r"[ACDEFGHLMNOPR,\s]{1,35}",line):continue
                        if re.search(r"Mach den Deal|Smart Menü|Beilagensalat um nur|zu deinem Menü",line,re.I):continue
                        line=re.sub(r"€\s*\d{1,3}[,.]\d{2}|\d{1,3}[,.]\d{2}\s*€?","",line)
                        line=tidy(re.sub(r"(?:\s*\bStück)?\s*€\s*$","",line))
                        # Feiertag/geschlossen ist wie "XXX" kein Gericht (z. B. 8. Dezember).
                        if line and line.lower() not in {"xxx","-","laut tagesaushang"} and not CLOSED_CELL.match(line):names.append(line)
                    title=tidy(" ".join(names))
                    if len(title)<8 or len(title)>180:continue
                    diet="veggie" if label=="Powered by plants / Veggie" else "meat" if label=="Meaty" else "unknown"
                    result[d.isoformat()].append(make_item(title,cost,label,diet))
    # Qualitäts-Gate: PDF-Zell-Schnittfehler erzeugen abgeschnittene Namen
    # ("esuppe", "tter Chicken") – niemals ungeprüft als Menü veröffentlichen.
    for day_items in result.values():
        for item in day_items:
            title=item["name"]
            if not title or len(title)>160 or not re.match(r'["„“«(]?[0-9½¼A-ZÄÖÜ]',title):
                raise ValueError(f"Mensa: verstümmelter Tabellenzelltext erkannt ({title[:55]!r})")
            if item["category"]=="Tagessuppe" and not SOUP_WORD.search(title):
                raise ValueError(f"Mensa: verdächtige Suppe ({title[:55]!r})")
    coverage=sum(1 for v in result.values() if sum(x["category"]=="Meaty" for x in v)>0)
    if coverage<3: raise ValueError(f"Mensa: nur {coverage}/5 Tage Meaty erkannt; PDF-Tabelle prüfen")
    if sum(len(v) for v in result.values())<10:raise ValueError("Mensa: PDF-Extraktion unvollständig")
    return result,p

# Zwischen zwei Saisonkarten steht nur "Unser neues Menu della Casa startet in Kürze." (1.1.2027).
LOSTERIA_PAUSE=re.compile(r"menu\s+della\s+casa\s+(?:startet|beginnt|kommt|folgt)\s+in\s+k(?:ü|ue)rze",re.I)


def losteria_due(last_success,today):
    """Saisonkarte neu abrufen: wöchentlich und nach jedem Monatswechsel (die Karte wechselt monatlich).

    Mit 14 Tagen Abstand stand am 1.1.2027 noch die Karte vom 22.12. online, obwohl das Lokal sie schon entfernt hatte.
    """
    try:last=date.fromisoformat(last_success[:10])
    except ValueError:return False
    return (today-last).days>=7 or (last.year,last.month)!=(today.year,today.month)


def parse_losteria(raw):
    """Gerichte der Saisonkarte; leere Liste, wenn das Lokal selbst die nächste Karte erst ankündigt."""
    soup=BeautifulSoup(raw,"html.parser")
    announced=LOSTERIA_PAUSE.search(soup.get_text(" ",strip=True))   # steht in einem <header>, der gleich wegfällt
    for bad in soup(["script","style","nav","footer","header"]):bad.decompose()
    items=[]
    for h in soup.find_all(["h2","h3"]):
        heading=tidy(h.get_text(" ",strip=True))
        if len(heading)<9 or not heading.isupper() or heading.lower() in {"menu della casa"}:continue
        paragraphs=[]
        for node in h.next_elements:
            if getattr(node,"name",None) in ("h1","h2","h3"):break
            if isinstance(node,str):
                s=tidy(node)
                if s:paragraphs.append(s)
            if len(" ".join(paragraphs))>450:
                # Letztes Gericht (29.12.2026, Tortina): Danach folgen lange Hinweise. Der Text bis zum ersten Preis gehört dazu.
                priced=next((i for i,s in enumerate(paragraphs) if euros(s) is not None),None)
                if priced is not None:paragraphs=paragraphs[:priced+1]
                break
        desc=tidy(" ".join(paragraphs)); cost=euros(desc)
        if cost is not None and len(desc)<450:
            items.append(make_item(heading.lower().title(),cost,"Saisonkarte","unknown",desc[:180]))
        if len(items)>=12:break
    if not items and announced:return []
    if len(items)<2:raise ValueError("L'Osteria: Saisonkarte nicht lesbar")
    return items


def buffet_days(monday):
    """Foto der Erwachsenen-Tafel: ein Tagesbuffet, freitags chinesisch."""
    days=blank_days(monday)
    for i,(d,weekday) in enumerate(weekday_dates(monday)):
        name="Chinesisches All-you-can-eat-Buffet (Erwachsene)" if i==4 else "All-you-can-eat-Buffet (Erwachsene)"
        days[d.isoformat()]=[make_item(name,10.90,"Buffet","unknown",
            "Mo–Fr 11:00–15:00; Buffet to go 10,90 €")]
    return days

def topf_portion_item(name, category, small, large, diet="unknown", description=""):
    """One restaurant dish, with explicit portion prices for one display row."""
    item=make_item(name,small,category,diet,description)
    item["price_small"]=small
    item["price_large"]=large
    return item

def topf_section(lines, names, following):
    begin=next((i for i,line in enumerate(lines) if tidy(line).casefold() in names),None)
    if begin is None:raise ValueError("Topf&Deckel: Menübereich fehlt: "+str(names))
    end=next((i for i in range(begin+1,len(lines)) if tidy(lines[i]).casefold() in following),len(lines))
    return lines[begin+1:end]

def topf_starters(lines):
    """Read every separately purchasable soup and salad from Vorspeisen.

    Topf & Deckel publishes ``Haussalat`` in the same section and with the
    same small/large tariff as its soups. It is not a garnish of a main dish.
    """
    section=topf_section(lines,{"starters","vorspeisen","suppen & vorspeisen"},
                         {"main dish","hauptspeisen","hauptgerichte"})
    starters=[]
    seen=set()
    for i,line in enumerate(section):
        label=tidy(line)
        soup=bool(re.search(r"(?:suppe|eintopf|consommé|bouillon)",label,re.I))
        salad="salat" in label.casefold()
        if not (soup or salad):
            continue
        if re.search(r"^(?:klein|gross|groß|€|salat/suppe)",label,re.I) or len(label)>105:
            continue
        if label.casefold() in seen:continue
        seen.add(label.casefold())
        starters.append(topf_portion_item(label,"Suppe" if soup else "Salat",3.90,5.90,
                         "veggie" if salad else "unknown",
                         "Vorspeise, separat erhältlich; klein / groß"))
        if len(starters)>=5:break
    return starters

def topf_desserts(lines):
    """Read the published dessert section with its explicit price."""
    try:
        section=topf_section(lines,{"dessert","desserts","nachspeisen"},set())
    except ValueError:
        return []
    price=euros(" ".join(section))
    # Some legacy daily pages expose only the Dessert heading.  That is not
    # evidence for a purchasable dessert, so omit it; the browser importer
    # requires a priced dessert when the current interactive tab shows one.
    if price is None:
        return []
    desserts=[]
    seen=set()
    for line in section:
        label=tidy(line)
        if not (5<=len(label)<=105) or label.casefold() in seen:
            continue
        if ("dessert" not in label.casefold() and "nachspeise" not in label.casefold()) or "€" in label:
            continue
        # Newsletter welcome gifts appear below the menu on the same page.
        # They are conditional promotions, not separately purchasable dishes.
        if re.search(r"gratis|erstes dessert|geht auf uns|newsletter|willkommens",label,re.I):
            continue
        seen.add(label.casefold())
        desserts.append(make_item(label,price,"Nachspeise","unknown","Separat erhältlich"))
    if not desserts:
        raise ValueError("Topf&Deckel: Dessert fehlt")
    return desserts

TOPF_PORTION_TARIFF=(7.50,11.90)

def topf_portion_prices(section):
    """Klein-/Groß-Preis aus der Bereichsüberschrift der Seite lesen.

    Steht dort "KLEIN € 7.50 / GROSS € 11.90", gelten diese gedruckten Preise.
    Nur wenn die Überschrift keine Preise zeigt, gilt der bisher bekannte Tarif.
    """
    head=" ".join(tidy(x) for x in section[:10])
    found=re.search(r"KLEIN\s*€\s*(\d{1,2}[.,]\d{2})\s*/?\s*GRO(?:SS|ß)\s*€\s*(\d{1,2}[.,]\d{2})",head,re.I)
    if not found:return TOPF_PORTION_TARIFF
    small,large=(float(x.replace(",",".")) for x in found.groups())
    if not 0<small<large<=60:raise ValueError("Topf&Deckel: Portionspreise der Seite widersprüchlich")
    return small,large

def topf_main_items(lines):
    section=topf_section(lines,{"main dish","hauptspeisen","hauptgerichte"},
                         {"dessert","desserts","nachspeisen"})
    small,large=topf_portion_prices(section)
    items=[]
    seen=set()
    # 8.12.2026: Die Beilagenzeile lautet jetzt "mit Bulgur. Allergene: ..." statt "Beilage: Bulgur. ...";
    # auch ohne Allergene ("mit Couscous."). Ein Gericht beginnt nie mit "mit".
    side_line=lambda value:(bool(re.match(r"(?:[\wäöüÄÖÜ]+\s+){0,2}beilagen?\s*:",tidy(value),re.I))
                            or tidy(value).casefold().startswith("allergene")
                            or bool(re.fullmatch(r"mit\s+[^.€]{2,80}\.(?:\s*Allergene\s*:.*)?",tidy(value),re.I)))
    # Wochenkarten-Layout (seit November 2026): Jede Karte lautet "[Veggie] Name /
    # Beilage: ... Allergene: ...", das Veggie-Zeichen steht also VOR dem Gericht.
    # Im älteren Layout ohne Beilagenzeilen steht es NACH dem Gericht. Nie beides
    # zugleich auswerten – sonst bekäme ein Fleischgericht das Zeichen des Nachbarn.
    described=any(side_line(x) for x in section)
    badge=lambda j:0<=j<len(section) and tidy(section[j]).casefold() in ("veggie","vegan")
    stop_terms=("beilage:","allergene","veggie","veg","klein","gross","groß",
                "image:","salat/suppe","mit ","nur in","€","kleine portion")
    for i,text in enumerate(section):
        label=tidy(text)
        # 7.12.2026: "Balsamico Linsen" (16 Zeichen) fehlte am Donnerstag, weil Gerichte mindestens
        # 18 Zeichen lang sein mussten. Im Wochenkarten-Layout belegt die folgende Beilagenzeile, dass
        # davor ein Gericht steht – dann zählt auch ein kurzer Name.
        dish_card=described and i+1<len(section) and side_line(section[i+1])
        if not ((18 if not dish_card else 4)<=len(label)<=155) or label.casefold().startswith(stop_terms):
            continue
        if "€" in label or re.fullmatch(r"[ACDEFGHLMNOPR,\s]{1,40}",label,re.I):
            continue
        # Beilagenzeilen in jeder Schreibweise sind kein eigenes Gericht. 18.11.2026:
        # "Optionale Beilage: Basmatireis. Allergene: ..." wurde als Hauptgericht zum
        # vollen Preis gelesen; die Abschlussprüfung hielt die Karte deshalb zurück.
        if side_line(label):
            continue
        if label.casefold() in seen:continue
        seen.add(label.casefold())
        is_veg="veggie" in label.casefold() or (badge(i-1) if described else badge(i+1))
        if label.casefold().startswith("special"):
            price=euros(" ".join(section[i+1:i+5]))
            if price is None:raise ValueError("Topf&Deckel: Special-Preis fehlt")
            item=topf_portion_item(label,"Special",None,price,"veggie" if is_veg else "unknown",
                                   "Nur groß erhältlich")
        else:
            item=topf_portion_item(label,"Hauptgericht",small,large,"veggie" if is_veg else "unknown",
                                   "Preis klein / groß")
        items.append(item)
        if len(items)>=8:break
    if len(items)<2:raise ValueError("Topf&Deckel: zu wenige Hauptgerichte")
    return items

def topf_combo_items():
    return [
        make_item("Light Lunch Kombi: kleines Hauptgericht + kleine Suppe/Salat, Getränk oder Dessert",
                  9.50,"Menükombo","unknown","Eine Option zum kleinen Hauptgericht wählbar"),
        make_item("Big Lunch Kombi: großes Hauptgericht + kleine Suppe/Salat, Getränk oder Dessert",
                  13.90,"Menükombo","unknown","Eine Option zum großen Hauptgericht wählbar"),
    ]

def week_start(day,month,end_month,year):
    """Beginn von "28. Dezember – 1. Jänner 2027": Die Jahreszahl gehört zum Enddatum."""
    return date(year-(1 if month>end_month else 0),month,day)

def parse_topfdeckel(raw,today,monday):
    """Read dated daily HTML including starters. Does not borrow other days."""
    lines=html_lines(raw)
    whole="\n".join(lines)
    months={"jänner":1,"januar":1,"februar":2,"märz":3,"april":4,"mai":5,"juni":6,
            "juli":7,"august":8,"september":9,"oktober":10,"november":11,"dezember":12}
    m=re.search(r"(Montag|Dienstag|Mittwoch|Donnerstag|Freitag),?\s+(\d{1,2})\.\s*(\w+)\s+(\d{4})",whole,re.I)
    if not m:raise ValueError("Topf&Deckel: datierter Tagesplan fehlt")
    mo=months.get(m.group(3).casefold())
    if mo is None or date(int(m.group(4)),mo,int(m.group(2)))!=today or m.group(1).casefold()!=WEEKDAYS[today.weekday()].casefold():
        raise ValueError("Topf&Deckel: kein datierter Plan für heute")
    return topf_starters(lines)+topf_main_items(lines)+topf_desserts(lines)+topf_combo_items()

def parse_topfdeckel_week(raw,today,monday):
    """Use current dated weekly page's SSR Monday tab even on later weekdays."""
    lines=html_lines(raw)
    whole=" ".join(lines)
    m=re.search(r"(\d{1,2})\.\s*(Jänner|Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\s*[–-]\s*(\d{1,2})\.\s*(Jänner|Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\s*(\d{4})",whole,re.I)
    if not m:raise ValueError("Topf&Deckel Wochenmenü: Datumsbereich fehlt")
    months={"jänner":1,"januar":1,"februar":2,"märz":3,"april":4,"mai":5,"juni":6,"juli":7,"august":8,"september":9,"oktober":10,"november":11,"dezember":12}
    first=week_start(int(m.group(1)),months[m.group(2).casefold()],months[m.group(4).casefold()],int(m.group(5)))
    last=date(int(m.group(5)),months[m.group(4).casefold()],int(m.group(3)))
    if first!=monday or last!=monday+timedelta(days=4):
        raise ValueError("Topf&Deckel Wochenmenü: nicht aktuelle Woche")
    # A week title does NOT prove which interactive weekday tab is selected.
    # Reject without an explicit weekday marker. Otherwise Friday meals can
    # be published under Monday when the site changes its default tab.
    raise ValueError("Topf&Deckel Wochenmenü: aktiver Wochentag nicht verifizierbar")


def parse_gruenehuette(raw,monday):
    """Wochenteller inkl. getrenntem HTML von Tageskürzel und Gerichtstext.

    Squarespace erzeugt <strong>MO:</strong><span>Gericht</span> als zwei
    stripped_strings. Es darf weder ein leeres Gericht gespeichert noch
    der Folgetext dem falschen Tag zugeordnet werden.
    """
    lines=html_lines(raw); whole="\n".join(lines)
    # Die Überschrift wird von Hand getippt: Jahr zwei- oder vierstellig oder gar nicht, mit "vom" oder ":" davor.
    m=re.search(r"TAGESTELLER\s*/\s*LUNCH\s*SPECIAL\D{0,12}?(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?(?:\s*(\d{4}|\d{2})\b)?",whole,re.I)
    if not m:raise ValueError("Grüne Hütte: Datumsüberschrift fehlt")
    year=int(m.group(3)) if m.group(3) else monday.year
    try:
        start=date(year if year>99 else year+2000,int(m.group(2)),int(m.group(1)))
    except ValueError:
        raise ValueError("Grüne Hütte: Datumsüberschrift fehlt") from None
    if not m.group(3) and abs((start-monday).days)>180:  # Jahreswechsel ohne Jahreszahl
        start=start.replace(year=start.year+(1 if start<monday else -1))
    if start!=monday:raise ValueError(f"Grüne Hütte: Plan ist nicht von aktueller Woche: {start}")
    out=blank_days(monday)
    labels={"MO":0,"DI":1,"MI":2,"DO":3,"FR":4}
    current=None
    pending=None
    rx=re.compile(r"^(MO|DI|MI|DO|FR|Veggie)\s*:\s*(.*)$",re.I)
    for line in lines:
        text=tidy(line)
        match=rx.match(text)
        if match:
            label,content=match.group(1).upper(),tidy(match.group(2))
            if label in labels:current=labels[label];pending="meat"
            elif current is not None:pending="veggie"
            else:continue
            if not content:continue
        elif pending is not None:
            # Erwartete getrennte Textzeile direkt nach "MO:" oder "Veggie:".
            content=text
            if re.match(r"^(?:TAGESTELLER|Suppen zur Auswahl|[€\d]|Take out|Kaffeepause)",content,re.I):
                pending=None
                continue
        else:
            continue
        # Nur vollwertige Gerichtsnamen übernehmen.
        if current is not None and len(content)>=9 and not re.fullmatch(r"[ACDEFGHLMNOPR,\s]+",content,re.I):
            day=(monday+timedelta(days=current)).isoformat()
            # Feiertag: "GROSSE SPEISEKARTE" statt Tagesteller (8.12.2026) ist ein Hinweis,
            # kein Gericht; er bekommt weder den Tagestellerpreis noch die Suppe dazu.
            # 22.12.2026: Der Hinweis trägt auch Zusatztext ("A LA CARTE ( geöffnet bis 15:30 )",
            # "FEIERTAG geschlossen") – er ist trotzdem kein Tagesteller zu 13,50/14,50 €.
            if re.match(r"(?:(?:gro(?:ss|ß)e\s+)?speisekarte|[àa]\s*la\s*carte|geschlossen|ruhetag|feiertag)(?![\wäöüß])",content,re.I):
                if not out[day]:
                    label=tidy(re.sub(r"\(\s*([^()]*)\)",lambda m:"("+m.group(1).strip()+")",content[:300]))
                    notice=make_item("Große Speisekarte (kein Tagesteller)" if "speisekarte" in content.casefold()
                                     else label.capitalize() if label.isupper() else label,
                                     None,"Hinweis","unknown","")
                    notice["priceLabel"]=" "  # kein "X €" für einen Hinweis
                    out[day].append(notice)
                pending=None
                continue
            if any(x["category"]=="Hinweis" for x in out[day]):
                pending=None
                continue
            if len(out[day])<2 and content not in [x["name"] for x in out[day]]:
                out[day].append(make_item(content,14.50 if current==4 else 13.50,
                    "Vegetarisch" if pending=="veggie" else "Tagesteller",
                    "veggie" if pending=="veggie" else "unknown",
                    "Suppe optional +2,00 €"))
        pending=None
    # Mindestens drei gefüllte Tage: Eine Woche mit Feiertag und Zwickeltag bleibt sichtbar.
    dishes={day:[x for x in v if x["category"]!="Hinweis"] for day,v in out.items()}
    if sum(len(v) for v in dishes.values())<3 or sum(bool(v) for v in dishes.values())<3:
        raise ValueError("Grüne Hütte: unvollständiger Wochenplan; keine leeren Gerichte veröffentlichen")
    # Die vier Suppenarten stehen oberhalb der Wochentage. Sie sind gegen
    # Aufpreis wählbar, NICHT automatisch im Hauptgericht enthalten.
    soup_marker=next((i for i,line in enumerate(lines)
                     if "suppen zur auswahl" in line.casefold()),None)
    soup_options=[]
    if soup_marker is not None:
        for line in lines[soup_marker+1:soup_marker+5]:
            text=tidy(line)
            if re.search(r"^(unsere speisen|mo\s*:|montag)",text,re.I):
                break
            # Auflistungen können über zwei getrennte HTML-Elemente laufen.
            for part in re.split(r"\s*,\s*|\s+oder\s+",text,flags=re.I):
                part=tidy(part)
                if re.search(r"(suppe|creme|consommé|bouillon)",part,re.I) and 5<len(part)<75:
                    soup_options.append(part)
    soup_options=list(dict.fromkeys(soup_options))
    soup_label="Suppen zur Auswahl: "+", ".join(soup_options) if soup_options else "Suppe nach Wahl zum Tagesteller"
    for day,items in out.items():
        if dishes[day]:
            items.append(make_item(soup_label,2.0,"Suppe (Aufpreis)","unknown",
                "Optional zum Tagesteller; +2,00 €, kein eigener Hauptgerichtpreis"))
    return out,(monday,monday+timedelta(days=4))

def parse_lia_table(raw,monday):
    """Lia-Wochenkarte im Tabellenbaustein (seit 07.12.2026: "lia-table-menu" auf der Filialseite,
    "lia-menu"/"lia-day"/"lia-item" auf /pages/menu).

    Je Tag ein <article class="lia-table-day"> mit Überschrift "Mittwoch, 9.12." und je Gericht ein
    <li class="lia-table-item"> mit deutschem Namen (__first), englischer Übersetzung (__second),
    Allergenen (__bracket), MEAT/VEGGIE (__badge) und Preis (__price, z. B. "10.0"). Nur der Abschnitt
    "Tagesmenü Lia Coffee am WU Campus" zählt. Gibt None zurück, wenn die Seite diesen Baustein nicht hat.
    """
    soup=BeautifulSoup(raw,"html.parser")
    section=next((sec for sec in soup.select("section.lia-table-menu, section.lia-menu")
                  if (title:=sec.select_one(".lia-table-menu__title, .lia-menu__title")) and LIA_HEAD.search(tidy(title.get_text(" ")))),None)
    if section is None:
        return None
    result=blank_days(monday)
    found_dates=[]
    pattern=re.compile(r"^(Montag|Dienstag|Mittwoch|Donnerstag|Freitag)\s*,?\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?",re.I)
    for article in section.select("article.lia-table-day, article.lia-day"):
        heading=article.select_one(".lia-table-day__title, .lia-day__title")
        match=pattern.search(tidy(heading.get_text(" "))) if heading else None
        if not match:continue
        weekday=next(i for i,w in enumerate(WEEKDAYS) if w.lower()==match.group(1).lower())
        expected=monday+timedelta(days=weekday)
        try:
            actual=date(expected.year,int(match.group(3)),int(match.group(2)))  # Jahr des Tages, nicht des Montags (1.1.)
        except ValueError:
            continue
        found_dates.append(actual.isoformat())
        # Der Beleg für die Woche bleibt streng: Datum und Wochentag müssen zur gesuchten Woche passen.
        if actual!=expected:continue
        items=[]
        for row in article.select("li.lia-table-item, li.lia-item"):
            first=row.select_one(".lia-table-item__first, .lia-item__first")
            name=tidy(first.get_text(" ")) if first else ""
            if not name:continue
            if CLOSED_CELL.match(name):
                # "FEIERTAG / HOLIDAY" (8.12.2026) ist ein Hinweis ohne Preis, kein Gericht.
                if not items:
                    notice=make_item(name.capitalize() if name.isupper() else name,None,"Hinweis","unknown","")
                    notice["priceLabel"]=" "
                    items.append(notice)
                break
            cost=row.select_one(".lia-table-item__price, .lia-item__price")
            amount=re.fullmatch(r"€?\s*(\d{1,2})(?:[.,](\d{1,2}))?\s*€?",tidy(cost.get_text(" "))) if cost else None
            price=float(amount.group(1)+"."+(amount.group(2) or "0")) if amount else None
            if price is not None and not 2<=price<=45:price=None
            badge=row.select_one(".lia-table-item__badge, .lia-item__badge")
            kind=(badge.get("data-food-type") or tidy(badge.get_text(" "))).casefold() if badge else ""
            diet="veggie" if kind in ("veggie","vegan","vegetarian") else "meat" if kind in ("meat","fish") else "unknown"
            bracket=row.select_one(".lia-table-item__bracket, .lia-item__bracket")
            allergens=re.sub(r"[^A-Z]","",tidy(bracket.get_text(" ")).upper()) if bracket else ""
            if not any(x["name"].casefold()==name.casefold() for x in items):
                items.append(make_item(name,price,"Hauptgericht",diet,
                    "Suppe oder Salat auf Wunsch; "+("Preis bestätigt" if price is not None else "Preis nicht bestätigt")+"; AG-Sticker -1,00 €",
                    allergens=list(allergens)))
        if items:
            result[expected.isoformat()]=items[:4]
    if sum(len(v) for v in result.values())<1:
        raise ValueError("Lia WU: kein gültiger Wochenplan für "+monday.isoformat()+
                         " (veröffentlichte Daten: "+", ".join(found_dates[:5])+")")
    return result,(monday,monday+timedelta(days=4))


def parse_lia_week(raw,monday):
    """Lia WU speichert eine ganze Woche auf der Homepage, nicht auf der Filial-Unterseite.

    Nur der WU-Abschnitt ist zulässig: ein datierter Eintrag für einen anderen
    Lia-Standort ist kein WU-Menü.
    """
    table=parse_lia_table(raw,monday)
    if table is not None:
        return table
    lines=html_lines(raw)
    if not any(LIA_HEAD.search(t) for t in lines):
        # Seit 07.12.2026 stehen Abschnittskopf und Tagesüberschriften in <header>-Elementen
        # ("lia-table-menu__header", "lia-table-day__header"), die html_lines als Seitenkopf verwirft.
        page=BeautifulSoup(raw,"html.parser")
        for el in page(["script","style","noscript","svg","footer","nav","template"]): el.decompose()
        lines=[t for v in page.stripped_strings if (t:=tidy(v))]
    # Keep the source element boundaries as a second, stricter price signal.
    # Lia renders German text, an English translation and the price in one
    # ``li``.  ``stripped_strings`` deliberately flattens that structure and
    # can otherwise make the price look like a prefix for the next dish.
    soup=BeautifulSoup(raw,"html.parser")
    li_prices=[]
    def lia_key(value):
        return re.sub(r"[^\w]+"," ",value.casefold(),flags=re.UNICODE).strip()
    for element in soup.find_all("li"):
        text=tidy(element.get_text(" ",strip=True))
        amount=euros(text)
        if amount is not None:
            li_prices.append((lia_key(text),amount))
    # Seit 07.12.2026 steht der Kopf in Großbuchstaben ("TAGESMENÜ LIA COFFEE AM WU CAMPUS"), und auf
    # /pages/menu steht er zuerst in einer Liste aller Standorte. Zählt nur der Kopf, unter dem bis zum
    # nächsten Lia-Abschnitt datierte Tage folgen.
    day_head=re.compile(r"^(Montag|Dienstag|Mittwoch|Donnerstag|Freitag)\s*,?\s*\d{1,2}\s*\.\s*\d{1,2}",re.I)
    def section_end(start):
        return next((i for i in range(start+1,len(lines))
                     if re.search(r"Tagesmenü\s+Lia\b",lines[i],re.I)),len(lines))
    candidates=[i for i,t in enumerate(lines) if LIA_HEAD.search(t)]
    if not candidates:
        raise ValueError("Lia WU: Menüabschnitt fehlt auf der Startseite")
    head=next((i for i in candidates if any(day_head.search(t) for t in lines[i+1:section_end(i)])),candidates[0])
    tail=section_end(head)
    region=lines[head:tail]
    headings=[]
    pattern=re.compile(r"^(Montag|Dienstag|Mittwoch|Donnerstag|Freitag)\s*,?\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?",re.I)
    for i,line in enumerate(region):
        m=pattern.search(line)
        if m:headings.append((i,m))
    if not headings:
        raise ValueError("Lia WU: keine datierten Gerichte auf der Startseite")
    result=blank_days(monday)
    found_dates=[]
    for n,(idx,match) in enumerate(headings):
        weekday=next((i for i,w in enumerate(WEEKDAYS) if w.lower()==match.group(1).lower()),None)
        if weekday is None:continue
        expected=monday+timedelta(days=weekday)
        try:
            actual=date(expected.year,int(match.group(3)),int(match.group(2)))  # Jahr des Tages, nicht des Montags (1.1.)
        except ValueError:
            continue
        found_dates.append(actual.isoformat())
        if actual!=expected:continue
        limit=headings[n+1][0] if n+1<len(headings) else len(region)
        items=[]
        pending_price=None
        skip_english=False
        detail_lines=region[idx+1:limit]
        for offset,line in enumerate(detail_lines):
            if re.search(r"(?:Verfügbar von|Änderungen vorbehalten|Alle Preise inkl)",line,re.I):break
            text=tidy(line)
            if not text or text.lower().startswith(("hauptgericht","tagesmenü","suppe zum","salat zum")):continue
            vegetarian=bool(re.search(r"\b(?:Veggie|Vegan)\b",line,re.I))
            if skip_english:
                if vegetarian and items:items[-1]["diet"]="veggie"
                skip_english=False
                continue
            # Lia prints its EUR price after the translated dish and allergens.
            # An isolated amount also belongs to the preceding main course.
            price_line=re.fullmatch(r"€\s*(\d{1,3}[,.]\d{2})",text)
            if price_line:
                amount=float(price_line.group(1).replace(",","."))
                previous=tidy(detail_lines[offset-1]) if offset else ""
                # Lia's markup can put a trailing price in its own element.
                # A price following a separate English translation is the
                # historic prefix layout for the following German item; all
                # other isolated prices attach to the preceding unpriced dish.
                after_translation=bool(re.search(r"\([^)]{1,16}\)",previous) and
                                       ("/" in previous or re.search(r"\b(?:with|style|and|of)\b",previous,re.I)))
                if items and items[-1].get("price") is None and not after_translation:
                    items[-1]["price"]=amount
                    items[-1]["description"]=items[-1]["description"].replace("Preis nicht bestätigt","Preis bestätigt")
                else:
                    pending_price=amount
                continue
            pref=re.match(r"^€\s*(\d+[,\.]\d{2})",text)
            if pref:
                pending_price=float(pref.group(1).replace(",","."))
                text=tidy(text[pref.end():])
                if not text:continue
            # Strip only a trailing explicit price, never an allergen or date.
            suffix=re.search(r"(?:\s|\))€\s*(\d{1,3}[,.]\d{2})\s*$",text)
            explicit_price=float(suffix.group(1).replace(",",".")) if suffix else None
            if suffix:text=tidy(text[:suffix.start()])
            # Deutsch und Englisch stehen bei Lia teils in getrennten HTML-Spans;
            # ein abschließender Slash kündigt den englischen Teil an.
            english_after=bool(re.search(r"\s+/\s*$",text))
            text=re.split(r"\s+/\s*",text,maxsplit=1)[0]
            text=re.sub(r"\s*\([A-Z, ]{1,16}\)\s*(?:Veggie|Vegan)?$", "", text, flags=re.I).strip()
            if len(text)<13 or len(text)>175:
                if english_after:skip_english=True
                continue
            # Nur bestätigte WU-Basispreise anwenden, sonst Preis unbekannt.
            general=re.search(r"Hauptgericht\s*(?:main\s*dish)?\s*€\s*(\d+[,\.]\d{2})"," ".join(region[:headings[0][0]]),re.I)
            price=explicit_price if explicit_price is not None else (pending_price if pending_price is not None else (float(general.group(1).replace(",",".")) if general else None))
            pending_price=None
            diet="veggie" if vegetarian else "unknown"
            # Doppelte deutsche Einträge im WU-Menü ebenfalls nicht duplizieren.
            if not any(x["name"].casefold()==text.casefold() for x in items):
                items.append(make_item(text,price,"Hauptgericht",diet,
                    "Suppe oder Salat auf Wunsch; "+("Preis bestätigt" if price is not None else "Preis nicht bestätigt")+"; AG-Sticker -1,00 €"))
            if english_after:skip_english=True
        # A named dish and exactly one explicit price in its own original list
        # element is stronger evidence than the flattened-line heuristic.
        # Never set a price from a generic tariff or another restaurant's row.
        for item in items:
            dish=lia_key(item["name"])
            candidates={amount for source_text,amount in li_prices
                        if dish in source_text}
            if len(candidates)==1:
                item["price"]=candidates.pop()
                item["description"]=item["description"].replace("Preis nicht bestätigt","Preis bestätigt")
        if items:
            result[expected.isoformat()]=items[:4]
    if sum(len(v) for v in result.values())<1:
        raise ValueError("Lia WU: kein gültiger Wochenplan für "+monday.isoformat()+
                         " (veröffentlichte Daten: "+", ".join(found_dates[:5])+")")
    return result,(monday,monday+timedelta(days=4))

def restaurant(data,identifier):
    return next(v for v in data["restaurants"] if v["id"]==identifier)

def source(data,identifier):
    return next(v for v in data["sources"] if v["id"]==identifier)

def weekly_cache_valid(data,identifier,monday):
    r=restaurant(data,identifier)
    if r.get("status") not in ("verified","current","ai_checked"):return False
    if data.get("weekStart")!=monday.isoformat():return False
    if r.get("validFrom") and not (r["validFrom"]<=monday.isoformat()<=r.get("validUntil","")):return False
    return sum(len(v) for v in r.get("days",{}).values())>= (10 if identifier=="mensa" else 6)

PUBLISHED_STATES = ("verified", "current", "ai_checked", "ai_crosschecked")

def recheck_all():
    """Ausdrücklich alles neu prüfen (Code-Änderung oder Häkchen beim manuellen Start)."""
    return os.environ.get("WU_RECHECK_ALL") == "1"

def week_published(data,identifier,monday):
    """Wochenkarte liegt geprüft und vollständig für genau diese Woche vor.

    Vorgabe des Betreibers (17.11.2026): Ein Restaurant, das seine Wochenkarte
    veröffentlicht hat, wird in dieser Woche nicht mehr neu abgerufen – weder
    am Wochenende noch bei den dichten Montagsprüfungen. Das spart Abrufe und
    KI-Kosten und verhindert, dass ein guter Stand durch eine misslungene
    Neu-Auswertung ersetzt wird (so geschehen bei der Mensa am 16.11.2026).
    Unvollständige Wochen (ein Tag leer) und undatierte Karten zählen nicht.
    """
    if recheck_all():return False
    r=restaurant(data,identifier)
    if data.get("weekStart")!=monday.isoformat() or r.get("status") not in PUBLISHED_STATES:return False
    if r.get("validFrom")!=monday.isoformat():return False
    return all(r.get("days",{}).get((monday+timedelta(days=i)).isoformat()) for i in range(5))

def menu_fingerprint(raw):
    """Fingerprint des sichtbaren HTML-Textes ohne Skripte oder volatile Attribute."""
    if raw.startswith(b"%PDF-"):return hashlib.sha256(raw).hexdigest()
    soup=BeautifulSoup(raw,"html.parser")
    for tag in soup(["script","style","svg","noscript","header","footer","nav","template"]):
        tag.decompose()
    return hashlib.sha256(" ".join(soup.stripped_strings).encode("utf-8")).hexdigest()

def undated_card_is_stale(meta,digest,monday):
    """Karte ohne Datum (Baschly): Sie gilt erst als Karte der neuen Woche, wenn sie sich geändert hat.

    `meta` ist der gespeicherte Stand der Quelle: `content_sha256` der zuletzt gezeigten Karte und `shown_week`,
    die Woche, in der sie gezeigt wurde. Steht in einer späteren Woche noch dieselbe Karte auf der Seite, ist
    sie die der Vorwoche (beobachtet: Samstag 21.11. bis Montag 23.11.2026, 05:30 Uhr).
    """
    shown=meta.get("shown_week")
    return bool(digest and shown and shown!=monday.isoformat() and meta.get("content_sha256")==digest)

# Zelle eines geschlossenen Tages im Mensa-Plan; Suppen heißen nicht immer "…suppe".
CLOSED_CELL=re.compile(r"\s*(feiertag|geschlossen|kein betrieb|betriebsurlaub|ruhetag)\b",re.I)
# Die deutsche Mensa-Karte druckt die Tagessuppe teils englisch (8.12.2026: "Creamy vegetable soup").
SOUP_WORD=re.compile(r"suppe|soup|bouillon|broth|brühe|eintopf|minestrone|consomm|fond\b|creme|cream|chowder",re.I)

def candidate_quality_gate(identifier,old_days,new_days):
    previous=sum(len(x) for x in old_days.values())
    current=sum(len(x) for x in new_days.values())
    if current<1 or (previous>=5 and current<previous*.65):
        raise ValueError(f"{identifier}: Menü enthält deutlich weniger Gerichte ({previous} -> {current})")
    # Ein einzelnes auffälliges Gericht darf nicht die ganze Woche sperren: Es wird weggelassen (Name) bzw.
    # ohne Preis gezeigt. Sind es mehrere, hat der Leser die Karte falsch zerlegt – dann wird nichts übernommen.
    odd_names,odd_prices=[],[]
    for day,items in new_days.items():
        for item in items:
            name=tidy(item.get("name",""))
            price=item.get("price")
            if len(name)<4 or len(name)>190 or name.endswith((" /",":")):
                odd_names.append((day,item))
            elif price is not None and (not isinstance(price,(int,float)) or isinstance(price,bool) or price<=0 or price>120):
                odd_prices.append((day,item))
    limit=max(1,current//5)
    if len(odd_names)>limit:
        raise ValueError(f"{identifier} {odd_names[0][0]}: auffälliger Gerichtsname")
    if len(odd_prices)>limit:
        raise ValueError(f"{identifier} {odd_prices[0][0]}: auffälliger Preis")
    for day,item in odd_names:
        logging.warning("%s %s: auffälliges Gericht weggelassen: %r",identifier,day,str(item.get("name"))[:60])
        new_days[day].remove(item)
    for day,item in odd_prices:
        logging.warning("%s %s: auffälliger Preis entfernt: %r",identifier,day,item.get("price"))
        item["price"]=None
    return True

def compare_verified_week(old_days,new_days):
    """Schützt bereits überprüfte Wochenmenüs vor grob falsch gelesenen PDF-Spalten."""
    ratios=[]
    for day,items in new_days.items():
        previously={x.get("category"):x.get("name","") for x in old_days.get(day,[])}
        for x in items:
            name=previously.get(x["category"])
            if name:
                a=re.sub(r"\W+","",name.casefold())
                b=re.sub(r"\W+","",x["name"].casefold())
                ratios.append(SequenceMatcher(None,a,b,autojunk=False).ratio())
    if len(ratios)>=8 and sum(v<0.34 for v in ratios)>len(ratios)*0.35:
        raise ValueError("Mensa: PDF-Zellzuordnung widerspricht vorhandenen, überprüften Tagesgerichten")
    
def apply_result(data,identifier,days,status,validity=None):
    r=restaurant(data,identifier); s=source(data,identifier)
    r["days"]=days; r["status"]=status
    s["status"]=status
    if validity:
        r["validFrom"]=s["validFrom"]=validity[0].isoformat()
        r["validUntil"]=s["validUntil"]=validity[1].isoformat()
    else:
        r["validFrom"]=s["validFrom"]=None
        r["validUntil"]=s["validUntil"]=None

def validate_meal_components(data):
    """Gegen versehentlich verlorene Inklusivleistungen – auch für neue Restaurants."""
    for r in data.get("restaurants",[]):
        for day,items in r.get("days",{}).items():
            # Bei identischen Gerichten muss die kleine Portion günstiger sein.
            portion_prices={}
            for item in items:
                name=item.get("name","")
                match=re.search(r"\s*\((klein|groß)\)$",name,re.I)
                if match and item.get("price") is not None:
                    base=name[:match.start()].casefold().strip()
                    portion_prices.setdefault(base,{})[match.group(1).lower()]=item["price"]
            for base,prices in portion_prices.items():
                if "klein" in prices and "groß" in prices and prices["klein"]>=prices["groß"]:
                    raise ValueError(f"{r['id']} {day}: kleine Portion nicht günstiger als große Portion: {base}")
            for item in items:
                if not isinstance(item.get("name"),str) or not item["name"].strip():
                    raise ValueError(f"{r['id']} {day}: Hauptgericht ohne Namen")
                choices=item.get("included_choices") or []
                if choices and (not isinstance(choices,list) or not all(isinstance(x,str) and x.strip() for x in choices)):
                    raise ValueError(f"{r['id']} {day}: fehlerhafte inkludierte Optionen")
                if item.get("included_soup") and "suppe" not in " ".join(choices).lower():
                    raise ValueError(f"{r['id']} {day}: benannte Suppe ohne ausgewiesene Menüoption")
                # Kompatibilitätsregel für frühere Daten und neue Restaurant-Parser
                desc=(item.get("description") or "").lower()
                if ("mit suppe oder salat" in desc or "suppe oder kleinem salat" in desc):
                    if not choices and r["id"] not in ("glashaus","baschly"):
                        raise ValueError(f"{r['id']} {day}: Inklusivleistung nicht strukturiert erfasst")

def drop_invalid_restaurants(data,before,operations,previous,problems):
    """Schlussprüfung je Lokal: Eine unstimmige Karte setzt nur dieses Lokal zurück, nie den ganzen Import."""
    for index,row in enumerate(data["restaurants"]):
        try:
            validate_meal_components({"restaurants":[row]})
            continue
        except Exception as exc:
            desc=f"{type(exc).__name__}: {str(exc)[:220]}"
        ident=row["id"]
        old=next(r for r in before["restaurants"] if r["id"]==ident)
        try:
            validate_meal_components({"restaurants":[old]})
        except Exception:   # auch der alte Stand ist unstimmig: lieber leer als falsch
            old={**old,"days":{day:[] for day in old.get("days",{})},"status":"empty","validFrom":None,"validUntil":None}
        data["restaurants"][index]=old
        for position,entry in enumerate(data["sources"]):
            if entry["id"]==ident:
                data["sources"][position]={**entry,**{k:old.get(k) for k in ("status","validFrom","validUntil")}}
        meta=previous.get(ident,{})
        operations[ident]={"state":"error","error":desc,"last_success":meta.get("last_success"),
                           "consecutive_failures":meta.get("consecutive_failures",0)+1,
                           **{k:meta[k] for k in ("content_sha256","shown_week","parser_version") if meta.get(k)}}
        problems.append(f"{ident}: {desc}")
        logging.warning("%s",problems[-1])

def preserve_verified_prices(previous_days, new_days):
    """Never replace an independently documented same-day price with null.
    Both the dish name and ISO date must match exactly; no general price guesses.
    """
    for day,items in new_days.items():
        known={r.get("name","").strip().casefold():r for r in previous_days.get(day,[])}
        for item in items:
            if item.get("price") is not None:
                continue
            old=known.get(item.get("name","").strip().casefold())
            if not old or old.get("price") is None or not old.get("price_source"):
                continue
            item["price"]=old["price"]
            item["price_source"]=old["price_source"]
            item["description"]=(item.get("description") or "").replace(
                "Preis nicht bestätigt","Preis anhand belegter Quelle bestätigt")
    return new_days


def quality_warnings(data, today):
    """Independent checks: no silent missing prices or silently empty weekdays."""
    warnings=[]
    for r in data.get("restaurants",[]):
        ident=r["id"]
        if ident=="omakueche":
            continue
        for day,items in r.get("days",{}).items():
            if day>today.isoformat():
                continue
            if not items and ident not in ("losteria",):
                warnings.append(f"{ident} {day}: kein Menü vorhanden")
            for item in items:
                cat=(item.get("category") or "").casefold()
                if item.get("price") is None and cat not in ("tagessuppe","hinweis"):  # Hinweis: kein Gericht
                    warnings.append(f"{ident} {day}: Preis fehlt: {item.get('name','')[:80]}")
                if ident=="topfdeckel" and cat in ("hauptgericht","suppe"):
                    if item.get("price_small") is None or item.get("price_large") is None:
                        warnings.append(f"{ident} {day}: kleine/große Portion nicht vollständig")
                if ident=="gruenehuette" and "suppe" in cat and item.get("price") not in (2.0,):
                    warnings.append(f"{ident} {day}: Suppen-Aufpreis nicht 2,00 EUR")
                if ident=="mensa" and cat=="global & grill" and item.get("included_soup"):
                    warnings.append(f"{ident} {day}: Global & Grill darf keine inkludierte Suppe enthalten")
    return warnings


def reset_week(data,monday):
    if data.get("weekStart")==monday.isoformat():return
    data["weekStart"]=monday.isoformat()
    data["weekEnd"]=(monday+timedelta(days=4)).isoformat()
    for r in data["restaurants"]:
        r["days"]=blank_days(monday)
        if r["id"] not in ("losteria","omakueche"):
            r["status"]="empty";r["validFrom"]=r["validUntil"]=None
    for s in data["sources"]:
        if s["id"] not in ("losteria","omakueche"):
            s["status"]="empty";s["validFrom"]=s["validUntil"]=None

def target_week_monday(today):
    """Show and import the coming week as soon as the weekend starts."""
    if today.weekday() >= 5:
        return today + timedelta(days=7-today.weekday())
    return today-timedelta(days=today.weekday())

def run(today):
    now=datetime.now(TZ).isoformat(timespec="seconds")
    monday=target_week_monday(today)
    data=load_data()
    state=load_status()
    old_week=data.get("weekStart")
    reset_week(data,monday)
    before=json.loads(json.dumps(data))   # Rückfallstand je Lokal für die Schlussprüfung
    problems=[]
    operations={}
    previous=state.get("sources",{})
    # These sources run in the dedicated HTML/PDF/vision stage after this importer.
    # Carry their previous hashes/verified run stamps forward for cost control.
    for new_id in ("karmafood", "finn"):
        operations[new_id]=previous.get(new_id, {"state":"not_published", "last_success":None})
    apply_result(data,"omakueche",buffet_days(monday),"recurring")
    apply_campus_prices(restaurant(data,"campus").get("days",{}))
    operations["omakueche"]={"state":"recurring","last_success":now,"consecutive_failures":0,
                             "note":"Erwachsenen-Buffet lt. bereitgestelltem Preisaushang (kein täglich wechselnder Onlineplan)"}
    for ident in ("mensa","glashaus","campus","baschly","losteria","topfdeckel","gruenehuette","lia"):
        frist_ende()
        meta=previous.get(ident,{})
        prev_success=meta.get("last_success")
        should_check=True
        prefetched_raw=None
        observed_digest=meta.get('content_sha256')
        # Bereits geprüft veröffentlichte Wochenkarte: kein erneuter Abruf.
        if (ident in ("mensa","glashaus","campus","gruenehuette","lia","topfdeckel")
                and week_published(data,ident,monday) and (ident!="lia" or meta.get("parser_version")==4)):
            operations[ident]={**meta,"state":"cached","last_success":prev_success,
                               "consecutive_failures":meta.get("consecutive_failures",0),
                               "note":"Wochenkarte bereits geprüft veröffentlicht; kein erneuter Abruf"}
            operations[ident].pop("error",None)
            continue
        # Topf's interactive tabs are a weekday-only daily menu. The browser
        # importer below handles its next published weekly plan separately.
        if ident=="topfdeckel" and today.weekday()>=5:
            should_check=False
        elif ident in ("campus","baschly") and data.get("weekStart")==monday.isoformat() and sum(len(v) for v in restaurant(data,ident).get("days",{}).values())>0 and meta.get("content_sha256"):
            # Nur eine günstige Inhaltsprüfung; unveränderte Menüs nicht erneut parsen.
            try:
                with frist(LOKAL_SEKUNDEN):
                    if ident=="campus":
                        prefetched_raw=safe_get(URLS["campus"])
                        observed_digest=menu_fingerprint(prefetched_raw)
                    else:
                        prefetched_raw=(safe_get(URLS["baschly_veg"]),safe_get(URLS["baschly_meat"]))
                        observed_digest=hashlib.sha256((menu_fingerprint(prefetched_raw[0])+menu_fingerprint(prefetched_raw[1])).encode()).hexdigest()
                should_check=observed_digest!=meta["content_sha256"]
                # 15.12.2026: Ein verbesserter Leser (PR #157: Allergene in der Gerichtzeile) kam bei unveränderter
                # Karte nie zum Zug – Montag blieb "… Allergene: Glutenfrei, Laktosefrei" im Namen, das Donnerstags-
                # Fleischgericht fehlte die ganze Woche. Neue Leserfassung: unveränderte Karte einmal neu lesen.
                if ident=="baschly" and meta.get("parser_version")!=BASCHLY_PARSER_VERSION:
                    should_check=True
            except Exception as exc:
                problems.append(f"{ident}: Änderungsprüfung fehlgeschlagen: {str(exc)[:145]}")
                should_check=False
        elif ident in ("mensa","glashaus","gruenehuette","lia") and weekly_cache_valid(data,ident,monday) and prev_success and prev_success[:10]>=monday.isoformat() and (ident!="lia" or meta.get("parser_version")==4):
            if ident=="mensa":
                should_check=False
            else:
                try:
                    with frist(LOKAL_SEKUNDEN):
                        prefetched_raw=get_lia() if ident=="lia" else safe_get(URLS[ident])
                        observed_digest=menu_fingerprint(prefetched_raw)
                    should_check=(observed_digest!=meta.get("content_sha256"))
                except Exception as exc:
                    problems.append(f"{ident}: Änderungsprüfung fehlgeschlagen: {str(exc)[:145]}")
                    should_check=False
        elif ident=="losteria" and restaurant(data,ident).get("seasonal") and prev_success:
            # Saisonkarte vorhanden, Status beim Wochenwechsel verloren (22.12.2026): ohne neuen Abruf wiederherstellen.
            restaurant(data,ident)["status"]=source(data,ident)["status"]="seasonal"
            should_check=losteria_due(prev_success,today)
        if not should_check:
            operations[ident]={"state":"cached","last_success":prev_success,
                               "consecutive_failures":meta.get("consecutive_failures",0),
                               "parser_version":meta.get("parser_version"),
                               "content_sha256":observed_digest}
            if ident=="baschly":  # unveränderte Karte derselben Woche: Woche der Anzeige festhalten
                operations[ident]["shown_week"]=meta.get("shown_week") or monday.isoformat()
            continue
        try:
            frist_start(LOKAL_SEKUNDEN)   # Ende: hier unten, bei einem Fehler oder beim nächsten Lokal
            if ident=="mensa":
                # Stale WordPress-PDFs können trotz HTTP 200 geliefert werden:
                # Direktlink, Cache-Busting und offizielle Homepage-Links probieren.
                candidates=[URLS["mensa"], URLS["mensa"]+"?week="+monday.isoformat()]
                try:
                    homepage=safe_get("https://www.wumensa.at/")
                    soup=BeautifulSoup(homepage,"html.parser")
                    for a in soup.find_all("a",href=True):
                        href=a.get("href","")
                        if "menuplan-deutsch" in href or href.lower().endswith(".pdf"):
                            candidates.append(urljoin("https://www.wumensa.at/",href))
                except Exception as discovery_error:
                    logging.info("Mensa PDF-Link-Discovery nicht verfügbar: %s",discovery_error)
                errors=[]
                parsed=None
                for candidate in list(dict.fromkeys(candidates))[:8]:
                    try:
                        raw=safe_get(candidate,12_000_000)
                        audit=state.get("mensa_luna_audit",{})
                        kept=restaurant(data,"mensa").get("days",{})
                        kept_hash=hashlib.sha256(json.dumps(kept,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
                        if (audit.get("state") in ("ok","cached") and audit.get("week_start")==monday.isoformat()
                            and audit.get("source_sha256")==hashlib.sha256(raw).hexdigest()
                            and audit.get("published_days_sha256")==kept_hash):
                            parsed=(kept,(monday,monday+timedelta(days=4)))
                            break
                        # Die vollständige, KI-geprüfte Karte dieser Woche nie durch die
                        # reduzierte Kernauswertung ersetzen, nur weil das PDF sich geändert
                        # hat: Über ein geändertes PDF entscheidet der KI-Schritt danach,
                        # der erst nach bestandener Prüfung austauscht (16.11.2026: 63 -> 20 Gerichte).
                        if (audit.get("week_start")==monday.isoformat() and audit.get("published_days_sha256")==kept_hash
                            and all(kept.get((monday+timedelta(days=i)).isoformat()) for i in range(5))):
                            parsed=(kept,(monday,monday+timedelta(days=4)))
                            break
                        parsed=parse_mensa(raw,monday)
                        break
                    except (ValueError,RuntimeError,requests.RequestException) as exc:
                        errors.append(str(exc)[:130])
                if parsed is None:
                    raise ValueError("Mensa: aktuelle PDF-Woche nicht verifizierbar: "+" | ".join(errors[:3]))
                days,validity=parsed
                if data.get("weekStart")==monday.isoformat():
                    compare_verified_week(restaurant(data,"mensa").get("days",{}),days)
                apply_result(data,"mensa",days,"verified",validity)
            elif ident=="glashaus":
                days,validity=parse_glashaus(prefetched_raw if prefetched_raw is not None else safe_get(URLS["glashaus"]),monday)
                preserve_verified_prices(restaurant(data,"glashaus").get("days",{}),days)
                apply_result(data,"glashaus",days,"verified",validity)
            elif ident=="campus":
                raw=prefetched_raw if prefetched_raw is not None else safe_get(URLS["campus"])
                days,validity=parse_campus(raw,monday)
                candidate_quality_gate(ident,restaurant(data,ident).get("days",{}),days)
                preserve_verified_prices(restaurant(data,"campus").get("days",{}),days)
                apply_campus_prices(days)
                apply_result(data,"campus",days,"verified",validity)
                observed_digest=menu_fingerprint(raw)
            elif ident=="baschly":
                raws=prefetched_raw if isinstance(prefetched_raw,tuple) else (safe_get(URLS["baschly_veg"]),safe_get(URLS["baschly_meat"]))
                observed_digest=hashlib.sha256((menu_fingerprint(raws[0])+menu_fingerprint(raws[1])).encode()).hexdigest()
                pause=baschly_pause(raws[0],monday,today)
                if pause:
                    # Schon gelesene Gerichte dieser Woche bleiben; der Vergleichsstand der letzten echten Karte auch.
                    kept=restaurant(data,"baschly").get("days",{})
                    apply_result(data,"baschly",{d:kept.get(d) or items for d,items in pause.items()},"undated")
                    operations[ident]={"state":"ok","last_success":now,"consecutive_failures":0,
                                       "parser_version":BASCHLY_PARSER_VERSION,"note":"Baschly meldet eine Pause",
                                       **{key:meta[key] for key in ("content_sha256","shown_week") if meta.get(key)}}
                    continue
                if undated_card_is_stale(meta,observed_digest,monday):
                    raise ValueError("Baschly: Karte seit der Vorwoche unverändert; kein gültiger Wochenplan")
                veg=parse_baschly(raws[0],monday)
                meat=parse_baschly(raws[1],monday,True)
                # Derselbe Tageshinweis (z. B. "Inventur") steht auf beiden Seiten: nur einmal zeigen.
                days={d:veg[d]+[x for x in meat[d] if not (x["category"]=="Hinweis" and
                       x["name"] in [y["name"] for y in veg[d]])] for d in veg}
                candidate_quality_gate(ident,restaurant(data,ident).get("days",{}),days)
                preserve_verified_prices(restaurant(data,"baschly").get("days",{}),days)
                apply_result(data,"baschly",days,"undated")
            elif ident=="topfdeckel":
                # Wochenüberschrift allein belegt nicht, welcher Tab aktiv ist.
                # Nur die mit einem eigenen Tagesdatum versehene Tageskarte publizieren.
                # Frühere Tage derselben Woche bleiben erhalten, werden aber nie
                # aus einem möglicherweise auf Freitag stehenden Tab überschrieben.
                daily_items=parse_topfdeckel(safe_get(URLS["topfdeckel"]),today,monday)
                restaurant(data,ident)["days"][today.isoformat()]=daily_items
                restaurant(data,ident)["status"]=source(data,ident)["status"]="daily"
            elif ident=="gruenehuette":
                days,validity=parse_gruenehuette(prefetched_raw if prefetched_raw is not None else safe_get(URLS["gruenehuette"]),monday)
                candidate_quality_gate(ident,restaurant(data,ident).get("days",{}),days)
                preserve_verified_prices(restaurant(data,ident).get("days",{}),days)
                apply_result(data,ident,days,"verified",validity)
                observed_digest=menu_fingerprint(prefetched_raw if prefetched_raw is not None else safe_get(URLS[ident]))
            elif ident=="lia":
                days,validity=parse_lia_week(prefetched_raw if prefetched_raw is not None else get_lia(),monday)
                preserve_verified_prices(restaurant(data,ident).get("days",{}),days)
                apply_result(data,ident,days,"verified",validity)
            else:
                items=parse_losteria(safe_get(URLS["losteria"]))
                restaurant(data,"losteria")["seasonal"]=items
                if not items:
                    # Das Lokal zeigt selbst keine Karte: alte nicht weiter zeigen, bis zur neuen jeden Lauf nachsehen.
                    restaurant(data,ident)["status"]=source(data,ident)["status"]="not_published"
                    operations[ident]={"state":"not_published","last_success":prev_success,"consecutive_failures":0,
                                       "note":"L'Osteria: neue Saisonkarte angekündigt, noch nicht veröffentlicht"}
                    continue
                restaurant(data,"losteria")["status"]="seasonal"
                source(data,"losteria")["status"]="seasonal"
            operations[ident]={"state":"ok","last_success":now,"consecutive_failures":0,
                               "parser_version":4 if ident=="lia" else BASCHLY_PARSER_VERSION if ident=="baschly" else meta.get("parser_version"),
                               "content_sha256":observed_digest}
            if ident=="baschly":
                operations[ident]["shown_week"]=monday.isoformat()
            frist_ende()
        except Exception as exc:
            frist_ende()
            desc=f"{type(exc).__name__}: {str(exc)[:220]}"
            # Noch nicht veröffentlichte Pläne sind kein technischer Ausfall.
            if ident in ("topfdeckel","gruenehuette","lia","baschly","campus","glashaus") and isinstance(exc,ValueError) and any(
                fragment in str(exc).lower() for fragment in (
                  "kein datierter plan für heute","kein datierter plan", "nicht von aktueller woche",
                  "veraltete datumsangabe", "tag nicht veröffentlicht",
                  "kein gültiger wochenplan", "datumsüberschrift fehlt")):
                operations[ident]={"state":"not_published","last_success":prev_success,
                                   "consecutive_failures":0,"note":str(exc)[:170]}
                if ident=="baschly":  # Vergleichsstand der Vorwoche weiterführen
                    operations[ident].update({key:meta[key] for key in ("content_sha256","shown_week") if key in meta})
                restaurant(data,ident)["status"]=source(data,ident)["status"]="not_published"
                continue
            failures=meta.get("consecutive_failures",0)+1
            operations[ident]={"state":"error","error":desc,"last_success":prev_success,
                               "consecutive_failures":failures,
                               "content_sha256":meta.get("content_sha256")}
            if meta.get("shown_week"):
                operations[ident]["shown_week"]=meta["shown_week"]
            problems.append(f"{ident}: {desc}")
            # Nie alten Wochenplan als neuen Plan ausgeben. Gültige Daten derselben Woche erhalten.
            r=restaurant(data,ident)
            if ident not in ("losteria","omakueche") and sum(len(v) for v in r.get("days",{}).values())==0:
                r["status"]="empty";source(data,ident)["status"]="empty"
            logging.warning("%s",problems[-1])
    frist_ende()
    drop_invalid_restaurants(data,before,operations,previous,problems)
    data["checkedAt"]=now
    status={
        "checked_at":now,
        "week_start":monday.isoformat(),
        "week_end":(monday+timedelta(days=4)).isoformat(),
        "health":"healthy" if not problems else ("failed" if len(problems)==8 else "degraded"),
        "sources":operations,
        "problems":problems,
        "schedule_url":"update-policy.json",
        "format_version":1,
    }
    # The repair agent writes its own check history after the parser run.
    # Preserve it across the next morning's status refresh (and manual runs),
    # otherwise per-day API rate limiting would be lost.
    if isinstance(state.get("ai_repair"),dict):
        status["ai_repair"]=state["ai_repair"]
    if isinstance(state.get("topf_luna_audit"),dict):
        status["topf_luna_audit"]=state["topf_luna_audit"]
    if isinstance(state.get("mensa_luna_audit"),dict):
        status["mensa_luna_audit"]=state["mensa_luna_audit"]
    # Zeitpunkt des letzten gescheiterten Topf-Browserabrufs für den Wiederholtakt.
    if isinstance(state.get("topf_browser_attempt"),dict):
        status["topf_browser_attempt"]=state["topf_browser_attempt"]
    # Hauptgerichte der zuletzt veröffentlichten Topf-Woche (Schutz vor der Vorwochen-Karte mit neuem Datum).
    if isinstance(state.get("topf_week_mains"),dict):
        status["topf_week_mains"]=state["topf_week_mains"]
    validate_meal_components(data)
    warnings=quality_warnings(data,today)
    status["quality_warnings"]=warnings
    status["quality_warning_count"]=len(warnings)
    if warnings and status["health"]=="healthy":
        status["health"]="degraded"
    JSON_PATH.parent.mkdir(parents=True,exist_ok=True)
    JSON_PATH.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    DATA_PATH.write_text("window.CAMPUS_LUNCH_DATA = "+json.dumps(data,ensure_ascii=False,separators=(",",":"))+";\n",encoding="utf-8")
    STATUS_PATH.write_text(json.dumps(status,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"week":monday.isoformat(),"health":status["health"],
                      "operations":{k:v["state"] for k,v in operations.items()},
                      "problems":problems},ensure_ascii=False))
    return 2 if status["health"]=="failed" else 0

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--date",help="Europe/Vienna YYYY-MM-DD")
    parser.add_argument("--smoke-test",action="store_true",help="Statische Parser/Schema-Checks ohne Internet")
    args=parser.parse_args()
    if args.smoke_test:
        assert period("02.11.2026 - 06.11.2026")== (date(2026,11,2),date(2026,11,6))
        assert period("02. Nov. 2026 - 06. Nov. 2026")== (date(2026,11,2),date(2026,11,6))
        assert period("13.07.2026 - 17.07.2026") != (date(2026,11,2),date(2026,11,6))
        d=load_data()
        assert len(d["restaurants"])==11 and len(d["sources"])==11
        assert {x["id"] for x in d["restaurants"]}=={"mensa","campus","glashaus","baschly","losteria","omakueche","topfdeckel","gruenehuette","lia","karmafood","finn"}
        assert all(x.get("days") for x in d["restaurants"])
        print("Smoke tests OK")
        return 0
    today=date.fromisoformat(args.date) if args.date else datetime.now(TZ).date()
    return run(today)

if __name__=="__main__":
    sys.exit(main())
