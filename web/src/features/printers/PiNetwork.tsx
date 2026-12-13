import { useState } from "react";

import { isCoreError, useCore, type Printer, type PrinterProblem, type ServiceNetwork, type ServiceNetworkMode, type ServiceNetworkRequest, type ServiceRadioPower } from "@/contract";
import { errorText, Notice } from "@/ui";
import { Button, Dialog, SegmentedControl, type SegmentedOption } from "@/ui/base";
import { CircleCheckIcon, WarningIcon } from "@/ui/icons";

import { NETWORK_NEEDS_UPDATE, networkAfterText, networkConflictText, networkName, networkResultText, problemText, RADIO_POWER_HINT, RADIO_POWER_LABELS } from "./model";
import styles from "./PrintersPage.module.css";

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
export function networkErrorText(error: unknown, printer: Pick<Printer, "connection">): string {
  if (isCoreError(error, "offline")) {
    if (error.details.lost === true) {
      return "Die Antwort des Pi kam nicht an. Ob er den Auftrag bekommen hat, ist offen: Antwortet er gleich bei „Verbindung prüfen“ nicht mehr, wechselt er gerade das WLAN.";
    }
    const problem = error.details.problem;
    if (problem === "not_verified") {
      return "Der Pi hat das Token dieses Druckers nicht angenommen. Das Token unter „Bearbeiten“ prüfen oder den Pi neu koppeln.";
    }
    const title = typeof problem === "string" ? problemText(problem as PrinterProblem, printer, window.location.origin, error.message).title : error.message;
    return `${title} Umschalten geht erst, wenn „Verbindung prüfen“ den Pi wieder erreicht.`;
  }
  if (isCoreError(error, "not_supported")) {
    return NETWORK_NEEDS_UPDATE;
  }
  if (isCoreError(error, "conflict")) {
    return networkConflictText(error.details.reason, error.message);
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

export interface PiNetworkDialogProps {
  printer: Printer;
  /** Das WLAN, wie der Pi es beim letzten Prüfen gemeldet hat. */
  network: ServiceNetwork;
  onClose: () => void;
  /** Der Pi hat den Auftrag angenommen oder nichts zu tun gehabt: sein Stand danach. */
  onDone: (network: ServiceNetwork) => void;
}

/**
 * „WLAN des Pi …" (seit 0.8.0): ins Heim-WLAN oder ins eigene WLAN des Pi wechseln, im eigenen die
 * Reichweite wählen. Je Weg ein Satz, was danach gilt. Nach einem Wechsel verschwindet der Pi aus
 * diesem WLAN; der Dialog sagt dann, was zu tun ist, statt einen Fehler zu zeigen.
 */
export function PiNetworkDialog({ printer, network, onClose, onDone }: PiNetworkDialogProps) {
  const core = useCore();
  const [mode, setMode] = useState<ServiceNetworkMode>(network.mode);
  const [power, setPower] = useState<ServiceRadioPower>(network.power);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ tone: "success" | "danger"; text: string } | null>(null);
  const finished = result?.tone === "success";
  const switches = mode !== network.mode;
  // Die Reichweite gilt nur im eigenen WLAN; im Heim-WLAN bleibt sie gespeichert, wie sie ist.
  const powers = mode === "own" && power !== network.power;

  async function submit() {
    const request: ServiceNetworkRequest = {};
    if (switches) {
      request.mode = mode;
    }
    if (powers) {
      request.power = power;
    }
    setBusy(true);
    setResult(null);
    try {
      const answer = await core.printers.network(printer.id, request);
      setResult({ tone: "success", text: networkResultText(answer.outcome, answer.network, mode) });
      onDone(answer.network);
    } catch (error) {
      setResult({ tone: "danger", text: networkErrorText(error, printer) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open
      onClose={onClose}
      busy={busy}
      title="WLAN des Pi"
      size="md"
      footer={
        finished ? (
          <Button variant="primary" onClick={onClose}>
            Fertig
          </Button>
        ) : (
          <>
            <Button onClick={onClose}>Abbrechen</Button>
            <Button variant="primary" busy={busy} disabled={!switches && !powers} onClick={() => void submit()}>
              {switches ? "Umschalten" : "Übernehmen"}
            </Button>
          </>
        )
      }
    >
      <div className={styles.networkDialog}>
        <p>
          Jetzt: {networkName(network.mode, network.own_ssid)}
          {network.persistent ? "" : ", gilt bis zum Ausschalten"}.
        </p>
        {finished ? null : (
          <>
            <SegmentedControl label="WLAN des Pi" options={MODE_OPTIONS} value={mode} onChange={setMode} block />
            <p>{switches ? networkAfterText(mode, network.own_ssid) : networkStayText(network)}</p>
            {mode === "own" ? (
              <>
                <SegmentedControl label="Reichweite" options={POWER_OPTIONS} value={power} onChange={setPower} block />
                <p className={styles.small}>{RADIO_POWER_HINT}</p>
              </>
            ) : null}
          </>
        )}
        {result ? (
          <Notice
            tone={result.tone}
            role={result.tone === "success" ? "status" : "alert"}
            icon={result.tone === "success" ? <CircleCheckIcon /> : <WarningIcon />}
          >
            {result.text}
          </Notice>
        ) : null}
      </div>
    </Dialog>
  );
}
