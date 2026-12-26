/**
 * „WLAN des Pi“ auf der Attrappe: das eigene WLAN einrichten, ändern und entfernen (seit 0.9.0). Das Umschalten für
 * sich steht in PrintersPage.test.tsx, jeder Satz zu einer Antwort des Pi in wlanSetup.test.ts.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ROUTES, type PrinterContact, type ServiceNetwork } from "@/contract";
import { renderApp } from "@/app/render.test-setup";
import { PRINTER_IDS, type MockCore, type MockOptions } from "@/mock";
import { QrCode } from "@/ui/QrCode";

import { forgetCertificates } from "./reported";

/** Der Pi im Heim-WLAN, mit eigenem WLAN: Nur so lässt es sich ändern und entfernen. */
const AT_HOME: ServiceNetwork = { mode: "home", address: "192.168.1.20", own_ssid: "Stowly-Keller", power: "normal", switching: false, persistent: true, error: null };
/** Die ersten beiden Vorschläge, wenn der Zufall festliegt (`fixRandom`). */
const FIRST = "abcd-efgh-jkmn-pqrs";
const SECOND = "tuvw-xyz2-3456-789a";
const CELLAR = "Keller (Pi)";

/** Der Zufall zählt der Reihe nach hoch. */
function fixRandom(): void {
  let next = 0;
  vi.spyOn(crypto, "getRandomValues").mockImplementation((array) => {
    const bytes = array as unknown as Uint8Array;
    for (let index = 0; index < bytes.length; index += 1) {
      bytes[index] = next;
      next += 1;
    }
    return array;
  });
}

function networkButton(): HTMLElement {
  return screen.getByRole("button", { name: `WLAN des Pi: ${CELLAR}` });
}

/** Der offene Dialog mit dem, was die Tests darin tun. */
function openedDialog() {
  const element = screen.getByRole("dialog", { name: "WLAN des Pi" });
  const dialog = within(element);
  return {
    element,
    dialog,
    name: () => dialog.getByLabelText("Name des WLANs"),
    password: () => dialog.getByLabelText(/^(Neues )?Passwort$/),
    press: (label: string) => userEvent.click(dialog.getByRole("button", { name: label })),
    /** Ersetzt den Inhalt eines Feldes, ohne Zeichen für Zeichen zu tippen. */
    fill: (field: HTMLElement, text: string) => fireEvent.change(field, { target: { value: text } }),
  };
}

/** Die Drucker-Ansicht; der Pi im Keller hat eben geantwortet, und „WLAN des Pi …“ ist offen. */
async function openDialog(scenarios: MockOptions["scenarios"], prepare?: (core: MockCore) => unknown) {
  const core = renderApp({ scenarios }, ROUTES.printers);
  await screen.findByRole("heading", { name: "Drucker", level: 1 });
  await prepare?.(core);
  await userEvent.click(screen.getByRole("button", { name: `Verbindung prüfen: ${CELLAR}` }));
  const button = await screen.findByRole("button", { name: `WLAN des Pi: ${CELLAR}` });
  const setUp = vi.spyOn(core.printers, "setUpNetwork");
  const switchTo = vi.spyOn(core.printers, "network");
  fixRandom();
  await userEvent.click(button);
  return { core, setUp, switchTo, ...openedDialog() };
}

/** Noch kein eigenes WLAN: Der Dialog beginnt mit dem Einrichten. */
const openEmpty = () => openDialog(["pi-no-own-wlan"]);
/** Mit eigenem WLAN, der Pi im Heim-WLAN. */
const openAtHome = () => openDialog(["at-pi"], (core) => core.control.setPiNetwork(AT_HOME));

async function openChange() {
  const opened = await openAtHome();
  await opened.press("Name oder Passwort ändern");
  return opened;
}

/** Eingerichtet mit dem Vorschlag: die Ansicht „Geschafft“. */
async function openDone() {
  const opened = await openEmpty();
  await opened.press("Einrichten");
  await opened.dialog.findByText("Geschafft: Eigenes WLAN eingerichtet.");
  return opened;
}

/** So meldet der Browser Escape an einem modalen Dialog. */
function escape(element: HTMLElement): void {
  act(() => {
    element.dispatchEvent(new Event("cancel", { cancelable: true }));
  });
}

/** Der Inhalt eines QR-Codes lässt sich im Bild nicht lesen: Verglichen wird es mit dem, das dieser Inhalt ergibt. */
function qrPicture(root: HTMLElement): string | null | undefined {
  return Array.from(root.querySelectorAll("svg[role=img] path")).at(-1)?.getAttribute("d");
}

function expectQr(root: HTMLElement, content: string): void {
  const { container, unmount } = render(<QrCode value={content} title="Vergleich" />);
  expect(qrPicture(container)).toEqual(expect.any(String));
  expect(qrPicture(root)).toBe(qrPicture(container));
  unmount();
}

/** Jedes Attribut im Dokument, das diesen Text enthält, etwa „input[value]“. */
function attributesWith(text: string): string[] {
  return Array.from(document.querySelectorAll("*")).flatMap((node) =>
    Array.from(node.attributes)
      .filter((attribute) => attribute.value.includes(text))
      .map((attribute) => `${node.tagName.toLowerCase()}[${attribute.name}]`),
  );
}

function cellarContact(core: MockCore): PrinterContact | undefined {
  return core.printers.contacts.get()?.find((entry) => entry.printer_id === PRINTER_IDS.cellar);
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  forgetCertificates();
});

describe("Einrichten", () => {
  it("schlägt Name und Passwort vor, sagt vor den Feldern, dass es nur im Heim-WLAN geht, und schickt genau das", async () => {
    const { element, dialog, name, password, press, setUp } = await openEmpty();
    expect(name()).toHaveValue("Stowly-Drucker");
    expect(password()).toHaveValue(FIRST);
    // Sichtbar, damit man es abschreiben kann.
    expect(password()).toHaveAttribute("type", "text");
    const text = element.textContent ?? "";
    expect(text).toContain("Einrichten und ändern geht nur, solange der Pi im Heim-WLAN ist; dort bleibt er, bis du umschaltest.");
    expect(text.indexOf("solange der Pi im Heim-WLAN ist")).toBeLessThan(text.indexOf("Name des WLANs"));

    await press("Einrichten");
    expect(await dialog.findByRole("group", { name: "Name des WLANs" })).toHaveTextContent("Stowly-Drucker");
    expect(dialog.getByRole("group", { name: "Passwort des WLANs" })).toHaveTextContent(FIRST);
    expect(element).toHaveTextContent("Geschafft: Eigenes WLAN eingerichtet.Jetzt notieren: Das Passwort liegt nur auf dem Pi, und Stowly zeigt es nur jetzt.");
    expect(setUp).toHaveBeenCalledExactlyOnceWith(PRINTER_IDS.cellar, { ssid: "Stowly-Drucker", password: FIRST });
  });

  it("zeichnet die Felder für Passwortmanager und Bildschirmtastatur aus, und sichtbar merkt sich der Browser das Passwort nicht", async () => {
    const { name, password, press } = await openEmpty();
    expect(password()).toHaveAttribute("autocomplete", "off");
    await press("Passwort verbergen");
    expect(password()).toHaveAttribute("autocomplete", "new-password");
    await press("Passwort anzeigen");
    expect(password()).toHaveAttribute("autocomplete", "off");
    expect(name()).toHaveAttribute("autocomplete", "off");
    for (const field of [name(), password()]) {
      expect(field).toHaveAttribute("autocapitalize", "none");
      expect(field).toHaveAttribute("autocorrect", "off");
      expect(field).toHaveAttribute("spellcheck", "false");
    }
  });

  it("verbirgt und zeigt das Passwort und schlägt ein anderes vor", async () => {
    const { password, press } = await openEmpty();
    await press("Passwort verbergen");
    expect(password()).toHaveAttribute("type", "password");
    await press("Passwort anzeigen");
    expect(password()).toHaveAttribute("type", "text");
    await press("Anderes vorschlagen");
    expect(password()).toHaveValue(SECOND);
  });

  it("sagt, dass ein Leerzeichen am Rand zum Passwort gehört: Zu sehen ist es nicht", async () => {
    const { password, fill } = await openEmpty();
    fill(password(), "Kartoffelsalat ");
    expect(password()).toHaveAccessibleDescription("Am Rand steht ein Leerzeichen; es gehört zum Passwort.");
    fill(password(), "Kartoffel salat");
    expect(password()).toHaveAccessibleDescription(/^Ein Vorschlag von Stowly\./);
  });

  it("meldet einen Fehler erst nach dem Verlassen des Feldes, nicht beim ersten Buchstaben, und nimmt ihn gleich zurück", async () => {
    const { password, name, fill, press } = await openEmpty();
    await userEvent.clear(password());
    await userEvent.type(password(), "kurz");
    expect(password()).not.toHaveAccessibleDescription(/zu kurz/);
    await userEvent.click(name());
    expect(password()).toHaveAccessibleDescription("Das Passwort ist zu kurz: mindestens 8 Zeichen.");
    await userEvent.type(password(), "-genug");
    expect(password()).not.toHaveAccessibleDescription(/zu kurz/);
    expect(password()).toHaveAccessibleDescription(/^Ein Vorschlag von Stowly\./);

    // Ein neuer Vorschlag beginnt von vorn: Auch wer ihn überschreibt, sieht den Fehler erst nach dem Verlassen.
    fill(password(), "kurz");
    await press("Anderes vorschlagen");
    fill(password(), "neu");
    expect(password()).not.toHaveAccessibleDescription(/zu kurz/);
  });

  it("prüft beim Abschicken beide Felder mit den Sätzen des Kerns und setzt den Fokus auf das erste falsche", async () => {
    const { name, password, fill, press, setUp } = await openEmpty();
    const cases: [string, string, "name" | "password", string][] = [
      ["", FIRST, "name", "Bitte einen Namen eingeben."],
      ["x".repeat(33), FIRST, "name", "Der Name ist zu lang: höchstens 32 Zeichen."],
      ["Küche", "x", "name", "„ü“ geht hier nicht. Möglich sind Buchstaben ohne Umlaute, Ziffern, Leerzeichen und Zeichen wie - . ! ?"],
      ["Stowly-Drucker", "1234567", "password", "Das Passwort ist zu kurz: mindestens 8 Zeichen."],
      ["Stowly-Drucker", "x".repeat(64), "password", "Das Passwort ist zu lang: höchstens 63 Zeichen."],
      ["Stowly-Drucker", "Straßenbahn", "password", "„ß“ geht hier nicht. Möglich sind Buchstaben ohne Umlaute, Ziffern, Leerzeichen und Zeichen wie - . ! ?"],
    ];
    for (const [ssid, secret, wrong, text] of cases) {
      fill(name(), ssid);
      fill(password(), secret);
      await press("Einrichten");
      const field = wrong === "name" ? name() : password();
      expect(field, text).toHaveAccessibleDescription(text);
      await waitFor(() => expect(field).toHaveFocus());
    }
    // Auch das zweite falsche Feld trägt seinen Fehler.
    fill(name(), "");
    fill(password(), "x");
    await press("Einrichten");
    expect(name()).toBeInvalid();
    expect(password()).toBeInvalid();
    expect(setUp).not.toHaveBeenCalled();

    // Genau an den Grenzen geht es.
    fill(name(), "x".repeat(32));
    fill(password(), "y".repeat(63));
    await press("Einrichten");
    expect(setUp).toHaveBeenCalledExactlyOnceWith(PRINTER_IDS.cellar, { ssid: "x".repeat(32), password: "y".repeat(63) });
  });

  it("schickt Kanal und Land nur mit, wenn sie von der Vorgabe abweichen", async () => {
    const { dialog, press, setUp } = await openEmpty();
    expect(dialog.getByLabelText("Kanal")).toHaveDisplayValue("6 (Vorgabe)");
    expect(dialog.getByLabelText("Land")).toHaveDisplayValue("Deutschland (Vorgabe)");
    await userEvent.selectOptions(dialog.getByLabelText("Kanal"), "11");
    await userEvent.selectOptions(dialog.getByLabelText("Land"), "Österreich");
    await press("Einrichten");
    expect(setUp).toHaveBeenCalledExactlyOnceWith(PRINTER_IDS.cellar, { ssid: "Stowly-Drucker", password: FIRST, channel: 11, country: "AT" });
  });

  it("schickt auch über Enter ab, lässt sich beim Speichern nicht schließen und schickt nichts doppelt", async () => {
    const { element, dialog, name, press, setUp } = await openEmpty();
    let answer: (network: ServiceNetwork) => void = () => undefined;
    setUp.mockImplementation(
      () =>
        new Promise((resolve) => {
          answer = resolve;
        }),
    );
    const form = (name() as HTMLInputElement).form as HTMLFormElement;
    // Enter in einem Feld löst die Schaltfläche des Formulars aus; sie steht außerhalb, im Fuß des Dialogs.
    const submit = dialog.getByRole<HTMLButtonElement>("button", { name: "Einrichten" });
    expect(submit).toHaveAttribute("type", "submit");
    expect(submit.form).toBe(form);
    fireEvent.submit(form);
    expect(await dialog.findByRole("status")).toHaveTextContent("Der Pi speichert die Angaben. Das kann eine halbe Minute dauern.");

    fireEvent.submit(form);
    await press("Einrichten");
    expect(setUp).toHaveBeenCalledTimes(1);
    for (const label of ["Schließen", "Abbrechen", "Einrichten", "Anderes vorschlagen"]) {
      expect(dialog.getByRole("button", { name: label })).toBeUnavailable();
    }
    await userEvent.type(name(), "x");
    expect(name()).toHaveValue("Stowly-Drucker");
    escape(element);
    await userEvent.click(element);
    expect(element).toBeInTheDocument();

    act(() => answer({ ...AT_HOME, own_ssid: "Stowly-Drucker", can_set_up: true }));
    expect(await dialog.findByText("Geschafft: Eigenes WLAN eingerichtet.")).toBeInTheDocument();
  });
});

describe("Geschafft", () => {
  it("lässt sich nur über die Schaltflächen schließen", async () => {
    const { element, dialog } = await openDone();
    expect(dialog.queryByRole("button", { name: "Schließen" })).not.toBeInTheDocument();
    escape(element);
    await userEvent.click(element);
    expect(element).toBeInTheDocument();
    expect(dialog.getByRole("group", { name: "Passwort des WLANs" })).toHaveTextContent(FIRST);
  });

  it("fragt bei „Fertig“ ohne Häkchen einmal nach, statt das Passwort still zu verlieren", async () => {
    const { element, dialog, press } = await openDone();
    await press("Fertig");
    const question = screen.getByRole("dialog", { name: "Passwort nicht notiert?" });
    expect(question).toHaveTextContent("Stowly zeigt es nur jetzt, und ohne kommt kein Handy in das eigene WLAN.");
    // Der Fokus beginnt auf der sicheren Wahl.
    expect(within(question).getByRole("button", { name: "Zurück" })).toHaveFocus();
    await userEvent.click(within(question).getByRole("button", { name: "Zurück" }));
    expect(screen.queryByRole("dialog", { name: "Passwort nicht notiert?" })).not.toBeInTheDocument();
    expect(dialog.getByRole("group", { name: "Passwort des WLANs" })).toHaveTextContent(FIRST);

    await press("Fertig");
    await userEvent.click(screen.getByRole("button", { name: "Trotzdem schließen" }));
    expect(element).not.toBeInTheDocument();
    expect(networkButton()).toHaveFocus();
  });

  it("schließt mit Häkchen ohne Rückfrage", async () => {
    const { dialog, press } = await openDone();
    await userEvent.click(dialog.getByRole("checkbox", { name: "Ich habe das Passwort notiert." }));
    await press("Fertig");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("schaltet erst mit Häkchen um, in der gewählten Reichweite, und zeigt danach Passwort und QR-Code weiter", async () => {
    const { element, dialog, press, switchTo } = await openDone();
    const now = dialog.getByRole("button", { name: "Jetzt umschalten" });
    expect(now).toBeUnavailable();
    expect(dialog.getByRole("radiogroup", { name: "Reichweite" })).toBeInTheDocument();
    expect(element).toHaveTextContent("Mehr als „normal“ geht nicht");
    await userEvent.click(dialog.getByRole("radio", { name: "gering" }));
    await userEvent.click(dialog.getByRole("checkbox", { name: "Ich habe das Passwort notiert." }));
    expect(now).toBeAvailable();
    await press("Jetzt umschalten");
    expect(switchTo).toHaveBeenCalledExactlyOnceWith(PRINTER_IDS.cellar, { mode: "own", power: "low" });
    expect(await dialog.findByText(/^Der Pi wechselt jetzt ins WLAN „Stowly-Drucker“\. .* Bis das WLAN erscheint, kann es eine Minute dauern\.$/)).toBeInTheDocument();
    expect(dialog.getByRole("group", { name: "Passwort des WLANs" })).toHaveTextContent(FIRST);
    expectQr(element, `WIFI:T:WPA;S:Stowly-Drucker;P:${FIRST};;`);
    // Umgeschaltet ist: Häkchen, Reichweite und „Jetzt umschalten“ sind erledigt.
    expect(dialog.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(dialog.queryByRole("button", { name: "Jetzt umschalten" })).not.toBeInTheDocument();
    escape(element);
    expect(element).toBeInTheDocument();
    await press("Fertig");
    expect(element).not.toBeInTheDocument();
  });

  it("zeigt über dem Passwort, warum das Umschalten scheiterte, und lässt es noch einmal zu", async () => {
    const { core, element, dialog, press } = await openDone();
    await userEvent.click(dialog.getByRole("checkbox", { name: "Ich habe das Passwort notiert." }));
    core.control.setPiNetworkConflict("switching");
    await press("Jetzt umschalten");
    expect(await dialog.findByRole("alert")).toHaveTextContent("Der Pi wechselt gerade schon das WLAN. Kurz warten, dann „Verbindung prüfen“.");
    const text = element.textContent ?? "";
    expect(text.indexOf("Der Pi wechselt gerade schon")).toBeLessThan(text.indexOf(FIRST));
    await press("Jetzt umschalten");
    expect(await dialog.findByText(/^Der Pi wechselt jetzt ins WLAN/)).toBeInTheDocument();
  });

  it("kopiert Name und Passwort; geht es nicht, ist der Text markiert, und das Feld sagt es", async () => {
    const { dialog } = await openDone();
    const copy = (label: string) => userEvent.click(within(dialog.getByRole("group", { name: label })).getByRole("button", { name: "Kopieren" }));
    vi.stubGlobal("isSecureContext", false);
    await copy("Passwort des WLANs");
    expect(await dialog.findByText("Markiert – jetzt kopieren.")).toBeInTheDocument();
    expect(window.getSelection()?.toString()).toBe(FIRST);

    const writeText = vi.fn((_text: string) => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    vi.stubGlobal("isSecureContext", true);
    await copy("Passwort des WLANs");
    await copy("Name des WLANs");
    expect(writeText.mock.calls).toEqual([[FIRST], ["Stowly-Drucker"]]);
    expect(await dialog.findAllByRole("button", { name: "Kopiert" })).toHaveLength(2);
  });

  it("trägt Sonderzeichen richtig in den QR-Code", async () => {
    const { element, dialog, name, password, fill, press } = await openEmpty();
    fill(name(), 'Keller; "1,2": a\\b');
    fill(password(), '\\;,:"{[x]}');
    await press("Einrichten");
    await dialog.findByText("Geschafft: Eigenes WLAN eingerichtet.");
    expect(dialog.getByRole("group", { name: "Passwort des WLANs" })).toHaveTextContent('\\;,:"{[x]}');
    expect(dialog.getByRole("img", { name: 'WLAN-QR-Code für „Keller; "1,2": a\\b“' })).toBeInTheDocument();
    expectQr(element, 'WIFI:T:WPA;S:Keller\\; \\"1\\,2\\"\\: a\\\\b;P:\\\\\\;\\,\\:\\"{[x]};;');
  });
});

describe("Ändern", () => {
  it("beginnt mit dem jetzigen Namen und leerem Passwort; „Speichern“ geht erst mit einer Änderung", async () => {
    const { element, dialog, name, password, fill } = await openChange();
    const save = () => dialog.getByRole("button", { name: "Speichern" });
    expect(name()).toHaveValue("Stowly-Keller");
    expect(password()).toHaveValue("");
    expect(password()).toHaveAttribute("placeholder", "bleibt wie bisher");
    expect(password()).toHaveAccessibleDescription(/^Leer lassen: bleibt wie bisher\./);
    expect(dialog.getByLabelText("Kanal")).toHaveDisplayValue("wie bisher");
    expect(dialog.getByLabelText("Land")).toHaveDisplayValue("wie bisher");
    expect(element).toHaveTextContent("Was leer oder unverändert ist, bleibt. Einrichten und ändern geht nur, solange der Pi im Heim-WLAN ist");
    expect(save()).toBeUnavailable();
    // Leer heißt „bleibt“ und ist deshalb kein Fehler.
    fill(name(), "");
    await userEvent.click(password());
    expect(name()).toBeValid();
    expect(save()).toBeUnavailable();
    fill(name(), " Stowly-Keller ");
    expect(save()).toBeUnavailable();
    fill(name(), "Stowly-Vorrat");
    expect(save()).toBeAvailable();
  });

  it("sagt vorher, dass sich die Handys neu verbinden müssen, aber nicht bei Kanal oder Land", async () => {
    const { dialog, name, password, fill } = await openChange();
    const warning = () => dialog.queryByText("Nach dem Umschalten muss sich jedes Handy einmal neu verbinden.");
    await userEvent.selectOptions(dialog.getByLabelText("Kanal"), "1");
    await userEvent.selectOptions(dialog.getByLabelText("Land"), "Schweiz");
    expect(warning()).not.toBeInTheDocument();
    fill(name(), "Stowly-Vorrat");
    expect(warning()).toBeInTheDocument();
    fill(name(), "Stowly-Keller");
    expect(warning()).not.toBeInTheDocument();
    fill(password(), "neues-passwort");
    expect(warning()).toBeInTheDocument();
  });

  it("schickt nur den neuen Namen; ohne neues Passwort zeigt „Geschafft“ weder Passwort noch QR-Code noch Häkchen", async () => {
    const { element, dialog, name, fill, press, setUp } = await openChange();
    fill(name(), "Stowly-Vorrat");
    await press("Speichern");
    expect(await dialog.findByText("Geschafft: Eigenes WLAN geändert.")).toBeInTheDocument();
    expect(setUp).toHaveBeenCalledExactlyOnceWith(PRINTER_IDS.cellar, { ssid: "Stowly-Vorrat" });
    expect(element).toHaveTextContent("Das Passwort bleibt, wie es war. Nach dem Umschalten muss sich jedes Handy einmal neu verbinden.");
    expect(dialog.getByRole("group", { name: "Name des WLANs" })).toHaveTextContent("Stowly-Vorrat");
    expect(dialog.queryByRole("group", { name: "Passwort des WLANs" })).not.toBeInTheDocument();
    expect(dialog.queryByRole("img", { name: /^WLAN-QR-Code/ })).not.toBeInTheDocument();
    expect(dialog.queryByRole("checkbox")).not.toBeInTheDocument();
    // Zu notieren ist nichts: umschalten geht gleich, und „Fertig“ fragt nicht.
    expect(dialog.getByRole("button", { name: "Jetzt umschalten" })).toBeAvailable();
    await press("Fertig");
    expect(element).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("schickt nur das neue Passwort und zeigt es danach mit QR-Code und Häkchen", async () => {
    const { element, dialog, password, press, setUp } = await openChange();
    await press("Passwort vorschlagen");
    // Den ersten Vorschlag nahm schon das Öffnen; hier zählt, dass es ein neuer ist.
    expect(password()).toHaveValue(SECOND);
    await press("Speichern");
    expect(await dialog.findByText("Geschafft: Eigenes WLAN geändert.")).toBeInTheDocument();
    expect(setUp).toHaveBeenCalledExactlyOnceWith(PRINTER_IDS.cellar, { password: SECOND });
    expect(dialog.getByRole("group", { name: "Passwort des WLANs" })).toHaveTextContent(SECOND);
    expectQr(element, `WIFI:T:WPA;S:Stowly-Keller;P:${SECOND};;`);
    expect(dialog.getByRole("button", { name: "Jetzt umschalten" })).toBeUnavailable();
  });

  it("schickt nur Kanal oder Land, auch die Vorgaben, und sagt, dass Name und Passwort bleiben", async () => {
    const { element, dialog, press, setUp } = await openChange();
    await userEvent.selectOptions(dialog.getByLabelText("Kanal"), "6");
    await userEvent.selectOptions(dialog.getByLabelText("Land"), "Deutschland");
    await press("Speichern");
    expect(await dialog.findByText("Geschafft: Eigenes WLAN geändert.")).toBeInTheDocument();
    expect(setUp).toHaveBeenCalledExactlyOnceWith(PRINTER_IDS.cellar, { channel: 6, country: "DE" });
    expect(element).toHaveTextContent("Name und Passwort bleiben, wie sie waren. Nach dem Umschalten verbinden sich die Handys von selbst wieder.");
  });

  it("führt mit „Zurück“ zum Umschalten und beginnt beim nächsten Mal von vorn", async () => {
    const { dialog, name, password, fill, press, setUp } = await openChange();
    fill(name(), "Stowly-Vorrat");
    fill(password(), "verworfen-12");
    await press("Zurück");
    expect(dialog.getByRole("radiogroup", { name: "WLAN des Pi" })).toBeInTheDocument();
    await press("Name oder Passwort ändern");
    expect(name()).toHaveValue("Stowly-Keller");
    expect(password()).toHaveValue("");
    expect(setUp).not.toHaveBeenCalled();
  });
});

describe("Entfernen", () => {
  it("fragt nach, entfernt und bietet beim nächsten Öffnen wieder das Einrichten an", async () => {
    const { element, dialog, press, setUp } = await openAtHome();
    await press("Entfernen …");
    expect(element).toHaveTextContent("Eigenes WLAN „Stowly-Keller“ entfernen?Der Pi vergisst Name und Passwort und bleibt im Heim-WLAN. Einrichten geht jederzeit wieder.");
    await press("Zurück");
    expect(dialog.getByRole("radiogroup", { name: "WLAN des Pi" })).toBeInTheDocument();
    expect(setUp).not.toHaveBeenCalled();

    await press("Entfernen …");
    await press("Entfernen");
    expect(await dialog.findByRole("status")).toHaveTextContent("Eigenes WLAN entfernt. Der Pi bleibt im Heim-WLAN.");
    expect(setUp).toHaveBeenCalledExactlyOnceWith(PRINTER_IDS.cellar, { remove: true });
    await press("Fertig");
    expect(element).not.toBeInTheDocument();

    await userEvent.click(networkButton());
    const again = openedDialog();
    expect(again.dialog.getByRole("button", { name: "Einrichten" })).toBeInTheDocument();
    expect(again.name()).toHaveValue("Stowly-Drucker");
  });

  it("sagt, solange er arbeitet, dass es dauern kann, und bleibt so lange offen", async () => {
    const { element, dialog, press, setUp } = await openAtHome();
    setUp.mockImplementation(() => new Promise(() => undefined));
    await press("Entfernen …");
    await press("Entfernen");
    expect(await dialog.findByRole("status")).toHaveTextContent("Der Pi entfernt das eigene WLAN. Das kann eine halbe Minute dauern.");
    escape(element);
    expect(element).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Zurück" })).toBeUnavailable();
  });
});

describe("Wenn es gerade nicht geht", () => {
  it("bietet Neu koppeln an, wenn HTTPS am Pi aus ist", async () => {
    const { element, dialog, press } = await openDialog(["pi-no-own-wlan", "pi-http"]);
    expect(element).toHaveTextContent("Jetzt: Heim-WLAN. Ein eigenes WLAN ist noch nicht eingerichtet.");
    expect(element).toHaveTextContent("Einrichten, ändern und entfernen geht nur über eine sichere Verbindung (https) zum Pi.");
    expect(element).toHaveTextContent("Am Pi ist HTTPS aus, und ein Passwort schickt Stowly nie unverschlüsselt.");
    expect(dialog.queryByLabelText("Passwort")).not.toBeInTheDocument();
    await press("Neu koppeln");
    expect(element).not.toBeInTheDocument();
    expect(within(screen.getByRole("dialog", { name: "Raspberry Pi koppeln" })).getByLabelText("Drucker")).toHaveDisplayValue(`Vorhandenen Drucker übernehmen: ${CELLAR}`);
  });

  it("nennt den Weg zum Vertrauen, wenn der Pi nur über http antwortet, obwohl er HTTPS kann", async () => {
    const { element, dialog } = await openDialog(["pi-no-own-wlan", "pi-untrusted"]);
    expect(element).toHaveTextContent("Dieses Gerät erreicht den Pi gerade nur unverschlüsselt (http), und so schickt Stowly kein Passwort.");
    expect(dialog.getByRole("link", { name: "CA von Stowly laden" })).toBeInTheDocument();
    expect(dialog.getByRole("link", { name: "https://10.71.83.1:8443/v1/health" })).toBeInTheDocument();
    // Neu koppeln änderte daran nichts.
    expect(dialog.queryByRole("button", { name: "Neu koppeln" })).not.toBeInTheDocument();
    await userEvent.click(dialog.getAllByRole("button", { name: "Schließen" }).at(-1) as HTMLElement);
    expect(element).not.toBeInTheDocument();
  });

  it("nimmt auch zum Ändern und Entfernen kein http und führt zurück zum Umschalten", async () => {
    const { element, dialog, press } = await openDialog(["at-pi", "pi-untrusted"], (core) => core.control.setPiNetwork(AT_HOME));
    for (const label of ["Name oder Passwort ändern", "Entfernen …"]) {
      await press(label);
      expect(element).toHaveTextContent("Einrichten, ändern und entfernen geht nur über eine sichere Verbindung (https) zum Pi.");
      expect(element).not.toHaveTextContent("noch nicht eingerichtet");
      await press("Zurück");
      expect(dialog.getByRole("radiogroup", { name: "WLAN des Pi" })).toBeInTheDocument();
    }
  });

  it("nennt zuerst den zu alten Druckdienst, auch wenn https fehlt", async () => {
    const { element, dialog, press } = await openDialog(["pi-no-own-wlan", "pi-080", "pi-untrusted"]);
    expect(element).toHaveTextContent("Jetzt: Heim-WLAN. Ein eigenes WLAN ist noch nicht eingerichtet.");
    expect(element).toHaveTextContent("Von hier aus einrichten kann es erst der neue Druckdienst: einmal neu koppeln; Token und Drucker bleiben.");
    expect(element).not.toHaveTextContent("sichere Verbindung");
    expect(dialog.queryByLabelText("Passwort")).not.toBeInTheDocument();
    await press("Neu koppeln");
    expect(screen.getByRole("dialog", { name: "Raspberry Pi koppeln" })).toBeInTheDocument();
  });

  it("schaltet mit einem Druckdienst 0.8.0 weiter um und sagt, dass erst der neue ändert", async () => {
    const { element, dialog } = await openDialog(["at-pi", "pi-080"], (core) => core.control.setPiNetwork(AT_HOME));
    expect(element).toHaveTextContent("Name oder Passwort hier ändern kann erst der neue Druckdienst; einmal neu koppeln.");
    expect(dialog.queryByRole("button", { name: "Name oder Passwort ändern" })).not.toBeInTheDocument();
    await userEvent.click(dialog.getByRole("radio", { name: "Eigenes WLAN" }));
    expect(element).toHaveTextContent("Das Passwort steht auf dem QR-Code vom Einrichten.");
    expect(dialog.getByRole("button", { name: "Umschalten" })).toBeAvailable();
  });

  it("verweist im eigenen WLAN zum Ändern erst auf das Umschalten", async () => {
    const { element, dialog } = await openDialog(["at-pi"]);
    expect(element).toHaveTextContent("Name und Passwort ändern oder das eigene WLAN entfernen geht nur im Heim-WLAN: erst umschalten.");
    expect(dialog.queryByRole("button", { name: "Name oder Passwort ändern" })).not.toBeInTheDocument();
    expect(dialog.queryByRole("button", { name: "Entfernen …" })).not.toBeInTheDocument();
  });

  it("nennt beim Umschalten den Weg in der App, wenn das eigene WLAN inzwischen fort ist", async () => {
    const { core, dialog, press } = await openAtHome();
    core.control.setPiNetworkConflict("not_set_up");
    await userEvent.click(dialog.getByRole("radio", { name: "Eigenes WLAN" }));
    await press("Umschalten");
    expect(await dialog.findByRole("alert")).toHaveTextContent("Auf dem Pi ist kein eigenes WLAN mehr eingerichtet. „Verbindung prüfen“, dann unter „WLAN des Pi …“ einrichten.");
  });
});

describe("Fehler vom Pi", () => {
  it("lässt bei jedem Fehler Name und Passwort stehen und schickt sie auf Wunsch noch einmal", async () => {
    const { core, dialog, name, password, fill, press, setUp } = await openEmpty();
    fill(name(), "Stowly-Vorrat");
    fill(password(), "mein-eigenes-1");
    const attempt = async (text: string) => {
      await press("Einrichten");
      await waitFor(() => expect(dialog.getByRole("alert")).toHaveTextContent(text));
      expect(name()).toHaveValue("Stowly-Vorrat");
      expect(password()).toHaveValue("mein-eigenes-1");
    };
    core.control.setPiSetupConflict("switching");
    await attempt("Der Pi arbeitet noch an einem anderen Auftrag. Kurz warten, dann noch einmal auf „Einrichten“ tippen.");
    core.control.setPiSetupConflict("takeover_unfinished");
    await attempt("Auf dem Pi ist noch das eigene WLAN aus Stowly 0.7 eingerichtet.");
    core.control.setPiSetupConflict("setup_failed");
    await attempt("Der Pi konnte die Angaben nicht auf seine Speicherkarte schreiben. Geändert ist nichts.");
    core.control.setPiSetupConflict("unavailable");
    await attempt("Der Pi nimmt gerade keine Aufträge an.");
    core.control.setPiReachable(false);
    await attempt("Der Druckdienst antwortet auf keiner Adresse. Einrichten geht erst, wenn „Verbindung prüfen“ den Pi wieder erreicht.");
    core.control.setPiReachable(true);

    await press("Einrichten");
    expect(await dialog.findByText("Geschafft: Eigenes WLAN eingerichtet.")).toBeInTheDocument();
    expect(dialog.getByRole("group", { name: "Passwort des WLANs" })).toHaveTextContent("mein-eigenes-1");
    expect(setUp).toHaveBeenLastCalledWith(PRINTER_IDS.cellar, { ssid: "Stowly-Vorrat", password: "mein-eigenes-1" });
  });

  it.each<[string, (core: MockCore) => void]>([
    ["kam zu spät", (core) => core.control.setPiSetupConflict("no_answer")],
    ["ging verloren", (core) => core.control.losePiSetupAnswer()],
  ])("fragt den Pi noch einmal, wenn seine Antwort ausblieb, und erkennt am Namen, dass gespeichert ist: %s", async (_name, prepare) => {
    const { core, dialog, press } = await openEmpty();
    prepare(core);
    const probe = vi.spyOn(core.printers, "probe");
    await press("Einrichten");
    expect(await dialog.findByText(/^Der Pi nennt jetzt „Stowly-Drucker“: Die Angaben sind gespeichert, auch wenn seine Antwort ausblieb\. Jetzt notieren:/)).toBeInTheDocument();
    expect(probe).toHaveBeenCalledExactlyOnceWith(PRINTER_IDS.cellar);
    expect(dialog.getByRole("group", { name: "Passwort des WLANs" })).toHaveTextContent(FIRST);
  });

  it("rät, noch einmal zu speichern, wenn der Pi den neuen Namen nicht nennt; das Passwort bleibt stehen", async () => {
    const { core, dialog, password, press } = await openEmpty();
    core.control.setPiSetupConflict("no_answer", false);
    await press("Einrichten");
    expect(await dialog.findByRole("alert")).toHaveTextContent(
      "Der Pi hat den Auftrag bekommen, aber nicht rechtzeitig geantwortet. Er nennt noch kein eigenes WLAN. Kurz warten, dann noch einmal auf „Einrichten“ tippen; das schadet nie.",
    );
    expect(password()).toHaveValue(FIRST);
    // Hat der Pi inzwischen doch gespeichert, schadet das zweite Mal nicht.
    core.control.setPiNetwork({ ...AT_HOME, own_ssid: "Stowly-Drucker" });
    await press("Einrichten");
    expect(await dialog.findByText("Geschafft: Eigenes WLAN eingerichtet.")).toBeInTheDocument();
  });

  it("sagt, dass sich ein neues Passwort allein nicht nachprüfen lässt", async () => {
    const { core, dialog, password, fill, press } = await openChange();
    core.control.setPiSetupConflict("no_answer");
    fill(password(), "neues-passwort");
    await press("Speichern");
    expect(await dialog.findByRole("alert")).toHaveTextContent(
      "Ob er gespeichert hat, kann Stowly nicht prüfen: Passwort, Kanal und Land nennt er nicht. Kurz warten, dann noch einmal auf „Speichern“ tippen; das schadet nie.",
    );
    expect(password()).toHaveValue("neues-passwort");
  });

  it("sagt, wenn der Pi auch auf die Nachfrage nicht antwortet", async () => {
    const { core, dialog, password, press } = await openEmpty();
    core.control.losePiSetupAnswer(false);
    vi.spyOn(core.printers, "probe").mockResolvedValue({ reachable: false, url: null, health: null, problem: "unreachable", error: null });
    await press("Einrichten");
    expect(await dialog.findByRole("alert")).toHaveTextContent("Die Antwort des Pi kam nicht an. Auch auf eine Nachfrage antwortet er nicht; ob er den Auftrag ausgeführt hat, ist offen.");
    expect(password()).toHaveValue(FIRST);
  });

  it("erkennt auch nach dem Entfernen ohne Antwort, was gilt", async () => {
    const { core, dialog, press } = await openAtHome();
    core.control.losePiSetupAnswer(false);
    await press("Entfernen …");
    await press("Entfernen");
    expect(await dialog.findByRole("alert")).toHaveTextContent("Er nennt noch „Stowly-Keller“. Kurz warten, dann noch einmal auf „Entfernen“ tippen; das schadet nie.");
    core.control.losePiSetupAnswer();
    await press("Entfernen");
    expect(await dialog.findByText("Eigenes WLAN entfernt. Der Pi bleibt im Heim-WLAN.")).toBeInTheDocument();
  });

  it("wechselt bei `https_required` zur Ansicht ohne https", async () => {
    const { core, element, dialog, press } = await openEmpty();
    core.control.setPiSetupConflict("https_required");
    await press("Einrichten");
    expect(await dialog.findByText("Einrichten, ändern und entfernen geht nur über eine sichere Verbindung (https) zum Pi.")).toBeInTheDocument();
    expect(element).toHaveTextContent("Dieses Gerät erreicht den Pi gerade nur unverschlüsselt (http)");
    expect(dialog.queryByLabelText("Passwort")).not.toBeInTheDocument();
  });

  it("wechselt bei `own_active` zum Umschalten, mit dem Satz dazu, und bringt den Pi von dort ins Heim-WLAN", async () => {
    const { core, element, dialog, name, fill, press, switchTo } = await openAtHome();
    // Auch wer vorher schon „Eigenes WLAN“ gewählt hatte, soll danach nur noch umschalten müssen.
    await userEvent.click(dialog.getByRole("radio", { name: "Eigenes WLAN" }));
    await press("Name oder Passwort ändern");
    // Ein anderes Gerät hat ihn inzwischen umgeschaltet.
    core.control.setPiNetwork({ ...AT_HOME, mode: "own" });
    fill(name(), "Stowly-Vorrat");
    await press("Speichern");
    expect(await dialog.findByRole("alert")).toHaveTextContent("Der Pi ist gerade in seinem eigenen WLAN. Einrichten, ändern und entfernen geht nur im Heim-WLAN: erst umschalten.");
    expect(element).toHaveTextContent("Jetzt: eigenes WLAN „Stowly-Keller“.");
    expect(dialog.getByRole("radio", { name: "Heim-WLAN" })).toBeChecked();
    await press("Umschalten");
    expect(switchTo).toHaveBeenCalledExactlyOnceWith(PRINTER_IDS.cellar, { mode: "home" });
  });
});

describe("Der offene Dialog", () => {
  it("übersteht einen Abgleich, der den Drucker ändert, und eine leise Nachfrage: Die Eingaben bleiben", async () => {
    const { core, element, dialog, name, password, fill, press, setUp } = await openEmpty();
    fill(name(), "Stowly-Vorrat");
    fill(password(), "mein-eigenes-1");
    const field = password();
    const stillThere = () => {
      expect(screen.getByRole("dialog", { name: "WLAN des Pi" })).toBe(element);
      expect(password()).toBe(field);
      expect(name()).toHaveValue("Stowly-Vorrat");
      expect(field).toHaveValue("mein-eigenes-1");
    };

    // Ein anderes Gerät hat den Drucker geändert (`updated_at`): Das Ergebnis des Prüfens an der Karte verfällt.
    const cellar = screen.getByRole("listitem", { name: CELLAR });
    expect(cellar).toHaveTextContent("Drucker bereit.");
    await act(() => core.printers.update(PRINTER_IDS.cellar, { name: "Vorrat (Pi)" }));
    expect(await screen.findByRole("listitem", { name: "Vorrat (Pi)" })).not.toHaveTextContent("Drucker bereit.");
    stillThere();
    await act(() => core.sync.now());
    stillThere();
    // Die leise Nachfrage trifft den Pi gerade nicht an und ändert die Karte.
    act(() => core.control.setPiReachable(false));
    await act(() => core.printers.refresh());
    expect(cellarContact(core)?.state).toBe("unreachable");
    stillThere();
    act(() => core.control.setPiReachable(true));

    await press("Einrichten");
    expect(await dialog.findByText("Geschafft: Eigenes WLAN eingerichtet.")).toBeInTheDocument();
    expect(setUp).toHaveBeenCalledExactlyOnceWith(PRINTER_IDS.cellar, { ssid: "Stowly-Vorrat", password: "mein-eigenes-1" });
    // Auch danach nimmt kein Abgleich das Passwort weg.
    await act(() => core.printers.update(PRINTER_IDS.cellar, { name: CELLAR }));
    await act(() => core.printers.refresh());
    expect(screen.getByRole("dialog", { name: "WLAN des Pi" })).toBe(element);
    expect(dialog.getByRole("group", { name: "Passwort des WLANs" })).toHaveTextContent("mein-eigenes-1");
  });

  it("bleibt auch offen, wenn ein anderes Gerät den Drucker löscht, und sagt es beim Speichern", async () => {
    const { core, dialog, password, press } = await openEmpty();
    await act(() => core.printers.remove(PRINTER_IDS.cellar));
    await waitFor(() => expect(screen.queryByRole("listitem", { name: CELLAR })).not.toBeInTheDocument());
    expect(password()).toHaveValue(FIRST);
    await press("Einrichten");
    expect(await dialog.findByRole("alert")).toHaveTextContent("Diesen Drucker gibt es nicht mehr.");
  });

  it("hält das Passwort nur in sich: nicht im Speicher des Browsers, nicht in der Adresse, in keinem Protokoll und Attribut", async () => {
    const stored = vi.spyOn(Storage.prototype, "setItem");
    const logged = (["log", "info", "warn", "error", "debug"] as const).map((level) => vi.spyOn(console, level));
    const { core, element, dialog, press } = await openEmpty();
    expect(attributesWith(FIRST)).toEqual(["input[value]"]);
    core.control.setPiSetupConflict("setup_failed");
    await press("Einrichten");
    expect(await dialog.findByRole("alert")).not.toHaveTextContent(FIRST);
    await press("Einrichten");
    await dialog.findByText("Geschafft: Eigenes WLAN eingerichtet.");
    expect(attributesWith(FIRST)).toEqual([]);
    await userEvent.click(dialog.getByRole("checkbox"));
    await press("Fertig");
    expect(element).not.toBeInTheDocument();

    expect(document.documentElement.outerHTML).not.toContain(FIRST);
    expect(window.location.href + JSON.stringify(window.history.state)).not.toContain(FIRST);
    expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }, stored.mock.calls])).not.toContain(FIRST);
    expect(JSON.stringify(logged.map((spy) => spy.mock.calls))).not.toContain(FIRST);

    // Wieder geöffnet, kennt er es nicht mehr.
    await userEvent.click(networkButton());
    const again = openedDialog();
    expect(again.element).toHaveTextContent("Das Passwort zeigt Stowly nicht noch einmal.");
    await again.press("Name oder Passwort ändern");
    expect(again.password()).toHaveValue("");
  });

  it("lässt während eines Wechsels weder ändern noch entfernen", async () => {
    const { dialog, press, switchTo } = await openAtHome();
    switchTo.mockImplementation(() => new Promise(() => undefined));
    await userEvent.click(dialog.getByRole("radio", { name: "Eigenes WLAN" }));
    await press("Umschalten");
    expect(dialog.getByRole("button", { name: "Name oder Passwort ändern" })).toBeUnavailable();
    expect(dialog.getByRole("button", { name: "Entfernen …" })).toBeUnavailable();
  });

  it("gibt den Fokus beim Wechsel der Ansicht an den Dialog, nie an eine Schaltfläche mit neuer Bedeutung, und am Ende zurück", async () => {
    const { element, press } = await openAtHome();
    const panel = document.activeElement as HTMLElement;
    expect(panel).toHaveAttribute("tabindex", "-1");
    expect(element).toContainElement(panel);
    // Jede Ansicht beginnt oben, auch wenn die vorige gescrollt war.
    const scroller = element.querySelector(".body") as HTMLElement;
    scroller.scrollTop = 120;
    await press("Entfernen …");
    expect(scroller.scrollTop).toBe(0);
    expect(panel).toHaveFocus();
    await press("Zurück");
    expect(panel).toHaveFocus();
    await press("Name oder Passwort ändern");
    expect(panel).toHaveFocus();
    await userEvent.selectOptions(within(element).getByLabelText("Kanal"), "11");
    await press("Speichern");
    await within(element).findByText("Geschafft: Eigenes WLAN geändert.");
    expect(panel).toHaveFocus();
    await press("Fertig");
    expect(networkButton()).toHaveFocus();
  });
});
