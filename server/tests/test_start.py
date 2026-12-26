"""Der Start (``python -m stowly``): ``--check`` und die unvollständige Installation (Exit-Code 3), die
Argumente samt ihren Absagen, die Hilfe. Was die Umgebung beim Start bewirkt, prüft test_environment.py."""

import pytest
from support import QUICK, Launch, named

import stowly.__main__ as entry
from stowly import __version__, auth, config, db
from stowly.config import CONFIG_ERROR, DEV_PASSWORD, NO_EFFECT

CONFIG_FAILURE = entry.CONFIG_FAILURE
STARTUP_FAILURE = entry.STARTUP_FAILURE
INCOMPLETE = "Die Installation ist unvollständig: "
NOT_BUILT = "Hinweis: Die Web-App ist nicht gebaut; es antwortet nur die Schnittstelle unter /api."


# --- Die Installation ------------------------------------------------------------------------------


def test_check_passes_a_complete_image_and_needs_no_data_dir(installed, launch):
    assert launch(["--check"]) == Launch(0, (), None)
    assert not installed.data_dir.exists()


@pytest.mark.parametrize(
    ("remove", "sentence"),
    [
        (["index"], "Es fehlt die Web-App ({index})."),
        (["bundle"], "Es fehlt das Paket für den Raspberry Pi ({bundle})."),
        (
            ["index", "bundle"],
            "Es fehlen die Web-App ({index}) und das Paket für den Raspberry Pi ({bundle}).",
        ),
    ],
    ids=["ohne-web-app", "ohne-pi-paket", "ohne-beides"],
)
def test_an_incomplete_image_fails_the_check_and_does_not_start(remove, sentence, installed, launch):
    files = {"index": installed.web_dir / "index.html", "bundle": installed.pi_bundle}
    for part in remove:
        files[part].unlink()
    problem = INCOMPLETE + sentence.format(**files)
    assert launch(["--check"]) == Launch(STARTUP_FAILURE, (problem,), None)
    # Der Befehl des Images: dieselbe Prüfung, und Schluss, bevor irgendetwas entsteht.
    assert launch([]) == Launch(STARTUP_FAILURE, (f"{problem} Stowly startet nicht.",), None)
    assert not installed.data_dir.exists()


def test_an_empty_file_or_a_folder_is_no_web_app(installed, launch):
    index = installed.web_dir / "index.html"
    index.write_bytes(b"")
    assert launch(["--check"]).code == STARTUP_FAILURE
    index.unlink()
    index.mkdir()
    assert launch(["--check"]).code == STARTUP_FAILURE


def test_check_looks_only_at_the_installation(installed, launch):
    """Die Umgebung gehört zum Start des Containers, nicht zum Bau des Images: ``--check`` liest sie nicht."""
    env = {"STOWLY_PORT": "9000", "STOWLY_TIMEZONE": "Mars/Olympus", "STOWLY_OFF_ENABLD": "1"}
    assert launch(["--check"], env) == Launch(0, (), None)
    assert not installed.data_dir.exists()


def test_an_incomplete_image_names_its_leftovers_first(installed, launch):
    (installed.web_dir / "index.html").unlink()
    started = launch([], {"STOWLY_IMAGE_TAG": "0.6.1"})
    assert started.code == STARTUP_FAILURE and len(started.lines) == 2
    assert named(started.lines[0], NO_EFFECT) == ["STOWLY_IMAGE_TAG"]
    assert started.lines[1].startswith(INCOMPLETE) and started.lines[1].endswith(" Stowly startet nicht.")


def test_in_the_checkout_check_wants_the_built_app_and_the_sources_for_the_pi(
    web_dir, tmp_path, launch, monkeypatch
):
    """Im Quell-Checkout baut der Server das Paket für den Pi aus pi/ und print/. ``--check`` prüft dasselbe wie
    im Image, nur der Start bleibt davon frei (``test_in_the_checkout_the_server_starts_without_a_built_app``)."""
    assert launch(["--check", "--web-dir", str(web_dir)]) == Launch(0, (), None)
    missing = tmp_path / "nicht-gebaut"
    assert launch(["--check", "--web-dir", str(missing)]) == Launch(
        STARTUP_FAILURE, (f"{INCOMPLETE}Es fehlt die Web-App ({missing / 'index.html'}).",), None
    )
    monkeypatch.setattr(entry.pi_bundle, "in_source_checkout", lambda: False)
    assert launch(["--check", "--web-dir", str(web_dir)]) == Launch(
        STARTUP_FAILURE,
        (
            f"{INCOMPLETE}Es fehlt das Paket für den Raspberry Pi (die Ordner pi/ und print/ des Repositorys).",
        ),
        None,
    )


def test_in_the_checkout_the_server_starts_without_a_built_app(web_dir, tmp_path, launch):
    data = ["--data-dir", str(tmp_path / "data")]
    built = launch([*data, "--web-dir", str(web_dir)])
    assert (built.code, built.lines) == (0, ())
    missing = tmp_path / "nicht-gebaut"
    started = launch([*data, "--web-dir", str(missing)])
    assert (started.code, started.lines) == (0, (NOT_BUILT,))
    assert started.settings is not None and started.settings.web_dir == missing


# --- Die Argumente ---------------------------------------------------------------------------------


def test_the_arguments_move_the_place(tmp_path, launch):
    started = launch(
        [
            "--host",
            "0.0.0.0",
            "--port",
            "9000",
            "--https-port",
            "9443",
            "--data-dir",
            str(tmp_path / "daten"),
            "--web-dir",
            str(tmp_path / "web"),
        ],
        quick=True,
    )
    assert (started.code, started.lines) == (QUICK, ())
    settings = started.settings
    assert (settings.host, settings.port, settings.https_port) == ("0.0.0.0", 9000, 9443)
    assert (settings.data_dir, settings.web_dir) == (tmp_path / "daten", tmp_path / "web")


def test_without_arguments_the_place_is_the_one_of_the_code(installed, launch):
    image = launch([], quick=True).settings
    assert (image.host, image.port, image.https_port) == ("0.0.0.0", 8010, 8443)
    assert (image.data_dir, image.web_dir, image.pi_bundle) == (
        installed.data_dir,
        installed.web_dir,
        installed.pi_bundle,
    )
    moved = launch(["--port", "9000"], quick=True).settings
    assert (moved.host, moved.port, moved.https_port) == ("0.0.0.0", 9000, 8443)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--port", "0"], "--port: Erwartet ist ein Port von 1 bis 65535."),
        (["--port", "65536"], "--port: Erwartet ist ein Port von 1 bis 65535."),
        (["--https-port", "0"], "--https-port: Erwartet ist ein Port von 1 bis 65535."),
        (["--https-port", "70000"], "--https-port: Erwartet ist ein Port von 1 bis 65535."),
        (
            ["--port", "9000", "--https-port", "9000"],
            "--port und --https-port: HTTP und HTTPS brauchen verschiedene Ports.",
        ),
    ],
)
def test_ports_that_cannot_work_are_a_configuration_error(arguments, message, launch):
    assert launch(arguments, quick=True) == Launch(CONFIG_FAILURE, (CONFIG_ERROR + message,), None)


def test_in_the_image_http_cannot_take_the_port_of_https(installed, launch):
    assert launch(["--port", "8443"], quick=True) == Launch(
        CONFIG_FAILURE,
        (f"{CONFIG_ERROR}--port und --https-port: HTTP und HTTPS brauchen verschiedene Ports.",),
        None,
    )


@pytest.mark.parametrize("option", ["--port", "--https-port"])
def test_a_port_is_a_number(option, launch, capsys):
    with pytest.raises(SystemExit) as stop:
        launch([option, "achtzig"])
    assert stop.value.code == CONFIG_FAILURE  # argparse endet selbst mit 2, wie ein Konfigurationsfehler
    assert option in capsys.readouterr().err


@pytest.mark.parametrize(
    ("option", "field", "service"),
    [
        ("--off-url", "off_url", config.OFF_URL),
        ("--anthropic-url", "anthropic_base_url", "https://api.anthropic.com"),
        ("--recall-url", "recall_url", config.RECALL_URL),
    ],
)
def test_a_stand_in_for_a_service_needs_dev_and_this_computer(option, field, service, launch):
    plain = launch([], quick=True).settings
    assert (plain.off_url, plain.anthropic_base_url, plain.recall_url) == (
        config.OFF_URL,
        None,
        config.RECALL_URL,
    )
    stand_in = launch(["--dev", option, "http://127.0.0.1:9/"], quick=True)
    assert (stand_in.code, stand_in.lines) == (QUICK, ())
    assert getattr(stand_in.settings, field) == "http://127.0.0.1:9"

    without_dev = f"{option}: nur zusammen mit --dev erlaubt; im Betrieb spricht Stowly immer mit {service}."
    assert launch([option, "http://127.0.0.1:9"], quick=True) == Launch(
        CONFIG_FAILURE, (CONFIG_ERROR + without_dev,), None
    )
    elsewhere = f"{option}: Erwartet ist http://127.0.0.1:<port> (ein nachgebildeter Dienst der Tests)."
    for url in (
        "https://127.0.0.1:9",
        "http://localhost:9",
        "http://stowly.example:9",
        "http://127.0.0.1",
        "http://127.0.0.1:0",
        "http://127.0.0.1:65536",
        "http://127.0.0.1:9/v1",
        "127.0.0.1:9",
    ):
        assert launch(["--dev", option, url], quick=True) == Launch(
            CONFIG_FAILURE, (CONFIG_ERROR + elsewhere,), None
        ), url


def test_only_the_argument_switches_on_development_mode(launch):
    assert launch([], quick=True).settings.dev is False
    assert launch(["--dev"], quick=True).settings.dev is True


def test_development_mode_stores_its_password_at_the_first_start(tmp_path, web_dir, launch):
    """Das feste Passwort steht als Hash in der Datenbank wie jedes andere; die Hilfe nennt es."""
    data = tmp_path / "data"
    started = launch(["--dev", "--data-dir", str(data), "--web-dir", str(web_dir)])
    assert (started.code, started.lines) == (0, ())
    con = db.connect(data / "stowly.sqlite3")
    try:
        stored = auth.stored_hash(con)
    finally:
        con.close()
    assert stored is not None and auth.verify_password(DEV_PASSWORD, stored)


@pytest.mark.parametrize(
    ("arguments", "env"),
    [
        (["--port", "9000"], {"STOWLY_PORT": "9000"}),
        (["--data-dir", "/srv/stowly"], {"STOWLY_DATA_DIR": "/srv/stowly"}),
        (["--dev"], {"STOWLY_DEV": "1"}),
        (["--dev", "--off-url", "http://127.0.0.1:9"], {"STOWLY_OFF_URL": "http://127.0.0.1:9"}),
    ],
    ids=["port", "daten", "dev", "off-url"],
)
def test_an_argument_does_not_excuse_a_refused_variable(arguments, env, launch):
    """Die Zeile muss aus der Umgebung des Containers verschwinden, auch wenn ein Argument dasselbe sagt."""
    started = launch(arguments, env, quick=True)
    (name,) = env
    assert (started.code, started.settings, len(started.lines)) == (CONFIG_FAILURE, None, 1)
    assert started.lines[0].startswith(f"{CONFIG_ERROR}{name} ")


def test_new_dataset_keeps_quiet_about_leftovers_but_not_about_refusals(tmp_path, launch):
    data = tmp_path / "daten"
    quiet = launch(["--data-dir", str(data), "--new-dataset"], {"STOWLY_IMAGE_TAG": "0.4.0"})
    assert quiet == Launch(1, (f"Die Datenbank {data / 'stowly.sqlite3'} gibt es nicht.",), None)
    refused = launch(["--data-dir", str(data), "--new-dataset"], {"STOWLY_DATA_DIR": "/srv/stowly"})
    assert (refused.code, len(refused.lines)) == (CONFIG_FAILURE, 1)
    assert refused.lines[0].startswith(f"{CONFIG_ERROR}STOWLY_DATA_DIR ")


# --- Hilfe und Version -----------------------------------------------------------------------------


def test_the_help_names_every_argument_and_no_removed_variable(capsys):
    with pytest.raises(SystemExit) as stop:
        entry.main(["--help"])
    assert stop.value.code == 0
    text = capsys.readouterr().out
    for option in (
        "--dev",
        "--host",
        "--port",
        "--https-port",
        "--data-dir",
        "--web-dir",
        "--off-url",
        "--anthropic-url",
        "--recall-url",
        "--new-dataset",
        "--check",
        "--set-password",
        "--version",
    ):
        assert option in text
    for name in (*config.REFUSED, *config.OBSOLETE):
        assert name not in text
    assert f"'{DEV_PASSWORD}'" in text


@pytest.mark.parametrize(
    "tasks",
    [["--check", "--set-password"], ["--new-dataset", "--set-password"], ["--check", "--new-dataset"]],
)
def test_one_task_at_a_time(tasks, capsys):
    with pytest.raises(SystemExit) as stop:
        entry.main(tasks)
    assert stop.value.code == CONFIG_FAILURE  # argparse endet selbst mit 2
    assert "not allowed with" in capsys.readouterr().err


def test_the_version(capsys):
    with pytest.raises(SystemExit) as stop:
        entry.main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out == f"stowly {__version__}\n"
