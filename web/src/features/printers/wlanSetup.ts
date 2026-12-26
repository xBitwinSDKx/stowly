/**
 * Das eigene WLAN eines Pi einrichten, ändern und entfernen (seit 0.9.0), ohne React: der Auftrag aus den Feldern, der
 * Vorschlag für das Passwort, der Inhalt des QR-Codes und die Sätze zu dem, was dabei schiefgeht.
 *
 * Kein Satz hier nennt das Passwort. Es lebt nur im offenen Dialog (PiNetwork.tsx).
 */
import {
  cleanText,
  isCoreError,
  isHttps,
  wlanNameError,
  wlanPasswordError,
  type CoreError,
  type Printer,
  type PrinterProblem,
  type ServiceCertificate,
  type ServiceNetwork,
  type ServiceNetworkSetup,
} from "@/contract";
import { errorText } from "@/ui";

import { OWN_WLAN_GONE, problemText } from "./model";

/** Der vorgeschlagene Name beim ersten Einrichten. */
export const DEFAULT_SSID = "Stowly-Drucker";

/** Ohne i, l, o, 0 und 1: beim Abtippen nicht zu verwechseln. Bei 31 Zeichen bringen 16 davon 79 Bit. */
const ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789";
const SUGGESTED_LENGTH = 16;

/** Ein Vorschlag für das Passwort: 16 zufällige Zeichen in Vierergruppen. */
export function suggestPassword(): string {
  let text = "";
  while (text.length < SUGGESTED_LENGTH) {
    for (const byte of crypto.getRandomValues(new Uint8Array(SUGGESTED_LENGTH))) {
      // Der 32. Wert hat kein Zeichen und fällt weg; umgerechnet käme eines doppelt so oft vor.
      const char = ALPHABET[byte & 31];
      if (char !== undefined && text.length < SUGGESTED_LENGTH) {
        text += char;
      }
    }
  }
  return text.replace(/(.{4})(?=.)/g, "$1-");
}

/** Der Inhalt des QR-Codes, mit dem ein Handy dem WLAN beitritt; derselbe wie bei access-point.sh. */
export function wifiQr(ssid: string, password: string): string {
  const escaped = (text: string) => text.replace(/[\\;,:"]/g, "\\$&");
  return `WIFI:T:WPA;S:${escaped(ssid)};P:${escaped(password)};;`;
}

/** Was im Formular steht. Bei Kanal und Land heißt "" die Vorgabe des Pi, beim Ändern „wie bisher“. */
export interface WlanDraft {
  ssid: string;
  password: string;
  channel: string;
  country: string;
}

/**
 * Der Auftrag aus den Feldern. Beim Ändern (`current`: der jetzige Name) steht darin nur, was sich ändert; ein leeres
 * Feld heißt „bleibt“, denn was fehlt, behält der Pi. Beim ersten Mal (`current` null) gehören Name und Passwort dazu.
 */
export function setupRequest(draft: WlanDraft, current: string | null): ServiceNetworkSetup {
  const ssid = cleanText(draft.ssid);
  const first = current === null;
  return {
    // Ein Name aus access-point.sh kann ein Leerzeichen am Rand haben: Nicht angefasst, bleibt er so.
    ...(first || (ssid !== "" && ssid !== current && draft.ssid !== current) ? { ssid } : {}),
    ...(first || draft.password !== "" ? { password: draft.password } : {}),
    ...(draft.channel === "" ? {} : { channel: Number(draft.channel) }),
    ...(draft.country === "" ? {} : { country: draft.country }),
  };
}

/** Was an Name und Passwort nicht stimmt, je Feld; null heißt in Ordnung, auch bei einem Feld, das nicht mitgeht. */
export function setupErrors(request: ServiceNetworkSetup): { ssid: string | null; password: string | null } {
  return {
    ssid: request.ssid === undefined ? null : wlanNameError(request.ssid),
    password: request.password === undefined ? null : wlanPasswordError(request.password),
  };
}

/**
 * Warum dieses Gerät den Pi gerade nicht über https erreicht, und was hilft. `repair`: neu koppeln; sonst fehlt dem
 * Gerät das Vertrauen in das Zertifikat.
 * @param certificate was der Pi eben gemeldet hat; null: HTTPS ist dort aus
 */
export function httpsAdvice(printer: Pick<Printer, "direct">, certificate: ServiceCertificate | null | undefined): { text: string; repair: boolean } {
  if (certificate === null) {
    return { text: "Am Pi ist HTTPS aus, und ein Passwort schickt Stowly nie unverschlüsselt. Neu koppeln schaltet HTTPS ein; Token und Drucker bleiben.", repair: true };
  }
  const urls = printer.direct?.urls ?? [];
  if (!urls.some((url) => isHttps(url))) {
    return { text: "Bei diesem Drucker fehlt die https-Adresse des Pi, und ein Passwort schickt Stowly nie unverschlüsselt. Neu koppeln trägt sie ein; Token und Drucker bleiben.", repair: true };
  }
  if (!isHttps(urls[0] ?? null)) {
    // Beim Prüfen gilt die erste Adresse, die antwortet: Hinter http kommt https nie an die Reihe, auch mit Vertrauen nicht.
    return {
      text: "Bei diesem Drucker steht die http-Adresse des Pi vor der https-Adresse, und es gilt die erste, die antwortet. Unter „Bearbeiten“ die https-Adresse nach vorn setzen und noch einmal „Verbindung prüfen“, oder neu koppeln.",
      repair: true,
    };
  }
  return {
    text: "Dieses Gerät erreicht den Pi gerade nur unverschlüsselt (http), und so schickt Stowly kein Passwort. Entweder dem Zertifikat des Pi auf diesem Gerät vertrauen (unten) und noch einmal „Verbindung prüfen“, oder ein Gerät nehmen, das den Pi schon über https erreicht.",
    repair: false,
  };
}

/** Wie der Knopf heißt, der den Auftrag schickt; die Sätze nennen ihn beim Namen. */
export type SetupAction = "Einrichten" | "Speichern" | "Entfernen";

/**
 * Der Pi war nicht zu erreichen (`offline` mit `details.problem`): der Grund, und was erst danach wieder geht. Ohne
 * eigenen Satz hieße es „Der Server ist nicht erreichbar“, und um den geht es hier nicht.
 */
export function unreachableText(error: CoreError, printer: Pick<Printer, "connection">, action: SetupAction | "Umschalten"): string {
  const problem = error.details.problem;
  if (problem === "not_verified") {
    return "Der Pi hat das Token dieses Druckers nicht angenommen. Das Token unter „Bearbeiten“ prüfen oder den Pi neu koppeln.";
  }
  const title = typeof problem === "string" ? problemText(problem as PrinterProblem, printer, window.location.origin, error.message).title : error.message;
  return `${title} ${action} geht erst, wenn „Verbindung prüfen“ den Pi wieder erreicht.`;
}

/** Fehlen in diesem Auftrag Name oder Passwort? Das geht nur, solange der Pi seine bisherigen noch hat. */
function relies(request: ServiceNetworkSetup): boolean {
  return request.remove !== true && (request.ssid === undefined || request.password === undefined);
}

function setupConflictText(reason: unknown, message: string, request: ServiceNetworkSetup, action: SetupAction): string {
  switch (reason) {
    case "own_active":
      return "Der Pi ist gerade in seinem eigenen WLAN. Einrichten, ändern und entfernen geht nur im Heim-WLAN: erst umschalten.";
    case "switching":
      return `Der Pi arbeitet noch an einem anderen Auftrag. Kurz warten, dann noch einmal auf „${action}“ tippen.`;
    case "takeover_unfinished":
      return "Auf dem Pi ist noch das eigene WLAN aus Stowly 0.7 eingerichtet. Erst dort install.sh noch einmal laufen lassen (pi/README.md, „Aus 0.7.x“).";
    case "setup_failed":
      return relies(request)
        ? "Der Pi konnte die Angaben nicht speichern. Geändert ist nichts. Hilft ein Neustart des Pi nicht, das eigene WLAN entfernen und neu einrichten."
        : "Der Pi konnte die Angaben nicht auf seine Speicherkarte schreiben. Geändert ist nichts. Hilft ein Neustart des Pi nicht, ist womöglich die Karte defekt.";
    case "unavailable":
      return "Der Pi nimmt gerade keine Aufträge an. Ein Neustart des Pi hilft meist.";
    default:
      return message.trim() === "" ? "Der Pi hat die Angaben nicht übernommen." : `Der Pi hat die Angaben nicht übernommen: ${message}`;
  }
}

/** Ein Fehler beim Einrichten, Ändern oder Entfernen als Satz, wenn feststeht, dass nichts gespeichert ist. */
export function setupErrorText(error: unknown, printer: Pick<Printer, "connection">, request: ServiceNetworkSetup, action: SetupAction): string {
  if (isCoreError(error, "offline")) {
    // Bis hierher kam nur, wen der Pi eben noch über https erreichte: Dann ist er eher weg, als dass das Vertrauen fehlt.
    return error.details.problem === "certificate"
      ? `Über https ist der Pi gerade nicht zu erreichen: Er ist aus oder in einem anderen WLAN, oder dieses Gerät vertraut seinem Zertifikat nicht. ${action} geht erst, wenn „Verbindung prüfen“ ihn wieder über https erreicht.`
      : unreachableText(error, printer, action);
  }
  if (isCoreError(error, "not_supported")) {
    return "Das kann erst der neue Druckdienst; den Pi einmal neu koppeln.";
  }
  if (isCoreError(error, "conflict")) {
    return setupConflictText(error.details.reason, error.message, request, action);
  }
  if (isCoreError(error, "invalid")) {
    return relies(request) ? OWN_WLAN_GONE : `Der Pi hat die Angaben abgelehnt: ${error.message}`;
  }
  return errorText(error, { not_found: "Diesen Drucker gibt es nicht mehr." });
}

/** „Geschafft“: was jetzt mit dem Passwort und den Handys ist. */
export function savedText(request: ServiceNetworkSetup): string {
  if (request.password !== undefined) {
    return "Jetzt notieren: Das Passwort liegt nur auf dem Pi, und Stowly zeigt es nur jetzt.";
  }
  return request.ssid !== undefined
    ? "Das Passwort bleibt, wie es war. Nach dem Umschalten muss sich jedes Handy einmal neu verbinden."
    : "Name und Passwort bleiben, wie sie waren. Nach dem Umschalten verbinden sich die Handys von selbst wieder.";
}

/** Blieb offen, ob der Pi gespeichert hat? Er antwortete nicht rechtzeitig, oder seine Antwort ging verloren. */
export function openOutcome(error: unknown): "no_answer" | "lost" | null {
  if (isCoreError(error, "conflict") && error.details.reason === "no_answer") {
    return "no_answer";
  }
  return isCoreError(error, "offline") && error.details.lost === true ? "lost" : null;
}

/** Zeigt der Name, den der Pi auf die Nachfrage nennt, dass der Auftrag ausgeführt ist? */
export function isDone(request: ServiceNetworkSetup, network: ServiceNetwork): boolean {
  return request.remove === true ? network.own_ssid === null : request.ssid !== undefined && network.own_ssid === request.ssid;
}

/**
 * Der Satz, wenn auch die Nachfrage nicht zeigt, dass der Auftrag ausgeführt ist (`isDone`).
 * @param now sein WLAN auf die Nachfrage; null, wenn er auch darauf nicht antwortete
 */
export function openOutcomeText(outcome: "no_answer" | "lost", request: ServiceNetworkSetup, now: ServiceNetwork | null, action: SetupAction): string {
  const what = outcome === "no_answer" ? "Der Pi hat den Auftrag bekommen, aber nicht rechtzeitig geantwortet." : "Die Antwort des Pi kam nicht an.";
  let state: string;
  if (now === null) {
    state = "Auch auf eine Nachfrage antwortet er nicht; ob er den Auftrag ausgeführt hat, ist offen.";
  } else if (request.remove !== true && request.ssid === undefined) {
    state = "Ob er gespeichert hat, kann Stowly nicht prüfen: Passwort, Kanal und Land nennt er nicht.";
  } else {
    state = now.own_ssid === null ? "Er nennt noch kein eigenes WLAN." : `Er nennt noch „${now.own_ssid}“.`;
  }
  return `${what} ${state} Kurz warten, dann noch einmal auf „${action}“ tippen; das schadet nie.`;
}
