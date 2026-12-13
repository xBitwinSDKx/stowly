"""Das Zugriffslog ohne den Schlüssel des Kalender-Abos (seit 0.8.0; docs/plan-0.8.md, Teil 6;
stowly/accesslog.py, stowly/__main__.py, stowly/rescue.py).

Der Filter sitzt an den Loggern ``uvicorn.access`` und ``uvicorn.asgi``, nicht an einem Handler: So übersteht
er jeden neuen ``uvicorn.Config`` (der das Logging mit ``dictConfig`` neu einrichtet), auch einen zweiten
Listener nach einem Neustart im selben Prozess, und gilt mit ``--log-level trace``.
"""

import http.client
import logging
import threading
import time

import pytest
import uvicorn
from fastapi.testclient import TestClient
from support import Device

from stowly import __main__ as entry
from stowly import accesslog, rescue
from stowly.app import create_app

KEY = "Kalenderschluessel-" + "k" * 24
LOGGERS = ("stowly", "stowly_print", "uvicorn", "uvicorn.error", "uvicorn.access", "uvicorn.asgi")


@pytest.fixture
def logging_state():
    """Was die Tests am Logging ändern (``configure_logging``, ``uvicorn.Config``), kommt danach zurück:
    Handler, Stufe, Weitergabe und Filter. Sonst sähe ``caplog`` in späteren Tests nichts mehr."""
    saved = {}
    for name in LOGGERS:
        logger = logging.getLogger(name)
        saved[name] = (logger.handlers[:], logger.level, logger.propagate, logger.filters[:])
    yield
    for name, (handlers, level, propagate, filters) in saved.items():
        logger = logging.getLogger(name)
        logger.handlers[:] = handlers
        logger.setLevel(level)
        logger.propagate = propagate
        logger.filters[:] = filters


def without_filter() -> None:
    for name in accesslog.LOGGERS:
        logger = logging.getLogger(name)
        logger.filters[:] = [
            item for item in logger.filters if not isinstance(item, accesslog.HideCalendarKey)
        ]


def filtered() -> bool:
    """Steht der Filter an beiden Loggern, je genau einmal?"""
    return all(
        sum(isinstance(item, accesslog.HideCalendarKey) for item in logging.getLogger(name).filters) == 1
        for name in accesslog.LOGGERS
    )


async def nothing(scope, receive, send) -> None:
    return None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"/api/read/v1/calendar/{KEY}.ics", accesslog.HIDDEN),
        (f"/api/read/v1/calendar/{KEY}.ics?alarm=1", accesslog.HIDDEN),
        (f"//api//read/v1/CALENDAR/{KEY}.ics", accesslog.HIDDEN),
        (f"/stowly/api/read/v1/calendar/{KEY}", "/stowly" + accesslog.HIDDEN),
        ("/api/read/v1/expiring?days=3", "/api/read/v1/expiring?days=3"),
        ("/api/read/v1/calendar", "/api/read/v1/calendar"),
        ("/api/devices", "/api/devices"),
    ],
)
def test_what_is_hidden(text, expected):
    assert accesslog.hide(text) == expected


def test_the_filter_sits_at_the_logger_and_survives_every_new_config(logging_state, caplog):
    without_filter()
    entry.configure_logging("info")
    entry.configure_logging("info")
    assert filtered()
    access = logging.getLogger("uvicorn.access")
    for round_number in range(2):
        uvicorn.Config(nothing, log_level="info")  # richtet das Logging mit dictConfig neu ein
        assert filtered()
        access.addHandler(caplog.handler)
        try:
            for method, status in (("GET", 200), ("GET", 404), ("HEAD", 429), ("DELETE", 405)):
                access.info(
                    '%s - "%s %s HTTP/%s" %d',
                    "192.168.1.60:51234",
                    method,
                    f"/api/read/v1/calendar/{KEY}.ics?runde={round_number}",
                    "1.1",
                    status,
                )
        finally:
            access.removeHandler(caplog.handler)
    messages = [record.getMessage() for record in caplog.records if record.name == "uvicorn.access"]
    expected = [
        f'192.168.1.60:51234 - "{method} /api/read/v1/calendar/… HTTP/1.1" {status}'
        for method, status in (("GET", 200), ("GET", 404), ("HEAD", 429), ("DELETE", 405))
    ]
    assert messages == expected * 2


def test_the_scope_at_trace_level_is_hidden_too():
    scope = {
        "type": "http",
        "path": f"/api/read/v1/calendar/{KEY}.ics",
        "raw_path": f"/api/read/v1/cal%65ndar/{KEY}.ics".encode(),
        "query_string": b"x=1",
        "headers": "<...>",
    }
    record = logging.LogRecord(
        "uvicorn.asgi", 5, __file__, 1, "%s [%d] Started scope=%s", ("ASGI", 1, scope), None
    )
    assert accesslog.HideCalendarKey().filter(record) is True
    assert KEY not in record.getMessage()
    hidden = record.args[2]
    assert (hidden["path"], hidden["raw_path"], hidden["query_string"]) == (
        accesslog.HIDDEN,
        accesslog.HIDDEN.encode(),
        b"",
    )
    assert scope["path"] == f"/api/read/v1/calendar/{KEY}.ics"  # die Vorlage bleibt
    # Andere Pfade und Meldungen bleiben, wie sie sind.
    other = {**scope, "path": "/api/devices", "raw_path": b"/api/devices"}
    record = logging.LogRecord(
        "uvicorn.asgi", 5, __file__, 1, "%s [%d] Started scope=%s", ("ASGI", 2, other), None
    )
    accesslog.HideCalendarKey().filter(record)
    assert record.args[2] is other
    # Ein einzelnes Mapping wird zu record.args selbst; auch dann ohne Schlüssel.
    record = logging.LogRecord("uvicorn.asgi", 5, __file__, 1, "%(path)s %(query_string)s", (scope,), None)
    accesslog.HideCalendarKey().filter(record)
    assert record.getMessage() == f"{accesslog.HIDDEN} b''"


def _status(port: int, method: str, target: str) -> int:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        connection.request(method, target)
        response = connection.getresponse()
        response.read()
        return response.status
    finally:
        connection.close()


def test_a_real_server_never_logs_the_key_also_after_a_restart_and_with_trace(
    settings, logging_state, caplog
):
    """Wie im Betrieb: zwei Listener nacheinander im selben Prozess, der zweite mit ``--log-level trace``."""
    without_filter()
    entry.configure_logging("info")
    with TestClient(create_app(settings)) as client:
        device = Device(client, "Handy")
        response = client.post(
            "/api/read-tokens", json={"name": "Kalender", "kind": "calendar"}, headers=device.headers
        )
        path = response.json()["path"]
    key = path.removeprefix("/api/read/v1/calendar/").removesuffix(".ics")
    statuses = []
    for level in ("info", "trace"):
        app = create_app(settings)
        config = uvicorn.Config(
            app, host="127.0.0.1", port=0, lifespan="off", log_level=level, timeout_graceful_shutdown=5
        )
        server = entry.Server(config, app)
        for name in accesslog.LOGGERS:
            logging.getLogger(name).addHandler(caplog.handler)
        thread = threading.Thread(target=server.run, name="stowly-test-accesslog")
        thread.start()
        try:
            for _ in range(500):
                if server.started or not thread.is_alive():
                    break
                time.sleep(0.01)
            assert server.started
            port = server.servers[0].sockets[0].getsockname()[1]
            for method, target in (
                ("GET", path),
                ("GET", f"{path}?alarm=1"),
                ("GET", f"/api/read/v1/calendar/{key}x.ics"),
                ("DELETE", path),
            ):
                statuses.append(_status(port, method, target))
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            for name in accesslog.LOGGERS:
                logging.getLogger(name).removeHandler(caplog.handler)
    assert statuses == [200, 200, 404, 405] * 2
    access = [record.getMessage() for record in caplog.records if record.name == "uvicorn.access"]
    scopes = [record.getMessage() for record in caplog.records if record.name == "uvicorn.asgi"]
    assert len(access) == 8
    assert all("/api/read/v1/calendar/…" in message for message in access)
    assert any("Started scope=" in message and "/api/read/v1/calendar/…" in message for message in scopes)
    for message in access + scopes:
        assert key not in message


def test_the_rescue_page_and_the_listeners_set_the_filter_too(settings, logging_state):
    without_filter()
    rescue.RescueServer(settings, "Der Datenordner ist nicht beschreibbar.")
    assert filtered()
    without_filter()
    entry.Listeners(create_app(settings), settings)
    assert filtered()
    accesslog.install()
    assert filtered()
