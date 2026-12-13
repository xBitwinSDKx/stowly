"""Lese-Zugänge für andere Programme anlegen, auflisten und löschen (seit 0.8.0; docs/plan-0.8.md, Teil 6).

Jedes angemeldete Gerät darf das, wie bei den Geräten. Ein Zugang gilt nur zum Lesen unter /api/read/v1/
(``stowly.api.read``), und je Art nur dort. Gespeichert wird nur die SHA-256 seines Schlüssels; gelöscht gilt
er sofort nicht mehr.

Stand Runde 0: Pfade und Modelle stehen fest (Vertrag); die Umsetzung folgt.
"""

from fastapi import APIRouter

from stowly.api.deps import CurrentDevice
from stowly.contract.api import ErrorCode, ReadTokenCreate, ReadTokenCreated, ReadTokenList
from stowly.errors import ApiError

router = APIRouter(prefix="/read-tokens", tags=["read-tokens"])

NOT_YET = "Lese-Zugänge gibt es noch nicht."


@router.get("", operation_id="list_read_tokens", response_model=ReadTokenList)
def list_read_tokens(device: CurrentDevice) -> dict:
    raise ApiError(501, ErrorCode.NOT_IMPLEMENTED, NOT_YET)


@router.post("", operation_id="create_read_token", response_model=ReadTokenCreated, status_code=201)
def create_read_token(body: ReadTokenCreate, device: CurrentDevice) -> dict:
    """Legt einen Zugang an; 409 ``conflict``, wenn es schon LIMITS.read_tokens sind."""
    raise ApiError(501, ErrorCode.NOT_IMPLEMENTED, NOT_YET)


@router.delete("/{token_id}", operation_id="delete_read_token", status_code=204)
def delete_read_token(token_id: str, device: CurrentDevice) -> None:
    """Löscht einen Zugang; er gilt sofort nicht mehr. 404, wenn es ihn nicht (mehr) gibt."""
    raise ApiError(501, ErrorCode.NOT_IMPLEMENTED, NOT_YET)
