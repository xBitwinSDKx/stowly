"""Das eigene WLAN des Pi (seit 0.8.0; docs/plan-0.8.md, Teil 4): Adresse und Netz, die Dateien für hostapd
und dnsmasq, und alles, was der Helfer ``pi/network.sh`` als root liest und schreibt.

**Gleiche Adresse (Wunsch 8).** Im eigenen WLAN behält der Pi die Adresse, für die sein Zertifikat gilt: die
private IPv4 aus dem Zertifikat, das der Druckdienst benutzt (``[https] certificate``), außer 10.71.83.1.
Stehen mehrere darin, gilt die, die die Schnittstelle gerade hat, sonst die vom letzten Wechsel, sonst die
erste. Das Netz ist klein, /28 um diese Adresse, bei Randlage größer; so stört ein VPN ins Heimnetz auf dem
Handy nicht. Ohne Zertifikat oder mit einem nur für 10.71.83.1 gilt 10.71.83.1/24 wie bis 0.7.x, und
``--address`` beim Einrichten geht immer vor. Die Rechnung läuft bei jedem Wechsel neu, denn nach neuem
Koppeln kann die Adresse anders sein. Die Handys bekommen per DHCP Adressen aus dem Netz, nie die des Pi. Der
Pi nennt sich als Router, hat aber kein DNS und leitet nichts weiter. Hat eine andere Schnittstelle (etwa
eth0) eine Adresse im selben Netz, bricht der Wechsel ab. Ein eigenes WLAN aus 0.7.x behält deshalb bei der
Übernahme 10.71.83.1/24 als feste Adresse, wenn eine andere Schnittstelle (etwa ein Netzwerkkabel) im Heimnetz
hängt: Koppelt der Pi über sie, steht ihre Adresse vorn im Zertifikat.

**Dateien.** Dauerhaft sind nur zwei, beide unter ``/etc/stowly-print``: das Eingerichtete
(``access-point.conf``: Name, Passwort, Kanal, Land; nur für root lesbar; schreibt ``network.sh`` auf einen
Auftrag aus Stowly, seit 0.9.0, oder ``access-point.sh``) und Modus samt Reichweite (``network.conf``; schreibt
``network.sh``). Fehlt diese oder ist sie kaputt, gilt das Heim-WLAN. Alles andere entsteht beim Wechsel unter
``/run/stowly-network``.

**Aufruf.** Nur Standardbibliothek. ``pi/network.sh`` und ``pi/access-point.sh`` rufen es mit dem Python
des venv auf, immer mit ``-P``::

    ip -j -4 addr | python -P -m stowly_print.access_point plan --config TOML --setup DATEI [--out ORDNER]
    ip -j -4 addr | python -P -m stowly_print.access_point migrate --config TOML --hostapd DATEI --out DATEI
    python -P -m stowly_print.access_point take-request DATEI --owner-uid UID [--setup DATEI --new DATEI]
    python -P -m stowly_print.access_point store-setup write|remove --new DATEI --to NETWORK_CONF ACCESS_POINT_CONF
    python -P -m stowly_print.access_point state DATEI --mode own --switching 0 …

Das Passwort kommt nur über die Standardeingabe (``write-setup``) oder in einem Auftrag zum Einrichten
(``take-request``) herein und geht nur in Dateien hinaus, die root allein lesen darf: ``access-point.conf``, ihre
Vorstufe ``--new`` und die für hostapd. In keinem Argument, keiner Ausgabe, keinem Zustand und keinem Log steht es.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import json
import os
import re
import shutil
import ssl
import stat
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from pathlib import Path
from typing import Any

from stowly_print.model import NetworkMode, NetworkSetup, RadioPower
from stowly_print.network import (
    CHANNELS,
    COUNTRY,
    ERRORS,
    INTERFACE,
    INTERFACE_NAME,
    MAX_SETUP_BYTES,
    SETUP_FIELDS,
    TXPOWER,
    HelperState,
    SetupOrder,
    error_sentence,
    parse_order,
    parse_state,
    printable_ascii,
    state_dict,
)

# --- Orte am Pi --------------------------------------------------------------------------------------

CONFIG = Path("/etc/stowly-print/stowly-print.toml")
SETUP = Path("/etc/stowly-print/access-point.conf")
SAVED = Path("/etc/stowly-print/network.conf")
RUN_DIR = Path("/run/stowly-network")

# --- Adressen ----------------------------------------------------------------------------------------

# Die Adresse des eigenen WLANs bis 0.7.x. Sie steht weiter im Zertifikat von Stowly, für eingerichtete Pi;
# als Adresse aus dem Zertifikat zählt sie nie (dafür gibt es den Rückfall).
AP_ADDRESS = IPv4Address("10.71.83.1")
FALLBACK = IPv4Interface("10.71.83.1/24")
# Privat heißt hier: RFC 1918. 100.64.0.0/10 (etwa ein VPN) taugt nicht fürs eigene WLAN.
PRIVATE = tuple(IPv4Network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
SMALL_PREFIX = 28
# Größer wird das Netz bei Randlage nie, und so groß darf auch --address sein.
LARGEST_PREFIX = 16
SMALLEST_PREFIX = 29
# Bereich für die Handys wie bis 0.7.x: ab dem 49. Host (in kleinen Netzen ab einem Viertel), bis zu 101.
DHCP_OFFSET = 48
DHCP_COUNT = 101
DHCP_LEASE = "12h"

EXIT_NOT_SET_UP = 3
EXIT_CONFLICT = 4
EXIT_MISSING = 2

HOW_TO_SET_UP = "in Stowly beim Drucker unter „WLAN des Pi …“ oder mit access-point.sh"


class SetupError(ValueError):
    """Das Eingerichtete ist unbrauchbar; die Meldung sagt, was."""


class RequestError(ValueError):
    """Der Auftrag ist ungültig; die Meldung ist ein kurzer Grund fürs Journal, nie sein Inhalt."""


# --- Schreiben -----------------------------------------------------------------------------------------


def _sync_directory(folder: Path) -> None:
    """Damit das Umbenennen einen Stromausfall übersteht (nur POSIX)."""
    flags = getattr(os, "O_DIRECTORY", None)
    if flags is None:
        return
    with contextlib.suppress(OSError):
        descriptor = os.open(folder, os.O_RDONLY | flags)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def write_atomic(path: Path, text: str, mode: int) -> None:
    """Schreibt ``text`` ganz oder gar nicht: in eine neue Datei daneben, auf die Karte, dann umbenannt. Die
    Rechte gelten von Anfang an; ein Verweis unter dem Zwischennamen wird nie verfolgt."""
    path = Path(path)
    partial = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    with contextlib.suppress(FileNotFoundError):
        partial.unlink()
    descriptor = os.open(partial, flags, mode)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            if hasattr(os, "fchmod"):
                os.fchmod(handle.fileno(), mode)  # die umask soll nichts wegnehmen
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(partial, path)
    except BaseException:
        with contextlib.suppress(OSError):
            partial.unlink()
        raise
    _sync_directory(path.parent)


# --- Adresse und Netz ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    """Adresse des Pi im eigenen WLAN, sein Netz und der Bereich für die Handys."""

    interface: str
    address: IPv4Interface
    start: IPv4Address
    end: IPv4Address
    source: str  # "address" (--address), "certificate" oder "fallback"

    @property
    def network(self) -> IPv4Network:
        return self.address.network

    def line(self) -> str:
        """Eine Zeile für die Skripte: Schnittstelle, Adresse, Präfix, Bereich, Herkunft."""
        return f"{self.interface} {self.address.ip} {self.network.prefixlen} {self.start} {self.end} {self.source}"


def is_private(address: IPv4Address) -> bool:
    return any(address in network for network in PRIVATE)


def small_network(address: IPv4Address) -> IPv4Network | None:
    """/28 um die Adresse; liegt sie dort am Rand (Netz- oder Rundrufadresse), das nächstgrößere Netz, in dem sie
    ein gewöhnlicher Host ist. ``None``, wenn es das bis /16 nicht gibt."""
    for prefix in range(SMALL_PREFIX, LARGEST_PREFIX - 1, -1):
        network = IPv4Network((address, prefix), strict=False)
        if address not in (network.network_address, network.broadcast_address):
            return network
    return None


def dhcp_range(network: IPv4Network, address: IPv4Address) -> tuple[IPv4Address, IPv4Address]:
    """Der Bereich für die Handys: wie bis 0.7.x ab dem 49. Host (in kleinen Netzen ab einem Viertel) bis zu
    101 Adressen. Läge die Adresse des Pi darin, die größere Seite neben ihr. Wirft ``ValueError``, wenn das Netz
    neben dem Pi keine vier Adressen hat."""
    others = [host for host in network.hosts() if host != address]
    if len(others) < 4:
        raise ValueError(f"Das Netz {network} ist zu klein.")
    first = min(DHCP_OFFSET, len(others) // 4)
    last = min(len(others) - 1, first + DHCP_COUNT - 1)
    start, end = others[first], others[last]
    if start <= address <= end:
        below = [host for host in others if host < address]
        above = [host for host in others if host > address]
        side = above[:DHCP_COUNT] if len(above) >= len(below) else below[-DHCP_COUNT:]
        start, end = side[0], side[-1]
    return start, end


def parse_override(text: str) -> IPv4Interface:
    """``--address``: eine private IPv4 mit Präfix /16 bis /29 und mindestens vier weiteren Adressen im Netz.
    Wirft ``ValueError`` mit einem deutschen Satz."""
    try:
        interface = IPv4Interface(text.strip())
    except ValueError:
        raise ValueError(f"{text}: keine IPv4-Adresse mit Präfix, erwartet etwa 10.71.83.1/24.") from None
    if "/" not in text:
        raise ValueError(f"{text}: Das Präfix fehlt, erwartet etwa 10.71.83.1/24.")
    network = interface.network
    if not LARGEST_PREFIX <= network.prefixlen <= SMALLEST_PREFIX or not is_private(interface.ip):
        raise ValueError(f"{text}: erwartet eine private Adresse mit Präfix /16 bis /29.")
    if interface.ip in (network.network_address, network.broadcast_address):
        raise ValueError(f"{text}: Das ist die Netz- oder Rundrufadresse.")
    try:
        dhcp_range(network, interface.ip)
    except ValueError:
        raise ValueError(f"{text}: Das Netz ist zu klein.") from None
    return interface


def candidates(addresses: Iterable[IPv4Address]) -> list[IPv4Address]:
    """Die Adressen aus dem Zertifikat, die fürs eigene WLAN taugen, in ihrer Reihenfolge."""
    result: list[IPv4Address] = []
    for address in addresses:
        if (
            address != AP_ADDRESS
            and is_private(address)
            and small_network(address) is not None
            and address not in result
        ):
            result.append(address)
    return result


def make_plan(
    *,
    interface: str,
    override: IPv4Interface | None,
    certificate: Sequence[IPv4Address],
    current: Sequence[IPv4Address] = (),
    hint: IPv4Address | None = None,
) -> Plan:
    """Adresse, Netz und Bereich für den Wechsel ins eigene WLAN.

    ``certificate``: die IPv4-Adressen aus dem Zertifikat, in ihrer Reihenfolge; ``current``: die Adressen der
    Schnittstelle gerade; ``hint``: die Adresse vom letzten Wechsel (aus ``network.conf``). Beim Start hat die
    Schnittstelle noch keine Adresse; dann hält ``hint`` die Wahl über Neustarts gleich."""
    if override is not None:
        start, end = dhcp_range(override.network, override.ip)
        return Plan(interface, override, start, end, "address")
    usable = candidates(certificate)
    chosen = next((address for address in usable if address in current), None)
    if chosen is None and hint is not None and hint in usable:
        chosen = hint
    if chosen is None and usable:
        chosen = usable[0]
    if chosen is None:
        start, end = dhcp_range(FALLBACK.network, FALLBACK.ip)
        return Plan(interface, FALLBACK, start, end, "fallback")
    network = small_network(chosen)
    assert network is not None  # candidates() nimmt nur solche
    start, end = dhcp_range(network, chosen)
    return Plan(interface, IPv4Interface((chosen, network.prefixlen)), start, end, "certificate")


def parse_interfaces(text: str) -> dict[str, list[IPv4Interface]]:
    """Die IPv4-Adressen je Schnittstelle aus ``ip -j -4 addr``; leer, wenn die Ausgabe nicht taugt."""
    try:
        raw = json.loads(text) if text.strip() else []
    except ValueError:
        return {}
    result: dict[str, list[IPv4Interface]] = {}
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("ifname"), str):
            continue
        found = result.setdefault(entry["ifname"], [])
        infos = entry.get("addr_info")
        for info in infos if isinstance(infos, list) else []:
            if not isinstance(info, dict) or info.get("family") != "inet":
                continue
            local, prefix = info.get("local"), info.get("prefixlen")
            if not isinstance(local, str) or isinstance(prefix, bool) or not isinstance(prefix, int):
                continue
            with contextlib.suppress(ValueError):
                found.append(IPv4Interface(f"{local}/{prefix}"))
    return result


def conflicts(plan: Plan, interfaces: dict[str, list[IPv4Interface]]) -> list[tuple[str, IPv4Interface]]:
    """Adressen anderer Schnittstellen im Netz des eigenen WLANs. Dann wüsste der Pi nicht, wohin seine
    Antworten gehen; der Wechsel bricht ab."""
    found = []
    for name, addresses in sorted(interfaces.items()):
        if name in (plan.interface, "lo"):
            continue
        for address in addresses:
            if address.network.overlaps(plan.network):
                found.append((name, address))
    return found


# --- Zertifikat -----------------------------------------------------------------------------------------


def certificate_path(config: Path) -> Path | None:
    """``[https] certificate`` aus der Konfiguration des Druckdienstes (relativ: ab ihrem Ordner, wie
    ``stowly_print.config``); ``None`` ohne ``[https]`` oder wenn die Datei nicht lesbar ist. Der Rest der
    Konfiguration zählt hier nicht: Ein Fehler bei einem Drucker soll das WLAN nicht aufhalten."""
    try:
        raw = tomllib.loads(Path(config).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    https = raw.get("https")
    value = https.get("certificate") if isinstance(https, dict) else None
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value.strip()).expanduser()
    return path if path.is_absolute() else Path(config).resolve().parent / path


_SAN_IP = re.compile(r"IP Address:([0-9.]+)\b")


def _addresses_from(entries: Iterable[str]) -> list[IPv4Address]:
    result = []
    for entry in entries:
        with contextlib.suppress(ValueError):
            result.append(IPv4Address(entry.strip()))
    return result


# Der Decoder, den CPython für seine eigenen Tests mitbringt (ssl._ssl._test_decode_cert). Er ist nicht
# öffentlich; fehlt er einmal, bleibt ``openssl x509``.
DECODE_CERT: Callable[[str], Any] | None = getattr(getattr(ssl, "_ssl", None), "_test_decode_cert", None)


def certificate_addresses(
    path: Path,
    *,
    decode: Callable[[str], Any] | None = DECODE_CERT,
    openssl: str = "openssl",
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> list[IPv4Address]:
    """Die IPv4-Adressen aus ``subjectAltName`` des (ersten) Zertifikats der Datei, in ihrer Reihenfolge; leer,
    wenn sie fehlt oder unlesbar ist. Ohne neue Abhängigkeit: erst der Decoder von CPython, sonst
    ``openssl x509``."""
    if decode is not None:
        try:
            decoded = decode(str(path))
        except (OSError, ssl.SSLError, ValueError):
            decoded = None
        if isinstance(decoded, dict):
            names = decoded.get("subjectAltName") or ()
            return _addresses_from(value for kind, value in names if kind == "IP Address")
    try:
        result = run(
            [openssl, "x509", "-in", str(path), "-noout", "-ext", "subjectAltName"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    return _addresses_from(_SAN_IP.findall(result.stdout))


# --- Das Eingerichtete ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Setup:
    """Das eigene WLAN, wie es eingerichtet ist (``access-point.conf``)."""

    ssid: str
    password: str
    country: str = "DE"
    channel: int = 6
    hidden: bool = False
    interface: str = INTERFACE
    address: IPv4Interface | None = None  # --address; None = die Adresse aus dem Zertifikat

    def __repr__(self) -> str:  # das Passwort nie in einer Meldung
        return f"Setup(ssid={self.ssid!r}, interface={self.interface!r})"


SETUP_KEYS = ("ssid", "password", "country", "channel", "hidden", "interface", "address")


def check_setup(setup: Setup) -> Setup:
    """Prüft wie ``access-point.sh``; wirft ``SetupError``."""
    if not printable_ascii(setup.ssid, 1, 32):
        raise SetupError("Der Name des WLANs muss 1 bis 32 druckbare ASCII-Zeichen haben.")
    if not printable_ascii(setup.password, 8, 63):
        raise SetupError("Das Passwort muss 8 bis 63 druckbare ASCII-Zeichen haben.")
    if not COUNTRY.fullmatch(setup.country):
        raise SetupError("Das Land muss aus zwei Großbuchstaben bestehen, etwa DE.")
    if isinstance(setup.channel, bool) or not isinstance(setup.channel, int) or setup.channel not in CHANNELS:
        raise SetupError("Der Kanal muss 1 bis 13 sein.")
    if not INTERFACE_NAME.fullmatch(setup.interface):
        raise SetupError("Die Schnittstelle hat keinen gültigen Namen.")
    if setup.address is not None:
        try:
            parse_override(str(setup.address))
        except ValueError as exc:
            raise SetupError(str(exc)) from None
    return setup


def setup_text(setup: Setup) -> str:
    check_setup(setup)
    return "\n".join(
        [
            "# Stowly: eigenes WLAN des Druckers. Enthält das WLAN-Passwort, nur für root lesbar.",
            f"# Ändern: {HOW_TO_SET_UP}.",
            f"ssid={setup.ssid}",
            f"password={setup.password}",
            f"country={setup.country}",
            f"channel={setup.channel}",
            f"hidden={1 if setup.hidden else 0}",
            f"interface={setup.interface}",
            f"address={setup.address if setup.address is not None else ''}",
            "",
        ]
    )


def parse_setup(text: str) -> Setup:
    """Liest ``access-point.conf`` streng; wirft ``SetupError``."""
    values: dict[str, str] = {}
    for line in text.split("\n"):
        if not line or line.startswith("#"):
            continue
        key, equals, value = line.partition("=")
        if not equals or key not in SETUP_KEYS or key in values:
            raise SetupError("Die Datei des eigenen WLANs ist kaputt.")
        values[key] = value
    missing = [key for key in SETUP_KEYS if key not in values and key != "address"]
    if missing:
        raise SetupError(f"In der Datei des eigenen WLANs fehlt {missing[0]}.")
    if values["channel"] not in {str(number) for number in CHANNELS} or values["hidden"] not in ("0", "1"):
        raise SetupError("Kanal oder hidden in der Datei des eigenen WLANs taugen nicht.")
    address = values.get("address", "")
    try:
        override = parse_override(address) if address else None
    except ValueError as exc:
        raise SetupError(str(exc)) from None
    return check_setup(
        Setup(
            ssid=values["ssid"],
            password=values["password"],
            country=values["country"],
            channel=int(values["channel"]),
            hidden=values["hidden"] == "1",
            interface=values["interface"],
            address=override,
        )
    )


def read_setup(path: Path) -> Setup | None:
    """``None``, wenn das eigene WLAN nicht eingerichtet ist (oder die Datei nicht taugt)."""
    try:
        return parse_setup(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, SetupError):
        return None


def merge_setup(before: Setup | None, wanted: NetworkSetup) -> Setup:
    """Die neue Einrichtung nach einem Auftrag aus Stowly. Was er nicht nennt, bleibt; so auch ``hidden``, die
    Schnittstelle und die feste Adresse, die nur ``access-point.sh`` kennt. Wirft ``SetupError``."""
    named = {key: value for key in SETUP_FIELDS if (value := getattr(wanted, key)) is not None}
    if before is not None:
        return check_setup(replace(before, **named))
    if wanted.ssid is None or wanted.password is None:
        raise SetupError(
            "Eine brauchbare Einrichtung gibt es noch nicht; dafür fehlt der Name oder das Passwort."
        )
    return check_setup(Setup(**named))


def setup_from_07(hostapd: str, address_unit: str | None) -> Setup:
    """Ein eigenes WLAN aus 0.7.x: ``/etc/hostapd/hostapd.conf`` und die Unit mit der festen Adresse, beide
    von access-point.sh geschrieben. 10.71.83.1/24 war dort die Vorgabe und wird keine feste Adresse (außer bei
    einem Konflikt, ``migration_conflict``); eine andere (``--address``) bleibt. Wirft ``SetupError``."""
    if "geschrieben von pi/access-point.sh" not in hostapd:
        raise SetupError("Diese hostapd.conf stammt nicht von access-point.sh.")
    values: dict[str, str] = {}
    for line in hostapd.split("\n"):
        if line and not line.startswith("#"):
            key, equals, value = line.partition("=")
            if equals:
                values.setdefault(key, value)
    override = None
    if address_unit:
        found = re.search(r"ip address replace (\S+) dev ", address_unit)
        if found and found.group(1) != str(FALLBACK):
            try:
                override = parse_override(found.group(1))
            except ValueError as exc:
                raise SetupError(str(exc)) from None
    try:
        channel = int(values.get("channel", ""))
    except ValueError:
        raise SetupError("Der Kanal in hostapd.conf taugt nicht.") from None
    return check_setup(
        Setup(
            ssid=values.get("ssid", ""),
            password=values.get("wpa_passphrase", ""),
            country=values.get("country_code", ""),
            channel=channel,
            hidden=values.get("ignore_broadcast_ssid", "0") == "1",
            interface=values.get("interface", INTERFACE),
            address=override,
        )
    )


def migration_conflict(
    setup: Setup,
    *,
    certificate: Sequence[IPv4Address],
    interfaces: dict[str, list[IPv4Interface]],
) -> str | None:
    """Für die Übernahme aus 0.7.x: Bis dahin lief das eigene WLAN unter 10.71.83.1/24, auch neben einem
    Netzwerkkabel im Heimnetz. Ohne feste Adresse nimmt es ab dem nächsten Start die aus dem Zertifikat. Läge
    deren Netz an einer anderen Schnittstelle (``interfaces``, aus ``ip -j -4 addr``), bräche jeder Wechsel ab
    (``own_conflict``), und der Pi bliebe nach dem nächsten Neustart im Heim-WLAN. Dann liefert sie den Grund
    als Satzteil, und die Übernahme behält 10.71.83.1/24 als feste Adresse. ``None``, wenn die Adresse ohnehin
    fest ist oder es keinen Konflikt gäbe.

    Das Zertifikat von jetzt reicht dafür nicht: install.sh übernimmt vor dem Koppeln, und solange das eigene
    WLAN aus 0.7.x sendet, koppelt der Pi über eine andere Schnittstelle. Deren Adresse steht danach vorn im
    Zertifikat (``pairing.pi_addresses``), und das Netz um sie überschneidet sich immer mit ihrem. Also zählt
    auch jede andere Schnittstelle mit einer Adresse, die fürs eigene WLAN taugte."""
    if setup.address is not None:
        return None
    current = [address.ip for address in interfaces.get(setup.interface, [])]
    plan = make_plan(interface=setup.interface, override=None, certificate=certificate, current=current)
    clashes = conflicts(plan, interfaces) if plan.source == "certificate" else []
    if clashes:
        return f"{clashes[0][0]} liegt im selben Netz wie {plan.address.ip} aus dem Zertifikat"
    for name, addresses in sorted(interfaces.items()):
        if name in (setup.interface, "lo"):
            continue
        for address in addresses:
            if candidates([address.ip]):
                return f"{name} hängt mit {address} im Heimnetz"
    return None


# --- Modus und Reichweite: die eine dauerhafte Datei ------------------------------------------------------


@dataclass(frozen=True)
class Saved:
    """``network.conf``: Modus und Reichweite, dazu die Adresse vom letzten Wechsel ins eigene WLAN."""

    mode: NetworkMode = NetworkMode.HOME
    power: RadioPower = RadioPower.NORMAL
    address: IPv4Address | None = None


def saved_text(saved: Saved) -> str:
    lines = [
        "# Stowly: WLAN des Druckers, geschrieben von pi/network.sh (seit 0.8.0). Fehlt die Datei oder ist sie",
        "# kaputt, gilt das Heim-WLAN. Ändern: sudo bash /opt/stowly-print/pi/network.sh home|own|power …",
        f"mode={saved.mode.value}",
        f"power={saved.power.value}",
    ]
    if saved.address is not None:
        lines.append(f"address={saved.address}")
    return "\n".join(lines) + "\n"


def parse_saved(text: str) -> Saved:
    """Streng: Jede Zeile muss stimmen, sonst ``ValueError`` (und es gilt das Heim-WLAN)."""
    values: dict[str, str] = {}
    for line in text.split("\n"):
        if not line or line.startswith("#"):
            continue
        key, equals, value = line.partition("=")
        if not equals or key not in ("mode", "power", "address") or key in values:
            raise ValueError("kaputt")
        values[key] = value
    if "mode" not in values:
        raise ValueError("ohne Modus")
    return Saved(
        mode=NetworkMode(values["mode"]),
        power=RadioPower(values.get("power", RadioPower.NORMAL.value)),
        address=IPv4Address(values["address"]) if values.get("address") else None,
    )


def read_saved(path: Path) -> Saved:
    try:
        return parse_saved(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return Saved()


# --- Auftrag ----------------------------------------------------------------------------------------------


def _remove(path: Path) -> bool:
    """Entfernt, was unter dem Namen des Auftrags liegt. Bliebe etwas (dann ``False``), startete die Pfad-Unit den
    Helfer gleich wieder, ohne Ende. Ein Verzeichnis nur mit dem Löschen, das Verweisen nie folgt."""
    try:
        os.unlink(path)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        pass  # ein Verzeichnis (IsADirectoryError, unter macOS PermissionError)
    if shutil.rmtree.avoids_symlink_attacks:
        shutil.rmtree(path, ignore_errors=True)
    else:
        with contextlib.suppress(OSError):
            os.rmdir(path)
    return not os.path.lexists(path)


def take_request(path: Path, *, owner_uid: int) -> tuple[NetworkMode | None, RadioPower | None] | SetupOrder:
    """Holt den Auftrag ab, zum Umschalten oder zum Einrichten, und löscht ihn sofort, gültig oder nicht.

    Er liegt in einem Verzeichnis, das dem Dienst gehört; was immer dort liegt, kann also von ihm stammen.
    Deshalb: öffnen, ohne einem Verweis zu folgen (``O_NOFOLLOW``) und ohne an einer FIFO zu hängen
    (``O_NONBLOCK``), dann auf der offenen Datei prüfen: gewöhnliche Datei, ein Name, Eigentümer der Dienst,
    höchstens 256 Byte. Wirft ``FileNotFoundError``, wenn keiner da ist, und ``RequestError``."""
    path = Path(path)
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    if not hasattr(os, "O_NOFOLLOW") and path.is_symlink():  # nur ohne O_NOFOLLOW (Windows)
        _remove(path)
        raise RequestError("ein Verweis")
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        raise
    except OSError as exc:
        _remove(path)
        raise RequestError("ein Verweis" if exc.errno == errno.ELOOP else "nicht lesbar") from None
    data = b""
    try:
        info = os.fstat(descriptor)
        if stat.S_ISREG(info.st_mode) and info.st_size <= MAX_SETUP_BYTES:
            while len(data) <= MAX_SETUP_BYTES:
                chunk = os.read(descriptor, MAX_SETUP_BYTES + 1 - len(data))
                if not chunk:
                    break
                data += chunk
    finally:
        os.close(descriptor)
        removed = _remove(path)
    if not removed:
        # Ausgeführt käme er sofort wieder an die Reihe, und noch einmal, ohne Ende.
        raise RequestError("ließ sich nicht löschen")
    if not stat.S_ISREG(info.st_mode):
        raise RequestError("keine gewöhnliche Datei")
    if info.st_uid != owner_uid:
        raise RequestError("fremder Eigentümer")
    if info.st_nlink != 1:
        raise RequestError("mehr als ein Name")
    if info.st_size > MAX_SETUP_BYTES or len(data) > MAX_SETUP_BYTES:
        raise RequestError("zu groß")
    try:
        return parse_order(data)
    except ValueError as exc:
        raise RequestError(str(exc)) from None


# --- Dateien für hostapd und dnsmasq ----------------------------------------------------------------------


def hostapd_conf(setup: Setup) -> str:
    """WPA2 (CCMP) wie bis 0.7.x. Enthält das Passwort: nur für root (0600)."""
    return "\n".join(
        [
            "# Stowly: eigenes WLAN, geschrieben von pi/network.sh; verfällt mit dem Neustart.",
            f"interface={setup.interface}",
            "driver=nl80211",
            f"ssid={setup.ssid}",
            "utf8_ssid=0",
            f"country_code={setup.country}",
            "ieee80211d=1",
            "hw_mode=g",
            f"channel={setup.channel}",
            "wmm_enabled=1",
            "auth_algs=1",
            f"ignore_broadcast_ssid={1 if setup.hidden else 0}",
            "wpa=2",
            "wpa_key_mgmt=WPA-PSK",
            "wpa_pairwise=CCMP",
            "rsn_pairwise=CCMP",
            f"wpa_passphrase={setup.password}",
            "",
        ]
    )


def dnsmasq_conf(plan: Plan, run_dir: Path) -> str:
    """Nur DHCP, nur an der Schnittstelle des eigenen WLANs."""
    return "\n".join(
        [
            "# Stowly: DHCP im eigenen WLAN, geschrieben von pi/network.sh; verfällt mit dem Neustart.",
            "# Kein DNS (port=0): Namen werden weder aufgelöst noch umgebogen. Die Handys sprechen den Pi über",
            "# seine Adresse an. bind-interfaces: dnsmasq hört nur hier, nie im Heim-WLAN.",
            "port=0",
            f"interface={plan.interface}",
            "bind-interfaces",
            "dhcp-authoritative",
            f"dhcp-range={plan.start},{plan.end},{plan.network.netmask},{DHCP_LEASE}",
            "# Der Pi nennt sich als Router, leitet aber nichts weiter (kein vorgetäuschtes Internet).",
            f"dhcp-option=option:router,{plan.address.ip}",
            f"dhcp-leasefile={Path(run_dir) / 'dnsmasq.leases'}",
            f"pid-file={Path(run_dir) / 'dnsmasq.pid'}",
            "",
        ]
    )


# --- Zustand ----------------------------------------------------------------------------------------------


def build_state(
    *,
    mode: NetworkMode,
    switching: bool,
    error: str | None,
    power: RadioPower,
    interface: str,
    address: str | None,
    txpower: str | None,
    setup: Setup | None,
    saved: Saved,
    from_07: bool = False,
    clock: Callable[[], float] = time.monotonic,
) -> HelperState:
    """Der Zustand für ``info()``. ``saved`` ist ``network.conf`` auf der Karte (mit Schreibschutz die untere
    Ebene): Was dort steht, gilt nach Strom aus und an; ohne Eingerichtetes dort aber das Heim-WLAN. Außer
    ``from_07``: Das eigene WLAN aus 0.7.x ist nicht übernommen und startet bei jedem Start von selbst wieder."""
    if error is not None and error not in ERRORS:
        raise ValueError(f"unbekannter Fehler {error}")
    if setup is not None:
        after_restart = saved.mode
    else:
        after_restart = NetworkMode.OWN if from_07 else NetworkMode.HOME
    return HelperState(
        mode=mode,
        interface=interface,
        address=address,
        own_ssid=setup.ssid if setup is not None else None,
        power=power,
        switching=switching,
        since=clock() if switching else None,
        persistent=(after_restart, saved.power) == (mode, power),
        error=error,
        txpower=txpower,
    )


def read_state(path: Path) -> HelperState | None:
    try:
        return parse_state(json.loads(Path(path).read_bytes()))
    except (OSError, ValueError):
        return None


POWER_WORDS = {RadioPower.NORMAL: "normal", RadioPower.MEDIUM: "mittel", RadioPower.LOW: "gering"}


def describe(state: HelperState | None, saved: Saved, *, short: bool = False) -> list[str]:
    """Der Zustand in Sätzen, für ``network.sh status`` und ``overlay.sh status``."""
    if state is None:
        return ["WLAN: unbekannt (der WLAN-Helfer lief seit dem Start noch nicht)"]
    if state.mode is NetworkMode.HOME:
        where = "Heim-WLAN"
    else:
        where = f"eigenes WLAN „{state.own_ssid}“" if state.own_ssid else "eigenes WLAN"
    lasting = "gilt auch nach Strom aus und an" if state.persistent else "gilt nur bis zum Ausschalten"
    first = f"WLAN: {where}, {lasting}" + (" (Wechsel läuft)" if state.switching else "")
    if short:
        return [first]
    effective = f", wirksam laut iw: {state.txpower} dBm" if state.txpower else ""
    if state.own_ssid:
        own = f"„{state.own_ssid}“ eingerichtet"
    elif state.mode is NetworkMode.OWN:
        # Es läuft, ohne eingerichtet zu sein: meist das alte eigene WLAN aus 0.7.x, dessen Übernahme scheiterte.
        own = (
            "läuft, aber nicht mit access-point.sh eingerichtet (etwa aus 0.7.x); umschalten geht erst danach"
        )
    else:
        own = f"nicht eingerichtet ({HOW_TO_SET_UP})"
    lines = [
        first,
        f"Adresse an {state.interface}: {state.address or 'keine'}",
        f"Reichweite im eigenen WLAN: {POWER_WORDS[state.power]}{effective}",
        f"Eigenes WLAN: {own}",
        f"Gespeichert: {'eigenes WLAN' if saved.mode is NetworkMode.OWN else 'Heim-WLAN'}, "
        f"Reichweite {POWER_WORDS[saved.power]}",
    ]
    if state.error is not None:
        lines.append(f"Letzter Fehler: {error_sentence(state.error)}")
    return lines


# --- Aufruf aus den Skripten ------------------------------------------------------------------------------


def _fail(message: str, code: int = 1) -> int:
    print(f"FEHLER: {message}", file=sys.stderr)
    return code


def _stdin_text() -> str:
    if sys.stdin is None or sys.stdin.isatty():
        return ""
    return sys.stdin.read()


def _cmd_plan(args: argparse.Namespace) -> int:
    setup = None
    if args.setup is not None:
        setup = read_setup(args.setup)
        if setup is None:
            return _fail(f"Das eigene WLAN ist nicht eingerichtet ({HOW_TO_SET_UP}).", EXIT_NOT_SET_UP)
    interface = args.interface or (setup.interface if setup else INTERFACE)
    if not INTERFACE_NAME.fullmatch(interface):
        return _fail("Die Schnittstelle hat keinen gültigen Namen.")
    override = setup.address if setup else None
    if args.address:
        try:
            override = parse_override(args.address)
        except ValueError as exc:
            return _fail(str(exc))
    certificate = certificate_path(args.config) if args.config else None
    addresses = certificate_addresses(certificate) if certificate else []
    interfaces = parse_interfaces(_stdin_text())
    hint = read_saved(args.saved).address if args.saved else None
    current = [address.ip for address in interfaces.get(interface, [])]
    plan = make_plan(
        interface=interface, override=override, certificate=addresses, current=current, hint=hint
    )
    clashes = conflicts(plan, interfaces)
    if clashes:
        name, address = clashes[0]
        return _fail(
            f"{name} hat die Adresse {address}, im selben Netz wie das eigene WLAN ({plan.network}). "
            "Kabel abziehen oder mit access-point.sh --address ein anderes Netz wählen.",
            EXIT_CONFLICT,
        )
    if args.out is not None:
        if setup is None:
            return _fail("--out braucht --setup.")
        out = Path(args.out)
        write_atomic(out / "hostapd.conf", hostapd_conf(setup), 0o600)
        write_atomic(out / "dnsmasq.conf", dnsmasq_conf(plan, out), 0o644)
    print(plan.line())
    return 0


def _cmd_check_address(args: argparse.Namespace) -> int:
    try:
        print(parse_override(args.value))
    except ValueError as exc:
        return _fail(str(exc))
    return 0


def _cmd_take_request(args: argparse.Namespace) -> int:
    try:
        order = take_request(args.file, owner_uid=args.owner_uid)
        if isinstance(order, SetupOrder) and (args.setup is None or args.new is None):
            # network.sh ist noch das aus 0.8.0 (install.sh endete mittendrin) und kann damit nichts anfangen.
            raise RequestError("network.sh kann das eigene WLAN noch nicht einrichten")
    except FileNotFoundError:
        return EXIT_MISSING
    except RequestError as exc:
        print(f"Auftrag verworfen: {exc}", file=sys.stderr)
        return 1
    if isinstance(order, SetupOrder):
        return _take_setup(order, args.setup, args.new)
    mode, power = order
    print(" ".join(f"{key}={value.value}" for key, value in (("mode", mode), ("power", power)) if value))
    return 0


def _take_setup(order: SetupOrder, before: Path, new: Path) -> int:
    """Schreibt die neue Einrichtung nach ``new``, bis ``store-setup`` sie speichert, und nennt network.sh nur, was es
    braucht. Fehlt ``new`` danach, antwortet es ``setup_failed``."""
    if order.setup.remove:
        print(f"setup=remove id={order.id}")
        return 0
    interface = INTERFACE
    try:
        setup = merge_setup(read_setup(before), order.setup)
        write_atomic(new, setup_text(setup), 0o600)
        interface = setup.interface
    except (SetupError, OSError) as exc:
        print(f"Das eigene WLAN bleibt, wie es ist: {exc}", file=sys.stderr)
    print(f"setup=write id={order.id} interface={interface}")
    return 0


def _cmd_saved(args: argparse.Namespace) -> int:
    saved = read_saved(args.file)
    print(f"{saved.mode.value} {saved.power.value} {saved.address or '-'}")
    return 0


def _cmd_save(args: argparse.Namespace) -> int:
    saved = read_saved(args.file)
    if args.mode:
        saved = replace(saved, mode=NetworkMode(args.mode))
    if args.power:
        saved = replace(saved, power=RadioPower(args.power))
    if args.address:
        saved = replace(saved, address=None if args.address == "-" else IPv4Address(args.address))
    try:
        write_atomic(args.file, saved_text(saved), 0o644)
    except OSError as exc:
        return _fail(f"{args.file} ließ sich nicht schreiben ({exc.strerror or exc}).")
    return 0


def _cmd_setup(args: argparse.Namespace) -> int:
    setup = read_setup(args.file)
    if setup is None:
        return EXIT_NOT_SET_UP
    print(setup.interface)
    return 0


def _cmd_write_setup(args: argparse.Namespace) -> int:
    password = _stdin_text().split("\n", 1)[0]
    try:
        override = parse_override(args.address) if args.address else None
        setup = check_setup(
            Setup(
                ssid=args.ssid,
                password=password,
                country=args.country,
                channel=args.channel,
                hidden=args.hidden,
                interface=args.interface,
                address=override,
            )
        )
    except ValueError as exc:
        return _fail(str(exc))
    write_atomic(args.file, setup_text(setup), 0o600)
    return 0


def _cmd_store_setup(args: argparse.Namespace) -> int:
    text = args.new.read_text(encoding="utf-8") if args.action == "write" else None
    for saved_file, setup_file in args.to:
        # Der Modus zuerst: Stünde dort noch das eigene WLAN, ginge der Pi nach Strom aus und an ungefragt in das
        # eben eingerichtete.
        saved = read_saved(saved_file)
        if saved.mode is not NetworkMode.HOME:
            write_atomic(saved_file, saved_text(replace(saved, mode=NetworkMode.HOME)), 0o644)
        if text is None:
            setup_file.unlink(missing_ok=True)
        else:
            write_atomic(setup_file, text, 0o600)
        # Reste eines Laufs, dem der Strom ausging: Auch in ihnen steht ein Passwort.
        with contextlib.suppress(OSError):
            for left in setup_file.parent.glob(f".{setup_file.name}.*.tmp"):
                left.unlink()
    return 0


def _cmd_state(args: argparse.Namespace) -> int:
    saved = read_saved(args.saved) if args.saved else Saved()
    setup = read_setup(args.setup) if args.setup else None
    address = args.address if args.address and args.address != "-" else None
    txpower = args.txpower if args.txpower and TXPOWER.fullmatch(args.txpower) else None
    if address is not None:
        try:
            address = str(IPv4Address(address))
        except ValueError:
            address = None
    try:
        state = build_state(
            mode=NetworkMode(args.mode),
            switching=args.switching == "1",
            error=None if args.error in (None, "", "-") else args.error,
            power=RadioPower(args.power) if args.power else saved.power,
            interface=args.interface or (setup.interface if setup else INTERFACE),
            address=address,
            txpower=txpower,
            setup=setup,
            saved=saved,
            from_07=args.from_07,
        )
    except ValueError as exc:
        return _fail(str(exc))
    write_atomic(args.file, json.dumps(state_dict(state), ensure_ascii=True, sort_keys=True) + "\n", 0o644)
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    saved = read_saved(args.saved) if args.saved else Saved()
    for line in describe(read_state(args.file), saved, short=args.short):
        print(line)
    return 0


def _cmd_migrate(args: argparse.Namespace) -> int:
    try:
        hostapd = Path(args.hostapd).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return _fail(f"{args.hostapd} ist nicht lesbar.")
    unit = None
    if args.address_unit:
        with contextlib.suppress(OSError, UnicodeDecodeError):
            unit = Path(args.address_unit).read_text(encoding="utf-8")
    try:
        setup = setup_from_07(hostapd, unit)
    except SetupError as exc:
        return _fail(str(exc))
    # Die Schnittstellen kommen wie bei plan über stdin (ip -j -4 addr), das Passwort steht nur in hostapd.conf.
    certificate = certificate_path(args.config) if args.config else None
    why = migration_conflict(
        setup,
        certificate=certificate_addresses(certificate) if certificate else [],
        interfaces=parse_interfaces(_stdin_text()),
    )
    if why is not None:
        setup = replace(setup, address=FALLBACK)
    write_atomic(args.out, setup_text(setup), 0o600)
    fixed = f", feste Adresse {setup.address}" if setup.address else ""
    if why is not None:
        fixed += f" wie bisher ({why})"
    print(f"„{setup.ssid}“, Kanal {setup.channel}, Land {setup.country}{fixed}")
    return 0


def parser() -> argparse.ArgumentParser:
    main_parser = argparse.ArgumentParser(prog="python -P -m stowly_print.access_point", description=__doc__)
    commands = main_parser.add_subparsers(dest="command", required=True)

    plan = commands.add_parser(
        "plan", help="Adresse, Netz und Bereich fürs eigene WLAN (stdin: ip -j -4 addr)"
    )
    plan.add_argument("--config", type=Path, help="Konfiguration des Druckdienstes ([https] certificate)")
    plan.add_argument("--setup", type=Path, help="access-point.conf")
    plan.add_argument("--interface", help="Schnittstelle (sonst aus --setup, sonst wlan0)")
    plan.add_argument("--address", help="feste Adresse mit Präfix, geht vor")
    plan.add_argument("--saved", type=Path, help="network.conf (Adresse vom letzten Wechsel)")
    plan.add_argument("--out", type=Path, help="schreibt hostapd.conf und dnsmasq.conf in diesen Ordner")
    plan.set_defaults(run=_cmd_plan)

    check = commands.add_parser("check-address", help="prüft eine Angabe für --address")
    check.add_argument("value")
    check.set_defaults(run=_cmd_check_address)

    take = commands.add_parser("take-request", help="holt einen Auftrag ab, prüft und löscht ihn")
    take.add_argument("file", type=Path)
    take.add_argument("--owner-uid", type=int, required=True)
    take.add_argument("--setup", type=Path, help="access-point.conf, für einen Auftrag zum Einrichten")
    take.add_argument("--new", type=Path, help="dorthin die neue Einrichtung, bis store-setup sie speichert")
    take.set_defaults(run=_cmd_take_request)

    saved = commands.add_parser("saved", help="liest network.conf: Modus, Reichweite, Adresse")
    saved.add_argument("file", type=Path)
    saved.set_defaults(run=_cmd_saved)

    save = commands.add_parser("save", help="schreibt network.conf; was fehlt, bleibt")
    save.add_argument("file", type=Path)
    save.add_argument("--mode", choices=[mode.value for mode in NetworkMode])
    save.add_argument("--power", choices=[power.value for power in RadioPower])
    save.add_argument("--address", help="IPv4 oder - (keine)")
    save.set_defaults(run=_cmd_save)

    setup = commands.add_parser(
        "setup", help="nennt die Schnittstelle, wenn das eigene WLAN eingerichtet ist"
    )
    setup.add_argument("file", type=Path)
    setup.set_defaults(run=_cmd_setup)

    write = commands.add_parser(
        "write-setup", help="schreibt access-point.conf; das Passwort kommt über stdin"
    )
    write.add_argument("file", type=Path)
    write.add_argument("--ssid", required=True)
    write.add_argument("--country", default="DE")
    write.add_argument("--channel", type=int, default=6)
    write.add_argument("--hidden", action="store_true")
    write.add_argument("--interface", default=INTERFACE)
    write.add_argument("--address")
    write.set_defaults(run=_cmd_write_setup)

    store = commands.add_parser(
        "store-setup", help="speichert die Einrichtung von take-request oder entfernt die bisherige"
    )
    store.add_argument("action", choices=["write", "remove"])
    store.add_argument("--new", type=Path, required=True)
    store.add_argument(
        "--to",
        type=Path,
        nargs=2,
        action="append",
        required=True,
        metavar=("NETWORK_CONF", "ACCESS_POINT_CONF"),
        help="mehrmals: mit Schreibschutz erst die Karte, dann die Sicht",
    )
    store.set_defaults(run=_cmd_store_setup)

    state = commands.add_parser("state", help="schreibt den Zustand für den Druckdienst")
    state.add_argument("file", type=Path)
    state.add_argument("--mode", required=True, choices=[mode.value for mode in NetworkMode])
    state.add_argument("--switching", required=True, choices=["0", "1"])
    state.add_argument("--error", help="Schlüssel eines festen Satzes oder -")
    state.add_argument("--power", choices=[power.value for power in RadioPower])
    state.add_argument("--interface")
    state.add_argument("--address")
    state.add_argument("--txpower")
    state.add_argument("--setup", type=Path)
    state.add_argument(
        "--saved", type=Path, help="network.conf auf der Karte (mit Schreibschutz: untere Ebene)"
    )
    state.add_argument(
        "--from-07",
        action="store_true",
        help="das eigene WLAN aus 0.7.x ist nicht übernommen und startet bei jedem Start von selbst",
    )
    state.set_defaults(run=_cmd_state)

    show = commands.add_parser("show", help="der Zustand in Sätzen")
    show.add_argument("file", type=Path)
    show.add_argument("--saved", type=Path)
    show.add_argument("--short", action="store_true")
    show.set_defaults(run=_cmd_show)

    migrate = commands.add_parser(
        "migrate", help="übernimmt ein eigenes WLAN aus 0.7.x (stdin: ip -j -4 addr)"
    )
    migrate.add_argument("--config", type=Path, help="Konfiguration des Druckdienstes ([https] certificate)")
    migrate.add_argument("--hostapd", type=Path, required=True)
    migrate.add_argument("--address-unit", type=Path)
    migrate.add_argument("--out", type=Path, required=True)
    migrate.set_defaults(run=_cmd_migrate)
    return main_parser


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return int(args.run(args))
    except OSError as exc:
        return _fail(f"{exc.filename or ''}: {exc.strerror or exc}")


if __name__ == "__main__":
    sys.exit(main())
