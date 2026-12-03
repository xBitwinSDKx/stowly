"""Die Probe des Images: ``python -m stowly.healthcheck`` (HEALTHCHECK im Dockerfile).

Exit-Code 0 heißt gesund: ``GET /api/health`` antwortet mit Status 200, mehr prüft sie nicht. Sonst endet
sie mit 1 und einem Satz auf der Standardfehlerausgabe; ``docker inspect`` zeigt ihn unter ``Health.Log``.

Gefragt wird über die eigene Netzadresse des Containers, fest auf Port 8010, und nicht über 127.0.0.1: Dort
antwortet auch ein Server, der nur an 127.0.0.1 lauscht und den außerhalb des Containers niemand erreicht.
Eine Probe über 127.0.0.1 bliebe dann grün, und nach einem Update löschte der Updater den alten Container
(``updater/run.py``, ``wait_healthy``). Nur ein Container ohne Netz (``--network none``) hat keine eigene
Adresse; dort gilt 127.0.0.1.

Die eigene Adresse nennt der Kernel: Die Probe geht seine Netzwerkschnittstellen durch (``if_nameindex``)
und nimmt die erste IPv4-Adresse (``SIOCGIFADDR``) einer eingeschalteten (``SIOCGIFFLAGS``), die nicht mit
127 beginnt. Das braucht keinen Namen und keine Route, und es schickt kein Paket:

* Nicht über den Hostnamen: Wohin er zeigt, steht in ``/etc/hosts``. Im Netz bridge schreibt Docker die
  Datei, auch wenn DSM den Hostnamen auf den Namen des Containers setzt; mit ``--network host`` aber ist es
  die Datei des Hosts, die den Namen oft gar nicht oder mit 127.0.1.1 nennt. Ohne Eintrag fragte der
  Resolver das DNS im Netz und wartete darauf.
* Nicht über die Absenderadresse der Route nach außen: Ein Netz ohne Gateway (Compose, ``internal: true``)
  hat keine, und die Probe fiele auf 127.0.0.1 zurück.

So stimmt die Adresse im Netz bridge und in einem Netz von Docker Compose (die von ``eth0``), mit
``--network host`` (eine des Hosts) und ohne Netz (dort gibt es nur ``lo``). Bei mehreren Adressen genügt
die erste: Im Image lauscht der Server an allen (0.0.0.0); lauscht er nur an 127.0.0.1, an keiner davon.
Eine Anfrage an eine eigene Adresse stellt der Kernel selbst zu, sie verlässt den Container nicht. Das gilt
nicht für die Adresse einer ausgeschalteten Netzwerkschnittstelle, dorthin ginge es über die Route nach
außen; sie zählt deshalb nicht mit.

Im Zweifel nicht gesund: Lässt sich der Kernel nicht fragen, gilt nicht 127.0.0.1, sondern die Probe
scheitert. Ein Irrtum in diese Richtung führt ein Update zurück auf die alte Version, der andere löschte
den alten Container.

Docker bricht die Probe nach 5 Sekunden ab, und auf einem NAS startet Python langsam. Deshalb hat die
Anfrage eine eigene, kürzere Frist (``TIMEOUT_S``), und die Probe lädt nur wenig aus der Standardbibliothek
(kein ``http.client``, kein ``ssl``) und kein anderes Modul von Stowly. Die Umgebung liest sie nicht.
"""

import errno
import os
import socket
import struct
import sys
import time

PORT = 8010
LOOPBACK = "127.0.0.1"
# Frist für die ganze Anfrage, vom Verbinden bis zur Statuszeile. Bis zu den 5 Sekunden von Docker
# (HEALTHCHECK --timeout im Dockerfile) bleibt so Zeit für den Start von Python.
TIMEOUT_S = 3.0
# Mehr liest die Probe nicht: Die Statuszeile steht am Anfang der Antwort.
HEAD_MAX = 256
# Abfragen an den Kernel (linux/sockios.h) und das Flag „eingeschaltet" (linux/if.h).
SIOCGIFFLAGS = 0x8913
SIOCGIFADDR = 0x8915
IFF_UP = 0x1


def own_addresses() -> list[str]:
    """Die IPv4-Adressen der eingeschalteten Netzwerkschnittstellen in der Reihenfolge des Kernels, ohne
    Loopback (127.x). Leer heißt: Der Container hat kein Netz."""
    import fcntl  # nur unter POSIX vorhanden; das Modul selbst lädt überall

    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as query:
        for _index, name in sorted(socket.if_nameindex()):
            # struct ifreq: 16 Bytes Name, dahinter die Antwort: die Flags ab Byte 16, die Adresse (als
            # sockaddr_in) ab Byte 20.
            request = struct.pack("16s24x", os.fsencode(name))
            try:
                address = socket.inet_ntoa(fcntl.ioctl(query, SIOCGIFADDR, request)[20:24])
                (flags,) = struct.unpack_from("H", fcntl.ioctl(query, SIOCGIFFLAGS, request), 16)
            except OSError as exc:
                # Ohne IPv4-Adresse oder inzwischen verschwunden: Diese zählt nicht. Jeder andere Fehler
                # ist ein Zweifel und geht an den Aufrufer.
                if exc.errno in (errno.EADDRNOTAVAIL, errno.ENODEV):
                    continue
                raise
            if flags & IFF_UP and not address.startswith("127."):
                found.append(address)
    return found


def status_of(address: str) -> int:
    """Der Status, mit dem ``/api/health`` unter ``address`` antwortet; 0, wenn dort kein HTTP antwortet.

    ``TIMEOUT_S`` gilt für alles zusammen, vom Verbinden bis zur Statuszeile; danach ``TimeoutError``.
    """
    deadline = time.monotonic() + TIMEOUT_S

    def left() -> float:
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError
        return seconds

    head = b""
    with socket.create_connection((address, PORT), timeout=left()) as connection:
        connection.settimeout(left())
        connection.sendall(
            f"GET /api/health HTTP/1.1\r\nHost: {address}:{PORT}\r\nConnection: close\r\n\r\n".encode()
        )
        while b"\n" not in head and len(head) < HEAD_MAX:
            connection.settimeout(left())
            chunk = connection.recv(HEAD_MAX)
            if not chunk:
                break
            head += chunk
    line, newline, _rest = head.partition(b"\n")
    parts = line.split()
    if not newline or len(parts) < 2 or not parts[0].startswith(b"HTTP/"):
        return 0
    return int(parts[1]) if len(parts[1]) == 3 and parts[1].isdigit() else 0


def _reason(exc: Exception) -> str:
    if isinstance(exc, TimeoutError) and not exc.strerror:
        return f"keine Antwort in {TIMEOUT_S:g} Sekunden"
    return getattr(exc, "strerror", None) or type(exc).__name__


def problem() -> str | None:
    """Warum der Container nicht gesund ist, in einem Satz; ``None``, wenn er es ist."""
    try:
        addresses = own_addresses()
    except (ImportError, OSError) as exc:
        return f"Die eigene Netzadresse lässt sich nicht bestimmen ({_reason(exc)})."
    address = addresses[0] if addresses else LOOPBACK
    try:
        status = status_of(address)
    except OSError as exc:
        return f"Unter {address}:{PORT} antwortet Stowly nicht ({_reason(exc)})."
    if status != 200:
        answer = f"mit Status {status}" if status else "nicht mit HTTP"
        return f"Unter {address}:{PORT} antwortet /api/health {answer}."
    return None


def main() -> int:
    try:
        found = problem()
    except Exception as exc:  # nie ein Traceback: Die Ausgabe steht unter Health.Log
        found = f"Die Probe selbst ist gescheitert ({type(exc).__name__})."
    if found is None:
        return 0
    print(f"Nicht gesund: {found}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
