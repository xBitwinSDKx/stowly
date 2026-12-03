"""Die Anleitungen zur Installation gegen Code und Image (docs/plan-0.7.md, Teil 1).

* Die Compose-Datei zum Kopieren steht an vier Stellen Zeichen für Zeichen gleich: docker-compose.yml und je
  ein Block ```yaml in README.md, in Abschnitt 3 von docs/betrieb.md und in docs/dockerhub.md. Sie passt zu
  EXPOSE und VOLUME im Dockerfile und zum festen Ort des Images im Code (``config.INSTALLED``).
* Kein gestrichener Name einer Variable und keines der Wörter des alten Wegs in README.md, docs/,
  server/stowly, web/src und den Kommentaren des Dockerfiles, mit genau den Ausnahmen des Plans.
* Jeder Verweis „docs/betrieb.md, Abschnitt N“ aus dem Code trifft eine Überschrift.
* Der neueste Abschnitt im CHANGELOG passt ganz in die App und beginnt mit „Von Hand“.
* Nichts in server/stowly und web/src nennt das Skript auf dem Rechner, das es seit 0.7.0 nicht mehr gibt.

Jeder Fund nennt Datei, Zeile und was dort steht.
"""

import ast
import importlib.util
import re
import sys
from collections.abc import Callable, Container, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest

from stowly import config as stowly_config
from stowly.contract.api import UPDATE_NOTES_MAX

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "docker-compose.yml"
README = ROOT / "README.md"
DOCS = ROOT / "docs"
BETRIEB = DOCS / "betrieb.md"
DOCKERHUB = DOCS / "dockerhub.md"
PRUEFLISTE = DOCS / "pruefliste.md"
CHANGELOG = ROOT / "CHANGELOG.md"
DOCKERFILE = ROOT / "Dockerfile"
SERVER = ROOT / "server" / "stowly"
CONFIG = SERVER / "config.py"
WEB = ROOT / "web" / "src"
SCRIPTS = ROOT / "scripts"
RELEASE = SCRIPTS / "release.py"
WORKFLOWS = ROOT / ".github" / "workflows"

# Das Image, das die Compose-Datei nennt: von Docker Hub, immer die neueste Version.
PUBLISHED_IMAGE = "xbitwinsdkx/stowly:latest"
# Der Titel des Kastens in Abschnitt 3 von docs/betrieb.md. Nur darin dürfen die alten Namen stehen.
BOX = "Von einer älteren Compose-Datei kommen"

# --- Was gestrichen ist ---------------------------------------------------------------------------

# Was Stowly 0.6.1 aus der Umgebung las: jeder Name mit STOWLY_ in server/stowly/config.py von 0.6.1
# (git show v0.6.1:server/stowly/config.py), 29 Namen.
READ_BY_0_6_1 = frozenset(
    {
        "STOWLY_ANTHROPIC_API_KEY",
        "STOWLY_ANTHROPIC_BASE_URL",
        "STOWLY_BACKUP_DIR",
        "STOWLY_BACKUP_RECIPIENTS",
        "STOWLY_BACKUP_TIME",
        "STOWLY_CSP",
        "STOWLY_DATA_DIR",
        "STOWLY_DEV",
        "STOWLY_HA_CA",
        "STOWLY_HA_SUMMARY_TOKEN",
        "STOWLY_HA_TODO_ENTITY",
        "STOWLY_HA_TOKEN",
        "STOWLY_HA_URL",
        "STOWLY_HOST",
        "STOWLY_HTTPS_PORT",
        "STOWLY_IMAGE_REF",
        "STOWLY_IMAGE_TAG",
        "STOWLY_LOG_LEVEL",
        "STOWLY_OFF_CONTACT",
        "STOWLY_OFF_ENABLED",
        "STOWLY_OFF_URL",
        "STOWLY_PASSWORD",
        "STOWLY_PI_BUNDLE",
        "STOWLY_PORT",
        "STOWLY_PUSH_CONTACT",
        "STOWLY_TIMEZONE",
        "STOWLY_UPDATE_REPO",
        "STOWLY_UPDATE_REPO_DEFAULT",
        "STOWLY_WEB_DIR",
    }
)
# Was dazu nur die Compose-Vorlage von 0.6.1 kannte (git show v0.6.1:.env.example).
TEMPLATE_0_6_1 = frozenset(
    {"STOWLY_IMAGE", "STOWLY_VERSION", "STOWLY_PUBLISH", "STOWLY_VOLUME", "STOWLY_USB_GID"}
)
# Gestrichen ist jeder dieser Namen, dazu jeder der Abbruch-Liste und jeder ohne Wirkung, außer denen, die der
# Server liest.
STRUCK = frozenset(
    (READ_BY_0_6_1 | TEMPLATE_0_6_1 | set(stowly_config.REFUSED) | stowly_config.OBSOLETE)
    - set(stowly_config.ENVIRONMENT)
)
_NAME = re.compile(r"STOWLY_[A-Za-z0-9_]+")
# Die Wörter des alten Wegs. „.env“ auch in .env.example und .env.bak, nicht in import.meta.env oder
# os.environ; „TZ“ nur als eigenes Wort.
WORDS = (
    (".env", re.compile(r"(?<![\w.])\.env\b")),
    ("env_file", re.compile(r"\benv_file\b")),
    ("docker-compose.override.yml", re.compile(r"docker-compose\.override\.yml")),
    ("stowly_stowly-data", re.compile(r"stowly_stowly-data")),
    ("TZ", re.compile(r"(?<!\w)TZ(?!\w)")),
)
# Das Skript auf dem Rechner, das bis 0.6.1 bei Docker Compose die Updates einspielte.
OLD_SCRIPT = re.compile(r"stowly-update\.sh")

# --- Dateien --------------------------------------------------------------------------------------

TEXT_SUFFIXES = frozenset(
    {".css", ".html", ".js", ".json", ".md", ".py", ".sh", ".sql", ".svg", ".ts", ".tsx", ".yml"}
)


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def lines_of(path: Path) -> list[str]:
    """Die Zeilen einer Textdatei, ohne Zeilenende."""
    return path.read_text("utf-8").split("\n")


def files_below(folder: Path) -> list[Path]:
    """Jede Textdatei unter ``folder``, ohne die Zwischenspeicher von Python. Andere Dateien öffnet der Test
    nicht."""
    return sorted(
        path
        for path in folder.rglob("*")
        if path.suffix in TEXT_SUFFIXES and "__pycache__" not in path.parts and path.is_file()
    )


def excerpt(text: str, limit: int = 120) -> str:
    """Eine Zeile für einen Befund, gekürzt."""
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --- Markdown -------------------------------------------------------------------------------------

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*([\w+-]*)")
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*$")


def _closes(line: str, fence: str) -> bool:
    """Schließt ``line`` den Block, der mit ``fence`` begann?"""
    found = _FENCE.match(line)
    return bool(
        found and found.group(1)[0] == fence[0] and len(found.group(1)) >= len(fence) and not found.group(2)
    )


def fenced(lines: list[str]) -> list[bool]:
    """Je Zeile, ob sie zu einem Block zwischen Zäunen gehört, die Zäune mitgezählt."""
    inside: list[bool] = []
    fence = ""
    for line in lines:
        if fence:
            inside.append(True)
            if _closes(line, fence):
                fence = ""
            continue
        opened = _FENCE.match(line)
        inside.append(opened is not None)
        fence = opened.group(1) if opened else ""
    return inside


@dataclass(frozen=True)
class Heading:
    index: int  # die Zeile, ab 0
    level: int
    title: str

    @property
    def number(self) -> str | None:
        """„3“ für „3. Start mit Docker Compose“, „9.4“ für „9.4 Eine neue Version veröffentlichen“."""
        found = re.match(r"(\d+(?:\.\d+)*)\.?(?:\s|$)", self.title)
        return found.group(1) if found else None


def headings(lines: list[str]) -> list[Heading]:
    inside = fenced(lines)
    found = []
    for index, line in enumerate(lines):
        heading = _HEADING.match(line)
        if heading and not inside[index]:
            found.append(Heading(index, len(heading.group(1)), heading.group(2)))
    return found


def section(lines: list[str], number: str) -> tuple[int, int]:
    """Anfang und Ende (Zeilen ab 0, das Ende ausgenommen) des Abschnitts ``number`` samt Unterabschnitten."""
    found = headings(lines)
    for position, heading in enumerate(found):
        if heading.number == number:
            later = (other.index for other in found[position + 1 :] if other.level <= heading.level)
            return heading.index, next(later, len(lines))
    raise AssertionError(f"docs/betrieb.md: keine Überschrift „{number}“")


def yaml_blocks(lines: list[str], start: int = 0, end: int | None = None) -> list[tuple[int, str]]:
    """Die Blöcke ```yaml, deren Zaun zwischen ``start`` und ``end`` steht: die Zeile des Zauns (ab 0) und der
    Inhalt, jede Zeile mit ihrem Ende."""
    end = len(lines) if end is None else end
    blocks = []
    index = start
    while index < end:
        opened = _FENCE.match(lines[index])
        if not opened:
            index += 1
            continue
        closing = index + 1
        while closing < len(lines) and not _closes(lines[closing], opened.group(1)):
            closing += 1
        if opened.group(2) in ("yaml", "yml"):
            blocks.append((index, "".join(f"{line}\n" for line in lines[index + 1 : closing])))
        index = closing + 1
    return blocks


# --- Die Compose-Datei an vier Stellen ------------------------------------------------------------


def compose_in(path: Path, lines: list[str], start: int = 0, end: int | None = None) -> tuple[int, str]:
    """Der erste Block ```yaml, der mit „services:“ beginnt: die Zeile des Zauns (ab 0) und der Inhalt."""
    blocks = [(index, text) for index, text in yaml_blocks(lines, start, end) if text.startswith("services:")]
    assert blocks, f"{rel(path)}:{start + 1}: kein Block ```yaml, der mit „services:“ beginnt"
    return blocks[0]


def compose_places() -> dict[Path, tuple[int, str]]:
    """Die Compose-Datei in README.md, in Abschnitt 3 von docs/betrieb.md und in docs/dockerhub.md."""
    places = {path: compose_in(path, lines_of(path)) for path in (README, DOCKERHUB)}
    lines = lines_of(BETRIEB)
    places[BETRIEB] = compose_in(BETRIEB, lines, *section(lines, "3"))
    return places


def first_difference(expected: str, found: str) -> tuple[int, str]:
    """Die erste Zeile (ab 1), in der ``found`` von ``expected`` abweicht, und was dort anders ist."""
    wanted, seen = expected.split("\n"), found.split("\n")
    for number, (first, second) in enumerate(zip(wanted, seen, strict=False), 1):
        if first != second:
            return number, f"erwartet „{first}“, dort steht „{second}“"
    return min(len(wanted), len(seen)), f"{len(seen) - 1} statt {len(wanted) - 1} Zeilen"


def test_the_compose_file_is_the_same_in_all_four_places() -> None:
    """docker-compose.yml ist das Original. README.md, Abschnitt 3 von docs/betrieb.md und docs/dockerhub.md
    zeigen es Zeichen für Zeichen, je im ersten Block ```yaml, der mit „services:“ beginnt."""
    original = COMPOSE.read_text("utf-8")
    assert original.startswith("services:\n") and original.endswith("\n")
    wrong = []
    for path, (fence, text) in compose_places().items():
        if text != original:
            offset, what = first_difference(original, text)
            wrong.append(f"{rel(path)}:{fence + 1 + offset}: {what}")
    assert not wrong, "Die Compose-Datei weicht von docker-compose.yml ab:\n" + "\n".join(wrong)


def test_the_compose_file_fits_the_image() -> None:
    """Das veröffentlichte Image, die Ports aus EXPOSE außen wie innen, das Volume aus VOLUME und nur
    Variablen, die der Server liest. Ports und Datenordner sind dieselben wie im Code
    (``config.INSTALLED``)."""
    text = COMPOSE.read_text("utf-8")
    dockerfile = DOCKERFILE.read_text("utf-8")
    exposed = re.search(r"^EXPOSE ([0-9 ]+)$", dockerfile, re.MULTILINE)
    volume = re.search(r'^VOLUME \["([^"]+)"\]$', dockerfile, re.MULTILINE)
    assert exposed and volume, "Dockerfile: EXPOSE oder VOLUME fehlt"
    installed = stowly_config.INSTALLED
    ports = [int(port) for port in exposed.group(1).split()]
    assert ports == [installed.port, installed.https_port], f"Dockerfile: EXPOSE {exposed.group(1)}"
    assert volume.group(1) == installed.data_dir.as_posix(), f"Dockerfile: VOLUME {volume.group(1)}"

    assert re.findall(r"^    image: (\S+)$", text, re.MULTILINE) == [PUBLISHED_IMAGE]
    assert re.findall(r"^    container_name: (\S+)$", text, re.MULTILINE) == ["stowly"]
    assert re.findall(r"^    restart: (\S+)$", text, re.MULTILINE) == ["unless-stopped"]
    published = [
        (int(outer), int(inner)) for outer, inner in re.findall(r'^      - "(\d+):(\d+)"', text, re.MULTILINE)
    ]
    assert published == [(port, port) for port in ports], published
    mounts = re.findall(r"^      - ([\w.-]+):(/\S*)$", text, re.MULTILINE)
    assert mounts == [("stowly-data", volume.group(1))], mounts
    assert re.search(r"^volumes:\n  stowly-data:\n    name: stowly-data\n\Z", text, re.MULTILINE), (
        "docker-compose.yml: Das Volume heißt nicht fest stowly-data"
    )
    names = re.findall(r"^      - (STOWLY_[A-Za-z0-9_]+)=", text, re.MULTILINE)
    assert names and set(names) <= set(stowly_config.ENVIRONMENT), names


def test_section_3_of_the_guide_has_the_file_the_table_and_the_box() -> None:
    """Abschnitt 3 von docs/betrieb.md: die Compose-Datei (oben geprüft), eine Tabelle mit einer Zeile für
    jede Variable, die der Server liest, und der Kasten für alle, die von einer älteren Compose-Datei
    kommen."""
    lines = lines_of(BETRIEB)
    start, end = section(lines, "3")
    box = box_lines(lines)
    assert box, f"docs/betrieb.md:{start + 1}: Abschnitt 3 hat keinen Kasten „{BOX}“"
    rows = [
        line
        for index, line in enumerate(lines[start:end], start)
        if line.startswith("|") and index not in box
    ]
    missing = [name for name in stowly_config.ENVIRONMENT if not any(f"| `{name}` |" in row for row in rows)]
    assert not missing, (
        f"docs/betrieb.md:{start + 1}: In der Tabelle von Abschnitt 3 fehlt {', '.join(missing)}"
    )


# --- Gestrichene Namen und die Wörter des alten Wegs ----------------------------------------------


def box_lines(lines: list[str]) -> range:
    """Die Zeilen (ab 0) des Kastens „Von einer älteren Compose-Datei kommen“ in Abschnitt 3 von
    docs/betrieb.md. Als Blockzitat jede Zeile mit „>“; als eigene Überschrift alles bis zur nächsten gleichen
    oder höheren; sonst der Absatz mit dem Titel bis zur nächsten Überschrift oder zur nächsten Zeile, die
    fett beginnt. Leer, wenn es ihn nicht gibt."""
    start, end = section(lines, "3")
    inside = fenced(lines)
    title = next((index for index in range(start, end) if BOX in lines[index] and not inside[index]), None)
    if title is None:
        return range(0)

    def quoted(index: int) -> bool:
        return lines[index].lstrip().startswith(">")

    if quoted(title):
        first = title
        while first > start and quoted(first - 1):
            first -= 1
        last = title + 1
        while last < end and (
            quoted(last) or (not lines[last].strip() and last + 1 < end and quoted(last + 1))
        ):
            last += 1
        return range(first, last)
    heading = _HEADING.match(lines[title])
    if heading:
        level = len(heading.group(1))
        later = (other.index for other in headings(lines) if other.index > title and other.level <= level)
        return range(title, min(next(later, end), end))
    last = title + 1
    while last < end and (inside[last] or not (_HEADING.match(lines[last]) or lines[last].startswith("**"))):
        last += 1
    return range(title, last)


_DATE = re.compile(r"(?<![\d.])(?:0?[1-9]|[12][0-9]|3[01])\.(?:0?[1-9]|1[0-2])\.20[0-9]{2}(?![0-9])")
_ITEM = re.compile(r"^([ \t]*)(?:[-*+]|[0-9]+\.)[ \t]")
_CHECKBOX = re.compile(r"^[-*+][ \t]+\[[ xX]\]")


def _starts_paragraph(lines: list[str], index: int) -> bool:
    """Beginnt in Zeile ``index`` ein Absatz (am linken Rand, nach einer leeren Zeile, einer Überschrift oder
    einer Liste)?"""
    line = lines[index]
    if not line.strip() or line[0].isspace() or line.startswith(("#", "|", ">")) or _ITEM.match(line):
        return False
    previous = lines[index - 1] if index else ""
    return (
        not previous.strip()
        or previous.startswith("#")
        or bool(_ITEM.match(previous))
        or previous[0].isspace()
    )


def dated_lines(lines: list[str]) -> set[int]:
    """Die Zeilen (ab 0) der datierten Einträge in docs/pruefliste.md. Ein Eintrag ist datiert, wenn seine
    erste Zeile ein Datum nennt („**Stand 14.11.2026** …“, „- [x] **64.** … (16.11.2026)“). Zu einem Punkt
    einer Liste gehört alles, was tiefer eingerückt folgt; zu einem Absatz alles bis zur nächsten leeren
    Zeile, zur nächsten Überschrift oder zum nächsten Punkt zum Abhaken."""
    excepted: set[int] = set()
    for index, line in enumerate(lines):
        if not _DATE.search(line):
            continue
        item = _ITEM.match(line)
        last = index + 1
        if item:
            depth = len(item.group(1))
            while (
                last < len(lines)
                and lines[last].strip()
                and len(lines[last]) - len(lines[last].lstrip()) > depth
            ):
                last += 1
        elif _starts_paragraph(lines, index):
            while (
                last < len(lines)
                and lines[last].strip()
                and not lines[last].startswith("#")
                and not _CHECKBOX.match(lines[last])
            ):
                last += 1
        else:
            continue
        excepted.update(range(index, last))
    return excepted


def list_lines(lines: list[str]) -> set[int]:
    """Die Zeilen (ab 0) der Listen REFUSED und OBSOLETE in server/stowly/config.py samt dem Kommentar direkt
    darüber. Dort stehen die gestrichenen Namen mit dem Satz zur Abhilfe."""
    excepted: set[int] = set()
    for node in ast.parse("\n".join(lines)).body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        if any(isinstance(target, ast.Name) and target.id in ("REFUSED", "OBSOLETE") for target in targets):
            first = node.lineno - 1
            while first > 0 and lines[first - 1].lstrip().startswith("#"):
                first -= 1
            excepted.update(range(first, node.end_lineno or node.lineno))
    return excepted


def checked(path: Path) -> Iterator[tuple[int, str]]:
    """Die Zeilen einer Datei, für die das Verbot gilt (Nummer ab 1, Text). Ausgenommen sind der Kasten in
    docs/betrieb.md, die datierten Einträge in docs/pruefliste.md und die Listen in config.py; vom Dockerfile
    zählen nur die Kommentare."""
    lines = lines_of(path)
    excepted: Container[int] = ()
    if path == BETRIEB:
        excepted = box_lines(lines)
    elif path == PRUEFLISTE:
        excepted = dated_lines(lines)
    elif path == CONFIG:
        excepted = list_lines(lines)
    for index, line in enumerate(lines):
        if index in excepted or (path == DOCKERFILE and not line.lstrip().startswith("#")):
            continue
        yield index + 1, line


def findings(text: str) -> list[str]:
    """Was in ``text`` gestrichen ist: Namen von Variablen und Wörter des alten Wegs."""
    names = [f"gestrichener Name {name}" for name in dict.fromkeys(_NAME.findall(text)) if name in STRUCK]
    return names + [f"Wort {word}" for word, pattern in WORDS if pattern.search(text)]


AREAS: dict[str, Callable[[], list[Path]]] = {
    "README.md": lambda: [README],
    # Ohne die Pläne: Sie halten fest, was galt, als sie entstanden.
    "docs": lambda: [path for path in files_below(DOCS) if not path.name.startswith("plan-")],
    "server/stowly": lambda: files_below(SERVER),
    "web/src": lambda: files_below(WEB),
    "Dockerfile": lambda: [DOCKERFILE],
}


@pytest.mark.parametrize("area", list(AREAS))
def test_no_struck_name_and_no_word_of_the_old_way(area: str) -> None:
    """Kein Name, den es nicht mehr gibt, und keines der Wörter .env, env_file, docker-compose.override.yml,
    stowly_stowly-data und TZ. Ausgenommen sind nur der Kasten in Abschnitt 3 von docs/betrieb.md, die
    datierten Einträge in docs/pruefliste.md, die Pläne unter docs/ und die Listen REFUSED und OBSOLETE in
    config.py; CHANGELOG.md prüft der Test nicht."""
    found = [
        f"{rel(path)}:{number}: {finding}: {excerpt(text)}"
        for path in AREAS[area]()
        for number, text in checked(path)
        for finding in findings(text)
    ]
    assert not found, f"{len(found)} Funde in {area}:\n" + "\n".join(found)


def test_the_exceptions_reach_exactly_as_far_as_the_plan_allows() -> None:
    """Die Regeln für die Ausnahmen an kleinen Beispielen: Was nach dem Kasten, nach einem datierten Eintrag
    oder außerhalb der Listen steht, zählt wieder."""
    quoted = [
        "## 3. Start mit Docker Compose",
        "",
        f"> **{BOX}.** Die alte `.env` und STOWLY_PUBLISH.",
        ">",
        ">    ```yaml",
        ">    name: stowly_stowly-data",
        ">    ```",
        "",
        "Danach zählt wieder: `.env`.",
        "## 4. Weiter",
    ]
    assert list(box_lines(quoted)) == [2, 3, 4, 5, 6]
    titled = [
        "## 3. Start",
        "",
        f"### {BOX}",
        "",
        "Mit `.env`.",
        "",
        "### Freiwillige Zeilen",
        "## 4. Weiter",
    ]
    assert list(box_lines(titled)) == [2, 3, 4, 5]
    bold = ["## 3. Start", "", f"**{BOX}**", "Mit `.env`.", "", "**Freiwillige Zeilen**", "## 4. Weiter"]
    assert list(box_lines(bold)) == [2, 3, 4]
    assert box_lines(["## 3. Start", "", "Nur `.env`.", "## 4. Weiter"]) == range(0)

    checklist = [
        "## T. Updates",
        "",
        "- [ ] **58.** Einrichten mit der `.env`.",
        "",
        "**Stand 16.11.2026** (DSM):",
        "- **58:** stellt die `.env` um",
        "  - Unterpunkt",
        "- [ ] **59.** Ohne Datum.",
        "- [x] **64.** Umgestellt (16.11.2026).",
        "  - mit `docker-compose.override.yml`",
        "- [ ] **65.** Ohne Datum.",
        "  - **Stand 14.11.2026:** dazu",
        "    - tiefer",
        "  - wieder ohne Datum",
        "**Stand TT.MM.JJJJ:** offen, Version 0.7.0.",
    ]
    assert dated_lines(checklist) == {4, 5, 6, 8, 9, 11, 12}

    source = [
        "# Kommentar über etwas anderem",
        "X = 1",
        "# Die Abbruch-Liste",
        "REFUSED = {",
        '    "STOWLY_PORT": 1,',
        "}",
        "",
        'OBSOLETE: frozenset[str] = frozenset({"STOWLY_IMAGE"})',
        'Y = "STOWLY_PORT"',
    ]
    assert list_lines(source) == {2, 3, 4, 5, 7}

    assert "STOWLY_PORT" in STRUCK and "STOWLY_PUBLISH" in STRUCK and "STOWLY_TIMEZONE" not in STRUCK
    assert findings("Leer heißt nicht gesetzt: STOWLY_PORT=, TZ=Europe/Berlin") == [
        "gestrichener Name STOWLY_PORT",
        "Wort TZ",
    ]
    assert findings("cp .env.example .env; env_file: stowly_stowly-data") == [
        "Wort .env",
        "Wort env_file",
        "Wort stowly_stowly-data",
    ]
    assert (
        findings("import.meta.env, os.environ, TZDATA, UTZ, STOWLY_E2E_PORT, STOWLY_TIMEZONE, STOWLY_…") == []
    )


# --- Verweise, CHANGELOG und das alte Skript ------------------------------------------------------

_NUMBER = r"\d+(?:\.\d+)*"
# „docs/betrieb.md, Abschnitt 9.4“, „(docs/betrieb.md, 18.2 und 18.4)“ oder
# „docs/betrieb.md, Abschnitt 12 und 14.3“.
_REFERENCE = re.compile(
    r"docs/betrieb\.md`?\)?,?[ \t]*(?:Abschnitte?[ \t]+)?"
    rf"({_NUMBER}(?:[ \t]*(?:,|und|bis|–)[ \t]*{_NUMBER})*)"
)


def code_files() -> list[Path]:
    """Der Code: Server, Web-App, Dockerfile, Skripte und Workflows."""
    return [
        *files_below(SERVER),
        *files_below(WEB),
        DOCKERFILE,
        *files_below(SCRIPTS),
        *files_below(WORKFLOWS),
    ]


def test_every_reference_from_the_code_to_the_guide_hits_a_heading() -> None:
    """Meldungen und Kommentare nennen Abschnitte von docs/betrieb.md mit Nummer, etwa
    „docs/betrieb.md, Abschnitt 9“. Jede genannte Nummer ist dort eine Überschrift."""
    numbers = {heading.number for heading in headings(lines_of(BETRIEB)) if heading.number}
    cited = 0
    wrong = []
    for path in code_files():
        for line_number, line in enumerate(lines_of(path), 1):
            for reference in _REFERENCE.finditer(line):
                for number in re.findall(_NUMBER, reference.group(1)):
                    cited += 1
                    if number not in numbers:
                        wrong.append(
                            f"{rel(path)}:{line_number}: Abschnitt {number} gibt es nicht: {excerpt(line)}"
                        )
    assert cited, "Der Code nennt keinen Abschnitt von docs/betrieb.md; passt das Muster noch?"
    assert not wrong, f"{len(wrong)} Verweise ins Leere:\n" + "\n".join(wrong)


def release_script() -> ModuleType:
    """scripts/release.py, das aus CHANGELOG.md den Text des Releases nimmt."""
    spec = importlib.util.spec_from_file_location("release_script_for_docs", RELEASE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_newest_section_of_the_changelog_fits_into_the_app() -> None:
    """Der Abschnitt der neuesten Version wird zum Text ihres Releases (scripts/release.py); die App zeigt
    davon höchstens UPDATE_NOTES_MAX Zeichen. Vorn steht, was beim Umstieg von Hand zu tun ist."""
    lines = lines_of(CHANGELOG)
    index = next((index for index, line in enumerate(lines) if line.startswith("## ")), None)
    assert index is not None, "CHANGELOG.md: kein Abschnitt „## <Version>“"
    version = lines[index][3:].strip().strip("[]")
    notes = release_script().notes(version)
    assert notes is not None, (
        f"CHANGELOG.md:{index + 1}: scripts/release.py findet den Abschnitt {version} nicht"
    )
    assert len(notes) <= UPDATE_NOTES_MAX, (
        f"CHANGELOG.md:{index + 1}: Der Abschnitt {version} hat {len(notes)} Zeichen; die App zeigt "
        f"höchstens {UPDATE_NOTES_MAX} und schneidet den Rest ab."
    )
    first = next((number for number in range(index + 1, len(lines)) if lines[number].strip()), index)
    assert re.match(r"[*_]*Von Hand", notes), (
        f"CHANGELOG.md:{first + 1}: Der Abschnitt {version} beginnt nicht mit „Von Hand“: "
        f"{excerpt(lines[first])}"
    )


def test_nothing_in_server_and_web_names_the_old_update_script() -> None:
    """Das Skript updater/stowly-update.sh gibt es seit 0.7.0 nicht mehr; keine Meldung und kein Kommentar in
    server/stowly und web/src verweist darauf."""
    found = [
        f"{rel(path)}:{number}: {excerpt(line)}"
        for path in [*files_below(SERVER), *files_below(WEB)]
        for number, line in enumerate(lines_of(path), 1)
        if OLD_SCRIPT.search(line)
    ]
    assert not found, f"{len(found)} Verweise auf das Skript, das es nicht mehr gibt:\n" + "\n".join(found)
