"""Prüfstand für das gebaute Docker-Image von Stowly (docs/plan-0.7.md, Abschnitt 5).

    python3 scripts/image_smoke.py --image stowly:kandidat --stages 2,5 --compose docs/dockerhub.md

Das Skript startet den Kandidaten wirklich und sieht von außen nach, über die veröffentlichten Ports. In
jeder Stufe vergleicht es die Image-ID des laufenden Containers mit der des Kandidaten, und nichts lädt das
veröffentlichte Image nach: Sonst bewiese ein grüner Lauf nichts.

Stufen (jede ist eine Funktion in ``STAGES``; weitere kommen dazu):

    2  Compose: die Compose-Datei zum Kopieren, unverändert, dazu einmal mit den freiwilligen
       Härtungszeilen
    5  Dein Weg, mit echten Teilen: ein Container wie aus DSM mit dem veröffentlichten 0.6.1, der Updater
       aus dem Image 0.5.1 und ein Update auf den Kandidaten aus einer Registry im Lauf

Was das Skript anlegt, löscht es am Ende wieder, auch nach einem Fehler: Container, ein Volume, ein Netz,
Image-Namen und seine Ordner. Es fasst nie etwas an, das es nicht selbst angelegt hat: Gibt es beim Start
schon etwas unter einem seiner Namen oder auf einem seiner Ports, bricht es ab, ohne etwas zu löschen.
Geladene Images (registry:2 und die beiden veröffentlichten von Stowly) bleiben liegen. Außerhalb von
GitHub Actions läuft es nur mit ``--local``.

Ausgabe: ein lesbares Log, dazu in GitHub Actions Annotationen, die GitHub auch ohne Anmeldung herausgibt:
je gescheiterter Prüfung ein Fehler mit Erwartung, Befund und Diagnose, am Ende ein Hinweis mit den
bestandenen Prüfungen je Stufe. Passwort, Tokens und Schlüssel erzeugt der Lauf selbst; keiner dieser Werte
erscheint in einer Ausgabe. Jeder Aufruf von docker und jede Anfrage hat eine Frist. Nur Standardbibliothek.
"""

import argparse
import contextlib
import errno
import hashlib
import http.client
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_COMPOSE = ROOT / "docs" / "dockerhub.md"
TITLE = "Image-Test"

# --- Namen ---------------------------------------------------------------------------------------

# Das Image auf Docker Hub, und wie die Compose-Datei es nennt. Der Kandidat bekommt lokal diesen Namen;
# von Docker Hub lädt der Lauf darunter nie etwas.
HUB = "xbitwinsdkx/stowly"
PUBLISHED_IMAGE = f"{HUB}:latest"
# Von hier kommen die veröffentlichten Images für Stufe 5. Der Lauf fragt ohne Anmeldung; gibt ghcr.io
# eines so nicht heraus, kommt dasselbe von Docker Hub (ein Bau, zwei Orte: release.yml).
RELEASED = "ghcr.io/xbitwinsdkx/stowly"
OLD_VERSION = "0.6.1"  # läuft beim Anwender
UPDATER_VERSION = "0.5.1"  # aus diesem Image stammt sein Updater
NEW_VERSION = "99.0.0"  # ausgedacht: Unter dieser Nummer liegt der Kandidat in der Registry des Laufs.
# Der Rest aus dem Profil von DSM: der eine Wert, der noch vom Container mit 0.4.0 stammt.
LEFTOVER_NAME, LEFTOVER_VALUE = "STOWLY_IMAGE_TAG", "0.4.0"
VERSION_LABEL = "org.opencontainers.image.version"
REGISTRY_IMAGE = "registry:2"

SERVER = "stowly"
UPDATER = "stowly-updater"
PREVIOUS = "stowly-vorher"  # so heißt der alte Container, solange der Updater arbeitet
REGISTRY = "stowly-image-test-registry"
VOLUME = "stowly-data"
PROJECT = "stowly-image-test"
NETWORK = f"{PROJECT}_default"

# --- Testwerte ohne Geheimnis ----------------------------------------------------------------------

USER_AGENT = "stowly-image-test"
DEVICE = "Image-Test"
CONTACT = "mailto:image-test@example.org"
# Speichern prüft nur die Form; unter dieser Adresse antwortet im Container niemand.
HA_URL = "http://127.0.0.1:8123"
HA_ENTITY = "todo.image_test"

# --- Fristen (Sekunden) ----------------------------------------------------------------------------

DOCKER_S = 60.0
PULL_S = 300.0
# Laden scheitert auch einmal am Netz: bis zu drei Versuche, wie der Updater selbst.
PULL_TRIES = 3
PULL_PAUSE_S = 5.0
PUSH_S = 300.0
UP_S = 180.0
DOWN_S = 120.0
HTTP_S = 15.0
# Der Healthcheck des Images: start-period 20 s, interval 30 s, kein start-interval. Docker ab 25 (der
# Runner) fragt in der start-period alle 5 Sekunden, healthy kommt dort nach rund 5 bis 10 Sekunden; Docker
# 20.10 (das NAS) fragt zum ersten Mal nach 30 Sekunden. Alle Fristen hier sind Obergrenzen.
HEALTH_WAIT_S = 180.0
HEALTH_POLL_S = 2.0
REGISTRY_WAIT_S = 60.0
# Der Updater meldet sich alle 15 Sekunden (update/updater).
HEARTBEAT_WAIT_S = 90.0
# Der Updater wartet selbst 180 Sekunden auf healthy und kehrt danach noch zurück; so lange sieht der Lauf
# zu.
UPDATE_WAIT_S = 420.0
UPDATE_POLL_S = 2.0
PORT_FREE_S = 20.0
BACKUP_TRIES = 5
BACKUP_PAUSE_S = 3.0
# Alle Stufen zusammen, und danach je Stufe das Aufräumen mit eigener Frist. Zusammen mit dem Bau des Images
# muss das in die Frist des Jobs passen (timeout-minutes in .github/workflows/tests.yml): Sonst bräche GitHub
# den Lauf ab, bevor der Hinweis am Ende geschrieben ist. Ein Test hält das fest.
TOTAL_S = 18 * 60.0
CLEANUP_S = 240.0

BODY_MAX = 32 * 1024 * 1024
READ_SIZE = 256 * 1024
FILE_MAX = 256 * 1024
# GitHub zeigt je Schritt höchstens zehn Annotationen einer Art: neun Fehler einzeln, der zehnte bündelt
# den Rest.
ERRORS_SHOWN = 9
WARNINGS_SHOWN = 10
ANNOTATION_MAX = 3000
NOTE_MAX = 100
# So viel vom Ende von update/log steht in der Diagnose eines Updates: Mit dem Befund davor (höchstens rund
# 700 Zeichen), update/state und dem Zustand der Container passt das sicher in eine Annotation.
UPDATE_LOG_MAX = 1400


class Problem(Exception):
    """Ein Fehler mit einem deutschen Satz für die Ausgabe."""


class OutOfTime(Problem):
    """Die Gesamtfrist des Laufs ist um."""


# --- Ausgabe ---------------------------------------------------------------------------------------


class Mask:
    """Die Testwerte dieses Laufs (Passwort, Tokens, Schlüssel): ``hide`` nimmt sie aus jedem Text."""

    MIN = 6

    def __init__(self) -> None:
        self._values: list[str] = []

    def add(self, value: str) -> str:
        """Merkt sich einen Wert und gibt ihn zurück. Der längste steht vorn: Steckt einer im anderen,
        verschwindet zuerst der ganze."""
        if len(value) >= self.MIN and value not in self._values:
            self._values.append(value)
            self._values.sort(key=len, reverse=True)
        return value

    def hide(self, text: str) -> str:
        for value in self._values:
            text = text.replace(value, "***")
        return text

    @property
    def values(self) -> tuple[str, ...]:
        return tuple(self._values)


_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]")


def clean(text: str) -> str:
    """Fremder Text (Log eines Containers, Antwort eines Servers) für eine Ausgabe: ohne Steuerzeichen und
    Farbcodes und ohne Folgen, die GitHub Actions als Befehl läse."""
    text = _ANSI.sub("", text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " "))
    text = "".join(char for char in text if char == "\n" or char.isprintable())
    return text.replace("::", ": :").replace("##[", "## [")


def tail(text: str, lines: int, width: int = 300) -> str:
    """Die letzten ``lines`` nicht leeren Zeilen, jede höchstens ``width`` Zeichen."""
    kept = [line.rstrip() for line in text.split("\n") if line.strip()]
    return "\n".join(line if len(line) <= width else line[: width - 1] + "…" for line in kept[-lines:])


def fit(text: str, limit: int) -> str:
    """Höchstens ``limit`` Zeichen; dass etwas fehlt, sagt der Schluss."""
    marker = " … (gekürzt)"
    return text if len(text) <= limit else text[: limit - len(marker)] + marker


def last_lines(text: str, limit: int) -> str:
    """Die letzten Zeilen eines Textes, zusammen höchstens ``limit`` Zeichen (die letzte immer): Wo der
    Platz knapp ist, zählt bei einem Log das Ende."""
    kept: list[str] = []
    size = 0
    for line in reversed(text.split("\n")):
        size += len(line) + 1
        if kept and size > limit:
            break
        kept.append(line)
    return "\n".join(reversed(kept))


def command_data(text: str) -> str:
    """Text für einen Workflow-Befehl von GitHub Actions: Prozent und Zeilenenden maskiert."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def command_property(text: str) -> str:
    """Der Wert einer Eigenschaft (``title=…``): dazu Doppelpunkt und Komma, die dort trennen."""
    return command_data(text).replace(":", "%3A").replace(",", "%2C")


def short(identifier: object) -> str:
    """Eine ID von Docker, gekürzt (``sha256:0123456789ab``)."""
    text = str(identifier or "?")
    head, colon, rest = text.partition(":")
    return f"{head}:{rest[:12]}" if colon else text[:12]


def duration(seconds: float) -> str:
    whole = int(round(seconds))
    return f"{whole} s" if whole < 60 else f"{whole // 60} min {whole % 60} s"


def dig(data: Any, *keys: str | int) -> Any:
    """Ein Wert tief in JSON; ``None``, sobald eine Ebene fehlt oder anders aussieht."""
    for key in keys:
        if isinstance(key, int):
            if not isinstance(data, list) or not -len(data) <= key < len(data):
                return None
            data = data[key]
        elif isinstance(data, Mapping):
            data = data.get(key)
        else:
            return None
    return data


def grouped(names: Sequence[str]) -> str:
    """Namen von Prüfungen in einer Zeile. Aufeinanderfolgende mit demselben Anfang („Härtung: …")
    nennen ihn nur einmal."""
    parts: list[str] = []
    shared = None
    for name in names:
        head, colon, rest = name.partition(": ")
        if colon and head == shared:
            parts[-1] += f" / {rest}"
        else:
            parts.append(name)
        shared = head if colon else None
    return "; ".join(parts)


class Report:
    """Log und Annotationen. Alles läuft durch die Maske; fremden Text entschärft ``clean``."""

    def __init__(self, mask: Mask, *, actions: bool, stream: TextIO | None = None) -> None:
        self.mask = mask
        self.actions = actions
        self.stages: list[StageReport] = []
        self.aborted = False
        self._stream = stream
        self._errors = 0
        self._warnings = 0
        self._more: list[str] = []

    def _write(self, text: str) -> None:
        print(text, file=self._stream if self._stream is not None else sys.stdout, flush=True)

    def line(self, text: str = "") -> None:
        """Zeilen des Logs. Keine liest GitHub Actions als Befehl: Der Runner beendet eine Zeile auch an
        einem einzelnen Wagenrücklauf, findet ``##[`` an jeder Stelle einer Zeile und ``::`` an ihrem
        Anfang."""
        text = self.mask.hide(text).replace("\r\n", "\n").replace("\r", "\n").replace("##[", "## [")
        for part in text.split("\n"):
            self._write(f"| {part}" if part.lstrip().startswith("::") else part)

    def quote(self, text: str, *, lines: int = 40) -> None:
        """Fremder Text (Ausgabe von docker, Log eines Containers): entschärft und eingerückt."""
        for part in tail(self.mask.hide(clean(text)), lines).split("\n"):
            if part:
                self._write(f"    | {part}")

    def annotate(self, kind: str, title: str, message: str) -> None:
        """Eine Annotation, nur in GitHub Actions; im Log steht derselbe Befund schon."""
        if self.actions:
            message = fit(self.mask.hide(clean(message)), ANNOTATION_MAX)
            self._write(f"::{kind} title={command_property(title)}::{command_data(message)}")

    def error(self, title: str, message: str) -> None:
        if self._errors < ERRORS_SHOWN:
            self._errors += 1
            self.annotate("error", title, message)
        else:
            self._more.append(f"{title}: {message.split(chr(10), 1)[0]}")

    def warning(self, title: str, message: str) -> None:
        self.line(f"  Hinweis: {message}")
        if self._warnings < WARNINGS_SHOWN:
            self._warnings += 1
            self.annotate("warning", title, message)

    def abort(self, message: str) -> None:
        """Der Lauf beginnt gar nicht erst (oder endet außerhalb einer Stufe)."""
        self.aborted = True
        self.line(f"Abbruch: {message}")
        self.error(TITLE, message)

    def stage(self, number: int, title: str) -> "StageReport":
        stage = StageReport(self, number, title)
        self.stages.append(stage)
        self.line()
        self.line(f"=== Stufe {number}: {title} ===")
        return stage

    @property
    def passed(self) -> bool:
        return not self.aborted and bool(self.stages) and not any(stage.failed for stage in self.stages)

    def summary(self, seconds: float, facts: str = "") -> str:
        """Der Text für den Hinweis am Ende: je Stufe die bestandenen Prüfungen und die Dauer.

        Mit den Notizen der Prüfungen (etwa „healthy (nach 6 s)"), solange alles in eine Annotation passt:
        Das Log, in dem sie sonst stehen, sieht ohne Anmeldung niemand. Sonst ohne sie, sonst nur die Zahlen.
        """

        def lines(names: bool, notes: bool) -> list[str]:
            result = []
            for stage in self.stages:
                total = len(stage.passed) + len(stage.failed)
                text = (
                    f"Stufe {stage.number} ({stage.title}): {len(stage.passed)} von {total} Prüfungen "
                    f"bestanden in {duration(stage.seconds)}"
                )
                if stage.failed:
                    text += f"; gescheitert: {grouped(stage.failed)}"
                if names and stage.passed:
                    shown = [
                        f"{name} ({note})" if notes and note else name
                        for name, note in zip(stage.passed, stage.notes, strict=True)
                    ]
                    text += f". Bestanden: {grouped(shown)}"
                result.append(f"{text}.")
            result.append(f"Gesamt {duration(seconds)}." + (f" {facts}" if facts else ""))
            return result

        text = ""
        for names, notes in ((True, True), (True, False), (False, False)):
            text = "\n".join(lines(names, notes))
            if len(text) <= ANNOTATION_MAX:
                break
        return text

    def finish(self, seconds: float, facts: str = "") -> None:
        """Am Ende: der gebündelte Rest der Fehler und der Hinweis mit dem Ergebnis."""
        if self._more:
            rest = "\n".join(self._more)
            self.annotate("error", TITLE, f"{len(self._more)} weitere gescheiterte Prüfungen:\n{rest}")
        if not self.stages:
            return
        text = self.summary(seconds, facts)
        self.line()
        self.line("Bestanden." if self.passed else "Nicht bestanden.")
        self.line(text)
        self.annotate("notice", TITLE, text)


class StageReport:
    """Die Prüfungen einer Stufe: Jede steht im Log, jede gescheiterte dazu als Fehler am Lauf."""

    def __init__(self, report: Report, number: int, title: str) -> None:
        self.report = report
        self.number = number
        self.title = title
        self.passed: list[str] = []
        # Je bestandener Prüfung, was sie dabei gemessen hat (leer: nichts).
        self.notes: list[str] = []
        self.failed: list[str] = []
        self.seconds = 0.0

    def ok(self, name: str, note: str = "") -> bool:
        # Die Notiz ist oft fremder Text (eine Version, die Ausgabe von docker): entschärft, eine Zeile, kurz.
        note = fit(" ".join(self.report.mask.hide(clean(note)).split()), NOTE_MAX)
        self.passed.append(name)
        self.notes.append(note)
        self.report.line(f"  ok     {name}" + (f" ({note})" if note else ""))
        return True

    def fail(self, name: str, *, expected: str, got: str, diagnosis: str = "") -> bool:
        """Eine gescheiterte Prüfung: was erwartet war, was kam, und die Diagnose. Liefert ``False``."""
        self.failed.append(name)
        got = " ".join(self.report.mask.hide(clean(got)).split()) or "nichts"
        self.report.line(f"  FEHLT  {name}")
        self.report.line(f"         erwartet: {expected}")
        self.report.line(f"         gekommen: {got}")
        if diagnosis:
            self.report.quote(diagnosis, lines=60)
        message = f"{name}. Erwartet: {expected}. Gekommen: {fit(got, 600)}"
        self.report.error(
            f"{TITLE}, Stufe {self.number}", f"{message}\n{diagnosis}" if diagnosis else message
        )
        return False

    def expect(
        self,
        name: str,
        condition: object,
        *,
        expected: str,
        got: object,
        diagnosis: Callable[[], str] | str = "",
        note: str = "",
    ) -> bool:
        """Besteht die Prüfung? Die Diagnose (etwa das Log eines Containers) entsteht nur, wenn nicht."""
        if condition:
            return self.ok(name, note)
        try:
            text = diagnosis() if callable(diagnosis) else diagnosis
        except Exception as error:
            # Etwa die Gesamtfrist mitten in der Diagnose, oder ein Fehler in ihr: Der Befund selbst geht
            # deshalb nicht verloren.
            reason = str(error) if isinstance(error, Problem) else f"{type(error).__name__}: {error}"
            text = f"(Die Diagnose entfällt: {reason})"
        return self.fail(name, expected=expected, got=str(got), diagnosis=text)


# --- Uhr und Fristen -------------------------------------------------------------------------------


class Clock:
    """Echte Zeit; Tests setzen eine eigene ein, deren ``sleep`` nur vorstellt."""

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class Deadline:
    """Die Gesamtfrist: Kein einzelner Aufruf darf über sie hinaus warten."""

    def __init__(self, clock: Clock, seconds: float) -> None:
        self.clock = clock
        self.end = clock.monotonic() + seconds

    def within(self, timeout_s: float) -> float:
        """``timeout_s``, gekürzt auf den Rest der Gesamtfrist; ``OutOfTime``, wenn sie um ist."""
        left = self.end - self.clock.monotonic()
        if left <= 0:
            raise OutOfTime("Die Gesamtfrist des Laufs ist überschritten.")
        return min(timeout_s, left)


def wait_until[T](
    clock: Clock, probe: Callable[[], T | None], *, timeout_s: float, interval_s: float
) -> T | None:
    """Fragt ``probe`` bis zu ``timeout_s`` Sekunden lang, alle ``interval_s``. Liefert ihre erste Antwort,
    die nicht ``None`` ist; ``None``, wenn die Zeit vorher um ist, auch die Gesamtfrist des Laufs."""
    end = clock.monotonic() + timeout_s
    while True:
        try:
            answer = probe()
        except OutOfTime:
            return None
        if answer is not None:
            return answer
        left = end - clock.monotonic()
        if left <= 0:
            return None
        clock.sleep(min(interval_s, left))


@dataclass(frozen=True)
class Waited[T]:
    """Das Ende eines Wartens (``Run.wait``): die Antwort (``None``: Es kam keine), die Sekunden, und ob die
    Gesamtfrist des Laufs das Warten beendet hat, bevor seine eigene Frist um war."""

    answer: T | None
    seconds: float
    cut_short: bool = False

    @property
    def after(self) -> str:
        """„nach 37 s" für einen Befund. Hat die Gesamtfrist das Warten beendet, steht das dabei: Sonst
        läse sich der Befund, als sei die Frist der Prüfung selbst abgelaufen."""
        text = f"nach {self.seconds:.0f} s"
        return f"{text}, dann war die Gesamtfrist des Laufs um" if self.cut_short else text


# --- docker ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Done:
    """Das Ende eines Aufrufs von docker (oder eines anderen Programms); ``code`` -1: Frist überschritten
    oder gar nicht gestartet."""

    code: int
    out: str = ""
    err: str = ""

    @property
    def ok(self) -> bool:
        return self.code == 0

    @property
    def text(self) -> str:
        return "\n".join(part.strip() for part in (self.out, self.err) if part.strip())

    def data(self) -> Any:
        """Die Ausgabe als JSON; ``None``, wenn der Aufruf scheiterte oder keines kam."""
        if not self.ok:
            return None
        try:
            return json.loads(self.out)
        except ValueError:
            return None


def _decoded(raw: bytes | str | None) -> str:
    if raw is None:
        return ""
    return raw if isinstance(raw, str) else raw.decode("utf-8", "replace")


class Program:
    """Ein Programm als Unterprozess, jeder Aufruf mit Frist: ``docker`` und, für die Diagnose, ``ss``.
    Tests setzen eine Nachbildung ein."""

    def __init__(self, binary: str = "docker") -> None:
        self.binary = binary

    def __call__(self, *args: str, timeout_s: float = DOCKER_S, merge: bool = False) -> Done:
        """``merge``: stderr in stdout, in der Reihenfolge des Erscheinens (für das Log eines Containers)."""
        try:
            process = subprocess.Popen(
                [self.binary, *args],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT if merge else subprocess.PIPE,
                # Eine eigene Prozessgruppe: docker startet compose als weiteren Prozess, und nach der Frist
                # soll keiner von beiden weiterarbeiten.
                start_new_session=True,
            )
        except OSError as error:
            return Done(-1, "", f"{self.binary} ließ sich nicht starten ({type(error).__name__}).")
        try:
            out, err = process.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            out, err = self._end(process)
            late = f"Frist von {timeout_s:.0f} s überschritten."
            return Done(-1, _decoded(out), f"{late}\n{_decoded(err)}".strip())
        except BaseException:
            self._end(process)
            raise
        return Done(process.returncode, _decoded(out), _decoded(err))

    @staticmethod
    def _end(process: "subprocess.Popen[bytes]") -> tuple[bytes | None, bytes | None]:
        """Beendet den Aufruf samt allem, was er gestartet hat; liefert, was bis dahin ausgegeben war."""
        with contextlib.suppress(OSError):
            if hasattr(os, "killpg"):
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        try:
            return process.communicate(timeout=10)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            return None, None


# --- HTTP ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Reply:
    """Eine Antwort; ``status`` 0: Es kam keine, ``error`` sagt warum."""

    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""
    error: str = ""

    def json(self) -> Any:
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "")


def request(
    method: str,
    url: str,
    *,
    body: bytes | None = None,
    headers: Mapping[str, str] | None = None,
    context: ssl.SSLContext | None = None,
    timeout_s: float = HTTP_S,
) -> Reply:
    """Eine Anfrage, ohne Proxy und ohne einer Weiterleitung zu folgen.

    ``timeout_s`` begrenzt die ganze Anfrage, nicht jeden Schritt für sich: Verbinden, Senden, der Kopf der
    Antwort und jedes Stück ihres Rumpfs bekommen nur, was von der Frist noch übrig ist. Die Frist eines
    Sockets allein gälte je Schritt; ein Rumpf, der tröpfelt, hielte die Anfrage dann beliebig lange offen.
    (Den Kopf liest http.client in einem Zug: Tröpfelte schon er, gälte für ihn noch die Frist je Schritt.)
    """
    parts = urlsplit(url)
    target = parts.path or "/"
    if parts.query:
        target += f"?{parts.query}"
    sent = {"User-Agent": USER_AGENT, **(headers or {})}
    end = time.monotonic() + timeout_s

    def left() -> float:
        remaining = end - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        return remaining

    try:
        connection: http.client.HTTPConnection
        if parts.scheme == "https":
            connection = http.client.HTTPSConnection(
                parts.hostname or "", parts.port, timeout=timeout_s, context=context
            )
        else:
            connection = http.client.HTTPConnection(parts.hostname or "", parts.port, timeout=timeout_s)
        try:
            connection.connect()
            # http.client gibt die Verbindung womöglich schon mit dem Kopf der Antwort ab; gelesen wird
            # weiter über diesen Socket.
            sock = connection.sock
            sock.settimeout(left())
            connection.request(method, target, body=body, headers=sent)
            sock.settimeout(left())
            response = connection.getresponse()
            data = bytearray()
            # Ist die Antwort zu Ende gelesen, hat http.client den Socket womöglich schon geschlossen.
            while len(data) <= BODY_MAX and not response.isclosed():
                sock.settimeout(left())
                piece = response.read1(READ_SIZE)
                if not piece:
                    break
                data += piece
            if len(data) > BODY_MAX:
                return Reply(0, error=f"Die Antwort ist größer als {BODY_MAX} Bytes.")
            announced = response.getheader("Content-Length", "")
            if announced.isdigit() and len(data) < int(announced):
                return Reply(0, error=f"Die Antwort brach nach {len(data)} von {announced} Bytes ab.")
            found = {name.lower(): value for name, value in response.getheaders()}
            return Reply(response.status, found, bytes(data))
        finally:
            connection.close()
    except TimeoutError:
        return Reply(0, error=f"Frist von {timeout_s:.0f} s überschritten")
    except (OSError, http.client.HTTPException) as error:
        return Reply(0, error=f"{type(error).__name__}: {error}")


def describe(reply: Reply) -> str:
    """Eine Antwort in einem Satz für die Diagnose: der Status und, im Fehlerformat von Stowly, Code und
    Meldung. Nie der Rumpf selbst: Die Antwort einer Anmeldung enthält ein Token."""
    if reply.status == 0:
        return f"keine Antwort ({reply.error})"
    error = dig(reply.json(), "error")
    if not isinstance(error, Mapping):
        return f"Status {reply.status}"
    text = f"Status {reply.status} ({error.get('code')}: {error.get('message')}"
    first = dig(error, "details", "errors", 0)
    if isinstance(first, Mapping):
        where = ".".join(str(part) for part in first.get("loc") or [])
        text += f"; {where}: {first.get('msg')}"
    return f"{text})"


def trusting(ca: bytes) -> ssl.SSLContext:
    """Ein Client, der nur dieser Zertifizierungsstelle vertraut (DER) und den Namen im Zertifikat prüft."""
    return ssl.create_default_context(cadata=ca)


def unverified() -> ssl.SSLContext:
    """Ein Client ohne Zertifikatsprüfung: für die Diagnose und, ohne ladbare CA, ausdrücklich benannt."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def fingerprint_of(certificate: bytes) -> str:
    """SHA-256 eines Zertifikats (DER), geschrieben wie in der App: Großbuchstaben mit Doppelpunkten."""
    digest = hashlib.sha256(certificate).hexdigest().upper()
    return ":".join(digest[index : index + 2] for index in range(0, len(digest), 2))


# --- Der Lauf --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Site:
    """Die Ports auf diesem Rechner, über die der Prüfstand Stowly und seine Registry erreicht. Sie stehen
    so in der Compose-Datei; nur Tests nehmen andere."""

    http_port: int = 8010
    https_port: int = 8443
    registry_port: int = 5000

    @property
    def http(self) -> str:
        return f"http://127.0.0.1:{self.http_port}"

    @property
    def https(self) -> str:
        return f"https://127.0.0.1:{self.https_port}"

    @property
    def registry(self) -> str:
        return f"127.0.0.1:{self.registry_port}"

    @property
    def repository(self) -> str:
        """Unter diesem Namen liegen 0.6.1 und der Kandidat in der Registry des Laufs."""
        return f"{self.registry}/stowly"

    @property
    def ports(self) -> tuple[int, int, int]:
        return self.http_port, self.https_port, self.registry_port


@dataclass
class Owned:
    """Was dieser Lauf angelegt hat. Nur das räumt er wieder weg."""

    containers: list[str] = field(default_factory=list)
    volumes: list[str] = field(default_factory=list)
    networks: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    # Ordner, in die ein Container geschrieben hat: Darin liegen Dateien von root und von uid 10001.
    data_folders: list[Path] = field(default_factory=list)
    folders: list[Path] = field(default_factory=list)

    def add(self, kind: list[Any], *names: Any) -> None:
        for name in names:
            if name and name not in kind:
                kind.append(name)

    def __bool__(self) -> bool:
        return any((self.containers, self.volumes, self.networks, self.tags, self.data_folders, self.folders))


class Run:
    """Ein Lauf: der Kandidat, die Werkzeuge (docker, HTTP, Uhr) und was der Lauf angelegt hat."""

    def __init__(
        self,
        *,
        image: str,
        compose: Path,
        report: Report,
        site: Site | None = None,
        docker: Callable[..., Done] | None = None,
        clock: Clock | None = None,
        total_s: float = TOTAL_S,
    ) -> None:
        self.image = image
        self.compose = compose
        self.report = report
        self.mask = report.mask
        self.site = site or Site()
        self.clock = clock or Clock()
        self.total_s = total_s
        self.deadline = Deadline(self.clock, total_s)
        self.owned = Owned()
        self.candidate: dict[str, Any] = {}
        self.facts = ""
        self._docker = docker or Program()

    # ------------------------------------------------------------------ Werkzeuge

    def docker(
        self,
        *args: str,
        timeout_s: float = DOCKER_S,
        show: str | None = None,
        quiet: bool = False,
        merge: bool = False,
    ) -> Done:
        """Ein Aufruf von docker, höchstens bis zur Gesamtfrist. Was nicht ``quiet`` ist, steht im Log;
        ``show`` ersetzt dort die Argumente (bei sehr langen)."""
        limit = self.deadline.within(timeout_s)
        if not quiet:
            self.report.line(f"$ docker {' '.join(args) if show is None else show}")
        done = self._docker(*args, timeout_s=limit, merge=merge)
        if not quiet and not done.ok:
            self.report.line(f"  endet mit {done.code}")
            self.report.quote(done.text, lines=12)
        return done

    def http(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        context: ssl.SSLContext | None = None,
        timeout_s: float = HTTP_S,
    ) -> Reply:
        limit = self.deadline.within(timeout_s)
        return request(method, url, body=body, headers=headers, context=context, timeout_s=limit)

    def wait[T](self, probe: Callable[[], T | None], *, timeout_s: float, interval_s: float) -> Waited[T]:
        """``wait_until``, höchstens bis zur Gesamtfrist des Laufs; ``OutOfTime``, wenn sie schon um ist."""
        started = self.clock.monotonic()
        limit = self.deadline.within(timeout_s)
        answer = wait_until(self.clock, probe, timeout_s=limit, interval_s=interval_s)
        return Waited(answer, self.clock.monotonic() - started, answer is None and limit < timeout_s)

    def api(
        self, method: str, path: str, body: Any = None, *, token: str | None = None, timeout_s: float = HTTP_S
    ) -> Reply:
        """Die Schnittstelle von Stowly, von außen über den veröffentlichten HTTP-Port, wie die App."""
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return self.http(method, f"{self.site.http}{path}", body=data, headers=headers, timeout_s=timeout_s)

    def text(self, foreign: str, lines: int, width: int = 300) -> str:
        """Fremder Text für eine Diagnose: entschärft und ohne Testwerte, und erst dann gekürzt. Ein
        Testwert, den das Kürzen halbiert, entginge sonst der Maske."""
        return tail(self.mask.hide(clean(foreign)), lines, width)

    # ------------------------------------------------------------------ Was Docker kennt

    def container(self, name: str) -> dict[str, Any] | None:
        """``inspect`` eines Containers; ``None``, wenn es ihn nicht gibt (oder Docker nicht antwortet)."""
        found = dig(self.docker("container", "inspect", name, quiet=True).data(), 0)
        return found if isinstance(found, dict) else None

    def image_info(self, reference: str) -> dict[str, Any] | None:
        """``inspect`` eines lokalen Images; ``None``, wenn es das nicht gibt."""
        found = dig(self.docker("image", "inspect", reference, quiet=True).data(), 0)
        return found if isinstance(found, dict) else None

    def listing(self, *args: str) -> set[str]:
        """Eine Liste von Docker, ein Eintrag je Zeile. ``Problem``, wenn Docker nicht antwortet: Ohne die
        Liste wüsste der Lauf nicht, was es schon gibt."""
        done = self.docker(*args, quiet=True)
        if not done.ok:
            detail = self.text(done.text, 2) or f"Exit-Code {done.code}"
            raise Problem(f"Docker antwortet nicht (docker {' '.join(args[:2])}): {detail}")
        return {line.strip() for line in done.out.splitlines() if line.strip()}

    def container_names(self) -> set[str]:
        names: set[str] = set()
        for line in self.listing("ps", "--all", "--format", "{{.Names}}"):
            names.update(part.strip() for part in line.split(","))
        return names

    def volumes(self) -> set[str]:
        return self.listing("volume", "ls", "--format", "{{.Name}}")

    def networks(self) -> set[str]:
        return self.listing("network", "ls", "--format", "{{.Name}}")

    def tags(self) -> set[str]:
        return self.listing("image", "ls", "--format", "{{.Repository}}:{{.Tag}}")

    # ------------------------------------------------------------------ Ordner

    def new_folder(self, prefix: str) -> Path:
        folder = Path(tempfile.mkdtemp(prefix=prefix))
        self.owned.add(self.owned.folders, folder)
        return folder

    def new_data_folder(self) -> Path:
        """Ein Ordner des Rechners für ``/data``, beschreibbar für den Benutzer des Containers (uid 10001),
        wie ein Ordner, den DSM über seine Oberfläche anlegt."""
        folder = Path(tempfile.mkdtemp(prefix="stowly-image-test-data-"))
        self.owned.add(self.owned.data_folders, folder)
        os.chmod(folder, 0o777)
        return folder


# --- Schutz: nie etwas anfassen, das der Lauf nicht selbst angelegt hat --------------------------------


def familiar(reference: str) -> str:
    """Ein Image-Name, wie Docker ihn in seinen Listen führt: ohne ``docker.io/`` und ``library/``, mit
    Tag."""
    for prefix in ("docker.io/", "index.docker.io/"):
        if reference.startswith(prefix):
            reference = reference[len(prefix) :]
            break
    reference = reference.removeprefix("library/")
    return reference if ":" in reference.rsplit("/", 1)[-1] else f"{reference}:latest"


def port_trouble(port: int) -> str | None:
    """Warum der Port auf diesem Rechner nicht frei ist; ``None``, wenn er frei ist."""
    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=0.25):
        return "unter 127.0.0.1 nimmt schon jemand Verbindungen an"
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "posix":
            # Wie Docker selbst: Eine eben geschlossene Verbindung auf dem Port stört nicht, wohl aber,
            # wer dort Verbindungen annimmt.
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("0.0.0.0", port))
    except OSError as error:
        # Belegt (EADDRINUSE) oder aus einem anderen Grund nicht zu haben: Dann startet der Lauf lieber
        # nicht.
        reason = errno.errorcode.get(error.errno or 0) or type(error).__name__
        return f"er lässt sich nicht binden ({reason})"
    finally:
        probe.close()
    return None


def port_holders(run: Run, port: int) -> str:
    """Wer den Port hält, soweit es sich ohne weitere Rechte sagen lässt: laufende Container, die ihn
    veröffentlichen, und was ``ss`` über den lauschenden Socket weiß (den Prozess nennt es nur, wenn er
    diesem Benutzer gehört). Leer, wenn beides nichts ergibt; ``ss`` gibt es nur unter Linux."""
    found: list[str] = []
    shown = run.docker("ps", "--format", "{{.Names}} {{.Ports}}", quiet=True)
    found += [f"Container {line}" for line in shown.out.splitlines() if f":{port}->" in line]
    listening = Program("ss")("-H", "-ltnp", f"sport = :{port}", timeout_s=run.deadline.within(10.0))
    if listening.ok:
        found += [f"ss: {' '.join(line.split())}" for line in listening.out.splitlines() if line.strip()]
    return run.text("\n".join(found), 4, 200).replace("\n", "; ")


def occupied(run: Run) -> list[str]:
    """Was es schon gibt, obwohl der Lauf es selbst anlegen will; leer heißt: Der Weg ist frei.

    Geprüft wird alles, gleich welche Stufen laufen. ``Problem``, wenn Docker nicht antwortet.
    """
    site = run.site
    found = [
        f"Container {name}" for name in sorted(run.container_names() & {SERVER, UPDATER, PREVIOUS, REGISTRY})
    ]
    found += [f"Volume {name}" for name in sorted(run.volumes() & {VOLUME})]
    found += [f"Netz {name}" for name in sorted(run.networks() & {NETWORK})]
    names = {f"{site.repository}:{OLD_VERSION}", f"{site.repository}:{NEW_VERSION}"}
    if familiar(run.image) != PUBLISHED_IMAGE:
        names.add(PUBLISHED_IMAGE)
    found += [f"Image-Name {name}" for name in sorted(run.tags() & names)]
    for port in site.ports:
        reason = port_trouble(port)
        if reason is not None:
            holders = port_holders(run, port)
            found.append(f"Port {port} ist nicht frei ({reason}{f'; {holders}' if holders else ''})")
    return found


def untag(run: Run, reference: str) -> bool:
    """Nimmt einem Image einen Namen wieder weg, den der Lauf vergeben hat; liefert, ob er weg ist.

    Nie das Image selbst: Wäre es sein einziger Name, löschte ``docker image rm`` das Image mit. Dann bleibt
    der Name stehen.
    """
    info = run.image_info(reference)
    if info is None:
        return True
    others = [name for name in info.get("RepoTags") or [] if familiar(str(name)) != familiar(reference)]
    return bool(others) and run.docker("image", "rm", reference, quiet=True).ok


def cleanup(run: Run) -> None:
    """Räumt weg, was der Lauf angelegt hat, auch nach einem Fehler, und nie etwas anderes. Wirft nicht:
    Was sich nicht entfernen ließ, steht als Hinweis am Lauf."""
    owned = run.owned
    if not owned:
        return
    report = run.report
    report.line()
    report.line("=== Aufräumen ===")
    # Eine eigene Frist: Aufgeräumt wird auch, wenn die Gesamtfrist der Stufen um ist.
    total, run.deadline = run.deadline, Deadline(run.clock, CLEANUP_S)
    left: list[str] = []
    try:
        # Der Updater zuerst: Er soll nichts mehr anlegen, während aufgeräumt wird. Was ein Aufruf von ihm
        # danach noch zu Ende brachte, nimmt der zweite Durchgang mit.
        for _attempt in range(2):
            for name in sorted(owned.containers, key=lambda name: name != UPDATER):
                run.docker("rm", "--force", "--volumes", name, quiet=True)
        for name in owned.volumes:
            run.docker("volume", "rm", name, quiet=True)
        for name in owned.networks:
            run.docker("network", "rm", name, quiet=True)
        for name in owned.tags:
            untag(run, name)
        for folder in owned.data_folders:
            # Die Dateien gehören root (Updater) und uid 10001 (Server): Ein Container löscht sie als root.
            run.docker(
                *("run", "--rm", "--network", "none", "--user", "0:0", "--entrypoint", "find"),
                *("--volume", f"{folder}:/data", run.image, "/data", "-mindepth", "1", "-delete"),
                quiet=True,
            )
        for folder in (*owned.data_folders, *owned.folders):
            shutil.rmtree(folder, ignore_errors=True)
            if folder.exists():
                left.append(f"Ordner {folder}")
        names = run.container_names()
        left += [f"Container {name}" for name in owned.containers if name in names]
        left += [f"Volume {name}" for name in sorted(run.volumes() & set(owned.volumes))]
        left += [f"Netz {name}" for name in sorted(run.networks() & set(owned.networks))]
        left += [f"Image-Name {name}" for name in sorted(run.tags() & {familiar(tag) for tag in owned.tags})]
    except Problem as problem:
        left.append(f"unklar, was noch da ist ({problem})")
    except Exception as error:  # Aufräumen darf den Lauf nicht mit einem zweiten Fehler beenden
        left.append(f"unklar, was noch da ist ({type(error).__name__})")
    finally:
        run.deadline = total
    if left:
        report.warning(TITLE, f"Nach dem Aufräumen noch da: {'; '.join(left)}.")
    else:
        report.line("Alles entfernt, was der Lauf angelegt hat.")
    run.owned = Owned()


def wait_for_free_way(run: Run) -> None:
    """Vor einer Stufe: Namen und Ports sind (wieder) frei. Docker gibt einen Port erst frei, wenn der
    Container ganz entfernt ist; so lange wartet der Lauf kurz. ``Problem``, wenn etwas im Weg bleibt."""
    free = run.wait(lambda: None if occupied(run) else True, timeout_s=PORT_FREE_S, interval_s=2.0)
    if free.answer is None:
        raise Problem(
            f"Schon vorhanden: {'; '.join(occupied(run))}. Der Prüfstand fasst nur an, was er selbst "
            "angelegt hat, und hat nichts gelöscht."
        )


# --- Die Compose-Datei -----------------------------------------------------------------------------

_YAML_BLOCK = re.compile(r"^```yaml[ \t]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)
_IMAGE_LINE = re.compile(r"^([ \t]+)image:[ \t]*\S")
# Die freiwilligen Zeilen aus docs/betrieb.md, Abschnitt 3; so lief die Compose-Datei bis 0.6.1.
HARDENING = (
    "security_opt:",
    "  - no-new-privileges:true",
    "cap_drop:",
    "  - ALL",
    "logging:",
    "  driver: json-file",
    "  options:",
    '    max-size: "10m"',
    '    max-file: "3"',
)


def compose_from_markdown(text: str) -> str:
    """Der erste ``yaml``-Block, der mit ``services:`` beginnt, Zeichen für Zeichen."""
    for block in _YAML_BLOCK.finditer(text.replace("\r\n", "\n")):
        if block.group(1).startswith("services:"):
            return block.group(1)
    raise Problem('Kein yaml-Block, der mit "services:" beginnt.')


def read_compose(path: Path) -> str:
    """Die Compose-Datei: die Datei selbst oder, bei einer Markdown-Datei, ihr Block zum Kopieren."""
    try:
        text = path.read_bytes().decode("utf-8").removeprefix("\ufeff").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError) as error:
        raise Problem(f"{path.name} lässt sich nicht lesen ({type(error).__name__}).") from None
    if path.suffix.lower() != ".md":
        return text
    try:
        return compose_from_markdown(text)
    except Problem as problem:
        raise Problem(f"{path.name}: {problem}") from None


def with_hardening(compose: str) -> str:
    """Die Compose-Datei mit den freiwilligen Zeilen: Log begrenzen, ``cap_drop: ALL``, ``no-new-privileges``.

    Sie kommen hinter die Zeile ``image:`` des einen Dienstes, so eingerückt wie sie.
    """
    lines = compose.split("\n")
    found = [
        (index, match.group(1)) for index, line in enumerate(lines) if (match := _IMAGE_LINE.match(line))
    ]
    if len(found) != 1:
        raise Problem(f"Erwartet ist genau ein Dienst mit einer Zeile image:, gefunden sind {len(found)}.")
    index, indent = found[0]
    for key in ("security_opt", "cap_drop", "logging"):
        if any(line.startswith(f"{indent}{key}:") for line in lines):
            raise Problem(f"Die Compose-Datei hat schon eine Zeile {key}:.")
    return "\n".join([*lines[: index + 1], *(f"{indent}{line}" for line in HARDENING), *lines[index + 1 :]])


def compose_problems(config: Any, site: Site) -> list[str]:
    """Was an einer Compose-Datei anders ist, als der Prüfstand voraussetzt, gelesen aus
    ``docker compose config --format json``. Er startet nur, was unter den Namen und Ports entsteht, die er
    vorher frei gefunden hat, und was den Kandidaten unter dem veröffentlichten Namen nimmt."""
    services = dig(config, "services")
    if not isinstance(services, Mapping) or len(services) != 1:
        return ["Erwartet ist genau ein Dienst."]
    service = next(iter(services.values()))
    problems = []
    if dig(service, "image") != PUBLISHED_IMAGE:
        problems.append(f"image ist {dig(service, 'image')!r}, erwartet {PUBLISHED_IMAGE}")
    if dig(service, "build") is not None:
        problems.append("der Dienst baut selbst (build)")
    if dig(service, "container_name") != SERVER:
        problems.append(f"container_name ist {dig(service, 'container_name')!r}, erwartet {SERVER}")
    published = sorted(str(dig(port, "published")) for port in dig(service, "ports") or [])
    if published != sorted([str(site.http_port), str(site.https_port)]):
        problems.append(f"veröffentlichte Ports {published}, erwartet {site.http_port}, {site.https_port}")
    volumes = dig(config, "volumes")
    if not isinstance(volumes, Mapping):
        volumes = {}
    names = {key: dig(value, "name") or key for key, value in volumes.items()}
    if sorted(names.values()) != [VOLUME] or any(dig(value, "external") for value in volumes.values()):
        problems.append(f"Volumes {sorted(names.values())}, erwartet genau {VOLUME} (nicht extern)")
    mounts = dig(service, "volumes") or []
    if [(dig(mount, "type"), names.get(dig(mount, "source")), dig(mount, "target")) for mount in mounts] != [
        ("volume", VOLUME, "/data")
    ]:
        problems.append(f"erwartet ist genau das Volume {VOLUME} unter /data")
    networks = dig(config, "networks") or {}
    if isinstance(networks, Mapping) and any(
        dig(value, "external") or (dig(value, "name") or NETWORK) != NETWORK for value in networks.values()
    ):
        problems.append(f"ein anderes Netz als {NETWORK}")
    return problems


def compose(run: Run, file: Path, *args: str, timeout_s: float = DOCKER_S, quiet: bool = False) -> Done:
    """``docker compose`` mit dieser Datei, unter dem Projektnamen des Laufs."""
    return run.docker(
        *("compose", "--project-name", PROJECT, "--file", str(file), *args),
        timeout_s=timeout_s,
        show=f"compose --project-name {PROJECT} --file {file.name} {' '.join(args)}",
        quiet=quiet,
    )


# --- Images und Container --------------------------------------------------------------------------


def same_content(first: Mapping[str, Any], second: Mapping[str, Any]) -> bool:
    """Dieselben Schichten, dieselbe Konfiguration, derselbe Zeitpunkt des Baus: dasselbe Image, auch wenn
    Docker zwei IDs führt. Mit dem Image-Speicher von containerd kann der Weg durch eine Registry die ID
    ändern."""
    layers = dig(first, "RootFS", "Layers")
    return (
        bool(layers)
        and layers == dig(second, "RootFS", "Layers")
        and first.get("Config") == second.get("Config")
        and first.get("Created") == second.get("Created")
    )


def health_of(info: Mapping[str, Any] | None) -> str:
    """Wie es einem Container geht: ``healthy``, ``starting`` oder ``unhealthy``; läuft er nicht, sein
    Zustand (``exited`` …); ``fehlt``, wenn es ihn nicht gibt."""
    if info is None:
        return "fehlt"
    status = str(dig(info, "State", "Status") or "unbekannt")
    if status != "running":
        return status
    return str(dig(info, "State", "Health", "Status") or "ohne Healthcheck")


def wait_healthy(run: Run, name: str = SERVER, timeout_s: float = HEALTH_WAIT_S) -> tuple[str, Waited[str]]:
    """Wartet auf ``healthy``; liefert den letzten Stand und wie das Warten endete. Was nicht mehr healthy
    wird (beendet, unhealthy, von Docker neu gestartet, ohne Healthcheck), beendet das Warten sofort."""
    last = "fehlt"

    def probe() -> str | None:
        nonlocal last
        info = run.container(name)
        last = health_of(info)
        if info is not None and info.get("RestartCount"):
            last = f"von Docker {info['RestartCount']}-mal neu gestartet ({last})"
            return last
        return None if last in ("starting", "created") else last

    waited = run.wait(probe, timeout_s=timeout_s, interval_s=HEALTH_POLL_S)
    return last, waited


def containers_parts(run: Run, *names: str, logs: int = 8) -> tuple[list[str], list[str]]:
    """Für eine Diagnose: je Container eine Zeile mit Zustand, Health, Exit-Code und Image, und getrennt
    davon die letzte Ausgabe der Probe und die letzten Logzeilen."""
    states: list[str] = []
    texts: list[str] = []
    for name in names:
        info = run.container(name)
        if info is None:
            states.append(f"{name}: fehlt")
            continue
        state = f"{name}: {health_of(info)}"
        if dig(info, "State", "Status") != "running":
            state += f", Exit-Code {dig(info, 'State', 'ExitCode')}"
        if info.get("RestartCount"):
            state += f", {info['RestartCount']}-mal neu gestartet"
        states.append(f"{state}, Image {short(info.get('Image'))}")
        probe = dig(info, "State", "Health", "Log", -1, "Output")
        if isinstance(probe, str) and probe.strip() and health_of(info) != "healthy":
            texts.append(f"Probe {name}: {run.text(probe, 2, 200)}")
        shown = run.docker("logs", "--tail", str(logs * 2), name, quiet=True, merge=True)
        text = run.text(shown.out, logs, 200)
        if text:
            texts.append(f"Log {name}:\n{text}")
    return states, texts


def containers_report(run: Run, *names: str, logs: int = 8) -> str:
    """Zustand, Health und die letzten Logzeilen der Container, für eine Diagnose."""
    states, texts = containers_parts(run, *names, logs=logs)
    return "\n".join([*states, *texts])


def runs_image(run: Run, s: StageReport, name: str, wanted: Mapping[str, Any], what: str) -> bool:
    """Läuft im Container ``stowly`` genau dieses Image? Verglichen wird die Image-ID."""
    info = run.container(SERVER)
    if info is None:
        return s.fail(name, expected=f"der Container {SERVER} mit {what}", got="Es gibt ihn nicht.")
    running_id = str(info.get("Image") or "")
    if running_id and running_id == wanted.get("Id"):
        return s.ok(name, short(running_id))
    running = run.image_info(running_id) if running_id else None
    if running is not None and same_content(running, wanted):
        run.report.warning(
            f"{TITLE}, Stufe {s.number}",
            f"{name}: Docker führt zwei IDs für dasselbe Image ({short(running_id)} und "
            f"{short(wanted.get('Id'))}); verglichen wurden Schichten, Konfiguration und Zeitpunkt des Baus.",
        )
        return s.ok(name, "gleicher Inhalt, andere ID")
    names = ", ".join(dig(running, "RepoTags") or []) or "ohne Namen"
    return s.expect(
        name,
        False,
        expected=f"Image-ID {short(wanted.get('Id'))} ({what})",
        got=f"{short(running_id)} ({names})",
        diagnosis=lambda: containers_report(run, SERVER, logs=4),
    )


def expect_healthy(run: Run, s: StageReport, name: str) -> bool:
    status, waited = wait_healthy(run)
    return s.expect(
        name,
        status == "healthy",
        expected=f"healthy nach höchstens {HEALTH_WAIT_S:.0f} s",
        got=f"{status} {waited.after}",
        diagnosis=lambda: containers_report(run, SERVER),
        note=waited.after,
    )


# --- Prüfungen von außen: über die veröffentlichten Ports, wie ein Gerät im Heimnetz -------------------

_ROOT_ELEMENT = re.compile(r"""id=["']?root\b""")
_SCRIPT = re.compile(r"""(?:src|href)=["'](/assets/[^"']+\.js)["']""")
PI_BUNDLE_FILES = ("stowly/pi/install.sh", "stowly/print/pyproject.toml")


def check_health(run: Run, s: StageReport, name: str) -> Any:
    """``GET /api/health`` über den HTTP-Port; liefert die Antwort als JSON."""
    reply = run.http("GET", f"{run.site.http}/api/health")
    body = reply.json()
    ok = reply.status == 200 and dig(body, "app") == "stowly" and dig(body, "status") == "ok"
    s.expect(
        name,
        ok,
        expected='Status 200 mit "app": "stowly" und "status": "ok"',
        got=describe(reply),
        diagnosis=lambda: containers_report(run, SERVER),
        note=f"Version {dig(body, 'version')}",
    )
    return body if ok else None


def check_web_app(run: Run, s: StageReport, name: str) -> bool:
    """Die Web-App: ``index.html`` und das Skript, das sie lädt."""
    page = run.http("GET", f"{run.site.http}/")
    text = page.body.decode("utf-8", "replace")
    if page.status != 200 or "text/html" not in page.content_type or not _ROOT_ELEMENT.search(text):
        hint = " (so antwortet ein Image ohne gebaute Web-App)" if page.status == 503 else ""
        return s.fail(
            name,
            expected='Status 200, text/html, mit dem Element id="root"',
            got=f"{describe(page)}{hint}, Content-Type {page.content_type or 'fehlt'}, {len(text)} Zeichen",
        )
    script = _SCRIPT.search(text)
    if script is None:
        return s.fail(name, expected="index.html nennt ein Skript unter /assets/", got="keins gefunden")
    loaded = run.http("GET", f"{run.site.http}{script.group(1)}")
    return s.expect(
        name,
        loaded.status == 200 and "javascript" in loaded.content_type and bool(loaded.body),
        expected=f"{script.group(1)}: Status 200, JavaScript",
        got=f"{describe(loaded)}, Content-Type {loaded.content_type or 'fehlt'}, {len(loaded.body)} Bytes",
    )


def fetch_ca(run: Run, s: StageReport, name: str) -> bytes | None:
    """Das Zertifikat der Zertifizierungsstelle von Stowly (DER), ohne Anmeldung: ``/api/setup/ca.crt``."""
    reply = run.http("GET", f"{run.site.http}/api/setup/ca.crt")
    usable = reply.status == 200
    if usable:
        try:
            trusting(reply.body)
        except (ssl.SSLError, ValueError):
            usable = False
    s.expect(
        name,
        usable,
        expected="Status 200 mit einem Zertifikat (DER)",
        got=f"{describe(reply)}, {len(reply.body)} Bytes",
    )
    return reply.body if usable else None


def check_https(run: Run, s: StageReport, name: str, ca: bytes | None) -> bool:
    """``GET /api/health`` über den HTTPS-Port, geprüft gegen ``ca``. Ohne CA zählt nur, dass HTTPS
    antwortet; die Prüfung heißt dann auch so."""
    url = f"{run.site.https}/api/health"
    if ca is None:
        name = f"{name} (ohne Zertifikatsprüfung)"
        reply = run.http("GET", url, context=unverified())
    else:
        reply = run.http("GET", url, context=trusting(ca))
    ok = reply.status == 200 and dig(reply.json(), "app") == "stowly"

    def diagnosis() -> str:
        parts = []
        if ca is not None and reply.status == 0:
            # Trennt „HTTPS antwortet nicht" von „das Zertifikat passt nicht zur CA oder zur Adresse".
            parts.append(f"Ohne Zertifikatsprüfung: {describe(run.http('GET', url, context=unverified()))}.")
        parts.append(containers_report(run, SERVER, logs=6))
        return "\n".join(parts)

    return s.expect(
        name, ok, expected='Status 200 mit "app": "stowly"', got=describe(reply), diagnosis=diagnosis
    )


def check_pi_bundle(run: Run, s: StageReport, name: str) -> bool:
    """Das Paket für den Raspberry Pi, ohne Anmeldung: ein lesbares tar.gz mit ``pi/`` und dem Druckdienst,
    und das Startskript nennt genau seine SHA-256."""
    bundle = run.http("GET", f"{run.site.http}/api/pi/bundle.tar.gz")
    names: set[str] = set()
    trouble = ""
    if bundle.status == 200:
        try:
            with tarfile.open(fileobj=io.BytesIO(bundle.body), mode="r:gz") as archive:
                names = set(archive.getnames())
        except (tarfile.TarError, OSError, EOFError) as error:
            trouble = f", kein lesbares tar.gz ({type(error).__name__})"
    script = run.http("GET", f"{run.site.http}/api/pi/install.sh")
    digest = hashlib.sha256(bundle.body).hexdigest()
    missing = [wanted for wanted in PI_BUNDLE_FILES if wanted not in names]
    named = script.status == 200 and digest in script.body.decode("utf-8", "replace")
    return s.expect(
        name,
        bundle.status == 200 and not missing and named,
        expected=f"ein tar.gz mit {' und '.join(PI_BUNDLE_FILES)}; /api/pi/install.sh nennt seine SHA-256",
        got=(
            f"Paket: {describe(bundle)}, {len(bundle.body)} Bytes{trouble}"
            + (f", es fehlt {', '.join(missing)}" if bundle.status == 200 and not trouble and missing else "")
            + f"; Startskript: {describe(script)}"
            + ("" if named or script.status != 200 else ", nennt eine andere SHA-256")
        ),
        note=f"{len(bundle.body) // 1024} KB",
    )


def checks_from_outside(run: Run, s: StageReport, label: str = "", *, ca: bytes | None = None) -> bool:
    """Was ein Gerät im Heimnetz sieht: Health und die Web-App über HTTP, HTTPS, das Pi-Paket.

    ``ca``: die Zertifizierungsstelle, der die Geräte schon vertrauen (nach einem Update die von vorher).
    Ohne Angabe holt die Prüfung sie ohne Anmeldung vom Server. Liefert ``False``, wenn über HTTP niemand
    antwortet: Dann entfällt der Rest, er sagte dasselbe noch dreimal.
    """
    site = run.site
    health = check_health(run, s, f"{label}/api/health über {site.http_port}")
    if health is None and run.http("GET", f"{site.http}/api/health").status == 0:
        return False
    check_web_app(run, s, f"{label}Web-App samt Skript")
    if ca is None:
        ca = fetch_ca(run, s, f"{label}CA ohne Anmeldung geladen")
        check_https(run, s, f"{label}HTTPS über {site.https_port}, gegen die CA geprüft", ca)
    else:
        check_https(run, s, f"{label}HTTPS über {site.https_port}, gegen die CA von vorher geprüft", ca)
    check_pi_bundle(run, s, f"{label}Pi-Paket")
    return True


def first_password(run: Run, s: StageReport, name: str) -> tuple[str, str] | None:
    """Setzt das erste Haushalts-Passwort über die Schnittstelle, wie die App beim ersten Öffnen. Liefert
    Passwort und Geräte-Token; beide stehen ab jetzt in der Maske."""
    password = run.mask.add(secrets.token_urlsafe(18))
    reply = run.api("POST", "/api/setup/password", {"password": password, "device_name": DEVICE})
    token = dig(reply.json(), "token")
    if isinstance(token, str):
        run.mask.add(token)
    if not s.expect(
        name,
        reply.status == 200 and isinstance(token, str) and bool(token),
        expected="Status 200 mit einem Geräte-Token",
        got=describe(reply),
        diagnosis=lambda: containers_report(run, SERVER, logs=6),
    ):
        return None
    return password, str(token)


def login(run: Run, s: StageReport, name: str, password: str) -> bool:
    """Die Anmeldung mit dem Haushalts-Passwort (legt ein weiteres Gerät an)."""
    reply = run.api("POST", "/api/auth/login", {"password": password, "device_name": f"{DEVICE} (Anmeldung)"})
    token = dig(reply.json(), "token")
    if isinstance(token, str):
        run.mask.add(token)
    return s.expect(
        name,
        reply.status == 200 and isinstance(token, str) and bool(token),
        expected="Status 200 mit einem Geräte-Token",
        got=describe(reply),
    )


# --- Stufe 2: Compose ------------------------------------------------------------------------------


def stage_compose(run: Run, s: StageReport) -> None:
    """Stufe 2: die Compose-Datei zum Kopieren, unverändert, und einmal mit den freiwilligen Härtungszeilen.

    Die Datei nennt das veröffentlichte Image. Damit der Kandidat läuft und nicht dieses, bekommt er lokal
    dessen Namen, und ``up`` lädt nichts (``--pull never``). Dass es so ist, zeigt die Image-ID des
    Containers.
    """
    try:
        text = read_compose(run.compose)
        hardened_text = with_hardening(text)
    except Problem as problem:
        s.fail(
            "Compose-Datei gelesen", expected=f"eine Compose-Datei in {run.compose.name}", got=str(problem)
        )
        return
    folder = run.new_folder("stowly-image-test-compose-")
    plain, hardened = folder / "docker-compose.yml", folder / "docker-compose.haertung.yml"
    # Bytes, damit kein Zeilenende wandert: Gefahren wird die Datei, wie sie dasteht.
    plain.write_bytes(text.encode("utf-8"))
    hardened.write_bytes(hardened_text.encode("utf-8"))
    run.report.line(f"Compose-Datei aus {run.compose.name}:")
    run.report.quote(text)

    version = run.docker("compose", "version", "--short")
    if not s.expect(
        "docker compose ist da",
        version.ok,
        expected="docker compose version endet mit 0",
        got=version.text,
        note=version.out.strip(),
    ):
        return
    for file, name in (
        (plain, "Compose-Datei passt zum Prüfstand"),
        (hardened, "Härtung: Compose nimmt die Zeilen an"),
    ):
        shown = compose(run, file, "config", "--format", "json", quiet=True)
        config = shown.data()
        problems = compose_problems(config, run.site) if config is not None else [run.text(shown.text, 4)]
        if not s.expect(
            name,
            not problems,
            expected=f"ein Dienst {SERVER} aus {PUBLISHED_IMAGE}, Ports {run.site.http_port} und "
            f"{run.site.https_port}, Volume {VOLUME}",
            got="; ".join(problems),
        ):
            return

    if familiar(run.image) != PUBLISHED_IMAGE:
        run.owned.add(run.owned.tags, PUBLISHED_IMAGE)
        tagged = run.docker("tag", run.image, PUBLISHED_IMAGE)
        if not tagged.ok:
            s.fail(
                f"Kandidat heißt lokal {PUBLISHED_IMAGE}", expected="docker tag endet mit 0", got=tagged.text
            )
            return
    compose_pass(run, s, plain, label="", hardened=False)
    compose_pass(run, s, hardened, label="Härtung: ", hardened=True)


def compose_pass(run: Run, s: StageReport, file: Path, *, label: str, hardened: bool) -> None:
    """Ein Durchgang mit einer Compose-Datei: hoch, von außen prüfen, wieder weg samt Volume."""
    run.owned.add(run.owned.containers, SERVER)
    run.owned.add(run.owned.volumes, VOLUME)
    run.owned.add(run.owned.networks, NETWORK)
    finished = False
    try:
        if not compose_up(run, s, file, f"{label}up ohne Nachladen"):
            return
        if not runs_image(run, s, f"{label}es läuft der Kandidat (Image-ID)", run.candidate, "der Kandidat"):
            return
        if hardened:
            check_hardening(run, s, f"{label}die Zeilen wirken")
        expect_healthy(run, s, f"{label}healthy")
        if not checks_from_outside(run, s, label):
            return
        if not hardened:
            restart_keeps_password(run, s, file)
        finished = True
    finally:
        down = compose(run, file, "down", "--volumes", timeout_s=DOWN_S)
        if finished and not hardened:
            left = sorted(({SERVER} & run.container_names()) | ({VOLUME} & run.volumes()))
            s.expect(
                "down -v räumt auf",
                down.ok and not left,
                expected="docker compose down -v endet mit 0, nichts bleibt",
                got=f"Exit-Code {down.code}, noch da: {', '.join(left) or 'nichts'}. "
                + run.text(down.text, 2),
            )


def compose_up(run: Run, s: StageReport, file: Path, name: str) -> bool:
    up = compose(run, file, "up", "--detach", "--pull", "never", timeout_s=UP_S)
    return s.expect(
        name,
        up.ok,
        expected="docker compose up -d --pull never endet mit 0",
        got=f"Exit-Code {up.code}: {run.text(up.text, 3)}",
        diagnosis=lambda: containers_report(run, SERVER),
    )


def check_hardening(run: Run, s: StageReport, name: str) -> bool:
    """Stehen die freiwilligen Zeilen wirklich am Container? Sonst prüfte der Durchgang dasselbe wieder."""
    host = dig(run.container(SERVER), "HostConfig") or {}
    drops = [str(entry).upper() for entry in host.get("CapDrop") or []]
    options = [str(entry).replace("=", ":") for entry in host.get("SecurityOpt") or []]
    limits = (dig(host, "LogConfig", "Type"), dig(host, "LogConfig", "Config", "max-size"))
    return s.expect(
        name,
        drops == ["ALL"]
        and any(option in ("no-new-privileges", "no-new-privileges:true") for option in options)
        and limits == ("json-file", "10m")
        and dig(host, "LogConfig", "Config", "max-file") == "3",
        expected="CapDrop ALL, no-new-privileges, Log json-file mit max-size 10m und max-file 3",
        got=f"CapDrop {drops}, SecurityOpt {options}, Log {json.dumps(host.get('LogConfig'))}",
    )


def restart_keeps_password(run: Run, s: StageReport, file: Path) -> None:
    """Passwort setzen, ``down`` ohne ``-v`` und ``up``: Das Volume bleibt, also gilt die Anmeldung noch."""
    made = first_password(run, s, "erstes Passwort gesetzt")
    if made is None:
        return
    password, token = made
    down = compose(run, file, "down", timeout_s=DOWN_S)
    names, volumes = run.container_names(), run.volumes()
    if not s.expect(
        "down ohne -v: Volume bleibt",
        down.ok and SERVER not in names and VOLUME in volumes,
        expected=f"docker compose down endet mit 0, kein Container {SERVER} mehr, das Volume {VOLUME} bleibt",
        got=f"Exit-Code {down.code}, Container {'noch da' if SERVER in names else 'weg'}, "
        f"Volume {'da' if VOLUME in volumes else 'weg'}; {run.text(down.text, 2)}",
    ):
        return
    if not compose_up(run, s, file, "up nach down"):
        return
    if not runs_image(run, s, "wieder der Kandidat (Image-ID)", run.candidate, "der Kandidat"):
        return
    expect_healthy(run, s, "wieder healthy")
    login(run, s, "Anmeldung mit dem Passwort gilt noch", password)
    setup = run.api("GET", "/api/setup", token=token)
    s.expect(
        "Geräte-Token gilt noch",
        setup.status == 200,
        expected="GET /api/setup mit dem Token: Status 200",
        got=describe(setup),
    )


# --- Stufe 5: Dein Weg, mit echten Teilen --------------------------------------------------------------

_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
_CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
_AGE_RECIPIENT = re.compile(r"age1[0-9a-z]{20,120}")
# Ein Image-Name mit Tag, wie die App ihn im Befehl für den Updater nennt (docker.io/konto/stowly:0.5.1).
_IMAGE_NAME = re.compile(r"[a-z0-9][a-z0-9._/:-]{0,200}:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
# Im Container, als Benutzer des Servers: ein Schlüsselpaar im Format age. Nur der öffentliche Teil kommt
# heraus.
KEYGEN_CODE = "import pyrage\nprint(pyrage.x25519.Identity.generate().to_public())\n"
# Im Container, als Benutzer des Servers: die Anforderung, geschrieben mit dem eigenen Code des Servers
# (Version, Gerät und Ordner als Argumente).
REQUEST_CODE = (
    "import sys\n"
    "from datetime import UTC, datetime\n"
    "from pathlib import Path\n"
    "from stowly import updates\n"
    "version, device, folder = sys.argv[1:]\n"
    "updates.write_request(Path(folder), version=version, requested_at=datetime.now(UTC), device=device)\n"
)
# Der Ordner im Container, über den Server und Updater sich austauschen (docs/integrationen.md, 10.3).
UPDATE_FOLDER = "/data/update"
AREAS = ("Push-Kontakt", "Update-Schalter", "Sicherung", "Home Assistant", "Sensor-Token", "KI-Schlüssel")


def image_tag(reference: str) -> str | None:
    """Der Tag eines Image-Namens (``127.0.0.1:5000/stowly:0.6.1`` → ``0.6.1``); ``None`` ohne Tag."""
    last = reference.split("@", 1)[0].rsplit("/", 1)[-1]
    return last.split(":", 1)[1] if ":" in last else None


def version_for_updater(image: Mapping[str, Any], reference: str) -> str | None:
    """Die Version eines Containers aus diesem Image, wie der Updater sie liest (``running_version`` in
    server/stowly/updater/run.py): das Label ``org.opencontainers.image.version`` des Images, sonst sein
    Tag."""
    label = dig(image, "Config", "Labels", VERSION_LABEL)
    if isinstance(label, str) and _VERSION.fullmatch(label):
        return label
    tag = image_tag(reference)
    return tag if tag is not None and _VERSION.fullmatch(tag) else None


def numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def dsm_env(image: Mapping[str, Any]) -> list[str]:
    """Die Umgebung eines Containers, wie DSM sie aus seinem Profil zurückschreibt: jede Variable des Images
    ausdrücklich gesetzt, mit dem einen Rest aus dem Container von 0.4.0."""
    leftover = f"{LEFTOVER_NAME}={LEFTOVER_VALUE}"
    entries = [str(entry) for entry in dig(image, "Config", "Env") or []]
    if not any(entry.startswith(f"{LEFTOVER_NAME}=") for entry in entries):
        return [*entries, leftover]
    return [leftover if entry.startswith(f"{LEFTOVER_NAME}=") else entry for entry in entries]


def dsm_run_args(image: Mapping[str, Any], reference: str, data: Path | str, site: Site) -> list[str]:
    """``docker run`` für einen Container, wie DSM 6.2 ihn per Mausklick anlegt
    (server/tests/fixtures/dsm_container_inspect.json): Name und Hostname ``stowly``, Terminal und offene
    Eingabe, Netz ``bridge``, ``restart always``, CPU-Priorität 50, die Ports, ein Ordner des Rechners als
    ``/data`` und die ganze Umgebung des Images ausdrücklich.

    Alles andere (Befehl, Benutzer, Healthcheck, Labels) übernimmt Docker aus dem Image; ``inspect`` zeigt es
    dann wie bei DSM am Container.

    Nicht nachbilden lässt sich, was nur Synologys Docker kennt: der Log-Treiber ``db``, das Feld ``DDSM``
    und vor allem ``HostConfig.Env``, in dem DSM die ganze Umgebung ein zweites Mal führt. Die Klonregel
    reicht ``HostConfig`` unverändert weiter; wertet Synologys Docker das Feld beim Anlegen aus, klebt dort
    nicht nur der Rest, sondern alles (docs/plan-0.7.md, Abschnitt 3). Diesen Fall fährt Stufe 5 nicht; er
    gehört zu Stufe 3.
    """
    args = ["run", "--detach", "--name", SERVER, "--hostname", SERVER, "--tty", "--interactive"]
    args += ["--network", "bridge", "--restart", "always", "--cpu-shares", "50"]
    args += ["--publish", f"{site.http_port}:8010", "--publish", f"{site.https_port}:8443"]
    args += ["--volume", f"{data}:/data:rw"]
    for entry in dsm_env(image):
        args += ["--env", entry]
    return [*args, reference]


# Was die Klonregel des Updaters nur dann am Container lässt, wenn es vom alten Image abweicht
# (server/stowly/updater/clone.py): Feld in ``Config`` und sein Name im Befund.
CLONED = (
    ("Cmd", "Befehl"),
    ("Entrypoint", "Entrypoint"),
    ("Healthcheck", "Probe"),
    ("User", "Benutzer"),
    ("WorkingDir", "Arbeitsordner"),
)


def not_from_image(container: Mapping[str, Any], image: Mapping[str, Any]) -> list[str]:
    """Was am Container anders ist, als ein Klon aus diesem Image es hätte, an dem nur der Rest aus dem
    Profil von DSM klebt: Befehl, Probe, Benutzer, Arbeitsordner und Labels wie im Image, die Umgebung wie
    ``dsm_env``. Leer heißt: Sonst kommt alles vom Image.

    So unterscheidet ein Lauf die Fälle aus docs/plan-0.7.md, Abschnitt 3: Kennt die Klonregel das alte
    Image nicht, klebt alles vom alten Container, auch seine Probe und seine Labels, und das Update endet
    trotzdem mit ``done``.
    """
    found = [
        name
        for key, name in CLONED
        if (dig(container, "Config", key) or None) != (dig(image, "Config", key) or None)
    ]
    labels, wanted_labels = (dig(source, "Config", "Labels") or {} for source in (container, image))
    odd = sorted(key for key in {*labels, *wanted_labels} if labels.get(key) != wanted_labels.get(key))
    if odd:
        found.append(f"Labels ({', '.join(odd)})")
    env = {str(entry) for entry in dig(container, "Config", "Env") or []}
    # Nur die Namen: Auf die Werte kommt es im Befund nicht an.
    odd = sorted({entry.split("=", 1)[0] for entry in env ^ set(dsm_env(image))})
    if odd:
        found.append(f"Umgebung ({', '.join(odd)})")
    return found


def updater_run_args(image: str, container_id: str) -> list[str]:
    """Der Befehl, den die App von 0.5.1 zeigt (``build`` in server/stowly/updater/command.py), als Argumente
    für docker: derselbe Aufruf, ohne den Pfad /usr/local/bin und ohne das vorangestellte ``rm -f``."""
    args = ["run", "-d", "--name", UPDATER, "--restart", "unless-stopped", "--user", "0:0"]
    args += ["--network", "none", "--read-only", "--tmpfs", "/tmp", "--no-healthcheck"]
    args += ["-v", "/var/run/docker.sock:/var/run/docker.sock", "--volumes-from", container_id]
    return [*args, image, "python", "-m", "stowly.updater"]


def read_fields(text: str) -> dict[str, str]:
    """Zeilen ``key=value`` wie in ``/data/update`` (docs/integrationen.md, 10.3); der erste Wert gilt."""
    fields: dict[str, str] = {}
    for line in text.replace("\r", "").split("\n"):
        key, separator, value = line.partition("=")
        if separator and key.strip():
            fields.setdefault(key.strip(), value.strip())
    return fields


def update_file(run: Run, data: Path, name: str) -> str | None:
    """Eine Datei aus ``update/`` im Datenordner; ``None``, wenn es sie (noch) nicht gibt."""
    try:
        with (data / "update" / name).open("rb") as handle:
            return handle.read(FILE_MAX).decode("utf-8", "replace")
    except FileNotFoundError:
        return None
    except OSError:
        # Den Ordner legt der Server an (uid 10001), die Dateien schreibt root. Darf dieser Benutzer sie
        # nicht lesen, liest der Updater-Container sie vor.
        shown = run.docker("exec", UPDATER, "cat", f"{UPDATE_FOLDER}/{name}", quiet=True)
        return shown.out[:FILE_MAX] if shown.ok else None


def update_report(run: Run, data: Path) -> str:
    """Für die Diagnose eines Updates, das Wichtigste zuerst, denn eine Annotation endet nach
    ``ANNOTATION_MAX`` Zeichen: update/state, der Zustand der drei Container (läuft die alte Version wieder,
    mit welchem Exit-Code endete die neue), das Ende von update/log und zuletzt die Logs der Container."""
    state, log = update_file(run, data, "state"), update_file(run, data, "log")
    try:
        states, texts = containers_parts(run, SERVER, PREVIOUS, UPDATER, logs=5)
    except Problem as problem:
        # Etwa die Gesamtfrist: Was die Dateien sagen, steht trotzdem da.
        states, texts = [f"(Der Zustand der Container entfällt: {problem})"], []
    return "\n".join(
        [
            "update/state: "
            + (fit(" | ".join(run.text(state, 6, 160).split("\n")), 300) if state else "fehlt"),
            *states,
            "update/log:" + (f"\n{last_lines(run.text(log, 12, 200), UPDATE_LOG_MAX)}" if log else " fehlt"),
            *texts,
        ]
    )


def wait_for_update(
    run: Run, data: Path, timeout_s: float = UPDATE_WAIT_S
) -> tuple[dict[str, str], Waited[bool]]:
    """Wartet, bis ``update/state`` ``done`` oder ``failed`` meldet; liefert den letzten Stand und wie das
    Warten endete. Jeder neue Stand steht im Log."""
    started = run.clock.monotonic()
    seen: dict[str, str] = {}
    shown = ""

    def probe() -> bool | None:
        nonlocal seen, shown
        text = update_file(run, data, "state")
        seen = read_fields(text) if text is not None else {}
        now = seen.get("state", "noch keine Meldung") + (
            f": {seen['message']}" if seen.get("message") else ""
        )
        now = " ".join(clean(now).split())
        if now != shown:
            shown = now
            run.report.line(f"  update/state nach {run.clock.monotonic() - started:.0f} s: {now}")
        return True if seen.get("state") in ("done", "failed") else None

    waited = run.wait(probe, timeout_s=timeout_s, interval_s=UPDATE_POLL_S)
    return seen, waited


@dataclass
class Installed:
    """Was vor dem Update eingerichtet ist und danach noch gelten muss."""

    password: str
    token: str
    ca: bytes | None = None
    sensor_token: str | None = None
    # Je Bereich, dessen Einrichtung gelang: was die Schnittstelle danach zeigte.
    settings: dict[str, Any] = field(default_factory=dict)


def read_settings(run: Run, token: str) -> tuple[dict[str, Any], str]:
    """Was die Einstellungen der App zeigen, je Bereich aus ``AREAS``; dazu, was sich nicht lesen ließ."""
    replies = {
        path: run.api("GET", path, token=token)
        for path in ("/api/server-config", "/api/server-config/ha", "/api/server-config/ai")
    }
    trouble = "; ".join(
        f"{path}: {describe(reply)}" for path, reply in replies.items() if reply.status != 200
    )
    config, ha, ai = (reply.json() for reply in replies.values())
    return {
        "Push-Kontakt": {"contact": dig(config, "push", "contact"), "source": dig(config, "push", "source")},
        "Update-Schalter": {
            "enabled": dig(config, "update", "enabled"),
            "source": dig(config, "update", "source"),
        },
        "Sicherung": {
            "enabled": dig(config, "backup", "enabled"),
            "recipients": [dig(entry, "key") for entry in dig(config, "backup", "recipients") or []],
            "folder_problem": dig(config, "backup", "folder_problem"),
        },
        "Home Assistant": {
            "source": dig(ha, "source"),
            "url": dig(ha, "url"),
            "entity": dig(ha, "entity"),
            "token_set": dig(ha, "token_set"),
            "configured": dig(ha, "configured"),
        },
        "Sensor-Token": {"set": dig(ha, "sensor", "set"), "source": dig(ha, "sensor", "source")},
        "KI-Schlüssel": {
            "key_set": dig(ai, "key_set"),
            "source": dig(ai, "source"),
            "configured": dig(ai, "configured"),
        },
    }, trouble


def as_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def sensor_answers(run: Run, sensor_token: str) -> Reply:
    """Der Sensor für Home Assistant, mit seinem eigenen Token (ein Geräte-Token gilt dort nicht)."""
    return run.api("GET", "/api/ha/summary", token=sensor_token)


def set_up(run: Run, s: StageReport, user: Sequence[str]) -> Installed | None:
    """Richtet über die Schnittstelle ein, was beim Anwender eingerichtet ist: Passwort, Push-Kontakt,
    Sicherung, Update-Schalter, Home Assistant, Sensor-Token, API-Schlüssel. Alles Testwerte dieses Laufs."""
    made = first_password(run, s, "erstes Passwort gesetzt")
    if made is None:
        return None
    installed = Installed(*made)
    token = installed.token

    installed.ca = fetch_ca(run, s, "CA ohne Anmeldung geladen")
    setup = run.api("GET", "/api/setup", token=token)
    named = dig(setup.json(), "https", "ca", "fingerprint_sha256")
    s.expect(
        "Fingerabdruck der CA gemerkt",
        installed.ca is not None and named == fingerprint_of(installed.ca),
        expected="GET /api/setup nennt den SHA-256 des geladenen CA-Zertifikats",
        got=f"{describe(setup)}, Fingerabdruck dort: {named}",
    )

    # Jede Änderung einzeln, wie die App sie schickt. wanted: was die Einstellungen danach zeigen müssen.
    wrote: dict[str, Reply] = {}
    wanted: dict[str, Any] = {}

    wrote["Push-Kontakt"] = run.api("PATCH", "/api/server-config", {"push_contact": CONTACT}, token=token)
    wanted["Push-Kontakt"] = {"contact": CONTACT, "source": "app"}

    wrote["Update-Schalter"] = run.api("PATCH", "/api/server-config", {"update_enabled": True}, token=token)
    wanted["Update-Schalter"] = {"enabled": True, "source": "app"}

    # Still, und was der Aufruf ausgibt, geht nur in die Maske: Der öffentliche Schlüssel ist ein Testwert.
    run.report.line(
        f"$ docker {' '.join(('exec', *user, SERVER))} python -c <Schlüsselpaar für die Sicherung>"
    )
    made_key = run.docker("exec", *user, SERVER, "python", "-c", KEYGEN_CODE, quiet=True)
    for found in _AGE_RECIPIENT.findall(made_key.out):
        run.mask.add(found)
    recipient = made_key.out.strip() if made_key.ok else ""
    if _AGE_RECIPIENT.fullmatch(recipient):
        wrote["Sicherung"] = run.api(
            "PATCH",
            "/api/server-config",
            {
                "backup_recipients": [recipient],
                "backup_enabled": True,
                "current_password": installed.password,
            },
            token=token,
        )
    else:
        recipient = "kein Schlüssel"
        detail = run.text(made_key.err, 2) or f"Exit-Code {made_key.code}"
        wrote["Sicherung"] = Reply(0, error=f"im Container entstand kein Schlüsselpaar für age: {detail}")
    wanted["Sicherung"] = {"enabled": True, "recipients": [recipient], "folder_problem": None}

    # Ein Token in der Form, in der Home Assistant ihn ausgibt (drei Teile mit Punkten).
    ha_token = run.mask.add(".".join(secrets.token_urlsafe(size) for size in (27, 60, 32)))
    wrote["Home Assistant"] = run.api(
        "PATCH", "/api/server-config/ha", {"url": HA_URL, "token": ha_token, "entity": HA_ENTITY}, token=token
    )
    wanted["Home Assistant"] = {
        "source": "app",
        "url": HA_URL,
        "entity": HA_ENTITY,
        "token_set": True,
        "configured": True,
    }

    created = run.api("POST", "/api/server-config/ha/sensor-token", token=token)
    sensor_token = dig(created.json(), "token")
    if created.status == 201 and isinstance(sensor_token, str) and sensor_token:
        installed.sensor_token = run.mask.add(sensor_token)
        answer = sensor_answers(run, sensor_token)
        # Antwortet der Sensor mit dem neuen Token nicht, zählt das als gescheiterte Einrichtung.
        wrote["Sensor-Token"] = created if answer.status == 200 else answer
    else:
        wrote["Sensor-Token"] = created
    wanted["Sensor-Token"] = {"set": True, "source": "app"}

    # Die Form eines Schlüssels von Anthropic, zur Laufzeit zusammengesetzt und nie benutzt.
    ai_key = run.mask.add("-".join(("sk", "ant", "imagetest", secrets.token_urlsafe(48))))
    wrote["KI-Schlüssel"] = run.api("PATCH", "/api/server-config/ai", {"key": ai_key}, token=token)
    wanted["KI-Schlüssel"] = {"key_set": True, "source": "app", "configured": True}

    shown, trouble = read_settings(run, token)
    for area in AREAS:
        written = wrote[area].status in (200, 201)
        if s.expect(
            f"eingerichtet: {area}",
            written and shown[area] == wanted[area],
            expected=f"gespeichert, und die Einstellungen zeigen {as_json(wanted[area])}",
            got=f"Speichern: {describe(wrote[area])}; die Einstellungen zeigen {as_json(shown[area])}"
            + (f" ({trouble})" if trouble else ""),
        ):
            installed.settings[area] = shown[area]
    return installed


# So lehnt eine Registry ab, was es bei ihr nicht gibt oder was sie ohne Anmeldung nicht herausgibt. Ein
# zweiter Versuch änderte daran nichts.
_PULL_REFUSED = re.compile(
    r"denied|unauthorized|not found|manifest unknown|name unknown|does not exist", re.IGNORECASE
)


def pull(run: Run, reference: str) -> Done:
    """``docker pull``, nach einem Fehlschlag bis zu ``PULL_TRIES``-mal: Ein einzelner Fehler im Netz (5xx,
    eine abgerissene Verbindung) soll keine Runde kosten. Nicht wiederholt wird, was die Registry abgelehnt
    hat, und was an der Frist endete: Dafür reichte die Gesamtfrist des Laufs nicht."""
    done = Done(-1)
    for attempt in range(1, PULL_TRIES + 1):
        done = run.docker("pull", reference, timeout_s=PULL_S)
        if done.ok or done.code < 0 or attempt == PULL_TRIES or _PULL_REFUSED.search(done.text):
            break
        run.report.line(f"  Laden, Versuch {attempt} von {PULL_TRIES}; der nächste in {PULL_PAUSE_S:.0f} s.")
        run.clock.sleep(run.deadline.within(PULL_PAUSE_S))
    return done


def start_registry(run: Run, s: StageReport) -> bool:
    """Eine Registry nur für diesen Lauf, an 127.0.0.1 gebunden; Docker spricht mit ihr ohne TLS."""
    site = run.site
    name = "Registry im Lauf antwortet"
    expected = f"{REGISTRY_IMAGE} läuft und http://{site.registry}/v2/ antwortet mit 200"
    pulled = pull(run, REGISTRY_IMAGE)
    started = Done(-1)
    if pulled.ok:
        run.owned.add(run.owned.containers, REGISTRY)
        started = run.docker(
            *("run", "--detach", "--name", REGISTRY),
            *("--publish", f"127.0.0.1:{site.registry_port}:5000", REGISTRY_IMAGE),
        )
    if not started.ok:
        failed = started if pulled.ok else pulled
        what = "docker run" if pulled.ok else "docker pull"
        return s.fail(
            name,
            expected=expected,
            got=f"{what} endet mit {failed.code}: {run.text(failed.text, 3)}",
        )
    last = Reply(0, error="nicht gefragt")

    def answers() -> bool | None:
        nonlocal last
        last = run.http("GET", f"http://{site.registry}/v2/", timeout_s=5.0)
        return True if last.status == 200 else None

    waited = run.wait(answers, timeout_s=REGISTRY_WAIT_S, interval_s=1.0)
    return s.expect(
        name,
        waited.answer,
        expected=f"{expected}, nach höchstens {REGISTRY_WAIT_S:.0f} s",
        got=f"{describe(last)} {waited.after}",
        diagnosis=lambda: containers_report(run, REGISTRY),
        note=waited.after,
    )


def pull_released(run: Run, version: str) -> tuple[str, dict[str, Any] | None, list[str]]:
    """Lädt ein veröffentlichtes Image von Stowly: von ghcr.io und, gibt ghcr.io es nicht heraus, dasselbe
    von Docker Hub. Liefert den Namen, unter dem es lokal liegt, seine Beschreibung (``None``: Es kam von
    keiner Seite) und was beim Laden schiefging."""
    trouble: list[str] = []
    references = (f"{RELEASED}:{version}", f"{HUB}:{version}")
    for reference in references:
        done = pull(run, reference)
        image = run.image_info(reference) if done.ok else None
        if image is not None:
            return reference, image, trouble
        trouble.append(f"{reference}: {run.text(done.text, 2) or f'Exit-Code {done.code}'}")
    return references[-1], None, trouble


def into_registry(run: Run, source: str, target: str) -> Done:
    """Ein lokales Image unter ``target`` in die Registry des Laufs legen."""
    run.owned.add(run.owned.tags, target)
    tagged = run.docker("tag", source, target)
    return run.docker("push", target, timeout_s=PUSH_S) if tagged.ok else tagged


def stage_update(run: Run, s: StageReport) -> None:
    """Stufe 5: der Weg des Anwenders, mit echten Teilen.

    Ein Container wie aus DSM (veröffentlichtes 0.6.1, die Umgebung des Images ausdrücklich gesetzt, ein
    Ordner des Rechners als /data), eingerichtet über die Schnittstelle, daneben der Updater aus dem Image
    0.5.1, angelegt mit dem Befehl der App. Das Update holt den Kandidaten als 99.0.0 aus einer Registry im
    Lauf. Danach muss alles Eingerichtete weiter gelten.
    """
    site = run.site
    old_reference, new_reference = f"{site.repository}:{OLD_VERSION}", f"{site.repository}:{NEW_VERSION}"

    if not start_registry(run, s):
        return

    # Die veröffentlichten Images, und beide Seiten des Updates in der Registry.
    released_old, old_image, old_trouble = pull_released(run, OLD_VERSION)
    released_updater, updater_image, updater_trouble = pull_released(run, UPDATER_VERSION)
    trouble = "; ".join([*old_trouble, *updater_trouble])
    if not s.expect(
        f"veröffentlichte Images {OLD_VERSION} und {UPDATER_VERSION} geladen",
        old_image is not None and updater_image is not None,
        expected=f"docker pull endet mit 0 (von {RELEASED}, sonst von Docker Hub), beide Images liegen lokal",
        got=trouble,
        note=f"{released_old} und {released_updater}",
    ):
        return
    assert old_image is not None and updater_image is not None
    if trouble:
        run.report.warning(
            f"{TITLE}, Stufe {s.number}",
            f"{RELEASED} gab ein veröffentlichtes Image nicht heraus (der Lauf fragt ohne Anmeldung); "
            f"dasselbe kam von Docker Hub ({HUB}). {trouble}",
        )

    seen = version_for_updater(old_image, old_reference)
    if not s.expect(
        f"der Updater liest {OLD_VERSION} als laufende Version",
        seen == OLD_VERSION and numbers(NEW_VERSION) > numbers(OLD_VERSION),
        expected=f"Label {VERSION_LABEL} oder Tag nennen {OLD_VERSION}; {NEW_VERSION} ist neuer",
        got=f"Label {dig(old_image, 'Config', 'Labels', VERSION_LABEL)!r}, also {seen}",
    ):
        return

    pushed_old = into_registry(run, released_old, old_reference)
    pushed_new = into_registry(run, run.image, new_reference) if pushed_old.ok else Done(-1)
    # Der Name des Kandidaten in der Registry fällt lokal wieder weg: So lädt der Updater wirklich.
    local_only = pushed_new.ok and untag(run, new_reference) and run.image_info(run.image) is not None
    listed = run.http("GET", f"http://{site.registry}/v2/stowly/tags/list")
    tags = dig(listed.json(), "tags") or []
    if not s.expect(
        f"{OLD_VERSION} und Kandidat (als {NEW_VERSION}) in der Registry",
        local_only and {OLD_VERSION, NEW_VERSION} <= set(tags),
        expected=f"docker tag und push enden mit 0, die Registry nennt {OLD_VERSION} und {NEW_VERSION}, und "
        "der Name des Kandidaten in der Registry fällt lokal wieder weg",
        got=run.text("\n".join(done.text for done in (pushed_old, pushed_new) if not done.ok), 4)
        or f"Die Registry nennt {tags} ({describe(listed)}); lokal "
        + ("ist der Name weg." if local_only else f"ließ sich {new_reference} nicht entfernen."),
    ):
        return

    # Der Container wie aus DSM.
    data = run.new_data_folder()
    run.owned.add(run.owned.containers, SERVER, PREVIOUS)
    args = dsm_run_args(old_image, old_reference, data, site)
    count = args.count("--env")
    started = run.docker(
        *args,
        show=f"run --detach --name {SERVER} --hostname {SERVER} --tty --interactive --network bridge "
        f"--restart always … --volume <Ordner>:/data:rw ({count} Variablen des Images ausdrücklich, "
        f"{LEFTOVER_NAME}={LEFTOVER_VALUE}) {old_reference}",
    )
    # Die ganze ID, wie die App sie in den Befehl für den Updater schreibt.
    old_id = str(dig(run.container(SERVER), "Id") or "") if started.ok else ""
    if not s.expect(
        f"Container wie aus DSM angelegt ({OLD_VERSION})",
        _CONTAINER_ID.fullmatch(old_id),
        expected=f"docker run endet mit 0, und es gibt den Container {SERVER}",
        got=f"Exit-Code {started.code}: {run.text(started.text, 3)}",
        diagnosis=lambda: containers_report(run, SERVER),
    ):
        return
    run.owned.add(run.owned.containers, old_id)
    if not runs_image(
        run, s, f"es läuft das veröffentlichte {OLD_VERSION} (Image-ID)", old_image, f"{released_old}"
    ):
        return
    if not expect_healthy(run, s, f"{OLD_VERSION} ist healthy"):
        return
    health = check_health(run, s, f"{OLD_VERSION}: /api/health über {site.http_port}")
    if health is None:
        return
    s.expect(
        f"{OLD_VERSION} meldet sich, noch ohne Passwort",
        health.get("version") == OLD_VERSION and health.get("configured") is False,
        expected=f'"version": "{OLD_VERSION}" und "configured": false',
        got=f"version {health.get('version')!r}, configured {health.get('configured')!r}",
    )

    # Einrichten, was beim Anwender eingerichtet ist.
    user = ["--user", str(dig(old_image, "Config", "User"))] if dig(old_image, "Config", "User") else []
    installed = set_up(run, s, user)
    if installed is None:
        return

    # Der Updater aus dem Image 0.5.1, mit dem Befehl der App.
    if not start_updater(run, s, old_id, updater_image, released_updater, data, installed.token):
        return

    # Das Update anfordern, wie der Server es täte, und zusehen.
    asked = run.docker(
        *("exec", *user, SERVER, "python", "-c", REQUEST_CODE, NEW_VERSION, DEVICE, UPDATE_FOLDER),
        show=f"{' '.join(('exec', *user, SERVER))} python -c <updates.write_request> {NEW_VERSION} {DEVICE}",
    )
    if not s.expect(
        f"Update auf {NEW_VERSION} angefordert (write_request)",
        asked.ok,
        expected="docker exec endet mit 0",
        got=f"Exit-Code {asked.code}: {run.text(asked.text, 4)}",
    ):
        return
    state, waited = wait_for_update(run, data)
    log = update_file(run, data, "log")
    if log and state.get("state") == "done":
        # Nach einem Fehlschlag steht das Log in der Diagnose.
        run.report.line("update/log:")
        run.report.quote(log, lines=60)
    if not s.expect(
        "Update endet mit done",
        state.get("state") == "done"
        and state.get("version") == NEW_VERSION
        and state.get("from") == OLD_VERSION,
        expected=f"update/state: state=done, version={NEW_VERSION}, from={OLD_VERSION}",
        got=(
            f"{waited.after}: state={state.get('state', 'fehlt')}, version={state.get('version', '')}, "
            f"from={state.get('from', '')}, message={state.get('message', '')}"
        ),
        diagnosis=lambda: update_report(run, data),
        note=waited.after,
    ):
        return
    after_update(run, s, installed, data, old_id)


def start_updater(
    run: Run,
    s: StageReport,
    server_id: str,
    updater_image: Mapping[str, Any],
    released: str,
    data: Path,
    token: str,
) -> bool:
    """Legt den Updater-Container an und wartet, bis er sich gemeldet hat (``update/updater``; in der App
    „Updater bereit")."""
    # Die App nennt das Image mit STOWLY_IMAGE_REF und STOWLY_IMAGE_TAG des Images, also unter seinem Namen
    # auf Docker Hub. Das von ghcr.io geladene Image bekommt lokal diesen Namen: So lädt nichts nach. Kam
    # es schon von Docker Hub, heißt es so.
    env = dict(entry.split("=", 1) for entry in dig(updater_image, "Config", "Env") or [] if "=" in entry)
    reference = released
    shown = f"{env.get('STOWLY_IMAGE_REF', '')}:{env.get('STOWLY_IMAGE_TAG') or UPDATER_VERSION}"
    if _IMAGE_NAME.fullmatch(shown):
        named = run.image_info(shown)
        if named is None and familiar(shown) not in run.tags():
            run.owned.add(run.owned.tags, shown)
            if run.docker("tag", released, shown).ok:
                reference = shown
        elif named is not None and named.get("Id") == updater_image.get("Id"):
            reference = shown
    run.owned.add(run.owned.containers, UPDATER)
    started = run.docker(*updater_run_args(reference, server_id))
    info = run.container(UPDATER) if started.ok else None
    if not s.expect(
        f"Updater aus {UPDATER_VERSION} angelegt, mit dem Befehl der App",
        info is not None and info.get("Image") == updater_image.get("Id"),
        expected=f"docker run endet mit 0, der Container {UPDATER} läuft mit dem Image {UPDATER_VERSION}",
        got=f"Exit-Code {started.code}: {run.text(started.text, 3)}; Image {short(dig(info, 'Image'))}",
        diagnosis=lambda: containers_report(run, UPDATER),
        note=reference,
    ):
        return False

    beat: dict[str, str] = {}

    def reported() -> bool | None:
        nonlocal beat
        text = update_file(run, data, "updater")
        beat = read_fields(text) if text is not None else {}
        return True if beat.get("kind") == "container" and beat.get("target") == SERVER else None

    waited = run.wait(reported, timeout_s=HEARTBEAT_WAIT_S, interval_s=2.0)
    if not s.expect(
        f"Updater meldet sich, Ziel {SERVER}",
        waited.answer,
        expected=f"update/updater mit kind=container, target={SERVER}, nach höchstens {HEARTBEAT_WAIT_S:.0f} s",
        got=f"{' | '.join(f'{key}={value}' for key, value in beat.items()) or 'die Datei fehlt'} {waited.after}",
        diagnosis=lambda: containers_report(run, UPDATER, SERVER, logs=6),
        note=f"Version {beat.get('version')}",
    ):
        return False
    status = run.api("GET", "/api/integrations", token=token)
    update = dig(status.json(), "update") or {}
    s.expect(
        "App zeigt „Updater bereit“",
        status.status == 200
        and update.get("updater_ready") is True
        and update.get("updater_kind") == "container"
        and update.get("updater_version") == UPDATER_VERSION,
        expected=f"updater_ready true, updater_kind container, updater_version {UPDATER_VERSION}",
        got=f"{describe(status)}: updater_ready {update.get('updater_ready')!r}, updater_kind "
        f"{update.get('updater_kind')!r}, updater_version {update.get('updater_version')!r}",
    )
    return True


def after_update(run: Run, s: StageReport, installed: Installed, data: Path, old_id: str) -> None:
    """Nach dem Update: Es läuft der Kandidat, von außen erreichbar, und alles Eingerichtete gilt weiter."""
    site = run.site
    token = installed.token
    if not runs_image(run, s, "danach läuft der Kandidat (Image-ID)", run.candidate, "der Kandidat"):
        return
    info = run.container(SERVER) or {}
    names = run.container_names()
    s.expect(
        "alter Container gelöscht",
        info.get("Id") != old_id and PREVIOUS not in names and run.container(old_id) is None,
        expected=f"ein neuer Container {SERVER}, kein {PREVIOUS} mehr",
        got=f"{SERVER} ist {short(info.get('Id'))} (vorher {short(old_id)}), {PREVIOUS} "
        f"{'noch da' if PREVIOUS in names else 'weg'}",
    )
    expect_healthy(run, s, "Kandidat ist healthy")
    # Die Geräte im Haus vertrauen der Zertifizierungsstelle von vor dem Update: Gegen sie wird geprüft.
    if not checks_from_outside(run, s, ca=installed.ca):
        return
    if installed.ca is not None:
        again = run.http("GET", f"{site.http}/api/setup/ca.crt")
        s.expect(
            "CA mit demselben Fingerabdruck",
            again.status == 200 and again.body == installed.ca,
            expected=f"das Zertifikat von vor dem Update (SHA-256 {fingerprint_of(installed.ca)[:23]}…)",
            got=f"{describe(again)}, SHA-256 {fingerprint_of(again.body)[:23]}…",
        )

    setup = run.api("GET", "/api/setup", token=token)
    s.expect(
        "Geräte-Token gilt noch",
        setup.status == 200,
        expected="GET /api/setup mit dem Token: Status 200",
        got=describe(setup),
    )
    login(run, s, "Anmeldung mit dem Passwort gilt noch", installed.password)

    shown, trouble = read_settings(run, token)
    for area, before in installed.settings.items():
        same = shown[area] == before
        extra = ""
        if area == "Sensor-Token" and installed.sensor_token is not None:
            # Der Token selbst steht in keiner Sicherung und nicht in der Datenbank: Er muss derselbe sein.
            kept = run.api("GET", "/api/server-config/ha/sensor-token", token=token)
            answer = sensor_answers(run, installed.sensor_token)
            same = same and dig(kept.json(), "token") == installed.sensor_token and answer.status == 200
            extra = f"; Token lesen: Status {kept.status}; Sensor mit dem Token: {describe(answer)}"
        s.expect(
            f"gilt weiter: {area}",
            same,
            expected=f"wie vor dem Update: {as_json(before)}",
            got=as_json(shown[area]) + extra + (f" ({trouble})" if trouble else ""),
        )
    if "Sicherung" in installed.settings:
        backup_now(run, s, token)

    env = [str(entry) for entry in dig(info, "Config", "Env") or []]
    s.expect(
        f"Rest {LEFTOVER_NAME}={LEFTOVER_VALUE} klebt",
        f"{LEFTOVER_NAME}={LEFTOVER_VALUE}" in env,
        expected="die Variable steht noch am Container",
        got=", ".join(entry for entry in env if entry.startswith("STOWLY_")) or "keine Variable STOWLY_*",
    )
    kept = not_from_image(info, run.candidate)
    s.expect(
        "sonst kommt alles vom Kandidaten (Befehl, Probe, Umgebung, Labels)",
        not kept,
        expected="Befehl, Probe, Benutzer, Arbeitsordner und Labels wie im Image des Kandidaten, die Umgebung "
        "bis auf den Rest ebenso",
        got=f"anders als im Image des Kandidaten: {'; '.join(kept)}",
    )
    host = info.get("HostConfig") or {}
    binds = host.get("Binds") or []
    ports = {port: dig(host, "PortBindings", f"{port}/tcp", 0, "HostPort") for port in (8010, 8443)}
    s.expect(
        "Ports, Datenordner und Neustart-Regel übernommen",
        ports == {8010: str(site.http_port), 8443: str(site.https_port)}
        and f"{data}:/data:rw" in binds
        and dig(host, "RestartPolicy", "Name") == "always",
        expected=f"Ports {site.http_port} und {site.https_port}, der Ordner als /data, restart always",
        got=f"Ports {ports}, {len(binds)} Ordner eingebunden, restart {dig(host, 'RestartPolicy', 'Name')!r}",
    )


def backup_now(run: Run, s: StageReport, token: str) -> bool:
    """„Jetzt sichern": Der Server legt eine verschlüsselte Sicherung in seinen Ordner, und sie lässt sich
    von dort herunterladen."""
    made = Reply(0, error="nicht versucht")
    for _attempt in range(BACKUP_TRIES):
        made = run.api("POST", "/api/backup/run", token=token, timeout_s=60.0)
        if made.status != 409:
            break
        # 409: Gerade läuft die tägliche Sicherung (gleich nach dem Start nachgeholt); kurz warten.
        run.clock.sleep(BACKUP_PAUSE_S)
    name, size = dig(made.json(), "name"), dig(made.json(), "size")
    if made.status != 200 or not isinstance(name, str):
        return s.expect(
            "„Jetzt sichern“ legt eine Datei in den Ordner",
            False,
            expected="POST /api/backup/run: Status 200 mit dem Namen der Datei",
            got=describe(made),
            diagnosis=lambda: containers_report(run, SERVER, logs=6),
        )
    file = run.api("GET", f"/api/backup/files/{quote(name, safe='')}", token=token, timeout_s=60.0)
    return s.expect(
        "„Jetzt sichern“ legt eine Datei in den Ordner",
        file.status == 200 and len(file.body) == size and file.body.startswith(b"age-encryption.org/v1"),
        expected=f"{name} liegt im Ordner und ist eine age-Datei mit {size} Bytes",
        got=f"{describe(file)}, {len(file.body)} Bytes",
        note=f"{size} Bytes",
    )


# --- Aufruf ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Stage:
    title: str
    run: Callable[[Run, StageReport], None]


STAGES: dict[int, Stage] = {
    2: Stage("Compose", stage_compose),
    5: Stage("Dein Weg, mit echten Teilen", stage_update),
}


def docker_facts(version: Any, driver: str = "") -> str:
    """Docker in einem Satz für den Hinweis am Ende (aus ``docker version``); leer, wenn die Angabe fehlt."""
    server, api = dig(version, "Server", "Version"), dig(version, "Server", "ApiVersion")
    if not server:
        return ""
    return f"Docker {server} (Engine API {api}" + (f", Speicher {driver})." if driver else ").")


def prepare(run: Run) -> None:
    """Vor der ersten Stufe: Docker antwortet, den Kandidaten gibt es lokal, und nichts steht im Weg.
    ``Problem`` sonst; bis hierher hat der Lauf nichts angelegt."""
    version = run.docker("version", "--format", "{{json .}}", quiet=True)
    if not version.ok:
        raise Problem(f"Docker antwortet nicht: {run.text(version.text, 2) or 'kein docker'}")
    driver = run.docker("info", "--format", "{{.Driver}}", quiet=True)
    run.facts = docker_facts(version.data(), clean(driver.out).strip() if driver.ok else "")
    candidate = run.image_info(run.image)
    if candidate is None:
        raise Problem(
            f"Das Image {run.image} gibt es lokal nicht. Der Kandidat wird vorher gebaut und geladen; "
            "der Prüfstand holt ihn nie von einer Registry."
        )
    if not candidate.get("RepoTags"):
        raise Problem(
            f"Das Image {run.image} hat lokal keinen Namen. Der Prüfstand vergibt weitere Namen und nimmt "
            "sie wieder weg; ohne eigenen Namen ginge dabei das Image selbst verloren."
        )
    run.candidate = candidate
    found = occupied(run)
    if found:
        raise Problem(
            f"Schon vorhanden: {'; '.join(found)}. Der Prüfstand fasst nur an, was er selbst angelegt "
            "hat; er hat nichts gelöscht und nichts gestartet."
        )
    label = dig(candidate, "Config", "Labels", VERSION_LABEL)
    run.report.line(
        f"{run.facts} Kandidat {run.image}: {short(candidate.get('Id'))}, gebaut {candidate.get('Created')}, "
        f"Label {VERSION_LABEL}: {label!r}".strip()
    )


def run_stage(run: Run, number: int) -> None:
    """Eine Stufe samt Aufräumen. Kein Fehler einer Stufe beendet den Lauf: Die nächste läuft trotzdem."""
    stage = STAGES[number]
    s = run.report.stage(number, stage.title)
    started = run.clock.monotonic()
    try:
        wait_for_free_way(run)
        stage.run(run, s)
    except OutOfTime:
        s.fail(
            "Gesamtfrist",
            expected=f"alle Stufen enden in {duration(run.total_s)}",
            got="Die Frist ist überschritten; der Rest der Stufe entfällt.",
        )
    except Problem as problem:
        s.fail("Stufe abgebrochen", expected="die Stufe läuft durch", got=str(problem))
    except Exception as error:
        # Das Log sieht ohne Anmeldung niemand: Wo das Skript selbst scheitert, gehört in die Annotation.
        s.fail(
            "Fehler im Prüfskript",
            expected="die Stufe läuft durch",
            got=f"{type(error).__name__}: {error}",
            diagnosis=run.text(traceback.format_exc(), 14, 200),
        )
    except KeyboardInterrupt:
        # Strg+C oder SIGTERM (siehe main): Die Stufe ist nicht bestanden, auch wenn bis hierher keine
        # Prüfung gescheitert ist. Aufgeräumt wird trotzdem.
        s.fail(
            "Stufe abgebrochen",
            expected="die Stufe läuft durch",
            got="Der Lauf wurde von außen beendet (Strg+C oder SIGTERM).",
        )
        raise
    finally:
        s.seconds = run.clock.monotonic() - started
        cleanup(run)


def execute(run: Run, stages: Sequence[int]) -> int:
    """Der ganze Lauf; 0 nur, wenn jede gewählte Stufe bestanden ist, 2, wenn er gar nicht erst begann
    (Docker fehlt, der Kandidat fehlt, etwas steht im Weg)."""
    report = run.report
    started = run.clock.monotonic()
    try:
        try:
            prepare(run)
        except Problem as problem:
            report.abort(str(problem))
            return 2
        for number in stages:
            run_stage(run, number)
    except Exception as error:
        # Wie in run_stage: Scheitert das Skript selbst, steht auch das am Lauf und nicht nur im Log.
        report.abort(
            f"Fehler im Prüfskript außerhalb einer Stufe: {run.text(f'{type(error).__name__}: {error}', 3)}\n"
            + run.text(traceback.format_exc(), 14, 200)
        )
    finally:
        cleanup(run)
        report.finish(run.clock.monotonic() - started, run.facts)
    return 0 if report.passed else 1


def in_actions() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


def _interrupted(_number: int, _frame: object) -> None:
    raise KeyboardInterrupt


def stage_numbers(text: str) -> list[int]:
    """``2,5`` als Stufen in dieser Reihenfolge, jede einmal."""
    numbers_found: list[int] = []
    for part in text.split(","):
        part = part.strip()
        if not part.isdigit() or int(part) not in STAGES:
            known = ", ".join(str(number) for number in STAGES)
            raise argparse.ArgumentTypeError(f"Stufe {part!r} gibt es nicht (vorhanden: {known}).")
        if int(part) not in numbers_found:
            numbers_found.append(int(part))
    return numbers_found


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # Eine Konsole mit anderer Kodierung (Windows) soll an keinem Zeichen scheitern, auch nicht bei
        # --help.
        with contextlib.suppress(AttributeError, ValueError, OSError):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--image", required=True, help="der Kandidat: ein Image, das lokal schon gebaut und geladen ist"
    )
    parser.add_argument(
        "--stages",
        type=stage_numbers,
        default=list(STAGES),
        help=f"Stufen, mit Komma getrennt (Vorgabe: {','.join(str(number) for number in STAGES)})",
    )
    parser.add_argument(
        "--compose",
        type=Path,
        default=DEFAULT_COMPOSE,
        help="die Compose-Datei für Stufe 2; bei einer Datei .md ihr erster yaml-Block, der mit "
        '"services:" beginnt (Vorgabe: docs/dockerhub.md)',
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="außerhalb von GitHub Actions laufen: Das Skript legt auf diesem Rechner Container, ein Volume "
        f"und Image-Namen an ({SERVER}, {UPDATER}, {VOLUME}, {PUBLISHED_IMAGE}) und löscht sie wieder",
    )
    args = parser.parse_args(argv)

    if not in_actions() and not args.local:
        print(
            "Der Prüfstand legt Container, ein Volume und Image-Namen an und löscht sie wieder. Außerhalb "
            "von GitHub Actions läuft er deshalb nur mit --local.",
            file=sys.stderr,
        )
        return 2
    report = Report(Mask(), actions=in_actions())
    # Bricht GitHub den Schritt ab, schickt der Runner erst SIGINT, nach 7,5 Sekunden SIGTERM und beendet
    # den Prozess 2,5 Sekunden später; beides endet hier wie Strg+C: Am Lauf steht noch, in welcher Stufe
    # er endete, und der Lauf räumt auf, soweit die Zeit reicht. Die Signale gehen nur an den Prozess des
    # Schritts; der Workflow ruft das Skript deshalb mit exec auf.
    previous = signal.signal(signal.SIGTERM, _interrupted)
    try:
        return execute(Run(image=args.image, compose=args.compose, report=report), args.stages)
    except KeyboardInterrupt:
        report.line("Abgebrochen; aufgeräumt ist, soweit die Zeit reichte.")
        return 130
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    sys.exit(main())
