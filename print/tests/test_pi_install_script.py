"""pi/install.sh als Ganzes (seit 0.8.0; docs/plan-0.8.md, Teil 1): bewusst anhalten mit Exit-Code 3, ein
eigenes Zertifikat mit ``--cert`` wie mit ``cert --own`` nach ``eigen/``, der Schreibschutz ohne ``--pair``, und
was ein Abbruch mittendrin für den nächsten Start bedeutet.

Das Skript läuft hier wirklich unter bash, aus dem Checkout, mit einem Wurzelverzeichnis unter ``tmp_path``
(``STOWLY_PI_ROOT``) und nachgebildeten Befehlen vorn im PATH: ``id`` (root), ``dpkg-query`` (alle Pakete da),
``apt-get``, ``systemctl``, ``journalctl``, ``useradd``, ``usermod``, ``udevadm``, ``chown``, ``sleep`` und für
den WLAN-Helfer ``nmcli``, ``iw`` und ``ip``. ``python3`` ist das Python der Tests; nur ``pair --start`` spielt es
nach Vorgabe. Das Python des venv ebenso: ``pair``, ``selftest`` und die Probe spielt es, ``cert`` läuft echt, wie
als root (``cert_as_root.py``). Jeder Aufruf steht in ``calls``. Für den Abbruch kommen ``systemctl`` und das WLAN
aus ``test_pi_network_scripts.py``, und der nächste Start läuft dort.

Ohne bash (Windows ohne Git for Windows) werden diese Tests übersprungen, ohne openssl die mit Zertifikat.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import test_pi_network_scripts as wlan_scripts
from wlan_support import HOSTAPD_07, OLD_AP, PI, make_certificate

from stowly_print import access_point, network, pairing
from stowly_print.config import Listener, ServiceConfig, dump_config, load_config
from stowly_print.drivers import PrinterConfig
from stowly_print.model import NetworkInfo, NetworkMode, NetworkRequest, RadioPower

PRINT_DIR = Path(__file__).resolve().parents[1]
PI_DIR = PRINT_DIR.parent / "pi"
INSTALL = PI_DIR / "install.sh"
SERVER = "http://192.168.1.10:8010"
CODE = "ABCD-EFGH"
POSIX = os.name == "posix"
STOP_MESSAGE = (
    "Koppeln angehalten: [https] nutzt /etc/stowly-print/tls/pi.crt, und dieses Zertifikat stammt nicht vom "
    "letzten Koppeln."
)


def find_bash() -> str | None:
    found = shutil.which("bash")
    if found and os.name == "nt" and "system32" in found.lower():
        return None  # der Starter von WSL, kein Git Bash
    return found


BASH = find_bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="kein bash gefunden (unter Windows: Git for Windows)")
needs_openssl = pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl fehlt hier")

REAL_PYTHON = shlex.quote(Path(sys.executable).as_posix())

FAKES = {
    "id": (
        'if [ "${1:-}" = -u ] && [ -n "${2:-}" ]; then echo 1001\n'
        'elif [ "${1:-}" = -u ]; then echo 0\nelse echo "uid=0(root)"; fi\n'
    ),
    "dpkg-query": 'echo "dpkg-query $*" >>"$FAKE/calls"\nprintf "install ok installed"\n',
    "systemctl": r"""
echo "systemctl $*" >>"$FAKE/calls"
args=()
for a in "$@"; do
  case "$a" in
    --now | --quiet | -q | --no-pager) ;;
    *) args+=("$a") ;;
  esac
done
mkdir -p "$FAKE/active"
case "${args[0]:-}" in
  is-active) for u in "${args[@]:1}"; do [ -e "$FAKE/active/$u" ] || exit 3; done ;;
  start | restart) for u in "${args[@]:1}"; do [ -e "$FAKE/fail-start/$u" ] || touch "$FAKE/active/$u"; done ;;
esac
exit 0
""",
    "journalctl": 'echo "journalctl $*" >>"$FAKE/calls"\necho "(Journal im Test)"\n',
    "sleep": "exit 0\n",
    **{
        name: f'echo "{name} $*" >>"$FAKE/calls"\n'
        for name in ("apt-get", "useradd", "usermod", "udevadm", "chown")
    },
    # Der WLAN-Helfer fragt das WLAN ab; hier gibt es keins.
    **{name: f'echo "{name} $*" >>"$FAKE/calls"\nexit 1\n' for name in ("nmcli", "iw", "ip")},
    # Das python3 des Systems; pair --start nach Vorgabe (pair-start.exit, pair-start.err).
    "python3": f"""
echo "python3 $*" >>"$FAKE/calls"
case "$*" in
  "-P -m stowly_print pair --start "*)
    [ ! -f "$FAKE/pair-start.err" ] || cat "$FAKE/pair-start.err" >&2
    exit "$(cat "$FAKE/pair-start.exit" 2>/dev/null || echo 0)"
    ;;
esac
{REAL_PYTHON} "$@" | tr -d '\\r'
exit "${{PIPESTATUS[0]}}"
""",
}

# Das Python des venv: pair (pair.exit, pair.err), selftest und die Probe nach Vorgabe, cert echt wie als root.
VENV_PYTHON = f"""
echo "venv $*" >>"$FAKE/calls"
export PYTHONPATH={shlex.quote(PRINT_DIR.as_posix())}
case "$*" in
  "-P -m stowly_print pair "*)
    [ ! -f "$FAKE/pair.err" ] || cat "$FAKE/pair.err" >&2
    exit "$(cat "$FAKE/pair.exit" 2>/dev/null || echo 0)"
    ;;
  "-P -m stowly_print selftest"*)
    echo "    (Selbsttest im Test)"
    exit 0
    ;;
  "-P -m stowly_print cert "*)
    shift 3
    {REAL_PYTHON} -P "$FAKE/cert_as_root.py" "$@" | tr -d '\\r'
    exit "${{PIPESTATUS[0]}}"
    ;;
  "-P - "*stowly-print.toml)
    cat >/dev/null
    echo "    (Probe im Test)"
    exit 0
    ;;
esac
{REAL_PYTHON} "$@" | tr -d '\\r'
exit "${{PIPESTATUS[0]}}"
"""

# cert wie als root auf dem Pi: Die Rechte des Dienstes lassen sich hier nicht prüfen, und unter Linux liegt
# tmp_path unter /tmp, das der Dienst nicht sieht (wie in test_cert.py, ``as_root``).
CERT_AS_ROOT = """\
import sys

from stowly_print import pairing
from stowly_print.__main__ import main

pairing._root_or_windows = lambda: True
pairing.service_can_read = lambda path, user=pairing.SERVICE_USER: None
sys.exit(main(sys.argv[1:]))
"""


class Pi:
    """Ein Pi im Kleinen für install.sh: Wurzelverzeichnis, nachgebildete Befehle, das Python des venv."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.root = base / "root"
        self.fake = base / "fake"
        self.bin = base / "bin"
        self.tmp = base / "tmp"
        for folder in (self.fake, self.bin, self.tmp):
            folder.mkdir(parents=True)
        for name, body in FAKES.items():
            self.script(self.bin / name, body)
        self.prefix = self.root / "opt" / "stowly-print"
        self.script(self.prefix / "venv" / "bin" / "python", VENV_PYTHON)
        self.script(self.prefix / "venv" / "bin" / "pip", 'echo "pip $*" >>"$FAKE/calls"\n')
        (self.fake / "cert_as_root.py").write_text(CERT_AS_ROOT, encoding="utf-8")
        self.write(
            self.root / "etc" / "os-release",
            'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nVERSION_CODENAME=trixie\n',
        )
        for folder in ("etc/udev/rules.d", "etc/systemd/system", "sys/class/net/wlan0", "run/stowly-print"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        self.write(self.root / "proc" / "mounts", "/dev/mmcblk0p2 / ext4 rw,noatime 0 0\n")
        self.etc = self.root / "etc" / "stowly-print"
        self.config = self.etc / "stowly-print.toml"
        self.own = self.etc / "eigen"
        self.tls = self.etc / "tls"

    @staticmethod
    def write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def script(self, path: Path, body: str) -> None:
        self.write(path, f"#!/usr/bin/env bash\n{body.lstrip()}")
        path.chmod(0o755)

    def run(self, *arguments: str) -> subprocess.CompletedProcess:
        assert BASH is not None
        environment = {
            **os.environ,
            "PATH": os.pathsep.join([str(self.bin), str(Path(BASH).parent), os.environ.get("PATH", "")]),
            "STOWLY_PI_ROOT": self.root.as_posix(),
            "FAKE": self.fake.as_posix(),
            "TMPDIR": self.tmp.as_posix(),
            "PYTHONIOENCODING": "utf-8",
        }
        result = subprocess.run(
            [BASH, INSTALL.as_posix(), *arguments],
            stdin=subprocess.DEVNULL,
            env=environment,
            capture_output=True,
            timeout=300,
            check=False,
        )
        return subprocess.CompletedProcess(
            result.args, result.returncode, result.stdout.decode("utf-8"), result.stderr.decode("utf-8")
        )

    def pair(self, *more: str) -> subprocess.CompletedProcess:
        return self.run("--pair", SERVER, CODE, "--without-brother", *more)

    def answer(self, step: str, code: int, message: str = "") -> None:
        """``pair-start`` oder ``pair`` endet mit ``code`` und ``message`` (auf stderr)."""
        self.write(self.fake / f"{step}.exit", f"{code}\n")
        if message:
            self.write(self.fake / f"{step}.err", message + "\n")

    def calls(self) -> list[str]:
        path = self.fake / "calls"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def called(self, start: str) -> bool:
        return any(call.startswith(start) for call in self.calls())

    def files(self) -> dict[Path, bytes]:
        return {path: path.read_bytes() for path in sorted(self.root.rglob("*")) if path.is_file()}

    def installed_nothing(self) -> bool:
        """Weder Pakete noch Benutzer, Programm, Regeln, Skripte oder Konfiguration."""
        touched = ("dpkg-query", "apt-get", "useradd", "usermod", "udevadm", "chown", "venv", "pip")
        return (
            not any(self.called(name) for name in touched)
            and not self.called("systemctl restart")
            and not self.called("systemctl enable")
            and not (self.prefix / "pi").exists()
            and not (self.root / "etc" / "udev" / "rules.d" / "99-stowly-brother.rules").exists()
        )


@pytest.fixture
def pi(tmp_path: Path) -> Pi:
    return Pi(tmp_path)


def assert_stopped(result: subprocess.CompletedProcess) -> None:
    """Exit-Code 3 und kein Wort von einem Fehler."""
    output = result.stdout + result.stderr
    assert result.returncode == pairing.STOPPED == 3, output
    assert "FEHLER" not in output and "ging nicht" not in output and "abgebrochen" not in output


# --- Koppeln: Exit-Code 3 heißt angehalten ---------------------------------------------------------------------


def test_a_stop_at_pair_start_ends_with_3_and_installs_nothing(pi):
    pi.answer("pair-start", 3, STOP_MESSAGE)
    result = pi.pair()
    assert_stopped(result)
    assert STOP_MESSAGE in result.stderr
    assert result.stderr.rstrip().endswith("Angehalten, geändert ist nichts (Meldung oben).")
    assert pi.installed_nothing() and not pi.etc.exists()


def test_any_other_code_at_pair_start_is_an_error_as_before(pi):
    pi.answer("pair-start", 1, "Koppeln: Stowly ist nicht erreichbar.")
    result = pi.pair()
    assert result.returncode == 1
    assert "FEHLER: Koppeln abgebrochen (Meldung oben)." in result.stderr
    assert "Angehalten" not in result.stderr
    assert pi.installed_nothing()


UNREACHABLE = "Koppeln: Stowly ist unter http://192.168.1.10:8010/api/pi/pair/start nicht erreichbar."
OWN_NETWORK_HINT = "\n==> Hinweis: Der Pi ist gerade in seinem eigenen WLAN\n"


def test_in_the_own_network_of_0_7_the_hint_names_the_way_of_0_7(pi):
    """Ein Pi mit 0.7.x in seinem eigenen WLAN (hostapd.service läuft) hat weder network.sh noch das
    Umschalten in der App. Der Hinweis nennt deshalb den Weg wie bis 0.7.x (pi/README.md, „Neu koppeln“). Ohne Kabel
    erreicht der Pi Stowly nicht, und das Koppeln bricht ab wie bisher."""
    pi.write(pi.fake / "active" / "hostapd.service", "")
    pi.answer("pair-start", 1, UNREACHABLE)
    result = pi.pair()
    assert result.returncode == 1
    assert "FEHLER: Koppeln abgebrochen (Meldung oben)." in result.stderr
    assert OWN_NETWORK_HINT in result.stdout
    assert "/pi/access-point.sh --remove, neu starten" in result.stdout
    assert "danach das eigene WLAN mit denselben Angaben neu einrichten, in der App oder" in result.stdout
    assert "network.sh home" not in result.stdout and "WLAN des Pi" not in result.stdout
    assert pi.installed_nothing()


@pytest.mark.parametrize("unit", ["hostapd.service", "stowly-hostapd.service"])
def test_with_the_helper_installed_the_hint_names_network_sh(pi, unit):
    """Ist network.sh schon installiert, nennt der Hinweis das Umschalten in der App oder mit network.sh home. Das gilt
    auch, solange nach install.sh --offline bis zum Neustart noch hostapd.service aus 0.7.x läuft: network.sh hält es
    dabei mit an; --remove entfernte dagegen das übernommene eigene WLAN."""
    pi.write(pi.fake / "active" / unit, "")
    pi.write(pi.prefix / "pi" / "network.sh", "# seit 0.8.0\n")
    pi.answer("pair-start", 1, UNREACHABLE)
    result = pi.pair()
    assert result.returncode == 1 and "FEHLER: Koppeln abgebrochen (Meldung oben)." in result.stderr
    assert OWN_NETWORK_HINT in result.stdout
    assert "/pi/network.sh home" in result.stdout and '(Drucker → „WLAN des Pi …")' in result.stdout
    assert "access-point.sh --remove" not in result.stdout


def test_without_an_own_network_there_is_no_hint(pi):
    pi.answer("pair-start", 1, UNREACHABLE)
    result = pi.pair()
    assert result.returncode == 1 and OWN_NETWORK_HINT not in result.stdout


def test_a_stop_at_pair_after_installing_restarts_the_service_without_selftest(pi):
    pi.answer("pair", 3, STOP_MESSAGE)
    result = pi.pair()
    assert_stopped(result)
    assert pi.called("venv -P -m stowly_print pair --server")
    # Das neue Programm läuft, mit der bisherigen Konfiguration.
    assert "systemctl restart stowly-print.service" in pi.calls()
    assert "Der Dienst startet trotzdem neu: mit dem neuen Programm und der bisherigen Konfiguration." in (
        result.stdout
    )
    assert not pi.called("venv -P -m stowly_print selftest") and "Selbsttest" not in result.stdout
    assert "Fertig" not in result.stdout
    assert result.stderr.rstrip().endswith(
        "Angehalten (Meldung oben). Das Programm ist neu und der Dienst läuft damit; Konfiguration und "
        "Zertifikate sind unverändert. Gekoppelt ist der Pi erst, wenn nach dem Schritt oben derselbe Befehl aus "
        "Stowly noch einmal durchläuft; der Code gilt ab dem ersten Lauf 30 Minuten."
    )


def test_after_a_stop_at_pair_a_service_that_does_not_run_is_an_error(pi):
    pi.answer("pair", 3, STOP_MESSAGE)
    pi.write(pi.fake / "fail-start" / "stowly-print.service", "")
    result = pi.pair()
    assert result.returncode == 1
    assert pi.called("journalctl -u stowly-print.service")
    assert "FEHLER: Der Dienst läuft nicht (Meldungen oben)." in result.stderr
    assert not pi.called("venv -P -m stowly_print selftest")


def test_any_other_code_at_pair_is_an_error_as_before(pi):
    pi.answer("pair", 1, "Koppeln: Der Code ist abgelaufen.")
    result = pi.pair()
    assert result.returncode == 1
    assert (
        "FEHLER: Das Koppeln ging nicht (Meldung oben). Die bisherige Konfiguration ist unverändert."
        in result.stderr
    )
    assert not pi.called("systemctl restart stowly-print.service")


def test_a_pairing_that_goes_through_ends_with_the_selftest(pi):
    result = pi.pair()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "\n==> Selbsttest: HTTP, HTTPS, Rolle, Testetikett\n" in result.stdout
    assert pi.called("venv -P -m stowly_print selftest")
    assert "Fertig: Der Pi ist mit Stowly gekoppelt" in result.stdout
    assert "Neu koppeln (neue IP-Adresse, Zertifikat von Stowly läuft ab)" in result.stdout
    # Die Orte unter dem Wurzelverzeichnis der Tests.
    assert (pi.root / "etc" / "udev" / "rules.d" / "99-stowly-brother.rules").is_file()
    assert (pi.root / "etc" / "systemd" / "system" / "stowly-print.service").is_file()
    assert (pi.root / "etc" / "systemd" / "system" / "stowly-network.service").is_file()


# --- Schreibschutz ohne --pair ---------------------------------------------------------------------------------


def test_with_write_protection_install_sh_stops_before_writing_and_names_the_way(pi):
    pi.write(
        pi.root / "proc" / "1" / "mounts",
        "/dev/mmcblk0p2 /media/root-ro ext4 ro,relatime 0 0\noverlayroot / overlay rw,relatime 0 0\n",
    )
    pi.write(pi.root / "proc" / "cmdline", "console=tty1 root=PARTUUID=1-02 overlayroot=tmpfs rootwait\n")
    before = pi.files()
    result = pi.run("--origin", "https://stowly.home")
    assert_stopped(result)
    lines = result.stderr.strip().splitlines()
    assert lines[0].startswith("Der Schreibschutz ist an: Was install.sh jetzt schriebe, wäre nach dem")
    # Ohne frühere Installation das overlay.sh aus diesem Ordner.
    assert lines[1].startswith("  sudo bash ") and lines[1].endswith("/pi/overlay.sh off")
    assert "/opt/stowly-print/" not in lines[1]
    assert lines[2] == "  sudo reboot"
    assert lines[3].startswith("  danach noch einmal: sudo bash ")
    assert lines[3].endswith("/pi/install.sh --origin https://stowly.home")
    assert lines[4] == lines[1].replace(" off", " on") and lines[5] == "  sudo reboot"
    assert lines[-1] == "Angehalten, geändert ist nichts (Meldung oben)."
    assert pi.installed_nothing() and pi.files() == before


def test_write_protection_names_the_installed_overlay_script_when_there_is_one(pi):
    pi.write(pi.prefix / "pi" / "overlay.sh", "")
    pi.write(pi.root / "proc" / "mounts", "overlayroot / overlay rw,relatime 0 0\n")
    pi.write(pi.root / "proc" / "cmdline", "overlayroot=tmpfs\n")
    result = pi.run("--offline")
    assert_stopped(result)
    line = result.stderr.splitlines()[1]
    if POSIX:
        assert line == "  sudo bash /opt/stowly-print/pi/overlay.sh off"
    else:  # Git Bash macht aus /opt/… für Windows-Programme einen Pfad unter seinem eigenen Ordner.
        assert line.endswith("/opt/stowly-print/pi/overlay.sh off")
    assert not pi.called("dpkg-query")


# --- Eigenes Zertifikat mit --cert -----------------------------------------------------------------------------


def home_pair(folder: Path, *, password: bytes | None = None) -> tuple[Path, Path]:
    """Zertifikat (mit Kette) und Schlüssel einer Heim-CA, wo der Anwender sie liegen hat."""
    pytest.importorskip("cryptography")
    from cert_support import HomeCa, key_pem, write_pair

    ca = HomeCa()
    certificate, key = ca.issue()
    write_pair(folder, certificate, key, chain=ca.pem)
    if password is not None:
        (folder / "pi.key").write_bytes(key_pem(key, password))
    return folder / "pi.crt", folder / "pi.key"


def existing_config(pi: Pi) -> bytes:
    """Eine Konfiguration von früher mit [https] auf tls/, host und port von Hand geändert."""
    config = ServiceConfig(
        token="t" * 20,
        origins=("https://stowly.home",),
        http=Listener(host="0.0.0.0", port=8080),
        https=Listener(host="192.168.1.20", port=9443, certificate=pi.tls / "pi.crt", key=pi.tls / "pi.key"),
        printers=(PrinterConfig(name="keller", driver="brother_ql", model="QL-800", address="usb://04f9"),),
    )
    pi.write(pi.config, dump_config(config))
    return pi.config.read_bytes()


def assert_own_files(pi: Pi, certificate: Path, key: Path) -> None:
    """In eigen/ wie nach cert --own: dieselben Bytes, Rechte wie für den Dienst."""
    own_crt, own_key = pi.own / "pi.crt", pi.own / "pi.key"
    assert own_crt.read_bytes() == certificate.read_bytes()
    assert own_key.read_bytes() == key.read_bytes()
    if POSIX:
        assert pi.own.stat().st_mode & 0o777 == 0o750
        assert own_crt.stat().st_mode & 0o777 == 0o644
        assert own_key.stat().st_mode & 0o777 == 0o600


@needs_openssl
def test_cert_and_key_go_to_eigen_and_a_new_configuration_points_there(pi, tmp_path):
    certificate, key = home_pair(tmp_path / "home")
    own = ["--cert", certificate.as_posix(), "--key", key.as_posix()]
    result = pi.run("--origin", "https://stowly.home", "--without-brother", *own)
    assert result.returncode == 0, result.stdout + result.stderr
    assert_own_files(pi, certificate, key)
    # Geprüft wird auf Kopien in TMPDIR (cert --own, beide Male); keine bleibt liegen, auch nicht die des Schlüssels.
    assert list(pi.tmp.iterdir()) == []
    https = load_config(pi.config).https
    assert https == Listener("0.0.0.0", 8443, pi.own / "pi.crt", pi.own / "pi.key")
    # Gleich so angelegt: keine .bak, und in tls/ liegt nichts.
    assert not pi.config.with_name("stowly-print.toml.bak").exists() and not pi.tls.exists()
    assert pi.config.read_text(encoding="utf-8").startswith(
        "# Stowly-Druckdienst, angelegt von pi/install.sh."
    )
    output = result.stdout
    assert "\n==> Eigenes Zertifikat prüfen (wie cert --own)\n" in output
    assert f"taugen für HTTPS; sie kommen nach {pi.own.as_posix()}." in output
    assert "    Eigenes Zertifikat liegt in " in output and "(Aussteller Meine Heim-CA, gültig bis " in output
    assert "nutzt es schon." in output and "    Es gilt ab dem nächsten Start des Dienstes.\n" in output
    # Erst geprüft, dann installiert, dann eingespielt, zuletzt der Dienst neu gestartet.
    calls = pi.calls()
    check = next(i for i, call in enumerate(calls) if "cert --own" in call and "--check" in call)
    use = next(i for i, call in enumerate(calls) if call.startswith("venv") and "--no-restart" in call)
    restart = calls.index("systemctl restart stowly-print.service")
    assert check < calls.index(next(call for call in calls if call.startswith("dpkg-query"))) < use < restart
    assert "Token des Druckers" in output


@needs_openssl
def test_with_an_existing_configuration_only_https_moves_to_eigen(pi, tmp_path):
    before = existing_config(pi)
    certificate, key = home_pair(tmp_path / "home")
    own = ["--cert", certificate.as_posix(), "--key", key.as_posix()]
    result = pi.run("--offline", "--without-brother", *own)
    assert result.returncode == 0, result.stdout + result.stderr
    assert_own_files(pi, certificate, key)
    config = load_config(pi.config)
    # host und port bleiben, wie sie waren, Token und Drucker auch.
    assert config.https == Listener("192.168.1.20", 9443, pi.own / "pi.crt", pi.own / "pi.key")
    assert config.token == "t" * 20 and config.printers[0].name == "keller"
    assert pi.config.with_name("stowly-print.toml.bak").read_bytes() == before
    assert (
        "gibt es schon; Token, Ursprünge und Drucker bleiben, [https] nutzt gleich das Zertifikat aus --cert."
        in result.stdout
    )
    assert "die bisherige Konfiguration liegt als stowly-print.toml.bak daneben." in result.stdout
    assert "Token des Druckers" not in result.stdout
    # Derselbe Befehl noch einmal ändert nichts mehr: keine neue .bak, keine Kopie in eigen/.
    switched = pi.config.read_bytes()
    again = pi.run("--offline", "--without-brother", *own)
    assert again.returncode == 0, again.stdout + again.stderr
    assert "nutzt es schon." in again.stdout and pi.config.read_bytes() == switched
    assert pi.config.with_name("stowly-print.toml.bak").read_bytes() == before
    assert sorted(path.name for path in pi.own.iterdir()) == ["pi.crt", "pi.key"]


@needs_openssl
def test_a_key_with_a_password_stops_before_anything_is_overwritten(pi, tmp_path):
    existing_config(pi)
    certificate, key = home_pair(tmp_path / "home", password=b"geheim")
    before = pi.files()
    result = pi.run("--cert", certificate.as_posix(), "--key", key.as_posix())
    assert result.returncode == 1
    assert "cert: Der Schlüssel ist mit Kennwort geschützt" in result.stderr
    assert f"FEHLER: --cert {certificate.as_posix()} und --key {key.as_posix()} taugen nicht für HTTPS" in (
        result.stderr
    )
    assert "Geändert ist nichts." in result.stderr
    assert pi.installed_nothing() and pi.files() == before and not pi.own.exists()


# --- Abbruch mittendrin: der nächste Start -----------------------------------------------------------------------

# Hält beim Ende jedes Aufrufs fest, was auf der Karte steht: etc/ und die eingeschalteten Units, dazu, welche Units
# gerade laufen. Endete install.sh gleich danach (Strg+C, abgerissene SSH-Verbindung, Strom weg), startete der Pi beim
# nächsten Mal damit.
SNAPSHOT = r"""
snapshot() {
  local count folder
  count=$(cat "$FAKE/snapshot-count" 2>/dev/null || echo 0)
  count=$((count + 1))
  echo "$count" >"$FAKE/snapshot-count"
  folder="$FAKE/snapshots/$(printf %04d "$count")"
  mkdir -p "$folder" "$FAKE/enabled" "$FAKE/active"
  printf '%s\n' "$CALL" >"$folder/call"
  cp -r "$STOWLY_PI_ROOT/etc" "$folder/etc"
  cp -r "$FAKE/enabled" "$folder/enabled"
  cp -r "$FAKE/active" "$folder/active"
}
trap snapshot EXIT
"""

# Was davon beim Start zählt: die Units, die ein eigenes WLAN bringen, und ihre Dateien; dazu die Pfad-Unit, mit der
# der Helfer Aufträge der App abholt.
START_UNITS = ("stowly-network.service", "hostapd.service", "dnsmasq.service", "stowly-ap-address.service")
REQUEST_UNIT = "stowly-network-request.path"
OWN_FILES = (
    "stowly-print/access-point.conf",
    "stowly-print/network.conf",
    "hostapd/hostapd.conf",
    "dnsmasq.d/stowly-ap.conf",
    "NetworkManager/conf.d/99-stowly-ap.conf",
    "systemd/system/stowly-ap-address.service",
)


def recorded(name: str, body: str) -> str:
    """Der nachgebildete Befehl ``name``, der nach jedem Aufruf festhält, was auf der Karte steht."""
    return f'CALL="{name} $*"\n{SNAPSHOT.lstrip()}{body.lstrip()}'


def snapshots(pi: Pi) -> list[Path]:
    return sorted((pi.fake / "snapshots").iterdir())


def call_of(snapshot: Path) -> str:
    return (snapshot / "call").read_text(encoding="utf-8").strip()


def card(snapshot: Path) -> tuple:
    counted = (*START_UNITS, REQUEST_UNIT)
    enabled = sorted(path.name for path in (snapshot / "enabled").iterdir() if path.name in counted)
    files = tuple(
        (snapshot / "etc" / name).read_bytes() if (snapshot / "etc" / name).is_file() else None
        for name in OWN_FILES
    )
    return tuple(enabled), files


def pi_to_interrupt(base: Path, before: str) -> Pi:
    """Ein gekoppelter Pi (Zertifikat für seine Adresse im Heimnetz und 10.71.83.1) mit dem WLAN und dem systemctl
    aus ``test_pi_network_scripts.py``. ``before``: „0.7.x“ mit einem eigenen WLAN aus 0.7.x, das gerade läuft,
    „0.7.x von Hand“ ebenso, aber ohne die Kennzeile in hostapd.conf (die Übernahme scheitert), „ohne“ ohne."""
    pi = Pi(base)
    for name in ("ip", "iw", "nmcli", "rfkill"):
        pi.script(pi.bin / name, wlan_scripts.FAKES[name])
    pi.script(pi.bin / "systemctl", recorded("systemctl", wlan_scripts.FAKES["systemctl"]))
    pi.script(pi.prefix / "venv" / "bin" / "python", recorded("venv", VENV_PYTHON))
    existing_config(pi)
    make_certificate(pi.tls / "pi.crt", [PI, OLD_AP])
    pi.write(pi.tls / "pi.key", "(Schlüssel)\n")
    if before != "ohne":
        wlan_scripts.install_07(pi)
    if before == "0.7.x von Hand":
        hostapd = HOSTAPD_07.replace("geschrieben von pi/access-point.sh", "Keller")
        pi.write(pi.root / "etc" / "hostapd" / "hostapd.conf", hostapd)
    return pi


def control(pi: wlan_scripts.Pi) -> network.HelperControl:
    """Die Steuerung des Druckdienstes an diesem Pi: für /v1/health und POST /v1/network."""
    return network.HelperControl(
        request_dir=pi.request.parent, state_file=pi.run_dir / "state.json", address_of=lambda _: None
    )


@dataclass(frozen=True)
class Start:
    """Der nächste Start, als endete install.sh gleich nach ``call``: welches eigene WLAN hochkommt (``network``:
    „neu“, „alt“, „alt ohne DHCP oder Adresse“, „beide“ oder „keins“), was der Helfer meldet (``mode``, None, wenn
    er nicht lief) und beim Start schrieb (``journal``), ob er Aufträge der App abholt (``requests``: die Pfad-Unit
    ist eingeschaltet), ob die App „WLAN des Pi …“ anbietet (``offered``: own_ssid in /v1/health) und der Pi danach
    (``pi``), mit dem eigenen WLAN, das läuft."""

    call: str
    network: str
    mode: NetworkMode | None
    journal: str
    requests: bool
    offered: bool
    pi: wlan_scripts.Pi = field(repr=False)


def next_start(call: str, snapshot: Path, base: Path) -> Start:
    """Strom aus und an im Keller, ohne Heim-WLAN in Reichweite, mit dem, was install.sh bis hierhin auf der Karte
    hinterließ: zuerst der WLAN-Helfer, wenn er eingeschaltet ist, danach, was aus 0.7.x eingeschaltet ist."""
    pi = wlan_scripts.Pi(base)
    etc = pi.root / "etc"
    shutil.copytree(snapshot / "etc", etc, dirs_exist_ok=True)
    enabled = {path.name for path in (snapshot / "enabled").iterdir()}
    for name in enabled:
        pi.write(pi.fake / "enabled" / name, "")
    # 99-stowly-ap.conf aus 0.7.x hält NetworkManager von wlan0 fern; sonst sucht er das Heim-WLAN vergeblich.
    unmanaged = (etc / "NetworkManager" / "conf.d" / "99-stowly-ap.conf").exists()
    pi.write(pi.fake / "nm-wlan0", "unmanaged\n" if unmanaged else "disconnected\n")
    # Die feste Adresse aus 0.7.x kommt womöglich vor dem Helfer; die Reihenfolge der beiden ist nicht festgelegt.
    unit_07 = etc / "systemd" / "system" / "stowly-ap-address.service"
    address = "stowly-ap-address.service" in enabled and unit_07.exists()
    pi.write(pi.fake / "addr-wlan0", f"{OLD_AP}/24\n" if address else "")
    mode, journal = None, ""
    if "stowly-network.service" in enabled:
        result = pi.network("boot")
        assert result.returncode == 0, result.stdout + result.stderr
        mode, journal = pi.state().mode, result.stdout
    new = pi.active("stowly-hostapd.service") and pi.active("stowly-dnsmasq.service")
    # Danach starten hostapd und dnsmasq aus Debian, jeder nur mit seiner Datei aus 0.7.x.
    old = "hostapd.service" in enabled and (etc / "hostapd" / "hostapd.conf").exists()
    dhcp = "dnsmasq.service" in enabled and (etc / "dnsmasq.d" / "stowly-ap.conf").exists()
    for name, starts in (
        ("hostapd.service", old),
        ("dnsmasq.service", dhcp),
        ("stowly-ap-address.service", address),
    ):
        if starts:
            pi.write(pi.fake / "active" / name, "")
    if new:
        found = "beide" if old else "neu"
    elif old:
        found = "alt" if address and dhcp else "alt ohne DHCP oder Adresse"
    else:
        found = "keins"
    offered = control(pi).info().own_ssid is not None
    return Start(call, found, mode, journal, REQUEST_UNIT in enabled, offered, pi)


def interrupted_anywhere(pi: Pi, base: Path) -> tuple[subprocess.CompletedProcess, list[Start]]:
    """install.sh --offline läuft ganz durch. Für jeden Stand der Karte unterwegs folgt dann der nächste Start, als
    endete der Lauf dort."""
    result = pi.run("--offline", "--without-brother")
    starts = []
    last = None
    for snapshot in snapshots(pi):
        now = card(snapshot)
        if now == last:
            continue
        last = now
        starts.append(next_start(call_of(snapshot), snapshot, base / snapshot.name))
    return result, starts


def switch_home_from_the_app(start: Start) -> tuple[network.NetworkAnswer, NetworkInfo]:
    """Nach dem Start in der App „WLAN des Pi …“ → „Heim-WLAN“: Der Druckdienst legt den Auftrag ab (POST
    /v1/network). Ist die Pfad-Unit eingeschaltet, startet sie den Helfer damit; sonst bleibt er liegen. Danach
    „Verbindung prüfen“: was /v1/health meldet."""
    pi = start.pi
    pi.forget_calls()
    steering = control(pi)
    answer = steering.request(NetworkRequest(mode=NetworkMode.HOME))
    if start.requests:
        result = pi.network("request")
        assert result.returncode == 0, result.stdout + result.stderr
    return answer, steering.info()


def requests_wait_for_the_takeover(pi: Pi) -> None:
    """Während install.sh läuft, holt der Helfer keinen Auftrag ab, bevor die Übernahme vorbei ist: Die Pfad-Unit läuft
    erst ab ``systemctl enable --now``, nach access-point.sh --migrate, und bleibt dann an."""
    calls = [call_of(snapshot) for snapshot in snapshots(pi)]
    running = [(snapshot / "active" / REQUEST_UNIT).exists() for snapshot in snapshots(pi)]
    assert True in running, calls
    first = running.index(True)
    assert calls[first] == f"systemctl enable --now {REQUEST_UNIT}", calls[: first + 1]
    assert all(running[first:]), calls
    # Die Übernahme (Übernehmen, Modus speichern, die Units aus 0.7.x abschalten) ist dann vorbei.
    assert not [call for call in calls[first:] if takes_over(call)], calls


def takes_over(call: str) -> bool:
    """Ein Schritt der Übernahme aus 0.7.x (access-point.sh --migrate)."""
    steps = (" -m stowly_print.access_point migrate ", " -m stowly_print.access_point save ")
    return call.startswith("systemctl disable ") or any(step in call for step in steps)


def no_request_is_left_lying(starts: list[Start]) -> None:
    """Wo die App nach dem Start „WLAN des Pi …“ anbietet, holt der Helfer den Auftrag auch ab, denn
    die Pfad-Unit ist dort schon eingeschaltet. Sonst bekäme die App 202, und der Auftrag bliebe liegen, bis ihn ein
    späteres install.sh mitten im Lauf ausführte."""
    assert all(start.requests for start in starts if start.offered), starts


def requests_find_the_own_network_saved(starts: list[Start]) -> None:
    """Wo der Helfer nach dem Start Aufträge abholt, während noch das alte eigene WLAN hochkommt, nennt network.conf
    schon das eigene WLAN. Eine Reichweite aus der App speichert er mit dem Modus von dort; sonst wäre es das
    Heim-WLAN, und die Übernahme behielte es."""
    for start in starts:
        if start.requests and start.network.startswith("alt"):
            assert start.pi.saved().mode is NetworkMode.OWN, start


def test_wherever_install_sh_ends_in_the_takeover_of_0_7_one_own_network_comes_up(tmp_path):
    """Ein Pi aus 0.7.x im Keller, nur mit seinem eigenen WLAN, bekommt install.sh --offline. Endet der Lauf an
    irgendeiner Stelle, kommt beim nächsten Start genau ein eigenes WLAN hoch: das alte samt DHCP und Adresse, bis die
    Übernahme hostapd.service abschaltet, danach das neue. Was der Helfer meldet, stimmt dazu.

    Endete der Lauf mitten in der Übernahme (gleich nach dem Übernehmen; den Modus hat install.sh schon davor
    gespeichert), meldet der Start „Übernahme unterbrochen“, und die Pfad-Unit ist schon eingeschaltet. Ein Wechsel ins
    Heim-WLAN aus der App bekommt 202; der Helfer holt ihn ab und lehnt ihn ab, ohne etwas anzuhalten, und /v1/health
    nennt danach den Grund. Der Auftrag bleibt nicht liegen."""
    pi = pi_to_interrupt(tmp_path / "pi", "0.7.x")
    result, starts = interrupted_anywhere(pi, tmp_path / "start")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Übernommen: „Stowly-Keller“, Kanal 11, Land DE" in result.stdout
    networks = [start.network for start in starts]
    first_new = networks.index("neu") if "neu" in networks else len(networks)
    assert networks == ["alt"] * first_new + ["neu"] * (len(networks) - first_new), starts
    assert 0 < first_new < len(networks), starts
    assert starts[first_new].call == "systemctl disable hostapd.service", starts
    # Bis install.sh den Helfer einschaltet, startet allein das alte eigene WLAN; danach meldet er, was läuft.
    assert starts[0].mode is None and starts[1].call == "systemctl enable stowly-network.service", starts
    assert all(start.mode is NetworkMode.OWN for start in starts[1:]), starts
    requests_wait_for_the_takeover(pi)
    no_request_is_left_lying(starts)
    requests_find_the_own_network_saved(starts)

    unfinished = [start for start in starts if "(Übernahme unterbrochen)" in start.journal]
    assert [start.call.split()[4] for start in unfinished] == ["migrate"], starts
    for start in unfinished:
        assert (start.network, start.requests, start.offered) == ("alt", True, True), start
        answer, info = switch_home_from_the_app(start)
        assert answer.placed and answer.info.switching, start  # „Der Pi wechselt jetzt ins Heim-WLAN …“
        assert not start.pi.request.exists(), start
        assert (info.mode, info.switching, info.error) == (
            NetworkMode.OWN,
            False,
            network.ERRORS["takeover_unfinished"],
        ), start
        assert start.pi.active("hostapd.service") and start.pi.address() == f"{OLD_AP}/24", start
        assert not any(call.startswith("systemctl stop") for call in start.pi.calls()), start


@pytest.mark.parametrize(
    ("before", "comes_up", "mode"),
    [("ohne", "keins", NetworkMode.HOME), ("0.7.x von Hand", "alt", NetworkMode.OWN)],
    ids=["ohne-eigenes-wlan", "uebernahme-scheitert"],
)
def test_wherever_install_sh_ends_without_a_takeover_the_pi_starts_as_before(
    tmp_path, before, comes_up, mode
):
    """Ohne eigenes WLAN bleibt der Pi beim nächsten Start im Heim-WLAN; network.conf legt install.sh dann nicht an.
    Scheitert die Übernahme (hostapd.conf von Hand ohne die Kennzeile von 0.7.x), kommt das alte eigene WLAN wie
    bisher, und der Helfer meldet es."""
    pi = pi_to_interrupt(tmp_path / "pi", before)
    result, starts = interrupted_anywhere(pi, tmp_path / "start")
    assert result.returncode == 0, result.stdout + result.stderr
    assert {start.network for start in starts} == {comes_up}, starts
    assert starts[0].mode is None and {start.mode for start in starts[1:]} == {mode}, starts
    requests_wait_for_the_takeover(pi)
    no_request_is_left_lying(starts)
    requests_find_the_own_network_saved(starts)
    assert (pi.etc / "network.conf").exists() is (before != "ohne")


# --- Der Modus des eigenen WLANs aus 0.7.x vor der Übernahme ---------------------------------------------------------

MIGRATE = " -m stowly_print.access_point migrate "


def card_now(pi: Pi | wlan_scripts.Pi, folder: Path) -> Path:
    """Was jetzt auf der Karte steht, wie ein Stand aus ``snapshots``: etc/ und die eingeschalteten Units."""
    shutil.copytree(pi.root / "etc", folder / "etc")
    shutil.copytree(pi.fake / "enabled", folder / "enabled")
    return folder


def install_again(start: Start, base: Path) -> tuple[Pi, subprocess.CompletedProcess]:
    """install.sh --offline noch einmal, auf dem Pi nach diesem Start: mit seiner Karte, dem Inhalt von /run, den Units,
    die eingeschaltet sind und laufen (die Pfad-Unit läuft, wenn sie eingeschaltet ist), und dem WLAN, das läuft."""
    pi = Pi(base)
    for name in ("ip", "iw", "nmcli", "rfkill"):
        pi.script(pi.bin / name, wlan_scripts.FAKES[name])
    pi.script(pi.bin / "systemctl", wlan_scripts.FAKES["systemctl"])
    for folder in ("etc", "run"):
        shutil.copytree(start.pi.root / folder, pi.root / folder, dirs_exist_ok=True)
    for folder in ("enabled", "active"):
        shutil.copytree(start.pi.fake / folder, pi.fake / folder, dirs_exist_ok=True)
    for name in ("addr-wlan0", "nm-wlan0", "txpower"):
        if (start.pi.fake / name).exists():
            shutil.copy(start.pi.fake / name, pi.fake / name)
    if start.requests:
        pi.write(pi.fake / "active" / REQUEST_UNIT, "")
    return pi, pi.run("--offline", "--without-brother")


@pytest.mark.parametrize(
    "rest", ["install.sh", "access-point.sh"], ids=["mit-install-sh", "mit-access-point-sh"]
)
def test_a_power_from_the_app_during_an_unfinished_takeover_keeps_the_own_network(tmp_path, rest):
    """Endet install.sh gleich nach dem Übernehmen (README, U5b), holt der Helfer nach dem Neustart Aufträge ab. Stellt
    die App dort die Reichweite auf „gering“, speichert er sie mit dem Modus aus network.conf. Den hat install.sh
    schon vor der Pfad-Unit auf das eigene WLAN gesetzt. Fehlte die Datei, wäre es das Heim-WLAN: Die Übernahme
    behielte es, und der Pi startete danach im Keller ohne eigenes WLAN. Bringt ein neuer Lauf von install.sh (oder
    access-point.sh --migrate) die Übernahme zu Ende, kommt beim nächsten Start das neue eigene WLAN, mit der
    Reichweite aus der App."""
    pi = pi_to_interrupt(tmp_path / "pi", "0.7.x")
    first = pi.run("--offline", "--without-brother")
    assert first.returncode == 0, first.stdout + first.stderr
    taken_over = next(snapshot for snapshot in snapshots(pi) if MIGRATE in call_of(snapshot))
    start = next_start(call_of(taken_over), taken_over, tmp_path / "start")
    assert "(Übernahme unterbrochen)" in start.journal, start
    assert (start.network, start.requests, start.offered) == ("alt", True, True), start

    answer = control(start.pi).request(NetworkRequest(power=RadioPower.LOW))
    assert answer.placed and not answer.info.switching  # „Der Pi stellt die Reichweite auf „gering“.“
    helper = start.pi.network("request")
    assert helper.returncode == 0, helper.stdout + helper.stderr
    assert start.pi.saved() == access_point.Saved(NetworkMode.OWN, RadioPower.LOW)
    info = control(start.pi).info()
    assert (info.mode, info.power, info.persistent, info.error) == (
        NetworkMode.OWN,
        RadioPower.LOW,
        True,
        None,
    )

    if rest == "install.sh":
        done, result = install_again(start, tmp_path / "again")
    else:
        done, result = start.pi, start.pi.access_point("--migrate", "--yes")
    assert result.returncode == 0, result.stdout + result.stderr
    after = next_start("Strom aus und an", card_now(done, tmp_path / "card"), tmp_path / "after")
    assert (after.network, after.mode) == ("neu", NetworkMode.OWN), after
    assert "Beim Start: eigenes WLAN.\n" in after.journal
    state = after.pi.state()
    assert (state.power, state.txpower, state.persistent) == (RadioPower.LOW, "6.00", True)


def test_while_the_own_network_of_0_7_starts_by_itself_install_sh_saves_it_keeping_the_power(tmp_path):
    """Steht in network.conf das Heim-WLAN, solange das eigene WLAN aus 0.7.x noch von selbst startet (etwa nach einer
    Reichweite per SSH mit network.sh power, nach einem Abbruch noch vor dem Übernehmen), setzt install.sh den Modus
    trotzdem auf das eigene WLAN; die Reichweite bleibt. Nach der Übernahme startet der Pi so im eigenen WLAN."""
    pi = pi_to_interrupt(tmp_path / "pi", "0.7.x")
    saved = pi.etc / "network.conf"
    pi.write(saved, access_point.saved_text(access_point.Saved(NetworkMode.HOME, RadioPower.LOW)))
    result = pi.run("--offline", "--without-brother")
    assert result.returncode == 0, result.stdout + result.stderr
    assert access_point.read_saved(saved) == access_point.Saved(NetworkMode.OWN, RadioPower.LOW)


def test_after_the_takeover_install_sh_keeps_the_saved_mode(tmp_path):
    """Nach der Übernahme ist hostapd.service aus 0.7.x aus. Dann gilt, was network.conf sagt, auch das Heim-WLAN aus
    der App; ein neuer Lauf von install.sh räumt nur noch die Reste aus 0.7.x weg."""
    pi = pi_to_interrupt(tmp_path / "pi", "0.7.x")
    first = pi.run("--offline", "--without-brother")
    assert first.returncode == 0, first.stdout + first.stderr
    assert not (pi.fake / "enabled" / "hostapd.service").exists()
    # Strom aus und an, dann in der App aufs Heim-WLAN und eine andere Reichweite.
    for name in ("hostapd.service", "dnsmasq.service", "stowly-ap-address.service"):
        (pi.fake / "active" / name).unlink(missing_ok=True)
    saved = pi.etc / "network.conf"
    home = access_point.saved_text(access_point.Saved(NetworkMode.HOME, RadioPower.MEDIUM))
    pi.write(saved, home)
    again = pi.run("--offline", "--without-brother")
    assert again.returncode == 0, again.stdout + again.stderr
    assert saved.read_text(encoding="utf-8") == home
    assert not (pi.root / "etc" / "dnsmasq.d" / "stowly-ap.conf").exists()


def test_if_network_conf_cannot_be_written_install_sh_stops_before_the_takeover(tmp_path):
    """Lässt sich network.conf nicht schreiben, hält install.sh mit einem Fehler an, bevor es die Pfad-Unit einschaltet
    und übernimmt. Beim nächsten Start kommt das alte eigene WLAN wie bisher; die App bietet kein Umschalten an, und
    kein Auftrag wird abgeholt."""
    pi = pi_to_interrupt(tmp_path / "pi", "0.7.x")
    (pi.etc / "network.conf").mkdir()
    result = pi.run("--offline", "--without-brother")
    assert result.returncode == 1
    assert "FEHLER: Der Modus des eigenen WLANs ließ sich nicht speichern (Meldung oben)." in result.stderr
    calls = pi.calls()
    assert f"systemctl enable {REQUEST_UNIT}" not in calls
    assert not any(MIGRATE in call or call.startswith("systemctl disable ") for call in calls), calls
    assert not (pi.etc / "access-point.conf").exists()
    last = snapshots(pi)[-1]
    start = next_start(call_of(last), last, tmp_path / "start")
    found = (start.network, start.mode, start.requests, start.offered)
    assert found == ("alt", NetworkMode.OWN, False, False), start


# --- Ein Auftrag, den niemand abholte --------------------------------------------------------------------------------

# Startet die Pfad-Unit, während ein Auftrag liegt, holt der Helfer ihn sofort ab (PathExists=). Läuft sie schon, hat
# er das längst getan.
STARTS_THE_HELPER = r"""
request="$STOWLY_PI_ROOT/run/stowly-print/network-request"
if [ "$*" = "enable --now stowly-network-request.path" ] && [ -e "$request" ] \
  && [ ! -e "$FAKE/active/stowly-network-request.path" ]; then
  cp "$request" "$FAKE/taken-by-the-helper"
fi
"""


@pytest.mark.parametrize("running", [False, True], ids=["pfad-unit-aus", "pfad-unit-laeuft"])
def test_install_sh_discards_a_request_nobody_took_before_it_starts_the_path_unit(pi, running):
    """Lief die Pfad-Unit nicht, liegt womöglich noch ein Auftrag der App. install.sh verwirft ihn,
    bevor es sie mit --now startet; sonst führte der Helfer ihn mitten in diesem Lauf aus, und eine SSH-Verbindung
    über das WLAN, das dabei geht, risse ab. Läuft sie schon, holt der Helfer ihn selbst ab; dann bleibt er."""
    request = pi.root / "run" / "stowly-print" / network.REQUEST_NAME
    pi.write(request, "mode=home\n")
    if running:
        pi.write(pi.fake / "active" / REQUEST_UNIT, "")
    pi.script(pi.bin / "systemctl", STARTS_THE_HELPER + FAKES["systemctl"])
    result = pi.run("--offline", "--without-brother")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (pi.fake / "taken-by-the-helper").exists()
    discarded = "den der WLAN-Helfer nicht abgeholt hatte, ist verworfen;"
    assert request.exists() is running
    assert (discarded in result.stdout) is not running
    assert f"systemctl enable --now {REQUEST_UNIT}" in pi.calls()
