/**
 * Prüfregeln für das eigene WLAN eines Pi (seit 0.9.0, `PiNetworkApi.setUpNetwork`), gemeinsam für den Kern, die
 * Attrappe und den Dialog. Es sind die des Pi (`check_network_setup` in print/stowly_print/network.py): Was hier
 * durchgeht, lehnt er nicht als ungültig ab.
 *
 * Je Feld sagt eine Funktion, was daran nicht stimmt; null heißt in Ordnung. Bei falschen Zeichen nennt der Satz sie,
 * auch die des Passworts. Er ist deshalb nur für die Anzeige am eigenen Gerät da und gehört in kein Protokoll.
 */
import type { ServiceNetworkSetup } from "./api.gen";
import { cleanText, invalidInput } from "./input";

const NAME_MAX = 32;
const PASSWORD_MIN = 8;
const PASSWORD_MAX = 63;
const CHANNEL_MAX = 13;

/** Ist die Verbindung zu dieser Adresse des Pi verschlüsselt? Nur dorthin geht das Passwort (`PrinterProbe.url`, `direct.urls`). */
export function isHttps(url: string | null): boolean {
  try {
    return new URL(url ?? "").protocol === "https:";
  } catch {
    return false;
  }
}

/** Die Zeichen, die hier nicht gehen, je einmal: alles außer druckbarem ASCII. null = keine. */
function wrongCharacters(text: string): string | null {
  const wrong = [...new Set(text)].filter((char) => !/^[\x20-\x7e]$/.test(char));
  if (wrong.length === 0) {
    return null;
  }
  const named = wrong.map((char) => `„${char}“`).join(", ");
  return `${named} ${wrong.length === 1 ? "geht" : "gehen"} hier nicht. Möglich sind Buchstaben ohne Umlaute, Ziffern, Leerzeichen und Zeichen wie - . ! ?`;
}

/** Der Name des eigenen WLANs; geprüft wird er ohne Leerraum an den Rändern, und so geht er auch zum Pi. */
export function wlanNameError(value: unknown): string | null {
  const name = cleanText(value);
  if (name === "") {
    return "Bitte einen Namen eingeben.";
  }
  return wrongCharacters(name) ?? (name.length > NAME_MAX ? `Der Name ist zu lang: höchstens ${NAME_MAX} Zeichen.` : null);
}

/** Das Passwort des eigenen WLANs, genau so, wie es eingegeben ist: Leerzeichen am Rand gehören dazu. */
export function wlanPasswordError(value: unknown): string | null {
  const password = typeof value === "string" ? value : "";
  const wrong = wrongCharacters(password);
  if (wrong !== null) {
    return wrong;
  }
  if (password.length < PASSWORD_MIN) {
    return `Das Passwort ist zu kurz: mindestens ${PASSWORD_MIN} Zeichen.`;
  }
  return password.length > PASSWORD_MAX ? `Das Passwort ist zu lang: höchstens ${PASSWORD_MAX} Zeichen.` : null;
}

/** Der Kanal im Band von 2,4 GHz. */
export function wlanChannelError(value: unknown): string | null {
  return typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= CHANNEL_MAX ? null : `Erwartet ist ein Kanal von 1 bis ${CHANNEL_MAX}.`;
}

/** Das Land als Kürzel aus zwei Großbuchstaben, etwa "DE". */
export function wlanCountryError(value: unknown): string | null {
  return typeof value === "string" && /^[A-Z]{2}$/.test(value) ? null : "Erwartet ist ein Land aus zwei Großbuchstaben, etwa DE.";
}

/**
 * Prüft einen ganzen Auftrag und liefert ihn so, wie er zum Pi geht: nur, was angegeben ist, der Name gekürzt, beim
 * Entfernen nichts sonst. `isSetUp`: Auf dem Pi gibt es schon ein eigenes WLAN (`ServiceNetwork.own_ssid`). Nur dann
 * dürfen Name und Passwort fehlen; sie bleiben, wie sie sind.
 * @throws CoreError invalid (`message` ist der Satz des ersten falschen Feldes)
 */
export function checkWlanSetup(request: ServiceNetworkSetup, isSetUp: boolean): ServiceNetworkSetup {
  if (request.remove === true) {
    return { remove: true };
  }
  const { ssid = null, password = null, channel = null, country = null } = request;
  if (ssid === null && password === null && channel === null && country === null) {
    throw invalidInput("Es ist keine Änderung angegeben.");
  }
  const problem =
    (ssid === null && isSetUp ? null : wlanNameError(ssid)) ??
    (password === null && isSetUp ? null : wlanPasswordError(password)) ??
    (channel === null ? null : wlanChannelError(channel)) ??
    (country === null ? null : wlanCountryError(country));
  if (problem !== null) {
    throw invalidInput(problem);
  }
  return {
    ...(ssid === null ? {} : { ssid: cleanText(ssid) }),
    ...(password === null ? {} : { password }),
    ...(channel === null ? {} : { channel }),
    ...(country === null ? {} : { country }),
  };
}
