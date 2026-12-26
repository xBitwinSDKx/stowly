/**
 * Funktionen, die der Haushalt ein- und ausschalten kann (seit 0.8.0, Einstellungen „Funktionen“;
 * docs/plan-0.8.md, Teil 5). Die Schalter gelten für alle Geräte und kommen mit dem Abgleich.
 */
import { useMemo } from "react";

import type { HouseholdSettings } from "@/contract/api.gen";
import { useCore, useLive } from "@/contract/react";

/** Was gerade an ist. */
export interface Features {
  /** „Was koche ich?“: Menüpunkt, Knopf bei den Warnungen, die Seite /kochen. */
  readonly cook: boolean;
  /** Vorschläge von Claude; nur zusammen mit `cook`. */
  readonly ai: boolean;
  /** Die Einkaufsliste samt aller Knöpfe „Auf die Einkaufsliste“ und dem Feld „Mindestbestand“. */
  readonly shopping: boolean;
  /** Die Statistik. */
  readonly stats: boolean;
  /** Seit 0.9.0: Rückrufe prüfen. Ob der Server das überhaupt kann, sagt `data.recalls` (sonst null). */
  readonly recalls: boolean;
}

type Switches = Pick<HouseholdSettings, "cook_enabled" | "ai_enabled" | "shopping_enabled" | "stats_enabled" | "recalls_enabled">;

/**
 * Die Schalter aus den Einstellungen. Fehlt ein Feld, gilt es als an: Ein Server vor 0.8.0 kennt sie
 * nicht (`recalls_enabled` vor 0.9.0), und vor dem ersten Abgleich gibt es noch keine Einstellungen.
 */
export function featuresOf(settings: Partial<Switches> | null | undefined): Features {
  const cook = settings?.cook_enabled !== false;
  return {
    cook,
    ai: cook && settings?.ai_enabled !== false,
    shopping: settings?.shopping_enabled !== false,
    stats: settings?.stats_enabled !== false,
    recalls: settings?.recalls_enabled !== false,
  };
}

/** Die Schalter dieses Haushalts; rendert neu, sobald sich einer ändert. */
export function useFeatures(): Features {
  const core = useCore();
  const settings = useLive(core.data.settings);
  const cook = settings?.cook_enabled;
  const ai = settings?.ai_enabled;
  const shopping = settings?.shopping_enabled;
  const stats = settings?.stats_enabled;
  const recalls = settings?.recalls_enabled;
  return useMemo(
    () => featuresOf({ cook_enabled: cook, ai_enabled: ai, shopping_enabled: shopping, stats_enabled: stats, recalls_enabled: recalls }),
    [cook, ai, shopping, stats, recalls],
  );
}
