"""Seit 0.8.0: gedrehte Etiketten, der QR-Code über den Feldern, Schrift in mm und der QR-Code in Punkten je
Modul (``stowly.labels``; docs/plan-0.8.md, Teil 3; docs/etiketten.md, 3.2 bis 3.4).

Ohne diese Angaben bleibt jede Vorlage wie mit 0.7.1 (``test_label_golden.py``). Gerendert wird wie in
``test_labels.py`` mit dem Renderer des Druckdienstes, so wie man das Etikett liest.
"""

import itertools
import math

import pytest

from stowly import labels
from stowly.contract.api import (
    LABEL_FONT_MM_MAX,
    LABEL_FONT_MM_MIN,
    LABEL_FONT_MM_STAGES,
    LABEL_QR_MODULE_PX_MAX,
    LABEL_QR_MODULE_PX_MIN,
    LABEL_QR_MODULES,
    LABEL_QR_QUIET_MODULES,
    ZONE_LABEL_FIELDS,
    LabelField,
    LabelFieldName,
    LabelKind,
    LabelLayout,
    LabelSize,
)
from stowly_print import media as catalog
from stowly_print.render import for_print, render_with_report

PACKAGE, ZONE = LabelKind.PACKAGE, LabelKind.ZONE
PX_PER_MM = 300 / 25.4

# Ein Packungs-Etikett, das hochkant auf die 29-mm-Rolle passt: Das MHD in kleiner Schrift, sonst wäre
# „MHD 25.03.2027" in seiner kleinsten Schrift breiter als die 24,9 mm der Spalte.
PORTRAIT_FIELDS = [
    {"field": "title", "size": "m", "lines": 2},
    {"field": "subtitle", "size": "m"},
    {"field": "best_before", "size": "s"},
    {"field": "id", "size": "m"},
    {"field": "stored", "size": "s"},
]


def layout(kind: LabelKind = PACKAGE, qr: dict | None = None, **changes) -> LabelLayout:
    """Die Vorgabe einer Etikettenart, mit Änderungen; ``qr`` ergänzt die Angaben zum QR-Code."""
    base = labels.DEFAULT_LAYOUTS[kind].model_dump(mode="json")
    if qr is not None:
        base["qr"] = {**base["qr"], **qr}
    base.update(changes)
    return LabelLayout.model_validate(base)


def failure(kind: LabelKind, paper: str, design: LabelLayout) -> labels.LabelDesignError:
    with pytest.raises(labels.LabelDesignError) as caught:
        labels.check(kind, paper, design)
    return caught.value


def qr_element(template: dict) -> dict:
    first = template["elements"][0]
    assert first["type"] == "qr"
    return first


def texts_of(template: dict) -> list[dict]:
    return [element for element in template["elements"] if element["type"] == "text"]


def lines_of(template: dict) -> list[dict]:
    return [element for element in template["elements"] if element["type"] == "line"]


def placeholder(element: dict) -> str:
    return labels.field_of(element).value


# --- Gedreht ---------------------------------------------------------------------------------------


def test_turned_on_the_29_mm_roll_is_portrait_in_format_3():
    """Das Beispiel des Plans: 29-mm-Rolle, 50 mm lang, gedreht ergibt 25,9 × 50 mm."""
    turned = layout(length_mm=50, turned=True, fields=PORTRAIT_FIELDS, qr={"side": "stacked", "size": "m"})
    template = labels.check(PACKAGE, "29", turned)
    assert (template["schema"], template["rotate"]) == (3, 0)
    assert template["media"] == {"id": "29", "kind": "endless", "width_mm": 29, "length_mm": 50}
    assert template["design"] == {"width_mm": 25.9, "height_mm": 50.0}
    image, _report = render_with_report(template, labels.SAMPLE_DATA[PACKAGE])
    assert image.size == (306, 590)  # in Leserichtung hochkant
    assert for_print(image, template).size == (306, 590)  # quer zur Rolle 306 Punkte, ohne Drehung

    # Ungedreht liegt das Etikett quer, wie bis 0.7.1 (Format 2, rotate 90). Dort sind die Felder unter dem
    # QR-Code zu hoch, und der Satz sagt, dass Drehen hilft.
    flat = turned.model_copy(update={"turned": False})
    error = failure(PACKAGE, "29", flat)
    assert (error.loc, error.message) == (
        ("fields",),
        "Für so viele Felder ist das Etikett zu klein: ein Feld weglassen, kleiner wählen oder drehen.",
    )
    bare = labels.build_template(PACKAGE, "29", flat.model_copy(update={"fields": []}))
    assert (bare["schema"], bare["rotate"], bare["design"]) == (2, 90, {"width_mm": 50.0, "height_mm": 25.9})


def test_turned_at_the_length_where_the_paper_turns_itself():
    """29 mm endlos bei 27 mm: ungedreht 25,9 × 26,9 (rotate 0), gedreht 26,9 × 25,9 mit rotate 90."""
    spec = catalog.paper("29")
    flat, turned = labels.area_of(spec, 27), labels.area_of(spec, 27, turned=True)
    assert (flat.rotate, flat.width_mm, flat.height_mm, flat.format) == (0, 25.9, 26.9, 2)
    assert (turned.rotate, turned.width_mm, turned.height_mm, turned.format) == (90, 26.9, 25.9, 3)
    bare = layout(length_mm=27, turned=True, fields=[], qr={"side": "left", "size": "s"})
    template = labels.check(PACKAGE, "29", bare)
    assert (template["schema"], template["rotate"]) == (3, 90)
    assert template["design"] == {"width_mm": 26.9, "height_mm": 25.9}
    image, _report = render_with_report(template, labels.SAMPLE_DATA[PACKAGE])
    assert image.size == (318, 306)
    assert for_print(image, template).size == (306, 318)


def test_turned_on_the_62_mm_roll_is_format_3_too():
    """Auch auf der 62-mm-Rolle: gedreht nie Format 1, sondern Format 3 mit media und rotate."""
    template = labels.build_template(PACKAGE, "62", layout(turned=True, fields=[], qr={"side": "stacked"}))
    assert (template["schema"], template["rotate"]) == (3, 90)
    assert template["media"] == {"id": "62", "kind": "endless", "width_mm": 62, "length_mm": 29}
    assert template["design"] == {"width_mm": 29.0, "height_mm": 58.9}


@pytest.mark.parametrize("paper", catalog.PAPERS, ids=lambda paper: paper.id)
def test_every_paper_turned(paper):
    """Gedreht tauschen Breite und Höhe, ``rotate`` ist das Gegenteil dessen, was das Papier vorgibt, und der
    Renderer nimmt die Vorlage in Format 3 auf jedem Papier."""
    lengths = [25, 29, 62, 63, 100] if paper.kind == catalog.ENDLESS else [None]
    for length in lengths:
        flat = labels.area_of(paper, length)
        bare = layout(length_mm=length, turned=True, fields=[], qr={"side": "stacked", "size": "s"})
        template = labels.check(PACKAGE, paper.id, bare)
        assert template["schema"] == 3 and template["rotate"] == 90 - flat.rotate
        assert template["design"] == {"width_mm": flat.height_mm, "height_mm": flat.width_mm}
        assert template["media"]["id"] == paper.id
        image, report = render_with_report(template, labels.SAMPLE_DATA[PACKAGE])
        assert image.size == (flat.height_px, flat.width_px)
        assert report[0].type == "qr" and report[0].module_px >= LABEL_QR_MODULE_PX_MIN


def test_not_turned_is_the_same_as_before():
    """``turned`` false ist die Vorgabe: dieselbe Vorlage wie ohne die Angabe, Format 1 bzw. 2 wie bisher."""
    explicit = layout(length_mm=40, turned=False)
    without = LabelLayout.model_validate(
        {key: value for key, value in layout(length_mm=40).model_dump(mode="json").items() if key != "turned"}
    )
    assert labels.build_template(PACKAGE, "62", explicit) == labels.build_template(PACKAGE, "62", without)
    assert labels.build_template(PACKAGE, "62", explicit)["schema"] == 1


# --- Übereinander ----------------------------------------------------------------------------------

# Sechs Felder auf 62 × 60 mm, die Packungs-ID und das Einlagerdatum teilen sich dort eine Zeile.
STACKED_FIELDS = [
    {"field": "title", "size": "m", "lines": 2},
    {"field": "subtitle", "size": "m"},
    {"field": "best_before", "size": "m"},
    {"field": "zone", "size": "s"},
    {"field": "id", "size": "m"},
    {"field": "stored", "size": "s"},
]


def stacked(split: int | None, **changes) -> LabelLayout:
    qr = {"side": "stacked", "size": "m", "split": split}
    return layout(**{"length_mm": 60, "fields": STACKED_FIELDS, "qr": qr, **changes})


@pytest.mark.parametrize("split", [None, 0, 1, 2, 4, 6, 9])
def test_stacked_split_puts_fields_above_and_below_the_qr_code(split):
    template = labels.check(PACKAGE, "62", stacked(split))
    width, height = template["design"]["width_mm"], template["design"]["height_mm"]
    qr = qr_element(template)
    assert qr["x"] == round((width - qr["size"]) / 2, 2)  # waagerecht in der Mitte
    above = {entry["field"] for entry in STACKED_FIELDS[: min(split or 0, len(STACKED_FIELDS))]}
    names = []
    for element in texts_of(template):
        name = placeholder(element)
        names.append(name)
        if name in above:
            assert element["y"] + element["h"] <= qr["y"] - labels.QR_GAP_MM + 0.011, name
        else:
            assert element["y"] >= qr["y"] + qr["size"] + labels.QR_GAP_MM - 0.011, name
    # Die Reihenfolge der Felder bleibt, von oben nach unten.
    assert names == [entry["field"] for entry in STACKED_FIELDS]
    if not above:  # nichts darüber: oben, 0,5 mm vom Rand
        assert qr["y"] == labels.SIDE_MM
    if len(above) == len(STACKED_FIELDS):  # nichts darunter: unten
        assert qr["y"] + qr["size"] == pytest.approx(height - labels.SIDE_MM)
    image, report = render_with_report(template, labels.SAMPLE_DATA[PACKAGE])
    assert report[0].module_px == 9 and image.size == (696, 708)


def test_split_null_and_beyond_the_fields():
    """``null`` zählt wie 0, mehr als Felder da sind wie alle."""
    assert labels.build_template(PACKAGE, "62", stacked(None)) == labels.build_template(
        PACKAGE, "62", stacked(0)
    )
    assert labels.build_template(PACKAGE, "62", stacked(9)) == labels.build_template(
        PACKAGE, "62", stacked(len(STACKED_FIELDS))
    )


def test_stacked_fields_use_the_whole_width():
    template = labels.build_template(PACKAGE, "62", stacked(2))
    width = template["design"]["width_mm"]
    for element in texts_of(template):
        if placeholder(element) in ("id", "stored"):
            continue  # die geteilte Zeile
        assert (element["x"], element["w"]) == (labels.SIDE_MM, round(width - 2 * labels.SIDE_MM, 2))
    ident, date = (element for element in texts_of(template) if placeholder(element) in ("id", "stored"))
    assert ident["y"] == date["y"] and ident["x"] + ident["w"] == date["x"]
    assert date["x"] + date["w"] == round(width - labels.SIDE_MM, 2) and date["align"] == "right"


def test_a_qr_code_without_fields_stands_in_the_middle():
    template = labels.build_template(PACKAGE, "62", stacked(0, fields=[]))
    qr = qr_element(template)
    assert qr["y"] == round((template["design"]["height_mm"] - qr["size"]) / 2, 2)
    assert len(template["elements"]) == 1


def test_the_divider_never_touches_the_qr_code():
    """Die Trennlinie steht über der untersten Textzeile ihres Bands, nur wenn dort eine Zeile über ihr steht.
    So liegt zwischen ihr und dem QR-Code immer eine Textzeile."""
    # QR-Code oben: Die letzte Zeile steht unten, die Linie darüber.
    template = labels.build_template(PACKAGE, "62", stacked(0))
    (line,) = lines_of(template)
    qr = qr_element(template)
    footer = texts_of(template)[-1]
    assert footer["y"] + footer["h"] == pytest.approx(template["design"]["height_mm"] - labels.BOTTOM_MM)
    assert line["y1"] == pytest.approx(footer["y"] - labels.DIVIDER_GAP_MM)
    assert any(
        qr["y"] + qr["size"] <= element["y"] and element["y"] + element["h"] <= line["y1"]
        for element in texts_of(template)
    )

    # QR-Code unten: Die unterste Textzeile steht direkt über ihm, die Linie über ihr.
    template = labels.build_template(PACKAGE, "62", stacked(9))
    (line,) = lines_of(template)
    qr = qr_element(template)
    footer = texts_of(template)[-1]
    assert footer["y"] + footer["h"] == pytest.approx(qr["y"] - labels.QR_GAP_MM)
    assert line["y1"] == pytest.approx(footer["y"] - labels.DIVIDER_GAP_MM)

    # Eine einzige Zeile unter dem QR-Code: keine Linie, auch wenn sie gewünscht ist.
    template = labels.build_template(PACKAGE, "62", stacked(len(STACKED_FIELDS) - 2))
    assert lines_of(template) == []
    # Ohne Linie keine Linie.
    assert lines_of(labels.build_template(PACKAGE, "62", stacked(0, divider=False))) == []


def test_stacked_id_and_stored_share_a_row_only_when_the_date_fits_beside():
    """Daneben wie bis 0.7.1 immer, übereinander nur, wenn das Datum in seiner kleinsten Schrift neben die ID
    passt, und nur auf derselben Seite des QR-Codes."""

    def rows(template: dict) -> dict[str, float]:
        return {placeholder(element): element["y"] for element in texts_of(template)}

    wide = rows(labels.check(PACKAGE, "62", stacked(0)))
    assert wide["id"] == wide["stored"]
    # Der QR-Code zwischen ihnen: jedes für sich.
    apart = rows(labels.check(PACKAGE, "62", stacked(5)))
    assert apart["id"] < apart["stored"]

    # Hochkant auf 29 mm ist das lange Datum neben der ID zu breit: untereinander, und es passt.
    narrow = [
        {"field": "title", "size": "m", "lines": 2},
        {"field": "best_before", "size": "s"},
        {"field": "id", "size": "s"},
        {"field": "stored", "size": "s"},
    ]
    portrait = layout(length_mm=50, turned=True, fields=narrow, qr={"side": "stacked", "size": "s"})
    separate = rows(labels.check(PACKAGE, "29", portrait))
    assert separate["id"] < separate["stored"]
    # Das kurze Datum passt daneben.
    short = rows(labels.check(PACKAGE, "29", portrait.model_copy(update={"date": "short"})))
    assert short["id"] == short["stored"]


@pytest.mark.parametrize(
    ("paper", "length"),
    [("29", 27), ("29", 50), ("62", 40), ("62x29", None), ("29x90", None), ("39x48", None)],
)
@pytest.mark.parametrize("side", ["left", "right", "stacked"])
def test_portrait_works_on_every_side_or_says_why(paper, length, side):
    """Hochkant mit allen drei Anordnungen: eine Vorlage, die sich rendern lässt, oder ein Satz mit Stelle."""
    portrait = layout(length_mm=length, turned=True, fields=PORTRAIT_FIELDS, qr={"side": side, "size": "s"})
    try:
        template = labels.check(PACKAGE, paper, portrait)
    except labels.LabelDesignError as error:
        assert error.loc and error.loc[0] in ("fields", "qr"), error.loc
        assert error.message.endswith(".") and ": " in error.message
        return
    assert template["schema"] == 3
    render_with_report(template, labels.LIMIT_DATA[PACKAGE])


# --- Schrift in mm ---------------------------------------------------------------------------------


def test_the_stages_in_mm_are_the_stages():
    """Die mm einer Stufe ergeben genau ihre Schrift und Untergrenze; die Stufen im Vertrag sind die des
    Generators."""
    for kind in LabelKind:
        for name, style in labels.STYLES[kind].items():
            for stage in LabelSize:
                entry = LabelField(field=name, size=LabelSize.SMALL, size_mm=style.sizes[stage].size)
                assert labels.font_of(style, entry) == style.sizes[stage], (kind, name, stage)
                assert LABEL_FONT_MM_STAGES[kind.value][name.value][stage.value] == style.sizes[stage].size


@pytest.mark.parametrize(
    ("kind", "field", "size_mm", "min_size"),
    [
        (PACKAGE, "title", 12.0, 6.9),  # über der großen Stufe im Verhältnis 3,0 : 5,2
        (PACKAGE, "title", 3.8, 2.8),  # zwischen klein (3,4 → 2,6) und mittel (4,2 → 3,0)
        (PACKAGE, "title", 5.0, 3.0),  # zwischen mittel und groß: beide 3,0
        (PACKAGE, "title", 3.0, 2.3),  # unter der kleinen Stufe im Verhältnis 2,6 : 3,4
        (PACKAGE, "subtitle", 12.0, 7.8),
        (PACKAGE, "best_before", 12.0, 7.4),
        (PACKAGE, "id", 12.0, 9.3),
        (PACKAGE, "id", 4.2, 3.9),
        (PACKAGE, "stored", 2.0, 2.0),
        (PACKAGE, "stored", 2.4, 2.0),
        (ZONE, "title", 12.0, 6.2),
        (ZONE, "subtitle", 12.0, 7.2),
    ],
)
def test_the_lower_bound_of_a_font_in_mm(kind, field, size_mm, min_size):
    style = labels.STYLES[kind][LabelFieldName(field)]
    font = labels.font_of(style, LabelField(field=field, size="m", size_mm=size_mm))
    assert (font.size, font.min_size) == (size_mm, min_size)


def test_the_lower_bound_grows_with_the_font_and_stays_in_bounds():
    steps = [
        round(LABEL_FONT_MM_MIN + 0.2 * step, 1) for step in range(int((LABEL_FONT_MM_MAX - 2.0) / 0.2) + 1)
    ]
    for kind in LabelKind:
        for name, style in labels.STYLES[kind].items():
            previous = 0.0
            for size in steps:
                font = labels.font_of(style, LabelField(field=name, size="m", size_mm=size))
                assert LABEL_FONT_MM_MIN <= font.min_size <= font.size == size, (kind, name, size)
                assert font.min_size >= previous, (kind, name, size)
                # Der Renderer verkleinert höchstens 50 Stufen à 0,2 mm.
                assert font.size - font.min_size <= 10.0
                previous = font.min_size


def test_size_mm_is_the_font_on_the_label():
    fields = [
        {"field": "title", "size": "s", "size_mm": 5.0, "lines": 1},
        {"field": "subtitle", "size": "l", "size_mm": 3.0},
        {"field": "best_before", "size": "m", "size_mm": 4.6},
        {"field": "id", "size": "m", "size_mm": 7.0},
    ]
    design = layout(length_mm=60, fields=fields, date="short", qr={"side": "left", "size": "s"})
    template = labels.check(PACKAGE, "62", design)
    sizes = {placeholder(element): (element["size"], element["min_size"]) for element in texts_of(template)}
    assert sizes == {"title": (5.0, 3.0), "subtitle": (3.0, 2.2), "best_before": (4.6, 3.2), "id": (7.0, 5.6)}
    # Mit Platz genau in dieser Größe gedruckt.
    data = {**labels.SAMPLE_DATA[PACKAGE], "title": "Reis", "subtitle": "1 kg"}
    _image, report = render_with_report(template, data)
    drawn = {
        placeholder(template["elements"][placed.index]): placed.size_mm
        for placed in report
        if placed.type == "text"
    }
    assert drawn == {"title": 5.0, "subtitle": 3.0, "best_before": 4.6, "id": 7.0}


def test_a_large_font_shrinks_down_to_its_bound_when_it_is_tight():
    fields = [{"field": "title", "size": "m", "size_mm": 9.0, "lines": 2}, {"field": "id", "size": "m"}]
    template = labels.check(PACKAGE, "62", layout(fields=fields))
    title = texts_of(template)[0]
    assert (title["size"], title["min_size"]) == (9.0, 5.2)
    result = labels.preview(PACKAGE, "62", layout(fields=fields), None)
    assert any(note.startswith("Name auf ") for note in result.notes)
    _image, report = render_with_report(template, labels.SAMPLE_DATA[PACKAGE])
    assert 5.2 <= report[1].size_mm < 9.0


def test_an_id_or_a_date_in_mm_is_never_cut():
    """Packungs-ID und Daten in mm: Passen sie nur gekürzt, lehnt der Generator ab, an ihrem Feld."""
    fields = [
        {"field": "title", "size": "m", "lines": 1},
        {"field": "id", "size": "m", "size_mm": 12.0},
    ]
    portrait = layout(length_mm=50, turned=True, fields=fields, qr={"side": "stacked", "size": "s"})
    error = failure(PACKAGE, "29", portrait)
    assert error.loc == ("fields", 1)
    # Quer neben dem QR-Code ist die Zeile breiter: Dort passt sie, verkleinert, aber nicht unter 9,3 mm.
    assert error.message == (
        "Die Packungs-ID passt nicht in ihre Zeile: kleiner wählen oder nicht drehen und neben die Felder stellen."
    )
    beside = portrait.model_copy(
        update={"turned": False, "qr": portrait.qr.model_copy(update={"side": "left"})}
    )
    _image, report = render_with_report(labels.check(PACKAGE, "29", beside), labels.LIMIT_DATA[PACKAGE])
    (ident,) = [placed for placed in report if placed.type == "text" and placed.lines == ("A2B3C",)]
    assert 9.3 <= ident.size_mm < 12.0 and not ident.truncated
    fields = [
        {"field": "title", "size": "m", "lines": 1},
        {"field": "best_before", "size": "m", "size_mm": 12.0},
    ]
    error = failure(PACKAGE, "62", layout(length_mm=40, fields=fields, qr={"side": "stacked", "size": "s"}))
    assert error.loc == ("fields", 1)
    assert error.message.startswith("Das MHD passt nicht in seine Zeile: kleiner wählen")


# --- QR-Code in Punkten je Modul -------------------------------------------------------------------


def test_the_qr_field_in_points():
    assert labels.QR_MODULES == {PACKAGE: LABEL_QR_MODULES["package"], ZONE: LABEL_QR_MODULES["zone"]}
    assert labels.qr_field_px(PACKAGE, 6) == (21 + 2 * LABEL_QR_QUIET_MODULES) * 6 == 162
    assert labels.qr_field_px(ZONE, 19) == (29 + 6) * 19 == 665


def test_the_edges_of_the_plan_for_a_package_on_62_mm():
    """docs/plan-0.8.md, Teil 3: Kante des Codes ohne Ruhezone 10,7 bis 21,3 mm für 6 bis 12 Punkte je Modul;
    auf 62 × 29 mm passt bis 12, mit 13 ist der QR-Code zu groß."""
    edges = []
    for module_px in range(6, 13):
        template = labels.check(
            PACKAGE, "62", layout(fields=[], qr={"side": "left", "size": "m", "module_px": module_px})
        )
        _image, report = render_with_report(template, labels.SAMPLE_DATA[PACKAGE])
        assert report[0].module_px == module_px
        left, top, right, bottom = report[0].ink
        assert right - left == bottom - top == 21 * module_px
        edges.append(round((right - left) / PX_PER_MM, 1))
    assert edges == [10.7, 12.4, 14.2, 16.0, 17.8, 19.6, 21.3]
    error = failure(PACKAGE, "62", layout(fields=[], qr={"side": "left", "size": "m", "module_px": 13}))
    assert error.loc == ("qr", "module_px")
    assert (
        error.message
        == "Der QR-Code ist für dieses Etikett zu groß: kleiner wählen oder das Etikett länger machen."
    )


# Papiere mit verschiedenem Maßstab (die Zeichenfläche ist auf 0,1 mm gerundet): 62 × 29 mm 11,793 Punkte je
# mm, 52 × 29 mm 11,820, 17 × 54 mm 11,786, die 29-mm-Rolle gedreht 11,8.
SCALES = [
    ("62", 29, False, "left"),
    ("62", 100, True, "stacked"),
    ("29", 50, True, "stacked"),
    ("52x29", None, False, "right"),
    ("17x54", None, False, "left"),
    ("60x86", None, True, "left"),
]


@pytest.mark.parametrize("kind", list(LabelKind))
@pytest.mark.parametrize(("paper", "length", "turned", "side"), SCALES)
def test_module_px_is_exactly_what_is_printed(kind, paper, length, turned, side):
    fitting = []
    for module_px in range(LABEL_QR_MODULE_PX_MIN, LABEL_QR_MODULE_PX_MAX + 1):
        design = layout(
            kind,
            length_mm=length,
            turned=turned,
            fields=[],
            qr={"side": side, "size": "l", "module_px": module_px},
        )
        try:
            template = labels.check(kind, paper, design)
        except labels.LabelDesignError as error:
            assert error.loc in (("qr", "module_px"), ("paper",)), error.loc
            continue
        qr = qr_element(template)
        area = labels.area_of(catalog.paper(paper), length, turned)
        assert qr["quiet"] == LABEL_QR_QUIET_MODULES and qr["size"] == labels.qr_field_mm(
            kind, module_px, area
        )
        _image, report = render_with_report(template, labels.SAMPLE_DATA[kind])
        assert report[0].module_px == module_px, module_px
        left, top, right, bottom = report[0].box
        assert right - left == labels.qr_field_px(kind, module_px)
        fitting.append(module_px)
    # Was passt, passt lückenlos von 6 an.
    assert fitting == list(range(LABEL_QR_MODULE_PX_MIN, LABEL_QR_MODULE_PX_MIN + len(fitting)))


def test_the_largest_qr_codes():
    """Packung bis 24 Punkte je Modul, Zone bis 19: so viel trägt die 62-mm-Rolle."""
    for kind, largest in ((PACKAGE, 24), (ZONE, 19)):
        fits = layout(
            kind, length_mm=60, fields=[], qr={"side": "stacked", "size": "s", "module_px": largest}
        )
        _image, report = render_with_report(labels.check(kind, "62", fits), labels.SAMPLE_DATA[kind])
        assert report[0].module_px == largest
    too_large = layout(ZONE, length_mm=100, fields=[], qr={"side": "left", "size": "s", "module_px": 20})
    for paper, turned in itertools.product(("62", "62x100"), (False, True)):
        design = too_large.model_copy(update={"turned": turned, "length_mm": 100 if paper == "62" else None})
        error = failure(ZONE, paper, design)
        assert error.loc == ("qr", "module_px")
        assert error.message.endswith("ein größeres Papier nehmen.")


def test_module_px_replaces_the_stage():
    template = labels.check(PACKAGE, "62", layout(length_mm=40, fields=[], qr={"size": "l", "module_px": 6}))
    qr = qr_element(template)
    assert qr["size"] < labels.QR_SIZES[PACKAGE][LabelSize.LARGE].size_mm and qr["quiet"] == 3
    assert qr["min_module_px"] == LABEL_QR_MODULE_PX_MIN


# --- Ablehnen mit Grund ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "paper", "changes", "loc", "message"),
    [
        (
            PACKAGE,
            "62",
            {
                "length_mm": 25,
                "fields": PORTRAIT_FIELDS[:2] + [PORTRAIT_FIELDS[2]],
                "qr": {"side": "stacked", "size": "s"},
            },
            ("fields",),
            "Für so viele Felder ist das Etikett zu kurz: ein Feld weglassen, kleiner wählen, länger machen oder "
            "neben die Felder stellen.",
        ),
        (
            PACKAGE,
            "62x29",
            {"length_mm": None, "qr": {"side": "stacked", "size": "s"}},
            ("fields",),
            "Für so viele Felder ist das Etikett zu klein: ein Feld weglassen, kleiner wählen oder neben die "
            "Felder stellen.",
        ),
        (
            PACKAGE,
            "62",
            {"length_mm": 25, "fields": [], "qr": {"side": "stacked", "size": "l"}},
            ("qr", "size"),
            "Der QR-Code ist für dieses Etikett zu groß: kleiner wählen oder das Etikett länger machen.",
        ),
        (
            PACKAGE,
            "17x54",
            {"length_mm": None, "turned": True, "fields": [], "qr": {"side": "left", "size": "s"}},
            ("qr", "size"),
            "Der QR-Code ist für dieses Etikett zu groß: nicht drehen, übereinander stellen oder ein größeres "
            "Papier nehmen.",
        ),
        (
            PACKAGE,
            "17x54",
            {"length_mm": None, "turned": True, "fields": [], "qr": {"side": "left", "size": "m"}},
            ("qr", "size"),
            "Der QR-Code ist für dieses Etikett zu groß: nicht drehen und kleiner wählen, übereinander stellen "
            "und kleiner wählen oder ein größeres Papier nehmen.",
        ),
        (
            ZONE,
            "17x54",
            {"length_mm": None, "turned": True, "fields": [], "qr": {"side": "stacked", "size": "s"}},
            ("paper",),
            labels.NO_QR_FITS,
        ),
        (
            PACKAGE,
            "62x29",
            {"length_mm": None, "turned": True, "qr": {"side": "left", "size": "s"}},
            ("qr", "size"),
            "Neben dem QR-Code bleibt zu wenig Platz für die Felder: nicht drehen oder ein größeres Etikett "
            "nehmen.",
        ),
        (
            PACKAGE,
            "62x29",
            {"length_mm": None, "turned": True, "qr": {"side": "left", "size": "s", "module_px": 7}},
            ("qr", "module_px"),
            "Neben dem QR-Code bleibt zu wenig Platz für die Felder: nicht drehen oder ein größeres Etikett "
            "nehmen.",
        ),
        (
            PACKAGE,
            "29",
            {"length_mm": 50, "turned": True, "qr": {"side": "stacked", "size": "m"}},
            ("fields", 2),
            "Das MHD passt nicht in seine Zeile: kleiner wählen.",
        ),
        (
            PACKAGE,
            "39x48",
            {"length_mm": None, "qr": {"side": "left", "size": "s"}},
            ("fields", 2),
            "Das MHD passt nicht in seine Zeile: kleiner wählen oder übereinander stellen.",
        ),
        (
            PACKAGE,
            "39x90",
            {"length_mm": None, "turned": True, "qr": {"side": "left", "size": "s"}},
            ("fields", 4),
            "Packungs-ID und Einlagerdatum passen nicht nebeneinander: kleiner wählen, nicht drehen, übereinander "
            "stellen oder ein Feld dazwischen stellen.",
        ),
    ],
)
def test_a_refusal_says_what_helps(kind, paper, changes, loc, message):
    error = failure(kind, paper, layout(kind, **changes))
    assert (error.loc, error.message) == (loc, message)


def test_what_a_sentence_suggests_really_works():
    """Was der Satz nennt, hilft: gedreht, übereinander, länger, kleiner, wie er es sagt."""
    error = failure(PACKAGE, "62x29", layout(length_mm=None, turned=True, qr={"side": "left", "size": "s"}))
    assert "nicht drehen" in error.message
    assert labels.check(PACKAGE, "62x29", layout(length_mm=None, qr={"side": "left", "size": "s"}))
    error = failure(PACKAGE, "39x48", layout(length_mm=None, qr={"side": "left", "size": "s"}))
    assert "übereinander stellen" in error.message
    assert labels.check(PACKAGE, "39x48", layout(length_mm=None, qr={"side": "stacked", "size": "s"}))
    error = failure(PACKAGE, "62", layout(length_mm=25, fields=[], qr={"side": "stacked", "size": "l"}))
    assert "länger machen" in error.message and "kleiner wählen" in error.message
    assert labels.check(PACKAGE, "62", layout(length_mm=62, fields=[], qr={"side": "stacked", "size": "l"}))
    assert labels.check(PACKAGE, "62", layout(length_mm=25, fields=[], qr={"side": "stacked", "size": "s"}))


def test_a_sentence_names_turned_and_longer_when_neither_alone_helps():
    """Hilft weder drehen noch länger allein, aber beides zusammen, sagt der Satz es so."""
    every_field = [
        {"field": name.value, "size": "s", "lines": 2 if name == LabelFieldName.TITLE else None}
        for name in LabelFieldName
    ]
    crowded = layout(length_mm=29, fields=every_field, text="Vorrat", qr={"side": "stacked", "size": "s"})
    error = failure(PACKAGE, "29", crowded)
    assert error.message == (
        "Für so viele Felder ist das Etikett zu klein: ein Feld weglassen, kleiner wählen oder drehen und länger "
        "machen."
    )
    assert error.loc == ("fields",)
    assert labels.check(PACKAGE, "29", crowded.model_copy(update={"turned": True, "length_mm": 100}))
    # Ebenso neben dem QR-Code: Hochkant lässt die 18-mm-Rolle keine Spalte, quer und länger schon.
    beside = layout(length_mm=29, turned=True, qr={"side": "left", "size": "s"})
    error = failure(PACKAGE, "18", beside)
    assert error.message == (
        "Neben dem QR-Code bleibt zu wenig Platz für die Felder: nicht drehen und das Etikett länger machen "
        "oder ein größeres Etikett nehmen."
    )
    assert labels.check(PACKAGE, "18", beside.model_copy(update={"turned": False, "length_mm": 100}))
    # Und bei einem Datum, das nur gekürzt passt: Länger hat die Zeile neben dem QR-Code Platz.
    error = failure(PACKAGE, "38", layout(length_mm=29, qr={"side": "left", "size": "s"}))
    assert error.message == (
        "Packungs-ID und Einlagerdatum passen nicht nebeneinander: kleiner wählen, das Etikett länger machen "
        "oder ein Feld dazwischen stellen."
    )
    assert labels.check(PACKAGE, "38", layout(length_mm=50, qr={"side": "left", "size": "s"}))


# Ratschläge, die sich nicht nachrechnen lassen: Sie helfen oft, aber nicht immer, oder meinen ein anderes
# Papier. Allein „kleiner wählen" meint im Satz zum QR-Code den QR-Code; den rechnet der Test nach.
GENERAL_ADVICE = {
    "ein Feld weglassen",
    "kleiner wählen",
    "eine kleinere Schrift wählen",
    "größer wählen",
    "ein Feld dazwischen stellen",
    "ein größeres Etikett nehmen",
    "ein größeres Papier nehmen",
    "ein breiteres Papier nehmen",
}
QR_SENTENCES = ("Der QR-Code ist für dieses Etikett zu groß:", "Der QR-Code wäre zu klein", labels.NO_QR_FITS)


def suggestions(message: str) -> list[str]:
    """Die Vorschläge eines Satzes: nach dem Doppelpunkt, getrennt durch Kommas und das letzte „oder"."""
    advice = message.split(": ", 1)[1].removesuffix(".")
    *first, last = advice.split(", ")
    return [*first, *last.split(" oder ")]


def changed(design: LabelLayout, qr: dict | None = None, **changes) -> LabelLayout:
    body = design.model_dump(mode="json")
    if qr is not None:
        body["qr"] = {**body["qr"], **qr}
    return LabelLayout.model_validate({**body, **changes})


def one_step(spec: catalog.PaperSpec, design: LabelLayout, step: str, about_qr: bool) -> list[LabelLayout]:
    """Die Gestaltungen, die ein einzelner Vorschlag meint; bei „länger" die Längen, die der Generator prüft:
    so lang, wie die Lage gleich bleibt, und 100 mm."""
    if step in ("drehen", "nicht drehen"):
        assert design.turned == (step == "nicht drehen"), step
        return [changed(design, turned=not design.turned)]
    if step == "übereinander stellen":
        assert design.qr.side != "stacked"
        return [changed(design, qr={"side": "stacked", "split": None})]
    if step == "neben die Felder stellen":
        assert design.qr.side == "stacked"
        return [changed(design, qr={"side": "left", "split": None})]
    if step in ("länger machen", "das Etikett länger machen"):
        assert design.length_mm is not None, "länger nur auf Endlosrollen"
        lengths = sorted({min(100, math.floor(spec.width_mm)), 100})
        return [changed(design, length_mm=length) for length in lengths if length > design.length_mm]
    if step in ("QR-Code kleiner wählen", "den QR-Code verkleinern") or (
        about_qr and step == "kleiner wählen"
    ):
        smallest = {"module_px": 6} if design.qr.module_px is not None else {"size": "s"}
        assert changed(design, qr=smallest) != design, "schon der kleinste QR-Code"
        return [changed(design, qr=smallest)]
    if step == "das kurze Datum nehmen":
        assert design.date == "long"
        return [changed(design, date="short")]
    if step == "alle Felder ausschalten":
        return [changed(design, fields=[])]
    raise AssertionError(f"Unbekannter Vorschlag: {step}")


def helps(kind: LabelKind, paper: str, design: LabelLayout, about_qr: bool) -> bool:
    """Besteht die Gestaltung die Prüfung? Beim Satz zum QR-Code genügt, dass er Platz hat: Für die Felder
    sagt es dann der nächste Satz."""
    try:
        labels.check(kind, paper, design)
    except labels.LabelDesignError as error:
        return about_qr and not error.message.startswith(QR_SENTENCES)
    return True


@pytest.mark.parametrize(
    ("paper", "length"),
    [
        (paper.id, length)
        for paper in catalog.PAPERS
        for length in ([29, 50] if paper.kind == catalog.ENDLESS else [None])
    ],
)
def test_every_suggestion_of_a_sentence_helps(paper, length):
    """Was ein Satz außer den allgemeinen Ratschlägen nennt, hilft wirklich, in jeder Lage und Anordnung, mit
    den Feldern der Vorgabe und mit allen Feldern."""
    spec = catalog.paper(paper)
    for kind, turned, side, crowded, qr in itertools.product(
        LabelKind, (False, True), ("left", "stacked"), (False, True), ({"size": "m"}, {"module_px": 12})
    ):
        fields = None
        if crowded:
            names = ZONE_LABEL_FIELDS if kind == ZONE else list(LabelFieldName)
            fields = [
                {"field": name.value, "size": "s", "lines": 2 if name == LabelFieldName.TITLE else None}
                for name in names
            ]
        changes = {"length_mm": length, "turned": turned, "text": "Vorrat"}
        if fields is not None:
            changes["fields"] = fields
        design = layout(kind, qr={"side": side, **qr}, **changes)
        try:
            labels.check(kind, paper, design)
            continue
        except labels.LabelDesignError as error:
            message = error.message
        about_qr = message.startswith(QR_SENTENCES)
        for step in suggestions(message):
            if step in GENERAL_ADVICE and not (about_qr and step == "kleiner wählen"):
                continue
            designs = [design]
            for part in step.split(" und "):
                designs = [
                    variant for current in designs for variant in one_step(spec, current, part, about_qr)
                ]
            assert any(helps(kind, paper, variant, about_qr) for variant in designs), (
                kind,
                design,
                message,
                step,
            )


# --- Alle Papiere, die Grenzen der Regler ----------------------------------------------------------


def extreme(
    kind: LabelKind, length: int | None, turned: bool, side: str, size_mm: float, module_px: int
) -> LabelLayout:
    """Alle Felder der Etikettenart in derselben Schrift, Name in drei Zeilen, ein eigener Text."""
    names = ZONE_LABEL_FIELDS if kind == ZONE else list(LabelFieldName)
    fields = [
        {
            "field": name.value,
            "size": "m",
            "size_mm": size_mm,
            "lines": 3 if name == LabelFieldName.TITLE else None,
        }
        for name in names
    ]
    qr = {"side": side, "size": "s", "module_px": module_px, "split": 2 if side == "stacked" else None}
    return layout(
        kind, length_mm=length, turned=turned, fields=fields, qr=qr, text="Eigener Text", divider=True
    )


def paper_lengths() -> list[tuple[str, int | None]]:
    cases: list[tuple[str, int | None]] = []
    for paper in catalog.PAPERS:
        cases.extend(
            (paper.id, length) for length in ([25, 100] if paper.kind == catalog.ENDLESS else [None])
        )
    return cases


@pytest.mark.parametrize("kind", list(LabelKind))
@pytest.mark.parametrize(("paper", "length"), paper_lengths())
def test_every_paper_with_the_extremes_renders_or_says_why(kind, paper, length):
    """Jedes Papier, gedreht und nicht, daneben und übereinander, mit kleinster und größter Schrift und kleinstem
    und größtem QR-Code: eine Vorlage, die die Prüfung besteht und sich rendern lässt, oder ein Satz mit
    Stelle. Nie eine andere Ausnahme (in der Schnittstelle ein 500) und nie das Rechenbudget des Renderers."""
    for turned, side, size_mm, module_px in itertools.product(
        (False, True), ("left", "stacked"), (LABEL_FONT_MM_MIN, LABEL_FONT_MM_MAX), (6, 24)
    ):
        design = extreme(kind, length, turned, side, size_mm, module_px)
        try:
            template = labels.check(kind, paper, design)
        except labels.LabelDesignError as error:
            assert error.loc and error.loc[0] in ("paper", "fields", "qr"), (design, error.loc)
            assert error.message != labels.TOO_ELABORATE
            assert error.message.endswith("."), error.message
            continue
        _image, report = render_with_report(template, labels.LIMIT_DATA[kind])
        assert report[0].module_px == module_px
        assert template["schema"] == 3 if turned else template["schema"] in (1, 2)
        # Die Vorschau mit den längsten Daten, die die App schickt, aus Wörtern ohne Lücke: die meiste Satzarbeit.
        result = labels.preview(kind, paper, design, WIDEST[kind])
        assert result.png and result.width_px * result.height_px == template_px(template)


# Die längsten Daten der Vorschau (labels.DATA_LIMITS) aus breiten Buchstaben ohne Lücke.
WIDEST = {
    kind: {
        **labels.LIMIT_DATA[kind],
        **{
            key: "W" * labels.DATA_LIMITS[kind][key]
            for key in ("title", "subtitle", "quantity", "brand", "zone")
            if key in labels.DATA_LIMITS[kind]
        },
    }
    for kind in LabelKind
}


def template_px(template: dict) -> int:
    area = labels.area_of(
        catalog.paper(template["media"]["id"]), template["media"]["length_mm"], template["schema"] == 3
    )
    return area.width_px * area.height_px
