"""Die Schalter unter „Funktionen“: ``cook_enabled``, ``ai_enabled``, ``shopping_enabled``, ``stats_enabled``
(seit 0.8.0; docs/plan-0.8.md, Teil 5; stowly/features.py) und ``recalls_enabled`` (seit 0.9.0; test_recalls.py).

Einstellungen mit Feld-Uhr, Vorgabe an, auch ohne Zeile in der Datenbank. Eine ältere App, die sie nicht kennt,
ändert sie nicht. Sind die KI oder „Was koche ich?“ aus, lehnt der Server Vorschläge und die Prüfung des
Schlüssels vor allem anderen mit 503 ``disabled`` ab, ohne Anthropic zu fragen; der Schlüssel bleibt. Die
Statistik ist allein Sache der App.
"""

import logging
from datetime import UTC, datetime

import httpx2
import pytest
from anthropic_fake import KEY, OTHER_KEY, FakeAnthropic
from fastapi.testclient import TestClient
from support import Device, events_of, statuses

from stowly import aiconfig, db, features, off
from stowly.app import create_app
from stowly.contract.api import AiConfig

SWITCHES = ("cook_enabled", "ai_enabled", "shopping_enabled", "stats_enabled", "recalls_enabled")
IDEAS = "/api/cook/ideas"
CONFIG = "/api/server-config/ai"
CHECK = "/api/server-config/ai/check"
# Erfunden, in der Form eines Admin-Schlüssels: Den lehnt die Prüfung der Form ab (ANTHROPIC_KEY_ADMIN).
ADMIN_KEY = "sk-ant-admin01-" + "ErfundenerAdminSchluessel0123456789" * 2


class Ticker(off.Clock):
    def __init__(self) -> None:
        self.value = 1000.0

    def monotonic(self) -> float:
        return self.value

    def now(self) -> datetime:
        return datetime(2026, 11, 17, 9, 0, tzinfo=UTC)


@pytest.fixture
def fake() -> FakeAnthropic:
    return FakeAnthropic()


@pytest.fixture
def ai_client(settings, fake):
    app = create_app(settings, ai_transport=httpx2.MockTransport(fake), ai_clock=Ticker())
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def phone(ai_client) -> Device:
    device = Device(ai_client, "Handy")
    device.sync()
    return device


def switch(device: Device, **changes: bool) -> None:
    assert statuses(device.sync([device.cmd("settings.update", changes=changes)])) == [("applied", None)]


def stocked(device: Device) -> None:
    product_id, create = device.product("Tomaten")
    _package_id, store = device.package(product_id, best_before="2026-11-19")
    assert statuses(device.sync([create, store])) == [("applied", None), ("applied", None)]


def config(client: TestClient, device: Device) -> dict:
    response = client.get(CONFIG, headers=device.headers)
    assert response.status_code == 200, response.text
    AiConfig.model_validate(response.json())
    return response.json()


def disabled(response, message: str) -> None:
    assert response.status_code == 503, response.text
    assert response.json()["error"] == {
        "code": "not_configured",
        "message": message,
        "details": {"reason": "disabled"},
    }
    assert response.headers["cache-control"] == "no-store"


# --- Einstellungen ------------------------------------------------------------------------------


def test_all_are_on_by_default_and_follow_their_own_clock(make_device, clock):
    phone, tablet = make_device("Handy"), make_device("Tablet")
    assert {key: phone.settings[key] for key in SWITCHES} == dict.fromkeys(SWITCHES, True)
    clock.advance(3600)
    new = tablet.cmd("settings.update", age=5, changes={"cook_enabled": False, "stats_enabled": False})
    old = phone.cmd("settings.update", age=60, changes={"cook_enabled": True, "shopping_enabled": False})
    tablet.sync([new])
    assert statuses(phone.sync([old])) == [("applied", None)]
    assert {key: phone.settings[key] for key in SWITCHES} == {
        "cook_enabled": False,
        "ai_enabled": True,
        "shopping_enabled": False,
        "stats_enabled": False,
        "recalls_enabled": True,
    }
    log = [event["data"] for event in events_of(phone.client, phone, entity="settings")]
    assert log == [
        {
            "changes": {
                "cook_enabled": {"old": True, "new": False},
                "stats_enabled": {"old": True, "new": False},
            },
            "superseded": {},
        },
        {"changes": {"shopping_enabled": {"old": True, "new": False}}, "superseded": {"cook_enabled": True}},
    ]


def test_an_older_app_changes_none_of_them(make_device):
    """Eine App von 0.7 kennt die Felder nicht und schickt sie nicht mit: Dann bleiben sie, wie sie sind."""
    phone, old_app = make_device("Handy"), make_device("Alte App")
    switch(phone, **dict.fromkeys(SWITCHES, False))
    old_app.sync([old_app.cmd("settings.update", changes={"warn_days": 21, "notify_time": "07:30"})])
    assert {key: old_app.settings[key] for key in SWITCHES} == dict.fromkeys(SWITCHES, False)
    assert old_app.settings["warn_days"] == 21
    con = db.connect(phone.client.app.state.settings.database_path)
    try:
        assert [features.enabled(con, key) for key in SWITCHES] == [False] * 5
    finally:
        con.close()


@pytest.mark.parametrize("changes", [{"cook_enabled": None}, {"ai_enabled": "ja"}, {"stats_enabled": 2}])
def test_a_switch_is_a_boolean(make_device, changes):
    device = make_device()
    assert statuses(device.sync([device.cmd("settings.update", changes=changes)])) == [
        ("rejected", "invalid")
    ]
    assert device.sync()["changes"]["settings"] is None


def test_a_missing_or_broken_row_counts_as_on(settings):
    db.initialise(settings.database_path)
    con = db.connect(settings.database_path)
    try:
        with db.transaction(con):
            con.execute("DELETE FROM settings WHERE key = ?", (features.COOK,))
            con.execute("UPDATE settings SET value = 'kaputt' WHERE key = ?", (features.AI,))
            con.execute("UPDATE settings SET value = 'false' WHERE key = ?", (features.SHOPPING,))
        assert features.enabled(con, features.COOK) is True
        assert features.enabled(con, features.AI) is True
        assert features.ai_enabled(con) is True
        assert features.shopping_enabled(con) is False
        assert features.enabled(con, features.STATS) is True
    finally:
        con.close()


def forget_the_row(settings, key: str) -> None:
    """Wie eine Datenbank aus der Zeit vor diesem Schalter: Die Zeile fehlt, sonst ist alles da."""
    con = db.connect(settings.database_path)
    try:
        with db.transaction(con):
            assert con.execute("DELETE FROM settings WHERE key = ?", (key,)).rowcount == 1
    finally:
        con.close()


def rows_of(settings, key: str) -> list[tuple[str, str]]:
    con = db.connect(settings.database_path)
    try:
        return [
            tuple(row) for row in con.execute("SELECT value, updated_at FROM settings WHERE key = ?", (key,))
        ]
    finally:
        con.close()


def test_the_list_of_switches_is_complete():
    assert features.SWITCHES == SWITCHES


@pytest.mark.parametrize("key", SWITCHES)
def test_a_switch_without_a_row_is_on_and_the_first_change_adds_the_row(settings, make_device, clock, key):
    phone = make_device("Handy")
    forget_the_row(settings, key)
    tablet = make_device("Tablet")  # der vollständige Abzug eines neuen Geräts
    assert {name: tablet.settings[name] for name in SWITCHES} == dict.fromkeys(SWITCHES, True)
    # Andere Einstellungen lassen sich ändern, ohne dass die Zeile entsteht.
    switch(phone, warn_days=21)
    assert rows_of(settings, key) == []

    clock.advance(60)
    switch(phone, **{key: False})
    assert rows_of(settings, key) == [("false", clock.stamp())]
    tablet.sync()
    assert (tablet.settings[key], tablet.settings["updated_at"]) == (False, clock.stamp())
    assert events_of(phone.client, phone, entity="settings")[-1]["data"] == {
        "changes": {key: {"old": True, "new": False}},
        "superseded": {},
    }

    clock.advance(60)
    switch(tablet, **{key: True})
    assert rows_of(settings, key) == [("true", clock.stamp())]


def test_a_switch_without_a_row_has_its_clock_from_the_first_change_on(settings, make_device, clock):
    """Die Zeile entsteht mit dem wirksamen Zeitpunkt; danach gewinnt wie sonst die spätere Änderung, und
    ``updated_at`` läuft nie rückwärts."""
    phone, tablet = make_device("Handy"), make_device("Tablet")
    forget_the_row(settings, "recalls_enabled")
    clock.advance(3600)
    tablet.sync([tablet.cmd("settings.update", age=30, changes={"recalls_enabled": False})])
    assert rows_of(settings, "recalls_enabled") == [("false", clock.stamp(30))]
    phone.sync([phone.cmd("settings.update", age=60, changes={"recalls_enabled": True})])
    assert rows_of(settings, "recalls_enabled") == [("false", clock.stamp(30))]
    assert phone.settings["recalls_enabled"] is False
    # Eine Zeile ohne Uhr (vom Anlegen der Datenbank) weicht auch einer älteren Änderung, behält aber ihren Stand.
    [(_value, seeded_at)] = rows_of(settings, "stats_enabled")
    laptop = make_device("Laptop")
    laptop.sync([laptop.cmd("settings.update", age=86400, changes={"stats_enabled": False})])
    assert rows_of(settings, "stats_enabled") == [("false", seeded_at)]


def test_switching_the_shopping_list_wakes_bring_and_nothing_else_does(client, make_device):
    """Der Abgleich mit Bring! wartet nicht bis zur nächsten Runde, wenn die Liste ruht oder wieder an ist."""

    class Recorder:
        def __init__(self) -> None:
            self.calls = 0

        def changed(self) -> None:
            self.calls += 1

    phone = make_device("Handy")
    recorder = Recorder()
    real = client.app.state.bring
    client.app.state.bring = recorder
    try:
        switch(phone, warn_days=21, stats_enabled=False, cook_enabled=False)
        assert recorder.calls == 0
        switch(phone, shopping_enabled=False)
        assert recorder.calls == 1
        switch(phone, shopping_enabled=False)  # schon aus: keine Änderung
        assert recorder.calls == 1
        switch(phone, shopping_enabled=True)
        assert recorder.calls == 2
    finally:
        client.app.state.bring = real


# --- KI aus -------------------------------------------------------------------------------------


def test_ideas_are_refused_before_anything_else_when_the_ai_is_off(ai_client, phone, fake):
    assert ai_client.patch(CONFIG, json={"key": KEY}, headers=phone.headers).status_code == 200
    stocked(phone)
    switch(phone, ai_enabled=False)
    disabled(ai_client.post(IDEAS, json={}, headers=phone.headers), aiconfig.AI_OFF + aiconfig.KEY_KEPT)
    # 401 und 422 kommen weiter vorher (FastAPI prüft Anmeldung und Rumpf vor dem Endpunkt).
    assert ai_client.post(IDEAS, json={}).status_code == 401
    assert ai_client.post(IDEAS, json={"wish": "x" * 201}, headers=phone.headers).status_code == 422
    switch(phone, cook_enabled=False)
    disabled(ai_client.post(IDEAS, json={}, headers=phone.headers), aiconfig.COOK_OFF + aiconfig.KEY_KEPT)
    assert fake.requests == []
    current = config(ai_client, phone)
    assert (current["used_today"], current["key_set"]) == (0, True)


def test_off_without_a_key_says_disabled_not_missing(ai_client, phone, fake):
    switch(phone, cook_enabled=False)
    disabled(ai_client.post(IDEAS, json={}, headers=phone.headers), aiconfig.COOK_OFF + ".")
    disabled(ai_client.post(CHECK, json={"key": KEY}, headers=phone.headers), aiconfig.COOK_OFF + ".")
    assert fake.requests == []


def test_the_check_is_refused_too_even_with_a_key_in_the_body(ai_client, phone, fake):
    """Die Sperre kommt auch vor der Prüfung der Form: Ein Schlüssel in falscher Form oder ein Admin-Schlüssel
    bekommt bei ausgeschalteter KI 503 ``disabled``, nicht 422. Davor kommen nur Anmeldung und Vertrag."""
    assert ai_client.patch(CONFIG, json={"key": KEY}, headers=phone.headers).status_code == 200
    switch(phone, ai_enabled=False)
    for body in ({}, {"key": OTHER_KEY}, {"key": "falsch"}, {"key": ADMIN_KEY}):
        disabled(ai_client.post(CHECK, json=body, headers=phone.headers), aiconfig.AI_OFF + aiconfig.KEY_KEPT)
    # 401 und 422 kommen weiter vorher (FastAPI prüft Anmeldung und Rumpf vor dem Endpunkt).
    assert ai_client.post(CHECK, json={}).status_code == 401
    for body in ({"key": ""}, {"model": "gpt-5"}):
        assert ai_client.post(CHECK, json=body, headers=phone.headers).status_code == 422, body
    assert fake.requests == []
    # Die Bremse der Prüfung hat nichts gezählt: Wieder an, geht die erste Prüfung sofort durch.
    switch(phone, ai_enabled=True)
    response = ai_client.post(CHECK, json={}, headers=phone.headers)
    assert response.status_code == 200, response.text
    assert len(fake.requests) == 1
    # Wieder an, prüft der Server auch die Form: 422 an ["body","key"], ohne Anthropic zu fragen (alle Formen
    # in test_ai_config.py).
    for key in ("falsch", ADMIN_KEY):
        wrong = ai_client.post(CHECK, json={"key": key}, headers=phone.headers)
        assert wrong.status_code == 422, wrong.text
        assert [error["loc"] for error in wrong.json()["error"]["details"]["errors"]] == [["body", "key"]]
    assert len(fake.requests) == 1


def test_the_settings_page_says_why_and_keeps_the_key(ai_client, phone):
    assert ai_client.patch(CONFIG, json={"key": KEY}, headers=phone.headers).status_code == 200
    before = config(ai_client, phone)
    assert (before["configured"], before["problem"]) == (True, None)
    switch(phone, ai_enabled=False)
    off_state = config(ai_client, phone)
    assert off_state["configured"] is False
    assert off_state["problem"] == aiconfig.AI_OFF + aiconfig.KEY_KEPT
    assert (off_state["key_set"], off_state["key_set_at"]) == (True, before["key_set_at"])
    assert {key: off_state[key] for key in ("source", "model", "model_source", "daily_limit")} == {
        key: before[key] for key in ("source", "model", "model_source", "daily_limit")
    }
    switch(phone, ai_enabled=True, cook_enabled=False)
    assert config(ai_client, phone)["problem"] == aiconfig.COOK_OFF + aiconfig.KEY_KEPT
    switch(phone, cook_enabled=True)
    assert config(ai_client, phone) == before


def test_the_settings_page_without_a_key_names_the_switch(ai_client, phone):
    switch(phone, ai_enabled=False)
    current = config(ai_client, phone)
    assert (current["configured"], current["key_set"], current["problem"]) == (
        False,
        False,
        aiconfig.AI_OFF + ".",
    )
    # Auch unter dem alten Titel der App („API-Schlüssel fehlt“) liest sich der Satz richtig.
    assert "Funktionen" in current["problem"]


def test_back_on_the_ideas_come_again(ai_client, phone, fake):
    assert ai_client.patch(CONFIG, json={"key": KEY}, headers=phone.headers).status_code == 200
    stocked(phone)
    switch(phone, ai_enabled=False)
    assert ai_client.post(IDEAS, json={}, headers=phone.headers).status_code == 503
    switch(phone, ai_enabled=True)
    assert ai_client.post(IDEAS, json={}, headers=phone.headers).status_code == 202


def test_the_start_reports_the_switch_as_information(settings, caplog):
    db.initialise(settings.database_path)
    con = db.connect(settings.database_path)
    try:
        with db.transaction(con):
            con.execute("UPDATE settings SET value = 'false' WHERE key = ?", (features.AI,))
    finally:
        con.close()
    caplog.set_level(logging.INFO, logger="stowly")
    with TestClient(create_app(settings)):
        pass
    lines = [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if "KI-Vorschläge" in record.getMessage()
    ]
    assert lines == [(logging.INFO, f"KI-Vorschläge: {aiconfig.AI_OFF}.")]
