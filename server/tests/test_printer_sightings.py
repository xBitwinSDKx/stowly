"""Was Stowly über den Druckdienst eines Pi weiß, ohne ihn zu fragen (seit 0.9.0): seine Version, wie sie zuletzt
bekannt wurde, und das Gerät, das ihn zuletzt sah (``pairing.seen_version``, ``sync/changes.py``).

Anders als in ``test_pi_pairing`` ist die CA hier die echte: ``GET /api/setup`` fragt sie nach ihren Angaben.
Koppeln und Abgleich haben eine gemeinsame, angehaltene Uhr: Ob eine Sichtung vor oder nach dem Koppeln war,
entscheidet der Vergleich ihrer Zeiten.
"""

import dataclasses
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support import Device, ServerClock, statuses
from test_pi_pairing import (
    HTTP_ORIGIN,
    PI_IP,
    FakeTls,
    code_of,
    create,
    csr_maker,
    fake_sysfs,
    make_direct_printer,
    new_csr,
    pair,
    pair_body,
    server_post,
)

from stowly import pairing
from stowly.config import Settings
from stowly.contract import ids
from stowly.contract.api import PI_PAIRING_TTL_S
from stowly_print import pairing as pi_side

READY = {"reachable": True, "ready": True, "media_detected": True, "errors": []}


@pytest.fixture
def settings(settings: Settings, tmp_path: Path) -> Settings:
    """Wie im Image: mit HTTPS und dem Paket für den Pi."""
    bundle = tmp_path / "pi-bundle.tar.gz"
    bundle.write_bytes(b"ein-paket")
    return dataclasses.replace(settings, https_port=8443, pi_bundle=bundle)


@pytest.fixture
def clock(clock: ServerClock, monkeypatch: pytest.MonkeyPatch) -> ServerClock:
    monkeypatch.setattr(pairing, "now", clock.now)
    return clock


def couple(device: Device, version: str, **body: Any) -> str:
    """Koppelt einen Pi, dessen Druckdienst diese Version hat; liefert die ID des Druckers."""
    code = code_of(create(device.client, device, **body))
    response = pair(device.client, pair_body(code, new_csr()[1], version=version))
    assert response.status_code == 200, response.text
    return response.json()["printer_id"]


def sees(device: Device, printer_id: str, version: str | None, *, age: float = 0.0) -> None:
    """``device`` meldet, was es am Druckdienst sah; ohne ``version`` wie eine App vor 0.9.0."""
    named = {} if version is None else {"version": version}
    report = device.cmd("printer.report", age=age, printer_id=printer_id, status=READY, **named)
    assert statuses(device.sync([report])) == [("applied", None)]


def in_setup(device: Device, printer_id: str) -> dict[str, Any] | None:
    """Der Eintrag des Druckers in ``GET /api/setup``."""
    response = device.client.get("/api/setup", headers=device.headers)
    assert response.status_code == 200, response.text
    entries = {entry["printer_id"]: entry for entry in response.json()["paired_printers"]}
    return entries.get(printer_id)


def shown(device: Device, printer_id: str) -> tuple[str | None, str | None]:
    """Die Version, wie ``device`` sie erfährt: aus ``GET /api/setup`` und mit dem Abgleich."""
    entry = in_setup(device, printer_id)
    device.sync()
    return entry and entry["version"], device.printer_status[printer_id]["version"]


# --- Version ---------------------------------------------------------------------------------------


def test_a_sighting_brings_the_new_version_to_every_device(make_device, clock):
    """Dem Server nennt der Pi seine Version nur beim Koppeln. Ein Gerät, das ihn nie sieht, erfährt eine neuere
    allein über das, das ihn sah."""
    phone, tablet = make_device("Handy"), make_device("Tablet")
    pi = couple(phone, "0.7.1")
    sees(phone, pi, "0.7.1")
    assert [shown(device, pi) for device in (phone, tablet)] == [("0.7.1", "0.7.1")] * 2
    before = in_setup(phone, pi)
    clock.advance(60)
    sees(phone, pi, "0.8.0")
    assert [shown(device, pi) for device in (phone, tablet)] == [("0.8.0", "0.8.0")] * 2
    # Der Rest bleibt vom Koppeln, vor allem der Ablauf des Zertifikats, vor dem die App warnt.
    assert in_setup(phone, pi) == {**before, "version": "0.8.0"}


def test_a_sighting_from_before_the_pairing_changes_nothing(make_device, clock):
    """Ein Gerät ohne Netz meldet später, was es vor dem neuen Koppeln sah."""
    phone, tablet = make_device("Handy"), make_device("Tablet")
    pi = couple(phone, "0.7.1")
    clock.advance(600)
    assert couple(phone, "0.8.0", printer_id=pi) == pi
    sees(tablet, pi, "0.7.1", age=1)
    assert shown(phone, pi) == ("0.8.0", "0.8.0")
    # Von zwei gelungenen Kopplungen zählt die jüngste, auch für eine Sichtung danach.
    clock.advance(60)
    sees(tablet, pi, "0.9.0", age=1)
    assert shown(phone, pi) == ("0.9.0", "0.9.0")


def test_after_pairing_again_the_version_of_that_pairing_counts(make_device, clock):
    phone, tablet = make_device("Handy"), make_device("Tablet")
    pi = couple(phone, "0.7.1")
    clock.advance(60)
    sees(phone, pi, "0.8.0")
    assert shown(tablet, pi) == ("0.8.0", "0.8.0")
    clock.advance(60)
    couple(phone, "0.9.0", printer_id=pi)
    # Auch mit dem Abgleich gleich, nicht erst nach der nächsten Sichtung.
    assert shown(tablet, pi) == ("0.9.0", "0.9.0")


def test_a_report_without_a_version_keeps_the_known_one(make_device, clock):
    phone = make_device("Handy")
    pi = couple(phone, "0.7.1")
    for seen, known in ((None, "0.7.1"), ("0.8.0", "0.8.0"), (None, "0.8.0")):
        clock.advance(60)
        sees(phone, pi, seen)
        assert shown(phone, pi) == (known, known)


def test_a_late_sighting_still_brings_a_newer_version(make_device, clock):
    """Das Handy sah den neuen Druckdienst im WLAN des Pi, ohne Server. Bis seine Meldung ankommt, hat ein Tablet
    mit einer App vor 0.9.0 ihn später gesehen: Es nennt keine Version, also zählt die des Handys."""
    phone, tablet = make_device("Handy"), make_device("Tablet")
    pi = couple(phone, "0.7.1")
    clock.advance(600)
    sees(tablet, pi, None)
    sees(phone, pi, "0.9.0", age=300)
    assert [shown(device, pi) for device in (phone, tablet)] == [("0.9.0", "0.9.0")] * 2
    # Der Zustand bleibt der jüngere, und eine ältere Version macht eine verspätete Meldung nie daraus.
    assert tablet.printer_status[pi]["device_name"] == "Tablet"
    sees(phone, pi, "0.8.0", age=200)
    assert shown(tablet, pi) == ("0.9.0", "0.9.0")
    # Vor der letzten Kopplung gesehen: Dann gilt die Version der Kopplung.
    clock.advance(60)
    couple(phone, "0.8.0", printer_id=pi)
    clock.advance(60)
    sees(tablet, pi, None)
    sees(phone, pi, "0.9.0", age=90)
    assert shown(tablet, pi) == ("0.8.0", "0.8.0")


def test_without_a_pairing_the_version_stays_unknown(make_device):
    phone = make_device("Handy")
    by_hand = make_direct_printer(phone)
    sees(phone, by_hand, "0.8.0")
    assert shown(phone, by_hand) == (None, None)


@pytest.mark.parametrize("cancelled", [True, False], ids=["abgebrochen", "abgelaufen"])
def test_a_pairing_that_was_never_completed_does_not_count(client, make_device, clock, cancelled):
    """Beim Melden nennt der Pi die Version aus dem Paket; eingespielt ist sie da noch nicht."""
    phone = make_device("Handy")
    paired, by_hand = couple(phone, "0.7.1"), make_direct_printer(phone)
    for pi in (paired, by_hand):
        clock.advance(60)
        created = create(client, phone, printer_id=pi).json()
        started = {"code": created["code"], "hostname": "stowly-drucker", "version": "0.8.0"}
        assert client.post("/api/pi/pair/start", json=started).status_code == 204
        if cancelled:
            path = f"/api/pi/pairings/{created['id']}"
            assert client.delete(path, headers=phone.headers).status_code == 204
        clock.advance(PI_PAIRING_TTL_S)
        sees(phone, pi, None)
    assert [shown(phone, pi) for pi in (paired, by_hand)] == [("0.7.1", "0.7.1"), (None, None)]
    clock.advance(60)
    for pi in (paired, by_hand):
        sees(phone, pi, "0.8.0")
    assert [shown(phone, pi) for pi in (paired, by_hand)] == [("0.8.0", "0.8.0"), (None, None)]


def test_a_late_sighting_of_a_deleted_printer_is_harmless(make_device, clock):
    phone, tablet = make_device("Handy"), make_device("Tablet")
    pi = couple(phone, "0.7.1")
    clock.advance(60)
    assert statuses(phone.sync([phone.cmd("printer.delete", printer_id=pi)])) == [("applied", None)]
    sees(tablet, pi, "0.8.0", age=1)
    assert shown(phone, pi) == (None, None)


def test_an_unreadable_pairing_costs_only_the_version(make_device, con):
    phone = make_device("Handy")
    pi = couple(phone, "0.7.1")
    con.execute("UPDATE pi_pairings SET pi = 'kaputt'")
    sees(phone, pi, "0.8.0")
    assert shown(phone, pi) == (None, None)


# --- Gerät -----------------------------------------------------------------------------------------


def test_the_state_names_the_device_that_saw_the_pi(client, make_device, clock, con):
    phone, tablet = make_device("Handy"), make_device("Tablet")
    pi = couple(phone, "0.8.0")

    def seen_by(device: Device) -> str | None:
        device.sync()
        return device.printer_status[pi]["device_name"]

    sees(phone, pi, "0.8.0")
    assert seen_by(tablet) == "Handy"
    path = f"/api/devices/{phone.id}"
    assert client.patch(path, json={"name": "Handy Küche"}, headers=tablet.headers).status_code == 200
    # Der neue Name kommt mit dem nächsten Abgleich, auch wenn seitdem niemand den Pi sah.
    assert seen_by(tablet) == "Handy Küche"
    # Abgemeldet bleibt es das Gerät, das den Pi sah.
    assert client.delete(path, headers=tablet.headers).status_code == 204
    assert seen_by(make_device("Laptop")) == "Handy Küche"
    # Nach dem Zurückspielen einer Sicherung kann es unbekannt sein: Der Zustand kommt aus ihr, die Geräte bleiben.
    con.execute("UPDATE printer_status SET device_id = ?", (ids.new_uuid(),))
    assert seen_by(make_device("PC")) is None


# --- Ein Update hält vor einem eigenen Zertifikat an -------------------------------------------------


class RaspberryPi:
    """Der echte Pi-Teil gegen diesen Server, in der Reihenfolge von pi/install.sh."""

    def __init__(
        self, client: TestClient, clock: ServerClock, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.clock = clock
        self.folder = folder
        self.monkeypatch = monkeypatch
        self.paths = pi_side.Paths(
            config=folder / "stowly-print.toml",
            tls=folder / "tls",
            state=folder / "pairing.json",
            own=folder / "eigen",
            sysfs=fake_sysfs(folder / "sys"),
        )
        self.common: dict[str, Any] = {
            "paths": self.paths,
            "post": server_post(client),
            "hostname": "stowly-drucker",
            "read_only": lambda: False,
        }

    def install(self, code: str, version: str) -> pi_side.Outcome:
        """Ein Lauf mit dem Paket ``version``: melden, zehn Minuten einspielen, koppeln. 0.7.1 kennt den Befehl
        ``cert`` nicht: Vor einem fremden Zertifikat hält das Update von dort deshalb erst beim Koppeln an."""
        self.monkeypatch.setattr(pi_side, "__version__", version)
        pi_side.announce(HTTP_ORIGIN, code, knows_cert=lambda: False, **self.common)
        self.clock.advance(minutes=10)
        return pi_side.pair(HTTP_ORIGIN, code, addresses=[PI_IP], make_csr=csr_maker(), **self.common)

    def put_own_certificate(self, folder: Path) -> None:
        """Zertifikat und Schlüssel einer anderen CA als pi.crt und pi.key nach ``folder``."""
        folder.mkdir(exist_ok=True)
        key, csr = csr_maker()(self.folder, "stowly-drucker")
        issued = FakeTls().sign_csr(csr, ips=[PI_IP], dns=[], days=90)
        (folder / "pi.crt").write_text(issued.certificate_pem, encoding="ascii")
        (folder / "pi.key").write_bytes(key)

    def cert_own(self) -> None:
        """Was ``cert --own`` hinterlässt; der Befehl selbst braucht root: [https] nennt Dateien in ``eigen/``."""
        own = self.paths.own
        self.put_own_certificate(own)
        config = pi_side.load_config(self.paths.config)
        assert config.https is not None
        https = dataclasses.replace(config.https, certificate=own / "pi.crt", key=own / "pi.key")
        text = pi_side.dump_config(dataclasses.replace(config, https=https))
        self.paths.config.write_text(text, encoding="utf-8")


@pytest.fixture
def raspberry(
    client: TestClient, clock: ServerClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> RaspberryPi:
    folder = tmp_path / "pi"
    folder.mkdir()
    return RaspberryPi(client, clock, folder, monkeypatch)


def stopped_update(phone: Device, raspberry: RaspberryPi) -> tuple[str, str]:
    """Gekoppelt mit 0.7.1, danach ein eigenes Zertifikat von Hand nach ``tls/`` gelegt. Das Update auf 0.8.0
    spielt den Druckdienst ein und hält beim Koppeln an; ``cert --own`` behält das Zertifikat. Liefert den
    Drucker und den Code, der noch nicht eingelöst ist."""
    client = phone.client
    pi = raspberry.install(code_of(create(client, phone)), "0.7.1").printer_id
    raspberry.put_own_certificate(raspberry.paths.tls)
    sees(phone, pi, "0.7.1")
    code = code_of(create(client, phone, printer_id=pi))
    with pytest.raises(pi_side.PairingStopped):
        raspberry.install(code, "0.8.0")
    raspberry.cert_own()
    return pi, code


def test_the_second_run_in_time_names_the_new_version(make_device, clock, raspberry):
    phone, tablet = make_device("Handy"), make_device("Tablet")
    pi, code = stopped_update(phone, raspberry)
    assert shown(tablet, pi) == ("0.7.1", "0.7.1")
    clock.advance(minutes=5)
    assert raspberry.install(code, "0.8.0").printer_id == pi
    assert shown(tablet, pi) == ("0.8.0", "0.8.0")


def test_after_a_second_run_too_late_a_sighting_names_the_new_version(make_device, clock, raspberry):
    """Der Code gilt ab dem ersten Melden 30 Minuten, das zweite verlängert ihn nicht. Der Druckdienst ist dann
    neu, gekoppelt ist der Pi noch mit dem alten."""
    phone, tablet = make_device("Handy"), make_device("Tablet")
    pi, code = stopped_update(phone, raspberry)
    clock.advance(minutes=15)
    with pytest.raises(pi_side.PairingError, match=pairing.EXPIRED):
        raspberry.install(code, "0.8.0")
    assert shown(tablet, pi) == ("0.7.1", "0.7.1")
    sees(phone, pi, "0.8.0")
    assert shown(tablet, pi) == ("0.8.0", "0.8.0")
