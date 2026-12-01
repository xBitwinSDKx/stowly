"""Kurzbeschreibung und Übersicht des Images auf Docker Hub (docs/betrieb.md, Abschnitt 9.4).

    python scripts/dockerhub_description.py --check          nur prüfen: Aufbau und Grenzen von docs/dockerhub.md
    python scripts/dockerhub_description.py <konto>/<name>   auf Docker Hub setzen und nachprüfen

Die Quelle ist docs/dockerhub.md: oben zwischen zwei Zeilen "---" die Kurzbeschreibung
("short_description: …", sie erscheint in der Suche von Docker Hub und von DSM), darunter die Übersicht in
Markdown. Docker Hub nimmt höchstens 100 Bytes für die Kurzbeschreibung und 25 000 Bytes für die Übersicht.

Zum Setzen stehen DOCKERHUB_USERNAME und DOCKERHUB_TOKEN in der Umgebung (.github/workflows/dockerhub.yml).
Der Token braucht auf Docker Hub das Recht "Read, Write, Delete": Mit "Read & Write" lassen sich Images
hochladen, die Beschreibung aber nicht ändern. Er erscheint in keiner Ausgabe. Nur Standardbibliothek.
"""

import argparse
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "dockerhub.md"
API = "https://hub.docker.com"
SHORT_MAX_BYTES = 100
FULL_MAX_BYTES = 25_000
TIMEOUT_S = 30
DETAIL_MAX = 200

REPOSITORY = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*/[a-z0-9]+(?:[._-][a-z0-9]+)*")
_HEAD = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)


class Problem(Exception):
    """Ein Fehler mit einem deutschen Satz für die Ausgabe; nie mit einem Geheimnis darin."""


# --- Quelle ------------------------------------------------------------------------------------


def parse(text: str) -> tuple[str, str]:
    """(Kurzbeschreibung, Übersicht) aus dem Text von docs/dockerhub.md.

    ``Problem`` bei falschem Aufbau oder wenn eine der beiden die Grenze von Docker Hub überschreitet; gezählt
    wird in Bytes (UTF-8), ein Umlaut also doppelt.
    """
    text = text.removeprefix("﻿").replace("\r\n", "\n")
    head = _HEAD.match(text)
    if head is None:
        raise Problem('Die Quelle beginnt nicht mit einem Kopf zwischen zwei Zeilen "---".')
    fields: dict[str, str] = {}
    for line in head.group(1).splitlines():
        name, colon, value = line.partition(":")
        name = name.strip()
        if not colon or not name:
            raise Problem(f"Kopf der Quelle: Die Zeile {line!r} hat nicht die Form 'name: wert'.")
        if name in fields:
            raise Problem(f"Kopf der Quelle: {name} steht doppelt da.")
        fields[name] = _unquoted(value.strip())
    if set(fields) != {"short_description"}:
        raise Problem("Kopf der Quelle: Erwartet ist genau eine Zeile 'short_description: …'.")

    short = fields["short_description"]
    full = text[head.end() :].strip()
    if not short:
        raise Problem("Die Kurzbeschreibung ist leer.")
    if not full:
        raise Problem("Die Übersicht ist leer.")
    full += "\n"
    short_bytes, full_bytes = len(short.encode("utf-8")), len(full.encode("utf-8"))
    if short_bytes > SHORT_MAX_BYTES:
        raise Problem(
            f"Die Kurzbeschreibung hat {short_bytes} Bytes; Docker Hub nimmt höchstens {SHORT_MAX_BYTES}."
        )
    if full_bytes > FULL_MAX_BYTES:
        raise Problem(f"Die Übersicht hat {full_bytes} Bytes; Docker Hub nimmt höchstens {FULL_MAX_BYTES}.")
    return short, full


def _unquoted(value: str) -> str:
    """Ein Wert in doppelten Anführungszeichen, ohne sie. So bleibt der Kopf gültiges YAML, auch wenn der Text
    einen Doppelpunkt mit Leerzeichen enthält (GitHub zeigt ihn dann als Tabelle statt als Fehler)."""
    if len(value) >= 2 and value[0] == value[-1] == '"':
        inner = value[1:-1]
        if '"' in inner or "\\" in inner:
            raise Problem('Kopf der Quelle: Zwischen den Anführungszeichen sind weder " noch \\ erlaubt.')
        return inner
    return value


def read_source(path: Path = SOURCE) -> tuple[str, str]:
    try:
        return parse(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise Problem(f"{path.name} lässt sich nicht lesen ({type(error).__name__}).") from None


# --- Docker Hub --------------------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Keiner Weiterleitung folgen: Anmeldung und Zugang gehen nur an die Adresse, die hier steht."""

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def call(
    method: str, url: str, body: dict[str, str] | None = None, token: str | None = None
) -> tuple[int, Any]:
    """Ein Aufruf bei Docker Hub: (Status, JSON der Antwort oder None, wenn sie keines ist)."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Accept", "application/json")
    request.add_header("User-Agent", "stowly-release")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if token is not None:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        try:
            with _opener.open(request, timeout=TIMEOUT_S) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, raw = error.code, error.read()
    except (OSError, http.client.HTTPException) as error:
        raise Problem(
            f"Docker Hub ist nicht erreichbar oder antwortet unbrauchbar ({type(error).__name__})."
        ) from None
    try:
        return status, json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        return status, None


def _ok(status: int) -> bool:
    return 200 <= status < 300


def _detail(body: Any, *hide: str) -> str:
    """Der Satz von Docker Hub zu einem Fehler, als Anhang ": …"; leer, wenn die Antwort keinen trägt.

    Einzeilig, gekürzt, ohne Steuerzeichen und ohne die Geheimnisse aus ``hide``. Der Text kommt von außen und
    landet in einer Annotation von GitHub Actions: Er darf dort nicht wie ein Befehl aussehen.
    """
    if not isinstance(body, dict):
        return ""
    text = ""
    for name in ("detail", "message", "error"):
        if isinstance(body.get(name), str) and body[name].strip():
            text = body[name]
            break
    else:
        # Fehler je Feld, etwa {"description": ["…"]}
        for name, value in body.items():
            if isinstance(value, list) and value and isinstance(value[0], str):
                text = f"{name}: {value[0]}"
                break
    for secret in hide:
        if secret:
            text = text.replace(secret, "***")
    text = "".join(char for char in " ".join(text.split()) if char.isprintable())
    text = text.replace("::", ": :").replace("##[", "## [")
    return f": {text[:DETAIL_MAX]}" if text else ""


def login(username: str, secret: str) -> str:
    """Ein kurzlebiger Zugang für die Schnittstelle von Docker Hub."""
    status, body = call("POST", f"{API}/v2/auth/token", {"identifier": username, "secret": secret})
    token = body.get("access_token") if isinstance(body, dict) else None
    if _ok(status) and isinstance(token, str) and token:
        return token
    detail = _detail(body, secret, username)
    if status in (401, 403):
        raise Problem(
            f"Docker Hub lehnt die Anmeldung ab (Status {status}{detail}). Stimmen Benutzername und Token "
            "(DOCKERHUB_USERNAME, DOCKERHUB_TOKEN)?"
        )
    raise Problem(f"Docker Hub: Die Anmeldung ist gescheitert (Status {status}{detail}).")


def update(repository: str, short: str, full: str, token: str) -> None:
    """Setzt beide Texte und prüft an der Antwort (sonst an einem Abruf), dass sie so dastehen."""
    wanted = {"description": short, "full_description": full}
    address = f"{API}/v2/repositories/{repository}"
    status, body = 0, None
    # Belegt ist die Adresse ohne Schrägstrich am Ende; die ältere Form mit Schrägstrich ist der zweite Versuch.
    for url in (address, f"{address}/"):
        status, body = call("PATCH", url, wanted, token)
        if _ok(status):
            break
    detail = _detail(body, token)
    if status in (401, 403):
        raise Problem(
            f"Docker Hub lehnt die Änderung ab (Status {status}{detail}). Meist fehlt dem Token das Recht "
            '"Read, Write, Delete": auf Docker Hub einen neuen Token anlegen und als DOCKERHUB_TOKEN eintragen.'
        )
    if status == 404:
        raise Problem(
            f"Docker Hub kennt das Repository {repository} nicht, oder der Token darf es nicht sehen."
        )
    if not _ok(status):
        raise Problem(f"Docker Hub: Die Beschreibung ließ sich nicht setzen (Status {status}{detail}).")
    if _matches(body, wanted):
        return
    status, body = call("GET", address)
    if status != 200:
        raise Problem(
            "Docker Hub hat die Änderung angenommen; nachprüfen ließ sie sich aber nicht "
            f"(Abruf mit Status {status})."
        )
    if not _matches(body, wanted):
        raise Problem("Docker Hub hat die Änderung angenommen, zeigt aber nicht die gesendeten Texte.")


def _matches(body: Any, wanted: dict[str, str]) -> bool:
    """Stehen die Texte so in der Antwort? Zeilenenden und Leerraum am Rand zählen nicht."""

    def plain(text: str) -> str:
        return text.replace("\r\n", "\n").strip()

    return isinstance(body, dict) and all(
        isinstance(body.get(name), str) and plain(body[name]) == plain(value)
        for name, value in wanted.items()
    )


# --- Aufruf ------------------------------------------------------------------------------------


def run(repository: str | None, check: bool, source: Path) -> str:
    """Prüft die Quelle und setzt sie, außer bei ``check``; liefert den Satz für die Ausgabe."""
    short, full = read_source(source)
    sizes = (
        f"Kurzbeschreibung {len(short.encode('utf-8'))} Bytes, Übersicht {len(full.encode('utf-8'))} Bytes"
    )
    if check:
        return f"{source.name} ist in Ordnung: {sizes}."
    if repository is None or not REPOSITORY.fullmatch(repository):
        raise Problem("Erwartet ist das Repository auf Docker Hub als <konto>/<name>, klein geschrieben.")
    username = os.environ.get("DOCKERHUB_USERNAME", "").strip()
    secret = os.environ.get("DOCKERHUB_TOKEN", "").strip()
    if not username or not secret:
        raise Problem("DOCKERHUB_USERNAME und DOCKERHUB_TOKEN fehlen in der Umgebung.")
    update(repository, short, full, login(username, secret))
    return f"Docker Hub {repository}: gesetzt und nachgeprüft ({sizes})."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("repository", nargs="?", help="<konto>/<name> auf Docker Hub")
    parser.add_argument("--check", action="store_true", help="nur die Quelle prüfen, nichts senden")
    parser.add_argument("--file", type=Path, default=SOURCE, help="andere Quelle als docs/dockerhub.md")
    args = parser.parse_args(argv)

    try:
        message = run(args.repository, args.check, args.file)
    except Problem as problem:
        return _failed(str(problem))
    except Exception as error:
        # Nur die Art des Fehlers: Seine Meldung könnte eine Kopfzeile samt Zugang zitieren.
        return _failed(f"Unerwarteter Fehler ({type(error).__name__}).")
    print(message)
    if _in_actions() and not args.check:
        print(f"::notice title=Docker Hub::{_command_text(message)}")
    return 0


def _in_actions() -> bool:
    """In GitHub Actions kommt jeder Satz zusätzlich als Annotation: Die liest man auch ohne Anmeldung, das
    Log eines Laufs nicht."""
    return os.environ.get("GITHUB_ACTIONS") == "true"


def _failed(message: str) -> int:
    print(message, file=sys.stderr)
    if _in_actions():
        print(f"::error title=Docker Hub::{_command_text(message)}")
    return 1


def _command_text(text: str) -> str:
    """Text für einen Workflow-Befehl von GitHub Actions: Prozent und Zeilenenden maskiert."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


if __name__ == "__main__":
    sys.exit(main())
