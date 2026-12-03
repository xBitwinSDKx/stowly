"""Bausteine der Server-Tests: eine anhaltbare Serveruhr und nachgespielte Geräte.

Ein ``Device`` verhält sich wie die Web-App gegenüber dem Server: Es meldet sich an,
schickt Befehle mit ``at`` und ``sent_at`` seiner eigenen Uhr und merkt sich ``cursor``,
``dataset_id``, den ID-Vorrat und alle gelieferten Datensätze.
"""

import asyncio
import dataclasses
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from stowly import auth, db, haconfig, serverconfig
from stowly.config import Settings
from stowly.contract import PROTOCOL_VERSION, ids
from stowly.contract.timeutil import format_timestamp
from stowly.secretstore import HA_SENSOR_TOKEN, HA_TOKEN, SecretStore

TEST_PASSWORD = "test-passwort"


def store_password(settings: Settings, password: str = TEST_PASSWORD) -> None:
    """Legt die Datenbank an, falls es sie nicht gibt, und speichert ``password`` als Hash, ohne Ereignis: So
    hat der Haushalt sein Passwort schon, bevor der Server startet, wie nach der Einrichtung in der App."""
    db.initialise(settings.database_path)
    con = db.connect(settings.database_path)
    try:
        with db.transaction(con):
            con.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (auth.PASSWORD_HASH, auth.hash_password(password)),
            )
    finally:
        con.close()


def store_server_config(settings: Settings, **values: Any) -> None:
    """Trägt Einstellungen des Servers ein, wie die App sie setzt (etwa ``push_contact``, ``update_enabled``,
    ``backup_time``), ohne Ereignis; ``None`` entfernt einen Schlüssel, ``backup_recipients`` ist eine Liste
    öffentlicher Schlüssel. Legt die Datenbank an, falls es sie nicht gibt. Der Server liest die Werte bei
    jedem Einsatz, auch während er läuft."""
    stamp = "2026-11-14T00:00:00.000Z"
    db.initialise(settings.database_path)
    con = db.connect(settings.database_path)
    try:
        with db.transaction(con):
            for key, value in values.items():
                if value is None:
                    serverconfig.delete(con, key)
                    continue
                if key == serverconfig.BACKUP_RECIPIENTS:
                    value = [{"key": recipient, "added_at": stamp} for recipient in value]
                serverconfig.put(con, key, value, now=stamp, by=None)
    finally:
        con.close()


def store_ha(
    settings: Settings,
    *,
    url: str | None = None,
    token: str | None = None,
    entity: str | None = None,
    sensor: str | None = None,
) -> None:
    """Richtet Home Assistant ein, wie die App es tut (stowly/haconfig.py), ohne Ereignis: Adresse und
    To-do-Liste in ``server_config``, der Token von HA an die Adresse gebunden und der Sensor-Token im Speicher
    außerhalb der Datenbank, je mit seinem Merker. Was ``None`` ist, bleibt, wie es ist."""
    stamp = "2026-11-14T00:00:00.000Z"
    store = SecretStore(settings.secrets_dir)
    values: dict[str, Any] = {}
    if url is not None:
        values[haconfig.URL] = url
    if entity is not None:
        values[haconfig.ENTITY] = entity
    if token is not None:
        store.put(HA_TOKEN, {"token": token, "url": url, "set_at": stamp})
        values[haconfig.TOKEN_SET_AT] = stamp
    if sensor is not None:
        store.put(HA_SENSOR_TOKEN, {"token": sensor, "set_at": stamp})
        values[haconfig.SENSOR_SET_AT] = stamp
    store_server_config(settings, **values)


def without_password(settings: Settings) -> Settings:
    """Dieselben Einstellungen mit einem eigenen, leeren Datenordner: ein Server ohne Passwort, offen für das
    erste (``POST /api/setup/password``)."""
    return dataclasses.replace(settings, data_dir=settings.data_dir.parent / "ohne-passwort")


# Exit-Code von ``launch(..., quick=True)``: ``main`` endet, sobald feststeht, womit Stowly liefe, noch vor dem
# Datenordner (conftest.py).
QUICK = 42


@dataclass(frozen=True)
class Launch:
    """Was ``python -m stowly`` im Test tat (``launch`` in conftest.py)."""

    code: int
    # Die Standardfehlerausgabe, Zeile für Zeile.
    lines: tuple[str, ...]
    # Womit der Server liefe; None, wenn der Start vorher endete.
    settings: Settings | None


def named(line: str, prefix: str) -> list[str]:
    """Die Namen einer Zeile ``<prefix>A, B (ein Satz)``, wie der Start sie zur Umgebung schreibt."""
    assert line.startswith(prefix), line
    return line[len(prefix) :].split(" (", 1)[0].split(", ")


# Erfundene Barcodes mit gültiger Prüfziffer.
EAN_A = "4006381333931"
EAN_B = "96385074"
EAN_C = "0036000291452"
EAN_STORE = "2112345678900"  # ladenintern (Präfix 2)


def mount_backups(monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
    """Bindet ``folder`` ein, als sei er ``/backups`` im Container: Der Server findet ihn als Einhängepunkt
    in einer nachgebildeten ``mountinfo`` daneben und legt die Sicherungen dort ab, wenn er beschreibbar ist
    (``serverconfig.backup_folder``)."""
    mountinfo = folder.parent / f"mountinfo-{folder.name}"
    point = folder.as_posix().replace(" ", "\\040")
    mountinfo.write_text(
        "22 1 0:21 / / rw,relatime - overlay overlay rw\n"
        f"30 22 8:1 /volume1/docker/stowly/backups {point} rw,noatime - btrfs /dev/md2 rw\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(serverconfig, "MOUNTED_BACKUPS", folder)
    monkeypatch.setattr(serverconfig, "MOUNTINFO", mountinfo)


class ServerClock:
    """Die Empfangszeit des Servers, angehalten und von Hand vorstellbar."""

    def __init__(self, start: datetime | None = None) -> None:
        start = start or datetime.now(UTC)
        # Auf Millisekunden gekürzt: So lassen sich Zeitstempel im Test genau vorhersagen.
        self.value = start.replace(microsecond=start.microsecond // 1000 * 1000)

    def now(self) -> datetime:
        return self.value

    def advance(self, seconds: float = 0.0, **more: float) -> None:
        self.value += timedelta(seconds=seconds, **more)

    def stamp(self, age_s: float = 0.0) -> str:
        """Der Zeitstempel, den der Server für einen ``age_s`` Sekunden alten Befehl berechnet."""
        return format_timestamp(self.value - timedelta(seconds=age_s))


class Device:
    """Ein angemeldetes Gerät."""

    def __init__(
        self,
        client: TestClient,
        name: str = "Testgerät",
        *,
        clock: ServerClock | None = None,
        clock_offset_s: float = 0.0,
        password: str = TEST_PASSWORD,
    ) -> None:
        self.client = client
        self.clock = clock
        # So viele Sekunden geht die Uhr dieses Geräts vor (negativ: nach).
        self.clock_offset_s = clock_offset_s
        response = client.post("/api/auth/login", json={"password": password, "device_name": name})
        assert response.status_code == 200, response.text
        body = response.json()
        self.token: str = body["token"]
        self.id: str = body["device"]["id"]
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.cursor = 0
        self.dataset_id: str | None = None
        self.pool: list[str] = []
        # Die lokale Kopie: alles, was der Server bisher geliefert hat.
        self.zones: dict[str, dict] = {}
        self.products: dict[str, dict] = {}
        self.packages: dict[str, dict] = {}
        self.printers: dict[str, dict] = {}
        self.printer_status: dict[str, dict] = {}
        self.print_jobs: dict[str, dict] = {}
        self.label_templates: dict[str, dict] = {}
        self.shopping_items: dict[str, dict] = {}
        self.settings: dict | None = None

    # ------------------------------------------------------------------ Zeit

    def now(self) -> datetime:
        base = self.clock.now() if self.clock is not None else datetime.now(UTC)
        return base + timedelta(seconds=self.clock_offset_s)

    def stamp(self, age_s: float = 0.0) -> str:
        """Zeitstempel der Geräteuhr, ``age_s`` Sekunden in der Vergangenheit."""
        return format_timestamp(self.now() - timedelta(seconds=age_s))

    # ------------------------------------------------------------------ Befehle

    def cmd(self, type_: str, /, *, age: float = 0.0, at: str | None = None, **payload: Any) -> dict:
        """Ein Befehl, den der Anwender vor ``age`` Sekunden ausgelöst hat."""
        return {"id": ids.new_uuid(), "at": at or self.stamp(age), "type": type_, **payload}

    def new_package_id(self) -> str:
        return self.pool.pop() if self.pool else ids.random_package_id()

    # ------------------------------------------------------------------ Sync

    def request(self, commands: Any = (), **overrides: Any) -> dict:
        """Der Rumpf eines Aufrufs; ``overrides`` ersetzt einzelne Felder, auch durch Unsinn."""
        body = {
            "protocol": PROTOCOL_VERSION,
            "dataset_id": self.dataset_id,
            "cursor": self.cursor,
            "sent_at": self.stamp(),
            # Listen werden kopiert, alles andere geht unverändert durch (kaputte Rahmen).
            "commands": list(commands) if isinstance(commands, (list, tuple)) else commands,
            "id_pool": {"have": len(self.pool)},
        }
        body.update(overrides)
        return body

    def post(self, commands: Any = (), **overrides: Any):
        """Der rohe Aufruf, ohne die Antwort anzuwenden."""
        return self.client.post("/api/sync", json=self.request(commands, **overrides), headers=self.headers)

    def sync(self, commands: Any = (), **overrides: Any) -> dict:
        """Ein Aufruf; die Antwort wird in die lokale Kopie übernommen."""
        response = self.post(commands, **overrides)
        assert response.status_code == 200, response.text
        data = response.json()
        self.apply(data)
        return data

    def sync_all(self, commands: Any = (), **overrides: Any) -> list[dict]:
        """Gleicht ab und blättert weiter, bis ``has_more`` falsch ist. Liefert alle Seiten."""
        pages = [self.sync(commands, **overrides)]
        while pages[-1]["has_more"]:
            assert len(pages) < 10_000
            pages.append(self.sync())
        return pages

    def apply(self, data: dict) -> None:
        if data["reset"]:
            for store in (
                self.zones,
                self.products,
                self.packages,
                self.printers,
                self.printer_status,
                self.print_jobs,
                self.label_templates,
                self.shopping_items,
            ):
                store.clear()
            self.settings = None
            self.pool.clear()
        changes = data["changes"]
        for item in changes["shopping_items"]:
            self.shopping_items[item["id"]] = item
        for zone in changes["zones"]:
            self.zones[zone["id"]] = zone
        for product in changes["products"]:
            self.products[product["id"]] = product
        for package in changes["packages"]:
            self.packages[package["id"]] = package
        for printer in changes["printers"]:
            self.printers[printer["id"]] = printer
        for status in changes["printer_status"]:
            self.printer_status[status["printer_id"]] = status
        for job in changes["print_jobs"]:
            self.print_jobs[job["id"]] = job
        for template in changes["label_templates"]:
            self.label_templates[template["key"]] = template
        if changes["settings"] is not None:
            self.settings = changes["settings"]
        self.cursor = data["cursor"]
        self.dataset_id = data["dataset_id"]
        self.pool.extend(data["id_pool"]["grant"])

    # ------------------------------------------------------------------ Abkürzungen

    @property
    def zone_id(self) -> str:
        """Die erste nicht gelöschte Zone (eine neue Datenbank hat genau eine: „Vorrat")."""
        zones = sorted(
            (zone for zone in self.zones.values() if zone["deleted_at"] is None),
            key=lambda zone: (zone["sort"], zone["name"]),
        )
        return zones[0]["id"]

    def product(self, name: str = "Basmati Reis", **payload: Any) -> tuple[str, dict]:
        """Befehl für ein neues Produkt; liefert ``(product_id, befehl)``."""
        product_id = ids.new_uuid()
        return product_id, self.cmd("product.create", product_id=product_id, name=name, **payload)

    def package(self, product_id: str, **payload: Any) -> tuple[str, dict]:
        """Befehl für eine neue Packung in der ersten Zone; liefert ``(package_id, befehl)``."""
        package_id = payload.pop("package_id", None) or self.new_package_id()
        payload.setdefault("zone_id", self.zone_id)
        return package_id, self.cmd("package.create", package_id=package_id, product_id=product_id, **payload)

    def store(self, name: str = "Basmati Reis", **package: Any) -> tuple[str, str]:
        """Legt ein Produkt mit einer Packung an und gleicht ab; liefert ``(product_id, package_id)``."""
        product_id, create_product = self.product(name)
        package_id, create_package = self.package(product_id, **package)
        results = self.sync([create_product, create_package])["results"]
        assert [result["status"] for result in results] == ["applied", "applied"], results
        return product_id, package_id


def statuses(data: dict) -> list[tuple[str, str | None]]:
    """``(status, code)`` je Befehl einer Antwort."""
    return [(result["status"], result["code"]) for result in data["results"]]


def events_of(client: TestClient, device: Device, **query: Any) -> list[dict]:
    """Alle Ereignisse zum Filter, älteste zuerst."""
    collected: list[dict] = []
    before: int | None = None
    while True:
        parameters = {**query, "limit": 500}
        if before is not None:
            parameters["before"] = before
        response = client.get("/api/events", params=parameters, headers=device.headers)
        assert response.status_code == 200, response.text
        page = response.json()
        collected.extend(page["events"])
        before = page["next_before"]
        if before is None:
            return list(reversed(collected))


def asgi_call(
    app: Any, method: str, path: str, headers: dict[str, str], parts: AsyncIterator[bytes]
) -> tuple[int, Any]:
    """Eine Anfrage direkt an die App (ASGI), ohne TestClient: Der Rumpf kommt Teil für Teil aus ``parts``,
    ohne Content-Length, und darf stocken. Der TestClient läse ihn vorher ganz. Liefert Status und JSON."""

    async def run() -> tuple[int, Any]:
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "root_path": "",
            "query_string": b"",
            "server": ("127.0.0.1", 8010),
            "client": ("127.0.0.1", 50000),
            "headers": [
                (name.lower().encode(), value.encode())
                for name, value in {
                    "host": "127.0.0.1:8010",
                    "transfer-encoding": "chunked",
                    **headers,
                }.items()
            ],
        }
        feed = aiter(parts)
        done = False

        async def receive() -> dict[str, Any]:
            nonlocal done
            if done:
                return {"type": "http.disconnect"}
            part = await anext(feed, None)
            if part is None:
                done = True
                return {"type": "http.request", "body": b"", "more_body": False}
            return {"type": "http.request", "body": part, "more_body": True}

        sent: list[dict[str, Any]] = []

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)

        await app(scope, receive, send)
        start = next(message for message in sent if message["type"] == "http.response.start")
        body = b"".join(
            message.get("body", b"") for message in sent if message["type"] == "http.response.body"
        )
        return start["status"], json.loads(body) if body else None

    return asyncio.run(run())
