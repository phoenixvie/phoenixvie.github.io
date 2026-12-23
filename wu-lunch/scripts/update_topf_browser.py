#!/usr/bin/env python3
"""Use a real browser to retrieve all five dated Topf & Deckel weekly tabs.

This is a source acquisition layer, not AI. The legacy parser cannot see hidden
tabs because requests fetches only the default HTML. Do not invent missing days.
"""
from __future__ import annotations
import hashlib
import importlib.util
from collections import Counter
import os
import json
import re
import sys
from datetime import date,datetime,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from source_archive import capture
from robots_check import USER_AGENT, ensure_allowed
from abruf_schutz import browser_optionen
from update_menus import ROOT, target_week_monday, topf_starters, topf_main_items, topf_desserts, topf_combo_items, html_lines, quality_warnings, validate_meal_components, tidy

URL="https://topfdeckel.at/wochenmenu"
DAY_NAMES=("Montag","Dienstag","Mittwoch","Donnerstag","Freitag")
MONTHS={"jänner":1,"januar":1,"februar":2,"märz":3,"april":4,"mai":5,"juni":6,
        "juli":7,"august":8,"september":9,"oktober":10,"november":11,"dezember":12}
DATA=ROOT/"data"/"menus.json"
FRONTEND=ROOT/"data.js"
STATUS=ROOT/"status.json"

CLOSED_DAY=re.compile(r"\b(geschlossen|feiertag|betriebsurlaub|ruhetag)\b",re.I)


MENU_HEADINGS={"starters","vorspeisen","suppen & vorspeisen","main dish","hauptspeisen","hauptgerichte"}


def closed_tab(lines):
    """Geschlossener Tag: Hinweis auf Feiertag/Schließung und kein Menübereich im Reiter.

    7.12.2026: Der Dienstag-Reiter (Feiertag 8.12.) zeigte nur „Dieser Tag ist ein Feiertag — an
    diesem Tag geschlossen.“ – ohne Vorspeisen und Hauptspeisen. Die Vorspeisen wurden aber vor der
    Feiertagsprüfung gelesen; ihr Fehlen brach den Abruf der ganzen Woche ab (18 Fehlversuche), und
    online stand nur die Tageskarte vom Montag. Erst prüfen, ob der Tag geschlossen ist, dann lesen.
    """
    if any(tidy(line).casefold() in MENU_HEADINGS for line in lines):
        return False
    return bool(CLOSED_DAY.search(" ".join(lines)))


class LastWeekMenu(ValueError):
    """Die Seite trägt schon das neue Wochendatum, zeigt aber noch die Gerichte der Vorwoche."""


def main_dishes(days):
    return sorted({re.sub(r"\W+"," ",x["name"].casefold()).strip()
                   for items in days.values() for x in items if x.get("category")=="Hauptgericht"})


def previous_mains(monday,status,restaurant):
    """Hauptgerichte der Vorwoche: aus dem Status, sonst aus den noch gespeicherten Tagen."""
    last=(monday-timedelta(days=7)).isoformat()
    stored=status.get("topf_week_mains") or {}
    if stored.get("week")==last and stored.get("mains"):
        return set(stored["mains"])
    if restaurant.get("validFrom")==last:
        return set(main_dishes(restaurant.get("days") or {}))
    return set()


def reject_last_week(monday,days,previous):
    """30.11.2026: Am Sonntag stand auf der Seite schon „30. November – 4. Dezember“,
    darunter aber unverändert die Gerichte der Vorwoche. Sie wurden als neue Woche
    übernommen und die ganze Woche falsch angezeigt. Stimmen die Hauptgerichte fast
    vollständig mit der Vorwoche überein, gilt die Karte als noch nicht veröffentlicht."""
    current=set(main_dishes(days))
    if previous and current and len(current&previous)>=0.8*len(current):
        raise LastWeekMenu(f"Topf-Browser: Seite zeigt die Woche ab {monday.isoformat()}, "
                           "aber noch die Gerichte der Vorwoche – noch nicht veröffentlicht")

def verify_week(text,monday):
    m=re.search(r"(\d{1,2})\.\s*(Jänner|Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\s*[–-]\s*(\d{1,2})\.\s*(Jänner|Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\s*(\d{4})",text,re.I)
    if not m:raise ValueError("Topf-Browser: sichtbares Wochendatum fehlt")
    month,end_month=MONTHS[m.group(2).casefold()],MONTHS[m.group(4).casefold()]
    # "28. Dezember – 1. Jänner 2027": Die Jahreszahl gehört zum Enddatum.
    start=date(int(m.group(5))-(1 if month>end_month else 0),month,int(m.group(1)))
    end=date(int(m.group(5)),MONTHS[m.group(4).casefold()],int(m.group(3)))
    # Das Startdatum belegt die Woche; ein vertipptes Enddatum sperrt die Karte nicht.
    if start!=monday:
        raise ValueError(f"Topf-Browser: Wochenquelle {start} bis {end} ist nicht aktuelle Woche {monday}")

TAB_CLASSES_JS = """names => names.map(name => {
  const button = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === name);
  return button ? button.className : null;
})"""


def active_tab(classes):
    """Welcher Tages-Reiter ist gerade ausgewählt?

    Die Seite kennzeichnet den aktiven Reiter nur über sein Aussehen: Genau einer
    der fünf Knöpfe trägt andere Klassen als die übrigen vier. Ist das Bild nicht
    eindeutig (Seite umgebaut), gibt es keine Antwort – dann wird nichts übernommen.
    """
    if len(classes) != len(DAY_NAMES) or any(not isinstance(value, str) for value in classes):
        return None
    counts = Counter(classes)
    if sorted(counts.values()) != [1, len(DAY_NAMES) - 1]:
        return None
    return DAY_NAMES[next(i for i, value in enumerate(classes) if counts[value] == 1)]


def open_tab(page, day, button):
    """Reiter anklicken und erst weitermachen, wenn er wirklich aktiv ist.

    17.11.2026: Der erste Klick ging verloren, weil die Seite noch nicht bereit
    war. Der "Montag" enthielt dadurch unbemerkt die Gerichte des voreingestellten
    heutigen Tages. Jetzt wird der Klick wiederholt und der aktive Reiter geprüft;
    bleibt er falsch, bricht der Abruf ab, statt falsche Tage zu veröffentlichen.
    """
    for attempt in range(8):
        button.click(timeout=5000)
        page.wait_for_timeout(350 + 250 * attempt)
        if active_tab(page.evaluate(TAB_CLASSES_JS, list(DAY_NAMES))) == day:
            return
    raise ValueError(f"Topf-Browser: {day}: Tages-Tab wurde nach dem Klick nicht aktiv")


def start_browser(chromium):
    """Browser mit eingeschalteter Sandbox (fremde Seite!). Umgebung und Sperren kommen aus abruf_schutz.py."""
    try:
        return chromium.launch(headless=True,chromium_sandbox=True,**browser_optionen())
    except Exception as exc:
        # Manche Rechner erlauben die Sandbox nicht: Dann lieber wie bisher lesen als gar nicht, aber sichtbar.
        print(f"::warning::Topf-Browser ohne Sandbox gestartet ({type(exc).__name__})",flush=True)
        return chromium.launch(headless=True,**browser_optionen())


def collect_week(monday, *, with_snapshots=False):
    # Erst hier laden: Der Browser-Treiber wird nur im Import-Lauf installiert;
    # die reinen Prüf-Funktionen dieses Moduls sollen auch ohne ihn testbar sein.
    from playwright.sync_api import sync_playwright
    days={}
    hashes={}
    snapshots={}
    with sync_playwright() as p:
        ensure_allowed(URL)   # robots.txt beachten, bevor der Browser startet
        browser=start_browser(p.chromium)
        try:
            # Offene Kennung statt der Standard-Kennung des Headless-Browsers; keine vorgetäuschte Browser-Kennung.
            page=browser.new_page(locale="de-AT",viewport={"width":1360,"height":900},user_agent=USER_AGENT)
            page.goto(URL,wait_until="domcontentloaded",timeout=60000)
            page.wait_for_timeout(1200)
            verify_week(page.locator("main").inner_text(),monday)
            for index,day in enumerate(DAY_NAMES):
                buttons=page.locator("button").filter(has_text=re.compile(r"^\s*"+day+r"\s*$",re.I))
                if buttons.count()!=1:
                    raise ValueError(f"Topf-Browser: {day}: erwartet genau einen sichtbaren Button, gefunden {buttons.count()}")
                button=buttons.first
                if not button.is_visible():
                    raise ValueError(f"Topf-Browser: {day}: Tages-Tab nicht sichtbar")
                open_tab(page,day,button)
                html=page.locator("main").inner_html()
                capture(URL,page.content().encode('utf-8'),'topfdeckel',context=day)
                capture(URL,page.screenshot(full_page=True),'topfdeckel',kind='png',context=day)
                lines=html_lines(html.encode("utf-8"))
                verify_week(" ".join(lines),monday)
                day_key=(monday+timedelta(days=index)).isoformat()
                if closed_tab(lines):
                    # Geschlossener Tag (Feiertag): bleibt leer, sperrt aber nicht die Woche.
                    days[day_key]=[]
                    hashes[day_key]=hashlib.sha256(html.encode("utf-8")).hexdigest()
                    snapshots[day_key]=html
                    print(f"{day}: geschlossen",flush=True)
                    continue
                starters=topf_starters(lines)
                mains=topf_main_items(lines)
                desserts=topf_desserts(lines)
                # Pflicht sind zwei Hauptgerichte; Suppe und Nachspeise dürfen an einem Tag fehlen.
                if len(mains)<2:
                    raise ValueError(f"Topf-Browser: {day}: Suppen/Salate/Nachspeisen/Hauptgerichte fehlen")
                items=starters+mains+desserts+topf_combo_items()
                for x in starters+mains:
                    if x.get("category")=="Special":
                        continue  # ein Special hat einen eigenen Preis statt kleiner/großer Portion
                    if x.get("price_small") is None or x.get("price_large") is None:
                        raise ValueError(f"Topf-Browser: {day}: Portionspreis fehlt")
                    if not x["price_small"]<x["price_large"]:
                        raise ValueError(f"Topf-Browser: {day}: Portionenpreise widersprüchlich")
                digest=hashlib.sha256(html.encode("utf-8")).hexdigest()
                hashes[day_key]=digest
                snapshots[day_key]=html
                for item in items:
                    item["source_url"]=URL
                    item["source_day"]=day_key
                    item["source_sha256"]=digest
                days[day_key]=items
                print(f"{day}: {len(starters)} Vorspeise(n), {len(mains)} Hauptgerichte, {len(items)} gesamt",flush=True)
            # Guard against 5 buttons selecting one identical default panel.
            fingerprints=[tuple(x["name"] for x in v if x["category"]=="Hauptgericht") for v in days.values() if v]
            if len(fingerprints)<3:
                raise ValueError("Topf-Browser: weniger als drei Tage mit Gerichten")
            if len(set(fingerprints))<len(fingerprints)-1:
                raise ValueError("Topf-Browser: Tab-Wechsel nicht glaubwürdig, Gerichte mehrfach identisch")
        finally:
            browser.close()
    return (days,hashes,snapshots) if with_snapshots else (days,hashes)

def _content(items):
    """Inhalt eines Tages ohne die Seiten-Prüfsumme: Gerichte, Preise, Kategorien."""
    return json.dumps([{k:v for k,v in item.items() if k!="source_sha256"} for item in items or []],
                      sort_keys=True,ensure_ascii=False)


def merge_week(monday,today,restaurant,old_hashes,days,hashes):
    """Neu gelesene Woche mit der schon geprüften zusammenführen (tägliche Auffrischung, 14.12.2026).

    Topf & Deckel tauschte am 14.12.2026 das Mittwochsgericht (Käsespätzle statt Hamshuka); die
    geprüfte Woche wurde bisher nicht neu geladen. Jetzt gilt: Vergangene Tage bleiben, wie sie
    sind; ein Tag mit unverändertem Inhalt behält Einträge und Prüfsumme (so bleibt auch der
    Fingerabdruck der KI-Kontrolllesung gleich – keine neue Anfrage); nur geänderte Tage werden
    übernommen. War die Woche noch nicht browsergeprüft, gilt die neue Lesung ganz (wie bisher).
    Rückgabe: (Tage, Prüfsummen, Liste der geänderten Tage, war_schon_geprüft).
    """
    known=(restaurant.get("validFrom")==monday.isoformat() and bool(restaurant.get("browser_verified_at"))
           and all(day in (restaurant.get("days") or {}) for day in days))
    if not known:
        return days,hashes,sorted(days),False
    old_days=restaurant.get("days") or {}
    merged,merged_hashes,changed={},{},[]
    for day,items in days.items():
        old=old_days.get(day)
        if day<today.isoformat() or _content(old)==_content(items):
            merged[day]=old
            merged_hashes[day]=(old_hashes or {}).get(day) or hashes[day]
            continue
        merged[day]=items
        merged_hashes[day]=hashes[day]
        changed.append(day)
    return merged,merged_hashes,changed,True


def ai_waiting():
    """Ausnahme "Antwort liegt noch im Claude-Stapel" (gemeinsamer Zugang claude_ai.py)."""
    sys.path.insert(0,str(ROOT/"scripts"))
    from claude_ai import StapelOffen
    return StapelOffen

def audit_with_luna(monday, days, hashes, snapshots, prior, key):
    """Check all five actual browser tabs with a second AI reader, not static initial HTML.

    AI is a second reader: uncertain/missing menu rows are logged for
    investigation; it cannot silently overwrite proven browser tab prices.
    """
    digest=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
    spec=importlib.util.spec_from_file_location("topf_luna",ROOT/"ai-pilot"/"ai_direct.py")
    ai=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ai)
    # Kontrolllesung echter Karten: starkes Modell (ai-models.json); nur bei geänderten Tabs.
    model=ai.claude_ai.HARD
    if prior.get("fingerprint")==digest and prior.get("model")==model:
        return prior
    if not key:
        return {"state":"skipped_no_key","fingerprint":digest,
                "note":"ANTHROPIC_API_KEY fehlt (Secret für die Claude API)"}
    content=[{"type":"text","text":(
        "Prüfe diese fünf browsergerenderten Tages-Tabs. Erfasse ALLE Suppen, "
        "Hauptgerichte, klein/groß-Preise und Menükombinationen. "
        "Die Tabdaten sind bereits auf die Woche verifiziert. "
        f"Quelle für jedes Item: {URL}. Keine kostenlosen Suppen erfinden. "
        f"Kalenderwoche: {monday.isoformat()} bis {(monday+timedelta(days=4)).isoformat()}. "
        "Melde Unklarheiten in warnings, nicht als erfundenen Inhalt.")}]
    for day,html in sorted(snapshots.items()):
        content.append({"type":"text","text":f"DATUM {day} (sichtbarer Browser-Tab):\\n{html[:45000]}"})
    # Eingabe-Identität = Inhalt der fünf Tabs (wie bisher der Fingerabdruck), nicht der wechselnde HTML-Rahmen.
    with ai.claude_ai.kontext(schritt="topf_browser",lokal="topfdeckel",identitaet=f"topf|{digest}|{model}"):
        result,usage=ai.call_model(key,model,[{"role":"user","content":content}])
    issues=ai.validate(result,[{"url":URL,"fetched":True}],monday,"topfdeckel")
    parser_names={day:{re.sub(r"\\W+"," ",x["name"].casefold()).strip() for x in items}
                  for day,items in days.items()}
    ai_names={day:set() for day in days}
    for item in result.get("items",[]):
        if item.get("date") in ai_names:
            ai_names[item["date"]].add(re.sub(r"\\W+"," ",item.get("name","").casefold()).strip())
    missing={}
    for day in days:
        if ai_names[day]:
            absent=[n for n in ai_names[day] if n not in parser_names[day]]
            if absent:
                missing[day]=absent[:5]
    return {"state":"review_needed" if issues or missing or result.get("warnings") else "ok",
            "model":model,"fingerprint":digest,
            "checked_at":datetime.now(ZoneInfo("Europe/Vienna")).isoformat(timespec="seconds"),
            "validation_issues":issues[:5],"ai_only_examples":missing,
            "warnings":(result.get("warnings") or [])[:5],"usage":usage}


def main():
    today=datetime.now(ZoneInfo("Europe/Vienna")).date()
    monday=target_week_monday(today)
    days,hashes,snapshots=collect_week(monday,with_snapshots=True)
    data=json.loads(DATA.read_text(encoding="utf-8"))
    if data.get("weekStart")!=monday.isoformat():
        raise ValueError("Topf-Browser: Datenbank-Woche stimmt nicht überein")
    r=next(x for x in data["restaurants"] if x["id"]=="topfdeckel")
    status=json.loads(STATUS.read_text(encoding="utf-8"))
    reject_last_week(monday,days,previous_mains(monday,status,r))
    old_hashes=((status.get("sources") or {}).get("topfdeckel") or {}).get("day_sha256") or {}
    days,hashes,changed,refresh=merge_week(monday,today,r,old_hashes,days,hashes)
    if refresh:
        print("Topf-Auffrischung: geänderte Tage:",", ".join(changed) or "keine",flush=True)
    r["days"]=days
    r["status"]="verified"
    r["validFrom"]=monday.isoformat()
    r["validUntil"]=(monday+timedelta(days=4)).isoformat()
    r["browser_verified_at"]=datetime.now(ZoneInfo("Europe/Vienna")).isoformat(timespec="seconds")
    r["note"]="Alle fünf Wochentage über echte Browser-Tabs der offiziellen Wochenmenü-Seite geprüft."
    source=next(x for x in data["sources"] if x["id"]=="topfdeckel")
    source.update({"status":"verified","validFrom":r["validFrom"],"validUntil":r["validUntil"]})
    validate_meal_components(data)
    DATA.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    FRONTEND.write_text("window.CAMPUS_LUNCH_DATA = "+json.dumps(data,ensure_ascii=False,separators=(",",":"))+";\n",encoding="utf-8")
    status["topf_week_mains"]={"week":monday.isoformat(),"mains":main_dishes(days)}
    prior_audit=status.get("topf_luna_audit",{})
    try:
        if refresh and not changed and prior_audit.get("state")!="waiting_batch":
            # Inhalt unverändert: keine neue KI-Kontrolllesung, keine Zusatzkosten.
            pass
        else:
            status["topf_luna_audit"]=audit_with_luna(
                monday,days,hashes,snapshots,prior_audit,
                os.environ.get("ANTHROPIC_API_KEY","").strip())
    except ai_waiting() as pending:
        # Kontrolllesung liegt im Claude-Stapel; bisherige Kontrolle bleibt stehen, nächster Lauf holt ab.
        status["topf_luna_audit"]={**status.get("topf_luna_audit",{}),"state":"waiting_batch",
                                   "note":str(pending)[:220]}
        print("::notice::Topf KI-Kontrolllesung wartet auf den Claude-Stapel",flush=True)
    except Exception as error:
        status["topf_luna_audit"]={"state":"error","note":str(error)[:220]}
        print("::warning::Topf KI-Kontrollanalyse nicht verfügbar:",str(error)[:180],flush=True)
    status["sources"]["topfdeckel"]={"state":"ok_browser","last_success":r["browser_verified_at"],
        "consecutive_failures":0,"day_sha256":hashes}
    status.pop("topf_browser_attempt",None)
    warnings=quality_warnings(data,today)
    status["quality_warnings"]=warnings
    status["quality_warning_count"]=len(warnings)
    status["health"]="degraded" if warnings or status.get("problems") else "healthy"
    STATUS.write_text(json.dumps(status,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("Topf week published locally:",json.dumps({k:len(v) for k,v in days.items()}))

def record_failed_attempt(error,count=True):
    """Fehlversuch vermerken: Der nächste Import versucht es bald erneut
    (siehe retry_minutes in update-policy.json), aber nicht im Minutentakt.
    Eine noch nicht veröffentlichte Karte (count=False) ist kein Fehler und zählt nicht."""
    try:
        status=json.loads(STATUS.read_text(encoding="utf-8"))
        failures=int((status.get("topf_browser_attempt") or {}).get("failures") or 0)
        status["topf_browser_attempt"]={
            "at":datetime.now(ZoneInfo("Europe/Vienna")).isoformat(timespec="seconds"),
            "error":str(error)[:220],
            # Zähler für die Störungsmeldung (report_problems.py): ein einzelner Fehlversuch bleibt still.
            "failures":failures+1 if count else failures}
        STATUS.write_text(json.dumps(status,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    except (OSError,ValueError):
        pass


if __name__=="__main__":
    try:main()
    except LastWeekMenu as error:
        record_failed_attempt(error,count=False)
        print("::notice::"+str(error)[:240],flush=True)
    except Exception as error:
        record_failed_attempt(error)
        print("::error::Topf browser import failed: "+str(error)[:240],file=sys.stderr)
        raise
