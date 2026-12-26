/**
 * Das eigene WLAN eines Pi, ohne React: der Vorschlag für das Passwort, der Inhalt des QR-Codes, der Auftrag aus den
 * Feldern und ein Satz zu jedem Ausgang.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { CoreError, wlanPasswordError, type CoreErrorCode, type ServiceNetwork, type ServiceNetworkSetup } from "@/contract";

import {
  httpsAdvice,
  isDone,
  openOutcome,
  openOutcomeText,
  savedText,
  setupErrors,
  setupErrorText,
  setupRequest,
  suggestPassword,
  unreachableText,
  wifiQr,
  type SetupAction,
  type WlanDraft,
} from "./wlanSetup";

const PI = { connection: "direct" } as const;
const HOME: ServiceNetwork = { mode: "home", address: "192.168.1.20", own_ssid: "Stowly-Keller", power: "normal", switching: false, persistent: true, error: null, can_set_up: true };
const PASSWORD = "erfunden-7392";
/** Der ganze Auftrag beim Einrichten; einer, der sich auf das verlässt, was der Pi schon hat; Entfernen. */
const FULL: ServiceNetworkSetup = { ssid: "Stowly-Drucker", password: PASSWORD };
const PASSWORD_ONLY: ServiceNetworkSetup = { password: PASSWORD };
const REMOVE: ServiceNetworkSetup = { remove: true };

function failure(code: CoreErrorCode, message = "Satz des Pi.", details: Record<string, unknown> = {}): CoreError {
  return new CoreError(code, message, details);
}

/** Legt fest, welche Bytes der Zufall liefert: der Reihe nach diese Werte, danach von vorn. */
function fixRandom(values: readonly number[]): void {
  let next = 0;
  vi.spyOn(crypto, "getRandomValues").mockImplementation((array) => {
    const bytes = array as unknown as Uint8Array;
    for (let index = 0; index < bytes.length; index += 1) {
      bytes[index] = values[next % values.length] ?? 0;
      next += 1;
    }
    return array;
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Vorschlag für das Passwort", () => {
  it("hat 16 Zeichen in Vierergruppen und geht durch die Prüfung des Feldes", () => {
    const password = suggestPassword();
    expect(password).toMatch(/^[a-z2-9]{4}(-[a-z2-9]{4}){3}$/);
    expect(wlanPasswordError(password)).toBeNull();
  });

  it("nimmt nur Zeichen, die sich beim Abtippen nicht verwechseln lassen", () => {
    const characters = Array.from({ length: 31 }, (_, value) => {
      fixRandom([value]);
      const plain = suggestPassword().replaceAll("-", "");
      vi.restoreAllMocks();
      expect(new Set(plain).size).toBe(1);
      return plain[0];
    });
    expect(characters.join("")).toBe("abcdefghjkmnpqrstuvwxyz23456789");
  });

  it("zählt von jedem Byte nur fünf Bit und lässt den Wert ohne Zeichen weg, statt ein anderes öfter zu nehmen", () => {
    fixRandom([31, 0, 63, 33, 255, 66, 3]);
    expect(suggestPassword()).toBe("abcd-abcd-abcd-abcd");
  });
});

describe("QR-Code des WLANs", () => {
  it("steht im Format, das Handys kennen", () => {
    expect(wifiQr("Stowly-Keller", "abcd-efgh")).toBe("WIFI:T:WPA;S:Stowly-Keller;P:abcd-efgh;;");
  });

  it("maskiert Rückstrich, Semikolon, Komma, Doppelpunkt und Anführungszeichen, sonst nichts", () => {
    expect(wifiQr('a\\b;c,d:e"f', "\\;,:\"")).toBe('WIFI:T:WPA;S:a\\\\b\\;c\\,d\\:e\\"f;P:\\\\\\;\\,\\:\\";;');
    expect(wifiQr("Haus & Hof!", "x y=z#1'$%")).toBe("WIFI:T:WPA;S:Haus & Hof!;P:x y=z#1'$%;;");
  });
});

describe("Auftrag aus den Feldern", () => {
  const draft = (changes: Partial<WlanDraft> = {}): WlanDraft => ({ ssid: "", password: "", channel: "", country: "", ...changes });

  it("trägt beim ersten Mal Name und Passwort, auch leer: Die Prüfung sagt dann, was fehlt", () => {
    expect(setupRequest(draft({ ssid: " Stowly-Drucker ", password: " mit Rand " }), null)).toEqual({ ssid: "Stowly-Drucker", password: " mit Rand " });
    expect(setupRequest(draft({ ssid: "Stowly-Drucker", password: PASSWORD, channel: "11", country: "AT" }), null)).toEqual({
      ssid: "Stowly-Drucker",
      password: PASSWORD,
      channel: 11,
      country: "AT",
    });
    const empty = setupRequest(draft(), null);
    expect(empty).toEqual({ ssid: "", password: "" });
    expect(setupErrors(empty)).toEqual({ ssid: "Bitte einen Namen eingeben.", password: "Das Passwort ist zu kurz: mindestens 8 Zeichen." });
  });

  it("trägt beim Ändern nur, was sich ändert; leer oder unverändert heißt „bleibt“", () => {
    const change = (changes: Partial<WlanDraft>) => setupRequest(draft({ ssid: "Stowly-Keller", ...changes }), "Stowly-Keller");
    expect(change({})).toEqual({});
    expect(change({ ssid: "" })).toEqual({});
    expect(change({ ssid: " Stowly-Keller " })).toEqual({});
    expect(change({ ssid: "Stowly-Vorrat" })).toEqual({ ssid: "Stowly-Vorrat" });
    expect(change({ password: PASSWORD })).toEqual({ password: PASSWORD });
    expect(change({ channel: "1" })).toEqual({ channel: 1 });
    expect(change({ country: "CH" })).toEqual({ country: "CH" });
  });

  it("benennt ein WLAN mit einem Leerzeichen am Rand des Namens nicht ungefragt um", () => {
    for (const current of ["Stowly-Keller ", " Stowly-Keller"]) {
      expect(setupRequest(draft({ ssid: current, channel: "11" }), current)).toEqual({ channel: 11 });
      expect(setupRequest(draft({ ssid: "Stowly-Keller" }), current)).toEqual({ ssid: "Stowly-Keller" });
    }
  });

  it("prüft die Grenzen der Felder, die mitgehen, und nur dieser", () => {
    expect(setupErrors({})).toEqual({ ssid: null, password: null });
    expect(setupErrors({ channel: 6 })).toEqual({ ssid: null, password: null });
    expect(setupErrors({ ssid: "x", password: "x".repeat(8) })).toEqual({ ssid: null, password: null });
    expect(setupErrors({ ssid: "x".repeat(32), password: "x".repeat(63) })).toEqual({ ssid: null, password: null });
    expect(setupErrors({ ssid: "x".repeat(33), password: "x".repeat(64) })).toEqual({
      ssid: "Der Name ist zu lang: höchstens 32 Zeichen.",
      password: "Das Passwort ist zu lang: höchstens 63 Zeichen.",
    });
    expect(setupErrors({ password: "x".repeat(7) }).password).toBe("Das Passwort ist zu kurz: mindestens 8 Zeichen.");
    expect(setupErrors({ ssid: "Küche" }).ssid).toMatch(/^„ü“ geht hier nicht\./);
  });
});

describe("Ohne https", () => {
  const direct = (...urls: string[]) => ({ direct: { urls, token: "erfunden", printer: "keller" } });

  it("nennt den Grund und bietet Neu koppeln nur an, wo es hilft", () => {
    const both = direct("https://10.71.83.1:8443", "http://10.71.83.1:8080");
    // Der Pi meldet kein Zertifikat: HTTPS ist dort aus.
    expect(httpsAdvice(both, null)).toEqual({ text: expect.stringMatching(/^Am Pi ist HTTPS aus, .* Neu koppeln schaltet HTTPS ein; Token und Drucker bleiben\.$/), repair: true });
    // Er hat eines, aber der Drucker kennt nur die http-Adresse.
    const certificate = { origin: "stowly", issuer: "Stowly CA", not_after: "2028-06-30T12:00:00Z" } as const;
    expect(httpsAdvice(direct("http://10.71.83.1:8080"), certificate)).toEqual({ text: expect.stringMatching(/^Bei diesem Drucker fehlt die https-Adresse des Pi, .* Neu koppeln trägt sie ein;/), repair: true });
    // Beide Adressen, http zuerst: Dann antwortet der Pi immer dort, auch wenn das Gerät ihm vertraut.
    expect(httpsAdvice(direct("http://10.71.83.1:8080", "https://10.71.83.1:8443"), certificate)).toEqual({
      text: expect.stringMatching(/^Bei diesem Drucker steht die http-Adresse des Pi vor der https-Adresse, .* Unter „Bearbeiten“ die https-Adresse nach vorn setzen/),
      repair: true,
    });
    // Beides da, und trotzdem kam die Antwort über http: Diesem Gerät fehlt das Vertrauen. Neu koppeln änderte daran nichts.
    for (const reported of [certificate, undefined]) {
      expect(httpsAdvice(both, reported)).toEqual({ text: expect.stringMatching(/^Dieses Gerät erreicht den Pi gerade nur unverschlüsselt \(http\).* dem Zertifikat des Pi auf diesem Gerät vertrauen/), repair: false });
    }
  });
});

describe("Fehler vom Pi", () => {
  it("hat für jede Antwort einen Satz, der sagt, was zu tun ist", () => {
    const cases: [CoreError, ServiceNetworkSetup, SetupAction, string][] = [
      [failure("conflict", "x", { reason: "own_active" }), FULL, "Einrichten", "Der Pi ist gerade in seinem eigenen WLAN. Einrichten, ändern und entfernen geht nur im Heim-WLAN: erst umschalten."],
      [failure("conflict", "x", { reason: "switching" }), FULL, "Speichern", "Der Pi arbeitet noch an einem anderen Auftrag. Kurz warten, dann noch einmal auf „Speichern“ tippen."],
      [
        failure("conflict", "x", { reason: "takeover_unfinished" }),
        FULL,
        "Einrichten",
        "Auf dem Pi ist noch das eigene WLAN aus Stowly 0.7 eingerichtet. Erst dort install.sh noch einmal laufen lassen (pi/README.md, „Aus 0.7.x“).",
      ],
      [
        failure("conflict", "x", { reason: "setup_failed" }),
        FULL,
        "Einrichten",
        "Der Pi konnte die Angaben nicht auf seine Speicherkarte schreiben. Geändert ist nichts. Hilft ein Neustart des Pi nicht, ist womöglich die Karte defekt.",
      ],
      // Fehlt am Pi das bisherige Passwort, scheitert ebenso, was sich darauf verlässt; neu einrichten hilft dann.
      [
        failure("conflict", "x", { reason: "setup_failed" }),
        { ssid: "Stowly-Vorrat" },
        "Speichern",
        "Der Pi konnte die Angaben nicht speichern. Geändert ist nichts. Hilft ein Neustart des Pi nicht, das eigene WLAN entfernen und neu einrichten.",
      ],
      [failure("conflict", "x", { reason: "setup_failed" }), REMOVE, "Entfernen", "Der Pi konnte die Angaben nicht auf seine Speicherkarte schreiben. Geändert ist nichts. Hilft ein Neustart des Pi nicht, ist womöglich die Karte defekt."],
      [failure("conflict", "x", { reason: "unavailable" }), FULL, "Einrichten", "Der Pi nimmt gerade keine Aufträge an. Ein Neustart des Pi hilft meist."],
      // Ein Grund, den diese App noch nicht kennt: der Satz des Pi.
      [failure("conflict", "Die Karte ist voll.", { reason: "neu" }), FULL, "Einrichten", "Der Pi hat die Angaben nicht übernommen: Die Karte ist voll."],
      [failure("conflict", ""), FULL, "Einrichten", "Der Pi hat die Angaben nicht übernommen."],
      [failure("invalid", "Das Land kennt der Pi nicht."), FULL, "Einrichten", "Der Pi hat die Angaben abgelehnt: Das Land kennt der Pi nicht."],
      [
        failure("invalid", "Name und Passwort fehlen."),
        PASSWORD_ONLY,
        "Speichern",
        "Auf dem Pi ist kein eigenes WLAN mehr eingerichtet. „Verbindung prüfen“, dann unter „WLAN des Pi …“ einrichten.",
      ],
      [failure("not_supported"), FULL, "Einrichten", "Das kann erst der neue Druckdienst; den Pi einmal neu koppeln."],
      [failure("not_found"), FULL, "Einrichten", "Diesen Drucker gibt es nicht mehr."],
      [
        failure("offline", "x", { problem: "certificate" }),
        FULL,
        "Einrichten",
        "Über https ist der Pi gerade nicht zu erreichen: Er ist aus oder in einem anderen WLAN, oder dieses Gerät vertraut seinem Zertifikat nicht. Einrichten geht erst, wenn „Verbindung prüfen“ ihn wieder über https erreicht.",
      ],
      [
        failure("offline", "x", { problem: "unreachable" }),
        FULL,
        "Speichern",
        "Der Druckdienst antwortet auf keiner Adresse. Speichern geht erst, wenn „Verbindung prüfen“ den Pi wieder erreicht.",
      ],
      [failure("offline", "x", { problem: "not_verified" }), REMOVE, "Entfernen", "Der Pi hat das Token dieses Druckers nicht angenommen. Das Token unter „Bearbeiten“ prüfen oder den Pi neu koppeln."],
    ];
    for (const [error, request, action, text] of cases) {
      const name = `${error.code} ${String(error.details.reason ?? error.details.problem ?? "")} ${action}`;
      expect(setupErrorText(error, PI, request, action), name).toBe(text);
    }
  });

  it("nimmt ohne bekannten Grund den Satz des Kerns", () => {
    expect(unreachableText(failure("offline", "Der Pi antwortet nicht."), PI, "Umschalten")).toBe("Der Pi antwortet nicht. Umschalten geht erst, wenn „Verbindung prüfen“ den Pi wieder erreicht.");
  });
});

describe("Offen, ob der Pi gespeichert hat", () => {
  it("ist es nur, wenn er nicht rechtzeitig antwortete oder seine Antwort verloren ging", () => {
    expect(openOutcome(failure("conflict", "x", { reason: "no_answer" }))).toBe("no_answer");
    expect(openOutcome(failure("offline", "x", { problem: "unreachable", lost: true }))).toBe("lost");
    // Kam der Auftrag gar nicht erst an, ist nichts offen.
    expect(openOutcome(failure("offline", "x", { problem: "unreachable" }))).toBeNull();
    expect(openOutcome(failure("conflict", "x", { reason: "setup_failed" }))).toBeNull();
    expect(openOutcome(new Error("x"))).toBeNull();
  });

  it("zeigt nur der Name: beim Einrichten und Umbenennen der neue, beim Entfernen keiner", () => {
    expect(isDone(FULL, { ...HOME, own_ssid: "Stowly-Drucker" })).toBe(true);
    expect(isDone(FULL, HOME)).toBe(false);
    expect(isDone(FULL, { ...HOME, own_ssid: null })).toBe(false);
    expect(isDone(PASSWORD_ONLY, HOME)).toBe(false);
    expect(isDone({ channel: 11 }, HOME)).toBe(false);
    expect(isDone(REMOVE, { ...HOME, own_ssid: null })).toBe(true);
    expect(isDone(REMOVE, HOME)).toBe(false);
  });

  it("sagt, was der Pi stattdessen nennt oder was sich nicht prüfen lässt, und rät, es noch einmal zu versuchen", () => {
    const unset: ServiceNetwork = { ...HOME, own_ssid: null };
    const again = (action: SetupAction) => `Kurz warten, dann noch einmal auf „${action}“ tippen; das schadet nie.`;
    const late = "Der Pi hat den Auftrag bekommen, aber nicht rechtzeitig geantwortet.";
    expect(openOutcomeText("no_answer", FULL, unset, "Einrichten")).toBe(`${late} Er nennt noch kein eigenes WLAN. ${again("Einrichten")}`);
    expect(openOutcomeText("no_answer", { ssid: "Stowly-Vorrat" }, HOME, "Speichern")).toBe(`${late} Er nennt noch „Stowly-Keller“. ${again("Speichern")}`);
    expect(openOutcomeText("lost", REMOVE, HOME, "Entfernen")).toBe(`Die Antwort des Pi kam nicht an. Er nennt noch „Stowly-Keller“. ${again("Entfernen")}`);
    for (const request of [PASSWORD_ONLY, { channel: 11 }, { country: "AT" }]) {
      expect(openOutcomeText("no_answer", request, HOME, "Speichern")).toBe(
        `${late} Ob er gespeichert hat, kann Stowly nicht prüfen: Passwort, Kanal und Land nennt er nicht. ${again("Speichern")}`,
      );
    }
    expect(openOutcomeText("lost", FULL, null, "Einrichten")).toBe(
      `Die Antwort des Pi kam nicht an. Auch auf eine Nachfrage antwortet er nicht; ob er den Auftrag ausgeführt hat, ist offen. ${again("Einrichten")}`,
    );
  });
});

describe("Geschafft", () => {
  it("bittet nur bei einem neuen Passwort, es zu notieren, und sagt, ob sich die Handys neu verbinden müssen", () => {
    expect(savedText(FULL)).toBe("Jetzt notieren: Das Passwort liegt nur auf dem Pi, und Stowly zeigt es nur jetzt.");
    expect(savedText(PASSWORD_ONLY)).toBe(savedText(FULL));
    expect(savedText({ ssid: "Stowly-Vorrat", channel: 11 })).toBe("Das Passwort bleibt, wie es war. Nach dem Umschalten muss sich jedes Handy einmal neu verbinden.");
    expect(savedText({ channel: 11 })).toBe("Name und Passwort bleiben, wie sie waren. Nach dem Umschalten verbinden sich die Handys von selbst wieder.");
  });
});

it("nennt in keinem Satz das Passwort", () => {
  const texts = [
    savedText(FULL),
    ...["own_active", "switching", "takeover_unfinished", "setup_failed", "unavailable", "https_required", "no_answer"].map((reason) =>
      setupErrorText(failure("conflict", "x", { reason }), PI, FULL, "Einrichten"),
    ),
    ...(["invalid", "not_supported", "offline", "not_found"] as const).map((code) => setupErrorText(failure(code), PI, FULL, "Einrichten")),
    ...([null, HOME] as const).map((now) => openOutcomeText("no_answer", FULL, now, "Einrichten")),
  ];
  expect(texts.filter((text) => text.includes(PASSWORD))).toEqual([]);
});
