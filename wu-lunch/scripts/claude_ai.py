"""Gemeinsamer Zugang zur Claude API (Anthropic) für alle KI-Schritte von WU Food.

Eine Stelle für Modellwahl, Schlüssel, Prompt-Caching und Fehlermeldungen:

* ``HARD`` ("schwierig") für alles, was Karten liest oder prüft: PDFs, Bilder, HTML-Karten,
  Reparaturen und die Plausibilitätsprüfung vor der Freigabe (Qualität hat Vorrang),
* ``SIMPLE`` ("einfach") nur dort, wo es nachweislich gleich gut ist: Übersetzung ins Englische
  (Vergleich an echten Gerichten am 6.12.2026).

Die gleichbleibenden Anweisungen (System-Prompt) werden gecacht; auf Wunsch auch die
Originalquellen der ersten Nachricht, damit eine Korrekturrunde sie billig wiederverwendet.
Seit 14.12.2026 gehen alle Anfragen der Workflows als Message Batch (halber Preis, ``CLAUDE_STAPEL=an``):
``ask_json``/``answer`` liefern dann eine fertige Antwort aus dem Stapel oder werfen ``StapelOffen``
(Anfrage liegt im Stapel, nächster Lauf holt sie ab). Details in ai_stapel.py.

Der Schlüssel kommt ausschließlich aus dem GitHub-Secret ANTHROPIC_API_KEY und erscheint nie
in Meldungen oder Protokollen.
"""
from __future__ import annotations

import base64
import contextlib
import copy
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ai_stapel  # noqa: E402  (Message Batches, Kostenbuch, Tagesdeckel)
from ai_stapel import StapelOffen  # noqa: E402,F401  (Aufrufer fangen sie über claude_ai ab)

MODELS = json.loads((Path(__file__).resolve().parent / "ai-models.json").read_text(encoding="utf-8"))
SIMPLE = MODELS["einfach"]
HARD = MODELS["schwierig"]
ALLOWED_MODELS = {SIMPLE, HARD}
SECRET_NAME = "ANTHROPIC_API_KEY"
BASE_URL = "https://api.anthropic.com"
# Denktiefe: Übersetzung knapp, Karten gründlich, aber nicht maximal (Kosten).
EFFORT = {SIMPLE: "low", HARD: "medium"}
# Das Modell denkt vor der Antwort; dieser Puffer kommt zur gewünschten Antwortlänge dazu.
THINKING_HEADROOM = 8000
# Lehnt das schwierige Modell eine Anfrage ab, beantwortet sie der Dienst selbst mit einem Ersatzmodell.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
CACHE = {"type": "ephemeral"}


def api_key(environ=None) -> str:
    """Schlüssel aus dem Secret; leerer Text, wenn er fehlt."""
    return (environ if environ is not None else os.environ).get(SECRET_NAME, "").strip()


def missing_key(step: str) -> str:
    """Verständliche Meldung für den Fall, dass das Secret fehlt."""
    return (f"{SECRET_NAME} fehlt: {step} braucht die Claude API. Der Eigentümer legt den Schlüssel unter "
            "GitHub → Settings → Secrets and variables → Actions als Repository Secret an.")


def text_block(text: str) -> dict:
    return {"type": "text", "text": text}


def pdf_block(raw: bytes) -> dict:
    return {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                           "data": base64.b64encode(raw).decode()}}


def image_block(raw: bytes, media_type: str = "image/jpeg") -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                        "data": base64.b64encode(raw).decode()}}


UNSUPPORTED = {"minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
               "multipleOf", "minItems", "maxItems", "uniqueItems"}


def json_schema(schema):
    """Schema in die von Claude unterstützte Form bringen.

    Typlisten wie ["string", "null"] werden zu anyOf, nicht unterstützte Grenzen entfallen
    (die Skripte prüfen die Werte ohnehin selbst).
    """
    if isinstance(schema, list):
        return [json_schema(x) for x in schema]
    if not isinstance(schema, dict):
        return schema
    out = {}
    for key, value in schema.items():
        if key in UNSUPPORTED:
            continue
        if key in ("properties", "$defs", "definitions"):
            out[key] = {name: json_schema(sub) for name, sub in value.items()}
        else:
            out[key] = json_schema(value)
    kinds = out.get("type")
    if isinstance(kinds, list):
        if len(kinds) == 1:
            out["type"] = kinds[0]
        else:
            shared = {k: out.pop(k) for k in ("description", "title") if k in out}
            del out["type"]
            branches = [{"type": "null"} if kind == "null" else {**out, "type": kind} for kind in kinds]
            out = {**shared, "anyOf": branches}
    return out


def build_params(model: str, system: str, messages: list, schema: dict, *, max_tokens: int,
                 cache_prefix: bool = False) -> dict:
    if model not in ALLOWED_MODELS:
        raise ValueError(f"Modell nicht auf der Freigabeliste: {model}")
    messages = copy.deepcopy(messages)
    if cache_prefix and messages and isinstance(messages[0].get("content"), list) and messages[0]["content"]:
        messages[0]["content"][-1]["cache_control"] = dict(CACHE)
    params = {
        "model": model,
        "max_tokens": int(max_tokens) + THINKING_HEADROOM,
        "system": [{"type": "text", "text": system, "cache_control": dict(CACHE)}],
        "messages": messages,
        "output_config": {"effort": EFFORT[model],
                          "format": {"type": "json_schema", "schema": json_schema(schema)}},
    }
    if model == HARD:
        params["betas"] = [FALLBACK_BETA]
        params["fallbacks"] = "default"
    return params


def _redact(text: str, key: str) -> str:
    text = str(text)[:300]
    return text.replace(key, "[REDACTED]") if key else text


def send(key: str, params: dict) -> dict:
    """Ein Aufruf über das offizielle Python-SDK; kurze Störungen wiederholt das SDK selbst."""
    import anthropic
    client = anthropic.Anthropic(api_key=key, base_url=BASE_URL, max_retries=4, timeout=600)
    api = client.beta.messages if "betas" in params else client.messages
    try:
        with api.stream(**params) as stream:
            message = stream.get_final_message()
    except anthropic.AuthenticationError as exc:
        raise ValueError(f"Claude API HTTP 401: Anthropic-Schlüssel abgelaufen – neuen Schlüssel ins Secret "
                         f"{SECRET_NAME} eintragen") from exc
    except anthropic.PermissionDeniedError as exc:
        raise ValueError("Claude API HTTP 403: Schlüssel ohne Berechtigung") from exc
    except anthropic.RateLimitError as exc:
        raise ValueError("Claude API HTTP 429: Grenze erreicht, später erneut versuchen") from exc
    except anthropic.APIStatusError as exc:
        raise ValueError(f"Claude API HTTP {exc.status_code}: {_redact(exc.message, key)}") from exc
    except anthropic.APIConnectionError as exc:
        raise ValueError("Claude API nicht erreichbar: " + type(exc).__name__) from exc
    return message.model_dump(mode="json")


KONTEXT = {"schritt": "", "lokal": "", "variante": "", "identitaet": None, "max_pro_tag": ai_stapel.MAX_PRO_TAG,
           "ueber_tage": False}


@contextlib.contextmanager
def kontext(**values):
    """Schritt/Lokal fürs Kostenbuch; ``variante`` trennt bewusst gleiche Anfragen (z. B. zwei unabhängige
    Lesungen); ``identitaet`` ersetzt den Eingabe-Hash; ``max_pro_tag`` ist der Tagesdeckel je Eingabe;
    ``ueber_tage`` lässt eine bereits geprüfte Antwort auch an Folgetagen gelten (siehe ai_stapel.Store.usable)."""
    before = dict(KONTEXT)
    KONTEXT.update(values)
    try:
        yield KONTEXT
    finally:
        KONTEXT.clear()
        KONTEXT.update(before)


def answer(key: str, params: dict) -> dict:
    """Antwort in der Form von ``send``: als Stapel (Workflows) oder direkt (lokal, Pilot, Tests)."""
    context = dict(KONTEXT)
    schritt = context["schritt"] or os.environ.get("WU_SOURCE_STAGE") or "ki"
    if ai_stapel.enabled():
        return ai_stapel.store().answer(key, params, schritt=schritt, lokal=context["lokal"],
                                        variante=context["variante"], identitaet=context["identitaet"],
                                        max_pro_tag=context["max_pro_tag"],
                                        ueber_tage=bool(context.get("ueber_tage")))
    message = send(key, params)
    if os.environ.get("CLAUDE_KOSTENBUCH") or os.environ.get("GITHUB_ACTIONS"):
        # Auch ein Direktaufruf im Workflow kommt ins Kostenbuch (Sparplan Punkt 14, 16.12.2026).
        ai_stapel.record_cost(schritt=schritt, lokal=context["lokal"], model=message.get("model"),
                              usage=message.get("usage") or {}, batch=False)
    return message


def usage_of(answer: dict) -> dict:
    usage = answer.get("usage") or {}
    keys = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    return {"model": answer.get("model"), **{k: usage.get(k) or 0 for k in keys}}


def read_json(answer: dict) -> dict:
    stop = answer.get("stop_reason")
    if stop == "refusal":
        raise ValueError("Claude hat die Antwort abgelehnt")
    if stop == "max_tokens":
        raise ValueError("Modellantwort nicht vollständig (Längengrenze erreicht)")
    text = "".join(block.get("text", "") for block in answer.get("content") or [] if block.get("type") == "text")
    if not text.strip():
        raise ValueError("Claude API hat keinen JSON-Ausgabetext zurückgegeben")
    return json.loads(text)


def ask_json(key: str, model: str, system: str, messages: list, schema: dict, *, max_tokens: int = 8000,
             cache_prefix: bool = False):
    """Strukturierte Antwort (dict) und Verbrauch; wirft ValueError mit deutscher Meldung."""
    if not key:
        raise ValueError(missing_key("Dieser KI-Schritt"))
    params = build_params(model, system, messages, schema, max_tokens=max_tokens, cache_prefix=cache_prefix)
    LAST["params"], LAST["kontext"] = params, dict(KONTEXT)
    reply = answer(key, params)
    try:
        result = read_json(reply)
    except ValueError as exc:
        if ai_stapel.enabled():
            # Unbrauchbare Stapel-Antwort (Ablehnung, abgeschnitten) nicht ewig wiederverwenden:
            # Sie darf im Rahmen des Tagesdeckels neu gefragt werden.
            ai_stapel.store().discard(params, variante=KONTEXT["variante"], identitaet=KONTEXT["identitaet"],
                                      reason=str(exc))
        raise
    return result, usage_of(reply)


LAST = {"params": None, "kontext": {}}


def discard_last(reason: str):
    """Letzte Stapel-Antwort verwerfen (Prüfung nicht bestanden): neuer Versuch im Rahmen des Tagesdeckels."""
    if ai_stapel.enabled() and LAST["params"] is not None:
        context = LAST["kontext"]
        ai_stapel.store().discard(LAST["params"], variante=context.get("variante", ""),
                                  identitaet=context.get("identitaet"), reason=reason)


def collect_pending(calls):
    """Mehrere unabhängige Aufrufe (Funktionen ohne Argumente) in denselben Stapel legen.

    Liefert die Ergebnisse in Reihenfolge; ein anderer Fehler steht als Ausnahme-Objekt an seiner Stelle.
    Fehlt noch eine Antwort, wird erst NACH allen Aufrufen StapelOffen geworfen – so landen alle
    Anfragen im selben Stapel statt nacheinander in mehreren Läufen.
    """
    results, waiting = [], []
    for call in calls:
        try:
            results.append(call())
        except StapelOffen as pending:
            waiting.append(str(pending))
            results.append(None)
        except Exception as exc:  # noqa: BLE001 – der Aufrufer entscheidet
            results.append(exc)
    if waiting:
        raise StapelOffen("; ".join(waiting))
    return results


def fake_answer(payload, *, stop_reason="end_turn", usage=None) -> dict:
    """Antwort in der Form von ``send`` – nur für Tests."""
    return {"model": "test", "stop_reason": stop_reason, "usage": usage or {},
            "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": json.dumps(payload)}]}
