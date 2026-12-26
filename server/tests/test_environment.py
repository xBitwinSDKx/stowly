"""Die Umgebung beim Start (docs/plan-0.7.md, Abschnitt 2): Was der Server liest, was er nur nennt und was
den Start verweigert.

``TABLE`` hält für jeden der 29 Namen, die Stowly 0.6.1 las, und für die fünf Namen der alten Compose-Datei
fest, was ein harmloser Wert, ein eigener Wert und eine leere Zeile beim Start bewirken. Ändert sich das
Schicksal eines Namens, ändert sich nur seine Zeile. Gestartet wird wie im Image: installiert und ohne
Argument (``installed``, ``launch`` in conftest.py).
"""

import ast
import enum
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest
from anthropic_fake import KEY, OTHER_KEY
from support import QUICK, TEST_PASSWORD, named
from test_config import age_key, ca_file

import stowly
from stowly import config
from stowly.__main__ import CONFIG_FAILURE
from stowly.config import CONFIG_ERROR, NO_EFFECT, UNKNOWN, Settings


class Fate(enum.Enum):
    """Was ein Wert beim Start bewirkt."""

    READ = "liest"  # Der Server übernimmt den Wert; keine Zeile.
    NAMED = "nur genannt"  # „Ohne Wirkung, nichts zu tun: …"; Stowly läuft wie ohne die Zeile.
    REFUSED = "verweigert"  # „Konfigurationsfehler: …"; Exit-Code 2.
    UNKNOWN = "unbekannt"  # „Unbekannt, ohne Wirkung: …"; Stowly läuft wie ohne die Zeile.
    UNSET = "nicht gesetzt"  # Keine Zeile; Stowly läuft wie ohne sie.


# Das Schicksal mit harmlosem Wert, mit eigenem Wert und mit leerer Zeile.
KINDS = ("harmlos", "eigen", "leer")
READS = (Fate.READ, Fate.READ, Fate.UNSET)
FIXED = (Fate.NAMED, Fate.REFUSED, Fate.UNSET)  # der Ort steht im Code; harmlos ist der Wert des alten Images
GONE = (Fate.NAMED, Fate.NAMED, Fate.UNSET)
ARGUMENT_ONLY = (Fate.REFUSED, Fate.REFUSED, Fate.UNSET)
APP_ONLY = (Fate.REFUSED, Fate.REFUSED, Fate.UNSET)  # jeder Wert fiele still aus; die Meldung nennt den Ort
TYPO = (Fate.UNKNOWN, Fate.UNKNOWN, Fate.UNSET)

# Werte, die erst zur Laufzeit entstehen (``real``): Dateien mit einer CA und öffentliche age-Schlüssel.
CA, OTHER_CA, AGE, OTHER_AGE = "<ca>", "<andere-ca>", "<age>", "<anderer-age>"


@dataclass(frozen=True)
class Row:
    """Ein Name mit einem harmlosen und einem eigenen Wert, dazu das Schicksal je Art des Werts (``KINDS``)."""

    name: str
    harmless: str
    own: str
    fates: tuple[Fate, Fate, Fate]


TABLE = (
    # Die fünf, die bleiben.
    Row("STOWLY_TIMEZONE", "Europe/Berlin", "America/New_York", READS),
    Row("STOWLY_OFF_ENABLED", "1", "0", (Fate.READ, Fate.READ, Fate.READ)),  # leer heißt aus
    Row("STOWLY_LOG_LEVEL", "info", "debug", READS),
    Row("STOWLY_CSP", "off", "default-src 'self'", READS),
    Row("STOWLY_HA_CA", CA, OTHER_CA, READS),
    # Nur noch in der App, jeder Wert fiele sonst still aus (das Passwort dazu im Terminal mit --set-password).
    Row("STOWLY_PASSWORD", TEST_PASSWORD, "ein-anderes-passwort", APP_ONLY),
    Row("STOWLY_PUSH_CONTACT", "mailto:betrieb@example.org", "https://stowly.example/kontakt", APP_ONLY),
    Row("STOWLY_BACKUP_RECIPIENTS", AGE, OTHER_AGE, APP_ONLY),
    Row("STOWLY_UPDATE_REPO", "xBitwinSDKx/stowly", "beispiel/stowly", APP_ONLY),
    Row("STOWLY_HA_URL", "http://ha.example:8123", "https://ha.example", APP_ONLY),
    Row("STOWLY_HA_TOKEN", "ha-token-zum-testen", "ein-anderer-ha-token", APP_ONLY),
    Row("STOWLY_HA_TODO_ENTITY", "todo.einkaufsliste", "todo.zuhause", APP_ONLY),
    Row("STOWLY_HA_SUMMARY_TOKEN", "s" * 40, "t" * 48, APP_ONLY),
    Row("STOWLY_ANTHROPIC_API_KEY", KEY, OTHER_KEY, APP_ONLY),
    # Der Ort steht im Code.
    Row("STOWLY_HOST", "0.0.0.0", "127.0.0.1", FIXED),
    Row("STOWLY_PORT", "8010", "9000", FIXED),
    Row("STOWLY_HTTPS_PORT", "8443", "9443", FIXED),
    Row("STOWLY_DATA_DIR", "/data", "/srv/stowly", FIXED),
    Row("STOWLY_WEB_DIR", "/app/web", "/srv/web", FIXED),
    Row("STOWLY_PI_BUNDLE", "/app/pi-bundle.tar.gz", "/srv/pi-bundle.tar.gz", FIXED),
    Row("STOWLY_BACKUP_DIR", "/backups", "/srv/sicherung", FIXED),
    # Ohne Wirkung, ohne dass etwas ausfällt (die Uhrzeit der Sicherung kommt aus der App, sonst 03:30).
    Row("STOWLY_IMAGE_REF", "docker.io/xbitwinsdkx/stowly", "ghcr.io/xbitwinsdkx/stowly", GONE),
    Row("STOWLY_IMAGE_TAG", "0.6.1", "0.4.0", GONE),
    Row("STOWLY_UPDATE_REPO_DEFAULT", "xBitwinSDKx/stowly", "beispiel/stowly", GONE),
    Row("STOWLY_OFF_CONTACT", "betrieb@example.org", "kontakt@example.org", GONE),
    Row("STOWLY_BACKUP_TIME", "03:30", "04:15", GONE),
    # Nur noch Argumente für Entwicklung und Tests (--dev, --off-url, --anthropic-url).
    Row("STOWLY_DEV", "0", "1", ARGUMENT_ONLY),
    Row("STOWLY_OFF_URL", "https://world.openfoodfacts.org", "http://127.0.0.1:9", ARGUMENT_ONLY),
    Row("STOWLY_ANTHROPIC_BASE_URL", "https://api.anthropic.com", "http://127.0.0.1:4010", ARGUMENT_ONLY),
    # Die alte Compose-Datei, falls ihre .env über env_file im Container ankommt.
    Row("STOWLY_IMAGE", "xbitwinsdkx/stowly", "ghcr.io/xbitwinsdkx/stowly", GONE),
    Row("STOWLY_VERSION", "0.6.1", "0.2.0", GONE),
    Row("STOWLY_PUBLISH", "127.0.0.1:8010", "8010", GONE),
    Row("STOWLY_VOLUME", "stowly_stowly-data", "stowly-daten", GONE),
    Row("STOWLY_USB_GID", "46", "20", GONE),
)
# Namen, die Stowly nie kannte, auch Tippfehler.
TYPOS = (
    Row("STOWLY_OFF_ENABLD", "1", "0", TYPO),
    Row("STOWLY_HTTP_PORT", "8010", "9000", TYPO),
    Row("STOWLY_CONTAINER", "stowly", "mein-stowly", TYPO),
)

# Was Stowly 0.6.1 aus der Umgebung las (server/stowly/config.py jener Version) und was die alte
# Compose-Datei samt ihrem Skript kannte.
NAMES_0_6_1 = frozenset(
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
COMPOSE_NAMES = frozenset(
    {"STOWLY_IMAGE", "STOWLY_VERSION", "STOWLY_PUBLISH", "STOWLY_VOLUME", "STOWLY_USB_GID"}
)

# Was das Image 0.6.1 selbst setzte (Fall c: Die Klonregel des Updaters aus 0.5.1 übernimmt alles).
OLD_IMAGE = {
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONUNBUFFERED": "1",
    "PIP_NO_CACHE_DIR": "1",
    "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    "STOWLY_HOST": "0.0.0.0",
    "STOWLY_PORT": "8010",
    "STOWLY_HTTPS_PORT": "8443",
    "STOWLY_DATA_DIR": "/data",
    "STOWLY_WEB_DIR": "/app/web",
    "STOWLY_PI_BUNDLE": "/app/pi-bundle.tar.gz",
    "STOWLY_IMAGE_REF": "docker.io/xbitwinsdkx/stowly",
    "STOWLY_IMAGE_TAG": "0.6.1",
    "STOWLY_UPDATE_REPO_DEFAULT": "xBitwinSDKx/stowly",
}
# Die aktiven Zeilen der Vorlage .env.example von 0.6.1.
TEMPLATE = Path(__file__).parent / "fixtures" / "env_example_0.6.1.txt"
# Steht in keiner Meldung, wenn ein Wert ihn enthält.
MARK = "AUFFAELLIG"


@pytest.fixture(scope="module")
def real(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str], str]:
    """Ersetzt die Platzhalter der Tabelle (``CA``, ``AGE`` …) durch echte Werte; alles andere bleibt."""
    folder = tmp_path_factory.mktemp("werte")
    made = {
        CA: str(ca_file(folder / "ca.pem")),
        OTHER_CA: str(ca_file(folder / "andere-ca.pem")),
        AGE: age_key(),
        OTHER_AGE: age_key(),
    }
    return lambda value: made.get(value, value)


def template() -> dict[str, str]:
    lines = TEMPLATE.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


# --- Die Tabelle -----------------------------------------------------------------------------------


def test_the_table_has_every_name_once_and_config_knows_each_in_one_place():
    names = [row.name for row in TABLE]
    assert len(names) == len(set(names)) == 34
    assert set(names) == NAMES_0_6_1 | COMPOSE_NAMES
    places = (set(config.ENVIRONMENT), set(config.REFUSED), set(config.OBSOLETE))
    assert sum(len(place) for place in places) == len(set().union(*places))  # keiner an zwei Stellen
    assert set().union(*places) == set(names)
    assert not {row.name for row in TYPOS} & set(names)
    # Gelesen werden genau die fünf, die bleiben.
    assert {row.name for row in TABLE if row.fates[KINDS.index("eigen")] is Fate.READ} == set(
        config.ENVIRONMENT
    )
    assert len(config.ENVIRONMENT) == 5


@pytest.mark.parametrize(
    ("row", "kind"),
    [pytest.param(row, kind, id=f"{row.name}-{kind}") for row in (*TABLE, *TYPOS) for kind in KINDS],
)
def test_every_name_has_its_fate(row, kind, real, installed, launch):
    fate = row.fates[KINDS.index(kind)]
    value = {"harmlos": real(row.harmless), "eigen": real(row.own), "leer": ""}[kind]
    plain = launch([], quick=True)
    assert (plain.code, plain.lines) == (QUICK, ())
    started = launch([], {row.name: value}, quick=True)

    if fate is Fate.REFUSED:
        assert (started.code, started.settings, len(started.lines)) == (CONFIG_FAILURE, None, 1)
        line = started.lines[0]
        assert line.startswith(f"{CONFIG_ERROR}{row.name} ")
        assert line.endswith(config.REFUSED[row.name].remedy)
        return
    assert started.code == QUICK
    if fate is Fate.READ:
        assert started.lines == ()
        if kind != "harmlos":
            assert started.settings != plain.settings
        return
    assert started.settings == plain.settings
    if fate is Fate.UNSET:
        assert started.lines == ()
    else:
        assert len(started.lines) == 1
        assert named(started.lines[0], NO_EFFECT if fate is Fate.NAMED else UNKNOWN) == [row.name]


# --- Was ein Update mitbringt ----------------------------------------------------------------------


def test_the_template_of_0_6_1_starts_like_an_empty_environment(installed, launch):
    """Die Vorlage mit env_file: Leer heißt nicht gesetzt, sonst verweigerte jede leere Zeile eines Namens der
    Abbruch-Liste den Start."""
    env = template()
    assert len(env) == 17 and [value for value in env.values() if value] == ["1", "info", "Europe/Berlin"]
    assert set(env) <= {row.name for row in TABLE}
    plain = launch([])
    started = launch([], env)
    assert (started.code, started.lines) == (0, ())
    assert started.settings == plain.settings


@pytest.mark.parametrize(
    "env",
    [
        pytest.param({"PYTHON_VERSION": "3.12.12", "LANG": "C.UTF-8"}, id="a-nichts-klebt"),
        pytest.param({"STOWLY_IMAGE_TAG": "0.4.0"}, id="b-ein-rest"),
        pytest.param(OLD_IMAGE, id="c-alles-klebt"),
    ],
)
def test_after_an_update_the_image_starts_like_a_fresh_one(env, installed, launch):
    """Die drei Fälle aus Abschnitt 3 des Plans, mit dem Befehl des Images (``python -m stowly`` ohne Argument,
    im Fall c auch der alte Befehl). Die alte Probe fragt 127.0.0.1:8010; dort antwortet Stowly, denn es lauscht
    an allen Adressen."""
    plain = launch([])
    assert (plain.code, plain.lines) == (0, ())
    started = launch([], env)
    assert started.code == 0
    assert started.settings == plain.settings
    assert (started.settings.host, started.settings.port, started.settings.https_port) == (
        "0.0.0.0",
        8010,
        8443,
    )
    rest = sorted(name for name in env if name.startswith("STOWLY_"))
    if rest:
        assert len(started.lines) == 1 and named(started.lines[0], NO_EFFECT) == rest
    else:
        assert started.lines == ()


# --- Eine Stelle sieht die Umgebung an -------------------------------------------------------------


class Watched(Mapping[str, str]):
    """Eine Umgebung, die mitschreibt, nach welchen Namen gefragt wird und ob jemand sie aufzählt."""

    def __init__(self, values: Mapping[str, str]) -> None:
        self.values = dict(values)
        self.asked: set[str] = set()
        self.listed = False

    def __getitem__(self, name: str) -> str:
        self.asked.add(name)
        return self.values[name]

    def __iter__(self) -> Iterator[str]:
        self.listed = True
        return iter(self.values)

    def __len__(self) -> int:
        self.listed = True
        return len(self.values)


def test_from_env_reads_exactly_the_names_in_environment(real):
    empty = Watched({})
    Settings.from_env(empty)
    full = Watched({row.name: real(row.own) for row in (*TABLE, *TYPOS)})
    Settings.from_env(
        full,
        dev=True,
        host="0.0.0.0",
        port=9000,
        https_port=9443,
        data_dir=Path("daten"),
        web_dir=Path("web"),
        off_url="http://127.0.0.1:9",
        anthropic_base_url="http://127.0.0.1:4010",
        recall_url="http://127.0.0.1:4020",
    )
    for watched in (empty, full):
        assert watched.asked == set(config.ENVIRONMENT)
        assert watched.listed is False


ENVIRONMENT_ACCESS = frozenset({"environ", "environb", "getenv", "getenvb", "putenv", "unsetenv"})


def _touches_environment(node: ast.AST) -> bool:
    if isinstance(node, ast.Attribute):
        return node.attr in ENVIRONMENT_ACCESS
    if isinstance(node, ast.Name):
        return node.id in ENVIRONMENT_ACCESS
    if isinstance(node, ast.ImportFrom):
        return node.module == "os" and any(alias.name in ENVIRONMENT_ACCESS for alias in node.names)
    return False


def _readers(path: Path) -> set[str]:
    """Die Funktionen in ``path``, die die Umgebung ansehen; ``<Modul>`` für Zugriffe außerhalb einer Funktion."""
    found: set[str] = set()

    def visit(node: ast.AST, owner: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                visit(child, child.name)
                continue
            if _touches_environment(child):
                found.add(owner)
            visit(child, owner)

    visit(ast.parse(path.read_text(encoding="utf-8")), "<Modul>")
    return found


def test_only_config_looks_at_the_environment():
    """Im ganzen Paket, samt Updater und Probe: ``from_env`` für die Namen in ``ENVIRONMENT``, ``leftovers``
    für alle übrigen mit ``STOWLY_``."""
    package = Path(stowly.__file__).parent
    readers = {
        path.relative_to(package).as_posix(): found
        for path in sorted(package.rglob("*.py"))
        if (found := _readers(path))
    }
    assert readers == {"config.py": {"from_env", "leftovers"}}


# --- Nie ein Wert, alles auf einmal ----------------------------------------------------------------


def _subject(line: str) -> str:
    """Wovon eine Zeile ``Konfigurationsfehler: NAME …`` handelt."""
    assert line.startswith(CONFIG_ERROR), line
    return line[len(CONFIG_ERROR) :].split(" ", 1)[0].removesuffix(":")


def test_every_finding_at_once_and_never_a_value(installed, launch):
    refused = {name: f"{MARK}-{name}" for name in config.REFUSED}
    obsolete = {name: f"{MARK}-{name}" for name in config.OBSOLETE}
    typos = {row.name: f"{MARK}-{row.name}" for row in TYPOS}
    started = launch([], {**refused, **obsolete, **typos, "STOWLY_TIMEZONE": f"{MARK}/Zone"})
    assert (started.code, started.settings) == (CONFIG_FAILURE, None)
    # Erst, was nur genannt wird, dann jeder Fund der Abbruch-Liste und zuletzt der ungültige Wert.
    first, second, *errors = started.lines
    assert named(first, NO_EFFECT) == sorted(config.OBSOLETE)
    assert named(second, UNKNOWN) == sorted(typos)
    assert [_subject(line) for line in errors] == [*sorted(config.REFUSED), "STOWLY_TIMEZONE"]
    assert MARK not in "\n".join(started.lines)


@pytest.mark.parametrize("name", config.ENVIRONMENT)
def test_a_value_that_does_not_fit_is_named_but_never_quoted(name, installed, launch):
    value = f"{MARK}-{'x' * 32} ä {MARK}"
    started = launch([], {name: value}, quick=True)
    assert MARK not in "\n".join(started.lines) and "x" * 32 not in "\n".join(started.lines)
    assert (started.code, len(started.lines)) == (CONFIG_FAILURE, 1)
    assert started.lines[0].startswith(f"{CONFIG_ERROR}{name}: ")


def test_a_message_names_only_what_stowly_reads_from_a_name():
    """Jeder Fund bleibt eine Zeile, was auch immer als Name gesetzt ist; der Rand eines Werts zählt nicht."""
    found = config.leftovers(
        {
            "STOWLY_PORT": " 8010 ",
            "STOWLY_ÄRGER": "1",
            f"STOWLY_ZEILE\n{CONFIG_ERROR}X": "1",
            "STOWLY_TIMEZONE": "Mars/Olympus",  # liest der Server selbst und prüft ihn dort
            "stowly_port": "9000",
            "PATH": "/usr/bin",
        }
    )
    assert found == config.Leftovers(
        refused=(),
        obsolete=("STOWLY_PORT",),
        unknown=("STOWLY_ZEILE?Konfigurationsfehler??X", "STOWLY_?RGER"),
    )
    assert all("\n" not in line for line in found.notes) and found.errors == ()
