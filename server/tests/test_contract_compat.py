"""Eine App von 0.6.1 arbeitet mit diesem Server weiter (docs/plan-0.7.md, Teil 2, „Vertrag“).

Nach einem Update läuft auf manchem Gerät noch eine Weile die zwischengespeicherte App der vorigen Version; sie
spricht den Vertrag von 0.6.1. Der Test vergleicht deshalb das Vertragsdokument, wie es
``python -m stowly.contract.export`` schreibt, mit dem von 0.6.1:

* dieselben Pfade und Methoden, je mit denselben Parametern, Rümpfen und Antworten;
* dieselben Modelle, je mit denselben Feldern, denselben Typen samt Grenzen und Mustern und derselben Pflicht;
* Aufzählungen verlieren höchstens den Wert ``env``, sonst ändert sich keine.

``env`` fällt aus ``PasswordSource``, ``ConfigSource`` und ``BackupFolderSource``, denn kein Wert kommt mehr aus
der Umgebung. Eine App von 0.6.1 kommt damit zurecht: Sie prüft die Quellen nur als Text (``web/src/core/http.ts``
von 0.6.1, Zeilen 470, 493 und 497) oder gegen eine Menge, die ``app`` und ``default`` enthält
(``web/src/core/ai.ts``, Zeile 47). Ohne ``env`` sperrt sie nur kein Feld mehr.

Beschreibungen, Titel und Namen der Operationen zählen nicht: Keine App liest sie.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from stowly.contract import export

# Das Vertragsdokument von 0.6.1 (git show v0.6.1:docs/openapi.json), gekürzt mit ``skeleton``.
FIXTURE = Path(__file__).parent / "fixtures" / "openapi_0.6.1.json"
OLD_VERSION = "0.6.1"
# Was nur Menschen lesen.
ANNOTATIONS = frozenset({"description", "summary", "title", "tags", "operationId"})
# Darunter stehen Namen (von Pfaden, Modellen, Feldern, Antworten), keine Schlüsselwörter von JSON Schema: Ein
# Feld darf „title“ heißen (CookIdea).
NAMES = frozenset({"paths", "schemas", "properties", "responses", "content", "mapping"})
# Diesen Wert darf eine Aufzählung verlieren, sonst keinen.
DROPPED = "env"
METHODS = ("get", "put", "post", "patch", "delete")


def skeleton(node: Any) -> Any:
    """``node`` ohne das, was nur Menschen lesen (``ANNOTATIONS``); Namen unter ``NAMES`` bleiben alle."""
    if isinstance(node, list):
        return [skeleton(item) for item in node]
    if not isinstance(node, dict):
        return node
    return {
        key: (
            {name: skeleton(sub) for name, sub in value.items()}
            if key in NAMES and isinstance(value, dict)
            else skeleton(value)
        )
        for key, value in node.items()
        if key not in ANNOTATIONS
    }


def shown(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _names(old: dict[str, Any], new: dict[str, Any], where: str) -> list[str]:
    found = [f"{where}: {name} fehlt" for name in sorted(old.keys() - new.keys())]
    found += [f"{where}: {name} ist neu" for name in sorted(new.keys() - old.keys())]
    for name in sorted(old.keys() & new.keys()):
        found += differences(old[name], new[name], f"{where}.{name}")
    return found


def _enum(old: list[Any], new: list[Any], where: str) -> list[str]:
    lost = [value for value in old if value not in new and value != DROPPED]
    added = [value for value in new if value not in old]
    found = [f"{where}: verliert {shown(lost)}"] if lost else []
    return found + ([f"{where}: neu sind {shown(added)}"] if added else [])


def differences(old: Any, new: Any, where: str) -> list[str]:
    """Was an ``new`` eine App stören kann, die ``old`` kennt; je Fund ein Satz mit der Stelle. Beide sind
    schon gekürzt (``skeleton``)."""
    if isinstance(old, dict) and isinstance(new, dict):
        found = [f"{where}: {key} fehlt" for key in sorted(old.keys() - new.keys())]
        found += [f"{where}: {key} ist neu" for key in sorted(new.keys() - old.keys())]
        for key in sorted(old.keys() & new.keys()):
            inner = f"{where}.{key}"
            if key in NAMES and isinstance(old[key], dict) and isinstance(new[key], dict):
                found += _names(old[key], new[key], inner)
            elif key == "enum" and isinstance(old[key], list) and isinstance(new[key], list):
                found += _enum(old[key], new[key], inner)
            elif key == "required" and isinstance(old[key], list) and isinstance(new[key], list):
                if set(old[key]) != set(new[key]):
                    found.append(f"{inner}: war {shown(sorted(old[key]))}, jetzt {shown(sorted(new[key]))}")
            else:
                found += differences(old[key], new[key], inner)
        return found
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [
            finding
            for index, (first, second) in enumerate(zip(old, new, strict=True))
            for finding in differences(first, second, f"{where}[{index}]")
        ]
    return [] if old == new else [f"{where}: war {shown(old)}, jetzt {shown(new)}"]


def operations(document: dict[str, Any]) -> dict[str, Any]:
    """Je Methode und Pfad die Operation, etwa ``GET /api/health``."""
    return {
        f"{method.upper()} {path}": item[method]
        for path, item in document["paths"].items()
        for method in METHODS
        if method in item
    }


@pytest.fixture(scope="module")
def old() -> dict[str, Any]:
    contract = json.loads(FIXTURE.read_text("utf-8"))
    assert contract["info"] == {"version": OLD_VERSION}, (
        f"{FIXTURE.name} ist nicht der Vertrag von {OLD_VERSION}"
    )
    assert skeleton(contract) == contract, f"{FIXTURE.name} ist nicht gekürzt wie skeleton()"
    return contract


@pytest.fixture(scope="module")
def new() -> dict[str, Any]:
    return skeleton(export.contract_document())


def test_every_route_of_0_6_1_is_still_there_unchanged(old: dict[str, Any], new: dict[str, Any]) -> None:
    """Dieselben Pfade und Methoden, je mit denselben Parametern, Rümpfen und Antworten."""
    before, after = operations(old), operations(new)
    found = [f"{name} fehlt" for name in sorted(before.keys() - after.keys())]
    found += [f"{name} ist neu" for name in sorted(after.keys() - before.keys())]
    for name in sorted(before.keys() & after.keys()):
        found += differences(before[name], after[name], name)
    assert not found, f"{len(found)} Abweichungen vom Vertrag von {OLD_VERSION}:\n" + "\n".join(found)


def test_every_model_of_0_6_1_keeps_its_fields(old: dict[str, Any], new: dict[str, Any]) -> None:
    """Dieselben Modelle, je mit denselben Feldern, Typen und derselben Pflicht; Aufzählungen verlieren höchstens
    ``env``."""
    found = _names(old["components"]["schemas"], new["components"]["schemas"], "Modelle")
    assert not found, f"{len(found)} Abweichungen vom Vertrag von {OLD_VERSION}:\n" + "\n".join(found)


def test_the_comparison_finds_what_would_trouble_an_old_app() -> None:
    """Der Vergleich an kleinen Beispielen: Er übersieht nichts, was eine ältere App stört, und hält sich an
    nichts auf, was sie nicht liest."""
    model = {
        "type": "object",
        "description": "Ein Vorschlag.",
        "properties": {
            "title": {"type": "string", "maxLength": 80, "description": "Ein Feld namens title."},
            "source": {"$ref": "#/components/schemas/ConfigSource"},
        },
        "required": ["title", "source"],
    }
    lean = skeleton(model)
    assert lean == {
        "type": "object",
        "properties": {"title": {"type": "string", "maxLength": 80}, "source": model["properties"]["source"]},
        "required": ["title", "source"],
    }
    assert differences(lean, skeleton({**model, "description": "Anders beschrieben."}), "M") == []
    assert differences(lean, {**lean, "required": ["source", "title"]}, "M") == []

    narrower = {**lean, "properties": {**lean["properties"], "title": {"type": "string", "maxLength": 60}}}
    assert differences(lean, narrower, "M") == ["M.properties.title.maxLength: war 80, jetzt 60"]
    assert differences(lean, {**lean, "properties": {"source": lean["properties"]["source"]}}, "M") == [
        "M.properties: title fehlt"
    ]
    assert differences(lean, {**lean, "required": ["source"]}, "M") == [
        'M.required: war ["source", "title"], jetzt ["source"]'
    ]
    nullable = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    assert differences({"anyOf": [{"type": "string"}]}, nullable, "F") == [
        'F.anyOf: war [{"type": "string"}], jetzt [{"type": "string"}, {"type": "null"}]'
    ]

    sources = {"enum": ["env", "app", "default"], "type": "string"}
    assert differences(sources, {"enum": ["app", "default"], "type": "string"}, "ConfigSource") == []
    assert differences(sources, {"enum": ["env", "default"], "type": "string"}, "ConfigSource") == [
        'ConfigSource.enum: verliert ["app"]'
    ]
    assert differences(sources, {"enum": ["env", "app", "default", "file"], "type": "string"}, "X") == [
        'X.enum: neu sind ["file"]'
    ]

    document = {"paths": {"/api/health": {"get": {}}, "/api/sync": {"post": {}}}}
    assert list(operations(document)) == ["GET /api/health", "POST /api/sync"]
