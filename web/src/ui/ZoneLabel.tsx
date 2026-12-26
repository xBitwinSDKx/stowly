import type { Zone } from "@/contract";

import { cx, zoneColor, ZoneIcon } from "./base";
import { QuestionIcon } from "./icons";
import styles from "./ZoneLabel.module.css";

export interface ZoneLabelProps {
  /** Die Zone; undefined, wenn der Verweis (noch) ins Leere zeigt. */
  zone: Pick<Zone, "name" | "icon" | "color"> | undefined;
  /** Kantenlänge des Symbols. Vorgabe 16. */
  size?: number;
  /**
   * Lange Namen mit „…" kürzen, wenn der Platz nicht reicht. Vorgabe true.
   * In Tabellen false: Dort richtet sich die Spalte nach dem Namen.
   */
  truncate?: boolean;
  /** Nur das Symbol zeigen, bei einer unbekannten Zone ein Fragezeichen; der Name bleibt für Screenreader. */
  iconOnly?: boolean;
  className?: string;
}

/** Name einer Zone mit ihrem Symbol in ihrer Farbe. Unbekannte Zonen bekommen einen Platzhalter. */
export function ZoneLabel({ zone, size = 16, truncate = true, iconOnly = false, className }: ZoneLabelProps) {
  if (!zone) {
    return (
      <span className={cx(styles.zone, styles.unknown, !truncate && styles.full, className)}>
        {iconOnly ? <QuestionIcon size={size} aria-hidden="true" /> : null}
        <span className={iconOnly ? "sr-only" : undefined}>Unbekannte Zone</span>
      </span>
    );
  }
  return (
    <span className={cx(styles.zone, !truncate && styles.full, className)}>
      <span className={styles.icon} style={{ color: zoneColor(zone.color) }}>
        <ZoneIcon icon={zone.icon} size={size} />
      </span>
      <span className={iconOnly ? "sr-only" : styles.name}>{zone.name}</span>
    </span>
  );
}
