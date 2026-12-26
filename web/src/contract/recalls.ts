/**
 * Rückrufe (seit 0.9.0): Regeln, die Kern, Attrappe und mehrere Ansichten brauchen
 * (docs/integrationen.md, Abschnitt 15).
 *
 * Verglichen wird nur am Server: Er nennt je Hinweis (`RecallHit`) die Packungen, zu denen eine Meldung
 * passt, auch ausgeblendete. Eben entnommene stehen noch darin, bis er wieder geantwortet hat; deshalb
 * verbinden die Funktionen für die Anzeige jeden Hinweis mit dem Bestand. Dieselbe Meldung kann mehrmals
 * vorkommen (je Stufe und Grund einmal), dann mit demselben Schlüssel.
 */
import type { Package, RecallHit, RecallLevel, RecallState } from "./api.gen";

type Stocked = Pick<Package, "id" | "removed_at">;

/** Ein Hinweis und die Packungen im Bestand, um die es geht: nie leer, in der Reihenfolge von `package_ids`. */
export interface RecallMatch<P extends Stocked = Package> {
  hit: RecallHit;
  packages: P[];
}

/** Der leere Stand: noch nicht geprüft, oder in den Einstellungen ausgeschaltet. */
export const NO_RECALLS: RecallState = { checked_at: null, problem: null, reports: 0, compared: 0, hits: [], more: 0 };

function matches<P extends Stocked>(state: RecallState | null | undefined, packages: readonly P[] | null | undefined, dismissed: boolean): RecallMatch<P>[] {
  if (!state || !packages || state.hits.length === 0) {
    return [];
  }
  const stock = new Map(packages.filter((pkg) => pkg.removed_at === null).map((pkg) => [pkg.id, pkg]));
  return state.hits
    .map((hit) => {
      const hidden = new Set(hit.dismissed_ids);
      return { hit, packages: hit.package_ids.flatMap((id) => (hidden.has(id) === dismissed ? (stock.get(id) ?? []) : [])) };
    })
    .filter((match) => match.packages.length > 0);
}

/** Die offenen Hinweise: je Hinweis die Packungen, die im Bestand und nicht ausgeblendet sind. Einer ohne solche fällt weg. */
export function openRecalls<P extends Stocked>(state: RecallState | null | undefined, packages: readonly P[] | null | undefined): RecallMatch<P>[] {
  return matches(state, packages, false);
}

/** Ebenso die ausgeblendeten („Nicht betroffen“), soweit die Packungen noch im Bestand sind. */
export function dismissedRecalls<P extends Stocked>(state: RecallState | null | undefined, packages: readonly P[] | null | undefined): RecallMatch<P>[] {
  return matches(state, packages, true);
}

/** Packungs-ID -> höchste Stufe ihrer offenen Hinweise („recall“ vor „check“). Fehlt eine Packung, hat sie keinen. */
export function recallLevels(state: RecallState | null | undefined, packages: readonly Stocked[] | null | undefined): Map<string, RecallLevel> {
  const levels = new Map<string, RecallLevel>();
  for (const { hit, packages: open } of openRecalls(state, packages)) {
    for (const { id } of open) {
      if (hit.level === "recall" || !levels.has(id)) {
        levels.set(id, hit.level);
      }
    }
  }
  return levels;
}

/**
 * Was `data.recalls` zeigt: Mit dem Schalter (`recalls_enabled`) aus ist der Stand sofort leer, nicht erst mit der
 * nächsten Antwort. Fehlt der Schalter, gilt er als an; was der Server nicht prüft (null), bleibt null.
 */
export function shownRecalls(state: RecallState | null, enabled: boolean | undefined): RecallState | null {
  return state !== null && enabled === false ? NO_RECALLS : state;
}

/**
 * Welche dieser Packungen `recall.dismiss` ändert: Sie gehören zu einem Hinweis mit dem Schlüssel und stehen noch anders
 * da. Nennt der Server nicht alle Hinweise (`more`), fehlen zuerst die ganz ausgeblendeten: Einen unbekannten wieder zu
 * zeigen kann dann etwas ändern, und alle Packungen zählen.
 */
export function recallChanges(state: RecallState | null, key: string, packageIds: readonly string[], dismissed: boolean): string[] {
  const hits = (state?.hits ?? []).filter((hit) => hit.key === key);
  if (!dismissed && hits.length === 0 && (state?.more ?? 0) > 0) {
    return [...packageIds];
  }
  return packageIds.filter((id) => hits.some((hit) => hit.package_ids.includes(id) && hit.dismissed_ids.includes(id) !== dismissed));
}

/** Der Stand nach `recall.dismiss`; derselbe, wenn sich nichts ändert. */
export function dismissRecall(state: RecallState | null, key: string, packageIds: readonly string[], dismissed: boolean): RecallState | null {
  const changed = new Set(recallChanges(state, key, packageIds, dismissed));
  if (state === null || changed.size === 0) {
    return state;
  }
  const hits = state.hits.map((hit) =>
    hit.key === key ? { ...hit, dismissed_ids: hit.package_ids.filter((id) => (changed.has(id) ? dismissed : hit.dismissed_ids.includes(id))) } : hit,
  );
  return { ...state, hits };
}
