/**
 * Hinweise auf Rückrufe im echten Kern, gegen die Nachbildung des Servers (docs/integrationen.md, Abschnitt 15;
 * docs/sync-protokoll.md 6.4 und 6.6): Die Antwort des Abgleichs nennt sie, der Kern merkt sie sich, und „Nicht
 * betroffen“ (`recall.dismiss`) und der Schalter gelten sofort, auch offline.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { NO_RECALLS, type RecallHit, type RecallState } from "@/contract";

import { StowlyDb } from "./db";
import { FAKE_RECALLS } from "./testing/fake-api";
import { commandsOf, disposeAll, expectCoreError, signedIn, value, waitingCommands, type Harness } from "./testing/harness";

afterEach(disposeAll);

const OATS = "a1b2c3d4e5f60718";
const TUNA = "0f1e2d3c4b5a6978";

function hit(key: string, packageIds: string[], changes: Partial<RecallHit> = {}): RecallHit {
  return {
    key,
    level: "check",
    basis: "name",
    title: "Beispielkost ruft Haferflocken zurück",
    url: "https://www.lebensmittelwarnung.de/DE/Meldungen/beispiel-haferflocken.html",
    date: "2026-11-12",
    reason: "Möglicher Fremdkörper",
    manufacturer: "Beispielkost GmbH, Musterstadt",
    best_before: null,
    lots: null,
    package_ids: packageIds,
    dismissed_ids: [],
    ...changes,
  };
}

const state = (...hits: RecallHit[]): RecallState => ({ ...FAKE_RECALLS, hits });

const recallsOf = (harness: Pick<Harness, "core">) => value(harness.core.data.recalls);
/** Die ausgeblendeten Packungen des ersten Hinweises. */
const dismissedOf = (harness: Pick<Harness, "core">) => recallsOf(harness)?.hits[0]?.dismissed_ids;

/** Ein angemeldetes Gerät, das schon einen Hinweis zu zwei Packungen und einen zu einer kennt. */
async function withRecalls(): Promise<Harness> {
  const harness = await signedIn();
  harness.server.recalls = state(hit(OATS, ["A0001", "A0002"]), hit(TUNA, ["B0001"], { level: "recall", basis: "barcode" }));
  await harness.core.sync.now();
  return harness;
}

describe("Stand vom Server", () => {
  it("kommt mit dem Abgleich, überlebt den Neustart ohne Netz und ist nach dem Abmelden fort", async () => {
    const harness = await withRecalls();
    expect(recallsOf(harness)).toEqual(harness.server.recalls);

    harness.network.offline = true;
    const reloaded = await harness.another();
    expect(value(reloaded.data.recalls)).toEqual(harness.server.recalls);

    await harness.core.session.logout();
    expect(recallsOf(harness)).toBeNull();
  });

  it("ist null, sobald der Server keine Quelle hat oder das Feld nicht kennt, und nicht der gemerkte Stand", async () => {
    const harness = await withRecalls();
    const { core, server } = harness;
    const gone: (() => void)[] = [
      () => (server.recalls = null),
      // Auf eine frühere Version zurückgegangen: Das Feld fehlt in der Antwort.
      () => (server.serverVersion = "0.8.0"),
    ];
    for (const change of gone) {
      server.recalls = state(hit(OATS, ["A0001"]));
      await core.sync.now();
      expect(recallsOf(harness)?.hits).toHaveLength(1);
      change();
      await core.sync.now();
      expect(recallsOf(harness), String(change)).toBeNull();
      expect(value((await harness.another()).data.recalls)).toBeNull();
    }
  });

  it("ist null, wenn der Eintrag nicht wie ein Stand aussieht; der Rest der Antwort gilt trotzdem", async () => {
    const harness = await signedIn();
    const { core, server } = harness;
    const good = hit(OATS, ["A0001"]);
    const wrong: unknown[] = [
      "viele",
      7,
      [],
      {},
      { ...FAKE_RECALLS, hits: null },
      { ...FAKE_RECALLS, checked_at: 5 },
      { ...FAKE_RECALLS, problem: "offline" },
      { ...FAKE_RECALLS, more: -1 },
      { ...FAKE_RECALLS, hits: [good, null] },
      { ...FAKE_RECALLS, hits: [{ ...good, level: "info" }] },
      { ...FAKE_RECALLS, hits: [{ ...good, basis: undefined }] },
      { ...FAKE_RECALLS, hits: [{ ...good, title: null }] },
      { ...FAKE_RECALLS, hits: [{ ...good, lots: 3 }] },
      { ...FAKE_RECALLS, hits: [{ ...good, package_ids: "A0001" }] },
      { ...FAKE_RECALLS, hits: [{ ...good, dismissed_ids: [1] }] },
    ];
    for (const [index, recalls] of wrong.entries()) {
      const label = JSON.stringify(recalls);
      server.recalls = state(good);
      await core.sync.now();
      expect(recallsOf(harness)?.hits).toEqual([good]);
      server.recalls = recalls as RecallState;
      server.putSettings({ warn_days: index + 1 });
      await core.sync.now();
      expect(recallsOf(harness), label).toBeNull();
      expect(value(core.data.settings).warn_days, label).toBe(index + 1);
      expect(value(core.sync.status), label).toMatchObject({ phase: "idle", last_error: null });
    }
  });

  it("kommt aus der letzten Seite einer Antwort", async () => {
    const harness = await signedIn({ server: { maxChanges: 3 } });
    const { core, server, network } = harness;
    const zone = [...server.data.zones.keys()][0] ?? "";
    const product = "20000000-0000-4000-8000-000000000001";
    server.act({ type: "product.create", product_id: product, name: "Haferflocken" });
    for (const id of ["A0001", "A0002", "A0003", "A0004", "A0005"]) {
      server.act({ type: "package.create", package_id: id, product_id: product, zone_id: zone });
    }
    const pages = [state(hit(OATS, ["A0001"])), state(hit(OATS, ["A0001", "A0002"]))];
    network.beforeRequest = (call) => {
      if (call.path === "/api/sync") {
        server.recalls = pages.shift() ?? null;
      }
    };
    await core.sync.now();
    expect(pages).toEqual([]);
    expect(recallsOf(harness)?.hits[0]?.package_ids).toEqual(["A0001", "A0002"]);
  });

  it("behält bei gleichem Inhalt dieselbe Referenz", async () => {
    const harness = await withRecalls();
    const { core, server } = harness;
    const before = core.data.recalls.get();
    const listener = vi.fn();
    core.data.recalls.subscribe(listener);
    await core.sync.now();
    // Auch, wenn sich sonst etwas ändert, und in einem neuen Abzug.
    server.putSettings({ warn_days: 9 });
    await core.sync.now();
    server.newDataset();
    await core.sync.now();
    expect(core.data.recalls.get()).toBe(before);
    expect(listener).not.toHaveBeenCalled();

    server.recalls = { ...state(...(server.recalls?.hits ?? [])), checked_at: "2026-11-13T18:00:00.000Z" };
    await core.sync.now();
    expect(core.data.recalls.get()?.checked_at).toBe("2026-11-13T18:00:00.000Z");
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("ist null, wenn der gespeicherte Stand das Feld noch nicht hat oder nicht lesbar ist", async () => {
    const harness = await withRecalls();
    const db = new StowlyDb(harness.dbName);
    const stored = await db.readKv("sync");
    if (!stored) {
      throw new Error("Der Stand des Abgleichs fehlt.");
    }
    const { recalls: _recalls, ...before090 } = stored;
    await db.writeKv("sync", before090 as typeof stored);
    const old = await harness.another();
    expect(value(old.data.recalls)).toBeNull();
    expect(value(old.sync.status).last_synced_at).toBe(stored.last_synced_at);

    await db.writeKv("sync", { ...stored, recalls: { hits: "kaputt" } as never });
    db.close();
    expect(value((await harness.another()).data.recalls)).toBeNull();
  });
});

describe("Nicht betroffen (`recall.dismiss`)", () => {
  it("gilt offline sofort und nach dem Neustart, und der Server erfährt es mit dem Abgleich", async () => {
    const harness = await withRecalls();
    const { core, server, network } = harness;
    network.offline = true;
    await core.recalls.dismiss(OATS, ["A0002"], true);
    expect(dismissedOf(harness)).toEqual(["A0002"]);
    expect(value(core.sync.status).pending).toBe(1);

    const reloaded = await harness.another();
    expect(dismissedOf({ core: reloaded })).toEqual(["A0002"]);
    // Wieder zeigen, ebenfalls ohne Netz.
    await reloaded.recalls.dismiss(OATS, ["A0002"], false);
    expect(dismissedOf({ core: reloaded })).toEqual([]);
    await reloaded.recalls.dismiss(OATS, ["A0001", "A0002"], true);

    network.offline = false;
    await reloaded.sync.now();
    expect(commandsOf(server.syncRequests.at(-1))).toMatchObject([
      { type: "recall.dismiss", key: OATS, package_ids: ["A0002"], dismissed: true },
      { type: "recall.dismiss", key: OATS, package_ids: ["A0002"], dismissed: false },
      { type: "recall.dismiss", key: OATS, package_ids: ["A0001", "A0002"], dismissed: true },
    ]);
    expect(server.recalls?.hits.map((entry) => entry.dismissed_ids)).toEqual([["A0001", "A0002"], []]);
    expect(dismissedOf({ core: reloaded })).toEqual(["A0001", "A0002"]);
    expect(value(reloaded.sync.status).pending).toBe(0);
    expect(value(reloaded.sync.problems)).toEqual([]);
  });

  it("bleibt gültig, wenn während des Wartens ein Abgleich antwortet, der davon noch nichts weiß", async () => {
    const harness = await withRecalls();
    const { core, server, network } = harness;
    network.beforeResponse = async (call) => {
      if (call.path === "/api/sync") {
        network.beforeResponse = null;
        await core.recalls.dismiss(OATS, ["A0001"], true);
      }
    };
    server.recalls = { ...state(...(server.recalls?.hits ?? [])), reports: 234 };
    const before = server.syncRequests.length;
    const seen: unknown[] = [];
    core.data.recalls.subscribe(() => seen.push([recallsOf(harness)?.reports, dismissedOf(harness)]));
    await core.sync.now();
    // Erst der Tipp, dann die Antwort ohne ihn: Der neue Stand ist da, das Ausblenden steht noch aus und gilt trotzdem.
    expect(seen).toEqual([
      [233, ["A0001"]],
      [234, ["A0001"]],
    ]);
    // Die zweite Runde desselben Laufs hat es nachgereicht, und die Antwort darauf ändert nichts mehr.
    expect(server.syncRequests.slice(before).map((request) => commandsOf(request).map((command) => command.type))).toEqual([[], ["recall.dismiss"]]);
    expect(server.recalls?.hits[0]?.dismissed_ids).toEqual(["A0001"]);
    expect(dismissedOf(harness)).toEqual(["A0001"]);
  });

  it("ist kein Fehler, wenn der Server die Meldung nicht mehr nennt", async () => {
    const harness = await withRecalls();
    const { core, server } = harness;
    await core.recalls.dismiss(OATS, ["A0001"], true);
    server.recalls = state(hit(TUNA, ["B0001"]));
    await core.sync.now();
    expect(value(core.sync.problems)).toEqual([]);
    expect(recallsOf(harness)?.hits).toEqual([hit(TUNA, ["B0001"])]);
  });

  it("schickt nur, was sich ändert, und sonst keinen Befehl", async () => {
    const harness = await withRecalls();
    const { core } = harness;
    await core.recalls.dismiss(OATS, ["A0001"], false);
    await core.recalls.dismiss(OATS, ["B0001"], true);
    await core.recalls.dismiss("1111111111111111", ["A0001"], true);
    expect(await waitingCommands(harness)).toEqual([]);

    await core.recalls.dismiss(OATS, ["A0001"], true);
    await core.recalls.dismiss(OATS, ["A0001"], true);
    await core.recalls.dismiss(OATS, ["A0002", "A0001", "A0002", "B0001"], true);
    expect(await waitingCommands(harness)).toMatchObject([
      { package_ids: ["A0001"], dismissed: true },
      { package_ids: ["A0002"], dismissed: true },
    ]);
  });

  it("weist falsche Angaben ab", async () => {
    const harness = await withRecalls();
    const { core } = harness;
    await expectCoreError(core.recalls.dismiss("kein-schluessel", ["A0001"], true), "invalid");
    await expectCoreError(core.recalls.dismiss(OATS, [], true), "invalid");
    await expectCoreError(core.recalls.dismiss(OATS, ["A0001", "zu lang"], true), "invalid");
    expect(await waitingCommands(harness)).toEqual([]);
  });

  it("nimmt ein älterer Server nicht an: Es steht in den Sync-Problemen, und Hinweise gibt es keine mehr", async () => {
    const harness = await withRecalls();
    const { core, server } = harness;
    await core.recalls.dismiss(OATS, ["A0001"], true);
    server.serverVersion = "0.8.0";
    await core.sync.now();
    expect(value(core.sync.problems)).toMatchObject([
      { status: "rejected", code: "invalid", message: "Der Befehl entspricht nicht dem Vertrag: unbekannte oder fehlende Art ('type').", command: { type: "recall.dismiss", key: OATS } },
    ]);
    expect(value(core.sync.status).pending).toBe(0);
    expect(recallsOf(harness)).toBeNull();
  });
});

describe("Schalter (`recalls_enabled`)", () => {
  it("leert den Stand sofort, auch offline und nach dem Neustart; wieder an kommt der letzte zurück", async () => {
    const harness = await withRecalls();
    const { core, server, network } = harness;
    const shown = recallsOf(harness);
    network.offline = true;
    await core.settings.update({ recalls_enabled: false });
    expect(recallsOf(harness)).toBe(NO_RECALLS);
    const reloaded = await harness.another();
    expect(value(reloaded.data.recalls)).toEqual(NO_RECALLS);
    expect(value(reloaded.data.settings).recalls_enabled).toBe(false);

    await core.settings.update({ recalls_enabled: true });
    expect(recallsOf(harness)).toBe(shown);

    // Mit dem Abgleich leert ihn der Server; ein anderes Gerät erfährt den Schalter von ihm.
    await core.settings.update({ recalls_enabled: false });
    network.offline = false;
    await core.sync.now();
    expect(server.data.settings?.recalls_enabled).toBe(false);
    expect(recallsOf(harness)).toEqual(NO_RECALLS);
    expect(value(core.sync.problems)).toEqual([]);
  });

  it("macht aus null keinen leeren Stand", async () => {
    const harness = await signedIn();
    harness.server.recalls = null;
    await harness.core.sync.now();
    await harness.core.settings.update({ recalls_enabled: false });
    expect(recallsOf(harness)).toBeNull();
  });

  it("springt zurück, wenn ihn ein Server vor 0.9.0 ablehnt", async () => {
    const harness = await signedIn();
    const { core, server } = harness;
    server.serverVersion = "0.8.0";
    await core.settings.update({ recalls_enabled: false });
    await core.sync.now();
    expect(value(core.sync.problems)).toMatchObject([
      { status: "rejected", code: "invalid", message: "Der Befehl entspricht nicht dem Vertrag: settings.update.changes.recalls_enabled (extra_forbidden)." },
    ]);
    expect(value(core.data.settings).recalls_enabled).toBe(true);
    // Die Schalter, die 0.8.0 schon hatte, nimmt er weiter an.
    await core.settings.update({ stats_enabled: false });
    await core.sync.now();
    expect(value(core.data.settings).stats_enabled).toBe(false);
    expect(value(core.sync.problems)).toHaveLength(1);
  });
});
