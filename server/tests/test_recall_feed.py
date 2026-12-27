"""Was der Server aus der Liste der Lebensmittelwarnungen liest (stowly/recallfeed.py; docs/integrationen.md,
15.1 und 15.2).

Alle Meldungen sind selbst geschrieben (portal_fake.py); die Schreibweisen des MHD sind die üblichen.
"""

import time
from datetime import UTC, datetime, timedelta, timezone

import pytest
from portal_fake import PUBLISHED, SITE, entry, feed, fillers, rss
from support import EAN_A, EAN_B, EAN_C, EAN_STORE

from stowly import recallfeed
from stowly.recallfeed import EARLIEST, LATEST, MIN_REPORTS, BestBefore, Rejected


def days(*values: str) -> BestBefore:
    return BestBefore(days=frozenset(values))


def months(*values: str) -> BestBefore:
    return BestBefore(months=frozenset(values))


def span(first: str, last: str) -> BestBefore:
    return BestBefore(spans=((first, last),))


NOTHING = BestBefore()
EVERY = BestBefore(every=True)


def best_before(text: str, *, coded: bool = True) -> BestBefore:
    """Was der Server aus dem Feld einer Meldung vom 20.11.2026 liest, wenn sie auch einen Barcode nennt."""
    return recallfeed.best_before(text, "2026-11-20", coded=coded)


# --- MHD -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "12.11.2027",
        "12.11.27",
        "12. 11. 2027",
        "12/11/2027",
        "12-11-2027",
        "2027-11-12",
        "2027/11/12",
        "12. November 2027",
        "12 Nov. 2027",
        "12.Nov.27",
        "MHD: 12.11.2027",
        "mindestens haltbar bis: 12.11.2027",
        "mindestens haltbar bis Ende 12.11.2027",
        "zu verbrauchen bis einschließlich 12.11.2027",
        "zu verbrauchen bis einschl. 12.11.2027",
        "mindestens haltbar bis inklusive 12.11.2027",
        "EXP 12.11.2027",
        "(12.11.2027)",
        "- 12.11.2027",
        "1. 12.11.2027",
        "12.11.2027 und 12.11.27",
    ],
)
def test_one_day_in_every_spelling(text):
    assert best_before(text) == days("2027-11-12")


@pytest.mark.parametrize(
    "text",
    [
        "11/2027",
        "11.2027",
        "11-2027",
        "11/27",
        "November 2027",
        "Nov. 2027",
        "MHD Ende 11/2027",
        "haltbar bis Ende November 2027",
    ],
)
def test_a_month_in_every_spelling(text):
    assert best_before(text) == months("2027-11")


@pytest.mark.parametrize(
    ("text", "month"),
    [("3. März 2027", 3), ("3 Maerz 2027", 3), ("3. MAI 2027", 5), ("3. Sept. 2027", 9), ("3 Dez 27", 12)],
)
def test_names_of_months(text, month):
    assert best_before(text) == days(f"2027-{month:02d}-03")


@pytest.mark.parametrize(
    "text",
    [
        "12.11.2027 bis 15.11.2027",
        "vom 12.11.2027 bis zum 15.11.2027",
        "12.11.2027 bis einschließlich 15.11.2027",
        "12.11.2027 bis einschl. 15.11.2027",
        "12.11.2027 bis inklusive 15.11.2027",
        "12.11.2027 (einschließlich) bis 15.11.2027",
        "12.11.2027 (inkl.) bis 15.11.2027",
        "MHD 12.11.2027 bis MHD 15.11.2027",
        "12.11.2027 - 15.11.2027",
        "12.11.2027–15.11.2027",
        "zwischen 12.11.2027 und 15.11.2027",
        "zwischen dem 12.11.2027 und dem 15.11.2027",
        "12.11.2027\nbis\n15.11.2027",
    ],
)
def test_a_span_of_days(text):
    assert best_before(text) == span("2027-11-12", "2027-11-15")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Ein Zeitraum aus Monaten reicht bis zum letzten Tag.
        ("10/2027 bis 02/2028", span("2027-10-01", "2028-02-29")),
        ("MHD bis einschließlich 15.11.2027", span(EARLIEST, "2027-11-15")),
        ("MHD bis einschl. 15.11.2027", span(EARLIEST, "2027-11-15")),
        ("alle MHD bis zum 15.11.2027", span(EARLIEST, "2027-11-15")),
        ("alle MHD bis 15.11.2027", span(EARLIEST, "2027-11-15")),
        ("Sämtliche Mindesthaltbarkeitsdaten bis Ende 11/2027", span(EARLIEST, "2027-11-30")),
        ("ab MHD 12.11.2027", span("2027-11-12", LATEST)),
        ("MHD ab dem 12.11.2027", span("2027-11-12", LATEST)),
        ("MHD ab: 12.11.2027", span("2027-11-12", LATEST)),
    ],
)
def test_open_spans_and_spans_of_months(text, expected):
    assert best_before(text) == expected


@pytest.mark.parametrize("text", ["MHD bis 11/2027", "Mindesthaltbarkeitsdatum bis Ende November 2027"])
def test_a_date_after_until_may_stand_for_all_before_it(text):
    """„MHD bis 11/2027“ kann dieses eine meinen oder alle davor. Ohne Barcode zählt beides; mit einem wäre jede ältere
    Packung rot."""
    assert best_before(text) == months("2027-11")
    assert best_before(text, coded=False) == BestBefore(
        months=frozenset({"2027-11"}), spans=((EARLIEST, "2027-11-30"),)
    )


@pytest.mark.parametrize("text", ["mindestens haltbar bis 12.11.2027", "MHD bis: 12.11.2027"])
def test_a_date_as_it_stands_on_the_package_is_a_single_one(text):
    assert best_before(text, coded=False) == best_before(text) == days("2027-11-12")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12.11.2027, 13.11.2027 und 20.11.2027", days("2027-11-12", "2027-11-13", "2027-11-20")),
        # Ein Strich am Anfang der Zeile ist ein Aufzählungszeichen, kein „bis“.
        ("- 12.11.2027\n- 15.11.2027", days("2027-11-12", "2027-11-15")),
        ("12.11.2027\n- 15.11.2027", days("2027-11-12", "2027-11-15")),
        ("1. 12.11.2027\n2. 15.11.2027", days("2027-11-12", "2027-11-15")),
        # Verdreht ist es kein Zeitraum.
        ("15.11.2027 - 12.11.2027", days("2027-11-12", "2027-11-15")),
        (
            "12.11.2027 / 12/2027 / 01.01.2028 bis 05.01.2028",
            BestBefore(frozenset({"2027-11-12"}), frozenset({"2027-12"}), (("2028-01-01", "2028-01-05"),)),
        ),
    ],
)
def test_several_dates(text, expected):
    assert best_before(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("alle Mindesthaltbarkeitsdaten", EVERY),
        ("Sämtliche MHD", EVERY),
        ("unabhängig vom MHD", EVERY),
        ("betroffen sind alle Packungen\nverkauft ab 12.11.2026", EVERY),
        # Verkaufs-, Pack- und Liefertage sind keine MHD, auch vor ihrem Stichwort.
        ("alle MHD\nPackdatum: 12.10.2026, 13.10.2026", EVERY),
        ("alle MHD\nLieferdatum: 12.10.2026", EVERY),
        ("alle MHD\nerhältlich bei Beispielhandel seit 12.10.2026", EVERY),
        ("alle MHD\nim Angebot bei Beispielhandel vom 12.10.2026 bis 17.10.2026", EVERY),
        ("alle Packungen\ndie seit dem 12.10.2026 erhältlich waren", EVERY),
        (
            "alle Packungen\ndie seit dem 12.10.2026 in Musterstadt, Testdorf und Neustadt verkauft wurden",
            EVERY,
        ),
        ("alle Packungen\ndie vom 12.10.2026 bis 17.10.2026 verkauft wurden", EVERY),
        ("alle Packungen\ndie vom 12. Oktober 2026 bis zum 17. Oktober 2026 im Angebot waren", EVERY),
        ("alle Packungen\ndie am 12.10.2026, 13.10.2026 und 14.10.2026 verkauft wurden", EVERY),
        ("alle Packungen\ndie am 12.10.2026 abgepackt wurden", EVERY),
        ("alle Packungen\ndie am 12.10.2026 abgefüllt wurden", EVERY),
        # Nennt die Meldung doch ein MHD, gilt nur dieses.
        ("alle Packungen mit MHD 12.11.2027", days("2027-11-12")),
        ("alle Chargen\nMHD 12.11.2027", days("2027-11-12")),
        # Außer „alle MHD“ steht für sich dahinter: Es gilt für eine andere Firma.
        (
            "12.11.2027 (Beispielkost) /\nalle Mindesthaltbarkeitsdaten (Musterhof)",
            BestBefore(frozenset({"2027-11-12"}), every=True),
        ),
        ("12.11.2027 (Beispielkost)\nalle MHD", BestBefore(frozenset({"2027-11-12"}), every=True)),
        (
            "12.11.2027 (Beispielkost)\nalle MHD (Musterhof)\nverkauft ab 12.10.2026",
            BestBefore(frozenset({"2027-11-12"}), every=True),
        ),
        # Davor ist es die Überschrift, und mit einem Zusatz schränkt der es ein.
        ("alle Mindesthaltbarkeitsdaten\nvom 12.11.2027 bis 15.11.2027", span("2027-11-12", "2027-11-15")),
        ("alle MHD\nbis einschließlich 15.11.2027", span(EARLIEST, "2027-11-15")),
        ("alle MHD der Charge 4711\nMHD 12.11.2027", days("2027-11-12")),
        ("MHD 12.11.2027\nalle MHD der Charge 4711", days("2027-11-12")),
        ("Kaufzeitraum: 12.10.2026 bis 20.10.2026\nalle MHD", EVERY),
        # In derselben Zeile schränkt das Verkaufsdatum „alle“ ein, und „MHD“ gehört dann nicht dazu.
        # Kennt die Meldung auch einen Barcode, heißt es dann „Rückruf prüfen“.
        ("alle Packungen, verkauft ab 12.11.2026", NOTHING),
        ("alle MHD, die seit dem 12.11.2026 verkauft wurden", NOTHING),
        ("alle Mindesthaltbarkeitsdaten, seit 12.11.2026 im Handel", NOTHING),
        ("alle MHD (verkauft ab 12.11.2026)", NOTHING),
        ("alle Packungen mit MHD die ab 12.11.2026 verkauft wurden", NOTHING),
        ("alle MHD bis 18.11.2026 (verkauft bei Beispielhandel)", span(EARLIEST, "2026-11-18")),
        ("alle MHD\n18.11.2026, Lieferung an Beispielhandel", EVERY),
        ("vor allem im Norden", NOTHING),
    ],
)
def test_every_date(text, expected):
    assert best_before(text) == expected
    if expected == EVERY:
        assert best_before(text, coded=False).every


@pytest.mark.parametrize(
    "text",
    [
        "alle Packungen, die vom 12.11.2026 bis 15.11.2026 verkauft wurden",
        "alle Packungen, die am 12.11.2026 und 15.11.2026 verkauft wurden",
        "alle Packungen, die bis zum 15.11.2026 verkauft wurden",
        "alle Packungen, die ab dem 12.11.2026 verkauft wurden",
        "alle Packungen, die seitdem 12.11.2026 verkauft wurden",
        "alle MHD (vom 12.11.2026 bis 15.11.2026 verkauft)",
        "alle MHD und Chargen, die seit dem 12.11.2026 verkauft wurden",
        "alle MHD und Chargen, die vom 12.11.2026 bis 15.11.2026 verkauft wurden",
        "verkauft vom 12.11.2026 bis einschließlich 15.11.2026, alle MHD und Chargen",
    ],
)
def test_without_a_barcode_whatever_was_sold_counts_with_every_date(text):
    """Wann die Ware verkauft wurde, sagt nichts darüber, welches MHD auf ihr steht."""
    assert best_before(text, coded=False).every
    assert best_before(text) == NOTHING


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("alle MHD\nim Angebot vom 14.11.2026 bis 21.11.2026", EVERY),
        ("im Angebot vom 14.11.2026 bis 21.11.2026", NOTHING),
        ("im Angebot bei Beispielhandel vom 14.11.2026 bis 21.11.2026", NOTHING),
        ("vom 14.11.2026 bis 21.11.2026 im Angebot", NOTHING),
        ("Packdatum 12.10.2026 – 12.11.2027 (MHD)", NOTHING),
        # Neben einem sicheren MHD zählt sein Ende mit, aber nie alles davor.
        ("MHD 12.11.2027, im Angebot vom 14.11.2026 bis zum 21.11.2026", days("2027-11-12", "2026-11-21")),
    ],
)
def test_a_sale_that_still_runs_on_the_day_of_the_notice(text, expected):
    """Ein Zeitraum neben einem Wort vom Verkauf ist zweifelhaft, wenn er vor der Meldung beginnt. Sonst wären die Tage
    des Angebots rot, und zu jeder anderen Packung käme kein Hinweis."""
    assert best_before(text) == expected
    assert best_before(text, coded=False)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("verkauft vom 12.11.2026 bis 15.11.2026", NOTHING),
        ("Einkauf ab dem 12.11.2026", NOTHING),
        ("Kaufdatum 12.11.2026", NOTHING),
        ("12.11.2026 verkauft", NOTHING),
        ("hergestellt am 12.11.2026, MHD 12.11.2027", days("2027-11-12")),
        ("MHD 12.11.2027, verkauft ab 01.11.2026", days("2027-11-12")),
        ("Verkaufszeitraum:\n12.11.2027", days("2027-11-12")),  # Das Stichwort gilt nur in seiner Zeile.
        ("Verkauf ab 12.10.2026, MHD 12.11.2027", days("2027-11-12")),
        ("Lieferung ab 12.10.2026, MHD 12.11.2027", days("2027-11-12")),
        ("im Angebot ab 12.10.2026, MHD 12.11.2027", days("2027-11-12")),
        ("erhältlich seit 12.10.2026, MHD 12.11.2027", days("2027-11-12")),
        ("hergestellt vom 12.10.2026 bis 17.10.2026, MHD 12.11.2027", days("2027-11-12")),
        ("Packdatum: 12.10.2026 - MHD: 12.11.2027", days("2027-11-12")),
        ("12.11.2027, verkauft ab 12.10.2026", days("2027-11-12")),
        ("12.11.2027 (Lieferung am 12.10.2026)", days("2027-11-12")),
        ("MHD: 12.11.2027, Produktionszeit: ab 12.10.2026 08:00 Uhr", days("2027-11-12")),
        ("MHD: 12.11.2027, Lieferung an Beispielhandel am 12.10.2026", days("2027-11-12")),
        ("MHD 12.11.2027, Verkauf in Musterstadt ab: 12.10.2026", days("2027-11-12")),
        # Ein Stichwort dahinter gilt für alle Daten davor.
        ("12.10.2026, 13.10.2026 (Kaufdatum)", NOTHING),
        ("vom 12.10.2026 bis 17.10.2026 bei Beispielhandel erhältlich", NOTHING),
        ("vom 12.10.2026 bis 17.10.2026 in Verkehr gebracht", NOTHING),
        ("12.11.2026 an Verbraucher abgegeben", NOTHING),
        ("Produktionscharge 12.10.2026", NOTHING),
    ],
)
def test_dates_of_sale_and_production_do_not_count(text, expected):
    assert best_before(text) == expected


@pytest.mark.parametrize(
    "word",
    [
        "Einkaufsdatum",
        "Kaufdatum",
        "Kaufzeitraum",
        "Verkaufszeitraum",
        "Abpackdatum",
        "Packdatum",
        "Verpackungsdatum",
        "Abfülldatum",
        "Legedatum",
        "Produktionsdatum",
        "Herstellungsdatum",
        "Herstellungszeitraum",
        "Lieferdatum",
        "Lieferzeitraum",
        "Vertriebszeitraum",
        "Angebotszeitraum",
        "Aktionszeitraum",
        "Abgabedatum",
    ],
)
def test_words_for_other_dates(word):
    assert best_before(f"{word}: 12.10.2026, MHD: 12.11.2027") == days("2027-11-12")


@pytest.mark.parametrize(
    "text",
    [
        "MHD auf der Verkaufsverpackung: 12.11.2027",
        "MHD / Produktionscharge: 12.11.2027 / L4711",
        "MHD und Produktionszeit: 12.11.2027 10:00",
        "MHD/Packdatum: 12.11.2027",
        "MHD bzw. Lieferdatum: 12.11.2027",
        "Mindesthaltbarkeits- bzw. Verpackungsdatum 12.11.2027",
        "MHD 12.11.2027 (verkauft bei Beispielhandel)",
        "12.11.2027 (Schlachterei Musterhof)",
        "12.11.2027, Lieferant und Hersteller: Musterhof",
    ],
)
def test_words_beside_the_date_do_not_spoil_it(text):
    """Ein verlorenes MHD wiegt schwerer als ein überzähliges. Frische Ware ist am Tag der Meldung oft schon
    abgelaufen: Auch dann gilt es."""
    assert best_before(text) == days("2027-11-12")
    assert best_before(text.replace("2027", "2026")) == days("2026-11-12")


@pytest.mark.parametrize(
    "text",
    [
        "{} (verkauft bei Beispielhandel)",
        "{}, hergestellt in Musterstadt",
        "Lieferung an Beispielhandel: {}",
        "Produktionscharge 4711; {}",
        "alle MHD, die im Handel sind: {}",
    ],
)
def test_after_the_day_of_the_notice_every_date_counts(text):
    """Verkauft und hergestellt ist dann noch nichts. Bis zu ihrem Tag gilt das Stichwort daneben."""
    assert best_before(text.format("21.11.2026")) == days("2026-11-21")
    assert best_before(text.format("12/2026")) == months("2026-12")
    assert best_before(text.format("20.11.2026")) == NOTHING
    assert best_before(text.format("11/2026")) == NOTHING


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("18.11.2026", days("2026-11-18")),
        ("18.11.2026 (gekauft am 12.11.2026)", days("2026-11-18")),
        ("18.11.2026 (MHD)", days("2026-11-18")),
        ("17.11.2026, 18.11.2026, Packdatum: 12.11.2026", days("2026-11-17", "2026-11-18")),
        ("17.11.2026 bis 18.11.2026, Packdatum: 12.11.2026", span("2026-11-17", "2026-11-18")),
        ("Packdatum: 12.11.2026 - MHD: 18.11.2026", days("2026-11-18")),
        ("18.11.2026 MHD, am 12.11.2026 verkauft", days("2026-11-18")),
        ("MHD 18.11.2026, verkauft ab 12.11.2026", days("2026-11-18")),
        ("18.11.2026\nverkauft bei Beispielhandel", days("2026-11-18")),
    ],
)
def test_goods_that_expired_before_the_notice(text, expected):
    """Ein Stichwort hinter dem MHD gehört zum früheren Datum, das noch folgt."""
    assert best_before(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Nach dem Tag der Meldung ist es sicher ein MHD.
        (
            "18.11.2026, 19.11.2026, 22.11.2026 (verkauft bei Beispielhandel)",
            days("2026-11-18", "2026-11-19", "2026-11-22"),
        ),
        (
            "15.11.2026 - 19.11.2026, 22.11.2026, Lieferung an Beispielhandel",
            BestBefore(frozenset({"2026-11-22"}), spans=(("2026-11-15", "2026-11-19"),)),
        ),
        # Jedes MHD hat seine eigene Bemerkung.
        (
            "18.11.2026, Lieferung an Beispielhandel\n19.11.2026, Lieferung an Musterhandel\n22.11.2026",
            days("2026-11-18", "2026-11-19", "2026-11-22"),
        ),
        ("17.11.2026, hergestellt von Musterhof\n18.11.2026", days("2026-11-17", "2026-11-18")),
        ("MHD 18.11.2026, Packdatum 10.11.2026, 19.11.2026", days("2026-11-18", "2026-11-19")),
        # So zählt auch mancher Pack- und Verkaufstag, aber nie alles davor.
        ("12.11.2027 / 12.10.2026 (Packdatum)", days("2027-11-12", "2026-10-12")),
        ("Produktionscharge 12.10.2026 - MHD 12.11.2027", days("2026-10-12", "2027-11-12")),
        ("MHD 22.11.2026\nbis zum 12.11.2026 im Handel", days("2026-11-22", "2026-11-12")),
    ],
)
def test_a_doubtful_date_counts_beside_a_certain_one(text, expected):
    """Fehlte es und wäre doch eines, erführe niemand von seiner Packung."""
    assert best_before(text) == expected
    assert best_before(text, coded=False) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("18.11.2026, Lieferung an Beispielhandel", days("2026-11-18")),
        ("18.11.2026. Verkauft wurde die Ware bei Beispielhandel.", days("2026-11-18")),
        ("vom 15.11.2026 bis 18.11.2026 (abgepackt in Musterstadt)", span("2026-11-15", "2026-11-18")),
        # Ein Zeitraum zählt nach seinem ersten Tag.
        ("15.11.2026 - 25.11.2026, Lieferung an Beispielhandel", span("2026-11-15", "2026-11-25")),
        ("Verkauf in Musterstadt: vom 15.11.2026 bis 25.11.2026", span("2026-11-15", "2026-11-25")),
        ("ab 15.11.2026 bis 25.11.2026, Lieferung an Beispielhandel", span("2026-11-15", "2026-11-25")),
        ("ab dem 12.11.2026 bis 15.11.2026 bei Beispielhandel verkauft", span("2026-11-12", "2026-11-15")),
        ("10/2026 bis 02/2027 (Abfüllung Musterstadt)", span("2026-10-01", "2027-02-28")),
        ("11/2026 (verkauft ab 01.11.2026)", months("2026-11")),
        ("Produktionscharge: 18.11.2026", days("2026-11-18")),
        ("alle Packungen, die seit dem 12.11.2026 verkauft wurden", EVERY),
        ("alle MHD, verkauft ab 12.11.2026", EVERY),
        ("18.11.2026, verkauft in allen Filialen", BestBefore(frozenset({"2026-11-18"}), every=True)),
        # Sicher Verkaufs- und Packtage bleiben es.
        ("Packdatum: 12.11.2026", NOTHING),
        ("verkauft vom 12.11.2026 bis 15.11.2026", NOTHING),
        ("Verkaufszeitraum ab: 12.11.2026", NOTHING),
        ("Verkaufszeitraum von: 12.11.2026 bis: 15.11.2026", NOTHING),
        ("seit 12.11.2026 im Handel", NOTHING),
        ("ab 12.11.2026 bei Beispielhandel verkauft", NOTHING),
    ],
)
def test_without_a_barcode_a_doubtful_date_counts_alone(text, expected):
    """Mit einem heißt es ohne MHD „Rückruf prüfen“, ohne beides gäbe es gar keinen Hinweis."""
    assert best_before(text, coded=False) == expected
    assert best_before(text) == NOTHING


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("alle Mindesthaltbarkeitsdaten (Rückruferweiterung vom 14.11.2026)", EVERY),
        ("Update vom 14.11.2026:\nalle Mindesthaltbarkeitsdaten und Chargen", EVERY),
        ("alle Mindesthaltbarkeitsdaten, Stand: 14.11.2026", EVERY),
        ("MHD 12.11.2027 (ergänzt am 14.11.2026)", days("2027-11-12")),
        ("Rückruferweiterung: 18.11.2026, 19.11.2026", days("2026-11-18", "2026-11-19")),
        ("erweitert vom 18.11.2026 bis 22.11.2026", span("2026-11-18", "2026-11-22")),
    ],
)
def test_the_day_of_an_amendment_does_not_count(text, expected):
    assert best_before(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "siehe Verpackung",
        "31.02.2027",
        "12.13.2027",
        "00.11.2027",
        "13/2027",
        "12.11.2015",
        "12.11.2046",
        "L 27111 2",
        "Artikel 120.11.20279",
    ],
)
def test_what_is_no_date(text):
    assert not best_before(text)


def test_many_amendments_do_not_stop_the_server():
    """Ohne sie bleibt zwischen zwei Daten nur Leerraum, hier 40 000 Zeichen. Je Zeichen noch einmal gelesen, dauerte
    es eine halbe Minute."""
    text = "01.12.2026" + " Stand 01.01.26" * 40_000 + " 02.12.2026"
    started = time.perf_counter()
    assert best_before(text) == days("2026-12-01", "2026-12-02")
    assert time.perf_counter() - started < 5


# --- Barcodes --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"EAN {EAN_A}", {EAN_A}),
        (f"EAN: {EAN_B}", {EAN_B}),  # acht Stellen
        (f"EAN-Code {EAN_C[1:]}", {EAN_C}),  # UPC-A mit zwölf
        (f"GTIN 0{EAN_A}", {EAN_A}),  # GTIN-14 der einzelnen Packung
        ("Barcode 4 006381 333931", {EAN_A}),
        (f"Strichcode: {EAN_A} 6 Stück", {EAN_A}),
        (f"EAN {EAN_A}, {EAN_B}", {EAN_A, EAN_B}),
        (f"EANs:\n{EAN_A}\n- {EAN_B}\n500 g", {EAN_A, EAN_B}),
        # Falsche Prüfziffer, eine andere Nummer, ladenintern, ohne das Wort davor.
        (f"EAN {EAN_A[:-1]}2", set()),
        (f"EAN unbekannt, GGN {EAN_A}", set()),
        (f"EAN unbekannt, Tel. {EAN_A}", set()),
        (f"EAN {EAN_STORE}", set()),
        ("EAN 20123451", set()),
        (f"Charge {EAN_A}", set()),
        (f"{EAN_A} EAN", set()),
        (f"Ozean {EAN_A}", set()),
        (f"EAN {EAN_A}99999", set()),
        (f"EAN siehe Etikett\nCharge {EAN_A}", set()),
    ],
)
def test_barcodes(text, expected):
    assert recallfeed.barcodes(text) == expected


# --- Eine Meldung ----------------------------------------------------------------------------------


def only(*entries: str) -> list[recallfeed.Report]:
    """Was der Server aus ``entries`` liest, ohne die Füllmeldungen."""
    return [report for report in recallfeed.read(feed(*entries)) if "Belangloses" not in report.title]


def test_a_report_with_all_its_fields():
    (report,) = only(
        entry(
            "Musterhof Haferflocken &amp; mehr",
            "MHD:<br/>12.11.2027<br />  13.11.2027 ",
            reason="Verdacht auf  <i>Fremdkörper</i>&nbsp;(Metall)",
            manufacturer="Musterhof GmbH<br/>Musterstadt",
            product=f"Haferflocken, zart<br/><b>500 g</b> EAN {EAN_A}",
            lots="L 4711 &lt;innen&gt;",
            contact=f"EAN {EAN_B}<br/>MHD 01.01.2030",
            number=7,
        )
    )
    assert report.title == "Musterhof Haferflocken &amp; mehr"  # Der Titel ist Text, kein HTML.
    assert (report.url, report.published) == (f"{SITE}/___meldung-7.html", PUBLISHED)
    assert report.reason == "Verdacht auf Fremdkörper (Metall)"
    assert report.manufacturer == "Musterhof GmbH\nMusterstadt"
    assert report.product == f"Haferflocken, zart\n500 g EAN {EAN_A}"
    assert report.best_before == "MHD:\n12.11.2027\n13.11.2027"
    assert report.lots == "L 4711 <innen>"
    # Der Kontakt zählt weder für das MHD noch für den Barcode.
    assert report.dates == days("2027-11-12", "2027-11-13")
    assert report.barcodes == {EAN_A}


def test_the_lots_count_only_when_they_speak_of_the_date():
    """Manche Meldung schreibt das MHD zur Charge. Manche Charge sieht aber nur aus wie ein Datum: Sie zählt nur, wenn
    es ohne sie gar keinen Hinweis gäbe, und ist nie sicher ein MHD."""
    code = f"EAN {EAN_A}"
    spoken, coded, bare, none, both = only(
        entry(kept="siehe Charge", lots="L 4711, MHD 12.11.2027", product=code, number=1),
        entry(kept="", lots="L 4711 / 12.11.2027", product=code, number=2),
        entry(kept="", lots="L 4711 / 12.11.2027", number=3),
        entry(kept="", lots="alle Chargen", number=4),
        entry(kept="13.11.2027", lots="MHD 12.11.2027", number=5),
    )
    assert spoken.dates == coded.dates == bare.dates == days("2027-11-12")
    assert spoken.sure and not coded.sure and not bare.sure
    assert not none.dates
    assert both.dates == days("2027-11-13")


@pytest.mark.parametrize(
    ("kept", "lots", "expected"),
    [
        # Der zweite Einkaufstag ist zweifelhaft und zählt neben dem sicheren MHD mit, wie in einem Feld.
        (
            "Einkaufsdatum: 08.11.2026, 09.11.2026",
            "Charge 4711, MHD 12.11.2027",
            days("2026-11-09", "2027-11-12"),
        ),
        # Die Charge nennt oft nur einen Teil: Was in „Haltbarkeit“ steht, darf sie nicht verdrängen.
        (
            "08.11.2026 - 25.11.2026, erhältlich bei Beispielhandel",
            "L 1 (MHD 08.11.2026) bis L 9 (MHD 25.11.2026)",
            BestBefore(frozenset({"2026-11-08", "2026-11-25"}), spans=(("2026-11-08", "2026-11-25"),)),
        ),
    ],
)
def test_the_date_beside_the_lot_adds_to_what_is_doubtful(kept, lots, expected):
    bare, coded = only(
        entry(kept=kept, lots=lots, number=1),
        entry(kept=kept, lots=lots, product=f"EAN {EAN_A}", number=2),
    )
    assert bare.dates == coded.dates == expected
    assert coded.sure


def test_without_a_barcode_any_date_beside_the_lot_adds_to_what_is_doubtful():
    kept, lots = "Einkaufsdatum: 08.11.2026, 09.11.2026", "L 4711 / 12.11.2027"
    bare, coded = only(
        entry(kept=kept, lots=lots, number=1),
        entry(kept=kept, lots=lots, product=f"EAN {EAN_A}", number=2),
    )
    assert bare.dates == coded.dates == days("2026-11-09", "2027-11-12")
    assert not coded.sure


def test_all_that_was_sold_is_more_than_the_date_beside_the_lot():
    (report,) = only(entry(kept="alle Packungen, verkauft ab 12.11.2026", lots="L 4711, MHD 12.11.2027"))
    assert report.dates == EVERY


def test_the_day_that_decides_is_that_of_the_notice():
    """Nicht der Tag, an dem der Server sie liest, und in der Zeit, die sie nennt: 00:00 Uhr am 12. ist in UTC noch
    der 11. Es gilt für beide Felder."""
    kept, lots = "12.11.2026 (verkauft bei Beispielhandel)", "MHD siehe Deckel, verkauft am 12.11.2026"
    day_before = datetime(2026, 11, 11, 23, 59, tzinfo=UTC)
    midnight = datetime(2026, 11, 12, tzinfo=timezone(timedelta(hours=1)))
    code = f"EAN {EAN_A}"
    earlier, later, lots_earlier, lots_later = only(
        entry(kept=kept, product=code, published=day_before, number=1),
        entry(kept=kept, product=code, published=midnight, number=2),
        entry(kept="", lots=lots, product=code, published=day_before, number=3),
        entry(kept="", lots=lots, product=code, published=midnight, number=4),
    )
    assert earlier.dates == lots_earlier.dates == days("2026-11-12")
    assert earlier.sure and lots_earlier.sure
    assert not later.sure and not lots_later.sure


@pytest.mark.parametrize("field", ["kept", "lots"])
def test_a_barcode_anywhere_in_the_notice_makes_the_date_more_exact(field):
    values = {"kept": "", "lots": "", field: "MHD bis 12.11.2027"}
    named, coded = only(entry(**values, number=1), entry(**values, reason=f"Glas in EAN {EAN_A}", number=2))
    assert named.dates == best_before("MHD bis 12.11.2027", coded=False) and not named.barcodes
    assert coded.dates == days("2027-11-12") and coded.barcodes == {EAN_A}


def test_the_key_changes_with_address_and_time_and_with_nothing_else():
    """Ändert das Portal eine Meldung, trägt sie einen neuen Zeitpunkt; dieselbe Zeit in einer anderen Zeitzone
    ist keine Änderung."""

    def key(**fields) -> str:
        (report,) = only(entry(**fields))
        return report.key

    first = key()
    assert len(first) == 16 and set(first) <= set("0123456789abcdef")
    assert key(title="Etwas anderes", kept="01.01.2028") == first
    assert key(published=PUBLISHED.astimezone(timezone(timedelta(hours=5)))) == first
    assert key(published=PUBLISHED + timedelta(seconds=1)) != first
    assert key(number=2) != first


@pytest.mark.parametrize(
    "broken",
    [
        entry(link="https://lebensmittelwarnung.example/meldung.html"),
        entry(link="http://www.lebensmittelwarnung.de/meldung.html"),
        entry(link="https://www.lebensmittelwarnung.de.example/meldung.html"),
        entry(link="javascript:alert(1)"),
        entry(link=f"{SITE}/a b.html"),
        entry(link=f"{SITE}/{'x' * 1001}"),
        entry(link=""),
        entry(title=" "),
        entry().replace("<pubDate>", "<pubDate>am "),
        entry().replace("pubDate>", "datum>"),
    ],
    ids=["fremd", "http", "Endung", "skript", "Leerzeichen", "lang", "leer", "Titel", "Zeit", "ohne Zeit"],
)
def test_a_report_that_is_unusable_falls_away_alone(broken):
    (report,) = only(broken, entry("Beispielkost Müsli", number=2))
    assert report.title == "Beispielkost Müsli"


def test_a_report_without_fields_spoils_nothing():
    """Vergleichen lässt sie sich nicht, aber die übrigen Meldungen gelten."""
    empty = "<description></description>"
    first, second, third = (entry(kept="", reason="", manufacturer="", number=number) for number in (1, 2, 3))
    assert empty in first
    reports = only(
        first,
        second.replace(empty, ""),
        third.replace(empty, "<description>Rückruf, MHD 12.11.2027</description>"),
    )
    assert [report.url[-6:] for report in reports] == ["1.html", "2.html", "3.html"]
    assert not any(report.best_before or report.dates or report.barcodes for report in reports)


def test_a_time_without_a_place_is_utc():
    (report,) = only(entry().replace("+0000", "-0000"))
    assert report.published == datetime(2026, 11, 13, 9, 30, tzinfo=UTC)


# --- Was als Liste gilt ----------------------------------------------------------------------------

LISTED = "".join(fillers(MIN_REPORTS))


def test_utf_8_with_and_without_a_mark_or_a_declaration():
    plain = rss(LISTED)
    for data in (
        plain,
        b"\xef\xbb\xbf" + plain,
        rss(LISTED, declaration=""),
        rss(LISTED, declaration='<?xml version="1.0"?>'),
        rss(LISTED, declaration="<?xml version='1.0' encoding='utf-8' ?>\n"),
    ):
        assert len(recallfeed.read(data)) == MIN_REPORTS


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (rss(LISTED).decode().encode("utf-16"), "kein UTF-8"),
        (rss(LISTED + "ß").decode().encode("latin-1"), "kein UTF-8"),
        (rss(LISTED, '<?xml version="1.0" encoding="UTF-16"?>'), "andere Kodierung"),
        (b"\xef\xbb\xbf" + rss(LISTED, "<?xml version='1.0' encoding='latin-1'?>"), "andere Kodierung"),
        # In UTF-7 läse sich „+ADw-!DOCTYPE“ erst beim XML-Leser als DOCTYPE.
        (rss("+ADw-!DOCTYPE a+AD4-", '<?xml version="1.0" encoding="UTF-7"?>'), "andere Kodierung"),
        (b'<!DOCTYPE rss [<!ENTITY a "b">]>' + rss(LISTED, ""), "DOCTYPE"),
        (b"<!doctype rss>" + rss(LISTED, ""), "DOCTYPE"),
        (rss(LISTED + '<!Entity a "b">'), "DOCTYPE"),
        (b"", "XML"),
        (b"<html><body>Wartung</body>", "XML"),
        (b"\x00" * 100, "XML"),
        (b"<html><body>Wartung</body></html>", "kein RSS"),
        (b'<rss version="2.0"><channel/></rss>', "nur 0 Meldungen"),
        (rss("".join(fillers(MIN_REPORTS - 1))), f"nur {MIN_REPORTS - 1} Meldungen"),
        # Dieselbe Meldung mehrmals zählt einmal.
        (rss(LISTED.replace("meldung-1001", "meldung-1000")), f"nur {MIN_REPORTS - 1} Meldungen"),
    ],
)
def test_what_is_no_list(data, reason):
    with pytest.raises(Rejected, match=reason):
        recallfeed.read(data)


def test_at_least_half_of_the_reports_name_a_date():
    """Nennen weniger ein lesbares MHD, hat das Portal den Aufbau geändert: Dann gilt die bisherige Liste."""
    dated = fillers(MIN_REPORTS // 2)
    silent = [
        entry(f"Belangloses ohne Datum {number}", "", number=number) for number in range(MIN_REPORTS // 2)
    ]
    assert len(recallfeed.read(rss("".join([*dated, *silent])))) == MIN_REPORTS
    one_more = entry("Belangloses", "", number=500)
    with pytest.raises(Rejected, match=f"nur {len(dated)} von {MIN_REPORTS + 1} Meldungen"):
        recallfeed.read(rss("".join([*dated, *silent, one_more])))
