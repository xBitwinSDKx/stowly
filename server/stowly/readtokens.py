"""Lese-Zugänge für andere Programme (seit 0.8.0; docs/plan-0.8.md, Teil 6).

Ein Lese-Zugang ist nie ein Gerät: Er darf nur lesen, nur unter ``/api/read/v1/``, und je Art nur dort
(``api`` für ``expiring``, ``calendar`` für das Kalender-Abo). Ein Geräte- oder der Sensor-Token gilt dort
nicht, ein Lese-Schlüssel nirgends sonst (``auth.device_for_token`` sucht nur unter den Geräten).

* **Schlüssel:** 32 Zufallsbytes, URL-sicher (``auth.new_token``), nur in der Antwort auf das Anlegen. In
  ``read_tokens`` steht nur seine SHA-256. Kein Log, kein Ereignis und keine andere Antwort nennt ihn.
* **Verwalten** braucht ein Geräte-Token; höchstens ``LIMITS["read_tokens"]`` gültige Zugänge. Gelöscht
  wird nie physisch, und ein gelöschter gilt sofort nicht mehr. Ein gesperrtes Gerät beendet keinen Zugang.
* **Ereignisse** ``read_token.created`` und ``read_token.deleted`` mit Name und Art, nie dem Schlüssel.
* **Zuletzt benutzt** schreibt ein Abruf höchstens etwa einmal je Minute und Zugang.
* **Bremse** (``ReadGuard``, im Arbeitsspeicher, ``app.state.read_guard``): ``READ_RATE_PER_MIN`` Abrufe je
  Zugang in einem gleitenden Fenster von einer Minute. Es zählen nur Abrufe mit gültigem Zugang; ein
  unbekannter Schlüssel sperrt nichts, auch nicht die Anmeldung (``app.state.login_guard``).
* **Zurückspielen** (``restore.py``): Die Zugänge gehören zur laufenden Datenbank wie die Geräte; die einer
  Sicherung gelten nie, außer beim ersten Start mit dem Passwort der Sicherung.
"""

import math
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from stowly import auth, db, events
from stowly.contract import ids, timeutil
from stowly.contract.api import READ_RATE_PER_MIN, ErrorCode, ReadTokenKind
from stowly.contract.limits import LIMITS
from stowly.errors import ApiError

ENTITY = "read_token"
EXPIRING_PATH = "/api/read/v1/expiring"
CALENDAR_PREFIX = "/api/read/v1/calendar/"
# „Zuletzt benutzt" wird höchstens so oft fortgeschrieben.
LAST_USED_INTERVAL_S = 60
WINDOW_S = 60.0

NOT_FOUND = "Diesen Lese-Zugang gibt es nicht (mehr)."


def too_many(limit: int) -> str:
    return f"Es gibt schon {limit} Lese-Zugänge. Bitte erst einen löschen."


def path_for(kind: ReadTokenKind, secret: str) -> str:
    """Wo ein Zugang gilt, ohne Ursprung: der Kalender mit dem Schlüssel in der Adresse."""
    if kind is ReadTokenKind.CALENDAR:
        return f"{CALENDAR_PREFIX}{secret}.ics"
    return EXPIRING_PATH


# Der Name des Geräts von heute, sonst der von damals: Ein umbenanntes Gerät heißt in der Liste, wie es
# jetzt heißt; eines aus einer anderen Datenbank (Zurückspielen) behält seinen Namen.
_SELECT = (
    "SELECT t.id, t.name, t.kind, t.created_at, t.created_by_id, t.last_used_at, t.deleted_at, "
    "COALESCE(d.name, t.created_by_name) AS created_by FROM read_tokens t "
    "LEFT JOIN devices d ON d.id = t.created_by_id"
)


def view(row: sqlite3.Row) -> dict[str, Any]:
    """``ReadToken``: ohne Schlüssel und ohne Hash."""
    created_by_id = row["created_by_id"]
    return {
        "id": row["id"],
        "name": row["name"],
        "kind": row["kind"],
        "created_at": row["created_at"],
        "created_by": row["created_by"],
        "created_by_id": created_by_id
        if isinstance(created_by_id, str) and ids.is_uuid(created_by_id)
        else None,
        "last_used_at": row["last_used_at"],
    }


def listing(con: sqlite3.Connection) -> dict[str, Any]:
    """``ReadTokenList``: die gültigen Zugänge, neueste zuerst."""
    rows = con.execute(
        f"{_SELECT} WHERE t.deleted_at IS NULL ORDER BY t.created_at DESC, t.rowid DESC"
    ).fetchall()
    return {"tokens": [view(row) for row in rows], "limit": LIMITS["read_tokens"]}


def _event(con: sqlite3.Connection, type_: str, row: sqlite3.Row, *, by: str, now: str) -> None:
    events.record(
        con,
        at=now,
        recorded_at=now,
        device_id=by,
        type=type_,
        entity=ENTITY,
        entity_id=row["id"],
        data={"name": row["name"], "kind": row["kind"]},
    )


def create(con: sqlite3.Connection, *, name: str, kind: ReadTokenKind, device: sqlite3.Row) -> dict[str, Any]:
    """Legt einen Zugang an; ``ReadTokenCreated`` mit dem Schlüssel, den es nur hier gibt. 409 ``conflict``,
    wenn es schon ``LIMITS["read_tokens"]`` gültige gibt."""
    limit = LIMITS["read_tokens"]
    secret = auth.new_token()
    token_id = ids.new_uuid()
    now = timeutil.now()
    with db.transaction(con):
        live = con.execute("SELECT COUNT(*) FROM read_tokens WHERE deleted_at IS NULL").fetchone()[0]
        if live >= limit:
            raise ApiError(409, ErrorCode.CONFLICT, too_many(limit), {"limit": limit})
        con.execute(
            "INSERT INTO read_tokens (id, name, kind, token_hash, created_at, created_by_id, created_by_name) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (token_id, name, kind.value, auth.hash_token(secret), now, device["id"], device["name"]),
        )
        row = con.execute(f"{_SELECT} WHERE t.id = ?", (token_id,)).fetchone()
        _event(con, "read_token.created", row, by=device["id"], now=now)
    return {"token": view(row), "secret": secret, "path": path_for(kind, secret)}


def delete(con: sqlite3.Connection, token_id: str, *, device_id: str) -> bool:
    """Löscht einen Zugang; er gilt sofort nicht mehr. ``False``, wenn es ihn nicht (mehr) gibt."""
    now = timeutil.now()
    with db.transaction(con):
        row = con.execute(f"{_SELECT} WHERE t.id = ? AND t.deleted_at IS NULL", (token_id,)).fetchone()
        if row is None:
            return False
        con.execute("UPDATE read_tokens SET deleted_at = ? WHERE id = ?", (now, token_id))
        _event(con, "read_token.deleted", row, by=device_id, now=now)
    return True


def find(con: sqlite3.Connection, secret: str, kind: ReadTokenKind) -> sqlite3.Row | None:
    """Der gültige Zugang dieser Art zu einem Schlüssel; ``None`` bei allem anderen."""
    return con.execute(
        "SELECT id, name, kind FROM read_tokens WHERE token_hash = ? AND kind = ? AND deleted_at IS NULL",
        (auth.hash_token(secret), kind.value),
    ).fetchone()


def touch(con: sqlite3.Connection, token_id: str, now: str) -> None:
    """Schreibt „zuletzt benutzt", höchstens etwa einmal je Minute: Ein Abruf je Sekunde schriebe sonst
    ständig in die Datenbank."""
    before = timeutil.format_timestamp(
        timeutil.parse_timestamp(now) - timedelta(seconds=LAST_USED_INTERVAL_S)
    )
    with db.transaction(con):
        con.execute(
            "UPDATE read_tokens SET last_used_at = ? WHERE id = ? AND (last_used_at IS NULL OR last_used_at <= ?)",
            (now, token_id, before),
        )


class ReadGuard:
    """Bremse der Lese-Schnittstelle: höchstens ``limit`` Abrufe je Zugang in einem gleitenden Fenster von
    ``WINDOW_S`` Sekunden, im Arbeitsspeicher wie ``auth.LoginGuard``.

    Gezählt wird je Zugang und nur, was zugelassen wurde: Ein abgewiesener Abruf verlängert die Sperre nicht,
    und ein Zugang bremst keinen anderen. Der Stand beginnt mit dem Start des Servers neu.
    """

    def __init__(self, limit: int = READ_RATE_PER_MIN, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit
        self.clock = clock
        self._seen: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def admit(self, token_id: str) -> int | None:
        """Lässt einen Abruf zu (``None``) oder nennt die Sekunden, bis der nächste geht (mindestens 1)."""
        with self._lock:
            now = self.clock()
            seen = self._seen.setdefault(token_id, deque())
            while seen and seen[0] <= now - WINDOW_S:
                seen.popleft()
            if len(seen) >= self.limit:
                return max(1, math.ceil(seen[0] + WINDOW_S - now))
            seen.append(now)
            self._forget(now)
            return None

    def _forget(self, now: float) -> None:
        """Vergisst Zugänge ohne Abruf im Fenster, damit gelöschte nicht ewig Platz belegen."""
        if len(self._seen) <= 2 * LIMITS["read_tokens"]:
            return
        for token_id in [key for key, seen in self._seen.items() if not seen or seen[-1] <= now - WINDOW_S]:
            del self._seen[token_id]
