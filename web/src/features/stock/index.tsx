import { useCallback, useDeferredValue, useMemo, useRef, useState } from "react";

import { isOpenItem, normalizePackageId, ROUTES, useCore, useLive, type Product } from "@/contract";
import { useFeatures } from "@/app/features";
import { PageBody, PageLoading, usePageTitle } from "@/app/Page";
import { useSearch } from "@/app/search";
import { EmptyState, FilterCard, Notice, packagesText, plural, ROOMY_QUERY, Select, StatCard, useMediaQuery, useProgressiveCount, useUiChoice, useUiFlag, WIDE_QUERY } from "@/ui";
import { Button, ButtonLink, cx, IconButton, zoneColor, ZoneIcon } from "@/ui/base";
import {
  CloseIcon,
  HistoryIcon,
  PackageIcon,
  PackageMinusIcon,
  PackageOpenIcon,
  PackagePlusIcon,
  ScanIcon,
  SearchIcon,
  ShoppingIcon,
  SortIcon,
  StockIcon,
  WarningIcon,
  ZonesIcon,
} from "@/ui/icons";

import { useStockDialogs } from "./dialogs";
import {
  countBelowMinStock,
  DEFAULT_SORT_CHOICE,
  indexStock,
  isFiltered,
  nextSort,
  NO_FILTER,
  reuseGroups,
  SORT_CHOICES,
  SORT_VALUES,
  sortGroups,
  sortOrderOf,
  stockGroups,
  zoneFill,
  type ProductGroup,
  type SortKey,
  type StockFilter,
} from "./model";
import { RecallNotice } from "./recalls";
import { StockLines, StockTable } from "./StockList";
import styles from "./StockPage.module.css";
import { useStock } from "./useStock";

/** Zeilen, die der Anwender selbst auf- oder zugeklappt hat: Produkt -> offen? */
const NO_ROWS: ReadonlyMap<string, boolean> = new Map();

/**
 * Übersicht und Bestand nach dem Entwurf: Kennzahl-Karten, Überschrift mit „Jetzt scannen",
 * Zonen-Karten als Filter, darunter die nach Produkt gruppierte Bestandsliste mit
 * aufklappbarer Chargen-Ansicht (am Handy eine Zeile je Produkt mit dem Menü „⋯“).
 *
 * Seit Stufe 2: Produkte unter dem Mindestbestand tragen „fehlt n", auch ohne Packung im
 * Bestand (dann mit Menge 0), und lassen sich herausfiltern. Eine Kennzahl führt zur Einkaufsliste;
 * seit 0.8.0 nur, solange sie eingeschaltet ist (`useFeatures`).
 *
 * Seit 0.9.0 steht ein offener Hinweis auf einen Rückruf über allem, auch am Handy während einer Suche.
 */
export function StockPage() {
  usePageTitle("Bestand");
  const core = useCore();
  const stock = useStock();
  const dialogs = useStockDialogs(stock);
  const features = useFeatures();
  const app = useLive(core.app.state);
  const removed = useLive(core.data.removedPackages);
  const shopping = useLive(core.data.shoppingItems);
  const wide = useMediaQuery(WIDE_QUERY);
  const roomy = useMediaQuery(ROOMY_QUERY);
  const { query, setQuery } = useSearch();
  const deferredQuery = useDeferredValue(query);

  const [zoneFilter, setZoneFilter] = useState<string | null>(null);
  const [expiring, setExpiring] = useState(false);
  const [belowMin, setBelowMin] = useState(false);
  // Dieses Gerät merkt sich die Reihenfolge, aber keinen Filter: Ein gemerkter Filter sähe aus wie fehlender Bestand.
  const [sortChoice, setSortChoice] = useUiChoice("stock.sort", SORT_VALUES, DEFAULT_SORT_CHOICE);
  const sort = sortOrderOf(sortChoice);
  // „Details" im Tabellenkopf zeigt alle Chargen-Ansichten; `chosen` hält fest, was der Anwender
  // an einzelnen Zeilen selbst auf- oder zugeklappt hat. Das geht der Vorgabe vor.
  const [detailsAll, setDetailsAll] = useUiFlag("stock.details", false);
  const [chosen, setChosen] = useState<ReadonlyMap<string, boolean>>(NO_ROWS);

  const { entries, products, zones, multiZone, warnings } = stock;
  // Bestand je Produkt und die nächste Packung, immer über den ganzen Bestand: Ein Filter zeigt nur einen Teil.
  const index = useMemo(() => indexStock(entries), [entries]);
  const minStock = useMemo(() => countBelowMinStock(products, index.counts), [products, index]);
  // Den Filter gibt es nur, solange ein Produkt überhaupt einen Mindestbestand hat.
  const belowMinShown = belowMin && minStock.tracked > 0;
  // Ein Zonen-Filter gilt nur, solange es die Zone gibt und Zonen überhaupt sichtbar sind.
  const zoneId = multiZone && zones.some((zone) => zone.id === zoneFilter) ? zoneFilter : null;
  const filter: StockFilter = useMemo(
    () => ({ query: deferredQuery, zone_id: zoneId, expiring, below_min: belowMinShown }),
    [deferredQuery, zoneId, expiring, belowMinShown],
  );

  // Der ungefilterte Bestand wird nur neu gebaut, wenn sich Daten oder Reihenfolge ändern: So
  // kostet das Leeren der Suche bei Hunderten Produkten nichts mehr, die Gruppen liegen schon da.
  const allGroups = useMemo(() => sortGroups(stockGroups(entries, products, zones, NO_FILTER, index), sort), [entries, products, zones, index, sort]);
  // Unveränderte Produkte behalten ihr Objekt: Ihre Zeilen werden dann nicht neu gezeichnet.
  const known = useRef<ReadonlyMap<string, ProductGroup>>(new Map());
  const groups = useMemo(() => {
    const fresh = isFiltered(filter) ? sortGroups(stockGroups(entries, products, zones, filter, index), sort) : allGroups;
    const next = reuseGroups(known.current, fresh);
    known.current = new Map(next.map((group) => [group.product_id, group]));
    return next;
  }, [entries, products, filter, zones, index, sort, allGroups]);
  // Lange Listen in Abschnitten: Wechselt das Aussehen aller Zeilen, die Reihenfolge oder die Auswahl
  // (Suche, Zone, „Läuft bald ab"), beginnt die Liste wieder vorn. So steht nach dem Leeren der Suche
  // gleich der Anfang da, und der Rest folgt, statt dass alle Zeilen auf einmal gezeichnet werden.
  const shownCount = useProgressiveCount(
    groups.length,
    `${String(detailsAll)}|${sortChoice}|${filter.query}|${filter.zone_id ?? ""}|${String(filter.expiring)}|${String(filter.below_min)}`,
  );
  const shownGroups = useMemo(() => (shownCount >= groups.length ? groups : groups.slice(0, shownCount)), [groups, shownCount]);
  // Die Liste braucht von den Dialogen nur das Öffnen; so bleibt die Eigenschaft über das Zeichnen hinweg dieselbe.
  const openDialog = dialogs.open;
  const dialogOpener = useMemo(() => ({ open: openDialog }), [openDialog]);
  const onDetailsAll = useCallback(
    (value: boolean) => {
      setDetailsAll(value);
      setChosen(NO_ROWS);
    },
    [setDetailsAll],
  );
  const changeSort = useCallback((key: SortKey) => setSortChoice(nextSort(sortChoice, key)), [sortChoice, setSortChoice]);
  const fill = useMemo(() => zoneFill(entries, zones), [entries, zones]);
  const productCount = useMemo(() => new Set(entries.map((entry) => entry.pkg.product_id)).size, [entries]);
  const shownPackages = useMemo(() => groups.reduce((sum, group) => sum + group.count, 0), [groups]);

  // Bilder nur zeigen, wenn es überhaupt welche gibt: Sonst stünde vor jeder Zeile dasselbe leere Feld.
  const hasImages = useMemo(() => entries.some((entry) => entry.product?.image), [entries]);
  const imageUrl = useCallback((product: Product | undefined) => (product?.image ? core.data.imageUrl(product.image) : null), [core]);

  const filtered = isFiltered(filter);
  // Führt die Suche zu genau einem Produkt, steht dessen Chargen-Ansicht gleich offen.
  const autoOpen = filter.query.trim() !== "" && groups.length === 1;
  const openByDefault = detailsAll || autoOpen;
  const isOpen = useCallback((productId: string) => chosen.get(productId) ?? openByDefault, [chosen, openByDefault]);
  const toggle = useCallback(
    (productId: string) => {
      setChosen((current) => new Map(current).set(productId, !(current.get(productId) ?? openByDefault)));
    },
    [openByDefault],
  );

  function resetFilters() {
    setQuery("");
    setZoneFilter(null);
    setExpiring(false);
    setBelowMin(false);
  }

  if (!stock.ready) {
    return (
      <PageBody>
        <h1 className={styles.title}>Bestand</h1>
        <PageLoading label="Bestand wird geladen …" />
      </PageBody>
    );
  }

  const canScan = app?.secure_context !== false;
  const activeZone = zones.find((zone) => zone.id === zoneId);
  // Am Handy stehen Kennzahlen und Zonen-Karten über der Liste. Wer sucht, will die Treffer
  // sehen und nicht erst an ihnen vorbeiwischen: Solange gesucht wird, treten sie zurück.
  const showOverview = wide || filter.query.trim() === "";
  // Sucht jemand eine Packungs-ID, die nicht mehr im Bestand ist, hilft ein Verweis auf die Lösch-Historie.
  const searchedId = normalizePackageId(filter.query);
  const removedHit = searchedId !== null && groups.length === 0 ? removed?.find((pkg) => pkg.id === searchedId) : undefined;
  const openItems = shopping?.filter(isOpenItem).length ?? 0;
  // Leer heißt: keine Packung und auch kein Produkt, das unter seinem Mindestbestand fehlt.
  const empty = entries.length === 0 && allGroups.length === 0;
  // Ruht die Einkaufsliste, fehlt ihre Kachel; den Platz nimmt die Zahl der Produkte ein.
  const shoppingCard = features.shopping ? (
    <StatCard
      label="Einkaufsliste"
      tone={openItems > 0 ? "accent" : "default"}
      value={openItems}
      note={openItems > 0 ? "offen" : undefined}
      icon={<ShoppingIcon size={22} />}
      to={ROUTES.shopping}
    />
  ) : null;
  const productsCard = <StatCard label="Produkte" value={productCount} icon={<StockIcon size={22} />} />;

  return (
    <PageBody>
      <RecallNotice stock={stock} />
      {showOverview ? (
        <div className={cx(styles.stats, wide && styles.statsWide)}>
          <StatCard label="Packungen gesamt" value={entries.length} icon={<PackageIcon size={22} />} />
          <StatCard
            label="Läuft bald ab"
            tone={warnings.total > 0 ? "warn" : "default"}
            value={warnings.total}
            note={warnings.expired > 0 ? `(${String(warnings.expired)} abgelaufen)` : undefined}
            icon={<WarningIcon size={22} />}
            to={ROUTES.warnings}
          />
          {/* Am Handy im Raster 2 × 2: Die Einkaufsliste ist von hier aus einen Tipp entfernt. Ohne sie
              und ohne Zonen bleibt es bei einer Reihe, statt dass eine Karte allein in der zweiten steht. */}
          {wide ? (
            (shoppingCard ?? productsCard)
          ) : multiZone ? (
            <>
              <StatCard label="Aktive Zonen" tone="info" value={zones.length} icon={<ZonesIcon size={22} />} to={ROUTES.zones} />
              {shoppingCard ?? productsCard}
            </>
          ) : shoppingCard ? (
            <>
              {shoppingCard}
              {productsCard}
            </>
          ) : null}
        </div>
      ) : null}

      <header className={styles.head}>
        <h1 className={styles.title}>Bestand</h1>
        <div className={styles.headActions}>
          {wide || !canScan ? (
            <Button
              variant={canScan ? "secondary" : "primary"}
              size={wide ? "lg" : "md"}
              icon={<PackagePlusIcon />}
              onClick={() => dialogs.open({ kind: "store", zone_id: zoneId })}
            >
              Von Hand einlagern
            </Button>
          ) : (
            <IconButton label="Von Hand einlagern" variant="secondary" onClick={() => dialogs.open({ kind: "store", zone_id: zoneId })}>
              <PackagePlusIcon />
            </IconButton>
          )}
          {canScan ? (
            <ButtonLink to={ROUTES.scan} variant="primary" size={wide ? "lg" : "md"} icon={<ScanIcon />}>
              Jetzt scannen
            </ButtonLink>
          ) : null}
        </div>
      </header>

      {multiZone && showOverview ? (
        <div className={styles.zones} role="group" aria-label="Nach Zone filtern">
          {fill.map(({ zone, count, share }) => (
            <FilterCard
              key={zone.id}
              label={zone.name}
              icon={<ZoneIcon icon={zone.icon} size={20} />}
              color={zoneColor(zone.color)}
              count={count}
              share={share}
              active={zoneId === zone.id}
              onClick={() => setZoneFilter(zoneId === zone.id ? null : zone.id)}
            />
          ))}
          <FilterCard
            label="Läuft bald ab"
            icon={<WarningIcon size={20} />}
            color="var(--color-warn)"
            count={warnings.total}
            share={entries.length === 0 ? 0 : warnings.total / entries.length}
            active={expiring}
            onClick={() => setExpiring(!expiring)}
          />
        </div>
      ) : null}

      {empty ? (
        <EmptyState
          icon={<PackageOpenIcon size={26} />}
          title="Noch nichts eingelagert"
          actions={
            <>
              {canScan ? (
                <ButtonLink to={ROUTES.scan} variant="primary" icon={<ScanIcon />}>
                  Jetzt scannen
                </ButtonLink>
              ) : null}
              <Button variant={canScan ? "secondary" : "primary"} icon={<PackagePlusIcon />} onClick={() => dialogs.open({ kind: "store" })}>
                Von Hand einlagern
              </Button>
            </>
          }
        >
          {canScan
            ? "Am schnellsten geht es mit dem Handy: Barcode scannen, MHD eintippen, Etikett aufkleben. Ohne Scanner lässt sich hier von Hand einlagern."
            : "Über diese Adresse gibt es kein Scannen. Hier lässt sich von Hand einlagern."}
        </EmptyState>
      ) : (
        <>
          {/* „Unter Mindestbestand" steht als Umschalter über der Liste, auch mit Zonen: Die Reihe der Zonen-Karten bleibt wie im Entwurf. */}
          {filtered || !wide || minStock.below > 0 || (!multiZone && warnings.total > 0) ? (
            <div className={styles.toolbar}>
              <span className={styles.summary} role="status">
                {plural(groups.length, "Produkt", "Produkte")} · {packagesText(shownPackages)}
              </span>
              {!multiZone && warnings.total > 0 ? (
                <button type="button" className={cx(styles.chip, styles.toggle, expiring && styles.chipOn)} aria-pressed={expiring} onClick={() => setExpiring(!expiring)}>
                  <WarningIcon size={15} aria-hidden="true" />
                  Läuft bald ab
                  <span className="tabular">{warnings.total}</span>
                </button>
              ) : null}
              {minStock.below > 0 || belowMinShown ? (
                <button
                  type="button"
                  className={cx(styles.chip, styles.toggle, belowMinShown && styles.chipOn)}
                  aria-pressed={belowMinShown}
                  title="Nur Produkte, von denen weniger da ist als ihr Mindestbestand"
                  onClick={() => setBelowMin(!belowMinShown)}
                >
                  <PackageMinusIcon size={15} aria-hidden="true" />
                  Unter Mindestbestand
                  <span className="tabular">{minStock.below}</span>
                </button>
              ) : null}
              {filter.query.trim() !== "" ? (
                <button type="button" className={styles.chip} onClick={() => setQuery("")}>
                  <SearchIcon size={15} aria-hidden="true" />
                  <span className={styles.chipText}>„{filter.query.trim()}“</span>
                  <CloseIcon size={15} aria-hidden="true" />
                  <span className="sr-only">Suche zurücksetzen</span>
                </button>
              ) : null}
              {activeZone ? (
                <button type="button" className={styles.chip} onClick={() => setZoneFilter(null)}>
                  <ZonesIcon size={15} aria-hidden="true" />
                  <span className={styles.chipText}>{activeZone.name}</span>
                  <CloseIcon size={15} aria-hidden="true" />
                  <span className="sr-only">Zonen-Filter zurücksetzen</span>
                </button>
              ) : null}
              {expiring && multiZone ? (
                <button type="button" className={styles.chip} onClick={() => setExpiring(false)}>
                  <WarningIcon size={15} aria-hidden="true" />
                  <span className={styles.chipText}>Läuft bald ab</span>
                  <CloseIcon size={15} aria-hidden="true" />
                  <span className="sr-only">Filter zurücksetzen</span>
                </button>
              ) : null}
              {/* Am Handy hat die Liste keine Spaltenköpfe: Reihenfolge und „Details" stehen darüber. */}
              {!wide && groups.length > 0 ? (
                <div className={styles.listTools}>
                  <Select label="Sortieren nach" hideLabel leading={<SortIcon size={16} />} options={SORT_CHOICES} value={sortChoice} onChange={setSortChoice} className={styles.sortSelect} />
                  <button type="button" className={cx(styles.chip, styles.toggle, detailsAll && styles.chipOn)} aria-pressed={detailsAll} onClick={() => onDetailsAll(!detailsAll)}>
                    Details
                  </button>
                </div>
              ) : null}
            </div>
          ) : null}

          {groups.length === 0 ? (
            <EmptyState
              icon={<SearchIcon size={26} />}
              title="Keine Treffer"
              actions={
                <Button onClick={resetFilters} icon={<CloseIcon />}>
                  Filter zurücksetzen
                </Button>
              }
            >
              {filter.query.trim() !== ""
                ? `Zu „${filter.query.trim()}“ ist nichts im Bestand${activeZone || expiring || belowMinShown ? " (mit den gewählten Filtern)" : ""}. Gesucht wird in Produktname, Marke, Barcode und Packungs-ID.`
                : belowMinShown && !activeZone && !expiring
                  ? "Kein Produkt liegt unter seinem Mindestbestand."
                  : "Mit diesen Filtern ist nichts im Bestand."}
            </EmptyState>
          ) : wide ? (
            <StockTable
              groups={shownGroups}
              multiZone={multiZone}
              isOpen={isOpen}
              onToggle={toggle}
              markOpen={!detailsAll}
              dialogs={dialogOpener}
              imageUrl={hasImages ? imageUrl : null}
              sort={sort}
              onSort={changeSort}
              compact={!roomy}
              detailsAll={detailsAll}
              onDetailsAll={onDetailsAll}
            />
          ) : (
            <StockLines
              groups={shownGroups}
              multiZone={multiZone}
              isOpen={isOpen}
              onToggle={toggle}
              markOpen={!detailsAll}
              dialogs={dialogOpener}
              imageUrl={hasImages ? imageUrl : null}
            />
          )}
        </>
      )}

      {/* Auch bei leerem Bestand: Gerade dann liegt die gesuchte Packung vielleicht in der Lösch-Historie. */}
      {removedHit ? (
        <Notice
          tone="info"
          icon={<HistoryIcon />}
          title={`Die Packung ${removedHit.id} wurde entnommen.`}
          action={
            <ButtonLink to={ROUTES.history} size="sm">
              Zur Lösch-Historie
            </ButtonLink>
          }
        >
          Dort lässt sie sich wiederherstellen.
        </Notice>
      ) : null}

      {dialogs.element}
    </PageBody>
  );
}
