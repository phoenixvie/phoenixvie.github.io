"""Fremde Seiten dürfen unsere Leser nie zu Diensten mit eigenen Zugängen führen.

Links, Weiterleitungen und JavaScript einer Lokal-Seite sind fremdbestimmt. Je nach Umgebung haben Anfragen an die
unten genannten Dienste mehr Rechte als ein normaler Besucher. Deshalb wird jede Adresse vor dem Abruf geprüft,
auch jede einzelne Weiterleitung. Eigene Aufrufe dieser Dienste laufen nicht über diesen Baustein.
"""
import os
from urllib.parse import urljoin, urlparse

# Der Host selbst und alles darunter. Reine Inhaltsadressen (cdnjs.cloudflare.com, fonts.googleapis.com) bleiben frei.
GESPERRT = ("startit.at", "api.cloudflare.com", "dataforseo.com", "places.googleapis.com", "maps.googleapis.com",
            "elevenlabs.io", "anthropic.com", "claude.ai", "claude.com", "github.com", "githubusercontent.com", "supabase.co")
MAX_WEITERLEITUNGEN = 5


class GesperrtesZiel(ValueError):
    """Eine fremde Seite wollte zu einem Dienst mit eigenen Zugängen führen."""


def gesperrt(url):
    host = (urlparse(str(url)).hostname or "").rstrip(".").lower()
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
    Proxy der Umgebung vorbei und lassen sich direkt nicht auflösen.
    """
    umgebung = os.environ if umgebung is None else umgebung
    namen = [muster for name in GESPERRT for muster in (name, "*." + name)]
    options = {"args": ["--host-resolver-rules=" + ",".join(f"MAP {name} ~NOTFOUND" for name in namen)]}
    proxy = umgebung.get("HTTPS_PROXY") or umgebung.get("https_proxy")
    if proxy:
        ausnahmen = [name for name in (umgebung.get("NO_PROXY") or umgebung.get("no_proxy") or "").split(",") if name.strip()]
        options["proxy"] = {"server": proxy, "bypass": ",".join([*ausnahmen, *namen])}
    return options
