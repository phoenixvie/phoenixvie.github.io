"""Claude-Anfragen als Message Batch (halber Preis) – Abschicken, Abholen, Kostenbuch, Tagesdeckel.

Ablauf (Eigentümer 14.12.2026, „via Batch immer“):

* Ein Lauf stellt jede fällige Anfrage in einen Stapel und merkt sich Stapel-ID und Eingabe-Hash in der
  Zustandsdatei (``data/ai_batches.json``, je Workflow eine eigene Datei, siehe ``CLAUDE_STAPEL_DATEI``).
  Der aufrufende Schritt bekommt ``StapelOffen`` und lässt den bisher freigegebenen Stand stehen.
* Der nächste Lauf holt fertige Stapel ab. Fragt ein Schritt dann mit genau derselben Eingabe (gleicher
  Hash), bekommt er die gespeicherte Antwort und prüft sie mit denselben Prüfungen wie früher eine
  Direktantwort. Nichts wird gelockert, nur später geprüft.
* Gleiche Eingabe = gleicher Hash = nie zweimal bezahlt. Eine geänderte Eingabe ist eine neue Anfrage.
  Eine Antwort gilt an dem Tag (Wien), an dem sie zuerst genutzt wird; besteht sie eine Prüfung nicht, wird
  sie – wie bisher bei den begrenzten Wiederholungen – frühestens am nächsten Tag neu gefragt. Ein Stapel, der
  erst nach Mitternacht fertig wird, wird trotzdem genutzt (kein zweites Bezahlen).
* Fehler oder nach 24 Stunden nicht fertig: Die Anfrage gilt als gescheitert (ValueError beim Schritt,
  also dieselbe Störungsmeldung wie bisher). Je Eingabe höchstens ``max_pro_tag`` Versuche am Tag
  (Standard 2), damit nichts endlos neu geschickt wird.
* Jede abgeschlossene Anfrage ergibt eine Zeile im Kostenbuch ``data/metrics/api_kosten.csv``.
* Die Dauer jedes Stapels (Abschicken bis fertig) steht in der Zustandsdatei unter ``dauer``.

Ohne ``CLAUDE_STAPEL=an`` (lokal, Tests, manueller KI-Pilot) geht jede Anfrage wie bisher einzeln an die
API und landet trotzdem im Kostenbuch (batch=nein).

Aufruf:  python3 ai_stapel.py summe [JJJJ-MM]      Monatssumme aus dem Kostenbuch
         python3 ai_stapel.py folgelauf [MIN]     auf offene Stapel warten; Rückgabe 0 = Folgelauf nötig, 3 = nicht
         python3 ai_stapel.py probe               kleiner echter Probestapel (Haiku, < 0,01 $), misst die Dauer
"""
from __future__ import annotations

import atexit
import copy
import csv
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE = ROOT / "data" / "ai_batches.json"
DEFAULT_LEDGER = ROOT / "data" / "metrics" / "api_kosten.csv"
MODELS_FILE = Path(__file__).resolve().parent / "ai-models.json"
LEDGER_FIELDS = ["zeit", "workflow", "schritt", "lokal", "modell", "batch", "input_tokens", "output_tokens",
                 "cache_read", "cache_creation", "usd_geschaetzt"]
MAX_PRO_TAG = 2          # Versuche je Eingabe und Tag (Fehler/Ablauf zählt; derselbe Hash wird sonst nie neu gefragt)
MAX_JE_PLATZ = 8         # neue Anfragen je Schritt+Lokal+Variante und Tag (Schutz gegen ständig wechselnde Eingaben)
STALE_HOURS = 24         # danach gilt ein nicht fertiger Stapel als Störung
KEEP_DAYS = 3            # so lange bleiben abgeholte Antworten für Wiederholungen liegen
CUSTOM_ID_LEN = 40


class StapelOffen(Exception):
    """Die Antwort liegt noch nicht vor: Anfrage ist im Stapel; der nächste Lauf holt sie ab.

    Bewusst KEIN ValueError: Das ist keine Störung, der bisher freigegebene Stand bleibt einfach stehen.
    """


def enabled(environ=None) -> bool:
    return (environ if environ is not None else os.environ).get("CLAUDE_STAPEL", "").strip().lower() in ("an", "1", "ja", "true")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse(value):
    try:
        moment = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def canonical_hash(params: dict, extra: str = "") -> str:
    raw = json.dumps(params, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "|" + extra
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Preise und Kostenbuch
# ---------------------------------------------------------------------------

def prices() -> dict:
    return json.loads(MODELS_FILE.read_text(encoding="utf-8")).get("preise_usd_je_mio_token", {})


def estimate_usd(model: str, usage: dict, *, batch: bool) -> float:
    """Geschätzte Kosten nach Listenpreis; Stapel kosten die Hälfte. Cache-Schreiben im Stapel mit 1 h-Lebensdauer."""
    table = prices().get(model) or {}
    if not table:
        return 0.0
    write_price = table.get("cache_write_1h" if batch else "cache_write_5m", 0.0)
    total = (usage.get("input_tokens", 0) * table.get("input", 0.0)
             + usage.get("output_tokens", 0) * table.get("output", 0.0)
             + usage.get("cache_read_input_tokens", 0) * table.get("cache_read", 0.0)
             + usage.get("cache_creation_input_tokens", 0) * write_price) / 1_000_000
    return round(total * (0.5 if batch else 1.0), 6)


def ledger_path(environ=None) -> Path:
    value = (environ if environ is not None else os.environ).get("CLAUDE_KOSTENBUCH", "").strip()
    return Path(value) if value else DEFAULT_LEDGER


def record_cost(*, schritt, lokal, model, usage, batch, when=None, workflow=None):
    """Eine Zeile je abgeschlossenem Aufruf (nur Zählwerte, keine Inhalte, kein Schlüssel)."""
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = not path.exists() or path.stat().st_size == 0
    usage = {k: int(usage.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                 "cache_creation_input_tokens")}
    row = {"zeit": _iso(when or now_utc()),
           "workflow": workflow or os.environ.get("GITHUB_WORKFLOW") or "lokal",
           "schritt": schritt or "", "lokal": lokal or "", "modell": model or "",
           "batch": "ja" if batch else "nein",
           "input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"],
           "cache_read": usage["cache_read_input_tokens"], "cache_creation": usage["cache_creation_input_tokens"],
           "usd_geschaetzt": f"{estimate_usd(model, usage, batch=batch):.6f}"}
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LEDGER_FIELDS, lineterminator="\n")
        if fresh:
            writer.writeheader()
        writer.writerow(row)
    return row


def month_summary(month: str, path: Path | None = None) -> dict:
    """Summe eines Monats (JJJJ-MM) gesamt und je Workflow/Schritt."""
    path = path or ledger_path()
    result = {"monat": month, "aufrufe": 0, "usd": 0.0, "je_schritt": {}}
    if not path.exists():
        return result
    with path.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if not str(row.get("zeit", "")).startswith(month):
                continue
            usd = float(row.get("usd_geschaetzt") or 0)
            label = f"{row.get('workflow')} / {row.get('schritt')}"
            result["aufrufe"] += 1
            result["usd"] += usd
            part = result["je_schritt"].setdefault(label, {"aufrufe": 0, "usd": 0.0})
            part["aufrufe"] += 1
            part["usd"] += usd
    result["usd"] = round(result["usd"], 4)
    for part in result["je_schritt"].values():
        part["usd"] = round(part["usd"], 4)
    return result


# ---------------------------------------------------------------------------
# Zustand
# ---------------------------------------------------------------------------

def state_path(environ=None) -> Path:
    value = (environ if environ is not None else os.environ).get("CLAUDE_STAPEL_DATEI", "").strip()
    return Path(value) if value else DEFAULT_STATE


def empty_state() -> dict:
    return {"version": 1, "anfragen": {}, "stapel": {}, "versuche": {}, "dauer": []}


def batch_params(params: dict) -> dict:
    """Anfrage für den Stapel: ohne Streaming-/Beta-Felder, Cache-Lebensdauer 1 h (Stapel laufen länger als 5 min)."""
    out = copy.deepcopy(params)
    # Die Batches-API lehnt "fallbacks" ab; ohne fallbacks ist die Beta-Kennung überflüssig.
    out.pop("betas", None)
    out.pop("fallbacks", None)
    out.pop("stream", None)

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("cache_control"), dict):
                node["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(out)
    return out


class Store:
    """Zustand eines Prozesses: einmal laden, offene Stapel einmal abholen, am Ende abschicken und speichern."""

    def __init__(self, path: Path, client_factory=None, clock=now_utc):
        self.path = Path(path)
        self.client_factory = client_factory
        self.clock = clock
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = empty_state()
        for key, value in empty_state().items():
            self.data.setdefault(key, copy.deepcopy(value))
        self.queue = []          # [(hash, custom_id, params)]
        self.collected = False
        self.key = ""
        self._client = None
        self._dirty = False
        self.prune()

    # -- Hilfen -------------------------------------------------------------
    def client(self):
        if self._client is None:
            if self.client_factory:
                self._client = self.client_factory(self.key)
            else:
                import anthropic
                # Feste Adresse, nie die ANTHROPIC_BASE_URL einer Sitzung (Vorgabe des Eigentümers).
                self._client = anthropic.Anthropic(api_key=self.key, base_url="https://api.anthropic.com",
                                                   max_retries=4, timeout=120)
        return self._client

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                             encoding="utf-8")

    def today(self) -> str:
        """Kalendertag in Wien: Antworten gelten für diesen Tag (wie die bisherige Regel „neuer Versuch morgen“)."""
        return self.clock().astimezone(ZoneInfo("Europe/Vienna")).date().isoformat()

    def digest(self, params, variante="", identitaet=None) -> str:
        """Eingabe-Hash: ganze Anfrage, oder – wenn der Schritt eine eigene Identität nennt (z. B. Inhalt der
        Karte ohne wechselnden HTML-Rahmen) – nur diese. Dazu die Variante. Bewusst OHNE Datum: Ein abends
        abgeschickter und erst nach Mitternacht abgeholter Stapel wird nicht noch einmal bezahlt."""
        if identitaet:
            return canonical_hash({"identitaet": identitaet, "modell": params.get("model")}, f"{variante}|")
        return canonical_hash(params, f"{variante}||")

    def usable(self, entry, ueber_tage=False) -> bool:
        """Fertige Antwort gilt an dem Tag, an dem sie zum ersten Mal genutzt wird. Wurde sie schon an einem
        früheren Tag genutzt und fragt der Schritt erneut, hat sie eine Prüfung nicht bestanden: dann – wie
        bisher – am neuen Tag ein neuer Versuch (im Rahmen des Tagesdeckels).

        ``ueber_tage``: Der Schritt weiß, dass die Antwort ihre eigene Prüfung bestanden hat und nur noch auf
        eine spätere Prüfung (Freigabe im Stapel) wartet – dann gilt sie auch an Folgetagen (Finn 16.12.2026:
        sonst kostet jeder Tageswechsel zwischen Lesung und Freigabe eine neue Lesung und einen Lauf mehr)."""
        first = entry.get("genutzt_tag")
        return ueber_tage or first is None or first == self.today()

    def prune(self):
        cutoff = self.clock() - timedelta(days=KEEP_DAYS)
        for digest, entry in list(self.data["anfragen"].items()):
            last = _parse(entry.get("zuletzt_genutzt") or entry.get("fertig_am") or entry.get("gesendet_am"))
            if entry.get("status") != "offen" and last is not None and last < cutoff:
                del self.data["anfragen"][digest]
        for batch_id, entry in list(self.data["stapel"].items()):
            done = _parse(entry.get("fertig_am"))
            if entry.get("status") != "offen" and done is not None and done < cutoff:
                del self.data["stapel"][batch_id]
        today = self.today()
        self.data["versuche"] = {k: v for k, v in self.data["versuche"].items() if v.get("tag") == today}
        self.data["dauer"] = self.data["dauer"][-200:]

    def _count(self, ident: str) -> int:
        entry = self.data["versuche"].get(ident) or {}
        return int(entry.get("anzahl") or 0) if entry.get("tag") == self.today() else 0

    def _bump(self, ident: str):
        self.data["versuche"][ident] = {"tag": self.today(), "anzahl": self._count(ident) + 1}

    # -- Abholen ------------------------------------------------------------
    def collect(self):
        """Offene Stapel einmal je Prozess abfragen; fertige Ergebnisse übernehmen und ins Kostenbuch schreiben."""
        if self.collected or not self.key:
            return
        self.collected = True
        changed = False
        for batch_id, info in list(self.data["stapel"].items()):
            if info.get("status") != "offen":
                continue
            sent = _parse(info.get("gesendet_am")) or self.clock()
            try:
                batch = self.client().messages.batches.retrieve(batch_id)
                status = getattr(batch, "processing_status", None)
            except Exception as exc:  # Netzstörung: beim nächsten Lauf erneut fragen
                print(f"::warning::Stapel {batch_id}: Abfrage gescheitert ({type(exc).__name__})", flush=True)
                continue
            age_hours = (self.clock() - sent).total_seconds() / 3600
            if status != "ended":
                if age_hours >= STALE_HOURS + 1:
                    self._fail_batch(batch_id, info, f"Stapel nicht innerhalb von {STALE_HOURS} Stunden fertig (seit {int(age_hours)} Stunden offen)")
                    try:
                        self.client().messages.batches.cancel(batch_id)
                    except Exception:
                        pass
                    changed = True
                continue
            ended = _parse(getattr(batch, "ended_at", None)) or self.clock()
            minutes = round((ended - sent).total_seconds() / 60, 1)
            # Erst ALLE Ergebnisse herunterladen, dann übernehmen: Bricht der Abruf ab, bleibt der Stapel
            # "offen" und der nächste Lauf lädt ihn vollständig neu (nichts halb übernommen, nichts doppelt gebucht).
            try:
                items = list(self.client().messages.batches.results(batch_id))
            except Exception as exc:
                print(f"::warning::Stapel {batch_id}: Ergebnisse nicht abrufbar ({type(exc).__name__}); "
                      "nächster Lauf versucht es erneut", flush=True)
                continue
            info.update(status="fertig", fertig_am=_iso(ended), dauer_min=minutes)
            self.data["dauer"].append({"stapel": batch_id, "gesendet_am": info.get("gesendet_am"),
                                       "fertig_am": _iso(ended), "minuten": minutes,
                                       "anfragen": info.get("anzahl")})
            print(f"::notice::Claude-Stapel {batch_id} fertig nach {minutes} Minuten "
                  f"({info.get('anzahl')} Anfragen)", flush=True)
            by_custom = {e.get("custom_id"): (d, e) for d, e in self.data["anfragen"].items()
                         if e.get("stapel") == batch_id}
            for item in items:
                found = by_custom.pop(getattr(item, "custom_id", None), None)
                if not found:
                    continue
                digest, entry = found
                result = item.result
                kind = getattr(result, "type", "")
                if kind == "succeeded":
                    message = result.message.model_dump(mode="json")
                    entry.update(status="fertig", antwort=message, fertig_am=_iso(ended), fehler=None)
                    usage = message.get("usage") or {}
                    record_cost(schritt=entry.get("schritt"), lokal=entry.get("lokal"),
                                model=message.get("model") or entry.get("modell"), usage=usage, batch=True,
                                when=ended, workflow=entry.get("workflow"))
                else:
                    detail = kind or "unbekannt"
                    error = getattr(getattr(getattr(result, "error", None), "error", None), "message", "")
                    if error:
                        detail += ": " + str(error)[:200]
                    entry.update(status="fehler", fehler="Claude-Stapel: Anfrage " + detail, fertig_am=_iso(ended))
            for digest, entry in by_custom.values():
                entry.update(status="fehler", fehler="Claude-Stapel: Ergebnis fehlt", fertig_am=_iso(ended))
            changed = True
        if changed:
            self.save()

    def _fail_batch(self, batch_id, info, reason):
        info.update(status="abgelaufen", fertig_am=_iso(self.clock()), fehler=reason)
        for entry in self.data["anfragen"].values():
            if entry.get("stapel") == batch_id and entry.get("status") == "offen":
                entry.update(status="fehler", fehler="Claude-Stapel: " + reason, fertig_am=_iso(self.clock()))

    # -- Fragen -------------------------------------------------------------
    def answer(self, key, params, *, schritt, lokal="", variante="", identitaet=None, max_pro_tag=MAX_PRO_TAG,
               ueber_tage=False):
        """Fertige Antwort (dict wie claude_ai.send) oder StapelOffen; ValueError bei Störung/Tagesdeckel."""
        self.key = self.key or key
        self.collect()
        ident = identitaet or ""
        digest = self.digest(params, variante, ident)
        entry = self.data["anfragen"].get(digest)
        label = "/".join(x for x in (schritt, lokal, variante) if x)
        if entry and entry.get("status") == "fertig" and self.usable(entry, ueber_tage):
            entry["zuletzt_genutzt"] = _iso(self.clock())
            entry.setdefault("genutzt_tag", self.today())
            self._dirty = True
            _register_flush()
            return entry["antwort"]
        queued = {item[0] for item in self.queue}
        if entry and (entry.get("status") == "offen" or digest in queued):
            raise StapelOffen(f"{label}: Claude-Stapel läuft (seit {entry.get('gesendet_am') or 'jetzt'})")
        counter = "eingabe|" + (ident or digest)
        if self._count(counter) >= max_pro_tag:
            reason = (entry or {}).get("fehler") or "keine Antwort"
            raise ValueError(f"{label}: heute bereits {self._count(counter)}-mal an Claude geschickt "
                             f"({reason}); neuer Versuch erst morgen oder bei geänderter Karte")
        slot = "platz|" + label
        if self._count(slot) >= MAX_JE_PLATZ:
            raise ValueError(f"{label}: Tagesgrenze von {MAX_JE_PLATZ} Stapel-Anfragen erreicht "
                             "(Eingabe ändert sich ständig)")
        self._bump(counter)
        self._bump(slot)
        custom_id = "h" + digest[:CUSTOM_ID_LEN]
        self.data["anfragen"][digest] = {
            "status": "eingereiht", "custom_id": custom_id, "schritt": schritt, "lokal": lokal,
            "variante": variante, "modell": params.get("model"),
            "workflow": os.environ.get("GITHUB_WORKFLOW") or "lokal",
            "fehler_vorher": (entry or {}).get("fehler")}
        self.queue.append((digest, custom_id, batch_params(params)))
        _register_flush()
        raise StapelOffen(f"{label}: Anfrage in den Claude-Stapel gelegt; Ergebnis im nächsten Lauf")

    def discard(self, params, *, variante="", identitaet=None, reason=""):
        """Gespeicherte Antwort als Fehler markieren (z. B. Ablehnung): Neuer Versuch nur im Tagesdeckel."""
        entry = self.data["anfragen"].get(self.digest(params, variante, identitaet))
        if entry and entry.get("status") == "fertig":
            entry.update(status="fehler", fehler=str(reason)[:200], antwort=None)
            self._dirty = True
            _register_flush()

    def flush(self):
        """Eingereihte Anfragen als EIN Stapel abschicken und Stapel-ID speichern."""
        if not self.queue:
            if getattr(self, "_dirty", False):
                self.save()
            return None
        queue, self.queue = self.queue, []
        requests = [{"custom_id": custom_id, "params": params} for _, custom_id, params in queue]
        try:
            batch = self.client().messages.batches.create(requests=requests)
        except Exception as exc:
            # Nichts gilt als gesendet; der Versuch zählt trotzdem (Tagesdeckel schützt vor Dauerschleifen).
            for digest, _, _ in queue:
                self.data["anfragen"][digest].update(status="fehler", fehler="Stapel nicht angenommen: "
                                                     + type(exc).__name__, fertig_am=_iso(self.clock()))
            self.save()
            print(f"::warning::Claude-Stapel nicht angenommen ({type(exc).__name__}); nächster Lauf versucht es erneut",
                  flush=True)
            return None
        sent = _iso(self.clock())
        self.data["stapel"][batch.id] = {"status": "offen", "gesendet_am": sent, "anzahl": len(queue)}
        for digest, _, _ in queue:
            self.data["anfragen"][digest].update(status="offen", stapel=batch.id, gesendet_am=sent)
        self.save()
        print(f"::notice::Claude-Stapel {batch.id} mit {len(queue)} Anfrage(n) abgeschickt", flush=True)
        return batch.id


_STORE: Store | None = None
_FLUSH_REGISTERED = False


def store() -> Store:
    global _STORE
    if _STORE is None:
        _STORE = Store(state_path())
    return _STORE


def reset(new_store: Store | None = None):
    """Nur für Tests: frischen Zustand setzen."""
    global _STORE
    _STORE = new_store


def _register_flush():
    global _FLUSH_REGISTERED
    if not _FLUSH_REGISTERED:
        atexit.register(flush)
        _FLUSH_REGISTERED = True


def flush():
    if _STORE is not None:
        return _STORE.flush()
    return None


# ---------------------------------------------------------------------------
# Befehle
# ---------------------------------------------------------------------------

def _probe():
    """Echter kleiner Stapel (2 Anfragen, Haiku): abschicken, bis 50 min warten, Dauer und Kosten ausgeben."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import claude_ai
    key = claude_ai.api_key()
    if not key:
        print(claude_ai.missing_key("Der Probestapel"))
        return 1
    schema = {"type": "object", "properties": {"antwort": {"type": "string"}}, "required": ["antwort"],
              "additionalProperties": False}
    probe = Store(state_path().with_name("ai_batches_probe.json"))
    probe.key = key
    probe.collected = True
    stamp = _iso(now_utc())
    for number, text in enumerate(("Übersetze ins Englische: Gebackene Champignons", "Übersetze: Tafelspitz")):
        params = claude_ai.build_params(claude_ai.SIMPLE, "Antworte knapp als JSON.",
                                        [{"role": "user", "content": [claude_ai.text_block(f"{text} ({stamp})")]}],
                                        schema, max_tokens=200)
        try:
            probe.answer(key, params, schritt="probe", variante=str(number))
        except StapelOffen:
            pass
    batch_id = probe.flush()
    if not batch_id:
        return 1
    started = time.monotonic()
    while time.monotonic() - started < 50 * 60:
        time.sleep(30)
        probe.collected = False
        probe.collect()
        if probe.data["stapel"][batch_id]["status"] != "offen":
            break
    info = probe.data["stapel"][batch_id]
    usd = sum(estimate_usd(e["antwort"].get("model"), e["antwort"].get("usage") or {}, batch=True)
              for e in probe.data["anfragen"].values() if e.get("status") == "fertig")
    print(json.dumps({"stapel": batch_id, "status": info.get("status"), "dauer_min": info.get("dauer_min"),
                      "usd_geschaetzt": round(usd, 6)}, ensure_ascii=False))
    probe.path.unlink(missing_ok=True)
    return 0 if info.get("status") == "fertig" else 1


# Zusatzaudit ohne Einfluss auf die Veröffentlichung: Dafür lohnt kein eigener Folgelauf.
OHNE_FOLGELAUF = {"html_ai"}


def blocking_batches(data: dict) -> list[str]:
    """Offene Stapel, auf deren Ergebnis eine Karte wartet (Lesung oder Freigabeprüfung)."""
    needed = {entry.get("stapel") for entry in data.get("anfragen", {}).values()
              if entry.get("status") == "offen" and entry.get("schritt") not in OHNE_FOLGELAUF}
    return sorted(batch_id for batch_id, info in data.get("stapel", {}).items()
                  if info.get("status") == "offen" and batch_id in needed)


def follow_up(minutes: float, *, key: str, data: dict, client, sleep=time.sleep, clock=time.monotonic) -> bool:
    """Wartet, bis die offenen Stapel fertig sind. True: Ein Folgelauf soll die Ergebnisse abholen.

    Liest nur; Ergebnisse, Kosten und Zustand übernimmt der Folgelauf. Ist nach ``minutes`` noch etwas offen, lohnt
    der Folgelauf trotzdem: Er wartet erneut (die Zahl der Folgeläufe begrenzt der Workflow).
    """
    waiting = blocking_batches(data)
    if not waiting or not key:
        return False
    print("Warte auf Claude-Stapel: " + ", ".join(waiting), flush=True)
    end = clock() + minutes * 60
    while waiting and clock() < end:
        sleep(20)
        for batch_id in list(waiting):
            try:
                if getattr(client.messages.batches.retrieve(batch_id), "processing_status", None) == "ended":
                    waiting.remove(batch_id)
            except Exception as exc:  # Netzstörung: weiter warten
                print(f"Stapel {batch_id}: Abfrage gescheitert ({type(exc).__name__})", flush=True)
    print("Noch offen: " + ", ".join(waiting) if waiting else "Alle Stapel fertig", flush=True)
    return True


def main(argv):
    if argv[:1] == ["folgelauf"]:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import claude_ai
        probe = Store(state_path())
        probe.key = claude_ai.api_key()
        needed = blocking_batches(probe.data) and probe.key
        return 0 if needed and follow_up(float(argv[1]) if len(argv) > 1 else 10, key=probe.key, data=probe.data,
                                         client=probe.client()) else 3
    if len(argv) >= 1 and argv[0] == "summe":
        month = argv[1] if len(argv) > 1 else now_utc().strftime("%Y-%m")
        summary = month_summary(month)
        print(f"Claude-API {summary['monat']}: {summary['aufrufe']} Aufrufe, geschätzt {summary['usd']:.2f} $")
        for label, part in sorted(summary["je_schritt"].items(), key=lambda x: -x[1]["usd"]):
            print(f"  {label}: {part['aufrufe']} Aufrufe, {part['usd']:.2f} $")
        state = Store(state_path()).data
        durations = sorted(x["minuten"] for x in state["dauer"] if x.get("minuten") is not None)
        if durations:
            print(f"Stapeldauer (letzte {len(durations)}): Median {durations[len(durations)//2]} min, "
                  f"längste {durations[-1]} min")
        return 0
    if argv[:1] == ["probe"]:
        return _probe()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
