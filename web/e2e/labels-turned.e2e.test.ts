/**
 * Etiketten seit 0.8.0 Ende zu Ende (docs/plan-0.8.md, Teil 3; docs/etiketten.md, 3.4 und 4.1): Die
 * Gestaltung geht an den echten Server, der Abgleich bringt die erzeugten Vorlagen, und der echte
 * Druckdienst mit Bild-Treiber druckt sie.
 *
 * - **Gedreht** (`layout.turned`): Die Vorlagen haben Format 3 mit frei gewählter Drehung. Das Bild am
 *   Drucker hat die Maße des Papiers in Druckrichtung wie immer; gelesen steht das Etikett gegenüber der
 *   Lage, die das Papier vorgibt, um 90° gedreht, meist hochkant (Vorschau).
 * - **Übereinander** mit `split` und eigene Größen (`size_mm`, `module_px`) bleiben Format 2: Die druckt
 *   auch ein Druckdienst, der nur `[1, 2]` kennt.
 * - Ein **Druckdienst 0.7.1** (hier nachgestellt, support/oldprint.ts) meldet `template_schemas: [1, 2]`.
 *   Ein gedrehtes Etikett bleibt dort mit `outdated` ausstehend, und es geht nichts hinaus; ist die
 *   Gestaltung wieder Format 2, druckt er dasselbe Etikett.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import { LABEL_QR_MODULES, LABEL_QR_QUIET_MODULES, packageLabelData, type LabelDesign, type LabelLayout, type LabelQr, type LabelQrSide, type PrintJob } from "@/contract";

import { firstZone } from "./support/data";
import { disposeDevices, signedIn, until, value, type Device } from "./support/device";
import { startOldPrintService, type OldPrintService } from "./support/oldprint";
import { serverImageDir, startPrintService, type PrintServiceHandle } from "./support/print";
import { startServer, type ServerHandle } from "./support/server";

let server: ServerHandle;
let pi: PrintServiceHandle;
let old: OldPrintService;

beforeAll(async () => {
  [server, pi, old] = await Promise.all([startServer(), startPrintService(), startOldPrintService({ version: "0.7.1", templateSchemas: [1, 2], token: "e2e-druckdienst-071-0123" })]);
});

afterAll(async () => {
  await Promise.all([server?.dispose(), pi?.dispose(), old?.close()]);
});

afterEach(disposeDevices);

/** Breite und Höhe eines PNG (aus dem IHDR-Block). */
function pngSize(bytes: Uint8Array): { width: number; height: number } {
  expect([...bytes.slice(0, 8)]).toEqual([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  return { width: view.getUint32(16), height: view.getUint32(20) };
}

/** Eine schlanke Gestaltung wie in labels.e2e.test.ts: QR-Code klein, Name und Packungs-ID. */
const COMPACT: LabelLayout = {
  length_mm: 50,
  qr: { side: "left", size: "s" },
  fields: [
    { field: "title", size: "s", lines: 1 },
    { field: "id", size: "s", lines: null },
  ],
  date: "short",
  text: "",
  divider: false,
};

/** Gedreht für beide Arten; „übereinander“ mit dem Namen über dem QR-Code. */
function turnedDesign(paper: string, length: number | null, side: LabelQrSide): LabelDesign {
  const qr: LabelQr = side === "stacked" ? { side, size: "s", split: 1 } : { side, size: "s" };
  return {
    paper,
    package: { ...COMPACT, length_mm: length, qr, turned: true },
    zone: { ...COMPACT, length_mm: length, qr, turned: true, fields: [{ field: "title", size: "s", lines: 1 }] },
  };
}

/**
 * Übereinander, ungedreht, mit eigenen Größen: der Name über dem QR-Code, MHD und Packungs-ID darunter;
 * QR-Code mit 8 Punkten je Modul, Schrift in mm. Auf der 62-mm-Rolle bei 80 mm Länge ist das Format 2.
 */
const STACKED: LabelLayout = {
  length_mm: 80,
  qr: { side: "stacked", size: "s", split: 1, module_px: 8 },
  fields: [
    { field: "title", size: "s", lines: 1, size_mm: 5 },
    { field: "best_before", size: "s", lines: null, size_mm: 4 },
    { field: "id", size: "s", lines: null, size_mm: 4 },
  ],
  date: "short",
  text: "",
  divider: false,
};

const STACKED_DESIGN: LabelDesign = {
  paper: "62",
  package: STACKED,
  zone: { ...STACKED, fields: [{ field: "title", size: "s", lines: 1, size_mm: 5 }] },
};

function jobOf(device: Device, id: string): PrintJob | undefined {
  return value(device.core.data.printJobs).find((job) => job.id === id);
}

/** Speichert eine Gestaltung und gleicht ab, bis die neuen Vorlagen auf dem Gerät sind. */
async function apply(device: Device, wanted: LabelDesign): Promise<void> {
  const saved = await device.core.labels.save(wanted);
  await device.sync();
  expect((await device.core.labels.templates()).hashes).toEqual(saved.templates);
}

/** Lagert eine Packung mit Etikett ein; liefert die Kennung des Etiketts. */
async function storeLabelled(device: Device, name: string): Promise<string> {
  const stored = await device.core.stock.store({ product: { kind: "new", name, brand: "Hof", quantity: "500 g" }, zone_id: firstZone(device).id, best_before: "2027-03-31", count: 1, labels: true });
  const id = stored.print_jobs[0]?.id;
  if (!id) {
    throw new Error("Kein Etikett angefordert.");
  }
  return id;
}

/** Ein Element der Vorlage nach seinem Platzhalter, etwa "{title}". */
function elementOf(template: Record<string, unknown> | null | undefined, value: string): Record<string, number> {
  const elements = (template?.elements ?? []) as Record<string, unknown>[];
  const found = elements.find((element) => typeof element.value === "string" && element.value.includes(value));
  if (!found) {
    throw new Error(`Die Vorlage hat kein Element mit ${value}.`);
  }
  return found as Record<string, number>;
}

describe("Gedreht (Format 3)", () => {
  it("druckt am Druckdienst des Servers je Papier in der gedrehten Lage; der Abgleich bringt Vorlagen im Format 3", async () => {
    const kitchen = await signedIn(server.url, "Küche");
    const cellar = await signedIn(server.url, "Keller");
    const printer = await kitchen.core.printers.create({ name: "Bild am Server", connection: "server", server: { driver: "image", model: null, address: null, media: "62" } });
    await kitchen.core.settings.update({ default_printer_id: printer.id });
    const initial = await kitchen.core.labels.design();

    // [Papier, Länge, Lage des QR-Codes, Drehung, Bild am Drucker (quer × längs), Vorschau (wie man es liest)].
    // Ungedreht läge jedes davon andersherum: 29 mm bei 50 mm quer (590 × 306), 62 mm bei 40 mm quer
    // (696 × 472), 62 × 29 mm quer (696 × 271), 62 mm bei 70 mm quer (826 × 696).
    const cases: [string, number | null, LabelQrSide, number, [number, number], [number, number]][] = [
      ["29", 50, "stacked", 0, [306, 590], [306, 590]],
      ["62", 40, "left", 90, [696, 472], [472, 696]],
      ["62x29", null, "stacked", 90, [696, 271], [271, 696]],
      ["62", 70, "left", 0, [696, 826], [696, 826]],
    ];
    for (const [paper, length, side, rotate, printed, read] of cases) {
      const what = `${paper}${length === null ? "" : ` / ${String(length)} mm`} gedreht`;
      const wanted = turnedDesign(paper, length, side);
      await apply(kitchen, wanted);
      expect(await kitchen.core.labels.templates(), what).toMatchObject({ paper, schema: 3 });
      // Der Server antwortet mit der ganzen Gestaltung, die Drehung eingeschlossen.
      expect((await kitchen.core.labels.design()).design.package, what).toMatchObject({ turned: true, qr: { side } });

      const jobId = await storeLabelled(kitchen, `Bohnen ${what}`);
      expect(await kitchen.core.print.flush(), what).toMatchObject({ delivered: 1, problems: [] });
      await until(() => jobOf(kitchen, jobId)?.state === "printed", `${what}: gedruckt`);
      const [submit] = kitchen.net.submits(jobId);
      expect(submit?.body?.template, what).toMatchObject({ schema: 3, rotate, media: { id: paper } });
      const image = new Uint8Array(await (await kitchen.core.print.image(jobId)).arrayBuffer());
      expect(pngSize(image), what).toEqual({ width: printed[0], height: printed[1] });
      expect(pngSize(new Uint8Array(readFileSync(join(serverImageDir(server), `${jobId}.png`)))), what).toEqual({ width: printed[0], height: printed[1] });

      // Die Vorschau am Server zeigt das Etikett so, wie man es liest.
      const pkg = value(kitchen.core.data.packages).find((candidate) => candidate.id === jobOf(kitchen, jobId)?.package_id);
      const product = value(kitchen.core.data.products).find((candidate) => candidate.id === pkg?.product_id);
      const preview = await kitchen.core.labels.preview({ kind: "package", paper, layout: wanted.package, data: pkg ? { ...packageLabelData(pkg, product, firstZone(kitchen)) } : null });
      expect([preview.width_px, preview.height_px], what).toEqual(read);
      expect(pngSize(Uint8Array.from(atob(preview.png), (char) => char.charCodeAt(0))), what).toEqual({ width: read[0], height: read[1] });
    }

    // Auch das Etikett einer Zone ist gedreht (zuletzt 62 mm bei 70 mm: hochkant, ohne Drehung beim Druck).
    const zoneJob = await kitchen.core.print.requestZoneLabel(firstZone(kitchen).id);
    expect(await kitchen.core.print.flush()).toMatchObject({ delivered: 1, problems: [] });
    await until(() => jobOf(kitchen, zoneJob.id)?.state === "printed", "Zonen-Etikett gedruckt");
    expect(kitchen.net.submits(zoneJob.id)[0]?.body?.template).toMatchObject({ schema: 3, rotate: 0, media: { id: "62" } });

    // Das andere Gerät bekommt die Vorlagen im Format 3 mit seinem Abgleich.
    await cellar.sync();
    expect(await cellar.core.labels.templates()).toEqual(await kitchen.core.labels.templates());
    expect((await cellar.core.labels.design()).design.package.turned).toBe(true);

    // Zurück zur Vorgabe: die mitgelieferten Vorlagen, wieder Format 1.
    expect(await kitchen.core.labels.reset()).toMatchObject({ is_default: true, templates: initial.templates });
    await kitchen.sync();
    expect(await kitchen.core.labels.templates()).toMatchObject({ paper: "62", schema: 1, hashes: initial.templates });
  });

  it("druckt gedreht am eigenständigen Druckdienst (wie am Pi), der Format 3 kennt", async () => {
    const device = await signedIn(server.url, "Handy");
    expect((await pi.health()).template_schemas).toEqual([1, 2, 3]);
    const printer = await device.core.printers.create({ name: "Keller-Pi", connection: "direct", direct: { urls: [pi.url], token: pi.token, printer: null } });
    await device.core.settings.update({ default_printer_id: printer.id });
    await apply(device, turnedDesign("29", 50, "stacked"));
    expect(await device.core.printers.probe(printer.id)).toMatchObject({ reachable: true, problem: null, error: null, health: { template_schemas: [1, 2, 3] } });

    const jobId = await storeLabelled(device, "Linsen hochkant");
    expect(await device.core.print.flush()).toMatchObject({ delivered: 1, problems: [] });
    await until(() => pi.printed().includes(jobId), "am Pi gedruckt");
    expect(device.net.submits(jobId)[0]?.body?.template).toMatchObject({ schema: 3, rotate: 0, media: { id: "29" } });
    expect(pngSize(new Uint8Array(readFileSync(join(pi.imageDir, `${jobId}.png`))))).toEqual({ width: 306, height: 590 });
    await device.core.labels.reset();
  });

  it("lehnt gedreht ab, was hochkant nicht passt, und nennt, was hilft", async () => {
    const device = await signedIn(server.url, "Küche");
    // 29 mm bei 50 mm hochkant: Neben dem QR-Code bleiben keine 12 mm für die Felder; übereinander passt es.
    const crowded = turnedDesign("29", 50, "left");
    const refused = await device.core.labels.save(crowded).then(
      () => null,
      (error: unknown) => error,
    );
    expect(refused).toMatchObject({ code: "invalid" });
    expect((refused as Error).message).toContain("übereinander");
    const preview = await device.core.labels.preview({ kind: "package", paper: "29", layout: crowded.package, data: null }).then(
      () => null,
      (error: unknown) => error,
    );
    expect(preview).toMatchObject({ code: "invalid", message: (refused as Error).message });
    expect((await device.core.labels.design()).is_default).toBe(true);
  });
});

describe("Druckdienst 0.7.1 (kennt Format 1 und 2)", () => {
  it("bekommt ein gedrehtes Etikett nicht: Es bleibt mit `outdated` ausstehend; übereinander mit eigenen Größen (Format 2) druckt er", async () => {
    const device = await signedIn(server.url, "Keller");
    const printer = await device.core.printers.create({ name: "Pi 0.7.1", connection: "direct", direct: { urls: [old.url], token: old.token, printer: null } });
    const current = await device.core.printers.create({ name: "Pi 0.8.0", connection: "direct", direct: { urls: [pi.url], token: pi.token, printer: null } });
    await device.core.settings.update({ default_printer_id: printer.id });
    await apply(device, turnedDesign("29", 50, "stacked"));

    // Die Abfrage sagt es vorher: Der Dienst kann gedrehte Etiketten noch nicht.
    const outdated = "Der Druckdienst 0.7.1 kann noch keine gedrehten Etiketten. Neu koppeln aktualisiert ihn.";
    expect(await device.core.printers.probe(printer.id)).toMatchObject({ reachable: true, problem: "outdated", error: outdated, health: { version: "0.7.1", template_schemas: [1, 2] } });

    const jobId = await storeLabelled(device, "Graupen hochkant");
    old.received.length = 0;
    const report = await device.core.print.flush();
    expect(report).toMatchObject({ delivered: 0, pending: 1, problems: [{ printer_id: printer.id, problem: "outdated", message: outdated }] });
    expect(jobOf(device, jobId)).toMatchObject({ state: "pending", error: null });
    // Es ging nichts hinaus außer der Abfrage des Zustands.
    expect(old.received.length).toBeGreaterThan(0);
    expect(old.received.every((entry) => entry === "GET /v1/health")).toBe(true);
    expect(old.jobs).toEqual([]);
    await device.sync();
    expect(jobOf(device, jobId)?.state).toBe("pending");

    // Übereinander mit eigenen Größen, ungedreht: Format 2. Jetzt geht dasselbe Etikett hinaus.
    await apply(device, STACKED_DESIGN);
    expect(await device.core.labels.templates()).toMatchObject({ paper: "62", schema: 2 });
    expect(await device.core.printers.probe(printer.id)).toMatchObject({ reachable: true, problem: null, error: null });
    expect(await device.core.print.flush()).toMatchObject({ delivered: 1, problems: [] });
    await until(() => jobOf(device, jobId)?.state === "printed", "beim Druckdienst 0.7.1 gedruckt");
    expect(old.jobs.map((job) => job.id)).toEqual([jobId]);
    const template = old.jobs[0]?.template;
    expect(template).toMatchObject({ schema: 2, rotate: 90, media: { id: "62", length_mm: 80 } });

    // Die Vorlage trägt, was gestaltet ist: QR-Code mit 8 Punkten je Modul, waagerecht in der Mitte, der
    // Name darüber, MHD und Packungs-ID darunter, je in ihrer Schrift.
    const width = (template?.design as { width_mm: number }).width_mm;
    const qr = elementOf(template, "{qr}");
    const edgeMm = ((LABEL_QR_MODULES.package + 2 * LABEL_QR_QUIET_MODULES) * 8 * 25.4) / 300;
    expect(qr.size).toBeCloseTo(edgeMm, 1);
    expect(Math.abs((qr.x ?? 0) + (qr.size ?? 0) / 2 - width / 2)).toBeLessThan(0.1);
    const title = elementOf(template, "{title}");
    const bestBefore = elementOf(template, "{best_before_short}");
    const id = elementOf(template, "{id}");
    expect(title).toMatchObject({ size: 5 });
    expect(bestBefore).toMatchObject({ size: 4 });
    expect(id).toMatchObject({ size: 4 });
    expect((title.y ?? 0) + (title.h ?? 0)).toBeLessThanOrEqual(qr.y ?? 0);
    expect(bestBefore.y).toBeGreaterThanOrEqual((qr.y ?? 0) + (qr.size ?? 0));
    expect(id.y).toBeGreaterThan(bestBefore.y ?? 0);

    // Dieselbe Vorlage am echten Druckdienst: Format 2 rendert er wie 0.7.1, in der Größe des Papiers
    // (80 mm bei 300 dpi sind 944 Punkte längs).
    const packageId = jobOf(device, jobId)?.package_id;
    if (!packageId) {
      throw new Error("Das Etikett gehört zu keiner Packung.");
    }
    const [again] = await device.core.print.requestPackageLabels([packageId], { printer_id: current.id });
    if (!again) {
      throw new Error("Kein zweites Etikett angefordert.");
    }
    expect(await device.core.print.flush()).toMatchObject({ delivered: 1, problems: [] });
    await until(() => pi.printed().includes(again.id), "am Druckdienst 0.8.0 gedruckt");
    expect(device.net.submits(again.id)[0]?.body?.template).toEqual(template);
    expect(pngSize(new Uint8Array(readFileSync(join(pi.imageDir, `${again.id}.png`))))).toEqual({ width: 696, height: 944 });
    await device.core.labels.reset();
  });
});
