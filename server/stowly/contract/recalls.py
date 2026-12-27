"""Rückrufe: Meldungen von lebensmittelwarnung.de, die zu Packungen im Bestand passen (seit 0.9.0;
docs/integrationen.md, Abschnitt 15).

Der Server lädt einmal am Tag die öffentliche Liste des Portals und vergleicht sie bei sich mit dem Bestand.
Das Ergebnis steht in jeder Antwort des Abgleichs (``SyncResponse.recalls``), auch was der Haushalt mit
``recall.dismiss`` ausgeblendet hat. Am Produkt und an der Packung steht nichts davon: „zurückgerufen“ ist
berechnet wie „abgelaufen“.
"""

from enum import StrEnum
from typing import Annotated

from pydantic import Field

from stowly.contract.entities import DateStr, Model, PackageId, Timestamp
from stowly.contract.limits import LIMITS

RecallKey = Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]


class RecallLevel(StrEnum):
    RECALL = "recall"  # „Rückruf“: Barcode und MHD der Packung stehen in der Meldung
    CHECK = "check"  # „Rückruf prüfen“: eine Vermutung, siehe RecallBasis


class RecallBasis(StrEnum):
    """Worauf der Hinweis beruht; danach richtet sich der Satz in der App."""

    BARCODE = "barcode"  # bei check: Der Barcode steht da, das MHD fehlt, ist zweifelhaft oder nur ein Monat
    NAME = "name"  # nur bei check: Name und MHD passen


class RecallProblem(StrEnum):
    """Warum der Server gerade nicht prüfen kann."""

    UNREACHABLE = "unreachable"  # Das Portal antwortet nicht oder mit einem Fehler
    FORMAT = "format"  # Die Liste sieht anders aus als erwartet; hilft ein Update von Stowly


class RecallHit(Model):
    """Eine Meldung und die Packungen im Bestand, zu denen sie passt. Passen Packungen in verschiedener Stufe oder
    aus verschiedenem Grund, steht die Meldung mehrmals da, je Stufe und Grund einmal."""

    key: RecallKey = Field(
        description=(
            "Kurzhash aus Adresse und Zeitpunkt der Meldung. Ändert das Portal sie, ist er neu, und ein "
            "ausgeblendeter Hinweis erscheint wieder."
        )
    )
    level: RecallLevel
    basis: RecallBasis
    title: str = Field(max_length=LIMITS["recall_title"])
    url: str = Field(description="Adresse der Meldung, immer unter https://www.lebensmittelwarnung.de/.")
    date: DateStr = Field(description="Datum der Meldung in der Zeitzone des Servers.")
    reason: str | None = Field(
        max_length=LIMITS["recall_text"],
        description="Grund der Meldung, wie das Portal ihn nennt, gekürzt; null = nennt sie nicht. Ebenso die nächsten drei.",
    )
    manufacturer: str | None = Field(
        max_length=LIMITS["recall_text"], description="Hersteller oder Inverkehrbringer."
    )
    best_before: str | None = Field(
        max_length=LIMITS["recall_text"], description="Haltbarkeit im Wortlaut, oft mehrere Angaben."
    )
    lots: str | None = Field(max_length=LIMITS["recall_text"], description="Charge oder Los im Wortlaut.")
    package_ids: list[PackageId] = Field(
        min_length=1,
        max_length=LIMITS["recall_packages"],
        description="Packungen im Bestand, zu denen die Meldung passt, auch ausgeblendete; nach MHD, dann nach Kennung.",
    )
    dismissed_ids: list[PackageId] = Field(
        description="Davon: vom Haushalt als „nicht betroffen“ ausgeblendet (recall.dismiss)."
    )


class RecallState(Model):
    """Was der Server über Rückrufe weiß. Sind sie in den Einstellungen aus (``recalls_enabled``), ist alles leer."""

    checked_at: Timestamp | None = Field(
        description="Letzter gelungener Abruf der Liste; null = noch keiner oder ausgeschaltet."
    )
    problem: RecallProblem | None = Field(
        description=(
            "Gesetzt, wenn der letzte Versuch scheiterte und es noch keinen gelungenen gibt oder der letzte 48 Stunden "
            "her ist. Die Hinweise bleiben dabei stehen."
        )
    )
    reports: int = Field(ge=0, description="Meldungen in der Liste.")
    compared: int = Field(
        ge=0, description="Davon: Meldungen mit lesbarem MHD oder Barcode. Nur sie lassen sich vergleichen."
    )
    hits: list[RecallHit] = Field(
        max_length=LIMITS["recall_hits"],
        description="Offene vor ganz ausgeblendeten, darin erst recall, dann check, darin die neueste Meldung zuerst.",
    )
    more: int = Field(ge=0, description="Weitere Hinweise, die wegen der Grenze nicht in hits stehen.")
