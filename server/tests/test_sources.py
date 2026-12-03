"""Keine Antwort des Servers nennt die Umgebung als Quelle (docs/plan-0.7.md, Abschnitt 2).

Was die App einstellt, kommt aus der App oder ist die Vorgabe. Der Test geht jede Antwort durch, die eine
Quelle trägt (``source`` und jedes Feld auf ``_source``, auch in Ereignissen), vor und nach dem Einrichten:
Keine ist ``env``. Die früheren Variablen stehen dabei mit eigenen Werten im Prozess. ``python -m stowly``
verweigerte damit den Start (test_environment.py); ``create_app`` liest sie gar nicht, und keiner ihrer Werte
wirkt oder steht in einer Antwort.
"""

from typing import Any

import httpx2
import pyrage
from anthropic_fake import KEY, OTHER_KEY, FakeAnthropic
from fastapi.testclient import TestClient
from ha_fake import BASE, ENTITY, TOKEN, FakeHA
from support import TEST_PASSWORD, without_password

from stowly import config
from stowly.app import create_app
from stowly.config import Settings

# Was eine Quelle sein darf: ConfigSource und BackupFolderSource ohne env, PortSource, AddressSource.
ALLOWED = frozenset({"app", "default", "learned", "manual", "mounted", "data"})
CONTACT = "mailto:betrieb@example.org"
# Die früheren Variablen mit eigenen Werten (die öffentlichen Schlüssel der Sicherung entstehen im Test).
FORMER = {
    "STOWLY_PASSWORD": "passwort-aus-der-umgebung",
    "STOWLY_PUSH_CONTACT": "mailto:umgebung@example.org",
    "STOWLY_BACKUP_TIME": "05:45",
    "STOWLY_UPDATE_REPO": "beispiel/stowly",
    "STOWLY_HA_URL": "http://192.168.1.10:8123",
    "STOWLY_HA_TOKEN": "ha-token-aus-der-umgebung",
    "STOWLY_HA_TODO_ENTITY": "todo.umgebung",
    "STOWLY_HA_SUMMARY_TOKEN": "u" * 40,
    "STOWLY_ANTHROPIC_API_KEY": KEY,
}
READ = ("/api/server-config", "/api/server-config/ha", "/api/server-config/ai", "/api/setup")


def sources(value: Any, path: str = "") -> list[tuple[str, Any]]:
    """Jedes Feld ``source`` oder ``…_source`` in ``value``, mit seinem Pfad."""
    found: list[tuple[str, Any]] = []
    if isinstance(value, dict):
        for key, item in value.items():
            here = f"{path}.{key}" if path else key
            if key == "source" or key.endswith("_source"):
                found.append((here, item))
            found.extend(sources(item, here))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(sources(item, f"{path}[{index}]"))
    return found


def age_key() -> str:
    return str(pyrage.x25519.Identity.generate().to_public())


def test_no_answer_names_the_environment_as_source(settings, monkeypatch):
    environment_key, app_key = age_key(), age_key()
    for name, value in {**FORMER, "STOWLY_BACKUP_RECIPIENTS": environment_key}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("STOWLY_OFF_ENABLED", "0")
    # Der Start verweigerte jeden Namen außer der Uhrzeit, die ohne Wirkung ist.
    refused = {line.split()[1] for line in config.leftovers().errors}
    assert refused == set(FORMER) - {"STOWLY_BACKUP_TIME"} | {"STOWLY_BACKUP_RECIPIENTS"}
    fresh = without_password(settings)
    started = Settings.from_env(data_dir=fresh.data_dir, web_dir=fresh.web_dir)
    assert started == Settings.from_env(
        {"STOWLY_OFF_ENABLED": "0"}, data_dir=fresh.data_dir, web_dir=fresh.web_dir
    )

    answers: dict[str, list[Any]] = {}
    app = create_app(
        started,
        ha_transport=httpx2.MockTransport(FakeHA()),
        update_transport=httpx2.MockTransport(lambda request: httpx2.Response(404)),
        ai_transport=httpx2.MockTransport(FakeAnthropic()),
    )
    with TestClient(app) as client:
        first = client.post("/api/setup/password", json={"password": TEST_PASSWORD, "device_name": "Handy"})
        assert first.status_code == 200, first.text
        headers = {"Authorization": f"Bearer {first.json()['token']}"}
        # Das Passwort aus der Umgebung öffnet nichts.
        wrong = client.post(
            "/api/auth/login", json={"password": FORMER["STOWLY_PASSWORD"], "device_name": "Umgebung"}
        )
        assert wrong.status_code == 401

        def keep(label: str, response: httpx2.Response, status: int = 200) -> dict:
            assert response.status_code == status, (label, response.text)
            for value in (*FORMER.values(), environment_key):
                if value != FORMER["STOWLY_BACKUP_TIME"]:  # eine Uhrzeit stünde auch in Zeitstempeln
                    assert value not in response.text, (label, value)
            answers.setdefault(label, []).append(response.json())
            return response.json()

        before = {path: keep(f"GET {path}", client.get(path, headers=headers)) for path in READ}
        keep(
            "PATCH /api/server-config",
            client.patch(
                "/api/server-config",
                json={
                    "push_contact": CONTACT,
                    "update_enabled": True,
                    "backup_time": "04:15",
                    "backup_recipients": [app_key],
                    "current_password": TEST_PASSWORD,
                },
                headers=headers,
            ),
        )
        keep(
            "PATCH /api/server-config/ha",
            client.patch(
                "/api/server-config/ha", json={"url": BASE, "token": TOKEN, "entity": ENTITY}, headers=headers
            ),
        )
        keep(
            "POST /api/server-config/ha/sensor-token",
            client.post("/api/server-config/ha/sensor-token", headers=headers),
            201,
        )
        keep(
            "PATCH /api/server-config/ai",
            client.patch(
                "/api/server-config/ai",
                json={"key": OTHER_KEY, "model": "claude-sonnet-5-5"},
                headers=headers,
            ),
        )
        after = {path: keep(f"GET {path}", client.get(path, headers=headers)) for path in READ}
        events = keep(
            "GET /api/events",
            client.get("/api/events", params={"entity": "server", "limit": 500}, headers=headers),
        )["events"]

    found = [
        (f"{label} {path}", value)
        for label, bodies in answers.items()
        for body in bodies
        for path, value in sources(body)
    ]
    assert len(found) >= 30, found  # der Gang durch die Antworten findet die Quellen
    assert [entry for entry in found if entry[1] not in ALLOWED] == []

    # Vorher gilt die Vorgabe, nicht die Umgebung; nachher die App.
    config_before, config_after = before["/api/server-config"], after["/api/server-config"]
    assert (config_before["push"], config_before["update"]["enabled"]) == (
        {"contact": None, "source": "default"},
        False,
    )
    assert (config_before["backup"]["time"], config_before["backup"]["recipients"]) == ("03:30", [])
    assert (config_after["push"]["source"], config_after["update"]["source"]) == ("app", "app")
    backup = config_after["backup"]
    assert (backup["time"], backup["time_source"], backup["recipients_source"]) == ("04:15", "app", "app")
    assert [entry["key"] for entry in backup["recipients"]] == [app_key]
    assert before["/api/server-config/ha"]["source"] == "default"
    assert before["/api/server-config/ha"]["sensor"]["source"] == "default"
    ha = after["/api/server-config/ha"]
    assert (ha["source"], ha["url"], ha["entity"], ha["sensor"]["source"]) == ("app", BASE, ENTITY, "app")
    assert (before["/api/server-config/ai"]["source"], before["/api/server-config/ai"]["configured"]) == (
        "default",
        False,
    )
    assert (after["/api/server-config/ai"]["source"], after["/api/server-config/ai"]["model_source"]) == (
        "app",
        "app",
    )
    assert {before["/api/setup"]["password_source"], after["/api/setup"]["password_source"]} == {"app"}
    assert [event["data"] for event in events if event["type"] == "server.password_set"] == [
        {"source": "app"}
    ]
