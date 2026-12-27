/**
 * Die Schnittstelle des Offline-Kerns (Vertrag zwischen Oberfläche und Kern).
 *
 * Die Oberfläche liest und ändert **alle** Daten ausschließlich über `Core`. Sie spricht
 * nie selbst mit dem Server, mit IndexedDB oder mit einem Druckdienst.
 *
 * Es gibt zwei Implementierungen:
 *   src/core  der echte Kern: lokale Datenbank, Outbox, Sync (Worker 3)
 *   src/mock  die Attrappe: Beispieldaten im Arbeitsspeicher, ohne Server
 *
 * Grundregeln für beide:
 *
 * 1. Lesen ist reaktiv (`Live<T>`), Schreiben ist ein Auftrag (`Promise`).
 * 2. Ein Schreibaufruf ist erfüllt, sobald die Änderung **lokal** gespeichert ist und in
 *    der Outbox steht. Er wartet nie auf den Server und gelingt auch offline. Die
 *    passenden `Live`-Werte haben sich bis dahin geändert.
 * 3. Was der Server später ablehnt, taucht in `sync.problems` auf; der lokale Zustand
 *    folgt dann wieder dem Server.
 * 4. Ausnahmen davon brauchen den Server und sind am Kommentar „braucht den Server"
 *    zu erkennen: Sie scheitern offline mit CoreError "offline".
 * 5. Fehler sind immer `CoreError` (src/contract/errors.ts).
 * 6. Eingaben werden nach den Grenzen des Servers geprüft, bevor ein Befehl entsteht; was
 *    sie verletzt, scheitert sofort mit "invalid" statt später als Sync-Problem: Produktname
 *    120 Zeichen, Marke 80, Packungsgröße 40, Zonenname 60, Geräte- und Druckername 60,
 *    höchstens 20 Barcodes je Produkt, Vorlaufzeit 0 bis 3650 Tage, Aufbewahrung 1 bis 3650
 *    Tage, Mindestbestand 1 bis 999 Packungen, Text eines Eintrags der Einkaufsliste 120
 *    Zeichen, seine Menge 1 bis 999, Uhrzeit der Tagesnachricht "HH:MM". Texte werden an den
 *    Rändern gekürzt (trim). Die Zahlen stehen in `LIMITS` (api.gen.ts), die Prüfungen samt
 *    ihren Sätzen in src/contract/input.ts; Kern und Attrappe benutzen beide dieselben. Bei
 *    "invalid" ist `message` ein Satz für die Anzeige.
 * 7. Ein Aufruf ohne Wirkung gelingt und erzeugt keinen Befehl: derselbe Grund auf eine schon
 *    entnommene Packung, Wiederherstellen einer Packung im Bestand, `update` ohne Felder,
 *    Umsortieren ohne Änderung, ein Barcode, den das Produkt nicht hat, `merge(a, a)`, Abhaken
 *    eines erledigten Eintrags, Öffnen eines offenen, Löschen eines gelöschten.
 * 8. Was der Server selbst schreibt (automatische Einträge der Einkaufsliste, Erledigtes aus
 *    Bring!), nimmt der Kern nicht vorweg: Es kommt mit dem nächsten Abgleich, online Sekunden
 *    nach dem auslösenden Befehl, oft schon in der Antwort auf ihn (docs/sync-protokoll.md, 7.6).
 *
 * Schreibweise: Alles, was Daten trägt, hat Feldnamen in snake_case wie im Sync, auch
 * Eingaben und Optionen (`zone_id`, `apply_displaced`). Methoden und die Zugänge der
 * Schnittstelle sind camelCase (`core.data.removedPackages`, `core.stock.store`).
 */
import type {
  AiCheck,
  AiCheckInput,
  AiConfig,
  AiConfigChanges,
  BackupFile,
  Command,
  CookIdeasInput,
  CookJob,
  Device,
  DirectPrinterConfig,
  HaCheck,
  HaCheckInput,
  HaConfig,
  HaConfigChanges,
  HouseholdSettings,
  IntegrationStatus,
  LabelDesign,
  LabelDesignState,
  LabelPreview,
  LabelPreviewInput,
  LookupResult,
  LookupResultState,
  Package,
  PackageChanges,
  PiPairing,
  PiPairingInput,
  Printer,
  PrinterChanges,
  PrinterStatus,
  PrintJob,
  Product,
  ProductChanges,
  PushTestResult,
  ReadTokenCreate,
  ReadTokenCreated,
  ReadTokenList,
  RecallState,
  RejectCode,
  RemovalReason,
  RestoreApplyInput,
  RestorePreview,
  RestoreStatus,
  RestoreUpload,
  ServerConfig,
  ServerConfigChanges,
  ServerPrinterConfig,
  ServiceHealth,
  ServiceNetwork,
  ServiceNetworkRequest,
  ServiceNetworkSetup,
  SettingsChanges,
  SetupChanges,
  SetupStatus,
  ShoppingItem,
  ShoppingItemChanges,
  Stats,
  UpdateStatus,
  Zone,
  ZoneChanges,
} from "./api.gen";
import { COOK_DEADLINE_S, PRINTER_ERROR_CODES } from "./api.gen";
import type { CoreErrorCode } from "./errors";

// --------------------------------------------------------------------------------------
// Reaktive Werte
// --------------------------------------------------------------------------------------

/**
 * Ein Wert, der sich ändern kann. In React über `useLive` (src/contract/react.tsx) lesen.
 *
 * Für Implementierungen:
 * - `get()` liefert `undefined`, solange noch nichts geladen ist, danach immer einen Wert.
 * - `get()` liefert dieselbe Referenz, bis sich der Wert ändert (sonst rendert React endlos).
 * - Listener werden nach jeder Änderung von `get()` gerufen, auch nach dem ersten Laden.
 */
export interface Live<T> {
  get(): T | undefined;
  /** Meldet einen Listener an und liefert die Funktion zum Abmelden. */
  subscribe(listener: () => void): () => void;
}

// --------------------------------------------------------------------------------------
// Sitzung
// --------------------------------------------------------------------------------------

export interface SessionDevice {
  id: string;
  /** Name, den der Anwender diesem Gerät bei der Anmeldung gegeben hat. */
  name: string;
}

export type SessionState =
  /** Der Kern liest noch seinen gespeicherten Zustand. Nur einen Ladebildschirm zeigen. */
  | { status: "loading" }
  /**
   * Nicht angemeldet.
   * - "never": dieses Gerät war noch nie angemeldet
   * - "logout": der Anwender hat sich abgemeldet, die lokale Kopie ist gelöscht
   * - "revoked": der Server hat das Token gesperrt. Lokale Daten und ungesendete Änderungen
   *   liegen noch vor und werden nach erneuter Anmeldung gesendet.
   *
   * `last_device_name` ist der Name, unter dem dieses Gerät zuletzt angemeldet war, oder null
   * (bei "never" immer null). Die Anmeldung schlägt ihn vor: Nach einer Sperre soll das Gerät
   * nicht unter einem zweiten Namen in der Geräteliste stehen. Er überlebt auch das Abmelden.
   */
  | { status: "signed_out"; reason: "never" | "logout" | "revoked"; last_device_name: string | null }
  | { status: "signed_in"; device: SessionDevice };

export interface SessionApi {
  readonly state: Live<SessionState>;

  /**
   * Meldet dieses Gerät mit dem Haushalts-Passwort an und holt den Bestand. Braucht den Server.
   *
   * Erfüllt sich erst, wenn der erste Abgleich gelungen ist. Deshalb gilt, solange
   * `state.status === "signed_in"` ist: Es gibt mindestens eine Zone, und die Einstellungen
   * des Haushalts sind geladen. Scheitert der erste Abgleich, bleibt das Gerät abgemeldet.
   *
   * Ein zweiter Aufruf während einer laufenden Anmeldung (Doppeltipp) wartet auf die erste,
   * statt ein zweites Gerät anzulegen. "invalid" heißt: Der Gerätename ist leer oder länger
   * als 60 Zeichen, oder das Gerät ist schon angemeldet. "rate_limited" trägt die Wartezeit
   * in `details.retry_after_s`. "not_supported": Der Browser lässt keine lokale Datenbank zu.
   * "not_configured": Der Server hat noch kein Haushalts-Passwort; `sync.status.server_configured`
   * ist danach false, und die Oberfläche bietet `createPassword` an.
   * @throws CoreError invalid_password | rate_limited | not_configured | protocol_mismatch | offline | invalid | not_supported
   */
  login(password: string, deviceName: string): Promise<void>;

  /**
   * Setzt das erste Haushalts-Passwort (`POST /api/setup/password`) und meldet dieses Gerät damit
   * an, genau wie `login`: Erfüllt sich erst nach dem ersten Abgleich. Braucht den Server und geht
   * nur, solange er noch kein Passwort hat (`sync.status.server_configured === false`).
   * "invalid": Das Passwort hat weniger als `LIMITS.password_min` oder mehr als `LIMITS.password`
   * Zeichen (`checkNewPassword`, ohne Anfrage), der Gerätename passt nicht, oder das Gerät ist
   * schon angemeldet. "conflict": Inzwischen gibt es ein Passwort; `server_configured` ist danach
   * true, und es geht mit `login` weiter.
   * @throws CoreError conflict | invalid | rate_limited | offline | protocol_mismatch | not_supported
   */
  createPassword(password: string, deviceName: string): Promise<void>;

  /**
   * Ändert das Haushalts-Passwort (`POST /api/auth/password`). Braucht den Server. Alle Geräte
   * bleiben angemeldet, dieses auch dann, wenn das bisherige Passwort nicht stimmt.
   * "invalid": Das neue Passwort passt nicht (`checkNewPassword`, ohne Anfrage).
   * "conflict": Das Passwort wurde inzwischen auf einem anderen Gerät geändert; noch einmal versuchen.
   * @throws CoreError invalid_password | conflict | invalid | rate_limited | offline | unauthorized
   */
  changePassword(current: string, next: string): Promise<void>;

  /**
   * Meldet ab und löscht die lokale Kopie samt ID-Vorrat, dazu die Sync-Probleme und die
   * vorab geladenen Produktbilder. Ein Push-Abo dieses Geräts endet mit (im Browser sofort,
   * beim Server mit dem Sperren des Tokens). Von den Geräte-Einstellungen fällt nur `scan_zone_id` weg.
   * Der Name des Geräts bleibt als Vorschlag für die nächste Anmeldung (`last_device_name`).
   * Gelingt auch offline; das Token wird beim Server gesperrt, sobald er erreichbar ist.
   * @throws CoreError pending_changes, wenn ungesendete Änderungen vorliegen und
   *         `discard_pending` nicht gesetzt ist (`details.pending` = Anzahl)
   */
  logout(options?: { discard_pending?: boolean }): Promise<void>;
}

// --------------------------------------------------------------------------------------
// Sync
// --------------------------------------------------------------------------------------

export interface SyncStatus {
  /**
   * Ist der Server erreichbar? Das prüft der Kern selbst (GET /api/health), weil der Browser
   * im WLAN des Pi „online" meldet. null = noch nicht geprüft. Solange die App sichtbar und das
   * Gerät angemeldet ist, merkt der Kern Ausfall und Rückkehr binnen etwa 15 Sekunden, auch wenn
   * niemand etwas ändert (docs/sync-protokoll.md, 9.5). Ein Ausfall steht dann hier wie nach
   * einem gescheiterten Abgleich (`phase: "error"`, `last_error.code: "offline"`); kommt der
   * Server zurück, gleicht der Kern sofort ab.
   */
  online: boolean | null;
  /** "syncing" während eines laufenden Abgleichs, "error" wenn der letzte Versuch scheiterte. */
  phase: "idle" | "syncing" | "error";
  /**
   * Änderungen, die noch nicht beim Server angekommen sind. Gezählt werden Befehle, nicht
   * Vorgänge: Drei Packungen eines neuen Produkts einzulagern sind vier. Seit 0.9.0 zählt eine
   * wartende Meldung über einen Drucker (`printer.report`) nicht mit: Sie geht von selbst mit dem
   * nächsten Abgleich hinaus, und niemand hat dafür etwas geändert.
   */
  pending: number;
  /** Letzter erfolgreicher Abgleich (Vertrags-Zeitstempel) oder null. */
  last_synced_at: string | null;
  /** Grund des letzten Fehlschlags; null nach einem Erfolg. */
  last_error: { code: CoreErrorCode; message: string; at: string } | null;
  /** Version des Servers laut letzter Antwort oder null. */
  server_version: string | null;
  /**
   * Hat der Server ein Haushalts-Passwort? Aus `GET /api/health` (`configured`); die Prüfung läuft
   * auch abgemeldet, schon beim Start. null = noch nicht gefragt. Eine Anmeldung mit
   * "not_configured" setzt false, eine gelungene Anmeldung und "conflict" bei `createPassword` true.
   */
  server_configured: boolean | null;
  /**
   * Schlägt der Server unbekannte Barcodes bei Open Food Facts nach? So, wie es die letzte
   * Antwort eines Abgleichs gesagt hat; der Kern merkt es sich über Neustarts. null = noch
   * unbekannt (nicht angemeldet, oder seit der Anmeldung kein Abgleich). Nur bei `false`
   * verspricht die Oberfläche kein Nachschlagen; siehe `willLookUp` (barcode.ts).
   */
  lookup_enabled: boolean | null;
  /**
   * Seit 0.9.0: die neuere Version, die der Server auf GitHub gefunden hat, laut der letzten Antwort
   * eines Abgleichs; der Kern merkt sie sich über Neustarts. null = keine, die Suche ist aus, ein
   * Update läuft, oder der Server nennt keine (vor 0.9.0). Ob die Oberfläche darauf hinweist,
   * entscheidet `availableUpdate` (src/features/sync/status.ts): Nach dem Update steht die Version
   * hier noch, bis der nächste Abgleich antwortet.
   */
  update_version: string | null;
}

/** Ein Befehl, den der Server nicht (oder nicht wie gewünscht) ausgeführt hat. */
export interface SyncProblem {
  /** Kennung des Befehls. */
  id: string;
  /** Wann der Anwender die Änderung gemacht hat. */
  at: string;
  /**
   * - "rejected": abgelehnt, die Änderung ist verworfen
   * - "displaced": traf eine inzwischen entnommene Packung; die Bearbeitung liegt in der
   *   Lösch-Historie und lässt sich beim Wiederherstellen übernehmen
   */
  status: "rejected" | "displaced";
  code: RejectCode | null;
  /** Klartext des Servers als Rückfall. */
  message: string | null;
  /** Der betroffene Befehl, um dem Anwender sagen zu können, worum es ging. */
  command: Command;
}

/** So viele Sync-Probleme hebt der Kern höchstens auf. */
export const MAX_SYNC_PROBLEMS = 200;

export interface SyncApi {
  readonly status: Live<SyncStatus>;
  /**
   * Abgelehnte und verdrängte Änderungen, neueste zuerst, bis der Anwender sie wegklickt.
   * Höchstens `MAX_SYNC_PROBLEMS`; kommen mehr dazu, fallen die ältesten weg. Ein Eintrag
   * "displaced" verschwindet von selbst, sobald seine Packung keine verdrängte Bearbeitung
   * mehr trägt (wiederhergestellt, mit oder ohne Übernahme, oder nicht mehr in der
   * Lösch-Historie): Dann gibt es nichts mehr zu übernehmen.
   */
  readonly problems: Live<SyncProblem[]>;

  /**
   * Stößt jetzt einen Abgleich an. Erfüllt sich, wenn der Versuch beendet ist, auch nach
   * einem Fehlschlag (der steht dann in `status.last_error`). Wirft nicht.
   */
  now(): Promise<void>;

  dismissProblem(id: string): Promise<void>;
}

// --------------------------------------------------------------------------------------
// Lesen
// --------------------------------------------------------------------------------------

export interface DataApi {
  /** Alle Produkte, die nicht in einem anderen aufgegangen sind. Unsortiert. */
  readonly products: Live<Product[]>;
  /** Der Bestand: alle nicht entnommenen Packungen. Unsortiert. */
  readonly packages: Live<Package[]>;
  /** Lösch-Historie: entnommene Packungen innerhalb der Aufbewahrungsdauer, neueste zuerst. */
  readonly removedPackages: Live<Package[]>;
  /** Alle nicht gelöschten Zonen, nach `sort`, dann nach Name. Es gibt immer mindestens eine. */
  readonly zones: Live<Zone[]>;
  readonly settings: Live<HouseholdSettings>;
  /** Alle nicht gelöschten Drucker, nach Name. */
  readonly printers: Live<Printer[]>;
  /** Zuletzt gesehener Zustand je Drucker („zuletzt gesehen", kein Herzschlag). */
  readonly printerStatus: Live<PrinterStatus[]>;
  /** Etiketten: alle offenen und die der letzten 30 Tage, neueste zuerst. */
  readonly printJobs: Live<PrintJob[]>;
  /**
   * Die Einkaufsliste: alle nicht gelöschten Einträge, erledigte nur innerhalb der
   * Aufbewahrungsdauer der Lösch-Historie (wie entnommene Packungen). Offene zuerst, die ältesten
   * vorn; dann erledigte, die zuletzt erledigten vorn (`compareShoppingItems`, shopping.ts).
   * Automatische Einträge (`origin: "min_stock"`) legt nur der Server an.
   */
  readonly shoppingItems: Live<ShoppingItem[]>;
  /**
   * Seit 0.9.0: Rückrufe, die zum Bestand passen, wie der Server sie beim letzten Abgleich nannte (docs/integrationen.md,
   * Abschnitt 15); liegt am Gerät und ist auch offline da. Was hier ausgeblendet oder wieder gezeigt wurde
   * (`recalls.dismiss`), gilt in `dismissed_ids` sofort. Entnommene Packungen können noch in `package_ids` stehen,
   * bis der Server wieder geantwortet hat: Wer Hinweise zeigt, verbindet sie mit `packages` (`openRecalls`).
   * null = es gibt nichts zu zeigen und keinen Schalter dafür: vor dem ersten Abgleich, bei einem Server vor 0.9.0 oder mit
   * STOWLY_OFF_ENABLED=0. Ein leerer Stand mit `checked_at: null` heißt dagegen: noch nicht geprüft oder ausgeschaltet.
   */
  readonly recalls: Live<RecallState | null>;

  /** Eine Packung nach ID, auch wenn sie entnommen ist. */
  findPackage(id: string): Promise<Package | undefined>;
  /** Ein Produkt nach ID; folgt dabei einer Zusammenführung zum Zielprodukt. */
  findProduct(id: string): Promise<Product | undefined>;
  /** Das Produkt zu einem Barcode in gespeicherter Form (normalizeBarcode). */
  findProductByBarcode(barcode: string): Promise<Product | undefined>;

  /** Adresse eines Produktbilds für `<img src>`; `image` ist `Product.image`. */
  imageUrl(image: string): string;
}

// --------------------------------------------------------------------------------------
// Bestand ändern
// --------------------------------------------------------------------------------------

/** Welches Produkt eingelagert wird. */
export type ProductRef =
  /** Ein bekanntes Produkt. */
  | { kind: "existing"; product_id: string }
  /**
   * Ein gescannter Barcode (gespeicherte Form). Kennt die lokale Kopie ihn, wird dieses
   * Produkt verwendet. Sonst entsteht sofort ein Platzhalter; Name und Bild ergänzt der
   * Server später aus Open Food Facts, wenn er diesen Barcode nachschlägt (`willLookUp`:
   * nicht bei ladeninternen Codes, nicht bei abgeschaltetem Nachschlagen; das Produkt hat
   * dann von Anfang an `lookup: "none"`). `name`, `brand` und `quantity` setzen die Felder
   * eines neuen Produkts gleich mit, als Eingabe des Anwenders (etwa aus `products.lookup`);
   * bei einem schon bekannten Produkt gelten sie nicht.
   */
  | { kind: "barcode"; barcode: string; name?: string; brand?: string; quantity?: string }
  /** Ein neues Produkt ohne Scan. */
  | {
      kind: "new";
      name: string;
      brand?: string;
      quantity?: string;
      warn_days?: number | null;
      /** Mindestbestand in Packungen, 1 bis 999; null oder fehlend = keiner. */
      min_stock?: number | null;
      barcodes?: string[];
    };

/** Höchstzahl an Packungen je Einlager-Vorgang. */
export const MAX_STORE_COUNT = 50;

export interface StoreInput {
  product: ProductRef;
  zone_id: string;
  /** MHD "YYYY-MM-DD" oder null. */
  best_before: string | null;
  /** Anzahl der Packungen, 1 bis MAX_STORE_COUNT. Jede bekommt eine eigene ID. */
  count: number;
  /**
   * Etiketten anfordern. Vorgabe: die Geräte-Einstellung `print_labels`.
   * Hat der Haushalt keinen Drucker, werden nie Etiketten angefordert.
   */
  labels?: boolean;
}

export interface StoreResult {
  product: Product;
  /** Die neuen Packungen mit ihren IDs, in der Reihenfolge der Etiketten. */
  packages: Package[];
  /** Die angeforderten Etiketten (Zustand "pending"); leer, wenn keine angefordert wurden. */
  print_jobs: PrintJob[];
}

export interface StockApi {
  /**
   * Einlagern: legt `count` Packungen an, bei Bedarf das Produkt, und fordert Etiketten an.
   * @throws CoreError invalid (Menge, Datum, Barcode) | not_found (Produkt, Zone)
   */
  store(input: StoreInput): Promise<StoreResult>;

  /**
   * Entnehmen oder löschen. Die Packungen wandern in die Lösch-Historie.
   * Für bereits entnommene Packungen ändert der Aufruf nur den Grund.
   * Noch ausstehende Etiketten dieser Packungen ("pending") werden verworfen.
   * @throws CoreError not_found
   */
  remove(packageIds: string[], reason: RemovalReason): Promise<void>;

  /**
   * Wiederherstellen aus der Lösch-Historie, auch als „Rückgängig" direkt nach dem Entnehmen.
   * `apply_displaced` übernimmt dabei eine verdrängte Bearbeitung (Package.displaced).
   * @throws CoreError not_found
   */
  restore(packageIds: string[], options?: { apply_displaced?: boolean }): Promise<void>;

  /**
   * Ändert MHD, Zone oder Produkt mehrerer Packungen. Nur die in `changes` vorhandenen
   * Schlüssel werden geändert; `best_before: null` entfernt das MHD.
   * Trifft die Änderung eine entnommene Packung, wird sie nicht angewendet, sondern in
   * `Package.displaced` aufgehoben (Sync-Protokoll 7.2); `restore` mit `apply_displaced`
   * übernimmt sie. Der Aufruf gelingt trotzdem; nach dem Abgleich steht die Änderung als
   * "displaced" in `sync.problems` (die Attrappe trägt sie dort sofort ein).
   * @throws CoreError not_found | invalid
   */
  update(packageIds: string[], changes: PackageChanges): Promise<void>;
}

export interface NewProduct {
  name: string;
  brand?: string;
  quantity?: string;
  warn_days?: number | null;
  /**
   * Mindestbestand in Packungen, 1 bis 999; null oder fehlend = keiner. Liegt der Bestand darunter,
   * legt der Server einen automatischen Eintrag der Einkaufsliste an (docs/sync-protokoll.md, 7.6).
   */
  min_stock?: number | null;
  barcodes?: string[];
}

/** So lange wartet der Server bei `products.lookup` höchstens auf Open Food Facts (`?wait=`). */
export const PRODUCT_LOOKUP_WAIT_S = 4;

/**
 * Was Open Food Facts über einen Barcode weiß, gefragt über den Server (`products.lookup`,
 * docs/sync-protokoll.md, Abschnitt 10). Leere Felder sind "".
 */
export interface ProductLookup {
  barcode: string;
  /**
   * - "found": gefunden; `name`, `brand`, `quantity` und `image_id`, soweit bekannt
   * - "not_found": Open Food Facts kennt den Barcode nicht: Der Name kommt von Hand.
   * - "pending": In der Wartezeit kam keine Antwort; der Server fragt weiter. Name und Bild
   *   kommen später mit dem Abgleich, wenn das Produkt angelegt ist.
   * - "skipped": ladeninterner Code (Präfix 2): wird nie nachgeschlagen (`willLookUp`)
   * - "disabled": Der Server schlägt nicht nach (`sync.status.lookup_enabled`).
   * - "offline": Der Server ist nicht erreichbar oder antwortete nicht rechtzeitig.
   * - "failed": Der Server hat mit einem Fehler geantwortet, oder das Gerät ist nicht angemeldet.
   */
  state: LookupResultState | "offline" | "failed";
  name: string;
  brand: string;
  quantity: string;
  /** Bild-ID für `data.imageUrl`, wenn das Bild schon beim Server liegt; sonst null. */
  image_id: string | null;
}

export interface ProductsApi {
  /** @throws CoreError invalid | barcode_taken */
  create(input: NewProduct): Promise<Product>;
  /**
   * Nur die vorhandenen Schlüssel werden geändert; `min_stock: null` entfernt den Mindestbestand.
   * @throws CoreError not_found | invalid
   */
  update(id: string, changes: ProductChanges): Promise<void>;
  /**
   * @throws CoreError barcode_taken, wenn der Barcode lokal schon zu einem anderen Produkt
   *         gehört (`details.product_id`). Die Oberfläche bietet dann `merge` an.
   */
  addBarcode(id: string, barcode: string): Promise<void>;
  removeBarcode(id: string, barcode: string): Promise<void>;
  /**
   * Führt zwei Produkte zusammen: Packungen und Barcodes von `sourceId` gehen auf
   * `targetId` über, `sourceId` verschwindet aus `data.products`. Nicht umkehrbar.
   */
  merge(sourceId: string, targetId: string): Promise<void>;
  /**
   * Schlägt einen Barcode gleich beim Scannen nach: fragt den Server, der Open Food Facts bis zu
   * `PRODUCT_LOOKUP_WAIT_S` Sekunden fragt (insgesamt höchstens etwa 6 Sekunden). Ändert nichts
   * am Bestand. Ohne Anfrage kommt die Antwort, wenn der Barcode nie nachgeschlagen wird
   * ("skipped"), der Server nicht nachschlägt ("disabled") oder als nicht erreichbar gilt
   * (`sync.status.online === false`: "offline"). Wirft nicht: Fehler stehen in `state`.
   */
  lookup(barcode: string): Promise<ProductLookup>;
  /**
   * „Online abfragen" (seit 0.5.0): fragt Open Food Facts über den Server jetzt neu, auch wenn er
   * den Barcode schon kennt oder er früher unbekannt war (`POST /api/lookup/{barcode}/refresh`,
   * docs/sync-protokoll.md, 10). Ändert kein Produkt: Was davon übernommen wird, entscheidet der
   * Anwender (`update`, `setImage`). `throttled`: nicht neu gefragt, weil derselbe Barcode in der
   * letzten Minute schon gefragt wurde oder Open Food Facts bremst; dann ist es der gespeicherte
   * Stand. Ladeninterne Codes gehen nicht hinaus ("skipped"). Braucht den Server.
   * @throws CoreError offline | invalid (kein gültiger Barcode) | unauthorized
   */
  refreshLookup(barcode: string): Promise<LookupResult>;
  /**
   * Setzt das Bild eines Produkts auf ein Bild, das Stowly gespeichert hat (`image_id` aus
   * `refreshLookup`), oder entfernt es mit null (`PUT /api/products/{id}/image`, seit 0.5.0).
   * Wartet ein Befehl zu diesem Produkt noch in der Outbox (etwa sein Anlegen), gleicht der Kern
   * vorher ab, höchstens 10 Sekunden lang. Das Produkt mit dem neuen Bild kommt mit dem Abgleich,
   * den der Kern danach anstößt. Braucht den Server.
   * @throws CoreError offline | not_found (der Server kennt das Produkt nicht) | invalid (unbekanntes Bild) | unauthorized
   */
  setImage(productId: string, imageId: string | null): Promise<void>;
}

export interface NewZone {
  name: string;
  icon?: string;
  color?: string | null;
  printer_id?: string | null;
}

export interface ZonesApi {
  /** Legt die Zone hinter der letzten an. @throws CoreError invalid */
  create(input: NewZone): Promise<Zone>;
  /** Nur die vorhandenen Schlüssel werden geändert. @throws CoreError not_found | invalid */
  update(id: string, changes: ZoneChanges): Promise<void>;
  /** Neue Reihenfolge: `ids` enthält alle Zonen in der gewünschten Folge. */
  reorder(ids: string[]): Promise<void>;
  /**
   * Löscht eine Zone; ihre Packungen wandern nach `moveTo`.
   * @throws CoreError last_zone | not_found | invalid (moveTo ist dieselbe Zone)
   */
  remove(id: string, moveTo: string): Promise<void>;
}

export interface SettingsApi {
  /**
   * Haushalts-Einstellungen ändern (gelten für alle Geräte). Nur vorhandene Schlüssel.
   * `notify_time` ist die Uhrzeit der täglichen Push-Nachricht als "HH:MM" in der Zeitzone des
   * Servers (`IntegrationStatus.timezone`), nicht in der des Geräts.
   *
   * Seit 0.8.0 auch die Schalter der Funktionen (`cook_enabled`, `ai_enabled`, `shopping_enabled`,
   * `stats_enabled`, seit 0.9.0 `recalls_enabled`; nur true oder false). Sie wirken wie alles hier sofort
   * auf diesem Gerät, auch offline. Ein älterer Server kennt sie nicht und lehnt den Befehl ab
   * (`sync.problems`, Code "invalid"); dann gilt wieder, was er hat.
   * @throws CoreError invalid | not_found (Zone, Drucker)
   */
  update(changes: SettingsChanges): Promise<void>;
}

// --------------------------------------------------------------------------------------
// Einkaufsliste
// --------------------------------------------------------------------------------------
//
// Ein Eintrag ist ein synchronisierter Datensatz (`ShoppingItem`, docs/sync-protokoll.md, 3.6):
// ein Produkt oder freier Text, eine Menge, wenn man will, offen oder erledigt. Eigene Einträge
// legt jedes Gerät an, auch offline. Automatische Einträge (`origin: "min_stock"`) legt nur der
// Server an, sobald der Bestand eines Produkts unter seinen Mindestbestand fällt; er führt ihre
// Menge nach („fehlt 2") und löscht sie, wenn der Bestand wieder reicht (7.6). Eigene Einträge zu
// einem Produkt erledigt der Server, sobald es eingelagert wird.

/** Ein neuer eigener Eintrag: ein Produkt oder freier Text, genau eines von beiden. */
export interface NewShoppingItem {
  /** Ein Produkt; folgt einer Zusammenführung zum Ziel. */
  product_id?: string | null;
  /**
   * Freier Text, wenn kein Produkt; wird an den Rändern gekürzt. Neben einem Produkt zählt ein
   * Text nur aus Leerraum als kein Text; echter Text neben einem Produkt ist "invalid".
   */
  text?: string;
  /** Menge in Packungen, 1 bis 999; null oder fehlend = ohne Angabe. */
  quantity?: number | null;
}

export interface ShoppingApi {
  /**
   * Legt einen eigenen Eintrag an (`origin: "manual"`). Gelingt offline wie jede Änderung.
   * @throws CoreError invalid (weder Produkt noch Text, beides, Text leer oder zu lang, Menge) | not_found (Produkt)
   */
  create(input: NewShoppingItem): Promise<ShoppingItem>;
  /**
   * Ändert einen Eintrag; nur die vorhandenen Schlüssel. `done: true` hakt ab, `done: false` öffnet
   * wieder. `text` gibt es nur bei Einträgen ohne Produkt, `quantity` nur bei eigenen Einträgen
   * (die Menge eines automatischen führt der Server). Nach dem Abhaken eines automatischen
   * Eintrags legt der Server für dieses Produkt erst wieder einen an, wenn es eingelagert oder sein
   * Mindestbestand geändert wird; Wiederöffnen hebt diese Sperre auf (Protokoll 7.6).
   * @throws CoreError not_found (auch gelöscht) | invalid
   */
  update(id: string, changes: ShoppingItemChanges): Promise<void>;
  /**
   * Löscht einen Eintrag endgültig, auch einen automatischen (ist er offen, sperrt das wie das
   * Abhaken). Ohne Wirkung, wenn er schon gelöscht ist.
   * @throws CoreError not_found
   */
  remove(id: string): Promise<void>;
}

// --------------------------------------------------------------------------------------
// Rückrufe (seit 0.9.0)
// --------------------------------------------------------------------------------------

/** Hinweise auf Rückrufe ausblenden und wieder zeigen; lesen über `data.recalls`. */
export interface RecallsApi {
  /**
   * „Nicht betroffen“ (`dismissed: true`) oder „Wieder zeigen“ (`false`) für diese Packungen einer Meldung
   * (`RecallHit.key`). Gilt für alle Geräte, wirkt hier sofort und gelingt offline wie jede Änderung. Ändert das
   * Portal die Meldung, hat sie einen neuen Schlüssel, und der Hinweis erscheint wieder. Eine Meldung, die es nicht
   * mehr gibt, ist kein Fehler.
   * @throws CoreError invalid (kein Schlüssel, keine oder ungültige Packungen)
   */
  dismiss(key: string, packageIds: readonly string[], dismissed: boolean): Promise<void>;
}

// --------------------------------------------------------------------------------------
// Benachrichtigungen per Web-Push: dieses Gerät
// --------------------------------------------------------------------------------------

/**
 * Push auf diesem Gerät (docs/integrationen.md, Abschnitt 4).
 *
 * - "unsupported":    Der Browser kann hier kein Push (kein Service Worker oder PushManager,
 *                     kein sicherer Kontext, iOS vor 16.4).
 * - "ios_install":    iPhone oder iPad im Browser: Push geht erst, wenn Stowly auf dem
 *                     Home-Bildschirm installiert ist. Die Oberfläche erklärt das, statt einen
 *                     Knopf zu zeigen.
 * - "not_configured": Der Server hat noch keinen Kontakt für die Push-Dienste (`ServerConfig.push`).
 * - "off":            möglich, aber nicht eingeschaltet.
 * - "on":             eingeschaltet: Der Browser hat ein Abo, und der Server kennt es.
 * - "denied":         Die Erlaubnis ist im Browser verweigert; nur dessen Einstellungen ändern das.
 */
export type PushState = "unsupported" | "ios_install" | "not_configured" | "off" | "on" | "denied";

export interface PushApi {
  /**
   * Zustand auf diesem Gerät. Der Kern prüft ihn beim Start, nach der Anmeldung und nach jedem
   * Aufruf, außerdem, wenn die App wieder sichtbar wird oder sich die Erlaubnis im Browser ändert:
   * Eine dort neu erteilte Erlaubnis gilt ohne Neuladen. Ist Push an, vergleicht er beim Start den
   * Schlüssel des Servers (`GET /api/push/key`) mit dem des Abos und meldet sich neu an, wenn er
   * abweicht (eine zurückgespielte Sicherung bringt einen anderen mit). Ein vorhandenes Abo meldet
   * er beim Start und nach der Anmeldung immer noch einmal an (`PUT` ist wiederholbar): So kennt
   * der Server es auch wieder, wenn er es vergessen hatte. Bis zur ersten Antwort des Servers gilt
   * ein vorhandenes Abo mit erteilter Erlaubnis als "on". Ist der Server nicht eingerichtet, gilt
   * "not_configured", auch bei verweigerter Erlaubnis.
   */
  readonly state: Live<PushState>;
  /**
   * Schaltet Push für dieses Gerät ein: fragt die Erlaubnis des Browsers und meldet das Abo beim
   * Server an (mit `location.origin`). Nur auf einen Tipp hin aufrufen, und zwar unmittelbar im
   * Klick, ohne vorher zu warten: Sonst fragt der Browser nicht (Safari). Braucht den Server.
   * Liefert den Zustand danach: "on"; "denied", wenn der Anwender die Erlaubnis verweigert hat;
   * "off", wenn er die Frage ohne Antwort geschlossen hat.
   * @throws CoreError offline | not_configured | not_supported (Zustand "unsupported" oder "ios_install")
   *   | internal (der Browser legt kein Abo an) | invalid (der Server lehnt das Abo ab, 422)
   *   | unauthorized (nicht angemeldet)
   */
  enable(): Promise<PushState>;
  /**
   * Schaltet Push für dieses Gerät aus: beendet das Abo im Browser und meldet es beim Server ab.
   * Gelingt auch offline; der Server erfährt es dann beim nächsten Kontakt oder spätestens, wenn
   * der Push-Dienst das Abo als erloschen meldet. Auch das Abmelden des Geräts beendet Push.
   */
  disable(): Promise<void>;
  /**
   * Schickt eine Testnachricht an dieses Gerät und liefert, was der Push-Dienst geantwortet hat.
   * Braucht den Server. Bei "gone" kennt der Server das Abo nicht mehr; der Zustand ist danach "off".
   * @throws CoreError offline | not_configured | not_found (kein Abo beim Server) | rate_limited (`details.retry_after_s`)
   */
  test(): Promise<PushTestResult>;
}

// --------------------------------------------------------------------------------------
// Statistik und Zustand der Integrationen: braucht den Server
// --------------------------------------------------------------------------------------

/**
 * Zeitraum der Statistik in ganzen Monaten "YYYY-MM", beide eingeschlossen. Ohne Angabe heißt
 * `undefined` (oder der Schlüssel fehlt); ein leerer Text ist eine Angabe und `invalid`.
 */
export interface StatsRange {
  /** Erster Monat; ohne Angabe `STATS_DEFAULT_MONTHS` − 1 Monate vor `end`. */
  start?: string;
  /** Letzter Monat; ohne Angabe der laufende (Zeitzone des Servers). */
  end?: string;
}

export interface StatsApi {
  /**
   * Verbraucht und entsorgt je Monat und je Zone, dazu die am häufigsten entsorgten Produkte.
   * Der Server rechnet über alle Packungen der ganzen Zeit; die App behält Entnommenes nur für
   * die Aufbewahrungsdauer. Braucht den Server. „Versehentlich" zählt nicht. Der Kern speichert
   * das Ergebnis nicht: Jeder Aufruf fragt den Server.
   * @throws CoreError offline | invalid (Zeitraum: Form, leer, start nach end, mehr als `STATS_MAX_MONTHS` Monate;
   *   `details.errors` wie vom Server) | unauthorized (nicht angemeldet oder gesperrt) | not_supported (ein Server
   *   ohne Statistik, 501)
   */
  load(range?: StatsRange): Promise<Stats>;
}

export interface IntegrationsApi {
  /**
   * Zustand von Sicherung, Home Assistant, Push und Updates für die Einstellungen; nie ein Token.
   * Braucht den Server.
   * @throws CoreError offline | unauthorized (nicht angemeldet oder gesperrt) | not_supported (501)
   */
  load(): Promise<IntegrationStatus>;
}

/**
 * Updates über GitHub (docs/integrationen.md, Abschnitt 10). Den Zustand liefert
 * `integrations.load()` in `update`; diese beiden Aufrufe liefern ihn nach der Aktion neu.
 * Beide brauchen den Server.
 */
export interface UpdateApi {
  /**
   * `POST /api/update/check`: fragt GitHub sofort nach dem neuesten Release. Ein Fehler bei
   * GitHub ist kein Fehler dieses Aufrufs, er steht in `check_error`.
   * @throws CoreError offline | not_configured (Updates sind aus) | rate_limited (`details.retry_after_s`, höchstens einmal je Minute)
   */
  check(): Promise<UpdateStatus>;
  /**
   * `POST /api/update/install`: fordert das Update auf `version` an, die Version, die die App als
   * neueste gezeigt hat. Danach steht `state` auf "requested"; der Server ist während des Updates
   * eine bis zwei Minuten nicht erreichbar.
   * @throws CoreError offline | not_configured (Updates aus oder der Updater meldet sich nicht) | conflict (schon angefordert, nicht mehr die neueste, nicht neuer) | invalid (keine Version wie 1.2.3)
   */
  install(version: string): Promise<UpdateStatus>;
}

// --------------------------------------------------------------------------------------
// Einrichtung und Einstellungen des Servers: braucht den Server
// --------------------------------------------------------------------------------------

/**
 * Der Assistent (docs/sync-protokoll.md, 11.6): Stand der Schritte, HTTPS mit eigener CA. Der
 * Stand liegt auf dem Server, damit er den Wechsel von http zu https und andere Geräte übersteht.
 */
export interface SetupApi {
  /**
   * `GET /api/setup`. Braucht den Server.
   * @throws CoreError offline | unauthorized | not_supported (ein Server ohne Einrichtung)
   */
  load(): Promise<SetupStatus>;
  /**
   * `PATCH /api/setup`: einen Schritt markieren (`step`), abschließen oder wieder öffnen
   * (`finished`), Adressen und HTTPS-Port eintragen. Nur vorhandene Felder zählen. Liefert den
   * neuen Stand. Braucht den Server.
   * @throws CoreError offline | unauthorized | invalid (Adresse außerhalb des Heimnetzes, `details.errors`) | not_supported
   */
  update(changes: SetupChanges): Promise<SetupStatus>;
  /**
   * Vertraut dieses Gerät der CA von Stowly, und ist HTTPS unter `origin` erreichbar? Ein Abruf
   * ohne CORS auf `<origin>/api/health`, höchstens `SECURE_CHECK_TIMEOUT_MS`: Er scheitert genau
   * dann, wenn Vertrauen oder Port fehlen (docs/integrationen.md, 11.5). Seit 0.8.0 bis zu 15 s,
   * wenn er die Nachfrage des Browsers nach dem lokalen Netzwerk auslösen kann
   * (`secureCheckMayPrompt`): Der Browser hält ihn an, bis der Anwender geantwortet hat. Wirft nie.
   */
  reachesSecurely(origin: string): Promise<boolean>;
  /**
   * Seit 0.8.0: Kann `reachesSecurely(origin)` die Nachfrage des Browsers nach dem lokalen Netzwerk
   * auslösen? Dann prüft die App nur auf eine Handlung des Anwenders hin. Es gilt die Regel des
   * Direktdrucks (docs/etiketten.md, 5.6): true genau dann, wenn die Erlaubnis für den Adressraum
   * von `origin` noch offen ist und das Gerät nicht gelernt hat, dass der Browser dort gar nicht
   * fragt; ohne sicheren Kontext nie, denn dort bietet der Browser die Erlaubnis nicht an. Gelernt
   * wird das auch hier: Bekommt `reachesSecurely` eine Antwort, und steht die Erlaubnis davor und
   * danach auf „noch offen“, fragt der Browser dort nicht. Wie beim Direktdruck bekommt die Prüfung
   * bei true Zeit für die Antwort des Anwenders: bis zu 15 s statt `SECURE_CHECK_TIMEOUT_MS`
   * (docs/etiketten.md, 4.1). Ohne Anfrage ins Netz; wirft nie.
   */
  secureCheckMayPrompt(origin: string): Promise<boolean>;
}

/**
 * So lange wartet `setup.reachesSecurely` höchstens auf eine Antwort, wenn er die Nachfrage des
 * Browsers nach dem lokalen Netzwerk nicht auslösen kann; sonst bis zu 15 s (siehe dort).
 */
export const SECURE_CHECK_TIMEOUT_MS = 4_000;

/**
 * Einstellungen des Servers, die auch in der App gehen (docs/integrationen.md, Abschnitt 12):
 * Kontakt für die Push-Dienste, der Schalter für Updates und seit Stufe B die Sicherung (Schalter,
 * Uhrzeit, öffentliche Schlüssel). Alles davon lässt sich hier ändern.
 */
export interface ServerConfigApi {
  /** `GET /api/server-config`. @throws CoreError offline | unauthorized | not_supported */
  load(): Promise<ServerConfig>;
  /**
   * `PATCH /api/server-config`. `push_contact` prüft der Kern vorher (`checkPushContact`, eine
   * Adresse ohne `mailto:` bekommt es davor); null entfernt den Kontakt. Ein geänderter Kontakt
   * gilt sofort auch für `push.state`. `backup_recipients` ersetzt die öffentlichen Schlüssel aus
   * der App; ein geheimer Schlüssel gehört nie hierher (der Server lehnt ihn mit 422 ab). Kommt ein
   * Schlüssel hinzu, braucht es `current_password` (das Haushalts-Passwort); Entfernen nicht.
   * @throws CoreError conflict (ein anderes Gerät hat inzwischen einen Schlüssel der Sicherung entfernt;
   *   neu laden) | invalid (auch: Passwort fehlt) | invalid_password (falsches Passwort; das Gerät bleibt
   *   angemeldet) | rate_limited | offline | unauthorized
   */
  update(changes: ServerConfigChanges): Promise<ServerConfig>;
}

// --------------------------------------------------------------------------------------
// Sicherung, Zurückspielen und Home Assistant (Einrichtung, Stufe B): braucht den Server
// --------------------------------------------------------------------------------------
//
// Der Code dieser drei Teile wird erst beim ersten Aufruf geladen (src/core/admin.ts und
// src/core/restore.ts): Er gehört nicht ins Hauptpaket. Scheitert das Laden, weil der Server
// fehlt, scheitert der Aufruf mit "offline".

/** So groß darf eine Sicherung zum Zurückspielen sein (`RESTORE_MAX_BYTES`, server/stowly/contract/api.py). */
export const RESTORE_MAX_BYTES = 512 * 1024 * 1024;

/** So viele Tage lang lässt sich ein Zurückspielen rückgängig machen (`RESTORE_UNDO_DAYS`). */
export const RESTORE_UNDO_DAYS = 7;

/** So lange wartet der Kern nach dem Anwenden höchstens darauf, dass Stowly nach dem Neustart wieder antwortet. */
export const RESTORE_RESTART_TIMEOUT_MS = 300_000;

/**
 * Die verschlüsselte Sicherung im Ordner des Servers (docs/plan-einrichtung-b.md, Abschnitt 1).
 * Eingestellt wird sie über `serverConfig.update` (`backup_enabled`, `backup_time`,
 * `backup_recipients`); den Zustand samt den Dateien im Ordner meldet `integrations.load().backup`.
 * Eine unverschlüsselte Kopie zum Herunterladen gibt es nicht mehr.
 */
export interface BackupApi {
  /**
   * `POST /api/backup/run`: legt jetzt eine Sicherung wie die tägliche in den Ordner und liefert sie.
   * @throws CoreError conflict (es läuft schon eine) | rate_limited (mehr als eine je Minute, `details.retry_after_s`)
   *   | not_configured (kein öffentlicher Schlüssel oder kein brauchbarer Ordner) | offline | unauthorized
   */
  run(): Promise<BackupFile>;
  /**
   * `GET /api/backup/files/{name}`: eine Sicherung aus dem Ordner, verschlüsselt, wie sie dort liegt.
   * @throws CoreError not_found (kein Name von Stowly, oder die Datei ist weg) | offline | unauthorized
   */
  file(name: string): Promise<Blob>;
}

/** Wie weit das Hochladen ist, in Byte. */
export interface UploadProgress {
  loaded: number;
  total: number;
}

/**
 * Eine Sicherung zurückspielen (docs/sync-protokoll.md, 11.9; docs/plan-einrichtung-b.md, Abschnitt 2):
 * hochladen, prüfen, anwenden. Angemeldet gilt es für den laufenden Stowly (mit dem jetzigen
 * Haushalts-Passwort); abgemeldet nur beim ersten Start, solange der Server noch kein Passwort hat
 * (`sync.status.server_configured === false`). Der geheime Schlüssel geht nur an `check`; der Kern
 * speichert ihn nirgends.
 */
export interface RestoreApi {
  /**
   * `PUT /api/restore/upload`: die Datei als Rohdaten, höchstens `RESTORE_MAX_BYTES` (größer
   * scheitert ohne Anfrage). `onProgress` meldet den Fortschritt, soweit der Browser ihn kennt.
   * @throws CoreError invalid (zu groß, oder keine Sicherung) | conflict (ein Zurückspielen oder ein Update läuft,
   *   zu wenig Platz; der Satz des Servers) | rate_limited (`details.retry_after_s`) | offline | unauthorized
   */
  upload(file: Blob, options?: { onProgress?: (progress: UploadProgress) => void }): Promise<RestoreUpload>;
  /**
   * `POST /api/restore/check`: prüft die hochgeladene Datei und sagt, was in ihr steckt. Zu einer
   * verschlüsselten (`kind: "age"`) gehört der geheime Schlüssel, als `AGE-SECRET-KEY-1…` oder als
   * Inhalt der Schlüsseldatei (Zeilen mit # zählen nicht). Mit einem anderen Schlüssel lässt es sich
   * ohne neues Hochladen wiederholen. Bei großen Sicherungen dauert die Prüfung eine Weile.
   * @throws CoreError invalid (der Satz des Servers; `details.reason`: wrong_key, not_a_key, not_stowly, damaged,
   *   newer_schema, migration_failed) | not_found (die hochgeladene Datei ist abgelaufen) | conflict | rate_limited | offline | unauthorized
   */
  check(uploadId: string, identity?: string | null): Promise<RestorePreview>;
  /**
   * `POST /api/restore/apply`: spielt die geprüfte Sicherung ein; Stowly startet danach neu.
   *
   * - Angemeldet (laufender Stowly): `password` ist das jetzige Haushalts-Passwort. Erfüllt sich mit
   *   der Antwort; danach wartet `waitForRestart`. Alle Geräte bleiben angemeldet und laden den
   *   Bestand mit dem nächsten Abgleich neu (neue `dataset_id`).
   * - Abgemeldet (erster Start): `password` ist das aus der Sicherung (`has_password`) oder ein
   *   neues, `device_name` der Name dieses Geräts. Erfüllt sich erst, wenn der Server nach dem
   *   Neustart wieder eingerichtet antwortet (`/api/health` meldet configured) und dieses Gerät mit
   *   dem gelieferten Zugang angemeldet ist, wie nach `session.login`: So geht die Anmeldung in der
   *   Lücke des Neustarts nicht verloren. Höchstens `RESTORE_RESTART_TIMEOUT_MS`.
   * @throws CoreError invalid_password | invalid (Gerätename, ein neues Passwort ist zu kurz) | not_found (abgelaufen)
   *   | conflict (inzwischen gibt es ein Passwort, oder ein Update läuft) | rate_limited | offline | unauthorized | not_supported
   */
  apply(input: RestoreApplyInput): Promise<void>;
  /** `GET /api/restore`: der letzte Stand des Zurückspielens. Nur angemeldet. @throws CoreError offline | unauthorized | not_supported */
  status(): Promise<RestoreStatus>;
  /**
   * `POST /api/restore/undo`: zurück zur Datenbank von vor dem letzten Zurückspielen (bis
   * `undo_until`); Stowly startet neu wie nach `apply`, danach wartet `waitForRestart`.
   * @throws CoreError not_found (es gibt nichts zurückzunehmen) | conflict | offline | unauthorized
   */
  undo(): Promise<void>;
  /** `DELETE /api/restore/previous`: löscht die Datenbank von vor dem Zurückspielen vorzeitig; danach geht „Rückgängig" nicht mehr. */
  discardPrevious(): Promise<void>;
  /**
   * Nach `apply` oder `undo` eines laufenden Stowly: wartet, bis der Neustart vorbei ist, und liefert
   * den Stand danach ("done", "undone" oder "failed"). Fragt dafür `GET /api/restore`, solange es
   * "pending" meldet oder der Server nicht antwortet, höchstens `RESTORE_RESTART_TIMEOUT_MS`.
   * @throws CoreError offline (der Server kam in der Zeit nicht wieder) | unauthorized
   */
  waitForRestart(): Promise<RestoreStatus>;
}

/**
 * Home Assistant und Bring! aus der App (docs/integrationen.md, 5 und 12; docs/plan-einrichtung-b.md,
 * Abschnitt 3). Der Token von Home Assistant steht nie in einer Antwort; den Sensor-Token liefern nur
 * `sensorToken` und `createSensorToken`.
 */
export interface HaConfigApi {
  /** `GET /api/server-config/ha`: die wirksame Einrichtung mit Quelle. @throws CoreError offline | unauthorized | not_supported */
  load(): Promise<HaConfig>;
  /**
   * `PATCH /api/server-config/ha`: nur die vorhandenen Felder, null entfernt. Eine neue Adresse ohne
   * `token` im selben Aufruf löscht den gespeicherten Token. Der Abgleich übernimmt es ohne Neustart.
   * @throws CoreError invalid (Adresse oder Liste, `details.errors`) | offline | unauthorized
   */
  update(changes: HaConfigChanges): Promise<HaConfig>;
  /**
   * `POST /api/server-config/ha/check`: prüft Adresse und Token (ohne Felder die wirksamen) und
   * liefert die To-do-Listen von HA. Was HA antwortet, ist kein Fehler dieses Aufrufs: Es steht in `state`.
   * @throws CoreError rate_limited (eine Prüfung zugleich, mit Abstand) | invalid | offline | unauthorized
   */
  check(input?: HaCheckInput): Promise<HaCheck>;
  /** `GET …/ha/sensor-token`: der Sensor-Token aus der App. @throws CoreError not_found (keiner) | offline | unauthorized */
  sensorToken(): Promise<string>;
  /** `POST …/ha/sensor-token`: ein neuer Sensor-Token; der bisherige gilt nicht mehr. @throws CoreError offline | unauthorized */
  createSensorToken(): Promise<string>;
  /** `DELETE …/ha/sensor-token`: entfernt ihn; der Sensor antwortet danach mit 503. @throws CoreError offline | unauthorized */
  deleteSensorToken(): Promise<void>;
}

// --------------------------------------------------------------------------------------
// Was koche ich? Vorschläge von Claude (seit 0.6.0; docs/plan-0.6.md, 3): braucht den Server
// --------------------------------------------------------------------------------------
//
// Die Such-Links zu Cookidoo und Chefkoch baut die Oberfläche allein (src/features/cook). Hier steht
// der zweite Weg: Der Server fragt Claude mit dem API-Schlüssel des Haushalts (docs/sync-protokoll.md,
// 11.13). Der Code wird erst beim ersten Aufruf geladen (src/core/ai.ts); scheitert das Laden,
// scheitert der Aufruf mit "offline". Den Schlüssel liefert keine Antwort, auch keinen Teil davon.

/** So lange wartet `ai.wait` höchstens: die Frist eines Auftrags am Server (`COOK_DEADLINE_S`) und 30 Sekunden dazu. */
export const COOK_WAIT_MS = (COOK_DEADLINE_S + 30) * 1000;

/** Optionen für `ai.wait`. */
export interface CookWaitOptions {
  /** Beendet das Warten, nicht den Auftrag: `wait` scheitert dann mit `signal.reason` (wie `fetch`). */
  signal?: AbortSignal;
  /** Nach jeder Abfrage, solange der Auftrag läuft, mit seinem Stand (etwa `used_today`). */
  onTick?: (job: CookJob) => void;
}

export interface AiApi {
  /**
   * `GET /api/server-config/ai`: Quelle des Schlüssels, Modell, Tageszähler; nie der Schlüssel. Sind die
   * Vorschläge in den Einstellungen ausgeschaltet (seit 0.8.0), meldet der Server `configured: false` und
   * den Satz dazu in `problem`; `key_set` bleibt, wie es ist.
   * @throws CoreError offline | unauthorized | not_supported
   */
  load(): Promise<AiConfig>;
  /**
   * `PATCH /api/server-config/ai`: nur die vorhandenen Felder; `key: null` entfernt den Schlüssel. Einen
   * Schlüssel prüft der Kern vorher wie der Server (`checkAiKey`, src/contract/ai.ts), ohne Anfrage und
   * ohne ihn im Satz zu wiederholen. Wirkt ohne Neustart.
   * @throws CoreError invalid (Form des Schlüssels, `details.errors` an ["body","key"]) | offline | unauthorized
   */
  update(changes: AiConfigChanges): Promise<AiConfig>;
  /**
   * `POST /api/server-config/ai/check`: prüft Schlüssel und Modell bei Anthropic, ohne Tokens zu kosten;
   * ohne Felder die wirksamen. Was Anthropic antwortet, ist kein Fehler dieses Aufrufs: Es steht in `state`.
   * @throws CoreError rate_limited (eine Prüfung zugleich, mit 3 Sekunden Abstand; `details.retry_after_s`)
   *   | not_configured (kein Schlüssel; seit 0.8.0 mit `details.reason` "disabled", wenn die Vorschläge in
   *   den Einstellungen ausgeschaltet sind, auch mit einem Schlüssel in der Anfrage) | invalid | offline | unauthorized
   */
  check(input?: AiCheckInput): Promise<AiCheck>;
  /**
   * `POST /api/cook/ideas`: startet einen Auftrag und liefert ihn sofort (202, "running"). `wish` wird an
   * den Rändern gekürzt, doppelte Kennungen in `focus` fallen weg; ein zu langer Wunsch oder mehr als
   * `LIMITS.cook_focus` Zutaten scheitern ohne Anfrage. Erst wenn der Server den Auftrag annimmt, zählt er
   * für heute. Der Kern merkt sich seine Kennung (`lastJob`).
   * @throws CoreError invalid | not_configured (kein wirksamer Schlüssel; `details.reason` "missing" oder "lost";
   *   seit 0.8.0 vor allem anderen "disabled", wenn die Vorschläge in den Einstellungen ausgeschaltet sind)
   *   | conflict (kein Produkt mit Namen im Bestand) | rate_limited (`details.reason` "busy", "too_soon" oder
   *   "daily_limit", dazu `details.retry_after_s`) | offline | unauthorized
   */
  start(input: CookIdeasInput): Promise<CookJob>;
  /**
   * `GET /api/cook/ideas/{id}`: der Stand eines Auftrags. Was bei Anthropic schiefging, steht im Auftrag
   * (`state: "failed"`, `problem`), nicht als Fehler dieses Aufrufs.
   * @throws CoreError not_found (abgelaufen, nach einem Neustart des Servers weg, oder von einem anderen Gerät) | offline | unauthorized
   */
  job(id: string): Promise<CookJob>;
  /**
   * Wartet, bis der Auftrag nicht mehr läuft, und liefert ihn: fragt nach 1 Sekunde, nach 2 weiteren und
   * dann alle 3 Sekunden, höchstens `COOK_WAIT_MS` lang. Ist der Server zwischendurch nicht erreichbar,
   * fragt es weiter. Läuft der Auftrag nach der Frist noch, kommt er als "failed" mit `timeout` zurück,
   * so wie ihn der Server nach seiner eigenen Frist meldet.
   * @throws CoreError not_found | unauthorized | offline (der Server blieb bis zur Frist unerreichbar)
   */
  wait(id: string, options?: CookWaitOptions): Promise<CookJob>;
  /** Die Kennung des Auftrags, den dieses Gerät zuletzt gestartet hat (seit dem Start der App), oder null: So findet die Seite nach einem Wechsel zu ihm zurück. */
  lastJob(): Promise<string | null>;
}

// --------------------------------------------------------------------------------------
// Einstellungen dieses Geräts
// --------------------------------------------------------------------------------------

/**
 * Einstellungen, die nur dieses Gerät betreffen und nie synchronisiert werden.
 * Thema und Akzentfarbe gehören nicht dazu (src/ui/theme.ts): Sie müssen schon
 * vor dem Start der App feststehen.
 */
export interface DevicePrefs {
  /** Beim Einlagern Etiketten anfordern. */
  print_labels: boolean;
  /** Ton als Rückmeldung beim Scannen. */
  scan_sound: boolean;
  /** Vibration als Rückmeldung beim Scannen (nur wo der Browser sie kann). */
  scan_vibration: boolean;
  /** Gemerkte Kamera (`MediaDeviceInfo.deviceId`) oder null = automatisch wählen. */
  scan_camera_id: string | null;
  /** Zuletzt gewählter Zoom des Scanners (1 oder 2) oder null = automatisch: am iPhone 2×, sonst wie die Kamera. */
  scan_zoom: number | null;
  /** Zuletzt gewählte Zone im Modus „gleichwertig" oder null. */
  scan_zone_id: string | null;
}

export const DEFAULT_DEVICE_PREFS: DevicePrefs = {
  print_labels: true,
  scan_sound: true,
  scan_vibration: true,
  scan_camera_id: null,
  scan_zoom: null,
  scan_zone_id: null,
};

export interface PrefsApi {
  readonly value: Live<DevicePrefs>;
  update(changes: Partial<DevicePrefs>): Promise<void>;
}

// --------------------------------------------------------------------------------------
// Drucker und Etiketten
// --------------------------------------------------------------------------------------
//
// Wie gedruckt wird, steht in docs/etiketten.md (Abschnitte 4 bis 6). Kurz:
//
// - Ein Etikett ist ein synchronisierter Datensatz (`PrintJob`). Anfordern heißt: anlegen im
//   Zustand "pending". Das gelingt immer, auch offline.
// - **Zugestellt wird ein Etikett nur von dem Gerät, das es angefordert hat**
//   (`PrintJob.device_id`), und zwar an den Druckdienst seines Druckers: beim Drucker am
//   Server an `<App>/print`, beim direkten Drucker an den Pi. Nur dieses Gerät weiß, ob es den
//   Auftrag schon einmal abgeschickt hat; so druckt nichts doppelt. Andere Geräte zeigen das
//   Etikett nur an.
// - Der Kern stellt von selbst zu (nach dem Anfordern, nach jedem Abgleich, beim Start, wenn
//   ein Drucker wieder erreichbar ist) und auf Wunsch sofort (`print.flush`). Erreicht er den
//   Dienst nicht, bleibt das Etikett "pending".
// - Welcher Drucker ein Etikett druckt, entscheidet `printerIdForJob` (labels.ts), bei jedem
//   Versuch neu.

export type NewPrinter =
  | { name: string; connection: "server"; server: ServerPrinterConfig }
  | { name: string; connection: "direct"; direct: DirectPrinterConfig };

/** Warum ein Druckdienst gerade nicht benutzbar ist. Die Oberfläche hat zu jedem Wert einen Satz. */
export type PrinterProblem =
  /** Drucker am Server: Der Server ist nicht erreichbar. */
  | "offline"
  /**
   * Drucker am Server: Der Server antwortet, sein Druckdienst aber nicht (er ließ sich nicht
   * starten, `/print` antwortet mit 503; der Grund steht im Log des Servers). Abgleichen geht.
   */
  | "unavailable"
  /**
   * Auf keiner Adresse hat in der Zeit etwas geantwortet: falsches WLAN, Pi aus. Seit 0.8.0 ohne
   * die Fälle, die `certificate` und `mixed_content` erkennen.
   */
  | "unreachable"
  /**
   * Seit 0.8.0: Eine https-Adresse mit IP scheiterte sofort, auch ohne CORS. Meist vertraut dieses
   * Gerät dem Zertifikat des Pi nicht (die CA fehlt), oder HTTPS ist am Pi aus. Den Fehler selbst
   * nennt kein Browser; der Grund ist deshalb nur naheliegend, nicht sicher. Nicht, wenn an derselben
   * IP eine andere Adresse ohne erkennbaren Grund ebenso sofort scheiterte: Dann ist der Pi dort gar
   * nicht erreichbar.
   */
  | "certificate"
  /**
   * Seit 0.8.0: Die App läuft über HTTPS, eine http-Adresse des Pi scheiterte sofort, und der
   * Browser kennt keine Erlaubnis für das lokale Netzwerk. Dann sperrt er http aus einer HTTPS-Seite
   * (gemischte Inhalte); erst Browser mit Local Network Access (Chrome ab 142) lassen es zu.
   *
   * Hat ein Drucker mehrere Adressen, gilt der Grund, der am meisten hilft: "permission", dann was
   * geantwortet hat ("blocked", "not_verified"), dann "certificate", dann "mixed_content", zuletzt
   * "unreachable". "mixed_content" gilt nur, wenn keine Adresse bis zur Zeitgrenze schwieg: Sonst
   * ist der Pi womöglich gar nicht da (src/core/print/connect.ts).
   */
  | "mixed_content"
  /** Der Browser hat den Zugriff auf das lokale Netzwerk abgelehnt (Local Network Access). */
  | "permission"
  /** Es antwortet etwas, aber diese App darf nicht mitlesen: Ihr Ursprung fehlt in der Konfiguration des Druckdienstes. */
  | "blocked"
  /** Es antwortet etwas anderes als ein Stowly-Druckdienst, oder das Token stimmt nicht (Nachweis falsch). */
  | "not_verified"
  /** Der Dienst kennt diesen Drucker nicht (`direct.printer` falsch, oder am Server nicht eingerichtet). */
  | "unknown_printer"
  /** Direkter Drucker, aber die App läuft ohne HTTPS (`secure_context: false`): Der Browser lässt den Direktdruck nicht zu. */
  | "insecure_context"
  /**
   * Seit 0.5.0: Der Druckdienst kennt das Format der Vorlage nicht (`ServiceHealth.template_schemas`;
   * fehlt die Angabe, kann er nur Format 1). Er ist zu alt für das Papier des Haushalts; das Etikett
   * bleibt ausstehend, statt falsch gedruckt zu werden. Neu koppeln aktualisiert einen Pi
   * (docs/etiketten.md, 4.1).
   */
  | "outdated";

/** Ergebnis einer Sofort-Abfrage eines Druckers. */
export interface PrinterProbe {
  /** Der Druckdienst hat geantwortet (und sich bei direkten Druckern ausgewiesen). */
  reachable: boolean;
  /** Über welche Adresse; null bei Druckern am Server oder wenn nichts antwortete. */
  url: string | null;
  /** Antwort des Druckdienstes oder null. */
  health: ServiceHealth | null;
  /** Warum nicht benutzbar; null, wenn alles passt. Auch bei `reachable: true` möglich ("unknown_printer"). */
  problem: PrinterProblem | null;
  /** Dasselbe als Satz, als Rückfall für die Anzeige; sonst null. */
  error: string | null;
}

/**
 * Seit 0.9.0: wie es um die Verbindung zwischen diesem Gerät und einem Drucker steht, nach dem letzten
 * eigenen Kontakt (Druck, „Verbindung prüfen“, WLAN des Pi, leise Nachfrage). Bleibt auf dem Gerät; was
 * irgendein Gerät zuletzt gesehen hat, steht in `data.printerStatus`.
 */
export interface PrinterContact {
  printer_id: string;
  /**
   * - "ready": Der Druckdienst hat geantwortet, und der Drucker kann drucken; auch während eines Drucks
   *   und wenn ein Netzwerkdrucker seinen Zustand nicht nennt.
   * - "not_ready": Der Druckdienst (am Server: der Server) hat geantwortet, drucken geht aber nicht:
   *   Drucker aus, ohne oder mit falscher Rolle, offen, dem Dienst unbekannt, oder der Druckdienst ist zu
   *   alt für die Etiketten des Haushalts.
   * - "unreachable": keine gültige Antwort.
   * - null: in dieser Sitzung noch nicht gefragt, oder es ging nichts hinaus, weil der Browser erst fragen
   *   müsste.
   */
  state: "ready" | "not_ready" | "unreachable" | null;
  /** Warum der Druckdienst nicht benutzbar ist; null, wenn er es ist (auch wenn nur der Drucker nicht bereit ist). */
  problem: PrinterProblem | null;
  /** `problem` als Satz, als Rückfall für die Anzeige; sonst null. */
  error: string | null;
  /**
   * Was dem Drucker selbst fehlt, als Code (`printerTrouble`), etwa "no_media"; "busy" auch bei `state` "ready".
   * null, wenn nichts bekannt ist oder schon der Druckdienst nicht benutzbar ist (`problem`).
   */
  trouble: string | null;
  /** Wann `state` festgestellt wurde (Geräteuhr); null, solange `state` null ist. */
  checked_at: string | null;
  /**
   * Wann dieses Gerät den Druckdienst zuletzt erreicht hat (Geräteuhr), auf eine Stunde genau über
   * Neustarts gemerkt, bis zum Abmelden; null = noch nie.
   */
  reached_at: string | null;
}

export interface PrintersApi {
  /**
   * Seit 0.9.0: je nicht gelöschtem Drucker der letzte eigene Kontakt, in der Reihenfolge von
   * `data.printers`. Die App fragt von selbst nach: beim Start, wenn sie sichtbar wird, wenn der Server
   * erreichbar wird oder wegfällt, und solange sie sichtbar ist alle paar Minuten. Dabei löst sie nie die
   * Nachfrage des Browsers aus (docs/etiketten.md, 4.1).
   */
  readonly contacts: Live<PrinterContact[]>;
  /**
   * Seit 0.9.0: fragt die Drucker jetzt leise nach (für die Drucker-Seite beim Öffnen), außer sie haben in
   * der letzten Minute geantwortet. Das Ergebnis steht in `contacts`. Wirft nicht und löst die Nachfrage
   * des Browsers nicht aus; das tut nur `probe`.
   */
  refresh(): Promise<void>;
  /** @throws CoreError invalid */
  create(input: NewPrinter): Promise<Printer>;
  /** Nur die vorhandenen Schlüssel werden geändert. @throws CoreError not_found | invalid */
  update(id: string, changes: PrinterChanges): Promise<void>;
  /**
   * Löscht den Drucker. Zonen und Einstellungen, die auf ihn zeigten, stehen danach auf null
   * (Kern und Server gleich): Seine Zonen nutzen wieder den Standarddrucker, und war er der
   * Standarddrucker, gibt es keinen mehr. Ausstehende Etiketten folgen danach der Regel
   * `printerIdForJob`. Ausnahme: Ein eigenes Etikett, das schon an ihn abgeschickt war (Antwort
   * ausstehend) oder bei ihm wartet, bleibt bei ihm, bis sein Dienst antwortet; nur der weiß, ob
   * es gedruckt wurde. Antwortet er nicht mehr, lässt es sich verwerfen (`print.cancel`).
   */
  remove(id: string): Promise<void>;
  /**
   * Fragt den Druckdienst jetzt ab (`GET /v1/health`) und merkt sich das Ergebnis in
   * `data.printerStatus`. Wirft nicht, wenn der Dienst fehlt: Das steht im Ergebnis.
   * Bei einem direkten Drucker darf der Aufruf die Nachfrage des Browsers nach dem lokalen
   * Netzwerk auslösen; die Oberfläche ruft ihn deshalb nur auf eine Handlung des Anwenders hin.
   * Kann die Nachfrage kommen (Erlaubnis noch offen), wartet die Abfrage bis zu 15 Sekunden auf
   * die Antwort des Anwenders, über alle Adressen eines Druckers zusammen höchstens 20 Sekunden.
   * Einen Drucker am Server, der noch nicht abgeglichen ist (eben angelegt oder geändert),
   * gleicht der Kern vorher ab: Sonst kennte ihn der Server noch nicht. Darauf wartet er
   * höchstens 10 Sekunden; dauert der Abgleich länger, läuft er weiter, und die Abfrage geht
   * trotzdem hin. Kennt der Server den Drucker dann noch nicht, steht im Ergebnis
   * `problem: "unknown_printer"`; nach dem Abgleich kennt er ihn.
   * @throws CoreError not_found
   */
  probe(id: string): Promise<PrinterProbe>;

  /**
   * Erzeugt einen Kopplungscode für einen Raspberry Pi (`POST /api/pi/pairings`,
   * docs/sync-protokoll.md 11.8). `origin` ist `location.origin`; `printer_id` übernimmt einen
   * vorhandenen direkten Drucker. Code und fertiger Befehl stehen nur in dieser Antwort. Ein neuer
   * Code bricht ältere ab, auch wenn sich der Pi damit schon einrichtet. Braucht den Server.
   * @throws CoreError offline | invalid (Ursprung, Drucker) | not_configured (keine CA, kein Paket) | unauthorized
   */
  pair(input: PiPairingInput): Promise<PiPairing>;
  /**
   * Stand einer Kopplung (`GET /api/pi/pairings/{id}`), ohne Code und Befehl. Meldet sie "paired",
   * gleicht der Kern ab, sobald der Drucker hier noch fehlt (oder einmal je Kopplung): Er kommt wie
   * jeder Drucker über den Sync. Braucht den Server.
   * @throws CoreError offline | not_found | unauthorized
   */
  pairing(id: string): Promise<PiPairing>;
  /** Bricht eine wartende Kopplung ab (`DELETE`); eine unbekannte gilt als abgebrochen. Braucht den Server. */
  cancelPairing(id: string): Promise<void>;
}

/**
 * Seit 0.8.0: Antwort des Pi auf einen Auftrag für sein WLAN (`POST /v1/network`, nur am Pi).
 * - "accepted" (202): Der Pi hat den Auftrag abgelegt und führt ihn in wenigen Sekunden aus. Mit
 *   `network.switching` wechselt er das WLAN; danach erreicht ihn dieses Gerät nur in dem WLAN, in
 *   das er gewechselt ist. Das ist erwartet und kein Fehler. Ohne `switching` übernimmt er nur die
 *   Reichweite.
 * - "unchanged" (200): Es war nichts zu tun.
 * `network` ist der Stand, den der Pi mit der Antwort meldet.
 */
export interface PiNetworkResult {
  outcome: "accepted" | "unchanged";
  network: ServiceNetwork;
}

/**
 * Seit 0.8.0: warum ein Pi sein WLAN gerade nicht umschaltet (409 `network_conflict`,
 * `details.reason`): eigenes WLAN nicht eingerichtet, ein Wechsel läuft schon, oder es geht gerade
 * nicht (der Satz des Pi sagt, warum).
 *
 * Seit 0.9.0 nur beim Einrichten (`setUpNetwork`):
 * - "https_required": Das Passwort geht nur über https. Meist sagt das schon der Kern, ohne etwas zu senden.
 * - "own_active": Der Pi ist in seinem eigenen WLAN; ändern geht nur im Heim-WLAN.
 * - "takeover_unfinished": Auf dem Pi liegen Reste des eigenen WLANs aus 0.7; erst install.sh noch einmal.
 * - "setup_failed": nicht gespeichert, es gilt der alte Stand.
 * - "no_answer": Der Pi hat nicht rechtzeitig geantwortet. Ob gespeichert ist, zeigt `own_ssid` nach `probe`.
 */
export type PiNetworkConflict =
  | "not_set_up"
  | "switching"
  | "unavailable"
  | "https_required"
  | "own_active"
  | "takeover_unfinished"
  | "setup_failed"
  | "no_answer";

/** Seit 0.8.0: das WLAN eines Pi umschalten (docs/plan-0.8.md, Teil 4). Gehört zu `Core.printers`. */
export interface PiNetworkApi {
  /**
   * Schickt dem Pi eines direkten Druckers einen Auftrag für sein WLAN: wechseln (`mode`), die
   * Reichweite im eigenen WLAN (`power`), oder beides; was fehlt, bleibt. Der Auftrag geht wie ein
   * Druckauftrag direkt an den Pi (`text/plain`, das Token im Rumpf), über die Adresse, die sich
   * eben ausgewiesen hat. Den Server braucht das nicht, wohl aber den Pi. Wie `probe` darf der
   * Aufruf die Nachfrage des Browsers nach dem lokalen Netzwerk auslösen; die Oberfläche ruft ihn
   * deshalb nur auf eine Handlung des Anwenders hin.
   * @throws CoreError not_found (kein direkter Drucker)
   *   | invalid (weder `mode` noch `power`, oder 400 vom Pi; `message` sagt, was)
   *   | offline (der Pi ist von hier aus nicht benutzbar: `details.problem` ist der `PrinterProblem`,
   *     bei 401 "not_verified"; oder die Antwort ging verloren, dann "unreachable" mit `details.lost`:
   *     Ob der Pi den Auftrag bekommen hat, ist offen)
   *   | not_supported (404: ein Druckdienst vor 0.8.0, oder der Helfer fürs WLAN fehlt)
   *   | conflict (409 `network_conflict`: `details.reason` ist ein `PiNetworkConflict`, `message` der Satz des Pi)
   */
  network(id: string, request: ServiceNetworkRequest): Promise<PiNetworkResult>;
  /**
   * Seit 0.9.0: richtet das eigene WLAN des Pi ein, ändert oder entfernt es (`POST /v1/network/setup`). Umgeschaltet
   * wird dabei nicht. Was in `request` fehlt, bleibt; beim ersten Mal sind Name und Passwort Pflicht. Geht wie
   * `network` direkt an den Pi, aber nur über seine https-Adressen: Über http schickt der Kern das Passwort nie,
   * auch nicht als Ausweichweg. Er merkt es sich nicht und schreibt es in kein Log.
   * Der Pi antwortet erst, wenn gespeichert ist; das kann eine halbe Minute dauern (Zeitgrenze 40 Sekunden).
   * Liefert den neuen Stand.
   * @throws CoreError wie `network`, dazu
   *   | invalid (Name, Passwort, Kanal oder Land; `message` sagt, was; geprüft vor dem Senden)
   *   | not_supported (404: ein Druckdienst vor 0.9.0, oder der Helfer fürs WLAN fehlt)
   *   | conflict (`details.reason`: siehe `PiNetworkConflict`; "https_required" auch, wenn der Drucker keine
   *     https-Adresse hat)
   */
  setUpNetwork(id: string, request: ServiceNetworkSetup): Promise<ServiceNetwork>;
}

/**
 * So viele Tage vor dem Ablauf seines Zertifikats rät die App, einen Pi neu zu koppeln
 * (`PI_CERT_WARN_DAYS` in server/stowly/contract/api.py; das Zertifikat gilt `PI_CERT_DAYS`, 825).
 * Den Ablauf je Drucker nennt `SetupStatus.paired_printers`; seit 0.8.0 gilt zuerst, was der Pi
 * beim Prüfen selbst meldet (`ServiceHealth.certificate`), auch für ein eigenes Zertifikat.
 */
export const PI_CERT_WARN_DAYS = 60;

/** Was ein Zustellversuch gebracht hat. */
export interface PrintFlushReport {
  /** Etiketten, die bei einem Druckdienst angekommen sind (jetzt "queued" oder weiter). */
  delivered: number;
  /** Eigene Etiketten, die danach weiter ausstehen. */
  pending: number;
  /**
   * Je Drucker, bei dem es nicht geklappt hat, der Grund. `printer_id: null` steht für
   * Etiketten, denen kein Drucker zugeordnet ist. Die Kennung kann auch die eines gelöschten
   * Druckers sein (ein Etikett, das schon an ihn abgeschickt war; siehe `printers.remove`).
   */
  problems: { printer_id: string | null; problem: PrinterProblem | "no_printer"; message: string }[];
}

/** So viele Etiketten übergibt `print.handoff` höchstens auf einmal. */
export const MAX_HANDOFF_JOBS = 20;

/**
 * Was in `PrintJob.error` stehen kann (docs/etiketten.md, 4.1): die Codes des Druckers, die des
 * Druckdienstes und die der App selbst ("handoff": an die Seite des Druckdienstes übergeben;
 * "not_printed": der Anwender hat auf „Wurde gedruckt?" mit Nein geantwortet). Die Oberfläche
 * hat zu jedem einen Satz und zeigt einen unbekannten Code unverändert.
 */
export const PRINT_JOB_ERROR_CODES = [
  ...PRINTER_ERROR_CODES,
  "unknown_printer",
  "invalid_request",
  "render_failed",
  "cancelled",
  "interrupted",
  "handoff",
  "not_printed",
] as const;
export type PrintJobErrorCode = (typeof PRINT_JOB_ERROR_CODES)[number];

export interface PrintApi {
  /**
   * Fordert je Packung ein neues Etikett an (Nachdruck). Beim Einlagern macht das
   * `stock.store` selbst.
   * @throws CoreError not_found (Packung unbekannt, oder der Haushalt hat keinen Drucker)
   */
  requestPackageLabels(packageIds: string[], options?: { printer_id?: string | null }): Promise<PrintJob[]>;
  /** Fordert das QR-Etikett einer Zone an. @throws CoreError not_found (Zone unbekannt, kein Drucker) */
  requestZoneLabel(zoneId: string, options?: { printer_id?: string | null }): Promise<PrintJob>;
  /**
   * Neuer Versuch für ein Etikett in "failed", "unknown" oder "cancelled". Legt ein neues
   * Etikett an; das alte bleibt, wie es ist (ein Auftrag druckt nie zweimal).
   *
   * Auch für ein ausstehendes Etikett ("pending"), das ein **anderes** Gerät angefordert hat:
   * Dann wird das alte verworfen ("cancelled") und ein neues für dieses Gerät angelegt. Das
   * andere Gerät druckt es nicht mehr, sobald es abgeglichen hat; die Oberfläche sagt das dazu.
   * @throws CoreError not_found | invalid (Zustand passt nicht)
   */
  retry(jobId: string): Promise<PrintJob>;
  /**
   * Verwirft ein ausstehendes Etikett ("pending" oder "queued"), auch das eines anderen Geräts.
   * Ein eigenes Etikett, das schon beim Druckdienst wartet ("queued") oder dorthin abgeschickt
   * ist, wird zuerst dort verworfen: Druckt es inzwischen, scheitert der Aufruf mit "invalid" und
   * das Etikett zeigt den Zustand des Dienstes. Ist der Dienst nicht erreichbar, wird ein
   * ausstehendes trotzdem hier verworfen, ein wartendes nicht ("offline"), außer sein Drucker ist
   * gelöscht: Dann wird auch das wartende hier verworfen. Druckt der Dienst es später doch, ist
   * das kein doppelter Druck.
   * @throws CoreError not_found | invalid | offline
   */
  cancel(jobId: string): Promise<void>;
  /**
   * Antwort des Anwenders auf „Wurde das Etikett gedruckt?" bei einem Etikett in "unknown":
   * true setzt es auf "printed", false auf "failed" (dann bietet die Oberfläche `retry` an).
   */
  resolveUnknown(jobId: string, printed: boolean): Promise<void>;
  /**
   * Versucht jetzt, alle eigenen ausstehenden Etiketten zuzustellen, und fragt den Stand der
   * schon abgeschickten ab. Erfüllt sich, sobald jedes ausstehende Etikett eingereicht und jedes
   * schon abgeschickte einmal abgefragt ist, nicht erst beim Endzustand: Das Nachfragen läuft
   * danach im Hintergrund weiter, sein Ergebnis kommt über `data.printJobs`. Wirft nicht. Darf
   * die Nachfrage des Browsers nach dem lokalen Netzwerk auslösen (wie `printers.probe`).
   * Wartet die Anforderung eines Etiketts für einen Drucker am Server noch in der Outbox, gleicht
   * der Kern vorher ab: Ein Drucker am Server nimmt nur Etiketten an, die er schon kennt. Darauf
   * wartet er höchstens 10 Sekunden; dauert der Abgleich länger, läuft er weiter, und das
   * Zustellen beginnt trotzdem. Was der Server dann noch nicht kennt, bleibt ausstehend (zählt in
   * `pending`, ohne Eintrag in `problems`) und geht hinaus, sobald der Abgleich fertig ist.
   */
  flush(): Promise<PrintFlushReport>;
  /**
   * Vorschau eines Etiketts als PNG, gerendert vom Druckdienst des Servers. Braucht den Server.
   * `printer_id` rendert für genau diesen Drucker am Server; ohne Angabe (oder bei einem
   * direkten Drucker) für die Vorgabe: 62-mm-Rolle bei 300 dpi, 696 x 342 Pixel.
   * @throws CoreError offline | not_found | invalid (Vorlage lässt sich nicht rendern)
   */
  preview(
    subject: { kind: "package"; package_id: string } | { kind: "zone"; zone_id: string },
    options?: { printer_id?: string | null },
  ): Promise<Blob>;
  /**
   * Das Bild, das ein Drucker mit Bild-Treiber für dieses Etikett geschrieben hat (PNG).
   * Braucht den Druckdienst dieses Druckers.
   * @throws CoreError not_found (kein Bild-Treiber, oder noch nicht gedruckt) | offline
   */
  image(jobId: string): Promise<Blob>;
  /**
   * Notweg für einen direkten Drucker, den der Browser nicht ansprechen darf (iPhone ohne
   * gültiges Zertifikat): liefert die Adresse einer Seite des Druckdienstes, die die eigenen
   * ausstehenden Etiketten dieses Druckers selbst einreicht (docs/etiketten.md, 5.7), höchstens
   * `MAX_HANDOFF_JOBS` und nur die einer Art (die des ältesten: Packungen oder Zonen); für den
   * Rest ruft die Oberfläche noch einmal. Sie öffnet die Adresse in einem neuen Tab. Die
   * übergebenen Etiketten gelten danach als "unknown" mit `error: "handoff"`: Die App erfährt
   * den Ausgang nicht und fragt nach.
   * Übergeben werden nur Etiketten, die die App noch nie abgeschickt hat. Eines, das schon
   * hinausging (Antwort ausstehend), bleibt "pending" und wird auf dem normalen Weg geklärt:
   * Die Seite reichte es mit ihrer eigenen `boot_id` ein und druckte es nach einem Neustart des
   * Pi womöglich ein zweites Mal. Bleibt so nichts übrig, scheitert der Aufruf mit "not_found"
   * und einem Satz, der das sagt.
   * @throws CoreError not_found (Drucker unbekannt, oder nichts Eigenes steht aus) | invalid (kein direkter Drucker)
   */
  handoff(printerId: string): Promise<{ url: string; jobs: PrintJob[] }>;
}

// --------------------------------------------------------------------------------------
// Etiketten gestalten (seit 0.5.0; docs/plan-0.5.md, 1)
// --------------------------------------------------------------------------------------
//
// Die Gestaltung gilt für den ganzen Haushalt und liegt beim Server; er erzeugt daraus die
// Vorlagen, und der Sync verteilt sie wie bisher. Der Code wird erst beim ersten Aufruf geladen
// (src/core/labels.ts); scheitert das Laden, scheitert der Aufruf mit "offline".

/** Was die App aus den Vorlagen im Sync liest (docs/etiketten.md, 3.4): Format, Papier und `hash`. */
export interface LabelTemplatesInfo {
  /** Papier des Haushalts laut Vorlage (`media.id`, ohne Angabe "62"); null, solange keine da ist. */
  paper: string | null;
  /** Das höchste Format (`schema`) der Vorlagen; 1, solange keine da ist. */
  schema: number;
  /** `hash` der Vorlagen im Sync je Art; null, solange sie fehlt. */
  hashes: { package: string | null; zone: string | null };
}

export interface LabelsApi {
  /** `GET /api/labels/design`: Papier, beide Gestaltungen und der Papier-Katalog. Braucht den Server. @throws CoreError offline | unauthorized | not_supported */
  design(): Promise<LabelDesignState>;
  /**
   * `POST /api/labels/preview`: rendert ein Etikett, ohne etwas zu speichern. Braucht den Server.
   * Der Server rendert höchstens zwei zugleich; die Oberfläche fragt erst 300 ms nach der letzten Änderung.
   * @throws CoreError offline | invalid (passt so nicht; `message` ist der Satz des Servers) | rate_limited | unauthorized
   */
  preview(input: LabelPreviewInput): Promise<LabelPreview>;
  /**
   * `PUT /api/labels/design`: speichert Papier und beide Gestaltungen. Danach stößt der Kern einen
   * Abgleich an, der die neuen Vorlagen bringt (`templates().hashes` gleich `templates` der Antwort).
   * @throws CoreError offline | invalid (passt so nicht; `message` ist der Satz des Servers) | unauthorized
   */
  save(design: LabelDesign): Promise<LabelDesignState>;
  /** `DELETE /api/labels/design`: zurück zur Vorgabe; danach ein Abgleich wie bei `save`. @throws CoreError offline | unauthorized */
  reset(): Promise<LabelDesignState>;
  /** Was in den Vorlagen steht, die der Sync gebracht hat. Ohne Server. */
  templates(): Promise<LabelTemplatesInfo>;
}

// --------------------------------------------------------------------------------------
// Verwaltung: braucht den Server
// --------------------------------------------------------------------------------------

export interface DevicesApi {
  /**
   * Alle Geräte des Haushalts, auch gesperrte (`revoked_at`); das eigene mit `current: true`.
   * Braucht den Server. Hat ein anderes Gerät dieses hier umbenannt, gilt der neue Name
   * danach auch in `session.state`.
   */
  list(): Promise<Device[]>;
  /** Braucht den Server. Der neue Name des eigenen Geräts gilt sofort in `session.state`. */
  rename(id: string, name: string): Promise<Device>;
  /**
   * Sperrt das Token eines Geräts. Braucht den Server. Sperrt ein Gerät sich selbst, wechselt
   * es sofort nach `signed_out` mit Grund "revoked"; Daten und Outbox bleiben. Die Zugänge für
   * andere Programme, die das Gerät angelegt hat (`ReadToken.created_by_id`), gelten weiter.
   */
  revoke(id: string): Promise<void>;
}

/**
 * Zugänge für andere Programme (seit 0.8.0; docs/plan-0.8.md, Teil 6): ein Schlüssel, der nur lesen
 * darf, nur unter `/api/read/v1/` und je Art nur dort. Mit `api` liest ein Programm (Homepage, Home
 * Assistant, Node-RED) `GET /api/read/v1/expiring` und schickt den Schlüssel als
 * `Authorization: Bearer`; mit `calendar` ist der Schlüssel Teil der Adresse eines Kalender-Abos.
 *
 * Den Schlüssel gibt es nur in der Antwort auf `create`, nie wieder; der Server speichert nur seinen
 * Hash. Höchstens `LIMITS.read_tokens` gültige Zugänge. Ein Server vor 0.8.0 kennt keine: Dort
 * scheitert jeder Aufruf mit "not_supported". Alles braucht den Server; gespeichert wird hier nichts.
 */
export interface ReadTokensApi {
  /**
   * `GET /api/read-tokens`: die gültigen Zugänge, neueste zuerst, und die Höchstzahl (`limit`).
   * `created_by` ist der heutige Name des Geräts, das ihn angelegt hat.
   * @throws CoreError offline | unauthorized | not_supported (Server vor 0.8.0)
   */
  list(): Promise<ReadTokenList>;
  /**
   * `POST /api/read-tokens`: legt einen Zugang an. Der Name wird an den Rändern gekürzt; leer, länger als
   * `LIMITS.read_token_name` oder eine unbekannte Art scheitert ohne Anfrage (`checkReadTokenCreate`).
   * Die Antwort trägt den Schlüssel (`secret`) und wo er gilt (`path`, ohne Ursprung).
   * @throws CoreError invalid | conflict (schon `LIMITS.read_tokens`; `details.limit`) | offline | unauthorized
   *   | not_supported (Server vor 0.8.0)
   */
  create(input: ReadTokenCreate): Promise<ReadTokenCreated>;
  /**
   * `DELETE /api/read-tokens/{id}`: Der Zugang gilt sofort nicht mehr.
   * @throws CoreError not_found (gibt es nicht mehr) | offline | unauthorized
   */
  remove(id: string): Promise<void>;
}

/** Die Sätze der Zugänge für andere Programme, gleich in Kern und Attrappe (seit 0.8.0). */
export const READ_TOKEN_TEXTS = {
  /** Ein Server vor 0.8.0 kennt sie nicht (er antwortet 404 wie auf jeden unbekannten Aufruf). */
  unsupported: "Das braucht Stowly 0.8.0 am Server. Der Server hier ist älter und kennt noch keine Zugänge für andere Programme.",
  /** Beim Löschen: schon gelöscht, auch von einem anderen Gerät. */
  gone: "Diesen Zugang gibt es nicht mehr.",
} as const;

/** Die Höchstzahl als Satz, wie die Antwort 409 sie nennt (`details.limit`). */
export function readTokensFull(limit: number): string {
  return `Es gibt schon ${String(limit)} Zugänge für andere Programme. Bitte erst einen löschen.`;
}

// --------------------------------------------------------------------------------------
// Die App selbst
// --------------------------------------------------------------------------------------

export interface AppState {
  /** Version der Web-App. */
  version: string;
  /**
   * false über http://<LAN-IP>: Dort verweigert der Browser Kamera, Offline-Betrieb und
   * Installation. Die Oberfläche weist darauf hin und blendet das Scannen aus.
   */
  secure_context: boolean;
  /** Die App läuft installiert vom Home-Bildschirm. */
  installed: boolean;
  /** Der Browser bietet die Installation an (`promptInstall`), Android und Desktop. */
  can_install: boolean;
  /**
   * "ios": iPhone oder iPad im Browser, nicht installiert. Dort gibt es keine Aufforderung;
   * die Oberfläche zeigt die Anleitung („Teilen", dann „Zum Home-Bildschirm"). Sonst null.
   */
  manual_install: "ios" | null;
  /** Eine neue Version ist geladen und wartet auf `applyUpdate`. */
  update_ready: boolean;
  /**
   * Dieser Tab kann nicht weiterarbeiten, bis er neu geladen ist: Ein anderer Tab läuft schon
   * mit einer neueren Version und hat die lokale Datenbank übernommen (`versionchange`).
   * Schreibaufrufe scheitern solange mit "not_supported". Die Oberfläche zeigt das als Sperre
   * mit einem Knopf für `applyUpdate`.
   */
  update_required: boolean;
  /** Der Browser hat zugesagt, die lokalen Daten nicht zu löschen; null = unbekannt. */
  storage_persistent: boolean | null;
}

export interface AppApi {
  readonly state: Live<AppState>;
  /**
   * Wechselt auf die neue Version: aktiviert den wartenden Service Worker und lädt die App
   * neu. Ohne wartende Version lädt der Aufruf nur neu, wenn `update_required` gilt.
   */
  applyUpdate(): Promise<void>;
  /** Zeigt den Installationsdialog des Browsers; true, wenn angenommen. Ohne `can_install`: false. */
  promptInstall(): Promise<boolean>;
  /**
   * Bittet den Browser, die lokalen Daten dauerhaft zu behalten (`navigator.storage.persist`),
   * und liefert die Antwort; sie steht danach auch in `state.storage_persistent`. Der Kern
   * fragt nach der Anmeldung von selbst einmal; dies ist der Knopf für „noch einmal".
   */
  requestPersistence(): Promise<boolean>;
}

// --------------------------------------------------------------------------------------

export interface Core {
  readonly session: SessionApi;
  readonly sync: SyncApi;
  readonly data: DataApi;
  readonly stock: StockApi;
  readonly products: ProductsApi;
  readonly zones: ZonesApi;
  readonly settings: SettingsApi;
  readonly prefs: PrefsApi;
  /** Seit 0.8.0 mit dem WLAN des Pi (`PiNetworkApi`). */
  readonly printers: PrintersApi & PiNetworkApi;
  readonly print: PrintApi;
  readonly devices: DevicesApi;
  /** Zugänge für andere Programme (seit 0.8.0): nur lesen, unter `/api/read/v1/`. Braucht den Server. */
  readonly readTokens: ReadTokensApi;
  /** Die verschlüsselte Sicherung im Ordner des Servers (Stufe B). Braucht den Server. */
  readonly backup: BackupApi;
  readonly app: AppApi;
  /** Einkaufsliste (Stufe 2); lesen über `data.shoppingItems`. */
  readonly shopping: ShoppingApi;
  /** Hinweise auf Rückrufe ausblenden (seit 0.9.0); lesen über `data.recalls`. */
  readonly recalls: RecallsApi;
  /** Push auf diesem Gerät (Stufe 2). */
  readonly push: PushApi;
  /** Statistik (Stufe 2). Braucht den Server. */
  readonly stats: StatsApi;
  /** Zustand von Sicherung, Home Assistant, Push und Updates (Stufe 2). Braucht den Server. */
  readonly integrations: IntegrationsApi;
  /** Updates über GitHub suchen und anfordern. Braucht den Server. */
  readonly update: UpdateApi;
  /** Stand der Einrichtung und HTTPS (Einrichtung, Stufe A). Braucht den Server. */
  readonly setup: SetupApi;
  /** Push-Kontakt, Schalter für Updates und die Sicherung (Einrichtung, Stufen A und B). Braucht den Server. */
  readonly serverConfig: ServerConfigApi;
  /** Eine Sicherung zurückspielen (Stufe B). Braucht den Server. */
  readonly restore: RestoreApi;
  /** Home Assistant und Bring! aus der App (Stufe B). Braucht den Server. */
  readonly haConfig: HaConfigApi;
  /** Etiketten gestalten (seit 0.5.0). Braucht den Server, außer `templates`. */
  readonly labels: LabelsApi;
  /** KI-Vorschläge für „Was koche ich?" (seit 0.6.0): Schlüssel, Modell, Aufträge. Braucht den Server. */
  readonly ai: AiApi;
}
