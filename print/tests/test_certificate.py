"""Zertifikat und Schlüssel für HTTPS ohne ``cryptography`` (stowly_print/certificate.py, seit 0.8.0).

Die Zertifikate stellt eine Test-CA aus ``cryptography`` aus (``cert_support``); geprüft wird, was der Pi mit
der Standardbibliothek daraus liest.
"""

import hashlib
import ntpath
import os
import posixpath
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from stowly_print import certificate
from stowly_print.certificate import (
    MISMATCH,
    OPENSSL_MISSING,
    PASSWORD,
    CertificateFacts,
    Purpose,
    TlsProblem,
    check_pair,
    covers,
    first_certificate_der,
    format_time,
    from_last_pairing,
    hidden_from_service,
    inspect,
    parse_openssl_text,
    parse_purpose,
    parse_time,
    path_text,
    read_facts,
    read_purpose,
    secure_urls,
)
from stowly_print.model import CertificateInfo, CertificateOrigin, to_dict

pytest.importorskip("cryptography")
from cert_support import PASSWORD_TEXT, HomeCa, key_pem, new_key, write_pair  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.x509.oid import ExtendedKeyUsageOID  # noqa: E402

NOW = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)


@pytest.fixture
def ca() -> HomeCa:
    return HomeCa()


# --- Zertifikat und Schlüssel laden --------------------------------------------------------------


def test_a_matching_pair_loads(tmp_path, ca):
    crt, key = write_pair(tmp_path, *ca.issue())
    check_pair(crt, key)


@pytest.mark.parametrize("traditional", [False, True])
def test_a_key_with_a_password_is_named_and_never_asks(tmp_path, ca, traditional):
    crt, key = write_pair(tmp_path, *ca.issue())
    key.write_bytes(key_pem(new_key(), b"geheim", traditional=traditional))
    with pytest.raises(TlsProblem) as caught:
        check_pair(crt, key)
    # Der ganze Wortlaut: Auch der Befehl am Ende schließt mit einem Punkt.
    assert str(caught.value) == PASSWORD == PASSWORD_TEXT


def test_the_password_callback_aborts_instead_of_asking(tmp_path, ca, monkeypatch):
    # Ohne die Vorprüfung am Text der Datei landet der Schlüssel bei OpenSSL. Das fragt dann den Rückruf, nicht
    # das Terminal; der bricht ab.
    monkeypatch.setattr(certificate, "ENCRYPTED_KEY", certificate.re.compile(rb"(?!)"))
    crt, key = write_pair(tmp_path, *ca.issue())
    key.write_bytes(key_pem(new_key(), b"geheim"))
    with pytest.raises(TlsProblem) as caught:
        check_pair(crt, key)
    assert str(caught.value) == PASSWORD_TEXT
    with pytest.raises(certificate._PasswordAsked):
        certificate.refuse_password()


def test_a_key_of_another_certificate_is_named(tmp_path, ca):
    crt, key = write_pair(tmp_path, *ca.issue())
    key.write_bytes(key_pem(new_key()))
    with pytest.raises(TlsProblem) as caught:
        check_pair(crt, key)
    assert str(caught.value) == MISMATCH == "Der Schlüssel passt nicht zum Zertifikat."


def test_missing_and_swapped_files_are_named(tmp_path, ca):
    crt, key = write_pair(tmp_path, *ca.issue())
    # Unter Linux liegt tmp_path unter /tmp. Den Ort sieht der Dienst nicht, und die Meldung sagt das dazu.
    hint = certificate.HIDDEN_HINT if hidden_from_service(tmp_path) else ""
    with pytest.raises(TlsProblem) as caught:
        check_pair(tmp_path / "fehlt.crt", key)
    assert str(caught.value) == f"Das Zertifikat {tmp_path / 'fehlt.crt'} fehlt.{hint}"
    with pytest.raises(TlsProblem) as caught:
        check_pair(crt, tmp_path / "fehlt.key")
    assert str(caught.value) == f"Der Schlüssel {tmp_path / 'fehlt.key'} fehlt.{hint}"
    with pytest.raises(
        TlsProblem, match="kein Zertifikat im Format PEM \\(Zertifikat und Schlüssel vertauscht\\?\\)"
    ):
        check_pair(key, crt)
    (tmp_path / "leer.key").write_text("kein Schlüssel\n")
    with pytest.raises(TlsProblem, match="kein Schlüssel im Format PEM"):
        check_pair(crt, tmp_path / "leer.key")


def test_what_the_service_cannot_read_is_named_for_its_user(tmp_path, ca, monkeypatch):
    crt, key = write_pair(tmp_path, *ca.issue())
    monkeypatch.setattr(certificate, "_user", lambda: "stowly-print")
    original = Path.read_bytes

    def read_bytes(path: Path) -> bytes:
        if path == key:
            raise PermissionError(13, "Permission denied")
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    with pytest.raises(TlsProblem) as caught:
        check_pair(crt, key)
    assert str(caught.value) == f"Der Schlüssel {key} ist für stowly-print nicht lesbar."


def test_files_under_home_or_tmp_are_hidden_from_the_service():
    for path in (
        "/home/pi/pi.crt",
        "/root/pi.key",
        "/tmp/x/pi.crt",
        "/var/tmp/pi.crt",
        "/run/user/1000/a",
        "/home",
        # Linux liest zwei führende Schrägstriche wie einen (path_text).
        "//home/pi/pi.crt",
        "//tmp",
    ):
        assert hidden_from_service(path), path
    for path in ("/etc/stowly-print/eigen/pi.crt", "/homes/pi.crt", "/opt/tmp/pi.crt", "/etc/../etc/pi.crt"):
        assert not hidden_from_service(path), path
    assert hidden_from_service("/etc/../home/pi/pi.crt")
    assert certificate.HIDDEN_HINT in _problem(lambda: check_pair(Path("/home/niemand/fehlt.crt"), Path("x")))


def _problem(action: Any) -> str:
    with pytest.raises(TlsProblem) as caught:
        action()
    return str(caught.value)


def test_two_leading_slashes_count_as_one_in_the_path_text():
    # POSIX: normpath lässt genau zwei führende Schrägstriche stehen, Linux liest sie wie einen. Drei und mehr
    # fasst normpath schon selbst zusammen.
    for text in (
        "//etc/stowly-print/tls/pi.crt",
        "///etc/stowly-print//tls/./pi.crt",
        "//etc/stowly-print/eigen/../tls/pi.crt",
        "/etc/stowly-print/tls/pi.crt",
    ):
        assert path_text(text, posixpath.normpath) == "/etc/stowly-print/tls/pi.crt", text
    assert path_text("//", posixpath.normpath) == "/"
    assert path_text("//tls/", posixpath.normpath) == "/tls"
    assert path_text("tls//pi.crt", posixpath.normpath) == "tls/pi.crt"
    # Windows: Mit „//" beginnt ein Pfad im Netz; er bleibt, wie normpath ihn schreibt.
    assert path_text("//server/freigabe/pi.crt", ntpath.normpath) == "\\\\server\\freigabe\\pi.crt"
    assert path_text("/stowly//tls/pi.crt", ntpath.normpath) == "\\stowly\\tls\\pi.crt"
    # Ohne Angabe gilt die Regel des Systems, auch für Path.
    assert path_text(Path("tls") / "pi.crt") == os.path.normpath(Path("tls") / "pi.crt")


# --- Was ein Zertifikat sagt ---------------------------------------------------------------------


def test_the_facts_come_from_the_first_certificate_of_a_chain(tmp_path):
    ca = HomeCa("Heim-CA Ä", "Familie")
    certificate_, key = ca.issue(ips=["192.168.1.20", "fd00:0:0:0:0:0:0:1"], dns=["Stowly-Drucker.local"])
    crt, _key = write_pair(tmp_path, certificate_, key, chain=ca.pem)
    facts = read_facts(crt)
    assert facts.issuer == "Heim-CA Ä"
    assert facts.subject == "stowly-drucker"
    assert facts.names == ("stowly-drucker.local",)
    assert facts.addresses == ("192.168.1.20", "fd00::1")
    assert facts.not_after == certificate_.not_valid_after_utc
    assert facts.not_before == certificate_.not_valid_before_utc
    assert first_certificate_der(crt) == certificate_.public_bytes(serialization.Encoding.DER)


def test_without_a_common_name_the_issuer_is_the_organisation(tmp_path):
    crt, _key = write_pair(tmp_path, *HomeCa(None, "Familie").issue())
    assert read_facts(crt).issuer == "Familie"
    crt, _key = write_pair(tmp_path, *HomeCa(None, None).issue(), name="ohne")
    assert read_facts(crt).issuer is None


def test_days_left_and_expiry():
    facts = CertificateFacts("CA", "pi", None, NOW + timedelta(days=60, hours=1), (), ())
    assert facts.days_left(NOW) == 60 and not facts.expired(NOW)
    assert facts.expired(NOW + timedelta(days=61)) and facts.days_left(NOW + timedelta(days=61)) == -1
    unknown = CertificateFacts(None, None, None, None, (), ())
    assert unknown.days_left(NOW) is None and not unknown.expired(NOW)


OPENSSL_TEXT = (
    "issuer=\r\n"
    "    commonName                = Heim-CA Ä\r\n"
    "    organizationName          = Familie\r\n"
    "subject=\r\n"
    "    commonName                = stowly-drucker\r\n"
    "notBefore=Dec 12 22:11:46 2026 GMT\r\n"
    "notAfter=Jan 17 22:11:46 2028 GMT\r\n"
    "X509v3 Subject Alternative Name: \r\n"
    "    IP Address:192.168.1.20, DNS:stowly-drucker.local, IP Address:FD00:0:0:0:0:0:0:1, email:a@b\r\n"
)


def test_without_the_private_decoder_openssl_reads_the_same(tmp_path, ca):
    crt, _key = write_pair(tmp_path, *ca.issue())
    calls: list[list[str]] = []

    def run(arguments: list[str], **_options: Any) -> subprocess.CompletedProcess:
        calls.append(arguments)
        return subprocess.CompletedProcess(arguments, 0, stdout=OPENSSL_TEXT, stderr="")

    facts = read_facts(crt, run=run, decode=lambda _path: None)
    assert facts == CertificateFacts(
        issuer="Heim-CA Ä",
        subject="stowly-drucker",
        not_before=datetime(2026, 12, 12, 22, 11, 46, tzinfo=UTC),
        not_after=datetime(2028, 1, 17, 22, 11, 46, tzinfo=UTC),
        names=("stowly-drucker.local",),
        addresses=("192.168.1.20", "fd00::1"),
    )
    assert calls[0][:4] == ["openssl", "x509", "-in", str(crt)]
    assert parse_openssl_text(OPENSSL_TEXT.replace("\r\n", "\n"))["notAfter"] == "Jan 17 22:11:46 2028 GMT"


def test_when_nothing_reads_the_certificate_that_is_a_problem(tmp_path, ca):
    crt, _key = write_pair(tmp_path, *ca.issue())

    def run(arguments: list[str], **_options: Any) -> subprocess.CompletedProcess:
        raise FileNotFoundError("openssl")

    with pytest.raises(TlsProblem, match="lässt sich nicht als Zertifikat lesen"):
        read_facts(crt, run=run, decode=lambda _path: None)
    (tmp_path / "kaputt.crt").write_text("-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
    with pytest.raises(TlsProblem):
        read_facts(tmp_path / "kaputt.crt", run=run)
    (tmp_path / "text.crt").write_text("kein Zertifikat\n")
    with pytest.raises(TlsProblem, match="kein Zertifikat im Format PEM"):
        read_facts(tmp_path / "text.crt")


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl fehlt hier")
def test_the_real_openssl_reads_what_the_private_decoder_reads(tmp_path):
    ca = HomeCa("Heim-CA Ä", "Familie")
    crt, _key = write_pair(tmp_path, *ca.issue(ips=["192.168.1.20", "fd00::1"]))
    assert read_facts(crt, decode=lambda _path: None) == read_facts(crt)


# --- Zweck ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "purpose"),
    [
        ("X509v3 Extended Key Usage: \n    TLS Web Server Authentication\n", Purpose(True, False)),
        (
            "X509v3 Extended Key Usage: \n    TLS Web Client Authentication, TLS Web Server Authentication\n",
            Purpose(True, False),
        ),
        ("X509v3 Extended Key Usage: \n    TLS Web Client Authentication\n", Purpose(False, False)),
        ("X509v3 Extended Key Usage: \n    Any Extended Key Usage\n", Purpose(True, False)),
        ("", Purpose(None, False)),
        ("X509v3 Basic Constraints: critical\n    CA:TRUE, pathlen:0\n", Purpose(None, True)),
        ("X509v3 Basic Constraints: \n    CA:FALSE\n", Purpose(None, False)),
    ],
)
def test_the_purpose_as_openssl_names_it(text, purpose):
    assert parse_purpose(text) == purpose
    assert parse_purpose(text.replace("\n", "\r\n")) == purpose


def test_without_openssl_the_purpose_is_unknown_and_says_why(tmp_path, ca):
    crt, _key = write_pair(tmp_path, *ca.issue())

    def missing(arguments: list[str], **_options: Any) -> subprocess.CompletedProcess:
        raise FileNotFoundError("openssl")

    with pytest.raises(TlsProblem) as caught:
        read_purpose(crt, run=missing)
    assert str(caught.value) == OPENSSL_MISSING

    def broken(arguments: list[str], **_options: Any) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(arguments, 1, stdout="", stderr="unable to load certificate")

    with pytest.raises(TlsProblem, match="nicht als Zertifikat lesen"):
        read_purpose(crt, run=broken)


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl fehlt hier")
def test_the_real_openssl_tells_server_client_and_ca(tmp_path, ca):
    server, _ = write_pair(tmp_path, *ca.issue(), name="server")
    client, _ = write_pair(tmp_path, *ca.issue(usage=[ExtendedKeyUsageOID.CLIENT_AUTH]), name="client")
    bare, _ = write_pair(tmp_path, *ca.issue(usage=None, ips=(), dns=()), name="ohne")
    (tmp_path / "ca.crt").write_bytes(ca.pem)
    assert read_purpose(server) == Purpose(True, False)
    assert read_purpose(client) == Purpose(False, False)
    assert read_purpose(bare) == Purpose(None, False)
    assert read_purpose(tmp_path / "ca.crt") == Purpose(None, True)


# --- Adressen der App ----------------------------------------------------------------------------


def test_which_addresses_a_certificate_covers():
    facts = CertificateFacts(
        "CA", "pi", None, None, ("stowly-drucker.local", "*.heim.example"), ("192.168.1.20", "fd00::1")
    )
    assert covers(facts, "https://192.168.1.20:8443")
    assert covers(facts, "https://[fd00:0::1]:8443")
    assert covers(facts, "https://Stowly-Drucker.LOCAL:8443/")
    assert covers(facts, "https://drucker.heim.example:8443")
    # Der Stern steht für genau einen Namensteil, und der CN zählt nicht.
    assert not covers(facts, "https://heim.example:8443")
    assert not covers(facts, "https://a.b.heim.example:8443")
    assert not covers(facts, "https://pi:8443")
    assert not covers(facts, "https://192.168.1.21:8443")
    assert not covers(facts, "kaputt")
    assert not covers(facts, "https://[fd00::1:8443")


def test_only_the_https_addresses_of_the_app_count():
    urls = ["https://192.168.1.20:8443", "HTTPS://stowly-drucker.local:8443", "http://192.168.1.20:8080"]
    assert secure_urls(urls) == urls[:2]


# --- Herkunft ------------------------------------------------------------------------------------


def test_the_origin_goes_by_content(tmp_path, ca):
    crt, _key = write_pair(tmp_path, *ca.issue())
    digest = hashlib.sha256(crt.read_bytes()).hexdigest()
    assert from_last_pairing(crt, {"certificate_sha256": digest.upper()})
    assert not from_last_pairing(crt, {"certificate_sha256": "0" * 64})
    # Die SHA-256 entscheidet allein, auch wenn der Ablauf stimmt.
    until = format_time(read_facts(crt).not_after)
    assert not from_last_pairing(crt, {"certificate_sha256": "0" * 64, "not_after": until})
    assert not from_last_pairing(crt, None)
    assert not from_last_pairing(tmp_path / "fehlt.crt", {"certificate_sha256": digest})


def test_a_pairing_json_of_0_7_counts_by_the_expiry_it_names(tmp_path, ca):
    certificate_, key = ca.issue(valid_until=datetime(2029, 2, 19, 10, 0, tzinfo=UTC))
    crt, _key = write_pair(tmp_path, certificate_, key)
    assert from_last_pairing(
        crt, {"server": "http://192.168.1.10:8010", "not_after": "2029-02-19T10:00:00.000Z"}
    )
    assert from_last_pairing(crt, {"not_after": "2029-02-19T10:00:00.900Z"})
    assert not from_last_pairing(crt, {"not_after": "2029-02-19T10:00:02.000Z"})
    assert not from_last_pairing(crt, {"not_after": "kein Datum"})
    assert not from_last_pairing(crt, {})


def test_health_gets_origin_issuer_and_expiry(tmp_path, ca):
    certificate_, key = ca.issue(valid_until=datetime(2028, 1, 17, 22, 11, 46, tzinfo=UTC))
    crt, _key = write_pair(tmp_path, certificate_, key)
    state = {"certificate_sha256": hashlib.sha256(crt.read_bytes()).hexdigest()}
    info, facts = inspect(crt, state)
    assert info == CertificateInfo(CertificateOrigin.STOWLY, "Meine Heim-CA", "2028-01-17T22:11:46.000Z")
    assert facts is not None and facts.names == ("stowly-drucker.local",)
    assert inspect(crt, None)[0].origin is CertificateOrigin.OWN
    (tmp_path / "kaputt.crt").write_text("kein Zertifikat")
    assert inspect(tmp_path / "kaputt.crt", None) == (
        CertificateInfo(CertificateOrigin.OWN, None, None),
        None,
    )
    # So, wie es im Vertrag steht.
    assert to_dict(info) == {
        "origin": "stowly",
        "issuer": "Meine Heim-CA",
        "not_after": "2028-01-17T22:11:46.000Z",
    }


def test_times_as_stowly_writes_them():
    assert parse_time("2029-02-19T10:00:00.000Z") == datetime(2029, 2, 19, 10, 0, tzinfo=UTC)
    assert parse_time("2029-02-19T10:00:00") == datetime(2029, 2, 19, 10, 0, tzinfo=UTC)
    assert parse_time(None) is None and parse_time("gestern") is None
    assert format_time(datetime(2029, 2, 19, 11, 0, 0, 123456, tzinfo=UTC)) == "2029-02-19T11:00:00.123Z"
