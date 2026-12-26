"""Das eigene WLAN des Pi: Adresse, Netz, Dateien und Auftrag (stowly_print/access_point.py; seit 0.8.0,
docs/plan-0.8.md, Teil 4, Wunsch 8; Einrichten auf Auftrag seit 0.9.0, docs/plan-0.9.md, Teil 2).

Alles läuft auf Dateien unter ``tmp_path``; nichts fasst ``/etc`` oder ``/run`` an.
"""

from __future__ import annotations

import dataclasses
import io
import json
import os
import shutil
import stat
import subprocess
import sys
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from pathlib import Path

import pytest
from wlan_support import HOSTAPD_07, OLD_AP, PI, address_unit_07, ip_json, make_certificate, undeletable

from stowly_print import access_point as ap
from stowly_print import network
from stowly_print.model import NetworkMode, NetworkSetup, RadioPower

PASSWORD = "geheim-und-lang-genug"
POSIX = os.name == "posix"


def address(text: str) -> IPv4Address:
    return IPv4Address(text)


def setup(**changes) -> ap.Setup:
    values = {"ssid": "Stowly-Keller", "password": PASSWORD, "country": "DE", "channel": 6}
    values.update(changes)
    return ap.Setup(**values)


def owner() -> int:
    return os.getuid() if hasattr(os, "getuid") else 0


# --- Netz und Bereich ---------------------------------------------------------------------------------------


def test_the_network_is_small_around_the_address():
    assert ap.small_network(address(PI)) == IPv4Network("192.168.1.16/28")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("192.168.1.16", "192.168.1.0/27"),  # Netzadresse des /28
        ("192.168.1.31", "192.168.1.0/26"),  # Rundruf des /28 und des /27
        ("172.16.0.0", None),  # Netzadresse bis /16: kein Netz
        ("10.0.255.255", None),  # Rundruf bis /16
    ],
)
def test_at_the_edge_the_network_grows(text, expected):
    found = ap.small_network(address(text))
    assert found == (IPv4Network(expected) if expected else None)


def test_the_range_for_the_phones_is_as_before_in_the_fallback():
    start, end = ap.dhcp_range(ap.FALLBACK.network, ap.FALLBACK.ip)
    assert (str(start), str(end)) == ("10.71.83.50", "10.71.83.150")


def test_in_a_small_network_the_range_starts_after_a_quarter():
    start, end = ap.dhcp_range(IPv4Network("192.168.1.16/28"), address(PI))
    assert (str(start), str(end)) == ("192.168.1.21", "192.168.1.30")


def test_if_the_pi_were_in_the_range_the_larger_side_next_to_it_is_used():
    start, end = ap.dhcp_range(IPv4Network("192.168.1.16/28"), address("192.168.1.25"))
    assert (str(start), str(end)) == ("192.168.1.17", "192.168.1.24")


@pytest.mark.parametrize("base", ["192.168.1.0/24", "10.71.83.0/24", "172.20.0.0/23"])
def test_the_phones_never_get_the_address_of_the_pi(base):
    for host in IPv4Network(base).hosts():
        if host == ap.AP_ADDRESS:
            continue
        found = ap.small_network(host)
        assert found is not None
        start, end = ap.dhcp_range(found, host)
        assert not start <= host <= end, host
        assert start <= end
        assert start in found and end in found
        assert found.network_address < start and end < found.broadcast_address


def test_a_network_without_four_more_addresses_is_too_small():
    with pytest.raises(ValueError):
        ap.dhcp_range(IPv4Network("192.168.1.16/30"), address("192.168.1.17"))


# --- --address -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["10.71.83.1/24", "192.168.50.1/24", "172.16.4.9/29", "10.2.0.1/16"])
def test_a_private_address_with_prefix_may_be_fixed(text):
    assert ap.parse_override(text) == IPv4Interface(text)


@pytest.mark.parametrize(
    "text",
    [
        "10.71.83.1",  # ohne Präfix
        "8.8.8.8/24",  # nicht privat
        "100.64.0.1/24",  # CGNAT, etwa ein VPN
        "192.168.1.1/30",  # zu klein
        "192.168.1.1/15",  # zu groß
        "192.168.1.0/24",  # Netzadresse
        "192.168.1.255/24",  # Rundruf
        "keine",
    ],
)
def test_anything_else_is_refused(text):
    with pytest.raises(ValueError):
        ap.parse_override(text)


# --- Plan: Wunsch 8 ---------------------------------------------------------------------------------------------


def test_the_pi_keeps_the_address_of_its_certificate():
    plan = ap.make_plan(interface="wlan0", override=None, certificate=[address(OLD_AP), address(PI)])
    assert plan.line() == "wlan0 192.168.1.20 28 192.168.1.21 192.168.1.30 certificate"


def test_without_a_usable_address_it_is_10_71_83_1_as_before():
    for certificate in ([], [address(OLD_AP)], [address("8.8.8.8")], [address("100.64.1.2")]):
        plan = ap.make_plan(interface="wlan0", override=None, certificate=certificate)
        assert plan.address == ap.FALLBACK
        assert plan.source == "fallback"


def test_address_always_wins():
    plan = ap.make_plan(
        interface="wlan0", override=IPv4Interface("192.168.50.1/24"), certificate=[address(PI)]
    )
    assert plan.line() == "wlan0 192.168.50.1 24 192.168.50.50 192.168.50.150 address"


def test_with_several_addresses_the_one_the_interface_has_wins():
    certificate = [address(PI), address("192.168.2.20")]
    current = ap.make_plan(
        interface="wlan0", override=None, certificate=certificate, current=[address("192.168.2.20")]
    )
    assert current.address == IPv4Interface("192.168.2.20/28")
    # Ohne Adresse an der Schnittstelle (beim Start): die vom letzten Wechsel, sonst die erste.
    hinted = ap.make_plan(
        interface="wlan0", override=None, certificate=certificate, hint=address("192.168.2.20")
    )
    assert hinted.address.ip == address("192.168.2.20")
    first = ap.make_plan(
        interface="wlan0", override=None, certificate=certificate, hint=address("192.168.9.9")
    )
    assert first.address.ip == address(PI)


def test_a_second_interface_in_the_same_network_is_a_conflict():
    plan = ap.make_plan(interface="wlan0", override=None, certificate=[address(PI)])
    interfaces = ap.parse_interfaces(ip_json(wlan0=f"{PI}/24", eth0="192.168.1.30/24"))
    assert [(name, str(found)) for name, found in ap.conflicts(plan, interfaces)] == [
        ("eth0", "192.168.1.30/24")
    ]
    elsewhere = ap.parse_interfaces(ip_json(wlan0=f"{PI}/24", eth0="192.168.7.30/24"))
    assert ap.conflicts(plan, elsewhere) == []


def test_the_output_of_ip_is_read_carefully():
    assert ap.parse_interfaces("") == {}
    assert ap.parse_interfaces("kein json") == {}
    assert ap.parse_interfaces('{"ifname": "wlan0"}') == {}
    found = ap.parse_interfaces(
        json.dumps(
            [
                {"ifname": "wlan0", "addr_info": [{"family": "inet", "local": PI, "prefixlen": 24}]},
                {"ifname": "eth0", "addr_info": [{"family": "inet6", "local": "fe80::1", "prefixlen": 64}]},
                {"ifname": "usb0", "addr_info": [{"family": "inet", "local": "kaputt", "prefixlen": True}]},
                {"addr_info": []},
            ]
        )
    )
    assert found == {"wlan0": [IPv4Interface(f"{PI}/24")], "eth0": [], "usb0": []}


# --- Zertifikat -------------------------------------------------------------------------------------------------


def test_the_certificate_is_the_one_the_service_uses(tmp_path):
    config = tmp_path / "stowly-print.toml"
    config.write_text(
        'token = "x"\n[https]\ncertificate = "tls/pi.crt"\nkey = "tls/pi.key"\n', encoding="utf-8"
    )
    assert ap.certificate_path(config) == tmp_path.resolve() / "tls" / "pi.crt"
    absolute = (tmp_path / "anderswo.crt").resolve()
    config.write_text(f"[https]\ncertificate = {json.dumps(str(absolute))}\n", encoding="utf-8")
    assert ap.certificate_path(config) == absolute


@pytest.mark.parametrize("text", ["token = 'x'\n", "[https]\nport = 8443\n", "[https\nkaputt"])
def test_without_https_there_is_no_certificate(tmp_path, text):
    config = tmp_path / "stowly-print.toml"
    config.write_text(text, encoding="utf-8")
    assert ap.certificate_path(config) is None
    assert ap.certificate_path(tmp_path / "fehlt.toml") is None


def test_the_addresses_come_from_subject_alt_name_in_their_order(tmp_path):
    path = make_certificate(tmp_path / "pi.crt", [PI, OLD_AP, "2001:db8::20", "192.168.2.20"])
    assert ap.certificate_addresses(path) == [address(PI), address(OLD_AP), address("192.168.2.20")]


def test_without_the_decoder_of_cpython_openssl_reads_it(tmp_path):
    path = make_certificate(tmp_path / "pi.crt", [PI, OLD_AP])
    openssl = shutil.which("openssl")
    if openssl is None and shutil.which("bash"):
        beside = Path(shutil.which("bash")).parent / "openssl.exe"
        openssl = str(beside) if beside.exists() else None
    if openssl is None:
        pytest.skip("kein openssl gefunden")
    assert ap.certificate_addresses(path, decode=None, openssl=openssl) == [address(PI), address(OLD_AP)]


def test_the_output_of_openssl_is_parsed():
    def run(command, **_):
        assert command[1:3] == ["x509", "-in"]
        text = "X509v3 Subject Alternative Name: \n    DNS:pi.local, IP Address:192.168.1.20, IP Address:FE80:0:0:0:0:0:0:1\n"
        return subprocess.CompletedProcess(command, 0, stdout=text, stderr="")

    assert ap.certificate_addresses(Path("pi.crt"), decode=None, run=run) == [address(PI)]

    def failing(command, **_):
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="unable to load certificate")

    assert ap.certificate_addresses(Path("pi.crt"), decode=None, run=failing) == []

    def missing(command, **_):
        raise FileNotFoundError("openssl")

    assert ap.certificate_addresses(Path("pi.crt"), decode=None, run=missing) == []


def test_a_missing_or_broken_certificate_has_no_addresses(tmp_path):
    def failing(command, **_):
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="")

    assert ap.certificate_addresses(tmp_path / "fehlt.crt", run=failing) == []
    broken = tmp_path / "kaputt.crt"
    broken.write_text("-----BEGIN CERTIFICATE-----\nkaputt\n-----END CERTIFICATE-----\n", encoding="ascii")
    assert ap.certificate_addresses(broken, run=failing) == []


# --- Das Eingerichtete -------------------------------------------------------------------------------------------


def test_the_setup_is_written_and_read_back(tmp_path):
    written = setup(channel=11, hidden=True, address=IPv4Interface("192.168.50.1/24"))
    path = tmp_path / "access-point.conf"
    path.write_text(ap.setup_text(written), encoding="utf-8")
    assert ap.read_setup(path) == written
    assert ap.read_setup(tmp_path / "fehlt.conf") is None


def test_the_setup_file_names_both_ways_to_change_it():
    comments = [line for line in ap.setup_text(setup()).splitlines() if line.startswith("#")]
    assert any("„WLAN des Pi …“" in line and "access-point.sh" in line for line in comments)


@pytest.mark.parametrize(
    "wanted",
    [{"ssid": "Stowly-Drucker"}, {"password": "neu-und-auch-lang"}, {"channel": 1}, {"country": "AT"}],
    ids=["name", "passwort", "kanal", "land"],
)
def test_what_an_order_does_not_name_stays(wanted):
    before = setup(
        country="CH",
        channel=11,
        hidden=True,
        interface="wlan1",
        address=IPv4Interface("192.168.50.1/24"),
    )
    assert ap.merge_setup(before, NetworkSetup(**wanted)) == dataclasses.replace(before, **wanted)


def test_the_first_setup_is_visible_on_channel_6_in_germany():
    first = NetworkSetup(ssid="Stowly-Keller", password=PASSWORD)
    assert ap.merge_setup(None, first) == ap.Setup("Stowly-Keller", PASSWORD, "DE", 6, False, "wlan0", None)
    for missing in (NetworkSetup(ssid="Stowly-Keller"), NetworkSetup(password=PASSWORD, channel=11)):
        with pytest.raises(ap.SetupError, match="fehlt der Name oder das Passwort"):
            ap.merge_setup(None, missing)


def test_the_password_never_shows_in_a_message():
    assert PASSWORD not in repr(setup())
    assert PASSWORD not in str(setup())


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"ssid": ""}, "Name"),
        ({"ssid": "x" * 33}, "Name"),
        ({"ssid": "Keller-Ä"}, "Name"),
        ({"password": "kurz"}, "Passwort"),
        ({"password": "x" * 64}, "Passwort"),
        ({"country": "de"}, "Land"),
        ({"channel": 14}, "Kanal"),
        ({"interface": "wlan0; reboot"}, "Schnittstelle"),
    ],
)
def test_a_bad_setup_is_refused(changes, message):
    with pytest.raises(ap.SetupError, match=message):
        ap.check_setup(setup(**changes))


@pytest.mark.parametrize(
    "text",
    [
        "ssid=a\n",  # unvollständig
        "ssid=Stowly-Keller\nssid=Zwei\n",
        "unbekannt=1\n",
        "kaputt\n",
    ],
)
def test_a_broken_setup_file_means_not_set_up(tmp_path, text):
    path = tmp_path / "access-point.conf"
    path.write_text(text, encoding="utf-8")
    assert ap.read_setup(path) is None


def test_a_setup_of_0_7_is_taken_over():
    taken = ap.setup_from_07(HOSTAPD_07, address_unit_07())
    assert taken == setup(channel=11)
    # Eine andere Adresse als die Vorgabe war --address und bleibt fest.
    fixed = ap.setup_from_07(HOSTAPD_07, address_unit_07("192.168.50.1/24"))
    assert fixed.address == IPv4Interface("192.168.50.1/24")
    assert ap.setup_from_07(
        HOSTAPD_07.replace("ignore_broadcast_ssid=0", "ignore_broadcast_ssid=1"), None
    ).hidden


def test_a_foreign_hostapd_conf_is_not_taken_over():
    with pytest.raises(ap.SetupError):
        ap.setup_from_07(HOSTAPD_07.replace("geschrieben von pi/access-point.sh", "von Hand"), None)
    with pytest.raises(ap.SetupError):
        ap.setup_from_07(HOSTAPD_07.replace("channel=11", "channel=99"), None)


def test_taken_over_beside_a_cable_in_the_network_of_the_certificate_is_a_conflict():
    taken = ap.setup_from_07(HOSTAPD_07, address_unit_07())
    # Das alte eigene WLAN läuft noch unter 10.71.83.1; eth0 hängt im Heimnetz.
    cable = ap.parse_interfaces(ip_json(wlan0=f"{OLD_AP}/24", eth0=f"{PI}/24"))
    found = ap.migration_conflict(taken, certificate=[address(PI), address(OLD_AP)], interfaces=cable)
    assert found == f"eth0 liegt im selben Netz wie {PI} aus dem Zertifikat"
    # Ohne zweite Schnittstelle gilt die Adresse aus dem Zertifikat; eine feste Adresse bleibt, wie sie ist.
    alone = ap.parse_interfaces(ip_json(wlan0=f"{OLD_AP}/24"))
    for interfaces in (alone, {}):
        assert ap.migration_conflict(taken, certificate=[address(PI)], interfaces=interfaces) is None
    fixed = ap.setup_from_07(HOSTAPD_07, address_unit_07("192.168.50.1/24"))
    assert ap.migration_conflict(fixed, certificate=[address(PI)], interfaces=cable) is None
    # Stößt das Zertifikat schon jetzt an, nennt der Grund diese Schnittstelle (hier ein WLAN-Stick im Heim-WLAN).
    stick = ap.parse_interfaces(
        ip_json(wlan0=f"{OLD_AP}/24", eth0="192.168.7.30/24", wlan1="192.168.1.25/24")
    )
    found = ap.migration_conflict(taken, certificate=[address(PI)], interfaces=stick)
    assert found == f"wlan1 liegt im selben Netz wie {PI} aus dem Zertifikat"


@pytest.mark.parametrize(
    "certificate",
    [[], [OLD_AP], ["192.168.7.20", OLD_AP]],
    ids=["ohne", "nur-10.71.83.1", "frueheres-heimnetz"],
)
def test_taken_over_beside_a_cable_in_the_home_network_keeps_10_71_83_1(certificate):
    """install.sh übernimmt vor dem Koppeln. Das läuft dann über das Kabel und setzt dessen Adresse an die
    erste Stelle des Zertifikats; das Netz um sie läge in dem von eth0. Was das Zertifikat jetzt nennt, zählt
    dafür nicht."""
    taken = ap.setup_from_07(HOSTAPD_07, address_unit_07())
    cable = ap.parse_interfaces(ip_json(wlan0=f"{OLD_AP}/24", eth0="192.168.1.30/24"))
    found = ap.migration_conflict(
        taken, certificate=[address(entry) for entry in certificate], interfaces=cable
    )
    assert found == "eth0 hängt mit 192.168.1.30/24 im Heimnetz"
    # Nach dem Koppeln über das Kabel stieße die Adresse aus dem Zertifikat mit eth0 zusammen.
    paired = ap.make_plan(
        interface="wlan0", override=None, certificate=[address("192.168.1.30"), address(OLD_AP)]
    )
    assert ap.conflicts(paired, cable) == [("eth0", IPv4Interface("192.168.1.30/24"))]


@pytest.mark.parametrize("other", ["169.254.10.20/16", "100.64.0.5/10", None])
def test_a_second_interface_outside_the_home_network_is_no_conflict(other):
    """Nur eine Adresse, die fürs eigene WLAN taugte, käme beim Koppeln vorn ins Zertifikat: Link-local (ohne
    DHCP), ein VPN im Adressraum der Anbieter oder eine Schnittstelle ohne Adresse zählen nicht."""
    taken = ap.setup_from_07(HOSTAPD_07, address_unit_07())
    interfaces = ap.parse_interfaces(ip_json(wlan0=f"{OLD_AP}/24", eth0=other))
    assert (
        ap.migration_conflict(taken, certificate=[address(PI), address(OLD_AP)], interfaces=interfaces)
        is None
    )


# --- Modus und Reichweite ---------------------------------------------------------------------------------------


def test_mode_and_power_are_kept_in_one_file(tmp_path):
    path = tmp_path / "network.conf"
    saved = ap.Saved(NetworkMode.OWN, RadioPower.LOW, address(PI))
    ap.write_atomic(path, ap.saved_text(saved), 0o644)
    assert ap.read_saved(path) == saved
    assert path.read_bytes().count(b"\r") == 0


@pytest.mark.parametrize(
    "text",
    [
        "",
        "mode=keller\n",
        "mode=own\nmode=home\n",
        "power=low\n",
        "mode=own\nfremd=1\n",
        "mode=own\naddress=x\n",
    ],
)
def test_a_missing_or_broken_file_means_home(tmp_path, text):
    path = tmp_path / "network.conf"
    path.write_text(text, encoding="ascii")
    assert ap.read_saved(path) == ap.Saved()
    assert ap.read_saved(tmp_path / "fehlt.conf") == ap.Saved(NetworkMode.HOME, RadioPower.NORMAL, None)


@pytest.mark.skipif(not POSIX, reason="Dateirechte gibt es so nur unter POSIX")
def test_files_get_their_rights_from_the_start(tmp_path):
    path = tmp_path / "geheim.conf"
    ap.write_atomic(path, "x\n", 0o600)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [entry.name for entry in tmp_path.iterdir()] == ["geheim.conf"]


# --- Auftrag ------------------------------------------------------------------------------------------------------


def test_a_valid_request_is_taken_and_deleted(tmp_path):
    path = tmp_path / "network-request"
    path.write_bytes(network.request_line(NetworkMode.OWN, RadioPower.LOW).encode("ascii"))
    assert ap.take_request(path, owner_uid=owner()) == (NetworkMode.OWN, RadioPower.LOW)
    assert not path.exists()


def test_an_order_to_set_up_is_taken_and_deleted(tmp_path):
    path = tmp_path / "network-request"
    order = network.SetupOrder("0a1b2c3d", NetworkSetup(ssid="Stowly-Keller", password=PASSWORD, channel=11))
    path.write_bytes(network.setup_lines(order).encode("ascii"))
    assert ap.take_request(path, owner_uid=owner()) == order
    assert not path.exists()


def test_a_request_that_cannot_be_deleted_is_not_carried_out(tmp_path):
    """Sonst käme er gleich noch einmal an die Reihe, und das ohne Ende (pi/network.sh)."""
    path = tmp_path / "auftrag" / "network-request"
    path.parent.mkdir()
    path.write_bytes(b"mode=own\n")
    with undeletable(path), pytest.raises(ap.RequestError, match="nicht löschen"):
        ap.take_request(path, owner_uid=owner())
    assert path.exists()


def test_without_a_request_there_is_nothing(tmp_path):
    with pytest.raises(FileNotFoundError):
        ap.take_request(tmp_path / "network-request", owner_uid=owner())


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"mode=own " + b"x" * 60, "zu groß"),
        (b"mode=reboot\n", "unbekanntes Wort"),
        (b"mode=own; reboot\n", "unbekanntes Wort"),
        (b"mode=own\nmode=home\n", "unbekanntes Wort"),
        (b"mode=own mode=home\n", "doppelter Schlüssel"),
        (b"", "leer"),
        ("mode=öwn\n".encode(), "kein ASCII"),
        (b"setup=write\nid=0a1b2c3d\nssid=" + b"x" * 300 + b"\n", "zu groß"),
        (b"setup=write\nid=0a1b2c3d\npassword=kurz\n", "'password' muss 8 bis 63"),
    ],
)
def test_an_invalid_request_is_discarded(tmp_path, data, reason):
    path = tmp_path / "network-request"
    path.write_bytes(data)
    with pytest.raises(ap.RequestError, match=reason):
        ap.take_request(path, owner_uid=owner())
    assert not path.exists()


def test_a_request_of_another_owner_is_discarded(tmp_path):
    path = tmp_path / "network-request"
    path.write_bytes(b"mode=own\n")
    with pytest.raises(ap.RequestError, match="Eigentümer"):
        ap.take_request(path, owner_uid=owner() + 1)
    assert not path.exists()


def test_a_directory_instead_of_a_request_is_removed(tmp_path):
    path = tmp_path / "network-request"
    path.mkdir()
    if shutil.rmtree.avoids_symlink_attacks:  # sonst nur ein leeres (Windows)
        (path / "darin").mkdir()
        (path / "darin" / "datei").write_bytes(b"x")
    with pytest.raises(ap.RequestError):
        ap.take_request(path, owner_uid=owner())
    assert not path.exists()


def symlink_or_skip(target: Path, link: Path) -> None:
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("Verweise darf dieser Benutzer hier nicht anlegen")


@pytest.mark.parametrize("data", [b"mode=own\n", b"setup=remove\nid=0a1b2c3d\n"])
def test_a_link_is_never_followed(tmp_path, data):
    target = tmp_path / "ziel"
    target.write_bytes(data)
    link = tmp_path / "network-request"
    symlink_or_skip(target, link)
    with pytest.raises(ap.RequestError, match="Verweis"):
        ap.take_request(link, owner_uid=owner())
    assert not link.is_symlink() and not link.exists()
    assert target.read_bytes() == data


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="ohne FIFOs (Windows)")
def test_a_fifo_does_not_block(tmp_path):
    path = tmp_path / "network-request"
    os.mkfifo(path)
    with pytest.raises(ap.RequestError, match="gewöhnliche"):
        ap.take_request(path, owner_uid=owner())
    assert not path.exists()


@pytest.mark.skipif(not POSIX, reason="harte Verweise prüft nur POSIX")
def test_a_hard_link_is_discarded(tmp_path):
    target = tmp_path / "ziel"
    target.write_bytes(b"mode=own\n")
    path = tmp_path / "network-request"
    os.link(target, path)
    with pytest.raises(ap.RequestError, match="Name"):
        ap.take_request(path, owner_uid=owner())
    assert target.exists() and not path.exists()


# --- Dateien für hostapd und dnsmasq ------------------------------------------------------------------------------


def test_hostapd_gets_wpa2_and_the_setup():
    text = ap.hostapd_conf(setup(channel=11, hidden=True))
    lines = text.splitlines()
    for expected in (
        "interface=wlan0",
        "driver=nl80211",
        "ssid=Stowly-Keller",
        "country_code=DE",
        "channel=11",
        "ignore_broadcast_ssid=1",
        "wpa=2",
        "rsn_pairwise=CCMP",
        f"wpa_passphrase={PASSWORD}",
    ):
        assert expected in lines


def test_dnsmasq_only_hands_out_addresses_on_the_interface(tmp_path):
    plan = ap.make_plan(interface="wlan0", override=None, certificate=[address(PI)])
    lines = ap.dnsmasq_conf(plan, tmp_path).splitlines()
    for expected in (
        "port=0",
        "interface=wlan0",
        "bind-interfaces",
        "dhcp-authoritative",
        "dhcp-range=192.168.1.21,192.168.1.30,255.255.255.240,12h",
        "dhcp-option=option:router,192.168.1.20",
        f"dhcp-leasefile={tmp_path / 'dnsmasq.leases'}",
    ):
        assert expected in lines
    # Kein DNS, kein Weiterleiten von Namen, kein zweiter Server.
    assert not any(
        line.startswith(("server=", "address=", "dhcp-option=option:dns", "dhcp-option=6")) for line in lines
    )


# --- Zustand -------------------------------------------------------------------------------------------------------


def test_the_state_says_whether_the_mode_survives_power_off():
    saved = ap.Saved(NetworkMode.OWN, RadioPower.NORMAL)
    own = ap.build_state(
        mode=NetworkMode.OWN,
        switching=False,
        error=None,
        power=RadioPower.NORMAL,
        interface="wlan0",
        address=PI,
        txpower="31.00",
        setup=setup(),
        saved=saved,
    )
    assert own.persistent and own.own_ssid == "Stowly-Keller" and own.since is None
    # Ohne Eingerichtetes startet der Pi im Heim-WLAN, was immer gespeichert ist.
    orphan = ap.build_state(
        mode=NetworkMode.OWN,
        switching=False,
        error=None,
        power=RadioPower.NORMAL,
        interface="wlan0",
        address=None,
        txpower=None,
        setup=None,
        saved=saved,
    )
    assert not orphan.persistent and orphan.own_ssid is None
    switching = ap.build_state(
        mode=NetworkMode.HOME,
        switching=True,
        error="own_failed",
        power=RadioPower.LOW,
        interface="wlan0",
        address=None,
        txpower=None,
        setup=setup(),
        saved=saved,
        clock=lambda: 123.5,
    )
    assert switching.since == 123.5 and not switching.persistent
    # Das eigene WLAN aus 0.7.x, nicht übernommen: Es startet bei jedem Start von selbst wieder.
    old = {"switching": False, "error": None, "power": RadioPower.NORMAL, "interface": "wlan0"}
    old.update(address=None, txpower=None, setup=None, saved=ap.Saved(), from_07=True)
    running = ap.build_state(mode=NetworkMode.OWN, **old)
    assert running.persistent and running.own_ssid is None
    assert not ap.build_state(mode=NetworkMode.HOME, **old).persistent
    with pytest.raises(ValueError):
        ap.build_state(
            mode=NetworkMode.HOME,
            switching=False,
            error="ausgedacht",
            power=RadioPower.LOW,
            interface="wlan0",
            address=None,
            txpower=None,
            setup=None,
            saved=saved,
        )


def test_status_in_sentences():
    state = network.HelperState(
        mode=NetworkMode.OWN,
        address=PI,
        own_ssid="Stowly-Keller",
        power=RadioPower.LOW,
        persistent=False,
        error="power_failed",
        txpower="6.00",
    )
    lines = ap.describe(state, ap.Saved(NetworkMode.HOME))
    assert lines[0] == "WLAN: eigenes WLAN „Stowly-Keller“, gilt nur bis zum Ausschalten"
    assert "Reichweite im eigenen WLAN: gering, wirksam laut iw: 6.00 dBm" in lines
    assert f"Letzter Fehler: {network.ERRORS['power_failed']}" in lines
    assert ap.describe(state, ap.Saved(), short=True) == [lines[0]]
    assert ap.describe(None, ap.Saved())[0].startswith("WLAN: unbekannt")
    # Das eigene WLAN läuft, ist aber nicht eingerichtet (aus 0.7.x, nicht übernommen): ohne Namen.
    old = network.HelperState(mode=NetworkMode.OWN, address=OLD_AP)
    lines = ap.describe(old, ap.Saved())
    assert lines[0] == "WLAN: eigenes WLAN, gilt auch nach Strom aus und an"
    assert lines[3] == (
        "Eigenes WLAN: läuft, aber nicht mit access-point.sh eingerichtet (etwa aus 0.7.x); "
        "umschalten geht erst danach"
    )
    home = ap.describe(network.HelperState(mode=NetworkMode.HOME), ap.Saved())
    assert home[3] == (
        "Eigenes WLAN: nicht eingerichtet (in Stowly beim Drucker unter „WLAN des Pi …“ oder mit access-point.sh)"
    )


# --- Aufruf aus den Skripten -------------------------------------------------------------------------------------


def run(monkeypatch, capsys, *arguments: str, stdin: str = "") -> tuple[int, str, str]:
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    code = ap.main(list(arguments))
    out, err = capsys.readouterr()
    return code, out, err


@pytest.fixture
def files(tmp_path):
    """Konfiguration mit Zertifikat für 192.168.1.20 und 10.71.83.1, Eingerichtetes, Ordner für /run."""
    etc = tmp_path / "etc"
    make_certificate(etc / "tls" / "pi.crt", [PI, OLD_AP])
    (etc / "stowly-print.toml").write_text('[https]\ncertificate = "tls/pi.crt"\n', encoding="utf-8")
    (etc / "access-point.conf").write_text(ap.setup_text(setup()), encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    return etc, run_dir


def test_plan_writes_the_files_for_hostapd_and_dnsmasq(monkeypatch, capsys, files):
    etc, run_dir = files
    code, out, err = run(
        monkeypatch,
        capsys,
        "plan",
        "--config", str(etc / "stowly-print.toml"),
        "--setup", str(etc / "access-point.conf"),
        "--out", str(run_dir),
        stdin=ip_json(wlan0=f"{PI}/24"),
    )  # fmt: skip
    assert (code, err) == (0, "")
    assert out == "wlan0 192.168.1.20 28 192.168.1.21 192.168.1.30 certificate\n"
    assert f"wpa_passphrase={PASSWORD}" in (run_dir / "hostapd.conf").read_text(encoding="utf-8")
    assert "dhcp-range=192.168.1.21,192.168.1.30" in (run_dir / "dnsmasq.conf").read_text(encoding="utf-8")
    if POSIX:
        assert stat.S_IMODE((run_dir / "hostapd.conf").stat().st_mode) == 0o600
    assert PASSWORD not in out + err


def test_plan_stops_without_setup_and_on_a_conflict(monkeypatch, capsys, files, tmp_path):
    etc, run_dir = files
    missing = run(monkeypatch, capsys, "plan", "--setup", str(tmp_path / "fehlt.conf"), "--out", str(run_dir))
    assert missing[0] == ap.EXIT_NOT_SET_UP
    clash = run(
        monkeypatch,
        capsys,
        "plan", "--config", str(etc / "stowly-print.toml"), "--setup", str(etc / "access-point.conf"),
        "--out", str(run_dir),
        stdin=ip_json(wlan0=f"{PI}/24", eth0="192.168.1.30/24"),
    )  # fmt: skip
    assert clash[0] == ap.EXIT_CONFLICT
    assert "eth0" in clash[2] and "--address" in clash[2]
    assert not (run_dir / "hostapd.conf").exists()


def test_plan_without_a_certificate_and_with_address(monkeypatch, capsys, tmp_path):
    code, out, _ = run(monkeypatch, capsys, "plan", "--config", str(tmp_path / "fehlt.toml"))
    assert (code, out) == (0, "wlan0 10.71.83.1 24 10.71.83.50 10.71.83.150 fallback\n")
    code, out, _ = run(monkeypatch, capsys, "plan", "--address", "192.168.50.1/24", "--interface", "wlan1")
    assert (code, out) == (0, "wlan1 192.168.50.1 24 192.168.50.50 192.168.50.150 address\n")
    assert run(monkeypatch, capsys, "plan", "--address", "8.8.8.8/24")[0] == 1
    assert run(monkeypatch, capsys, "check-address", "10.71.83.1/24")[1] == "10.71.83.1/24\n"
    assert run(monkeypatch, capsys, "check-address", "10.71.83.1")[0] == 1


def test_the_setup_takes_the_password_only_from_stdin(monkeypatch, capsys, tmp_path):
    path = tmp_path / "access-point.conf"
    code, out, err = run(
        monkeypatch, capsys, "write-setup", str(path), "--ssid", "Stowly-Keller", "--channel", "11", "--hidden",
        stdin=f"{PASSWORD}\n",
    )  # fmt: skip
    assert (code, out, err) == (0, "", "")
    assert ap.read_setup(path) == setup(channel=11, hidden=True)
    if POSIX:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert run(monkeypatch, capsys, "setup", str(path))[1] == "wlan0\n"
    assert run(monkeypatch, capsys, "setup", str(tmp_path / "fehlt.conf"))[0] == ap.EXIT_NOT_SET_UP
    short = run(monkeypatch, capsys, "write-setup", str(path), "--ssid", "X", stdin="kurz\n")
    assert short[0] == 1 and "Passwort" in short[2] and "kurz" not in short[2]


def test_take_request_answers_with_exit_codes(monkeypatch, capsys, tmp_path):
    path = tmp_path / "network-request"
    path.write_bytes(b"power=medium mode=own\n")
    assert run(monkeypatch, capsys, "take-request", str(path), "--owner-uid", str(owner()))[:2] == (
        0,
        "mode=own power=medium\n",
    )
    assert (
        run(monkeypatch, capsys, "take-request", str(path), "--owner-uid", str(owner()))[0] == ap.EXIT_MISSING
    )
    path.write_bytes(b"mode=own; reboot\n")
    code, out, err = run(monkeypatch, capsys, "take-request", str(path), "--owner-uid", str(owner()))
    assert (code, out) == (1, "")
    assert "reboot" not in err  # nie der Inhalt, nur der Grund
    assert not path.exists()


@pytest.fixture
def take(monkeypatch, capsys, files):
    """``take-request`` wie aus network.sh, mit einem Auftrag zum Einrichten."""
    etc, run_dir = files
    request = run_dir / "network-request"

    def call(*, new: bool = True, **wanted) -> tuple[int, str, str]:
        order = network.SetupOrder("0a1b2c3d", NetworkSetup(**wanted))
        request.write_bytes(network.setup_lines(order).encode("ascii"))
        places = ("--setup", str(etc / "access-point.conf"), "--new", str(run_dir / "access-point.new"))
        result = run(
            monkeypatch,
            capsys,
            "take-request",
            str(request),
            "--owner-uid",
            str(owner()),
            *(places if new else ()),
        )
        assert not request.exists()
        assert not any(word in result[1] + result[2] for word in (PASSWORD, *map(str, wanted.values())))
        return result

    return call


def test_an_order_to_set_up_is_merged_and_waits_for_store_setup(take, files):
    etc, run_dir = files
    (etc / "access-point.conf").write_text(
        ap.setup_text(setup(interface="wlan1", hidden=True)), encoding="utf-8"
    )
    before = (etc / "access-point.conf").read_bytes()
    assert take(ssid="Stowly-Drucker") == (0, "setup=write id=0a1b2c3d interface=wlan1\n", "")
    new = run_dir / "access-point.new"
    assert ap.read_setup(new) == setup(ssid="Stowly-Drucker", interface="wlan1", hidden=True)
    if POSIX:
        assert stat.S_IMODE(new.stat().st_mode) == 0o600
    # Gespeichert ist damit noch nichts.
    assert (etc / "access-point.conf").read_bytes() == before


def test_an_order_to_remove_needs_no_new_setup(take, files):
    assert take(remove=True) == (0, "setup=remove id=0a1b2c3d\n", "")
    assert not (files[1] / "access-point.new").exists()


@pytest.mark.parametrize("before", [None, "ssid=kaputt\n"], ids=["fehlt", "kaputt"])
def test_an_order_that_needs_more_than_there_is_writes_nothing(take, files, before):
    """Das bisherige Passwort kennt nur der Helfer. Fehlt es, fehlt danach auch ``--new``, und network.sh antwortet
    setup_failed; dafür braucht es die Kennung trotzdem."""
    etc, run_dir = files
    (etc / "access-point.conf").unlink()
    if before is not None:
        (etc / "access-point.conf").write_text(before, encoding="utf-8")
    code, out, err = take(ssid="Stowly-Drucker", channel=11)
    assert (code, out) == (0, "setup=write id=0a1b2c3d interface=wlan0\n")
    assert err.startswith("Das eigene WLAN bleibt, wie es ist: ")
    assert not (run_dir / "access-point.new").exists()


def test_network_sh_of_0_8_discards_an_order_to_set_up(take, files):
    """install.sh endete mittendrin: Das Python ist neu, network.sh ruft es noch ohne --setup und --new auf."""
    code, out, err = take(new=False, ssid="Stowly-Drucker", password="neu-und-auch-lang")
    assert (code, out) == (1, "")
    assert err == "Auftrag verworfen: network.sh kann das eigene WLAN noch nicht einrichten\n"
    assert not (files[1] / "access-point.new").exists()


def test_the_setup_is_stored_in_every_place(monkeypatch, capsys, tmp_path):
    """Mit Schreibschutz die Karte und die Sicht. Dazu kommt das Heim-WLAN: Stünde dort noch das eigene, ginge der Pi
    nach Strom aus und an ungefragt in das eben eingerichtete."""
    new = tmp_path / "access-point.new"
    new.write_text(ap.setup_text(setup(channel=11)), encoding="utf-8")
    places = []
    for name in ("karte", "sicht"):
        (tmp_path / name).mkdir()
        places.append((tmp_path / name / "network.conf", tmp_path / name / "access-point.conf"))
    saved = ap.Saved(NetworkMode.OWN, RadioPower.LOW, address(PI))
    places[0][0].write_text(ap.saved_text(saved), encoding="utf-8")
    arguments = ["--new", str(new)]
    for saved_file, setup_file in places:
        arguments += ["--to", str(saved_file), str(setup_file)]
    assert run(monkeypatch, capsys, "store-setup", "write", *arguments) == (0, "", "")
    for _, setup_file in places:
        assert ap.read_setup(setup_file) == setup(channel=11)
        if POSIX:
            assert stat.S_IMODE(setup_file.stat().st_mode) == 0o600
    assert ap.read_saved(places[0][0]) == ap.Saved(NetworkMode.HOME, RadioPower.LOW, address(PI))
    assert not places[1][0].exists()  # ohne die Datei gilt das Heim-WLAN ohnehin
    # Entfernen braucht --new nicht zu finden; was schon fort ist, stört nicht.
    new.unlink()
    places[1][1].unlink()
    assert run(monkeypatch, capsys, "store-setup", "remove", *arguments) == (0, "", "")
    assert not places[0][1].exists()
    code, _, err = run(monkeypatch, capsys, "store-setup", "write", *arguments)
    assert code == 1 and "access-point.new" in err
    assert not places[0][1].exists()


@pytest.mark.parametrize("action", ["write", "remove"])
def test_what_a_power_loss_left_goes_with_the_next_order(action, monkeypatch, capsys, tmp_path):
    """Ging beim Speichern der Strom weg, liegt die Zwischendatei mit dem Passwort noch da. Ihr Name trägt die
    Prozessnummer von damals, also trifft ihn kein späterer Lauf."""
    new, path = tmp_path / "access-point.new", tmp_path / "access-point.conf"
    new.write_text(ap.setup_text(setup()), encoding="utf-8")
    left, other = tmp_path / ".access-point.conf.999.tmp", tmp_path / ".network.conf.999.tmp"
    for file in (left, other):
        file.write_text("Rest", encoding="utf-8")
    arguments = ["--new", str(new), "--to", str(tmp_path / "network.conf"), str(path)]
    assert run(monkeypatch, capsys, "store-setup", action, *arguments) == (0, "", "")
    assert not left.exists() and other.exists()
    assert path.exists() is (action == "write")
    # Lässt sich ein Rest nicht löschen, ist trotzdem gespeichert.
    left.mkdir()
    assert run(monkeypatch, capsys, "store-setup", action, *arguments) == (0, "", "")


def test_save_keeps_what_is_not_named(monkeypatch, capsys, tmp_path):
    path = tmp_path / "network.conf"
    assert run(monkeypatch, capsys, "saved", str(path))[1] == "home normal -\n"
    run(monkeypatch, capsys, "save", str(path), "--mode", "own", "--address", PI)
    run(monkeypatch, capsys, "save", str(path), "--power", "low")
    assert run(monkeypatch, capsys, "saved", str(path))[1] == f"own low {PI}\n"
    run(monkeypatch, capsys, "save", str(path), "--address", "-")
    assert run(monkeypatch, capsys, "saved", str(path))[1] == "own low -\n"


def test_the_state_is_written_for_the_service(monkeypatch, capsys, files):
    etc, run_dir = files
    saved = etc / "network.conf"
    run(monkeypatch, capsys, "save", str(saved), "--mode", "own")
    state = run_dir / "state.json"
    code, _, err = run(
        monkeypatch,
        capsys,
        "state", str(state), "--mode", "own", "--switching", "0", "--error", "-", "--power", "normal",
        "--interface", "wlan0", "--address", PI, "--txpower", "31.00",
        "--setup", str(etc / "access-point.conf"), "--saved", str(saved),
    )  # fmt: skip
    assert (code, err) == (0, "")
    raw = json.loads(state.read_text(encoding="ascii"))
    assert network.parse_state(raw) == network.HelperState(
        mode=NetworkMode.OWN, address=PI, own_ssid="Stowly-Keller", persistent=True, txpower="31.00"
    )
    assert PASSWORD not in state.read_text(encoding="ascii")
    if POSIX:
        assert stat.S_IMODE(state.stat().st_mode) == 0o644
    # Was nicht taugt, kommt nicht hinein.
    run(
        monkeypatch,
        capsys,
        "state", str(state), "--mode", "home", "--switching", "1", "--address", "kaputt", "--txpower", "viel",
    )  # fmt: skip
    raw = json.loads(state.read_text(encoding="ascii"))
    assert (raw["address"], raw["txpower"], raw["switching"]) == (None, None, True)
    assert (
        run(
            monkeypatch, capsys, "state", str(state), "--mode", "home", "--switching", "0", "--error", "frei"
        )[0]
        == 1
    )
    lines = run(monkeypatch, capsys, "show", str(state), "--saved", str(saved))[1].splitlines()
    # Ohne --saved zählt die Vorgabe (Heim-WLAN, normal) als gespeichert.
    assert lines[0] == "WLAN: Heim-WLAN, gilt auch nach Strom aus und an (Wechsel läuft)"


def test_the_state_of_an_own_network_of_0_7_not_taken_over(monkeypatch, capsys, tmp_path):
    state = tmp_path / "state.json"
    arguments = ("state", str(state), "--mode", "own", "--switching", "0", "--setup", str(tmp_path / "fehlt"))
    assert run(monkeypatch, capsys, *arguments)[0] == 0
    assert not network.parse_state(json.loads(state.read_text(encoding="ascii"))).persistent
    assert run(monkeypatch, capsys, *arguments, "--from-07")[0] == 0
    written = network.parse_state(json.loads(state.read_text(encoding="ascii")))
    assert (written.mode, written.own_ssid, written.persistent) == (NetworkMode.OWN, None, True)


def test_migrate_takes_over_a_setup_of_0_7(monkeypatch, capsys, tmp_path):
    hostapd = tmp_path / "hostapd.conf"
    hostapd.write_text(HOSTAPD_07, encoding="utf-8")
    unit = tmp_path / "stowly-ap-address.service"
    unit.write_text(address_unit_07(), encoding="utf-8")
    out = tmp_path / "access-point.conf"
    code, text, err = run(
        monkeypatch,
        capsys,
        "migrate",
        "--hostapd",
        str(hostapd),
        "--address-unit",
        str(unit),
        "--out",
        str(out),
    )
    assert (code, err) == (0, "")
    assert text == "„Stowly-Keller“, Kanal 11, Land DE\n"
    assert ap.read_setup(out) == setup(channel=11)
    assert PASSWORD not in text
    missing = run(monkeypatch, capsys, "migrate", "--hostapd", str(tmp_path / "fehlt"), "--out", str(out))
    assert missing[0] == 1


def test_migrate_keeps_10_71_83_1_beside_a_cable_in_the_same_network(monkeypatch, capsys, files, tmp_path):
    etc, _ = files  # Zertifikat für 192.168.1.20 und 10.71.83.1
    hostapd = tmp_path / "hostapd.conf"
    hostapd.write_text(HOSTAPD_07, encoding="utf-8")
    unit = tmp_path / "stowly-ap-address.service"
    unit.write_text(address_unit_07(), encoding="utf-8")
    out = tmp_path / "uebernommen.conf"
    arguments = ("migrate", "--config", str(etc / "stowly-print.toml"), "--hostapd", str(hostapd),
                 "--address-unit", str(unit), "--out", str(out))  # fmt: skip
    code, text, err = run(
        monkeypatch, capsys, *arguments, stdin=ip_json(wlan0=f"{OLD_AP}/24", eth0=f"{PI}/24")
    )
    assert (code, err) == (0, "")
    assert text == (
        "„Stowly-Keller“, Kanal 11, Land DE, feste Adresse 10.71.83.1/24 wie bisher "
        f"(eth0 liegt im selben Netz wie {PI} aus dem Zertifikat)\n"
    )
    assert ap.read_setup(out) == setup(channel=11, address=ap.FALLBACK)
    # Ohne Kabel nimmt das eigene WLAN ab dem nächsten Start die Adresse aus dem Zertifikat.
    code, text, err = run(monkeypatch, capsys, *arguments, stdin=ip_json(wlan0=f"{OLD_AP}/24"))
    assert (code, text, err) == (0, "„Stowly-Keller“, Kanal 11, Land DE\n", "")
    assert ap.read_setup(out) == setup(channel=11)


def test_migrate_keeps_10_71_83_1_beside_a_cable_before_the_first_pairing(monkeypatch, capsys, tmp_path):
    """Ohne Zertifikat (oder mit einem aus einem früheren Heimnetz): Das Koppeln danach über das Kabel brächte
    dessen Adresse vorn ins Zertifikat."""
    hostapd = tmp_path / "hostapd.conf"
    hostapd.write_text(HOSTAPD_07, encoding="utf-8")
    out = tmp_path / "uebernommen.conf"
    code, text, err = run(
        monkeypatch,
        capsys,
        "migrate", "--config", str(tmp_path / "fehlt.toml"), "--hostapd", str(hostapd), "--out", str(out),
        stdin=ip_json(wlan0=f"{OLD_AP}/24", eth0="192.168.1.30/24"),
    )  # fmt: skip
    assert (code, err) == (0, "")
    assert text == (
        "„Stowly-Keller“, Kanal 11, Land DE, feste Adresse 10.71.83.1/24 wie bisher "
        "(eth0 hängt mit 192.168.1.30/24 im Heimnetz)\n"
    )
    assert ap.read_setup(out) == setup(channel=11, address=ap.FALLBACK)
    assert PASSWORD not in text
