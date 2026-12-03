"""Gemeinsame Bausteine der Server-Tests.

Jeder Test bekommt eine eigene, leere Datenbank in einem temporären Verzeichnis.
Kein Test spricht mit einem fremden Dienst: Open Food Facts ist abgeschaltet und wird
nur in den Tests eingeschaltet, die es prüfen, und dann mit einem Ersatz-Transport.
"""

import dataclasses
import json
import logging
import os
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient
from support import QUICK, TEST_PASSWORD, Device, Launch, ServerClock, store_password

import stowly.__main__ as entry
from stowly import auth, config, db, pairing, serverconfig
from stowly.app import create_app
from stowly.config import Settings
from stowly.updater import command

REPO_ROOT = Path(__file__).resolve().parents[2]
# Der Ort, wie config.py ihn ermittelt; in den Tests ersetzt ihn ``never_real_data``.
REAL_PLACE = config._place
# Der Datenordner des Images (/data). Unter Windows ist das der Ordner data im Wurzelverzeichnis des Laufwerks,
# auf dem die Tests laufen, und dort können fremde Dateien liegen.
IMAGE_DATA = config.INSTALLED.data_dir

__all__ = ["REPO_ROOT", "TEST_PASSWORD"]

# So rechnet scrypt in den Tests (N = 2^4 statt 2^15): Fast jeder Test legt das Passwort als Hash an und meldet
# Geräte damit an, und mit voller Stärke kostete jedes Mal rund 60 Millisekunden.
QUICK_SCRYPT_LN = 4


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "full_scrypt: der Test rechnet scrypt mit der Stärke des Betriebs (N = 2^15)"
    )


@pytest.fixture(autouse=True)
def quick_scrypt(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Schneller Hash des Passworts, außer der Test prüft die echte Stärke (``full_scrypt``).

    Geprüft wird ein Hash immer mit den Werten, die in ihm stehen: Beides passt so zusammen.
    """
    if request.node.get_closest_marker("full_scrypt") is None:
        monkeypatch.setattr(auth, "SCRYPT_LN", QUICK_SCRYPT_LN)


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sicherheitsnetz: Kein Test kommt je wirklich ins Netz, auch nicht aus Versehen.

    Der Test-Client und ``httpx2.MockTransport`` sind davon nicht berührt; nur der echte
    Transport von httpx2 verweigert den Dienst, und zwar mit ``pytest.fail``: Das ist keine
    ``Exception``, also macht kein ``except Exception`` daraus still einen Verbindungsfehler (das SDK
    von Anthropic täte das mit einem ``AssertionError``; test_claude.py prüft es).
    """

    def refuse(_self: object, request: httpx2.Request) -> httpx2.Response:
        pytest.fail(f"Ein Test wollte wirklich ins Netz: {request.method} {request.url}")

    async def refuse_async(_self: object, request: httpx2.Request) -> httpx2.Response:
        pytest.fail(f"Ein Test wollte wirklich ins Netz: {request.method} {request.url}")

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", refuse)
    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", refuse_async)
    # Die Rückprüfung beim Koppeln fragt einen Pi im Heimnetz: in Tests nie wirklich. Der Ersatz tut, als
    # antworte der Pi unter jeder gemeldeten Adresse; Tests der Rückprüfung setzen ihren eigenen.
    monkeypatch.setattr(pairing, "proves", lambda _address, _token, _digest: True)


@pytest.fixture(autouse=True)
def no_stowly_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Kein Test erbt eine Variable ``STOWLY_*`` aus der Umgebung, in der pytest läuft: Was ``python -m
    stowly`` aus der Umgebung liest oder dort nennt, setzt jeder Test selbst."""
    for name in list(os.environ):
        if name.upper().startswith("STOWLY_"):
            monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def no_backups_mount(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Kein Test sieht einen echten Ordner ``/backups`` des Rechners (serverconfig.backup_folder): Die
    Sicherungen gehen in ``<data>/backups``. Tests mit eigenem Ordner binden ihn ein (``support.mount_backups``)."""
    monkeypatch.setattr(serverconfig, "MOUNTINFO", tmp_path_factory.getbasetemp() / "keine-mountinfo")


@pytest.fixture(autouse=True)
def no_own_container(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Kein Test hält den Rechner der Tests für einen Container von Stowly (updater.command): Ohne eigene
    Container-ID gibt es keinen Befehl für den Updater, wo auch immer die Tests laufen. Tests des Befehls
    nennen ihre eigene ``mountinfo``."""
    monkeypatch.setattr(command, "MOUNTINFO", tmp_path_factory.getbasetemp() / "keine-mountinfo")


@pytest.fixture(autouse=True)
def never_real_data(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sicherheitsnetz: Kein Test liest oder schreibt in einem echten Datenordner. Das sind zwei:

    * ``data/`` im Repository: Beim Entwickeln liegen dort echte Daten, Datenbank, CA und Schlüssel. Dorthin
      zeigt der Ort des Quell-Checkouts.
    * ``/data``, der Ort des Images: Unter Windows ist das ein Ordner auf dem Laufwerk der Tests, und dort
      können fremde Dateien liegen. Dorthin zeigt der Ort, sobald ein Test „installiert“ spielt, ohne den
      Ort zu ersetzen (``installed`` ersetzt ihn).

    Nennt ein Test seinen Datenordner nicht (``data_dir=``, ``--data-dir``), zeigt der Ort (``config._place``)
    in den Tests stattdessen unter eine Datei: Jeder Zugriff scheitert laut, statt still dort zu landen. Wer
    den echten Ort nur ansehen will, nimmt ``real_place``. Dazu öffnet ``db.connect`` in beiden Ordnern nie
    eine Datenbank, auch nicht auf ausdrücklichen Wunsch.
    """
    blocker = tmp_path_factory.getbasetemp() / "kein-datenordner"
    blocker.touch(exist_ok=True)
    real_folders = (REPO_ROOT / "data", IMAGE_DATA)

    def place() -> config.Place:
        found = REAL_PLACE()
        if found.data_dir not in real_folders:
            return found
        return dataclasses.replace(found, data_dir=blocker / "data")

    monkeypatch.setattr(config, "_place", place)
    real = db.connect
    forbidden = [os.path.normcase(os.path.abspath(folder)) for folder in real_folders]

    def guarded(path: Path | str) -> sqlite3.Connection:
        if str(path) != ":memory:":
            target = os.path.normcase(os.path.abspath(str(path)))
            for folder in forbidden:
                if target == folder or target.startswith(folder.rstrip(os.sep) + os.sep):
                    pytest.fail(f"Ein Test wollte eine echte Datenbank öffnen: {path}")
        return real(path)

    monkeypatch.setattr(db, "connect", guarded)


@pytest.fixture
def real_place(monkeypatch: pytest.MonkeyPatch) -> None:
    """Der echte Ort, wie config.py ihn ermittelt, samt ``data/`` im Repository oder ``/data``: nur für Tests,
    die ihn ansehen und dort nichts lesen oder schreiben (``never_real_data``)."""
    monkeypatch.setattr(config, "_place", REAL_PLACE)


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> config.Place:
    """Stowly läuft installiert wie im Image (``config._in_source_checkout()`` ist falsch). Adresse und Ports
    sind die des Images; die Ordner und das Paket für den Pi liegen unter ``tmp_path``, die Web-App gebaut, das
    Paket vorhanden. Liefert diesen Ort; ein Test nimmt ihm weg, was fehlen soll."""
    app = tmp_path / "app"
    (app / "web").mkdir(parents=True)
    (app / "web" / "index.html").write_text("<!doctype html><title>Stowly</title>", encoding="utf-8")
    (app / "pi-bundle.tar.gz").write_bytes(b"ein Paket aus dem Bau")
    place = dataclasses.replace(
        config.INSTALLED, data_dir=tmp_path / "data", web_dir=app / "web", pi_bundle=app / "pi-bundle.tar.gz"
    )
    monkeypatch.setattr(config, "INSTALLED", place)
    monkeypatch.setattr(config, "_in_source_checkout", lambda: False)
    return place


@pytest.fixture
def launch(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Callable[..., Launch]:
    """``python -m stowly`` im Prozess: ``launch(argv, env)`` setzt ``env`` für diesen einen Start in die
    Umgebung, ruft ``main`` und liefert einen ``Launch`` (Exit-Code, Standardfehlerausgabe, Einstellungen).

    Der Start geht bis zu den Listenern: Datenordner, Datenbank, CA und App entstehen wirklich, nur lauscht
    nichts, und das Logging der Tests bleibt. Mit ``quick=True`` endet ``main`` schon vor dem Datenordner mit
    ``QUICK``; das genügt, wo es nur um die Umgebung und die Argumente geht.
    """

    def run(argv: list[str], env: Mapping[str, str] | None = None, *, quick: bool = False) -> Launch:
        capsys.readouterr()
        seen: list[Settings] = []

        async def serve(self: entry.Listeners) -> int:
            seen.append(self.settings)
            return 0

        def rescue(settings: Settings, problem: str) -> int:
            if not quick:
                pytest.fail(f"Der Start landete auf der Hilfeseite: {problem}")
            seen.append(settings)
            return QUICK

        with monkeypatch.context() as patch:
            for name, value in (env or {}).items():
                patch.setenv(name, value)
            patch.setattr(entry, "configure_logging", lambda _level: None)
            patch.setattr(entry.Listeners, "serve", serve)
            patch.setattr(entry.rescue, "run", rescue)
            if quick:
                patch.setattr(entry.rescue, "data_dir_problem", lambda _path: "Halt für den Test")
            code = entry.main(argv)
        assert len(seen) <= 1
        return Launch(code, tuple(capsys.readouterr().err.splitlines()), seen[0] if seen else None)

    return run


@pytest.fixture(autouse=True)
def responses_keep_the_contract(
    request: pytest.FixtureRequest, caplog: pytest.LogCaptureFixture
) -> Iterator[None]:
    """Jede Sync-Antwort muss dem Vertrag entsprechen.

    Im Betrieb liefert der Server eine Antwort, die den Vertrag verletzt, trotzdem aus
    und meldet es im Log (damit die Geräte nicht stecken bleiben). Im Test ist genau
    diese Meldung ein Fehler, außer der Test prüft das Verhalten selbst.
    """
    yield
    if request.node.get_closest_marker("allow_contract_violation"):
        return
    broken = [
        record
        for record in caplog.get_records("call")
        if record.name == "stowly.sync"
        and record.levelno >= logging.ERROR
        and "verletzt den Vertrag" in record.message
    ]
    assert not broken, f"Sync-Antwort verletzt den Vertrag: {broken[0].exc_text or broken[0].message}"


@pytest.fixture
def web_dir(tmp_path: Path) -> Path:
    """Eine winzige „gebaute" Web-App."""
    root = tmp_path / "web"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(
        "<!doctype html><title>Stowly</title><div id=root></div>", encoding="utf-8"
    )
    (root / "assets" / "app-abc123.js").write_text("console.log('stowly')", encoding="utf-8")
    (root / "sw.js").write_text("// service worker", encoding="utf-8")
    (root / "manifest.webmanifest").write_text("{}", encoding="utf-8")
    return root


@pytest.fixture
def settings(tmp_path: Path, web_dir: Path) -> Settings:
    """Ein Server mit eigenem Datenordner, ohne Open Food Facts. Der Haushalt hat sein Passwort
    ``TEST_PASSWORD`` schon (``store_password``); ohne Passwort: ``support.without_password``."""
    settings = Settings.from_env({"STOWLY_OFF_ENABLED": "0"}, data_dir=tmp_path / "data", web_dir=web_dir)
    store_password(settings, TEST_PASSWORD)
    return settings


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def vectors() -> dict:
    """Die gemeinsamen Beispiele von Server und Web-App."""
    return json.loads((REPO_ROOT / "docs" / "vectors.json").read_text(encoding="utf-8"))


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> ServerClock:
    """Hält die Serveruhr an: Wirksame Zeitpunkte lassen sich so genau vorhersagen."""
    server_clock = ServerClock()
    monkeypatch.setattr("stowly.api.sync.server_now", server_clock.now)
    return server_clock


@pytest.fixture
def make_device(client: TestClient, clock: ServerClock) -> Callable[..., Device]:
    """Meldet ein Gerät an und holt mit einem ersten Sync den Bestand."""

    def factory(name: str = "Testgerät", *, clock_offset_s: float = 0.0, sync: bool = True) -> Device:
        device = Device(client, name, clock=clock, clock_offset_s=clock_offset_s)
        if sync:
            device.sync()
        return device

    return factory


@pytest.fixture
def con(settings: Settings, client: TestClient) -> Iterator[sqlite3.Connection]:
    """Direkter Blick in die Datenbank des laufenden Servers."""
    connection = db.connect(settings.database_path)
    yield connection
    connection.close()
