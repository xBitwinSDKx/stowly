#!/usr/bin/env bash
# Das eigene WLAN des Pi für die Handys im Keller einrichten (hostapd und dnsmasq, nicht der Hotspot des
# NetworkManager). Seit 0.8.0 richtet dieses Skript nur ein; umschalten zwischen Heim-WLAN und eigenem WLAN
# lässt sich danach aus der App (Drucker → „WLAN des Pi …") oder mit pi/network.sh, ohne Neustart.
# Anleitung: pi/README.md, Abschnitt „Access Point". In der Zielumgebung ungetestet.
#
#   sudo bash access-point.sh --ssid Stowly-Keller --generate-password               # ab dem Neustart eigenes WLAN
#   sudo bash access-point.sh --ssid Stowly-Keller --generate-password --stay-home   # nur einrichten
#   sudo bash access-point.sh --remove      # zurück ins Heim-WLAN, das Eingerichtete entfernen
#
# Im eigenen WLAN hat der Pi kein Internet: Erst install.sh (braucht Internet), dann dieses Skript.
#
# - WPA2 mit CCMP, sichtbare SSID (Vorgabe) oder versteckt (--hidden)
# - Adresse: dieselbe wie im Heim-WLAN, die aus dem Zertifikat des Druckdienstes, in einem kleinen Netz (/28);
#   ohne passendes Zertifikat 10.71.83.1/24 wie bis 0.7.x. --address legt eine andere fest.
# - DHCP für die Handys; der Pi nennt sich als Router, leitet aber nichts weiter: kein vorgetäuschtes
#   Internet. Kein DNS (dnsmasq mit port=0), also auch kein Umbiegen von Namen.
#
# Wiederholbar: Ein zweiter Lauf schreibt das Eingerichtete neu. Bricht bei Fehlern ab. install.sh ruft es mit
# --migrate auf: Ein mit 0.7.x eingerichtetes eigenes WLAN kommt so ins neue Schema, sein Modus bleibt. Hängt
# eine andere Schnittstelle (etwa ein Netzwerkkabel) im Heimnetz, bleibt dabei auch 10.71.83.1/24.
set -euo pipefail

INTERFACE=wlan0
SSID=""
PASSWORD=""
PASSWORD_FILE=""
GENERATE=0
ADDRESS=""
COUNTRY="DE"
CHANNEL=6
HIDDEN=0
ASSUME_YES=0
REMOVE=0
MIGRATE=0
STAY_HOME=0

# Nur für Tests: alle Orte unter einem anderen Wurzelverzeichnis (die Befehle kommen dann aus dem PATH).
ROOT="${STOWLY_PI_ROOT:-}"
INSTALLED=/opt/stowly-print
PREFIX="$ROOT$INSTALLED"
PY="$PREFIX/venv/bin/python"
NETWORK="$PREFIX/pi/network.sh"
CONFIG_DIR="$ROOT/etc/stowly-print"
CONFIG="$CONFIG_DIR/stowly-print.toml"
SETUP="$CONFIG_DIR/access-point.conf"
SAVED="$CONFIG_DIR/network.conf"
UNIT_DIR="$ROOT/etc/systemd/system"
HELPER_UNIT="$UNIT_DIR/stowly-network.service"
MOUNTS="$ROOT/proc/mounts"
# Was access-point.sh bis 0.7.x anlegte: feste Dateien und Units, wirksam beim Start.
OLD_HOSTAPD_CONF="$ROOT/etc/hostapd/hostapd.conf"
OLD_DNSMASQ_CONF="$ROOT/etc/dnsmasq.d/stowly-ap.conf"
OLD_NM_CONF="$ROOT/etc/NetworkManager/conf.d/99-stowly-ap.conf"
OLD_ADDRESS_UNIT="$UNIT_DIR/stowly-ap-address.service"
OLD_SYSCTL_CONF="$ROOT/etc/sysctl.d/99-stowly-ap.conf"
OLD_MARK="geschrieben von pi/access-point.sh"

usage() {
  cat <<'EOF'
Aufruf: sudo bash access-point.sh --ssid NAME (--password PW | --password-file DATEI | --generate-password) [Angaben]

  --ssid NAME            Name des WLANs (1 bis 32 Zeichen, nur ASCII)
  --password PW          WLAN-Passwort (8 bis 63 Zeichen, nur ASCII)
  --password-file DATEI  Passwort aus der ersten Zeile dieser Datei
  --generate-password    ein Passwort erzeugen; es wird am Ende angezeigt
                         (ohne eine dieser drei Angaben fragt das Skript nach dem Passwort)
  --stay-home            nur einrichten: Der Pi bleibt im Heim-WLAN, auch nach dem Neustart;
                         umschalten aus der App oder mit network.sh own
                         (ohne diese Angabe gilt ab dem nächsten Neustart das eigene WLAN, wie bis 0.7.x)
  --address IP/PRÄFIX    feste Adresse des Pi im eigenen WLAN (Vorgabe: dieselbe wie im Heim-WLAN, aus dem
                         Zertifikat des Druckdienstes; ohne passendes Zertifikat 10.71.83.1/24)
  --country CODE         Land für die Funkregeln (Vorgabe DE)
  --channel N            Kanal 1 bis 13 (Vorgabe 6)
  --hidden               SSID verstecken (nicht empfohlen: iPhones verbinden sich dann schlechter)
  --interface NAME       WLAN-Schnittstelle (Vorgabe wlan0)
  --yes                  nicht nachfragen
  --remove               zurück ins Heim-WLAN und das Eingerichtete entfernen
  -h, --help             diese Hilfe
EOF
}

step() { printf '\n==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
fail() {
  printf '\nFEHLER: %s\n' "$*" >&2
  exit 1
}

CALL="$0 $*"
while [ $# -gt 0 ]; do
  case "$1" in
    --ssid | --password | --password-file | --address | --country | --channel | --interface)
      [ $# -ge 2 ] || fail "$1 braucht einen Wert (Hilfe: --help)"
      case "$1" in
        --ssid) SSID="$2" ;;
        --password) PASSWORD="$2" ;;
        --password-file) PASSWORD_FILE="$2" ;;
        --address) ADDRESS="$2" ;;
        --country) COUNTRY="$2" ;;
        --channel) CHANNEL="$2" ;;
        --interface) INTERFACE="$2" ;;
      esac
      shift 2
      ;;
    --generate-password) GENERATE=1; shift ;;
    --hidden) HIDDEN=1; shift ;;
    --yes) ASSUME_YES=1; shift ;;
    --stay-home) STAY_HOME=1; shift ;;
    --remove) REMOVE=1; shift ;;
    --migrate) MIGRATE=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) fail "Unbekannte Angabe: $1 (Hilfe: --help)" ;;
  esac
done

confirm() {
  [ "$ASSUME_YES" -eq 1 ] && return 0
  local answer
  read -r -p "    Weiter? [j/N] " answer || answer=""
  case "$answer" in
    j | J | ja | Ja | y | Y) return 0 ;;
    *) fail "Abgebrochen, nichts geändert." ;;
  esac
}

[ "$(id -u)" -eq 0 ] || fail "Bitte mit sudo starten: sudo bash ${CALL/--password */--password …}"

# Python des Druckdienstes, immer mit -P: Der Arbeitsordner kommt so nicht in sys.path, und keine Datei dort
# ersetzt ein Modul. Die Rechnung und das Schreiben der Dateien stecken in stowly_print.access_point.
export PYTHONDONTWRITEBYTECODE=1
ap() { "$PY" -P -m stowly_print.access_point "$@"; }
helper_ready() {
  [ -x "$PY" ] && [ -f "$NETWORK" ] && [ -f "$HELPER_UNIT" ] \
    && "$PY" -P -c 'import stowly_print.access_point' >/dev/null 2>&1
}

overlay_active() { awk '$2 == "/" { fs = $3 } END { exit !(fs == "overlay") }' "$MOUNTS" 2>/dev/null; }
own_running() {
  systemctl is-active --quiet stowly-hostapd.service || systemctl is-active --quiet hostapd.service
}
refuse_overlay() {
  if overlay_active; then
    fail "Der Schreibschutz ist an: Was dieses Skript schreibt, wäre nach dem Neustart fort. Erst
    sudo bash $INSTALLED/pi/overlay.sh off, neu starten, dann dieses Skript, zuletzt wieder overlay.sh on."
  fi
}

# Eingerichtet mit 0.7.x: Diese beiden Dateien entfernte dort --remove; hostapd.conf blieb danach liegen.
has_07() { [ -f "$OLD_DNSMASQ_CONF" ] || [ -f "$OLD_ADDRESS_UNIT" ]; }

# Was bis 0.7.x beim Start das eigene WLAN einschaltete, ist fort. Laufendes bleibt bis zum Neustart oder zum
# nächsten Wechsel (network.sh hält es auch an). hostapd und dnsmasq aus Debian starten nie von selbst.
# hostapd zuerst, für --migrate: Solange es eingeschaltet ist, kommt beim Start das alte eigene WLAN samt DHCP
# und Adresse (network.sh boot überlässt ihm wlan0), danach das neue, eingerichtet und gespeichert. Endet der
# Lauf hier mittendrin (Strg+C, SSH weg, Strom weg), startet so beim nächsten Start genau eins von beiden.
remove_07() {
  local unit
  for unit in hostapd.service dnsmasq.service stowly-ap-address.service; do
    systemctl disable "$unit" >/dev/null 2>&1 || true
  done
  rm -f "$OLD_NM_CONF" "$OLD_ADDRESS_UNIT" "$OLD_SYSCTL_CONF"
  if systemctl is-active --quiet hostapd.service; then
    # Das alte eigene WLAN läuft noch: Startete hostapd oder dnsmasq bis zum Neustart neu, fänden sie ihre
    # Dateien sonst nicht mehr. Der nächste Lauf von install.sh oder access-point.sh räumt sie weg.
    note "Das alte eigene WLAN läuft bis zum Neustart weiter; seine Dateien bleiben bis dahin."
  else
    rm -f "$OLD_DNSMASQ_CONF"
    if [ -f "$OLD_HOSTAPD_CONF" ] && grep -q "$OLD_MARK" "$OLD_HOSTAPD_CONF"; then
      rm -f "$OLD_HOSTAPD_CONF" # enthielt das Passwort; es steht jetzt in access-point.conf
    fi
  fi
  systemctl daemon-reload >/dev/null 2>&1 || true
}

refresh() { bash "$NETWORK" refresh >/dev/null 2>&1 || note "Hinweis: network.sh refresh ging nicht."; }

# ---------------------------------------------------------------- Aus 0.7.x übernehmen (install.sh)
if [ "$MIGRATE" -eq 1 ]; then
  has_07 || exit 0
  if [ ! -f "$SETUP" ] && [ ! -f "$OLD_ADDRESS_UNIT" ] && ! systemctl is-enabled --quiet hostapd.service; then
    # Seit 0.8.0: mit --remove entfernt, während das alte eigene WLAN noch lief; remove_07 ließ seine Dateien bis
    # zum Neustart liegen. Zu übernehmen ist nichts mehr, nur wegzuräumen. Sonst käme es hier wieder, oder die
    # Übernahme scheiterte noch einmal (hostapd.conf von Hand) und meldete ein eigenes WLAN, das es nicht mehr gibt.
    step "Eigenes WLAN aus 0.7.x: entfernt, nur Reste wegräumen"
    remove_07
    exit 0
  fi
  step "Eigenes WLAN aus 0.7.x übernehmen"
  helper_ready || fail "Der WLAN-Helfer fehlt noch (install.sh spielt ihn ein)."
  if [ ! -f "$SETUP" ]; then
    [ -f "$OLD_HOSTAPD_CONF" ] || fail "$OLD_HOSTAPD_CONF fehlt; das alte eigene WLAN bleibt, wie es ist."
    # Die Schnittstellen wie bei plan über stdin: Hängt etwa ein Netzwerkkabel im Heimnetz, läge die Adresse aus
    # dem Zertifikat in seinem Netz, spätestens nach dem nächsten Koppeln darüber. Der Pi bliebe dann ab dem
    # nächsten Neustart im Heim-WLAN (own_conflict). Also behält die Übernahme 10.71.83.1/24 als feste Adresse,
    # wie bis 0.7.x, und sagt das. Das Passwort steht nie in den Argumenten.
    addresses=$(ip -j -4 address 2>/dev/null || true)
    summary=$(printf '%s' "$addresses" | ap migrate --config "$CONFIG" --hostapd "$OLD_HOSTAPD_CONF" \
      --address-unit "$OLD_ADDRESS_UNIT" --out "$SETUP") \
      || fail "Das alte eigene WLAN ließ sich nicht übernehmen (Meldung oben); es bleibt, wie es ist."
    note "Übernommen: $summary"
  fi
  # Sein Modus bleibt: Ein mit 0.7.x eingerichteter Pi startet im eigenen WLAN.
  [ -f "$SAVED" ] || ap save "$SAVED" --mode own
  remove_07
  refresh
  note "Ab dem nächsten Neustart schaltet network.sh das WLAN, umschalten geht dann auch aus der App."
  exit 0
fi

# ---------------------------------------------------------------- Zurück ins Heim-WLAN
if [ "$REMOVE" -eq 1 ]; then
  # Wie bis 0.7.x, wirksam erst beim Neustart (as_07): 1 = ohne den Helfer von 0.8.0 (install.sh fehlt noch);
  # 2 = mit einem eigenen WLAN aus 0.7.x, das nicht übernommen ist (seit 0.8.0). Dort lehnt network.sh den Wechsel
  # ins Heim-WLAN ab: Scheiterte er, brächte der Rückfall das alte eigene WLAN nicht wieder, und solange
  # 99-stowly-ap.conf liegt, nimmt NetworkManager wlan0 ohnehin nicht zurück. Eingerichtet heißt hier, was auch
  # network.sh so nennt (ap setup).
  as_07=0
  if ! helper_ready; then
    as_07=1
  elif ! ap setup "$SETUP" >/dev/null 2>&1 \
    && { [ -f "$OLD_NM_CONF" ] || { has_07 && systemctl is-active --quiet hostapd.service; }; }; then
    as_07=2
  fi
  if [ "$as_07" -eq 0 ]; then
    step "Eigenes WLAN entfernen: Der Pi bleibt im Heim-WLAN"
  else
    step "Eigenes WLAN entfernen: Ab dem Neustart ist der Pi im Heim-WLAN"
  fi
  refuse_overlay
  if [ "$as_07" -eq 0 ]; then
    note "Danach ist der Pi wie vor dem Einrichten über das Heim-WLAN zu erreichen (sofern NetworkManager es"
    note "kennt). Ist er gerade im eigenen WLAN, wechselt er zuerst; läuft diese Verbindung darüber, bricht"
    note "sie dann ab. Dann im Heim-WLAN neu verbinden und --remove noch einmal aufrufen."
  else
    note "Wie bis 0.7.x gilt das erst ab dem Neustart: Danach ist der Pi wie vor dem Einrichten über das"
    note "Heim-WLAN zu erreichen (sofern NetworkManager es kennt). Ein eigenes WLAN, das gerade läuft, bleibt"
    note "bis dahin, samt dieser Verbindung, wenn sie darüber läuft."
  fi
  confirm
  if [ "$as_07" -ne 0 ]; then
    if [ "$as_07" -eq 2 ]; then
      ap save "$SAVED" --mode home
      rm -f "$SETUP" # höchstens eine unlesbare
    fi
    remove_07
    [ "$as_07" -eq 1 ] || refresh
    step "Entfernt. Jetzt neu starten: sudo reboot"
    exit 0
  fi
  if own_running; then
    step "Zuerst ins Heim-WLAN"
    bash "$NETWORK" home || fail "Der Wechsel ins Heim-WLAN ging nicht (Meldung oben). Nichts entfernt."
  fi
  ap save "$SAVED" --mode home
  rm -f "$SETUP"
  remove_07
  refresh
  step "Entfernt. Der Pi bleibt im Heim-WLAN, auch nach dem Neustart."
  exit 0
fi

# ---------------------------------------------------------------- Angaben prüfen
step "Angaben prüfen"
refuse_overlay
LC_ALL=C
[ -n "$SSID" ] || fail "--ssid fehlt (Hilfe: --help)."
[[ "$SSID" =~ ^[[:print:]]{1,32}$ ]] || fail "Die SSID muss 1 bis 32 druckbare ASCII-Zeichen haben."
sources=$(((${#PASSWORD} > 0) + (${#PASSWORD_FILE} > 0) + GENERATE))
[ "$sources" -le 1 ] || fail "Nur eine Angabe zum Passwort: --password, --password-file oder --generate-password."
[[ "$COUNTRY" =~ ^[A-Z]{2}$ ]] || fail "--country erwartet zwei Großbuchstaben, etwa DE."
[[ "$CHANNEL" =~ ^([1-9]|1[0-3])$ ]] || fail "--channel erwartet 1 bis 13."
[[ "$INTERFACE" =~ ^[A-Za-z0-9_.-]{1,15}$ ]] || fail "--interface $INTERFACE ist kein Name einer Schnittstelle."
helper_ready || fail "Der WLAN-Helfer fehlt. Zuerst install.sh laufen lassen (ab Stowly 0.8.0; braucht Internet)."
command -v hostapd >/dev/null || fail "hostapd fehlt. Zuerst install.sh laufen lassen (braucht Internet)."
command -v dnsmasq >/dev/null || fail "dnsmasq fehlt. Zuerst install.sh laufen lassen (braucht Internet)."
command -v iw >/dev/null || fail "iw fehlt. Zuerst install.sh laufen lassen (braucht Internet)."
ip link show "$INTERFACE" >/dev/null 2>&1 || fail "Die Schnittstelle $INTERFACE gibt es nicht."
if [ -n "$ADDRESS" ]; then
  ADDRESS=$(ap check-address "$ADDRESS") || fail "--address: erwartet etwa 10.71.83.1/24 (Meldung oben)."
fi
if [ -n "$PASSWORD_FILE" ]; then
  [ -f "$PASSWORD_FILE" ] || fail "Die Datei $PASSWORD_FILE gibt es nicht."
  IFS= read -r PASSWORD <"$PASSWORD_FILE" || true
elif [ "$GENERATE" -eq 1 ]; then
  # 20 Zeichen ohne verwechselbare Zeichen; wird am Ende angezeigt.
  PASSWORD="$("$PY" -P -c 'import secrets; a = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"; print("".join(secrets.choice(a) for _ in range(20)))')"
elif [ -z "$PASSWORD" ]; then
  [ -t 0 ] || fail "Kein Passwort angegeben (--password, --password-file oder --generate-password)."
  read -r -s -p "    WLAN-Passwort (8 bis 63 Zeichen): " PASSWORD
  echo
  read -r -s -p "    Noch einmal: " again
  echo
  [ "$PASSWORD" = "$again" ] || fail "Die beiden Eingaben stimmen nicht überein."
fi
[[ "$PASSWORD" =~ ^[[:print:]]{8,63}$ ]] || fail "Das Passwort muss 8 bis 63 druckbare ASCII-Zeichen haben."

# Welche Adresse der Pi im eigenen WLAN nähme, wenn er jetzt wechselte. Gerechnet wird bei jedem Wechsel neu.
plan_args=(--config "$CONFIG" --interface "$INTERFACE" --saved "$SAVED")
[ -n "$ADDRESS" ] && plan_args+=(--address "$ADDRESS")
addresses=$(ip -j -4 address 2>/dev/null || true)
conflict=""
if ! plan=$(printf '%s' "$addresses" | ap plan "${plan_args[@]}" 2>/dev/null); then
  conflict=$(printf '%s' "$addresses" | ap plan "${plan_args[@]}" 2>&1 >/dev/null || true)
  plan=""
fi
IP="" PREFIX="" RANGE_START="" RANGE_END="" SOURCE=""
[ -z "$plan" ] || read -r _ IP PREFIX RANGE_START RANGE_END SOURCE <<<"$plan"
case "$SOURCE" in
  certificate) origin="dieselbe wie im Heim-WLAN, aus dem Zertifikat des Druckdienstes" ;;
  address) origin="fest mit --address" ;;
  fallback) origin="Vorgabe: Das Zertifikat nennt keine andere Adresse im Heimnetz" ;;
  *) origin="" ;;
esac

note "SSID: $SSID ($([ "$HIDDEN" -eq 1 ] && echo versteckt || echo sichtbar)), Kanal $CHANNEL, Land $COUNTRY"
if [ -n "$origin" ]; then
  note "Adresse des Pi im eigenen WLAN: $IP/$PREFIX ($origin)"
  note "DHCP für die Handys: $RANGE_START bis $RANGE_END"
fi
if [ -n "$conflict" ]; then
  note "Achtung: ${conflict#FEHLER: }"
  note "So bricht jeder Wechsel ins eigene WLAN ab."
fi

step "Was jetzt geschieht"
if [ "$STAY_HOME" -eq 1 ]; then
  note "Der Pi bleibt im Heim-WLAN, auch nach dem Neustart. Umschalten: in Stowly (Drucker → „WLAN des Pi …\")"
  note "oder sudo bash $INSTALLED/pi/network.sh own."
else
  note "Ab dem nächsten Neustart (oder gleich mit sudo bash $INSTALLED/pi/network.sh own) spannt $INTERFACE"
  note "das WLAN \"$SSID\" auf und verbindet sich mit keinem anderen WLAN mehr."
fi
note "Im eigenen WLAN hat der Pi kein Internet und ist nur so erreichbar:"
note "  im WLAN \"$SSID\" unter ${IP:-seiner Adresse} (SSH: ssh <benutzer>@${IP:-…}), oder mit Tastatur und Bildschirm."
note "Zurück ins Heim-WLAN: in Stowly oder mit network.sh home. Entfernen: access-point.sh --remove."
confirm

# ---------------------------------------------------------------- Funk
step "Land für die Funkregeln: $COUNTRY, WLAN entsperren"
if command -v raspi-config >/dev/null; then
  raspi-config nonint do_wifi_country "$COUNTRY" || note "raspi-config konnte das Land nicht setzen; es steht trotzdem in der Konfiguration von hostapd."
fi
rfkill unblock wlan 2>/dev/null || true

# ---------------------------------------------------------------- Einrichten
step "Eigenes WLAN speichern ($SETUP, nur für root lesbar)"
install -d -m 755 "$CONFIG_DIR"
setup_args=(--ssid "$SSID" --country "$COUNTRY" --channel "$CHANNEL" --interface "$INTERFACE")
[ "$HIDDEN" -eq 1 ] && setup_args+=(--hidden)
[ -n "$ADDRESS" ] && setup_args+=(--address "$ADDRESS")
# Das Passwort nur über die Standardeingabe: In den Argumenten sähe es jeder mit ps.
printf '%s\n' "$PASSWORD" | ap write-setup "$SETUP" "${setup_args[@]}"

# dnsmasq: dieselbe Probe wie beim Start des Dienstes stowly-dnsmasq, mit einer Probe der Konfiguration.
probe=$(mktemp -d)
trap 'rm -rf "$probe"' EXIT
if printf '%s' "$addresses" | ap plan --config "$CONFIG" --setup "$SETUP" --saved "$SAVED" --out "$probe" >/dev/null 2>&1; then
  dnsmasq --test --conf-file="$probe/dnsmasq.conf" \
    || fail "dnsmasq lehnt die Konfiguration ab (Meldung oben)."
fi
rm -rf "$probe"

if [ "$STAY_HOME" -eq 1 ]; then
  step "Nach dem Neustart: Heim-WLAN ($SAVED)"
  ap save "$SAVED" --mode home
else
  step "Nach dem Neustart: eigenes WLAN ($SAVED)"
  ap save "$SAVED" --mode own
fi
if has_07; then
  step "Das eigene WLAN aus 0.7.x ist abgelöst"
fi
remove_07
refresh
if own_running; then
  note "Das eigene WLAN läuft gerade noch mit den alten Angaben; die neuen gelten ab dem nächsten Wechsel"
  note "oder Neustart."
fi

# ---------------------------------------------------------------- WLAN-QR-Code
step "WLAN-QR-Code für den Kellereingang"
escape() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/;/\\;/g' -e 's/,/\\,/g' -e 's/:/\\:/g' -e 's/"/\\"/g'; }
WIFI="WIFI:T:WPA;S:$(escape "$SSID");P:$(escape "$PASSWORD");"
[ "$HIDDEN" -eq 1 ] && WIFI="${WIFI}H:true;"
WIFI="${WIFI};"
if command -v qrencode >/dev/null; then
  qrencode -t ansiutf8 -m 2 "$WIFI"
fi
note "Inhalt des QR-Codes (zum Ausdrucken, z. B. qrencode -o wlan.png '<Inhalt>'):"
note "$WIFI"
if [ "$GENERATE" -eq 1 ]; then
  note ""
  note "Erzeugtes WLAN-Passwort (bitte notieren): $PASSWORD"
fi

if [ "$STAY_HOME" -eq 1 ] && own_running; then
  step "Fertig. Nach dem nächsten Neustart ist der Pi im Heim-WLAN; jetzt ist er noch im eigenen."
  note "Gleich umschalten: in Stowly (Drucker → „WLAN des Pi …\") oder sudo bash $INSTALLED/pi/network.sh home."
elif [ "$STAY_HOME" -eq 1 ]; then
  step "Fertig. Der Pi bleibt im Heim-WLAN."
  note "Umschalten: in Stowly (Drucker → „WLAN des Pi …\") oder sudo bash $INSTALLED/pi/network.sh own."
else
  step "Fertig. Ab dem nächsten Neustart ist der Pi im eigenen WLAN: sudo reboot"
  note "Oder gleich, ohne Neustart: in Stowly (Drucker → „WLAN des Pi …\") oder sudo bash $INSTALLED/pi/network.sh own."
fi
note "Danach: Handy mit \"$SSID\" verbinden, dann http://${IP:-<Adresse>}:8080/v1/health öffnen."
