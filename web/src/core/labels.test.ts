/**
 * Etiketten gestalten und Produktdaten neu abfragen: der echte Kern (src/core/labels.ts,
 * nachgeladen) gegen die Nachbildung des Servers (docs/plan-0.5.md, 1 und 2). Seit 0.8.0 dazu, was
 * hinausgeht (nur Abweichungen von der Vorgabe), ein Server vor 0.8.0 und die Nachbildung selbst
 * (core/testing/fake-labels.ts), so streng wie der Vertrag (docs/plan-0.8.md, Teil 3).
 */
import { afterEach, describe, expect, it } from "vitest";

import { ENDPOINTS, gtinCheckDigit, type LabelDesign, type LabelLayout } from "@/contract";

import { NEEDS_SERVER_080, withoutDefaults } from "./labels";
import {
  FAKE_DEFAULT_DESIGN,
  FAKE_NOT_CONTRACT,
  FAKE_TOO_SHORT,
  fakeContractErrors,
  fakeFilledDesign,
  fakeHash,
  fakeLabelsBefore080,
  fakeLayoutProblem,
  fakePaper,
  fakeTemplate,
  imageSize,
  isFakeDefault,
} from "./testing/fake-labels";
import type { FakeCall, FakeNetwork } from "./testing/fake-api";
import { commandsOf, disposeAll, expectCoreError, firstZoneId, signedIn, value } from "./testing/harness";

afterEach(() => {
  fakeLabelsBefore080(false);
  disposeAll();
});

/** Die Angaben seit 0.8.0: Bei der Vorgabe gehen sie nie hinaus. */
const SINCE_080 = /"(turned|module_px|split|size_mm)"/;

/** Der zuletzt gesendete Rumpf an diese Stelle. */
function lastBody(network: FakeNetwork, method: string, path: string): Record<string, unknown> {
  const call = network.calls.filter((candidate) => candidate.method === method && candidate.path === path).at(-1);
  return call?.body as Record<string, unknown>;
}

/** Die Antwort eines Servers 0.7.x auf eine Angabe, die er nicht kennt (pydantic, `extra="forbid"`). */
function refusedByOldServer(loc: string[], type: string, msg: string): Response {
  const body = { error: { code: "invalid_request", message: "Die Anfrage entspricht nicht dem Vertrag.", details: { errors: [{ loc, msg, type }] } } };
  return new Response(JSON.stringify(body), { status: 422, headers: { "content-type": "application/json" } });
}

const CROWDED: LabelLayout = {
  ...FAKE_DEFAULT_DESIGN.package,
  length_mm: 25,
  fields: (["title", "subtitle", "quantity", "brand", "best_before", "stored", "id", "zone", "text"] as const).map((field) => ({ field, size: "l" as const, lines: field === "title" ? 3 : null })),
};

/** Eine EAN-13 aus zwölf Ziffern samt Prüfziffer. */
function ean(body: string): string {
  return body + String(gtinCheckDigit(body));
}

describe("Etiketten gestalten", () => {
  it("lädt die Gestaltung mit dem Papier-Katalog; gespeichert bringt der Abgleich die neuen Vorlagen", async () => {
    const { core, server } = await signedIn();
    const state = await core.labels.design();
    expect(state).toMatchObject({ is_default: true, updated_at: null, design: { paper: "62" } });
    expect(state.papers.map((paper) => paper.id)).toEqual(expect.arrayContaining(["62", "29", "62x29", "29x90"]));
    // Die Vorlagen im Sync: die mitgelieferten, ohne Papier (die 62-mm-Endlosrolle), Format 1.
    expect(await core.labels.templates()).toEqual({ paper: "62", schema: 1, hashes: { package: state.templates.package, zone: state.templates.zone } });

    const saved = await core.labels.save({
      paper: "29",
      package: { ...FAKE_DEFAULT_DESIGN.package, length_mm: 50 },
      // Quer auf der 29-mm-Rolle sind knapp 26 mm hoch: Der große QR-Code der Zone passt nicht.
      zone: { ...FAKE_DEFAULT_DESIGN.zone, length_mm: 40, qr: { side: "left", size: "m" } },
    });
    expect(saved).toMatchObject({ is_default: false, design: { paper: "29", package: { length_mm: 50 } } });
    expect(saved.updated_at).not.toBeNull();
    expect(saved.templates.package).not.toBe(state.templates.package);
    // Der Kern gleicht nach dem Speichern von selbst ab.
    await expect.poll(async () => (await core.labels.templates()).hashes).toEqual(saved.templates);
    expect(await core.labels.templates()).toMatchObject({ paper: "29", schema: 2 });
    expect(server.data.label_templates.get("package")?.body).toMatchObject({ schema: 2, media: { id: "29", length_mm: 50 }, rotate: 90 });

    // Zurück zur Vorgabe: die mitgelieferten Vorlagen mit ihrem alten `hash`.
    const reset = await core.labels.reset();
    expect(reset).toMatchObject({ is_default: true, updated_at: null, templates: state.templates });
    await expect.poll(async () => (await core.labels.templates()).hashes).toEqual(state.templates);
  });

  it("lehnt eine zu volle Gestaltung mit dem Satz des Servers ab, in der Vorschau wie beim Speichern", async () => {
    const { core } = await signedIn();
    const preview = await expectCoreError(core.labels.preview({ kind: "package", paper: "62", layout: CROWDED, data: null }), "invalid");
    expect(preview.message).toBe(FAKE_TOO_SHORT);
    const save = await expectCoreError(core.labels.save({ ...FAKE_DEFAULT_DESIGN, package: CROWDED }), "invalid");
    expect(save.message).toBe(FAKE_TOO_SHORT);
    expect((await core.labels.design()).is_default).toBe(true);
  });

  it("rendert die Vorschau in der Größe des Papiers, so wie man das Etikett liest", async () => {
    const { core, server } = await signedIn();
    const endless = await core.labels.preview({ kind: "package", paper: "62", layout: FAKE_DEFAULT_DESIGN.package, data: { qr: "STOWLY/P/A2B3C", title: "Reis" } });
    expect(endless).toMatchObject({ width_px: 696, height_px: 342, notes: [] });
    expect(atob(endless.png).slice(1, 4)).toBe("PNG");
    // Auf knapp 23 mm Höhe (62 × 29 mm gestanzt) passt nur der kleine QR-Code und eine Zeile weniger.
    const small = { side: "left" as const, size: "s" as const };
    const fewer = FAKE_DEFAULT_DESIGN.package.fields.filter((field) => field.field !== "subtitle");
    expect(await core.labels.preview({ kind: "package", paper: "62x29", layout: { ...FAKE_DEFAULT_DESIGN.package, length_mm: null, qr: small, fields: fewer }, data: null })).toMatchObject({
      width_px: 696,
      height_px: 271,
    });
    // 29 mm endlos und 62 mm lang: gedreht gedruckt, ungedreht gezeigt.
    expect(await core.labels.preview({ kind: "zone", paper: "29", layout: { ...FAKE_DEFAULT_DESIGN.zone, length_mm: 62, qr: small }, data: null })).toMatchObject({ width_px: 732, height_px: 306 });
    // Mit der Vorgabe ist der QR-Code dort zu groß: der Satz des Servers und die Stelle.
    const refused = await expectCoreError(core.labels.preview({ kind: "package", paper: "62x29", layout: { ...FAKE_DEFAULT_DESIGN.package, length_mm: null }, data: null }), "invalid");
    expect(refused.message).toBe("Der QR-Code ist für dieses Etikett zu groß: kleiner wählen oder ein größeres Papier nehmen.");
    expect(refused.details).toMatchObject({ status: 422, errors: [{ loc: ["body", "layout"] }] });
    // Der Inhalt geht so hinaus, wie ihn die App gibt.
    expect(server.previews[0]).toMatchObject({ kind: "package", paper: "62", data: { qr: "STOWLY/P/A2B3C", title: "Reis" } });
  });

  it("braucht den Server, außer für die Vorlagen im Sync", async () => {
    const { core, network } = await signedIn();
    network.offline = true;
    await expectCoreError(core.labels.design(), "offline");
    await expectCoreError(core.labels.save(FAKE_DEFAULT_DESIGN), "offline");
    expect((await core.labels.templates()).paper).toBe("62");
  });
});

describe("Etiketten gestalten seit 0.8.0: was hinausgeht", () => {
  it("speichert die geladene Vorgabe unverändert: ohne die neuen Schlüssel, mit gleichem hash, auch bei einem Server vor 0.8.0", async () => {
    const { core, network, server } = await signedIn();
    const state = await core.labels.design();
    // Der Server 0.8.0 liefert alle Angaben, die neuen mit ihrer Vorgabe.
    expect(state.design.package).toMatchObject({ turned: false, qr: { module_px: null, split: null } });
    expect([...state.design.package.fields, ...state.design.zone.fields].every((field) => field.size_mm === null)).toBe(true);

    expect(await core.labels.save(state.design)).toMatchObject({ is_default: true, updated_at: null, templates: state.templates });
    expect(JSON.stringify(lastBody(network, "PUT", ENDPOINTS.put_label_design.path))).not.toMatch(SINCE_080);
    expect(lastBody(network, "PUT", ENDPOINTS.put_label_design.path)).toEqual(withoutDefaults(state.design));
    await core.labels.preview({ kind: "zone", paper: "62", layout: state.design.zone, data: null });
    expect(JSON.stringify(server.previews.at(-1))).not.toMatch(SINCE_080);

    // Nach dem Rückweg auf 0.7.x hält der Tab noch dieselbe Gestaltung: kein 422, beim Speichern wie bei der Vorschau.
    fakeLabelsBefore080(true);
    expect(await core.labels.save(state.design)).toMatchObject({ is_default: true, templates: state.templates });
    expect(await core.labels.preview({ kind: "package", paper: "62", layout: state.design.package, data: null })).toMatchObject({ width_px: 696, height_px: 342 });
    // Eine eigene Gestaltung ohne Neues geht auch.
    const longer = await core.labels.save({ ...state.design, package: { ...state.design.package, length_mm: 40 } });
    expect(longer).toMatchObject({ is_default: false, design: { package: { length_mm: 40 } } });
    // Nur was das Neue nutzt, lehnt er ab, und die eigene Gestaltung bleibt.
    await expectCoreError(core.labels.save({ ...state.design, package: { ...state.design.package, turned: true } }), "invalid");
    await expectCoreError(core.labels.preview({ kind: "package", paper: "62", layout: { ...state.design.package, qr: { side: "stacked", size: "m" } }, data: null }), "invalid");
    expect((await core.labels.design()).design.package.length_mm).toBe(40);
  });

  it("schickt nur, was von der Vorgabe abweicht; gedreht ergibt Vorlagen im Format 3", async () => {
    const { core, network, server } = await signedIn();
    const state = await core.labels.design();
    const own: LabelLayout = {
      ...state.design.package,
      qr: { side: "stacked", size: "m", module_px: 7, split: 2 },
      fields: state.design.package.fields.map((field) => (field.field === "title" ? { ...field, size_mm: 5 } : field)),
      turned: true,
    };
    // Bei links verwirft der Server split: Es geht gar nicht erst hinaus.
    const zone: LabelLayout = { ...state.design.zone, qr: { ...state.design.zone.qr, split: 3 } };
    const saved = await core.labels.save({ ...state.design, package: own, zone });
    const body = lastBody(network, "PUT", ENDPOINTS.put_label_design.path) as unknown as LabelDesign;
    expect(body.package).toEqual({
      length_mm: 29,
      qr: { side: "stacked", size: "m", module_px: 7, split: 2 },
      fields: [
        { field: "title", size: "m", lines: 2, size_mm: 5 },
        { field: "subtitle", size: "m", lines: null },
        { field: "best_before", size: "m", lines: null },
        { field: "id", size: "m", lines: null },
        { field: "stored", size: "s", lines: null },
      ],
      date: "long",
      text: "",
      divider: true,
      turned: true,
    });
    expect(body.zone.qr).toEqual({ side: "left", size: "l" });
    expect(JSON.stringify(body.zone)).not.toMatch(SINCE_080);
    expect(saved.is_default).toBe(false);

    // Gedreht: Format 3, die Drehung gegen die Lage des Papiers (62 mm bei 29 mm Länge liegt quer, gedreht hochkant).
    expect(server.data.label_templates.get("package")?.body).toMatchObject({ schema: 3, rotate: 90, media: { id: "62", length_mm: 29 } });
    expect(server.data.label_templates.get("zone")?.body).toMatchObject({ schema: 1 });
    await expect.poll(async () => (await core.labels.templates()).schema).toBe(3);

    // Die Vorschau schickt dasselbe.
    await core.labels.preview({ kind: "package", paper: "62", layout: own, data: null });
    expect(server.previews.at(-1)?.layout).toEqual(body.package);
  });

  it("sagt bei einem Server vor 0.8.0, dass es Stowly 0.8.0 braucht; andere Fehler bleiben, wie sie sind", async () => {
    const { core, network } = await signedIn();
    const state = await core.labels.design();
    const turned = { ...state.design, package: { ...state.design.package, turned: true } };
    network.respondWith = (call) => (call.method === "PUT" && call.path === ENDPOINTS.put_label_design.path ? refusedByOldServer(["body", "package", "turned"], "extra_forbidden", "Extra inputs are not permitted") : null);
    const refused = await expectCoreError(core.labels.save(turned), "invalid");
    expect(refused.message).toBe(NEEDS_SERVER_080);
    expect(refused.message.startsWith("Das braucht Stowly 0.8.0 am Server.")).toBe(true);
    // Die Stelle bleibt: Die Seite wechselt damit zur betroffenen Etikettenart.
    expect(refused.details).toMatchObject({ status: 422, errors: [{ loc: ["body", "package", "turned"] }] });

    // Eine Schrift in mm an einem Feld: Die Stelle nennt den Platz in der Liste als Text.
    network.respondWith = (call) => (call.path === ENDPOINTS.preview_label.path ? refusedByOldServer(["body", "layout", "fields", "0", "size_mm"], "extra_forbidden", "Extra inputs are not permitted") : null);
    const sized = { ...state.design.package, fields: state.design.package.fields.map((field) => ({ ...field, size_mm: 3 })) };
    expect((await expectCoreError(core.labels.preview({ kind: "package", paper: "62", layout: sized, data: null }), "invalid")).message).toBe(NEEDS_SERVER_080);
    // „übereinander“ kennt er nicht als Lage.
    network.respondWith = (call) => (call.path === ENDPOINTS.preview_label.path ? refusedByOldServer(["body", "layout", "qr", "side"], "enum", "Input should be 'left' or 'right'") : null);
    const stacked = { ...state.design.package, qr: { side: "stacked" as const, size: "m" as const } };
    expect((await expectCoreError(core.labels.preview({ kind: "package", paper: "62", layout: stacked, data: null }), "invalid")).message).toBe(NEEDS_SERVER_080);

    // Ein anderer Fehler der Form ist kein Zeichen für einen alten Server.
    network.respondWith = (call) => (call.method === "PUT" ? refusedByOldServer(["body", "paper"], "missing", "Field required") : null);
    expect((await expectCoreError(core.labels.save(state.design), "invalid")).message).toBe("Die Anfrage entspricht nicht dem Vertrag.");
    network.respondWith = (call) => (call.method === "PUT" ? refusedByOldServer(["body", "package", "qr", "module_px"], "less_than_equal", "Input should be less than or equal to 24") : null);
    expect((await expectCoreError(core.labels.save(state.design), "invalid")).message).toBe("Die Anfrage entspricht nicht dem Vertrag.");
  });

  it("hält eine unbekannte Lage des QR-Codes nur dann für einen Server vor 0.8.0, wenn dort „übereinander“ hinausging (seit 0.8.0)", async () => {
    const { core, network } = await signedIn();
    const state = await core.labels.design();
    const enumAt = (loc: string[]) => (call: FakeCall) => (call.path === ENDPOINTS.preview_label.path || call.method === "PUT" ? refusedByOldServer(loc, "enum", "Input should be 'left', 'right' or 'stacked'") : null);
    // Eine Lage, die es nie gab: Auch ein Server 0.8.0 lehnt sie so ab. Kein Satz über 0.8.0.
    network.respondWith = enumAt(["body", "layout", "qr", "side"]);
    const bogus = { ...state.design.package, qr: { side: "oben", size: "m" } } as unknown as LabelLayout;
    const preview = await expectCoreError(core.labels.preview({ kind: "package", paper: "62", layout: bogus, data: null }), "invalid");
    expect(preview.message).toBe("Die Anfrage entspricht nicht dem Vertrag.");
    expect(preview.details).toMatchObject({ errors: [{ loc: ["body", "layout", "qr", "side"], type: "enum" }] });
    // Beim Speichern zählt die Gestaltung an der Stelle: „übereinander“ beim Etikett der Packung,
    // aber der Fehler steht an der Zone mit ihrer erfundenen Lage.
    network.respondWith = enumAt(["body", "zone", "qr", "side"]);
    const mixed = {
      ...state.design,
      package: { ...state.design.package, qr: { side: "stacked" as const, size: "m" as const } },
      zone: { ...state.design.zone, qr: { side: "oben", size: "m" } },
    } as unknown as LabelDesign;
    expect((await expectCoreError(core.labels.save(mixed), "invalid")).message).toBe("Die Anfrage entspricht nicht dem Vertrag.");
    // Steht „übereinander“ an der Stelle, ist es der alte Server.
    network.respondWith = enumAt(["body", "package", "qr", "side"]);
    expect((await expectCoreError(core.labels.save(mixed), "invalid")).message).toBe(NEEDS_SERVER_080);
    network.respondWith = null;

    // Ebenso mit der Nachbildung, die eine erfundene Lage jetzt mit ihrer Stelle meldet wie der Server.
    const refused = await expectCoreError(core.labels.save({ ...state.design, package: bogus }), "invalid");
    expect(refused.message).toBe(FAKE_NOT_CONTRACT);
    expect(refused.details).toMatchObject({ errors: [{ loc: ["body", "package", "qr", "side"], type: "enum" }] });
  });
});

describe("Nachbildung des Servers für Etiketten (fake-labels.ts)", () => {
  const plain = FAKE_DEFAULT_DESIGN.package;

  it("prüft die Form so streng wie der Vertrag", async () => {
    const { core } = await signedIn();
    const refuse = async (layout: unknown) => {
      const refused = await expectCoreError(core.labels.save({ ...FAKE_DEFAULT_DESIGN, package: layout as LabelLayout }), "invalid");
      expect(refused.message).toBe(FAKE_NOT_CONTRACT);
    };
    // Unbekannte Schlüssel, auf jeder Ebene.
    await refuse({ ...plain, farbe: "rot" });
    await refuse({ ...plain, qr: { ...plain.qr, rand: 2 } });
    await refuse({ ...plain, fields: [{ ...plain.fields[0], fett: true }] });
    // Die Grenzen der neuen Angaben.
    await refuse({ ...plain, qr: { side: "left", size: "m", module_px: 5 } });
    await refuse({ ...plain, qr: { side: "left", size: "m", module_px: 25 } });
    await refuse({ ...plain, qr: { side: "left", size: "m", module_px: 7.5 } });
    await refuse({ ...plain, qr: { side: "stacked", size: "m", split: 10 } });
    await refuse({ ...plain, qr: { side: "oben", size: "m" } });
    await refuse({ ...plain, fields: [{ field: "title", size: "m", lines: 2, size_mm: 1.8 }] });
    await refuse({ ...plain, fields: [{ field: "title", size: "m", lines: 2, size_mm: 12.2 }] });
    // „übereinander“ nimmt sie an, mit split über die Zahl der Felder hinaus (zählt wie alle).
    expect(await core.labels.save({ ...FAKE_DEFAULT_DESIGN, package: { ...plain, length_mm: 50, qr: { side: "stacked", size: "s", split: 9 } } })).toMatchObject({ is_default: false });
    // Die Stellen wie bei pydantic.
    expect(fakeContractErrors({ ...plain, turned: "ja", qr: { side: "stacked", size: "m", split: -1 } }, ["body", "package"])).toEqual([
      { loc: ["body", "package", "turned"], msg: "Input should be a valid boolean", type: "value_error" },
      { loc: ["body", "package", "qr", "split"], msg: "Input should be 0 to 9", type: "value_error" },
    ]);
    // Vor 0.8.0 sind die neuen Schlüssel unbekannt, auch mit ihrer Vorgabe, und „übereinander“ keine Lage.
    fakeLabelsBefore080(true);
    const bare = withoutDefaults(FAKE_DEFAULT_DESIGN).package;
    expect(fakeContractErrors(bare, ["body", "layout"])).toEqual([]);
    expect(fakeContractErrors(plain, ["body", "layout"])).toHaveLength(plain.fields.length + 3);
    expect(fakeContractErrors({ ...bare, turned: false, qr: { side: "stacked", size: "m" } }, ["body", "layout"])).toEqual([
      { loc: ["body", "layout", "turned"], msg: "Extra inputs are not permitted", type: "extra_forbidden" },
      { loc: ["body", "layout", "qr", "side"], msg: "Input should be 'left', 'right'", type: "enum" },
    ]);
  });

  it("füllt Gestaltungen auf wie der Server: Vorgaben ausdrücklich oder weggelassen ändern nichts", () => {
    const sparse = withoutDefaults(FAKE_DEFAULT_DESIGN);
    expect(JSON.stringify(sparse)).not.toMatch(SINCE_080);
    expect(isFakeDefault(sparse)).toBe(true);
    expect(isFakeDefault(FAKE_DEFAULT_DESIGN)).toBe(true);
    expect(fakeFilledDesign(sparse)).toEqual(FAKE_DEFAULT_DESIGN);
    // Eine eigene Gestaltung: dieselbe Vorlage und derselbe hash, mit oder ohne ausdrückliche Vorgaben.
    const own: LabelDesign = { ...sparse, package: { ...sparse.package, length_mm: 40 } };
    const template = (design: LabelDesign) => fakeHash(JSON.stringify(fakeTemplate("package", design)));
    expect(template(fakeFilledDesign(own))).toBe(template(own));
    expect(fakeTemplate("package", own)).toEqual(fakeTemplate("package", fakeFilledDesign(own)));
    // Ohne neue Angaben steht in der Vorlage keine.
    expect(JSON.stringify(fakeTemplate("package", fakeFilledDesign(own)))).not.toMatch(SINCE_080);
    // split gilt bei links und rechts nicht; übereinander zählt mehr als alle wie alle.
    const leftSplit: LabelDesign = { ...own, package: { ...own.package, qr: { ...own.package.qr, split: 4 } } };
    expect(fakeFilledDesign(leftSplit).package.qr.split).toBeNull();
    expect(template(leftSplit)).toBe(template(own));
    const stacked = (split: number | null): LabelDesign => ({ ...own, package: { ...own.package, qr: { side: "stacked", size: "s", split } } });
    expect(template(stacked(9))).toBe(template(stacked(5)));
    expect(template(stacked(0))).toBe(template(stacked(null)));
    expect(template(stacked(1))).not.toBe(template(stacked(0)));
    // Jede neue Angabe ändert die Vorlage.
    expect(template({ ...own, package: { ...own.package, turned: true } })).not.toBe(template(own));
    expect(template({ ...own, package: { ...own.package, qr: { ...own.package.qr, module_px: 9 } } })).not.toBe(template(own));
  });

  it("rechnet die Fläche wie labels.area_of und dreht gedreht gegen die Lage des Papiers (Format 3)", () => {
    const narrow = fakePaper("29");
    if (!narrow) {
      throw new Error("29 mm endlos fehlt im Katalog");
    }
    // Grenzfall: 29 mm endlos bei 27 mm Länge ist ungedreht 25,9 × 26,9 mm, gedreht 26,9 × 25,9 mm.
    expect(imageSize(narrow, 27, true)).toEqual({ width: 306, height: 318 });
    expect(imageSize(narrow, 27, true, true)).toEqual({ width: 318, height: 306 });
    // An den Treiber geht es immer quer × längs.
    expect(imageSize(narrow, 27, false, true)).toEqual({ width: 306, height: 318 });
    expect(imageSize(narrow, 50, true)).toEqual({ width: 590, height: 306 });
    expect(imageSize(narrow, 50, true, true)).toEqual({ width: 306, height: 590 });

    const on29 = (length: number, turned: boolean): LabelDesign => ({ ...FAKE_DEFAULT_DESIGN, paper: "29", package: { ...FAKE_DEFAULT_DESIGN.package, length_mm: length, turned } });
    expect(fakeTemplate("package", on29(27, false))).toMatchObject({ schema: 2, rotate: 0, media: { id: "29", length_mm: 27 } });
    expect(fakeTemplate("package", on29(27, true))).toMatchObject({ schema: 3, rotate: 90 });
    expect(fakeTemplate("package", on29(50, false))).toMatchObject({ schema: 2, rotate: 90 });
    expect(fakeTemplate("package", on29(50, true))).toMatchObject({ schema: 3, rotate: 0 });
    // Die Vorgabe auf 62 mm bleibt Format 1 ohne rotate.
    expect(fakeTemplate("package", FAKE_DEFAULT_DESIGN)).toMatchObject({ schema: 1 });
    expect(fakeTemplate("package", FAKE_DEFAULT_DESIGN)).not.toHaveProperty("rotate");
  });

  it("prüft gedreht und übereinander mit der gedrehten Fläche", () => {
    const layout = (changes: Partial<LabelLayout>): LabelLayout => ({ ...plain, ...changes });
    // 62 mm bei 29 mm Länge gedreht: 29 mm breit. Daneben bleibt keine Spalte für die Felder, übereinander passt es.
    expect(fakeLayoutProblem("package", "62", layout({ turned: true }))).toMatch(/^Neben dem QR-Code bleibt zu wenig Platz/);
    expect(fakeLayoutProblem("package", "62", layout({ turned: true, qr: { side: "stacked", size: "m" } }))).toBeNull();
    // Übereinander braucht der QR-Code samt Feldern die Höhe: auf 29 mm zu viel, mit kleinem QR-Code und weniger Feldern nicht.
    expect(fakeLayoutProblem("package", "62", layout({ qr: { side: "stacked", size: "m", split: 2 } }))).toBe(FAKE_TOO_SHORT);
    expect(fakeLayoutProblem("package", "62", layout({ length_mm: 50, qr: { side: "stacked", size: "m", module_px: 6, split: 2 } }))).toBeNull();
    // Der QR-Code in Punkten: 12 passen auf 62 mm bei 29 mm Länge, 13 nicht.
    expect(fakeLayoutProblem("zone", "62", { ...FAKE_DEFAULT_DESIGN.zone, qr: { side: "left", size: "l", module_px: 9 } })).toBeNull();
    expect(fakeLayoutProblem("package", "62", layout({ fields: [], qr: { side: "left", size: "m", module_px: 12 } }))).toBeNull();
    expect(fakeLayoutProblem("package", "62", layout({ fields: [], qr: { side: "left", size: "m", module_px: 13 } }))).toMatch(/^Der QR-Code ist für dieses Etikett zu groß/);
  });
});

describe("Produktdaten neu abfragen", () => {
  it("fragt Open Food Facts neu, auch nach „unbekannt“, bremst je Barcode und ändert kein Produkt", async () => {
    const { core, server, clock } = await signedIn();
    const barcode = ean("400638133390");
    // Ungerade Endziffer: Die Nachbildung kennt den Barcode zuerst nicht.
    const odd = Number(barcode.at(-1)) % 2 === 1 ? barcode : ean("400638133391");
    const stored = await core.stock.store({ product: { kind: "barcode", barcode: odd }, zone_id: firstZoneId(core), best_before: null, count: 1, labels: false });
    await core.sync.now();
    expect(await core.products.refreshLookup(odd)).toMatchObject({ barcode: odd, state: "not_found", throttled: false });

    server.offProducts.set(odd, { name: "Bio Haferdrink", brand: "Hofgut", quantity: "1 l", image_id: "bild-hafer" });
    server.images.add("bild-hafer");
    // Innerhalb der Minute: der gespeicherte Stand, gebremst.
    expect(await core.products.refreshLookup(odd)).toMatchObject({ state: "not_found", throttled: true });
    clock.advance(61_000);
    const found = await core.products.refreshLookup(odd);
    expect(found).toEqual({ barcode: odd, state: "found", name: "Bio Haferdrink", brand: "Hofgut", quantity: "1 l", image_id: "bild-hafer", fetched_at: clock.now().toISOString(), throttled: false });

    // Kein Produkt ändert sich: Was übernommen wird, entscheidet der Anwender.
    await core.sync.now();
    expect(value(core.data.products).find((product) => product.id === stored.product.id)).toMatchObject({ name: "", image: null });
  });

  it("fragt ladeninterne Codes nicht und lehnt Ungültiges ohne Anfrage ab", async () => {
    const { core, network } = await signedIn();
    const internal = ean("200123400001");
    const before = network.calls.length;
    expect(await core.products.refreshLookup(internal)).toMatchObject({ state: "skipped", throttled: false, fetched_at: null });
    await expectCoreError(core.products.refreshLookup("12345"), "invalid");
    expect(network.calls.length).toBe(before);
  });

  it("setzt das Bild auf eines, das Stowly hat; ein eben offline angelegtes Produkt wird vorher abgeglichen", async () => {
    const { core, server, network } = await signedIn();
    server.images.add("bild-reis");
    // Offline angelegt: Der Server kennt das Produkt noch nicht.
    network.offline = true;
    const product = await core.products.create({ name: "Reis" });
    network.offline = false;
    await core.products.setImage(product.id, "bild-reis");
    // Erst der Abgleich mit dem Anlegen, dann das Bild.
    const created = network.calls.findIndex((call) => call.path === "/api/sync" && commandsOf(call.body as Record<string, unknown>).some((command) => command.type === "product.create"));
    const image = network.calls.findIndex((call) => call.path === `/api/products/${product.id}/image`);
    expect(created).toBeGreaterThanOrEqual(0);
    expect(image).toBeGreaterThan(created);
    // Das Bild kommt mit dem Abgleich, den der Kern danach anstößt.
    await expect.poll(() => value(core.data.products).find((candidate) => candidate.id === product.id)?.image).toBe("bild-reis");

    await expectCoreError(core.products.setImage(product.id, "fremdes-bild"), "invalid");
    await core.products.setImage(product.id, null);
    await expect.poll(() => value(core.data.products).find((candidate) => candidate.id === product.id)?.image).toBeNull();
    await expectCoreError(core.products.setImage("00000000-0000-4000-8000-000000000000", null), "not_found");
    network.offline = true;
    await expectCoreError(core.products.setImage(product.id, "bild-reis"), "offline");
  });
});
