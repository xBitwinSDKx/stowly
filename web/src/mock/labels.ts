/**
 * Etiketten gestalten in der Attrappe (seit 0.5.0; docs/plan-0.5.md, 1): der Papier-Katalog
 * (abgeschrieben aus print/stowly_print/media.py), die Vorgabe, eine grobe Prüfung und eine
 * gezeichnete Vorschau.
 *
 * Die Vorschau ist kein echtes Etikett: ein 1-Bit-Bild in der Größe des Papiers (so, wie man es
 * liest) mit Rahmen, einem gemusterten Quadrat an der Stelle des QR-Codes und je Feld einem Balken
 * in seiner Schrift. So zeigt sie trotzdem, was eine Änderung bewirkt. Maßgeblich ist der Server
 * (server/stowly/labels.py); die Sätze hier sind eigene.
 *
 * Seit 0.8.0 kann die Attrappe alles Neue der Gestaltung (docs/plan-0.8.md, Teil 3): gedreht (`turned`,
 * Format 3), den QR-Code übereinander (`stacked` mit `split`) und in Punkten je Modul (`module_px`), die
 * Schrift in mm (`size_mm`). Wie der Server 0.8.0 liefert sie Gestaltungen mit allen Angaben
 * (`mockFilledDesign`) und vergleicht sie aufgefüllt.
 */
import {
  LABEL_FONT_MM_MAX,
  LABEL_FONT_MM_MIN,
  LABEL_FONT_MM_STAGES,
  LABEL_QR_MODULE_PX_MAX,
  LABEL_QR_MODULE_PX_MIN,
  LABEL_QR_MODULES,
  LABEL_QR_QUIET_MODULES,
  LABEL_QR_STAGE_MM,
  LIMITS,
  type LabelDesign,
  type LabelField,
  type LabelFieldName,
  type LabelKind,
  type LabelLayout,
  type LabelPaper,
  type LabelPreview,
  type LabelSize,
} from "@/contract";

function mm(value: number): string {
  return Number.isInteger(value) ? String(value) : String(value).replace(".", ",");
}

function endless(width: number, printable: number): LabelPaper {
  return { id: String(width), kind: "endless", name: `${width} mm endlos`, width_mm: width, length_mm: null, printable_width_px: printable, printable_length_px: null };
}

function dieCut(id: string, width: number, length: number, printableWidth: number, printableLength: number): LabelPaper {
  return { id, kind: "die_cut", name: `${mm(width)} × ${mm(length)} mm gestanzt`, width_mm: width, length_mm: length, printable_width_px: printableWidth, printable_length_px: printableLength };
}

/** Der Katalog in der Reihenfolge der App. */
export const MOCK_PAPERS: readonly LabelPaper[] = [
  endless(18, 234),
  endless(29, 306),
  endless(38, 413),
  endless(50, 554),
  endless(54, 590),
  endless(62, 696),
  dieCut("17x54", 17, 54, 165, 566),
  dieCut("17x87", 17, 87, 165, 956),
  dieCut("23x23", 23, 23, 202, 202),
  dieCut("29x42", 29, 42, 306, 425),
  dieCut("29x90", 29, 90, 306, 991),
  dieCut("39x90", 38, 90, 413, 991),
  dieCut("39x48", 39, 48, 425, 495),
  dieCut("52x29", 52, 29, 578, 271),
  dieCut("54x29", 54, 29, 598, 271),
  dieCut("60x86", 60, 87, 672, 954),
  dieCut("62x29", 62, 29, 696, 271),
  dieCut("62x100", 62, 100, 696, 1109),
];

export function mockPaper(id: string): LabelPaper | undefined {
  return MOCK_PAPERS.find((paper) => paper.id === id);
}

/**
 * Eine Gestaltung einer Etikettenart mit allen Angaben, wie der Server 0.8.0 sie auffüllt und liefert:
 * `turned` false, `module_px`, `split` und `size_mm` null, fehlende Zeilen null; `split` bei links und
 * rechts null. Die Schlüssel stehen in der Reihenfolge des Vertrags.
 */
export function mockFilledLayout(layout: LabelLayout): LabelLayout {
  return {
    length_mm: layout.length_mm,
    qr: { side: layout.qr.side, size: layout.qr.size, module_px: layout.qr.module_px ?? null, split: layout.qr.side === "stacked" ? (layout.qr.split ?? null) : null },
    fields: layout.fields.map((entry) => ({ field: entry.field, size: entry.size, lines: entry.lines ?? null, size_mm: entry.size_mm ?? null })),
    date: layout.date,
    text: layout.text,
    divider: layout.divider,
    turned: layout.turned ?? false,
  };
}

export function mockFilledDesign(design: LabelDesign): LabelDesign {
  return { paper: design.paper, package: mockFilledLayout(design.package), zone: mockFilledLayout(design.zone) };
}

const DEFAULT_PACKAGE: LabelLayout = {
  length_mm: 29,
  qr: { side: "left", size: "m" },
  fields: [
    { field: "title", size: "m", lines: 2 },
    { field: "subtitle", size: "m", lines: null },
    { field: "best_before", size: "m", lines: null },
    { field: "id", size: "m", lines: null },
    { field: "stored", size: "s", lines: null },
  ],
  date: "long",
  text: "",
  divider: true,
};

const DEFAULT_ZONE: LabelLayout = {
  length_mm: 29,
  qr: { side: "left", size: "l" },
  fields: [
    { field: "title", size: "l", lines: 2 },
    { field: "subtitle", size: "m", lines: null },
  ],
  date: "long",
  text: "",
  divider: true,
};

/**
 * Die Vorgabe wie `DEFAULT_DESIGN` in server/stowly/labels.py: die mitgelieferten Vorlagen, 62 mm endlos,
 * 29 mm lang. Wie alle Gestaltungen der Attrappe so, wie der Server 0.8.0 sie liefert: mit allen Angaben.
 */
export const MOCK_DEFAULT_DESIGN: LabelDesign = mockFilledDesign({ paper: "62", package: DEFAULT_PACKAGE, zone: DEFAULT_ZONE });

/** Ist das die Vorgabe? Dann gibt es keine eigene Gestaltung (wie beim Server). Verglichen wird aufgefüllt. */
export function isMockDefault(design: LabelDesign): boolean {
  return JSON.stringify(mockFilledDesign(design)) === JSON.stringify(MOCK_DEFAULT_DESIGN);
}

/** "labels-custom": eine eigene Gestaltung auf der 62-mm-Rolle, 50 mm lang, QR-Code rechts. */
export const MOCK_CUSTOM_DESIGN: LabelDesign = mockFilledDesign({
  paper: "62",
  package: {
    length_mm: 50,
    qr: { side: "right", size: "m" },
    fields: [
      { field: "title", size: "l", lines: 3 },
      { field: "brand", size: "s", lines: null },
      { field: "best_before", size: "l", lines: null },
      { field: "zone", size: "s", lines: null },
      { field: "text", size: "s", lines: null },
      { field: "id", size: "m", lines: null },
      { field: "stored", size: "s", lines: null },
    ],
    date: "short",
    text: "Bitte zuerst aufbrauchen",
    divider: true,
  },
  zone: { ...DEFAULT_ZONE, qr: { side: "right", size: "m" } },
});

/**
 * "labels-die-cut": gestanzte Etiketten 62 × 29 mm (Format 2). Bedruckbar sind dort nur knapp 23 mm
 * Höhe: kleiner QR-Code und weniger Zeilen als die Vorgabe (mit der lehnt der Server ab).
 */
export const MOCK_DIE_CUT_DESIGN: LabelDesign = mockFilledDesign({
  paper: "62x29",
  package: {
    ...DEFAULT_PACKAGE,
    length_mm: null,
    qr: { side: "left", size: "s" },
    fields: [
      { field: "title", size: "m", lines: 2 },
      { field: "best_before", size: "s", lines: null },
      { field: "id", size: "s", lines: null },
      { field: "stored", size: "s", lines: null },
    ],
  },
  zone: { ...DEFAULT_ZONE, length_mm: null, qr: { side: "left", size: "s" } },
});

/** "pi-outdated": 29 mm endlos, 50 mm lang (gedreht, Format 2); die Zone mit mittlerem QR-Code. */
export const MOCK_NARROW_DESIGN: LabelDesign = mockFilledDesign({
  paper: "29",
  package: { ...DEFAULT_PACKAGE, length_mm: 50 },
  zone: { ...DEFAULT_ZONE, length_mm: 50, qr: { side: "left", size: "m" } },
});

/** Länge in Laufrichtung: bei Endlosrollen aus der Gestaltung, bei gestanzten die des Etiketts. */
function lengthOf(paper: LabelPaper, layout: Pick<LabelLayout, "length_mm">): number {
  return paper.kind === "die_cut" ? (paper.length_mm ?? 0) : (layout.length_mm ?? 29);
}

/** Dreht das Papier das Etikett (länger, als die Rolle breit ist)? Das ist die Lage, gegen die `turned` dreht. */
export function mockRotated(paper: LabelPaper, layout: Pick<LabelLayout, "length_mm">): boolean {
  return lengthOf(paper, layout) > paper.width_mm;
}

/**
 * Das Format der Vorlage, die der Server aus dieser Gestaltung erzeugte (docs/etiketten.md, 3.4):
 * gedreht (seit 0.8.0) immer 3, sonst 1 nur für die 62-mm-Endlosrolle ohne Drehung, und 2.
 */
export function mockSchema(design: LabelDesign): number {
  if (design.package.turned === true || design.zone.turned === true) {
    return 3;
  }
  const paper = mockPaper(design.paper);
  if (!paper) {
    return 1;
  }
  return paper.id === "62" && !mockRotated(paper, design.package) && !mockRotated(paper, design.zone) ? 1 : 2;
}

const ZONE_FIELDS: ReadonlySet<string> = new Set(["title", "subtitle", "text"]);
/** Höhe einer Zeile im Verhältnis zu ihrer Schrift: eine grobe Regel der Attrappe. */
const LINE_PER_FONT = 1.08;
const PX_PER_MM = 300 / 25.4;
/** Abstand des QR-Codes zum Rand und zu den Feldern, Ränder der Felder oben und unten (wie beim Server). */
const SIDE_MM = 0.5;
const QR_GAP_MM = 1.5;
const TOP_MM = 1.5;
const BOTTOM_MM = 0.8;

/** Die Schrift eines Felds in mm: die eigene oder die ihrer Stufe (`LABEL_FONT_MM_STAGES`). */
function fontOf(kind: LabelKind, entry: LabelField): number {
  const stages: Partial<Record<LabelFieldName, Record<LabelSize, number>>> = LABEL_FONT_MM_STAGES[kind];
  return entry.size_mm ?? (stages[entry.field] ?? LABEL_FONT_MM_STAGES.package[entry.field])[entry.size];
}

/** Höhe der Felder in mm; Packungs-ID und Einlagerdatum direkt nacheinander teilen sich eine Zeile. */
function fieldsHeight(kind: LabelKind, fields: readonly LabelField[]): number {
  let height = 0;
  for (let index = 0; index < fields.length; index += 1) {
    const field = fields[index] as LabelField;
    const next = fields[index + 1];
    if (next && ((field.field === "id" && next.field === "stored") || (field.field === "stored" && next.field === "id"))) {
      height += Math.max(fontOf(kind, field), fontOf(kind, next)) * LINE_PER_FONT;
      index += 1;
      continue;
    }
    height += fontOf(kind, field) * LINE_PER_FONT * (field.field === "title" ? (field.lines ?? 1) : 1);
  }
  return height;
}

/** Die Sätze, mit denen die Attrappe ablehnt, wie in server/stowly/labels.py. */
export const MOCK_TOO_SHORT = "Für so viele Felder ist das Etikett zu kurz: ein Feld weglassen, kleiner wählen oder länger machen.";
// Übereinander nennt der Server seit 0.8.0 nur, was wirklich hilft (kleinste Schrift, kleinerer QR-Code,
// drehen, andere Anordnung); die Attrappe bleibt beim groben Satz.
const TOO_SMALL = "Für so viele Felder ist das Etikett zu klein: ein Feld weglassen oder kleiner wählen.";
const NO_QR_FITS = "Auf dieses Papier passt kein QR-Code, der sich sicher scannen lässt: ein breiteres Papier nehmen.";
const QR_TOO_LARGE_LONGER = "Der QR-Code ist für dieses Etikett zu groß: kleiner wählen oder das Etikett länger machen.";
const QR_TOO_LARGE_PAPER = "Der QR-Code ist für dieses Etikett zu groß: kleiner wählen oder ein größeres Papier nehmen.";
/** Anfang des Satzes, wenn neben dem QR-Code keine Spalte bleibt; was hilft, rechnet `noRoomMessage` aus. */
const NO_ROOM = "Neben dem QR-Code bleibt zu wenig Platz für die Felder";
const NOT_CONTRACT = "Die Anfrage entspricht nicht dem Vertrag.";

/**
 * Das Feld des QR-Codes samt Ruhezone in mm je Stufe, wie `QR_SIZES` beim Server (Packung Version 1, Zone
 * Version 3). Aus dem Vertrag (`LABEL_QR_STAGE_MM`): Mit denselben Zahlen entscheidet die Seite, ob die Stufe passt.
 */
const QR_MM: Record<LabelKind, Record<LabelSize, number>> = LABEL_QR_STAGE_MM;

/** Die Zeichenfläche in Leserichtung: Punkte und mm (auf 0,1 mm gerundet), wie `area_of` beim Server. */
interface Area {
  widthPx: number;
  heightPx: number;
  width: number;
  height: number;
}

/**
 * Die Fläche: quer die druckbare Breite, längs die Länge. Liegt die Leserichtung längs zur Rolle (das
 * Papier dreht, oder `turned` dreht dagegen), sind Breite und Höhe getauscht.
 */
function areaOf(paper: LabelPaper, layout: Pick<LabelLayout, "length_mm" | "turned">): Area {
  const across = paper.printable_width_px;
  const along = paper.kind === "die_cut" ? (paper.printable_length_px ?? 0) : Math.floor(((layout.length_mm ?? 29) * 300) / 25.4 + 1e-6);
  const [widthPx, heightPx] = mockRotated(paper, layout) !== (layout.turned === true) ? [along, across] : [across, along];
  const toMm = (px: number) => Math.round((px * 25.4 * 10) / 300) / 10;
  return { widthPx, heightPx, width: toMm(widthPx), height: toMm(heightPx) };
}

/** Das Feld des QR-Codes samt Ruhezone in mm: aus `module_px` (mit 3 Modulen Ruhezone je Seite) oder aus der Stufe. */
function qrMm(kind: LabelKind, qr: LabelLayout["qr"], area: Area): number {
  if (qr.module_px === null || qr.module_px === undefined) {
    return QR_MM[kind][qr.size];
  }
  const scale = Math.min(area.widthPx / area.width, area.heightPx / area.height);
  return Math.ceil((((LABEL_QR_MODULES[kind] + 2 * LABEL_QR_QUIET_MODULES) * qr.module_px) / scale) * 100 - 1e-6) / 100;
}

/** Passt der QR-Code? Daneben so hoch wie das Etikett, übereinander so breit; je 0,5 mm Rand dazu. */
function qrFits(edge: number, area: Area, stacked: boolean): boolean {
  const [centered, anchored] = stacked ? [area.width, area.height] : [area.height, area.width];
  return edge <= centered + 1e-9 && edge + 2 * SIDE_MM <= anchored + 1e-9;
}

/** Die Grenzen der Angaben seit 0.8.0, wie der Vertrag sie nennt. */
function outOfContract(layout: LabelLayout): boolean {
  const whole = (value: number, min: number, max: number) => Number.isInteger(value) && value >= min && value <= max;
  return (
    !["left", "right", "stacked"].includes(layout.qr.side) ||
    (layout.turned !== undefined && typeof layout.turned !== "boolean") ||
    (layout.qr.module_px !== undefined && layout.qr.module_px !== null && !whole(layout.qr.module_px, LABEL_QR_MODULE_PX_MIN, LABEL_QR_MODULE_PX_MAX)) ||
    (layout.qr.split !== undefined && layout.qr.split !== null && !whole(layout.qr.split, 0, 9)) ||
    layout.fields.some((entry) => entry.size_mm !== undefined && entry.size_mm !== null && (entry.size_mm < LABEL_FONT_MM_MIN || entry.size_mm > LABEL_FONT_MM_MAX))
  );
}

/** Wie viele Felder über dem QR-Code stehen: bei „übereinander“ `split` (null wie 0, höchstens alle), sonst keins. */
function splitOf(layout: LabelLayout): number {
  return layout.qr.side === "stacked" ? Math.min(Math.max(0, layout.qr.split ?? 0), layout.fields.length) : 0;
}

/**
 * Was an einer Gestaltung nicht passt, als Satz; null = passt. Vereinfacht nach `check` beim Server:
 * Papier, Länge, Felder, Größe des QR-Codes (daneben oder übereinander), Platz daneben und die Höhe der
 * Felder (grob geschätzt aus ihrer Schrift). Fehlt neben dem QR-Code der Platz, nennt der Satz wie beim
 * Server, was hilft.
 */
export function mockLayoutProblem(kind: LabelKind, paperId: string, layout: LabelLayout): string | null {
  const problem = layoutProblem(kind, paperId, layout);
  const paper = mockPaper(paperId);
  return problem === NO_ROOM && paper ? noRoomMessage(kind, paper, layout) : problem;
}

// Was hilft, wenn neben dem QR-Code der Platz fehlt: wie `_no_room_message` in server/stowly/labels.py,
// mit der groben Prüfung der Attrappe statt des Renderns.

const LONGER = "das Etikett länger machen";

/** Mehrere Ratschläge: mit Kommas, der letzte mit „oder“. */
function joinAdvice(advice: readonly string[]): string {
  return advice.length === 1 ? (advice[0] ?? "") : `${advice.slice(0, -1).join(", ")} oder ${advice.at(-1) ?? ""}`;
}

function works(kind: LabelKind, paper: LabelPaper, layout: LabelLayout): boolean {
  return layoutProblem(kind, paper.id, layout) === null;
}

function toggled(layout: LabelLayout): LabelLayout {
  return { ...layout, turned: layout.turned !== true };
}

/** Die andere Anordnung: übereinander mit dem QR-Code oben, sonst links daneben. */
function rearranged(layout: LabelLayout): LabelLayout {
  return { ...layout, qr: { ...layout.qr, side: layout.qr.side === "stacked" ? "left" : "stacked", split: null } };
}

function turnWord(layout: LabelLayout): string {
  return layout.turned === true ? "nicht drehen" : "drehen";
}

function modeWord(layout: LabelLayout): string {
  return layout.qr.side === "stacked" ? "neben die Felder stellen" : "übereinander stellen";
}

/** Dieselbe Gestaltung mit dem kleinsten QR-Code; null, wenn er schon der kleinste ist. */
function smallerQr(layout: LabelLayout): LabelLayout | null {
  const px = layout.qr.module_px ?? null;
  if (px !== null) {
    return px <= LABEL_QR_MODULE_PX_MIN ? null : { ...layout, qr: { ...layout.qr, module_px: LABEL_QR_MODULE_PX_MIN } };
  }
  return layout.qr.size === "s" ? null : { ...layout, qr: { ...layout.qr, size: "s" } };
}

/** Passt es auf einem längeren Etikett derselben Endlosrolle (so lang, wie die Lage bleibt, oder ganz lang)? */
function longerWorks(kind: LabelKind, paper: LabelPaper, layout: LabelLayout): boolean {
  if (paper.kind !== "endless" || layout.length_mm === null) {
    return false;
  }
  const current = layout.length_mm;
  const lengths = [...new Set([Math.min(100, Math.floor(paper.width_mm)), 100])].filter((length) => length > current);
  return lengths.some((length) => works(kind, paper, { ...layout, length_mm: length }));
}

/** Was in der anderen Lage oder Anordnung passt: drehen, übereinander bzw. daneben, oder beides. */
function elsewhere(kind: LabelKind, paper: LabelPaper, layout: LabelLayout): string[] {
  const advice: string[] = [];
  if (works(kind, paper, toggled(layout))) {
    advice.push(turnWord(layout));
  }
  if (works(kind, paper, rearranged(layout))) {
    advice.push(modeWord(layout));
  }
  if (advice.length === 0 && works(kind, paper, rearranged(toggled(layout)))) {
    advice.push(`${turnWord(layout)} und ${modeWord(layout)}`);
  }
  return advice;
}

/**
 * Neben dem QR-Code bleibt keine Spalte: ein kleinerer QR-Code, die andere Lage oder Anordnung, länger,
 * sonst gedreht und länger; passt nichts davon, bleibt nur, alle Felder auszuschalten. Ein größeres
 * Etikett hilft immer.
 */
function noRoomMessage(kind: LabelKind, paper: LabelPaper, layout: LabelLayout): string {
  const advice: string[] = [];
  const smaller = smallerQr(layout);
  if (smaller !== null && works(kind, paper, smaller)) {
    advice.push("QR-Code kleiner wählen");
  }
  const other = elsewhere(kind, paper, layout);
  advice.push(...other);
  const longer = longerWorks(kind, paper, layout);
  if (longer) {
    advice.push(LONGER);
  }
  if (!longer && other.length === 0 && longerWorks(kind, paper, toggled(layout))) {
    advice.push(`${turnWord(layout)} und ${LONGER}`);
  }
  if (advice.length === 0) {
    advice.push("alle Felder ausschalten");
  }
  advice.push("ein größeres Etikett nehmen");
  return `${NO_ROOM}: ${joinAdvice(advice)}.`;
}

/** Wie `mockLayoutProblem`, aber ohne Rat bei `NO_ROOM`: Der Rat prüft andere Gestaltungen hiermit. */
function layoutProblem(kind: LabelKind, paperId: string, layout: LabelLayout): string | null {
  const paper = mockPaper(paperId);
  if (!paper) {
    return "Dieses Papier kennt Stowly nicht.";
  }
  if (outOfContract(layout)) {
    return NOT_CONTRACT;
  }
  if (paper.kind === "endless" && (layout.length_mm === null || !Number.isInteger(layout.length_mm) || layout.length_mm < 25 || layout.length_mm > 100)) {
    return "Auf einer Endlosrolle ist ein Etikett 25 bis 100 mm lang.";
  }
  if (paper.kind === "die_cut" && layout.length_mm !== null) {
    return "Gestanzte Etiketten haben eine feste Länge; eine eigene Länge geht nur bei Endlosrollen.";
  }
  if (layout.text.length > LIMITS.label_text) {
    return `Der eigene Text ist zu lang (höchstens ${LIMITS.label_text} Zeichen).`;
  }
  const seen = new Set<string>();
  for (const field of layout.fields) {
    if (seen.has(field.field) || (kind === "zone" && !ZONE_FIELDS.has(field.field))) {
      return "Ein Feld steht doppelt oder gehört nicht auf dieses Etikett.";
    }
    seen.add(field.field);
  }
  const turned = layout.turned === true;
  const area = areaOf(paper, layout);
  // Länger hilft nur, wo die Länge senkrecht liegt und noch wachsen kann.
  const lengthVertical = mockRotated(paper, layout) === turned;
  const longest = turned ? 100 : Math.min(100, Math.floor(paper.width_mm));
  const longer = paper.kind === "endless" && lengthVertical && lengthOf(paper, layout) < longest;
  const stacked = layout.qr.side === "stacked";
  const qr = qrMm(kind, layout.qr, area);
  if (!qrFits(QR_MM[kind].s, area, stacked)) {
    return !stacked && !turned ? NO_QR_FITS : QR_TOO_LARGE_PAPER;
  }
  if (!qrFits(qr, area, stacked)) {
    return longer ? QR_TOO_LARGE_LONGER : QR_TOO_LARGE_PAPER;
  }
  if (!stacked && layout.fields.length > 0 && area.width - 2 * SIDE_MM - qr - QR_GAP_MM < 12) {
    return NO_ROOM;
  }
  const split = splitOf(layout);
  const needed = stacked
    ? [layout.fields.slice(0, split), layout.fields.slice(split)].filter((band) => band.length > 0).reduce((sum, band) => sum + fieldsHeight(kind, band) + QR_GAP_MM, qr)
    : fieldsHeight(kind, layout.fields);
  return needed > area.height - TOP_MM - BOTTOM_MM ? (longer ? MOCK_TOO_SHORT : TOO_SMALL) : null;
}

/** 16 Hex-Zeichen über einen Text: fest für denselben Text, wie der `hash` einer Vorlage. */
export function mockHash(text: string): string {
  let a = 0x811c9dc5;
  let b = 0x5bd1e995;
  for (let index = 0; index < text.length; index += 1) {
    const code = text.charCodeAt(index);
    a = Math.imul(a ^ code, 0x01000193) >>> 0;
    b = Math.imul(b ^ code, 0x01000195) >>> 0;
  }
  return a.toString(16).padStart(8, "0") + b.toString(16).padStart(8, "0");
}

// ------------------------------------------------------------------------------------------
// Vorschau als 1-Bit-PNG
// ------------------------------------------------------------------------------------------

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    table[n] = c >>> 0;
  }
  return table;
})();

function crc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (const byte of bytes) {
    crc = (CRC_TABLE[(crc ^ byte) & 0xff] as number) ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function chunk(type: string, data: Uint8Array): Uint8Array {
  const out = new Uint8Array(12 + data.length);
  const view = new DataView(out.buffer);
  view.setUint32(0, data.length);
  for (let index = 0; index < 4; index += 1) {
    out[4 + index] = type.charCodeAt(index);
  }
  out.set(data, 8);
  view.setUint32(8 + data.length, crc32(out.subarray(4, 8 + data.length)));
  return out;
}

/** Rohdaten als zlib-Strom aus ungepackten Blöcken. */
function zlibStored(raw: Uint8Array): Uint8Array {
  const blocks = Math.max(1, Math.ceil(raw.length / 65_535));
  const out = new Uint8Array(2 + blocks * 5 + raw.length + 4);
  out[0] = 0x78;
  out[1] = 0x01;
  let at = 2;
  for (let index = 0; index < blocks; index += 1) {
    const block = raw.subarray(index * 65_535, (index + 1) * 65_535);
    out[at] = index === blocks - 1 ? 1 : 0;
    out[at + 1] = block.length & 0xff;
    out[at + 2] = block.length >>> 8;
    out[at + 3] = ~block.length & 0xff;
    out[at + 4] = (~block.length >>> 8) & 0xff;
    out.set(block, at + 5);
    at += 5 + block.length;
  }
  let a = 1;
  let b = 0;
  for (const byte of raw) {
    a = (a + byte) % 65_521;
    b = (b + a) % 65_521;
  }
  new DataView(out.buffer).setUint32(at, ((b << 16) | a) >>> 0);
  return out;
}

/** Ein 1-Bit-PNG; `black(x, y)` sagt, welche Punkte schwarz sind. Als Base64. */
function pngBase64(width: number, height: number, black: (x: number, y: number) => boolean): string {
  const rowBytes = Math.ceil(width / 8);
  const raw = new Uint8Array((rowBytes + 1) * height);
  for (let y = 0; y < height; y += 1) {
    const row = y * (rowBytes + 1);
    for (let x = 0; x < width; x += 1) {
      if (!black(x, y)) {
        const index = row + 1 + (x >> 3);
        raw[index] = (raw[index] as number) | (0x80 >> (x & 7));
      }
    }
  }
  const header = new Uint8Array(13);
  new DataView(header.buffer).setUint32(0, width);
  new DataView(header.buffer).setUint32(4, height);
  header[8] = 1;
  const parts = [new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk("IHDR", header), chunk("IDAT", zlibStored(raw)), chunk("IEND", new Uint8Array(0))];
  let binary = "";
  for (const part of parts) {
    for (let offset = 0; offset < part.length; offset += 0x8000) {
      binary += String.fromCharCode(...part.subarray(offset, offset + 0x8000));
    }
  }
  return btoa(binary);
}

/** Ein Rechteck (x, y, Breite, Höhe) in Punkten. */
type Box = [number, number, number, number];

/** Rechnet mm in ganze Punkte bei 300 dpi. */
function px(valueMm: number): number {
  return Math.round(valueMm * PX_PER_MM);
}

/**
 * Welche Art eine Gestaltung ist, wenn der Aufruf es nicht sagt: Ein Feld, das nur Packungen kennen,
 * verrät die Packung; sonst gilt sie als Zone. Nur fürs Zeichnen (Module des QR-Codes, Schrift der Stufen).
 */
function kindOf(layout: LabelLayout): LabelKind {
  return layout.fields.every((entry) => ZONE_FIELDS.has(entry.field)) ? "zone" : "package";
}

/**
 * Die Balken der Felder ab `y` nach unten, in der Spalte von `left` bis `right`: je Zeile einer, so hoch
 * wie die Großbuchstaben ihrer Schrift. Liefert die Balken und wo die nächste Zeile begänne.
 */
function bars(kind: LabelKind, fields: readonly LabelField[], left: number, right: number, start: number, limit: number, divider: boolean): { boxes: Box[]; end: number } {
  const boxes: Box[] = [];
  let y = start;
  fields.forEach((field, index) => {
    const font = fontOf(kind, field);
    const lines = field.field === "title" ? (field.lines ?? 1) : 1;
    if (divider && index === fields.length - 1 && index > 0) {
      boxes.push([left, y, right - left, 2]);
      y += px(1.2);
    }
    for (let line = 0; line < lines; line += 1) {
      const share = field.field === "title" ? (line === lines - 1 ? 0.6 : 0.95) : 0.45 + ((index * 17) % 30) / 100;
      const height = Math.max(2, px(font * 0.7));
      if (y + height <= limit) {
        boxes.push([left, y, Math.max(4, Math.round((right - left) * share)), height]);
      }
      y += px(font * LINE_PER_FONT);
    }
  });
  return { boxes, end: y };
}

/**
 * Die gezeichnete Vorschau der Attrappe: so groß wie das Papier bei 300 dpi, so wie man es liest; gedreht
 * (seit 0.8.0) mit getauschten Seiten, meist hochkant. Der QR-Code steht links, rechts oder (seit 0.8.0)
 * übereinander mit den Feldern, in seiner Größe aus der Stufe oder aus `module_px`. Ein langer Name (das
 * Beispiel) passt einzeilig nur verkleinert: Das steht in `notes`. `kind` sagt die Art; ohne liest die
 * Attrappe sie aus den Feldern.
 */
export function mockPreview(paper: LabelPaper, layout: LabelLayout, example: boolean, kind: LabelKind = kindOf(layout)): LabelPreview {
  const area = areaOf(paper, layout);
  const width = area.widthPx;
  const height = area.heightPx;
  const side = px(SIDE_MM);
  const gap = px(QR_GAP_MM);
  const stacked = layout.qr.side === "stacked";
  // Das Feld des QR-Codes in Punkten, aber nie größer als das Etikett (die Prüfung lehnt das vorher ab).
  const qr = Math.max(8, Math.min(px(qrMm(kind, layout.qr, area)), width - 2 * side, height - 2 * side));
  const boxes: Box[] = [];
  let qrX: number;
  let qrY: number;
  if (stacked) {
    // Übereinander: über dem QR-Code die ersten `split` Felder, darunter die übrigen, je mit Abstand.
    const split = splitOf(layout);
    const above = layout.fields.slice(0, split);
    const below = layout.fields.slice(split);
    qrX = Math.round((width - qr) / 2);
    const top = bars(kind, above, side, width - side, px(TOP_MM), height, false);
    qrY = above.length === 0 ? (below.length === 0 ? Math.round((height - qr) / 2) : side) : top.end + gap;
    if (above.length > 0 && below.length === 0) {
      qrY = Math.max(qrY, height - side - qr);
    }
    boxes.push(...top.boxes, ...bars(kind, below, side, width - side, qrY + qr + gap, height - px(BOTTOM_MM), layout.divider).boxes);
  } else {
    qrX = layout.qr.side === "left" ? side : width - side - qr;
    qrY = Math.round((height - qr) / 2);
    const [left, right] = layout.qr.side === "left" ? [qrX + qr + gap, width - side] : [side, qrX - gap];
    boxes.push(...bars(kind, layout.fields, left, right, px(TOP_MM), height - px(BOTTOM_MM), layout.divider).boxes);
  }
  const inside = ([x0, y0, w, h]: Box, x: number, y: number) => x >= x0 && x < x0 + w && y >= y0 && y < y0 + h;
  // Das Muster des QR-Codes: Module wie beim echten, mit Ruhezone ringsum.
  const modules = LABEL_QR_MODULES[kind] + 2 * LABEL_QR_QUIET_MODULES;
  const module = qr / modules;
  const png = pngBase64(width, height, (x, y) => {
    if (x < 2 || y < 2 || x >= width - 2 || y >= height - 2) {
      return true;
    }
    if (inside([qrX, qrY, qr, qr], x, y)) {
      const mx = Math.floor((x - qrX) / module) - LABEL_QR_QUIET_MODULES;
      const my = Math.floor((y - qrY) / module) - LABEL_QR_QUIET_MODULES;
      const size = LABEL_QR_MODULES[kind];
      if (mx < 0 || my < 0 || mx >= size || my >= size) {
        return false;
      }
      // Drei Suchmuster in den Ecken, dazwischen ein festes Muster.
      const finder = (fx: number, fy: number) => {
        const dx = mx - fx;
        const dy = my - fy;
        if (dx < 0 || dy < 0 || dx > 6 || dy > 6) {
          return null;
        }
        return dx === 0 || dy === 0 || dx === 6 || dy === 6 || (dx >= 2 && dx <= 4 && dy >= 2 && dy <= 4);
      };
      const found = finder(0, 0) ?? finder(size - 7, 0) ?? finder(0, size - 7);
      return found ?? (mx * 7 + my * 3 + mx * my) % 5 < 2;
    }
    return boxes.some((box) => inside(box, x, y));
  });
  const title = layout.fields.find((field) => field.field === "title");
  const notes = example && title && (title.lines ?? 1) === 1 ? ["Name auf 3,0 mm verkleinert und gekürzt."] : [];
  return { png, width_px: width, height_px: height, notes };
}
