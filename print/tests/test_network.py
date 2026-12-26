"""Das WLAN des Pi aus Sicht des Druckdienstes (stowly_print/network.py; seit 0.8.0, docs/plan-0.8.md, Teil 4;
Einrichten seit 0.9.0, docs/plan-0.9.md, Teil 2).

Der Helfer ``pi/network.sh`` ist hier nur sein Zustand: eine Datei unter ``tmp_path``, wie er sie schreibt.
Aufträge landen ebenfalls dort. Uhren sind nachgebildet.
"""

from __future__ import annotations

import json
import logging
import os
import stat
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from wlan_support import PI

from stowly_print import access_point, network
from stowly_print.model import (
    NetworkInfo,
    NetworkMode,
    NetworkRequest,
    NetworkSetup,
    RadioPower,
    ServiceError,
)

PASSWORD = "geheim-und-lang-genug"
OWNER = os.getuid() if hasattr(os, "getuid") else 0


class Clock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class Pi:
    """Zustand und Auftrag des Helfers in einem Ordner, dazu die Steuerung des Dienstes."""

    def __init__(self, root: Path) -> None:
        self.request_dir = root / "run" / "stowly-print"
        self.request_dir.mkdir(parents=True)
        self.state_file = root / "run" / "stowly-network" / "state.json"
        self.state_file.parent.mkdir(parents=True)
        self.addresses: dict[str, str | None] = {"wlan0": PI}
        self.clock = Clock()
        self.wall = Clock(1_800_000_000.0)
        self.control = network.HelperControl(
            request_dir=self.request_dir,
            state_file=self.state_file,
            address_of=lambda name: self.addresses.get(name),
            clock=self.clock,
            wall_clock=self.wall,
            sleep=self.sleep,
        )
        # Was der Helfer tut, während der Dienst auf seine Antwort wartet, und was er dabei abholte.
        self.helper: Callable[[], None] = lambda: None
        self.taken: list[network.SetupOrder] = []

    @property
    def request(self) -> Path:
        return self.request_dir / network.REQUEST_NAME

    def write_state(self, **fields) -> None:
        state = network.HelperState(**{"mode": NetworkMode.HOME, **fields})
        self.state_file.write_text(json.dumps(network.state_dict(state)), encoding="ascii")
        os.utime(self.state_file, (self.wall.now, self.wall.now))

    def place(self, data: bytes) -> None:
        """Ein Auftrag, den der Helfer noch nicht abgeholt hat, abgelegt „jetzt"."""
        self.request.write_bytes(data)
        os.utime(self.request, (self.wall.now, self.wall.now))

    def later(self, seconds: float) -> None:
        self.clock.now += seconds
        self.wall.now += seconds

    def sleep(self, seconds: float) -> None:
        self.later(seconds)
        self.helper()

    def helper_answers(self, result: str, **fields) -> None:
        """Der Helfer holt den Auftrag zum Einrichten ab, schreibt den Zustand (``fields``) und antwortet."""

        def answer() -> None:
            order = access_point.take_request(self.request, owner_uid=OWNER)
            self.taken.append(order)
            self.write_state(**fields)
            self.control.answer_file.write_bytes(f"{order.id} {result}\n".encode("ascii"))

        self.helper = answer


@pytest.fixture
def pi(tmp_path) -> Pi:
    return Pi(tmp_path)


# --- Auftrag -------------------------------------------------------------------------------------------------------


def test_a_request_is_one_short_line():
    assert network.request_line(NetworkMode.OWN, None) == "mode=own\n"
    assert network.request_line(None, RadioPower.LOW) == "power=low\n"
    assert network.request_line(NetworkMode.HOME, RadioPower.MEDIUM) == "mode=home power=medium\n"
    with pytest.raises(ValueError):
        network.request_line(None, None)


def test_every_request_fits_and_is_read_back():
    for mode in (None, *NetworkMode):
        for power in (None, *RadioPower):
            if mode is None and power is None:
                continue
            line = network.request_line(mode, power).encode("ascii")
            assert len(line) <= network.MAX_REQUEST_BYTES
            assert network.parse_request(line) == (mode, power)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\n",
        b"mode=own\n\n",
        b"mode=own power=low power=low\n",
        b"mode=own  power=low\n",
        b"mode=OWN\n",
        b"mode = own\n",
        b"token=abc\n",
        b"mode=own\r\n",
        b"x" * 65,
    ],
)
def test_anything_else_is_not_a_request(data):
    with pytest.raises(ValueError):
        network.parse_request(data)


def test_every_setup_order_fits_and_is_read_back():
    for setup in (
        NetworkSetup(ssid="~" * 32, password=" " * 63, channel=13, country="DE"),
        NetworkSetup(ssid='Keller = Druck \\ ;,:"$(x)`y`#'),
        NetworkSetup(password=PASSWORD),
        NetworkSetup(channel=1),
        NetworkSetup(country="AT"),
        NetworkSetup(remove=True),
    ):
        order = network.SetupOrder("0a1b2c3d", setup)
        data = network.setup_lines(order).encode("ascii")
        assert len(data) <= network.MAX_SETUP_BYTES
        assert network.parse_order(data) == order
    order = network.SetupOrder("0a1b2c3d", NetworkSetup(password=PASSWORD, channel=11))
    assert network.setup_lines(order) == f"setup=write\nid=0a1b2c3d\npassword={PASSWORD}\nchannel=11\n"
    assert PASSWORD not in repr(order)
    # Daneben bleibt der Auftrag zum Umschalten, wie er ist.
    assert network.parse_order(b"mode=own power=low\n") == (NetworkMode.OWN, RadioPower.LOW)


@pytest.mark.parametrize(
    "data",
    [
        b"setup=write\nid=0a1b2c3d\n",
        b"setup=write\nid=0a1b2c3d\nssid=\npassword=lang-genug-1\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\npassword=kurz\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\npassword=lang-genug-1\ncountry=de\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\npassword=lang-genug-1\nchannel=14\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\npassword=lang-genug-1\nchannel=06\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\npassword=lang-genug-1\nhidden=1\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\nssid=y\npassword=lang-genug-1\n",
        b"setup=write\nid=0a1b2c3d\nssid=\xc3\xbc\npassword=lang-genug-1\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\tz\npassword=lang-genug-1\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\r\npassword=lang-genug-1\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\n\npassword=lang-genug-1\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\npassword=lang-genug-1",
        b"setup=write\nid=$(reboot)\nssid=x\npassword=lang-genug-1\n",
        b"setup=write\nssid=x\npassword=lang-genug-1\n",
        b"setup=remove\nid=0a1b2c3d\npassword=lang-genug-1\n",
        b"setup=weg\nid=0a1b2c3d\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\npassword=lang-genug-1" + b"a" * 200 + b"\n",
    ],
)
def test_anything_else_is_not_a_setup_order(data):
    with pytest.raises(ValueError) as raised:
        network.parse_order(data)
    # Der Grund steht im Journal.
    assert not any(word in str(raised.value) for word in ("lang-genug", "kurz", "reboot"))


BAD_VALUES = {
    "ssid": ["", "x" * 33, "Küche", "a\nb", 5],
    "password": ["1234567", "x" * 64, "schlüssel-1", "geheim\nzeile-2", 12345678],
    "channel": [0, 14, "6", True, 6.0],
    "country": ["de", "DEU", "D1", 49],
}


@pytest.mark.parametrize("field", BAD_VALUES)
def test_a_bad_value_is_never_shown(field):
    """Je Angabe gibt es genau einen Satz: Er kann keinen Wert verraten, auch kein falsches Zeichen daraus."""
    sentences = set()
    for value in BAD_VALUES[field]:
        with pytest.raises(ValueError) as raised:
            network.check_network_setup(NetworkSetup(**{field: value}))
        sentences.add(str(raised.value))
    (sentence,) = sentences
    assert sentence.startswith(f"'{field}' muss ")


# --- Zustand ---------------------------------------------------------------------------------------------------------


def test_the_state_is_checked_field_by_field():
    state = network.HelperState(mode=NetworkMode.OWN, address=PI, own_ssid="Stowly-Keller", since=5.0)
    raw = network.state_dict(state)
    assert network.parse_state(raw) == state
    assert network.parse_state({**raw, "neu": 1}) == state  # ein neuerer Helfer
    for key, value in (
        ("mode", "keller"),
        ("power", "max"),
        ("address", "192.168.1.300"),
        ("own_ssid", ""),
        ("own_ssid", "Ä"),
        ("switching", "ja"),
        ("persistent", None),
        ("since", "jetzt"),
        ("since", True),
        ("since", float("nan")),
        ("error", "Satz mit Leerzeichen"),
        ("txpower", "31 dBm"),
        ("interface", "wlan0; reboot"),
    ):
        with pytest.raises(ValueError):
            network.parse_state({**raw, key: value})
    with pytest.raises(ValueError):
        network.parse_state([])


def test_only_fixed_sentences_reach_the_app():
    assert network.error_sentence(None) is None
    assert network.error_sentence("own_failed") == network.ERRORS["own_failed"]
    assert network.error_sentence("von_einem_neueren_helfer") == network.UNKNOWN_ERROR


# --- info() --------------------------------------------------------------------------------------------------------


def test_before_the_helper_ran_it_is_the_home_network(pi):
    assert pi.control.info() == NetworkInfo(
        mode=NetworkMode.HOME,
        address=PI,
        own_ssid=None,
        power=RadioPower.NORMAL,
        switching=False,
        persistent=True,
        error=None,
        can_set_up=True,
    )


def test_info_shows_the_state_of_the_helper(pi):
    pi.addresses["wlan0"] = None
    pi.write_state(
        mode=NetworkMode.OWN,
        address=PI,
        own_ssid="Stowly-Keller",
        power=RadioPower.LOW,
        persistent=False,
        error="home_failed",
        txpower="6.00",
    )
    info = pi.control.info()
    assert info == NetworkInfo(
        mode=NetworkMode.OWN,
        address=PI,  # aus dem Zustand, wenn die Schnittstelle gerade keine hat
        own_ssid="Stowly-Keller",
        power=RadioPower.LOW,
        switching=False,
        persistent=False,
        error=network.ERRORS["home_failed"],
        can_set_up=True,
    )


def test_a_broken_state_counts_as_missing(pi):
    pi.state_file.write_text("{kaputt", encoding="ascii")
    assert pi.control.info().mode is NetworkMode.HOME
    assert pi.control.info().own_ssid is None


def test_info_is_kept_for_two_seconds(pi):
    pi.write_state(own_ssid="Stowly-Keller")
    assert pi.control.info().mode is NetworkMode.HOME
    pi.write_state(mode=NetworkMode.OWN, own_ssid="Stowly-Keller")
    assert pi.control.info().mode is NetworkMode.HOME
    pi.later(network.CACHE_S)
    assert pi.control.info().mode is NetworkMode.OWN


def test_a_switch_that_never_ended_stops_counting(pi):
    pi.write_state(switching=True, since=pi.clock.now)
    assert pi.control.info().switching
    pi.later(network.STALE_SWITCH_S)
    assert not pi.control.info().switching


def test_a_waiting_request_for_another_mode_means_switching(pi):
    pi.write_state(own_ssid="Stowly-Keller")
    pi.place(b"mode=own\n")
    assert pi.control.info().switching
    pi.later(network.CACHE_S)
    pi.place(b"power=low\n")
    assert not pi.control.info().switching


# --- request() -------------------------------------------------------------------------------------------------------


def test_a_switch_is_placed_for_the_helper(pi):
    pi.write_state(own_ssid="Stowly-Keller")
    answer = pi.control.request(NetworkRequest(mode=NetworkMode.OWN))
    assert answer.placed
    assert answer.info.mode is NetworkMode.HOME and answer.info.switching and answer.info.error is None
    assert pi.request.read_bytes() == b"mode=own\n"
    assert [entry.name for entry in pi.request_dir.iterdir()] == [network.REQUEST_NAME]
    if os.name == "posix":
        assert stat.S_IMODE(pi.request.stat().st_mode) == 0o644
    # Der Helfer liest denselben Wortschatz.
    assert access_point.take_request(pi.request, owner_uid=OWNER) == (NetworkMode.OWN, None)


def test_the_power_alone_is_a_request_also_at_home(pi):
    pi.write_state(own_ssid="Stowly-Keller", error="own_failed")
    answer = pi.control.request(NetworkRequest(power=RadioPower.LOW))
    assert answer.placed and not answer.info.switching
    assert answer.info.power is RadioPower.LOW and answer.info.error is None
    assert pi.request.read_bytes() == b"power=low\n"


def test_only_what_changes_goes_into_the_request(pi):
    pi.write_state(mode=NetworkMode.OWN, own_ssid="Stowly-Keller", power=RadioPower.LOW)
    answer = pi.control.request(NetworkRequest(mode=NetworkMode.HOME, power=RadioPower.LOW))
    assert answer.placed
    assert pi.request.read_bytes() == b"mode=home\n"


def test_nothing_to_do_places_nothing(pi):
    pi.write_state(mode=NetworkMode.OWN, own_ssid="Stowly-Keller", power=RadioPower.MEDIUM)
    answer = pi.control.request(NetworkRequest(mode=NetworkMode.OWN, power=RadioPower.MEDIUM))
    assert not answer.placed
    assert answer.info.mode is NetworkMode.OWN and not answer.info.switching
    assert not pi.request.exists()
    assert not pi.control.request(NetworkRequest()).placed


def conflict(pi: Pi, wanted: NetworkRequest) -> network.NetworkError:
    with pytest.raises(network.NetworkError) as raised:
        pi.control.request(wanted)
    error = raised.value
    assert (error.status, error.code) == (409, ServiceError.NETWORK_CONFLICT.value)
    assert error.message and error.message == str(error)
    return error


def test_without_a_setup_there_is_no_own_network(pi):
    pi.write_state()
    error = conflict(pi, NetworkRequest(mode=NetworkMode.OWN))
    assert error.details == {"reason": "not_set_up"}
    assert "„WLAN des Pi …“" in error.message and "access-point.sh" in error.message
    assert not pi.request.exists()


def test_during_a_switch_nothing_else_is_placed(pi):
    pi.write_state(own_ssid="Stowly-Keller", switching=True, since=pi.clock.now)
    assert conflict(pi, NetworkRequest(power=RadioPower.LOW)).details == {"reason": "switching"}
    pi.write_state(own_ssid="Stowly-Keller")
    pi.place(b"power=low\n")
    assert conflict(pi, NetworkRequest(mode=NetworkMode.OWN)).details == {"reason": "switching"}


def test_a_request_nobody_takes_means_unavailable(pi):
    pi.write_state(own_ssid="Stowly-Keller")
    pi.place(b"power=low\n")
    pi.later(network.STALE_REQUEST_S)
    assert conflict(pi, NetworkRequest(mode=NetworkMode.OWN)).details == {"reason": "unavailable"}
    assert not pi.request.exists()


def network_log(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == "stowly_print.network"]


def test_a_request_nobody_took_is_discarded_and_never_runs_later(pi, caplog):
    """Läuft die Pfad-Unit nicht, holt niemand den Auftrag ab. Bis zum nächsten Versuch gilt er als
    Wechsel; erst dessen 409 unavailable nennt der App den Grund. Dieser Versuch verwirft ihn auch: Sonst führte ihn
    der Helfer aus, sobald die Pfad-Unit doch wieder läuft (etwa mit install.sh), und der Pi wechselte unerwartet das
    WLAN. Danach meldet /v1/health keinen Wechsel mehr, und der nächste Versuch legt einen neuen Auftrag ab."""
    pi.write_state(mode=NetworkMode.OWN, own_ssid="Stowly-Keller")
    pi.place(b"mode=home\n")
    pi.later(network.STALE_REQUEST_S - 1)
    assert conflict(pi, NetworkRequest(mode=NetworkMode.HOME)).details == {"reason": "switching"}
    assert pi.request.exists()
    pi.later(1)
    assert pi.control.info().switching
    with caplog.at_level(logging.WARNING, logger="stowly_print.network"):
        error = conflict(pi, NetworkRequest(mode=NetworkMode.HOME))
    assert error.details == {"reason": "unavailable"} and error.message == network.UNAVAILABLE
    assert not pi.request.exists()
    (message,) = network_log(caplog)
    assert message.startswith(
        "Der WLAN-Helfer holt seine Aufträge nicht ab; der Auftrag (mode=home) lag 60 s und ist verworfen ("
    )
    info = pi.control.info()
    assert (info.mode, info.switching, info.error) == (NetworkMode.OWN, False, None)
    answer = pi.control.request(NetworkRequest(mode=NetworkMode.HOME))
    assert answer.placed and answer.info.switching
    assert pi.request.read_bytes() == b"mode=home\n"


def test_a_request_the_helper_takes_just_then_means_switching(pi, monkeypatch):
    """Startet die Pfad-Unit eben wieder, holt der Helfer den alten Auftrag womöglich gerade ab, während der Dienst ihn
    verwerfen will. Dann wechselt der Pi jetzt: 409 switching, nicht „nimmt keine Aufträge an“."""
    pi.write_state(mode=NetworkMode.OWN, own_ssid="Stowly-Keller")
    pi.place(b"mode=home\n")
    pi.later(network.STALE_REQUEST_S)
    unlink = Path.unlink

    def helper_was_faster(path: Path, *args, **kwargs) -> None:
        if path == pi.request:
            os.remove(path)  # der Helfer
        unlink(path, *args, **kwargs)

    monkeypatch.setattr(type(pi.request), "unlink", helper_was_faster)
    assert conflict(pi, NetworkRequest(mode=NetworkMode.HOME)).details == {"reason": "switching"}


def test_a_request_that_cannot_be_discarded_still_means_unavailable(pi, monkeypatch, caplog):
    """Lässt sich der Auftrag nicht löschen, bleibt es bei 409 unavailable wie bisher; das Log nennt den Grund."""
    pi.write_state(mode=NetworkMode.OWN, own_ssid="Stowly-Keller")
    pi.place(b"mode=home\n")
    pi.later(network.STALE_REQUEST_S)

    def refused(path: Path, *args, **kwargs) -> None:
        raise PermissionError(13, "Keine Berechtigung", str(path))

    monkeypatch.setattr(type(pi.request), "unlink", refused)
    with caplog.at_level(logging.WARNING, logger="stowly_print.network"):
        assert conflict(pi, NetworkRequest(mode=NetworkMode.HOME)).details == {"reason": "unavailable"}
    assert pi.request.exists()
    (message,) = network_log(caplog)
    assert "der Auftrag (mode=home) liegt seit 60 s und ließ sich nicht verwerfen" in message


def test_without_its_directory_the_request_cannot_be_placed(tmp_path):
    control = network.HelperControl(request_dir=tmp_path / "fehlt", state_file=tmp_path / "state.json")
    with pytest.raises(network.NetworkError) as raised:
        control.request(NetworkRequest(power=RadioPower.LOW))
    assert raised.value.details == {"reason": "unavailable"}


def test_a_placed_switch_counts_until_the_helper_answers(pi):
    pi.write_state(own_ssid="Stowly-Keller")
    pi.later(1)
    pi.control.request(NetworkRequest(mode=NetworkMode.OWN))
    # Der Helfer hat den Auftrag abgeholt, aber noch nichts geschrieben.
    pi.request.unlink()
    pi.later(5)
    assert pi.control.info().switching
    # Er schreibt „Wechsel läuft", dann „fertig".
    pi.later(network.CACHE_S)
    pi.write_state(own_ssid="Stowly-Keller", switching=True, since=pi.clock.now)
    assert pi.control.info().switching
    pi.later(network.CACHE_S)
    pi.write_state(mode=NetworkMode.OWN, own_ssid="Stowly-Keller")
    assert not pi.control.info().switching


def test_a_placed_switch_without_answer_stops_counting(pi):
    pi.write_state(own_ssid="Stowly-Keller")
    pi.later(1)
    pi.control.request(NetworkRequest(mode=NetworkMode.OWN))
    pi.request.unlink()
    pi.later(network.PLACED_GRACE_S)
    assert not pi.control.info().switching


def test_a_clock_set_back_does_not_stretch_the_wait(pi):
    # Kurz nach dem Start stellt NTP die Uhrzeit des Pi (ohne Uhr mit Batterie) womöglich zurück. Die Frist
    # läuft nach der monotonen Zeit ab, nicht nach der Uhrzeit.
    pi.write_state(own_ssid="Stowly-Keller")
    pi.later(1)
    pi.control.request(NetworkRequest(mode=NetworkMode.OWN))
    pi.request.unlink()
    pi.wall.now -= 3600
    pi.later(1)
    pi.write_state(own_ssid="Stowly-Keller", error="own_failed")
    assert pi.control.info().switching  # Die Datei wirkt älter als der Auftrag.
    pi.later(network.PLACED_GRACE_S)
    info = pi.control.info()
    assert not info.switching and info.error == network.ERRORS["own_failed"]


def test_a_failed_switch_shows_its_reason_at_once(pi):
    pi.write_state(own_ssid="Stowly-Keller")
    pi.later(1)
    pi.control.request(NetworkRequest(mode=NetworkMode.OWN))
    pi.request.unlink()
    pi.later(1)
    pi.write_state(own_ssid="Stowly-Keller", error="own_conflict")
    info = pi.control.info()
    assert not info.switching and info.error == network.ERRORS["own_conflict"]


# --- setup() ---------------------------------------------------------------------------------------------------------


FIRST = NetworkSetup(ssid="Stowly-Keller", password=PASSWORD)
REMOVE = NetworkSetup(remove=True)


def setup_error(pi: Pi, wanted: NetworkSetup) -> network.NetworkError:
    with pytest.raises(network.NetworkError) as raised:
        pi.control.setup(wanted)
    assert PASSWORD not in raised.value.message
    return raised.value


def test_setting_up_answers_with_the_state_after_it(pi):
    pi.write_state()
    pi.helper_answers("ok", own_ssid="Stowly-Keller")
    answered = pi.helper

    def helper() -> None:
        if os.name == "posix":
            assert stat.S_IMODE(pi.request.stat().st_mode) == 0o600
        answered()

    pi.helper = helper
    assert pi.control.setup(FIRST) == NetworkInfo(
        mode=NetworkMode.HOME,
        address=PI,
        own_ssid="Stowly-Keller",
        power=RadioPower.NORMAL,
        switching=False,
        persistent=True,
        error=None,
        can_set_up=True,
    )
    (order,) = pi.taken
    assert order.setup == FIRST
    assert list(pi.request_dir.iterdir()) == []


@pytest.mark.parametrize(
    "wanted",
    [
        NetworkSetup(ssid="Stowly-Drucker"),
        NetworkSetup(password=PASSWORD),
        NetworkSetup(channel=11),
        NetworkSetup(country="AT"),
    ],
    ids=["name", "passwort", "kanal", "land"],
)
def test_once_set_up_every_value_can_change_alone(pi, wanted):
    """Der Auftrag nennt nur, was sich ändert: Was bisher gilt, kennt allein der Helfer."""
    pi.write_state(own_ssid="Stowly-Keller")
    pi.helper_answers("ok", own_ssid="Stowly-Keller")
    pi.control.setup(wanted)
    assert [order.setup for order in pi.taken] == [wanted]


@pytest.mark.parametrize(
    "wanted",
    [
        NetworkSetup(ssid="Stowly-Keller"),
        NetworkSetup(password=PASSWORD, channel=11),
        NetworkSetup(channel=1),
    ],
    ids=["ohne-passwort", "ohne-namen", "nur-kanal"],
)
def test_the_first_setup_needs_name_and_password(pi, wanted):
    pi.write_state()
    error = setup_error(pi, wanted)
    assert (error.status, error.code, error.details) == (400, ServiceError.INVALID_REQUEST.value, None)
    assert "'ssid'" in error.message and "'password'" in error.message
    assert not pi.request.exists()


def test_removing_what_is_not_there_places_nothing(pi):
    pi.write_state()
    assert pi.control.setup(REMOVE) == pi.control.info()
    assert not pi.request.exists()


def test_removing_what_is_there(pi):
    pi.write_state(own_ssid="Stowly-Keller")
    pi.helper_answers("ok")
    assert pi.control.setup(REMOVE).own_ssid is None
    assert [order.setup for order in pi.taken] == [REMOVE]


@pytest.mark.parametrize("wanted", [FIRST, REMOVE], ids=["einrichten", "entfernen"])
def test_in_the_own_network_nothing_is_set_up(pi, wanted):
    pi.write_state(mode=NetworkMode.OWN, own_ssid="Stowly-Keller")
    error = setup_error(pi, wanted)
    assert (error.status, error.details) == (409, {"reason": "own_active"})
    # Ohne Namen ist es das aus 0.7.x, noch nicht übernommen. Ins Heim-WLAN geht es von dort nicht.
    pi.write_state(mode=NetworkMode.OWN)
    assert setup_error(pi, wanted).details == {"reason": "takeover_unfinished"}
    assert not pi.request.exists()


def test_during_a_switch_nothing_is_set_up(pi):
    pi.write_state(own_ssid="Stowly-Keller", switching=True, since=pi.clock.now)
    assert setup_error(pi, FIRST).details == {"reason": "switching"}
    pi.write_state(own_ssid="Stowly-Keller")
    pi.place(b"mode=own\n")
    assert setup_error(pi, FIRST).details == {"reason": "switching"}
    assert pi.request.read_bytes() == b"mode=own\n"


@pytest.mark.parametrize(
    ("result", "reason"),
    [
        ("own_active", "own_active"),
        ("takeover_unfinished", "takeover_unfinished"),
        ("setup_failed", "setup_failed"),
        ("von_einem_neueren_helfer", "setup_failed"),
    ],
)
def test_the_helper_says_why_it_did_not_save(pi, result, reason):
    pi.write_state(own_ssid="Stowly-Keller")
    pi.helper_answers(result, own_ssid="Stowly-Keller")
    error = setup_error(pi, NetworkSetup(channel=11))
    assert (error.status, error.code) == (409, ServiceError.NETWORK_CONFLICT.value)
    assert (error.details, error.message) == ({"reason": reason}, network.SETUP_ERRORS[reason])


def test_an_order_nobody_takes_is_withdrawn_with_its_password(pi, caplog):
    pi.write_state()
    begin = pi.clock.now
    with caplog.at_level(logging.WARNING, logger="stowly_print.network"):
        assert setup_error(pi, FIRST).details == {"reason": "unavailable"}
    assert network.SETUP_WAIT_S <= pi.clock.now - begin <= network.SETUP_WAIT_S + 1
    assert list(pi.request_dir.iterdir()) == []
    assert not pi.control.info().switching
    # Darauf verweist die Fehlersuche (pi/README.md).
    (message,) = network_log(caplog)
    assert "holt seine Aufträge nicht ab" in message and "ist verworfen" in message
    assert PASSWORD not in message and "Stowly-Keller" not in message


def test_an_order_that_cannot_be_withdrawn_is_logged_without_its_content(pi, monkeypatch, caplog):
    pi.write_state()

    def refused(path: Path, *args, **kwargs) -> None:
        raise PermissionError(13, "Keine Berechtigung", str(path))

    def helper() -> None:
        monkeypatch.setattr(type(pi.request), "unlink", refused)

    pi.helper = helper
    with caplog.at_level(logging.WARNING, logger="stowly_print.network"):
        assert setup_error(pi, FIRST).details == {"reason": "unavailable"}
    (message,) = network_log(caplog)
    assert "ließ sich nicht zurücknehmen" in message
    assert PASSWORD not in message and "Stowly-Keller" not in message


def test_a_taken_order_without_an_answer(pi):
    """Der Helfer hat den Auftrag, antwortet aber nicht rechtzeitig. Vielleicht speichert er noch. Eine Antwort auf
    einen anderen Auftrag zählt nicht, und einen anderen, der jetzt daliegt, rührt der Dienst nicht an."""
    pi.write_state()

    def helper() -> None:
        if not pi.taken:
            pi.taken.append(access_point.take_request(pi.request, owner_uid=OWNER))
            pi.control.answer_file.write_bytes(b"ffffffff ok\n")
            pi.place(b"power=low\n")

    pi.helper = helper
    error = setup_error(pi, FIRST)
    assert (error.details, error.message) == ({"reason": "no_answer"}, network.NO_ANSWER)
    assert pi.taken[0].id != "ffffffff"
    assert pi.request.read_bytes() == b"power=low\n"


def test_while_the_service_waits_health_goes_on(pi):
    pi.write_state()
    pi.helper_answers("ok", own_ssid="Stowly-Keller")
    answered = pi.helper
    seen: list[NetworkInfo] = []

    def helper() -> None:
        # In einem eigenen Thread: Hielte der Dienst die Sperre, hinge der Test sonst statt zu scheitern.
        health = threading.Thread(target=lambda: seen.append(pi.control.info()), daemon=True)
        health.start()
        health.join(timeout=10)
        answered()

    pi.helper = helper
    # Auch was in der Wartezeit gelesen und behalten wurde, verdeckt den neuen Namen nicht.
    assert pi.control.setup(FIRST).own_ssid == "Stowly-Keller"
    assert [info.own_ssid for info in seen] == [None]
    assert pi.control.info().own_ssid == "Stowly-Keller"


def test_neither_name_nor_password_reach_the_log(pi, caplog):
    pi.write_state()
    with caplog.at_level(logging.DEBUG):
        setup_error(pi, FIRST)
        pi.helper_answers("setup_failed")
        setup_error(pi, FIRST)
        pi.helper_answers("ok", own_ssid="Stowly-Keller")
        pi.control.setup(FIRST)
        pi.control.setup(REMOVE)
    lines = network_log(caplog)
    assert "WLAN: Auftrag für den Helfer abgelegt (eigenes WLAN einrichten)." in lines
    assert "WLAN: Auftrag für den Helfer abgelegt (eigenes WLAN entfernen)." in lines
    assert not any(word in line for line in lines for word in (PASSWORD, "Stowly-Keller"))


# --- control() -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "stays"),
    [(b"setup=write\nid=0a1b2c3d\npassword=geheim-und-lang-genug\n", False), (b"mode=own\n", True)],
    ids=["einrichten", "umschalten"],
)
def test_at_the_start_a_left_setup_order_goes_and_a_switch_stays(pi, monkeypatch, tmp_path, data, stays):
    """Endete der Dienst, während ein Auftrag zum Einrichten wartete, läge das Passwort sonst bis zum Ausschalten da.
    Den zum Umschalten holt der Helfer noch ab."""
    unit = tmp_path / "stowly-network-request.path"
    unit.write_text("[Path]\n", encoding="ascii")
    monkeypatch.setattr(network, "HELPER_UNIT", unit)
    monkeypatch.setattr(network, "HelperControl", lambda: pi.control)
    monkeypatch.setattr(network, "_control", None)
    monkeypatch.setattr(sys, "platform", "linux")
    pi.place(data)
    pi.control.partial_file.write_bytes(data)
    assert network.control() is pi.control
    assert [entry.name for entry in pi.request_dir.iterdir()] == ([network.REQUEST_NAME] if stays else [])


def test_without_the_helper_there_is_no_control(monkeypatch, tmp_path):
    monkeypatch.setattr(network.HelperControl, "discard_setup", lambda _self: None)  # räumte unter /run auf
    monkeypatch.setattr(network, "_control", None)
    monkeypatch.setattr(network, "HELPER_UNIT", tmp_path / "stowly-network-request.path")
    monkeypatch.setattr(sys, "platform", "linux")
    assert network.control() is None
    (tmp_path / "stowly-network-request.path").write_text("[Path]\n", encoding="ascii")
    found = network.control()
    assert isinstance(found, network.HelperControl)
    assert network.control() is found
    monkeypatch.setattr(sys, "platform", "win32")
    assert network.control() is None


def test_the_error_carries_status_code_and_reason():
    error = network.NetworkError("Satz.", reason="switching")
    assert (error.status, error.code, error.message, error.details) == (
        409,
        "network_conflict",
        "Satz.",
        {"reason": "switching"},
    )
