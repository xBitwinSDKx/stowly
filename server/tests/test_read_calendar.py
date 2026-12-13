"""Das Kalender-Abo: ``GET /api/read/v1/calendar/<schlüssel>.ics`` (seit 0.8.0; docs/plan-0.8.md, Teil 6;
stowly/calendar.py).

RFC 5545 mit CRLF, Falten nach 75 Oktetten und maskierten Texten; je Produkt und MHD ein ganztägiger Termin
mit fester UID, ohne Erinnerung; 404 ohne den Schlüssel; höchstens READ_CALENDAR_MAX Termine.
"""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from support import Device, ServerClock

from stowly import __version__, calendar
from stowly.api import read as read_api
from stowly.contract import ids

NOW = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
LONG = (
    "Bio-Joghurt mit Erdbeeren, Himbeeren; Heidelbeeren \\ Brombeeren aus der Region – "
    "🍓🍓🍓 extra cremig und süß"
)


@pytest.fixture
def read_clock(monkeypatch) -> ServerClock:
    server_clock = ServerClock(NOW)
    monkeypatch.setattr(read_api, "server_now", server_clock.now)
    return server_clock


class Pantry:
    def __init__(self, client: TestClient, device: Device) -> None:
        self.client = client
        self.device = device
        self.zones = {"Vorrat": device.zone_id}
        self.products: dict[str, str] = {}
        self.packages: dict[str, list[str]] = {}

    def sync(self, *commands: dict) -> None:
        results = self.device.sync(list(commands))["results"]
        assert all(result["status"] == "applied" for result in results), results

    def zone(self, name: str, sort: int) -> None:
        zone_id = ids.new_uuid()
        self.sync(self.device.cmd("zone.create", zone_id=zone_id, name=name, sort=sort))
        self.zones[name] = zone_id

    def put(self, name: str, zone: str, *best_before: str | None) -> None:
        commands = []
        if name not in self.products:
            self.products[name], create = self.device.product(name)
            commands.append(create)
        for day in best_before:
            package_id, store = self.device.package(
                self.products[name], best_before=day, zone_id=self.zones[zone]
            )
            self.packages.setdefault(name, []).append(package_id)
            commands.append(store)
        self.sync(*commands)


@pytest.fixture
def device(client, clock) -> Device:
    phone = Device(client, "Handy", clock=clock)
    phone.sync()
    return phone


@pytest.fixture
def path(client, device) -> str:
    response = client.post(
        "/api/read-tokens", json={"name": "Kalender", "kind": "calendar"}, headers=device.headers
    )
    assert response.status_code == 201, response.text
    return response.json()["path"]


@pytest.fixture
def pantry(client, device, clock, read_clock) -> Pantry:
    pantry = Pantry(client, device)
    pantry.zone("Keller", 1)
    pantry.zone("Kühlschrank", 2)
    pantry.put("Joghurt", "Kühlschrank", "2026-11-17")
    clock.advance(60)
    pantry.put("Joghurt", "Keller", "2026-11-17")
    pantry.put("Joghurt", "Kühlschrank", "2026-11-17")
    pantry.put("Käse", "Kühlschrank", "2026-11-12")
    pantry.put("Reis", "Vorrat", None)
    pantry.put(LONG, "Vorrat", "2026-12-01")
    return pantry


def fetch(client: TestClient, path: str) -> bytes:
    response = client.get(path)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "text/calendar; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"
    return response.content


def unfold(body: bytes) -> list[str]:
    """Die logischen Zeilen: jede physische endet mit CRLF, keine ist länger als 75 Oktette, keine teilt ein
    Zeichen in UTF-8; eine Fortsetzung beginnt mit einem Leerzeichen."""
    assert body.endswith(b"\r\n")
    physical = body.split(b"\r\n")[:-1]
    assert b"\n" not in body.replace(b"\r\n", b"") and b"\r" not in body.replace(b"\r\n", b"")
    lines: list[str] = []
    for raw in physical:
        assert len(raw) <= calendar.LINE_OCTETS, raw
        text = raw.decode("utf-8")  # scheitert, wenn ein Zeichen geteilt wäre
        if text.startswith(" "):
            lines[-1] += text[1:]
        else:
            lines.append(text)
    return lines


def events(lines: list[str]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT":
            assert current is not None
            found.append(current)
            current = None
        elif current is not None:
            name, _, value = line.partition(":")
            current[name] = value
    return found


def test_the_calendar_follows_rfc_5545(client, path, pantry):
    lines = unfold(fetch(client, path))
    assert lines[:8] == [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:-//Stowly//Stowly {__version__}//DE",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Stowly – MHD",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
        "X-PUBLISHED-TTL:PT1H",
    ]
    assert lines[-1] == "END:VCALENDAR"
    assert not any("VALARM" in line for line in lines)
    found = events(lines)
    # Je Produkt und MHD ein Termin, die frühesten zuerst; Reis ohne MHD fehlt.
    assert [event["SUMMARY"] for event in found] == [
        "MHD: Käse",
        "MHD: Joghurt (3×)",
        "MHD: Bio-Joghurt mit Erdbeeren\\, Himbeeren\\; Heidelbeeren \\\\ Brombeeren aus der Region – "
        "🍓🍓🍓 extra cremig und süß",
    ]
    yoghurt = found[1]
    first, second, third = pantry.packages["Joghurt"]
    assert yoghurt == {
        "UID": f"{pantry.products['Joghurt']}-20261117@stowly",
        "DTSTAMP": "20261114T120000Z",
        "DTSTART;VALUE=DATE": "20261117",
        "DTEND;VALUE=DATE": "20261118",
        "SUMMARY": "MHD: Joghurt (3×)",
        "LOCATION": "Keller\\, Kühlschrank",
        "DESCRIPTION": f"Keller: {second}\\nKühlschrank: {first}\\, {third}",
        "TRANSP": "TRANSPARENT",
    }
    assert found[0]["LOCATION"] == "Kühlschrank"
    # Der lange Titel ist gefaltet, an keiner Stelle mitten in einem Zeichen (unfold prüft das).
    body = fetch(client, path)
    assert b"\r\n " in body


def test_the_uid_stays_when_packages_come_and_go(client, path, pantry, read_clock):
    before = {event["SUMMARY"]: event["UID"] for event in events(unfold(fetch(client, path)))}
    pantry.put("Joghurt", "Vorrat", "2026-11-17")
    read_clock.advance(3600)
    after = events(unfold(fetch(client, path)))
    assert {event["UID"] for event in after} == set(before.values())
    assert {event["SUMMARY"]: event["UID"] for event in after}["MHD: Joghurt (4×)"] == before[
        "MHD: Joghurt (3×)"
    ]
    assert {event["DTSTAMP"] for event in after} == {"20261114T130000Z"}


def test_an_unknown_or_deleted_key_is_404_without_the_key(client, device, path):
    key = path.removeprefix("/api/read/v1/calendar/").removesuffix(".ics")
    (token,) = client.get("/api/read-tokens", headers=device.headers).json()["tokens"]
    assert client.delete(f"/api/read-tokens/{token['id']}", headers=device.headers).status_code == 204
    for wrong in (path, f"/api/read/v1/calendar/{key}x.ics", "/api/read/v1/calendar/abc.ics"):
        response = client.get(wrong)
        assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")
        assert response.json()["error"]["message"] == read_api.NO_CALENDAR
        assert key not in response.text
        assert response.headers["cache-control"] == "no-store"


def test_at_most_the_limit_of_events_the_earliest_first(client, path, pantry, monkeypatch):
    monkeypatch.setattr(calendar, "READ_CALENDAR_MAX", 2)
    assert [event["SUMMARY"] for event in events(unfold(fetch(client, path)))] == [
        "MHD: Käse",
        "MHD: Joghurt (3×)",
    ]


def test_an_empty_household_is_an_empty_calendar(client, path, read_clock):
    assert unfold(fetch(client, path))[-2:] == ["X-PUBLISHED-TTL:PT1H", "END:VCALENDAR"]


def test_escaping_and_folding():
    assert calendar.escape("a,b;c\\d\ne\r\nf\rg\th\x00i\x7f") == "a\\,b\\;c\\\\d\\ne\\nf\\ng\thi"
    assert calendar.fold("x" * 75) == "x" * 75
    folded = calendar.fold("x" * 76)
    assert folded == "x" * 75 + "\r\n x"
    # Ein Zeichen aus vier Oktetten am Rand rückt ganz in die nächste Zeile.
    folded = calendar.fold("x" * 73 + "🍓" + "y" * 80)
    parts = folded.split("\r\n")
    assert parts[0] == "x" * 73
    assert all(len(part.encode("utf-8")) <= 75 for part in parts)
    assert "".join(part.removeprefix(" ") if index else part for index, part in enumerate(parts)) == (
        "x" * 73 + "🍓" + "y" * 80
    )
    assert calendar.title("Joghurt", 1) == "MHD: Joghurt"
    assert calendar.title("Joghurt", 2) == "MHD: Joghurt (2×)"


def test_the_last_day_of_the_calendar_has_no_end(client, path, device, clock, read_clock):
    pantry = Pantry(client, device)
    pantry.put("Salz", "Vorrat", "9999-12-31")
    (event,) = events(unfold(fetch(client, path)))
    assert event["DTSTART;VALUE=DATE"] == "99991231"
    assert "DTEND;VALUE=DATE" not in event
