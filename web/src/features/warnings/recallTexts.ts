/**
 * Die Sätze zu Rückrufen auf der Seite Warnungen (docs/integrationen.md, Abschnitt 15): was zur Packung passt und
 * noch zu vergleichen ist, und was der Fuß über die Prüfung sagt. Reine Funktionen ohne React.
 */
import { daysBetween, formatDate, formatTimestamp, toLocalDate, type RecallHit, type RecallState } from "@/contract";
import { plural, relativeDays } from "@/ui";

const PORTAL = "https://www.lebensmittelwarnung.de/";

/** Wohin „Meldung ansehen“ führt; null, wenn die Adresse nicht zum Portal gehört: Dorthin verweist die App nicht. */
export function reportUrl({ url }: Pick<RecallHit, "url">): string | null {
  return url.startsWith(PORTAL) ? url : null;
}

/** Warum der Hinweis da ist und was am Regal noch zu vergleichen bleibt. */
export function matchText({ level, basis, manufacturer, best_before, lots }: Pick<RecallHit, "level" | "basis" | "manufacturer" | "best_before" | "lots">): string {
  if (level === "recall") {
    return `Barcode und MHD stehen in der Meldung.${lots === null ? "" : " Bitte die Charge mit der auf der Packung vergleichen."}`;
  }
  if (basis === "barcode") {
    // Ohne das Feld „Haltbarkeit“ gibt es auf der Packung nichts zu vergleichen. Ein MHD kann trotzdem in der Meldung stehen.
    return best_before === null
      ? "Der Barcode steht in der Meldung. Ob deine Packung gemeint ist, bitte in der Meldung nachsehen."
      : "Der Barcode steht in der Meldung. Ob das MHD betroffen ist, bitte auf der Packung nachsehen.";
  }
  const named = "Name und MHD passen zur Meldung.";
  if (manufacturer === null && lots === null) {
    return `${named} Ob deine Packung gemeint ist, bitte in der Meldung nachsehen.`;
  }
  const compare = lots === null ? "Der Hersteller zeigt" : manufacturer === null ? "Die Charge zeigt" : "Hersteller und Charge zeigen";
  return `${named} ${compare}, ob deine Packung gemeint ist.`;
}

/** Was die Meldung nennt, zum Vergleichen; was sie nicht nennt, fehlt. */
export function reportFacts({ reason, manufacturer, best_before, lots }: Pick<RecallHit, "reason" | "manufacturer" | "best_before" | "lots">): { label: string; text: string }[] {
  const facts = [
    { label: "Grund", text: reason },
    { label: "Hersteller", text: manufacturer },
    { label: "MHD", text: best_before },
    { label: "Charge", text: lots },
  ];
  return facts.filter((fact): fact is { label: string; text: string } => fact.text !== null);
}

/** Warum Stowly gerade nicht prüfen kann; null, solange alles klappt. */
export function problemText({ problem, checked_at }: Pick<RecallState, "problem" | "checked_at">): string | null {
  if (problem === "format") {
    return "Die Liste von lebensmittelwarnung.de sieht anders aus als erwartet; Rückrufe werden gerade nicht geprüft. Bitte nach einem Update von Stowly sehen.";
  }
  if (problem === "unreachable") {
    return checked_at === null
      ? "Stowly erreicht lebensmittelwarnung.de nicht; Rückrufe werden gerade nicht geprüft."
      : `Stowly erreicht lebensmittelwarnung.de seit dem ${formatDate(toLocalDate(new Date(checked_at))).slice(0, 6)} nicht. Bisherige Hinweise bleiben stehen.`;
  }
  return null;
}

/** „heute, 17:42“, „gestern, 17:42“, davor mit Datum. */
function momentText(timestamp: string, today: string): string {
  const days = daysBetween(today, toLocalDate(new Date(timestamp)));
  const text = formatTimestamp(timestamp);
  return days === 0 || days === -1 ? `${relativeDays(days)}${text.slice(text.indexOf(","))}` : text;
}

/**
 * Wann zuletzt geprüft wurde und wie weit das trägt, sonst wann es das erste Mal geschieht; null, wenn dazu schon
 * die Störung (`problemText`) alles sagt.
 * @param stocked liegt etwas im Bestand? Ohne prüft der Server nicht.
 */
export function checkedText({ checked_at, problem, reports, compared }: RecallState, today: string, stocked: boolean): string | null {
  if (checked_at !== null) {
    const comparable =
      compared === reports
        ? `Alle ${String(reports)} Meldungen ließen sich vergleichen.`
        : `${String(compared)} von ${String(reports)} Meldungen ließen sich vergleichen, die übrigen nennen kein lesbares MHD.`;
    return `Rückrufe zuletzt geprüft: ${momentText(checked_at, today)}. ${comparable} Kein Hinweis heißt nicht, dass es keinen Rückruf gibt.`;
  }
  if (problem !== null) {
    return null;
  }
  return stocked ? "Rückrufe prüft Stowly zum ersten Mal zwischen 8 und 21 Uhr." : "Rückrufe prüft Stowly, sobald etwas eingelagert ist.";
}

/**
 * Passen noch mehr Meldungen als gezeigt? Der Server nennt offene Hinweise vor ganz ausgeblendeten: Steht schon ein
 * solcher da, fehlen nur weitere ausgeblendete.
 */
export function moreToCome({ hits, more }: Pick<RecallState, "hits" | "more">): boolean {
  return more > 0 && hits.every((hit) => hit.package_ids.some((id) => !hit.dismissed_ids.includes(id)));
}

/** „1 Hinweis ausgeblendet.“, „3 Hinweise ausgeblendet.“ */
export function dismissedText(count: number): string {
  return `${plural(count, "Hinweis", "Hinweise")} ausgeblendet.`;
}
