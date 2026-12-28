"""Kopier-Wächter für WU Food (Wunsch des Eigentümers 16.12.2026, Vorbild tischfinder-wien pipeline/kopier_waechter.py).

Sucht bei Google (DataForSEO, Österreich, deutsch) nach Name und Gerichten des erfundenen Fallen-Lokals (fallen.py). Diese Namen
gibt es nur bei uns: jeder Treffer auf einer fremden Seite ist eine Kopie. Ablauf bei einem Fund: wu-lunch/KOPIERSCHUTZ.md.

Aufruf:  python3 wu-lunch/scripts/kopier_waechter.py          Trockenlauf: zeigt Suchbegriffe und Kosten, fragt nichts ab
         python3 wu-lunch/scripts/kopier_waechter.py --live   echte Suche (je Begriff ca. 0,002 $; 3 Begriffe ≈ 0,006 $ je Lauf)
Ergebnis nur mit --live: wu-lunch/data/kopierschutz.json, Ende mit Code 3 bei neuem Fund.
Nicht eingeplant: erst nach dem Ja des Eigentümers zum Einschalten der Falle regelmäßig laufen lassen.
Den Schlüssel setzt der Proxy der Claude-Umgebung (curl -u proxy:injected); kein Schlüssel im Code.
"""
import time
import datetime
import json
import pathlib
import subprocess
import sys

from fallen import FALLE

DATEI = pathlib.Path(__file__).resolve().parents[1] / "data" / "kopierschutz.json"
EIGENE = ("wufood.at", "phoenixvie.github.io", "github.com", "githubusercontent.com", "claude.ai")
KOSTEN_JE_BEGRIFF = 0.002


def begriffe():
    return [FALLE["name"]] + [n for n, _ in FALLE["gerichte"]]


def norm(t):
    t = (t or "").lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), ("-", " ")):
        t = t.replace(a, b)
    return " ".join(t.split())


def eigen(host):
    host = (host or "").lower()
    return any(host == e or host.endswith("." + e) for e in EIGENE)


def treffer(antwort, begriff):
    """Nur Treffer, deren Titel oder Beschreibung den Begriff wirklich enthält (Google liefert sonst ähnliche Seiten)."""
    t = (antwort.get("tasks") or [{}])[0]
    if t.get("status_code") == 40102:  # „No Search Results“: gesucht und nichts gefunden, kein Fehler
        return [], t.get("cost") or 0, None
    if t.get("status_code") != 20000:
        return None, t.get("cost") or 0, t.get("status_message")
    liste = []
    for res in t.get("result") or []:
        for it in res.get("items") or []:
            if it.get("type") != "organic" or norm(begriff) not in norm((it.get("title") or "") + " " + (it.get("description") or "")):
                continue
            host = (it.get("breadcrumb") or "").split(" ")[0].replace("https://", "").replace("http://", "").strip("/") or it.get("domain") or ""
            liste.append({"url": it.get("url"), "host": host, "titel": (it.get("title") or "")[:120]})
    return liste, t.get("cost") or 0, None


def google(begriff, warten=5):
    """Bis zu drei Versuche, immer nur die erste Ergebnisseite: eine zweite gibt es bei seltenen Wörtern nicht („partial results“) und sie
    kostet extra. udm=14 (nur Web-Treffer) halbiert den Preis seit 21.12.2026."""
    kosten = 0
    for n, tiefe in enumerate((10, 10, 10)):
        if n:
            time.sleep(warten * n)
        r = google_abfrage(begriff, tiefe)
        t = (r.get("tasks") or [{}])[0]
        kosten = t["cost"] = kosten + (t.get("cost") or 0)
        if t.get("status_code") in (20000, 40102):
            break
    return r


def google_abfrage(begriff, tiefe):
    body = json.dumps([{"keyword": '"' + begriff + '"', "location_code": 2040, "language_code": "de", "depth": tiefe, "search_param": "&udm=14"}])
    out = subprocess.run(["curl", "-sS", "--max-time", "120", "-u", "proxy:injected", "-H", "Content-Type: application/json",
                          "-X", "POST", "https://api.dataforseo.com/v3/serp/google/organic/live/regular", "-d", body],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def main(argv):
    b = begriffe()
    if "--live" not in argv:
        print(f"Kopier-Wächter (Trockenlauf, keine Abfrage, keine Kosten): {len(b)} Suchbegriffe bei Google Österreich")
        for x in b:
            print(f"  „{x}“")
        print(f"Geschätzte Kosten eines echten Laufs (--live): {len(b) * KOSTEN_JE_BEGRIFF:.3f} $")
        return 0
    alt = json.loads(DATEI.read_text(encoding="utf-8")) if DATEI.exists() else {}
    jetzt = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="minutes")
    bekannt = {x["url"] for x in alt.get("funde", [])}
    stand = {"letzter_lauf": jetzt, "funde": alt.get("funde", []), "suchen": []}
    neu, kosten, ausfall = [], 0.0, []
    for begriff in b:
        liste, k, fehler = treffer(google(begriff), begriff)
        kosten += k
        if liste is None:
            print(f"  Suche fehlgeschlagen ({begriff}): {fehler}")
            ausfall.append(begriff)
            continue
        fremd = [x for x in liste if not eigen(x["host"])]
        stand["suchen"].append({"begriff": begriff, "treffer": len(liste), "fremd": [x["url"] for x in fremd], "am": jetzt})
        for x in fremd:
            if x["url"] not in bekannt:
                bekannt.add(x["url"])
                f = dict(x, begriff=begriff, erstmals=jetzt)
                stand["funde"].append(f)
                neu.append(f)
    DATEI.write_text(json.dumps(stand, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Kopier-Wächter {jetzt}: Suchbegriffe {len(stand['suchen'])}, fremde Treffer gesamt {len(stand['funde'])}, neu {len(neu)}, Kosten {kosten:.4f} $")
    for f in neu:
        print(f"NEUER FUND: {f['url']} (Begriff „{f['begriff']}“) – Ablauf: wu-lunch/KOPIERSCHUTZ.md")
    for x in ausfall:
        print(f"NICHT GEPRÜFT: Google-Suche „{x}“")
    return 3 if neu else 1 if ausfall else 0  # 1 = etwas nicht geprüft, nie als „alles gut“ werten


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
