"""Goldentest der Etiketten-Vorlagen (docs/plan-0.8.md, Teil 3, „Ältere Geräte“).

Bevor 0.8.0 den Generator erweitert (gedreht, übereinander, Größen in mm), hält dieser Test fest, was er mit
0.7.1 für jede Gestaltung eines breiten Rasters liefert: den ``hash`` der Vorlage samt der Prüfung beim
Speichern, oder dass und wo (``loc``) er sie ablehnt. Ändert sich eine Vorlage, bekommen alle Geräte über den
Sync neue, und jeder Druckdienst ab 0.5 druckt anders als bisher; ändert sich eine Ablehnung, speichert der
Server Gestaltungen anders als bisher. Nur der Wortlaut der Ablehnung darf sich ändern.

Dazu: Die Angaben seit 0.8.0 in ihrer Vorgabe (``turned`` false; ``module_px``, ``split`` und ``size_mm``
null) und ``split`` ohne ``side`` = stacked ändern nichts, auch nicht an der Vorgabe (mitgelieferte Vorlagen).

Dazu: Die Stufen, die der Vertrag der App nennt (``LABEL_FONT_MM_STAGES``, ``LABEL_QR_STAGE_MODULE_PX``),
sind die des Generators.

Die Vorlage ``fixtures/label_templates_0.7.1.json`` ist vor der ersten Änderung am Generator entstanden: je
Fall ``outcome(*cases()[case])``, als JSON mit ``indent=1`` und ``sort_keys``. Sie wird nie neu geschrieben,
um einen Test grün zu machen; ändert sich ein Fall mit Absicht, steht die Begründung im Commit.
"""

import json
import math
from pathlib import Path
from typing import Any

import pytest

from stowly import labels
from stowly.contract.api import (
    LABEL_FONT_MM_STAGES,
    LABEL_QR_MODULES,
    LABEL_QR_STAGE_MODULE_PX,
    LabelKind,
    LabelLayout,
    LabelSize,
)
from stowly_print import media as catalog
from stowly_print.templates import builtin_templates, template_hash

FIXTURE = Path(__file__).parent / "fixtures" / "label_templates_0.7.1.json"

# Die Vorgaben von 0.7.1 als Text, unabhängig davon, wie labels.DEFAULT_LAYOUTS später aussieht.
BASE: dict[str, dict[str, Any]] = {
    "package": {
        "length_mm": 29,
        "qr": {"side": "left", "size": "m"},
        "fields": [
            {"field": "title", "size": "m", "lines": 2},
            {"field": "subtitle", "size": "m"},
            {"field": "best_before", "size": "m"},
            {"field": "id", "size": "m"},
            {"field": "stored", "size": "s"},
        ],
        "date": "long",
        "text": "",
        "divider": True,
    },
    "zone": {
        "length_mm": 29,
        "qr": {"side": "left", "size": "l"},
        "fields": [
            {"field": "title", "size": "l", "lines": 2},
            {"field": "subtitle", "size": "m"},
        ],
        "date": "long",
        "text": "",
        "divider": True,
    },
}
ALL_PACKAGE_FIELDS = ("title", "subtitle", "quantity", "brand", "best_before", "stored", "id", "zone", "text")
LENGTHS = (25, 29, 40, 50, 62, 100)


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value))


def variants(kind: str) -> dict[str, dict[str, Any]]:
    """Abwandlungen der Vorgabe einer Etikettenart, je mit Namen; die Länge setzt ``cases``."""
    base = BASE[kind]
    found: dict[str, dict[str, Any]] = {"vorgabe": _copy(base)}
    right = _copy(base)
    right["qr"]["side"] = "right"
    found["qr-rechts"] = right
    for size in ("s", "m", "l"):
        if size != base["qr"]["size"]:
            changed = _copy(base)
            changed["qr"]["size"] = size
            found[f"qr-{size}"] = changed
    for size in ("s", "l"):
        changed = _copy(base)
        for entry in changed["fields"]:
            entry["size"] = size
        found[f"felder-{size}"] = changed
    for lines in (1, 3):
        changed = _copy(base)
        changed["fields"][0]["lines"] = lines
        found[f"zeilen-{lines}"] = changed
    short = _copy(base)
    short["date"] = "short"
    found["datum-kurz"] = short
    plain = _copy(base)
    plain["divider"] = False
    found["ohne-linie"] = plain
    text = _copy(base)
    text["fields"].append({"field": "text", "size": "m"})
    text["text"] = "Vorrat – Regal 2"
    found["mit-text"] = text
    title = _copy(base)
    title["fields"] = [{"field": "title", "size": "m", "lines": 2}]
    found["nur-name"] = title
    bare = _copy(base)
    bare["fields"] = []
    found["nur-qr"] = bare
    if kind == "package":
        every = _copy(base)
        every["fields"] = [
            {"field": name, "size": "m", **({"lines": 2} if name == "title" else {})}
            for name in ALL_PACKAGE_FIELDS
        ]
        every["text"] = "Vorrat"
        found["alle-felder"] = every
        apart = _copy(base)
        apart["fields"] = [
            apart["fields"][index] for index in (0, 1, 4, 2, 3)
        ]  # stored vor best_before und id
        found["id-allein"] = apart
        big = _copy(base)
        big["qr"]["side"] = "right"
        big["qr"]["size"] = "l"
        for entry in big["fields"]:
            entry["size"] = "l"
        big["divider"] = False
        found["gross-rechts"] = big
    return found


def cases() -> dict[str, tuple[str, str, dict[str, Any]]]:
    """Alle Fälle: Etikettenart, Papier des Katalogs, Länge (Endlosrollen) und Abwandlung."""
    found: dict[str, tuple[str, str, dict[str, Any]]] = {}
    for kind in ("package", "zone"):
        for spec in catalog.PAPERS:
            if spec.kind == catalog.ENDLESS:
                lengths: list[int | None] = sorted(
                    {*LENGTHS, *([int(spec.width_mm)] if LENGTHS[0] <= spec.width_mm <= LENGTHS[-1] else [])}
                )
            else:
                lengths = [None]
            for length in lengths:
                for name, layout in variants(kind).items():
                    layout = {**layout, "length_mm": length}
                    found[f"{kind}|{spec.id}|{'-' if length is None else length}|{name}"] = (
                        kind,
                        spec.id,
                        layout,
                    )
    return found


def outcome(kind: str, paper: str, layout: dict[str, Any]) -> str:
    """Der ``hash`` der Vorlage, die der Server für diese Gestaltung verteilt, und ob sie die Prüfung beim
    Speichern besteht (``labels.check``: Rendern mit Grenzdaten); oder warum er sie gleich ablehnt."""
    parsed = LabelLayout.model_validate(layout)
    try:
        template = labels.template_for(kind, paper, parsed)
    except labels.LabelDesignError as error:
        return f"abgelehnt {list(error.loc)}: {error.message}"
    digest = template_hash(template)
    try:
        labels.check(kind, paper, parsed)
    except labels.LabelDesignError as error:
        return f"{digest}, beim Speichern abgelehnt {list(error.loc)}: {error.message}"
    return digest


def binding(value: str) -> str:
    """Was an einem Ergebnis gilt: der ``hash``, die Ablehnung und ihr ``loc``, nicht ihr Wortlaut."""
    return value.split(": ", 1)[0]


def neutral(layout: dict[str, Any]) -> dict[str, Any]:
    """Dieselbe Gestaltung mit den Angaben seit 0.8.0 in ihrer Vorgabe; ``split`` zählt nur bei stacked."""
    changed = _copy(layout)
    changed["turned"] = False
    changed["qr"]["module_px"] = None
    changed["qr"]["split"] = 2 if changed["qr"]["side"] != "stacked" else None
    for entry in changed["fields"]:
        entry["size_mm"] = None
    return changed


@pytest.fixture(scope="module")
def golden() -> dict[str, str]:
    return json.loads(FIXTURE.read_text("utf-8"))


def test_the_grid_is_the_one_of_the_fixture(golden: dict[str, str]) -> None:
    """Dieselben Fälle wie beim Schreiben der Vorlage; sonst prüfte der Test still weniger."""
    assert sorted(cases()) == sorted(golden)
    accepted = [value for value in golden.values() if "abgelehnt" not in value]
    assert len(accepted) > len(golden) / 3, "zu wenige Fälle ergeben eine Vorlage, die der Server speichert"


def test_every_template_of_0_7_1_stays_the_same(golden: dict[str, str]) -> None:
    changed = [
        f"{case}: war {golden[case]}, jetzt {now}"
        for case, (kind, paper, layout) in sorted(cases().items())
        if binding(now := outcome(kind, paper, layout)) != binding(golden[case])
    ]
    assert not changed, f"{len(changed)} von {len(golden)} Fällen anders als mit 0.7.1:\n" + "\n".join(
        changed[:40]
    )


def test_the_new_settings_at_their_defaults_change_nothing(golden: dict[str, str]) -> None:
    changed = [
        f"{case}: war {golden[case]}, jetzt {now}"
        for case, (kind, paper, layout) in sorted(cases().items())
        if binding(now := outcome(kind, paper, neutral(layout))) != binding(golden[case])
    ]
    assert not changed, f"{len(changed)} Fälle ändern sich schon durch die Vorgaben:\n" + "\n".join(
        changed[:40]
    )


def test_the_defaults_still_give_the_builtin_templates(golden: dict[str, str]) -> None:
    builtin = {key: digest for key, (digest, _body) in builtin_templates().items()}
    for kind in LabelKind:
        assert golden[f"{kind.value}|{catalog.DEFAULT_PAPER_ID}|29|vorgabe"] == builtin[kind.value]
        assert labels.is_default(
            kind, catalog.DEFAULT_PAPER_ID, LabelLayout.model_validate(neutral(BASE[kind.value]))
        )


def test_the_stages_the_app_shows_are_those_of_the_generator() -> None:
    """Die Regler der App beginnen bei dem, was eine Stufe heute druckt (Vertrag seit 0.8.0)."""
    for kind, styles in labels.STYLES.items():
        assert set(LABEL_FONT_MM_STAGES[kind.value]) == {field.value for field in styles}
        for field, style in styles.items():
            stages = LABEL_FONT_MM_STAGES[kind.value][field.value]
            assert stages == {size.value: style.sizes[size].size for size in LabelSize}, (kind, field)
    assert set(LABEL_FONT_MM_STAGES) == {kind.value for kind in labels.STYLES}
    for kind, sizes in labels.QR_SIZES.items():
        assert LABEL_QR_MODULES[kind.value] == labels.QR_MODULES[kind]
        for size, qr in sizes.items():
            modules = labels.QR_MODULES[kind] + 2 * qr.quiet
            module_px = math.floor(qr.size_mm * catalog.DPI / 25.4 / modules + 1e-6)
            assert LABEL_QR_STAGE_MODULE_PX[kind.value][size.value] == module_px, (kind, size)
