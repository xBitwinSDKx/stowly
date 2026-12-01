"""Der Prüfstand für das gebaute Image (scripts/image_smoke.py; docs/plan-0.7.md, Abschnitt 5).

Ohne Docker. Geprüft wird, was sich hier prüfen lässt:

* die Bausteine für sich: die Compose-Datei aus docs/dockerhub.md, die Härtungszeilen, Annotationen und
  Maske, die Argumente für den Container „wie aus DSM" (gegen die Fixture und die Klonregel des Updaters),
  die Schutzprüfung, das Warten mit einer nachgebildeten Uhr;
* die Prüfungen von außen gegen den echten Server dieses Repositorys, mit echten Sockets für HTTP und
  HTTPS;
* beide Stufen von Anfang bis Ende gegen ein nachgebildetes Docker (``Bench``): Statt eines Containers läuft
  der echte Server im selben Prozess, was der Prüfstand im Container ausführen ließe, läuft mit dem echten
  Paket, und der nachgebildete Updater klont nach der echten Klonregel. So fällt hier auf, wenn der
  Prüfstand die Schnittstelle falsch anspricht, und nicht erst nach einer Viertelstunde auf GitHub;
* die Datei .github/workflows/tests.yml, soweit das ohne YAML-Parser geht.

Kein Test ruft docker auf, und kein Test verlässt 127.0.0.1.
"""

import asyncio
import contextlib
import copy
import dataclasses
import functools
import hashlib
import http.server
import importlib.util
import io
import json
import re
import shlex
import shutil
import signal
import socket
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

import httpx2
import pytest

from stowly import serverconfig, updates
from stowly.__main__ import Listeners
from stowly.app import create_app
from stowly.config import Settings
from stowly.updater import clone, command
from stowly.updater import run as updater_run

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "image_smoke.py"
OVERVIEW = ROOT / "docs" / "dockerhub.md"
WORKFLOWS = ROOT / ".github" / "workflows"
# Ein Container, den DSM 6.2 per Mausklick angelegt hat (docker inspect, bereinigt).
FIXTURE = json.loads(
    Path(__file__).with_name("fixtures").joinpath("dsm_container_inspect.json").read_bytes()
)[0]
CANDIDATE = "stowly:kandidat"
SECRET = "GEHEIM-nur-im-Test-0123456789"
REVISION_LABEL = "org.opencontainers.image.revision"
# Der Befehl für den Updater-Container, wie ihn die App von 0.5.1 zeigt (server/stowly/updater/command.py im
# Stand v0.5.1; docs/integrationen.md, 10.7). Der Updater beim Anwender ist mit ihm angelegt.
APP_COMMAND = (
    "/usr/local/bin/docker rm -f stowly-updater; /usr/local/bin/docker run -d --name stowly-updater "
    "--restart unless-stopped --user 0:0 --network none --read-only --tmpfs /tmp --no-healthcheck "
    "-v /var/run/docker.sock:/var/run/docker.sock --volumes-from {id} {image} python -m stowly.updater"
)


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("image_smoke", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


smoke = load()
SERVER, UPDATER, PREVIOUS = smoke.SERVER, smoke.UPDATER, smoke.PREVIOUS


# --- Eine Teilmenge von YAML ----------------------------------------------------------------------
#
# Einen YAML-Parser gibt es in der Entwicklungsumgebung nicht. Dieser liest genau die Teilmenge, in der
# die Workflows und die Compose-Datei geschrieben sind: Abbildungen, Listen, Text in einer Zeile (auch in
# Anführungszeichen), Listen in eckigen Klammern und Blöcke hinter "|". Alles andere ist ein Fehler; so
# fällt auch auf, wenn eine der Dateien die Teilmenge verlässt oder falsch eingerückt ist.


def parse_yaml(text: str) -> Any:
    lines = text.replace("\r\n", "\n").split("\n")
    assert not any("\t" in line[: len(line) - len(line.lstrip())] for line in lines), (
        "Tabulator am Zeilenanfang"
    )
    start = _next(lines, 0)
    value, index = _block(lines, start, _indent(lines[start]))
    assert _next(lines, index) == len(lines), f"Zeile {index + 1}: weniger eingerückt als der Anfang"
    return value


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _next(lines: list[str], index: int) -> int:
    """Die nächste Zeile mit Inhalt (keine leere, kein Kommentar)."""
    while index < len(lines) and (not lines[index].strip() or lines[index].lstrip().startswith("#")):
        index += 1
    return index


def _outside_quotes(text: str, wanted: str) -> int:
    """Die erste Stelle von ``wanted`` außerhalb von Anführungszeichen; -1, wenn es keine gibt."""
    quote = ""
    for position, char in enumerate(text):
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'" and (position == 0 or text[position - 1] in " [,:"):
            quote = char
        elif text.startswith(wanted, position):
            return position
    return -1


def _entry(text: str) -> tuple[str, str] | None:
    """``schlüssel: wert`` als Paar; ``None``, wenn die Zeile kein Eintrag einer Abbildung ist."""
    if text[:1] in "\"'[{":
        return None
    if text.endswith(":") and _outside_quotes(text[:-1], ": ") < 0:
        return text[:-1], ""
    colon = _outside_quotes(text, ": ")
    return (text[:colon], text[colon + 2 :].strip()) if colon > 0 else None


def _scalar(text: str) -> Any:
    comment = _outside_quotes(f" {text}", " #")
    if comment >= 0:
        text = text[: max(comment - 1, 0)].rstrip() if comment else ""
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    if text.startswith("[") and text.endswith("]"):
        inner, items = text[1:-1], []
        while inner.strip():
            comma = _outside_quotes(inner, ",")
            items.append(_scalar(inner[: comma if comma >= 0 else len(inner)].strip()))
            inner = inner[comma + 1 :] if comma >= 0 else ""
        return items
    assert not text.startswith(("{", "&", "*", "!", ">")), f"außerhalb der Teilmenge: {text!r}"
    if text in ("true", "false"):
        return text == "true"
    if text in ("", "null", "~"):
        return None
    return int(text) if re.fullmatch(r"-?[0-9]+", text) else text


def _block(lines: list[str], index: int, indent: int) -> tuple[Any, int]:
    if lines[index].lstrip().startswith("- ") or lines[index].strip() == "-":
        return _sequence(lines, index, indent)
    return _mapping(lines, index, indent)


def _mapping(lines: list[str], index: int, indent: int) -> tuple[dict[str, Any], int]:
    result: dict[str, Any] = {}
    while True:
        index = _next(lines, index)
        if index >= len(lines) or _indent(lines[index]) < indent:
            return result, index
        assert _indent(lines[index]) == indent, f"Zeile {index + 1}: unerwartet eingerückt"
        entry = _entry(lines[index].strip())
        assert entry is not None, f"Zeile {index + 1}: kein Eintrag 'name: wert'"
        key, rest = entry
        assert key not in result, f"Zeile {index + 1}: {key} steht doppelt da"
        if rest == "|":
            result[key], index = _literal(lines, index + 1, indent)
        elif rest and not rest.startswith("#"):
            result[key], index = _scalar(rest), index + 1
        else:
            below = _next(lines, index + 1)
            deeper = below < len(lines) and _indent(lines[below]) > indent
            listed = (
                below < len(lines) and _indent(lines[below]) == indent and lines[below].lstrip()[:2] == "- "
            )
            if deeper or listed:
                result[key], index = _block(lines, below, _indent(lines[below]))
            else:
                result[key], index = None, index + 1


def _sequence(lines: list[str], index: int, indent: int) -> tuple[list[Any], int]:
    result: list[Any] = []
    while True:
        index = _next(lines, index)
        if index >= len(lines) or _indent(lines[index]) < indent or lines[index].lstrip()[:1] != "-":
            return result, index
        assert _indent(lines[index]) == indent, f"Zeile {index + 1}: unerwartet eingerückt"
        body = lines[index][indent + 1 :]
        offset = indent + 1 + _indent(body)
        if _entry(body.strip()) is not None:
            # "- name: wert": eine Abbildung, deren weitere Einträge so tief stehen wie ihr erster.
            lines[index] = " " * offset + body.strip()
            value, index = _mapping(lines, index, offset)
            result.append(value)
        else:
            result.append(_scalar(body.strip()))
            index += 1


def _literal(lines: list[str], index: int, indent: int) -> tuple[str, int]:
    """Ein Block hinter "|": alle tiefer eingerückten Zeilen, wie sie dastehen."""
    kept: list[str] = []
    while index < len(lines) and (not lines[index].strip() or _indent(lines[index]) > indent):
        kept.append(lines[index])
        index += 1
    while kept and not kept[-1].strip():
        kept.pop()
    depth = min(_indent(line) for line in kept if line.strip())
    return "".join(f"{line[depth:]}\n" for line in kept), index


def compose_json(parsed: dict[str, Any], project: str) -> dict[str, Any]:
    """Eine Compose-Datei in der Form, in der ``docker compose config --format json`` sie ausgibt."""
    services = {}
    for name, service in parsed["services"].items():
        entry = {
            key: value for key, value in service.items() if key not in ("ports", "volumes", "environment")
        }
        entry["environment"] = dict(item.split("=", 1) for item in service.get("environment") or [])
        entry["networks"] = {"default": None}
        entry["ports"] = [
            {"mode": "ingress", "target": int(inner), "published": outer, "protocol": "tcp"}
            for outer, inner in (item.split(":") for item in service.get("ports") or [])
        ]
        entry["volumes"] = [
            {
                "type": "volume" if "/" not in source else "bind",
                "source": source,
                "target": target,
                "volume": {},
            }
            for source, target in (item.split(":")[:2] for item in service.get("volumes") or [])
        ]
        services[name] = entry
    volumes = {
        key: {"name": (value or {}).get("name", f"{project}_{key}"), **(value or {})}
        for key, value in (parsed.get("volumes") or {}).items()
    }
    networks = {"default": {"name": f"{project}_default", "ipam": {}, "external": False}}
    return {"name": project, "services": services, "volumes": volumes, "networks": networks}


# --- Eine Uhr, die nur vorstellt -------------------------------------------------------------------


class FakeClock:
    """Die Uhr des Prüfstands im Test: ``sleep`` stellt nur vor, und zu vorgemerkten Zeiten geschieht, was
    der Test bestellt hat."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []
        self._due: list[tuple[float, int, Callable[[], None]]] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        end = self.now + seconds
        while self._due and self._due[0][0] <= end:
            self.now, _number, action = self._due.pop(0)
            action()
        self.now = end

    def after(self, seconds: float, action: Callable[[], None]) -> None:
        self._due.append((self.now + seconds, len(self._due), action))
        self._due.sort(key=lambda item: item[:2])


# --- Der echte Server im selben Prozess ------------------------------------------------------------


def _unreachable(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ConnectError("Connection refused", request=request)


def _no_release(_request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(404, json={"message": "Not Found"})


def server_settings(base: Settings, data: Path, web: Path, site: Any) -> Settings:
    """Der Server, wie er im Image läuft, auf die Ports des Tests gelegt: HTTP und HTTPS, die Daten im
    Datenordner des Containers, kein Passwort aus der Umgebung, das Repository der Releases bekannt.

    Ausgangspunkt sind die Einstellungen aller Server-Tests (``settings`` in conftest.py). Gesetzt wird nur,
    was es als Feld gibt: So überlebt der Aufbau, wenn eine Einstellung aus der Umgebung in den Code wandert.
    """
    wanted = {
        "data_dir": data,
        "web_dir": web,
        "host": "127.0.0.1",
        "port": site.http_port,
        "https_port": site.https_port,
        "password": None,
        "update_repo_default": "beispiel/stowly",
        "log_level": "warning",
    }
    known = {entry.name for entry in dataclasses.fields(Settings)}
    return dataclasses.replace(base, **{name: value for name, value in wanted.items() if name in known})


@dataclass
class Serving:
    listeners: Listeners
    thread: threading.Thread

    def stop(self) -> None:
        self.listeners.stop(force=True)
        self.thread.join(timeout=30)
        assert not self.thread.is_alive(), "Der Server im Test ließ sich nicht beenden."


def serve(settings: Settings) -> Serving:
    """Startet den echten Server mit beiden Listenern in einem eigenen Thread, wie ``python -m stowly``.
    Home Assistant und GitHub sind für ihn nicht erreichbar."""
    app = create_app(
        settings,
        ha_transport=httpx2.MockTransport(_unreachable),
        update_transport=httpx2.MockTransport(_no_release),
    )
    listeners = Listeners(app, settings)
    thread = threading.Thread(target=lambda: asyncio.run(listeners.serve()), name="stowly-image-test")
    thread.start()
    serving = Serving(listeners, thread)
    end = time.monotonic() + 30
    while thread.is_alive() and not (
        listeners.http.started
        and (listeners.https is None or listeners.https.started or app.state.tls.info()["problem"])
    ):
        if time.monotonic() > end:
            serving.stop()
            raise AssertionError("Der Server im Test hat nicht gestartet.")
        time.sleep(0.02)
    assert thread.is_alive(), "Der Server im Test hat sich beim Start beendet (Port belegt?)."
    return serving


def free_ports(count: int) -> list[int]:
    sockets = [socket.socket() for _ in range(count)]
    try:
        for probe in sockets:
            probe.bind(("127.0.0.1", 0))
        return [probe.getsockname()[1] for probe in sockets]
    finally:
        for probe in sockets:
            probe.close()


def in_process(code: str, argv: list[str]) -> Any:
    """Was der Prüfstand mit ``docker exec … python -c`` im Container ausführen ließe, hier im Prozess
    und mit dem echten Paket ``stowly``."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), mock.patch.object(sys, "argv", ["-c", *argv]):
        try:
            exec(compile(code, "<docker exec>", "exec"), {"__name__": "__main__"})
        except Exception as error:
            return smoke.Done(1, out.getvalue(), f"{type(error).__name__}: {error}")
    return smoke.Done(0, out.getvalue())


# --- Docker im Speicher ----------------------------------------------------------------------------


def image_of(letter: str, version: str, *names: str) -> dict[str, Any]:
    """Ein Image von Stowly, wie ``docker image inspect`` es beschreibt: die Umgebung aus der Fixture, dazu
    die Variablen, die die veröffentlichten Images seither setzen. Jeder Bau stammt aus einem anderen
    Commit; das Label ``revision`` unterscheidet sie, auch bei gleicher Version."""
    config = copy.deepcopy(FIXTURE["Config"])
    env = [
        *config["Env"],
        "STOWLY_HTTPS_PORT=8443",
        "STOWLY_PI_BUNDLE=/app/pi-bundle.tar.gz",
        "STOWLY_IMAGE_REF=docker.io/xbitwinsdkx/stowly",
        f"STOWLY_IMAGE_TAG={version}",
        "STOWLY_UPDATE_REPO_DEFAULT=beispiel/stowly",
    ]
    return {
        "Id": "sha256:" + letter * 64,
        "RepoTags": list(names),
        "Created": f"2026-12-01T10:00:00.{letter * 3}Z",
        "Config": {
            "User": "stowly",
            "Env": env,
            "Cmd": ["python", "-m", "stowly"],
            "Entrypoint": None,
            "WorkingDir": "/app",
            "ExposedPorts": {"8010/tcp": {}, "8443/tcp": {}},
            "Volumes": {"/data": {}},
            "Healthcheck": config["Healthcheck"],
            "Labels": {**config["Labels"], smoke.VERSION_LABEL: version, REVISION_LABEL: letter * 40},
        },
        "RootFS": {"Type": "layers", "Layers": [f"sha256:{letter * 63}{number}" for number in range(3)]},
    }


def docker_merge(user: dict[str, Any], image: dict[str, Any]) -> dict[str, Any]:
    """``Config`` eines neuen Containers, wie Docker sie beim Anlegen aus den Angaben und dem Image mischt
    (``merge`` in moby, daemon/commit.go): Was die Angaben leer lassen, kommt vom Image; die Umgebung gilt
    je Name, die Labels je Schlüssel, der Healthcheck je Feld."""
    given = {key: copy.deepcopy(value) for key, value in user.items() if value not in (None, "", [], {})}
    merged = {"Tty": False, "OpenStdin": False, **copy.deepcopy(image), **given}
    named = {entry.split("=", 1)[0] for entry in given.get("Env", [])}
    merged["Env"] = [
        *given.get("Env", []),
        *(entry for entry in image.get("Env") or [] if entry.split("=", 1)[0] not in named),
    ]
    merged["Labels"] = {**(image.get("Labels") or {}), **given.get("Labels", {})}
    if "Entrypoint" in given:
        # Mit eigenem Entrypoint gilt der Befehl des Images nicht mehr.
        merged["Cmd"] = given.get("Cmd")
    if "Healthcheck" in given:
        merged["Healthcheck"] = {**(image.get("Healthcheck") or {}), **given["Healthcheck"]}
    return merged


class _Registry(http.server.BaseHTTPRequestHandler):
    """Die Registry des Laufs, soweit der Prüfstand sie selbst fragt: ob sie da ist und was in ihr liegt."""

    pushed: dict[str, str]
    status = 200

    def do_GET(self) -> None:
        body = b"{}"
        if self.path == "/v2/stowly/tags/list":
            tags = sorted(name.rsplit(":", 1)[1] for name in self.pushed)
            body = json.dumps({"name": "stowly", "tags": tags}).encode()
        self.send_response(self.status if self.path in ("/v2/", "/v2/stowly/tags/list") else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        pass


def ok(out: str = "") -> Any:
    return smoke.Done(0, out)


def no(text: str, code: int = 1) -> Any:
    return smoke.Done(code, "", text)


class Bench:
    """Docker im Speicher für den Prüfstand: versteht die Aufrufe von scripts/image_smoke.py, sonst keine.

    * Statt eines Containers aus einem Image von Stowly läuft der echte Server im Prozess, mit dem
      Datenordner des Containers (einem Volume oder dem eingebundenen Ordner) und auf den Ports des Tests.
    * ``docker exec … python -c`` läuft im Prozess, mit dem echten Paket (``in_process``).
    * Die Registry ist ein kleiner HTTP-Server; ``push`` merkt sich nur, was unter welchem Namen dort liegt.
    * Der Updater-Container muss mit dem Befehl der App entstehen; er meldet sich und führt eine Anforderung
      ``update_after`` Sekunden später aus: mit der echten Klonregel, mit dem Image aus der Registry.

    Zum Einstellen: ``compose_pulls`` (Compose nimmt, was auf Docker Hub liegt, statt des lokalen Images),
    ``update_outcome`` (wie das Update ausgeht, siehe ``_update``), ``health_after``, ``leak`` (Werte, die
    in Logs auftauchen, als plauderte der Server sie aus), ``log_lines`` (weitere Zeilen im Log einer neuen
    Version, die nicht startet), ``net_errors`` (so oft scheitert das Laden eines Images zuerst am Netz)
    und ``registry_status`` (was die Registry des Laufs antwortet).
    """

    FLAGS = ("--detach", "-d", "--tty", "--interactive", "--rm", "--read-only", "--no-healthcheck")

    def __init__(self, tmp: Path, site: Any, clock: FakeClock, web: Path, settings: Settings) -> None:
        self.tmp, self.site, self.clock, self.web, self.settings = tmp, site, clock, web, settings
        self.images: dict[str, dict[str, Any]] = {}
        self.remote: dict[str, dict[str, Any]] = {
            f"{smoke.RELEASED}:0.6.1": image_of("6", "0.6.1"),
            f"{smoke.RELEASED}:0.5.1": image_of("5", "0.5.1"),
            smoke.PUBLISHED_IMAGE: image_of("a", "0.6.1"),
            smoke.REGISTRY_IMAGE: {"Id": "sha256:" + "e" * 64, "RepoTags": [], "Config": {"Env": []}},
        }
        self.registry: dict[str, str] = {}
        self.containers: dict[str, dict[str, Any]] = {}
        self.volumes: dict[str, Path] = {}
        self.networks = {"bridge", "host", "none"}
        self.calls: list[tuple[str, ...]] = []
        self.requests: list[dict[str, str]] = []
        self.health_after = 6.0
        self.update_after = 20.0
        self.update_outcome = "done"
        self.compose_pulls = False
        self.leak: Callable[[], tuple[str, ...]] = tuple
        self.log_lines: list[str] = []
        self.net_errors: dict[str, int] = {}
        self.registry_status = 200
        self._serving: dict[str, Serving] = {}
        self._registry: http.server.ThreadingHTTPServer | None = None
        self._count = 0
        self.images[image_of("c", "0.6.1")["Id"]] = image_of("c", "0.6.1", CANDIDATE)

    def __call__(self, *args: str, timeout_s: float = 60.0, merge: bool = False) -> Any:
        self.calls.append(args)
        handler = getattr(self, f"_{args[0]}", None)
        assert handler is not None, f"Die Nachbildung kennt diesen Aufruf nicht: docker {' '.join(args)}"
        done = handler(*args[1:])
        return smoke.Done(done.code, done.out + done.err) if merge else done

    def close(self) -> None:
        for name in list(self._serving):
            self._serving.pop(name).stop()
        self._stop_registry()

    def stranger(self, name: str) -> None:
        """Ein Container, den jemand anderes angelegt hat: Der Prüfstand darf ihn nie anfassen."""
        self._count += 1
        self.containers[name] = {
            "Id": hashlib.sha256(f"fremd {self._count}".encode()).hexdigest(),
            "Name": f"/{name}",
            "Image": "sha256:" + "f" * 64,
            "RestartCount": 0,
            "State": {"Status": "running", "Running": True, "ExitCode": 0},
            "Config": {"Image": "fremd:1", "Env": [], "Labels": {}},
            "HostConfig": {},
            "Mounts": [],
            "_data": None,
            "_started": self.clock.now,
            "_probe": False,
        }

    # ------------------------------------------------------------------ Was es gibt

    def called(self, *start: str) -> list[tuple[str, ...]]:
        return [call for call in self.calls if call[: len(start)] == start]

    def tags(self) -> set[str]:
        return {tag for image in self.images.values() for tag in image["RepoTags"]}

    def _image_named(self, reference: str) -> dict[str, Any] | None:
        if reference in self.images:
            return self.images[reference]
        listed = clone.familiar(reference)
        return next((image for image in self.images.values() if listed in image["RepoTags"]), None)

    def _container_named(self, reference: str) -> dict[str, Any] | None:
        if reference in self.containers:
            return self.containers[reference]
        return next((found for found in self.containers.values() if found["Id"] == reference), None)

    def _name_image(self, image: dict[str, Any], reference: str) -> None:
        listed = clone.familiar(reference)
        for other in self.images.values():
            if listed in other["RepoTags"]:
                other["RepoTags"].remove(listed)
        image["RepoTags"].append(listed)

    def _inspect(self, container: dict[str, Any]) -> dict[str, Any]:
        shown = {key: copy.deepcopy(value) for key, value in container.items() if not key.startswith("_")}
        if container["_probe"]:
            status = "healthy" if self.clock.now - container["_started"] >= self.health_after else "starting"
            shown["State"]["Health"] = {"Status": status, "FailingStreak": 0, "Log": [{"Output": ""}]}
        return shown

    # ------------------------------------------------------------------ Listen und Beschreibungen

    def _version(self, *_args: str) -> Any:
        return ok(
            json.dumps(
                {"Client": {"Version": "28.0.4"}, "Server": {"Version": "28.0.4", "ApiVersion": "1.48"}}
            )
        )

    def _info(self, *_args: str) -> Any:
        return ok("overlay2\n")

    def _ps(self, *args: str) -> Any:
        if args == ("--format", "{{.Names}} {{.Ports}}"):
            # Wer einen Port hält: nur gefragt, wenn einer nicht frei ist.
            return ok("".join(f"{name} \n" for name in self.containers))
        assert args == ("--all", "--format", "{{.Names}}")
        return ok("".join(f"{name}\n" for name in self.containers))

    def _volume(self, action: str, *args: str) -> Any:
        if action == "ls":
            return ok("".join(f"{name}\n" for name in self.volumes))
        assert action == "rm"
        if args[0] not in self.volumes:
            return no(f"Error response from daemon: get {args[0]}: no such volume")
        assert not any(found["_data"] == self.volumes[args[0]] for found in self.containers.values())
        shutil.rmtree(self.volumes.pop(args[0]))
        return ok(f"{args[0]}\n")

    def _network(self, action: str, *args: str) -> Any:
        if action == "ls":
            return ok("".join(f"{name}\n" for name in sorted(self.networks)))
        assert action == "rm"
        if args[0] not in self.networks:
            return no(f"Error response from daemon: network {args[0]} not found")
        self.networks.discard(args[0])
        return ok(f"{args[0]}\n")

    def _image(self, action: str, *args: str) -> Any:
        if action == "ls":
            return ok("".join(f"{tag}\n" for tag in sorted(self.tags())))
        image = self._image_named(args[0])
        if image is None:
            return no(f"Error response from daemon: No such image: {args[0]}")
        if action == "inspect":
            return ok(json.dumps([image]))
        assert action == "rm"
        image["RepoTags"].remove(clone.familiar(args[0]))
        if not image["RepoTags"]:
            # Der letzte Name: Docker löscht das Image mit. Dem Prüfstand darf das nie passieren.
            del self.images[image["Id"]]
        return ok(f"Untagged: {args[0]}\n")

    def _container(self, action: str, reference: str) -> Any:
        assert action == "inspect"
        container = self._container_named(reference)
        if container is None:
            return no(f"Error response from daemon: No such container: {reference}")
        return ok(json.dumps([self._inspect(container)]))

    def _logs(self, *args: str) -> Any:
        container = self._container_named(args[-1])
        if container is None:
            return no(f"Error response from daemon: No such container: {args[-1]}")
        lines = [f"\x1b[32mINFO\x1b[0m:     Zeile {number} von {args[-1]}" for number in range(1, 30)]
        lines += ["::error::so sähe ein Befehl im Log aus", "##[group]und so einer"]
        lines += [f"geplaudert: {value}" for value in self.leak()]
        return ok("".join(f"{line}\n" for line in lines[-int(args[1]) :]))

    # ------------------------------------------------------------------ Images bewegen

    def _tag(self, source: str, target: str) -> Any:
        image = self._image_named(source)
        if image is None:
            return no(f"Error response from daemon: No such image: {source}")
        self._name_image(image, target)
        return ok()

    def _pull(self, reference: str) -> Any:
        if self.net_errors.get(reference, 0) > 0:
            self.net_errors[reference] -= 1
            return no(
                'Error response from daemon: Get "https://registry.example.org/v2/": net/http: TLS handshake '
                "timeout"
            )
        known = self.remote.get(reference)
        if known is None:
            return no(f"Error response from daemon: pull access denied for {reference}")
        image = self.images.setdefault(known["Id"], copy.deepcopy(known))
        self._name_image(image, reference)
        return ok(f"Status: Downloaded newer image for {reference}\n")

    def _push(self, reference: str) -> Any:
        image = self._image_named(reference)
        if image is None:
            return no(f"An image does not exist locally with the tag: {reference}")
        if self._registry is None or not reference.startswith(f"{self.site.registry}/"):
            return no(f'Get "http://{reference.split("/")[0]}/v2/": connection refused')
        self.registry[reference] = image["Id"]
        return ok(f"{reference}: digest: sha256:{'f' * 64} size: 1234\n")

    # ------------------------------------------------------------------ Container

    def _begin(
        self,
        name: str,
        image: dict[str, Any],
        reference: str,
        *,
        data: Path | None,
        host: dict[str, Any],
        config: dict[str, Any] | None = None,
        probe: bool = True,
    ) -> Any:
        """Legt einen Container an und startet ihn; bei Stowly heißt das: den echten Server. ``config``:
        was der Aufruf für ``Config`` angibt (Umgebung, Labels, bei einem Klon auch Befehl und Probe)."""
        if name in self.containers:
            return no(f'Conflict. The container name "/{name}" is already in use', 125)
        if name == SERVER:
            assert data is not None
            if SERVER in self._serving:
                return no(f"Bind for 0.0.0.0:{self.site.http_port} failed: port is already allocated", 125)
            self._serving[SERVER] = serve(server_settings(self.settings, data, self.web, self.site))
        self._count += 1
        self.containers[name] = {
            "Id": hashlib.sha256(f"container {self._count}".encode()).hexdigest(),
            "Name": f"/{name}",
            "Image": image["Id"],
            "RestartCount": 0,
            "State": {"Status": "running", "Running": True, "ExitCode": 0},
            "Config": {**docker_merge(config or {}, image["Config"]), "Image": reference},
            "HostConfig": host,
            "Mounts": [] if data is None else [{"Type": "bind", "Source": str(data), "Destination": "/data"}],
            "_data": data,
            "_started": self.clock.now,
            "_probe": probe,
        }
        return ok(f"{self.containers[name]['Id']}\n")

    def _end(self, name: str) -> None:
        if name in self._serving:
            self._serving.pop(name).stop()
        if name == smoke.REGISTRY:
            self._stop_registry()
        del self.containers[name]

    def _stop_registry(self) -> None:
        if self._registry is not None:
            self._registry.shutdown()
            self._registry.server_close()
            self._registry = None

    def _rm(self, *args: str) -> Any:
        assert args[:2] == ("--force", "--volumes")
        container = self._container_named(args[2])
        if container is None:
            return no(f"Error response from daemon: No such container: {args[2]}")
        self._end(container["Name"].lstrip("/"))
        return ok(f"{args[2]}\n")

    def _run(self, *args: str) -> Any:
        options: dict[str, list[str]] = {}
        rest = list(args)
        while rest and rest[0].startswith("-"):
            flag = rest.pop(0)
            options.setdefault(flag, []).append("" if flag in self.FLAGS else rest.pop(0))
        reference, program = rest[0], rest[1:]
        image = self._image_named(reference)
        if image is None:
            # Ein echtes docker run lüde jetzt nach. Der Prüfstand darf sich darauf nie verlassen.
            return no(f"Unable to find image '{reference}' locally", 125)
        name = (options.get("--name") or [""])[0]
        if name == smoke.REGISTRY:
            assert options["--publish"] == [f"127.0.0.1:{self.site.registry_port}:5000"]
            handler = type(
                "Registry", (_Registry,), {"pushed": self.registry, "status": self.registry_status}
            )
            self._registry = http.server.ThreadingHTTPServer(("127.0.0.1", self.site.registry_port), handler)
            threading.Thread(target=self._registry.serve_forever, daemon=True).start()
            return self._begin(name, image, reference, data=None, host={}, probe=False)
        if name == SERVER:
            return self._run_like_dsm(options, image, reference)
        if name == UPDATER:
            return self._run_updater(args, options, image, reference)
        assert "--rm" in options and options["--entrypoint"] == ["find"], f"unerwartet: docker run {args}"
        # Der Helfer des Aufräumens: löscht als root, was im Datenordner liegt.
        assert (options["--user"], options["--network"]) == (["0:0"], ["none"])
        assert program == ["/data", "-mindepth", "1", "-delete"]
        for child in Path(options["--volume"][0].rsplit(":", 1)[0]).iterdir():
            shutil.rmtree(child) if child.is_dir() else child.unlink()
        return ok()

    def _run_like_dsm(self, options: dict[str, list[str]], image: dict[str, Any], reference: str) -> Any:
        source, target, mode = options["--volume"][0].rsplit(":", 2)
        assert (target, mode) == ("/data", "rw")
        assert options["--publish"] == [f"{self.site.http_port}:8010", f"{self.site.https_port}:8443"]
        host = {
            "Binds": options["--volume"],
            "NetworkMode": options["--network"][0],
            "RestartPolicy": {"Name": options["--restart"][0], "MaximumRetryCount": 0},
            "CpuShares": int(options["--cpu-shares"][0]),
            "PortBindings": {
                f"{inner}/tcp": [{"HostIp": "", "HostPort": outer}]
                for outer, inner in (entry.split(":") for entry in options["--publish"])
            },
            "LogConfig": {"Type": "json-file", "Config": {}},
        }
        config = {
            "Env": options.get("--env", []),
            "Hostname": options["--hostname"][0],
            "Tty": "--tty" in options,
            "OpenStdin": "--interactive" in options,
        }
        return self._begin(SERVER, image, reference, data=Path(source), host=host, config=config)

    def _run_updater(
        self, args: tuple[str, ...], options: dict[str, list[str]], image: dict[str, Any], reference: str
    ) -> Any:
        target = self._container_named(options["--volumes-from"][0])
        if target is None:
            return no(f"Error response from daemon: No such container: {options['--volumes-from'][0]}", 125)
        # Der Befehl, den die App dieses Images zeigt (ohne den Pfad von docker und das "rm -f" davor).
        env = dict(entry.split("=", 1) for entry in image["Config"]["Env"])
        shown = APP_COMMAND.format(
            id=target["Id"], image=f"{env['STOWLY_IMAGE_REF']}:{env['STOWLY_IMAGE_TAG']}"
        )
        expected = shlex.split(shown.split("; ", 1)[1])[1:]
        if ["run", *args] != expected:
            return no(f"Das ist nicht der Befehl der App: docker run {' '.join(args)}", 125)
        data = target["_data"]
        beat = {
            "seen_at": updater_run.stamp(datetime.now(UTC)),
            "updater": updater_run.UPDATER_PROTOCOL,
            "kind": updater_run.KIND,
            "version": env["STOWLY_IMAGE_TAG"],
            "target": target["Name"].lstrip("/"),
        }
        (data / "update" / "updater").write_bytes(updater_run.format_fields(beat))
        host = {"NetworkMode": "none", "RestartPolicy": {"Name": "unless-stopped"}}
        return self._begin(UPDATER, image, reference, data=data, host=host, probe=False)

    def _exec(self, *args: str) -> Any:
        rest = list(args)
        user = None
        if rest[0] == "--user":
            user, rest = rest[1], rest[2:]
        container = self._container_named(rest[0])
        if container is None:
            return no(f"Error response from daemon: No such container: {rest[0]}")
        if rest[1] == "cat":
            file = container["_data"] / Path(rest[2]).relative_to("/data")
            return ok(file.read_text("utf-8")) if file.is_file() else no(f"cat: {rest[2]}: No such file")
        assert rest[1:3] == ["python", "-c"] and user == "stowly", f"unerwartet: docker exec {args}"
        request = container["_data"] / "update" / "request"
        before = request.exists()
        # /data im Container ist hier sein Datenordner.
        data = str(container["_data"])
        done = in_process(
            rest[3], [data + part[5:] if part.startswith("/data/") else part for part in rest[4:]]
        )
        if done.ok and request.exists() and not before:
            # Eine Anforderung, geschrieben mit dem Code des Servers: Der Updater holt sie beim nächsten
            # Takt.
            fields = updates.read_fields(request)
            assert fields is not None and UPDATER in self.containers
            self.requests.append(fields)
            self.clock.after(self.update_after, lambda: self._update(container, fields["version"]))
        return done

    # ------------------------------------------------------------------ Compose

    def _compose(self, *args: str) -> Any:
        rest = list(args)
        options: dict[str, str] = {}
        while rest and rest[0].startswith("--"):
            flag = rest.pop(0)
            options[flag] = rest.pop(0)
        action, rest = rest[0], rest[1:]
        if action == "version":
            return ok("2.38.2\n")
        project, file = options["--project-name"], Path(options["--file"])
        try:
            parsed = parse_yaml(file.read_text("utf-8"))
        except AssertionError as error:
            return no(f"yaml: {error}", 15)
        ((_name, service),) = parsed["services"].items()
        if action == "config":
            assert rest == ["--format", "json"]
            return ok(json.dumps(compose_json(parsed, project)))
        volume = parsed["volumes"][service["volumes"][0].split(":")[0]]["name"]
        if action == "down":
            if service["container_name"] in self.containers:
                self._end(service["container_name"])
            self.networks.discard(f"{project}_default")
            if "--volumes" in rest and volume in self.volumes:
                shutil.rmtree(self.volumes.pop(volume))
            return ok()
        assert action == "up" and "--detach" in rest
        image = self._image_named(service["image"])
        if self.compose_pulls or rest[rest.index("--pull") + 1 :][:1] != ["never"]:
            # Compose holt, was auf Docker Hub unter dem Namen liegt: das veröffentlichte Image.
            self._pull(service["image"])
            image = self._image_named(service["image"])
        if image is None:
            return no(f"Error response from daemon: No such image: {service['image']}")
        if volume not in self.volumes:
            self.volumes[volume] = Path(tempfile.mkdtemp(dir=self.tmp, prefix="volume-"))
        self.networks.add(f"{project}_default")
        logging = service.get("logging") or {}
        host = {
            "NetworkMode": f"{project}_default",
            "RestartPolicy": {"Name": service.get("restart", "no")},
            "CapDrop": service.get("cap_drop"),
            "SecurityOpt": service.get("security_opt"),
            "LogConfig": {"Type": logging.get("driver", "json-file"), "Config": logging.get("options") or {}},
        }
        return self._begin(
            service["container_name"],
            image,
            service["image"],
            data=self.volumes[volume],
            host=host,
            config={
                "Env": service.get("environment") or [],
                "Labels": {updater_run.COMPOSE_LABEL: project},
            },
        )

    # ------------------------------------------------------------------ Der Updater

    def _update(self, old: dict[str, Any], version: str) -> None:
        """Was der Updater-Container mit einer Anforderung tut (stowly/updater/run.py), in Kurzform.

        ``update_outcome`` wählt den Ausgang: ``done``; ``failed`` (die neue Version wird nicht healthy, die
        alte läuft weiter); ``sticky`` (die Klonregel kennt das alte Image nicht, also klebt alles vom alten
        Container, und der Updater meldet trotzdem ``done``). Dazu Abwege, die es beim echten Updater nicht
        geben darf und an denen der Prüfstand Rot melden muss: ``silent`` (keine Meldung), ``untouched``
        (``done``, aber nichts geschah), ``old-image`` (ein neuer Container aus dem alten Image),
        ``previous-stays`` (der alte Container bleibt stehen), ``empty-data`` (der neue Container beginnt
        mit leerem Datenordner) und ``unknown-from`` (``from=unbekannt``).
        """
        outcome = self.update_outcome
        if outcome == "silent":
            return
        data: Path = old["_data"]
        update = data / "update"
        old_image = self.images[old["Image"]]
        known = None if outcome == "sticky" else old_image
        shown = self._inspect(old)
        before = updater_run.running_version(shown, known) or updater_run.UNKNOWN_VERSION
        if outcome == "unknown-from":
            before = updater_run.UNKNOWN_VERSION
        reference = f"{clone.repository(old['Config']['Image'])}:{version}"
        log = [f"Anforderung: Version '{version}'.", f"Ziel: Container {SERVER}, {before} → {version}."]

        def state(kind: str, message: str) -> None:
            fields = {"state": kind, "version": version, "from": before, "at": "2026-12-01T10:00:00Z"}
            (update / "state").write_bytes(updater_run.format_fields({**fields, "message": message}))
            (update / "log").write_text("".join(f"2026-12-01T10:00:00Z {line}\n" for line in log), "utf-8")

        state(updater_run.INSTALLING, f"Lade {reference}.")
        if reference not in self.registry or outcome == "failed":
            log.append("Die neue Version wurde nicht healthy. Letzte Zeilen ihres Logs:")
            log.extend(self.log_lines)
            log.extend(f"geplaudert: {value}" for value in self.leak())
            log.append("\x1b[31mERROR\x1b[0m: ::error::auch im Log des Updaters ##[group]")
            state(updater_run.FAILED, f"Die neue Version startete nicht, zurück auf {before}.")
            (update / "request").unlink()
            return
        if outcome != "untouched":
            new_image = old_image if outcome == "old-image" else self.images[self.registry[reference]]
            self._name_image(new_image, reference)
            # Anhalten, umbenennen, nach der Klonregel neu anlegen, starten, den alten löschen.
            self._serving.pop(SERVER).stop()
            self.containers[PREVIOUS] = self.containers.pop(SERVER)
            self.containers[PREVIOUS]["Name"] = f"/{PREVIOUS}"
            body = clone.config(shown, (known or {}).get("Config"), reference)
            fresh = outcome == "empty-data"
            done = self._begin(
                SERVER,
                new_image,
                reference,
                data=Path(tempfile.mkdtemp(dir=self.tmp, prefix="leer-")) if fresh else data,
                host=clone.host_config(shown),
                config=body,
            )
            assert done.ok, done.err
            if outcome != "previous-stays":
                self._end(PREVIOUS)
        log.append("Die neue Version ist healthy.")
        state(updater_run.DONE, f"Aktualisiert von {before} auf {version}.")
        (update / "request").unlink()


# --- Aufbau der Tests ------------------------------------------------------------------------------


@pytest.fixture
def web(tmp_path: Path) -> Path:
    """Eine gebaute Web-App, wie Vite sie ablegt: index.html nennt ihr Skript unter /assets/."""
    root = tmp_path / "web-app"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(
        '<!doctype html><html lang="de"><head><title>Stowly</title>'
        '<script type="module" crossorigin src="/assets/index-abc123.js"></script></head>'
        '<body><div id="root"></div></body></html>',
        encoding="utf-8",
    )
    (root / "assets" / "index-abc123.js").write_text("console.log('stowly')", encoding="utf-8")
    return root


@pytest.fixture
def site() -> Any:
    return smoke.Site(*free_ports(3))


@pytest.fixture
def bench(
    tmp_path: Path, site: Any, web: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Bench]:
    # Die Ordner des Prüfstands (mkdtemp) entstehen unter dem Ordner des Tests.
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    made = Bench(tmp_path, site, FakeClock(), web, settings)
    try:
        yield made
    finally:
        made.close()


@pytest.fixture
def overview(tmp_path: Path, site: Any) -> Path:
    """docs/dockerhub.md mit den Ports des Tests in der Compose-Datei, sonst Zeichen für Zeichen."""
    text = OVERVIEW.read_text("utf-8")
    assert '"8010:8010"' in text and '"8443:8443"' in text
    text = text.replace('"8010:8010"', f'"{site.http_port}:8010"').replace(
        '"8443:8443"', f'"{site.https_port}:8443"'
    )
    path = tmp_path / "dockerhub.md"
    path.write_bytes(text.encode("utf-8"))
    return path


def collecting(**parts: Any) -> Any:
    """Ein Lauf, dessen Ausgabe (Log und Annotationen) ``run.out`` sammelt.

    Auf stdout zeigte pytest sie nach einem gescheiterten Test im Log, und dort läse GitHub Actions die
    Annotationen des nachgebildeten Laufs als echte: höchstens zehn je Art und Schritt, sie verdrängten
    die Meldungen über die gescheiterten Tests selbst.
    """
    out = io.StringIO()
    run = smoke.Run(report=smoke.Report(smoke.Mask(), actions=True, stream=out), **parts)
    run.out = out
    return run


def new_run(bench: Bench, compose: Path = OVERVIEW, **more: Any) -> Any:
    return collecting(
        image=CANDIDATE, compose=compose, site=bench.site, docker=bench, clock=bench.clock, **more
    )


def annotations(out: str, kind: str) -> list[str]:
    return [line for line in out.splitlines() if line.startswith(f"::{kind} ")]


def decoded(annotation: str) -> str:
    """Der Text einer Annotation, wie GitHub ihn zeigt."""
    return annotation.split("::", 2)[2].replace("%0A", "\n").replace("%0D", "\r").replace("%25", "%")


def assert_no_commands_but(out: str, *kinds: str) -> None:
    """Keine Zeile der Ausgabe läse GitHub Actions als Befehl, außer den Annotationen des Prüfstands. Der
    Runner beendet eine Zeile auch an einem einzelnen Wagenrücklauf, findet ``##[`` an jeder Stelle einer
    Zeile und ``::`` an ihrem Anfang (actions/runner: ProcessInvoker.cs, ActionCommand.cs)."""
    allowed = tuple(f"::{kind} title={smoke.TITLE}" for kind in kinds)
    assert "\r" not in out
    for line in out.split("\n"):
        assert "##[" not in line, line
        if line.lstrip().startswith("::"):
            assert line.startswith(allowed), line


# --- Die Compose-Datei -----------------------------------------------------------------------------


def test_the_compose_file_comes_out_of_the_overview_character_by_character() -> None:
    compose = smoke.read_compose(OVERVIEW)
    assert compose.startswith("services:\n") and compose.endswith("\n")
    assert f"```yaml\n{compose}```\n" in OVERVIEW.read_text("utf-8")
    # Sie ist, was der Prüfstand voraussetzt: das veröffentlichte Image unter den Namen und Ports, die er
    # vorher frei gefunden hat.
    assert smoke.compose_problems(compose_json(parse_yaml(compose), smoke.PROJECT), smoke.Site()) == []


def test_only_the_first_yaml_block_that_begins_with_services_counts(tmp_path: Path) -> None:
    text = (
        "# Titel\r\n\r\n```yaml\r\nrest:\r\n  - sensor\r\n```\r\n\r\n"
        "```\r\nservices: kein yaml\r\n```\r\n\r\n"
        "```yaml\r\nservices:\r\n  eins: {}\r\n```\r\n\r\n```yaml\r\nservices:\r\n  zwei: {}\r\n```\r\n"
    )
    assert smoke.compose_from_markdown(text) == "services:\n  eins: {}\n"
    with pytest.raises(smoke.Problem, match="Kein yaml-Block"):
        smoke.compose_from_markdown("```yaml\n# Kommentar\nservices:\n```\n")
    # Eine Compose-Datei selbst gilt ganz, auch mit Kommentaren davor.
    file = tmp_path / "docker-compose.yml"
    file.write_bytes(b"# Start: docker compose up -d\r\nservices:\r\n  stowly: {}\r\n")
    assert smoke.read_compose(file) == "# Start: docker compose up -d\nservices:\n  stowly: {}\n"
    with pytest.raises(smoke.Problem, match=r"fehlt\.md lässt sich nicht lesen"):
        smoke.read_compose(tmp_path / "fehlt.md")
    (tmp_path / "leer.md").write_text("# Nichts\n", "utf-8")
    with pytest.raises(smoke.Problem, match=r"leer\.md: Kein yaml-Block"):
        smoke.read_compose(tmp_path / "leer.md")


def test_the_hardening_lines_go_into_the_service_and_nothing_else_moves() -> None:
    plain = smoke.read_compose(OVERVIEW)
    hardened = smoke.with_hardening(plain)
    service = parse_yaml(hardened)["services"]["stowly"]
    assert service["security_opt"] == ["no-new-privileges:true"]
    assert service["cap_drop"] == ["ALL"]
    assert service["logging"] == {"driver": "json-file", "options": {"max-size": "10m", "max-file": "3"}}
    # Sonst steht jede Zeile, wo sie stand.
    added = set(hardened.split("\n")) - set(plain.split("\n"))
    assert [line for line in hardened.split("\n") if line not in added] == plain.split("\n")
    assert {
        key: value for key, value in service.items() if key not in ("security_opt", "cap_drop", "logging")
    } == (parse_yaml(plain)["services"]["stowly"])
    assert smoke.compose_problems(compose_json(parse_yaml(hardened), smoke.PROJECT), smoke.Site()) == []
    with pytest.raises(smoke.Problem, match="hat schon eine Zeile security_opt"):
        smoke.with_hardening(hardened)
    with pytest.raises(smoke.Problem, match="genau ein Dienst"):
        smoke.with_hardening("services: {}\n")


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("xbitwinsdkx/stowly:latest", "ghcr.io/xbitwinsdkx/stowly:latest", "image ist"),
        ("container_name: stowly", "container_name: lager", "container_name ist 'lager'"),
        ('- "8443:8443"', '- "443:8443"', "veröffentlichte Ports ['443', '8010']"),
        ("- stowly-data:/data", "- /volume1/docker/stowly:/data", "genau das Volume stowly-data unter /data"),
        ("name: stowly-data", "name: stowly_stowly-data", "Volumes ['stowly_stowly-data']"),
        ("name: stowly-data", "name: stowly-data\n    external: true", "nicht extern"),
        ("    image:", "    build: .\n    image:", "baut selbst"),
    ],
)
def test_a_compose_file_that_would_touch_something_else_is_not_started(
    old: str, new: str, expected: str
) -> None:
    compose = smoke.read_compose(OVERVIEW)
    assert old in compose
    problems = smoke.compose_problems(
        compose_json(parse_yaml(compose.replace(old, new)), smoke.PROJECT), smoke.Site()
    )
    assert any(expected in problem for problem in problems), problems
    assert smoke.compose_problems({"services": {}}, smoke.Site()) == ["Erwartet ist genau ein Dienst."]
    assert smoke.compose_problems(None, smoke.Site()) == ["Erwartet ist genau ein Dienst."]


# --- Annotationen und Maske ------------------------------------------------------------------------


def test_annotations_encode_what_github_reads_as_syntax() -> None:
    assert smoke.command_data("50 % fertig\r\nzweite Zeile") == "50 %25 fertig%0D%0Azweite Zeile"
    assert smoke.command_property("Image-Test, Stufe 2: x") == "Image-Test%2C Stufe 2%3A x"
    assert (
        smoke.clean("a\x1b[31mb\x1b[0m\x07c\r\nd\te ::warning::f ##[group]g")
        == "abc\nd e : :warning: :f ## [group]g"
    )
    assert smoke.tail("eins\n\nzwei\n" + "x" * 500 + "\n", 2, 10) == "zwei\n" + "x" * 9 + "…"
    assert smoke.fit("x" * 50, 20).endswith("(gekürzt)") and len(smoke.fit("x" * 50, 20)) == 20


def test_a_failed_check_becomes_one_error_without_secrets_or_foreign_commands() -> None:
    out = io.StringIO()
    mask = smoke.Mask()
    secret = mask.add(SECRET)
    report = smoke.Report(mask, actions=True, stream=out)
    stage = report.stage(2, "Compose")
    assert stage.ok("läuft", "nach 6 s") is True
    failed = stage.expect(
        "Probe",
        False,
        expected="alles gut",
        got=f"Token {secret}\n::warning::x \x1b[31mrot ##[error]y",
        diagnosis=lambda: f"Log stowly:\n::add-mask::{secret}\nfertig zu 100 %",
    )
    assert failed is False
    text = out.getvalue()
    assert annotations(text, "error") == [
        "::error title=Image-Test%2C Stufe 2::Probe. Erwartet: alles gut. Gekommen: Token *** : :warning: :x "
        "rot ## [error]y%0ALog stowly:%0A: :add-mask: :***%0Afertig zu 100 %25"
    ]
    assert secret not in text
    assert_no_commands_but(text, "error")
    # Dasselbe steht lesbar im Log.
    assert "  ok     läuft (nach 6 s)" in text and "  FEHLT  Probe" in text
    assert "         gekommen: Token *** : :warning: :x rot ## [error]y" in text
    assert (stage.passed, stage.failed, report.passed) == (["läuft"], ["Probe"], False)


def test_no_line_of_the_log_is_a_command_wherever_foreign_text_ends_up_in_it() -> None:
    """Auch die Notiz hinter „ok" und die Erwartung enthalten fremden Text (eine Version aus /api/health,
    ein Dateiname vom Server). Der Runner läse einen Befehl dort mitten in der Zeile oder hinter einem
    einzelnen Wagenrücklauf; ``##[stop-commands]`` schaltete alle späteren Annotationen des Schritts ab."""
    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=True, stream=out)
    stage = report.stage(5, "Dein Weg, mit echten Teilen")
    stage.ok("/api/health", "Version 0.6.1\r::error title=fremd::x")
    stage.ok("Sicherung", "12 ##[stop-commands]x Bytes")
    stage.ok("lang", "x" * 500)
    stage.fail("Datei", expected="a.age\r\n::warning::y liegt im Ordner ##[group]", got="nichts")
    report.warning(smoke.TITLE, "Hinweis\r::notice::z")
    report.line("  ::add-mask::am Anfang, eingerückt\rzweite ##[error]Zeile")
    report.finish(3)
    text = out.getvalue()
    assert_no_commands_but(text, "error", "warning", "notice")
    # Eine Notiz steht entschärft in einer Zeile, im Log wie im Hinweis am Ende.
    assert "  ok     /api/health (Version 0.6.1 : :error title=fremd: :x)\n" in text
    assert "  ok     Sicherung (12 ## [stop-commands]x Bytes)\n" in text
    assert f"  ok     lang ({'x' * 88} … (gekürzt))\n" in text and stage.notes[-1] == smoke.fit(
        "x" * 500, 100
    )
    assert "Bestanden: /api/health (Version 0.6.1 : :error title=fremd: :x); Sicherung (12 ## [stop-" in text
    # Alles andere fängt die Ausgabe selbst ab, Zeile für Zeile.
    assert "         erwartet: a.age\n| ::warning::y liegt im Ordner ## [group]\n" in text
    assert "  Hinweis: Hinweis\n| ::notice::z\n" in text
    assert "|   ::add-mask::am Anfang, eingerückt\nzweite ## [error]Zeile\n" in text
    # Die Annotationen des Prüfstands selbst bleiben Befehle; was fremd war, steht darin entschärft.
    assert len(annotations(text, "error")) == 1 and len(annotations(text, "notice")) == 1
    assert annotations(text, "warning") == ["::warning title=Image-Test::Hinweis%0A: :notice: :z"]


def test_values_added_later_are_hidden_too_and_the_longest_goes_first() -> None:
    mask = smoke.Mask()
    assert mask.hide(f"vorher {SECRET}") == f"vorher {SECRET}"
    mask.add(SECRET[:12])
    mask.add(SECRET)
    mask.add("kurz")
    assert mask.hide(f"a {SECRET} b {SECRET[:12]} c kurz") == "a *** b *** c kurz"
    assert mask.values == (SECRET, SECRET[:12])


def test_at_most_ten_errors_and_none_longer_than_github_shows() -> None:
    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=True, stream=out)
    stage = report.stage(5, "Dein Weg, mit echten Teilen")
    for number in range(12):
        stage.fail(f"Prüfung {number}", expected="ja", got="nein", diagnosis="Zeile\n" * 2000)
    report.finish(75.4, "Docker 28.0.4.")
    errors = annotations(out.getvalue(), "error")
    assert len(errors) == 10
    assert all(len(decoded(error)) <= smoke.ANNOTATION_MAX for error in errors)
    assert decoded(errors[0]).endswith("(gekürzt)")
    assert decoded(errors[-1]).split("\n") == [
        "3 weitere gescheiterte Prüfungen:",
        "Image-Test, Stufe 5: Prüfung 9. Erwartet: ja. Gekommen: nein",
        "Image-Test, Stufe 5: Prüfung 10. Erwartet: ja. Gekommen: nein",
        "Image-Test, Stufe 5: Prüfung 11. Erwartet: ja. Gekommen: nein",
    ]
    assert errors[-1].startswith("::error title=Image-Test::")


def test_the_notice_names_the_passed_checks_of_each_stage_and_the_time() -> None:
    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=True, stream=out)
    first = report.stage(2, "Compose")
    first.ok("up ohne Nachladen")
    first.ok("healthy", "nach 6 s")
    first.ok("Härtung: up ohne Nachladen")
    first.ok("Härtung: healthy")
    first.ok("down ohne -v: Volume bleibt")
    first.seconds = 58.2
    second = report.stage(5, "Dein Weg, mit echten Teilen")
    second.ok("Registry im Lauf antwortet")
    second.fail("Update endet mit done", expected="done", got="failed")
    second.seconds = 187
    report.finish(250, "Docker 28.0.4 (Engine API 1.48).")
    (notice,) = annotations(out.getvalue(), "notice")
    assert notice.startswith("::notice title=Image-Test::")
    # Mit dem, was die Prüfungen gemessen haben: Das Log, in dem es sonst steht, sieht ohne Anmeldung niemand.
    assert decoded(notice).split("\n") == [
        "Stufe 2 (Compose): 5 von 5 Prüfungen bestanden in 58 s. Bestanden: up ohne Nachladen; healthy (nach "
        "6 s); Härtung: up ohne Nachladen / healthy; down ohne -v: Volume bleibt.",
        "Stufe 5 (Dein Weg, mit echten Teilen): 1 von 2 Prüfungen bestanden in 3 min 7 s; gescheitert: "
        "Update endet mit done. Bestanden: Registry im Lauf antwortet.",
        "Gesamt 4 min 10 s. Docker 28.0.4 (Engine API 1.48).",
    ]
    assert report.passed is False and "Nicht bestanden." in out.getvalue()
    # Wird der Text zu lang, fallen zuerst die Notizen weg, dann die Namen; die Zahlen bleiben.
    for number in range(40):
        first.ok(f"Prüfung {number}", "eine Notiz von fünfzig Zeichen, damit es zu lang wird")
    shorter = report.summary(250)
    assert len(shorter) <= smoke.ANNOTATION_MAX and "; Prüfung 38; Prüfung 39." in shorter
    assert "healthy (nach 6 s)" not in shorter and "eine Notiz" not in shorter
    for number in range(200):
        first.ok(f"eine Prüfung mit einem langen Namen, Nummer {number}")
    assert len(report.summary(250)) <= smoke.ANNOTATION_MAX
    assert "Stufe 2 (Compose): 245 von 245 Prüfungen bestanden in 58 s." in report.summary(250)


def test_outside_of_github_actions_there_are_no_annotations() -> None:
    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=False, stream=out)
    stage = report.stage(2, "Compose")
    stage.fail("Probe", expected="ja", got="nein")
    report.warning(smoke.TITLE, "Hinweis")
    report.finish(3)
    assert "::" not in out.getvalue() and "  FEHLT  Probe" in out.getvalue()


def test_an_answer_is_described_without_its_body() -> None:
    body = json.dumps({"token": SECRET, "device": {"id": "1"}}).encode()
    assert smoke.describe(smoke.Reply(200, {}, body)) == "Status 200"
    refused = {
        "error": {
            "code": "invalid_request",
            "message": "Die Anfrage entspricht nicht dem Vertrag.",
            "details": {"errors": [{"loc": ["body", "password"], "msg": "zu kurz", "type": "x"}]},
        }
    }
    assert smoke.describe(smoke.Reply(422, {}, json.dumps(refused).encode())) == (
        "Status 422 (invalid_request: Die Anfrage entspricht nicht dem Vertrag.; body.password: zu kurz)"
    )
    assert smoke.describe(smoke.Reply(0, error="ConnectionRefusedError: nein")) == (
        "keine Antwort (ConnectionRefusedError: nein)"
    )
    assert smoke.describe(smoke.Reply(503, {}, b"<html>")) == "Status 503"


# --- Der Container wie aus DSM, der Updater, die Versionen ------------------------------------------


def options_of(args: list[str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    index = 1
    while index < len(args) - 1:
        flag = args[index]
        if flag in Bench.FLAGS:
            found.setdefault(flag, []).append("")
            index += 1
        else:
            found.setdefault(flag, []).append(args[index + 1])
            index += 2
    return found


def test_the_container_like_dsm_is_built_from_the_description_of_its_image() -> None:
    """Gegen die Fixture: ein Container, den DSM 6.2 per Mausklick angelegt hat. DSM schreibt jede Variable
    des Images in den Container; sein Image hatte also genau diese Umgebung."""
    made, host = FIXTURE["Config"], FIXTURE["HostConfig"]
    image = {"Config": {"Env": made["Env"], "Labels": made["Labels"]}}
    args = smoke.dsm_run_args(image, made["Image"], "/volume1/docker/stowly", smoke.Site())
    assert args[0] == "run" and args[-1] == made["Image"] == "ghcr.io/beispiel/stowly:0.2.1"
    options = options_of(args)
    assert options["--env"] == [*made["Env"], "STOWLY_IMAGE_TAG=0.4.0"]
    assert options["--name"] == [FIXTURE["Name"].lstrip("/")] == ["stowly"]
    assert options["--hostname"] == [made["Hostname"]]
    assert (
        ("--tty" in options, "--interactive" in options) == (made["Tty"], made["OpenStdin"]) == (True, True)
    )
    assert options["--volume"] == host["Binds"]
    assert options["--network"] == [host["NetworkMode"]]
    assert options["--restart"] == [host["RestartPolicy"]["Name"]] == ["always"]
    assert options["--cpu-shares"] == [str(host["CpuShares"])]
    # Die Fixture stammt aus der Zeit vor HTTPS; heute sind beide Ports veröffentlicht.
    assert host["PortBindings"]["8010/tcp"][0]["HostPort"] == "8010"
    assert options["--publish"] == ["8010:8010", "8443:8443"]
    assert "--detach" in options and "--user" not in options and "--entrypoint" not in options
    # Was sich mit docker run nicht nachbilden lässt: Synologys Docker führt die Umgebung ein zweites Mal
    # unter HostConfig, dazu den Log-Treiber db und das Feld DDSM. Wertet es HostConfig.Env beim Anlegen
    # aus, klebt am NAS alles; diesen Fall fährt Stufe 5 nicht.
    assert host["Env"] == made["Env"] and host["LogConfig"]["Type"] == "db" and made["DDSM"] is False
    assert clone.host_config(FIXTURE)["Env"] == made["Env"]


def test_the_environment_of_the_image_is_set_explicitly_with_the_one_leftover() -> None:
    image = image_of("6", "0.6.1")
    env = smoke.dsm_env(image)
    assert len(env) == len(image["Config"]["Env"]) == 18
    changed = [
        (before, after) for before, after in zip(image["Config"]["Env"], env, strict=True) if before != after
    ]
    assert changed == [("STOWLY_IMAGE_TAG=0.6.1", "STOWLY_IMAGE_TAG=0.4.0")]
    # Ein Image ohne die Variable bekommt sie dazu: Der Rest steht am Container, nicht im Image.
    assert smoke.dsm_env({"Config": {"Env": ["PATH=/usr/bin"]}}) == [
        "PATH=/usr/bin",
        "STOWLY_IMAGE_TAG=0.4.0",
    ]
    assert smoke.dsm_env({"Config": {}}) == ["STOWLY_IMAGE_TAG=0.4.0"]


def test_only_the_leftover_sticks_when_the_updater_clones_such_a_container() -> None:
    """Die Klonregel des Updaters (stowly/updater/clone.py) auf den Container des Prüfstands angewandt: Was
    dem alten Image gleicht, kommt vom neuen; nur der Rest aus dem Profil von DSM klebt (docs/plan-0.7.md,
    Abschnitt 3)."""
    image = image_of("6", "0.6.1")
    reference = f"{smoke.Site().repository}:0.6.1"
    options = options_of(smoke.dsm_run_args(image, reference, "/volume1/docker/stowly", smoke.Site()))
    container = {
        "Id": "ab" * 32,
        "Config": {
            **image["Config"],
            "Env": options["--env"],
            "Hostname": options["--hostname"][0],
            "Image": reference,
        },
        "HostConfig": {"NetworkMode": "bridge", "PortBindings": {"8010/tcp": [{}], "8443/tcp": [{}]}},
    }
    body = clone.config(container, image["Config"], f"{smoke.Site().repository}:{smoke.NEW_VERSION}")
    assert body["Env"] == ["STOWLY_IMAGE_TAG=0.4.0"]
    assert (body["Cmd"], body["Healthcheck"], body["Labels"]) == (None, None, {})
    assert "User" not in body and body["Hostname"] == "stowly"
    assert body["Image"] == "127.0.0.1:5000/stowly:99.0.0"
    # Und so findet der Updater Herkunft und Version des laufenden Containers.
    assert clone.repository(reference) == smoke.Site().repository == "127.0.0.1:5000/stowly"
    assert updater_run.running_version(container, image) == "0.6.1"


def test_what_sticks_to_a_clone_is_told_apart_from_what_the_new_image_brings() -> None:
    """``not_from_image`` gegen die echte Klonregel und Dockers Mischung beim Anlegen, mit einem neuen
    Image, wie 0.7.0 es bringt: keine eigene Umgebung mehr, eine andere Probe, ein anderer Commit."""
    site = smoke.Site()
    old = image_of("6", "0.6.1")
    options = options_of(smoke.dsm_run_args(old, f"{site.repository}:0.6.1", "/volume1/docker/stowly", site))
    user = {"Env": options["--env"], "Hostname": "stowly", "Tty": True, "OpenStdin": True}
    container = {
        "Id": "ab" * 32,
        "Config": {**docker_merge(user, old["Config"]), "Image": f"{site.repository}:0.6.1"},
        "HostConfig": {"NetworkMode": "bridge", "PortBindings": {"8010/tcp": [{}], "8443/tcp": [{}]}},
    }
    base = ("PATH=", "LANG=", "GPG_KEY=", "PYTHON_VERSION=", "PYTHON_SHA256=")
    new = image_of("c", "0.7.0")
    new["Config"]["Env"] = [entry for entry in new["Config"]["Env"] if entry.startswith(base)]
    new["Config"]["Healthcheck"] = {
        **new["Config"]["Healthcheck"],
        "Test": ["CMD", "python", "-m", "stowly.healthcheck"],
    }
    assert len(new["Config"]["Env"]) == 5

    def cloned(image_config: dict[str, Any] | None) -> dict[str, Any]:
        body = clone.config(container, image_config, f"{site.repository}:{smoke.NEW_VERSION}")
        return {"Config": docker_merge(body, new["Config"])}

    # Die Klonregel kennt das alte Image: Nur der Rest klebt, alles andere kommt vom neuen Image.
    made = cloned(old["Config"])
    assert smoke.not_from_image(made, new) == []
    assert sorted(made["Config"]["Env"]) == sorted([*new["Config"]["Env"], "STOWLY_IMAGE_TAG=0.4.0"])
    assert made["Config"]["Healthcheck"]["Test"][-1] == "stowly.healthcheck"
    # Sie kennt es nicht: Alles klebt, auch die alte Probe.
    stuck = cloned(None)
    assert stuck["Config"]["Healthcheck"] == old["Config"]["Healthcheck"]
    names = sorted(
        entry.split("=", 1)[0]
        for entry in old["Config"]["Env"]
        if not entry.startswith((*base, "STOWLY_IMAGE_TAG="))
    )
    assert len(names) == 12 and smoke.not_from_image(stuck, new) == [
        "Probe",
        "Labels (org.opencontainers.image.revision, org.opencontainers.image.version)",
        f"Umgebung ({', '.join(names)})",
    ]
    # Ohne den Rest am Container fehlte er der Umgebung; ein fremder Befehl oder Benutzer fällt ebenso auf.
    assert smoke.not_from_image({"Config": new["Config"]}, new) == ["Umgebung (STOWLY_IMAGE_TAG)"]
    other = {"Config": {**made["Config"], "Cmd": ["sh"], "Entrypoint": ["/init"], "User": "0:0"}}
    assert smoke.not_from_image(other, new) == ["Befehl", "Entrypoint", "Benutzer"]
    assert smoke.not_from_image({}, {}) == ["Umgebung (STOWLY_IMAGE_TAG)"]


def test_the_updater_is_created_with_the_command_the_app_of_0_5_1_shows() -> None:
    container_id = "ab" * 32
    shown = APP_COMMAND.format(id=container_id, image="docker.io/xbitwinsdkx/stowly:0.5.1")
    remove, create = shown.split("; ")
    assert remove == "/usr/local/bin/docker rm -f stowly-updater"
    args = smoke.updater_run_args("docker.io/xbitwinsdkx/stowly:0.5.1", container_id)
    assert ["/usr/local/bin/docker", *args] == shlex.split(create)
    assert smoke.UPDATER == command.NAME


@pytest.mark.parametrize(
    ("labels", "reference"),
    [
        ({smoke.VERSION_LABEL: "0.6.1"}, "127.0.0.1:5000/stowly:0.6.1"),
        ({smoke.VERSION_LABEL: "0.6.1"}, "127.0.0.1:5000/stowly:latest"),
        ({smoke.VERSION_LABEL: "0.6.1-rc.1"}, "127.0.0.1:5000/stowly:0.6.1"),
        ({}, "ghcr.io/beispiel/stowly:0.6.1"),
        (None, "ghcr.io/beispiel/stowly:0.6.1@sha256:" + "0" * 64),
        ({}, "ghcr.io/beispiel/stowly:latest"),
        ({}, "127.0.0.1:5000/stowly"),
    ],
)
def test_the_version_is_read_the_way_the_updater_reads_it(
    labels: dict[str, str] | None, reference: str
) -> None:
    image = {"Config": {"Labels": labels}}
    container = {"Config": {"Image": reference, "Labels": {}}}
    assert smoke.version_for_updater(image, reference) == updater_run.running_version(container, image)
    assert smoke.image_tag(reference) == clone.tag(reference)


def test_names_and_fields_are_read_like_docker_and_the_updater_write_them() -> None:
    for reference in ("docker.io/xbitwinsdkx/stowly:0.5.1", "xbitwinsdkx/stowly:latest", "registry:2"):
        assert smoke.familiar(reference) == clone.familiar(reference)
    assert smoke.familiar("docker.io/library/registry") == "registry:latest"
    assert smoke.familiar("127.0.0.1:5000/stowly") == "127.0.0.1:5000/stowly:latest"
    fields = {
        "state": "done",
        "version": "99.0.0",
        "from": "0.6.1",
        "message": "Aktualisiert von 0.6.1 = gut",
    }
    assert smoke.read_fields(updater_run.format_fields(fields).decode()) == fields
    assert smoke.read_fields("ohne Trenner\r\n a = b \r\na=zweiter\r\n=leer") == {"a": "b"}
    assert smoke.numbers("99.0.0") > smoke.numbers("0.10.2") > smoke.numbers("0.6.1")
    assert smoke.fingerprint_of(b"abc").startswith("BA:78:16:BF:") and len(smoke.fingerprint_of(b"abc")) == 95
    assert smoke.short("sha256:" + "ab" * 32) == "sha256:abababababab" and smoke.short("ab" * 32) == "ab" * 6
    assert smoke.duration(59.4) == "59 s" and smoke.duration(187) == "3 min 7 s"
    assert smoke.dig({"a": [{"b": 1}]}, "a", 0, "b") == 1 and smoke.dig({"a": [1]}, "a", 3, "b") is None


def test_the_same_image_under_two_ids_is_told_by_layers_configuration_and_time() -> None:
    candidate = image_of("c", "0.6.1", CANDIDATE)
    pulled = {
        **copy.deepcopy(candidate),
        "Id": "sha256:" + "1" * 64,
        "RepoTags": ["127.0.0.1:5000/stowly:99.0.0"],
    }
    assert smoke.same_content(candidate, pulled)
    assert not smoke.same_content(candidate, image_of("6", "0.6.1"))
    assert not smoke.same_content(candidate, {**pulled, "Created": "2026-11-17T00:00:00Z"})
    assert not smoke.same_content({"Id": "x", "Config": {}}, {"Id": "y", "Config": {}})


def test_the_request_is_written_by_the_code_of_the_server(tmp_path: Path) -> None:
    done = in_process(smoke.REQUEST_CODE, [smoke.NEW_VERSION, smoke.DEVICE, str(tmp_path / "update")])
    assert (done.code, done.out, done.err) == (0, "", "")
    # Im Container ist es der Ordner, in dem der Updater sucht.
    assert smoke.UPDATE_FOLDER == f"{updater_run.DATA_MOUNT}/{updater_run.UPDATE}"
    fields = updates.read_fields(tmp_path / "update" / "request")
    assert fields is not None and list(fields) == ["version", "requested_at", "device"]
    assert (fields["version"], fields["device"]) == ("99.0.0", "Image-Test")
    assert updates.parse_time(fields["requested_at"]) is not None
    # So liest sie der Updater.
    assert updater_run.VERSION.match(
        updater_run.parse_fields((tmp_path / "update" / "request").read_bytes())["version"]
    )
    assert sorted(path.name for path in (tmp_path / "update").iterdir()) == ["request"]


def test_the_key_pair_for_the_backup_shows_only_its_public_half() -> None:
    done = in_process(smoke.KEYGEN_CODE, [])
    assert done.ok and done.err == ""
    recipient = done.out.strip()
    assert smoke._AGE_RECIPIENT.fullmatch(recipient)
    assert serverconfig.public_key(recipient) == recipient and not serverconfig.is_secret_key(done.out)


# --- Schutz: nichts anfassen, was der Lauf nicht selbst angelegt hat ---------------------------------


class Listing:
    """Ein nachgebildetes docker, das nur Listen kennt: für die Schutzprüfung vor dem ersten Schritt.
    ``silent`` nennt Aufrufe, auf die Docker nicht antwortet."""

    def __init__(self, silent: str = "", **found: list[str]) -> None:
        self.silent = silent
        self.found = found
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, *args: str, timeout_s: float = 60.0, merge: bool = False) -> Any:
        self.calls.append(args)
        if args[0] == self.silent:
            return no("Cannot connect to the Docker daemon")
        if args[0] == "version":
            return ok(json.dumps({"Server": {"Version": "28.0.4", "ApiVersion": "1.48"}}))
        if args[0] == "info":
            return ok("overlay2\n")
        if args[:2] == ("image", "inspect"):
            if args[2] != CANDIDATE:
                return no(f"Error response from daemon: No such image: {args[2]}")
            return ok(
                json.dumps([{"Id": "sha256:" + "c" * 64, "RepoTags": self.found.get("names", [CANDIDATE])}])
            )
        if args == ("ps", "--format", "{{.Names}} {{.Ports}}"):
            return ok("".join(f"{line}\n" for line in self.found.get("published", [])))
        kind = {"ps": "containers", "volume": "volumes", "network": "networks", "image": "tags"}[args[0]]
        assert args[1] in ("--all", "ls"), f"Der Lauf darf nur nachsehen: docker {' '.join(args)}"
        return ok("".join(f"{name}\n" for name in self.found.get(kind, [])))


def run_with(docker: Any, site: Any, **more: Any) -> Any:
    return collecting(**{"image": CANDIDATE, "compose": OVERVIEW, "site": site, "docker": docker, **more})


@pytest.mark.parametrize(
    ("found", "expected"),
    [
        ({"containers": ["stowly"]}, "Container stowly"),
        ({"containers": ["anderes", "stowly-updater"]}, "Container stowly-updater"),
        ({"containers": ["stowly-vorher,netz/alias"]}, "Container stowly-vorher"),
        ({"volumes": ["stowly-data"]}, "Volume stowly-data"),
        ({"networks": ["bridge", "stowly-image-test_default"]}, "Netz stowly-image-test_default"),
        ({"tags": ["xbitwinsdkx/stowly:latest"]}, "Image-Name xbitwinsdkx/stowly:latest"),
        ({"containers": ["stowly"], "volumes": ["stowly-data"]}, "Container stowly; Volume stowly-data"),
    ],
)
def test_it_stops_before_touching_anything_when_one_of_its_names_exists(
    found: dict[str, list[str]], expected: str, site: Any
) -> None:
    docker = Listing(**found)
    run = run_with(docker, site)
    assert smoke.execute(run, [2, 5]) == 2
    out = run.out.getvalue()
    (error,) = annotations(out, "error")
    assert error.startswith("::error title=Image-Test::Schon vorhanden: ") and expected in error
    assert "nichts gelöscht und nichts gestartet" in error
    assert annotations(out, "notice") == []
    # Nur nachgesehen (das stellt Listing sicher), und keine Stufe hat begonnen.
    assert "=== Stufe" not in out and "Aufräumen" not in out
    assert {call[0] for call in docker.calls} <= {"version", "info", "image", "ps", "volume", "network"}


class NoProgram:
    """An der Stelle von ``smoke.Program``: Das Programm gibt es auf diesem Rechner nicht."""

    def __init__(self, binary: str = "docker") -> None:
        self.binary = binary

    def __call__(self, *_args: str, **_more: Any) -> Any:
        return smoke.Done(-1, "", f"{self.binary} ließ sich nicht starten (FileNotFoundError).")


def test_it_stops_when_something_listens_on_one_of_its_ports(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Ohne ss (wie unter Windows) und ohne Container, der den Port veröffentlicht: Es bleibt der Grund.
    monkeypatch.setattr(smoke, "Program", NoProgram)
    run = run_with(Listing(), site)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", site.registry_port))
        listener.listen()
        assert smoke.port_trouble(site.registry_port) == "unter 127.0.0.1 nimmt schon jemand Verbindungen an"
        assert smoke.execute(run, [5]) == 2
    assert (
        f"Schon vorhanden: Port {site.registry_port} ist nicht frei (unter 127.0.0.1 nimmt schon jemand "
        "Verbindungen an). Der Prüfstand fasst nur an"
    ) in run.out.getvalue()
    assert smoke.port_trouble(site.registry_port) is None
    assert smoke.occupied(run_with(Listing(), site)) == []


def test_a_port_that_is_not_free_names_who_holds_it(site: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Steht ein Port im Weg, muss schon der erste Lauf sagen, wer dort lauscht: die Container, die ihn
    veröffentlichen, und was ``ss`` über den Socket weiß."""
    asked: list[tuple[str, ...]] = []

    class Sockets(NoProgram):
        def __call__(self, *args: str, **_more: Any) -> Any:
            asked.append((self.binary, *args))
            port = args[-1].rsplit(":", 1)[-1]
            return smoke.Done(
                0, f'LISTEN 0      4096    0.0.0.0:{port}   0.0.0.0:*   users:(("docker-proxy",pid=7,fd=4))\n'
            )

    monkeypatch.setattr(smoke, "Program", Sockets)
    port = site.http_port
    published = [f"nachbar 0.0.0.0:{port}->80/tcp, [::]:{port}->80/tcp", "anderer 0.0.0.0:1->1/tcp"]
    docker = Listing(published=published)
    run = run_with(docker, site)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", port))
        listener.listen()
        assert smoke.execute(run, [2]) == 2
    (error,) = annotations(run.out.getvalue(), "error")
    assert decoded(error) == (
        f"Schon vorhanden: Port {port} ist nicht frei (unter 127.0.0.1 nimmt schon jemand Verbindungen an; "
        f"Container nachbar 0.0.0.0:{port}->80/tcp, [: :]:{port}->80/tcp; ss: LISTEN 0 4096 0.0.0.0:{port} "
        '0.0.0.0:* users:(("docker-proxy",pid=7,fd=4))). Der Prüfstand fasst nur an, was er selbst angelegt '
        "hat; er hat nichts gelöscht und nichts gestartet."
    )
    assert asked == [("ss", "-H", "-ltnp", f"sport = :{port}")]
    # Auch dafür hat der Lauf nur nachgesehen.
    assert {call[0] for call in docker.calls} <= {"version", "info", "image", "ps", "volume", "network"}


@pytest.mark.skipif(sys.platform != "linux", reason="So verhält sich bind nur unter Linux")
def test_a_port_is_not_free_either_when_someone_listens_on_another_address(site: Any) -> None:
    """Docker veröffentlicht einen Port an allen Adressen. Lauscht schon jemand an einer anderen als
    127.0.0.1, nimmt dort niemand die Probe-Verbindung an; dass der Port nicht frei ist, zeigt erst bind."""
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.2", site.http_port))
        listener.listen()
        assert smoke.port_trouble(site.http_port) == "er lässt sich nicht binden (EADDRINUSE)"
    assert smoke.port_trouble(site.http_port) is None


def test_without_the_candidate_or_without_docker_nothing_starts(site: Any) -> None:
    def aborted(run: Any) -> str:
        assert smoke.execute(run, [2]) == 2
        return run.out.getvalue()

    assert "Das Image stowly:fehlt gibt es lokal nicht." in aborted(
        run_with(Listing(), site, image="stowly:fehlt")
    )
    # Ein Image ohne eigenen Namen verlöre der Lauf, sobald er seine Namen wieder wegnimmt.
    assert "hat lokal keinen Namen" in aborted(run_with(Listing(names=[]), site))
    no_docker = run_with(lambda *_args, **_more: smoke.Done(-1, "", "kein docker"), site)
    assert "::error title=Image-Test::Docker antwortet nicht: kein docker" in aborted(no_docker)
    # Antwortet Docker mitten in der Schutzprüfung nicht, weiß der Lauf nicht, was es gibt: Abbruch.
    half = aborted(run_with(Listing(silent="volume"), site))
    assert "Docker antwortet nicht (docker volume ls): Cannot connect" in half


def test_outside_of_github_actions_it_runs_only_with_the_switch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    called: list[tuple[str, ...]] = []

    class NoDocker(NoProgram):
        def __call__(self, *args: str, **more: Any) -> Any:
            called.append(args)
            return super().__call__(*args, **more)

    monkeypatch.setattr(smoke, "Program", NoDocker)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    # Hier schreibt der Prüfstand wirklich auf stdout: erst lesen, dann prüfen (siehe ``collecting``).
    code, out = smoke.main(["--image", CANDIDATE]), capsys.readouterr()
    assert code == 2 and "nur mit --local" in out.err and called == [] and out.out == ""
    code, out = smoke.main(["--image", CANDIDATE, "--local"]), capsys.readouterr()
    assert code == 2 and "Abbruch: Docker antwortet nicht" in out.out and "::" not in out.out
    assert called == [("version", "--format", "{{json .}}")]
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    code, out = smoke.main(["--image", CANDIDATE, "--stages", "5,2,5"]), capsys.readouterr()
    assert code == 2 and "::error title=Image-Test::Docker antwortet nicht" in out.out
    with pytest.raises(SystemExit):
        smoke.main(["--image", CANDIDATE, "--stages", "1"])
    assert "Stufe '1' gibt es nicht (vorhanden: 2, 5)" in capsys.readouterr().err
    assert smoke.stage_numbers("5, 2,5") == [5, 2] and list(smoke.STAGES) == [2, 5]


def test_a_name_is_taken_away_again_but_never_the_last_one_of_an_image(bench: Bench) -> None:
    run = new_run(bench)
    bench("tag", CANDIDATE, smoke.PUBLISHED_IMAGE)
    assert smoke.untag(run, smoke.PUBLISHED_IMAGE) is True
    assert bench.tags() == {CANDIDATE}
    # Der einzige Name bleibt: Sonst löschte Docker das Image mit.
    assert smoke.untag(run, CANDIDATE) is False
    assert bench.tags() == {CANDIDATE} and bench.called("image", "rm") == [
        ("image", "rm", smoke.PUBLISHED_IMAGE)
    ]
    assert smoke.untag(run, "gibt/es:nicht") is True


def test_every_call_of_docker_has_a_deadline_and_ends_with_it() -> None:
    """Der echte Aufruf, mit Python an der Stelle von docker."""
    python = smoke.Program(sys.executable)
    done = python("-c", "import sys; print('aus'); print('fehler', file=sys.stderr); sys.exit(3)")
    assert (done.code, done.out.strip(), done.err.strip(), done.ok) == (3, "aus", "fehler", False)
    assert done.text.split() == ["aus", "fehler"] and done.data() is None
    merged = python("-c", "import sys; print('[1]', flush=True); print('zwei', file=sys.stderr)", merge=True)
    assert (merged.code, merged.out.split(), merged.err) == (0, ["[1]", "zwei"], "")
    assert (
        python("-c", "print('[1, 2]')").data() == [1, 2] and python("-c", "print('kein JSON')").data() is None
    )
    started = time.monotonic()
    late = python("-c", "import time; print('vorher', flush=True); time.sleep(60)", timeout_s=1.0)
    assert time.monotonic() - started < 20
    assert (late.code, late.out.strip(), late.err) == (-1, "vorher", "Frist von 1 s überschritten.")
    missing = smoke.Program("docker-das-es-hier-nicht-gibt")("version")
    assert (missing.code, missing.err) == (
        -1,
        "docker-das-es-hier-nicht-gibt ließ sich nicht starten (FileNotFoundError).",
    )
    assert smoke.Program().binary == "docker"


@contextlib.contextmanager
def answering(answer: Callable[[socket.socket], None]) -> Iterator[str]:
    """Ein Server für genau eine Anfrage: liest sie und überlässt die Antwort ``answer``. Liefert seine URL."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()

        def serve_once() -> None:
            connection, _address = listener.accept()
            with connection, contextlib.suppress(OSError):
                # Die ganze Anfrage, Kopf und Rumpf: Was beim Schließen ungelesen bliebe, risse die Verbindung
                # ab, bevor die Antwort gelesen ist.
                asked = b""
                while b"\r\n\r\n" not in asked:
                    asked += connection.recv(65536) or b"\r\n\r\n"
                head, _separator, body = asked.partition(b"\r\n\r\n")
                length = re.search(rb"(?i)^content-length: *([0-9]+)", head, re.MULTILINE)
                while length is not None and len(body) < int(length.group(1)):
                    body += connection.recv(65536) or b" " * int(length.group(1))
                answer(connection)

        thread = threading.Thread(target=serve_once, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{listener.getsockname()[1]}/"
        finally:
            thread.join(timeout=30)
            assert not thread.is_alive()


def test_a_request_ends_with_its_deadline_even_when_the_answer_trickles() -> None:
    """Die Frist gilt für die ganze Anfrage. Die Frist eines Sockets gälte je Schritt: Eine Antwort, die
    alle Zehntelsekunde ein Byte schickt, hielte die Anfrage so lange offen, wie sie will."""
    stop = threading.Event()

    def trickle(connection: socket.socket) -> None:
        connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\nConnection: close\r\n\r\n")
        while not stop.wait(0.1):
            connection.sendall(b"x")

    with answering(trickle) as url:
        started = time.monotonic()
        reply = smoke.request("GET", url, timeout_s=1.0)
        elapsed = time.monotonic() - started
        stop.set()
    assert (reply.status, reply.error, reply.body) == (0, "Frist von 1 s überschritten", b"")
    assert 0.9 <= elapsed < 10
    assert smoke.describe(reply) == "keine Antwort (Frist von 1 s überschritten)"


def test_a_request_reads_the_whole_answer_and_notices_one_that_breaks_off() -> None:
    def whole(connection: socket.socket) -> None:
        # In Stücken, und die Verbindung endet danach: Gelesen wird trotzdem alles.
        connection.sendall(
            b"HTTP/1.1 201 Created\r\nContent-Length: 6\r\nX-Probe: ja\r\nConnection: close\r\n\r\nab"
        )
        time.sleep(0.05)
        connection.sendall(b"cdef")

    def chunked(connection: socket.socket) -> None:
        connection.sendall(
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n"
        )

    def short(connection: socket.socket) -> None:
        connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\nConnection: close\r\n\r\nabc")

    def empty(connection: socket.socket) -> None:
        connection.sendall(b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n")

    with answering(whole) as url:
        reply = smoke.request("GET", url)
    assert (reply.status, reply.body, reply.headers["x-probe"], reply.error) == (201, b"abcdef", "ja", "")
    with answering(chunked) as url:
        assert smoke.request("GET", url).body == b"abcde"
    with answering(short) as url:
        reply = smoke.request("GET", url)
    assert (reply.status, reply.error) == (0, "Die Antwort brach nach 3 von 10 Bytes ab.")
    with answering(empty) as url:
        reply = smoke.request("POST", url, body=b"{}")
    assert (reply.status, reply.body) == (204, b"")
    refused = smoke.request("GET", f"http://127.0.0.1:{free_ports(1)[0]}/")
    assert refused.status == 0 and refused.error.startswith("ConnectionRefusedError")


def test_a_value_is_hidden_before_a_text_is_cut_so_no_half_of_it_slips_through(bench: Bench) -> None:
    out = io.StringIO()
    mask = smoke.Mask()
    report = smoke.Report(mask, actions=True, stream=out)
    run = smoke.Run(image=CANDIDATE, compose=OVERVIEW, report=report, docker=bench)
    mask.add(SECRET)
    line = "x" * 190 + SECRET
    assert run.text(f"vorher\n{line}\n", 1, 200) == "x" * 190 + "***"
    stage = report.stage(5, "Dein Weg, mit echten Teilen")
    stage.fail("Probe", expected="nichts", got="y" * 590 + SECRET, diagnosis="z" * 290 + SECRET)
    report.quote("w" * 290 + SECRET)
    assert "GEHEIM" not in out.getvalue() and out.getvalue().count("***") == 5


# --- Warten, mit einer nachgebildeten Uhr ----------------------------------------------------------


def waiting_run(
    states: Iterator[dict[str, Any] | None], clock: FakeClock, **more: Any
) -> tuple[Any, list[Any]]:
    """Ein Lauf, dessen docker nur ``container inspect`` kennt und der Reihe nach diese Zustände zeigt."""
    calls: list[Any] = []

    def docker(*args: str, timeout_s: float = 60.0, merge: bool = False) -> Any:
        calls.append(args)
        assert args[:2] == ("container", "inspect")
        info = next(states)
        return no("Error response from daemon: No such container") if info is None else ok(json.dumps([info]))

    report = smoke.Report(smoke.Mask(), actions=True, stream=io.StringIO())
    return smoke.Run(
        image=CANDIDATE, compose=OVERVIEW, report=report, docker=docker, clock=clock, **more
    ), calls


def state_of(status: str, health: str | None = None, restarts: int = 0) -> dict[str, Any]:
    state: dict[str, Any] = {"Status": status}
    if health is not None:
        state["Health"] = {"Status": health}
    return {"State": state, "RestartCount": restarts}


def test_waiting_for_healthy_asks_every_two_seconds_and_no_real_time_passes() -> None:
    clock = FakeClock()
    states = iter(
        [state_of("created"), *[state_of("running", "starting")] * 2, state_of("running", "healthy")]
    )
    run, calls = waiting_run(states, clock)
    started = time.monotonic()
    status, waited = smoke.wait_healthy(run)
    assert (status, waited) == ("healthy", smoke.Waited("healthy", 6.0)) and waited.after == "nach 6 s"
    assert clock.slept == [2.0, 2.0, 2.0] and len(calls) == 4
    assert time.monotonic() - started < 2


def test_waiting_for_healthy_gives_up_after_180_seconds() -> None:
    clock = FakeClock()
    forever = iter(lambda: state_of("running", "starting"), None)
    run, calls = waiting_run(forever, clock)
    status, waited = smoke.wait_healthy(run)
    assert (status, waited) == ("starting", smoke.Waited(None, 180.0)) and waited.after == "nach 180 s"
    assert len(calls) == 91 and sum(clock.slept) == 180.0


@pytest.mark.parametrize(
    ("info", "expected"),
    [
        (state_of("running", "unhealthy"), "unhealthy"),
        (state_of("exited"), "exited"),
        (state_of("running"), "ohne Healthcheck"),
        (state_of("restarting", restarts=3), "von Docker 3-mal neu gestartet (restarting)"),
        (state_of("running", "starting", restarts=1), "von Docker 1-mal neu gestartet (starting)"),
        (None, "fehlt"),
    ],
)
def test_what_will_not_become_healthy_ends_the_waiting_at_once(
    info: dict[str, Any] | None, expected: str
) -> None:
    clock = FakeClock()
    run, calls = waiting_run(iter([info]), clock)
    assert smoke.wait_healthy(run) == (expected, smoke.Waited(expected, 0.0))
    assert clock.slept == [] and len(calls) == 1


def test_the_total_time_cuts_every_wait_short_and_then_ends_the_run() -> None:
    clock = FakeClock()
    run, _calls = waiting_run(iter(lambda: state_of("running", "starting"), None), clock, total_s=31.0)
    # Die Frist der Prüfung waren 180 Sekunden; dass die Gesamtfrist das Warten beendet hat, sagt der Befund.
    status, waited = smoke.wait_healthy(run)
    assert (status, waited) == ("starting", smoke.Waited(None, 31.0, cut_short=True))
    assert waited.after == "nach 31 s, dann war die Gesamtfrist des Laufs um"
    with pytest.raises(smoke.OutOfTime):
        run.docker("ps")
    with pytest.raises(smoke.OutOfTime):
        run.http("GET", "http://127.0.0.1:9/")
    with pytest.raises(smoke.OutOfTime):
        run.wait(lambda: True, timeout_s=5.0, interval_s=1.0)
    assert smoke.wait_until(clock, lambda: None, timeout_s=0.0, interval_s=1.0) is None
    answers = iter([None, None, "da"])
    assert smoke.wait_until(clock, lambda: next(answers), timeout_s=10.0, interval_s=1.5) == "da"


def test_waiting_for_the_update_reads_update_state_until_it_is_final(tmp_path: Path) -> None:
    clock = FakeClock()
    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=True, stream=out)
    run = smoke.Run(image=CANDIDATE, compose=OVERVIEW, report=report, docker=Listing(), clock=clock)
    update = tmp_path / "update"
    update.mkdir()

    def write(state: str, message: str) -> None:
        fields = {"state": state, "version": "99.0.0", "from": "0.6.1", "at": "x", "message": message}
        (update / "state").write_bytes(updater_run.format_fields(fields))

    clock.after(7, lambda: write("installing", "Lade 127.0.0.1:5000/stowly:99.0.0."))
    clock.after(31, lambda: write("done", "Aktualisiert von 0.6.1 auf 99.0.0."))
    state, waited = smoke.wait_for_update(run, tmp_path)
    assert (state["state"], state["from"], waited) == ("done", "0.6.1", smoke.Waited(True, 32.0))
    assert [line.strip() for line in out.getvalue().splitlines()] == [
        "update/state nach 0 s: noch keine Meldung",
        "update/state nach 8 s: installing: Lade 127.0.0.1:5000/stowly:99.0.0.",
        "update/state nach 32 s: done: Aktualisiert von 0.6.1 auf 99.0.0.",
    ]
    # Ein gescheitertes Update ist auch ein Ende; ohne Meldung endet das Warten mit der Frist.
    write("failed", "Die neue Version startete nicht, zurück auf 0.6.1.")
    assert smoke.wait_for_update(run, tmp_path)[0]["state"] == "failed"
    (update / "state").unlink()
    before = clock.now
    assert smoke.wait_for_update(run, tmp_path, timeout_s=420.0) == ({}, smoke.Waited(None, 420.0))
    assert clock.now - before == 420.0
    assert smoke.update_file(run, tmp_path, "log") is None


def test_the_report_of_an_update_says_what_the_files_say_even_when_docker_cannot_be_asked(
    tmp_path: Path,
) -> None:
    """update/state und update/log liest der Lauf als Dateien. Ist die Gesamtfrist um, kann er Docker nicht
    mehr nach den Containern fragen; was die Dateien sagen, steht trotzdem in der Diagnose."""
    clock = FakeClock()
    report = smoke.Report(smoke.Mask(), actions=True, stream=io.StringIO())
    run = smoke.Run(
        image=CANDIDATE, compose=OVERVIEW, report=report, docker=Listing(), clock=clock, total_s=10.0
    )
    update = tmp_path / "update"
    update.mkdir()
    fields = {"state": "installing", "version": "99.0.0", "from": "0.6.1", "message": "Lade das Image."}
    (update / "state").write_bytes(updater_run.format_fields(fields))
    (update / "log").write_text("eins\n\nzwei\n", "utf-8")
    clock.now += 11.0
    assert smoke.update_report(run, tmp_path).split("\n") == [
        "update/state: state=installing | version=99.0.0 | from=0.6.1 | message=Lade das Image.",
        "(Der Zustand der Container entfällt: Die Gesamtfrist des Laufs ist überschritten.)",
        "update/log:",
        "eins",
        "zwei",
    ]


# --- Von außen, gegen den echten Server --------------------------------------------------------------


@pytest.fixture
def stowly(tmp_path: Path, site: Any, web: Path, settings: Settings) -> Iterator[Path]:
    """Der echte Server auf den Ports des Tests; liefert seinen Datenordner."""
    data = tmp_path / "stowly"
    serving = serve(server_settings(settings, data, web, site))
    try:
        yield data
    finally:
        serving.stop()


def test_the_checks_from_outside_pass_against_the_real_server(stowly: Path, site: Any) -> None:
    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=True, stream=out)
    run = smoke.Run(image=CANDIDATE, compose=OVERVIEW, report=report, site=site, docker=Listing())
    stage = report.stage(2, "Compose")
    assert smoke.checks_from_outside(run, stage) is True
    assert stage.failed == [], out.getvalue()
    assert stage.passed == [
        f"/api/health über {site.http_port}",
        "Web-App samt Skript",
        "CA ohne Anmeldung geladen",
        f"HTTPS über {site.https_port}, gegen die CA geprüft",
        "Pi-Paket",
    ]
    # Die CA ist die aus dem Datenordner, und ihr Fingerabdruck ist der, den die App zeigt.
    ca = smoke.fetch_ca(run, stage, "CA")
    assert ca is not None
    assert smoke.ssl.DER_cert_to_PEM_cert(ca) == (stowly / "tls" / "ca.crt").read_text("ascii")
    made = smoke.first_password(run, stage, "Passwort")
    assert made is not None and run.mask.values == tuple(sorted(made, key=len, reverse=True))
    setup = run.api("GET", "/api/setup", token=made[1]).json()
    assert setup["https"]["ca"]["fingerprint_sha256"] == smoke.fingerprint_of(ca)
    assert smoke.login(run, stage, "Anmeldung", made[0]) and len(run.mask.values) == 3
    assert not any(value in out.getvalue() for value in run.mask.values)
    # Nach einem Update vertrauen die Geräte der CA von vorher: dieselbe Reihe, ohne die CA neu zu holen.
    assert smoke.checks_from_outside(run, stage, "danach: ", ca=ca) is True
    assert stage.failed == [] and stage.passed[-3:] == [
        "danach: Web-App samt Skript",
        f"danach: HTTPS über {site.https_port}, gegen die CA von vorher geprüft",
        "danach: Pi-Paket",
    ]


def test_https_is_checked_against_the_authority_and_says_so_when_it_cannot(
    stowly: Path, site: Any, tmp_path: Path, web: Path, settings: Settings
) -> None:
    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=True, stream=out)
    run = smoke.Run(image=CANDIDATE, compose=OVERVIEW, report=report, site=site, docker=Listing())
    stage = report.stage(2, "Compose")
    # Die CA eines anderen Stowly: HTTPS antwortet, aber das Zertifikat stammt nicht von ihr.
    other = smoke.Site(*free_ports(3))
    elsewhere = serve(server_settings(settings, tmp_path / "anderes", web, other))
    try:
        foreign = smoke.Run(image=CANDIDATE, compose=OVERVIEW, report=report, site=other, docker=Listing())
        wrong = smoke.fetch_ca(foreign, stage, "andere CA")
    finally:
        elsewhere.stop()
    assert wrong is not None
    with mock.patch.object(smoke, "containers_report", lambda *_args, **_more: "stowly: healthy"):
        assert smoke.check_https(run, stage, "HTTPS", wrong) is False
        assert smoke.check_https(run, stage, "HTTPS", None) is True
    assert stage.failed == ["HTTPS"] and stage.passed == ["andere CA", "HTTPS (ohne Zertifikatsprüfung)"]
    (error,) = annotations(out.getvalue(), "error")
    assert "keine Antwort (SSLCertVerificationError" in error
    assert "Ohne Zertifikatsprüfung: Status 200." in decoded(error).split("\n")


def test_an_image_without_the_web_app_is_told_apart_from_one_that_does_not_answer(
    tmp_path: Path, site: Any, settings: Settings
) -> None:
    empty = tmp_path / "leer"
    empty.mkdir()
    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=True, stream=out)
    run = smoke.Run(image=CANDIDATE, compose=OVERVIEW, report=report, site=site, docker=Listing())
    stage = report.stage(2, "Compose")
    serving = serve(server_settings(settings, tmp_path / "stowly", empty, site))
    try:
        # Der Server läuft, nur die Web-App fehlt: Die übrigen Prüfungen laufen weiter.
        assert smoke.checks_from_outside(run, stage) is True
    finally:
        serving.stop()
    assert stage.failed == ["Web-App samt Skript"] and len(stage.passed) == 4
    (error,) = annotations(out.getvalue(), "error")
    assert "Status 503 (so antwortet ein Image ohne gebaute Web-App)" in error
    # Antwortet niemand, steht das einmal da, mit der Diagnose von den Containern; der Rest entfällt.
    with mock.patch.object(smoke, "containers_report", lambda *_args, **_more: "stowly: exited, Exit-Code 3"):
        assert smoke.checks_from_outside(run, stage, "danach: ") is False
    assert stage.failed == ["Web-App samt Skript", f"danach: /api/health über {site.http_port}"]
    errors = annotations(out.getvalue(), "error")
    assert len(errors) == 2 and "keine Antwort (ConnectionRefusedError" in errors[1]
    assert decoded(errors[1]).split("\n")[1] == "stowly: exited, Exit-Code 3"


# --- Beide Stufen von Anfang bis Ende ----------------------------------------------------------------


def test_both_stages_pass_and_leave_nothing_behind(
    bench: Bench, overview: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Was anderen gehört, steht daneben und muss den Lauf unberührt überstehen.
    bench.stranger("nachbar")
    bench.volumes["nachbar-data"] = tmp_path / "nachbar-data"
    bench.volumes["nachbar-data"].mkdir()
    bench.networks.add("nachbar_default")
    bench.images["sha256:" + "f" * 64] = {"Id": "sha256:" + "f" * 64, "RepoTags": ["nachbar:1"], "Config": {}}
    run = new_run(bench, overview)
    code = smoke.execute(run, [2, 5])
    out, elsewhere = run.out.getvalue(), capsys.readouterr()
    assert code == 0, out
    assert annotations(out, "error") == [] and annotations(out, "warning") == []
    (notice,) = annotations(out, "notice")
    assert out.splitlines()[-1] == notice and len(decoded(notice)) <= smoke.ANNOTATION_MAX
    summary = decoded(notice).split("\n")
    assert summary[0].startswith("Stufe 2 (Compose): 28 von 28 Prüfungen bestanden in ")
    assert summary[1].startswith("Stufe 5 (Dein Weg, mit echten Teilen): 43 von 43 Prüfungen bestanden in ")
    assert summary[2].endswith("Docker 28.0.4 (Engine API 1.48, Speicher overlay2).")
    assert_no_commands_but(out, "notice")

    # Compose lud nie nach, und es lief immer der Kandidat.
    ups = [call for call in bench.called("compose") if "up" in call]
    assert len(ups) == 3 and all(call[-2:] == ("--pull", "never") for call in ups)
    assert bench.called("pull") == [
        ("pull", smoke.REGISTRY_IMAGE),
        ("pull", f"{smoke.RELEASED}:0.6.1"),
        ("pull", f"{smoke.RELEASED}:0.5.1"),
    ]
    # Die Namen der Prüfungen, je mit dem, was sie gemessen haben: welches Image lief, wie lange es dauerte.
    assert (
        summary[0].split("Bestanden: ")[1].startswith("docker compose ist da (2.38.2); Compose-Datei passt")
    )
    assert "; es läuft der Kandidat (Image-ID) (sha256:cccccccccccc); healthy (nach 6 s); " in summary[0]
    assert "; wieder der Kandidat (Image-ID) (sha256:cccccccccccc); wieder healthy (nach 6 s); " in summary[0]
    assert (
        "; Härtung: up ohne Nachladen / es läuft der Kandidat (Image-ID) (sha256:cccccccccccc) / die Zeilen "
        "wirken / healthy (nach 6 s) / " in summary[0]
    )
    published = "; es läuft das veröffentlichte 0.6.1 (Image-ID) (sha256:666666666666); 0.6.1 ist healthy ("
    assert published in summary[1]
    assert (
        "; Update endet mit done (nach 20 s); danach läuft der Kandidat (Image-ID) (sha256:cccccccccccc); "
        "alter Container gelöscht; Kandidat ist healthy (nach 6 s); " in summary[1]
    )
    # Stufe 5: beide Seiten lagen in der Registry, die Anforderung schrieb der Code des Servers.
    assert bench.registry == {
        f"{bench.site.repository}:0.6.1": "sha256:" + "6" * 64,
        f"{bench.site.repository}:99.0.0": "sha256:" + "c" * 64,
    }
    (request,) = bench.requests
    assert (request["version"], request["device"]) == ("99.0.0", "Image-Test")
    # Am Klon klebt nur der Rest: Befehl, Probe, Umgebung und Labels kommen sonst vom Kandidaten.
    assert (
        "; Rest STOWLY_IMAGE_TAG=0.4.0 klebt; sonst kommt alles vom Kandidaten (Befehl, Probe, Umgebung, "
        "Labels); " in summary[1]
    )
    areas = " / ".join(smoke.AREAS)
    assert f"; eingerichtet: {areas}; " in summary[1] and f"; gilt weiter: {areas}; " in summary[1]

    # Kein Testwert in einer Ausgabe: zwei Passwörter, Geräte-Tokens, der Schlüssel der Sicherung, der
    # Token für Home Assistant, der Sensor-Token und der API-Schlüssel.
    values = run.mask.values
    assert len(values) >= 9 and all(len(value) >= 20 for value in values)
    assert not any(value in out + elsewhere.out + elsewhere.err for value in values)
    assert not any(value in " ".join(call) for call in bench.calls for value in values)

    # Nichts bleibt: keine Container, kein Volume, kein Netz, kein vergebener Name, kein Ordner. Was anderen
    # gehört, steht noch da, und kein Aufruf hat es genannt.
    assert list(bench.containers) == ["nachbar"] and list(bench.volumes) == ["nachbar-data"]
    assert bench.networks == {"bridge", "host", "none", "nachbar_default"}
    assert bench.tags() == {
        CANDIDATE,
        f"{smoke.RELEASED}:0.6.1",
        f"{smoke.RELEASED}:0.5.1",
        smoke.REGISTRY_IMAGE,
        "nachbar:1",
    }
    assert not [call for call in bench.calls if any("nachbar" in part for part in call)]
    assert "sha256:" + "c" * 64 in bench.images
    assert list((tmp_path / "tmp").iterdir()) == []
    assert out.count("Alles entfernt, was der Lauf angelegt hat.") == 2
    # Beim Aufräumen geht der Updater zuerst: Er soll nichts mehr anlegen, während der Rest verschwindet.
    start = bench.calls.index(("pull", smoke.REGISTRY_IMAGE))
    removed = [call[-1] for call in bench.calls[start:] if call[0] == "rm"]
    assert removed[0] == UPDATER and {SERVER, smoke.REGISTRY} <= set(removed[1:])


def test_stage_two_alone_and_what_it_asks_of_docker(bench: Bench, overview: Path) -> None:
    run = new_run(bench, overview)
    code, out = smoke.execute(run, [2]), run.out.getvalue()
    assert code == 0, out
    assert "=== Stufe 2: Compose ===" in out and "Stufe 5" not in out
    # Die Datei wird gefahren, wie sie in der Übersicht steht.
    assert f"    | {smoke.read_compose(overview).splitlines()[2]}" in out
    steps = [call[5:] for call in bench.called("compose", "--project-name", smoke.PROJECT, "--file")]
    assert steps == [
        ("config", "--format", "json"),
        ("config", "--format", "json"),
        ("up", "--detach", "--pull", "never"),
        ("down",),
        ("up", "--detach", "--pull", "never"),
        ("down", "--volumes"),
        ("up", "--detach", "--pull", "never"),
        ("down", "--volumes"),
    ]
    files = [Path(call[4]).name for call in bench.called("compose", "--project-name")]
    assert files == [
        "docker-compose.yml",
        "docker-compose.haertung.yml",
        *["docker-compose.yml"] * 4,
        *["docker-compose.haertung.yml"] * 2,
    ]
    assert bench.called("tag") == [("tag", CANDIDATE, smoke.PUBLISHED_IMAGE)]
    assert bench.called("pull") == [] and bench.called("run") == []


def test_green_would_prove_nothing_if_compose_took_the_published_image(bench: Bench, overview: Path) -> None:
    bench.compose_pulls = True
    run = new_run(bench, overview)
    code, out = smoke.execute(run, [2]), run.out.getvalue()
    assert code == 1, out
    errors = annotations(out, "error")
    assert len(errors) == 2
    assert errors[0].startswith(
        "::error title=Image-Test%2C Stufe 2::es läuft der Kandidat (Image-ID). Erwartet: "
    )
    assert (
        "Erwartet: Image-ID sha256:cccccccccccc (der Kandidat). Gekommen: sha256:aaaaaaaaaaaa " in errors[0]
    )
    assert "(xbitwinsdkx/stowly:latest)" in errors[0]
    assert errors[1].startswith(
        "::error title=Image-Test%2C Stufe 2::Härtung: es läuft der Kandidat (Image-ID)."
    )
    (notice,) = annotations(out, "notice")
    assert (
        "gescheitert: es läuft der Kandidat (Image-ID); Härtung: es läuft der Kandidat (Image-ID)." in notice
    )
    # Auch dann ist danach alles weg, was der Lauf angelegt hat; das geladene Image bleibt wie jedes geladene.
    assert bench.containers == {} and bench.volumes == {} and CANDIDATE in bench.tags()
    assert smoke.PUBLISHED_IMAGE not in bench.tags() or "sha256:" + "a" * 64 in bench.images


def test_a_failed_update_is_reported_with_state_log_and_containers_and_without_secrets(
    bench: Bench, overview: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = new_run(bench, overview)
    bench.update_outcome = "failed"
    bench.leak = lambda: run.mask.values
    code = smoke.execute(run, [5])
    out, elsewhere = run.out.getvalue(), capsys.readouterr()
    assert code == 1, out
    (error,) = annotations(out, "error")
    assert error.startswith(
        "::error title=Image-Test%2C Stufe 5::Update endet mit done. Erwartet: update/state: "
    )
    shown = decoded(error)
    assert len(shown) <= smoke.ANNOTATION_MAX
    lines = shown.split("\n")
    assert lines[0].endswith(
        "nach 20 s: state=failed, version=99.0.0, from=0.6.1, message=Die neue Version startete nicht, "
        "zurück auf 0.6.1."
    )
    assert lines[1].startswith("update/state: state=failed | version=99.0.0 | from=0.6.1 | at=")
    # Gleich danach, was die Container sagen: Die alte Version läuft wieder.
    assert lines[2:5] == [
        "stowly: healthy, Image sha256:666666666666",
        "stowly-vorher: fehlt",
        "stowly-updater: ohne Healthcheck, Image sha256:555555555555",
    ]
    assert lines[5] == "update/log:" and "Anforderung: Version '99.0.0'." in lines[6]
    assert lines.index("Log stowly:") > lines.index("update/log:") and "Log stowly-updater:" in lines
    # Was die Logs ausplaudern, erscheint maskiert, und nichts darin läse GitHub als Befehl.
    values = run.mask.values
    assert len(values) >= 6 and "geplaudert: ***" in shown
    assert not any(value in out + elsewhere.out + elsewhere.err for value in values)
    assert "ERROR: : :error: :auch im Log des Updaters ## [group]" in shown and "\x1b" not in out
    assert_no_commands_but(out, "error", "notice")
    (notice,) = annotations(out, "notice")
    assert "gescheitert: Update endet mit done. Bestanden: " in notice
    assert "danach läuft der Kandidat" not in notice
    # 0.6.1 lief weiter; aufgeräumt ist trotzdem.
    assert bench.containers == {} and bench.registry and "Alles entfernt" in out


def test_the_diagnosis_of_a_failed_update_keeps_what_matters_within_the_limit(
    bench: Bench, overview: Path
) -> None:
    """Eine Annotation endet nach 3000 Zeichen, und sie ist alles, was ohne Anmeldung zu sehen ist. Auch wenn
    das Log der neuen Version aus langen Zeilen besteht, stehen darin der Zustand der Container und das Ende
    von update/log; gekürzt wird hinten, an den Logs der Container."""
    bench.update_outcome = "failed"
    bench.log_lines = [f"Zeile {number} der neuen Version: " + "x" * 400 for number in range(40)]
    run = new_run(bench, overview)
    assert smoke.execute(run, [5]) == 1
    (error,) = annotations(run.out.getvalue(), "error")
    shown = decoded(error)
    assert len(shown) <= smoke.ANNOTATION_MAX
    lines = shown.split("\n")
    assert lines[1].startswith("update/state: state=failed | ")
    assert [line.split(":")[0] for line in lines[2:5]] == [SERVER, PREVIOUS, UPDATER]
    log = lines[lines.index("update/log:") + 1 : lines.index("Log stowly:")]
    assert log[-1].endswith("ERROR: : :error: :auch im Log des Updaters ## [group]")
    assert " Zeile 39 der neuen Version: xxx" in log[-2] and log[-2].endswith("x…")
    assert 3 <= len(log) <= 12 and sum(len(line) + 1 for line in log) <= smoke.UPDATE_LOG_MAX
    # Für sich: die letzten Zeilen, die zusammen passen, und immer die letzte.
    assert smoke.last_lines("a\nbb\nccc", 7) == "bb\nccc" and smoke.last_lines("a\nbb\nccc", 1) == "ccc"
    assert smoke.last_lines("a\nbb\nccc", 100) == "a\nbb\nccc"


def test_green_would_not_tell_the_cases_apart_if_everything_stuck_to_the_clone(
    bench: Bench, overview: Path
) -> None:
    """Kennt die Klonregel des Updaters das alte Image nicht, klebt alles vom alten Container, auch seine
    Probe und seine Labels, und der Updater meldet trotzdem ``done`` (docs/plan-0.7.md, Abschnitt 3). Liefe
    der Kandidat so, hätte der Lauf ihn nie ohne die alten Werte gesehen: Das muss Rot sein. In Runde 0
    verrät es das Label mit dem Commit des Baus; Befehl, Probe und Umgebung gleichen sich da noch."""
    bench.update_outcome = "sticky"
    run = new_run(bench, overview)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 1, out
    (error,) = annotations(out, "error")
    assert decoded(error) == (
        "sonst kommt alles vom Kandidaten (Befehl, Probe, Umgebung, Labels). Erwartet: Befehl, Probe, "
        "Benutzer, Arbeitsordner und Labels wie im Image des Kandidaten, die Umgebung bis auf den Rest "
        "ebenso. Gekommen: anders als im Image des Kandidaten: Labels (org.opencontainers.image.revision)"
    )
    (notice,) = annotations(out, "notice")
    assert "42 von 43 Prüfungen bestanden" in notice and "; Update endet mit done (nach 20 s); " in notice
    assert "; Rest STOWLY_IMAGE_TAG=0.4.0 klebt; " in notice
    assert bench.containers == {}


@pytest.mark.parametrize(
    ("outcome", "first", "said"),
    [
        ("silent", "Update endet mit done", "Gekommen: nach 420 s: state=fehlt, version=, from=, message="),
        ("unknown-from", "Update endet mit done", "state=done, version=99.0.0, from=unbekannt, "),
        ("untouched", "danach läuft der Kandidat (Image-ID)", "Gekommen: sha256:666666666666 ("),
        ("old-image", "danach läuft der Kandidat (Image-ID)", "Gekommen: sha256:666666666666 ("),
        ("previous-stays", "alter Container gelöscht", ", stowly-vorher noch da"),
        ("empty-data", "HTTPS über {https}, gegen die CA von vorher geprüft", "SSLCertVerificationError"),
    ],
)
def test_stage_five_turns_red_when_the_update_only_claims_to_be_done(
    bench: Bench, overview: Path, outcome: str, first: str, said: str
) -> None:
    """Die Gegenproben zum Update: keine Meldung, ``done`` ohne das Ergebnis, das falsche Image, der alte
    Container noch da, ein leerer Datenordner. Jede muss Rot ergeben, und zwar an der Prüfung, die es
    zuerst merkt; ein Umbau des Prüfstands darf keine dieser Sicherungen still lösen."""
    bench.update_outcome = outcome
    run = new_run(bench, overview)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 1, out
    found = decoded(annotations(out, "error")[0]).split("\n")[0]
    assert found.startswith(f"{first.format(https=bench.site.https_port)}. Erwartet: "), found
    assert said in found
    (notice,) = annotations(out, "notice")
    assert f"; gescheitert: {first.format(https=bench.site.https_port)}" in notice
    # Auch dann bleibt nichts zurück.
    assert bench.containers == {} and bench.tags() >= {CANDIDATE, f"{smoke.RELEASED}:0.6.1"}
    assert "Alles entfernt, was der Lauf angelegt hat." in out


def test_a_pull_that_fails_at_the_network_is_tried_again(bench: Bench, overview: Path) -> None:
    """Für registry:2 gibt es nur eine Quelle. Ein einzelner Fehler im Netz soll keine Runde kosten: bis zu
    drei Versuche mit kurzer Pause. Was eine Registry ablehnt, wird nicht wiederholt; der Test zu ghcr.io
    und Docker Hub weiter unten zählt die Aufrufe."""
    bench.net_errors = {smoke.REGISTRY_IMAGE: 2, f"{smoke.RELEASED}:0.6.1": 1}
    run = new_run(bench, overview)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 0, out
    assert annotations(out, "error") == [] and annotations(out, "warning") == []
    assert bench.called("pull") == [
        *[("pull", smoke.REGISTRY_IMAGE)] * 3,
        *[("pull", f"{smoke.RELEASED}:0.6.1")] * 2,
        ("pull", f"{smoke.RELEASED}:0.5.1"),
    ]
    assert bench.clock.slept.count(smoke.PULL_PAUSE_S) == 3
    assert out.count("  Laden, Versuch 1 von 3; der nächste in 5 s.") == 2
    assert out.count("  Laden, Versuch 2 von 3; der nächste in 5 s.") == 1

    # Dreimal gescheitert ist gescheitert, und der Befund nennt, was docker zuletzt gesagt hat.
    bench.net_errors = {smoke.REGISTRY_IMAGE: 3}
    again = new_run(bench, overview)
    assert smoke.execute(again, [5]) == 1
    (error,) = annotations(again.out.getvalue(), "error")
    assert decoded(error) == (
        f"Registry im Lauf antwortet. Erwartet: registry:2 läuft und http://{bench.site.registry}/v2/ "
        "antwortet mit 200. Gekommen: docker pull endet mit 1: Error response from daemon: Get "
        '"https://registry.example.org/v2/": net/http: TLS handshake timeout'
    )
    assert len(bench.called("pull")) == 9 and bench.containers == {}


def test_a_registry_that_does_not_answer_is_reported_with_what_it_said(bench: Bench, overview: Path) -> None:
    """Der Container der Registry läuft, aber /v2/ antwortet nie mit 200: Im Befund steht, was die Probe
    zuletzt sah, nicht die Container-ID, die ``docker run -d`` ausgibt."""
    bench.registry_status = 503
    run = new_run(bench, overview)
    assert smoke.execute(run, [5]) == 1
    (error,) = annotations(run.out.getvalue(), "error")
    lines = decoded(error).split("\n")
    assert lines[0] == (
        f"Registry im Lauf antwortet. Erwartet: registry:2 läuft und http://{bench.site.registry}/v2/ "
        "antwortet mit 200, nach höchstens 60 s. Gekommen: Status 503 nach 60 s"
    )
    assert lines[1] == "stowly-image-test-registry: ohne Healthcheck, Image sha256:eeeeeeeeeeee"
    assert bench.called("pull") == [("pull", smoke.REGISTRY_IMAGE)] and bench.containers == {}


def test_what_ghcr_does_not_hand_out_comes_from_docker_hub_and_a_warning_says_so(
    bench: Bench, overview: Path
) -> None:
    """Der Lauf fragt ghcr.io ohne Anmeldung. Gibt es die veröffentlichten Images so nicht heraus, kommen
    dieselben von Docker Hub: Die Stufe läuft wie sonst, und ein Hinweis nennt den Grund."""
    for version in ("0.6.1", "0.5.1"):
        bench.remote[f"{smoke.HUB}:{version}"] = bench.remote.pop(f"{smoke.RELEASED}:{version}")
    run = new_run(bench, overview)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 0, out
    assert annotations(out, "error") == []
    (warning,) = annotations(out, "warning")
    assert warning.startswith(
        "::warning title=Image-Test%2C Stufe 5::ghcr.io/xbitwinsdkx/stowly gab ein veröffentlichtes Image "
        "nicht heraus (der Lauf fragt ohne Anmeldung); dasselbe kam von Docker Hub (xbitwinsdkx/stowly). "
        "ghcr.io/xbitwinsdkx/stowly:0.6.1: Error response from daemon: pull access denied for "
    )
    assert "; ghcr.io/xbitwinsdkx/stowly:0.5.1: Error response from daemon: pull access denied" in warning
    assert bench.called("pull") == [
        ("pull", smoke.REGISTRY_IMAGE),
        ("pull", f"{smoke.RELEASED}:0.6.1"),
        ("pull", f"{smoke.HUB}:0.6.1"),
        ("pull", f"{smoke.RELEASED}:0.5.1"),
        ("pull", f"{smoke.HUB}:0.5.1"),
    ]
    (notice,) = annotations(out, "notice")
    assert "43 von 43 Prüfungen bestanden" in notice
    assert (
        "veröffentlichte Images 0.6.1 und 0.5.1 geladen (xbitwinsdkx/stowly:0.6.1 und "
        "xbitwinsdkx/stowly:0.5.1); " in notice
    )
    # Der Updater entstand mit dem Befehl der App: Das Image von Docker Hub heißt schon, wie sie es nennt.
    assert [call[-4] for call in bench.called("run", "-d")] == ["docker.io/xbitwinsdkx/stowly:0.5.1"]
    # Die geladenen Images bleiben unter ihrem Namen liegen; sonst ist alles weg.
    assert bench.containers == {}
    assert bench.tags() == {CANDIDATE, f"{smoke.HUB}:0.6.1", f"{smoke.HUB}:0.5.1", smoke.REGISTRY_IMAGE}


def test_released_images_that_come_from_neither_place_end_the_stage_with_both_reasons(
    bench: Bench, overview: Path
) -> None:
    del bench.remote[f"{smoke.RELEASED}:0.5.1"]
    run = new_run(bench, overview)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 1, out
    (error,) = annotations(out, "error")
    assert error.startswith(
        "::error title=Image-Test%2C Stufe 5::veröffentlichte Images 0.6.1 und 0.5.1 geladen. Erwartet: "
        "docker pull endet mit 0 (von ghcr.io/xbitwinsdkx/stowly, sonst von Docker Hub), beide Images liegen "
        "lokal. Gekommen: ghcr.io/xbitwinsdkx/stowly:0.5.1: Error response from daemon: pull access denied "
    )
    assert "; xbitwinsdkx/stowly:0.5.1: Error response from daemon: pull access denied for " in error
    assert annotations(out, "warning") == []
    # Kein Container von Stowly entstand; die Registry des Laufs ist wieder weg.
    assert bench.called("run", "--detach", "--name", SERVER) == [] and bench.containers == {}
    assert bench.tags() == {CANDIDATE, f"{smoke.RELEASED}:0.6.1", smoke.REGISTRY_IMAGE}


def test_an_error_inside_the_script_is_reported_and_cleaned_up_after(bench: Bench, overview: Path) -> None:
    run = new_run(bench, overview)
    with mock.patch.object(smoke, "checks_from_outside", side_effect=KeyError(SECRET)):
        run.mask.add(SECRET)
        assert smoke.execute(run, [2]) == 1
    out = run.out.getvalue()
    errors = annotations(out, "error")
    assert len(errors) == 1 and "Fehler im Prüfskript" in errors[0] and "KeyError: '***'" in errors[0]
    assert "image_smoke.py" in decoded(errors[0]) and SECRET not in out
    assert bench.containers == {} and bench.volumes == {} and bench.tags() == {CANDIDATE}
    # Auch ein Abbruch von außen (Strg+C, das Ende des Jobs) räumt vorher auf, und der Lauf meldet sich
    # nicht als bestanden: Am Lauf steht, in welcher Stufe er endete.
    with (
        mock.patch.object(smoke, "checks_from_outside", side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        smoke.execute(run := new_run(bench, overview), [2])
    assert bench.containers == {} and bench.volumes == {} and bench.tags() == {CANDIDATE}
    out = run.out.getvalue()
    assert "Alles entfernt, was der Lauf angelegt hat." in out and "Nicht bestanden." in out
    (error,) = annotations(out, "error")
    assert decoded(error) == (
        "Stufe abgebrochen. Erwartet: die Stufe läuft durch. Gekommen: Der Lauf wurde von außen beendet "
        "(Strg+C oder SIGTERM)."
    )
    assert "; gescheitert: Stufe abgebrochen. Bestanden: " in annotations(out, "notice")[0]


def test_an_error_outside_of_a_stage_is_reported_at_the_run_too(site: Any) -> None:
    """Das Log sieht ohne Anmeldung niemand. Scheitert das Skript vor der ersten Stufe an etwas anderem als
    einem erwarteten Problem, stünde am Lauf sonst nur „exit code 1"."""

    def broken(*_args: str, **_more: Any) -> Any:
        raise RuntimeError(f"so nicht: {SECRET}\r::error::fremd ##[group]")

    run = run_with(broken, site)
    run.mask.add(SECRET)
    assert smoke.execute(run, [2, 5]) == 1
    out = run.out.getvalue()
    (error,) = annotations(out, "error")
    lines = decoded(error).split("\n")
    assert error.startswith("::error title=Image-Test::Fehler im Prüfskript außerhalb einer Stufe: ")
    assert lines[:2] == [
        "Fehler im Prüfskript außerhalb einer Stufe: RuntimeError: so nicht: ***",
        ": :error: :fremd ## [group]",
    ]
    assert "Traceback (most recent call last):" in lines and any("image_smoke.py" in line for line in lines)
    assert SECRET not in out and annotations(out, "notice") == [] and "=== Stufe" not in out
    assert_no_commands_but(out, "error")


def test_a_diagnosis_that_fails_never_costs_the_finding() -> None:
    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=True, stream=out)
    stage = report.stage(5, "Dein Weg, mit echten Teilen")

    def broken() -> str:
        raise ValueError("kein JSON")

    def late() -> str:
        raise smoke.OutOfTime("Die Gesamtfrist des Laufs ist überschritten.")

    assert stage.expect("eins", False, expected="ja", got="nein", diagnosis=broken) is False
    assert stage.expect("zwei", False, expected="ja", got="nein", diagnosis=late) is False
    assert [decoded(error) for error in annotations(out.getvalue(), "error")] == [
        "eins. Erwartet: ja. Gekommen: nein\n(Die Diagnose entfällt: ValueError: kein JSON)",
        "zwei. Erwartet: ja. Gekommen: nein\n(Die Diagnose entfällt: Die Gesamtfrist des Laufs ist "
        "überschritten.)",
    ]
    assert stage.failed == ["eins", "zwei"]


def test_the_wrong_image_is_reported_even_when_the_time_ends_before_the_diagnosis() -> None:
    """Der Befund steht fest, sobald die Image-IDs verglichen sind. Die Diagnose (Zustand und Log des
    Containers) entsteht erst danach; reicht die Gesamtfrist dafür nicht mehr, entfällt nur sie."""
    clock = FakeClock()

    def docker(*args: str, timeout_s: float = 60.0, merge: bool = False) -> Any:
        if args[:2] == ("container", "inspect"):
            return ok(json.dumps([{"Id": "ab" * 32, "Image": "sha256:" + "a" * 64}]))
        assert args[:2] == ("image", "inspect"), args
        # Die letzte Auskunft vor dem Befund; danach ist die Gesamtfrist um.
        clock.now += 100.0
        return ok(json.dumps([image_of("a", "0.6.1", smoke.PUBLISHED_IMAGE)]))

    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=True, stream=out)
    run = smoke.Run(
        image=CANDIDATE, compose=OVERVIEW, report=report, docker=docker, clock=clock, total_s=50.0
    )
    stage = report.stage(2, "Compose")
    name = "es läuft der Kandidat (Image-ID)"
    assert smoke.runs_image(run, stage, name, image_of("c", "0.6.1", CANDIDATE), "der Kandidat") is False
    (error,) = annotations(out.getvalue(), "error")
    assert decoded(error) == (
        "es läuft der Kandidat (Image-ID). Erwartet: Image-ID sha256:cccccccccccc (der Kandidat). Gekommen: "
        "sha256:aaaaaaaaaaaa (xbitwinsdkx/stowly:latest)\n"
        "(Die Diagnose entfällt: Die Gesamtfrist des Laufs ist überschritten.)"
    )


def test_a_stage_stops_without_deleting_when_something_appears_under_one_of_its_names(
    bench: Bench, overview: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Die Schutzprüfung läuft vor jeder Stufe neu. Legt zwischen den Stufen jemand anderes einen Container
    ``stowly`` an, bricht Stufe 5 ab, ohne ihn anzufassen."""
    # Kürzer warten, ob der Weg noch frei wird: Jede Probe fragt drei Ports, und unter Windows dauert das.
    monkeypatch.setattr(smoke, "PORT_FREE_S", 4.0)
    appeared: list[int] = []

    def docker(*args: str, **more: Any) -> Any:
        if not appeared and "=== Stufe 5" in run.out.getvalue():
            bench.stranger(SERVER)
            appeared.append(len(bench.calls))
        return bench(*args, **more)

    run = collecting(image=CANDIDATE, compose=overview, site=bench.site, docker=docker, clock=bench.clock)
    code, out = smoke.execute(run, [2, 5]), run.out.getvalue()
    assert code == 1, out
    (error,) = annotations(out, "error")
    assert decoded(error) == (
        "Stufe abgebrochen. Erwartet: die Stufe läuft durch. Gekommen: Schon vorhanden: Container stowly. Der "
        "Prüfstand fasst nur an, was er selbst angelegt hat, und hat nichts gelöscht."
    )
    (notice,) = annotations(out, "notice")
    assert "Stufe 2 (Compose): 28 von 28 Prüfungen bestanden" in notice
    assert "Stufe 5 (Dein Weg, mit echten Teilen): 0 von 1 Prüfungen bestanden" in notice
    # Der fremde Container steht noch: Seit es ihn gibt, hat der Lauf nur nachgesehen.
    assert list(bench.containers) == [SERVER] and bench.containers[SERVER]["Config"]["Image"] == "fremd:1"
    after = bench.calls[appeared[0] :]
    assert len(after) >= 4 and {call[:2] for call in after} == {
        ("ps", "--all"),
        ("volume", "ls"),
        ("network", "ls"),
        ("image", "ls"),
    }


def test_sigterm_ends_the_run_like_ctrl_c_and_cleans_up_first(
    bench: Bench, overview: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Der ganze Weg durch ``main``: Das Signal kommt, während der Container der Stufe 2 läuft. Der Lauf
    räumt auf und endet mit 130, wie nach Strg+C."""
    sent: list[tuple[str, ...]] = []

    def docker(*args: str, **more: Any) -> Any:
        done = bench(*args, **more)
        if not sent and args[0] == "compose" and "up" in args:
            # Ohne den Handler von main beendete das Signal den Testlauf selbst.
            assert signal.getsignal(signal.SIGTERM) is smoke._interrupted
            sent.append(args)
            signal.raise_signal(signal.SIGTERM)
        return done

    monkeypatch.setattr(
        smoke, "Program", lambda binary="docker": docker if binary == "docker" else NoProgram(binary)
    )
    monkeypatch.setattr(smoke, "Run", functools.partial(smoke.Run, site=bench.site, clock=bench.clock))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    before = signal.getsignal(signal.SIGTERM)
    # Hier schreibt der Prüfstand wirklich auf stdout: erst lesen, dann prüfen (siehe ``collecting``).
    code = smoke.main(["--image", CANDIDATE, "--local", "--stages", "2,5", "--compose", str(overview)])
    out = capsys.readouterr().out
    assert code == 130 and len(sent) == 1, out
    assert bench.containers == {} and bench.volumes == {}
    assert bench.networks == {"bridge", "host", "none"} and bench.tags() == {CANDIDATE}
    lines = out.splitlines()
    assert lines[-1] == "Abgebrochen; aufgeräumt ist, soweit die Zeit reichte."
    assert "Alles entfernt, was der Lauf angelegt hat." in lines and "=== Stufe 5" not in out
    # Bis dahin war keine Prüfung gescheitert; bestanden ist der Lauf trotzdem nicht.
    assert "  FEHLT  Stufe abgebrochen" in lines and "Nicht bestanden." in lines
    assert "         gekommen: Der Lauf wurde von außen beendet (Strg+C oder SIGTERM)." in lines
    assert (
        "Stufe 2 (Compose): 3 von 4 Prüfungen bestanden in 0 s; gescheitert: Stufe abgebrochen. Bestanden: "
        "docker compose ist da (2.38.2); Compose-Datei passt zum Prüfstand; Härtung: Compose nimmt die Zeilen "
        "an."
    ) in lines
    assert signal.getsignal(signal.SIGTERM) is before


def test_when_the_time_is_up_the_stage_ends_and_everything_is_removed(bench: Bench, overview: Path) -> None:
    bench.health_after = 10_000.0
    run = new_run(bench, overview, total_s=120.0)
    code, out = smoke.execute(run, [2, 5]), run.out.getvalue()
    assert code == 1, out
    errors = [decoded(error).split("\n")[0] for error in annotations(out, "error")]
    # Der Befund sagt, dass die Gesamtfrist das Warten beendet hat und nicht die Frist der Prüfung.
    assert errors[0] == (
        "healthy. Erwartet: healthy nach höchstens 180 s. Gekommen: starting nach 120 s, dann war die "
        "Gesamtfrist des Laufs um"
    )
    assert errors[1].startswith("Gesamtfrist. Erwartet: alle Stufen enden in 2 min 0 s. Gekommen: ")
    assert errors[2].startswith("Gesamtfrist.") and len(errors) == 3
    assert bench.containers == {} and bench.volumes == {} and bench.tags() == {CANDIDATE}


# --- Der Job in GitHub Actions -----------------------------------------------------------------------


# So viel Zeit bekommen im Job "image" Checkout, Buildx und der Bau des Images ohne Cache.
BUILD_S = 9 * 60


def workflow(name: str) -> dict[str, Any]:
    return parse_yaml((WORKFLOWS / name).read_text("utf-8"))


def test_the_workflow_builds_the_image_like_the_release_and_runs_both_stages() -> None:
    tests = workflow("tests.yml")
    assert tests["on"] == {"push": {"branches": ["main", "arbeit/**"]}, "workflow_call": None}
    assert list(tests["jobs"]) == ["test", "image"]
    job = tests["jobs"]["image"]
    # Nur bei einem Push auf einen Zweig, neben "test" und ohne auf ihn zu warten.
    assert job["if"] == "github.ref_type == 'branch'" and "needs" not in job
    assert (job["runs-on"], job["timeout-minutes"]) == ("ubuntu-24.04", 35)
    steps = job["steps"]
    assert [step.get("uses") for step in steps] == [
        "actions/checkout@v5",
        None,
        "docker/setup-buildx-action@v3",
        "docker/build-push-action@v6",
        None,
    ]
    assert steps[1]["id"] == "version" and 'echo "version=$version" >> "$GITHUB_OUTPUT"\n' in steps[1]["run"]
    version = re.search(r"sed -n '(s/.*/p)' (\S+)\)", steps[1]["run"])
    assert version is not None and (ROOT / version.group(2)).is_file()
    pattern = re.fullmatch(r"s/(\^.*\$)/\\1/p", version.group(1))
    assert pattern is not None
    found = re.search(
        pattern.group(1).replace(r"\(", "(").replace(r"\)", ")"),
        (ROOT / version.group(2)).read_text("utf-8"),
        re.MULTILINE,
    )
    assert found is not None and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", found.group(1))

    # Derselbe Bau wie im Release: dieselbe Aktion, dieselben Argumente und Labels; nur geladen statt
    # veröffentlicht.
    build = steps[3]["with"]
    release = next(
        step["with"]
        for step in workflow("release.yml")["jobs"]["image"]["steps"]
        if step.get("uses") == steps[3]["uses"]
    )
    assert release["push"] is True and "load" not in release
    assert build["load"] is True and "push" not in build
    assert {key: build[key] for key in ("context", "platforms", "cache-from", "cache-to")} == {
        key: release[key] for key in ("context", "platforms", "cache-from", "cache-to")
    }

    def names(block: str) -> list[str]:
        return [line.split("=", 1)[0] for line in block.splitlines()]

    assert (
        names(build["build-args"])
        == names(release["build-args"])
        == re.findall(r"^ARG (STOWLY_[A-Z_]+)", (ROOT / "Dockerfile").read_text("utf-8"), re.MULTILINE)
    )
    assert names(build["labels"]) == names(release["labels"])
    arguments = dict(line.split("=", 1) for line in build["build-args"].splitlines())
    assert arguments["STOWLY_BROTHER"] == "0"
    assert f"{arguments['STOWLY_IMAGE_REF'].removeprefix('docker.io/')}:latest" == smoke.PUBLISHED_IMAGE
    assert arguments["STOWLY_IMAGE_TAG"] == "${{ steps.version.outputs.version }}"
    assert arguments["STOWLY_UPDATE_REPO_DEFAULT"] == "${{ github.repository }}"
    assert f"{smoke.VERSION_LABEL}=${{{{ steps.version.outputs.version }}}}" in build["labels"].splitlines()

    # Der Prüfstand bekommt genau das geladene Image, beide Stufen und die Compose-Datei der Übersicht. Er
    # tritt an die Stelle der Shell (exec): Bricht GitHub den Schritt ab, gehen die Signale nur an diesen
    # einen Prozess.
    words = shlex.split(steps[4]["run"])
    assert words[:3] == ["exec", "python3", "scripts/image_smoke.py"] and (ROOT / words[2]).is_file()
    assert words[3:] == ["--image", build["tags"], "--stages", "2,5", "--compose", "docs/dockerhub.md"]
    assert ":" in build["tags"] and "/" not in build["tags"]
    stages = smoke.stage_numbers(words[6])
    assert stages == [2, 5] and (ROOT / words[8]) == OVERVIEW

    # Die Frist des Jobs deckt den schlechtesten Fall: alle Stufen bis zur Gesamtfrist des Skripts, danach je
    # Stufe das Aufräumen mit eigener Frist, davor Checkout, Buildx und der Bau ohne Cache. Sonst bräche
    # GitHub den Lauf ab, bevor der Hinweis mit dem Ergebnis geschrieben ist.
    worst = smoke.TOTAL_S + len(stages) * smoke.CLEANUP_S
    assert job["timeout-minutes"] * 60 >= worst + BUILD_S


LEVELS = {"none": 0, "read": 1, "write": 2}


def granted(document: dict[str, Any], job: dict[str, Any]) -> dict[str, str]:
    """Die Rechte eines Jobs: seine eigenen, sonst die der Datei."""
    return job.get("permissions") or document.get("permissions") or {}


def test_no_called_job_asks_for_more_rights_than_its_caller_grants() -> None:
    """Ein aufgerufener Workflow darf nicht mehr Rechte verlangen, als der aufrufende Job vergibt. GitHub
    prüft das vor dem Start für jeden Job der aufgerufenen Datei, auch für einen, den ``if`` überspringt:
    Verlangte der Image-Test hier mehr als ``contents: read``, ohne dass release.yml es dem Job ``test``
    gibt, startete kein Release mehr."""
    called = workflow("tests.yml")
    assert granted(called, called["jobs"]["image"]) == {"contents": "read"}
    callers = 0
    for file in sorted(WORKFLOWS.glob("*.yml")):
        document = parse_yaml(file.read_text("utf-8"))
        for name, job in document["jobs"].items():
            if job.get("uses") != "./.github/workflows/tests.yml":
                continue
            callers += 1
            allowed = granted(document, job)
            for nested, wanted in (
                (nested, granted(called, body)) for nested, body in called["jobs"].items()
            ):
                too_much = {
                    right: level
                    for right, level in wanted.items()
                    if LEVELS[level] > LEVELS[allowed.get(right, "none")]
                }
                assert not too_much, (
                    f"{file.name}, Job {name}: Der Job {nested} in tests.yml verlangt {too_much}, erlaubt "
                    f"ist {allowed}. So verweigert GitHub den Start des ganzen Laufs."
                )
    assert callers == 1, "release.yml ruft tests.yml auf"


def test_the_reader_for_the_workflows_reads_what_they_use() -> None:
    text = (
        "# Kommentar\n"
        "name: Probe # am Ende\n"
        "on:\n"
        "  push:\n"
        '    branches: [main, "arbeit/**"]\n'
        "  workflow_call:\n"
        "\n"
        "jobs:\n"
        "  eins:\n"
        "    if: github.ref_type == 'branch'\n"
        "    steps:\n"
        "      - uses: actions/checkout@v5\n"
        "\n"
        "      # zwischen den Schritten\n"
        "      - name: Zwei Zeilen\n"
        "        run: |\n"
        '          echo "::notice title=x::a: b"  # bleibt\n'
        "\n"
        "          exit 1\n"
        "        with:\n"
        '          text: "a: b # c"\n'
        "          zahl: 30\n"
        "          wahr: true\n"
        '      - "8010:8010" # Web-App\n'
        "      - no-new-privileges:true\n"
    )
    assert parse_yaml(text) == {
        "name": "Probe",
        "on": {"push": {"branches": ["main", "arbeit/**"]}, "workflow_call": None},
        "jobs": {
            "eins": {
                "if": "github.ref_type == 'branch'",
                "steps": [
                    {"uses": "actions/checkout@v5"},
                    {
                        "name": "Zwei Zeilen",
                        "run": 'echo "::notice title=x::a: b"  # bleibt\n\nexit 1\n',
                        "with": {"text": "a: b # c", "zahl": 30, "wahr": True},
                    },
                    "8010:8010",
                    "no-new-privileges:true",
                ],
            }
        },
    }
    for wrong in (
        "a:\n\tb: 1\n",
        "a:\n    b: 1\n  c: 2\n",
        "a: 1\na: 2\n",
        "a: &anker\n",
        "a:\n  - b\n  c\n",
    ):
        with pytest.raises(AssertionError):
            parse_yaml(wrong)
    # Alle Workflows des Repositorys bleiben in der Teilmenge.
    assert sorted(parse_yaml(file.read_text("utf-8"))["name"] for file in WORKFLOWS.glob("*.yml")) == [
        "Docker Hub",
        "Release",
        "Tests",
    ]
