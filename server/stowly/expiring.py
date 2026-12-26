"""Was läuft ab und wo liegt es: ``GET /api/read/v1/expiring`` (seit 0.8.0; docs/plan-0.8.md, Teil 6).

Es gelten die Regeln der Seite Warnungen und von ``HaStock`` (``summary.stocked``): „heute" in
``STOWLY_TIMEZONE``, die Vorlaufzeit je Produkt (sonst ``warn_days`` des Haushalts), abgelaufen ab dem Tag
nach dem MHD. Packungen ohne MHD laufen nicht ab und fehlen hier.

* **Auswahl:** Ohne ``days`` was bald abläuft (``soon``), genau wie die Seite Warnungen; mit ``days`` alles,
  was in 0 bis ``days`` Tagen abläuft, auch über die Vorlaufzeit hinaus (``ok``). ``expired`` nimmt
  Abgelaufenes dazu (``include``), lässt es weg (``exclude``) oder zeigt nur das (``only``; ``days`` zählt
  dann nicht).
* **Zone:** eine Kennung (eine gelöschte führt zu ihrem Ziel) oder ein Name (alle lebenden Zonen dieses
  Namens). Unbekanntes ergibt 400.
* **Ein Eintrag** je Produkt, MHD und Zone, mit ``name`` und ``label`` fertig zum Anzeigen (für das Widget
  ``customapi`` von Homepage) und den Packungs-IDs in FIFO-Reihenfolge. Sortiert nach MHD, Name und der
  Reihenfolge der Zonen, höchstens ``READ_EXPIRING_MAX``; die Zahlen oben zählen alles, auch jenseits der
  Kürzung.
"""

import math
import sqlite3
import unicodedata
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from stowly import localtime, stocklist, summary, texts
from stowly.contract import ids
from stowly.contract.api import READ_EXPIRING_MAX, ErrorCode, ReadExpiredFilter
from stowly.contract.mhd import days_until, fifo_key
from stowly.contract.timeutil import format_timestamp
from stowly.errors import ApiError

SEPARATOR = " · "
UNKNOWN_ZONE_ID = "Eine Zone mit dieser Kennung gibt es nicht."
ZONE_GONE = "Diese Zone ist gelöscht, und ihre Packungen sind in keine andere Zone gegangen."


def no_zone_named(name: str) -> str:
    return f"Eine Zone namens „{name.strip()}“ gibt es nicht."


def _invalid_zone(message: str) -> ApiError:
    problem = {"loc": ["query", "zone"], "msg": message, "type": "value_error"}
    return ApiError(400, ErrorCode.INVALID_REQUEST, message, {"errors": [problem]})


def zone_key(name: str) -> str:
    """Vergleichsform eines Zonennamens: NFC, ohne Leerraum am Rand, ohne Unterschied zwischen Groß und
    Klein (``casefold``)."""
    return unicodedata.normalize("NFC", name).strip().casefold()


def zone_filter(zone: str | None, zones: Mapping[str, sqlite3.Row]) -> set[str] | None:
    """Die Zonen, deren Packungen gelten; ``None`` = alle. 400 bei einer unbekannten Kennung, einer gelöschten
    ohne Ziel oder einem Namen ohne lebende Zone."""
    if zone is None:
        return None
    candidate = zone.strip().lower()
    if ids.is_uuid(candidate):
        if candidate not in zones:
            raise _invalid_zone(UNKNOWN_ZONE_ID)
        target = stocklist.target_zone(candidate, zones)
        if target is None or zones[target]["deleted_at"] is not None:
            raise _invalid_zone(ZONE_GONE)
        return {target}
    key = zone_key(zone)
    found = {
        zone_id
        for zone_id, row in zones.items()
        if row["deleted_at"] is None and zone_key(row["name"]) == key
    }
    if not found:
        raise _invalid_zone(no_zone_named(zone))
    return found


def _rounded(value: float) -> int:
    """Kaufmännisch gerundet wie ``Math.round`` in der App (nicht wie ``round``, das zur geraden Zahl rundet)."""
    return math.floor(value + 0.5)


def span(days: int) -> str:
    """Betrag eines Abstands in Worten, im Dativ, wie ``span`` in der App (web/src/ui/format.ts)."""
    if days < 60:
        return f"{days} Tagen"
    if days < 730:
        return f"etwa {_rounded(days / 30.44)} Monaten"
    return f"etwa {_rounded(days / 365.25)} Jahren"


def when(days: int) -> str:
    """„heute", „morgen", „in 3 Tagen", „seit gestern abgelaufen", „seit 2 Tagen abgelaufen"."""
    if days == 0:
        return "heute"
    if days == 1:
        return "morgen"
    if days == -1:
        return "seit gestern abgelaufen"
    if days < 0:
        return f"seit {span(-days)} abgelaufen"
    return f"in {span(days)}"


def _wanted(package: summary.Stocked, today: str, days: int | None, expired: ReadExpiredFilter) -> bool:
    if package.state == "expired":
        return expired is not ReadExpiredFilter.EXCLUDE
    if expired is ReadExpiredFilter.ONLY or package.state not in ("ok", "soon"):
        return False
    if days is None:
        return package.state == "soon"
    left = days_until(package.best_before, today)
    return left is not None and left <= days


def zone_order(zone_id: str, zones: Mapping[str, sqlite3.Row]) -> tuple[bool, int, str, str]:
    """Wie ``HaStock`` und die Statistik: nach der Reihenfolge der Zonen, dann Name, dann Kennung."""
    row = zones.get(zone_id)
    if row is None:
        return (True, 0, "", zone_id)
    return (False, int(row["sort"]), str(row["name"]), zone_id)


def zones_of(con: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    return {row["id"]: row for row in con.execute("SELECT id, name, sort, deleted_at, moved_to FROM zones")}


def build(
    con: sqlite3.Connection,
    tz: Any,
    timezone: str,
    now: datetime,
    *,
    days: int | None,
    expired: ReadExpiredFilter,
    zone: str | None,
    recalled: int = 0,
) -> dict[str, Any]:
    """``ReadExpiring`` zum Zeitpunkt ``now``; ``recalled`` sind die Packungen mit offenem Rückruf-Hinweis im
    ganzen Bestand (``recalls.RecallService.open_packages``), unabhängig von der Auswahl."""
    zones = zones_of(con)
    wanted_zones = zone_filter(zone, zones)
    today = localtime.today(now, tz).isoformat()
    products = {row["id"]: row for row in con.execute("SELECT id, brand, quantity FROM products")}

    groups: dict[tuple[str, str, str], list[summary.Stocked]] = {}
    for package in summary.stocked(con, today):
        if package.best_before is None or not _wanted(package, today, days, expired):
            continue
        zone_id = stocklist.target_zone(package.zone_id, zones) or package.zone_id
        if wanted_zones is not None and zone_id not in wanted_zones:
            continue
        groups.setdefault((package.product_id, package.best_before, zone_id), []).append(package)

    def order(key: tuple[str, str, str]) -> tuple[Any, ...]:
        product_id, best_before, zone_id = key
        return (best_before, texts.sort_name(groups[key][0].name), zone_order(zone_id, zones), product_id)

    counts = {"expired": 0, "soon": 0, "ok": 0}
    items: list[dict[str, Any]] = []
    for key in sorted(groups, key=order):
        product_id, best_before, zone_id = key
        packages = sorted(groups[key], key=fifo_key)
        first = packages[0]
        counts[first.state] += len(packages)
        if len(items) >= READ_EXPIRING_MAX:
            continue
        left = days_until(best_before, today)
        assert left is not None
        zone_row = zones.get(zone_id)
        zone_name = stocklist.NO_ZONE if zone_row is None else str(zone_row["name"])
        product = products.get(product_id)
        items.append(
            {
                "name": texts.counted(len(packages)) + first.name,
                "label": f"{zone_name}{SEPARATOR}{when(left)}",
                "product_id": product_id,
                "product": first.name,
                "brand": "" if product is None else product["brand"],
                "quantity": "" if product is None else product["quantity"],
                "count": len(packages),
                "best_before": best_before,
                "days": left,
                "state": first.state,
                "zone_id": zone_id,
                "zone": zone_name,
                "packages": [package.id for package in packages],
            }
        )
    return {
        "today": today,
        "timezone": timezone,
        **counts,
        "count": len(groups),
        "truncated": len(groups) > READ_EXPIRING_MAX,
        "recalled": recalled,
        "updated_at": format_timestamp(now),
        "items": items,
    }
