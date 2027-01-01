"""Ältere Apps arbeiten mit diesem Server weiter (docs/plan-0.8.md, „Vertrag und ältere Geräte“).

Nach einem Update läuft auf manchem Gerät noch eine Weile die zwischengespeicherte App der vorigen Version. Der
Test vergleicht deshalb das Vertragsdokument, wie es ``python -m stowly.contract.export`` schreibt, mit dem von
0.9.0. Das bestand denselben Vergleich mit 0.8.0; dazu kam außer Freiwilligem nur der Befehl ``recall.dismiss``,
den eine App von 0.8.0 nicht schickt (docs/sync-protokoll.md, 6.5). Was eine App von 0.9.0 nicht stört, stört
deshalb auch eine von 0.8.0 nicht. Mit jeder Version rückt die Vorlage nach, sonst ist nichts geschützt, was
erst die vorige brachte.

Es darf dazukommen, was eine ältere App nicht liest und nicht schicken muss:

* neue Pfade und Methoden und neue Modelle;
* neue Felder eines Modells, die keine Pflicht sind (``required`` bleibt, wie es war);
* neue Werte einer Aufzählung, aber nur die aus ``ADDED``, je mit Begründung;
* neue Befehle, aber nur die aus ``NEW_COMMANDS``: Eine ältere App schickt sie nicht, und ein älterer Server lehnt
  genau diesen einen Befehl ab (docs/sync-protokoll.md, 6.5).

Alles andere scheitert: was fehlt, umbenannt ist oder einen anderen Typ, andere Grenzen oder ein anderes Muster
hat, und jede Änderung an einer Operation, die 0.9.0 kennt (Parameter, Rumpf, Antworten). Beschreibungen, Titel
und Namen der Operationen zählen nicht: Keine App liest sie.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from stowly.contract import export

# Das Vertragsdokument von 0.9.0 (git show v0.9.0:docs/openapi.json), gekürzt mit ``skeleton`` und geschrieben
# mit json.dumps(…, indent=1, ensure_ascii=False, sort_keys=True) und einem Zeilenende.
FIXTURE = Path(__file__).parent / "fixtures" / "openapi_0.9.0.json"
OLD_VERSION = "0.9.0"
# Was nur Menschen lesen.
ANNOTATIONS = frozenset({"description", "summary", "title", "tags", "operationId"})
# Darunter stehen Namen (von Pfaden, Modellen, Feldern, Antworten), keine Schlüsselwörter von JSON Schema: Ein
# Feld darf „title“ heißen (CookIdea).
NAMES = frozenset({"paths", "schemas", "properties", "responses", "content", "mapping"})
# Unter diesen Namen darf Neues dazukommen: Modelle und Felder. Ob ein neues Feld Pflicht ist, prüft der
# Vergleich von ``required``. Neue Operationen lässt ``test_every_route_is_still_there_unchanged`` zu.
OPEN = frozenset({"schemas", "properties"})
# Diese Modelle reicht die App vom Druckdienst ungeprüft an printer.report weiter, und ein älterer Server lehnt
# dort unbekannte Felder ab: Auch neue Felder ohne Pflicht stören. Darum stehen certificate und network oben in
# ServiceHealth, nicht in host.
FORWARDED = {
    "HostHealth": "host in web/src/core/print/engine.ts (reportPrinter)",
    "DriverStatus": "status in web/src/core/print/engine.ts (reportPrinter, connection.service.status)",
}
# Neue Werte einer Aufzählung, die eine ältere App vorfinden kann: je Stelle (wie ``differences`` sie nennt, etwa
# ``Modelle.LabelQrSide.enum``) der Wert und warum eine App von 0.9.0 damit zurechtkommt. Zurzeit keiner.
ADDED: dict[str, dict[str, str]] = {}
# Neue Befehle: je Art das Modell der Nutzlast, etwa ``recall.dismiss`` mit ``CmdRecallDismiss``. Die bekannten
# müssen bleiben, wie sie waren. Zurzeit keiner.
NEW_COMMANDS: dict[str, str] = {}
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


def _names(old: dict[str, Any], new: dict[str, Any], where: str, key: str) -> list[str]:
    """Die Namen unter ``key`` (einem aus ``NAMES``): Keiner darf fehlen, neue gibt es nur unter ``OPEN``."""
    found = [f"{where}: {name} fehlt" for name in sorted(old.keys() - new.keys())]
    closed = key not in OPEN or where in {f"Modelle.{model}.properties" for model in FORWARDED}
    if closed:
        found += [f"{where}: {name} ist neu" for name in sorted(new.keys() - old.keys())]
    for name in sorted(old.keys() & new.keys()):
        found += differences(old[name], new[name], f"{where}.{name}")
    return found


def _enum(old: list[Any], new: list[Any], where: str) -> list[str]:
    lost = [value for value in old if value not in new]
    allowed = ADDED.get(where, {})
    added = [value for value in new if value not in old and value not in allowed]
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
                found += _names(old[key], new[key], inner, key)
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


def at(schemas: dict[str, Any], where: str) -> Any:
    """Der Knoten an einer Stelle wie ``Modelle.LabelQrSide.enum`` (Namen enthalten keinen Punkt)."""
    first, *rest = where.split(".")
    assert first == "Modelle", where
    node: Any = schemas
    for part in rest:
        node = node[part]
    return node


def without_new_commands(schemas: dict[str, Any]) -> dict[str, Any]:
    """``schemas``, in ``Command`` nur die Befehle, die nicht unter ``NEW_COMMANDS`` stehen."""
    command = schemas["Command"]
    added = [{"$ref": f"#/components/schemas/{model}"} for model in NEW_COMMANDS.values()]
    mapping = command["discriminator"]["mapping"]
    known = {kind: ref for kind, ref in mapping.items() if kind not in NEW_COMMANDS}
    return {
        **schemas,
        "Command": {
            **command,
            "discriminator": {**command["discriminator"], "mapping": known},
            "oneOf": [variant for variant in command["oneOf"] if variant not in added],
        },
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


def test_every_route_is_still_there_unchanged(old: dict[str, Any], new: dict[str, Any]) -> None:
    """Dieselben Pfade und Methoden wie in 0.9.0, je mit denselben Parametern, Rümpfen und Antworten. Neue
    dürfen dazukommen: Eine ältere App ruft sie nicht auf."""
    before, after = operations(old), operations(new)
    found = [f"{name} fehlt" for name in sorted(before.keys() - after.keys())]
    for name in sorted(before.keys() & after.keys()):
        found += differences(before[name], after[name], name)
    assert not found, f"{len(found)} Abweichungen vom Vertrag von {OLD_VERSION}:\n" + "\n".join(found)


def test_every_model_keeps_its_fields(old: dict[str, Any], new: dict[str, Any]) -> None:
    """Dieselben Modelle wie in 0.9.0, je mit denselben Feldern, Typen und derselben Pflicht. Neu dürfen Modelle
    und Felder ohne Pflicht sein, in Aufzählungen nur die Werte aus ``ADDED``, Befehle nur aus ``NEW_COMMANDS``."""
    schemas = without_new_commands(new["components"]["schemas"])
    found = _names(old["components"]["schemas"], schemas, "Modelle", "schemas")
    assert not found, f"{len(found)} Abweichungen vom Vertrag von {OLD_VERSION}:\n" + "\n".join(found)


def test_every_forwarded_model_is_in_the_contract(new: dict[str, Any]) -> None:
    """``FORWARDED`` nennt nur Modelle, die es gibt; sonst schützte es still nichts."""
    for name in FORWARDED:
        assert name in new["components"]["schemas"], name


def test_every_allowed_new_value_is_new_and_used(old: dict[str, Any], new: dict[str, Any]) -> None:
    """``ADDED`` nennt nur Werte, die 0.9.0 nicht kennt und dieser Vertrag hat, je mit einer Begründung. Sonst
    ist die Liste veraltet und ließe still etwas durch."""
    for where, values in ADDED.items():
        before = at(old["components"]["schemas"], where)
        after = at(new["components"]["schemas"], where)
        for value, reason in values.items():
            assert value not in before, f"{where}: {value} gab es schon in {OLD_VERSION}"
            assert value in after, f"{where}: {value} steht nicht mehr im Vertrag"
            assert reason.strip(), f"{where}: {value} ohne Begründung"


def test_every_allowed_new_command_is_new_and_used(old: dict[str, Any], new: dict[str, Any]) -> None:
    """``NEW_COMMANDS`` nennt nur Befehle, die 0.9.0 nicht kennt und dieser Vertrag hat, und nur sie fallen beim
    Vergleich weg."""
    before = old["components"]["schemas"]["Command"]["discriminator"]["mapping"]
    after = new["components"]["schemas"]["Command"]["discriminator"]["mapping"]
    for kind, model in NEW_COMMANDS.items():
        assert kind not in before, f"{kind} gab es schon in {OLD_VERSION}"
        assert after.get(kind) == f"#/components/schemas/{model}", f"{kind} steht nicht mehr im Vertrag"

    compared = without_new_commands(new["components"]["schemas"])["Command"]
    assert after.keys() - compared["discriminator"]["mapping"].keys() == NEW_COMMANDS.keys()
    kept = {variant["$ref"] for variant in compared["oneOf"]}
    assert kept == set(compared["discriminator"]["mapping"].values())


def test_the_comparison_finds_what_would_trouble_an_old_app(monkeypatch: pytest.MonkeyPatch) -> None:
    """Der Vergleich an kleinen Beispielen: Er übersieht nichts, was eine ältere App stört, und hält sich an
    nichts auf, was sie nicht liest oder nicht schicken muss."""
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

    # Ein neues Feld ohne Pflicht liest eine ältere App nicht, und sie muss es nicht schicken; als Pflicht schon.
    extra = {**lean, "properties": {**lean["properties"], "turned": {"type": "boolean", "default": False}}}
    assert differences(lean, extra, "M") == []
    assert differences(lean, {**extra, "required": ["title", "source", "turned"]}, "M") == [
        'M.required: war ["source", "title"], jetzt ["source", "title", "turned"]'
    ]

    narrower = {**lean, "properties": {**lean["properties"], "title": {"type": "string", "maxLength": 60}}}
    assert differences(lean, narrower, "M") == ["M.properties.title.maxLength: war 80, jetzt 60"]
    wider = {**lean, "properties": {**lean["properties"], "title": {"type": "string", "maxLength": 120}}}
    assert differences(lean, wider, "M") == ["M.properties.title.maxLength: war 80, jetzt 120"]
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

    # Aufzählungen verlieren nichts, auch nicht env (das fiel schon mit 0.7.0); neu ist nur, was ADDED nennt.
    sources = {"enum": ["app", "default"], "type": "string"}
    assert differences(sources, {"enum": ["default"], "type": "string"}, "ConfigSource") == [
        'ConfigSource.enum: verliert ["app"]'
    ]
    assert differences(sources, {"enum": ["app", "default", "file"], "type": "string"}, "X") == [
        'X.enum: neu sind ["file"]'
    ]
    monkeypatch.setitem(ADDED, "Modelle.LabelQrSide.enum", {"stacked": "Ein Beispiel mit Begründung."})
    sides = {"enum": ["left", "right"], "type": "string"}
    stacked = {"enum": ["left", "right", "stacked"], "type": "string"}
    assert differences(sides, stacked, "Modelle.LabelQrSide") == []
    assert differences(sides, stacked, "Modelle.Other") == ['Modelle.Other.enum: neu sind ["stacked"]']
    assert differences(sides, {**stacked, "enum": [*stacked["enum"], "top"]}, "Modelle.LabelQrSide") == [
        'Modelle.LabelQrSide.enum: neu sind ["top"]'
    ]

    # Ein neuer Befehl fällt nur weg, wenn NEW_COMMANDS ihn nennt; die bekannten bleiben im Vergleich.
    def command(*kinds: str) -> dict[str, Any]:
        refs = {kind: f"#/components/schemas/Cmd{kind}" for kind in kinds}
        variants = [{"$ref": ref} for ref in refs.values()]
        return {"Command": {"discriminator": {"mapping": refs, "propertyName": "type"}, "oneOf": variants}}

    assert without_new_commands(command("Add", "New")) == command("Add", "New") != command("Add")
    monkeypatch.setitem(NEW_COMMANDS, "New", "CmdNew")
    assert without_new_commands(command("Add", "New")) == command("Add")
    assert without_new_commands(command("Add", "New", "Other")) == command("Add", "Other")

    # Was die App an printer.report weiterreicht, bekommt auch kein freiwilliges Feld (FORWARDED).
    host = {"type": "object", "properties": {"uptime_s": {"type": "number"}}}
    more = {**host, "properties": {**host["properties"], "certificate": {"type": "string"}}}
    assert differences(host, more, "Modelle.HostHealth") == [
        "Modelle.HostHealth.properties: certificate ist neu"
    ]
    assert differences(host, more, "Modelle.DriverStatus") == [
        "Modelle.DriverStatus.properties: certificate ist neu"
    ]
    assert differences(host, more, "Modelle.ServiceHealth") == []

    # Neue Modelle stören nicht, fehlende schon; an einer bekannten Operation stört auch eine neue Antwort.
    assert _names({"A": lean}, {"A": lean, "B": lean}, "Modelle", "schemas") == []
    assert _names({"A": lean}, {"B": lean}, "Modelle", "schemas") == ["Modelle: A fehlt"]
    known = {"responses": {"200": {}}}
    assert differences(known, {"responses": {"200": {}, "409": {}}}, "GET /x") == [
        "GET /x.responses: 409 ist neu"
    ]

    document = {"paths": {"/api/health": {"get": {}}, "/api/sync": {"post": {}}}}
    assert list(operations(document)) == ["GET /api/health", "POST /api/sync"]
    assert at({"LabelQrSide": stacked}, "Modelle.LabelQrSide.enum") == stacked["enum"]
