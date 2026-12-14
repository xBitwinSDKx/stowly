"""Koppeln des Pi mit Stowly (stowly_print/pairing.py; docs/sync-protokoll.md, 11.8).

Stowly selbst ersetzt hier ein ``post``, das die Antworten des Servers nachbildet; die Zertifikate
signiert eine Test-CA aus ``cryptography``. Für den Selbsttest laufen zwei kleine Dienste auf 127.0.0.1
(HTTP und HTTPS) an Ports, die das System vergibt. Wie der echte Server antwortet, prüft
``server/tests/test_pi_pairing.py`` mit demselben Modul.
"""

import contextlib
import dataclasses
import functools
import hashlib
import hmac
import http.client
import http.server
import ipaddress
import json
import os
import re
import signal
import socket
import ssl
import subprocess
import sys
import threading
import tomllib
import venv
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from stowly_print import __version__, pairing
from stowly_print.__main__ import main
from stowly_print.config import (
    ConfigurationError,
    Listener,
    ServiceConfig,
    dump_config,
    load_config,
    parse_config,
)
from stowly_print.drivers import PrinterConfig

cryptography = pytest.importorskip("cryptography")
from cert_support import PASSWORD_TEXT, HomeCa, key_pem, write_pair  # noqa: E402
from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID  # noqa: E402

SERVER = "http://192.168.1.10:8010"
CODE = "ABCD-EFGH"
# Der echte Prüfdienst; in den Tests von ``pair`` ersetzt ihn ``responder_calls`` (kein Port 8080).
REAL_RESPONDER = pairing.proof_responder
# print/ im Checkout, wie pi/install.sh es vor der Installation in PYTHONPATH setzt; daneben pi/.
PRINT_DIR = Path(pairing.__file__).resolve().parents[1]
PI_DIR = PRINT_DIR.parent / "pi"


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(autouse=True)
def responder_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Token und Antrag (SHA-256), mit denen ``pair`` die Rückprüfung beantworten wollte."""
    calls: list[tuple[str, str]] = []

    @contextlib.contextmanager
    def fake(token: str, digest: str) -> Iterator[int | None]:
        calls.append((token, digest))
        yield 8080

    monkeypatch.setattr(pairing, "proof_responder", fake)
    return calls


# --- Code ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "normal"),
    [
        ("ABCD-EFGH", "ABCDEFGH"),
        ("abcd-efgh", "ABCDEFGH"),
        (" ab cd ef gh ", "ABCDEFGH"),
        ("O1IL-0000", "0111" + "0000"),
        ("2345-6789", "23456789"),
        ("\tZZZZ\n-ZZZZ", "ZZZZZZZZ"),
    ],
)
def test_codes_are_read_generously(text, normal):
    assert pairing.normalise_code(text) == normal
    assert pairing.format_code(normal) == f"{normal[:4]}-{normal[4:]}"


@pytest.mark.parametrize(
    "text", ["", "ABCD-EFG", "ABCD-EFGHJ", "ABCD-EFGU", "ÄBCD-EFGH", "ABCD_EFGH", "１２３４５６７８"]
)
def test_anything_else_is_no_code(text):
    with pytest.raises(ValueError):
        pairing.normalise_code(text)


def test_the_alphabet_is_crockford_base32():
    assert len(pairing.CODE_ALPHABET) == 32 == len(set(pairing.CODE_ALPHABET))
    assert not set("ILOU") & set(pairing.CODE_ALPHABET)


# --- Drucker am USB ------------------------------------------------------------------------------


def test_the_model_table_uses_the_names_of_the_brother_library():
    assert pairing.BROTHER_MODELS["2028"] == "QL-570"
    assert pairing.BROTHER_MODELS["209b"] == "QL-800"
    assert pairing.BROTHER_MODELS["20c0"] == "QL-600"
    assert len(pairing.BROTHER_MODELS) == 18
    assert all(len(key) == 4 and key == key.lower() for key in pairing.BROTHER_MODELS)
    assert all(int(key, 16) for key in pairing.BROTHER_MODELS)
    models = pytest.importorskip("brother_ql.models")
    known = {model.identifier for model in models.ALL_MODELS}
    assert set(pairing.BROTHER_MODELS.values()) <= known
    # Jedes Modell der Bibliothek erkennt das Koppeln; QL-1100NWB ist ein Name der Bibliothek ohne
    # eigenes Gerät in usb.ids. Kommt mit einer neuen Bibliothek ein Modell dazu, fällt es hier auf.
    assert known - set(pairing.BROTHER_MODELS.values()) == {"QL-1100NWB"}


def usb_device(
    root: Path, name: str, vendor: str, product: str, *interface_classes: str, serial: str | None = None
) -> None:
    device = root / name
    device.mkdir(parents=True)
    (device / "idVendor").write_text(f"{vendor}\n")
    (device / "idProduct").write_text(f"{product}\n")
    if serial is not None:
        (device / "serial").write_text(f"{serial}\n")
    # Unter Linux heißen die Schnittstellen "1-1:1.0"; Windows erlaubt keinen Doppelpunkt im Namen.
    for index, interface_class in enumerate(interface_classes):
        interface = device / f"{name}.1.{index}"
        interface.mkdir()
        (interface / "bInterfaceClass").write_text(f"{interface_class}\n")
    (device / "power").mkdir()


def test_brother_printers_are_found_in_sysfs(tmp_path):
    usb_device(tmp_path, "1-1", "1d6b", "0002", "09")  # ein Hub, kein Brother
    usb_device(tmp_path, "1-2", "04f9", "2028", "07", serial="000F1Z401370")
    usb_device(tmp_path, "1-3", "04F9", "209B", "08")  # QL-800 im Editor-Lite-Modus
    usb_device(tmp_path, "1-4", "04f9", "20ff", "07")
    usb_device(tmp_path, "1-5", "04f9", "20c0", "07")  # QL-600, ohne Editor-Lite-Modus
    (tmp_path / "1-2.1.0").mkdir()  # Schnittstelle als eigener Eintrag (ohne idVendor), wie 1-2:1.0
    assert pairing.find_printers(tmp_path) == [
        pairing.UsbPrinter(product="2028", model="QL-570", editor_lite=False, serial="000F1Z401370"),
        pairing.UsbPrinter(product="209b", model="QL-800", editor_lite=True),
        pairing.UsbPrinter(product="20ff", model=None, editor_lite=False),
        pairing.UsbPrinter(product="20c0", model="QL-600", editor_lite=False),
    ]
    # Ohne Datei serial meldet das Gerät keine Seriennummer.
    serials = [printer.serial for printer in pairing.find_printers(tmp_path)]
    assert serials == ["000F1Z401370", None, None, None]
    assert pairing.find_printers(tmp_path / "fehlt") == []


@pytest.mark.parametrize(
    "address",
    [
        "usb://04f9",
        "usb://04f9:20c0",
        "USB://04F9:20C0",
        "usb://0x04f9:0x20c0",
        "usb://0X04F9:0X20C0",
        " usb://04f9:20c0 ",
        "usb://04f9:20c0/ABC",
        "usb://04f9/ABC",
    ],
)
def test_spellings_of_an_address_reach_the_printer_as_the_driver_would(address):
    printer = pairing.UsbPrinter(product="20c0", model="QL-600", editor_lite=False, serial="ABC")
    assert pairing.reaches(address, printer)


@pytest.mark.parametrize(
    "address",
    [
        "usb://04f9:2028",  # ein anderes Modell
        "usb://04f9:20c0/abc",  # die Seriennummer gilt genau
        "usb://04f9:20c0/ABCD",
        "usb://1234",  # ein anderer Hersteller
        "usb://1234:20c0",
        "tcp://192.168.1.60:9100",
        "usb://kaputt",
        "usb://04f9:20c",
        "",
        None,
    ],
)
def test_addresses_that_do_not_reach_the_printer(address):
    printer = pairing.UsbPrinter(product="20c0", model="QL-600", editor_lite=False, serial="ABC")
    assert not pairing.reaches(address, printer)


def test_reaching_never_fails_on_strange_values():
    # Was sysfs auch meldet: Verglichen werden Texte, nichts wird zur Zahl.
    for printer in (
        pairing.UsbPrinter(product="", model=None, editor_lite=False),
        pairing.UsbPrinter(product="zz-9", model=None, editor_lite=False, serial=chr(0xFFFD)),
    ):
        assert pairing.reaches("usb://04f9", printer)
        assert not pairing.reaches("usb://04f9:20c0", printer)
        assert not pairing.reaches("usb://04f9/ABC", printer)
    # Ohne Seriennummer am Gerät passt keine Adresse mit Seriennummer.
    assert not pairing.reaches("usb://04f9:20c0/ABC", pairing.UsbPrinter("20c0", "QL-600", False))


def test_reaching_does_not_look_at_editor_lite_so_choosing_puts_it_last():
    # Im Editor-Lite-Modus sieht der Treiber das Gerät gar nicht (nur Klasse 07); ``reaches`` vergleicht
    # trotzdem nur Hersteller, Produkt- und Seriennummer.
    lite = pairing.UsbPrinter(product="209b", model="QL-800", editor_lite=True)
    ql600 = pairing.UsbPrinter(product="20c0", model="QL-600", editor_lite=False)
    assert pairing.reaches("usb://04f9", lite) and pairing.reaches("usb://04f9:209b", lite)
    # Darum wählt das Koppeln es erst, wenn kein anderes passt.
    assert pairing.choose_printer([lite, ql600], "usb://04f9", ()) is ql600
    assert pairing.choose_printer([lite, ql600], "usb://04f9:209b", ()) is lite
    assert pairing.choose_printer([lite], "usb://04f9:2028", ()) is lite
    assert pairing.choose_printer([], "usb://04f9", ()) is None


# --- Adressen, Hostname, Token -------------------------------------------------------------------


def test_only_home_addresses_go_to_stowly_the_one_to_the_server_first():
    others = ["127.0.0.1", "192.168.1.20", "8.8.8.8", "169.254.3.4", "10.71.83.1", "172.17.0.1", "100.64.1.2"]
    assert pairing.pi_addresses("192.168.1.21", others) == [
        "192.168.1.21",
        "192.168.1.20",
        "172.17.0.1",
        "100.64.1.2",
    ]
    assert pairing.pi_addresses(None, [f"10.0.0.{n}" for n in range(1, 20)]) == [
        f"10.0.0.{n}" for n in range(1, 9)
    ]
    assert pairing.pi_addresses("8.8.8.8", ["fe80::1", "kaputt", "192.168.001.2"]) == []


def test_the_addresses_of_the_interfaces_come_from_ip_json():
    output = json.dumps(
        [
            {"ifname": "lo", "addr_info": [{"family": "inet", "local": "127.0.0.1"}]},
            {
                "ifname": "wlan0",
                "addr_info": [{"family": "inet", "local": "192.168.1.20"}, {"family": "inet6"}],
            },
            {"ifname": "eth0", "addr_info": "kaputt"},
            "unsinn",
        ]
    )

    def run(arguments: list[str], **_options: Any) -> subprocess.CompletedProcess:
        assert arguments == ["ip", "-j", "-4", "addr"]
        return subprocess.CompletedProcess(arguments, 0, stdout=output, stderr="")

    assert pairing.interface_addresses(run) == ["127.0.0.1", "192.168.1.20"]
    failing = lambda arguments, **_options: subprocess.CompletedProcess(arguments, 1, stdout="", stderr="x")  # noqa: E731
    assert pairing.interface_addresses(failing) == []

    def missing(*_arguments: Any, **_options: Any) -> subprocess.CompletedProcess:
        raise FileNotFoundError("ip")

    assert pairing.interface_addresses(missing) == []


def test_the_source_address_towards_the_server():
    server = pairing.parse_server("http://127.0.0.1:9")
    assert pairing.source_address(server) == "127.0.0.1"


@pytest.mark.parametrize(
    ("text", "url", "host", "port"),
    [
        ("http://192.168.1.10:8010", "http://192.168.1.10:8010", "192.168.1.10", 8010),
        ("http://nas.local:8010/", "http://nas.local:8010", "nas.local", 8010),
        ("https://nas.local", "https://nas.local", "nas.local", 443),
        ("http://[fd00::10]:8010", "http://[fd00::10]:8010", "fd00::10", 8010),
    ],
)
def test_server_addresses(text, url, host, port):
    assert pairing.parse_server(text) == pairing.Server(url=url, host=host, port=port)


@pytest.mark.parametrize(
    "text", ["192.168.1.10:8010", "ftp://nas", "http://nas:0", "http://nas/pfad", "http://a b"]
)
def test_what_is_no_server_address(text):
    with pytest.raises(pairing.PairingError):
        pairing.parse_server(text)


def test_the_hostname_must_do_for_the_certificate():
    assert pairing.pi_hostname("stowly-drucker.fritz.box") == "stowly-drucker"
    for wrong in ("stowly_drucker", "-pi", "pi-", "x" * 64, ""):
        with pytest.raises(pairing.PairingError, match="raspi-config"):
            pairing.pi_hostname(wrong)


def test_an_existing_token_stays_if_stowly_takes_it():
    assert pairing.keep_or_new_token({"token": " vorhandenes_Token-0123 "}) == (
        "vorhandenes_Token-0123",
        False,
    )
    for raw in (None, {}, {"token": "zu-kurz"}, {"token": "mit Leerzeichen 0123456789"}, {"token": 42}):
        token, new = pairing.keep_or_new_token(raw)
        assert new and pairing.TOKEN.fullmatch(token) and len(token) == 32


# --- Konfiguration -------------------------------------------------------------------------------


def full_config(tmp_path: Path) -> ServiceConfig:
    return ServiceConfig(
        token='token "mit" \\ und ü-0123456789',
        origins=("http://192.168.1.10:8010", "https://nas.local:8443"),
        http=Listener(host="0.0.0.0", port=8080),
        https=Listener(
            host="0.0.0.0",
            port=8443,
            certificate=tmp_path / "tls" / "pi.crt",
            key=tmp_path / "tls" / "pi.key",
        ),
        printers=(
            PrinterConfig(
                name="keller", driver="brother_ql", model="QL-570", address="usb://04f9", media="62"
            ),
            PrinterConfig(name="bild", driver="image", directory=tmp_path / "etiketten", simulate="fail"),
            PrinterConfig(
                name="netz", driver="brother_ql", model="QL-820NWB", address="tcp://192.168.1.60:9100"
            ),
        ),
        log_level="debug",
    )


def test_dump_config_writes_what_parse_config_reads_back(tmp_path):
    config = full_config(tmp_path)
    text = dump_config(config, header=["Kopfzeile", ""])
    assert text.startswith("# Kopfzeile\n#\n")
    assert parse_config(tomllib.loads(text), tmp_path) == config


def test_dump_config_without_https_and_with_http_switched_off(tmp_path):
    config = dataclasses.replace(full_config(tmp_path), origins=())
    without_https = dataclasses.replace(config, https=None)
    assert parse_config(tomllib.loads(dump_config(without_https)), tmp_path) == without_https
    without_http = dataclasses.replace(config, http=None)
    text = dump_config(without_http)
    assert "[http]\nenabled = false" in text
    assert parse_config(tomllib.loads(text), tmp_path) == without_http


def test_a_new_configuration_has_one_brother_and_both_listeners(tmp_path):
    config = pairing.build_config(
        previous=None,
        raw=None,
        token="t" * 20,
        origins=["HTTP://192.168.1.10:8010/", "https://nas.local:8443", "http://192.168.1.10:8010", " "],
        tls=tmp_path / "tls",
        detected_model="QL-570",
        model=None,
        address=None,
    )
    assert config.origins == ("http://192.168.1.10:8010", "https://nas.local:8443")
    assert config.http == Listener(host="0.0.0.0", port=8080)
    assert config.https == Listener(
        host="0.0.0.0", port=8443, certificate=tmp_path / "tls" / "pi.crt", key=tmp_path / "tls" / "pi.key"
    )
    assert config.printers == (
        PrinterConfig(name="keller", driver="brother_ql", model="QL-570", address="usb://04f9", media="62"),
    )
    assert config.log_level == "info"
    # Das erkannte Modell geht vor; ohne erkannten Drucker gilt die Angabe von Hand, sonst die Vorgabe.
    new = functools.partial(
        pairing.build_config, previous=None, raw=None, token="t" * 20, origins=[], tls=tmp_path
    )
    assert new(detected_model=None, model=None, address=None).printers[0].model == "QL-800"
    assert new(detected_model=None, model="QL-700", address=None).printers[0].model == "QL-700"
    manual = new(detected_model="QL-570", model="QL-800", address="usb://04f9:209b").printers[0]
    assert (manual.model, manual.address) == ("QL-570", "usb://04f9:209b")


def test_an_existing_configuration_keeps_its_printers_and_log_level(tmp_path):
    previous = full_config(tmp_path)
    config = pairing.build_config(
        previous=previous,
        raw=None,
        token="neu" * 6,
        origins=["https://nas.local:8443"],
        tls=tmp_path / "tls",
        detected_model="QL-800",
        model=None,
        address="usb://ignoriert",
    )
    assert config.log_level == "debug"
    # Nur der erste Brother am USB bekommt das erkannte Modell; alles andere bleibt.
    assert config.printers[0] == dataclasses.replace(previous.printers[0], model="QL-800")
    assert config.printers[1:] == previous.printers[1:]
    assert config.https is not None and config.https.certificate == tmp_path / "tls" / "pi.crt"
    # Erkannt geht vor der Angabe von Hand; ohne Erkanntes gilt sie.
    again = functools.partial(
        pairing.build_config, previous=previous, raw=None, token="neu" * 6, origins=[], tls=tmp_path
    )
    assert again(detected_model="QL-600", model="QL-700", address=None).printers[0].model == "QL-600"
    assert again(detected_model=None, model="QL-700", address=None).printers[0].model == "QL-700"
    assert again(detected_model=None, model=None, address=None).printers == previous.printers


def test_a_brother_in_the_network_before_the_one_at_the_usb_keeps_its_model(tmp_path):
    keller, bild, netz = full_config(tmp_path).printers
    previous = dataclasses.replace(full_config(tmp_path), printers=(netz, bild, keller))
    config = pairing.build_config(
        previous=previous,
        raw=None,
        token="neu" * 6,
        origins=[],
        tls=tmp_path,
        detected_model="QL-600",
        model=None,
        address=None,
    )
    assert config.printers == (netz, bild, dataclasses.replace(keller, model="QL-600"))
    # Nur Drucker im Netz oder Bild-Drucker: Keiner bekommt das Modell.
    only_network = dataclasses.replace(previous, printers=(netz, bild))
    assert (
        pairing.build_config(
            previous=only_network,
            raw=None,
            token="neu" * 6,
            origins=[],
            tls=tmp_path,
            detected_model="QL-600",
            model="QL-700",
            address=None,
        ).printers
        == only_network.printers
    )


def test_the_target_address_is_the_one_of_the_entry_that_pairing_adjusts(tmp_path):
    _keller, bild, netz = full_config(tmp_path).printers
    fixed = dataclasses.replace(full_config(tmp_path), printers=(netz, bild, usb_brother("usb://04f9:2028")))
    # Mit bisheriger Konfiguration gilt sie; --address zählt nur für eine neue.
    assert pairing.target_address(fixed, "usb://04f9:209b") == "usb://04f9:2028"
    assert pairing.target_address(dataclasses.replace(fixed, printers=(netz, bild)), None) is None
    assert pairing.target_address(None, None) == pairing.DEFAULT_ADDRESS == "usb://04f9"
    assert pairing.target_address(None, "usb://04f9:2028") == "usb://04f9:2028"
    assert pairing.target_address(None, "tcp://192.168.1.60:9100") is None


def test_a_configuration_that_would_not_read_back_is_not_written(tmp_path):
    config = dataclasses.replace(full_config(tmp_path), origins=("ftp://nas",))
    with pytest.raises(pairing.PairingError, match="nichts geschrieben"):
        pairing.config_text(config, tmp_path)


# --- Antworten von Stowly ------------------------------------------------------------------------


def reply(status: int, body: Any = None, **headers: str) -> pairing.Reply:
    return pairing.Reply(status, {name.replace("_", "-"): value for name, value in headers.items()}, body)


def error(message: str, **details: Any) -> dict[str, Any]:
    return {"error": {"code": "x", "message": message, "details": details or None}}


def test_answers_that_end_the_pairing_say_what_to_do():
    with pytest.raises(pairing.PairingError) as unknown:
        pairing.expect(reply(404, error("Diesen Kopplungscode kennt Stowly nicht.")), 200)
    assert "kennt Stowly nicht" in str(unknown.value) and "neuen Code" in str(unknown.value)
    with pytest.raises(pairing.PairingError, match="neuen Code"):
        pairing.expect(reply(409, error("Der Kopplungscode ist abgelaufen.")), 200)
    problems = error("Angaben", errors=[{"loc": ["body", "addresses", 0], "msg": "Keine private Adresse."}])
    with pytest.raises(pairing.PairingError, match=r"addresses\.0: Keine private Adresse"):
        pairing.expect(reply(422, problems), 200)
    with pytest.raises(pairing.PairingError, match="erneut"):
        pairing.expect(reply(429, error("Zu viele Fehlversuche.")), 200)
    with pytest.raises(pairing.PairingError, match="antwortet mit 502"):
        pairing.expect(reply(502, "kein JSON"), 200)
    assert pairing.expect(reply(200, {"a": 1}), 200) == {"a": 1}


def test_after_429_there_is_exactly_one_more_try():
    answers = [reply(429, error("Bremse"), retry_after="7"), reply(204)]
    sent: list[str] = []
    slept: list[float] = []

    def post(url: str, payload: dict[str, Any]) -> pairing.Reply:
        sent.append(url)
        return answers.pop(0)

    assert pairing.call(post, "http://x/api", {}, sleep=slept.append).status == 204
    assert slept == [7] and len(sent) == 2
    answers[:] = [reply(429, retry_after="9999"), reply(429)]
    assert pairing.call(post, "http://x/api", {}, sleep=slept.append).status == 429
    assert slept[-1] == pairing.RETRY_AFTER_MAX_S


# --- Koppeln mit nachgebildetem Stowly -----------------------------------------------------------


class FakeStowly:
    """Antwortet wie Stowly auf ``pair/start`` und ``pair``; signiert mit einer Test-CA."""

    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stowly Test-CA")])
        now = datetime.now(UTC)
        self.ca = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(self.key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .sign(self.key, hashes.SHA256())
        )
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.answer: pairing.Reply | None = None  # statt der Kopplung
        self.wrong_key = False

    @property
    def ca_pem(self) -> str:
        return self.ca.public_bytes(serialization.Encoding.PEM).decode("ascii")

    def issue(self, public_key: Any, ips: list[str], dns: list[str]) -> x509.Certificate:
        now = datetime.now(UTC)
        sans = [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips] + [x509.DNSName(name) for name in dns]
        return (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stowly Drucker")]))
            .issuer_name(self.ca.subject)
            .public_key(public_key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(hours=1))
            .not_valid_after(now + timedelta(days=825))
            .add_extension(x509.SubjectAlternativeName(sans), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(self.key, hashes.SHA256())
        )

    def __call__(self, url: str, payload: dict[str, Any]) -> pairing.Reply:
        path = urlsplit(url).path
        self.requests.append((path, payload))
        if self.answer is not None:
            return self.answer
        if path == "/api/pi/pair/start":
            return reply(204)
        assert path == "/api/pi/pair"
        request = x509.load_pem_x509_csr(payload["csr"].encode("ascii"))
        public_key = (
            ec.generate_private_key(ec.SECP256R1()).public_key() if self.wrong_key else request.public_key()
        )
        hostname = payload["hostname"]
        certificate = self.issue(public_key, [*payload["addresses"], "10.71.83.1"], [f"{hostname}.local"])
        first = payload["addresses"][0]
        return reply(
            200,
            {
                "printer_id": payload["printer_id"] or "5b3c0d2e-6f1a-4b7c-9d8e-0f1a2b3c4d5e",
                "name": payload["model"] or hostname,
                "certificate": certificate.public_bytes(serialization.Encoding.PEM).decode("ascii"),
                "ca": self.ca_pem,
                "origins": [SERVER, "https://192.168.1.10:8443"],
                # Wie der Server: <hostname>.local nur für Hostnamen, die mit stowly beginnen.
                "urls": [f"https://{first}:8443"]
                + ([f"https://{hostname}.local:8443"] if hostname.lower().startswith("stowly") else [])
                + [f"http://{first}:8080"],
                "not_after": "2029-02-19T10:00:00.000Z",
            },
        )


def key_and_csr(_folder: Path, hostname: str) -> tuple[bytes, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    request = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)]))
        .sign(key, hashes.SHA256())
    )
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    return pem, request.public_bytes(serialization.Encoding.PEM).decode("ascii")


@pytest.fixture
def paths(tmp_path: Path) -> pairing.Paths:
    sysfs = tmp_path / "sys"
    usb_device(sysfs, "1-1", "04f9", "2028", "07")
    return pairing.Paths(
        config=tmp_path / "etc" / "stowly-print.toml",
        tls=tmp_path / "etc" / "tls",
        state=tmp_path / "etc" / "pairing.json",
        sysfs=sysfs,
    )


def run_pair(stowly: FakeStowly, paths: pairing.Paths, **options: Any) -> pairing.Outcome:
    options.setdefault("addresses", ["192.168.1.20"])
    return pairing.pair(
        SERVER, CODE, paths=paths, post=stowly, hostname="stowly-drucker", make_csr=key_and_csr, **options
    )


def test_the_pi_reports_first_with_hostname_and_version():
    stowly = FakeStowly()
    assert pairing.announce(SERVER, "abcd efgh", post=stowly, hostname="stowly-drucker") == "stowly-drucker"
    assert stowly.requests == [
        ("/api/pi/pair/start", {"code": "ABCDEFGH", "hostname": "stowly-drucker", "version": __version__})
    ]


def test_pairing_writes_key_certificates_configuration_and_state(paths):
    stowly = FakeStowly()
    outcome = run_pair(stowly, paths, origins=["https://Stowly.Home/"])
    ((path, sent),) = stowly.requests
    assert path == "/api/pi/pair"
    assert sent["code"] == "ABCDEFGH" and sent["hostname"] == "stowly-drucker"
    assert sent["addresses"] == ["192.168.1.20"]
    assert (sent["model"], sent["printer_found"], sent["printer_id"]) == ("QL-570", True, None)
    assert sent["version"] == __version__
    assert pairing.TOKEN.fullmatch(sent["token"])

    config = load_config(paths.config)
    assert config.token == sent["token"]
    assert config.origins == (SERVER, "https://192.168.1.10:8443", "https://stowly.home")
    assert config.https is not None and config.https.key == paths.tls / "pi.key"
    assert config.printers[0].model == "QL-570"
    certificate = x509.load_pem_x509_certificate((paths.tls / "pi.crt").read_bytes())
    key = serialization.load_pem_private_key((paths.tls / "pi.key").read_bytes(), password=None)
    assert certificate.public_key().public_numbers() == key.public_key().public_numbers()
    assert (paths.tls / "ca.crt").read_text() == stowly.ca_pem
    state = json.loads(paths.state.read_text())
    assert set(state) == {
        "server",
        "printer_id",
        "not_after",
        "paired_at",
        "certificate_sha256",
        "urls",
        "written_sha256",
    }
    assert state["server"] == SERVER and state["not_after"] == "2029-02-19T10:00:00.000Z"
    # Seit 0.8.0: das Zertifikat von Stowly nach Inhalt, die Adressen der App und was das Koppeln schrieb.
    assert state["certificate_sha256"] == sha256_of(paths.tls / "pi.crt")
    assert state["urls"] == outcome.urls
    written = [sha256_of(paths.tls / name) for name in ("pi.key", "pi.crt", "ca.crt")] + [
        sha256_of(paths.config)
    ]
    assert state["written_sha256"] == sorted(written)
    assert sent["token"] not in paths.state.read_text()
    if os.name == "posix":
        assert (paths.tls / "pi.key").stat().st_mode & 0o777 == 0o600
        assert (paths.tls / "pi.crt").stat().st_mode & 0o777 == 0o644
        assert (paths.tls / "ca.crt").stat().st_mode & 0o777 == 0o644
        assert paths.config.stat().st_mode & 0o777 == 0o640
    assert outcome.urls[0] == "https://192.168.1.20:8443"
    assert outcome.token_new and outcome.notes == []


def test_a_second_pairing_keeps_the_token_and_the_old_files_as_bak(paths):
    stowly = FakeStowly()
    run_pair(stowly, paths)
    token = load_config(paths.config).token
    old_key = (paths.tls / "pi.key").read_bytes()
    old_config = paths.config.read_bytes()
    outcome = run_pair(stowly, paths, addresses=["192.168.1.21"])
    assert not outcome.token_new
    assert stowly.requests[-1][1]["token"] == token
    # Der Drucker der ersten Kopplung (pairing.json) geht mit.
    assert stowly.requests[-1][1]["printer_id"] == "5b3c0d2e-6f1a-4b7c-9d8e-0f1a2b3c4d5e"
    assert (paths.tls / "pi.key.bak").read_bytes() == old_key
    assert (paths.tls / "pi.key").read_bytes() != old_key
    assert paths.config.with_name("stowly-print.toml.bak").read_bytes() == old_config
    assert paths.state.with_name("pairing.json.bak").exists()
    if os.name == "posix":
        assert (paths.tls / "pi.key.bak").stat().st_mode & 0o777 == 0o600


def test_a_hand_written_configuration_keeps_its_printers(paths, tmp_path):
    paths.config.parent.mkdir(parents=True)
    previous = dataclasses.replace(full_config(tmp_path), token="mein-eigenes-token-0123456789")
    paths.config.write_text(dump_config(previous), encoding="utf-8")
    run_pair(FakeStowly(), paths)
    config = load_config(paths.config)
    assert config.token == "mein-eigenes-token-0123456789"
    assert [printer.name for printer in config.printers] == ["keller", "bild", "netz"]
    assert config.printers[0].model == "QL-570" and config.log_level == "debug"


UNREADABLE = "Die bisherige Konfiguration ließ sich nicht lesen; sie bleibt als stowly-print.toml.bak."


def test_an_unreadable_configuration_is_kept_as_bak_and_replaced(paths):
    paths.config.parent.mkdir(parents=True)
    paths.config.write_text('token = "noch-brauchbar-0123456789"\nkaputt = [\n', encoding="utf-8")
    outcome = run_pair(FakeStowly(), paths)
    printer = load_config(paths.config).printers[0]
    # Die neue Konfiguration bekommt das Modell vom QL-570 am USB (aus ``paths``).
    assert (printer.name, printer.model) == ("keller", "QL-570")
    assert (outcome.model, outcome.detected) == ("QL-570", "QL-570")
    assert paths.config.with_name("stowly-print.toml.bak").read_text().endswith("kaputt = [\n")
    assert outcome.token_new  # TOML kaputt: auch das Token ließ sich nicht lesen
    assert outcome.notes == [UNREADABLE]


def test_an_unreadable_configuration_and_a_fixed_address_of_another_printer(tmp_path):
    # Die unlesbare Datei ersetzt eine neue: Für sie gilt --address, und dessen Gerät hängt nicht am USB.
    usb = tmp_path / "sys-ql600"
    usb_device(usb, "1-1", "04f9", "20c0", "07")
    paths = fresh_paths(tmp_path, "kaputt", usb)
    paths.config.parent.mkdir(parents=True)
    paths.config.write_text("kaputt = [\n", encoding="utf-8")
    outcome = run_pair(FakeStowly(), paths, address="usb://04f9:2028")
    hint = pairing.ADDRESS_MISMATCH_HINT.format(
        model="QL-600", product="20c0", config=paths.config, address="usb://04f9:2028", suggested="usb://04f9"
    )
    assert outcome.notes == [UNREADABLE, hint]
    printer = load_config(paths.config).printers[0]
    assert (printer.model, printer.address) == (pairing.DEFAULT_MODEL, "usb://04f9:2028")


@pytest.mark.parametrize("status", [404, 409, 422, 503])
def test_when_stowly_refuses_nothing_is_written(paths, status):
    stowly = FakeStowly()
    stowly.answer = reply(status, error("Nein."))
    with pytest.raises(pairing.PairingError, match="Nein"):
        run_pair(stowly, paths)
    assert not paths.config.exists() and not paths.tls.exists() and not paths.state.exists()


def test_a_certificate_for_another_key_is_not_written(paths):
    stowly = FakeStowly()
    stowly.wrong_key = True
    with pytest.raises(pairing.PairingError) as caught:
        run_pair(stowly, paths)
    assert str(caught.value) == (
        "Das Zertifikat von Stowly taugt nicht für HTTPS. Der Schlüssel passt nicht zum Zertifikat."
    )
    assert not paths.tls.exists()


def test_the_check_of_the_key_names_the_reason_as_a_sentence_of_its_own(tmp_path):
    # Den Schlüssel erzeugt das Koppeln selbst, ohne Kennwort. Hätte er doch eins, stünde der Grund ganz da.
    key = ec.generate_private_key(ec.SECP256R1())
    issued = FakeStowly().issue(key.public_key(), ["192.168.1.20"], [])
    with pytest.raises(pairing.PairingError) as caught:
        pairing.check_key_pair(
            tmp_path,
            key_pem(key, b"geheim"),
            issued.public_bytes(serialization.Encoding.PEM).decode("ascii"),
        )
    assert str(caught.value) == f"Das Zertifikat von Stowly taugt nicht für HTTPS. {PASSWORD_TEXT}"


def test_without_an_address_in_the_home_network_there_is_no_pairing(paths):
    stowly = FakeStowly()
    with pytest.raises(pairing.PairingError, match="keine Adresse im Heimnetz"):
        run_pair(stowly, paths, addresses=["127.0.0.1", "8.8.8.8"])
    assert stowly.requests == []


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("model", "QL 700"),
        ("model", "Q"),
        ("model", "QL-700;"),
        ("model", "Q" * 41),
        ("address", "usb://04f9:20c"),
        ("address", "usb://04f9 :2028"),
        ("address", "tcp://"),
        ("address", "192.168.1.60"),
    ],
)
def test_a_wrong_model_or_address_ends_before_stowly_hears_of_it(paths, responder_calls, option, value):
    # Sonst fiele erst nach der Anfrage auf, dass sich die neue Konfiguration nicht lesen ließe, und der Code
    # wäre verbraucht. Der Text nennt den Wert ohne Rand.
    stowly = FakeStowly()
    order: list[str] = []
    with pytest.raises(pairing.PairingError, match=f"^--{option} „") as refused:
        run_pair(stowly, paths, service=FakeService(order), **{option: f" {value} "})
    assert f'„{value}"' in str(refused.value)
    assert (stowly.requests, order, responder_calls) == ([], [], [])
    assert not paths.config.exists() and not paths.tls.exists() and not paths.state.exists()


def test_model_and_address_count_without_blanks_and_empty_ones_as_not_given(paths, tmp_path):
    # Bisher scheiterten "", " QL-700" und " usb://04f9:2028" erst nach der Anfrage: Die neue Konfiguration ließ
    # sich nicht genau so wieder lesen.
    write_config(paths, tmp_path, usb_brother("usb://04f9"))
    empty = dataclasses.replace(paths, sysfs=tmp_path / "leer")
    for blank in ("", "  \t"):
        stowly = FakeStowly()
        outcome = run_pair(stowly, empty, model=blank, address=blank)
        assert (outcome.model, stowly.requests[-1][1]["model"]) == (None, None)
        assert outcome.notes == [pairing.NO_PRINTER_HINT.format(model="QL-570")]
        assert models_and_addresses(paths) == [("QL-570", "usb://04f9")]
    stowly = FakeStowly()
    outcome = run_pair(stowly, empty, model=" QL-700 ")
    assert (outcome.model, stowly.requests[-1][1]["model"]) == ("QL-700", "QL-700")
    assert models_and_addresses(paths) == [("QL-700", "usb://04f9")]
    # Eine neue Konfiguration bekommt auch die Adresse ohne Rand.
    fresh = fresh_paths(tmp_path, "neu", tmp_path / "leer")
    run_pair(FakeStowly(), fresh, model=" QL-700", address=" usb://04f9:2028 ")
    assert models_and_addresses(fresh) == [("QL-700", "usb://04f9:2028")]


# --- Rückprüfung ---------------------------------------------------------------------------------


def health_of(port: int, path: str) -> tuple[int, Any]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        body = response.read()
        return response.status, json.loads(body) if response.status == 200 else None
    finally:
        connection.close()


PI_TOKEN = "druck-token-0123456789abcdef"
NONCE = "Nonce_aus-Stowly-0123"


def test_while_pairing_the_pi_proves_this_one_request():
    digest = pairing.csr_digest(
        "-----BEGIN CERTIFICATE REQUEST-----\r\nabc\r\n-----END CERTIFICATE REQUEST-----\r\n"
    )
    with REAL_RESPONDER(PI_TOKEN, digest, host="127.0.0.1", port=0) as port:
        assert port
        status, body = health_of(port, f"/v1/pair-proof?nonce={NONCE}")
        assert status == 200
        message = f"stowly-pair:{NONCE}:{digest}".encode("ascii")
        expected = hmac.new(PI_TOKEN.encode("utf-8"), message, hashlib.sha256).hexdigest()
        assert body == {"app": "stowly-print", "version": __version__, "proof": expected}
        assert pairing.pair_proof(PI_TOKEN, NONCE, digest) == expected
        # Nicht derselbe Nachweis wie in /v1/health des Druckdienstes, und den gibt es hier gar nicht.
        assert expected != pairing.proof_of(PI_TOKEN, NONCE)
        assert health_of(port, f"/v1/health?nonce={NONCE}")[0] == 404
        # Nur diese eine Frage, und nur mit einem brauchbaren nonce.
        assert health_of(port, "/v1/pair-proof")[0] == 404
        assert health_of(port, "/v1/pair-proof?nonce=kurz")[0] == 404
        assert health_of(port, f"/v1/pair-proof?nonce={NONCE}&nonce={NONCE}")[0] == 404
    with pytest.raises(OSError):
        health_of(port, f"/v1/pair-proof?nonce={NONCE}")  # danach ist der Port wieder zu


def test_the_digest_is_the_one_stowly_computes():
    # Zeilenenden und Rand zählen nicht; sonst ist es die SHA-256 des PEM.
    pem = "-----BEGIN CERTIFICATE REQUEST-----\nabc\n-----END CERTIFICATE REQUEST-----"
    assert pairing.csr_digest(pem) == hashlib.sha256(pem.encode("utf-8")).hexdigest()
    assert pairing.csr_digest("  " + pem.replace("\n", "\r\n") + "\r\n") == pairing.csr_digest(pem)


def test_a_busy_port_means_no_check_back():
    with socket.socket() as service:
        service.bind(("127.0.0.1", 0))
        service.listen()
        with REAL_RESPONDER(PI_TOKEN, "0" * 64, host="127.0.0.1", port=service.getsockname()[1]) as port:
            assert port is None


class FakeService(pairing.ServiceControl):
    """Ein Druckdienst, der nur mitschreibt."""

    def __init__(self, order: list[str], *, running: bool = True) -> None:
        super().__init__()
        self.order = order
        self.running = running

    def pause(self) -> bool:
        self.order.append("Dienst an" if not self.running else "Dienst hält")
        return self.running

    def resume(self) -> None:
        self.order.append("Dienst läuft")


def ordered_pair(paths: pairing.Paths, stowly: Any, order: list[str], **options: Any) -> pairing.Outcome:
    @contextlib.contextmanager
    def responder(token: str, digest: str) -> Iterator[int | None]:
        order.append(f"auf:{token}:{digest}")
        yield 8080
        order.append("zu")

    def post(url: str, payload: dict[str, Any]) -> pairing.Reply:
        order.append(urlsplit(url).path)
        return stowly(url, payload)

    options.setdefault("service", FakeService(order))
    return pairing.pair(
        SERVER,
        CODE,
        paths=paths,
        post=post,
        hostname="stowly-drucker",
        make_csr=key_and_csr,
        addresses=["192.168.1.20"],
        respond=responder,
        **options,
    )


def test_pairing_pauses_the_service_and_answers_the_check_back_while_it_asks(paths):
    stowly = FakeStowly()
    order: list[str] = []
    ordered_pair(paths, stowly, order)
    sent = stowly.requests[-1][1]
    assert order == [
        "Dienst hält",
        f"auf:{sent['token']}:{pairing.csr_digest(sent['csr'])}",
        "/api/pi/pair",
        "zu",
        "Dienst läuft",
    ]
    assert paths.config.exists()


def test_after_a_refusal_the_service_runs_again_and_nothing_is_written(paths):
    stowly = FakeStowly()
    stowly.answer = reply(422, error("Der Pi meldet Angaben, die nicht in sein Zertifikat dürfen."))
    order: list[str] = []
    with pytest.raises(pairing.PairingError):
        ordered_pair(paths, stowly, order)
    assert order[-1] == "Dienst läuft"
    assert not paths.config.exists()


def test_a_hangup_while_pairing_still_brings_the_service_back(paths):
    # Reißt die SSH-Sitzung ab (SIGHUP) oder beendet jemand den Installer (SIGTERM), läuft ``finally``.
    stowly = FakeStowly()
    order: list[str] = []

    def post(url: str, payload: dict[str, Any]) -> pairing.Reply:
        signal.raise_signal(signal.SIGTERM)
        return stowly(url, payload)

    with pytest.raises(SystemExit):
        pairing.pair(
            SERVER,
            CODE,
            paths=paths,
            post=post,
            hostname="stowly-drucker",
            make_csr=key_and_csr,
            addresses=["192.168.1.20"],
            service=FakeService(order),
        )
    assert order == ["Dienst hält", "Dienst läuft"]
    assert not paths.config.exists()
    # Danach gelten wieder die vorigen Signal-Behandlungen.
    assert signal.getsignal(signal.SIGTERM) is signal.SIG_DFL


def test_a_service_that_was_not_running_stays_off(paths):
    order: list[str] = []
    ordered_pair(paths, FakeStowly(), order, service=FakeService(order, running=False))
    assert "Dienst läuft" not in order


def test_the_service_is_paused_with_systemd_only_as_root(monkeypatch):
    calls: list[list[str]] = []

    def run(arguments: list[str], **_options: Any) -> subprocess.CompletedProcess:
        calls.append(arguments)
        return subprocess.CompletedProcess(arguments, 0)

    control = pairing.ServiceControl(run=run)
    monkeypatch.setattr(pairing.os, "geteuid", lambda: 1000, raising=False)
    assert control.pause() is False and calls == []
    monkeypatch.setattr(pairing.os, "geteuid", lambda: 0, raising=False)
    assert control.pause() is True
    control.resume()
    unit = pairing.SERVICE_UNIT
    assert calls == [
        ["systemctl", "is-active", "--quiet", unit],
        ["systemctl", "stop", unit],
        ["systemctl", "start", unit],
    ]
    # Läuft er nicht, bleibt es dabei.
    calls.clear()
    idle = pairing.ServiceControl(
        run=lambda arguments, **_o: calls.append(arguments) or subprocess.CompletedProcess(arguments, 3)
    )
    assert idle.pause() is False
    assert calls == [["systemctl", "is-active", "--quiet", unit]]


def test_the_default_check_back_gets_token_and_request_that_go_to_stowly(paths, responder_calls):
    stowly = FakeStowly()
    run_pair(stowly, paths)
    sent = stowly.requests[-1][1]
    assert responder_calls == [(sent["token"], pairing.csr_digest(sent["csr"]))]


def test_editor_lite_and_a_missing_printer_are_reported(paths, tmp_path):
    usb = tmp_path / "sys-lite"
    usb_device(usb, "1-1", "04f9", "209b", "08")
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb))
    assert outcome.model == "QL-800" and outcome.notes == [pairing.EDITOR_LITE_HINT]
    nothing = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=tmp_path / "leer"), model="QL-700")
    assert (nothing.printer_found, nothing.model) == (False, "QL-700")
    assert nothing.notes == [pairing.NO_PRINTER_HINT.format(model="QL-700")]
    unknown = tmp_path / "sys-lite-neu"
    usb_device(unknown, "1-1", "04f9", "20ee", "08")  # Editor Lite mit unbekannter Nummer: Modell ungeprüft
    assert run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=unknown)).notes == [
        f"{pairing.EDITOR_LITE_HINT} {pairing.EDITOR_LITE_AGAIN_HINT.format(config=paths.config)}"
    ]


def test_a_brother_in_editor_lite_mode_with_the_number_of_its_storage_asks_to_pair_again(paths, tmp_path):
    # Der QL-700 meldet sich im Editor-Lite-Modus als 2049 (Massenspeicher) statt 2042: Sein Modell kennt das
    # Koppeln dann nicht. Das Modell der Konfiguration bleibt, ungeprüft, und der Hinweis rät, danach noch
    # einmal zu koppeln.
    usb = tmp_path / "sys-ql700-lite"
    usb_device(usb, "1-1", "04f9", "2049", "08")
    lite = dataclasses.replace(paths, sysfs=usb)
    write_config(paths, tmp_path, usb_brother("usb://04f9", model="QL-600"))
    outcome = run_pair(FakeStowly(), lite)
    assert (outcome.detected, outcome.notes) == (
        None,
        [f"{pairing.EDITOR_LITE_HINT} {pairing.EDITOR_LITE_AGAIN_HINT.format(config=paths.config)}"],
    )
    assert models_and_addresses(paths) == [("QL-600", "usb://04f9")]
    # Eine erste Kopplung bekommt die Vorgabe und denselben Rat.
    fresh = fresh_paths(tmp_path, "neu", usb)
    assert run_pair(FakeStowly(), fresh).notes == [
        f"{pairing.EDITOR_LITE_HINT} {pairing.EDITOR_LITE_AGAIN_HINT.format(config=fresh.config)}"
    ]
    assert models_and_addresses(fresh) == [(pairing.DEFAULT_MODEL, "usb://04f9")]
    # Gilt er einem anderen Eintrag (usb://04f9 dahinter), prüft ein neues Koppeln nichts: nur der Hinweis.
    lager = PrinterConfig(name="lager", driver="brother_ql", model="QL-570", address="usb://04f9")
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"), lager)
    assert run_pair(FakeStowly(), lite).notes == [pairing.EDITOR_LITE_HINT]
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9:2028"), ("QL-570", "usb://04f9")]


def test_a_first_pairing_without_a_printer_names_the_default_model(paths, tmp_path):
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=tmp_path / "leer"))
    assert outcome.notes == [pairing.NO_PRINTER_HINT.format(model=pairing.DEFAULT_MODEL)]
    assert load_config(paths.config).printers[0].model == pairing.DEFAULT_MODEL == "QL-800"


def test_pairing_again_with_the_printer_off_keeps_the_model_and_says_so(paths, tmp_path):
    run_pair(FakeStowly(), paths)
    # Der neue Drucker hat sich selbst ausgeschaltet (Auto Power Off): Am USB hängt nichts.
    again = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=tmp_path / "leer"))
    assert (again.printer_found, again.model) == (False, None)
    assert again.notes == [pairing.NO_PRINTER_HINT.format(model="QL-570")]
    assert load_config(paths.config).printers[0].model == "QL-570"


def test_a_brother_at_the_usb_that_no_entry_uses_gets_a_hint_how_to_add_it(paths, tmp_path):
    # Nur ein Bild-Treiber oder nur Brother im Netz: Was das Koppeln am USB erkennt, betrifft keinen davon.
    paths.config.parent.mkdir(parents=True)
    _keller, bild, netz = full_config(tmp_path).printers
    for printers in ((bild,), (netz,), (bild, netz)):
        previous = dataclasses.replace(
            full_config(tmp_path), token="mein-eigenes-token-0123456789", printers=printers
        )
        paths.config.write_text(dump_config(previous), encoding="utf-8")
        again = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=tmp_path / "leer"))
        assert (again.printer_found, again.notes) == (False, [])
        # Ein QL-570 am USB (aus ``paths``) ändert kein Modell; der Hinweis sagt, wie er hineinkommt.
        found = run_pair(FakeStowly(), paths, model="QL-700")
        assert (found.printer_found, found.model, found.detected) == (True, "QL-570", "QL-570")
        assert found.notes == [
            pairing.NO_USB_ENTRY_HINT.format(
                model="QL-570", product="2028", config=paths.config, suggested="usb://04f9", name="usb"
            )
        ]
        assert [printer.model for printer in load_config(paths.config).printers] == [
            printer.model for printer in printers
        ]


def write_config(paths: pairing.Paths, tmp_path: Path, *printers: PrinterConfig) -> None:
    """Eine bisherige Konfiguration mit diesen Druckern, wie von Hand geschrieben."""
    previous = dataclasses.replace(
        full_config(tmp_path), token="mein-eigenes-token-0123456789", printers=printers
    )
    paths.config.parent.mkdir(parents=True, exist_ok=True)
    paths.config.write_text(dump_config(previous), encoding="utf-8")


def usb_brother(address: str, model: str = "QL-570") -> PrinterConfig:
    """Der Drucker „keller" mit dieser Adresse, etwa einer mit Produktnummer."""
    return PrinterConfig(name="keller", driver="brother_ql", model=model, address=address, media="62")


def fresh_paths(tmp_path: Path, name: str, sysfs: Path) -> pairing.Paths:
    """Orte für eine erste Kopplung: noch keine Konfiguration."""
    return pairing.Paths(
        config=tmp_path / name / "stowly-print.toml",
        tls=tmp_path / name / "tls",
        state=tmp_path / name / "pairing.json",
        sysfs=sysfs,
    )


def test_the_recognised_model_wins_over_model_by_hand(paths, tmp_path):
    stowly = FakeStowly()
    first = run_pair(stowly, paths, model="QL-800")
    assert (first.model, stowly.requests[-1][1]["model"]) == ("QL-570", "QL-570")
    assert load_config(paths.config).printers[0].model == "QL-570"
    again = run_pair(stowly, paths, model="QL-700")
    assert (again.model, again.notes, stowly.requests[-1][1]["model"]) == ("QL-570", [], "QL-570")
    assert load_config(paths.config).printers[0].model == "QL-570"
    # Ohne erkannten Drucker gilt die Angabe von Hand: in der Konfiguration, für Stowly und im Ergebnis.
    empty = tmp_path / "leer"
    by_hand = run_pair(stowly, dataclasses.replace(paths, sysfs=empty), model="QL-700")
    assert (by_hand.model, stowly.requests[-1][1]["model"]) == ("QL-700", "QL-700")
    assert load_config(paths.config).printers[0].model == "QL-700"
    fresh = fresh_paths(tmp_path, "neu", empty)
    assert run_pair(FakeStowly(), fresh, model="QL-700").model == "QL-700"
    assert load_config(fresh.config).printers[0].model == "QL-700"


def test_the_brother_at_the_usb_gets_the_model_even_behind_one_in_the_network(paths, tmp_path):
    _keller, bild, netz = full_config(tmp_path).printers
    write_config(paths, tmp_path, netz, bild, usb_brother("usb://04f9"))
    usb = tmp_path / "sys-ql600"
    usb_device(usb, "1-1", "04f9", "20c0", "07")
    stowly = FakeStowly()
    outcome = run_pair(stowly, dataclasses.replace(paths, sysfs=usb))
    assert (outcome.model, outcome.notes, stowly.requests[-1][1]["model"]) == ("QL-600", [], "QL-600")
    models = ["QL-820NWB", None, "QL-600"]
    assert [printer.model for printer in load_config(paths.config).printers] == models
    # Die Hinweise gelten dem am USB.
    nothing = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=tmp_path / "leer"))
    assert nothing.notes == [pairing.NO_PRINTER_HINT.format(model="QL-600")]
    unknown = tmp_path / "sys-neu"
    usb_device(unknown, "1-1", "04f9", "20ff", "07")
    strange = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=unknown))
    assert strange.notes == [
        pairing.UNKNOWN_MODEL_HINT.format(product="20ff", model="QL-600", config=paths.config)
    ]
    assert [printer.model for printer in load_config(paths.config).printers] == models


def test_a_fixed_address_of_another_printer_stays_and_the_hint_says_what_to_enter(paths, tmp_path):
    # Die Adresse nennt den alten QL-570 (2028); am USB hängt jetzt ein QL-600 (20c0).
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))
    usb = tmp_path / "sys-ql600"
    usb_device(usb, "1-1", "04f9", "20c0", "07")
    stowly = FakeStowly()
    outcome = run_pair(stowly, dataclasses.replace(paths, sysfs=usb))
    hint = pairing.ADDRESS_MISMATCH_HINT.format(
        model="QL-600",
        product="20c0",
        config=paths.config,
        address="usb://04f9:2028",
        suggested="usb://04f9",
    )
    assert outcome.notes == [hint]
    assert 'address = "usb://04f9"' in hint and 'model = "QL-600"' in hint and str(paths.config) in hint
    # Stowly hört, was am USB hängt; die Konfiguration behält Modell und Adresse.
    sent = stowly.requests[-1][1]
    assert (outcome.model, outcome.printer_found, sent["model"], sent["printer_found"]) == (
        "QL-600",
        True,
        "QL-600",
        True,
    )
    printer = load_config(paths.config).printers[0]
    assert (printer.model, printer.address) == ("QL-570", "usb://04f9:2028")
    # Auch --model ändert nichts: Es gilt nur, wenn am USB keiner erkannt wird. Stowly hört weiter, was dort
    # hängt.
    stowly = FakeStowly()
    by_hand = run_pair(stowly, dataclasses.replace(paths, sysfs=usb), model="QL-700")
    assert (by_hand.model, by_hand.detected, by_hand.notes) == ("QL-600", "QL-600", [hint])
    assert stowly.requests[-1][1]["model"] == "QL-600"
    printer = load_config(paths.config).printers[0]
    assert (printer.model, printer.address) == ("QL-570", "usb://04f9:2028")


def test_with_two_brothers_the_one_the_address_names_is_chosen(paths, tmp_path):
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028", model="QL-800"))
    usb = tmp_path / "sys-zwei"
    usb_device(usb, "1-1", "04f9", "20c0", "07")  # in sysfs zuerst
    usb_device(usb, "1-2", "04f9", "2028", "07")
    stowly = FakeStowly()
    outcome = run_pair(stowly, dataclasses.replace(paths, sysfs=usb))
    assert (outcome.model, outcome.notes, stowly.requests[-1][1]["model"]) == ("QL-570", [], "QL-570")
    printer = load_config(paths.config).printers[0]
    assert (printer.model, printer.address) == ("QL-570", "usb://04f9:2028")


def test_with_two_entries_the_printer_of_the_second_gets_no_advice_to_switch(paths, tmp_path):
    # Zwei Brother mit je eigenem Eintrag; der erste (QL-570) ist aus, der zweite (QL-800) hängt am USB.
    second = PrinterConfig(
        name="buero", driver="brother_ql", model="QL-800", address="usb://04f9:209b", media="62"
    )
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"), second)
    usb = tmp_path / "sys-nur-zweiter"
    usb_device(usb, "1-1", "04f9", "209b", "07")
    stowly = FakeStowly()
    outcome = run_pair(stowly, dataclasses.replace(paths, sysfs=usb))
    # Kein Rat, den ersten Eintrag auf den QL-800 umzustellen: Der zweite spricht ihn schon an.
    assert (outcome.notes, outcome.model, stowly.requests[-1][1]["model"]) == ([], "QL-800", "QL-800")
    assert [(printer.model, printer.address) for printer in load_config(paths.config).printers] == [
        ("QL-570", "usb://04f9:2028"),
        ("QL-800", "usb://04f9:209b"),
    ]
    assert pairing.reached_by_another(load_config(paths.config).printers, pairing.find_printers(usb)[0])
    assert not pairing.reached_by_another((usb_brother("usb://04f9:2028"),), pairing.find_printers(usb)[0])
    # Auch --model gibt dem ersten kein Modell: Am USB hängt ja einer, nur nicht seiner.
    by_hand = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb), model="QL-800")
    assert (by_hand.notes, by_hand.detected) == ([], "QL-800")
    assert [(printer.model, printer.address) for printer in load_config(paths.config).printers] == [
        ("QL-570", "usb://04f9:2028"),
        ("QL-800", "usb://04f9:209b"),
    ]


def buero(address: str = "usb://04f9:209b", model: str = "QL-800") -> PrinterConfig:
    """Ein zweiter Brother „buero" mit eigener Adresse am USB."""
    return PrinterConfig(name="buero", driver="brother_ql", model=model, address=address, media="62")


def models_and_addresses(paths: pairing.Paths) -> list[tuple[str | None, str | None]]:
    return [(printer.model, printer.address) for printer in load_config(paths.config).printers]


def test_with_two_entries_at_the_usb_only_the_first_gets_the_model(paths, tmp_path):
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"), buero())
    usb = tmp_path / "sys-beide"
    usb_device(usb, "1-1", "04f9", "209b", "07")
    usb_device(usb, "1-2", "04f9", "2028", "07")
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb))
    assert (outcome.detected, outcome.notes) == ("QL-570", [])
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9:2028"), ("QL-800", "usb://04f9:209b")]
    # Ohne Drucker am USB gilt --model, aber auch nur für den ersten Brother am USB.
    empty = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=tmp_path / "leer"), model="QL-700")
    assert empty.notes == [pairing.NO_PRINTER_HINT.format(model="QL-700")]
    assert models_and_addresses(paths) == [("QL-700", "usb://04f9:2028"), ("QL-800", "usb://04f9:209b")]


@pytest.mark.parametrize("ports", [("20c0", "209b"), ("209b", "20c0")])
def test_after_a_swap_with_two_entries_the_advice_comes_whatever_the_port(paths, tmp_path, ports):
    # keller war ein QL-570 (2028) und ist jetzt ein QL-600 (20c0); buero (QL-800) hängt daneben.
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"), buero())
    usb = tmp_path / "sys-tausch"
    for number, product in enumerate(ports, 1):
        usb_device(usb, f"1-{number}", "04f9", product, "07")
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb), model="QL-700")
    # Der Rat gilt dem QL-600, den kein Eintrag anspricht; neben dem QL-800 mit Produktnummer.
    assert outcome.notes == [
        pairing.ADDRESS_MISMATCH_HINT.format(
            model="QL-600",
            product="20c0",
            config=paths.config,
            address="usb://04f9:2028",
            suggested="usb://04f9:20c0",
        )
    ]
    assert (outcome.detected, outcome.model) == ("QL-600", "QL-600")
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9:2028"), ("QL-800", "usb://04f9:209b")]


@pytest.mark.parametrize("lite_first", [True, False])
def test_beside_a_brother_in_editor_lite_mode_the_one_the_driver_sees_counts(paths, tmp_path, lite_first):
    usb = tmp_path / "sys-lite-und-ql600"
    devices = [("209b", "08"), ("20c0", "07")]  # ein QL-800 im Editor-Lite-Modus und ein QL-600
    for number, (product, interface_class) in enumerate(devices if lite_first else devices[::-1], 1):
        usb_device(usb, f"1-{number}", "04f9", product, interface_class)
    with_lite = dataclasses.replace(paths, sysfs=usb)
    # usb://04f9: Der Treiber nimmt den QL-600, den QL-800 sieht er nicht; also gilt das Modell des QL-600.
    write_config(paths, tmp_path, usb_brother("usb://04f9"))
    outcome = run_pair(FakeStowly(), with_lite)
    assert (outcome.detected, outcome.notes) == ("QL-600", [])
    assert models_and_addresses(paths) == [("QL-600", "usb://04f9")]
    # Die Adresse des alten QL-570: Der Rat gilt dem QL-600, mit Produktnummer (zwei Brother am USB).
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))
    fixed = run_pair(FakeStowly(), with_lite)
    assert fixed.notes == [
        pairing.ADDRESS_MISMATCH_HINT.format(
            model="QL-600",
            product="20c0",
            config=paths.config,
            address="usb://04f9:2028",
            suggested="usb://04f9:20c0",
        )
    ]
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9:2028")]
    # Nennt die Adresse den im Editor-Lite-Modus, geht es um ihn: nur der Hinweis dazu.
    write_config(paths, tmp_path, usb_brother("usb://04f9:209b"))
    lite = run_pair(FakeStowly(), with_lite)
    assert (lite.detected, lite.notes) == ("QL-800", [pairing.EDITOR_LITE_HINT])


@pytest.mark.parametrize("lite_first", [True, False])
def test_beside_the_printer_of_another_entry_the_one_in_editor_lite_mode_counts(paths, tmp_path, lite_first):
    # keller (usb://04f9) steckt im Editor-Lite-Modus und meldet dort eine unbekannte Nummer; daneben hängt der
    # QL-800 von buero. Um ihn geht es nicht: keller bekommt nicht dessen Modell, und der Hinweis kommt.
    write_config(paths, tmp_path, usb_brother("usb://04f9"), buero())
    usb = tmp_path / "sys-lite-und-buero"
    devices = [("20ee", "08"), ("209b", "07")]
    for number, (product, interface_class) in enumerate(devices if lite_first else devices[::-1], 1):
        usb_device(usb, f"1-{number}", "04f9", product, interface_class)
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb))
    # Danach spräche usb://04f9 beide an: Den Rat dazu gibt erst ein neues Koppeln.
    assert outcome.notes == [
        f"{pairing.EDITOR_LITE_HINT} {pairing.EDITOR_LITE_AGAIN_HINT.format(config=paths.config)}"
    ]
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9"), ("QL-800", "usb://04f9:209b")]


@pytest.mark.parametrize("lite_first", [True, False])
def test_the_model_of_a_brother_in_editor_lite_mode_never_goes_to_a_printer_the_driver_sees(
    paths, tmp_path, lite_first
):
    # usb://04f9 spricht den QL-570 an, den lager gezielter nennt, und einen QL-800 im Editor-Lite-Modus. Um den
    # geht es, doch drucken würde keller auf dem QL-570: keller bekommt keins der beiden Modelle.
    lager = PrinterConfig(name="lager", driver="brother_ql", model="QL-570", address="usb://04f9:2028")
    write_config(paths, tmp_path, usb_brother("usb://04f9", model="QL-700"), lager)
    usb = tmp_path / "sys-lite-und-lager"
    devices = [("209b", "08"), ("2028", "07")]
    for number, (product, interface_class) in enumerate(devices if lite_first else devices[::-1], 1):
        usb_device(usb, f"1-{number}", "04f9", product, interface_class)
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb), model="QL-810W")
    assert outcome.detected == "QL-800"
    assert outcome.notes == [
        f"{pairing.EDITOR_LITE_HINT} {pairing.EDITOR_LITE_AGAIN_HINT.format(config=paths.config)}"
    ]
    assert models_and_addresses(paths) == [("QL-700", "usb://04f9"), ("QL-570", "usb://04f9:2028")]
    # Steckt er allein am USB im Editor-Lite-Modus, gilt sein Modell wie bisher.
    alone = tmp_path / "sys-lite-allein"
    usb_device(alone, "1-1", "04f9", "209b", "08")
    write_config(paths, tmp_path, usb_brother("usb://04f9", model="QL-700"))
    assert run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=alone)).notes == [pairing.EDITOR_LITE_HINT]
    assert models_and_addresses(paths) == [("QL-800", "usb://04f9")]


def test_the_printer_another_entry_names_more_closely_lends_no_model(paths, tmp_path):
    # Nur der QL-800 hängt am USB; buero nennt seine Produktnummer, keller nur den Hersteller. keller bleibt beim
    # QL-570, auch gegen --model, und ein Hinweis ist nicht nötig.
    usb = tmp_path / "sys-ql800"
    usb_device(usb, "1-1", "04f9", "209b", "07")
    write_config(paths, tmp_path, usb_brother("usb://04f9"), buero())
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb), model="QL-700")
    assert (outcome.detected, outcome.notes) == ("QL-800", [])
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9"), ("QL-800", "usb://04f9:209b")]
    # Umgekehrt nennt keller die Produktnummer des QL-600 und buero nur den Hersteller: Er ist kellers Drucker.
    ql600 = tmp_path / "sys-ql600"
    usb_device(ql600, "1-1", "04f9", "20c0", "07")
    write_config(paths, tmp_path, usb_brother("usb://04f9:20c0"), buero("usb://04f9"))
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=ql600))
    assert (outcome.detected, outcome.notes) == ("QL-600", [])
    assert models_and_addresses(paths) == [("QL-600", "usb://04f9:20c0"), ("QL-800", "usb://04f9")]
    # Auch mit unbekannter Produktnummer kein Hinweis: Er gälte buero, nennte aber kellers Modell.
    strange = tmp_path / "sys-20ff"
    usb_device(strange, "1-1", "04f9", "20ff", "07")
    write_config(paths, tmp_path, usb_brother("usb://04f9"), buero("usb://04f9:20ff"))
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=strange), model="QL-700")
    assert (outcome.detected, outcome.notes) == (None, [])
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9"), ("QL-800", "usb://04f9:20ff")]
    # Spricht kellers Adresse dagegen mehrere an, die sich unterscheiden lassen, nennt der Rat sie trotzdem.
    twins = tmp_path / "sys-zwei-ql800"
    usb_device(twins, "1-1", "04f9", "209b", "07", serial="S1")
    usb_device(twins, "1-2", "04f9", "209b", "07", serial="S2")
    write_config(paths, tmp_path, usb_brother("usb://04f9"), buero())
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=twins))
    choices = "QL-800: usb://04f9:209b/S1, QL-800: usb://04f9:209b/S2"
    assert outcome.notes == [
        pairing.AMBIGUOUS_ADDRESS_HINT.format(config=paths.config, address="usb://04f9", choices=choices)
    ]
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9"), ("QL-800", "usb://04f9:209b")]


@pytest.mark.parametrize("ports", [("2028", "20c0"), ("20c0", "2028")])
def test_an_address_that_reaches_two_brothers_keeps_the_model_and_names_both(paths, tmp_path, ports):
    # Beim Tausch hängen der alte QL-570 und der neue QL-600 am USB, und usb://04f9 spricht beide an. Welchen
    # der Druckdienst nimmt, entscheidet die Reihenfolge von libusb, nicht die von sysfs.
    write_config(paths, tmp_path, usb_brother("usb://04f9"))
    usb = tmp_path / "sys-tausch-beide"
    for number, product in enumerate(ports, 1):
        usb_device(usb, f"1-{number}", "04f9", product, "07")
    stowly = FakeStowly()
    outcome = run_pair(stowly, dataclasses.replace(paths, sysfs=usb), model="QL-700")
    named = {"2028": "QL-570: usb://04f9:2028", "20c0": "QL-600: usb://04f9:20c0"}
    assert outcome.notes == [
        pairing.AMBIGUOUS_ADDRESS_HINT.format(
            config=paths.config, address="usb://04f9", choices=", ".join(named[product] for product in ports)
        )
    ]
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9")]
    # Stowly und die Zeile „Am USB erkannt" bekommen das Modell des gewählten Geräts, nie --model.
    first = {"2028": "QL-570", "20c0": "QL-600"}[ports[0]]
    assert (outcome.detected, stowly.requests[-1][1]["model"]) == (first, first)


@pytest.mark.parametrize("ports", [("20c0", "209b"), ("209b", "20c0")])
def test_an_address_that_reaches_the_printer_of_another_entry_too_keeps_the_model(paths, tmp_path, ports):
    # keller hat usb://04f9, buero usb://04f9:209b. Beim Tausch von kellers Drucker gegen einen QL-600 spricht
    # usb://04f9 auch bueros QL-800 an: Der Druckdienst kann für keller auch ihn nehmen.
    write_config(paths, tmp_path, usb_brother("usb://04f9"), buero())
    usb = tmp_path / "sys-tausch-buero"
    for number, product in enumerate(ports, 1):
        usb_device(usb, f"1-{number}", "04f9", product, "07")
    stowly = FakeStowly()
    outcome = run_pair(stowly, dataclasses.replace(paths, sysfs=usb), model="QL-700")
    named = {"20c0": "QL-600: usb://04f9:20c0", "209b": "QL-800: usb://04f9:209b"}
    assert outcome.notes == [
        pairing.AMBIGUOUS_ADDRESS_HINT.format(
            config=paths.config, address="usb://04f9", choices=", ".join(named[product] for product in ports)
        )
    ]
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9"), ("QL-800", "usb://04f9:209b")]
    # Gewählt ist der QL-600, den kein anderer Eintrag nennt.
    assert (outcome.detected, stowly.requests[-1][1]["model"]) == ("QL-600", "QL-600")


def test_two_brothers_of_one_model_at_one_address_are_named_by_serial_number(paths, tmp_path):
    # Welchen der beiden QL-600 der Druckdienst nimmt, ist offen; ihr Modell nicht: Es gilt, auch gegen --model.
    usb = tmp_path / "sys-zwei-ql600"
    usb_device(usb, "1-1", "04f9", "20c0", "07", serial="A1B2C3")
    usb_device(usb, "1-2", "04f9", "20c0", "07", serial="D4E5F6")
    choices = "QL-600: usb://04f9:20c0/A1B2C3, QL-600: usb://04f9:20c0/D4E5F6"
    for address in ("usb://04f9", "usb://04f9:20c0"):
        write_config(paths, tmp_path, usb_brother(address))
        outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb), model="QL-700")
        assert outcome.notes == [
            pairing.AMBIGUOUS_ADDRESS_HINT.format(config=paths.config, address=address, choices=choices)
        ]
        assert (outcome.detected, models_and_addresses(paths)) == ("QL-600", [("QL-600", address)])


def test_two_brothers_of_one_model_no_address_can_tell_apart_get_their_model_without_a_hint(paths, tmp_path):
    # Ohne brauchbare Seriennummer trennt keine Adresse die beiden: nichts zu wählen, also kein Rat.
    usb = tmp_path / "sys-zwei-ohne"
    usb_device(usb, "1-1", "04f9", "20c0", "07")
    usb_device(usb, "1-2", "04f9", "20c0", "07", serial="mit Leerzeichen")
    write_config(paths, tmp_path, usb_brother("usb://04f9"))
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb), model="QL-700")
    assert (outcome.detected, outcome.notes) == ("QL-600", [])
    assert models_and_addresses(paths) == [("QL-600", "usb://04f9")]
    # Meldet nur einer eine brauchbare, lässt sich wenigstens der festlegen.
    one = tmp_path / "sys-einer-mit"
    usb_device(one, "1-1", "04f9", "20c0", "07", serial="A1B2C3")
    usb_device(one, "1-2", "04f9", "20c0", "07")
    write_config(paths, tmp_path, usb_brother("usb://04f9"))
    assert run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=one)).notes == [
        pairing.AMBIGUOUS_ADDRESS_HINT.format(
            config=paths.config,
            address="usb://04f9",
            choices="QL-600: usb://04f9:20c0/A1B2C3, QL-600: usb://04f9:20c0",
        )
    ]
    assert models_and_addresses(paths) == [("QL-600", "usb://04f9")]


def test_the_choices_for_an_address_of_several_brothers_name_each_once():
    ql570 = pairing.UsbPrinter(product="2028", model="QL-570", editor_lite=False)
    ql600 = pairing.UsbPrinter(product="20c0", model="QL-600", editor_lite=False)
    unknown = pairing.UsbPrinter(product="20ff", model=None, editor_lite=False)
    printers = [ql600, ql570, ql600, unknown]
    assert pairing.address_choices(printers, printers, []) == [
        "QL-600: usb://04f9:20c0",
        "QL-570: usb://04f9:2028",
        "Produktnummer 20ff: usb://04f9:20ff",
    ]
    assert pairing.address_choices([ql600, ql600], [ql600, ql600], []) == ["QL-600: usb://04f9:20c0"]


def test_a_new_configuration_at_an_address_of_two_brothers_takes_the_model_by_hand(tmp_path):
    usb = tmp_path / "sys-beide"
    usb_device(usb, "1-1", "04f9", "2028", "07")
    usb_device(usb, "1-2", "04f9", "20c0", "07")
    for name, model in (("vorgabe", None), ("von-hand", "QL-700")):
        fresh = fresh_paths(tmp_path, name, usb)
        outcome = run_pair(FakeStowly(), fresh, model=model)
        assert outcome.notes == [
            pairing.AMBIGUOUS_ADDRESS_HINT.format(
                config=fresh.config,
                address="usb://04f9",
                choices="QL-570: usb://04f9:2028, QL-600: usb://04f9:20c0",
            )
        ]
        assert models_and_addresses(fresh) == [(model or pairing.DEFAULT_MODEL, "usb://04f9")]


def test_two_brothers_with_the_same_product_number_get_the_serial_number_in_the_advice(paths, tmp_path):
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))

    def advice(name: str, *serials: str | None) -> list[str]:
        usb = tmp_path / name
        for number, serial in enumerate(serials, 1):
            usb_device(usb, f"1-{number}", "04f9", "20c0", "07", serial=serial)
        return run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb)).notes

    def hint(suggested: str) -> list[str]:
        return [
            pairing.ADDRESS_MISMATCH_HINT.format(
                model="QL-600",
                product="20c0",
                config=paths.config,
                address="usb://04f9:2028",
                suggested=suggested,
            )
        ]

    # Zwei QL-600: usb://04f9:20c0 träfe womöglich den anderen.
    assert advice("sys-mit", "A1B2C3", "D4E5F6") == hint("usb://04f9:20c0/A1B2C3")
    # Ohne brauchbare Seriennummer bleibt nur die Produktnummer.
    assert advice("sys-ohne", None, None) == hint("usb://04f9:20c0")
    assert advice("sys-unbrauchbar", "mit Leerzeichen", "D4E5F6") == hint("usb://04f9:20c0")
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9:2028")]


def test_a_second_entry_at_the_usb_that_is_off_keeps_the_product_number_in_the_advice(paths, tmp_path):
    usb = tmp_path / "sys-ql600"
    usb_device(usb, "1-1", "04f9", "20c0", "07", serial="A1B2C3")
    alone = dataclasses.replace(paths, sysfs=usb)

    def hint(suggested: str) -> list[str]:
        return [
            pairing.ADDRESS_MISMATCH_HINT.format(
                model="QL-600",
                product="20c0",
                config=paths.config,
                address="usb://04f9:2028",
                suggested=suggested,
            )
        ]

    # buero (QL-800) ist aus: usb://04f9 träfe ihn, sobald er wieder an ist.
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"), buero())
    assert run_pair(FakeStowly(), alone).notes == hint("usb://04f9:20c0")
    # Nennt der andere Eintrag dieselbe Produktnummer (für ein anderes Gerät), kommt die Seriennummer dazu.
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"), buero("usb://04f9:20c0/D4E5F6", "QL-600"))
    assert run_pair(FakeStowly(), alone).notes == hint("usb://04f9:20c0/A1B2C3")
    assert models_and_addresses(paths) == [
        ("QL-570", "usb://04f9:2028"),
        ("QL-600", "usb://04f9:20c0/D4E5F6"),
    ]


@pytest.mark.parametrize("product", ["", "20c"])
def test_a_device_without_a_proper_product_number_is_skipped(paths, tmp_path, product):
    # Etwa leer, weil das Gerät beim Lesen verschwand; daneben hängt ein QL-800. Ohne Produktnummer gäbe es
    # weder Modell noch Adresse, und der Rat hieße "usb://04f9:".
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))
    usb = tmp_path / "sys-kaputt"
    usb_device(usb, "1-1", "04f9", product, "07")
    usb_device(usb, "1-2", "04f9", "209b", "07")
    assert pairing.find_printers(usb) == [
        pairing.UsbPrinter(product="209b", model="QL-800", editor_lite=False)
    ]
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb))
    assert outcome.notes == [
        pairing.ADDRESS_MISMATCH_HINT.format(
            model="QL-800",
            product="209b",
            config=paths.config,
            address="usb://04f9:2028",
            suggested="usb://04f9",
        )
    ]
    # Ruft jemand suggested_address doch mit so einem Gerät auf, bleibt es bei einer brauchbaren Adresse.
    broken = pairing.UsbPrinter(product=product, model=None, editor_lite=False)
    assert pairing.suggested_address(broken, [broken, broken], []) == "usb://04f9"


def test_the_suggested_address_is_as_short_as_it_safely_can_be(tmp_path):
    suggest = pairing.suggested_address
    ql600 = pairing.UsbPrinter(product="20c0", model="QL-600", editor_lite=False, serial="A1B2C3")
    lite = pairing.UsbPrinter(product="209b", model="QL-800", editor_lite=True)
    keller = usb_brother("usb://04f9:2028")  # der Eintrag, den das Koppeln anpasst, zählt nicht
    _keller, bild, netz = full_config(tmp_path).printers
    assert suggest(ql600, [ql600], []) == suggest(ql600, [ql600], [keller, bild, netz]) == "usb://04f9"
    # Neben einem zweiten Brother am USB, auch einem im Editor-Lite-Modus: mit Produktnummer.
    assert suggest(ql600, [ql600, lite], [keller]) == "usb://04f9:20c0"
    # Ein weiterer Eintrag ohne Produktnummer oder mit derselben (gleich geschrieben wie beim Treiber) könnte
    # dasselbe Modell treffen: dann mit Seriennummer.
    for address in ("usb://04f9/D4E5F6", "USB://0x04F9:0x20C0/D4E5F6"):
        assert suggest(ql600, [ql600], [keller, buero(address)]) == "usb://04f9:20c0/A1B2C3"
    assert suggest(ql600, [ql600], [keller, buero("usb://04f9:209b")]) == "usb://04f9:20c0"


def test_only_brother_entries_count_and_the_adjusted_one_need_not_come_first(tmp_path):
    suggest = pairing.suggested_address
    ql600 = pairing.UsbPrinter(product="20c0", model="QL-600", editor_lite=False, serial="A1B2C3")
    keller = usb_brother("usb://04f9:2028")
    # Ein Bild-Drucker mit einer Adresse am USB spricht keinen Brother an.
    image_at_usb = PrinterConfig(name="bild", driver="image", address="usb://04f9", directory=tmp_path)
    assert not pairing.reached_by_another([keller, image_at_usb], ql600)
    assert pairing.reached_by_another([keller, buero("usb://04f9")], ql600)
    assert suggest(ql600, [ql600], [keller, image_at_usb]) == "usb://04f9"
    assert suggest(ql600, [ql600], [keller, buero("usb://04f9")]) == "usb://04f9:20c0/A1B2C3"
    image_closer = dataclasses.replace(image_at_usb, address="usb://04f9:20c0")
    by_maker = usb_brother("usb://04f9")
    assert not pairing.reached_closer_by_another([by_maker, image_closer], ql600, "usb://04f9")
    # Der Eintrag, den das Koppeln anpasst, zählt auch hinter einem Drucker im Netz nicht mit.
    _keller, _bild, netz = full_config(tmp_path).printers
    assert suggest(ql600, [ql600], [netz, keller]) == "usb://04f9"


def test_how_closely_an_address_names_a_printer():
    closeness = pairing.address_specificity
    named = ["usb://04f9", "USB://0x04F9:0x20C0", "usb://04f9/A1B2C3", "usb://04f9:20c0/A1B2C3"]
    assert [closeness(address) for address in named] == [0, 1, 2, 2]
    unnamed = ["tcp://192.168.1.60:9100", "usb://04f9:20c", "", None]
    assert [closeness(address) for address in unnamed] == [-1, -1, -1, -1]
    closer = pairing.reached_closer_by_another
    ql800 = pairing.UsbPrinter(product="209b", model="QL-800", editor_lite=False, serial="S1")
    by_product = usb_brother("usb://04f9:209b")
    # Gezielter als die Adresse des Eintrags, den das Koppeln anpasst; gleich gezielt zählt nicht.
    assert closer([usb_brother("usb://04f9"), buero()], ql800, "usb://04f9")
    assert not closer([by_product, buero()], ql800, "usb://04f9:209b")
    assert closer([by_product, buero("usb://04f9:209b/S1")], ql800, "usb://04f9:209b")
    assert not closer([by_product, buero("usb://04f9")], ql800, "usb://04f9:209b")


def test_choosing_falls_back_to_a_printer_nobody_else_names_then_to_the_first():
    ql800 = pairing.UsbPrinter(product="209b", model="QL-800", editor_lite=False)
    ql570 = pairing.UsbPrinter(product="2028", model="QL-570", editor_lite=False)
    lite = pairing.UsbPrinter(product="2042", model="QL-700", editor_lite=True)
    # keller nennt den alten QL-570, buero spricht den QL-800 an: Es geht um den im Editor-Lite-Modus, den kein
    # anderer Eintrag anspricht.
    keller = usb_brother("usb://04f9:2028")
    assert pairing.choose_printer([ql800, lite], "usb://04f9:2028", [keller, buero()]) is lite
    # Spricht jeden ein anderer Eintrag an, zählt der erste in sysfs.
    lager = PrinterConfig(name="lager", driver="brother_ql", model="QL-570", address="usb://04f9:2028")
    entries = [usb_brother("usb://04f9:20c0"), buero(), lager]
    assert pairing.choose_printer([ql800, ql570], "usb://04f9:20c0", entries) is ql800
    assert pairing.choose_printer([ql570, ql800], "usb://04f9:20c0", entries) is ql570


def test_beside_other_brothers_the_hint_names_the_product_number(paths, tmp_path):
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))
    usb = tmp_path / "sys-zwei-andere"
    usb_device(usb, "1-1", "04f9", "20c0", "07")  # in sysfs zuerst: um ihn geht der Hinweis
    usb_device(usb, "1-2", "04f9", "209b", "07")
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb))
    assert outcome.notes == [
        pairing.ADDRESS_MISMATCH_HINT.format(
            model="QL-600",
            product="20c0",
            config=paths.config,
            address="usb://04f9:2028",
            suggested="usb://04f9:20c0",
        )
    ]
    # usb://04f9 allein spräche den ersten Brother an, also womöglich den falschen.
    assert 'address = "usb://04f9"' not in outcome.notes[0]
    printer = load_config(paths.config).printers[0]
    assert (printer.model, printer.address) == ("QL-570", "usb://04f9:2028")


def test_a_serial_number_in_the_address_must_match_exactly(paths, tmp_path):
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028/ABC", model="QL-800"))
    other = tmp_path / "sys-xyz"
    usb_device(other, "1-1", "04f9", "2028", "07", serial="XYZ")
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=other))
    assert outcome.notes == [
        pairing.ADDRESS_MISMATCH_HINT.format(
            model="QL-570",
            product="2028",
            config=paths.config,
            address="usb://04f9:2028/ABC",
            suggested="usb://04f9",
        )
    ]
    assert load_config(paths.config).printers[0].model == "QL-800"
    same = tmp_path / "sys-abc"
    usb_device(same, "1-1", "04f9", "2028", "07", serial="ABC")
    assert run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=same)).notes == []
    printer = load_config(paths.config).printers[0]
    assert (printer.model, printer.address) == ("QL-570", "usb://04f9:2028/ABC")


def test_a_fixed_address_and_an_unknown_brother_get_the_hint_without_a_model(paths, tmp_path):
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))
    usb = tmp_path / "sys-neu"
    usb_device(usb, "1-1", "04f9", "20ff", "07")
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb))
    assert outcome.notes == [
        pairing.ADDRESS_MISMATCH_UNKNOWN_HINT.format(
            product="20ff", config=paths.config, address="usb://04f9:2028", suggested="usb://04f9"
        )
    ]
    assert "bei model das richtige Modell" in outcome.notes[0] and outcome.model is None
    printer = load_config(paths.config).printers[0]
    assert (printer.model, printer.address) == ("QL-570", "usb://04f9:2028")


def test_a_fixed_address_and_editor_lite_give_only_the_editor_lite_hint(paths, tmp_path):
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))
    # Den Rat zur Adresse gibt erst ein neues Koppeln, wenn er nicht mehr im Editor-Lite-Modus steckt.
    again = f"{pairing.EDITOR_LITE_HINT} {pairing.EDITOR_LITE_AGAIN_HINT.format(config=paths.config)}"
    for product in ("209b", "20ee"):  # QL-800, und eine unbekannte Nummer, beide im Editor-Lite-Modus
        usb = tmp_path / f"sys-lite-{product}"
        usb_device(usb, "1-1", "04f9", product, "08")
        assert run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb)).notes == [again]
        printer = load_config(paths.config).printers[0]
        assert (printer.model, printer.address) == ("QL-570", "usb://04f9:2028")


def test_a_fixed_address_without_a_printer_names_the_configured_model(paths, tmp_path):
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=tmp_path / "leer"))
    assert (outcome.printer_found, outcome.notes) == (False, [pairing.NO_PRINTER_HINT.format(model="QL-570")])
    printer = load_config(paths.config).printers[0]
    assert (printer.model, printer.address) == ("QL-570", "usb://04f9:2028")


def test_a_new_configuration_with_a_fixed_address_of_another_printer(tmp_path):
    usb = tmp_path / "sys-ql600"
    usb_device(usb, "1-1", "04f9", "20c0", "07")
    for name, model in (("vorgabe", None), ("von-hand", "QL-700")):
        paths = fresh_paths(tmp_path, name, usb)
        outcome = run_pair(FakeStowly(), paths, address="usb://04f9:2028", model=model)
        assert outcome.notes == [
            pairing.ADDRESS_MISMATCH_HINT.format(
                model="QL-600",
                product="20c0",
                config=paths.config,
                address="usb://04f9:2028",
                suggested="usb://04f9",
            )
        ]
        printer = load_config(paths.config).printers[0]
        assert (printer.model, printer.address) == (model or pairing.DEFAULT_MODEL, "usb://04f9:2028")


def test_a_new_configuration_with_a_printer_in_the_network_ignores_the_usb(paths, tmp_path):
    # Am USB hängt ein QL-570 (aus ``paths``); eingetragen wird ein Drucker im Netz.
    unknown = tmp_path / "sys-neu"
    usb_device(unknown, "1-1", "04f9", "20ff", "07")
    for name, model in (("vorgabe", None), ("von-hand", "QL-820NWB")):
        fresh = fresh_paths(tmp_path, name, paths.sysfs)
        stowly = FakeStowly()
        outcome = run_pair(stowly, fresh, address="tcp://192.168.1.60:9100", model=model)
        # Stowly hört wie bisher, was am USB hängt; der Drucker im Netz bekommt davon nichts, und der Hinweis
        # sagt, wie der am USB in die Konfiguration käme.
        assert (outcome.printer_found, outcome.model) == (True, "QL-570")
        assert outcome.notes == [
            pairing.NO_USB_ENTRY_HINT.format(
                model="QL-570", product="2028", config=fresh.config, suggested="usb://04f9", name="usb"
            )
        ]
        assert stowly.requests[-1][1]["model"] == "QL-570"
        printer = load_config(fresh.config).printers[0]
        assert (printer.model, printer.address) == (model or pairing.DEFAULT_MODEL, "tcp://192.168.1.60:9100")
        # Ein unbekannter Brother am USB: dieselbe Auskunft, ohne Modell.
        strange = run_pair(FakeStowly(), dataclasses.replace(fresh, sysfs=unknown), model=model)
        assert strange.notes == [
            pairing.NO_USB_ENTRY_UNKNOWN_HINT.format(
                product="20ff", config=fresh.config, suggested="usb://04f9", name="usb"
            )
        ]
        assert load_config(fresh.config).printers[0].model == (model or pairing.DEFAULT_MODEL)


def test_model_by_hand_without_a_brother_at_the_usb_in_the_configuration_gets_a_hint(paths, tmp_path):
    # Nur ein Brother im Netz und ein Bild-Drucker, am USB keiner: --model ändert nichts, und das steht da.
    _keller, bild, netz = full_config(tmp_path).printers
    write_config(paths, tmp_path, netz, bild)
    empty = dataclasses.replace(paths, sysfs=tmp_path / "leer")
    outcome = run_pair(FakeStowly(), empty, model="QL-810W")
    assert outcome.notes == [pairing.MODEL_UNUSED_HINT.format(model="QL-810W", config=paths.config)]
    assert models_and_addresses(paths) == [("QL-820NWB", "tcp://192.168.1.60:9100"), (None, None)]
    # Ohne --model kein Hinweis; hängt ein Brother am USB, sagt der Hinweis dazu, wie er hineinkommt.
    assert run_pair(FakeStowly(), empty).notes == []
    assert run_pair(FakeStowly(), paths, model="QL-810W").notes == [
        pairing.NO_USB_ENTRY_HINT.format(
            model="QL-570", product="2028", config=paths.config, suggested="usb://04f9", name="usb"
        )
    ]
    # Eine neue Konfiguration im Netz übernimmt --model: kein Hinweis.
    fresh = fresh_paths(tmp_path, "netz", tmp_path / "leer")
    assert run_pair(FakeStowly(), fresh, address="tcp://192.168.1.60:9100", model="QL-820NWB").notes == []
    assert models_and_addresses(fresh) == [("QL-820NWB", "tcp://192.168.1.60:9100")]


def test_editor_lite_with_advice_to_come_asks_to_pair_again(paths, tmp_path):
    usb = tmp_path / "sys-lite"
    usb_device(usb, "1-1", "04f9", "209b", "08")
    lite = dataclasses.replace(paths, sysfs=usb)
    again = f"{pairing.EDITOR_LITE_HINT} {pairing.EDITOR_LITE_AGAIN_HINT.format(config=paths.config)}"
    _keller, _bild, netz = full_config(tmp_path).printers
    # Kein Brother der Konfiguration am USB, oder eine Adresse, die ihn nicht anspricht: Den Rat dazu gibt erst
    # ein neues Koppeln, wenn er nicht mehr im Editor-Lite-Modus steckt.
    for printers in ((netz,), (usb_brother("usb://04f9:2028"),)):
        write_config(paths, tmp_path, *printers)
        assert run_pair(FakeStowly(), lite).notes == [again]
    fresh = fresh_paths(tmp_path, "neu-im-netz", usb)
    assert run_pair(FakeStowly(), fresh, address="tcp://192.168.1.60:9100").notes == [
        f"{pairing.EDITOR_LITE_HINT} {pairing.EDITOR_LITE_AGAIN_HINT.format(config=fresh.config)}"
    ]
    # Spricht ihn die Adresse an und nennt seine Nummer ein Modell, oder spricht ihn ein anderer Eintrag an, käme
    # ohnehin kein Rat.
    for printers in ((usb_brother("usb://04f9"),), (usb_brother("usb://04f9:2028"), buero())):
        write_config(paths, tmp_path, *printers)
        assert run_pair(FakeStowly(), lite).notes == [pairing.EDITOR_LITE_HINT]
    # Spricht die Adresse daneben zwei an, die der Treiber sieht (beide anderer Einträge), kommt der Rat dazu
    # ebenfalls erst danach.
    many = tmp_path / "sys-lite-und-zwei"
    usb_device(many, "1-1", "04f9", "209b", "07")
    usb_device(many, "1-2", "04f9", "2028", "07")
    usb_device(many, "1-3", "04f9", "20ee", "08")
    lager = PrinterConfig(name="lager", driver="brother_ql", model="QL-570", address="usb://04f9:2028")
    write_config(paths, tmp_path, usb_brother("usb://04f9"), buero(), lager)
    assert run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=many)).notes == [again]


def test_the_hint_to_add_the_brother_names_a_free_name_and_counts_a_broken_address_as_none(paths, tmp_path):
    assert pairing.free_printer_name([]) == "usb"
    assert pairing.free_printer_name(["keller", "usb"]) == "usb-2"
    assert pairing.free_printer_name(["USB", "usb-2", "bild"]) == "usb-3"
    hint = functools.partial(
        pairing.NO_USB_ENTRY_HINT.format,
        model="QL-570",
        product="2028",
        config=paths.config,
        suggested="usb://04f9",
    )
    # Ein Drucker im Netz heißt schon usb: Der Rat nennt usb-2.
    _keller, bild, netz = full_config(tmp_path).printers
    write_config(paths, tmp_path, dataclasses.replace(netz, name="usb"), bild)
    assert run_pair(FakeStowly(), paths).notes == [hint(name="usb-2")]
    # Eine kaputte Adresse am USB (eine Ziffer zu wenig) zählt wie keine; der Eintrag bleibt, wie er ist.
    write_config(paths, tmp_path, usb_brother("usb://04f9:20c"))
    outcome = run_pair(FakeStowly(), paths, model="QL-700")
    assert outcome.notes == [hint(name="usb")]
    assert "kein Brother-Drucker eine gültige Adresse am USB" in outcome.notes[0]
    assert models_and_addresses(paths) == [("QL-570", "usb://04f9:20c")]


@pytest.mark.parametrize("address", ["USB://04F9:20C0", "usb://0x04f9:0x20c0"])
def test_other_spellings_of_the_address_find_the_printer_when_pairing(paths, tmp_path, address):
    write_config(paths, tmp_path, usb_brother(address))
    usb = tmp_path / "sys-ql600"
    usb_device(usb, "1-1", "04f9", "20c0", "07")
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb))
    assert (outcome.model, outcome.notes) == ("QL-600", [])
    printer = load_config(paths.config).printers[0]
    assert (printer.model, printer.address) == ("QL-600", address)


def test_a_swapped_printer_is_recognised_when_pairing_again(paths, tmp_path):
    assert run_pair(FakeStowly(), paths).model == "QL-570"
    usb = tmp_path / "sys-ql600"
    usb_device(usb, "1-1", "04f9", "20c0", "07")  # QL-600 statt QL-570 am USB
    stowly = FakeStowly()
    again = run_pair(stowly, dataclasses.replace(paths, sysfs=usb))
    assert (again.model, again.notes, stowly.requests[-1][1]["model"]) == ("QL-600", [], "QL-600")
    assert load_config(paths.config).printers[0].model == "QL-600"


def test_an_unknown_brother_keeps_the_model_and_the_hint_says_how_to_change_it(paths, tmp_path):
    run_pair(FakeStowly(), paths)
    usb = tmp_path / "sys-neu"
    usb_device(usb, "1-1", "04f9", "20ff", "07")
    again = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb))
    assert again.model is None
    assert again.notes == [
        pairing.UNKNOWN_MODEL_HINT.format(product="20ff", model="QL-570", config=paths.config)
    ]
    assert "QL-570" in again.notes[0] and str(paths.config) in again.notes[0]
    assert load_config(paths.config).printers[0].model == "QL-570"
    # Erkannt ist nichts: Mit --model gilt das Modell von Hand, und der Hinweis nennt genau das.
    by_hand = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=usb), model="QL-700")
    assert by_hand.notes == [
        pairing.UNKNOWN_MODEL_HINT.format(product="20ff", model="QL-700", config=paths.config)
    ]
    assert load_config(paths.config).printers[0].model == "QL-700"


def test_the_hints_name_the_model_of_the_first_brother_printer_at_the_usb():
    image = PrinterConfig(name="bild", driver="image")
    usb = PrinterConfig(name="keller", driver="brother_ql", model="QL-570", address="USB://04f9:2028")
    network = PrinterConfig(
        name="netz", driver="brother_ql", model="QL-820NWB", address="tcp://192.168.1.60:9100"
    )
    path = Path("stowly-print.toml")
    assert pairing.usb_brother_model(SimpleNamespace(printers=[image])) is None
    assert pairing.usb_brother_model(SimpleNamespace(printers=[image, usb, network])) == "QL-570"
    # Das Koppeln erkennt nur Drucker am USB: Ein Brother im Netz davor zählt nicht.
    assert pairing.usb_brother_model(SimpleNamespace(printers=[network, usb])) == "QL-570"
    assert pairing.usb_brother_index([network, image, usb]) == 2
    assert pairing.usb_brother_index([network, image]) is None
    # Nur eine lesbare USB-Adresse zählt, und nur beim Brother-Treiber.
    without_address = PrinterConfig(name="k", driver="brother_ql", model="QL-570")
    unreadable = dataclasses.replace(usb, address="usb://ignoriert")
    image_at_usb = dataclasses.replace(image, address="usb://04f9")
    assert pairing.usb_brother_model(SimpleNamespace(printers=[without_address])) is None
    assert pairing.usb_brother_index([without_address, unreadable, image_at_usb, usb]) == 3
    assert pairing.unknown_model_hint("20ff", SimpleNamespace(printers=[image, usb]), path) == (
        pairing.UNKNOWN_MODEL_HINT.format(product="20ff", model="QL-570", config=path)
    )
    # Steht beim Brother am USB kein Modell (von Hand geschrieben), bleibt nur der erste Satz.
    without_model = dataclasses.replace(usb, model=None)
    assert pairing.unknown_model_hint("20ff", SimpleNamespace(printers=[network, without_model]), path) == (
        "Ein Brother mit unbekannter Produktnummer 20ff hängt am USB."
    )


def test_each_hint_word_for_word(paths, tmp_path):
    # Wörtlich statt über die Vorlage: So fällt auch ein weggefallener Platzhalter auf.
    config = str(paths.config)

    def notes(sysfs: Path) -> list[str]:
        return run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=sysfs)).notes

    unknown = tmp_path / "sys-20ff"
    usb_device(unknown, "1-1", "04f9", "20ff", "07")
    ql600 = tmp_path / "sys-20c0"
    usb_device(ql600, "1-1", "04f9", "20c0", "07")
    run_pair(FakeStowly(), paths)  # keller an usb://04f9 mit dem QL-570 aus ``paths``
    assert notes(unknown) == [
        "Ein Brother mit unbekannter Produktnummer 20ff hängt am USB; der Druckdienst nimmt ihn als QL-570. "
        f"Ist es ein anderes Modell: in {config} bei model das richtige eintragen, dann sudo systemctl "
        "restart stowly-print."
    ]
    assert notes(tmp_path / "leer") == [
        "Ohne Drucker am USB gilt das eingetragene Modell QL-570. Ist der Drucker ein anderes Modell, ihn "
        "einschalten und den Pi neu koppeln, auch wenn er erst später kommt."
    ]
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))
    assert notes(ql600) == [
        f"Am USB hängt ein Brother QL-600 (Produktnummer 20c0), doch in {config} steht "
        'address = "usb://04f9:2028": So findet der Druckdienst ihn nicht. Soll Stowly über ihn drucken: dort '
        'address = "usb://04f9" und model = "QL-600" eintragen, dann sudo systemctl restart stowly-print.'
    ]
    assert notes(unknown) == [
        f"Am USB hängt ein Brother mit unbekannter Produktnummer 20ff, doch in {config} steht "
        'address = "usb://04f9:2028": So findet der Druckdienst ihn nicht. Soll Stowly über ihn drucken: dort '
        'address = "usb://04f9" und bei model das richtige Modell eintragen, dann sudo systemctl restart '
        "stowly-print."
    ]
    _keller, _bild, netz = full_config(tmp_path).printers
    write_config(paths, tmp_path, netz)
    assert notes(paths.sysfs) == [
        f"Am USB hängt ein Brother QL-570 (Produktnummer 2028), doch in {config} hat kein Brother-Drucker eine "
        "gültige Adresse am USB; der Druckdienst nutzt ihn nicht. Soll Stowly über ihn drucken: dort einen Drucker "
        '([[printers]]) mit name = "usb", driver = "brother_ql", model = "QL-570" und address = "usb://04f9" '
        "eintragen (als ersten, wenn er der Standarddrucker sein soll), dann sudo systemctl restart stowly-print."
    ]
    # Die Fassung für eine unbekannte Nummer, neben einem zweiten Brother: Der Rat nennt die Produktnummer.
    usb_device(unknown, "1-2", "04f9", "209b", "07")
    assert notes(unknown) == [
        f"Am USB hängt ein Brother mit unbekannter Produktnummer 20ff, doch in {config} hat kein Brother-Drucker "
        "eine gültige Adresse am USB; der Druckdienst nutzt ihn nicht. Soll Stowly über ihn drucken: dort einen "
        'Drucker ([[printers]]) mit name = "usb", driver = "brother_ql", address = "usb://04f9:20ff" und dem '
        "richtigen Modell bei model eintragen (als ersten, wenn er der Standarddrucker sein soll), dann sudo "
        "systemctl restart stowly-print."
    ]
    # --model ohne Brother am USB in der Konfiguration und ohne einen am USB.
    outcome = run_pair(FakeStowly(), dataclasses.replace(paths, sysfs=tmp_path / "leer"), model="QL-810W")
    assert outcome.notes == [
        f"--model QL-810W gilt nur für einen Brother-Drucker mit gültiger Adresse am USB; in {config} hat "
        "keiner eine."
    ]
    # Eine Adresse, die zwei Brother am USB anspricht (dieselbe unbekannte Nummer 20ff und der QL-800 von oben).
    write_config(paths, tmp_path, usb_brother("usb://04f9"))
    assert notes(unknown) == [
        f'In {config} steht address = "usb://04f9"; das spricht mehrere Brother am USB an, und welchen der '
        "Druckdienst nimmt, hängt von der Reihenfolge am USB ab. Dort die Adresse des gewünschten eintragen "
        "(Produktnummer 20ff: usb://04f9:20ff, QL-800: usb://04f9:209b) und bei model sein Modell, dann sudo "
        "systemctl restart stowly-print."
    ]
    # Im Editor-Lite-Modus, mit einer Adresse, die ihn nicht anspricht.
    lite = tmp_path / "sys-lite"
    usb_device(lite, "1-1", "04f9", "209b", "08")
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))
    assert notes(lite) == [
        'Der Drucker steckt im Editor-Lite-Modus (grüne Lampe „Editor Lite"). Bitte die Taste halten, bis die '
        "Lampe aus ist; erst dann druckt er. Danach den Pi noch einmal koppeln; erst dann prüft das Koppeln "
        f"Modell und Adresse in {config}."
    ]


def test_openssl_makes_a_p256_key_and_a_request(tmp_path):
    if not __import__("shutil").which("openssl"):
        pytest.skip("kein openssl")
    key_pem, csr_pem = pairing.make_key_and_csr(tmp_path, "stowly-drucker")
    key = serialization.load_pem_private_key(key_pem, password=None)
    request = x509.load_pem_x509_csr(csr_pem.encode("ascii"))
    assert isinstance(key, ec.EllipticCurvePrivateKey) and isinstance(key.curve, ec.SECP256R1)
    assert request.is_signature_valid
    assert request.public_key().public_numbers() == key.public_key().public_numbers()
    assert request.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value == "stowly-drucker"


def test_a_failing_openssl_ends_with_its_message(tmp_path):
    def run(arguments: list[str], **_options: Any) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(arguments, 1, stdout="", stderr="Zeile 1\nkaputt\n")

    with pytest.raises(pairing.PairingError, match="kaputt"):
        pairing.make_key_and_csr(tmp_path, "pi", run=run)


# --- Selbsttest ----------------------------------------------------------------------------------


class Service(http.server.BaseHTTPRequestHandler):
    """Der Druckdienst im Kleinen: /v1/health mit Nachweis, /v1/jobs/<id> druckt sofort."""

    token = ""
    ready = True
    jobs: list[dict[str, Any]] = []
    # Seit 0.8.0: die eingelegte Rolle (None: meldet keine) und eine andere Antwort auf den Auftrag.
    loaded: dict[str, Any] | None = None
    job_answer: tuple[int, dict[str, Any]] | None = None

    def log_message(self, *_args: Any) -> None:
        pass

    def answer(self, body: dict[str, Any], status: int = 200) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 - Name aus http.server
        query = parse_qs(urlsplit(self.path).query)
        nonce = query.get("nonce", [None])[0]
        proof = None
        if nonce is not None:
            proof = hmac.new(self.token.encode(), nonce.encode(), hashlib.sha256).hexdigest()
        self.answer(
            {
                "app": "stowly-print",
                "version": "0.0.0",
                "proof": proof,
                "printers": [
                    {
                        "name": "keller",
                        "status": {"ready": self.ready, "errors": [] if self.ready else ["no_media"]},
                        **({"loaded": self.loaded} if self.loaded is not None else {}),
                    }
                ],
            }
        )

    def do_POST(self) -> None:  # noqa: N802 - Name aus http.server
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.headers["Authorization"] == f"Bearer {self.token}"
        type(self).jobs.append({"path": self.path, **body})
        if self.job_answer is not None:
            self.answer(self.job_answer[1], self.job_answer[0])
            return
        self.answer({"id": "x", "state": "printed"})


def serve(server: http.server.HTTPServer) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


# Die Adressen der App für den Pi im Selbsttest, wie sie Stowly beim Koppeln nennt.
SELFTEST_URLS = ["https://192.168.1.20:8443", "https://stowly-drucker.local:8443", "http://192.168.1.20:8080"]


@pytest.fixture
def services(tmp_path: Path) -> Iterator[tuple[pairing.Paths, FakeStowly, type[Service]]]:
    """HTTP und HTTPS des Pi auf freien Ports, mit Zertifikat von der Test-CA und passender Konfiguration."""
    stowly = FakeStowly()
    tls = tmp_path / "tls"
    tls.mkdir()
    key = ec.generate_private_key(ec.SECP256R1())
    certificate = stowly.issue(key.public_key(), ["192.168.1.20", "10.71.83.1"], ["stowly-drucker.local"])
    (tls / "pi.crt").write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    (tls / "pi.key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    (tls / "ca.crt").write_text(stowly.ca_pem)

    handler = type("Handler", (Service,), {"token": "selbsttest-token-0123456789", "ready": True, "jobs": []})
    plain = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    secure = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(tls / "pi.crt"), str(tls / "pi.key"))
    secure.socket = context.wrap_socket(secure.socket, server_side=True)
    serve(plain), serve(secure)
    config = ServiceConfig(
        token=handler.token,
        origins=(),
        http=Listener(host="127.0.0.1", port=plain.server_address[1]),
        https=Listener(
            host="127.0.0.1", port=secure.server_address[1], certificate=tls / "pi.crt", key=tls / "pi.key"
        ),
        printers=(
            PrinterConfig(
                name="keller", driver="brother_ql", model="QL-570", address="usb://04f9", media="62"
            ),
        ),
    )
    paths = pairing.Paths(
        config=tmp_path / "stowly-print.toml",
        tls=tls,
        state=tmp_path / "pairing.json",
        own=tmp_path / "eigen",
    )
    paths.config.write_text(dump_config(config), encoding="utf-8")
    # Wie nach dem Koppeln mit 0.8.0: Das Zertifikat ist das von Stowly, und die Adressen der App stehen fest.
    state = {
        "server": SERVER,
        "printer_id": "5b3c0d2e-6f1a-4b7c-9d8e-0f1a2b3c4d5e",
        "not_after": "2029-02-19T10:00:00.000Z",
        "paired_at": "2026-12-13T10:00:00Z",
        "certificate_sha256": sha256_of(tls / "pi.crt"),
        "urls": SELFTEST_URLS,
    }
    paths.state.write_text(json.dumps(state), encoding="utf-8")
    try:
        yield paths, stowly, handler
    finally:
        plain.shutdown()
        secure.shutdown()
        plain.server_close()
        secure.server_close()


def by_name(checks: list[pairing.Check]) -> dict[str, pairing.Check]:
    return {check.name: check for check in checks}


def test_the_selftest_checks_http_https_and_prints_a_label(services):
    paths, _stowly, handler = services
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, hostname="stowly-drucker"))
    assert all(check.ok and not check.note for check in checks.values()), checks
    assert set(checks) == {"HTTP", "HTTPS", "Rolle", "Testetikett"}
    assert checks["HTTPS"].message.startswith(
        f"Zertifikat von Stowly gilt (geprüft gegen {paths.tls / 'ca.crt'})"
    )
    assert "printed" in checks["Testetikett"].message
    (job,) = handler.jobs
    assert job["path"].startswith("/v1/jobs/selbsttest-") and job["path"].endswith("?wait=25")
    assert job["template"]["name"] == "zone-62x29"
    assert job["data"]["subtitle"] == "stowly-drucker · Stowly"


# Erst OpenSSL 3 verlangt im strengen Modus den Authority Key Identifier; vorher gibt es hier nichts zu prüfen.
@pytest.mark.skipif(ssl.OPENSSL_VERSION_INFO < (3,), reason="Erst OpenSSL 3 prüft so streng.")
def test_the_selftest_trusts_the_certificate_of_stowly_with_the_flags_of_python_3_13(services, monkeypatch):
    """Python 3.13 (Raspberry Pi OS Trixie) setzt in ``create_default_context`` VERIFY_X509_STRICT und
    VERIFY_X509_PARTIAL_CHAIN. Streng geprüft scheitert ein Zertifikat ohne Authority Key Identifier, wie es
    ``FakeStowly`` ausstellt. Hier gelten dieselben Flags auch unter 3.12: Der Selbsttest schaltet STRICT ab."""
    paths, _stowly, _handler = services
    original = ssl.create_default_context

    def like_python_3_13(*args: Any, **kwargs: Any) -> ssl.SSLContext:
        context = original(*args, **kwargs)
        context.verify_flags |= ssl.VERIFY_X509_STRICT | ssl.VERIFY_X509_PARTIAL_CHAIN
        return context

    monkeypatch.setattr(ssl, "create_default_context", like_python_3_13)
    # Mit diesen Flags allein lehnte die Prüfung das Zertifikat ab.
    https = load_config(paths.config).https
    assert https is not None
    strict = ssl.create_default_context(cafile=str(paths.tls / "ca.crt"))
    with pytest.raises(ssl.SSLCertVerificationError):
        pairing._get("127.0.0.1", https.port, "/v1/health", context=strict, server_name=pairing.AP_ADDRESS)
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert checks["HTTPS"].ok, checks["HTTPS"].message
    assert checks["HTTPS"].message.startswith(
        f"Zertifikat von Stowly gilt (geprüft gegen {paths.tls / 'ca.crt'})"
    )


def test_without_a_ready_printer_or_with_no_test_print_nothing_is_printed(services):
    paths, _stowly, handler = services
    handler.ready = False
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, hostname="pi"))
    assert checks["Testetikett"].ok and "no_media" in checks["Testetikett"].message
    handler.ready = True
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert checks["Testetikett"].ok and "übersprungen" in checks["Testetikett"].message
    assert handler.jobs == []


def test_https_with_another_ca_fails_the_selftest(services):
    paths, _stowly, _handler = services
    (paths.tls / "ca.crt").write_text(FakeStowly().ca_pem)
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert checks["HTTP"].ok and not checks["HTTPS"].ok


def test_a_service_with_another_token_fails_the_selftest(services):
    paths, _stowly, handler = services
    handler.token = "ein-anderes-token-0123456789"
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False, tries=1))
    assert not checks["HTTP"].ok and "Token" in checks["HTTP"].message


def test_without_a_configuration_the_selftest_says_so(tmp_path):
    (check,) = pairing.selftest(tmp_path / "fehlt.toml", tls=tmp_path)
    assert not check.ok and check.name == "Konfiguration"


# --- Kommandozeile -------------------------------------------------------------------------------


def test_pair_on_the_command_line_shows_no_token(paths, monkeypatch, capsys):
    stowly = FakeStowly()
    original = pairing.pair

    def pair(*args: Any, **kwargs: Any) -> pairing.Outcome:
        return original(
            *args,
            **kwargs,
            post=stowly,
            hostname="stowly-drucker",
            addresses=["192.168.1.20"],
            make_csr=key_and_csr,
        )

    monkeypatch.setattr(pairing, "pair", pair)
    arguments = ["pair", "--server", SERVER, "--code", CODE, "--config", str(paths.config)]
    arguments += ["--tls-dir", str(paths.tls), "--state", str(paths.state), "--origin", "https://stowly.home"]
    # sysfs aus der Vorgabe gibt es hier nicht: kein Drucker erkannt.
    assert main(arguments) == 0
    output = capsys.readouterr().out
    assert "Gekoppelt mit http://192.168.1.10:8010" in output and "https://stowly.home" in output
    assert load_config(paths.config).token not in output

    stowly.answer = reply(409, error("Der Kopplungscode ist abgelaufen."))
    assert main(arguments) == 1
    assert "abgelaufen" in capsys.readouterr().err


def test_the_console_names_only_the_model_recognised_at_the_usb(paths, tmp_path, monkeypatch, capsys):
    stowly = FakeStowly()
    sysfs = [tmp_path / "sys-ql600"]
    usb_device(sysfs[0], "1-1", "04f9", "20c0", "07")
    original = pairing.pair

    def pair(*args: Any, **kwargs: Any) -> pairing.Outcome:
        kwargs["paths"] = dataclasses.replace(kwargs["paths"], sysfs=sysfs[0])
        return original(
            *args,
            **kwargs,
            post=stowly,
            hostname="stowly-drucker",
            addresses=["192.168.1.20"],
            make_csr=key_and_csr,
        )

    monkeypatch.setattr(pairing, "pair", pair)
    arguments = ["pair", "--server", SERVER, "--code", CODE, "--config", str(paths.config)]
    arguments += ["--tls-dir", str(paths.tls), "--state", str(paths.state), "--model", "QL-700"]
    # Die Adresse nennt den alten QL-570; erkannt ist der QL-600, und der Hinweis kommt am Ende.
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))
    assert main(arguments) == 0
    output = capsys.readouterr().out
    assert "    Am USB erkannt: Brother QL-600.\n" in output
    assert "    Hinweis: Am USB hängt ein Brother QL-600 (Produktnummer 20c0)" in output
    # Eine unbekannte Nummer: --model gilt, erscheint aber nicht als erkannt.
    sysfs[0] = tmp_path / "sys-20ff"
    usb_device(sysfs[0], "1-1", "04f9", "20ff", "07")
    write_config(paths, tmp_path, usb_brother("usb://04f9"))
    assert main(arguments) == 0
    output = capsys.readouterr().out
    assert "Am USB erkannt: Brother QL-700" not in output
    assert "Am USB erkannt" not in output and "noch kein Brother-Drucker" not in output
    assert (
        "    Hinweis: Ein Brother mit unbekannter Produktnummer 20ff hängt am USB; der Druckdienst nimmt "
        "ihn als QL-700." in output
    )


def test_the_console_says_when_no_brother_hangs_at_the_usb(paths, tmp_path, monkeypatch, capsys):
    stowly = FakeStowly()
    original = pairing.pair

    def pair(*args: Any, **kwargs: Any) -> pairing.Outcome:
        # Ausdrücklich ein leerer Ordner statt der Vorgabe /sys/bus/usb/devices, die auf einem Rechner mit
        # Brother am USB einen fände.
        kwargs["paths"] = dataclasses.replace(kwargs["paths"], sysfs=tmp_path / "leer")
        return original(
            *args,
            **kwargs,
            post=stowly,
            hostname="stowly-drucker",
            addresses=["192.168.1.20"],
            make_csr=key_and_csr,
        )

    monkeypatch.setattr(pairing, "pair", pair)
    arguments = ["pair", "--server", SERVER, "--code", CODE, "--config", str(paths.config)]
    arguments += ["--tls-dir", str(paths.tls), "--state", str(paths.state), "--model", "QL-700"]
    assert main(arguments) == 0
    output = capsys.readouterr().out
    assert "    Am USB hängt noch kein Brother-Drucker; er kann auch später kommen.\n" in output
    # --model gilt dann, erscheint aber nicht als erkannt.
    assert "Am USB erkannt" not in output
    assert load_config(paths.config).printers[0].model == "QL-700"


def test_pair_start_on_the_command_line(paths, monkeypatch, capsys):
    stowly = FakeStowly()
    monkeypatch.setattr(pairing, "http_post", stowly)
    monkeypatch.setattr(pairing.socket, "gethostname", lambda: "stowly-drucker")
    original = pairing.announce
    seen: list[pairing.Paths] = []

    def announce(server: str, code: str, **options: Any) -> str:
        seen.append(options["paths"])
        return original(server, code, post=stowly, read_only=lambda: False, **options)

    monkeypatch.setattr(pairing, "announce", announce)
    arguments = ["pair", "--start", "--server", SERVER, "--code", "abcd-efgh", "--config", str(paths.config)]
    arguments += ["--tls-dir", str(paths.tls), "--state", str(paths.state)]
    assert main(arguments) == 0
    assert "stowly-drucker" in capsys.readouterr().out
    assert stowly.requests[0][0] == "/api/pi/pair/start"
    # Das Sicherheitsnetz sieht dieselben Orte wie das Koppeln danach.
    assert seen == [pairing.Paths(config=paths.config, tls=paths.tls, state=paths.state)]


def test_pairing_needs_neither_pillow_nor_the_brother_driver():
    """``pair --start`` läuft auf einem frischen Pi mit dem python3 des Systems, bevor ein Paket da ist
    (pi/install.sh). Darum hier ohne site-packages (``-S``), das Paket aus seinem Ordner: Nur die
    Standardbibliothek ist da. ``pairing`` lädt ``drivers.base`` (für ``USB_ADDRESS`` und ``parse_address``),
    nie den Brother-Treiber."""
    script = (
        "import importlib.util, sys\n"
        "assert importlib.util.find_spec('PIL') is None  # wirklich ohne die installierten Pakete\n"
        "from stowly_print import __main__, pairing\n"
        "printer = pairing.UsbPrinter(product='20c0', model='QL-600', editor_lite=False)\n"
        "assert pairing.reaches('usb://04f9:20c0', printer)\n"
        "pairing.check_model_and_address('QL-600', 'tcp://192.168.1.60:9100')\n"
        "assert 'stowly_print.drivers.brother_ql' not in sys.modules\n"
        "print('ok')\n"
    )
    package_folder = Path(pairing.__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-S", "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=package_folder,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"


def test_selftest_on_the_command_line(services, capsys):
    paths, _stowly, _handler = services
    arguments = ["selftest", "--config", str(paths.config), "--tls-dir", str(paths.tls), "--no-test-print"]
    assert main(arguments) == 0
    assert "HTTPS: ok" in capsys.readouterr().out
    (paths.tls / "ca.crt").write_text(FakeStowly().ca_pem)
    assert main(arguments) == 1


def test_a_broken_configuration_file_is_still_a_configuration_error(tmp_path):
    path = tmp_path / "x.toml"
    path.write_text("token = 1\n")
    with pytest.raises(ConfigurationError):
        load_config(path)


def test_a_hostname_without_stowly_gets_a_hint_instead_of_a_local_name(paths):
    stowly = FakeStowly()
    outcome = pairing.pair(
        SERVER,
        CODE,
        paths=paths,
        post=stowly,
        hostname="raspberrypi",
        make_csr=key_and_csr,
        addresses=["192.168.1.20"],
    )
    assert outcome.urls == ["https://192.168.1.20:8443", "http://192.168.1.20:8080"]
    assert outcome.notes == [pairing.LOCAL_NAME_HINT.format(hostname="raspberrypi")]
    assert run_pair(FakeStowly(), paths).notes == []  # stowly-drucker bekommt seinen Namen


def test_the_hint_on_the_local_name_comes_before_the_one_on_the_address(paths, tmp_path):
    write_config(paths, tmp_path, usb_brother("usb://04f9:2028"))
    usb = tmp_path / "sys-ql600"
    usb_device(usb, "1-1", "04f9", "20c0", "07")
    outcome = pairing.pair(
        SERVER,
        CODE,
        paths=dataclasses.replace(paths, sysfs=usb),
        post=FakeStowly(),
        hostname="raspberrypi",
        make_csr=key_and_csr,
        addresses=["192.168.1.20"],
    )
    assert outcome.notes == [
        'Der Name „raspberrypi.local" steht nicht im Zertifikat; Stowly nimmt dafür nur Namen, die mit „stowly" '
        "beginnen. Die App erreicht den Pi über seine IP-Adresse. Wer den Namen will: sudo raspi-config → "
        "System Options → Hostname (etwa stowly-drucker), dann neu koppeln.",
        pairing.ADDRESS_MISMATCH_HINT.format(
            model="QL-600",
            product="20c0",
            config=paths.config,
            address="usb://04f9:2028",
            suggested="usb://04f9",
        ),
    ]


# --- Eigenes Zertifikat und Koppeln (seit 0.8.0) -------------------------------------------------


def own_https(folder: Path, *, port: int = 9443) -> Listener:
    return Listener(host="127.0.0.1", port=port, certificate=folder / "pi.crt", key=folder / "pi.key")


def rebuilt(previous: ServiceConfig, tls: Path, notes: list[str] | None = None) -> ServiceConfig:
    return pairing.build_config(
        previous=previous,
        raw=None,
        token="neu" * 6,
        origins=[],
        tls=tls,
        detected_model=None,
        model=None,
        address=None,
        notes=notes,
    )


def test_an_own_certificate_outside_tls_stays_and_host_and_port_are_set_anew(tmp_path):
    tls = tmp_path / "tls"
    notes: list[str] = []
    previous = dataclasses.replace(full_config(tmp_path), https=own_https(tmp_path / "eigen"))
    config = rebuilt(previous, tls, notes)
    assert config.https == Listener(
        host="0.0.0.0",
        port=8443,
        certificate=tmp_path / "eigen" / "pi.crt",
        key=tmp_path / "eigen" / "pi.key",
    )
    assert notes == []
    # Verglichen wird der Pfadtext: tls/../eigen liegt außerhalb, tls/anders.crt innerhalb.
    sideways = Listener("0.0.0.0", 8443, tls / ".." / "eigen" / "pi.crt", tls / ".." / "eigen" / "pi.key")
    assert rebuilt(dataclasses.replace(previous, https=sideways), tls).https == dataclasses.replace(
        sideways, host="0.0.0.0"
    )
    renamed = Listener("0.0.0.0", 8443, tls / "anders.crt", tls / "anders.key")
    config = rebuilt(dataclasses.replace(previous, https=renamed), tls, notes)
    assert config.https is not None and config.https.certificate == tls / "pi.crt" and notes == []


def test_with_only_one_file_outside_tls_both_go_to_tls_and_a_note_says_so(tmp_path):
    tls = tmp_path / "tls"
    half = Listener("0.0.0.0", 8443, tmp_path / "eigen" / "pi.crt", tls / "pi.key")
    notes: list[str] = []
    config = rebuilt(dataclasses.replace(full_config(tmp_path), https=half), tls, notes)
    assert config.https == Listener("0.0.0.0", 8443, tls / "pi.crt", tls / "pi.key")
    assert notes == [
        pairing.HALF_OWN_HINT.format(
            outside=tmp_path / "eigen" / "pi.crt", tls=tls, command=pairing.CERT_COMMAND
        )
    ]
    assert "--own ZERTIFIKAT SCHLÜSSEL" in notes[0]


def own_config(paths: pairing.Paths, tmp_path: Path, folder: Path, **issued: Any) -> tuple[Path, Path]:
    """Eine Konfiguration, deren [https] ein Zertifikat einer eigenen CA in ``folder`` nutzt."""
    crt, key = write_pair(folder, *HomeCa().issue(**issued))
    paths.config.parent.mkdir(parents=True, exist_ok=True)
    config = dataclasses.replace(full_config(tmp_path), https=Listener("0.0.0.0", 8443, crt, key))
    paths.config.write_text(dump_config(config), encoding="utf-8")
    return crt, key


def test_pairing_keeps_an_own_certificate_and_lays_the_one_of_stowly_into_tls(paths, tmp_path):
    crt, key = own_config(paths, tmp_path, paths.config.parent / "eigen")
    own = crt.read_bytes()
    outcome = run_pair(FakeStowly(), paths)
    https = load_config(paths.config).https
    assert https is not None and (https.certificate, https.key) == (crt, key)
    assert outcome.own_certificate == crt
    assert crt.read_bytes() == own
    # Das von Stowly liegt als Rückweg in tls/ und gilt nach Inhalt als das vom Koppeln.
    assert (paths.tls / "pi.crt").is_file()
    assert json.loads(paths.state.read_text())["certificate_sha256"] == sha256_of(paths.tls / "pi.crt")
    # Neu koppeln geht weiter; das eigene bleibt.
    assert run_pair(FakeStowly(), paths).own_certificate == crt


def test_a_foreign_certificate_in_tls_stops_pairing_before_the_code_is_used(paths, tmp_path):
    crt, key = own_config(
        paths, tmp_path, paths.tls, valid_until=datetime(2028, 1, 17, 22, 11, 46, tzinfo=UTC)
    )
    before = {path: path.read_bytes() for path in (crt, key, paths.config)}
    stowly = FakeStowly()
    with pytest.raises(pairing.PairingStopped) as caught:
        run_pair(stowly, paths)
    message = str(caught.value)
    assert stowly.requests == []
    # Nichts geschrieben: keine Sicherung, kein pairing.json, alles wie vorher.
    assert {path: path.read_bytes() for path in (crt, key, paths.config)} == before
    assert sorted(path.name for path in paths.tls.iterdir()) == ["pi.crt", "pi.key"]
    assert not paths.state.exists() and not paths.config.with_name("stowly-print.toml.bak").exists()
    assert 'Aussteller „Meine Heim-CA", gültig bis 2028-01-17' in message
    assert f"{pairing.CERT_COMMAND} --own {crt} {key}" in message
    assert f"{pairing.CERT_COMMAND} --stowly" in message
    assert "noch einmal ausführen" in message and "Code aus der App bleibt gültig" in message
    assert pairing.CERT_COMMAND == "sudo /opt/stowly-print/venv/bin/python -P -m stowly_print cert"


@pytest.mark.skipif(os.name != "posix", reason='Unter Windows beginnt mit „//" ein Pfad im Netz.')
def test_two_leading_slashes_point_into_tls_like_one(paths, tmp_path):
    """Linux liest „//etc/stowly-print/tls/pi.crt" wie „/etc/stowly-print/tls/pi.crt"; normpath und pathlib
    lassen genau zwei führende Schrägstriche aber stehen. Sicherheitsnetz, Pfadregel und die Ausgabe nach dem
    Koppeln gehen trotzdem von tls/ aus, wie bei einem Schrägstrich."""
    crt, key = own_config(paths, tmp_path, paths.tls)
    doubled = Path("/" + str(crt)), Path("/" + str(key))
    assert str(doubled[0]).startswith("//") and doubled[0] != crt

    def seen(certificate: Path, secret: Path) -> tuple[Any, ...]:
        """Was foreign_certificate, https_listener und _own_certificate aus diesem [https] machen."""
        https = Listener("0.0.0.0", 8443, certificate, secret)
        config = dataclasses.replace(full_config(tmp_path), https=https)
        paths.config.write_text(dump_config(config), encoding="utf-8")
        assert load_config(paths.config).https == https
        found = pairing.foreign_certificate(paths)
        notes: list[str] = []
        listener = pairing.https_listener(config, paths.tls, notes)
        facts = found.facts if found is not None else None
        return facts, listener, notes, pairing._own_certificate(config, paths.tls)

    in_tls = Listener("0.0.0.0", 8443, paths.tls / "pi.crt", paths.tls / "pi.key")
    expected = (pairing.read_facts(crt), in_tls, [], None)
    assert seen(crt, key) == expected
    assert seen(*doubled) == expected
    # pair hält an, bevor es den Code einlöst, und nennt die Dateien, wie [https] sie nennt.
    before = {path: path.read_bytes() for path in (crt, key, paths.config)}
    stowly = FakeStowly()
    with pytest.raises(pairing.PairingStopped) as caught:
        run_pair(stowly, paths)
    assert f"{pairing.CERT_COMMAND} --own {doubled[0]} {doubled[1]}" in str(caught.value)
    assert stowly.requests == []
    assert {path: path.read_bytes() for path in (crt, key, paths.config)} == before


def test_an_unreadable_file_in_tls_counts_as_foreign_too(paths, tmp_path):
    crt, _key = own_config(paths, tmp_path, paths.tls)
    crt.write_text("kein Zertifikat\n")
    with pytest.raises(pairing.PairingStopped, match="Aussteller unbekannt, Ablauf unbekannt"):
        run_pair(FakeStowly(), paths)


def test_only_the_certificate_of_the_last_pairing_is_replaced_without_asking(paths, tmp_path):
    stowly = FakeStowly()
    run_pair(stowly, paths)
    # Von Hand ersetzt, mit passendem Schlüssel: Die SHA-256 in pairing.json stimmt nicht mehr.
    write_pair(paths.tls, *HomeCa().issue())
    with pytest.raises(pairing.PairingStopped):
        run_pair(stowly, paths)
    # Eine Prüfung gegen ca.crt entscheidet nicht: auch mit der CA daneben bleibt es fremd.
    (paths.tls / "ca.crt").write_text(stowly.ca_pem)
    with pytest.raises(pairing.PairingStopped):
        run_pair(stowly, paths)


def test_a_pairing_json_of_0_7_recognises_the_certificate_of_stowly_by_its_expiry(paths, tmp_path):
    until = datetime(2029, 2, 19, 10, 0, tzinfo=UTC)
    crt, _key = own_config(paths, tmp_path, paths.tls, valid_until=until)
    old = {
        "server": SERVER,
        "printer_id": "5b3c0d2e-6f1a-4b7c-9d8e-0f1a2b3c4d5e",
        "not_after": "2029-02-20T10:00:00.000Z",
        "paired_at": "2026-02-20T10:00:00Z",
    }
    # Ein anderer Ablauf als in pairing.json: fremd.
    paths.state.write_text(json.dumps(old), encoding="utf-8")
    with pytest.raises(pairing.PairingStopped):
        run_pair(FakeStowly(), paths)
    # Derselbe: vom letzten Koppeln, und neu koppeln ersetzt es.
    paths.state.write_text(json.dumps({**old, "not_after": "2029-02-19T10:00:00.000Z"}), encoding="utf-8")
    replaced = crt.read_bytes()
    assert run_pair(FakeStowly(), paths).own_certificate is None
    assert (paths.tls / "pi.crt.bak").read_bytes() == replaced
    assert crt.read_bytes() != replaced


def test_without_pairing_json_an_existing_certificate_in_tls_is_foreign(paths, tmp_path):
    own_config(paths, tmp_path, paths.tls)
    assert not paths.state.exists()
    found = pairing.foreign_certificate(paths)
    assert found is not None and found.certificate == paths.tls / "pi.crt"
    assert found.facts is not None and found.facts.issuer == "Meine Heim-CA"
    # Ohne Datei, ohne [https] oder mit einer Konfiguration, die sich nicht lesen lässt: nichts zu schützen.
    (paths.tls / "pi.crt").unlink()
    assert pairing.foreign_certificate(paths) is None
    paths.config.write_text("kaputt = \n", encoding="utf-8")
    assert pairing.foreign_certificate(paths) is None


def test_announce_stops_for_a_foreign_certificate_or_goes_on_with_a_note_after_an_update(
    paths, tmp_path, capsys
):
    crt, key = own_config(paths, tmp_path, paths.tls)
    stowly = FakeStowly()
    announce = functools.partial(
        pairing.announce,
        SERVER,
        CODE,
        post=stowly,
        hostname="stowly-drucker",
        paths=paths,
        read_only=lambda: False,
    )
    with pytest.raises(pairing.PairingStopped) as caught:
        announce(knows_cert=lambda: True)
    assert f"--own {crt} {key}" in str(caught.value)
    assert stowly.requests == []
    # Das installierte Programm (0.7.x) kennt cert noch nicht: melden, und pair hält nach der Installation an.
    assert announce(knows_cert=lambda: False) == "stowly-drucker"
    assert [path for path, _ in stowly.requests] == ["/api/pi/pair/start"]
    assert pairing.UPGRADE_NOTE.format(certificate=crt) in capsys.readouterr().out


def test_only_an_installed_program_that_answers_cert_help_knows_cert(monkeypatch, tmp_path):
    calls: list[list[str]] = []
    environments: list[Any] = []

    def run(arguments: list[str], **options: Any) -> subprocess.CompletedProcess:
        calls.append(arguments)
        environments.append(options.get("env"))
        return subprocess.CompletedProcess(arguments, returncode, b"", b"")

    program = tmp_path / "python"
    monkeypatch.setattr(pairing, "PROGRAM", str(program))
    # Wie in pi/install.sh vor der Installation: PYTHONPATH zeigt auf den Druckdienst aus dem Paket.
    monkeypatch.setenv("PYTHONPATH", str(PRINT_DIR))
    returncode = 0
    assert not pairing.installed_knows_cert(run) and calls == []
    program.write_text("")
    assert pairing.installed_knows_cert(run)
    # Isoliert (-I): Das installierte Python übergeht PYTHONPATH und nimmt den Druckdienst aus seinem venv.
    assert calls == [[str(program), "-I", "-m", "stowly_print", "cert", "--help"]]
    assert all(env is None or "PYTHONPATH" not in env for env in environments)
    returncode = 2
    assert not pairing.installed_knows_cert(run)


# Die Befehle des Druckdienstes 0.7.1 (stowly_print/__main__.py in v0.7.1): noch ohne cert.
COMMANDS_0_7 = ("serve", "sample", "pair", "selftest")


def installed_program(folder: Path, commands: Sequence[str]) -> str:
    """Ein venv wie /opt/stowly-print/venv, darin ein Druckdienst, der nur ``commands`` kennt; liefert sein Python.

    Ohne pip und ohne Download: Das Paket ist eine Datei mit dem Parser, wie ihn ``python -m stowly_print`` hat.
    """
    venv.create(folder, with_pip=False)
    python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    found = subprocess.run(
        [str(python), "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    package = Path(found.stdout.strip()) / "stowly_print"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('__version__ = "0.7.1"\n', encoding="utf-8")
    (package / "__main__.py").write_text(
        "import argparse\n"
        "\n"
        "parser = argparse.ArgumentParser(prog='python -m stowly_print')\n"
        "commands = parser.add_subparsers(dest='command', required=True)\n"
        f"for name in {tuple(commands)!r}:\n"
        "    commands.add_parser(name)\n"
        "parser.parse_args()\n",
        encoding="utf-8",
    )
    return str(python)


def test_an_update_from_0_7_asks_the_installed_program_and_not_the_one_in_the_package(
    paths, tmp_path, monkeypatch, capsys
):
    """pi/install.sh startet ``pair --start`` mit PYTHONPATH auf print/ aus dem Paket. Mit ``-P`` allein lud auch das
    installierte Python den neuen Druckdienst von dort und kannte ``cert`` immer: Ein Pi mit 0.7.x und eigenem
    Zertifikat in tls/ hielt vor der Installation an und nannte Befehle, die sein Programm nicht kennt. Hier echt,
    mit einem venv, in dem ein Druckdienst wie 0.7.1 liegt."""
    monkeypatch.setenv("PYTHONPATH", str(PRINT_DIR))
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    monkeypatch.setattr(pairing, "PROGRAM", installed_program(tmp_path / "alt", COMMANDS_0_7))
    assert not pairing.installed_knows_cert()
    crt, _key = own_config(paths, tmp_path, paths.tls)
    stowly = FakeStowly()
    announce = functools.partial(
        pairing.announce,
        SERVER,
        CODE,
        post=stowly,
        hostname="stowly-drucker",
        paths=paths,
        read_only=lambda: False,
    )
    # Weiter mit dem Hinweis; pair hält nach der Installation an, dann mit dem neuen Programm.
    assert announce() == "stowly-drucker"
    assert [path for path, _ in stowly.requests] == ["/api/pi/pair/start"]
    assert pairing.UPGRADE_NOTE.format(certificate=crt) in capsys.readouterr().out
    # Kennt das installierte Programm cert (0.8.0), hält es vorher an: -I lässt das site-packages des venv.
    monkeypatch.setattr(pairing, "PROGRAM", installed_program(tmp_path / "neu", (*COMMANDS_0_7, "cert")))
    assert pairing.installed_knows_cert()
    with pytest.raises(pairing.PairingStopped):
        announce()
    assert len(stowly.requests) == 1


def fake_root(tmp_path: Path, root_fs: str, cmdline: str) -> Path:
    (tmp_path / "proc" / "1").mkdir(parents=True)
    (tmp_path / "proc" / "1" / "mounts").write_text(
        f"/dev/mmcblk0p2 /media/root-ro ext4 ro,relatime 0 0\n{root_fs} / {root_fs} rw,relatime 0 0\n"
    )
    (tmp_path / "proc" / "cmdline").write_text(cmdline + "\n")
    return tmp_path


@pytest.mark.parametrize(
    ("root_fs", "cmdline", "protected"),
    [
        ("overlay", "console=tty1 root=PARTUUID=1-02 rootfstype=ext4 overlayroot=tmpfs rootwait", True),
        ("overlay", "console=tty1 boot=overlay root=PARTUUID=1-02", True),
        ("overlay", "console=tty1 overlayroot=disabled root=PARTUUID=1-02", False),
        # Ein Overlay ohne Wunsch des Kernels: etwa in einem Container.
        ("overlay", "console=tty1 root=PARTUUID=1-02", False),
        ("ext4", "console=tty1 overlayroot=tmpfs", False),
    ],
)
def test_write_protection_needs_the_overlay_and_the_kernel_command_line(
    tmp_path, root_fs, cmdline, protected
):
    assert pairing.write_protection(fake_root(tmp_path, root_fs, cmdline)) is protected


def test_with_write_protection_pairing_changes_nothing_and_names_the_way(paths, tmp_path, monkeypatch):
    # Nach einer Installation liegt overlay.sh unter /opt.
    script = tmp_path / "opt" / "overlay.sh"
    script.parent.mkdir()
    script.write_text("")
    monkeypatch.setattr(pairing, "OVERLAY_SCRIPT", str(script))
    stowly = FakeStowly()
    with pytest.raises(pairing.PairingStopped) as caught:
        run_pair(stowly, paths, read_only=lambda: True)
    message = str(caught.value)
    assert stowly.requests == [] and not paths.config.parent.exists()
    assert message.startswith("Der Schreibschutz ist an: Was das Koppeln jetzt schriebe")
    lines = message.splitlines()[1:]
    assert lines == [
        f"  sudo bash {script} off",
        "  sudo reboot",
        f"  danach {pairing.PAIR_AGAIN}",
        f"  sudo bash {script} on",
        "  sudo reboot",
    ]
    with pytest.raises(pairing.PairingStopped, match="Schreibschutz"):
        pairing.announce(
            SERVER, CODE, post=stowly, hostname="stowly-drucker", paths=paths, read_only=lambda: True
        )
    assert stowly.requests == []


def test_without_an_installed_overlay_sh_the_way_off_goes_through_raspi_config(paths, tmp_path, monkeypatch):
    """Ein Pi, auf dem Stowly nie installiert war, mit Schreibschutz über raspi-config: overlay.sh gibt es unter
    /opt erst nach der Installation, und das Paket unter /tmp ist nach dem Lauf fort. Ausgeschaltet wird dann mit
    raspi-config selbst, wie in overlay.sh off; „overlay.sh on" am Ende gibt es dann schon."""
    missing = tmp_path / "opt" / "stowly-print" / "pi" / "overlay.sh"
    monkeypatch.setattr(pairing, "OVERLAY_SCRIPT", str(missing))
    stowly = FakeStowly()
    with pytest.raises(pairing.PairingStopped) as caught:
        pairing.announce(
            SERVER, CODE, post=stowly, hostname="stowly-drucker", paths=paths, read_only=lambda: True
        )
    assert str(caught.value).splitlines()[1:] == [
        "  sudo raspi-config nonint do_overlayfs 1",
        "  sudo reboot",
        f"  danach {pairing.PAIR_AGAIN}",
        f"  sudo bash {missing} on",
        "  sudo reboot",
    ]
    assert stowly.requests == [] and not paths.config.parent.exists()
    # Dasselbe ruft overlay.sh off auf.
    overlay_sh = (PI_DIR / "overlay.sh").read_text(encoding="utf-8")
    off_branch = overlay_sh.split("\n  off)\n", 1)[1].split(";;", 1)[0]
    assert f"\n    {pairing.OVERLAY_OFF.removeprefix('sudo ')}\n" in off_branch


def install_sh_python(marker: str) -> str:
    """Das Python aus pi/install.sh (zwischen <<'PYEOF' und PYEOF), in dem ``marker`` steht."""
    script = (PI_DIR / "install.sh").read_text(encoding="utf-8")
    (piece,) = [
        piece for piece in re.findall(r"<<'PYEOF'[^\n]*\n(.*?)\nPYEOF\n", script, re.S) if marker in piece
    ]
    return piece


def test_install_sh_fills_every_placeholder_of_protected(tmp_path):
    """pi/install.sh setzt PROTECTED ohne --pair selbst zusammen, mit dem python3 des Systems und dem Druckdienst
    aus dem Ordner. Fehlte dort ein Platzhalter, bräche es mit KeyError und „FEHLER" ab, statt anzuhalten. Hier das
    Stück aus install.sh selbst, ohne bash."""
    piece = install_sh_python("pairing.PROTECTED.format(")
    root = fake_root(tmp_path, "overlay", "console=tty1 root=PARTUUID=1-02 overlayroot=tmpfs rootwait")
    call = "sudo bash /home/pi/stowly/pi/install.sh --offline"
    overlay = "/home/pi/stowly/pi/overlay.sh"
    result = subprocess.run(
        [sys.executable, "-P", "-", f"{root}/", call, overlay],
        input=piece,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(PRINT_DIR), "PYTHONIOENCODING": "utf-8"},
        check=False,
    )
    assert result.returncode == pairing.STOPPED, result.stderr
    lines = result.stderr.splitlines()
    assert lines[0].startswith("Der Schreibschutz ist an: Was install.sh jetzt schriebe")
    assert lines[1:] == [
        f"  sudo bash {overlay} off",
        "  sudo reboot",
        f"  danach noch einmal: {call}",
        f"  sudo bash {overlay} on",
        "  sudo reboot",
    ]


def test_a_stop_ends_pair_with_its_own_code_and_a_message_that_stands_alone(
    paths, tmp_path, monkeypatch, capsys
):
    own_config(paths, tmp_path, paths.tls)
    stowly = FakeStowly()
    monkeypatch.setattr(pairing, "http_post", stowly)
    monkeypatch.setattr(pairing, "installed_knows_cert", lambda: True)
    monkeypatch.setattr(pairing, "write_protection", lambda: False)
    arguments = ["--server", SERVER, "--code", CODE, "--config", str(paths.config)]
    arguments += ["--tls-dir", str(paths.tls), "--state", str(paths.state)]
    assert main(["pair", "--start", *arguments]) == pairing.STOPPED == 3
    error_output = capsys.readouterr().err
    assert error_output.startswith("Koppeln angehalten: [https] nutzt")
    assert main(["pair", *arguments]) == 3
    assert stowly.requests == []


# --- Sicherungen (seit 0.8.0) --------------------------------------------------------------------

MOMENT = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)


def dated(path: Path) -> list[Path]:
    return sorted(path.parent.glob(f"{path.name}.*.bak"))


def test_a_bak_with_foreign_content_is_kept_as_a_dated_copy_once(tmp_path):
    path, backup = tmp_path / "pi.crt", tmp_path / "pi.crt.bak"
    path.write_bytes(b"vom Koppeln 1")
    backup.write_bytes(b"von Hand")
    made = {hashlib.sha256(b"vom Koppeln 1").hexdigest()}
    assert pairing.keep_backup(path, made=made, now=MOMENT) == hashlib.sha256(b"vom Koppeln 1").hexdigest()
    (copy,) = dated(path)
    assert copy.name == "pi.crt.2026-12-13-100000.bak" and copy.read_bytes() == b"von Hand"
    assert backup.read_bytes() == b"vom Koppeln 1"
    # Die .bak stammt jetzt vom Koppeln: Sie wird ohne Kopie ersetzt.
    path.write_bytes(b"vom Koppeln 2")
    pairing.keep_backup(path, made=made, now=MOMENT)
    assert dated(path) == [copy] and backup.read_bytes() == b"vom Koppeln 2"
    # Derselbe fremde Inhalt noch einmal: keine zweite Kopie. Ein neuer: eine neue, auch zur selben Sekunde.
    backup.write_bytes(b"von Hand")
    pairing.keep_backup(path, made=made, now=MOMENT)
    assert dated(path) == [copy]
    backup.write_bytes(b"wieder von Hand")
    path.write_bytes(b"vom Koppeln 3")
    pairing.keep_backup(path, made=made, now=MOMENT)
    assert [entry.name for entry in dated(path)] == ["pi.crt.2026-12-13-100000-2.bak", copy.name]
    assert pairing.keep_backup(tmp_path / "fehlt", made=made) is None


def test_without_a_record_every_bak_counts_as_from_pairing(tmp_path):
    path = tmp_path / "pairing.json"
    path.write_bytes(b"{}")
    (tmp_path / "pairing.json.bak").write_bytes(b"alt")
    assert pairing.keep_backup(path) == hashlib.sha256(b"{}").hexdigest()
    assert dated(path) == []


def test_pairing_again_and_again_keeps_no_dated_copies(paths):
    stowly = FakeStowly()
    for _ in range(3):
        run_pair(stowly, paths)
    for path in (paths.tls / "pi.key", paths.tls / "pi.crt", paths.tls / "ca.crt", paths.config):
        assert dated(path) == [], path
    written = json.loads(paths.state.read_text())["written_sha256"]
    # Was in den .bak liegt, stammt vom Koppeln davor: Auch das steht drin.
    assert sha256_of(paths.tls / "pi.key.bak") in written and sha256_of(paths.tls / "pi.key") in written


def test_a_foreign_bak_survives_pairing(paths):
    stowly = FakeStowly()
    run_pair(stowly, paths)
    (paths.tls / "pi.crt.bak").write_bytes(b"mein altes Zertifikat\n")
    run_pair(stowly, paths)
    (copy,) = dated(paths.tls / "pi.crt")
    assert copy.read_bytes() == b"mein altes Zertifikat\n"
    run_pair(stowly, paths)
    assert dated(paths.tls / "pi.crt") == [copy]


def test_after_an_update_from_0_7_the_files_of_the_last_pairing_count_as_its_own(paths):
    stowly = FakeStowly()
    run_pair(stowly, paths)
    state = json.loads(paths.state.read_text())
    crt, key = paths.tls / "pi.crt", paths.tls / "pi.key"
    old = {name: state[name] for name in ("server", "printer_id", "paired_at")}
    not_after = pairing.read_facts(crt).not_after
    assert not_after is not None
    old["not_after"] = not_after.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    paths.state.write_text(json.dumps(old), encoding="utf-8")
    assert pairing.pairing_contents(paths) == {sha256_of(crt), sha256_of(key)}
    # Passt der Schlüssel nicht, zählt nichts.
    key.write_bytes(key_and_csr(paths.tls, "stowly-drucker")[0])
    assert pairing.pairing_contents(paths) == set()
    paths.state.unlink()
    assert pairing.pairing_contents(paths) == set()


# --- Selbsttest mit eigenem Zertifikat (seit 0.8.0) ----------------------------------------------


def as_own(paths: pairing.Paths, **changes: Any) -> None:
    """pairing.json nennt ein anderes Zertifikat: Das in tls/ gilt dann als eigenes."""
    state = json.loads(paths.state.read_text())
    paths.state.write_text(json.dumps({**state, "certificate_sha256": "0" * 64, **changes}), encoding="utf-8")


def test_an_own_certificate_is_checked_without_the_ca_of_stowly(services):
    paths, _stowly, _handler = services
    as_own(paths)
    # Ohne ca.crt und ohne 10.71.83.1 im Zertifikat ginge die Prüfung von Stowly nicht.
    (paths.tls / "ca.crt").unlink()
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert all(check.ok and not check.note for check in checks.values()), checks
    assert set(checks) == {"HTTP", "HTTPS", "Adressen", "Rolle", "Testetikett"}
    assert checks["HTTPS"].message.startswith(
        f"eigenes Zertifikat {paths.tls / 'pi.crt'} (Aussteller Stowly Test-CA)"
    )
    assert "prüft der Selbsttest nicht" in checks["HTTPS"].message
    assert checks["Adressen"].message == f"gedeckt: {SELFTEST_URLS[0]}, {SELFTEST_URLS[1]}."


def test_only_no_address_covered_is_an_error_single_ones_are_notes(services):
    paths, _stowly, _handler = services
    as_own(paths, urls=["https://192.168.1.20:8443", "https://drucker.heim.example:8443"])
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert checks["Adressen"].ok and checks["Adressen"].note
    assert "nicht gedeckt: https://drucker.heim.example:8443" in checks["Adressen"].message
    as_own(paths, urls=["https://192.168.1.99:8443", "http://192.168.1.20:8080"])
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert (
        not checks["Adressen"].ok
        and "deckt keine Adresse der App (https://192.168.1.99:8443)" in checks["Adressen"].message
    )
    as_own(paths, urls=None)
    state = json.loads(paths.state.read_text())
    del state["urls"]
    paths.state.write_text(json.dumps(state), encoding="utf-8")
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert checks["Adressen"].ok and checks["Adressen"].note and "pairing.json" in checks["Adressen"].message


def test_a_file_other_than_the_served_certificate_is_a_note(services):
    paths, _stowly, _handler = services
    as_own(paths)
    # Nach dem Start ersetzt, mit passendem Schlüssel: Der Dienst liefert noch das alte aus.
    write_pair(paths.tls, *HomeCa().issue(ips=["192.168.1.20"]))
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert checks["Zertifikat"].ok and checks["Zertifikat"].note
    assert "systemctl restart stowly-print" in checks["Zertifikat"].message


def test_expiry_is_a_note_before_and_an_error_after(services):
    paths, _stowly, _handler = services
    later = functools.partial(pairing.selftest, paths.config, tls=paths.tls, test_print=False)
    checks = by_name(later(now=lambda: datetime.now(UTC) + timedelta(days=800)))
    assert checks["Ablauf"].ok and checks["Ablauf"].note and "Neu koppeln" in checks["Ablauf"].message
    checks = by_name(later(now=lambda: datetime.now(UTC) + timedelta(days=900)))
    assert not checks["Ablauf"].ok and "abgelaufen" in checks["Ablauf"].message
    as_own(paths)
    checks = by_name(later(now=lambda: datetime.now(UTC) + timedelta(days=800)))
    assert checks["Ablauf"].note and f"{pairing.CERT_COMMAND} --own" in checks["Ablauf"].message


def test_https_that_does_not_answer_is_an_error_with_an_own_certificate(services, closed_port):
    paths, _stowly, _handler = services
    as_own(paths)
    config = load_config(paths.config)
    assert config.https is not None
    moved = dataclasses.replace(config, https=dataclasses.replace(config.https, port=closed_port))
    paths.config.write_text(dump_config(moved), encoding="utf-8")
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False, tries=1))
    assert not checks["HTTPS"].ok and checks["HTTPS"].message.startswith("HTTPS antwortet nicht")


def test_a_key_with_a_password_is_named_in_the_selftest(services):
    paths, _stowly, _handler = services
    key = ec.generate_private_key(ec.SECP256R1())
    (paths.tls / "pi.key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b"geheim"),
        )
    )
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert not checks["HTTPS"].ok and checks["HTTPS"].message == f"HTTPS geht nicht: {PASSWORD_TEXT}"


def test_the_role_names_loaded_and_configured_paper(services):
    paths, _stowly, handler = services
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert checks["Rolle"].message.startswith('eingelegt unbekannt, eingetragen 62 mm endlos (media = "62").')
    assert pairing.ROLE_RULE in checks["Rolle"].message and not checks["Rolle"].note
    handler.loaded = {"id": "29", "kind": "endless", "width_mm": 29, "length_mm": None}
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert checks["Rolle"].ok and checks["Rolle"].note
    assert checks["Rolle"].message.startswith("eingelegt 29 mm endlos, eingetragen 62 mm endlos")
    handler.loaded = {"id": None, "kind": "die_cut", "width_mm": 102, "length_mm": 152}
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, test_print=False))
    assert checks["Rolle"].message.startswith("eingelegt 102 × 152 mm gestanzt,") and not checks["Rolle"].note


RENDER_FAILED = {
    "code": "render_failed",
    "message": "Element 1 (qr): Der QR-Code passt nicht in sein Feld (4 Pixel je Modul, mindestens 6 sind nötig).",
    "details": None,
}


@pytest.mark.parametrize(
    "answer",
    [(422, {"error": RENDER_FAILED}), (201, {"id": "x", "state": "failed", "error": RENDER_FAILED})],
)
def test_a_test_label_that_does_not_fit_the_roll_is_a_note(services, answer):
    paths, _stowly, handler = services
    handler.job_answer = answer
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, hostname="stowly-drucker"))
    assert checks["Testetikett"].ok and checks["Testetikett"].note
    assert checks["Testetikett"].message.startswith("nicht gedruckt, das Testetikett passt nicht")
    assert "4 Pixel je Modul" in checks["Testetikett"].message


def test_other_failures_of_the_test_label_stay_errors(services):
    paths, _stowly, handler = services
    handler.job_answer = (503, {"error": {"code": "queue_full", "message": "voll", "details": None}})
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, hostname="stowly-drucker"))
    assert not checks["Testetikett"].ok
    handler.job_answer = (
        201,
        {"id": "x", "state": "failed", "error": {"code": "printer_error", "message": "x"}},
    )
    checks = by_name(pairing.selftest(paths.config, tls=paths.tls, hostname="stowly-drucker"))
    assert not checks["Testetikett"].ok and "failed" in checks["Testetikett"].message


def test_notes_show_as_hint_and_do_not_fail_the_command(services, capsys):
    paths, _stowly, handler = services
    handler.loaded = {"id": "29", "kind": "endless", "width_mm": 29, "length_mm": None}
    arguments = ["selftest", "--config", str(paths.config), "--tls-dir", str(paths.tls), "--no-test-print"]
    assert main([*arguments, "--state", str(paths.state)]) == 0
    output = capsys.readouterr().out
    assert "    Rolle: Hinweis, eingelegt 29 mm endlos" in output and "HTTPS: ok" in output
