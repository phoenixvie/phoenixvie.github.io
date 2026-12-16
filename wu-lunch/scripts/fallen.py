"""Kopierschutz-Falle für WU Food (Wunsch des Eigentümers 16.12.2026, Vorbild mittagsmenueheute.at; siehe wu-lunch/KOPIERSCHUTZ.md).

Ein erfundenes Lokal, das es nicht gibt, steht NUR auf einer versteckten Fallen-Seite (sichtbarer Text und maschinenlesbar als
JSON-LD). Ein versteckter Link im Fuß von wu-lunch/index.html (hidden, aria-hidden, nofollow, tabindex -1) führt dorthin, robots.txt
verbietet die Seite allen. Programme, die robots.txt missachten und Seiten absaugen, übernehmen das Lokal; taucht es woanders auf,
wurde von uns kopiert.

NICHT in menus.json / data.js / Supabase / restaurant-contact.json: diese Daten lesen die Webseite, die Verwaltung und die schon
installierten Apps (ältere Fassungen ohne Filter) direkt, und die Import-Läufe schreiben sie täglich neu. Unsichtbarkeit für
Besucher wäre dort nicht sicher garantiert, darum dort kein Kontrolleintrag.
Sperre von Abrufern: nicht möglich (GitHub Pages, kein eigener Server, kein Speicher). Darum auch kein Datenschutz-Abschnitt nötig.

Schalter: FALLEN_AN unten, Vorgabe False. `python3 wu-lunch/scripts/fallen.py` bringt die Dateien auf den Stand des Schalters
(Fallen-Seite anlegen/löschen, Link einfügen/entfernen, robots.txt). `--pruefen`: nur prüfen, Ende mit Code 1 bei Abweichung.
Name und Gerichte NIE ändern (sonst passen alte Beweise nicht mehr), nur ergänzen.
"""
import html
import json
import pathlib
import re
import sys

FALLEN_AN = False

FALLE = {
    "id": "krieauer-suppenkuchl",
    "name": "Krieauer Suppenkuchl",
    "adresse": "Krieau, 1020 Wien",
    "gerichte": [
        ("Kürbis-Grießnockerlsuppe mit Kernöl-Schaum", 4.9),
        ("Krieauer Erdäpfel-Stelze mit Kren-Rahmkraut", 11.4),
    ],
}

WURZEL = pathlib.Path(__file__).resolve().parents[2]
SEITE = WURZEL / "wu-lunch" / "lokal" / FALLE["id"] / "index.html"
PFAD = "/wu-lunch/lokal/" + FALLE["id"] + "/"
INDEX = WURZEL / "wu-lunch" / "index.html"
ROBOTS = WURZEL / "robots.txt"
LINK = '<a href="lokal/' + FALLE["id"] + '/" hidden aria-hidden="true" tabindex="-1" rel="nofollow">Lokal</a>'
ROBOTS_ZEILE = "Disallow: " + PFAD


def seite():
    """Fallen-Seite: noindex, sichtbar „Kontrolleintrag – gibt es nicht“, dazu das Lokal als JSON-LD (was Kopierer übernehmen)."""
    ld = {"@context": "https://schema.org", "@type": "Restaurant", "name": FALLE["name"], "address": FALLE["adresse"],
          "servesCuisine": "Wiener Küche", "hasMenu": {"@type": "Menu", "hasMenuItem": [
              {"@type": "MenuItem", "name": n, "offers": {"@type": "Offer", "price": f"{p:.2f}", "priceCurrency": "EUR"}}
              for n, p in FALLE["gerichte"]]}}
    gerichte = "".join(f"<li>{html.escape(n)} – {p:.2f} €</li>".replace(".", ",") for n, p in FALLE["gerichte"])
    return ("<!doctype html>\n<html lang=\"de\">\n<head>\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n"
            "<meta name=\"robots\" content=\"noindex, nofollow\">\n<meta name=\"tdm-reservation\" content=\"1\">\n"
            "<meta name=\"tdm-policy\" content=\"https://wufood.at/wu-lunch/impressum.html#nutzung\">\n"
            f"<title>{html.escape(FALLE['name'])} – WU Food</title>\n"
            "<script type=\"application/ld+json\">" + json.dumps(ld, ensure_ascii=False).replace("<", "\\u003c") + "</script>\n"
            "<style>body{margin:0;background:#fff;color:#333;font:16px/1.55 Arial,sans-serif}main{max-width:640px;margin:64px auto;padding:0 22px}a{color:#555}</style>\n"
            "</head>\n<body>\n<main>\n"
            f"<h1>{html.escape(FALLE['name'])}</h1>\n<p>{html.escape(FALLE['adresse'])}</p>\n<ul>{gerichte}</ul>\n"
            "<p><strong>Kontrolleintrag – gibt es nicht.</strong> Dieses Lokal ist erfunden und steht nur hier, um unerlaubtes Kopieren "
            "von WU Food zu erkennen. Diese Seite ist für Programme gesperrt (robots.txt). "
            "<a href=\"/wu-lunch/impressum.html#nutzung\">Nutzung der Inhalte</a></p>\n</main>\n</body>\n</html>\n")


def soll_index(text, an):
    ohne = text.replace(LINK, "")
    if not an:
        return ohne
    fuss = ohne.index('<footer class="site-footer">')
    ende = ohne.index("</footer>", fuss)
    return ohne[:ende] + LINK + ohne[ende:]


def soll_robots(text, an):
    ohne = text.replace(ROBOTS_ZEILE + "\n", "")
    if not an:
        return ohne
    # in den Block „User-agent: *“ hinter „Allow: /“
    return re.sub(r"(User-agent: \*\nAllow: /\n)", r"\1" + ROBOTS_ZEILE + "\n", ohne, count=1)


def abweichungen(an=FALLEN_AN, wurzel_index=INDEX, wurzel_robots=ROBOTS, wurzel_seite=SEITE):
    fehler = []
    if wurzel_index.read_text(encoding="utf-8") != soll_index(wurzel_index.read_text(encoding="utf-8"), an):
        fehler.append("wu-lunch/index.html: versteckter Link passt nicht zum Schalter")
    if wurzel_robots.read_text(encoding="utf-8") != soll_robots(wurzel_robots.read_text(encoding="utf-8"), an):
        fehler.append("robots.txt: Fallen-Pfad passt nicht zum Schalter")
    if an != wurzel_seite.exists() or (an and wurzel_seite.read_text(encoding="utf-8") != seite()):
        fehler.append("Fallen-Seite passt nicht zum Schalter")
    return fehler


def anwenden(an=FALLEN_AN, index=INDEX, robots=ROBOTS, ziel=SEITE):
    index.write_text(soll_index(index.read_text(encoding="utf-8"), an), encoding="utf-8")
    robots.write_text(soll_robots(robots.read_text(encoding="utf-8"), an), encoding="utf-8")
    if an:
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_text(seite(), encoding="utf-8")
    elif ziel.exists():
        ziel.unlink()
        try:
            ziel.parent.rmdir()
            ziel.parent.parent.rmdir()
        except OSError:
            pass


if __name__ == "__main__":
    if "--pruefen" in sys.argv:
        f = abweichungen()
        print("Fallen " + ("an" if FALLEN_AN else "aus") + (": " + "; ".join(f) if f else ": Dateien passen zum Schalter"))
        sys.exit(1 if f else 0)
    anwenden()
    print("Fallen " + ("an" if FALLEN_AN else "aus") + ": Dateien angepasst")
