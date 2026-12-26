import { useId, useMemo, useState, type FormEvent } from "react";

import { formatDate, productSubtitle, productTitle, useCore, type RemovalReason } from "@/contract";
import { useFeatures } from "@/app/features";
import { Checkbox, errorText, FieldGroup, Notice, PackageId, REMOVAL_REASON_LABELS, ZoneLabel } from "@/ui";
import { Button, Dialog, useToast } from "@/ui/base";

import styles from "./dialogs.module.css";
import type { StockEntry } from "./model";
import { REMOVAL_WORDS, removePackages, type RemovalVerb } from "./removal";
import type { StockData } from "./useStock";

export interface RemoveDialogProps {
  stock: StockData;
  /** Die Packungen, die zur Wahl stehen. */
  packageIds: readonly string[];
  /** Vorauswahl. Vorgabe: alle. */
  initialSelection?: "all" | "none";
  /** Der gedrückte Knopf: Nach ihm heißen Titel, Schaltfläche und Meldung. */
  verb: RemovalVerb;
  /** Dieser Grund gilt für alle; ohne Angabe setzt ihn die App je Packung (`removalReason`). */
  reason?: RemovalReason;
  onClose: () => void;
  /** Statt `onClose`, sobald Packungen entnommen sind. */
  onRemoved: () => void;
}

/** MHD aufsteigend, ohne MHD zuletzt: Was zuerst weg sollte, steht oben. */
function byExpiry(a: StockEntry, b: StockEntry): number {
  const left = a.pkg.best_before ?? "9999";
  const right = b.pkg.best_before ?? "9999";
  return left < right ? -1 : left > right ? 1 : a.pkg.id < b.pkg.id ? -1 : 1;
}

/**
 * Das Blatt „Welche?“ (seit 0.8.0, vorher „Packungen entnehmen“ mit der Frage nach dem Grund):
 * Stehen mehrere Packungen zur Wahl, fragt es nur noch, welche gehen; welche es ist, steht auf
 * ihrem Etikett. Den Grund setzt die App selbst (`removePackages`), geändert wird er in der
 * Lösch-Historie. Titel und Schaltfläche nehmen das Wort des gedrückten Knopfs. Eine einzelne
 * Packung entnimmt schon der Knopf, ohne dieses Blatt (`useStockDialogs`), außer gleich nach einem
 * Tipp, einem Blatt oder einer Meldung (`SETTLE_MS`): Dann fragt es auch bei einer.
 */
export function RemoveDialog({ stock, packageIds, initialSelection = "all", verb, reason, onClose, onRemoved }: RemoveDialogProps) {
  const core = useCore();
  const toast = useToast();
  const { shopping } = useFeatures();
  const formId = useId();
  const words = REMOVAL_WORDS[verb];

  // Der Bestand kann sich ändern, während das Blatt offen ist: nur zeigen, was noch da ist.
  const entries = useMemo(() => stock.entries.filter((entry) => packageIds.includes(entry.pkg.id)).sort(byExpiry), [stock.entries, packageIds]);
  const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set(initialSelection === "all" ? packageIds : []));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const single = entries.length === 1 ? entries[0] : undefined;
  // Ist nur noch eine Packung übrig, steht sie ohne Kästchen da: Dann ist sie gemeint.
  const chosen = single ? [single.pkg.id] : entries.filter((entry) => selected.has(entry.pkg.id)).map((entry) => entry.pkg.id);
  const titles = [...new Set(entries.map((entry) => entry.product?.id ?? entry.pkg.product_id))];
  const sameProduct = titles.length === 1;
  const first = entries[0];
  const retention = stock.settings?.trash_retention_days;

  function toggle(id: string, checked: boolean) {
    setSelected((current) => {
      const next = new Set(current);
      if (checked) {
        next.add(id);
      } else {
        next.delete(id);
      }
      return next;
    });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (chosen.length === 0) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await removePackages({ core, toast, entries: stock.entries, shopping }, chosen, verb, reason);
      onRemoved();
    } catch (caught) {
      setError(errorText(caught, { not_found: "Mindestens eine der Packungen gibt es nicht mehr." }));
      setBusy(false);
    }
  }

  const confirmLabel = chosen.length === 0 ? "Auswahl fehlt" : chosen.length === 1 ? words.label : `${String(chosen.length)} ${words.verb}`;
  // Den Grund fragt das Blatt nicht mehr: Es sagt, welcher gilt und wo er sich ändern lässt.
  const counted = reason
    ? `${single ? "Die Packung zählt" : "Die Packungen zählen"} als ${REMOVAL_REASON_LABELS[reason]}`
    : "Abgelaufene Packungen zählen als entsorgt, alle anderen als verbraucht";
  const reasonHint =
    `${counted}; ändern lässt sich das in der Lösch-Historie, auch auf „falsch erfasst“.` +
    (retention ? ` Dort lassen sich die Packungen ${String(retention)} Tage lang wiederherstellen.` : "");

  return (
    <Dialog
      open
      onClose={onClose}
      busy={busy}
      title={`Packungen ${words.verb}`}
      variant="sheet"
      footer={
        entries.length === 0 ? (
          <Button onClick={onClose}>Schließen</Button>
        ) : (
          <>
            <Button onClick={onClose} disabled={busy}>
              Abbrechen
            </Button>
            <Button type="submit" form={formId} variant="danger" busy={busy} disabled={chosen.length === 0}>
              {confirmLabel}
            </Button>
          </>
        )
      }
    >
      {entries.length === 0 || !first ? (
        <p className={styles.muted}>Diese Packungen sind nicht mehr im Bestand.</p>
      ) : (
        <form id={formId} className={styles.form} onSubmit={(event) => void submit(event)}>
          <div className={styles.subject}>
            <div className={styles.subjectTitle}>{sameProduct ? productTitle(first.product) : `${String(titles.length)} Produkte`}</div>
            {sameProduct && productSubtitle(first.product) !== "" ? <div className={styles.muted}>{productSubtitle(first.product)}</div> : null}
          </div>

          {single ? (
            <>
              <div className={styles.single}>
                <PackageId id={single.pkg.id} />
                <span>{single.pkg.best_before ? `MHD ${formatDate(single.pkg.best_before)}` : "ohne MHD"}</span>
                {stock.multiZone ? <ZoneLabel zone={single.zone} /> : null}
              </div>
              <p className={styles.muted}>{reasonHint}</p>
            </>
          ) : (
            <FieldGroup label="Welche Packungen?" hint={reasonHint}>
              <div className={styles.pick}>
                <Checkbox
                  className={styles.pickAll}
                  checked={chosen.length === entries.length}
                  indeterminate={chosen.length > 0 && chosen.length < entries.length}
                  onChange={(checked) => setSelected(new Set(checked ? entries.map((entry) => entry.pkg.id) : []))}
                >
                  Alle {entries.length} Packungen
                </Checkbox>
                <ul className={styles.pickList}>
                  {entries.map((entry) => (
                    <li key={entry.pkg.id}>
                      <Checkbox checked={selected.has(entry.pkg.id)} onChange={(checked) => toggle(entry.pkg.id, checked)}>
                        <span className={styles.pickRow}>
                          <PackageId id={entry.pkg.id} />
                          {sameProduct ? null : <span className={styles.pickProduct}>{productTitle(entry.product)}</span>}
                          <span className={entry.state === "expired" ? styles.expired : entry.state === "soon" ? styles.soon : undefined}>
                            {entry.pkg.best_before ? `MHD ${formatDate(entry.pkg.best_before)}` : "ohne MHD"}
                          </span>
                          {stock.multiZone ? <ZoneLabel zone={entry.zone} className={styles.muted} /> : null}
                        </span>
                      </Checkbox>
                    </li>
                  ))}
                </ul>
              </div>
            </FieldGroup>
          )}

          {error ? (
            <Notice tone="danger" role="alert">
              {error}
            </Notice>
          ) : null}
        </form>
      )}
    </Dialog>
  );
}
