/**
 * Erreicht dieses Gerät seine Drucker? (`printers.contacts`, seit 0.9.0): der echte Kern gegen die nachgebauten
 * Druckdienste. Jeder Kontakt füllt denselben Eintrag; die leise Nachfrage kommt dazu, ohne dass etwas zu drucken ist.
 *
 * Ohne `autoSync` fragt der Kern nur auf Wunsch (`refresh`); die Anlässe prüft der letzte Abschnitt.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DriverStatus, PrinterContact } from "@/contract";

import type { CoreOptions, StowlyCore } from "..";
import { StowlyDb, type PrinterReached } from "../db";
import type { SchedulerTimers } from "../sync/scheduler";
import { FakePrintService, type FakeLink, type FakePrintOptions } from "../testing/fake-api";
import { FAKE_PI_0_7 } from "../testing/fake-print";
import { commandsOf, DAY, disposeAll, firstZoneId, signedIn, start, value, waitingCommands, type Harness } from "../testing/harness";
import type { PermissionReading } from "./address";
import { HEALTH_TIMEOUT_MS } from "./client";
import { QUIET_BUDGET_MS, QUIET_FIRST_MS } from "./connect";
import { LOOK_INTERVAL_MS } from "./watch";

const HTTPS = "https://10.71.83.1:8443";
const HTTP = "http://10.71.83.1:8080";
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;

const phone = navigator as { standalone?: boolean };

afterEach(async () => {
  vi.useRealTimers();
  await disposeAll();
  vi.restoreAllMocks();
  delete phone.standalone;
});

interface PiHarness extends Harness {
  printerId: string;
  pi: FakePrintService;
  https: FakeLink;
  http: FakeLink;
}

/** Ein Haushalt mit einem direkten Drucker (Pi) als Standarddrucker; der Browser lässt Anfragen ins lokale Netzwerk zu. */
async function withPi(core: CoreOptions = {}, service: FakePrintOptions = {}): Promise<PiHarness> {
  const harness = await signedIn({ core: { permissions: async () => "granted", ...core } });
  const pi = new FakePrintService({ now: harness.clock.now, ...service });
  const https = harness.network.attach(HTTPS, pi);
  const http = harness.network.attach(HTTP, pi);
  const printer = await harness.core.printers.create({ name: "Keller-Pi", connection: "direct", direct: { urls: [HTTPS, HTTP], token: pi.token, printer: null } });
  await harness.core.settings.update({ default_printer_id: printer.id });
  await harness.core.sync.now();
  return { ...harness, printerId: printer.id, pi, https, http };
}

/** Ein Haushalt mit einem Drucker am Server. */
async function withServerPrinter(core: CoreOptions = {}): Promise<Harness & { printerId: string }> {
  const harness = await signedIn({ core });
  const printer = await harness.core.printers.create({ name: "Küche", connection: "server", server: { driver: "image", model: null, address: null, media: "62" } });
  await harness.core.sync.now();
  return { ...harness, printerId: printer.id };
}

/** Dieses Gerät ist nicht mehr im WLAN des Pi. */
function leave(harness: PiHarness): void {
  harness.https.reachable = false;
  harness.http.reachable = false;
}

function contactOf(core: StowlyCore, index = 0): PrinterContact {
  const contact = value(core.printers.contacts)[index];
  if (!contact) {
    throw new Error("Zu diesem Drucker gibt es keinen Eintrag");
  }
  return contact;
}

/** Unter welchen Adressen ein Pi bisher gefragt wurde, in dieser Reihenfolge. */
const asked = (harness: Harness) => harness.network.attempts.map((call) => call.base);

const reports = (harness: Harness) => harness.server.syncRequests.flatMap((request) => commandsOf(request)).filter((command) => command.type === "printer.report");

/** Die letzten Erfolge, wie sie auf dem Gerät gespeichert sind. */
async function storedReached(harness: Harness): Promise<Readonly<Record<string, PrinterReached>> | undefined> {
  const db = new StowlyDb(harness.dbName);
  try {
    return await db.readKv("printer_reached");
  } finally {
    db.close();
  }
}

/** Setzt die Vorlagen des Haushalts auf ein Format, als hätte der Server eine Gestaltung gespeichert, und gleicht ab. */
async function useTemplates(harness: Harness, schema: number, media: Record<string, unknown>): Promise<void> {
  for (const key of ["package", "zone"] as const) {
    harness.server.put("label_templates", { key, hash: `${key}-${schema}`, body: { schema, name: key, media, rotate: 0, elements: [] }, updated_at: harness.clock.now().toISOString() });
  }
  await harness.core.sync.now();
}

function gate(): { promise: Promise<void>; open: () => void } {
  let open: () => void = () => undefined;
  const promise = new Promise<void>((resolve) => {
    open = resolve;
  });
  return { promise, open };
}

describe("Was ein Kontakt über den Drucker sagt", () => {
  it("steht nach „Verbindung prüfen“ auf bereit, mit dem Zeitpunkt; davor weiß es niemand", async () => {
    const harness = await withPi();
    const { core, clock, printerId } = harness;
    expect(value(core.printers.contacts)).toEqual([{ printer_id: printerId, state: null, problem: null, error: null, trouble: null, checked_at: null, reached_at: null }]);
    await core.printers.probe(printerId);
    const at = clock.now().toISOString();
    expect(value(core.printers.contacts)).toEqual([{ printer_id: printerId, state: "ready", problem: null, error: null, trouble: null, checked_at: at, reached_at: at }]);
  });

  it("steht auch nach einem Druck und nach dem Umschalten des WLANs auf bereit", async () => {
    const harness = await withPi();
    const { core, clock, printerId } = harness;
    await core.stock.store({ product: { kind: "new", name: "Reis" }, zone_id: firstZoneId(core), best_before: null, count: 1, labels: true });
    expect(await core.print.flush()).toMatchObject({ delivered: 1 });
    expect(contactOf(core)).toMatchObject({ state: "ready", reached_at: clock.now().toISOString() });

    clock.advance(MINUTE);
    await core.printers.network(printerId, { mode: "own" });
    expect(contactOf(core)).toMatchObject({ state: "ready", reached_at: clock.now().toISOString() });
  });

  it("heißt „nicht erreichbar“, wenn der Pi fehlt; wann er zuletzt da war, bleibt stehen", async () => {
    const harness = await withPi();
    const { core, clock, printerId } = harness;
    await core.printers.probe(printerId);
    const reachedAt = clock.now().toISOString();
    clock.advance(90 * MINUTE);
    leave(harness);
    const probe = await core.printers.probe(printerId);
    expect(probe).toMatchObject({ reachable: false, problem: "unreachable" });
    expect(contactOf(core)).toEqual({ printer_id: printerId, state: "unreachable", problem: "unreachable", error: probe.error, trouble: null, checked_at: clock.now().toISOString(), reached_at: reachedAt });
  });

  it("heißt „nicht bereit“, wenn der Pi antwortet, der Drucker aber nicht kann, und nennt, was ihm fehlt; „busy“ ist bereit", async () => {
    const harness = await withPi();
    const { core, pi, printerId } = harness;
    const states: [Partial<DriverStatus>, PrinterContact["state"], string | null][] = [
      [{ reachable: false, ready: false, errors: ["offline"] }, "not_ready", "offline"],
      [{ ready: false, errors: ["cover_open"] }, "not_ready", "cover_open"],
      [{ ready: false, media_detected: false, errors: [] }, "not_ready", "no_media"],
      [{ ready: false, errors: ["busy"] }, "ready", "busy"],
      [{}, "ready", null],
    ];
    for (const [status, state, trouble] of states) {
      pi.setStatus("brother", status);
      await core.printers.probe(printerId);
      // Am Druckdienst liegt es nicht.
      expect(contactOf(core), JSON.stringify(status)).toMatchObject({ state, problem: null, error: null, trouble });
    }
  });

  it("heißt „nicht bereit“ bei der falschen Rolle, verglichen mit dem Papier des Haushalts", async () => {
    const harness = await withPi({}, { printers: [{ name: "brother", confirms: true, loaded: { id: "62", kind: "endless", width_mm: 62, length_mm: null } }] });
    await useTemplates(harness, 2, { id: "62x29", kind: "die_cut", width_mm: 62, length_mm: 29 });
    await harness.core.printers.refresh();
    expect(contactOf(harness.core)).toMatchObject({ state: "not_ready", problem: null, trouble: "media_mismatch" });
  });

  it("heißt „nicht bereit“ mit Grund, wenn der Druckdienst den Drucker nicht hat oder zu alt für das Papier ist", async () => {
    const harness = await withPi({}, FAKE_PI_0_7);
    const { core, pi, printerId } = harness;
    await core.printers.update(printerId, { direct: { urls: [HTTPS], token: pi.token, printer: "gibt-es-nicht" } });
    const unknown = await core.printers.probe(printerId);
    expect(unknown).toMatchObject({ reachable: true, problem: "unknown_printer" });
    expect(contactOf(core)).toMatchObject({ state: "not_ready", problem: "unknown_printer", error: unknown.error });

    await core.printers.update(printerId, { direct: { urls: [HTTPS], token: pi.token, printer: null } });
    await useTemplates(harness, 3, { id: "29", kind: "endless", width_mm: 29, length_mm: 50 });
    pi.setStatus("brother", { ready: false, errors: ["cover_open"] });
    const outdated = await core.printers.probe(printerId);
    expect(outdated).toMatchObject({ reachable: true, problem: "outdated" });
    // Erst muss der Druckdienst taugen: Was dem Drucker fehlt, zählt danach.
    expect(contactOf(core)).toMatchObject({ state: "not_ready", problem: "outdated", error: outdated.error, trouble: null });
  });

  it("nennt beim Drucker am Server, ob der Server fehlt oder nur sein Druckdienst", async () => {
    const harness = await withServerPrinter();
    const { core, network, clock, printerId } = harness;
    await core.printers.refresh();
    const reachedAt = clock.now().toISOString();
    expect(contactOf(core)).toMatchObject({ printer_id: printerId, state: "ready", problem: null, reached_at: reachedAt });

    clock.advance(MINUTE);
    network.respondWith = (call) => (call.path.startsWith("/print/") ? Response.json({ error: { code: "not_running", message: "Der Druckdienst läuft nicht.", details: null } }, { status: 503 }) : null);
    await core.printers.refresh();
    expect(contactOf(core)).toMatchObject({ state: "not_ready", problem: "unavailable", reached_at: reachedAt });

    network.offline = true;
    await core.printers.refresh();
    expect(contactOf(core)).toMatchObject({ state: "unreachable", problem: "offline", reached_at: reachedAt });
  });

  it("gilt nur für die Angaben, mit denen gefragt wurde", async () => {
    const harness = await withPi();
    const { core, pi, clock, printerId } = harness;
    await core.printers.probe(printerId);
    const reachedAt = clock.now().toISOString();
    await core.printers.update(printerId, { name: "Pi im Keller" });
    expect(contactOf(core).state).toBe("ready");
    await core.printers.update(printerId, { direct: { urls: ["https://192.168.1.20:8443"], token: pi.token, printer: null } });
    expect(contactOf(core)).toEqual({ printer_id: printerId, state: null, problem: null, error: null, trouble: null, checked_at: null, reached_at: reachedAt });
  });

  it("bleibt, wie er ist, wenn danach noch ein Kontakt mit den alten Angaben endet", async () => {
    const harness = await withPi();
    const { core, pi, printerId } = harness;
    const slow = gate();
    harness.https.hold = slow.promise;
    const probing = core.printers.probe(printerId);
    await vi.waitFor(() => expect(asked(harness)).toEqual([HTTPS]));
    await core.printers.update(printerId, { direct: { urls: [HTTP], token: pi.token, printer: null } });
    await core.printers.refresh();
    const contact = contactOf(core);
    expect(contact.state).toBe("ready");
    slow.open();
    await probing;
    expect(contactOf(core)).toBe(contact);
  });

  it("steht je Drucker in der Reihenfolge der Drucker, als derselbe Wert, solange sich nichts ändert; abgemeldet leer", async () => {
    const harness = await withPi();
    const { core, server, printerId } = harness;
    const kitchen = await core.printers.create({ name: "Küche", connection: "direct", direct: { urls: ["https://192.168.1.21:8443"], token: "t", printer: null } });
    const attic = await core.printers.create({ name: "Dachboden", connection: "direct", direct: { urls: ["https://192.168.1.22:8443"], token: "t", printer: null } });
    await core.printers.remove(kitchen.id);
    expect(value(core.data.printers).map((printer) => printer.id)).toEqual([attic.id, printerId]);
    expect(value(core.printers.contacts).map((contact) => contact.printer_id)).toEqual([attic.id, printerId]);

    const before = value(core.printers.contacts);
    await core.zones.create({ name: "Garage" });
    expect(value(core.printers.contacts)).toBe(before);

    await core.sync.now();
    server.revoke();
    await core.sync.now();
    expect(value(core.session.state).status).toBe("signed_out");
    expect(value(core.printers.contacts)).toEqual([]);
  });
});

describe("Die leise Nachfrage", () => {
  it("fragt alle Drucker, ohne dass etwas zu drucken ist, und zählt nicht als ungesendete Änderung", async () => {
    const harness = await withPi();
    const { core, server } = harness;
    server.act({ type: "printer.create", printer_id: "30000000-0000-4000-8000-000000000009", name: "Küche", connection: "server", server: { driver: "image", model: null, address: null, media: "62" } });
    await core.sync.now();
    await core.printers.refresh();
    expect(value(core.printers.contacts).map((contact) => contact.state)).toEqual(["ready", "ready"]);
    expect(await waitingCommands(harness)).toMatchObject([{ type: "printer.report" }]);
    expect(value(core.sync.status).pending).toBe(0);
  });

  it("fragt gleichzeitig: Ein Drucker, der nicht antwortet, hält die anderen nicht auf", async () => {
    const harness = await withPi();
    const { core, network, printerId } = harness;
    const slow = gate();
    harness.https.hold = slow.promise;
    const second = new FakePrintService({ now: harness.clock.now });
    network.attach("https://192.168.1.21:8443", second);
    const other = await core.printers.create({ name: "Küche", connection: "direct", direct: { urls: ["https://192.168.1.21:8443"], token: second.token, printer: null } });
    const refreshed = core.printers.refresh();
    await vi.waitFor(() => expect(value(core.printers.contacts).find((contact) => contact.printer_id === other.id)?.state).toBe("ready"));
    expect(value(core.printers.contacts).find((contact) => contact.printer_id === printerId)?.state).toBeNull();
    slow.open();
    await refreshed;
    expect(value(core.printers.contacts).map((contact) => contact.state)).toEqual(["ready", "ready"]);
  });

  it("wartet nicht auf ein Zustellen, das gerade läuft", async () => {
    const harness = await withPi();
    const { core, network } = harness;
    await core.stock.store({ product: { kind: "new", name: "Reis" }, zone_id: firstZoneId(core), best_before: null, count: 1, labels: true });
    const slow = gate();
    let submitting = false;
    network.beforeRequest = async (call) => {
      if (call.method === "POST" && call.path.startsWith("/v1/jobs/")) {
        submitting = true;
        await slow.promise;
      }
    };
    const flushing = core.print.flush();
    await vi.waitFor(() => expect(submitting).toBe(true));
    harness.clock.advance(MINUTE);
    await core.printers.refresh();
    expect(contactOf(core).checked_at).toBe(harness.clock.now().toISOString());
    slow.open();
    expect(await flushing).toMatchObject({ delivered: 1 });
  });

  it("fragt nicht, wer in der letzten Minute geantwortet hat; wer fehlte, gleich wieder", async () => {
    const harness = await withPi();
    const { core, clock } = harness;
    leave(harness);
    await core.printers.refresh();
    expect(contactOf(core).state).toBe("unreachable");
    harness.https.reachable = true;
    await core.printers.refresh();
    expect(contactOf(core).state).toBe("ready");

    const before = asked(harness).length;
    clock.advance(MINUTE - 1);
    await core.printers.refresh();
    expect(asked(harness)).toHaveLength(before);
    clock.advance(1);
    await core.printers.refresh();
    expect(asked(harness)).toHaveLength(before + 1);
  });

  it("fragt ihn auch dann nicht gleich noch einmal, wenn zwischen Anzeigen und Speichern der Antwort Zeit vergeht", async () => {
    const harness = await withPi();
    const { core, clock, printerId } = harness;
    // Die Ansichten folgen dem neuen Kontakt sofort, noch bevor er gespeichert ist.
    const stop = core.printers.contacts.subscribe(() => clock.advance(1));
    await core.printers.probe(printerId);
    stop();
    const { checked_at: checkedAt, reached_at: reachedAt } = contactOf(core);
    expect(reachedAt).toBe(checkedAt);
    const before = asked(harness).length;
    await core.printers.refresh();
    expect(asked(harness)).toHaveLength(before);
  });

  it("löst nie die Nachfrage des Browsers aus: Solange die Erlaubnis offen ist, geht nichts hinaus", async () => {
    let permission: PermissionReading = "prompt";
    const harness = await withPi({ permissions: async () => permission });
    const { core, printerId } = harness;
    await core.printers.refresh();
    expect(asked(harness)).toEqual([]);
    expect(contactOf(core)).toMatchObject({ state: null, problem: null, checked_at: null });

    // Auf Wunsch des Anwenders darf sie kommen. Fragt der Browser dort gar nicht, geht es künftig auch leise.
    await core.printers.probe(printerId);
    expect(contactOf(core).state).toBe("ready");
    harness.clock.advance(MINUTE);
    await core.printers.refresh();
    expect(asked(harness)).toHaveLength(2);

    // Verweigert: Auch dann geht nichts hinaus, aber der Grund steht fest.
    permission = "denied";
    harness.clock.advance(MINUTE);
    await core.printers.refresh();
    expect(asked(harness)).toHaveLength(2);
    expect(contactOf(core)).toMatchObject({ state: "unreachable", problem: "permission" });
  });

  it("lässt den Eintrag, wie er ist, wenn der Browser erst wieder fragen müsste", async () => {
    let permission: PermissionReading = "granted";
    const harness = await withPi({ permissions: async () => permission });
    await harness.core.printers.refresh();
    const before = contactOf(harness.core);
    permission = "prompt";
    harness.clock.advance(MINUTE);
    await harness.core.printers.refresh();
    expect(contactOf(harness.core)).toBe(before);
  });

  it("schickt ohne sicheren Kontext nichts hinaus und sagt warum", async () => {
    const harness = await withPi({ secureContext: false });
    await harness.core.printers.refresh();
    expect(asked(harness)).toEqual([]);
    expect(contactOf(harness.core)).toMatchObject({ state: "unreachable", problem: "insecure_context" });
  });

  it("fragt ohne Auskunft des Browsers nur in der installierten App oder einen Drucker, den sie schon erreicht hat", async () => {
    const harness = await withPi({ permissions: async () => "unknown" });
    await harness.core.printers.refresh();
    expect(asked(harness)).toEqual([]);
    expect(contactOf(harness.core).state).toBeNull();

    phone.standalone = true;
    const installed = await harness.another();
    delete phone.standalone;
    await installed.printers.refresh();
    expect(asked(harness)).toEqual([HTTPS]);
    expect(contactOf(installed).state).toBe("ready");

    // Seitdem hat dieses Gerät ihn einmal erreicht: Das genügt auch im Browser.
    const reloaded = await harness.another();
    await reloaded.printers.refresh();
    expect(asked(harness)).toEqual([HTTPS, HTTPS]);
    expect(contactOf(reloaded).state).toBe("ready");
  });

  it("lässt einen Druckdienst in Ruhe, der das Token abgelehnt hat, bis der Anwender prüft", async () => {
    const harness = await withPi();
    const { core, pi, clock, printerId } = harness;
    pi.refuseWrites = true;
    await core.stock.store({ product: { kind: "new", name: "Reis" }, zone_id: firstZoneId(core), best_before: null, count: 1, labels: true });
    await core.print.flush();
    clock.advance(MINUTE);
    const before = asked(harness).length;
    await core.printers.refresh();
    expect(asked(harness)).toHaveLength(before);

    await core.printers.probe(printerId);
    clock.advance(MINUTE);
    await core.printers.refresh();
    expect(asked(harness)).toHaveLength(before + 2);
  });

  it("fragt einen neuen oder geänderten Drucker am Server erst, wenn der Server ihn so kennt", async () => {
    const harness = await signedIn();
    const { core, network } = harness;
    const printer = await core.printers.create({ name: "Küche", connection: "server", server: { driver: "image", model: null, address: null, media: "62" } });
    await core.printers.refresh();
    expect(contactOf(core).state).toBeNull();
    expect(network.calls.filter((call) => call.path.startsWith("/print/"))).toEqual([]);
    await core.sync.now();
    await core.printers.refresh();
    expect(contactOf(core).state).toBe("ready");

    // Bis dahin gälte die Antwort noch dem Drucker mit den alten Angaben.
    await core.printers.update(printer.id, { server: { driver: "image", model: null, address: null, media: "29" } });
    await core.printers.refresh();
    expect(contactOf(core).state).toBeNull();
    await core.sync.now();
    await core.printers.refresh();
    expect(contactOf(core).state).toBe("ready");
  });

  it("meldet das Gerät ab, wenn der Server das Token ablehnt", async () => {
    const harness = await withServerPrinter();
    harness.server.revoke();
    await harness.core.printers.refresh();
    expect(value(harness.core.session.state)).toMatchObject({ status: "signed_out", reason: "revoked" });
    expect(value(harness.core.printers.contacts)).toEqual([]);
  });

  it("versucht es nach einem Fehlschlag nicht ohne CORS und schließt nicht auf das Zertifikat", async () => {
    const harness = await withPi();
    const { core, pi, printerId } = harness;
    await core.printers.update(printerId, { direct: { urls: [HTTPS], token: pi.token, printer: null } });
    leave(harness);
    await core.printers.refresh();
    expect(harness.network.attempts.map((call) => call.mode ?? "cors")).toEqual(["cors"]);
    expect(contactOf(core)).toMatchObject({ state: "unreachable", problem: "unreachable" });
    // „Verbindung prüfen“ sieht genauer hin wie bisher.
    expect(await core.printers.probe(printerId)).toMatchObject({ problem: "certificate" });
  });
});

describe("Zeitgrenze und Reihenfolge der leisen Nachfrage", () => {
  /** Ab hier läuft die Zeit nur, wenn der Test sie vorstellt. */
  function stopTime(): void {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
  }

  it("lässt eine Antwort nach 2 Sekunden noch gelten: So lange kann die Abfrage am Drucker dauern", async () => {
    const harness = await withPi();
    const slow = gate();
    harness.https.hold = slow.promise;
    stopTime();
    const refreshed = harness.core.printers.refresh();
    await vi.waitFor(() => expect(asked(harness)).toEqual([HTTPS]));
    await vi.advanceTimersByTimeAsync(2_000);
    slow.open();
    await refreshed;
    expect(asked(harness)).toEqual([HTTPS]);
    expect(contactOf(harness.core).state).toBe("ready");
  });

  it("wartet beim Drucker am Server genauso lange", async () => {
    const { core, network } = await withServerPrinter();
    const slow = gate();
    let asking = false;
    network.beforeRequest = async (call) => {
      if (call.path.startsWith("/print/")) {
        asking = true;
        await slow.promise;
      }
    };
    stopTime();
    const refreshed = core.printers.refresh();
    await vi.waitFor(() => expect(asking).toBe(true));
    await vi.advanceTimersByTimeAsync(2_000);
    slow.open();
    await refreshed;
    expect(contactOf(core).state).toBe("ready");
  });

  it("lässt eine Antwort stehen, wenn ein Kontakt, der schon vorher lief, erst danach scheitert", async () => {
    const harness = await withPi();
    const { core, printerId } = harness;
    harness.https.silent = true;
    stopTime();
    const probing = core.printers.probe(printerId);
    await vi.waitFor(() => expect(asked(harness)).toEqual([HTTPS]));
    harness.https.silent = false;
    await core.printers.refresh();
    expect(contactOf(core).state).toBe("ready");

    leave(harness);
    await vi.advanceTimersByTimeAsync(HEALTH_TIMEOUT_MS);
    expect(await probing).toMatchObject({ reachable: false });
    expect(contactOf(core).state).toBe("ready");
  });

  it("fragt nach 2,5 Sekunden die zweite Adresse und beginnt beim nächsten Mal mit ihr", async () => {
    const harness = await withPi();
    const { core, clock } = harness;
    harness.https.silent = true;
    stopTime();
    const refreshed = core.printers.refresh();
    await vi.waitFor(() => expect(asked(harness)).toEqual([HTTPS]));
    await vi.advanceTimersByTimeAsync(QUIET_FIRST_MS);
    await refreshed;
    expect(QUIET_FIRST_MS).toBe(2_500);
    expect(asked(harness)).toEqual([HTTPS, HTTP]);
    expect(contactOf(core).state).toBe("ready");

    clock.advance(MINUTE);
    await core.printers.refresh();
    expect(asked(harness)).toEqual([HTTPS, HTTP, HTTP]);
    // „Verbindung prüfen“ hält sich an die Reihenfolge des Druckers.
    harness.https.silent = false;
    await core.printers.probe(harness.printerId);
    expect(asked(harness).at(-1)).toBe(HTTPS);
  });

  it("gibt nach 4 Sekunden auf, wie viele Adressen der Drucker auch hat", async () => {
    const harness = await withPi();
    const { core, pi, printerId } = harness;
    const third = "http://192.168.1.20:8080";
    const links = [harness.https, harness.http, harness.network.attach(third, pi)];
    for (const link of links) {
      link.silent = true;
    }
    await core.printers.update(printerId, { direct: { urls: [HTTPS, HTTP, third], token: pi.token, printer: null } });
    stopTime();
    const refreshed = core.printers.refresh();
    await vi.waitFor(() => expect(asked(harness)).toEqual([HTTPS]));
    await vi.advanceTimersByTimeAsync(QUIET_FIRST_MS);
    await vi.waitFor(() => expect(asked(harness)).toEqual([HTTPS, HTTP]));
    // Der zweiten bleibt der Rest, für die dritte ist keine Zeit mehr.
    await vi.advanceTimersByTimeAsync(QUIET_BUDGET_MS - QUIET_FIRST_MS);
    await refreshed;
    expect(QUIET_BUDGET_MS).toBe(4_000);
    expect(asked(harness)).toEqual([HTTPS, HTTP]);
    expect(contactOf(core).state).toBe("unreachable");
  });

  it("gibt einer einzigen Adresse die ganze Zeit", async () => {
    const harness = await withPi();
    const { core, pi, printerId } = harness;
    await core.printers.update(printerId, { direct: { urls: [HTTPS], token: pi.token, printer: null } });
    const slow = gate();
    harness.https.hold = slow.promise;
    stopTime();
    const refreshed = core.printers.refresh();
    await vi.waitFor(() => expect(asked(harness)).toEqual([HTTPS]));
    await vi.advanceTimersByTimeAsync(3_500);
    slow.open();
    await refreshed;
    expect(contactOf(core).state).toBe("ready");
  });
});

describe("Wann dieses Gerät einen Drucker zuletzt erreicht hat", () => {
  it("überlebt den Neustart und ist nach dem Abmelden fort", async () => {
    const harness = await withPi();
    const { core, clock, printerId } = harness;
    await core.printers.refresh();
    const reachedAt = clock.now().toISOString();
    expect(await storedReached(harness)).toEqual({ [printerId]: { at: reachedAt, url: HTTPS } });

    const reloaded = await harness.another();
    expect(contactOf(reloaded)).toEqual({ printer_id: printerId, state: null, problem: null, error: null, trouble: null, checked_at: null, reached_at: reachedAt });

    await core.sync.now();
    await core.session.logout();
    expect(await storedReached(harness)).toBeUndefined();
    await core.session.login("stowly", "Handy");
    expect(contactOf(core)).toMatchObject({ printer_id: printerId, state: null, reached_at: null });
  });

  it("steht in dieser Sitzung auf die Sekunde da; gespeichert wird höchstens jede Stunde", async () => {
    const harness = await withPi();
    const { core, clock, printerId } = harness;
    await core.printers.refresh();
    const first = clock.now().toISOString();
    clock.advance(HOUR);
    await core.printers.refresh();
    expect(contactOf(core).reached_at).toBe(clock.now().toISOString());
    expect(await storedReached(harness)).toEqual({ [printerId]: { at: first, url: HTTPS } });

    clock.advance(MINUTE);
    await core.printers.refresh();
    await expect.poll(() => storedReached(harness)).toEqual({ [printerId]: { at: clock.now().toISOString(), url: HTTPS } });
  });

  it("merkt sich eine andere Adresse sofort und vergisst gelöschte Drucker", async () => {
    const harness = await withPi();
    const { core, clock, pi, printerId } = harness;
    const other = await core.printers.create({ name: "Küche", connection: "direct", direct: { urls: [HTTPS], token: pi.token, printer: null } });
    await core.printers.refresh();
    await expect.poll(async () => Object.keys((await storedReached(harness)) ?? {}).sort()).toEqual([other.id, printerId].sort());

    await core.printers.remove(other.id);
    harness.https.reachable = false;
    clock.advance(MINUTE);
    await core.printers.refresh();
    await expect.poll(() => storedReached(harness)).toEqual({ [printerId]: { at: clock.now().toISOString(), url: HTTP } });
  });

  it("folgt einem anderen Tab, der ihn seither erreicht hat", async () => {
    const harness = await withPi();
    const { core, clock } = harness;
    const tab = await harness.another();
    await core.printers.refresh();
    const checkedAt = clock.now().toISOString();
    clock.advance(2 * HOUR);
    await tab.printers.refresh();
    await expect.poll(() => contactOf(core)).toMatchObject({ state: "ready", checked_at: checkedAt, reached_at: clock.now().toISOString() });
  });

  it("nennt beim Drucker am Server keine Adresse", async () => {
    const harness = await withServerPrinter();
    await harness.core.printers.refresh();
    await expect.poll(() => storedReached(harness)).toEqual({ [harness.printerId]: { at: harness.clock.now().toISOString(), url: null } });
  });
});

describe("Meldung an den Server", () => {
  it("geht unverändert höchstens alle 15 Minuten hinaus, gleich, welches Gerät zuletzt gemeldet hat", async () => {
    const harness = await withPi();
    const { core, server, pi, clock, printerId } = harness;
    const refreshAndSync = async () => {
      await core.printers.refresh();
      await core.sync.now();
    };
    await refreshAndSync();
    expect(reports(harness)).toHaveLength(1);
    for (let minute = 0; minute < 14; minute += 2) {
      clock.advance(2 * MINUTE);
      await refreshAndSync();
    }
    expect(reports(harness)).toHaveLength(1);
    clock.advance(MINUTE);
    await refreshAndSync();
    expect(reports(harness)).toHaveLength(2);

    // Ein anderes Gerät war eben dort: Seine Meldung zählt genauso.
    clock.advance(14 * MINUTE);
    const [last] = reports(harness).slice(-1);
    server.act({ type: "printer.report", printer_id: printerId, boot_id: pi.bootId, status: last?.status, host: last?.host });
    await core.sync.now();
    clock.advance(14 * MINUTE);
    await refreshAndSync();
    expect(reports(harness)).toHaveLength(2);
    clock.advance(MINUTE);
    await refreshAndSync();
    expect(reports(harness)).toHaveLength(3);
  });

  it("geht sofort hinaus, wenn sich der Zustand oder der Lauf des Druckdienstes geändert hat", async () => {
    const harness = await withPi();
    const { core, pi, clock } = harness;
    await core.printers.refresh();
    await core.sync.now();
    pi.setStatus("brother", { ready: false, media_detected: false, errors: ["no_media"] });
    clock.advance(MINUTE);
    await core.printers.refresh();
    expect(await waitingCommands(harness)).toMatchObject([{ type: "printer.report", status: { errors: ["no_media"] } }]);
    await core.sync.now();
    pi.restart();
    clock.advance(MINUTE);
    await core.printers.refresh();
    expect(await waitingCommands(harness)).toMatchObject([{ type: "printer.report", boot_id: pi.bootId }]);
  });

  it("geht sofort hinaus, wenn eine andere Version bekannt ist: So verschwindet die veraltete mit der ersten Sichtung", async () => {
    const harness = await withPi();
    const { core, server, network, clock, printerId } = harness;
    const pairing = await core.printers.pair({ origin: "http://192.168.1.10:8010", printer_id: printerId });
    const token = server.completePairing(pairing.id, { version: "0.7.1" }).direct?.token;
    const pi = new FakePrintService({ now: clock.now, token, version: "0.7.1" });
    network.attach("https://192.168.1.20:8443", pi);
    await core.sync.now();
    await core.printers.refresh();
    await core.sync.now();
    expect(reports(harness)).toHaveLength(1);
    expect(value(core.data.printerStatus)[0]?.version).toBe("0.7.1");

    // Der Pi ist ohne neues Koppeln aktualisiert; an Zustand und Lauf ist sonst nichts anders.
    pi.version = "0.8.0";
    clock.advance(MINUTE);
    await core.printers.refresh();
    await core.sync.now();
    expect(reports(harness)).toHaveLength(2);
    expect(value(core.data.printerStatus)[0]?.version).toBe("0.8.0");
  });

  it("nennt nie „beschäftigt“, weder nach dem Drucken noch nach „Verbindung prüfen“: Es bliebe bei allen stehen", async () => {
    const harness = await withPi();
    const { core, pi, clock, printerId } = harness;
    await core.printers.refresh();
    await core.sync.now();
    pi.setStatus("brother", { ready: false, media_detected: null, errors: ["busy"] });
    for (const contact of [() => core.printers.refresh(), () => core.printers.probe(printerId), () => core.printers.network(printerId, { power: "low" })]) {
      clock.advance(HOUR);
      await contact();
      expect(contactOf(core)).toMatchObject({ state: "ready", checked_at: clock.now().toISOString() });
    }
    await core.stock.store({ product: { kind: "new", name: "Reis" }, zone_id: firstZoneId(core), best_before: null, count: 1, labels: true });
    expect((await core.print.flush()).delivered).toBe(1);
    expect((await waitingCommands(harness)).map((command) => command.type)).not.toContain("printer.report");
    await core.sync.now();
    expect(reports(harness)).toHaveLength(1);
    expect(value(core.data.printerStatus)[0]?.status?.errors).toEqual([]);

    // Was danach nicht stimmt, geht hinaus wie sonst.
    pi.setStatus("brother", { ready: false, media_detected: false, errors: ["no_media"] });
    clock.advance(MINUTE);
    await core.printers.refresh();
    expect(await waitingCommands(harness)).toMatchObject([{ type: "printer.report", status: { errors: ["no_media"] } }]);
  });

  it("geht beim Umschalten des WLANs wie beim Zustellen nur nach einer Minute oder einer Änderung hinaus", async () => {
    const harness = await withPi();
    const { core, clock, printerId } = harness;
    await core.printers.probe(printerId);
    await core.sync.now();
    await core.printers.network(printerId, { power: "low" });
    expect(await waitingCommands(harness)).toEqual([]);
    clock.advance(MINUTE);
    await core.printers.network(printerId, { power: "normal" });
    expect(await waitingCommands(harness)).toMatchObject([{ type: "printer.report" }]);
  });
});

describe("Anlässe", () => {
  /** Zeitgeber von Hand. Abgleich, Zustellen und leise Nachfrage teilen sie sich; `fire` führt alle mit dieser Wartezeit aus. */
  function manualTimers() {
    const pending = new Map<number, { delay: number; callback: () => void }>();
    let next = 1;
    const timers: SchedulerTimers = {
      set(callback, delayMs) {
        const handle = next;
        next += 1;
        pending.set(handle, { delay: delayMs, callback });
        return handle;
      },
      clear: (handle) => pending.delete(handle as number),
    };
    const waiting = (delay: number) => [...pending].filter(([, entry]) => entry.delay === delay);
    return {
      timers,
      delays: () => [...pending.values()].map((entry) => entry.delay),
      /** Kennung des Zeitgebers mit dieser Wartezeit; eine andere heißt: Dazwischen lief eine Runde. */
      handle: (delay: number) => waiting(delay)[0]?.[0] ?? null,
      fire(delay: number) {
        const due = waiting(delay);
        expect(due, `Zeitgeber mit ${delay} ms`).not.toHaveLength(0);
        for (const [handle, entry] of due) {
          pending.delete(handle);
          entry.callback();
        }
      },
    };
  }

  /** Die App nach dem Öffnen: ein Kern auf derselben Datenbank, der von selbst abgleicht und nachfragt. */
  async function open(harness: Harness, options: CoreOptions = {}) {
    const manual = manualTimers();
    const core = await harness.another({ autoSync: true, timers: manual.timers, ...options });
    return {
      core,
      manual,
      /** Wartet, bis keine Runde mehr läuft und der nächste Takt (oder diese Wiederholung) vorgemerkt ist. */
      idle: (delay = LOOK_INTERVAL_MS) => vi.waitFor(() => expect(manual.delays()).toContain(delay)),
    };
  }

  function setHidden(hidden: boolean): void {
    vi.spyOn(document, "visibilityState", "get").mockReturnValue(hidden ? "hidden" : "visible");
    document.dispatchEvent(new Event("visibilitychange"));
  }

  it("sind der Start und das Sichtbarwerden; im Hintergrund endet der Takt", async () => {
    const harness = await withPi();
    const { core, manual, idle } = await open(harness);
    await idle();
    expect(contactOf(core).state).toBe("ready");
    expect(asked(harness)).toEqual([HTTPS]);

    setHidden(true);
    expect(manual.delays()).not.toContain(LOOK_INTERVAL_MS);
    harness.clock.advance(MINUTE);
    setHidden(false);
    await idle();
    expect(asked(harness)).toEqual([HTTPS, HTTPS]);
  });

  it("ist eine geänderte Erlaubnis", async () => {
    let permission: PermissionReading = "prompt";
    let changed: () => void = () => undefined;
    const harness = await withPi();
    const { core, idle } = await open(harness, {
      permissions: async () => permission,
      watchPermissions: (onChange) => {
        changed = onChange;
        return () => undefined;
      },
    });
    await idle();
    expect(asked(harness)).toEqual([]);
    permission = "granted";
    changed();
    await vi.waitFor(() => expect(contactOf(core).state).toBe("ready"));
  });

  it("ist der Wechsel, ob der Server erreichbar ist, aber nicht der erste Kontakt", async () => {
    const harness = await withPi();
    leave(harness);
    const { core, idle } = await open(harness);
    await vi.waitFor(() => expect(value(core.sync.status).online).toBe(true));
    await idle();
    // Eine Runde vom Start: beide Adressen.
    expect(asked(harness)).toHaveLength(2);

    harness.network.offline = true;
    window.dispatchEvent(new Event("offline"));
    await vi.waitFor(() => expect(asked(harness)).toHaveLength(4));
    await idle();

    harness.network.offline = false;
    await core.sync.now();
    await vi.waitFor(() => expect(asked(harness)).toHaveLength(6));
  });

  it("machen eine frische Antwort hinfällig: Fällt der Server weg, kann das Gerät in einem anderen WLAN sein", async () => {
    const harness = await withPi();
    const { core, idle } = await open(harness);
    await vi.waitFor(() => expect(value(core.sync.status).online).toBe(true));
    await idle();
    expect(contactOf(core).state).toBe("ready");

    harness.clock.advance(10_000);
    leave(harness);
    harness.network.offline = true;
    window.dispatchEvent(new Event("offline"));
    await vi.waitFor(() => expect(contactOf(core).state).toBe("unreachable"));

    // Und umgekehrt: Der Server ist wieder da, der Pi auch.
    harness.https.reachable = true;
    harness.network.offline = false;
    await core.sync.now();
    await vi.waitFor(() => expect(contactOf(core).state).toBe("ready"));
  });

  it("machen eine frische Antwort auch beim Zurückkehren in die App hinfällig, wenn der Server vorher wie nachher fehlt", async () => {
    const harness = await withPi();
    harness.network.offline = true;
    const { core, idle } = await open(harness);
    await vi.waitFor(() => expect(value(core.sync.status).online).toBe(false));
    await idle();
    expect(contactOf(core).state).toBe("ready");

    // Aus dem WLAN des Pi ins Mobilfunknetz.
    setHidden(true);
    harness.clock.advance(10_000);
    leave(harness);
    setHidden(false);
    await vi.waitFor(() => expect(contactOf(core).state).toBe("unreachable"));
  });

  it("ist ein Drucker, der neu ist oder über andere Angaben erreichbar wird, nicht ein neuer Name", async () => {
    const harness = await withPi();
    const { core, manual, idle } = await open(harness);
    await idle();
    harness.clock.advance(MINUTE);

    const before = manual.handle(LOOK_INTERVAL_MS);
    await core.printers.update(harness.printerId, { name: "Pi im Keller" });
    expect(manual.handle(LOOK_INTERVAL_MS)).toBe(before);

    harness.network.attempts.length = 0;
    await core.printers.update(harness.printerId, { direct: { urls: [HTTP], token: harness.pi.token, printer: null } });
    await vi.waitFor(() => expect(asked(harness)).toEqual([HTTP]));
    await idle();

    const kitchen = new FakePrintService({ now: harness.clock.now });
    harness.network.attach("https://192.168.1.21:8443", kitchen);
    harness.server.act({
      type: "printer.create",
      printer_id: "30000000-0000-4000-8000-000000000009",
      name: "Küche",
      connection: "direct",
      direct: { urls: ["https://192.168.1.21:8443"], token: kitchen.token, printer: null },
    });
    await core.sync.now();
    await vi.waitFor(() => expect(asked(harness)).toEqual([HTTP, "https://192.168.1.21:8443"]));
  });

  it("ist die Anmeldung: Mit dem ersten Abgleich kommen die Drucker", async () => {
    const harness = await start({ core: { autoSync: true, timers: manualTimers().timers, permissions: async () => "granted" } });
    const pi = new FakePrintService({ now: harness.clock.now });
    harness.network.attach(HTTPS, pi);
    harness.server.act({ type: "printer.create", printer_id: "30000000-0000-4000-8000-000000000009", name: "Pi", connection: "direct", direct: { urls: [HTTPS], token: pi.token, printer: null } });
    await harness.core.session.login("stowly", "Handy");
    await vi.waitFor(() => expect(contactOf(harness.core).state).toBe("ready"));
  });

  it("führen nach einem Fehlschlag zu Wiederholungen, wenn das Gerät den Drucker in den letzten 7 Tagen erreicht hat", async () => {
    const harness = await withPi();
    await harness.core.printers.refresh();
    await harness.core.sync.now();
    leave(harness);
    harness.clock.advance(7 * DAY - MINUTE);
    harness.network.attempts.length = 0;
    const { core, manual, idle } = await open(harness);
    await idle(5_000);
    expect(asked(harness)).toHaveLength(2);
    manual.fire(5_000);
    await vi.waitFor(() => expect(asked(harness)).toHaveLength(4));
    // 15 Sekunden wartet auch die Prüfung des Abgleichs, ob der Server da ist: Es sind zwei Zeitgeber.
    await vi.waitFor(() => expect(manual.delays().filter((delay) => delay === 15_000)).toHaveLength(2));
    harness.https.reachable = true;
    manual.fire(15_000);
    await idle();
    expect(contactOf(core).state).toBe("ready");
  });

  it("wiederholen nicht, wo der Pi nie oder lange nicht zu erreichen war; auch der Takt fragt dort nicht", async () => {
    const harness = await withPi();
    await harness.core.printers.refresh();
    await harness.core.sync.now();
    leave(harness);
    harness.clock.advance(7 * DAY);
    harness.network.attempts.length = 0;
    const { core, manual, idle } = await open(harness);
    await idle();
    expect(manual.delays()).not.toContain(5_000);
    expect(contactOf(core).state).toBe("unreachable");
    expect(asked(harness)).toHaveLength(2);

    const before = manual.handle(LOOK_INTERVAL_MS);
    manual.fire(LOOK_INTERVAL_MS);
    await vi.waitFor(() => expect(manual.handle(LOOK_INTERVAL_MS)).not.toBe(before));
    await idle();
    expect(asked(harness)).toHaveLength(2);
  });

  it("braucht der Takt nicht: Er fragt einen Drucker, den das Gerät kürzlich erreicht hat, und meldet ohne eigenen Abgleich", async () => {
    const harness = await withPi();
    const { core, manual, idle } = await open(harness);
    await idle();
    // Die erste Sichtung ist neu: Sie geht bald hinaus.
    expect(manual.delays()).toContain(2_000);
    manual.fire(2_000);
    await vi.waitFor(() => expect(reports(harness)).toHaveLength(1));
    await vi.waitFor(() => expect(value(core.sync.status).phase).toBe("idle"));

    harness.clock.advance(15 * MINUTE);
    manual.fire(LOOK_INTERVAL_MS);
    await vi.waitFor(() => expect(asked(harness)).toHaveLength(2));
    await idle();
    // Unverändert, aber alt genug: Die Meldung wartet auf den nächsten Abgleich und stößt keinen an.
    expect(await waitingCommands(harness)).toMatchObject([{ type: "printer.report" }]);
    expect(manual.delays()).not.toContain(2_000);
  });

  it("gibt es ohne selbsttätigen Betrieb nicht: dann fragt nur `refresh()`", async () => {
    const manual = manualTimers();
    const harness = await withPi({ timers: manual.timers });
    const { core } = harness;
    setHidden(true);
    setHidden(false);
    await core.sync.now();
    expect(asked(harness)).toEqual([]);
    leave(harness);
    await core.printers.refresh();
    expect(asked(harness)).toEqual([HTTPS, HTTP]);
    expect(manual.delays()).toEqual([]);
  });
});
