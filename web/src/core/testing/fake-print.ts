/**
 * Der Druckdienst `stowly_print`, nachgebaut im Arbeitsspeicher (docs/etiketten.md, Abschnitt 5).
 *
 * Gegenstelle für die Tests des Zustellens und für das Ausprobieren im Browser. Es gibt ihn in
 * zwei Ausprägungen, wie den echten:
 *
 *   am Pi      eigenständig unter einer eigenen Adresse; lesende Aufrufe offen, schreibende mit
 *              dem Token des Druckers (im JSON-Rumpf oder als `Authorization: Bearer`); der
 *              Auftragsspeicher stirbt mit dem Neustart, und jeder Start hat eine neue `boot_id`.
 *   am Server  unter `/print` (src/core/testing/fake-server.ts hängt ihn ein): jeder Aufruf mit
 *              Geräte-Token; Drucker sind die des Datenbestands unter ihrer `Printer.id`; nur
 *              bekannte, ausstehende Etiketten werden angenommen; Zustand von Etikett und
 *              Drucker schreibt der Dienst selbst in den Datenbestand; die `boot_id` bleibt.
 *
 * MASSGEBLICH IST DER VERTRAG, NICHT DIESE NACHBILDUNG. In der Integration von Runde 2 ist sie
 * gegen den echten Dienst (`stowly_print`) gehalten und in der Reihenfolge der Prüfungen, im
 * Umgang mit unbekannten Schlüsseln und mit `wait` angeglichen worden; der echte Kern läuft
 * zusätzlich gegen den echten Dienst (web/e2e/delivery.e2e.test.ts). Was sie nicht kann oder
 * anders macht:
 *
 * - Es wird nichts gerendert. „Rendern" gelingt, wenn die Vorlage ein Objekt mit einem Format ist,
 *   das der Dienst kann (`schema` 1 bis 3; mit `templateSchemas: null` wie ein Druckdienst vor
 *   0.5.0 nur 1, mit `version: "0.7.1"` 1 und 2), ab Format 2 ein Papier des Katalogs nennt und die
 *   Daten Zeichenketten sind; sonst `render_failed`. Die Mindestgröße der Module, Schriften und Maße prüft sie nicht. Bilder sind
 *   ein weißes Feld mit Rahmen in der Größe des Papiers (fake-labels.ts): bei `/v1/render` so, wie
 *   man es liest, beim Bild-Treiber quer × längs.
 * - Die eingelegte Rolle (`loaded`) gibt der Test je Drucker vor. Nennt die Abfrage ein Papier
 *   (`media`), meldet ein Drucker mit anderer Rolle `media_mismatch`; ein Auftrag für ein anderes
 *   Papier scheitert beim Drucken mit `media_mismatch`.
 * - `png` (fertiges Bild als Notausgang) wird angenommen, aber nicht auf Inhalt und Größe geprüft.
 * - Gedruckt wird sofort beim Einreichen und der Reihe nach, außer der Test hält den Drucker
 *   an (`pause`, `hangNext`). `wait` wartet deshalb nur mit `realWait` wirklich.
 * - Reihenfolge der Prüfungen beim Einreichen wie im echten Dienst (docs/etiketten.md, 5.3):
 *   Token, Form der Nutzlast und `wait`, `expect_boot_id`, bekannte Kennung, am Server das
 *   Etikett, Drucker, volle Warteschlange, Rendern. Unbekannte Schlüssel übergeht sie.
 * - Am Server schreibt sie ein beim Dienst verworfenes Etikett als `cancelled` fort (so meldet es
 *   das Gerät auch) und ein unterbrochenes als `unknown` mit `interrupted`, wie der echte Server.
 * - Der Auftragsspeicher am Server lebt hier ebenfalls nur im Arbeitsspeicher; `restart` bildet
 *   nach, was die Datei des echten Dienstes über einen Neustart rettet.
 * - Ein bekannter Pfad mit falscher Methode ist hier 404, beim echten Dienst 405.
 * - CORS, die Vorabanfrage (`OPTIONS`) und Local Network Access gehören zum Transport und zum
 *   Browser, nicht hierher (siehe `createFakeNetwork` in fake-api.ts).
 * - Die Seite `/p` (Notweg) ist nur ein Platzhalter.
 * - Seit 0.8.0 meldet der Dienst am Pi sein Zertifikat (`certificate`) und sein WLAN (`network`),
 *   und `POST /v1/network` schaltet um. Den Wechsel selbst führt die Nachbildung erst auf
 *   `finishSwitch` aus (mit `realWait` nach drei Sekunden). Dass der Pi danach aus dem WLAN des
 *   Geräts verschwindet, gehört zum Netz: Dafür setzt der Test seine Adressen auf nicht erreichbar.
 *   Ein Dienst vor 0.8.0 (`version`) und der Dienst am Server melden beides nicht und kennen
 *   `/v1/network` nicht (404).
 * - Seit 0.9.0 richtet `POST /v1/network/setup` das eigene WLAN ein, ändert oder entfernt es, nur über
 *   https (`FakeRequestData.https`). Vor 0.9.0 fehlt `can_set_up`, und der Pfad ist 404. Auf den Helfer
 *   des echten Pi wartet hier niemand: Was bei ihm schiefgehen kann, stellt der Test ein (`setupFailure`).
 *
 * Ohne DOM und ohne Node: läuft in den Tests (jsdom) und im Entwicklungsserver.
 */
import type {
  DriverStatus,
  HostHealth,
  Printer,
  PrintJob,
  PrintJobState,
  ServiceCertificate,
  ServiceHealth,
  ServiceJob,
  ServiceJobState,
  ServiceNetwork,
  ServiceNetworkSetup,
  ServicePaper,
  ServicePrinter,
} from "@/contract/api.gen";
import type { PiNetworkConflict } from "@/contract/core";
import { isUuid, newUuid } from "@/contract/ids";

import { fakePaper, framePng, imageSize, isRotated } from "./fake-labels";
import type { FakeRequestData, FakeResponseData } from "./fake-server";

/** Die Nachbildung ist ein Druckdienst 0.9.0: Format 1 bis 3, Zertifikat, WLAN umschalten und einrichten. */
export const FAKE_PRINT_VERSION = "0.9.0";
export const FAKE_PRINT_TOKEN = "pi-token-0123456789";
/** Die Formate der Vorlage, die die Nachbildung rendert, wie ein Druckdienst ab 0.8.0. */
export const FAKE_TEMPLATE_SCHEMAS: readonly number[] = [1, 2, 3];
/** Der Name des eigenen WLANs der Nachbildung am Pi. */
export const FAKE_OWN_SSID = "Stowly-Keller";
/** Das WLAN der Nachbildung am Pi: im Heim-WLAN, das eigene ist eingerichtet. */
export const FAKE_NETWORK: ServiceNetwork = {
  mode: "home",
  address: "192.168.1.20",
  own_ssid: FAKE_OWN_SSID,
  power: "normal",
  switching: false,
  persistent: true,
  error: null,
  can_set_up: true,
};
/** Das Zertifikat der Nachbildung am Pi: eines von Stowly, wie nach dem Koppeln. */
export const FAKE_CERTIFICATE: ServiceCertificate = { origin: "stowly", issuer: "Stowly CA", not_after: "2029-03-13T12:00:00Z" };
/** Ein Pi mit Druckdienst 0.7.1: Format 1 und 2, weder Zertifikat noch WLAN, kein `/v1/network`. */
export const FAKE_PI_0_7: Readonly<FakePrintOptions> = { version: "0.7.1" };
/** Seit 0.9.0: ein Pi mit Druckdienst 0.8.0. Er schaltet sein WLAN um, richtet aber keines ein. */
export const FAKE_PI_0_8: Readonly<FakePrintOptions> = { version: "0.8.0" };

/** Wie lange der Wechsel des WLANs mit `realWait` dauert. */
const SWITCH_MS = 3_000;

/** Ist die Version eines Druckdienstes älter als (Haupt, Neben)? Eine unlesbare gilt als neu. */
function olderThan(version: string, major: number, minor: number): boolean {
  const match = /^(\d+)\.(\d+)/.exec(version);
  if (!match) {
    return false;
  }
  const [have, sub] = [Number(match[1]), Number(match[2])];
  return have !== major ? have < major : sub < minor;
}

/** Die Formate, die ein Druckdienst dieser Version rendert; null vor 0.5.0 (ohne Angabe, nur Format 1). */
function schemasOf(version: string): readonly number[] | null {
  if (olderThan(version, 0, 5)) {
    return null;
  }
  return olderThan(version, 0, 8) ? [1, 2] : FAKE_TEMPLATE_SCHEMAS;
}

export interface FakeServicePrinter {
  name: string;
  /** "image" bestätigt den Druck ("printed") und hebt das Bild auf; alles andere überträgt nur ("sent"), außer `confirms` ist gesetzt. */
  driver?: string;
  model?: string | null;
  confirms?: boolean;
  status?: Partial<DriverStatus>;
  /** Die eingelegte Rolle (`ServicePrinter.loaded`); fehlt = unbekannt. */
  loaded?: ServicePaper | null;
}

/** Was der Dienst am Server vom Datenbestand braucht (docs/etiketten.md, 5.8). */
export interface FakePrintBackend {
  /** Gilt das Geräte-Token dieser Anfrage? */
  authorized(headers: Record<string, string | undefined>): boolean;
  /** Alle nicht gelöschten Drucker am Server. */
  printers(): Printer[];
  job(id: string): PrintJob | undefined;
  /** Schreibt den Zustand eines Etiketts fort, als hätte ein Gerät im selben Moment gemeldet. */
  writeJob(id: string, state: PrintJobState, printerId: string, bootId: string, error: string | null): void;
  /** Schreibt den zuletzt gesehenen Zustand eines Druckers fort. */
  writeStatus(printerId: string, bootId: string, status: DriverStatus): void;
}

export interface FakePrintOptions {
  now?: () => Date;
  /** Token des Dienstes am Pi. */
  token?: string;
  /** Drucker des Dienstes am Pi in fester Reihenfolge; der erste ist der Standarddrucker. */
  printers?: FakeServicePrinter[];
  /** Zustand des Rechners; null am Server. */
  host?: HostHealth | null;
  /** Der Dienst läuft im Server: mit Geräte-Token und Datenbestand. */
  backend?: FakePrintBackend;
  /** true: `wait` wartet wirklich, und ein Druck dauert `printMs` (für den Entwicklungsserver). */
  realWait?: boolean;
  /** Dauer eines Drucks in Millisekunden mit `realWait`. Vorgabe 800. */
  printMs?: number;
  /**
   * Die Formate der Vorlage, die der Dienst rendert (`template_schemas`). null: ein Druckdienst vor
   * 0.5.0, der die Angabe nicht kennt und nur Format 1 rendert (und keine Rolle meldet). Vorgabe:
   * nach `version`, also [1, 2, 3].
   */
  templateSchemas?: readonly number[] | null;
  /**
   * Seit 0.8.0: die Version des Druckdienstes. Vorgabe `FAKE_PRINT_VERSION`, mit `templateSchemas: null` "0.4.0".
   * Vor 0.8.0 meldet er weder Zertifikat noch WLAN und kennt `/v1/network` nicht (`FAKE_PI_0_7`), vor 0.9.0
   * richtet er kein WLAN ein (`FAKE_PI_0_8`).
   */
  version?: string;
  /** Seit 0.8.0: das Zertifikat am Pi; null: HTTPS ist aus. Vorgabe `FAKE_CERTIFICATE`. */
  certificate?: ServiceCertificate | null;
  /**
   * Seit 0.8.0: das WLAN am Pi; null: Er kann nicht umschalten (der Helfer fehlt), `/v1/network`
   * ist 404. Vorgabe `FAKE_NETWORK`.
   */
  network?: ServiceNetwork | null;
}

/** Papier eines Auftrags laut Vorlage; ohne Angabe (Format 1 der mitgelieferten Vorlagen) die 62-mm-Endlosrolle. */
interface JobPaper {
  id: string;
  length: number | null;
  /** Seit 0.8.0 (Format 3): Die Leserichtung liegt gegen die Lage, die das Papier vorgibt. */
  turned?: boolean;
}

interface StoredJob {
  id: string;
  state: ServiceJobState;
  /** Name des Druckers im Dienst. */
  printer: string;
  error: { code: string; message: string } | null;
  /** Der Inhalt, an dem eine Wiederholung erkannt wird (`content_hash`). */
  hash: string;
  data: Record<string, string> | null;
  /** Hat der Bild-Treiber ein Bild geschrieben? */
  image: boolean;
  /** Papier laut Vorlage; null bei einem fertigen Bild (`png`). */
  paper: JobPaper | null;
}

/** Was der Dienst gedruckt hat: ein Eintrag je Druck. Steht eine Kennung zweimal hier, wurde doppelt gedruckt. */
export interface FakePrint {
  id: string;
  printer: string;
  data: Record<string, string> | null;
}

const DEFAULT_STATUS: DriverStatus = { reachable: true, ready: true, media_detected: true, errors: [] };

const ERROR_TEXTS: Record<string, string> = {
  invalid_request: "Die Nutzlast verletzt den Vertrag.",
  unauthorized: "Das Token fehlt oder ist falsch.",
  not_found: "Diesen Auftrag gibt es nicht.",
  unknown_printer: "Diesen Drucker hat der Dienst nicht.",
  job_conflict: "Dieselbe Kennung mit anderem Inhalt.",
  boot_mismatch: "Der Dienst läuft in einem neuen Lauf.",
  not_cancellable: "Der Auftrag wartet nicht mehr.",
  not_pending: "Das Etikett ist verworfen oder schon erledigt.",
  render_failed: "Vorlage oder Daten lassen sich nicht rendern.",
  queue_full: "Zu viele wartende Aufträge.",
};

function json(status: number, body: unknown): FakeResponseData {
  return { status, headers: { "content-type": "application/json", "cache-control": "no-store" }, body: JSON.stringify(body) };
}

function failure(status: number, code: string, details: Record<string, unknown> | null = null): FakeResponseData {
  return json(status, { error: { code, message: ERROR_TEXTS[code] ?? code, details } });
}

/** Seit 0.8.0: 409 `network_conflict` mit dem Grund und dem Satz des Pi. */
function networkConflict(reason: PiNetworkConflict, message: string): FakeResponseData {
  return json(409, { error: { code: "network_conflict", message, details: { reason } } });
}

const SWITCHING = "Der Pi wechselt gerade das WLAN.";
/** Die Sätze des Pi, wenn der Helfer das eigene WLAN nicht einrichtet (`setupFailure`). */
const SETUP_CONFLICTS = {
  takeover_unfinished: "Am Pi liegen noch Reste des eigenen WLANs aus 0.7.x.",
  setup_failed: "Der Pi konnte die Angaben nicht speichern.",
  no_answer: "Der Pi hat nicht rechtzeitig geantwortet.",
} as const;

/** Ein Auftrag an `/v1/network/setup`, geprüft wie am Pi (`check_network_setup`); null = `invalid_request`. */
function parseNetworkSetup(body: unknown): ServiceNetworkSetup | null {
  if (!isRecord(body)) {
    return null;
  }
  const { ssid = null, password = null, channel = null, country = null, remove = null } = body;
  if (remove !== null && typeof remove !== "boolean") {
    return null;
  }
  if (remove) {
    return { remove };
  }
  const matches = (value: unknown, pattern: RegExp) => value === null || (typeof value === "string" && pattern.test(value));
  const valid =
    (ssid !== null || password !== null || channel !== null || country !== null) &&
    matches(ssid, /^[\x20-\x7e]{1,32}$/) &&
    matches(password, /^[\x20-\x7e]{8,63}$/) &&
    matches(country, /^[A-Z]{2}$/) &&
    (channel === null || (typeof channel === "number" && Number.isInteger(channel) && channel >= 1 && channel <= 13));
  return valid ? ({ ssid, password, channel, country } as ServiceNetworkSetup) : null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Das Papier einer Vorlage, wenn die Nachbildung sie „rendern" kann: ein Format aus `schemas`,
 * bei Format 2 ein Papier des Katalogs. null = `render_failed`.
 */
function templatePaper(template: Record<string, unknown>, schemas: readonly number[]): JobPaper | null {
  const schema = template.schema;
  if (typeof schema !== "number" || !schemas.includes(schema)) {
    return null;
  }
  const media = isRecord(template.media) ? template.media : {};
  const id = typeof media.id === "string" ? media.id : null;
  const length = typeof media.length_mm === "number" ? media.length_mm : null;
  if (schema === 1) {
    // Format 1: Ein Druckdienst vor 0.5.0 übergeht `id`; ohne Angabe gilt die 62-mm-Endlosrolle.
    return { id: "62", length: length ?? 29 };
  }
  // Ab Format 2 (Format 3 dreht nur, seit 0.8.0) nennt die Vorlage ein Papier des Katalogs.
  const paper = id === null ? undefined : fakePaper(id);
  if (id === null || !paper) {
    return null;
  }
  // Format 3 dreht frei: gedreht ist, was gegen die Lage des Papiers liegt (docs/etiketten.md, 3.4).
  return schema === 3 ? { id, length, turned: (template.rotate === 90) !== isRotated(paper, length) } : { id, length };
}

/** Ein Bild in der Größe des Papiers: `reading` wie man es liest (Vorschau), sonst quer × längs (Bild-Treiber). */
function png(paper: JobPaper | null, reading: boolean): FakeResponseData {
  const known = fakePaper(paper?.id ?? "62");
  const size = known ? imageSize(known, paper?.length ?? 29, reading, paper?.turned === true) : { width: 696, height: 342 };
  return { status: 200, headers: { "content-type": "image/png", "cache-control": "no-store" }, body: framePng(size.width, size.height) };
}

/** Passt eine eingelegte Rolle zu einem Papier des Katalogs? Ohne Kennung der Rolle über Art und Breite. */
function fits(loaded: ServicePaper, paperId: string): boolean {
  if (loaded.id !== null) {
    return loaded.id === paperId;
  }
  const paper = fakePaper(paperId);
  return paper !== undefined && paper.kind === loaded.kind && Math.abs(paper.width_mm - loaded.width_mm) <= 1;
}

/** JSON mit sortierten Schlüsseln: dieselbe Nutzlast ergibt denselben Text. */
function canonical(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map(canonical).join(",")}]`;
  }
  if (isRecord(value)) {
    return `{${Object.keys(value)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`)
      .join(",")}}`;
  }
  return JSON.stringify(value ?? null);
}

async function hmacHex(key: string, message: string): Promise<string> {
  const encoder = new TextEncoder();
  const imported = await crypto.subtle.importKey("raw", encoder.encode(key), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const signature = new Uint8Array(await crypto.subtle.sign("HMAC", imported, encoder.encode(message)));
  return Array.from(signature, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

interface ParsedRequest {
  printer: string | null;
  template: Record<string, unknown> | null;
  data: Record<string, string> | null;
  png: string | null;
  copies: number;
  cut: boolean;
  expectBootId: string | null;
}

/** Prüft die Nutzlast eines Auftrags (wie `JobRequest.from_dict`: unbekannte Schlüssel zählen nicht); null = verletzt den Vertrag. */
function parseJobRequest(body: unknown): ParsedRequest | null {
  if (!isRecord(body)) {
    return null;
  }
  const printer = body.printer ?? null;
  const template = body.template ?? null;
  const data = body.data ?? null;
  const image = body.png ?? null;
  const copies = body.copies ?? 1;
  const cut = body.cut ?? true;
  const expect = body.expect_boot_id ?? null;
  if (printer !== null && (typeof printer !== "string" || printer === "")) {
    return null;
  }
  if (expect !== null && typeof expect !== "string") {
    return null;
  }
  if (typeof copies !== "number" || !Number.isInteger(copies) || copies < 1 || copies > 20 || typeof cut !== "boolean") {
    return null;
  }
  if (image !== null) {
    // Entweder Vorlage und Daten oder ein fertiges Bild.
    if (typeof image !== "string" || image === "" || template !== null || data !== null) {
      return null;
    }
    return { printer, template: null, data: null, png: image, copies, cut, expectBootId: expect };
  }
  if (!isRecord(template) || !isRecord(data) || Object.values(data).some((value) => typeof value !== "string")) {
    return null;
  }
  return { printer, template, data: data as Record<string, string>, png: null, copies, cut, expectBootId: expect };
}

export class FakePrintService {
  /** Kennung dieses Laufs. */
  bootId = newUuid();
  readonly token: string;
  /** Was gedruckt wurde, in der Reihenfolge des Drucks. */
  readonly prints: FakePrint[] = [];
  /** Alle Anfragen, die den Dienst erreicht haben. */
  readonly requests: FakeRequestData[] = [];
  /** Mehr wartende Aufträge nimmt der Dienst nicht an. */
  queueLimit = 100;
  /** true: Schreibende Aufrufe scheitern mit 401, als passte das Token nicht mehr. */
  refuseWrites = false;
  /** Zustand des Rechners in `/v1/health`. */
  host: HostHealth | null;

  /** Die Formate, die der Dienst rendert; null = ein Druckdienst vor 0.5.0 (nur Format 1, ohne Angabe). */
  templateSchemas: readonly number[] | null;
  /** Seit 0.8.0: die Version, die `/v1/health` meldet. Davor kein Zertifikat, kein WLAN. */
  version: string;
  /** Seit 0.8.0: das Zertifikat am Pi (null: HTTPS aus). */
  certificate: ServiceCertificate | null;
  /** Seit 0.8.0: das WLAN am Pi (null: kann nicht umschalten). */
  network: ServiceNetwork | null;
  /**
   * Seit 0.8.0: Der Pi schaltet gerade nicht um und sagt warum (409 `network_conflict` mit `reason`
   * "unavailable"). null: Er schaltet um, wenn nichts anderes dagegen spricht.
   */
  networkUnavailable: string | null = null;
  /** Seit 0.8.0: Bleibt der nächste Wechsel über einen Neustart (false: Schreibschutz, gilt bis zum Ausschalten)? */
  networkPersistent = true;
  /** Seit 0.8.0: die Aufträge an `/v1/network`, wie der Pi sie angenommen hat (ohne Token). */
  readonly networkOrders: { mode: ServiceNetwork["mode"] | null; power: ServiceNetwork["power"] | null }[] = [];
  /** Das WLAN, in das der laufende Wechsel führt. */
  private switchTo: ServiceNetwork["mode"] | null = null;
  /**
   * Seit 0.9.0: Woran der Helfer beim Einrichten scheitert; null = an nichts. "no_answer": Er speichert, antwortet
   * aber nicht rechtzeitig. "unavailable" steht mit seinem Satz in `networkUnavailable`.
   */
  setupFailure: keyof typeof SETUP_CONFLICTS | null = null;
  /** Seit 0.9.0: was der Pi zum eigenen WLAN gespeichert hat; der Name steht in `network.own_ssid`. */
  ownWifi = { password: "Kellerregal-2026", channel: 6, country: "DE" };

  private readonly now: () => Date;
  private readonly backend: FakePrintBackend | null;
  private readonly realWait: boolean;
  private readonly printMs: number;
  private piPrinters: FakeServicePrinter[];
  private readonly statusOverrides = new Map<string, Partial<DriverStatus>>();
  private jobs = new Map<string, StoredJob>();
  private queue: string[] = [];
  private paused = false;
  private hangs = 0;
  private hanging: string | null = null;
  private failures: string[] = [];
  private interrupts = 0;
  private startedAt: number;
  private readonly statusWritten = new Map<string, { at: number; text: string }>();
  private listeners: (() => void)[] = [];
  private working = false;

  constructor(options: FakePrintOptions = {}) {
    this.now = options.now ?? (() => new Date());
    this.token = options.token ?? FAKE_PRINT_TOKEN;
    this.backend = options.backend ?? null;
    this.realWait = options.realWait ?? false;
    this.printMs = options.printMs ?? 800;
    this.version = options.version ?? (options.templateSchemas === null ? "0.4.0" : FAKE_PRINT_VERSION);
    this.templateSchemas = options.templateSchemas === undefined ? schemasOf(this.version) : options.templateSchemas;
    this.certificate = options.certificate === undefined ? { ...FAKE_CERTIFICATE } : options.certificate;
    this.network = options.network === undefined ? { ...FAKE_NETWORK } : options.network;
    this.piPrinters = options.printers ?? [{ name: "brother", driver: "brother_ql", model: "QL-820NWB", confirms: true }];
    this.host = options.host === undefined ? (this.backend ? null : { uptime_s: 120, temperature_c: 48.5, throttled: false, undervoltage: null, storage_errors: 0, storage_read_only: false, overlay_used_pct: 2, memory_available_mb: 300 }) : options.host;
    this.startedAt = this.now().getTime();
  }

  // ---------------------------------------------------------------- Steuerung für Tests

  /** Kennungen der gedruckten Aufträge in der Reihenfolge des Drucks. */
  get printed(): string[] {
    return this.prints.map((print) => print.id);
  }

  /** Der Auftrag, wie ihn der Dienst gerade führt. */
  job(id: string): { state: ServiceJobState; error: string | null } | undefined {
    const job = this.jobs.get(id);
    return job ? { state: job.state, error: job.error?.code ?? null } : undefined;
  }

  /** Der Drucker nimmt Aufträge an, druckt aber nicht: Sie warten ("queued"). */
  pause(): void {
    this.paused = true;
  }

  /** Der nächste Druck (oder so viele) bleibt hängen: Der Auftrag steht auf "printing", bis `resume`. */
  hangNext(count = 1): void {
    this.hangs += count;
  }

  /** Der Drucker arbeitet wieder: Ein hängender Druck wird fertig, wartende Aufträge folgen. */
  resume(): void {
    this.paused = false;
    const hanging = this.hanging;
    this.hanging = null;
    if (hanging) {
      this.finish(hanging);
    }
    this.work();
  }

  /** Der nächste Druck (oder so viele) scheitert sicher mit diesem Code des Druckers. */
  failNext(code: string, count = 1): void {
    for (let index = 0; index < count; index += 1) {
      this.failures.push(code);
    }
  }

  /** Beim nächsten Druck reißt die Verbindung zum Drucker mittendrin ab: Der Auftrag wird "unknown". */
  interruptNext(count = 1): void {
    this.interrupts += count;
  }

  /** Setzt den Zustand eines Druckers, wie ihn `/v1/health` meldet. */
  setStatus(printer: string, status: Partial<DriverStatus>): void {
    this.statusOverrides.set(printer, status);
  }

  /** Ersetzt die Drucker des Dienstes am Pi. */
  setPrinters(printers: FakeServicePrinter[]): void {
    this.piPrinters = printers;
  }

  /**
   * Seit 0.8.0: Der laufende Wechsel des WLANs ist durch. Mit `error` misslang er: Der Pi bleibt,
   * wo er war, und meldet den Grund (der Rückfall des echten Helfers). Ohne laufenden Wechsel nichts.
   */
  finishSwitch(error: string | null = null): void {
    const network = this.network;
    const target = this.switchTo;
    if (!network || target === null) {
      return;
    }
    this.switchTo = null;
    this.network = error === null ? { ...network, mode: target, switching: false, persistent: this.networkPersistent, error: null } : { ...network, switching: false, error };
  }

  /**
   * Der Dienst startet neu. Am Pi ist danach alles vergessen und die `boot_id` neu. Am Server
   * bleiben `boot_id` und wartende Aufträge; einer, der gerade druckte, ist "unknown" (5.4).
   */
  restart(): void {
    this.startedAt = this.now().getTime();
    this.paused = false;
    this.hangs = 0;
    const hanging = this.hanging;
    this.hanging = null;
    if (!this.backend) {
      this.bootId = newUuid();
      this.jobs = new Map();
      this.queue = [];
      this.changed();
      return;
    }
    if (hanging) {
      this.settle(hanging, "unknown", "interrupted");
    }
    this.work();
  }

  // ---------------------------------------------------------------- Drucker

  /**
   * Die Drucker mit Zustand. `media`: das Papier, mit dem die Abfrage die eingelegte Rolle
   * vergleicht (seit 0.5.0); passt sie nicht, meldet der Drucker `media_mismatch`.
   */
  private printers(media: string | null = null): ServicePrinter[] {
    const configured: FakeServicePrinter[] = this.backend
      ? this.backend.printers().map((printer) => ({
          name: printer.id,
          driver: printer.server?.driver ?? "image",
          model: printer.server?.model ?? null,
          confirms: printer.server?.driver === "image" || !(printer.server?.address ?? "").startsWith("tcp://"),
        }))
      : this.piPrinters;
    const current = this.templateSchemas !== null;
    return configured.map((printer) => {
      const driver = printer.driver ?? "brother_ql";
      const confirms = printer.confirms ?? driver === "image";
      let status: DriverStatus = { ...DEFAULT_STATUS, ...printer.status, ...this.statusOverrides.get(printer.name) };
      const loaded = printer.loaded ?? null;
      if (current && media !== null && fakePaper(media) && loaded && status.reachable && !fits(loaded, media) && !status.errors.includes("media_mismatch")) {
        status = { ...status, ready: false, errors: [...status.errors, "media_mismatch"] };
      }
      const described: ServicePrinter = {
        name: printer.name,
        driver,
        model: printer.model ?? null,
        capabilities: { dpi: 300, media: { width_mm: 62, length_mm: null, printable_px: 696 }, cutter: true, colors: ["black"], status_query: true, confirms_print: confirms },
        status,
      };
      // Ein Druckdienst vor 0.5.0 kennt die eingelegte Rolle nicht.
      return current ? { ...described, loaded } : described;
    });
  }

  /** Am Server: den zuletzt gesehenen Zustand der Drucker fortschreiben, höchstens einmal je Minute, außer er ändert sich. */
  private writeStatuses(only?: string): void {
    if (!this.backend) {
      return;
    }
    const nowMs = this.now().getTime();
    for (const printer of this.printers()) {
      if (only !== undefined && printer.name !== only) {
        continue;
      }
      const text = canonical(printer.status);
      const last = this.statusWritten.get(printer.name);
      if (last && last.text === text && Math.abs(nowMs - last.at) < 60_000) {
        continue;
      }
      this.statusWritten.set(printer.name, { at: nowMs, text });
      this.backend.writeStatus(printer.name, this.bootId, printer.status);
    }
  }

  // ---------------------------------------------------------------- Aufträge

  private describe(job: StoredJob): ServiceJob {
    const position = job.state === "queued" ? this.queue.indexOf(job.id) : -1;
    return { id: job.id, state: job.state, printer: job.printer, boot_id: this.bootId, error: job.error, position: position === -1 ? null : position };
  }

  private changed(): void {
    for (const listener of this.listeners.splice(0)) {
      listener();
    }
  }

  private settle(id: string, state: ServiceJobState, error: string | null): void {
    const job = this.jobs.get(id);
    if (!job) {
      return;
    }
    job.state = state;
    job.error = error === null ? null : { code: error, message: error };
    if (this.backend) {
      // Der Server schreibt den Zustand des Etiketts selbst fort (5.8).
      this.backend.writeJob(id, state, job.printer, this.bootId, error);
      this.writeStatuses(job.printer);
    }
    this.changed();
  }

  /** Bringt einen Druck zu Ende, mit dem Ausgang, den der Test vorgibt. */
  private finish(id: string): void {
    const job = this.jobs.get(id);
    if (!job) {
      return;
    }
    if (this.interrupts > 0) {
      this.interrupts -= 1;
      this.settle(id, "unknown", "interrupted");
      return;
    }
    const printer = this.printers().find((candidate) => candidate.name === job.printer);
    const forced = this.failures.shift();
    // Vor dem Druck vergleicht der Treiber die eingelegte Rolle mit dem Papier des Auftrags.
    const mismatch = printer?.loaded && job.paper && !fits(printer.loaded, job.paper.id) ? "media_mismatch" : undefined;
    const failed = forced ?? (printer ? (printer.status.errors[0] ?? (printer.status.reachable ? mismatch : "offline")) : "config");
    if (failed !== undefined) {
      this.settle(id, "failed", failed);
      return;
    }
    this.prints.push({ id, printer: job.printer, data: job.data });
    job.image = printer?.driver === "image";
    this.settle(id, printer?.capabilities.confirms_print ? "printed" : "sent", null);
  }

  /** Arbeitet die Warteschlange ab: der Reihe nach, einer zur Zeit. */
  private work(): void {
    if (this.working) {
      return;
    }
    this.working = true;
    try {
      while (!this.paused && this.hanging === null && this.queue.length > 0) {
        const id = this.queue.shift() as string;
        const job = this.jobs.get(id);
        if (!job) {
          continue;
        }
        job.state = "printing";
        if (this.backend) {
          this.backend.writeJob(id, "printing", job.printer, this.bootId, null);
        }
        if (this.hangs > 0) {
          this.hangs -= 1;
          this.hanging = id;
          this.changed();
          return;
        }
        if (this.realWait) {
          // Im Entwicklungsserver dauert ein Druck, damit man "queued" und "printing" sieht.
          this.hanging = id;
          this.changed();
          setTimeout(() => {
            if (this.hanging === id) {
              this.hanging = null;
              this.finish(id);
              this.work();
            }
          }, this.printMs);
          return;
        }
        this.finish(id);
      }
    } finally {
      this.working = false;
    }
  }

  /** Wartet (nur mit `realWait`) bis zu `seconds` auf einen Endzustand des Auftrags. */
  private async wait(id: string, seconds: number): Promise<void> {
    if (!this.realWait || seconds <= 0) {
      return;
    }
    const deadline = Date.now() + seconds * 1_000;
    for (;;) {
      const job = this.jobs.get(id);
      if (!job || (job.state !== "queued" && job.state !== "printing")) {
        return;
      }
      const left = deadline - Date.now();
      if (left <= 0) {
        return;
      }
      await new Promise<void>((resolve) => {
        const timer = setTimeout(resolve, left);
        this.listeners.push(() => {
          clearTimeout(timer);
          resolve();
        });
      });
    }
  }

  private submit(id: string, request: ParsedRequest): FakeResponseData | StoredJob {
    if (request.expectBootId !== null && request.expectBootId !== this.bootId) {
      return failure(409, "boot_mismatch", { boot_id: this.bootId });
    }
    const hash = canonical({ printer: request.printer, template: request.template, data: request.data, png: request.png, copies: request.copies, cut: request.cut });
    const known = this.jobs.get(id);
    if (known) {
      // Derselbe Auftrag noch einmal: nicht drucken, den vorhandenen Zustand liefern (5.4).
      return known.hash === hash ? known : failure(409, "job_conflict");
    }
    if (this.backend) {
      // Nur bekannte Etiketten, und nur ausstehende (5.8).
      const label = this.backend.job(id);
      if (!label) {
        return failure(404, "not_found");
      }
      if (label.state !== "pending") {
        return failure(409, "not_pending");
      }
    }
    const printers = this.printers();
    // Am Pi ist der erste Drucker der Standarddrucker; der Dienst im Server hat keinen.
    const printer = request.printer === null ? (this.backend ? undefined : printers[0]) : printers.find((candidate) => candidate.name === request.printer);
    if (!printer) {
      return failure(404, "unknown_printer");
    }
    if (this.queue.length >= this.queueLimit) {
      return failure(503, "queue_full");
    }
    const paper = request.template === null ? null : templatePaper(request.template, this.templateSchemas ?? [1]);
    if (request.png === null && paper === null) {
      return failure(422, "render_failed");
    }
    const job: StoredJob = { id, state: "queued", printer: printer.name, error: null, hash, data: request.data, image: false, paper };
    this.jobs.set(id, job);
    this.queue.push(id);
    if (this.backend) {
      this.backend.writeJob(id, "queued", job.printer, this.bootId, null);
    }
    this.work();
    return job;
  }

  // ---------------------------------------------------------------- Die Schnittstelle

  /** Darf diese Anfrage schreiben? Am Pi mit dem Token des Druckers, im Rumpf oder im Kopf. */
  private mayWrite(request: FakeRequestData, body: unknown): boolean {
    if (this.refuseWrites) {
      return false;
    }
    if (this.backend) {
      return true;
    }
    const header = request.headers.authorization ?? "";
    const given = isRecord(body) && typeof body.token === "string" ? body.token : header.startsWith("Bearer ") ? header.slice(7) : "";
    return given === this.token;
  }

  /**
   * Seit 0.8.0: `POST /v1/network` wie am Pi (docs/plan-0.8.md, Teil 4). Am Server, vor 0.8.0 und
   * ohne Helfer 404; dann das Token (401), die Nutzlast (400), was dagegen spricht (409), und am Ende
   * 200 (nichts zu tun) oder 202 (abgelegt; `switching` nur bei einem Wechsel des Modus).
   */
  private switchNetwork(request: FakeRequestData, body: unknown): FakeResponseData {
    if (this.backend || olderThan(this.version, 0, 8) || !this.network) {
      return failure(404, "not_found");
    }
    if (!this.mayWrite(request, body)) {
      return failure(401, "unauthorized");
    }
    const mode = isRecord(body) ? (body.mode ?? null) : undefined;
    const power = isRecord(body) ? (body.power ?? null) : undefined;
    const modeValid = mode === null || mode === "home" || mode === "own";
    const powerValid = power === null || power === "normal" || power === "medium" || power === "low";
    if (!isRecord(body) || !modeValid || !powerValid || (mode === null && power === null)) {
      return failure(400, "invalid_request");
    }
    // Die Reihenfolge des echten Pi (print/stowly_print/network.py): ein Auftrag, den der Helfer seit einer
    // Minute nicht abgeholt hat (unavailable; der Pi verwirft ihn dabei, das bildet die Attrappe nicht nach),
    // ein laufender Wechsel, ein nicht eingerichtetes eigenes WLAN, nichts zu tun, und erst beim Ablegen ein
    // Helfer, der nicht kann.
    const network = this.network;
    if (network.switching) {
      return networkConflict("switching", SWITCHING);
    }
    const switches = mode !== null && mode !== network.mode;
    const powers = power !== null && power !== network.power;
    if (switches && mode === "own" && network.own_ssid === null) {
      return networkConflict("not_set_up", "Das eigene WLAN ist nicht eingerichtet.");
    }
    if (!switches && !powers) {
      return json(200, this.describeNetwork(network));
    }
    if (this.networkUnavailable !== null) {
      return networkConflict("unavailable", this.networkUnavailable);
    }
    this.networkOrders.push({ mode, power });
    // Die Reichweite gilt sofort (im Heim-WLAN bleibt sie gespeichert); den Modus wechselt der Helfer.
    this.network = { ...network, power: power ?? network.power, switching: switches, error: null };
    if (switches) {
      this.switchTo = mode;
      if (this.realWait) {
        setTimeout(() => this.finishSwitch(), SWITCH_MS);
      }
    }
    return json(202, this.describeNetwork(this.network));
  }

  /** Das WLAN, wie es dieser Dienst nennt: `can_set_up` kennt er erst ab 0.9.0. */
  private describeNetwork(network: ServiceNetwork): ServiceNetwork {
    const { can_set_up: canSetUp, ...known } = network;
    return olderThan(this.version, 0, 9) ? known : { ...known, can_set_up: canSetUp };
  }

  /**
   * Seit 0.9.0: `POST /v1/network/setup` in der Reihenfolge des echten Pi. Ohne Helfer und vor 0.9.0 404, über http
   * 409, beides noch vor Token und Rumpf; dann das Token (401), die Angaben (400), was dagegen spricht (409), und am
   * Ende 200 mit dem neuen Stand. Was im Auftrag fehlt, bleibt.
   */
  private setUpNetwork(request: FakeRequestData): FakeResponseData {
    const network = this.network;
    if (this.backend || olderThan(this.version, 0, 9) || !network) {
      return failure(404, "not_found");
    }
    if (request.https !== true) {
      return networkConflict("https_required", "Das eigene WLAN lässt sich nur über https einrichten.");
    }
    let body: unknown;
    try {
      body = JSON.parse(request.body);
    } catch {
      body = undefined;
    }
    if (!this.mayWrite(request, body)) {
      return failure(401, "unauthorized");
    }
    const order = parseNetworkSetup(body);
    const first = network.own_ssid === null;
    if (!order || (first && !order.remove && (!order.ssid || !order.password))) {
      return failure(400, "invalid_request");
    }
    if (network.switching) {
      return networkConflict("switching", SWITCHING);
    }
    if (network.mode === "own") {
      // Ein eigenes WLAN, das ohne Einrichtung läuft, stammt aus 0.7.
      return first ? networkConflict("takeover_unfinished", SETUP_CONFLICTS.takeover_unfinished) : networkConflict("own_active", "Der Pi ist gerade in seinem eigenen WLAN.");
    }
    if (order.remove && first) {
      return json(200, this.describeNetwork(network));
    }
    if (this.networkUnavailable !== null) {
      return networkConflict("unavailable", this.networkUnavailable);
    }
    if (this.setupFailure === "takeover_unfinished" || this.setupFailure === "setup_failed") {
      return networkConflict(this.setupFailure, SETUP_CONFLICTS[this.setupFailure]);
    }
    if (!order.remove) {
      const kept = first ? { password: "", channel: 6, country: "DE" } : this.ownWifi;
      this.ownWifi = { password: order.password ?? kept.password, channel: order.channel ?? kept.channel, country: order.country ?? kept.country };
    }
    this.network = { ...network, own_ssid: order.remove ? null : (order.ssid ?? network.own_ssid), error: null };
    if (this.setupFailure === "no_answer") {
      return networkConflict("no_answer", SETUP_CONFLICTS.no_answer);
    }
    return json(200, this.describeNetwork(this.network));
  }

  /** Beantwortet einen Aufruf. `request.path` ist der Pfad unterhalb der Basis, z. B. "/v1/health". */
  async handle(request: FakeRequestData): Promise<FakeResponseData> {
    this.requests.push(request);
    const { method, path } = request;
    const query = new URLSearchParams(request.query ?? "");
    // Am Server braucht jeder Aufruf das Geräte-Token, auch die lesenden (5.8).
    if (this.backend && !this.backend.authorized(request.headers)) {
      return failure(401, "unauthorized");
    }
    if (method === "POST" && path === "/v1/network/setup") {
      return this.setUpNetwork(request);
    }
    let body: unknown;
    if (request.body !== "") {
      try {
        // Der Dienst liest den Rumpf immer als JSON, gleich welcher Content-Type gesetzt ist (5.2).
        body = JSON.parse(request.body);
      } catch {
        return failure(400, "invalid_request");
      }
    }
    // `wait`: 0 bis 30 Sekunden, Vorgabe 0; anderes ist wie beim echten Dienst `invalid_request`.
    const waitRaw = query.get("wait");
    const waitS = waitRaw === null || waitRaw === "" ? 0 : Number(waitRaw);
    const waitValid = Number.isFinite(waitS) && waitS >= 0 && waitS <= 30;

    if (method === "GET" && path === "/v1/health") {
      const nonce = query.get("nonce");
      if (nonce !== null && !/^[A-Za-z0-9_-]{16,64}$/.test(nonce)) {
        return failure(400, "invalid_request");
      }
      this.writeStatuses();
      const health: ServiceHealth = {
        app: "stowly-print",
        version: this.version,
        protocol: 1,
        boot_id: this.bootId,
        uptime_s: Math.max(0, (this.now().getTime() - this.startedAt) / 1_000),
        // Am Server entfällt der Nachweis: Dort bürgt die Verbindung selbst (5.5).
        proof: nonce === null || this.backend ? null : await hmacHex(this.token, nonce),
        host: this.host,
        printers: this.printers(query.get("media")),
      };
      if (this.templateSchemas !== null) {
        // Ein Druckdienst vor 0.5.0 kennt die Angabe nicht.
        health.template_schemas = [...this.templateSchemas];
      }
      if (!this.backend && !olderThan(this.version, 0, 8)) {
        // Seit 0.8.0, nur am Pi. Ein älterer Druckdienst kennt die Felder nicht.
        health.certificate = this.certificate === null ? null : { ...this.certificate };
        health.network = this.network === null ? null : this.describeNetwork(this.network);
      }
      return json(200, health);
    }
    if (method === "POST" && path === "/v1/network") {
      return this.switchNetwork(request, body);
    }
    if (method === "GET" && path === "/v1/printers") {
      return json(200, { printers: this.printers() });
    }
    if (method === "GET" && path === "/p" && !this.backend) {
      return { status: 200, headers: { "content-type": "text/html; charset=utf-8" }, body: "<!doctype html><title>Stowly-Druckdienst (Nachbildung)</title><p>Platzhalter für die Seite des Druckdienstes.</p>" };
    }
    if (method === "POST" && path === "/v1/render") {
      if (!this.mayWrite(request, body)) {
        return failure(401, "unauthorized");
      }
      if (!isRecord(body) || !isRecord(body.template) || !isRecord(body.data)) {
        return failure(400, "invalid_request");
      }
      const wanted = body.printer ?? null;
      if (wanted !== null && !this.printers().some((printer) => printer.name === wanted)) {
        return failure(404, "unknown_printer");
      }
      const paper = templatePaper(body.template, this.templateSchemas ?? [1]);
      if (paper === null || Object.values(body.data).some((value) => typeof value !== "string")) {
        return failure(422, "render_failed");
      }
      return png(paper, true);
    }

    const match = /^\/v1\/jobs\/([^/]+)(\/cancel|\/image)?$/.exec(path);
    if (!match) {
      return failure(404, "not_found");
    }
    const id = decodeURIComponent(match[1] ?? "");
    const suffix = match[2] ?? "";

    if (suffix === "/image" && method === "GET") {
      const job = this.jobs.get(id);
      // Nur beim Bild-Treiber, und erst, wenn gedruckt ist.
      return job?.image ? png(job.paper, false) : failure(404, "not_found");
    }
    if (suffix === "" && method === "GET") {
      if (!waitValid) {
        return failure(400, "invalid_request");
      }
      await this.wait(id, waitS);
      const job = this.jobs.get(id);
      return job ? json(200, this.describe(job)) : failure(404, "not_found");
    }
    if ((suffix === "/cancel" && method === "POST") || (suffix === "" && method === "DELETE")) {
      if (!this.mayWrite(request, body)) {
        return failure(401, "unauthorized");
      }
      const job = this.jobs.get(id);
      if (!job) {
        return failure(404, "not_found");
      }
      if (job.state === "failed" && job.error?.code === "cancelled") {
        return json(200, this.describe(job));
      }
      if (job.state !== "queued") {
        return failure(409, "not_cancellable");
      }
      // Verworfene Aufträge bleiben bekannt, damit eine verspätete Wiederholung nicht doch noch druckt.
      this.queue = this.queue.filter((candidate) => candidate !== id);
      this.settle(id, "failed", "cancelled");
      return json(200, this.describe(job));
    }
    if (suffix === "" && (method === "POST" || method === "PUT")) {
      if (!this.mayWrite(request, body)) {
        return failure(401, "unauthorized");
      }
      const parsed = isUuid(id) && waitValid ? parseJobRequest(body) : null;
      if (!parsed) {
        return failure(400, "invalid_request");
      }
      const known = this.jobs.has(id);
      const result = this.submit(id, parsed);
      if ("status" in result) {
        return result;
      }
      await this.wait(id, waitS);
      return json(known ? 200 : 201, this.describe(this.jobs.get(id) ?? result));
    }
    return failure(404, "not_found");
  }
}
