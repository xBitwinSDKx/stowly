"""Den Raspberry Pi mit Stowly koppeln (docs/sync-protokoll.md, 11.8; pi/README.md).

    python -m stowly_print pair --start --server http://192.168.1.10:8010 --code ABCD-EFGH
    python -m stowly_print pair --server http://192.168.1.10:8010 --code ABCD-EFGH
    python -m stowly_print selftest [--no-test-print]

``pi/install.sh --pair`` ruft alle drei auf: ``pair --start`` gleich nach dem Laden des Pakets, noch mit
dem python3 des Systems, ``pair`` nach der Installation und ``selftest`` nach dem Neustart des Dienstes.

``pair``

1. prüft ``--model`` und ``--address``, liest die bisherige Konfiguration und erkennt den Brother-Drucker
   am USB (sysfs, Hersteller 04f9), zuerst den, den die Adresse ihres ersten Brothers am USB anspricht
   (``choose_printer``),
2. nimmt das vorhandene Token oder erzeugt eines, ermittelt Hostname und Adressen im Heimnetz,
3. erzeugt Schlüssel (P-256) und Zertifikatsantrag mit openssl in einem eigenen Ordner; der Schlüssel
   verlässt den Pi nie,
4. schickt Antrag, Token und Adressen an Stowly (``POST /api/pi/pair``) und bekommt Zertifikat, CA,
   erlaubte Ursprünge und den Drucker in Stowly. Solange die Anfrage läuft, ruht der Druckdienst, und der
   Pi beantwortet auf Port 8080 die Rückprüfung (``proof_responder``): Sieht Stowly ihn nicht unter
   seiner ersten gemeldeten Adresse, etwa hinter Docker auf DSM, fragt es ihn dort nach dem Nachweis
   für genau diesen Antrag,
5. schreibt erst danach: die alten Dateien als ``.bak``, Schlüssel und Zertifikate, die Konfiguration
   (``config.dump_config``, vorher gegen das Lesen geprüft) und ``pairing.json`` ohne Token.

Seit 0.8.0 (docs/plan-0.8.md, Teil 1) ersetzt neu koppeln nie still ein Zertifikat, das nicht von Stowly
stammt. Zeigt ``[https]`` auf Dateien außerhalb von ``tls/``, bleiben sie (``build_config``). Nutzt es ein
fremdes in ``tls/``, hält ``pair`` an, bevor es den Code einlöst (``foreign_certificate``). Der Befehl ``cert``
zeigt das geltende Zertifikat, spielt ein eigenes ein (``use_own_certificate``) oder stellt zurück auf das von
Stowly (``use_stowly_certificate``). Bei eingeschaltetem Schreibschutz ändern ``pair`` und ``cert`` nichts.

    python -m stowly_print cert [--own ZERTIFIKAT SCHLÜSSEL [--check | --no-restart] | --stowly]

``pi/install.sh --cert`` nutzt dieselben Prüfungen (``check_own_certificate``) vor der Installation und legt die
Dateien danach mit ``use_own_certificate`` nach ``eigen/``.

Nur Standardbibliothek und die Kommandozeile von openssl: Auf einem frischen Pi läuft ``pair --start``,
bevor irgendein Paket installiert ist. Der Server liest Codes mit ``normalise_code`` von hier.
"""

import contextlib
import dataclasses
import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import secrets
import signal
import socket
import ssl
import stat
import subprocess
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from stowly_print import __version__
from stowly_print.certificate import (
    WARN_DAYS,
    CertificateFacts,
    Purpose,
    TlsProblem,
    check_pair,
    covers,
    file_sha256,
    first_certificate_der,
    from_last_pairing,
    hidden_from_service,
    path_text,
    read_facts,
    read_file,
    read_purpose,
    secure_urls,
)
from stowly_print.config import (
    DEFAULT_HOST,
    DEFAULT_HTTP_PORT,
    DEFAULT_HTTPS_PORT,
    LOG_LEVELS,
    ConfigurationError,
    Listener,
    ServiceConfig,
    dump_config,
    load_config,
    parse_config,
)
from stowly_print.drivers import PrinterConfig
from stowly_print.drivers.base import USB_ADDRESS, ConfigError, parse_address
from stowly_print.health import root_is_overlay
from stowly_print.model import ServiceError

# --- Orte auf dem Pi (pi/install.sh legt sie an) ------------------------------------------------

CONFIG_DIR = Path("/etc/stowly-print")
CONFIG = CONFIG_DIR / "stowly-print.toml"
TLS_DIR = CONFIG_DIR / "tls"
STATE = CONFIG_DIR / "pairing.json"
SYSFS_USB = Path("/sys/bus/usb/devices")
SERVICE_USER = "stowly-print"
# Seit 0.8.0: ein eigenes Zertifikat (cert --own). tls/ gehört allein dem Koppeln.
OWN_DIR = CONFIG_DIR / "eigen"
# So rufen die Meldungen das installierte Programm auf, wie pi/install.sh den Selbsttest.
PROGRAM = "/opt/stowly-print/venv/bin/python"
CERT_COMMAND = f"sudo {PROGRAM} -P -m stowly_print cert"
OVERLAY_SCRIPT = "/opt/stowly-print/pi/overlay.sh"
# Exit-Code von pair, wenn es anhält, ohne etwas zu ändern (fremdes Zertifikat, Schreibschutz); 1 ist ein Fehler.
STOPPED = 3

# --- Kopplungscode (Protokoll 11.8) ---------------------------------------------------------------

# Crockford-Base32: Ziffern und Großbuchstaben ohne I, L, O und U.
CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LENGTH = 8
# Großzügig gelesen: O gilt als 0, I und L als 1.
_CODE_READING = str.maketrans({"O": "0", "I": "1", "L": "1"})

# --- Was der Pi meldet ---------------------------------------------------------------------------

# Wie PI_HOSTNAME_PATTERN und PI_TOKEN_PATTERN im Vertrag des Servers (stowly/contract/api.py).
HOSTNAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
TOKEN = re.compile(r"[A-Za-z0-9_-]{16,200}")
# Die Adresse des Pi in seinem eigenen WLAN (pi/access-point.sh); sie steht immer im Zertifikat.
AP_ADDRESS = "10.71.83.1"
# Adressen im Heimnetz, wie sie die CA von Stowly beglaubigt (docs/integrationen.md, 11.3).
HOME_NETWORKS = tuple(
    ipaddress.IPv4Network(network)
    for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")
)
MAX_ADDRESSES = 8
# Die Adresse des Stowly-Servers aus dem Befehl: http(s)://Name oder IP[:Port].
SERVER = re.compile(r"(https?)://([A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(?::([0-9]{1,5}))?/?")

# --- Drucker am USB ------------------------------------------------------------------------------

BROTHER_VENDOR = "04f9"
# idProduct -> Modell, wie es die Brother-Bibliothek nennt. Geprüft gegen usb.ids, 20c0 (QL-600) auch
# gegen Brothers Raster-Referenz für QL-600/710W/720NW (Anhang A); am Gerät gesehen sind bisher nur
# 2028 (QL-570) und 209b (QL-800).
BROTHER_MODELS = {
    "2015": "QL-500",
    "2016": "QL-550",
    "2027": "QL-560",
    "2028": "QL-570",
    "2029": "QL-580N",
    "20c0": "QL-600",
    "201b": "QL-650TD",
    "2020": "QL-1050",
    "202a": "QL-1060N",
    "2042": "QL-700",
    "2043": "QL-710W",
    "2044": "QL-720NW",
    "209b": "QL-800",
    "209c": "QL-810W",
    "209d": "QL-820NWB",
    "20a7": "QL-1100",
    "20a8": "QL-1110NWB",
    "20ab": "QL-1115NWB",
}
# Produkt- und Seriennummer, wie sie in einer Adresse am USB stehen dürfen (wie in ``USB_ADDRESS``).
PRODUCT_NUMBER = re.compile(r"[0-9a-f]{4}")
SERIAL_NUMBER = re.compile(r"[A-Za-z0-9._-]{1,64}")
# Ein Brother als USB-Massenspeicher (Schnittstellenklasse 08) ist im Editor-Lite-Modus. Der Treiber sieht
# ihn dann nicht: Die Bibliothek listet nur Geräte mit der Klasse 07 (Drucker).
MASS_STORAGE_CLASS = "08"
EDITOR_LITE_HINT = (
    'Der Drucker steckt im Editor-Lite-Modus (grüne Lampe „Editor Lite"). Bitte die Taste halten, '
    "bis die Lampe aus ist; erst dann druckt er."
)
# Hängt an EDITOR_LITE_HINT, wenn ohne den Editor-Lite-Modus ein Rat zur Konfiguration käme (kein Eintrag am
# USB, eine Adresse, die ihn nicht anspricht, oder eine, die daneben einen Brother anspricht, den der Treiber
# sieht) oder wenn seine Nummer kein Modell nennt: Den Rat gibt das Koppeln erst danach, denn im
# Editor-Lite-Modus meldet er womöglich eine andere Produktnummer (beim QL-700 etwa 2049 statt 2042).
EDITOR_LITE_AGAIN_HINT = (
    "Danach den Pi noch einmal koppeln; erst dann prüft das Koppeln Modell und Adresse in {config}."
)

UNKNOWN_MODEL_HINT = (
    "Ein Brother mit unbekannter Produktnummer {product} hängt am USB; der Druckdienst nimmt ihn als {model}. "
    "Ist es ein anderes Modell: in {config} bei model das richtige eintragen, dann sudo systemctl restart stowly-print."
)
NO_PRINTER_HINT = (
    "Ohne Drucker am USB gilt das eingetragene Modell {model}. "
    "Ist der Drucker ein anderes Modell, ihn einschalten und den Pi neu koppeln, auch wenn er erst später kommt."
)
# Die Adresse in der Konfiguration legt ein anderes Modell oder Gerät fest (Produkt- oder Seriennummer). Das
# Koppeln schreibt sie nicht um: Bei zwei Brothern am Pi kann der eingetragene schlicht aus sein. {suggested}
# ist die Adresse, die den Brother am USB anspricht (``suggested_address``): usb://04f9, wenn nur er am USB
# hängt und kein weiterer Brother-Eintrag eine Adresse am USB hat, sonst mit seiner Produktnummer, bei
# Verwechslungsgefahr auch mit seiner Seriennummer.
ADDRESS_MISMATCH_HINT = (
    'Am USB hängt ein Brother {model} (Produktnummer {product}), doch in {config} steht address = "{address}": '
    'So findet der Druckdienst ihn nicht. Soll Stowly über ihn drucken: dort address = "{suggested}" und '
    'model = "{model}" eintragen, dann sudo systemctl restart stowly-print.'
)
ADDRESS_MISMATCH_UNKNOWN_HINT = (
    "Am USB hängt ein Brother mit unbekannter Produktnummer {product}, doch in {config} steht "
    'address = "{address}": So findet der Druckdienst ihn nicht. Soll Stowly über ihn drucken: dort '
    'address = "{suggested}" und bei model das richtige Modell eintragen, dann sudo systemctl restart stowly-print.'
)
# In der Konfiguration hat kein Brother eine lesbare Adresse am USB (nur Bild-Drucker, nur Brother im Netz,
# eine kaputte Adresse wie usb://04f9:20c): Den am USB nutzt der Druckdienst nicht. {suggested} wie oben. Ein
# Drucker braucht auch einen Namen, den noch keiner trägt ({name}, ``free_printer_name``); Stowly druckt ohne
# Angabe über den ersten.
NO_USB_ENTRY_HINT = (
    "Am USB hängt ein Brother {model} (Produktnummer {product}), doch in {config} hat kein Brother-Drucker eine "
    "gültige Adresse am USB; der Druckdienst nutzt ihn nicht. Soll Stowly über ihn drucken: dort einen Drucker "
    '([[printers]]) mit name = "{name}", driver = "brother_ql", model = "{model}" und address = "{suggested}" '
    "eintragen (als ersten, wenn er der Standarddrucker sein soll), dann sudo systemctl restart stowly-print."
)
NO_USB_ENTRY_UNKNOWN_HINT = (
    "Am USB hängt ein Brother mit unbekannter Produktnummer {product}, doch in {config} hat kein Brother-Drucker "
    "eine gültige Adresse am USB; der Druckdienst nutzt ihn nicht. Soll Stowly über ihn drucken: dort einen "
    'Drucker ([[printers]]) mit name = "{name}", driver = "brother_ql", address = "{suggested}" und dem richtigen '
    "Modell bei model eintragen (als ersten, wenn er der Standarddrucker sein soll), dann sudo systemctl restart "
    "stowly-print."
)
# Die Adresse spricht mehrere Brother am USB an, die der Treiber sieht (nicht im Editor-Lite-Modus): Er nimmt
# den ersten in der Reihenfolge von libusb, und die kennt das Koppeln nicht (sysfs ordnet anders). {choices}
# nennt jeden mit Modell und eigener Adresse (``address_choices``); der Hinweis kommt nur, wenn sich so
# wenigstens zwei unterscheiden lassen.
AMBIGUOUS_ADDRESS_HINT = (
    'In {config} steht address = "{address}"; das spricht mehrere Brother am USB an, und welchen der '
    "Druckdienst nimmt, hängt von der Reihenfolge am USB ab. Dort die Adresse des gewünschten eintragen "
    "({choices}) und bei model sein Modell, dann sudo systemctl restart stowly-print."
)
# --model ohne Wirkung: Die bisherige Konfiguration hat keinen Brother mit lesbarer Adresse am USB, und am USB
# hängt keiner. Hängt dort einer, sagt NO_USB_ENTRY_HINT, wie er hineinkommt.
MODEL_UNUSED_HINT = (
    "--model {model} gilt nur für einen Brother-Drucker mit gültiger Adresse am USB; "
    "in {config} hat keiner eine."
)

# Für eine neue Konfiguration (wie pi/install.sh ohne --pair).
DEFAULT_PRINTER_NAME = "keller"
DEFAULT_MODEL = "QL-800"
DEFAULT_ADDRESS = "usb://04f9"
DEFAULT_MEDIA = "62"
# Ein Modell von Hand (--model), wie es pi/install.sh annimmt.
MODEL_NAME = re.compile(r"[A-Za-z0-9-]{2,40}")
# Der Name, den der Rat für einen neuen Drucker am USB vorschlägt (``free_printer_name``).
USB_PRINTER_NAME = "usb"

# --- Anfragen ------------------------------------------------------------------------------------

TIMEOUT_S = 30.0
RETRY_AFTER_MAX_S = 120
REPLY_MAX_BYTES = 256 * 1024
NEW_CODE = (
    'In Stowly einen neuen Code erzeugen (Drucker → „Raspberry Pi koppeln") und den neuen Befehl ausführen.'
)
# Stowly nimmt <hostname>.local nur für Hostnamen ins Zertifikat, die mit "stowly" beginnen.
LOCAL_NAME_HINT = (
    'Der Name „{hostname}.local" steht nicht im Zertifikat; Stowly nimmt dafür nur Namen, die mit „stowly" '
    "beginnen. Die App erreicht den Pi über seine IP-Adresse. Wer den Namen will: sudo raspi-config → "
    "System Options → Hostname (etwa stowly-drucker), dann neu koppeln."
)
CONFIG_HEADER = (
    "Stowly-Druckdienst, geschrieben beim Koppeln mit Stowly (python -m stowly_print pair).",
    'Format: pi/README.md, „Konfiguration". Nach einer Änderung: sudo systemctl restart stowly-print',
)


class PairingError(Exception):
    """Das Koppeln geht nicht weiter. Die Nachricht ist deutscher Klartext für die Konsole."""


class PairingStopped(PairingError):
    """``pair`` hält an, bevor es etwas ändert, und der Code bleibt gültig (seit 0.8.0; Exit-Code ``STOPPED``).
    Die Nachricht sagt für sich allein, was zu tun ist."""


# --- Code ----------------------------------------------------------------------------------------


def normalise_code(text: str) -> str:
    """Die Normalform eines Kopplungscodes: 8 Zeichen Crockford-Base32, groß, ohne Trenner.

    Kleinschreibung, Bindestriche und Leerraum zählen nicht; O gilt als 0, I und L als 1.
    ``ValueError`` bei allem anderen.
    """
    plain = "".join(text.split()).replace("-", "").upper().translate(_CODE_READING)
    if len(plain) != CODE_LENGTH or any(char not in CODE_ALPHABET for char in plain):
        raise ValueError("Das ist kein Kopplungscode (8 Zeichen wie ABCD-EFGH).")
    return plain


def format_code(code: str) -> str:
    """Ein Code in Normalform zum Anzeigen: ``XXXX-XXXX``."""
    return f"{code[:4]}-{code[4:]}"


# --- Server --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Server:
    url: str  # http://192.168.1.10:8010, ohne / am Ende
    host: str  # Name oder IP, ohne eckige Klammern
    port: int


def parse_server(text: str) -> Server:
    """Die Adresse des Stowly-Servers aus dem Befehl; ``PairingError``, wenn sie keine ist."""
    match = SERVER.fullmatch(text.strip())
    port = int(match.group(3)) if match and match.group(3) else None
    if match is None or (port is not None and not 1 <= port <= 65535):
        raise PairingError(
            f'„{text}" ist keine Adresse eines Stowly-Servers (etwa http://192.168.1.10:8010).'
        )
    scheme, host = match.group(1), match.group(2)
    url = f"{scheme}://{host}" + (f":{port}" if port is not None else "")
    return Server(url=url, host=host.strip("[]"), port=port or (443 if scheme == "https" else 80))


# --- Drucker am USB ------------------------------------------------------------------------------


@dataclass(frozen=True)
class UsbPrinter:
    """Ein Brother am USB, wie ihn sysfs zeigt."""

    product: str  # idProduct, vier Hex-Ziffern
    model: str | None  # aus BROTHER_MODELS; None = unbekannte Produktnummer
    editor_lite: bool  # meldet sich als Massenspeicher statt als Drucker
    serial: str | None = None  # Seriennummer (sysfs: serial); None = meldet keine


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="ascii", errors="replace").strip()
    except OSError:
        return None


def find_printers(root: Path = SYSFS_USB) -> list[UsbPrinter]:
    """Alle Brother-Geräte am USB (``idVendor`` 04f9), in der Reihenfolge von sysfs."""
    try:
        devices = sorted(root.iterdir(), key=lambda path: path.name)
    except OSError:
        return []
    found: list[UsbPrinter] = []
    for device in devices:
        if (_read_text(device / "idVendor") or "").lower() != BROTHER_VENDOR:
            continue
        product = (_read_text(device / "idProduct") or "").lower()
        if not PRODUCT_NUMBER.fullmatch(product):
            # Der Kernel legt idVendor und idProduct gemeinsam an: Fehlt die Produktnummer, verschwand das
            # Gerät gerade. Ohne sie gäbe es weder Modell noch Adresse.
            continue
        classes: set[str] = set()
        with contextlib.suppress(OSError):
            for child in device.iterdir():
                interface_class = _read_text(child / "bInterfaceClass")
                if interface_class is not None:
                    classes.add(interface_class.lower())
        found.append(
            UsbPrinter(
                product=product,
                model=BROTHER_MODELS.get(product),
                editor_lite=MASS_STORAGE_CLASS in classes,
                serial=_read_text(device / "serial") or None,
            )
        )
    return found


def reaches(address: str | None, printer: UsbPrinter) -> bool:
    """Passt ``address`` zu diesem Drucker? Verglichen wird wie in ``UsbTransport`` im Brother-Treiber:
    Hersteller 04f9, die Produktnummer (falls angegeben, Groß- oder Kleinschreibung egal) und die
    Seriennummer (falls angegeben, genau). Eine Adresse im Netz oder eine unlesbare passt zu keinem.

    Mehr prüft es nicht: weder die Schnittstellenklasse (Geräte im Editor-Lite-Modus sieht der Treiber gar
    nicht) noch die Reihenfolge, in der libusb die Geräte liefert (bei ``usb://04f9`` nimmt der Treiber das
    erste, das passt). Darum wählt ``choose_printer`` Geräte im Editor-Lite-Modus nur nachrangig, und spricht
    eine Adresse mehrere mit verschiedenen Produktnummern an, die der Treiber sieht (``reached_printers``), gilt
    für sie keins ihrer Modelle.
    """
    match = USB_ADDRESS.match((address or "").strip())
    if match is None:
        return False
    vendor, product, serial = match.groups()
    return (
        vendor.lower() == BROTHER_VENDOR
        and (product is None or product.lower() == printer.product.lower())
        and (serial is None or serial == printer.serial)
    )


# --- Hostname, Adressen, Token -------------------------------------------------------------------


def pi_hostname(raw: str | None = None) -> str:
    """Der Hostname des Pi ohne Domäne; ``PairingError``, wenn er nicht als ``<name>.local`` taugt."""
    name = (socket.gethostname() if raw is None else raw).split(".")[0]
    if not HOSTNAME.fullmatch(name):
        raise PairingError(
            f'Der Hostname „{name}" taugt nicht für das Zertifikat (nur Buchstaben, Ziffern und „-", '
            "höchstens 63 Zeichen). Ändern mit: sudo raspi-config → System Options → Hostname."
        )
    return name


def home_address(text: str) -> bool:
    """Eine IPv4-Adresse im Heimnetz, die ins Zertifikat darf (nicht die des eigenen WLANs)."""
    try:
        address = ipaddress.IPv4Address(text)
    except ValueError:
        return False
    return text != AP_ADDRESS and any(address in network for network in HOME_NETWORKS)


def source_address(server: Server) -> str | None:
    """Die eigene Adresse auf dem Weg zum Server: ein UDP-„connect" schickt nichts, legt aber die Route fest."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect((server.host, server.port))
            return str(probe.getsockname()[0])
    except OSError:
        return None


Run = Callable[..., subprocess.CompletedProcess]


def interface_addresses(run: Run = subprocess.run) -> list[str]:
    """Alle IPv4-Adressen der Schnittstellen (``ip -j -4 addr``); leer, wenn das nicht geht."""
    try:
        result = run(["ip", "-j", "-4", "addr"], capture_output=True, text=True, timeout=10, check=False)
        interfaces = json.loads(result.stdout) if result.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    addresses: list[str] = []
    for interface in interfaces if isinstance(interfaces, list) else []:
        infos = interface.get("addr_info") if isinstance(interface, dict) else None
        for info in infos if isinstance(infos, list) else []:
            if isinstance(info, dict) and info.get("family") == "inet" and isinstance(info.get("local"), str):
                addresses.append(info["local"])
    return addresses


def pi_addresses(first: str | None, others: Sequence[str]) -> list[str]:
    """Die Adressen für Stowly: die zum Server zuerst, nur Heimnetz, ohne Doppelte, höchstens 8."""
    result: list[str] = []
    for candidate in (first, *others):
        if candidate and home_address(candidate) and candidate not in result:
            result.append(candidate)
    return result[:MAX_ADDRESSES]


def read_raw_config(path: Path) -> dict[str, Any] | None:
    """Die bisherige Konfiguration als TOML, ohne sie zu prüfen; ``None``, wenn es keine lesbare gibt."""
    try:
        with path.open("rb") as handle:
            raw = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return None
    return raw if isinstance(raw, dict) else None


def keep_or_new_token(raw: dict[str, Any] | None) -> tuple[str, bool]:
    """Das vorhandene Token, wenn Stowly es annimmt; sonst ein neues. Liefert ``(token, neu)``."""
    token = raw.get("token") if raw is not None else None
    if isinstance(token, str) and TOKEN.fullmatch(token.strip()):
        return token.strip(), False
    return secrets.token_urlsafe(24), True


# --- Schlüssel und Antrag ------------------------------------------------------------------------


def _openssl(run: Run, arguments: list[str]) -> None:
    try:
        result = run(arguments, capture_output=True, text=True, timeout=60, check=False)
    except FileNotFoundError:
        raise PairingError("openssl fehlt (Paket openssl).") from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise PairingError(f"openssl lief nicht ({exc}).") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        raise PairingError(f"openssl meldet einen Fehler: {detail[-1] if detail else result.returncode}")


def make_key_and_csr(
    folder: Path, hostname: str, *, openssl: str = "openssl", run: Run = subprocess.run
) -> tuple[bytes, str]:
    """Schlüssel (P-256) und Zertifikatsantrag in ``folder``; liefert ``(schlüssel_pem, antrag_pem)``.

    Betreff ist der Hostname; die Adressen bestimmt ohnehin der Server.
    """
    key = folder / "pi.key"
    request = folder / "pi.csr"
    _openssl(
        run,
        [openssl, "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", str(key)],
    )
    _openssl(
        run, [openssl, "req", "-new", "-key", str(key), "-subj", f"/CN={hostname}", "-out", str(request)]
    )
    return key.read_bytes(), request.read_text(encoding="ascii")


def check_key_pair(folder: Path, key_pem: bytes, certificate_pem: str) -> None:
    """Passt das Zertifikat zum Schlüssel? Sonst bliebe HTTPS nach dem Neustart aus."""
    key = folder / "probe.key"
    certificate = folder / "probe.crt"
    key.write_bytes(key_pem)
    certificate.write_text(certificate_pem, encoding="ascii")
    try:
        check_pair(certificate, key)
    except TlsProblem as exc:
        # Der Grund ist ein ganzer Satz (seit 0.8.0), etwa „Der Schlüssel passt nicht zum Zertifikat."
        raise PairingError(f"Das Zertifikat von Stowly taugt nicht für HTTPS. {exc}") from None


# --- Anfragen an Stowly --------------------------------------------------------------------------


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str]  # Namen klein geschrieben
    body: Any  # JSON oder None


Post = Callable[[str, dict[str, Any]], Reply]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _json_or_none(raw: bytes) -> Any:
    try:
        return json.loads(raw) if raw.strip() else None
    except ValueError:
        return None


def http_post(url: str, payload: dict[str, Any]) -> Reply:
    """``POST`` mit JSON, ohne Proxy und ohne Weiterleitungen. ``PairingError``, wenn Stowly nicht antwortet."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": f"stowly-print/{__version__}",
        },
    )
    try:
        with opener.open(request, timeout=TIMEOUT_S) as response:
            headers = {name.lower(): value for name, value in response.headers.items()}
            return Reply(response.status, headers, _json_or_none(response.read(REPLY_MAX_BYTES)))
    except urllib.error.HTTPError as error:
        headers = {name.lower(): value for name, value in (error.headers or {}).items()}
        with contextlib.suppress(OSError):
            return Reply(error.code, headers, _json_or_none(error.read(REPLY_MAX_BYTES)))
        return Reply(error.code, headers, None)
    except (urllib.error.URLError, OSError, ValueError) as error:
        reason = getattr(error, "reason", error)
        raise PairingError(f"Stowly ist unter {url} nicht erreichbar ({reason}).") from None


def _retry_after(reply: Reply) -> int:
    try:
        wait = int(reply.headers.get("retry-after", "60"))
    except ValueError:
        wait = 60
    return min(max(wait, 1), RETRY_AFTER_MAX_S)


def call(
    post: Post, url: str, payload: dict[str, Any], *, sleep: Callable[[float], None] = time.sleep
) -> Reply:
    """Eine Anfrage; bei 429 genau ein zweiter Versuch nach ``Retry-After``."""
    reply = post(url, payload)
    if reply.status == 429:
        wait = _retry_after(reply)
        print(
            f"    Stowly bremst gerade (zu viele Fehlversuche). Neuer Versuch in {wait} Sekunden …",
            flush=True,
        )
        sleep(wait)
        reply = post(url, payload)
    return reply


def _server_message(reply: Reply) -> str | None:
    error = reply.body.get("error") if isinstance(reply.body, dict) else None
    message = error.get("message") if isinstance(error, dict) else None
    return message.strip() if isinstance(message, str) and message.strip() else None


def _problems(reply: Reply) -> list[str]:
    error = reply.body.get("error") if isinstance(reply.body, dict) else None
    details = error.get("details") if isinstance(error, dict) else None
    problems = details.get("errors") if isinstance(details, dict) else None
    texts: list[str] = []
    for problem in problems if isinstance(problems, list) else []:
        if isinstance(problem, dict):
            where = ".".join(str(part) for part in problem.get("loc") or [] if part != "body")
            texts.append(f"{where}: {problem.get('msg')}" if where else str(problem.get("msg")))
    return texts


def expect(reply: Reply, status: int) -> Any:
    """Der Rumpf einer erwarteten Antwort; sonst ``PairingError`` mit dem Satz des Servers."""
    if reply.status == status:
        return reply.body
    message = _server_message(reply) or f"Stowly antwortet mit {reply.status}."
    if reply.status in (404, 409):
        raise PairingError(f"{message} {NEW_CODE}")
    if reply.status == 422:
        problems = "; ".join(_problems(reply))
        raise PairingError(f"{message} ({problems})" if problems else message)
    if reply.status == 429:
        raise PairingError(f"{message} Bitte etwas warten und den Befehl erneut ausführen.")
    raise PairingError(message)


# --- Rückprüfung ---------------------------------------------------------------------------------
# Stowly signiert nur eine Adresse, unter der es den Pi selbst sieht. Hinter Docker auf DSM kommt jede
# Anfrage scheinbar aus dem Netz von Docker (etwa 172.19.0.1). Dann fragt Stowly den Pi unter den
# gemeldeten Adressen: GET http://<adresse>:8080/v1/pair-proof?nonce=… muss den Nachweis für genau diesen
# Antrag liefern (``pair_proof``: Token, nonce und die SHA-256 des Antrags; docs/sync-protokoll.md, 11.8).
# Den kennt nur der Pi, der den Antrag gestellt hat, und nur solange ``pair`` läuft. Der Druckdienst kennt
# den Pfad nicht: Wer das Token eines anderen Pi kennt, bekommt über dessen Dienst keinen Nachweis.

NONCE = re.compile(r"[A-Za-z0-9_-]{16,64}")
PROOF_PATH = "/v1/pair-proof"
SERVICE_UNIT = "stowly-print.service"
PORT_BUSY = (
    "    Port {port} ist belegt; die Rückprüfung von Stowly geht dann nicht. Läuft dort ein anderer Dienst?"
)


def proof_of(token: str, nonce: str) -> str:
    """Der Nachweis über das Token: HMAC-SHA256(Token, nonce) als Hex, wie in ``/v1/health`` des Dienstes."""
    return hmac.new(token.encode("utf-8"), nonce.encode("ascii"), hashlib.sha256).hexdigest()


def csr_digest(csr: str) -> str:
    """Woran Stowly einen Antrag erkennt: SHA-256 des PEM ohne Zeilenende-Unterschiede, als Hex."""
    return hashlib.sha256(csr.replace("\r\n", "\n").strip().encode("utf-8")).hexdigest()


def pair_proof(token: str, nonce: str, digest: str) -> str:
    """Der Nachweis der Rückprüfung: HMAC-SHA256(Token, ``stowly-pair:<nonce>:<digest>``) als Hex.

    Er gilt nur für den Antrag mit der SHA-256 ``digest``; ``/v1/health`` liefert etwas anderes.
    """
    message = f"stowly-pair:{nonce}:{digest}".encode("ascii")
    return hmac.new(token.encode("utf-8"), message, hashlib.sha256).hexdigest()


class _ProofHandler(http.server.BaseHTTPRequestHandler):
    """Beantwortet nur ``GET /v1/pair-proof?nonce=…`` mit dem Nachweis; alles andere ist 404."""

    token = ""
    digest = ""
    server_version = "stowly-print"
    sys_version = ""

    def do_GET(self) -> None:
        parts = urllib.parse.urlsplit(self.path)
        nonces = urllib.parse.parse_qs(parts.query).get("nonce", [])
        if parts.path != PROOF_PATH or len(nonces) != 1 or not NONCE.fullmatch(nonces[0]):
            self.send_error(404)
            return
        body = json.dumps(
            {
                "app": "stowly-print",
                "version": __version__,
                "proof": pair_proof(self.token, nonces[0], self.digest),
            }
        ).encode("ascii")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - Name aus http.server
        """Kein Log: Die Ausgabe gehört dem Installer."""


class _ProofServer(http.server.ThreadingHTTPServer):
    # Unter Linux erlaubt SO_REUSEADDR den Port trotz alter Verbindungen (TIME_WAIT), aber nie neben einem
    # laufenden Dienst. Unter Windows hieße es: den Port einem laufenden Dienst wegnehmen.
    allow_reuse_address = os.name != "nt"


@contextlib.contextmanager
def proof_responder(
    token: str, digest: str, *, host: str = "0.0.0.0", port: int = DEFAULT_HTTP_PORT
) -> Iterator[int | None]:
    """Beantwortet die Rückprüfung für den Antrag ``digest``, solange der Block läuft: Port 8080 auf allen
    Schnittstellen. Liefert den Port; ``None``, wenn er belegt ist (dann scheitert eine Rückprüfung)."""
    handler = type("ProofHandler", (_ProofHandler,), {"token": token, "digest": digest})
    try:
        server = _ProofServer((host, port), handler)
    except OSError:
        yield None
        return
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    thread.start()
    try:
        yield int(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


Respond = Callable[[str, str], contextlib.AbstractContextManager[int | None]]


@dataclass
class ServiceControl:
    """Hält den Druckdienst an, solange ``pair`` die Rückprüfung beantwortet: Port 8080 ist dann frei,
    und nur der Pi selbst antwortet dort. Nur als root mit systemd; sonst geschieht nichts."""

    run: Run = subprocess.run

    def pause(self) -> bool:
        """Hält den Dienst an, wenn er läuft; liefert, ob er angehalten wurde."""
        if not hasattr(os, "geteuid") or os.geteuid() != 0:
            return False
        try:
            active = self.run(["systemctl", "is-active", "--quiet", SERVICE_UNIT], check=False, timeout=15)
            if active.returncode != 0:
                return False
            return self.run(["systemctl", "stop", SERVICE_UNIT], check=False, timeout=60).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def resume(self) -> None:
        """Startet den Dienst wieder, mit der Konfiguration, die dann gilt."""
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            self.run(["systemctl", "start", SERVICE_UNIT], check=False, timeout=60)

    def restart(self) -> bool:
        """Startet den Dienst neu (``cert``, seit 0.8.0); liefert, ob systemd das tat."""
        if not hasattr(os, "geteuid") or os.geteuid() != 0:
            return False
        try:
            return self.run(["systemctl", "restart", SERVICE_UNIT], check=False, timeout=60).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False


@contextlib.contextmanager
def signals_as_exit() -> Iterator[None]:
    """SIGHUP und SIGTERM beenden den Block über ``SystemExit``, sodass jedes ``finally`` darin läuft.

    Reißt die SSH-Sitzung ab, während der Druckdienst ruht, startet ``pair`` ihn so trotzdem wieder.
    Außerhalb des Hauptthreads geht das nicht; dann bleibt alles, wie es ist.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(signum: int, _frame: Any) -> None:
        raise SystemExit(128 + signum)

    previous: dict[int, Any] = {}
    for name in ("SIGHUP", "SIGTERM"):
        number = getattr(signal, name, None)
        if number is not None:
            previous[number] = signal.signal(number, stop)
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


# --- Koppeln -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Paths:
    """Wohin das Koppeln schreibt; Tests setzen eigene Ordner ein."""

    config: Path = CONFIG
    tls: Path = TLS_DIR
    state: Path = STATE
    sysfs: Path = SYSFS_USB
    own: Path = OWN_DIR  # seit 0.8.0: cert --own


@dataclass(frozen=True)
class Outcome:
    """Was das Koppeln ergeben hat. Ohne Token."""

    server: str
    printer_id: str
    printer_name: str
    urls: list[str]
    origins: list[str]
    not_after: str
    hostname: str
    addresses: list[str]
    model: str | None  # wie für Stowly: das erkannte Modell, sonst das von Hand (``--model``)
    printer_found: bool
    token_new: bool
    notes: list[str] = field(default_factory=list)
    # Das erkannte Modell des gewählten Druckers am USB; None ohne Drucker oder bei unbekannter Produktnummer.
    detected: str | None = None
    # Seit 0.8.0: das eigene Zertifikat, das [https] weiter nutzt; None = das von Stowly in tls/.
    own_certificate: Path | None = None


# --- Schutz vor dem Koppeln (seit 0.8.0) ---------------------------------------------------------

# Die Kernel-Befehlszeile mit Schreibschutz von raspi-config: overlayroot=tmpfs auf Trixie (pi/overlay.sh),
# boot=overlay auf Bookworm.
OVERLAY_CMDLINE = re.compile(r"(?:^|\s)(?:overlayroot=(?!disabled(?:\s|$))\S+|boot=overlay)(?=\s|$)")
PROTECTED = (
    "Der Schreibschutz ist an: Was {what} jetzt schriebe, wäre nach dem nächsten Neustart fort. Geändert ist "
    "nichts. So geht es:\n"
    "  {off}\n"
    "  sudo reboot\n"
    "  danach {again}\n"
    "  sudo bash {overlay} on\n"
    "  sudo reboot"
)
# Der erste Schritt in PROTECTED, wenn es overlay.sh unter /opt noch nicht gibt: ein Pi, auf dem Stowly nie
# installiert war, mit Schreibschutz über raspi-config (das Paket unter /tmp ist nach dem Lauf fort). Dasselbe tut
# overlay.sh off. „overlay.sh on" am Ende gibt es dann, nach der Installation.
OVERLAY_OFF = "sudo raspi-config nonint do_overlayfs 1"
PAIR_AGAIN = (
    "den Befehl aus der App noch einmal ausführen (ist der Code abgelaufen, in Stowly einen neuen erzeugen)"
)
FOREIGN = (
    "Koppeln angehalten: [https] nutzt {certificate}, und dieses Zertifikat stammt nicht vom letzten Koppeln "
    "({about}). Neu koppeln würde es ersetzen. Zertifikate und Konfiguration sind unverändert, und der Code aus "
    "der App bleibt gültig.\n"
    "Behalten (der Pi nutzt weiter dieses Zertifikat, das von Stowly liegt nur als Rückweg in tls/):\n"
    "  {command} --own {certificate} {key}\n"
    "Ersetzen (das Zertifikat von Stowly gilt, das bisherige bleibt als datierte Kopie in tls/):\n"
    "  {command} --stowly\n"
    "Danach denselben Befehl aus der App noch einmal ausführen (ist der Code abgelaufen, mit einem neuen)."
)
UPGRADE_NOTE = (
    "    Hinweis: [https] nutzt {certificate}, und dieses Zertifikat stammt nicht vom letzten Koppeln. Das "
    "installierte Programm kennt den Befehl cert noch nicht; die Installation läuft deshalb weiter. Danach hält "
    "das Koppeln an, ohne den Code einzulösen, und sagt, wie es weitergeht."
)
HALF_OWN_HINT = (
    "[https] nannte nur {outside} außerhalb von {tls}; das Koppeln stellt Zertifikat und Schlüssel beide auf "
    "{tls}, also auf das von Stowly. Ein eigenes Zertifikat gilt nur mit seinem Schlüssel: {command} --own "
    "ZERTIFIKAT SCHLÜSSEL"
)


def write_protection(root: Path = Path("/")) -> bool:
    """Läuft der Schreibschutz? Dann wäre alles, was ``pair`` und ``cert`` schreiben, nach dem Neustart fort.

    Erkannt wie in ``health.py`` am Overlay als ``/``. Dazu muss die Kernel-Befehlszeile es verlangen: Ein Overlay
    als ``/`` hat auch jeder Container, etwa einer, in dem die Tests des Servers laufen.
    """
    if not root_is_overlay(root):
        return False
    try:
        cmdline = (root / "proc/cmdline").read_text(encoding="ascii", errors="replace")
    except OSError:
        return False
    return OVERLAY_CMDLINE.search(cmdline) is not None


def refuse_when_protected(read_only: Callable[[], bool], *, what: str, again: str) -> None:
    """``PairingStopped`` mit dem Weg über overlay.sh, wenn der Schreibschutz läuft; vor jedem Schreiben.

    Ausgeschaltet wird mit overlay.sh unter /opt, ohne das Skript (``OVERLAY_OFF``) mit raspi-config selbst.
    """
    if read_only():
        off = f"sudo bash {OVERLAY_SCRIPT} off" if Path(OVERLAY_SCRIPT).is_file() else OVERLAY_OFF
        raise PairingStopped(PROTECTED.format(what=what, again=again, off=off, overlay=OVERLAY_SCRIPT))


def read_state(path: Path) -> dict[str, Any] | None:
    """``pairing.json``; ``None``, wenn es sie nicht gibt oder sie kein JSON-Objekt ist.

    Eine ältere ohne die Felder von 0.8.0 (``certificate_sha256``, ``urls``, ``written_sha256``) gilt weiter.
    """
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) else None


def app_urls(state: Mapping[str, Any] | None) -> list[str] | None:
    """Die Adressen der App aus ``pairing.json`` (seit 0.8.0); ``None``, wenn sie dort nicht stehen."""
    urls = state.get("urls") if state is not None else None
    if not isinstance(urls, list) or not all(isinstance(url, str) for url in urls):
        return None
    return urls


def inside(path: Path, folder: Path) -> bool:
    """Liegt ``path`` in ``folder``? Verglichen wird der Pfadtext (``path_text``), ohne Verweisen zu folgen.

    Unter Linux liegt auch „//etc/stowly-print/tls/pi.crt" in ``/etc/stowly-print/tls``.
    """
    return Path(path_text(path)).is_relative_to(Path(path_text(folder)))


@dataclass(frozen=True)
class ForeignCertificate:
    """Ein Zertifikat in ``tls/``, das ``[https]`` nutzt, das aber nicht vom letzten Koppeln stammt."""

    certificate: Path
    key: Path
    facts: CertificateFacts | None  # None: ließ sich nicht als Zertifikat lesen


def foreign_certificate(paths: Paths) -> ForeignCertificate | None:
    """Ein fremdes Zertifikat, das neu koppeln ersetzen würde; sonst ``None``.

    Fremd ist jede Datei in ``tls/``, die nicht die vom letzten Koppeln ist (``from_last_pairing``). Eine Prüfung
    der Kette gegen ``tls/ca.crt`` entscheidet nicht: Wer ``ca.crt`` mit ersetzt hat, verlöre sonst sein
    Zertifikat still. Eine Konfiguration, die sich nicht lesen lässt, nutzt der Dienst ohnehin nicht.
    """
    config = _existing_config(paths.config)
    https = config.https if config is not None else None
    if https is None or https.certificate is None or https.key is None:
        return None
    if not inside(https.certificate, paths.tls) or not https.certificate.is_file():
        return None
    if from_last_pairing(https.certificate, read_state(paths.state)):
        return None
    try:
        facts: CertificateFacts | None = read_facts(https.certificate)
    except TlsProblem:
        facts = None
    return ForeignCertificate(certificate=https.certificate, key=https.key, facts=facts)


def foreign_message(found: ForeignCertificate) -> str:
    facts = found.facts
    issuer = f'Aussteller „{facts.issuer}"' if facts is not None and facts.issuer else "Aussteller unbekannt"
    until = (
        f"gültig bis {facts.not_after:%Y-%m-%d}"
        if facts is not None and facts.not_after is not None
        else "Ablauf unbekannt"
    )
    return FOREIGN.format(
        certificate=found.certificate, key=found.key, about=f"{issuer}, {until}", command=CERT_COMMAND
    )


def installed_knows_cert(run: Run = subprocess.run) -> bool:
    """Kennt das installierte Programm den Befehl ``cert`` schon? Bei einem Update von 0.7.x läuft
    ``pair --start`` noch vor der Installation, und die Meldung nennte einen Befehl, den es noch nicht gibt.

    Gefragt wird isoliert (``-I``): pi/install.sh startet ``pair --start`` mit PYTHONPATH auf den Druckdienst aus
    dem Paket, und mit ``-P`` allein lüde auch das installierte Python ihn von dort statt aus seinem venv. ``-I``
    übergeht PYTHONPATH und die übrigen PYTHON*-Variablen; das site-packages des venv samt den Systempaketen bleibt.
    """
    if not Path(PROGRAM).is_file():
        return False
    try:
        result = run(
            [PROGRAM, "-I", "-m", "stowly_print", "cert", "--help"],
            capture_output=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def announce(
    server_text: str,
    code_text: str,
    *,
    post: Post = http_post,
    hostname: str | None = None,
    paths: Paths | None = None,
    read_only: Callable[[], bool] | None = None,
    knows_cert: Callable[[], bool] | None = None,
) -> str:
    """``pair --start``: meldet den Pi gleich nach dem Laden des Pakets (``POST /api/pi/pair/start``).

    Die App zeigt dann „Der Pi richtet sich ein …". Liefert den Hostnamen.

    Seit 0.8.0 hält es vorher an (``PairingStopped``), wenn der Schreibschutz läuft oder ``[https]`` ein fremdes
    Zertifikat in ``tls/`` nutzt; so ändert pi/install.sh nichts, und der Code bleibt gültig. Kennt das
    installierte Programm ``cert`` noch nicht (``knows_cert``, Update von 0.7.x), geht es mit einem Hinweis
    weiter, und ``pair`` hält nach der Installation an.
    """
    server = parse_server(server_text)
    code = _code(code_text)
    name = pi_hostname(hostname)
    paths = paths or Paths()
    refuse_when_protected(read_only or write_protection, what="das Koppeln", again=PAIR_AGAIN)
    stranger = foreign_certificate(paths)
    if stranger is not None:
        if (knows_cert or installed_knows_cert)():
            raise PairingStopped(foreign_message(stranger))
        print(UPGRADE_NOTE.format(certificate=stranger.certificate), flush=True)
    reply = call(
        post, f"{server.url}/api/pi/pair/start", {"code": code, "hostname": name, "version": __version__}
    )
    expect(reply, 204)
    return name


def _code(text: str) -> str:
    try:
        return normalise_code(text)
    except ValueError as exc:
        raise PairingError(f"{exc} Bitte den Befehl genau so aus der App kopieren.") from None


def check_model_and_address(model: str | None, address: str | None) -> None:
    """Prüft ``--model`` und ``--address`` (ohne Rand, ``None`` = nicht angegeben), bevor etwas an Stowly geht.

    Ein Modell wie in pi/install.sh, eine Adresse, die der Treiber liest (``parse_address``). Sonst fiele erst
    nach der Anfrage auf, dass sich die neue Konfiguration nicht lesen ließe, und der Code wäre verbraucht.
    """
    if model is not None and not MODEL_NAME.fullmatch(model):
        raise PairingError(f'--model „{model}" ist kein Modellname (etwa QL-800).')
    if address is not None:
        try:
            parse_address(address)
        except ConfigError:
            raise PairingError(
                f'--address „{address}" ist keine Adresse eines Druckers '
                "(erwartet usb://04f9:209b oder tcp://Adresse:9100)."
            ) from None


def _origin(text: str) -> str:
    """Ein Ursprung so, wie ihn die Konfiguration speichert (wie ``config._origin``)."""
    return text.strip().rstrip("/").lower()


def _previous_printer(path: Path) -> str | None:
    """Der Drucker einer früheren Kopplung aus ``pairing.json``."""
    state = read_state(path)
    printer_id = state.get("printer_id") if state is not None else None
    return printer_id if isinstance(printer_id, str) and re.fullmatch(r"[0-9a-f-]{36}", printer_id) else None


def _existing_config(path: Path) -> ServiceConfig | None:
    if not path.exists():
        return None
    try:
        return load_config(path)
    except ConfigurationError:
        return None


def build_config(
    *,
    previous: ServiceConfig | None,
    raw: dict[str, Any] | None,
    token: str,
    origins: Sequence[str],
    tls: Path,
    detected_model: str | None,
    model: str | None,
    address: str | None,
    notes: list[str] | None = None,
) -> ServiceConfig:
    """Die neue Konfiguration: Token, Ursprünge, beide Zugänge und die Drucker.

    Das Modell ist das erkannte (``detected_model``), sonst ``model`` von Hand. Aus der bisherigen
    Konfiguration bleiben ``log_level`` und alle Drucker; nur der erste Brother am USB
    (``usb_brother_index``) bekommt das Modell, ein Brother im Netz behält seines. Ohne bisherige
    Konfiguration entsteht ein Brother an ``address`` (Vorgabe ``usb://04f9``), mit dem Modell oder
    ``DEFAULT_MODEL``. ``[https]`` folgt seit 0.8.0 der Pfad-Regel (``https_listener``); ihren Hinweis
    hängt es an ``notes``.
    """
    log_level = previous.log_level if previous is not None else None
    if log_level is None and raw is not None and str(raw.get("log_level", "")).lower() in LOG_LEVELS:
        log_level = str(raw["log_level"]).lower()
    wanted_model = detected_model or model
    if previous is not None:
        printers = list(previous.printers)
        index = usb_brother_index(printers)
        if index is not None and wanted_model is not None:
            printers[index] = dataclasses.replace(printers[index], model=wanted_model)
    else:
        printers = [
            PrinterConfig(
                name=DEFAULT_PRINTER_NAME,
                driver="brother_ql",
                model=wanted_model or DEFAULT_MODEL,
                address=address or DEFAULT_ADDRESS,
                media=DEFAULT_MEDIA,
            )
        ]
    return ServiceConfig(
        token=token,
        origins=tuple(dict.fromkeys(_origin(origin) for origin in origins if origin.strip())),
        http=Listener(host=DEFAULT_HOST, port=DEFAULT_HTTP_PORT),
        https=https_listener(previous, tls, notes),
        printers=tuple(printers),
        log_level=log_level or "info",
    )


def https_listener(previous: ServiceConfig | None, tls: Path, notes: list[str] | None = None) -> Listener:
    """``[https]`` nach dem Koppeln (seit 0.8.0).

    Zeigen Zertifikat und Schlüssel der bisherigen Konfiguration beide auf Dateien außerhalb von ``tls/``,
    bleiben sie; verglichen wird der Pfadtext. Sonst gilt das Zertifikat von Stowly in ``tls/``; steht nur eine
    der beiden Dateien außerhalb, sagt das ein Hinweis. ``host`` und ``port`` setzt das Koppeln immer.
    """
    stowly = Listener(
        host=DEFAULT_HOST, port=DEFAULT_HTTPS_PORT, certificate=tls / "pi.crt", key=tls / "pi.key"
    )
    own = previous.https if previous is not None else None
    if own is None or own.certificate is None or own.key is None:
        return stowly
    outside = [path for path in (own.certificate, own.key) if not inside(path, tls)]
    if len(outside) == 2:
        return Listener(host=DEFAULT_HOST, port=DEFAULT_HTTPS_PORT, certificate=own.certificate, key=own.key)
    if outside and notes is not None:
        notes.append(HALF_OWN_HINT.format(outside=outside[0], tls=tls, command=CERT_COMMAND))
    return stowly


def config_text(config: ServiceConfig, base: Path, *, header: Sequence[str] = CONFIG_HEADER) -> str:
    """Die Konfiguration als TOML; geprüft, dass das Lesen genau sie wieder ergibt."""
    text = dump_config(config, header=header)
    try:
        again = parse_config(tomllib.loads(text), base)
    except (ConfigurationError, tomllib.TOMLDecodeError) as exc:
        raise PairingError(f"Die neue Konfiguration wäre nicht lesbar ({exc}); nichts geschrieben.") from None
    if again != config:
        raise PairingError(
            "Die neue Konfiguration ließe sich nicht genau so wieder lesen; nichts geschrieben."
        )
    return text


def _pem(text: Any, label: str) -> str:
    if not isinstance(text, str) or f"-----BEGIN {label}-----" not in text:
        raise PairingError("Die Antwort von Stowly ist unvollständig (kein Zertifikat).")
    return text if text.endswith("\n") else text + "\n"


def _text_list(value: Any) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise PairingError("Die Antwort von Stowly ist unvollständig (Listen).")
    return value


def pair(
    server_text: str,
    code_text: str,
    *,
    origins: Sequence[str] = (),
    model: str | None = None,
    address: str | None = None,
    paths: Paths | None = None,
    post: Post = http_post,
    hostname: str | None = None,
    addresses: Sequence[str] | None = None,
    make_csr: Callable[[Path, str], tuple[bytes, str]] = make_key_and_csr,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    respond: Respond | None = None,
    service: ServiceControl | None = None,
    read_only: Callable[[], bool] | None = None,
) -> Outcome:
    """Koppelt den Pi (``POST /api/pi/pair``) und schreibt danach Schlüssel, Zertifikate und Konfiguration.

    Das erkannte Modell geht vor ``model``. Es gilt nur, wenn die Adresse des Eintrags, den das Koppeln
    anpasst, den gewählten Brother am USB anspricht, aber keinen zweiten mit anderer Produktnummer, den der
    Treiber sieht, und kein anderer Eintrag ihn gezielter anspricht. Sonst behält eine bisherige Konfiguration Modell und Adresse, auch
    gegen ``model``, und ein Hinweis sagt, was zu tun ist. ``model`` und ``address`` gelten ohne Rand, leer wie
    nicht angegeben, und werden vor jeder Anfrage geprüft; ``address`` gilt nur für eine neue Konfiguration.

    ``addresses`` ersetzt die Erkennung der Adressen (für Tests); sonst die Quelladresse zum Server,
    dann ``ip -j -4 addr``. Während der Anfrage beantwortet ``respond`` die Rückprüfung (Vorgabe:
    ``proof_responder``); der Druckdienst ruht so lange (``service``) und startet danach wieder.

    Seit 0.8.0 hält es vor allem anderen an (``PairingStopped``), wenn der Schreibschutz läuft (``read_only``)
    oder ``[https]`` ein fremdes Zertifikat in ``tls/`` nutzt (``foreign_certificate``). ``pairing.json`` hält
    dann auch die SHA-256 des Zertifikats und die Adressen der App fest.
    """
    model = (model or "").strip() or None
    address = (address or "").strip() or None
    check_model_and_address(model, address)
    paths = paths or Paths()
    server = parse_server(server_text)
    code = _code(code_text)
    name = pi_hostname(hostname)
    refuse_when_protected(read_only or write_protection, what="das Koppeln", again=PAIR_AGAIN)
    stranger = foreign_certificate(paths)
    if stranger is not None:
        raise PairingStopped(foreign_message(stranger))
    notes: list[str] = []

    raw = read_raw_config(paths.config)
    previous = _existing_config(paths.config)
    if paths.config.exists() and previous is None:
        notes.append(
            f"Die bisherige Konfiguration ließ sich nicht lesen; sie bleibt als {paths.config.name}.bak."
        )
    token, token_new = keep_or_new_token(raw)

    # Gewählt wird zuerst ein Brother am USB, den die Adresse des Eintrags anspricht, den das Koppeln anpasst
    # (``target_address``), sonst einer, der keinem anderen Eintrag gehört (``choose_printer``). Spricht die
    # Adresse den gewählten nicht an, findet ihn der Druckdienst so nicht: Der Eintrag behält Modell und
    # Adresse, und ein Hinweis sagt, was zu tun ist.
    target = target_address(previous, address)
    entries = previous.printers if previous is not None else ()
    printers = find_printers(paths.sysfs)
    chosen = choose_printer(printers, target, entries)
    drives = chosen is not None and reaches(target, chosen)
    detected = chosen.model if chosen is not None else None
    # Spricht die Adresse mehrere an, die der Treiber sieht, nimmt er den ersten in der Reihenfolge von libusb;
    # welcher das ist, weiß das Koppeln nicht. Gewiss ist das Modell dann nur, wenn alle dieselbe Produktnummer
    # haben. Der Rat nennt jeden mit eigener Adresse, wenn sich wenigstens zwei so unterscheiden lassen.
    reached = reached_printers(target, printers)
    choices = address_choices(reached, printers, entries)
    ambiguous = len(choices) > 1
    uncertain = len({printer.product for printer in reached}) > 1
    # Den gewählten im Editor-Lite-Modus sieht der Treiber nicht. Spricht die Adresse daneben einen an, den er
    # sieht, druckt der Druckdienst dort; das Modell des gewählten gälte dann einem anderen Gerät.
    hidden = chosen is not None and chosen.editor_lite and bool(reached)
    # Spricht ein anderer Eintrag den gewählten gezielter an (etwa usb://04f9:209b neben usb://04f9), ist es
    # dessen Drucker.
    foreign = chosen is not None and reached_closer_by_another(entries, chosen, target)
    # Erkannt ist für den Eintrag nur ein Drucker, den seine Adresse anspricht, ohne einen zweiten mit anderer
    # Produktnummer, den der Treiber sieht, den kein anderer Eintrag gezielter anspricht und der nicht im
    # Editor-Lite-Modus neben einem steckt, den der Treiber sieht.
    recognised = drives and not uncertain and not foreign and not hidden
    # ``model`` gilt nur, wenn für den Eintrag kein Modell erkannt wird. Hängt am USB ein Brother, der das nicht
    # ist, bleibt das Modell der bisherigen Konfiguration, auch gegen ``model``; eine neue hat keins, das bleiben
    # könnte.
    manual = None if chosen is not None and not recognised and previous is not None else model
    if chosen is not None and chosen.editor_lite:
        # Im Editor-Lite-Modus meldet er womöglich eine andere Produktnummer: nur dieser Hinweis. Käme sonst ein
        # Rat zur Konfiguration, gibt ihn erst ein neues Koppeln danach; ebenso, wenn die Adresse daneben einen
        # anspricht, den der Treiber sieht (danach spräche sie beide an), und wenn sie ihn anspricht, seine
        # Nummer aber kein Modell nennt (meist die des Massenspeichers): Das Modell bleibt dann ungeprüft.
        advice = (
            target is None
            or bool(reached)
            or (not drives and not reached_by_another(entries, chosen))
            or (recognised and chosen.model is None)
        )
        again = f" {EDITOR_LITE_AGAIN_HINT.format(config=paths.config)}" if advice else ""
        notes.append(EDITOR_LITE_HINT + again)

    if addresses is None:
        found = pi_addresses(source_address(server), interface_addresses())
    else:
        found = pi_addresses(None, addresses)
    if not found:
        raise PairingError(
            "Der Pi hat keine Adresse im Heimnetz (10.x, 172.16–31.x, 192.168.x). Ist er im WLAN des Hauses?"
        )

    with tempfile.TemporaryDirectory(prefix="stowly-pair-") as work:
        folder = Path(work)
        key_pem, csr = make_csr(folder, name)
        payload = {
            "code": code,
            "hostname": name,
            "addresses": found,
            "csr": csr,
            "token": token,
            "model": detected or model,
            "printer_found": chosen is not None,
            "printer_id": _previous_printer(paths.state),
            "version": __version__,
        }
        control = service if service is not None else ServiceControl()
        with signals_as_exit():
            paused = control.pause()
            try:
                with (respond or proof_responder)(token, csr_digest(csr)) as port:
                    if port is None:
                        print(PORT_BUSY.format(port=DEFAULT_HTTP_PORT), flush=True)
                    result = expect(call(post, f"{server.url}/api/pi/pair", payload, sleep=sleep), 200)
                if not isinstance(result, dict):
                    raise PairingError("Die Antwort von Stowly ist kein Ergebnis einer Kopplung.")
                certificate = _pem(result.get("certificate"), "CERTIFICATE")
                ca = _pem(result.get("ca"), "CERTIFICATE")
                server_origins = _text_list(result.get("origins"))
                urls = _text_list(result.get("urls"))
                printer_id, printer_name, not_after = (
                    result.get(key) for key in ("printer_id", "name", "not_after")
                )
                if not all(isinstance(value, str) for value in (printer_id, printer_name, not_after)):
                    raise PairingError("Die Antwort von Stowly ist unvollständig (Drucker).")
                check_key_pair(folder, key_pem, certificate)
                if not any(".local:" in url for url in urls):
                    notes.append(LOCAL_NAME_HINT.format(hostname=name))

                config = build_config(
                    previous=previous,
                    raw=raw,
                    token=token,
                    origins=[*server_origins, *origins],
                    tls=paths.tls,
                    # Erkannt ist nur, was der Druckdienst mit der Adresse auch anspricht, und nur bei ihm.
                    detected_model=detected if recognised else None,
                    model=manual,
                    address=address,
                    notes=notes,
                )
                if chosen is not None and not chosen.editor_lite:
                    if target is None:
                        # Kein Brother der Konfiguration hat eine Adresse am USB: Den dort nutzt keiner.
                        suggested = suggested_address(chosen, printers, entries)
                        new_name = free_printer_name(printer.name for printer in config.printers)
                        notes.append(no_usb_entry_hint(chosen, paths.config, suggested, new_name))
                    elif ambiguous:
                        notes.append(ambiguous_address_hint(target, choices, paths.config))
                    elif not drives:
                        # Die Adresse legt ein anderes Gerät fest, etwa usb://04f9:2028 vom alten QL-570. Spricht
                        # ihn schon ein anderer Eintrag an, ist nur der eingetragene aus: dann kein Rat zum Umstellen.
                        if not reached_by_another(entries, chosen):
                            suggested = suggested_address(chosen, printers, entries)
                            notes.append(address_mismatch_hint(chosen, target, paths.config, suggested))
                    elif chosen.model is None and not foreign:
                        notes.append(unknown_model_hint(chosen.product, config, paths.config))
                elif chosen is None and (configured := usb_brother_model(config)) is not None:
                    # Etwa ein QL-600, der sich selbst ausgeschaltet hat: Das alte Modell bliebe sonst still stehen.
                    notes.append(NO_PRINTER_HINT.format(model=configured))
                elif chosen is None and previous is not None and target is None and model is not None:
                    # Kein Brother der Konfiguration hat eine Adresse am USB: --model hätte sonst still nichts getan.
                    notes.append(MODEL_UNUSED_HINT.format(model=model, config=paths.config))
                text = config_text(config, paths.config.parent)
                moment = now()
                state = {
                    "server": server.url,
                    "printer_id": printer_id,
                    "not_after": not_after,
                    "paired_at": moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    # Seit 0.8.0: Daran erkennen neu koppeln und /v1/health das Zertifikat von Stowly
                    # (CertificateOrigin), und Selbsttest und cert prüfen die Adressen der App.
                    "certificate_sha256": hashlib.sha256(certificate.encode("ascii")).hexdigest(),
                    "urls": urls,
                }
                install_files(
                    paths,
                    key_pem=key_pem,
                    certificate=certificate,
                    ca=ca,
                    config=text,
                    state=state,
                    now=moment,
                )
            finally:
                # Auch wenn das Koppeln scheitert: Der Dienst läuft danach wieder, mit der Konfiguration, die gilt.
                if paused:
                    control.resume()

    return Outcome(
        server=server.url,
        printer_id=str(printer_id),
        printer_name=str(printer_name),
        urls=urls,
        origins=list(config.origins),
        not_after=str(not_after),
        hostname=name,
        addresses=found,
        model=detected or model,
        printer_found=chosen is not None,
        token_new=token_new,
        notes=notes,
        detected=detected,
        own_certificate=_own_certificate(config, paths.tls),
    )


def _own_certificate(config: ServiceConfig, tls: Path) -> Path | None:
    """Das Zertifikat, das ``[https]`` außerhalb von ``tls/`` nutzt; ``None`` für das von Stowly."""
    https = config.https
    if https is None or https.certificate is None or inside(https.certificate, tls):
        return None
    return https.certificate


def usb_brother_index(printers: Sequence[PrinterConfig]) -> int | None:
    """Der erste Brother-Drucker mit einer Adresse am USB (``USB_ADDRESS``); ``None``, wenn es keinen gibt.

    Nur ihn passt ``build_config`` an, und um ihn gehen die Hinweise zu Modell und Adresse: Das Koppeln
    erkennt Drucker nur am USB, ein Brother im Netz behält sein Modell. Gibt es keinen, sagt ein Hinweis,
    wie der Brother am USB in die Konfiguration käme.
    """
    for index, printer in enumerate(printers):
        if printer.driver == "brother_ql" and USB_ADDRESS.match((printer.address or "").strip()):
            return index
    return None


def usb_brother_model(config: ServiceConfig) -> str | None:
    """Das Modell des ersten Brother-Druckers am USB (``usb_brother_index``); ``None``, wenn es keinen gibt."""
    index = usb_brother_index(config.printers)
    return None if index is None else config.printers[index].model


def reached_by_another(printers: Sequence[PrinterConfig], printer: UsbPrinter) -> bool:
    """Spricht ein anderer Brother-Eintrag als der erste am USB diesen Drucker schon an (``reaches``)? Dann
    gehört er dorthin, etwa bei zwei Brothern am Pi, deren erster aus ist."""
    first = usb_brother_index(printers)
    return any(
        index != first and entry.driver == "brother_ql" and reaches(entry.address, printer)
        for index, entry in enumerate(printers)
    )


def address_specificity(address: str | None) -> int:
    """Wie gezielt eine Adresse am USB ein Gerät anspricht: 0 nur über den Hersteller (``usb://04f9``), 1 mit
    Produktnummer, 2 mit Seriennummer; -1, wenn sie keine lesbare Adresse am USB ist."""
    match = USB_ADDRESS.match((address or "").strip())
    if match is None:
        return -1
    _vendor, product, serial = match.groups()
    return 2 if serial is not None else 1 if product is not None else 0


def reached_closer_by_another(
    printers: Sequence[PrinterConfig], printer: UsbPrinter, target: str | None
) -> bool:
    """Spricht ein anderer Brother-Eintrag als der erste am USB diesen Drucker gezielter an als ``target``
    (``address_specificity``)? Dann ist es sein Drucker, und der Eintrag, den das Koppeln anpasst, bekommt
    dessen Modell nicht: etwa ``usb://04f9`` vor ``usb://04f9:209b`` mit nur dem QL-800 am USB."""
    first = usb_brother_index(printers)
    level = address_specificity(target)
    return any(
        index != first
        and entry.driver == "brother_ql"
        and reaches(entry.address, printer)
        and address_specificity(entry.address) > level
        for index, entry in enumerate(printers)
    )


def reached_printers(target: str | None, printers: Sequence[UsbPrinter]) -> list[UsbPrinter]:
    """Die Brother am USB, die ``target`` anspricht und die der Treiber sieht (nicht im Editor-Lite-Modus), in
    der Reihenfolge von sysfs. Sind es mehrere, nimmt der Treiber den ersten in der Reihenfolge von libusb."""
    return [printer for printer in printers if reaches(target, printer) and not printer.editor_lite]


def choose_printer(
    printers: Sequence[UsbPrinter], target: str | None, entries: Sequence[PrinterConfig]
) -> UsbPrinter | None:
    """Der Brother am USB, um den es beim Koppeln geht; ``None``, wenn keiner dort hängt.

    ``target`` ist die Adresse des Eintrags, den das Koppeln anpasst (``target_address``), ``entries`` sind
    die Drucker der bisherigen Konfiguration (bei einer neuen keine). Der erste in der Reihenfolge von sysfs,
    1. den ``target`` anspricht, den kein anderer Brother-Eintrag anspricht (``reached_by_another``) und der
       nicht im Editor-Lite-Modus steckt (nur solche sieht der Treiber),
    2. den ``target`` anspricht und kein anderer Eintrag, im Editor-Lite-Modus,
    3. den ``target`` anspricht, nicht im Editor-Lite-Modus,
    4. den ``target`` anspricht,
    5. den kein anderer Eintrag anspricht, nicht im Editor-Lite-Modus,
    6. den kein anderer Eintrag anspricht,
    7. sonst der erste überhaupt.
    So kommt der Rat nach einem Tausch unabhängig vom USB-Anschluss. Ein Gerät, das auch ein anderer Eintrag
    anspricht, zählt erst nach einem, das nur ``target`` anspricht, auch nach einem im Editor-Lite-Modus: Dann
    kommt dessen Hinweis, statt dass der Eintrag das Modell des anderen bekommt. Sonst gilt bei ``usb://04f9``
    neben einem Gerät im Editor-Lite-Modus das Modell des Druckers, den der Treiber sieht.
    """

    def addressed(printer: UsbPrinter) -> bool:
        return reaches(target, printer)

    def nobody_else(printer: UsbPrinter) -> bool:
        return not reached_by_another(entries, printer)

    def visible(printer: UsbPrinter) -> bool:
        return not printer.editor_lite

    rules: tuple[Callable[[UsbPrinter], bool], ...] = (
        lambda printer: addressed(printer) and nobody_else(printer) and visible(printer),
        lambda printer: addressed(printer) and nobody_else(printer),
        lambda printer: addressed(printer) and visible(printer),
        addressed,
        lambda printer: nobody_else(printer) and visible(printer),
        nobody_else,
    )
    for rule in rules:
        found = next((printer for printer in printers if rule(printer)), None)
        if found is not None:
            return found
    return printers[0] if printers else None


def target_address(previous: ServiceConfig | None, address: str | None) -> str | None:
    """Die Adresse des Eintrags, den das Koppeln anpasst: mit bisheriger Konfiguration die des ersten Brothers
    am USB, sonst ``address`` (Vorgabe ``usb://04f9``). ``None``, wenn dieser Drucker nicht am USB hängt; dann
    betrifft ihn nicht, was das Koppeln am USB erkennt.
    """
    if previous is not None:
        index = usb_brother_index(previous.printers)
        return None if index is None else previous.printers[index].address
    wanted = address or DEFAULT_ADDRESS
    return wanted if USB_ADDRESS.match(wanted.strip()) else None


def suggested_address(
    printer: UsbPrinter, printers: Sequence[UsbPrinter], entries: Sequence[PrinterConfig]
) -> str:
    """Die Adresse, die der Rat für ``printer`` (einen der ``printers`` am USB) nennt; ``entries`` sind die
    Drucker der Konfiguration (bei einer neuen keine).

    ``usb://04f9`` nur, wenn er allein am USB hängt und kein weiterer Brother-Eintrag (außer dem, den das
    Koppeln anpasst) eine Adresse am USB hat; sonst mit seiner Produktnummer. Träfe die auch ein anderes
    Gerät (ein weiteres mit derselben Produktnummer am USB, ein weiterer Eintrag ohne Produktnummer oder mit
    derselben), kommt seine Seriennummer dazu, wenn er eine brauchbare meldet. Ist die Produktnummer keine
    (etwa leer, weil das Gerät beim Lesen verschwand), bleibt es bei ``usb://04f9``.
    """
    product = printer.product.lower()
    if not PRODUCT_NUMBER.fullmatch(product):
        return DEFAULT_ADDRESS
    adjusted = usb_brother_index(entries)
    # Die Produktnummern der übrigen Brother-Einträge am USB; None = ohne Produktnummer.
    others = [
        match.group(2)
        for index, entry in enumerate(entries)
        if index != adjusted
        and entry.driver == "brother_ql"
        and (match := USB_ADDRESS.match((entry.address or "").strip())) is not None
    ]
    if len(printers) == 1 and not others:
        return DEFAULT_ADDRESS
    shared = sum(other.product.lower() == product for other in printers) > 1 or any(
        other is None or other.lower() == product for other in others
    )
    if shared and printer.serial is not None and SERIAL_NUMBER.fullmatch(printer.serial):
        return f"{DEFAULT_ADDRESS}:{product}/{printer.serial}"
    return f"{DEFAULT_ADDRESS}:{product}"


def unknown_model_hint(product: str, config: ServiceConfig, path: Path) -> str:
    """Der Hinweis zu einem Brother, den ``BROTHER_MODELS`` nicht kennt und den der erste Brother am USB der
    Konfiguration anspricht: welches Modell gilt, wie man es ändert. Steht bei diesem kein Modell (von Hand
    geschrieben), nur der erste Satz."""
    model = usb_brother_model(config)
    if model is None:
        return f"Ein Brother mit unbekannter Produktnummer {product} hängt am USB."
    return UNKNOWN_MODEL_HINT.format(product=product, model=model, config=path)


def address_mismatch_hint(printer: UsbPrinter, address: str, path: Path, suggested: str) -> str:
    """Der Hinweis, wenn die Adresse in der Konfiguration den Brother am USB nicht anspricht (``reaches``):
    welcher dort hängt und was einzutragen ist, damit der Druckdienst ihn findet (``suggested``, aus
    ``suggested_address``)."""
    if printer.model is None:
        return ADDRESS_MISMATCH_UNKNOWN_HINT.format(
            product=printer.product, config=path, address=address, suggested=suggested
        )
    return ADDRESS_MISMATCH_HINT.format(
        model=printer.model, product=printer.product, config=path, address=address, suggested=suggested
    )


def no_usb_entry_hint(printer: UsbPrinter, path: Path, suggested: str, name: str) -> str:
    """Der Hinweis, wenn ein Brother am USB hängt, in der Konfiguration aber kein Brother eine lesbare Adresse
    am USB hat: Der Druckdienst nutzt ihn nicht; so käme er hinein (``suggested``, aus ``suggested_address``,
    unter dem Namen ``name``, aus ``free_printer_name``)."""
    if printer.model is None:
        return NO_USB_ENTRY_UNKNOWN_HINT.format(
            product=printer.product, config=path, suggested=suggested, name=name
        )
    return NO_USB_ENTRY_HINT.format(
        model=printer.model, product=printer.product, config=path, suggested=suggested, name=name
    )


def free_printer_name(names: Iterable[str]) -> str:
    """Ein Name für einen neuen Drucker, den keiner der ``names`` trägt: ``usb``, sonst ``usb-2``, ``usb-3`` …
    Groß- und Kleinschreibung zählt dabei nicht, damit kein Name nur darin von einem anderen abweicht."""
    taken = {name.lower() for name in names}
    candidate = USB_PRINTER_NAME
    number = 1
    while candidate in taken:
        number += 1
        candidate = f"{USB_PRINTER_NAME}-{number}"
    return candidate


def address_choices(
    reached: Sequence[UsbPrinter], printers: Sequence[UsbPrinter], entries: Sequence[PrinterConfig]
) -> list[str]:
    """Die Wahl für den Rat bei einer Adresse, die mehrere Brother am USB anspricht (``reached``, aus
    ``reached_printers``): jeder in der Reihenfolge von sysfs mit Modell (bei einer unbekannten Nummer mit
    dieser) und einer Adresse, die nur ihn anspricht (``suggested_address``: mit Produktnummer, bei gleicher
    auch mit Seriennummer, falls er eine brauchbare meldet). Doppelte stehen nur einmal da: Zwei gleiche ohne
    brauchbare Seriennummer trennt keine Adresse; zwischen ihnen gibt es nichts zu wählen."""
    return list(
        dict.fromkeys(
            f"{printer.model or f'Produktnummer {printer.product}'}: "
            f"{suggested_address(printer, printers, entries)}"
            for printer in reached
        )
    )


def ambiguous_address_hint(address: str, choices: Sequence[str], path: Path) -> str:
    """Der Hinweis, wenn ``address`` mehrere Brother am USB anspricht, die der Treiber sieht, und sich
    wenigstens zwei über eine eigene Adresse unterscheiden lassen (``choices``, aus ``address_choices``)."""
    return AMBIGUOUS_ADDRESS_HINT.format(config=path, address=address, choices=", ".join(choices))


# --- Dateien schreiben ---------------------------------------------------------------------------


def _ids(user: str | None, group: str | None) -> tuple[int, int] | None:
    """uid und gid zum Benutzer und zur Gruppe; ``None``, wenn das hier nicht geht (nicht root, Windows)."""
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return None
    # grp und pwd gibt es nur unter Unix.
    import grp
    import pwd

    try:
        uid = pwd.getpwnam(user).pw_uid if user else 0
        gid = grp.getgrnam(group).gr_gid if group else 0
    except KeyError:
        return None
    return uid, gid


def write_file(
    path: Path, data: bytes, *, mode: int, user: str | None = None, group: str | None = None
) -> None:
    """Schreibt atomar: neue Datei daneben (Rechte vorher gesetzt), ``fsync``, dann umbenannt."""
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        owner = _ids(user, group)
        if owner is not None:
            os.chown(temporary, *owner)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def keep_dated(path: Path, data: bytes, *, mode: int, now: datetime) -> Path:
    """Legt ``data`` als ``<name>.<Zeit>.bak`` neben ``path`` ab (Zeit in UTC; seit 0.8.0).

    Höchstens eine Kopie je Inhalt: Liegt dort schon eine mit demselben Inhalt, bleibt es bei ihr. So wächst
    die Zahl der Kopien nur mit neuen Inhalten, nicht mit jedem Koppeln.
    """
    prefix, plain = f"{path.name}.", f"{path.name}.bak"
    for existing in sorted(path.parent.iterdir()):
        name = existing.name
        if name.startswith(prefix) and name.endswith(".bak") and name != plain and not existing.is_symlink():
            if existing.is_file() and existing.read_bytes() == data:
                return existing
    stamp = now.astimezone(UTC).strftime("%Y-%m-%d-%H%M%S")
    target = path.with_name(f"{path.name}.{stamp}.bak")
    number = 2
    while target.exists() or target.is_symlink():
        target = path.with_name(f"{path.name}.{stamp}-{number}.bak")
        number += 1
    write_file(target, data, mode=mode)
    return target


def keep_backup(
    path: Path, *, made: Collection[str] | None = None, now: datetime | None = None
) -> str | None:
    """Die bisherige Datei bleibt als ``<name>.bak``: root gehörend, höchstens 0640 (der Schlüssel 0600).

    Seit 0.8.0 wird eine ``.bak`` mit fremdem Inhalt nie überschrieben: Stammt ihr Inhalt nicht nachweislich vom
    Koppeln (SHA-256 in ``made``) und unterscheidet er sich von der Datei, kommt er vorher in eine datierte Kopie
    (``keep_dated``). ``made`` = None: Jeder Inhalt stammt vom Koppeln (``pairing.json``, die schreibt nur es).
    Liefert die SHA-256 dessen, was jetzt in der ``.bak`` liegt, wenn es vom Koppeln stammt; sonst ``None``.
    """
    if not path.is_file() or path.is_symlink():
        return None
    data = path.read_bytes()
    backup = path.with_name(path.name + ".bak")
    if made is not None and backup.is_file() and not backup.is_symlink():
        old = backup.read_bytes()
        if old != data and _sha256(old) not in made:
            keep_dated(path, old, mode=backup.stat().st_mode & 0o640, now=now or datetime.now(UTC))
    write_file(backup, data, mode=path.stat().st_mode & 0o640)
    digest = _sha256(data)
    return digest if made is None or digest in made else None


def pairing_contents(paths: Paths) -> set[str]:
    """SHA-256 der Inhalte, die nachweislich vom Koppeln stammen (seit 0.8.0).

    Das sind die, die das letzte Koppeln geschrieben hat, und die davor, soweit sie noch als ``.bak`` liegen
    (``written_sha256`` in ``pairing.json``). Bei einer ``pairing.json`` aus 0.7.x zählen nur Zertifikat und
    Schlüssel in ``tls/``, wenn der Ablauf stimmt und beide zusammenpassen.
    """
    state = read_state(paths.state)
    if state is None:
        return set()
    written = state.get("written_sha256")
    if isinstance(written, list):
        return {item.strip().lower() for item in written if isinstance(item, str)}
    made: set[str] = set()
    certificate, key = paths.tls / "pi.crt", paths.tls / "pi.key"
    if from_last_pairing(certificate, state):
        with contextlib.suppress(TlsProblem):
            check_pair(certificate, key)
            made.update(digest for digest in (file_sha256(certificate), file_sha256(key)) if digest)
    return made


def install_files(
    paths: Paths,
    *,
    key_pem: bytes,
    certificate: str,
    ca: str,
    config: str,
    state: dict[str, Any],
    now: datetime | None = None,
) -> None:
    """Schreibt alles nach einer gelungenen Kopplung. Rechte wie in pi/README.md, „Was die Skripte anlegen".

    ``pairing.json`` bekommt dazu ``written_sha256``: die Inhalte vom Koppeln, für die Sicherungen beim nächsten
    Mal (``keep_backup``).
    """
    moment = now or datetime.now(UTC)
    made = pairing_contents(paths)
    paths.config.parent.mkdir(parents=True, exist_ok=True)
    if not paths.tls.is_dir():
        paths.tls.mkdir(parents=True, mode=0o750)
    owner = _ids(None, SERVICE_USER)
    if owner is not None:
        os.chown(paths.tls, *owner)
        os.chmod(paths.tls, 0o750)
    kept: set[str] = set()
    for old in (paths.tls / "pi.key", paths.tls / "pi.crt", paths.tls / "ca.crt", paths.config):
        digest = keep_backup(old, made=made, now=moment)
        if digest is not None:
            kept.add(digest)
    keep_backup(paths.state, now=moment)
    files = (key_pem, certificate.encode("ascii"), ca.encode("ascii"), config.encode("utf-8"))
    record = {**state, "written_sha256": sorted({_sha256(data) for data in files} | kept)}
    # Den Schlüssel liest nur der Dienst.
    write_file(paths.tls / "pi.key", key_pem, mode=0o600, user=SERVICE_USER, group=SERVICE_USER)
    write_file(paths.tls / "pi.crt", certificate.encode("ascii"), mode=0o644)
    write_file(paths.tls / "ca.crt", ca.encode("ascii"), mode=0o644)
    write_file(paths.config, config.encode("utf-8"), mode=0o640, group=SERVICE_USER)
    write_file(paths.state, (json.dumps(record, indent=2) + "\n").encode("utf-8"), mode=0o644)


# --- Zertifikat wählen: cert (seit 0.8.0) --------------------------------------------------------

CERT_HEADER = (
    "Stowly-Druckdienst, zuletzt geschrieben von python -m stowly_print cert.",
    'Format: pi/README.md, „Konfiguration". Nach einer Änderung: sudo systemctl restart stowly-print',
)
CERT_KEY_INSIDE = (
    "{certificate} enthält auch einen privaten Schlüssel. Der gehört allein in die Schlüsseldatei: Das Zertifikat "
    "liegt für jeden lesbar ab."
)
CERT_OF_A_CA = (
    "{certificate} ist das Zertifikat einer CA (CA:TRUE), nicht das des Pi. Gebraucht wird das Zertifikat, das "
    "die CA für den Pi ausgestellt hat (pi/make-cert.sh issue)."
)
CERT_NO_SERVER = (
    "Das Zertifikat erlaubt keinen Webserver: Unter Extended Key Usage fehlt serverAuth. pi/make-cert.sh stellt es "
    "richtig aus."
)
CERT_NO_PURPOSE = (
    "Das Zertifikat nennt keinen Zweck (Extended Key Usage). Geräte von Apple verlangen dort serverAuth."
)
REPAIR = (
    'Jetzt neu koppeln: den Befehl aus der App ausführen (Drucker → „Raspberry Pi koppeln"). Bis dahin läuft der '
    "Dienst mit dem bisherigen Zertifikat weiter; nach einem Neustart bliebe HTTPS aus."
)
SELFTEST_COMMAND = f"sudo {PROGRAM} -P -m stowly_print selftest --no-test-print"


def _root_or_windows() -> bool:
    """Ändern darf ``cert`` nur root. Unter Windows (Entwicklung) gibt es diese Prüfung nicht."""
    return not hasattr(os, "geteuid") or os.geteuid() == 0


def _may(mode: int, owner: int, group: int, uid: int, gids: Collection[int], need: int) -> bool:
    """Erlauben die Rechte ``mode`` dem Benutzer ``uid`` (Gruppen ``gids``) ``need``: 4 lesen, 1 betreten?
    Ohne ACL, wie sie hier niemand setzt."""
    if uid == owner:
        bits = mode >> 6
    elif group in gids:
        bits = mode >> 3
    else:
        bits = mode
    return bool(bits & need)


def service_can_read(path: Path, user: str = SERVICE_USER) -> str | None:
    """Warum der Dienst ``path`` nicht lesen kann; ``None``, wenn er es kann oder sich das hier nicht prüfen lässt
    (nicht root, Windows). Er läuft als ``stowly-print`` ohne /home, /root und /tmp (pi/stowly-print.service)."""
    if hidden_from_service(path):
        return f"{path} liegt, wo der Dienst nichts sieht (/home, /root, /tmp: ProtectHome, PrivateTmp)."
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return None
    # grp und pwd gibt es nur unter Unix.
    import grp
    import pwd

    try:
        account = pwd.getpwnam(user)
    except KeyError:
        return f"Den Benutzer {user} gibt es nicht (pi/install.sh legt ihn an)."
    gids = {account.pw_gid, *(entry.gr_gid for entry in grp.getgrall() if user in entry.gr_mem)}
    absolute = Path(os.path.abspath(path))
    for step in (*reversed(absolute.parents), absolute):
        try:
            info = step.stat()
        except OSError as exc:
            return f"{step} ist nicht lesbar ({exc.strerror or exc})."
        need = 4 if step == absolute else 1
        if not _may(info.st_mode, info.st_uid, info.st_gid, account.pw_uid, gids, need):
            return f"{path} ist für {user} nicht lesbar ({step}: {stat.filemode(info.st_mode)})."
    return None


def expiry_text(facts: CertificateFacts, now: datetime) -> str:
    """Der Ablauf für die Konsole, etwa „2028-01-17, noch 400 Tage"."""
    if facts.not_after is None:
        return "unbekannt"
    date = f"{facts.not_after:%Y-%m-%d}"
    days = facts.days_left(now)
    if facts.expired(now):
        return f"{date}, abgelaufen"
    if days is not None and days <= WARN_DAYS:
        return f"{date}, läuft in {days} Tagen ab"
    return f"{date}, noch {days} Tage"


def coverage_text(facts: CertificateFacts, urls: Sequence[str] | None) -> str:
    """Welche Adressen der App das Zertifikat deckt; nur die über HTTPS zählen."""
    if urls is None:
        return "unbekannt (pairing.json nennt sie erst nach dem Koppeln mit 0.8.0)"
    secure = secure_urls(urls)
    if not secure:
        return "keine über HTTPS"
    return ", ".join(f"{url} {'gedeckt' if covers(facts, url) else 'nicht gedeckt'}" for url in secure)


def certificate_report(
    paths: Paths, *, now: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> tuple[list[str], bool]:
    """``cert`` allein: das geltende Zertifikat. Liefert die Zeilen für die Konsole und ob HTTPS damit geht."""
    try:
        config = load_config(paths.config)
    except ConfigurationError as exc:
        return [str(exc)], False
    https = config.https
    if https is None or https.certificate is None or https.key is None:
        return [
            f"HTTPS ist aus: {paths.config} hat kein [https]. Einschalten: neu koppeln oder cert --own."
        ], False
    moment = now()
    state = read_state(paths.state)
    origin = "von Stowly, vom letzten Koppeln" if from_last_pairing(https.certificate, state) else "eigenes"
    lines = [f"Zertifikat: {https.certificate} ({origin})", f"Schlüssel: {https.key}"]
    try:
        facts = read_facts(https.certificate)
    except TlsProblem as exc:
        return [*lines, f"HTTPS geht nicht: {exc}"], False
    lines += [
        f"Aussteller: {facts.issuer or 'unbekannt'}",
        f"Ablauf: {expiry_text(facts, moment)}",
        f"Namen: {', '.join(facts.names) or 'keine'}",
        f"IP-Adressen: {', '.join(facts.addresses) or 'keine'}",
        f"Adressen der App: {coverage_text(facts, app_urls(state))}",
    ]
    try:
        check_pair(https.certificate, https.key)
    except TlsProblem as exc:
        return [*lines, f"HTTPS geht nicht: {exc}"], False
    problem = service_can_read(https.certificate) or service_can_read(https.key)
    if problem is not None:
        return [*lines, f"HTTPS geht nicht: {problem}"], False
    lines.append("HTTPS: Zertifikat und Schlüssel passen zusammen.")
    return lines, not facts.expired(moment)


def _config_for_cert(paths: Paths) -> ServiceConfig:
    try:
        return load_config(paths.config)
    except ConfigurationError as exc:
        raise PairingError(
            f"{exc} Erst koppeln (Befehl aus der App) oder die Konfiguration richten."
        ) from None


def _switch_https(paths: Paths, config: ServiceConfig, certificate: Path, key: Path, now: datetime) -> bool:
    """Stellt ``[https]`` auf ``certificate`` und ``key``; ``host`` und ``port`` bleiben, wie sie sind. Liefert, ob
    es die Konfiguration geschrieben hat.

    Nennt ``[https]`` schon genau diese Dateien, bleibt die Datei, wie sie ist, samt ihren Kommentaren: Derselbe
    Befehl noch einmal lässt die .bak mit der Fassung davor stehen, und eine Konfiguration, die pi/install.sh mit
    ``--cert`` gleich so angelegt hat, bekommt keine .bak (seit 0.8.0).
    """
    https = config.https
    listener = Listener(
        host=https.host if https is not None else DEFAULT_HOST,
        port=https.port if https is not None else DEFAULT_HTTPS_PORT,
        certificate=certificate,
        key=key,
    )
    switched = dataclasses.replace(config, https=listener)
    if switched == config:
        return False
    data = config_text(switched, paths.config.parent, header=CERT_HEADER).encode("utf-8")
    keep_backup(paths.config, made=pairing_contents(paths), now=now)
    write_file(paths.config, data, mode=0o640, group=SERVICE_USER)
    return True


def _same_content(path: Path, data: bytes) -> bool:
    try:
        return path.is_file() and path.read_bytes() == data
    except OSError:
        return False


def _own_directory(folder: Path) -> None:
    """``eigen/`` wie ``tls/``: root gehörend, nur für den Dienst betretbar (0750, Gruppe stowly-print)."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o750)
    owner = _ids(None, SERVICE_USER)
    if owner is not None:
        os.chown(folder, *owner)
        os.chmod(folder, 0o750)


@dataclass(frozen=True)
class OwnCertificate:
    """Ein eigenes Zertifikat samt Schlüssel, geprüft für ``cert --own`` (seit 0.8.0). ``chain`` und ``secret`` sind
    genau die geprüften Bytes; sie kommen so nach ``eigen/``."""

    facts: CertificateFacts
    chain: bytes
    secret: bytes
    notes: tuple[str, ...]  # nicht falsch, aber gut zu wissen


def _check_copies(
    certificate: Path, key: Path, chain: bytes, secret: bytes, *, run: Run
) -> tuple[CertificateFacts, Purpose]:
    """``check_pair``, ``read_facts`` und ``read_purpose`` auf Kopien von ``chain`` und ``secret``, in einem eigenen
    Ordner (0700, wie in ``check_key_pair``): ``load_cert_chain`` und openssl lesen nur Dateien. ``TlsProblem``
    nennt ``certificate`` und ``key``, nie die Kopien."""
    with tempfile.TemporaryDirectory(prefix="stowly-cert-") as work:
        copies = (Path(work) / "pi.crt", Path(work) / "pi.key")
        copies[0].write_bytes(chain)
        copies[1].write_bytes(secret)
        try:
            check_pair(*copies)
            return read_facts(copies[0], run=run), read_purpose(copies[0], run=run)
        except TlsProblem as exc:
            text = str(exc)
            for copy, original in zip(copies, (certificate, key), strict=True):
                text = text.replace(str(copy), str(original))
            raise TlsProblem(text) from None


def check_own_certificate(
    paths: Paths, certificate: Path, key: Path, *, moment: datetime, run: Run = subprocess.run
) -> OwnCertificate:
    """Die Prüfungen von ``cert --own``, ohne etwas zu ändern: Der Schlüssel passt und hat kein Kennwort, das
    Zertifikat gilt noch, erlaubt serverAuth, ist nicht das einer CA, enthält keinen privaten Schlüssel und deckt
    mindestens eine Adresse der App (aus ``paths.state``). ``PairingError`` mit dem Grund, wenn etwas nicht passt.

    Braucht weder root noch eine Konfiguration: So prüft pi/install.sh ``--cert`` und ``--key``, bevor es etwas
    installiert (``cert --own … --check``), und legt sie danach mit ``use_own_certificate`` ab.

    Beide Dateien liest es genau einmal; geprüft werden Kopien dieser Bytes (``_check_copies``). Ändert sich eine
    Datei während der Prüfung, etwa weil eine Erneuerung sie gerade neu ablegt, kommt so trotzdem nur nach
    ``eigen/``, was geprüft ist. Ein Vergleich vorher und nachher übersähe eine Datei, die hin- und zurückgetauscht
    wird.
    """
    notes: list[str] = []
    try:
        chain, secret = read_file(certificate, "Das Zertifikat"), read_file(key, "Der Schlüssel")
        facts, purpose = _check_copies(certificate, key, chain, secret, run=run)
    except TlsProblem as exc:
        raise PairingError(f"{exc} Nichts geändert.") from None
    except OSError as exc:
        # Gelesen ist da schon alles: Nur die Kopien ließen sich nicht ablegen.
        raise PairingError(
            f"Für die Prüfung ließ sich keine Kopie ablegen ({exc.strerror or exc}). Nichts geändert."
        ) from None
    if re.search(rb"-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----", chain):
        raise PairingError(CERT_KEY_INSIDE.format(certificate=certificate))
    if purpose.ca:
        raise PairingError(CERT_OF_A_CA.format(certificate=certificate))
    if purpose.server_auth is False:
        raise PairingError(CERT_NO_SERVER)
    if purpose.server_auth is None:
        notes.append(CERT_NO_PURPOSE)
    if facts.expired(moment):
        raise PairingError(f"Das Zertifikat ist abgelaufen ({expiry_text(facts, moment)}).")
    if facts.not_before is not None and facts.not_before > moment:
        notes.append(f"Das Zertifikat gilt erst ab {facts.not_before:%Y-%m-%d %H:%M} UTC.")
    days = facts.days_left(moment)
    if days is not None and days <= WARN_DAYS:
        notes.append(f"Es läuft in {days} Tagen ab ({facts.not_after:%Y-%m-%d}).")
    urls = app_urls(read_state(paths.state))
    secure = secure_urls(urls or [])
    covered = [url for url in secure if covers(facts, url)]
    if secure and not covered:
        named = ", ".join((*facts.addresses, *facts.names)) or "keine Adresse"
        raise PairingError(
            f"Das Zertifikat deckt keine Adresse der App ({', '.join(secure)}); es nennt {named}. Nichts geändert."
        )
    if missing := [url for url in secure if url not in covered]:
        notes.append(f"Nicht gedeckt: {', '.join(missing)}. Über diese Adressen scheitert HTTPS.")
    if urls is None:
        notes.append(
            "Welche Adressen die App nutzt, steht noch nicht in pairing.json (das trägt erst neu koppeln mit "
            "0.8.0 ein); geprüft ist nur das Zertifikat selbst."
        )
    return OwnCertificate(facts=facts, chain=chain, secret=secret, notes=tuple(notes))


def own_certificate_check(
    paths: Paths,
    certificate: Path,
    key: Path,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    run: Run = subprocess.run,
) -> list[str]:
    """``cert --own … --check``: nur prüfen (``check_own_certificate``). Liefert die Zeilen für die Konsole."""
    moment = now()
    own = check_own_certificate(paths, certificate, key, moment=moment, run=run)
    issuer = own.facts.issuer or "unbekannt"
    return [
        f"{certificate} und {key} taugen für HTTPS (Aussteller {issuer}, gültig bis "
        f"{expiry_text(own.facts, moment)}).",
        *(f"Hinweis: {note}" for note in own.notes),
        f"Geprüft, geändert ist nichts. Einspielen: {CERT_COMMAND} --own {certificate} {key}",
    ]


def use_own_certificate(
    paths: Paths,
    certificate: Path,
    key: Path,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    service: ServiceControl | None = None,
    read_only: Callable[[], bool] | None = None,
    run: Run = subprocess.run,
    restart: bool = True,
) -> list[str]:
    """``cert --own``: prüft Zertifikat und Schlüssel, legt sie nach ``eigen/``, stellt ``[https]`` um und startet
    den Dienst neu.

    Kopiert wird, damit der Dienst die Dateien sicher lesen kann: Er sieht /home, /root und /tmp nicht, und den
    Schlüssel bekommt er mit 0600. Geprüft wird vorher wie in ``check_own_certificate``. ``PairingError``, wenn
    etwas nicht passt; dann ist nichts geändert. Liefert die Zeilen für die Konsole.

    ``restart`` False (``--no-restart``): Den Dienst startet pi/install.sh mit ``--cert`` danach selbst, mit dem
    neuen Programm und dem Systemdienst, den es erst später einspielt.
    """
    command = f"{CERT_COMMAND} --own {certificate} {key}"
    if not _root_or_windows():
        raise PairingError(f"Das geht nur als root: {command}")
    refuse_when_protected(read_only or write_protection, what="cert --own", again=f"{command} wiederholen")
    config = _config_for_cert(paths)
    moment = now()
    own = check_own_certificate(paths, certificate, key, moment=moment, run=run)

    _own_directory(paths.own)
    target_certificate, target_key = paths.own / "pi.crt", paths.own / "pi.key"
    # Was in eigen/ liegt, stammt nie vom Koppeln: Jede ältere Fassung bleibt als Kopie. Dieselben Dateien noch
    # einmal ersetzen nichts; die .bak behält dann die Fassung davor.
    for target, data in ((target_certificate, own.chain), (target_key, own.secret)):
        if not _same_content(target, data):
            keep_backup(target, made=(), now=moment)
    write_file(target_certificate, own.chain, mode=0o644)
    # Den Schlüssel liest nur der Dienst.
    write_file(target_key, own.secret, mode=0o600, user=SERVICE_USER, group=SERVICE_USER)
    for path in (target_certificate, target_key):
        problem = service_can_read(path)
        if problem is not None:
            raise PairingError(f"{problem} Die Konfiguration ist unverändert.")
    switched = _switch_https(paths, config, target_certificate, target_key, moment)

    facts = own.facts
    issuer = facts.issuer or "unbekannt"
    lines = [
        f"Eigenes Zertifikat liegt in {paths.own} (Aussteller {issuer}, gültig bis {expiry_text(facts, moment)}).",
        f"[https] in {paths.config} nutzt es; die bisherige Konfiguration liegt als {paths.config.name}.bak daneben."
        if switched
        else f"[https] in {paths.config} nutzt es schon.",
    ]
    if not restart:
        lines.append("Es gilt ab dem nächsten Start des Dienstes.")
    elif (service or ServiceControl()).restart():
        lines.append("Der Dienst ist neu gestartet.")
    else:
        lines.append("Jetzt den Dienst neu starten: sudo systemctl restart stowly-print")
    lines.append(
        "Neu koppeln lässt es stehen; das Zertifikat von Stowly liegt dann nur als Rückweg in tls/ "
        f"(zurück mit {CERT_COMMAND} --stowly)."
    )
    lines += [f"Hinweis: {note}" for note in own.notes]
    lines.append(f"Prüfen: {SELFTEST_COMMAND}")
    return lines


def use_stowly_certificate(
    paths: Paths,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    service: ServiceControl | None = None,
    read_only: Callable[[], bool] | None = None,
) -> list[str]:
    """``cert --stowly``: stellt ``[https]`` zurück auf das Zertifikat von Stowly in ``tls/``.

    Ein fremdes ``tls/pi.crt`` und sein Schlüssel kommen vorher in datierte Kopien (``keep_dated``); dann löst
    neu koppeln den Code ein und legt ein neues ab. Neu gestartet wird der Dienst nur, wenn in ``tls/`` ein
    brauchbares Zertifikat vom letzten Koppeln liegt; sonst bliebe HTTPS bis zum Koppeln aus.
    """
    command = f"{CERT_COMMAND} --stowly"
    if not _root_or_windows():
        raise PairingError(f"Das geht nur als root: {command}")
    refuse_when_protected(read_only or write_protection, what="cert --stowly", again=f"{command} wiederholen")
    config = _config_for_cert(paths)
    moment = now()
    certificate, key = paths.tls / "pi.crt", paths.tls / "pi.key"
    lines: list[str] = []
    ours = certificate.is_file() and from_last_pairing(certificate, read_state(paths.state))
    usable = False
    if ours:
        try:
            check_pair(certificate, key)
            usable = True
        except TlsProblem as exc:
            lines.append(f"Das Zertifikat von Stowly in {paths.tls} ist nicht brauchbar: {exc}")
    else:
        for path in (certificate, key):
            if path.is_file():
                mode = path.stat().st_mode & 0o640
                copy = keep_dated(path, path.read_bytes(), mode=mode, now=moment)
                path.unlink()
                lines.append(f"{path} liegt jetzt als {copy.name} daneben.")
            elif path.is_symlink():
                path.unlink()
    https = config.https
    if https is not None and (https.certificate, https.key) == (certificate, key):
        if usable:
            return ["[https] nutzt schon das Zertifikat von Stowly; nichts zu tun."]
    else:
        _switch_https(paths, config, certificate, key, moment)
        lines.insert(0, f"[https] in {paths.config} nutzt jetzt {certificate} und {key}.")
    if not usable:
        lines.append(REPAIR)
        return lines
    if (service or ServiceControl()).restart():
        lines.append("Der Dienst ist neu gestartet.")
    else:
        lines.append("Jetzt den Dienst neu starten: sudo systemctl restart stowly-print")
    with contextlib.suppress(TlsProblem):
        facts = read_facts(certificate)
        lines.append(f"Ablauf: {expiry_text(facts, moment)}.")
        if facts.expired(moment):
            lines.append("Es ist abgelaufen: neu koppeln (Befehl aus der App) stellt ein neues aus.")
    return lines


# --- Selbsttest ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    message: str
    # Seit 0.8.0: ein Hinweis, kein Fehler; die Konsole zeigt „Hinweis" statt „ok".
    note: bool = False


def _get(
    url_host: str,
    port: int,
    path: str,
    *,
    context: ssl.SSLContext | None,
    server_name: str | None,
    peer: list[bytes] | None = None,
) -> Any:
    """``GET`` an den eigenen Dienst; bei HTTPS mit Prüfung gegen ``server_name`` (eine Adresse im Zertifikat).

    ``peer`` bekommt das ausgelieferte Zertifikat als DER, auch ohne Prüfung (``CERT_NONE``).
    """
    with socket.create_connection((url_host, port), timeout=10) as raw:
        stream: socket.socket = raw
        if context is not None:
            secure = context.wrap_socket(raw, server_hostname=server_name)
            stream = secure
            if peer is not None and (served := secure.getpeercert(binary_form=True)):
                peer.append(served)
        try:
            request = f"GET {path} HTTP/1.1\r\nHost: {server_name or url_host}\r\nConnection: close\r\n\r\n"
            stream.sendall(request.encode("ascii"))
            chunks: list[bytes] = []
            while chunk := stream.recv(65536):
                chunks.append(chunk)
                if sum(len(part) for part in chunks) > REPLY_MAX_BYTES:
                    break
        finally:
            if stream is not raw:
                stream.close()
    head, _, body = b"".join(chunks).partition(b"\r\n\r\n")
    status = head.split(b"\r\n", 1)[0].split()
    if len(status) < 2 or status[1] != b"200":
        raise OSError(f"Antwort {status[1].decode('ascii', 'replace') if len(status) > 1 else '?'}")
    if b"transfer-encoding: chunked" in head.lower():
        body = _unchunk(body)
    return json.loads(body)


def _unchunk(body: bytes) -> bytes:
    out = bytearray()
    while body:
        size_line, _, rest = body.partition(b"\r\n")
        size = int(size_line.split(b";")[0], 16)
        if size == 0:
            break
        out += rest[:size]
        body = rest[size + 2 :]
    return bytes(out)


def _wait_for_http(port: int, token: str, *, tries: int, sleep: Callable[[float], None]) -> Any:
    """``/v1/health`` über HTTP, mit Nachweis über das Token (``proof``); der Dienst startet eben erst."""
    nonce = secrets.token_hex(16)
    problem: Exception | None = None
    for attempt in range(tries):
        try:
            health = _get("127.0.0.1", port, f"/v1/health?nonce={nonce}", context=None, server_name=None)
        except (OSError, ValueError) as exc:
            problem = exc
            if attempt + 1 < tries:
                sleep(1.0)
            continue
        expected = proof_of(token, nonce)
        if not isinstance(health, dict) or health.get("app") != "stowly-print":
            raise OSError("Antwort ist nicht vom Druckdienst")
        if not hmac.compare_digest(str(health.get("proof", "")), expected):
            raise OSError("Der Dienst kennt das Token aus der Konfiguration nicht")
        return health
    raise OSError(str(problem) if problem is not None else "keine Antwort")


class LabelNotRendered(Exception):
    """Das Testetikett lässt sich für die eingetragene Rolle nicht rendern (``render_failed``; seit 0.8.0)."""


def _render_failure(body: Any) -> str | None:
    """Die Meldung, wenn ein Auftrag am Rendern scheiterte; sonst ``None``. Fehler und Auftrag tragen sie gleich."""
    problem = body.get("error") if isinstance(body, dict) else None
    if isinstance(problem, dict) and problem.get("code") == ServiceError.RENDER_FAILED.value:
        return str(problem.get("message") or "").strip() or "ohne Angabe"
    return None


def _print_test_label(port: int, token: str, hostname: str) -> str:
    """Druckt ein Testetikett (Vorlage ``zone``) über HTTP und wartet auf den Ausgang.

    Die Vorlage nennt kein Papier, nimmt also ``media`` aus der Konfiguration. Passt sie darauf nicht, etwa mit
    ``media = "29"``, wirft das ``LabelNotRendered``, ob beim Annehmen (422) oder erst beim Drucken.
    """
    from stowly_print.templates import load_builtin

    body = {
        "template": load_builtin("zone"),
        "data": {
            "qr": f"Stowly Testetikett {hostname}",
            "title": "Testetikett",
            "subtitle": f"{hostname} · Stowly",
        },
    }
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/jobs/selbsttest-{secrets.token_hex(6)}?wait=25",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "text/plain", "Authorization": f"Bearer {token}"},
    )
    try:
        with opener.open(request, timeout=40) as response:
            job = json.loads(response.read(REPLY_MAX_BYTES))
    except urllib.error.HTTPError as error:
        answer = None
        with contextlib.suppress(OSError):
            answer = _json_or_none(error.read(REPLY_MAX_BYTES))
        message = _render_failure(answer)
        if message is not None:
            raise LabelNotRendered(message) from None
        raise
    if not isinstance(job, dict):
        return "?"
    if job.get("state") == "failed" and (message := _render_failure(job)) is not None:
        raise LabelNotRendered(message)
    return str(job.get("state"))


ROLE_RULE = (
    "media gilt nur für Etiketten ohne eigenes Papier; aus der App bringt jede Vorlage ihr Papier mit."
)
LABEL_NOT_RENDERED = (
    "nicht gedruckt, das Testetikett passt nicht auf die eingetragene Rolle ({reason}). Es nimmt media aus der "
    "Konfiguration; aus der App bringt jede Vorlage ihr Papier mit."
)


def _paper_text(paper: Mapping[str, Any]) -> str:
    """Eine gemeldete Rolle, die der Katalog nicht kennt, nach Art und Maßen."""
    width, length = paper.get("width_mm"), paper.get("length_mm")
    if not isinstance(width, int | float):
        return "unbekannt"
    if paper.get("kind") == "die_cut" and isinstance(length, int | float):
        return f"{width:g} × {length:g} mm gestanzt"
    return f"{width:g} mm endlos"


def role_check(first: Mapping[str, Any], config: ServiceConfig) -> Check:
    """Die eingelegte Rolle (``loaded`` in ``/v1/health``) neben der eingetragenen (``media``) des ersten
    Druckers (seit 0.8.0). Ein Hinweis, wenn sie sich unterscheiden; ein Fehler ist das nie."""
    from stowly_print import media

    configured = config.printers[0].media if config.printers else None
    spec = media.paper(configured)
    configured_text = (
        f'{spec.name if spec else configured} (media = "{configured}")' if configured else "keine"
    )
    loaded = first.get("loaded")
    loaded_id = None
    if isinstance(loaded, dict):
        loaded_id = loaded.get("id") if isinstance(loaded.get("id"), str) else None
        known = media.paper(loaded_id)
        loaded_text = known.name if known is not None else _paper_text(loaded)
    else:
        loaded_text = "unbekannt"
    differs = loaded_id is not None and configured is not None and loaded_id != configured
    return Check(
        "Rolle", True, f"eingelegt {loaded_text}, eingetragen {configured_text}. {ROLE_RULE}", note=differs
    )


def _expiry_checks(facts: CertificateFacts, *, ours: bool, now: datetime) -> list[Check]:
    """FEHLER, wenn das Zertifikat abgelaufen ist; ein Hinweis in den letzten ``WARN_DAYS`` Tagen."""
    remedy = (
        "Neu koppeln (Befehl aus der App) stellt ein neues aus."
        if ours
        else f"Ein neues einspielen: {CERT_COMMAND} --own ZERTIFIKAT SCHLÜSSEL"
    )
    if facts.expired(now):
        return [
            Check("Ablauf", False, f"Das Zertifikat ist abgelaufen ({expiry_text(facts, now)}). {remedy}")
        ]
    days = facts.days_left(now)
    if days is not None and days <= WARN_DAYS:
        return [
            Check("Ablauf", True, f"Das Zertifikat läuft bald ab ({expiry_text(facts, now)}). {remedy}", True)
        ]
    return []


def _stowly_https(listener: Listener, tls: Path, facts: CertificateFacts, now: datetime) -> Check:
    """Das Zertifikat vom letzten Koppeln: geprüft gegen ``ca.crt`` und die Adresse des eigenen WLANs."""
    ca = tls / "ca.crt"
    try:
        context = ssl.create_default_context(cafile=str(ca))
        # Python 3.13 prüft streng (VERIFY_X509_STRICT); daran scheiterte ein Zertifikat ohne Authority Key
        # Identifier. Dieselbe Prüfung muss mit 3.12 und 3.13 gleich ausgehen.
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        # Die Adresse des eigenen WLANs steht immer im Zertifikat von Stowly (Protokoll 11.8).
        reply = _get("127.0.0.1", listener.port, "/v1/health", context=context, server_name=AP_ADDRESS)
        if not isinstance(reply, dict) or reply.get("app") != "stowly-print":
            raise OSError("Antwort ist nicht vom Druckdienst")
    except (OSError, ValueError) as exc:
        return Check("HTTPS", False, f"HTTPS geht nicht ({exc}).")
    return Check(
        "HTTPS",
        True,
        f"Zertifikat von Stowly gilt (geprüft gegen {ca}), Ablauf {expiry_text(facts, now)}. Ob deine Geräte "
        "der CA von Stowly trauen, prüft der Selbsttest nicht.",
    )


def _coverage_check(facts: CertificateFacts, urls: Sequence[str] | None) -> Check:
    """Welche Adressen der App ein eigenes Zertifikat deckt. FEHLER nur, wenn es keine deckt."""
    if urls is None:
        return Check(
            "Adressen",
            True,
            "Welche Adressen die App nutzt, steht nicht in pairing.json; neu koppeln trägt sie ein.",
            True,
        )
    secure = secure_urls(urls)
    if not secure:
        return Check("Adressen", True, "Die App nennt keine Adresse des Pi über HTTPS.", True)
    covered = [url for url in secure if covers(facts, url)]
    missing = [url for url in secure if url not in covered]
    if not covered:
        named = ", ".join((*facts.addresses, *facts.names)) or "keine Adresse"
        return Check(
            "Adressen",
            False,
            f"Das Zertifikat deckt keine Adresse der App ({', '.join(secure)}); es nennt {named}.",
        )
    if missing:
        return Check(
            "Adressen", True, f"gedeckt: {', '.join(covered)}; nicht gedeckt: {', '.join(missing)}.", True
        )
    return Check("Adressen", True, f"gedeckt: {', '.join(covered)}.")


def _own_https(
    listener: Listener, facts: CertificateFacts, urls: Sequence[str] | None, now: datetime
) -> list[Check]:
    """Ein eigenes Zertifikat: nicht gegen die CA von Stowly, ohne 10.71.83.1. Verglichen wird, was der Dienst
    ausliefert, mit der Datei; dazu die Adressen der App."""
    assert listener.certificate is not None
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    peer: list[bytes] = []
    try:
        reply = _get("127.0.0.1", listener.port, "/v1/health", context=context, server_name=None, peer=peer)
        if not isinstance(reply, dict) or reply.get("app") != "stowly-print":
            raise OSError("Antwort ist nicht vom Druckdienst")
    except (OSError, ValueError) as exc:
        return [Check("HTTPS", False, f"HTTPS antwortet nicht ({exc}).")]
    issuer = facts.issuer or "unbekannt"
    checks = [
        Check(
            "HTTPS",
            True,
            f"eigenes Zertifikat {listener.certificate} (Aussteller {issuer}), Ablauf {expiry_text(facts, now)}. "
            "Ob deine Geräte seiner CA trauen, prüft der Selbsttest nicht.",
        )
    ]
    if not peer or peer[0] != first_certificate_der(listener.certificate):
        checks.append(
            Check(
                "Zertifikat",
                True,
                f"Der Dienst liefert ein anderes Zertifikat aus als {listener.certificate}. Nach einer Änderung: "
                "sudo systemctl restart stowly-print",
                True,
            )
        )
    checks.append(_coverage_check(facts, urls))
    return checks


def https_checks(
    listener: Listener, *, tls: Path, state: Mapping[str, Any] | None, now: datetime
) -> list[Check]:
    """HTTPS im Selbsttest. FEHLER gibt es nur, wenn HTTPS nicht antwortet, das Zertifikat abgelaufen ist oder ein
    eigenes keine Adresse der App deckt; alles andere sind Hinweise."""
    assert listener.certificate is not None and listener.key is not None
    try:
        check_pair(listener.certificate, listener.key)
        facts = read_facts(listener.certificate)
    except TlsProblem as exc:
        return [Check("HTTPS", False, f"HTTPS geht nicht: {exc}")]
    ours = from_last_pairing(listener.certificate, state)
    if ours:
        checks = [_stowly_https(listener, tls, facts, now)]
    else:
        checks = _own_https(listener, facts, app_urls(state), now)
    return checks + _expiry_checks(facts, ours=ours, now=now)


def selftest(
    config_path: Path = CONFIG,
    *,
    tls: Path = TLS_DIR,
    state: Path | None = None,
    test_print: bool = True,
    tries: int = 20,
    sleep: Callable[[float], None] = time.sleep,
    hostname: str | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> list[Check]:
    """HTTP, HTTPS, die eingelegte Rolle und ein Testetikett, wenn der erste Drucker bereit ist.

    HTTPS mit dem Zertifikat vom letzten Koppeln prüft er gegen ``ca.crt``. Mit einem eigenen (seit 0.8.0)
    vergleicht er das ausgelieferte mit der Datei und prüft die Adressen der App aus ``pairing.json``
    (``state``, Vorgabe: neben der Konfiguration); dazu kommt bei beiden der Ablauf.
    """
    try:
        config = load_config(config_path)
    except ConfigurationError as exc:
        return [Check("Konfiguration", False, str(exc))]
    checks: list[Check] = []
    health: Any = None
    if config.http is None:
        checks.append(Check("HTTP", False, "In der Konfiguration ist kein HTTP-Zugang eingeschaltet."))
    else:
        try:
            health = _wait_for_http(config.http.port, config.token, tries=tries, sleep=sleep)
            checks.append(
                Check("HTTP", True, f"http://127.0.0.1:{config.http.port}/v1/health: {health.get('version')}")
            )
        except (OSError, ValueError) as exc:
            checks.append(Check("HTTP", False, f"http://127.0.0.1:{config.http.port}/v1/health: {exc}"))

    https = config.https
    if https is None or https.certificate is None or https.key is None:
        checks.append(Check("HTTPS", False, "In der Konfiguration ist kein HTTPS-Zugang eingeschaltet."))
    else:
        recorded = read_state(state if state is not None else config_path.parent / STATE.name)
        checks += https_checks(https, tls=tls, state=recorded, now=now())

    printers = health.get("printers") if isinstance(health, dict) else None
    first = printers[0] if isinstance(printers, list) and printers and isinstance(printers[0], dict) else {}
    if first:
        checks.append(role_check(first, config))
    if not test_print:
        checks.append(Check("Testetikett", True, "übersprungen (--no-test-print)"))
    elif config.http is not None and isinstance(health, dict):
        status = first.get("status") if isinstance(first.get("status"), dict) else {}
        if status.get("ready") is True:
            try:
                outcome = _print_test_label(config.http.port, config.token, pi_hostname(hostname))
                checks.append(Check("Testetikett", outcome in ("printed", "sent"), f"Auftrag: {outcome}"))
            except LabelNotRendered as exc:
                checks.append(Check("Testetikett", True, LABEL_NOT_RENDERED.format(reason=exc), True))
            except (OSError, ValueError, PairingError) as exc:
                checks.append(Check("Testetikett", False, f"Druck ging nicht ({exc})."))
        else:
            errors = ", ".join(str(error) for error in status.get("errors") or []) or "nicht bereit"
            checks.append(Check("Testetikett", True, f"übersprungen: Drucker meldet {errors}"))
    return checks
