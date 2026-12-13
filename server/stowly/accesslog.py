"""Das Zugriffslog ohne den Schlüssel des Kalender-Abos (seit 0.8.0; docs/plan-0.8.md, Teil 6).

Kalender senden keine Kopfzeilen; der Schlüssel eines Lese-Zugangs der Art calendar steht darum in der Adresse
(``/api/read/v1/calendar/<schlüssel>.ics``). uvicorn schriebe ihn mit jedem Abruf ins Zugriffslog. Ein Filter
ersetzt dort alles ab ``/api/read/v1/calendar/`` bis zum Ende (Pfad samt Query) durch
``/api/read/v1/calendar/…``, bei jedem Status und jeder Methode.

* **Am Logger, nicht am Handler:** ``uvicorn.Config`` richtet das Logging mit ``logging.config.dictConfig``
  neu ein und ersetzt dabei die Handler, die Filter eines Loggers aber nicht. So gilt er nach jedem neuen
  Listener (Neustart im selben Prozess, ``__main__``), für den HTTPS-Listener und in der Hilfeseite
  (``rescue.py``). ``install`` darf beliebig oft laufen.
* **Zwei Logger:** ``uvicorn.access`` (eine Zeile je Anfrage) und ``uvicorn.asgi``: Mit ``--log-level trace``
  schreibt uvicorn dort den ganzen Scope samt ``path``, ``raw_path`` und ``query_string``.
* Im Log eines Reverse Proxy davor steht der Schlüssel trotzdem; das sagt die Anleitung.

Bewusst ohne Abhängigkeiten außer der Standardbibliothek: Auch die Hilfeseite bei unbeschreibbarem
Datenordner nutzt ihn.
"""

import logging
import re
from collections.abc import Mapping
from typing import Any

LOGGERS = ("uvicorn.access", "uvicorn.asgi")
HIDDEN = "/api/read/v1/calendar/…"
# Auch mit doppelten Schrägstrichen oder anderer Schreibweise: Die Route trifft das nicht, der Schlüssel
# stünde aber trotzdem im Log.
_CALENDAR = re.compile(r"/+api/+read/+v1/+calendar/", re.IGNORECASE)
_CALENDAR_BYTES = re.compile(rb"/+api/+read/+v1/+calendar/", re.IGNORECASE)


def hide(text: str) -> str:
    """Der Text bis vor ``/api/read/v1/calendar/``, dann ``HIDDEN``; ohne diesen Pfad unverändert."""
    match = _CALENDAR.search(text)
    return text if match is None else text[: match.start()] + HIDDEN


def _hide_scope(scope: Mapping[str, Any]) -> Mapping[str, Any]:
    """Der Scope, den uvicorn im Modus trace protokolliert: Pfad, roher Pfad und Query ohne den Schlüssel."""
    path = scope.get("path")
    raw = scope.get("raw_path")
    hit = (isinstance(path, str) and _CALENDAR.search(path) is not None) or (
        isinstance(raw, (bytes, bytearray)) and _CALENDAR_BYTES.search(raw) is not None
    )
    if not hit:
        return scope
    hidden = dict(scope)
    hidden["path"] = HIDDEN
    if "raw_path" in hidden:
        hidden["raw_path"] = HIDDEN.encode("utf-8")
    if "query_string" in hidden:
        hidden["query_string"] = b""
    return hidden


def _hidden(value: Any) -> Any:
    if isinstance(value, str):
        return hide(value)
    if isinstance(value, Mapping):
        return _hide_scope(value)
    return value


class HideCalendarKey(logging.Filter):
    """Ersetzt den Schlüssel in den Argumenten einer Meldung (``record.args``); die Meldung bleibt. Ein
    einzelnes Mapping als Argument macht ``logging`` selbst zu ``record.args``."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and record.args:
            record.args = tuple(_hidden(value) for value in record.args)
        elif isinstance(record.args, Mapping) and record.args:
            record.args = {key: _hidden(value) for key, value in _hide_scope(record.args).items()}
        return True


def install() -> None:
    """Setzt den Filter an ``uvicorn.access`` und ``uvicorn.asgi``, je höchstens einmal."""
    for name in LOGGERS:
        logger = logging.getLogger(name)
        if not any(isinstance(existing, HideCalendarKey) for existing in logger.filters):
            logger.addFilter(HideCalendarKey())
