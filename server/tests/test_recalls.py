"""Rückrufe: Abruf, Ablage, Takt, Stand, Ausblenden, Nachricht und Zahlen (stowly/recalls.py;
docs/integrationen.md, Abschnitt 15).

Der Zeitplan läuft mit eingereichter Uhr; das Portal (portal_fake.py) und die Push-Dienste bildet
``httpx2.MockTransport`` nach. Was der Server aus einer Meldung liest, prüft test_recall_feed.py, wozu sie passt,
test_recall_match.py.
"""

import asyncio
import contextlib
import dataclasses
import gzip
import json
import logging
import os
import stat
import threading
import uuid
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from anthropic_fake import FakeAnthropic
from fastapi.testclient import TestClient
from portal_fake import SITE, Portal, entry, feed, fillers, rss
from support import EAN_A, Device, ServerClock, events_of, statuses, store_ha, store_server_config
from test_cook_api import finished, set_key, started
from test_push import Browser, decrypt
from test_push_daily import APPLE, CONTACT, FCM, JobClock, Services, utc

from stowly import __version__, config, db, push, recallfeed, recallmatch, recalls, safefile, scheduler
from stowly.app import create_app
from stowly.config import Settings
from stowly.contract.limits import LIMITS
from stowly.contract.recalls import RecallBasis, RecallLevel
from stowly.contract.sync import SyncResponse
from stowly.contract.timeutil import format_timestamp
from stowly.recalls import JOB, News
from stowly.scheduler import JobRun

# 19:00 in Berlin: später als jeder Versatz des täglichen Abrufs.
EVENING = utc(2026, 11, 14, 18, 0)
DAY = "2027-11-12"  # das MHD, das ``entry`` ohne weitere Angaben nennt
EMPTY = {"checked_at": None, "problem": None, "reports": 0, "compared": 0, "hits": [], "more": 0}
FILLERS = recallfeed.MIN_REPORTS
SENSOR = "sensor-" + "k" * 40


@dataclasses.dataclass
class Bench:
    settings: Settings
    client: TestClient
    clock: ServerClock  # Serveruhr des Abgleichs
    job_clock: JobClock  # Uhr des Zeitplans und des Versands
    portal: Portal
    services: Services
    job: recalls.RecallJob
    device: Device
    browsers: dict[str, Browser]

    @property
    def service(self) -> recalls.RecallService:
        return self.client.app.state.recalls

    @property
    def file(self) -> Path:
        return self.settings.recalls_dir / recalls.FILE

    def at(self, moment: datetime) -> None:
        self.clock.value = self.job_clock.value = moment

    def tick(self) -> list[str]:
        """Ein Takt des Zeitplans; liefert die gestarteten Aufgaben."""
        jobs = scheduler.Scheduler(self.settings.database_path, [self.job], clock=self.job_clock)
        return asyncio.run(jobs.run_once())

    def fetch(self, *entries: str) -> None:
        """Am nächsten Abend lädt der Server eine Liste mit diesen Meldungen (und den belanglosen)."""
        self.portal.data = feed(*entries)
        self.at(self.clock.value + timedelta(days=1))
        assert self.tick() == [JOB]
        assert self.run_state().last_error is None

    def run_state(self) -> JobRun:
        con = db.connect(self.settings.database_path)
        try:
            return scheduler.load_run(con, JOB)
        finally:
            con.close()

    def sync(self, *commands: dict, device: Device | None = None) -> dict | None:
        """Ein Abgleich, bei dem jeder Befehl gilt; liefert ``recalls`` aus der Antwort."""
        answer = (device or self.device).sync(commands)
        assert statuses(answer) == [("applied", None)] * len(commands)
        return answer["recalls"]

    def hits(self, *commands: dict, device: Device | None = None) -> list[dict]:
        return self.sync(*commands, device=device)["hits"]

    def stock(self, name: str = "Haferflocken", *days: str | None, **product: Any) -> tuple[str, list[str]]:
        """Lagert ein Produkt von Musterhof mit je einer Packung je MHD ein (ohne Angabe eine mit ``DAY``);
        liefert Produkt und Packungen."""
        product_id, create = self.device.product(name, **{"brand": "Musterhof", **product})
        packages = [self.device.package(product_id, best_before=day) for day in days or (DAY,)]
        self.sync(create, *(command for _, command in packages))
        return product_id, [package_id for package_id, _ in packages]

    def dismiss(self, key: str, *package_ids: str, device: Device | None = None, **more: Any) -> dict:
        return (device or self.device).cmd("recall.dismiss", key=key, package_ids=list(package_ids), **more)

    def switch(self, on: bool) -> dict:
        return self.device.cmd("settings.update", changes={"recalls_enabled": on})

    def subscribe(self, endpoint: str = FCM, device: Device | None = None) -> None:
        browser = Browser()
        response = self.client.put(
            "/api/push/subscription",
            json=browser.subscription(endpoint),
            headers=(device or self.device).headers,
        )
        assert response.status_code == 204, response.text
        self.browsers[endpoint] = browser

    def messages(self) -> list[tuple[str, str]]:
        """Jede verschickte Nachricht als ``(Titel, Text)``, entschlüsselt wie im Browser."""
        found = []
        for request in self.services.requests:
            browser = self.browsers[str(request.url)]
            shown = json.loads(decrypt(request.content, browser.key, browser.auth))["notification"]
            found.append((shown["title"], shown["body"]))
        return found

    def numbers(self) -> tuple[int, int]:
        """``recalled`` für Home Assistant und an der Lese-Schnittstelle. Dort gilt es für den ganzen Bestand, auch
        wenn die Auswahl nichts davon trifft."""
        response = self.client.post(
            "/api/read-tokens", json={"name": "Homepage", "kind": "api"}, headers=self.device.headers
        )
        expiring = self.client.get(
            "/api/read/v1/expiring",
            params={"expired": "only"},
            headers={"Authorization": f"Bearer {response.json()['secret']}"},
        )
        summary = self.client.get("/api/ha/summary", headers={"Authorization": f"Bearer {SENSOR}"})
        assert (summary.status_code, expiring.status_code) == (200, 200)
        return summary.json()["recalled"], expiring.json()["recalled"]


@pytest.fixture
def portal() -> Portal:
    return Portal()


@pytest.fixture
def bench(settings, clock, portal):
    store_server_config(settings, push_contact=CONTACT)
    store_ha(settings, sensor=SENSOR)
    settings = dataclasses.replace(settings, recall_url=config.RECALL_URL)
    # Ohne „with": Der lifespan läuft nicht; den Zeitplan treibt der Test selbst.
    client = TestClient(create_app(settings))
    services, job_clock = Services(), JobClock()
    sender = push.PushService(settings, transport=httpx2.MockTransport(services.handle), clock=job_clock)
    job = recalls.RecallJob(client.app.state.recalls, sender, transport=httpx2.MockTransport(portal))
    clock.value = job_clock.value = EVENING
    device = Device(client, "Handy", clock=clock)
    device.sync()
    yield Bench(settings, client, clock, job_clock, portal, services, job, device, {})
    asyncio.run(sender.aclose())


@pytest.fixture
def computed(monkeypatch) -> list[Any]:
    """Wächst mit jedem Mal, das der Server wirklich vergleicht."""
    calls: list[Any] = []
    compare = recalls.RecallService._compare

    def counted(self, con, inputs):
        calls.append(inputs)
        return compare(self, con, inputs)

    monkeypatch.setattr(recalls.RecallService, "_compare", counted)
    return calls


# Eine Fehlermeldung könnte den Bestand zitieren.
QUOTE = "Haferflocken von Musterhof"


def broken_comparison(*_args: Any) -> None:
    raise RuntimeError(QUOTE)


# --- Abruf -----------------------------------------------------------------------------------------


def test_the_request_is_the_same_for_every_household(bench):
    """Immer dieselbe Adresse, und in den Kopfzeilen steht nichts über den Bestand."""
    bench.stock(barcodes=[EAN_A])
    assert bench.tick() == [JOB]
    (request,) = bench.portal.requests
    assert request.method == "GET"
    assert str(request.url) == (
        "https://www.lebensmittelwarnung.de/___LMW-Redaktion/RSSNewsfeed/Functions/RssFeeds/"
        "rssnewsfeed_Alle_DE.xml?nn=314268&type=lebensmittel"
    )
    assert request.content == b""
    assert set(request.headers) == {"host", "accept", "accept-encoding", "connection", "user-agent"}
    assert request.headers["user-agent"] == f"Stowly/{__version__}"
    assert request.headers["accept"] == "application/rss+xml, application/xml, text/xml"


def test_no_cookie_ever_goes_back(bench):
    cookie = {"Set-Cookie": "besuch=1; Path=/; Max-Age=999999"}
    bench.portal.answer = lambda _request: httpx2.Response(200, content=feed(), headers=cookie)
    bench.stock()
    bench.fetch()
    bench.fetch()
    assert ["cookie" in request.headers for request in bench.portal.requests] == [False, False]


def test_the_list_is_stored_as_it_came(bench):
    bench.stock()
    bench.fetch(entry())
    assert bench.file.read_bytes() == bench.portal.data
    if os.name == "posix":
        assert stat.S_IMODE(bench.file.stat().st_mode) == 0o600
        assert stat.S_IMODE(bench.file.parent.stat().st_mode) == 0o700
    run = bench.run_state()
    assert (run.last_date, run.last_at) == ("2026-11-15", "2026-11-15T18:00:00.000Z")
    # Der nächste Abruf ersetzt sie ganz: Was das Portal entfernt, ist auch hier fort.
    bench.fetch(entry("Beispielkost Müsli", number=2))
    assert bench.file.read_bytes() == bench.portal.data
    assert b"Haferflocken" not in bench.portal.data


def test_a_packed_answer_is_unpacked(bench):
    bench.portal.answer = lambda _request: httpx2.Response(
        200, content=gzip.compress(feed(entry())), headers={"Content-Encoding": "gzip"}
    )
    bench.stock()
    bench.fetch(entry())
    assert bench.file.read_bytes() == feed(entry())


async def stall() -> None:
    """Kommt von sich aus nicht wieder. Greift das Zeitlimit nicht, scheitert der Test, statt zu hängen."""
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(asyncio.Event().wait(), timeout=10)
    raise AssertionError("Das Zeitlimit greift nicht.")


class Body(httpx2.AsyncByteStream):
    """Ein Rumpf, der Teil für Teil kommt. ``sent`` zählt, wie viele Teile jemand abgeholt hat."""

    def __init__(self, part: bytes, count: int, *, stalls: bool = False) -> None:
        self.part, self.count, self.stalls = part, count, stalls
        self.sent = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for _ in range(self.count):
            self.sent += 1
            yield self.part
        if self.stalls:
            await stall()


MEGABYTE = b" " * (1024 * 1024)


def test_the_size_counts_unpacked_and_ends_the_fetch(bench):
    """Fünf Megabyte sind schnell gepackt auf ein paar Kilobyte; gezählt wird, was im Speicher landet."""
    bench.stock()
    plain = Body(MEGABYTE, 100)
    bench.portal.answer = lambda _request: httpx2.Response(200, stream=plain)
    assert bench.tick() == [JOB]
    assert bench.run_state().last_error == recalls.UNUSABLE
    assert plain.sent == 6  # beim sechsten war Schluss

    packed = Body(gzip.compress(MEGABYTE * 50), 1)
    bench.portal.answer = lambda _request: httpx2.Response(
        200, stream=packed, headers={"Content-Encoding": "gzip"}
    )
    bench.at(bench.clock.value + timedelta(days=1))
    assert bench.tick() == [JOB]
    assert bench.run_state().last_error == recalls.UNUSABLE
    assert not bench.file.exists()


def raises(error: type[Exception]):
    def answer(request: httpx2.Request) -> httpx2.Response:
        raise error("nachgebildet", request=request)

    return answer


def ok(data: bytes, **headers: str):
    return lambda _request: httpx2.Response(200, stream=Body(data, 1), headers=headers)


async def silence(_request: httpx2.Request) -> None:
    await stall()


def stalling(_request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(200, stream=Body(b"<rss>", 1, stalls=True))


@pytest.mark.parametrize("answer", [silence, stalling])
def test_the_time_limit_covers_the_whole_fetch(answer, bench, monkeypatch):
    """Auch ein Portal, das anfängt und dann stockt, hält den Lauf nicht auf."""
    assert recalls.TIMEOUT_S == 20
    monkeypatch.setattr(recalls, "TIMEOUT_S", 0.05)
    bench.portal.answer = answer
    bench.stock()
    assert bench.tick() == [JOB]
    assert bench.run_state().last_error == recalls.UNREACHABLE


FAILURES = {
    "503": (lambda _request: httpx2.Response(503, content=feed()), "unreachable"),
    "404": (lambda _request: httpx2.Response(404), "unreachable"),
    "204": (lambda _request: httpx2.Response(204), "unreachable"),
    "Weiterleitung": (
        lambda _request: httpx2.Response(302, headers={"Location": f"{SITE}/anders.xml"}),
        "unreachable",
    ),
    "keine Verbindung": (raises(httpx2.ConnectError), "unreachable"),
    "Abbruch": (raises(httpx2.RemoteProtocolError), "unreachable"),
    "kaputt gepackt": (ok(b"kein gzip", **{"Content-Encoding": "gzip"}), "format"),
    "HTML": (ok(b"<html><body>Wartung</body></html>"), "format"),
    "DOCTYPE": (ok(feed().replace(b"<rss", b"<!DOCTYPE rss><rss", 1)), "format"),
    "zu wenige": (ok(rss("".join(fillers(FILLERS - 1)))), "format"),
    "ohne MHD": (ok(feed(*(entry(kept="", number=number) for number in range(FILLERS + 1)))), "format"),
}


@pytest.mark.parametrize(("answer", "problem"), FAILURES.values(), ids=FAILURES)
def test_a_failure_keeps_the_list_and_its_hints(answer, problem, bench, caplog):
    bench.stock()
    bench.fetch(entry())
    stored, checked = bench.file.read_bytes(), bench.sync()
    assert len(checked["hits"]) == 1

    bench.portal.answer = answer
    bench.at(bench.clock.value + timedelta(days=1))
    assert bench.tick() == [JOB]
    assert len(bench.portal.requests) == 2  # keine Wiederholung, keine Weiterleitung
    assert bench.file.read_bytes() == stored
    # Einen Tag nach dem letzten Erfolg ist das noch keine Störung.
    assert bench.sync() == checked
    bench.at(bench.clock.value + timedelta(days=1))
    assert bench.sync() == {**checked, "problem": problem}
    assert "Musterhof" not in caplog.text


def test_a_list_that_cannot_be_stored_keeps_the_old_one(bench, monkeypatch, caplog):
    bench.stock()
    bench.fetch(entry())
    checked = bench.sync()

    def full(*_args: Any) -> None:
        raise OSError("kein Platz")

    with monkeypatch.context() as patch:
        patch.setattr(safefile, "write_atomic", full)
        bench.at(bench.clock.value + timedelta(days=1))
        assert bench.tick() == [JOB]
        assert "unerwartet fehlgeschlagen" in caplog.text
        assert bench.sync() == checked
        # Auch dieser Fehler wartet zwei Stunden, statt es jede Minute zu versuchen.
        bench.at(bench.clock.value + timedelta(minutes=1))
        assert bench.tick() == []


def test_a_list_that_cannot_be_prepared_keeps_the_old_one(bench, monkeypatch):
    """Etwa weil der Speicher nicht reicht. Abgelegt wäre sie nicht mehr loszuwerden: Jeder Neustart läse sie wieder."""
    bench.stock()
    bench.fetch(entry())
    stored, checked = bench.file.read_bytes(), bench.sync()
    folded = recallmatch._folded

    def little_memory(text: str) -> str:
        if len(text) > 5000:
            raise MemoryError
        return folded(text)

    monkeypatch.setattr(recallmatch, "_folded", little_memory)
    bench.portal.data = feed(entry(), entry("Musterhof " + "ab" * 3000, number=2))
    bench.at(bench.clock.value + timedelta(days=1))
    assert bench.tick() == [JOB]
    assert bench.run_state().last_error == recalls.UNUSABLE
    assert (bench.file.read_bytes(), bench.sync()) == (stored, checked)
    # Wie nach jedem Fehler: zwei Stunden Pause.
    bench.at(bench.clock.value + timedelta(minutes=1))
    assert bench.tick() == []


# --- Takt ------------------------------------------------------------------------------------------


def berlin(day: str, clock: str) -> datetime:
    """Eine Uhrzeit des Haushalts als Zeitpunkt."""
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=Settings.from_env({}).tz).astimezone(UTC)


def succeeded(day: str, clock: str) -> JobRun:
    return JobRun(JOB, last_date=day, last_at=format_timestamp(berlin(day, clock)))


@pytest.fixture
def stored(bench) -> Bench:
    """Eine Packung im Bestand und eine gespeicherte Liste."""
    bench.stock()
    bench.service.store(feed(entry()))
    return bench


@pytest.mark.parametrize(
    ("hour", "due"), [("07:59", False), ("08:00", True), ("20:59", True), ("21:00", False), ("03:00", False)]
)
def test_the_first_fetch_waits_for_the_day(hour, due, bench):
    bench.stock()
    assert bench.job.due(JobRun(JOB), berlin("2026-11-14", hour)) is due


def test_without_stock_there_is_no_fetch(bench):
    """Auch nach dem Einrichten fragt der Server erst, wenn etwas im Vorrat liegt, und danach wieder nicht mehr."""
    noon = berlin("2026-11-14", "12:00")
    assert bench.job.due(JobRun(JOB), noon) is False
    _product, (package,) = bench.stock()
    assert bench.job.due(JobRun(JOB), noon) is True
    bench.sync(bench.device.cmd("package.remove", package_id=package, reason="consumed"))
    assert bench.job.due(JobRun(JOB), noon) is False


def evening_time(bench: Bench, day: str, run: JobRun) -> time:
    """Ab welcher Minute der tägliche Abruf an ``day`` fällig ist, als Uhrzeit des Haushalts."""
    first, last = 0, 24 * 60
    while first < last:
        middle = (first + last) // 2
        clock = time(middle // 60, middle % 60)
        # Nach dem Schluss des Fensters wäre er wieder nicht fällig; gesucht ist die erste Minute.
        if clock < recalls.CLOSES and not bench.job.due(run, berlin(day, clock.isoformat("minutes"))):
            first = middle + 1
        else:
            last = middle
    return time(first // 60, first % 60)


def test_the_daily_fetch_spreads_over_two_hours_of_the_evening(stored):
    """Der Versatz folgt aus ``dataset_id``: So fragen nicht alle Haushalte in derselben Minute."""
    run, con = succeeded("2026-11-13", "18:00"), db.connect(stored.settings.database_path)
    times = set()
    try:
        for number in range(30):
            dataset_id = str(uuid.UUID(int=number, version=4))
            con.execute("UPDATE meta SET value = ? WHERE key = 'dataset_id'", (dataset_id,))
            first = evening_time(stored, "2026-11-14", run)
            assert time(17, 0) <= first < time(19, 0)
            assert evening_time(stored, "2026-11-14", run) == first
            times.add(first)
    finally:
        con.close()
    assert len(times) > 15


def test_once_a_day_also_when_the_clocks_change(stored):
    usual = evening_time(stored, "2026-11-14", succeeded("2026-11-13", "18:00"))
    late = "20:59"
    assert (
        stored.job.due(succeeded("2026-11-14", usual.isoformat("minutes")), berlin("2026-11-14", late))
        is False
    )
    # Ende der Sommerzeit am 25.10.2026, Anfang am 28.03.2027.
    for before, day in (("2026-10-24", "2026-10-25"), ("2027-03-27", "2027-03-28")):
        assert evening_time(stored, day, succeeded(before, "18:00")) == usual
        assert stored.job.due(succeeded(day, "18:00"), berlin(day, late)) is False


def test_a_fetch_counts_for_the_day_of_the_household(bench):
    asyncio.run(bench.job.run(berlin("2026-11-14", "00:30")))  # in UTC noch am Tag davor
    assert bench.run_state().last_date == "2026-11-14"


def test_after_36_hours_the_evening_is_not_awaited(stored):
    """Der Server war gestern Abend aus: Dann lädt er am Morgen."""
    run = succeeded("2026-11-13", "20:59")
    assert stored.job.due(run, berlin("2026-11-15", "08:58")) is False
    assert stored.job.due(run, berlin("2026-11-15", "08:59")) is True


def test_a_fetch_in_the_future_holds_nothing_up(stored, bench):
    """Ging die Uhr des Servers beim letzten Abruf vor, prüft er danach trotzdem weiter und sagt, wenn es scheitert."""
    noon = berlin("2026-11-14", "12:00")
    for ahead, due in (
        (timedelta(hours=35), False),
        (timedelta(hours=36), True),
        (timedelta(days=180), True),
    ):
        run = JobRun(JOB, last_date="2027-05-13", last_at=format_timestamp(noon + ahead))
        assert stored.job.due(run, noon) is due
    bench.stock()
    bench.at(EVENING + timedelta(days=180))
    assert bench.tick() == [JOB]
    bench.at(EVENING)
    bench.portal.answer = raises(httpx2.ConnectError)
    assert bench.tick() == [JOB]
    assert bench.sync()["problem"] == "unreachable"
    bench.portal.answer = None
    bench.at(EVENING + timedelta(days=1))
    assert bench.tick() == [JOB]
    state = bench.sync()
    assert (state["problem"], state["checked_at"]) == (None, format_timestamp(bench.clock.value))


def test_after_an_error_two_hours_pass(stored):
    noon = berlin("2026-11-14", "12:00")
    failed = JobRun(JOB, last_error=recalls.UNREACHABLE, last_error_at=format_timestamp(noon))
    assert stored.job.due(failed, noon + timedelta(minutes=1)) is False
    assert stored.job.due(failed, noon + timedelta(hours=2, seconds=-1)) is False
    assert stored.job.due(failed, noon + timedelta(hours=2)) is True
    # Ein Fehler „in der Zukunft“ (die Uhr wurde zurückgestellt) hält nichts auf.
    assert stored.job.due(failed, noon - timedelta(hours=1)) is True


@pytest.mark.parametrize("content", [None, b"", b"<rss", rss("")], ids=["fehlt", "leer", "kaputt", "zu kurz"])
def test_a_missing_or_unreadable_list_is_fetched_again(content, stored):
    noon, run = berlin("2026-11-14", "12:00"), succeeded("2026-11-14", "08:00")
    assert stored.job.due(run, noon) is False
    if content is None:
        stored.file.unlink()
    else:
        stored.service.store(content)
    assert stored.job.due(run, noon) is True


def test_with_a_stand_in_the_time_of_day_does_not_matter(settings, stored):
    """Die Ende-zu-Ende-Tests laufen auch nachts. ``--recall-url`` gibt es nur im Entwicklungsmodus."""
    night = berlin("2026-11-14", "03:00")
    assert stored.job.due(JobRun(JOB), night) is False
    dev = dataclasses.replace(settings, dev=True, recall_url="http://127.0.0.1:9")
    assert recalls.RecallJob(recalls.RecallService(dev), None).due(JobRun(JOB), night) is True


# --- Der Schalter ----------------------------------------------------------------------------------


def test_the_switch_works_in_the_same_call_and_deletes_the_list(bench):
    bench.subscribe()
    bench.stock()
    bench.fetch(entry())
    before, run = bench.sync(), bench.run_state()
    assert len(before["hits"]) == 1 and bench.numbers() == (1, 1)

    assert bench.sync(bench.switch(False)) == EMPTY
    assert bench.numbers() == (0, 0)
    # Solange die Datei noch da ist, kommt beim Einschalten alles sofort wieder.
    assert bench.sync(bench.switch(True)) == before
    assert bench.sync(bench.switch(True), bench.switch(False)) == EMPTY

    # Gelöscht wird zu jeder Zeit, nicht erst am nächsten Abend.
    bench.at(berlin("2026-11-16", "03:00"))
    assert bench.tick() == [JOB]
    assert not bench.file.exists()
    assert bench.tick() == []
    # Was schon gemeldet ist, bleibt gemerkt.
    assert bench.run_state() == run

    assert bench.sync(bench.switch(True)) == EMPTY
    bench.at(berlin("2026-11-16", "09:00"))
    assert bench.tick() == [JOB]
    assert len(bench.portal.requests) == 2
    assert [hit["key"] for hit in bench.hits()] == [hit["key"] for hit in before["hits"]]
    assert len(bench.messages()) == 1


def test_switched_off_the_server_asks_nobody(bench):
    bench.stock()
    bench.sync(bench.switch(False))
    for _ in range(3):
        bench.at(bench.clock.value + timedelta(days=1))
        assert bench.tick() == []
    assert bench.portal.requests == []


def test_switched_off_during_the_fetch_there_is_no_message(bench):
    bench.subscribe()
    bench.stock()
    bench.portal.data = feed(entry())

    def switched_off(_request: httpx2.Request) -> httpx2.Response:
        assert bench.sync(bench.switch(False)) == EMPTY
        return httpx2.Response(200, content=bench.portal.data)

    bench.portal.answer = lambda request: asyncio.to_thread(switched_off, request)
    assert bench.tick() == [JOB]
    assert bench.messages() == [] and not bench.file.exists()
    # Der Lauf zählt nicht: Wer wieder einschaltet, bekommt die Liste gleich.
    assert bench.run_state().last_at is None
    bench.portal.answer = None
    bench.sync(bench.switch(True))
    assert bench.tick() == [JOB]
    assert len(bench.hits()) == len(bench.messages()) == 1


# --- Der Stand -------------------------------------------------------------------------------------


def test_the_state_before_and_after_the_first_fetch(bench):
    assert bench.sync() == EMPTY
    bench.stock()
    assert bench.sync() == EMPTY
    bench.fetch(entry(), entry("Beispielkost ohne Angaben", "", number=2))
    state = bench.sync()
    assert state["checked_at"] == "2026-11-15T18:00:00.000Z"
    assert (state["problem"], state["reports"], state["compared"], state["more"]) == (
        None,
        FILLERS + 2,
        FILLERS + 1,
        0,
    )


def test_hints_never_come_without_the_time_of_the_fetch(bench, monkeypatch):
    """Während des ersten Abrufs liegt die Liste schon da, aber der Erfolg ist noch nicht vermerkt. Wer genau dann
    abgleicht, erfährt „noch nicht geprüft“ und nicht zugleich einen Hinweis."""
    bench.stock()
    meanwhile = []
    news = recalls._news

    def between(con, found, notified):
        meanwhile.append(bench.sync())
        return news(con, found, notified)

    monkeypatch.setattr(recalls, "_news", between)
    bench.fetch(entry())
    assert meanwhile == [EMPTY]
    assert len(bench.hits()) == 1


def test_a_hit_says_what_the_report_says(bench):
    _product, (package,) = bench.stock()
    bench.fetch(
        entry(
            "Musterhof " + "Haferflocken " * 30,
            "MHD:<br/>12.11.2027<br/>13.11.2027",
            number=5,
            published=utc(2026, 11, 13, 23, 30),
            reason="<i>Fremdkörper</i> " * 60,
            manufacturer="Musterhof GmbH<br/>Musterstadt",
        )
    )
    (hit,) = bench.hits()
    assert (len(hit["title"]), hit["title"][-1]) == (LIMITS["recall_title"], "…")
    assert (len(hit["reason"]), hit["reason"][-1]) == (LIMITS["recall_text"], "…")
    assert "<" not in hit["reason"]
    assert {**hit, "title": "", "reason": "", "key": ""} == {
        "key": "",
        "level": "check",
        "basis": "name",
        "title": "",
        "url": f"{SITE}/___meldung-5.html",
        "date": "2026-11-14",  # In Berlin ist es schon der nächste Tag.
        "reason": "",
        "manufacturer": "Musterhof GmbH; Musterstadt",
        "best_before": "MHD: 12.11.2027; 13.11.2027",
        "lots": None,
        "package_ids": [package],
        "dismissed_ids": [],
    }


def test_new_stock_is_compared_at_once_and_removed_stock_is_gone(bench):
    """Der Hinweis steht schon in der Antwort auf das Einlagern, ohne einen neuen Abruf."""
    bench.stock("Reis", None, brand="")
    bench.fetch(entry())
    assert bench.hits() == []
    product_id, create = bench.device.product("Haferflocken", brand="Musterhof")
    package_id, store = bench.device.package(product_id, best_before=DAY)
    (hit,) = bench.hits(create, store)
    assert hit["package_ids"] == [package_id]

    remove = bench.device.cmd("package.remove", package_id=package_id, reason="discarded")
    assert bench.hits(remove) == []
    assert len(bench.hits(bench.device.cmd("package.restore", package_id=package_id))) == 1
    assert len(bench.portal.requests) == 1


def test_a_change_at_the_product_counts_at_once(bench):
    product_id, _packages = bench.stock()
    bench.fetch(entry(product=f"EAN {EAN_A}"))
    device = bench.device
    assert [(hit["level"], hit["basis"]) for hit in bench.hits()] == [("check", "name")]
    known = device.cmd("product.add_barcode", product_id=product_id, barcode=EAN_A)
    assert [(hit["level"], hit["basis"]) for hit in bench.hits(known)] == [("recall", "barcode")]
    gone = device.cmd("product.remove_barcode", product_id=product_id, barcode=EAN_A)
    renamed = device.cmd("product.update", product_id=product_id, changes={"name": "Apfelmus"})
    assert bench.hits(gone, renamed) == []


def test_packages_that_expired_still_count(bench):
    bench.stock("Haferflocken", "2026-11-01")
    bench.fetch(entry(kept="01.11.2026"))
    assert len(bench.hits()) == 1


def test_the_order_of_the_hints(bench):
    """Offene vor ausgeblendeten, erst „Rückruf“, dann „Rückruf prüfen“, darin die neueste Meldung zuerst."""
    _product, (package,) = bench.stock(barcodes=[EAN_A])
    moments = [utc(2026, 11, day, 9) for day in (3, 5, 4, 1)]
    bench.fetch(
        *(entry(number=number, published=moment) for number, moment in enumerate(moments[:3])),
        entry(number=3, published=moments[3], product=f"EAN {EAN_A}"),
    )

    def order(hits: list[dict]) -> list[str]:
        return [hit["url"].rsplit("-", 1)[1] for hit in hits]

    hits = bench.hits()
    assert order(hits) == ["3.html", "1.html", "2.html", "0.html"]
    assert [hit["level"] for hit in hits] == ["recall", "check", "check", "check"]
    after = bench.hits(bench.dismiss(hits[0]["key"], package), bench.dismiss(hits[1]["key"], package))
    assert order(after) == ["2.html", "0.html", "3.html", "1.html"]


def test_one_report_in_two_levels(bench):
    """Die eine Packung hat das MHD der Meldung, von der anderen kennt Stowly nur den Monat."""
    _product, (exact, month) = bench.stock("Haferflocken", DAY, "2027-11-30", barcodes=[EAN_A])
    bench.fetch(entry(product=f"EAN {EAN_A}"))
    first, second = bench.hits()
    assert first["key"] == second["key"]
    assert (first["level"], first["basis"], first["package_ids"]) == ("recall", "barcode", [exact])
    assert (second["level"], second["basis"], second["package_ids"]) == ("check", "barcode", [month])
    assert bench.numbers() == (2, 2)


def test_packages_stand_by_date_and_then_by_id(bench):
    _product, packages = bench.stock("Haferflocken", None, "2027-11-20", DAY, DAY, barcodes=[EAN_A])
    bench.fetch(entry(kept="", product=f"EAN {EAN_A}"))
    (hit,) = bench.hits()
    undated, later, *same = packages
    assert hit["package_ids"] == [*sorted(same), later, undated]


def test_more_hints_than_fit(bench):
    _product, packages = bench.stock("Haferflocken", DAY, DAY)
    bench.fetch(*(entry(number=number) for number in range(LIMITS["recall_hits"] + 5)))
    state = bench.sync()
    assert (len(state["hits"]), state["more"]) == (LIMITS["recall_hits"], 5)
    assert bench.numbers() == (2, 2)
    # Ausgeblendetes macht den übrigen Platz.
    shown = {hit["key"] for hit in state["hits"]}
    after = bench.sync(*(bench.dismiss(key, *packages) for key in shown))
    assert after["more"] == 5
    assert [hit["key"] in shown for hit in after["hits"]] == [False] * 5 + [True] * (
        LIMITS["recall_hits"] - 5
    )


def test_more_packages_than_fit(bench, monkeypatch):
    monkeypatch.setattr(recalls, "LIMITS", {**LIMITS, "recall_packages": 2})
    _product, packages = bench.stock("Haferflocken", DAY, DAY, DAY)
    first, second, third = sorted(packages)
    bench.fetch(entry())
    (hit,) = bench.hits()
    assert hit["package_ids"] == [first, second]
    # Was offen ist, geht vor: Sonst ließe sich die dritte nie ausblenden.
    (hit,) = bench.hits(bench.dismiss(hit["key"], first, second))
    assert (hit["package_ids"], hit["dismissed_ids"]) == ([first, third], [first])
    assert bench.numbers() == (1, 1)


@pytest.mark.parametrize(
    ("answer", "problem"), [(raises(httpx2.ConnectError), "unreachable"), (ok(b"<html/>"), "format")]
)
def test_a_first_failure_shows_at_once_and_a_later_one_after_two_days(answer, problem, bench):
    bench.stock()
    bench.portal.answer = answer
    assert bench.tick() == [JOB]
    assert bench.sync() == {**EMPTY, "problem": problem}

    bench.portal.answer = None
    bench.fetch(entry())
    good, checked = bench.sync(), bench.clock.value
    assert good["problem"] is None and len(good["hits"]) == 1
    bench.portal.answer = answer
    bench.at(checked + timedelta(days=1))
    assert bench.tick() == [JOB]
    bench.at(checked + timedelta(hours=48) - timedelta(milliseconds=1))
    assert bench.sync() == good
    bench.at(checked + timedelta(hours=48))
    assert bench.sync() == {**good, "problem": problem}
    # Die Hinweise bleiben auch nach Wochen stehen, mit ihrem Datum.
    bench.at(checked + timedelta(days=30))
    assert bench.sync() == {**good, "problem": problem}
    bench.portal.answer = None
    bench.fetch(entry())
    assert bench.sync()["problem"] is None


def test_without_the_file_nothing_is_checked(bench, caplog):
    bench.stock()
    bench.fetch(entry())
    good = bench.sync()
    data = bench.file.read_bytes()
    bench.file.unlink()
    assert bench.sync() == EMPTY
    bench.file.write_bytes(data[:200])
    assert (bench.sync(), bench.sync()) == (EMPTY, EMPTY)
    assert [record.message for record in caplog.records if "unlesbar" in record.message] == [
        "Rückrufe: Die gespeicherte Liste ist unlesbar (Rejected)."
    ]
    # Beides holt der nächste Takt nach, auch am selben Tag.
    assert bench.tick() == [JOB]
    assert bench.sync()["hits"] == good["hits"]


def test_a_server_that_does_not_check_says_null(client, clock, settings):
    """``STOWLY_OFF_ENABLED=0``, die Vorgabe der Tests: auch dann, wenn noch eine Liste daliegt."""
    device = Device(client, clock=clock)
    recalls.RecallService(settings).store(feed(entry()))
    assert device.sync()["recalls"] is None
    product_id, create = device.product("Haferflocken", brand="Musterhof")
    store = device.package(product_id, best_before=DAY)[1]
    assert device.sync([create, store])["recalls"] is None


# --- Gemerkt ---------------------------------------------------------------------------------------


def test_nothing_is_computed_while_nothing_changes(bench, computed):
    """Gefragt wird bei jedem Abgleich jedes Geräts, etwa jede Minute."""
    bench.stock()
    bench.fetch(entry())
    del computed[:]
    tablet = Device(bench.client, "Tablet", clock=bench.clock)
    for device in (bench.device, tablet) * 3:
        assert len(bench.hits(device=device)) == 1
    zone = bench.device.cmd("zone.update", zone_id=bench.device.zone_id, changes={"name": "Keller"})
    bench.sync(zone, bench.device.cmd("settings.update", changes={"warn_days": 9}))
    assert bench.numbers() == (1, 1)
    assert computed == []
    bench.stock("Reis")
    bench.sync()
    assert len(computed) == 1


def test_simultaneous_syncs_compute_once(bench, monkeypatch):
    """Nach dem Start fragen alle Geräte zugleich. Einer rechnet, die anderen warten auf sein Ergebnis."""
    bench.stock()
    bench.fetch(entry())
    devices = [Device(bench.client, f"Gerät {number}", clock=bench.clock) for number in range(6)]
    bench.client.app.state.recalls = recalls.RecallService(bench.settings)

    computed: list[Any] = []
    asking, everyone = threading.Semaphore(len(devices) - 1), threading.Event()
    comparison, compare = recalls.RecallService.comparison, recalls.RecallService._compare

    def asked(self, con):
        if not asking.acquire(blocking=False):
            everyone.set()
        return comparison(self, con)

    def slow(self, con, inputs):
        computed.append(inputs)
        assert everyone.wait(timeout=10)
        return compare(self, con, inputs)

    monkeypatch.setattr(recalls.RecallService, "comparison", asked)
    monkeypatch.setattr(recalls.RecallService, "_compare", slow)
    with ThreadPoolExecutor(len(devices)) as pool:
        states = list(pool.map(lambda device: device.sync()["recalls"], devices))
    assert len(computed) == 1
    assert len(states[0]["hits"]) == 1 and all(state == states[0] for state in states)


def test_a_restored_database_is_compared_anew(bench):
    """Nach dem Zurückspielen kann ``rev`` zufällig derselbe sein; die Kennung des Datenbestands ist neu."""
    product_id, _packages = bench.stock()
    bench.fetch(entry())
    assert len(bench.hits()) == 1
    con = db.connect(bench.settings.database_path)
    try:
        con.execute("UPDATE products SET name = 'Apfelmus' WHERE id = ?", (product_id,))
        assert len(bench.hits()) == 1
        con.execute("UPDATE meta SET value = ? WHERE key = 'dataset_id'", (str(uuid.uuid4()),))
    finally:
        con.close()
    assert bench.hits() == []


# --- Fehler stören niemanden -----------------------------------------------------------------------


def test_an_error_in_the_comparison_leaves_everything_else_alone(bench, monkeypatch, caplog):
    bench.stock("Reis", None, brand="")
    bench.fetch(entry())
    with monkeypatch.context() as patch:
        patch.setattr(recallmatch.Index, "compare", broken_comparison)
        assert bench.stock() and bench.sync() is None
        assert bench.numbers() == (0, 0)
    assert len(bench.device.packages) == 2
    # Im Log stehen Art und Stelle, nicht die Meldung des Fehlers.
    assert "RuntimeError" in caplog.text and "broken_comparison" in caplog.text
    assert QUOTE not in caplog.text
    assert len(bench.hits()) == 1


def test_a_state_against_the_contract_never_leaves_the_server(bench, monkeypatch):
    """Sonst ginge die ganze Antwort ungeprüft hinaus, und die App fände darin etwas, das sie nicht kennt."""
    bench.stock()
    bench.fetch(entry())
    monkeypatch.setattr(recalls, "_quoted", lambda _text: "x" * (LIMITS["recall_text"] + 1))
    bench.client.app.state.recalls = recalls.RecallService(bench.settings)
    answer = bench.device.sync()
    assert answer["recalls"] is None
    SyncResponse.model_validate(answer)


# --- Ausblenden ------------------------------------------------------------------------------------


def dismissals(bench: Bench) -> list[tuple[str, list[str], bool]]:
    events = events_of(bench.client, bench.device, entity="recall")
    assert {event["type"] for event in events} <= {"recall.dismissed"}
    return [
        (event["entity_id"], event["data"]["package_ids"], event["data"]["dismissed"]) for event in events
    ]


def remembered(bench: Bench) -> dict[str, list[str]]:
    con = db.connect(bench.settings.database_path)
    try:
        row = con.execute("SELECT value FROM server_config WHERE key = 'recalls_dismissed'").fetchone()
    finally:
        con.close()
    return {} if row is None else json.loads(row["value"])


def test_dismissing_counts_on_every_device_and_can_be_taken_back(bench):
    tablet = Device(bench.client, "Tablet", clock=bench.clock)
    _product, (package,) = bench.stock()
    bench.fetch(entry())
    ((key, dismissed),) = [(hit["key"], hit["dismissed_ids"]) for hit in bench.hits()]
    assert dismissed == [] and bench.numbers() == (1, 1)

    # Schon die Antwort auf den Befehl zeigt es; das andere Gerät sieht es beim nächsten Abgleich.
    for hits in (bench.hits(bench.dismiss(key, package)), bench.hits(device=tablet)):
        assert [(hit["key"], hit["package_ids"], hit["dismissed_ids"]) for hit in hits] == [
            (key, [package], [package])
        ]
    assert bench.numbers() == (0, 0)

    back = bench.dismiss(key, package, device=tablet, dismissed=False)
    for hits in (bench.hits(back, device=tablet), bench.hits()):
        assert [hit["dismissed_ids"] for hit in hits] == [[]]
    assert bench.numbers() == (1, 1)
    assert dismissals(bench) == [(key, [package], True), (key, [package], False)]
    assert remembered(bench) == {}


def test_what_is_processed_last_counts(bench):
    """Ohne Feld-Uhr: Das Tablet war offline und schickt einen älteren Tipp, aber später."""
    tablet = Device(bench.client, "Tablet", clock=bench.clock)
    _product, (package,) = bench.stock()
    bench.fetch(entry())
    (hit,) = bench.hits()
    old = bench.dismiss(hit["key"], package, device=tablet)
    bench.clock.advance(3600)
    bench.sync(bench.dismiss(hit["key"], package))
    bench.sync(bench.dismiss(hit["key"], package, dismissed=False))
    assert bench.hits(old, device=tablet)[0]["dismissed_ids"] == [package]


def test_only_the_named_packages_are_dismissed(bench):
    """Eine neue Packung desselben Produkts ist wieder offen."""
    product_id, (first, second) = bench.stock("Haferflocken", DAY, DAY)
    bench.fetch(entry())
    (hit,) = bench.hits()
    (hit,) = bench.hits(bench.dismiss(hit["key"], second, second))
    assert hit["dismissed_ids"] == [second] and bench.numbers() == (1, 1)
    (hit,) = bench.hits(bench.dismiss(hit["key"], first, second))
    assert set(hit["dismissed_ids"]) == {first, second} and bench.numbers() == (0, 0)
    third, store = bench.device.package(product_id, best_before=DAY)
    (hit,) = bench.hits(store)
    assert third not in hit["dismissed_ids"] and bench.numbers() == (1, 1)
    # Festgehalten ist je Befehl nur, was er geändert hat.
    assert [(packages, dismissed) for _key, packages, dismissed in dismissals(bench)] == [
        ([second], True),
        ([first], True),
    ]


def test_dismissing_what_is_not_there_is_no_error(bench):
    _product, (package,) = bench.stock()
    bench.fetch(entry())
    (hit,) = bench.hits()
    nobody = bench.device.new_package_id()
    assert bench.hits(
        bench.dismiss(hit["key"], nobody),
        bench.dismiss(hit["key"], package, dismissed=False),
        bench.dismiss("0" * 16, package, dismissed=False),
    ) == [hit]
    assert dismissals(bench) == []
    # Eine Meldung, die der Server nicht (mehr) kennt, merkt er sich bis zum nächsten Abruf.
    assert bench.hits(bench.dismiss("0" * 16, package)) == [hit]


def test_what_is_no_key_is_rejected(bench):
    _product, (package,) = bench.stock()
    answer = bench.device.sync([bench.dismiss("unsinn", package)])
    assert statuses(answer) == [("rejected", "invalid")]
    (event,) = events_of(bench.client, bench.device, entity="recall")
    assert (event["type"], event["entity_id"]) == ("command.rejected", "unsinn")


def test_a_changed_report_shows_again(bench):
    _product, (package,) = bench.stock()
    bench.fetch(entry())
    (old,) = bench.hits()
    bench.sync(bench.dismiss(old["key"], package))
    bench.fetch(entry())
    assert bench.hits()[0]["dismissed_ids"] == [package]
    bench.fetch(entry(published=utc(2026, 11, 16, 8)))
    (new,) = bench.hits()
    assert new["key"] != old["key"] and new["dismissed_ids"] == []


def test_a_fetch_forgets_what_is_gone(bench):
    _product, (first, second) = bench.stock("Haferflocken", DAY, DAY)
    both = [entry(number=1), entry(number=2)]
    bench.fetch(*both)
    keys = [hit["key"] for hit in bench.hits()]
    bench.sync(*(bench.dismiss(key, first, second) for key in keys), bench.dismiss("0" * 16, first))
    bench.sync(bench.device.cmd("package.remove", package_id=first, reason="consumed"))
    assert set(remembered(bench)) == {*keys, "0" * 16}

    # Ein gescheiterter Abruf ändert nichts.
    bench.portal.answer = raises(httpx2.ConnectError)
    bench.at(bench.clock.value + timedelta(days=1))
    assert bench.tick() == [JOB]
    assert set(remembered(bench)) == {*keys, "0" * 16}

    bench.portal.answer = None
    bench.fetch(*both)
    assert remembered(bench) == {key: [second] for key in keys}
    bench.fetch(both[0])
    (left,) = bench.hits()
    assert remembered(bench) == {left["key"]: [second]}
    bench.fetch()
    assert remembered(bench) == {}


def test_at_most_200_reports_stay_dismissed(bench, monkeypatch):
    assert recalls.DISMISSED_MAX == 200
    monkeypatch.setattr(recalls, "DISMISSED_MAX", 3)
    _product, (first, second) = bench.stock("Haferflocken", DAY, DAY)
    keys = [f"{number:016x}" for number in range(4)]
    bench.sync(*(bench.dismiss(key, first) for key in keys[:3]))
    # Wer zuletzt an die Reihe kam, bleibt am längsten.
    bench.sync(bench.dismiss(keys[0], second), bench.dismiss(keys[3], first))
    assert remembered(bench) == {keys[2]: [first], keys[0]: [first, second], keys[3]: [first]}


@pytest.mark.parametrize("value", ["[]", '"x"', "{", '{"a": 1, "b": [1, null]}'])
def test_an_unreadable_memory_hides_nothing(value, bench):
    _product, (package,) = bench.stock()
    bench.fetch(entry())
    con = db.connect(bench.settings.database_path)
    try:
        con.execute(
            "INSERT INTO server_config (key, value, updated_at) VALUES ('recalls_dismissed', ?, ?)",
            (value, format_timestamp(EVENING)),
        )
    finally:
        con.close()
    (hit,) = bench.hits()
    assert hit["dismissed_ids"] == []
    assert bench.hits(bench.dismiss(hit["key"], package))[0]["dismissed_ids"] == [package]


# --- Nachricht -------------------------------------------------------------------------------------

BY_NAME = News(RecallLevel.CHECK, RecallBasis.NAME, "Haferflocken", DAY)
CERTAIN = News(RecallLevel.RECALL, RecallBasis.BARCODE, "Kekse", DAY)


@pytest.mark.parametrize(
    ("news", "title", "text"),
    [
        (
            [BY_NAME],
            "Rückruf prüfen",
            "„Haferflocken“ (MHD 12.11.2027) passt zu einer Meldung auf lebensmittelwarnung.de.",
        ),
        (
            [CERTAIN],
            "Rückruf",
            "„Kekse“ (MHD 12.11.2027) steht mit Barcode und MHD in einer Meldung auf lebensmittelwarnung.de.",
        ),
        (
            [News(RecallLevel.CHECK, RecallBasis.BARCODE, "Kekse", None)],
            "Rückruf prüfen",
            "„Kekse“ steht mit Barcode in einer Meldung auf lebensmittelwarnung.de.",
        ),
        (
            [CERTAIN, BY_NAME],
            "Rückruf",
            "2 Produkte passen zu Meldungen auf lebensmittelwarnung.de: Kekse und Haferflocken.",
        ),
        (
            [BY_NAME] * 3,
            "Rückruf prüfen",
            "3 Produkte passen zu Meldungen auf lebensmittelwarnung.de: Haferflocken, Haferflocken und 1 weiteres.",
        ),
        (
            [BY_NAME] * 9,
            "Rückruf prüfen",
            "9 Produkte passen zu Meldungen auf lebensmittelwarnung.de: Haferflocken, Haferflocken und 7 weitere.",
        ),
    ],
)
def test_the_text_of_the_message(news, title, text):
    assert recalls.message(news) == (title, text)


def test_long_names_are_cut_in_the_message():
    _title, text = recalls.message([dataclasses.replace(BY_NAME, name="Haferflocken " * 10)])
    assert "Haferflocken…“" in text and len(text) < 140


def test_every_device_gets_one_message_about_what_is_new(bench):
    tablet = Device(bench.client, "Tablet", clock=bench.clock)
    bench.subscribe()
    bench.subscribe(APPLE, tablet)
    bench.stock(barcodes=[EAN_A])
    bench.fetch(entry(), entry(number=2, product=f"EAN {EAN_A}"))
    # Zwei Meldungen zu einem Produkt sind eine Nachricht, und die stärkere bestimmt den Text.
    text = "„Haferflocken“ (MHD 12.11.2027) steht mit Barcode und MHD in einer Meldung auf lebensmittelwarnung.de."
    assert bench.messages() == [("Rückruf", text)] * 2
    assert {str(request.url) for request in bench.services.requests} == {FCM, APPLE}
    for request in bench.services.requests:
        assert [request.headers[name] for name in ("TTL", "Topic", "Urgency")] == [
            "86400",
            "stowly-recall",
            "normal",
        ]
        browser = bench.browsers[str(request.url)]
        shown = json.loads(decrypt(request.content, browser.key, browser.auth))["notification"]
        assert shown["tag"] == "stowly-recall"
        assert shown["navigate"] == "https://stowly.example/warnungen#rueckrufe"


def test_each_match_is_reported_once(bench):
    kept = "12.11.2027 bis 14.11.2027"
    bench.subscribe()
    bench.stock()
    bench.fetch(entry(kept=kept))
    bench.fetch(entry(kept=kept))
    assert len(bench.messages()) == 1
    # Ein weiteres Produkt zur selben Meldung: Nur das ist neu.
    bench.stock("Zarte Haferflocken", "2027-11-13")
    bench.fetch(entry(kept=kept))
    # Ändert das Portal die Meldung, geht sie noch einmal an alle.
    bench.fetch(entry(kept=kept, published=utc(2026, 11, 17, 8)))
    assert [text for _title, text in bench.messages()] == [
        "„Haferflocken“ (MHD 12.11.2027) passt zu einer Meldung auf lebensmittelwarnung.de.",
        "„Zarte Haferflocken“ (MHD 13.11.2027) passt zu einer Meldung auf lebensmittelwarnung.de.",
        "2 Produkte passen zu Meldungen auf lebensmittelwarnung.de: Haferflocken und Zarte Haferflocken.",
    ]


@pytest.mark.parametrize("steps", [((0, 1), (1, 2)), ((1, 2), (0, 2)), ((0, 2), (1, 2))])
def test_merging_products_reports_nothing_again(steps, bench):
    """Packung und Meldung sind dieselben, nur der Name ist ein anderer. Auch über mehrere Schritte (A in B, B in C)."""
    bench.subscribe()
    products = [bench.stock()[0], *(bench.stock(f"Haferflocken {name}", "2028-01-01")[0] for name in "BC")]
    bench.fetch(entry())
    for source, target in steps:
        bench.sync(bench.device.cmd("product.merge", source_id=products[source], target_id=products[target]))
    bench.fetch(entry())
    assert len(bench.hits()) == len(bench.messages()) == 1
    # Ein anderes Produkt zur selben Meldung ist trotzdem neu.
    bench.stock("Zarte Haferflocken")
    bench.fetch(entry())
    assert "Zarte Haferflocken" in bench.messages()[1][1]


def test_what_is_dismissed_is_not_reported(bench):
    """Auch nicht, wenn jemand es später wieder zeigt: Davon weiß der Haushalt schon."""
    bench.subscribe()
    bench.stock("Reis", None, brand="")
    bench.fetch(entry())
    _product, (package,) = bench.stock()
    (hit,) = bench.hits()
    bench.sync(bench.dismiss(hit["key"], package))
    bench.fetch(entry())
    bench.sync(bench.dismiss(hit["key"], package, dismissed=False))
    bench.fetch(entry())
    assert bench.messages() == []


def test_without_a_contact_the_match_counts_as_reported(bench, caplog):
    """Wer Push erst später einrichtet, bekommt nicht alles Alte auf einmal."""
    bench.subscribe()
    store_server_config(bench.settings, push_contact=None)
    product_id, _packages = bench.stock()
    bench.fetch(entry())
    (hit,) = bench.hits()
    assert bench.run_state().state == {"notified": {hit["key"]: [product_id]}}
    assert bench.services.requests == [] and caplog.records == []
    store_server_config(bench.settings, push_contact=CONTACT)
    bench.fetch(entry())
    assert bench.services.requests == []
    # Gemerkt wird nur, was noch in der Liste steht.
    bench.fetch()
    assert bench.run_state().state == {"notified": {}}


def test_a_subscription_that_fails_does_not_cost_the_others_their_message(bench, caplog):
    caplog.set_level(logging.INFO)
    tablet = Device(bench.client, "Tablet", clock=bench.clock)
    bench.subscribe()
    bench.subscribe(APPLE, tablet)
    con = db.connect(bench.settings.database_path)
    try:
        con.execute("UPDATE push_subscriptions SET p256dh = 'kaputt' WHERE endpoint = ?", (FCM,))
    finally:
        con.close()
    bench.stock()
    bench.fetch(entry())
    assert [str(request.url) for request in bench.services.requests] == [APPLE]
    assert "fcm.googleapis.com" in caplog.text and FCM not in caplog.text
    assert "angenommen bei 1 von 2 Abos" in caplog.text


def test_the_list_counts_even_if_the_comparison_after_the_fetch_fails(bench, monkeypatch):
    """Was neu ist, meldet dann der nächste Lauf."""
    bench.subscribe()
    bench.stock()
    with monkeypatch.context() as patch:
        patch.setattr(recallmatch.Index, "compare", broken_comparison)
        bench.fetch(entry())
    assert bench.messages() == []
    assert len(bench.hits()) == 1
    bench.fetch(entry())
    assert len(bench.messages()) == 1


def test_the_log_names_only_numbers(bench, caplog):
    caplog.set_level(logging.DEBUG)
    bench.subscribe()
    _product, (package,) = bench.stock(barcodes=[EAN_A])
    bench.fetch(entry(product=f"EAN {EAN_A}"))
    (hit,) = bench.hits()
    bench.sync(bench.dismiss(hit["key"], package))
    bench.numbers()
    lines = [record.message for record in caplog.records if record.name == "stowly.recalls"]
    assert lines == [
        f"Rückrufe: Liste geladen. Meldungen: {FILLERS + 1}, vergleichbar: {FILLERS + 1}, Hinweise: 1, neue Treffer: 1.",
        "Rückrufe: Nachricht angenommen bei 1 von 1 Abos.",
    ]
    for secret in ("Haferflocken", "Musterhof", EAN_A, package, hit["key"]):
        assert not any(secret in line for line in lines)


# --- Kochen und die laufende App -------------------------------------------------------------------


def test_cooking_leaves_out_what_may_be_recalled(settings, clock):
    """Die Packung mit Hinweis geht weder an Claude noch kommt sie als Vorschlag zurück; die andere desselben
    Produkts und Ausgeblendetes schon."""
    fake, job_clock = FakeAnthropic(), JobClock()
    app = create_app(
        dataclasses.replace(settings, recall_url=config.RECALL_URL),
        ai_transport=httpx2.MockTransport(fake),
        ai_clock=job_clock,
        recall_transport=httpx2.MockTransport(Portal()),
        job_clock=job_clock,
    )
    # Als wäre heute schon geprüft worden.
    app.state.recalls.store(feed(entry(), entry("Musterhof Kekse", number=2)))
    con = db.connect(settings.database_path)
    try:
        scheduler.record_success(con, JOB, day="2026-11-14", at=format_timestamp(job_clock.value), state={})
    finally:
        con.close()
    with TestClient(app) as client:
        device = Device(client, "Handy", clock=clock)
        device.sync()
        set_key(client, device)

        def stock(name: str, *days: str) -> list[str]:
            product_id, create = device.product(name, brand="Musterhof")
            packages = [device.package(product_id, best_before=day) for day in days]
            device.sync([create, *(command for _, command in packages)])
            return [package_id for package_id, _ in packages]

        def names() -> list[tuple[str, int]]:
            """Was Claude vom Vorrat sieht: Name und Zahl der Packungen."""
            job_clock.value += timedelta(minutes=5)
            finished(client, device, started(client, device)["id"])
            listed = fake.sent()[-1]["messages"][0]["content"].split("<vorrat>\n")[1].split("\n</vorrat>")[0]
            return [(item["name"], item["count"]) for item in map(json.loads, listed.split("\n"))]

        stock("Apfelmus", DAY)
        stock("Haferflocken", DAY, "2027-12-24")
        (cookies,) = stock("Kekse", DAY)
        assert names() == [("Apfelmus", 1), ("Haferflocken", 1)]
        key = next(hit["key"] for hit in device.sync()["recalls"]["hits"] if hit["package_ids"] == [cookies])
        device.sync([device.cmd("recall.dismiss", key=key, package_ids=[cookies])])
        assert names() == [("Apfelmus", 1), ("Kekse", 1), ("Haferflocken", 1)]


def test_the_running_app_fetches_by_itself(settings, clock, portal):
    fetched = threading.Event()

    def answer(_request: httpx2.Request) -> httpx2.Response:
        fetched.set()
        return httpx2.Response(200, content=feed(entry()))

    portal.answer = answer
    clock.value = EVENING
    job_clock = JobClock()
    job_clock.value = EVENING
    app = create_app(
        dataclasses.replace(settings, recall_url=config.RECALL_URL),
        recall_transport=httpx2.MockTransport(portal),
        job_clock=job_clock,
    )
    with TestClient(app) as client:
        assert app.state.scheduler.jobs == ["backup", "push_daily", "recalls"]
        device = Device(client, "Handy", clock=clock)
        device.sync()
        product_id, create = device.product("Haferflocken", brand="Musterhof")
        device.sync([create, device.package(product_id, best_before=DAY)[1]])
        app.state.scheduler.wake()
        assert fetched.wait(timeout=30)
    # Das Herunterfahren wartet auf den Lauf.
    assert (settings.recalls_dir / recalls.FILE).read_bytes() == feed(entry())


def test_without_the_portal_there_is_no_job(client):
    assert client.app.state.scheduler.jobs == ["backup", "push_daily"]
