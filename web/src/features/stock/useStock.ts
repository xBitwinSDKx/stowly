import { useMemo } from "react";

import {
  dismissedRecalls,
  openRecalls,
  recallLevels,
  useCore,
  useLive,
  type HouseholdSettings,
  type Product,
  type RecallLevel,
  type RecallMatch,
  type RecallState,
  type Zone,
} from "@/contract";
import { useToday } from "@/ui";

import { buildEntries, countAttention, countWarnings, type AttentionCount, type StockEntry, type WarningCount } from "./model";

/** Seit 0.9.0: die Hinweise auf Rückrufe. Solange der Server nicht prüft oder die App lädt, ist alles leer. */
export interface StockRecalls {
  /** Der Stand des Servers; null, wenn er nicht prüft oder älter ist, undefined beim Laden. */
  state: RecallState | null | undefined;
  /** Offene Hinweise mit den Packungen, um die es geht, das Dringendste zuerst. */
  open: RecallMatch[];
  /** Ausgeblendete Hinweise, soweit die Packungen noch im Bestand sind. */
  dismissed: RecallMatch[];
  /** Packungs-ID -> höchste Stufe ihrer offenen Hinweise. */
  levels: ReadonlyMap<string, RecallLevel>;
}

export interface StockData {
  /** false, solange der Kern noch lädt: Die Ansichten zeigen dann einen Platzhalter. */
  ready: boolean;
  /** Jede Packung des Bestands mit Produkt, Zone und Warnstufe. */
  entries: StockEntry[];
  products: Product[];
  /** Alle Zonen in ihrer Reihenfolge. */
  zones: Zone[];
  settings: HouseholdSettings | undefined;
  /** Heute als "YYYY-MM-DD". */
  today: string;
  /**
   * Gibt es mehr als eine Zone? Nur dann zeigt die Oberfläche überhaupt etwas zu Zonen
   * (Karten, Spalte, Filter, Navigationspunkt).
   */
  multiZone: boolean;
  /** Abgelaufene und bald ablaufende Packungen. */
  warnings: WarningCount;
  recalls: StockRecalls;
  /** Packungen mit Warnung oder offenem Hinweis auf einen Rückruf: die Zahl der Pille. */
  attention: AttentionCount;
}

const NO_PRODUCTS: Product[] = [];
const NO_ZONES: Zone[] = [];
const NO_ENTRIES: StockEntry[] = [];

/** Der Bestand, wie ihn die Ansichten brauchen. Rendert bei jeder Änderung des Kerns neu. */
export function useStock(): StockData {
  const core = useCore();
  const packages = useLive(core.data.packages);
  const products = useLive(core.data.products);
  const zones = useLive(core.data.zones);
  const settings = useLive(core.data.settings);
  const state = useLive(core.data.recalls);
  const today = useToday();

  // Auf die Rückrufe wartet keine Ansicht: Bis sie da sind, sieht die App aus wie ohne sie.
  const ready = packages !== undefined && products !== undefined && zones !== undefined && settings !== undefined;

  const recalls = useMemo<StockRecalls>(
    () => ({ state, open: openRecalls(state, packages), dismissed: dismissedRecalls(state, packages), levels: recallLevels(state, packages) }),
    [state, packages],
  );
  const entries = useMemo(
    () => (packages && settings ? buildEntries(packages, products ?? NO_PRODUCTS, zones ?? NO_ZONES, settings, today, recalls.levels) : NO_ENTRIES),
    [packages, products, zones, settings, today, recalls.levels],
  );
  const warnings = useMemo(() => countWarnings(entries), [entries]);
  const attention = useMemo(() => countAttention(entries), [entries]);

  return {
    ready,
    entries,
    products: products ?? NO_PRODUCTS,
    zones: zones ?? NO_ZONES,
    settings,
    today,
    multiZone: (zones?.length ?? 0) > 1,
    warnings,
    recalls,
    attention,
  };
}
