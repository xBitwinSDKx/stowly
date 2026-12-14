"""Etiketten gestalten: aus der Gestaltung des Haushalts die Vorlagen (docs/plan-0.5.md, 1;
docs/plan-0.8.md, Teil 3; docs/etiketten.md, 3.1 bis 3.4).

``build_template(kind, paper, layout)`` erzeugt die Vorlage einer Etikettenart. Der Generator ist
deterministisch (gleiche Gestaltung, gleiche Vorlage, gleicher ``hash``) und braucht die
Brother-Bibliothek nicht: Er rechnet mit dem Papier-Katalog (``stowly_print.media``) und festen Maßen.

Anordnung, alles in Millimetern der Zeichenfläche und in Leserichtung:

* **Zeichenfläche** ist die druckbare Fläche des Papiers, auf 0,1 mm gerundet. Der Renderer bildet
  sie fast 1 : 1 ab; deshalb sind alle Größen echte Millimeter und auf jedem Papier dieselben.
* **Gedreht** (``turned``, seit 0.8.0): um 90° gegenüber der Lage, die das Papier vorgibt. Breite und
  Höhe tauschen, meist ergibt das ein Hochformat (29-mm-Rolle bei 50 mm Länge: 25,9 × 50 mm).
* **QR-Code links oder rechts:** ein Quadrat an der gewählten Seite, 0,5 mm vom Rand, senkrecht in der
  Mitte. Die Felder stehen untereinander daneben, 1,5 mm vom QR-Code bis 0,5 mm vor den anderen Rand.
* **QR-Code übereinander** (``stacked``, seit 0.8.0): Der QR-Code steht waagerecht in der Mitte, in der
  Spalte der Felder; die Felder nehmen die ganze Breite ein (je 0,5 mm vom Rand). Über ihm stehen die
  ersten ``split`` Einträge von ``fields`` (``null`` wie 0, mehr als da sind wie alle), unter ihm die
  übrigen, je mit 1,5 mm Abstand zum QR-Code. Steht nichts über ihm, steht er oben, 0,5 mm vom Rand;
  steht nichts unter ihm, ebenso unten. Zwischen Zeilen steht er so mittig, wie sie es zulassen; ganz
  ohne Zeilen in der Mitte.
* **Packungs-ID und Einlagerdatum** direkt nacheinander teilen sich eine Zeile: das erste links, das
  zweite rechtsbündig daneben. Übereinander nur auf derselben Seite des QR-Codes und nur, wenn das Datum
  in seiner kleinsten Schrift mit etwas Luft neben die ID passt, gemessen wie beim Rendern; sonst stehen sie
  untereinander.
* **Senkrecht:** Die letzte Zeile steht unten (0,8 mm Rand) und bekommt, wenn Platz ist, mindestens
  6,8 mm Höhe (die einer Packungs-ID in mittlerer Größe). Die Trennlinie steht mit je 0,6 mm Abstand
  darüber. Die übrigen Zeilen folgen ab 1,5 mm vom oberen Rand mit 0,2 mm Abstand; was an Höhe übrig
  bleibt, verteilt sich gleich über und unter ihnen. Eine einzelne Zeile steht in der Mitte.
  Übereinander gilt das je Band, über und unter dem QR-Code: Die unterste Textzeile ist die letzte
  Zeile ihres Bands (ganz unten bzw. direkt über dem QR-Code), aber nur, wenn in ihrem Band eine
  Textzeile über ihr steht. Nur dann gibt es die Trennlinie, und so steht sie nie direkt am QR-Code.
  Die Zeilen des anderen Bands stehen in seiner Mitte.
* **Wird es eng,** werden alle Zeilen gleichmäßig niedriger, höchstens bis auf eine Zeile in
  ``min_size``. Der Renderer verkleinert dann die Schrift bis ``min_size`` und kürzt zuletzt mit „…",
  wie bei den mitgelieferten Vorlagen. Reicht auch das nicht, gibt es einen Satz statt einer Vorlage
  (``LabelDesignError``), der sagt, was hilft (siehe „Sätze").
* **Schrift in mm** (``size_mm``, seit 0.8.0) gilt statt der Stufe. Die Untergrenze leitet der Generator
  aus den Stufen des Felds ab (``font_of``): zwischen zwei Stufen linear, unter der kleinsten und über
  der größten im Verhältnis dieser Stufe; auf 0,1 mm gerundet, nie unter 2,0 mm und nie über der Schrift.
  Die mm einer Stufe ergeben so genau ihre Untergrenze.
* **QR-Code in Punkten je Modul** (``module_px``, seit 0.8.0) gilt statt der Stufe: Das Feld des
  QR-Codes ist (Module + 2 × 3 Module Ruhezone) × ``module_px`` Punkte groß und in Millimetern der
  Zeichenfläche so bemessen, dass der Renderer genau ``module_px`` Punkte je Modul zeichnet.

Format 1 bleibt für die 62-mm-Endlosrolle ohne Drehung (bis 62 mm Länge): Das druckt auch ein
Druckdienst 0.4.0. Jedes andere Papier und jede Drehung, die das Papier vorgibt, ergibt Format 2 mit
``media.id`` und ``rotate``; gedrehte Etiketten ergeben Format 3, das ``rotate`` frei wählt, auch auf der
62-mm-Rolle (docs/etiketten.md, 3.4).

Die Vorgabe (``DEFAULT_DESIGN``) beschreibt die mitgelieferten Vorlagen. Für sie gilt die
mitgelieferte Vorlage selbst (``template_for``), mit ihrem ``hash``: Wer die Vorgabe speichert, ändert
nichts. ``build_template`` mit der Vorgabe ergibt eine Vorlage, die genauso aussieht (Test). Ohne die
Angaben seit 0.8.0 entsteht jede Vorlage Byte für Byte wie mit 0.7.1 (``test_label_golden.py``).

Geprüft wird jede Vorlage, bevor sie gilt (``check``): gerendert mit Grenzdaten, also langem Namen und
allen Feldern voll, seit 0.8.0 die Packungs-ID auch mit der breitesten, die es in ihrer kleinsten Schrift
gibt. Eine Packungs-ID oder ein Datum, das nur gekürzt passt, ist ein Fehler; verkleinerte oder gekürzte
Namen sind Hinweise für die Vorschau (``preview``).

Sätze: Passt eine Gestaltung nicht, sagt der Satz, was hilft, und nennt seit 0.8.0 nur, was an dieser
Stelle wirklich hilft. Ein Feld weglassen und kleiner wählen nennt er immer, ein größeres Papier zuletzt;
nur bei zu vielen Feldern übereinander nennt er kleiner wählen bloß, wenn alle Felder in der kleinsten
Schrift passen. Alles andere (länger, drehen, die andere Anordnung des QR-Codes, das kurze Datum, ein
kleinerer QR-Code; zwei Änderungen zusammen nur, wenn keine allein hilft) rechnet der Generator durch und
prüft es wie ``check``; ist der QR-Code selbst zu groß, genügt, dass er dort Platz hat. Hilft übereinander
nur ein kleinerer QR-Code, zeigt die Stelle (``loc``) auf ihn, nicht auf die Felder.
"""

import base64
import functools
import math
import re
import threading
from dataclasses import dataclass
from typing import Any

from stowly.contract import ids
from stowly.contract.api import (
    LABEL_FONT_MM_MIN,
    LABEL_LENGTH_MAX_MM,
    LABEL_QR_MODULE_PX_MIN,
    LABEL_QR_MODULES,
    LABEL_QR_QUIET_MODULES,
    ZONE_LABEL_FIELDS,
    LabelDateStyle,
    LabelDesign,
    LabelField,
    LabelFieldName,
    LabelKind,
    LabelLayout,
    LabelQr,
    LabelQrSide,
    LabelSize,
)
from stowly.contract.limits import LIMITS
from stowly_print import media as catalog
from stowly_print.render import Fonts, RenderError, render_with_report, to_png
from stowly_print.templates import load_builtin

PX_PER_MM = catalog.DPI / catalog.MM_PER_INCH

# --- Maße der Anordnung (mm) ---------------------------------------------------------------------

SIDE_MM = 0.5  # links und rechts zum Rand der Zeichenfläche; übereinander auch der QR-Code oben und unten
QR_GAP_MM = 1.5  # zwischen dem Feld des QR-Codes und den Feldern, daneben wie übereinander
TOP_MM = 1.5  # über der ersten Zeile
BOTTOM_MM = 0.8  # unter der letzten Zeile
ROW_GAP_MM = 0.2  # zwischen zwei Zeilen
DIVIDER_GAP_MM = 0.6  # zwischen der Trennlinie und den Zeilen darüber und darunter
DIVIDER_WIDTH_MM = 0.25
FOOTER_MIN_MM = 6.8  # Höhe der untersten Zeile, wenn Platz ist (Packungs-ID in mittlerer Größe)
COLUMN_MIN_MM = 12.0  # schmaler wird die Spalte der Felder nicht: Darunter passt kaum ein Wort

# Höhe einer Zeile in Vielfachen der Schriftgröße. Die Werte treffen die mitgelieferten Vorlagen: Name
# 2 Zeilen à 4,2 mm in 9,6 mm (16/7), MHD 4,2 mm in 5,2 mm, Packungs-ID 6,0 mm in 6,8 mm (17/15).
TITLE_LINE_EM = 8 / 7  # je Zeile des Namens
LINE_EM = 1.24  # eine Zeile Text mit Ober- und Unterlängen
ID_LINE_EM = 17 / 15  # Packungs-ID: nur Großbuchstaben und Ziffern
# Mindesthöhe: eine Zeile in min_size, mit Akzenten und Unterlängen bzw. nur Ziffern und Großbuchstaben.
MIN_LINE_EM = 1.2
MIN_FIXED_EM = 0.9
# Breite der Packungs-ID: fünf Zeichen der Festbreitenschrift (je 0,602 Geviert) und etwas Luft.
ID_WIDTH_EM = 3.07
# Breite des Einlagerdatums in DejaVu Sans (Ziffern 0,636 Geviert, Punkt 0,318): 13.11.2026 bzw. 13.11.26.
# Seit 0.8.0 für übereinander: Neben der ID braucht es so viel Platz in seiner kleinsten Schrift und etwas
# Luft, sonst stehen beide untereinander. Die schmale Spalte im Hochformat hat ihn oft nicht. Die Schätzung
# allein genügt nicht: Der Renderer setzt in ganzen Pixeln, und knapp am Rand braucht das Datum bis zu 0,23 mm
# mehr. Was sie durchlässt, wird deshalb noch gemessen (``_pair_fits``).
DATE_WIDTH_EM = {LabelDateStyle.LONG: 5.73, LabelDateStyle.SHORT: 4.46}
PAIR_SPARE_MM = 0.3

# --- Größen: feste Millimeter, auf jedem Papier dieselben ----------------------------------------


@dataclass(frozen=True)
class QrSize:
    """Das Feld des QR-Codes (samt Ruhezone) und die Ruhezone in Modulen."""

    size_mm: float
    quiet: int


# Die kleinste Stufe ergibt 6 Pixel je Modul (die Untergrenze des Renderers) und passt auf die
# schmalsten Papiere: 14 mm (Packung, Version 1) auf 17 mm breite Etiketten, 18,5 mm (Zone, Version 3)
# auf die 18-mm-Rolle. Dafür hat sie 3 Module Ruhezone; das Papier um die druckbare Fläche ist weiß.
# Mittel ist bei der Packung, groß bei der Zone die mitgelieferte Vorlage (9 bzw. 8 Pixel je Modul).
QR_SIZES: dict[LabelKind, dict[LabelSize, QrSize]] = {
    LabelKind.PACKAGE: {
        LabelSize.SMALL: QrSize(14.0, 3),
        LabelSize.MEDIUM: QrSize(24.0, 4),
        LabelSize.LARGE: QrSize(28.0, 4),
    },
    LabelKind.ZONE: {
        LabelSize.SMALL: QrSize(18.5, 3),
        LabelSize.MEDIUM: QrSize(23.0, 4),
        LabelSize.LARGE: QrSize(27.0, 4),
    },
}
# Module des QR-Codes ohne Ruhezone, wie im Vertrag (LABEL_QR_MODULES; docs/etiketten.md, 2): Packung
# Version 1, Zone Version 3.
QR_MODULES: dict[LabelKind, int] = {kind: LABEL_QR_MODULES[kind.value] for kind in LabelKind}
QR_MIN_MODULE_PX = LABEL_QR_MODULE_PX_MIN


@dataclass(frozen=True)
class FontSize:
    size: float  # Schriftgröße in mm
    min_size: float  # so klein darf der Renderer werden, bevor er kürzt


@dataclass(frozen=True)
class Style:
    """Wie ein Feld gedruckt wird."""

    font: str  # regular, bold, mono
    sizes: dict[LabelSize, FontSize]
    shape: str  # "title" (mehrere Zeilen), "text", "fixed" (Datum: nur Ziffern), "id"
    valign: str = "top"


def _sizes(small: tuple[float, float], medium: tuple[float, float], large: tuple[float, float]) -> dict:
    return {
        LabelSize.SMALL: FontSize(*small),
        LabelSize.MEDIUM: FontSize(*medium),
        LabelSize.LARGE: FontSize(*large),
    }


_SECONDARY = _sizes((2.4, 2.0), (2.8, 2.2), (3.4, 2.2))
_ZONE_SECONDARY = _sizes((2.6, 2.2), (3.2, 2.4), (4.0, 2.4))

# Die mittlere Größe (bei der Zone der große Name) ist die der mitgelieferten Vorlagen; das
# Einlagerdatum steht dort klein. Groß hat dieselbe Untergrenze wie mittel: „so groß, wie Platz ist".
STYLES: dict[LabelKind, dict[LabelFieldName, Style]] = {
    LabelKind.PACKAGE: {
        LabelFieldName.TITLE: Style("bold", _sizes((3.4, 2.6), (4.2, 3.0), (5.2, 3.0)), "title"),
        LabelFieldName.SUBTITLE: Style("regular", _SECONDARY, "text"),
        LabelFieldName.QUANTITY: Style("regular", _SECONDARY, "text"),
        LabelFieldName.BRAND: Style("regular", _SECONDARY, "text"),
        LabelFieldName.BEST_BEFORE: Style("bold", _sizes((3.2, 2.6), (4.2, 3.2), (5.2, 3.2)), "fixed"),
        LabelFieldName.STORED: Style("regular", _SECONDARY, "fixed"),
        LabelFieldName.ID: Style("mono", _sizes((4.8, 4.4), (6.0, 5.6), (7.2, 5.6)), "id"),
        LabelFieldName.ZONE: Style("regular", _SECONDARY, "text"),
        LabelFieldName.TEXT: Style("regular", _SECONDARY, "text"),
    },
    LabelKind.ZONE: {
        LabelFieldName.TITLE: Style(
            "bold", _sizes((4.2, 3.0), (5.6, 3.4), (7.0, 3.6)), "title", valign="middle"
        ),
        LabelFieldName.SUBTITLE: Style("regular", _ZONE_SECONDARY, "text"),
        LabelFieldName.TEXT: Style("regular", _ZONE_SECONDARY, "text"),
    },
}

# Feldnamen in Sätzen an den Anwender.
FIELD_NAMES: dict[LabelKind, dict[LabelFieldName, str]] = {
    LabelKind.PACKAGE: {
        LabelFieldName.TITLE: "Name",
        LabelFieldName.SUBTITLE: "Größe · Marke",
        LabelFieldName.QUANTITY: "Größe",
        LabelFieldName.BRAND: "Marke",
        LabelFieldName.BEST_BEFORE: "MHD",
        LabelFieldName.STORED: "Einlagerdatum",
        LabelFieldName.ID: "Packungs-ID",
        LabelFieldName.ZONE: "Zone",
        LabelFieldName.TEXT: "Eigener Text",
    },
    LabelKind.ZONE: {
        LabelFieldName.TITLE: "Name",
        LabelFieldName.SUBTITLE: "Lagerzone",  # die Zusatzzeile, wie in docs/etiketten.md, 3.2
        LabelFieldName.TEXT: "Eigener Text",
    },
}

# Felder, die nie gekürzt werden dürfen: Eine halbe Packungs-ID oder ein halbes Datum hilft niemandem.
FIXED_FIELDS = (LabelFieldName.ID, LabelFieldName.BEST_BEFORE, LabelFieldName.STORED)

# --- Vorgabe: die mitgelieferten Vorlagen als Gestaltung -----------------------------------------

DEFAULT_PAPER_ID = catalog.DEFAULT_PAPER_ID
DEFAULT_LAYOUTS: dict[LabelKind, LabelLayout] = {
    LabelKind.PACKAGE: LabelLayout(
        length_mm=29,
        qr=LabelQr(side=LabelQrSide.LEFT, size=LabelSize.MEDIUM),
        fields=[
            LabelField(field=LabelFieldName.TITLE, size=LabelSize.MEDIUM, lines=2),
            LabelField(field=LabelFieldName.SUBTITLE, size=LabelSize.MEDIUM),
            LabelField(field=LabelFieldName.BEST_BEFORE, size=LabelSize.MEDIUM),
            LabelField(field=LabelFieldName.ID, size=LabelSize.MEDIUM),
            LabelField(field=LabelFieldName.STORED, size=LabelSize.SMALL),
        ],
        date=LabelDateStyle.LONG,
        text="",
        divider=True,
    ),
    LabelKind.ZONE: LabelLayout(
        length_mm=29,
        qr=LabelQr(side=LabelQrSide.LEFT, size=LabelSize.LARGE),
        fields=[
            LabelField(field=LabelFieldName.TITLE, size=LabelSize.LARGE, lines=2),
            LabelField(field=LabelFieldName.SUBTITLE, size=LabelSize.MEDIUM),
        ],
        date=LabelDateStyle.LONG,
        text="",
        divider=True,
    ),
}
DEFAULT_DESIGN = LabelDesign(
    paper=DEFAULT_PAPER_ID,
    package=DEFAULT_LAYOUTS[LabelKind.PACKAGE],
    zone=DEFAULT_LAYOUTS[LabelKind.ZONE],
)

# --- Beispiel- und Grenzdaten --------------------------------------------------------------------

# Das Beispiel der Vorschau (data = null): ein langer Name, alle Felder gefüllt.
SAMPLE_DATA: dict[LabelKind, dict[str, str]] = {
    LabelKind.PACKAGE: {
        "qr": "STOWLY/P/A2B3C",
        "id": "A2B3C",
        "title": "Bio-Vollkorn-Spaghetti aus Hartweizengrieß",
        "subtitle": "500 g · Kornhaus",
        "quantity": "500 g",
        "brand": "Kornhaus",
        "best_before": "25.03.2027",
        "best_before_short": "25.03.27",
        "stored": "13.11.2026",
        "stored_short": "13.11.26",
        "zone": "Vorratsschrank im Keller",
    },
    LabelKind.ZONE: {
        "qr": "STOWLY/Z/3F2B8C1E5A474D099B6E0C1D2E3F4A5B",
        "title": "Vorratsschrank im Keller",
        "subtitle": "Lagerzone",
    },
}


def _long(text: str, limit: int) -> str:
    """Ein Text in voller Länge aus wiederholten Wörtern: wie ein echter, nur länger."""
    repeated = " ".join([text] * (limit // max(1, len(text)) + 2))
    return repeated[:limit].rstrip()


# Grenzdaten der Prüfung: alles so lang, wie die App es zulässt (LIMITS), Daten in langer Form. Ziffern sind
# gleich breit, und diese Daten sind in jeder Schrift ab 2 mm mindestens so breit wie jedes echte Datum. Bei der
# Packungs-ID genügt das nicht: Ihre Zeichen sind gleich breit, aber K, R und Y ragen in DejaVuSansMono-Bold bei
# manchen Größen um einen Punkt über ihre Zelle. Nur das letzte Zeichen zählt, keines ragt nach links. Deshalb
# prüft ``check`` die ID seit 0.8.0 auch mit der breitesten Endung (``_widest_id``); in den Untergrenzen der
# Stufen ist das „A2B3C" selbst (test_labels_layout.py).
LIMIT_DATA: dict[LabelKind, dict[str, str]] = {
    LabelKind.PACKAGE: {
        **SAMPLE_DATA[LabelKind.PACKAGE],
        "title": _long("Bio-Vollkorn-Spaghetti aus Hartweizengrieß mit Dinkel", 120),
        "subtitle": _long("1 Packung zu 500 g", 40) + " · " + _long("Kornhaus Feinkost", 80),
        "quantity": _long("1 Packung zu 500 g", 40),
        "brand": _long("Kornhaus Feinkost", 80),
        "zone": _long("Vorratsschrank im Keller", 60),
    },
    LabelKind.ZONE: {
        **SAMPLE_DATA[LabelKind.ZONE],
        "title": _long("Vorratsschrank im Keller links", 60),
    },
}

# So lang sind die Daten eines Etiketts höchstens, wenn sie aus der App kommen (LIMITS; docs/etiketten.md,
# 3.3). Die Vorschau nimmt nichts Längeres an: Der Vertrag erlaubt je Wert 500 Zeichen, und so lange Texte
# ließen den Renderer Sekunden rechnen, während er die Sperre für alle Etiketten hält. Schlüssel, die hier
# nicht stehen, übergeht die Vorschau.
_QR_MAX = len(ids.QR_ZONE_PREFIX) + 32  # der längere der beiden QR-Inhalte
_SUBTITLE_MAX = LIMITS["quantity"] + len(" · ") + LIMITS["brand"]
DATA_LIMITS: dict[LabelKind, dict[str, int]] = {
    LabelKind.PACKAGE: {
        "qr": _QR_MAX,
        "id": ids.PACKAGE_ID_LENGTH,
        "title": LIMITS["product_name"],
        "subtitle": _SUBTITLE_MAX,
        "quantity": LIMITS["quantity"],
        "brand": LIMITS["brand"],
        "zone": LIMITS["zone_name"],
        "best_before": len("TT.MM.JJJJ"),
        "stored": len("TT.MM.JJJJ"),
        "best_before_short": len("TT.MM.JJ"),
        "stored_short": len("TT.MM.JJ"),
    },
    LabelKind.ZONE: {"qr": _QR_MAX, "title": LIMITS["zone_name"], "subtitle": _SUBTITLE_MAX},
}
# Die Namen der Daten in Sätzen an den Anwender (Größe · Marke bzw. Lagerzone nach FIELD_NAMES).
_DATA_NAMES = {
    "qr": "QR-Inhalt",
    "id": "Packungs-ID",
    "title": "Name",
    "quantity": "Größe",
    "brand": "Marke",
    "zone": "Zone",
    "best_before": "MHD",
    "best_before_short": "MHD",
    "stored": "Einlagerdatum",
    "stored_short": "Einlagerdatum",
}


# --- Fehler und Ergebnis -------------------------------------------------------------------------


class LabelDesignError(Exception):
    """Die Gestaltung passt nicht. ``message`` ist ein deutscher Satz für den Anwender, ``loc`` die
    Stelle relativ zur Gestaltung einer Etikettenart (etwa ``("fields", 2)``); ``("paper",)`` meint
    das Papier, ``("data", schlüssel)`` die Daten der Vorschau."""

    def __init__(self, message: str, loc: tuple[str | int, ...] = ()) -> None:
        super().__init__(message)
        self.message = message
        self.loc = loc


UNKNOWN_PAPER = "Dieses Papier kennt Stowly nicht."
LENGTH_FIXED = "Gestanzte Etiketten haben eine feste Länge; eine eigene Länge geht nur bei Endlosrollen."
LENGTH_MISSING = "Für eine Endlosrolle fehlt die Länge des Etiketts."
LINES_ONLY_TITLE = "Die Zahl der Zeilen lässt sich nur beim Namen wählen."
TEXT_UNPRINTABLE = "Der eigene Text enthält Zeichen, die sich nicht drucken lassen."
NO_QR_FITS = (
    "Auf dieses Papier passt kein QR-Code, der sich sicher scannen lässt: ein breiteres Papier nehmen."
)
QR_TOO_SMALL = "Der QR-Code wäre zu klein, um sicher gescannt zu werden: größer wählen."
# Seit 0.8.0: Das Rechenbudget des Renderers reicht nicht. Mit den Grenzen des Vertrags kommt das nicht vor
# (test_labels_layout.py); der Satz ist die Rückfallebene.
TOO_ELABORATE = (
    "Das Etikett ist zu aufwendig zu setzen: eine kleinere Schrift wählen oder ein Feld weglassen."
)


@dataclass(frozen=True)
class Preview:
    """Ergebnis von ``preview``: das PNG so, wie man das Etikett liest, und die Hinweise."""

    png: bytes
    width_px: int
    height_px: int
    notes: list[str]

    def png_base64(self) -> str:
        return base64.b64encode(self.png).decode("ascii")


# --- Fläche ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Area:
    """Die Zeichenfläche eines Etiketts in Leserichtung."""

    paper: catalog.PaperSpec
    length_mm: float  # Länge in Laufrichtung: gewählt (endlos) bzw. die des Etiketts (gestanzt)
    rotate: int  # 0 oder 90 (docs/etiketten.md, 3.4)
    width_px: int
    height_px: int
    width_mm: float  # design.width_mm
    height_mm: float  # design.height_mm
    turned: bool = False  # seit 0.8.0: um 90° gegenüber der Lage, die das Papier vorgibt

    @property
    def scale(self) -> float:
        """Pixel je Millimeter der Zeichenfläche, so wie der Renderer sie abbildet."""
        return min(self.width_px / self.width_mm, self.height_px / self.height_mm)

    @property
    def format(self) -> int:
        """Format 3 für gedrehte Etiketten (seit 0.8.0); sonst Format 1 nur für die 62-mm-Endlosrolle ohne
        Drehung und Format 2 für alles andere."""
        if self.turned:
            return 3
        return 1 if self.paper.id == DEFAULT_PAPER_ID and self.rotate == 0 else 2


def area_of(spec: catalog.PaperSpec, length_mm: float | None, turned: bool = False) -> Area:
    """Die Fläche eines Papiers: quer zur Laufrichtung ``printable_width_px``, längs bei gestanzten
    ``printable_length_px``, bei Endlosrollen die gewählte Länge. Liegt das Etikett längs zur Rolle
    (``media.rotated``), ist die Leserichtung gedreht. ``turned`` (seit 0.8.0) dreht sie gegenüber dieser
    Lage um 90°: ``rotate`` ist dann 0, wo das Papier 90 verlangt, und umgekehrt; Breite und Höhe tauschen,
    so wie der Renderer die Fläche für dieses ``rotate`` rechnet (Format 3)."""
    across = spec.printable_width_px
    if spec.kind == catalog.DIE_CUT:
        along = int(spec.printable_length_px or 0)
        length = float(spec.length_mm or 0.0)
    else:
        length = float(length_mm or 0.0)
        along = catalog.mm_to_px(length)
    rotate = 90 if catalog.rotated(spec, length) else 0
    if turned:
        rotate = 90 - rotate
    width_px, height_px = (along, across) if rotate else (across, along)
    return Area(
        paper=spec,
        length_mm=length,
        rotate=rotate,
        width_px=width_px,
        height_px=height_px,
        width_mm=round(width_px / PX_PER_MM, 1),
        height_mm=round(height_px / PX_PER_MM, 1),
        turned=turned,
    )


# --- Der QR-Code -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Qr:
    """Das Feld des QR-Codes einer Gestaltung: Kante samt Ruhezone in mm der Zeichenfläche, Ruhezone in
    Modulen, und die Stelle der Gestaltung, die seine Größe bestimmt."""

    size_mm: float
    quiet: int
    loc: tuple[str, ...]


def qr_field_px(kind: LabelKind | str, module_px: int) -> int:
    """Kante des QR-Felds in Punkten bei ``module_px`` Punkten je Modul, samt Ruhezone
    (``LABEL_QR_QUIET_MODULES`` je Seite)."""
    return (QR_MODULES[LabelKind(kind)] + 2 * LABEL_QR_QUIET_MODULES) * module_px


def qr_field_mm(kind: LabelKind | str, module_px: int, area: Area) -> float:
    """Kante des QR-Felds in mm der Zeichenfläche, auf 0,01 mm aufgerundet: genau so groß, dass der Renderer
    ``module_px`` Punkte je Modul zeichnet. Die Zeichenfläche ist auf 0,1 mm gerundet, ihr Maßstab daher nicht
    genau 300 dpi; gerechnet wird mit dem des Renderers (``Area.scale``)."""
    kind = LabelKind(kind)
    modules = QR_MODULES[kind] + 2 * LABEL_QR_QUIET_MODULES
    size = math.ceil(qr_field_px(kind, module_px) / area.scale * 100 - 1e-6) / 100
    # Wie der Renderer: ganze Punkte je Modul, abgerundet. Rundet die Gleitkommarechnung knapp darunter,
    # hilft der nächste Hundertstel-Millimeter.
    while math.floor(size * area.scale / modules + 1e-6) < module_px:
        size = round(size + 0.01, 2)
    return size


def _qr_of(kind: LabelKind, qr: LabelQr, area: Area) -> _Qr:
    if qr.module_px is None:
        stage = QR_SIZES[kind][qr.size]
        return _Qr(stage.size_mm, stage.quiet, ("qr", "size"))
    return _Qr(qr_field_mm(kind, qr.module_px, area), LABEL_QR_QUIET_MODULES, ("qr", "module_px"))


def _smallest_qr(kind: LabelKind, qr: LabelQr, area: Area) -> float:
    """Das kleinste QR-Feld, das die Gestaltung wählen kann: die kleinste Stufe bzw. 6 Punkte je Modul."""
    if qr.module_px is None:
        return QR_SIZES[kind][LabelSize.SMALL].size_mm
    return qr_field_mm(kind, QR_MIN_MODULE_PX, area)


def _qr_fits(size_mm: float, area: Area, stacked: bool) -> bool:
    """Passt das Feld des QR-Codes? Daneben steht er senkrecht in der Mitte und 0,5 mm vom Rand der Seite,
    übereinander waagerecht in der Mitte und oben oder unten 0,5 mm vom Rand."""
    centered, anchored = (area.width_mm, area.height_mm) if stacked else (area.height_mm, area.width_mm)
    return size_mm <= centered + 1e-9 and size_mm + 2 * SIDE_MM <= anchored + 1e-9


# --- Prüfen der Gestaltung -----------------------------------------------------------------------


def paper_of(paper: str) -> catalog.PaperSpec:
    spec = catalog.paper(paper)
    if spec is None:
        raise LabelDesignError(UNKNOWN_PAPER, ("paper",))
    return spec


def _check_layout(kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout) -> None:
    """Was das Modell nicht prüfen kann: Länge zum Papier, erlaubte und doppelte Felder, Zeilen."""
    if spec.kind == catalog.DIE_CUT and layout.length_mm is not None:
        raise LabelDesignError(LENGTH_FIXED, ("length_mm",))
    if spec.kind == catalog.ENDLESS and layout.length_mm is None:
        raise LabelDesignError(LENGTH_MISSING, ("length_mm",))
    if not _printable(layout.text):
        raise LabelDesignError(TEXT_UNPRINTABLE, ("text",))
    seen: set[LabelFieldName] = set()
    names = FIELD_NAMES[kind]
    for index, entry in enumerate(layout.fields):
        if kind == LabelKind.ZONE and entry.field not in ZONE_LABEL_FIELDS:
            allowed = ", ".join(f"„{names[name]}“" for name in ZONE_LABEL_FIELDS)
            raise LabelDesignError(f"Auf Zonen-Etiketten gibt es nur {allowed}.", ("fields", index, "field"))
        if entry.field in seen:
            raise LabelDesignError(
                f"Das Feld „{names[entry.field]}“ steht doppelt in der Liste.", ("fields", index, "field")
            )
        seen.add(entry.field)
        if entry.lines is not None and entry.field != LabelFieldName.TITLE:
            raise LabelDesignError(LINES_ONLY_TITLE, ("fields", index, "lines"))


def _printable(text: str) -> bool:
    """Lässt sich der Text als UTF-8 schreiben? Einzelne Surrogate (aus JSON wie ``"\\ud800"``) nicht: Die
    Vorlage ließe sich dann weder hashen noch speichern."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


# --- Zeilen ----------------------------------------------------------------------------------------


def _round1(value: float) -> float:
    return round(value + 1e-9, 1)


def _ceil1(value: float) -> float:
    return math.ceil(value * 10 - 1e-6) / 10


def _floor2(value: float) -> float:
    return math.floor(value * 100 + 1e-6) / 100


def _mm(value: float) -> float:
    """Ein Maß für die Vorlage: auf 0,01 mm gerundet, ohne Rauschen aus der Gleitkommarechnung."""
    return round(value + 0.0, 2) + 0.0


def font_of(style: Style, entry: LabelField) -> FontSize:
    """Schrift und Untergrenze eines Felds: die Stufe, oder (seit 0.8.0) ``size_mm`` mit einer Untergrenze aus
    den Stufen. Zwischen zwei Stufen linear, unter der kleinsten und über der größten im Verhältnis dieser
    Stufe; auf 0,1 mm gerundet, nie unter ``LABEL_FONT_MM_MIN`` und nie über der Schrift. So ergeben die mm
    einer Stufe genau ihre Untergrenze, und eine große Schrift wird höchstens etwa im Verhältnis der großen
    Stufe kleiner, bevor der Renderer kürzt (Name einer Packung in 12 mm: bis 6,9 mm)."""
    if entry.size_mm is None:
        return style.sizes[entry.size]
    size = _mm(entry.size_mm)
    small, medium, large = (
        style.sizes[stage] for stage in (LabelSize.SMALL, LabelSize.MEDIUM, LabelSize.LARGE)
    )
    if size <= small.size:
        floor = size * small.min_size / small.size
    elif size >= large.size:
        floor = size * large.min_size / large.size
    else:
        lower, upper = (small, medium) if size <= medium.size else (medium, large)
        share = (size - lower.size) / (upper.size - lower.size)
        floor = lower.min_size + (upper.min_size - lower.min_size) * share
    return FontSize(size, min(size, max(LABEL_FONT_MM_MIN, _round1(floor))))


@dataclass(frozen=True)
class _Part:
    """Ein Feld, wie es in einer Zeile steht."""

    field: LabelFieldName
    index: int  # Stelle in layout.fields
    style: Style
    font: FontSize
    lines: int
    value: str
    when: str | None

    @property
    def natural(self) -> float:
        size = self.font.size
        if self.style.shape == "title":
            return self.lines * _round1(size * TITLE_LINE_EM)
        if self.style.shape == "id":
            return _round1(size * ID_LINE_EM)
        return _round1(size * LINE_EM)

    @property
    def minimum(self) -> float:
        factor = MIN_FIXED_EM if self.style.shape in ("id", "fixed") else MIN_LINE_EM
        return min(self.natural, _ceil1(self.font.min_size * factor))


@dataclass(frozen=True)
class _Row:
    parts: tuple[_Part, ...]  # ein Feld, oder Packungs-ID und Einlagerdatum zusammen

    @property
    def natural(self) -> float:
        return max(part.natural for part in self.parts)

    @property
    def minimum(self) -> float:
        return max(part.minimum for part in self.parts)


def _escape(text: str) -> str:
    """Fester Text in ``value``: Geschweifte Klammern stehen für Platzhalter und werden verdoppelt."""
    return text.replace("{", "{{").replace("}", "}}")


def _part(kind: LabelKind, layout: LabelLayout, index: int, entry: LabelField) -> _Part | None:
    style = STYLES[kind][entry.field]
    short = layout.date == LabelDateStyle.SHORT
    value: str
    when: str | None
    if entry.field == LabelFieldName.TEXT:
        if not layout.text.strip():
            return None  # ohne Text keine Zeile
        value, when = _escape(layout.text), None
    elif entry.field == LabelFieldName.BEST_BEFORE:
        key = "best_before_short" if short else "best_before"
        value, when = f"MHD {{{key}}}", key
    elif entry.field == LabelFieldName.STORED:
        key = "stored_short" if short else "stored"
        value, when = f"{{{key}}}", key
    elif entry.field in (LabelFieldName.TITLE, LabelFieldName.ID):
        # Wie in den mitgelieferten Vorlagen ohne „when": Name und ID gibt es immer.
        value, when = f"{{{entry.field.value}}}", None
    else:
        value, when = f"{{{entry.field.value}}}", entry.field.value
    lines = (entry.lines or 1) if entry.field == LabelFieldName.TITLE else 1
    return _Part(entry.field, index, style, font_of(style, entry), lines, value, when)


def _id_width(ident: _Part, width: float) -> float:
    """Breite der Packungs-ID in einer geteilten Zeile: ihre fünf Zeichen, höchstens die ganze Zeile."""
    return min(width, _round1(ident.font.size * ID_WIDTH_EM))


# Seit 0.8.0 misst der Generator das Einlagerdatum neben der Packungs-ID so, wie der Renderer es setzt: mit
# denselben Schriftdateien, aber eigenen Schriften und eigener Sperre. FreeType verträgt keinen gleichzeitigen
# Zugriff, und die Schriften des Renderers (``default_fonts``) gehören seiner Rendersperre. Jede Messung (Schrift,
# Größe, Text) geschieht nur einmal; danach kostet sie die Vorschau nichts mehr.
_MEASURE_FONTS = Fonts()
_MEASURE_LOCK = threading.Lock()


@functools.lru_cache(maxsize=256)
def _extent_px(font: str, size_px: int, text: str) -> int:
    """So viele Pixel braucht ``text`` in einer Zeile, wie beim Rendern."""
    with _MEASURE_LOCK:
        return _MEASURE_FONTS.face(font, size_px).extent(text)


@functools.lru_cache(maxsize=128)
def _widest_id(font: str, size_px: int) -> str | None:
    """Seit 0.8.0: die breiteste Packungs-ID in ``size_px`` Punkten, gemessen wie beim Rendern, also mit der
    Tinte; ``None``, wenn keine breiter ist als die der Grenzdaten. Nur die Endung zählt (``LIMIT_DATA``)."""
    limit = LIMIT_DATA[LabelKind.PACKAGE]["id"]
    with _MEASURE_LOCK:
        face = _MEASURE_FONTS.face(font, size_px)
        least = face.extent(limit)
        widths = {limit[:-1] + char: face.extent(limit[:-1] + char) for char in ids.PACKAGE_ID_ALPHABET}
    widest = max(widths, key=widths.__getitem__)
    return widest if widths[widest] > least else None


def _box_px(area: Area, x: float, w: float) -> int:
    """Breite eines Textkastens in Pixeln, so wie der Renderer sie aus der Vorlage rechnet: ``x`` und ``w`` auf
    0,01 mm wie in der Vorlage, die Zeichenfläche waagerecht in der Mitte des Etiketts, die Kanten auf ganze
    Pixel gerundet und auf das Etikett beschnitten."""
    scale = area.scale
    frame_left = (area.width_px - area.width_mm * scale) / 2
    x_mm, w_mm = _mm(x), _mm(w)
    left = round(frame_left + x_mm * scale)
    right = max(round(frame_left + (x_mm + w_mm) * scale), left + 1)
    return min(right, area.width_px) - max(left, 0)


def _pair_fits(first: _Part, second: _Part, area: Area, date: LabelDateStyle) -> bool:
    """Übereinander: Passt das Einlagerdatum in seiner kleinsten Schrift neben die Packungs-ID? Erst geschätzt,
    mit etwas Luft; dann, seit 0.8.0, gemessen wie beim Rendern, mit dem Datum der Grenzdaten: die Schrift in
    ganzen Pixeln, der Kasten so, wie ``_row_elements`` ihn setzt und der Renderer ihn rundet. So steht nie ein
    Datum neben der ID, das dort nur gekürzt passte; untereinander passt es dann vielleicht."""
    ident, stored = (first, second) if first.field == LabelFieldName.ID else (second, first)
    width = area.width_mm - 2 * SIDE_MM
    id_width = _id_width(ident, width)
    if width - id_width < DATE_WIDTH_EM[date] * stored.font.min_size + PAIR_SPARE_MM:
        return False
    # Wie in _row_elements: Das Datum steht im Rest der Zeile, rechts neben der ID oder links vor ihr.
    x = SIDE_MM + id_width if first is ident else SIDE_MM
    size_px = max(1, round(stored.font.min_size * area.scale))
    text = LIMIT_DATA[LabelKind.PACKAGE]["stored_short" if date == LabelDateStyle.SHORT else "stored"]
    return _extent_px(stored.style.font, size_px, text) <= _box_px(area, x, width - id_width)


def _pair(
    parts: list[_Part], area: Area | None = None, date: LabelDateStyle = LabelDateStyle.LONG
) -> list[_Row]:
    """Die Zeilen von oben nach unten. Packungs-ID und Einlagerdatum direkt nacheinander teilen sich eine;
    mit ``area`` (übereinander) nur, wenn das Datum daneben passt (``_pair_fits``)."""
    rows: list[_Row] = []
    pair = {LabelFieldName.ID, LabelFieldName.STORED}
    position = 0
    while position < len(parts):
        current = parts[position]
        following = parts[position + 1] if position + 1 < len(parts) else None
        if (
            following is not None
            and {current.field, following.field} == pair
            and (area is None or _pair_fits(current, following, area, date))
        ):
            rows.append(_Row((current, following)))
            position += 2
        else:
            rows.append(_Row((current,)))
            position += 1
    return rows


def _split(layout: LabelLayout) -> int:
    """Übereinander: so viele Einträge von ``fields`` stehen über dem QR-Code (``null`` wie 0, begrenzt auf
    die Zahl der Felder). Ein leerer eigener Text zählt mit, ergibt aber keine Zeile."""
    return min(layout.qr.split or 0, len(layout.fields))


def _rows(kind: LabelKind, layout: LabelLayout, area: Area) -> tuple[list[_Row], list[_Row]]:
    """Die Zeilen über und unter dem QR-Code; daneben stehen alle „unter" ihm. Übereinander teilen sich
    Packungs-ID und Einlagerdatum eine Zeile nur auf derselben Seite des QR-Codes."""
    parts = [
        part
        for index, entry in enumerate(layout.fields)
        if (part := _part(kind, layout, index, entry)) is not None
    ]
    if layout.qr.side != LabelQrSide.STACKED:
        return [], _pair(parts)
    split = _split(layout)
    above = [part for part in parts if part.index < split]
    below = [part for part in parts if part.index >= split]
    return _pair(above, area, layout.date), _pair(below, area, layout.date)


# --- Senkrecht -------------------------------------------------------------------------------------


class _Misfit(Exception):
    """Die Gestaltung passt so nicht aufs Papier. Den Satz, was hilft, sagt ``build_template``."""

    def __init__(self, loc: tuple[str | int, ...] = ("fields",)) -> None:
        super().__init__(loc)
        self.loc = loc


class _NoQr(_Misfit):
    """Nicht einmal der kleinste QR-Code hat Platz."""


class _QrTooLarge(_Misfit):
    """Der gewählte QR-Code hat keinen Platz."""


class _NoRoom(_Misfit):
    """Neben dem QR-Code bleibt keine Spalte für die Felder."""


class _Tight(_Misfit):
    """Auch in ihrer Mindesthöhe passen die Zeilen nicht."""


class _NoPair(_Misfit):
    """Neben der Packungs-ID bleibt in ihrer Zeile kein Platz für das Einlagerdatum (daneben)."""


def _fit(rows: list[_Row], available: float) -> list[float]:
    """Die Höhen der Zeilen: wie gewünscht, oder alle gleichmäßig niedriger bis zur Mindesthöhe."""
    natural = sum(row.natural for row in rows)
    if natural <= available + 1e-9:
        return [row.natural for row in rows]
    minimum = sum(row.minimum for row in rows)
    if minimum > available + 1e-9:
        raise _Tight
    share = (available - minimum) / (natural - minimum)
    return [_floor2(row.minimum + (row.natural - row.minimum) * share) for row in rows]


@dataclass(frozen=True)
class _Placed:
    row: _Row
    y: float
    height: float
    footer: bool


def _vertical(rows: list[_Row], area: Area, divider: bool) -> tuple[list[_Placed], float | None]:
    """Daneben: senkrechte Lage der Zeilen und der Trennlinie (``None`` = keine)."""
    height = area.height_mm
    if not rows:
        return [], None
    if len(rows) == 1:
        available = height - TOP_MM - BOTTOM_MM
        (single,) = _fit(rows, available)
        return [_Placed(rows[0], TOP_MM + (available - single) / 2, single, False)], None
    above_footer = 2 * DIVIDER_GAP_MM if divider else ROW_GAP_MM
    available = height - TOP_MM - BOTTOM_MM - ROW_GAP_MM * (len(rows) - 2) - above_footer
    heights = _fit(rows, available)
    slack = max(0.0, available - sum(heights))
    grow = min(slack, max(0.0, FOOTER_MIN_MM - heights[-1]))
    heights[-1] += grow
    slack -= grow
    footer_y = height - BOTTOM_MM - heights[-1]
    placed: list[_Placed] = []
    y = TOP_MM + slack / 2
    for row, row_height in zip(rows[:-1], heights[:-1], strict=True):
        placed.append(_Placed(row, y, row_height, False))
        y += row_height + ROW_GAP_MM
    placed.append(_Placed(rows[-1], footer_y, heights[-1], True))
    return placed, (footer_y - DIVIDER_GAP_MM if divider else None)


def _gaps(count: int, lined: bool) -> float:
    """Die Abstände zwischen ``count`` Zeilen eines Bands; mit Trennlinie über der letzten."""
    if count < 2:
        return 0.0
    return ROW_GAP_MM * (count - 2) + (2 * DIVIDER_GAP_MM if lined else ROW_GAP_MM)


def _band(
    rows: list[_Row], heights: list[float], top: float, bottom: float, *, footer: bool, lined: bool
) -> tuple[list[_Placed], float | None]:
    """Die Zeilen eines Bands zwischen ``top`` und ``bottom``. Mit ``footer`` steht die letzte unten und die
    übrigen in der Mitte darüber, wie daneben; sonst alle zusammen in der Mitte."""
    placed: list[_Placed] = []
    if footer:
        footer_y = bottom - heights[-1]
        block = sum(heights[:-1]) + ROW_GAP_MM * (len(rows) - 2)
        above_footer = 2 * DIVIDER_GAP_MM if lined else ROW_GAP_MM
        y = top + (footer_y - above_footer - top - block) / 2
        for row, row_height in zip(rows[:-1], heights[:-1], strict=True):
            placed.append(_Placed(row, y, row_height, False))
            y += row_height + ROW_GAP_MM
        placed.append(_Placed(rows[-1], footer_y, heights[-1], True))
        return placed, (footer_y - DIVIDER_GAP_MM if lined else None)
    y = top + (bottom - top - sum(heights) - ROW_GAP_MM * (len(rows) - 1)) / 2
    for row, row_height in zip(rows, heights, strict=True):
        placed.append(_Placed(row, y, row_height, False))
        y += row_height + ROW_GAP_MM
    return placed, None


def _stacked(
    above: list[_Row], below: list[_Row], qr_mm: float, area: Area, divider: bool
) -> tuple[list[_Placed], float, float | None]:
    """Übereinander: senkrechte Lage der Zeilen, des QR-Codes (``y``) und der Trennlinie (``None`` = keine).

    Die unterste Textzeile steht in ihrem Band unten und wächst wie daneben auf ``FOOTER_MIN_MM``, wenn in
    ihrem Band eine Textzeile über ihr steht; nur dann gibt es die Trennlinie. Wird es eng, werden die Zeilen
    beider Bänder gemeinsam niedriger."""
    height = area.height_mm
    if not above and not below:
        return [], (height - qr_mm) / 2, None
    footer = len(below if below else above) >= 2
    lined = footer and divider
    inner_above = _gaps(len(above), lined and not below)
    inner_below = _gaps(len(below), lined)
    top = TOP_MM if above else SIDE_MM
    bottom = BOTTOM_MM if below else SIDE_MM
    gaps = QR_GAP_MM * ((1 if above else 0) + (1 if below else 0))
    available = height - top - bottom - qr_mm - gaps - inner_above - inner_below
    heights = _fit(above + below, available)
    upper, lower = heights[: len(above)], heights[len(above) :]
    slack = max(0.0, available - sum(heights))
    if footer:
        last = lower if below else upper
        grow = min(slack, max(0.0, FOOTER_MIN_MM - last[-1]))
        last[-1] += grow
        slack -= grow
    if not above:
        qr_y = SIDE_MM
    elif not below:
        qr_y = height - SIDE_MM - qr_mm
    else:
        # So mittig wie möglich, ohne die Zeilen eines Bands enger zu stellen, als sie ohnehin stehen.
        lowest = TOP_MM + sum(upper) + inner_above + QR_GAP_MM
        qr_y = min(max((height - qr_mm) / 2, lowest), lowest + slack)
    placed: list[_Placed] = []
    line_y: float | None = None
    if above:
        placed, line_y = _band(
            above, upper, TOP_MM, qr_y - QR_GAP_MM, footer=footer and not below, lined=lined and not below
        )
    if below:
        band, band_line = _band(
            below, lower, qr_y + qr_mm + QR_GAP_MM, height - BOTTOM_MM, footer=footer, lined=lined
        )
        placed.extend(band)
        line_y = band_line if band_line is not None else line_y
    return placed, qr_y, line_y


# --- Die Vorlage ---------------------------------------------------------------------------------


def _text_element(
    part: _Part, x: float, y: float, w: float, h: float, *, align: str, valign: str
) -> dict[str, Any]:
    element: dict[str, Any] = {
        "type": "text",
        "x": _mm(x),
        "y": _mm(y),
        "w": _mm(w),
        "h": _mm(h),
        "value": part.value,
        "font": part.style.font,
        "size": part.font.size,
        "min_size": part.font.min_size,
    }
    if part.lines > 1:
        element["max_lines"] = part.lines
    if align != "left":
        element["align"] = align
    if valign != "top":
        element["valign"] = valign
    if part.when is not None:
        element["when"] = part.when
    return element


def _row_elements(placed: _Placed, left: float, right: float) -> list[dict[str, Any]]:
    width = right - left
    parts = placed.row.parts
    if len(parts) == 1:
        (part,) = parts
        # Die unterste Zeile ist oft höher als ihre Schrift: Dort steht der Text in der Mitte.
        valign = "middle" if placed.footer else part.style.valign
        return [_text_element(part, left, placed.y, width, placed.height, align="left", valign=valign)]
    # Packungs-ID und Einlagerdatum: die ID so breit wie ihre fünf Zeichen, das Datum im Rest.
    first, second = parts
    ident = first if first.field == LabelFieldName.ID else second
    id_width = _id_width(ident, width)
    if width - id_width < 1.0:
        raise _NoPair(("fields", second.index))
    first_width = id_width if first is ident else width - id_width
    return [
        _text_element(first, left, placed.y, first_width, placed.height, align="left", valign="middle"),
        _text_element(
            second,
            left + first_width,
            placed.y,
            width - first_width,
            placed.height,
            align="right",
            valign="middle",
        ),
    ]


def _media(area: Area) -> dict[str, Any]:
    def number(value: float) -> float | int:
        return int(value) if float(value).is_integer() else value

    return {
        "id": area.paper.id,
        "kind": area.paper.kind,
        "width_mm": number(area.paper.width_mm),
        "length_mm": number(area.length_mm),
    }


def _qr_element(qr: _Qr, x: float, y: float) -> dict[str, Any]:
    return {
        "type": "qr",
        "x": _mm(x),
        "y": _mm(y),
        "size": _mm(qr.size_mm),
        "value": "{qr}",
        "ec": "Q",
        "quiet": qr.quiet,
        "min_module_px": QR_MIN_MODULE_PX,
    }


def _line(left: float, right: float, y: float) -> dict[str, Any]:
    return {
        "type": "line",
        "x1": _mm(left),
        "y1": _mm(y),
        "x2": _mm(right),
        "y2": _mm(y),
        "width": DIVIDER_WIDTH_MM,
    }


def _generate(kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout) -> dict[str, Any]:
    """Die Vorlage ohne Sätze: ``_Misfit``, wenn sie so nicht aufs Papier passt (was hilft, sagt
    ``build_template``), ``LabelDesignError`` für das, was keine andere Lage ändert."""
    area = area_of(spec, layout.length_mm, layout.turned)
    stacked = layout.qr.side == LabelQrSide.STACKED
    qr = _qr_of(kind, layout.qr, area)
    if not _qr_fits(_smallest_qr(kind, layout.qr, area), area, stacked):
        raise _NoQr(qr.loc)
    if not _qr_fits(qr.size_mm, area, stacked):
        raise _QrTooLarge(qr.loc)
    if layout.qr.module_px is None:
        modules = QR_MODULES[kind] + 2 * qr.quiet
        if math.floor(qr.size_mm * area.scale / modules + 1e-6) < QR_MIN_MODULE_PX:
            raise LabelDesignError(QR_TOO_SMALL, ("qr", "size"))

    above, below = _rows(kind, layout, area)
    if stacked:
        left, right = SIDE_MM, area.width_mm - SIDE_MM
        placed, qr_y, line_y = _stacked(above, below, qr.size_mm, area, layout.divider)
        elements = [_qr_element(qr, (area.width_mm - qr.size_mm) / 2, qr_y)]
    else:
        if layout.qr.side == LabelQrSide.LEFT:
            qr_x = SIDE_MM
            left, right = SIDE_MM + qr.size_mm + QR_GAP_MM, area.width_mm - SIDE_MM
        else:
            qr_x = area.width_mm - SIDE_MM - qr.size_mm
            left, right = SIDE_MM, area.width_mm - SIDE_MM - qr.size_mm - QR_GAP_MM
        elements = [_qr_element(qr, qr_x, (area.height_mm - qr.size_mm) / 2)]
        if below and right - left < COLUMN_MIN_MM - 1e-9:
            raise _NoRoom(qr.loc)
        placed, line_y = _vertical(below, area, layout.divider)
    for entry in placed:
        if entry.footer and line_y is not None:
            elements.append(_line(left, right, line_y))
        elements.extend(_row_elements(entry, left, right))

    template: dict[str, Any] = {"schema": area.format, "name": kind.value, "media": _media(area)}
    if area.format != 1:
        template["rotate"] = area.rotate
    template["design"] = {"width_mm": area.width_mm, "height_mm": area.height_mm}
    template["elements"] = elements
    return template


def build_template(kind: LabelKind | str, paper: str, layout: LabelLayout) -> dict[str, Any]:
    """Die Vorlage einer Etikettenart aus Papier und Gestaltung (docs/etiketten.md, 3.4).

    Deterministisch; gerendert wird nur, um einem Satz zu sagen, was hilft. ``LabelDesignError`` mit einem
    Satz, wenn die Gestaltung nicht zum Papier passt: unbekanntes Papier, Länge bei gestanzten bzw. fehlend
    bei Endlosrollen, ein Feld, das es auf Zonen-Etiketten nicht gibt, ein doppeltes Feld, Zeilen außerhalb
    des Namens, ein zu großer QR-Code, zu wenig Platz daneben oder zu viele Felder für die Höhe.
    """
    kind = LabelKind(kind)
    spec = paper_of(paper)
    _check_layout(kind, spec, layout)
    try:
        return _generate(kind, spec, layout)
    except _Misfit as misfit:
        message, loc = _explain(misfit, kind, spec, layout)
        raise LabelDesignError(message, loc) from None


# --- Sätze: was hilft ------------------------------------------------------------------------------


_LONGER = "das Etikett länger machen"


def _join(advice: list[str]) -> str:
    return advice[0] if len(advice) == 1 else f"{', '.join(advice[:-1])} oder {advice[-1]}"


def _turn_word(layout: LabelLayout) -> str:
    return "nicht drehen" if layout.turned else "drehen"


def _mode_word(layout: LabelLayout) -> str:
    """Die andere Anordnung des QR-Codes."""
    return "neben die Felder stellen" if layout.qr.side == LabelQrSide.STACKED else "übereinander stellen"


def _toggled(layout: LabelLayout) -> LabelLayout:
    return layout.model_copy(update={"turned": not layout.turned})


def _rearranged(layout: LabelLayout) -> LabelLayout:
    """Die andere Anordnung: übereinander mit dem QR-Code oben, sonst links daneben."""
    side = LabelQrSide.LEFT if layout.qr.side == LabelQrSide.STACKED else LabelQrSide.STACKED
    return layout.model_copy(update={"qr": layout.qr.model_copy(update={"side": side, "split": None})})


def _smaller(layout: LabelLayout) -> LabelLayout | None:
    """Dieselbe Gestaltung mit dem kleinsten QR-Code; ``None``, wenn er schon der kleinste ist."""
    qr = layout.qr
    if qr.module_px is not None:
        update: dict[str, Any] = {"module_px": QR_MIN_MODULE_PX}
        smallest = qr.module_px <= QR_MIN_MODULE_PX
    else:
        update = {"size": LabelSize.SMALL}
        smallest = qr.size == LabelSize.SMALL
    return None if smallest else layout.model_copy(update={"qr": qr.model_copy(update=update)})


def _longer(spec: catalog.PaperSpec, layout: LabelLayout) -> list[LabelLayout]:
    """Längere Etiketten derselben Endlosrolle: so lang, wie die Lage gleich bleibt, und so lang wie
    möglich (dann liegt das Etikett womöglich quer)."""
    if spec.kind != catalog.ENDLESS or layout.length_mm is None:
        return []
    lengths = sorted({min(LABEL_LENGTH_MAX_MM, math.floor(spec.width_mm)), LABEL_LENGTH_MAX_MM})
    return [
        layout.model_copy(update={"length_mm": length}) for length in lengths if length > layout.length_mm
    ]


def _works(kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout) -> bool:
    """Ergibt die Gestaltung eine Vorlage, die ``check`` besteht? Ohne Sätze, für die Sätze."""
    try:
        template = _generate(kind, spec, layout)
        return _cut_fixed(kind, template, area_of(spec, layout.length_mm, layout.turned)) is None
    except (_Misfit, LabelDesignError):
        return False


def _elsewhere(kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout) -> list[str]:
    """Was in der anderen Lage oder Anordnung passt: drehen, übereinander bzw. daneben, oder beides."""
    advice = []
    if _works(kind, spec, _toggled(layout)):
        advice.append(_turn_word(layout))
    if _works(kind, spec, _rearranged(layout)):
        advice.append(_mode_word(layout))
    if not advice and _works(kind, spec, _rearranged(_toggled(layout))):
        advice.append(f"{_turn_word(layout)} und {_mode_word(layout)}")
    return advice


def _longer_works(kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout) -> bool:
    return any(_works(kind, spec, candidate) for candidate in _longer(spec, layout))


def _turned_longer(kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout, longer: str) -> list[str]:
    """Gedreht und länger zugleich, wenn weder das eine noch das andere allein hilft: etwa die 29-mm-Rolle bei
    29 mm Länge, die alle Felder erst hochkant und länger über- und untereinander trägt."""
    if _longer_works(kind, spec, _toggled(layout)):
        return [f"{_turn_word(layout)} und {longer}"]
    return []


def _tiny(layout: LabelLayout) -> LabelLayout:
    """Dieselbe Gestaltung mit allen Feldern in der kleinsten Schrift."""
    fields = [entry.model_copy(update={"size_mm": LABEL_FONT_MM_MIN}) for entry in layout.fields]
    return layout.model_copy(update={"fields": fields})


def _shrinking(kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout) -> tuple[bool, bool]:
    """Übereinander, wenn die Felder nicht in die Höhe passen: Helfen alle Felder in der kleinsten Schrift, und
    hilft der kleinste QR-Code? Jedes für sich (seit 0.8.0)."""
    smaller = _smaller(layout)
    return _works(kind, spec, _tiny(layout)), smaller is not None and _works(kind, spec, smaller)


def _tight_message(
    kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout, *, fonts: bool = True, qr: bool = False
) -> str:
    """Zu viele Felder für die Höhe: weglassen hilft immer, dazu länger, drehen oder die andere Anordnung, wo
    das wirklich passt, und erst wenn nichts davon allein hilft, gedreht und länger. „Zu kurz" heißt es, wo
    länger allein hilft. Kleiner wählen nennt der Satz mit ``fonts``, daneben wie bis 0.7.1 immer;
    „QR-Code kleiner wählen" mit ``qr``, nur übereinander (``_shrinking``)."""
    advice = ["ein Feld weglassen"]
    if fonts:
        advice.append("kleiner wählen")
    if qr:
        advice.append("QR-Code kleiner wählen")
    longer = _longer_works(kind, spec, layout)
    if longer:
        advice.append("länger machen")
    elsewhere = _elsewhere(kind, spec, layout)
    advice.extend(elsewhere)
    if not longer and not elsewhere:
        advice.extend(_turned_longer(kind, spec, layout, "länger machen"))
    return f"Für so viele Felder ist das Etikett zu {'kurz' if longer else 'klein'}: {_join(advice)}."


def _no_room_message(kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout) -> str:
    """Neben dem QR-Code bleibt keine Spalte: ein kleinerer QR-Code, die andere Lage oder Anordnung, länger,
    sonst gedreht und länger; passt nichts davon, bleibt nur, alle Felder auszuschalten. Ein größeres Etikett
    hilft immer."""
    advice = []
    smaller = _smaller(layout)
    if smaller is not None and _works(kind, spec, smaller):
        advice.append("QR-Code kleiner wählen")
    elsewhere = _elsewhere(kind, spec, layout)
    advice.extend(elsewhere)
    longer = _longer_works(kind, spec, layout)
    if longer:
        advice.append(_LONGER)
    if not longer and not elsewhere:
        advice.extend(_turned_longer(kind, spec, layout, _LONGER))
    if not advice:
        advice.append("alle Felder ausschalten")
    advice.append("ein größeres Etikett nehmen")
    return f"Neben dem QR-Code bleibt zu wenig Platz für die Felder: {_join(advice)}."


def _fixed_message(
    kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout, field: LabelFieldName, *, together: bool
) -> str:
    """Eine Packungs-ID oder ein Datum passte nur gekürzt: kleiner wählen hilft immer, dazu das kurze Datum,
    ein kleinerer QR-Code daneben, die andere Lage oder Anordnung, ein längeres Etikett (seit 0.8.0), sonst
    gedreht und länger, wo das wirklich passt, und zwischen ID und Einlagerdatum ein anderes Feld."""
    if together:
        subject = "Packungs-ID und Einlagerdatum passen nicht nebeneinander"
    elif field == LabelFieldName.ID:
        subject = "Die Packungs-ID passt nicht in ihre Zeile"
    elif field == LabelFieldName.BEST_BEFORE:
        subject = "Das MHD passt nicht in seine Zeile"
    else:
        subject = "Das Einlagerdatum passt nicht in seine Zeile"
    advice = ["kleiner wählen"]
    if (
        field != LabelFieldName.ID
        and layout.date == LabelDateStyle.LONG
        and _works(kind, spec, layout.model_copy(update={"date": LabelDateStyle.SHORT}))
    ):
        advice.append("das kurze Datum nehmen")
    smaller = _smaller(layout)
    if layout.qr.side != LabelQrSide.STACKED and smaller is not None and _works(kind, spec, smaller):
        advice.append("den QR-Code verkleinern")
    elsewhere = _elsewhere(kind, spec, layout)
    advice.extend(elsewhere)
    longer = _longer_works(kind, spec, layout)
    if longer:
        advice.append(_LONGER)
    if not longer and not elsewhere:
        advice.extend(_turned_longer(kind, spec, layout, _LONGER))
    if together:
        advice.append("ein Feld dazwischen stellen")
    return f"{subject}: {_join(advice)}."


def _qr_advice(kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout) -> list[str]:
    """Wo der QR-Code Platz hätte: kleiner, in der anderen Lage oder Anordnung (wenn nötig auch kleiner),
    auf einem längeren Etikett. Hier genügt, dass er selbst passt; für die Felder sagt es der nächste Satz."""
    stacked = layout.qr.side == LabelQrSide.STACKED
    area = area_of(spec, layout.length_mm, layout.turned)

    def fits(where: Area, mode: bool, smallest: bool = False) -> bool:
        size = _smallest_qr(kind, layout.qr, where) if smallest else _qr_of(kind, layout.qr, where).size_mm
        return _qr_fits(size, where, mode)

    advice = []
    smaller = _smaller(layout) is not None and fits(area, stacked, smallest=True)
    if smaller:
        advice.append("kleiner wählen")
    other = area_of(spec, layout.length_mm, not layout.turned)
    for where, mode, word in ((other, stacked, _turn_word(layout)), (area, not stacked, _mode_word(layout))):
        if fits(where, mode):
            advice.append(word)
        elif not smaller and fits(where, mode, smallest=True):
            advice.append(f"{word} und kleiner wählen")
    if any(
        fits(area_of(spec, candidate.length_mm, layout.turned), stacked)
        for candidate in _longer(spec, layout)
    ):
        advice.append(_LONGER)
    return advice


def _explain(
    misfit: _Misfit, kind: LabelKind, spec: catalog.PaperSpec, layout: LabelLayout
) -> tuple[str, tuple[str | int, ...]]:
    """Der Satz zu einem ``_Misfit`` und die Stelle, an der man etwas ändern muss."""
    if isinstance(misfit, _Tight):
        if layout.qr.side != LabelQrSide.STACKED:
            return _tight_message(kind, spec, layout), ("fields",)
        # Übereinander nimmt der QR-Code den Feldern Höhe, und oft hilft nur ein kleinerer. Dann zeigt die
        # Stelle auf ihn, nicht auf die Felder (seit 0.8.0).
        fonts, qr = _shrinking(kind, spec, layout)
        loc = _qr_loc(layout) if qr and not fonts else ("fields",)
        return _tight_message(kind, spec, layout, fonts=fonts, qr=qr), loc
    if isinstance(misfit, _NoRoom):
        return _no_room_message(kind, spec, layout), misfit.loc
    if isinstance(misfit, _NoPair):
        return _fixed_message(kind, spec, layout, LabelFieldName.ID, together=True), misfit.loc
    advice = _qr_advice(kind, spec, layout)
    if isinstance(misfit, _NoQr):
        # Daneben und ungedreht wie bis 0.7.1: Es liegt am Papier. Sonst nur, wenn auch keine andere Lage
        # oder Anordnung Platz hätte.
        if (not layout.turned and layout.qr.side != LabelQrSide.STACKED) or not advice:
            return NO_QR_FITS, ("paper",)
    if _LONGER not in advice:
        advice.append("ein größeres Papier nehmen")
    return f"Der QR-Code ist für dieses Etikett zu groß: {_join(advice)}.", misfit.loc


def is_default(kind: LabelKind | str, paper: str, layout: LabelLayout) -> bool:
    """Entspricht die Gestaltung einer Etikettenart der mitgelieferten Vorlage? Die Angaben seit 0.8.0 nur in
    ihrer Vorgabe (``turned`` false, ``module_px``, ``split`` und ``size_mm`` null)."""
    return paper == DEFAULT_PAPER_ID and layout == DEFAULT_LAYOUTS[LabelKind(kind)]


def template_for(kind: LabelKind | str, paper: str, layout: LabelLayout) -> dict[str, Any]:
    """Die Vorlage, die für eine Gestaltung gilt: bei der Vorgabe die mitgelieferte (gleicher ``hash``,
    Speichern der Vorgabe ändert nichts), sonst die erzeugte."""
    kind = LabelKind(kind)
    if is_default(kind, paper, layout):
        return load_builtin(kind.value)
    return build_template(kind, paper, layout)


# --- Prüfen durch Rendern und Hinweise -----------------------------------------------------------

_PLACEHOLDER = re.compile(r"\{\{|\}\}|\{([A-Za-z_][A-Za-z0-9_]*)\}")
_DATA_FIELDS = {
    "title": LabelFieldName.TITLE,
    "subtitle": LabelFieldName.SUBTITLE,
    "quantity": LabelFieldName.QUANTITY,
    "brand": LabelFieldName.BRAND,
    "best_before": LabelFieldName.BEST_BEFORE,
    "best_before_short": LabelFieldName.BEST_BEFORE,
    "stored": LabelFieldName.STORED,
    "stored_short": LabelFieldName.STORED,
    "id": LabelFieldName.ID,
    "zone": LabelFieldName.ZONE,
}


def field_of(element: dict[str, Any]) -> LabelFieldName:
    """Welches Feld ein Textelement zeigt: nach dem ersten Platzhalter, ohne einen der eigene Text."""
    value = element.get("value")
    for match in _PLACEHOLDER.finditer(value if isinstance(value, str) else ""):
        name = match.group(1)
        if name is not None:
            return _DATA_FIELDS.get(name, LabelFieldName.TEXT)
    return LabelFieldName.TEXT


def _render(
    template: dict[str, Any], data: dict[str, str], qr_loc: tuple[str, ...] = ("qr", "size")
) -> tuple[Any, list[Any]]:
    """Rendern ohne Drucker: Format 2 und 3 in der Fläche des Papiers der Vorlage, so wie man es liest."""
    try:
        return render_with_report(template, data)
    except RenderError as exc:
        message = str(exc)
        if "QR-Code" in message and "Modul" in message:
            raise LabelDesignError(QR_TOO_SMALL, qr_loc) from exc
        if message.startswith("Das Etikett ist zu aufwendig"):
            raise LabelDesignError(TOO_ELABORATE, ("fields",)) from exc
        raise LabelDesignError(f"Das Etikett lässt sich so nicht drucken: {message}") from exc


def _truncated_fixed(template: dict[str, Any], report: list[Any]) -> LabelFieldName | None:
    """Das erste Feld, das nie gekürzt werden darf und doch gekürzt wurde."""
    elements = template["elements"]
    for placed in report:
        if placed.type == "text" and placed.drawn and placed.truncated:
            field = field_of(elements[placed.index])
            if field in FIXED_FIELDS:
                return field
    return None


def _cut_at_widest(template: dict[str, Any], scale: float) -> bool:
    """Seit 0.8.0: Wird die Packungs-ID gekürzt, wenn sie die breiteste ist, die es in ihrer kleinsten Schrift gibt?
    Gerendert wird nur, wenn diese breiter ist als die der Grenzdaten (``_widest_id``), und nur das Element der ID:
    Der Renderer setzt jedes Element für sich, und die übrigen sind mit den Grenzdaten schon geprüft."""
    for element in template["elements"]:
        if element.get("type") != "text" or field_of(element) != LabelFieldName.ID:
            continue
        size = element["size"]
        # Wie der Renderer: Zuletzt versucht er ``min_size`` in ganzen Punkten; passt die ID dort nicht, kürzt er.
        low = min(size, element.get("min_size", size))
        widest = _widest_id(element.get("font", "regular"), max(1, round(low * scale)))
        if widest is None:
            continue
        probe = {**template, "elements": [element]}
        data = {**LIMIT_DATA[LabelKind.PACKAGE], "id": widest, "qr": ids.package_qr(widest)}
        _image, report = _render(probe, data)
        if _truncated_fixed(probe, report) is not None:
            return True
    return False


def _cut_fixed(
    kind: LabelKind, template: dict[str, Any], area: Area, qr_loc: tuple[str, ...] = ("qr", "size")
) -> LabelFieldName | None:
    """Das erste Feld, das nie gekürzt werden darf und mit den Grenzdaten doch gekürzt wird; seit 0.8.0 auch die
    Packungs-ID, die erst mit der breitesten ID gekürzt wird (``_cut_at_widest``)."""
    _image, report = _render(template, LIMIT_DATA[kind], qr_loc)
    field = _truncated_fixed(template, report)
    if field is None and kind == LabelKind.PACKAGE and _cut_at_widest(template, area.scale):
        return LabelFieldName.ID
    return field


def _shares_row(kind: LabelKind, layout: LabelLayout, area: Area) -> bool:
    """Teilen sich Packungs-ID und Einlagerdatum eine Zeile?"""
    above, below = _rows(kind, layout, area)
    return any(len(row.parts) == 2 for row in above + below)


def _index_of(layout: LabelLayout, field: LabelFieldName) -> int | None:
    return next((index for index, entry in enumerate(layout.fields) if entry.field == field), None)


def _qr_loc(layout: LabelLayout) -> tuple[str, ...]:
    return ("qr", "size") if layout.qr.module_px is None else ("qr", "module_px")


def check(kind: LabelKind | str, paper: str, layout: LabelLayout) -> dict[str, Any]:
    """Die Vorlage einer Etikettenart, geprüft: erzeugt (``template_for``) und mit Grenzdaten gerendert, seit
    0.8.0 die Packungs-ID auch mit der breitesten, die es in ihrer kleinsten Schrift gibt (``_cut_fixed``).

    ``LabelDesignError`` mit Satz, wenn die Gestaltung nicht passt, der Renderer scheitert (etwa ein
    QR-Code unter 6 Pixeln je Modul) oder eine Packungs-ID oder ein Datum nur gekürzt passt.
    """
    kind = LabelKind(kind)
    template = template_for(kind, paper, layout)
    # Papier und Länge passen: Das hat ``template_for`` geprüft, oder es ist die Vorgabe.
    spec = paper_of(paper)
    area = area_of(spec, layout.length_mm, layout.turned)
    field = _cut_fixed(kind, template, area, _qr_loc(layout))
    if field is None:
        return template
    # Die mitgelieferten Vorlagen bestehen die Prüfung: Hier ist es eine erzeugte, und die Felder passen.
    together = field in (LabelFieldName.ID, LabelFieldName.STORED) and _shares_row(kind, layout, area)
    index = _index_of(layout, field)
    raise LabelDesignError(
        _fixed_message(kind, spec, layout, field, together=together),
        ("fields",) if index is None else ("fields", index),
    )


def check_design(design: LabelDesign) -> dict[LabelKind, dict[str, Any]]:
    """Beide Vorlagen einer Gestaltung, geprüft. Die Stelle eines Fehlers beginnt mit der Etikettenart
    (``("package", "fields", 2)``) oder ist ``("paper",)``."""
    paper_of(design.paper)
    templates: dict[LabelKind, dict[str, Any]] = {}
    for kind in LabelKind:
        try:
            templates[kind] = check(kind, design.paper, getattr(design, kind.value))
        except LabelDesignError as exc:
            if exc.loc[:1] == ("paper",):
                raise
            raise LabelDesignError(exc.message, (kind.value, *exc.loc)) from exc
    return templates


def _decimal(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def notes_of(kind: LabelKind | str, template: dict[str, Any], report: list[Any]) -> list[str]:
    """Was nur verkleinert oder gekürzt passt, als Sätze: „Name auf 3,0 mm verkleinert und gekürzt."."""
    kind = LabelKind(kind)
    notes: list[str] = []
    elements = template["elements"]
    for placed in report:
        if placed.type != "text" or not placed.drawn:
            continue
        element = elements[placed.index]
        size = element.get("size")
        shrunk = (
            isinstance(size, (int, float)) and placed.size_mm is not None and placed.size_mm < size - 1e-9
        )
        if not shrunk and not placed.truncated:
            continue
        name = FIELD_NAMES[kind].get(field_of(element), "Eigener Text")
        if shrunk and placed.truncated:
            note = f"{name} auf {_decimal(placed.size_mm)} mm verkleinert und gekürzt."
        elif shrunk:
            note = f"{name} auf {_decimal(placed.size_mm)} mm verkleinert."
        else:
            note = f"{name} gekürzt."
        if note not in notes:
            notes.append(note)
    return notes


def preview_data(kind: LabelKind | str, data: dict[str, str]) -> dict[str, str]:
    """Die Daten der Vorschau, so wie die App sie schickt (``DATA_LIMITS``): Längeres und Zeichen, die sich
    nicht drucken lassen, lehnt ``LabelDesignError`` mit Satz ab (Stelle ``("data", schlüssel)``);
    unbekannte Schlüssel fallen weg."""
    kind = LabelKind(kind)
    limits = DATA_LIMITS[kind]
    checked: dict[str, str] = {}
    for key, value in data.items():
        limit = limits.get(key)
        if limit is None:
            continue
        name = FIELD_NAMES[kind][LabelFieldName.SUBTITLE] if key == "subtitle" else _DATA_NAMES[key]
        if len(value) > limit:
            raise LabelDesignError(
                f"Zu lang für ein Etikett: {name} höchstens {limit} Zeichen.", ("data", key)
            )
        if not _printable(value):
            raise LabelDesignError(f"{name} enthält Zeichen, die sich nicht drucken lassen.", ("data", key))
        checked[key] = value
    return checked


def preview(kind: LabelKind | str, paper: str, layout: LabelLayout, data: dict[str, str] | None) -> Preview:
    """Rendert ein Etikett zur Ansicht, ohne etwas zu speichern: die Vorlage wie beim Speichern geprüft
    (``check``), dann mit ``data`` (``None`` = ``SAMPLE_DATA``) gerendert, so wie man es liest; auch Format 3
    ungedreht (``for_print`` dreht erst für den Druck). Die Daten dürfen nicht länger sein, als die App sie
    schickt (``preview_data``).

    Ist der Inhalt des QR-Codes in ``data`` kein Stowly-Code dieser Etikettenart (oder fehlt er), steht der
    des Beispiels dort: Ein Etikett hat immer einen, und ein fremder Inhalt sagte über die Gestaltung nichts.
    """
    kind = LabelKind(kind)
    content = dict(SAMPLE_DATA[kind]) if data is None else preview_data(kind, data)
    template = check(kind, paper, layout)
    parsed = ids.parse_qr(content.get("qr", ""))
    if parsed is None or parsed[0] != kind.value:
        content["qr"] = SAMPLE_DATA[kind]["qr"]
    else:  # in der Form, die die App druckt (große Buchstaben: der kleinste QR-Code)
        content["qr"] = ids.package_qr(parsed[1]) if kind == LabelKind.PACKAGE else ids.zone_qr(parsed[1])
    image, report = _render(template, content, _qr_loc(layout))
    return Preview(to_png(image), image.width, image.height, notes_of(kind, template, report))
