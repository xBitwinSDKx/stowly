/** Abstände in Tagen in Worten. Hier und nicht in ui/format.ts, weil auch `BestBeforeField` sie braucht. */
import type { ExpiryState } from "@/contract";

/** Betrag eines Abstands in Worten, im Dativ: "9 Tagen", "etwa 4 Monaten", "etwa 2 Jahren". */
export function span(days: number): string {
  if (days < 60) {
    return `${String(days)} Tagen`;
  }
  if (days < 730) {
    return `etwa ${String(Math.round(days / 30.44))} Monaten`;
  }
  return `etwa ${String(Math.round(days / 365.25))} Jahren`;
}

/**
 * Abstand zu heute in Worten: "heute", "morgen", "in 9 Tagen", "in etwa 4 Monaten",
 * "gestern", "vor 3 Tagen".
 * @param days Tage ab heute; negativ = Vergangenheit (`daysUntil`)
 */
export function relativeDays(days: number): string {
  if (days === 0) {
    return "heute";
  }
  if (days === 1) {
    return "morgen";
  }
  if (days === -1) {
    return "gestern";
  }
  return days > 0 ? `in ${span(days)}` : `vor ${span(-days)}`;
}

/**
 * Was eine Warnstufe für eine Packung heißt: "seit 3 Tagen abgelaufen", "läuft heute ab",
 * "läuft in 9 Tagen ab". Für "ok" der bloße Abstand, ohne MHD ein leerer Text.
 */
export function expiryText(state: ExpiryState, days: number | null): string {
  if (days === null || state === "none") {
    return "";
  }
  if (state === "expired") {
    return days === -1 ? "seit gestern abgelaufen" : `seit ${span(-days)} abgelaufen`;
  }
  if (state === "soon") {
    if (days === 0) {
      return "läuft heute ab";
    }
    return days === 1 ? "läuft morgen ab" : `läuft in ${span(days)} ab`;
  }
  return relativeDays(days);
}
