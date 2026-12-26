import { memo, useEffect, useId, useRef, useState, type MouseEvent, type ReactNode } from "react";

import { isPlaceholder, type Product } from "@/contract";
import { ExpiryLabel, ZoneLabel } from "@/ui";
import { Badge, Button, cx, IconButton, Spinner, Switch } from "@/ui/base";
import { ArrowDownIcon, ArrowUpIcon, ChevronDownIcon, ChevronUpIcon, MoreIcon, PackageIcon } from "@/ui/icons";
import table from "@/ui/Table.module.css";

import { BatchPanel } from "./BatchPanel";
import type { StockDialogs } from "./dialogs";
import type { ProductGroup, SortKey, SortOrder } from "./model";
import { RecallBadge } from "./recalls";
import styles from "./StockList.module.css";

/** Was die Liste von den Dialogen braucht: nur das Öffnen. So bleibt die Eigenschaft über das Zeichnen hinweg dieselbe. */
export type DialogOpener = Pick<StockDialogs, "open">;

export interface StockListProps {
  /** Die Zeilen, schon gefiltert und sortiert. */
  groups: readonly ProductGroup[];
  /** Zonen zeigen (mehr als eine Zone). */
  multiZone: boolean;
  /** Ist die Chargen-Ansicht dieses Produkts aufgeklappt? */
  isOpen: (productId: string) => boolean;
  onToggle: (productId: string) => void;
  /**
   * Aufgeklappte Zeilen als ausgewählt markieren (Akzent-Kontur). Aus, wenn ohnehin alle
   * Chargen-Ansichten offen stehen: Dann wäre jede Zeile markiert und keine mehr hervorgehoben.
   */
  markOpen: boolean;
  dialogs: DialogOpener;
  /** Adresse eines Produktbilds oder null. Nur gesetzt, wenn überhaupt ein Produkt ein Bild hat. */
  imageUrl: ((product: Product | undefined) => string | null) | null;
}

export interface StockTableProps extends StockListProps {
  sort: SortOrder;
  onSort: (key: SortKey) => void;
  /** Umschalter „Details" im Tabellenkopf: alle Chargen-Ansichten zeigen. */
  detailsAll: boolean;
  onDetailsAll: (value: boolean) => void;
  /** Wenig Platz (schmales Fenster, Tablet): engere Zellen, „Details" nur als Pfeil. */
  compact: boolean;
}

/**
 * „fehlt 2": Das Produkt liegt unter seinem Mindestbestand. Die App rechnet das selbst, sofort
 * und auch offline; den Eintrag der Einkaufsliste legt der Server an.
 */
export function MissingBadge({ missing }: { missing: number }) {
  if (missing <= 0) {
    return null;
  }
  return (
    <Badge tone="info" title="Unter dem Mindestbestand">
      <span className="sr-only">Unter dem Mindestbestand, </span>fehlt {missing}
    </Badge>
  );
}

/** Kleines Kennzeichen an Produkten, die noch keinen Namen haben. */
function PlaceholderBadge({ product }: { product: Product | undefined }) {
  if (!product) {
    return <Badge>wird geladen</Badge>;
  }
  if (!isPlaceholder(product)) {
    return null;
  }
  if (product.lookup === "pending") {
    return (
      <Badge tone="info">
        <Spinner size={10} /> wird nachgeschlagen
      </Badge>
    );
  }
  return <Badge tone="warn">ohne Namen</Badge>;
}

/** Produktbild; ohne Bild oder wenn es sich (offline) nicht laden lässt, ein neutrales Symbol. */
function Thumb({ url }: { url: string | null }) {
  const [failed, setFailed] = useState<string | null>(null);
  return (
    <span className={styles.thumb} aria-hidden="true">
      {url && failed !== url ? <img src={url} alt="" loading="lazy" decoding="async" onError={() => setFailed(url)} /> : <PackageIcon size={18} />}
    </span>
  );
}

function Zones({ group, max, iconOnly = false }: { group: ProductGroup; max: number; iconOnly?: boolean }) {
  if (group.zone_ids.length === 0) {
    // Nichts im Bestand (Produkt unter dem Mindestbestand): Es liegt nirgends.
    return (
      <span className={styles.none}>
        –<span className="sr-only">nirgends</span>
      </span>
    );
  }
  // Jede Charge kennt ihre Zone; je Zone genügt die erste.
  const zones = group.zone_ids.map((zoneId) => group.batches.find((batch) => batch.zone_id === zoneId)?.zone);
  const shown = zones.slice(0, max);
  const rest = zones.length - shown.length;
  return (
    <span className={cx(styles.zones, iconOnly && styles.zoneIcons)}>
      {shown.map((zone, index) => (
        <ZoneLabel key={group.zone_ids[index]} zone={zone} iconOnly={iconOnly} />
      ))}
      {rest > 0 ? (
        <span
          className={styles.more}
          title={zones
            .slice(max)
            .map((zone) => zone?.name ?? "Unbekannte Zone")
            .join(", ")}
        >
          +{rest}
        </span>
      ) : null}
    </span>
  );
}

function rowActions(group: ProductGroup, open: boolean, panelId: string, onToggle: () => void, dialogs: DialogOpener, compact: boolean): ReactNode {
  return (
    <>
      {compact ? (
        <IconButton size="sm" label={`Details: ${group.title}`} aria-expanded={open} aria-controls={open ? panelId : undefined} onClick={onToggle}>
          {open ? <ChevronUpIcon /> : <ChevronDownIcon />}
        </IconButton>
      ) : (
        <Button
          size="sm"
          variant="ghost"
          aria-label={`Details: ${group.title}`}
          aria-expanded={open}
          aria-controls={open ? panelId : undefined}
          iconRight={open ? <ChevronUpIcon /> : <ChevronDownIcon />}
          onClick={onToggle}
        >
          Details
        </Button>
      )}
      <Button
        size="sm"
        aria-label={`Bearbeiten: ${group.title}`}
        disabled={!group.product}
        onClick={() => dialogs.open({ kind: "product", product_id: group.product_id })}
      >
        Bearbeiten
      </Button>
      <Button
        size="sm"
        variant="danger"
        aria-label={`Löschen: ${group.title}`}
        // Ohne Packung im Bestand (Zeile wegen des Mindestbestands) gibt es nichts zu entnehmen.
        disabled={group.count === 0}
        onClick={() =>
          dialogs.open({
            kind: "remove",
            verb: "delete",
            package_ids: group.entries.map((entry) => entry.pkg.id),
            // Eine einzelne Packung geht mit dem Tipp; bei mehreren wählt man lieber bewusst aus.
            selection: "none",
          })
        }
      >
        Löschen
      </Button>
    </>
  );
}

/** Was eine Zeile der Liste braucht. Alles davon bleibt gleich, solange sich an diesem Produkt nichts ändert. */
interface GroupProps {
  group: ProductGroup;
  open: boolean;
  /** Offene Zeile mit der Akzent-Kontur markieren. */
  marked: boolean;
  panelId: string;
  multiZone: boolean;
  onToggle: (productId: string) => void;
  dialogs: DialogOpener;
  imageUrl: ((product: Product | undefined) => string | null) | null;
}

/**
 * Eine Produktgruppe der Tabelle: die Zeile und, wenn aufgeklappt, ihre Chargen-Ansicht.
 * Wird nur neu gezeichnet, wenn sich an ihr etwas ändert: Bei einem großen Bestand hinge
 * sonst jeder Tastendruck im Suchfeld an allen Zeilen.
 */
const TableGroup = memo(function TableGroup({ group, open, marked, panelId, multiZone, onToggle, dialogs, imageUrl, compact }: GroupProps & { compact: boolean }) {
  const toggle = () => onToggle(group.product_id);

  /** Ein Klick irgendwo in die Zeile klappt die Details auf; Schaltflächen behalten ihre eigene Wirkung. */
  function rowClick(event: MouseEvent<HTMLDivElement>) {
    if (event.target instanceof Element && event.target.closest("button, a, input, label")) {
      return;
    }
    toggle();
  }

  return (
    <div role="rowgroup" className={cx(styles.group, marked && styles.selected)}>
      <div role="row" className={styles.row} onClick={rowClick}>
        <div role="cell" className={styles.td}>
          <div className={styles.product}>
            {imageUrl ? <Thumb url={imageUrl(group.product)} /> : null}
            <div className={styles.productText}>
              <div className={styles.productTitle}>
                <span className={table.primary}>{group.title}</span>
                <RecallBadge level={group.recall} />
                <PlaceholderBadge product={group.product} />
                <MissingBadge missing={group.missing} />
              </div>
              {group.subtitle !== "" ? <div className={table.secondary}>{group.subtitle}</div> : null}
            </div>
          </div>
        </div>
        {multiZone ? (
          <div role="cell" className={styles.td}>
            <Zones group={group} max={2} />
          </div>
        ) : null}
        <div role="cell" className={styles.td}>
          <ExpiryLabel date={group.critical} state={group.state} days={group.days} />
        </div>
        <div role="cell" className={cx(styles.td, styles.num, group.count === 0 && styles.none)}>
          {group.count}
        </div>
        <div role="cell" className={cx(styles.td, styles.actions)}>
          {rowActions(group, open, panelId, toggle, dialogs, compact)}
        </div>
      </div>
      {open ? (
        <div role="row" className={styles.panelRow}>
          <div role="cell" className={styles.panelCell}>
            <BatchPanel id={panelId} group={group} multiZone={multiZone} wide dialogs={dialogs} onCollapse={toggle} />
          </div>
        </div>
      ) : null}
    </div>
  );
});

/**
 * Die gruppierte Bestandsliste als Tabelle (Desktop): eine Zeile je Produkt.
 *
 * Für Screenreader eine Tabelle (ARIA-Rollen), gezeichnet als Raster: So ist jede
 * Produktgruppe ein eigenes Element und kann als Ganzes die Akzent-Kontur tragen, wenn
 * ihre Chargen-Ansicht offen ist. Die Spalten richten sich wie in einer Tabelle nach
 * ihrem breitesten Inhalt (Unterraster).
 */
export const StockTable = memo(function StockTable({
  groups,
  multiZone,
  isOpen,
  onToggle,
  markOpen,
  dialogs,
  imageUrl,
  sort,
  onSort,
  detailsAll,
  onDetailsAll,
  compact,
}: StockTableProps) {
  const baseId = useId();

  function sortHead(key: SortKey, label: string, numeric = false) {
    const active = sort.key === key;
    return (
      <div role="columnheader" className={cx(styles.th, numeric && styles.num)} aria-sort={active ? (sort.descending ? "descending" : "ascending") : undefined}>
        <button type="button" className={cx(styles.sort, active && styles.sortActive)} onClick={() => onSort(key)}>
          {label}
          {active ? sort.descending ? <ArrowDownIcon size={14} aria-hidden="true" /> : <ArrowUpIcon size={14} aria-hidden="true" /> : null}
        </button>
      </div>
    );
  }

  return (
    <div className={table.wrap}>
      <div role="table" aria-label="Bestand" className={cx(styles.list, !multiZone && styles.noZone, compact && styles.compact, imageUrl !== null && styles.withThumbs)}>
        <div role="rowgroup" className={styles.head}>
          <div role="row" className={styles.headRow}>
            {sortHead("title", "Produkt")}
            {multiZone ? (
              <div role="columnheader" className={styles.th}>
                Zone
              </div>
            ) : null}
            {sortHead("critical", "Kritischstes MHD")}
            {sortHead("count", compact ? "Menge" : "Gesamtmenge", true)}
            <div role="columnheader" className={cx(styles.th, styles.actionsHead)}>
              <span>Aktionen</span>
              <Switch label="Details" checked={detailsAll} onChange={onDetailsAll} className={styles.detailsSwitch} />
            </div>
          </div>
        </div>
        {groups.map((group) => {
          const open = isOpen(group.product_id);
          return (
            <TableGroup
              key={group.product_id}
              group={group}
              open={open}
              marked={open && markOpen}
              // Die Kennung hängt am Produkt, nicht am Platz in der Liste: Sie bleibt beim Sortieren und Filtern dieselbe.
              panelId={`${baseId}-${group.product_id}`}
              multiZone={multiZone}
              onToggle={onToggle}
              dialogs={dialogs}
              imageUrl={imageUrl}
              compact={compact}
            />
          );
        })}
      </div>
    </div>
  );
});

/**
 * Eine Produktgruppe am Handy: eine Zeile mit Menge, Name und MHD. Antippen klappt die Details auf, „⋯“
 * öffnet das Menü mit allem anderen. Marken („Rückruf“, „fehlt 2“, „ohne Namen“) stehen klein unter dem
 * Namen: Daneben bliebe ihm auf einem schmalen Handy kein Platz. Das Produktbild steht in den Details.
 * Wie die Zeile der Tabelle nur neu gezeichnet, wenn sich an ihr etwas ändert.
 */
const LineGroup = memo(function LineGroup({ group, open, marked, panelId, multiZone, onToggle, dialogs, imageUrl }: GroupProps) {
  const toggle = () => onToggle(group.product_id);
  // Kommt bei offenem Menü eine Packung dazu, soll „Löschen“ sie kennen und fragen, welche geht.
  const latest = useRef(group);
  useEffect(() => {
    latest.current = group;
  });
  const image = imageUrl?.(group.product) ?? null;
  return (
    <li className={cx(styles.item, open && styles.itemOpen, marked && styles.selected)}>
      <div className={styles.line}>
        <button type="button" className={styles.lineButton} aria-label={`Details: ${group.title}`} aria-expanded={open} aria-controls={open ? panelId : undefined} onClick={toggle} />
        <span className={cx(styles.amount, group.count === 0 && styles.none)}>
          <span className="tabular">{group.count}</span> <span aria-hidden="true">×</span>
          <span className="sr-only"> {group.count === 1 ? "Packung" : "Packungen"}</span>
        </span>
        <div className={styles.what}>
          <h3 className={styles.lineTitle}>{group.title}</h3>
          <div className={cx(styles.marks, group.recall !== null && styles.recalled)}>
            <RecallBadge level={group.recall} />
            <PlaceholderBadge product={group.product} />
            <MissingBadge missing={group.missing} />
          </div>
        </div>
        {multiZone && group.zone_ids.length > 0 ? <Zones group={group} max={2} iconOnly /> : null}
        <span className={styles.when}>
          <span className="sr-only">Kritischstes MHD: </span>
          <ExpiryLabel date={group.critical} state={group.state} days={group.days} short />
        </span>
        <IconButton
          label={`Menü: ${group.title}`}
          aria-haspopup="dialog"
          className={styles.lineMenu}
          onClick={() => dialogs.open({ kind: "menu", group, current: () => latest.current, detailsOpen: open, onDetails: toggle })}
        >
          <MoreIcon />
        </IconButton>
      </div>
      {open ? (
        <BatchPanel id={panelId} group={group} multiZone={multiZone} wide={false} image={image ? <Thumb url={image} /> : null} dialogs={dialogs} />
      ) : null}
    </li>
  );
});

/** Die gruppierte Bestandsliste am Handy: eine Karte, darin eine Zeile je Produkt. */
export const StockLines = memo(function StockLines({ groups, multiZone, isOpen, onToggle, markOpen, dialogs, imageUrl }: StockListProps) {
  const baseId = useId();
  return (
    <ul className={styles.lines} aria-label="Bestand">
      {groups.map((group) => {
        const open = isOpen(group.product_id);
        return (
          <LineGroup
            key={group.product_id}
            group={group}
            open={open}
            marked={open && markOpen}
            panelId={`${baseId}-${group.product_id}`}
            multiZone={multiZone}
            onToggle={onToggle}
            dialogs={dialogs}
            imageUrl={imageUrl}
          />
        );
      })}
    </ul>
  );
});
