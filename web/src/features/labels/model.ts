/**
 * Etiketten gestalten: die reine Logik der Seite, ohne React (docs/plan-0.5.md, 1; seit 0.8.0
 * docs/plan-0.8.md, Teil 3).
 *
 * Eine Gestaltung (`LabelDesign`) hat ein Papier für alle Drucker und je Etikettenart ein
 * `LabelLayout`. Die Felder darin stehen in der Reihenfolge auf dem Etikett; was fehlt, ist aus.
 * Die Seite zeigt erst die eingeschalteten Felder in dieser Reihenfolge, darunter die übrigen.
 *
 * Seit 0.8.0 gibt es Angaben, die ein Server vor 0.8.0 nicht kennt: `turned`, `qr.module_px`,
 * `qr.split` und `fields[].size_mm`. Die Seite setzt sie nie auf ihre Vorgabe, sondern lässt sie dann
 * weg, und schickt sie nur, wenn sie abweichen (`withoutDefaults`). Zwei Gründe: Nach dem Rückweg des
 * Updaters lehnt ein Server 0.7.x sie ab, auch mit dem Vorgabewert, während ein offener Tab noch diese
 * App hält; und nur eine Gestaltung, die der Vorgabe genau gleicht, behält die mitgelieferten Vorlagen.
 * Steht ein Regler auf dem Wert seiner Stufe, gilt die Stufe; beim QR-Code nur, wo sie passt
 * (`setQrModulePx`). Wo nicht, lehnt auch ein Server 0.7.x die Gestaltung ab.
 */
import {
  LABEL_FONT_MM_MAX,
  LABEL_FONT_MM_MIN,
  LABEL_FONT_MM_STAGES,
  LABEL_FONT_MM_STEP,
  LABEL_QR_MODULE_PX_MAX,
  LABEL_QR_MODULE_PX_MIN,
  LABEL_QR_MODULES,
  LABEL_QR_QUIET_MODULES,
  LABEL_QR_STAGE_MM,
  LABEL_QR_STAGE_MODULE_PX,
  type LabelDesign,
  type LabelField,
  type LabelFieldName,
  type LabelKind,
  type LabelLayout,
  type LabelPaper,
  type LabelQr,
  type LabelQrSide,
  type LabelSize,
  type ServicePaper,
} from "@/contract";

/**
 * Grenzen und Takt aus dem Vertrag des Servers (server/stowly/contract/api.py: `LABEL_LENGTH_MIN_MM`,
 * `LABEL_LENGTH_MAX_MM`, `LABEL_TITLE_LINES_MAX`, `LABEL_PREVIEW_DEBOUNCE_MS`, `LABEL_PREVIEWS_AT_ONCE`).
 * Sie stehen nicht in api.gen.ts; der Papier-Katalog kommt vom Server, das schont das Bündel.
 */
export const LENGTH_MIN_MM = 25;
export const LENGTH_MAX_MM = 100;
export const TITLE_LINES_MAX = 3;
export const PREVIEW_DEBOUNCE_MS = 300;
export const PREVIEWS_AT_ONCE = 2;

/** Die Länge auf einer Endlosrolle, wenn vorher kein Wert da war (die Vorgabe: 29 mm). */
export const DEFAULT_LENGTH_MM = 29;

const DPI = 300;
const MM_PER_INCH = 25.4;
/** Abstand des QR-Codes zum Rand links und rechts in mm (`SIDE_MM` in server/stowly/labels.py). */
const SIDE_MM = 0.5;
/** Druckbare Breite der breitesten Rolle (62 mm) in Punkten: Mehr Platz für den QR-Code hat kein Papier. */
const WIDEST_PRINTABLE_PX = 696;

/** Die Felder je Etikettenart in der Reihenfolge, in der ausgeschaltete Felder unten stehen. */
export const KIND_FIELDS: Record<LabelKind, readonly LabelFieldName[]> = {
  package: ["title", "subtitle", "quantity", "brand", "best_before", "stored", "id", "zone", "text"],
  zone: ["title", "subtitle", "text"],
};

const PACKAGE_LABELS: Record<LabelFieldName, string> = {
  title: "Produktname",
  subtitle: "Größe · Marke",
  quantity: "Packungsgröße",
  brand: "Marke",
  best_before: "MHD",
  stored: "Eingelagert am",
  id: "Packungs-ID",
  zone: "Zone",
  text: "Eigener Text",
};

/** Der Name eines Felds in der Liste. */
export function fieldLabel(kind: LabelKind, field: LabelFieldName): string {
  if (kind === "zone" && field === "title") {
    return "Name der Zone";
  }
  if (kind === "zone" && field === "subtitle") {
    return "„Lagerzone“";
  }
  return PACKAGE_LABELS[field];
}

/** Lage des QR-Codes; „übereinander“ (seit 0.8.0) setzt ihn in die Spalte der Felder. */
export const SIDE_OPTIONS: readonly { value: LabelQrSide; label: string }[] = [
  { value: "left", label: "links" },
  { value: "right", label: "rechts" },
  { value: "stacked", label: "übereinander" },
];

/**
 * Ein eingeschaltetes Feld mit seiner Vorgabe: der Name mittel und zweizeilig, MHD und ID mittel, der
 * Rest klein. Ohne `size_mm`: Es gilt die Schrift der Stufe, bis jemand den Regler bewegt.
 */
export function newField(field: LabelFieldName): LabelField {
  if (field === "title") {
    return { field, size: "m", lines: 2 };
  }
  return { field, size: field === "best_before" || field === "id" ? "m" : "s", lines: null };
}

// ------------------------------------------------------------------------------------------
// Schrift und QR-Code in mm (seit 0.8.0)
// ------------------------------------------------------------------------------------------

/** Eine Zahl auf eine Nachkommastelle, ohne Reste der Gleitkommarechnung (4,2 + 0,2 = 4,4). */
function tenths(value: number): number {
  return Math.round(value * 10) / 10;
}

/** Die Schrift einer Stufe in mm (`LABEL_FONT_MM_STAGES`): Dort steht der Regler, solange `size_mm` fehlt. */
export function stageFontMm(kind: LabelKind, field: LabelFieldName, size: LabelSize): number {
  const table: Partial<Record<LabelFieldName, Record<LabelSize, number>>> = LABEL_FONT_MM_STAGES[kind];
  // Zonen-Etiketten kennen nur drei Felder; ein anderes gibt es dort nicht (der Server lehnt es ab).
  return (table[field] ?? LABEL_FONT_MM_STAGES.package[field])[size];
}

/** Die Schrift eines Felds in mm: die eigene oder die ihrer Stufe. */
export function fontMm(kind: LabelKind, entry: Pick<LabelField, "field" | "size" | "size_mm">): number {
  return entry.size_mm ?? stageFontMm(kind, entry.field, entry.size);
}

/**
 * Setzt die Schrift eines Felds in Schritten von 0,2 mm. Steht der Regler wieder auf dem Wert der
 * Stufe, gilt wieder die Stufe: `size_mm` fällt weg, und die Vorlage bleibt, wie sie war.
 */
export function setFieldFontMm(layout: LabelLayout, kind: LabelKind, field: LabelFieldName, mm: number): LabelLayout {
  const steps = Math.round((mm - LABEL_FONT_MM_MIN) / LABEL_FONT_MM_STEP);
  const value = Math.min(LABEL_FONT_MM_MAX, Math.max(LABEL_FONT_MM_MIN, tenths(LABEL_FONT_MM_MIN + steps * LABEL_FONT_MM_STEP)));
  return {
    ...layout,
    fields: layout.fields.map((entry) => {
      if (entry.field !== field) {
        return entry;
      }
      const rest = omit(entry, ["size_mm"]);
      return Math.abs(value - stageFontMm(kind, field, entry.size)) < 1e-6 ? rest : { ...rest, size_mm: value };
    }),
  };
}

/** Punkte je Modul der QR-Stufe (`LABEL_QR_STAGE_MODULE_PX`): Dort steht der Regler, solange `module_px` fehlt. */
export function stageModulePx(kind: LabelKind, size: LabelSize): number {
  return LABEL_QR_STAGE_MODULE_PX[kind][size];
}

/** Punkte je Modul des QR-Codes: die eigenen oder die seiner Stufe. */
export function modulePx(kind: LabelKind, qr: Pick<LabelQr, "size" | "module_px">): number {
  return qr.module_px ?? stageModulePx(kind, qr.size);
}

/** Kante des QR-Codes ohne Ruhezone in mm: Module × Punkte je Modul bei 300 dpi (8 Punkte: 14,2 mm). */
export function qrEdgeMm(kind: LabelKind, px: number): number {
  return (LABEL_QR_MODULES[kind] * px * MM_PER_INCH) / DPI;
}

/**
 * Das Feld des QR-Codes samt Ruhezone in mm der Zeichenfläche, wie `qr_field_mm` beim Server: so groß,
 * dass der Renderer genau `px` Punkte je Modul zeichnet, auf 0,01 mm aufgerundet. Die Fläche ist auf
 * 0,1 mm gerundet; gerechnet wird mit ihrem Maßstab, nicht mit genau 300 dpi.
 */
function qrFieldMm(kind: LabelKind, px: number, area: LabelArea): number {
  const modules = LABEL_QR_MODULES[kind] + 2 * LABEL_QR_QUIET_MODULES;
  const scale = Math.min(area.width_px / area.width_mm, area.height_px / area.height_mm);
  let size = Math.ceil(((modules * px) / scale) * 100 - 1e-6) / 100;
  while (Math.floor((size * scale) / modules + 1e-6) < px) {
    size = Math.round((size + 0.01) * 100) / 100;
  }
  return size;
}

/**
 * Passt das Feld des QR-Codes in die Fläche? Wie `_qr_fits` beim Server: daneben so hoch wie das Etikett
 * und mit 0,5 mm Rand an der Seite; übereinander so breit wie das Etikett und mit 0,5 mm Rand oben oder unten.
 */
function qrFits(size: number, area: LabelArea, stacked: boolean): boolean {
  const [centered, anchored] = stacked ? [area.width_mm, area.height_mm] : [area.height_mm, area.width_mm];
  return size <= centered + 1e-9 && size + 2 * SIDE_MM <= anchored + 1e-9;
}

/**
 * Passt das Feld der QR-Stufe (`LABEL_QR_STAGE_MM`) in diese Lage, wie beim Server ohne `module_px`? Es ist
 * größer als das Feld mit `module_px` auf denselben Punkten, denn die Stufen haben mehr Ruhezone.
 */
function stageFits(kind: LabelKind, paper: LabelPaper, layout: Pick<LabelLayout, "length_mm" | "turned" | "qr">): boolean {
  return qrFits(LABEL_QR_STAGE_MM[kind][layout.qr.size], labelArea(paper, layout), layout.qr.side === "stacked");
}

/**
 * Setzt die Punkte je Modul des QR-Codes (ab 6: Kleiner liest die Hauptkamera aus der Nähe nicht
 * sicher). Wie bei der Schrift fällt `module_px` auf dem Wert der Stufe weg, aber nur, wo das Feld der
 * Stufe auf diesem Papier in diese Lage passt: Dann gilt die Stufe, und die Vorlage bleibt, wie sie war.
 * Wo es nicht passt, lehnte der Server die Stufe ab, auch wenn derselbe Wert mit `module_px` passt; dort
 * bleibt `module_px`. Ohne Papier gilt die Stufe.
 */
export function setQrModulePx(layout: LabelLayout, kind: LabelKind, px: number, paper?: LabelPaper): LabelLayout {
  const value = Math.min(LABEL_QR_MODULE_PX_MAX, Math.max(LABEL_QR_MODULE_PX_MIN, Math.round(px)));
  const rest = omit(layout.qr, ["module_px"]);
  const stage = value === stageModulePx(kind, layout.qr.size) && (paper === undefined || stageFits(kind, paper, layout));
  return { ...layout, qr: stage ? rest : { ...rest, module_px: value } };
}

/**
 * Nach einem anderen Papier, einer anderen Länge, Drehung oder Lage des QR-Codes: Der Regler bleibt, wo er
 * steht, und es gilt dieselbe Regel wie in `setQrModulePx` mit der neuen Fläche. Wo die Stufe jetzt passt,
 * fällt `module_px` wieder weg; wo nicht mehr, gelten ihre Punkte als `module_px`. So bedeutet der Regler
 * immer, was er zeigt. Ist schon alles so, bleibt die Gestaltung dieselbe.
 */
export function refitQr(layout: LabelLayout, kind: LabelKind, paper: LabelPaper | undefined): LabelLayout {
  const next = setQrModulePx(layout, kind, modulePx(kind, layout.qr), paper);
  return (next.qr.module_px ?? null) === (layout.qr.module_px ?? null) ? layout : next;
}

/**
 * Das Ende des QR-Reglers: das größte `module_px`, mit dem der QR-Code samt Ruhezone in dieser Lage auf
 * das Etikett passt (`qrFits`). Je Art höchstens, was auf die breiteste Rolle passt: Packung 24, Zone 19;
 * nie unter 6. Was darüber hinaus nicht passt, etwa die Felder daneben, lehnt der Server ab (`loc`
 * `qr.module_px`); die Seite zeigt seinen Satz.
 */
export function maxModulePx(kind: LabelKind, paper: LabelPaper | undefined, layout: Pick<LabelLayout, "length_mm" | "turned" | "qr">): number {
  const perKind = Math.min(LABEL_QR_MODULE_PX_MAX, Math.floor(WIDEST_PRINTABLE_PX / (LABEL_QR_MODULES[kind] + 2 * LABEL_QR_QUIET_MODULES)));
  if (paper === undefined) {
    return perKind;
  }
  const area = labelArea(paper, layout);
  if (area.width_mm <= 0 || area.height_mm <= 0) {
    return LABEL_QR_MODULE_PX_MIN;
  }
  let px = perKind;
  while (px > LABEL_QR_MODULE_PX_MIN && !qrFits(qrFieldMm(kind, px, area), area, layout.qr.side === "stacked")) {
    px -= 1;
  }
  return px;
}

/** Millimeter wie auf der Seite: eine Nachkommastelle mit Komma, etwa „4,2 mm“. */
export function formatMm(value: number): string {
  return `${value.toLocaleString("de-DE", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} mm`;
}

/** Eine Länge ohne überflüssige Null: „29“, „58,9“. */
function formatLength(value: number): string {
  return value.toLocaleString("de-DE", { maximumFractionDigits: 1 });
}

// ------------------------------------------------------------------------------------------
// Felder und QR-Code in der Liste
// ------------------------------------------------------------------------------------------

/** Was die Pfeile verschieben: ein eingeschaltetes Feld oder, bei „übereinander“, den QR-Code. */
export type LineItem = LabelFieldName | "qr";

/** Eine Zeile der Liste: ein Feld, eingeschaltet mit Platz auf dem Etikett, oder aus. */
export interface FieldRow {
  field: LabelFieldName;
  on: boolean;
  size: LabelSize;
  /** Die Schrift in mm, wie der Regler sie zeigt: die eigene (`size_mm`) oder die ihrer Stufe. */
  fontMm: number;
  /** Nur beim Namen: wie viele Zeilen. */
  lines: number | null;
  /** Platz unter den Zeilen des Etiketts (bei „übereinander“ samt QR-Code); -1 = aus. */
  position: number;
}

/** Bei „übereinander“ der QR-Code als Zeile der Liste: immer an, er wandert mit den Pfeilen wie ein Feld. */
export interface QrRow {
  field: "qr";
  position: number;
}

/**
 * Wie viele Felder über dem QR-Code stehen: bei „übereinander“ `split` (null = 0, mehr als alle zählt
 * wie alle), sonst keins.
 */
export function qrSplit(layout: Pick<LabelLayout, "qr" | "fields">): number {
  return layout.qr.side === "stacked" ? Math.min(Math.max(0, layout.qr.split ?? 0), layout.fields.length) : 0;
}

/** Die Zeilen des Etiketts von oben nach unten, bei „übereinander“ mit dem QR-Code an seinem Platz. */
export function lineOrder(layout: Pick<LabelLayout, "qr" | "fields">): LineItem[] {
  const order: LineItem[] = layout.fields.map((entry) => entry.field);
  if (layout.qr.side === "stacked") {
    order.splice(qrSplit(layout), 0, "qr");
  }
  return order;
}

/** `split` setzen; 0 gilt wie null, dann fällt die Angabe weg. */
function withSplit(qr: LabelQr, split: number): LabelQr {
  const rest = omit(qr, ["split"]);
  return split > 0 ? { ...rest, split } : rest;
}

/** Die Liste: erst die eingeschalteten Felder in ihrer Reihenfolge, bei „übereinander“ mit dem QR-Code dazwischen, dann die übrigen. */
export function fieldRows(kind: LabelKind, layout: LabelLayout): (FieldRow | QrRow)[] {
  const allowed = KIND_FIELDS[kind];
  const byName = new Map(layout.fields.map((entry) => [entry.field, entry]));
  const rows: (FieldRow | QrRow)[] = lineOrder(layout)
    .filter((item) => item === "qr" || allowed.includes(item))
    .map((item, position): FieldRow | QrRow => {
      if (item === "qr") {
        return { field: "qr", position };
      }
      const entry = byName.get(item) as LabelField;
      return { field: item, on: true, size: entry.size, fontMm: fontMm(kind, entry), lines: item === "title" ? (entry.lines ?? 1) : null, position };
    });
  for (const field of allowed) {
    if (!byName.has(field)) {
      const fresh = newField(field);
      rows.push({ field, on: false, size: fresh.size, fontMm: fontMm(kind, fresh), lines: fresh.lines ?? null, position: -1 });
    }
  }
  return rows;
}

/**
 * Schaltet ein Feld an (es kommt ans Ende der Texte) oder aus. Bei „übereinander“ bleibt der QR-Code
 * an seinem Platz zwischen den sichtbaren Feldern: Geht ein Feld über ihm aus, rückt `split` um eins
 * nach; stand er ganz unten, steht er auch mit dem neuen Feld ganz unten.
 */
export function toggleField(layout: LabelLayout, field: LabelFieldName, on: boolean): LabelLayout {
  const index = layout.fields.findIndex((entry) => entry.field === field);
  if (on === (index !== -1)) {
    return layout;
  }
  const split = qrSplit(layout);
  if (on) {
    const fields = [...layout.fields, newField(field)];
    const atBottom = layout.qr.side === "stacked" && split > 0 && split === layout.fields.length;
    return { ...layout, fields, qr: atBottom ? withSplit(layout.qr, fields.length) : layout.qr };
  }
  const fields = layout.fields.filter((entry) => entry.field !== field);
  return { ...layout, fields, qr: index < split ? withSplit(layout.qr, split - 1) : layout.qr };
}

/**
 * Verschiebt eine Zeile um einen Platz nach oben (-1) oder unten (1), nie über den Rand hinaus. Bei
 * „übereinander“ zählt der QR-Code als Zeile: Was an ihm vorbeigeht, ändert nur `split`.
 */
export function moveLine(layout: LabelLayout, item: LineItem, step: -1 | 1): LabelLayout {
  const order = lineOrder(layout);
  const index = order.indexOf(item);
  const target = index + step;
  if (index === -1 || target < 0 || target >= order.length) {
    return layout;
  }
  [order[index], order[target]] = [order[target] as LineItem, order[index] as LineItem];
  const byName = new Map(layout.fields.map((entry) => [entry.field, entry]));
  const fields = order.filter((name): name is LabelFieldName => name !== "qr").map((name) => byName.get(name) as LabelField);
  return { ...layout, fields, qr: layout.qr.side === "stacked" ? withSplit(layout.qr, order.indexOf("qr")) : layout.qr };
}

/** Lage des QR-Codes. Bei links und rechts gilt `split` nicht: Die Angabe fällt weg (der Server verwirft sie ohnehin). */
export function setQrSide(layout: LabelLayout, side: LabelQrSide): LabelLayout {
  const qr = { ...layout.qr, side };
  return { ...layout, qr: side === "stacked" ? qr : omit(qr, ["split"]) };
}

/** Um 90° drehen (seit 0.8.0). Aus heißt: Die Angabe fällt weg. */
export function setTurned(layout: LabelLayout, turned: boolean): LabelLayout {
  return turned ? { ...layout, turned: true } : omit(layout, ["turned"]);
}

export function setTitleLines(layout: LabelLayout, lines: number): LabelLayout {
  const clamped = Math.min(TITLE_LINES_MAX, Math.max(1, Math.round(lines)));
  return { ...layout, fields: layout.fields.map((entry) => (entry.field === "title" ? { ...entry, lines: clamped } : entry)) };
}

// ------------------------------------------------------------------------------------------
// Papier, Fläche und Format
// ------------------------------------------------------------------------------------------

function clampLength(length: number): number {
  return Math.min(LENGTH_MAX_MM, Math.max(LENGTH_MIN_MM, Math.round(length)));
}

/**
 * Ein anderes Papier für beide Etikettenarten. Gestanzte Etiketten haben ihre feste Länge
 * (`length_mm: null`); kommt eine Endlosrolle nach gestanzten, behält das Etikett deren Länge. Der
 * QR-Regler bleibt, wo er steht (`refitQr`).
 */
export function withPaper(design: LabelDesign, paper: LabelPaper, papers: readonly LabelPaper[]): LabelDesign {
  const before = papers.find((candidate) => candidate.id === design.paper);
  const length = (layout: LabelLayout): number | null => {
    if (paper.kind === "die_cut") {
      return null;
    }
    return layout.length_mm ?? clampLength(before?.length_mm ?? DEFAULT_LENGTH_MM);
  };
  const moved = (kind: LabelKind): LabelLayout => refitQr({ ...design[kind], length_mm: length(design[kind]) }, kind, paper);
  return { paper: paper.id, package: moved("package"), zone: moved("zone") };
}

/** Länge des Etiketts in Laufrichtung: bei Endlosrollen aus der Gestaltung, bei gestanzten die des Etiketts. */
export function labelLength(paper: LabelPaper, layout: Pick<LabelLayout, "length_mm">): number {
  return paper.kind === "die_cut" ? (paper.length_mm ?? 0) : (layout.length_mm ?? DEFAULT_LENGTH_MM);
}

/**
 * Dreht das Papier das Etikett? Dann, wenn es in Laufrichtung länger ist, als die Rolle breit ist
 * (docs/etiketten.md, 3.1). Das ist die Lage, die das Papier vorgibt; `turned` dreht davon weg.
 */
export function isRotated(paper: LabelPaper, layout: Pick<LabelLayout, "length_mm">): boolean {
  return labelLength(paper, layout) > paper.width_mm;
}

/** Die Zeichenfläche in Leserichtung, wie `labels.area_of` beim Server. */
export interface LabelArea {
  width_px: number;
  height_px: number;
  /** Auf 0,1 mm gerundet, wie `design.width_mm` und `design.height_mm` der Vorlage. */
  width_mm: number;
  height_mm: number;
  /** Drehung der Vorlage: 90, wenn die Leserichtung längs zur Rolle liegt. */
  rotate: 0 | 90;
}

/**
 * Die Fläche: quer die druckbare Breite der Rolle, längs die Länge des Etiketts (ganze Punkte bei
 * 300 dpi, 29 mm sind 342). Liegt die Leserichtung längs zur Rolle, sind Breite und Höhe getauscht:
 * wenn das Papier dreht oder, seit 0.8.0, wenn `turned` gegen das Papier dreht. So ist 29 mm endlos bei
 * 27 mm Länge 25,9 × 26,9 mm, gedreht 26,9 × 25,9 mm.
 */
export function labelArea(paper: LabelPaper, layout: Pick<LabelLayout, "length_mm" | "turned">): LabelArea {
  const across = paper.printable_width_px;
  const along = paper.kind === "die_cut" ? (paper.printable_length_px ?? 0) : Math.floor((labelLength(paper, layout) * DPI) / MM_PER_INCH + 1e-6);
  const rotate = isRotated(paper, layout) !== (layout.turned === true) ? 90 : 0;
  const [width_px, height_px] = rotate === 90 ? [along, across] : [across, along];
  const mm = (px: number) => tenths((px * MM_PER_INCH) / DPI);
  return { width_px, height_px, width_mm: mm(width_px), height_mm: mm(height_px), rotate };
}

/** Wie das Etikett gedreht liegt, als Satz unter dem Schalter: „Gedreht steht es hochkant, 29 mm breit und 58,9 mm hoch.“ */
export function turnedText(paper: LabelPaper, layout: Pick<LabelLayout, "length_mm">): string {
  const area = labelArea(paper, { length_mm: layout.length_mm, turned: true });
  const size = `${formatLength(area.width_mm)} mm breit und ${formatLength(area.height_mm)} mm hoch`;
  if (area.width_mm < area.height_mm) {
    return `Gedreht steht es hochkant, ${size}.`;
  }
  return area.width_mm > area.height_mm ? `Gedreht liegt es quer, ${size}.` : `Gedreht ist es ${size}.`;
}

/**
 * Das Format der Vorlagen einer Gestaltung (docs/etiketten.md, 3.4): 3, sobald eine Etikettenart
 * gedreht ist (`turned`, seit 0.8.0); sonst 1 nur für die 62-mm-Endlosrolle ohne Drehung, die auch ein
 * Druckdienst vor 0.5.0 kann, und 2 für alles andere.
 */
export function designFormat(design: LabelDesign, paper: LabelPaper | undefined): 1 | 2 | 3 {
  if (design.package.turned === true || design.zone.turned === true) {
    return 3;
  }
  return paper !== undefined && (paper.id !== "62" || isRotated(paper, design.package) || isRotated(paper, design.zone)) ? 2 : 1;
}

// ------------------------------------------------------------------------------------------
// Vergleichen und Senden
// ------------------------------------------------------------------------------------------

/** Ein Objekt ohne die genannten Schlüssel; die übrigen bleiben in ihrer Reihenfolge. */
function omit<T extends object>(value: T, keys: readonly string[]): T {
  return Object.fromEntries(Object.entries(value).filter(([key]) => !keys.includes(key))) as T;
}

/**
 * Eine Gestaltung, wie sie hinausgeht (Speichern, Vorschau): ohne die Angaben seit 0.8.0, die ihrer
 * Vorgabe gleichen. `turned` nur, wenn es true ist, `module_px` und `size_mm` nur, wenn sie nicht null
 * sind, `split` nur bei „übereinander“. Die übrigen Schlüssel bleiben, wie sie sind.
 */
export function layoutWithoutDefaults(layout: LabelLayout): LabelLayout {
  const qrDrop = [...((layout.qr.module_px ?? null) === null ? ["module_px"] : []), ...(layout.qr.side !== "stacked" || (layout.qr.split ?? null) === null ? ["split"] : [])];
  return {
    ...omit(layout, layout.turned === true ? [] : ["turned"]),
    qr: omit(layout.qr, qrDrop),
    fields: layout.fields.map((entry) => ((entry.size_mm ?? null) === null ? omit(entry, ["size_mm"]) : entry)),
  };
}

export function withoutDefaults(design: LabelDesign): LabelDesign {
  return { ...design, package: layoutWithoutDefaults(design.package), zone: layoutWithoutDefaults(design.zone) };
}

/**
 * Gleiche Gestaltung? Fehlende Zeilenangaben zählen wie null, fehlende Angaben seit 0.8.0 wie ihre
 * Vorgabe (`turned` false, sonst null), `split` nur bei „übereinander“ (null wie 0). So gleicht eine
 * Antwort des Servers 0.8.0 mit allen Feldern demselben Entwurf ohne sie.
 */
export function sameDesign(a: LabelDesign | null, b: LabelDesign | null): boolean {
  const canonical = (design: LabelDesign | null) =>
    design === null
      ? null
      : JSON.stringify([
          design.paper,
          ...[design.package, design.zone].map((layout) => [
            layout.length_mm,
            layout.qr.side,
            layout.qr.size,
            layout.qr.module_px ?? null,
            layout.qr.side === "stacked" ? qrSplit(layout) : null,
            layout.fields.map((entry) => [entry.field, entry.size, entry.lines ?? null, entry.size_mm ?? null]),
            layout.date,
            layout.text,
            layout.divider,
            layout.turned ?? false,
          ]),
        ]);
  return canonical(a) === canonical(b);
}

/** Passt eine eingelegte Rolle zum Papier? Mit Kennung über sie, sonst über Art und Breite. */
export function rollFits(loaded: ServicePaper, paper: LabelPaper): boolean {
  if (loaded.id !== null) {
    return loaded.id === paper.id;
  }
  return loaded.kind === paper.kind && Math.abs(loaded.width_mm - paper.width_mm) <= 1 && (paper.kind === "endless" || loaded.length_mm === null || Math.abs(loaded.length_mm - (paper.length_mm ?? 0)) <= 1);
}

/**
 * Welche Gestaltung ein Satz des Servers meint: Bei 422 nennt er die Stelle in
 * `details.errors[0].loc`, etwa `["body", "zone", "qr", "size"]`. null = keine oder das Papier.
 */
export function layoutOfProblem(details: Readonly<Record<string, unknown>>): LabelKind | null {
  const errors = details.errors;
  const first: unknown = Array.isArray(errors) ? errors[0] : undefined;
  const loc = typeof first === "object" && first !== null ? (first as { loc?: unknown }).loc : undefined;
  const part: unknown = Array.isArray(loc) ? loc[1] : undefined;
  return part === "package" || part === "zone" ? part : null;
}
