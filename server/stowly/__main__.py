"""Startet den Server: ``python -m stowly``.

Im Image ohne jedes Argument: Wo Stowly lauscht und seine Dateien findet, steht im Code (``config.py``), und
aus der Umgebung kommen nur die Namen in ``config.ENVIRONMENT``. Die Argumente verlegen den Ort für
Entwicklung und Tests (``--dev``, ``--host``, ``--port``, ``--https-port``, ``--data-dir``, ``--web-dir``,
``--off-url``, ``--anthropic-url``, ``--recall-url``); ``--new-dataset``, ``--check`` und ``--set-password``
erledigen eine Aufgabe und enden.

Exit-Codes: 2 bei einem Konfigurationsfehler (ein Wert oder Argument taugt nicht, oder am Container steht
noch eine Variable aus ``config.REFUSED``) und wenn ``--set-password`` unter einem anderen Benutzer läuft
als dem Besitzer der Datenbank, 3, wenn der Installation etwas fehlt (``incomplete``) oder der Start
scheiterte, 1, wenn ``--new-dataset`` oder ``--set-password`` nichts ändern konnte.

Zwei Listener in einer Ereignisschleife, dieselbe App (docs/integrationen.md, 11.4): HTTP und, wo der Ort
einen Port dafür nennt, HTTPS mit der eigenen CA. Der Lebenszyklus der App umschließt beide: Die Dienste
stehen, bevor ein Port aufgeht, und enden erst nach beiden Listenern. Ist ``/data`` nicht beschreibbar,
zeigt statt des Servers eine Hilfeseite den Grund (``rescue.py``).

Vor ``create_app`` spielt ``restore.resume`` eine bereitgelegte Sicherung ein (docs/sync-protokoll.md,
11.9). Nach dem Anwenden ruft die App ``request_restart``: Beide Listener enden sauber, dann ersetzt sich
der Prozess mit ``os.execv`` selbst (unter Windows startet er im selben Prozess neu).
"""

import argparse
import asyncio
import contextlib
import getpass
import logging
import os
import signal
import socket
import sqlite3
import ssl
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from types import FrameType

import uvicorn
from fastapi import FastAPI
from uvicorn.server import HANDLED_SIGNALS

from stowly import __version__, accesslog, auth, config, db, pi_bundle, rescue, restore
from stowly.app import create_app, prepare_database, release_waiting
from stowly.config import DEV_PASSWORD, INSTALLED, Settings
from stowly.contract.limits import LIMITS
from stowly.tls import CaUnavailable, TlsManager

# Exit-Code, wenn eine Aufgabe (--new-dataset, --set-password) nichts ändern konnte: keine Datenbank, eine
# Eingabe, die nicht taugt, oder ein Abbruch.
TASK_FAILURE = 1
# Exit-Code bei einem Konfigurationsfehler: Ein Wert aus der Umgebung oder ein Argument taugt nicht, oder am
# Container steht noch eine Variable, die es nicht mehr gibt (config.REFUSED). Ebenso, wenn --set-password
# unter einem anderen Benutzer läuft als dem Besitzer der Datenbank.
CONFIG_FAILURE = 2
# Exit-Code, wenn der Installation etwas fehlt (``incomplete``) oder der Server nicht starten konnte (wie bei
# uvicorn.run, etwa Port belegt); ebenso, wenn sich der Prozess nach einem Zurückspielen nicht ersetzen ließ:
# Dann startet Docker ihn neu.
STARTUP_FAILURE = 3
# Unter POSIX ersetzt sich der Prozess nach einem Zurückspielen selbst (os.execv, die PID bleibt);
# unter Windows (Entwicklung) gibt es kein echtes execv, dort beginnt main() im selben Prozess von vorn.
RESTART_IN_PROCESS = os.name != "posix"
# Beim Beenden höchstens so lange auf laufende Anfragen warten: Eine Abfrage mit ?wait=30 am
# Druckdienst hielte das Herunterfahren sonst auf, und Docker beendet nach 10 Sekunden hart.
GRACEFUL_SHUTDOWN_S = 5

log = logging.getLogger("stowly")


class Server(uvicorn.Server):
    """uvicorn für einen Listener von Stowly: ohne eigene Signale und mit einem Schritt vor dem Herunterfahren.

    Signale fängt ``Listeners`` für beide Listener zusammen. uvicorn wartet beim Beenden zuerst auf
    laufende Anfragen und fährt erst danach die App herunter. Wer gerade beim Nachschlagen wartet
    (``GET /api/lookup/…?wait=8``), bekommt deshalb vorher seine Antwort (``release_waiting``) und hält
    das Beenden nicht auf.
    """

    def __init__(
        self, config: uvicorn.Config, app: FastAPI, *, on_started: Callable[[], None] | None = None
    ) -> None:
        super().__init__(config)
        self.stowly_app = app
        self.on_started = on_started

    def capture_signals(self) -> contextlib.AbstractContextManager[None]:
        return contextlib.nullcontext()

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started and self.on_started is not None:
            self.on_started()

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        release_waiting(self.stowly_app)
        await super().shutdown(sockets=sockets)


async def _serve(server: Server) -> BaseException | None:
    """Lässt einen Listener laufen; liefert, woran er scheiterte, statt es weiterzuwerfen.

    uvicorn beendet einen gescheiterten Start (Port belegt) mit ``sys.exit(3)``. Ein ``SystemExit`` in
    einer asyncio-Aufgabe risse die ganze Ereignisschleife mit, also auch den anderen Listener.
    """
    try:
        await server.serve()
    except (SystemExit, CaUnavailable) as exc:
        return exc
    except Exception as exc:
        log.exception("Der Listener auf Port %s ist unerwartet gescheitert.", server.config.port)
        return exc
    return None


class Listeners:
    """HTTP und, mit ``settings.https_port``, HTTPS: zwei ``uvicorn.Server`` mit ``lifespan`` aus und ohne
    Proxy-Kopfzeilen (ob eine Anfrage über HTTPS kam, sagt ``scope["scheme"]``)."""

    def __init__(self, app: FastAPI, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        self.tls: TlsManager = app.state.tls
        # Nach dem Anwenden einer Sicherung (api/restore.py): Die App bittet um einen Neustart.
        self.restart_requested = False
        self._loop: asyncio.AbstractEventLoop | None = None
        app.state.request_restart = self.request_restart
        self.http = Server(
            uvicorn.Config(
                app,
                host=settings.host,
                port=settings.port,
                lifespan="off",
                proxy_headers=False,
                log_level=settings.log_level,
                timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S,
            ),
            app,
        )
        self.https: Server | None = None
        if settings.https_port is not None:
            self.https = Server(
                uvicorn.Config(
                    app,
                    host=settings.host,
                    port=settings.https_port,
                    lifespan="off",
                    proxy_headers=False,
                    # Das Logging hat der HTTP-Listener schon eingerichtet.
                    log_config=None,
                    log_level=settings.log_level,
                    timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S,
                    ssl_context_factory=self._ssl_context,
                ),
                app,
                on_started=self.tls.started,
            )
        # Die Configs oben haben das Logging von uvicorn neu eingerichtet; der Filter am Logger bleibt dabei,
        # doppelt hält besser (install setzt ihn höchstens einmal).
        accesslog.install()

    @property
    def servers(self) -> list[Server]:
        return [server for server in (self.http, self.https) if server is not None]

    def _ssl_context(self, _config: uvicorn.Config, _default: Callable[[], ssl.SSLContext]) -> ssl.SSLContext:
        """Der Kontext des ``TlsManager``: Ein neues Zertifikat lädt er später in denselben Kontext."""
        return self.tls.context()

    def stop(self, *, force: bool = False) -> None:
        """Beendet beide Listener; ``force`` wartet nicht mehr auf laufende Anfragen."""
        for server in self.servers:
            server.should_exit = True
            if force:
                server.force_exit = True

    def request_restart(self) -> None:
        """Beide Listener sauber beenden (laufende Anfragen werden fertig, der Lebenszyklus der App läuft ab);
        danach startet ``main`` Stowly neu. Darf aus jedem Thread gerufen werden."""
        self.restart_requested = True
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self.stop)
        else:
            self.stop()

    def _on_signal(self, signum: int, _frame: FrameType | None) -> None:
        # Ein zweites Strg+C wartet nicht mehr auf laufende Anfragen (wie bei uvicorn).
        self.stop(force=signum == signal.SIGINT and self.http.should_exit)

    def _capture_signals(self) -> Callable[[], None]:
        """SIGINT, SIGTERM (und unter Windows SIGBREAK) beenden beide Listener. Nur im Haupt-Thread."""
        if threading.current_thread() is not threading.main_thread():
            return lambda: None
        previous = {signum: signal.signal(signum, self._on_signal) for signum in HANDLED_SIGNALS}

        def restore() -> None:
            for signum, handler in previous.items():
                signal.signal(signum, handler)

        return restore

    async def serve(self) -> int:
        """Lebenszyklus der App um beide Listener; liefert den Exit-Code (0, oder 3 ohne HTTP)."""
        restore_signals = self._capture_signals()
        self._loop = asyncio.get_running_loop()
        self.tls.attach(self._loop)
        entered = False
        try:
            async with self.app.router.lifespan_context(self.app):
                entered = True
                return await self._listen()
        except Exception:
            if entered:
                raise
            log.exception("Stowly ließ sich nicht starten.")
            return STARTUP_FAILURE
        finally:
            self.tls.detach()
            restore_signals()
            self._loop = None

    async def _listen(self) -> int:
        http_task = asyncio.create_task(_serve(self.http), name="stowly-http")
        while not self.http.started and not http_task.done():
            await asyncio.sleep(0.02)
        if not self.http.started:
            # HTTP ließ sich nicht starten (etwa Port belegt): Exit 3, HTTPS startet gar nicht erst.
            await http_task
            return STARTUP_FAILURE
        https_task = None
        if self.https is not None:
            https_task = asyncio.create_task(self._serve_https(self.https), name="stowly-https")
        try:
            await http_task
        finally:
            if self.https is not None and https_task is not None:
                self.https.should_exit = True
                await https_task
        return 0

    async def _serve_https(self, server: Server) -> None:
        problem = await _serve(server)
        if server.started:
            self.tls.stopped()
            return
        port = self.settings.https_port
        if isinstance(problem, CaUnavailable):
            reason = str(problem)
        else:
            reason = f"Der Port {port} ist belegt oder nicht erlaubt (Einzelheiten im Log)."
        self.tls.failed(f"Der HTTPS-Listener auf Port {port} läuft nicht: {reason} HTTP läuft weiter.")


def configure_logging(level: str) -> None:
    """Meldungen des Servers (``stowly.*``) und des Druckdienstes (``stowly_print.*``) im Stil von
    uvicorn auf die Standardfehlerausgabe.

    uvicorn richtet nur seine eigenen Logger ein. Ohne das hier gingen Hinweise des
    Hintergrund-Ablaufs unter. Tokens und das Passwort werden nie protokolliert. Seit 0.8.0 zeigt auch das
    Zugriffslog von uvicorn den Schlüssel eines Kalender-Abos nicht (``accesslog``): Der Filter sitzt an den
    Loggern und übersteht so jeden ``uvicorn.Config``, auch nach einem Neustart im selben Prozess.
    """
    numeric = logging.DEBUG if level == "trace" else getattr(logging, level.upper(), logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
    for name in ("stowly", "stowly_print"):
        logger = logging.getLogger(name)
        logger.handlers[:] = [handler]
        logger.setLevel(numeric)
        logger.propagate = False
    accesslog.install()


def renew_dataset(settings: Settings) -> int:
    """``--new-dataset``: neue Kennung des Datenbestands, damit alle Geräte neu abziehen."""
    if not settings.database_path.is_file():
        print(f"Die Datenbank {settings.database_path} gibt es nicht.", file=sys.stderr)
        return TASK_FAILURE
    prepare_database(settings)
    con = db.connect(settings.database_path)
    try:
        dataset_id = db.renew_dataset_id(con)
    finally:
        con.close()
    print(f"Neue Kennung des Datenbestands: {dataset_id}")
    print("Alle Geräte holen den Bestand beim nächsten Abgleich vollständig neu.")
    return 0


# --set-password: die Fragen, der Erfolg und der Aufruf als Besitzer der Datenbank. Das Passwort selbst
# steht in keiner Ausgabe.
ASK_PASSWORD = "Neues Haushalts-Passwort: "
ASK_AGAIN = "Noch einmal zur Bestätigung: "
PASSWORD_SET = (
    "Das Haushalts-Passwort ist neu gesetzt. Es gilt ab der nächsten Anmeldung, ohne Neustart; angemeldete "
    "Geräte bleiben angemeldet."
)
SET_PASSWORD_COMMAND = "docker exec -it -u stowly <Container> python -m stowly --set-password"


def _chown_advice(path: Path) -> str:
    """Der Ausweg, wenn stowly im Datenordner nicht schreiben darf: wie auf der Hilfeseite (``rescue.page``)
    den ganzen Ordner stowly geben, denn neben der Datenbank liegen womöglich ``-wal`` und ``-shm``."""
    return (
        f"Bitte den Ordner, den Docker als {path.parent} einbindet, stowly geben, auf dem Rechner (am NAS per "
        f"SSH): sudo chown -R {rescue.IMAGE_UID}:{rescue.IMAGE_UID} <Ordner>. Am NAS ist <Ordner> etwa "
        "/volume1/docker/stowly; bei einem Volume nennt ihn docker volume inspect. Dann den Befehl noch einmal "
        "aufrufen."
    )


def _owner_problem(path: Path) -> str | None:
    """Läuft dieser Aufruf unter einem anderen Benutzer, als dem die Datenbank gehört (etwa als root)? Dann
    entstünden Dateien neben ihr, die der Server nicht schreiben kann. Läuft er schon als stowly, gehört die
    Datei jemand anderem, etwa nach einem Umzug per File Station; dann hilft nur, den Datenordner stowly zu
    geben. Unter Windows gibt es keine Nummer des Benutzers und nichts zu prüfen."""
    effective_uid = getattr(os, "geteuid", None)
    if effective_uid is None:
        return None
    uid, owner = effective_uid(), path.stat().st_uid
    if uid == owner:
        return None
    if uid == rescue.IMAGE_UID:
        return (
            f"Die Datenbank {path} gehört dem Benutzer mit der Nummer {owner}; dieser Aufruf läuft als stowly "
            f"({uid}). Nichts geändert. {_chown_advice(path)}"
        )
    return (
        f"Die Datenbank gehört dem Benutzer mit der Nummer {owner}, dieser Aufruf läuft als {uid}; so "
        "entstünden Dateien, die Stowly nicht schreiben kann. Nichts geändert. Bitte als Benutzer stowly "
        f"aufrufen: {SET_PASSWORD_COMMAND}"
    )


def _password_problem(password: str) -> str | None:
    """Was gegen ein neues Passwort spricht, nach denselben Regeln wie in der App; ``None``, wenn nichts."""
    if not password:
        return "Kein Passwort eingegeben; nichts geändert."
    if len(password) < LIMITS["password_min"]:
        return f"Das Passwort ist zu kurz, mindestens {LIMITS['password_min']} Zeichen; nichts geändert."
    if len(password) > LIMITS["password"]:
        return f"Das Passwort ist zu lang, höchstens {LIMITS['password']} Zeichen; nichts geändert."
    return None


def set_password(settings: Settings, ask: Callable[[str], str] | None = None) -> int:
    """``--set-password``: setzt das Haushalts-Passwort neu, etwa wenn es vergessen ist.

    Fragt zweimal ohne Anzeige (``getpass``) und speichert nur den Hash (``auth.set_password``). Braucht nur
    den Datenordner, keinen laufenden Server: Ein laufender prüft die nächste Anmeldung gegen den neuen
    Hash, und angemeldete Geräte bleiben angemeldet. Legt nichts an: Ohne Datenbank endet der Befehl.

    Exit-Code 0 nach dem Setzen, 2 unter einem anderen Benutzer als dem Besitzer der Datenbank, sonst 1
    (keine Datenbank, eine Eingabe, die nicht taugt, ein Abbruch, ein Datenordner, in den stowly nicht
    schreiben darf).
    """
    ask = ask or getpass.getpass
    path = settings.database_path
    if not path.is_file():
        _say(f"Die Datenbank {path} gibt es nicht; nichts geändert. Das erste Passwort vergibt die App.")
        return TASK_FAILURE
    problem = _owner_problem(path)
    if problem is not None:
        _say(problem)
        return CONFIG_FAILURE
    try:
        password = ask(ASK_PASSWORD)
        problem = _password_problem(password)
        if problem is None and ask(ASK_AGAIN) != password:
            problem = "Die beiden Eingaben sind verschieden; nichts geändert."
    except (EOFError, KeyboardInterrupt):
        problem = "Abgebrochen; nichts geändert."
    if problem is not None:
        _say(problem)
        return TASK_FAILURE
    try:
        con = db.connect(path)
        try:
            auth.set_password(con, password)
        finally:
            con.close()
    except sqlite3.Error as exc:
        message = f"Das Passwort ließ sich nicht speichern ({exc}); nichts geändert."
        code = getattr(exc, "sqlite_errorcode", None)
        if isinstance(code, int) and code & 0xFF in (sqlite3.SQLITE_READONLY, sqlite3.SQLITE_CANTOPEN):
            # Die Datei gehört stowly, aber nicht -wal, -shm oder der Ordner (nur die Datei per chown).
            message += f" {_chown_advice(path)}"
        _say(message)
        return TASK_FAILURE
    print(PASSWORD_SET)
    return 0


def _say(line: str) -> None:
    """Eine Zeile sofort auf die Standardfehlerausgabe: Sie steht so im Log des Containers, auch wenn der
    Prozess gleich danach endet und niemand die Ausgabe ungepuffert geschaltet hat."""
    print(line, file=sys.stderr, flush=True)


def _present(path: Path) -> bool:
    """Eine lesbare Datei mit Inhalt."""
    try:
        return path.is_file() and os.access(path, os.R_OK) and path.stat().st_size > 0
    except OSError:
        return False


def incomplete(settings: Settings) -> str | None:
    """Was der Installation fehlt: die gebaute Web-App oder das Paket für den Raspberry Pi. ``None``, wenn
    beides da ist.

    Im Image liegt beides an festen Stellen; fehlt etwas, ist das Image falsch gebaut, und Stowly startet
    nicht. Im Quell-Checkout zählen ``index.html`` der gebauten Web-App und die Ordner ``pi/`` und ``print/``,
    aus denen der Server das Paket selbst baut.
    """
    missing = []
    index = settings.web_dir / "index.html"
    if not _present(index):
        missing.append(f"die Web-App ({index})")
    if settings.pi_bundle is not None:
        if not _present(settings.pi_bundle):
            missing.append(f"das Paket für den Raspberry Pi ({settings.pi_bundle})")
    elif not pi_bundle.in_source_checkout():
        missing.append("das Paket für den Raspberry Pi (die Ordner pi/ und print/ des Repositorys)")
    if not missing:
        return None
    verb = "fehlt" if len(missing) == 1 else "fehlen"
    return f"Die Installation ist unvollständig: Es {verb} {' und '.join(missing)}."


def _arguments() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stowly",
        description=(
            "Stowly-Server. Im Image läuft er ohne Argumente; sie verlegen den Ort für Entwicklung und "
            "Tests oder erledigen eine Aufgabe und enden."
        ),
    )
    parser.add_argument(
        "--dev",
        action="store_true",
        help=(
            f"Entwicklungsmodus: API-Dokumentation unter /api/docs; ohne Passwort legt der Start '{DEV_PASSWORD}' "
            "an"
        ),
    )
    parser.add_argument(
        "--host",
        metavar="ADRESSE",
        help=(
            f"Adresse, an die der Server bindet (Vorgabe: im Image {INSTALLED.host}, im Quell-Checkout "
            "127.0.0.1)"
        ),
    )
    parser.add_argument("--port", type=int, metavar="N", help=f"Port für HTTP (Vorgabe: {INSTALLED.port})")
    parser.add_argument(
        "--https-port",
        type=int,
        metavar="N",
        help=f"Port für HTTPS (Vorgabe: im Image {INSTALLED.https_port}, im Quell-Checkout kein HTTPS)",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        metavar="ORDNER",
        help=(
            f"Datenordner (Vorgabe: im Image {INSTALLED.data_dir.as_posix()}, im Quell-Checkout data/ im "
            "Repository)"
        ),
    )
    parser.add_argument(
        "--web-dir",
        type=Path,
        metavar="ORDNER",
        help=(
            f"Ordner der gebauten Web-App (Vorgabe: im Image {INSTALLED.web_dir.as_posix()}, im "
            "Quell-Checkout web/dist)"
        ),
    )
    parser.add_argument(
        "--off-url",
        metavar="URL",
        help="Nur mit --dev: ein Ersatz für Open Food Facts auf diesem Rechner, http://127.0.0.1:<port>",
    )
    parser.add_argument(
        "--anthropic-url",
        metavar="URL",
        help="Nur mit --dev: ein Ersatz für die Anthropic-API auf diesem Rechner, http://127.0.0.1:<port>",
    )
    parser.add_argument(
        "--recall-url",
        metavar="URL",
        help=(
            "Nur mit --dev: ein Ersatz für das Portal der Rückrufe auf diesem Rechner, "
            "http://127.0.0.1:<port>; ohne ihn prüft Stowly dort keine Rückrufe"
        ),
    )
    task = parser.add_mutually_exclusive_group()
    task.add_argument(
        "--new-dataset",
        action="store_true",
        help=(
            "Gibt dem Datenbestand eine neue Kennung und endet, ohne den Server zu starten. "
            "Nötig, nachdem eine Kopie der Datenbank zurückgespielt wurde, die nicht aus der "
            "Sicherung der App stammt: Erst dann holen alle Geräte den Bestand vollständig neu."
        ),
    )
    task.add_argument(
        "--check",
        action="store_true",
        help=(
            "Prüft nur, ob die Installation vollständig ist (die gebaute Web-App und das Paket für den "
            "Raspberry Pi), und endet mit Exit-Code 0, sonst 3. Startet nichts und braucht keinen "
            "Datenordner."
        ),
    )
    task.add_argument(
        "--set-password",
        action="store_true",
        help=(
            "Setzt ein neues Haushalts-Passwort, etwa ein vergessenes, und endet: fragt es zweimal ab, ohne "
            "es anzuzeigen, und speichert nur den Hash. Im Container als Benutzer stowly aufrufen. Ein "
            "laufender Server braucht keinen Neustart; angemeldete Geräte bleiben angemeldet."
        ),
    )
    parser.add_argument("--version", action="version", version=f"stowly {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _arguments().parse_args(argv)
    if args.check:
        # Die Prüfung fragt nur den Ort: keine Umgebung, kein Datenordner.
        problem = incomplete(Settings.from_env({}, web_dir=args.web_dir))
        if problem is not None:
            _say(problem)
            return STARTUP_FAILURE
        return 0

    # Erst alles ansehen, dann melden: Wer vor den Einstellungen seines Containers sitzt, bekommt jeden Fund
    # auf einmal, zuerst die Hinweise und zuletzt, woran der Start scheitert.
    found = config.leftovers()
    errors = list(found.errors)
    settings: Settings | None = None
    try:
        settings = Settings.from_env(
            dev=args.dev,
            host=args.host,
            port=args.port,
            https_port=args.https_port,
            data_dir=args.data_dir,
            web_dir=args.web_dir,
            off_url=args.off_url,
            anthropic_base_url=args.anthropic_url,
            recall_url=args.recall_url,
        )
    except ValueError as exc:
        errors.append(f"{config.CONFIG_ERROR}{exc}")
    # Die Aufgaben sprechen mit jemandem im Terminal: Hinweise für das Log des Containers lassen sie weg.
    if not (args.new_dataset or args.set_password):
        for line in found.notes:
            _say(line)
    for line in errors:
        _say(line)
    if settings is None or errors:
        return CONFIG_FAILURE

    if args.new_dataset:
        return renew_dataset(settings)
    if args.set_password:
        return set_password(settings)

    source = config._in_source_checkout()
    if not source:
        problem = incomplete(settings)
        if problem is not None:
            _say(f"{problem} Stowly startet nicht.")
            return STARTUP_FAILURE

    configure_logging(settings.log_level)
    # Bevor irgendetwas schreibt: Lässt sich /data nicht beschreiben, gibt es statt eines Absturzes (und einer
    # Neustart-Schleife des Containers) eine Hilfeseite, bis der Ordner beschreibbar ist.
    problem = rescue.data_dir_problem(settings.data_dir)
    if problem is not None:
        return rescue.run(settings, problem)
    if source and not _present(settings.web_dir / "index.html"):
        _say("Hinweis: Die Web-App ist nicht gebaut; es antwortet nur die Schnittstelle unter /api.")

    while True:
        # Bevor irgendetwas die Datenbank öffnet: eine bereitgelegte Sicherung einspielen (wirft nie).
        restore.resume(settings)
        app = create_app(settings)
        listeners = Listeners(app, settings)
        try:
            code = asyncio.run(listeners.serve(), loop_factory=listeners.http.config.get_loop_factory())
        except KeyboardInterrupt:
            return 0 if listeners.http.started else STARTUP_FAILURE
        if not listeners.restart_requested:
            return code
        if not RESTART_IN_PROCESS:
            return replace_process()
        log.info("Stowly startet im selben Prozess neu.")


def replace_process() -> int:
    """Ersetzt den Prozess durch einen frischen mit denselben Argumenten (``os.execv``). Die PID bleibt, der
    Container läuft weiter, und Docker braucht keine Neustart-Regel. Kehrt nur zurück, wenn das scheitert:
    mit Exit-Code 3, dann startet Docker den Container neu und der Tausch geschieht dort."""
    argv = [sys.executable, *sys.orig_argv[1:]]
    log.info("Stowly startet neu.")
    for name in ("stowly", "stowly_print"):
        for handler in logging.getLogger(name).handlers:
            with contextlib.suppress(Exception):
                handler.flush()
    with contextlib.suppress(Exception):
        sys.stdout.flush()
        sys.stderr.flush()
    try:
        os.execv(sys.executable, argv)
    except OSError:
        log.exception("Stowly ließ sich nicht neu starten.")
    return STARTUP_FAILURE


if __name__ == "__main__":
    sys.exit(main())
