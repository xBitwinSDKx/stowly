"""Das Kalender-Abo: ``GET /api/read/v1/calendar/<schlüssel>.ics`` (seit 0.8.0; docs/plan-0.8.md, Teil 6).

Je Produkt und MHD ein ganztägiger Termin für alle Packungen im Bestand mit diesem MHD, auch abgelaufene:
Titel „MHD: Joghurt (2×)“, die Zonen als Ort, die Packungs-IDs je Zone als Beschreibung. Die ``UID`` hängt
nur an Produkt und MHD und bleibt so von Abruf zu Abruf gleich; Erinnerungen (``VALARM``) gibt es nicht.
Höchstens ``READ_CALENDAR_MAX`` Termine, die frühesten zuerst.

Format nach RFC 5545: Zeilenende CRLF, Zeilen über 75 Oktette gefaltet (ohne ein Zeichen in UTF-8 zu
teilen), in Texten ``\\``, ``;``, ``,`` und Zeilenumbrüche maskiert.
"""

import sqlite3
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from stowly import __version__, localtime, stocklist, summary, texts
from stowly.contract.api import READ_CALENDAR_MAX
from stowly.contract.mhd import fifo_key
from stowly.expiring import zone_order, zones_of

MEDIA_TYPE = "text/calendar; charset=utf-8"
NAME = "Stowly – MHD"
LINE_OCTETS = 75
# Wie oft ein Kalender neu fragen soll (RFC 7986 und die verbreitete Erweiterung von Microsoft).
REFRESH = "PT1H"


def escape(text: str) -> str:
    """Ein Wert vom Typ TEXT (RFC 5545, 3.3.11): ``\\``, ``;`` und ``,`` maskiert, Zeilenumbrüche als ``\\n``;
    andere Steuerzeichen fallen weg."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    kept = "".join(char for char in text if char == "\n" or char == "\t" or not _control(char))
    return kept.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _control(char: str) -> bool:
    return ord(char) < 0x20 or ord(char) == 0x7F


def fold(line: str) -> str:
    """Faltet eine Zeile nach 75 Oktetten (RFC 5545, 3.1): CRLF und ein Leerzeichen, das selbst mitzählt. Ein
    Zeichen in UTF-8 wird nie geteilt."""
    if len(line.encode("utf-8")) <= LINE_OCTETS:
        return line
    parts: list[str] = []
    current: list[str] = []
    size = 0
    limit = LINE_OCTETS
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > limit:
            parts.append("".join(current))
            current, size, limit = [], 0, LINE_OCTETS - 1
        current.append(char)
        size += width
    parts.append("".join(current))
    return "\r\n ".join(parts)


def _date(day: str) -> str:
    return day.replace("-", "")


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def uid(product_id: str, best_before: str) -> str:
    """Hängt nur an Produkt und MHD: Derselbe Termin bleibt derselbe, auch wenn Packungen dazukommen."""
    return f"{product_id}-{_date(best_before)}@stowly"


def title(name: str, count: int) -> str:
    """„MHD: Joghurt“, bei mehreren Packungen „MHD: Joghurt (2×)“."""
    return f"MHD: {name}" + (f" ({count}{texts.TIMES})" if count > 1 else "")


def _event(packages: list[summary.Stocked], zones: dict[str, sqlite3.Row], stamp: str) -> list[str]:
    first = min(packages, key=fifo_key)
    best_before = first.best_before
    assert best_before is not None
    by_zone: dict[str, list[summary.Stocked]] = {}
    for package in packages:
        zone_id = stocklist.target_zone(package.zone_id, zones) or package.zone_id
        by_zone.setdefault(zone_id, []).append(package)
    ordered = sorted(by_zone, key=lambda zone_id: zone_order(zone_id, zones))
    names = [
        stocklist.NO_ZONE if zones.get(z) is None else texts.clean(str(zones[z]["name"])) for z in ordered
    ]
    description = "\n".join(
        f"{name}: {', '.join(package.id for package in sorted(by_zone[zone_id], key=fifo_key))}"
        for name, zone_id in zip(names, ordered, strict=True)
    )
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid(first.product_id, best_before)}",
        f"DTSTAMP:{stamp}",
        f"DTSTART;VALUE=DATE:{_date(best_before)}",
    ]
    try:
        lines.append(
            f"DTEND;VALUE=DATE:{(date.fromisoformat(best_before) + timedelta(days=1)).strftime('%Y%m%d')}"
        )
    except OverflowError:
        pass  # 9999-12-31: Ohne DTEND dauert ein ganztägiger Termin einen Tag (RFC 5545, 3.6.1).
    lines += [
        f"SUMMARY:{escape(title(texts.clean(first.name), len(packages)))}",
        f"LOCATION:{escape(', '.join(names))}",
        f"DESCRIPTION:{escape(description)}",
        "TRANSP:TRANSPARENT",
        "END:VEVENT",
    ]
    return lines


def events(packages: Iterable[summary.Stocked]) -> list[list[summary.Stocked]]:
    """Je Produkt und MHD die Packungen, nach MHD, Name und Produkt; höchstens ``READ_CALENDAR_MAX``."""
    found: dict[tuple[str, str], list[summary.Stocked]] = {}
    for package in packages:
        if package.best_before is not None:
            found.setdefault((package.product_id, package.best_before), []).append(package)
    ordered = sorted(
        found.values(),
        key=lambda group: (group[0].best_before, texts.sort_name(group[0].name), group[0].product_id),
    )
    return ordered[:READ_CALENDAR_MAX]


def build(con: sqlite3.Connection, tz: Any, now: datetime) -> bytes:
    """Der Kalender zum Zeitpunkt ``now`` als UTF-8 mit CRLF."""
    zones = zones_of(con)
    today = localtime.today(now, tz).isoformat()
    stamp = _stamp(now)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:-//Stowly//Stowly {__version__}//DE",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape(NAME)}",
        f"REFRESH-INTERVAL;VALUE=DURATION:{REFRESH}",
        f"X-PUBLISHED-TTL:{REFRESH}",
    ]
    for group in events(summary.stocked(con, today)):
        lines += _event(group, zones, stamp)
    lines.append("END:VCALENDAR")
    return "".join(fold(line) + "\r\n" for line in lines).encode("utf-8")
