"""Lese-Schnittstelle für andere Programme (seit 0.8.0; docs/plan-0.8.md, Teil 6).

Was läuft ab und wo liegt es: als JSON für Homepage, Home Assistant, Node-RED und Skripte (``/expiring``)
und als Kalender-Abo (``/calendar/<schlüssel>.ics``). Es gilt nur ein Lese-Zugang der passenden Art
(``/api/read-tokens``), kein Geräte- und kein Sensor-Token. Jede Antwort trägt ``Cache-Control: no-store``,
auch ein Fehler. CORS gibt es nicht: Die Programme fragen von ihrem Server aus, nicht im Browser.

Stand Runde 0: Pfade, Parameter und Antworten stehen fest (Vertrag); die Umsetzung folgt.
"""

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from stowly.contract.api import ErrorCode, ReadExpiredFilter, ReadExpiring
from stowly.contract.limits import LIMITS
from stowly.errors import ApiError

router = APIRouter(prefix="/read/v1", tags=["read"])

NOT_YET = "Die Lese-Schnittstelle ist noch nicht fertig."
_CALENDAR_RESPONSES = {200: {"content": {"text/calendar": {}}}}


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
) -> ReadExpiring:
    """Was bald abläuft und was abgelaufen ist, je Produkt, MHD und Zone, mit den Packungs-IDs.

    Mit einem Lese-Zugang der Art api als ``Authorization: Bearer``, sonst 401. Höchstens READ_RATE_PER_MIN
    Abrufe je Minute und Zugang, sonst 429 mit ``Retry-After``.
    """
    raise ApiError(501, ErrorCode.NOT_IMPLEMENTED, NOT_YET)


@router.get(
    "/calendar/{key}.ics",
    operation_id="read_calendar",
    response_class=Response,
    responses=_CALENDAR_RESPONSES,
)
def read_calendar(key: Annotated[str, Path(min_length=1, max_length=100)]) -> Response:
    """Das Kalender-Abo (iCal, RFC 5545): je Produkt und MHD ein ganztägiger Termin, die Zonen als Ort.

    Der Schlüssel eines Lese-Zugangs der Art calendar steht in der Adresse, denn Kalender senden keine
    Kopfzeilen; 404 bei einem unbekannten. Höchstens READ_CALENDAR_MAX Termine und READ_RATE_PER_MIN Abrufe
    je Minute und Zugang, sonst 429 mit ``Retry-After``. Das Zugriffslog von Stowly zeigt den Schlüssel nicht.
    """
    raise ApiError(501, ErrorCode.NOT_IMPLEMENTED, NOT_YET)
