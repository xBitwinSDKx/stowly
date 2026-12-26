import { Fragment, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";

import {
  isCoreError,
  isHttps,
  useCore,
  type Printer,
  type ServiceCertificate,
  type ServiceNetwork,
  type ServiceNetworkMode,
  type ServiceNetworkRequest,
  type ServiceNetworkSetup,
  type ServiceRadioPower,
} from "@/contract";
import { ConfirmDialog, errorText, FieldGroup, Notice } from "@/ui";
import { Button, Dialog, SegmentedControl, type SegmentedOption } from "@/ui/base";
import { CircleCheckIcon, WarningIcon } from "@/ui/icons";

import { NETWORK_NEEDS_UPDATE, networkAfterText, networkConflictText, networkName, networkResultText, RADIO_POWER_HINT, RADIO_POWER_LABELS } from "./model";
import { HttpsNeeded, NothingSetUp, OwnWlan, SetupAccess, SetupForm, SetupOutdated } from "./PiNetworkSetup";
import styles from "./PrintersPage.module.css";
import { DEFAULT_SSID, isDone, openOutcome, openOutcomeText, savedText, setupErrorText, setupRequest, suggestPassword, unreachableText, type WlanDraft } from "./wlanSetup";

const MODE_OPTIONS: readonly SegmentedOption<ServiceNetworkMode>[] = [
  { value: "home", label: "Heim-WLAN" },
  { value: "own", label: "Eigenes WLAN" },
];

const POWER_OPTIONS: readonly SegmentedOption<ServiceRadioPower>[] = (["normal", "medium", "low"] as const).map((value) => ({ value, label: RADIO_POWER_LABELS[value] }));

/**
 * Ein Fehler beim Umschalten als Satz. Jede Antwort des Pi bekommt einen eigenen: Der Kern meldet
 * „nicht erreichbar" als `offline` mit dem Grund (`details.problem`); das hieße sonst „Der Server ist
 * nicht erreichbar", und um den geht es hier nicht.
 */
export function networkErrorText(error: unknown, printer: Pick<Printer, "connection">, canSetUp: boolean): string {
  if (isCoreError(error, "offline")) {
    if (error.details.lost === true) {
      return "Die Antwort des Pi kam nicht an. Ob er den Auftrag bekommen hat, ist offen: Antwortet er gleich bei „Verbindung prüfen“ nicht mehr, wechselt er gerade das WLAN.";
    }
    return unreachableText(error, printer, "Umschalten");
  }
  if (isCoreError(error, "not_supported")) {
    return NETWORK_NEEDS_UPDATE;
  }
  if (isCoreError(error, "conflict")) {
    return networkConflictText(error.details.reason, error.message, canSetUp);
  }
  if (isCoreError(error, "invalid")) {
    return `Der Pi hat den Auftrag abgelehnt: ${error.message}`;
  }
  return errorText(error, { not_found: "Diesen Drucker gibt es nicht mehr." });
}

/** Der Satz, solange das gewählte WLAN das jetzige ist. */
function networkStayText(network: ServiceNetwork): string {
  if (network.mode === "home") {
    return "Der Pi ist schon im Heim-WLAN.";
  }
  return `Der Pi ist schon im eigenen WLAN${network.own_ssid ? ` „${network.own_ssid}“` : ""}; die Reichweite gilt dort sofort.`;
}

/**
 * Holt seinen Inhalt ins Bild, sobald er erscheint oder ein anderer wird (`on`): Am Handy ist der Dialog oft höher als
 * der Bildschirm, und wer unten auf eine Schaltfläche tippt, sähe die Antwort sonst nicht.
 */
function InView({ on, children }: { on: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Nicht jede Umgebung kann scrollen (Tests).
    if (ref.current && typeof ref.current.scrollIntoView === "function") {
      ref.current.scrollIntoView({ block: "nearest" });
    }
  }, [on]);
  return <div ref={ref}>{children}</div>;
}

/**
 * - "switch": umschalten; darunter das eigene WLAN ändern oder entfernen
 * - "form": einrichten oder ändern; "done": gespeichert, mit Passwort und QR-Code
 * - "remove", "removed": entfernen
 * - "https", "outdated": warum sich hier gerade nichts einrichten lässt
 */
type View = "switch" | "form" | "done" | "remove" | "removed" | "https" | "outdated";

/** Womit der Dialog beginnt: Ein eigenes WLAN lässt sich umschalten; ohne eines geht es ums Einrichten. */
function firstView(network: ServiceNetwork, https: boolean): View {
  if (network.own_ssid !== null) {
    return "switch";
  }
  if (network.can_set_up !== true) {
    return "outdated";
  }
  return https ? "form" : "https";
}

export interface PiNetworkDialogProps {
  printer: Printer;
  /** Das WLAN, wie der Pi es beim letzten Prüfen gemeldet hat. */
  network: ServiceNetwork;
  /** Die Adresse, über die er dabei geantwortet hat: Ein Passwort geht nur über https. */
  url: string | null;
  /** Sein Zertifikat aus derselben Antwort; null: HTTPS ist dort aus. */
  certificate: ServiceCertificate | null | undefined;
  onClose: () => void;
  /** Der Pi hat geantwortet: sein Stand danach. */
  onDone: (network: ServiceNetwork) => void;
  /** Neu koppeln, wo nur das weiterhilft. */
  onRepair: () => void;
}

/**
 * „WLAN des Pi …" (seit 0.8.0): ins Heim-WLAN oder ins eigene WLAN des Pi wechseln, im eigenen die
 * Reichweite wählen. Je Weg ein Satz, was danach gilt. Nach einem Wechsel verschwindet der Pi aus
 * diesem WLAN; der Dialog sagt dann, was zu tun ist, statt einen Fehler zu zeigen.
 *
 * Seit 0.9.0 richtet er das eigene WLAN auch ein, ändert und entfernt es. Das Passwort steht dabei nur in seinem
 * Zustand: nirgends gespeichert, in keiner Meldung, und mit dem Schließen fort. Deshalb arbeitet er mit dem, was beim
 * Öffnen galt, und führt den Stand des Pi von da an selbst: Was sich an der Karte ändert (ein Abgleich, die leise
 * Nachfrage), darf ihn weder schließen noch von vorn beginnen lassen.
 */
export function PiNetworkDialog({ printer, network: reported, url, certificate, onClose, onDone, onRepair }: PiNetworkDialogProps) {
  const core = useCore();
  const formId = useId();
  const https = isHttps(url);
  const [network, setNetwork] = useState(reported);
  const [view, setView] = useState<View>(() => firstView(reported, https));
  const [mode, setMode] = useState<ServiceNetworkMode>(reported.mode);
  const [power, setPower] = useState<ServiceRadioPower>(reported.power);
  const [draft, setDraft] = useState<WlanDraft>(() => ({ ssid: DEFAULT_SSID, password: suggestPassword(), channel: "", country: "" }));
  const [saved, setSaved] = useState<{ title: string; text: string; ssid: string; password: string | null } | null>(null);
  const [noted, setNoted] = useState(false);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ tone: "success" | "danger"; text: string } | null>(null);

  // Jede Ansicht beginnt oben: Der Dialog behielte sonst die Stelle, bis zu der die vorige gescrollt war.
  const content = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const scroller = content.current?.parentElement;
    if (scroller) {
      scroller.scrollTop = 0;
    }
  }, [view]);

  const canSetUp = network.can_set_up === true;
  const change = network.own_ssid !== null;
  const request = setupRequest(draft, network.own_ssid);
  const switches = mode !== network.mode;
  // Die Reichweite gilt nur im eigenen WLAN; im Heim-WLAN bleibt sie gespeichert, wie sie ist.
  const powers = mode === "own" && power !== network.power;
  const switched = result?.tone === "success";
  const unnoted = saved !== null && saved.password !== null && !noted;

  function go(next: View) {
    setResult(null);
    setView(next);
  }

  /** Der Stand des Pi nach einer Antwort, hier und auf der Karte. */
  function changed(next: ServiceNetwork) {
    setNetwork(next);
    onDone(next);
  }

  async function switchTo(target: ServiceNetworkMode) {
    const order: ServiceNetworkRequest = {};
    if (target !== network.mode) {
      order.mode = target;
    }
    if (target === "own" && power !== network.power) {
      order.power = power;
    }
    setBusy(true);
    setResult(null);
    try {
      const answer = await core.printers.network(printer.id, order);
      setResult({ tone: "success", text: networkResultText(answer.outcome, answer.network, target) });
      changed(answer.network);
    } catch (error) {
      setResult({ tone: "danger", text: networkErrorText(error, printer, canSetUp) });
    } finally {
      setBusy(false);
    }
  }

  /** Einrichten, ändern oder entfernen. */
  async function setUp(order: ServiceNetworkSetup) {
    setBusy(true);
    setResult(null);
    try {
      succeeded(order, await core.printers.setUpNetwork(printer.id, order), false);
    } catch (error) {
      await failed(order, error);
    } finally {
      setBusy(false);
    }
  }

  /** Der Pi hat gespeichert. `asked`: Seine Antwort blieb aus, das zeigt erst die Nachfrage. */
  function succeeded(order: ServiceNetworkSetup, now: ServiceNetwork, asked: boolean) {
    changed(now);
    if (order.remove === true) {
      go("removed");
      return;
    }
    const ssid = now.own_ssid ?? order.ssid ?? "";
    setSaved({
      title: change ? "Geschafft: Eigenes WLAN geändert." : "Geschafft: Eigenes WLAN eingerichtet.",
      text: `${asked ? `Der Pi nennt jetzt „${ssid}“: Die Angaben sind gespeichert, auch wenn seine Antwort ausblieb. ` : ""}${savedText(order)}`,
      ssid,
      password: order.password ?? null,
    });
    go("done");
  }

  async function failed(order: ServiceNetworkSetup, error: unknown) {
    const action = order.remove === true ? "Entfernen" : change ? "Speichern" : "Einrichten";
    const outcome = openOutcome(error);
    if (outcome !== null) {
      // Vielleicht hat er trotzdem gespeichert: noch einmal fragen, was er jetzt meldet.
      const now = await core.printers.probe(printer.id).then(
        (probe) => probe.health?.network ?? null,
        () => null,
      );
      if (now !== null && isDone(order, now)) {
        succeeded(order, now, true);
      } else {
        setResult({ tone: "danger", text: openOutcomeText(outcome, order, now, action) });
      }
      return;
    }
    const reason = isCoreError(error, "conflict") ? error.details.reason : null;
    if (reason === "https_required") {
      go("https");
      return;
    }
    if (reason === "own_active") {
      // Ein anderes Gerät hat ihn inzwischen umgeschaltet; von hier geht es zurück ins Heim-WLAN.
      changed({ ...network, mode: "own" });
      setMode("home");
      go("switch");
    }
    setResult({ tone: "danger", text: setupErrorText(error, printer, order, action) });
  }

  const working = view === "remove" ? "Der Pi entfernt das eigene WLAN. Das kann eine halbe Minute dauern." : "Der Pi speichert die Angaben. Das kann eine halbe Minute dauern.";
  const feedback =
    busy && (view === "form" || view === "remove") ? (
      <InView on={working}>
        <p role="status">{working}</p>
      </InView>
    ) : result ? (
      <InView on={result.text}>
        <Notice tone={result.tone} role={result.tone === "success" ? "status" : "alert"} icon={result.tone === "success" ? <CircleCheckIcon /> : <WarningIcon />}>
          {result.text}
          {view === "done" && switched && network.switching ? " Bis das WLAN erscheint, kann es eine Minute dauern." : ""}
        </Notice>
      </InView>
    ) : null;
  const powerChoice = <SegmentedControl label="Reichweite" options={POWER_OPTIONS} value={power} onChange={setPower} block />;
  const closing = (
    <Button variant="primary" onClick={onClose}>
      Fertig
    </Button>
  );

  function show(): { body: ReactNode; footer: ReactNode } {
    switch (view) {
      case "switch":
        return {
          body: (
            <>
              <p>
                Jetzt: {networkName(network.mode, network.own_ssid)}
                {network.persistent ? "" : ", gilt bis zum Ausschalten"}.
              </p>
              {switched ? null : (
                <>
                  <SegmentedControl label="WLAN des Pi" options={MODE_OPTIONS} value={mode} onChange={setMode} block />
                  <p>{switches ? networkAfterText(mode, network.own_ssid, canSetUp) : networkStayText(network)}</p>
                  {mode === "own" ? (
                    <>
                      {powerChoice}
                      <p className={styles.small}>{RADIO_POWER_HINT}</p>
                    </>
                  ) : null}
                  {/* Im eigenen WLAN steht dort nur, warum es gerade nicht geht; das kann schon die Meldung sagen. */}
                  {network.own_ssid === null || (network.mode === "own" && result) ? null : (
                    <OwnWlan
                      network={network}
                      busy={busy}
                      onChange={() => {
                        setDraft({ ssid: network.own_ssid ?? "", password: "", channel: "", country: "" });
                        go(https ? "form" : "https");
                      }}
                      onRemove={() => go(https ? "remove" : "https")}
                    />
                  )}
                </>
              )}
              {feedback}
            </>
          ),
          footer: switched ? (
            closing
          ) : (
            <>
              <Button onClick={onClose}>Abbrechen</Button>
              <Button variant="primary" busy={busy} disabled={!switches && !powers} onClick={() => void switchTo(mode)}>
                {switches ? "Umschalten" : "Übernehmen"}
              </Button>
            </>
          ),
        };
      case "form":
        return {
          body: (
            <>
              <SetupForm
                id={formId}
                current={network.own_ssid}
                draft={draft}
                request={request}
                busy={busy}
                onDraft={(changes) => setDraft((now) => ({ ...now, ...changes }))}
                onSave={() => void setUp(request)}
              />
              {feedback}
            </>
          ),
          footer: (
            <>
              <Button disabled={busy} onClick={change ? () => go("switch") : onClose}>
                {change ? "Zurück" : "Abbrechen"}
              </Button>
              <Button type="submit" form={formId} variant="primary" busy={busy} disabled={Object.keys(request).length === 0}>
                {change ? "Speichern" : "Einrichten"}
              </Button>
            </>
          ),
        };
      case "done":
        return {
          body: saved ? (
            <>
              {feedback}
              {switched ? null : (
                <Notice tone="success" role="status" icon={<CircleCheckIcon />} title={saved.title}>
                  {saved.text}
                </Notice>
              )}
              <SetupAccess ssid={saved.ssid} password={saved.password} noted={switched ? undefined : { value: noted, onChange: setNoted }} />
              {switched ? null : (
                <FieldGroup label="Reichweite" hint={RADIO_POWER_HINT}>
                  {powerChoice}
                </FieldGroup>
              )}
            </>
          ) : null,
          footer: switched ? (
            closing
          ) : (
            <>
              <Button disabled={busy} onClick={() => (unnoted ? setAsking(true) : onClose())}>
                Fertig
              </Button>
              <Button variant="primary" busy={busy} disabled={unnoted} onClick={() => void switchTo("own")}>
                Jetzt umschalten
              </Button>
            </>
          ),
        };
      case "remove":
        return {
          body: (
            <>
              <p className={styles.wlanTitle}>Eigenes WLAN „{network.own_ssid}“ entfernen?</p>
              <p>Der Pi vergisst Name und Passwort und bleibt im Heim-WLAN. Einrichten geht jederzeit wieder.</p>
              {feedback}
            </>
          ),
          footer: (
            <>
              <Button disabled={busy} onClick={() => go("switch")}>
                Zurück
              </Button>
              <Button variant="danger" busy={busy} onClick={() => void setUp({ remove: true })}>
                Entfernen
              </Button>
            </>
          ),
        };
      case "removed":
        return {
          body: (
            <Notice tone="success" role="status" icon={<CircleCheckIcon />}>
              Eigenes WLAN entfernt. Der Pi bleibt im Heim-WLAN.
            </Notice>
          ),
          footer: closing,
        };
      case "https":
        return {
          body: (
            <>
              {change ? null : <NothingSetUp />}
              <HttpsNeeded printer={printer} certificate={certificate} onRepair={onRepair} />
            </>
          ),
          footer: change ? <Button onClick={() => go("switch")}>Zurück</Button> : <Button onClick={onClose}>Schließen</Button>,
        };
      case "outdated":
        return {
          body: (
            <>
              <NothingSetUp />
              <SetupOutdated onRepair={onRepair} />
            </>
          ),
          footer: <Button onClick={onClose}>Schließen</Button>,
        };
    }
  }

  const { body, footer } = show();
  return (
    <>
      <Dialog
        open
        onClose={onClose}
        busy={busy}
        // „Geschafft“ schließen nur die Schaltflächen: Escape oder ein Tipp daneben nähmen das Passwort mit.
        dismissable={view !== "done"}
        title="WLAN des Pi"
        size="md"
        // Der Schlüssel trennt die Ansichten: Sonst behielte eine Schaltfläche den Fokus, die jetzt etwas anderes tut.
        footer={<Fragment key={view}>{footer}</Fragment>}
      >
        <div key={view} ref={content} className={styles.networkDialog}>
          {body}
        </div>
      </Dialog>
      <ConfirmDialog open={asking} onClose={() => setAsking(false)} title="Passwort nicht notiert?" confirmLabel="Trotzdem schließen" cancelLabel="Zurück" tone="danger" onConfirm={onClose}>
        <p>Stowly zeigt es nur jetzt, und ohne kommt kein Handy in das eigene WLAN. Ein neues festlegen geht nur, solange der Pi im Heim-WLAN ist.</p>
      </ConfirmDialog>
    </>
  );
}
