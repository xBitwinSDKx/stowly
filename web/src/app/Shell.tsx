import { Suspense, useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, ScrollRestoration, useLocation, useNavigate } from "react-router";

import { isOpenItem, PUSH_PATHS, ROUTES, setupPath, useCore, useLive } from "@/contract";
import { useLogout } from "@/features/auth/logout";
import { usePrinterReach, type PrinterReach } from "@/features/printers/reach";
import { UnknownLabelsBanner } from "@/features/printers/UnknownLabels";
import { useOpenLabels } from "@/features/printers/usePrinting";
import { attentionText, attentionTone } from "@/features/stock/recalls";
import { useStock } from "@/features/stock/useStock";
import { availableUpdate, summarizeSync, type SyncSummary } from "@/features/sync/status";
import { DESKTOP_QUERY, Logo, Menu, Notice, plural, useMediaQuery } from "@/ui";
import { Badge, Button, ButtonLink, cx, IconButton, TextField } from "@/ui/base";
import {
  AlertCircleIcon,
  BellIcon,
  ChefHatIcon,
  ChevronDownIcon,
  CloseIcon,
  CloudCheckIcon,
  CloudIcon,
  CloudOffIcon,
  DownloadIcon,
  HistoryIcon,
  LockOpenIcon,
  LogOutIcon,
  MenuIcon,
  MonitorIcon,
  PlusIcon,
  PrinterCheckIcon,
  PrinterIcon,
  PrinterOffIcon,
  PrinterXIcon,
  RefreshIcon,
  SearchIcon,
  SettingsIcon,
  StatsIcon,
} from "@/ui/icons";

import { useAnchor } from "./anchor";
import { primaryDestinations, secondaryDestinations } from "./destinations";
import { useFeatures } from "./features";
import { CONTENT_ID, refocusContent } from "./focus";
import { InstallHint } from "./InstallHint";
import { MobileMenu } from "./MobileMenu";
import { PageLoading } from "./Page";
import { preloadPages } from "./pages";
import { SearchProvider, useSearch } from "./search";
import { useSetupAutoOpen } from "./setupAutoOpen";
import styles from "./Shell.module.css";
import { useNotificationNavigation } from "./notificationNavigation";

function SyncGlyph({ tone, size = 18 }: { tone: SyncSummary["tone"]; size?: number }) {
  switch (tone) {
    case "ok":
      return <CloudCheckIcon size={size} aria-hidden="true" />;
    case "busy":
      return <RefreshIcon size={size} aria-hidden="true" className={styles.spin} />;
    case "offline":
      return <CloudOffIcon size={size} aria-hidden="true" />;
    case "error":
      return <AlertCircleIcon size={size} aria-hidden="true" />;
    default:
      return <CloudIcon size={size} aria-hidden="true" />;
  }
}

/** Sync-Anzeiger: erreichbar oder offline, Zahl der ungesendeten Änderungen; führt zur Sync-Ansicht. */
function SyncIndicator({ summary, compact }: { summary: SyncSummary; compact: boolean }) {
  const attention = summary.tone === "offline" || summary.tone === "error";
  const showCount = summary.pending > 0 && summary.tone !== "pending";
  return (
    <NavLink
      to={ROUTES.sync}
      className={cx(styles.pill, styles.sync, compact && styles.compact, attention && styles.attention)}
      aria-label={`Sync-Status: ${summary.label}${summary.pending > 0 ? `, ${String(summary.pending)} ungesendet` : ""}`}
      title={summary.detail}
    >
      <SyncGlyph tone={summary.tone} />
      {compact ? null : <span>{summary.label}</span>}
      {showCount ? (
        <Badge tone="warn" solid={compact} className={compact ? styles.counter : undefined}>
          {summary.pending}
        </Badge>
      ) : null}
    </NavLink>
  );
}

function PrinterGlyph({ tone, size = 18 }: { tone: PrinterReach["tone"] | undefined; size?: number }) {
  switch (tone) {
    case "ready":
      return <PrinterCheckIcon size={size} aria-hidden="true" />;
    case "not_ready":
      return <PrinterXIcon size={size} aria-hidden="true" />;
    case "unreachable":
      return <PrinterOffIcon size={size} />;
    default:
      return <PrinterIcon size={size} aria-hidden="true" />;
  }
}

/** Drucker-Anzeiger: ob dieses Gerät ihn erreicht, mit Zahl nur, wenn eigene Etiketten auf ihn warten; führt zu den Druckern. */
function PrinterIndicator({ reach, compact }: { reach: PrinterReach; compact: boolean }) {
  const attention = reach.waiting > 0;
  return (
    <NavLink
      to={ROUTES.printers}
      className={cx(styles.pill, compact ? styles.compact : styles.round, attention && styles.attention)}
      aria-label={`Drucker: ${reach.label}${attention ? `, ${plural(reach.waiting, "Etikett wartet", "Etiketten warten")}` : ""}`}
      title={reach.detail}
    >
      <PrinterGlyph tone={reach.tone} />
      {attention ? (
        <Badge tone="warn" solid className={styles.counter}>
          {reach.waiting}
        </Badge>
      ) : null}
    </NavLink>
  );
}

/** Suchfeld der Kopfzeile. Tippt jemand in einer anderen Ansicht, wechselt die App zum Bestand. */
function SearchField({ desktop }: { desktop: boolean }) {
  const { query, setQuery } = useSearch();
  const location = useLocation();
  const navigate = useNavigate();
  const ref = useRef<HTMLInputElement>(null);

  // „/" setzt den Fokus ins Suchfeld, solange nicht gerade irgendwo getippt wird.
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) {
        return;
      }
      const target = event.target;
      if (target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) {
        return;
      }
      if (document.querySelector("dialog[open]")) {
        return;
      }
      event.preventDefault();
      ref.current?.focus();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

  function change(value: string) {
    setQuery(value);
    if (value.trim() !== "" && location.pathname !== ROUTES.stock) {
      void navigate(ROUTES.stock);
    }
  }

  return (
    <form
      role="search"
      className={styles.search}
      onSubmit={(event) => {
        event.preventDefault();
        // Am Handy: Tastatur einklappen, die Treffer stehen schon da.
        ref.current?.blur();
        if (location.pathname !== ROUTES.stock) {
          void navigate(ROUTES.stock);
        }
      }}
    >
      <TextField
        ref={ref}
        label="Bestand durchsuchen"
        hideLabel
        type="search"
        enterKeyHint="search"
        autoComplete="off"
        placeholder={desktop ? "Produkt, Marke, Barcode oder Packungs-ID suchen" : "Bestand durchsuchen"}
        value={query}
        onChange={(event) => change(event.target.value)}
        leading={<SearchIcon aria-hidden="true" />}
        trailing={
          query !== "" ? (
            <IconButton
              label="Suche leeren"
              size="sm"
              onClick={() => {
                setQuery("");
                ref.current?.focus();
              }}
            >
              <CloseIcon />
            </IconButton>
          ) : undefined
        }
      />
    </form>
  );
}

/**
 * Der Rahmen der App nach dem Entwurf.
 *
 * Desktop: schmale Seitenleiste (Logo, Navigation, unten „Abmelden" und eine Reihe kleiner
 * Symbole), Kopfzeile mit Suchfeld, Sync- und Drucker-Anzeiger, der Pille „MHD-Warnungen" und dem
 * Geräte-Menü. Handy: Suchfeld, beide Anzeiger und Menü-Symbol oben, unten mittig der schwebende
 * Plus-Knopf zum Scannen.
 *
 * Seit 0.8.0 fehlt überall, was unter „Funktionen" aus ist (`useFeatures`): „Was koche ich?", die
 * Einkaufsliste samt ihrer Zahl, die Statistik samt Symbol. Die Adressen bleiben und zeigen einen Hinweis.
 *
 * Seit 0.9.0 weist er auf eine neue Version des Servers hin (`availableUpdate`): am Desktop über „Abmelden",
 * am Handy mit einem Punkt am Menü-Knopf und als erste Zeile im Menü.
 *
 * Ebenso seit 0.9.0 zählen Pille, Punkt an der Glocke und Menü auch Packungen mit offenem Hinweis auf einen
 * Rückruf (`countAttention`). Dann heißt die Pille „Warnungen“.
 */
export function Shell() {
  return (
    <SearchProvider>
      <ShellFrame />
    </SearchProvider>
  );
}

function ShellFrame() {
  useNotificationNavigation();
  useSetupAutoOpen();
  useAnchor();
  const core = useCore();
  const logout = useLogout();
  const desktop = useMediaQuery(DESKTOP_QUERY);
  const session = useLive(core.session.state);
  const app = useLive(core.app.state);
  const status = useLive(core.sync.status);
  const sync = summarizeSync(status);
  const version = availableUpdate(status);
  const update = version === null ? null : `Version ${version} verfügbar`;
  const { attention, multiZone } = useStock();
  const labels = useOpenLabels();
  const reach = usePrinterReach();
  const features = useFeatures();
  const openItems = useLive(core.data.shoppingItems)?.filter(isOpenItem).length ?? 0;
  const shopping = features.shopping ? openItems : 0;
  const { key: address } = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const [updating, setUpdating] = useState(false);

  const deviceName = session?.status === "signed_in" ? session.device.name : "";
  // Über http://<LAN-IP> verweigert der Browser die Kamera: keine Zugänge zum Scannen.
  const canScan = app?.secure_context !== false;
  const showFab = !desktop && canScan;
  const primary = primaryDestinations(multiZone, features);
  const secondary = secondaryDestinations(features);

  // Meldungen liegen am Handy über dem schwebenden Knopf, nicht darunter.
  useEffect(() => {
    if (!showFab) {
      return;
    }
    const root = document.documentElement;
    root.style.setProperty("--toast-offset", "var(--fab-clearance)");
    return () => {
      root.style.removeProperty("--toast-offset");
    };
  }, [showFab]);

  // Auch „Zurück“ und der Tipp auf eine Mitteilung wechseln die Ansicht hinter dem offenen Menü.
  useEffect(() => setMenuOpen(false), [desktop, address]);

  // Kurz nach dem Start alle Ansichten holen: Danach wartet kein Wechsel mehr auf das Netz.
  useEffect(() => {
    const timer = setTimeout(() => void preloadPages(), 1500);
    return () => clearTimeout(timer);
  }, []);

  async function applyUpdate() {
    setUpdating(true);
    try {
      await core.app.applyUpdate();
    } finally {
      setUpdating(false);
      // Lädt die App nicht neu (keine wartende Fassung mehr), ist der Hinweis samt Schaltfläche fort.
      refocusContent();
    }
  }

  return (
    <div className={styles.shell}>
      <a
        href={`#${CONTENT_ID}`}
        className={styles.skip}
        onClick={(event) => {
          // Fokus setzen statt die Adresse zu ändern: Die gehört dem Router.
          event.preventDefault();
          document.getElementById(CONTENT_ID)?.focus();
        }}
      >
        Zum Inhalt springen
      </a>

      {desktop ? (
        <aside className={styles.sidebar}>
          <Link to={ROUTES.stock} className={styles.brand} aria-label="Stowly: zum Bestand">
            <Logo />
          </Link>
          <nav aria-label="Hauptnavigation" className={styles.nav}>
            {primary.map((item) => {
              const count = item.to === ROUTES.shopping ? shopping : 0;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === ROUTES.stock}
                  className={({ isActive }) => cx(styles.link, isActive && styles.active)}
                  aria-label={count > 0 ? `${item.label}: ${String(count)} offen` : undefined}
                >
                  <item.icon size={20} aria-hidden="true" />
                  <span>{item.label}</span>
                  {count > 0 ? (
                    <Badge tone="accent" className={styles.linkCount} aria-hidden="true">
                      {count}
                    </Badge>
                  ) : null}
                </NavLink>
              );
            })}
          </nav>
          <div className={styles.sidebarEnd}>
            {update !== null ? (
              <Link to={PUSH_PATHS.update} className={styles.update}>
                <DownloadIcon size={18} aria-hidden="true" />
                <span>{update}</span>
              </Link>
            ) : null}
            <Button block icon={<LogOutIcon />} onClick={logout}>
              Abmelden
            </Button>
            <nav aria-label="Weitere Bereiche" className={styles.quick}>
              {secondary.map((item) => {
                // Offene Etiketten stehen als Zahl am Drucker-Symbol; fragt die App nach, in Bernstein.
                const open = item.to === ROUTES.printers ? labels.open : 0;
                const label = open > 0 ? `${item.label}: ${plural(open, "Etikett offen", "Etiketten offen")}` : item.label;
                return (
                  <NavLink key={item.to} to={item.to} className={({ isActive }) => cx(styles.quickLink, isActive && styles.active)} aria-label={label} data-tip={label}>
                    {item.to === ROUTES.sync ? (
                      <SyncGlyph tone={sync.tone} size={20} />
                    ) : item.to === ROUTES.printers ? (
                      <PrinterGlyph tone={reach?.tone} size={20} />
                    ) : (
                      <item.icon size={20} aria-hidden="true" />
                    )}
                    {item.to === ROUTES.warnings && attention.total > 0 ? <span className={cx(styles.dot, attentionTone(attention) === "danger" && styles.dotDanger)} /> : null}
                    {item.to === ROUTES.sync && (sync.tone === "offline" || sync.tone === "error") ? <span className={styles.dot} /> : null}
                    {open > 0 ? (
                      <span className={cx(styles.count, labels.asking > 0 && styles.countWarn)} aria-hidden="true">
                        {open > 99 ? "99+" : open}
                      </span>
                    ) : null}
                  </NavLink>
                );
              })}
            </nav>
          </div>
        </aside>
      ) : null}

      <div className={styles.main}>
        <header className={styles.header}>
          <SearchField desktop={desktop} />
          <div className={styles.headerEnd}>
            <div className={styles.states}>
              <SyncIndicator summary={sync} compact={!desktop} />
              {reach ? <PrinterIndicator reach={reach} compact={!desktop} /> : null}
            </div>
            {desktop ? (
              <>
                <NavLink
                  to={ROUTES.warnings}
                  className={cx(styles.pill, styles.warnings)}
                  aria-label={attention.recall !== null ? `Warnungen: ${attentionText(attention)}` : undefined}
                >
                  <BellIcon size={18} aria-hidden="true" />
                  <span>{attention.recall !== null ? "Warnungen" : "MHD-Warnungen"}</span>
                  <Badge tone={attention.total > 0 ? attentionTone(attention) : "neutral"} solid={attention.total > 0}>
                    {attention.total}
                  </Badge>
                </NavLink>
                <Menu
                  label="Geräte-Menü"
                  className={cx(styles.pill, styles.device)}
                  header={
                    <>
                      Angemeldet als <strong className={styles.deviceStrong}>{deviceName}</strong>
                    </>
                  }
                  items={[
                    { key: "settings", label: "Einstellungen", icon: <SettingsIcon />, to: ROUTES.settings },
                    { key: "sync", label: "Sync-Status", icon: <RefreshIcon />, to: ROUTES.sync },
                    ...(features.cook ? [{ key: "cook", label: "Was koche ich?", icon: <ChefHatIcon />, to: ROUTES.cook }] : []),
                    { key: "history", label: "Lösch-Historie", icon: <HistoryIcon />, to: ROUTES.history },
                    ...(features.stats ? [{ key: "stats", label: "Statistik", icon: <StatsIcon />, to: ROUTES.stats }] : []),
                    { key: "printers", label: "Drucker", icon: <PrinterIcon />, to: ROUTES.printers },
                    { key: "logout", label: "Abmelden", icon: <LogOutIcon />, onSelect: logout, tone: "danger", separated: true },
                  ]}
                >
                  <MonitorIcon size={18} aria-hidden="true" />
                  <span className={styles.deviceName}>{deviceName}</span>
                  <ChevronDownIcon size={16} aria-hidden="true" />
                </Menu>
              </>
            ) : (
              <IconButton label={update === null ? "Menü" : `Menü, ${update}`} className={styles.menuButton} aria-haspopup="dialog" onClick={() => setMenuOpen(true)}>
                <MenuIcon />
                {update !== null ? <span className={cx(styles.dot, styles.menuDot)} /> : null}
              </IconButton>
            )}
          </div>
        </header>

        {app?.update_ready && !app.update_required ? (
          <Notice
            banner
            tone="accent"
            role="status"
            icon={<RefreshIcon />}
            title="Neue Fassung der App"
            action={
              <Button size="sm" variant="primary" busy={updating} onClick={() => void applyUpdate()}>
                Neu laden
              </Button>
            }
          >
            Sie ist geladen und gilt, sobald Stowly neu geladen ist.
          </Notice>
        ) : null}
        {app?.secure_context === false ? (
          <Notice
            banner
            tone="warn"
            icon={<LockOpenIcon />}
            title="Kein Scannen über diese Adresse"
            action={
              <ButtonLink size="sm" to={setupPath("https")}>
                Sichere Verbindung einrichten
              </ButtonLink>
            }
          >
            Scannen und Offline-Betrieb brauchen die HTTPS-Adresse von Stowly. Über eine http-Adresse läuft die App nur online und ohne Kamera.
          </Notice>
        ) : null}
        <UnknownLabelsBanner />
        <InstallHint />

        <main id={CONTENT_ID} tabIndex={-1} className={cx(styles.content, showFab && styles.withFab)}>
          <Suspense fallback={<PageLoading />}>
            <Outlet />
          </Suspense>
        </main>
      </div>

      {showFab ? (
        <Link to={ROUTES.scan} className={styles.fab} aria-label="Jetzt scannen" title="Jetzt scannen">
          <PlusIcon size={30} aria-hidden="true" />
        </Link>
      ) : null}

      {desktop ? null : (
        <MobileMenu
          open={menuOpen}
          onClose={() => setMenuOpen(false)}
          primary={primary}
          secondary={secondary}
          deviceName={deviceName}
          attention={attention}
          shopping={shopping}
          labels={labels}
          reach={reach}
          sync={sync}
          update={update}
          onLogout={() => {
            setMenuOpen(false);
            logout();
          }}
        />
      )}

      {/*
        Neue Ansicht: oben beginnen. Zurück und Neuladen: die alte Stelle wiederfinden
        (beim Neuladen mit „#“ in der Adresse den Abschnitt, siehe anchor.ts).
        Der erste Aufruf einer Adresse hat immer denselben Schlüssel ("default"); dort
        entscheidet deshalb der Pfad, sonst erbte eine frisch geöffnete Ansicht die
        Scroll-Stelle einer anderen.
      */}
      <ScrollRestoration getKey={(location) => (location.key === "default" ? location.pathname : location.key)} />
    </div>
  );
}
