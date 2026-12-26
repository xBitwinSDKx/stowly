/**
 * Drucker und Etiketten: die reine Logik und alle Sätze dazu, ohne React.
 *
 * - Zustand eines Druckers und des Rechners (Pi) in Worten, mit dem, was auffällt
 * - zu jedem Grund, aus dem ein Druckdienst nicht benutzbar ist, ein Satz mit dem nächsten Schritt
 * - Zustände und Fehler der Etiketten
 * - welcher Drucker am Ende druckt (dieselbe Regel wie im Kern: `printerIdForJob`)
 * - wann das Zertifikat eines gekoppelten Pi bald abläuft
 * - seit 0.8.0: Zertifikat und WLAN des Pi, wie er sie beim Prüfen meldet, und die Sätze zum Umschalten
 * - seit 0.9.0: die eigene Verbindung dieses Geräts zu einem Drucker, in einer Zeile
 *
 * Was der Rahmen der App braucht (offene Etiketten, `viewJob`), steht in jobs.ts: So bleiben diese
 * Sätze aus dem Hauptpaket. Von dort kommen hier nur Typen; zur Laufzeit hängt model.ts nicht an
 * jobs.ts, sonst bekäme jobs.ts beim Bauen einen eigenen Teil neben dem Hauptpaket. Das Urteil nach
 * „Verbindung prüfen" und der Rat je Fehler stehen in verdict.ts.
 */
import {
  formatDate,
  PI_CERT_WARN_DAYS,
  printerIdForJob,
  toLocalDate,
  type DriverStatus,
  type HostHealth,
  type HouseholdSettings,
  type Printer,
  type PrinterContact,
  type PrinterErrorCode,
  type PrinterProblem,
  type PrinterStatus,
  type PrintFlushReport,
  type PrintJob,
  type PrintJobErrorCode,
  type PrintJobState,
  type ServiceCertificate,
  type ServiceNetwork,
  type ServiceNetworkMode,
  type ServiceRadioPower,
  type Zone,
} from "@/contract";
import { plural, timeAgo } from "@/ui";

import type { JobView, PrintData } from "./jobs";

export type { JobGroup, JobView, PrintData } from "./jobs";

// --------------------------------------------------------------------------------------
// Schwellen: ab wann etwas am Rechner auffällt
// --------------------------------------------------------------------------------------

/** Ab hier gilt der Pi als warm, ab `HOT` als heiß (dort beginnt er zu drosseln). */
export const TEMPERATURE_WARM_C = 70;
export const TEMPERATURE_HOT_C = 80;
/** Belegung des Overlays (Schreibschicht über der schreibgeschützten SD-Karte) in Prozent. */
export const OVERLAY_HIGH_PCT = 80;
export const OVERLAY_FULL_PCT = 95;
/** Freier Arbeitsspeicher in MB, unter dem es eng wird. */
export const MEMORY_LOW_MB = 50;
/** Nach so vielen Tagen ohne Kontakt gilt der gezeigte Zustand als alt: kein Fehler, aber sichtbar. */
export const STALE_AFTER_DAYS = 1;

export type FactTone = "ok" | "neutral" | "warn" | "danger";

/** Eine Angabe zum Zustand: „Temperatur · 81 °C", mit der Farbe, in der sie steht. */
export interface Fact {
  key: string;
  label: string;
  value: string;
  tone: FactTone;
}

// --------------------------------------------------------------------------------------
// Fehler des Druckers und der Etiketten
// --------------------------------------------------------------------------------------

const PRINTER_ERROR_TEXTS: Record<PrinterErrorCode, string> = {
  no_media: "Es sind keine Etiketten eingelegt.",
  media_mismatch: "Die eingelegte Rolle passt nicht zum Papier des Haushalts.",
  cover_open: "Die Klappe des Druckers ist offen.",
  cutter_jam: "Das Schneidwerk klemmt.",
  overheated: "Der Drucker ist überhitzt und braucht eine Pause.",
  busy: "Der Drucker ist gerade beschäftigt.",
  offline: "Der Drucker ist aus oder nicht verbunden.",
  config: "Die Angaben zum Drucker passen nicht zum Treiber (Modell, Adresse oder Rolle).",
  unknown: "Der Drucker meldet einen Fehler, den er nicht näher benennt.",
};

/** Der Satz zu einem Fehler aus `DriverStatus.errors`; ein unbekannter Code bleibt, wie er ist. */
export function printerErrorText(code: string): string {
  return Object.hasOwn(PRINTER_ERROR_TEXTS, code) ? PRINTER_ERROR_TEXTS[code as PrinterErrorCode] : code;
}

const JOB_ERROR_TEXTS: Record<PrintJobErrorCode, string> = {
  ...PRINTER_ERROR_TEXTS,
  unknown_printer: "Der Druckdienst kennt diesen Drucker nicht.",
  invalid_request: "Der Druckdienst hat den Auftrag als fehlerhaft abgelehnt.",
  render_failed: "Das Etikett ließ sich nicht aufbereiten (Vorlage oder Daten).",
  cancelled: "Der Auftrag wurde am Drucker verworfen.",
  interrupted: "Der Druck wurde mittendrin unterbrochen.",
  handoff: "An die Seite des Druckers übergeben; die App kennt den Ausgang nicht.",
  not_printed: "Auf Nachfrage als nicht gedruckt vermerkt.",
};

/** Der Satz zu `PrintJob.error`; ein unbekannter Code bleibt, wie er ist. */
export function jobErrorText(code: string): string {
  return Object.hasOwn(JOB_ERROR_TEXTS, code) ? JOB_ERROR_TEXTS[code as PrintJobErrorCode] : code;
}

export type JobTone = "neutral" | "info" | "warn" | "danger" | "success";

/** Zustand eines Etiketts als Wort und Farbe. */
export const JOB_STATES: Record<PrintJobState, { label: string; tone: JobTone }> = {
  pending: { label: "ausstehend", tone: "warn" },
  queued: { label: "wartet am Drucker", tone: "info" },
  printing: { label: "wird gedruckt", tone: "info" },
  printed: { label: "gedruckt", tone: "success" },
  sent: { label: "gesendet", tone: "success" },
  failed: { label: "fehlgeschlagen", tone: "danger" },
  unknown: { label: "unklar", tone: "warn" },
  cancelled: { label: "verworfen", tone: "neutral" },
};

// --------------------------------------------------------------------------------------
// Warum ein Druckdienst nicht benutzbar ist
// --------------------------------------------------------------------------------------

/** Die Gründe aus `printers.probe` und `print.flush`. */
export type DeliveryProblem = PrinterProblem | "no_printer";

export interface ProblemText {
  /** Was los ist. */
  title: string;
  /** Was zu tun ist. */
  advice: string;
}

/** Seit 0.8.0: was die Oberfläche über den Pi und das Papier sonst noch weiß; alles freiwillig. */
export interface ProblemContext {
  /**
   * Das Zertifikat, das der Pi in dieser Sitzung zuletzt gemeldet hat (`reportedCertificate`):
   * Bei einem eigenen nennt der Rat die CA, die es ausgestellt hat, statt der von Stowly.
   */
  certificate?: ServiceCertificate | null;
  /**
   * Das eigene Zertifikat hat der Pi vor dem letzten Koppeln gemeldet (`ownBeforePairing`): Ob es blieb
   * oder `cert --stowly` es ersetzt hat, ist offen. Der Rat nennt dann beide CAs.
   */
  beforePairing?: boolean;
  /** Das höchste Format der Vorlagen des Haushalts: Ab Format 3 nennt „zu alt“, was fehlt. */
  schema?: number;
}

/**
 * Wem dieses Gerät für die https-Adresse des Pi vertrauen muss, im Dativ und bereit für ein
 * folgendes Verb (der Nebensatz endet mit Komma).
 */
function trustedCa({ certificate, beforePairing = false }: ProblemContext): string {
  if (certificate?.origin !== "own") {
    return "der CA von Stowly";
  }
  const issuer = certificate.issuer ? ` (${certificate.issuer})` : "";
  return beforePairing
    ? `der CA von Stowly oder, blieb beim Koppeln das eigene Zertifikat, der CA, die es ausgestellt hat${issuer},`
    : `der CA, die das Zertifikat des Pi ausgestellt hat${issuer},`;
}

/**
 * Der Satz zu einem Grund, mit dem nächsten Schritt.
 * @param origin   Adresse dieser App (`location.origin`), für den Eintrag in der Konfiguration des Pi
 * @param fallback Satz des Kerns, falls er einen Grund nennt, den die Oberfläche noch nicht kennt
 * @param context  seit 0.8.0: Zertifikat des Pi und Format der Vorlagen, soweit bekannt
 */
export function problemText(
  problem: DeliveryProblem,
  printer: Pick<Printer, "connection"> | undefined,
  origin: string,
  fallback?: string | null,
  context: ProblemContext = {},
): ProblemText {
  switch (problem) {
    default:
      return { title: fallback || "Der Druckdienst ist gerade nicht benutzbar.", advice: "Bitte später noch einmal versuchen." };
    case "offline":
      return {
        title: "Der Server ist nicht erreichbar.",
        advice: "Dieser Drucker hängt am Server. Sobald der Server wieder erreichbar ist, werden die ausstehenden Etiketten gedruckt.",
      };
    case "unavailable":
      return {
        title: "Der Druckdienst des Servers läuft nicht.",
        advice:
          "Der Server ist erreichbar, kann aber gerade nicht drucken; den Grund nennt sein Log. Die ausstehenden Etiketten bleiben stehen und werden gedruckt, sobald der Druckdienst wieder läuft.",
      };
    case "unreachable":
      return {
        title: "Der Druckdienst antwortet auf keiner Adresse.",
        advice: `Ist dieses Gerät im WLAN des Pi, und ist der Pi eingeschaltet? Für die HTTPS-Adresse muss dieses Gerät außerdem ${trustedCa(context)} vertrauen.`,
      };
    case "certificate":
      return {
        title: "Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.",
        advice:
          context.certificate?.origin === "own"
            ? `Dieses Gerät muss ${trustedCa(context)} vertrauen: ihr Zertifikat auf diesem Gerät installieren und ihm vertrauen. Dann noch einmal prüfen.`
            : "Dieses Gerät muss der CA von Stowly vertrauen: ihr Zertifikat laden, installieren und ihm vertrauen, wie beim Einrichten unter „Sichere Verbindung“. Dann noch einmal prüfen.",
      };
    case "mixed_content":
      return {
        title: "Der Browser sperrt die http-Adresse des Pi.",
        advice:
          "Stowly läuft hier über HTTPS, und daraus lässt dieser Browser keine Anfrage an eine http-Adresse zu. Direkt drucken geht so nur über eine https-Adresse des Pi: Fehlt sie unter „Bearbeiten“, den Pi neu koppeln.",
      };
    case "permission":
      return {
        title: "Der Browser hat den Zugriff auf das lokale Netzwerk abgelehnt.",
        advice: "In den Einstellungen des Browsers für diese Seite den Zugriff auf Geräte im lokalen Netzwerk erlauben, dann noch einmal prüfen.",
      };
    case "blocked":
      return {
        title: "Der Druckdienst antwortet, lässt diese App aber nicht zu.",
        advice: `In der Konfiguration des Pi fehlt die Adresse dieser App als erlaubter Ursprung: ${origin}`,
      };
    case "not_verified":
      return {
        title: "Die Gegenstelle hat sich nicht als Druckdienst von Stowly ausgewiesen.",
        advice: "Das Token dieses Druckers prüfen: Es muss dem Token in der Konfiguration des Pi gleichen.",
      };
    case "unknown_printer":
      return printer?.connection === "server"
        ? { title: "Der Server kennt diesen Drucker nicht.", advice: "Einmal abgleichen und noch einmal prüfen; bleibt es dabei, den Drucker neu anlegen." }
        : {
            title: "Der Druckdienst kennt keinen Drucker mit diesem Namen.",
            advice: "Den „Namen des Druckers im Dienst“ prüfen. Ein leeres Feld nimmt den Standarddrucker des Pi.",
          };
    case "insecure_context":
      return {
        title: "Direktdruck geht nur über die HTTPS-Adresse.",
        advice: "Stowly über seine HTTPS-Adresse öffnen. Über eine http-Adresse lässt der Browser nur den Druck über den Server zu.",
      };
    case "outdated":
      return {
        title: (context.schema ?? 2) >= 3 ? "Der Druckdienst kann noch keine gedrehten Etiketten." : "Der Druckdienst ist zu alt für das Papier des Haushalts.",
        advice:
          "Den Pi neu koppeln: „Raspberry Pi koppeln“, dann „Vorhandenen Drucker übernehmen“. Das spielt den neuen Druckdienst ein; Token und Drucker bleiben. Bis dahin bleiben die Etiketten ausstehend, falsch gedruckt wird nichts.",
      };
    case "no_printer":
      return {
        title: "Dem Etikett ist kein Drucker zugeordnet.",
        advice: "Einen Standarddrucker wählen oder der Zone einen Drucker zuordnen.",
      };
  }
}

/**
 * Bei diesen Gründen hilft bei einem direkten Drucker der Notweg über die Seite des Druckdienstes:
 * Die Seite des Pi öffnet der Browser als eigenen Tab, für den keine dieser Sperren gilt.
 */
export function handoffHelps(problem: DeliveryProblem | null | undefined): boolean {
  return problem === "unreachable" || problem === "permission" || problem === "insecure_context" || problem === "certificate" || problem === "mixed_content";
}

/** Was ein Zustellversuch gebracht hat, in einem Satz. */
export function flushSummary(report: Pick<PrintFlushReport, "delivered" | "pending">): string {
  if (report.delivered === 0 && report.pending === 0) {
    return "Es stand kein eigenes Etikett aus.";
  }
  const parts: string[] = [];
  if (report.delivered > 0) {
    parts.push(`${plural(report.delivered, "Etikett ist", "Etiketten sind")} beim Drucker angekommen`);
  }
  if (report.pending > 0) {
    parts.push(`${plural(report.pending, "Etikett steht", "Etiketten stehen")} weiter aus`);
  }
  return `${parts.join(", ")}.`;
}

// --------------------------------------------------------------------------------------
// Zustand eines Druckers
// --------------------------------------------------------------------------------------

/**
 * - "never": noch nie gesehen
 * - "ok": zuletzt war alles in Ordnung
 * - "attention": etwas fällt auf (warm, Overlay füllt sich)
 * - "trouble": so druckt er nicht, oder der Rechner zeigt ernste Anzeichen
 */
export type HealthLevel = "never" | "ok" | "attention" | "trouble";

export interface PrinterHealth {
  level: HealthLevel;
  /** Das Urteil in zwei, drei Worten, für das Abzeichen. */
  summary: string;
  /** Wann zuletzt gesehen; null = nie. */
  observedAt: string | null;
  /** Der Zeitpunkt liegt länger als `STALE_AFTER_DAYS` zurück: kein Fehler, aber der gezeigte Zustand ist alt, und `summary` beginnt mit „zuletzt“. */
  stale: boolean;
  /** Verbunden, bereit, Etiketten. Was sich nicht feststellen lässt, steht neutral da. */
  facts: Fact[];
  /** Fehler des Druckers als Sätze. */
  errors: string[];
  /** Der Rechner (Pi); leer bei Druckern am Server. */
  host: Fact[];
}

function worse(a: HealthLevel, b: HealthLevel): HealthLevel {
  const order: HealthLevel[] = ["never", "ok", "attention", "trouble"];
  return order.indexOf(b) > order.indexOf(a) ? b : a;
}

/** Laufzeit in Worten: „seit 12 Tagen", „seit 3 Stunden". */
export function uptimeText(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) {
    return `seit ${plural(Math.max(1, minutes), "Minute", "Minuten")}`;
  }
  const hours = Math.floor(minutes / 60);
  if (hours < 48) {
    return `seit ${plural(hours, "Stunde", "Stunden")}`;
  }
  return `seit ${String(Math.floor(hours / 24))} Tagen`;
}

/** Der Rechner, auf dem der Druckdienst läuft. Unbekanntes (null) wird ausgelassen. */
export function hostFacts(host: HostHealth | null | undefined): Fact[] {
  if (!host) {
    return [];
  }
  const facts: Fact[] = [];
  const number = (value: number, digits = 0) => value.toLocaleString("de-DE", { maximumFractionDigits: digits });

  if (typeof host.temperature_c === "number") {
    const hot = host.temperature_c >= TEMPERATURE_HOT_C;
    const warm = host.temperature_c >= TEMPERATURE_WARM_C;
    facts.push({
      key: "temperature",
      label: "Temperatur",
      value: `${number(host.temperature_c)} °C${hot ? " (heiß)" : warm ? " (warm)" : ""}`,
      tone: hot ? "danger" : warm ? "warn" : "ok",
    });
  }
  if (typeof host.throttled === "boolean") {
    facts.push({ key: "throttled", label: "Leistung", value: host.throttled ? "gedrosselt" : "nicht gedrosselt", tone: host.throttled ? "warn" : "ok" });
  }
  // Auf der Pi-Zero-Reihe immer null (kein Detektor): Dann steht hier nichts.
  if (typeof host.undervoltage === "boolean") {
    facts.push({ key: "undervoltage", label: "Stromversorgung", value: host.undervoltage ? "Unterspannung" : "in Ordnung", tone: host.undervoltage ? "danger" : "ok" });
  }
  if (typeof host.storage_errors === "number" || typeof host.storage_read_only === "boolean") {
    const errors = host.storage_errors ?? 0;
    const readOnly = host.storage_read_only === true;
    const parts: string[] = [];
    if (errors > 0) {
      parts.push(plural(errors, "Fehler", "Fehler"));
    }
    if (readOnly) {
      parts.push("nur noch lesbar");
    }
    facts.push({ key: "storage", label: "SD-Karte", value: parts.length > 0 ? parts.join(", ") : "unauffällig", tone: parts.length > 0 ? "danger" : "ok" });
  }
  if (typeof host.overlay_used_pct === "number") {
    const full = host.overlay_used_pct >= OVERLAY_FULL_PCT;
    const high = host.overlay_used_pct >= OVERLAY_HIGH_PCT;
    facts.push({
      key: "overlay",
      label: "Overlay",
      value: `${number(host.overlay_used_pct)} % belegt${full || high ? " (fast voll)" : ""}`,
      tone: full ? "danger" : high ? "warn" : "ok",
    });
  }
  if (typeof host.memory_available_mb === "number") {
    const low = host.memory_available_mb < MEMORY_LOW_MB;
    facts.push({ key: "memory", label: "Arbeitsspeicher", value: `${number(host.memory_available_mb)} MB frei`, tone: low ? "warn" : "ok" });
  }
  if (typeof host.uptime_s === "number") {
    facts.push({ key: "uptime", label: "Läuft", value: uptimeText(host.uptime_s), tone: "neutral" });
  }
  return facts;
}

function driverFacts(status: DriverStatus, printer: Pick<Printer, "server"> | undefined): Fact[] {
  const facts: Fact[] = [{ key: "reachable", label: "Drucker", value: status.reachable ? "verbunden" : "nicht verbunden", tone: status.reachable ? "ok" : "danger" }];
  if (!status.reachable) {
    return facts;
  }
  facts.push(
    status.ready === null
      ? { key: "ready", label: "Bereit", value: "lässt sich nicht feststellen", tone: "neutral" }
      : { key: "ready", label: "Bereit", value: status.ready ? "ja" : "nein", tone: status.ready ? "ok" : "danger" },
  );
  // Der Bild-Treiber schreibt Dateien: Dort gibt es keine Etikettenrolle.
  if (printer?.server?.driver !== "image") {
    const empty = status.media_detected === false || status.errors.includes("no_media");
    facts.push(
      empty
        ? { key: "media", label: "Etiketten", value: "leer", tone: "danger" }
        : status.media_detected === null
          ? { key: "media", label: "Etiketten", value: "lässt sich nicht feststellen", tone: "neutral" }
          : { key: "media", label: "Etiketten", value: "eingelegt", tone: "ok" },
    );
  }
  return facts;
}

const UNKNOWN_STATE = "Zustand unbekannt";

/** Das Urteil zu einem alten Stand: „zuletzt bereit“, vor einem Hauptwort mit Doppelpunkt („zuletzt: Etiketten leer“). */
function lastKnown(summary: string): string {
  if (summary === UNKNOWN_STATE) {
    return summary;
  }
  return /^\p{Lu}/u.test(summary) ? `zuletzt: ${summary}` : `zuletzt ${summary}`;
}

/**
 * Was zuletzt von einem Drucker gesehen wurde, als Urteil und Angaben.
 * @param status Eintrag aus `data.printerStatus` oder undefined (noch nie gesehen)
 * @param now    jetzt, in Millisekunden
 */
export function describeHealth(status: PrinterStatus | undefined, printer: Pick<Printer, "server"> | undefined, now: number): PrinterHealth {
  if (!status) {
    return { level: "never", summary: "noch nie gesehen", observedAt: null, stale: false, facts: [], errors: [], host: [] };
  }
  const age = now - Date.parse(status.observed_at);
  const stale = Number.isFinite(age) && age > STALE_AFTER_DAYS * 86_400_000;
  const host = hostFacts(status.host);
  let level: HealthLevel = "ok";
  let summary = "bereit";
  let facts: Fact[] = [];
  let errors: string[] = [];

  if (status.status === null) {
    summary = UNKNOWN_STATE;
    facts = [{ key: "reachable", label: "Drucker", value: "Der Dienst konnte seinen Zustand nicht melden", tone: "neutral" }];
  } else {
    const driver = status.status;
    facts = driverFacts(driver, printer);
    // „Etiketten leer" und „nicht verbunden" stehen schon in den Angaben; der Satz dazu sagt dasselbe genauer.
    errors = driver.errors.map(printerErrorText);
    if (!driver.reachable) {
      level = "trouble";
      summary = "nicht verbunden";
    } else if (driver.media_detected === false || driver.errors.includes("no_media")) {
      level = "trouble";
      summary = "Etiketten leer";
    } else if (driver.errors.length > 0 || driver.ready === false) {
      level = "trouble";
      summary = "nicht bereit";
    }
  }

  for (const fact of host) {
    if (fact.tone === "danger") {
      level = worse(level, "trouble");
    } else if (fact.tone === "warn") {
      level = worse(level, "attention");
    }
  }
  if (level === "attention") {
    summary = "bereit, mit Hinweisen";
  } else if (level === "trouble" && summary === "bereit") {
    // Der Drucker selbst ist in Ordnung, aber der Rechner zeigt ernste Anzeichen.
    summary = "Rechner auffällig";
  }
  return { level, summary: stale ? lastKnown(summary) : summary, observedAt: status.observed_at, stale, facts, errors, host };
}

/**
 * Seit 0.9.0: die eigene Verbindung dieses Geräts zu einem Drucker (`printers.contacts`), die Zeile auf
 * seiner Karte; null, wenn dieses Gerät nichts über ihn weiß. Zu einem Grund steht nur der Satz; der Rat
 * bleibt „Verbindung prüfen“ vorbehalten.
 * @param schema höchstes Format der Vorlagen des Haushalts, soweit bekannt
 * @param now    jetzt, in Millisekunden
 */
export function contactText(contact: PrinterContact, printer: Pick<Printer, "connection">, schema: number | undefined, now: number): string | null {
  const { problem } = contact;
  const reached = contact.reached_at === null ? null : timeAgo(contact.reached_at, now);
  // Bei "unreachable" sagte der Satz dasselbe noch einmal. Den Ursprung braucht nur der Rat.
  const reason = problem === null || problem === "unreachable" ? "" : ` ${problemText(problem, printer, "", contact.error, { schema }).title}`;
  switch (contact.state) {
    case "ready":
      return "Dieses Gerät: erreichbar und bereit.";
    case "not_ready":
      return `Dieses Gerät: erreichbar, aber nicht bereit.${reason}`;
    case "unreachable":
      return `${reached === null ? "Dieses Gerät hat den Drucker noch nicht erreicht." : `Dieses Gerät: gerade nicht erreichbar, zuletzt erreicht ${reached}.`}${reason}`;
    case null:
      return reached === null ? null : `Dieses Gerät: zuletzt erreicht ${reached}.`;
  }
}

// --------------------------------------------------------------------------------------
// Welcher Drucker druckt
// --------------------------------------------------------------------------------------

/** Der Drucker nach der Regel des Kerns (`printerIdForJob`), wie `resolvePrinter` in jobs.ts. */
function resolve(job: Pick<PrintJob, "printer_id" | "package_id" | "zone_id">, data: PrintData): Printer | undefined {
  const id = printerIdForJob(job, {
    package: (packageId) => data.packages.get(packageId),
    zone: (zoneId) => data.zones.get(zoneId),
    printer: (printerId) => data.printers.get(printerId),
    settings: data.settings,
  });
  return id === null ? undefined : data.printers.get(id);
}

/** Der Drucker, der die Etiketten einer Zone am Ende druckt: ihr eigener, sonst der Standarddrucker, sonst keiner. */
export function printerForZone(zoneId: string, data: PrintData): Printer | undefined {
  return resolve({ printer_id: null, package_id: null, zone_id: zoneId }, data);
}

/** Der Drucker, der die Etiketten einer Packung druckt (nach der Zone, in der sie jetzt liegt). */
export function printerForPackage(packageId: string, data: PrintData): Printer | undefined {
  return resolve({ printer_id: null, package_id: packageId, zone_id: null }, data);
}

/** Wofür ein Drucker zuständig ist: als Standarddrucker und für welche Zonen ausdrücklich. */
export function printerDuties(printer: Pick<Printer, "id">, zones: readonly Zone[], settings: Pick<HouseholdSettings, "default_printer_id"> | null | undefined) {
  return {
    isDefault: settings?.default_printer_id === printer.id,
    zones: zones.filter((zone) => zone.printer_id === printer.id),
  };
}

/** Namen in Anführungszeichen als Aufzählung: „A“, „A“ und „B“, „A“, „B“ und „C“. */
export function joinNames(names: readonly string[]): string {
  const quoted = names.map((name) => `„${name}“`);
  if (quoted.length <= 1) {
    return quoted.join("");
  }
  return `${quoted.slice(0, -1).join(", ")} und ${quoted.at(-1) ?? ""}`;
}

/** Wer ein Etikett druckte, wenn es diesen Drucker nicht mehr gäbe: dieselbe Regel, nur ohne ihn. */
export function printerWithout(job: Pick<PrintJob, "printer_id" | "package_id" | "zone_id">, removedId: string, data: PrintData): Printer | undefined {
  const id = printerIdForJob(job, {
    package: (packageId) => data.packages.get(packageId),
    zone: (zoneId) => data.zones.get(zoneId),
    printer: (printerId) => (printerId === removedId ? undefined : data.printers.get(printerId)),
    settings: data.settings,
  });
  return id === null ? undefined : data.printers.get(id);
}

/**
 * Was das Löschen eines Druckers bewirkt, in Sätzen für die Rückfrage: wofür er zuständig ist,
 * wer danach für seine Zonen druckt und wohin die ausstehenden Etiketten gehen, die er jetzt drucken würde.
 * @param waiting die ausstehenden Etiketten (`Printing.waiting`)
 * @param multiZone Zonen überhaupt nennen (mehr als eine Zone)
 */
export function describeRemoval(
  printer: Pick<Printer, "id">,
  zones: readonly Zone[],
  data: PrintData,
  waiting: readonly JobView[],
  multiZone: boolean,
): { duties: string[]; labels: string[] } {
  const settings = data.settings;
  const isDefault = settings?.default_printer_id === printer.id;
  const own = multiZone ? zones.filter((zone) => zone.printer_id === printer.id) : [];
  const names = joinNames(own.map((zone) => zone.name));
  const fallbackId = isDefault ? null : (settings?.default_printer_id ?? null);
  const fallback = fallbackId === null ? undefined : data.printers.get(fallbackId);
  const sentences: string[] = [];
  const labels: string[] = [];

  if (isDefault && own.length > 0) {
    sentences.push(`Er ist der Standarddrucker und druckt für ${names}.`);
  } else if (isDefault) {
    sentences.push("Er ist der Standarddrucker.");
  } else if (own.length > 0) {
    sentences.push(`Er druckt für ${names}.`);
  } else {
    sentences.push(multiZone ? "Er ist weder Standarddrucker noch einer Zone zugeordnet." : "Er ist nicht der Standarddrucker.");
  }
  if (own.length > 0) {
    sentences.push(
      fallback
        ? `${own.length === 1 ? "Diese Zone nutzt" : "Diese Zonen nutzen"} danach wieder den Standarddrucker „${fallback.name}“.`
        : `${own.length === 1 ? "Diese Zone hat" : "Diese Zonen haben"} danach keinen Drucker, bis ${own.length === 1 ? "ihr" : "ihnen"} einer zugeordnet oder ein Standarddrucker gewählt ist.`,
    );
  }
  if (isDefault) {
    sentences.push("Einen Standarddrucker gibt es danach nicht mehr, bis ein anderer gewählt ist.");
  }

  // Ausstehend und jetzt bei diesem Drucker: Wohin gehen sie danach?
  const affected = waiting.filter((view) => view.job.state === "pending" && view.printer?.id === printer.id);
  if (affected.length > 0) {
    const successors = affected.map((view) => printerWithout(view.job, printer.id, data));
    const first = successors[0];
    const count = plural(affected.length, "ausstehendes Etikett", "ausstehende Etiketten");
    const one = affected.length === 1;
    if (first && successors.every((successor) => successor?.id === first.id)) {
      labels.push(`${count} ${one ? "geht" : "gehen"} danach an „${first.name}“.`);
    } else if (successors.every((successor) => successor === undefined)) {
      labels.push(`${count} ${one ? "bleibt" : "bleiben"} stehen, bis ein Drucker zuständig ist.`);
    } else {
      // Gemischt heißt: mindestens zwei Etiketten, von denen einige einen anderen Drucker finden.
      const moved = successors.filter((successor) => successor !== undefined).length;
      const stay = affected.length - moved;
      labels.push(
        `Von ${String(affected.length)} ausstehenden Etiketten ${moved === 1 ? "geht eines" : `gehen ${String(moved)}`} danach an andere Drucker, ${stay === 1 ? "eines bleibt" : `${String(stay)} bleiben`} stehen, bis ein Drucker zuständig ist.`,
      );
    }
  }
  // Ausnahme der Regel (core.ts, `printers.remove`): Was schon an ihn abgeschickt ist, kann nur
  // sein Dienst klären. Welches das ist, weiß nur der Kern; der Satz gilt deshalb für alle.
  if (waiting.some((view) => view.printer?.id === printer.id)) {
    labels.push("Was schon an diesen Drucker abgeschickt ist, bleibt bei ihm, bis er antwortet; antwortet er nicht mehr, lässt es sich verwerfen.");
  }
  labels.push("Etiketten werden dabei nicht gelöscht.");
  return { duties: sentences, labels };
}

// --------------------------------------------------------------------------------------
// Zertifikat eines gekoppelten Pi
// --------------------------------------------------------------------------------------

const DAY_MS = 86_400_000;

/**
 * Die ganzen Tage bis zum Ablauf des Zertifikats eines Pi (`PairedPrinter.not_after`), wenn er
 * näher ist als `PI_CERT_WARN_DAYS` (negativ: schon abgelaufen); sonst null, auch ohne lesbaren Ablauf.
 */
export function piCertificateWarning(notAfter: string | null, now: number): number | null {
  const ms = notAfter === null ? Number.NaN : Date.parse(notAfter);
  if (Number.isNaN(ms)) {
    return null;
  }
  const days = Math.floor((ms - now) / DAY_MS);
  return days < PI_CERT_WARN_DAYS ? days : null;
}

/** Die Überschrift der Warnung vor dem Ablauf des Zertifikats eines Pi. */
export function certificateWarningTitle(name: string, days: number, notAfter: string): string {
  if (days < 0) {
    return `Das Zertifikat des Pi „${name}“ ist abgelaufen.`;
  }
  const day = formatDate(toLocalDate(new Date(Date.parse(notAfter))));
  return days === 0 ? `Das Zertifikat des Pi „${name}“ läuft heute ab.` : `Das Zertifikat des Pi „${name}“ läuft in ${plural(days, "Tag", "Tagen")} ab (${day}).`;
}

/**
 * Seit 0.8.0: der Ablauf, nach dem sich die Warnung richtet. Was der Pi beim Prüfen meldet, geht vor
 * (auch ein eigenes Zertifikat); meldet er HTTPS als aus (`null`), läuft nichts ab. Hat er nichts
 * gemeldet (nicht geprüft, Druckdienst vor 0.8.0), gilt der Ablauf aus der Kopplung.
 */
export function certificateExpiry(reported: ServiceCertificate | null | undefined, paired: string | null | undefined): string | null {
  if (reported === undefined) {
    return paired ?? null;
  }
  return reported?.not_after ?? null;
}

// --------------------------------------------------------------------------------------
// Zertifikat und WLAN des Pi, wie er sie beim Prüfen meldet (seit 0.8.0)
// --------------------------------------------------------------------------------------

/** Ein Zeitpunkt als Datum („13.03.2029"); null, wenn er sich nicht lesen lässt. */
function dateText(value: string): string | null {
  const ms = Date.parse(value);
  return Number.isNaN(ms) ? null : formatDate(toLocalDate(new Date(ms)));
}

/** Das Zertifikat des Pi in Worten: „Zertifikat von Stowly bis 13.03.2029", „eigenes Zertifikat (Aussteller Heim-CA) bis …". */
export function certificateText(certificate: ServiceCertificate): string {
  const day = certificate.not_after === null ? null : dateText(certificate.not_after);
  const until = day === null ? "" : ` bis ${day}`;
  if (certificate.origin === "own") {
    return `eigenes Zertifikat${certificate.issuer ? ` (Aussteller ${certificate.issuer})` : ""}${until}`;
  }
  return `Zertifikat von Stowly${until}`;
}

/** Wie ein eigenes Zertifikat erneuert wird: nicht durch neu koppeln, sondern auf dem Pi. */
export const OWN_CERTIFICATE_RENEWAL =
  "Es ist ein eigenes Zertifikat: Neu koppeln ersetzt es nicht. Ein neues spielt auf dem Pi der Befehl „cert --own“ ein; wie, steht in pi/README.md unter „Eigenes Zertifikat“.";

/**
 * Seit 0.8.0, zur Warnung vor dem Ablauf eines eigenen Zertifikats, das der Pi vor dem letzten Koppeln
 * gemeldet hat (`ownBeforePairing`): Ob „ersetzen“ es dabei abgelöst hat, zeigt erst das nächste Prüfen.
 */
export const OWN_CERTIFICATE_BEFORE_PAIRING = "So hat der Pi es vor dem letzten Koppeln gemeldet; wurde es dabei mit „cert --stowly“ ersetzt, gilt das neue von Stowly.";

/** Die Reichweite im eigenen WLAN in Worten. */
export const RADIO_POWER_LABELS: Record<ServiceRadioPower, string> = { normal: "normal", medium: "mittel", low: "gering" };

/** Ein WLAN des Pi in Worten: „Heim-WLAN" oder „eigenes WLAN „Stowly-Keller“". */
export function networkName(mode: ServiceNetworkMode, ownSsid: string | null): string {
  if (mode === "home") {
    return "Heim-WLAN";
  }
  return ownSsid ? `eigenes WLAN „${ownSsid}“` : "eigenes WLAN";
}

/** Der Satz für ältere Druckdienste am Pi, die das WLAN nicht umschalten können. */
export const NETWORK_NEEDS_UPDATE = "Umschalten kann erst der neue Druckdienst; einmal neu koppeln.";

/** Das WLAN des Pi als Angaben für die Karte: welches, wie lange, die Reichweite, ein Wechsel, der letzte Fehler. */
export function networkFacts(network: ServiceNetwork): Fact[] {
  const facts: Fact[] = [
    {
      key: "network",
      label: "WLAN",
      value: `${networkName(network.mode, network.own_ssid)}${network.persistent ? "" : ", gilt bis zum Ausschalten"}`,
      tone: "neutral",
    },
  ];
  if (network.mode === "own") {
    facts.push({ key: "power", label: "Reichweite", value: RADIO_POWER_LABELS[network.power] ?? network.power, tone: "neutral" });
  }
  if (network.switching) {
    facts.push({ key: "switching", label: "Wechsel", value: "läuft gerade", tone: "warn" });
  }
  if (network.error) {
    facts.push({ key: "network-error", label: "Letzter Wechsel", value: network.error, tone: "warn" });
  }
  return facts;
}

/**
 * Was nach dem Umschalten gilt, je Ziel: der Satz im Dialog „WLAN des Pi“. `canSetUp` (seit 0.9.0,
 * `ServiceNetwork.can_set_up`): Ein neues Passwort lässt sich im selben Dialog festlegen.
 */
export function networkAfterText(mode: ServiceNetworkMode, ownSsid: string | null, canSetUp = false): string {
  if (mode === "own") {
    const where = ownSsid ? `im WLAN „${ownSsid}“` : "in seinem eigenen WLAN";
    const password = canSetUp
      ? `Danach erreichst du den Pi nur ${where}, und jedes Handy braucht dafür dessen Passwort. Ist es nicht mehr zur Hand, vorher unten ein neues festlegen.`
      : `Danach erreichst du den Pi nur ${where}. Das Passwort steht auf dem QR-Code vom Einrichten.`;
    return `${password} Läuft das eigene WLAN nach einer Minute nicht, kehrt der Pi ins Heim-WLAN zurück.`;
  }
  return "Danach ist der Pi wieder im Heim-WLAN und dort wie gewohnt erreichbar. Ist er nach zwei Minuten nicht verbunden, kehrt er ins eigene WLAN zurück.";
}

/** Warum es nicht mehr als „normal“ gibt. */
export const RADIO_POWER_HINT = "Mehr als „normal“ geht nicht: Das ist schon die höchste erlaubte Sendeleistung. Weniger hält das eigene WLAN näher beim Pi.";

/** Was nach einer Antwort des Pi auf den Auftrag gilt (202 oder 200). */
export function networkResultText(outcome: "accepted" | "unchanged", network: ServiceNetwork, wanted: ServiceNetworkMode): string {
  if (outcome === "unchanged") {
    return "Es war nichts zu tun: Der Pi ist schon so eingestellt.";
  }
  if (!network.switching) {
    return `Der Pi stellt die Reichweite auf „${RADIO_POWER_LABELS[network.power] ?? network.power}“.`;
  }
  if (wanted === "home") {
    return "Der Pi wechselt jetzt ins Heim-WLAN. Gleich erreicht ihn dieses Gerät hier nicht mehr; das ist so gewollt. Dieses Gerät zurück ins Heim-WLAN bringen, dann „Verbindung prüfen“.";
  }
  const ssid = network.own_ssid;
  const into = ssid ? `ins WLAN „${ssid}“` : "in sein eigenes WLAN";
  const join = ssid ? `in das WLAN „${ssid}“` : "in das eigene WLAN des Pi";
  return `Der Pi wechselt jetzt ${into}. Gleich erreicht ihn dieses Gerät hier nicht mehr; das ist so gewollt. Zum Drucken dieses Gerät ${join} bringen, dann „Verbindung prüfen“.`;
}

/** Seit 0.9.0: Das eigene WLAN ist fort, etwa an einem anderen Gerät entfernt, und die App kann es wieder einrichten. */
export const OWN_WLAN_GONE = "Auf dem Pi ist kein eigenes WLAN mehr eingerichtet. „Verbindung prüfen“, dann unter „WLAN des Pi …“ einrichten.";

/** Warum der Pi nicht umschaltet (409 `network_conflict`, `details.reason`), mit dem Satz des Pi. `canSetUp` wie oben. */
export function networkConflictText(reason: unknown, message: string, canSetUp = false): string {
  switch (reason) {
    case "not_set_up":
      return canSetUp ? OWN_WLAN_GONE : "Das eigene WLAN ist auf dem Pi nicht eingerichtet. Eingerichtet wird es einmal mit access-point.sh; wie, steht in pi/README.md.";
    case "switching":
      return "Der Pi wechselt gerade schon das WLAN. Kurz warten, dann „Verbindung prüfen“.";
    default:
      return message.trim() === "" ? "Der Pi kann gerade nicht umschalten." : `Der Pi kann gerade nicht umschalten: ${message}`;
  }
}
