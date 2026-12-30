"""Fremde Seiten dürfen unsere Leser nie zu Diensten mit eigenen Zugängen führen.

Links, Weiterleitungen und JavaScript einer Lokal-Seite sind fremdbestimmt. Je nach Umgebung haben Anfragen an die
unten genannten Dienste mehr Rechte als ein normaler Besucher. Deshalb wird jede Adresse vor dem Abruf geprüft,
auch jede einzelne Weiterleitung. Eigene Aufrufe dieser Dienste laufen nicht über diesen Baustein.
"""
import os
import re
import signal
import threading
import time
import unicodedata
from contextlib import contextmanager
from urllib.parse import urljoin, urlparse

# Der Host selbst und alles darunter. Reine Inhaltsadressen (cdnjs.cloudflare.com, fonts.googleapis.com) bleiben frei.
GESPERRT = ("startit.at", "api.cloudflare.com", "dataforseo.com", "places.googleapis.com", "maps.googleapis.com",
            "elevenlabs.io", "anthropic.com", "claude.ai", "claude.com", "github.com", "githubusercontent.com", "supabase.co")
# Rechner im eigenen Netz und der laufende Rechner selbst: Ein Lokal liegt nie dort.
LOKAL = ("localhost", "*.localhost", "*.local", "*.internal", "0.*", "10.*", "127.*", "169.254.*", "192.168.*",
         *(f"172.{n}.*" for n in range(16, 32)), "[::1]", "[::]", "[::ffff:*", "[fc*", "[fd*", "[fe80:*")
# Mehr braucht der Browser aus der Umgebung nicht.
BROWSER_UMGEBUNG = ("PATH", "HOME", "USER", "LANG", "LANGUAGE", "LC_ALL", "TZ", "TMPDIR", "DISPLAY",
                    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR", "FONTCONFIG_PATH", "FONTCONFIG_FILE")
PROXY_NAME = "abruf-proxy.invalid"
MAX_WEITERLEITUNGEN = 5


class GesperrtesZiel(ValueError):
    """Eine fremde Seite wollte zu einem Dienst mit eigenen Zugängen führen."""


class ZuLange(Exception):
    """Abruf und Lesen eines Lokals dauern zu lange. Bewusst kein OSError: sonst hielte requests es für einen Lesefehler."""


def frist_start(sekunden):
    """Ab jetzt bricht die Arbeit nach dieser Zeit ab, auch mitten in einem tröpfelnden Abruf oder einem Textausdruck.

    Fängt ein Leser den Abbruch selbst ab, kommt er alle fünf Sekunden wieder. Neuer Aufruf = neue Frist.
    """
    if threading.current_thread() is not threading.main_thread():
        return

    def abbruch(*_):
        raise ZuLange(f"Lesen dauert länger als {sekunden} Sekunden")
    signal.signal(signal.SIGALRM, abbruch)
    signal.setitimer(signal.ITIMER_REAL, sekunden, 5)


def frist_ende():
    if threading.current_thread() is threading.main_thread():
        signal.setitimer(signal.ITIMER_REAL, 0)


@contextmanager
def frist(sekunden):
    """Wie frist_start/frist_ende. Eine äußere Frist läuft weiter und wird durch die innere nie verlängert."""
    haupt = threading.current_thread() is threading.main_thread()
    aussen = signal.getitimer(signal.ITIMER_REAL)[0] if haupt else 0
    handler, start = signal.getsignal(signal.SIGALRM) if haupt else None, time.monotonic()
    frist_start(min(sekunden, aussen) if aussen else sekunden)
    try:
        yield
    finally:
        frist_ende()
        if aussen:
            signal.signal(signal.SIGALRM, handler)
            signal.setitimer(signal.ITIMER_REAL, max(0.05, aussen - (time.monotonic() - start)), 5)


def stuecke(antwort, sekunden=60):
    """Inhalt einer Antwort (stream=True) in Stücken, so wie er ankommt, insgesamt höchstens so lange wie sekunden.

    iter_content wartet dagegen auf volle 64 KB: Ein tröpfelnder Server hielte damit den ganzen Import auf.
    """
    if not hasattr(getattr(antwort, "raw", None), "read1"):
        yield from antwort.iter_content(65536)
        return
    import requests   # nur hier: robots_check läuft auch ohne
    import urllib3
    ende = time.monotonic() + sekunden
    try:
        while block := antwort.raw.read1(65536, decode_content=True):
            yield block
            if time.monotonic() > ende:
                raise ValueError("Abruf dauert zu lange")
    except urllib3.exceptions.HTTPError as fehler:   # wie iter_content, damit die Aufrufer es noch einmal versuchen
        raise requests.exceptions.ChunkedEncodingError(fehler) from fehler


def gesperrt(url):
    # Benutzerteil und Rückwärtsstrich lesen Python und das Abrufprogramm verschieden; ein Lokal braucht beides nie
    if "\\" in str(url) or "@" in urlparse(str(url)).netloc:
        return True
    host = (urlparse(str(url)).hostname or "").rstrip(".").lower()
    # Nur schlichte Namen (Umlaute erlaubt): Andere Schreibweisen löst erst das Abrufprogramm auf, die Liste sähe das Ziel nicht
    if not host or not re.fullmatch(r"[\w.-]+", host) or not host.isascii() and unicodedata.normalize("NFKC", host) != host:
        return True
    return any(host == name or host.endswith("." + name) for name in GESPERRT)


def pruefen(url):
    if gesperrt(url):
        raise GesperrtesZiel("Gesperrtes Abrufziel: " + (urlparse(str(url)).hostname or ""))


def hole(url, *, pruefe=pruefen, get=None, **options):
    """requests.get, das jede Weiterleitung einzeln prüft, bevor sie aufgerufen wird. Antwort im with-Block nutzen."""
    if get is None:
        import requests
        get = requests.get
    for _ in range(MAX_WEITERLEITUNGEN + 1):
        pruefen(url)
        pruefe(url)
        response = get(url, allow_redirects=False, **options)
        if not response.is_redirect:
            return response
        target = urljoin(url, response.headers.get("Location", ""))
        response.close()
        url = target
    raise ValueError("Zu viele Weiterleitungen")


def urllib_opener():
    """Dasselbe für urllib (robots.txt)."""
    import urllib.request

    class Weiterleitung(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            pruefen(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    return urllib.request.build_opener(Weiterleitung)


def browser_optionen(umgebung=None):
    """Startoptionen für Playwright (chromium.launch): Der Browser erreicht gesperrte Dienste gar nicht.

    Das gilt auf Netzwerkebene, also auch für Weiterleitungen, JavaScript und WebSockets: Gesperrte Namen gehen am
    Proxy der Umgebung vorbei und lassen sich direkt nicht auflösen. Dasselbe gilt für lokale Adressen (LOKAL).
    Von der Umgebung bekommt der Browser nur, was er zum Starten braucht (BROWSER_UMGEBUNG).
    """
    umgebung = os.environ if umgebung is None else umgebung
    namen = [muster for name in GESPERRT for muster in (name, "*." + name)] + list(LOKAL)
    options = {"args": ["--host-resolver-rules=" + ",".join(f"MAP {name} ~NOTFOUND" for name in namen)],
               "env": {name: umgebung[name] for name in BROWSER_UMGEBUNG if name in umgebung}}
    proxy = umgebung.get("HTTPS_PROXY") or umgebung.get("https_proxy")
    if proxy:
        ausnahmen = [name for name in (umgebung.get("NO_PROXY") or umgebung.get("no_proxy") or "").split(",") if name.strip()]
        # Der Proxy selbst darf lokal laufen: Er bekommt einen eigenen Namen, die Sperre lokaler Adressen bleibt.
        teile = urlparse(proxy)
        if teile.hostname and teile.port:
            options["args"][0] = options["args"][0].replace("=", f"=MAP {PROXY_NAME} {teile.hostname},", 1)
            proxy = f"{teile.scheme}://{PROXY_NAME}:{teile.port}"
        options["proxy"] = {"server": proxy, "bypass": ",".join([*ausnahmen, *namen])}
    return options
