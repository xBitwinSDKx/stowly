"""Vergleicht die Meldungen mit dem Bestand (docs/integrationen.md, 15.3). Reine Funktionen, ohne Datenbank.

Erst das MHD, dann die Worte: ``Index`` hat die Meldungen nach Tag, Monat, Zeitraum und Barcode sortiert. So
bleiben je Packung nur die wenigen übrig, deren MHD passt, und nur mit denen vergleicht er den Namen.

* **„Rückruf“** (``recall``): Die Meldung nennt den Barcode und das MHD der Packung.
* **„Rückruf prüfen“** (``check``): Der Barcode steht da, aber das MHD fehlt auf einer Seite, ist zweifelhaft
  (``Report.sure``) oder nur ein Monat; oder Name und MHD passen (``_named``).
* Nennt die Meldung den Barcode, aber andere MHD, ist die Packung nicht gemeint, auch nicht über den Namen.

Bundesland und Packungsgröße entscheiden nie: Beides nennen die Meldungen unvollständig.
"""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from itertools import pairwise

from stowly.contract.recalls import RecallBasis, RecallLevel
from stowly.recallfeed import Report, month_end


@dataclass(frozen=True)
class Product:
    id: str
    name: str  # leer: nur über den Barcode vergleichbar
    brand: str
    barcodes: tuple[str, ...]


@dataclass(frozen=True)
class Package:
    id: str
    product_id: str
    best_before: str | None  # YYYY-MM-DD; kennt Stowly nur den Monat, dessen letzter Tag


@dataclass(frozen=True)
class Match:
    """Eine Meldung passt zu einer Packung."""

    report: Report
    level: RecallLevel
    basis: RecallBasis
    package: Package


class Fit(Enum):
    """Wie genau das MHD einer Packung zu einer Meldung passt."""

    DAY = auto()  # Die Meldung nennt genau diesen Tag.
    SPAN = auto()  # Er liegt in einem Zeitraum, den sie nennt.
    EVERY = auto()  # Sie gilt für jedes MHD.
    MONTH = auto()  # Sie nennt nur den Monat.
    UNSURE = auto()  # Die Packung kennt nur den Monat, die Meldung Tage darin.


# So genau, dass zusammen mit dem Barcode „Rückruf“ dasteht.
_CERTAIN = frozenset({Fit.DAY, Fit.SPAN, Fit.EVERY})


# --- Worte -------------------------------------------------------------------------------------

_TOKEN = re.compile(r"[a-z0-9]+")
# Auch „2x500g“, „10er“ und „10 Stk“.
_QUANTITY = re.compile(
    r"(?<![\w.,])(?:[0-9]{1,3}\s*x\s*)?[0-9]{1,4}(?:[.,][0-9]{1,3})?\s*"
    r"(?:g|gr|gramm|kg|kilogramm|kilo|mg|ml|milliliter|l|ltr|liter|cl|zentiliter|er|stc?k|pck)\b"
)
_ENDINGS = ("en", "er", "es", "em", "ns", "e", "n", "s")
_LEGAL_FORMS = frozenset({"gmbh", "kg", "co", "ag", "the", "und"})


def _folded(text: str) -> str:
    """Zum Vergleichen: klein, ``ß`` als ``ss``, ohne Akzente und Umlautpunkte."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _stem(word: str) -> str:
    """Ein Wort ohne seine Beugung („flocken“ → „flock“), mindestens vier Zeichen. ``ss`` am Ende ist keine:
    „Haselnuss“ und „Haselnüsse“ haben denselben Stamm."""
    for ending in _ENDINGS:
        if (
            word.endswith(ending)
            and len(word) - len(ending) >= 4
            and not (ending == "s" and word.endswith("ss"))
        ):
            return word[: -len(ending)]
    return word


def _tails(stem: str) -> set[str]:
    """Alle Wortenden ab fünf Zeichen, auch das ganze Wort: Darin steht „spinat“ für „rahmspinat“."""
    return {stem[start:] for start in range(len(stem) - 4)}


# Worte, die in jedem Namen stehen können und deshalb nichts belegen. Unter drei Zeichen zählt ohnehin keines.
_FILLERS = frozenset(
    (
        "der die das des dem den ein eine einer eines und oder mit ohne aus vom von zum zur fur auf sowie the and "
        "with gramm kilogramm milliliter liter stuck stueck packung packungen pack beutel dose glas flasche becher "
        "tute bio original classic natur extra fein feine feiner feines frisch frische neu mini gross xxl big art marke "
        "sorte sorten verschiedene diverse produkt produkte gmbh ohg handel handels deutschland germany srl ltd"
    ).split()
)
_FILLER_STEMS = _FILLERS | {_stem(word) for word in _FILLERS}


def _words(text: str) -> list[str]:
    """Die Worte, die etwas belegen: ab drei Zeichen, ohne Mengen, Zahlen und Füllworte."""
    tokens = _TOKEN.findall(_QUANTITY.sub(" ", _folded(text)))
    return [
        word for word in tokens if len(word) >= 3 and not word.isdigit() and _stem(word) not in _FILLER_STEMS
    ]


def _brand(text: str) -> list[str]:
    """Die Worte einer Marke. Einzelne Buchstaben zählen nur, wo sonst höchstens Füllworte blieben: In „X-Classic“
    belegt „Classic“ allein nichts, in „J. Musterhof“ genügt der Name. Das „s“ aus „Muster's“ zählt nie."""
    words = [word for word in _TOKEN.findall(text) if word != "s" and word not in _LEGAL_FORMS]
    longer = [word for word in words if len(word) >= 2]
    return words if _FILLERS.issuperset(longer) else longer


def _joined(words: Sequence[str]) -> list[str]:
    """Je zwei Nachbarn zusammengeschrieben: „Dinkel Waffeln“ und „Dinkelwaffeln“ meinen dasselbe."""
    return [first + second for first, second in pairwise(words)]


class _ReportWords:
    """Eine Meldung, zum Vergleichen vorbereitet: Stämme aus Titel und Bezeichnung, dazu alle Worte samt
    Hersteller für die Marke."""

    def __init__(self, report: Report) -> None:
        parts = [_words(report.title), _words(report.product)]
        self.stems = {_stem(word) for part in parts for word in (*part, *_joined(part))}
        # Die Wortenden stecken in einem Text statt einzeln in einer Menge: Deren Speicher wüchse mit dem Quadrat
        # der Wortlänge, und ein einziges langes Wort in der Liste genügte, um ihn zu füllen.
        self.endings = "".join(f"{stem} " for stem in self.stems)
        tokens = _TOKEN.findall(_folded(f"{report.title}\n{report.product}\n{report.manufacturer}"))
        self.tokens = {*tokens, *_joined(tokens)}


class _ProductWords:
    """Ein Produkt, ebenso: die Worte seines Namens ohne die der Marke, die Marke je Teil (durch Komma getrennt)."""

    def __init__(self, product: Product) -> None:
        brands = [_brand(part) for part in re.split(r"[,;/]", _folded(product.brand))]
        self.brands = [brand for brand in brands if len("".join(brand)) >= 2]
        self.branded = bool(product.brand.strip())
        name = list(dict.fromkeys(_words(product.name)))
        own = [word for word in name if not any(word in brand for brand in brands)]
        # So viele Worte des Namens müssen neben der Marke passen. Heißt das Produkt nur wie seine Marke, alle:
        # Eines davon belegte sonst dasselbe zweimal.
        self.enough = 1 if own else max(1, len(name))
        name = own or name
        self.stems = [_stem(word) for word in name]
        self.tails = [_tails(stem) for stem in self.stems]
        self.pairs = [_stem(word) for word in _joined(name)]


@dataclass(frozen=True)
class _Likeness:
    brand: bool  # Die Marke steht in der Meldung.
    shared: int  # So viele Worte des Namens stehen darin,
    share: float  # und das ist ihr Anteil am Namen.


def _alike(product: _ProductWords, report: _ReportWords) -> _Likeness:
    """Gleich sind zwei Worte mit demselben Stamm, oder wenn das längere auf das kürzere endet (ab fünf Zeichen);
    dazu zwei Nachbarn, die zusammengeschrieben in der Meldung stehen. Von einer Marke stehen alle Worte darin, oder
    sie steht dort zusammengeschrieben; besteht sie nur aus einzelnen Buchstaben, gilt nur das zweite."""
    found = [
        stem in report.stems
        or (len(stem) >= 5 and f"{stem} " in report.endings)
        or not report.stems.isdisjoint(tails)
        for stem, tails in zip(product.stems, product.tails, strict=True)
    ]
    for position, pair in enumerate(product.pairs):
        if pair in report.stems:
            found[position] = found[position + 1] = True
    brand = any(
        "".join(words) in report.tokens
        or (max(map(len, words)) > 1 and all(word in report.tokens for word in words))
        for words in product.brands
    )
    shared = sum(found)
    return _Likeness(brand, shared, shared / len(found) if found else 0.0)


def _named(product: _ProductWords, likeness: _Likeness, fit: Fit) -> bool:
    """Passt der Name? Je weniger ihn belegt, desto genauer muss das MHD sein.

    * die Marke und mindestens ein Wort des Namens,
    * oder ohne die Marke mindestens zwei Worte und 60 % des Namens; nicht, wenn die Meldung für alle MHD gilt.
    * Kennt Stowly keine Marke, müssen alle Worte passen, und die Meldung muss genau diesen Tag nennen.
    """
    if not product.branded:
        return fit is Fit.DAY and likeness.share == 1.0
    if likeness.brand:
        return likeness.shared >= product.enough
    return fit is not Fit.EVERY and likeness.shared >= 2 and likeness.share >= 0.6


# --- Der Vergleich -----------------------------------------------------------------------------


class Index:
    """Die Meldungen einer Liste, einmal aufbereitet für beliebig viele Vergleiche."""

    def __init__(self, reports: Iterable[Report]) -> None:
        self.reports = tuple(reports)
        self._words = [_ReportWords(report) for report in self.reports]
        self._days: dict[str, list[int]] = defaultdict(list)
        self._days_in_month: dict[str, list[int]] = defaultdict(list)
        self._months: dict[str, list[int]] = defaultdict(list)
        self._spans: list[tuple[str, str, int]] = []
        self._every: list[int] = []
        self._barcodes: dict[str, list[int]] = defaultdict(list)
        for number, report in enumerate(self.reports):
            for day in report.dates.days:
                self._days[day].append(number)
                self._days_in_month[day[:7]].append(number)
            for month in report.dates.months:
                self._months[month].append(number)
            self._spans += [(first, last, number) for first, last in report.dates.spans]
            if report.dates.every:
                self._every.append(number)
            for barcode in report.barcodes:
                self._barcodes[barcode].append(number)

    def fitting(self, day: str) -> dict[int, Fit]:
        """Die Meldungen, die zum MHD ``day`` passen, je mit dem genauesten Grund (der spätere ersetzt den
        früheren)."""
        month = day[:7]
        fits = dict.fromkeys(self._every, Fit.EVERY)
        if day == month_end(month):
            fits |= dict.fromkeys(self._days_in_month.get(month, ()), Fit.UNSURE)
            fits |= {
                number: Fit.UNSURE
                for first, last, number in self._spans
                if first <= day and last[:7] >= month
            }
        fits |= dict.fromkeys(self._months.get(month, ()), Fit.MONTH)
        fits |= {number: Fit.SPAN for first, last, number in self._spans if first <= day <= last}
        fits |= dict.fromkeys(self._days.get(day, ()), Fit.DAY)
        return fits

    def compare(self, products: Mapping[str, Product], packages: Iterable[Package]) -> list[Match]:
        """Jede Meldung zu jeder Packung, zu der sie passt."""
        fitting: dict[str | None, dict[int, Fit]] = {None: {}}
        prepared: dict[str, _ProductWords] = {}
        alike: dict[tuple[str, int], _Likeness] = {}
        found: list[Match] = []
        for package in packages:
            product, day = products[package.product_id], package.best_before
            if day not in fitting:
                fitting[day] = self.fitting(day)
            fits = fitting[day]
            coded = {number for code in product.barcodes for number in self._barcodes.get(code, ())}
            for number in coded:
                report, fit = self.reports[number], fits.get(number)
                if fit in _CERTAIN and report.sure:
                    found.append(Match(report, RecallLevel.RECALL, RecallBasis.BARCODE, package))
                elif fit is not None or day is None or not report.sure:
                    found.append(Match(report, RecallLevel.CHECK, RecallBasis.BARCODE, package))
            for number, fit in fits.items():
                if number in coded:
                    continue
                words = prepared.get(product.id) or prepared.setdefault(product.id, _ProductWords(product))
                likeness = alike.get((product.id, number))
                if likeness is None:
                    likeness = alike[product.id, number] = _alike(words, self._words[number])
                if _named(words, likeness, fit):
                    found.append(Match(self.reports[number], RecallLevel.CHECK, RecallBasis.NAME, package))
        return found
