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


class RobotsUnreachable(RobotsBlocked):
    """robots.txt in diesem Lauf nicht erreichbar (Netzwerkfehler oder 5xx): ein Abruffehler, kein Verbot.

    Nach RFC 9309 wird dann nichts abgerufen. Anders als bei einem echten Verbot behält der Import aber den
    letzten guten Stand derselben Woche (15.12.2026: In's Haas in Wels verlor so mehrmals am Tag seine Karte).
    """


def _fetch_robots(robots_url, timeout):
    # Nur Standardbibliothek: der Baustein läuft auch in Workflows, die requests nicht installieren.
    import urllib.error
    import urllib.request
    from abruf_schutz import pruefen, urllib_opener
    pruefen(robots_url)
    request = urllib.request.Request(robots_url, headers={"User-Agent": USER_AGENT})
    seconds = sum(timeout) if isinstance(timeout, tuple) else timeout
    try:
        with urllib_opener().open(request, timeout=seconds) as response:   # prüft jede Weiterleitung
            return response.status, response.read(MAX_ROBOTS_BYTES)
    except urllib.error.HTTPError as error:
        return error.code, b""


def rules_for(url, fetch=None, timeout=(6, 15)):
    """Liefert (erlaubt_funktion, grund) für den Host der Adresse; Ergebnis je Lauf und Host gemerkt."""
    parsed = urlparse(url)
    origin = (parsed.scheme, parsed.netloc)
    if origin in _cache:
        return _cache[origin][:2]
    robots_url = urlunparse((parsed.scheme, parsed.netloc, "/robots.txt", "", "", ""))
    try:
        try:
            status, body = (fetch or _fetch_robots)(robots_url, timeout)
        except Exception:  # 15.12.2026: kurze Netzaussetzer (In's Haas) – einmal neu versuchen
            status, body = (fetch or _fetch_robots)(robots_url, timeout)
    except Exception as error:  # Netzwerkfehler: nach RFC 9309 als Verbot behandeln
        result = (lambda _url: False, f"robots.txt nicht erreichbar ({type(error).__name__})", True)
    else:
        if 200 <= status < 300:
            parser = RobotFileParser()
            parser.parse(body.decode("utf-8", "replace").splitlines())
            result = (lambda target, p=parser: p.can_fetch(ROBOTS_TOKEN, target), "robots.txt verbietet den Abruf", False)
        elif 400 <= status < 500:
            result = (lambda _url: True, "", False)
        else:
            result = (lambda _url: False, f"robots.txt antwortet mit Serverfehler {status}", True)
    _cache[origin] = result
    return result[:2]


def ensure_allowed(url, fetch=None):
    """Wirft RobotsBlocked, wenn die robots.txt den Abruf dieser Adresse nicht erlaubt."""
    allowed, reason = rules_for(url, fetch)
    if not allowed(url):
        parsed = urlparse(url)
        temporary = _cache.get((parsed.scheme, parsed.netloc), (None, None, False))[2]
        raise (RobotsUnreachable if temporary else RobotsBlocked)(f"nicht abrufbar: {reason} ({parsed.netloc})")
