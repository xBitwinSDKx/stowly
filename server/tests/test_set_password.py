"""``python -m stowly --set-password``: das Haushalts-Passwort im Terminal neu setzen, etwa ein vergessenes.

Die Eingaben kommen hier aus einem Ersatz für ``getpass``; der echte fragt ohne Anzeige.
"""

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from support import TEST_PASSWORD, Device

import stowly.__main__ as entry
from stowly import auth, db, rescue
from stowly.app import create_app
from stowly.config import CONFIG_ERROR, Settings
from stowly.contract.limits import LIMITS

NEW = "ein-neues-haushaltspasswort"
WAY_OUT = (
    "Bitte den Ordner, den Docker als {folder} einbindet, stowly geben, auf dem Rechner (am NAS per SSH): "
    "sudo chown -R 10001:10001 <Ordner>. Am NAS ist <Ordner> etwa /volume1/docker/stowly; bei einem Volume "
    "nennt ihn docker volume inspect. Dann den Befehl noch einmal aufrufen."
)


@dataclass(frozen=True)
class Run:
    """Ein Aufruf: Exit-Code, Standardausgabe, Standardfehlerausgabe und die gestellten Fragen."""

    code: int
    out: str
    err: str
    asked: list[str]


@pytest.fixture
def set_password(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Callable[..., Run]:
    """``main(["--set-password", "--data-dir", …])`` mit den Antworten ``answers`` auf die Fragen; eine
    Ausnahme als Antwort wird geworfen (Strg+D, Strg+C)."""

    def run(
        *answers: str | BaseException, env: dict[str, str] | None = None, data_dir: Path | None = None
    ) -> Run:
        queue = list(answers)
        asked: list[str] = []

        def fake(prompt: str = "Password: ") -> str:
            asked.append(prompt)
            answer = queue.pop(0) if queue else EOFError()
            if isinstance(answer, BaseException):
                raise answer
            return answer

        with monkeypatch.context() as patch:
            patch.setattr(entry.getpass, "getpass", fake)
            for name, value in (env or {}).items():
                patch.setenv(name, value)
            capsys.readouterr()
            code = entry.main(["--set-password", "--data-dir", str(data_dir or settings.data_dir)])
            output = capsys.readouterr()
        return Run(code, output.out, output.err, asked)

    return run


@pytest.fixture
def same_user(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    """Der Aufruf läuft als Besitzer der Datenbank, auch unter Windows (dort gibt es ``os.geteuid`` nicht)."""
    owner = settings.database_path.stat().st_uid
    monkeypatch.setattr(os, "geteuid", lambda: owner, raising=False)


def stored(settings: Settings) -> str | None:
    con = db.connect(settings.database_path)
    try:
        return auth.stored_hash(con)
    finally:
        con.close()


def server_events(settings: Settings) -> list[tuple[str, str | None, dict]]:
    con = db.connect(settings.database_path)
    try:
        return [
            (row["type"], row["device_id"], json.loads(row["data"]))
            for row in con.execute("SELECT * FROM events WHERE entity = 'server' ORDER BY id")
        ]
    finally:
        con.close()


def login(client: TestClient, password: str) -> int:
    return client.post("/api/auth/login", json={"password": password, "device_name": "Laptop"}).status_code


# --- Setzen ----------------------------------------------------------------------------------------


def test_the_same_twice_sets_the_password_on_a_running_server(settings, set_password, same_user):
    """Ohne Neustart: Die nächste Anmeldung prüft den neuen Hash, angemeldete Geräte bleiben angemeldet."""
    with TestClient(create_app(settings)) as client:
        phone = Device(client, "Handy")
        run = set_password(NEW, NEW)
        assert (run.code, run.err) == (0, "")
        assert run.out == entry.PASSWORD_SET + "\n"
        assert run.asked == [entry.ASK_PASSWORD, entry.ASK_AGAIN]
        assert login(client, TEST_PASSWORD) == 401
        assert login(client, NEW) == 200
        assert client.get("/api/devices", headers=phone.headers).status_code == 200
    value = stored(settings)
    assert value is not None and auth.verify_password(NEW, value)
    # Im Ereignisprotokoll ohne Gerät; das Passwort steht nirgends.
    assert server_events(settings) == [("server.password_changed", None, {})]
    assert NEW not in run.out + run.err


def test_the_password_follows_the_rules_of_the_app(settings, set_password, same_user):
    shortest, longest = "x" * LIMITS["password_min"], "y" * LIMITS["password"]
    assert set_password(shortest, shortest).code == 0
    assert auth.verify_password(shortest, stored(settings) or "")
    assert set_password(longest, longest).code == 0
    assert auth.verify_password(longest, stored(settings) or "")


@pytest.mark.parametrize(
    ("first", "message"),
    [
        ("", "Kein Passwort eingegeben; nichts geändert."),
        (
            "x" * (LIMITS["password_min"] - 1),
            "Das Passwort ist zu kurz, mindestens 8 Zeichen; nichts geändert.",
        ),
        ("x" * (LIMITS["password"] + 1), "Das Passwort ist zu lang, höchstens 200 Zeichen; nichts geändert."),
    ],
    ids=["leer", "zu-kurz", "zu-lang"],
)
def test_an_unfit_password_changes_nothing_and_is_not_asked_again(
    first, message, settings, set_password, same_user
):
    before = stored(settings)
    run = set_password(first, first)
    assert (run.code, run.out, run.err) == (entry.TASK_FAILURE, "", message + "\n")
    assert run.asked == [entry.ASK_PASSWORD]
    assert stored(settings) == before
    assert server_events(settings) == []


def test_two_different_entries_change_nothing(settings, set_password, same_user):
    before = stored(settings)
    run = set_password(NEW, NEW + "!")
    assert (run.code, run.out) == (entry.TASK_FAILURE, "")
    assert run.err == "Die beiden Eingaben sind verschieden; nichts geändert.\n"
    assert stored(settings) == before
    assert NEW not in run.err


@pytest.mark.parametrize("stop", [EOFError(), KeyboardInterrupt()], ids=["strg-d", "strg-c"])
@pytest.mark.parametrize("answered", [0, 1])
def test_breaking_off_changes_nothing(stop, answered, settings, set_password, same_user):
    before = stored(settings)
    run = set_password(*[NEW] * answered, stop)
    assert (run.code, run.out, run.err) == (entry.TASK_FAILURE, "", "Abgebrochen; nichts geändert.\n")
    assert stored(settings) == before


# --- Wann der Befehl sich weigert -------------------------------------------------------------------


def test_another_user_than_the_owner_of_the_database_is_refused(settings, set_password, monkeypatch):
    """Unter einem anderen Benutzer, etwa als root (``docker exec -u root``), entstünden Dateien, die der
    Server nicht schreiben kann."""
    owner = settings.database_path.stat().st_uid
    monkeypatch.setattr(os, "geteuid", lambda: owner + 1, raising=False)
    before = stored(settings)
    run = set_password(NEW, NEW)
    assert (run.code, run.out, run.asked) == (entry.CONFIG_FAILURE, "", [])
    assert run.err == (
        f"Die Datenbank gehört dem Benutzer mit der Nummer {owner}, dieser Aufruf läuft als {owner + 1}; so "
        "entstünden Dateien, die Stowly nicht schreiben kann. Nichts geändert. Bitte als Benutzer stowly "
        "aufrufen: docker exec -it -u stowly <Container> python -m stowly --set-password\n"
    )
    assert stored(settings) == before


def test_as_stowly_a_foreign_database_is_refused_with_the_way_out(settings, set_password, monkeypatch):
    """Läuft der Aufruf schon als stowly, hülfe ``-u stowly`` nicht; die Meldung nennt ``chown``."""
    owner = settings.database_path.stat().st_uid
    if owner == rescue.IMAGE_UID:
        pytest.skip("Die Datenbank gehört hier schon stowly.")
    monkeypatch.setattr(os, "geteuid", lambda: rescue.IMAGE_UID, raising=False)
    before = stored(settings)
    run = set_password(NEW, NEW)
    assert (run.code, run.out, run.asked) == (entry.CONFIG_FAILURE, "", [])
    assert run.err == (
        f"Die Datenbank {settings.database_path} gehört dem Benutzer mit der Nummer {owner}; dieser Aufruf "
        f"läuft als stowly (10001). Nichts geändert. {WAY_OUT.format(folder=settings.data_dir)}\n"
    )
    assert "-u stowly" not in run.err
    assert stored(settings) == before


def test_without_a_database_nothing_is_created(settings, set_password, same_user, tmp_path):
    empty = tmp_path / "leer"
    run = set_password(NEW, NEW, data_dir=empty)
    assert (run.code, run.out, run.asked) == (entry.TASK_FAILURE, "", [])
    assert run.err == (
        f"Die Datenbank {empty / 'stowly.sqlite3'} gibt es nicht; nichts geändert. Das erste Passwort vergibt "
        "die App.\n"
    )
    assert not empty.exists()


def test_the_environment_counts_as_at_the_start(settings, set_password, same_user):
    """Was den Start verweigert, verweigert auch den Befehl; Hinweise für das Log des Containers lässt er weg."""
    before = stored(settings)
    run = set_password(NEW, NEW, env={"STOWLY_PASSWORD": "aus-der-alten-zeile", "STOWLY_IMAGE_TAG": "0.6.1"})
    assert (run.code, run.out, run.asked) == (entry.CONFIG_FAILURE, "", [])
    lines = run.err.splitlines()
    assert len(lines) == 1 and lines[0].startswith(f"{CONFIG_ERROR}STOWLY_PASSWORD gibt es nicht mehr. ")
    assert "aus-der-alten-zeile" not in run.err
    assert stored(settings) == before


def test_only_the_data_folder_is_needed(settings, set_password, same_user, installed, monkeypatch):
    """Im Image auch ohne Web-App und Paket für den Pi: Der Befehl startet keinen Server."""
    (installed.web_dir / "index.html").unlink()
    installed.pi_bundle.unlink()
    assert set_password(NEW, NEW).code == 0
    assert auth.verify_password(NEW, stored(settings) or "")


def test_a_database_that_cannot_be_written_is_reported(settings, set_password, same_user, monkeypatch):
    def broken(_con, _password):
        raise entry.sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(entry.auth, "set_password", broken)
    run = set_password(NEW, NEW)
    assert (run.code, run.out) == (entry.TASK_FAILURE, "")
    assert run.err == "Das Passwort ließ sich nicht speichern (database is locked); nichts geändert.\n"
    assert NEW not in run.err


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        (8, "attempt to write a readonly database"),
        (1544, "attempt to write a readonly database"),
        (14, "unable to open database file"),
    ],
)
def test_a_data_folder_stowly_may_not_write_names_the_way_out(
    code, reason, settings, set_password, same_user, monkeypatch
):
    """Gehört nur die Datei stowly, nicht aber ``-wal``, ``-shm`` oder der Ordner (SQLITE_READONLY samt
    erweiterter Codes wie SQLITE_READONLY_DIRECTORY, SQLITE_CANTOPEN), nennt die Meldung den Weg wie die
    Weigerung vorher."""

    def broken(_con, _password):
        error = entry.sqlite3.OperationalError(reason)
        error.sqlite_errorcode = code
        raise error

    monkeypatch.setattr(entry.auth, "set_password", broken)
    run = set_password(NEW, NEW)
    assert (run.code, run.out) == (entry.TASK_FAILURE, "")
    assert run.err == (
        f"Das Passwort ließ sich nicht speichern ({reason}); nichts geändert. "
        f"{WAY_OUT.format(folder=settings.data_dir)}\n"
    )
