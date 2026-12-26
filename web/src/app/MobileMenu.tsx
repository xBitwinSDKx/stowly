import { PUSH_PATHS, ROUTES } from "@/contract";
import type { PrinterReach } from "@/features/printers/reach";
import type { OpenLabels } from "@/features/printers/usePrinting";
import type { AttentionCount } from "@/features/stock/model";
import { attentionText, attentionTone } from "@/features/stock/recalls";
import type { SyncSummary } from "@/features/sync/status";
import { List, ListLink } from "@/ui";
import { Badge, Button, Dialog } from "@/ui/base";
import { DownloadIcon, LogOutIcon, SmartphoneIcon } from "@/ui/icons";

import type { Destination } from "./destinations";
import styles from "./MobileMenu.module.css";

export interface MobileMenuProps {
  open: boolean;
  onClose: () => void;
  /** Die Navigation des Entwurfs (Bestand, Einkaufsliste, Zonen, Einstellungen). */
  primary: readonly Destination[];
  /** Die weiteren Bereiche; seit 0.8.0 ohne das, was unter „Funktionen“ aus ist (`secondaryDestinations`). */
  secondary: readonly Destination[];
  deviceName: string;
  /** Packungen mit MHD-Warnung, seit 0.9.0 auch mit offenem Hinweis auf einen Rückruf. */
  attention: AttentionCount;
  /** Offene Einträge der Einkaufsliste. */
  shopping: number;
  /** Offene Etiketten. */
  labels: OpenLabels;
  /** Seit 0.9.0: ob dieses Gerät den Drucker erreicht; null ohne Drucker. */
  reach: PrinterReach | null;
  sync: SyncSummary;
  /** Seit 0.9.0: „Version 0.9.0 verfügbar“, solange der Server eine neuere kennt; sonst null. */
  update: string | null;
  onLogout: () => void;
}

/**
 * Das Menü am Handy: schiebt sich von unten ein, damit jeder Eintrag mit dem Daumen
 * erreichbar ist. Enthält alles, was am Desktop Seitenleiste und Geräte-Menü zeigen.
 */
export function MobileMenu({ open, onClose, primary, secondary, deviceName, attention, shopping, labels, reach, sync, update, onLogout }: MobileMenuProps) {
  function value(item: Destination) {
    if (item.to === ROUTES.shopping) {
      return shopping > 0 ? <Badge tone="accent">{shopping} offen</Badge> : undefined;
    }
    if (item.to === ROUTES.warnings) {
      return attention.total > 0 ? (
        <>
          <Badge tone={attentionTone(attention)} solid aria-hidden={attention.recall !== null || undefined}>
            {attention.total}
          </Badge>
          {attention.recall !== null ? <span className="sr-only">{attentionText(attention)}</span> : null}
        </>
      ) : undefined;
    }
    if (item.to === ROUTES.printers) {
      if (labels.open === 0) {
        return reach === null || reach.tone === "unknown" ? undefined : reach.label;
      }
      return (
        <Badge tone={labels.asking > 0 ? "warn" : "accent"} solid={labels.asking > 0}>
          {labels.open} offen
        </Badge>
      );
    }
    if (item.to === ROUTES.sync) {
      return sync.pending > 0 && sync.tone !== "pending" ? `${sync.label} · ${String(sync.pending)} ungesendet` : sync.label;
    }
    return undefined;
  }

  return (
    <Dialog open={open} onClose={onClose} title="Menü" variant="sheet">
      <nav aria-label="Hauptnavigation" className={styles.menu}>
        {update !== null ? (
          <List>
            <ListLink to={PUSH_PATHS.update} label={<span className={styles.update}>{update}</span>} icon={<DownloadIcon size={20} />} onClick={onClose} />
          </List>
        ) : null}
        <List>
          {primary.map((item) => (
            <ListLink key={item.to} to={item.to} label={item.label} icon={<item.icon size={20} />} value={value(item)} onClick={onClose} />
          ))}
        </List>
        <List>
          {secondary.map((item) => (
            <ListLink key={item.to} to={item.to} label={item.label} icon={<item.icon size={20} />} value={value(item)} onClick={onClose} />
          ))}
        </List>
      </nav>
      <div className={styles.device}>
        <span className={styles.deviceName}>
          <SmartphoneIcon size={18} aria-hidden="true" />
          <span>{deviceName}</span>
        </span>
        <Button icon={<LogOutIcon />} onClick={onLogout}>
          Abmelden
        </Button>
      </div>
    </Dialog>
  );
}
