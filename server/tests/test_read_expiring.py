"""``GET /api/read/v1/expiring``: Was läuft ab und wo liegt es (seit 0.8.0; docs/plan-0.8.md, Teil 6;
stowly/expiring.py).

Die Serveruhr steht am 14.11.2026 um 13:00 in Berlin. Im Vorrat liegen, je mit Zone und MHD (Vorlaufzeit des
Haushalts 14 Tage):

* Käse (Kühlschrank, vor 2 Tagen), Brot (Vorrat, gestern): abgelaufen
* Quark (Kühlschrank, heute), Butter (Keller, morgen), Joghurt (Keller 1, Kühlschrank 2, in 3 Tagen): bald
* Milch (Vorrat, in 5 Tagen, eigene Vorlaufzeit 2 Tage) und Senf (Vorrat, in 30 Tagen): in Ordnung
* Reis ohne MHD: läuft nie ab
"""

import dataclasses
import unicodedata
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from support import EAN_A, Device, ServerClock

from stowly import db, expiring, stocklist, summary
from stowly.api import read as read_api
from stowly.app import create_app
from stowly.contract import ids
from stowly.contract.api import HaStock, HaSummary, ReadExpiring

EXPIRING = "/api/read/v1/expiring"
NOW = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)  # 13:00 in Berlin, in Auckland schon der 15.11.
STAMP = "2026-11-14T12:00:00.000Z"


@pytest.fixture
def read_clock(monkeypatch) -> ServerClock:
    server_clock = ServerClock(NOW)
    monkeypatch.setattr(read_api, "server_now", server_clock.now)
    return server_clock


@dataclasses.dataclass
class Shop:
    client: TestClient
    device: Device
    secret: str
    zones: dict[str, str]
    products: dict[str, str]
    packages: dict[str, list[str]]

    def zone(self, name: str, sort: int) -> str:
        zone_id = ids.new_uuid()
        self.sync(self.device.cmd("zone.create", zone_id=zone_id, name=name, sort=sort))
        return zone_id

    def sync(self, *commands: dict) -> None:
        results = self.device.sync(list(commands))["results"]
        assert all(result["status"] == "applied" for result in results), results

    def put(self, name: str, zone: str, *best_before: str | None, **product) -> str:
        """Ein Produkt (oder ein weiteres Mal dasselbe) mit je einer Packung je MHD in einer Zone."""
        commands = []
        if name not in self.products:
            product_id, create = self.device.product(name, **product)
            self.products[name] = product_id
            commands.append(create)
        for day in best_before:
            package_id, store = self.device.package(
                self.products[name], best_before=day, zone_id=self.zones[zone]
            )
            self.packages.setdefault(name, []).append(package_id)
            commands.append(store)
        self.sync(*commands)
        return self.products[name]

    def read(self, **params) -> dict:
        response = self.client.get(
            EXPIRING, params=params, headers={"Authorization": f"Bearer {self.secret}"}
        )
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        ReadExpiring.model_validate(response.json())
        return response.json()

    def refused(self, **params) -> dict:
        response = self.client.get(
            EXPIRING, params=params, headers={"Authorization": f"Bearer {self.secret}"}
        )
        assert response.status_code == 400, response.text
        assert response.headers["cache-control"] == "no-store"
        error = response.json()["error"]
        assert error["code"] == "invalid_request"
        assert error["details"]["errors"][0]["loc"] == ["query", "zone"]
        return error


def make_shop(client: TestClient, clock: ServerClock) -> Shop:
    device = Device(client, "Handy", clock=clock)
    device.sync()
    response = client.post(
        "/api/read-tokens", json={"name": "Homepage", "kind": "api"}, headers=device.headers
    )
    assert response.status_code == 201, response.text
    shop = Shop(client, device, response.json()["secret"], {}, {}, {})
    shop.zones["Vorrat"] = device.zone_id
    shop.zones["Keller"] = shop.zone("Keller", 1)
    shop.zones["Kühlschrank"] = shop.zone("Kühlschrank", 2)
    return shop


@pytest.fixture
def shop(client, clock, read_clock) -> Shop:
    shop = make_shop(client, clock)
    shop.put("Käse", "Kühlschrank", "2026-11-12")
    shop.put("Brot", "Vorrat", "2026-11-13")
    shop.put("Quark", "Kühlschrank", "2026-11-14")
    shop.put("Butter", "Keller", "2026-11-15")
    shop.put("Joghurt", "Kühlschrank", "2026-11-17", brand="Weide", quantity="500 g")
    clock.advance(60)
    shop.put("Joghurt", "Keller", "2026-11-17")
    shop.put("Joghurt", "Kühlschrank", "2026-11-17")
    shop.put("Milch", "Vorrat", "2026-11-19", warn_days=2)
    shop.put("Senf", "Vorrat", "2026-12-14")
    shop.put("Reis", "Vorrat", None)
    return shop


def entries(answer: dict) -> list[tuple[str, str]]:
    return [(item["name"], item["label"]) for item in answer["items"]]


# --- Auswahl ------------------------------------------------------------------------------------


def test_without_days_it_is_the_warnings_page(shop):
    answer = shop.read()
    assert entries(answer) == [
        ("Käse", "Kühlschrank · seit 2 Tagen abgelaufen"),
        ("Brot", "Vorrat · seit gestern abgelaufen"),
        ("Quark", "Kühlschrank · heute"),
        ("Butter", "Keller · morgen"),
        ("Joghurt", "Keller · in 3 Tagen"),
        ("2× Joghurt", "Kühlschrank · in 3 Tagen"),
    ]
    assert {
        key: answer[key] for key in ("today", "timezone", "expired", "soon", "ok", "count", "truncated")
    } == {
        "today": "2026-11-14",
        "timezone": "Europe/Berlin",
        "expired": 2,
        "soon": 5,
        "ok": 0,
        "count": 6,
        "truncated": False,
    }
    assert answer["updated_at"] == STAMP
    yoghurt = answer["items"][5]
    assert yoghurt == {
        "name": "2× Joghurt",
        "label": "Kühlschrank · in 3 Tagen",
        "product_id": shop.products["Joghurt"],
        "product": "Joghurt",
        "brand": "Weide",
        "quantity": "500 g",
        "count": 2,
        "best_before": "2026-11-17",
        "days": 3,
        "state": "soon",
        "zone_id": shop.zones["Kühlschrank"],
        "zone": "Kühlschrank",
        # Älteste zuerst (FIFO): die eine Minute früher eingelagerte, dann die neue.
        "packages": [shop.packages["Joghurt"][0], shop.packages["Joghurt"][2]],
    }
    assert [item["state"] for item in answer["items"]] == ["expired"] * 2 + ["soon"] * 4
    assert [item["days"] for item in answer["items"]] == [-2, -1, 0, 1, 3, 3]
    assert answer["items"][0]["brand"] == answer["items"][0]["quantity"] == ""


@pytest.mark.parametrize(
    ("params", "expected", "counts"),
    [
        ({}, ["Käse", "Brot", "Quark", "Butter", "Joghurt", "2× Joghurt"], (2, 5, 0)),
        ({"expired": "exclude"}, ["Quark", "Butter", "Joghurt", "2× Joghurt"], (0, 5, 0)),
        ({"expired": "only"}, ["Käse", "Brot"], (2, 0, 0)),
        ({"days": 0}, ["Käse", "Brot", "Quark"], (2, 1, 0)),
        ({"days": 0, "expired": "exclude"}, ["Quark"], (0, 1, 0)),
        ({"days": 0, "expired": "only"}, ["Käse", "Brot"], (2, 0, 0)),
        ({"days": 1, "expired": "exclude"}, ["Quark", "Butter"], (0, 2, 0)),
        ({"days": 5, "expired": "exclude"}, ["Quark", "Butter", "Joghurt", "2× Joghurt", "Milch"], (0, 5, 1)),
        ({"days": 5}, ["Käse", "Brot", "Quark", "Butter", "Joghurt", "2× Joghurt", "Milch"], (2, 5, 1)),
        (
            {"days": 30, "expired": "exclude"},
            ["Quark", "Butter", "Joghurt", "2× Joghurt", "Milch", "Senf"],
            (0, 5, 2),
        ),
        ({"days": 3650, "expired": "only"}, ["Käse", "Brot"], (2, 0, 0)),
    ],
)
def test_every_combination_of_days_and_expired(shop, params, expected, counts):
    answer = shop.read(**params)
    assert [item["name"] for item in answer["items"]] == expected
    assert (answer["expired"], answer["soon"], answer["ok"]) == counts
    assert answer["count"] == len(expected)


def test_ok_only_beyond_the_lead_time_of_the_product(shop):
    answer = shop.read(days=30, expired="exclude")
    states = {item["name"]: (item["state"], item["label"]) for item in answer["items"]}
    assert states["Milch"] == ("ok", "Vorrat · in 5 Tagen")  # eigene Vorlaufzeit 2 Tage
    assert states["Senf"] == ("ok", "Vorrat · in 30 Tagen")


def test_the_same_stages_as_the_sensor_and_the_stock_list(shop):
    con = db.connect(shop.client.app.state.settings.database_path)
    try:
        tz = shop.client.app.state.settings.tz
        sensor = HaSummary.model_validate(summary.build(con, tz, NOW))
        stock = HaStock.model_validate(stocklist.build(con, tz, NOW))
    finally:
        con.close()
    answer = shop.read()
    assert (answer["soon"], answer["expired"]) == (sensor.state, sensor.expired)
    staged = {
        (product.name, product.best_before): product.state
        for zone in stock.zones
        for product in zone.products
    }
    for item in shop.read(days=3650)["items"]:
        if (item["product"], item["best_before"]) in staged:
            assert staged[(item["product"], item["best_before"])] == item["state"]


def test_a_placeholder_is_named_by_its_barcode(client, clock, read_clock):
    shop = make_shop(client, clock)
    shop.put("", "Vorrat", "2026-11-16", "2026-11-16", barcodes=[EAN_A])
    (item,) = shop.read()["items"]
    assert (item["name"], item["product"], item["label"]) == (f"2× {EAN_A}", EAN_A, "Vorrat · in 2 Tagen")


def test_far_away_days_are_named_like_the_app(client, clock, read_clock):
    shop = make_shop(client, clock)
    shop.put("Honig", "Vorrat", "2027-03-26")  # 132 Tage
    shop.put("Salz", "Vorrat", "2029-05-03")  # etwa 900 Tage
    shop.put("Mehl", "Keller", "2026-08-16")  # vor 90 Tagen
    labels = [item["label"] for item in shop.read(days=3650)["items"]]
    assert labels == [
        "Keller · seit etwa 3 Monaten abgelaufen",
        "Vorrat · in etwa 4 Monaten",
        "Vorrat · in etwa 2 Jahren",
    ]
    assert [expiring.when(days) for days in (0, 1, 2, 59, 60, -1, -2, -59)] == [
        "heute",
        "morgen",
        "in 2 Tagen",
        "in 59 Tagen",
        "in etwa 2 Monaten",
        "seit gestern abgelaufen",
        "seit 2 Tagen abgelaufen",
        "seit 59 Tagen abgelaufen",
    ]


def test_sorted_by_date_then_name_then_the_order_of_the_zones(client, clock, read_clock):
    shop = make_shop(client, clock)
    shop.zones["Garage"] = shop.zone("Garage", 0)  # gleiche Stelle wie der Vorrat: dann nach Name
    shop.put("zwieback", "Vorrat", "2026-11-16")
    shop.put("Apfel", "Kühlschrank", "2026-11-16")
    shop.put("Apfel", "Keller", "2026-11-16")
    shop.put("Apfel", "Vorrat", "2026-11-16")
    shop.put("Apfel", "Garage", "2026-11-16")
    shop.put("Birne", "Keller", "2026-11-15")
    assert entries(shop.read()) == [
        ("Birne", "Keller · morgen"),
        ("Apfel", "Garage · in 2 Tagen"),
        ("Apfel", "Vorrat · in 2 Tagen"),
        ("Apfel", "Keller · in 2 Tagen"),
        ("Apfel", "Kühlschrank · in 2 Tagen"),
        ("zwieback", "Vorrat · in 2 Tagen"),
    ]


# --- Zone ---------------------------------------------------------------------------------------


def test_one_zone_by_its_id(shop):
    answer = shop.read(zone=shop.zones["Keller"])
    assert entries(answer) == [("Butter", "Keller · morgen"), ("Joghurt", "Keller · in 3 Tagen")]
    assert (answer["soon"], answer["expired"], answer["count"]) == (2, 0, 2)
    assert entries(shop.read(zone=shop.zones["Keller"].upper())) == entries(answer)


def test_a_deleted_zone_leads_to_its_target_over_several_steps(shop):
    first, second = shop.zone("Regal", 5), shop.zone("Schrank", 6)
    shop.put("Tee", "Keller", "2026-11-16")
    shop.zones["Regal"] = first
    shop.put("Kaffee", "Regal", "2026-11-16")
    shop.sync(shop.device.cmd("zone.delete", zone_id=first, move_to=second))
    shop.sync(shop.device.cmd("zone.delete", zone_id=second, move_to=shop.zones["Keller"]))
    by_old_id = shop.read(zone=first)
    assert entries(by_old_id) == entries(shop.read(zone=shop.zones["Keller"]))
    assert ("Kaffee", "Keller · in 2 Tagen") in entries(by_old_id)


def test_an_unknown_zone_is_400(shop):
    assert shop.refused(zone=ids.new_uuid())["message"] == expiring.UNKNOWN_ZONE_ID
    error = shop.refused(zone="Dachboden")
    assert error["message"] == "Eine Zone namens „Dachboden“ gibt es nicht."
    # Gelöscht, und es gibt kein Ziel (das kommt nur in einer kaputten Datenbank vor).
    lost = shop.zone("Verloren", 7)
    con = db.connect(shop.client.app.state.settings.database_path)
    try:
        with db.transaction(con):
            con.execute("UPDATE zones SET deleted_at = ?, moved_to = NULL WHERE id = ?", (STAMP, lost))
    finally:
        con.close()
    assert shop.refused(zone=lost)["message"] == expiring.ZONE_GONE
    assert shop.refused(zone="Verloren")["message"] == "Eine Zone namens „Verloren“ gibt es nicht."


def test_a_name_counts_every_living_zone_of_that_name(shop):
    """Zwei lebende Zonen „Keller“ und „KELLER“ zählen zusammen; eine gelöschte „keller“ nicht, auch nicht die
    Zone, in die ihre Packungen gingen."""
    upper = shop.zone("KELLER", 3)
    shop.zones["KELLER"] = upper
    shop.put("Wein", "KELLER", "2026-11-16")
    gone = shop.zone("keller", 4)
    shop.zones["keller"] = gone
    shop.put("Saft", "keller", "2026-11-16")
    shop.sync(shop.device.cmd("zone.delete", zone_id=gone, move_to=shop.zones["Vorrat"]))
    expected = [
        ("Butter", "Keller · morgen"),
        ("Wein", "KELLER · in 2 Tagen"),
        ("Joghurt", "Keller · in 3 Tagen"),
    ]
    for name in ("Keller", " keller ", "KELLER", "kEllEr"):
        assert entries(shop.read(zone=name)) == expected, name
    assert ("Saft", "Vorrat · in 2 Tagen") in entries(shop.read(zone="Vorrat"))


def test_a_name_is_compared_after_nfc(shop):
    decomposed = unicodedata.normalize("NFD", "kühlschrank")
    assert decomposed != "kühlschrank"
    assert [name for name, _label in entries(shop.read(zone=decomposed))] == ["Käse", "Quark", "2× Joghurt"]


# --- Grenzen und Zeit ---------------------------------------------------------------------------


def test_truncated_after_the_limit_and_the_numbers_count_everything(shop, monkeypatch):
    monkeypatch.setattr(expiring, "READ_EXPIRING_MAX", 2)
    answer = shop.read(days=30)
    assert entries(answer) == [
        ("Käse", "Kühlschrank · seit 2 Tagen abgelaufen"),
        ("Brot", "Vorrat · seit gestern abgelaufen"),
    ]
    assert (answer["truncated"], answer["count"]) == (True, 8)
    assert (answer["expired"], answer["soon"], answer["ok"]) == (2, 5, 2)
    exact = shop.read(expired="only")
    assert (exact["truncated"], exact["count"]) == (False, 2)


def test_today_is_the_day_in_the_time_zone_of_the_server(settings, clock, read_clock):
    """In Auckland ist am 14.11. um 12:00 UTC schon der 15.11.: Was am 14. ablief, ist dort gestern."""
    auckland = dataclasses.replace(settings, timezone="Pacific/Auckland")
    with TestClient(create_app(auckland)) as client:
        shop = make_shop(client, clock)
        shop.put("Sahne", "Kühlschrank", "2026-11-14")
        shop.put("Eier", "Kühlschrank", "2026-11-15")
        answer = shop.read()
    assert (answer["today"], answer["timezone"]) == ("2026-11-15", "Pacific/Auckland")
    assert entries(answer) == [
        ("Sahne", "Kühlschrank · seit gestern abgelaufen"),
        ("Eier", "Kühlschrank · heute"),
    ]
    assert [item["state"] for item in answer["items"]] == ["expired", "soon"]
    # Eine Minute vor Mitternacht in Auckland (10:59 UTC) ist dort noch der 14.
    read_clock.advance(minutes=-61)
    with TestClient(create_app(auckland)) as client:
        shop.client = client
        before = shop.read()
    assert before["today"] == "2026-11-14"
    assert entries(before) == [("Sahne", "Kühlschrank · heute"), ("Eier", "Kühlschrank · morgen")]


def test_without_stock_everything_is_zero(client, clock, read_clock):
    shop = make_shop(client, clock)
    answer = shop.read()
    assert answer == {
        "today": "2026-11-14",
        "timezone": "Europe/Berlin",
        "expired": 0,
        "soon": 0,
        "ok": 0,
        "recalled": 0,
        "count": 0,
        "truncated": False,
        "updated_at": STAMP,
        "items": [],
    }


@pytest.mark.parametrize(
    "params",
    [{"days": -1}, {"days": 3651}, {"days": "bald"}, {"expired": "auch"}, {"zone": ""}, {"zone": "x" * 61}],
)
def test_what_the_contract_refuses_is_422(shop, params):
    response = shop.client.get(EXPIRING, params=params, headers={"Authorization": f"Bearer {shop.secret}"})
    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_request")
    assert response.headers["cache-control"] == "no-store"
