/**
 * Rückrufe Ende zu Ende (seit 0.9.0; docs/integrationen.md, Abschnitt 15): der echte Server mit seinem Zeitplan und der
 * echte Kern auf zwei Geräten.
 *
 * - Eine Packung im Bestand löst den ersten Abruf der Liste aus. Danach nennt jeder Abgleich jedem Gerät, zu welchen
 *   Packungen eine Meldung passt, auch zu später eingelagerten, ohne neuen Abruf.
 * - Ausblenden und wieder zeigen gilt für alle Geräte und geht ohne Verbindung. Ändert das Portal die Meldung, ist der
 *   Hinweis wieder da.
 * - Die Zahlen für Home Assistant und andere Programme zählen die Packungen mit offenem Hinweis.
 * - Der Server fragt höchstens einmal am Tag und immer gleich: Nichts an der Anfrage hängt vom Bestand ab.
 * - Fällt das Portal aus oder liefert es etwas anderes, bleiben die Hinweise stehen, und der Abgleich gelingt.
 * - Mit dem Schalter aus und ohne Adresse eines Portals fragt der Server nicht.
 *
 * Das echte Portal wird nie angesprochen: Der Server lädt die Liste von einer Nachbildung unter 127.0.0.1
 * (support/portal.ts). Ob das Portal so antwortet wie sie, zeigt dieser Test deshalb nicht.
 *
 * Kein Test wartet darauf, dass Zeit vergeht: `wake` lässt den Zeitplan gleich prüfen, was fällig ist, und nach
 * `makeDue` ist es der nächste Abruf.
 */
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { dismissedRecalls, NO_RECALLS, openRecalls, type HaSummary, type ProductRef, type ReadExpiring, type RecallLevel, type RecallMatch, type RecallState } from "@/contract";
import { generateKeyPair } from "@/features/backup/keys";

import { dayIn, zoneAt } from "./support/calendar";
import { firstZone, freshBarcode } from "./support/data";
import { disposeDevices, PASSWORD, signedIn, until, value, type Device } from "./support/device";
import { FakePortal, reportUrl, type PortalReport } from "./support/portal";
import { pythonPath, startServer, type ServerHandle } from "./support/server";

/**
 * Am Server ist es Abend, und die Uhrzeit des täglichen Abrufs (ab 17 Uhr, über zwei Stunden verteilt) ist vorbei:
 * Bleibt ein zweiter aus, dann nur, weil heute schon einer war.
 */
const TIMEZONE = zoneAt(20);
/** Die eine Adresse, die der Server beim Portal abruft. */
const FEED = "/___LMW-Redaktion/RSSNewsfeed/Functions/RssFeeds/rssnewsfeed_Alle_DE.xml?nn=314268&type=lebensmittel";
/** Der Zeitpunkt des letzten Abrufs nach `makeDue`. */
const LONG_AGO = "2026-01-01T12:00:00.000Z";

const BEST_BEFORE = "2030-03-14";
const BARCODE = freshBarcode();
const FLAKES: ProductRef = { kind: "new", name: "Haferflocken", brand: "Musterhof", quantity: "500 g", barcodes: [BARCODE] };
const CHEESE: ProductRef = { kind: "new", name: "Bergkäse am Stück", brand: "Beispielkost" };

/** Nennt Barcode und MHD der Haferflocken: „Rückruf“. */
const FLAKES_REPORT: PortalReport = {
  number: 1,
  title: "Musterhof Haferflocken",
  published: "2026-12-01T10:00:00Z",
  reason: "Metallspäne",
  manufacturer: "Musterhof GmbH, Musterstadt",
  product: `Haferflocken zart, 500 g, EAN ${BARCODE}`,
  bestBefore: "14.03.2030",
  lots: "L 4711",
};
/** Nennt Marke, Namen und MHD des Käses, aber keinen Barcode: „Rückruf prüfen“. */
const CHEESE_REPORT: PortalReport = { number: 2, title: "Beispielkost Bergkäse", published: "2026-12-02T10:00:00Z", reason: "Kunststoffteile", bestBefore: "14.03.2030" };

function recallsOf(device: Device): RecallState {
  const state = value(device.core.data.recalls);
  if (state === null) {
    throw new Error(`${device.name}: Der Server prüft keine Rückrufe.`);
  }
  return state;
}

/** Hinweise als Titel, Stufe und Packungen, in der Reihenfolge der App. */
type Shown = [title: string, level: RecallLevel, packageIds: string[]];

function short(matches: readonly RecallMatch[]): Shown[] {
  return matches.map(({ hit, packages }) => [hit.title, hit.level, packages.map((pkg) => pkg.id)]);
}

function openHints(device: Device): Shown[] {
  return short(openRecalls(recallsOf(device), value(device.core.data.packages)));
}

function dismissedHints(device: Device): Shown[] {
  return short(dismissedRecalls(recallsOf(device), value(device.core.data.packages)));
}

/** Der Schlüssel der Meldung mit diesem Titel. */
function keyOf(device: Device, title: string): string {
  const hit = recallsOf(device).hits.find((candidate) => candidate.title === title);
  if (!hit) {
    throw new Error(`${device.name} kennt keinen Hinweis auf „${title}“.`);
  }
  return hit.key;
}

/** Lagert Packungen eines neuen Produkts ein und liefert ihre Kennungen in der Reihenfolge der Hinweise. */
async function store(device: Device, product: ProductRef, bestBefore = BEST_BEFORE, count = 1): Promise<string[]> {
  const { packages } = await device.core.stock.store({ product, zone_id: firstZone(device).id, best_before: bestBefore, count, labels: false });
  return packages.map((pkg) => pkg.id).sort();
}

let wakes = 0;

/**
 * Der Zeitplan des Servers prüft gleich, was fällig ist. Von selbst tut er es jede Minute, dazu nach jeder Änderung an
 * der Sicherung. Die Uhrzeit allein richtet sie nicht ein.
 */
async function wake(device: Device): Promise<void> {
  wakes += 1;
  await device.core.serverConfig.update({ backup_time: `03:${String(wakes % 60).padStart(2, "0")}` });
}

/** Gleicht ab, bis der Server die Liste geladen hat, nach `makeDue` neu. */
async function untilFetched(device: Device): Promise<void> {
  await until(async () => {
    await device.sync();
    const { checked_at: checkedAt } = recallsOf(device);
    return checkedAt !== null && checkedAt !== LONG_AGO;
  }, "Der Server hat die Liste der Rückrufe geladen");
}

describe("mit einem Portal", () => {
  let portal: FakePortal;
  let server: ServerHandle;
  let kitchen: Device;
  let cellar: Device;

  beforeEach(async () => {
    portal = new FakePortal();
    portal.reports = [FLAKES_REPORT, CHEESE_REPORT];
    await portal.start();
    server = await startServer({ recallUrl: portal.url, env: { STOWLY_TIMEZONE: TIMEZONE } });
    kitchen = await signedIn(server.url, "Küche");
    cellar = await signedIn(server.url, "Keller");
  });

  afterEach(async () => {
    await disposeDevices();
    await server?.dispose();
    await portal?.close();
  });

  /** Als wäre der letzte Abruf Monate her und keiner gescheitert: Der nächste ist fällig. */
  function makeDue(): void {
    const script = [
      "import sqlite3, sys",
      "con = sqlite3.connect(sys.argv[1], timeout=10)",
      "found = con.execute(\"UPDATE job_runs SET last_date = ?, last_at = ?, last_error = NULL, last_error_at = NULL WHERE job = 'recalls'\", (sys.argv[2][:10], sys.argv[2]))",
      "con.commit()",
      "sys.exit(0 if found.rowcount == 1 else 'Der Server hat die Liste noch nie abgerufen.')",
    ].join("\n");
    const result = spawnSync(pythonPath(), ["-I", "-c", script, join(server.dataDir, "stowly.sqlite3"), LONG_AGO], { encoding: "utf8" });
    if (result.status !== 0) {
      throw new Error(`Der letzte Abruf ließ sich nicht zurückdatieren: ${result.stderr}`);
    }
  }

  /** Wartet, bis der Zeitplan geprüft hat, was fällig ist: Er legt dabei die erste Sicherung an. Geht einmal je Server. */
  async function untilLooked(device: Device): Promise<void> {
    await device.core.serverConfig.update({ backup_enabled: true, backup_time: "00:00", backup_recipients: [generateKeyPair().public], current_password: PASSWORD });
    await until(async () => (await device.core.integrations.load()).backup.files.length > 0, "Der Server hat eine Sicherung angelegt");
  }

  it("zeigt den Hinweis auf beiden Geräten und findet später Eingelagertes ohne neuen Abruf", async () => {
    // Ohne Packung im Bestand gibt es nichts zu vergleichen, also auch nichts zu laden.
    expect(portal.requests).toEqual([]);

    let answer = (): void => undefined;
    portal.hold = new Promise((resolve) => {
      answer = resolve;
    });
    const flakes = await store(kitchen, FLAKES);
    await kitchen.sync();
    await wake(kitchen);
    await until(() => portal.requests.length > 0, "Der Server fragt nach der Liste");
    // Der Abruf läuft noch: Der Abgleich wartet nicht auf ihn.
    await kitchen.sync();
    expect(recallsOf(kitchen)).toEqual(NO_RECALLS);
    answer();

    await untilFetched(kitchen);
    await cellar.sync();
    for (const device of [kitchen, cellar]) {
      expect(openHints(device)).toEqual([["Musterhof Haferflocken", "recall", flakes]]);
      expect(recallsOf(device)).toEqual({
        checked_at: expect.any(String),
        problem: null,
        reports: 27,
        compared: 27,
        hits: [
          {
            key: expect.stringMatching(/^[0-9a-f]{16}$/),
            level: "recall",
            basis: "barcode",
            title: "Musterhof Haferflocken",
            url: reportUrl(FLAKES_REPORT.number),
            date: dayIn(TIMEZONE, FLAKES_REPORT.published),
            reason: "Metallspäne",
            manufacturer: "Musterhof GmbH, Musterstadt",
            best_before: "14.03.2030",
            lots: "L 4711",
            package_ids: flakes,
            dismissed_ids: [],
          },
        ],
        more: 0,
      });
    }

    const cheese = await store(cellar, CHEESE);
    // Dieselbe Marke, wieder Bergkäse, aber ein anderes MHD: nicht gemeint.
    await store(cellar, { kind: "new", name: "Bergkäse gerieben", brand: "Beispielkost" }, "2030-04-14");
    await cellar.sync();
    await kitchen.sync();
    for (const device of [cellar, kitchen]) {
      expect(openHints(device)).toEqual([
        ["Musterhof Haferflocken", "recall", flakes],
        ["Beispielkost Bergkäse", "check", cheese],
      ]);
    }
    expect(portal.requests).toHaveLength(1);
  });

  it("fragt höchstens einmal am Tag und verrät dem Portal nichts vom Bestand", async () => {
    await store(kitchen, FLAKES);
    await store(cellar, CHEESE);
    await cellar.sync();
    await kitchen.sync();
    await wake(kitchen);
    await untilFetched(kitchen);
    // Ein zweites Mal heute nicht, auch wenn der Zeitplan wieder prüft.
    await untilLooked(kitchen);
    expect(portal.requests).toHaveLength(1);
    // Erst nach langer Zeit wieder: genau dieselbe Anfrage, ohne das Cookie aus der ersten Antwort.
    makeDue();
    await wake(kitchen);
    await untilFetched(kitchen);

    const { version } = (await (await fetch(`${server.url}/api/health`)).json()) as { version: string };
    const request = {
      method: "GET",
      path: FEED,
      headers: {
        host: new URL(portal.url).host,
        accept: "application/rss+xml, application/xml, text/xml",
        // Welche Verfahren es sind, hängt nur davon ab, was am Server installiert ist.
        "accept-encoding": expect.stringMatching(/^[a-z]+(, [a-z]+)*$/),
        connection: "keep-alive",
        "user-agent": `Stowly/${version}`,
      },
      body: "",
    };
    expect(portal.requests).toEqual([request, request]);
  });

  it("blendet einen Hinweis ohne Verbindung aus, dann auf allen Geräten, und zeigt ihn nach einer Änderung der Meldung wieder", async () => {
    const flakes = await store(kitchen, FLAKES);
    await kitchen.sync();
    await wake(kitchen);
    await untilFetched(kitchen);
    await cellar.sync();
    const shown: Shown[] = [["Musterhof Haferflocken", "recall", flakes]];
    const key = keyOf(kitchen, "Musterhof Haferflocken");

    kitchen.net.online = false;
    await kitchen.core.recalls.dismiss(key, flakes, true);
    await kitchen.reload();
    expect(openHints(kitchen)).toEqual([]);
    expect(dismissedHints(kitchen)).toEqual(shown);
    // Das andere Gerät weiß noch nichts davon.
    await cellar.sync();
    expect(openHints(cellar)).toEqual(shown);

    kitchen.net.online = true;
    await kitchen.sync();
    await cellar.sync();
    for (const device of [kitchen, cellar]) {
      expect(openHints(device)).toEqual([]);
      expect(dismissedHints(device)).toEqual(shown);
    }

    // „Wieder zeigen“, am anderen Gerät.
    await cellar.core.recalls.dismiss(key, flakes, false);
    await cellar.sync();
    await kitchen.sync();
    for (const device of [kitchen, cellar]) {
      expect(openHints(device)).toEqual(shown);
      expect(dismissedHints(device)).toEqual([]);
    }

    // Ausgeblendet ist nur die Meldung, wie sie dasteht. Ändert das Portal sie, ist sie neu.
    await cellar.core.recalls.dismiss(key, flakes, true);
    await cellar.sync();
    portal.reports = [{ ...FLAKES_REPORT, published: "2026-12-05T10:00:00Z" }];
    makeDue();
    await wake(cellar);
    await untilFetched(cellar);
    await kitchen.sync();
    for (const device of [kitchen, cellar]) {
      expect(openHints(device)).toEqual(shown);
      expect(dismissedHints(device)).toEqual([]);
      expect(keyOf(device, "Musterhof Haferflocken")).not.toBe(key);
    }
  });

  it("zählt für andere Programme die Packungen mit offenem Hinweis; mit der letzten entnommenen ist er fort", async () => {
    const sensorToken = await kitchen.core.haConfig.createSensorToken();
    const { secret } = await kitchen.core.readTokens.create({ name: "Homepage", kind: "api" });
    const recalled = async (path: string, token: string): Promise<number | undefined> => {
      const response = await fetch(`${server.url}${path}`, { headers: { authorization: `Bearer ${token}` } });
      expect(response.status).toBe(200);
      return ((await response.json()) as HaSummary | ReadExpiring).recalled;
    };
    const counts = async () => [await recalled("/api/ha/summary", sensorToken), await recalled("/api/read/v1/expiring", secret)];

    // Zwei Meldungen zu denselben Haferflocken: Gezählt werden Packungen, nicht Hinweise.
    portal.reports = [FLAKES_REPORT, { ...FLAKES_REPORT, number: 3, product: "Haferflocken zart" }, CHEESE_REPORT];
    const [first = "", second = ""] = await store(kitchen, FLAKES, BEST_BEFORE, 2);
    const cheese = await store(kitchen, CHEESE);
    await kitchen.sync();
    await wake(kitchen);
    await untilFetched(kitchen);
    expect(await counts()).toEqual([3, 3]);

    await kitchen.core.recalls.dismiss(keyOf(kitchen, "Beispielkost Bergkäse"), cheese, true);
    await kitchen.sync();
    expect(await counts()).toEqual([2, 2]);

    // Entnommen: am eigenen Gerät sofort fort, bei den anderen mit dem nächsten Abgleich.
    await kitchen.core.stock.remove([first], "consumed");
    expect(openHints(kitchen)).toEqual([
      ["Musterhof Haferflocken", "recall", [second]],
      ["Musterhof Haferflocken", "check", [second]],
    ]);
    await kitchen.sync();
    expect(await counts()).toEqual([1, 1]);

    await kitchen.core.stock.remove([second], "discarded");
    expect(openHints(kitchen)).toEqual([]);
    await kitchen.sync();
    await cellar.sync();
    expect(openHints(cellar)).toEqual([]);
    expect(await counts()).toEqual([0, 0]);
  });

  it("fragt und zeigt nichts, solange der Schalter aus ist, und danach wieder", async () => {
    const flakes = await store(kitchen, FLAKES);
    await kitchen.sync();
    await wake(kitchen);
    await untilFetched(kitchen);
    await cellar.sync();
    const list = join(server.dataDir, "recalls", "feed.xml");
    expect(existsSync(list)).toBe(true);

    await kitchen.core.settings.update({ recalls_enabled: false });
    // Am eigenen Gerät gilt der Schalter sofort.
    expect(recallsOf(kitchen)).toEqual(NO_RECALLS);
    await kitchen.sync();
    await cellar.sync();
    expect(recallsOf(cellar)).toEqual(NO_RECALLS);
    // Auch die gespeicherte Liste verschwindet, und ein fälliger Abruf bleibt aus.
    makeDue();
    await wake(kitchen);
    await until(() => !existsSync(list), "Der Server hat die Liste gelöscht");
    await untilLooked(kitchen);
    expect(portal.requests).toHaveLength(1);

    await cellar.core.settings.update({ recalls_enabled: true });
    await cellar.sync();
    await wake(cellar);
    await untilFetched(cellar);
    await kitchen.sync();
    for (const device of [kitchen, cellar]) {
      expect(openHints(device)).toEqual([["Musterhof Haferflocken", "recall", flakes]]);
    }
    expect(portal.requests).toHaveLength(2);
  });

  it("behält die Hinweise, wenn das Portal etwas anderes liefert oder ausfällt", async () => {
    const flakes = await store(kitchen, FLAKES);
    await kitchen.sync();
    await wake(kitchen);
    await untilFetched(kitchen);
    const before = recallsOf(kitchen);
    expect(openHints(kitchen)).toEqual([["Musterhof Haferflocken", "recall", flakes]]);

    /** Der nächste Abruf scheitert so; jeder Abgleich dabei gelingt (`Device.sync`). */
    const expectProblem = async (problem: RecallState["problem"]): Promise<void> => {
      makeDue();
      await wake(kitchen);
      await until(async () => {
        await kitchen.sync();
        return recallsOf(kitchen).problem === problem;
      }, `Der Server meldet, dass er nicht prüfen kann (${String(problem)})`);
      await cellar.sync();
      for (const device of [kitchen, cellar]) {
        expect(recallsOf(device)).toEqual({ ...before, checked_at: LONG_AGO, problem });
        expect(openHints(device)).toEqual([["Musterhof Haferflocken", "recall", flakes]]);
      }
    };

    // Drei Meldungen, und die gesuchte fehlt: Das ist nicht die ganze Liste.
    const { others } = portal;
    portal.reports = [];
    portal.others = others.slice(0, 3);
    await expectProblem("format");
    portal.status = 503;
    await expectProblem("unreachable");

    // Das Portal ist wieder da, und inzwischen steht die Meldung nicht mehr in der Liste.
    portal.status = 200;
    portal.others = others;
    makeDue();
    await wake(kitchen);
    await untilFetched(kitchen);
    expect(recallsOf(kitchen)).toMatchObject({ problem: null, reports: 25, hits: [] });
  });
});

describe("ohne Portal", () => {
  afterEach(disposeDevices);

  it("prüft der Server keine Rückrufe und hat keinen Stand", async () => {
    const server = await startServer();
    try {
      const device = await signedIn(server.url, "Küche");
      await store(device, FLAKES);
      await device.sync();
      expect(device.net.lastSync.response).toMatchObject({ recalls: null });
      expect(value(device.core.data.recalls)).toBeNull();
    } finally {
      await server.dispose();
    }
  });

  it("nimmt der Test für die Rückrufe nur einen Ersatz auf diesem Rechner", async () => {
    await expect(startServer({ recallUrl: "http://192.168.1.10:8080" })).rejects.toThrow("nur mit einem Ersatz unter http://127.0.0.1");
  });
});
