"""Der Befehl ``cert`` und das Zertifikat beim Start des Dienstes (seit 0.8.0; docs/plan-0.8.md, Teil 1).

Gespielt wird auf einem nachgebauten ``/etc/stowly-print`` unter ``tmp_path``: ``tls/`` mit dem Zertifikat von
Stowly vom letzten Koppeln, daneben ein eigenes Zertifikat einer Heim-CA. Den Dienst startet nichts neu; das
zählt ``Restarts``.
"""

import dataclasses
import functools
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from stowly_print import pairing
from stowly_print.__main__ import _certificate, _usable_tls, main
from stowly_print.certificate import Purpose, check_pair, format_time
from stowly_print.config import Listener, ServiceConfig, dump_config, load_config
from stowly_print.drivers import PrinterConfig
from stowly_print.model import CertificateInfo, CertificateOrigin

pytest.importorskip("cryptography")
from cert_support import PASSWORD_TEXT, HomeCa, key_pem, new_key, write_pair  # noqa: E402

URLS = ["https://192.168.1.20:8443", "https://stowly-drucker.local:8443", "http://192.168.1.20:8080"]
SERVER_ONLY = "X509v3 Extended Key Usage: \n    TLS Web Server Authentication\n"


class Restarts(pairing.ServiceControl):
    """Ein Dienst, der nur zählt, wie oft er neu starten sollte."""

    def __init__(self, works: bool = True) -> None:
        super().__init__()
        self.works = works
        self.calls = 0

    def restart(self) -> bool:
        self.calls += 1
        return self.works


def openssl_says(text: str) -> Any:
    """Statt openssl: Die Ausgabe von ``openssl x509 -noout -ext …`` ist ``text``."""

    def run(arguments: list[str], **_options: Any) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(arguments, 0, stdout=text, stderr="")

    return run


def openssl_fails(arguments: list[str], **_options: Any) -> subprocess.CompletedProcess:
    """Statt openssl: Es liest die Datei nicht als Zertifikat."""
    return subprocess.CompletedProcess(arguments, 1, stdout="", stderr="Could not read certificate")


@dataclasses.dataclass
class Pi:
    paths: pairing.Paths
    stowly: HomeCa
    restarts: Restarts
    home: Path  # wo der Anwender sein Zertifikat liegen hat, etwa /home/pi

    def own(self, run: Any = None, **options: Any) -> list[str]:
        options.setdefault("read_only", lambda: False)
        return pairing.use_own_certificate(
            self.paths,
            self.home / "pi.crt",
            self.home / "pi.key",
            service=self.restarts,
            run=run or openssl_says(SERVER_ONLY),
            **options,
        )

    def stowly_again(self, **options: Any) -> list[str]:
        options.setdefault("read_only", lambda: False)
        return pairing.use_stowly_certificate(self.paths, service=self.restarts, **options)

    def config(self) -> ServiceConfig:
        return load_config(self.paths.config)


# Die echte Prüfung, ob der Dienst lesen kann; die Tests ersetzen sie (siehe ``as_root``).
SERVICE_CAN_READ = pairing.service_can_read


@pytest.fixture(autouse=True)
def as_root(monkeypatch: pytest.MonkeyPatch) -> None:
    # Ändern darf cert nur root; hier spielt der Testlauf root, ohne es zu sein. Ob der Dienst lesen kann, prüft
    # das nur als root und für Pfade außerhalb von /tmp, wo unter Linux tmp_path liegt.
    monkeypatch.setattr(pairing, "_root_or_windows", lambda: True)
    monkeypatch.setattr(pairing, "service_can_read", lambda path, user=pairing.SERVICE_USER: None)


@pytest.fixture
def pi(tmp_path: Path) -> Pi:
    etc = tmp_path / "etc"
    paths = pairing.Paths(
        config=etc / "stowly-print.toml", tls=etc / "tls", state=etc / "pairing.json", own=etc / "eigen"
    )
    stowly = HomeCa("Stowly CA", "Stowly")
    write_pair(paths.tls, *stowly.issue(ips=["192.168.1.20", "10.71.83.1"]))
    (paths.tls / "ca.crt").write_bytes(stowly.pem)
    config = ServiceConfig(
        token="t" * 20,
        origins=("https://stowly.home",),
        http=Listener(host="0.0.0.0", port=8080),
        https=Listener(
            host="192.168.1.20", port=9443, certificate=paths.tls / "pi.crt", key=paths.tls / "pi.key"
        ),
        printers=(PrinterConfig(name="keller", driver="brother_ql", model="QL-800", address="usb://04f9"),),
    )
    paths.config.write_text(dump_config(config), encoding="utf-8")
    digest = pairing.file_sha256(paths.tls / "pi.crt")
    state = {"server": "http://192.168.1.10:8010", "certificate_sha256": digest, "urls": URLS}
    paths.state.write_text(json.dumps(state), encoding="utf-8")
    home = tmp_path / "home"
    ca = HomeCa()
    write_pair(home, *ca.issue(), chain=ca.pem)
    return Pi(paths, stowly, Restarts(), home)


def unchanged(pi: Pi) -> dict[Path, bytes]:
    folder = pi.paths.config.parent
    return {path: path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


# --- cert allein ---------------------------------------------------------------------------------


def test_cert_alone_names_origin_issuer_expiry_names_and_the_addresses_it_covers(pi):
    now = datetime.now(UTC)
    lines, usable = pairing.certificate_report(pi.paths, now=lambda: now)
    assert usable
    not_after = pairing.read_facts(pi.paths.tls / "pi.crt").not_after
    assert lines[0] == f"Zertifikat: {pi.paths.tls / 'pi.crt'} (von Stowly, vom letzten Koppeln)"
    assert lines[1:] == [
        f"Schlüssel: {pi.paths.tls / 'pi.key'}",
        "Aussteller: Stowly CA",
        f"Ablauf: {not_after:%Y-%m-%d}, noch {(not_after - now).days} Tage",
        "Namen: stowly-drucker.local",
        "IP-Adressen: 192.168.1.20, 10.71.83.1",
        "Adressen der App: https://192.168.1.20:8443 gedeckt, https://stowly-drucker.local:8443 gedeckt",
        "HTTPS: Zertifikat und Schlüssel passen zusammen.",
    ]


def test_cert_alone_says_why_https_does_not_work(pi):
    (pi.paths.tls / "pi.key").write_bytes(key_pem(new_key()))
    lines, usable = pairing.certificate_report(pi.paths)
    assert not usable and lines[-1] == "HTTPS geht nicht: Der Schlüssel passt nicht zum Zertifikat."
    later = datetime.now(UTC) + timedelta(days=401)
    write_pair(pi.paths.tls, *pi.stowly.issue())
    lines, usable = pairing.certificate_report(pi.paths, now=lambda: later)
    assert not usable and "abgelaufen" in lines[3] and "(eigenes)" in lines[0]
    config = pi.config()
    pi.paths.config.write_text(dump_config(dataclasses.replace(config, https=None)), encoding="utf-8")
    lines, usable = pairing.certificate_report(pi.paths)
    assert not usable and lines[0].startswith("HTTPS ist aus")


def test_without_urls_in_pairing_json_coverage_is_unknown(pi):
    pi.paths.state.write_text(json.dumps({"not_after": "2029-02-19T10:00:00.000Z"}), encoding="utf-8")
    lines, _usable = pairing.certificate_report(pi.paths)
    assert lines[6].startswith("Adressen der App: unbekannt")


# --- cert --own ----------------------------------------------------------------------------------


def test_cert_own_copies_both_files_switches_https_and_restarts(pi):
    before = pi.paths.config.read_bytes()
    lines = pi.own()
    own_crt, own_key = pi.paths.own / "pi.crt", pi.paths.own / "pi.key"
    assert own_crt.read_bytes() == (pi.home / "pi.crt").read_bytes()  # mit der Kette
    assert own_key.read_bytes() == (pi.home / "pi.key").read_bytes()
    https = pi.config().https
    # host und port bleiben, wie sie waren.
    assert https == Listener(host="192.168.1.20", port=9443, certificate=own_crt, key=own_key)
    assert pi.paths.config.with_name("stowly-print.toml.bak").read_bytes() == before
    assert pi.paths.config.read_text(encoding="utf-8").startswith(
        "# Stowly-Druckdienst, zuletzt geschrieben von"
    )
    assert pi.restarts.calls == 1
    assert lines[0].startswith(
        f"Eigenes Zertifikat liegt in {pi.paths.own} (Aussteller Meine Heim-CA, gültig bis "
    )
    assert "Der Dienst ist neu gestartet." in lines
    assert lines[-1] == f"Prüfen: {pairing.SELFTEST_COMMAND}"
    assert not any(line.startswith("Hinweis") for line in lines), lines
    # Das von Stowly bleibt als Rückweg.
    assert (pi.paths.tls / "pi.crt").is_file()
    if os.name == "posix":
        assert own_key.stat().st_mode & 0o777 == 0o600
        assert own_crt.stat().st_mode & 0o777 == 0o644
        assert pi.paths.own.stat().st_mode & 0o777 == 0o750
    report, usable = pairing.certificate_report(pi.paths)
    assert usable and report[0] == f"Zertifikat: {own_crt} (eigenes)"


def test_a_second_own_certificate_keeps_the_first_and_copies_stay_one_per_content(pi):
    first = (pi.home / "pi.crt").read_bytes()
    pi.own()
    for _ in range(2):
        write_pair(pi.home, *HomeCa().issue())
        pi.own()
    copies = sorted(pi.paths.own.glob("pi.crt.*.bak"))
    assert [path.read_bytes() for path in copies] == [first]
    assert (pi.paths.own / "pi.crt.bak").read_bytes() != first
    pi.own()  # dieselben Dateien noch einmal: keine neue Kopie
    assert sorted(pi.paths.own.glob("pi.crt.*.bak")) == copies


def test_without_a_restart_cert_own_says_how(pi):
    pi.restarts.works = False
    assert "Jetzt den Dienst neu starten: sudo systemctl restart stowly-print" in pi.own()


# --- Für pi/install.sh --cert (seit 0.8.0) -------------------------------------------------------


def test_the_check_alone_changes_nothing_and_needs_no_root(pi, monkeypatch):
    monkeypatch.setattr(pairing, "_root_or_windows", lambda: False)
    before = unchanged(pi)
    lines = pairing.own_certificate_check(
        pi.paths, pi.home / "pi.crt", pi.home / "pi.key", run=openssl_says(SERVER_ONLY)
    )
    assert lines[0].startswith(
        f"{pi.home / 'pi.crt'} und {pi.home / 'pi.key'} taugen für HTTPS (Aussteller Meine Heim-CA, gültig bis "
    )
    assert lines[-1] == (
        f"Geprüft, geändert ist nichts. Einspielen: {pairing.CERT_COMMAND} --own {pi.home / 'pi.crt'} "
        f"{pi.home / 'pi.key'}"
    )
    assert unchanged(pi) == before and not pi.paths.own.exists() and pi.restarts.calls == 0


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl fehlt hier")
def test_the_check_alone_needs_only_the_standard_library(pi):
    """pi/install.sh prüft --cert mit dem python3 des Systems, bevor ein Paket da ist (``cert --own … --check``).
    Darum hier ohne site-packages (``-S``), das Paket aus seinem Ordner, wie in test_pairing.py für
    ``pair --start``; openssl ist das echte."""
    before = unchanged(pi)
    own = ["--own", str(pi.home / "pi.crt"), str(pi.home / "pi.key"), "--check"]
    result = subprocess.run(
        [sys.executable, "-S", "-m", "stowly_print", "cert", *own]
        + ["--config", str(pi.paths.config), "--tls-dir", str(pi.paths.tls)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        cwd=Path(pairing.__file__).resolve().parents[1],
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "taugen für HTTPS (Aussteller Meine Heim-CA" in result.stdout
    assert "    Geprüft, geändert ist nichts. Einspielen: " in result.stdout
    assert unchanged(pi) == before and not pi.paths.own.exists()


def test_the_check_alone_refuses_like_cert_own_and_needs_no_configuration(pi):
    pi.paths.config.unlink()
    with_password(pi)
    with pytest.raises(pairing.PairingError, match="Der Schlüssel ist mit Kennwort geschützt"):
        pairing.own_certificate_check(pi.paths, pi.home / "pi.crt", pi.home / "pi.key")
    uncovered(pi)
    with pytest.raises(pairing.PairingError, match="Das Zertifikat deckt keine Adresse der App"):
        pairing.own_certificate_check(
            pi.paths, pi.home / "pi.crt", pi.home / "pi.key", run=openssl_says(SERVER_ONLY)
        )
    assert not pi.paths.config.exists() and not pi.paths.own.exists()


def test_without_restart_cert_own_leaves_the_service_to_install_sh(pi):
    lines = pi.own(restart=False)
    assert pi.restarts.calls == 0
    assert "Es gilt ab dem nächsten Start des Dienstes." in lines
    assert pi.config().https.certificate == pi.paths.own / "pi.crt"


def test_a_configuration_that_already_names_eigen_stays_as_it_is(pi):
    """So legt pi/install.sh --cert eine neue Konfiguration an: [https] gleich auf eigen/, mit Kommentaren."""
    config = dataclasses.replace(
        pi.config(), https=Listener("0.0.0.0", 8443, pi.paths.own / "pi.crt", pi.paths.own / "pi.key")
    )
    text = "# angelegt von pi/install.sh\n" + dump_config(config)
    pi.paths.config.write_text(text, encoding="utf-8")
    lines = pi.own(restart=False)
    assert pi.paths.config.read_text(encoding="utf-8") == text
    assert not pi.paths.config.with_name("stowly-print.toml.bak").exists()
    assert lines[1] == f"[https] in {pi.paths.config} nutzt es schon."
    assert (pi.paths.own / "pi.key").read_bytes() == (pi.home / "pi.key").read_bytes()


def test_check_and_no_restart_on_the_command_line(pi, monkeypatch, capsys):
    monkeypatch.setattr(pairing, "read_purpose", lambda path, run=None: Purpose(True, False))
    monkeypatch.setattr(pairing, "write_protection", lambda: False)
    restarts: list[str] = []
    monkeypatch.setattr(pairing.ServiceControl, "restart", lambda self: restarts.append("neu") or True)
    where = ["--config", str(pi.paths.config), "--tls-dir", str(pi.paths.tls)]
    own = ["--own", str(pi.home / "pi.crt"), str(pi.home / "pi.key")]
    before = unchanged(pi)
    assert main(["cert", *where, *own, "--check"]) == 0
    assert "taugen für HTTPS" in capsys.readouterr().out and unchanged(pi) == before
    assert main(["cert", *where, *own, "--no-restart"]) == 0
    assert "    Es gilt ab dem nächsten Start des Dienstes.\n" in capsys.readouterr().out
    assert restarts == [] and pi.config().https.certificate == pi.paths.own / "pi.crt"
    with_password(pi)
    assert main(["cert", *where, *own, "--check"]) == 1
    assert capsys.readouterr().err.startswith("cert: Der Schlüssel ist mit Kennwort geschützt")
    for wrong in (["--check"], ["--no-restart"], ["--stowly", "--check"], [*own, "--check", "--no-restart"]):
        with pytest.raises(SystemExit):
            main(["cert", *where, *wrong])


def expired(pi: Pi) -> None:
    now = datetime.now(UTC)
    write_pair(
        pi.home, *HomeCa().issue(valid_from=now - timedelta(days=30), valid_until=now - timedelta(days=1))
    )


def mismatched(pi: Pi) -> None:
    (pi.home / "pi.key").write_bytes(key_pem(new_key()))


def with_password(pi: Pi) -> None:
    (pi.home / "pi.key").write_bytes(key_pem(new_key(), b"geheim"))


def uncovered(pi: Pi) -> None:
    write_pair(pi.home, *HomeCa().issue(ips=["192.168.1.21"], dns=["anders.local"]))


def key_inside(pi: Pi) -> None:
    crt = pi.home / "pi.crt"
    crt.write_bytes(crt.read_bytes() + (pi.home / "pi.key").read_bytes())


def missing(pi: Pi) -> None:
    (pi.home / "pi.crt").unlink()


@pytest.mark.parametrize(
    ("spoil", "openssl", "reason"),
    [
        (mismatched, SERVER_ONLY, "Der Schlüssel passt nicht zum Zertifikat. Nichts geändert."),
        (with_password, SERVER_ONLY, "Der Schlüssel ist mit Kennwort geschützt"),
        (expired, SERVER_ONLY, "Das Zertifikat ist abgelaufen ("),
        (uncovered, SERVER_ONLY, "Das Zertifikat deckt keine Adresse der App (https://192.168.1.20:8443, "),
        (key_inside, SERVER_ONLY, "enthält auch einen privaten Schlüssel"),
        (missing, SERVER_ONLY, "fehlt."),
        (None, "X509v3 Basic Constraints: critical\n    CA:TRUE\n", "ist das Zertifikat einer CA (CA:TRUE)"),
        (None, "X509v3 Extended Key Usage: \n    TLS Web Client Authentication\n", "fehlt serverAuth"),
    ],
)
def test_cert_own_refuses_what_would_not_work_and_changes_nothing(pi, spoil, openssl, reason):
    if spoil is not None:
        spoil(pi)
    before = unchanged(pi)
    with pytest.raises(pairing.PairingError) as caught:
        pi.own(run=openssl_says(openssl))
    assert reason in str(caught.value)
    assert unchanged(pi) == before and not pi.paths.own.exists() and pi.restarts.calls == 0


def test_a_key_with_a_password_reads_as_whole_sentences_wherever_it_is_named(pi, capsys, caplog):
    """Der Grund endet mit einem Punkt; was cert und der Start davor oder dahinter setzen, steht für sich."""
    with_password(pi)
    refused = f"{PASSWORD_TEXT} Nichts geändert."
    with pytest.raises(pairing.PairingError) as caught:
        pi.own()
    assert str(caught.value) == refused
    with pytest.raises(pairing.PairingError) as caught:
        pairing.own_certificate_check(pi.paths, pi.home / "pi.crt", pi.home / "pi.key")
    assert str(caught.value) == refused
    where = ["--config", str(pi.paths.config), "--tls-dir", str(pi.paths.tls)]
    assert main(["cert", *where, "--own", str(pi.home / "pi.crt"), str(pi.home / "pi.key"), "--check"]) == 1
    assert capsys.readouterr().err == f"cert: {refused}\n"
    with caplog.at_level(logging.ERROR, logger="stowly_print"):
        assert not _usable_tls(listener(pi.home))
    assert caplog.records[-1].getMessage() == f"HTTPS bleibt aus: {PASSWORD_TEXT}"
    # Der Schlüssel vom letzten Koppeln in tls/, den [https] nennt: cert allein und cert --stowly.
    (pi.paths.tls / "pi.key").write_bytes(key_pem(new_key(), b"geheim"))
    lines, usable = pairing.certificate_report(pi.paths)
    assert not usable and lines[-1] == f"HTTPS geht nicht: {PASSWORD_TEXT}"
    assert pi.stowly_again() == [
        f"Das Zertifikat von Stowly in {pi.paths.tls} ist nicht brauchbar: {PASSWORD_TEXT}",
        pairing.REPAIR,
    ]
    assert pi.restarts.calls == 0


def test_cert_own_notes_what_is_not_wrong_but_worth_knowing(pi):
    now = datetime.now(UTC)
    issued = HomeCa().issue(
        ips=["192.168.1.20"],
        dns=[],
        valid_from=now + timedelta(hours=2),
        valid_until=now + timedelta(days=30),
    )
    write_pair(pi.home, *issued)
    lines = pi.own(run=openssl_says(""))
    notes = [line for line in lines if line.startswith("Hinweis: ")]
    assert notes[0] == f"Hinweis: {pairing.CERT_NO_PURPOSE}"
    assert notes[1].startswith("Hinweis: Das Zertifikat gilt erst ab ")
    assert notes[2].startswith("Hinweis: Es läuft in 29 Tagen ab (")
    assert notes[3] == (
        "Hinweis: Nicht gedeckt: https://stowly-drucker.local:8443. Über diese Adressen scheitert HTTPS."
    )


def test_with_a_pairing_json_of_0_7_cert_own_checks_only_the_certificate(pi):
    pi.paths.state.write_text(json.dumps({"not_after": "2029-02-19T10:00:00.000Z"}), encoding="utf-8")
    uncovered(pi)
    lines = pi.own()
    assert any("steht noch nicht in pairing.json" in line for line in lines)


@pytest.fixture
def scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Der Ordner für temporäre Dateien (tempfile), damit sich zeigt, was dort liegen bleibt."""
    folder = tmp_path / "tmp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


def test_cert_own_lays_down_exactly_the_pair_it_checked(pi, scratch):
    """Ändert sich eine Datei während der Prüfung, etwa weil eine Erneuerung sie gerade neu ablegt, kommt trotzdem
    genau das geprüfte Paar nach eigen/. Bis dahin las cert --own beide Dateien nach den Prüfungen noch einmal und
    legte so einen Schlüssel ab, den niemand geprüft hatte; nach dem Neustart blieb HTTPS aus."""
    checked = {name: (pi.home / name).read_bytes() for name in ("pi.crt", "pi.key")}
    asked: list[list[str]] = []

    def openssl(arguments: list[str], **_options: Any) -> subprocess.CompletedProcess:
        asked.append(arguments)
        # Während read_purpose liegt plötzlich ein anderer Schlüssel beim Anwender.
        (pi.home / "pi.key").write_bytes(key_pem(new_key()))
        return subprocess.CompletedProcess(arguments, 0, stdout=SERVER_ONLY, stderr="")

    lines = pi.own(run=openssl)
    assert "Der Dienst ist neu gestartet." in lines
    own_crt, own_key = pi.paths.own / "pi.crt", pi.paths.own / "pi.key"
    assert own_key.read_bytes() == checked["pi.key"] and own_crt.read_bytes() == checked["pi.crt"]
    check_pair(own_crt, own_key)
    # openssl las nur die Kopie, nie die Datei des Anwenders, und die Kopie mit dem Schlüssel ist wieder fort.
    assert asked and not any(str(pi.home) in argument for call in asked for argument in call)
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize(
    ("spoil", "reason"),
    [
        ("kein Zertifikat", "{crt} ist kein Zertifikat im Format PEM."),
        ("vertauscht", "{crt} ist kein Zertifikat im Format PEM (Zertifikat und Schlüssel vertauscht?)."),
        ("kein Schlüssel", "{key} ist kein Schlüssel im Format PEM."),
        ("openssl scheitert", "openssl kann {crt} nicht als Zertifikat lesen."),
    ],
)
def test_reasons_name_the_files_of_the_user_and_never_the_copies(pi, scratch, spoil, reason):
    """Geprüft wird auf Kopien; was cert --own und install.sh --cert melden, nennt trotzdem die Dateien, die der
    Anwender angegeben hat."""
    crt, key = pi.home / "pi.crt", pi.home / "pi.key"
    run = openssl_fails if spoil == "openssl scheitert" else openssl_says(SERVER_ONLY)
    if spoil == "kein Zertifikat":
        crt.write_text("kein Zertifikat\n", encoding="utf-8")
    elif spoil == "vertauscht":
        crt.write_bytes(key.read_bytes())
    elif spoil == "kein Schlüssel":
        key.write_text("kein Schlüssel\n", encoding="utf-8")
    before = unchanged(pi)
    for check in (pi.own, functools.partial(pairing.own_certificate_check, pi.paths, crt, key)):
        with pytest.raises(pairing.PairingError) as caught:
            check(run=run)
        assert str(caught.value) == reason.format(crt=crt, key=key) + " Nichts geändert."
    assert unchanged(pi) == before and not pi.paths.own.exists() and pi.restarts.calls == 0
    assert list(scratch.iterdir()) == []


def test_without_room_for_the_copies_cert_own_changes_nothing(pi, monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "fehlt"))
    before = unchanged(pi)
    with pytest.raises(pairing.PairingError) as caught:
        pi.own()
    message = str(caught.value)
    assert message.startswith("Für die Prüfung ließ sich keine Kopie ablegen (")
    assert message.endswith("). Nichts geändert.")
    assert unchanged(pi) == before and not pi.paths.own.exists() and pi.restarts.calls == 0


def test_cert_own_without_root_or_with_write_protection_changes_nothing(pi, monkeypatch):
    before = unchanged(pi)
    with pytest.raises(pairing.PairingStopped) as caught:
        pi.own(read_only=lambda: True)
    message = str(caught.value)
    assert message.startswith("Der Schreibschutz ist an: Was cert --own jetzt schriebe")
    assert (
        f"  danach {pairing.CERT_COMMAND} --own {pi.home / 'pi.crt'} {pi.home / 'pi.key'} wiederholen"
        in message
    )
    with pytest.raises(pairing.PairingStopped, match="cert --stowly"):
        pi.stowly_again(read_only=lambda: True)
    monkeypatch.setattr(pairing, "_root_or_windows", lambda: False)
    with pytest.raises(pairing.PairingError, match="Das geht nur als root: sudo "):
        pi.own()
    with pytest.raises(pairing.PairingError, match="Das geht nur als root"):
        pi.stowly_again()
    assert unchanged(pi) == before and pi.restarts.calls == 0


# --- cert --stowly -------------------------------------------------------------------------------


def test_cert_stowly_goes_back_to_tls_and_restarts(pi):
    pi.own()
    lines = pi.stowly_again()
    https = pi.config().https
    assert https == Listener("192.168.1.20", 9443, pi.paths.tls / "pi.crt", pi.paths.tls / "pi.key")
    assert (
        lines[0]
        == f"[https] in {pi.paths.config} nutzt jetzt {pi.paths.tls / 'pi.crt'} und {pi.paths.tls / 'pi.key'}."
    )
    assert lines[1] == "Der Dienst ist neu gestartet." and lines[2].startswith("Ablauf: ")
    assert pi.restarts.calls == 2
    # Das eigene bleibt liegen, für ein späteres cert --own.
    assert (pi.paths.own / "pi.crt").is_file()
    assert pi.stowly_again() == ["[https] nutzt schon das Zertifikat von Stowly; nichts zu tun."]
    assert pi.restarts.calls == 2


def test_cert_stowly_files_a_foreign_certificate_in_tls_away_and_asks_to_pair(pi):
    write_pair(pi.paths.tls, *HomeCa().issue())
    foreign = {name: (pi.paths.tls / name).read_bytes() for name in ("pi.crt", "pi.key")}
    lines = pi.stowly_again(now=lambda: datetime(2026, 12, 13, 10, 0, tzinfo=UTC))
    assert not (pi.paths.tls / "pi.crt").exists() and not (pi.paths.tls / "pi.key").exists()
    for name, content in foreign.items():
        copy = pi.paths.tls / f"{name}.2026-12-13-100000.bak"
        assert copy.read_bytes() == content
        assert f"{pi.paths.tls / name} liegt jetzt als {copy.name} daneben." in lines
    assert lines[-1] == pairing.REPAIR and pi.restarts.calls == 0
    # [https] zeigte schon auf tls/: Die Konfiguration bleibt, wie sie ist.
    assert not pi.paths.config.with_name("stowly-print.toml.bak").exists()
    # Neu koppeln hält jetzt nicht mehr an.
    assert pairing.foreign_certificate(pi.paths) is None
    assert pi.stowly_again()[-1] == pairing.REPAIR
    assert len(list(pi.paths.tls.glob("pi.crt.*.bak"))) == 1


def test_cert_stowly_switches_even_when_tls_is_empty(pi):
    pi.own()
    for name in ("pi.crt", "pi.key"):
        (pi.paths.tls / name).unlink()
    lines = pi.stowly_again()
    assert pi.config().https.certificate == pi.paths.tls / "pi.crt"
    assert lines[-1] == pairing.REPAIR and pi.restarts.calls == 1


# --- Kommandozeile -------------------------------------------------------------------------------


def test_cert_on_the_command_line(pi, monkeypatch, capsys):
    monkeypatch.setattr(pairing, "read_purpose", lambda path, run=None: Purpose(True, False))
    monkeypatch.setattr(pairing, "write_protection", lambda: False)
    monkeypatch.setattr(pairing.ServiceControl, "restart", lambda self: False)
    where = ["--config", str(pi.paths.config), "--tls-dir", str(pi.paths.tls)]
    assert main(["cert", *where]) == 0
    output = capsys.readouterr().out
    assert "    Aussteller: Stowly CA\n" in output and "(von Stowly, vom letzten Koppeln)" in output
    assert main(["cert", *where, "--own", str(pi.home / "pi.crt"), str(pi.home / "pi.key")]) == 0
    output = capsys.readouterr().out
    # eigen/ liegt neben der Konfiguration.
    assert f"    Eigenes Zertifikat liegt in {pi.paths.own} " in output
    assert main(["cert", *where, "--stowly"]) == 0
    assert main(["cert", *where, "--own", str(pi.home / "fehlt.crt"), str(pi.home / "pi.key")]) == 1
    assert capsys.readouterr().err.startswith("cert: Das Zertifikat ")
    with pytest.raises(SystemExit):
        main(["cert", *where, "--stowly", "--own", "a", "b"])


# --- Rechte des Dienstes -------------------------------------------------------------------------


def test_the_service_needs_x_on_every_folder_and_r_on_the_file():
    # Benutzer 1000, Gruppe 1001; Dateien von root (0) mit Gruppe 1001.
    assert pairing._may(0o750, 0, 1001, 1000, {1001}, 1)
    assert not pairing._may(0o700, 0, 1001, 1000, {1001}, 1)
    assert pairing._may(0o600, 1000, 0, 1000, set(), 4)
    assert not pairing._may(0o640, 0, 0, 1000, {1001}, 4)
    assert pairing._may(0o644, 0, 0, 1000, set(), 4)


def test_files_under_home_or_tmp_are_never_readable_for_the_service():
    for path in ("/home/pi/pi.key", "/tmp/pi.key", "/root/pi.key"):
        reason = SERVICE_CAN_READ(Path(path))
        assert reason is not None and "ProtectHome, PrivateTmp" in reason
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        # Ohne root lässt sich das übrige nicht prüfen.
        assert SERVICE_CAN_READ(Path("/etc/stowly-print/eigen/pi.key")) is None


def test_a_copy_the_service_cannot_read_leaves_the_configuration_alone(pi, monkeypatch):
    monkeypatch.setattr(
        pairing, "service_can_read", lambda path, user=None: f"{path} ist für stowly-print nicht lesbar."
    )
    before = pi.paths.config.read_bytes()
    with pytest.raises(pairing.PairingError, match="nicht lesbar. Die Konfiguration ist unverändert."):
        pi.own()
    assert pi.paths.config.read_bytes() == before and pi.restarts.calls == 0


# --- Beim Start ----------------------------------------------------------------------------------


def listener(folder: Path) -> Listener:
    return Listener(host="0.0.0.0", port=8443, certificate=folder / "pi.crt", key=folder / "pi.key")


@pytest.mark.parametrize(
    ("spoil", "reason"),
    [
        (with_password, "HTTPS bleibt aus: Der Schlüssel ist mit Kennwort geschützt"),
        (mismatched, "HTTPS bleibt aus: Der Schlüssel passt nicht zum Zertifikat."),
        (missing, "HTTPS bleibt aus: Das Zertifikat "),
    ],
)
def test_https_stays_off_with_a_reason_in_plain_words(pi, caplog, spoil, reason):
    assert _usable_tls(listener(pi.home))
    spoil(pi)
    with caplog.at_level(logging.ERROR, logger="stowly_print"):
        assert not _usable_tls(listener(pi.home))
    assert caplog.records[-1].getMessage().startswith(reason)


def test_the_start_log_names_origin_issuer_and_expiry_and_warns_60_days_before(pi, caplog):
    ours = listener(pi.paths.tls)
    not_after = pairing.read_facts(pi.paths.tls / "pi.crt").not_after
    with caplog.at_level(logging.INFO, logger="stowly_print"):
        info = _certificate(ours, pi.paths.state, datetime.now(UTC))
    assert info == CertificateInfo(CertificateOrigin.STOWLY, "Stowly CA", format_time(not_after))
    assert (
        caplog.records[-1]
        .getMessage()
        .startswith(f"HTTPS mit dem Zertifikat von Stowly {pi.paths.tls / 'pi.crt'}")
    )
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="stowly_print"):
        _certificate(ours, pi.paths.state, not_after - timedelta(days=59, hours=1))
    assert caplog.records[-1].levelno == logging.WARNING
    assert (
        caplog.records[-1]
        .getMessage()
        .startswith("Das Zertifikat für HTTPS läuft in 59 Tagen ab. Neu koppeln")
    )
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="stowly_print"):
        info = _certificate(listener(pi.home), pi.paths.state, not_after + timedelta(days=1))
    assert info.origin is CertificateOrigin.OWN and info.issuer == "Meine Heim-CA"
    assert caplog.records[0].getMessage().startswith("HTTPS mit eigenem Zertifikat")
    assert caplog.records[-1].levelno == logging.ERROR
    assert f"{pairing.CERT_COMMAND} --own" in caplog.records[-1].getMessage()


def test_without_pairing_json_every_certificate_counts_as_own(pi):
    info = _certificate(listener(pi.paths.tls), pi.paths.config.parent / "fehlt.json", datetime.now(UTC))
    assert info.origin is CertificateOrigin.OWN
