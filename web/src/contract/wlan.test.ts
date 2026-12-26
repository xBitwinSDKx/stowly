/** Prüfregeln für das eigene WLAN des Pi: die Grenzen je Feld und der ganze Auftrag. */
import { describe, expect, it } from "vitest";

import { CoreError } from "./errors";
import { checkWlanSetup, isHttps, wlanChannelError, wlanCountryError, wlanNameError, wlanPasswordError } from "./wlan";

const POSSIBLE = "Möglich sind Buchstaben ohne Umlaute, Ziffern, Leerzeichen und Zeichen wie - . ! ?";

describe("Name", () => {
  it("hat 1 bis 32 Zeichen, ohne Leerraum am Rand gezählt", () => {
    expect(wlanNameError("Stowly-Keller")).toBeNull();
    expect(wlanNameError("K")).toBeNull();
    expect(wlanNameError(`  ${"a".repeat(32)} `)).toBeNull();
    expect(wlanNameError("a".repeat(33))).toBe("Der Name ist zu lang: höchstens 32 Zeichen.");
    for (const empty of ["", "   ", null, undefined]) {
      expect(wlanNameError(empty)).toBe("Bitte einen Namen eingeben.");
    }
  });

  it("nennt die Zeichen, die nicht gehen, je einmal und vor der Länge", () => {
    expect(wlanNameError("Küche")).toBe(`„ü“ geht hier nicht. ${POSSIBLE}`);
    expect(wlanNameError("Küche’s über 🙂")).toBe(`„ü“, „’“, „🙂“ gehen hier nicht. ${POSSIBLE}`);
    expect(wlanNameError("ß".repeat(40))).toBe(`„ß“ geht hier nicht. ${POSSIBLE}`);
  });
});

describe("Passwort", () => {
  it("hat 8 bis 63 Zeichen; Leerzeichen am Rand zählen mit", () => {
    expect(wlanPasswordError("a".repeat(8))).toBeNull();
    expect(wlanPasswordError("a".repeat(63))).toBeNull();
    expect(wlanPasswordError(" abcdef ")).toBeNull();
    for (const short of ["", "abcdefg", " abcde ", null, undefined]) {
      expect(wlanPasswordError(short)).toBe("Das Passwort ist zu kurz: mindestens 8 Zeichen.");
    }
    expect(wlanPasswordError("a".repeat(64))).toBe("Das Passwort ist zu lang: höchstens 63 Zeichen.");
  });

  it("nimmt jedes druckbare ASCII-Zeichen und sonst keines", () => {
    let printable = "";
    for (let code = 0x20; code <= 0x7e; code += 1) {
      printable += String.fromCharCode(code);
    }
    expect(printable).toHaveLength(95);
    expect(wlanPasswordError(printable.slice(0, 63))).toBeNull();
    expect(wlanPasswordError(printable.slice(63))).toBeNull();
    for (const char of ["\n", "\t", "\u007f", "\u00a0", "ä", "’"]) {
      expect(wlanPasswordError(`abcdefgh${char}`), JSON.stringify(char)).toBe(`„${char}“ geht hier nicht. ${POSSIBLE}`);
    }
    // Auch hier vor der Länge: Wer es verlängert, tippt das Zeichen sonst noch einmal.
    expect(wlanPasswordError("Käse")).toBe(`„ä“ geht hier nicht. ${POSSIBLE}`);
  });
});

describe("Kanal und Land", () => {
  it("kennt die Kanäle 1 bis 13", () => {
    for (const channel of [1, 6, 13]) {
      expect(wlanChannelError(channel)).toBeNull();
    }
    for (const channel of [0, 14, 6.5, Number.NaN, "6", null]) {
      expect(wlanChannelError(channel), String(channel)).toBe("Erwartet ist ein Kanal von 1 bis 13.");
    }
  });

  it("kennt ein Land an zwei Großbuchstaben", () => {
    for (const country of ["DE", "AT"]) {
      expect(wlanCountryError(country)).toBeNull();
    }
    for (const country of ["de", "D", "DEU", "ÄÖ", "DE\n", "", null]) {
      expect(wlanCountryError(country), JSON.stringify(country)).toBe("Erwartet ist ein Land aus zwei Großbuchstaben, etwa DE.");
    }
  });
});

describe("Weg", () => {
  it("gilt nur über https als sicher", () => {
    for (const url of ["https://10.71.83.1:8443", "HTTPS://stowly-pi.local:8443/"]) {
      expect(isHttps(url), url).toBe(true);
    }
    for (const url of ["http://10.71.83.1:8080", "http://localhost:8080", "10.71.83.1:8443", "https", "", null]) {
      expect(isHttps(url), String(url)).toBe(false);
    }
  });
});

describe("Ganzer Auftrag", () => {
  const PASSWORD = "Kellerregal-2026";
  const invalid = (message: string) => new CoreError("invalid", message);

  it("verlangt Name und Passwort nur beim ersten Mal", () => {
    expect(checkWlanSetup({ ssid: "Stowly-Keller", password: PASSWORD }, false)).toEqual({ ssid: "Stowly-Keller", password: PASSWORD });
    expect(() => checkWlanSetup({ password: PASSWORD }, false)).toThrow(invalid("Bitte einen Namen eingeben."));
    expect(() => checkWlanSetup({ ssid: "Stowly-Keller" }, false)).toThrow(invalid("Das Passwort ist zu kurz: mindestens 8 Zeichen."));
    expect(checkWlanSetup({ password: PASSWORD }, true)).toEqual({ password: PASSWORD });
    expect(checkWlanSetup({ ssid: "Stowly-Keller" }, true)).toEqual({ ssid: "Stowly-Keller" });
    expect(checkWlanSetup({ channel: 11 }, true)).toEqual({ channel: 11 });
  });

  it("schickt nur, was angegeben ist: den Namen gekürzt, das Passwort unverändert, beim Entfernen nichts sonst", () => {
    expect(checkWlanSetup({ ssid: " Stowly-Keller ", password: ` ${PASSWORD} `, channel: null, country: "AT", remove: false }, true)).toStrictEqual({
      ssid: "Stowly-Keller",
      password: ` ${PASSWORD} `,
      country: "AT",
    });
    expect(checkWlanSetup({ remove: true, ssid: "x", password: "kurz" }, false)).toStrictEqual({ remove: true });
  });

  it("lehnt einen leeren Auftrag und jedes falsche Feld ab", () => {
    for (const isSetUp of [false, true]) {
      expect(() => checkWlanSetup({}, isSetUp)).toThrow(invalid("Es ist keine Änderung angegeben."));
      expect(() => checkWlanSetup({ ssid: null, password: null, channel: null, country: null, remove: false }, isSetUp)).toThrow(invalid("Es ist keine Änderung angegeben."));
    }
    expect(() => checkWlanSetup({ ssid: "  " }, true)).toThrow(invalid("Bitte einen Namen eingeben."));
    expect(() => checkWlanSetup({ password: "" }, true)).toThrow(invalid("Das Passwort ist zu kurz: mindestens 8 Zeichen."));
    expect(() => checkWlanSetup({ channel: 14 }, true)).toThrow(invalid("Erwartet ist ein Kanal von 1 bis 13."));
    expect(() => checkWlanSetup({ country: "de" }, true)).toThrow(invalid("Erwartet ist ein Land aus zwei Großbuchstaben, etwa DE."));
  });
});
