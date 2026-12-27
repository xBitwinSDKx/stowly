/**
 * Drucker-Ansicht auf der Attrappe: Drucker verwalten und zuordnen, ihr Zustand, Verbindung
 * prüfen, Etiketten ansehen, drucken, klären und nachdrucken.
 */
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  CoreError,
  ROUTES,
  setupPath,
  type Core,
  type DriverStatus,
  type LabelTemplatesInfo,
  type Live,
  type PiNetworkResult,
  type PrinterProbe,
  type PrinterProblem,
  type PrintJob,
  type ServiceCertificate,
  type ServiceHealth,
  type ServiceNetwork,
  type ServicePaper,
} from "@/contract";
import { App } from "@/app/App";
import { renderApp } from "@/app/render.test-setup";
import { SETUP_LATER_FLAG } from "@/app/setupAutoOpen";
import { createMockCore, createSampleData, DEVICE_IDS, MockScanPage, PRINTER_IDS, sampleUuid, ZONE_IDS, type MockCore, type MockOptions } from "@/mock";
import { setTestViewport } from "@/ui/testing";

import { PAIRING_POLL_MS } from "./PairPi";
import { certificatePaired, forgetCertificates, ownBeforePairing, rememberCertificate, reportedCertificate } from "./reported";

function value<T>(live: Live<T>): T {
  const current = live.get();
  if (current === undefined) {
    throw new Error("Live-Wert ist noch nicht geladen");
  }
  return current;
}

async function ready(): Promise<void> {
  await screen.findByRole("heading", { name: "Drucker", level: 1 });
}

function card(name: string): HTMLElement {
  return within(screen.getByRole("list", { name: "Drucker" })).getByRole("listitem", { name });
}

/** Das Abzeichen mit dem Urteil im Kopf einer Karte. */
function badge(name: string): HTMLElement {
  return card(name).querySelector(".level") as HTMLElement;
}

/** Die Zeile zur Verbindung dieses Geräts auf einer Karte; null, wenn keine dasteht. */
function ownLine(name: string): HTMLElement | null {
  return within(card(name)).queryByText(/^Dieses Gerät(:| hat den Drucker )/);
}

function section(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

function job(core: Core, id: string): PrintJob {
  const found = value(core.data.printJobs).find((candidate) => candidate.id === id);
  if (!found) {
    throw new Error(`Etikett ${id} fehlt`);
  }
  return found;
}

/** Zeile eines Etiketts im Abschnitt „Etiketten", gefunden über die Packungs-ID. */
function labelRow(packageId: string): HTMLElement {
  const row = within(section("Etiketten"))
    .getAllByRole("listitem")
    .find((item) => item.textContent?.includes(`Packung ${packageId}`));
  if (!row) {
    throw new Error(`Zeile für die Packung ${packageId} fehlt`);
  }
  return row;
}

/** Die App mit einem Kern, an dem einzelne Methoden ersetzt sind (was die Attrappe nicht nachspielt). */
function renderWith(core: Core, path: string = ROUTES.printers): void {
  window.history.replaceState(null, "", path);
  render(<App core={core} scanPage={MockScanPage} />);
}

function mock(options: MockOptions = {}): MockCore {
  return createMockCore({ latency: 0, ...options });
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  forgetCertificates();
});

describe("Drucker", () => {
  it("listet die Drucker mit Art, Zuständigkeit und Zustand", async () => {
    renderApp({}, ROUTES.printers);
    await ready();
    const kitchen = card("Küche (Bild)");
    expect(kitchen).toHaveTextContent("am Server · Bild (PNG)");
    expect(kitchen).toHaveTextContent("Standarddrucker");
    expect(badge("Küche (Bild)")).toHaveTextContent(/^bereit$/);
    expect(badge("Küche (Bild)")).toHaveClass("success");
    // Den Drucker am Server sieht der Server selbst: Da steht kein Gerät.
    expect(kitchen).toHaveTextContent(/Zuletzt gesehen (gerade eben|vor einer Minute|vor \d Minuten) \(/);
    expect(within(kitchen).getByLabelText("Zustand des Druckers")).toHaveTextContent("Druckerverbunden");

    const cellar = card("Keller (Pi)");
    expect(cellar).toHaveTextContent("direkt (Raspberry Pi)");
    // Die Adressen in der Reihenfolge der Versuche, je eine Zeile.
    expect(within(cellar).getByText("https://10.71.83.1:8443")).toBeInTheDocument();
    expect(within(cellar).getByText("http://10.71.83.1:8080")).toBeInTheDocument();
    expect(cellar.textContent?.indexOf("https://10.71.83.1:8443")).toBeLessThan(cellar.textContent?.indexOf("http://10.71.83.1:8080") ?? 0);
    // Das Token ist ein Geheimnis und steht nirgends in der Ansicht.
    expect(document.body).not.toHaveTextContent("attrappe");
    expect(cellar).toHaveTextContent("Druckt für");
    expect(cellar).toHaveTextContent("Keller");
    expect(cellar).toHaveTextContent("Gefrierschrank");
    // 2,2 Tage zurück: nach Kalendertagen des Geräts zwei, kurz nach Mitternacht drei (`timeAgo`).
    expect(cellar).toHaveTextContent(/Zuletzt gesehen vor [23] Tagen durch „Handy Küche“ \(/);
    // Der Stand ist alt: Ob der Drucker noch bereit ist, sagt das Abzeichen nicht.
    expect(badge("Keller (Pi)")).toHaveTextContent(/^zuletzt bereit$/);
    expect(badge("Keller (Pi)")).toHaveClass("neutral");
    expect(cellar).toHaveTextContent("Stand ist alt");
    expect(kitchen).not.toHaveTextContent("Stand ist alt");
    expect(within(cellar).getByLabelText("Zustand des Druckers")).toHaveTextContent("Etiketteneingelegt");
    const host = within(cellar).getByLabelText("Zustand des Rechners");
    expect(host).toHaveTextContent("Temperatur51 °C");
    expect(host).toHaveTextContent("SD-Karteunauffällig");
    expect(host).toHaveTextContent("Läuftseit 12 Tagen");
    // Auf dem Pi Zero gibt es keine Angabe zur Unterspannung.
    expect(host).not.toHaveTextContent("Stromversorgung");
    // Vor dem Zugriff auf das lokale Netzwerk fragt der Browser: Das steht neben der Schaltfläche.
    expect(cellar).toHaveTextContent("kann der Browser einmal fragen, ob Stowly auf Geräte im lokalen Netzwerk zugreifen darf");
    expect(kitchen).not.toHaveTextContent("lokalen Netzwerk");
  });

  it("hebt Störungen hervor: Drucker aus, Etiketten leer, Pi heiß, SD-Karte, alter Stand", async () => {
    renderApp({ scenarios: ["printer-trouble"] }, ROUTES.printers);
    await ready();
    const kitchen = card("Küche (Bild)");
    expect(badge("Küche (Bild)")).toHaveTextContent(/^nicht verbunden$/);
    expect(badge("Küche (Bild)")).toHaveClass("danger");
    expect(kitchen).toHaveTextContent("Der Drucker ist aus oder nicht verbunden.");

    const cellar = card("Keller (Pi)");
    expect(badge("Keller (Pi)")).toHaveTextContent(/^zuletzt: Etiketten leer$/);
    expect(badge("Keller (Pi)")).toHaveClass("neutral");
    expect(cellar).toHaveTextContent("Zuletzt gesehen vor 9 Tagen");
    expect(cellar).toHaveTextContent("Stand ist alt");
    expect(cellar).toHaveTextContent("Es sind keine Etiketten eingelegt.");
    const host = within(cellar).getByLabelText("Zustand des Rechners");
    expect(host).toHaveTextContent("82 °C (heiß)");
    expect(host).toHaveTextContent("gedrosselt");
    expect(host).toHaveTextContent("3 Fehler, nur noch lesbar");
    expect(host).toHaveTextContent("91 % belegt (fast voll)");
    // Auffälliges trägt seine Farbe.
    expect(within(host).getByText("82 °C (heiß)").closest("div")).toHaveClass("fact-danger");
    expect(within(host).getByText("gedrosselt").closest("div")).toHaveClass("fact-warn");
  });

  it("erklärt ohne Drucker, was ein Drucker bringt", async () => {
    renderApp({ scenarios: ["empty"] }, ROUTES.printers);
    await ready();
    expect(screen.getByRole("heading", { name: "Noch kein Drucker eingerichtet" })).toBeInTheDocument();
    expect(screen.getByText(/Ohne Drucker fordert Stowly keine Etiketten an/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Zuordnung" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Etiketten" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Drucker hinzufügen" })).toBeInTheDocument();
  });

  it("legt einen Drucker am Server an und bietet gleich an, die Verbindung zu prüfen", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    await userEvent.click(screen.getByRole("button", { name: "Drucker hinzufügen" }));
    const dialog = screen.getByRole("dialog", { name: "Drucker hinzufügen" });
    expect(within(dialog).getByLabelText("Name")).toHaveFocus();
    expect(within(dialog).getByRole("radio", { name: "Am Server" })).toBeChecked();

    // Ohne Angaben sagt der Dialog, was fehlt.
    await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    expect(within(dialog).getByText("Bitte einen Namen eingeben.")).toBeInTheDocument();
    expect(within(dialog).getByText("Bitte das Modell angeben, z. B. QL-820NWB.")).toBeInTheDocument();
    expect(within(dialog).getByText("Bitte die Adresse des Druckers angeben.")).toBeInTheDocument();

    await userEvent.type(within(dialog).getByLabelText("Name"), "Speisekammer");
    await userEvent.type(within(dialog).getByLabelText("Modell"), "QL-820NWB");
    await userEvent.type(within(dialog).getByLabelText("Adresse"), "192.168.1.60");
    await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    expect(within(dialog).getByText(/Erwartet wird tcp:\/\/… für einen Drucker im Netzwerk/)).toBeInTheDocument();
    await userEvent.clear(within(dialog).getByLabelText("Adresse"));
    await userEvent.type(within(dialog).getByLabelText("Adresse"), "tcp://192.168.1.60:9100");
    await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    const created = value(core.data.printers).find((printer) => printer.name === "Speisekammer");
    expect(created).toMatchObject({ connection: "server", server: { driver: "brother_ql", model: "QL-820NWB", address: "tcp://192.168.1.60:9100", media: "62" }, direct: null });

    // Eben angelegt: noch nie gesehen, und die Karte bietet die Prüfung an.
    const fresh = card("Speisekammer");
    expect(fresh).toHaveTextContent("noch nie gesehen");
    expect(fresh).toHaveTextContent("am Server · QL-820NWB");
    expect(fresh).toHaveTextContent("noch nichts: weder Standarddrucker noch einer Zone zugeordnet");
    expect(within(fresh).getByText("Drucker angelegt")).toBeInTheDocument();
    await userEvent.click(within(fresh).getByRole("button", { name: "Verbindung prüfen: Speisekammer" }));
    expect(await within(fresh).findByText("Drucker bereit.")).toBeInTheDocument();
    expect(fresh).toHaveTextContent(/Zuletzt gesehen gerade eben/);
  });

  it("legt einen Drucker mit Bild-Treiber an: ohne Modell und Adresse", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    await userEvent.click(screen.getByRole("button", { name: "Drucker hinzufügen" }));
    const dialog = screen.getByRole("dialog", { name: "Drucker hinzufügen" });
    await userEvent.type(within(dialog).getByLabelText("Name"), "Probe");
    await userEvent.selectOptions(within(dialog).getByLabelText("Treiber"), "Bild (PNG), zum Ausprobieren");
    expect(within(dialog).queryByLabelText("Modell")).not.toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Adresse")).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    await waitFor(() => expect(value(core.data.printers).some((printer) => printer.name === "Probe")).toBe(true));
    expect(value(core.data.printers).find((printer) => printer.name === "Probe")?.server).toEqual({ driver: "image", model: null, address: null, media: "62" });
  });

  it("legt einen direkten Drucker an: Adressen in Reihenfolge, Token verdeckt", async () => {
    const core = renderApp({ scenarios: ["empty"] }, ROUTES.printers);
    await ready();
    await userEvent.click(screen.getByRole("button", { name: "Drucker hinzufügen" }));
    const dialog = screen.getByRole("dialog", { name: "Drucker hinzufügen" });
    await userEvent.type(within(dialog).getByLabelText("Name"), "Keller");
    await userEvent.click(within(dialog).getByRole("radio", { name: "Direkt (Raspberry Pi)" }));
    expect(within(dialog).getByText(/stehen in der Anleitung des Raspberry Pi/)).toBeInTheDocument();
    // Die üblichen beiden Adressen stehen schon da.
    expect(within(dialog).getByLabelText("Adresse 1")).toHaveValue("https://10.71.83.1:8443");
    expect(within(dialog).getByLabelText("Adresse 2")).toHaveValue("http://10.71.83.1:8080");
    const token = within(dialog).getByLabelText("Token");
    expect(token).toHaveAttribute("type", "password");

    await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    expect(within(dialog).getByText("Bitte das Token eingeben.")).toBeInTheDocument();

    await userEvent.type(token, "sehr-geheim");
    await userEvent.click(within(dialog).getByRole("button", { name: "Token anzeigen" }));
    expect(token).toHaveAttribute("type", "text");
    await userEvent.click(within(dialog).getByRole("button", { name: "Token verbergen" }));
    expect(token).toHaveAttribute("type", "password");

    // Höchstens vier Adressen; eine ungültige wird benannt, eine leere fällt weg.
    await userEvent.click(within(dialog).getByRole("button", { name: "Adresse hinzufügen" }));
    // Im neuen Feld geht es gleich weiter.
    expect(within(dialog).getByLabelText("Adresse 3")).toHaveFocus();
    await userEvent.click(within(dialog).getByRole("button", { name: "Adresse hinzufügen" }));
    expect(within(dialog).getByLabelText("Adresse 4")).toHaveFocus();
    expect(within(dialog).queryByRole("button", { name: "Adresse hinzufügen" })).not.toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText("Adresse 3"), "pi.local:8080");
    await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    expect(within(dialog).getByText("Keine gültige Adresse. Beispiel: https://10.71.83.1:8443")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Adresse 3 entfernen" }));
    // Die Schaltfläche ist mit der Zeile verschwunden: Der Fokus bleibt bei den Adressen.
    expect(within(dialog).getByRole("button", { name: "Adresse hinzufügen" })).toHaveFocus();
    await userEvent.type(within(dialog).getByLabelText("Name des Druckers im Dienst (freiwillig)"), "ql800");
    await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(value(core.data.printers)).toHaveLength(1));
    expect(value(core.data.printers)[0]).toMatchObject({
      name: "Keller",
      connection: "direct",
      server: null,
      direct: { urls: ["https://10.71.83.1:8443", "http://10.71.83.1:8080"], token: "sehr-geheim", printer: "ql800" },
    });
    expect(document.body).not.toHaveTextContent("sehr-geheim");
  });

  it("zeigt bei einer ungültigen Eingabe den genauen Satz des Kerns", async () => {
    renderApp({}, ROUTES.printers);
    await ready();
    await userEvent.click(screen.getByRole("button", { name: "Drucker hinzufügen" }));
    const dialog = screen.getByRole("dialog", { name: "Drucker hinzufügen" });
    await userEvent.type(within(dialog).getByLabelText("Name"), "x".repeat(61));
    await userEvent.selectOptions(within(dialog).getByLabelText("Treiber"), "Bild (PNG), zum Ausprobieren");
    await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Der Name ist zu lang (höchstens 60 Zeichen).");
  });

  it("bearbeitet einen Drucker: Die Art steht fest, gesendet wird nur, was sich geändert hat", async () => {
    const core = renderApp({}, ROUTES.printers);
    const update = vi.spyOn(core.printers, "update");
    await ready();
    await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Bearbeiten: Keller (Pi)" }));
    const dialog = screen.getByRole("dialog", { name: "Drucker bearbeiten" });
    expect(within(dialog).queryByRole("radiogroup", { name: "Art" })).not.toBeInTheDocument();
    expect(within(dialog).getByText("Die Art lässt sich nach dem Anlegen nicht ändern.")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Token")).toHaveValue("attrappe");
    expect(within(dialog).getByLabelText("Token")).toHaveAttribute("type", "password");

    await userEvent.clear(within(dialog).getByLabelText("Name"));
    await userEvent.type(within(dialog).getByLabelText("Name"), "Keller unten");
    await userEvent.click(within(dialog).getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(update).toHaveBeenCalledWith(PRINTER_IDS.cellar, { name: "Keller unten" }));
    expect(card("Keller unten")).toBeInTheDocument();

    // Eine Adresse weniger: Die Angaben zum Druckdienst gehen als Ganzes mit.
    await userEvent.click(within(card("Keller unten")).getByRole("button", { name: "Bearbeiten: Keller unten" }));
    const again = screen.getByRole("dialog", { name: "Drucker bearbeiten" });
    await userEvent.click(within(again).getByRole("button", { name: "Adresse 2 entfernen" }));
    await userEvent.click(within(again).getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(update).toHaveBeenLastCalledWith(PRINTER_IDS.cellar, { direct: { urls: ["https://10.71.83.1:8443"], token: "attrappe", printer: null } }));

    // Ohne Änderung wird nichts gesendet.
    update.mockClear();
    await userEvent.click(within(card("Küche (Bild)")).getByRole("button", { name: "Bearbeiten: Küche (Bild)" }));
    await userEvent.click(within(screen.getByRole("dialog", { name: "Drucker bearbeiten" })).getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(update).not.toHaveBeenCalled();
  });

  it("löscht einen Drucker nach Rückfrage und sagt vorher, was passiert", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Löschen: Keller (Pi)" }));
    const dialog = screen.getByRole("dialog", { name: "Drucker „Keller (Pi)“ löschen?" });
    expect(dialog).toHaveTextContent("Er druckt für „Keller“ und „Gefrierschrank“.");
    expect(dialog).toHaveTextContent("Diese Zonen nutzen danach wieder den Standarddrucker „Küche (Bild)“.");
    // Wohin die ausstehenden Etiketten danach gehen: zwei eigene und eines eines anderen Geräts.
    expect(dialog).toHaveTextContent("3 ausstehende Etiketten gehen danach an „Küche (Bild)“.");
    expect(dialog).toHaveTextContent("Etiketten werden dabei nicht gelöscht.");
    // Der Fokus liegt auf der sicheren Wahl.
    expect(within(dialog).getByRole("button", { name: "Abbrechen" })).toHaveFocus();
    await userEvent.click(within(dialog).getByRole("button", { name: "Drucker löschen" }));

    await waitFor(() => expect(value(core.data.printers).map((printer) => printer.name)).toEqual(["Küche (Bild)"]));
    expect(value(core.data.zones).every((zone) => zone.printer_id === null)).toBe(true);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    // Die Schaltfläche, die den Dialog geöffnet hat, gibt es nicht mehr: Der Fokus geht nicht verloren.
    await waitFor(() => expect(screen.getByRole("button", { name: "Drucker hinzufügen" })).toHaveFocus());
    // Die Etiketten bleiben stehen und gehen jetzt an den Standarddrucker.
    expect(value(core.data.printJobs).filter((entry) => entry.state === "pending").length).toBeGreaterThan(0);

    await userEvent.click(within(card("Küche (Bild)")).getByRole("button", { name: "Löschen: Küche (Bild)" }));
    const last = screen.getByRole("dialog", { name: "Drucker „Küche (Bild)“ löschen?" });
    expect(last).toHaveTextContent("Er ist der Standarddrucker.");
    expect(last).toHaveTextContent("Einen Standarddrucker gibt es danach nicht mehr, bis ein anderer gewählt ist.");
    // Ohne ihn hätten die ausstehenden Etiketten keinen Drucker mehr.
    expect(last).toHaveTextContent("ausstehende Etiketten bleiben stehen, bis ein Drucker zuständig ist.");
  });
});

describe("Zuordnung", () => {
  it("wählt den Standarddrucker und den Drucker je Zone und zeigt, wer am Ende druckt", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    const assign = section("Zuordnung");
    expect(within(assign).getByLabelText("Standarddrucker")).toHaveValue(PRINTER_IDS.kitchen);
    const rows = within(assign).getAllByText(/^Druckt auf:/).map((hint) => hint.textContent);
    expect(rows).toEqual(["Druckt auf: Küche (Bild) (Standarddrucker)", "Druckt auf: Keller (Pi)", "Druckt auf: Küche (Bild) (Standarddrucker)", "Druckt auf: Keller (Pi)"]);

    // Der Kühlschrank bekommt den Drucker im Keller.
    await userEvent.selectOptions(within(assign).getByLabelText("Drucker für Kühlschrank"), "Keller (Pi)");
    await waitFor(() => expect(value(core.data.zones).find((zone) => zone.id === ZONE_IDS.fridge)?.printer_id).toBe(PRINTER_IDS.cellar));

    // Der Keller gibt seinen ab und nutzt wieder den Standarddrucker.
    await userEvent.selectOptions(within(assign).getByLabelText("Drucker für Keller"), "Standarddrucker (Küche (Bild))");
    await waitFor(() => expect(value(core.data.zones).find((zone) => zone.id === ZONE_IDS.cellar)?.printer_id).toBeNull());

    // Ohne Standarddrucker bleibt für Zonen ohne eigenen Drucker keiner.
    await userEvent.selectOptions(within(assign).getByLabelText("Standarddrucker"), "Kein Standarddrucker");
    await waitFor(() => expect(value(core.data.settings).default_printer_id).toBeNull());
    expect(within(assign).getAllByText("Kein Drucker: Etiketten für diese Zone bleiben ausstehend.")).toHaveLength(2);
    expect(within(assign).getByText(/Ohne Standarddrucker bleiben Etiketten ausstehend/)).toBeInTheDocument();
    expect(card("Küche (Bild)")).toHaveTextContent("noch nichts: weder Standarddrucker noch einer Zone zugeordnet");
  });

  it("kennt bei nur einer Zone keine Zuordnung je Zone", async () => {
    renderApp({ scenarios: ["single-zone"] }, ROUTES.printers);
    await ready();
    const assign = section("Zuordnung");
    expect(within(assign).getAllByRole("combobox")).toHaveLength(1);
    expect(within(assign).getByText("Druckt alle Etiketten.")).toBeInTheDocument();
    // Auch an den Karten der Drucker stehen dann keine Zonen.
    expect(card("Keller (Pi)")).toHaveTextContent("noch nichts: weder Standarddrucker noch einer Zone zugeordnet");
  });
});

describe("Verbindung prüfen", () => {
  it("fragt erst auf Wunsch ab und meldet den Pi im Obergeschoss als nicht erreichbar", async () => {
    const core = mock();
    const probe = vi.spyOn(core.printers, "probe");
    renderWith(core);
    await ready();
    expect(probe).not.toHaveBeenCalled();

    await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    const notice = await within(card("Keller (Pi)")).findByRole("status");
    expect(notice).toHaveTextContent("Keller (Pi): Der Druckdienst antwortet auf keiner Adresse.");
    expect(notice).toHaveTextContent("Ist dieses Gerät im WLAN des Pi");
    // Eigene Etiketten stehen für ihn aus: Der Notweg wird angeboten, mit dem Hinweis, dass die App das Ergebnis nicht erfährt.
    expect(within(notice).getByRole("button", { name: "Über die Seite des Druckers drucken" })).toBeInTheDocument();
    expect(notice).toHaveTextContent("Stowly erfährt das Ergebnis nicht und fragt danach, ob gedruckt wurde.");

    await userEvent.click(within(card("Küche (Bild)")).getByRole("button", { name: "Verbindung prüfen: Küche (Bild)" }));
    expect(await within(card("Küche (Bild)")).findByText("Drucker bereit.")).toBeInTheDocument();
    expect(probe).toHaveBeenCalledTimes(2);
  });

  it("erreicht den Pi in seinem WLAN und nennt die Adresse", async () => {
    renderApp({ scenarios: ["at-pi", "offline"] }, ROUTES.printers);
    await ready();
    await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    const notice = await within(card("Keller (Pi)")).findByRole("status");
    expect(notice).toHaveTextContent("Drucker bereit.");
    expect(notice).toHaveTextContent("Erreicht über https://10.71.83.1:8443.");

    // Im Keller fehlt der Server: Der Drucker dort oben ist nicht zu erreichen.
    await userEvent.click(within(card("Küche (Bild)")).getByRole("button", { name: "Verbindung prüfen: Küche (Bild)" }));
    expect(await within(card("Küche (Bild)")).findByRole("status")).toHaveTextContent("Küche (Bild): Der Server ist nicht erreichbar.");
  });

  it("hat für jeden Grund einen Satz, der sagt, was zu tun ist", async () => {
    const cases: [PrinterProblem, string, string][] = [
      ["offline", "Der Server ist nicht erreichbar.", "Dieser Drucker hängt am Server."],
      ["unavailable", "Der Druckdienst des Servers läuft nicht.", "den Grund nennt sein Log"],
      ["unreachable", "Der Druckdienst antwortet auf keiner Adresse.", "der CA von Stowly vertrauen"],
      ["certificate", "Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.", "Dieses Gerät muss der CA von Stowly vertrauen"],
      ["mixed_content", "Der Browser sperrt die http-Adresse des Pi.", "Stowly läuft hier über HTTPS"],
      ["permission", "Der Browser hat den Zugriff auf das lokale Netzwerk abgelehnt.", "In den Einstellungen des Browsers"],
      ["blocked", "Der Druckdienst antwortet, lässt diese App aber nicht zu.", `als erlaubter Ursprung: ${window.location.origin}`],
      ["not_verified", "Die Gegenstelle hat sich nicht als Druckdienst von Stowly ausgewiesen.", "Das Token dieses Druckers prüfen"],
      ["unknown_printer", "Der Druckdienst kennt keinen Drucker mit diesem Namen.", "Namen des Druckers im Dienst"],
      ["insecure_context", "Direktdruck geht nur über die HTTPS-Adresse.", "Stowly über seine HTTPS-Adresse öffnen"],
    ];
    for (const [problem, title, advice] of cases) {
      const base = mock();
      const core: Core = {
        ...base,
        printers: { ...base.printers, probe: async () => ({ reachable: problem === "unknown_printer", url: null, health: null, problem, error: "Rückfall des Kerns" }) },
      };
      renderWith(core);
      await ready();
      await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
      const notice = await within(card("Keller (Pi)")).findByRole("status");
      expect(notice, problem).toHaveTextContent(`Keller (Pi): ${title}`);
      expect(notice, problem).toHaveTextContent(advice);
      // Den Notweg gibt es nur dort, wo er hilft.
      const handoff = within(notice).queryByRole("button", { name: "Über die Seite des Druckers drucken" });
      expect(handoff !== null, problem).toBe(["unreachable", "permission", "insecure_context", "certificate", "mixed_content"].includes(problem));
      document.body.innerHTML = "";
    }
  });

  it("sagt, wenn es den Drucker nicht mehr gibt", async () => {
    const base = mock();
    const core: Core = {
      ...base,
      printers: {
        ...base.printers,
        probe: async () => {
          throw new CoreError("not_found", "printer gone");
        },
      },
    };
    renderWith(core);
    await ready();
    await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    expect(await within(card("Keller (Pi)")).findByRole("alert")).toHaveTextContent("Diesen Drucker gibt es nicht mehr.");
  });
});

describe("Verbindung dieses Geräts (seit 0.9.0)", () => {
  const UNREACHABLE = "Dieses Gerät: gerade nicht erreichbar, zuletzt erreicht vor 2 Stunden.";
  const READY = "Dieses Gerät: erreichbar und bereit.";

  async function probe(name: string): Promise<void> {
    await userEvent.click(within(card(name)).getByRole("button", { name: `Verbindung prüfen: ${name}` }));
  }

  it("fragt beim Öffnen einmal leise nach und sagt das Ergebnis in einer Zeile über „Zuletzt gesehen“, ohne Kasten", async () => {
    const core = mock();
    const refresh = vi.spyOn(core.printers, "refresh");
    const asked = vi.spyOn(core.printers, "probe");
    renderWith(core);
    await ready();
    await waitFor(() => expect(ownLine("Keller (Pi)")).toHaveTextContent(UNREACHABLE));
    expect(ownLine("Keller (Pi)")?.nextElementSibling).toHaveTextContent(/^Zuletzt gesehen/);
    expect(ownLine("Küche (Bild)")).toHaveTextContent(READY);
    expect(within(card("Keller (Pi)")).queryByRole("status")).not.toBeInTheDocument();
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(asked).not.toHaveBeenCalled();
  });

  it("nennt jeden Zustand, mit dem Grund dahinter, wenn er mehr sagt", async () => {
    const core = mock();
    renderWith(core);
    await ready();
    const line = () => ownLine("Keller (Pi)")?.textContent;
    await waitFor(() => expect(line()).toBe(UNREACHABLE));
    act(() => core.control.setPiProblem("certificate"));
    expect(line()).toBe(`${UNREACHABLE} Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.`);
    act(() => core.control.setPiReachedAt(null));
    expect(line()).toBe("Dieses Gerät hat den Drucker noch nicht erreicht. Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.");
    act(() => core.control.setPiProblem("unknown_printer"));
    expect(line()).toBe("Dieses Gerät: erreichbar, aber nicht bereit. Der Druckdienst kennt keinen Drucker mit diesem Namen.");
    // Der Browser müsste erst fragen: Es bleibt bei dem, was von früher bekannt ist.
    const today = new Date();
    act(() => {
      core.control.setPiProblem(null);
      core.control.setLocalNetworkPermission("prompt");
      core.control.setPiReachedAt(new Date(today.getFullYear(), today.getMonth(), today.getDate() - 3, 12).toISOString());
    });
    expect(line()).toBe("Dieses Gerät: zuletzt erreicht vor 3 Tagen.");
    act(() => core.control.setPiReachedAt(null));
    expect(line()).toBeUndefined();
    // Der große Kasten mit Rat bleibt „Verbindung prüfen“ vorbehalten.
    expect(within(card("Keller (Pi)")).queryByRole("status")).not.toBeInTheDocument();
  });

  it("nennt bei einem Druckdienst, der das Format nicht kann, was ihm fehlt", async () => {
    const turned: LabelTemplatesInfo = { paper: "29", schema: 3, hashes: { package: "a1", zone: "b1" } };
    const base = mock({ scenarios: ["pi-outdated", "at-pi"] });
    renderWith({ ...base, labels: { ...base.labels, templates: async () => turned } });
    await ready();
    await waitFor(() => expect(ownLine("Keller (Pi)")?.textContent).toBe("Dieses Gerät: erreichbar, aber nicht bereit. Der Druckdienst kann noch keine gedrehten Etiketten."));
  });

  it("wiederholt direkt nach „Verbindung prüfen“ nicht dessen Ergebnis und meldet sich wieder, sobald es anders steht", async () => {
    const core = mock();
    renderWith(core);
    await ready();
    await waitFor(() => expect(ownLine("Keller (Pi)")).toHaveTextContent(UNREACHABLE));
    await probe("Keller (Pi)");
    expect(await within(card("Keller (Pi)")).findByText("Keller (Pi): Der Druckdienst antwortet auf keiner Adresse.")).toBeInTheDocument();
    expect(ownLine("Keller (Pi)")).toBeNull();
    // Dieses Gerät wechselt in das WLAN des Pi und prüft dort noch einmal …
    act(() => core.control.setPiReachable(true));
    expect(ownLine("Keller (Pi)")).toHaveTextContent(READY);
    await probe("Keller (Pi)");
    expect(await within(card("Keller (Pi)")).findByText("Drucker bereit.")).toBeInTheDocument();
    expect(ownLine("Keller (Pi)")).toBeNull();
    // … und verlässt es wieder.
    act(() => core.control.setPiReachable(false));
    expect(ownLine("Keller (Pi)")).toHaveTextContent("Dieses Gerät: gerade nicht erreichbar, zuletzt erreicht gerade eben.");
  });

  it("nennt nach „Verbindung prüfen“ dieses Gerät als das, das den Drucker zuletzt gesehen hat", async () => {
    const core = renderApp({ scenarios: ["at-pi"] }, ROUTES.printers);
    await ready();
    const session = value(core.session.state);
    const name = session.status === "signed_in" ? session.device.name : "";
    await probe("Keller (Pi)");
    await waitFor(() => expect(card("Keller (Pi)")).toHaveTextContent(`Zuletzt gesehen gerade eben durch „${name}“ (`));
    // Der Stand ist frisch: Das Urteil trägt wieder seine Farbe.
    expect(badge("Keller (Pi)")).toHaveTextContent(/^bereit$/);
    expect(badge("Keller (Pi)")).toHaveClass("success");
  });
});

describe("Etiketten", () => {
  const data = createSampleData();
  const packageOf = (n: number) => data.printJobs.find((entry) => entry.id === sampleUuid(4, n))?.package_id ?? "";

  it("listet die Etiketten in jedem Zustand: zu klären, ausstehend, Verlauf", async () => {
    renderApp({}, ROUTES.printers);
    await ready();
    const labels = section("Etiketten");
    expect(within(labels).getByRole("heading", { name: "Wurde das Etikett gedruckt?" })).toBeInTheDocument();
    expect(within(labels).getByRole("heading", { name: "Ausstehend" })).toBeInTheDocument();
    expect(within(labels).getByRole("heading", { name: "Verlauf" })).toBeInTheDocument();
    expect(within(labels).getAllByRole("listitem")).toHaveLength(9);

    const unknown = labelRow(packageOf(3));
    expect(unknown).toHaveTextContent("unklar");
    expect(unknown).toHaveTextContent("Der Druck wurde mittendrin unterbrochen.");
    expect(unknown).toHaveTextContent("Keller (Pi)");

    const own = labelRow(packageOf(1));
    expect(own).toHaveTextContent("ausstehend");
    expect(own).toHaveTextContent(/angefordert vor \d+ Minuten/);
    expect(within(own).queryByRole("button", { name: /Hier drucken/ })).not.toBeInTheDocument();

    // Ein anderes Gerät hat es angefordert: anzeigen, übernehmen oder verwerfen.
    const foreign = labelRow(packageOf(6));
    expect(foreign).toHaveTextContent("Ein anderes Gerät hat dieses Etikett angefordert und druckt es, sobald es beim Drucker ist.");
    expect(foreign).toHaveTextContent("Das andere Gerät druckt es dann nicht mehr, sobald es abgeglichen hat.");
    expect(within(foreign).getByRole("button", { name: /Hier drucken/ })).toBeInTheDocument();
    expect(within(foreign).getByRole("button", { name: /Verwerfen/ })).toBeInTheDocument();

    const failed = labelRow(packageOf(4));
    expect(failed).toHaveTextContent("fehlgeschlagen");
    expect(failed).toHaveTextContent("Es sind keine Etiketten eingelegt.");
    expect(within(failed).getByRole("button", { name: /Erneut drucken/ })).toBeInTheDocument();

    expect(labelRow(packageOf(5))).toHaveTextContent("gedruckt");
    expect(within(labelRow(packageOf(5))).queryByRole("button")).not.toBeInTheDocument();
    expect(labelRow(packageOf(8))).toHaveTextContent("gesendet");
    expect(labelRow(packageOf(9))).toHaveTextContent("verworfen");
    expect(within(labelRow(packageOf(9))).getByRole("button", { name: /Erneut drucken/ })).toBeInTheDocument();
    // Am Bild-Treiber gedruckt: Das Etikett lässt sich ansehen.
    expect(within(labelRow(packageOf(7))).getByRole("button", { name: /Etikett ansehen/ })).toBeInTheDocument();
  });

  it("druckt auf Wunsch jetzt und sagt, warum es im Obergeschoss nicht geht", async () => {
    const core = mock();
    const flush = vi.spyOn(core.print, "flush");
    renderWith(core);
    await ready();
    const labels = section("Etiketten");
    expect(flush).not.toHaveBeenCalled();
    expect(labels).toHaveTextContent("kann der Browser einmal fragen, ob Stowly auf Geräte im lokalen Netzwerk zugreifen darf");
    await userEvent.click(within(labels).getByRole("button", { name: "Jetzt drucken (2)" }));

    const report = await within(labels).findByLabelText("Ergebnis des Druckversuchs");
    expect(flush).toHaveBeenCalledTimes(1);
    expect(report).toHaveTextContent("2 Etiketten stehen weiter aus.");
    expect(report).toHaveTextContent("Keller (Pi): Der Druckdienst antwortet auf keiner Adresse.");
    expect(report).toHaveTextContent("Ist dieses Gerät im WLAN des Pi");
    expect(within(report).getByRole("button", { name: "Über die Seite des Druckers drucken" })).toBeInTheDocument();
    expect(value(core.data.printJobs).filter((entry) => entry.state === "pending" && entry.device_id === DEVICE_IDS.current)).toHaveLength(2);
  });

  it("nennt im Bericht einen gelöschten Drucker, bei dem noch ein abgeschicktes Etikett hängt", async () => {
    // core.ts, printers.remove: Ein Etikett, das schon an den Drucker abgeschickt war, bleibt bei ihm.
    const base = mock();
    const core: Core = {
      ...base,
      print: {
        ...base.print,
        flush: async () => ({
          delivered: 0,
          pending: 2,
          problems: [{ printer_id: "30000000-0000-4000-8000-0000000000aa", problem: "unreachable", message: "Rückfall des Kerns" }],
        }),
      },
    };
    renderWith(core);
    await ready();
    const labels = section("Etiketten");
    await userEvent.click(within(labels).getByRole("button", { name: "Jetzt drucken (2)" }));
    const report = await within(labels).findByLabelText("Ergebnis des Druckversuchs");
    expect(report).toHaveTextContent("Gelöschter Drucker: Der Druckdienst antwortet auf keiner Adresse.");
    // Den Notweg gibt es nur zu einem Drucker, den es noch gibt.
    expect(within(report).queryByRole("button", { name: "Über die Seite des Druckers drucken" })).not.toBeInTheDocument();
  });

  it("nimmt den Bericht zurück, sobald die Etiketten doch noch gedruckt sind", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    const labels = section("Etiketten");
    await userEvent.click(within(labels).getByRole("button", { name: "Jetzt drucken (2)" }));
    expect(await within(labels).findByLabelText("Ergebnis des Druckversuchs")).toHaveTextContent("2 Etiketten stehen weiter aus.");

    // Das Gerät kommt ins WLAN des Pi: Die Etiketten gehen von selbst hinaus.
    act(() => core.control.setPiReachable(true));
    await waitFor(() => expect(job(core, sampleUuid(4, 1)).state).toBe("printed"));
    await waitFor(() => expect(within(labels).queryByLabelText("Ergebnis des Druckversuchs")).not.toBeInTheDocument());
    expect(within(labels).queryByRole("button", { name: /Jetzt drucken/ })).not.toBeInTheDocument();
  });

  it("druckt im WLAN des Pi und meldet, was angekommen ist", async () => {
    const core = renderApp({ scenarios: ["at-pi"] }, ROUTES.printers);
    await ready();
    const labels = section("Etiketten");
    await userEvent.click(within(labels).getByRole("button", { name: "Jetzt drucken (2)" }));
    expect(await within(labels).findByLabelText("Ergebnis des Druckversuchs")).toHaveTextContent("2 Etiketten sind beim Drucker angekommen.");
    await waitFor(() => expect(job(core, sampleUuid(4, 1)).state).toBe("printed"));
    expect(job(core, sampleUuid(4, 2)).state).toBe("printed");
    // Das fremde Etikett stellt dieses Gerät nicht zu.
    expect(job(core, sampleUuid(4, 6)).state).toBe("pending");
    expect(within(labels).queryByRole("button", { name: /Jetzt drucken/ })).not.toBeInTheDocument();
    expect(labelRow(packageOf(1))).toHaveTextContent("gedruckt");
  });

  it("zeigt, wenn der Druck scheitert, und druckt auf Wunsch erneut: als neues Etikett", async () => {
    const core = renderApp({ scenarios: ["at-pi"] }, ROUTES.printers);
    await ready();
    core.control.setPrintOutcome("failed");
    await userEvent.click(within(section("Etiketten")).getByRole("button", { name: "Jetzt drucken (2)" }));
    await waitFor(() => expect(job(core, sampleUuid(4, 1))).toMatchObject({ state: "failed", error: "no_media" }));
    const row = labelRow(packageOf(1));
    expect(row).toHaveTextContent("Es sind keine Etiketten eingelegt.");

    core.control.setPrintOutcome("printed");
    const before = value(core.data.printJobs).length;
    await userEvent.click(within(row).getByRole("button", { name: /Erneut drucken/ }));
    await waitFor(() => expect(value(core.data.printJobs)).toHaveLength(before + 1));
    // Das alte bleibt, wie es ist; das neue wird gedruckt.
    expect(job(core, sampleUuid(4, 1)).state).toBe("failed");
    const fresh = value(core.data.printJobs).find((entry) => entry.package_id === packageOf(1) && entry.id !== sampleUuid(4, 1));
    await waitFor(() => expect(job(core, fresh?.id ?? "").state).toBe("printed"));
    expect(await screen.findByText("Neues Etikett angefordert")).toBeInTheDocument();
  });

  it("fragt bei unklarem Ausgang nach: Ja vermerkt es als gedruckt", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    const row = labelRow(packageOf(3));
    await userEvent.click(within(row).getByRole("button", { name: /^Ja, gedruckt/ }));
    await waitFor(() => expect(job(core, sampleUuid(4, 3))).toMatchObject({ state: "printed", error: null }));
    expect(within(section("Etiketten")).queryByRole("heading", { name: "Wurde das Etikett gedruckt?" })).not.toBeInTheDocument();
    expect(labelRow(packageOf(3))).toHaveTextContent("gedruckt");
  });

  it("bietet nach einem Nein an, erneut zu drucken", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    await userEvent.click(within(labelRow(packageOf(3))).getByRole("button", { name: /^Nein, nicht gedruckt/ }));
    await waitFor(() => expect(job(core, sampleUuid(4, 3))).toMatchObject({ state: "failed", error: "not_printed" }));
    const row = labelRow(packageOf(3));
    expect(row).toHaveTextContent("Auf Nachfrage als nicht gedruckt vermerkt.");

    // Zweimal angeboten: in der Meldung und an der Zeile.
    const before = value(core.data.printJobs).length;
    await userEvent.click(screen.getByRole("button", { name: "Erneut drucken" }));
    await waitFor(() => expect(value(core.data.printJobs)).toHaveLength(before + 1));
    expect(value(core.data.printJobs).filter((entry) => entry.package_id === packageOf(3) && entry.state === "pending")).toHaveLength(1);
    expect(within(row).getByRole("button", { name: /Erneut drucken/ })).toBeInTheDocument();
  });

  it("führt den Fokus weiter, wenn eine Antwort die Zeile wegräumt", async () => {
    const jobs = data.printJobs.map((entry) => (entry.id === sampleUuid(4, 1) || entry.id === sampleUuid(4, 2) ? { ...entry, state: "unknown" as const, error: "handoff" } : entry));
    const core = renderApp({ data: { printJobs: jobs } }, ROUTES.printers);
    await ready();
    // Ja: weiter zur nächsten Nachfrage, und zwar an die Zeile selbst. Ein zweites Enter beantwortet so nichts.
    const asking = within(section("Etiketten")).getByRole("heading", { name: "Wurden diese Etiketten gedruckt?" }).closest("div")?.parentElement as HTMLElement;
    const first = within(asking).getAllByRole("listitem")[0];
    await userEvent.click(within(first as HTMLElement).getByRole("button", { name: /^Ja, gedruckt/ }));
    await waitFor(() => expect(value(core.data.printJobs).filter((entry) => entry.state === "unknown")).toHaveLength(2));
    await waitFor(() => expect(document.activeElement?.tagName).toBe("LI"));
    expect(within(document.activeElement as HTMLElement).getByRole("button", { name: /^Ja, gedruckt/ })).toBeInTheDocument();
    // Nein: weiter zu „Erneut drucken“ an derselben Packung.
    await userEvent.click(within(labelRow(packageOf(2))).getByRole("button", { name: /^Nein, nicht gedruckt/ }));
    await waitFor(() => expect(job(core, sampleUuid(4, 2)).state).toBe("failed"));
    await waitFor(() => expect(within(labelRow(packageOf(2))).getByRole("button", { name: /^Erneut drucken/ })).toHaveFocus());
  });

  it("zeigt den Spinner an der gedrückten Schaltfläche einer Zeile, die dabei den Fokus behält", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    // Das Verwerfen wartet, bis der Test es freigibt.
    let release: () => void = () => undefined;
    const cancel = core.print.cancel.bind(core.print);
    vi.spyOn(core.print, "cancel").mockImplementation(async (id) => {
      await new Promise<void>((resolve) => {
        release = resolve;
      });
      return cancel(id);
    });
    const row = labelRow(packageOf(6));
    const discard = within(row).getByRole("button", { name: /^Verwerfen/ });
    const takeOver = within(row).getByRole("button", { name: /^Hier drucken/ });
    await userEvent.click(discard);
    expect(discard).toHaveFocus();
    expect(discard).toHaveAttribute("aria-busy", "true");
    expect(discard).toBeUnavailable();
    // Die andere Handlung derselben Zeile ist gesperrt, arbeitet aber nicht.
    expect(takeOver).toBeUnavailable();
    expect(takeOver).not.toHaveAttribute("aria-busy");

    await act(async () => {
      release();
    });
    await waitFor(() => expect(job(core, sampleUuid(4, 6)).state).toBe("cancelled"));
  });

  it("lässt den Fokus nach „Verwerfen“ und „Hier drucken“ bei den ausstehenden Etiketten, nicht an „Erneut drucken“", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    await userEvent.click(within(labelRow(packageOf(6))).getByRole("button", { name: /^Hier drucken/ }));
    await waitFor(() => expect(job(core, sampleUuid(4, 6)).state).toBe("cancelled"));
    await waitFor(() => expect(document.activeElement?.tagName).toBe("LI"));
    expect(document.activeElement?.closest('[data-group="waiting"]')).not.toBeNull();

    await userEvent.click(within(labelRow(packageOf(1))).getByRole("button", { name: /^Verwerfen/ }));
    await waitFor(() => expect(job(core, sampleUuid(4, 1)).state).toBe("cancelled"));
    await waitFor(() => expect(document.activeElement?.tagName).toBe("LI"));
    expect(document.activeElement?.closest('[data-group="waiting"]')).not.toBeNull();
  });

  it("klärt mehrere unklare Etiketten auf einmal", async () => {
    const jobs = data.printJobs.map((entry) => (entry.id === sampleUuid(4, 1) || entry.id === sampleUuid(4, 2) ? { ...entry, state: "unknown" as const, error: "handoff" } : entry));
    const core = renderApp({ data: { printJobs: jobs } }, ROUTES.printers);
    await ready();
    const labels = section("Etiketten");
    expect(within(labels).getByRole("heading", { name: "Wurden diese Etiketten gedruckt?" })).toBeInTheDocument();
    expect(labels).toHaveTextContent("An die Seite des Druckers übergeben; die App kennt den Ausgang nicht.");
    await userEvent.click(within(labels).getByRole("button", { name: "Alle gedruckt" }));
    await waitFor(() => expect(value(core.data.printJobs).filter((entry) => entry.state === "unknown")).toHaveLength(0));
    expect(job(core, sampleUuid(4, 1)).state).toBe("printed");
    expect(await screen.findByText("3 Etiketten als gedruckt vermerkt")).toBeInTheDocument();
  });

  it("übernimmt ein ausstehendes Etikett eines anderen Geräts", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    const before = value(core.data.printJobs).length;
    await userEvent.click(within(labelRow(packageOf(6))).getByRole("button", { name: /Hier drucken/ }));
    await waitFor(() => expect(job(core, sampleUuid(4, 6)).state).toBe("cancelled"));
    const jobs = value(core.data.printJobs);
    expect(jobs).toHaveLength(before + 1);
    expect(jobs.find((entry) => entry.package_id === packageOf(6) && entry.state === "pending")?.device_id).toBe(DEVICE_IDS.current);
    expect(await screen.findByText("Übernommen: Dieses Gerät druckt das Etikett jetzt.")).toBeInTheDocument();
    expect(within(section("Etiketten")).getByRole("button", { name: "Jetzt drucken (3)" })).toBeInTheDocument();
  });

  it("verwirft ein ausstehendes Etikett", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    await userEvent.click(within(labelRow(packageOf(1))).getByRole("button", { name: /Verwerfen/ }));
    await waitFor(() => expect(job(core, sampleUuid(4, 1)).state).toBe("cancelled"));
    expect(within(section("Etiketten")).getByRole("button", { name: "Jetzt drucken (1)" })).toBeInTheDocument();
    expect(labelRow(packageOf(1))).toHaveTextContent("verworfen");
  });

  it("bietet „Jetzt drucken“ nicht an, solange kein eigenes Etikett einen Drucker hat", async () => {
    const zones = data.zones.map((zone) => ({ ...zone, printer_id: null }));
    const jobs = data.printJobs.map((entry) => (entry.state === "pending" ? { ...entry, printer_id: null } : entry));
    renderApp({ data: { zones, printJobs: jobs, settings: { ...data.settings, default_printer_id: null } } }, ROUTES.printers);
    await ready();
    expect(labelRow(packageOf(1))).toHaveTextContent("kein Drucker zugeordnet");
    expect(labelRow(packageOf(2))).toHaveTextContent("kein Drucker zugeordnet");
    expect(within(section("Etiketten")).queryByRole("button", { name: /Jetzt drucken/ })).not.toBeInTheDocument();
  });

  it("sagt, wenn ein Etikett keinen Drucker hat, und führt zur Zuordnung", async () => {
    const zones = data.zones.map((zone) => ({ ...zone, printer_id: null }));
    // Eines der beiden eigenen Etiketten verliert seinen Drucker, das andere behält ihn.
    const jobs = data.printJobs.map((entry) => (entry.id === sampleUuid(4, 1) ? { ...entry, printer_id: null } : entry));
    const core = mock({ data: { zones, printJobs: jobs, settings: { ...data.settings, default_printer_id: null } } });
    renderWith(core);
    await ready();
    const row = labelRow(packageOf(1));
    expect(row).toHaveTextContent("kein Drucker zugeordnet");
    expect(row).toHaveTextContent("Das Etikett bleibt stehen, bis es einen Standarddrucker oder einen Drucker für die Zone gibt.");
    expect(within(row).getByRole("button", { name: "Zur Zuordnung" })).toBeInTheDocument();

    // Gezählt wird nur, was sich drucken lässt.
    await userEvent.click(within(section("Etiketten")).getByRole("button", { name: "Jetzt drucken (1)" }));
    const report = await within(section("Etiketten")).findByLabelText("Ergebnis des Druckversuchs");
    expect(report).toHaveTextContent("Dem Etikett ist kein Drucker zugeordnet.");
    expect(report).toHaveTextContent("Einen Standarddrucker wählen oder der Zone einen Drucker zuordnen.");
    expect(within(report).getByRole("button", { name: "Zur Zuordnung" })).toBeInTheDocument();
  });

  it("zeigt das Bild eines Etiketts, das der Bild-Treiber geschrieben hat, und sagt offline, dass der Server fehlt", async () => {
    const core = renderApp({}, ROUTES.printers);
    await ready();
    await userEvent.click(within(labelRow(packageOf(7))).getByRole("button", { name: /Etikett ansehen/ }));
    const dialog = screen.getByRole("dialog", { name: "Gedrucktes Etikett" });
    const image = await within(dialog).findByRole("img", { name: "Etikett: Basmati Reis" });
    expect(image).toHaveAttribute("src", expect.stringMatching(/^blob:/));
    expect(dialog).toHaveTextContent("So hat der Drucker „Küche (Bild)“ das Etikett geschrieben.");
    await userEvent.click(within(dialog).getAllByRole("button", { name: "Schließen" })[1] as HTMLElement);

    core.control.setOnline(false);
    await userEvent.click(within(labelRow(packageOf(7))).getByRole("button", { name: /Etikett ansehen/ }));
    const offline = screen.getByRole("dialog", { name: "Gedrucktes Etikett" });
    expect(await within(offline).findByText("Das Bild liegt beim Server, und der ist gerade nicht erreichbar.")).toBeInTheDocument();
    expect(within(offline).queryByRole("alert")).not.toBeInTheDocument();
    // Der Server ist wieder da: Das Bild kommt von selbst.
    core.control.setOnline(true);
    expect(await within(offline).findByRole("img", { name: "Etikett: Basmati Reis" })).toBeInTheDocument();
  });

  it("zeigt ältere Etiketten erst auf Wunsch", async () => {
    const pkg = data.packages[0];
    const many: PrintJob[] = Array.from({ length: 30 }, (_, index) => ({
      id: sampleUuid(8, index + 1),
      kind: "package" as const,
      package_id: pkg?.id ?? null,
      zone_id: null,
      printer_id: PRINTER_IDS.kitchen,
      state: "printed" as const,
      error: null,
      boot_id: "server",
      device_id: DEVICE_IDS.current,
      created_at: new Date(Date.now() - (index + 1) * 3_600_000).toISOString(),
      updated_at: new Date(Date.now() - (index + 1) * 3_600_000).toISOString(),
    }));
    renderApp({ data: { printJobs: many } }, ROUTES.printers);
    await ready();
    const labels = section("Etiketten");
    expect(within(labels).getAllByRole("listitem")).toHaveLength(12);
    await userEvent.click(within(labels).getByRole("button", { name: "18 ältere Etiketten zeigen" }));
    expect(within(labels).getAllByRole("listitem")).toHaveLength(30);
  });

  it("bleibt am Handy bedienbar", async () => {
    setTestViewport(375);
    const core = renderApp({}, ROUTES.printers);
    await ready();
    await userEvent.click(within(labelRow(packageOf(3))).getByRole("button", { name: /^Ja, gedruckt/ }));
    await waitFor(() => expect(job(core, sampleUuid(4, 3)).state).toBe("printed"));
    expect(within(card("Keller (Pi)")).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" })).toBeInTheDocument();
  });
});

describe("Notweg über die Seite des Druckers", () => {
  it("öffnet die Seite unmittelbar im Klick, übergibt die Etiketten und fragt danach, ob gedruckt wurde", async () => {
    const replace = vi.fn();
    const tab = { opener: {} as unknown, location: { replace }, close: vi.fn() };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    const core = mock();
    const handoff = vi.spyOn(core.print, "handoff");
    renderWith(core);
    await ready();
    await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    const notice = await within(card("Keller (Pi)")).findByRole("status");
    await userEvent.click(within(notice).getByRole("button", { name: "Über die Seite des Druckers drucken" }));

    // Das Fenster entsteht vor dem Aufruf des Kerns, sonst blockt der Browser es.
    expect(open).toHaveBeenCalledWith("about:blank", "_blank");
    expect(open.mock.invocationCallOrder[0]).toBeLessThan(handoff.mock.invocationCallOrder[0] ?? 0);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("http://10.71.83.1:8080/p#attrappe-2"));
    expect(tab.opener).toBeNull();
    expect(await screen.findByText(/2 Etiketten an die Seite des Druckers übergeben\. Stowly fragt danach, ob gedruckt wurde\./)).toBeInTheDocument();
    expect(job(core, sampleUuid(4, 1))).toMatchObject({ state: "unknown", error: "handoff" });
    expect(within(section("Etiketten")).getByRole("heading", { name: "Wurden diese Etiketten gedruckt?" })).toBeInTheDocument();
  });

  it("zeigt die Adresse als Verweis, wenn der Browser das neue Fenster blockiert", async () => {
    vi.spyOn(window, "open").mockReturnValue(null);
    const core = mock();
    renderWith(core);
    await ready();
    await userEvent.click(within(section("Etiketten")).getByRole("button", { name: "Jetzt drucken (2)" }));
    const report = await within(section("Etiketten")).findByLabelText("Ergebnis des Druckversuchs");
    await userEvent.click(within(report).getByRole("button", { name: "Über die Seite des Druckers drucken" }));
    const link = await screen.findByRole("link", { name: "Seite des Druckers öffnen" });
    expect(link).toHaveAttribute("href", "http://10.71.83.1:8080/p#attrappe-2");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
    expect(screen.getByText(/Die Seite des Druckers druckt sie nach einem Tipp auf „Drucken“\./)).toBeInTheDocument();

    // Der Verweis gilt nur, solange eines der übergebenen Etiketten offen ist: Ist die Nachfrage
    // beantwortet, verschwindet er. Sonst druckte ein späterer Tipp darauf die Etiketten womöglich
    // ein zweites Mal (nach einem Neustart des Pi kennt sein Dienst die Aufträge nicht mehr).
    await userEvent.click(within(section("Etiketten")).getByRole("button", { name: "Alle gedruckt" }));
    await waitFor(() => expect(screen.queryByRole("link", { name: "Seite des Druckers öffnen" })).not.toBeInTheDocument());
  });

  it("schließt das Fenster wieder, wenn nichts zu übergeben ist, und sagt mit dem Satz des Kerns, warum", async () => {
    // Der Kern übergibt nur nie abgeschickte Etiketten (core.ts, `print.handoff`); warum nichts übrig
    // bleibt, weiß nur er: Die Oberfläche zeigt bei "not_found" seinen Satz.
    const reasons = [
      "Für diesen Drucker steht kein eigenes Etikett aus.",
      "Die ausstehenden Etiketten dieses Druckers sind vielleicht schon beim Drucker angekommen und gehen deshalb nicht über die Seite des Druckdienstes.",
    ];
    for (const reason of reasons) {
      const tab = { opener: {} as unknown, location: { replace: vi.fn() }, close: vi.fn() };
      vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
      const base = mock();
      const core: Core = {
        ...base,
        print: {
          ...base.print,
          handoff: async () => {
            throw new CoreError("not_found", reason);
          },
        },
      };
      renderWith(core);
      await ready();
      await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
      const notice = await within(card("Keller (Pi)")).findByRole("status");
      await userEvent.click(within(notice).getByRole("button", { name: "Über die Seite des Druckers drucken" }));
      expect(await screen.findByText(reason)).toBeInTheDocument();
      expect(tab.close).toHaveBeenCalledTimes(1);
      expect(tab.location.replace).not.toHaveBeenCalled();
      cleanup();
    }
  });
});

describe("Urteil aus Dienst und Drucker (seit 0.5.0)", () => {
  /** Ein Ergebnis von „Verbindung prüfen", wie es der Kern liefert: Der Dienst antwortet, der Drucker meldet `status`. */
  function answered(printerName: string, status: DriverStatus, loaded: ServicePaper | null = null, version = "0.5.0"): PrinterProbe {
    return {
      reachable: true,
      url: null,
      health: {
        app: "stowly-print",
        version,
        protocol: 1,
        boot_id: "boot",
        uptime_s: 1,
        proof: null,
        host: null,
        template_schemas: [1, 2],
        printers: [
          {
            name: printerName,
            driver: "brother_ql",
            model: "QL-570",
            capabilities: { dpi: 300, media: { width_mm: 62, length_mm: null, printable_px: 696 }, cutter: true, colors: ["black"], status_query: true, confirms_print: true },
            status,
            loaded,
          },
        ],
      },
      problem: null,
      error: null,
    };
  }

  it("ist gelb mit Rat, wenn der Pi antwortet und der Drucker nicht; zuletzt gesehen steht der Rat schon vor dem Prüfen", async () => {
    renderApp({ scenarios: ["printer-off"] }, ROUTES.printers);
    await ready();
    const cellar = card("Keller (Pi)");
    // Das rote Abzeichen bleibt; darunter jetzt der Rat statt einer kleinen Fehlerliste.
    expect(cellar).toHaveTextContent("nicht verbunden");
    const seen = within(cellar).getByRole("status");
    expect(seen).toHaveTextContent("Der Drucker ist aus oder nicht verbunden.");
    expect(within(seen).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["Drucker einschalten.", "USB-Kabel an Drucker und Pi prüfen.", "Dann noch einmal „Verbindung prüfen“."]);

    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    const verdict = await within(cellar).findByText("Der Pi antwortet, der Drucker nicht.");
    expect(verdict.closest("[role=status]")).toHaveTextContent("USB-Kabel an Drucker und Pi prüfen.");
    expect(cellar).not.toHaveTextContent("Drucker bereit.");
    // Nach dem Prüfen gilt dessen Urteil; der Rat zum zuletzt Gesehenen steht nicht noch einmal da.
    expect(within(cellar).getAllByRole("status")).toHaveLength(1);
  });

  it("ist grün nur mit bereitem Drucker und nennt nach dem Prüfen die eingelegte Rolle", async () => {
    renderApp({ scenarios: ["at-pi"] }, ROUTES.printers);
    await ready();
    const cellar = card("Keller (Pi)");
    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    const notice = await within(cellar).findByRole("status");
    expect(notice).toHaveTextContent("Drucker bereit.");
    expect(notice).toHaveTextContent("Rolle: 62 mm endlos");
    expect(notice).toHaveTextContent("Druckdienst 0.9.0.");
  });

  it("gibt bei falscher Rolle die eingelegte Rolle und das Papier des Haushalts an", async () => {
    renderApp({ scenarios: ["labels-die-cut", "at-pi"] }, ROUTES.printers);
    await ready();
    const cellar = card("Keller (Pi)");
    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    const title = await within(cellar).findByText("Die eingelegte Rolle passt nicht zum Papier des Haushalts.");
    const notice = title.closest("[role=status]");
    expect(notice).toHaveTextContent("Eingelegt ist 62 mm endlos; das Papier des Haushalts ist 62 × 29 mm gestanzt.");
    expect(notice).toHaveTextContent("Die passende Rolle einlegen oder unter „Etiketten gestalten“ das Papier ändern.");
    expect(notice).not.toHaveTextContent("Erwartet wird die 62-mm-Endlosrolle");
  });

  it("rät je nach Anschluss: USB am Server mit dem Hinweis auf den Neustart, Netzwerk", async () => {
    const base = mock();
    await base.printers.create({ name: "Speisekammer", connection: "server", server: { driver: "brother_ql", model: "QL-570", address: "usb://04f9:2028", media: "62" } });
    await base.printers.create({ name: "Flur", connection: "server", server: { driver: "brother_ql", model: "QL-820NWB", address: "tcp://192.168.1.60:9100", media: "62" } });
    const off: DriverStatus = { reachable: false, ready: null, media_detected: null, errors: ["offline"] };
    const core: Core = { ...base, printers: { ...base.printers, probe: async (id) => answered(id, off) } };
    renderWith(core);
    await ready();
    await userEvent.click(within(card("Speisekammer")).getByRole("button", { name: "Verbindung prüfen: Speisekammer" }));
    const atServer = (await within(card("Speisekammer")).findByText("Der Server antwortet, der Drucker nicht.")).closest("[role=status]");
    expect(atServer).toHaveTextContent("USB-Kabel an Drucker und Server prüfen.");
    expect(atServer).toHaveTextContent("Docker sieht einen frisch eingeschalteten Drucker manchmal erst nach einem Neustart von Stowly");
    await userEvent.click(within(card("Flur")).getByRole("button", { name: "Verbindung prüfen: Flur" }));
    const network = (await within(card("Flur")).findByText("Der Server antwortet, der Drucker nicht.")).closest("[role=status]");
    expect(network).toHaveTextContent("Netzwerkkabel oder WLAN des Druckers prüfen");
    expect(network).not.toHaveTextContent("Docker");
  });

  it("hat zu jedem Fehler des Druckers den Rat", async () => {
    const cases: [string, string, string][] = [
      ["no_media", "Es sind keine Etiketten eingelegt.", "Eine Etikettenrolle einlegen."],
      ["cover_open", "Die Klappe des Druckers ist offen.", "Die Klappe des Druckers schließen."],
      ["cutter_jam", "Das Schneidwerk klemmt.", "eingeklemmtes Papier am Schneidwerk vorsichtig entfernen"],
      ["overheated", "Der Drucker ist überhitzt und braucht eine Pause.", "abkühlen lassen"],
    ];
    for (const [code, title, step] of cases) {
      const base = mock();
      const status: DriverStatus = { reachable: true, ready: false, media_detected: code !== "no_media", errors: [code] };
      const core: Core = { ...base, printers: { ...base.printers, probe: async () => answered("ql570", status) } };
      renderWith(core);
      await ready();
      await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
      const notice = (await within(card("Keller (Pi)")).findByText(title)).closest("[role=status]");
      expect(notice, code).toHaveTextContent(step);
      expect(notice, code).toHaveTextContent("Dann noch einmal „Verbindung prüfen“.");
      cleanup();
    }
  });

  it("sagt, wenn der Druckdienst des Pi zu alt für das Papier ist, und bietet Neu koppeln an", async () => {
    renderApp({ scenarios: ["pi-outdated"] }, ROUTES.printers);
    await ready();
    const cellar = card("Keller (Pi)");
    // Ohne Abfrage spricht nur die zuletzt bekannte Version dafür, und die kann überholt sein.
    const notice = await within(cellar).findByText("Der Druckdienst 0.4.0 (zuletzt bekannt) kann dieses Papier nicht.");
    expect(notice.closest("[role=status]")).toHaveTextContent(
      "Ist der Pi inzwischen neuer, genügt einmal „Verbindung prüfen“ mit einem Gerät in seinem WLAN. Wenn nicht, bleiben seine Etiketten ausstehend, bis er neu gekoppelt ist; falsch gedruckt wird nichts. Neu koppeln spielt den neuen Druckdienst ein, Token und Zuordnung bleiben.",
    );
    await userEvent.click(within(cellar).getByRole("button", { name: "Neu koppeln" }));
    const dialog = screen.getByRole("dialog", { name: "Raspberry Pi koppeln" });
    expect(within(dialog).getByLabelText("Drucker")).toHaveDisplayValue("Vorhandenen Drucker übernehmen: Keller (Pi)");
  });

  it("nennt den Stand nicht mehr „zuletzt bekannt“, wenn die leise Nachfrage den alten Druckdienst eben selbst angetroffen hat", async () => {
    renderApp({ scenarios: ["pi-outdated", "at-pi"] }, ROUTES.printers);
    await ready();
    const cellar = card("Keller (Pi)");
    const notice = await within(cellar).findByText("Druckdienst 0.4.0 kann dieses Papier nicht.");
    expect(ownLine("Keller (Pi)")).toHaveTextContent("Dieses Gerät: erreichbar, aber nicht bereit.");
    expect(notice.closest("[role=status]")).toHaveTextContent("Seine Etiketten bleiben ausstehend, bis der Pi neu gekoppelt ist; falsch gedruckt wird nichts. Neu koppeln spielt den neuen Druckdienst ein");
    expect(cellar).not.toHaveTextContent("zuletzt bekannt");
  });

  it("nimmt nach dem Prüfen die frische Angabe des Druckdienstes", async () => {
    renderApp({ scenarios: ["pi-outdated", "at-pi"] }, ROUTES.printers);
    await ready();
    const cellar = card("Keller (Pi)");
    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    await within(cellar).findByRole("button", { name: "Neu koppeln" });
    // Genau ein Hinweis: der aus der Abfrage.
    const notice = within(cellar).getByText("Druckdienst 0.4.0 kann dieses Papier nicht.");
    expect(notice.closest("[role=status]")).toHaveTextContent("Seine Etiketten bleiben ausstehend, bis der Pi neu gekoppelt ist; falsch gedruckt wird nichts. Neu koppeln spielt den neuen Druckdienst ein");
    expect(cellar).not.toHaveTextContent("zuletzt bekannt");
  });

  it("führt im Abschnitt „Etiketten“ zur Gestaltung und nennt das Papier", async () => {
    renderApp({ scenarios: ["labels-die-cut"] }, ROUTES.printers);
    await ready();
    const link = await within(section("Etiketten")).findByRole("link", { name: /Etiketten gestalten/ });
    await waitFor(() => expect(link).toHaveTextContent("Papier: 62 × 29 mm gestanzt"));
    await userEvent.click(link);
    expect(await screen.findByRole("heading", { name: "Etiketten gestalten", level: 1 })).toBeInTheDocument();
  });
});

// ------------------------------------------------------------------------------------------
// Seit 0.8.0: Zertifikat und WLAN des Pi (docs/plan-0.8.md, Teile 1 und 4)
// ------------------------------------------------------------------------------------------

describe("Zertifikat und WLAN des Pi (seit 0.8.0)", () => {
  const DAY_MS = 86_400_000;
  const OWN_SSID_NETWORK: ServiceNetwork = { mode: "own", address: "192.168.1.20", own_ssid: "Stowly-Keller", power: "normal", switching: false, persistent: true, error: null };

  /** Eine Antwort des Pi auf „Verbindung prüfen“ mit diesen Angaben seit 0.8.0. */
  function piProbe(extra: Partial<ServiceHealth>): PrinterProbe {
    return {
      reachable: true,
      url: "https://10.71.83.1:8443",
      health: {
        app: "stowly-print",
        version: "0.8.0",
        protocol: 1,
        boot_id: "boot",
        uptime_s: 1,
        proof: null,
        host: null,
        template_schemas: [1, 2, 3],
        printers: [
          {
            name: "ql570",
            driver: "brother_ql",
            model: "QL-570",
            capabilities: { dpi: 300, media: { width_mm: 62, length_mm: null, printable_px: 696 }, cutter: true, colors: ["black"], status_query: true, confirms_print: true },
            status: { reachable: true, ready: true, media_detected: true, errors: [] },
            loaded: null,
          },
        ],
        ...extra,
      },
      problem: null,
      error: null,
    };
  }

  /** Die Attrappe, deren Pi beim Prüfen so antwortet; `network`: was er auf „WLAN des Pi“ antwortet. */
  function withPiAnswer(probe: PrinterProbe | (() => PrinterProbe), network?: () => Promise<PiNetworkResult>, options: MockOptions = {}): Core {
    const base = mock(options);
    return {
      ...base,
      printers: {
        ...base.printers,
        probe: async () => (typeof probe === "function" ? probe() : probe),
        ...(network ? { network } : {}),
      },
    };
  }

  async function probeCellar(): Promise<HTMLElement> {
    const cellar = card("Keller (Pi)");
    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    await within(cellar).findByLabelText("Pi beim Prüfen");
    return cellar;
  }

  /** Im offenen Dialog „Raspberry Pi koppeln“: Code erzeugen, der Pi koppelt, „Fertig“. Das Nachfragen braucht die Uhr der Tests (`setInterval`). */
  async function pairInDialog(core: MockCore): Promise<void> {
    const dialog = screen.getByRole("dialog", { name: "Raspberry Pi koppeln" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Code erzeugen" }));
    await within(dialog).findByRole("group", { name: "Befehl für den Pi" });
    core.control.completePairing();
    await act(() => vi.advanceTimersByTimeAsync(PAIRING_POLL_MS));
    await within(dialog).findByText(/^Gekoppelt/);
    await userEvent.click(within(dialog).getByRole("button", { name: "Fertig" }));
  }

  const EXPIRING = /^Das Zertifikat des Pi „Keller \(Pi\)“ läuft in 20 Tagen ab/;
  /** Die https-Adresse des Pi scheitert sofort: Dieses Gerät vertraut seinem Zertifikat nicht. */
  const UNTRUSTED: PrinterProbe = { reachable: false, url: null, health: null, problem: "certificate", error: "Rückfall" };
  /** Der Zusatz zur Warnung, solange offen ist, ob ein eigenes Zertifikat das letzte Koppeln überstanden hat. */
  const BEFORE_PAIRING = "So hat der Pi es vor dem letzten Koppeln gemeldet; wurde es dabei mit „cert --stowly“ ersetzt, gilt das neue von Stowly.";
  /** Der Rat, solange das offen ist: beide CAs. */
  const BOTH_CAS = "Dieses Gerät muss der CA von Stowly oder, blieb beim Koppeln das eigene Zertifikat, der CA, die es ausgestellt hat (Heim-CA), vertrauen";

  /** Die ganze Warnung vor dem Ablauf, gefunden über ihre Überschrift. */
  function expiryWarning(): HTMLElement {
    return screen.getByText(EXPIRING).closest("div")?.parentElement as HTMLElement;
  }

  /** „Verbindung prüfen“ an der Karte scheitert mit einem Grund: der Hinweis dazu. */
  async function failingProbe(): Promise<HTMLElement> {
    const cellar = card("Keller (Pi)");
    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    const title = await within(cellar).findByText(/^Keller \(Pi\): Dieses Gerät vertraut dem Zertifikat des Pi nicht/);
    return title.closest("[role=status]") as HTMLElement;
  }

  /**
   * Ein anderes Gerät oder ein anderer Tab koppelt den Pi im Keller neu, am selben Server. Gibt den neuen
   * Ablauf der Kopplung zurück; er muss sich vom alten unterscheiden, sonst sagte der Test nichts.
   */
  async function pairElsewhere(core: MockCore): Promise<string> {
    const pairedNotAfter = async () => (await core.setup.load()).paired_printers.find((entry) => entry.printer_id === PRINTER_IDS.cellar)?.not_after;
    const before = await pairedNotAfter();
    const again = await core.printers.pair({ origin: "http://192.168.1.10:8010", printer_id: PRINTER_IDS.cellar });
    core.control.completePairing(again.id);
    const after = await pairedNotAfter();
    expect(after).toEqual(expect.any(String));
    expect(after).not.toBe(before);
    return after ?? "";
  }

  /** Dieses Gerät kommt in derselben Sitzung auf die Seite zurück: neu einhängen, bis sie die Kopplungen geladen hat. */
  async function comeBack(core: Core): Promise<void> {
    cleanup();
    const load = vi.spyOn(core.setup, "load");
    const loaded = load.mock.calls.length;
    renderWith(core);
    await ready();
    await waitFor(() => expect(load.mock.calls.length).toBeGreaterThan(loaded));
    await act(async () => load.mock.results.at(-1)?.value as ReturnType<Core["setup"]["load"]>);
  }

  it("zeigt nach dem Prüfen das Zertifikat von Stowly und das eigene WLAN des Pi, mit „WLAN des Pi …“", async () => {
    renderApp({ scenarios: ["at-pi"] }, ROUTES.printers);
    await ready();
    const cellar = await probeCellar();
    const facts = within(cellar).getByLabelText("Pi beim Prüfen");
    expect(facts).toHaveTextContent(/HTTPSZertifikat von Stowly bis \d{2}\.\d{2}\.\d{4}/);
    expect(facts).toHaveTextContent("WLANeigenes WLAN „Stowly-Keller“");
    expect(facts).toHaveTextContent("Reichweitenormal");
    expect(within(cellar).getByRole("button", { name: "WLAN des Pi: Keller (Pi)" })).toHaveTextContent("WLAN des Pi …");
  });

  it("nennt ein eigenes Zertifikat mit Aussteller und Ablauf, das Heim-WLAN und was nur bis zum Ausschalten gilt", async () => {
    const own: ServiceCertificate = { origin: "own", issuer: "Heim-CA", not_after: "2028-06-30T12:00:00Z" };
    const network: ServiceNetwork = { ...OWN_SSID_NETWORK, mode: "home", persistent: false, error: "Das eigene WLAN lief nach einer Minute nicht." };
    renderWith(withPiAnswer(piProbe({ certificate: own, network })));
    await ready();
    const facts = within(await probeCellar()).getByLabelText("Pi beim Prüfen");
    expect(facts).toHaveTextContent("HTTPSeigenes Zertifikat (Aussteller Heim-CA) bis 30.06.2028");
    expect(facts).toHaveTextContent("WLANHeim-WLAN, gilt bis zum Ausschalten");
    expect(facts).toHaveTextContent("Letzter WechselDas eigene WLAN lief nach einer Minute nicht.");
    expect(facts).not.toHaveTextContent("Reichweite");
  });

  it("sagt bei einem Druckdienst vor 0.8.0, dass erst der neue umschaltet; ab 0.8.0 ohne WLAN nichts davon", async () => {
    renderApp({ scenarios: ["at-pi", "pi-old"] }, ROUTES.printers);
    await ready();
    const cellar = card("Keller (Pi)");
    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    expect(await within(cellar).findByText("WLAN des Pi: Umschalten kann erst der neue Druckdienst; einmal neu koppeln.")).toBeInTheDocument();
    expect(within(cellar).queryByLabelText("Pi beim Prüfen")).not.toBeInTheDocument();
    expect(within(cellar).queryByRole("button", { name: "WLAN des Pi: Keller (Pi)" })).not.toBeInTheDocument();
    cleanup();

    // 0.8.0, aber ohne Helfer (`network: null`): kein Satz, kein Knopf; das Zertifikat steht da.
    renderWith(withPiAnswer(piProbe({ certificate: { origin: "stowly", issuer: "Stowly CA", not_after: "2029-03-13T12:00:00Z" }, network: null })));
    await ready();
    const fresh = await probeCellar();
    expect(fresh).not.toHaveTextContent("Umschalten kann erst der neue Druckdienst");
    expect(within(fresh).queryByRole("button", { name: "WLAN des Pi: Keller (Pi)" })).not.toBeInTheDocument();
    // Ein laufendes eigenes WLAN ohne Namen ist eines aus 0.7: Das kann der Druckdienst nicht schalten.
    cleanup();
    renderWith(withPiAnswer(piProbe({ network: { ...OWN_SSID_NETWORK, own_ssid: null } })));
    await ready();
    const old = await probeCellar();
    expect(within(old).getByLabelText("Pi beim Prüfen")).toHaveTextContent("WLANeigenes WLAN");
    expect(within(old).queryByRole("button", { name: "WLAN des Pi: Keller (Pi)" })).not.toBeInTheDocument();
  });

  it("führt im Heim-WLAN auch ohne eigenes WLAN zu „WLAN des Pi …“: Dort lässt es sich einrichten (seit 0.9.0)", async () => {
    renderWith(withPiAnswer(piProbe({ network: { ...OWN_SSID_NETWORK, mode: "home", own_ssid: null, can_set_up: true } })));
    await ready();
    // Ohne Antwort des Pi gibt es nichts einzustellen.
    expect(screen.queryByRole("button", { name: "WLAN des Pi: Keller (Pi)" })).not.toBeInTheDocument();
    const cellar = await probeCellar();
    expect(within(cellar).getByLabelText("Pi beim Prüfen")).toHaveTextContent("WLANHeim-WLAN");
    await userEvent.click(within(cellar).getByRole("button", { name: "WLAN des Pi: Keller (Pi)" }));
    expect(within(screen.getByRole("dialog", { name: "WLAN des Pi" })).getByRole("button", { name: "Einrichten" })).toBeInTheDocument();
  });

  it("schaltet über den Dialog ins Heim-WLAN und sagt, was jetzt zu tun ist, statt eines Fehlers", async () => {
    const core = mock({ scenarios: ["at-pi"] });
    const network = vi.spyOn(core.printers, "network");
    renderWith(core);
    await ready();
    const cellar = await probeCellar();
    await userEvent.click(within(cellar).getByRole("button", { name: "WLAN des Pi: Keller (Pi)" }));
    const dialog = screen.getByRole("dialog", { name: "WLAN des Pi" });
    expect(dialog).toHaveTextContent("Jetzt: eigenes WLAN „Stowly-Keller“.");
    expect(dialog).toHaveTextContent("Der Pi ist schon im eigenen WLAN „Stowly-Keller“; die Reichweite gilt dort sofort.");
    expect(dialog).toHaveTextContent("Mehr als „normal“ geht nicht");
    // Nichts geändert: nichts zu schicken.
    expect(within(dialog).getByRole("button", { name: "Übernehmen" })).toBeDisabled();

    await userEvent.click(within(dialog).getByRole("radio", { name: "Heim-WLAN" }));
    expect(dialog).toHaveTextContent("Danach ist der Pi wieder im Heim-WLAN und dort wie gewohnt erreichbar.");
    // Die Reichweite gilt nur im eigenen WLAN: Im Heim-WLAN gibt es keine Wahl.
    expect(within(dialog).queryByRole("radiogroup", { name: "Reichweite" })).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Umschalten" }));
    expect(await within(dialog).findByRole("status")).toHaveTextContent(
      "Der Pi wechselt jetzt ins Heim-WLAN. Gleich erreicht ihn dieses Gerät hier nicht mehr; das ist so gewollt. Dieses Gerät zurück ins Heim-WLAN bringen, dann „Verbindung prüfen“.",
    );
    expect(network).toHaveBeenCalledWith(PRINTER_IDS.cellar, { mode: "home" });
    // Die Karte zeigt den Stand danach.
    expect(within(cellar).getByLabelText("Pi beim Prüfen")).toHaveTextContent("Wechselläuft gerade");
    await userEvent.click(within(dialog).getByRole("button", { name: "Fertig" }));
    expect(screen.queryByRole("dialog", { name: "WLAN des Pi" })).not.toBeInTheDocument();
  });

  it("nennt beim Weg ins eigene WLAN, was danach gilt, und übernimmt die Reichweite", async () => {
    const core = mock({ scenarios: ["at-pi"] });
    core.control.setPiNetwork({ ...OWN_SSID_NETWORK, mode: "home" });
    const network = vi.spyOn(core.printers, "network");
    renderWith(core);
    await ready();
    const cellar = await probeCellar();
    await userEvent.click(within(cellar).getByRole("button", { name: "WLAN des Pi: Keller (Pi)" }));
    const dialog = screen.getByRole("dialog", { name: "WLAN des Pi" });
    expect(dialog).toHaveTextContent("Jetzt: Heim-WLAN.");
    await userEvent.click(within(dialog).getByRole("radio", { name: "Eigenes WLAN" }));
    expect(dialog).toHaveTextContent(
      "Danach erreichst du den Pi nur im WLAN „Stowly-Keller“, und jedes Handy braucht dafür dessen Passwort. Ist es nicht mehr zur Hand, vorher unten ein neues festlegen.",
    );
    await userEvent.click(within(dialog).getByRole("radio", { name: "gering" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Umschalten" }));
    expect(network).toHaveBeenCalledWith(PRINTER_IDS.cellar, { mode: "own", power: "low" });
    expect(await within(dialog).findByRole("status")).toHaveTextContent(/^Der Pi wechselt jetzt ins WLAN „Stowly-Keller“\. Gleich erreicht ihn dieses Gerät hier nicht mehr; das ist so gewollt\./);
  });

  it("gibt jeder Antwort des Pi im Dialog einen klaren Satz", async () => {
    const cases: [string, () => Promise<PiNetworkResult>, string][] = [
      ["200", async () => ({ outcome: "unchanged", network: OWN_SSID_NETWORK }), "Es war nichts zu tun: Der Pi ist schon so eingestellt."],
      ["202 Reichweite", async () => ({ outcome: "accepted", network: { ...OWN_SSID_NETWORK, power: "medium" } }), "Der Pi stellt die Reichweite auf „mittel“."],
      [
        "400",
        async () => {
          throw new CoreError("invalid", "Unbekannte Reichweite.");
        },
        "Der Pi hat den Auftrag abgelehnt: Unbekannte Reichweite.",
      ],
      [
        "401",
        async () => {
          throw new CoreError("offline", "Unter der Adresse antwortet kein Stowly-Druckdienst, der dieses Token kennt.", { problem: "not_verified" });
        },
        "Der Pi hat das Token dieses Druckers nicht angenommen. Das Token unter „Bearbeiten“ prüfen oder den Pi neu koppeln.",
      ],
      [
        "404",
        async () => {
          throw new CoreError("not_supported", "Der Druckdienst auf dem Pi kann das WLAN nicht umschalten.");
        },
        "Umschalten kann erst der neue Druckdienst; einmal neu koppeln.",
      ],
      [
        "409 not_set_up",
        async () => {
          throw new CoreError("conflict", "Das eigene WLAN ist nicht eingerichtet.", { reason: "not_set_up" });
        },
        "Das eigene WLAN ist auf dem Pi nicht eingerichtet. Eingerichtet wird es einmal mit access-point.sh; wie, steht in pi/README.md.",
      ],
      [
        "409 switching",
        async () => {
          throw new CoreError("conflict", "Der Pi wechselt gerade das WLAN.", { reason: "switching" });
        },
        "Der Pi wechselt gerade schon das WLAN. Kurz warten, dann „Verbindung prüfen“.",
      ],
      [
        "409 unavailable",
        async () => {
          throw new CoreError("conflict", "NetworkManager antwortet nicht.", { reason: "unavailable" });
        },
        "Der Pi kann gerade nicht umschalten: NetworkManager antwortet nicht.",
      ],
      [
        "nicht erreichbar",
        async () => {
          throw new CoreError("offline", "Der Druckdienst antwortet auf keiner seiner Adressen.", { problem: "unreachable" });
        },
        "Der Druckdienst antwortet auf keiner Adresse. Umschalten geht erst, wenn „Verbindung prüfen“ den Pi wieder erreicht.",
      ],
      [
        "Antwort verloren",
        async () => {
          throw new CoreError("offline", "Die Antwort des Pi kam nicht an.", { problem: "unreachable", lost: true });
        },
        "Die Antwort des Pi kam nicht an. Ob er den Auftrag bekommen hat, ist offen: Antwortet er gleich bei „Verbindung prüfen“ nicht mehr, wechselt er gerade das WLAN.",
      ],
      [
        "gelöscht",
        async () => {
          throw new CoreError("not_found", "Den Drucker gibt es nicht.");
        },
        "Diesen Drucker gibt es nicht mehr.",
      ],
    ];
    for (const [name, answer, text] of cases) {
      renderWith(withPiAnswer(piProbe({ network: OWN_SSID_NETWORK }), answer));
      await ready();
      const cellar = await probeCellar();
      await userEvent.click(within(cellar).getByRole("button", { name: "WLAN des Pi: Keller (Pi)" }));
      const dialog = screen.getByRole("dialog", { name: "WLAN des Pi" });
      await userEvent.click(within(dialog).getByRole("radio", { name: "mittel" }));
      await userEvent.click(within(dialog).getByRole("button", { name: "Übernehmen" }));
      const tone = name.startsWith("20") ? "status" : "alert";
      expect(await within(dialog).findByRole(tone), name).toHaveTextContent(text);
      cleanup();
    }
  });

  it("warnt vor dem Ablauf nach dem Datum, das der Pi meldet: bei einem eigenen Zertifikat ohne „Neu koppeln“", async () => {
    const soon = new Date(Date.now() + 20.5 * DAY_MS).toISOString();
    renderWith(withPiAnswer(piProbe({ certificate: { origin: "own", issuer: "Heim-CA", not_after: soon }, network: OWN_SSID_NETWORK })));
    await ready();
    expect(screen.queryByText(/^Das Zertifikat des Pi/)).not.toBeInTheDocument();
    await probeCellar();
    const title = await screen.findByText(/^Das Zertifikat des Pi „Keller \(Pi\)“ läuft in 20 Tagen ab/);
    const warning = title.closest("div")?.parentElement as HTMLElement;
    expect(warning).toHaveTextContent("Es ist ein eigenes Zertifikat: Neu koppeln ersetzt es nicht. Ein neues spielt auf dem Pi der Befehl „cert --own“ ein");
    expect(within(warning).queryByRole("button", { name: "Neu koppeln" })).not.toBeInTheDocument();
  });

  it("nimmt das gemeldete Datum auch vor dem aus der Kopplung, und ohne HTTPS warnt nichts", async () => {
    const later = new Date(Date.now() + 400 * DAY_MS).toISOString();
    let certificate: ServiceCertificate | null = { origin: "stowly", issuer: "Stowly CA", not_after: later };
    // Erst gilt die Kopplung mit nahem Ablauf …
    renderWith(withPiAnswer(() => piProbe({ certificate }), undefined, { scenarios: ["pi-cert-expiring"] }));
    await ready();
    expect(await screen.findByText(/^Das Zertifikat des Pi „Keller \(Pi\)“ läuft in 20 Tagen ab/)).toBeInTheDocument();
    // … dann meldet der Pi ein Zertifikat, das noch lange gilt: keine Warnung mehr.
    await probeCellar();
    await waitFor(() => expect(screen.queryByText(/^Das Zertifikat des Pi/)).not.toBeInTheDocument());
    // HTTPS ist am Pi aus: nichts läuft ab.
    certificate = null;
    await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    await waitFor(() => expect(within(card("Keller (Pi)")).getByLabelText("Pi beim Prüfen")).toHaveTextContent("HTTPSaus"));
    expect(screen.queryByText(/^Das Zertifikat des Pi/)).not.toBeInTheDocument();
  });

  it("warnt nach „Neu koppeln“ aus der Warnung nicht mehr mit dem Datum, das der Pi vorher beim Prüfen gemeldet hat", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const core = mock({ scenarios: ["at-pi", "pi-cert-expiring"] });
    renderWith(core);
    await ready();
    // Beim Prüfen meldet der Pi das Zertifikat von Stowly, das in gut 20 Tagen abläuft.
    await probeCellar();
    expect(reportedCertificate(PRINTER_IDS.cellar)).toMatchObject({ origin: "stowly" });
    const warning = (await screen.findByText(EXPIRING)).closest("div")?.parentElement as HTMLElement;
    await userEvent.click(within(warning).getByRole("button", { name: "Neu koppeln" }));
    expect(within(screen.getByRole("dialog", { name: "Raspberry Pi koppeln" })).getByLabelText("Drucker")).toHaveDisplayValue("Vorhandenen Drucker übernehmen: Keller (Pi)");
    await pairInDialog(core);
    // Das Koppeln hat ein neues Zertifikat ausgestellt: Es gilt das Datum der Kopplung, ohne noch einmal zu prüfen.
    await waitFor(() => expect(screen.queryByText(/^Das Zertifikat des Pi/)).not.toBeInTheDocument());
    expect(reportedCertificate(PRINTER_IDS.cellar)).toBeUndefined();
  });

  it("warnt nach dem Koppeln weiter vor einem eigenen Zertifikat, das der Pi gemeldet hat: Das Koppeln lässt es stehen", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const soon = new Date(Date.now() + 20.5 * DAY_MS).toISOString();
    const base = mock({ scenarios: ["at-pi"] });
    const core: Core = { ...base, printers: { ...base.printers, probe: async () => piProbe({ certificate: { origin: "own", issuer: "Heim-CA", not_after: soon } }) } };
    const load = vi.spyOn(core.setup, "load");
    renderWith(core);
    await ready();
    await probeCellar();
    expect(await screen.findByText(EXPIRING)).toBeInTheDocument();
    // Neu koppeln über „Raspberry Pi koppeln“, mit dem vorhandenen Drucker.
    await userEvent.click(screen.getByRole("button", { name: "Raspberry Pi koppeln" }));
    await userEvent.selectOptions(within(screen.getByRole("dialog", { name: "Raspberry Pi koppeln" })).getByLabelText("Drucker"), "Vorhandenen Drucker übernehmen: Keller (Pi)");
    const loaded = load.mock.calls.length;
    await pairInDialog(base);
    // Die Seite kennt jetzt die neue Kopplung, deren Zertifikat gut zwei Jahre gilt …
    await waitFor(() => expect(load.mock.calls.length).toBeGreaterThan(loaded));
    const status = await act(async () => load.mock.results.at(-1)?.value as ReturnType<Core["setup"]["load"]>);
    const pairedCellar = status.paired_printers.find((entry) => entry.printer_id === PRINTER_IDS.cellar);
    expect(Date.parse(pairedCellar?.not_after ?? "") - Date.now()).toBeGreaterThan(400 * DAY_MS);
    // … der Pi nutzt aber weiter sein eigenes, und das läuft bald ab.
    const warning = screen.getByText(EXPIRING).closest("div")?.parentElement as HTMLElement;
    expect(warning).toHaveTextContent("Es ist ein eigenes Zertifikat: Neu koppeln ersetzt es nicht.");
    expect(reportedCertificate(PRINTER_IDS.cellar)).toMatchObject({ origin: "own", issuer: "Heim-CA" });
  });

  it("vergleicht das Gemeldete mit der Kopplung beim Prüfen: Nennt der Server eine andere, gilt es nicht mehr, außer ein eigenes", () => {
    const before = "2027-01-04T12:00:00Z";
    const after = "2029-03-18T12:00:00Z";
    const stowly: ServiceCertificate = { origin: "stowly", issuer: "Stowly CA", not_after: before };
    const own: ServiceCertificate = { origin: "own", issuer: "Heim-CA", not_after: before };
    const health = (certificate: ServiceCertificate | null) => piProbe({ certificate }).health;
    rememberCertificate(PRINTER_IDS.cellar, health(stowly), before);
    expect(reportedCertificate(PRINTER_IDS.cellar, before)).toEqual(stowly);
    expect(reportedCertificate(PRINTER_IDS.cellar, after)).toBeUndefined();
    // Kennt die Seite gerade keine Kopplung (noch nicht geladen, Server fort), bleibt es beim Gemeldeten.
    expect(reportedCertificate(PRINTER_IDS.cellar)).toEqual(stowly);
    expect(reportedCertificate(PRINTER_IDS.cellar, null)).toEqual(stowly);
    // HTTPS war aus: Nach dem Koppeln gilt dessen Zertifikat.
    rememberCertificate(PRINTER_IDS.cellar, health(null), before);
    expect(reportedCertificate(PRINTER_IDS.cellar, after)).toBeUndefined();
    // Ein eigenes lässt das Koppeln stehen.
    rememberCertificate(PRINTER_IDS.cellar, health(own), before);
    expect(reportedCertificate(PRINTER_IDS.cellar, after)).toEqual(own);
    // Kannte die Seite beim Prüfen keine Kopplung, gibt es nichts zu vergleichen.
    rememberCertificate(PRINTER_IDS.cellar, health(stowly), null);
    expect(reportedCertificate(PRINTER_IDS.cellar, after)).toEqual(stowly);
  });

  it("merkt ein eigenes Zertifikat nach dem Koppeln als unbestätigt, bis der Pi wieder antwortet", () => {
    const before = "2027-01-04T12:00:00Z";
    const after = "2029-03-18T12:00:00Z";
    const stowly: ServiceCertificate = { origin: "stowly", issuer: "Stowly CA", not_after: before };
    const own: ServiceCertificate = { origin: "own", issuer: "Heim-CA", not_after: before };
    const health = (certificate: ServiceCertificate | null) => piProbe({ certificate }).health;
    // Hier gekoppelt: Stowly und „HTTPS aus“ sind vergessen.
    rememberCertificate(PRINTER_IDS.cellar, health(stowly), before);
    certificatePaired(PRINTER_IDS.cellar, "kopplung-1");
    expect(reportedCertificate(PRINTER_IDS.cellar)).toBeUndefined();
    rememberCertificate(PRINTER_IDS.cellar, health(null), before);
    certificatePaired(PRINTER_IDS.cellar, "kopplung-2");
    expect(reportedCertificate(PRINTER_IDS.cellar)).toBeUndefined();
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(false);
    // Ein eigenes bleibt, aber unbestätigt: „ersetzen“ (`cert --stowly`) kann es dabei abgelöst haben.
    rememberCertificate(PRINTER_IDS.cellar, health(own), before);
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(false);
    certificatePaired(PRINTER_IDS.cellar, "kopplung-3");
    expect(reportedCertificate(PRINTER_IDS.cellar)).toEqual(own);
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(true);
    // Scheitert das Prüfen, bleibt es dabei; antwortet der Pi, gilt seine Meldung ohne Marke.
    rememberCertificate(PRINTER_IDS.cellar, null, after);
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(true);
    rememberCertificate(PRINTER_IDS.cellar, health(own), after);
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(false);
    // Anderswo gekoppelt: Wer die neue Kopplung kennt, setzt die Marke; danach gilt sie auch ohne sie.
    rememberCertificate(PRINTER_IDS.cellar, health(own), before);
    expect(reportedCertificate(PRINTER_IDS.cellar, before)).toEqual(own);
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(false);
    expect(reportedCertificate(PRINTER_IDS.cellar, after)).toEqual(own);
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(true);
    expect(reportedCertificate(PRINTER_IDS.cellar)).toEqual(own);
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(true);
    // Ein Zertifikat von Stowly bekommt keine Marke: Nach dem Koppeln gilt es nicht mehr.
    rememberCertificate(PRINTER_IDS.cellar, health(stowly), before);
    expect(reportedCertificate(PRINTER_IDS.cellar, after)).toBeUndefined();
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(false);
  });

  it("ändert das Gemeldete je Kopplung nur einmal: Meldet sie sich noch einmal, gilt, was der Pi seither gemeldet hat", () => {
    const before = "2027-01-04T12:00:00Z";
    const after = "2029-03-18T12:00:00Z";
    const own: ServiceCertificate = { origin: "own", issuer: "Heim-CA", not_after: before };
    const stowly: ServiceCertificate = { origin: "stowly", issuer: "Stowly CA", not_after: after };
    const health = (certificate: ServiceCertificate | null) => piProbe({ certificate }).health;
    rememberCertificate(PRINTER_IDS.cellar, health(own), before);
    certificatePaired(PRINTER_IDS.cellar, "kopplung-1");
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(true);
    // Unter der neuen Kopplung bestätigt der Pi sein eigenes Zertifikat. Dann meldet sich dieselbe Kopplung
    // noch einmal, wie nach „Weiter“ und „Zurück“ im Assistenten: Es bleibt bestätigt.
    rememberCertificate(PRINTER_IDS.cellar, health(own), after);
    certificatePaired(PRINTER_IDS.cellar, "kopplung-1");
    expect(reportedCertificate(PRINTER_IDS.cellar)).toEqual(own);
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(false);
    // Ebenso bleibt ein Zertifikat von Stowly, das der Pi unter dieser Kopplung gemeldet hat.
    rememberCertificate(PRINTER_IDS.cellar, health(stowly), after);
    certificatePaired(PRINTER_IDS.cellar, "kopplung-1");
    expect(reportedCertificate(PRINTER_IDS.cellar)).toEqual(stowly);
    // Eine neue Kopplung zählt wieder.
    certificatePaired(PRINTER_IDS.cellar, "kopplung-2");
    expect(reportedCertificate(PRINTER_IDS.cellar)).toBeUndefined();
  });

  it("lässt ein eigenes Zertifikat bestätigt, das der Pi schon unter der neuen Kopplung gemeldet hat, bevor der Dialog sie zeigt", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const soon = new Date(Date.now() + 20.5 * DAY_MS).toISOString();
    const base = mock({ scenarios: ["at-pi"] });
    const core: Core = { ...base, printers: { ...base.printers, probe: async () => piProbe({ certificate: { origin: "own", issuer: "Heim-CA", not_after: soon } }) } };
    renderWith(core);
    await ready();
    const open = async () => userEvent.click(screen.getByRole("button", { name: "Raspberry Pi koppeln" }));
    const dialog = () => within(screen.getByRole("dialog", { name: "Raspberry Pi koppeln" }));
    await open();
    await userEvent.selectOptions(dialog().getByLabelText("Drucker"), "Vorhandenen Drucker übernehmen: Keller (Pi)");
    await userEvent.click(dialog().getByRole("button", { name: "Code erzeugen" }));
    await dialog().findByRole("group", { name: "Befehl für den Pi" });
    // Die Seite geht unter dem Dialog zu, und der Pi wird währenddessen fertig.
    cleanup();
    base.control.completePairing();
    await comeBack(core);
    await probeCellar();
    expect(expiryWarning()).toHaveTextContent("Es ist ein eigenes Zertifikat: Neu koppeln ersetzt es nicht.");
    await open();
    await dialog().findByText(/^Gekoppelt/);
    await userEvent.click(dialog().getByRole("button", { name: "Fertig" }));
    expect(expiryWarning()).not.toHaveTextContent(BEFORE_PAIRING);
    expect(ownBeforePairing(PRINTER_IDS.cellar)).toBe(false);
  });

  it("warnt nach dem Koppeln auf einem anderen Gerät nicht mehr mit dem Datum, das der Pi hier vorher beim Prüfen gemeldet hat", async () => {
    const core = mock({ scenarios: ["at-pi", "pi-cert-expiring"] });
    renderWith(core);
    await ready();
    // Die Seite kennt die Kopplung, deren Zertifikat in gut 20 Tagen abläuft; beim Prüfen meldet der Pi dasselbe.
    expect(await screen.findByText(EXPIRING)).toBeInTheDocument();
    await probeCellar();
    expect(reportedCertificate(PRINTER_IDS.cellar)).toMatchObject({ origin: "stowly" });
    // Ein anderes Gerät oder ein anderer Tab koppelt den Pi neu; dieses Gerät kommt später auf die Seite zurück.
    const renewed = await pairElsewhere(core);
    expect(Date.parse(renewed) - Date.now()).toBeGreaterThan(400 * DAY_MS);
    await comeBack(core);
    // Es gilt die neue Kopplung, bis zum nächsten Prüfen.
    await waitFor(() => expect(screen.queryByText(/^Das Zertifikat des Pi/)).not.toBeInTheDocument());
  });

  it("warnt nach dem Koppeln auf einem anderen Gerät weiter vor einem eigenen Zertifikat, das der Pi hier gemeldet hat", async () => {
    const soon = new Date(Date.now() + 20.5 * DAY_MS).toISOString();
    const base = mock({ scenarios: ["at-pi", "pi-cert-expiring"] });
    const core: Core = { ...base, printers: { ...base.printers, probe: async () => piProbe({ certificate: { origin: "own", issuer: "Heim-CA", not_after: soon } }) } };
    renderWith(core);
    await ready();
    expect(await screen.findByText(EXPIRING)).toBeInTheDocument();
    await probeCellar();
    await pairElsewhere(base);
    await comeBack(core);
    // Das Koppeln lässt ein eigenes Zertifikat stehen: Die Warnung bleibt, ohne „Neu koppeln“.
    const warning = (await screen.findByText(EXPIRING)).closest("div")?.parentElement as HTMLElement;
    expect(warning).toHaveTextContent("Es ist ein eigenes Zertifikat: Neu koppeln ersetzt es nicht.");
    expect(within(warning).queryByRole("button", { name: "Neu koppeln" })).not.toBeInTheDocument();
  });

  it("nimmt nach dem Koppeln anderswo wieder, was der Pi beim nächsten Prüfen meldet", async () => {
    const soon = new Date(Date.now() + 20.5 * DAY_MS).toISOString();
    const base = mock({ scenarios: ["at-pi", "pi-cert-expiring"] });
    // Der Pi meldet ein Zertifikat von Stowly, das bald abläuft, auch nach dem Koppeln (er hat das neue nicht übernommen).
    const core: Core = { ...base, printers: { ...base.printers, probe: async () => piProbe({ certificate: { origin: "stowly", issuer: "Stowly CA", not_after: soon } }) } };
    renderWith(core);
    await ready();
    expect(await screen.findByText(EXPIRING)).toBeInTheDocument();
    await probeCellar();
    await pairElsewhere(base);
    await comeBack(core);
    await waitFor(() => expect(screen.queryByText(/^Das Zertifikat des Pi/)).not.toBeInTheDocument());
    // Gemeldet unter der neuen Kopplung: Das gilt wieder.
    await probeCellar();
    expect(await screen.findByText(EXPIRING)).toBeInTheDocument();
  });

  it("merkt sich beim Prüfen im Dialog die eben fertige Kopplung: Koppelt danach ein anderes Gerät, gilt dessen Kopplung", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const soon = new Date(Date.now() + 20.5 * DAY_MS).toISOString();
    const base = mock({ scenarios: ["at-pi"] });
    // Der Pi meldet nach dem Koppeln ein Zertifikat von Stowly, das bald abläuft (er hat das neue nicht übernommen).
    const core: Core = { ...base, printers: { ...base.printers, probe: async () => piProbe({ certificate: { origin: "stowly", issuer: "Stowly CA", not_after: soon } }) } };
    renderWith(core);
    await ready();
    await userEvent.click(screen.getByRole("button", { name: "Raspberry Pi koppeln" }));
    const dialog = screen.getByRole("dialog", { name: "Raspberry Pi koppeln" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Drucker"), "Vorhandenen Drucker übernehmen: Keller (Pi)");
    await userEvent.click(within(dialog).getByRole("button", { name: "Code erzeugen" }));
    await within(dialog).findByRole("group", { name: "Befehl für den Pi" });
    base.control.completePairing();
    await act(() => vi.advanceTimersByTimeAsync(PAIRING_POLL_MS));
    await within(dialog).findByText(/^Gekoppelt/);
    // Gekoppelt: Die App fragt nicht mehr nach, ab hier gilt die echte Uhr.
    vi.useRealTimers();
    await userEvent.click(within(dialog).getByRole("button", { name: "Verbindung prüfen" }));
    await waitFor(() => expect(reportedCertificate(PRINTER_IDS.cellar)).toMatchObject({ origin: "stowly", not_after: soon }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Fertig" }));
    // Unter dieser Kopplung gilt, was der Pi gemeldet hat …
    expect(await screen.findByText(EXPIRING)).toBeInTheDocument();
    // … bis ein anderes Gerät ihn wieder koppelt.
    await pairElsewhere(base);
    await comeBack(core);
    await waitFor(() => expect(screen.queryByText(/^Das Zertifikat des Pi/)).not.toBeInTheDocument());
  });

  it.each<{ name: string; options: MockOptions; before?: (core: MockCore) => void; verdict: RegExp; after: (core: MockCore) => void; gone: boolean }>([
    { name: "nicht erreichbar, danach schon", options: {}, verdict: /antwortet auf keiner Adresse/, after: (core) => core.control.setPiReachable(true), gone: true },
    {
      name: "Zertifikat, danach vertraut ihm das Gerät",
      options: {},
      before: (core) => core.control.setPiProblem("certificate"),
      verdict: /vertraut dem Zertifikat des Pi nicht/,
      after: (core) => {
        core.control.setPiProblem(null);
        core.control.setPiReachable(true);
      },
      gone: true,
    },
    { name: "zu alt, danach ohne Koppeln aktualisiert", options: { scenarios: ["pi-outdated", "at-pi"] }, verdict: /^Druckdienst \S+ kann/, after: (core) => core.control.setPiVersion("0.9.0"), gone: true },
    { name: "bereit, danach kennt der Dienst den Drucker nicht", options: { scenarios: ["at-pi"] }, verdict: /^Drucker bereit\.$/, after: (core) => core.control.setPiProblem("unknown_printer"), gone: true },
    { name: "bereit, danach immer noch", options: { scenarios: ["at-pi"] }, verdict: /^Drucker bereit\.$/, after: () => undefined, gone: false },
    { name: "bereit, danach nicht mehr erreichbar", options: { scenarios: ["at-pi"] }, verdict: /^Drucker bereit\.$/, after: (core) => core.control.setPiReachable(false), gone: false },
  ])("lässt ein Urteil von „Verbindung prüfen“ weg, sobald es überholt ist: $name", async ({ options, before, verdict, after, gone }) => {
    const core = mock(options);
    before?.(core);
    renderWith(core);
    await ready();
    const cellar = card("Keller (Pi)");
    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    expect((await within(cellar).findAllByText(verdict)).length).toBeGreaterThan(0);
    act(() => after(core));
    await act(() => core.printers.refresh());
    if (gone) {
      expect(within(cellar).queryByText(verdict)).not.toBeInTheDocument();
      expect(ownLine("Keller (Pi)")).toHaveTextContent(/^Dieses Gerät: erreichbar/);
    } else {
      expect(within(cellar).getByText(verdict)).toBeInTheDocument();
    }
  });

  it.each<{ name: string; first: "unknown_printer" | null; verdict: RegExp; then?: "unknown_printer" | null; back: boolean }>([
    { name: "Problem, danach bereit", first: "unknown_printer", verdict: /kennt keinen Drucker mit diesem Namen/, then: null, back: false },
    { name: "bereit, danach ein Problem", first: null, verdict: /^Drucker bereit\.$/, then: "unknown_printer", back: false },
    { name: "Problem, dazwischen nichts Neues", first: "unknown_printer", verdict: /kennt keinen Drucker mit diesem Namen/, back: true },
  ])("holt ein überholtes Urteil nicht zurück, wenn der Pi danach nicht mehr antwortet: $name", async ({ first, verdict, then, back }) => {
    const core = mock({ scenarios: ["at-pi"] });
    core.control.setPiProblem(first);
    renderWith(core);
    await ready();
    const cellar = card("Keller (Pi)");
    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    expect((await within(cellar).findAllByText(verdict)).length).toBeGreaterThan(0);
    if (then !== undefined) {
      act(() => core.control.setPiProblem(then));
      await act(() => core.printers.refresh());
      expect(within(cellar).queryByText(verdict)).not.toBeInTheDocument();
    }
    act(() => {
      core.control.setPiProblem(null);
      core.control.setPiReachable(false);
    });
    await act(() => core.printers.refresh());
    expect(within(cellar).queryAllByText(verdict).length > 0).toBe(back);
    // Noch einmal geprüft: Jetzt gilt wieder das neue Urteil.
    act(() => {
      core.control.setPiReachable(true);
      core.control.setPiProblem(first);
    });
    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    expect((await within(cellar).findAllByText(verdict)).length).toBeGreaterThan(0);
  });

  it("bietet beim Grund `certificate` die CA von Stowly und die Probe im Browser an", async () => {
    renderWith(withPiAnswer({ reachable: false, url: null, health: null, problem: "certificate", error: "Rückfall" }));
    await ready();
    const cellar = card("Keller (Pi)");
    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    const notice = await within(cellar).findByRole("status");
    expect(within(notice).getByRole("link", { name: "CA von Stowly laden" })).toHaveAttribute("href", "/api/setup/ca.crt?download=true");
    const check = within(notice).getByRole("link", { name: "https://10.71.83.1:8443/v1/health" });
    expect(check).toHaveAttribute("href", "https://10.71.83.1:8443/v1/health");
    expect(check).toHaveAttribute("target", "_blank");
    expect(notice).toHaveTextContent("Warnt der Browser dort vor dem Zertifikat, vertraut dieses Gerät der CA noch nicht.");
    expect(within(notice).getByRole("button", { name: "Über die Seite des Druckers drucken" })).toBeInTheDocument();
  });

  it("nennt bei einem eigenen Zertifikat dessen CA und bietet die von Stowly nicht an", async () => {
    let answer: PrinterProbe = piProbe({ certificate: { origin: "own", issuer: "Heim-CA", not_after: "2028-06-30T12:00:00Z" } });
    renderWith(withPiAnswer(() => answer));
    await ready();
    await probeCellar();
    // Danach antwortet der Pi nicht mehr: Der Rat kennt sein Zertifikat aus dieser Sitzung.
    answer = { reachable: false, url: null, health: null, problem: "certificate", error: "Rückfall" };
    const cellar = card("Keller (Pi)");
    await userEvent.click(within(cellar).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    const notice = await within(cellar).findByText(/^Keller \(Pi\): Dieses Gerät vertraut dem Zertifikat des Pi nicht/);
    const status = notice.closest("[role=status]") as HTMLElement;
    expect(status).toHaveTextContent("Dieses Gerät muss der CA, die das Zertifikat des Pi ausgestellt hat (Heim-CA), vertrauen");
    expect(within(status).queryByRole("link", { name: "CA von Stowly laden" })).not.toBeInTheDocument();
  });

  it("nennt nach dem Koppeln beide CAs und bietet die von Stowly an, bis der Pi wieder sein eigenes Zertifikat meldet", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const soon = new Date(Date.now() + 20.5 * DAY_MS).toISOString();
    const own = piProbe({ certificate: { origin: "own", issuer: "Heim-CA", not_after: soon } });
    let answer = own;
    const base = mock({ scenarios: ["at-pi"] });
    const core: Core = { ...base, printers: { ...base.printers, probe: async () => answer } };
    const load = vi.spyOn(core.setup, "load");
    renderWith(core);
    await ready();
    // Beim Prüfen meldet der Pi ein eigenes Zertifikat, das bald abläuft.
    await probeCellar();
    expect(await screen.findByText(EXPIRING)).toBeInTheDocument();
    expect(expiryWarning()).not.toHaveTextContent("vor dem letzten Koppeln");
    // Neu koppeln mit dem vorhandenen Drucker. Am Pi hält das Koppeln an; mit „ersetzen“ (`cert --stowly`)
    // und demselben Befehl noch einmal hat er danach ein Zertifikat von Stowly, dem dieses Gerät nicht vertraut.
    await userEvent.click(screen.getByRole("button", { name: "Raspberry Pi koppeln" }));
    const dialog = screen.getByRole("dialog", { name: "Raspberry Pi koppeln" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Drucker"), "Vorhandenen Drucker übernehmen: Keller (Pi)");
    await userEvent.click(within(dialog).getByRole("button", { name: "Code erzeugen" }));
    await within(dialog).findByRole("group", { name: "Befehl für den Pi" });
    const loaded = load.mock.calls.length;
    base.control.completePairing();
    await act(() => vi.advanceTimersByTimeAsync(PAIRING_POLL_MS));
    await within(dialog).findByText(/^Gekoppelt/);
    vi.useRealTimers();
    answer = UNTRUSTED;
    await userEvent.click(within(dialog).getByRole("button", { name: "Verbindung prüfen" }));
    // Welches Zertifikat gilt, sagt die Kopplung nicht: Der Rat nennt beide CAs und bietet die von Stowly an.
    const title = await within(dialog).findByText(/^Keller \(Pi\): Dieses Gerät vertraut dem Zertifikat des Pi nicht/);
    const advice = title.closest("[role=status]") as HTMLElement;
    expect(advice).toHaveTextContent(BOTH_CAS);
    expect(within(advice).getByRole("link", { name: "CA von Stowly laden" })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Fertig" }));
    // Die Seite kennt die neue Kopplung. Die Warnung behält das eigene Datum und sagt, woher es stammt.
    await waitFor(() => expect(load.mock.calls.length).toBeGreaterThan(loaded));
    await act(async () => load.mock.results.at(-1)?.value as ReturnType<Core["setup"]["load"]>);
    expect(expiryWarning()).toHaveTextContent("Es ist ein eigenes Zertifikat: Neu koppeln ersetzt es nicht.");
    expect(expiryWarning()).toHaveTextContent(BEFORE_PAIRING);
    expect(within(expiryWarning()).queryByRole("button", { name: "Neu koppeln" })).not.toBeInTheDocument();
    // An der Karte derselbe Rat.
    const atCard = await failingProbe();
    expect(atCard).toHaveTextContent(BOTH_CAS);
    expect(within(atCard).getByRole("link", { name: "CA von Stowly laden" })).toBeInTheDocument();
    // Der Pi antwortet wieder mit dem eigenen Zertifikat („behalten“): Es ist bestätigt.
    answer = own;
    await probeCellar();
    await waitFor(() => expect(expiryWarning()).not.toHaveTextContent("vor dem letzten Koppeln"));
    expect(expiryWarning()).toHaveTextContent("Es ist ein eigenes Zertifikat: Neu koppeln ersetzt es nicht.");
    answer = UNTRUSTED;
    const confirmed = await failingProbe();
    expect(confirmed).toHaveTextContent("Dieses Gerät muss der CA, die das Zertifikat des Pi ausgestellt hat (Heim-CA), vertrauen");
    expect(within(confirmed).queryByRole("link", { name: "CA von Stowly laden" })).not.toBeInTheDocument();
  });

  it("nimmt die Warnung vor dem Ablauf auf der offenen Seite weg, sobald ein anderes Gerät den Pi neu koppelt", async () => {
    const core = renderApp({ scenarios: ["pi-cert-expiring"] }, ROUTES.printers);
    expect(await screen.findByText(EXPIRING)).toBeInTheDocument();
    await pairElsewhere(core);
    await waitFor(() => expect(screen.queryByText(EXPIRING)).not.toBeInTheDocument());
  });

  it.each([
    { name: "ein anderer ist es schon", existing: "" },
    { name: "der neu gekoppelte war es vorher", existing: PRINTER_IDS.cellar },
  ])("spricht nach dem Koppeln nicht vom Standarddrucker, wenn sich daran nichts geändert hat: $name", async ({ existing }) => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const core = renderApp({}, ROUTES.printers);
    await ready();
    if (existing !== "") {
      await act(() => core.settings.update({ default_printer_id: existing }));
    }
    const before = value(core.data.settings).default_printer_id;
    expect(before).not.toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Raspberry Pi koppeln" }));
    const dialog = screen.getByRole("dialog", { name: "Raspberry Pi koppeln" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Drucker"), existing);
    await userEvent.click(within(dialog).getByRole("button", { name: "Code erzeugen" }));
    await within(dialog).findByRole("group", { name: "Befehl für den Pi" });
    core.control.completePairing();
    await act(() => vi.advanceTimersByTimeAsync(PAIRING_POLL_MS));
    expect(await within(dialog).findByText(/^Gekoppelt/)).toBeInTheDocument();
    expect(await within(dialog).findByRole("button", { name: "Verbindung prüfen" })).toBeInTheDocument();
    expect(within(dialog).queryByText("Ist der Standarddrucker.")).not.toBeInTheDocument();
    expect(value(core.data.settings).default_printer_id).toBe(before);
  });

  it("nennt nach dem Koppeln auf einem anderen Gerät beide CAs und sagt in der Warnung, woher das eigene Datum stammt", async () => {
    const soon = new Date(Date.now() + 20.5 * DAY_MS).toISOString();
    let answer = piProbe({ certificate: { origin: "own", issuer: "Heim-CA", not_after: soon } });
    const base = mock({ scenarios: ["at-pi", "pi-cert-expiring"] });
    const core: Core = { ...base, printers: { ...base.printers, probe: async () => answer } };
    renderWith(core);
    await ready();
    await probeCellar();
    expect(await screen.findByText(EXPIRING)).toBeInTheDocument();
    expect(expiryWarning()).not.toHaveTextContent("vor dem letzten Koppeln");
    await pairElsewhere(base);
    await comeBack(core);
    // Die Seite erkennt die neue Kopplung an ihrem Ablauf; ob das eigene Zertifikat blieb, weiß sie nicht.
    await waitFor(() => expect(expiryWarning()).toHaveTextContent(BEFORE_PAIRING));
    // Der Rat an der Karte kennt die Kopplung nicht, die Marke aber schon.
    answer = UNTRUSTED;
    const advice = await failingProbe();
    expect(advice).toHaveTextContent(BOTH_CAS);
    expect(within(advice).getByRole("link", { name: "CA von Stowly laden" })).toBeInTheDocument();
  });

  it("lässt ein eigenes Zertifikat, das der Pi nach dem Koppeln im Assistenten gemeldet hat, nach „Weiter“ und „Zurück“ bestätigt", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const soon = new Date(Date.now() + 20.5 * DAY_MS).toISOString();
    let answer = piProbe({ certificate: { origin: "own", issuer: "Heim-CA", not_after: soon } });
    const base = mock({ scenarios: ["setup-open", "empty"] });
    const core: Core = { ...base, printers: { ...base.printers, probe: async () => answer } };
    renderWith(core, setupPath("printer"));
    await screen.findByRole("heading", { name: "Einrichtung", level: 1 });
    await waitFor(() => expect(screen.queryByRole("status", { name: /^Einrichtung wird geladen/ })).not.toBeInTheDocument());
    await userEvent.click(await screen.findByRole("button", { name: "Code erzeugen" }));
    await screen.findByRole("group", { name: "Befehl für den Pi" });
    base.control.completePairing();
    await act(() => vi.advanceTimersByTimeAsync(PAIRING_POLL_MS));
    await screen.findByText(/^Gekoppelt/);
    vi.useRealTimers();
    // Ein eigenes Zertifikat außerhalb von tls/ lässt das Koppeln stehen: Der Pi meldet es danach beim Prüfen.
    await userEvent.click(await screen.findByRole("button", { name: "Verbindung prüfen" }));
    expect(await screen.findByText("Drucker bereit.")).toBeInTheDocument();
    // „Weiter“ und „Zurück“ hängen PairPi neu ein; dieselbe Kopplung meldet sich noch einmal.
    await userEvent.click(screen.getByRole("link", { name: "Weiter" }));
    expect(await screen.findByRole("heading", { name: "Sicherung", level: 2 })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("link", { name: "Zurück" }));
    await screen.findByText(/^Gekoppelt/);
    // Scheitert das Prüfen jetzt, nennt der Rat nur die CA des eigenen Zertifikats …
    answer = UNTRUSTED;
    await userEvent.click(screen.getByRole("button", { name: "Verbindung prüfen" }));
    const title = await screen.findByText(/^QL-570: Dieses Gerät vertraut dem Zertifikat des Pi nicht/);
    const advice = title.closest("[role=status]") as HTMLElement;
    expect(advice).toHaveTextContent("Dieses Gerät muss der CA, die das Zertifikat des Pi ausgestellt hat (Heim-CA), vertrauen");
    expect(within(advice).queryByRole("link", { name: "CA von Stowly laden" })).not.toBeInTheDocument();
    // … und die Warnung auf der Druckerseite sagt nicht, das Datum stamme von vor dem letzten Koppeln.
    localStorage.setItem(`stowly.ui.${SETUP_LATER_FLAG}`, "1");
    await comeBack(core);
    const warning = (await screen.findByText(/^Das Zertifikat des Pi „QL-570“ läuft in 20 Tagen ab/)).closest("div")?.parentElement as HTMLElement;
    expect(warning).toHaveTextContent("Es ist ein eigenes Zertifikat: Neu koppeln ersetzt es nicht.");
    expect(warning).not.toHaveTextContent("vor dem letzten Koppeln");
  });

  it("nimmt den Hinweis zum alten Druckdienst zurück, sobald „Verbindung prüfen“ den neuen antrifft, auch nach dem Neuladen", async () => {
    const core = mock({ scenarios: ["pi-outdated"] });
    renderWith(core);
    await ready();
    const outdated = () => within(card("Keller (Pi)")).queryByText(/Druckdienst .+ kann (dieses Papier nicht|noch keine gedrehten Etiketten)\./);
    await waitFor(() => expect(outdated()).toHaveTextContent("Der Druckdienst 0.4.0 (zuletzt bekannt) kann dieses Papier nicht."));
    // Am Pi läuft inzwischen 0.8.0, ohne dass er neu gekoppelt ist.
    core.control.setPiVersion("0.8.0");
    core.control.setPiReachable(true);
    await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    expect(await within(card("Keller (Pi)")).findByText("Die eingelegte Rolle passt nicht zum Papier des Haushalts.")).toBeInTheDocument();
    expect(outdated()).not.toBeInTheDocument();
    // Neu geladen ist das Ergebnis des Prüfens fort; die gesehene Version bleibt bekannt.
    await comeBack(core);
    expect(await screen.findByText("Papier: 29 mm endlos")).toBeInTheDocument();
    expect(outdated()).not.toBeInTheDocument();
  });

  it("gibt keinen Hinweis, wenn ein anderes Gerät den neuen Druckdienst gesehen hat und nur die Kopplung noch den alten nennt", async () => {
    const base = mock({ scenarios: ["pi-outdated"] });
    const seen = value(base.data.printerStatus).map((entry) => ({ ...entry, version: "0.8.0" }));
    await comeBack({ ...base, data: { ...base.data, printerStatus: { get: () => seen, subscribe: () => () => undefined } } });
    expect((await base.setup.load()).paired_printers.map((entry) => entry.version)).toEqual(["0.4.0"]);
    expect(await screen.findByText("Papier: 29 mm endlos")).toBeInTheDocument();
    expect(card("Keller (Pi)")).not.toHaveTextContent("Druckdienst 0.4.0");
  });

  it("sagt bei gedrehten Etiketten, was dem Druckdienst fehlt", async () => {
    const turned: LabelTemplatesInfo = { paper: "29", schema: 3, hashes: { package: "a1", zone: "b1" } };
    const base = mock({ scenarios: ["pi-outdated"] });
    const core: Core = { ...base, labels: { ...base.labels, templates: async () => turned } };
    renderWith(core);
    await ready();
    // Ohne Abfrage aus der zuletzt bekannten Version (0.4.0) …
    const cellar = card("Keller (Pi)");
    expect(await within(cellar).findByText("Der Druckdienst 0.4.0 (zuletzt bekannt) kann noch keine gedrehten Etiketten.")).toBeInTheDocument();
    cleanup();
    // … und nach dem Prüfen aus der frischen Angabe (0.7.1 kann nur 1 und 2).
    const old = mock();
    const fresh: Core = {
      ...old,
      labels: { ...old.labels, templates: async () => turned },
      printers: { ...old.printers, probe: async () => ({ ...piProbe({ version: "0.7.1", template_schemas: [1, 2] }), problem: "outdated", error: "Rückfall" }) },
    };
    renderWith(fresh);
    await ready();
    await userEvent.click(within(card("Keller (Pi)")).getByRole("button", { name: "Verbindung prüfen: Keller (Pi)" }));
    expect(await within(card("Keller (Pi)")).findByText("Druckdienst 0.7.1 kann noch keine gedrehten Etiketten.")).toBeInTheDocument();
  });
});
