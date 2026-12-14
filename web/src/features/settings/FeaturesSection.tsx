import { useEffect, useState } from "react";
import { useLocation } from "react-router";

import { FEATURE_SWITCHES, useCore, useLive, type Command, type HouseholdSettings, type SettingsChanges, type SyncProblem } from "@/contract";
import { featuresOf } from "@/app/features";
import { List, Notice, Section } from "@/ui";
import { Button, Switch } from "@/ui/base";
import { WarningIcon } from "@/ui/icons";

import styles from "./SettingsPage.module.css";

/** Das Sprungziel des Abschnitts: Die Hinweise der ausgeschalteten Seiten führen hierher. */
export const FEATURES_ANCHOR = "funktionen";

/** Was jeder Schalter sagt: was verschwindet, wenn er aus ist. */
export const FEATURE_HINTS = {
  cook: "Aus fehlen der Menüpunkt, der Knopf bei den Warnungen und der Abschnitt „KI-Vorschläge“; die Seite zeigt nur noch den Weg hierher.",
  ai: "Aus bleiben auf „Was koche ich?“ Zutaten und Such-Links, und nichts geht an Anthropic. Ein gespeicherter API-Schlüssel bleibt.",
  aiNeedsCook: "Geht nur zusammen mit „Was koche ich?“.",
  shopping: "Aus fehlen die Liste im Menü samt Zahl, alle Knöpfe „Auf die Einkaufsliste“ und das Feld „Mindestbestand“; Bring! bekommt nichts. Die Einträge bleiben.",
  stats: "Aus fehlen Symbol und Menüeintrag. Verloren geht nichts: Wieder an, zählt sie auch die Zeit dazwischen.",
} as const;

/** Der Hinweis, wenn ein Server die Schalter abgelehnt hat. */
export const SWITCHES_REFUSED =
  "Die Schalter braucht Stowly 0.8.0 am Server. Dieser Server ist älter und hat die Änderung abgelehnt; es gilt wieder, was vorher galt.";

/** Ob ein Befehl Schalter der Funktionen ändert. */
function changesSwitches(command: Command): boolean {
  if (command.type !== "settings.update") {
    return false;
  }
  const changes = command.changes;
  return FEATURE_SWITCHES.some((key) => changes[key] !== undefined);
}

/**
 * Abgelehnte Änderungen an den Schaltern. Ein Server vor 0.8.0 kennt sie nicht und lehnt den ganzen
 * Befehl als ungültig ab (`extra_forbidden`); auf diesem Gerät springt der Schalter dann zurück.
 */
export function refusedSwitches(problems: readonly SyncProblem[]): SyncProblem[] {
  return problems.filter((problem) => problem.status === "rejected" && problem.code === "invalid" && changesSwitches(problem.command));
}

export interface FeaturesSectionProps {
  settings: HouseholdSettings;
  /** Ändert die Einstellungen des Haushalts (`settings.update`), mit der Meldung der Seite. */
  onChange: (changes: SettingsChanges) => void;
}

/**
 * „Funktionen“ (seit 0.8.0; docs/plan-0.8.md, Teil 5): vier Schalter für den ganzen Haushalt. Sie
 * gehen über `settings.update` wie die übrigen Einstellungen: auf diesem Gerät sofort, auch ohne
 * Verbindung, auf den anderen mit dem nächsten Abgleich. Lehnt ein älterer Server sie ab, sagt ein
 * Hinweis hier, warum der Schalter zurückgesprungen ist.
 */
export function FeaturesSection({ settings, onChange }: FeaturesSectionProps) {
  const core = useCore();
  const problems = useLive(core.sync.problems);
  const { hash } = useLocation();
  const [dismissing, setDismissing] = useState(false);
  const features = featuresOf(settings);
  const refused = refusedSwitches(problems ?? []);

  // Die Hinweise der ausgeschalteten Seiten führen hierher; die Einstellungen zeichnen erst, wenn sie geladen sind.
  useEffect(() => {
    const element = hash === `#${FEATURES_ANCHOR}` ? document.getElementById(FEATURES_ANCHOR) : null;
    if (element && typeof element.scrollIntoView === "function") {
      element.scrollIntoView({ block: "start" });
    }
  }, [hash]);

  async function dismiss() {
    setDismissing(true);
    try {
      for (const problem of refused) {
        await core.sync.dismissProblem(problem.id);
      }
    } finally {
      setDismissing(false);
    }
  }

  return (
    <Section
      title="Funktionen"
      id={FEATURES_ANCHOR}
      description="Gilt für alle Geräte des Haushalts: auf diesem sofort, auf den anderen beim nächsten Abgleich. Gelöscht wird dabei nichts."
    >
      {refused.length > 0 ? (
        <Notice
          tone="warn"
          icon={<WarningIcon />}
          title="Nicht übernommen"
          role="status"
          action={
            <Button size="sm" busy={dismissing} onClick={() => void dismiss()}>
              Ausblenden
            </Button>
          }
        >
          {SWITCHES_REFUSED}
        </Notice>
      ) : null}
      <List>
        <div className={styles.switchRow}>
          <Switch label="Was koche ich?" hint={FEATURE_HINTS.cook} checked={features.cook} onChange={(on) => onChange({ cook_enabled: on })} />
        </div>
        <div className={styles.switchRow}>
          <Switch
            label="Vorschläge von Claude"
            hint={features.cook ? FEATURE_HINTS.ai : FEATURE_HINTS.aiNeedsCook}
            checked={features.ai}
            disabled={!features.cook}
            onChange={(on) => onChange({ ai_enabled: on })}
          />
        </div>
        <div className={styles.switchRow}>
          <Switch label="Einkaufsliste" hint={FEATURE_HINTS.shopping} checked={features.shopping} onChange={(on) => onChange({ shopping_enabled: on })} />
        </div>
        <div className={styles.switchRow}>
          <Switch label="Statistik" hint={FEATURE_HINTS.stats} checked={features.stats} onChange={(on) => onChange({ stats_enabled: on })} />
        </div>
      </List>
    </Section>
  );
}
