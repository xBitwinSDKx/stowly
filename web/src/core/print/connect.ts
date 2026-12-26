/**
 * Die Verbindung zum Druckdienst eines Druckers aufnehmen: Zustand abfragen
 * (`GET /v1/health`) und sagen, woran es liegt, wenn es nicht geht (`PrinterProblem`).
 *
 * Drucker am Server: eine Abfrage an `<Ursprung der App>/print` mit dem Geräte-Token.
 *
 * Direkter Drucker (docs/etiketten.md, 5.5 und 5.6): die Adressen aus `Printer.direct.urls` der
 * Reihe nach; die erste, die sich ausweist, gilt. Vor jeder Anfrage steht die Erlaubnis des
 * Browsers für das lokale Netzwerk:
 *
 *   abgelehnt     es geht keine Anfrage hinaus ("permission")
 *   noch offen    die Anfrage würde die Nachfrage des Browsers auslösen; das darf nur auf eine
 *                 Handlung des Anwenders hin geschehen (`manual`). Selbsttätig wird gewartet.
 *                 Auf Wunsch des Anwenders bekommt diese Anfrage statt 1,5 s bis zu 15 s, damit
 *                 er die Nachfrage beantworten kann (`PERMISSION_PROMPT_TIMEOUT_MS`).
 *                 Ausnahme: Der Browser meldet „noch offen" auch dort, wo er gar nicht fragt,
 *                 nämlich wenn die App selbst aus dem lokalen Netzwerk kommt (der übliche Fall
 *                 beim Server zu Hause). Hat eine Anfrage auf Wunsch des Anwenders einmal eine
 *                 Antwort bekommen und steht die Erlaubnis danach immer noch auf „offen", merkt
 *                 sich das Gerät das (`promptFree`), und von da an läuft es auch von selbst.
 *   erteilt oder  die Anfrage läuft; die leise Nachfrage (`ConnectOptions.quiet`, seit 0.9.0)
 *   unbekannt     geht ohne Auskunft des Browsers nur mit `askUnknown` hinaus
 *
 * Seit 0.8.0 sagt ein sofortiger Fehlschlag mehr (`immediateReason`). Den Grund selbst nennt
 * kein Browser; die Regeln nehmen deshalb nur, was naheliegt:
 *
 *   https mit IP         scheitert sofort, auch ohne CORS: Dieses Gerät vertraut dem Zertifikat
 *                        nicht, oder HTTPS ist am Pi aus ("certificate"). Bei einem Namen
 *                        (`stowly-pi.local`) kann es ebenso die Namensauflösung sein; dort nicht.
 *                        Auch nicht, wenn an derselben IP eine weitere Adresse ohne solchen Grund
 *                        sofort scheiterte: Dann ist der Pi dort gar nicht erreichbar (etwa „Netz
 *                        nicht erreichbar“ vom Router, weil dieses Gerät im falschen WLAN ist).
 *   http aus HTTPS       scheitert sofort, und der Browser kennt keine Erlaubnis für das lokale
 *                        Netzwerk: Er sperrt gemischte Inhalte ("mixed_content"). Chrome ab 142
 *                        kennt sie und lässt solche Anfragen mit `targetAddressSpace` zu.
 *
 * Bei mehreren Adressen gilt der Grund, der am meisten hilft: "permission", dann was geantwortet
 * hat ("blocked", "not_verified"), dann "certificate", dann "mixed_content", zuletzt
 * "unreachable". "mixed_content" zählt nur, wenn keine Adresse bis zur Zeitgrenze schwieg: Dann
 * ist der Pi womöglich gar nicht da (falsches WLAN), und daran änderte auch HTTP nichts. Ist das
 * Gerät ganz ohne Netz (`navigator.onLine` ist false), scheitert alles sofort; dann bleibt es bei
 * "unreachable". Ebenso, solange eine Adresse auf die Nachfrage des Browsers wartet (siehe oben).
 */
import type { Printer, ServiceHealth, ServicePrinter } from "@/contract/api.gen";
import type { PrinterProblem } from "@/contract/core";
import { isHttps } from "@/contract/wlan";

import { addressSpaceOf, baseOf, newNonce, proofOf, sameProof, type AddressSpace, type PermissionReader, type PermissionReading } from "./address";
import { HEALTH_TIMEOUT_MS, type PrintServiceClient, type ServiceEndpoint } from "./client";

export const PRINT_SERVICE_APP = "stowly-print";

/**
 * Zeitgrenze einer Abfrage, die die Nachfrage des Browsers nach dem lokalen Netzwerk auslösen
 * kann: Die Erlaubnis steht auf „noch offen", der Adressraum ist nicht als „fragt nie" bekannt,
 * und der Versuch kommt vom Anwender (`flush`, `probe`). Der Browser hält die Anfrage an, bis der
 * Anwender geantwortet hat; die üblichen 1,5 s reichen nicht einmal zum Lesen. Ob die Nachfrage
 * stehen bleibt, wenn die Anfrage vorher aufgibt, ist nicht sicher; also bekommt der Anwender
 * Zeit, sie zu lesen und zu beantworten, bevor die Anfrage aufgibt.
 */
export const PERMISSION_PROMPT_TIMEOUT_MS = 15_000;

/**
 * So lange dauert eine solche Abfrage über alle Adressen eines Druckers zusammen höchstens: Wer
 * nicht im WLAN des Pi ist, wartet dort auf „nicht erreichbar", und das soll nicht über alle
 * Adressen hinweg je 15 s dauern. Die erste Adresse bekommt bis zu 15 s, jede weitere, die die
 * Nachfrage auslösen kann, den Rest bis hierhin, mindestens aber die üblichen 1,5 s. Die beiden
 * vorgesehenen Adressen (HTTPS, dann HTTP) brauchen so zusammen höchstens 20 s.
 */
export const PERMISSION_PROMPT_BUDGET_MS = 20_000;

/**
 * Seit 0.9.0: die Zeitgrenze der leisen Nachfrage (`ConnectOptions.quiet`), je Drucker für alle Adressen zusammen.
 * Es wartet niemand darauf, und die Statusabfrage am Drucker kann 2 s dauern: Mit den üblichen 1,5 s hieße ein
 * erreichbarer Pi dann „nicht erreichbar".
 */
export const QUIET_BUDGET_MS = 4_000;
/** So viel davon bekommt die erste von mehreren Adressen höchstens, damit auch die nächste noch an die Reihe kommt. */
export const QUIET_FIRST_MS = 2_500;

/** Was der nächsten Adresse einer leisen Nachfrage bleibt; 0 oder weniger: Die Zeit ist um. */
function quietTimeout(firstOfSeveral: boolean, startedAtMs: number, nowMs: number): number {
  const left = startedAtMs + QUIET_BUDGET_MS - nowMs;
  return firstOfSeveral ? Math.min(QUIET_FIRST_MS, left) : left;
}

/**
 * Die Zeitgrenze einer Abfrage des Zustands. `mayPrompt`: Die Anfrage kann die Nachfrage des
 * Browsers auslösen (siehe oben); sonst gelten immer die üblichen 1,5 s.
 */
export function healthTimeout(mayPrompt: boolean, startedAtMs: number, nowMs: number): number {
  if (!mayPrompt) {
    return HEALTH_TIMEOUT_MS;
  }
  const left = startedAtMs + PERMISSION_PROMPT_BUDGET_MS - nowMs;
  return Math.max(HEALTH_TIMEOUT_MS, Math.min(PERMISSION_PROMPT_TIMEOUT_MS, left));
}

export interface Connection {
  printer: Printer;
  endpoint: ServiceEndpoint;
  /** Basis-Adresse, über die der Dienst geantwortet hat; null beim Drucker am Server. */
  url: string | null;
  health: ServiceHealth;
  /** Name des Druckers im Auftrag: am Server die `Printer.id`, am Pi `direct.printer` (null = Standarddrucker). */
  queue: string | null;
  /** Der angesprochene Drucker, wie ihn der Dienst meldet; null = Der Dienst hat ihn nicht. */
  service: ServicePrinter | null;
}

export type ConnectResult =
  /** `problem` ist höchstens "unknown_printer": Der Dienst ist da, kennt den Drucker aber nicht. */
  | { ok: true; connection: Connection; problem: PrinterProblem | null }
  | {
      ok: false;
      problem: PrinterProblem;
      /** Der Druckdienst des Servers hat das Geräte-Token abgelehnt: Das Gerät ist abgemeldet. */
      unauthorized?: boolean;
      /** Es ging keine Anfrage hinaus, weil sie die Nachfrage des Browsers ausgelöst hätte. */
      waiting_for_permission?: boolean;
    };

export interface ConnectOptions {
  client: PrintServiceClient;
  /** Geräte-Token für den Druckdienst des Servers. */
  deviceToken: string;
  secureContext: boolean;
  readPermission: PermissionReader;
  /** Auf eine Handlung des Anwenders hin: Die Nachfrage des Browsers darf kommen. */
  manual: boolean;
  /** Fragt der Browser für diesen Adressraum erfahrungsgemäß nicht nach, obwohl die Erlaubnis „offen" ist? */
  promptFree(space: AddressSpace): boolean;
  /** Eine Anfrage in diesen Adressraum wurde beantwortet, und die Erlaubnis steht weiter auf „offen". */
  learnPromptFree(space: AddressSpace): void;
  /** Das Papier des Haushalts (`media` der Abfrage, seit 0.5.0); null = keines bekannt. */
  media?: string | null;
  /**
   * Seit 0.8.0: Kam die Seite selbst über HTTPS (`location.protocol`)? Nur dann kann der Browser
   * eine http-Adresse als gemischten Inhalt sperren. Vorgabe false.
   */
  httpsPage?: boolean;
  /**
   * Seit 0.9.0: Die App fragt von selbst nach, ohne dass etwas zu drucken ist (`DeliveryEngine.look`). Dann zählt
   * nur, ob der Druckdienst antwortet: Es gelten `QUIET_BUDGET_MS`, kein zweiter Versuch ohne CORS und keine
   * Schlüsse auf Zertifikat oder gemischte Inhalte. Nur ohne `manual`.
   */
  quiet?: {
    /** Die Adresse des letzten Erfolgs: Sie kommt zuerst, solange der Drucker sie noch hat. */
    first: string | null;
    /** Auch fragen, wenn der Browser über die Erlaubnis keine Auskunft gibt? Die Anfrage könnte seine Nachfrage auslösen. */
    askUnknown: boolean;
  };
  /** Seit 0.9.0: nur die https-Adressen eines direkten Druckers, für einen Auftrag mit einem Passwort darin. */
  httpsOnly?: boolean;
}

/**
 * Weiß der Browser sicher, dass das Gerät ohne Netz ist? Dann scheitert jede Anfrage sofort, und
 * daraus folgt nichts über Zertifikat oder gemischte Inhalte. `navigator.onLine` ist nur verlässlich,
 * wenn es false ist.
 */
function deviceOffline(): boolean {
  return typeof navigator !== "undefined" && navigator.onLine === false;
}

/** Der Host einer Adresse (IPv6 in eckigen Klammern); null, wenn sie sich nicht lesen lässt. */
function hostOf(base: string): string | null {
  try {
    return new URL(base).hostname;
  } catch {
    return null;
  }
}

/** Ist der Host einer Adresse eine IP (IPv4 oder IPv6 in eckigen Klammern) und kein Name? */
function hostIsIp(base: string): boolean {
  const host = hostOf(base);
  return host !== null && (/^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host.startsWith("["));
}

/**
 * Seit 0.8.0: was es nahelegt, dass eine Adresse sofort scheiterte, auch ohne CORS (siehe oben);
 * null, wenn nichts davon zutrifft. `permission`: die Erlaubnis vor der Anfrage.
 */
export function immediateReason(base: string, permission: PermissionReading, httpsPage: boolean): "certificate" | "mixed_content" | null {
  let protocol: string;
  try {
    protocol = new URL(base).protocol;
  } catch {
    return null;
  }
  if (protocol === "https:") {
    return hostIsIp(base) ? "certificate" : null;
  }
  // Loopback gilt den Browsern als sicher und ist kein gemischter Inhalt (Entwicklung).
  return protocol === "http:" && httpsPage && permission === "unknown" && addressSpaceOf(base) === "local" ? "mixed_content" : null;
}

async function connectServer(printer: Printer, options: ConnectOptions): Promise<ConnectResult> {
  const endpoint: ServiceEndpoint = { kind: "server", token: options.deviceToken };
  const reply = await options.client.health(endpoint, null, options.quiet ? QUIET_BUDGET_MS : undefined, options.media);
  if (!reply.ok) {
    if (!reply.reached) {
      return { ok: false, problem: "offline" };
    }
    // Der Server antwortet im Fehlerformat: Er ist da, nur sein Druckdienst nicht (503, solange er
    // nicht läuft). Ein abgelehntes Token heißt dagegen: Das Gerät ist abgemeldet.
    return reply.code === "unauthorized" ? { ok: false, problem: "offline", unauthorized: true } : { ok: false, problem: "unavailable" };
  }
  // Am Server heißt ein Drucker im Dienst wie seine `Printer.id`.
  const service = reply.value.printers.find((candidate) => candidate.name === printer.id) ?? null;
  return {
    ok: true,
    connection: { printer, endpoint, url: null, health: reply.value, queue: printer.id, service },
    problem: service ? null : "unknown_printer",
  };
}

async function connectDirect(printer: Printer, options: ConnectOptions): Promise<ConnectResult> {
  const direct = printer.direct;
  if (!direct) {
    return { ok: false, problem: "unreachable" };
  }
  if (!options.secureContext) {
    // Ohne sicheren Kontext gibt es weder WebCrypto für den Nachweis noch die Erlaubnis.
    return { ok: false, problem: "insecure_context" };
  }
  let denied = false;
  let waiting = false;
  let answered: PrinterProblem | null = null;
  // Seit 0.8.0: was sofortige Fehlschläge nahelegen, und ob eine Adresse bis zur Zeitgrenze schwieg.
  // Je Host: wo eine https-Adresse aufs Zertifikat deutet, und wo eine Adresse ohne Grund scheiterte.
  const certificateHosts = new Set<string>();
  const failedHosts = new Set<string>();
  let mixed = false;
  let silent = false;
  const inferable = !deviceOffline();
  const startedAt = Date.now();
  const { quiet } = options;
  const bases = direct.urls.map(baseOf).filter((base) => !options.httpsOnly || isHttps(base));
  if (quiet) {
    // Zuerst die Adresse des letzten Erfolgs, dann die übrigen in ihrer Reihenfolge.
    bases.sort((a, b) => Number(b === quiet.first) - Number(a === quiet.first));
  }
  for (const [index, base] of bases.entries()) {
    const space = addressSpaceOf(base);
    const permission = await options.readPermission(space);
    if (permission === "denied") {
      denied = true;
      continue;
    }
    const mayPrompt = permission === "prompt" && !options.promptFree(space);
    if ((mayPrompt && !options.manual) || (permission === "unknown" && quiet && !quiet.askUnknown)) {
      waiting = true;
      continue;
    }
    // Kann diese Anfrage die Nachfrage des Browsers auslösen, bekommt der Anwender Zeit für seine Antwort.
    const timeout = quiet ? quietTimeout(index === 0 && bases.length > 1, startedAt, Date.now()) : healthTimeout(mayPrompt, startedAt, Date.now());
    if (timeout <= 0) {
      break;
    }
    const endpoint: ServiceEndpoint = { kind: "direct", base, token: direct.token };
    const nonce = newNonce();
    const reply = await options.client.health(endpoint, nonce, timeout, options.media);
    if (permission === "prompt" && (reply.ok || reply.reached) && (await options.readPermission(space)) === "prompt") {
      // Beantwortet, ohne dass der Browser gefragt hätte: In diesem Adressraum fragt er nicht.
      options.learnPromptFree(space);
    }
    if (reply.ok) {
      const proof = await proofOf(direct.token, nonce);
      if (proof === null) {
        return { ok: false, problem: "insecure_context" };
      }
      if (reply.value.app !== PRINT_SERVICE_APP || !sameProof(proof, reply.value.proof)) {
        // Es antwortet etwas, aber kein Stowly-Druckdienst mit diesem Token.
        answered ??= "not_verified";
        continue;
      }
      // Der Standarddrucker des Dienstes ist der erste in seiner Liste.
      const service = (direct.printer === null ? reply.value.printers[0] : reply.value.printers.find((candidate) => candidate.name === direct.printer)) ?? null;
      return {
        ok: true,
        connection: { printer, endpoint, url: base, health: reply.value, queue: direct.printer, service },
        problem: service ? null : "unknown_printer",
      };
    }
    if (reply.reached) {
      answered ??= "not_verified";
      continue;
    }
    // Keine Antwort. Hat der Anwender die Nachfrage eben abgelehnt?
    if ((await options.readPermission(space)) === "denied") {
      denied = true;
      continue;
    }
    if (quiet) {
      continue;
    }
    if (reply.timedOut) {
      // Bis zur Zeitgrenze kam nichts: Dort ist niemand (falsches WLAN), oder der Browser wartet
      // noch auf die Antwort des Anwenders auf seine Nachfrage. Eine zweite Anfrage ohne CORS
      // kostete nur Zeit und könnte die Nachfrage ein zweites Mal auslösen. Erteilt der
      // Anwender die Erlaubnis danach, stellt der Kern von selbst zu (src/core/index.ts).
      silent = true;
      continue;
    }
    // Die Anfrage scheiterte sofort. Ist dort überhaupt etwas? Dann fehlt nur der Ursprung der
    // App in der Konfiguration des Dienstes.
    const bare = await options.client.withoutCors(base);
    if (bare === "answered") {
      answered ??= "blocked";
    } else if (bare === "silent") {
      silent = true;
    } else if (inferable) {
      const reason = immediateReason(base, permission, options.httpsPage ?? false);
      const host = hostOf(base) ?? base;
      if (reason === "certificate") {
        certificateHosts.add(host);
      } else if (reason === "mixed_content") {
        mixed = true;
      } else {
        failedHosts.add(host);
      }
    }
  }
  const certificate = [...certificateHosts].some((host) => !failedHosts.has(host));
  if (denied) {
    return { ok: false, problem: "permission" };
  }
  if (answered) {
    return { ok: false, problem: answered };
  }
  if (waiting) {
    // Eine Adresse blieb ungefragt: Sie könnte gehen, sobald der Anwender die Erlaubnis gibt. Ein
    // Schluss aus den anderen wäre da nur geraten.
    return { ok: false, problem: "unreachable", waiting_for_permission: true };
  }
  if (certificate) {
    return { ok: false, problem: "certificate" };
  }
  if (mixed && !silent) {
    return { ok: false, problem: "mixed_content" };
  }
  return { ok: false, problem: "unreachable" };
}

/** Nimmt die Verbindung zum Druckdienst dieses Druckers auf. Wirft nicht. */
export function connect(printer: Printer, options: ConnectOptions): Promise<ConnectResult> {
  return printer.connection === "server" ? connectServer(printer, options) : connectDirect(printer, options);
}
