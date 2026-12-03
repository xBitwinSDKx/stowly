"""Versionsnummern und Release-Text von Stowly (docs/betrieb.md, Abschnitt 9.4).

    python scripts/release.py 0.3.0           Nummer überall setzen (CHANGELOG.md braucht "## 0.3.0"),
                                              danach die Vertragsdateien neu erzeugen (docs/openapi.json)
    python scripts/release.py --check 0.3.0   prüfen, dass überall 0.3.0 steht (für GitHub Actions; dort
                                              auch, dass UPDATE_REPO das Repository des Laufs ist)
    python scripts/release.py --notes 0.3.0   den Abschnitt "## 0.3.0" aus CHANGELOG.md ausgeben

Die Nummer steht an sechs Stellen: server/stowly/__init__.py, print/stowly_print/__init__.py (der Pi
schickt sie beim Koppeln mit), server/pyproject.toml, print/pyproject.toml, web/package.json und
web/package-lock.json (zweimal). Sie ist SemVer ohne Zusatz; ein Tag mit Zusatz (v0.3.0-rc.1) ist eine
Vorabversion derselben Nummer. Nur Standardbibliothek.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
CHANGELOG = ROOT / "CHANGELOG.md"
# Wo der Server nach neuen Versionen fragt, steht fest im Code (UPDATE_REPO), nicht im Image.
CONFIG = ROOT / "server" / "stowly" / "config.py"
INIT = ROOT / "server" / "stowly" / "__init__.py"
PRINT_INIT = ROOT / "print" / "stowly_print" / "__init__.py"
INITS = (INIT, PRINT_INIT)
PYPROJECTS = (ROOT / "server" / "pyproject.toml", ROOT / "print" / "pyproject.toml")
PACKAGE = ROOT / "web" / "package.json"
LOCK = ROOT / "web" / "package-lock.json"

_INIT_LINE = re.compile(r'^__version__ = "([^"]*)"$', re.MULTILINE)
_PYPROJECT_LINE = re.compile(r'^version = "([^"]*)"$', re.MULTILINE)
_JSON_LINE = re.compile(r'^(  "version": ")([^"]*)(",?)$', re.MULTILINE)
_LOCK_ROOT = re.compile(r'^(    "": \{\n(?:      .*\n)*?      "version": ")([^"]*)(",?)$', re.MULTILINE)
_UPDATE_REPO_LINE = re.compile(r'^UPDATE_REPO = "([^"]*)"$', re.MULTILINE)


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _write(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


def found() -> dict[str, str]:
    """Die Nummer an jeder Stelle, so wie sie dort steht."""
    numbers: dict[str, str] = {}
    for path in INITS:
        match = _INIT_LINE.search(_read(path))
        numbers[str(path.relative_to(ROOT))] = match.group(1) if match else "?"
    for path in PYPROJECTS:
        match = _PYPROJECT_LINE.search(_read(path))
        numbers[str(path.relative_to(ROOT))] = match.group(1) if match else "?"
    numbers[str(PACKAGE.relative_to(ROOT))] = json.loads(_read(PACKAGE))["version"]
    lock = json.loads(_read(LOCK))
    numbers[f"{LOCK.relative_to(ROOT)} (oben)"] = lock["version"]
    numbers[f'{LOCK.relative_to(ROOT)} (packages."")'] = lock["packages"][""]["version"]
    return numbers


def notes(version: str) -> str | None:
    """Der Abschnitt "## <version>" aus CHANGELOG.md, ohne die Überschrift; None, wenn er fehlt."""
    lines = _read(CHANGELOG).splitlines()
    heading = re.compile(rf"^## \[?{re.escape(version)}\]?(\s|$)")
    for index, line in enumerate(lines):
        if heading.match(line):
            body: list[str] = []
            for following in lines[index + 1 :]:
                if following.startswith("## "):
                    break
                body.append(following)
            return "\n".join(body).strip() + "\n"
    return None


def update_repo_problem(env: Mapping[str, str] | None = None) -> str | None:
    """Fragt der Server dort nach neuen Versionen, wo dieses Release entsteht? ``UPDATE_REPO`` in
    server/stowly/config.py muss das Repository sein, in dem GitHub Actions läuft (``GITHUB_REPOSITORY``,
    ohne ``env`` aus der Umgebung des Prozesses). Groß- und Kleinschreibung zählen dabei nicht, wie bei
    GitHub. Außerhalb von GitHub Actions gibt es nichts zu vergleichen.

    Liefert die Meldung für den Betreiber, sonst ``None``. Sie nennt beide nur beim Namen.
    """
    env = os.environ if env is None else env
    if env.get("GITHUB_ACTIONS") != "true":
        return None
    place = CONFIG.relative_to(ROOT).as_posix()
    match = _UPDATE_REPO_LINE.search(_read(CONFIG))
    if match is None:
        return f'{place}: Zeile UPDATE_REPO = "…" nicht gefunden.'
    repository = env.get("GITHUB_REPOSITORY", "").strip()
    if not repository:
        return "GITHUB_REPOSITORY ist nicht gesetzt; UPDATE_REPO lässt sich nicht prüfen."
    if match.group(1).strip().casefold() != repository.casefold():
        return (
            f"{place}: UPDATE_REPO nennt ein anderes Repository als GITHUB_REPOSITORY. Ein Server aus diesem "
            "Release fragte dort nach neuen Versionen und nicht hier. UPDATE_REPO auf dieses Repository setzen "
            "(Besitzer/Name)."
        )
    return None


def set_version(version: str) -> None:
    """Setzt die Nummer an allen Stellen; ändert sonst kein Zeichen der Dateien."""

    def replace_once(pattern: re.Pattern[str], text: str, replacement: str, path: Path) -> str:
        new, count = pattern.subn(replacement, text, count=1)
        if count != 1:
            raise SystemExit(f"{path.relative_to(ROOT)}: Versionszeile nicht gefunden.")
        return new

    for path in INITS:
        _write(path, replace_once(_INIT_LINE, _read(path), f'__version__ = "{version}"', path))
    for path in PYPROJECTS:
        _write(path, replace_once(_PYPROJECT_LINE, _read(path), f'version = "{version}"', path))
    _write(PACKAGE, replace_once(_JSON_LINE, _read(PACKAGE), rf"\g<1>{version}\g<3>", PACKAGE))
    lock = replace_once(_JSON_LINE, _read(LOCK), rf"\g<1>{version}\g<3>", LOCK)
    _write(LOCK, replace_once(_LOCK_ROOT, lock, rf"\g<1>{version}\g<3>", LOCK))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="nur prüfen, nichts ändern")
    mode.add_argument("--notes", action="store_true", help="den Abschnitt aus CHANGELOG.md ausgeben")
    parser.add_argument("version", help="SemVer ohne Zusatz, etwa 0.3.0")
    args = parser.parse_args(argv)

    version = args.version.removeprefix("v")
    if not VERSION.match(version):
        print(f"'{args.version}' ist keine Version wie 1.2.3.", file=sys.stderr)
        return 2

    if args.notes:
        text = notes(version)
        if text is None:
            print(f"CHANGELOG.md hat keinen Abschnitt '## {version}'.", file=sys.stderr)
            return 1
        sys.stdout.buffer.write(text.encode("utf-8"))
        return 0

    if notes(version) is None:
        print(f"CHANGELOG.md hat keinen Abschnitt '## {version}'.", file=sys.stderr)
        return 1

    if args.check:
        wrong = {place: number for place, number in found().items() if number != version}
        for place, number in wrong.items():
            print(f"{place}: {number} statt {version}", file=sys.stderr)
        problem = update_repo_problem()
        if problem is not None:
            # Das gibt es nur in GitHub Actions: als Annotation am Lauf, die GitHub auch ohne Anmeldung zeigt.
            print(f"::error title=Release::{problem}", flush=True)
        return 1 if wrong or problem is not None else 0

    set_version(version)
    for place, number in found().items():
        print(f"{place}: {number}")
    # docs/openapi.json trägt die Version: Die Vertragsdateien neu erzeugen, mit der Umgebung, die
    # dieses Skript startet (der Entwicklungsumgebung, in der stowly installiert ist).
    exported = subprocess.run([sys.executable, "-m", "stowly.contract.export"], cwd=ROOT, check=False)
    if exported.returncode != 0:
        print(
            "Die Vertragsdateien ließen sich nicht neu erzeugen. Bitte in der Entwicklungsumgebung "
            "'python -m stowly.contract.export' aufrufen.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
