"""Das Dockerfile (docs/plan-0.7.md, Abschnitt 3). Ohne Docker: Geprüft wird die Datei selbst.

Das Image setzt keine Umgebungsvariable, und der Ort steht im Code. Was ein Container trotzdem vom Image
erwartet, hält diese Datei mit Literalen fest: Basis-Image, Benutzer, Arbeitsverzeichnis, Volume, Ports und
Befehl. Beim Anwender klont ein Updater den laufenden Container auf das neue Image
(server/stowly/updater/clone.py), und je nachdem, was DSM in sein Profil geschrieben hat, kleben Umgebung,
Befehl und Probe des alten Images am neuen Container. Dazu kommen die Probe mit ihren Zeiten, die
Bau-Argumente, die Prüfung der Installation im Bau und der Ort im Code, an den der Bau die Dateien legt.

Was das gebaute Image wirklich tut, zeigt erst der Image-Test in GitHub Actions (scripts/image_smoke.py).
"""

import json
import re
from pathlib import Path

import pytest

from stowly import config, healthcheck

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "Dockerfile"
# Ein Container, den DSM 6.2 per Mausklick angelegt hat (docker inspect, bereinigt).
FIXTURE = json.loads(
    Path(__file__).with_name("fixtures").joinpath("dsm_container_inspect.json").read_bytes()
)[0]

Instruction = tuple[str, str]


def instructions(text: str) -> list[Instruction]:
    """Die Anweisungen eines Dockerfiles in ihrer Reihenfolge: das Schlüsselwort in Großbuchstaben und der
    Rest in einer Zeile. Fortsetzungen (Backslash am Zeilenende) sind verbunden, Leerraum ist auf ein
    Leerzeichen gekürzt, Kommentare und Leerzeilen fallen weg, auch mitten in einer Anweisung."""
    found: list[Instruction] = []
    pending: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        continued = line.endswith("\\")
        pending.append(line[:-1] if continued else line)
        if not continued:
            keyword, _, rest = " ".join(" ".join(pending).split()).partition(" ")
            found.append((keyword.upper(), rest))
            pending = []
    assert not pending, "Das Dockerfile endet mitten in einer Anweisung."
    return found


def stages(found: list[Instruction]) -> list[list[Instruction]]:
    """Die Stufen: Jede beginnt mit ihrem FROM."""
    result: list[list[Instruction]] = []
    for keyword, rest in found:
        if keyword == "FROM":
            result.append([])
        assert result, f"Vor dem ersten FROM steht {keyword} {rest}."
        result[-1].append((keyword, rest))
    return result


def of(stage: list[Instruction], keyword: str) -> list[str]:
    return [rest for found, rest in stage if found == keyword]


def position(stage: list[Instruction], keyword: str, rest: str) -> int:
    """Wo die Anweisung in der Stufe steht; sie kommt genau einmal vor."""
    assert stage.count((keyword, rest)) == 1, f"{keyword} {rest}"
    return stage.index((keyword, rest))


TEXT = DOCKERFILE.read_text(encoding="utf-8")
ALL = instructions(TEXT)
# Die letzte Stufe ist das Image. Die Stufen davor bauen ihm Teile (Web-App, Paket für den Raspberry Pi) und
# heißen so, wie COPY --from sie nennt.
*BUILDERS, IMAGE = stages(ALL)
NAMED = {stage[0][1].partition(" AS ")[2]: stage for stage in BUILDERS}

PIP = "RUN", next(rest for rest in of(IMAGE, "RUN") if rest.startswith("pip install "))
USER = "USER", "stowly"
CHECK = "RUN", "python -m stowly --check"


def test_the_reader_joins_continuations_and_skips_comments() -> None:
    text = (
        "# Kommentar\n"
        "from node:26-slim AS web\n"
        "\n"
        "RUN  apt-get update \\\n"
        "    # mittendrin\n"
        "    && rm -rf /var/lib/apt/lists/*\n"
        "FROM python:3.12-slim\n"
        'CMD ["python", "-m", "stowly"]\n'
    )
    assert stages(instructions(text)) == [
        [("FROM", "node:26-slim AS web"), ("RUN", "apt-get update && rm -rf /var/lib/apt/lists/*")],
        [("FROM", "python:3.12-slim"), ("CMD", '["python", "-m", "stowly"]')],
    ]


def test_the_image_sets_no_environment_variable() -> None:
    """Keine ENV-Zeile, in keiner Stufe: Ein Container zeigt unter „Umgebung" nur, was das Basis-Image
    mitbringt, und nichts davon klebt später an einem Klon."""
    assert of(ALL, "ENV") == []
    # Auch in keinem Kommentar steht eine gestrichene Variable: Was mit STOWLY_ beginnt, ist das Argument des
    # Baus oder ein Name, den der Server liest.
    assert set(re.findall(r"STOWLY_[A-Z0-9_]+", TEXT)) - {"STOWLY_BROTHER"} <= set(config.ENVIRONMENT)
    assert "PYTHONDONTWRITEBYTECODE" not in TEXT and "PYTHONUNBUFFERED" not in TEXT


def test_the_build_arguments_are_the_two_for_pip_and_the_one_for_brother() -> None:
    """Als ARG gelten sie für die RUN-Zeilen nach ihnen und stehen in keinem Container. Woher das Image
    stammt, sein Tag und das Repository der Releases sind kein Argument des Baus: Der Befehl für den Updater
    fragt Docker nach dem Image, und das Repository steht im Code (``config.UPDATE_REPO``)."""
    assert all(of(stage, "ARG") == [] for stage in BUILDERS)
    assert of(IMAGE, "ARG") == ["PIP_NO_CACHE_DIR=1", "PIP_DISABLE_PIP_VERSION_CHECK=1", "STOWLY_BROTHER=1"]
    # Alle drei stehen vor der Zeile, die pip aufruft. pip liest die beiden ersten aus seiner Umgebung, das
    # dritte entscheidet über die Brother-Bibliothek; sonst nennt keine Anweisung eines davon.
    assert max(position(IMAGE, "ARG", argument) for argument in of(IMAGE, "ARG")) < IMAGE.index(PIP)
    assert [(keyword, rest) for keyword, rest in ALL if "PIP_" in rest] == [
        ("ARG", "PIP_NO_CACHE_DIR=1"),
        ("ARG", "PIP_DISABLE_PIP_VERSION_CHECK=1"),
    ]
    assert [(keyword, rest) for keyword, rest in ALL if "STOWLY_BROTHER" in rest] == [
        ("ARG", "STOWLY_BROTHER=1"),
        PIP,
    ]
    assert 'if [ "$STOWLY_BROTHER" = "1" ]; then pip install' in PIP[1]


def test_what_a_container_expects_of_the_image_stays_as_it_was_in_0_6_1() -> None:
    # Das Basis-Image wechselt nicht: Klebt die Umgebung des alten Images am Klon, passt ihr PATH.
    assert IMAGE[0] == ("FROM", "python:3.12-slim")
    assert of(IMAGE, "WORKDIR") == ["/app"]
    user = (
        "RUN",
        "useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin stowly "
        "&& mkdir -p /data && chown stowly:stowly /data",
    )
    assert of(IMAGE, "USER") == ["stowly"] and position(IMAGE, *user) < IMAGE.index(USER)
    assert of(IMAGE, "VOLUME") == ['["/data"]']
    assert of(IMAGE, "EXPOSE") == ["8010 8443"]
    # Der Befehl ist allein CMD, ohne Argument und ohne ENTRYPOINT davor.
    assert of(ALL, "CMD") == of(IMAGE, "CMD") == ['["python", "-m", "stowly"]']
    assert of(ALL, "ENTRYPOINT") == []


def test_what_sticks_to_a_container_from_dsm_still_fits_the_image() -> None:
    """Lässt sich das alte Image nicht ansehen, klebt am Klon alles: Benutzer, Arbeitsverzeichnis, Befehl
    und Volume des Containers sind dann die von früher und müssen zu diesem Image passen."""
    config_of_container = FIXTURE["Config"]
    assert [config_of_container["User"]] == of(IMAGE, "USER")
    assert [config_of_container["WorkingDir"]] == of(IMAGE, "WORKDIR")
    assert [json.dumps(config_of_container["Cmd"])] == of(IMAGE, "CMD")
    assert [json.dumps(sorted(config_of_container["Volumes"]))] == of(IMAGE, "VOLUME")
    exposed = of(IMAGE, "EXPOSE")[0].split()
    assert {f"{port}/tcp" for port in exposed} >= set(config_of_container["ExposedPorts"])


def test_the_build_puts_everything_where_the_code_looks_for_it_in_the_image(
    monkeypatch: pytest.MonkeyPatch, real_place: None
) -> None:
    """Im Image steht der Ort fest im Code (config.py, installiert): Der Bau legt die Web-App und das Paket für
    den Raspberry Pi genau dorthin, die Daten liegen im Volume, der Server lauscht auf den Ports, die das Image
    anbietet, und die Probe fragt den für HTTP."""
    monkeypatch.setattr(config, "_in_source_checkout", lambda: False)
    installed = config.Settings.from_env({})
    assert (installed.host, installed.port, installed.https_port) == ("0.0.0.0", 8010, 8443)
    assert (installed.data_dir.as_posix(), installed.web_dir.as_posix()) == ("/data", "/app/web")
    assert installed.pi_bundle is not None and installed.pi_bundle.as_posix() == "/app/pi-bundle.tar.gz"

    assert sorted(NAMED) == ["pi-bundle", "web"]
    workdir = position(IMAGE, "WORKDIR", "/app")
    assert workdir < position(IMAGE, "COPY", "--from=web /src/web/dist ./web")
    assert workdir < position(IMAGE, "COPY", "--from=pi-bundle /out/pi-bundle.tar.gz ./pi-bundle.tar.gz")
    assert ("RUN", "npm run build") in NAMED["web"] and of(NAMED["web"], "WORKDIR") == ["/src/web"]
    assert ("RUN", "python -I /build/pi_bundle.py /src /out/pi-bundle.tar.gz") in NAMED["pi-bundle"]
    assert of(IMAGE, "VOLUME") == [json.dumps([installed.data_dir.as_posix()])]
    assert of(IMAGE, "EXPOSE") == [f"{installed.port} {installed.https_port}"]
    assert healthcheck.PORT == installed.port


def test_the_build_ends_when_the_installation_is_incomplete() -> None:
    """``python -m stowly --check`` endet mit 3, wenn die Web-App oder das Paket für den Raspberry Pi fehlt,
    und damit endet der Bau. Die Prüfung läuft, wenn alles an seinem Platz liegt, und als der Benutzer,
    unter dem der Server startet: So schreibt sie nichts in das Image."""
    check = position(IMAGE, *CHECK)
    assert all(index < check for index, (keyword, _rest) in enumerate(IMAGE) if keyword == "COPY")
    assert IMAGE.index(PIP) < check and IMAGE.index(USER) < check


def seconds(text: str) -> int:
    found = re.fullmatch(r"([0-9]+)s", text)
    assert found is not None, text
    return int(found.group(1))


def test_the_probe_is_the_module_with_the_times_of_0_6_1() -> None:
    assert of(ALL, "HEALTHCHECK") == [
        '--interval=30s --timeout=5s --start-period=20s --retries=3 CMD ["python", "-m", "stowly.healthcheck"]'
    ]
    flags, _, command = of(IMAGE, "HEALTHCHECK")[0].partition(" CMD ")
    options = dict(flag.removeprefix("--").split("=", 1) for flag in flags.split())
    # Dieselben Zeiten wie am Container des Anwenders (Docker nennt sie in Nanosekunden).
    old = FIXTURE["Config"]["Healthcheck"]
    assert seconds(options["interval"]) * 10**9 == old["Interval"]
    assert seconds(options["timeout"]) * 10**9 == old["Timeout"]
    assert seconds(options["start-period"]) * 10**9 == old["StartPeriod"]
    assert int(options["retries"]) == old["Retries"]

    # Das Modul gehört zum Paket, das der Bau installiert (server/, Paket stowly); wie es als Programm endet,
    # prüft test_healthcheck.py.
    python, switch, module = json.loads(command)
    assert (python, switch) == ("python", "-m") and module == healthcheck.__name__
    assert Path(healthcheck.__file__).resolve() == ROOT / "server" / "stowly" / "healthcheck.py"

    # Sie fragt den Port für HTTP, den das Image anbietet, und ihre eigene Frist lässt in der von Docker
    # mindestens zwei Sekunden für den Start von Python.
    assert str(healthcheck.PORT) == of(IMAGE, "EXPOSE")[0].split()[0]
    assert healthcheck.TIMEOUT_S + 2 <= seconds(options["timeout"])
