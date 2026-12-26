"""Ein nachgebildetes Portal der Lebensmittelwarnungen (docs/integrationen.md, Abschnitt 15).

``entry`` schreibt eine Meldung, wie sie im RSS-Feed des Portals steht: Titel, Adresse, Zeitpunkt und eine
Beschreibung als HTML mit benannten Feldern. ``feed`` macht daraus die Liste, mit so vielen belanglosen
Meldungen dazu, dass der Server sie annimmt. ``Portal`` hängt über ``httpx2.MockTransport`` an der Aufgabe
``recalls``.

Meldungen, Marken und Firmen sind erfunden, und kein Test ruft das echte Portal ab.
"""

import inspect
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Any
from xml.sax.saxutils import escape

import httpx2

from stowly import recallfeed

SITE = "https://www.lebensmittelwarnung.de"
# Wann eine Meldung erschien, wenn der Test nichts anderes sagt.
PUBLISHED = datetime(2026, 11, 13, 9, 30, tzinfo=UTC)


def entry(
    title: str = "Musterhof Haferflocken",
    kept: str = "12.11.2027",
    *,
    number: int = 1,
    published: datetime = PUBLISHED,
    product: str = "",
    lots: str = "",
    reason: str = "Fremdkörper",
    manufacturer: str = "Musterhof GmbH, Musterstadt",
    contact: str = "",
    link: str | None = None,
) -> str:
    """Eine Meldung; was leer ist, nennt sie nicht. Die Werte sind HTML wie beim Portal, ``number`` macht ihre
    Adresse eindeutig."""
    fields = {
        "Grund der Meldung": reason,
        "Hersteller / Inverkehrbringer": manufacturer,
        "Produktbezeichnung/ -beschreibung": product,
        "Haltbarkeit": kept,
        "Chargennummer / Los-Kennzeichnung": lots,
        "Kontakt": contact,
    }
    description = "".join(f"<b>{name}:</b> {value}<br/>" for name, value in fields.items() if value)
    url = f"{SITE}/___meldung-{number}.html" if link is None else link
    return (
        f"<item><title>{escape(title)}</title><link>{escape(url)}</link>"
        f"<pubDate>{format_datetime(published)}</pubDate>"
        f"<description>{escape(description)}</description></item>"
    )


def fillers(count: int) -> list[str]:
    """Meldungen, die zu nichts im Bestand passen: längst abgelaufen und nur eine Nummer im Titel."""
    return [
        entry(
            f"Belangloses {number}", f"{number % 28 + 1:02d}.02.2019", number=1000 + number, manufacturer=""
        )
        for number in range(count)
    ]


def feed(*entries: str) -> bytes:
    """Die Liste mit ``entries`` und dazu ``MIN_REPORTS`` belanglosen Meldungen."""
    return rss("".join([*entries, *fillers(recallfeed.MIN_REPORTS)]))


def rss(items: str, declaration: str = '<?xml version="1.0" encoding="UTF-8"?>') -> bytes:
    return f'{declaration}<rss version="2.0"><channel><title>Alle</title>{items}</channel></rss>'.encode()


class Portal:
    """Der Handler: antwortet mit der Liste ``data`` oder, wie ``answer`` es vorgibt (auch als Koroutine)."""

    def __init__(self) -> None:
        self.data = feed()
        self.answer: Callable[[httpx2.Request], Any] | None = None
        self.requests: list[httpx2.Request] = []

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.answer is None:
            return httpx2.Response(200, content=self.data, headers={"Content-Type": "text/xml;charset=utf-8"})
        answer = self.answer(request)
        return await answer if inspect.isawaitable(answer) else answer
