/**
 * Sätze des Kerns zum Drucken. Die Oberfläche hat zu jedem Wert eigene Texte; diese hier sind
 * der Rückfall in `PrinterProbe.error` und `PrintFlushReport.problems[].message`.
 */
import type { PrinterProblem } from "@/contract/core";

export const PROBLEM_TEXTS: Record<PrinterProblem | "no_printer", string> = {
  offline: "Der Server ist nicht erreichbar.",
  unavailable: "Der Server antwortet, sein Druckdienst aber nicht. Der Grund steht im Log des Servers.",
  unreachable: "Der Druckdienst antwortet auf keiner seiner Adressen. Ist das Gerät im WLAN des Druckers?",
  certificate: "Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.",
  mixed_content: "Der Browser sperrt die http-Adresse des Pi, weil diese Seite über HTTPS läuft.",
  permission: "Der Browser hat dieser Seite den Zugriff auf das lokale Netzwerk verwehrt. Erlauben lässt er sich in den Einstellungen des Browsers für diese Seite.",
  blocked: "Der Druckdienst antwortet, lässt diese App aber nicht zu: Ihre Adresse fehlt in seiner Konfiguration.",
  not_verified: "Unter der Adresse antwortet kein Stowly-Druckdienst, der dieses Token kennt.",
  unknown_printer: "Der Druckdienst kennt diesen Drucker nicht.",
  insecure_context: "Direkt drucken geht nur, wenn Stowly über HTTPS geöffnet ist.",
  outdated: "Der Druckdienst auf dem Pi ist zu alt für dieses Papier. Neu koppeln aktualisiert ihn.",
  no_printer: "Diesen Etiketten ist kein Drucker zugeordnet.",
};

/**
 * Seit 0.8.0: was dem Druckdienst fehlt, je Format der Vorlagen. Format 2 behält den Satz von
 * `PROBLEM_TEXTS.outdated`; ab Format 3 nennt der Satz, was fehlt, und die Version, falls bekannt.
 */
export function outdatedText(schema: number, version: string | null): string {
  if (schema >= 3) {
    const named = version?.trim() ? version.trim() : "auf dem Pi";
    return `Der Druckdienst ${named} kann noch keine gedrehten Etiketten. Neu koppeln aktualisiert ihn.`;
  }
  return PROBLEM_TEXTS.outdated;
}

export const PRINT_TEXTS = {
  not_cancellable: "Das Etikett wird schon gedruckt und lässt sich nicht mehr verwerfen.",
  not_pending: "Das Etikett ist nicht mehr ausstehend.",
  cancel_offline: "Der Druckdienst ist nicht erreichbar. Das Etikett wartet dort und lässt sich erst verwerfen, wenn er wieder antwortet.",
  cancel_lost: "Der Druckdienst kennt das Etikett nicht mehr. Ob es gedruckt wurde, ist offen.",
  no_job: "Das Etikett gibt es nicht.",
  no_image: "Zu diesem Etikett gibt es kein Bild.",
  image_offline: "Der Druckdienst ist nicht erreichbar.",
  preview_offline: "Die Vorschau braucht den Server, und er ist nicht erreichbar.",
  preview_failed: "Das Etikett lässt sich so nicht darstellen.",
  no_template: "Die Vorlage für dieses Etikett fehlt noch. Sie kommt mit dem nächsten Abgleich.",
  handoff_only_direct: "Die Seite des Druckdienstes gibt es nur bei einem direkten Drucker.",
  handoff_nothing: "Für diesen Drucker steht kein eigenes Etikett aus.",
  handoff_maybe_sent:
    "Die ausstehenden Etiketten dieses Druckers sind vielleicht schon beim Drucker angekommen und gehen deshalb nicht über die Seite des Druckdienstes. Erst klären: noch einmal drucken lassen, sobald der Drucker erreichbar ist, oder die Etiketten verwerfen.",
} as const;

/** Seit 0.8.0: Sätze des Kerns zum WLAN des Pi (`printers.network`), Rückfall für die Oberfläche. */
export const NETWORK_TEXTS = {
  only_direct: "Das WLAN umschalten geht nur bei einem Pi, der direkt druckt.",
  nothing: "Es ist weder ein WLAN noch eine Reichweite gewählt.",
  lost: "Die Antwort des Pi kam nicht an. Ob er den Auftrag bekommen hat, ist offen.",
  not_supported: "Der Druckdienst auf dem Pi kann das WLAN nicht umschalten. Neu koppeln aktualisiert ihn.",
  conflict: "Der Pi schaltet sein WLAN gerade nicht um.",
  invalid: "Der Pi hat den Auftrag nicht verstanden.",
  failed: "Der Pi konnte den Auftrag nicht annehmen.",
} as const;

/** Seit 0.9.0: dasselbe für das Einrichten des eigenen WLANs (`printers.setUpNetwork`). */
export const NETWORK_SETUP_TEXTS = {
  only_direct: "Ein eigenes WLAN gibt es nur bei einem Pi, der direkt druckt.",
  https_required: "Einrichten und ändern geht nur über eine sichere Verbindung (https) zum Pi.",
  lost: "Die Antwort des Pi kam nicht an. Ob er die Angaben übernommen hat, ist offen.",
  not_supported: "Der Druckdienst auf dem Pi kann das eigene WLAN nicht einrichten. Neu koppeln aktualisiert ihn.",
  conflict: "Der Pi nimmt die Angaben zum eigenen WLAN gerade nicht an.",
  invalid: "Der Pi hat die Angaben abgelehnt.",
  failed: "Der Pi konnte die Angaben nicht annehmen.",
} as const;
