"""Der WLAN-Helfer und das Einrichten des eigenen WLANs als Skripte (pi/network.sh, pi/access-point.sh, die
Units; seit 0.8.0, docs/plan-0.8.md, Teil 4; Einrichten auf Auftrag und Rettungsdatei seit 0.9.0,
docs/plan-0.9.md, Teil 2).

Die Skripte laufen hier wirklich unter bash, mit einem Wurzelverzeichnis unter ``tmp_path``
(``STOWLY_PI_ROOT``) und nachgebildeten Befehlen vorn im PATH: ``systemctl``, ``nmcli``, ``nm-online``,
``iw``, ``ip``, ``mount``, ``sync``, ``rfkill``, ``id``, ``systemd-run``, ``hostapd`` und ``dnsmasq``. Sie
spielen ein WLAN, das sich umschalten lässt, und schreiben jeden Aufruf mit. Das Python des venv ist das Python
der Tests mit dem Druckdienst aus dem Checkout. Zeiten sind kurz (``STOWLY_NETWORK_*``).

Ohne bash (Windows ohne Git for Windows) werden diese Tests übersprungen. Unter Git Bash fehlen Verweise und
Dateirechte wie am Pi; die Tests dazu laufen nur unter POSIX.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import logging
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from print_support import make_service
from starlette.testclient import TestClient
from wlan_support import HOSTAPD_07, OLD_AP, PI, address_unit_07, make_certificate, undeletable

from stowly_print import access_point, network
from stowly_print.http import TokenAuthorizer, create_app
from stowly_print.model import NetworkMode, NetworkSetup, RadioPower

PRINT_DIR = Path(__file__).resolve().parents[1]
PI_DIR = PRINT_DIR.parent / "pi"
PASSWORD = "geheim-und-lang-genug"
NEW_PASSWORD = "neu-und-auch-lang"
POSIX = os.name == "posix"


def find_bash() -> str | None:
    found = shutil.which("bash")
    if found and os.name == "nt" and "system32" in found.lower():
        return None  # der Starter von WSL, kein Git Bash
    return found


BASH = find_bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="kein bash gefunden (unter Windows: Git for Windows)")

# --- Nachgebildete Befehle -------------------------------------------------------------------------------------

FAKES = {
    "systemctl": r"""
echo "systemctl $*" >>"$FAKE/calls"
now=0
args=()
for a in "$@"; do
  case "$a" in
    --now) now=1 ;;
    --quiet | -q | --no-pager | --no-block) ;;
    *) args+=("$a") ;;
  esac
done
command=${args[0]:-}
units=("${args[@]:1}")
mkdir -p "$FAKE/active" "$FAKE/failed" "$FAKE/enabled"
case "$command" in
  is-active) for u in "${units[@]}"; do [ -e "$FAKE/active/$u" ] || exit 3; done ;;
  is-failed) for u in "${units[@]}"; do [ -e "$FAKE/failed/$u" ] || exit 1; done ;;
  is-enabled) for u in "${units[@]}"; do [ -e "$FAKE/enabled/$u" ] || exit 1; done ;;
  start | restart)
    rc=0
    for u in "${units[@]}"; do
      if [ -e "$FAKE/fail-start/$u" ]; then
        rm -f "$FAKE/active/$u"; touch "$FAKE/failed/$u"; rc=1
      else
        rm -f "$FAKE/failed/$u"; touch "$FAKE/active/$u"
        # ExecStartPost von stowly-hostapd.service
        if [ "$u" = stowly-hostapd.service ]; then
          bash "$STOWLY_PI_ROOT/opt/stowly-print/pi/network.sh" txpower >>"$FAKE/txpower-hook" 2>&1 || true
        fi
      fi
    done
    exit "$rc"
    ;;
  stop)
    for u in "${units[@]}"; do
      rm -f "$FAKE/active/$u"
      # BindsTo=: dnsmasq geht mit hostapd.
      if [ "$u" = stowly-hostapd.service ]; then rm -f "$FAKE/active/stowly-dnsmasq.service"; fi
    done
    ;;
  reset-failed) for u in "${units[@]}"; do rm -f "$FAKE/failed/$u"; done ;;
  enable) for u in "${units[@]}"; do touch "$FAKE/enabled/$u"; [ "$now" -eq 0 ] || touch "$FAKE/active/$u"; done ;;
  disable) for u in "${units[@]}"; do rm -f "$FAKE/enabled/$u"; [ "$now" -eq 0 ] || rm -f "$FAKE/active/$u"; done ;;
esac
exit 0
""",
    "nmcli": r"""
echo "nmcli $*" >>"$FAKE/calls"
[ ! -e "$FAKE/timed" ] || echo "${EPOCHREALTIME:-$(date +%s.%N)} nmcli $*" >>"$FAKE/times"
state="$FAKE/nm-wlan0"
[ -f "$state" ] || echo connected >"$state"
# Streng wie NetworkManager.conf(5): Nennt [keyfile] unmanaged-devices wlan0, ist es strikt unmanaged; „managed
# yes" und „device connect" heben das nicht auf. Gelesen wird /run/NetworkManager/conf.d vor
# /etc/NetworkManager/conf.d (eine gleichnamige Datei unter /etc verdeckt die unter /run), je Ordner nach dem
# Namen; „=" setzt die Liste, „+=" und „-=" ändern die bisher gelesene.
strict() {
  local run="$STOWLY_PI_ROOT/run/NetworkManager/conf.d" etc="$STOWLY_PI_ROOT/etc/NetworkManager/conf.d" f files=()
  for f in "$run"/*.conf; do [ -f "$f" ] && [ ! -e "$etc/${f##*/}" ] && files+=("$f"); done
  for f in "$etc"/*.conf; do [ -f "$f" ] && files+=("$f"); done
  [ "${#files[@]}" -gt 0 ] || return 1
  awk '
    FNR == 1 { section = "" }
    /^\[/ { section = $0; next }
    section == "[keyfile]" && /^unmanaged-devices[+-]?=/ {
      op = substr($0, 18, 1)
      value = $0
      sub(/^unmanaged-devices[+-]?=/, "", value)
      n = split(value, items, /[,;]/)
      if (op == "=") split("", list)
      for (i = 1; i <= n; i++) {
        if (op == "-") delete list[items[i]]
        else if (items[i] != "") list[items[i]] = 1
      }
    }
    END { exit !("interface-name:wlan0" in list) }
  ' "${files[@]}"
}
wait=0
while [ "${1:-}" = --wait ] || [ "${1:-}" = -w ]; do wait=$2; shift 2; done
case "$*" in
  "-t -f DEVICE,TYPE,STATE device")
    if strict; then echo "wlan0:wifi:unmanaged"; else echo "wlan0:wifi:$(cat "$state")"; fi
    if [ -f "$FAKE/nm-eth0" ]; then echo "eth0:ethernet:$(cat "$FAKE/nm-eth0")"; fi
    echo "lo:loopback:connected (externally)"
    ;;
  "general reload conf") if strict; then echo unmanaged >"$state"; fi ;;
  "device set wlan0 managed no") echo unmanaged >"$state" ;;
  "device set wlan0 managed yes" | "device connect wlan0")
    if strict; then
      echo unmanaged >"$state"
      if [ "$1" = device ] && [ "$2" = connect ]; then exit 4; fi
    elif [ -e "$FAKE/home-fails" ]; then
      echo disconnected >"$state"
      if [ "$1" = device ] && [ "$2" = connect ]; then
        # Hängt die Aktivierung (etwa an DHCP), wartet nmcli die ganze Zeit, die --wait erlaubt.
        [ ! -e "$FAKE/home-hangs" ] || sleep "$wait"
        exit 4
      fi
    else
      echo connected >"$state"
    fi
    ;;
esac
exit 0
""",
    # Kehrt zurück, wenn NetworkManager mit seinem Start fertig ist. Was er bis dahin noch einrichtet (etwa DHCP
    # am Kabel), liegt in after-nm-online/ bereit.
    "nm-online": r"""
echo "nm-online $*" >>"$FAKE/calls"
if [ -d "$FAKE/after-nm-online" ]; then cp "$FAKE/after-nm-online/"* "$FAKE/"; fi
[ ! -e "$FAKE/nm-online-fails" ] || exit 1
exit 0
""",
    "iw": r"""
echo "iw $*" >>"$FAKE/calls"
case "$*" in
  "dev wlan0 info")
    echo "Interface wlan0"
    if [ -e "$FAKE/active/stowly-hostapd.service" ] || [ -e "$FAKE/active/hostapd.service" ]; then
      printf '\ttype AP\n'
    else
      printf '\ttype managed\n'
    fi
    printf '\ttxpower %s dBm\n' "$(cat "$FAKE/txpower" 2>/dev/null || echo 31.00)"
    ;;
  "dev wlan0 set txpower auto") [ ! -e "$FAKE/iw-fails" ] || exit 1; echo 31.00 >"$FAKE/txpower" ;;
  "dev wlan0 set txpower fixed 1200") [ ! -e "$FAKE/iw-fails" ] || exit 1; echo 12.00 >"$FAKE/txpower" ;;
  "dev wlan0 set txpower fixed 600") [ ! -e "$FAKE/iw-fails" ] || exit 1; echo 6.00 >"$FAKE/txpower" ;;
  *) exit 1 ;;
esac
""",
    "ip": r"""
echo "ip $*" >>"$FAKE/calls"
[ ! -e "$FAKE/timed" ] || echo "${EPOCHREALTIME:-$(date +%s.%N)} ip $*" >>"$FAKE/times"
own="$FAKE/addr-wlan0"
entry() {
  if [ -n "$2" ]; then
    printf ',{"ifname":"%s","addr_info":[{"family":"inet","local":"%s","prefixlen":%s}]}' "$1" "${2%/*}" "${2#*/}"
  else
    printf ',{"ifname":"%s","addr_info":[]}' "$1"
  fi
}
case "$*" in
  "-j -4 address")
    printf '[{"ifname":"lo","addr_info":[{"family":"inet","local":"127.0.0.1","prefixlen":8}]}'
    entry wlan0 "$(cat "$own" 2>/dev/null)"
    if [ -f "$FAKE/addr-eth0" ]; then entry eth0 "$(cat "$FAKE/addr-eth0")"; fi
    printf ']\n'
    ;;
  "-4 -o address show dev wlan0")
    if [ -s "$own" ]; then
      printf '3: wlan0    inet %s brd 0.0.0.0 scope global wlan0\\       valid_lft forever\n' "$(cat "$own")"
    fi
    ;;
  "address flush dev wlan0") rm -f "$own" ;;
  "address add "*" dev wlan0" | "address replace "*" dev wlan0") echo "$3" >"$own" ;;
  "link set wlan0 up" | "link show wlan0") ;;
  *) exit 1 ;;
esac
""",
    # Zeigt das Overlay noch eine Datei der Karte, die dort inzwischen ersetzt oder gelöscht ist, hält es sie offen: Dann
    # macht der Kernel die Karte nicht wieder nur lesbar („busy“).
    "mount": r"""
echo "mount $*" >>"$FAKE/calls"
[ ! -e "$FAKE/mount-fails" ] || exit 32
card="$STOWLY_PI_ROOT/media/root-ro"
[ "$3" = "$card" ] || exit 0
for file in stowly-print/network.conf stowly-print/access-point.conf hostapd/hostapd.conf; do
  view="$STOWLY_PI_ROOT/etc/$file"
  shown="$FAKE/shown-${file##*/}"
  if [ "$2" = remount,rw ]; then
    /bin/rm -f "$shown"
    if [ -f "$view" ] && cmp -s "$view" "$card/etc/$file"; then cksum <"$view" >"$shown"; fi
  elif [ -f "$shown" ] && [ -f "$view" ] && [ "$(cksum <"$view")" = "$(cat "$shown")" ]; then
    cmp -s "$view" "$card/etc/$file" && continue
    echo "mount: $card: mount point is busy." >&2
    exit 32
  fi
done
exit 0
""",
    "sync": 'echo "sync $*" >>"$FAKE/calls"\n',
    "rfkill": 'echo "rfkill $*" >>"$FAKE/calls"\n',
    "id": (
        'if [ "${1:-}" = -u ] && [ -n "${2:-}" ]; then echo "${FAKE_OWNER_UID:-0}"\n'
        'elif [ "${1:-}" = -u ]; then echo "${FAKE_UID:-0}"\nelse echo "uid=0(root)"; fi\n'
    ),
    "systemd-run": (
        'echo "systemd-run $*" >>"$FAKE/calls"\n'
        'while [ $# -gt 0 ] && [ "${1#-}" != "$1" ]; do shift; done\nexec "$@"\n'
    ),
    "hostapd": 'echo "hostapd $*" >>"$FAKE/calls"\n',
    "dnsmasq": 'echo "dnsmasq $*" >>"$FAKE/calls"\n[ ! -e "$FAKE/dnsmasq-test-fails" ] || exit 1\n',
}


class Pi:
    """Ein Pi im Kleinen: Wurzelverzeichnis, nachgebildete Befehle, Skripte und Python des venv."""

    def __init__(self, base: Path) -> None:
        self.root = base / "root"
        self.fake = base / "fake"
        self.bin = base / "bin"
        for folder in (self.fake, self.bin):
            folder.mkdir(parents=True)
        self.prefix = self.root / "opt" / "stowly-print"
        (self.prefix / "pi").mkdir(parents=True)
        for name in ("network.sh", "access-point.sh"):
            shutil.copy(PI_DIR / name, self.prefix / "pi" / name)
        for name in (
            "stowly-network.service",
            "stowly-network-request.path",
            "stowly-network-request.service",
            "stowly-hostapd.service",
            "stowly-dnsmasq.service",
        ):
            unit = self.root / "etc" / "systemd" / "system" / name
            unit.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(PI_DIR / name, unit)
        self.python = self.prefix / "venv" / "bin" / "python"
        self.python.parent.mkdir(parents=True)
        self.python.write_bytes(
            (
                "#!/usr/bin/env bash\n"
                'echo "python ${*:4}" >>"$FAKE/calls"\n'  # ab dem Unterbefehl von stowly_print.access_point
                f"export PYTHONPATH={shlex.quote(PRINT_DIR.as_posix())}\n"
                f"{shlex.quote(Path(sys.executable).as_posix())} \"$@\" | tr -d '\\r'\n"
                'exit "${PIPESTATUS[0]}"\n'
            ).encode()
        )
        self.python.chmod(0o755)
        for name, body in FAKES.items():
            self.command(name, body)
        self.etc = self.root / "etc" / "stowly-print"
        self.etc.mkdir(parents=True)
        self.run_dir = self.root / "run" / "stowly-network"
        self.request = self.root / "run" / "stowly-print" / network.REQUEST_NAME
        self.request.parent.mkdir(parents=True)
        self.write(self.root / "proc" / "mounts", "/dev/mmcblk0p2 / ext4 rw,noatime 0 0\n")
        self.write(self.root / "proc" / "sys" / "net" / "ipv4" / "ip_forward", "1\n")
        (self.root / "sys" / "class" / "net" / "wlan0").mkdir(parents=True)
        # Im Heim-WLAN hat wlan0 die Adresse vom Router.
        self.write(self.fake / "addr-wlan0", f"{PI}/24\n")
        self.owner = os.getuid() if hasattr(os, "getuid") else 0

    @staticmethod
    def write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def command(self, name: str, body: str) -> None:
        """Legt einen nachgebildeten Befehl vorn in den PATH."""
        (self.bin / name).write_bytes(f"#!/usr/bin/env bash\n{body.lstrip()}".encode())
        (self.bin / name).chmod(0o755)

    # --- Lauf ----------------------------------------------------------------------------------------------------

    def run(self, script: str, *arguments: str, stdin: str = "", **env: str) -> subprocess.CompletedProcess:
        assert BASH is not None
        environment = {
            **os.environ,
            "PATH": os.pathsep.join([str(self.bin), str(Path(BASH).parent), os.environ.get("PATH", "")]),
            "STOWLY_PI_ROOT": self.root.as_posix(),
            "FAKE": self.fake.as_posix(),
            "FAKE_OWNER_UID": str(self.owner),
            "STOWLY_NETWORK_OWN_TIMEOUT": "1",
            "STOWLY_NETWORK_HOME_TIMEOUT": "1",
            "STOWLY_NETWORK_SETTLE": "0",
            "STOWLY_NETWORK_POLL": "0.1",
            "STOWLY_NETWORK_LOCK_WAIT": "3",
            "STOWLY_NETWORK_RELEASE_TIMEOUT": "0",
            "STOWLY_NETWORK_IFACE_WAIT": "0",
            "PYTHONIOENCODING": "utf-8",
            **env,
        }
        result = subprocess.run(
            [BASH, str(self.prefix / "pi" / script), *arguments],
            input=stdin.encode(),
            env=environment,
            capture_output=True,
            timeout=180,
            check=False,
        )
        return subprocess.CompletedProcess(
            result.args, result.returncode, result.stdout.decode("utf-8"), result.stderr.decode("utf-8")
        )

    def network(self, *arguments: str, **env: str) -> subprocess.CompletedProcess:
        return self.run("network.sh", *arguments, **env)

    def access_point(self, *arguments: str, **env: str) -> subprocess.CompletedProcess:
        return self.run("access-point.sh", *arguments, **env)

    def place(self, data: bytes) -> subprocess.CompletedProcess:
        """Der Druckdienst legt einen Auftrag ab, die Pfad-Unit startet den Helfer."""
        self.request.write_bytes(data)
        return self.network("request")

    # --- Zustand ---------------------------------------------------------------------------------------------------

    def set_up(self, **changes) -> None:
        values = {"ssid": "Stowly-Keller", "password": PASSWORD}
        values.update(changes)
        self.write(self.etc / "access-point.conf", access_point.setup_text(access_point.Setup(**values)))

    def save(self, mode: str, power: str = "normal", path: Path | None = None) -> None:
        saved = access_point.Saved(NetworkMode(mode), RadioPower(power))
        self.write(path or self.etc / "network.conf", access_point.saved_text(saved))

    def saved(self, path: Path | None = None) -> access_point.Saved:
        return access_point.read_saved(path or self.etc / "network.conf")

    def state(self) -> network.HelperState:
        return network.parse_state(json.loads((self.run_dir / "state.json").read_text(encoding="ascii")))

    def info(self):
        return network.HelperControl(
            request_dir=self.request.parent, state_file=self.run_dir / "state.json", address_of=lambda _: None
        ).info()

    def calls(self) -> list[str]:
        path = self.fake / "calls"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def forget_calls(self) -> None:
        (self.fake / "calls").unlink(missing_ok=True)

    def active(self, unit: str) -> bool:
        return (self.fake / "active" / unit).exists()

    def address(self) -> str | None:
        path = self.fake / "addr-wlan0"
        return path.read_text(encoding="utf-8").strip() if path.exists() else None

    def fail(self, what: str) -> None:
        """Lässt etwas scheitern: home-fails, iw-fails, mount-fails, fail-start/UNIT."""
        self.write(self.fake / what, "")

    def heal(self, what: str) -> None:
        (self.fake / what).unlink()

    def reboot(self) -> None:
        """Strom aus und an: /run ist leer, kein Dienst läuft, NetworkManager verbindet wlan0."""
        shutil.rmtree(self.root / "run")
        self.request.parent.mkdir(parents=True)
        shutil.rmtree(self.fake / "active", ignore_errors=True)
        self.write(self.fake / "nm-wlan0", "connected\n")
        self.write(self.fake / "addr-wlan0", f"{PI}/24\n")

    def overlay(self) -> Path:
        """Schreibschutz wie mit overlayroot: Die Karte liegt nur lesbar unter /media/root-ro."""
        self.write(
            self.root / "proc" / "mounts",
            "overlayroot / overlay rw,relatime,lowerdir=/media/root-ro,upperdir=/media/root-rw/overlay 0 0\n"
            "/dev/mmcblk0p2 /media/root-ro ext4 ro,relatime 0 0\n",
        )
        lower = self.root / "media" / "root-ro" / "etc" / "stowly-print"
        lower.mkdir(parents=True)
        return lower / "network.conf"


@pytest.fixture
def pi(tmp_path) -> Pi:
    return Pi(tmp_path)


def started(pi: Pi, unit: str) -> bool:
    return any(re.fullmatch(rf"systemctl (re)?start .*\b{re.escape(unit)}\b.*", call) for call in pi.calls())


def assert_ok(result: subprocess.CompletedProcess) -> None:
    assert result.returncode == 0, result.stdout + result.stderr


# --- Statisch ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["network.sh", "access-point.sh", "install.sh", "overlay.sh"])
def test_the_scripts_are_valid_bash(name):
    assert BASH is not None
    result = subprocess.run([BASH, "-n", str(PI_DIR / name)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def unit(name: str) -> str:
    return (PI_DIR / name).read_text(encoding="utf-8")


def test_hostapd_and_dnsmasq_never_start_by_themselves():
    for name in ("stowly-hostapd.service", "stowly-dnsmasq.service"):
        assert "[Install]" not in unit(name), name
        assert "ConditionPathExists=/run/stowly-network/" in unit(name)
    dnsmasq = unit("stowly-dnsmasq.service")
    assert "BindsTo=stowly-hostapd.service" in dnsmasq
    assert "--conf-file=/run/stowly-network/dnsmasq.conf" in dnsmasq
    hostapd = unit("stowly-hostapd.service")
    assert "ExecStartPost=-/bin/bash /opt/stowly-print/pi/network.sh txpower" in hostapd
    assert "/run/stowly-network/hostapd.conf" in hostapd


def test_the_helper_runs_at_boot_and_on_request():
    boot = unit("stowly-network.service")
    assert "ExecStart=/bin/bash /opt/stowly-print/pi/network.sh boot" in boot
    assert "After=NetworkManager.service" in boot and "WantedBy=multi-user.target" in boot
    path = unit("stowly-network-request.path")
    assert f"PathExists={network.REQUEST_DIR.as_posix()}/{network.REQUEST_NAME}" in path
    request = unit("stowly-network-request.service")
    assert "ExecStart=/bin/bash /opt/stowly-print/pi/network.sh request" in request
    assert "StartLimitIntervalSec=0" in request and "After=stowly-network.service" in request
    assert network.HELPER_UNIT.name == "stowly-network-request.path"
    assert network.STATE_DIR == access_point.RUN_DIR


def test_the_print_service_only_gets_its_runtime_directory():
    service = unit("stowly-print.service")
    for line in (
        "User=stowly-print",
        "NoNewPrivileges=yes",
        "ProtectSystem=strict",
        "ProtectHome=yes",
        "RuntimeDirectory=stowly-print",
        "RuntimeDirectoryMode=0755",
        "RuntimeDirectoryPreserve=yes",
    ):
        assert line in service.splitlines(), line
    settings = [line for line in service.splitlines() if not line.startswith("#")]
    assert not any("sudo" in line or "Capability" in line for line in settings)


def test_the_times_of_the_self_check():
    script = (PI_DIR / "network.sh").read_text(encoding="utf-8")
    assert 'OWN_TIMEOUT=$(number "${STOWLY_NETWORK_OWN_TIMEOUT:-}" 60)' in script
    assert 'HOME_TIMEOUT=$(number "${STOWLY_NETWORK_HOME_TIMEOUT:-}" 120)' in script
    assert 'SETTLE=$(number "${STOWLY_NETWORK_SETTLE:-}" 3)' in script


def test_install_sh_brings_the_helper():
    script = (PI_DIR / "install.sh").read_text(encoding="utf-8")
    assert re.search(r"^  hostapd dnsmasq iw overlayroot$", script, re.MULTILINE)
    for name in ("stowly-network.service", "stowly-network-request.path", "stowly-hostapd.service"):
        assert name in script

    # Der Helfer ist schon vor der Übernahme aus 0.7.x eingeschaltet: Endet install.sh dort mittendrin, kommt beim
    # nächsten Start trotzdem ein eigenes WLAN. Die Pfad-Unit ebenso, damit der Helfer nach so
    # einem Start Aufträge abholt, statt sie liegen zu lassen; starten tut install.sh sie aber erst nach der
    # Übernahme, damit kein Auftrag dazwischenkommt.
    def line(command: str) -> int:
        found = re.search(rf"^{re.escape(command)}$", script, re.MULTILINE)
        assert found, command
        return found.start()

    migrate = script.index('bash "$PREFIX/pi/access-point.sh" --migrate --yes')
    assert line("systemctl enable stowly-network.service") < migrate
    assert line("systemctl enable stowly-network-request.path") < migrate
    assert migrate < line("systemctl enable --now stowly-network-request.path")
    # Davor nennt network.conf schon das eigene WLAN aus 0.7.x: Eine Reichweite aus der App nach einem Abbruch
    # speicherte der Helfer sonst mit dem Heim-WLAN, und die Übernahme behielte es.
    saved = script.index('-m stowly_print.access_point save "$NETWORK_SAVED" --mode own')
    assert line("systemctl enable stowly-network.service") < saved
    assert saved < line("systemctl enable stowly-network-request.path")
    assert 'fail "Koppeln abgebrochen (Meldung oben)."' in script
    assert "sudo bash $PREFIX/pi/network.sh home" in script


# --- Start ---------------------------------------------------------------------------------------------------------


def test_at_boot_without_a_saved_mode_the_pi_stays_home(pi):
    pi.set_up()
    assert_ok(pi.network("boot"))
    state = pi.state()
    assert (state.mode, state.switching, state.error, state.own_ssid) == (
        NetworkMode.HOME,
        False,
        None,
        "Stowly-Keller",
    )
    assert not started(pi, "stowly-hostapd.service") and not started(pi, "stowly-dnsmasq.service")
    assert not any("managed no" in call for call in pi.calls())
    assert pi.address() == f"{PI}/24"  # NetworkManager behält wlan0
    assert not any(call.startswith("nm-online") for call in pi.calls())  # Im Heim-WLAN wartet nichts.


def test_at_boot_a_broken_file_means_home(pi):
    pi.set_up()
    pi.write(pi.etc / "network.conf", "mode=keller\n")
    assert_ok(pi.network("boot"))
    assert pi.state().mode is NetworkMode.HOME
    assert not started(pi, "stowly-dnsmasq.service")


def test_at_boot_the_saved_own_network_comes_up(pi):
    pi.set_up()
    pi.save("own", "low")
    pi.write(pi.fake / "addr-wlan0", "")  # beim Start noch ohne Adresse
    assert_ok(pi.network("boot"))
    state = pi.state()
    assert (state.mode, state.power, state.switching, state.persistent) == (
        NetworkMode.OWN,
        RadioPower.LOW,
        False,
        True,
    )
    assert pi.active("stowly-hostapd.service") and pi.active("stowly-dnsmasq.service")
    # Ohne Zertifikat: 10.71.83.1/24 wie bis 0.7.x.
    assert pi.address() == "10.71.83.1/24" and state.address == "10.71.83.1"
    assert (
        "unmanaged-devices+=interface-name:wlan0"
        in (pi.root / "run/NetworkManager/conf.d/99-stowly-network.conf").read_text()
    )
    assert "nmcli device set wlan0 managed no" in pi.calls()
    assert (pi.root / "proc/sys/net/ipv4/ip_forward").read_text().strip() == "0"
    assert "iw dev wlan0 set txpower fixed 600" in pi.calls() and state.txpower == "6.00"
    dnsmasq = (pi.run_dir / "dnsmasq.conf").read_text(encoding="utf-8").splitlines()
    assert "port=0" in dnsmasq and "bind-interfaces" in dnsmasq
    assert "dhcp-range=10.71.83.50,10.71.83.150,255.255.255.0,12h" in dnsmasq
    if POSIX:
        assert stat.S_IMODE((pi.run_dir / "hostapd.conf").stat().st_mode) == 0o600
        assert stat.S_IMODE((pi.run_dir / "state.json").stat().st_mode) == 0o644


def test_at_boot_a_failing_own_network_falls_back_home(pi):
    pi.set_up()
    pi.save("own")
    pi.fail("fail-start/stowly-hostapd.service")
    assert_ok(pi.network("boot"))
    state = pi.state()
    assert (state.mode, state.error) == (NetworkMode.HOME, "boot_failed")
    assert not pi.active("stowly-dnsmasq.service") and not pi.active("stowly-hostapd.service")
    assert not (pi.root / "run/NetworkManager/conf.d/99-stowly-network.conf").exists()
    assert pi.calls()[-1] != "nmcli device set wlan0 managed no"
    assert "nmcli device set wlan0 managed yes" in pi.calls()
    assert pi.info().error == network.ERRORS["boot_failed"]


def test_at_boot_without_setup_the_saved_mode_does_not_count(pi):
    pi.save("own")
    assert_ok(pi.network("boot"))
    assert pi.state().mode is NetworkMode.HOME
    assert not started(pi, "stowly-hostapd.service")


def cable_beside_the_certificate(pi: Pi) -> None:
    """Zertifikat für 192.168.1.20, eingerichtetes eigenes WLAN, gespeichert „eigenes WLAN“, dann Strom aus und an:
    NetworkManager hat wlan0 im Heim-WLAN verbunden."""
    make_certificate(pi.etc / "tls" / "pi.crt", [PI])
    pi.write(pi.etc / "stowly-print.toml", '[https]\ncertificate = "tls/pi.crt"\n')
    pi.set_up()
    pi.save("own")
    pi.reboot()


def test_at_boot_a_second_interface_in_the_same_network_keeps_the_pi_home(pi):
    cable_beside_the_certificate(pi)
    pi.write(pi.fake / "addr-eth0", "192.168.1.30/24\n")
    assert_ok(pi.network("boot"))
    state = pi.state()
    assert (state.mode, state.error, state.switching) == (NetworkMode.HOME, "own_conflict", False)
    assert not started(pi, "stowly-hostapd.service")
    # NetworkManager gab wlan0 nie frei: Es bleibt im Heim-WLAN, mit seiner Adresse.
    assert pi.address() == f"{PI}/24" and state.address == PI
    assert not any(call.startswith(("ip address flush", "nmcli device set")) for call in pi.calls())
    # Gespeichert bleibt das eigene WLAN: Ohne Kabel kommt es beim nächsten Start.
    assert pi.saved().mode is NetworkMode.OWN


def test_at_boot_the_helper_waits_until_network_manager_is_done(pi):
    """Das Kabel bekommt seine Adresse per DHCP erst, während NetworkManager startet; vorher sähe die Prüfung auf
    Konflikte nichts, und das eigene WLAN käme im Netz von eth0 hoch."""
    cable_beside_the_certificate(pi)
    pi.write(pi.fake / "addr-wlan0", "")
    pi.write(pi.fake / "nm-wlan0", "disconnected\n")
    # Bis NetworkManager fertig ist: DHCP am Kabel, und wlan0 kommt ins Heim-WLAN.
    pi.write(pi.fake / "after-nm-online" / "addr-eth0", "192.168.1.30/24\n")
    pi.write(pi.fake / "after-nm-online" / "addr-wlan0", f"{PI}/24\n")
    pi.write(pi.fake / "after-nm-online" / "nm-wlan0", "connected\n")
    assert_ok(pi.network("boot"))
    calls = pi.calls()
    assert "nm-online -s -q -t 30" in calls
    assert calls.index("nm-online -s -q -t 30") < calls.index("ip -j -4 address")
    state = pi.state()
    assert (state.mode, state.error) == (NetworkMode.HOME, "own_conflict")
    assert not started(pi, "stowly-hostapd.service")
    assert pi.address() == f"{PI}/24"


def test_at_boot_a_network_manager_that_does_not_finish_does_not_stop_the_own_network(pi):
    pi.set_up()
    pi.save("own")
    pi.reboot()
    pi.fail("nm-online-fails")
    result = pi.network("boot", STOWLY_NETWORK_NM_WAIT="2")
    assert_ok(result)
    assert "nm-online -s -q -t 2" in pi.calls()
    assert "NetworkManager war nach 2 s nicht fertig" in result.stdout
    assert pi.state().mode is NetworkMode.OWN and pi.active("stowly-hostapd.service")


# --- Wechsel auf Auftrag ----------------------------------------------------------------------------------------------


def test_a_request_switches_to_the_own_network_and_back(pi):
    pi.set_up()
    assert_ok(pi.network("boot"))
    assert_ok(pi.place(b"mode=own\n"))
    assert not pi.request.exists()
    state = pi.state()
    assert (state.mode, state.switching, state.error, state.persistent) == (
        NetworkMode.OWN,
        False,
        None,
        True,
    )
    assert pi.saved().mode is NetworkMode.OWN
    assert pi.active("stowly-dnsmasq.service")
    calls = pi.calls()
    # Erst gibt NetworkManager frei, dann Adresse, hostapd, dnsmasq.
    order = [
        calls.index("nmcli device set wlan0 managed no"),
        calls.index("ip address add 10.71.83.1/24 dev wlan0"),
        calls.index("systemctl start stowly-hostapd.service"),
        calls.index("systemctl start stowly-dnsmasq.service"),
    ]
    assert order == sorted(order)

    pi.forget_calls()
    assert_ok(pi.place(b"mode=home\n"))
    state = pi.state()
    assert (state.mode, state.switching, state.error, state.persistent) == (
        NetworkMode.HOME,
        False,
        None,
        True,
    )
    assert pi.saved().mode is NetworkMode.HOME
    assert not pi.active("stowly-dnsmasq.service") and not pi.active("stowly-hostapd.service")
    assert not (pi.root / "run/NetworkManager/conf.d/99-stowly-network.conf").exists()
    calls = pi.calls()
    assert calls.index("systemctl stop stowly-dnsmasq.service stowly-hostapd.service") < calls.index(
        "nmcli device set wlan0 managed yes"
    )
    assert not (pi.run_dir / "hostapd.conf").exists()


def test_the_own_network_keeps_the_address_of_the_certificate(pi):
    make_certificate(pi.etc / "tls" / "pi.crt", ["10.71.83.1", PI])
    pi.write(pi.etc / "stowly-print.toml", '[https]\ncertificate = "tls/pi.crt"\n')
    pi.set_up()
    assert_ok(pi.place(b"mode=own\n"))
    assert pi.address() == f"{PI}/28"
    assert pi.state().address == PI
    assert (
        "dhcp-range=192.168.1.21,192.168.1.30,255.255.255.240,12h"
        in (pi.run_dir / "dnsmasq.conf").read_text()
    )
    assert pi.saved().address == access_point.IPv4Address(PI)
    # Nach dem Neustart hat wlan0 noch keine Adresse: Die vom letzten Wechsel bleibt.
    pi.reboot()
    pi.write(pi.fake / "addr-wlan0", "")
    assert_ok(pi.network("boot"))
    assert pi.address() == f"{PI}/28"


def test_a_second_interface_in_the_same_network_keeps_the_pi_home(pi):
    make_certificate(pi.etc / "tls" / "pi.crt", [PI])
    pi.write(pi.etc / "stowly-print.toml", '[https]\ncertificate = "tls/pi.crt"\n')
    pi.write(pi.fake / "addr-eth0", "192.168.1.30/24\n")
    pi.set_up()
    assert_ok(pi.place(b"mode=own\n"))
    state = pi.state()
    assert (state.mode, state.error) == (NetworkMode.HOME, "own_conflict")
    assert not started(pi, "stowly-hostapd.service")
    assert not any("managed no" in call for call in pi.calls())
    assert pi.saved().mode is NetworkMode.HOME
    # NetworkManager gab wlan0 nie frei: Es bleibt im Heim-WLAN, mit der Adresse, unter der die App den Pi kennt.
    assert pi.address() == f"{PI}/24" and state.address == PI
    assert not any(call.startswith("ip address flush") for call in pi.calls())


def test_without_setup_the_own_network_is_refused(pi):
    assert_ok(pi.place(b"mode=own\n"))
    state = pi.state()
    assert (state.mode, state.error, state.own_ssid) == (NetworkMode.HOME, "not_set_up", None)
    by_hand = pi.network("own")
    assert by_hand.returncode == 1
    assert "erst in Stowly beim Drucker unter „WLAN des Pi …“ oder mit access-point.sh." in by_hand.stderr
    assert not started(pi, "stowly-hostapd.service")


def test_an_own_network_that_does_not_come_up_falls_back_home(pi):
    pi.set_up()
    pi.fail("fail-start/stowly-hostapd.service")
    result = pi.place(b"mode=own\n")
    assert_ok(result)
    state = pi.state()
    assert (state.mode, state.error, state.switching) == (NetworkMode.HOME, "own_failed", False)
    assert not pi.active("stowly-dnsmasq.service")
    assert "nmcli device set wlan0 managed yes" in pi.calls()
    assert pi.saved().mode is NetworkMode.HOME
    # Ein zweiter Versuch, nachdem hostapd beim ersten scheiterte.
    assert pi.calls().count("systemctl reset-failed stowly-hostapd.service stowly-dnsmasq.service") >= 2


def test_a_home_network_that_does_not_connect_falls_back_to_the_own(pi):
    pi.set_up()
    pi.save("own")
    assert_ok(pi.network("boot"))
    pi.fail("home-fails")
    assert_ok(pi.place(b"mode=home\n"))
    state = pi.state()
    assert (state.mode, state.error) == (NetworkMode.OWN, "home_failed")
    assert pi.active("stowly-hostapd.service") and pi.active("stowly-dnsmasq.service")
    assert pi.saved().mode is NetworkMode.OWN
    assert "nmcli --wait 1 device connect wlan0" in pi.calls()


def times(pi: Pi) -> list[tuple[float, str]]:
    """Die Aufrufe von nmcli und ip mit ihrer Uhrzeit (nur mit der Datei ``timed``)."""
    found = []
    for line in (pi.fake / "times").read_text(encoding="utf-8").splitlines():
        stamp, call = line.split(" ", 1)
        found.append((float(stamp.replace(",", ".")), call))  # EPOCHREALTIME nimmt das Komma der Sprache
    return found


def test_the_way_back_to_the_own_network_keeps_the_time_even_if_nmcli_waits(pi):
    """Hängt die Aktivierung, wartet ``nmcli --wait`` die ganze erlaubte Zeit. Der Rückfall kommt trotzdem nach
    HOME_TIMEOUT ab Beginn (plus 1 s, so genau zählt SECONDS), nicht erst nach der Wartezeit von nmcli obendrauf."""
    timeout = 6
    pi.set_up()
    pi.save("own")
    assert_ok(pi.network("boot"))
    for what in ("home-fails", "home-hangs", "timed"):
        pi.fail(what)
    pi.request.write_bytes(b"mode=home\n")
    assert_ok(pi.network("request", STOWLY_NETWORK_HOME_TIMEOUT=str(timeout)))
    assert (pi.state().mode, pi.state().error) == (NetworkMode.OWN, "home_failed")
    calls = times(pi)
    # Vom Ende des Wechsels (NetworkManager nimmt wlan0 zurück) bis zum Rückfall (start_own fragt die Adressen).
    begin = next(
        index for index, (_, call) in enumerate(calls) if call == "nmcli device set wlan0 managed yes"
    )
    end = next(index for index in range(begin, len(calls)) if calls[index][1] == "ip -j -4 address")
    waited = [index for index in range(begin, end) if "device connect" in calls[index][1]]
    assert len(waited) == 1 and calls[waited[0]][1].startswith("nmcli --wait ")
    assert int(calls[waited[0]][1].split()[2]) < timeout
    # Wartete nmcli die ganze Restzeit, ist die Zeit um: nur noch ein Blick, ob das Heim-WLAN doch verbunden ist.
    after = [call for _, call in calls[waited[0] + 1 : end]]
    assert after == ["nmcli -t -f DEVICE,TYPE,STATE device"]
    assert calls[end][0] - calls[begin][0] <= timeout + 1


def test_a_connected_cable_counts_as_home(pi):
    pi.set_up()
    pi.save("own")
    assert_ok(pi.network("boot"))
    pi.fail("home-fails")
    pi.write(pi.fake / "nm-eth0", "connected\n")
    assert_ok(pi.place(b"mode=home\n"))
    state = pi.state()
    assert (state.mode, state.error) == (NetworkMode.HOME, None)
    assert not pi.active("stowly-hostapd.service")


def test_if_both_fail_the_pi_is_left_to_network_manager(pi):
    pi.set_up()
    pi.save("own")
    assert_ok(pi.network("boot"))
    pi.fail("home-fails")
    pi.fail("fail-start/stowly-hostapd.service")
    assert_ok(pi.place(b"mode=home\n"))
    state = pi.state()
    assert (state.mode, state.error) == (NetworkMode.HOME, "both_failed")
    assert not pi.active("stowly-dnsmasq.service")
    assert not (pi.root / "run/NetworkManager/conf.d/99-stowly-network.conf").exists()


def test_a_request_for_the_current_mode_changes_nothing(pi):
    pi.set_up()
    assert_ok(pi.place(b"mode=home\n"))
    assert pi.state().mode is NetworkMode.HOME
    assert not started(pi, "stowly-hostapd.service")
    assert not any(call.startswith(("nmcli device", "mount", "ip address")) for call in pi.calls())


# --- Ungültige Aufträge ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        b"mode=own " + b"x" * 60,
        b"mode=own; reboot\n",
        b"mode=own\nmode=home\n",
        b"power=max\n",
        b"\xff\n",
        b"setup=write\nid=0a1b2c3d\nssid=x\npassword=reboot\n",
    ],
)
def test_an_invalid_request_is_discarded_and_noted(pi, data):
    pi.set_up()
    before = (pi.etc / "access-point.conf").read_bytes()
    result = pi.place(data)
    assert_ok(result)
    assert not pi.request.exists()
    assert (pi.etc / "access-point.conf").read_bytes() == before
    state = pi.state()
    assert (state.mode, state.error) == (NetworkMode.HOME, "invalid_request")
    assert not started(pi, "stowly-hostapd.service")
    assert "reboot" not in result.stdout + result.stderr  # nie der Inhalt


def test_a_request_of_another_owner_is_discarded(pi):
    pi.set_up()
    pi.request.write_bytes(b"mode=own\n")
    assert_ok(pi.network("request", FAKE_OWNER_UID=str(pi.owner + 1)))
    assert pi.state().error == "invalid_request"
    assert not pi.request.exists()
    assert not started(pi, "stowly-hostapd.service")


@pytest.mark.skipif(not POSIX, reason="Git Bash legt Verweise als Kopie an")
def test_a_link_as_request_is_never_followed(pi, tmp_path):
    target = tmp_path / "ziel"
    target.write_bytes(b"mode=own\n")
    pi.set_up()
    pi.request.symlink_to(target)
    assert_ok(pi.network("request"))
    assert pi.state().error == "invalid_request"
    assert not pi.request.is_symlink() and target.exists()
    assert not started(pi, "stowly-hostapd.service")


def test_without_a_request_the_helper_does_nothing(pi):
    assert_ok(pi.network("request"))
    assert not (pi.run_dir / "state.json").exists()


OLD_PYTHON = """#!/usr/bin/env bash
case " $* " in *" --new "*) echo "error: unrecognized arguments: --setup --new" >&2; exit 2 ;; esac
"""


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (b"mode=own\n", "python-fehlt"),
        (b"mode=own\n", "python-startet-nicht"),
        (b"mode=own\n", "python-von-0.8.0"),
        (b"setup=write\nid=0a1b2c3d\nchannel=1\n", "python-von-0.8.0"),
        (b"mode=own\n", "nicht-zu-loeschen"),
        (b"setup=write\nid=0a1b2c3d\nchannel=1\n", "nicht-zu-loeschen"),
    ],
    ids=lambda value: value if isinstance(value, str) else value.decode().partition("=")[0],
)
def test_an_order_that_stays_does_not_restart_the_helper_at_once(pi, data, why):
    """Die Pfad-Unit startet den Helfer wieder, solange ein Auftrag daliegt, und zwar ohne Grenze
    (StartLimitIntervalSec=0). Bleibt er liegen, etwa weil install.sh mittendrin endete und Skript und Python nicht
    zueinander passen, wartet der Helfer deshalb. Ausgeführt wird der Auftrag nie: Das ginge auch im Kreis."""
    pi.set_up()
    before = (pi.etc / "access-point.conf").read_bytes()
    pi.command("sleep", 'echo "sleep $*" >>"$FAKE/calls"\n')
    if why == "python-fehlt":
        pi.python.unlink()
    elif why == "python-startet-nicht":
        pi.write(pi.python, "#!/usr/bin/env bash\nexit 1\n")
    elif why == "python-von-0.8.0":
        pi.write(pi.python, OLD_PYTHON + pi.python.read_text(encoding="utf-8"))
    pi.request.write_bytes(data)
    with undeletable(pi.request) if why == "nicht-zu-loeschen" else contextlib.nullcontext():
        result = pi.network("request")
    assert "sleep 10" in pi.calls(), result.stdout + result.stderr
    assert pi.request.exists()
    assert not started(pi, "stowly-hostapd.service")
    assert (pi.etc / "access-point.conf").read_bytes() == before


# --- Reichweite ------------------------------------------------------------------------------------------------------


def test_the_power_at_home_is_stored_and_applied_in_the_own_network(pi):
    pi.set_up()
    assert_ok(pi.place(b"power=low\n"))
    assert not any("set txpower" in call for call in pi.calls())
    assert (pi.state().power, pi.saved().power, pi.saved().mode) == (
        RadioPower.LOW,
        RadioPower.LOW,
        NetworkMode.HOME,
    )
    assert_ok(pi.place(b"mode=own\n"))
    assert "iw dev wlan0 set txpower fixed 600" in pi.calls()
    assert (pi.state().power, pi.state().txpower) == (RadioPower.LOW, "6.00")


def test_the_power_in_the_own_network_changes_at_once(pi):
    pi.set_up()
    pi.save("own")
    assert_ok(pi.network("boot"))
    assert_ok(pi.place(b"power=medium\n"))
    state = pi.state()
    assert (state.mode, state.power, state.txpower, state.error) == (
        NetworkMode.OWN,
        RadioPower.MEDIUM,
        "12.00",
        None,
    )
    assert (pi.saved().mode, pi.saved().power) == (NetworkMode.OWN, RadioPower.MEDIUM)
    assert_ok(pi.place(b"mode=home power=normal\n"))
    assert (pi.saved().mode, pi.saved().power) == (NetworkMode.HOME, RadioPower.NORMAL)
    # Nie mehr als die Vorgabe des Treibers: nur auto, 12 dBm und 6 dBm.
    settings = {call for call in pi.calls() if "set txpower" in call}
    assert settings <= {
        "iw dev wlan0 set txpower auto",
        "iw dev wlan0 set txpower fixed 1200",
        "iw dev wlan0 set txpower fixed 600",
    }


def test_a_power_the_driver_refuses_is_noted(pi):
    pi.set_up()
    pi.save("own")
    assert_ok(pi.network("boot"))
    pi.fail("iw-fails")
    assert_ok(pi.place(b"power=low\n"))
    assert (pi.state().mode, pi.state().error) == (NetworkMode.OWN, "power_failed")


def test_the_hook_of_hostapd_sets_the_power_again(pi):
    pi.set_up()
    pi.save("own", "medium")
    assert_ok(pi.network("boot"))
    pi.write(pi.fake / "txpower", "31.00\n")
    assert_ok(pi.network("txpower"))
    assert (pi.fake / "txpower").read_text().strip() == "12.00"


def test_the_power_by_hand(pi):
    pi.set_up()
    pi.save("own")
    assert_ok(pi.network("boot"))
    result = pi.network("power", "gering")
    assert_ok(result)
    assert pi.state().power is RadioPower.LOW
    assert "Reichweite im eigenen WLAN: gering" in result.stdout
    assert pi.network("power", "maximal").returncode == 1


# --- Schreibschutz -----------------------------------------------------------------------------------------------------


def test_with_write_protection_the_mode_is_written_past_it(pi):
    lower = pi.overlay()
    pi.set_up()
    for path in (lower, pi.etc / "network.conf"):
        pi.save("home", path=path)
    result = pi.place(b"mode=own\n")
    assert_ok(result)
    assert "beschreibbar" not in result.stdout  # danach ist die Karte wieder gesperrt
    calls = pi.calls()
    lower_path = (pi.root / "media" / "root-ro").as_posix()
    rw, ro = (
        calls.index(f"mount -o remount,rw {lower_path}"),
        calls.index(f"mount -o remount,ro {lower_path}"),
    )
    assert rw < calls.index("sync ") < ro
    assert pi.saved(lower).mode is NetworkMode.OWN
    assert pi.saved().mode is NetworkMode.OWN  # die Sicht bis zum Ausschalten
    assert pi.state().persistent
    lines = pi.network("status").stdout.splitlines()
    assert lines[0] == "WLAN: eigenes WLAN „Stowly-Keller“, gilt auch nach Strom aus und an"


def test_a_card_that_stays_writable_is_noted(pi):
    """Hält etwas anderes die Karte fest, gilt der Wechsel trotzdem dauerhaft, und das Journal sagt es."""
    lower = pi.overlay()
    pi.set_up()
    pi.command("mount", 'echo "mount $*" >>"$FAKE/calls"\n[ "$2" != remount,ro ] || exit 32\n')
    result = pi.place(b"mode=own\n")
    assert_ok(result)
    assert "Hinweis: /media/root-ro bleibt bis zum Neustart beschreibbar." in result.stdout
    assert pi.saved(lower).mode is NetworkMode.OWN and pi.state().persistent


def test_if_the_card_cannot_be_written_the_switch_holds_until_power_off(pi):
    lower = pi.overlay()
    pi.set_up()
    pi.fail("mount-fails")
    result = pi.place(b"mode=own\n")
    assert_ok(result)
    state = pi.state()
    assert (state.mode, state.persistent) == (NetworkMode.OWN, False)
    assert not lower.exists()
    assert "nur bis zum Ausschalten" in result.stdout
    assert (
        pi.network("status", "--short").stdout
        == "WLAN: eigenes WLAN „Stowly-Keller“, gilt nur bis zum Ausschalten\n"
    )
    assert not pi.info().persistent


# --- Einrichten auf Auftrag ----------------------------------------------------------------------------------------------


def order(**wanted) -> bytes:
    """Ein Auftrag zum Einrichten, wie ihn der Druckdienst ablegt."""
    return network.setup_lines(network.SetupOrder("0a1b2c3d", NetworkSetup(**wanted))).encode("ascii")


def answer(pi: Pi) -> str:
    return (pi.run_dir / network.ANSWER_NAME).read_text(encoding="ascii")


def steps(pi: Pi) -> list[str]:
    """Die Starte von Python und was dazwischen an der Karte geschah (mit ``mv`` auch die Antwort)."""
    known = re.compile(r"python [a-z-]+|mount -o remount,r[ow]|sync|mv")
    return [found[0] for call in pi.calls() if (found := known.match(call))]


def test_an_order_sets_up_the_own_network_and_the_next_one_switches(pi):
    assert_ok(pi.network("boot"))
    pi.forget_calls()
    pi.command("mv", 'echo "mv $*" >>"$FAKE/calls"\nexec /bin/mv "$@"\n')
    name = "Keller = Druck \\ ;,:'$(x)`y`#"  # nichts davon darf die Shell deuten
    assert_ok(pi.place(order(ssid=name, password=NEW_PASSWORD)))
    assert answer(pi) == "0a1b2c3d ok\n"
    setup = pi.etc / "access-point.conf"
    assert access_point.read_setup(setup) == access_point.Setup(ssid=name, password=NEW_PASSWORD)
    if POSIX:
        assert stat.S_IMODE(setup.stat().st_mode) == 0o600
    assert not pi.request.exists() and not (pi.run_dir / "access-point.new").exists()
    state = pi.state()
    assert (state.mode, state.own_ssid, state.switching, state.error) == (NetworkMode.HOME, name, False, None)
    # Jeder Start von Python kostet auf einem Pi Zero W merklich Zeit, und der Druckdienst wartet höchstens 30 s. Sobald
    # die Antwort da ist, liest er den Zustand: Der muss den neuen Namen dann schon nennen.
    assert steps(pi) == ["python take-request", "python store-setup", "sync", "python state", "mv"]
    assert not any(call.startswith(("systemctl st", "nmcli", "ip address")) for call in pi.calls())
    assert_ok(pi.place(b"mode=own\n"))
    assert pi.state().mode is NetworkMode.OWN
    assert f"wpa_passphrase={NEW_PASSWORD}\n" in (pi.run_dir / "hostapd.conf").read_text(encoding="utf-8")


def test_a_change_keeps_what_the_order_does_not_name(pi):
    """Vor allem das Passwort: Sonst müssten für einen anderen Kanal alle Handys neu verbunden werden."""
    pi.set_up(channel=11, country="AT", hidden=True)
    pi.save("home", "low")
    before = access_point.read_setup(pi.etc / "access-point.conf")
    assert_ok(pi.place(order(channel=1)))
    assert answer(pi) == "0a1b2c3d ok\n"
    assert access_point.read_setup(pi.etc / "access-point.conf") == dataclasses.replace(before, channel=1)
    assert (pi.saved().mode, pi.saved().power) == (NetworkMode.HOME, RadioPower.LOW)


def test_without_the_password_so_far_a_change_is_not_saved(pi):
    """Das bisherige kennt nur der Helfer. Ist es fort, etwa von Hand gelöscht, fehlt ihm etwas."""
    result = pi.place(order(ssid="Stowly-Keller", channel=11))
    assert_ok(result)
    assert answer(pi) == "0a1b2c3d setup_failed\n"
    assert not (pi.etc / "access-point.conf").exists()
    assert "Das eigene WLAN bleibt, wie es ist: " in result.stderr
    assert steps(pi) == ["python take-request"]  # die Karte bleibt unberührt


def test_an_order_to_remove_takes_the_setup_away(pi):
    pi.set_up()
    assert_ok(pi.network("boot"))
    assert pi.state().own_ssid == "Stowly-Keller"
    assert_ok(pi.place(order(remove=True)))
    assert answer(pi) == "0a1b2c3d ok\n"
    assert not (pi.etc / "access-point.conf").exists()
    assert pi.state().own_ssid is None


def test_in_the_own_network_an_order_changes_nothing(pi):
    """Der Druckdienst lehnt es schon ab. Kam gerade ein Wechsel von Hand dazwischen, tut es der Helfer."""
    pi.set_up()
    assert_ok(pi.place(b"mode=own\n"))
    before = (pi.etc / "access-point.conf").read_bytes()
    for wanted in ({"channel": 1}, {"remove": True}):
        assert_ok(pi.place(order(**wanted)))
        assert answer(pi) == "0a1b2c3d own_active\n"
    assert (pi.etc / "access-point.conf").read_bytes() == before
    assert not (pi.run_dir / "access-point.new").exists()
    assert pi.state().mode is NetworkMode.OWN and pi.saved().mode is NetworkMode.OWN
    assert pi.active("stowly-hostapd.service")


def test_with_write_protection_the_setup_is_written_past_it_in_one_go(pi):
    lower = pi.overlay()
    assert_ok(pi.network("boot"))
    # Gespeichert ist noch das eigene WLAN, es kam beim Start nur nicht hoch. Nach Strom aus und an soll der Pi nicht
    # ungefragt in das neue gehen.
    for path in (lower, pi.etc / "network.conf"):
        pi.save("own", "low", path=path)
    for wanted in ({"ssid": "Stowly-Drucker", "password": NEW_PASSWORD}, {"remove": True}):
        pi.forget_calls()
        result = pi.place(order(**wanted))
        assert_ok(result)
        assert "beschreibbar" not in result.stdout
        assert answer(pi) == "0a1b2c3d ok\n"
        assert steps(pi) == [
            "python take-request",
            "mount -o remount,rw",
            "python store-setup",
            "sync",
            "mount -o remount,ro",
            "python state",
        ]
        card = (pi.root / "media" / "root-ro").as_posix()
        assert all(call.endswith(card) for call in pi.calls() if call.startswith("mount"))
        for path in (lower, pi.etc / "network.conf"):
            assert (pi.saved(path).mode, pi.saved(path).power) == (NetworkMode.HOME, RadioPower.LOW)
            setup = path.with_name("access-point.conf")
            if "remove" in wanted:
                assert not setup.exists()
            else:
                assert access_point.read_setup(setup) == access_point.Setup(**wanted)
                assert not POSIX or stat.S_IMODE(setup.stat().st_mode) == 0o600


@pytest.mark.parametrize("protected", [False, True], ids=["ohne-schreibschutz", "mit-schreibschutz"])
@pytest.mark.parametrize("wanted", [{"ssid": "Stowly-Keller", "password": NEW_PASSWORD}, {"remove": True}])
def test_an_order_takes_the_password_of_0_7_away_too(pi, wanted, protected):
    """access-point.sh --remove aus 0.7.x ließ hostapd.conf liegen. „Der Pi vergisst Name und Passwort“ gälte sonst
    nur für access-point.conf."""
    places = [pi.root / "etc/hostapd/hostapd.conf"]
    if protected:
        pi.overlay()
        places.append(pi.root / "media/root-ro/etc/hostapd/hostapd.conf")
    for path in places:
        pi.write(path, HOSTAPD_07)
    pi.set_up()
    assert_ok(pi.network("boot"))
    result = pi.place(order(**wanted))
    assert_ok(result)
    assert "beschreibbar" not in result.stdout
    assert answer(pi) == "0a1b2c3d ok\n"
    assert not any(path.exists() for path in places)
    assert pi.state().mode is NetworkMode.HOME


def test_a_hostapd_conf_of_someone_else_stays(pi):
    path = pi.root / "etc/hostapd/hostapd.conf"
    pi.write(path, "interface=wlan1\nssid=Gast\n")
    pi.set_up()
    assert_ok(pi.place(order(remove=True)))
    assert answer(pi) == "0a1b2c3d ok\n"
    assert path.exists()


@pytest.mark.parametrize("why", ["mount", "schreiben"])
def test_if_the_card_cannot_be_written_the_setup_stays(pi, why):
    card = pi.overlay().with_name("access-point.conf")
    pi.set_up()
    before = (pi.etc / "access-point.conf").read_bytes()
    if why == "mount":
        pi.fail("mount-fails")
    else:
        card.mkdir()
    assert_ok(pi.place(order(channel=1)))
    assert answer(pi) == "0a1b2c3d setup_failed\n"
    assert (pi.etc / "access-point.conf").read_bytes() == before
    assert not card.is_file()
    assert not (pi.run_dir / "access-point.new").exists()
    if why == "schreiben":
        assert steps(pi)[-1] == "mount -o remount,ro"


def test_beside_an_own_network_of_0_7_nothing_is_set_up(pi):
    """Die Übernahme endete mittendrin, und das alte eigene WLAN läuft gerade nicht. Beim nächsten Start käme es
    wieder, mit den alten Angaben."""
    interrupted_takeover(pi, saved=True)
    assert_ok(pi.network("boot"))
    before = (pi.etc / "access-point.conf").read_bytes()
    for wanted in ({"channel": 1}, {"remove": True}):
        assert_ok(pi.place(order(**wanted)))
        assert answer(pi) == "0a1b2c3d takeover_unfinished\n"
    assert (pi.etc / "access-point.conf").read_bytes() == before
    # Nach der Übernahme stört nicht mehr, was von ihr noch daliegt.
    assert_ok(pi.access_point("--migrate", "--yes"))
    pi.write(pi.root / "etc/dnsmasq.d/stowly-ap.conf", "# Stowly-Access-Point\n")
    assert_ok(pi.place(order(channel=1)))
    assert answer(pi) == "0a1b2c3d ok\n"
    assert access_point.read_setup(pi.etc / "access-point.conf").channel == 1


def test_from_the_app_to_the_own_network_the_password_stays_in_its_files(pi, tmp_path, caplog):
    """Der ganze Weg: App, Druckdienst, Auftrag, Helfer, hostapd. Gesucht wird das Passwort danach in allem, was dabei
    entstand: Antworten, Log, Ausgaben und jede Datei. ``xtrace`` schreibt dazu jede Zuweisung und jedes Argument der
    Skripte mit."""
    pi.overlay()
    assert_ok(pi.network("boot"))
    texts: list[str] = []

    def helper(_seconds: float = 0) -> None:
        """Die Pfad-Unit: Der Auftrag liegt da, also läuft der Helfer."""
        result = pi.network("request", SHELLOPTS="xtrace")
        assert_ok(result)
        assert " take-request " in result.stderr
        texts.extend((result.stdout, result.stderr))

    def files() -> set[str]:
        """Wo das Passwort steht, ab tmp_path."""
        return {
            path.relative_to(tmp_path).as_posix()
            for path in tmp_path.rglob("*")
            if path.is_file() and NEW_PASSWORD.encode() in path.read_bytes()
        }

    control = network.HelperControl(
        request_dir=pi.request.parent,
        state_file=pi.run_dir / "state.json",
        address_of=lambda _: PI,
        sleep=helper,
    )
    service, _ = make_service(start=False)
    token = "pi-geheim-0123456789"
    app = create_app(service, authorize=TokenAuthorizer(token), standalone=True, network=control)
    with caplog.at_level(logging.DEBUG), TestClient(app, base_url=f"https://{PI}:8443") as client:

        def post(path: str, **wanted) -> dict:
            response = client.post(path, json={"token": token, **wanted})
            assert response.is_success, response.text
            texts.append(response.text)
            return response.json()

        info = post("/v1/network/setup", ssid="Stowly-Drucker", password=NEW_PASSWORD)
        assert (info["mode"], info["own_ssid"], info["switching"]) == ("home", "Stowly-Drucker", False)
        stored = {f"root/{place}etc/stowly-print/access-point.conf" for place in ("", "media/root-ro/")}
        assert files() == stored
        post("/v1/network", mode="own")
        helper()
        texts.append(client.get("/v1/health").text)
        assert files() == stored | {"root/run/stowly-network/hostapd.conf"}
        post("/v1/network", mode="home")
        helper()
        assert post("/v1/network/setup", remove=True)["own_ssid"] is None
        assert files() == set()
    assert not any(NEW_PASSWORD in text for text in (*texts, caplog.text))


# --- Rettungsdatei auf der Boot-Partition --------------------------------------------------------------------------------


def rescue(pi: Pi, name: str = "stowly-heim-wlan") -> Path:
    """Legt die leere Datei an, wie man es am PC tut."""
    path = pi.root / "boot" / "firmware" / name
    pi.write(path, "")
    return path


def read_only_boot(pi: Pi) -> None:
    """Mit Schreibschutz ist auch die Boot-Partition nur lesbar: Löschen geht erst nach remount,rw."""
    boot = '"$STOWLY_PI_ROOT/boot/firmware"'
    pi.command(
        "mount",
        f"""[ -e "$FAKE/mount-fails" ] || case "$2 $3" in
  "remount,rw "{boot}) touch "$FAKE/boot-rw" ;;
  "remount,ro "{boot}) /bin/rm -f "$FAKE/boot-rw" ;;
esac
"""
        + FAKES["mount"],
    )
    pi.command(
        "rm",
        f"""
for path in "$@"; do
  case "$path" in {boot}/*) [ -e "$FAKE/boot-rw" ] || exit 1 ;; esac
done
exec /bin/rm "$@"
""",
    )


@pytest.mark.parametrize(
    "name",
    [
        "stowly-heim-wlan",
        "stowly-heim-wlan.txt",
        "STOWLY-HEIM-WLAN",
        "Stowly-Heim-WLAN.txt",
        "stowly-heim-wlan.txt.txt",  # als „stowly-heim-wlan.txt“ eingetippt, Windows blendet die Endung aus
    ],
)
def test_the_rescue_file_brings_the_pi_home_for_good(pi, name):
    pi.set_up()
    pi.save("own", "low")
    path = rescue(pi, name)
    result = pi.network("boot")
    assert_ok(result)
    assert "Auf der Boot-Partition liegt stowly-heim-wlan, also Heim-WLAN." in result.stdout
    state = pi.state()
    # Eingerichtet bleibt das eigene WLAN: Im Heim-WLAN bekommt es in Stowly ein neues Passwort.
    assert (state.mode, state.own_ssid, state.error) == (NetworkMode.HOME, "Stowly-Keller", None)
    assert not started(pi, "stowly-hostapd.service")
    assert (pi.saved().mode, pi.saved().power) == (NetworkMode.HOME, RadioPower.LOW)
    assert not path.exists()


def test_with_write_protection_the_rescue_file_goes_too(pi):
    pi.set_up()
    lower = pi.overlay()
    for place in (lower, pi.etc / "network.conf"):
        pi.save("own", path=place)
    read_only_boot(pi)
    path = rescue(pi)
    result = pi.network("boot")
    assert_ok(result)
    assert "Hinweis" not in result.stdout
    assert pi.state().mode is NetworkMode.HOME and pi.saved(lower).mode is NetworkMode.HOME
    assert not path.exists()
    boot = path.parent.as_posix()
    mounts = [call for call in pi.calls() if call.startswith("mount")]
    assert mounts[-2:] == [f"mount -o remount,rw {boot}", f"mount -o remount,ro {boot}"]


def test_if_home_cannot_be_saved_the_rescue_file_stays(pi):
    """Sonst ginge der Pi beim nächsten Start wieder in das eigene WLAN, dessen Passwort niemand mehr weiß."""
    pi.set_up()
    lower = pi.overlay()
    for place in (lower, pi.etc / "network.conf"):
        pi.save("own", path=place)
    pi.fail("mount-fails")
    path = rescue(pi)
    assert_ok(pi.network("boot"))
    assert pi.state().mode is NetworkMode.HOME and pi.saved(lower).mode is NetworkMode.OWN
    assert path.exists()


def test_a_rescue_file_that_cannot_be_deleted_counts_at_every_start(pi):
    pi.set_up()
    pi.save("own")
    read_only_boot(pi)
    pi.fail("mount-fails")
    path = rescue(pi)
    result = pi.network("boot")
    assert_ok(result)
    assert "ließ sich nicht löschen und gilt beim nächsten Start wieder" in result.stdout
    assert path.exists()
    assert pi.state().mode is NetworkMode.HOME and pi.saved().mode is NetworkMode.HOME
    # Dazwischen geht das eigene WLAN trotzdem, und gespeichert wird es auch.
    assert_ok(pi.place(b"mode=own\n"))
    assert pi.state().mode is NetworkMode.OWN and pi.saved().mode is NetworkMode.OWN
    pi.reboot()
    assert_ok(pi.network("boot"))
    assert pi.state().mode is NetworkMode.HOME


def test_only_a_file_with_that_name_brings_the_pi_home(pi):
    pi.set_up()
    pi.save("own")
    other = rescue(pi, "stowly-heim-wlan.bak")
    (other.parent / "stowly-heim-wlan").mkdir()
    assert_ok(pi.network("boot"))
    assert pi.state().mode is NetworkMode.OWN and pi.saved().mode is NetworkMode.OWN
    assert other.exists()


def test_beside_an_own_network_of_0_7_the_rescue_file_waits(pi):
    """Das alte eigene WLAN startet systemd gleich nach dem Helfer; davon hält es die Datei nicht ab."""
    interrupted_takeover(pi, saved=True)
    path = rescue(pi)
    result = pi.network("boot")
    assert_ok(result)
    assert "eigenes WLAN aus 0.7.x (Übernahme unterbrochen)" in result.stdout
    assert path.exists() and pi.saved().mode is NetworkMode.OWN


# --- Von Hand ------------------------------------------------------------------------------------------------------------


def test_by_hand_the_switch_runs_as_its_own_unit(pi):
    pi.set_up()
    result = pi.network("own")
    assert_ok(result)
    assert any(
        call.startswith("systemd-run --unit=stowly-network-manual --collect --wait --quiet /bin/bash ")
        and call.endswith(" --here own")
        for call in pi.calls()
    )
    assert "journalctl -u stowly-network-manual" in result.stdout
    assert pi.state().mode is NetworkMode.OWN
    assert "WLAN: eigenes WLAN" in result.stdout


def test_status_needs_no_root_but_switching_does(pi):
    pi.set_up()
    status = pi.network("status", FAKE_UID="1000")
    assert status.returncode == 0 and status.stdout.startswith("WLAN: unbekannt")
    refused = pi.network("home", FAKE_UID="1000")
    assert refused.returncode == 1 and "sudo" in refused.stderr


def test_the_lock_keeps_two_switches_apart(pi):
    pi.set_up()
    (pi.run_dir / "lock").mkdir(parents=True)
    (pi.run_dir / "lock" / "pid").write_text(str(os.getpid()) if POSIX else "1", encoding="ascii")
    if POSIX:
        blocked = pi.network("--here", "own", STOWLY_NETWORK_LOCK_WAIT="1")
        assert blocked.returncode == 1 and "Wechsel" in blocked.stderr
    # Ein Lauf, der ohne Aufräumen endete, hält die Sperre nicht.
    (pi.run_dir / "lock" / "pid").write_text("999999", encoding="ascii")
    assert_ok(pi.network("--here", "own"))
    assert pi.state().mode is NetworkMode.OWN
    assert not (pi.run_dir / "lock").exists()


# --- access-point.sh ---------------------------------------------------------------------------------------------------


def test_the_old_call_ends_in_the_own_network_after_the_reboot(pi):
    result = pi.access_point("--ssid", "Stowly-Keller", "--password", PASSWORD, "--channel", "11", "--yes")
    assert_ok(result)
    assert access_point.read_setup(pi.etc / "access-point.conf") == access_point.Setup(
        ssid="Stowly-Keller", password=PASSWORD, channel=11
    )
    if POSIX:
        assert stat.S_IMODE((pi.etc / "access-point.conf").stat().st_mode) == 0o600
    assert pi.saved().mode is NetworkMode.OWN
    # Eingeschaltet wird erst beim Neustart (oder aus der App).
    assert not started(pi, "stowly-hostapd.service")
    assert pi.state().own_ssid == "Stowly-Keller" and pi.state().mode is NetworkMode.HOME
    assert any(call.startswith("dnsmasq --test --conf-file=") for call in pi.calls())
    assert "sudo reboot" in result.stdout
    pi.reboot()
    assert_ok(pi.network("boot"))
    assert pi.state().mode is NetworkMode.OWN and pi.active("stowly-dnsmasq.service")


def test_set_up_only_and_stay_home(pi):
    result = pi.access_point("--ssid", "Stowly-Keller", "--generate-password", "--stay-home", "--yes")
    assert_ok(result)
    setup = access_point.read_setup(pi.etc / "access-point.conf")
    assert setup is not None and len(setup.password) == 20
    assert pi.saved().mode is NetworkMode.HOME
    pi.reboot()
    assert_ok(pi.network("boot"))
    assert pi.state().mode is NetworkMode.HOME and not started(pi, "stowly-dnsmasq.service")
    # Umschalten aus der App geht.
    assert_ok(pi.place(b"mode=own\n"))
    assert pi.state().mode is NetworkMode.OWN


def test_the_password_goes_nowhere_else(pi):
    result = pi.access_point("--ssid", "Stowly-Keller", "--password-file", str(pi.fake / "pw"), "--yes")
    assert result.returncode == 1  # die Datei fehlt
    pi.write(pi.fake / "pw", f"{PASSWORD}\n")
    assert_ok(
        pi.access_point("--ssid", "Stowly-Keller", "--password-file", (pi.fake / "pw").as_posix(), "--yes")
    )
    switched = pi.place(b"mode=own\n")
    assert_ok(switched)
    assert PASSWORD not in switched.stdout + switched.stderr
    assert PASSWORD not in (pi.run_dir / "state.json").read_text(encoding="ascii")
    assert PASSWORD not in (pi.etc / "network.conf").read_text(encoding="utf-8")
    assert PASSWORD not in "\n".join(pi.calls())
    assert PASSWORD not in pi.network("status").stdout
    assert f"wpa_passphrase={PASSWORD}" in (pi.run_dir / "hostapd.conf").read_text(encoding="utf-8")


def test_remove_switches_home_first_and_removes_the_setup(pi):
    pi.set_up()
    pi.save("own")
    assert_ok(pi.network("boot"))
    result = pi.access_point("--remove", "--yes")
    assert_ok(result)
    assert not (pi.etc / "access-point.conf").exists()
    assert pi.saved().mode is NetworkMode.HOME
    state = pi.state()
    assert (state.mode, state.own_ssid) == (NetworkMode.HOME, None)
    assert not pi.active("stowly-hostapd.service") and not pi.active("stowly-dnsmasq.service")
    assert any(call.startswith("systemd-run --unit=stowly-network-manual") for call in pi.calls())
    # Auch nach dem Neustart.
    pi.reboot()
    pi.forget_calls()
    assert_ok(pi.network("boot"))
    assert pi.state().mode is NetworkMode.HOME
    assert not started(pi, "stowly-hostapd.service")


def test_remove_keeps_everything_if_the_home_network_fails(pi):
    pi.set_up()
    pi.save("own")
    assert_ok(pi.network("boot"))
    pi.fail("home-fails")
    result = pi.access_point("--remove", "--yes")
    assert result.returncode == 1 and "Nichts entfernt" in result.stderr
    assert (pi.etc / "access-point.conf").exists()
    assert pi.state().mode is NetworkMode.OWN


@pytest.mark.parametrize("before", ["frisch", "im-heim-wlan"])
def test_remove_without_an_own_network_running_needs_no_switch(pi, before):
    """Ein frischer Pi oder einer, der schon im Heim-WLAN ist: kein Wechsel, kein Neustart nötig."""
    if before == "im-heim-wlan":
        pi.set_up()
        pi.save("home")
        assert_ok(pi.network("boot"))
    result = pi.access_point("--remove", "--yes")
    assert_ok(result)
    assert "Ist er gerade im eigenen WLAN, wechselt er zuerst" in result.stdout
    assert result.stdout.rstrip().endswith(
        "==> Entfernt. Der Pi bleibt im Heim-WLAN, auch nach dem Neustart."
    )
    assert not any(call.startswith("systemd-run") for call in pi.calls())
    assert pi.saved().mode is NetworkMode.HOME and not (pi.etc / "access-point.conf").exists()


def failed_takeover(pi: Pi) -> None:
    """Ein Pi aus 0.7.x, dessen Übernahme scheiterte (hostapd.conf von Hand bearbeitet, ohne die Kennzeile), nach dem
    nächsten Start: Das alte eigene WLAN läuft wie bisher, mit hostapd und dnsmasq aus Debian; nicht eingerichtet."""
    install_07(pi)
    hostapd = HOSTAPD_07.replace("geschrieben von pi/access-point.sh", "Keller")
    pi.write(pi.root / "etc/hostapd/hostapd.conf", hostapd)
    assert pi.access_point("--migrate", "--yes").returncode == 1
    assert_ok(pi.network("refresh"))
    pi.reboot()
    pi.write(pi.fake / "addr-wlan0", "")
    result = pi.network("boot")
    assert_ok(result)
    assert "Beim Start: eigenes WLAN aus 0.7.x (nicht übernommen)" in result.stdout
    old_own_network_starts(pi)


def old_own_network_starts(pi: Pi) -> None:
    """Nach dem Helfer startet systemd das alte eigene WLAN: hostapd und dnsmasq aus Debian, die feste Adresse."""
    for name in ("hostapd.service", "dnsmasq.service", "stowly-ap-address.service"):
        pi.write(pi.fake / "active" / name, "")
    pi.write(pi.fake / "addr-wlan0", f"{OLD_AP}/24\n")
    pi.forget_calls()


def test_the_home_network_is_refused_while_an_own_network_of_0_7_is_not_taken_over(pi):
    """Seit 0.8.0: Die Übernahme aus 0.7.x scheiterte, das alte eigene WLAN läuft. Scheiterte der Wechsel ins
    Heim-WLAN, brächte der Rückfall es nicht wieder (start_own kennt nur das Eingerichtete), und der Pi wäre bis zum
    nächsten Start ohne WLAN. Also lehnt der Helfer ab, bevor er etwas anhält, mit einem Satz, der den Weg nennt; von
    Hand gleich auf dem Terminal, nicht erst im Journal der Unit."""
    failed_takeover(pi)
    pi.fail("home-fails")
    result = pi.network("home")
    assert result.returncode == 1
    assert (
        "FEHLER: Das eigene WLAN aus 0.7.x ist nicht übernommen: erst access-point.sh mit denselben Angaben, "
        "oder access-point.sh --remove und neu starten.\n"
    ) in result.stderr
    assert "wechselt jetzt" not in result.stdout
    state = pi.state()
    assert (state.mode, state.own_ssid, state.error, state.switching) == (
        NetworkMode.OWN,
        None,
        "not_set_up",
        False,
    )
    assert pi.active("hostapd.service") and pi.active("dnsmasq.service")
    assert pi.address() == f"{OLD_AP}/24"
    assert not any(call.startswith(("systemctl stop", "systemd-run", "ip address")) for call in pi.calls())

    # Ebenso der Auftrag des Druckdienstes (die App bietet ihn ohne own_ssid gar nicht an).
    assert_ok(pi.place(b"mode=home\n"))
    state = pi.state()
    assert (state.mode, state.own_ssid, state.error) == (NetworkMode.OWN, None, "not_set_up")
    assert pi.info().error == network.ERRORS["not_set_up"]
    assert pi.active("hostapd.service") and pi.address() == f"{OLD_AP}/24"
    assert not any(call.startswith("systemctl stop") for call in pi.calls())


def test_remove_takes_an_own_network_of_0_7_that_was_not_taken_over_away_at_the_reboot(pi):
    """Seit 0.8.0: Wie bis 0.7.x, ohne Wechsel. Modus home speichern, die Units aus 0.7.x abschalten, 99-stowly-ap.conf
    entfernen; das alte eigene WLAN läuft bis zum Neustart weiter, danach gilt das Heim-WLAN. Der Hinweis vor der
    Rückfrage sagt das so."""
    failed_takeover(pi)
    asked = pi.access_point("--remove", stdin="n\n")
    assert asked.returncode == 1 and "Abgebrochen, nichts geändert." in asked.stderr
    assert "==> Eigenes WLAN entfernen: Ab dem Neustart ist der Pi im Heim-WLAN" in asked.stdout
    assert "Wie bis 0.7.x gilt das erst ab dem Neustart" in asked.stdout
    assert "wechselt er zuerst" not in asked.stdout
    assert (pi.fake / "enabled" / "hostapd.service").exists()

    result = pi.access_point("--remove", "--yes")
    assert_ok(result)
    assert result.stdout.rstrip().endswith("==> Entfernt. Jetzt neu starten: sudo reboot")
    assert pi.saved().mode is NetworkMode.HOME
    assert not (pi.fake / "enabled" / "hostapd.service").exists() and pi.active("hostapd.service")
    assert not (pi.root / "etc/NetworkManager/conf.d/99-stowly-ap.conf").exists()
    assert not any(call.startswith(("systemctl stop", "systemd-run")) for call in pi.calls())
    # Bis zum Neustart übernimmt install.sh nichts mehr; das alte eigene WLAN behält seine Dateien bis dahin.
    again = pi.access_point("--migrate", "--yes")
    assert_ok(again)
    assert "übernehmen" not in again.stdout and not (pi.etc / "access-point.conf").exists()
    assert (pi.root / "etc/dnsmasq.d/stowly-ap.conf").exists()

    pi.reboot()
    pi.forget_calls()
    result = pi.network("boot")
    assert_ok(result)
    assert "Beim Start: Heim-WLAN.\n" in result.stdout
    assert pi.state().mode is NetworkMode.HOME and not started(pi, "stowly-hostapd.service")
    # Danach räumt install.sh die Reste weg, ohne etwas zu übernehmen.
    assert_ok(pi.access_point("--migrate", "--yes"))
    assert not (pi.root / "etc/dnsmasq.d/stowly-ap.conf").exists()
    assert not (pi.etc / "access-point.conf").exists() and pi.saved().mode is NetworkMode.HOME


def test_after_an_interrupted_takeover_the_home_network_waits_for_install_sh(pi):
    """Seit 0.8.0: Übernahme unterbrochen, das alte eigene WLAN läuft. 99-stowly-ap.conf aus 0.7.x hält NetworkManager
    strikt von wlan0 fern; das heben weder „managed yes“ noch eine Laufzeit-Konfiguration auf (die liest er vor
    /etc). Ein Wechsel ins Heim-WLAN fände also nie eins: Der Helfer lehnt ab, bevor er etwas anhält, bis install.sh
    die Übernahme zu Ende bringt. Danach geht es hin und zurück."""
    interrupted_takeover(pi, saved=True)
    assert_ok(pi.network("boot"))
    old_own_network_starts(pi)
    assert_ok(pi.place(b"mode=home\n"))
    state = pi.state()
    assert (state.mode, state.own_ssid, state.error) == (
        NetworkMode.OWN,
        "Stowly-Keller",
        "takeover_unfinished",
    )
    assert pi.info().error == network.ERRORS["takeover_unfinished"]
    assert pi.active("hostapd.service") and pi.address() == f"{OLD_AP}/24"
    assert not any(call.startswith("systemctl stop") for call in pi.calls())
    by_hand = pi.network("home")
    assert by_hand.returncode == 1
    assert "Die Übernahme des eigenen WLANs aus 0.7.x ist nicht fertig: erst install.sh" in by_hand.stderr
    removed = pi.access_point("--remove", "--yes")
    assert removed.returncode == 1 and "Nichts entfernt." in removed.stderr
    assert (pi.etc / "access-point.conf").exists() and (pi.fake / "enabled" / "hostapd.service").exists()
    assert pi.active("hostapd.service")

    # Nach dem Neustart wieder „Übernahme unterbrochen“.
    pi.reboot()
    result = pi.network("boot")
    assert_ok(result)
    assert "eigenes WLAN aus 0.7.x (Übernahme unterbrochen)" in result.stdout
    old_own_network_starts(pi)
    # install.sh bringt die Übernahme zu Ende; danach geht der Wechsel ins Heim-WLAN, ins eigene und zurück.
    assert_ok(pi.access_point("--migrate", "--yes"))
    assert_ok(pi.place(b"mode=home\n"))
    state = pi.state()
    assert (state.mode, state.error) == (NetworkMode.HOME, None)
    assert not pi.active("hostapd.service")
    assert_ok(pi.place(b"mode=own\n"))
    assert pi.state().mode is NetworkMode.OWN and pi.active("stowly-hostapd.service")
    assert_ok(pi.place(b"mode=home\n"))
    state = pi.state()
    assert (state.mode, state.error) == (NetworkMode.HOME, None)


def test_with_write_protection_access_point_sh_refuses(pi):
    pi.overlay()
    result = pi.access_point("--ssid", "Stowly-Keller", "--password", PASSWORD, "--yes")
    assert result.returncode == 1 and "overlay.sh off" in result.stderr
    assert not (pi.etc / "access-point.conf").exists()


def test_a_bad_address_is_refused_before_anything_changes(pi):
    result = pi.access_point(
        "--ssid", "Stowly-Keller", "--password", PASSWORD, "--address", "8.8.8.8/24", "--yes"
    )
    assert result.returncode == 1
    assert not (pi.etc / "access-point.conf").exists()
    assert not (pi.etc / "network.conf").exists()


def test_a_fixed_address_wins(pi):
    make_certificate(pi.etc / "tls" / "pi.crt", [PI])
    pi.write(pi.etc / "stowly-print.toml", '[https]\ncertificate = "tls/pi.crt"\n')
    result = pi.access_point(
        "--ssid",
        "Stowly-Keller",
        "--password",
        PASSWORD,
        "--address",
        "192.168.50.1/24",
        "--stay-home",
        "--yes",
    )
    assert_ok(result)
    assert "192.168.50.1/24 (fest mit --address)" in result.stdout
    assert_ok(pi.place(b"mode=own\n"))
    assert pi.address() == "192.168.50.1/24"


# --- Übernahme aus 0.7.x --------------------------------------------------------------------------------------------


def install_07(pi: Pi) -> None:
    """Ein mit 0.7.x eingerichteter Pi, der gerade im eigenen WLAN läuft."""
    pi.write(pi.root / "etc/hostapd/hostapd.conf", HOSTAPD_07)
    pi.write(
        pi.root / "etc/dnsmasq.d/stowly-ap.conf",
        "# Stowly-Access-Point, geschrieben von pi/access-point.sh\n",
    )
    pi.write(
        pi.root / "etc/NetworkManager/conf.d/99-stowly-ap.conf",
        "[keyfile]\nunmanaged-devices=interface-name:wlan0\n",
    )
    pi.write(pi.root / "etc/systemd/system/stowly-ap-address.service", address_unit_07())
    pi.write(pi.root / "etc/sysctl.d/99-stowly-ap.conf", "net.ipv4.ip_forward = 0\n")
    for name in ("hostapd.service", "dnsmasq.service", "stowly-ap-address.service"):
        pi.write(pi.fake / "active" / name, "")
        pi.write(pi.fake / "enabled" / name, "")
    pi.write(pi.fake / "addr-wlan0", "10.71.83.1/24\n")
    pi.write(pi.fake / "nm-wlan0", "unmanaged\n")


@pytest.mark.parametrize(
    ("in_etc", "in_run", "strict"),
    [
        ("unmanaged-devices=interface-name:wlan0", None, True),
        ("unmanaged-devices=interface-name:wlan0", "unmanaged-devices-=interface-name:wlan0", True),
        (None, "unmanaged-devices+=interface-name:wlan0", True),
        ("unmanaged-devices=interface-name:eth1", "unmanaged-devices+=interface-name:wlan0", False),
        (None, None, False),
    ],
    ids=["aus-0.7", "minus-zur-laufzeit", "plus-zur-laufzeit", "etc-ersetzt", "keine"],
)
def test_the_fake_network_manager_reads_run_before_etc(pi, in_etc, in_run, strict):
    """Die Attrappe wie NetworkManager.conf(5): /run/NetworkManager/conf.d liest er vor /etc/NetworkManager/conf.d.
    „-=“ zur Laufzeit nimmt wlan0 aus 99-stowly-ap.conf von 0.7.x deshalb nicht heraus, und „=“ unter /etc ersetzt,
    was zur Laufzeit dazukam. Strikt unmanaged hebt „managed yes“ nicht auf. Am Gerät: NetworkManager --print-config."""
    if in_etc is not None:
        pi.write(pi.root / "etc/NetworkManager/conf.d/99-stowly-ap.conf", f"[keyfile]\n{in_etc}\n")
    if in_run is not None:
        pi.write(pi.root / "run/NetworkManager/conf.d/99-stowly-network.conf", f"[keyfile]\n{in_run}\n")
    assert BASH is not None
    environment = {
        **os.environ,
        "PATH": os.pathsep.join([str(pi.bin), str(Path(BASH).parent), os.environ.get("PATH", "")]),
        "STOWLY_PI_ROOT": pi.root.as_posix(),
        "FAKE": pi.fake.as_posix(),
    }
    for command in (
        ["general", "reload", "conf"],
        ["device", "set", "wlan0", "managed", "yes"],
        ["-t", "-f", "DEVICE,TYPE,STATE", "device"],
    ):
        result = subprocess.run(
            [BASH, str(pi.bin / "nmcli"), *command],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
    assert ("wlan0:wifi:unmanaged" in result.stdout) is strict
    assert ("wlan0:wifi:connected" in result.stdout) is not strict


def test_a_setup_of_0_7_is_taken_over_and_keeps_its_mode(pi):
    install_07(pi)
    result = pi.access_point("--migrate", "--yes")
    assert_ok(result)
    setup = access_point.read_setup(pi.etc / "access-point.conf")
    assert setup == access_point.Setup(ssid="Stowly-Keller", password=PASSWORD, channel=11)
    assert pi.saved().mode is NetworkMode.OWN
    for gone in (
        "etc/NetworkManager/conf.d/99-stowly-ap.conf",
        "etc/systemd/system/stowly-ap-address.service",
        "etc/sysctl.d/99-stowly-ap.conf",
    ):
        assert not (pi.root / gone).exists(), gone
    # Das alte eigene WLAN läuft bis zum Neustart weiter, mit seinen Dateien.
    assert (pi.root / "etc/hostapd/hostapd.conf").exists()
    assert (pi.root / "etc/dnsmasq.d/stowly-ap.conf").exists()
    assert pi.active("hostapd.service")
    for name in ("hostapd.service", "dnsmasq.service", "stowly-ap-address.service"):
        assert not (pi.fake / "enabled" / name).exists(), name
    # hostapd aus 0.7.x zuerst: Bis dahin kommt beim Start noch das alte eigene WLAN samt DHCP und Adresse, danach
    # das neue. Endet die Übernahme mittendrin, startet so immer genau eins von beiden.
    disabled = [call for call in pi.calls() if call.startswith("systemctl disable")]
    assert disabled == [
        "systemctl disable hostapd.service",
        "systemctl disable dnsmasq.service",
        "systemctl disable stowly-ap-address.service",
    ]
    state = pi.state()
    assert (state.mode, state.own_ssid) == (NetworkMode.OWN, "Stowly-Keller")
    assert (pi.root / "run/NetworkManager/conf.d/99-stowly-network.conf").exists()

    # Nach dem Neustart schaltet der Helfer, auch wenn die Dateien aus 0.7.x noch liegen: hostapd.service ist aus.
    pi.reboot()
    pi.write(pi.fake / "addr-wlan0", "")
    result = pi.network("boot")
    assert_ok(result)
    assert "Beim Start: eigenes WLAN.\n" in result.stdout
    assert pi.state().mode is NetworkMode.OWN
    assert pi.active("stowly-hostapd.service") and not pi.active("hostapd.service")
    assert pi.address() == "10.71.83.1/24"
    # Der nächste Lauf von install.sh räumt die Reste weg; sonst bleibt alles.
    assert_ok(pi.access_point("--migrate", "--yes"))
    assert not (pi.root / "etc/hostapd/hostapd.conf").exists()
    assert not (pi.root / "etc/dnsmasq.d/stowly-ap.conf").exists()
    assert access_point.read_setup(pi.etc / "access-point.conf") == setup
    assert pi.saved().mode is NetworkMode.OWN


def test_before_the_reboot_the_old_own_network_can_be_left(pi):
    install_07(pi)
    assert_ok(pi.access_point("--migrate", "--yes"))
    assert_ok(pi.place(b"mode=home\n"))
    assert pi.state().mode is NetworkMode.HOME
    assert not pi.active("hostapd.service") and not pi.active("dnsmasq.service")
    assert pi.saved().mode is NetworkMode.HOME


def test_a_removed_setup_of_0_7_is_not_taken_over(pi):
    # 0.7.x ließ nach --remove nur hostapd.conf liegen.
    pi.write(pi.root / "etc/hostapd/hostapd.conf", HOSTAPD_07)
    result = pi.access_point("--migrate", "--yes")
    assert_ok(result)
    assert not (pi.etc / "access-point.conf").exists()
    assert not (pi.etc / "network.conf").exists()
    assert result.stdout == ""


def test_a_fixed_address_of_0_7_stays(pi):
    install_07(pi)
    pi.write(pi.root / "etc/systemd/system/stowly-ap-address.service", address_unit_07("192.168.50.1/24"))
    assert_ok(pi.access_point("--migrate", "--yes"))
    setup = access_point.read_setup(pi.etc / "access-point.conf")
    assert setup is not None and str(setup.address) == "192.168.50.1/24"


def test_a_setup_of_0_7_beside_a_cable_in_the_home_network_keeps_10_71_83_1(pi):
    """Gekoppelt über das Kabel: Die Adresse aus dem Zertifikat ist die von eth0. Mit ihr bliebe der Pi nach dem
    Neustart im Heim-WLAN (own_conflict); bis 0.7.x lief das eigene WLAN unter 10.71.83.1 daneben."""
    install_07(pi)
    make_certificate(pi.etc / "tls" / "pi.crt", [PI, OLD_AP])
    pi.write(pi.etc / "stowly-print.toml", '[https]\ncertificate = "tls/pi.crt"\n')
    pi.write(pi.fake / "addr-eth0", f"{PI}/24\n")
    result = pi.access_point("--migrate", "--yes")
    assert_ok(result)
    assert (
        "Übernommen: „Stowly-Keller“, Kanal 11, Land DE, feste Adresse 10.71.83.1/24 wie bisher "
        f"(eth0 liegt im selben Netz wie {PI} aus dem Zertifikat)"
    ) in result.stdout
    assert "ip -j -4 address" in pi.calls()
    setup = access_point.read_setup(pi.etc / "access-point.conf")
    assert setup == access_point.Setup(
        ssid="Stowly-Keller", password=PASSWORD, channel=11, address=access_point.FALLBACK
    )
    assert pi.saved().mode is NetworkMode.OWN
    # Im Keller: kein Heim-WLAN, nur das Kabel.
    pi.reboot()
    pi.write(pi.fake / "addr-wlan0", "")
    pi.write(pi.fake / "nm-wlan0", "disconnected\n")
    assert_ok(pi.network("boot"))
    state = pi.state()
    assert (state.mode, state.error, state.address) == (NetworkMode.OWN, None, OLD_AP)
    assert pi.address() == "10.71.83.1/24"
    assert pi.active("stowly-hostapd.service") and pi.active("stowly-dnsmasq.service")


@pytest.mark.parametrize(
    "old", [["192.168.7.20", OLD_AP], None], ids=["frueheres-heimnetz", "ohne-zertifikat"]
)
def test_a_setup_of_0_7_taken_over_before_pairing_over_the_cable_keeps_10_71_83_1(pi, old):
    """install.sh übernimmt vor dem Koppeln, hier mit einem Zertifikat aus einem früheren Heimnetz oder ohne
    eins. Das Koppeln danach läuft über das Kabel (wlan0 sendet ja das eigene WLAN) und setzt dessen Adresse an
    die erste Stelle des Zertifikats. Ihr Netz ist das von eth0: Ohne 10.71.83.1/24 bliebe der Pi nach dem
    Neustart im Heim-WLAN (own_conflict)."""
    install_07(pi)
    if old is not None:
        make_certificate(pi.etc / "tls" / "pi.crt", old)
        pi.write(pi.etc / "stowly-print.toml", '[https]\ncertificate = "tls/pi.crt"\n')
    pi.write(pi.fake / "addr-eth0", "192.168.1.30/24\n")
    result = pi.access_point("--migrate", "--yes")
    assert_ok(result)
    assert (
        "Übernommen: „Stowly-Keller“, Kanal 11, Land DE, feste Adresse 10.71.83.1/24 wie bisher "
        "(eth0 hängt mit 192.168.1.30/24 im Heimnetz)"
    ) in result.stdout
    setup = access_point.read_setup(pi.etc / "access-point.conf")
    assert setup is not None and setup.address == access_point.FALLBACK
    # Das Koppeln im selben Lauf von install.sh: Stowly stellt das Zertifikat für die Adresse über das Kabel aus.
    make_certificate(pi.etc / "tls" / "pi.crt", ["192.168.1.30", OLD_AP])
    pi.write(pi.etc / "stowly-print.toml", '[https]\ncertificate = "tls/pi.crt"\n')
    # Im Keller: kein Heim-WLAN, nur das Kabel.
    pi.reboot()
    pi.write(pi.fake / "addr-wlan0", "")
    pi.write(pi.fake / "nm-wlan0", "disconnected\n")
    assert_ok(pi.network("boot"))
    state = pi.state()
    assert (state.mode, state.error, state.address) == (NetworkMode.OWN, None, OLD_AP)
    assert pi.address() == "10.71.83.1/24"
    assert pi.active("stowly-hostapd.service") and pi.active("stowly-dnsmasq.service")


def test_a_setup_of_0_7_without_a_cable_takes_the_address_of_the_certificate(pi):
    """Ohne zweite Schnittstelle (etwa ein Pi Zero W) gilt die neue gleiche Adresse: die aus dem Zertifikat."""
    install_07(pi)
    make_certificate(pi.etc / "tls" / "pi.crt", [PI, OLD_AP])
    pi.write(pi.etc / "stowly-print.toml", '[https]\ncertificate = "tls/pi.crt"\n')
    result = pi.access_point("--migrate", "--yes")
    assert_ok(result)
    assert "Übernommen: „Stowly-Keller“, Kanal 11, Land DE\n" in result.stdout
    setup = access_point.read_setup(pi.etc / "access-point.conf")
    assert setup is not None and setup.address is None
    pi.reboot()
    pi.write(pi.fake / "addr-wlan0", "")
    pi.write(pi.fake / "nm-wlan0", "disconnected\n")
    assert_ok(pi.network("boot"))
    state = pi.state()
    assert (state.mode, state.error, state.address) == (NetworkMode.OWN, None, PI)
    assert pi.address() == f"{PI}/28"


def test_an_own_network_of_0_7_that_was_not_taken_over_shows_as_it_is(pi):
    """Von Hand bearbeitet, ohne die Kennzeile von 0.7.x: Die Übernahme lehnt ab, und das alte eigene WLAN
    startet weiter bei jedem Start von selbst, nach dem Helfer. Umschalten geht nicht, also kein own_ssid."""
    install_07(pi)
    pi.write(
        pi.root / "etc/hostapd/hostapd.conf",
        HOSTAPD_07.replace("geschrieben von pi/access-point.sh", "Keller"),
    )
    assert pi.access_point("--migrate", "--yes").returncode == 1
    assert not (pi.etc / "access-point.conf").exists()
    assert (pi.fake / "enabled" / "hostapd.service").exists()
    # Wie install.sh danach: Bis zum Neustart läuft das alte WLAN, und es kommt danach wieder.
    assert_ok(pi.network("refresh"))
    state = pi.state()
    assert (state.mode, state.own_ssid, state.persistent) == (NetworkMode.OWN, None, True)

    pi.reboot()
    pi.forget_calls()
    pi.write(pi.fake / "addr-wlan0", "")
    pi.write(pi.fake / "nm-wlan0", "unmanaged\n")  # 99-stowly-ap.conf aus 0.7.x gilt weiter
    result = pi.network("boot")
    assert_ok(result)
    assert "Beim Start: eigenes WLAN aus 0.7.x (nicht übernommen)" in result.stdout
    assert not started(pi, "stowly-hostapd.service") and not any("managed" in call for call in pi.calls())
    # Danach startet systemd das alte eigene WLAN (hostapd und dnsmasq aus Debian, die feste Adresse).
    for name in ("hostapd.service", "dnsmasq.service", "stowly-ap-address.service"):
        pi.write(pi.fake / "active" / name, "")
    pi.write(pi.fake / "addr-wlan0", "10.71.83.1/24\n")
    state = pi.state()
    assert (state.mode, state.own_ssid, state.persistent, state.error) == (NetworkMode.OWN, None, True, None)
    info = pi.info()  # wie in /v1/health; ohne own_ssid bietet die App kein Umschalten an
    assert (info.mode, info.own_ssid, info.persistent, info.switching) == (NetworkMode.OWN, None, True, False)
    assert pi.network("status", "--short").stdout == "WLAN: eigenes WLAN, gilt auch nach Strom aus und an\n"
    lines = pi.network("status").stdout.splitlines()
    assert "Eigenes WLAN: läuft, aber nicht mit access-point.sh eingerichtet" in lines[3]


def test_access_point_sh_after_a_failed_takeover_replaces_the_old_own_network(pi):
    """Die Übernahme scheiterte, das alte eigene WLAN läuft noch. access-point.sh mit denselben Angaben löst es ab:
    Seine Dateien bleiben bis zum Neustart liegen, hostapd.service ist aber aus. Beim Start schaltet der Helfer."""
    install_07(pi)
    pi.write(
        pi.root / "etc/hostapd/hostapd.conf",
        HOSTAPD_07.replace("geschrieben von pi/access-point.sh", "Keller"),
    )
    assert pi.access_point("--migrate", "--yes").returncode == 1
    result = pi.access_point("--ssid", "Stowly-Keller", "--password", PASSWORD, "--channel", "11", "--yes")
    assert_ok(result)
    assert "Das eigene WLAN aus 0.7.x ist abgelöst" in result.stdout
    for leftover in ("etc/dnsmasq.d/stowly-ap.conf", "etc/hostapd/hostapd.conf"):
        assert (pi.root / leftover).exists(), leftover
    for name in ("hostapd.service", "dnsmasq.service", "stowly-ap-address.service"):
        assert not (pi.fake / "enabled" / name).exists(), name
    pi.reboot()
    pi.write(pi.fake / "addr-wlan0", "")
    result = pi.network("boot")
    assert_ok(result)
    assert "Beim Start: eigenes WLAN.\n" in result.stdout
    state = pi.state()
    assert (state.mode, state.own_ssid, state.error) == (NetworkMode.OWN, "Stowly-Keller", None)
    assert pi.active("stowly-hostapd.service") and pi.active("stowly-dnsmasq.service")


def interrupted_takeover(pi: Pi, *, saved: bool) -> None:
    """install.sh endete mitten in der Übernahme aus 0.7.x, bevor sie hostapd.service abschaltete: Eingerichtet ist
    schon (mit ``saved`` auch gespeichert), die Units aus 0.7.x sind noch eingeschaltet. Dann Strom aus und an."""
    install_07(pi)
    pi.set_up(channel=11)
    if saved:
        pi.save("own")
    pi.reboot()
    pi.forget_calls()
    pi.write(pi.fake / "addr-wlan0", "")
    pi.write(pi.fake / "nm-wlan0", "unmanaged\n")  # 99-stowly-ap.conf aus 0.7.x gilt weiter


@pytest.mark.parametrize("saved", [True, False], ids=["gespeichert", "noch-nicht-gespeichert"])
def test_at_boot_a_takeover_that_ended_early_leaves_wlan0_to_the_old_own_network(pi, saved):
    """Gleich nach dem Helfer startet systemd das alte eigene WLAN, mit hostapd und dnsmasq aus Debian. Ein zweites
    hostapd an wlan0 ginge nicht gut: Der Helfer startet keins und meldet das alte eigene WLAN."""
    interrupted_takeover(pi, saved=saved)
    result = pi.network("boot")
    assert_ok(result)
    assert (
        "Beim Start: eigenes WLAN aus 0.7.x (Übernahme unterbrochen); install.sh noch einmal laufen lassen."
        in result.stdout
    )
    assert not started(pi, "stowly-hostapd.service") and not started(pi, "stowly-dnsmasq.service")
    assert not any("managed" in call or call.startswith("ip address") for call in pi.calls())
    state = pi.state()
    assert (state.mode, state.own_ssid, state.error, state.switching) == (
        NetworkMode.OWN,
        "Stowly-Keller",
        None,
        False,
    )
    if saved:
        assert state.persistent

    # Der nächste Lauf von install.sh bringt die Übernahme zu Ende, während das alte eigene WLAN läuft.
    for name in ("hostapd.service", "dnsmasq.service", "stowly-ap-address.service"):
        pi.write(pi.fake / "active" / name, "")
    pi.write(pi.fake / "addr-wlan0", f"{OLD_AP}/24\n")
    assert_ok(pi.access_point("--migrate", "--yes"))
    assert pi.saved().mode is NetworkMode.OWN
    assert not (pi.fake / "enabled" / "hostapd.service").exists()
    # Ab dem nächsten Start schaltet der Helfer.
    pi.reboot()
    pi.write(pi.fake / "addr-wlan0", "")
    assert_ok(pi.network("boot"))
    assert pi.state().mode is NetworkMode.OWN
    assert pi.active("stowly-hostapd.service") and not pi.active("hostapd.service")


def test_at_boot_without_the_hostapd_conf_of_0_7_the_helper_brings_the_own_network(pi):
    """Ohne /etc/hostapd/hostapd.conf startet hostapd aus Debian nicht. Ist schon eingerichtet und gespeichert, bringt
    dann der Helfer das eigene WLAN, auch wenn die Units aus 0.7.x noch eingeschaltet sind."""
    interrupted_takeover(pi, saved=True)
    (pi.root / "etc/hostapd/hostapd.conf").unlink()
    result = pi.network("boot")
    assert_ok(result)
    assert "Beim Start: eigenes WLAN.\n" in result.stdout
    assert pi.state().mode is NetworkMode.OWN and pi.active("stowly-hostapd.service")
