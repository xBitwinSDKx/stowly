/**
 * Was die Geräte dem Server über einen direkten Drucker weiterreichen (`printer.report`): seit 0.9.0 auch die
 * Version des Druckdienstes. Dazu, was ein Server vor 0.9.0 davon versteht, und warum die Meldung nicht als
 * ungesendete Änderung zählt.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Command, PrinterStatus } from "@/contract";

import type { StowlyCore } from "..";
import { runBackgroundSync } from "../background";
import { forServer } from "../sync/engine";
import { FakePrintService } from "../testing/fake-api";
import { commandsOf, disposeAll, signedIn, value, waitingCommands, type Harness } from "../testing/harness";

afterEach(async () => {
  await disposeAll();
  vi.restoreAllMocks();
  delete (navigator as { serviceWorker?: unknown }).serviceWorker;
});

/** Ein Haushalt mit einem Pi, der beim Koppeln Version 0.7.1 nannte und inzwischen 0.8.0 hat. */
async function withPi(options: Parameters<typeof signedIn>[0] = {}): Promise<Harness & { pi: FakePrintService; printerId: string }> {
  const harness = await signedIn(options);
  const pairing = await harness.core.printers.pair({ origin: "http://192.168.1.10:8010" });
  const printer = harness.server.completePairing(pairing.id, { version: "0.7.1" });
  const pi = new FakePrintService({ now: harness.clock.now, token: printer.direct?.token, version: "0.8.0" });
  for (const url of printer.direct?.urls ?? []) {
    harness.network.attach(url, pi);
  }
  await harness.core.sync.now();
  return { ...harness, pi, printerId: printer.id };
}

const reports = (harness: Harness) => harness.server.syncRequests.flatMap((request) => commandsOf(request)).filter((command) => command.type === "printer.report");

function statusOf(core: StowlyCore): PrinterStatus | undefined {
  return value(core.data.printerStatus)[0];
}

describe("Version und Gerät am Zustand des Druckers", () => {
  it("meldet die Version des Druckdienstes; wer ihn sah, sagt der Server", async () => {
    const harness = await withPi();
    const { core, pi, printerId } = harness;
    await core.printers.probe(printerId);
    // Die eigene Sichtung steht sofort da, noch ohne den Namen des Geräts.
    expect(statusOf(core)).toMatchObject({ printer_id: printerId, boot_id: pi.bootId, version: "0.8.0" });
    expect(statusOf(core)?.device_name ?? null).toBeNull();

    await core.sync.now();
    expect(reports(harness)).toMatchObject([{ printer_id: printerId, version: "0.8.0" }]);
    expect(value(core.sync.problems)).toEqual([]);
    expect(statusOf(core)).toMatchObject({ version: "0.8.0", device_name: "Testgerät" });
  });

  it("behält sie ohne Server auch nach dem Neuladen, und ein neu gestarteter Kern schickt sie mit", async () => {
    const harness = await withPi();
    harness.network.offline = true;
    await harness.core.printers.probe(harness.printerId);
    const reloaded = await harness.another();
    expect(statusOf(reloaded)).toMatchObject({ version: "0.8.0" });

    harness.network.offline = false;
    await reloaded.sync.now();
    expect(reports(harness)).toMatchObject([{ version: "0.8.0" }]);
    expect(statusOf(reloaded)).toMatchObject({ version: "0.8.0", device_name: "Testgerät" });
  });

  it("nennt nach dem Koppeln die Version von dort, auch ohne neue Sichtung", async () => {
    const harness = await withPi();
    const { core, server, printerId } = harness;
    await core.printers.probe(printerId);
    await core.sync.now();
    const again = await core.printers.pair({ origin: "http://192.168.1.10:8010", printer_id: printerId });
    server.completePairing(again.id, { version: "0.9.0" });
    await core.sync.now();
    expect(reports(harness)).toHaveLength(1);
    expect(statusOf(core)?.version).toBe("0.9.0");
  });

  it("lässt die bekannte Version stehen, wenn der Druckdienst keine brauchbare nennt", async () => {
    const harness = await withPi();
    const { core, pi, printerId } = harness;
    await core.printers.probe(printerId);
    for (const unusable of ["", "0.8.0-".padEnd(41, "x"), 8 as unknown as string]) {
      pi.version = unusable;
      await core.printers.probe(printerId);
    }
    await core.sync.now();
    expect(value(core.sync.problems)).toEqual([]);
    expect(reports(harness)).toHaveLength(1);
    expect(reports(harness)[0]).not.toHaveProperty("version");
    // Beim Server gilt damit weiter die vom Koppeln.
    expect(statusOf(core)).toMatchObject({ version: "0.7.1", device_name: "Testgerät" });
  });
});

describe("Ein Server vor 0.9.0", () => {
  it("bekommt die Meldung ohne die Version, statt sie ganz abzulehnen", async () => {
    const harness = await withPi();
    const { core, pi, server, clock, printerId } = harness;
    // Er ist auf eine frühere Version zurückgegangen; der nächste Abgleich fragt erst, wer antwortet.
    server.serverVersion = "0.8.0";
    clock.advance(60_000);
    await core.printers.probe(printerId);
    await core.sync.now();
    expect(reports(harness)).toHaveLength(1);
    expect(reports(harness)[0]).not.toHaveProperty("version");
    expect(value(core.sync.problems)).toEqual([]);
    expect(server.data.printer_status.get(printerId)).toMatchObject({ boot_id: pi.bootId });
    // Er nennt zum Zustand weder Version noch Gerät.
    expect(statusOf(core)?.version ?? null).toBeNull();
    expect(statusOf(core)?.device_name ?? null).toBeNull();
  });

  it("ist es ab 0.9.0 nicht mehr, auch mit einer Vorabversion; eine unbekannte Version zählt als zu alt", () => {
    const base = { id: "3f2b8c1e-5a47-4d09-9b6e-0c1d2e3f4a01", at: "2026-11-13T10:00:00.000Z" };
    const bare: Command = { ...base, type: "printer.report", printer_id: "30000000-0000-4000-8000-000000000001", boot_id: "b1" };
    const report: Command = { ...bare, version: "0.8.0" };
    for (const version of ["0.9.0", "0.9.0-rc.1", "0.10.0", "1.0.0"]) {
      expect(forServer(report, version), version).toEqual(report);
    }
    for (const version of ["0.8.9", "0.8.0-rc.1", "0.0.0", "", "unbekannt", null]) {
      expect(forServer(report, version), String(version)).toEqual(bare);
    }
    // Alles andere geht hinaus, wie es ist.
    const zone: Command = { ...base, type: "zone.create", zone_id: "10000000-0000-4000-8000-000000000001", name: "Keller" };
    expect(forServer(zone, null)).toBe(zone);
    expect(forServer(bare, null)).toBe(bare);
  });
});

describe("Eine wartende Meldung", () => {
  it("zählt nicht als ungesendete Änderung, weder in der Anzeige noch beim Abmelden", async () => {
    const harness = await withPi();
    const { core, network, printerId } = harness;
    network.offline = true;
    await core.printers.probe(printerId);
    expect(await waitingCommands(harness)).toMatchObject([{ type: "printer.report" }]);
    expect(value(core.sync.status).pending).toBe(0);

    await core.products.create({ name: "Reis" });
    expect(value(core.sync.status).pending).toBe(1);
    await expect(core.session.logout()).rejects.toMatchObject({ code: "pending_changes", details: { pending: 1 } });
  });

  it("hält das Abmelden nicht auf", async () => {
    const harness = await withPi();
    harness.network.offline = true;
    await harness.core.printers.probe(harness.printerId);
    await harness.core.session.logout();
    expect(value(harness.core.session.state).status).toBe("signed_out");
    expect(await waitingCommands(harness)).toEqual([]);
  });

  it("geht trotzdem mit dem Abgleich im Hintergrund hinaus", async () => {
    const harness = await withPi();
    const { network, clock, dbName, printerId } = harness;
    const register = vi.fn(async (_tag: string) => undefined);
    Object.defineProperty(navigator, "serviceWorker", { configurable: true, value: { ready: Promise.resolve({ sync: { register } }) } });
    network.offline = true;
    // Die App geht in den Hintergrund: Der Browser soll wecken, sobald wieder Netz da ist.
    const core = await harness.another({ autoSync: true });
    await core.printers.probe(printerId);
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    register.mockClear();
    document.dispatchEvent(new Event("visibilitychange"));
    await vi.waitFor(() => expect(register).toHaveBeenCalledWith("stowly-sync"));

    network.offline = false;
    expect(await runBackgroundSync({ fetch: network.fetch, now: clock.now, dbName })).toEqual({ ok: true, synced: true });
    expect(reports(harness)).toMatchObject([{ printer_id: printerId }]);
  });
});
