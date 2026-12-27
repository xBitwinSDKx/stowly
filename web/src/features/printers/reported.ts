import type { PiPairing, ServiceCertificate, ServiceHealth } from "@/contract";

/**
 * Seit 0.8.0: was ein Pi beim letzten erfolgreichen Prüfen in dieser Sitzung über sein Zertifikat
 * gemeldet hat (`ServiceHealth.certificate`), je Drucker. Es hilft, wenn er danach nicht mehr
 * antwortet: Bei einem eigenen Zertifikat nennt der Rat dessen CA statt der von Stowly. Und die
 * Warnung vor dem Ablauf nimmt dieses Datum statt des Datums vom Koppeln, bis er neu gekoppelt ist;
 * ein eigenes Zertifikat bleibt auch danach, aber unbestätigt (`ownBeforePairing`).
 *
 * Wie `rememberPapers` (paper.ts) nur für diese Sitzung: Die Angabe kommt allein vom Pi, nie vom Server.
 */
interface Reported {
  certificate: ServiceCertificate | null;
  /**
   * Der Ablauf der Kopplung (`PairedPrinter.not_after`), die die App beim Prüfen kannte; null, wenn sie
   * keine kannte. Nennt der Server später einen anderen, ist der Pi seither neu gekoppelt.
   */
  paired: string | null;
  /**
   * Nur bei einem eigenen Zertifikat: Der Pi ist seit der Meldung neu gekoppelt, hier oder anderswo. Ob es
   * dabei blieb („behalten“) oder `cert --stowly` es ersetzt hat, sagt die Kopplung nicht (`PiInfo`);
   * bis zum nächsten Prüfen ist es unbestätigt.
   */
  beforePairing: boolean;
}

const reported = new Map<string, Reported>();

/**
 * Die Kopplungen (`PiPairing.id`), die `certificatePaired` schon bearbeitet hat. Der Assistent hängt
 * PairPi bei „Weiter“ und „Zurück“ neu ein, und dieselbe Kopplung meldet sich noch einmal. Was der Pi
 * seither beim Prüfen gemeldet hat, gilt unter ihr: Ein bestätigtes eigenes Zertifikat bleibt bestätigt.
 */
const pairings = new Set<string>();

/**
 * Merkt sich, was der Pi eben gemeldet hat, mit dem Ablauf der Kopplung, die die App dabei kennt
 * (`paired`). Ein Druckdienst vor 0.8.0 meldet nichts (`certificate` fehlt): Dann gilt wieder das
 * Datum vom Koppeln. Der Eintrag ist neu, also auch nicht mehr unbestätigt.
 */
export function rememberCertificate(printerId: string, health: ServiceHealth | null, paired: string | null): void {
  if (!health) {
    return;
  }
  if (health.certificate === undefined) {
    reported.delete(printerId);
  } else {
    reported.set(printerId, { certificate: health.certificate, paired, beforePairing: false });
  }
}

/**
 * Das zuletzt gemeldete Zertifikat: undefined, wenn der Pi in dieser Sitzung nichts gemeldet hat;
 * null, wenn er ohne HTTPS läuft.
 *
 * `paired`: der Ablauf der Kopplung, wie der Server ihn jetzt nennt. Weicht er von dem beim Prüfen ab,
 * ist der Pi seither neu gekoppelt, gleich wo: auf einem anderen Gerät, in einem anderen Tab. Das
 * Koppeln hat ein neues Zertifikat von Stowly ausgestellt: Das Gemeldete gilt bis zum nächsten Prüfen
 * nicht mehr (undefined). Nur ein eigenes Zertifikat lässt das Koppeln stehen; es bleibt, aber
 * unbestätigt (`ownBeforePairing`). Die Marke bleibt, damit sie auch der Rat sieht, der die Kopplung
 * nicht kennt. Kannte die App beim Prüfen keine Kopplung, oder kennt sie jetzt keine, bleibt es beim
 * Gemeldeten.
 */
export function reportedCertificate(printerId: string, paired?: string | null): ServiceCertificate | null | undefined {
  const entry = reported.get(printerId);
  if (entry === undefined) {
    return undefined;
  }
  const repaired = entry.paired !== null && typeof paired === "string" && paired !== entry.paired;
  if (!repaired) {
    return entry.certificate;
  }
  if (entry.certificate?.origin !== "own") {
    return undefined;
  }
  entry.beforePairing = true;
  return entry.certificate;
}

/**
 * Ob der Pi ein eigenes Zertifikat gemeldet hat und seither neu gekoppelt ist: Dann ist offen, ob es
 * noch gilt. Die Marke setzen `certificatePaired` (hier gekoppelt) und `reportedCertificate` mit dem
 * neuen Ablauf der Kopplung (anderswo gekoppelt); ein gelungenes Prüfen nimmt sie wieder weg.
 */
export function ownBeforePairing(printerId: string): boolean {
  const entry = reported.get(printerId);
  return entry?.certificate?.origin === "own" && entry.beforePairing;
}

/**
 * Der Pi eines Druckers ist eben hier neu gekoppelt. Das Koppeln stellt ein neues Zertifikat von
 * Stowly aus: Was er vorher gemeldet hat, ist vergessen, und bis zum nächsten Prüfen gilt das Datum vom
 * Koppeln, auch bevor die Seite die neue Kopplung geladen hat. Ein eigenes Zertifikat lässt das Koppeln
 * stehen (seit 0.8.0), außer es wurde dabei mit `cert --stowly` ersetzt: Es bleibt, aber unbestätigt.
 * Jede Kopplung (`pairingId`) zählt nur einmal je Sitzung. `notAfter`: ihr Ablauf. Hat der Pi schon unter ihr
 * gemeldet, bleibt es dabei: Eine wartende Kopplung kann fertig geworden sein, während niemand den Dialog offen hatte.
 */
export function certificatePaired(printerId: string, pairingId: string, notAfter: string | null = null): void {
  if (pairings.has(pairingId)) {
    return;
  }
  pairings.add(pairingId);
  const entry = reported.get(printerId);
  if (notAfter !== null && entry?.paired === notAfter) {
    return;
  }
  if (entry?.certificate?.origin === "own") {
    entry.beforePairing = true;
  } else {
    reported.delete(printerId);
  }
}

/** Meldet sich der Pi, gilt sein Code ab da noch einmal so lange (`PI_PAIRING_TTL_S`). */
const EXTENSION_MS = 30 * 60_000;

let running: PiPairing | null = null;

/**
 * Seit 0.9.0: merkt sich die Kopplung, solange sie läuft, auch wenn der Pi noch nicht begonnen hat; sonst vergisst es
 * sie. Verlässt man die Seite, zeigt das nächste Öffnen sie wieder: Ein neuer Code bräche sie ab.
 */
export function rememberRunning(pairing: PiPairing | null): void {
  running = pairing?.state === "waiting" || pairing?.state === "installing" ? pairing : null;
}

/**
 * Die gemerkte Kopplung, solange ihr Code gelten kann: Wartete sie zuletzt noch, kann der Pi inzwischen begonnen und
 * die Frist verlängert haben. Mit `printerId` („Neu koppeln“ an diesem Drucker) nur seine: Zeigte der Dialog dort die
 * eines anderen, gälte auch der nächste Code dem anderen.
 */
export function runningPairing(printerId: string | null): PiPairing | null {
  if (running === null || Date.parse(running.expires_at) + (running.state === "waiting" ? EXTENSION_MS : 0) <= Date.now()) {
    return null;
  }
  return printerId === null || printerId === running.printer_id ? running : null;
}

/** Vergisst alles Gemeldete und alle Kopplungen (Tests). */
export function forgetCertificates(): void {
  reported.clear();
  pairings.clear();
  running = null;
}
