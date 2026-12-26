#!/usr/bin/env bash
# Stowly-Druckdienst auf dem Raspberry Pi installieren.
#
# Für Raspberry Pi OS Lite (Trixie, Python 3.13), auch auf dem Pi Zero W (32 Bit). Anleitung:
# pi/README.md. In der Zielumgebung ungetestet; die Prüfliste steht in der Anleitung.
#
#   sudo bash pi/install.sh --pair http://192.168.1.10:8010 ABCD-EFGH   # koppeln (Befehl aus der App)
#   sudo bash pi/install.sh --origin https://stowly.home                # von Hand
#   sudo bash pi/install.sh --origin https://stowly.home --cert pi.crt --key pi.key
#   sudo bash pi/install.sh --offline        # erneut, ohne Internet (Aktualisieren)
#
# --pair ruft das Startskript des Stowly-Servers auf (curl … /api/pi/install.sh | sudo sh -s -- CODE,
# docs/sync-protokoll.md 11.8): Der Pi meldet sich gleich bei Stowly, installiert, was fehlt, koppelt
# sich (Zertifikat, Token, Drucker in Stowly), startet den Dienst und prüft ihn samt Testetikett.
# Ein zweiter Lauf mit neuem Code koppelt neu, ohne alles neu zu installieren.
#
# Was das Skript tut, sagt es vor jedem Schritt. Es ist wiederholbar: Ein zweiter Lauf bringt
# Programm, Dienst und Regeln auf den Stand dieses Ordners und lässt eine vorhandene
# Konfiguration samt Token stehen; mit --cert stellt er nur [https] auf das neue Zertifikat. Bei einem
# Fehler bricht es ab (Exit-Code 1). Seit 0.8.0 hält es auch bewusst an, mit Exit-Code 3 und einer Meldung,
# wie es weitergeht: bei Schreibschutz und wenn das Koppeln ein Zertifikat ersetzen würde, das nicht von
# Stowly stammt. Konfiguration und Zertifikate bleiben dann, wie sie sind.
#
# Es braucht Internet für fehlende Pakete (Debian/Raspberry Pi) und die Brother-Bibliothek von PyPI,
# außer mit --offline. Das eigene WLAN richtet es nicht ein: Das geht danach in Stowly (auf der Karte des
# Druckers mit „WLAN des Pi …“, seit 0.9.0) oder mit access-point.sh, umschalten dann in der App oder mit
# network.sh, ohne Neustart (seit 0.8.0).
set -euo pipefail
# Python läuft überall mit -P: Der Arbeitsordner (etwa das Home des Benutzers) kommt so nicht in
# sys.path, und keine Datei dort ersetzt ein Modul wie json oder ssl. (python3 --version braucht es nicht.)

# Nur für Tests: alle Orte unter einem anderen Wurzelverzeichnis (die Befehle kommen dann aus dem PATH).
ROOT="${STOWLY_PI_ROOT:-}"
PREFIX="$ROOT/opt/stowly-print"
CONFIG_DIR="$ROOT/etc/stowly-print"
CONFIG="$CONFIG_DIR/stowly-print.toml"
TLS_DIR="$CONFIG_DIR/tls"
# Seit 0.8.0: Ein eigenes Zertifikat (--cert, cert --own) liegt hier und nicht in tls/; neu koppeln ersetzt
# nur, was in tls/ liegt.
OWN_DIR="$CONFIG_DIR/eigen"
STATE_DIR=/var/lib/stowly-print
SERVICE_USER=stowly-print
UNIT="$ROOT/etc/systemd/system/stowly-print.service"
UDEV_RULE="$ROOT/etc/udev/rules.d/99-stowly-brother.rules"
JOURNALD_CONF="$ROOT/etc/systemd/journald.conf.d/stowly.conf"
# Das eigene WLAN aus 0.7.x: Solange es diese Datei gibt, startet es beim Start von selbst (access-point.sh
# --migrate übernimmt es ins neue Schema).
OLD_AP_MARKER="$ROOT/etc/dnsmasq.d/stowly-ap.conf"
# Exit-Code für „bewusst angehalten, nichts geändert" (seit 0.8.0), wie pairing.STOPPED im Druckdienst.
STOPPED=3
# Seit 0.8.0: der WLAN-Helfer (pi/network.sh) und seine Units. hostapd und dnsmasq starten nur durch ihn.
NETWORK_UNITS=(
  stowly-network.service stowly-network-request.path stowly-network-request.service
  stowly-hostapd.service stowly-dnsmasq.service
)
# Modus und Reichweite des WLAN-Helfers, wie sie nach Strom aus und an gelten (network.sh, access-point.sh).
NETWORK_SAVED="$CONFIG_DIR/network.conf"
# Hier legt der Druckdienst seine Aufträge an den Helfer ab; stowly-network-request.path startet ihn damit.
NETWORK_REQUEST="$ROOT/run/stowly-print/network-request"
# So lange wartet apt auf eine Sperre: Gleich nach dem ersten Start lädt apt-daily im Hintergrund.
APT_LOCK_TIMEOUT=300

# Alle gibt es in Trixie für arm64 (Debian) und armhf (Raspbian, Zero W); geprüft am 14.11.2026
# in den Paketlisten von Debian (qa.debian.org/madison.php), raspbian.raspberrypi.com und
# archive.raspberrypi.com. python3-setuptools (78.1.1) baut Druckdienst und packbits
# (--no-build-isolation), ohne dass pip etwas ungeprüft lädt. overlayroot braucht erst
# overlay.sh, ganz am Ende, wenn es im WLAN des Pi kein Internet mehr gibt; raspi-config holte es
# sonst aus dem Netz. iw (seit 0.8.0: Reichweite und Prüfung des eigenen WLANs) gehört zum Image von
# Raspberry Pi OS; in der Liste steht es für schlanke Images ohne.
PACKAGES=(
  python3-pil python3-usb python3-segno python3-starlette python3-uvicorn
  python3-venv python3-setuptools
  fonts-dejavu-core libusb-1.0-0 openssl qrencode
  hostapd dnsmasq iw overlayroot
)

ORIGINS=()
MODEL="QL-800"
MODEL_SET=0
ADDRESS="usb://04f9"
ADDRESS_SET=0
CERT=""
KEY=""
WITH_BROTHER=1
OFFLINE=0
# Koppeln (--pair): Adresse des Stowly-Servers und Code. --address ist die Adresse des Druckers.
PAIR_SERVER=""
PAIR_CODE=""

usage() {
  cat <<'EOF'
Aufruf: sudo bash pi/install.sh [Angaben]

  --pair SERVER CODE   mit Stowly koppeln, etwa --pair http://192.168.1.10:8010 ABCD-EFGH
                       (so ruft es der Befehl aus der App auf; Zertifikat, Token und Ursprünge
                       kommen dann von Stowly, --cert und --key entfallen)
  --origin URL         Ursprung der App, die direkt drucken darf, z. B. https://stowly.home
                       (mehrfach möglich; von Hand nur beim ersten Lauf, danach in der
                       Konfiguration; mit --pair zusätzlich zu denen von Stowly)
  --model NAME         Modell des Druckers (Vorgabe QL-800; auch QL-810W, QL-820NWB, QL-570,
                       QL-600 und die übrigen der Brother-Bibliothek; ohne --pair nur beim
                       ersten Lauf, danach in der Konfiguration; mit --pair nur, wenn das
                       Koppeln für diesen Drucker kein Modell erkennt (pi/README.md))
  --address ADRESSE    Adresse des Druckers (Vorgabe usb://04f9 = erster Brother am USB;
                       bei mehreren am USB usb://04f9:209b, im Netz tcp://192.168.1.60:9100;
                       ohne --pair nur beim ersten Lauf, mit --pair nur für eine neue
                       Konfiguration, danach in der Konfiguration)
  --cert DATEI         eigenes Zertifikat für HTTPS samt Kette (etwa aus pi/make-cert.sh), zusammen
                       mit --key; geprüft und abgelegt wie mit cert --own: nach /etc/stowly-print/eigen,
                       [https] zeigt darauf (nicht mit --pair, dann danach cert --own)
  --key DATEI          Schlüssel dazu, ohne Kennwort
  --without-brother    ohne die Brother-Bibliothek (nur Bild-Treiber)
  --offline            ohne Internet: keine Pakete, keine Brother-Bibliothek laden, nur das
                       Programm aus diesem Ordner neu einspielen (zum Aktualisieren)
  -h, --help           diese Hilfe
EOF
}

step() { printf '\n==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
fail() {
  printf '\nFEHLER: %s\n' "$*" >&2
  exit 1
}
# Seit 0.8.0: bewusst angehalten. Kein Fehler; die Meldung darüber sagt, was zu tun ist.
stopped() {
  printf '\n%s\n' "$*" >&2
  exit "$STOPPED"
}

CALL="$0 $*"
while [ $# -gt 0 ]; do
  case "$1" in
    --pair)
      [ $# -ge 3 ] || fail "--pair braucht Server und Code, etwa --pair http://192.168.1.10:8010 ABCD-EFGH"
      PAIR_SERVER="$2"
      PAIR_CODE="$3"
      shift 3
      ;;
    --origin | --model | --address | --cert | --key)
      [ $# -ge 2 ] || fail "$1 braucht einen Wert (Hilfe: --help)"
      case "$1" in
        --origin) ORIGINS+=("$2") ;;
        --model) MODEL="$2"; MODEL_SET=1 ;;
        --address) ADDRESS="$2"; ADDRESS_SET=1 ;;
        --cert) CERT="$2" ;;
        --key) KEY="$2" ;;
      esac
      shift 2
      ;;
    --without-brother) WITH_BROTHER=0; shift ;;
    --offline) OFFLINE=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) fail "Unbekannte Angabe: $1 (Hilfe: --help)" ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"

# ---------------------------------------------------------------- Angaben prüfen
step "Angaben prüfen"
[ "$(id -u)" -eq 0 ] || fail "Bitte mit sudo starten: sudo bash $CALL"
[ -f "$REPO_DIR/print/pyproject.toml" ] || fail "Neben pi/ fehlt der Ordner print/ ($REPO_DIR/print). Bitte den ganzen Ordner auf den Pi kopieren."
for origin in "${ORIGINS[@]}"; do
  [[ "$origin" =~ ^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?$ ]] \
    || fail "--origin $origin: erwartet Schema und Rechner ohne Pfad, etwa https://stowly.home"
done
[[ "$MODEL" =~ ^[A-Za-z0-9-]{2,40}$ ]] || fail "--model $MODEL ist kein Modellname (etwa QL-800)."
[[ "$ADDRESS" =~ ^(usb|tcp)://[A-Za-z0-9.:_/-]+$ ]] || fail "--address $ADDRESS: erwartet usb://04f9:209b oder tcp://Adresse:9100"
if [ -n "$PAIR_SERVER" ]; then
  [[ "$PAIR_SERVER" =~ ^https?://([A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(:[0-9]{1,5})?$ ]] \
    || fail "--pair $PAIR_SERVER: erwartet die Adresse von Stowly, etwa http://192.168.1.10:8010"
  [[ "$PAIR_CODE" =~ ^[A-Za-z0-9\ -]{8,20}$ ]] || fail "--pair: '$PAIR_CODE' ist kein Kopplungscode (etwa ABCD-EFGH)."
  [ -z "$CERT$KEY" ] || fail "--cert und --key passen nicht zu --pair: Das Zertifikat kommt beim Koppeln von Stowly. Ein eigenes spielt danach cert --own ein (pi/README.md, „Eigenes Zertifikat\")."
elif [ -n "$CERT$KEY" ]; then
  [ -n "$CERT" ] && [ -n "$KEY" ] || fail "--cert und --key gehören zusammen."
  [ -f "$CERT" ] || fail "Zertifikat $CERT gibt es nicht."
  [ -f "$KEY" ] || fail "Schlüssel $KEY gibt es nicht."
fi
note "Ordner: $REPO_DIR"
if [ -n "$PAIR_SERVER" ]; then
  note "Koppeln mit Stowly unter $PAIR_SERVER"
else
  note "Drucker: $MODEL an $ADDRESS"
fi
if [ ${#ORIGINS[@]} -gt 0 ]; then
  note "Ursprünge der App: ${ORIGINS[*]}"
fi

# ---------------------------------------------------------------- System
step "System prüfen"
# shellcheck disable=SC1091
. "$ROOT/etc/os-release"
note "System: ${PRETTY_NAME:-unbekannt}, Architektur $(uname -m)"
if [ "${VERSION_CODENAME:-}" != "trixie" ]; then
  note "Hinweis: gedacht für Raspberry Pi OS Trixie; hier ist es ${VERSION_CODENAME:-unbekannt}. Weiter auf eigene Gefahr."
fi
python3 -P -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' \
  || fail "Python 3.12 oder neuer wird gebraucht (gefunden: $(python3 --version 2>&1))."
note "$(python3 --version)"

# Seit 0.8.0, ohne --pair (mit --pair prüft das pair --start unten): Bei Schreibschutz wäre alles, was dieses
# Skript schreibt, nach dem nächsten Neustart fort. Dieselbe Prüfung wie beim Koppeln, mit dem python3 des
# Systems und dem Druckdienst aus diesem Ordner; installiert ist noch nichts.
if [ -z "$PAIR_SERVER" ]; then
  # overlay.sh aus einer früheren Installation; ohne sie (Schreibschutz über raspi-config) das aus diesem Ordner.
  overlay="/opt/stowly-print/pi/overlay.sh"
  [ -f "$PREFIX/pi/overlay.sh" ] || overlay="$SCRIPT_DIR/overlay.sh"
  status=0
  PYTHONPATH="$REPO_DIR/print" PYTHONDONTWRITEBYTECODE=1 \
    python3 -P - "$ROOT/" "sudo bash $CALL" "$overlay" <<'PYEOF' || status=$?
import sys
from pathlib import Path

from stowly_print import pairing

root, call, overlay = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
if pairing.write_protection(root):
    again = f"noch einmal: {call}"
    off = f"sudo bash {overlay} off"
    print(pairing.PROTECTED.format(what="install.sh", again=again, off=off, overlay=overlay), file=sys.stderr)
    sys.exit(pairing.STOPPED)
PYEOF
  case "$status" in
    0) ;;
    "$STOPPED") stopped "Angehalten, geändert ist nichts (Meldung oben)." ;;
    *) fail "Der Schreibschutz ließ sich nicht prüfen (Meldung oben)." ;;
  esac
fi

# Seit 0.8.0: --cert und --key prüft cert --own selbst, vor allem anderen (nur prüfen, nichts ändern). So bricht
# ein Zertifikat, das nicht taugt, ab, bevor dieses Skript etwas installiert oder überschreibt. Abgelegt wird es
# unten, bei der Konfiguration, mit demselben Befehl.
if [ -n "$CERT" ]; then
  step "Eigenes Zertifikat prüfen (wie cert --own)"
  PYTHONPATH="$REPO_DIR/print" PYTHONDONTWRITEBYTECODE=1 \
    python3 -P -m stowly_print cert --own "$CERT" "$KEY" --check --config "$CONFIG" --tls-dir "$TLS_DIR" \
    >/dev/null || fail "--cert $CERT und --key $KEY taugen nicht für HTTPS (Grund oben). Geändert ist nichts."
  note "$CERT und $KEY taugen für HTTPS; sie kommen nach $OWN_DIR."
fi

# ---------------------------------------------------------------- Bei Stowly melden
if [ -n "$PAIR_SERVER" ]; then
  if systemctl is-active --quiet stowly-hostapd.service 2>/dev/null \
    || systemctl is-active --quiet hostapd.service 2>/dev/null; then
    step "Hinweis: Der Pi ist gerade in seinem eigenen WLAN"
    # Den Weg nennt, was installiert ist, nicht die Unit, die läuft: Nach install.sh --offline läuft bis zum
    # Neustart noch hostapd.service aus 0.7.x, und network.sh home geht schon.
    if [ -f "$PREFIX/pi/network.sh" ]; then
      note "Von dort erreicht er den Stowly-Server meist nicht. Dann zuerst in Stowly aufs Heim-WLAN umschalten"
      note "(Drucker → „WLAN des Pi …\") oder per SSH: sudo bash $PREFIX/pi/network.sh home"
      note "und danach den Befehl aus der App wiederholen. Das eigene WLAN bleibt eingerichtet."
    else
      # Bis 0.7.x gibt es weder network.sh noch das Umschalten in der App (pi/README.md, „Neu koppeln“).
      note "Von dort erreicht er den Stowly-Server meist nicht, und ein Druckdienst vor 0.8.0 kann nicht umschalten."
      note "Dann einmal wie bis 0.7.x: sudo bash $PREFIX/pi/access-point.sh --remove, neu starten, den Befehl"
      note "aus der App wiederholen, danach das eigene WLAN mit denselben Angaben neu einrichten, in der App oder"
      note "mit access-point.sh (pi/README.md, „Neu koppeln“)."
    fi
  fi
  step "Bei Stowly melden ($PAIR_SERVER)"
  # Noch mit dem python3 des Systems und dem Druckdienst aus diesem Ordner: Installiert ist noch nichts.
  # Exit-Code 3 (seit 0.8.0): Es hielt bewusst an, bei Schreibschutz oder einem Zertifikat in tls/, das nicht
  # von Stowly stammt. Die Meldung sagt, wie es weitergeht; geändert ist nichts, der Code aus der App gilt weiter.
  status=0
  PYTHONPATH="$REPO_DIR/print" PYTHONDONTWRITEBYTECODE=1 \
    python3 -P -m stowly_print pair --start --server "$PAIR_SERVER" --code "$PAIR_CODE" || status=$?
  case "$status" in
    0) ;;
    "$STOPPED") stopped "Angehalten, geändert ist nichts (Meldung oben)." ;;
    *) fail "Koppeln abgebrochen (Meldung oben)." ;;
  esac
fi

# ---------------------------------------------------------------- Pakete
missing=()
for package in "${PACKAGES[@]}"; do
  dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -q "install ok installed" || missing+=("$package")
done
if [ ${#missing[@]} -eq 0 ]; then
  step "Pakete: alle schon installiert"
elif [ "$OFFLINE" -eq 1 ]; then
  fail "Es fehlen Pakete: ${missing[*]}. Einmal mit Internet ohne --offline laufen lassen."
else
  step "Fehlende Pakete installieren: ${missing[*]}"
  export DEBIAN_FRONTEND=noninteractive
  updated=0
  for attempt in 1 2 3 4 5 6; do
    if apt-get -o DPkg::Lock::Timeout="$APT_LOCK_TIMEOUT" update; then
      updated=1
      break
    fi
    note "apt ist belegt oder das Netz fehlt; neuer Versuch in 20 Sekunden ($attempt von 6)."
    sleep 20
  done
  [ "$updated" -eq 1 ] || fail "apt-get update ging nicht (Meldungen oben). Hat der Pi Internet?"
  apt-get -o DPkg::Lock::Timeout="$APT_LOCK_TIMEOUT" install -y --no-install-recommends "${missing[@]}"
fi

if [ -f "$OLD_AP_MARKER" ]; then
  # Das eigene WLAN aus 0.7.x läuft womöglich gerade; es bleibt bis zum nächsten Neustart (siehe unten).
  # Nach `access-point.sh --remove` sind beide schon aus: Hier ändert sich an ihnen nichts.
  step "Eigenes WLAN aus 0.7.x: hostapd und dnsmasq bleiben, wie sie sind, bis zum Neustart"
else
  # Debian maskiert hostapd beim Installieren, solange es keine Konfiguration gibt; dnsmasq
  # startet dagegen gleich, mit der Vorgabe von Debian als DNS-Weiterleitung. Je für sich, damit
  # das eine das andere nicht aufhält. Seit 0.8.0 bleiben beide Dienste von Debian immer aus: Das eigene
  # WLAN startet der WLAN-Helfer mit eigenen Units (stowly-hostapd, stowly-dnsmasq).
  step "hostapd und dnsmasq von Debian ruhen; das eigene WLAN startet nur der WLAN-Helfer"
  systemctl disable --now hostapd.service 2>/dev/null || true
  systemctl disable --now dnsmasq.service 2>/dev/null || true
fi

# ---------------------------------------------------------------- Benutzer
step "Benutzer $SERVICE_USER (ohne Anmeldung, in der Gruppe plugdev)"
if id -u "$SERVICE_USER" >/dev/null 2>&1; then
  note "gibt es schon"
else
  useradd --system --user-group --home-dir "$STATE_DIR" --no-create-home --shell /usr/sbin/nologin "$SERVICE_USER"
fi
usermod -a -G plugdev "$SERVICE_USER"

# ---------------------------------------------------------------- Programm
step "Programm nach $PREFIX (venv mit den Systempaketen)"
install -d -m 755 "$PREFIX"
if [ ! -x "$PREFIX/venv/bin/python" ]; then
  python3 -P -m venv --system-site-packages "$PREFIX/venv"
fi
build="$(mktemp -d)"
trap 'rm -rf "$build"' EXIT
cp -r "$REPO_DIR/print" "$build/print"
rm -rf "$build/print/build" "$build/print/"*.egg-info
# Nur das Paket selbst, ohne nachzuladen: Pillow, segno, Starlette und uvicorn kommen vom System.
PIP_CONFIG_FILE=/dev/null "$PREFIX/venv/bin/pip" install --no-cache-dir --no-deps --no-build-isolation \
  --no-index --force-reinstall "$build/print"

# Sind genau die festgelegten Versionen der Brother-Bibliothek schon da? Dann braucht es kein Internet.
brother_installed() {
  "$PREFIX/venv/bin/python" -P - "$REPO_DIR/print/requirements-brother.txt" <<'PYEOF'
import importlib.metadata as meta
import re
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    wanted = dict(re.findall(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)", handle.read(), re.MULTILINE))
try:
    present = all(meta.version(name) == version for name, version in wanted.items())
except meta.PackageNotFoundError:
    present = False
sys.exit(0 if wanted and present else 1)
PYEOF
}

if [ "$WITH_BROTHER" -eq 0 ]; then
  step "Brother-Bibliothek: übersprungen (--without-brother)"
elif brother_installed; then
  step "Brother-Bibliothek: schon da, in den festgelegten Versionen"
elif [ "$OFFLINE" -eq 1 ]; then
  step "Brother-Bibliothek: übersprungen (--offline), die vorhandene bleibt"
else
  step "Brother-Bibliothek von PyPI, auf Version und Prüfsumme festgelegt (print/requirements-brother.txt)"
  # Nur PyPI, nicht piwheels: Dessen Dateien haben andere Prüfsummen. packbits gibt es nur als
  # Quellpaket; --no-build-isolation baut es mit python3-setuptools, statt setuptools ungeprüft
  # in eine eigene Bau-Umgebung zu laden.
  PIP_CONFIG_FILE=/dev/null "$PREFIX/venv/bin/pip" install --no-cache-dir --no-deps --no-build-isolation \
    --require-hashes --index-url https://pypi.org/simple -r "$REPO_DIR/print/requirements-brother.txt"
fi

step "Prüfen, was der Dienst importiert"
"$PREFIX/venv/bin/python" -P - <<'PYEOF'
import importlib.metadata as meta
import sys

import PIL, segno, starlette, uvicorn  # noqa: F401
import stowly_print

print(f"    Python {sys.version.split()[0]}, stowly_print {stowly_print.__version__}, "
      f"Starlette {starlette.__version__}, uvicorn {uvicorn.__version__}, "
      f"Pillow {PIL.__version__}, segno {segno.__version__}")
try:
    import brother_ql  # noqa: F401
    import usb  # noqa: F401
    print(f"    brother_ql_next {meta.version('brother_ql_next')}, pyusb {meta.version('pyusb')}")
except ImportError as exc:
    print(f"    Brother-Bibliothek fehlt ({exc}): Brother-Drucker melden 'config'.")
PYEOF

# ---------------------------------------------------------------- Drucker am USB
step "udev-Regel für Brother-Drucker (Hersteller 04f9)"
install -m 644 "$SCRIPT_DIR/99-stowly-brother.rules" "$UDEV_RULE"
udevadm control --reload-rules
udevadm trigger --subsystem-match=usb --action=add || true

# ---------------------------------------------------------------- Skripte für später
step "Skripte und Anleitung nach $PREFIX/pi (access-point.sh, network.sh, overlay.sh, make-cert.sh)"
install -d -m 755 "$PREFIX/pi"
for file in "$SCRIPT_DIR"/*.sh; do
  install -m 755 "$file" "$PREFIX/pi/$(basename "$file")"
done
install -m 644 "$SCRIPT_DIR/README.md" "$PREFIX/pi/README.md"

# ---------------------------------------------------------------- Konfiguration (von Hand)
install -d -m 755 "$CONFIG_DIR"
NEW_TOKEN=""
if [ -z "$PAIR_SERVER" ]; then
  step "Konfiguration $CONFIG"
  if [ -f "$CONFIG" ] && [ -n "$CERT" ]; then
    note "gibt es schon; Token, Ursprünge und Drucker bleiben, [https] nutzt gleich das Zertifikat aus --cert."
  elif [ -f "$CONFIG" ]; then
    note "gibt es schon; sie bleibt, wie sie ist (Token, Ursprünge, Drucker)."
    if [ -f "$TLS_DIR/pi.crt" ] && ! grep -q '^\[https\]' "$CONFIG"; then
      note "Hinweis: Ein Zertifikat liegt bereit, die Konfiguration nennt aber kein [https] (README, „Konfiguration\")."
    fi
  else
    NEW_TOKEN="$(python3 -P -c 'import secrets; print(secrets.token_urlsafe(24))')"
    HTTPS_CERT=""
    HTTPS_KEY=""
    if [ -n "$CERT" ]; then
      # Seit 0.8.0 gleich auf eigen/: cert --own legt die Dateien gleich danach dorthin.
      HTTPS_CERT="$OWN_DIR/pi.crt"
      HTTPS_KEY="$OWN_DIR/pi.key"
    elif [ -f "$TLS_DIR/pi.crt" ] && [ -f "$TLS_DIR/pi.key" ]; then
      HTTPS_CERT="$TLS_DIR/pi.crt"
      HTTPS_KEY="$TLS_DIR/pi.key"
    fi
    umask 027
    TOKEN="$NEW_TOKEN" MODEL="$MODEL" ADDRESS="$ADDRESS" HTTPS_CERT="$HTTPS_CERT" HTTPS_KEY="$HTTPS_KEY" \
      python3 -P - "${ORIGINS[@]}" >"$CONFIG.neu" <<'PYEOF'
import json
import os
import sys

# Die Datei ist UTF-8, gleich welche Sprache die Sitzung eingestellt hat.
sys.stdout.reconfigure(encoding="utf-8")


def text(value: str) -> str:
    # JSON-Zeichenketten ohne Nicht-ASCII sind gültige TOML-Zeichenketten.
    return json.dumps(value, ensure_ascii=True)


origins = ", ".join(text(origin.rstrip("/").lower()) for origin in sys.argv[1:])
lines = [
    "# Stowly-Druckdienst, angelegt von pi/install.sh. Format: README.md, „Konfiguration\".",
    "# Nach einer Änderung: sudo systemctl restart stowly-print",
    "",
    "# Dasselbe Token trägt Stowly beim Drucker ein.",
    f"token = {text(os.environ['TOKEN'])}",
    "",
    "# Ursprünge der App, die direkt drucken dürfen (ohne Pfad).",
    f"origins = [{origins}]",
    "",
    'log_level = "info"',
    "",
    "[http]",
    'host = "0.0.0.0"',
    "port = 8080",
    "",
]
if os.environ["HTTPS_CERT"]:
    lines += [
        "[https]",
        'host = "0.0.0.0"',
        "port = 8443",
        f"certificate = {text(os.environ['HTTPS_CERT'])}",
        f"key = {text(os.environ['HTTPS_KEY'])}",
        "",
    ]
lines += [
    "# Der erste Drucker ist der Standarddrucker.",
    "[[printers]]",
    'name = "keller"',
    'driver = "brother_ql"',
    f"model = {text(os.environ['MODEL'])}",
    f"address = {text(os.environ['ADDRESS'])}",
    'media = "62"',
    "",
    "# Zum Ausprobieren ohne Drucker:",
    "# [[printers]]",
    '# name = "bild"',
    '# driver = "image"',
    '# directory = "/var/lib/stowly-print/etiketten"',
]
print("\n".join(lines))
PYEOF
    umask 022
    chown root:"$SERVICE_USER" "$CONFIG.neu"
    chmod 640 "$CONFIG.neu"
    mv "$CONFIG.neu" "$CONFIG"
    note "angelegt; nur root und der Dienst können sie lesen."
    if [ ${#ORIGINS[@]} -eq 0 ]; then
      note "Hinweis: kein --origin angegeben. Ohne Ursprung kann die App nicht direkt drucken (nur über die Seite /p)."
    fi
  fi
  if [ -n "$CERT" ]; then
    # Seit 0.8.0 genau wie cert --own: noch einmal geprüft, nach eigen/ kopiert (der Dienst sieht /home und /tmp
    # nicht), [https] darauf; host und port bleiben. Den Dienst startet dieses Skript unten selbst neu, mit dem
    # neuen Programm.
    status=0
    "$PREFIX/venv/bin/python" -P -m stowly_print cert --own "$CERT" "$KEY" --no-restart \
      --config "$CONFIG" --tls-dir "$TLS_DIR" || status=$?
    if [ "$status" -ne 0 ]; then
      # Eine eben angelegte Konfiguration nennte sonst Dateien, die es nicht gibt.
      [ -z "$NEW_TOKEN" ] || rm -f "$CONFIG"
      fail "Das Zertifikat ließ sich nicht einspielen (Meldung oben)."
    fi
  fi
  "$PREFIX/venv/bin/python" -P -c "from stowly_print.config import load_config; load_config('$CONFIG')" \
    || fail "Die Konfiguration $CONFIG ist nicht brauchbar (Meldung oben)."
fi

# ---------------------------------------------------------------- Journal, Dienst
step "Journal begrenzen (nur im Arbeitsspeicher, höchstens 16 MB)"
install -d -m 755 "$(dirname "$JOURNALD_CONF")"
install -m 644 "$SCRIPT_DIR/journald-stowly.conf" "$JOURNALD_CONF"
systemctl restart systemd-journald

step "Systemdienst stowly-print (startet immer wieder neu)"
install -m 644 "$SCRIPT_DIR/stowly-print.service" "$UNIT"
install -m 644 "$SCRIPT_DIR/README.md" "$PREFIX/README.md"
systemctl daemon-reload

# ---------------------------------------------------------------- WLAN-Helfer
step "WLAN-Helfer: Heim-WLAN oder eigenes WLAN, umschaltbar aus Stowly (network.sh)"
for unit in "${NETWORK_UNITS[@]}"; do
  install -m 644 "$SCRIPT_DIR/$unit" "$ROOT/etc/systemd/system/$unit"
done
systemctl daemon-reload
# Den gespeicherten Modus stellt stowly-network beim Start ein. Jetzt startet es nicht: Das WLAN bleibt, wie
# es ist, auch eines aus 0.7.x bis zum Neustart. Schon vor der Übernahme eingeschaltet, damit ein eigenes
# WLAN aus 0.7.x auch dann wiederkommt, wenn dieser Lauf mittendrin endet (Strg+C, SSH weg, Strom weg): das
# alte, solange hostapd.service eingeschaltet ist (network.sh boot überlässt ihm dann wlan0), danach das neue.
systemctl enable stowly-network.service
# Ein eigenes WLAN aus 0.7.x behält mit der Übernahme seinen Modus: Danach startet der Pi im eigenen WLAN. Das steht
# schon in network.conf, bevor die Pfad-Unit an ist, solange hostapd.service aus 0.7.x eingeschaltet ist (wie
# old_own_enabled in network.sh); die Reichweite dort bleibt. Endet dieser Lauf gleich nach dem Übernehmen, holt der
# Helfer nach dem Neustart Aufträge ab. Eine Reichweite aus der App speichert er mit dem Modus aus network.conf, und
# ohne die Datei wäre das das Heim-WLAN: Die Übernahme behielte es, und der Pi startete danach ohne eigenes WLAN. Ist
# hostapd.service aus (übernommen oder entfernt), gilt, was network.conf sagt.
if [ -f "$OLD_AP_MARKER" ] && systemctl is-enabled --quiet hostapd.service 2>/dev/null; then
  "$PREFIX/venv/bin/python" -P -m stowly_print.access_point save "$NETWORK_SAVED" --mode own \
    || fail "Der Modus des eigenen WLANs ließ sich nicht speichern (Meldung oben). Das eigene WLAN aus 0.7.x bleibt, wie es ist."
fi
# Die Pfad-Unit für Aufträge des Druckdienstes ist ebenso schon vor der Übernahme eingeschaltet, aber noch ohne
# --now: Läuft sie noch nicht (erstes Update von 0.7.x), holt während der Übernahme niemand einen Auftrag ab. Endet
# der Lauf mittendrin, holt der Helfer nach dem Neustart Aufträge ab und lehnt den Wechsel ins Heim-WLAN mit
# takeover_unfinished ab („Übernahme … nicht fertig“), statt sie liegen zu lassen.
systemctl enable stowly-network-request.path
# Ein eigenes WLAN aus 0.7.x kommt ins neue Schema; sein Modus bleibt (ab dem nächsten Neustart).
bash "$PREFIX/pi/access-point.sh" --migrate --yes \
  || note "Hinweis: Das eigene WLAN aus 0.7.x bleibt, wie es ist (Meldung oben); umschalten geht erst nach access-point.sh mit denselben Angaben."
# Liegt jetzt ein Auftrag, obwohl die Pfad-Unit nicht läuft, hat ihn niemand abgeholt. Ausgeführt werden darf er
# nicht mehr; nach einer Minute bekäme die App beim nächsten Versuch 409 unavailable (stowly_print/network.py). Mit
# --now führte der Helfer ihn sonst gleich aus, mitten in diesem Lauf, und eine SSH-Verbindung über das WLAN, das
# dabei geht, risse ab. Läuft die Pfad-Unit schon, holt der Helfer ihn gerade selbst ab.
if ! systemctl is-active --quiet stowly-network-request.path \
  && { [ -e "$NETWORK_REQUEST" ] || [ -L "$NETWORK_REQUEST" ]; }; then
  rm -f "$NETWORK_REQUEST"
  note "Ein Auftrag aus Stowly, den der WLAN-Helfer nicht abgeholt hatte, ist verworfen;"
  note "umschalten oder einrichten danach wieder in der App."
fi
systemctl enable --now stowly-network-request.path
bash "$PREFIX/pi/network.sh" refresh >/dev/null || note "Hinweis: Der WLAN-Helfer meldet einen Fehler (Meldung oben)."
note "$(bash "$PREFIX/pi/network.sh" status --short 2>/dev/null || echo "WLAN: unbekannt")"

# ---------------------------------------------------------------- Koppeln
PAIR_STATUS=0
if [ -n "$PAIR_SERVER" ]; then
  step "Mit Stowly koppeln (Schlüssel und Zertifikat, Token, Drucker in Stowly)"
  pair_args=(--server "$PAIR_SERVER" --code "$PAIR_CODE")
  for origin in "${ORIGINS[@]}"; do
    pair_args+=(--origin "$origin")
  done
  if [ "$MODEL_SET" -eq 1 ]; then
    pair_args+=(--model "$MODEL")
  fi
  if [ "$ADDRESS_SET" -eq 1 ]; then
    pair_args+=(--address "$ADDRESS")
  fi
  "$PREFIX/venv/bin/python" -P -m stowly_print pair "${pair_args[@]}" || PAIR_STATUS=$?
  case "$PAIR_STATUS" in
    0) ;;
    "$STOPPED")
      # Seit 0.8.0: Das Koppeln hielt bewusst an (Meldung oben), etwa nach einem Update von 0.7.x mit einem
      # Zertifikat in tls/, das nicht von Stowly stammt. Das Programm ist schon neu; Konfiguration und
      # Zertifikate sind unverändert. Der Dienst startet trotzdem neu, damit das neue Programm läuft.
      note "Der Dienst startet trotzdem neu: mit dem neuen Programm und der bisherigen Konfiguration."
      ;;
    *) fail "Das Koppeln ging nicht (Meldung oben). Die bisherige Konfiguration ist unverändert." ;;
  esac
fi

systemctl enable stowly-print.service
systemctl restart stowly-print.service
sleep 4
if ! systemctl is-active --quiet stowly-print.service; then
  journalctl -u stowly-print.service -n 40 --no-pager || true
  fail "Der Dienst läuft nicht (Meldungen oben)."
fi

if [ "$PAIR_STATUS" -eq "$STOPPED" ]; then
  # Ohne Selbsttest und Testetikett: Gekoppelt ist nichts. Beides kommt mit dem nächsten Lauf, wenn das Koppeln
  # durchgeht.
  stopped "Angehalten (Meldung oben). Das Programm ist neu und der Dienst läuft damit; Konfiguration und Zertifikate sind unverändert." \
    "Gekoppelt ist der Pi erst, wenn nach dem Schritt oben derselbe Befehl aus Stowly noch einmal durchläuft; der Code gilt ab dem ersten Lauf 30 Minuten."
elif [ -n "$PAIR_SERVER" ]; then
  step "Selbsttest: HTTP, HTTPS, Rolle, Testetikett"
  "$PREFIX/venv/bin/python" -P -m stowly_print selftest \
    || fail "Der Selbsttest ging nicht durch (Meldungen oben; Journal: journalctl -u stowly-print -e)."
else
  step "Probe: GET /v1/health"
  "$PREFIX/venv/bin/python" -P - "$CONFIG" <<'PYEOF'
import json
import sys
import urllib.request

from stowly_print.config import load_config

config = load_config(sys.argv[1])
port = config.http.port if config.http else None
if port is None:
    print("    Kein HTTP-Zugang eingeschaltet; Probe übersprungen.")
    sys.exit(0)
with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/health", timeout=10) as response:
    health = json.load(response)
print(f"    {health['app']} {health['version']}, boot_id {health['boot_id']}")
for printer in health["printers"]:
    status = printer["status"]
    print(f"    Drucker {printer['name']} ({printer['driver']}): erreichbar={status['reachable']}, "
          f"bereit={status['ready']}, Fehler={status['errors'] or 'keine'}")
PYEOF
fi

# ---------------------------------------------------------------- Zusammenfassung
if [ -n "$PAIR_SERVER" ]; then
  step "Fertig: Der Pi ist mit Stowly gekoppelt"
  note "Der Drucker steht in Stowly unter Einstellungen → Drucker; die App zeigt die Kopplung als fertig."
  note "Neu koppeln (neue IP-Adresse, Zertifikat von Stowly läuft ab): denselben Befehl mit einem neuen Code aus der App."
  note "Später, wenn alles läuft (README): eigenes WLAN einrichten und umschalten in Stowly, auf der Karte des"
  note "Druckers mit „WLAN des Pi …“ (ohne App: sudo bash $PREFIX/pi/access-point.sh), zuletzt der Schreibschutz"
  note "mit sudo bash $PREFIX/pi/overlay.sh on."
  exit 0
fi
step "Fertig"
if [ -n "$NEW_TOKEN" ]; then
  note "Token des Druckers (in Stowly beim Drucker eintragen, steht auch in $CONFIG):"
  note ""
  note "    $NEW_TOKEN"
  note ""
fi
note "Nächste Schritte (README):"
note "  1. Drucker anschließen (Editor-Lite-Modus aus) und Probe wiederholen:"
note "     curl -s http://127.0.0.1:8080/v1/health"
note "  2. Eigenes WLAN einrichten: in Stowly auf der Karte des Druckers mit „WLAN des Pi …“ (braucht HTTPS) oder mit"
note "     sudo bash pi/access-point.sh --ssid ... (umschalten dann in Stowly oder mit network.sh; im eigenen WLAN"
note "     hat der Pi kein Internet)"
note "  3. Zuletzt die SD-Karte schreibschützen: sudo bash pi/overlay.sh on"
