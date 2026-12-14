import type { ServiceCertificate, ServiceHealth } from "@/contract";

/**
 * Seit 0.8.0: was ein Pi beim letzten erfolgreichen Prüfen in dieser Sitzung über sein Zertifikat
 * gemeldet hat (`ServiceHealth.certificate`), je Drucker. Es hilft, wenn er danach nicht mehr
 * antwortet: Bei einem eigenen Zertifikat nennt der Rat dessen CA statt der von Stowly. Und die
 * Warnung vor dem Ablauf nimmt dieses Datum statt des Datums vom Koppeln, bis er neu gekoppelt ist.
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
}

const reported = new Map<string, Reported>();

/**
 * Merkt sich, was der Pi eben gemeldet hat, mit dem Ablauf der Kopplung, die die App dabei kennt
 * (`paired`). Ein Druckdienst vor 0.8.0 meldet nichts (`certificate` fehlt): Dann gilt wieder das
 * Datum vom Koppeln.
 */
export function rememberCertificate(printerId: string, health: ServiceHealth | null, paired: string | null): void {
  if (!health) {
    return;
  }
  if (health.certificate === undefined) {
    reported.delete(printerId);
  } else {
    reported.set(printerId, { certificate: health.certificate, paired });
  }
}

/**
 * Das zuletzt gemeldete Zertifikat: undefined, wenn der Pi in dieser Sitzung nichts gemeldet hat;
 * null, wenn er ohne HTTPS läuft.
 *
 * `paired`: der Ablauf der Kopplung, wie der Server ihn jetzt nennt. Weicht er von dem beim Prüfen ab,
 * ist der Pi seither neu gekoppelt, gleich wo: auf einem anderen Gerät, in einem anderen Tab. Das
 * Koppeln hat ein neues Zertifikat von Stowly ausgestellt: Das Gemeldete gilt bis zum nächsten Prüfen
 * nicht mehr (undefined). Nur ein eigenes Zertifikat lässt das Koppeln stehen. Kannte die App beim
 * Prüfen keine Kopplung, oder kennt sie jetzt keine, bleibt es beim Gemeldeten.
 */
export function reportedCertificate(printerId: string, paired?: string | null): ServiceCertificate | null | undefined {
  const entry = reported.get(printerId);
  if (entry === undefined) {
    return undefined;
  }
  const repaired = entry.paired !== null && typeof paired === "string" && paired !== entry.paired;
  return repaired && entry.certificate?.origin !== "own" ? undefined : entry.certificate;
}

/**
 * Vergisst, was der Pi eines Druckers gemeldet hat: Er ist eben hier neu gekoppelt und hat ein neues
 * Zertifikat von Stowly. Bis zum nächsten Prüfen gilt dann das Datum vom Koppeln, auch bevor die
 * Seite die neue Kopplung geladen hat.
 */
export function forgetCertificate(printerId: string): void {
  reported.delete(printerId);
}

/** Vergisst alles Gemeldete (Tests). */
export function forgetCertificates(): void {
  reported.clear();
}
