"""Liest die Liste der Lebensmittelwarnungen und aus jeder Meldung MHD und Barcodes (docs/integrationen.md, 15.2).

Reine Funktionen, ohne Netz, Datei und Datenbank. ``read`` nimmt den RSS-Feed des Portals und liefert die
Meldungen, oder ``Rejected``, wenn die Liste anders aussieht als erwartet. Dieselbe Prüfung gilt beim Abruf und
für die gespeicherte Liste.

Eine Meldung hat Titel, Adresse, Zeitpunkt und eine Beschreibung mit benannten Feldern
(``<b>Haltbarkeit:</b> …<br/>``). Was darin steht, ist Freitext vieler Behörden:

* **MHD** (``best_before``) aus „Haltbarkeit“, sonst aus „Chargennummer / Los-Kennzeichnung“, wenn dort vom MHD
  die Rede ist. Einzelne Tage, Monate, Zeiträume, „alle“. Kauf-, Verkaufs- und Herstelldaten zählen nicht.
* **Barcodes** (``barcodes``) nur hinter „EAN“, „GTIN“, „Barcode“ oder „Strichcode“ und nur mit gültiger
  Prüfziffer: Viele Nummern einer Meldung sind Chargen, Telefon- oder GGN-Nummern.

„Kontakt“ und „Bildquelle“ wertet niemand aus. Alle Muster laufen in einer Richtung über den Text, damit auch
eine absichtlich verdrehte Liste den Server nicht aufhält.
"""

import calendar
import hashlib
import html
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from itertools import pairwise
from xml.etree import ElementTree

from stowly.config import RECALL_URL
from stowly.contract.ids import is_store_internal_barcode, normalize_barcode

# So viele Meldungen hat die Liste mindestens, und die Hälfte davon nennt ein lesbares MHD. Sonst hat sich der
# Aufbau geändert, und die Liste von gestern ist besser als eine halb gelesene von heute.
MIN_REPORTS = 20
# Ein MHD außerhalb davon ist ein Tippfehler oder eine andere Zahl. Die Grenzen sind zugleich die offenen Enden
# von „bis einschließlich …“ und „ab …“.
EARLIEST, LATEST = "2016-01-01", "2045-12-31"


class Rejected(Exception):
    """Die Liste sieht anders aus als erwartet; der Text sagt, woran es lag, ohne aus ihr zu zitieren."""


@dataclass(frozen=True)
class BestBefore:
    """Für welche MHD eine Meldung gilt. Tage als ``YYYY-MM-DD``, Monate als ``YYYY-MM``."""

    days: frozenset[str] = frozenset()
    months: frozenset[str] = frozenset()
    spans: tuple[tuple[str, str], ...] = ()  # von und bis, beide eingeschlossen
    every: bool = False  # „alle Mindesthaltbarkeitsdaten“

    def __bool__(self) -> bool:
        return bool(self.days or self.months or self.spans or self.every)


@dataclass(frozen=True)
class Report:
    """Eine Meldung. Die Texte stehen im Wortlaut, ohne HTML, mit ihren Zeilen; leer = nennt sie nicht."""

    key: str  # Kurzhash aus Adresse und Zeitpunkt; ändert das Portal die Meldung, ist er neu
    url: str
    published: datetime
    title: str
    product: str  # Produktbezeichnung
    reason: str
    manufacturer: str
    best_before: str
    lots: str
    dates: BestBefore
    barcodes: frozenset[str]


# --- Die Liste ---------------------------------------------------------------------------------

_DECLARATION = re.compile(r"\s*<\?xml\b([^>]*)\?>")
_ENCODING = re.compile(r"""\bencoding\s*=\s*["']([^"']*)["']""")
_DTD = re.compile(r"<!(?:DOCTYPE|ENTITY)", re.IGNORECASE)
_PORTAL_LINK = re.compile(re.escape(f"{RECALL_URL}/") + r"[!-~]{0,1000}")


def _decoded(data: bytes) -> str:
    """Der Text der Liste: nur UTF-8, ohne ``DOCTYPE`` und ``ENTITY``. Über die ließe sich der XML-Leser mit
    wenigen Bytes beliebig viel Speicher füllen. Geprüft ist der Text, den er bekommt: In den Bytes fände die
    Suche dasselbe in einer anderen Kodierung nicht."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Rejected("kein UTF-8") from None
    declaration = _DECLARATION.match(text)
    encoding = _ENCODING.search(declaration.group(1)) if declaration is not None else None
    if encoding is not None and encoding.group(1).lower() != "utf-8":
        raise Rejected("eine andere Kodierung als UTF-8")
    if _DTD.search(text):
        raise Rejected("DOCTYPE oder ENTITY")
    return text


def read(data: bytes) -> list[Report]:
    """Die Meldungen der Liste, jede einmal; ``Rejected``, wenn sie nicht aussieht wie erwartet. Eine einzelne
    Meldung ohne Titel, ohne Zeitpunkt oder mit fremder Adresse fällt weg."""
    try:
        root = ElementTree.fromstring(_decoded(data))
    except ElementTree.ParseError:
        raise Rejected("kein lesbares XML") from None
    if root.tag != "rss":
        raise Rejected("kein RSS")
    found = [report for report in map(_report, root.iterfind("channel/item")) if report is not None]
    reports = list({report.key: report for report in found}.values())
    if len(reports) < MIN_REPORTS:
        raise Rejected(f"nur {len(reports)} Meldungen")
    dated = sum(1 for report in reports if report.dates)
    if dated * 2 < len(reports):
        raise Rejected(f"nur {dated} von {len(reports)} Meldungen mit lesbarem MHD")
    return reports


def _report(item: ElementTree.Element) -> Report | None:
    title = (item.findtext("title") or "").strip()
    url = (item.findtext("link") or "").strip()
    try:
        published = parsedate_to_datetime(item.findtext("pubDate") or "")
        if published.tzinfo is None:  # „-0000“: UTC ohne Angabe eines Orts
            published = published.replace(tzinfo=UTC)
        published = published.astimezone(UTC)
    except (ValueError, IndexError, OverflowError):
        return None
    if not title or _PORTAL_LINK.fullmatch(url) is None:
        return None
    fields = _fields(item.findtext("description") or "")
    kept, lots = fields.get("haltbarkeit", ""), fields.get("chargennummer/los-kennzeichnung", "")
    dates = best_before(kept)
    if not dates and _ABOUT_BEST_BEFORE.search(lots):
        dates = best_before(lots)
    evaluated = [text for name, text in fields.items() if name not in ("kontakt", "bildquelle")]
    return Report(
        key=hashlib.sha256(f"{url}\n{published.isoformat()}".encode()).hexdigest()[:16],
        url=url,
        published=published,
        title=title,
        product=fields.get("produktbezeichnung/-beschreibung", ""),
        reason=fields.get("grunddermeldung", ""),
        manufacturer=fields.get("hersteller/inverkehrbringer", ""),
        best_before=kept,
        lots=lots,
        dates=dates,
        barcodes=barcodes("\n".join([title, *evaluated])),
    )


# --- Felder der Beschreibung -------------------------------------------------------------------

_BOLD = re.compile(r"<b>([^<]{1,80})</b>", re.IGNORECASE)
_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG = re.compile(r"<[^<>]*>")


def _fields(description: str) -> dict[str, str]:
    """Die Felder einer Beschreibung: Name klein und ohne Leerraum, Wert als Text. Ein Name steht fett und endet
    mit einem Doppelpunkt (nur „Bildquelle“ nicht); anderes Fettes gehört zum Text."""
    marks = []
    for bold in _BOLD.finditer(description):
        name = "".join(html.unescape(bold.group(1)).split()).casefold()
        if name.endswith(":") or name == "bildquelle":
            marks.append((name.rstrip(":"), bold.start(), bold.end()))
    marks.append(("", len(description), len(description)))
    found: dict[str, list[str]] = {}
    for (name, _start, begin), (_next, end, _end) in pairwise(marks):
        found.setdefault(name, []).extend(_lines(description[begin:end]))
    return {name: "\n".join(lines) for name, lines in found.items() if lines}


def _lines(value: str) -> list[str]:
    """Der Text eines Felds ohne HTML, Zeile für Zeile, ohne leere Zeilen und doppelten Leerraum."""
    text = html.unescape(_TAG.sub(" ", _BREAK.sub("\n", value)))
    return [line for line in (" ".join(raw.split()) for raw in text.split("\n")) if line]


# --- MHD ---------------------------------------------------------------------------------------

_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            "januar jan",
            "februar feb",
            "märz maerz mär mrz",
            "april apr",
            "mai",
            "juni jun",
            "juli jul",
            "august aug",
            "september sept sep",
            "oktober okt oct",
            "november nov",
            "dezember dez dec",
        ),
        start=1,
    )
    for name in names.split()
}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
# Ein Datum in einer der üblichen Schreibweisen. Das zweistellige Jahr hat keine weitere Zahl hinter einem Punkt:
# „1. 12.11.2027“ ist eine Aufzählung, nicht der 1. Dezember 2011.
_DATE = re.compile(
    rf"""
      (?<![0-9])(?P<y1>20[0-9]{{2}})[./-](?P<m1>[0-9]{{1,2}})[./-](?P<d1>[0-9]{{1,2}})(?![0-9])
    | (?<![0-9])(?P<d2>[0-9]{{1,2}})[ ]?[./-][ ]?(?P<m2>[0-9]{{1,2}})[ ]?[./-][ ]?
      (?P<y2>20[0-9]{{2}}(?![0-9])|[0-9]{{2}}(?![0-9]|\.[0-9]))
    | (?<![0-9])(?P<d3>[0-9]{{1,2}})\.?[ ]?(?P<m3>{_MONTH})\.?[ ]?/?(?P<y3>20[0-9]{{2}}|[0-9]{{2}})(?![0-9])
    | (?<![^\W0-9_])(?P<m4>{_MONTH})\.?[ ]?[/-]?[ ]?(?P<y4>20[0-9]{{2}})(?![0-9])
    | (?<![0-9./-])(?P<m5>[0-9]{{1,2}})[ ]?[./-][ ]?(?P<y5>20[0-9]{{2}})(?![0-9])
    | (?<![0-9./-])(?P<m6>[0-9]{{1,2}})/(?P<y6>[0-9]{{2}})(?![0-9./-])
    """,
    re.IGNORECASE | re.VERBOSE,
)
# Das letzte Stichwort vor einem Datum sagt, was es ist: ein MHD oder der Tag, an dem jemand etwas verkauft oder
# hergestellt hat.
_KEEPS = r"mindest|mhd|haltbar|\bexp|verbrauch|best before|\bbbe?\b"
_SOLD = (
    r"einkauf|kauf(?:dat|zeit)|gekauft|kauf\b|verkauf(?!sverpack)|abpack|pack(?:ungs)?dat|verpackt|abfülldat|legedat"
    r"|produktion|produziert|herstell(?:ungs)?(?:dat|zeitraum)|hergestellt|schlacht|geliefert"
    r"|lieferung(?:en)?\s+(?:ab|am|seit|vom)\b|vertrieben|erhältlich|im (?:handel|angebot)"
)
# Steht so etwas neben einem MHD, bleibt es eines: „MHD / Produktionscharge: …“, „MHD und Produktionszeit: …“.
_BESIDE = r"produktions(?:charge|nummer|zeit\b)"
_KEYWORD = re.compile(rf"(?P<keeps>{_KEEPS})|(?P<beside>{_BESIDE})|(?P<sold>{_SOLD})", re.IGNORECASE)
# Ohne Stichwort davor zählt das nächste dahinter, im selben Satz: „12.11.2026 verkauft“. „…, verkauft ab“ meint
# dagegen das Datum, das folgt.
_KEYWORD_AFTER = re.compile(
    rf"[^.;\n0-9]*?(?:(?P<keeps>{_KEEPS})|(?P<sold>{_SOLD})(?!\w{{0,20}}\s+(?:ab|seit|am|vom|von|zwischen)\b))",
    re.IGNORECASE,
)
_ABOUT_BEST_BEFORE = re.compile(r"mindest|mhd|haltbar", re.IGNORECASE)
_EVERY = re.compile(r"\b(?:alle[nr]?|sämtliche[nr]?|jegliche[ns]?|unabhängig)\b", re.IGNORECASE)
# Neben anderen Daten zählt es nur so und nur hinter dem letzten: Davor wäre es die Überschrift dazu.
_EVERY_AS_WELL = re.compile(
    r"\balle\s+(?:mhd|mindesthaltbarkeitsdaten)\s*(?:\(|$)", re.IGNORECASE | re.MULTILINE
)

# Was zwischen „von“ und „bis“ eines Zeitraums steht. „bis“ gilt auch über einen Zeilenumbruch, ein Strich nur in
# derselben Zeile: Am Anfang der nächsten ist er ein Aufzählungszeichen.
_INCLUSIVE = r"(?:einschl(?:ie(?:ß|ss)lich|\.)?|in[ck]l(?:usive|\.)?)"
_FILLER = rf"(?:\s*(?:{_INCLUSIVE}|zum|und\s+mit|dem|den|mhd|mindesthaltbarkeitsdatum|ende|:))*"
_UNTIL = re.compile(
    rf"[^\S\n]*(?:\(?{_INCLUSIVE}\)?)?(?:\s*bis{_FILLER}\s*|[^\S\n]*[-–—]{_FILLER}[^\S\n]*)",
    re.IGNORECASE,
)
_AND = re.compile(r"\s*und\s*(?:(?:dem|mhd)\s*)*", re.IGNORECASE)
_BETWEEN = re.compile(r"\bzwischen\s*(?:dem\s*)?$", re.IGNORECASE)
_UP_TO = re.compile(
    rf"\b(?:bis\s+(?:{_INCLUSIVE}|zum|und\s+mit)|(?:alle|sämtliche)\s+(?:mhd|mindesthaltbarkeitsdaten)\s+bis)"
    r"\s*(?:dem\s*)?(?:ende\s*)?$",
    re.IGNORECASE,
)
# „Mindestens haltbar bis zum …“ nennt ein einzelnes MHD, „MHD bis zum …“ alle davor.
_KEEPS_UNTIL = re.compile(
    rf"(?:haltbar|verbrauchen)\s+bis\s*(?:{_INCLUSIVE}\s*)?(?:zum\s*)?(?:ende\s*)?$", re.IGNORECASE
)
_FROM = re.compile(r"\bab\s+(?:dem\s+)?(?:mhd\s*:?\s*)?$", re.IGNORECASE)
# So weit reicht der Blick zurück auf „zwischen“, „bis zum“ und „ab“.
_LOOK_BACK = 50


@dataclass(frozen=True)
class _Found:
    """Ein Datum im Text: ein Tag (``first`` gleich ``last``) oder ein ganzer Monat."""

    start: int
    end: int
    first: str
    last: str


def best_before(text: str) -> BestBefore:
    """Die MHD, die ein Feld nennt. ``every`` gilt, wenn es sonst keines nennt, oder wenn „alle MHD“ für sich hinter
    allen anderen steht: „30.09.2027 (Musterhof)“, in der nächsten Zeile „alle MHD (Beispielkost)“."""
    dates = _dates(text)
    days: set[str] = set()
    months: set[str] = set()
    spans: list[tuple[str, str]] = []
    position = 0
    while position < len(dates):
        found = dates[position]
        before = text[max(0, found.start - _LOOK_BACK) : found.start]
        after = dates[position + 1] if position + 1 < len(dates) else None
        if after is not None and found.first <= after.last:
            gap = text[found.end : after.start]
            if _UNTIL.fullmatch(gap) or (_AND.fullmatch(gap) and _BETWEEN.search(before)):
                spans.append((found.first, after.last))
                position += 2
                continue
        if _UP_TO.search(before) and not _KEEPS_UNTIL.search(before):
            spans.append((EARLIEST, found.last))
        elif _FROM.search(before):
            spans.append((found.first, LATEST))
        elif found.first == found.last:
            days.add(found.first)
        else:
            months.add(found.first[:7])
        position += 1
    if dates:
        every = _EVERY_AS_WELL.search(text, max(match.end() for match in _DATE.finditer(text))) is not None
    else:
        every = any(_EVERY.search(line) and not _DATE.search(line) for line in text.split("\n"))
    return BestBefore(frozenset(days), frozenset(months), tuple(spans), every)


def _dates(text: str) -> list[_Found]:
    """Alle Daten im Text, die ein MHD sein können, in ihrer Reihenfolge."""
    found: list[_Found] = []
    offset = 0
    for line in text.split("\n"):
        keywords = list(_KEYWORD.finditer(line))
        passed, last = 0, None
        for match in _DATE.finditer(line):
            while passed < len(keywords) and keywords[passed].start() < match.start():
                if last is None or keywords[passed].lastgroup != "beside":
                    last = keywords[passed].lastgroup
                passed += 1
            meaning = last
            if meaning is None:
                after = _KEYWORD_AFTER.match(line, match.end())
                meaning = after.lastgroup if after is not None else None
            named = _named(match)
            if meaning in (None, "keeps") and named is not None and EARLIEST <= named[0] <= LATEST:
                found.append(_Found(offset + match.start(), offset + match.end(), *named))
        offset += len(line) + 1
    return found


def _named(match: re.Match[str]) -> tuple[str, str] | None:
    """Erster und letzter Tag, den ein Treffer von ``_DATE`` nennt; ``None``, wenn es ihn nicht gibt."""
    parts = {name[0]: value for name, value in match.groupdict().items() if value is not None}
    year = int(parts["y"]) if len(parts["y"]) == 4 else 2000 + int(parts["y"])
    month = _MONTHS.get(parts["m"].lower()) or (int(parts["m"]) if parts["m"].isdigit() else 0)
    try:
        if "d" in parts:
            day = date(year, month, int(parts["d"])).isoformat()
            return day, day
        return date(year, month, 1).isoformat(), month_end(f"{year}-{month:02d}")
    except ValueError:
        return None


def month_end(month: str) -> str:
    """Der letzte Tag eines Monats ``YYYY-MM``."""
    return f"{month}-{calendar.monthrange(int(month[:4]), int(month[5:7]))[1]:02d}"


# --- Barcodes ----------------------------------------------------------------------------------

_CODE_WORD = re.compile(r"\b(?:EANs?(?![a-zäöüß])|E\.A\.N\.|GTINs?|Barcode|Strichcode)", re.IGNORECASE)
# 8 bis 14 Ziffern, auch in Gruppen („4 006381 333931“).
_DIGITS = re.compile(r"(?<![0-9])[0-9](?: ?[0-9]){7,13}(?![0-9])")
_OTHER_NUMBER = re.compile(r"(?:GGN|Tel[^\s0-9]*|Fax)\W*$", re.IGNORECASE)
_STARTS_WITH_NUMBER = re.compile(r"\W*[0-9]")


def barcodes(text: str) -> frozenset[str]:
    """Die Barcodes, die ein Text als solche nennt: hinter dem Wort in derselben Zeile, oder in den Zeilen
    danach, solange sie mit einer Zahl beginnen."""
    found: set[str] = set()
    listing = False
    for line in text.split("\n"):
        word = _CODE_WORD.search(line)
        listing = word is not None or (listing and _STARTS_WITH_NUMBER.match(line) is not None)
        if not listing:
            continue
        for number in _DIGITS.finditer(line, 0 if word is None else word.end()):
            code = _barcode(number.group())
            if code is not None and not _OTHER_NUMBER.search(
                line[max(0, number.start() - 20) : number.start()]
            ):
                found.add(code)
    return frozenset(found)


def _barcode(digits: str) -> str | None:
    """Der Barcode in einer Ziffernfolge, wie Stowly ihn speichert. Hinter ihm kann noch eine Zahl stehen
    („4006381333931 6 Stück“); ladeninterne (Präfix 2) gibt es in jedem Laden anders."""
    groups = digits.split(" ")
    for count in range(len(groups), 0, -1):
        code = "".join(groups[:count])
        if len(code) == 14 and code.startswith("0"):  # GTIN-14 der einzelnen Packung
            code = code[1:]
        barcode = normalize_barcode(code)
        if barcode is not None:
            return None if is_store_internal_barcode(barcode) else barcode
    return None
