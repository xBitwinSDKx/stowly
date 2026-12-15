"""Das WLAN des Pi aus Stowly umschalten: Heim-WLAN oder eigenes WLAN, dazu die Reichweite (seit 0.8.0;
docs/plan-0.8.md, Teil 4).

Der Druckdienst läuft ohne Rechte (``pi/stowly-print.service``). Umschalten kann nur der Helfer
``pi/network.sh``, der als root läuft. Beide verständigen sich über zwei Dateien unter ``/run``, die mit dem
Neustart verfallen:

* Den **Auftrag** legt der Dienst als eine Zeile in sein eigenes Laufzeit-Verzeichnis, etwa
  ``mode=own power=low`` in ``/run/stowly-print/network-request``. Die Pfad-Unit
  ``stowly-network-request.path`` startet daraufhin den Helfer. Der öffnet den Auftrag, ohne Verweisen zu
  folgen, prüft Eigentümer, Größe und Wortschatz, löscht ihn sofort und führt ihn aus. Holt er ihn eine
  Minute lang nicht ab (die Pfad-Unit läuft nicht), verwirft ihn der Dienst beim nächsten Versuch; ausgeführt
  wird er dann nie mehr.
* Den **Zustand** schreibt nur der Helfer, als JSON in ein Verzeichnis von root
  (``/run/stowly-network/state.json``). ``info()`` liest ihn ohne Rechte, kurz zwischengespeichert.

``http.py`` nutzt nur ``control()``: für ``POST /v1/network`` und das Feld ``network`` in ``/v1/health``.
Den Wortschatz des Auftrags, das Format des Zustands und die festen Sätze für ``error`` teilt dieses Modul mit
dem Helfer (``stowly_print.access_point``); in ``error`` steht deshalb nie etwas anderes als einer dieser Sätze.
"""

from __future__ import annotations

import contextlib
import dataclasses
import ipaddress
import json
import logging
import math
import os
import re
import socket
import struct
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from stowly_print.model import NetworkInfo, NetworkMode, NetworkRequest, RadioPower, ServiceError

log = logging.getLogger("stowly_print.network")

# --- Orte am Pi (pi/install.sh legt die Units an) -------------------------------------------------

# Laufzeit-Verzeichnis des Dienstes (RuntimeDirectory= in pi/stowly-print.service). Es gehört dem Dienst;
# deshalb prüft der Helfer, was darin liegt, so streng.
REQUEST_DIR = Path("/run/stowly-print")
REQUEST_NAME = "network-request"
# Das Verzeichnis des Helfers gehört root: Zustand, Laufzeit-Konfiguration von hostapd und dnsmasq.
STATE_DIR = Path("/run/stowly-network")
STATE_NAME = "state.json"
# Ohne diese Pfad-Unit holt niemand einen Auftrag ab: Dann gibt es kein Umschalten.
HELPER_UNIT = Path("/etc/systemd/system/stowly-network-request.path")
INTERFACE = "wlan0"

# --- Auftrag ---------------------------------------------------------------------------------------

MAX_REQUEST_BYTES = 64
# Der ganze Wortschatz: je Schlüssel die erlaubten Werte. Alles andere verwirft der Helfer.
REQUEST_WORDS: dict[str, frozenset[str]] = {
    "mode": frozenset(mode.value for mode in NetworkMode),
    "power": frozenset(power.value for power in RadioPower),
}

# --- Zustand ---------------------------------------------------------------------------------------

# Die festen Sätze für NetworkInfo.error. Im Zustand steht nur der Schlüssel; der Dienst zeigt den Satz.
ERRORS: dict[str, str] = {
    "own_failed": "Das eigene WLAN ließ sich nicht einschalten. Der Pi ist wieder im Heim-WLAN.",
    "own_conflict": (
        "Eine andere Schnittstelle des Pi (etwa das Netzwerkkabel) hat eine Adresse im selben Netz wie das "
        "eigene WLAN. Der Pi bleibt im Heim-WLAN. Kabel abziehen oder mit access-point.sh --address ein "
        "anderes Netz wählen."
    ),
    "home_failed": "Das Heim-WLAN war nach 2 Minuten nicht verbunden. Der Pi ist wieder im eigenen WLAN.",
    "both_failed": (
        "Weder das Heim-WLAN noch das eigene WLAN ließ sich verbinden. Der Pi wartet auf das Heim-WLAN."
    ),
    "boot_failed": "Das eigene WLAN ließ sich beim Start nicht einschalten. Der Pi ist im Heim-WLAN.",
    "not_set_up": "Das eigene WLAN ist nicht eingerichtet.",
    # Seit 0.8.0: Eingerichtet, aber install.sh endete mitten in der Übernahme aus 0.7.x. Bis sie fertig ist, nimmt
    # NetworkManager wlan0 nicht zurück (pi/network.sh, OLD_NM_CONF); der Helfer wechselt gar nicht erst.
    "takeover_unfinished": (
        "Die Übernahme des eigenen WLANs aus 0.7.x ist nicht fertig: am Pi install.sh noch einmal laufen lassen. "
        "Bis dahin bleibt der Pi im eigenen WLAN."
    ),
    "invalid_request": "Ein ungültiger Auftrag kam an und wurde verworfen.",
    "power_failed": "Die Reichweite ließ sich nicht einstellen.",
}
# Ein Schlüssel, den dieser Dienst nicht kennt (etwa von einem neueren Helfer).
UNKNOWN_ERROR = "Der letzte Wechsel ist gescheitert."

INTERFACE_NAME = re.compile(r"[A-Za-z0-9_.-]{1,15}")
TXPOWER = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,2})?")

# So lange gilt ein gelesener Zustand: Die App fragt /v1/health oft.
CACHE_S = 2.0
# Länger dauert kein Wechsel, auch mit Rückfall. Steht der Zustand länger auf „Wechsel läuft", ist der Helfer
# unterwegs gestorben; dann gilt das nicht mehr, damit die App wieder umschalten kann.
STALE_SWITCH_S = 600.0
# Holt der Helfer einen Auftrag so lange nicht ab, läuft er nicht (Pfad-Unit aus). Dann verwirft ihn der nächste
# Versuch (request, _discard): 409 unavailable, und kein späterer Start der Pfad-Unit führt ihn noch aus.
STALE_REQUEST_S = 60.0
# Zwischen dem Abholen eines Auftrags und dem ersten Zustand „Wechsel läuft" vergehen auf einem Pi Zero ein paar
# Sekunden. So lange gilt ein eben abgelegter Wechsel als laufend, damit die App nicht „fertig" sieht.
PLACED_GRACE_S = 30.0
MAX_STATE_BYTES = 4096

NOT_SET_UP = "Das eigene WLAN des Pi ist nicht eingerichtet. Eingerichtet wird es am Pi mit access-point.sh."
SWITCHING = "Der Pi wechselt gerade das WLAN. Bitte warten, bis er fertig ist."
# Ein Grund, kein „kann nicht umschalten": Das sagt die App schon davor.
UNAVAILABLE = "Der WLAN-Helfer nimmt gerade keine Aufträge an. Ein Neustart des Pi hilft meist."


def printable_ascii(text: str, low: int, high: int) -> bool:
    """Nur druckbare ASCII-Zeichen, ``low`` bis ``high`` viele (wie ``[[:print:]]`` in access-point.sh)."""
    return low <= len(text) <= high and all(0x20 <= ord(char) <= 0x7E for char in text)


def request_line(mode: NetworkMode | None, power: RadioPower | None) -> str:
    """Der Auftrag als eine Zeile, etwa ``mode=own power=low``."""
    words = []
    if mode is not None:
        words.append(f"mode={NetworkMode(mode).value}")
    if power is not None:
        words.append(f"power={RadioPower(power).value}")
    if not words:
        raise ValueError("Der Auftrag ist leer.")
    return " ".join(words) + "\n"


def parse_request(data: bytes) -> tuple[NetworkMode | None, RadioPower | None]:
    """Liest einen Auftrag streng: höchstens 64 Byte ASCII in einer Zeile, nur Wörter aus ``REQUEST_WORDS``, jeder
    Schlüssel höchstens einmal. Wirft ``ValueError`` mit einem kurzen Grund fürs Journal."""
    if len(data) > MAX_REQUEST_BYTES:
        raise ValueError("zu groß")
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        raise ValueError("kein ASCII") from None
    if text.endswith("\n"):
        text = text[:-1]
    if not text:
        raise ValueError("leer")
    found: dict[str, str] = {}
    for word in text.split(" "):
        key, equals, value = word.partition("=")
        if not equals or key not in REQUEST_WORDS or value not in REQUEST_WORDS[key]:
            raise ValueError("unbekanntes Wort")
        if key in found:
            raise ValueError("doppelter Schlüssel")
        found[key] = value
    mode = NetworkMode(found["mode"]) if "mode" in found else None
    power = RadioPower(found["power"]) if "power" in found else None
    return mode, power


@dataclass(frozen=True)
class HelperState:
    """Der Zustand, wie ihn der Helfer schreibt (``state.json``)."""

    mode: NetworkMode
    interface: str = INTERFACE
    address: str | None = None  # IPv4 der Schnittstelle beim Schreiben
    own_ssid: str | None = None  # None = eigenes WLAN nicht eingerichtet
    power: RadioPower = RadioPower.NORMAL  # die eingestellte Reichweite (gilt nur im eigenen WLAN)
    switching: bool = False
    since: float | None = None  # time.monotonic() beim Beginn des Wechsels (systemweit gleich)
    persistent: bool = True
    error: str | None = None  # Schlüssel aus ERRORS
    txpower: str | None = None  # wirksame Sendeleistung in dBm laut iw, nur zur Fehlersuche


def state_dict(state: HelperState) -> dict[str, Any]:
    raw = dataclasses.asdict(state)
    raw["mode"] = state.mode.value
    raw["power"] = state.power.value
    return raw


def parse_state(raw: Any) -> HelperState:
    """Prüft den Zustand Feld für Feld; unbekannte Felder (eines neueren Helfers) übergeht sie. Wirft
    ``ValueError``."""
    if not isinstance(raw, dict):
        raise ValueError("kein Objekt")
    interface = raw.get("interface", INTERFACE)
    address = raw.get("address")
    own_ssid = raw.get("own_ssid")
    since = raw.get("since")
    error = raw.get("error")
    txpower = raw.get("txpower")
    if not isinstance(interface, str) or not INTERFACE_NAME.fullmatch(interface):
        raise ValueError("interface")
    if address is not None:
        if not isinstance(address, str):
            raise ValueError("address")
        try:
            address = str(ipaddress.IPv4Address(address))
        except ValueError:
            raise ValueError("address") from None
    if own_ssid is not None and (not isinstance(own_ssid, str) or not printable_ascii(own_ssid, 1, 32)):
        raise ValueError("own_ssid")
    for name in ("switching", "persistent"):
        if not isinstance(raw.get(name), bool):
            raise ValueError(name)
    if since is not None and (
        isinstance(since, bool) or not isinstance(since, int | float) or not math.isfinite(since)
    ):
        raise ValueError("since")
    if error is not None and (not isinstance(error, str) or not re.fullmatch(r"[a-z_]{1,40}", error)):
        raise ValueError("error")
    if txpower is not None and (not isinstance(txpower, str) or not TXPOWER.fullmatch(txpower)):
        raise ValueError("txpower")
    try:
        mode = NetworkMode(raw.get("mode"))
        power = RadioPower(raw.get("power"))
    except ValueError:
        raise ValueError("mode oder power") from None
    return HelperState(
        mode=mode,
        interface=interface,
        address=address,
        own_ssid=own_ssid,
        power=power,
        switching=raw["switching"],
        since=None if since is None else float(since),
        persistent=raw["persistent"],
        error=error,
        txpower=txpower,
    )


def error_sentence(code: str | None) -> str | None:
    if code is None:
        return None
    return ERRORS.get(code, UNKNOWN_ERROR)


def interface_address(name: str) -> str | None:
    """Die IPv4-Adresse einer Schnittstelle, ohne Rechte und ohne Unterprozess (ioctl ``SIOCGIFADDR``);
    ``None``, wenn sie keine hat oder es kein Linux ist."""
    try:
        import fcntl
    except ImportError:  # Windows
        return None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            packed = fcntl.ioctl(probe.fileno(), 0x8915, struct.pack("256s", name.encode("ascii")[:15]))
    except (OSError, UnicodeEncodeError):
        return None
    return socket.inet_ntoa(packed[20:24])


class NetworkError(Exception):
    """Der Wechsel geht gerade nicht. ``http.py`` antwortet mit ``status`` und dem Fehlerkörper aus ``code``,
    ``message`` (ein deutscher Satz für die App) und ``details`` (``{"reason": …}``: ``not_set_up``,
    ``switching`` oder ``unavailable``)."""

    def __init__(
        self,
        message: str,
        *,
        reason: str,
        status: int = 409,
        code: str = ServiceError.NETWORK_CONFLICT.value,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.details = {"reason": reason, **(details or {})}


@dataclass(frozen=True)
class NetworkAnswer:
    """Was ``NetworkControl.request`` liefert."""

    info: NetworkInfo  # der Zustand danach; switching ist True nur bei einem Wechsel des Modus
    placed: bool  # ein Auftrag liegt für den Helfer bereit (HTTP 202); False = nichts zu tun (HTTP 200)


class NetworkControl(Protocol):
    """Was ``http.py`` vom WLAN braucht."""

    def info(self) -> NetworkInfo:
        """Der Zustand fürs Feld ``network`` von ``/v1/health``: schnell, ohne Rechte, ohne Passwort."""
        ...

    def request(self, wanted: NetworkRequest) -> NetworkAnswer:
        """Legt den Auftrag für den Helfer ab, wenn sich etwas ändert: der Modus, oder die Reichweite (die gilt
        nur im eigenen WLAN, wird aber auch im Heim-WLAN für später gespeichert). Wirft ``NetworkError``."""
        ...


class HelperControl:
    """Die Steuerung über den Helfer ``pi/network.sh``. Die Orte lassen sich für Tests ersetzen."""

    def __init__(
        self,
        *,
        request_dir: Path = REQUEST_DIR,
        state_file: Path = STATE_DIR / STATE_NAME,
        address_of: Callable[[str], str | None] = interface_address,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self.request_file = Path(request_dir) / REQUEST_NAME
        self.state_file = Path(state_file)
        self._address_of = address_of
        self._clock = clock
        self._wall_clock = wall_clock
        self._lock = threading.Lock()
        self._cached: NetworkInfo | None = None
        self._cached_at = 0.0
        # Der Modus des zuletzt abgelegten Wechsels und wann, bis der Helfer davon etwas schreibt: die Uhrzeit
        # zum Vergleich mit der Datei des Zustands, die monotone Zeit fürs Ablaufen. Der Pi hat keine Uhr mit
        # Batterie; stellt NTP die Uhrzeit kurz nach dem Start um, liefe die Frist sonst falsch.
        self._placed: tuple[NetworkMode, float, float] | None = None

    # --- lesen -------------------------------------------------------------------------------------

    def _state(self) -> tuple[HelperState | None, float | None]:
        """Der Zustand und wann der Helfer ihn schrieb (Uhrzeit der Datei)."""
        try:
            with self.state_file.open("rb") as handle:
                written = os.fstat(handle.fileno()).st_mtime
                raw = json.loads(handle.read(MAX_STATE_BYTES))
            return parse_state(raw), written
        except FileNotFoundError:
            return None, None
        except (OSError, ValueError) as exc:
            log.warning("Der Zustand des WLAN-Helfers (%s) ist nicht lesbar: %s", self.state_file, exc)
            return None, None

    def _pending(self) -> tuple[NetworkMode | None, RadioPower | None, float] | None:
        """Ein Auftrag, den der Helfer noch nicht abgeholt hat: Inhalt und Alter in Sekunden."""
        try:
            with self.request_file.open("rb") as handle:
                data = handle.read(MAX_REQUEST_BYTES + 1)
                age = self._wall_clock() - os.fstat(handle.fileno()).st_mtime
        except FileNotFoundError:
            return None
        except OSError:
            return (None, None, 0.0)
        try:
            mode, power = parse_request(data)
        except ValueError:
            mode, power = None, None
        return mode, power, max(age, 0.0)

    def _read(self) -> NetworkInfo:
        state, written = self._state()
        if state is None:
            # Vor dem ersten Lauf des Helfers: Ohne ihn verwaltet NetworkManager das WLAN, also Heim-WLAN.
            state = HelperState(mode=NetworkMode.HOME)
        switching = state.switching and (state.since is None or self._clock() - state.since < STALE_SWITCH_S)
        pending = self._pending()
        # Auch ein Auftrag, den der Helfer nicht abholt, gilt als Wechsel, bis der nächste Versuch ihn verwirft: Erst
        # dessen 409 unavailable nennt der App den Grund (error trägt nur Sätze des Helfers). Sonst stünde die Karte
        # nach einer Minute wieder auf dem bisherigen WLAN, ohne Wechsel und ohne Grund.
        if pending is not None and pending[0] is not None and pending[0] != state.mode:
            switching = True
        if self._placed is not None:
            wanted, placed_at, placed_mono = self._placed
            answered = state.mode == wanted or (written is not None and written > placed_at)
            if answered or self._clock() - placed_mono >= PLACED_GRACE_S:
                self._placed = None
            else:
                switching = True
        return NetworkInfo(
            mode=state.mode,
            address=self._address_of(state.interface) or state.address,
            own_ssid=state.own_ssid,
            power=state.power,
            switching=switching,
            persistent=state.persistent,
            error=error_sentence(state.error),
        )

    def info(self) -> NetworkInfo:
        with self._lock:
            now = self._clock()
            if self._cached is None or now - self._cached_at >= CACHE_S:
                self._cached = self._read()
                self._cached_at = now
            return self._cached

    # --- Auftrag -----------------------------------------------------------------------------------

    def _place(self, line: str) -> None:
        """Legt den Auftrag ab, als Ganzes: erst unter einem anderen Namen, dann umbenannt. So sieht die
        Pfad-Unit nie eine halbe Zeile."""
        partial = self.request_file.with_name(f".{REQUEST_NAME}.tmp")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            with contextlib.suppress(FileNotFoundError):
                partial.unlink()
            descriptor = os.open(partial, flags, 0o644)
            with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as handle:
                handle.write(line)
            os.replace(partial, self.request_file)
        except OSError as exc:
            log.warning(
                "Der Auftrag für den WLAN-Helfer ließ sich nicht ablegen (%s): %s", self.request_file, exc
            )
            with contextlib.suppress(OSError):
                partial.unlink()
            raise NetworkError(UNAVAILABLE, reason="unavailable") from None

    def _discard(self, pending: tuple[NetworkMode | None, RadioPower | None, float]) -> bool:
        """Verwirft einen Auftrag, den der Helfer nicht abgeholt hat. Die App bekam dafür 202 und sah bis jetzt
        „Wechsel läuft"; ausgeführt werden darf er nie mehr. Sonst holte ihn der Helfer ab, sobald die Pfad-Unit
        wieder läuft (etwa mit install.sh), und der Pi wechselte unerwartet das WLAN, womöglich mitten in einer
        SSH-Verbindung darüber. Die Datei gehört dem Dienst: Sie liegt in seinem Laufzeit-Verzeichnis.

        False: Sie war schon fort, der Helfer hat sie eben doch abgeholt."""
        mode, power, age = pending
        what = request_line(mode, power).strip() if mode is not None or power is not None else "unlesbar"
        try:
            self.request_file.unlink()
        except FileNotFoundError:
            return False
        except OSError as exc:
            log.warning(
                "Der WLAN-Helfer holt seine Aufträge nicht ab; der Auftrag (%s) liegt seit %.0f s und ließ sich "
                "nicht verwerfen (%s): %s",
                what,
                age,
                self.request_file,
                exc,
            )
            return True
        self._placed = None
        log.warning(
            "Der WLAN-Helfer holt seine Aufträge nicht ab; der Auftrag (%s) lag %.0f s und ist verworfen (%s).",
            what,
            age,
            self.request_file,
        )
        return True

    def request(self, wanted: NetworkRequest) -> NetworkAnswer:
        with self._lock:
            self._cached = None
            current = self._read()
            pending = self._pending()
            if pending is not None and pending[2] >= STALE_REQUEST_S and self._discard(pending):
                raise NetworkError(UNAVAILABLE, reason="unavailable")
            # Ein Auftrag wartet, auch einer, den der Helfer eben doch abgeholt hat, oder ein Wechsel läuft.
            if current.switching or pending is not None:
                raise NetworkError(SWITCHING, reason="switching")
            mode = wanted.mode if wanted.mode is not None and wanted.mode != current.mode else None
            power = wanted.power if wanted.power is not None and wanted.power != current.power else None
            if mode is NetworkMode.OWN and current.own_ssid is None:
                raise NetworkError(NOT_SET_UP, reason="not_set_up")
            if mode is None and power is None:
                return NetworkAnswer(info=current, placed=False)
            self._place(request_line(mode, power))
            if mode is not None:
                self._placed = (mode, self._wall_clock(), self._clock())
            after = dataclasses.replace(
                current,
                switching=mode is not None,
                power=power if power is not None else current.power,
                error=None,
            )
            log.info("WLAN: Auftrag für den Helfer abgelegt (%s).", request_line(mode, power).strip())
            return NetworkAnswer(info=after, placed=True)


_control: HelperControl | None = None
_control_lock = threading.Lock()


def control() -> NetworkControl | None:
    """Die Steuerung auf diesem Gerät; ``None``, wo es kein Umschalten gibt (kein Pi, Helfer nicht installiert,
    Druckdienst im Server). Dann ist ``network`` in ``/v1/health`` null, und ``POST /v1/network`` antwortet 404.

    Ist der Helfer da, das eigene WLAN aber nicht eingerichtet, gibt es trotzdem eine Steuerung; ``own_ssid``
    ist dann ``None``, und die App bietet kein Umschalten an."""
    global _control
    if sys.platform != "linux" or not HELPER_UNIT.is_file():
        return None
    with _control_lock:
        if _control is None:
            _control = HelperControl()
        return _control
