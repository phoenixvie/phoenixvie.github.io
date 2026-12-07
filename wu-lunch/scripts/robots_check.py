"""Offene Kennung und robots.txt für alle Abrufe fremder Seiten.

Regel: Fremde Seiten werden nur offen abgerufen – mit einer Kennung, die sagt, wer abruft und wie man uns erreicht –
und nur, wenn die robots.txt der Seite den Abruf erlaubt (RFC 9309). Verbietet sie ihn, gilt das Lokal als
„nicht abrufbar“; es wird nichts umgangen (keine andere Kennung, kein anderer Weg zur selben Seite).

Auslegung nach RFC 9309:
- robots.txt mit 2xx: Regeln gelten (Gruppe für unser Kennwort, sonst die Gruppe für "*").
- 4xx (z. B. keine robots.txt): Abruf erlaubt.
- 5xx oder Netzwerkfehler: Abruf gilt als verboten (in diesem Lauf). Der Import behält dann wie bei jedem
  Abruffehler den letzten guten Stand derselben Woche, sofern das Programm das vorsieht.
"""
from urllib.parse import urlparse, urlunparse
from urllib.robotparser import RobotFileParser

# Kennwort für robots.txt-Regeln („User-agent: WU-Lunch-Menu-Indexer“) und vollständige Kennung mit Kontakt.
ROBOTS_TOKEN = "WU-Lunch-Menu-Indexer"
USER_AGENT = ROBOTS_TOKEN + "/1.2 (+https://wufood.at/wu-lunch/impressum.html)"
MAX_ROBOTS_BYTES = 500_000   # RFC 9309: mindestens 500 KiB lesen; mehr wird ignoriert

_cache = {}


class RobotsBlocked(ValueError):
    """robots.txt verbietet den Abruf (oder ist wegen Serverfehler nicht lesbar)."""


def _fetch_robots(robots_url, timeout):
    # Nur Standardbibliothek: der Baustein läuft auch in Workflows, die requests nicht installieren.
    import urllib.error
    import urllib.request
    request = urllib.request.Request(robots_url, headers={"User-Agent": USER_AGENT})
    seconds = sum(timeout) if isinstance(timeout, tuple) else timeout
    try:
        with urllib.request.urlopen(request, timeout=seconds) as response:   # folgt bis zu 5 Weiterleitungen
            return response.status, response.read(MAX_ROBOTS_BYTES)
    except urllib.error.HTTPError as error:
        return error.code, b""


def rules_for(url, fetch=None, timeout=(6, 15)):
    """Liefert (erlaubt_funktion, grund) für den Host der Adresse; Ergebnis je Lauf und Host gemerkt."""
    parsed = urlparse(url)
    origin = (parsed.scheme, parsed.netloc)
    if origin in _cache:
        return _cache[origin]
    robots_url = urlunparse((parsed.scheme, parsed.netloc, "/robots.txt", "", "", ""))
    try:
        status, body = (fetch or _fetch_robots)(robots_url, timeout)
    except Exception as error:  # Netzwerkfehler: nach RFC 9309 als Verbot behandeln
        result = (lambda _url: False, f"robots.txt nicht erreichbar ({type(error).__name__})")
    else:
        if 200 <= status < 300:
            parser = RobotFileParser()
            parser.parse(body.decode("utf-8", "replace").splitlines())
            result = (lambda target, p=parser: p.can_fetch(ROBOTS_TOKEN, target), "robots.txt verbietet den Abruf")
        elif 400 <= status < 500:
            result = (lambda _url: True, "")
        else:
            result = (lambda _url: False, f"robots.txt antwortet mit Serverfehler {status}")
    _cache[origin] = result
    return result


def ensure_allowed(url, fetch=None):
    """Wirft RobotsBlocked, wenn die robots.txt den Abruf dieser Adresse nicht erlaubt."""
    allowed, reason = rules_for(url, fetch)
    if not allowed(url):
        raise RobotsBlocked(f"nicht abrufbar: {reason} ({urlparse(url).netloc})")
