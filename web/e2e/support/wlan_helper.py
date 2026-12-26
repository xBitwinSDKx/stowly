"""Der echte Druckdienst mit einem Ersatz für den WLAN-Helfer des Pi (pi/network.sh), für support/print.ts:

    python -P wlan_helper.py serve --config stowly-print.toml

Ersetzt ist nur, wer die Aufträge ausführt. Auftrag, Zustand, Antwort und das Eingerichtete (``access-point.conf``)
liegen im Arbeitsverzeichnis statt unter ``/run`` und ``/etc``. Gelesen, zusammengeführt und gespeichert wird mit
denselben Funktionen wie am Pi (``stowly_print.access_point``). Der Ersatz ist an der Reihe, wenn der Dienst auf die
Antwort zu warten beginnt. Er richtet nur ein; ein WLAN umschalten kann er nicht.
"""

import json
import sys
from pathlib import Path

from stowly_print import access_point, network
from stowly_print.__main__ import main
from stowly_print.model import NetworkMode

HERE = Path.cwd()
REQUEST = HERE / network.REQUEST_NAME
STATE = HERE / network.STATE_NAME
SETUP = HERE / "access-point.conf"


def helper(_seconds: float) -> None:
    order = access_point.take_request(REQUEST, owner_uid=REQUEST.stat().st_uid)
    if order.setup.remove:
        SETUP.unlink()
        ssid = None
    else:
        setup = access_point.merge_setup(access_point.read_setup(SETUP), order.setup)
        access_point.write_atomic(SETUP, access_point.setup_text(setup), 0o600)
        ssid = setup.ssid
    state = network.state_dict(network.HelperState(mode=NetworkMode.HOME, own_ssid=ssid))
    access_point.write_atomic(STATE, json.dumps(state), 0o644)
    access_point.write_atomic(HERE / network.ANSWER_NAME, f"{order.id} ok\n", 0o644)


control = network.HelperControl(
    request_dir=HERE, state_file=STATE, address_of=lambda _interface: "192.168.1.50", sleep=helper
)
network.control = lambda: control
sys.exit(main())
