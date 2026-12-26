import { useState } from "react";

import { FEATURE_SWITCHES, useCore, useLive, type Command, type HouseholdSettings, type SettingsChanges, type SyncProblem } from "@/contract";
import { featuresOf } from "@/app/features";
import { List, Notice, Section } from "@/ui";
import { Button, Switch } from "@/ui/base";
import { WarningIcon } from "@/ui/icons";

import styles from "./SettingsPage.module.css";

/** Was jeder Schalter sagt: was verschwindet, wenn er aus ist. */
export const FEATURE_HINTS = {
  cook: "Aus fehlen der Menüpunkt, der Knopf bei den Warnungen und der Abschnitt „KI-Vorschläge“; die Seite zeigt nur noch den Weg hierher.",
  ai: "Aus bleiben auf „Was koche ich?“ Zutaten und Such-Links, und nichts geht an Anthropic. Ein gespeicherter API-Schlüssel bleibt.",
  aiNeedsCook: "Geht nur zusammen mit „Was koche ich?“.",
  shopping: "Aus fehlen die Liste im Menü samt Zahl, alle Knöpfe „Auf die Einkaufsliste“ und das Feld „Mindestbestand“; Bring! bekommt nichts. Die Einträge bleiben.",
  recalls:
    "Einmal am Tag lädt Stowly die öffentliche Liste von lebensmittelwarnung.de und vergleicht sie auf dem eigenen Server mit Name, Marke, Barcode und MHD im Bestand. Vom Bestand geht dabei nichts nach außen. Aus fehlen die Hinweise.",
  stats: "Aus fehlen Symbol und Menüeintrag. Verloren geht nichts: Wieder an, zählt sie auch die Zeit dazwischen.",
} as const;

/** Der Hinweis, wenn ein Server einen Schalter abgelehnt hat; der Sync-Status nennt denselben Grund (features/sync/problems.ts). */
export const SWITCHES_REFUSED =
  "Der Server ist älter als die App und kennt den Schalter noch nicht; es gilt wieder, was vorher galt. Erst den Server aktualisieren, dann noch einmal versuchen.";

/** Ob ein Befehl Schalter der Funktionen ändert. */
function changesSwitches(command: Command): boolean {
  if (command.type !== "settings.update") {
    return false;
  }
  const changes = command.changes;
  return FEATURE_SWITCHES.some((key) => changes[key] !== undefined);
}

/**
 * Abgelehnte Änderungen an den Schaltern. Einen Schalter, den er nicht kennt, lehnt ein älterer Server samt
 * dem ganzen Befehl als ungültig ab (`extra_forbidden`); auf diesem Gerät springt der Schalter dann zurück.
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
 * „Funktionen“ (seit 0.8.0; docs/plan-0.8.md, Teil 5): die Schalter für den ganzen Haushalt. Sie
 * gehen über `settings.update` wie die übrigen Einstellungen: auf diesem Gerät sofort, auch ohne
 * Verbindung, auf den anderen mit dem nächsten Abgleich. Lehnt ein älterer Server einen ab, sagt ein
 * Hinweis hier, warum er zurückgesprungen ist. „Rückrufe prüfen“ (seit 0.9.0) steht nur da, wenn der
 * Server das kann (`data.recalls`).
 */
export function FeaturesSection({ settings, onChange }: FeaturesSectionProps) {
  const core = useCore();
  const problems = useLive(core.sync.problems);
  const recalls = useLive(core.data.recalls);
  const [dismissing, setDismissing] = useState(false);
  const features = featuresOf(settings);
  const refused = refusedSwitches(problems ?? []);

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
      id="funktionen"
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
        {recalls ? (
          <div className={styles.switchRow}>
            <Switch label="Rückrufe prüfen" hint={FEATURE_HINTS.recalls} checked={features.recalls} onChange={(on) => onChange({ recalls_enabled: on })} />
          </div>
        ) : null}
        <div className={styles.switchRow}>
          <Switch label="Statistik" hint={FEATURE_HINTS.stats} checked={features.stats} onChange={(on) => onChange({ stats_enabled: on })} />
        </div>
      </List>
    </Section>
  );
}
