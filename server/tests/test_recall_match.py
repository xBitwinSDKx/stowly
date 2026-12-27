"""Welche Meldung zu welcher Packung passt (stowly/recallmatch.py; docs/integrationen.md, 15.3).

Jede Regel mit einem Treffer und einem knappen Nicht-Treffer. Marken und Meldungen sind erfunden.
"""

import tracemalloc

import pytest
from portal_fake import entry, feed
from support import EAN_A, EAN_B

from stowly import recallfeed, recallmatch
from stowly.recallmatch import Index, Package, Product

DAY = "2027-11-12"
# Kennt Stowly nur den Monat, steht dessen letzter Tag an der Packung.
MONTH_ONLY = "2027-11-30"


def product(name: str = "Haferflocken", brand: str = "Musterhof", *barcodes: str) -> Product:
    return Product("p", name, brand, barcodes)


def reports(*entries: str) -> list[recallfeed.Report]:
    return [report for report in recallfeed.read(feed(*entries)) if "Belangloses" not in report.title]


def compare(item: Product, best_before: str | None, *entries: str) -> list[str]:
    """Stufe und Grund der Hinweise zu einer Packung mit diesem MHD, etwa ``["check/name"]``."""
    found = Index(reports(*entries)).compare({item.id: item}, [Package("A", item.id, best_before)])
    return [f"{match.level}/{match.basis}" for match in found]


# --- Barcode ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kept", "best_before", "expected"),
    [
        # „Rückruf“: Barcode und MHD stehen in der Meldung.
        ("12.11.2027", DAY, ["recall/barcode"]),
        ("10.11.2027 bis 12.11.2027", DAY, ["recall/barcode"]),
        ("alle MHD", DAY, ["recall/barcode"]),
        # „Rückruf prüfen“: Das MHD fehlt auf einer Seite oder ist nur ein Monat.
        ("11/2027", DAY, ["check/barcode"]),
        ("12.11.2027", MONTH_ONLY, ["check/barcode"]),
        ("10.11.2027 bis 12.11.2027", MONTH_ONLY, ["check/barcode"]),
        ("", DAY, ["check/barcode"]),
        ("siehe Verpackung", DAY, ["check/barcode"]),
        ("12.11.2027", None, ["check/barcode"]),
        ("alle MHD", None, ["check/barcode"]),
        ("", None, ["check/barcode"]),
        # Ein anderes MHD ist kein Hinweis.
        ("11.11.2027, 13.11.2027", DAY, []),
        ("13.11.2027 bis 20.11.2027", DAY, []),
        ("12/2027", DAY, []),
        ("12.10.2027", MONTH_ONLY, []),
        ("01.12.2027 bis 05.12.2027", MONTH_ONLY, []),
    ],
)
def test_the_barcode_stands_in_the_report(kept, best_before, expected):
    item = product("Etwas anderes", "", EAN_B, EAN_A)
    assert compare(item, best_before, entry(kept=kept, product=f"EAN {EAN_A}")) == expected


def test_a_report_with_the_barcode_does_not_match_by_name_as_well():
    item = product("Haferflocken", "Musterhof", EAN_A)
    assert compare(item, DAY, entry(product=f"EAN {EAN_A}")) == ["recall/barcode"]
    assert compare(item, DAY, entry(kept="11/2027", product=f"EAN {EAN_A}")) == ["check/barcode"]


def test_a_report_with_another_barcode_still_matches_by_name():
    """Die Meldungen nennen oft nur einen von mehreren Barcodes, etwa den der großen Packung."""
    item = product("Haferflocken", "Musterhof", EAN_A)
    assert compare(item, DAY, entry(product=f"EAN {EAN_B}")) == ["check/name"]


def test_a_doubtful_date_is_enough_for_the_name_but_never_for_a_recall():
    """Mit dem Barcode heißt es dann bei jedem MHD „Rückruf prüfen“. Alle anderen Produkte findet nur der Name, und
    ohne ein MHD fände er nichts."""
    notice = entry(kept="10.11.2026 - 20.11.2026, Lieferung an Beispielhandel", product=f"EAN {EAN_A}")
    for best_before in ("2026-11-15", DAY):
        assert compare(product("Haferflocken", "Musterhof", EAN_A), best_before, notice) == ["check/barcode"]
    for codes in ((), (EAN_B,)):
        item = product("Haferflocken", "Musterhof", *codes)
        assert compare(item, "2026-11-15", notice) == ["check/name"]
        assert compare(item, DAY, notice) == []


@pytest.mark.parametrize("brand", ["", "Musterhof"])
def test_a_product_without_a_name_matches_only_by_its_barcode(brand):
    item = product("", brand, EAN_A)
    assert compare(item, DAY, entry(product=f"EAN {EAN_A}")) == ["recall/barcode"]
    assert compare(item, DAY, entry()) == []


# --- Name ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "brand", "title", "hit"),
    [
        # Die Marke und ein Wort des Namens. Die Marke allein nicht, das Wort allein auch nicht.
        ("Haferflocken", "Musterhof", "Musterhof Haferflocken", True),
        ("Haferflocken zart und kernig gemischt", "Musterhof", "Musterhof Haferflocken", True),
        ("Apfelmus", "Musterhof", "Musterhof Haferflocken", False),
        ("Haferflocken", "Beispielkost", "Musterhof Haferflocken", False),
        # Ohne die Marke zwei Worte und 60 % des Namens.
        ("Dinkel Honig Kekse", "Beispielkost", "Musterhof Dinkel Kekse", True),
        ("Dinkel Honig Kekse gebacken", "Beispielkost", "Musterhof Dinkel Kekse", False),
        # Kennt Stowly keine Marke, alle Worte.
        ("Haferflocken", "", "Musterhof Haferflocken", True),
        ("Dinkel Kekse", "", "Musterhof Dinkel Kekse", True),
        ("Dinkel Honig Kekse", "", "Musterhof Dinkel Kekse", False),
        # Heißt das Produkt nur wie seine Marken, stehen sie alle in der Meldung.
        ("Musterhof", "Musterhof", "Musterhof Haferflocken", True),
        ("Musterhof Beispielkost", "Musterhof, Beispielkost", "Musterhof Haferflocken", False),
    ],
)
def test_the_name_fits(name, brand, title, hit):
    found = compare(product(name, brand), DAY, entry(title, manufacturer=""))
    assert found == (["check/name"] if hit else [])


@pytest.mark.parametrize(
    ("name", "title", "hit"),
    [
        # Beugung, Groß und klein, Umlaute, ß.
        ("Zarte Haferflocke", "ZARTER HAFERFLOCKEN", True),
        ("Möhrenpürees", "Mohrenpuree", True),
        ("Haselnuss", "Haselnüsse", True),
        ("Weißkohl", "Weisskohl", True),
        # Zusammengesetzt und getrennt geschrieben, in beide Richtungen.
        ("Rahmspinat", "Spinat", True),
        ("Spinat", "Rahmspinat", True),
        ("Dinkel Waffeln", "Dinkelwaffeln", True),
        ("Dinkelwaffeln", "Dinkel-Waffeln", True),
        ("Haferbrei", "Hafer Brei", True),
        # Kurze Worte nur ganz: „Reis“ steckt in „Milchreis“, „Eis“ in „Reis“.
        ("Reis", "Milchreis", False),
        ("Eis", "Reis", False),
        # Mengen, Zahlen und Füllworte belegen nichts und fehlen auch nicht.
        ("Bio Haferflocken 500 g, Packung mit 2 Beuteln", "Haferflocken", True),
        ("Bio 500 g", "Bio Beutel 500 g", False),
        ("Kekse 1,5 kg", "Kekse", True),
        ("Kekse 500g", "Kekse", True),
        ("Kekse 2x500g", "Kekse", True),
        ("Kekse 6 x 0,5 kg", "Kekse", True),
        ("Kekse 10er", "Kekse", True),
        ("Kekse 10 Stk.", "Kekse", True),
        ("Limonade 0,5 Ltr", "Limonade", True),
        ("Kekse 7up", "Kekse", False),  # Ein Wort mit Ziffer ist keine Menge.
        ("Kekse 4711", "Kekse", True),
    ],
)
def test_how_words_are_compared(name, title, hit):
    """Ohne Marke müssen alle Worte passen: So zeigt jede Zeile, ob diese Worte als gleich gelten."""
    assert compare(product(name, ""), DAY, entry(title, manufacturer="")) == (["check/name"] if hit else [])


def test_the_designation_counts_like_the_title():
    """Manche Meldung nennt im Titel nur die Marke."""
    report = entry("Musterhof ruft zurück", product="Haferflocken, zart")
    assert compare(product("Zarte Haferflocken", "Musterhof"), DAY, report) == ["check/name"]


@pytest.mark.parametrize(
    ("brand", "title", "manufacturer", "hit"),
    [
        ("Musterhof", "Haferflocken", "Musterhof GmbH, Musterstadt", True),
        ("Musterhof GmbH", "Musterhof Haferflocken", "", True),
        ("Muster Hof", "Musterhof Haferflocken", "", True),
        ("Musterhof", "Muster Hof Haferflocken", "", True),
        ("Beispielkost, Musterhof", "Musterhof Haferflocken", "", True),
        ("Muster Hof", "Muster Haferflocken", "", False),
        ("GmbH", "Haferflocken", "Musterhof GmbH", False),
        # Zwei Buchstaben sind eine Marke wie jede andere.
        ("Xy", "Xy Haferflocken", "", True),
        ("Xy!", "Haferflocken", "Xy GmbH", True),
        ("Xy", "Haferflocken", "Musterhof GmbH", False),
        ("X & Y", "X&Y Haferflocken", "", True),
        ("X & Y", "Haferflocken Typ X, Größe Y", "", False),
        # Ein Füllwort belegt keine Marke, ein Buchstabe neben ihrem Namen fehlt oft.
        ("X-Bio", "Bio Haferflocken", "", False),
        ("X-Bio", "X-Bio Haferflocken", "", True),
        ("X-Classic", "XClassic Haferflocken", "", True),
        ("J. Musterhof", "Musterhof Haferflocken", "", True),
        ("Muster's", "Muster Haferflocken", "", True),
    ],
)
def test_how_the_brand_is_compared(brand, title, manufacturer, hit):
    """Auch der Hersteller nennt sie. „Haferflocken“ allein genügt nicht: Der Treffer liegt an der Marke."""
    found = compare(product("Haferflocken", brand), DAY, entry(title, manufacturer=manufacturer))
    assert found == (["check/name"] if hit else [])


@pytest.mark.parametrize(
    ("kept", "best_before", "with_brand", "two_words", "no_brand"),
    [
        ("12.11.2027", DAY, True, True, True),
        ("10.11.2027 bis 15.11.2027", DAY, True, True, False),
        ("11/2027", DAY, True, True, False),
        ("12.11.2027", MONTH_ONLY, True, True, False),
        ("alle MHD", DAY, True, False, False),
        ("13.11.2027", DAY, False, False, False),
        ("", DAY, False, False, False),
        ("12.11.2027", None, False, False, False),
        ("alle MHD", None, False, False, False),
    ],
)
def test_the_less_the_name_proves_the_more_exact_the_date(kept, best_before, with_brand, two_words, no_brand):
    report = entry("Musterhof Dinkel Kekse", kept, manufacturer="")
    found = {
        "with_brand": compare(product("Kekse", "Musterhof"), best_before, report),
        "two_words": compare(product("Dinkel Kekse", "Beispielkost"), best_before, report),
        "no_brand": compare(product("Dinkel Kekse", ""), best_before, report),
    }
    expected = {"with_brand": with_brand, "two_words": two_words, "no_brand": no_brand}
    assert found == {rule: ["check/name"] if hit else [] for rule, hit in expected.items()}


def test_a_long_word_does_not_fill_the_memory():
    """Einzeln abgelegt bräuchten die Enden eines Wortes mit 20 000 Zeichen 200 MB."""
    listed = reports(entry(), entry("Musterhof " + "ab" * 10_000, number=2))
    tracemalloc.start()
    try:
        index = Index(listed)
        assert tracemalloc.get_traced_memory()[1] < 5_000_000
    finally:
        tracemalloc.stop()
    assert len(index.compare({"p": product()}, [Package("A", "p", DAY)])) == 1


# --- Mehrere ---------------------------------------------------------------------------------------


def test_every_report_and_every_package_counts_for_itself():
    oats, cookies = product("Haferflocken", "Musterhof"), Product("k", "Kekse", "Musterhof", (EAN_A,))
    listed = reports(
        entry("Musterhof Haferflocken", "12.11.2027", number=1),
        entry("Musterhof Haferflocken", "alle MHD", number=2),
        entry("Musterhof Kekse", "13.11.2027", product=f"EAN {EAN_A}", number=3),
    )
    packages = [
        Package("A", "p", DAY),
        Package("B", "p", "2027-11-13"),
        Package("C", "k", "2027-11-13"),
        Package("D", "k", DAY),
        Package("E", "p", None),
    ]
    found = Index(listed).compare({"p": oats, "k": cookies}, packages)
    assert sorted((match.package.id, listed.index(match.report), str(match.basis)) for match in found) == [
        ("A", 0, "name"),
        ("A", 1, "name"),
        ("B", 1, "name"),
        ("C", 2, "barcode"),
    ]


def test_names_are_compared_only_where_the_date_fits(monkeypatch):
    """1000 Packungen und 300 Meldungen ergäben 300 000 Vergleiche der Namen; bei verstreuten MHD bleiben wenige.
    Dasselbe Produkt und dieselbe Meldung vergleicht der Server nur einmal, gleich wie viele Packungen es gibt."""
    listed = reports(
        *(
            entry(f"Musterhof Haferflocken Nr. {number}", f"{number % 28 + 1:02d}.11.2027", number=number)
            for number in range(280)
        ),
        *(entry("Musterhof Kekse", "alle MHD", number=500 + number) for number in range(20)),
    )
    assert len(listed) == 300
    products = {str(number): Product(str(number), "Haferflocken", "Musterhof", ()) for number in range(100)}
    packages = [
        Package(f"{number}", str(number % 100), f"2027-11-{number % 100 % 28 + 1:02d}")
        for number in range(1000)
    ]
    compared: list[tuple[int, int]] = []
    alike = recallmatch._alike

    def counted(own, report):
        compared.append((id(own), id(report)))
        return alike(own, report)

    monkeypatch.setattr(recallmatch, "_alike", counted)
    found = Index(listed).compare(products, packages)
    # Je Produkt die 10 Meldungen seines Tages und die 20 für alle MHD.
    assert len(compared) == len(set(compared)) == 100 * (10 + 20)
    assert len(found) == 1000 * 10
