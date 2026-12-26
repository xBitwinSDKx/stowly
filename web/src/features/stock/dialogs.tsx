import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { useCore, type RemovalReason } from "@/contract";
import { useFeatures } from "@/app/features";
import { CONTENT_ID, refocusContent } from "@/app/focus";
import { errorText } from "@/ui";
import { useToast } from "@/ui/base";

import { LabelsDialog } from "./LabelsDialog";
import type { ProductGroup } from "./model";
import { PackagesDialog } from "./PackagesDialog";
import { ProductDialog } from "./ProductDialog";
import { ProductMenu } from "./ProductMenu";
import { RemoveDialog } from "./RemoveDialog";
import { removePackages, type RemovalContext, type RemovalVerb } from "./removal";
import { StoreDialog } from "./StoreDialog";
import type { StockData } from "./useStock";

/**
 * Seit 0.8.0: So lange (Millisekunden) nach einem Entnehmen mit einem Tipp, ebenso lange, nachdem ein Blatt
 * der Ansicht zugegangen ist, und nach einem Tipp außerhalb des Inhalts (etwa auf eine Meldung) öffnet ein
 * weiterer Tipp das Blatt „Welche?“, statt gleich zu entnehmen. Nach dem Entnehmen ist die Zeile fort, und an
 * ihrer Stelle steht die nächste; nach einem Blatt oder einer Meldung liegt frei, was darunter war, und nach
 * einem Blatt ist der Fokus zurück an dem Knopf, der es geöffnet hat. Seit 0.9.0 auch, nachdem das Menü „⋯“
 * aufgegangen ist: Es schiebt sich unter den Finger. Der zweite Tipp eines Doppeltipps oder ein zweites Enter
 * nähme sonst eine Packung ungefragt mit.
 */
export const SETTLE_MS = 500;

/** Was sich rund um den Bestand in einem Dialog erledigen lässt. */
export type StockDialogRequest =
  /** Produkt bearbeiten: Name, Marke, Packungsgröße, Vorlaufzeit, Barcodes. */
  | { kind: "product"; product_id: string }
  /** MHD und Zone einer Charge oder einzelner Packungen ändern. */
  | { kind: "packages"; package_ids: readonly string[] }
  /**
   * Entnehmen oder löschen, seit 0.8.0 ohne Frage nach dem Grund: Eine einzelne Packung geht sofort,
   * bei mehreren fragt das Blatt „Welche?“ (Vorauswahl `selection`), gleich nach einem Tipp, einem Blatt
   * oder einer Meldung auch bei einer (`SETTLE_MS`). `verb` ist der gedrückte Knopf. Ohne `reason` setzt
   * die App den Grund je Packung selbst (`removalReason`).
   */
  | { kind: "remove"; package_ids: readonly string[]; verb: RemovalVerb; selection?: "all" | "none"; reason?: RemovalReason }
  /** Von Hand einlagern. */
  | { kind: "store"; product_id?: string; zone_id?: string | null }
  /** Nachdruck: für eine oder mehrere Packungen ein neues Etikett anfordern. */
  | { kind: "labels"; package_ids: readonly string[] }
  /** Das Menü „⋯“ einer Zeile am Handy: alles, was sich mit dem Produkt tun lässt. `group`: beim Öffnen; `current`: was die Zeile jetzt zeigt. */
  | { kind: "menu"; group: ProductGroup; current: () => ProductGroup; detailsOpen: boolean; onDetails: () => void };

export interface StockDialogs {
  open: (request: StockDialogRequest) => void;
  /**
   * Seit 0.9.0: für einen Tipp, der die Ansicht ohne Dialog verschiebt („Nicht betroffen“ bei einem Rückruf). Danach
   * gilt dieselbe Frist wie nach dem Entnehmen (`SETTLE_MS`), und in der Frist tut er nichts: Der zweite Tipp eines
   * Doppeltipps blendete sonst den nächsten Hinweis ungesehen aus.
   */
  guard: (action: () => Promise<void>) => void;
  /** Der gerade offene Dialog; gehört einmal in die Ansicht. */
  element: ReactNode;
}

/**
 * Die Dialoge des Bestands für eine Ansicht (Bestand, Warnungen), samt Nachdruck der Etiketten:
 *
 *   const dialogs = useStockDialogs(stock);
 *   <Button onClick={() => dialogs.open({ kind: "store" })}>…</Button>
 *   {dialogs.element}
 *
 * Ein Dialog wird nur gerendert, solange er offen ist: Seine Eingaben beginnen jedes Mal frisch.
 *
 * Entnehmen (seit 0.8.0): Steht nur eine Packung zur Wahl, ist sie mit dem Tipp weg, ohne Dialog
 * (`removePackages`). Verschwindet danach die Zeile samt dem Knopf, der den Fokus hatte, geht er an
 * den Inhalt der Ansicht (`refocusContent`), nach dem Blatt „Welche?“ ebenso. Ein Tipp auf eine andere
 * Packung, solange das Entnehmen läuft oder bis `SETTLE_MS` danach, öffnet das Blatt: Bis dahin ist
 * womöglich die nächste Zeile oder Charge an die Stelle des Knopfs gerückt. Ebenso bis `SETTLE_MS`,
 * nachdem ein Blatt zugegangen ist: Der zweite Tipp eines Doppeltipps auf „2 löschen“ oder „Speichern“
 * träfe sonst, was darunter liegt, und ein zweites Enter den Knopf, an den der Fokus zurückgeht. Ebenso nach
 * einem Tipp außerhalb des Inhalts der Ansicht: Eine Meldung geht mit dem Tipp auf ✕, „Rückgängig“ oder
 * „Auf die Einkaufsliste“ zu, und am Handy liegt sie über den Knöpfen der Liste.
 */
export function useStockDialogs(stock: StockData): StockDialogs {
  const core = useCore();
  const toast = useToast();
  const { shopping } = useFeatures();
  const [request, setRequest] = useState<StockDialogRequest | null>(null);
  const [serial, setSerial] = useState(0);
  /** Wie oft das Blatt „Welche?“ nach dem Entnehmen zuging. */
  const [removals, setRemovals] = useState(0);
  // Der Tipp braucht den jüngsten Bestand; `open` bleibt trotzdem dieselbe Funktion, damit die
  // Zeilen der Liste nicht neu gezeichnet werden.
  const removal = useRef<RemovalContext>({ core, toast, entries: stock.entries, shopping });
  useEffect(() => {
    removal.current = { core, toast, entries: stock.entries, shopping };
  });
  /** Packungen, die gerade mit einem Tipp entnommen werden: Ein zweiter Tipp darauf tut nichts. */
  const removing = useRef(new Set<string>());
  /** Bis dahin (`performance.now()`) entnimmt ein Tipp nicht gleich, sondern öffnet das Blatt (`SETTLE_MS`). */
  const settleUntil = useRef(0);

  // Ein Tipp außerhalb des Inhalts (Meldung am unteren Rand, Rahmen) legt womöglich frei, was darunter lag:
  // Auch dann beginnt die Frist. Die Capture-Phase sieht den Tipp, bevor die Meldung zugeht.
  useEffect(() => {
    const note = (event: MouseEvent) => {
      const content = document.getElementById(CONTENT_ID);
      if (event.target instanceof Node && content !== null && !content.contains(event.target)) {
        settleUntil.current = performance.now() + SETTLE_MS;
      }
    };
    document.addEventListener("click", note, true);
    return () => document.removeEventListener("click", note, true);
  }, []);

  // Geht ein Blatt zu, beginnt die Frist, gleich ob es entnommen, gespeichert oder nichts getan hat.
  const close = useCallback(() => {
    settleUntil.current = performance.now() + SETTLE_MS;
    setRequest(null);
  }, []);
  const closeRemoved = useCallback(() => {
    close();
    setRemovals((count) => count + 1);
  }, [close]);
  const open = useCallback((next: StockDialogRequest) => {
    if (next.kind === "remove") {
      const context = removal.current;
      const present = new Set(context.entries.map((entry) => entry.pkg.id));
      const ids = next.package_ids.filter((id) => present.has(id));
      const [only] = ids;
      if (ids.length === 1 && only !== undefined) {
        if (removing.current.has(only)) {
          return;
        }
        // Läuft noch ein Entnehmen mit einem Tipp, ist es eben erst fertig oder ein Blatt eben erst zu, kann
        // der Tipp etwas anderem gegolten haben: der Zeile, die an die Stelle der verschwundenen gerückt ist,
        // oder dem Blatt (Doppeltipp, zweites Enter). Dann fragt das Blatt.
        if (removing.current.size === 0 && performance.now() >= settleUntil.current) {
          // Kam der Tipp aus dem Menü „⋯“, geht es zu; offen war sonst nichts.
          setRequest(null);
          removing.current.add(only);
          void removePackages(context, ids, next.verb, next.reason)
            .catch((caught: unknown) => {
              context.toast.show({ message: errorText(caught, { not_found: "Diese Packung gibt es nicht mehr." }), tone: "danger" });
            })
            .finally(() => {
              removing.current.delete(only);
              // Erst mit dem Ende des Entnehmens rückt die nächste Zeile nach: Ab hier zählt die Frist.
              settleUntil.current = performance.now() + SETTLE_MS;
              refocusContent();
            });
          return;
        }
      }
    }
    if (next.kind === "menu") {
      // Der zweite Tipp eines Doppeltipps auf „⋯“ träfe sonst womöglich „Löschen“ im Menü.
      settleUntil.current = performance.now() + SETTLE_MS;
    }
    setRequest(next);
    setSerial((current) => current + 1);
  }, []);
  const guard = useCallback((action: () => Promise<void>) => {
    if (performance.now() < settleUntil.current) {
      return;
    }
    settleUntil.current = Number.POSITIVE_INFINITY;
    void action().finally(() => {
      settleUntil.current = performance.now() + SETTLE_MS;
      refocusContent();
    });
  }, []);

  // Erst nach dem Zeichnen: Dann ist das Blatt fort und hat den Fokus zurückgegeben, wenn es den
  // Knopf noch gibt, der es geöffnet hat.
  useEffect(() => {
    if (removals > 0) {
      refocusContent();
    }
  }, [removals]);

  let element: ReactNode = null;
  if (request?.kind === "product") {
    element = <ProductDialog key={serial} stock={stock} productId={request.product_id} onClose={close} />;
  } else if (request?.kind === "packages") {
    element = <PackagesDialog key={serial} stock={stock} packageIds={request.package_ids} onClose={close} />;
  } else if (request?.kind === "remove") {
    element = (
      <RemoveDialog
        key={serial}
        stock={stock}
        packageIds={request.package_ids}
        initialSelection={request.selection}
        verb={request.verb}
        reason={request.reason}
        onClose={close}
        onRemoved={closeRemoved}
      />
    );
  } else if (request?.kind === "store") {
    element = <StoreDialog key={serial} stock={stock} productId={request.product_id} zoneId={request.zone_id} onClose={close} />;
  } else if (request?.kind === "labels") {
    element = <LabelsDialog key={serial} stock={stock} packageIds={request.package_ids} onClose={close} />;
  } else if (request?.kind === "menu") {
    element = <ProductMenu key={serial} group={request.group} current={request.current} detailsOpen={request.detailsOpen} onDetails={request.onDetails} onOpen={open} onClose={close} />;
  }

  return { open, guard, element };
}
