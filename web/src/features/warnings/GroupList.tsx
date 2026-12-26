import type { StockDialogs } from "@/features/stock/dialogs";
import type { PackageGroup } from "@/features/stock/model";
import { ExpiryLabel, PackageIds, ZoneLabel } from "@/ui";
import { Button, cx } from "@/ui/base";

import styles from "./GroupList.module.css";

export interface GroupListProps {
  groups: readonly PackageGroup[];
  multiZone: boolean;
  /** Ohne Dialoge nur die Packungen, ohne Rahmen und Schaltflächen: in der Karte eines Rückrufs. */
  dialogs?: StockDialogs;
}

/** Packungen je Produkt und MHD: Produkt, MHD, Zone und IDs. */
export function GroupList({ groups, multiZone, dialogs }: GroupListProps) {
  // In der Karte steht der Name unter dem Titel der Meldung.
  const Title = dialogs ? "h3" : "h4";
  return (
    <ul className={cx(styles.list, dialogs === undefined && styles.plain)}>
      {groups.map((group) => (
        <li key={group.key} className={styles.item}>
          <div className={styles.product}>
            <Title className={styles.title}>{group.title}</Title>
            {group.subtitle !== "" ? <div className={styles.sub}>{group.subtitle}</div> : null}
          </div>
          <div className={styles.when}>
            <ExpiryLabel date={group.best_before} state={group.state} days={group.days} detail emptyText="ohne MHD" />
          </div>
          <div className={styles.where}>
            {group.zones.map((place) => (
              <div key={place.zone_id} className={styles.place}>
                {multiZone ? <ZoneLabel zone={place.zone} className={styles.zone} /> : null}
                <PackageIds ids={place.ids} />
              </div>
            ))}
          </div>
          <div className={styles.count}>
            <span className="tabular">{group.count}</span> ×
          </div>
          {dialogs ? (
            <div className={styles.actions}>
              <Button size="sm" aria-label={`MHD korrigieren: ${group.title}`} onClick={() => dialogs.open({ kind: "packages", package_ids: group.ids })}>
                MHD korrigieren
              </Button>
              <Button
                size="sm"
                aria-label={`Entnehmen: ${group.title}`}
                onClick={() =>
                  dialogs.open({
                    kind: "remove",
                    verb: "take",
                    package_ids: group.ids,
                    // Ein Eintrag ist ein Produkt mit einem MHD: Meist gehen alle seine Packungen.
                    selection: "all",
                  })
                }
              >
                Entnehmen
              </Button>
            </div>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
