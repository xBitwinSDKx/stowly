"""Rückrufe: Meldungen von lebensmittelwarnung.de, die zu Packungen im Bestand passen (docs/integrationen.md,
Abschnitt 15).

Einmal am Tag lädt der Server die öffentliche Liste des Portals, immer dieselbe Adresse, für jeden Haushalt gleich
(``RecallJob``, eine Aufgabe des Zeitplans), und vergleicht sie bei sich mit dem Bestand (``RecallService``). Kein
Barcode, kein Name und kein MHD verlässt ihn. Was in einer Meldung steht, liest ``recallfeed.py``; ob sie zu einer
Packung passt, sagt ``recallmatch.py``.

* **Gespeichert** ist die Liste, wie sie kam: ``/data/recalls/feed.xml``, bei jedem Erfolg ganz ersetzt, in keiner
  Sicherung. Der letzte Abruf und was schon gemeldet wurde, stehen in ``job_runs`` (Aufgabe ``recalls``),
  Ausgeblendetes in ``server_config`` (``dismiss``).
* **Berechnet** ist alles andere, wie „abgelaufen“: Am Produkt und an der Packung steht nichts. Neu gerechnet wird
  nur, wenn sich Liste, Bestand oder Ausgeblendetes ändert, denn gefragt wird bei jedem Abgleich jedes Geräts.
* **Im Log** stehen nur Zahlen, nie ein Produkt oder eine Meldung.

Ist der Schalter aus (``features.RECALLS``), ruht die Aufgabe, die Liste wird gelöscht, und der Stand ist leer. Ohne
``Settings.recall_url`` prüft der Server gar nicht, und es gibt keinen Stand.
"""

import asyncio
import logging
import sqlite3
import threading
import traceback
import zlib
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any

import httpx2

from stowly import (
    db,
    features,
    localtime,
    push,
    recallfeed,
    recallmatch,
    safefile,
    scheduler,
    serverconfig,
    stocklist,
    summary,
    texts,
)
from stowly.config import Settings
from stowly.contract.api import PUSH_PATHS, PushTestStatus
from stowly.contract.limits import LIMITS
from stowly.contract.recalls import RecallBasis, RecallHit, RecallLevel, RecallProblem, RecallState
from stowly.contract.timeutil import format_timestamp, is_timestamp, parse_timestamp
from stowly.off import USER_AGENT

log = logging.getLogger("stowly.recalls")

JOB = "recalls"
# Der RSS-Feed des Portals mit allen Meldungen zu Lebensmitteln. Einzelseiten ruft der Server nie ab: Schon welche,
# verriete den Bestand.
FEED_PATH = (
    "/___LMW-Redaktion/RSSNewsfeed/Functions/RssFeeds/rssnewsfeed_Alle_DE.xml?nn=314268&type=lebensmittel"
)
ACCEPT = "application/rss+xml, application/xml, text/xml"
FILE = "feed.xml"
TIMEOUT_S = 20.0
MAX_BYTES = 5 * 1024 * 1024

# Nachts und spät am Abend kommt keine Nachricht, also auch kein Abruf.
OPENS, CLOSES = time(8, 0), time(21, 0)
# Der tägliche Abruf: ab 17 Uhr, und über so viele Minuten verteilt, damit nicht alle Haushalte zugleich anfragen.
EVENING_HOUR = 17
SPREAD_MIN = 120
RETRY_AFTER = timedelta(hours=2)
OVERDUE_AFTER = timedelta(hours=36)
PROBLEM_AFTER = timedelta(hours=48)

# So viele Meldungen merkt sich Stowly als ausgeblendet.
DISMISSED_MAX = 200

# ``last_error`` in ``job_runs``; was dahintersteckt, steht im Log.
UNREACHABLE = "Das Portal der Lebensmittelwarnungen ist nicht erreichbar."
UNUSABLE = "Die Liste der Lebensmittelwarnungen sieht anders aus als erwartet."

# Die Nachricht über neue Hinweise (15.6).
PUSH_TTL_S = 86400
PUSH_TOPIC = "stowly-recall"
PUSH_URGENCY = "normal"
PUSH_NAME_MAX = 40
PUSH_NAMES = 2


def log_failure(what: str, exc: Exception) -> None:
    """Ein unerwarteter Fehler mit Art und Stelle, ohne seine Meldung: Sie könnte den Bestand zitieren."""
    where = "".join(traceback.format_tb(exc.__traceback__)).rstrip()
    log.error("Rückrufe: %s (%s):\n%s", what, type(exc).__name__, where)


# --- Ausgeblendetes ----------------------------------------------------------------------------


def _dismissed(con: sqlite3.Connection) -> dict[str, list[str]]:
    """Je Meldung (``key``) die ausgeblendeten Packungen; die am längsten nicht geänderte Meldung zuerst."""
    value = serverconfig.get(con, serverconfig.RECALLS_DISMISSED)
    if not isinstance(value, dict):
        return {}
    return {
        key: [each for each in packages if isinstance(each, str)]
        for key, packages in value.items()
        if isinstance(packages, list)
    }


def _save_dismissed(
    con: sqlite3.Connection, value: Mapping[str, list[str]], *, now: str, by: str | None
) -> None:
    kept = [(key, packages) for key, packages in value.items() if packages]
    serverconfig.put(con, serverconfig.RECALLS_DISMISSED, dict(kept[-DISMISSED_MAX:]), now=now, by=by)


def _in_stock(con: sqlite3.Connection) -> set[str]:
    return {row["id"] for row in con.execute("SELECT id FROM packages WHERE removed_at IS NULL")}


def dismiss(
    con: sqlite3.Connection, key: str, package_ids: Collection[str], dismissed: bool, *, now: str, by: str
) -> list[str]:
    """Der Befehl ``recall.dismiss``: blendet eine Meldung für Packungen aus oder wieder ein, in der Transaktion des
    Aufrufers. Liefert die Packungen, bei denen sich etwas geändert hat; was nicht im Bestand ist, zählt nicht."""
    value = _dismissed(con)
    hidden = value.pop(key, [])
    if dismissed:
        stock = _in_stock(con)
        changed = [each for each in dict.fromkeys(package_ids) if each in stock and each not in hidden]
        hidden = [*hidden, *changed]
    else:
        changed = [each for each in hidden if each in package_ids]
        hidden = [each for each in hidden if each not in package_ids]
    if changed:
        _save_dismissed(con, {**value, key: hidden}, now=now, by=by)
    return changed


def _prune_dismissed(con: sqlite3.Connection, keys: Collection[str], *, now: str) -> None:
    """Nach einem Abruf: Meldungen, die es nicht mehr gibt, und Packungen, die fort sind, fallen heraus."""
    value = _dismissed(con)
    stock = _in_stock(con) if value else set()
    kept = {
        key: [each for each in packages if each in stock] for key, packages in value.items() if key in keys
    }
    if kept != value:
        _save_dismissed(con, kept, now=now, by=None)


# --- Der Stand ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Group:
    """Eine Meldung mit den Packungen, zu denen sie in derselben Stufe und aus demselben Grund passt; die Packungen
    nach MHD (ohne MHD zuletzt), dann nach Kennung."""

    report: recallfeed.Report
    level: RecallLevel
    basis: RecallBasis
    packages: tuple[recallmatch.Package, ...]
    hidden: frozenset[str]  # ausgeblendet für diese Packungen

    @property
    def open(self) -> list[recallmatch.Package]:
        return [package for package in self.packages if package.id not in self.hidden]


@dataclass(frozen=True)
class _Comparison:
    """Was der Vergleich ergab. Gilt, solange ``inputs`` gleich bleibt."""

    inputs: tuple[Any, ...]
    readable: bool = False  # Die gespeicherte Liste ist da und lesbar.
    keys: frozenset[str] = frozenset()  # alle Meldungen der Liste
    compared: int = 0
    groups: tuple[_Group, ...] = ()
    hits: tuple[RecallHit, ...] = ()
    open_packages: frozenset[str] = frozenset()


class RecallService:
    """Der Stand der Rückrufe für alle, die ihn brauchen: der Abgleich, Home Assistant, die Lese-Schnittstelle, „Was
    koche ich?“ und die Aufgabe des Zeitplans. Liest Datei und Datenbank, gehört also in einen Thread."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._file = settings.recalls_dir / FILE
        # Wer rechnet, hält die Sperre dabei: Alle anderen brauchen dasselbe Ergebnis und warten darauf, statt es
        # noch einmal zu rechnen. Hat sich nichts geändert, ist sie sofort wieder frei.
        self._lock = threading.Lock()
        self._mark: tuple[int, int, int] | None = None
        self._index: recallmatch.Index | None = None
        self._last: _Comparison | None = None

    # ------------------------------------------------------------------ Die gespeicherte Liste

    def _file_mark(self) -> tuple[int, int, int] | None:
        """Ändert sich mit jeder neuen Datei; ``None``: Es gibt keine."""
        try:
            stat = self._file.stat()
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size, stat.st_ino

    @property
    def stored(self) -> bool:
        """Liegt eine Liste da, lesbar oder nicht?"""
        return self._file_mark() is not None

    def _read(self) -> recallmatch.Index | None:
        """Die gespeicherte Liste; ``None``, wenn sie fehlt oder unlesbar ist. Nur mit ``_lock``."""
        mark = self._file_mark()
        if mark != self._mark:
            self._index = None
            if mark is not None:
                try:
                    self._index = recallmatch.Index(recallfeed.read(self._file.read_bytes()))
                except Exception as exc:
                    log.warning("Rückrufe: Die gespeicherte Liste ist unlesbar (%s).", type(exc).__name__)
            self._mark = mark
        return self._index

    def readable(self) -> bool:
        with self._lock:
            return self._read() is not None

    def store(self, data: bytes) -> None:
        safefile.ensure_directory(self._file.parent, 0o700, label="Rückrufe")
        safefile.write_atomic(self._file.parent, self._file.name, data, 0o600)

    def forget(self) -> None:
        self._file.unlink(missing_ok=True)

    # ------------------------------------------------------------------ Der Vergleich

    def _inputs(self, con: sqlite3.Connection) -> tuple[Any, ...]:
        """Woran sich zeigt, ob sich etwas geändert hat, ohne es zu lesen. ``rev`` steigt mit jeder Änderung an
        Packungen, Produkten und deren Barcodes; nach dem Zurückspielen einer Sicherung ist ``dataset_id`` neu."""
        row = con.execute(
            "SELECT (SELECT value FROM meta WHERE key = 'dataset_id'), "
            "(SELECT value FROM server_config WHERE key = ?), "
            "(SELECT MAX(rev) FROM packages), (SELECT MAX(rev) FROM products)",
            (serverconfig.RECALLS_DISMISSED,),
        ).fetchone()
        return self._file_mark(), *row

    def comparison(self, con: sqlite3.Connection) -> _Comparison:
        with self._lock:
            # Vor den Daten gelesen: Ändert sich dazwischen etwas, ist das Ergebnis neuer, als es von sich sagt, und
            # der nächste Aufruf rechnet neu.
            inputs = self._inputs(con)
            if self._last is None or self._last.inputs != inputs:
                self._last = self._compare(con, inputs)
            return self._last

    def _compare(self, con: sqlite3.Connection, inputs: tuple[Any, ...]) -> _Comparison:
        index = self._read()
        if index is None:
            return _Comparison(inputs)
        barcodes: dict[str, list[str]] = defaultdict(list)
        for row in con.execute("SELECT product_id, barcode FROM product_barcodes"):
            barcodes[row["product_id"]].append(row["barcode"])
        products: dict[str, recallmatch.Product] = {}
        packages: list[recallmatch.Package] = []
        for row in con.execute(
            "SELECT k.id, k.product_id, k.best_before, p.name, p.brand FROM packages k "
            "JOIN products p ON p.id = k.product_id WHERE k.removed_at IS NULL"
        ):
            product_id = row["product_id"]
            packages.append(recallmatch.Package(row["id"], product_id, row["best_before"]))
            if product_id not in products:
                products[product_id] = recallmatch.Product(
                    product_id, row["name"], row["brand"], tuple(barcodes[product_id])
                )
        groups = _grouped(index.compare(products, packages), _dismissed(con))
        return _Comparison(
            inputs,
            readable=True,
            keys=frozenset(report.key for report in index.reports),
            compared=sum(1 for report in index.reports if report.dates or report.barcodes),
            groups=tuple(groups),
            hits=tuple(self._hit(group) for group in groups[: LIMITS["recall_hits"]]),
            open_packages=frozenset(package.id for group in groups for package in group.open),
        )

    def _hit(self, group: _Group) -> RecallHit:
        report = group.report
        # Über der Grenze zuerst die offenen: Sonst ließen sich die übrigen nie ausblenden.
        first = sorted(group.packages, key=lambda package: package.id in group.hidden)
        named = {package.id for package in first[: LIMITS["recall_packages"]]}
        package_ids = [package.id for package in group.packages if package.id in named]
        return RecallHit(
            key=report.key,
            level=group.level,
            basis=group.basis,
            title=texts.clean(report.title, LIMITS["recall_title"]),
            url=report.url,
            date=localtime.today(report.published, self.settings.tz).isoformat(),
            reason=_quoted(report.reason),
            manufacturer=_quoted(report.manufacturer),
            best_before=_quoted(report.best_before),
            lots=_quoted(report.lots),
            package_ids=package_ids,
            dismissed_ids=[each for each in package_ids if each in group.hidden],
        )

    # ------------------------------------------------------------------ Für die anderen Teile

    def state(self, con: sqlite3.Connection, now: datetime) -> dict[str, Any] | None:
        """``SyncResponse.recalls``, geprüft gegen das Modell; ``None``: Dieser Server prüft keine Rückrufe."""
        if self.settings.recall_url is None:
            return None
        if not features.recalls_enabled(con):
            empty = RecallState(checked_at=None, problem=None, reports=0, compared=0, hits=[], more=0)
            return empty.model_dump(mode="json")
        found = self.comparison(con)
        run = scheduler.load_run(con, JOB)
        checked = _moment(run.last_at) if found.readable else None
        if checked is None:
            # Auch während des ersten Abrufs: Die Liste liegt schon da, vermerkt ist er noch nicht.
            found = _Comparison(found.inputs)
        problem = None
        if run.last_error is not None and (checked is None or abs(now - checked) >= PROBLEM_AFTER):
            problem = RecallProblem.UNREACHABLE if run.last_error == UNREACHABLE else RecallProblem.FORMAT
        return RecallState(
            checked_at=None if checked is None else format_timestamp(checked),
            problem=problem,
            reports=len(found.keys),
            compared=found.compared,
            hits=list(found.hits),
            more=len(found.groups) - len(found.hits),
        ).model_dump(mode="json")

    def open_packages(self, con: sqlite3.Connection) -> frozenset[str]:
        """Die Packungen im Bestand mit offenem Hinweis. Ein Fehler steht im Log und ergibt keine: Wer nur nebenbei
        danach fragt, soll daran nicht scheitern."""
        try:
            if self.settings.recall_url is None or not features.recalls_enabled(con):
                return frozenset()
            return self.comparison(con).open_packages
        except Exception as exc:
            log_failure("Welche Packungen einen Hinweis haben, ließ sich nicht feststellen", exc)
            return frozenset()


def _moment(stamp: str | None) -> datetime | None:
    return parse_timestamp(stamp) if stamp is not None and is_timestamp(stamp) else None


def _quoted(text: str) -> str | None:
    """Was eine Meldung in einem Feld sagt, in einer Zeile und gekürzt; ``None``, wenn sie es nicht nennt. Ihre
    Zeilen trennt ein „;“, wo nicht schon ein Satzzeichen steht."""
    *lines, last = text.split("\n")
    parts = [line if line.endswith((":", ";", ",")) else f"{line};" for line in lines]
    return texts.clean(" ".join([*parts, last]), LIMITS["recall_text"]) or None


def _grouped(matches: Iterable[recallmatch.Match], dismissed: Mapping[str, Sequence[str]]) -> list[_Group]:
    """Die Hinweise in der Reihenfolge der App: offene vor ganz ausgeblendeten, erst „Rückruf“, dann „Rückruf
    prüfen“, darin die neueste Meldung zuerst."""
    reports: dict[str, recallfeed.Report] = {}
    found: dict[tuple[str, RecallLevel, RecallBasis], list[recallmatch.Package]] = defaultdict(list)
    for match in matches:
        reports[match.report.key] = match.report
        found[match.report.key, match.level, match.basis].append(match.package)
    groups = []
    for (key, level, basis), packages in found.items():
        packages.sort(key=lambda each: (each.best_before is None, each.best_before or "", each.id))
        hidden = frozenset(dismissed.get(key, ())) & {package.id for package in packages}
        groups.append(_Group(reports[key], level, basis, tuple(packages), hidden))
    groups.sort(
        key=lambda group: (
            not group.open,
            group.level is RecallLevel.CHECK,
            -group.report.published.timestamp(),
            group.report.key,
            group.basis,
        )
    )
    return groups


# --- Die Aufgabe -------------------------------------------------------------------------------


class _Failed(Exception):
    """Ein gescheiterter Abruf: ``message`` für ``job_runs``, ``detail`` für das Log."""

    def __init__(self, message: str, detail: str) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


@dataclass(frozen=True)
class News:
    """Ein Produkt, zu dem erstmals eine Meldung passt."""

    level: RecallLevel
    basis: RecallBasis
    name: str
    best_before: str | None  # das nächste seiner betroffenen Packungen


def message(news: Sequence[News]) -> tuple[str, str]:
    """Titel und Text der Nachricht; ``news`` beginnt mit dem dringendsten."""
    first = news[0]
    title = "Rückruf" if first.level is RecallLevel.RECALL else "Rückruf prüfen"
    names = [texts.shorten(item.name, PUSH_NAME_MAX) for item in news]
    if len(news) > 1:
        rest = len(news) - PUSH_NAMES
        if rest > 0:
            names = [*names[:PUSH_NAMES], "1 weiteres" if rest == 1 else f"{rest} weitere"]
        listed = texts.joined(names)
        return title, f"{len(news)} Produkte passen zu Meldungen auf lebensmittelwarnung.de: {listed}."
    product = f"„{names[0]}“"
    if first.best_before is not None:
        product = f"{product} (MHD {stocklist.date_text(first.best_before)})"
    if first.level is RecallLevel.RECALL:
        return title, f"{product} steht mit Barcode und MHD in einer Meldung auf lebensmittelwarnung.de."
    if first.basis is RecallBasis.BARCODE:
        return title, f"{product} steht mit Barcode in einer Meldung auf lebensmittelwarnung.de."
    return title, f"{product} passt zu einer Meldung auf lebensmittelwarnung.de."


class RecallJob:
    """Die Aufgabe ``recalls`` des Zeitplans: lädt die Liste, legt sie ab und meldet neue Hinweise per Push. Sie
    spricht ins Netz und läuft deshalb als Koroutine; Datei und Datenbank gehen in einen eigenen Thread."""

    name = JOB

    def __init__(
        self,
        service: RecallService,
        sender: push.PushService,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = service.settings
        self._service = service
        self._sender = sender
        self._transport = transport

    # ------------------------------------------------------------------ Wann

    def due(self, run: scheduler.JobRun, now: datetime) -> bool:
        con = db.connect(self.settings.database_path)
        try:
            if not features.recalls_enabled(con):
                return self._service.stored
            if con.execute("SELECT 1 FROM packages WHERE removed_at IS NULL LIMIT 1").fetchone() is None:
                return False
            dataset_id = db.get_meta(con, "dataset_id") or ""
        finally:
            con.close()
        # Mit --dev kommt die Liste vom Ersatz der Tests, und die laufen zu jeder Uhrzeit.
        clock = localtime.local(now, self.settings.tz).time()
        if not (self.settings.dev or OPENS <= clock < CLOSES):
            return False
        failed = _moment(run.last_error_at)
        if failed is not None and timedelta(0) <= now - failed < RETRY_AFTER:
            return False
        checked = _moment(run.last_at)
        # Auch weit in der Zukunft: Dann ging die Uhr des Servers beim letzten Abruf vor.
        if checked is None or abs(now - checked) >= OVERDUE_AFTER or not self._service.readable():
            return True
        hours, minutes = divmod(zlib.crc32(dataset_id.encode()) % SPREAD_MIN, 60)
        return scheduler.daily_due(run, now, self.settings.tz, f"{EVENING_HOUR + hours:02d}:{minutes:02d}")

    # ------------------------------------------------------------------ Ein Lauf

    async def run(self, now: datetime) -> None:
        if not await asyncio.to_thread(self._wanted):
            return
        try:
            data = await self._fetch()
            if not await asyncio.to_thread(self._wanted):  # ausgeschaltet, während der Abruf lief
                return
            news = await asyncio.to_thread(self._accept, data, now)
        except _Failed as exc:
            log.warning("Rückrufe: %s (%s)", exc.message, exc.detail)
            await asyncio.to_thread(self._reject, exc.message, now)
            return
        if news:
            await self._announce(news)

    def _wanted(self) -> bool:
        """Ist der Schalter an? Sonst löscht der Lauf nur die Liste. ``job_runs`` bleibt: Was schon gemeldet ist,
        käme nach dem Einschalten sonst noch einmal als Nachricht."""
        con = db.connect(self.settings.database_path)
        try:
            wanted = features.recalls_enabled(con)
        finally:
            con.close()
        if not wanted:
            self._service.forget()
            log.info("Rückrufe: ausgeschaltet; die gespeicherte Liste ist gelöscht.")
        return wanted

    async def _fetch(self) -> bytes:
        """Der eine Abruf, jedes Mal mit einem frischen Client: So trägt er nichts vom vorigen, etwa ein Cookie."""
        try:
            async with (
                asyncio.timeout(TIMEOUT_S),
                httpx2.AsyncClient(
                    transport=self._transport,
                    headers={"User-Agent": USER_AGENT, "Accept": ACCEPT},
                    timeout=TIMEOUT_S,
                    follow_redirects=False,
                ) as client,
                client.stream("GET", f"{self.settings.recall_url}{FEED_PATH}") as response,
            ):
                if response.status_code != 200:
                    raise _Failed(UNREACHABLE, f"Status {response.status_code}")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_BYTES:
                        raise _Failed(UNUSABLE, f"mehr als {MAX_BYTES} Byte")
                return bytes(data)
        except httpx2.DecodingError as exc:
            raise _Failed(UNUSABLE, type(exc).__name__) from None
        except (TimeoutError, httpx2.HTTPError) as exc:
            raise _Failed(UNREACHABLE, type(exc).__name__) from None

    def _reject(self, error: str, now: datetime) -> None:
        con = db.connect(self.settings.database_path)
        try:
            scheduler.record_failure(con, JOB, at=format_timestamp(now), error=error)
        finally:
            con.close()

    def _accept(self, data: bytes, now: datetime) -> list[News]:
        """Prüft die geladene Liste, ersetzt damit die gespeicherte und liefert, was neu zu melden ist."""
        try:
            reports = recallfeed.read(data)
            # Lässt sie sich nicht aufbereiten, bleibt die gespeicherte Liste. Danach wäre es zu spät: Jeder Abgleich
            # und jeder Neustart scheiterte wieder an ihr.
            recallmatch.Index(reports)
        except recallfeed.Rejected as exc:
            raise _Failed(UNUSABLE, str(exc)) from None
        except Exception as exc:
            raise _Failed(UNUSABLE, type(exc).__name__) from None
        keys = {report.key for report in reports}
        self._service.store(data)
        news: list[News] = []
        con = db.connect(self.settings.database_path)
        try:
            state = scheduler.load_run(con, JOB).state
            try:
                found = self._service.comparison(con)
                known, news = _news(con, found, state.get("notified"))
                state = {**state, "notified": known}
                log.info(
                    "Rückrufe: Liste geladen. Meldungen: %d, vergleichbar: %d, Hinweise: %d, neue Treffer: %d.",
                    len(keys),
                    found.compared,
                    len(found.groups),
                    len(news),
                )
            except Exception as exc:
                # Die Liste gilt trotzdem. Was neu ist, meldet dann der nächste Lauf.
                log_failure("Neue Hinweise ließen sich nicht feststellen", exc)
            # Vor dem Senden vermerkt, auch ohne ein Abo: lieber einmal zu wenig als zweimal.
            with db.transaction(con):
                _prune_dismissed(con, keys, now=format_timestamp(now))
                scheduler.save_success(
                    con,
                    JOB,
                    day=localtime.today(now, self.settings.tz).isoformat(),
                    at=format_timestamp(now),
                    state=state,
                )
        finally:
            con.close()
        return news

    # ------------------------------------------------------------------ Push

    async def _announce(self, news: Sequence[News]) -> None:
        subscriptions = await asyncio.to_thread(self._subscriptions)
        title, text = message(news)
        deliveries = await asyncio.gather(*(self._send(item, title, text) for item in subscriptions))
        reached = sum(1 for item in deliveries if item is not None and item.status is PushTestStatus.SENT)
        log.info("Rückrufe: Nachricht angenommen bei %d von %d Abos.", reached, len(subscriptions))

    def _subscriptions(self) -> list[push.Subscription]:
        con = db.connect(self.settings.database_path)
        try:
            return push.subscriptions(con)
        finally:
            con.close()

    async def _send(self, subscription: push.Subscription, title: str, text: str) -> push.Delivery | None:
        payload = push.notification(
            title, text, origin=subscription.origin, path=PUSH_PATHS["recalls"], tag=PUSH_TOPIC
        )
        try:
            return await self._sender.deliver(
                subscription, payload, ttl=PUSH_TTL_S, topic=PUSH_TOPIC, urgency=PUSH_URGENCY
            )
        except push.NoContact:
            return None
        except Exception as exc:
            # Etwa ein unbrauchbarer Schlüssel an einem Abo: Die anderen bekommen ihre Nachricht trotzdem.
            log_failure(f"Nachricht an {subscription.host} ließ sich nicht schicken", exc)
            return None


def _news(
    con: sqlite3.Connection, found: _Comparison, notified: Any
) -> tuple[dict[str, list[str]], list[News]]:
    """Je Meldung die Produkte, von denen der Haushalt jetzt weiß, und die neuen darunter, das dringendste zuerst.
    ``notified`` ist der Stand des vorigen Laufs. Ausgeblendetes gilt als bekannt."""
    before = notified if isinstance(notified, dict) else {}
    known = {key: set(ids) for key, ids in before.items() if key in found.keys and isinstance(ids, list)}
    # Ein zusammengeführtes Produkt heißt jetzt wie sein Ziel; gemeldet ist es schon.
    merged = dict(
        con.execute("SELECT id, merged_into FROM products WHERE merged_into IS NOT NULL").fetchall()
    )
    for ids in known.values():
        for product_id in list(ids):
            while (product_id := merged.get(product_id)) is not None and product_id not in ids:
                ids.add(product_id)
    fresh: dict[str, tuple[RecallLevel, RecallBasis, str | None]] = {}
    # Passen mehrere Meldungen zu einem Produkt, zählt für den Text die stärkste.
    for group in sorted(found.groups, key=lambda each: (each.level is RecallLevel.CHECK, each.basis)):
        seen = known.setdefault(group.report.key, set())
        for package in group.open:
            if package.product_id not in seen:
                fresh.setdefault(package.product_id, (group.level, group.basis, package.best_before))
        seen |= {package.product_id for package in group.packages}
    names: dict[str, str] = {}
    if fresh:
        first_barcodes = summary.first_barcodes(con)
        names = {
            row["id"]: texts.display_name(row["name"], first_barcodes.get(row["id"]))
            for row in con.execute("SELECT id, name FROM products")
        }
    news = [News(level, basis, names[product_id], day) for product_id, (level, basis, day) in fresh.items()]
    return {key: sorted(ids) for key, ids in known.items() if ids}, news
