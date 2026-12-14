/**
 * Etiketten gestalten, nachgebaut für die Nachbildungen von Server und Druckdienst
 * (docs/plan-0.5.md, 1; docs/etiketten.md, 3.1 bis 3.4):
 *
 * - der Papier-Katalog, abgeschrieben aus print/stowly_print/media.py;
 * - eine Vorgabe der Gestaltung, die zu den mitgelieferten Vorlagen passt;
 * - eine Vorlage aus einer Gestaltung: Format, Papier, Drehung und `hash` wie beim Server,
 *   aber ohne Elemente (die Nachbildung des Druckdienstes rendert nichts);
 * - Bilder in der Größe des Papiers, als 1-Bit-PNG.
 *
 * MASSGEBLICH IST DER SERVER (server/stowly/labels.py). Die Prüfung beim Speichern kennt hier die
 * Form der Gestaltung, die Größe des QR-Codes, den Platz daneben und eine grobe Schätzung der Höhe der
 * Felder (`fakeLayoutProblem`), mit den Sätzen des Servers; gerendert wird nichts.
 *
 * Seit 0.8.0 wie der Server 0.8.0: gedreht (`turned`, Format 3), der QR-Code übereinander (`stacked`
 * mit `split`), der QR-Code in Punkten je Modul (`module_px`) und die Schrift in mm (`size_mm`). Die Form
 * prüft die Nachbildung so streng wie pydantic beim Server (`fakeContractErrors`), und Gestaltungen füllt
 * sie vor Vergleich und Vorlage mit den Vorgaben auf wie `model_validate` (`fakeFilledDesign`): Ob die
 * App die Vorgaben ausdrücklich schickt oder weglässt, ändert weder `is_default` noch den `hash`. Auf
 * Wunsch verhält sie sich wie ein Server vor 0.8.0 (`fakeLabelsBefore080`).
 *
 * Ohne DOM und ohne Node: läuft in den Tests (jsdom) und im Entwicklungsserver.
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
  type LabelSize,
} from "@/contract/api.gen";

const DPI = 300;
const MM_PER_INCH = 25.4;

/** Länge eines Etiketts auf einer Endlosrolle (`ENDLESS_LENGTH_MIN_MM` und `…_MAX_MM` in media.py). */
export const FAKE_LENGTH_MIN_MM = 25;
export const FAKE_LENGTH_MAX_MM = 100;

function mm(value: number): string {
  return Number.isInteger(value) ? String(value) : String(value).replace(".", ",");
}

function endless(width: number, printable: number): LabelPaper {
  return { id: String(width), kind: "endless", name: `${width} mm endlos`, width_mm: width, length_mm: null, printable_width_px: printable, printable_length_px: null };
}

function dieCut(id: string, width: number, length: number, printableWidth: number, printableLength: number): LabelPaper {
  return {
    id,
    kind: "die_cut",
    name: `${mm(width)} × ${mm(length)} mm gestanzt`,
    width_mm: width,
    length_mm: length,
    printable_width_px: printableWidth,
    printable_length_px: printableLength,
  };
}

/** Der Katalog in der Reihenfolge der App (`PAPERS` in media.py). */
export const FAKE_PAPERS: readonly LabelPaper[] = [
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

export function fakePaper(id: string | null | undefined): LabelPaper | undefined {
  return FAKE_PAPERS.find((paper) => paper.id === id);
}

/** Ganze Punkte bei 300 dpi, die in eine Länge passen (29 mm sind 342). */
export function mmToPx(length: number): number {
  return Math.floor((length * DPI) / MM_PER_INCH + 1e-6);
}

/** Länge des Etiketts in Laufrichtung: bei Endlosrollen aus der Gestaltung, bei gestanzten die des Etiketts. */
export function labelLength(paper: LabelPaper, lengthMm: number | null): number {
  return paper.kind === "die_cut" ? (paper.length_mm ?? 0) : (lengthMm ?? 29);
}

/** Ist das Etikett in Laufrichtung länger, als die Rolle breit ist? Dann dreht der Renderer um 90°. */
export function isRotated(paper: LabelPaper, lengthMm: number | null): boolean {
  return labelLength(paper, lengthMm) > paper.width_mm;
}

/**
 * Größe des Bilds in Pixeln. `reading`: so, wie man es liest (Vorschau, `/v1/render`); sonst so,
 * wie es an den Treiber geht (quer × längs, auch beim Bild-Treiber). `turned` (seit 0.8.0) dreht die
 * Leserichtung gegenüber der Lage, die das Papier vorgibt, wie `labels.area_of` beim Server: 29 mm endlos
 * bei 27 mm Länge sind ungedreht 306 × 318 Punkte (25,9 × 26,9 mm), gedreht 318 × 306.
 */
export function imageSize(paper: LabelPaper, lengthMm: number | null, reading: boolean, turned = false): { width: number; height: number } {
  const across = paper.printable_width_px;
  const along = paper.kind === "die_cut" ? (paper.printable_length_px ?? 0) : mmToPx(labelLength(paper, lengthMm));
  return reading && isRotated(paper, lengthMm) !== turned ? { width: along, height: across } : { width: across, height: along };
}

/**
 * Eine Gestaltung einer Etikettenart mit allen Angaben, wie `model_validate` beim Server 0.8.0 sie
 * auffüllt und wie er sie liefert: `turned` false, `module_px`, `split` und `size_mm` null, fehlende
 * Zeilen null; `split` bei links und rechts null (der Server verwirft es dort). Die Schlüssel stehen in
 * der Reihenfolge des Vertrags.
 */
export function fakeFilledLayout(layout: LabelLayout): LabelLayout {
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

export function fakeFilledDesign(design: LabelDesign): LabelDesign {
  return { paper: design.paper, package: fakeFilledLayout(design.package), zone: fakeFilledLayout(design.zone) };
}

/**
 * Die Vorgabe der Nachbildung wie `DEFAULT_DESIGN` in server/stowly/labels.py: die mitgelieferten
 * Vorlagen, 62 mm endlos, 29 mm lang. Wie der Server 0.8.0 sie liefert: mit allen Angaben.
 */
export const FAKE_DEFAULT_DESIGN: LabelDesign = fakeFilledDesign({
  paper: "62",
  package: {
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
  },
  zone: {
    length_mm: 29,
    qr: { side: "left", size: "l" },
    fields: [
      { field: "title", size: "l", lines: 2 },
      { field: "subtitle", size: "m", lines: null },
    ],
    date: "long",
    text: "",
    divider: true,
  },
});

/**
 * Ist das die Vorgabe? Dann gibt es keine eigene Gestaltung (wie beim Server). Verglichen wird
 * aufgefüllt: Fehlende Zeilen und fehlende Angaben seit 0.8.0 zählen wie ihre Vorgabe.
 */
export function isFakeDefault(design: LabelDesign): boolean {
  return JSON.stringify(fakeFilledDesign(design)) === JSON.stringify(FAKE_DEFAULT_DESIGN);
}

// ------------------------------------------------------------------------------------------
// Die Form: so streng wie pydantic beim Server
// ------------------------------------------------------------------------------------------

/** Wie ein Server vor 0.8.0? Siehe `fakeLabelsBefore080`. */
let before080 = false;

/**
 * Stellt die Nachbildung auf einen Server vor 0.8.0 um, wie nach dem Rückweg des Updaters: Er kennt
 * `turned`, `qr.module_px`, `qr.split` und `fields[].size_mm` nicht und lehnt sie als unbekannte Felder
 * ab (422), auch mit ihrem Vorgabewert; „übereinander“ ist für ihn keine Lage. Das gilt beim Speichern
 * wie bei der Vorschau und für alle Nachbildungen im Lauf: Ein Test stellt ihn danach zurück (`afterEach`).
 */
export function fakeLabelsBefore080(on: boolean): void {
  before080 = on;
}

/** Ein Fehler der Form, wie der Server ihn meldet (`details.errors[]`, die Stelle als Text). */
export interface FakeContractError {
  loc: string[];
  msg: string;
  type: string;
}

/** Der Satz des Servers, wenn die Form nicht zum Vertrag passt (422 `invalid_request`). */
export const FAKE_NOT_CONTRACT = "Die Anfrage entspricht nicht dem Vertrag.";

/** Die Schlüssel je Ebene, wie der Vertrag sie kennt: bis 0.7.x, und was 0.8.0 dazubringt. */
const KEYS: Record<"layout" | "qr" | "field", readonly [readonly string[], readonly string[]]> = {
  layout: [["length_mm", "qr", "fields", "date", "text", "divider"], ["turned"]],
  qr: [["side", "size"], ["module_px", "split"]],
  field: [["field", "size", "lines"], ["size_mm"]],
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isWhole(value: unknown, min: number, max: number): boolean {
  return typeof value === "number" && Number.isInteger(value) && value >= min && value <= max;
}

/**
 * Was an der Form einer Gestaltung (`LabelLayout`) nicht zum Vertrag passt, wie pydantic beim Server
 * (`extra="forbid"`): unbekannte Schlüssel (`extra_forbidden`), eine unbekannte Lage des QR-Codes
 * (`enum`) und die Grenzen der Angaben seit 0.8.0. `at` ist die Stelle davor, etwa `["body", "package"]`.
 * Vor 0.8.0 (`fakeLabelsBefore080`) sind die neuen Angaben unbekannt und „übereinander“ keine Lage.
 * Leer = passt; was sonst fehlt, prüft `fakeLayoutProblem`.
 */
export function fakeContractErrors(layout: unknown, at: readonly string[]): FakeContractError[] {
  const errors: FakeContractError[] = [];
  const unknownKeys = (value: Record<string, unknown>, keys: readonly [readonly string[], readonly string[]], where: readonly string[]) => {
    const known = before080 ? keys[0] : [...keys[0], ...keys[1]];
    for (const key of Object.keys(value)) {
      if (!known.includes(key)) {
        errors.push({ loc: [...where, key], msg: "Extra inputs are not permitted", type: "extra_forbidden" });
      }
    }
  };
  const outside = (where: readonly string[], present: boolean, valid: boolean, msg: string) => {
    if (!before080 && present && !valid) {
      errors.push({ loc: [...where], msg, type: "value_error" });
    }
  };
  if (!isRecord(layout)) {
    return errors;
  }
  unknownKeys(layout, KEYS.layout, at);
  outside([...at, "turned"], layout.turned !== undefined, typeof layout.turned === "boolean", "Input should be a valid boolean");
  const qr = layout.qr;
  if (isRecord(qr)) {
    unknownKeys(qr, KEYS.qr, [...at, "qr"]);
    const sides = before080 ? ["left", "right"] : ["left", "right", "stacked"];
    if (!sides.includes(String(qr.side))) {
      errors.push({ loc: [...at, "qr", "side"], msg: `Input should be ${sides.map((side) => `'${side}'`).join(", ")}`, type: "enum" });
    }
    const px = qr.module_px ?? null;
    outside([...at, "qr", "module_px"], px !== null, isWhole(px, LABEL_QR_MODULE_PX_MIN, LABEL_QR_MODULE_PX_MAX), `Input should be ${LABEL_QR_MODULE_PX_MIN} to ${LABEL_QR_MODULE_PX_MAX}`);
    const split = qr.split ?? null;
    outside([...at, "qr", "split"], split !== null, isWhole(split, 0, PACKAGE_FIELDS.size), `Input should be 0 to ${PACKAGE_FIELDS.size}`);
  }
  if (Array.isArray(layout.fields)) {
    layout.fields.forEach((entry: unknown, index) => {
      if (!isRecord(entry)) {
        return;
      }
      unknownKeys(entry, KEYS.field, [...at, "fields", String(index)]);
      const mm = entry.size_mm ?? null;
      outside(
        [...at, "fields", String(index), "size_mm"],
        mm !== null,
        typeof mm === "number" && mm >= LABEL_FONT_MM_MIN && mm <= LABEL_FONT_MM_MAX,
        `Input should be ${LABEL_FONT_MM_MIN} to ${LABEL_FONT_MM_MAX}`,
      );
    });
  }
  return errors;
}

const ZONE_FIELDS: ReadonlySet<string> = new Set(["title", "subtitle", "text"]);
const PACKAGE_FIELDS: ReadonlySet<string> = new Set(["title", "subtitle", "quantity", "brand", "best_before", "stored", "id", "zone", "text"]);
const SIZES: ReadonlySet<string> = new Set(["s", "m", "l"]);
/**
 * Höhe einer Zeile im Verhältnis zur Schrift: eine grobe Regel der Nachbildung. Die Schrift ist die
 * eigene (`size_mm`) oder die ihrer Stufe (`LABEL_FONT_MM_STAGES`).
 */
const LINE_PER_FONT = 1.08;
/** Abstand des QR-Codes zum Rand und zu den Feldern in mm (`SIDE_MM`, `QR_GAP_MM` beim Server). */
const SIDE_MM = 0.5;
const QR_GAP_MM = 1.5;
/** Ränder der Felder oben und unten zusammen (`TOP_MM` und `BOTTOM_MM` beim Server). */
const MARGINS_MM = 2.3;

/** Sätze, mit denen die Nachbildung ablehnt, wie in server/stowly/labels.py. */
export const FAKE_TOO_SHORT = "Für so viele Felder ist das Etikett zu kurz: ein Feld weglassen, kleiner wählen oder länger machen.";
export const FAKE_QR_TOO_LARGE = "Der QR-Code ist für dieses Etikett zu groß: kleiner wählen oder das Etikett länger machen.";
// Übereinander nennt der Server seit 0.8.0 nur, was wirklich hilft (kleinste Schrift, kleinerer QR-Code,
// drehen, andere Anordnung) und zeigt dann womöglich auf den QR-Code; die Nachbildung bleibt beim groben Satz.
const TOO_SMALL = "Für so viele Felder ist das Etikett zu klein: ein Feld weglassen oder kleiner wählen.";
const QR_TOO_LARGE_PAPER = "Der QR-Code ist für dieses Etikett zu groß: kleiner wählen oder ein größeres Papier nehmen.";
const NO_QR_FITS = "Auf dieses Papier passt kein QR-Code, der sich sicher scannen lässt: ein breiteres Papier nehmen.";
/** Anfang des Satzes, wenn neben dem QR-Code keine Spalte bleibt; was hilft, rechnet `noRoomMessage` aus. */
const NO_ROOM = "Neben dem QR-Code bleibt zu wenig Platz für die Felder";

/** Das Feld des QR-Codes samt Ruhezone in mm je Stufe, wie `QR_SIZES` beim Server (Vertrag: `LABEL_QR_STAGE_MM`). */
const QR_MM: Record<LabelKind, Record<LabelSize, number>> = LABEL_QR_STAGE_MM;

/** Die Schrift eines Felds in mm: die eigene oder die ihrer Stufe. */
function fontOf(kind: LabelKind, entry: LabelField): number {
  const stages: Partial<Record<LabelFieldName, Record<LabelSize, number>>> = LABEL_FONT_MM_STAGES[kind];
  return entry.size_mm ?? (stages[entry.field] ?? LABEL_FONT_MM_STAGES.package[entry.field])[entry.size];
}

/** Höhe der Felder in Millimetern; Packungs-ID und Einlagerdatum direkt nacheinander teilen sich eine Zeile. */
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

/** Die Fläche in Leserichtung in mm (auf 0,1 mm gerundet) und Punkten, wie `area_of` beim Server. */
function areaOf(paper: LabelPaper, layout: Pick<LabelLayout, "length_mm" | "turned">): { width: number; height: number; scale: number } {
  const size = imageSize(paper, layout.length_mm, true, layout.turned === true);
  const width = Math.round((size.width * MM_PER_INCH * 10) / DPI) / 10;
  const height = Math.round((size.height * MM_PER_INCH * 10) / DPI) / 10;
  return { width, height, scale: Math.min(size.width / width, size.height / height) };
}

/** Das Feld des QR-Codes samt Ruhezone in mm, wenn `module_px` gilt, wie `qr_field_mm` beim Server. */
function qrFieldMm(kind: LabelKind, px: number, scale: number): number {
  const modules = LABEL_QR_MODULES[kind] + 2 * LABEL_QR_QUIET_MODULES;
  return Math.ceil(((modules * px) / scale) * 100 - 1e-6) / 100;
}

/** Passt der QR-Code? Daneben so hoch wie das Etikett, übereinander so breit; je 0,5 mm Rand dazu. */
function qrFits(edge: number, area: { width: number; height: number }, stacked: boolean): boolean {
  const [centered, anchored] = stacked ? [area.width, area.height] : [area.height, area.width];
  return edge <= centered + 1e-9 && edge + 2 * SIDE_MM <= anchored + 1e-9;
}

/** Was an einer Gestaltung nicht passt, als Satz; null = passt. Fehlt neben dem QR-Code der Platz, nennt er wie der Server, was hilft. */
export function fakeLayoutProblem(kind: LabelKind, paperId: unknown, layout: unknown): string | null {
  const problem = layoutProblem(kind, paperId, layout);
  const paper = fakePaper(typeof paperId === "string" ? paperId : null);
  return problem === NO_ROOM && paper ? noRoomMessage(kind, paper, layout as LabelLayout) : problem;
}

/** Wie `fakeLayoutProblem`, aber ohne Rat bei `NO_ROOM`: Der Rat prüft andere Gestaltungen hiermit. */
function layoutProblem(kind: LabelKind, paperId: unknown, layout: unknown): string | null {
  const paper = fakePaper(typeof paperId === "string" ? paperId : null);
  if (!paper) {
    return "Dieses Papier kennt Stowly nicht.";
  }
  const value = layout as Partial<LabelLayout> | null;
  if (typeof value !== "object" || value === null || !Array.isArray(value.fields) || typeof value.qr !== "object" || value.qr === null) {
    return "Die Gestaltung ist unvollständig.";
  }
  if (fakeContractErrors(value, []).length > 0) {
    return FAKE_NOT_CONTRACT;
  }
  if (paper.kind === "endless") {
    if (typeof value.length_mm !== "number" || !Number.isInteger(value.length_mm) || value.length_mm < FAKE_LENGTH_MIN_MM || value.length_mm > FAKE_LENGTH_MAX_MM) {
      return `Auf einer Endlosrolle ist ein Etikett ${FAKE_LENGTH_MIN_MM} bis ${FAKE_LENGTH_MAX_MM} mm lang.`;
    }
  } else if (value.length_mm !== null) {
    return "Gestanzte Etiketten haben eine feste Länge.";
  }
  if (!SIZES.has(String(value.qr.size))) {
    return "Seite oder Größe des QR-Codes stimmt nicht.";
  }
  if (!["long", "short"].includes(String(value.date)) || typeof value.divider !== "boolean") {
    return "Datum oder Trennlinie stimmt nicht.";
  }
  if (typeof value.text !== "string" || value.text.length > LIMITS.label_text) {
    return `Der eigene Text ist zu lang (höchstens ${LIMITS.label_text} Zeichen).`;
  }
  const allowed = kind === "zone" ? ZONE_FIELDS : PACKAGE_FIELDS;
  const seen = new Set<string>();
  for (const field of value.fields) {
    if (!allowed.has(field.field) || seen.has(field.field) || !SIZES.has(field.size)) {
      return "Ein Feld steht doppelt oder gehört nicht auf dieses Etikett.";
    }
    seen.add(field.field);
    const lines = field.lines ?? null;
    if (lines !== null && (field.field !== "title" || !Number.isInteger(lines) || lines < 1 || lines > 3)) {
      return "Zeilen gibt es nur beim Namen, 1 bis 3.";
    }
  }
  // Zeichenfläche in Leserichtung, wie `area_of` beim Server (gedreht mit getauschten Seiten); dann
  // QR-Code, Platz daneben, Höhe. Länger hilft nur, wo die Länge senkrecht liegt und wachsen kann.
  const turned = value.turned === true;
  const area = areaOf(paper, { length_mm: value.length_mm, turned });
  const lengthVertical = isRotated(paper, value.length_mm) === turned;
  const longest = turned ? FAKE_LENGTH_MAX_MM : Math.min(FAKE_LENGTH_MAX_MM, Math.floor(paper.width_mm));
  const longer = paper.kind === "endless" && lengthVertical && labelLength(paper, value.length_mm) < longest;
  const stacked = value.qr.side === "stacked";
  const px = value.qr.module_px ?? null;
  const qr = px === null ? QR_MM[kind][value.qr.size as LabelSize] : qrFieldMm(kind, px, area.scale);
  if (!qrFits(QR_MM[kind].s, area, stacked)) {
    // Daneben und ungedreht liegt es am Papier; sonst hilft vielleicht die andere Lage oder Anordnung.
    return !stacked && !turned ? NO_QR_FITS : QR_TOO_LARGE_PAPER;
  }
  if (!qrFits(qr, area, stacked)) {
    return longer ? FAKE_QR_TOO_LARGE : QR_TOO_LARGE_PAPER;
  }
  if (!stacked && value.fields.length > 0 && area.width - 2 * SIDE_MM - qr - QR_GAP_MM < 12) {
    return NO_ROOM;
  }
  let needed = fieldsHeight(kind, value.fields);
  if (stacked) {
    // Übereinander: die Felder über und unter dem QR-Code, dazu er selbst mit Abstand zu jedem Band.
    const split = Math.min(value.qr.split ?? 0, value.fields.length);
    const bands = [value.fields.slice(0, split), value.fields.slice(split)].filter((band) => band.length > 0);
    needed = bands.reduce((sum, band) => sum + fieldsHeight(kind, band) + QR_GAP_MM, qr);
  }
  return needed > area.height - MARGINS_MM ? (longer ? FAKE_TOO_SHORT : TOO_SMALL) : null;
}

// Was hilft, wenn neben dem QR-Code der Platz fehlt: wie `_no_room_message` in server/stowly/labels.py,
// mit der groben Prüfung der Nachbildung statt des Renderns.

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
  const { split: _split, ...qr } = layout.qr;
  return { ...layout, qr: { ...qr, side: layout.qr.side === "stacked" ? "left" : "stacked" } };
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
  const lengths = [...new Set([Math.min(FAKE_LENGTH_MAX_MM, Math.floor(paper.width_mm)), FAKE_LENGTH_MAX_MM])].filter((length) => length > current);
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

/** 16 Hex-Zeichen über einen Text (zweimal FNV-1a): fest für denselben Text, wie `template_hash`. */
export function fakeHash(text: string): string {
  let a = 0x811c9dc5;
  let b = 0x01000193 ^ 0x5bd1e995;
  for (let index = 0; index < text.length; index += 1) {
    const code = text.charCodeAt(index);
    a = Math.imul(a ^ code, 0x01000193) >>> 0;
    b = Math.imul(b ^ code, 0x01000193 + 2) >>> 0;
  }
  return a.toString(16).padStart(8, "0") + b.toString(16).padStart(8, "0");
}

/**
 * Die Gestaltung, wie sie in der Vorlage der Nachbildung steht: aufgefüllt, dann ohne die Angaben seit
 * 0.8.0, die ihrer Vorgabe gleichen; `split` begrenzt auf die Zahl der Felder wie beim Server. So hängt
 * der `hash` an dem, was das Etikett ändert, nicht an der Schreibweise, und ohne neue Angaben steht darin
 * dieselbe Gestaltung wie vor 0.8.0.
 */
function templateLayout(layout: LabelLayout): LabelLayout {
  const full = fakeFilledLayout(layout);
  const split = full.qr.side === "stacked" ? Math.min(full.qr.split ?? 0, full.fields.length) : 0;
  return {
    length_mm: full.length_mm,
    qr: { side: full.qr.side, size: full.qr.size, ...(full.qr.module_px === null ? {} : { module_px: full.qr.module_px }), ...(split > 0 ? { split } : {}) },
    fields: full.fields.map(({ size_mm, ...entry }) => (size_mm === null || size_mm === undefined ? entry : { ...entry, size_mm })),
    date: full.date,
    text: full.text,
    divider: full.divider,
    ...(full.turned === true ? { turned: true } : {}),
  };
}

/**
 * Die Vorlage einer Etikettenart aus einer Gestaltung: Format 1 für die 62-mm-Endlosrolle ohne
 * Drehung, sonst Format 2 mit `media` und `rotate`; gedreht (seit 0.8.0) immer Format 3 mit der Drehung
 * gegen die Lage des Papiers (docs/etiketten.md, 3.4). Elemente gibt es keine; die Gestaltung steht nur
 * in der Nachbildung mit darin, damit sich der `hash` mit ihr ändert.
 */
export function fakeTemplate(kind: LabelKind, design: LabelDesign): Record<string, unknown> {
  const paper = fakePaper(design.paper) ?? (fakePaper("62") as LabelPaper);
  const layout = templateLayout(design[kind]);
  const rotated = isRotated(paper, layout.length_mm);
  const turned = layout.turned === true;
  const schema = turned ? 3 : paper.id === "62" && !rotated ? 1 : 2;
  return {
    schema,
    name: kind,
    media: { id: paper.id, kind: paper.kind, width_mm: paper.width_mm, length_mm: labelLength(paper, layout.length_mm) },
    ...(schema === 1 ? {} : { rotate: rotated !== turned ? 90 : 0 }),
    elements: [],
    layout,
  };
}

// ------------------------------------------------------------------------------------------
// PNG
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

/** Ein Block des PNG: Länge, Art, Daten, Prüfsumme. */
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

/** Rohdaten als zlib-Strom aus ungepackten Blöcken: kein Packen nötig, und jeder Leser versteht es. */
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

function concat(parts: readonly Uint8Array[]): Uint8Array {
  const out = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0));
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}

/**
 * Ein 1-Bit-PNG (weiß, schwarzer Rahmen von 2 Pixeln) in der gewünschten Größe: der Platzhalter der
 * Nachbildung für jedes „gerenderte" Etikett. `pixel` kann einzelne Punkte schwarz färben.
 */
export function framePng(width: number, height: number, pixel?: (x: number, y: number) => boolean): Uint8Array {
  const rowBytes = Math.ceil(width / 8);
  const raw = new Uint8Array((rowBytes + 1) * height);
  for (let y = 0; y < height; y += 1) {
    const row = y * (rowBytes + 1);
    raw[row] = 0;
    for (let x = 0; x < width; x += 1) {
      const black = x < 2 || y < 2 || x >= width - 2 || y >= height - 2 || (pixel?.(x, y) ?? false);
      if (!black) {
        const index = row + 1 + (x >> 3);
        raw[index] = (raw[index] as number) | (0x80 >> (x & 7));
      }
    }
  }
  const header = new Uint8Array(13);
  const view = new DataView(header.buffer);
  view.setUint32(0, width);
  view.setUint32(4, height);
  header[8] = 1; // 1 Bit je Punkt, Graustufen (Farbtyp 0)
  return concat([new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk("IHDR", header), chunk("IDAT", zlibStored(raw)), chunk("IEND", new Uint8Array(0))]);
}

/** Bytes als Base64, ohne Node. */
export function toBase64(bytes: Uint8Array): string {
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
  }
  return btoa(binary);
}
