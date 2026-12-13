"""Lese-Zugänge für andere Programme: ``/api/read-tokens`` und wo sie gelten (seit 0.8.0; docs/plan-0.8.md,
Teil 6; stowly/readtokens.py, stowly/api/readtokens.py, stowly/api/read.py).

Anlegen, Grenze, Löschen, ``no-store`` auf jeder Antwort, die Ereignisse ohne Schlüssel, die beiden Arten
streng getrennt, kein Geräte- und kein Sensor-Token unter ``/api/read/v1/``, kein Lese-Schlüssel anderswo,
„zuletzt benutzt" höchstens einmal je Minute, die Bremse je Zugang und kein CORS.
"""

import logging
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from support import Device, ServerClock, events_of, store_ha

from stowly import db, readtokens
from stowly.api import read as read_api
from stowly.app import create_app
from stowly.contract.api import READ_RATE_PER_MIN, ReadTokenCreated, ReadTokenList
from stowly.contract.limits import LIMITS

TOKENS = "/api/read-tokens"
EXPIRING = "/api/read/v1/expiring"
SENSOR = "sensor-" + "s" * 40
NOW = datetime(2026, 11, 14, 9, 0, tzinfo=UTC)


class Ticks:
    """Die monotone Uhr der Bremse, von Hand gestellt."""

    def __init__(self) -> None:
        self.value = 1000.0

    def __call__(self) -> float:
        return self.value


@pytest.fixture
def read_clock(monkeypatch) -> ServerClock:
    """Die Serveruhr der Lese-Schnittstelle („zuletzt benutzt", heute)."""
    server_clock = ServerClock(NOW)
    monkeypatch.setattr(read_api, "server_now", server_clock.now)
    return server_clock


@pytest.fixture
def client(settings):
    store_ha(settings, sensor=SENSOR)
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def phone(client) -> Device:
    return Device(client, "Handy")


def created(client: TestClient, device: Device, name: str = "Homepage", kind: str = "api") -> dict:
    response = client.post(TOKENS, json={"name": name, "kind": kind}, headers=device.headers)
    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    ReadTokenCreated.model_validate(response.json())
    return response.json()


def listed(client: TestClient, device: Device) -> dict:
    response = client.get(TOKENS, headers=device.headers)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    ReadTokenList.model_validate(response.json())
    return response.json()


def bearer(secret: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {secret}"}


def expiring(client: TestClient, secret: str, **params):
    return client.get(EXPIRING, headers=bearer(secret), params=params)


# --- Verwalten ---------------------------------------------------------------------------------


def test_creating_listing_and_deleting(client, phone, read_clock):
    assert listed(client, phone) == {"tokens": [], "limit": LIMITS["read_tokens"]}
    api = created(client, phone, "Homepage", "api")
    calendar = created(client, phone, "Kalender", "calendar")
    assert api["path"] == "/api/read/v1/expiring"
    assert calendar["path"] == f"/api/read/v1/calendar/{calendar['secret']}.ics"
    assert len(api["secret"]) >= 43 and api["secret"] != calendar["secret"]
    for token, name, kind in ((api["token"], "Homepage", "api"), (calendar["token"], "Kalender", "calendar")):
        assert (token["name"], token["kind"], token["created_by"], token["created_by_id"]) == (
            name,
            kind,
            "Handy",
            phone.id,
        )
        assert token["last_used_at"] is None
    # Neueste zuerst, nie mit Schlüssel oder Hash.
    tokens = listed(client, phone)["tokens"]
    assert [token["name"] for token in tokens] == ["Kalender", "Homepage"]
    text = client.get(TOKENS, headers=phone.headers).text
    assert api["secret"] not in text and calendar["secret"] not in text
    assert readtokens.ENTITY not in text and "hash" not in text

    response = client.delete(f"{TOKENS}/{api['token']['id']}", headers=phone.headers)
    assert (response.status_code, response.content) == (204, b"")
    assert response.headers["cache-control"] == "no-store"
    assert [token["name"] for token in listed(client, phone)["tokens"]] == ["Kalender"]
    # Er gilt sofort nicht mehr; ein zweites Löschen findet ihn nicht.
    assert expiring(client, api["secret"]).status_code == 401
    again = client.delete(f"{TOKENS}/{api['token']['id']}", headers=phone.headers)
    assert (again.status_code, again.json()["error"]["code"]) == (404, "not_found")
    assert again.headers["cache-control"] == "no-store"
    unknown = client.delete(f"{TOKENS}/gibt-es-nicht", headers=phone.headers)
    assert unknown.status_code == 404


def test_at_most_twenty_tokens(client, phone, monkeypatch):
    first = created(client, phone, "Erster")
    for number in range(1, LIMITS["read_tokens"]):
        created(client, phone, f"Zugang {number}", "calendar" if number % 2 else "api")
    response = client.post(TOKENS, json={"name": "Einer zu viel", "kind": "api"}, headers=phone.headers)
    assert (response.status_code, response.json()["error"]["code"]) == (409, "conflict")
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["error"]["details"] == {"limit": LIMITS["read_tokens"]}
    assert len(listed(client, phone)["tokens"]) == LIMITS["read_tokens"]
    # Ein gelöschter zählt nicht mehr.
    assert client.delete(f"{TOKENS}/{first['token']['id']}", headers=phone.headers).status_code == 204
    created(client, phone, "Wieder Platz")


def test_every_answer_under_read_tokens_is_no_store(client, phone):
    """Auch 401, 404, 405, 409 und 422 (errors.NO_STORE_PATHS: /api/read deckt /api/read-tokens nicht ab)."""
    answers = [
        client.get(TOKENS),
        client.post(TOKENS, json={"name": "X", "kind": "api"}),
        client.delete(f"{TOKENS}/x"),
        client.post(TOKENS, json={"name": "", "kind": "api"}, headers=phone.headers),
        client.post(TOKENS, json={"name": "X", "kind": "device"}, headers=phone.headers),
        client.post(
            TOKENS, json={"name": "x" * (LIMITS["read_token_name"] + 1), "kind": "api"}, headers=phone.headers
        ),
        client.put(TOKENS, json={}, headers=phone.headers),
        client.get(EXPIRING),
        client.get("/api/read/v1/calendar/unbekannt.ics"),
    ]
    assert [answer.status_code for answer in answers] == [401, 401, 401, 422, 422, 422, 405, 401, 404]
    for answer in answers:
        assert answer.headers["cache-control"] == "no-store", answer.request.url


def test_the_events_name_the_token_never_its_key(client, phone, caplog):
    caplog.set_level(logging.DEBUG)
    api = created(client, phone, "Homepage", "api")
    calendar = created(client, phone, "Kalender", "calendar")
    assert expiring(client, api["secret"]).status_code == 200
    assert client.get(calendar["path"]).status_code == 200
    client.delete(f"{TOKENS}/{calendar['token']['id']}", headers=phone.headers)
    found = [
        (event["type"], event["entity_id"], event["device_id"], event["data"])
        for event in events_of(client, phone, entity=readtokens.ENTITY)
    ]
    assert found == [
        ("read_token.created", api["token"]["id"], phone.id, {"name": "Homepage", "kind": "api"}),
        ("read_token.created", calendar["token"]["id"], phone.id, {"name": "Kalender", "kind": "calendar"}),
        ("read_token.deleted", calendar["token"]["id"], phone.id, {"name": "Kalender", "kind": "calendar"}),
    ]
    everything = client.get("/api/events", params={"limit": 500}, headers=phone.headers).text
    # Was der Server ins Log schreibt (das Log des Test-Clients nennt die Adresse, die er selbst aufruft).
    logged = "\n".join(
        record.getMessage() for record in caplog.records if not record.name.startswith("httpx")
    )
    for secret in (api["secret"], calendar["secret"]):
        assert secret not in everything
        assert secret not in logged
    con = db.connect(client.app.state.settings.database_path)
    try:
        stored = [tuple(row) for row in con.execute("SELECT * FROM read_tokens")]
    finally:
        con.close()
    assert not any(secret in str(stored) for secret in (api["secret"], calendar["secret"]))


def test_revoking_the_device_that_created_a_token_does_not_end_it(client, phone):
    tablet = Device(client, "Tablet")
    api = created(client, tablet, "Node-RED")
    assert client.delete(f"/api/devices/{tablet.id}", headers=phone.headers).status_code == 204
    assert expiring(client, api["secret"]).status_code == 200
    (token,) = listed(client, phone)["tokens"]
    assert (token["created_by"], token["created_by_id"]) == ("Tablet", tablet.id)
    # Umbenannt heißt es in der Liste, wie es jetzt heißt.
    response = client.patch(f"/api/devices/{phone.id}", json={"name": "Neues Handy"}, headers=phone.headers)
    assert response.status_code == 200, response.text
    created(client, phone, "Homepage")
    assert [token["created_by"] for token in listed(client, phone)["tokens"]] == ["Neues Handy", "Tablet"]


# --- Wo ein Zugang gilt -------------------------------------------------------------------------


def test_the_two_kinds_are_kept_apart(client, phone):
    api = created(client, phone, "Homepage", "api")
    calendar = created(client, phone, "Kalender", "calendar")
    # Ein Kalender-Schlüssel ist kein Bearer, ein api-Schlüssel keine Kalender-Adresse.
    assert expiring(client, calendar["secret"]).status_code == 401
    assert client.get(f"/api/read/v1/calendar/{api['secret']}.ics").status_code == 404
    assert expiring(client, api["secret"]).status_code == 200
    assert client.get(calendar["path"]).status_code == 200


def test_device_and_sensor_tokens_do_not_count_under_read(client, phone):
    for headers in ({}, phone.headers, bearer(SENSOR), bearer("falsch"), {"Authorization": "Basic x"}):
        response = client.get(EXPIRING, headers=headers)
        assert response.status_code == 401, headers
        assert response.json()["error"]["code"] == "unauthorized"
        assert response.headers["www-authenticate"] == "Bearer"
    for key in (phone.token, SENSOR, "falsch"):
        response = client.get(f"/api/read/v1/calendar/{key}.ics")
        assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")
        assert key not in response.text


def test_a_read_key_is_never_a_device(client, phone):
    api = created(client, phone, "Homepage", "api")
    calendar = created(client, phone, "Kalender", "calendar")
    for secret in (api["secret"], calendar["secret"]):
        for method, path in (
            ("GET", "/api/devices"),
            ("GET", TOKENS),
            ("POST", "/api/auth/logout"),
            ("GET", "/api/events"),
            ("GET", "/api/ha/summary"),
            ("GET", "/api/ha/stock"),
            ("GET", "/api/server-config/ai"),
        ):
            assert client.request(method, path, headers=bearer(secret)).status_code == 401, path
        assert client.post("/api/sync", json=phone.request(), headers=bearer(secret)).status_code == 401
        assert (
            client.post(TOKENS, json={"name": "X", "kind": "api"}, headers=bearer(secret)).status_code == 401
        )


def test_last_used_is_written_at_most_once_a_minute(client, phone, read_clock):
    api = created(client, phone, "Homepage", "api")
    calendar = created(client, phone, "Kalender", "calendar")

    def last_used() -> dict[str, str | None]:
        return {token["name"]: token["last_used_at"] for token in listed(client, phone)["tokens"]}

    assert expiring(client, api["secret"]).status_code == 200
    first = read_clock.stamp()
    assert last_used() == {"Homepage": first, "Kalender": None}
    read_clock.advance(59)
    assert expiring(client, api["secret"]).status_code == 200
    assert client.get(calendar["path"]).status_code == 200
    assert last_used() == {"Homepage": first, "Kalender": read_clock.stamp()}
    read_clock.advance(1)
    assert expiring(client, api["secret"]).status_code == 200
    assert last_used()["Homepage"] == read_clock.stamp()
    # Was nicht gilt, schreibt nichts.
    read_clock.advance(120)
    assert expiring(client, calendar["secret"]).status_code == 401
    assert last_used()["Kalender"] != read_clock.stamp()


def test_no_cors(client, phone):
    api = created(client, phone, "Homepage", "api")
    origin = {"Origin": "http://192.168.1.60:3000"}
    answer = client.get(EXPIRING, headers={**bearer(api["secret"]), **origin})
    assert answer.status_code == 200
    preflight = client.options(
        EXPIRING,
        headers={
            **origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert preflight.status_code == 405
    for response in (answer, preflight):
        assert not any(name.lower().startswith("access-control-") for name in response.headers)


# --- Bremse -------------------------------------------------------------------------------------


def test_sixty_a_minute_per_token_then_429_with_retry_after(client, phone):
    ticks = Ticks()
    client.app.state.read_guard = readtokens.ReadGuard(clock=ticks)
    api = created(client, phone, "Homepage", "api")
    calendar = created(client, phone, "Kalender", "calendar")
    other = created(client, phone, "Node-RED", "api")
    for _ in range(READ_RATE_PER_MIN):
        assert expiring(client, api["secret"]).status_code == 200
    ticks.value += 20
    refused = expiring(client, api["secret"])
    assert (refused.status_code, refused.json()["error"]["code"]) == (429, "rate_limited")
    assert refused.headers["retry-after"] == "40"
    assert refused.json()["error"]["details"] == {"retry_after_s": 40}
    assert refused.headers["cache-control"] == "no-store"
    # Ein abgewiesener Abruf verlängert nichts; die anderen Zugänge bremst er nicht.
    assert expiring(client, other["secret"]).status_code == 200
    for _ in range(READ_RATE_PER_MIN):
        assert client.get(calendar["path"]).status_code == 200
    calendar_refused = client.get(calendar["path"])
    assert (calendar_refused.status_code, calendar_refused.headers["retry-after"]) == (429, "60")
    ticks.value += 40
    assert expiring(client, api["secret"]).status_code == 200


def test_unknown_keys_count_nowhere_and_never_touch_the_login(client, phone):
    ticks = Ticks()
    client.app.state.read_guard = readtokens.ReadGuard(clock=ticks)
    api = created(client, phone, "Homepage", "api")
    for _ in range(3 * READ_RATE_PER_MIN):
        assert expiring(client, "falsch").status_code == 401
        assert client.get("/api/read/v1/calendar/falsch.ics").status_code == 404
        assert expiring(client, phone.token).status_code == 401
    for _ in range(READ_RATE_PER_MIN):
        assert expiring(client, api["secret"]).status_code == 200
    assert expiring(client, api["secret"]).status_code == 429
    # Die Bremse der Anmeldung hat nichts davon gesehen.
    assert (
        client.post("/api/auth/login", json={"password": "test-passwort", "device_name": "X"}).status_code
        == 200
    )
    assert len(client.app.state.login_guard._failures) == 0


def test_the_order_is_401_then_429_then_422(client, phone):
    """Der Zugang kommt vor der Prüfung der Parameter: Ohne Zugang verrät auch eine falsche Anfrage nichts."""
    ticks = Ticks()
    client.app.state.read_guard = readtokens.ReadGuard(limit=1, clock=ticks)
    api = created(client, phone, "Homepage", "api")
    assert client.get(EXPIRING, params={"days": -1}).status_code == 401
    assert expiring(client, api["secret"], days=-1).status_code == 422
    assert expiring(client, api["secret"], days=-1).status_code == 429


def test_the_guard_forgets_old_tokens():
    ticks = Ticks()
    guard = readtokens.ReadGuard(clock=ticks)
    for number in range(3 * LIMITS["read_tokens"]):
        assert guard.admit(f"zugang-{number}") is None
    ticks.value += readtokens.WINDOW_S + 1
    assert guard.admit("neu") is None
    assert set(guard._seen) == {"neu"}


def test_touch_keeps_a_minute(settings, phone):
    con = db.connect(settings.database_path)
    try:
        token_id = created(phone.client, phone)["token"]["id"]
        start = NOW
        for seconds, expected in ((0, 0), (30, 0), (60, 60), (61, 60), (125, 125)):
            readtokens.touch(
                con, token_id, (start + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            )
            row = con.execute("SELECT last_used_at FROM read_tokens WHERE id = ?", (token_id,)).fetchone()
            assert row[0] == (start + timedelta(seconds=expected)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    finally:
        con.close()
