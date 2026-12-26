"""Lese-Schnittstelle für andere Programme (seit 0.8.0; docs/plan-0.8.md, Teil 6).

Was läuft ab und wo liegt es: als JSON für Homepage, Home Assistant, Node-RED und Skripte (``/expiring``)
und als Kalender-Abo (``/calendar/<schlüssel>.ics``). Es gilt nur ein Lese-Zugang der passenden Art
(``/api/read-tokens``), kein Geräte- und kein Sensor-Token. Jede Antwort trägt ``Cache-Control: no-store``,
auch ein Fehler. CORS gibt es nicht: Die Programme fragen von ihrem Server aus, nicht im Browser.

Pfade, Parameter, Antworten und Beschreibungen sind Vertrag (``docs/openapi.json``). Der Zugang kommt deshalb
über Abhängigkeiten, die nur ``Request`` und die Datenbank lesen (wie ``deps.current_device``): Sie laufen vor
der Prüfung der Parameter, also gilt 401 bzw. 404, dann 429, dann 422. Die Regeln stehen in
``stowly/readtokens.py``, ``stowly/expiring.py`` und ``stowly/calendar.py``.
"""

import sqlite3
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from stowly import auth, calendar, expiring, readtokens
from stowly.api.deps import Db, get_settings, unauthorized
from stowly.contract.api import ErrorCode, ReadExpiredFilter, ReadExpiring, ReadTokenKind
from stowly.contract.limits import LIMITS
from stowly.contract.timeutil import format_timestamp
from stowly.errors import ApiError

router = APIRouter(prefix="/read/v1", tags=["read"])

_CALENDAR_RESPONSES = {200: {"content": {"text/calendar": {}}}}
# Ohne den Schlüssel: Er steht in der Adresse, und die Antwort könnte in einem Log landen.
NO_CALENDAR = "Diese Kalender-Adresse gilt nicht (mehr)."


def too_often(seconds: int) -> str:
    return f"Zu viele Abrufe mit diesem Zugang. Bitte in {seconds} Sekunden erneut versuchen."


def server_now() -> datetime:
    """Die Serveruhr für „heute" und ``updated_at``. Eigene Funktion, damit Tests sie anhalten können."""
    return datetime.now(UTC)


def _admit(request: Request, con: sqlite3.Connection, token: sqlite3.Row) -> sqlite3.Row:
    """Die Bremse je Zugang (``app.state.read_guard``), dann „zuletzt benutzt". Erst ein gültiger Zugang
    zählt: 401 und 404 kommen nie bis hierher."""
    guard: readtokens.ReadGuard = request.app.state.read_guard
    wait = guard.admit(token["id"])
    if wait is not None:
        raise ApiError(
            429, ErrorCode.RATE_LIMITED, too_often(wait), {"retry_after_s": wait}, {"Retry-After": str(wait)}
        )
    readtokens.touch(con, token["id"], format_timestamp(server_now()))
    return token


def api_reader(request: Request, con: Db) -> sqlite3.Row:
    """Ein Lese-Zugang der Art api aus ``Authorization: Bearer``; 401 bei allem anderen, auch bei einem
    Geräte-, dem Sensor- oder einem Kalender-Schlüssel."""
    secret = auth.bearer_token(request.headers.get("authorization"))
    token = None if secret is None else readtokens.find(con, secret, ReadTokenKind.API)
    if token is None:
        raise unauthorized()
    return _admit(request, con, token)


def calendar_reader(request: Request, con: Db) -> sqlite3.Row:
    """Ein Lese-Zugang der Art calendar aus der Adresse; 404 bei allem anderen, ohne den Schlüssel zu
    nennen."""
    key = request.path_params.get("key")
    token = readtokens.find(con, key, ReadTokenKind.CALENDAR) if isinstance(key, str) and key else None
    if token is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, NO_CALENDAR)
    return _admit(request, con, token)


ApiReader = Annotated[sqlite3.Row, Depends(api_reader)]
CalendarReader = Annotated[sqlite3.Row, Depends(calendar_reader)]


@router.get("/expiring", operation_id="read_expiring", response_model=ReadExpiring)
def read_expiring(
    days: Annotated[
        int | None,
        Query(
            ge=0,
            le=LIMITS["warn_days"],
            description=(
                "Bis so viele Tage nach heute; 0 = nur heute. Ohne days gilt die Vorlaufzeit je Produkt, "
                "wie auf der Seite Warnungen."
            ),
        ),
    ] = None,
    expired: Annotated[
        ReadExpiredFilter,
        Query(
            description="Abgelaufenes einschließen (include, Vorgabe), weglassen (exclude) oder nur das (only)."
        ),
    ] = ReadExpiredFilter.INCLUDE,
    zone: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=LIMITS["zone_name"],
            description=(
                "Nur diese Zone: ihre Kennung oder ihr Name. Eine gelöschte Kennung führt zu der Zone, in "
                "die ihre Packungen gingen; eine unbekannte ergibt 400. Ein Name gilt für alle lebenden Zonen "
                "dieses Namens (verglichen nach NFC, ohne Leerraum am Rand, ohne Unterschied zwischen Groß und "
                "Klein); keine ergibt 400."
            ),
        ),
    ] = None,
    *,
    reader: ApiReader,
    request: Request,
    con: Db,
) -> ReadExpiring:
    """Was bald abläuft und was abgelaufen ist, je Produkt, MHD und Zone, mit den Packungs-IDs.

    Mit einem Lese-Zugang der Art api als ``Authorization: Bearer``, sonst 401. Höchstens READ_RATE_PER_MIN
    Abrufe je Minute und Zugang, sonst 429 mit ``Retry-After``.
    """
    settings = get_settings(request)
    found = expiring.build(
        con,
        settings.tz,
        settings.timezone,
        server_now(),
        days=days,
        expired=expired,
        zone=zone,
        recalled=len(request.app.state.recalls.open_packages(con)),
    )
    return ReadExpiring.model_validate(found)


@router.get(
    "/calendar/{key}.ics",
    operation_id="read_calendar",
    response_class=Response,
    responses=_CALENDAR_RESPONSES,
)
def read_calendar(
    key: Annotated[str, Path(min_length=1, max_length=100)],
    reader: CalendarReader,
    request: Request,
    con: Db,
) -> Response:
    """Das Kalender-Abo (iCal, RFC 5545): je Produkt und MHD ein ganztägiger Termin, die Zonen als Ort.

    Der Schlüssel eines Lese-Zugangs der Art calendar steht in der Adresse, denn Kalender senden keine
    Kopfzeilen; 404 bei einem unbekannten. Höchstens READ_CALENDAR_MAX Termine und READ_RATE_PER_MIN Abrufe
    je Minute und Zugang, sonst 429 mit ``Retry-After``. Das Zugriffslog von Stowly zeigt den Schlüssel nicht.
    """
    settings = get_settings(request)
    return Response(content=calendar.build(con, settings.tz, server_now()), media_type=calendar.MEDIA_TYPE)
