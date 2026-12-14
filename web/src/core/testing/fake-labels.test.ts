/**
 * Die Nachbildungen für Etiketten nach Runde 1 (seit 0.8.0): Fehler der Form mit ihren Stellen wie beim
 * Server, gespeicherte Gestaltungen aufgefüllt, gedrehte Vorschauen und Bilder (Format 3) und die Sätze,
 * die sagen, was hilft, wenn neben dem QR-Code der Platz fehlt (server/stowly/labels.py).
 */
import { afterEach, describe, expect, it } from "vitest";

import type { LabelDesign, LabelLayout } from "@/contract";

import { NEEDS_SERVER_080, withoutDefaults } from "../labels";
import { disposeAll, expectCoreError, signedIn } from "./harness";
import { FAKE_DEFAULT_DESIGN, FAKE_NOT_CONTRACT, fakeLabelsBefore080, fakeLayoutProblem, fakeTemplate } from "./fake-labels";
import { FAKE_PRINT_TOKEN, FakePrintService } from "./fake-print";

afterEach(() => {
  fakeLabelsBefore080(false);
  return disposeAll();
});

const PLAIN = FAKE_DEFAULT_DESIGN.package;

/** Breite und Höhe aus dem Kopf eines PNG. */
function pngSize(bytes: Uint8Array): { width: number; height: number } {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  return { width: view.getUint32(16), height: view.getUint32(20) };
}

describe("Fehler der Form wie beim Server (details.errors)", () => {
  it("nennt die Stelle beim Speichern und in der Vorschau", async () => {
    const { core } = await signedIn();
    const refused = await expectCoreError(core.labels.save({ ...FAKE_DEFAULT_DESIGN, zone: { ...FAKE_DEFAULT_DESIGN.zone, farbe: "rot" } as LabelLayout }), "invalid");
    expect(refused.message).toBe(FAKE_NOT_CONTRACT);
    expect(refused.details).toMatchObject({ status: 422, errors: [{ loc: ["body", "zone", "farbe"], type: "extra_forbidden" }] });

    const preview = await expectCoreError(core.labels.preview({ kind: "package", paper: "62", layout: { ...PLAIN, qr: { side: "left", size: "m", module_px: 30 } }, data: null }), "invalid");
    expect(preview.details).toMatchObject({ errors: [{ loc: ["body", "layout", "qr", "module_px"], type: "value_error" }] });
  });

  it("verrät einen Server vor 0.8.0 über die Stelle: Der Kern sagt dann, dass es Stowly 0.8.0 braucht", async () => {
    const { core } = await signedIn();
    fakeLabelsBefore080(true);
    const turned: LabelDesign = { ...FAKE_DEFAULT_DESIGN, package: { ...PLAIN, turned: true } };
    const refused = await expectCoreError(core.labels.save(withoutDefaults(turned)), "invalid");
    expect(refused.message).toBe(NEEDS_SERVER_080);
    expect(refused.details).toMatchObject({ errors: [{ loc: ["body", "package", "turned"], type: "extra_forbidden" }] });

    const stacked = { ...withoutDefaults(FAKE_DEFAULT_DESIGN).package, qr: { side: "stacked" as const, size: "m" as const } };
    const preview = await expectCoreError(core.labels.preview({ kind: "package", paper: "62", layout: stacked, data: null }), "invalid");
    expect(preview.message).toBe(NEEDS_SERVER_080);
    expect(preview.details).toMatchObject({ errors: [{ loc: ["body", "layout", "qr", "side"], type: "enum" }] });

    // Ohne neue Angaben speichert auch er.
    expect(await core.labels.save(withoutDefaults({ ...FAKE_DEFAULT_DESIGN, package: { ...PLAIN, length_mm: 40 } }))).toMatchObject({ is_default: false });
  });
});

describe("Gespeichert und gerendert wie beim Server", () => {
  it("speichert aufgefüllt: Was die App weglässt, steht mit seiner Vorgabe in der Antwort", async () => {
    const { core } = await signedIn();
    const own = withoutDefaults({ ...FAKE_DEFAULT_DESIGN, package: { ...PLAIN, length_mm: 50 } });
    expect(own.package).not.toHaveProperty("turned");
    const saved = await core.labels.save(own);
    expect(saved.design.package).toMatchObject({ length_mm: 50, turned: false, qr: { module_px: null } });
    expect((await core.labels.design()).design.package.turned).toBe(false);
  });

  it("dreht die Vorschau: gedreht stehen Breite und Höhe getauscht", async () => {
    const { core } = await signedIn();
    const flat = await core.labels.preview({ kind: "package", paper: "62", layout: PLAIN, data: null });
    expect([flat.width_px, flat.height_px]).toEqual([696, 342]);
    // Hochkant passt es nur übereinander.
    const turned = await core.labels.preview({ kind: "package", paper: "62", layout: { ...PLAIN, turned: true, qr: { side: "stacked", size: "m" } }, data: null });
    expect([turned.width_px, turned.height_px]).toEqual([342, 696]);
  });

  it("rendert im Druckdienst Vorlagen im Format 3 gedreht, wie man sie liest", async () => {
    const service = new FakePrintService();
    const render = async (design: LabelDesign) => {
      const response = await service.handle({
        method: "POST",
        path: "/v1/render",
        headers: { authorization: `Bearer ${FAKE_PRINT_TOKEN}` },
        body: JSON.stringify({ template: fakeTemplate("package", design), data: {} }),
      });
      expect(response.status).toBe(200);
      return pngSize(response.body as Uint8Array);
    };
    const on29 = (length: number, turned: boolean): LabelDesign => ({ ...FAKE_DEFAULT_DESIGN, paper: "29", package: { ...PLAIN, length_mm: length, turned } });
    // 29 mm endlos bei 50 mm: ungedreht quer zur Rolle (das Papier dreht), gedreht hochkant.
    expect(await render(on29(50, false))).toEqual({ width: 590, height: 306 });
    expect(await render(on29(50, true))).toEqual({ width: 306, height: 590 });
    // Bei 27 mm liegt es ungedreht hochkant, gedreht quer.
    expect(await render(on29(27, false))).toEqual({ width: 306, height: 318 });
    expect(await render(on29(27, true))).toEqual({ width: 318, height: 306 });
  });
});

describe("Kein Platz neben dem QR-Code: was hilft (wie _no_room_message)", () => {
  it("rät nur, was wirklich passt, und zum Schluss immer zum größeren Etikett", () => {
    // 62 mm bei 29 mm gedreht: 29 mm breit. Hilft alles, auch länger (dann hat es die Höhe).
    expect(fakeLayoutProblem("package", "62", { ...PLAIN, turned: true })).toBe(
      "Neben dem QR-Code bleibt zu wenig Platz für die Felder: QR-Code kleiner wählen, nicht drehen, übereinander stellen, das Etikett länger machen oder ein größeres Etikett nehmen.",
    );
    // 29 mm endlos bei 29 mm: Weder kleiner noch eine andere Lage hilft, nur länger.
    expect(fakeLayoutProblem("package", "29", { ...PLAIN, length_mm: 29 })).toBe(
      "Neben dem QR-Code bleibt zu wenig Platz für die Felder: das Etikett länger machen oder ein größeres Etikett nehmen.",
    );
    // So rät der Server nie: den QR-Code über die Felder stellen, oder alle Felder ausschalten, wenn anderes hilft.
    for (const sentence of [fakeLayoutProblem("package", "62", { ...PLAIN, turned: true }), fakeLayoutProblem("package", "29", { ...PLAIN, length_mm: 29 })]) {
      expect(sentence).not.toContain("über die Felder");
      expect(sentence).not.toContain("alle Felder ausschalten");
    }
  });
});
