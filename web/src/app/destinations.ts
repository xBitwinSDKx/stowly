import { ROUTES } from "@/contract";
import { BellIcon, ChefHatIcon, HistoryIcon, PrinterIcon, RefreshIcon, SettingsIcon, ShoppingIcon, StatsIcon, StockIcon, ZonesIcon, type IconType } from "@/ui/icons";

import type { Features } from "./features";

/** Ein Ziel der Navigation. */
export interface Destination {
  to: string;
  label: string;
  icon: IconType;
}

const STOCK: Destination = { to: ROUTES.stock, label: "Bestand", icon: StockIcon };
const SHOPPING: Destination = { to: ROUTES.shopping, label: "Einkaufsliste", icon: ShoppingIcon };
const COOK: Destination = { to: ROUTES.cook, label: "Was koche ich?", icon: ChefHatIcon };
const ZONES: Destination = { to: ROUTES.zones, label: "Zonen", icon: ZonesIcon };
const SETTINGS: Destination = { to: ROUTES.settings, label: "Einstellungen", icon: SettingsIcon };

/** Die Schalter, nach denen sich die Navigation richtet (seit 0.8.0). */
export type NavFeatures = Pick<Features, "cook" | "shopping" | "stats">;

/** Ohne Angabe ist alles an, wie vor 0.8.0. */
const ALL_ON: NavFeatures = { cook: true, shopping: true, stats: true };

/**
 * Die Navigation des Entwurfs. Die Einkaufsliste steht gleich hinter dem Bestand: Am Handy ist
 * sie im Laden die wichtigste Ansicht. „Was koche ich?" folgt ihr (seit 0.6.0): Es macht aus dem,
 * was bald abläuft, ein Essen, und was dafür fehlt, kommt auf die Liste. „Zonen" gibt es nur mit
 * mehr als einer Zone; die Zonenverwaltung bleibt dann über die Einstellungen erreichbar.
 * Seit 0.8.0 fehlen Einkaufsliste und „Was koche ich?", solange sie unter „Funktionen" aus sind.
 */
export function primaryDestinations(multiZone: boolean, features: NavFeatures = ALL_ON): Destination[] {
  return [STOCK, features.shopping ? SHOPPING : null, features.cook ? COOK : null, multiZone ? ZONES : null, SETTINGS].filter(
    (item): item is Destination => item !== null,
  );
}

/**
 * Die weiteren Bereiche: kleine Symbole in der Seitenleiste, Einträge in den Menüs. Die Statistik
 * steht neben der Lösch-Historie: Beide zeigen, was entnommen wurde.
 */
export const SECONDARY_DESTINATIONS: readonly Destination[] = [
  { to: ROUTES.warnings, label: "Warnungen", icon: BellIcon },
  { to: ROUTES.history, label: "Lösch-Historie", icon: HistoryIcon },
  { to: ROUTES.stats, label: "Statistik", icon: StatsIcon },
  { to: ROUTES.printers, label: "Drucker", icon: PrinterIcon },
  { to: ROUTES.sync, label: "Sync-Status", icon: RefreshIcon },
];

/** Die weiteren Bereiche, die gerade an sind: Seit 0.8.0 fehlt die Statistik, solange sie aus ist. */
export function secondaryDestinations(features: NavFeatures = ALL_ON): Destination[] {
  return SECONDARY_DESTINATIONS.filter((item) => item.to !== ROUTES.stats || features.stats);
}
