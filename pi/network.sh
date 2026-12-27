#!/usr/bin/env bash
# Der WLAN-Helfer des Stowly-Druckers (seit 0.8.0): Er schaltet das WLAN des Pi zwischen dem Heim-WLAN
# (NetworkManager) und dem eigenen WLAN (hostapd, dnsmasq) um und ist der einzige Ort, der das tut.
# Anleitung: pi/README.md, Abschnitt „Access Point". Das eigene WLAN läuft auf einem Pi Zero W; das Einrichten aus
# der App ist noch nicht am Gerät geprüft.
#
#   sudo bash /opt/stowly-print/pi/network.sh status
#   sudo bash /opt/stowly-print/pi/network.sh home            # ins Heim-WLAN (der Rettungsweg per SSH)
#   sudo bash /opt/stowly-print/pi/network.sh own             # ins eigene WLAN
#   sudo bash /opt/stowly-print/pi/network.sh power gering    # Reichweite: normal, mittel oder gering
#
# Er läuft als root, ohne sudo-Regel und ohne polkit; die Härtung des Druckdienstes bleibt:
# - beim Start (stowly-network.service): stellt den gespeicherten Modus ein. Liegt auf der Boot-Partition eine
#   Datei stowly-heim-wlan (seit 0.9.0, der Rettungsweg ohne SSH), gilt ab da das Heim-WLAN;
# - auf Auftrag des Druckdienstes (stowly-network-request.path, dann stowly-network-request.service): Der
#   Dienst legt ihn nach /run/stowly-print/network-request. Der Helfer prüft ihn streng und löscht ihn sofort.
#   Vor einem Wechsel wartet er 3 s, damit die Antwort noch an die App geht. Seit 0.9.0 richtet er so auch das
#   eigene WLAN ein, nur im Heim-WLAN. Das Passwort reicht dabei stowly_print.access_point von Datei zu Datei;
#   hier steht es nie in einer Variablen, einem Argument oder auf der Ausgabe;
# - nach jedem Start von hostapd (stowly-hostapd.service): setzt die Reichweite neu (txpower);
# - von Hand: Ein Wechsel läuft dann als eigene Unit, damit er weiterläuft, wenn die SSH-Verbindung dabei
#   abreißt. Und das tut sie, wenn sie über das WLAN läuft, das gerade geht.
#
# Selbstprüfung: Das eigene WLAN muss binnen 60 s laufen, das Heim-WLAN binnen 2 min verbunden sein. Sonst
# schaltet der Helfer zurück und vermerkt den Grund, als festen Satz. Dauerhaft schreibt er nur
# /etc/stowly-print/network.conf (Modus und Reichweite) und auf Auftrag access-point.conf (das eigene WLAN), mit
# Schreibschutz kurz an ihm vorbei auf die Karte. Alles andere entsteht unter /run und verfällt mit dem
# Neustart; fehlt network.conf oder ist sie kaputt, gilt das Heim-WLAN.
#
# Ohne set -e: Jeder Fehler hat hier einen Rückweg, und ein vorzeitiges Ende ließe das WLAN halb umgeschaltet.
set -uo pipefail

# Nur für Tests: alle Orte unter einem anderen Wurzelverzeichnis (die Befehle kommen dann aus dem PATH).
ROOT="${STOWLY_PI_ROOT:-}"
PREFIX="$ROOT/opt/stowly-print"
PY="$PREFIX/venv/bin/python"
CONFIG="$ROOT/etc/stowly-print/stowly-print.toml"
SETUP_PATH=/etc/stowly-print/access-point.conf
SETUP="$ROOT$SETUP_PATH"
SAVED_PATH=/etc/stowly-print/network.conf
SAVED="$ROOT$SAVED_PATH"
# overlayroot legt die Karte selbst unter /media/root-ro, nur lesbar (pi/overlay.sh).
LOWER_PATH=/media/root-ro
LOWER="$ROOT$LOWER_PATH"
BOOT="$ROOT/boot/firmware"
RUN="$ROOT/run/stowly-network"
STATE="$RUN/state.json"
POWER_FILE="$RUN/power"
LOCK="$RUN/lock"
REQUEST="$ROOT/run/stowly-print/network-request"
# Zu einem Auftrag zum Einrichten: das neue access-point.conf, bis es gespeichert ist (nur für root lesbar), und die
# Antwort an den Druckdienst.
NEW_SETUP="$RUN/access-point.new"
ANSWER="$RUN/setup-answer"
NM_CONF="$ROOT/run/NetworkManager/conf.d/99-stowly-network.conf"
MOUNTS="$ROOT/proc/mounts"
FORWARD="$ROOT/proc/sys/net/ipv4/ip_forward"
SYS_NET="$ROOT/sys/class/net"
# Von access-point.sh bis 0.7.x: Solange es sie gibt, startet das alte eigene WLAN beim Start von selbst.
OLD_DNSMASQ_CONF="$ROOT/etc/dnsmasq.d/stowly-ap.conf"
# Ebenso; ohne sie startet hostapd aus Debian nicht. Darin steht das Passwort.
OLD_HOSTAPD_PATH=/etc/hostapd/hostapd.conf
OLD_HOSTAPD_CONF="$ROOT$OLD_HOSTAPD_PATH"
# Ebenso: Sie hält NetworkManager von wlan0 fern, und zwar strikt ([keyfile] unmanaged-devices): „managed yes"
# hebt das nicht auf, und eine Laufzeit-Konfiguration unter /run auch nicht, denn NetworkManager liest
# /run/NetworkManager/conf.d vor /etc/NetworkManager/conf.d (NetworkManager.conf(5)). Solange sie liegt, nimmt er
# wlan0 nicht zurück, also lehnt dieser Helfer den Wechsel ins Heim-WLAN ab (refused). Entfernen tut sie erst
# access-point.sh: die Übernahme (--migrate aus install.sh) oder --remove.
OLD_NM_CONF="$ROOT/etc/NetworkManager/conf.d/99-stowly-ap.conf"
SERVICE_USER=stowly-print
MANUAL_UNIT=stowly-network-manual
SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"

# Zeiten in Sekunden; Tests machen sie kurz.
number() { if [[ "${1:-}" =~ ^[0-9]+(\.[0-9]+)?$ ]]; then echo "$1"; else echo "$2"; fi; }
OWN_TIMEOUT=$(number "${STOWLY_NETWORK_OWN_TIMEOUT:-}" 60)
HOME_TIMEOUT=$(number "${STOWLY_NETWORK_HOME_TIMEOUT:-}" 120)
SETTLE=$(number "${STOWLY_NETWORK_SETTLE:-}" 3)
POLL=$(number "${STOWLY_NETWORK_POLL:-}" 2)
LOCK_WAIT=$(number "${STOWLY_NETWORK_LOCK_WAIT:-}" 300)
RELEASE_TIMEOUT=$(number "${STOWLY_NETWORK_RELEASE_TIMEOUT:-}" 15)
IFACE_WAIT=$(number "${STOWLY_NETWORK_IFACE_WAIT:-}" 30)
NM_WAIT=$(number "${STOWLY_NETWORK_NM_WAIT:-}" 30)

# Python des Druckdienstes (das venv von install.sh), immer mit -P: Der Arbeitsordner kommt so nicht in
# sys.path, und keine Datei dort ersetzt ein Modul. Hier läuft es als root.
export PYTHONDONTWRITEBYTECODE=1
ap() { "$PY" -P -m stowly_print.access_point "$@"; }

say() { printf '%s\n' "$*"; }
fail() {
  printf 'FEHLER: %s\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'EOF'
Aufruf: sudo bash network.sh status|home|own|power STUFE

  status        Modus, Adresse, Reichweite und letzter Fehler
  home          ins Heim-WLAN (NetworkManager verbindet sich wieder)
  own           ins eigene WLAN (vorher einmal einrichten: in Stowly oder mit access-point.sh)
  power STUFE   Reichweite im eigenen WLAN: normal, mittel oder gering

Ein Wechsel läuft im Hintergrund weiter, auch wenn die SSH-Verbindung dabei abreißt. Verlauf:
journalctl -u stowly-network-manual. Für systemd: boot, request, txpower, refresh.
EOF
}

# ---------------------------------------------------------------- Zustand und Dateien

IFACE=wlan0
SET_UP=0
load_setup() {
  local name
  if name=$(ap setup "$SETUP" 2>/dev/null) && [[ "$name" =~ ^[A-Za-z0-9_.-]{1,15}$ ]]; then
    IFACE=$name
    SET_UP=1
  else
    IFACE=wlan0
    SET_UP=0
  fi
}

lock() {
  local waited=0 holder
  install -d -m 755 "$RUN" || return 1
  while ! mkdir "$LOCK" 2>/dev/null; do
    holder=$(cat "$LOCK/pid" 2>/dev/null || true)
    if [ -n "$holder" ] && ! kill -0 "$holder" 2>/dev/null; then
      rm -rf "$LOCK" # Der letzte Lauf endete, ohne aufzuräumen.
      continue
    fi
    [ "$waited" -lt "${LOCK_WAIT%.*}" ] || return 1
    sleep 1
    waited=$((waited + 1))
  done
  echo "$$" >"$LOCK/pid"
  trap 'rm -rf "$LOCK"' EXIT
}

root_is_overlay() { awk '$2 == "/" { fs = $3 } END { exit !(fs == "overlay") }' "$MOUNTS" 2>/dev/null; }
lower_mounted() { awk -v m="$LOWER_PATH" '$2 == m { found = 1 } END { exit !found }' "$MOUNTS" 2>/dev/null; }

# network.conf auf der Karte: Was dort steht, gilt nach Strom aus und an. Mit Schreibschutz ist das die
# untere Ebene, nicht die Sicht durch das Overlay.
card_file() {
  if root_is_overlay; then echo "$LOWER$SAVED_PATH"; else echo "$SAVED"; fi
}

# Führt BEFEHL aus, solange ORT dafür beschreibbar ist: remount,rw, Befehl, sync, remount,ro.
writable() { # ORT BEFEHL ARGUMENT …
  local place=$1 rc
  shift
  mount -o remount,rw "$place" || return 1
  "$@"
  rc=$?
  sync
  mount -o remount,ro "$place" || say "Hinweis: ${place#"$ROOT"} bleibt bis zum Neustart beschreibbar."
  return "$rc"
}

# Führt BEFEHL aus, der auf die Karte schreibt, mit Schreibschutz kurz an ihm vorbei. 0 = steht auf der Karte.
# Zeigt die Sicht bis dahin noch die Datei der Karte, die er ersetzt oder löscht, muss er auch die Sicht ändern, oder
# sie ist vorher dran: Sonst hält das Overlay die alte offen, und remount,ro scheitert („busy“).
on_card() { # BEFEHL ARGUMENT …
  if root_is_overlay; then
    lower_mounted && writable "$LOWER" "$@"
  else
    "$@" && sync
  fi
}

saved_field() { # 1 = Modus, 2 = Reichweite, 3 = Adresse; aus DATEI (Vorgabe: die Sicht jetzt)
  local line
  line=$(ap saved "${2:-$SAVED}" 2>/dev/null) || line="home normal -"
  echo "$line" | awk -v n="$1" '{ print $n }'
}

current_power() {
  local power=""
  [ -f "$POWER_FILE" ] && read -r power <"$POWER_FILE"
  case "$power" in
    normal | medium | low) ;;
    *) power=$(saved_field 2) ;;
  esac
  echo "$power"
}

own_running() {
  systemctl is-active --quiet stowly-hostapd.service && return 0
  # 0.7.x: Bis zum ersten Neustart nach dem Aktualisieren läuft womöglich noch das alte eigene WLAN.
  systemctl is-active --quiet hostapd.service
}
current_mode() { if own_running; then echo own; else echo home; fi; }
# 0.7.x: Scheiterte die Übernahme (access-point.sh --migrate) oder endete sie, bevor sie hostapd.service
# abschaltete, bleibt das alte eigene WLAN eingeschaltet und startet bei jedem Start von selbst wieder, mit
# hostapd und dnsmasq aus Debian, nach diesem Helfer.
old_own_enabled() { [ -f "$OLD_DNSMASQ_CONF" ] && systemctl is-enabled --quiet hostapd.service; }

iface_address() { ip -4 -o address show dev "$IFACE" 2>/dev/null | awk '{ split($4, a, "/"); print a[1]; exit }'; }
effective_txpower() { iw dev "$IFACE" info 2>/dev/null | awk '$1 == "txpower" { print $2; exit }'; }

write_state() { # MODUS WECHSEL [FEHLER]
  local old=()
  # Ohne Eingerichtetes gilt nach Strom aus und an sonst das Heim-WLAN; das alte eigene WLAN kommt aber wieder.
  if [ "$SET_UP" -ne 1 ] && old_own_enabled; then old=(--from-07); fi
  install -d -m 755 "$RUN"
  ap state "$STATE" --mode "$1" --switching "$2" --error "${3:--}" --power "$(current_power)" \
    --interface "$IFACE" --address "$(iface_address)" --txpower "$(effective_txpower)" \
    --setup "$SETUP" --saved "$(card_file)" "${old[@]}" || say "Hinweis: Der Zustand ließ sich nicht schreiben."
}

# Schreibt Modus, Reichweite und Adresse nach network.conf; was nicht genannt ist, bleibt. 0 = gilt dauerhaft.
persist() { # MODUS REICHWEITE [ADRESSE]
  local args=(--mode "$1" --power "$2")
  [ -n "${3:-}" ] && args+=(--address "$3")
  if root_is_overlay; then
    # Die Sicht bis zum Ausschalten, für status und die Reichweite nach einem Neustart von hostapd.
    ap save "$SAVED" "${args[@]}" || true
  fi
  if ! on_card ap save "$(card_file)" "${args[@]}"; then
    say "Hinweis: Die Karte ließ sich nicht beschreiben; der Wechsel gilt nur bis zum Ausschalten."
    return 1
  fi
  return 0
}

# Das eigene WLAN einrichten, ändern oder entfernen, auf Auftrag aus Stowly und nur im Heim-WLAN. Auf die Antwort
# (KENNUNG ERGEBNIS) wartet der Druckdienst.
change_setup() { # write|remove KENNUNG
  local result=setup_failed to=()
  # Mit Schreibschutz erst die Karte, dann die Sicht bis zum Ausschalten.
  root_is_overlay && to=(--to "$LOWER$SAVED_PATH" "$LOWER$SETUP_PATH")
  to+=(--to "$SAVED" "$SETUP")
  if [ "$(current_mode)" = own ]; then
    result=own_active
  elif [ -f "$OLD_NM_CONF" ] || old_own_enabled; then
    result=takeover_unfinished
  elif [ "$1" = remove ] || [ -f "$NEW_SETUP" ]; then
    on_card ap store-setup "$1" --new "$NEW_SETUP" "${to[@]}" && result=ok
  fi
  rm -f "$NEW_SETUP"
  # Bis 0.7.x stand das Passwort in hostapd.conf, und access-point.sh --remove ließ sie dort liegen. Eine fremde bleibt.
  if [ "$result" = ok ] && grep -qs "geschrieben von pi/access-point.sh" "$OLD_HOSTAPD_CONF"; then
    if root_is_overlay; then
      on_card rm -f "$OLD_HOSTAPD_CONF" "$LOWER$OLD_HOSTAPD_PATH"
    else
      rm -f "$OLD_HOSTAPD_CONF"
    fi
  fi
  # Vor der Antwort: Danach liest der Druckdienst den Zustand mit dem neuen Namen.
  [ "$result" != ok ] || write_state home 0
  say "Eigenes WLAN $([ "$1" = remove ] && echo entfernen || echo einrichten): $result"
  printf '%s %s\n' "$2" "$result" >"$ANSWER.tmp" && mv -f "$ANSWER.tmp" "$ANSWER"
}

wait_until() { # SEKUNDEN BEFEHL …
  local limit=$1 start=$SECONDS
  shift
  while true; do
    "$@" && return 0
    [ $((SECONDS - start)) -lt "${limit%.*}" ] || return 1
    sleep "$POLL"
  done
}

apply_power() {
  case "$1" in
    normal) iw dev "$IFACE" set txpower auto ;;
    medium) iw dev "$IFACE" set txpower fixed 1200 ;;
    low) iw dev "$IFACE" set txpower fixed 600 ;;
    *) return 1 ;;
  esac
}

# ---------------------------------------------------------------- NetworkManager

nm_devices() { nmcli -t -f DEVICE,TYPE,STATE device 2>/dev/null; }
nm_released() {
  local state
  state=$(nm_devices | awk -F: -v d="$IFACE" '$1 == d { print $3; exit }')
  [ -z "$state" ] || [ "$state" = unmanaged ]
}
# Im Heimnetz erreichbar: Eine WLAN- oder Kabelverbindung steht. Meist ist es wlan0; mit einem WLAN-Stick für
# das eigene WLAN (--interface wlan1) bleibt wlan0 die ganze Zeit im Heim-WLAN.
home_connected() {
  nm_devices | awk -F: '($2 == "wifi" || $2 == "ethernet") && $3 == "connected" { found = 1 } END { exit !found }'
}

# NetworkManager gibt die Schnittstelle frei: eine Laufzeit-Konfiguration (übersteht einen Neustart von
# NetworkManager, nicht den des Pi) und dazu ausdrücklich „managed no".
nm_release() {
  install -d -m 755 "$(dirname "$NM_CONF")"
  printf '%s\n' "# Stowly: $IFACE ist gerade das eigene WLAN (pi/network.sh). Verfällt mit dem Neustart." \
    "[keyfile]" "unmanaged-devices+=interface-name:$IFACE" >"$NM_CONF"
  nmcli general reload conf >/dev/null 2>&1 || true
  nmcli device set "$IFACE" managed no >/dev/null 2>&1 || true
  wait_until "$RELEASE_TIMEOUT" nm_released || say "Hinweis: NetworkManager meldet $IFACE nicht als unmanaged."
}

nm_take_back() {
  rm -f "$NM_CONF"
  nmcli general reload conf >/dev/null 2>&1 || true
  nmcli device set "$IFACE" managed yes >/dev/null 2>&1 || true
}

# Beim Start: bis NetworkManager mit seinem Start fertig ist, samt Träger und DHCP am Netzwerkkabel. Erst dann
# sieht die Prüfung auf Konflikte (ap plan) eine Adresse von eth0 im selben Netz. Begrenzt; ohne nm-online oder
# wenn er nicht fertig wird, geht es trotzdem weiter.
nm_settled() {
  command -v nm-online >/dev/null 2>&1 || return 0
  nm-online -s -q -t "${NM_WAIT%.*}" >/dev/null 2>&1 \
    || say "Hinweis: NetworkManager war nach ${NM_WAIT%.*} s nicht fertig gestartet; es geht trotzdem weiter."
}

# ---------------------------------------------------------------- Eigenes WLAN

OWN_IP=""
OWN_PREFIX=""
FAILURE=own_failed
# 1, sobald start_own NetworkManager die Schnittstelle abnimmt. Davor hat es nichts angefasst.
RELEASED=0

own_up() {
  if systemctl is-failed --quiet stowly-hostapd.service; then
    # Etwa wenn NetworkManager die Schnittstelle zu spät freigab: noch ein Versuch.
    systemctl reset-failed stowly-hostapd.service stowly-dnsmasq.service >/dev/null 2>&1 || true
    systemctl start stowly-hostapd.service stowly-dnsmasq.service >/dev/null 2>&1 || true
  fi
  local info addresses
  systemctl is-active --quiet stowly-hostapd.service || return 1
  systemctl is-active --quiet stowly-dnsmasq.service || return 1
  # Erst ganz lesen, dann suchen: grep -q in einer Pipe ließe iw mit pipefail scheitern (SIGPIPE).
  info=$(iw dev "$IFACE" info 2>/dev/null)
  [[ "$info" == *"type AP"* ]] || return 1
  addresses=$(ip -4 -o address show dev "$IFACE" 2>/dev/null)
  if [[ "$addresses" != *"inet $OWN_IP/$OWN_PREFIX "* ]]; then
    # Gibt NetworkManager die Schnittstelle spät frei, nimmt er ihre Adressen mit.
    ip address replace "$OWN_IP/$OWN_PREFIX" dev "$IFACE" >/dev/null 2>&1 || true
    return 1
  fi
}

# Bringt das eigene WLAN hoch: NetworkManager gibt frei, dann Adresse, hostapd und dnsmasq. Die Adresse rechnet
# stowly_print.access_point jedes Mal neu (nach neuem Koppeln kann sie anders sein) und schreibt dabei die
# Laufzeit-Konfiguration von hostapd und dnsmasq. 0 = läuft; sonst steht der Grund in FAILURE.
start_own() {
  local addresses plan rc source power
  FAILURE=own_failed
  RELEASED=0
  install -d -m 755 "$RUN"
  addresses=$(ip -j -4 address 2>/dev/null || true)
  plan=$(printf '%s' "$addresses" | ap plan --config "$CONFIG" --setup "$SETUP" --saved "$SAVED" --out "$RUN")
  rc=$?
  if [ "$rc" -ne 0 ]; then
    case "$rc" in
      3) FAILURE=not_set_up ;;
      4) FAILURE=own_conflict ;;
    esac
    return 1
  fi
  read -r IFACE OWN_IP OWN_PREFIX _ _ source <<<"$plan"
  say "Eigenes WLAN an $IFACE mit $OWN_IP/$OWN_PREFIX ($source)."
  power=$(current_power)
  printf '%s\n' "$power" >"$POWER_FILE"
  rfkill unblock wlan >/dev/null 2>&1 || true
  RELEASED=1
  nm_release
  ip address flush dev "$IFACE" >/dev/null 2>&1 || true
  ip address add "$OWN_IP/$OWN_PREFIX" dev "$IFACE" >/dev/null 2>&1 || true
  ip link set "$IFACE" up >/dev/null 2>&1 || true
  # Der Pi leitet nichts weiter: Sein WLAN hat kein Internet, und er tut nicht so.
  [ -w "$FORWARD" ] && echo 0 >"$FORWARD"
  systemctl reset-failed stowly-hostapd.service stowly-dnsmasq.service >/dev/null 2>&1 || true
  systemctl start stowly-hostapd.service || say "hostapd startet nicht (journalctl -u stowly-hostapd)."
  systemctl start stowly-dnsmasq.service || say "dnsmasq startet nicht (journalctl -u stowly-dnsmasq)."
  wait_until "$OWN_TIMEOUT" own_up || return 1
  # Setzt auch stowly-hostapd nach jedem Start (ExecStartPost); hier noch einmal, falls das zu früh kam.
  apply_power "$power" || say "Die Reichweite ($power) ließ sich nicht setzen."
  return 0
}

# dnsmasq zuerst: Im Heim-WLAN darf es nie laufen, sonst verteilte es dort Adressen.
stop_own() {
  systemctl stop stowly-dnsmasq.service stowly-hostapd.service >/dev/null 2>&1 || true
  # 0.7.x, bis zum ersten Neustart nach dem Aktualisieren (access-point.sh --migrate).
  systemctl stop dnsmasq.service hostapd.service stowly-ap-address.service >/dev/null 2>&1 || true
  rm -f "$RUN/hostapd.conf" "$RUN/dnsmasq.conf"
  ip address flush dev "$IFACE" >/dev/null 2>&1 || true
}

# Nach einem gescheiterten start_own. Scheiterte es vor nm_release (etwa am Konflikt mit eth0), hielt
# NetworkManager die Schnittstelle die ganze Zeit: Dann bleibt sie, wie sie ist, samt ihrer Adresse im Heim-WLAN.
# stop_own löschte die, und „managed yes" brächte sie nicht wieder.
undo_own() {
  [ "$RELEASED" -eq 1 ] || return 0
  stop_own
  nm_take_back
}

# ---------------------------------------------------------------- Wechsel

to_own() {
  local failure
  write_state home 1
  if start_own; then
    persist own "$(current_power)" "$OWN_IP"
    write_state own 0
    say "Fertig: Der Pi ist im eigenen WLAN."
    return 0
  fi
  failure=$FAILURE
  if [ "$RELEASED" -eq 1 ]; then
    say "Das eigene WLAN kam nicht hoch ($failure). Zurück ins Heim-WLAN."
  else
    say "Das eigene WLAN lässt sich nicht einschalten ($failure). Der Pi bleibt im Heim-WLAN."
  fi
  undo_own
  write_state home 0 "$failure"
  return 1
}

# Höchstens HOME_TIMEOUT ab Beginn, auch wenn nmcli die ganze Zeit wartet, die es darf (hängt die Aktivierung,
# etwa an DHCP, wartet es so lange). Danach kommt der Rückfall ins eigene WLAN.
home_back() {
  local total=${HOME_TIMEOUT%.*} start=$SECONDS rest
  wait_until "$((total / 3))" home_connected && return 0
  # Verbindet NetworkManager nicht von selbst, einmal ausdrücklich, höchstens so lange, wie noch bleibt.
  rest=$((total - (SECONDS - start)))
  [ "$rest" -ge 1 ] || rest=1
  nmcli --wait "$rest" device connect "$IFACE" >/dev/null 2>&1 || true
  rest=$((total - (SECONDS - start)))
  if [ "$rest" -le 0 ]; then
    home_connected
    return
  fi
  wait_until "$rest" home_connected
}

to_home() {
  write_state own 1
  stop_own
  nm_take_back
  if home_back; then
    persist home "$(current_power)"
    write_state home 0
    say "Fertig: Der Pi ist im Heim-WLAN."
    return 0
  fi
  say "Das Heim-WLAN war nach $HOME_TIMEOUT s nicht verbunden. Zurück ins eigene WLAN."
  if start_own; then
    write_state own 0 home_failed
  else
    undo_own
    write_state home 0 both_failed
  fi
  return 1
}

# Die Reichweite: Sie gilt sofort im eigenen WLAN, sonst ab dem nächsten Wechsel dorthin, und wird mit dem
# gespeicherten Modus gespeichert. Scheitert iw, steht power_failed in POWER_ERROR.
POWER_ERROR=-
store_power() { # STUFE
  POWER_ERROR=-
  printf '%s\n' "$1" >"$POWER_FILE"
  if [ "$(current_mode)" = own ] && ! apply_power "$1"; then
    POWER_ERROR=power_failed
  fi
  persist "$(saved_field 1 "$(card_file)")" "$1" || true
  [ "$POWER_ERROR" = - ]
}

set_power() { # STUFE
  store_power "$1"
  write_state "$(current_mode)" 0 "$POWER_ERROR"
  [ "$POWER_ERROR" = - ]
}

# Ob ein Wechsel nach MODUS abgelehnt wird, bevor etwas anhält: 0 = ja. Dann steht der Grund in REFUSED (ein
# Schlüssel aus stowly_print.network.ERRORS) und der Satz dazu in REFUSAL.
REFUSED=""
REFUSAL=""
refused() { # MODUS
  REFUSED=""
  REFUSAL=""
  if [ "$1" = own ] && [ "$SET_UP" -ne 1 ]; then
    REFUSED=not_set_up
    REFUSAL="Das eigene WLAN ist nicht eingerichtet: erst in Stowly beim Drucker unter „WLAN des Pi …“ oder mit"
    REFUSAL+=" access-point.sh."
  elif [ "$1" = home ] && [ "$SET_UP" -ne 1 ] \
    && { [ -f "$OLD_NM_CONF" ] || { old_own_enabled && systemctl is-active --quiet hostapd.service; }; }; then
    # Seit 0.8.0: Das eigene WLAN aus 0.7.x läuft, seine Übernahme scheiterte. Verbände das Heim-WLAN nicht,
    # brächte der Rückfall es nicht wieder (start_own kennt nur das Eingerichtete), und der Pi bliebe bis zum
    # nächsten Start ohne WLAN; solange OLD_NM_CONF liegt, verbindet es ohnehin nicht.
    REFUSED=not_set_up
    REFUSAL="Das eigene WLAN aus 0.7.x ist nicht übernommen: erst access-point.sh mit denselben Angaben,"
    REFUSAL+=" oder access-point.sh --remove und neu starten."
  elif [ "$1" = home ] && [ -f "$OLD_NM_CONF" ]; then
    # Seit 0.8.0: eingerichtet, aber die Übernahme aus 0.7.x endete mittendrin (install.sh abgebrochen).
    # NetworkManager nähme wlan0 nicht zurück, und nach 2 Minuten ginge es zurück ins eigene WLAN.
    REFUSED=takeover_unfinished
    REFUSAL="Die Übernahme des eigenen WLANs aus 0.7.x ist nicht fertig: erst install.sh noch einmal laufen lassen."
  fi
  [ -n "$REFUSED" ]
}

switch_to() { # MODUS
  local now
  now=$(current_mode)
  if [ "$1" = "$now" ]; then
    write_state "$now" 0
    say "Der Pi ist schon im $([ "$now" = own ] && echo "eigenen WLAN" || echo "Heim-WLAN")."
    return 0
  fi
  if refused "$1"; then
    write_state "$now" 0 "$REFUSED"
    say "$REFUSAL"
    return 1
  fi
  if [ "$1" = own ]; then to_own; else to_home; fi
}

# ---------------------------------------------------------------- Befehle

# Die Rettungsdatei auf der Boot-Partition, die jeder PC lesen und beschreiben kann. Windows hängt gern .txt an, auch
# an einen Namen, der schon so endet, und zeigt es nicht an. Groß- und Kleinschreibung ist gleich.
RESCUE=()
find_rescue() {
  local file name
  for file in "$BOOT"/*; do
    name=${file##*/}
    case "${name,,}" in
      stowly-heim-wlan | stowly-heim-wlan.txt | stowly-heim-wlan.txt.txt) [ -f "$file" ] && RESCUE+=("$file") ;;
    esac
  done
  [ "${#RESCUE[@]}" -gt 0 ]
}

drop_rescue() {
  rm -f "${RESCUE[@]}" 2>/dev/null && sync && return 0
  # Mit Schreibschutz ist auch die Boot-Partition nur lesbar.
  writable "$BOOT" rm -f "${RESCUE[@]}" \
    || say "Hinweis: Die Datei ließ sich nicht löschen und gilt beim nächsten Start wieder. Bitte am PC löschen."
}

cmd_boot() {
  local mode power
  lock || fail "Ein anderer Lauf hält die Sperre."
  rm -f "$NM_CONF" "$RUN/hostapd.conf" "$RUN/dnsmasq.conf"
  mode=$(saved_field 1)
  power=$(saved_field 2)
  printf '%s\n' "$power" >"$POWER_FILE"
  if old_own_enabled && { [ "$SET_UP" -ne 1 ] || [ -f "$OLD_HOSTAPD_CONF" ]; }; then
    # Gleich nach diesem Helfer starten hostapd und dnsmasq aus Debian das alte eigene WLAN; ein zweites hostapd
    # an derselben Schnittstelle ginge nicht gut. Nicht eingerichtet, scheiterte die Übernahme: Umschalten geht
    # erst nach access-point.sh, und ohne own_ssid bietet die App das auch nicht an. Eingerichtet, endete die
    # Übernahme mittendrin (install.sh abgebrochen); ein neuer Lauf bringt sie zu Ende. Ohne hostapd.conf
    # startet hostapd aus Debian nicht; dann bringt dieser Helfer das eingerichtete eigene WLAN.
    write_state own 0
    if [ "$SET_UP" -ne 1 ]; then
      say "Beim Start: eigenes WLAN aus 0.7.x (nicht übernommen); umschalten geht erst nach access-point.sh."
    else
      say "Beim Start: eigenes WLAN aus 0.7.x (Übernahme unterbrochen); install.sh noch einmal laufen lassen."
    fi
    return 0
  fi
  if find_rescue; then
    say "Beim Start: Auf der Boot-Partition liegt stowly-heim-wlan, also Heim-WLAN."
    mode=home
    # Ließ sich das nicht speichern, bleibt sie liegen: Sonst ginge der Pi beim nächsten Start wieder ins eigene WLAN.
    persist home "$power" && drop_rescue
  fi
  if [ "$mode" != own ] || [ "$SET_UP" -ne 1 ]; then
    # Heim-WLAN: NetworkManager hat die Schnittstelle schon; hostapd und dnsmasq starten nie von selbst.
    write_state home 0
    say "Beim Start: Heim-WLAN."
    return 0
  fi
  say "Beim Start: eigenes WLAN."
  wait_until "$IFACE_WAIT" test -e "$SYS_NET/$IFACE" || say "Hinweis: $IFACE ist noch nicht da."
  write_state home 1
  nm_settled
  if start_own; then
    write_state own 0
    return 0
  fi
  say "Das eigene WLAN kam beim Start nicht hoch ($FAILURE). Der Pi bleibt im Heim-WLAN."
  undo_own
  if [ "$FAILURE" = own_conflict ]; then write_state home 0 own_conflict; else write_state home 0 boot_failed; fi
  return 0
}

# Liegt der Auftrag noch da, startet die Pfad-Unit den Helfer nach diesem Lauf sofort wieder, und das ohne Ende
# (StartLimitIntervalSec=0). Dann wenigstens langsam.
pause_if_left() {
  if [ -e "$REQUEST" ] || [ -L "$REQUEST" ]; then sleep 10; fi
}

cmd_request() {
  local owner job rc word now mode="" power="" setup="" id=""
  owner=$(id -u "$SERVICE_USER" 2>/dev/null) || owner=""
  [[ "$owner" =~ ^[0-9]+$ ]] || owner=-1
  install -d -m 755 "$RUN"
  rm -f "$NEW_SETUP" # Ein Rest von einem abgebrochenen Lauf gehört nie zu diesem Auftrag.
  job=$(ap take-request "$REQUEST" --owner-uid "$owner" --setup "$SETUP" --new "$NEW_SETUP")
  rc=$?
  # Er ließ sich nicht löschen, oder dieses Skript und das Python stammen aus verschiedenen Ständen (install.sh
  # endete mittendrin), und Python versteht den Aufruf nicht: auch das ist rc 2.
  [ "$rc" -eq 0 ] || pause_if_left
  if [ "$rc" -eq 2 ]; then
    return 0 # keiner da: Die Pfad-Unit kam für einen schon erledigten
  fi
  # Länger als LOCK_WAIT dauert kein Wechsel, auch mit Rückfall nicht. Den Zustand schreibt dann der andere.
  lock || {
    rm -f "$NEW_SETUP"
    fail "Ein anderer Wechsel hält die Sperre seit ${LOCK_WAIT%.*} s; der Auftrag ist verworfen."
  }
  if [ "$rc" -ne 0 ]; then
    load_setup
    write_state "$(current_mode)" 0 invalid_request
    return 0
  fi
  for word in $job; do
    case "$word" in
      mode=own | mode=home) mode=${word#mode=} ;;
      power=normal | power=medium | power=low) power=${word#power=} ;;
      setup=write | setup=remove) setup=${word#setup=} ;;
      id=*) id=${word#id=} ;;
      interface=*) IFACE=${word#interface=} ;;
    esac
  done
  say "Auftrag des Druckdienstes: ${job}"
  if [ -n "$setup" ]; then
    change_setup "$setup" "$id"
    return 0
  fi
  load_setup
  now=$(current_mode)
  if [ -n "$mode" ] && [ "$mode" != "$now" ]; then
    [ -n "$power" ] && store_power "$power"
    # Gleich „Wechsel läuft", damit die App nicht vorher „fertig" sieht.
    write_state "$now" 1
    # Die Antwort auf POST /v1/network soll noch an die App gehen, bevor das WLAN geht.
    sleep "$SETTLE"
    switch_to "$mode"
  elif [ -n "$power" ]; then
    set_power "$power"
  else
    write_state "$now" 0
  fi
  return 0
}

cmd_txpower() {
  local power
  power=$(current_power)
  apply_power "$power" || { sleep 1 && apply_power "$power"; } || say "Die Reichweite ($power) ließ sich nicht setzen."
  return 0
}

cmd_refresh() {
  local now
  lock || fail "Ein anderer Wechsel läuft noch."
  [ -f "$POWER_FILE" ] || saved_field 2 >"$POWER_FILE"
  now=$(current_mode)
  if [ "$now" = own ] && [ ! -f "$NM_CONF" ]; then
    # Auch das alte eigene WLAN aus 0.7.x bleibt so bis zum Neustart frei von NetworkManager.
    install -d -m 755 "$(dirname "$NM_CONF")"
    printf '%s\n' "# Stowly: $IFACE ist gerade das eigene WLAN (pi/network.sh). Verfällt mit dem Neustart." \
      "[keyfile]" "unmanaged-devices+=interface-name:$IFACE" >"$NM_CONF"
  fi
  write_state "$now" 0
}

cmd_status() {
  local short=()
  [ "${1:-}" = --short ] && short=(--short)
  if [ ! -x "$PY" ]; then
    say "WLAN: unbekannt (das Python des Druckdienstes fehlt: erst install.sh)"
    return 1
  fi
  ap show "$STATE" --saved "$(card_file)" "${short[@]}"
}

# Von Hand: Der Wechsel läuft als eigene Unit, damit er weiterläuft, wenn die SSH-Verbindung abreißt.
detach() { # MODUS
  local where
  where=$([ "$1" = own ] && echo "ins eigene WLAN" || echo "ins Heim-WLAN")
  say "Der Pi wechselt jetzt $where. Läuft diese Verbindung über das WLAN, bricht sie dabei ab;"
  say "der Wechsel läuft trotzdem weiter. Scheitert er, ist der Pi nach wenigen Minuten wieder im bisherigen"
  say "WLAN. Verlauf: journalctl -u $MANUAL_UNIT"
  systemctl reset-failed "$MANUAL_UNIT.service" >/dev/null 2>&1 || true
  if systemd-run --unit="$MANUAL_UNIT" --collect --wait --quiet /bin/bash "$SELF" --here "$1"; then
    cmd_status
    exit 0
  fi
  say "Der Wechsel ist gescheitert, oder ein anderer lief noch."
  cmd_status
  exit 1
}

cmd_switch() { # MODUS
  if [ "$HERE" -eq 0 ] && command -v systemd-run >/dev/null 2>&1; then
    # Was ohnehin abgelehnt wird, gleich hier: Der Satz steht dann auf dem Terminal, nicht nur im Journal der
    # Unit, und es heißt nicht erst „Der Pi wechselt jetzt …". Gewechselt wird hier nie, nur in der Unit.
    if [ "$1" != "$(current_mode)" ] && refused "$1"; then
      lock || fail "Ein anderer Wechsel läuft noch."
      write_state "$(current_mode)" 0 "$REFUSED"
      fail "$REFUSAL"
    fi
    detach "$1"
  fi
  lock || fail "Ein anderer Wechsel läuft noch."
  switch_to "$1"
}

cmd_power() {
  local power
  case "${1:-}" in
    normal) power=normal ;;
    mittel | medium) power=medium ;;
    gering | low) power=low ;;
    *) fail "Reichweite: normal, mittel oder gering." ;;
  esac
  lock || fail "Ein anderer Wechsel läuft noch."
  set_power "$power"
  local rc=$?
  cmd_status
  return "$rc"
}

HERE=0
if [ "${1:-}" = --here ]; then
  HERE=1
  shift
fi
[ $# -ge 1 ] || {
  usage
  exit 2
}
COMMAND=$1
shift
case "$COMMAND" in
  -h | --help)
    usage
    exit 0
    ;;
  status)
    cmd_status "$@"
    exit $?
    ;;
esac
[ "$(id -u)" -eq 0 ] || fail "Bitte mit sudo starten: sudo bash $SELF $COMMAND"
if [ ! -x "$PY" ]; then
  [ "$COMMAND" != request ] || pause_if_left
  fail "Das Python des Druckdienstes fehlt ($PY): erst install.sh."
fi
# Zum Einrichten bringt der Auftrag die Schnittstelle mit (cmd_request): Jeder Start von Python kostet auf einem Pi
# Zero W merklich Zeit, und die App wartet.
[ "$COMMAND" = request ] || load_setup
case "$COMMAND" in
  boot) cmd_boot ;;
  request) cmd_request ;;
  txpower) cmd_txpower ;;
  refresh) cmd_refresh ;;
  home | own) cmd_switch "$COMMAND" ;;
  power) cmd_power "$@" ;;
  *)
    usage >&2
    exit 2
    ;;
esac
