"""Der Prüfstand für das gebaute Image (scripts/image_smoke.py; docs/plan-0.7.md, Abschnitt 5).

Ohne Docker. Geprüft wird, was sich hier prüfen lässt:

* die Bausteine für sich: die Compose-Datei (docker-compose.yml), die Härtungszeilen, Annotationen und
  Maske, die Argumente für den Container „wie aus DSM" (gegen die Fixture und die Klonregel des Updaters),
  die Schutzprüfung, das Warten mit einer nachgebildeten Uhr;
* was der Prüfstand vom Image, vom Server und vom Updater weiß, gegen ihre Quellen: das Dockerfile, die Regel
  für die Umgebung (``config.leftovers``), die Exit-Codes, den Befehl der App für den Updater, seine Zeiten;
* die Prüfungen von außen gegen den echten Server dieses Repositorys, mit echten Sockets für HTTP und
  HTTPS;
* alle sieben Stufen von Anfang bis Ende gegen ein nachgebildetes Docker (``Bench``): Statt eines Containers
  läuft der echte Server im selben Prozess, mit seiner Probe und seiner Regel für die Umgebung; was der
  Prüfstand im Container ausführen ließe, läuft mit dem echten Paket; der Updater aus dem Kandidaten ist der
  echte, das Update selbst folgt der echten Klonregel. Zu jeder Stufe der Weg, der gelingen muss, und
  Abwege, an denen sie Rot melden muss. So fällt hier auf, wenn der Prüfstand die Schnittstelle falsch
  anspricht, und nicht erst nach einer halben Stunde auf GitHub;
* die Jobs in .github/workflows/tests.yml und release.yml, die das Image bauen und starten, soweit das ohne
  YAML-Parser geht.

Kein Test ruft docker auf, und kein Test verlässt 127.0.0.1.
"""

import ast
import asyncio
import contextlib
import copy
import dataclasses
import errno
import functools
import hashlib
import http.server
import importlib.util
import io
import itertools
import json
import logging
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

import httpx2
import pytest

import stowly.__main__ as entry
from stowly import __version__, healthcheck, pi_bundle, serverconfig, updates
from stowly import config as stowly_config
from stowly import db as stowly_db
from stowly.api import system
from stowly.app import create_app
from stowly.config import Settings
from stowly.updater import clone, command
from stowly.updater import docker as updater_docker
from stowly.updater import run as updater_run

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "image_smoke.py"
COMPOSE_FILE = ROOT / "docker-compose.yml"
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
# Der Name, an dem in Stufe 7 der Start des Kandidaten scheitert.
COUNTER_NAME = smoke.COUNTER_ENV.split("=", 1)[0]
# Die echte Anfrage der Probe des Images; die Nachbildung leitet sie auf die Ports des Tests um.
REAL_STATUS_OF = healthcheck.status_of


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
        self._order = itertools.count()

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        """Stellt vor und führt aus, was bis dahin fällig wird, der Reihe nach; was eine Aufgabe dabei neu
        vormerkt, kommt in derselben Zeitspanne dran, wenn es fällig wird. Aufgaben warten selbst nie."""
        self.slept.append(seconds)
        end = self.now + seconds
        while self._due and self._due[0][0] <= end:
            due, _number, action = self._due.pop(0)
            self.now = max(self.now, due)
            action()
        self.now = max(self.now, end)

    def after(self, seconds: float, action: Callable[[], None]) -> None:
        self._due.append((self.now + seconds, next(self._order), action))
        self._due.sort(key=lambda item: item[:2])


# --- Der echte Server im selben Prozess ------------------------------------------------------------


def _unreachable(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ConnectError("Connection refused", request=request)


def _no_release(_request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(404, json={"message": "Not Found"})


def server_settings(base: Settings, data: Path, web: Path, site: Any, bundle: Path | None = None) -> Settings:
    """Der Server auf den Ports des Tests: HTTP und HTTPS, die Daten im Datenordner des Containers;
    ``bundle``: das Paket für den Pi aus dem Bau (sonst baut er es selbst).

    Ausgangspunkt sind die Einstellungen aller Server-Tests (``settings`` in conftest.py).
    """
    wanted: dict[str, Any] = {
        "data_dir": data,
        "web_dir": web,
        "host": "127.0.0.1",
        "port": site.http_port,
        "https_port": site.https_port,
        "log_level": "warning",
    }
    if bundle is not None:
        wanted["pi_bundle"] = bundle
    return dataclasses.replace(base, **wanted)


@dataclass
class Serving:
    listeners: entry.Listeners
    thread: threading.Thread

    def stop(self) -> None:
        self.listeners.stop(force=True)
        self.thread.join(timeout=30)
        assert not self.thread.is_alive(), "Der Server im Test ließ sich nicht beenden."


def serve(settings: Settings) -> Serving:
    """Startet den echten Server mit beiden Listenern in einem eigenen Thread, wie ``python -m stowly``.
    Home Assistant, Open Food Facts, Web-Push und die Anthropic-API sind für ihn nicht erreichbar, und GitHub
    kennt kein Release."""
    app = create_app(
        settings,
        off_transport=httpx2.MockTransport(_unreachable),
        push_transport=httpx2.MockTransport(_unreachable),
        ha_transport=httpx2.MockTransport(_unreachable),
        update_transport=httpx2.MockTransport(_no_release),
        ai_transport=httpx2.MockTransport(_unreachable),
    )
    listeners = entry.Listeners(app, settings)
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
#
# ``Bench`` bildet Docker nach, soweit der Prüfstand es anspricht. Was in einem Container des Kandidaten
# läuft, ist echt: ``python -m stowly`` ist ``main`` aus stowly/__main__.py mit der Umgebung des Containers
# und dem festen Ort des Images, auf Ordner des Tests gelegt; seine Probe ist stowly/healthcheck.py; der
# Updater aus dem Kandidaten ist ``Updater`` aus stowly/updater/run.py und fragt eine nachgebildete Engine
# API. Nachgebildet sind Docker selbst (Anlegen mit Dockers Mischung, Ports, Neustart-Regel, Health), die
# veröffentlichten Images 0.7.0, 0.6.1 und 0.5.1 (der Code dieses Repositorys unter ihrer Versionsnummer, mit
# ihren Migrationen) und das Update selbst: in Kurzform, aber mit der echten Klonregel und dem Code des
# Updaters für die Kopie der Datenbank.

# Die Umgebung des Basis-Images python:3.12-slim, wie sie im Container aus DSM steht (die ersten fünf).
BASE_ENTRIES = FIXTURE["Config"]["Env"][:5]
# So viele Migrationen kannten die veröffentlichten Versionen (git ls-tree vX.Y.Z server/stowly/migrations).
# Fest hier und nicht aus git gelesen: In der CI fehlen die Tags.
RELEASED_MIGRATIONS = {"0.5.1": 6, "0.6.1": 6, "0.7.0": 6, "0.7.1": 6}
# So verweigern sie den Start auf einer Datenbank mit höherer Schema-Version (``migrate`` in stowly/db.py, von
# v0.5.1 bis v0.7.1 gleich). ``create_app`` fängt den Fehler nicht: Python endet mit Exit-Code 1.
SCHEMA_REFUSED = (
    "RuntimeError: Die Datenbank hat Schema-Version {found}, dieser Server kennt nur {known}. Bitte einen "
    "neueren Server verwenden."
)
# So zeigt Docker „nie" für Start und Ende eines Containers.
NEVER = "0001-01-01T00:00:00Z"
# Das Label, das Docker Compose an jeden Container setzt, den es anlegt: der Name des Projekts.
COMPOSE_PROJECT_LABEL = "com.docker.compose.project"


def env_of(entries: Sequence[str] | None) -> dict[str, str]:
    """Einträge ``NAME=Wert`` als Abbildung; der erste Eintrag eines Namens gilt, wie bei Docker."""
    found: dict[str, str] = {}
    for item in entries or []:
        name, separator, value = item.partition("=")
        if separator:
            found.setdefault(name, value)
    return found


# Der Befehl der App für den Updater (stowly/updater/command.py), zerlegt wie von einer Shell.
SHELL_COMMAND = re.compile(r"img=\$\((.+?)\) && \{ (.+?); (.+?); \}")


def image_of(letter: str, version: str, *names: str) -> dict[str, Any]:
    """Ein veröffentlichtes Image von Stowly bis 0.6.1, wie ``docker image inspect`` es beschreibt: die
    Umgebung des Basis-Images und die 13 Werte, die das Image selbst setzte (mit seiner Version in
    ``STOWLY_IMAGE_TAG``), die Probe von 0.6.1. Jeder Bau stammt aus einem anderen Commit; das Label
    ``revision`` unterscheidet sie, auch bei gleicher Version."""
    config = copy.deepcopy(FIXTURE["Config"])
    own = [
        f"STOWLY_IMAGE_TAG={version}" if item.startswith("STOWLY_IMAGE_TAG=") else item
        for item in smoke.OLD_ENV
    ]
    return {
        "Id": "sha256:" + letter * 64,
        "RepoTags": list(names),
        "Created": f"2026-12-01T10:00:00.{letter * 3}Z",
        "Config": {
            "User": "stowly",
            "Env": [*BASE_ENTRIES, *own],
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


def released_image(letter: str, version: str, *names: str) -> dict[str, Any]:
    """Ein veröffentlichtes Image von Stowly ab 0.7.0, wie ``docker image inspect`` es beschreibt (das
    Dockerfile im Stand v0.7.0, die Labels des Release-Baus): keine eigene Umgebung, nur die des
    Basis-Images, die neue Probe mit den alten Zeiten, Befehl, Benutzer, Arbeitsordner, Ports und Volume wie
    bis 0.6.1. Fest hier und nicht aus dem Dockerfile gelesen: Das veröffentlichte Image ändert sich nicht
    mehr, das Dockerfile schon."""
    second = 1_000_000_000
    return {
        "Id": "sha256:" + letter * 64,
        "RepoTags": list(names),
        "Created": f"2026-12-01T10:00:00.{letter * 3}Z",
        "Config": {
            "User": "stowly",
            "Env": list(BASE_ENTRIES),
            "Cmd": ["python", "-m", "stowly"],
            "Entrypoint": None,
            "WorkingDir": "/app",
            "ExposedPorts": {"8010/tcp": {}, "8443/tcp": {}},
            "Volumes": {"/data": {}},
            "Healthcheck": {
                "Test": ["CMD", "python", "-m", "stowly.healthcheck"],
                "Interval": 30 * second,
                "Timeout": 5 * second,
                "StartPeriod": 20 * second,
                "Retries": 3,
            },
            "Labels": {
                **FIXTURE["Config"]["Labels"],
                smoke.VERSION_LABEL: version,
                REVISION_LABEL: letter * 40,
            },
        },
        "RootFS": {"Type": "layers", "Layers": [f"sha256:{letter * 63}{number}" for number in range(3)]},
    }


def docker_merge(user: Mapping[str, Any], image: Mapping[str, Any] | None) -> dict[str, Any]:
    """``Config`` eines neuen Containers, wie Docker sie beim Anlegen aus den Angaben und dem Image mischt
    (``merge`` in moby, daemon/commit.go): Was die Angaben leer lassen, kommt vom Image; die Umgebung gilt je
    Name, die Labels je Schlüssel, der Healthcheck je Feld; mit eigenem Entrypoint gilt der Befehl des Images
    nicht mehr."""
    merged = copy.deepcopy(dict(user))
    image = image or {}
    if not merged.get("User"):
        merged["User"] = image.get("User") or ""
    ports = dict(merged.get("ExposedPorts") or {})
    for port in image.get("ExposedPorts") or {}:
        ports.setdefault(port, {})
    merged["ExposedPorts"] = ports or None
    env = list(merged.get("Env") or [])
    named = {item.split("=", 1)[0] for item in env}
    env += [item for item in image.get("Env") or [] if item.split("=", 1)[0] not in named]
    merged["Env"] = env
    labels = dict(merged.get("Labels") or {})
    for key, value in (image.get("Labels") or {}).items():
        labels.setdefault(key, value)
    merged["Labels"] = labels
    if not merged.get("Entrypoint"):
        if not merged.get("Cmd"):
            merged["Cmd"] = copy.deepcopy(image.get("Cmd"))
        if merged.get("Entrypoint") is None:
            merged["Entrypoint"] = copy.deepcopy(image.get("Entrypoint"))
    probe = image.get("Healthcheck")
    if probe is not None:
        mine = merged.get("Healthcheck")
        if mine is None:
            merged["Healthcheck"] = copy.deepcopy(probe)
        else:
            mine = dict(mine)
            if not mine.get("Test"):
                mine["Test"] = list(probe.get("Test") or [])
            for key in ("Interval", "Timeout", "StartPeriod", "StartInterval", "Retries"):
                if not mine.get(key) and probe.get(key):
                    mine[key] = probe[key]
            merged["Healthcheck"] = mine
    if not merged.get("WorkingDir"):
        merged["WorkingDir"] = image.get("WorkingDir") or ""
    volumes = {**(merged.get("Volumes") or {}), **(image.get("Volumes") or {})}
    merged["Volumes"] = volumes or None
    if not merged.get("StopSignal") and image.get("StopSignal"):
        merged["StopSignal"] = image["StopSignal"]
    return merged


# --- Das Dockerfile, gelesen wie von docker build ---------------------------------------------------

_DURATION = re.compile(r"([0-9]+(?:\.[0-9]+)?)(ns|us|ms|s|m|h)")
_NANOSECONDS = {"ns": 1, "us": 1_000, "ms": 1_000_000, "s": 10**9, "m": 60 * 10**9, "h": 3600 * 10**9}
_HEALTH_FLAGS = {
    "--interval": "Interval",
    "--timeout": "Timeout",
    "--start-period": "StartPeriod",
    "--start-interval": "StartInterval",
    "--retries": "Retries",
}


def duration_ns(text: str) -> int:
    """Eine Dauer, wie Docker sie liest (wie in Go: ``30s``, ``1m30s``, ``500ms``), in Nanosekunden."""
    parts = _DURATION.findall(text)
    assert parts and "".join(number + unit for number, unit in parts) == text, f"keine Dauer: {text!r}"
    return round(sum(float(number) * _NANOSECONDS[unit] for number, unit in parts))


def _json_list(text: str) -> list[str] | None:
    """Die JSON-Form einer Anweisung (``["python", "-m", "stowly"]``); ``None`` für die Shell-Form."""
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    return parsed if isinstance(parsed, list) and all(isinstance(part, str) for part in parsed) else None


def _pairs(text: str) -> dict[str, str]:
    """``ENV`` und ``LABEL``: ``a=b c="d e"``; die alte Form ``ENV a b c`` setzt einen Namen."""
    words = shlex.split(text)
    if words and "=" not in words[0]:
        return {words[0]: text.split(None, 1)[1] if len(words) > 1 else ""}
    return dict(word.split("=", 1) for word in words)


def _probe_of(rest: str) -> dict[str, Any]:
    """``HEALTHCHECK [Optionen] CMD …`` oder ``HEALTHCHECK NONE``, wie Docker es unter ``Healthcheck``
    führt."""
    found: dict[str, Any] = {}
    while rest.startswith("--"):
        flag, _, rest = rest.partition(" ")
        name, _, value = flag.partition("=")
        assert name in _HEALTH_FLAGS, f"HEALTHCHECK {flag}"
        key = _HEALTH_FLAGS[name]
        found[key] = int(value) if key == "Retries" else duration_ns(value)
        rest = rest.lstrip()
    kind, _, command_text = rest.partition(" ")
    if kind.upper() == "NONE":
        return {"Test": ["NONE"]}
    assert kind.upper() == "CMD", f"HEALTHCHECK {kind}"
    form = _json_list(command_text.strip())
    return {"Test": ["CMD", *form] if form is not None else ["CMD-SHELL", command_text.strip()], **found}


def dockerfile_config(text: str, base_env: Sequence[str] = BASE_ENTRIES) -> dict[str, Any]:
    """``Config`` des Images, das ``docker build`` aus diesem Dockerfile machte: die letzte Stufe, auf dem
    Basis-Image python:3.12-slim (``base_env``, Befehl ``python3``).

    Gelesen werden ENV, LABEL, USER, WORKDIR, EXPOSE, VOLUME, HEALTHCHECK, CMD und ENTRYPOINT; ARG, RUN, COPY
    und ADD ändern ``Config`` nicht. Jede andere Anweisung ist ein Fehler: Dann muss dieser Leser mitwachsen.
    """
    lines: list[str] = []
    pending = ""
    for raw in text.replace("\r\n", "\n").split("\n"):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.endswith("\\"):
            pending += stripped[:-1].rstrip() + " "
            continue
        lines.append(pending + stripped)
        pending = ""
    assert not pending, "Das Dockerfile endet mitten in einer Anweisung."
    starts = [index for index, line in enumerate(lines) if line.split(None, 1)[0].upper() == "FROM"]
    assert starts, "Das Dockerfile hat keine Zeile FROM."
    config: dict[str, Any] = {
        "User": "",
        "Env": list(base_env),
        "Cmd": ["python3"],
        "Entrypoint": None,
        "WorkingDir": "",
        "ExposedPorts": None,
        "Volumes": None,
        "Healthcheck": None,
        "Labels": None,
    }
    own_cmd = False
    for line in lines[starts[-1] + 1 :]:
        instruction, _, rest = line.partition(" ")
        instruction, rest = instruction.upper(), rest.strip()
        if instruction in ("ARG", "RUN", "COPY", "ADD"):
            continue
        if instruction == "ENV":
            env = env_of(config["Env"])
            env.update(_pairs(rest))
            config["Env"] = [f"{name}={value}" for name, value in env.items()]
        elif instruction == "LABEL":
            config["Labels"] = {**(config["Labels"] or {}), **_pairs(rest)}
        elif instruction == "USER":
            config["User"] = rest
        elif instruction == "WORKDIR":
            config["WorkingDir"] = (
                rest if rest.startswith("/") else f"{config['WorkingDir'].rstrip('/')}/{rest}"
            )
        elif instruction == "EXPOSE":
            ports = {port if "/" in port else f"{port}/tcp": {} for port in rest.split()}
            config["ExposedPorts"] = {**(config["ExposedPorts"] or {}), **ports}
        elif instruction == "VOLUME":
            paths = _json_list(rest)
            config["Volumes"] = {**(config["Volumes"] or {}), **{path: {} for path in paths or rest.split()}}
        elif instruction == "HEALTHCHECK":
            config["Healthcheck"] = _probe_of(rest)
        elif instruction in ("CMD", "ENTRYPOINT"):
            form = _json_list(rest)
            value = form if form is not None else ["/bin/sh", "-c", rest]
            if instruction == "CMD":
                config["Cmd"], own_cmd = value, True
            else:
                # Ein eigener Entrypoint verwirft den geerbten Befehl.
                config["Entrypoint"] = value
                config["Cmd"] = config["Cmd"] if own_cmd else None
        else:
            raise AssertionError(f"Diese Anweisung kennt der Leser des Dockerfiles nicht: {instruction}")
    return config


def candidate_image() -> dict[str, Any]:
    """Der Kandidat, wie ``docker image inspect`` ihn nach dem Bau im Job "image" beschreibt: ``Config`` aus
    dem Dockerfile dieses Repositorys, dazu die Labels, die der Bau setzt (die Version aus dem Code)."""
    config = dockerfile_config((ROOT / "Dockerfile").read_text("utf-8"))
    config["Labels"] = {
        **(config["Labels"] or {}),
        **FIXTURE["Config"]["Labels"],
        smoke.VERSION_LABEL: __version__,
        REVISION_LABEL: "c" * 40,
    }
    return {
        "Id": "sha256:" + "c" * 64,
        "RepoTags": [CANDIDATE],
        "Created": "2026-12-01T10:00:00.cccZ",
        "Config": config,
        "RootFS": {"Type": "layers", "Layers": [f"sha256:{'c' * 63}{number}" for number in range(3)]},
    }


@functools.cache
def built_bundle() -> bytes:
    """Das Paket für den Raspberry Pi, wie der Bau es nach /app/pi-bundle.tar.gz legt."""
    return pi_bundle.build(ROOT)


# --- Teile der Nachbildung -------------------------------------------------------------------------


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


class BenchTransport:
    """Die Engine API für den echten ``Updater``, auf die Nachbildung umgelegt: die Version, die Liste der
    Container und ``inspect`` eines Containers. Mehr fragt ein Durchgang ohne Anforderung nicht; jede andere
    Anfrage ist ein Fehler im Test."""

    def __init__(self, bench: "Bench") -> None:
        self.bench = bench

    def __call__(self, method: str, path: str, body: bytes | None, timeout: float) -> Any:
        assert method == "GET" and body is None, f"unerwartet: {method} {path}"
        if path == "/version":
            return self._json({"Version": "28.0.4", "ApiVersion": "1.48", "MinAPIVersion": "1.24"})
        prefix = f"/v{updater_docker.MAX_API[0]}.{updater_docker.MAX_API[1]}"
        assert path.startswith(f"{prefix}/"), f"unerwartet: {method} {path}"
        rest = path[len(prefix) :]
        if rest == "/containers/json?all=1":
            return self._json([self.bench.summary(found) for found in self.bench.containers.values()])
        match = re.fullmatch(r"/containers/([^/?]+)/json", rest)
        assert match is not None, f"unerwartet: {method} {path}"
        found = self.bench.container_named(urllib.parse.unquote(match.group(1)))
        if found is None:
            return updater_docker.Reply(404, b'{"message": "No such container"}')
        return self._json(self.bench.described(found))

    @staticmethod
    def _json(value: Any) -> Any:
        return updater_docker.Reply(200, json.dumps(value).encode())


class BenchClock(updater_run.Clock):
    """Die Uhr des Updaters im Test: die Zeit der Nachbildung. Warten darf er hier nicht."""

    def __init__(self, bench: "Bench") -> None:
        self.bench = bench

    def now(self) -> datetime:
        return self.bench.wall()

    def monotonic(self) -> float:
        return self.bench.clock.now

    def sleep(self, seconds: float) -> None:
        raise AssertionError(f"Der Updater im Test wollte {seconds} s warten.")


class _Lines(logging.Handler):
    """Was der Updater ins Log schreibt, als Zeilen im Log seines Containers."""

    def __init__(self, lines: list[str]) -> None:
        super().__init__(logging.INFO)
        self.lines = lines

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(f"{record.levelname}: {record.getMessage()}")


# --- Die Nachbildung --------------------------------------------------------------------------------


class Bench:
    """Docker im Speicher für den Prüfstand: versteht die Aufrufe von scripts/image_smoke.py, sonst keine.

    * Ein Container aus dem Kandidaten (und aus einem Image, das von ihm abgeleitet ist) startet ``main`` aus
      stowly/__main__.py mit seiner Umgebung, seinen Argumenten und seinen Ordnern (``_start_current``).
      Endet ``main``, endet der Container mit dessen Exit-Code; die Neustart-Regel gilt. Lauscht der Server an
      allen Adressen auf 8010 und ist der Port veröffentlicht, antwortet der echte Server auf den Ports des
      Tests. Die Probe des Images ist die echte (``healthcheck.main``), die Probe von 0.6.1 ist nachgebildet.
    * Die veröffentlichten Images 0.7.0, 0.6.1 und 0.5.1 sind der Code dieses Repositorys unter ihrer
      Version. 0.6.1 und 0.5.1 lauschen, wo ``STOWLY_HOST`` und ``STOWLY_PORT`` es sagen; ab 0.7.0 kommen
      Adresse und Ports aus dem Code, und ein Name der Abbruch-Liste endet mit Exit-Code 2 (die Regel des
      aktuellen Codes, ``config.leftovers``, heute gleich der von v0.7.0). Jedes kennt nur seine Migrationen
      (``RELEASED_MIGRATIONS``) und verweigert den Start auf einer neueren Datenbank mit Exit-Code 1.
    * ``docker exec … python -c`` läuft im Prozess, mit dem echten Paket (``in_process``). Der Wegwerf-Container
      des Wegs zurück (``docker run --rm … python -I -c``) führt sein Programm wirklich aus, mit dem Python
      dieses Tests auf dem Datenordner (``_put_back``).
    * Der Updater-Container entsteht nur mit dem Befehl der App. Aus dem Kandidaten schreibt der echte
      ``Updater`` sein Lebenszeichen, aus 0.5.1 die Nachbildung. Eine Anforderung führt ``_update`` aus; die
      Kopie der Datenbank legt es mit dem Code des Updaters an und spielt sie beim Rückweg zurück.
    * ``shell`` führt den Befehl der App aus, wie ``sh -c`` und ``bash -c`` es täten.
    * Die Registry ist ein kleiner HTTP-Server; ``push`` merkt sich nur, was unter welchem Namen dort liegt.

    Zum Einstellen: ``compose_pulls`` (Compose nimmt, was auf Docker Hub liegt, statt des lokalen Images),
    ``update_outcome`` und ``update_outcomes`` (wie Updates ausgehen, siehe ``_update``), ``update_after``
    (so lange nach der Anforderung beginnt es), ``health_after``, ``probe_seconds`` (so lange dauert die Probe
    mit ``docker exec``), ``leak`` (Werte, die in Logs auftauchen, als plauderte der Server sie aus),
    ``log_lines`` (weitere Zeilen im Log einer neuen Version, die nicht startet), ``net_errors`` (so oft
    scheitert das Laden eines Images zuerst am Netz), ``registry_status`` (was die Registry des Laufs
    antwortet) und ``docker_path_missing`` (in der Shell gibt es /usr/local/bin/docker nicht).
    """

    FLAGS = (
        "--detach",
        "-d",
        "--tty",
        "-t",
        "--interactive",
        "-i",
        "--rm",
        "--read-only",
        "--no-healthcheck",
    )
    VALUED = (
        *("--name", "--network", "--publish", "-p", "--env", "-e", "--volume", "-v", "--hostname"),
        *("--restart", "--cpu-shares", "--user", "-u", "--entrypoint", "--tmpfs", "--volumes-from"),
        *(
            "--health-cmd",
            "--health-interval",
            "--health-timeout",
            "--health-start-period",
            "--health-retries",
        ),
    )
    ALIASES = {
        "-d": "--detach",
        "-t": "--tty",
        "-i": "--interactive",
        "-p": "--publish",
        "-e": "--env",
        "-v": "--volume",
        "-u": "--user",
    }
    UPDATER_CMD = ["python", "-m", "stowly.updater"]
    REGISTRY_ID = "sha256:" + "e" * 64

    def __init__(
        self,
        tmp: Path,
        site: Any,
        clock: FakeClock,
        web: Path,
        settings: Settings,
        patch: pytest.MonkeyPatch,
    ) -> None:
        self.tmp, self.site, self.clock, self.web, self.settings, self.patch = (
            tmp,
            site,
            clock,
            web,
            settings,
            patch,
        )
        self.home = tmp / "bench"
        self.home.mkdir()
        self.bundle = self.home / "pi-bundle.tar.gz"
        self.bundle.write_bytes(built_bundle())
        candidate = candidate_image()
        self.images: dict[str, dict[str, Any]] = {candidate["Id"]: candidate}
        # Images mit dem Code dieses Repositorys: der Kandidat und was von ihm abgeleitet ist.
        self.current = {candidate["Id"]}
        self.remote: dict[str, dict[str, Any]] = {
            f"{smoke.RELEASED}:0.7.0": released_image("7", "0.7.0"),
            f"{smoke.RELEASED}:0.6.1": image_of("6", "0.6.1"),
            f"{smoke.RELEASED}:0.5.1": image_of("5", "0.5.1"),
            smoke.PUBLISHED_IMAGE: image_of("a", "0.6.1"),
            smoke.REGISTRY_IMAGE: {"Id": self.REGISTRY_ID, "RepoTags": [], "Config": {"Env": []}},
        }
        self.released = {
            image["Id"]: image["Config"]["Labels"][smoke.VERSION_LABEL]
            for image in self.remote.values()
            if smoke.VERSION_LABEL in (image["Config"].get("Labels") or {})
        }
        # Was gerade in der Registry des Laufs liegt, und alles, was je hineinkam.
        self.registry: dict[str, str] = {}
        self.pushed: list[tuple[str, str]] = []
        self.containers: dict[str, dict[str, Any]] = {}
        self.volumes: dict[str, Path] = {}
        self.networks = {"bridge", "host", "none"}
        self.calls: list[tuple[str, ...]] = []
        self.shells: list[tuple[str, str]] = []
        self.requests: list[dict[str, str]] = []
        self.health_after = 6.0
        self.update_after = 10.0
        self.update_outcome = "done"
        self.update_outcomes: list[str] = []
        self.probe_seconds = 0.4
        self.compose_pulls = False
        self.leak: Callable[[], tuple[str, ...]] = tuple
        self.log_lines: list[str] = []
        self.net_errors: dict[str, int] = {}
        self.registry_status = 200
        self.docker_path_missing = False
        self._serving: dict[str, Serving] = {}
        self._registry: http.server.ThreadingHTTPServer | None = None
        self._ports: dict[int, str] = {}
        self._count = 0
        self._wall = datetime.now(UTC).replace(microsecond=0)
        self._since = clock.now

    def __call__(self, *args: str, timeout_s: float = 60.0, merge: bool = False) -> Any:
        self.calls.append(args)
        handler = getattr(self, f"do_{args[0]}", None)
        assert handler is not None, f"Die Nachbildung kennt diesen Aufruf nicht: docker {' '.join(args)}"
        done = handler(*args[1:])
        return smoke.Done(done.code, done.out + done.err) if merge else done

    def close(self) -> None:
        for container_id in list(self._serving):
            self._serving.pop(container_id).stop()
        self._stop_registry()

    # ------------------------------------------------------------------ Was es gibt

    def wall(self) -> datetime:
        """Die Uhrzeit in der Nachbildung: Sie läuft mit der Uhr des Prüfstands."""
        return self._wall + timedelta(seconds=self.clock.now - self._since)

    def _stamp(self) -> str:
        """Ein Zeitpunkt, wie Docker ihn schreibt (Nanosekunden, UTC)."""
        return self.wall().strftime("%Y-%m-%dT%H:%M:%S.%f") + "000Z"

    def called(self, *start: str) -> list[tuple[str, ...]]:
        return [call for call in self.calls if call[: len(start)] == start]

    def tags(self) -> set[str]:
        return {tag for image in self.images.values() for tag in image["RepoTags"]}

    def image_named(self, reference: str) -> dict[str, Any] | None:
        """Ein Image nach seiner ID oder einem seiner Namen."""
        if reference in self.images:
            return self.images[reference]
        listed = smoke.familiar(reference)
        return next((image for image in self.images.values() if listed in image["RepoTags"]), None)

    def container_named(self, reference: str) -> dict[str, Any] | None:
        """Ein Container nach seinem Namen oder seiner ganzen ID."""
        if reference in self.containers:
            return self.containers[reference]
        return next((found for found in self.containers.values() if found["Id"] == reference), None)

    def _name_image(self, image: dict[str, Any], reference: str) -> None:
        """Gibt dem Image diesen Namen; ein anderes Image verliert ihn, wie bei ``docker tag``."""
        listed = smoke.familiar(reference)
        for other in self.images.values():
            if listed in other["RepoTags"]:
                other["RepoTags"].remove(listed)
        image["RepoTags"].append(listed)

    def summary(self, container: Mapping[str, Any]) -> dict[str, Any]:
        """Ein Eintrag der Liste ``GET /containers/json``."""
        return {
            "Id": container["Id"],
            "Names": [container["Name"]],
            "Image": container["Config"].get("Image"),
            "ImageID": container["Image"],
            "State": container["State"]["Status"],
            "Labels": copy.deepcopy(container["Config"].get("Labels") or {}),
            "Mounts": copy.deepcopy(container["Mounts"]),
        }

    def described(self, container: Mapping[str, Any]) -> dict[str, Any]:
        """``inspect`` eines Containers, mit dem Stand der Probe in diesem Augenblick."""
        shown = {key: copy.deepcopy(value) for key, value in container.items() if not key.startswith("_")}
        health = self._health(container)
        if health is not None:
            shown["State"]["Health"] = health
        return shown

    def stranger(self, name: str) -> None:
        """Ein Container, den jemand anderes angelegt hat: Der Prüfstand darf ihn nie anfassen."""
        self._count += 1
        record = self._record(
            hashlib.sha256(f"fremd {self._count}".encode()).hexdigest(),
            name,
            "sha256:" + "f" * 64,
            {"Image": "fremd:1", "Env": [], "Labels": {}},
            {},
        )
        record["State"].update(Status="running", Running=True, StartedAt=self._stamp())
        self.containers[name] = record

    # ------------------------------------------------------------------ Listen und Beschreibungen

    def do_version(self, *_args: str) -> Any:
        return ok(
            json.dumps(
                {"Client": {"Version": "28.0.4"}, "Server": {"Version": "28.0.4", "ApiVersion": "1.48"}}
            )
        )

    def do_info(self, *_args: str) -> Any:
        return ok("overlay2\n")

    def do_ps(self, *args: str) -> Any:
        if args == ("--format", "{{.Names}} {{.Ports}}"):
            # Wer einen Port hält: nur gefragt, wenn einer nicht frei ist.
            return ok("".join(f"{name} \n" for name in self.containers))
        assert args == ("--all", "--format", "{{.Names}}"), args
        return ok("".join(f"{name}\n" for name in self.containers))

    def do_volume(self, action: str, *args: str) -> Any:
        if action == "ls":
            return ok("".join(f"{name}\n" for name in self.volumes))
        assert action == "rm"
        name = args[0]
        if name not in self.volumes:
            return no(f"Error response from daemon: get {name}: no such volume")
        users = [
            found["Id"]
            for found in self.containers.values()
            if any(mount.get("Name") == name for mount in found["Mounts"])
        ]
        if users:
            return no(f"Error response from daemon: remove {name}: volume is in use - [{', '.join(users)}]")
        shutil.rmtree(self.volumes.pop(name), ignore_errors=True)
        return ok(f"{name}\n")

    def do_network(self, action: str, *args: str) -> Any:
        if action == "ls":
            return ok("".join(f"{name}\n" for name in sorted(self.networks)))
        assert action == "rm"
        if args[0] not in self.networks:
            return no(f"Error response from daemon: network {args[0]} not found")
        self.networks.discard(args[0])
        return ok(f"{args[0]}\n")

    def do_image(self, action: str, *args: str) -> Any:
        if action == "ls":
            return ok("".join(f"{tag}\n" for tag in sorted(self.tags())))
        if action == "rm" and args[0] == "--force":
            image = self.images.pop(args[1], None)
            if image is None:
                return no(f"Error response from daemon: No such image: {args[1]}")
            self.current.discard(args[1])
            return ok("".join(f"Untagged: {tag}\n" for tag in image["RepoTags"]) + f"Deleted: {args[1]}\n")
        image = self.image_named(args[0])
        if image is None:
            return no(f"Error response from daemon: No such image: {args[0]}")
        if action == "inspect":
            return ok(json.dumps([image]))
        assert action == "rm"
        listed = smoke.familiar(args[0])
        if listed not in image["RepoTags"]:
            return no(f"Error response from daemon: conflict: unable to delete {args[0]} (must be forced)", 1)
        image["RepoTags"].remove(listed)
        if not image["RepoTags"]:
            # Der letzte Name: Docker löscht das Image mit. Dem Prüfstand darf das nie passieren.
            del self.images[image["Id"]]
        return ok(f"Untagged: {args[0]}\n")

    def do_container(self, action: str, reference: str) -> Any:
        assert action == "inspect"
        container = self.container_named(reference)
        if container is None:
            return no(f"Error response from daemon: No such container: {reference}")
        return ok(json.dumps([self.described(container)]))

    def do_inspect(self, *args: str) -> Any:
        """``docker inspect --format '{{.Image}}' <ID>``: der Anfang des Befehls der App für den Updater."""
        assert args[:2] == ("--format", "{{.Image}}") and len(args) == 3, args
        container = self.container_named(args[2])
        if container is None:
            return no(f"Error: No such object: {args[2]}")
        return ok(f"{container['Image']}\n")

    def do_logs(self, *args: str) -> Any:
        assert args[0] == "--tail", args
        container = self.container_named(args[-1])
        if container is None:
            return no(f"Error response from daemon: No such container: {args[-1]}")
        noise, tricks = self._chatter(args[-1])
        lines = [*noise, *container["_log"], *tricks]
        return ok("".join(f"{line}\n" for line in lines[-int(args[1]) :]))

    def _chatter(self, name: str) -> tuple[list[str], list[str]]:
        """Was in jedem Log steht: vor den Zeilen des Containers solche mit Farben, dahinter Zeilen, die
        GitHub als Befehl läse, und was ``leak`` ausplaudert. So stehen beide Arten in jedem Ende eines Logs,
        das der Prüfstand zeigt, und davor, was der Container selbst zuletzt sagte."""
        noise = [f"\x1b[32mINFO\x1b[0m:     Zeile {number} von {name}" for number in range(1, 30)]
        tricks = ["::error::so sähe ein Befehl im Log aus", "##[group]und so einer"]
        return noise, [*tricks, *(f"geplaudert: {value}" for value in self.leak())]

    # ------------------------------------------------------------------ Images bewegen

    def do_tag(self, source: str, target: str) -> Any:
        image = self.image_named(source)
        if image is None:
            return no(f"Error response from daemon: No such image: {source}")
        self._name_image(image, target)
        return ok()

    def do_pull(self, reference: str) -> Any:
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

    def do_push(self, reference: str) -> Any:
        image = self.image_named(reference)
        if image is None:
            return no(f"An image does not exist locally with the tag: {reference}")
        if self._registry is None or not reference.startswith(f"{self.site.registry}/"):
            return no(f'Get "http://{reference.split("/")[0]}/v2/": connection refused')
        self.registry[reference] = image["Id"]
        self.pushed.append((reference, image["Id"]))
        return ok(f"{reference}: digest: sha256:{'f' * 64} size: 1234\n")

    def do_commit(self, *args: str) -> Any:
        """``docker commit --change 'CMD […]' <Container> <Name>``: ein Image aus dem Container, mit dem
        anderen Befehl."""
        rest, changes = list(args), []
        while rest[:1] == ["--change"]:
            changes.append(rest[1])
            rest = rest[2:]
        name, reference = rest
        container = self.container_named(name)
        if container is None:
            return no(f"Error response from daemon: No such container: {name}")
        config = copy.deepcopy(container["Config"])
        for change in changes:
            instruction, _, value = change.partition(" ")
            form = _json_list(value)
            assert instruction == "CMD" and form is not None, change
            config["Cmd"] = form
        self._count += 1
        image_id = "sha256:" + hashlib.sha256(f"image {self._count}".encode()).hexdigest()
        base = self.images[container["Image"]]
        self.images[image_id] = {
            "Id": image_id,
            "RepoTags": [],
            "Created": self._stamp(),
            "Config": config,
            "RootFS": {"Type": "layers", "Layers": [*base["RootFS"]["Layers"], f"sha256:{image_id[-64:]}"]},
        }
        self._name_image(self.images[image_id], reference)
        if base["Id"] in self.current:
            self.current.add(image_id)
        return ok(f"{image_id}\n")

    # ------------------------------------------------------------------ Container anlegen und starten

    def _options(self, args: Sequence[str]) -> tuple[dict[str, list[str]], list[str]]:
        """Die Optionen eines Aufrufs wie ``docker run`` bis zum Image, und der Rest (Image und Befehl)."""
        options: dict[str, list[str]] = {}
        rest = list(args)
        while rest and rest[0].startswith("-"):
            flag = rest.pop(0)
            name = self.ALIASES.get(flag, flag)
            if flag in self.FLAGS:
                options.setdefault(name, []).append("")
            else:
                assert flag in self.VALUED, f"Die Nachbildung kennt diese Option nicht: {flag}"
                options.setdefault(name, []).append(rest.pop(0))
        return options, rest

    @staticmethod
    def _port_spec(spec: str) -> tuple[str, str, str]:
        """``[adresse:]außen:innen`` als (Adresse, Port außen, Port innen mit Protokoll)."""
        parts = spec.split(":")
        assert len(parts) in (2, 3), spec
        inner = parts[-1] if "/" in parts[-1] else f"{parts[-1]}/tcp"
        return (parts[0] if len(parts) == 3 else ""), parts[-2], inner

    @staticmethod
    def _volume_spec(spec: str) -> tuple[str, str, str]:
        """``quelle:ziel[:modus]``. Die Quelle darf selbst einen Doppelpunkt enthalten: das Laufwerk eines
        Ordners unter Windows, wo die Tests auch laufen."""
        head, _, last = spec.rpartition(":")
        if last in ("ro", "rw") and head.rpartition(":")[2].startswith("/"):
            source, _, target = head.rpartition(":")
            return source, target, last
        return head, last, "rw"

    def _user_config(self, options: Mapping[str, list[str]], program: Sequence[str]) -> dict[str, Any]:
        """Was ``docker run`` für ``Config`` angibt; den Rest ergänzt Docker aus dem Image (``docker_merge``)."""
        health: dict[str, Any] = {}
        if "--no-healthcheck" in options:
            health["Test"] = ["NONE"]
        if "--health-cmd" in options:
            health["Test"] = ["CMD-SHELL", options["--health-cmd"][0]]
        for flag, key in (
            ("--health-interval", "Interval"),
            ("--health-timeout", "Timeout"),
            ("--health-start-period", "StartPeriod"),
        ):
            if flag in options:
                health[key] = duration_ns(options[flag][0])
        if "--health-retries" in options:
            health["Retries"] = int(options["--health-retries"][0])
        ports = {self._port_spec(spec)[2]: {} for spec in options.get("--publish") or []}
        return {
            "Hostname": (options.get("--hostname") or [""])[0],
            "Tty": "--tty" in options,
            "OpenStdin": "--interactive" in options,
            "Env": list(options.get("--env") or []),
            "Cmd": list(program) or None,
            "Entrypoint": [options["--entrypoint"][0]] if "--entrypoint" in options else None,
            "User": (options.get("--user") or [""])[0],
            "ExposedPorts": ports or None,
            "Healthcheck": health or None,
            "Labels": {},
        }

    def _host_config(self, options: Mapping[str, list[str]]) -> dict[str, Any]:
        bindings: dict[str, list[dict[str, str]]] = {}
        for spec in options.get("--publish") or []:
            address, port, inner = self._port_spec(spec)
            bindings.setdefault(inner, []).append({"HostIp": address, "HostPort": port})
        return {
            "Binds": list(options.get("--volume") or []) or None,
            "NetworkMode": (options.get("--network") or ["bridge"])[0],
            "RestartPolicy": {"Name": (options.get("--restart") or ["no"])[0], "MaximumRetryCount": 0},
            "CpuShares": int((options.get("--cpu-shares") or ["0"])[0]),
            "PortBindings": bindings or None,
            "LogConfig": {"Type": "json-file", "Config": {}},
            "AutoRemove": "--rm" in options,
            "ReadonlyRootfs": "--read-only" in options,
            "Tmpfs": {path: "" for path in options.get("--tmpfs") or []} or None,
            "VolumesFrom": list(options.get("--volumes-from") or []) or None,
        }

    def _record(
        self, container_id: str, name: str, image_id: str, config: dict[str, Any], host: dict[str, Any]
    ) -> dict[str, Any]:
        """Ein Container, wie ``inspect`` ihn zeigt; was mit ``_`` beginnt, weiß nur die Nachbildung."""
        return {
            "Id": container_id,
            "Created": self._stamp(),
            "Name": f"/{name}",
            "Image": image_id,
            "RestartCount": 0,
            "State": {
                "Status": "created",
                "Running": False,
                "Restarting": False,
                "ExitCode": 0,
                "StartedAt": NEVER,
                "FinishedAt": NEVER,
            },
            "Config": config,
            "HostConfig": host,
            "Mounts": [],
            "_log": [],
            "_listen": None,
            "_address": None,
            "_started": self.clock.now,
            "_anonymous": [],
            "_data": None,
            "_web": None,
            "_updater": None,
        }

    def _mount(self, source: str, target: str, mode: str) -> dict[str, Any]:
        if source.startswith("/") or Path(source).is_absolute():
            return {"Type": "bind", "Source": source, "Destination": target, "Mode": mode, "RW": mode != "ro"}
        if source not in self.volumes:
            self.volumes[source] = Path(tempfile.mkdtemp(dir=self.tmp, prefix="volume-"))
        return {
            "Type": "volume",
            "Name": source,
            "Source": f"/var/lib/docker/volumes/{source}/_data",
            "Destination": target,
            "Driver": "local",
            "Mode": "z",
            "RW": mode != "ro",
        }

    def _folder(self, mounts: Sequence[Mapping[str, Any]], destination: str) -> Path | None:
        """Der Ordner dieses Rechners, der im Container unter ``destination`` liegt."""
        for mount in mounts:
            if mount["Destination"] == destination:
                return Path(mount["Source"]) if mount["Type"] == "bind" else self.volumes[mount["Name"]]
        return None

    def _create(
        self,
        name: str,
        image: Mapping[str, Any],
        reference: str,
        user: Mapping[str, Any],
        host: dict[str, Any],
    ) -> dict[str, Any]:
        """Legt einen Container an, wie Docker es täte: ``Config`` gemischt aus den Angaben und dem Image,
        die Ordner aus ``Binds``, ``Mounts`` und ``VolumesFrom``, ein anonymes Volume für jedes Volume des
        Images, das sonst nichts belegt."""
        assert name not in self.containers, name
        self._count += 1
        container_id = hashlib.sha256(f"container {self._count}".encode()).hexdigest()
        config = docker_merge(user, image.get("Config"))
        config["Hostname"] = config.get("Hostname") or container_id[:12]
        config["Image"] = reference
        container = self._record(container_id, name, str(image["Id"]), config, host)
        mounts = [self._mount(*self._volume_spec(spec)) for spec in host.get("Binds") or []]
        mounts += [self._mount(mount["Source"], mount["Target"], "rw") for mount in host.get("Mounts") or []]
        for reference_from in host.get("VolumesFrom") or []:
            source = self.container_named(reference_from)
            assert source is not None, reference_from
            mounts += copy.deepcopy(source["Mounts"])
        covered = {mount["Destination"] for mount in mounts}
        for path in config.get("Volumes") or {}:
            if path not in covered:
                anonymous = hashlib.sha256(f"volume {container_id} {path}".encode()).hexdigest()
                container["_anonymous"].append(anonymous)
                mounts.append(self._mount(anonymous, path, "rw"))
        container["Mounts"] = mounts
        container["_data"] = self._folder(mounts, "/data")
        container["_web"] = self._folder(mounts, "/app/web")
        self.containers[name] = container
        return container

    def _published(self, container: Mapping[str, Any]) -> dict[int, int]:
        """Je veröffentlichtem Port im Container der Port außen."""
        found = {}
        for inner, bindings in (container["HostConfig"].get("PortBindings") or {}).items():
            for binding in bindings:
                found[int(inner.split("/")[0])] = int(binding["HostPort"])
        return found

    def _start(self, container: dict[str, Any]) -> str | None:
        """Startet einen angelegten oder angehaltenen Container; liefert, woran es scheiterte."""
        name = container["Name"].lstrip("/")
        for port in self._published(container).values():
            owner = self._ports.get(port)
            if owner is not None and owner != container["Id"]:
                return (
                    f"Error response from daemon: driver failed programming external connectivity on endpoint "
                    f"{name}: Bind for 0.0.0.0:{port} failed: port is already allocated"
                )
        for port in self._published(container).values():
            self._ports[port] = container["Id"]
        container["State"].update(
            Status="running", Running=True, Restarting=False, ExitCode=0, StartedAt=self._stamp()
        )
        container["_started"] = self.clock.now
        network = container["HostConfig"].get("NetworkMode") or "bridge"
        if network != "none":
            self._count += 1
            container["_address"] = f"172.{17 if network == 'bridge' else 18}.0.{self._count % 250 + 2}"
        config = container["Config"]
        if list(config.get("Cmd") or []) == self.UPDATER_CMD and not config.get("Entrypoint"):
            # Python startet, dann der erste Durchgang des Updaters.
            self.clock.after(1.0, lambda: self._beat(container))
        elif container["Image"] in self.current:
            self._start_current(container)
        elif container["Image"] in self.released:
            self._start_released(container)
        elif container["Image"] == self.REGISTRY_ID:
            self._start_registry(container)
        return None

    def _start_current(self, container: dict[str, Any]) -> None:
        """``python -m stowly`` aus dem Code dieses Repositorys: ``main`` mit der Umgebung des Containers und
        dem Ort des Images, auf seine Ordner gelegt. Bis zu den Listenern läuft alles echt (Umgebung, Prüfung
        der Installation, Datenordner, Datenbank, CA, App); dann lauscht der Server, und sind seine Ports
        veröffentlicht, antwortet er dort wirklich (``_serve``)."""
        config = container["Config"]
        command_line = list(config.get("Cmd") or [])
        assert not config.get("Entrypoint") and command_line[:3] == list(smoke.IMAGE_CMD), command_line
        env = env_of(config.get("Env"))
        place = dataclasses.replace(
            stowly_config.INSTALLED,
            data_dir=container["_data"] or self.home / "ohne-data",
            web_dir=container["_web"] or self.web,
            pi_bundle=self.bundle,
        )
        seen: list[Settings] = []

        async def listen(listeners: Any) -> int:
            seen.append(listeners.settings)
            return 0

        def rescue(_settings: Settings, problem: str) -> int:
            raise AssertionError(f"Der Start landete auf der Hilfeseite: {problem}")

        out = io.StringIO()
        with pytest.MonkeyPatch.context() as patch:
            for name in [name for name in os.environ if name.startswith("STOWLY_")]:
                patch.delenv(name)
            for name, value in env.items():
                if name.startswith("STOWLY_"):
                    patch.setenv(name, value)
            patch.setattr(stowly_config, "INSTALLED", place)
            patch.setattr(stowly_config, "_in_source_checkout", lambda: False)
            patch.setattr(entry, "configure_logging", lambda _level: None)
            patch.setattr(entry.Listeners, "serve", listen)
            patch.setattr(entry.rescue, "run", rescue)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try:
                    code = entry.main(command_line[3:])
                except SystemExit as exit_:
                    code = exit_.code if isinstance(exit_.code, int) else int(exit_.code is not None)
                except AssertionError:
                    raise
                except Exception:
                    traceback.print_exc(file=out)
                    code = 1
        lines = out.getvalue().splitlines()
        container["_log"].extend(lines)
        if not seen:
            self._exited(container, code, lines)
            return
        settings = seen[0]
        container["_listen"] = (settings.host, settings.port)
        container["_log"].append(
            f"INFO:     Uvicorn running on http://{settings.host}:{settings.port} (Press CTRL+C to quit)"
        )
        published = self._published(container)
        if (settings.host, settings.port) == ("0.0.0.0", 8010) and published.get(8010) == self.site.http_port:
            https = (
                self.site.https_port
                if settings.https_port and published.get(8443) == self.site.https_port
                else None
            )
            served = dataclasses.replace(
                settings, host="127.0.0.1", port=self.site.http_port, https_port=https, log_level="warning"
            )
            label = (self.images[container["Image"]]["Config"].get("Labels") or {}).get(smoke.VERSION_LABEL)
            self._serve(container, served, label or __version__)

    def _start_released(self, container: dict[str, Any]) -> None:
        """Ein veröffentlichtes Image; es meldet seine Version. Bis 0.6.1 lauscht es, wo ``STOWLY_HOST`` und
        ``STOWLY_PORT`` es sagen, und andere Variablen bleiben ohne Wirkung (ein offener Punkt der
        Nachbildung). Ab 0.7.0 gilt die Regel des Codes für die Umgebung (``config.leftovers``), wie in
        ``main``: Erst stehen die Hinweise im Log, dann die Funde der Abbruch-Liste, und mit einem Fund endet
        der Start mit Exit-Code 2. Sonst lauscht es fest an 0.0.0.0:8010.

        Jede Version kennt nur ihre Migrationen (``RELEASED_MIGRATIONS``): Eine neue Datenbank legt sie mit
        genau diesen an. Hat die Datenbank im Datenordner eine höhere Schema-Version, verweigert sie den Start
        wie ``db.migrate`` in ``create_app``, bevor sie lauscht: Exit-Code 1, die Meldung im Log."""
        version = self.released[container["Image"]]
        known = RELEASED_MIGRATIONS[version]
        env = env_of(container["Config"].get("Env"))
        if smoke.numbers(version) >= (0, 7, 0):
            found = stowly_config.leftovers(env)
            lines = [*found.notes, *found.errors]
            container["_log"].extend(lines)
            if found.errors:
                self._exited(container, entry.CONFIG_FAILURE, lines)
                return
            host, port = "0.0.0.0", 8010
        else:
            host, port = env.get("STOWLY_HOST") or "0.0.0.0", int(env.get("STOWLY_PORT") or 8010)
        schema = self._schema(container["_data"])
        if schema > known:
            lines = ["Traceback (most recent call last):", SCHEMA_REFUSED.format(found=schema, known=known)]
            container["_log"].extend(lines)
            self._exited(container, 1, lines)
            return
        container["_listen"] = (host, port)
        container["_log"].append(f"INFO:     Uvicorn running on http://{host}:{port} (Press CTRL+C to quit)")
        if (host, port) == ("0.0.0.0", 8010) and self._published(container).get(8010) == self.site.http_port:
            assert container["_data"] is not None
            settings = server_settings(self.settings, container["_data"], self.web, self.site, self.bundle)
            migrations = stowly_db.list_migrations()[:known]
            with mock.patch.object(stowly_db, "list_migrations", lambda: migrations):
                self._serve(container, settings, version)

    @staticmethod
    def _schema(data: Path | None) -> int:
        """Die Schema-Version der Datenbank im Datenordner, gelesen wie in ``db.migrate``; 0 ohne Datenbank."""
        database = None if data is None else data / updater_run.DATABASE
        if database is None or not database.is_file():
            return 0
        con = stowly_db.connect(database)
        try:
            return stowly_db.schema_version(con)
        finally:
            con.close()

    def _start_registry(self, container: dict[str, Any]) -> None:
        bindings = container["HostConfig"].get("PortBindings")
        assert bindings == {"5000/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(self.site.registry_port)}]}
        handler = type("Registry", (_Registry,), {"pushed": self.registry, "status": self.registry_status})
        self._registry = http.server.ThreadingHTTPServer(("127.0.0.1", self.site.registry_port), handler)
        threading.Thread(target=self._registry.serve_forever, daemon=True).start()
        container["_listen"] = ("0.0.0.0", 5000)

    def _serve(self, container: Mapping[str, Any], settings: Settings, version: str) -> None:
        """Der echte Server auf den Ports des Tests, für diesen Container: Seine eigene ID liest er aus
        ``mountinfo`` (für den Befehl der App), seine Version aus dem Image."""
        mountinfo = self.home / f"mountinfo-{container['Id'][:12]}"
        mountinfo.write_text(
            f"1591 1580 0:45 /@docker/containers/{container['Id']}/hostname /etc/hostname rw - btrfs "
            "/dev/md2 rw\n",
            "utf-8",
        )
        self.patch.setattr(command, "MOUNTINFO", mountinfo)
        self.patch.setattr(system, "__version__", version)
        self._serving[container["Id"]] = serve(settings)

    def _exited(self, container: dict[str, Any], code: int, lines: Sequence[str]) -> None:
        """Der Prozess endete. Mit der Neustart-Regel ``always`` oder ``unless-stopped`` (``on-failure`` bei
        einem Fehler) startet Docker ihn wieder; er endet wieder genauso, und dazwischen steht der Container
        auf ``restarting``."""
        policy = (container["HostConfig"].get("RestartPolicy") or {}).get("Name") or "no"
        if policy in ("always", "unless-stopped") or (policy == "on-failure" and code != 0):
            container["RestartCount"] += 1
            container["_log"].extend(lines)
            container["State"].update(Status="restarting", Running=True, Restarting=True, ExitCode=code)
            return
        container["State"].update(
            Status="exited", Running=False, Restarting=False, ExitCode=code, FinishedAt=self._stamp()
        )
        self._release_ports(container)

    def _release_ports(self, container: Mapping[str, Any]) -> None:
        for port in [port for port, owner in self._ports.items() if owner == container["Id"]]:
            del self._ports[port]

    def _halt(self, container: dict[str, Any]) -> None:
        """``docker stop``: Der Server hört auf zu lauschen, der Container steht."""
        serving = self._serving.pop(container["Id"], None)
        if serving is not None:
            serving.stop()
        if container["Image"] == self.REGISTRY_ID and container["State"]["Running"]:
            self._stop_registry()
            # Die Registry hält ihre Images in einem anonymen Volume: Danach ist sie leer.
            self.registry.clear()
        self._release_ports(container)
        container["_listen"] = None
        state = container["State"]
        if state["Running"]:
            code = 0 if state["Status"] == "running" else state["ExitCode"]
            state.update(
                Status="exited", Running=False, Restarting=False, ExitCode=code, FinishedAt=self._stamp()
            )

    def _remove(self, container: dict[str, Any], *, volumes: bool) -> None:
        self._halt(container)
        name = container["Name"].lstrip("/")
        if self.containers.get(name) is container:
            del self.containers[name]
        if volumes:
            for anonymous in container["_anonymous"]:
                folder = self.volumes.pop(anonymous, None)
                if folder is not None:
                    shutil.rmtree(folder, ignore_errors=True)

    def _rename(self, container: dict[str, Any], name: str) -> None:
        old = container["Name"].lstrip("/")
        assert self.containers.get(old) is container and name not in self.containers, (old, name)
        del self.containers[old]
        container["Name"] = f"/{name}"
        self.containers[name] = container

    def _stop_registry(self) -> None:
        if self._registry is not None:
            self._registry.shutdown()
            self._registry.server_close()
            self._registry = None

    # ------------------------------------------------------------------ Die Proben

    def _health(self, container: Mapping[str, Any]) -> dict[str, Any] | None:
        """``State.Health`` in diesem Augenblick. Gesund ist ein Container, sobald die Probe gelingt und
        ``health_after`` vergangen ist (so lange brauchte es auf dem Runner); ``unhealthy``, sobald sie nach der
        Startphase so oft scheiterte, wie ``Retries`` sagt. Startet Docker den Container immer wieder neu,
        beginnt die Probe jedes Mal von vorn."""
        check = container["Config"].get("Healthcheck") or {}
        test = list(check.get("Test") or [])
        if not test or test == ["NONE"]:
            return None
        status = container["State"]["Status"]
        if status == "restarting":
            return {"Status": "starting", "FailingStreak": 0, "Log": []}
        if status != "running":
            return None
        code, output = self._probe(container, test)
        elapsed = self.clock.now - container["_started"]
        retries = check.get("Retries") or 3
        failing_after = (
            (check.get("StartPeriod") or 0) + retries * (check.get("Interval") or 30 * smoke.SECOND_NS)
        ) / smoke.SECOND_NS
        if code == 0 and elapsed >= self.health_after:
            status, streak = "healthy", 0
        elif code != 0 and elapsed >= failing_after:
            status, streak = "unhealthy", retries
        else:
            status, streak = "starting", 0
        return {"Status": status, "FailingStreak": streak, "Log": [{"ExitCode": code, "Output": output}]}

    def _probe(self, container: Mapping[str, Any], test: list[str]) -> tuple[int, str]:
        if test == list(smoke.PROBE):
            return self._new_probe(container)
        if test in (list(smoke.OLD_PROBE), smoke.clinging_probe(smoke.OLD_PROBE)):
            return self._old_probe(container)
        raise AssertionError(f"Diese Probe kennt die Nachbildung nicht: {test}")

    def _new_probe(self, container: Mapping[str, Any]) -> tuple[int, str]:
        """``python -m stowly.healthcheck`` im Container: das echte Modul. Seine eigene Adresse ist die des
        Containers im Netz von Docker (ohne Netz keine), und unter ihr antwortet nur ein Server, der dort
        lauscht; ist er veröffentlicht, fragt die Probe ihn wirklich."""
        address, listen = container["_address"], container["_listen"]
        served = container["Id"] in self._serving

        def status_of(asked: str) -> int:
            if listen is None or listen[1] != healthcheck.PORT or listen[0] not in ("0.0.0.0", asked):
                raise ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
            if not served:
                return 200
            with mock.patch.object(healthcheck, "PORT", self.site.http_port):
                return REAL_STATUS_OF("127.0.0.1")

        err = io.StringIO()
        with (
            mock.patch.object(healthcheck, "own_addresses", lambda: [address] if address else []),
            mock.patch.object(healthcheck, "status_of", status_of),
            contextlib.redirect_stderr(err),
        ):
            code = healthcheck.main()
        return code, err.getvalue()

    def _old_probe(self, container: Mapping[str, Any]) -> tuple[int, str]:
        """Die Probe bis 0.6.1: ``urllib`` gegen 127.0.0.1 und ``STOWLY_PORT``. Sie gelingt, wo der Server an
        127.0.0.1 erreichbar ist, auch wenn ihn von außen niemand erreicht."""
        port, listen = env_of(container["Config"].get("Env")).get("STOWLY_PORT", "8010"), container["_listen"]
        refused = (
            'Traceback (most recent call last):\n  File "<string>", line 1, in <module>\n'
            "urllib.error.URLError: <urlopen error [Errno 111] Connection refused>\n"
        )
        if listen is None or str(listen[1]) != port or listen[0] not in ("0.0.0.0", "127.0.0.1"):
            return 1, refused
        if container["Id"] in self._serving:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.site.http_port}/api/health", timeout=3):
                    pass
            except OSError:
                return 1, refused
        return 0, ""

    # ------------------------------------------------------------------ docker run, create, exec, rm

    def do_run(self, *args: str) -> Any:
        options, rest = self._options(args)
        reference, program = rest[0], rest[1:]
        if options.get("--entrypoint") == ["find"]:
            return self._wipe(options, reference, program)
        if program[:3] == ["python", "-I", "-c"]:
            return self._put_back(options, reference, program)
        image = self.image_named(reference)
        if image is None:
            # Ein echtes docker run lüde jetzt nach. Der Prüfstand darf sich darauf nie verlassen.
            return no(f"Unable to find image '{reference}' locally", 125)
        name = (options.get("--name") or [""])[0]
        assert name, f"docker run ohne Namen: {args}"
        if name in self.containers:
            return no(f'Conflict. The container name "/{name}" is already in use', 125)
        if name == UPDATER:
            problem = self._updater_problem(args, options, image)
            if problem is not None:
                return no(problem, 125)
        container = self._create(
            name, image, reference, self._user_config(options, program), self._host_config(options)
        )
        problem = self._start(container)
        if problem is not None:
            return no(problem, 125)
        if "--detach" in options:
            return ok(f"{container['Id']}\n")
        # Ohne --detach wartet docker run auf das Ende und zeigt die Ausgabe; --rm löscht den Container danach.
        assert container["State"]["Status"] == "exited", f"{name} endet nicht von selbst"
        output = "".join(f"{line}\n" for line in container["_log"])
        if "--rm" in options:
            self._remove(container, volumes=True)
        return smoke.Done(container["State"]["ExitCode"], output)

    def do_create(self, *args: str) -> Any:
        options, rest = self._options(args)
        image = self.image_named(rest[0])
        if image is None:
            return no(f"Unable to find image '{rest[0]}' locally", 125)
        name = options["--name"][0]
        if name in self.containers:
            return no(f'Conflict. The container name "/{name}" is already in use', 125)
        made = self._create(
            name, image, rest[0], self._user_config(options, rest[1:]), self._host_config(options)
        )
        return ok(f"{made['Id']}\n")

    def _wipe(self, options: Mapping[str, list[str]], reference: str, program: Sequence[str]) -> Any:
        """Der Helfer des Aufräumens: löscht als root, was im Datenordner liegt."""
        assert (options.get("--user"), options.get("--network"), "--rm" in options) == (
            ["0:0"],
            ["none"],
            True,
        )
        assert (
            list(program) == ["/data", "-mindepth", "1", "-delete"]
            and self.image_named(reference) is not None
        )
        source, target, _mode = self._volume_spec(options["--volume"][0])
        assert target == "/data"
        for child in Path(source).iterdir():
            shutil.rmtree(child) if child.is_dir() else child.unlink()
        return ok()

    def _put_back(self, options: Mapping[str, list[str]], reference: str, program: Sequence[str]) -> Any:
        """Der Wegwerf-Container, mit dem der Weg zurück die Kopie des Updaters zurücklegt
        (``restore_database``): aus dem geladenen Image einer veröffentlichten Version, als root, ohne Netz,
        nur der Datenordner als /data. Sein Programm läuft wirklich, mit dem Python dieses Tests und dem
        Datenordner statt /data."""
        assert sorted(options) == ["--network", "--rm", "--user", "--volume"], options
        assert (options["--user"], options["--network"], len(options["--volume"])) == (["0:0"], ["none"], 1)
        image = self.image_named(reference)
        assert image is not None and image["Id"] in self.released, reference
        source, target, mode = self._volume_spec(options["--volume"][0])
        assert (target, mode) == ("/data", "rw") and Path(source).is_dir(), options["--volume"]
        assert len(program) == 6 and program[4] == "/data", program
        done = subprocess.run(
            [sys.executable, "-I", "-c", program[3], source, *program[5:]],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        return smoke.Done(done.returncode, done.stdout, done.stderr)

    def _updater_problem(
        self, args: Sequence[str], options: Mapping[str, list[str]], image: Mapping[str, Any]
    ) -> str | None:
        """Ein Updater-Container entsteht nur mit dem Befehl, den die App zeigt: aus dem Kandidaten der aus
        stowly/updater/command.py, aus 0.5.1 der von damals, mit dem Namen des Images aus seiner Umgebung."""
        source = (options.get("--volumes-from") or [""])[0]
        target = self.container_named(source)
        if target is None:
            return f"Error response from daemon: No such container: {source}"
        if image["Id"] in self.current:
            match = SHELL_COMMAND.fullmatch(command.build(target["Id"]))
            assert match is not None
            expected = [
                str(image["Id"]) if word == "$img" else word for word in shlex.split(match.group(3))[1:]
            ]
        else:
            env = env_of(image["Config"].get("Env"))
            shown = APP_COMMAND.format(
                id=target["Id"], image=f"{env.get('STOWLY_IMAGE_REF')}:{env.get('STOWLY_IMAGE_TAG')}"
            )
            expected = shlex.split(shown.split("; ", 1)[1])[1:]
        if ["run", *args] != expected:
            return f"Das ist nicht der Befehl der App: docker run {' '.join(args)}"
        return None

    def do_exec(self, *args: str) -> Any:
        rest = list(args)
        user = None
        if rest[0] == "--user":
            user, rest = rest[1], rest[2:]
        name, program = rest[0], rest[1:]
        container = self.container_named(name)
        if container is None:
            return no(f"Error response from daemon: No such container: {name}")
        if container["State"]["Status"] == "restarting":
            return no(
                f"Error response from daemon: Container {container['Id']} is restarting, wait until the "
                "container is running"
            )
        if not container["State"]["Running"]:
            return no(f"Error response from daemon: container {container['Id']} is not running")
        if program[:1] == ["cat"]:
            data = container["_data"]
            file = data / Path(program[1]).relative_to("/data") if data is not None else None
            if file is not None and file.is_file():
                return ok(file.read_text("utf-8"))
            return no(f"cat: {program[1]}: No such file or directory")
        if program in (list(smoke.PROBE[1:]), list(smoke.OLD_PROBE[1:])):
            # Die Probe von Hand, mit der Zeit, die docker exec und der Start von Python brauchen.
            self.clock.sleep(self.probe_seconds)
            new = program == list(smoke.PROBE[1:])
            code, output = self._new_probe(container) if new else self._old_probe(container)
            return smoke.Done(code, "", output)
        assert program[:2] == ["python", "-c"] and user == "stowly", f"unerwartet: docker exec {args}"
        data = container["_data"]
        assert data is not None, f"{name} hat kein /data"
        request = data / "update" / "request"
        before = request.exists()
        # /data im Container ist hier sein Datenordner.
        done = in_process(
            program[2], [str(data) + part[5:] if part.startswith("/data/") else part for part in program[3:]]
        )
        if done.ok and request.exists() and not before:
            # Eine Anforderung, geschrieben mit dem Code des Servers: Der Updater holt sie bald.
            fields = updates.read_fields(request)
            assert fields is not None
            self.requests.append(fields)
            self.clock.after(self.update_after, lambda: self._update(container, fields["version"]))
        return done

    def do_rm(self, *args: str) -> Any:
        force = any(arg in ("-f", "--force") for arg in args)
        volumes = any(arg in ("-v", "--volumes") for arg in args)
        names = [arg for arg in args if not arg.startswith("-")]
        out, err = [], []
        for name in names:
            container = self.container_named(name)
            if container is None:
                err.append(f"Error response from daemon: No such container: {name}")
            elif container["State"]["Running"] and not force:
                err.append(
                    f'Error response from daemon: cannot remove container "/{name}": container is running'
                )
            else:
                self._remove(container, volumes=volumes)
                out.append(name)
        return smoke.Done(
            1 if err else 0, "".join(f"{line}\n" for line in out), "".join(f"{line}\n" for line in err)
        )

    # ------------------------------------------------------------------ Die Shell dieses Rechners

    def shell(self, binary: str, line: str, *, timeout_s: float = 60.0) -> Any:
        """``sh -c`` oder ``bash -c`` mit dem Befehl der App für den Updater: ``img=$(… inspect …)`` und, wenn
        das gelang, ``rm -f`` und ``run`` mit dem Image an der Stelle von ``"$img"``. Jeder Aufruf geht über
        diese Nachbildung, mit dem Pfad, den der Befehl nennt."""
        self.shells.append((binary, line))
        if self.docker_path_missing:
            said = (
                f"sh: 1: {command.DOCKER}: not found"
                if binary == "sh"
                else f"bash: line 1: {command.DOCKER}: No such file or directory"
            )
            return smoke.Done(127, "", f"{said}\n")
        match = SHELL_COMMAND.fullmatch(line)
        assert match is not None, f"Die Nachbildung versteht diesen Befehl nicht: {line}"
        inspect, remove, create = (shlex.split(part) for part in match.groups())
        assert inspect[0] == remove[0] == create[0] == command.DOCKER, line
        found = self(*inspect[1:])
        if not found.ok:
            return smoke.Done(found.code, "", found.err)
        removed = self(*remove[1:])
        image = found.out.strip()
        made = self(*[image if word == "$img" else word for word in create[1:]])
        return smoke.Done(made.code, made.out, removed.err + made.err)

    # ------------------------------------------------------------------ Compose

    def do_compose(self, *args: str) -> Any:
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
        name = service["container_name"]
        if action == "down":
            if name in self.containers:
                self._remove(self.containers[name], volumes=False)
            self.networks.discard(f"{project}_default")
            if "--volumes" in rest and volume in self.volumes:
                removed = self.do_volume("rm", volume)
                if not removed.ok:
                    return removed
            return ok()
        assert action == "up" and "--detach" in rest
        image = self.image_named(service["image"])
        if self.compose_pulls or rest[rest.index("--pull") + 1 :][:1] != ["never"]:
            # Compose holt, was auf Docker Hub unter dem Namen liegt: das veröffentlichte Image.
            self.do_pull(service["image"])
            image = self.image_named(service["image"])
        if image is None:
            return no(f"Error response from daemon: No such image: {service['image']}")
        if volume not in self.volumes:
            self.volumes[volume] = Path(tempfile.mkdtemp(dir=self.tmp, prefix="volume-"))
        self.networks.add(f"{project}_default")
        logging_options = service.get("logging") or {}
        bindings: dict[str, list[dict[str, str]]] = {}
        for spec in service.get("ports") or []:
            address, port, inner = self._port_spec(spec)
            bindings.setdefault(inner, []).append({"HostIp": address, "HostPort": port})
        host = {
            "NetworkMode": f"{project}_default",
            "RestartPolicy": {"Name": service.get("restart", "no"), "MaximumRetryCount": 0},
            "CapDrop": service.get("cap_drop"),
            "SecurityOpt": service.get("security_opt"),
            "LogConfig": {
                "Type": logging_options.get("driver", "json-file"),
                "Config": logging_options.get("options") or {},
            },
            "PortBindings": bindings,
            "Mounts": [{"Type": "volume", "Source": volume, "Target": "/data"}],
        }
        user = {"Env": service.get("environment") or [], "Labels": {COMPOSE_PROJECT_LABEL: project}}
        problem = self._start(self._create(name, image, service["image"], user, host))
        return no(problem) if problem is not None else ok()

    # ------------------------------------------------------------------ Der Updater

    def _beat(self, container: dict[str, Any]) -> None:
        """Ein Durchgang des Updater-Containers, alle ``HEARTBEAT_S`` Sekunden.

        Aus dem Kandidaten der echte ``Updater`` über ``BenchTransport``: ohne Anforderung ein ganzer
        Durchgang (``tick``), mit einer Anforderung nur sein Lebenszeichen, denn das Update selbst führt
        ``_update`` aus. Aus 0.5.1 das Lebenszeichen, wie es damals entstand: Ziel ist der andere Container mit
        demselben /data."""
        if self.containers.get(UPDATER) is not container or container["State"]["Status"] != "running":
            return
        data = container["_data"]
        assert data is not None
        updater = container["_updater"]
        if updater is None:
            engine = updater_docker.Engine(BenchTransport(self))
            updater = updater_run.Updater(
                engine, data_dir=data, own_id=container["Id"], clock=BenchClock(self)
            )
            container["_updater"] = updater
        logger = logging.getLogger("stowly.updater")
        handler, level = _Lines(container["_log"]), logger.level
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        try:
            if container["Image"] not in self.current:
                target = updater.find_target()
                fields = {
                    "seen_at": updater_run.stamp(self.wall()),
                    "updater": updater_run.UPDATER_PROTOCOL,
                    "kind": updater_run.KIND,
                    "version": self.released[container["Image"]],
                    "target": target.name if target is not None else "",
                }
                (data / "update" / "updater").write_bytes(updater_run.format_fields(fields))
            elif not (data / "update" / "request").exists():
                updater.tick()
            else:
                folder = updater_run.SafeFolder(data)
                try:
                    update = updater._open_update(folder)
                    try:
                        updater._update = update
                        updater.target = updater.find_target()
                        updater.beat()
                    finally:
                        updater._update = None
                        update.close()
                finally:
                    folder.close()
        finally:
            logger.removeHandler(handler)
            logger.setLevel(level)
        self.clock.after(updater_run.HEARTBEAT_S, lambda: self._beat(container))

    def _update(self, old: dict[str, Any], version: str) -> None:
        """Was der Updater mit einer Anforderung tut (stowly/updater/run.py, ``execute``), in Kurzform und mit
        der Zeit der Nachbildung: laden, den alten Container anhalten, die Datenbank sichern (mit dem Code des
        Updaters, update/before-<alt>-<zeit>.sqlite3) und ihn umbenennen, den neuen nach der echten Klonregel
        anlegen und starten, alle ``HEALTH_POLL_S`` Sekunden nach ihm sehen, höchstens ``HEALTH_WAIT_S`` lang.
        Wird er healthy, geht der alte; sonst zurück auf den alten.

        Der Ausgang kommt aus ``update_outcomes`` (der Reihe nach), sonst aus ``update_outcome``: ``done`` (wie
        es kommt); ``failed`` (die neue Version wird nicht healthy); ``sticky`` (die Klonregel kennt das alte
        Image nicht, also klebt alles vom alten Container). Dazu Abwege, die es beim echten Updater nicht geben
        darf und an denen der Prüfstand Rot melden muss: ``silent`` (keine Meldung), ``untouched`` (``done``,
        aber nichts geschah), ``old-image`` (ein neuer Container aus dem alten Image), ``previous-stays`` (der
        alte Container bleibt stehen), ``empty-data`` (der neue Container beginnt mit leerem Datenordner) und
        ``unknown-from`` (``from=unbekannt``).
        """
        updater = self.containers.get(UPDATER)
        if self.containers.get(SERVER) is not old or updater is None or not updater["State"]["Running"]:
            return
        outcome = self.update_outcomes.pop(0) if self.update_outcomes else self.update_outcome
        if outcome == "silent":
            return
        data: Path = old["_data"]
        update = data / "update"
        described = self.described(old)
        known = None if outcome == "sticky" else self.images.get(old["Image"])
        before = updater_run.running_version(described, known) or updater_run.UNKNOWN_VERSION
        if outcome == "unknown-from":
            before = updater_run.UNKNOWN_VERSION
        repository = clone.repository(old["Config"]["Image"])
        reference = f"{repository}:{version}"
        (update / "log").write_bytes(b"")

        def say(text: str) -> None:
            with (update / "log").open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(f"{updater_run.stamp(self.wall())} {text}\n")

        def state(kind: str, message: str) -> None:
            fields = {"state": kind, "version": version, "from": before, "at": updater_run.stamp(self.wall())}
            (update / "state").write_bytes(updater_run.format_fields({**fields, "message": message}))

        def finish(kind: str, message: str) -> None:
            state(kind, message)
            say(message)
            (update / "request").unlink(missing_ok=True)

        say(f"Anforderung: Version '{version}'.")
        say(f"Ziel: Container {SERVER} ({old['Id'][:12]}), {before} → {version}, Engine API 1.44.")
        state(updater_run.INSTALLING, f"Lade {reference}.")
        pulled = self.registry.get(reference) if self._registry is not None else None
        if pulled is None or pulled not in self.images:
            finish(
                updater_run.FAILED,
                f"Das Image {reference} ließ sich nicht laden. Stowly läuft weiter mit {before}.",
            )
            return
        if outcome == "untouched":
            finish(updater_run.DONE, f"Aktualisiert von {before} auf {version}.")
            return
        new_image = self.images[old["Image"] if outcome == "old-image" else pulled]
        self._name_image(new_image, reference)
        say(f"Halte {SERVER} an.")
        self._halt(old)
        with self._updater_step(data, before) as step:
            backup = step.backup_name()
            step.backup_database(backup)
            step.prune_backups()
        say(f"Datenbank gesichert: update/{backup}")
        leftover = self.containers.get(PREVIOUS)
        if leftover is not None:
            say(f"Ein alter Container {PREVIOUS} ist noch da; er wird gelöscht.")
            self._remove(leftover, volumes=False)
        self._rename(old, PREVIOUS)
        body = clone.config(described, (known or {}).get("Config"), reference)
        host = clone.host_config(described)
        if outcome == "empty-data":
            empty = tempfile.mkdtemp(dir=self.tmp, prefix="leer-")
            host["Binds"] = [
                f"{empty}:/data:rw" if self._volume_spec(bind)[1] == "/data" else bind
                for bind in host["Binds"]
            ]
        new = self._create(SERVER, new_image, reference, body, host)
        say(f"Starte Stowly {version}.")
        problem = self._start(new)
        started = self.clock.now

        def check() -> None:
            if self.containers.get(SERVER) is not new:
                return
            status = "unhealthy" if outcome == "failed" else updater_run._health(self.described(new))
            if problem is not None:
                status = "exited"
            if status == "healthy":
                say("Die neue Version ist healthy.")
                if outcome != "previous-stays":
                    self._remove(old, volumes=False)
                self._cleanup_images(repository, {version, before}, say)
                finish(updater_run.DONE, f"Aktualisiert von {before} auf {version}.")
                return
            if status in ("unhealthy", "exited", "dead", "missing", "removing"):
                say(f"Der Container meldet {status}.")
            elif self.clock.now - started >= updater_run.HEALTH_WAIT_S:
                say(f"Nach {updater_run.HEALTH_WAIT_S} Sekunden noch nicht healthy ({status}).")
            else:
                self.clock.after(updater_run.HEALTH_POLL_S, check)
                return
            self._roll_back(old, new, before, backup, say, finish)

        check()

    @contextlib.contextmanager
    def _updater_step(self, data: Path, before: str) -> Iterator[updater_run.Run]:
        """Für die Schritte des Updaters mit der Datenbank (``backup_database``, ``restore_database`` …): sein
        Code auf dem Datenordner des alten Containers, mit der Uhr der Nachbildung."""
        updater = updater_run.Updater(
            updater_docker.Engine(BenchTransport(self)), data_dir=data, own_id=None, clock=BenchClock(self)
        )
        with updater_run.SafeFolder(data) as folder, folder.child(updater_run.UPDATE) as update:
            step = updater_run.Run(updater, update, folder)
            step.old = before
            yield step

    def _roll_back(
        self,
        old: dict[str, Any],
        new: dict[str, Any],
        before: str,
        backup: str,
        say: Callable[[str], None],
        finish: Callable[[str, str], None],
    ) -> None:
        """Zurück: das Log der neuen Version in update/log, sie löschen, die Datenbank von vor dem Update
        zurückspielen (``restore_for_rollback``: die jetzige vorher als replaced-…), den alten Container
        zurückbenennen, starten und warten, bis er healthy ist."""
        say("Die neue Version wurde nicht healthy. Letzte Zeilen ihres Logs:")
        tail = [
            *new["_log"][-50:],
            *self.log_lines,
            *(f"geplaudert: {value}" for value in self.leak()),
            "\x1b[31mERROR\x1b[0m: ::error::auch im Log des Updaters ##[group]",
        ]
        data: Path = old["_data"]
        with (data / "update" / "log").open("a", encoding="utf-8", newline="\n") as stream:
            stream.write("".join(f"{line}\n" for line in tail))
        self._remove(new, volumes=False)
        with self._updater_step(data, before) as step:
            kept = step.keep_replaced()
            step.restore_database(backup)
        say(
            "Datenbank von vor dem Update zurückgespielt"
            + (f"; die bisherige liegt in update/{kept}." if kept else ".")
        )
        self._rename(old, SERVER)
        self._start(old)
        restarted = self.clock.now

        def back() -> None:
            if self.containers.get(SERVER) is not old:
                return
            status = updater_run._health(self.described(old))
            if status == "healthy":
                finish(updater_run.FAILED, f"Die neue Version startete nicht, zurück auf {before}.")
            elif (
                status in updater_run.STOPPED_STATES
                or self.clock.now - restarted >= updater_run.HEALTH_WAIT_S
            ):
                finish(
                    updater_run.FAILED,
                    f"Die neue Version startete nicht, und {before} startet auch nicht mehr. "
                    f"{updater_run.NOT_RUNNING_HINT}",
                )
            else:
                self.clock.after(updater_run.HEALTH_POLL_S, back)

        back()

    def _cleanup_images(self, repository: str | None, keep: set[str], say: Callable[[str], None]) -> None:
        """Nach einem gelungenen Update: Namen desselben Repositorys mit einer Version, die weder die neue
        noch die alte ist, fallen weg (``cleanup_images``); ein Image ohne weiteren Namen und ohne Container
        geht mit."""
        family = clone.familiar(repository or "")
        for image in list(self.images.values()):
            for repo_tag in list(image["RepoTags"]):
                name, _, tag = repo_tag.rpartition(":")
                if clone.familiar(name) != family or not updater_run.VERSION.match(tag) or tag in keep:
                    continue
                used = any(found["Image"] == image["Id"] for found in self.containers.values())
                if len(image["RepoTags"]) == 1 and used:
                    continue
                image["RepoTags"].remove(repo_tag)
                if not image["RepoTags"]:
                    del self.images[image["Id"]]
                say(f"Image {repo_tag} entfernt.")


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
    made = Bench(tmp_path, site, FakeClock(), web, settings, monkeypatch)
    try:
        yield made
    finally:
        made.close()


@pytest.fixture
def compose_file(tmp_path: Path, site: Any) -> Path:
    """docker-compose.yml mit den Ports des Tests, sonst Zeichen für Zeichen."""
    text = COMPOSE_FILE.read_text("utf-8")
    assert '"8010:8010"' in text and '"8443:8443"' in text
    text = text.replace('"8010:8010"', f'"{site.http_port}:8010"').replace(
        '"8443:8443"', f'"{site.https_port}:8443"'
    )
    path = tmp_path / "docker-compose.yml"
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


def new_run(bench: Bench, compose: Path = COMPOSE_FILE, **more: Any) -> Any:
    return collecting(
        image=CANDIDATE,
        compose=compose,
        site=bench.site,
        docker=bench,
        shell=bench.shell,
        clock=bench.clock,
        **more,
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


def test_the_compose_file_to_copy_is_run_character_by_character() -> None:
    """Ohne ``--compose`` nimmt der Prüfstand docker-compose.yml, ganz und unverändert. Dieselbe Datei steht in
    README.md, docs/betrieb.md und docs/dockerhub.md (server/tests/test_install_docs.py)."""
    assert smoke.DEFAULT_COMPOSE == COMPOSE_FILE
    compose = smoke.read_compose(COMPOSE_FILE)
    assert compose.startswith("services:\n") and compose.endswith("\n")
    assert compose.encode("utf-8") == COMPOSE_FILE.read_bytes()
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
    plain = smoke.read_compose(COMPOSE_FILE)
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
    compose = smoke.read_compose(COMPOSE_FILE)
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


def test_the_notice_drops_what_tells_least_first_and_never_a_failed_check() -> None:
    """Passt der Hinweis nicht in eine Annotation, wird zuerst die ausführlichste Stufe kürzer: erst ohne die
    Notizen, die nicht wichtig sind, dann nur mit den wichtigen Prüfungen, zuletzt nur mit den Zahlen. Die
    gescheiterten Prüfungen stehen immer darin. Hinweise erscheinen höchstens zehn je Schritt."""
    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=True, stream=out)
    short = report.stage(1, "Abbild")
    short.ok("keine eigene Umgebung")
    short.ok("healthy", "nach 6 s", key=True)
    long = report.stage(5, "Dein Weg, mit echten Teilen")
    for number in range(40):
        long.ok(f"Prüfung {number} mit einem Namen, der Platz braucht", "dazu eine Notiz, die nur hier steht")
    long.ok("Update endet mit done", "nach 20 s", key=True)
    long.fail("zweites Update: Update endet mit done", expected="done", got="failed")
    first, second, _total = report.summary(600).split("\n")
    assert first == (
        "Stufe 1 (Abbild): 2 von 2 Prüfungen bestanden in 0 s. Bestanden: keine eigene Umgebung; healthy "
        "(nach 6 s)."
    )
    assert second.startswith(
        "Stufe 5 (Dein Weg, mit echten Teilen): 41 von 42 Prüfungen bestanden in 0 s; gescheitert: zweites "
        "Update: Update endet mit done. Bestanden: Prüfung 0 mit einem Namen, der Platz braucht; "
    )
    assert "dazu eine Notiz" not in second and second.endswith("; Update endet mit done (nach 20 s).")
    # Noch mehr: Die lange Stufe behält nur ihre wichtigen Prüfungen, mit dem, was sie gemessen haben.
    for number in range(40, 80):
        long.ok(f"Prüfung {number} mit einem Namen, der Platz braucht")
    assert report.summary(600).split("\n")[1] == (
        "Stufe 5 (Dein Weg, mit echten Teilen): 81 von 82 Prüfungen bestanden in 0 s; gescheitert: zweites "
        "Update: Update endet mit done. Bestanden unter anderem: Update endet mit done (nach 20 s)."
    )
    # Zuletzt nur die Zahlen, aber mit der gescheiterten Prüfung.
    many = report.stage(7, "Gegenproben")
    for number in range(200):
        many.ok(f"wichtige Prüfung {number}", "nach 6 s", key=True)
    many.fail("Update endet mit failed", expected="failed", got="done")
    last = report.summary(600)
    assert len(last) <= smoke.ANNOTATION_MAX
    assert (
        "Stufe 7 (Gegenproben): 200 von 201 Prüfungen bestanden in 0 s; gescheitert: Update endet mit failed."
        in last.split("\n")
    )
    for number in range(12):
        report.warning(smoke.TITLE, f"Hinweis {number}")
    report.finish(600)
    assert [decoded(found) for found in annotations(out.getvalue(), "warning")] == [
        f"Hinweis {number}" for number in range(smoke.WARNINGS_SHOWN)
    ]
    assert len(annotations(out.getvalue(), "error")) == 2 and "  Hinweis: Hinweis 11" in out.getvalue()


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
    """``not_from_image`` gegen die echte Klonregel und Dockers Mischung beim Anlegen, mit dem Kandidaten,
    wie das Dockerfile ihn baut: keine eigene Umgebung mehr, die neue Probe, ein anderer Commit."""
    site = smoke.Site()
    old = image_of("6", "0.6.1")
    options = options_of(smoke.dsm_run_args(old, f"{site.repository}:0.6.1", "/volume1/docker/stowly", site))
    user = {"Env": options["--env"], "Hostname": "stowly", "Tty": True, "OpenStdin": True}
    container = {
        "Id": "ab" * 32,
        "Config": {**docker_merge(user, old["Config"]), "Image": f"{site.repository}:0.6.1"},
        "HostConfig": {"NetworkMode": "bridge", "PortBindings": {"8010/tcp": [{}], "8443/tcp": [{}]}},
    }
    new = candidate_image()
    assert new["Config"]["Env"] == BASE_ENTRIES

    def cloned(image_config: dict[str, Any] | None) -> dict[str, Any]:
        body = clone.config(container, image_config, f"{site.repository}:{smoke.NEW_VERSION}")
        return {"Config": docker_merge(body, new["Config"])}

    # Die Klonregel kennt das alte Image: Nur der Rest klebt, alles andere kommt vom neuen Image.
    made = cloned(old["Config"])
    assert smoke.not_from_image(made, new) == []
    assert sorted(made["Config"]["Env"]) == sorted([*new["Config"]["Env"], "STOWLY_IMAGE_TAG=0.4.0"])
    assert made["Config"]["Healthcheck"]["Test"] == list(smoke.PROBE)
    # Sie kennt es nicht: Alles klebt, auch die alte Probe und die Labels des alten Baus.
    stuck = cloned(None)
    assert stuck["Config"]["Healthcheck"] == old["Config"]["Healthcheck"]
    names = sorted(
        entry.split("=", 1)[0]
        for entry in old["Config"]["Env"]
        if entry not in BASE_ENTRIES and not entry.startswith("STOWLY_IMAGE_TAG=")
    )
    old_labels, new_labels = old["Config"]["Labels"], new["Config"]["Labels"]
    differing = sorted(
        key for key in {*old_labels, *new_labels} if old_labels.get(key) != new_labels.get(key)
    )
    assert REVISION_LABEL in differing
    assert len(names) == 12 and smoke.not_from_image(stuck, new) == [
        "Probe",
        f"Labels ({', '.join(differing)})",
        f"Umgebung ({', '.join(names)})",
    ]
    # Ohne den Rest am Container fehlte er der Umgebung; ein fremder Befehl oder Benutzer fällt ebenso auf.
    assert smoke.not_from_image({"Config": new["Config"]}, new) == ["Umgebung (STOWLY_IMAGE_TAG)"]
    other = {"Config": {**made["Config"], "Cmd": ["sh"], "Entrypoint": ["/init"], "User": "0:0"}}
    assert smoke.not_from_image(other, new) == ["Befehl", "Entrypoint", "Benutzer"]
    assert smoke.not_from_image({}, {}) == ["Umgebung (STOWLY_IMAGE_TAG)"]


def test_the_published_0_7_1_starts_stage_five_with_nothing_but_the_leftover() -> None:
    """Von hier startet Stufe 5: das veröffentlichte 0.7.0 der Nachbildung (``released_image``). Es erfüllt
    Stufe 1 wie der Kandidat. Am Container wie aus DSM steht außer der Umgebung des Basis-Images nur der
    Rest von 0.4.0, und den nennt Stowly ohne Wirkung. Der Updater liest 0.7.0 am Label, ohne Label am Tag;
    am Klon klebt nur der Rest. Kennte die Klonregel das alte Image nicht, verrieten es nur die Labels."""
    site = smoke.Site()
    image = released_image("7", "0.7.0")
    config = image["Config"]
    assert smoke.env_names(config["Env"]) == list(smoke.BASE_ENV)
    assert smoke.probe_matches(config["Healthcheck"], smoke.PROBE)
    assert smoke.shape_problems(config) == []
    leftover = f"{smoke.LEFTOVER_NAME}={smoke.LEFTOVER_VALUE}"
    assert smoke.dsm_env(image) == [*BASE_ENTRIES, leftover]
    found = stowly_config.leftovers(env_of(smoke.dsm_env(image)))
    assert (found.errors, found.unknown, found.obsolete) == ((), (), (smoke.LEFTOVER_NAME,))
    assert [note.startswith(f"{smoke.NO_EFFECT}{smoke.LEFTOVER_NAME} ") for note in found.notes] == [True]

    reference = f"{site.repository}:0.7.0"
    options = options_of(smoke.dsm_run_args(image, reference, "/volume1/docker/stowly", site))
    user = {"Env": options["--env"], "Hostname": "stowly", "Tty": True, "OpenStdin": True}
    container = {
        "Id": "ab" * 32,
        "Config": {**docker_merge(user, config), "Image": reference},
        "HostConfig": {"NetworkMode": "bridge", "PortBindings": {"8010/tcp": [{}], "8443/tcp": [{}]}},
    }
    assert smoke.version_for_updater(image, reference) == updater_run.running_version(container, image)
    assert updater_run.running_version(container, image) == "0.7.0"
    unlabeled = {"Config": {**config, "Labels": {}}}
    assert updater_run.running_version({"Config": {"Image": reference}}, unlabeled) == "0.7.0"

    new = candidate_image()
    target = f"{site.repository}:{smoke.NEW_VERSION}"
    body = clone.config(container, config, target)
    assert body["Env"] == [leftover]
    assert (body["Cmd"], body["Healthcheck"], body["Labels"]) == (None, None, {})
    assert smoke.not_from_image({"Config": docker_merge(body, new["Config"])}, new) == []
    stuck = {"Config": docker_merge(clone.config(container, None, target), new["Config"])}
    old_labels, new_labels = config["Labels"], new["Config"]["Labels"]
    differing = sorted(
        key for key in {*old_labels, *new_labels} if old_labels.get(key) != new_labels.get(key)
    )
    assert REVISION_LABEL in differing
    assert smoke.not_from_image(stuck, new) == [f"Labels ({', '.join(differing)})"]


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
    candidate = candidate_image()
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


def test_the_candidate_brings_a_migration_that_the_version_at_the_user_refuses(
    bench: Bench, tmp_path: Path
) -> None:
    """Warum der Weg zurück die Kopie des Updaters braucht, solange das stimmt: Der Kandidat bringt eine
    Migration, die ``RUNNING_VERSION`` nicht kennt, und eine Datenbank mit höherer Schema-Version verweigert
    jeder Server mit derselben Meldung (docs/betrieb.md, Abschnitt 9). Die Tabelle des Prüfstands nennt jede
    Version, von der eine Stufe ausgeht, und jedes veröffentlichte Image, das er kennt; keine Version kennt
    mehr Migrationen als der Code."""
    current = len(stowly_db.list_migrations())
    released = {smoke.RUNNING_VERSION, smoke.OLD_VERSION, smoke.UPDATER_VERSION, *bench.released.values()}
    assert released <= set(RELEASED_MIGRATIONS) and all(
        0 < known <= current for known in RELEASED_MIGRATIONS.values()
    )
    assert RELEASED_MIGRATIONS[smoke.RUNNING_VERSION] < current, (
        f"Der Kandidat bringt keine Migration mehr, die {smoke.RUNNING_VERSION} nicht kennt: Dann prüft die "
        "Gegenprobe ohne Zurücklegen nichts mehr. Sie und diesen Test nachziehen."
    )
    # Die Meldung der Verweigerung, wie der Code sie heute gibt; seit v0.5.1 dieselbe.
    con = stowly_db.connect(tmp_path / "neuer.sqlite3")
    try:
        con.execute(f"PRAGMA user_version = {current + 1}")
        with pytest.raises(RuntimeError) as refused:
            stowly_db.migrate(con)
    finally:
        con.close()
    assert f"RuntimeError: {refused.value}" == SCHEMA_REFUSED.format(found=current + 1, known=current)


@pytest.mark.parametrize("side_files", [True, False], ids=["kopie-samt-wal-und-shm", "kopie-allein"])
def test_the_copy_of_the_updater_is_put_back_the_way_the_updater_restores_it(
    bench: Bench, tmp_path: Path, side_files: bool
) -> None:
    """Das Zurücklegen für sich, im Wegwerf-Container des Prüfstands: -wal und -shm des Kandidaten fallen
    weg; die neueste Kopie von 0.7.0 kommt als stowly.sqlite3 zurück, mit ihren Rechten, und ihre -wal und
    -shm mit, wenn es sie gibt. Ältere Kopien, Kopien anderer Versionen, ein Ordner mit dem Namen einer Kopie
    und alles andere in update/ bleiben, wie sie sind."""
    data = tmp_path / "data"
    update = data / "update"
    update.mkdir(parents=True)
    for suffix in ("", "-wal", "-shm"):
        (data / f"stowly.sqlite3{suffix}").write_bytes(f"Kandidat{suffix}".encode())
    newest = "before-0.7.0-20261215T093000Z.sqlite3"
    others = (
        "before-0.7.0-20261201T080000Z.sqlite3",
        f"before-{__version__}-20261216T110000Z.sqlite3",
        "before-0.7.0.1-20261216T100000Z.sqlite3",
        "before-0x7x0-20261216T100000Z.sqlite3",
        "replaced-20261216T120000Z.sqlite3",
        "log",
    )
    for name in (newest, *others):
        (update / name).write_bytes(name.encode())
        if name != newest or side_files:
            for suffix in ("-wal", "-shm"):
                (update / (name + suffix)).write_bytes(f"{name}{suffix}".encode())
    os.chmod(update / newest, 0o600)
    (update / "before-0.7.0-20261231T235959Z.sqlite3").mkdir()
    there = {path.name: path.is_file() and path.read_bytes() for path in update.iterdir()}
    name = f"{smoke.RELEASED}:0.7.0"
    assert bench("pull", name).ok
    image = bench.image_named(name)
    assert image is not None
    run = new_run(bench)
    stage = run.report.stage(5, "Dein Weg, mit echten Teilen")
    released = smoke.Released("0.7.0", image, name, image, name)
    assert smoke.restore_database(run, stage, released, data, "zurück auf 0.7.0: "), run.out.getvalue()
    expected = {"stowly.sqlite3": newest.encode()}
    if side_files:
        expected |= {f"stowly.sqlite3{suffix}": f"{newest}{suffix}".encode() for suffix in ("-wal", "-shm")}
    assert {path.name: path.read_bytes() for path in data.iterdir() if path.is_file()} == expected
    assert (data / "stowly.sqlite3").stat().st_mode & 0o777 == (update / newest).stat().st_mode & 0o777
    assert {path.name: path.is_file() and path.read_bytes() for path in update.iterdir()} == there
    shown = f"{newest} samt -wal, -shm" if side_files else newest
    assert (
        f"\n  ok     zurück auf 0.7.0: Datenbank von vor dem Update zurückgelegt ({shown})\n"
        in run.out.getvalue()
    )


@pytest.mark.parametrize("euid", [0, 10001], ids=["als-root", "ohne-root"])
def test_as_root_putting_back_gives_the_files_the_owner_of_the_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, euid: int
) -> None:
    """Im echten Lauf legt root im Wegwerf-Container zurück. copy2 übernimmt nur die Rechte; erst chown gibt
    stowly.sqlite3 und die mitgekommenen -wal und -shm dem Besitzer der Kopie (uid 10001). Sonst gehörten sie
    root, und 0.7.0 scheiterte als stowly beim ersten Schreiben. Ohne root bleibt es bei copy2. ``geteuid``
    und ``chown`` sind nachgebildet: Unter Windows fehlen beide, und die Tests laufen nie als root."""
    data = tmp_path / "data"
    update = data / "update"
    update.mkdir(parents=True)
    copy = "before-0.7.0-20261215T093000Z.sqlite3"
    for suffix in ("", "-wal"):
        (update / (copy + suffix)).write_bytes(f"Kopie{suffix}".encode())
    for suffix in ("", "-wal", "-shm"):
        (data / f"stowly.sqlite3{suffix}").write_bytes(f"Kandidat{suffix}".encode())
    owned: list[tuple[str, int, int]] = []

    def chown(path: str | Path, uid: int, gid: int) -> None:
        owned.append((Path(path).name, uid, gid))

    monkeypatch.setattr(os, "geteuid", lambda: euid, raising=False)
    monkeypatch.setattr(os, "chown", chown, raising=False)
    assert in_process(smoke.RESTORE_CODE, [str(data), "0.7.0"]) == smoke.Done(0, f"{copy} samt -wal\n")
    sources = {suffix: (update / (copy + suffix)).stat() for suffix in ("", "-wal")}
    expected = [(f"stowly.sqlite3{suffix}", got.st_uid, got.st_gid) for suffix, got in sources.items()]
    assert owned == (expected if euid == 0 else [])
    assert sorted(path.name for path in data.iterdir() if path.is_file()) == [
        "stowly.sqlite3",
        "stowly.sqlite3-wal",
    ]


def test_without_a_copy_putting_back_touches_nothing_and_says_what_lies_in_update(tmp_path: Path) -> None:
    """Ohne passende Kopie endet das Zurücklegen mit 1, bevor es etwas anfasst, und sagt, was es suchte und
    was in update/ liegt."""
    data = tmp_path / "data"
    data.mkdir()
    for suffix in ("", "-wal"):
        (data / f"stowly.sqlite3{suffix}").write_bytes(f"Kandidat{suffix}".encode())

    def put_back() -> tuple[int, str, str]:
        done = subprocess.run(
            [sys.executable, "-I", "-c", smoke.RESTORE_CODE, str(data), "0.7.0"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        return done.returncode, done.stdout, done.stderr

    missing = "Keine Kopie update/before-0.7.0-<Zeit>.sqlite3"
    assert put_back() == (1, "", f"{missing}: Den Ordner update/ gibt es nicht.\n")
    (data / "update").mkdir()
    assert put_back() == (1, "", f"{missing}; in update/ liegen: nichts\n")
    for name in ("log", "before-0.7.0-2026121T093000Z.sqlite3", "before-0.6.1-20261215T093000Z.sqlite3"):
        (data / "update" / name).write_bytes(b"")
    assert put_back() == (
        1,
        "",
        f"{missing}; in update/ liegen: before-0.6.1-20261215T093000Z.sqlite3, "
        "before-0.7.0-2026121T093000Z.sqlite3, log\n",
    )
    assert {path.name: path.read_bytes() for path in data.iterdir() if path.is_file()} == {
        "stowly.sqlite3": b"Kandidat",
        "stowly.sqlite3-wal": b"Kandidat-wal",
    }


def test_putting_back_needs_nothing_but_the_standard_library_and_never_opens_the_database() -> None:
    """Das Programm läuft im Image einer veröffentlichten Version, als root: nur Standardbibliothek, und nie
    SQLite. Als root angelegte -wal und -shm gehörten root, und daran scheiterte die alte Version danach."""
    imported = set()
    for node in ast.walk(ast.parse(smoke.RESTORE_CODE)):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(str(node.module))
        elif isinstance(node, ast.Name):
            assert node.id not in ("__import__", "open", "exec", "eval"), node.id
    assert imported == {"os", "re", "shutil", "sys", "pathlib"} and imported <= sys.stdlib_module_names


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
    return collecting(**{"image": CANDIDATE, "compose": COMPOSE_FILE, "site": site, "docker": docker, **more})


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
        smoke.main(["--image", CANDIDATE, "--stages", "8"])
    assert "Stufe '8' gibt es nicht (vorhanden: 1, 2, 3, 4, 5, 6, 7)" in capsys.readouterr().err
    assert smoke.stage_numbers("5, 2,5") == [5, 2] and list(smoke.STAGES) == [1, 2, 3, 4, 5, 6, 7]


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
    run = smoke.Run(image=CANDIDATE, compose=COMPOSE_FILE, report=report, docker=bench)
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
        image=CANDIDATE, compose=COMPOSE_FILE, report=report, docker=docker, clock=clock, **more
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
    run = smoke.Run(image=CANDIDATE, compose=COMPOSE_FILE, report=report, docker=Listing(), clock=clock)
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
        image=CANDIDATE, compose=COMPOSE_FILE, report=report, docker=Listing(), clock=clock, total_s=10.0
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
    run = smoke.Run(image=CANDIDATE, compose=COMPOSE_FILE, report=report, site=site, docker=Listing())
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
    run = smoke.Run(image=CANDIDATE, compose=COMPOSE_FILE, report=report, site=site, docker=Listing())
    stage = report.stage(2, "Compose")
    # Die CA eines anderen Stowly: HTTPS antwortet, aber das Zertifikat stammt nicht von ihr.
    other = smoke.Site(*free_ports(3))
    elsewhere = serve(server_settings(settings, tmp_path / "anderes", web, other))
    try:
        foreign = smoke.Run(
            image=CANDIDATE, compose=COMPOSE_FILE, report=report, site=other, docker=Listing()
        )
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
    run = smoke.Run(image=CANDIDATE, compose=COMPOSE_FILE, report=report, site=site, docker=Listing())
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


# --- Was der Prüfstand vom Image, vom Server und vom Updater weiß ------------------------------------


def env_options(call: Sequence[str]) -> list[str]:
    """Die Werte hinter ``--env`` in einem Aufruf von ``docker run``."""
    return [call[index + 1] for index, part in enumerate(call[:-1]) if part == "--env"]


def test_the_candidate_described_from_the_dockerfile_is_what_stage_one_expects() -> None:
    """Die Beschreibung des Kandidaten in der Nachbildung kommt aus dem Dockerfile dieses Repositorys. Stufe 1
    nimmt sie an: nur die Umgebung des Basis-Images, die neue Probe mit den Zeiten von 0.6.1, Befehl, Benutzer,
    Arbeitsordner, Ports und Volume wie dort. Ändert sich das Dockerfile, fällt es hier auf und nicht erst auf
    GitHub."""
    config = candidate_image()["Config"]
    assert config["Env"] == BASE_ENTRIES and smoke.env_names(BASE_ENTRIES) == list(smoke.BASE_ENV)
    assert smoke.probe_matches(config["Healthcheck"], smoke.PROBE)
    assert smoke.shape_problems(config) == []
    # Die Probe fragt fest den Port, an dem der Server im Image lauscht; Ports und Volume sind die des Orts.
    installed = stowly_config.INSTALLED
    assert healthcheck.PORT == installed.port == 8010
    assert [f"{installed.port}/tcp", f"{installed.https_port}/tcp"] == list(smoke.IMAGE_PORTS)
    assert [installed.data_dir.as_posix()] == list(smoke.IMAGE_VOLUMES)


def test_the_reader_of_the_dockerfile_reads_it_like_docker_build() -> None:
    text = (
        "FROM python:3.12-slim AS bau\n"
        "ENV NUR_IM_BAU=1\n"
        "\n"
        "# Kommentar\n"
        "FROM python:3.12-slim\n"
        "ARG X=1\n"
        'ENV A=1 B="zwei Wörter"\n'
        "ENV ALT alter Stil\n"
        "LABEL eins=1 \\\n"
        "      zwei=2\n"
        "USER stowly\n"
        "WORKDIR /app\n"
        "WORKDIR web\n"
        "EXPOSE 8010 8443/udp\n"
        'VOLUME ["/data"]\n'
        "HEALTHCHECK --interval=1m30s --timeout=500ms --start-period=20s --retries=3 CMD python -c 'x'\n"
        'ENTRYPOINT ["/init"]\n'
    )
    config = dockerfile_config(text, base_env=["PATH=/usr/bin"])
    assert config["Env"] == ["PATH=/usr/bin", "A=1", "B=zwei Wörter", "ALT=alter Stil"]
    assert config["Labels"] == {"eins": "1", "zwei": "2"}
    assert (config["User"], config["WorkingDir"]) == ("stowly", "/app/web")
    assert config["ExposedPorts"] == {"8010/tcp": {}, "8443/udp": {}} and config["Volumes"] == {"/data": {}}
    assert config["Healthcheck"] == {
        "Test": ["CMD-SHELL", "python -c 'x'"],
        "Interval": 90 * smoke.SECOND_NS,
        "Timeout": smoke.SECOND_NS // 2,
        "StartPeriod": 20 * smoke.SECOND_NS,
        "Retries": 3,
    }
    # Ein eigener Entrypoint verwirft den Befehl des Basis-Images; ein CMD danach gilt.
    assert (config["Entrypoint"], config["Cmd"]) == (["/init"], None)
    assert dockerfile_config(text + 'CMD ["a"]\n')["Cmd"] == ["a"]
    assert dockerfile_config("FROM x\nCMD python -m y\n")["Cmd"] == ["/bin/sh", "-c", "python -m y"]
    assert dockerfile_config("FROM x\nHEALTHCHECK NONE\n")["Healthcheck"] == {"Test": ["NONE"]}
    for wrong in (
        "ENV A=1\n",
        "FROM x\nONBUILD RUN y\n",
        "FROM x\nRUN a \\\n",
        "FROM x\nHEALTHCHECK --x=1 CMD y\n",
    ):
        with pytest.raises(AssertionError):
            dockerfile_config(wrong)


def test_the_values_of_0_6_1_are_harmless_and_the_old_template_says_nothing() -> None:
    """Was Stufe 3 an den Container setzt, gegen den Container aus DSM, die alte Vorlage und die Regel des
    Servers (``config.leftovers``): Die Werte des Images 0.6.1 sind die harmlosen; Stowly startet mit ihnen
    und nennt ihre Namen in genau einer Zeile. Die Zeilen der Vorlage lassen es schweigen."""
    old = FIXTURE["Config"]
    assert old["Healthcheck"] == {"Test": list(smoke.OLD_PROBE), **smoke.PROBE_TIMES}
    # Was 0.2.1 selbst setzte, setzte 0.6.1 auch.
    assert set(old["Env"][5:]) < set(smoke.OLD_ENV)
    env = env_of(smoke.OLD_ENV)
    assert len(env) == len(smoke.OLD_ENV) == 13
    for name, value in env.items():
        refusal = stowly_config.REFUSED.get(name)
        assert refusal is None or value == refusal.harmless, name
    assert (env["STOWLY_IMAGE_REF"], env["STOWLY_IMAGE_TAG"]) == (f"docker.io/{smoke.HUB}", smoke.OLD_VERSION)
    assert env["STOWLY_UPDATE_REPO_DEFAULT"] == stowly_config.UPDATE_REPO
    found = stowly_config.leftovers(env)
    assert (found.errors, found.unknown, len(found.notes)) == ((), (), 1)
    assert found.obsolete == smoke.LEFTOVER_PASSES[0].obsolete and len(found.obsolete) == 9
    # Die alte Vorlage, Zeile für Zeile: Leer heißt nicht gesetzt, den Rest liest Stowly noch.
    template = Path(__file__).with_name("fixtures").joinpath("env_example_0.6.1.txt").read_text("utf-8")
    assert smoke.TEMPLATE_ENV == tuple(line for line in template.splitlines() if line and line[0] != "#")
    assert stowly_config.leftovers(env_of(smoke.TEMPLATE_ENV)) == stowly_config.Leftovers()
    assert smoke.LEFTOVER_PASSES[1].obsolete == () and not smoke.LEFTOVER_PASSES[1].old_probe


def test_what_stage_four_and_the_counter_test_set_is_refused_by_the_rule_of_the_server() -> None:
    """Die Namen der verweigerten Starts stehen in der Abbruch-Liste des Servers, ihre Werte sind nie die
    harmlosen alten, und jeder Name ergibt genau eine Zeile „Konfigurationsfehler", ohne den Wert. So beginnen
    die Zeilen des Servers, und mit diesen Codes endet sein Start."""
    for names in smoke.REFUSED_STARTS:
        entries = [f"{name}={smoke.refused_value(name)}" for name in names]
        found = stowly_config.leftovers(env_of(entries))
        assert [line.split(" ", 2)[1] for line in found.errors] == sorted(names)
        assert smoke.values_shown("\n".join(found.errors), entries) == []
        for _attempt in range(20):
            assert all(smoke.refused_value(name) != stowly_config.REFUSED[name].harmless for name in names)
    # Stufe 7: ein Name, den 0.6.1 noch las und mit diesem Wert annahm (dieselbe Prüfung wie heute für den
    # Kontakt aus der App); der Kandidat verweigert ihn mit jedem Wert.
    name, value = smoke.COUNTER_ENV.split("=", 1)
    assert (name, value) == ("STOWLY_PUSH_CONTACT", smoke.CONTACT) and stowly_config.push_contact_valid(value)
    assert stowly_config.REFUSED[name].harmless is None and name not in stowly_config.ENVIRONMENT
    (error,) = stowly_config.leftovers({name: value}).errors
    assert error.startswith(f"{smoke.CONFIG_ERROR}{name} gibt es nicht mehr. ")
    assert (smoke.CONFIG_ERROR, smoke.NO_EFFECT, smoke.UNKNOWN) == (
        stowly_config.CONFIG_ERROR,
        stowly_config.NO_EFFECT,
        stowly_config.UNKNOWN,
    )
    assert (smoke.CONFIG_FAILURE, smoke.STARTUP_FAILURE) == (entry.CONFIG_FAILURE, entry.STARTUP_FAILURE)
    # Aus einer Diagnose verschwindet jeder Wert ab vier Zeichen; ein kürzerer stünde auch in anderen Wörtern.
    assert smoke.redacted("Port 34567 und /srv/a, 80", ["STOWLY_PORT=34567", "X=80"]) == (
        "Port <Wert von STOWLY_PORT> und /srv/a, 80"
    )
    # Ein Name ist kein Wert, auch wenn der Wert in ihm steckt; ein leerer Wert zählt nicht.
    assert smoke.values_shown("STOWLY_PORT: 8010", ["STOWLY_PORT=8010", "STOWLY_CSP="]) == ["STOWLY_PORT"]
    assert smoke.values_shown("Konfigurationsfehler: STOWLY_PORT", ["STOWLY_PORT=PORT"]) == []


def test_the_command_of_the_app_is_the_one_the_server_builds() -> None:
    """Den Befehl erwarten die Stufen 5 und 6 von der App und führen ihn in sh und bash aus. Er ist der des
    Servers; Docker liegt darin unter /usr/local/bin wie auf dem NAS, und er legt den Updater genau so an wie
    der Befehl der App von 0.5.1, nur mit dem Image aus ``inspect``."""
    container_id = "ab" * 32
    assert smoke.updater_command(container_id) == command.build(container_id)
    assert smoke.DOCKER_PATH == command.DOCKER == "/usr/local/bin/docker"
    match = SHELL_COMMAND.fullmatch(command.build(container_id))
    assert match is not None
    inspect, remove, create = (shlex.split(part) for part in match.groups())
    assert inspect == [command.DOCKER, "inspect", "--format", "{{.Image}}", container_id]
    assert remove == [command.DOCKER, "rm", "-f", UPDATER]
    assert create == [command.DOCKER, *smoke.updater_run_args("$img", container_id)]
    assert shlex.split(APP_COMMAND.format(id=container_id, image="$img").split("; ", 1)[1]) == create


def test_times_are_read_the_way_the_updater_and_docker_write_them() -> None:
    moment = datetime(2026, 12, 3, 10, 0, 0, 654321, tzinfo=UTC)
    assert smoke.parse_stamp(updater_run.stamp(moment)) == moment.replace(microsecond=0)
    assert smoke.parse_stamp("2026-12-03T10:00:00.123456789Z") == datetime(2026, 12, 3, 10, tzinfo=UTC)
    assert smoke.parse_stamp(NEVER) == datetime(1, 1, 1, tzinfo=UTC)
    for wrong in ("", None, NEVER[:-1], "2026-12-03 10:00:00Z", "2026-12-03T10:00:00+01:00"):
        assert smoke.parse_stamp(wrong) is None


# --- Alle Stufen von Anfang bis Ende ---------------------------------------------------------------
#
# Gegen die Nachbildung (``Bench``): der echte Server, seine echte Probe, die echte Regel für die Umgebung und
# der echte Updater, wo immer es geht. Zu jeder Stufe der Weg, der gelingen muss, und Abwege, an denen sie Rot
# melden muss; jeder Abweg ändert genau eine Stelle am Image, am Code des Servers oder an der Nachbildung.


def test_all_stages_pass_and_leave_nothing_behind(
    bench: Bench, compose_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Der Lauf des Jobs "image": alle sieben Stufen. Bestanden ist er nur ohne jede Annotation außer dem
    Hinweis am Ende; der passt in eine Annotation und nennt je Stufe die Zahlen und, was die wichtigen
    Prüfungen gemessen haben. Danach ist alles weg, was der Lauf angelegt hat; was anderen gehört, hat er nie
    genannt."""
    bench.stranger("nachbar")
    bench.volumes["nachbar-data"] = tmp_path / "nachbar-data"
    bench.volumes["nachbar-data"].mkdir()
    bench.networks.add("nachbar_default")
    bench.images["sha256:" + "f" * 64] = {"Id": "sha256:" + "f" * 64, "RepoTags": ["nachbar:1"], "Config": {}}
    run = new_run(bench, compose_file)
    code = smoke.execute(run, list(smoke.STAGES))
    out, elsewhere = run.out.getvalue(), capsys.readouterr()
    assert code == 0, out
    assert annotations(out, "error") == [] and annotations(out, "warning") == []
    (notice,) = annotations(out, "notice")
    shown = decoded(notice)
    assert out.splitlines()[-1] == notice and len(shown) <= smoke.ANNOTATION_MAX
    assert_no_commands_but(out, "notice")
    lines = shown.split("\n")
    counts = {1: 10, 2: 28, 3: 21, 4: 10, 5: 82, 6: 10, 7: 32}
    assert list(smoke.STAGES) == list(counts) and len(lines) == len(counts) + 1
    for line, (number, stage) in zip(lines, smoke.STAGES.items(), strict=False):
        assert line.startswith(
            f"Stufe {number} ({stage.title}): {counts[number]} von {counts[number]} Prüfungen bestanden in "
        ), line
    assert lines[-1].startswith("Gesamt ") and lines[-1].endswith(
        "Docker 28.0.4 (Engine API 1.48, Speicher overlay2)."
    )
    # Was die wichtigen Prüfungen gemessen haben, steht auch im gekürzten Hinweis.
    for number, measured in (
        (1, "; healthy (nach 6 s); "),
        (1, "; Probe im Container antwortet schnell (höchstens 0.4 s, mit docker exec)."),
        (3, " / das Log nennt die Reste (9 Namen) / "),
        (5, ": 0.7.0 ist healthy (nach 6 s); Update endet mit done (nach 20 s); "),
        (6, "; keine Datei update/updater (nach 35 s); "),
        (7, "127.0.0.1: 0.6.1 ist healthy (nach 6 s) / Update endet mit failed (nach 130 s) / "),
        (7, f"{COUNTER_NAME}: 0.6.1 ist healthy (nach 6 s) / Update endet mit failed (nach 200 s) / "),
    ):
        assert measured in lines[number - 1], (number, measured)

    # Vier Updates: zwei in Stufe 5, die gelingen müssen, und die beiden Gegenproben in Stufe 7.
    assert [request["version"] for request in bench.requests] == ["99.0.0", "99.1.0", "99.2.0", "99.0.0"]
    derived = dict(bench.pushed)[f"{bench.site.repository}:{smoke.DERIVED_VERSION}"]
    # Kein Testwert in einer Ausgabe, auch keiner der Werte, an denen Stufe 4 den Start scheitern sieht.
    values = run.mask.values
    assert len(values) >= 9 and all(len(value) >= 20 for value in values)
    assert not any(value in out + elsewhere.out + elsewhere.err for value in values)
    refused = [
        item.split("=", 1)[1]
        for call in bench.called("run", "--detach", "--name", smoke.REFUSER)
        for item in env_options(call)
    ]
    assert len(refused) == sum(map(len, smoke.REFUSED_STARTS)) == 4 and not any(
        value in out for value in refused
    )

    # Nichts bleibt: keine Container, kein Volume, kein Netz, kein vergebener Name, kein abgeleitetes Image,
    # kein Ordner. Was anderen gehört, steht noch da, und kein Aufruf hat es genannt.
    assert list(bench.containers) == ["nachbar"] and list(bench.volumes) == ["nachbar-data"]
    assert bench.networks == {"bridge", "host", "none", "nachbar_default"}
    assert bench.tags() == {
        CANDIDATE,
        f"{smoke.RELEASED}:0.7.0",
        f"{smoke.RELEASED}:0.6.1",
        f"{smoke.RELEASED}:0.5.1",
        smoke.REGISTRY_IMAGE,
        "nachbar:1",
    }
    assert (
        set(bench.images) == {"sha256:" + letter * 64 for letter in "c765ef"} and derived not in bench.images
    )
    assert not [call for call in bench.calls if any("nachbar" in part for part in call)]
    assert list((tmp_path / "tmp").iterdir()) == []
    assert out.count("Alles entfernt, was der Lauf angelegt hat.") == len(smoke.STAGES)


def test_both_stages_pass_and_leave_nothing_behind(
    bench: Bench, compose_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Die Stufen 2 und 5, die es vor Runde 1 allein gab: Compose und der Weg des Anwenders. Zu Stufe 5 gehören
    seitdem der Befehl der App in sh und bash, ein zweites Update durch den neuen Updater und der Weg zurück
    auf die Version beim Anwender (0.7.0); 0.6.1 lädt Stufe 5 nicht."""
    run = new_run(bench, compose_file)
    code = smoke.execute(run, [2, 5])
    out, elsewhere = run.out.getvalue(), capsys.readouterr()
    assert code == 0, out
    assert annotations(out, "error") == [] and annotations(out, "warning") == []
    (notice,) = annotations(out, "notice")
    assert out.splitlines()[-1] == notice and len(decoded(notice)) <= smoke.ANNOTATION_MAX
    summary = decoded(notice).split("\n")
    assert summary[0].startswith("Stufe 2 (Compose): 28 von 28 Prüfungen bestanden in ")
    assert summary[1].startswith("Stufe 5 (Dein Weg, mit echten Teilen): 82 von 82 Prüfungen bestanden in ")
    assert summary[2].endswith("Docker 28.0.4 (Engine API 1.48, Speicher overlay2).")
    assert_no_commands_but(out, "notice")

    # Compose lud nie nach, und es lief immer der Kandidat.
    ups = [call for call in bench.called("compose") if "up" in call]
    assert len(ups) == 3 and all(call[-2:] == ("--pull", "never") for call in ups)
    assert bench.called("pull") == [
        ("pull", smoke.REGISTRY_IMAGE),
        ("pull", f"{smoke.RELEASED}:0.7.0"),
        ("pull", f"{smoke.RELEASED}:0.5.1"),
    ]
    # Im Hinweis von Stufe 2 alle Prüfungen, die wichtigen mit dem, was sie gemessen haben; von Stufe 5 nur die
    # wichtigen. Im Log steht jede mit allem, was sie gemessen hat.
    assert summary[0].split(". Bestanden: ")[1].startswith("docker compose ist da; Compose-Datei passt")
    assert "; es läuft der Kandidat (Image-ID); healthy (nach 6 s); " in summary[0]
    assert "; wieder der Kandidat (Image-ID); wieder healthy (nach 6 s); " in summary[0]
    assert (
        "; Härtung: up ohne Nachladen / es läuft der Kandidat (Image-ID) / die Zeilen wirken / " in summary[0]
    )
    assert summary[1].endswith(
        " Bestanden unter anderem: 0.7.0 ist healthy (nach 6 s); Update endet mit done (nach 20 s); Kandidat "
        "ist healthy (nach 0 s); zweites Update: Update endet mit done (nach 20 s) / Kandidat ist healthy (nach "
        "0 s); zurück auf 0.7.0: healthy (nach 6 s)."
    )
    assert "\n  ok     docker compose ist da (2.38.2)\n" in out
    assert "\n  ok     es läuft das veröffentlichte 0.7.0 (Image-ID) (sha256:777777777777)\n" in out
    assert "\n  ok     danach läuft der Kandidat (Image-ID) (sha256:cccccccccccc)\n" in out
    assert "\n  ok     zurück auf 0.7.0: es läuft 0.7.0 (Image-ID) (sha256:777777777777)\n" in out
    # Die Prüfungen nennen die Version, von der Stufe 5 ausgeht.
    for name in (
        f"der Updater liest {smoke.RUNNING_VERSION} als laufende Version",
        f"{smoke.RUNNING_VERSION} und Kandidat (als {smoke.NEW_VERSION}) in der Registry",
        f"Container wie aus DSM angelegt ({smoke.RUNNING_VERSION})",
        f"{smoke.RUNNING_VERSION} meldet sich, noch ohne Passwort",
    ):
        assert f"\n  ok     {name}\n" in out, name
    # Den Updater beim Anwender legte der alte Befehl der App an, der das Image mit festem Namen nennt.
    assert (
        f"\n  ok     Updater aus {smoke.UPDATER_VERSION} angelegt, mit dem alten Befehl der App (fester "
        "Image-Name) (" in out
    )
    # Am Container wie aus DSM die fünf Variablen des Images ausdrücklich; der Rest steht getrennt dahinter.
    assert (
        ":/data:rw (5 Variablen des Images ausdrücklich, STOWLY_IMAGE_TAG=0.4.0) "
        f"{bench.site.repository}:0.7.0\n" in out
    )

    # Beide Seiten des ersten Updates und der Kandidat für das zweite lagen in der Registry des Laufs (die mit
    # ihrem Container wieder leer ist); die Anforderungen schrieb der Code des Servers.
    assert bench.pushed == [
        (f"{bench.site.repository}:0.7.0", "sha256:" + "7" * 64),
        (f"{bench.site.repository}:99.0.0", "sha256:" + "c" * 64),
        (f"{bench.site.repository}:99.1.0", "sha256:" + "c" * 64),
    ]
    assert bench.registry == {}
    assert [(request["version"], request["device"]) for request in bench.requests] == [
        ("99.0.0", "Image-Test"),
        ("99.1.0", "Image-Test"),
    ]
    # Am Klon klebt nur der Rest, nach jedem Update; alles Eingerichtete gilt weiter.
    for label in ("", "zweites Update: "):
        assert f"\n  ok     {label}Rest STOWLY_IMAGE_TAG=0.4.0 klebt\n" in out
        assert (
            f"\n  ok     {label}sonst kommt alles vom Kandidaten (Befehl, Probe, Umgebung, Labels)\n" in out
        )
        assert all(f"\n  ok     {label}gilt weiter: {area}\n" in out for area in smoke.AREAS)
    assert all(f"\n  ok     eingerichtet: {area}\n" in out for area in smoke.AREAS)

    # Kein Testwert in einer Ausgabe oder einem Aufruf: zwei Passwörter, Geräte-Tokens, der Schlüssel der
    # Sicherung, der Token für Home Assistant, der Sensor-Token und der API-Schlüssel.
    values = run.mask.values
    assert len(values) >= 9 and all(len(value) >= 20 for value in values)
    assert not any(value in out + elsewhere.out + elsewhere.err for value in values)
    assert not any(value in " ".join(call) for call in bench.calls for value in values)

    # Nichts bleibt, und beim Aufräumen geht der Updater zuerst: Er soll nichts mehr anlegen, während der Rest
    # verschwindet.
    assert bench.containers == {} and bench.volumes == {} and bench.networks == {"bridge", "host", "none"}
    assert bench.tags() == {
        CANDIDATE,
        f"{smoke.RELEASED}:0.7.0",
        f"{smoke.RELEASED}:0.5.1",
        smoke.REGISTRY_IMAGE,
    }
    assert list((tmp_path / "tmp").iterdir()) == []
    assert out.count("Alles entfernt, was der Lauf angelegt hat.") == 2
    start = bench.calls.index(("rm", "--force", "--volumes", UPDATER))
    removed = [call[-1] for call in bench.calls[start:] if call[0] == "rm"]
    assert removed[0] == UPDATER and {SERVER, PREVIOUS, smoke.REGISTRY} <= set(removed[1:])


def test_stage_one_reads_the_image_and_starts_it_with_nothing_but_the_ports(
    bench: Bench, compose_file: Path
) -> None:
    """Stufe 1 für sich (Fall a: Nichts klebt). ``--check`` und der Start laufen durch ``main`` mit dem Ort des
    Images; der Start bekommt nur die Ports, keine Variable und kein Argument. Die Probe ruft der Lauf dreimal
    im Container auf."""
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [1]), run.out.getvalue()
    assert code == 0, out
    site = bench.site
    assert bench.called("run") == [
        (
            "run",
            "--rm",
            "--name",
            smoke.CHECKER,
            "--network",
            "none",
            CANDIDATE,
            "python",
            "-m",
            "stowly",
            "--check",
        ),
        (
            *("run", "--detach", "--name", SERVER),
            *("--publish", f"{site.http_port}:8010", "--publish", f"{site.https_port}:8443", CANDIDATE),
        ),
    ]
    assert bench.called("exec") == [("exec", SERVER, *smoke.PROBE[1:])] * smoke.PROBE_RUNS
    (notice,) = annotations(out, "notice")
    assert decoded(notice).startswith("Stufe 1 (Abbild): 10 von 10 Prüfungen bestanden in ")
    assert "; Probe im Container antwortet schnell (höchstens 0.4 s, mit docker exec)." in decoded(notice)
    assert bench.containers == {} and bench.tags() == {CANDIDATE}


def test_stage_three_starts_the_candidate_with_what_can_stick_from_0_6_1(
    bench: Bench, compose_file: Path
) -> None:
    """Stufe 3 für sich (Fall c: Alles klebt). Am ersten Container stehen die 13 Werte von 0.6.1, sein Befehl
    und seine Probe mit ihren Zeiten, am zweiten die Zeilen der alten Vorlage. Beide werden healthy; im Log des
    Laufs stehen von beiden nur die Namen."""
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [3]), run.out.getvalue()
    assert code == 0, out
    first, second = bench.called("run", "--detach", "--name", SERVER)
    assert env_options(first) == list(smoke.OLD_ENV) and env_options(second) == list(smoke.TEMPLATE_ENV)
    assert first[-4:] == (CANDIDATE, *smoke.IMAGE_CMD) and second[-1] == CANDIDATE
    assert list(first[first.index("--health-cmd") : -4]) == smoke.health_flags(smoke.OLD_PROBE)
    assert "--health-cmd" not in second
    assert "(13 Variablen: PYTHONDONTWRITEBYTECODE, PYTHONUNBUFFERED, " in out
    assert "=0.0.0.0" not in out and "STOWLY_PORT=" not in out and "Europe/Berlin" not in out
    (notice,) = annotations(out, "notice")
    assert " / das Log nennt die Reste (9 Namen) / " in decoded(notice)
    assert bench.containers == {} and bench.volumes == {} and bench.tags() == {CANDIDATE}


def test_stage_four_starts_with_names_of_the_refusal_list_and_shows_only_the_names(
    bench: Bench, compose_file: Path, tmp_path: Path
) -> None:
    """Stufe 4 für sich: vier Starts ohne Netz und ohne Ports, drei mit Namen der Abbruch-Liste (darunter einer,
    den es nur noch in der App gibt), einer mit einem leeren Ordner über der Web-App. Die Werte entstehen im
    Lauf, sind nie die harmlosen alten und stehen in keiner Ausgabe."""
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [4]), run.out.getvalue()
    assert code == 0, out
    starts = bench.called("run", "--detach", "--name", smoke.REFUSER)
    assert len(starts) == 4 and all(call[4:6] == ("--network", "none") for call in starts)
    assert [smoke.env_names(env_options(call)) for call in starts] == [*map(list, smoke.REFUSED_STARTS), []]
    assert ("STOWLY_BACKUP_RECIPIENTS",) in smoke.REFUSED_STARTS
    for item in (item for call in starts[:-1] for item in env_options(call)):
        name, value = item.split("=", 1)
        assert value != stowly_config.REFUSED[name].harmless and value not in out
    assert "--env STOWLY_PORT=… --env STOWLY_DATA_DIR=… stowly:kandidat" in out
    assert "--env STOWLY_BACKUP_RECIPIENTS=… stowly:kandidat" in out
    folder = starts[-1][starts[-1].index("--volume") + 1]
    assert folder.endswith(":/app/web:ro") and "stowly-image-test-leer-" in folder
    assert bench.containers == {} and list((tmp_path / "tmp").iterdir()) == []


def test_stage_five_goes_on_with_the_command_of_the_app_a_second_update_and_the_way_back(
    bench: Bench, compose_file: Path
) -> None:
    """Stufe 5 nach dem ersten Update: Den Befehl, den die App jetzt zeigt, führt der Lauf in sh und in bash
    aus; jedes Mal ersetzt er den Updater aus 0.5.1 durch einen aus dem Image, das in ``stowly`` läuft. Dann
    ein zweites Update (Fall b: Nur der Rest klebt), zuletzt der Weg zurück auf 0.7.0 mit demselben Ordner.
    Auf ihm startet 0.7.0 erst, nachdem ein Wegwerf-Container die Kopie des Updaters von vor dem ersten
    Update zurückgelegt hat; die Datenbank des Kandidaten verweigert es."""
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 0, out
    assert [binary for binary, _line in bench.shells] == list(smoke.SHELLS)
    (line,) = {line for _binary, line in bench.shells}
    match = SHELL_COMMAND.fullmatch(line)
    assert match is not None
    server_id = match.group(1).split()[-1]
    assert line == smoke.updater_command(server_id) == command.build(server_id)
    updaters = bench.called("run", "-d", "--name", UPDATER)
    assert [call[-4] for call in updaters] == [f"docker.io/{smoke.HUB}:0.5.1", *["sha256:" + "c" * 64] * 2]
    assert [request["version"] for request in bench.requests] == [smoke.NEW_VERSION, smoke.NEXT_VERSION]
    # Zurück auf 0.7.0: mit dem veröffentlichten Image und dem Ordner des ersten Containers.
    first, last = bench.called("run", "--detach", "--name", SERVER)
    assert (first[-1], last[-1]) == (f"{bench.site.repository}:0.7.0", f"{smoke.RELEASED}:0.7.0")
    (volume,) = [part for part in first if part.endswith(":/data:rw")]
    assert [part for part in last if part.endswith(":/data:rw")] == [volume]
    # Zwischen dem Löschen des Kandidaten und dem Start von 0.7.0 der Wegwerf-Container: aus demselben Image,
    # als root, ohne Netz, nur mit diesem Ordner.
    (put_back,) = bench.called("run", "--rm", "--user", "0:0", "--network", "none")
    assert put_back == (
        *("run", "--rm", "--user", "0:0", "--network", "none", "--volume", volume, f"{smoke.RELEASED}:0.7.0"),
        *("python", "-I", "-c", smoke.RESTORE_CODE, "/data", smoke.RUNNING_VERSION),
    )
    at = bench.calls.index(put_back)
    assert bench.calls[at - 1] == ("rm", "--force", "--volumes", SERVER) and bench.calls[at + 1] == last
    assert re.search(
        r"\n  ok     zurück auf 0\.7\.0: Datenbank von vor dem Update zurückgelegt "
        r"\(before-0\.7\.0-[0-9]{8}T[0-9]{6}Z\.sqlite3\)\n",
        out,
    )
    assert "\n  ok     zurück auf 0.7.0: healthy (nach 6 s)\n" in out
    assert "\n  ok     zurück auf 0.7.0: Anmeldung mit dem Passwort gilt noch\n" in out


def test_without_putting_the_copy_back_0_7_0_refuses_the_database_of_the_candidate(
    bench: Bench, compose_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Die Gegenprobe: Ohne das Zurücklegen startet 0.7.0 auf der Datenbank des Kandidaten. Die kennt eine
    Migration mehr; 0.7.0 verweigert den Start mit Exit-Code 1, und Docker startet es immer wieder neu. So
    scheitert Stufe 5 mit dem echten Image von 0.7.0; der Prüfstand blieb grün, solange seine veröffentlichten
    Versionen jede Migration kannten."""
    monkeypatch.setattr(smoke, "restore_database", lambda *_args: True)
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 1, out
    (error,) = [decoded(found) for found in annotations(out, "error")]
    assert error.startswith(
        "zurück auf 0.7.0: healthy. Erwartet: healthy nach höchstens 180 s. Gekommen: von Docker 1-mal neu "
        "gestartet (restarting) nach 0 s\nstowly: restarting, Exit-Code 1, 1-mal neu gestartet, Image "
        "sha256:777777777777\n"
    ), error
    known = RELEASED_MIGRATIONS[smoke.RUNNING_VERSION]
    assert SCHEMA_REFUSED.format(found=len(stowly_db.list_migrations()), known=known) in error
    assert bench.called("run", "--rm", "--user", "0:0", "--network", "none") == []
    (notice,) = annotations(out, "notice")
    assert "; gescheitert: zurück auf 0.7.0: healthy" in decoded(notice)
    assert bench.containers == {} and "Alles entfernt, was der Lauf angelegt hat." in out


def test_without_a_copy_from_before_the_first_update_the_way_back_ends_before_0_7_0_starts(
    bench: Bench, compose_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fehlt die Kopie von vor dem ersten Update (etwa von Hand gelöscht), scheitert das Zurücklegen mit
    einer klaren Meldung: was gesucht wurde und was in update/ liegt. Die Kopie vom zweiten Update zählt
    nicht; sie hat schon das Schema des Kandidaten. Ein Container aus 0.7.0 entsteht dann nicht mehr."""
    restore = smoke.restore_database

    def without_the_copy(run: Any, s: Any, released: Any, data: Path, label: str) -> bool:
        for found in (data / "update").glob(f"before-{released.version}-*"):
            found.unlink()
        return restore(run, s, released, data, label)

    monkeypatch.setattr(smoke, "restore_database", without_the_copy)
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 1, out
    (error,) = [decoded(found) for found in annotations(out, "error")]
    assert re.fullmatch(
        r"zurück auf 0\.7\.0: Datenbank von vor dem Update zurückgelegt\. Erwartet: die neueste "
        r"update/before-0\.7\.0-<Zeit>\.sqlite3 des Updaters als stowly\.sqlite3, samt ihrer -wal und -shm "
        r"\(docker run endet mit 0\)\. Gekommen: Exit-Code 1: Keine Kopie update/before-0\.7\.0-<Zeit>\.sqlite3; "
        rf"in update/ liegen: before-{re.escape(__version__)}-[0-9]{{8}}T[0-9]{{6}}Z\.sqlite3, log, state, "
        "updater",
        error,
    ), error
    # Der Weg zurück endet dort: Aus 0.7.0 entstand nur der erste Container, nach dem Löschen keiner mehr.
    (first,) = bench.called("run", "--detach", "--name", SERVER)
    assert first[-1] == f"{bench.site.repository}:0.7.0"
    assert "zurück auf 0.7.0: Container aus dem veröffentlichten 0.7.0 angelegt" not in out
    assert bench.containers == {} and "Alles entfernt, was der Lauf angelegt hat." in out


def test_stage_six_runs_the_command_of_the_app_next_to_compose_and_the_updater_keeps_quiet(
    bench: Bench, compose_file: Path
) -> None:
    """Stufe 6 für sich: Neben dem Container aus Docker Compose legt der Befehl der App den Updater an. Der echte
    Updater erkennt das Ziel an dem Label, das Compose setzt, und meldet sich nicht."""
    assert updater_run.COMPOSE_LABEL == COMPOSE_PROJECT_LABEL
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [6]), run.out.getvalue()
    assert code == 0, out
    ((binary, line),) = bench.shells
    match = SHELL_COMMAND.fullmatch(line)
    assert binary == "sh" and match is not None
    assert line == smoke.updater_command(match.group(1).split()[-1])
    (notice,) = annotations(out, "notice")
    assert (
        decoded(notice)
        .split("\n")[0]
        .endswith(
            "; der Befehl der App legt den Updater an; keine Datei update/updater (nach 35 s); der Updater läuft "
            "weiter; die App zeigt keinen „Updater bereit“."
        )
    )
    assert bench.containers == {} and bench.volumes == {} and bench.tags() == {CANDIDATE}


def test_stage_seven_lets_both_counter_updates_fail_and_0_6_1_runs_on(
    bench: Bench, compose_file: Path
) -> None:
    """Stufe 7 für sich: Das abgeleitete Image lauscht nur an 127.0.0.1; die alte Probe fände es gesund, die
    des Images nicht, und das Update scheitert. Mit ``STOWLY_PUSH_CONTACT`` am Container startet 0.6.1, der
    Kandidat aber nicht, und der Grund steht im Log. Beide Male läuft danach derselbe Container mit 0.6.1."""
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [7]), run.out.getvalue()
    assert code == 0, out
    repository = bench.site.repository
    assert bench.called("commit") == [
        (
            *("commit", "--change", f"CMD {json.dumps(list(smoke.DERIVED_CMD))}"),
            *(smoke.DERIVER, f"{repository}:{smoke.DERIVED_VERSION}"),
        )
    ]
    derived = dict(bench.pushed)[f"{repository}:{smoke.DERIVED_VERSION}"]
    assert [request["version"] for request in bench.requests] == [smoke.DERIVED_VERSION, smoke.NEW_VERSION]
    assert re.search(
        r"\n  ok     127\.0\.0\.1: die Probe des Images ist es nicht \(Nicht gesund: Unter 172\.17\.0\.[0-9]+:8010 "
        r"antwortet Stowly nicht \([^)]*Connection refused[^)]*\)\.\)\n",
        out,
    ), out
    assert re.search(rf"\n  ok     {COUNTER_NAME}: das Log nennt den Grund \(.*Log.*\)\n", out), out
    # Gesetzt ist sie am Container wie aus DSM, mit 0.6.1.
    assert [call for call in bench.called("run", "--detach", "--name", SERVER) if smoke.COUNTER_ENV in call]
    # Die Prüfungen nennen die Version, von der beide Gegenproben ausgehen.
    assert f"\n  ok     {smoke.OLD_VERSION} in der Registry\n" in out
    for label in ("127.0.0.1: ", f"{COUNTER_NAME}: "):
        assert f"\n  ok     {label}{smoke.OLD_VERSION} läuft wieder (derselbe Container)\n" in out, label
    # Am Container wie aus DSM die 18 Variablen des Images ausdrücklich, darunter der Rest mit seinem Wert.
    assert out.count(":/data:rw (18 Variablen des Images ausdrücklich, STOWLY_IMAGE_TAG=0.4.0) ") == 1
    assert (
        f":/data:rw (18 Variablen des Images ausdrücklich, STOWLY_IMAGE_TAG=0.4.0, {smoke.COUNTER_ENV}) "
        in out
    )
    (notice,) = annotations(out, "notice")
    assert decoded(notice).startswith("Stufe 7 (Gegenproben): 32 von 32 Prüfungen bestanden in ")
    # Das abgeleitete Image ist danach ganz weg; die geladenen bleiben unter ihrem Namen.
    assert derived not in bench.images and bench.containers == {} and bench.volumes == {}
    assert bench.tags() == {
        CANDIDATE,
        f"{smoke.RELEASED}:0.6.1",
        f"{smoke.RELEASED}:0.5.1",
        smoke.REGISTRY_IMAGE,
    }


def test_stage_seven_from_the_version_at_the_user_fails_before_the_counter_update(
    bench: Bench, compose_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gegenprobe zum Ausgangspunkt der Stufe 7: Lädt sie statt ``OLD_VERSION`` die Version beim Anwender
    (``RUNNING_VERSION``), wird der Container wie aus DSM mit ``STOWLY_PUSH_CONTACT`` nie healthy. Ab 0.7.0
    beendet ein Name der Abbruch-Liste den Start mit Exit-Code 2, und Docker startet ihn immer wieder neu; zum
    Update, das scheitern soll, kommt es gar nicht. Hielte die Nachbildung 0.7.0 für so nachsichtig wie 0.6.1,
    liefe die Stufe auch so durch."""
    monkeypatch.setattr(smoke, "OLD_VERSION", smoke.RUNNING_VERSION)
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [7]), run.out.getvalue()
    assert code == 1, out
    label, version = f"{COUNTER_NAME}: ", smoke.RUNNING_VERSION
    (error,) = annotations(out, "error")
    shown = decoded(error)
    assert shown.startswith(
        f"{label}{version} ist healthy. Erwartet: healthy nach höchstens 180 s. Gekommen: von Docker "
        "1-mal neu gestartet (restarting) "
    ), shown
    assert f"\n{SERVER}: restarting, Exit-Code {entry.CONFIG_FAILURE}, 1-mal neu gestartet, " in shown
    assert f"\n{stowly_config.CONFIG_ERROR}{COUNTER_NAME} gibt es nicht mehr. " in shown
    # Bis dahin wie von 0.6.1 aus: die Registry, die andere Gegenprobe und der Container selbst.
    assert f"\n  ok     {version} in der Registry\n" in out
    assert f"\n  ok     127.0.0.1: {version} läuft wieder (derselbe Container)\n" in out
    assert f"\n  ok     {label}Container wie aus DSM angelegt ({version})\n" in out
    # Ein Update fordert nur die andere Gegenprobe an; danach ist alles weg.
    assert [request["version"] for request in bench.requests] == [smoke.DERIVED_VERSION]
    assert bench.containers == {} and "Alles entfernt, was der Lauf angelegt hat." in out


# Die Abwege: Jeder ändert eine Stelle, und die Stufe meldet Rot, an den Prüfungen, die es merken.


def image_like_0_6_1(bench: Bench, _patch: pytest.MonkeyPatch) -> None:
    """Das Image setzt wieder eine eigene Variable und fragt mit der Probe von 0.6.1."""
    config = bench.images["sha256:" + "c" * 64]["Config"]
    config["Env"] = [*config["Env"], "STOWLY_PORT=8010"]
    config["Healthcheck"] = {"Test": list(smoke.OLD_PROBE), **smoke.PROBE_TIMES}


def probe_of_0_6_1(bench: Bench, _patch: pytest.MonkeyPatch) -> None:
    """Das Image fragt mit der Probe von 0.6.1, sonst ist es der Kandidat."""
    bench.images["sha256:" + "c" * 64]["Config"]["Healthcheck"] = {
        "Test": list(smoke.OLD_PROBE),
        **smoke.PROBE_TIMES,
    }


def slow_probe(bench: Bench, _patch: pytest.MonkeyPatch) -> None:
    bench.probe_seconds = 3.5


def without_pi_bundle(bench: Bench, _patch: pytest.MonkeyPatch) -> None:
    bench.bundle.unlink()


def no_line_for_leftovers(_bench: Bench, patch: pytest.MonkeyPatch) -> None:
    patch.setattr(stowly_config.Leftovers, "notes", property(lambda _found: ()))


def says_the_value_of(name: str) -> Callable[[Bench, pytest.MonkeyPatch], None]:
    """Der Start hängt an jede Zeile zur Umgebung den Wert von ``name``: was nie geschehen darf."""

    def change(_bench: Bench, patch: pytest.MonkeyPatch) -> None:
        def say(line: str) -> None:
            print(f"{line} [{os.environ.get(name, '')}]", file=sys.stderr, flush=True)

        patch.setattr(entry, "_say", say)

    return change


def refused_without_harmless_value(_bench: Bench, patch: pytest.MonkeyPatch) -> None:
    patch.setitem(stowly_config.REFUSED, "STOWLY_PORT", stowly_config.Refusal("Die Zeile löschen."))


def not_refused(name: str) -> Callable[[Bench, pytest.MonkeyPatch], None]:
    def change(_bench: Bench, patch: pytest.MonkeyPatch) -> None:
        patch.delitem(stowly_config.REFUSED, name)

    return change


def only_the_first_error(_bench: Bench, patch: pytest.MonkeyPatch) -> None:
    patch.setattr(
        stowly_config.Leftovers,
        "errors",
        property(lambda found: tuple(stowly_config.CONFIG_ERROR + line for line in found.refused[:1])),
    )


def installation_not_checked(_bench: Bench, patch: pytest.MonkeyPatch) -> None:
    patch.setattr(entry, "incomplete", lambda _settings: None)


def no_docker_under_usr_local(bench: Bench, _patch: pytest.MonkeyPatch) -> None:
    bench.docker_path_missing = True


def second_update_fails(bench: Bench, _patch: pytest.MonkeyPatch) -> None:
    bench.update_outcomes = ["done", "failed"]


def command_of_0_5_1(_bench: Bench, patch: pytest.MonkeyPatch) -> None:
    """Die App zeigt den Befehl wie bis 0.6.1: mit einem festen Image statt dem aus ``inspect``."""

    def build(container_id: str) -> str:
        return APP_COMMAND.format(id=container_id, image=f"docker.io/{smoke.HUB}:9.9.9")

    patch.setattr(command, "build", build)


def compose_not_recognized(_bench: Bench, patch: pytest.MonkeyPatch) -> None:
    patch.setattr(updater_run, "COMPOSE_LABEL", "org.example.kein-compose")


LEFTOVERS = ", ".join(smoke.LEFTOVER_PASSES[0].obsolete)
REFUSED_BOTH = "Konfigurationsfehler: STOWLY_PORT … | Konfigurationsfehler: STOWLY_DATA_DIR …"


@pytest.mark.parametrize(
    ("stage", "change", "errors", "shown"),
    [
        pytest.param(
            1,
            image_like_0_6_1,
            [
                "keine eigene Umgebung. Erwartet: genau die Variablen des Basis-Images: PATH, LANG, GPG_KEY, "
                "PYTHON_VERSION, PYTHON_SHA256. Gekommen: dazu STOWLY_PORT",
                'Probe: python -m stowly.healthcheck, Zeiten wie in 0.6.1. Erwartet: ["CMD", "python", "-m", '
                '"stowly.healthcheck"], Interval 30 s, Timeout 5 s, StartPeriod 20 s, Retries 3. Gekommen: ["CMD", '
                '"python", "-c", ',
                "kein Wort zur Umgebung im Log. Erwartet: keine Zeile „Ohne Wirkung“, „Unbekannt“ oder "
                "„Konfigurationsfehler“. Gekommen: Ohne Wirkung, nichts zu tun: STOWLY_PORT",
            ],
            "",
            id="1-image-like-0.6.1",
        ),
        pytest.param(
            1,
            slow_probe,
            [
                "Probe im Container antwortet schnell. Erwartet: 3-mal Exit-Code 0, jede in weniger als 3 s (mit "
                "docker exec). Gekommen: 3.5 s, 3.5 s, 3.5 s"
            ],
            "stowly: healthy, Image sha256:cccccccccccc",
            id="1-slow-probe",
        ),
        pytest.param(
            1,
            without_pi_bundle,
            [
                "python -m stowly --check im Image endet mit 0. Erwartet: Exit-Code 0: Web-App und Pi-Paket liegen "
                "im Image. Gekommen: Exit-Code 3: Die Installation ist unvollständig: Es fehlt das Paket für den "
                "Raspberry Pi (",
                "healthy. Erwartet: healthy nach höchstens 180 s. Gekommen: exited nach 0 s",
            ],
            "\nstowly: exited, Exit-Code 3, Image sha256:cccccccccccc\n",
            id="1-without-pi-bundle",
        ),
        pytest.param(
            3,
            no_line_for_leftovers,
            [
                "alles klebt: das Log nennt die Reste. Erwartet: genau eine Zeile zur Umgebung: Ohne Wirkung, "
                f"nichts zu tun: {LEFTOVERS} (…). Gekommen: keine Zeile zur Umgebung"
            ],
            "",
            id="3-no-line-for-leftovers",
        ),
        pytest.param(
            3,
            says_the_value_of("STOWLY_WEB_DIR"),
            [
                "alles klebt: kein Wert im Log. Erwartet: die Zeilen zur Umgebung nennen nur Namen. Gekommen: der "
                "Wert von STOWLY_WEB_DIR steht darin"
            ],
            "",
            id="3-value-in-the-log",
        ),
        pytest.param(
            3,
            refused_without_harmless_value,
            [
                "alles klebt: healthy. Erwartet: healthy nach höchstens 180 s. Gekommen: exited nach 0 s",
                "alles klebt: das Log nennt die Reste. Erwartet: genau eine Zeile zur Umgebung: ",
            ],
            "| Konfigurationsfehler: STOWLY_PORT",
            id="3-old-value-refused",
        ),
        pytest.param(
            4,
            not_refused("STOWLY_PORT"),
            [
                "STOWLY_PORT: endet mit Exit-Code 2. Erwartet: Exit-Code 2 nach höchstens 60 s. Gekommen: healthy "
                "nach 6 s",
                "STOWLY_PORT: je Name eine Zeile „Konfigurationsfehler“. Erwartet: Konfigurationsfehler: STOWLY_PORT "
                "…. Gekommen: Unbekannt, ohne Wirkung: STOWLY_PORT",
                f"STOWLY_PORT und STOWLY_DATA_DIR: je Name eine Zeile „Konfigurationsfehler“. Erwartet: {REFUSED_BOTH}"
                ". Gekommen: Unbekannt, ohne Wirkung: STOWLY_PORT | Konfigurationsfehler: STOWLY_DATA_DIR",
            ],
            "",
            id="4-port-not-refused",
        ),
        pytest.param(
            4,
            only_the_first_error,
            [
                f"STOWLY_PORT und STOWLY_DATA_DIR: je Name eine Zeile „Konfigurationsfehler“. Erwartet: {REFUSED_BOTH}"
                ". Gekommen: Konfigurationsfehler: STOWLY_DATA_DIR"
            ],
            "",
            id="4-only-the-first-error",
        ),
        pytest.param(
            4,
            installation_not_checked,
            [
                "ohne Web-App: endet mit Exit-Code 3. Erwartet: Exit-Code 3: Ein leerer Ordner über /app/web ist "
                "keine vollständige Installation. Gekommen: healthy nach 6 s"
            ],
            "",
            id="4-installation-not-checked",
        ),
        pytest.param(
            4,
            says_the_value_of("STOWLY_PORT"),
            [
                "STOWLY_PORT: kein Wert im Log. Erwartet: das Log nennt die Namen, nie ihren Wert. Gekommen: der Wert "
                "von STOWLY_PORT steht darin",
                "STOWLY_PORT und STOWLY_DATA_DIR: kein Wert im Log. Erwartet: das Log nennt die Namen, nie ihren "
                "Wert. Gekommen: der Wert von STOWLY_PORT steht darin",
            ],
            "\nKonfigurationsfehler: STOWLY_PORT gibt es nicht mehr. ",
            id="4-value-in-the-log",
        ),
        pytest.param(
            5,
            no_docker_under_usr_local,
            [
                "sh -c: der Befehl der App legt den Updater neu an. Erwartet: Exit-Code 0, danach ein neuer "
                "Container stowly-updater aus dem Image von stowly (sha256:cccccccccccc). Gekommen: Exit-Code 127: "
                "sh: 1: /usr/local/bin/docker: not found",
                "bash -c: der Befehl der App legt den Updater neu an. Erwartet: Exit-Code 0, danach ein neuer "
                "Container stowly-updater aus dem Image von stowly (sha256:cccccccccccc). Gekommen: Exit-Code 127: "
                "bash: line 1: /usr/local/bin/docker: No such file or directory",
            ],
            "stowly-updater: ohne Healthcheck, Image sha256:555555555555",
            id="5-no-docker-under-usr-local",
        ),
        pytest.param(
            5,
            second_update_fails,
            [
                "zweites Update: Update endet mit done. Erwartet: update/state: state=done, version=99.1.0, "
                f"from={__version__}. Gekommen: nach 20 s: state=failed, version=99.1.0, from={__version__}, "
                f"message=Die neue Version startete nicht, zurück auf {__version__}."
            ],
            "Die neue Version wurde nicht healthy. Letzte Zeilen ihres Logs:",
            id="5-second-update-fails",
        ),
        pytest.param(
            5,
            command_of_0_5_1,
            [
                "die App zeigt den Befehl für den Updater. Erwartet: update.updater_command: der Befehl aus "
                "docs/integrationen.md, 10.7, für "
            ],
            "Gekommen: Status 200: /usr/local/bin/docker rm -f stowly-updater; /usr/local/bin/docker run -d ",
            id="5-command-of-0.5.1",
        ),
        pytest.param(
            6,
            compose_not_recognized,
            [
                "keine Datei update/updater (nach 35 s). Erwartet: cat /data/update/updater findet im Container "
                "stowly keine Datei, 35 s lang. Gekommen: die Datei ist da: seen_at=",
                "die App zeigt keinen „Updater bereit“. Erwartet: updater_ready false. Gekommen: Status 200: "
                "updater_ready True, updater_kind 'container'",
            ],
            f" | kind=container | version={__version__} | target=stowly nach 5 s",
            id="6-compose-not-recognized",
        ),
        pytest.param(
            7,
            probe_of_0_6_1,
            [
                "127.0.0.1: Update endet mit failed. Erwartet: update/state: state=failed, version=99.2.0, "
                "from=0.6.1. Gekommen: nach 20 s: state=done, version=99.2.0, from=0.6.1, message=Aktualisiert von "
                "0.6.1 auf 99.2.0."
            ],
            "\nupdate/state: state=done | version=99.2.0 | from=0.6.1 | at=",
            id="7-probe-of-0.6.1",
        ),
        pytest.param(
            7,
            not_refused("STOWLY_PUSH_CONTACT"),
            [
                "STOWLY_PUSH_CONTACT: Update endet mit failed. Erwartet: update/state: state=failed, version=99.0.0, "
                "from=0.6.1. Gekommen: nach 20 s: state=done, version=99.0.0, from=0.6.1, message=Aktualisiert von "
                "0.6.1 auf 99.0.0."
            ],
            "\nupdate/state: state=done | version=99.0.0 | from=0.6.1 | at=",
            id="7-push-contact-not-refused",
        ),
    ],
)
def test_each_stage_turns_red_where_0_7_would_fail_the_user(
    bench: Bench,
    compose_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    stage: int,
    change: Callable[[Bench, pytest.MonkeyPatch], None],
    errors: list[str],
    shown: str,
) -> None:
    """Ein Image, das wieder Umgebung setzt oder alt fragt, ein Server, der Reste verschweigt, Werte nennt oder
    einen Start nicht verweigert, ein Befehl, der in der Shell scheitert, ein Updater, der Compose nicht
    erkennt: Jede Stufe meldet Rot, mit einem Fehler je Prüfung, die es merkt, und räumt trotzdem auf. Ein
    Umbau des Prüfstands darf keine dieser Sicherungen still lösen."""
    change(bench, monkeypatch)
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [stage]), run.out.getvalue()
    assert code == 1, out
    found = [decoded(error) for error in annotations(out, "error")]
    assert len(found) == len(errors), found
    for text, start in zip(found, errors, strict=True):
        assert text.startswith(start), text
    assert shown in "\n".join(found)
    (notice,) = annotations(out, "notice")
    assert f"; gescheitert: {errors[0].split('. Erwartet: ')[0]}" in decoded(notice)
    assert_no_commands_but(out, "error", "notice")
    # Auch wenn der Server einen Wert nennt: Die Diagnose zeigt das Log ohne ihn.
    for call in bench.called("run", "--detach", "--name", smoke.REFUSER):
        assert not any(item.split("=", 1)[1] in out for item in env_options(call))
    if stage == 5:
        # Der Weg zurück auf 0.7.0 hängt nur am ersten Update.
        assert "\n  ok     zurück auf 0.7.0: Anmeldung mit dem Passwort gilt noch\n" in out
    assert (
        bench.containers == {} and bench.volumes == {} and "Alles entfernt, was der Lauf angelegt hat." in out
    )


def test_stage_two_alone_and_what_it_asks_of_docker(bench: Bench, compose_file: Path) -> None:
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [2]), run.out.getvalue()
    assert code == 0, out
    assert "=== Stufe 2: Compose ===" in out and "Stufe 5" not in out
    # Die Datei wird gefahren, wie sie im Repository steht.
    assert f"    | {smoke.read_compose(compose_file).splitlines()[2]}" in out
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


def test_green_would_prove_nothing_if_compose_took_the_published_image(
    bench: Bench, compose_file: Path
) -> None:
    bench.compose_pulls = True
    run = new_run(bench, compose_file)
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
    bench: Bench, compose_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = new_run(bench, compose_file)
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
        "nach 20 s: state=failed, version=99.0.0, from=0.7.0, message=Die neue Version startete nicht, "
        "zurück auf 0.7.0."
    )
    assert lines[1].startswith("update/state: state=failed | version=99.0.0 | from=0.7.0 | at=")
    # Gleich danach, was die Container sagen: Die alte Version läuft wieder.
    assert lines[2:5] == [
        "stowly: healthy, Image sha256:777777777777",
        "stowly-vorher: fehlt",
        "stowly-updater: ohne Healthcheck, Image sha256:555555555555",
    ]
    # Dann das Ende von update/log: warum der Updater zurückging, mit den letzten Zeilen der neuen Version.
    assert lines[5] == "update/log:"
    log = lines[6 : lines.index("Log stowly:")]
    assert log[-1].endswith(" Die neue Version startete nicht, zurück auf 0.7.0.")
    assert any(
        line.endswith(" Die neue Version wurde nicht healthy. Letzte Zeilen ihres Logs:") for line in log
    )
    assert "Log stowly-updater:" in lines[lines.index("Log stowly:") :]
    # Was die Logs ausplaudern, erscheint maskiert, und nichts darin läse GitHub als Befehl.
    values = run.mask.values
    assert len(values) >= 6 and "geplaudert: ***" in shown
    assert not any(value in out + elsewhere.out + elsewhere.err for value in values)
    assert "ERROR: : :error: :auch im Log des Updaters ## [group]" in shown and "\x1b" not in out
    assert_no_commands_but(out, "error", "notice")
    (notice,) = annotations(out, "notice")
    assert "gescheitert: Update endet mit done. Bestanden: " in notice
    assert "danach läuft der Kandidat" not in notice
    # 0.7.0 lief weiter; aufgeräumt ist trotzdem, auch die Registry des Laufs.
    assert bench.containers == {} and bench.registry == {} and "Alles entfernt" in out


def test_the_diagnosis_of_a_failed_update_keeps_what_matters_within_the_limit(
    bench: Bench, compose_file: Path
) -> None:
    """Eine Annotation endet nach 3000 Zeichen, und sie ist alles, was ohne Anmeldung zu sehen ist. Auch wenn
    das Log der neuen Version aus langen Zeilen besteht, stehen darin der Zustand der Container und das Ende
    von update/log; gekürzt wird hinten, an den Logs der Container."""
    bench.update_outcome = "failed"
    bench.log_lines = [f"Zeile {number} der neuen Version: " + "x" * 400 for number in range(40)]
    run = new_run(bench, compose_file)
    assert smoke.execute(run, [5]) == 1
    (error,) = annotations(run.out.getvalue(), "error")
    shown = decoded(error)
    assert len(shown) <= smoke.ANNOTATION_MAX
    lines = shown.split("\n")
    assert lines[1].startswith("update/state: state=failed | ")
    assert [line.split(":")[0] for line in lines[2:5]] == [SERVER, PREVIOUS, UPDATER]
    log = lines[lines.index("update/log:") + 1 : lines.index("Log stowly:")]
    # Am Ende der Grund, davor das Zurückspielen der Datenbank und die letzten Zeilen der neuen Version, die der
    # Updater mitschrieb.
    assert log[-1].endswith(f" Die neue Version startete nicht, zurück auf {smoke.RUNNING_VERSION}.")
    assert " Datenbank von vor dem Update zurückgespielt; die bisherige liegt in update/replaced-" in log[-2]
    assert log[-3].endswith("ERROR: : :error: :auch im Log des Updaters ## [group]")
    assert "Zeile 39 der neuen Version: xxx" in log[-4] and log[-4].endswith("x…")
    assert 3 <= len(log) <= 12 and sum(len(line) + 1 for line in log) <= smoke.UPDATE_LOG_MAX
    # Für sich: die letzten Zeilen, die zusammen passen, und immer die letzte.
    assert smoke.last_lines("a\nbb\nccc", 7) == "bb\nccc" and smoke.last_lines("a\nbb\nccc", 1) == "ccc"
    assert smoke.last_lines("a\nbb\nccc", 100) == "a\nbb\nccc"


def test_green_would_not_tell_the_cases_apart_if_everything_stuck_to_the_clone(
    bench: Bench, compose_file: Path
) -> None:
    """Kennt die Klonregel des Updaters das alte Image nicht, klebt alles vom alten Container, auch seine
    Probe und seine Labels, und der Updater meldet trotzdem ``done`` (docs/plan-0.7.md, Abschnitt 3). Liefe
    der Kandidat so, hätte der Lauf ihn nie ohne die alten Werte gesehen: Das muss Rot sein. Stufe 5 geht von
    0.7.0 aus, das schon ohne eigene Umgebung und mit der neuen Probe kam: Verraten wird es jetzt nur noch an
    den Labels des alten Baus (``revision``, nach dem nächsten Versionssprung auch ``version``); der Rest aus
    dem Profil von DSM zählt nicht dazu. Das zweite Update erbt den Fehler: Der Updater liest die laufende
    Version dann aus dem Tag, unter dem der Kandidat kam."""
    bench.update_outcome = "sticky"
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 1, out
    old_image, new_image = released_image("7", smoke.RUNNING_VERSION), candidate_image()
    # Umgebung, Probe, Befehl, Benutzer und Arbeitsordner sind bei beiden gleich.
    assert all(
        old_image["Config"][key] == new_image["Config"][key]
        for key in ("Env", "Healthcheck", "Cmd", "User", "WorkingDir")
    )
    old, new = old_image["Config"]["Labels"], new_image["Config"]["Labels"]
    labels = sorted(key for key in {*old, *new} if old.get(key) != new.get(key))
    assert REVISION_LABEL in labels
    first, second = (decoded(error) for error in annotations(out, "error"))
    assert first == (
        "sonst kommt alles vom Kandidaten (Befehl, Probe, Umgebung, Labels). Erwartet: Befehl, Probe, "
        "Benutzer, Arbeitsordner und Labels wie im Image des Kandidaten, die Umgebung bis auf den Rest "
        f"ebenso. Gekommen: anders als im Image des Kandidaten: Labels ({', '.join(labels)})"
    )
    assert second.startswith(
        f"zweites Update: Update endet mit done. Erwartet: update/state: state=done, version=99.1.0, "
        f"from={__version__}. Gekommen: nach 20 s: state=done, version=99.1.0, from=99.0.0, "
    )
    (notice,) = annotations(out, "notice")
    assert "60 von 62 Prüfungen bestanden" in notice and "; Update endet mit done (nach 20 s); " in notice
    assert "; Rest STOWLY_IMAGE_TAG=0.4.0 klebt; " in notice
    assert bench.containers == {}


@pytest.mark.parametrize(
    ("outcome", "first", "said"),
    [
        ("silent", "Update endet mit done", "Gekommen: nach 420 s: state=fehlt, version=, from=, message="),
        ("unknown-from", "Update endet mit done", "state=done, version=99.0.0, from=unbekannt, "),
        ("untouched", "danach läuft der Kandidat (Image-ID)", "Gekommen: sha256:777777777777 ("),
        ("old-image", "danach läuft der Kandidat (Image-ID)", "Gekommen: sha256:777777777777 ("),
        ("previous-stays", "alter Container gelöscht", ", stowly-vorher noch da"),
        ("empty-data", "HTTPS über {https}, gegen die CA von vorher geprüft", "SSLCertVerificationError"),
    ],
)
def test_stage_five_turns_red_when_the_update_only_claims_to_be_done(
    bench: Bench, compose_file: Path, outcome: str, first: str, said: str
) -> None:
    """Die Gegenproben zum Update: keine Meldung, ``done`` ohne das Ergebnis, das falsche Image, der alte
    Container noch da, ein leerer Datenordner. Jede muss Rot ergeben, und zwar an der Prüfung, die es
    zuerst merkt; ein Umbau des Prüfstands darf keine dieser Sicherungen still lösen."""
    bench.update_outcome = outcome
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 1, out
    found = decoded(annotations(out, "error")[0]).split("\n")[0]
    assert found.startswith(f"{first.format(https=bench.site.https_port)}. Erwartet: "), found
    assert said in found
    (notice,) = annotations(out, "notice")
    assert f"; gescheitert: {first.format(https=bench.site.https_port)}" in notice
    # Auch dann bleibt nichts zurück.
    assert bench.containers == {} and bench.tags() >= {CANDIDATE, f"{smoke.RELEASED}:0.7.0"}
    assert "Alles entfernt, was der Lauf angelegt hat." in out


def test_a_pull_that_fails_at_the_network_is_tried_again(bench: Bench, compose_file: Path) -> None:
    """Für registry:2 gibt es nur eine Quelle. Ein einzelner Fehler im Netz soll keine Runde kosten: bis zu
    drei Versuche mit kurzer Pause. Was eine Registry ablehnt, wird nicht wiederholt; der Test zu ghcr.io
    und Docker Hub weiter unten zählt die Aufrufe."""
    bench.net_errors = {smoke.REGISTRY_IMAGE: 2, f"{smoke.RELEASED}:0.7.0": 1}
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 0, out
    assert annotations(out, "error") == [] and annotations(out, "warning") == []
    assert bench.called("pull") == [
        *[("pull", smoke.REGISTRY_IMAGE)] * 3,
        *[("pull", f"{smoke.RELEASED}:0.7.0")] * 2,
        ("pull", f"{smoke.RELEASED}:0.5.1"),
    ]
    assert bench.clock.slept.count(smoke.PULL_PAUSE_S) == 3
    assert out.count("  Laden, Versuch 1 von 3; der nächste in 5 s.") == 2
    assert out.count("  Laden, Versuch 2 von 3; der nächste in 5 s.") == 1

    # Dreimal gescheitert ist gescheitert, und der Befund nennt, was docker zuletzt gesagt hat.
    bench.net_errors = {smoke.REGISTRY_IMAGE: 3}
    again = new_run(bench, compose_file)
    assert smoke.execute(again, [5]) == 1
    (error,) = annotations(again.out.getvalue(), "error")
    assert decoded(error) == (
        f"Registry im Lauf antwortet. Erwartet: registry:2 läuft und http://{bench.site.registry}/v2/ "
        "antwortet mit 200. Gekommen: docker pull endet mit 1: Error response from daemon: Get "
        '"https://registry.example.org/v2/": net/http: TLS handshake timeout'
    )
    assert len(bench.called("pull")) == 9 and bench.containers == {}


def test_a_registry_that_does_not_answer_is_reported_with_what_it_said(
    bench: Bench, compose_file: Path
) -> None:
    """Der Container der Registry läuft, aber /v2/ antwortet nie mit 200: Im Befund steht, was die Probe
    zuletzt sah, nicht die Container-ID, die ``docker run -d`` ausgibt."""
    bench.registry_status = 503
    run = new_run(bench, compose_file)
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
    bench: Bench, compose_file: Path
) -> None:
    """Der Lauf fragt ghcr.io ohne Anmeldung. Gibt es die veröffentlichten Images so nicht heraus, kommen
    dieselben von Docker Hub: Die Stufe läuft wie sonst, und ein Hinweis nennt den Grund."""
    for version in ("0.7.0", "0.5.1"):
        bench.remote[f"{smoke.HUB}:{version}"] = bench.remote.pop(f"{smoke.RELEASED}:{version}")
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 0, out
    assert annotations(out, "error") == []
    (warning,) = annotations(out, "warning")
    assert warning.startswith(
        "::warning title=Image-Test%2C Stufe 5::ghcr.io/xbitwinsdkx/stowly gab ein veröffentlichtes Image "
        "nicht heraus (der Lauf fragt ohne Anmeldung); dasselbe kam von Docker Hub (xbitwinsdkx/stowly). "
        "ghcr.io/xbitwinsdkx/stowly:0.7.0: Error response from daemon: pull access denied for "
    )
    assert "; ghcr.io/xbitwinsdkx/stowly:0.5.1: Error response from daemon: pull access denied" in warning
    assert bench.called("pull") == [
        ("pull", smoke.REGISTRY_IMAGE),
        ("pull", f"{smoke.RELEASED}:0.7.0"),
        ("pull", f"{smoke.HUB}:0.7.0"),
        ("pull", f"{smoke.RELEASED}:0.5.1"),
        ("pull", f"{smoke.HUB}:0.5.1"),
    ]
    (notice,) = annotations(out, "notice")
    assert "82 von 82 Prüfungen bestanden" in notice
    assert (
        "\n  ok     veröffentlichte Images 0.7.0 und 0.5.1 geladen (xbitwinsdkx/stowly:0.7.0 und "
        "xbitwinsdkx/stowly:0.5.1)\n" in out
    )
    # Der Updater entstand mit dem Befehl, den die App bis 0.6.1 zeigte: Das Image von Docker Hub heißt schon,
    # wie sie es nennt. Die beiden danach legte der Befehl der neuen App an, mit dem Image aus inspect.
    assert [call[-4] for call in bench.called("run", "-d")] == [
        "docker.io/xbitwinsdkx/stowly:0.5.1",
        *["sha256:" + "c" * 64] * 2,
    ]
    # Die geladenen Images bleiben unter ihrem Namen liegen; sonst ist alles weg.
    assert bench.containers == {}
    assert bench.tags() == {CANDIDATE, f"{smoke.HUB}:0.7.0", f"{smoke.HUB}:0.5.1", smoke.REGISTRY_IMAGE}


def test_released_images_that_come_from_neither_place_end_the_stage_with_both_reasons(
    bench: Bench, compose_file: Path
) -> None:
    del bench.remote[f"{smoke.RELEASED}:0.5.1"]
    run = new_run(bench, compose_file)
    code, out = smoke.execute(run, [5]), run.out.getvalue()
    assert code == 1, out
    (error,) = annotations(out, "error")
    assert error.startswith(
        "::error title=Image-Test%2C Stufe 5::veröffentlichte Images 0.7.0 und 0.5.1 geladen. Erwartet: "
        "docker pull endet mit 0 (von ghcr.io/xbitwinsdkx/stowly, sonst von Docker Hub), beide Images liegen "
        "lokal. Gekommen: ghcr.io/xbitwinsdkx/stowly:0.5.1: Error response from daemon: pull access denied "
    )
    assert "; xbitwinsdkx/stowly:0.5.1: Error response from daemon: pull access denied for " in error
    assert annotations(out, "warning") == []
    # Kein Container von Stowly entstand; die Registry des Laufs ist wieder weg.
    assert bench.called("run", "--detach", "--name", SERVER) == [] and bench.containers == {}
    assert bench.tags() == {CANDIDATE, f"{smoke.RELEASED}:0.7.0", smoke.REGISTRY_IMAGE}


@pytest.mark.parametrize(("number", "version"), [(5, smoke.RUNNING_VERSION), (7, smoke.OLD_VERSION)])
def test_stage_five_starts_from_the_version_at_the_user_and_stage_seven_from_0_6_1(
    number: int, version: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stufe 5 geht den Weg des Anwenders, also von der Version, die bei ihm läuft (``RUNNING_VERSION``).
    Stufe 7 braucht eine Version, die mit einem Namen der Abbruch-Liste noch startet: 0.6.1
    (``OLD_VERSION``). Beide laden dazu das Image, aus dem der Updater beim Anwender stammt."""
    asked: list[str] = []

    def pull_released(_run: Any, wanted: str) -> tuple[str, None, list[str]]:
        asked.append(wanted)
        return f"{smoke.HUB}:{wanted}", None, [f"{smoke.HUB}:{wanted}: nicht geladen"]

    def docker(*args: str, **_more: Any) -> Any:
        raise AssertionError(f"Ohne die veröffentlichten Images fragt die Stufe Docker nicht: {args}")

    monkeypatch.setattr(smoke, "start_registry", lambda _run, _stage: True)
    monkeypatch.setattr(smoke, "pull_released", pull_released)
    out = io.StringIO()
    report = smoke.Report(smoke.Mask(), actions=True, stream=out)
    run = smoke.Run(image=CANDIDATE, compose=COMPOSE_FILE, report=report, docker=docker, clock=FakeClock())
    stage = smoke.STAGES[number]
    stage.run(run, report.stage(number, stage.title))
    assert asked == [version, smoke.UPDATER_VERSION]
    (error,) = annotations(out.getvalue(), "error")
    assert decoded(error).startswith(
        f"veröffentlichte Images {version} und {smoke.UPDATER_VERSION} geladen. "
    )


def test_the_version_at_the_user_is_a_release_after_0_6_1(site: Any) -> None:
    """``RUNNING_VERSION`` ist veröffentlicht (ein Abschnitt in CHANGELOG.md), neuer als 0.6.1 und nicht neuer
    als der Code. Läuft am NAS eine neuere Version, wird sie in scripts/image_smoke.py nachgezogen."""
    changelog = (ROOT / "CHANGELOG.md").read_text("utf-8")
    for version in (smoke.RUNNING_VERSION, smoke.OLD_VERSION, smoke.UPDATER_VERSION):
        assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), version
        assert re.search(rf"^## {re.escape(version)}$", changelog, re.MULTILINE), version
    numbers = smoke.numbers
    assert numbers(smoke.UPDATER_VERSION) < numbers(smoke.OLD_VERSION) < numbers(smoke.RUNNING_VERSION)
    assert numbers(smoke.RUNNING_VERSION) <= numbers(__version__) < numbers(smoke.NEW_VERSION)
    # Was der Lauf unter seiner Registry ablegt, prüft er vorher auf fremde Namen, auch das Image von Stufe 5.
    taken = [f"{site.repository}:{smoke.RUNNING_VERSION}"]
    assert smoke.occupied(run_with(Listing(tags=taken), site)) == [f"Image-Name {taken[0]}"]


def test_an_error_inside_the_script_is_reported_and_cleaned_up_after(
    bench: Bench, compose_file: Path
) -> None:
    run = new_run(bench, compose_file)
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
        smoke.execute(run := new_run(bench, compose_file), [2])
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
        image=CANDIDATE, compose=COMPOSE_FILE, report=report, docker=docker, clock=clock, total_s=50.0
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
    bench: Bench, compose_file: Path, monkeypatch: pytest.MonkeyPatch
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

    run = collecting(image=CANDIDATE, compose=compose_file, site=bench.site, docker=docker, clock=bench.clock)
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
    bench: Bench, compose_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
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
    code = smoke.main(["--image", CANDIDATE, "--local", "--stages", "2,5", "--compose", str(compose_file)])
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


def test_when_the_time_is_up_the_stage_ends_and_everything_is_removed(
    bench: Bench, compose_file: Path
) -> None:
    bench.health_after = 10_000.0
    run = new_run(bench, compose_file, total_s=120.0)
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
# Im Release, nur nach einem bestandenen Image-Test: derselbe Bau aus dem Cache, hochgeladen nach ghcr.io und
# Docker Hub, der Vergleich der Image-ID und die Tags.
UPLOAD_S = 3 * 60


def workflow(name: str) -> dict[str, Any]:
    return parse_yaml((WORKFLOWS / name).read_text("utf-8"))


def comment_above(name: str, job: str) -> str:
    """Die Kommentare einer Workflow-Datei bis zum Job ``job``, als ein Text."""
    head = (WORKFLOWS / name).read_text("utf-8").split(f"\n  {job}:\n", 1)[0]
    return " ".join(line.strip().removeprefix("#").strip() for line in head.splitlines())


def step_with_id(steps: list[dict[str, Any]], wanted: str) -> dict[str, Any]:
    (step,) = [step for step in steps if step.get("id") == wanted]
    return step


def test_the_workflow_builds_the_image_like_the_release_and_runs_every_stage() -> None:
    tests = workflow("tests.yml")
    assert tests["on"] == {"push": {"branches": ["main", "arbeit/**"]}, "workflow_call": None}
    assert list(tests["jobs"]) == ["test", "image"]
    job = tests["jobs"]["image"]
    # Nur bei einem Push auf einen Zweig, neben "test" und ohne auf ihn zu warten.
    assert job["if"] == "github.ref_type == 'branch'" and "needs" not in job
    assert (job["runs-on"], job["timeout-minutes"]) == ("ubuntu-24.04", 50)
    steps = job["steps"]
    assert [step.get("uses") for step in steps] == [
        "actions/checkout@v5",
        None,
        "docker/setup-buildx-action@v3",
        "docker/build-push-action@v6",
        None,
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

    # Derselbe Bau wie der, den das Release prüft: dieselbe Aktion, dieselben Argumente, Labels und Caches,
    # geladen statt veröffentlicht. Das hochgeladene Image des Releases prüft der Test darunter.
    build = steps[3]["with"]
    release = step_with_id(workflow("release.yml")["jobs"]["image"]["steps"], "kandidat")
    assert release["uses"] == steps[3]["uses"] and release["with"] == build
    assert build["load"] is True and build["provenance"] is False and "push" not in build
    release = release["with"]

    def names(block: str) -> list[str]:
        return [line.split("=", 1)[0] for line in block.splitlines()]

    # Ein einziges Argument, und das Dockerfile kennt kein weiteres von Stowly: Herkunft, Tag und das
    # Repository der Releases stehen nicht im Image, der Bau hält nur die Brother-Bibliothek heraus.
    assert (
        names(build["build-args"])
        == names(release["build-args"])
        == re.findall(r"^ARG (STOWLY_[A-Z_]+)", (ROOT / "Dockerfile").read_text("utf-8"), re.MULTILINE)
        == ["STOWLY_BROTHER"]
    )
    assert names(build["labels"]) == names(release["labels"])
    assert build["build-args"].splitlines() == release["build-args"].splitlines() == ["STOWLY_BROTHER=0"]
    assert f"{smoke.VERSION_LABEL}=${{{{ steps.version.outputs.version }}}}" in build["labels"].splitlines()

    # Der Befehl der App für den Updater ruft Docker unter /usr/local/bin auf, wie auf dem NAS; die Stufen 5 und
    # 6 führen ihn in einer Shell des Runners aus. Fehlt der Verweis und lässt er sich nicht anlegen, sagt es
    # ein Hinweis am Lauf, und die übrigen Stufen laufen trotzdem.
    link = steps[4]["run"]
    assert f"[ ! -e {smoke.DOCKER_PATH} ]" in link
    assert f'sudo ln -s "$(command -v docker)" {smoke.DOCKER_PATH}' in link
    assert "::warning title=Image-Test::" in link and "exit" not in link

    # Der Prüfstand bekommt genau das geladene Image, alle Stufen und die Compose-Datei zum Kopieren. Er tritt
    # an die Stelle der Shell (exec): Bricht GitHub den Schritt ab, gehen die Signale nur an diesen einen
    # Prozess.
    words = shlex.split(steps[5]["run"])
    assert words[:3] == ["exec", "python3", "scripts/image_smoke.py"] and (ROOT / words[2]).is_file()
    assert words[3:] == [
        *("--image", build["tags"]),
        *("--stages", ",".join(str(number) for number in smoke.STAGES)),
        *("--compose", "docker-compose.yml"),
    ]
    assert ":" in build["tags"] and "/" not in build["tags"]
    stages = smoke.stage_numbers(words[6])
    assert stages == sorted(smoke.STAGES) == list(range(1, 8)) and (ROOT / words[8]) == COMPOSE_FILE

    # Die Frist des Jobs deckt den schlechtesten Fall: alle Stufen bis zur Gesamtfrist des Skripts, danach je
    # Stufe das Aufräumen mit eigener Frist, davor Checkout, Buildx und der Bau ohne Cache. Sonst bräche
    # GitHub den Lauf ab, bevor der Hinweis mit dem Ergebnis geschrieben ist. Der Kommentar über dem Job nennt
    # dieselben Zahlen.
    worst = smoke.TOTAL_S + len(stages) * smoke.CLEANUP_S
    assert job["timeout-minutes"] * 60 >= worst + BUILD_S
    said = comment_above("tests.yml", "image")
    assert f"nach höchstens {smoke.TOTAL_S / 60:.0f} Minuten für alle Stufen" in said
    assert f"je Stufe bis zu {smoke.CLEANUP_S / 60:.0f} Minuten" in said


def test_the_release_starts_its_image_before_it_uploads_exactly_that_image() -> None:
    """Der Image-Test im Release (docs/plan-0.7.md, Abschnitt 5): bauen und laden wie bei jedem Push, die
    Stufen 1, 2, 3 und 5 gegen genau dieses Image, erst danach anmelden und hochladen, derselbe Bau aus dem
    Cache, zunächst nur per Digest. Dann vergleicht der Job die Image-ID des Hochgeladenen mit der des
    Geprüften, und erst danach bekommt das Image seine Tags; nur wenn der Job durchläuft, folgt das Release."""
    release = workflow("release.yml")
    assert list(release["jobs"]) == ["test", "image", "release"]
    job = release["jobs"]["image"]
    assert job["needs"] == "test" and release["jobs"]["release"]["needs"] == "image"
    assert "if" not in job and "if" not in release["jobs"]["release"]
    assert (job["runs-on"], job["timeout-minutes"]) == ("ubuntu-24.04", 45)
    # Nicht mehr Rechte als vor dem Image-Test: lesen, und Pakete schreiben für ghcr.io.
    assert job["permissions"] == {"contents": "read", "packages": "write"}
    steps = job["steps"]
    assert [step.get("uses") for step in steps] == [
        "actions/checkout@v5",
        None,
        "docker/setup-buildx-action@v3",
        "docker/build-push-action@v6",
        None,
        None,
        "docker/login-action@v3",
        "docker/login-action@v3",
        "docker/build-push-action@v6",
        None,
        None,
    ]
    assert step_with_id(steps, "version") is steps[1]
    loaded, uploaded = step_with_id(steps, "kandidat"), step_with_id(steps, "hochgeladen")
    assert (steps.index(loaded), steps.index(uploaded)) == (3, 8)

    # Derselbe Verweis auf Docker wie bei jedem Push; Stufe 5 braucht ihn.
    pushed = workflow("tests.yml")["jobs"]["image"]["steps"]
    link = steps[4]["run"]
    assert link.splitlines()[0] == pushed[4]["run"].splitlines()[0]
    assert f'sudo ln -s "$(command -v docker)" {smoke.DOCKER_PATH}' in link
    assert "::warning title=Image-Test::" in link and "exit" not in link

    # Der Image-Test: das geladene Image, die Stufen ohne die Gegenproben, die Compose-Datei zum Kopieren.
    words = shlex.split(steps[5]["run"])
    assert words[:3] == ["exec", "python3", "scripts/image_smoke.py"]
    assert words[3:] == [
        *("--image", loaded["with"]["tags"]),
        *("--stages", "1,2,3,5"),
        *("--compose", "docker-compose.yml"),
    ]
    stages = smoke.stage_numbers(words[6])
    assert stages == [1, 2, 3, 5] and (ROOT / words[8]) == COMPOSE_FILE

    # Angemeldet wird erst nach dem Test: Er läuft wie bei jedem Push ohne Zugang zu einer Registry.
    assert all("login" not in str(step.get("uses")) for step in steps[:6])

    # Hochgeladen wird derselbe Bau: Argumente, Labels und Caches wie beim geladenen, so kommt jede Schicht aus
    # dem Cache. Anders sind nur das Ziel und die Provenienz, die wie bis 0.6.1 dazukommt.
    # Hochgeladen wird nur per Digest: Unter "tags" stehen die Repositories ohne Tag.
    built, sent = loaded["with"], uploaded["with"]
    assert "push" not in sent and "load" not in sent and "provenance" not in sent
    assert sent["outputs"] == "type=image,push-by-digest=true,name-canonical=true,push=true"
    assert sent["tags"] == "${{ steps.version.outputs.images }}"
    assert 'echo "images<<EOF"' in steps[1]["run"] and 'echo "tags<<EOF"' in steps[1]["run"]
    # Erst alle Versionen, dann alle latest: Scheitert ein Tag, zeigt latest nirgends schon auf das Neue,
    # während die Version noch fehlt.
    assert (
        '  for image in $images; do echo "$image:$version"; done\n'
        '  if [ "$latest" = true ]; then\n'
        '    for image in $images; do echo "$image:latest"; done\n'
        "  fi\n"
    ) in steps[1]["run"]
    assert {key: value for key, value in sent.items() if key not in ("outputs", "tags")} == {
        key: value for key, value in built.items() if key not in ("load", "provenance", "tags")
    }

    # Der Vergleich: die Image-ID des geladenen Images (ohne Provenienz ein einzelnes Manifest) gegen die
    # Konfiguration des Manifests für linux/amd64, wie die Registry sie zum Digest des Uploads liefert.
    compare = steps[9]
    assert compare["env"]["TESTED"] == "${{ steps.kandidat.outputs.imageid }}"
    assert compare["env"]["DIGEST"] == "${{ steps.hochgeladen.outputs.digest }}"
    script = compare["run"]
    assert script.count("docker buildx imagetools inspect --raw ") == 2
    assert 'select(.platform.os == "linux" and .platform.architecture == "amd64")' in script
    assert ".config.digest" in script and '[ "$TESTED" != "$uploaded" ]' in script
    assert "::error title=Release::" in script and script.rstrip().endswith("exit 1\nfi")

    # Erst nach dem Vergleich bekommt das Image seine Tags, je Tag aus dem eigenen Repository per Digest.
    # Kein Schritt davor nennt die Tags; bis dahin zeigt keiner auf das Hochgeladene.
    tagging = steps[10]
    assert tagging["env"] == {
        "DIGEST": "${{ steps.hochgeladen.outputs.digest }}",
        "TAGS": "${{ steps.version.outputs.tags }}",
    }
    assert tagging["run"] == (
        'if [ -z "$TAGS" ]; then\n'
        '  echo "::error title=Release::Keine Tags zu setzen; das Release unterbleibt."\n'
        "  exit 1\n"
        "fi\n"
        "while IFS= read -r tag; do\n"
        '  if [ -z "$tag" ]; then continue; fi\n'
        '  echo "$tag: ${tag%:*}@$DIGEST"\n'
        '  docker buildx imagetools create --tag "$tag" "${tag%:*}@$DIGEST" </dev/null\n'
        'done <<< "$TAGS"\n'
    )
    assert all("steps.version.outputs.tags" not in str(step) for step in steps[:10])
    # Vergleich und Tags laufen nur nach Erfolg, und ein Fehler bricht ab: kein "if:", kein
    # "continue-on-error", kein "|| true".
    assert set(compare) == set(tagging) == {"name", "env", "run"}
    assert "|| true" not in compare["run"] and "||" not in tagging["run"]

    # Die Frist: wie bei jedem Push der schlechteste Fall des Tests samt Bau; hochgeladen wird nur nach einem
    # bestandenen Test. Der Kommentar über dem Job nennt dieselben Zahlen.
    worst = smoke.TOTAL_S + len(stages) * smoke.CLEANUP_S
    assert job["timeout-minutes"] * 60 >= worst + BUILD_S + UPLOAD_S
    said = comment_above("release.yml", "image")
    assert f"nach höchstens {smoke.TOTAL_S / 60:.0f} Minuten für alle Stufen" in said
    assert f"je Stufe bis zu {smoke.CLEANUP_S / 60:.0f} Minuten" in said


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
