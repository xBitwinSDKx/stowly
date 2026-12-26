/**
 * Hinweise auf Rückrufe außerhalb ihrer eigenen Karten (seit 0.9.0): das Kennzeichen an Zeile, Charge und
 * Karte und der Hinweis über dem Bestand. Die Karten selbst stehen auf der Seite Warnungen
 * (features/warnings/Recalls.tsx).
 */
import { productTitle, PUSH_PATHS, type RecallLevel } from "@/contract";
import { Notice, packagesText } from "@/ui";
import { Badge, ButtonLink } from "@/ui/base";
import { WarningIcon } from "@/ui/icons";

import type { AttentionCount } from "./model";
import type { StockData } from "./useStock";

/** Kennzeichen und Farbe je Stufe, überall dieselben. */
export const RECALL_LEVELS: Readonly<Record<RecallLevel, { label: string; tone: "danger" | "warn" }>> = {
  recall: { label: "Rückruf", tone: "danger" },
  check: { label: "Rückruf prüfen", tone: "warn" },
};

/** „Rückruf“ oder „Rückruf prüfen“; ohne Hinweis nichts. */
export function RecallBadge({ level }: { level: RecallLevel | null }) {
  if (level === null) {
    return null;
  }
  return (
    <Badge tone={RECALL_LEVELS[level].tone} title="Passt zu einer Meldung auf lebensmittelwarnung.de">
      {RECALL_LEVELS[level].label}
    </Badge>
  );
}

/** Was Pille und Menü zählen, zum Vorlesen: „14 Packungen, davon 7 mit Hinweis auf einen Rückruf“. */
export function attentionText({ total, recalled }: AttentionCount): string {
  return `${packagesText(total)}, davon ${String(recalled)} mit Hinweis auf einen Rückruf`;
}

/** Farbe dieser Zahl: Bernstein wie bisher, mit einem „Rückruf“ die dringliche. */
export function attentionTone({ recall }: AttentionCount): "danger" | "warn" {
  return RECALL_LEVELS[recall ?? "check"].tone;
}

/** Über dem Bestand: welche Produkte zu einer Meldung passen, mit dem Weg zu den Karten. Ohne offenen Hinweis nichts. */
export function RecallNotice({ stock }: { stock: Pick<StockData, "attention" | "entries" | "recalls"> }) {
  const level = stock.attention.recall;
  if (level === null) {
    return null;
  }
  const titles = [...new Map(stock.entries.filter((entry) => entry.recall !== null).map((entry) => [entry.pkg.product_id, productTitle(entry.product)])).values()];
  const reports = new Set(stock.recalls.open.map((match) => match.hit.key)).size;
  return (
    <Notice
      tone={RECALL_LEVELS[level].tone}
      icon={<WarningIcon />}
      title={RECALL_LEVELS[level].label}
      action={
        <ButtonLink to={PUSH_PATHS.recalls} size="sm">
          Ansehen
        </ButtonLink>
      }
    >
      {titles.length === 1
        ? `„${titles[0] ?? ""}“ passt zu ${reports === 1 ? "einer Meldung" : `${String(reports)} Meldungen`} auf lebensmittelwarnung.de.`
        : `${String(titles.length)} Produkte passen zu Meldungen auf lebensmittelwarnung.de.`}
    </Notice>
  );
}
