"""Lese-Zugänge für andere Programme anlegen, auflisten und löschen (seit 0.8.0; docs/plan-0.8.md, Teil 6).

Jedes angemeldete Gerät darf das, wie bei den Geräten. Ein Zugang gilt nur zum Lesen unter /api/read/v1/
(``stowly.api.read``), und je Art nur dort. Gespeichert wird nur die SHA-256 seines Schlüssels; gelöscht gilt
er sofort nicht mehr. Jede Antwort trägt ``Cache-Control: no-store``, auch jeder Fehler (``errors.NO_STORE_PATHS``).

Pfade, Modelle und Beschreibungen sind Vertrag (``docs/openapi.json``); die Regeln stehen in
``stowly/readtokens.py``.
"""

from fastapi import APIRouter

from stowly import readtokens
from stowly.api.deps import CurrentDevice, Db
from stowly.contract.api import ErrorCode, ReadTokenCreate, ReadTokenCreated, ReadTokenList
from stowly.errors import ApiError

router = APIRouter(prefix="/read-tokens", tags=["read-tokens"])


@router.get("", operation_id="list_read_tokens", response_model=ReadTokenList)
def list_read_tokens(device: CurrentDevice, con: Db) -> dict:
    return readtokens.listing(con)


@router.post("", operation_id="create_read_token", response_model=ReadTokenCreated, status_code=201)
def create_read_token(body: ReadTokenCreate, device: CurrentDevice, con: Db) -> dict:
    """Legt einen Zugang an; 409 ``conflict``, wenn es schon LIMITS.read_tokens sind."""
    return readtokens.create(con, name=body.name, kind=body.kind, device=device)


@router.delete("/{token_id}", operation_id="delete_read_token", status_code=204)
def delete_read_token(token_id: str, device: CurrentDevice, con: Db) -> None:
    """Löscht einen Zugang; er gilt sofort nicht mehr. 404, wenn es ihn nicht (mehr) gibt."""
    if not readtokens.delete(con, token_id, device_id=device["id"]):
        raise ApiError(404, ErrorCode.NOT_FOUND, readtokens.NOT_FOUND)
