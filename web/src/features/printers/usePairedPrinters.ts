import { useCallback, useEffect, useRef, useState } from "react";

import { useCore, useLive, type PairedPrinter } from "@/contract";

/**
 * Die gekoppelten Pi des Haushalts mit dem Ablauf ihrer Zertifikate (`SetupStatus.paired_printers`,
 * vom Server; jedes Gerät sieht so dieselbe Warnung). Geladen wird nur mit Verbindung zum Server
 * und noch einmal, sobald er wieder erreichbar ist oder sich ein direkter Drucker geändert hat: So
 * kommt jede Kopplung an, auch eine auf einem anderen Gerät oder eine, die erst fertig wird, wenn der
 * Dialog schon zu ist. Ohne Server bleibt es beim zuletzt geladenen Stand (anfangs keiner), ohne
 * Fehlermeldung. `reload` fragt neu, sobald der Dialog die Kopplung sieht; der Drucker kommt erst mit
 * dem Abgleich.
 */
export function usePairedPrinters(): { paired: readonly PairedPrinter[]; reload: () => void } {
  const core = useCore();
  const online = useLive(core.sync.status)?.online === true;
  const printers = useLive(core.data.printers);
  const versions = printers
    ?.filter((printer) => printer.connection === "direct")
    .map((printer) => `${printer.id} ${printer.updated_at}`)
    .join();
  const [paired, setPaired] = useState<readonly PairedPrinter[]>([]);
  /** Nur die Antwort des jüngsten Aufrufs zählt. */
  const latest = useRef(0);

  const load = useCallback(() => {
    latest.current += 1;
    const call = latest.current;
    core.setup.load().then(
      (status) => {
        if (call === latest.current) {
          // Ein Server vor dieser Angabe lässt sie weg.
          setPaired(status.paired_printers ?? []);
        }
      },
      // Ohne Server, oder ein Server ohne Einrichtung: keine Warnung, kein Fehler.
      () => undefined,
    );
  }, [core]);

  useEffect(() => {
    if (online && versions !== undefined) {
      load();
    }
  }, [online, versions, load]);

  const reload = useCallback(() => {
    if (core.sync.status.get()?.online === true) {
      load();
    }
  }, [core, load]);
  return { paired, reload };
}
