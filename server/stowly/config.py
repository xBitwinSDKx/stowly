"""Einstellungen des Servers: Der Ort steht im Code, dazu kommen wenige Umgebungsvariablen.

* **Der Ort** (Adresse, Ports, Ordner) steht fest im Code: ``INSTALLED`` für das Image, im Quell-Checkout
  das Repository (``_place``). Eine Umgebungsvariable dafür gibt es nicht. Nach außen bildet Docker den Ort
  ab (Port-Zuordnung, eingebundene Ordner); Entwicklung und Tests verlegen ihn mit den Argumenten von
  ``python -m stowly``.
* **Die Umgebung:** Der Server liest genau die Namen in ``ENVIRONMENT`` und prüft jeden Wert beim Start. Ein
  Fehler ist ein ``ValueError`` mit einer deutschen Meldung, die die Variable nennt und nie ihren Wert;
  ``python -m stowly`` endet dann mit Exit-Code 2. Leere Werte gelten als nicht gesetzt, Leerraum am Rand
  fällt weg.
* **Jeder andere Name mit ``STOWLY_``:** Den sieht nur ``leftovers`` an. Was in ``REFUSED`` steht, beendet
  den Start ebenfalls mit Exit-Code 2, denn sonst fiele still etwas aus; alles Übrige wird nur genannt.
"""

import functools
import os
import re
import ssl
import zoneinfo
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from stowly.contract.limits import LIMITS

# server/stowly/config.py -> Wurzel des Repositorys (nur in einem Quell-Checkout sinnvoll)
_REPO_ROOT = Path(__file__).resolve().parents[2]

DEV_PASSWORD = "stowly"
# Das Repository der Releases auf GitHub: Dort fragt Stowly nach neuen Versionen, sobald der Schalter „Nach
# neuen Versionen suchen“ in der App an ist (docs/integrationen.md, Abschnitt 10).
UPDATE_REPO = "xBitwinSDKx/stowly"
# Open Food Facts. Nur ein Test im Entwicklungsmodus nennt einen Ersatz auf diesem Rechner (``--off-url``).
OFF_URL = "https://world.openfoodfacts.org"
# Das Portal der Lebensmittelwarnungen (stowly/recalls.py). Ein Test im Entwicklungsmodus nennt einen Ersatz
# auf diesem Rechner (``--recall-url``); ohne ihn prüft Stowly dort keine Rückrufe.
RECALL_URL = "https://www.lebensmittelwarnung.de"
# Obergrenze für den Rumpf einer Anfrage. 500 Befehle eines Sync bleiben weit darunter.
MAX_REQUEST_BYTES = 4 * 1024 * 1024

_TRUE = {"1", "true", "yes", "on", "ja"}
_FALSE = {"0", "false", "no", "off", "nein", ""}
# Die Stufen, die uvicorn kennt.
LOG_LEVELS = ("critical", "error", "warning", "info", "debug", "trace")

# Content-Security-Policy der ausgelieferten Web-App (STOWLY_CSP: leer = diese Vorgabe, "off" = keine).
# Vorsichtig gewählt, sie darf nichts brechen:
# - script-src: nur eigene Dateien (es gibt kein Inline-Skript), dazu WebAssembly für die
#   Barcode-Erkennung ('wasm-unsafe-eval'; ältere Safari vor 16 kennen das nicht und verweigern
#   dann das WebAssembly, siehe docs/betrieb.md).
# - style-src 'unsafe-inline': Die App setzt Stil-Attribute.
# - img-src: Bilder aus /api/images, dazu blob: (Etikett-Vorschau) und data:.
# - connect-src http: https:: Der Direktdruck spricht frei eingetragene Adressen im Heimnetz an.
# - worker-src: der Erkennungs-Worker und der Service Worker aus eigener Datei.
DEFAULT_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'wasm-unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' blob: data:; "
    "font-src 'self' data:; "
    "connect-src 'self' http: https:; "
    "media-src 'self' blob: data:; "
    "worker-src 'self' blob:; "
    "manifest-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


DEFAULT_TIMEZONE = "Europe/Berlin"
# Die To-do-Liste in Home Assistant (docs/integrationen.md, 5.1).
HA_TODO_ENTITY = re.compile(r"^todo\.[a-z0-9_]+$")
# Kürzer darf der Token des Sensors nicht sein (docs/integrationen.md, 7).
HA_SUMMARY_TOKEN_MIN = 32
# Absender für Push (VAPID ``sub``): mailto mit einer Adresse ohne Leerraum und Klammern.
_MAILTO = re.compile(r"^mailto:[^\s@<>()\[\],;:\"]+@[^\s@<>()\[\],;:\"]+\.[^\s@<>()\[\],;:\"]+$")
# Ein Hostname aus Buchstaben, Ziffern, Bindestrich und Punkt (auch eine IPv4-Adresse).
_HOSTNAME = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$")
# KI-Vorschläge (docs/plan-0.6.md, 2): So beginnt ein API-Schlüssel von Anthropic, so ein Admin-Schlüssel.
ANTHROPIC_KEY_PREFIX = "sk-ant-"
ANTHROPIC_ADMIN_PREFIX = "sk-ant-admin"
ANTHROPIC_KEY_SHAPE = (
    f"Ein API-Schlüssel von Anthropic beginnt mit {ANTHROPIC_KEY_PREFIX}, hat höchstens {LIMITS['ai_key']} "
    "Zeichen und besteht nur aus druckbaren ASCII-Zeichen ohne Leerraum (so, wie die Console ihn anzeigt)."
)
ANTHROPIC_KEY_ADMIN = (
    "Das ist ein Admin-Schlüssel (sk-ant-admin…); der gehört nicht auf den Server. Für die Vorschläge "
    "genügt ein gewöhnlicher API-Schlüssel aus der Console, am besten ein eigener mit Ausgabenlimit."
)
# Nur mit --dev: ein nachgebildeter Dienst der Tests auf diesem Rechner, nie ein anderer Rechner.
_LOCAL_URL = re.compile(r"http://127\.0\.0\.1:([0-9]{1,5})/?")


# --- Die Umgebung ----------------------------------------------------------------------------------

# Was der Server aus der Umgebung liest. Ein Test hält fest, dass ``Settings.from_env`` genau diese Namen liest.
ENVIRONMENT = (
    "STOWLY_TIMEZONE",
    "STOWLY_OFF_ENABLED",
    "STOWLY_LOG_LEVEL",
    "STOWLY_CSP",
    "STOWLY_HA_CA",
)

# So beginnen die Zeilen, die ``python -m stowly`` beim Start zur Umgebung auf die Standardfehlerausgabe
# schreibt. Der Image-Test und die Anleitung suchen danach.
CONFIG_ERROR = "Konfigurationsfehler: "
NO_EFFECT = "Ohne Wirkung, nichts zu tun: "
UNKNOWN = "Unbekannt, ohne Wirkung: "


@dataclass(frozen=True)
class Refusal:
    """Ein Name der Abbruch-Liste: der Satz mit der Abhilfe und, wo es einen gibt, der harmlose Wert."""

    # Was zu tun ist, für jemanden, der vor den Einstellungen seines Containers sitzt. Nennt nie einen Wert
    # aus der Umgebung.
    remedy: str
    # Der Wert, den ein Image bis 0.6.1 selbst setzte oder die Vorlage dazu nannte. Mit ihm ändert die
    # Variable nichts am festen Ort und wird nur genannt.
    harmless: str | None = None


# Adresse, Token und To-do-Liste von Home Assistant gehören zusammen und haben deshalb eine Abhilfe.
_HA_IN_APP = Refusal(
    "Die Zeile löschen und die Verbindung zu Home Assistant (Adresse, Token und To-do-Liste) in der App "
    "eintragen, in den Einstellungen unter „Home Assistant und Bring!“; bis dahin ruht der Abgleich der "
    "Einkaufsliste."
)

# Die Abbruch-Liste: Namen, die Stowly bis 0.6.1 aus der Umgebung las und die es nicht mehr gibt. Steht einer
# davon noch am Container, liefe Stowly sonst still anders als eingestellt (anderer Port, leerer Datenordner,
# kein Entwicklungsmodus). Übergangscode: Die Liste kann als Ganzes entfallen, sobald niemand mehr von einer
# Version mit diesen Variablen kommt.
REFUSED = {
    "STOWLY_HOST": Refusal(
        "Die Zeile löschen; soll Stowly nur an einer Adresse des Rechners erreichbar sein, regelt das die "
        "Port-Zuordnung von Docker, etwa 127.0.0.1:8010:8010.",
        harmless="0.0.0.0",
    ),
    "STOWLY_PORT": Refusal(
        "Die Zeile löschen; im Container lauscht Stowly fest auf Port 8010, einen anderen Port nach außen "
        "gibt die Port-Zuordnung von Docker, etwa 9000:8010.",
        harmless="8010",
    ),
    "STOWLY_HTTPS_PORT": Refusal(
        "Die Zeile löschen; im Container lauscht Stowly für HTTPS fest auf Port 8443, einen anderen Port "
        "nach außen gibt die Port-Zuordnung von Docker, etwa 9443:8443.",
        harmless="8443",
    ),
    "STOWLY_DATA_DIR": Refusal(
        "Die Zeile löschen und den Ordner mit den Daten im Container als /data einbinden; sonst begänne "
        "Stowly mit einem leeren Datenbestand.",
        harmless="/data",
    ),
    "STOWLY_WEB_DIR": Refusal(
        "Die Zeile löschen; die Web-App liegt im Image fest unter /app/web.",
        harmless="/app/web",
    ),
    "STOWLY_PI_BUNDLE": Refusal(
        "Die Zeile löschen; das Paket für den Raspberry Pi liegt im Image fest unter /app/pi-bundle.tar.gz.",
        harmless="/app/pi-bundle.tar.gz",
    ),
    "STOWLY_BACKUP_DIR": Refusal(
        "Die Zeile löschen und den Ordner für die Sicherungen im Container als /backups einbinden; sonst "
        "lägen die Sicherungen im Datenordner unter /data/backups.",
        harmless="/backups",
    ),
    "STOWLY_DEV": Refusal(
        "Die Zeile löschen; den Entwicklungsmodus mit dem festen Passwort schaltet nur noch das Argument "
        "--dev ein, und er ist nichts für den Betrieb."
    ),
    "STOWLY_OFF_URL": Refusal(
        f"Die Zeile löschen; Stowly fragt immer {OFF_URL}, nur Tests nennen mit dem Argument --off-url "
        "einen Ersatz."
    ),
    "STOWLY_ANTHROPIC_BASE_URL": Refusal(
        "Die Zeile löschen; Stowly spricht immer mit https://api.anthropic.com, nur Tests nennen mit dem "
        "Argument --anthropic-url einen Ersatz."
    ),
    # Was es nur noch in der App gibt. Kein harmloser Wert: Jeder eigene Wert fiele sonst still aus.
    "STOWLY_PASSWORD": Refusal(
        "Die Zeile löschen; das Passwort gilt weiter, wenn Stowly 0.3.0 oder neuer einmal damit lief, und "
        "ein vergessenes setzt python -m stowly --set-password im Terminal des Containers neu."
    ),
    "STOWLY_PUSH_CONTACT": Refusal(
        "Die Zeile löschen und den Kontakt für Push in der App eintragen, in den Einstellungen unter "
        "„Einrichtung und Zugang“; bis dahin kommen keine Benachrichtigungen."
    ),
    "STOWLY_BACKUP_RECIPIENTS": Refusal(
        "Die Zeile löschen und die öffentlichen Schlüssel in der App eintragen, in den Einstellungen unter "
        "„Sicherung“; bis dahin ruht die automatische Sicherung."
    ),
    "STOWLY_HA_URL": _HA_IN_APP,
    "STOWLY_HA_TOKEN": _HA_IN_APP,
    "STOWLY_HA_TODO_ENTITY": _HA_IN_APP,
    "STOWLY_HA_SUMMARY_TOKEN": Refusal(
        "Die Zeile löschen und in der App einen neuen Token erzeugen, in den Einstellungen unter „Home "
        "Assistant und Bring!“ mit „Sensor-Token erzeugen“; er gehört in die secrets.yaml von Home Assistant, "
        "danach Home Assistant neu starten. Bis dahin antwortet der Sensor nicht."
    ),
    "STOWLY_ANTHROPIC_API_KEY": Refusal(
        "Die Zeile löschen und den API-Schlüssel von Anthropic in der App eintragen, in den Einstellungen "
        "unter „KI-Vorschläge“; bis dahin gibt es keine Vorschläge von Claude."
    ),
    "STOWLY_UPDATE_REPO": Refusal(
        "Die Zeile löschen und in der App den Schalter „Nach neuen Versionen suchen“ einschalten, in den "
        "Einstellungen unter „Aktualisierung“; bis dahin fragt Stowly nicht nach neuen Versionen."
    ),
}

# Früher gültige Namen, die mit jedem Wert ohne Wirkung sind: was ein Image bis 0.6.1 selbst setzte, der
# Kontakt für Open Food Facts, die Namen der früheren Compose-Vorlage, falls sie im Container ankommen,
# und die Uhrzeit der Sicherung (in der App, sonst 03:30; gesichert wird weiter).
OBSOLETE = frozenset(
    {
        "STOWLY_IMAGE_REF",
        "STOWLY_IMAGE_TAG",
        "STOWLY_UPDATE_REPO_DEFAULT",
        "STOWLY_OFF_CONTACT",
        "STOWLY_IMAGE",
        "STOWLY_VERSION",
        "STOWLY_PUBLISH",
        "STOWLY_VOLUME",
        "STOWLY_USB_GID",
        "STOWLY_BACKUP_TIME",
    }
)


@dataclass(frozen=True)
class Leftovers:
    """Was in der Umgebung mit ``STOWLY_`` beginnt, ohne dass der Server es liest (``leftovers``)."""

    # Je Fund der Abbruch-Liste ein Satz: der Name und die Abhilfe.
    refused: tuple[str, ...] = ()
    # Früher gültige Namen ohne Wirkung, sortiert: Reste eines älteren Images oder einer alten Vorlage.
    obsolete: tuple[str, ...] = ()
    # Alle übrigen Namen, sortiert, auch Tippfehler.
    unknown: tuple[str, ...] = ()

    @property
    def errors(self) -> tuple[str, ...]:
        """Die Zeilen, nach denen der Start endet: je Fund eine."""
        return tuple(CONFIG_ERROR + finding for finding in self.refused)

    @property
    def notes(self) -> tuple[str, ...]:
        """Die Zeilen, die der Start nur nennt; Stowly läuft."""
        lines = []
        if self.obsolete:
            lines.append(
                f"{NO_EFFECT}{', '.join(self.obsolete)} (Reste einer älteren Version von Stowly; die Zeilen "
                "dürfen bleiben)"
            )
        if self.unknown:
            lines.append(
                f"{UNKNOWN}{', '.join(self.unknown)} (diese Namen kennt Stowly nicht; vielleicht ein "
                "Tippfehler)"
            )
        return tuple(lines)


def _shown(name: str) -> str:
    """Ein Name aus der Umgebung für eine Meldung: Was kein Buchstabe, keine Ziffer und kein Unterstrich ist,
    wird zu ``?``. So bleibt jede Meldung eine Zeile, was auch immer jemand als Namen gesetzt hat."""
    return "".join(char if char.isascii() and (char.isalnum() or char == "_") else "?" for char in name)


def leftovers(env: Mapping[str, str] | None = None) -> Leftovers:
    """Sieht alle Namen mit ``STOWLY_`` an, die der Server nicht liest (ohne ``env`` die Umgebung des
    Prozesses). Die einzige Stelle dafür.

    * In ``REFUSED``: ein Fund, außer der Wert ist der harmlose alte; dann gilt der Name als früher gültig.
    * In ``OBSOLETE``: früher gültig, ohne Wirkung.
    * Sonst: unbekannt, etwa ein Tippfehler wie ``STOWLY_OFF_ENABLD``.

    Ein leerer Wert heißt nicht gesetzt, wie bei den Namen, die der Server liest. Ein Wert steht nie im Ergebnis.
    """
    env = os.environ if env is None else env
    refused: list[str] = []
    obsolete: list[str] = []
    unknown: list[str] = []
    for name in sorted(env):
        if not name.startswith("STOWLY_") or name in ENVIRONMENT:
            continue
        value = env[name].strip()
        if not value:
            continue
        refusal = REFUSED.get(name)
        if refusal is None:
            (obsolete if name in OBSOLETE else unknown).append(_shown(name))
        elif value == refusal.harmless:
            obsolete.append(name)
        else:
            refused.append(f"{name} gibt es nicht mehr. {refusal.remedy}")
    return Leftovers(tuple(refused), tuple(obsolete), tuple(unknown))


# --- Der Ort ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    """Wo Stowly lauscht und seine Dateien findet."""

    host: str
    port: int
    https_port: int | None  # None = kein HTTPS-Listener
    data_dir: Path
    web_dir: Path
    pi_bundle: Path | None  # None = der Server baut das Paket selbst (stowly/pi_bundle.py)


# Das Image: an allen Adressen des Containers, HTTP und HTTPS, die Daten im Volume, Web-App und Paket für den
# Pi aus dem Bau. Die Probe des Images (stowly/healthcheck.py) fragt fest Port 8010.
INSTALLED = Place(
    host="0.0.0.0",
    port=8010,
    https_port=8443,
    data_dir=Path("/data"),
    web_dir=Path("/app/web"),
    pi_bundle=Path("/app/pi-bundle.tar.gz"),
)


def _in_source_checkout() -> bool:
    """Wahr, wenn das Paket aus dem Repository läuft (pip install -e), nicht aus site-packages."""
    return (_REPO_ROOT / "server" / "pyproject.toml").is_file() and (_REPO_ROOT / "web").is_dir()


def _place() -> Place:
    """Der Ort dieses Servers: installiert der des Images, im Quell-Checkout das Repository.

    Im Quell-Checkout nur für diesen Rechner erreichbar und ohne HTTPS; nichts hängt vom Arbeitsverzeichnis
    ab, denn die Vorschau startet den Server von außerhalb.
    """
    if not _in_source_checkout():
        return INSTALLED
    return Place(
        host="127.0.0.1",
        port=INSTALLED.port,
        https_port=None,
        data_dir=_REPO_ROOT / "data",
        web_dir=_REPO_ROOT / "web" / "dist",
        pi_bundle=None,
    )


# --- Lesen und prüfen ------------------------------------------------------------------------------


def _text(env: Mapping[str, str], name: str) -> str | None:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return None
    return raw.strip()


def _off_enabled(env: Mapping[str, str]) -> bool:
    """``STOWLY_OFF_ENABLED``: ohne die Variable an. Nur hier heißt auch ein leerer Wert etwas, nämlich aus."""
    raw = env.get("STOWLY_OFF_ENABLED")
    if raw is None:
        return True
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ValueError(
        "STOWLY_OFF_ENABLED: Der Wert ist kein Wahrheitswert (erwartet 1/0, true/false, ja/nein)."
    )


def _port(argument: str, value: int) -> int:
    if not 1 <= value <= 65535:
        raise ValueError(f"{argument}: Erwartet ist ein Port von 1 bis 65535.")
    return value


def _local_url(argument: str, raw: str | None, dev: bool, real: str) -> str | None:
    """``--off-url``, ``--anthropic-url`` und ``--recall-url``: nur im Entwicklungsmodus und nur
    ``http://127.0.0.1:<port>``, für die nachgebildeten Dienste der Tests. Im Betrieb spricht Stowly nur mit dem
    echten Dienst ``real``."""
    if raw is None:
        return None
    if not dev:
        raise ValueError(
            f"{argument}: nur zusammen mit --dev erlaubt; im Betrieb spricht Stowly immer mit {real}."
        )
    match = _LOCAL_URL.fullmatch(raw.strip())
    if match is None or not 1 <= int(match.group(1)) <= 65535:
        raise ValueError(
            f"{argument}: Erwartet ist http://127.0.0.1:<port> (ein nachgebildeter Dienst der Tests)."
        )
    return f"http://127.0.0.1:{int(match.group(1))}"


def _recall_url(raw: str | None, dev: bool, enabled: bool) -> str | None:
    """Woher die Rückrufe kommen: im Betrieb vom Portal, im Entwicklungsmodus nur vom Ersatz
    (``--recall-url``), damit weder ein Test noch die Arbeit am Code je das Portal abruft. ``None`` = Der Server
    prüft keine Rückrufe, ebenso mit ``STOWLY_OFF_ENABLED=0`` (``enabled``)."""
    stand_in = _local_url("--recall-url", raw, dev, RECALL_URL)
    if not enabled:
        return None
    return stand_in if dev else RECALL_URL


@functools.cache
def _known_timezones() -> frozenset[str]:
    """Die Namen aller Zeitzonen, die ``zoneinfo`` kennt (mit dem Paket ``tzdata`` überall dieselben)."""
    return frozenset(zoneinfo.available_timezones())


def _timezone(env: Mapping[str, str]) -> str:
    """``STOWLY_TIMEZONE``: ein IANA-Name, genau so geschrieben, wie ihn die Zeitzonendaten kennen."""
    name = _text(env, "STOWLY_TIMEZONE") or DEFAULT_TIMEZONE
    problem = (
        "STOWLY_TIMEZONE: Der Wert ist keine bekannte Zeitzone (erwartet ein IANA-Name, genau so "
        f"geschrieben wie {DEFAULT_TIMEZONE})."
    )
    # Erst die Liste: Unter Windows fände zoneinfo sonst auch „europe/berlin", unter Linux nicht.
    if name not in _known_timezones():
        raise ValueError(problem)
    try:
        zoneinfo.ZoneInfo(name)
    except Exception as exc:  # unbekannt, kaputte Daten, ein Ordner statt einer Zone
        raise ValueError(problem) from exc
    return name


def _plain_ascii(text: str) -> bool:
    """Druckbares ASCII ohne Leerraum: Das gehört in Kopfzeilen und Adressen."""
    return text.isascii() and all(" " < char <= "~" for char in text)


def normalize_ha_url(raw: str) -> str | None:
    """Eine Adresse von Home Assistant: ``http(s)://Host[:Port]``, ohne Pfad, Abfrage und Zugangsdaten.

    Ein ``/`` am Ende ist erlaubt und fällt weg. Liefert ``scheme://netloc``; ``None``, wenn die Adresse
    nicht taugt. Die Adresse aus der App prüft ``haconfig.check_url`` damit und mit weiteren Regeln.
    """
    if not _plain_ascii(raw) or "?" in raw or "#" in raw or "@" in raw:
        return None
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return None
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.path not in ("", "/")
        or port == 0
    ):
        return None
    return f"{parts.scheme}://{parts.netloc}"


def _ha_ca(env: Mapping[str, str]) -> Path | None:
    """``STOWLY_HA_CA``: eine lesbare PEM-Datei mit der eigenen Zertifizierungsstelle."""
    raw = _text(env, "STOWLY_HA_CA")
    if raw is None:
        return None
    path = Path(raw)
    try:
        with path.open("rb") as handle:
            handle.read(1)
    except OSError:
        raise ValueError("STOWLY_HA_CA: Die Datei lässt sich nicht lesen.") from None
    try:
        # Was sich hier nicht laden lässt, taugt später auch nicht für die Verbindung zu HA.
        ssl.create_default_context(cafile=str(path))
    except (ssl.SSLError, OSError, ValueError):
        raise ValueError("STOWLY_HA_CA: Die Datei enthält kein Zertifikat im Format PEM.") from None
    return path


def anthropic_key_problem(key: str) -> str | None:
    """Die Form eines API-Schlüssels von Anthropic, schon am Rand gekürzt: ``None`` = in Ordnung, sonst der
    deutsche Satz dazu (nie mit dem Schlüssel).

    Für den Schlüssel aus der App (``aiconfig.py``): druckbares ASCII ohne Leerraum (er kommt so unversehrt in
    die Kopfzeile ``Authorization``), Anfang ``sk-ant-``, höchstens ``LIMITS["ai_key"]`` Zeichen und kein
    Admin-Schlüssel.
    """
    if (
        not key
        or len(key) > LIMITS["ai_key"]
        or not _plain_ascii(key)
        or not key.startswith(ANTHROPIC_KEY_PREFIX)
    ):
        return ANTHROPIC_KEY_SHAPE
    if key.startswith(ANTHROPIC_ADMIN_PREFIX):
        return ANTHROPIC_KEY_ADMIN
    return None


def push_contact_valid(contact: str) -> bool:
    """Ein Kontakt für die Push-Dienste (VAPID ``sub``) aus der App (docs/integrationen.md, Abschnitt 12):
    ``mailto:`` mit einer Adresse samt Domäne oder ``https://`` mit Host, das Schema klein geschrieben, ohne
    Benutzerangabe. Apple lehnt Nachrichten ohne gültigen Absender ab.
    """
    if not _plain_ascii(contact):
        return False
    if contact.startswith("mailto:"):
        return _MAILTO.fullmatch(contact) is not None
    try:
        parts = urlsplit(contact)
        parts.port  # noqa: B018 - prüft den Port
    except ValueError:
        return False
    return (
        contact.startswith("https://")
        and bool(parts.hostname)
        and _HOSTNAME.fullmatch(parts.hostname or "") is not None
        and parts.username is None
        and parts.password is None
    )


def _csp(env: Mapping[str, str]) -> str | None:
    """``STOWLY_CSP``: nicht gesetzt oder leer = Vorgabe, ``off`` = kein Kopf, sonst der Wert selbst."""
    raw = _text(env, "STOWLY_CSP")
    if raw is None:
        return DEFAULT_CSP
    if raw.lower() == "off":
        return None
    # Zeilenumbrüche und Tabulatoren werden zu Leerzeichen: Eine Kopfzeile ist eine Zeile.
    value = " ".join(raw.split())
    if not value.isascii() or not value.isprintable():
        raise ValueError("STOWLY_CSP: Erlaubt sind nur druckbare ASCII-Zeichen.")
    return value


@dataclass(frozen=True)
class Settings:
    """Alle Einstellungen des Servers. Unveränderlich, einmal beim Start gelesen."""

    host: str
    port: int
    data_dir: Path
    web_dir: Path  # die gebaute Web-App
    # Entwicklungsmodus (--dev): API-Dokumentation, beim ersten Start das Passwort DEV_PASSWORD (app.py).
    dev: bool
    off_enabled: bool  # Open Food Facts abfragen; aus prüft der Server auch keine Rückrufe
    off_url: str
    log_level: str
    # Content-Security-Policy der Web-App; None = keine (STOWLY_CSP=off).
    csp: str | None = DEFAULT_CSP
    # Zeitzone für „heute" und alle Uhrzeiten (docs/integrationen.md, Abschnitt 2).
    timezone: str = DEFAULT_TIMEZONE
    # Die eigene Zertifizierungsstelle für Home Assistant (Abschnitt 5); None = nur die des Systems.
    ha_ca: Path | None = None
    # HTTPS durch Stowly selbst (Abschnitt 11): Port des Listeners im Container; None = kein HTTPS.
    https_port: int | None = None
    # Paket für den Pi (docs/sync-protokoll.md, 11.8): die Datei aus dem Bau des Images; None = der Server
    # baut es im Quell-Checkout selbst.
    pi_bundle: Path | None = None
    # Nur mit --dev: http://127.0.0.1:<port> der nachgebildeten Anthropic-API (e2e-Tests der App); None =
    # https://api.anthropic.com.
    anthropic_base_url: str | None = None
    # Das Portal für Rückrufe (RECALL_URL) oder mit --dev sein Ersatz; None = der Server prüft keine.
    recall_url: str | None = None

    @property
    def database_path(self) -> Path:
        return self.data_dir / "stowly.sqlite3"

    @property
    def update_dir(self) -> Path:
        """Austausch mit dem Updater auf dem Rechner (docs/integrationen.md, 10.3)."""
        return self.data_dir / "update"

    @property
    def tz(self) -> zoneinfo.ZoneInfo:
        """Die Zeitzone des Servers (``STOWLY_TIMEZONE``), beim Start geprüft."""
        return zoneinfo.ZoneInfo(self.timezone)

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        dev: bool = False,
        host: str | None = None,
        port: int | None = None,
        https_port: int | None = None,
        data_dir: Path | None = None,
        web_dir: Path | None = None,
        off_url: str | None = None,
        anthropic_base_url: str | None = None,
        recall_url: str | None = None,
    ) -> "Settings":
        """Die Einstellungen dieses Servers: der Ort aus dem Code, dazu die Namen aus ``ENVIRONMENT`` (ohne
        ``env`` aus der Umgebung des Prozesses).

        Die Schlüsselwörter sind die Argumente von ``python -m stowly``, mit denen Entwicklung und Tests
        den Ort verlegen; ohne sie gilt ``_place``. ``off_url``, ``anthropic_base_url`` und ``recall_url``
        gibt es nur zusammen mit ``dev``.
        """
        env = os.environ if env is None else env
        place = _place()
        http_port = place.port if port is None else _port("--port", port)
        tls_port = place.https_port if https_port is None else _port("--https-port", https_port)
        if tls_port == http_port:
            raise ValueError("--port und --https-port: HTTP und HTTPS brauchen verschiedene Ports.")

        log_level = (_text(env, "STOWLY_LOG_LEVEL") or "info").lower()
        if log_level not in LOG_LEVELS:
            raise ValueError(
                f"STOWLY_LOG_LEVEL: Der Wert ist keine Stufe (erwartet {', '.join(LOG_LEVELS)})."
            )
        off_enabled = _off_enabled(env)

        return cls(
            host=host or place.host,
            port=http_port,
            data_dir=place.data_dir if data_dir is None else data_dir,
            web_dir=place.web_dir if web_dir is None else web_dir,
            dev=dev,
            off_enabled=off_enabled,
            off_url=_local_url("--off-url", off_url, dev, OFF_URL) or OFF_URL,
            log_level=log_level,
            csp=_csp(env),
            timezone=_timezone(env),
            ha_ca=_ha_ca(env),
            https_port=tls_port,
            pi_bundle=place.pi_bundle,
            anthropic_base_url=_local_url(
                "--anthropic-url", anthropic_base_url, dev, "https://api.anthropic.com"
            ),
            recall_url=_recall_url(recall_url, dev, off_enabled),
        )

    @property
    def tls_dir(self) -> Path:
        """CA, Schlüssel und Zertifikat des HTTPS-Listeners (docs/integrationen.md, Abschnitt 11)."""
        return self.data_dir / "tls"

    @property
    def secrets_dir(self) -> Path:
        """Tokens und Schlüssel aus der App (Home Assistant, Sensor, Anthropic), außerhalb der Datenbank und
        jeder Sicherung (``secretstore.py``)."""
        return self.data_dir / "secrets"

    @property
    def recalls_dir(self) -> Path:
        """Die zuletzt geladene Liste des Portals für Rückrufe, ebenso in keiner Sicherung (``recalls.py``)."""
        return self.data_dir / "recalls"
