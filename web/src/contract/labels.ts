/**
 * Daten eines Etiketts (Vertrag, docs/etiketten.md, „Daten").
 *
 * Die App schickt dem Druckdienst fertig formatierte Zeichenketten: Der Pi im Keller
 * hat keine Uhr und kennt keine Sprache. Die Vorlage setzt die Werte nur noch ein.
 */
import type { DriverStatus, HouseholdSettings, Package, PackageLabelData, Printer, PrintJob, PrintJobState, Product, Zone, ZoneLabelData } from "./api.gen";
import { packageQr, zoneQr } from "./qr";
import { formatDate, toLocalDate } from "./time";

/** Wahr, solange ein Produkt noch keinen Namen hat (angelegt über einen unbekannten Barcode). */
export function isPlaceholder(product: Pick<Product, "name">): boolean {
  return product.name.trim() === "";
}

/** Anzeigename eines Produkts: der Name, bei Platzhaltern der erste Barcode. */
export function productTitle(product: Pick<Product, "name" | "barcodes"> | undefined): string {
  if (!product) {
    return "Unbekanntes Produkt";
  }
  const name = product.name.trim();
  if (name !== "") {
    return name;
  }
  return product.barcodes[0] ?? "Unbekanntes Produkt";
}

/** Marke und Packungsgröße in einer Zeile, wie die App sie zeigt; leer, wenn beides fehlt. */
export function productSubtitle(product: Pick<Product, "brand" | "quantity"> | undefined): string {
  if (!product) {
    return "";
  }
  return [product.brand.trim(), product.quantity.trim()].filter((part) => part !== "").join(" · ");
}

/**
 * Die Zeile unter dem Produktnamen auf dem Etikett: Packungsgröße und Marke; leer, wenn beides
 * fehlt. Anders als in der App steht die Größe vorn: Ist die Zeile zu lang, kürzt der Renderer
 * sie am Ende, und das trifft dann die Marke, nicht die Größe (docs/etiketten.md, 3.3).
 */
export function labelSubtitle(product: Pick<Product, "brand" | "quantity"> | undefined): string {
  if (!product) {
    return "";
  }
  return [product.quantity.trim(), product.brand.trim()].filter((part) => part !== "").join(" · ");
}

/** "25.03.2027" -> "25.03.27" (kurzes Datum auf dem Etikett); leer bleibt leer. */
function shortDate(date: string): string {
  return date.slice(0, 6) + date.slice(8);
}

/**
 * Daten für das Etikett einer Packung. Seit 0.5.0 stehen alle Felder immer drin, auch der Name
 * der Zone: Was gedruckt wird, entscheidet die Vorlage aus der Gestaltung des Haushalts.
 */
export function packageLabelData(
  pkg: Pick<Package, "id" | "best_before" | "created_at">,
  product: Pick<Product, "name" | "barcodes" | "brand" | "quantity"> | undefined,
  zone: Pick<Zone, "name"> | undefined,
): PackageLabelData {
  const bestBefore = pkg.best_before === null ? "" : formatDate(pkg.best_before);
  const stored = formatDate(toLocalDate(new Date(pkg.created_at)));
  return {
    qr: packageQr(pkg.id),
    id: pkg.id,
    title: productTitle(product),
    subtitle: labelSubtitle(product),
    best_before: bestBefore,
    stored,
    zone: zone?.name ?? "",
    brand: product?.brand.trim() ?? "",
    quantity: product?.quantity.trim() ?? "",
    best_before_short: shortDate(bestBefore),
    stored_short: shortDate(stored),
  };
}

/** Daten für das Etikett einer Zone. */
export function zoneLabelData(zone: Pick<Zone, "id" | "name">): ZoneLabelData {
  return {
    qr: zoneQr(zone.id),
    title: zone.name,
    subtitle: "Lagerzone",
  };
}

/** Wo `printerIdForJob` nachschlägt. Kern und Oberfläche reichen ihre eigene Datenhaltung herein. */
export interface PrinterLookup {
  package(id: string): Pick<Package, "zone_id"> | undefined;
  zone(id: string): Pick<Zone, "printer_id"> | undefined;
  printer(id: string): Pick<Printer, "id" | "deleted_at"> | undefined;
  settings: Pick<HouseholdSettings, "default_printer_id"> | null | undefined;
}

/**
 * Welcher Drucker ein Etikett druckt (docs/etiketten.md, Abschnitt 4, „Welcher Drucker"):
 * der am Etikett genannte, sonst der Drucker der Zone (bei Packungen die Zone, in der die
 * Packung jetzt liegt), sonst der Standarddrucker des Haushalts. Ein gelöschter oder
 * unbekannter Drucker zählt auf jeder Stufe als nicht gesetzt. null = es gibt keinen;
 * das Etikett bleibt dann ausstehend.
 */
export function printerIdForJob(job: Pick<PrintJob, "printer_id" | "package_id" | "zone_id">, lookup: PrinterLookup): string | null {
  const usable = (id: string | null | undefined): string | null => {
    if (id === null || id === undefined) {
      return null;
    }
    const printer = lookup.printer(id);
    return printer && printer.deleted_at === null ? printer.id : null;
  };
  const zoneId = job.zone_id ?? (job.package_id === null ? null : (lookup.package(job.package_id)?.zone_id ?? null));
  const zone = zoneId === null ? undefined : lookup.zone(zoneId);
  return usable(job.printer_id) ?? usable(zone?.printer_id) ?? usable(lookup.settings?.default_printer_id);
}

/** Zwischenstände eines Etiketts beim Druckdienst. */
const PROGRESS_STATES: ReadonlySet<PrintJobState> = new Set(["queued", "printing"]);
/** Ein Ausgang (auch der offene, "unknown") oder verworfen. */
const OUTCOME_STATES: ReadonlySet<PrintJobState> = new Set(["printed", "sent", "failed", "cancelled", "unknown"]);

/**
 * Würde eine Meldung einen Zwischenstand (`queued`, `printing`) über ein Etikett schreiben, das
 * schon einen Ausgang hat oder verworfen ist? Dann bleibt sie ohne Wirkung, gleich welchen
 * Zeitpunkt sie trägt (docs/sync-protokoll.md, 6.6): beim Server (`print.report` und sein eigenes
 * Fortschreiben, `progress_after_outcome` in server/stowly/sync/handlers.py), in der lokalen
 * Vorwegnahme des Kerns, in den Nachbildungen und in der Attrappe.
 */
export function progressAfterOutcome(current: PrintJobState, reported: PrintJobState): boolean {
  return PROGRESS_STATES.has(reported) && OUTCOME_STATES.has(current);
}

/**
 * Was mit einem Drucker nicht stimmt, laut dem Zustand, den sein Druckdienst meldet, als Code
 * (`PRINTER_ERROR_CODES` oder "not_ready"); null = bereit. Die eine Regel für das Urteil nach
 * „Verbindung prüfen“ und für `PrinterContact.state`; dort zählt "busy" als bereit, weil der Drucker
 * dann gerade druckt oder ein anderes Gerät seinen Zustand abfragt.
 */
export function printerTrouble(status: DriverStatus): string | null {
  if (!status.reachable) {
    return "offline";
  }
  const first = status.errors[0];
  if (first !== undefined) {
    return first;
  }
  if (status.media_detected === false) {
    return "no_media";
  }
  return status.ready === false ? "not_ready" : null;
}
