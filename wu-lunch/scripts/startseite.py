"""Erzeugt die Startseite der Domain (index.html) aus der Menüseite wu-lunch/index.html.

Beide Adressen zeigen dieselbe Seite: wufood.at/ (Hauptadresse für Suchmaschinen) und wufood.at/wu-lunch/ (alte Links).
Geändert wird nur wu-lunch/index.html, danach:  python3 wu-lunch/scripts/startseite.py
Mit --pruefen wird nichts geschrieben; Ende 1, wenn die Startseite nicht zum Stand der Menüseite passt.
"""
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]
QUELLE = WURZEL / "wu-lunch" / "index.html"
ZIEL = WURZEL / "index.html"
ANFANG = '<meta charset="utf-8" />\n'
# <base>: Bilder, Menüdaten, Impressum usw. liegen weiter in /wu-lunch/.
# Geteilte Links der App (/?restaurant=… und /?meet=1) führen wie bisher in die neue Ansicht; gezählt wird vorher, einmal.
ZUSATZ = '''  <!-- Erzeugt aus wu-lunch/index.html mit wu-lunch/scripts/startseite.py. Bitte nur dort ändern. -->
  <base href="/wu-lunch/">
  <script>if(/[?&](restaurant|meet)=/.test(location.search)){window.WU_GETEILTER_LINK=true;if(location.hostname==="wufood.at"){var zu="https://statistik.startit.at/z.gif?s=wufood.at&p="+encodeURIComponent(location.pathname)+"&r="+encodeURIComponent(document.referrer);try{fetch(zu,{mode:"no-cors",keepalive:true,credentials:"omit"})}catch(e){new Image().src=zu}}location.replace('/wu-lunch-app/preview/'+location.search+location.hash);}</script>
'''


def startseite(quelle):
    if quelle.count(ANFANG) != 1 or "<base" in quelle:
        raise ValueError("wu-lunch/index.html: Kopf der Seite hat sich geändert, startseite.py anpassen")
    return quelle.replace(ANFANG, ANFANG + ZUSATZ, 1)


def main():
    soll = startseite(QUELLE.read_bytes().decode("utf-8").replace("\r\n", "\n"))
    if "--pruefen" in sys.argv[1:]:
        gleich = ZIEL.read_text(encoding="utf-8") == soll
        print("Startseite aktuell" if gleich else "Startseite veraltet: python3 wu-lunch/scripts/startseite.py")
        return 0 if gleich else 1
    ZIEL.write_text(soll, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
