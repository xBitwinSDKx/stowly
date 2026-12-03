"""Der Befehl, der den Updater-Container anlegt oder erneuert (docs/integrationen.md, 10.7).

Der Server kennt dafür nur die ID seines eigenen Containers; nach dem Image fragt der Befehl Docker selbst.
Die ID steht in ``/proc/self/mountinfo``: Docker bindet ``/etc/hostname``, ``/etc/hosts`` und
``/etc/resolv.conf`` aus ``…/containers/<64 hex>/`` ein. Der Hostname taugt nicht dafür; DSM setzt ihn auf
den Namen des Containers. Der Updater-Container selbst findet seine ID auf demselben Weg
(``own_container_id``).
"""

import re
from pathlib import Path

MOUNTINFO = Path("/proc/self/mountinfo")
NAME = "stowly-updater"
DOCKER = "/usr/local/bin/docker"
# So viel liest der Server höchstens aus mountinfo; ein Container hat dort ein paar Dutzend Zeilen.
MOUNTINFO_MAX = 256 * 1024
_CONTAINER = re.compile(r"/containers/([0-9a-f]{64})/")


def own_container_id(mountinfo: Path = MOUNTINFO) -> str | None:
    """Die ID des Containers, in dem dieser Prozess läuft; ``None`` außerhalb eines Containers."""
    try:
        with mountinfo.open("rb") as handle:
            text = handle.read(MOUNTINFO_MAX).decode("utf-8", "replace")
    except OSError:
        return None
    match = _CONTAINER.search(text)
    return match.group(1) if match else None


def build(container_id: str) -> str:
    """Der Befehl wie in docs/integrationen.md, 10.7: eine Zeile, die in ``sh`` und in ``bash`` läuft.

    Zuerst fragt er Docker nach dem Image des laufenden Stowly (als ID, ``{{.Image}}``): So stammt der
    Updater immer aus demselben Image wie der Server, auch bei einer Vorabversion, die sich mit der Nummer
    der fertigen Version meldet. Nur wenn das gelang, löscht er den alten Updater und legt den neuen an;
    eine vergessene Aufgabe mit einer alten ID richtet so nichts an.

    ``--user 0:0``, weil nur root den Socket öffnen darf; ``--network none``, weil Docker selbst das
    Image lädt; ``--no-healthcheck``, weil die Probe des Images den Port 8010 fragt.
    """
    return (
        f"img=$({DOCKER} inspect --format '{{{{.Image}}}}' {container_id}) && "
        f"{{ {DOCKER} rm -f {NAME}; "
        f"{DOCKER} run -d --name {NAME} --restart unless-stopped --user 0:0 --network none --read-only "
        "--tmpfs /tmp --no-healthcheck -v /var/run/docker.sock:/var/run/docker.sock "
        f'--volumes-from {container_id} "$img" python -m stowly.updater; }}'
    )


def updater_command(*, mountinfo: Path | None = None) -> str | None:
    """Der fertige Befehl für ``UpdateStatus.updater_command``; ``None``, wenn der Server seine eigene
    Container-ID nicht kennt (er läuft dann in keinem Container)."""
    container_id = own_container_id(MOUNTINFO if mountinfo is None else mountinfo)
    return None if container_id is None else build(container_id)
