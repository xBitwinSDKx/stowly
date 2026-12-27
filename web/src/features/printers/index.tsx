import { useEffect, useRef, useState } from "react";

import { ROUTES, useCore, useLive, type Printer, type ServiceHealth, type ServiceNetwork } from "@/contract";
import { Page, PageLoading } from "@/app/Page";
import { ConfirmDialog, EmptyState, errorText, List, ListLink, ListRow, Notice, Section, Select, useNow, ZoneLabel } from "@/ui";
import { Button, Dialog, useToast } from "@/ui/base";
import { CpuIcon, LabelsIcon, PlusIcon, PrinterIcon, WarningIcon } from "@/ui/icons";

import { useLabelActions } from "./labelActions";
import { Labels, pendingFor } from "./Labels";
import {
  certificateExpiry,
  certificateWarningTitle,
  describeHealth,
  describeRemoval,
  OWN_CERTIFICATE_BEFORE_PAIRING,
  OWN_CERTIFICATE_RENEWAL,
  piCertificateWarning,
  printerDuties,
  printerForZone,
} from "./model";
import { PairPi } from "./PairPi";
import { useHouseholdPaper } from "./paper";
import { PiNetworkDialog } from "./PiNetwork";
import { ownBeforePairing, rememberCertificate, rememberRunning, reportedCertificate, runningPairing } from "./reported";
import { usePairedPrinters } from "./usePairedPrinters";
import { PrinterCard, type ProbeState } from "./PrinterCard";
import { PrinterDialog } from "./PrinterDialog";
import styles from "./PrintersPage.module.css";
import { usePrinting } from "./usePrinting";

/** Ergebnis einer Abfrage, zusammen mit dem Stand des Druckers, für den es galt. */
interface ProbeEntry {
  state: ProbeState;
  /** `Printer.updated_at` beim Abfragen: Ändern sich die Angaben, gilt das Ergebnis nicht mehr. */
  version: string;
}

/** Wert der Auswahl für „kein eigener Drucker" bzw. „kein Standarddrucker". */
const NONE = "";

type DialogState =
  | { kind: "create" }
  | { kind: "edit"; printer_id: string }
  | { kind: "delete"; printer_id: string }
  /** Einen Raspberry Pi koppeln; mit `printer_id` einen vorhandenen direkten Drucker übernehmen. */
  | { kind: "pair"; printer_id: string | null }
  /**
   * Seit 0.8.0: das WLAN eines Pi. Der Drucker und was der Pi eben gemeldet hat stehen hier so, wie sie beim Öffnen
   * waren: Ein Abgleich lässt das Ergebnis der Karte verfallen (`probeOf`), der Dialog mit dem Passwort bleibt.
   */
  | { kind: "network"; printer: Printer; network: ServiceNetwork; url: string | null; certificate: ServiceHealth["certificate"] }
  | null;

/**
 * „Raspberry Pi koppeln" auf der Druckerseite: neu anlegen oder einen vorhandenen direkten Drucker
 * übernehmen (neu koppeln, etwa vor Ablauf seines Zertifikats). Schließen bricht eine hier begonnene Kopplung ab,
 * solange sie wartet. Richtet sich der Pi schon ein, läuft sie weiter, und das nächste Öffnen zeigt sie wieder.
 * Wer die Seite verlässt, findet auch eine wartende wieder (`runningPairing`): Ein neuer Code bräche sie ab.
 * „Neu koppeln“ an einem anderen Drucker beginnt trotzdem mit diesem. `onPaired`: Der Pi ist gekoppelt (sein
 * Zertifikat ist neu).
 */
function PairPiDialog({
  printers,
  initialPrinterId,
  onClose,
  onPaired,
}: {
  printers: readonly Printer[];
  initialPrinterId: string | null;
  onClose: () => void;
  onPaired: () => void;
}) {
  const core = useCore();
  const direct = printers.filter((printer) => printer.connection === "direct");
  // Schon vor dem Öffnen begonnen, etwa im Assistenten: Ihr Befehl kann kopiert sein, also gilt sie weiter.
  const [resumed] = useState(() => runningPairing(initialPrinterId));
  const [pairing, setPairing] = useState(resumed);
  const [chosen, setChosen] = useState(initialPrinterId ?? NONE);
  const started = pairing !== null && pairing.state !== "expired" && pairing.state !== "cancelled";
  // Ihr Drucker steht hier nur, solange sie gilt: Bliebe er danach gewählt, übernähme ihn der nächste Code.
  const printerId = started && pairing.id === resumed?.id ? (resumed.printer_id ?? NONE) : chosen;

  // Laufend, nicht erst beim Schließen: Die Seite kann auch unter dem offenen Dialog wechseln.
  // Ohne eigene Kopplung bleibt die eines anderen Druckers gemerkt; erst ein neuer Code bricht sie ab.
  useEffect(() => {
    if (pairing !== null) {
      rememberRunning(pairing);
    }
  }, [pairing]);

  function close() {
    // Nur eine wartende: Hält der Pi beim Einrichten an einem eigenen Zertifikat an, koppelt ihn erst ein zweiter
    // Lauf desselben Befehls. Bleibt der aus, läuft der Code von selbst ab.
    if (pairing?.state === "waiting") {
      // Seit der letzten Nachfrage kann er begonnen haben: Dann läuft sie weiter.
      const { id, code, command } = pairing;
      rememberRunning(null);
      core.printers
        .pairing(id)
        .then((next) => {
          if (next.state === "waiting" && id !== resumed?.id) {
            return core.printers.cancelPairing(id);
          }
          if (next.state === "installing") {
            rememberRunning({ ...next, code, command });
          }
          return undefined;
        })
        .catch(() => undefined);
    }
    onClose();
  }

  return (
    <Dialog
      open
      onClose={close}
      title="Raspberry Pi koppeln"
      size="md"
      footer={<Button onClick={close}>{pairing?.state === "paired" ? "Fertig" : "Schließen"}</Button>}
    >
      <div className={styles.pairDialog}>
        {direct.length > 0 ? (
          <Select
            label="Drucker"
            value={printerId}
            onChange={setChosen}
            disabled={started}
            hint="Ein übernommener Drucker behält Namen und Zuordnung; nur die Verbindung zum Pi ist neu."
            options={[{ value: NONE, label: "Neuen Drucker anlegen" }, ...direct.map((printer) => ({ value: printer.id, label: `Vorhandenen Drucker übernehmen: ${printer.name}` }))]}
          />
        ) : null}
        <PairPi pairing={pairing} onPairing={setPairing} printerId={printerId === NONE ? null : printerId} sdCard={printerId === NONE} onPaired={onPaired} />
      </div>
    </Dialog>
  );
}

function scrollTo(id: string) {
  const element = document.getElementById(id);
  // Nicht jede Umgebung kann scrollen (Tests): Dann bleibt die Ansicht, wo sie ist.
  if (element && typeof element.scrollIntoView === "function") {
    element.scrollIntoView({ block: "start" });
  }
}

/**
 * Drucker und Etiketten: die Drucker des Haushalts mit ihrem Zustand, die Zuordnung
 * (Standarddrucker und Drucker je Zone) und die Etiketten.
 */
export function PrintersPage() {
  const core = useCore();
  const toast = useToast();
  const printing = usePrinting();
  const actions = useLabelActions();
  const now = useNow();
  const paired = usePairedPrinters();
  const paper = useHouseholdPaper();
  const contacts = useLive(core.printers.contacts);
  const [dialog, setDialog] = useState<DialogState>(null);
  const [serial, setSerial] = useState(0);
  const [probes, setProbes] = useState<ReadonlyMap<string, ProbeEntry>>(new Map());
  const [fresh, setFresh] = useState<string | null>(null);

  // Wer die Seite öffnet, will wissen, wie es jetzt steht: leise nachfragen, ohne Frage des Browsers.
  useEffect(() => {
    void core.printers.refresh();
  }, [core]);

  // Nach dem Löschen ist die Schaltfläche, die den Dialog geöffnet hat, mit dem Drucker verschwunden:
  // Der Fokus geht an „Drucker hinzufügen", statt verloren zu gehen. Die Schaltfläche steht im Kopf
  // oder, ohne Drucker, im leeren Zustand; wechselt sie den Platz, zieht der Fokus mit.
  const addRef = useRef<HTMLButtonElement>(null);
  const [removed, setRemoved] = useState(0);
  const none = printing.ready && printing.printers.length === 0;
  useEffect(() => {
    const active = document.activeElement;
    if (removed > 0 && (active === null || active === document.body)) {
      addRef.current?.focus();
    }
  }, [removed, none]);

  // Eben angelegt: Der nächste Schritt ist „Verbindung prüfen" an der neuen Karte. Dorthin gehen
  // Blick und Fokus, statt zurück zu „Drucker hinzufügen" (die Karte steht oft weiter unten).
  const focusedFresh = useRef<string | null>(null);
  const printerCount = printing.printers.length;
  useEffect(() => {
    if (fresh === null || focusedFresh.current === fresh) {
      return;
    }
    const button = document.querySelector<HTMLElement>(`[data-printer="${fresh}"] [data-probe]`);
    if (!button) {
      return; // Die Karte ist noch nicht da: beim nächsten Zeichnen.
    }
    focusedFresh.current = fresh;
    const card = button.closest("li");
    if (card && typeof card.scrollIntoView === "function") {
      card.scrollIntoView({ block: "center" });
    }
    button.focus({ preventScroll: true });
  }, [fresh, printerCount]);

  if (!printing.ready) {
    return (
      <Page title="Drucker">
        <PageLoading label="Drucker werden geladen …" />
      </Page>
    );
  }

  const { printers, zones, settings, data } = printing;
  // Zertifikate der Pi, die bald ablaufen: wie der Pi es beim Prüfen gemeldet hat (seit 0.8.0, auch
  // ein eigenes), sonst wie der Server die Kopplung kennt (`SetupStatus.paired_printers`). Nach dem
  // Koppeln gilt wieder die Kopplung, bis zum nächsten Prüfen; nur ein eigenes bleibt, als unbestätigt
  // („ersetzen“ beim Koppeln sieht die App nicht). Hier gekoppelt, vergisst PairPi das Gemeldete oder
  // markiert es; anderswo gekoppelt, erkennt reported.ts es am neuen Ablauf der Kopplung.
  const expiring = printers.flatMap((printer) => {
    if (printer.connection !== "direct") {
      return [];
    }
    const entry = paired.paired.find((candidate) => candidate.printer_id === printer.id);
    const reported = reportedCertificate(printer.id, entry?.not_after);
    const notAfter = certificateExpiry(reported, entry?.not_after);
    const days = piCertificateWarning(notAfter, now);
    const own = reported?.origin === "own";
    // Erst nach `reportedCertificate` mit der Kopplung: Das markiert ein eigenes, wenn sie neu ist.
    const beforePairing = own && ownBeforePairing(printer.id);
    return days !== null && notAfter !== null ? [{ printer, days, notAfter, own, beforePairing, hostname: entry?.hostname ?? null }] : [];
  });
  const multiZone = zones.length > 1;
  const byId = (id: string) => printers.find((printer) => printer.id === id);
  const editing = dialog?.kind === "edit" ? byId(dialog.printer_id) : undefined;
  const deleting = dialog?.kind === "delete" ? byId(dialog.printer_id) : undefined;
  const defaultPrinter = settings?.default_printer_id ? byId(settings.default_printer_id) : undefined;

  function open(next: DialogState) {
    setDialog(next);
    setSerial((current) => current + 1);
  }
  const close = () => setDialog(null);

  function report(error: unknown) {
    toast.show({ message: errorText(error), tone: "danger" });
  }

  function setProbe(printer: Printer, state: ProbeState) {
    setProbes((current) => new Map(current).set(printer.id, { state, version: printer.updated_at }));
  }

  /** Das Ergebnis der letzten Abfrage, solange die Angaben zum Drucker seither dieselben sind. */
  function probeOf(printer: Printer): ProbeState | undefined {
    const entry = probes.get(printer.id);
    return entry && (entry.version === printer.updated_at || entry.state.status === "busy") ? entry.state : undefined;
  }

  function openNetwork(printer: Printer) {
    const state = probeOf(printer);
    if (state?.status === "done" && state.probe.health?.network) {
      open({ kind: "network", printer, network: state.probe.health.network, url: state.probe.url, certificate: state.probe.health.certificate });
    }
  }

  /** Seit 0.8.0: Der Pi hat auf „WLAN des Pi" geantwortet. Die Karte zeigt seinen Stand danach. */
  function networkChanged(printer: Printer, network: ServiceNetwork) {
    setProbes((current) => {
      const entry = current.get(printer.id);
      if (entry?.state.status !== "done" || !entry.state.probe.health) {
        return current;
      }
      const probe = { ...entry.state.probe, health: { ...entry.state.probe.health, network } };
      return new Map(current).set(printer.id, { ...entry, state: { ...entry.state, probe } });
    });
  }

  /**
   * Fragt den Druckdienst jetzt ab. Nur auf eine Handlung des Anwenders hin: Der Browser darf dabei nach dem lokalen Netzwerk fragen.
   * „Verbindung prüfen" behält dabei den Fokus (`busy` sperrt nur über aria-disabled).
   */
  async function probe(printer: Printer) {
    setProbe(printer, { status: "busy" });
    // Die Kopplung, unter der der Pi gleich meldet: Nennt der Server später eine andere, gilt das Gemeldete nicht mehr.
    const pairedNow = paired.paired.find((entry) => entry.printer_id === printer.id)?.not_after ?? null;
    try {
      const result = await core.printers.probe(printer.id);
      rememberCertificate(printer.id, result.health, pairedNow);
      setProbe(printer, { status: "done", probe: result, contact: core.printers.contacts.get()?.find((entry) => entry.printer_id === printer.id) });
    } catch (error) {
      setProbe(printer, { status: "failed", message: errorText(error, { not_found: "Diesen Drucker gibt es nicht mehr." }) });
    }
  }

  async function remove(printer: Printer) {
    await core.printers.remove(printer.id);
    toast.show({ message: `Drucker „${printer.name}“ gelöscht` });
    close();
    setRemoved((current) => current + 1);
  }

  const printerOptions = printers.map((printer) => ({ value: printer.id, label: printer.name }));
  const removal = deleting ? describeRemoval(deleting, zones, data, printing.waiting, multiZone) : { duties: [], labels: [] };

  return (
    <Page
      title="Drucker"
      description="Etikettendrucker des Haushalts: im Heimnetz am Server oder am Raspberry Pi im Keller."
      actions={
        printers.length > 0 ? (
          <>
            <Button icon={<CpuIcon />} onClick={() => open({ kind: "pair", printer_id: null })}>
              Raspberry Pi koppeln
            </Button>
            <Button ref={addRef} variant="primary" icon={<PlusIcon />} onClick={() => open({ kind: "create" })}>
              Drucker hinzufügen
            </Button>
          </>
        ) : undefined
      }
    >
      {expiring.map(({ printer, days, notAfter, own, beforePairing, hostname }) => (
        <Notice
          key={printer.id}
          tone="warn"
          icon={<WarningIcon />}
          title={certificateWarningTitle(printer.name, days, notAfter)}
          action={
            own ? undefined : (
              <Button size="sm" onClick={() => open({ kind: "pair", printer_id: printer.id })}>
                Neu koppeln
              </Button>
            )
          }
        >
          {/* Neu koppeln stellt nur ein Zertifikat von Stowly aus; ein eigenes lässt es stehen (seit 0.8.0). */}
          Danach erreicht die App {hostname ? `den Pi ${hostname}` : "den Pi"} nicht mehr über HTTPS.{" "}
          {own ? OWN_CERTIFICATE_RENEWAL : "Neu koppeln stellt ein neues Zertifikat aus; der Drucker bleibt, wie er ist."}
          {/* Das eigene Datum bleibt: „behalten“ ist der häufigere Weg als „ersetzen“. */}
          {beforePairing ? ` ${OWN_CERTIFICATE_BEFORE_PAIRING}` : null}
        </Notice>
      ))}
      {printers.length === 0 ? (
        <EmptyState
          icon={<PrinterIcon size={26} />}
          title="Noch kein Drucker eingerichtet"
          actions={
            <>
              <Button variant="primary" icon={<CpuIcon />} onClick={() => open({ kind: "pair", printer_id: null })}>
                Raspberry Pi koppeln
              </Button>
              <Button ref={addRef} icon={<PlusIcon />} onClick={() => open({ kind: "create" })}>
                Drucker hinzufügen
              </Button>
            </>
          }
        >
          Mit einem Etikettendrucker bekommt jede Packung beim Einlagern ein Etikett mit ihrer ID als Klartext und QR-Code; ein Scan bucht sie später wieder aus. Ohne Drucker fordert Stowly
          keine Etiketten an: Die ID lässt sich dann von Hand auf die Packung schreiben.
        </EmptyState>
      ) : (
        <>
          <ul className={styles.printers} aria-label="Drucker">
            {printers.map((printer) => {
              const duties = printerDuties(printer, zones, settings);
              return (
                <PrinterCard
                  key={printer.id}
                  printer={printer}
                  health={describeHealth(printing.status.get(printer.id), printer, now)}
                  seen={printing.status.get(printer.id)}
                  contact={contacts?.find((entry) => entry.printer_id === printer.id)}
                  paper={paper}
                  paired={paired.paired.find((entry) => entry.printer_id === printer.id)}
                  now={now}
                  isDefault={duties.isDefault}
                  zones={duties.zones}
                  multiZone={multiZone}
                  probe={probeOf(printer)}
                  fresh={fresh === printer.id}
                  pendingOwn={pendingFor(printing, printer)}
                  handoffBusy={actions.busy === `handoff:${printer.id}`}
                  onProbe={() => void probe(printer)}
                  onEdit={() => open({ kind: "edit", printer_id: printer.id })}
                  onDelete={() => open({ kind: "delete", printer_id: printer.id })}
                  onHandoff={(target) => void actions.handoff(target)}
                  onRepair={printer.connection === "direct" ? () => open({ kind: "pair", printer_id: printer.id }) : undefined}
                  onNetwork={printer.connection === "direct" ? () => openNetwork(printer) : undefined}
                />
              );
            })}
          </ul>

          <Section
            id="zuordnung"
            title="Zuordnung"
            description={
              multiZone
                ? "Welcher Drucker die Etiketten druckt: der Drucker der Zone, in der die Packung liegt, sonst der Standarddrucker. Gilt für alle Geräte des Haushalts."
                : "Welcher Drucker die Etiketten druckt. Gilt für alle Geräte des Haushalts."
            }
          >
            <List>
              <ListRow label="Standarddrucker" hint={multiZone ? "Für Zonen ohne eigenen Drucker." : "Druckt alle Etiketten."}>
                <Select
                  className={styles.assign}
                  label="Standarddrucker"
                  hideLabel
                  value={defaultPrinter?.id ?? NONE}
                  onChange={(value) => void core.settings.update({ default_printer_id: value === NONE ? null : value }).catch(report)}
                  options={[{ value: NONE, label: "Kein Standarddrucker" }, ...printerOptions]}
                />
              </ListRow>
              {multiZone
                ? zones.map((zone) => {
                    const own = zone.printer_id ? byId(zone.printer_id) : undefined;
                    const effective = printerForZone(zone.id, data);
                    return (
                      <ListRow
                        key={zone.id}
                        label={<ZoneLabel zone={zone} truncate={false} />}
                        hint={
                          effective ? (
                            <>
                              Druckt auf: <strong className={styles.strong}>{effective.name}</strong>
                              {own ? "" : " (Standarddrucker)"}
                            </>
                          ) : (
                            <span className={styles.warn}>Kein Drucker: Etiketten für diese Zone bleiben ausstehend.</span>
                          )
                        }
                      >
                        <Select
                          className={styles.assign}
                          label={`Drucker für ${zone.name}`}
                          hideLabel
                          value={own?.id ?? NONE}
                          onChange={(value) => void core.zones.update(zone.id, { printer_id: value === NONE ? null : value }).catch(report)}
                          options={[{ value: NONE, label: defaultPrinter ? `Standarddrucker (${defaultPrinter.name})` : "Kein eigener Drucker" }, ...printerOptions]}
                        />
                      </ListRow>
                    );
                  })
                : null}
            </List>
            {!defaultPrinter && (!multiZone || zones.some((zone) => !printerForZone(zone.id, data))) ? (
              <p className={styles.small}>Ohne Standarddrucker bleiben Etiketten ausstehend, sobald ihre Zone keinen eigenen Drucker hat.</p>
            ) : null}
          </Section>
        </>
      )}

      {printers.length > 0 || printing.jobs.length > 0 ? (
        <Labels
          printing={printing}
          actions={actions}
          now={now}
          schema={paper?.schema}
          onAssign={() => scrollTo("zuordnung")}
          design={
            <List>
              <ListLink
                to={ROUTES.labels}
                icon={<LabelsIcon size={20} />}
                label="Etiketten gestalten"
                hint="Papier für alle Drucker, Inhalt und Größe der Packungs- und Zonen-Etiketten."
                value={paper?.name ? `Papier: ${paper.name}` : undefined}
              />
            </List>
          }
        />
      ) : null}

      {dialog?.kind === "create" ? <PrinterDialog key={serial} onClose={close} onCreated={(created) => setFresh(created.id)} /> : null}
      {editing ? <PrinterDialog key={serial} printer={editing} onClose={close} /> : null}
      {dialog?.kind === "pair" ? (
        <PairPiDialog
          key={serial}
          printers={printers}
          initialPrinterId={dialog.printer_id}
          onClose={close}
          onPaired={paired.reload}
        />
      ) : null}
      {dialog?.kind === "network" ? (
        <PiNetworkDialog
          key={serial}
          printer={dialog.printer}
          network={dialog.network}
          url={dialog.url}
          certificate={dialog.certificate}
          onClose={close}
          onDone={(network) => networkChanged(dialog.printer, network)}
          onRepair={() => open({ kind: "pair", printer_id: dialog.printer.id })}
        />
      ) : null}
      <ConfirmDialog
        open={deleting !== undefined}
        onClose={close}
        title={`Drucker „${deleting?.name ?? ""}“ löschen?`}
        confirmLabel="Drucker löschen"
        tone="danger"
        onConfirm={() => (deleting ? remove(deleting) : undefined)}
        errorText={(error) => errorText(error, { not_found: "Diesen Drucker gibt es nicht mehr." })}
      >
        {/* Wofür er zuständig ist und wer danach druckt; wohin die ausstehenden Etiketten gehen. */}
        <p>{removal.duties.join(" ")}</p>
        <p>{removal.labels.join(" ")}</p>
      </ConfirmDialog>
    </Page>
  );
}
