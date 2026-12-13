import type { ServiceCertificate, ServiceHealth } from "@/contract";

/**
 * Seit 0.8.0: was ein Pi beim letzten erfolgreichen Prüfen in dieser Sitzung über sein Zertifikat
 * gemeldet hat (`ServiceHealth.certificate`), je Drucker. Es hilft, wenn er danach nicht mehr
 * antwortet: Bei einem eigenen Zertifikat nennt der Rat dessen CA statt der von Stowly. Und die
 * Warnung vor dem Ablauf nimmt dieses Datum statt des Datums vom Koppeln.
 *
 * Wie `rememberPapers` (paper.ts) nur für diese Sitzung: Die Angabe kommt allein vom Pi, nie vom Server.
 */
const reported = new Map<string, ServiceCertificate | null>();

/**
 * Merkt sich, was der Pi eben gemeldet hat. Ein Druckdienst vor 0.8.0 meldet nichts (`certificate`
 * fehlt): Dann gilt wieder das Datum vom Koppeln.
 */
export function rememberCertificate(printerId: string, health: ServiceHealth | null): void {
  if (!health) {
    return;
  }
  if (health.certificate === undefined) {
    reported.delete(printerId);
  } else {
    reported.set(printerId, health.certificate);
  }
}

/**
 * Das zuletzt gemeldete Zertifikat: undefined, wenn der Pi in dieser Sitzung nichts gemeldet hat;
 * null, wenn er ohne HTTPS läuft.
 */
export function reportedCertificate(printerId: string): ServiceCertificate | null | undefined {
  return reported.get(printerId);
}

/** Vergisst alles Gemeldete (Tests). */
export function forgetCertificates(): void {
  reported.clear();
}
