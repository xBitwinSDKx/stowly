"""Die Probe des Images (server/stowly/healthcheck.py; docs/plan-0.7.md, Abschnitt 3).

Ohne Docker, und auf dem Entwicklungsrechner ohne Linux. Geprüft wird:

* die Wahl der Adresse gegen einen nachgebildeten Kernel (``Kernel``), in den Fällen, in denen sie stimmen
  muss: Netz bridge wie bei DSM, ein Netz von Docker Compose, ``--network host`` und ohne Netz;
* die Anfrage gegen einen kleinen HTTP-Server auf 127.0.0.1: gesund, nicht gesund, die Frist, der Satz im
  Fehlerfall und die Exit-Codes;
* in einem eigenen Prozess, was die Probe lädt und wie sie als ``python -m stowly.healthcheck`` endet;
* unter Linux zusätzlich der echte Kernel: seine Antworten und eine Anfrage über die eigene Adresse.

Kein Test schickt ein Paket ins Netz.
"""

import contextlib
import errno
import http.server
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import types
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from stowly import healthcheck

SERVER_DIR = Path(__file__).resolve().parents[1]
ON_LINUX = sys.platform.startswith("linux")

# Flags, wie sie der Kernel meldet (ifconfig zeigt dieselben Zahlen).
LOOPBACK_UP = 73  # UP, LOOPBACK, RUNNING
UP = 4163  # UP, BROADCAST, RUNNING, MULTICAST
NO_CARRIER = 4099  # eingeschaltet, aber ohne Verbindung
DOWN = 4098  # ausgeschaltet
TUNNEL = 128  # NOARP: ein Tunnel-Gerät, ausgeschaltet
# Die beiden Abfragen der Probe (linux/sockios.h).
SIOCGIFFLAGS = 0x8913
SIOCGIFADDR = 0x8915
NUL = bytes(1)


@dataclass(frozen=True)
class Interface:
    index: int
    name: str
    flags: int
    address: str | None = None
    # Mit diesem Fehler scheitert jede Abfrage zu dieser Netzwerkschnittstelle.
    fails: int | None = None


class Kernel:
    """Was der Kernel der Probe antwortet: ``if_nameindex`` und die beiden Abfragen je Netzwerkschnittstelle
    (``ioctl`` mit ``struct ifreq``, hier in der Größe von x86-64)."""

    def __init__(self, *interfaces: Interface) -> None:
        self.interfaces = {interface.name: interface for interface in interfaces}
        self.listed = [(interface.index, interface.name) for interface in interfaces]
        self.asked: list[tuple[str, int]] = []

    def if_nameindex(self) -> list[tuple[int, str]]:
        return list(self.listed)

    def ioctl(self, query: socket.socket, request: int, ifreq: bytes) -> bytes:
        assert (query.family, query.type) == (socket.AF_INET, socket.SOCK_DGRAM)
        # 16 Bytes Name mit Nullbyte am Ende, dahinter 24 Bytes für die Antwort.
        assert len(ifreq) == 40 and NUL in ifreq[:16] and not any(ifreq[16:])
        name = ifreq[:16].split(NUL, 1)[0].decode()
        self.asked.append((name, request))
        interface = self.interfaces.get(name)
        if interface is None:
            raise OSError(errno.ENODEV, "No such device")
        if interface.fails is not None:
            raise OSError(interface.fails, "nachgebildet")
        if request == SIOCGIFFLAGS:  # ein short
            return ifreq[:16] + struct.pack("=H", interface.flags) + bytes(22)
        if request == SIOCGIFADDR:  # sockaddr_in: Familie (AF_INET ist 2), Port, Adresse
            if interface.address is None:
                raise OSError(errno.EADDRNOTAVAIL, "Cannot assign requested address")
            return ifreq[:16] + struct.pack("=HH", 2, 0) + socket.inet_aton(interface.address) + bytes(16)
        raise OSError(errno.ENOTTY, "Inappropriate ioctl for device")


@pytest.fixture
def kernel(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Kernel]:
    """Setzt einen nachgebildeten Kernel an die Stelle des echten."""

    def install(*interfaces: Interface) -> Kernel:
        fake = Kernel(*interfaces)
        monkeypatch.setattr(socket, "if_nameindex", fake.if_nameindex)
        monkeypatch.setitem(sys.modules, "fcntl", types.SimpleNamespace(ioctl=fake.ioctl))
        return fake

    return install


LO = Interface(1, "lo", LOOPBACK_UP, "127.0.0.1")
# Ein Container im Netz bridge, wie ihn DSM per Mausklick anlegt (fixtures/dsm_container_inspect.json).
BRIDGE = (LO, Interface(68, "eth0", UP, "172.17.0.2"))
# Dasselbe auf einem Host mit geladenen Tunnel-Modulen: Deren Geräte legt der Kernel in jedem Container an,
# ausgeschaltet und ohne Adresse.
BRIDGE_WITH_TUNNELS = (
    LO,
    Interface(2, "tunl0", TUNNEL),
    Interface(3, "sit0", TUNNEL),
    Interface(4, "ip6tnl0", TUNNEL),
    Interface(68, "eth0", UP, "172.17.0.2"),
)
# Ein Dienst von Docker Compose in zwei Netzen.
COMPOSE = (LO, Interface(11, "eth0", UP, "172.18.0.2"), Interface(13, "eth1", UP, "172.19.0.3"))
# --network host: die Netzwerkschnittstellen des Hosts. Ein Anschluss im Verbund ohne eigene Adresse, ein
# ausgeschalteter mit Adresse, der Verbund selbst, die Brücke von Docker ohne Container daran und das Ende
# eines Containers.
HOST = (
    LO,
    Interface(2, "eth0", UP),
    Interface(3, "eth1", DOWN, "198.51.100.7"),
    Interface(4, "bond0", UP, "192.0.2.10"),
    Interface(5, "docker0", NO_CARRIER, "172.17.0.1"),
    Interface(9, "veth1a2b3c4", UP),
)
NONE = (LO,)


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Statt einer Anfrage: Unter jeder Adresse antwortet ein gesunder Server. Liefert, wer gefragt wurde."""
    addresses: list[str] = []

    def status_of(address: str) -> int:
        addresses.append(address)
        return 200

    monkeypatch.setattr(healthcheck, "status_of", status_of)
    return addresses


# --- Die Wahl der Adresse ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("interfaces", "own"),
    [
        (BRIDGE, ["172.17.0.2"]),
        (BRIDGE_WITH_TUNNELS, ["172.17.0.2"]),
        (COMPOSE, ["172.18.0.2", "172.19.0.3"]),
        (HOST, ["192.0.2.10", "172.17.0.1"]),
        (NONE, []),
    ],
    ids=["bridge", "bridge-mit-tunneln", "compose", "host", "ohne-netz"],
)
def test_the_kernel_names_the_own_addresses_and_the_first_one_is_asked(
    kernel: Callable[..., Kernel], asked: list[str], interfaces: tuple[Interface, ...], own: list[str]
) -> None:
    kernel(*interfaces)
    assert healthcheck.own_addresses() == own
    assert healthcheck.problem() is None
    # Ohne Netz, und nur dann, gilt 127.0.0.1.
    assert asked == [own[0] if own else "127.0.0.1"]


def test_the_order_is_the_one_of_the_kernel_not_the_one_of_its_answer(kernel: Callable[..., Kernel]) -> None:
    kernel(*reversed(COMPOSE))
    assert healthcheck.own_addresses() == ["172.18.0.2", "172.19.0.3"]


def test_a_loopback_address_is_never_an_own_address(kernel: Callable[..., Kernel], asked: list[str]) -> None:
    """Auch nicht auf einer anderen Netzwerkschnittstelle als ``lo``: Über 127.x antwortet auch ein Server,
    den von außen niemand erreicht."""
    kernel(LO, Interface(2, "dummy0", UP, "127.0.0.53"), Interface(3, "eth0", UP, "172.17.0.2"))
    assert healthcheck.own_addresses() == ["172.17.0.2"]
    kernel(LO, Interface(2, "dummy0", UP, "127.0.0.53"))
    assert healthcheck.own_addresses() == []
    assert healthcheck.problem() is None and asked == ["127.0.0.1"]


def test_an_interface_that_is_switched_off_does_not_count(kernel: Callable[..., Kernel]) -> None:
    """Zu ihrer Adresse stellt der Kernel nichts zu: Die Anfrage ginge über die Route nach außen. Ohne
    Verbindung, aber eingeschaltet, zählt sie."""
    kernel(LO, Interface(2, "eth0", DOWN, "172.17.0.2"), Interface(3, "eth1", NO_CARRIER, "172.18.0.2"))
    assert healthcheck.own_addresses() == ["172.18.0.2"]


def test_an_interface_that_vanishes_meanwhile_is_skipped(kernel: Callable[..., Kernel]) -> None:
    fake = kernel(*BRIDGE)
    fake.listed.insert(1, (7, "veth-weg"))
    assert healthcheck.own_addresses() == ["172.17.0.2"]
    assert ("veth-weg", SIOCGIFADDR) in fake.asked


def test_neither_the_hostname_nor_a_resolver_is_asked(
    kernel: Callable[..., Kernel], asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """DSM setzt den Hostnamen auf den Namen des Containers, und mit ``--network host`` steht er nicht in
    /etc/hosts: Die Adresse kommt deshalb nie aus einem Namen."""

    def never(*_args: object, **_more: object) -> None:
        pytest.fail("Die Probe hat nach einem Namen gefragt.")

    for name in ("gethostname", "gethostbyname", "gethostbyname_ex", "getfqdn", "getaddrinfo"):
        monkeypatch.setattr(socket, name, never)
    kernel(*BRIDGE)
    assert healthcheck.problem() is None and asked == ["172.17.0.2"]


def test_in_doubt_the_container_is_not_healthy_instead_of_falling_back_to_loopback(
    kernel: Callable[..., Kernel], asked: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """Sagt der Kernel nichts, darf nicht 127.0.0.1 gelten: Ein Server, der nur dort lauscht, gälte als
    gesund, und der Updater löschte den alten Container."""
    kernel(LO, Interface(68, "eth0", UP, "172.17.0.2", fails=errno.EPERM))
    with pytest.raises(PermissionError):
        healthcheck.own_addresses()
    assert healthcheck.main() == 1
    assert asked == []
    assert capsys.readouterr().err == (
        "Nicht gesund: Die eigene Netzadresse lässt sich nicht bestimmen (nachgebildet).\n"
    )


def test_without_the_interface_to_the_kernel_the_container_is_not_healthy(
    asked: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """So endet die Probe außerhalb von Linux, etwa auf dem Entwicklungsrechner unter Windows."""
    monkeypatch.setitem(sys.modules, "fcntl", None)
    assert healthcheck.main() == 1
    assert asked == []
    assert capsys.readouterr().err == (
        "Nicht gesund: Die eigene Netzadresse lässt sich nicht bestimmen (ModuleNotFoundError).\n"
    )


def test_the_port_is_fixed_whatever_the_environment_says(
    kernel: Callable[..., Kernel], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Kleben die Werte eines alten Images am Container, gelten sie für die Probe nicht: Der Server lauscht
    fest auf 8010, und wer das im Container verstellt, wird nicht gesund."""
    targets: list[tuple[str, int]] = []

    def refuse(target: tuple[str, int], timeout: float) -> socket.socket:
        targets.append(target)
        assert 0 < timeout <= healthcheck.TIMEOUT_S
        raise ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")

    monkeypatch.setenv("STOWLY_HOST", "127.0.0.1")
    monkeypatch.setenv("STOWLY_PORT", "9000")
    monkeypatch.setattr(socket, "create_connection", refuse)
    kernel(*BRIDGE)
    assert healthcheck.PORT == 8010
    assert healthcheck.main() == 1
    assert targets == [("172.17.0.2", 8010)]
    assert capsys.readouterr().err == (
        "Nicht gesund: Unter 172.17.0.2:8010 antwortet Stowly nicht (Connection refused).\n"
    )


# --- Die Anfrage ------------------------------------------------------------------------------------


@dataclass
class Served:
    port: int
    requests: list[tuple[str, str, str | None]]


@contextlib.contextmanager
def serving(status: int, bound: str = "127.0.0.1") -> Iterator[Served]:
    """Ein kleiner HTTP-Server, der jede Anfrage mit ``status`` beantwortet."""
    requests: list[tuple[str, str, str | None]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            requests.append((self.command, self.path, self.headers.get("Host")))
            body = json.dumps({"app": "stowly", "status": "ok"}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            # Die Probe liest nur die Statuszeile und legt dann auf, vielleicht noch vor dem Rumpf.
            with contextlib.suppress(OSError):
                self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer((bound, 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield Served(server.server_address[1], requests)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=30)


@contextlib.contextmanager
def answering(answer: Callable[[socket.socket], None]) -> Iterator[int]:
    """Ein Server auf 127.0.0.1 für genau eine Verbindung: liest die Anfrage und überlässt die Antwort
    ``answer``. Liefert seinen Port."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()

        def serve_once() -> None:
            connection, _address = listener.accept()
            with connection, contextlib.suppress(OSError):
                asked = b""
                while b"\r\n\r\n" not in asked:
                    asked += connection.recv(65536) or b"\r\n\r\n"
                answer(connection)

        thread = threading.Thread(target=serve_once, daemon=True)
        thread.start()
        try:
            yield listener.getsockname()[1]
        finally:
            thread.join(timeout=30)
            assert not thread.is_alive()


@pytest.fixture
def local(monkeypatch: pytest.MonkeyPatch) -> Callable[[int], None]:
    """Die Probe fragt 127.0.0.1 unter dem Port des Tests, als hätte der Container kein Netz."""

    def use(port: int) -> None:
        monkeypatch.setattr(healthcheck, "own_addresses", lambda: [])
        monkeypatch.setattr(healthcheck, "PORT", port)

    return use


def test_status_200_is_healthy_and_nothing_is_printed(
    local: Callable[[int], None], capsys: pytest.CaptureFixture[str]
) -> None:
    with serving(200) as server:
        local(server.port)
        assert healthcheck.status_of("127.0.0.1") == 200
        assert healthcheck.problem() is None
        assert healthcheck.main() == 0
    assert server.requests == [("GET", "/api/health", f"127.0.0.1:{server.port}")] * 3
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", "")


@pytest.mark.parametrize("status", [204, 301, 404, 500, 503])
def test_every_other_status_is_not_healthy_and_the_sentence_names_it(
    local: Callable[[int], None], capsys: pytest.CaptureFixture[str], status: int
) -> None:
    """503 schickt die Hilfeseite, wenn sich /data nicht beschreiben lässt (``rescue.py``). Einer Umleitung
    folgt die Probe nicht."""
    with serving(status) as server:
        local(server.port)
        assert healthcheck.main() == 1
    assert len(server.requests) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        f"Nicht gesund: Unter 127.0.0.1:{server.port} antwortet /api/health mit Status {status}.\n"
    )


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_nobody_listening_is_not_healthy(
    local: Callable[[int], None], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    port = free_port()
    local(port)
    # Windows versucht es an einem geschlossenen Port rund zwei Sekunden lang; so lange wartet der Test
    # nicht. Dort endet die Anfrage dann mit der Frist statt mit der Absage.
    monkeypatch.setattr(healthcheck, "TIMEOUT_S", 0.5)
    assert healthcheck.main() == 1
    line = capsys.readouterr().err
    assert line.startswith(f"Nicht gesund: Unter 127.0.0.1:{port} antwortet Stowly nicht (")
    assert line.endswith(").\n") and line.count("\n") == 1


@pytest.mark.parametrize(
    "answer",
    [
        b"",
        b"SSH-2.0-OpenSSH_9.2\r\n",
        b"HTTP/1.1 200",
        b"HTTP/1.1 2000 OK\r\n",
        b"HTTP/1.1 OK\r\n",
        b"200 OK\r\n",
        b"x" * 4096,
    ],
    ids=["nichts", "kein-http", "ohne-zeilenende", "vier-ziffern", "ohne-status", "ohne-version", "endlos"],
)
def test_an_answer_that_is_not_http_is_not_healthy(
    local: Callable[[int], None], capsys: pytest.CaptureFixture[str], answer: bytes
) -> None:
    def send(connection: socket.socket) -> None:
        connection.sendall(answer)

    with answering(send) as port:
        local(port)
        assert healthcheck.status_of("127.0.0.1") == 0
    with answering(send) as port:
        local(port)
        assert healthcheck.main() == 1
    assert capsys.readouterr().err == (
        f"Nicht gesund: Unter 127.0.0.1:{port} antwortet /api/health nicht mit HTTP.\n"
    )


def test_the_status_line_may_arrive_in_pieces(local: Callable[[int], None]) -> None:
    def pieces(connection: socket.socket) -> None:
        for piece in (b"HTT", b"P/1.1 2", b"00 O", b"K\r\nContent-Length: 0\r\n\r\n"):
            connection.sendall(piece)
            time.sleep(0.05)

    with answering(pieces) as port:
        local(port)
        assert healthcheck.status_of("127.0.0.1") == 200


def test_the_deadline_covers_the_whole_request(
    local: Callable[[int], None], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Die Frist eines Sockets gälte je Schritt: Eine Antwort, die alle paar Hundertstel ein Byte schickt,
    hielte die Probe so lange offen, wie sie will, und Docker bräche sie nach 5 Sekunden ab."""
    stop = threading.Event()

    def silent(_connection: socket.socket) -> None:
        stop.wait(30)

    def trickle(connection: socket.socket) -> None:
        while not stop.wait(0.05):
            connection.sendall(b"H")

    monkeypatch.setattr(healthcheck, "TIMEOUT_S", 0.6)
    for answer in (silent, trickle):
        stop.clear()
        with answering(answer) as port:
            local(port)
            started = time.monotonic()
            assert healthcheck.main() == 1
            elapsed = time.monotonic() - started
            stop.set()
        assert 0.5 <= elapsed < 3
        assert capsys.readouterr().err == (
            f"Nicht gesund: Unter 127.0.0.1:{port} antwortet Stowly nicht (keine Antwort in 0.6 Sekunden).\n"
        )


def test_the_deadline_leaves_room_within_the_five_seconds_of_docker() -> None:
    """Docker bricht die Probe nach 5 Sekunden ab (HEALTHCHECK --timeout im Dockerfile, test_image.py);
    davon bleiben mindestens zwei für den Start von Python."""
    assert 0 < healthcheck.TIMEOUT_S <= 3


def test_an_error_inside_the_probe_is_one_sentence_and_never_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken() -> list[str]:
        raise RuntimeError("kaputt")

    monkeypatch.setattr(healthcheck, "own_addresses", broken)
    assert healthcheck.main() == 1
    assert capsys.readouterr().err == "Nicht gesund: Die Probe selbst ist gescheitert (RuntimeError).\n"


# --- In einem eigenen Prozess -----------------------------------------------------------------------


def run_python(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        cwd=SERVER_DIR,
        # Im Image schreibt Python UTF-8 (LANG=C.UTF-8 des Basis-Images); unter Windows nur auf Wunsch.
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def test_the_probe_loads_only_a_small_part_of_the_standard_library() -> None:
    """Docker gibt der Probe 5 Sekunden, und auf einem NAS startet Python langsam: Sie lädt nichts außerhalb
    der Standardbibliothek, von Stowly nur das Paket selbst (es nennt allein die Version) und keines der
    schweren Module der Standardbibliothek.

    ``-S`` lässt site-packages weg: Was eine Entwicklungsumgebung schon beim Start lädt, verdeckte sonst,
    was die Probe selbst lädt. Das Paket kommt dann aus dem Arbeitsverzeichnis.
    """
    code = (
        "import sys; before = set(sys.modules); import stowly.healthcheck; "
        "print(*sorted(set(sys.modules) - before))"
    )
    done = run_python("-S", "-c", code)
    assert done.returncode == 0, done.stderr
    loaded = set(done.stdout.split())
    assert {name for name in loaded if name.split(".")[0] == "stowly"} == {"stowly", "stowly.healthcheck"}
    roots = {name.split(".")[0] for name in loaded} - {"stowly"}
    assert {"socket", "struct"} <= roots <= sys.stdlib_module_names
    heavy = {"argparse", "asyncio", "email", "http", "ipaddress", "json", "logging", "pathlib", "re", "ssl"}
    assert not roots & (heavy | {"subprocess", "threading", "typing", "urllib"})


def test_as_a_module_it_ends_with_0_or_1_and_at_most_one_sentence() -> None:
    """``python -m stowly.healthcheck`` auf diesem Rechner: Ob hier gerade ein Stowly unter der eigenen
    Adresse antwortet, weiß der Test nicht (unter Windows lässt sich die Adresse gar nicht bestimmen). Fest
    steht, wie die Probe endet: mit 0 und ohne Ausgabe oder mit 1 und einem Satz, nie mit 2 (das behält
    Docker sich vor) und nie mit einem Traceback."""
    done = run_python("-m", "stowly.healthcheck")
    assert done.stdout == ""
    if done.returncode == 0:
        assert done.stderr == ""
    else:
        assert done.returncode == 1
        assert done.stderr.startswith("Nicht gesund: ") and done.stderr.endswith(".\n")
        assert done.stderr.count("\n") == 1 and "Traceback" not in done.stderr


# --- Unter Linux: der echte Kernel ------------------------------------------------------------------


@pytest.mark.skipif(not ON_LINUX, reason="fragt den Kernel von Linux")
def test_under_linux_the_real_kernel_answers_and_agrees_with_its_own_routing() -> None:
    addresses = healthcheck.own_addresses()
    assert len(set(addresses)) == len(addresses)
    for address in addresses:
        assert socket.inet_ntoa(socket.inet_aton(address)) == address and not address.startswith("127.")
    # Die Absenderadresse der Route nach außen, wenn es eine gibt: connect legt auf einem UDP-Socket nur
    # das Ziel fest und schickt nichts. Sie muss unter den eigenen Adressen sein.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as routed:
        try:
            routed.connect(("192.0.2.1", 9))
        except OSError:
            return
        source = routed.getsockname()[0]
    if not source.startswith("127."):
        assert source in addresses


@pytest.mark.skipif(not ON_LINUX, reason="fragt den Kernel von Linux")
def test_under_linux_a_server_that_listens_on_loopback_only_is_not_healthy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Der Kern der Probe, ohne Docker: Hat der Rechner eine eigene Adresse, antwortet dort ein Server, der
    an ihr lauscht, und keiner, der nur an 127.0.0.1 lauscht."""
    addresses = healthcheck.own_addresses()
    if not addresses:
        pytest.skip("Dieser Rechner hat kein Netz.")
    own = addresses[0]
    with serving(200, bound=own) as server:
        monkeypatch.setattr(healthcheck, "PORT", server.port)
        assert healthcheck.problem() is None
    assert server.requests == [("GET", "/api/health", f"{own}:{server.port}")]
    with serving(200) as server:
        monkeypatch.setattr(healthcheck, "PORT", server.port)
        found = healthcheck.problem()
    assert found is not None and found.startswith(f"Unter {own}:{server.port} antwortet Stowly nicht (")
    assert server.requests == []
