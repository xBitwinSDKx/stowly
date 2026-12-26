"""Alle weiteren Endpunkte: Anmeldung, Geräte, Nachschlagen, Ereignisprotokoll, Fehlerformat,
dazu seit Stufe 2 Statistik, Sensor für Home Assistant, Push und der Zustand der Integrationen,
seit der Einrichtung das erste Passwort, HTTPS, Einstellungen des Servers und das Koppeln eines Pi
(docs/sync-protokoll.md, Abschnitt 11; docs/integrationen.md)."""

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from stowly.contract.entities import (
    Barcode,
    BrandName,
    DateStr,
    DeviceName,
    Model,
    PackageId,
    ProductName,
    QuantityText,
    TimeOfDay,
    Timestamp,
    Uuid,
    ZoneName,
)
from stowly.contract.limits import LIMITS
from stowly.contract.timeutil import MONTH_PATTERN
from stowly_print import media as print_media
from stowly_print import model as print_model

# Wartezeit von GET /api/lookup/{barcode} in Sekunden: ?wait=0 bis LOOKUP_WAIT_MAX_S,
# ohne Angabe LOOKUP_WAIT_DEFAULT_S.
LOOKUP_WAIT_MAX_S = 8
LOOKUP_WAIT_DEFAULT_S = 4

# Statistik (GET /api/stats): ohne Angabe die letzten STATS_DEFAULT_MONTHS Monate bis
# einschließlich des laufenden, höchstens STATS_MAX_MONTHS Monate; die häufigsten entsorgten
# Produkte höchstens STATS_TOP_PRODUCTS.
STATS_DEFAULT_MONTHS = 12
STATS_MAX_MONTHS = 120
STATS_TOP_PRODUCTS = 10

# Sensor für Home Assistant (GET /api/ha/summary): Home Assistant begrenzt Zustände auf 255
# Zeichen. Der Satz bleibt darunter, die Listen kurz, damit auch Vorlagen-Sensoren daraus passen.
HA_SUMMARY_LIST_MAX = 5
HA_SUMMARY_ENTRY_MAX = 40
HA_SUMMARY_MESSAGE_MAX = 255

# Liste aller Waren für Home Assistant (GET /api/ha/stock): je Zone die Produkte, zum Anzeigen in
# einer Karte. Namen höchstens HA_STOCK_NAME_MAX Zeichen; über alle Zonen höchstens
# HA_STOCK_ENTRY_MAX Einträge, danach ist die Liste gekürzt (Zahlen zählen trotzdem alles).
HA_STOCK_NAME_MAX = 60
HA_STOCK_ENTRY_MAX = 300

# Einkaufsliste nach Bring! über Home Assistant (docs/integrationen.md, 5.2 und 5.4): Ein offener
# Eintrag geht erst nach Bring!, wenn er so viele Sekunden offen ist (Zeit für Rückgängig und
# Tippfehler); der Abgleich läuft spätestens nach so vielen Sekunden wieder.
HA_MIRROR_DELAY_S = 120
HA_SYNC_INTERVAL_S = 120

# Testnachricht (POST /api/push/test): höchstens eine je Gerät in diesem Abstand.
PUSH_TEST_INTERVAL_S = 10

# Updates über GitHub (docs/integrationen.md, Abschnitt 10): Der Server fragt eine Minute nach dem
# Start, dann alle UPDATE_CHECK_INTERVAL_S Sekunden nach dem neuesten Release, auf Knopfdruck
# (POST /api/update/check) höchstens einmal in UPDATE_CHECK_MIN_GAP_S Sekunden. Die Änderungen des
# Releases kommen gekürzt auf UPDATE_NOTES_MAX Zeichen mit. Der Updater auf dem Rechner gilt als
# eingerichtet, wenn er sich vor höchstens UPDATER_READY_S Sekunden gemeldet hat; holt er eine
# Anforderung nicht binnen UPDATE_REQUEST_STALE_S Sekunden ab, meldet die App das.
UPDATE_CHECK_FIRST_S = 60
UPDATE_CHECK_INTERVAL_S = 6 * 3600
UPDATE_CHECK_MIN_GAP_S = 60
UPDATE_NOTES_MAX = 4000
UPDATER_READY_S = 600
UPDATE_REQUEST_STALE_S = 600
# Versionen sind SemVer ohne Zusatz, im Release-Tag mit oder ohne „v" davor.
VERSION_PATTERN = r"^[0-9]+\.[0-9]+\.[0-9]+$"

# Wohin eine Push-Nachricht führt: Der Server setzt den Ursprung der App davor, den sie beim
# Anmelden mitgibt (docs/integrationen.md, 4.5). Es sind Adressen der Web-App
# (ROUTES in web/src/contract/routes.ts: warnings, settings). Seit 0.9.0 führt die Nachricht über eine neue
# Version gleich zum Abschnitt „Aktualisierung“ und die über einen Rückruf zum Abschnitt „Rückrufe“; eine ältere
# App öffnet damit die ganze Seite.
PUSH_PATHS = {
    "daily": "/warnungen",
    "test": "/einstellungen",
    "update": "/einstellungen#aktualisierung",
    "recalls": "/warnungen#rueckrufe",
}

Month = Annotated[str, Field(pattern=MONTH_PATTERN)]
Count = Annotated[int, Field(ge=0)]
Share = Annotated[float, Field(ge=0, le=1)]


class ErrorCode(StrEnum):
    """Fehlercodes der HTTP-Schnittstelle (docs/sync-protokoll.md, „Fehlerformat")."""

    INVALID_REQUEST = "invalid_request"  # 422: Anfrage verletzt den Vertrag
    UNAUTHORIZED = "unauthorized"  # 401: Token fehlt, ist unbekannt oder gesperrt
    INVALID_PASSWORD = "invalid_password"  # 401: falsches Haushalts-Passwort (auch beim Ändern)
    RATE_LIMITED = "rate_limited"  # 429: zu viele Fehlversuche, Retry-After beachten
    # 503: Auf dem Server gibt es noch kein Passwort, oder eine Integration, die der Aufruf braucht,
    # ist nicht eingerichtet (Push: kein Kontakt, Sensor: kein Sensor-Token,
    # Updates: aus oder der Updater meldet sich nicht, Pi koppeln: keine CA oder kein Paket für den Pi,
    # Sicherung jetzt: kein Schlüssel oder kein brauchbarer Ordner, Zurückspielen: kein Neustart möglich,
    # KI-Vorschläge und ihre Prüfung: kein Schlüssel, seit 0.8.0 auch in den Einstellungen aus, dann mit
    # details.reason disabled; so geht nichts an Anthropic).
    NOT_CONFIGURED = "not_configured"
    NOT_FOUND = "not_found"  # 404
    CONFLICT = "conflict"  # 409
    PROTOCOL_MISMATCH = "protocol_mismatch"  # 409: App und Server sprechen verschiedene Protokollversionen
    PAYLOAD_TOO_LARGE = "payload_too_large"  # 413
    NOT_IMPLEMENTED = "not_implemented"  # 501
    INTERNAL = "internal"  # 500


class ErrorInfo(Model):
    code: ErrorCode
    message: str = Field(description="Deutscher Klartext, als Rückfall anzeigbar.")
    details: dict[str, Any] | None


class ErrorBody(Model):
    """Rumpf jeder Fehlerantwort der Schnittstelle."""

    error: ErrorInfo


class ServerHealth(Model):
    """Antwort von ``GET /api/health``. ``app`` ist der Marker, an dem die App den Server erkennt."""

    app: Literal["stowly"]
    status: Literal["ok"]
    version: str
    protocol: int
    time: Timestamp
    configured: bool = Field(
        description=(
            "false = es gibt noch kein Haushalts-Passwort. Die App zeigt dann die Einrichtung "
            "(POST /api/setup/password)."
        )
    )


class LoginRequest(Model):
    password: str = Field(min_length=1, max_length=LIMITS["password"])
    device_name: DeviceName


class Device(Model):
    id: Uuid
    name: DeviceName
    created_at: Timestamp
    last_seen_at: Timestamp | None
    revoked_at: Timestamp | None
    current: bool = Field(description="true = das Gerät, das gerade fragt.")


class LoginResponse(Model):
    token: str = Field(
        description="Geräte-Token; bei jedem Aufruf als 'Authorization: Bearer <token>' senden."
    )
    device: Device


class DeviceList(Model):
    devices: list[Device]


class DeviceUpdate(Model):
    name: DeviceName


class LookupResultState(StrEnum):
    """Ergebnis von ``GET /api/lookup/{barcode}`` (docs/sync-protokoll.md, Abschnitt 10)."""

    FOUND = "found"  # Open Food Facts kennt den Barcode (gespeichert oder eben abgefragt)
    NOT_FOUND = "not_found"  # Open Food Facts kennt ihn nicht
    PENDING = "pending"  # in der Wartezeit keine Antwort; der Server fragt im Hintergrund weiter
    SKIPPED = "skipped"  # ladeninterner Code (Präfix 2): wird nie nachgeschlagen
    DISABLED = "disabled"  # Nachschlagen ist am Server ausgeschaltet (STOWLY_OFF_ENABLED)


class LookupResult(Model):
    """Antwort von ``GET /api/lookup/{barcode}``. Leere Felder sind ``""``, nie ``null`` (außer ``image_id``)."""

    barcode: Barcode
    state: LookupResultState
    name: ProductName = Field(description="Wie beim Füllen eines Produkts aufbereitet; leer, wenn unbekannt.")
    brand: BrandName = Field(description="Der erste Eintrag von brands; leer, wenn unbekannt.")
    quantity: QuantityText = Field(description="Packungsgröße ohne Schätzzeichen; leer, wenn unbekannt.")
    image_id: str | None = Field(
        description="Bild-ID für GET /api/images/{id}, wenn das Bild schon beim Server liegt; sonst null."
    )
    fetched_at: Timestamp | None = Field(
        description=(
            "Wann Open Food Facts dieses Ergebnis geliefert hat; null bei pending, skipped, disabled und "
            "bei Ergebnissen von vor 0.5.0 ohne Zeitpunkt."
        )
    )
    throttled: bool = Field(
        description=(
            "Nur bei POST …/refresh: true = nicht neu gefragt, weil dieser Barcode in der letzten Minute "
            "schon neu gefragt wurde oder Open Food Facts gerade bremst; die Antwort ist der gespeicherte "
            "Stand. Bei GET immer false."
        )
    )


# Neuabruf (POST /api/lookup/{barcode}/refresh, docs/sync-protokoll.md, 10): je Barcode höchstens
# einmal in so vielen Sekunden; sonst kommt das gespeicherte Ergebnis mit throttled = true.
LOOKUP_REFRESH_GAP_S = 60


class ProductImageInput(Model):
    """``PUT /api/products/{product_id}/image``: das Bild eines Produkts setzen oder entfernen."""

    image_id: str | None = Field(
        max_length=100,
        description=(
            "Ein Bild, das Stowly gespeichert hat (image_id aus LookupResult); null entfernt das Bild. "
            "Ein unbekanntes Bild gibt 422."
        ),
    )


class EventRecord(Model):
    """Ein Eintrag des Ereignisprotokolls."""

    id: int
    at: Timestamp = Field(description="Wann es geschah (Serverzeit, aus dem Befehl berechnet).")
    recorded_at: Timestamp = Field(description="Wann der Server es verbucht hat.")
    device_id: Uuid | None
    command_id: Uuid | None
    type: str
    entity: str
    entity_id: str
    data: dict[str, Any]


class EventPage(Model):
    events: list[EventRecord] = Field(description="Neueste zuerst.")
    next_before: int | None = Field(description="Als ?before= mitsenden, um weiterzublättern; null = Ende.")


# --- Statistik (GET /api/stats) ---------------------------------------------------------


class StatsMonth(Model):
    month: Month = Field(description="Kalendermonat in der Zeitzone des Servers, 'YYYY-MM'.")
    consumed: int = Field(ge=0, description="Packungen, in diesem Monat als verbraucht entnommen.")
    discarded: int = Field(ge=0, description="Packungen, in diesem Monat als entsorgt entnommen.")


class StatsProduct(Model):
    product_id: Uuid = Field(description="Das Produkt; nach einer Zusammenführung das Ziel.")
    name: ProductName = Field(description="Name des Produkts; leer bei Platzhaltern.")
    barcode: Barcode | None = Field(description="Erster Barcode, als Anzeige für Platzhalter; null = keiner.")
    discarded: int = Field(ge=1, description="Entsorgte Packungen im Zeitraum.")


class StatsZone(Model):
    zone_id: Uuid
    name: ZoneName
    consumed: int = Field(ge=0)
    discarded: int = Field(ge=0)


class Stats(Model):
    """Verbraucht und entsorgt im Zeitraum. „Versehentlich" (mistake) zählt nirgends mit."""

    start: Month = Field(description="Erster Monat des Zeitraums.")
    end: Month = Field(description="Letzter Monat des Zeitraums (eingeschlossen).")
    months: list[StatsMonth] = Field(description="Jeder Monat des Zeitraums, aufsteigend, auch leere.")
    consumed: int = Field(ge=0)
    discarded: int = Field(ge=0)
    discarded_share: Share | None = Field(
        description="Anteil des Entsorgten an verbraucht + entsorgt, 0 bis 1; null, wenn beides 0 ist."
    )
    top_discarded: list[StatsProduct] = Field(
        description="Die am häufigsten entsorgten Produkte, meiste zuerst, höchstens 10."
    )
    zones: list[StatsZone] = Field(
        description="Je nicht gelöschter Zone, in der Reihenfolge der Zonen, auch mit 0."
    )
    timezone: str = Field(description="Zeitzone, in der die Monate gerechnet sind (STOWLY_TIMEZONE).")


# --- Sensor für Home Assistant (GET /api/ha/summary) ------------------------------------


class HaSummaryNext(Model):
    """Das nächste ablaufende Produkt: die nicht abgelaufene Packung mit dem frühesten MHD."""

    name: str = Field(description="Anzeigename des Produkts (bei Platzhaltern der Barcode).")
    best_before: DateStr
    days: int = Field(ge=0, description="Tage bis zum MHD; 0 = heute.")
    count: int = Field(ge=1, description="Packungen dieses Produkts mit diesem MHD.")
    zone: str = Field(description="Name der Zone der ersten dieser Packungen.")


class HaSummary(Model):
    """Zusammenfassung für die rest-Integration von Home Assistant (docs/integrationen.md, Abschnitt 6)."""

    state: int = Field(
        ge=0, description="Zustand des Sensors: Packungen, die bald ablaufen (heute eingeschlossen)."
    )
    today: int = Field(ge=0, description="Davon: Packungen, deren MHD heute ist.")
    expired: int = Field(ge=0, description="Abgelaufene Packungen.")
    total: int = Field(ge=0, description="Packungen im Bestand.")
    next: HaSummaryNext | None = Field(description="Das nächste ablaufende Produkt; null = keines.")
    shopping: int = Field(ge=0, description="Offene Einträge der Einkaufsliste.")
    recalled: int = Field(
        default=0,
        ge=0,
        description=(
            "Seit 0.9.0: Packungen im Bestand mit Hinweis auf einen Rückruf (docs/integrationen.md, Abschnitt 15), "
            "beide Stufen, ohne ausgeblendete. 0 auch, wenn der Server nicht prüft."
        ),
    )
    soon_list: list[str] = Field(
        description="Bald ablaufend, nach MHD, höchstens 5 Einträge wie 'Joghurt (16.11.)'."
    )
    expired_list: list[str] = Field(description="Abgelaufen, nach MHD, höchstens 5 Einträge.")
    shopping_list: list[str] = Field(description="Offene Einträge der Einkaufsliste, höchstens 5.")
    message: str = Field(
        max_length=HA_SUMMARY_MESSAGE_MAX, description="Fertiger deutscher Satz zum Vorlesen."
    )
    updated_at: Timestamp = Field(description="Serverzeit der Antwort.")


# --- Liste aller Waren für Home Assistant (GET /api/ha/stock) ---------------------------


class HaStockProduct(Model):
    """Ein Produkt in einer Zone: seine Packungen dort, beschrieben durch die mit dem frühesten MHD."""

    name: str = Field(
        max_length=HA_STOCK_NAME_MAX,
        description="Anzeigename des Produkts (bei Platzhaltern der Barcode), höchstens 60 Zeichen.",
    )
    count: int = Field(ge=1, description="Packungen dieses Produkts in dieser Zone.")
    best_before: DateStr | None = Field(
        description="Das früheste MHD dieser Packungen; null = keine hat ein MHD."
    )
    mhd: str | None = Field(description="best_before als TT.MM.JJJJ zum Anzeigen; null wie best_before.")
    days: int | None = Field(
        description="Tage bis best_before: 0 = heute, negativ = abgelaufen; null wie best_before."
    )
    state: Literal["none", "ok", "soon", "expired"] = Field(
        description="Warnstufe der Packung mit dem frühesten MHD (none = ohne MHD)."
    )


class HaStockZone(Model):
    """Eine Zone mit Bestand."""

    name: str = Field(description="Name der Zone.")
    count: int = Field(ge=1, description="Packungen in dieser Zone, auch wenn die Liste gekürzt ist.")
    products: list[HaStockProduct] = Field(
        description="Nach dem frühesten MHD (ohne MHD zuletzt), dann nach Name, dann nach Produkt."
    )


class HaStock(Model):
    """Alle Waren im Bestand je Zone, für die rest-Integration von Home Assistant (docs/integrationen.md, 6.3)."""

    state: int = Field(ge=0, description="Zustand des Sensors: Packungen im Bestand.")
    product_count: int = Field(ge=0, description="Verschiedene Produkte im Bestand.")
    zones: list[HaStockZone] = Field(description="Zonen mit Bestand, in der Reihenfolge der Zonen.")
    truncated: bool = Field(
        description="true: nach 300 Einträgen gekürzt; state, product_count und count zählen trotzdem alles."
    )
    updated_at: Timestamp = Field(description="Serverzeit der Antwort.")


# --- Push (GET /api/push/key, PUT und DELETE /api/push/subscription, POST /api/push/test) --


class PushKey(Model):
    public_key: str = Field(
        description=(
            "Öffentlicher VAPID-Schlüssel des Servers: P-256, unkomprimiert (65 Byte), base64url ohne "
            "Füllzeichen. Für pushManager.subscribe als applicationServerKey."
        )
    )


class PushSubscriptionKeys(Model):
    p256dh: str = Field(
        min_length=1, max_length=120, description="Öffentlicher Schlüssel des Browsers (65 Byte), base64url."
    )
    auth: str = Field(min_length=1, max_length=40, description="Geheimnis des Abos (16 Byte), base64url.")


class PushSubscriptionInput(Model):
    """Das Push-Abo dieses Geräts; ersetzt ein früheres desselben Geräts."""

    endpoint: str = Field(
        min_length=1,
        max_length=LIMITS["push_endpoint"],
        description="https-Adresse beim Push-Dienst (PushSubscription.endpoint); nur bekannte Push-Dienste.",
    )
    keys: PushSubscriptionKeys
    origin: str = Field(
        min_length=1,
        max_length=LIMITS["push_origin"],
        description="Ursprung der App (location.origin); daraus baut der Server die Adresse in der Nachricht.",
    )


class PushTestStatus(StrEnum):
    SENT = "sent"  # der Push-Dienst hat die Nachricht angenommen (2xx)
    GONE = "gone"  # das Abo gilt nicht mehr (404, 410); der Server hat es gelöscht
    REJECTED = "rejected"  # der Push-Dienst lehnt ab (400, 401, 403, 413): Einrichtung prüfen
    FAILED = "failed"  # vorübergehend: 429, 5xx, Netzfehler, Zeitüberschreitung


class PushTestResult(Model):
    status: PushTestStatus
    http_status: int | None = Field(description="Antwort des Push-Dienstes; null ohne Antwort.")
    message: str = Field(description="Deutscher Klartext, als Rückfall anzeigbar.")


# --- Zustand der Integrationen (GET /api/integrations) ----------------------------------


class BackupFile(Model):
    """Eine Sicherung im Ordner (nur Dateien von Stowly: stowly-JJJJ-MM-TT-HHMM.sqlite3.gz.age)."""

    name: str
    size: Count = Field(description="Größe in Byte.")
    created_at: Timestamp = Field(description="Zeit aus dem Dateinamen bzw. der Datei.")


class BackupStatus(Model):
    """Automatische Sicherung (docs/integrationen.md, Abschnitt 3). Nie ein Schlüssel im Klartext."""

    configured: bool = Field(
        description=(
            "Die Sicherung ist wirksam: an, mit mindestens einem öffentlichen Schlüssel und einem "
            "brauchbaren Ordner."
        )
    )
    folder: str | None = Field(description="Ordner im Container, in dem die Sicherungen liegen.")
    files: list[BackupFile] = Field(
        description="Sicherungen im Ordner, neueste zuerst, höchstens LIMITS.backup_files_listed."
    )
    problem: str | None = Field(
        description="Warum die Sicherung aus ist, obwohl etwas gesetzt ist; sonst null."
    )
    time: TimeOfDay | None = Field(
        description="Wirksame Uhrzeit der täglichen Sicherung (aus der App, sonst die Vorgabe); null ohne jede Einstellung."
    )
    recipients: list[str] = Field(description="Öffentliche age-Schlüssel, gekürzt: 'age1ql3z…ac8p'.")
    last_ok_at: Timestamp | None = Field(description="Letzte gelungene Sicherung.")
    last_file: str | None = Field(description="Dateiname der letzten gelungenen Sicherung.")
    last_size: Count | None = Field(description="Größe der letzten gelungenen Sicherung in Byte.")
    last_error: str | None = Field(description="Fehler des letzten Versuchs; null nach einem Erfolg.")
    last_error_at: Timestamp | None
    next_at: Timestamp | None = Field(description="Nächster geplanter Versuch; null = keiner.")
    warning: bool = Field(
        description="Seit 48 Stunden keine gelungene Sicherung (Regel: docs/integrationen.md, 3.6)."
    )


class HaState(StrEnum):
    """Ergebnis des letzten Abgleichs mit Home Assistant."""

    OFF = "off"  # nicht eingerichtet
    PENDING = "pending"  # eingerichtet, seit dem Start noch kein Abgleich
    OK = "ok"  # letzter Abgleich gelungen
    UNAUTHORIZED = "unauthorized"  # HA lehnt den Token ab (401)
    NOT_FOUND = "not_found"  # die To-do-Liste gibt es nicht (404)
    UNAVAILABLE = "unavailable"  # HA antwortet, die Liste ist aber nicht verfügbar
    UNREACHABLE = "unreachable"  # HA nicht erreichbar: Netz, Zeitüberschreitung, Zertifikat
    ERROR = "error"  # anderer Fehler (5xx, unerwartete Antwort)


class HaStatus(Model):
    """Home Assistant und Bring! (docs/integrationen.md, Abschnitt 5). Nie ein Token."""

    configured: bool = Field(
        description="Adresse, Token und To-do-Liste aus der App sind wirksam: Der Abgleich mit Bring! läuft."
    )
    problem: str | None = Field(
        description=(
            "Warum der Abgleich oder der Sensor nicht wirkt, obwohl etwas gesetzt ist (etwa: der Token oder "
            "der Sensor-Token fehlt nach einem Zurückspielen); sonst null."
        )
    )
    entity: str | None = Field(description="Die wirksame To-do-Liste in HA.")
    state: HaState
    last_ok_at: Timestamp | None = Field(description="Letzter gelungener Abgleich.")
    last_error: str | None = Field(description="Fehler des letzten Abgleichs; null nach einem Erfolg.")
    last_error_at: Timestamp | None
    linked: int = Field(ge=0, description="Offene Einträge, die gerade in Bring! stehen.")
    sensor: bool = Field(description="Der Sensor ist eingerichtet: Es gibt einen Sensor-Token aus der App.")


class PushStatus(Model):
    """Benachrichtigungen per Web-Push (docs/integrationen.md, Abschnitt 4)."""

    configured: bool = Field(
        description="Ein Kontakt für die Push-Dienste ist in der App eingetragen; ohne ihn ist Push aus."
    )
    problem: str | None = Field(description="Warum Push aus ist, obwohl etwas gesetzt ist; sonst null.")
    subscriptions: int = Field(ge=0, description="Geräte des Haushalts mit Push-Abo.")
    this_device: bool = Field(description="Das fragende Gerät hat ein Abo beim Server.")
    last_run_at: Timestamp | None = Field(description="Letzter Lauf der Tagesnachricht, auch ohne Neues.")
    last_sent_at: Timestamp | None = Field(description="Letzte verschickte Tagesnachricht.")
    last_error: str | None = Field(description="Fehler des letzten Laufs; null nach einem Erfolg.")


class UpdateState(StrEnum):
    """Wo ein Update steht (docs/integrationen.md, 10.4)."""

    IDLE = "idle"  # nichts angefordert, oder das Ergebnis ist überholt (10.4, Regel 6)
    REQUESTED = "requested"  # angefordert, der Updater hat es noch nicht aufgenommen
    INSTALLING = "installing"  # der Updater arbeitet daran
    DONE = "done"  # installiert: Dieser Server läuft mit state_version
    FAILED = "failed"  # gescheitert; state_message sagt warum, die vorige Version läuft


class UpdaterKind(StrEnum):
    """Welcher Updater sich meldet (docs/integrationen.md, 10.3, 10.6 und 10.7)."""

    SCRIPT = "script"  # das frühere Update-Skript auf dem Rechner (bis 0.6.1, nur mit Docker Compose)
    CONTAINER = "container"  # Updater-Container (python -m stowly.updater, Engine API)


class UpdateStatus(Model):
    """Updates über GitHub (docs/integrationen.md, Abschnitt 10). Nie ein Token."""

    configured: bool = Field(
        description="Updates sind an: Der Schalter „Nach neuen Versionen suchen“ in der App ist an."
    )
    repo: str | None = Field(description="Das Repository der Releases; null, solange Updates aus sind.")
    current: str = Field(description="Version dieses Servers.")
    latest: str | None = Field(
        description='Version des neuesten Releases ohne „v"; null = noch nicht gefragt oder keins.'
    )
    latest_name: str | None = Field(description="Titel des neuesten Releases.")
    notes: str | None = Field(
        description="Änderungen des neuesten Releases als Markdown-Text, höchstens 4000 Zeichen."
    )
    published_at: Timestamp | None = Field(description="Wann das neueste Release erschienen ist.")
    url: str | None = Field(description="Seite des neuesten Releases auf GitHub.")
    available: bool = Field(description="latest ist neuer als current.")
    checked_at: Timestamp | None = Field(description="Letzte gelungene Abfrage bei GitHub.")
    check_error: str | None = Field(description="Fehler der letzten Abfrage; null nach einem Erfolg.")
    updater_ready: bool = Field(
        description="Der Updater auf dem Rechner hat sich vor höchstens 10 Minuten gemeldet."
    )
    updater_seen_at: Timestamp | None = Field(description="Letzte Meldung des Updaters.")
    updater_kind: UpdaterKind | None = Field(
        description="Welcher Updater sich zuletzt gemeldet hat; null = noch keiner."
    )
    updater_version: str | None = Field(description="Version des Updaters, soweit er sie meldet.")
    updater_command: str | None = Field(
        description=(
            "Befehl, der den Updater-Container anlegt oder erneuert (einmal als root, etwa im "
            "Aufgabenplaner von DSM); null, wenn Stowly seinen Container nicht erkennt."
        )
    )
    state: UpdateState
    state_version: str | None = Field(description="Die Version, um die es in state geht.")
    state_at: Timestamp | None = Field(description="Seit wann state gilt.")
    state_message: str | None = Field(
        description="Erklärung zu state, bei failed der Grund; sonst meist null."
    )


class UpdateInstallInput(Model):
    """Anforderung eines Updates (POST /api/update/install)."""

    version: Annotated[str, Field(pattern=VERSION_PATTERN, max_length=40)] = Field(
        description="Die Version, die die App als neueste gezeigt hat; muss latest sein."
    )


class IntegrationStatus(Model):
    """Zustand von Sicherung, Home Assistant, Push und Updates für die Einstellungen der App."""

    timezone: str = Field(
        description="Zeitzone des Servers für Uhrzeiten und den heutigen Tag (STOWLY_TIMEZONE)."
    )
    backup: BackupStatus
    ha: HaStatus
    push: PushStatus
    update: UpdateStatus


# --- Einrichtung (docs/sync-protokoll.md, 11.6; docs/integrationen.md, Abschnitt 11) -----

# Zertifikat des Servers: so viele Tage gültig; neu ausgestellt, sobald weniger als
# SERVER_CERT_RENEW_DAYS übrig sind (Apple erlaubt höchstens 825 Tage, 397 halten auch strengere Regeln).
SERVER_CERT_DAYS = 397
SERVER_CERT_RENEW_DAYS = 60
# Zertifikat eines gekoppelten Pi: so viele Tage; die App warnt PI_CERT_WARN_DAYS vor dem Ende.
PI_CERT_DAYS = 825
PI_CERT_WARN_DAYS = 60
# Port, unter dem HTTPS von außen erreichbar ist, solange Stowly ihn nicht kennt.
HTTPS_PORT_DEFAULT = 8443

NewPassword = Annotated[str, Field(min_length=LIMITS["password_min"], max_length=LIMITS["password"])]
SetupAddressText = Annotated[str, Field(min_length=1, max_length=LIMITS["setup_address"])]
PortNumber = Annotated[int, Field(ge=1, le=65535)]


class SetupPasswordInput(Model):
    """Das erste Haushalts-Passwort (``POST /api/setup/password``)."""

    password: NewPassword
    device_name: DeviceName


class PasswordChangeInput(Model):
    """Neues Haushalts-Passwort (``POST /api/auth/password``)."""

    current_password: str = Field(min_length=1, max_length=LIMITS["password"])
    new_password: NewPassword


class PasswordSource(StrEnum):
    """Woher das Haushalts-Passwort kommt. Es gibt nur diesen einen Ort; das Feld bleibt für ältere Apps."""

    APP = "app"  # nur sein Hash steht in der Datenbank (gesetzt in der App oder mit --set-password)


class ConfigSource(StrEnum):
    """Woher ein wirksamer Wert kommt (docs/integrationen.md, Abschnitt 12)."""

    APP = "app"  # in der App gesetzt
    DEFAULT = "default"  # Vorgabe von Stowly


class SetupStepId(StrEnum):
    """Die Schritte des Assistenten nach dem Passwort, in dieser Reihenfolge."""

    HTTPS = "https"  # sichere Verbindung
    PRINTER = "printer"  # Drucker (Raspberry Pi)
    BACKUP = "backup"  # Sicherung (seit Stufe B)
    UPDATES = "updates"  # Updates
    NOTIFICATIONS = "notifications"  # Benachrichtigungen
    HOME_ASSISTANT = "home_assistant"  # Home Assistant und Bring! (seit Stufe B)


class SetupStepState(StrEnum):
    OPEN = "open"
    DONE = "done"
    SKIPPED = "skipped"


class SetupStep(Model):
    id: SetupStepId
    state: SetupStepState = Field(description="Wie die App den Schritt markiert hat; ohne Markierung open.")
    ready: bool = Field(
        description=(
            "Aus Sicht des Servers erledigt: https = eine angemeldete Anfrage kam über den HTTPS-Listener; "
            "printer = es gibt einen Drucker; backup = die Sicherung ist wirksam und es gibt eine "
            "gelungene; updates = Updates sind an; notifications = ein Kontakt für die Push-Dienste ist "
            "wirksam; home_assistant = der Abgleich mit Home Assistant ist eingerichtet."
        )
    )
    changed_at: Timestamp | None = Field(description="Wann state zuletzt gesetzt wurde.")


class AddressSource(StrEnum):
    LEARNED = "learned"  # aus der Kopfzeile Host einer Anfrage gelernt
    MANUAL = "manual"  # in der App eingetragen


class SetupAddress(Model):
    address: str = Field(description="IP-Adresse oder Name, unter dem Stowly erreichbar ist, ohne Port.")
    source: AddressSource
    in_certificate: bool = Field(description="Das aktuelle Zertifikat des Servers gilt für diese Adresse.")


class CaInfo(Model):
    """Die Zertifizierungsstelle von Stowly. Nie ein Schlüssel."""

    name: str
    fingerprint_sha256: str = Field(
        description="SHA-256 des Zertifikats, Großbuchstaben mit Doppelpunkten (AB:CD:…)."
    )
    not_after: Timestamp
    created_by_stowly: bool = Field(description="false = von Hand nach /data/tls gelegt.")
    name_constraints: bool = Field(description="Die CA beglaubigt nur Adressen im Heimnetz.")


class CertificateInfo(Model):
    """Das Zertifikat des HTTPS-Listeners."""

    addresses: list[str] = Field(description="Adressen (SAN) des Zertifikats.")
    not_after: Timestamp


class PortSource(StrEnum):
    DEFAULT = "default"  # Vorgabe HTTPS_PORT_DEFAULT
    LEARNED = "learned"  # aus einer Anfrage über den HTTPS-Listener gelernt
    MANUAL = "manual"  # in der App eingetragen


class HttpsStatus(Model):
    """HTTPS durch Stowly selbst (docs/integrationen.md, Abschnitt 11)."""

    enabled: bool = Field(
        description=(
            "Stowly hat einen HTTPS-Listener: im Image immer (Port 8443), im Quell-Checkout nur mit "
            "--https-port."
        )
    )
    listening: bool = Field(description="Der HTTPS-Listener läuft.")
    problem: str | None = Field(
        description="Warum HTTPS nicht läuft oder kein brauchbares Zertifikat hat; sonst null."
    )
    port: PortNumber | None = Field(
        description="Port, unter dem HTTPS von außen erreichbar ist; null ohne HTTPS-Listener."
    )
    port_source: PortSource
    http_port: PortNumber | None = Field(
        description=(
            "Port, unter dem HTTP von außen erreichbar ist, gelernt aus Anfragen über HTTP (für den "
            "Download der CA und den Befehl für den Pi); null = noch nicht gesehen."
        )
    )
    addresses: list[SetupAddress] = Field(description="Höchstens 10, gelernte zuerst.")
    origins: list[str] = Field(description="HTTPS-Ursprünge der App, etwa https://192.168.1.10:8443.")
    seen_at: Timestamp | None = Field(description="Letzte angemeldete Anfrage über den HTTPS-Listener.")
    via_https: bool = Field(
        description=(
            "Diese Anfrage kam direkt über den HTTPS-Listener von Stowly. Seit 0.8.0 false, wenn sie Kopfzeilen "
            "eines Reverse Proxy trägt (Forwarded, X-Forwarded-For, X-Forwarded-Proto, X-Forwarded-Host, "
            "X-Real-IP): Dann sieht das Gerät das Zertifikat des Proxy, nicht das von Stowly."
        )
    )
    ca: CaInfo | None = Field(description="null = keine nutzbare CA (problem sagt warum).")
    certificate: CertificateInfo | None


class PairedPrinter(Model):
    """Ein Drucker an einem gekoppelten Pi, mit dem Ablauf von dessen Zertifikat."""

    printer_id: Uuid
    hostname: str = Field(description="Hostname des Pi bei der Kopplung.")
    not_after: Timestamp = Field(
        description="Ablauf des Zertifikats; die App warnt PI_CERT_WARN_DAYS Tage vorher."
    )
    version: str | None = Field(
        description=(
            "Version des Druckdienstes bei der Kopplung oder, seit 0.9.0, bei einer Sichtung danach "
            "(printer.report); null = nicht gemeldet. Daran sieht die App ohne Abfrage, ob der Pi ein Papier "
            "im Format 2 drucken kann (docs/etiketten.md, 3.4)."
        )
    )
    model: str | None = Field(
        description="Druckermodell bei der Kopplung, etwa QL-570; null = keins erkannt."
    )


class SetupStatus(Model):
    """Stand der Einrichtung (``GET /api/setup``). Nie ein Schlüssel, nie ein Passwort."""

    password_source: PasswordSource
    steps: list[SetupStep] = Field(description="Alle Schritte, in der Reihenfolge des Assistenten.")
    finished_at: Timestamp | None = Field(
        description="Wann die Einrichtung abgeschlossen wurde; null = offen."
    )
    paired_printers: list[PairedPrinter] = Field(
        description=(
            "Je nicht gelöschtem Drucker die jüngste Kopplung eines Pi, früheste Ablaufzeit zuerst. "
            "Daran warnt jedes Gerät vor dem Ablauf des Zertifikats."
        )
    )
    https: HttpsStatus


class SetupStepChange(Model):
    id: SetupStepId
    state: SetupStepState


class SetupChanges(Model):
    """Änderungen an der Einrichtung (``PATCH /api/setup``). Nur vorhandene Felder zählen."""

    step: SetupStepChange = Field(default=None, description="Einen Schritt markieren.")
    finished: bool = Field(default=None, description="true = abschließen, false = wieder öffnen.")
    addresses: list[SetupAddressText] = Field(
        default=None,
        max_length=LIMITS["setup_addresses"],
        description=(
            "Die von Hand eingetragenen Adressen (IP oder Name, ohne Port); ersetzt die bisherigen. "
            "Gelernte bleiben. Jede muss im Heimnetz liegen und von der CA gedeckt sein."
        ),
    )
    https_port: PortNumber | None = Field(
        default=None, description="Port, unter dem HTTPS von außen erreichbar ist; null = wieder lernen."
    )


# --- Einstellungen des Servers aus der App (docs/integrationen.md, Abschnitt 12) ---------

PushContact = Annotated[str, Field(min_length=1, max_length=LIMITS["push_contact"])]


class PushConfig(Model):
    contact: str | None = Field(
        description="Wirksamer Kontakt für die Push-Dienste (mailto: oder https); null = keiner, Push ist aus."
    )
    source: ConfigSource


class UpdateConfig(Model):
    enabled: bool = Field(description="Der Server fragt GitHub nach neuen Versionen.")
    repo: str | None = Field(description="Das Repository der Releases; es steht fest im Code.")
    source: ConfigSource = Field(description="app: Schalter in der App; default: noch nicht geschaltet, aus.")
    available: bool = Field(
        description=(
            "Immer true: Der Schalter wirkt an jedem Server, denn das Repository steht fest im Code. "
            "Das Feld bleibt für ältere Apps."
        )
    )


BackupRecipient = Annotated[str, Field(min_length=1, max_length=LIMITS["backup_recipient"])]
# Die automatische Sicherung läuft täglich um diese Uhrzeit, solange nichts anderes eingestellt ist.
BACKUP_TIME_DEFAULT = "03:30"


class BackupFolderSource(StrEnum):
    """Woher der Ordner der Sicherungen kommt (docs/plan-einrichtung-b.md, Abschnitt 1)."""

    MOUNTED = "mounted"  # /backups ist als eigener Ordner eingebunden und beschreibbar
    DATA = "data"  # /data/backups im Datenordner (Vorgabe ohne eigenen Ordner)


class BackupRecipientInfo(Model):
    """Ein öffentlicher age-Schlüssel der Sicherung. Nie ein geheimer Schlüssel."""

    key: str = Field(description="Der öffentliche Schlüssel, vollständig (age1…).")
    short: str = Field(description="Gekürzt für die Anzeige, etwa 'age1ql3z…ac8p'.")
    added_at: Timestamp | None = Field(
        description="Wann er in der App hinzukam; null, wenn der Zeitpunkt fehlt."
    )


class BackupConfig(Model):
    enabled: bool = Field(description="Die automatische Sicherung ist an.")
    enabled_source: ConfigSource = Field(
        description="app: Schalter in der App; default: noch nie geschaltet, dann an."
    )
    recipients: list[BackupRecipientInfo]
    recipients_source: ConfigSource
    time: TimeOfDay = Field(description="Uhrzeit der täglichen Sicherung, Zeitzone des Servers.")
    time_source: ConfigSource
    folder: str = Field(description="Ordner im Container, in den die Sicherungen gehen.")
    folder_source: BackupFolderSource
    folder_problem: str | None = Field(
        description="Warum der Ordner nicht taugt (fehlt, nicht beschreibbar); sonst null."
    )
    folder_hint: str | None = Field(
        description=(
            "Hinweis, wenn ein eigener Ordner /backups eingebunden ist, aber nicht taugt (etwa ohne "
            "Schreibrecht für Benutzer 10001): Die Sicherungen gehen dann in den Datenordner. Sonst null."
        )
    )


class ServerConfig(Model):
    """Einstellungen des Servers aus der App (docs/integrationen.md, Abschnitt 12); nie ein Geheimnis."""

    push: PushConfig
    update: UpdateConfig
    backup: BackupConfig


class ServerConfigChanges(Model):
    """``PATCH /api/server-config``. Nur vorhandene Felder zählen."""

    push_contact: PushContact | None = Field(
        default=None,
        description=(
            "mailto:<Adresse> oder eine https-Adresse; eine Adresse ohne mailto: bekommt es davor. "
            "null = entfernen (Push ist dann aus)."
        ),
    )
    update_enabled: bool = Field(default=None)
    backup_enabled: bool = Field(default=None, description="Die automatische Sicherung an oder aus.")
    backup_time: TimeOfDay | None = Field(
        default=None, description=f"Uhrzeit HH:MM; null = wieder die Vorgabe {BACKUP_TIME_DEFAULT}."
    )
    backup_recipients: list[BackupRecipient] = Field(
        default=None,
        max_length=LIMITS["backup_recipients"],
        description=(
            "Die öffentlichen age-Schlüssel (age1…); ersetzt die bisherigen aus der App. Ein geheimer "
            "Schlüssel (AGE-SECRET-KEY-…) gibt 422, ohne ihn zu wiederholen. Kommt ein Schlüssel hinzu, "
            "braucht es current_password."
        ),
    )
    current_password: str = Field(
        default=None,
        min_length=1,
        max_length=LIMITS["password"],
        description=(
            "Das Haushalts-Passwort. Nötig, wenn backup_recipients einen Schlüssel hinzufügt: Wer einen "
            "Schlüssel hinzufügt, kann jede künftige Sicherung lesen (samt Passwort-Hash). Fehlt es, 422 an "
            "['body', 'current_password']; falsch: 401 invalid_password über die Bremse der Anmeldung (dann "
            "auch 429). Entfernen braucht es nicht."
        ),
    )


# --- Sicherung jetzt und Zurückspielen (docs/sync-protokoll.md, 11.9) ------------------

# Eine hochgeladene Sicherung darf so groß sein; der Server braucht das Dreifache an freiem Platz.
RESTORE_MAX_BYTES = 512 * 1024 * 1024
# upload_id und restore_id gelten so viele Sekunden.
RESTORE_ID_TTL_S = 1800
# So lange bleibt die Datenbank vor dem Zurückspielen für „Rückgängig".
RESTORE_UNDO_DAYS = 7
RestoreId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class RestoreKind(StrEnum):
    """Was hochgeladen wurde, an den ersten Bytes erkannt."""

    AGE = "age"  # verschlüsselte Sicherung von Stowly (.sqlite3.gz.age)
    GZIP = "gzip"  # gepackte Datenbank (.sqlite3.gz)
    SQLITE = "sqlite"  # Datenbank ohne alles (etwa die frühere Sicherung zum Herunterladen)


class RestoreUpload(Model):
    """Antwort auf ``PUT /api/restore/upload``."""

    upload_id: RestoreId
    kind: RestoreKind
    size: Count = Field(description="Größe in Byte.")


class RestoreCheckInput(Model):
    """``POST /api/restore/check``: die hochgeladene Datei prüfen, bei age mit dem geheimen Schlüssel."""

    upload_id: RestoreId
    identity: str | None = Field(
        default=None,
        max_length=LIMITS["restore_identity"],
        description=(
            "Der geheime age-Schlüssel (AGE-SECRET-KEY-1…), auch als Inhalt der Schlüsseldatei; Zeilen mit # "
            "zählen nicht. Nur für kind=age. Der Server speichert und loggt ihn nie."
        ),
    )


class RestoreCounts(Model):
    products: Count
    items: Count = Field(description="Vorräte (Packungen) im Bestand.")
    zones: Count
    shopping: Count = Field(description="Offene Einträge der Einkaufsliste.")


class RestorePreview(Model):
    """Was in der Sicherung steckt (Antwort auf ``POST /api/restore/check``)."""

    restore_id: RestoreId
    expires_at: Timestamp
    kind: RestoreKind
    schema_version: int = Field(ge=1, description="Version der Datenbank in der Sicherung.")
    current_schema_version: int = Field(ge=1, description="Version dieses Servers.")
    last_activity_at: Timestamp | None = Field(description="Jüngste Änderung in der Sicherung.")
    has_password: bool = Field(description="Die Sicherung enthält ein Haushalts-Passwort (nur sein Hash).")
    devices: Count = Field(description="Geräte in der Sicherung.")
    counts: RestoreCounts


class RestoreApplyInput(Model):
    """``POST /api/restore/apply``: die geprüfte Sicherung einspielen; Stowly startet danach neu."""

    restore_id: RestoreId
    password: str = Field(
        min_length=1,
        max_length=LIMITS["password"],
        description=(
            "Laufender Stowly: das jetzige Haushalts-Passwort. Erster Start: das Passwort aus der Sicherung "
            "(has_password) oder ein neues (sonst; dann gilt die Mindestlänge eines neuen Passworts)."
        ),
    )
    device_name: DeviceName = Field(
        default=None, description="Nur beim ersten Start: Name dieses Geräts für die Anmeldung."
    )


class RestoreApplied(Model):
    """Antwort 202 auf ``POST /api/restore/apply`` und ``POST /api/restore/undo``."""

    login: LoginResponse | None = Field(
        description=(
            "Nur beim ersten Start: Token und Gerät; es gilt, sobald /api/health nach dem Neustart wieder "
            "configured=true meldet. Ein laufender Stowly behält alle Anmeldungen."
        )
    )


class RestoreState(StrEnum):
    IDLE = "idle"  # nie zurückgespielt, oder der letzte Stand ist abgelaufen
    PENDING = "pending"  # eingespielt, der Neustart steht aus
    DONE = "done"  # zurückgespielt
    UNDONE = "undone"  # rückgängig gemacht
    FAILED = "failed"  # gescheitert; die bisherige Datenbank läuft weiter, message sagt warum


class RestoreStatus(Model):
    """``GET /api/restore``: der letzte Stand des Zurückspielens. Nie ein Schlüssel."""

    state: RestoreState
    at: Timestamp | None = Field(description="Seit wann state gilt.")
    message: str | None
    undo_until: Timestamp | None = Field(
        description=(
            f"Bis wann Rückgängig geht (RESTORE_UNDO_DAYS = {RESTORE_UNDO_DAYS} Tage); null = gar nicht."
        )
    )


# --- Home Assistant aus der App (docs/integrationen.md, Abschnitt 5 und 12) ------------

HaUrl = Annotated[str, Field(min_length=1, max_length=LIMITS["ha_url"])]
HaToken = Annotated[str, Field(min_length=1, max_length=LIMITS["ha_token"])]
HaEntity = Annotated[str, Field(pattern=r"^todo\.[a-z0-9_]+$", max_length=255)]


class HaSensorConfig(Model):
    source: ConfigSource = Field(description="app: in der App erzeugt; default: keiner.")
    set: bool
    set_at: Timestamp | None


class HaConfig(Model):
    """``GET /api/server-config/ha``. Nie ein Token: Der Token von HA steht in einem eigenen Speicher
    außerhalb der Datenbank und jeder Sicherung."""

    source: ConfigSource = Field(
        description="app: Adresse, Token oder Liste stehen in der App; default: nichts eingerichtet."
    )
    url: str | None
    entity: str | None
    token_set: bool
    token_set_at: Timestamp | None
    ca: bool = Field(description="Eine eigene CA für HA ist gesetzt (STOWLY_HA_CA, nur in der Umgebung).")
    configured: bool
    problem: str | None
    sensor: HaSensorConfig


class HaConfigChanges(Model):
    """``PATCH /api/server-config/ha``. Nur vorhandene Felder zählen. Eine neue Adresse ohne token im selben
    Aufruf löscht den gespeicherten Token."""

    url: HaUrl | None = Field(default=None, description="http(s)://Rechner[:Port]; null = entfernen.")
    entity: HaEntity | None = Field(default=None, description="Die To-do-Liste; null = entfernen.")
    token: HaToken | None = Field(default=None, description="Langlebiger Zugangs-Token; null = entfernen.")


class HaCheckInput(Model):
    """``POST /api/server-config/ha/check``. Ohne Felder: die wirksame Einrichtung prüfen."""

    url: HaUrl = Field(default=None)
    token: HaToken = Field(default=None)


class HaCheckState(StrEnum):
    OK = "ok"
    TOKEN_NEEDED = "token_needed"  # Adresse antwortet als HA, aber kein Token angegeben oder gespeichert
    UNAUTHORIZED = "unauthorized"  # HA lehnt den Token ab
    NOT_HA = "not_ha"  # unter der Adresse antwortet kein Home Assistant
    UNREACHABLE = "unreachable"  # nicht erreichbar: Netz, Zeitüberschreitung, Zertifikat
    ERROR = "error"  # anderer Fehler


class HaTodoList(Model):
    entity_id: str
    name: str
    open: int | None = Field(ge=0, description="Offene Einträge, soweit HA sie meldet.")


class HaCheck(Model):
    """Ergebnis der Prüfung. Nie eine rohe Antwort von HA, nie ein Token."""

    state: HaCheckState
    message: str = Field(description="Deutscher Klartext.")
    ha_version: str | None
    location_name: str | None
    lists: list[HaTodoList] = Field(description="To-do-Listen (todo.*), höchstens 100.")
    entity_found: bool | None = Field(
        description="Die wirksame To-do-Liste gibt es in HA; null = keine Liste eingerichtet."
    )


class HaSensorToken(Model):
    """Der Sensor-Token für HA (erzeugen bzw. anzeigen; nur angemeldet)."""

    token: str


# --- Pi koppeln (docs/sync-protokoll.md, 11.8; docs/etiketten.md) ----------------------

# Ein Kopplungscode gilt so viele Sekunden. Meldet sich der Pi (POST /api/pi/pair/start), gilt er ab
# da noch einmal so lange: Die Installation auf einem frischen Pi braucht Zeit.
PI_PAIRING_TTL_S = 1800
# Der Code: 8 Zeichen aus Crockford-Base32 (Ziffern und Großbuchstaben ohne I, L, O, U), angezeigt
# als XXXX-XXXX. Der Server liest ihn großzügig: Kleinschreibung, Bindestriche und Leerzeichen zählen
# nicht, O gilt als 0, I und L als 1.
PI_PAIRING_CODE_LENGTH = 8
PI_HOSTNAME_PATTERN = r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$"
PI_TOKEN_PATTERN = r"^[A-Za-z0-9_-]+$"
PI_CSR_MAX = 8192

PairingCode = Annotated[str, Field(min_length=PI_PAIRING_CODE_LENGTH, max_length=20)]
PiHostname = Annotated[str, Field(pattern=PI_HOSTNAME_PATTERN, max_length=63)]
SoftwareVersion = Annotated[str, Field(min_length=1, max_length=40)]


class PiPairingState(StrEnum):
    WAITING = "waiting"  # Code erzeugt, der Pi hat sich noch nicht gemeldet
    INSTALLING = "installing"  # der Pi hat sich gemeldet und richtet sich ein
    PAIRED = "paired"  # gekoppelt: Zertifikat ausgestellt, Drucker angelegt oder übernommen
    EXPIRED = "expired"  # die Frist lief ab, ohne dass der Pi gekoppelt wurde
    CANCELLED = "cancelled"  # abgebrochen oder durch einen neueren Code ersetzt


class PiPairingInput(Model):
    """Neuer Kopplungscode (``POST /api/pi/pairings``)."""

    origin: str = Field(
        min_length=1,
        max_length=LIMITS["push_origin"],
        description="Ursprung der App (location.origin): Der Pi erlaubt ihn, und der Befehl baut darauf auf.",
    )
    printer_id: Uuid | None = Field(
        default=None, description="Einen vorhandenen direkten Drucker übernehmen; null = neu anlegen."
    )


class PiInfo(Model):
    """Was der Pi beim Koppeln gemeldet hat."""

    hostname: str
    addresses: list[str] = Field(description="Seine IPv4-Adressen im Heimnetz.")
    model: str | None = Field(description="Erkanntes Druckermodell, etwa QL-570; null = keins erkannt.")
    printer_found: bool = Field(description="Beim Koppeln hing ein Brother-Drucker am USB.")
    version: str | None = Field(description="Version des Druckdienstes auf dem Pi.")
    not_after: Timestamp | None = Field(description="Ablauf seines Zertifikats; null vor der Kopplung.")


class PiPairing(Model):
    """Eine Kopplung (``POST /api/pi/pairings``, ``GET /api/pi/pairings/{pairing_id}``)."""

    id: Uuid
    state: PiPairingState
    code: str | None = Field(description="Der Code als XXXX-XXXX; nur in der Antwort auf POST, sonst null.")
    command: str | None = Field(
        description="Der fertige Befehl für den Pi; nur in der Antwort auf POST, sonst null."
    )
    expires_at: Timestamp
    printer_id: Uuid | None = Field(description="Der gewählte bzw. gekoppelte Drucker.")
    pi: PiInfo | None = Field(
        description="Was der Pi gemeldet hat; null, solange er sich nicht gemeldet hat."
    )


class PiPairStartInput(Model):
    """Der Pi meldet sich gleich nach dem Laden des Pakets (``POST /api/pi/pair/start``)."""

    code: PairingCode
    hostname: PiHostname
    version: SoftwareVersion | None = None


class PiPairInput(Model):
    """Die Kopplung selbst (``POST /api/pi/pair``), nach der Installation auf dem Pi."""

    code: PairingCode
    hostname: PiHostname
    addresses: list[Annotated[str, Field(min_length=7, max_length=15)]] = Field(
        min_length=1, max_length=8, description="IPv4-Adressen des Pi im Heimnetz, die zum Server zuerst."
    )
    csr: str = Field(
        min_length=1,
        max_length=PI_CSR_MAX,
        description=(
            "Zertifikatsantrag (PEM), Schlüssel P-256 oder RSA ab 2048 Bit. Betreff und Erweiterungen "
            "zählen nicht: Die Adressen bestimmt der Server."
        ),
    )
    token: str = Field(
        min_length=16,
        max_length=LIMITS["printer_token"],
        pattern=PI_TOKEN_PATTERN,
        description="Token des Druckdienstes; Stowly trägt es in die Konfiguration des Druckers ein.",
    )
    model: str | None = Field(default=None, max_length=LIMITS["printer_model"])
    printer_found: bool
    printer_id: Uuid | None = Field(
        default=None,
        description="Der Drucker einer früheren Kopplung (pairing.json); die Wahl in der App geht vor.",
    )
    version: SoftwareVersion | None = None


class PiPairResult(Model):
    """Antwort an den Pi. Enthält keine Geheimnisse."""

    printer_id: Uuid
    name: str = Field(description="Name des Druckers in Stowly.")
    certificate: str = Field(description="Das Zertifikat des Pi (PEM), von der CA von Stowly signiert.")
    ca: str = Field(description="Das Zertifikat der CA (PEM).")
    origins: list[str] = Field(description="Ursprünge der App, die direkt drucken dürfen.")
    urls: list[str] = Field(description="Adressen, unter denen die App den Druckdienst anspricht.")
    not_after: Timestamp


# ---------------------------------------------------------------------------------------------------
# Etiketten gestalten (seit 0.5.0; docs/plan-0.5.md, 1; docs/etiketten.md, 3.1 bis 3.4).
#
# Eine Gestaltung gilt für den ganzen Haushalt: ein Papier für alle Drucker, je eine Gestaltung für
# Packungs- und Zonen-Etiketten. Der Server erzeugt daraus die Vorlagen (LabelTemplate) und verteilt
# sie über den Sync wie die mitgelieferten. Ohne eigene Gestaltung gelten die mitgelieferten
# Vorlagen unverändert (gleicher hash).

# Länge eines Etiketts auf einer Endlosrolle, in ganzen Millimetern.
LABEL_LENGTH_MIN_MM = print_media.ENDLESS_LENGTH_MIN_MM
LABEL_LENGTH_MAX_MM = print_media.ENDLESS_LENGTH_MAX_MM
# Zeilen für den Namen (Feld title).
LABEL_TITLE_LINES_MAX = 3
# Seit 0.8.0: Schrift eines Felds in Millimetern (LabelField.size_mm); die App bietet Schritte von 0,2 mm.
LABEL_FONT_MM_MIN = 2.0
LABEL_FONT_MM_MAX = 12.0
LABEL_FONT_MM_STEP = 0.2
# Seit 0.8.0: QR-Code in Punkten je Modul bei 300 dpi (LabelQr.module_px). Vorlagen von Stowly verlangen
# mindestens 6 (min_module_px); kleiner liest die Hauptkamera eines Handys aus der Nähe nicht sicher.
LABEL_QR_MODULE_PX_MIN = 6
LABEL_QR_MODULE_PX_MAX = 24
# Module des QR-Codes ohne Ruhezone: Packung Version 1, Zone Version 3 (docs/etiketten.md, 2).
LABEL_QR_MODULES = {"package": 21, "zone": 29}
# Seit 0.8.0: Ruhezone in Modulen je Seite, wenn module_px gilt (wie bei der kleinsten Stufe; das Papier um
# die druckbare Fläche ist weiß). Das QR-Feld ist dann (Module + 2 × Ruhezone) × module_px Punkte groß.
LABEL_QR_QUIET_MODULES = 3
# Seit 0.8.0, für die Regler der App: was die Stufen (LabelSize) heute bedeuten. Schrift in mm je Art und Feld,
# QR-Code in Punkten je Modul bei 300 dpi. Der Generator rechnet mit denselben Werten (test_label_golden.py).
LABEL_FONT_MM_STAGES: dict[str, dict[str, dict[str, float]]] = {
    "package": {
        "title": {"s": 3.4, "m": 4.2, "l": 5.2},
        "subtitle": {"s": 2.4, "m": 2.8, "l": 3.4},
        "quantity": {"s": 2.4, "m": 2.8, "l": 3.4},
        "brand": {"s": 2.4, "m": 2.8, "l": 3.4},
        "best_before": {"s": 3.2, "m": 4.2, "l": 5.2},
        "stored": {"s": 2.4, "m": 2.8, "l": 3.4},
        "id": {"s": 4.8, "m": 6.0, "l": 7.2},
        "zone": {"s": 2.4, "m": 2.8, "l": 3.4},
        "text": {"s": 2.4, "m": 2.8, "l": 3.4},
    },
    "zone": {
        "title": {"s": 4.2, "m": 5.6, "l": 7.0},
        "subtitle": {"s": 2.6, "m": 3.2, "l": 4.0},
        "text": {"s": 2.6, "m": 3.2, "l": 4.0},
    },
}
LABEL_QR_STAGE_MODULE_PX: dict[str, dict[str, int]] = {
    "package": {"s": 6, "m": 9, "l": 11},
    "zone": {"s": 6, "m": 7, "l": 8},
}
# Seit 0.8.0: das Feld des QR-Codes einer Stufe in mm, samt Ruhezone, wie der Generator es ohne module_px
# druckt. Es ist größer als das Feld mit module_px gleich LABEL_QR_STAGE_MODULE_PX, denn die Stufen haben
# mehr Ruhezone. Die App sieht daran, ob die Stufe in eine Lage passt.
LABEL_QR_STAGE_MM: dict[str, dict[str, float]] = {
    "package": {"s": 14.0, "m": 24.0, "l": 28.0},
    "zone": {"s": 18.5, "m": 23.0, "l": 27.0},
}
# Vorschau: Die App wartet so lange nach der letzten Änderung, bevor sie fragt; mehr Vorschauen
# zugleich lehnt der Server mit 429 (rate_limited) ab.
LABEL_PREVIEW_DEBOUNCE_MS = 300
LABEL_PREVIEWS_AT_ONCE = 2


class LabelKind(StrEnum):
    """Etikettenart: je eine Gestaltung und eine Vorlage (LabelTemplate.key)."""

    PACKAGE = "package"
    ZONE = "zone"


class PaperKind(StrEnum):
    ENDLESS = "endless"  # Endlosrolle, Länge aus der Gestaltung
    DIE_CUT = "die_cut"  # gestanzte Etiketten fester Größe


class LabelPaper(Model):
    """Ein Papier des Katalogs (``print/stowly_print/media.py``)."""

    id: str = Field(description="Kennung wie bei Brother: '62' (endlos), '62x29' (gestanzt).")
    kind: PaperKind
    name: str = Field(description="Anzeigename, etwa '62 mm endlos' oder '62 × 29 mm gestanzt'.")
    width_mm: float = Field(description="Breite der Rolle, quer zur Laufrichtung.")
    length_mm: float | None = Field(description="Länge eines gestanzten Etiketts; null bei Endlosrollen.")
    printable_width_px: int = Field(description="Druckbare Punkte quer zur Laufrichtung bei 300 dpi.")
    printable_length_px: int | None = Field(
        description="Druckbare Punkte in Laufrichtung bei 300 dpi, nur gestanzt; null bei Endlosrollen."
    )


class LabelSize(StrEnum):
    """Größe eines Felds oder des QR-Codes: feste Millimeter, auf jedem Papier dieselben."""

    SMALL = "s"
    MEDIUM = "m"
    LARGE = "l"


class LabelQrSide(StrEnum):
    """Wo der QR-Code steht: links oder rechts neben den Feldern, seit 0.8.0 auch in ihrer Spalte."""

    LEFT = "left"
    RIGHT = "right"
    STACKED = "stacked"  # seit 0.8.0: über, unter oder zwischen den Feldern (LabelQr.split)


class LabelDateStyle(StrEnum):
    """Wie MHD und Einlagerdatum gedruckt werden."""

    LONG = "long"  # 25.03.2027 (Daten best_before, stored)
    SHORT = "short"  # 25.03.27 (Daten best_before_short, stored_short)


class LabelFieldName(StrEnum):
    """Was eine Zeile zeigt. Packungs-Etiketten können alle, Zonen-Etiketten nur ZONE_LABEL_FIELDS."""

    TITLE = "title"  # Produktname bzw. Name der Zone
    SUBTITLE = "subtitle"  # Packung: Größe · Marke; Zone: „Lagerzone"
    QUANTITY = "quantity"  # Packungsgröße allein
    BRAND = "brand"  # Marke allein
    BEST_BEFORE = "best_before"  # „MHD 25.03.2027"
    STORED = "stored"  # Tag des Einlagerns
    ID = "id"  # Packungs-ID
    ZONE = "zone"  # Name der Zone
    TEXT = "text"  # eigener Text aus der Gestaltung (LabelLayout.text)


ZONE_LABEL_FIELDS = (LabelFieldName.TITLE, LabelFieldName.SUBTITLE, LabelFieldName.TEXT)


class LabelQr(Model):
    side: LabelQrSide
    size: LabelSize = Field(
        description="Die kleinste Stufe scannt noch sicher (mindestens 6 Pixel je Modul)."
    )
    module_px: int | None = Field(
        default=None,
        ge=LABEL_QR_MODULE_PX_MIN,
        le=LABEL_QR_MODULE_PX_MAX,
        description=(
            "Seit 0.8.0: Punkte je Modul bei 300 dpi; gilt statt size. Die Kante ohne Ruhezone ist "
            "Module × module_px (LABEL_QR_MODULES), dazu je Seite LABEL_QR_QUIET_MODULES Module Ruhezone. "
            "Passt das nicht aufs Etikett, lehnt der Server die Gestaltung ab (loc qr.module_px). null = "
            "size gilt; LABEL_QR_STAGE_MODULE_PX nennt die Punkte der Stufen, LABEL_QR_STAGE_MM ihr Feld."
        ),
    )
    split: int | None = Field(
        default=None,
        ge=0,
        le=len(LabelFieldName),
        description=(
            "Seit 0.8.0, nur bei side = stacked: so viele der Felder (fields, von oben) stehen über "
            "dem QR-Code, die übrigen darunter. null = 0; mehr, als Felder da sind, zählt wie alle. Bei "
            "left und right verwirft der Server den Wert (null): Dieselbe Gestaltung ergibt so dieselbe "
            "Vorlage."
        ),
    )

    @model_validator(mode="after")
    def _split_only_when_stacked(self) -> "LabelQr":
        # Sonst gälte eine Gestaltung mit überflüssigem split nicht mehr als Vorgabe (labels.template_for
        # vergleicht die Modelle), und alle Geräte bekämen neue Vorlagen (server/tests/test_label_golden.py).
        if self.side != LabelQrSide.STACKED and self.split is not None:
            self.split = None
        return self


class LabelField(Model):
    field: LabelFieldName
    size: LabelSize
    lines: int | None = Field(
        default=None,
        ge=1,
        le=LABEL_TITLE_LINES_MAX,
        description="Nur beim Namen (title): höchstens so viele Zeilen; sonst null.",
    )
    size_mm: float | None = Field(
        default=None,
        ge=LABEL_FONT_MM_MIN,
        le=LABEL_FONT_MM_MAX,
        description=(
            "Seit 0.8.0: Schriftgröße in mm; gilt statt size. Wird es eng, verkleinert der Server die "
            "Schrift wie bei den Stufen, bis zu einer Untergrenze, die er selbst ableitet. null = size "
            "gilt; LABEL_FONT_MM_STAGES nennt die mm der Stufen."
        ),
    )


class LabelLayout(Model):
    """Die Gestaltung einer Etikettenart. Die Anordnung übernimmt der Server: QR-Code als Quadrat an der
    gewählten Seite, die Felder untereinander daneben; bei ``qr.side`` = stacked (seit 0.8.0) steht der
    QR-Code in der Spalte der Felder."""

    length_mm: int | None = Field(
        ge=LABEL_LENGTH_MIN_MM,
        le=LABEL_LENGTH_MAX_MM,
        description="Länge des Etiketts auf einer Endlosrolle; null bei gestanzten Etiketten.",
    )
    qr: LabelQr
    fields: list[LabelField] = Field(
        max_length=len(LabelFieldName),
        description=(
            "Die gedruckten Felder von oben nach unten, jedes höchstens einmal; was fehlt, ist aus. "
            "Stehen id und stored direkt nacheinander, teilen sie sich eine Zeile; bei qr.side = stacked "
            "nur auf derselben Seite des QR-Codes und nur, wenn das Datum in seiner kleinsten Schrift neben "
            "die ID passt, sonst stehen sie untereinander."
        ),
    )
    date: LabelDateStyle
    text: str = Field(
        max_length=LIMITS["label_text"], description="Eigener Text für das Feld text; darf leer sein."
    )
    divider: bool = Field(
        description=(
            "Trennlinie über der untersten Zeile. Bei qr.side = stacked über der untersten Zeile der Felder "
            "unter dem QR-Code (ohne solche: der Felder darüber), nur wenn dort mindestens zwei Zeilen "
            "stehen; nie direkt am QR-Code."
        )
    )
    turned: bool = Field(
        default=False,
        description=(
            "Seit 0.8.0: um 90° gedreht gegenüber der Lage, die das Papier vorgibt (ohne turned läuft "
            "die Schrift längs der längeren Seite). Meist ergibt das ein Hochformat, etwa 25,9 × 50 mm auf "
            "der 29-mm-Rolle bei 50 mm Länge. Die Vorlage hat dann immer Format 3 (docs/etiketten.md, "
            "3.4); drucken kann sie nur ein Druckdienst, der 3 in template_schemas meldet."
        ),
    )


class LabelDesign(Model):
    """Papier und beide Gestaltungen (``PUT /api/labels/design``).

    Die Angaben seit 0.8.0 (``turned``, ``qr.module_px``, ``qr.split``, ``fields[].size_mm``) sendet die App
    nur, wenn sie von ihrer Vorgabe abweichen: Ein Server vor 0.8.0 lehnt unbekannte Felder ab (422), auch
    mit dem Vorgabewert, und nach dem Rückweg des Updaters hält ein offener Tab womöglich noch die neue App.
    Der Server antwortet mit allen Feldern."""

    paper: str = Field(
        max_length=20, description="Kennung des Papiers im Katalog (LabelPaper.id), für alle Drucker."
    )
    package: LabelLayout
    zone: LabelLayout


class LabelTemplateHashes(Model):
    """``hash`` der Vorlagen, die gerade gelten (wie LabelTemplate.hash im Sync)."""

    package: str
    zone: str


class LabelDesignState(Model):
    """Antwort von ``GET``, ``PUT`` und ``DELETE /api/labels/design``."""

    design: LabelDesign = Field(
        description="Die gültige Gestaltung; ohne eigene die Werte, die den mitgelieferten Vorlagen entsprechen."
    )
    is_default: bool = Field(
        description="true = keine eigene Gestaltung: Es gelten die mitgelieferten Vorlagen."
    )
    updated_at: Timestamp | None = Field(
        description="Wann die eigene Gestaltung gespeichert wurde; null = Vorgabe."
    )
    templates: LabelTemplateHashes = Field(
        description="Daran sieht die App, ob die Vorlagen nach dem Speichern schon über den Sync da sind."
    )
    papers: list[LabelPaper] = Field(description="Der Papier-Katalog, in der Reihenfolge für die App.")


class LabelPreviewInput(Model):
    """``POST /api/labels/preview``: ein Etikett rendern, ohne etwas zu speichern. Für ``layout`` gilt wie bei
    LabelDesign: Die Angaben seit 0.8.0 sendet die App nur, wenn sie von ihrer Vorgabe abweichen."""

    kind: LabelKind
    paper: str = Field(max_length=20, description="Kennung des Papiers im Katalog.")
    layout: LabelLayout
    data: dict[str, Annotated[str, Field(max_length=print_model.MAX_DATA_VALUE_LENGTH)]] | None = Field(
        default=None,
        max_length=print_model.MAX_DATA_FIELDS,
        description=(
            "Inhalt wie beim Drucken (PackageLabelData bzw. ZoneLabelData); null = ein Beispiel mit "
            "langem Namen und allen Feldern."
        ),
    )


class LabelPreview(Model):
    """Antwort von ``POST /api/labels/preview``."""

    png: str = Field(description="1-Bit-PNG als Base64, so wie man das Etikett liest (ungedreht).")
    width_px: int
    height_px: int
    notes: list[str] = Field(
        description="Was nur verkleinert oder gekürzt passt, als Sätze, etwa 'Name auf 3,0 mm verkleinert und gekürzt.'; leer = alles passt."
    )


# --- Was koche ich? (seit 0.6.0; docs/plan-0.6.md, docs/sync-protokoll.md 11.13) ---------
#
# Such-Links zu Cookidoo und Chefkoch baut die App allein. Hier steht nur der zweite Weg: Vorschläge
# von Claude über die Anthropic-API, mit dem API-Schlüssel des Haushalts aus der App. Der Schlüssel liegt
# wie der Token von Home Assistant in /data/secrets, nie in der Datenbank, einer Sicherung oder einer
# Antwort. Eine Anfrage läuft als Auftrag: POST startet ihn (202), GET holt den Stand. Fehler von Anthropic
# stehen im fertigen Auftrag (CookProblem), nicht als HTTP-Fehler.

# Höchstens so viele Anfragen am Tag (Tag in STOWLY_TIMEZONE), für den ganzen Haushalt; dauerhaft gezählt.
AI_DAILY_MAX = 20
# Ein Gerät startet höchstens alle so viele Sekunden einen Auftrag (gemessen ab dem letzten Start).
AI_DEVICE_GAP_S = 30
# Frist eines Auftrags am Server; die App wartet so lange und etwas länger.
COOK_DEADLINE_S = 90
# So lange bleibt ein fertiger Auftrag abrufbar (nach einem Neustart des Servers ist er weg).
COOK_JOB_TTL_S = 900
# Höchstens so viele Produkte gehen an Claude; die gewählten Zutaten immer.
COOK_STOCK_MAX = 300
# So viele Vorschläge erbittet der Server, höchstens so viele gibt er weiter.
COOK_IDEAS_MAX = 3
# Obergrenze der Ausgabe je Anfrage (bestimmt die höchsten Kosten mit).
COOK_MAX_TOKENS = 8000
# Denkaufwand (output_config.effort): low reicht für Rezeptideen und hält Zeit und Kosten klein.
COOK_EFFORT = "low"
# Grenzen der Felder eines Vorschlags; länger Geliefertes kürzt der Server.
COOK_TITLE_MAX = 80
COOK_SUMMARY_MAX = 300
COOK_USES_MAX = 10
COOK_MISSING_MAX = 12
COOK_MISSING_ENTRY_MAX = 60
COOK_STEPS_MAX = 10
COOK_STEP_MAX = 300
COOK_SEARCH_MAX = 60
COOK_MINUTES_MAX = 600
COOK_MESSAGE_MAX = 300

AiKey = Annotated[str, Field(min_length=1, max_length=LIMITS["ai_key"])]
CookJobId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class AiModel(StrEnum):
    """Die wählbaren Modelle von Anthropic (docs/integrationen.md, Abschnitt 13)."""

    OPUS = "claude-opus-5-5"  # Vorgabe: die besten Vorschläge
    SONNET = "claude-sonnet-5-5"  # schneller, etwa halb so teuer
    HAIKU = "claude-haiku-5-5"  # am günstigsten; ohne Ersatzmodell bei einer Ablehnung


AI_MODEL_DEFAULT = AiModel.OPUS


class AiConfig(Model):
    """``GET /api/server-config/ai``. Nie der Schlüssel, auch kein Teil davon."""

    source: ConfigSource = Field(
        description="Woher der Schlüssel kommt. app: in der App eingetragen; default: keiner."
    )
    key_set: bool
    key_set_at: Timestamp | None = Field(description="Wann der Schlüssel in der App eingetragen wurde.")
    model: AiModel
    model_source: ConfigSource = Field(description="app: in der App gewählt; default: AI_MODEL_DEFAULT.")
    configured: bool = Field(
        description=(
            "Es gibt einen wirksamen Schlüssel, und KI-Vorschläge sind möglich. Seit 0.8.0 false, wenn sie in "
            "den Einstellungen aus sind (ai_enabled oder cook_enabled); key_set und key_set_at bleiben dann."
        )
    )
    problem: str | None = Field(
        description=(
            "Deutscher Satz, etwa wenn der Schlüssel nach dem Zurückspielen fehlt oder (seit 0.8.0) die "
            "Vorschläge in den Einstellungen aus sind; null = keins."
        )
    )
    used_today: Count = Field(description="Anfragen heute (Tag in STOWLY_TIMEZONE), für den ganzen Haushalt.")
    daily_limit: int = Field(description="Höchstens so viele Anfragen am Tag (AI_DAILY_MAX).")


class AiConfigChanges(Model):
    """``PATCH /api/server-config/ai``. Nur vorhandene Felder zählen. Ein ungültiger Schlüssel gibt 422 an
    ``["body","key"]``, ohne seinen Wert."""

    key: AiKey | None = Field(default=None, description="API-Schlüssel (sk-ant-…); null = entfernen.")
    model: AiModel = Field(default=None, description="Das Modell für die Vorschläge.")


class AiCheckInput(Model):
    """``POST /api/server-config/ai/check``. Ohne Felder: den wirksamen Schlüssel und das wirksame Modell
    prüfen. Kostet keine Tokens (es fragt nur das Modell ab)."""

    key: AiKey = Field(default=None)
    model: AiModel = Field(default=None)


class AiCheckState(StrEnum):
    OK = "ok"
    KEY_REJECTED = "key_rejected"  # Anthropic lehnt den Schlüssel ab (401)
    FORBIDDEN = "forbidden"  # der Schlüssel darf das nicht (403)
    MODEL_UNAVAILABLE = "model_unavailable"  # das Modell gibt es für diesen Schlüssel nicht (404)
    BUSY = "busy"  # Anthropic bremst oder ist überlastet (429, 529)
    UNREACHABLE = "unreachable"  # nicht erreichbar: Netz, Zeitüberschreitung
    ERROR = "error"  # anderer Fehler


class AiCheck(Model):
    """Ergebnis der Prüfung. Nie eine rohe Antwort von Anthropic, nie der Schlüssel."""

    state: AiCheckState
    message: str = Field(max_length=COOK_MESSAGE_MAX, description="Deutscher Klartext.")
    model: AiModel = Field(description="Das geprüfte Modell.")


class CookIdeasInput(Model):
    """``POST /api/cook/ideas``: einen Auftrag starten."""

    wish: str = Field(
        default="",
        max_length=LIMITS["cook_wish"],
        description="Wunsch in eigenen Worten, etwa „vegetarisch, schnell, für 2“; leer = keiner.",
    )
    focus: list[Uuid] = Field(
        default_factory=list,
        max_length=LIMITS["cook_focus"],
        description=(
            "Produkte, auf die die Vorschläge setzen sollen (die gewählten Zutaten); nur solche im Bestand zählen."
        ),
    )


class CookUse(Model):
    """Ein Produkt aus dem Vorrat, das ein Vorschlag verwendet."""

    product_id: Uuid
    name: str = Field(
        max_length=LIMITS["product_name"], description="Der Name in Stowly, nicht aus der Antwort."
    )


class CookIdea(Model):
    """Ein Vorschlag. Alle Texte kommen von Claude, gesäubert und gekürzt; die App zeigt sie als Text."""

    title: str = Field(max_length=COOK_TITLE_MAX)
    summary: str = Field(max_length=COOK_SUMMARY_MAX, description="Ein, zwei Sätze.")
    minutes: int | None = Field(ge=1, le=COOK_MINUTES_MAX, description="Gesamtzeit; null = unbekannt.")
    uses: list[CookUse] = Field(max_length=COOK_USES_MAX, description="Was aus dem Vorrat hineinkommt.")
    missing: list[Annotated[str, Field(max_length=COOK_MISSING_ENTRY_MAX)]] = Field(
        max_length=COOK_MISSING_MAX,
        description="Was fehlt (Salz, Pfeffer, Wasser und Speiseöl gelten als vorhanden).",
    )
    steps: list[Annotated[str, Field(max_length=COOK_STEP_MAX)]] = Field(
        max_length=COOK_STEPS_MAX, description="Kurze Schritte der Zubereitung, ohne Nummern."
    )
    search: str = Field(
        max_length=COOK_SEARCH_MAX, description="Suchbegriff für Cookidoo und Chefkoch (1 bis 3 Wörter)."
    )


class CookIdeas(Model):
    """Das Ergebnis eines Auftrags."""

    ideas: list[CookIdea] = Field(min_length=1, max_length=COOK_IDEAS_MAX)
    model: str = Field(
        max_length=100, description="Das Modell, das geantwortet hat (bei einem Ersatz dieses)."
    )
    fallback: bool = Field(description="Ein Ersatzmodell hat geantwortet, weil das gewählte ablehnte.")
    stock_count: Count = Field(description="So viele Produkte gingen an Claude.")
    truncated: bool = Field(description="Der Bestand war größer als COOK_STOCK_MAX; der Rest ging nicht mit.")


class CookFailure(StrEnum):
    REFUSED = "refused"  # Claude lehnt die Anfrage ab (stop_reason refusal)
    KEY_REJECTED = "key_rejected"  # 401
    FORBIDDEN = "forbidden"  # 403
    BILLING = "billing"  # kein Guthaben oder Abrechnung nicht eingerichtet
    MODEL_UNAVAILABLE = "model_unavailable"  # 404
    BUSY = "busy"  # 429 von Anthropic
    UNAVAILABLE = "unavailable"  # 5xx, überlastet
    UNREACHABLE = "unreachable"  # Netz
    TIMEOUT = "timeout"  # Frist abgelaufen
    INCOMPLETE = "incomplete"  # abgeschnitten oder ohne brauchbaren Vorschlag
    ERROR = "error"  # anderer Fehler


class CookProblem(Model):
    """Warum ein Auftrag gescheitert ist; nie eine rohe Antwort von Anthropic."""

    reason: CookFailure
    message: str = Field(max_length=COOK_MESSAGE_MAX, description="Deutscher Klartext.")
    retry_after_s: int | None = Field(ge=0, description="Frühestens dann noch einmal; null = keine Angabe.")
    category: str | None = Field(
        max_length=40, description="Bei refused: die Kategorie von Anthropic, soweit genannt."
    )


class CookJobState(StrEnum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class CookJob(Model):
    """Ein Auftrag (``POST /api/cook/ideas`` → 202, ``GET /api/cook/ideas/{job_id}``); gebunden an das
    Gerät, das ihn startete."""

    id: CookJobId
    state: CookJobState
    started_at: Timestamp
    finished_at: Timestamp | None
    result: CookIdeas | None = Field(description="Bei done.")
    problem: CookProblem | None = Field(description="Bei failed.")
    used_today: Count
    daily_limit: int


# --- Lese-Schnittstelle für andere Programme (seit 0.8.0; docs/plan-0.8.md, Teil 6) ------------------
#
# Was läuft ab und wo liegt es, für Homepage (gethomepage.dev), Home Assistant, Kalender, Skripte und
# Node-RED. Ein Lese-Zugang ist kein Gerät: Er darf nur lesen, nur unter /api/read/v1/, und je Art nur dort;
# ein Geräte- oder der Sensor-Token gilt dort nicht. Angelegt und gelöscht wird er von einem angemeldeten
# Gerät (/api/read-tokens). Der Server speichert nur die SHA-256 seines Schlüssels. Die Version steht im
# Pfad: Felder kommen nur hinzu.

# Abrufe je Minute und Zugang, für beide Arten; darüber 429 rate_limited mit Retry-After (Sekunden). Es zählen
# nur Abrufe mit gültigem Zugang: 401 und 404 zählen nicht und sperren nichts, auch nicht die Anmeldung.
# Die Zahlen stehen in LIMITS, damit Tests und App sie aus api.gen.ts lesen statt sie abzuschreiben.
READ_RATE_PER_MIN = LIMITS["read_rate_per_min"]
# Höchstens so viele Einträge nennt GET /api/read/v1/expiring (sonst truncated), so viele Termine der Kalender.
READ_EXPIRING_MAX = LIMITS["read_expiring_max"]
READ_CALENDAR_MAX = LIMITS["read_calendar_max"]

ReadTokenName = Annotated[str, Field(min_length=1, max_length=LIMITS["read_token_name"])]


class ReadTokenKind(StrEnum):
    """Wofür ein Lese-Zugang gilt, und nur dafür."""

    API = "api"  # GET /api/read/v1/expiring, der Schlüssel als Authorization: Bearer
    CALENDAR = "calendar"  # das Kalender-Abo, der Schlüssel in der Adresse (…/calendar/<schlüssel>.ics)


class ReadToken(Model):
    """Ein Lese-Zugang, ohne seinen Schlüssel."""

    id: Uuid
    name: ReadTokenName
    kind: ReadTokenKind
    created_at: Timestamp
    created_by: str | None = Field(description="Name des Geräts, das ihn angelegt hat; null = unbekannt.")
    created_by_id: Uuid | None = Field(
        description=(
            "Kennung des Geräts, das ihn angelegt hat; null = unbekannt. Ein Zugang gilt weiter, wenn man "
            "dieses Gerät sperrt."
        )
    )
    last_used_at: Timestamp | None = Field(
        description="Letzter Abruf mit diesem Schlüssel; null = noch keiner."
    )


class ReadTokenList(Model):
    """Antwort von ``GET /api/read-tokens``: die gültigen Zugänge, neueste zuerst."""

    tokens: list[ReadToken]
    limit: int = Field(description="Höchstens so viele Zugänge hat ein Haushalt (LIMITS.read_tokens).")


class ReadTokenCreate(Model):
    """``POST /api/read-tokens``. Gibt es schon LIMITS.read_tokens Zugänge: 409 conflict."""

    name: ReadTokenName
    kind: ReadTokenKind


class ReadTokenCreated(Model):
    """Antwort von ``POST /api/read-tokens`` (201). Den Schlüssel gibt es nur in dieser Antwort."""

    token: ReadToken
    secret: str = Field(description="Der Schlüssel (32 Zufallsbytes, URL-sicher); danach nie wieder.")
    path: str = Field(
        description=(
            "Wo er gilt, ohne Ursprung: /api/read/v1/expiring (api) bzw. die Adresse des Kalenders samt "
            "Schlüssel (calendar)."
        )
    )


class ReadExpiredFilter(StrEnum):
    """Parameter ``expired`` von ``GET /api/read/v1/expiring``."""

    INCLUDE = "include"  # Abgelaufenes und bald Ablaufendes (Vorgabe)
    EXCLUDE = "exclude"  # nur noch nicht Abgelaufenes
    ONLY = "only"  # nur Abgelaufenes


class ReadExpiringItem(Model):
    """Ein Produkt mit einem MHD in einer Zone: seine Packungen dort mit diesem MHD."""

    name: str = Field(description="Fertig zum Anzeigen, etwa 'Joghurt' oder '2× Joghurt'.")
    label: str = Field(
        description=(
            "Fertig zum Anzeigen, etwa 'Keller · in 3 Tagen', 'Keller · heute' oder "
            "'Keller · seit 2 Tagen abgelaufen'."
        )
    )
    product_id: Uuid
    product: str = Field(description="Anzeigename des Produkts (bei Platzhaltern der Barcode).")
    brand: str = Field(description="Marke; leer = keine.")
    quantity: str = Field(description="Packungsgröße wie '500 g'; leer = keine.")
    count: int = Field(ge=1, description="Packungen.")
    best_before: DateStr
    days: int = Field(description="Tage bis zum MHD: 0 = heute, negativ = abgelaufen.")
    state: Literal["ok", "soon", "expired"] = Field(
        description="Warnstufe wie in der App; ok nur, wenn days weiter reicht als die Vorlaufzeit des Produkts."
    )
    zone_id: Uuid
    zone: str = Field(description="Name der Zone.")
    packages: list[PackageId] = Field(description="Die Packungs-IDs, älteste zuerst (FIFO).")


class ReadExpiring(Model):
    """Antwort von ``GET /api/read/v1/expiring``."""

    today: DateStr = Field(description="Heute in der Zeitzone des Servers.")
    timezone: str = Field(description="Die Zeitzone des Servers (STOWLY_TIMEZONE).")
    expired: int = Field(
        ge=0, description="Packungen im Ergebnis mit state expired, auch jenseits der Kürzung."
    )
    soon: int = Field(
        ge=0,
        description=(
            "Packungen im Ergebnis mit state soon, ebenso: dieselbe Warnstufe wie auf der Seite Warnungen "
            "und in HaSummary."
        ),
    )
    ok: int = Field(
        ge=0,
        description=(
            "Packungen im Ergebnis mit state ok, ebenso; nur mit days über die Vorlaufzeit des Produkts hinaus, "
            "sonst 0."
        ),
    )
    recalled: int = Field(
        default=0,
        ge=0,
        description=(
            "Seit 0.9.0: Packungen im ganzen Bestand mit Hinweis auf einen Rückruf, unabhängig von den Filtern; "
            "wie HaSummary.recalled."
        ),
    )
    count: int = Field(ge=0, description="Einträge im Ergebnis, auch jenseits der Kürzung.")
    truncated: bool = Field(description="true: nach READ_EXPIRING_MAX Einträgen gekürzt.")
    updated_at: Timestamp = Field(description="Serverzeit der Antwort.")
    items: list[ReadExpiringItem] = Field(
        description="Nach MHD, dann nach Name, dann in der Reihenfolge der Zonen."
    )
