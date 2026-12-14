/**
 * Etiketten gestalten: die reine Logik der Seite (docs/plan-0.5.md, 1; seit 0.8.0 docs/plan-0.8.md, Teil 3).
 */
import { describe, expect, it } from "vitest";

import type { LabelDesign, LabelLayout, LabelPaper } from "@/contract";

import {
  designFormat,
  fieldRows,
  fontMm,
  formatMm,
  isRotated,
  labelArea,
  layoutOfProblem,
  layoutWithoutDefaults,
  lineOrder,
  maxModulePx,
  modulePx,
  moveLine,
  newField,
  qrEdgeMm,
  qrSplit,
  refitQr,
  rollFits,
  sameDesign,
  setFieldFontMm,
  setQrModulePx,
  setQrSide,
  setTitleLines,
  setTurned,
  stageFontMm,
  stageModulePx,
  toggleField,
  turnedText,
  withoutDefaults,
  withPaper,
} from "./model";

const PAPERS: LabelPaper[] = [
  { id: "29", kind: "endless", name: "29 mm endlos", width_mm: 29, length_mm: null, printable_width_px: 306, printable_length_px: null },
  { id: "62", kind: "endless", name: "62 mm endlos", width_mm: 62, length_mm: null, printable_width_px: 696, printable_length_px: null },
  { id: "29x90", kind: "die_cut", name: "29 × 90 mm gestanzt", width_mm: 29, length_mm: 90, printable_width_px: 306, printable_length_px: 991 },
  { id: "62x29", kind: "die_cut", name: "62 × 29 mm gestanzt", width_mm: 62, length_mm: 29, printable_width_px: 696, printable_length_px: 271 },
  { id: "62x100", kind: "die_cut", name: "62 × 100 mm gestanzt", width_mm: 62, length_mm: 100, printable_width_px: 696, printable_length_px: 1109 },
];

const paper = (id: string) => PAPERS.find((candidate) => candidate.id === id) as LabelPaper;

const LAYOUT: LabelLayout = {
  length_mm: 29,
  qr: { side: "left", size: "l" },
  fields: [
    { field: "title", size: "m", lines: 2 },
    { field: "best_before", size: "m", lines: null },
    { field: "id", size: "l", lines: null },
  ],
  date: "long",
  text: "",
  divider: true,
};

const DESIGN: LabelDesign = { paper: "62", package: LAYOUT, zone: { ...LAYOUT, fields: [{ field: "title", size: "l", lines: 2 }] } };

/** Dieselbe Gestaltung, wie sie ein Server 0.8.0 liefert: alle Angaben, die neuen mit ihrer Vorgabe. */
function filled(layout: LabelLayout): LabelLayout {
  return {
    ...layout,
    qr: { ...layout.qr, module_px: layout.qr.module_px ?? null, split: layout.qr.side === "stacked" ? (layout.qr.split ?? null) : null },
    fields: layout.fields.map((entry) => ({ ...entry, lines: entry.lines ?? null, size_mm: entry.size_mm ?? null })),
    turned: layout.turned ?? false,
  };
}

/** Übereinander mit dem QR-Code nach dem ersten Feld. */
const STACKED: LabelLayout = { ...LAYOUT, qr: { side: "stacked", size: "m", split: 1 } };

/** Die QR-Codes der Vorgabe auf 62 mm bei 29 mm Länge: Packung „mittel“ (9 Punkte), Zone „groß“ (8 Punkte). */
const STANDARD: LabelDesign = { paper: "62", package: { ...LAYOUT, qr: { side: "left", size: "m" } }, zone: DESIGN.zone };

const names = (layout: LabelLayout) => lineOrder(layout).join(" ");

describe("Felder", () => {
  it("zeigt erst die eingeschalteten in ihrer Reihenfolge, dann die übrigen; die Schrift in mm", () => {
    const rows = fieldRows("package", LAYOUT);
    expect(rows.map((row) => [row.field, row.field === "qr" || row.on, row.position])).toEqual([
      ["title", true, 0],
      ["best_before", true, 1],
      ["id", true, 2],
      ["subtitle", false, -1],
      ["quantity", false, -1],
      ["brand", false, -1],
      ["stored", false, -1],
      ["zone", false, -1],
      ["text", false, -1],
    ]);
    // Unberührt gilt die Schrift der Stufe, wie der Vertrag sie nennt.
    expect(rows[0]).toMatchObject({ size: "m", lines: 2, fontMm: 4.2 });
    expect(rows[2]).toMatchObject({ fontMm: 7.2 });
    // Zonen-Etiketten kennen nur Name, „Lagerzone" und den eigenen Text.
    expect(fieldRows("zone", DESIGN.zone).map((row) => row.field)).toEqual(["title", "subtitle", "text"]);
    expect(fieldRows("zone", DESIGN.zone)[0]).toMatchObject({ fontMm: 7.0 });
  });

  it("zeigt bei „übereinander“ den QR-Code als Zeile an seinem Platz", () => {
    expect(fieldRows("package", STACKED).slice(0, 4).map((row) => [row.field, row.position])).toEqual([
      ["title", 0],
      ["qr", 1],
      ["best_before", 2],
      ["id", 3],
    ]);
    // Ohne split steht er oben; mehr als alle zählt wie alle.
    expect(names({ ...STACKED, qr: { side: "stacked", size: "m" } })).toBe("qr title best_before id");
    expect(names({ ...STACKED, qr: { side: "stacked", size: "m", split: 9 } })).toBe("title best_before id qr");
    expect(qrSplit({ ...STACKED, qr: { side: "stacked", size: "m", split: 9 } })).toBe(3);
    // Daneben gehört er nicht in die Liste, auch nicht mit einem übrig gebliebenen split.
    expect(names({ ...LAYOUT, qr: { side: "right", size: "m", split: 2 } })).toBe("title best_before id");
    expect(qrSplit({ ...LAYOUT, qr: { side: "right", size: "m", split: 2 } })).toBe(0);
  });

  it("schaltet an (ans Ende, mit Vorgabe, ohne die Angaben seit 0.8.0) und aus", () => {
    const on = toggleField(LAYOUT, "zone", true);
    expect(on.fields.at(-1)).toEqual({ field: "zone", size: "s", lines: null });
    expect(toggleField(on, "zone", true)).toBe(on);
    expect(toggleField(on, "best_before", false).fields.map((field) => field.field)).toEqual(["title", "id", "zone"]);
    expect(newField("title")).toEqual({ field: "title", size: "m", lines: 2 });
    expect(newField("id")).toEqual({ field: "id", size: "m", lines: null });
    // Keine Vorgabe wird ausdrücklich gesetzt, auch nicht am QR-Code oder an der Gestaltung.
    expect(JSON.stringify(on)).not.toMatch(/size_mm|module_px|split|turned/);
  });

  it("zieht split mit, wenn ein Feld über dem QR-Code aus- oder eingeschaltet wird", () => {
    // Über dem QR-Code aus: Er bleibt unter den übrigen Feldern, die über ihm standen.
    const titleOff = toggleField(STACKED, "title", false);
    expect(names(titleOff)).toBe("qr best_before id");
    expect(titleOff.qr).toEqual({ side: "stacked", size: "m" });
    const middle: LabelLayout = { ...STACKED, qr: { side: "stacked", size: "m", split: 2 } };
    expect(names(toggleField(middle, "title", false))).toBe("best_before qr id");
    expect(toggleField(middle, "title", false).qr.split).toBe(1);
    // Unter dem QR-Code aus: Nichts verschiebt sich.
    expect(names(toggleField(middle, "id", false))).toBe("title best_before qr");
    expect(toggleField(middle, "id", false).qr.split).toBe(2);
    // An: Das Feld kommt ans Ende der Texte; der QR-Code bleibt, wo er ist.
    expect(names(toggleField(middle, "zone", true))).toBe("title best_before qr id zone");
    expect(names(toggleField({ ...STACKED, qr: { side: "stacked", size: "m" } }, "zone", true))).toBe("qr title best_before id zone");
    // Ganz unten bleibt er ganz unten, auch nach dem neuen Feld.
    const bottom: LabelLayout = { ...STACKED, qr: { side: "stacked", size: "m", split: 3 } };
    expect(names(toggleField(bottom, "zone", true))).toBe("title best_before id zone qr");
    expect(names(toggleField(toggleField(bottom, "id", false), "zone", true))).toBe("title best_before zone qr");
    // Daneben gibt es kein split, und es entsteht keins.
    expect(toggleField(LAYOUT, "title", false).qr).toEqual(LAYOUT.qr);
    expect(toggleField(LAYOUT, "zone", true).qr).toEqual(LAYOUT.qr);
  });

  it("ordnet mit Pfeilen um, bei „übereinander“ auch den QR-Code, nie über den Rand hinaus", () => {
    expect(names(moveLine(LAYOUT, "id", -1))).toBe("title id best_before");
    expect(names(moveLine(LAYOUT, "title", 1))).toBe("best_before title id");
    expect(moveLine(LAYOUT, "title", -1)).toBe(LAYOUT);
    expect(moveLine(LAYOUT, "id", 1)).toBe(LAYOUT);
    expect(moveLine(LAYOUT, "zone", 1)).toBe(LAYOUT);
    // Daneben ist der QR-Code keine Zeile.
    expect(moveLine(LAYOUT, "qr", 1)).toBe(LAYOUT);

    // Der QR-Code wandert zwischen die Texte, ganz nach unten, ganz nach oben.
    const down = moveLine(STACKED, "qr", 1);
    expect(names(down)).toBe("title best_before qr id");
    expect(down.qr.split).toBe(2);
    const bottom = moveLine(down, "qr", 1);
    expect(names(bottom)).toBe("title best_before id qr");
    expect(bottom.qr.split).toBe(3);
    expect(moveLine(bottom, "qr", 1)).toBe(bottom);
    const top = moveLine(STACKED, "qr", -1);
    expect(names(top)).toBe("qr title best_before id");
    // Ganz oben ist split 0, und 0 gilt wie null: Die Angabe fällt weg.
    expect(top.qr).toEqual({ side: "stacked", size: "m" });
    // Ein Feld, das am QR-Code vorbeigeht, ändert nur split; die Felder behalten ihre Reihenfolge.
    const titleDown = moveLine(STACKED, "title", 1);
    expect(names(titleDown)).toBe("qr title best_before id");
    expect(titleDown.fields).toEqual(STACKED.fields);
    const idUp = moveLine(moveLine(STACKED, "id", -1), "id", -1);
    expect(names(idUp)).toBe("title id qr best_before");
    expect(idUp.qr.split).toBe(2);
  });

  it("wechselt die Lage: links und rechts ohne split, übereinander mit dem QR-Code oben", () => {
    expect(setQrSide(STACKED, "right").qr).toEqual({ side: "right", size: "m" });
    expect(setQrSide({ ...STACKED, qr: { ...STACKED.qr, module_px: 8 } }, "left").qr).toEqual({ side: "left", size: "m", module_px: 8 });
    const stacked = setQrSide(LAYOUT, "stacked");
    expect(stacked.qr).toEqual({ side: "stacked", size: "l" });
    expect(names(stacked)).toBe("qr title best_before id");
  });

  it("setzt beim Namen 1 bis 3 Zeilen", () => {
    expect(setTitleLines(LAYOUT, 3).fields[0]?.lines).toBe(3);
    expect(setTitleLines(LAYOUT, 9).fields[0]?.lines).toBe(3);
    expect(setTitleLines(LAYOUT, 0).fields[0]?.lines).toBe(1);
  });
});

describe("Schrift und QR-Code in mm", () => {
  it("nimmt die Stufen aus dem Vertrag", () => {
    expect(stageFontMm("package", "title", "m")).toBe(4.2);
    expect(stageFontMm("package", "id", "s")).toBe(4.8);
    expect(stageFontMm("zone", "title", "l")).toBe(7.0);
    expect(stageFontMm("zone", "subtitle", "m")).toBe(3.2);
    expect(stageModulePx("package", "m")).toBe(9);
    expect(stageModulePx("zone", "l")).toBe(8);
    expect(fontMm("package", { field: "brand", size: "s", size_mm: null })).toBe(2.4);
    expect(fontMm("package", { field: "brand", size: "s", size_mm: 5 })).toBe(5);
    expect(modulePx("package", { size: "s" })).toBe(6);
    expect(modulePx("zone", { size: "s", module_px: 12 })).toBe(12);
  });

  it("setzt die Schrift in Schritten von 0,2 mm zwischen 2,0 und 12,0; auf der Stufe fällt size_mm weg", () => {
    const larger = setFieldFontMm(LAYOUT, "package", "title", 4.2 + 0.2);
    expect(larger.fields[0]).toEqual({ field: "title", size: "m", lines: 2, size_mm: 4.4 });
    expect(setFieldFontMm(LAYOUT, "package", "title", 4.33).fields[0]?.size_mm).toBe(4.4);
    expect(setFieldFontMm(LAYOUT, "package", "title", 1).fields[0]?.size_mm).toBe(2);
    expect(setFieldFontMm(LAYOUT, "package", "title", 30).fields[0]?.size_mm).toBe(12);
    // Zurück auf 4,2 mm (die Stufe „mittel“ des Namens): wie unberührt.
    expect(setFieldFontMm(larger, "package", "title", 4.2)).toEqual(LAYOUT);
    // Die anderen Felder bleiben, wie sie sind.
    expect(larger.fields.slice(1)).toEqual(LAYOUT.fields.slice(1));
  });

  it("setzt den QR-Code in ganzen Punkten je Modul ab 6; auf der Stufe fällt module_px weg", () => {
    expect(setQrModulePx(LAYOUT, "package", 8).qr).toEqual({ side: "left", size: "l", module_px: 8 });
    expect(setQrModulePx(LAYOUT, "package", 3).qr.module_px).toBe(6);
    expect(setQrModulePx(LAYOUT, "package", 40).qr.module_px).toBe(24);
    expect(setQrModulePx(LAYOUT, "package", 7.6).qr.module_px).toBe(8);
    // 11 Punkte ist die Stufe „groß“ der Packung.
    expect(setQrModulePx(setQrModulePx(LAYOUT, "package", 8), "package", 11)).toEqual(LAYOUT);
  });

  it("lässt module_px auf den Punkten der Stufe nur weg, wo das Feld der Stufe auf das Papier passt", () => {
    // Die Vorgabe auf 62 mm bei 29 mm Länge: Die Felder der Stufen (24 und 27 mm) passen, es gilt die Stufe.
    expect(setQrModulePx(setQrModulePx(STANDARD.package, "package", 10, paper("62")), "package", 9, paper("62"))).toEqual(STANDARD.package);
    expect(setQrModulePx(setQrModulePx(STANDARD.zone, "zone", 7, paper("62")), "zone", 8, paper("62"))).toEqual(STANDARD.zone);
    // 62 × 29 mm gestanzt ist 22,9 mm hoch: Das Feld der Stufe „mittel“ (24 mm) passt nicht, mit module_px 9 (20,6 mm) schon.
    const dieCut: LabelLayout = { ...STANDARD.package, length_mm: null };
    expect(setQrModulePx(dieCut, "package", 9, paper("62x29")).qr).toEqual({ side: "left", size: "m", module_px: 9 });
    expect(setQrModulePx(setQrModulePx(dieCut, "package", 8, paper("62x29")), "package", 9, paper("62x29")).qr).toEqual({ side: "left", size: "m", module_px: 9 });
    // Die Zone auf der 29-mm-Rolle bei 50 mm Länge (25,9 mm hoch): Die Stufe „groß“ (27 mm) passt nicht, 8 Punkte (23,7 mm) schon.
    expect(setQrModulePx({ ...STANDARD.zone, length_mm: 50 }, "zone", 8, paper("29")).qr).toEqual({ side: "left", size: "l", module_px: 8 });
    // Übereinander braucht das Feld 0,5 mm Rand oben und unten: Bei 25 mm Länge passt die Stufe der Packung (24 mm) gerade
    // noch, die der Zone (27 mm) nicht.
    expect(setQrModulePx({ ...STANDARD.package, length_mm: 25, qr: { side: "stacked", size: "m" } }, "package", 9, paper("62")).qr).toEqual({ side: "stacked", size: "m" });
    expect(setQrModulePx({ ...STANDARD.zone, length_mm: 25, qr: { side: "stacked", size: "l" } }, "zone", 8, paper("62")).qr).toEqual({ side: "stacked", size: "l", module_px: 8 });
  });

  it("entscheidet nach Länge, Drehung und Lage neu, mit dem Wert, auf dem der Regler steht", () => {
    const zone = STANDARD.zone;
    // Schon so, wie es sein soll: dieselbe Gestaltung.
    expect(refitQr(zone, "zone", paper("62"))).toBe(zone);
    // 25 mm lang: kürzer als das Feld der Stufe (27 mm). Der Regler bleibt auf 8 Punkten, jetzt als module_px.
    const short = refitQr({ ...zone, length_mm: 25 }, "zone", paper("62"));
    expect(short.qr).toEqual({ side: "left", size: "l", module_px: 8 });
    expect(modulePx("zone", short.qr)).toBe(8);
    // 28 mm lang (27,9 mm hoch): Die Stufe passt wieder, module_px fällt weg.
    const fits = refitQr({ ...short, length_mm: 28 }, "zone", paper("62"));
    expect(fits).toEqual({ ...zone, length_mm: 28 });
    // Gedreht ist es 27,9 mm breit: Daneben fehlt der Rand an der Seite, übereinander passt die Stufe.
    const turned = refitQr(setTurned(fits, true), "zone", paper("62"));
    expect(turned.qr).toEqual({ side: "left", size: "l", module_px: 8 });
    expect(refitQr(setQrSide(turned, "stacked"), "zone", paper("62")).qr).toEqual({ side: "stacked", size: "l" });
    // Ein eigener Wert bleibt, wie er ist; ohne Papier gilt die Stufe.
    const own = setQrModulePx(zone, "zone", 7, paper("62"));
    expect(refitQr({ ...own, length_mm: 25 }, "zone", paper("62")).qr.module_px).toBe(7);
    expect(refitQr(short, "zone", undefined).qr).toEqual({ side: "left", size: "l" });
  });

  it("zeigt die Kante des QR-Codes ohne Ruhezone, deutsch mit Komma", () => {
    // Packung auf 62 mm bei 29 mm Länge: 6 bis 12 Punkte je Modul (docs/plan-0.8.md, Teil 3).
    expect([6, 7, 8, 9, 10, 11, 12].map((px) => formatMm(qrEdgeMm("package", px)))).toEqual(["10,7 mm", "12,4 mm", "14,2 mm", "16,0 mm", "17,8 mm", "19,6 mm", "21,3 mm"]);
    expect(formatMm(qrEdgeMm("zone", 6))).toBe("14,7 mm");
    expect(formatMm(4.2)).toBe("4,2 mm");
    expect(formatMm(12)).toBe("12,0 mm");
  });

  it("endet beim QR-Regler, wo der QR-Code samt Ruhezone nicht mehr aufs Etikett passt", () => {
    // Ohne Papier: je Art, was auf die breiteste Rolle passt.
    expect(maxModulePx("package", undefined, LAYOUT)).toBe(24);
    expect(maxModulePx("zone", undefined, LAYOUT)).toBe(19);
    // 62 mm bei 29 mm Länge: 6 bis 12; auf der 29-mm-Rolle bei 50 mm Länge sechs Größen (6 bis 11).
    expect(maxModulePx("package", paper("62"), LAYOUT)).toBe(12);
    expect(maxModulePx("package", paper("29"), { ...LAYOUT, length_mm: 50 })).toBe(11);
    // Auch die größte geht hinaus: 11 Punkte sind dort module_px, denn das Feld der Stufe „groß“ (28 mm) passt nicht.
    expect(setQrModulePx({ ...LAYOUT, length_mm: 50 }, "package", 11, paper("29")).qr.module_px).toBe(11);
    expect(maxModulePx("zone", paper("62"), LAYOUT)).toBe(9);
    // Übereinander und gedreht zählt die andere Richtung.
    expect(maxModulePx("package", paper("62"), STACKED)).toBe(12);
    expect(maxModulePx("package", paper("62"), { ...LAYOUT, turned: true })).toBe(12);
    expect(maxModulePx("package", paper("29"), { ...STACKED, length_mm: 50, turned: true })).toBe(11);
    // Groß genug: die Grenze der Art.
    expect(maxModulePx("package", paper("62"), { ...LAYOUT, length_mm: 100 })).toBe(24);
    expect(maxModulePx("zone", paper("62"), { ...LAYOUT, length_mm: 100 })).toBe(19);
  });
});

describe("Papier und Drehen", () => {
  it("gibt gestanzten Etiketten ihre feste Länge und Endlosrollen danach eine Länge zurück", () => {
    const dieCut = withPaper(DESIGN, paper("62x29"), PAPERS);
    expect(dieCut).toMatchObject({ paper: "62x29", package: { length_mm: null }, zone: { length_mm: null } });
    // Von 29 × 90 gestanzt auf 29 mm endlos: Das Etikett bleibt 90 mm lang.
    const tall = withPaper({ ...dieCut, paper: "29x90" }, paper("29"), PAPERS);
    expect(tall).toMatchObject({ paper: "29", package: { length_mm: 90 }, zone: { length_mm: 90 } });
    // Zwischen Endlosrollen bleibt die Länge.
    expect(withPaper({ ...DESIGN, package: { ...LAYOUT, length_mm: 50 } }, paper("29"), PAPERS).package.length_mm).toBe(50);
    // Gedreht bleibt gedreht. Wo die QR-Stufen auch auf dem neuen Papier passen, kommen keine neuen Angaben dazu.
    expect(withPaper({ ...DESIGN, package: setTurned(LAYOUT, true) }, paper("29"), PAPERS).package.turned).toBe(true);
    expect(JSON.stringify(withPaper(DESIGN, paper("62x100"), PAPERS))).not.toMatch(/size_mm|module_px|split|turned/);
    expect(JSON.stringify(withPaper({ ...STANDARD, paper: "62x100" }, paper("62"), PAPERS))).not.toMatch(/size_mm|module_px|split|turned/);
  });

  it("lässt den QR-Regler beim Papierwechsel, wo er steht: module_px nur, wo die Stufe nicht passt, zurück wieder ohne", () => {
    // Auf 62 × 29 mm gestanzt (22,9 mm hoch) passen die Felder der Stufen (24 und 27 mm) nicht: Ihre Punkte gelten als module_px.
    const dieCut = withPaper(STANDARD, paper("62x29"), PAPERS);
    expect(dieCut.package.qr).toEqual({ side: "left", size: "m", module_px: 9 });
    expect(dieCut.zone.qr).toEqual({ side: "left", size: "l", module_px: 8 });
    expect([modulePx("package", dieCut.package.qr), modulePx("zone", dieCut.zone.qr)]).toEqual([9, 8]);
    // Zurück auf 62 mm endlos: Die Stufen passen wieder, und es ist dieselbe Gestaltung wie vorher.
    expect(withPaper(dieCut, paper("62"), PAPERS)).toEqual(STANDARD);
    expect(sameDesign(withPaper({ ...STANDARD, package: filled(STANDARD.package), zone: filled(STANDARD.zone) }, paper("62x29"), PAPERS), dieCut)).toBe(true);
    // Auf der 29-mm-Rolle passt nur die Stufe der Packung („mittel“, 24 mm), die der Zone („groß“, 27 mm) nicht.
    const narrow = withPaper(dieCut, paper("29"), PAPERS);
    expect([narrow.package.qr, narrow.zone.qr]).toEqual([
      { side: "left", size: "m" },
      { side: "left", size: "l", module_px: 8 },
    ]);
    // Ein eigener Wert bleibt bei jedem Papier.
    const own = { ...STANDARD, package: setQrModulePx(STANDARD.package, "package", 7, paper("62")) };
    expect(withPaper(own, paper("62x29"), PAPERS).package.qr.module_px).toBe(7);
    expect(withPaper(withPaper(own, paper("62x29"), PAPERS), paper("62"), PAPERS)).toEqual(own);
  });

  it("weiß, wann das Papier dreht", () => {
    expect(isRotated(paper("62"), { length_mm: 62 })).toBe(false);
    expect(isRotated(paper("62"), { length_mm: 63 })).toBe(true);
    expect(isRotated(paper("29"), { length_mm: 29 })).toBe(false);
    expect(isRotated(paper("29x90"), { length_mm: null })).toBe(true);
  });

  it("rechnet die Fläche wie der Server, gedreht mit getauschten Seiten", () => {
    // Grenzfall: 29 mm endlos bei 27 mm Länge ist schon ungedreht hochkant.
    expect(labelArea(paper("29"), { length_mm: 27 })).toEqual({ width_px: 306, height_px: 318, width_mm: 25.9, height_mm: 26.9, rotate: 0 });
    expect(labelArea(paper("29"), { length_mm: 27, turned: true })).toEqual({ width_px: 318, height_px: 306, width_mm: 26.9, height_mm: 25.9, rotate: 90 });
    // 29 mm bei 50 mm Länge: das Papier dreht, gedreht steht es hochkant (25,9 × 50 mm).
    expect(labelArea(paper("29"), { length_mm: 50 })).toMatchObject({ width_mm: 50, height_mm: 25.9, rotate: 90 });
    expect(labelArea(paper("29"), { length_mm: 50, turned: true })).toMatchObject({ width_mm: 25.9, height_mm: 50, rotate: 0 });
    expect(labelArea(paper("62"), { length_mm: 29, turned: true })).toMatchObject({ width_px: 342, height_px: 696, width_mm: 29, height_mm: 58.9, rotate: 90 });
    expect(labelArea(paper("62x29"), { length_mm: null })).toMatchObject({ width_mm: 58.9, height_mm: 22.9, rotate: 0 });
  });

  it("sagt unter dem Schalter, wie das Etikett gedreht liegt", () => {
    expect(turnedText(paper("62"), { length_mm: 29 })).toBe("Gedreht steht es hochkant, 29 mm breit und 58,9 mm hoch.");
    expect(turnedText(paper("29"), { length_mm: 50 })).toBe("Gedreht steht es hochkant, 25,9 mm breit und 50 mm hoch.");
    expect(turnedText(paper("29"), { length_mm: 27 })).toBe("Gedreht liegt es quer, 26,9 mm breit und 25,9 mm hoch.");
  });

  it("schaltet das Drehen an und aus; aus heißt ohne Angabe", () => {
    expect(setTurned(LAYOUT, true)).toEqual({ ...LAYOUT, turned: true });
    expect(setTurned(setTurned(LAYOUT, true), false)).toEqual(LAYOUT);
    expect("turned" in setTurned(filled(LAYOUT), false)).toBe(false);
  });

  it("bestimmt das Format der Vorlagen: 1, 2 oder 3", () => {
    expect(designFormat(DESIGN, paper("62"))).toBe(1);
    expect(designFormat(DESIGN, undefined)).toBe(1);
    expect(designFormat({ ...DESIGN, zone: { ...DESIGN.zone, length_mm: 70 } }, paper("62"))).toBe(2);
    expect(designFormat({ ...DESIGN, paper: "29" }, paper("29"))).toBe(2);
    expect(designFormat({ ...DESIGN, paper: "62x29" }, paper("62x29"))).toBe(2);
    // Gedreht ergibt immer Format 3, auch nur eine Etikettenart und auch auf der 62-mm-Rolle.
    expect(designFormat({ ...DESIGN, package: setTurned(LAYOUT, true) }, paper("62"))).toBe(3);
    expect(designFormat({ ...DESIGN, paper: "29", zone: setTurned(DESIGN.zone, true) }, paper("29"))).toBe(3);
    expect(designFormat({ ...DESIGN, package: setTurned(LAYOUT, true) }, undefined)).toBe(3);
    // Übereinander und Größen in mm ändern das Format nicht.
    expect(designFormat({ ...DESIGN, package: setQrModulePx(STACKED, "package", 8) }, paper("62"))).toBe(1);
    expect(designFormat({ ...DESIGN, package: filled(LAYOUT), zone: filled(DESIGN.zone) }, paper("62"))).toBe(1);
  });

  it("vergleicht eine eingelegte Rolle mit dem Papier", () => {
    expect(rollFits({ id: "62", kind: "endless", width_mm: 62, length_mm: null }, paper("62"))).toBe(true);
    expect(rollFits({ id: "62", kind: "endless", width_mm: 62, length_mm: null }, paper("62x29"))).toBe(false);
    // Ohne Kennung über Art und Maße.
    expect(rollFits({ id: null, kind: "die_cut", width_mm: 62, length_mm: 29 }, paper("62x29"))).toBe(true);
    expect(rollFits({ id: null, kind: "endless", width_mm: 29, length_mm: null }, paper("62"))).toBe(false);
  });
});

describe("Senden und Vergleichen", () => {
  it("lässt die Angaben seit 0.8.0 weg, die ihrer Vorgabe gleichen", () => {
    // Die Vorgabe geht ohne die neuen Schlüssel hinaus, auch wenn der Server sie ausdrücklich geliefert hat.
    const plain = withoutDefaults({ ...DESIGN, package: filled(LAYOUT), zone: filled(DESIGN.zone) });
    expect(plain).toEqual(DESIGN);
    expect(JSON.stringify(plain)).not.toMatch(/size_mm|module_px|split|turned/);
    // Ohne neue Angaben bleibt die Gestaltung Zeichen für Zeichen, wie sie war.
    expect(JSON.stringify(withoutDefaults(DESIGN))).toBe(JSON.stringify(DESIGN));
  });

  it("schickt, was abweicht, und split nur bei „übereinander“", () => {
    const own: LabelLayout = {
      ...filled(STACKED),
      qr: { side: "stacked", size: "m", module_px: 8, split: 1 },
      fields: [{ field: "title", size: "m", lines: 2, size_mm: 5.6 }, ...filled(STACKED).fields.slice(1)],
      turned: true,
    };
    const sent = layoutWithoutDefaults(own);
    expect(sent).toEqual({ ...STACKED, qr: { side: "stacked", size: "m", module_px: 8, split: 1 }, fields: [{ field: "title", size: "m", lines: 2, size_mm: 5.6 }, ...STACKED.fields.slice(1)], turned: true });
    // Links und rechts verwirft der Server split: Es geht gar nicht erst hinaus.
    expect(layoutWithoutDefaults({ ...own, qr: { side: "left", size: "m", split: 2 } }).qr).toEqual({ side: "left", size: "m" });
    // Übereinander ohne split (null): ohne die Angabe.
    expect(layoutWithoutDefaults({ ...own, qr: { side: "stacked", size: "m", module_px: null, split: null } }).qr).toEqual({ side: "stacked", size: "m" });
    // Zweimal angewandt ändert sich nichts mehr.
    expect(layoutWithoutDefaults(sent)).toEqual(sent);
  });

  it("vergleicht Gestaltungen nach Inhalt: fehlende Angaben wie ihre Vorgabe", () => {
    expect(sameDesign(DESIGN, JSON.parse(JSON.stringify(DESIGN)) as LabelDesign)).toBe(true);
    const withoutLines = { ...DESIGN, package: { ...LAYOUT, fields: LAYOUT.fields.map(({ lines, ...rest }) => (lines === null ? rest : { ...rest, lines })) } };
    expect(sameDesign(DESIGN, withoutLines)).toBe(true);
    expect(sameDesign(DESIGN, { ...DESIGN, package: { ...LAYOUT, text: "x" } })).toBe(false);
    expect(sameDesign(DESIGN, null)).toBe(false);
    // Die Antwort eines Servers 0.8.0 mit allen Angaben gleicht dem Entwurf ohne sie: nicht geändert.
    expect(sameDesign({ ...DESIGN, package: filled(LAYOUT), zone: filled(DESIGN.zone) }, DESIGN)).toBe(true);
    expect(sameDesign({ ...DESIGN, package: filled(STACKED) }, { ...DESIGN, package: STACKED })).toBe(true);
    // split zählt nur bei „übereinander“, dort null wie 0.
    expect(sameDesign({ ...DESIGN, package: { ...LAYOUT, qr: { side: "left", size: "l", split: 3 } } }, DESIGN)).toBe(true);
    expect(sameDesign({ ...DESIGN, package: { ...STACKED, qr: { side: "stacked", size: "m", split: 0 } } }, { ...DESIGN, package: { ...STACKED, qr: { side: "stacked", size: "m" } } })).toBe(true);
    expect(sameDesign({ ...DESIGN, package: STACKED }, { ...DESIGN, package: { ...STACKED, qr: { side: "stacked", size: "m" } } })).toBe(false);
  });

  it("sieht jede einzelne neue Angabe als Änderung", () => {
    const base = { ...DESIGN, package: filled(LAYOUT), zone: filled(DESIGN.zone) };
    expect(sameDesign(base, { ...DESIGN, package: setTurned(LAYOUT, true) })).toBe(false);
    expect(sameDesign(base, { ...DESIGN, zone: setTurned(DESIGN.zone, true) })).toBe(false);
    expect(sameDesign(base, { ...DESIGN, package: setQrModulePx(LAYOUT, "package", 7) })).toBe(false);
    expect(sameDesign(base, { ...DESIGN, package: setFieldFontMm(LAYOUT, "package", "id", 6) })).toBe(false);
    expect(sameDesign(base, { ...DESIGN, package: setQrSide(LAYOUT, "stacked") })).toBe(false);
  });
});

describe("Sätze des Servers", () => {
  it("liest aus der Stelle eines 422, welche Gestaltung gemeint ist", () => {
    expect(layoutOfProblem({ errors: [{ loc: ["body", "zone", "qr", "size"], msg: "…", type: "label_design" }] })).toBe("zone");
    expect(layoutOfProblem({ errors: [{ loc: ["body", "package", "qr", "module_px"], msg: "…", type: "label_design" }] })).toBe("package");
    expect(layoutOfProblem({ errors: [{ loc: ["body", "package", "fields", "2"] }] })).toBe("package");
    expect(layoutOfProblem({ errors: [{ loc: ["body", "paper"] }] })).toBeNull();
    expect(layoutOfProblem({ errors: [{ loc: ["body", "layout", "qr"] }] })).toBeNull();
    expect(layoutOfProblem({ status: 422 })).toBeNull();
    expect(layoutOfProblem({ errors: "kaputt" })).toBeNull();
  });
});
