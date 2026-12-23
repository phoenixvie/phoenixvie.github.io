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
