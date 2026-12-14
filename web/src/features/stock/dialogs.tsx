import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { useCore } from "@/contract";
import { useFeatures } from "@/app/features";
import { refocusContent } from "@/app/focus";
import { errorText } from "@/ui";
import { useToast } from "@/ui/base";

import { LabelsDialog } from "./LabelsDialog";
import { PackagesDialog } from "./PackagesDialog";
import { ProductDialog } from "./ProductDialog";
import { RemoveDialog } from "./RemoveDialog";
import { removePackages, type RemovalContext, type RemovalVerb } from "./removal";
import { StoreDialog } from "./StoreDialog";
import type { StockData } from "./useStock";

/** Was sich rund um den Bestand in einem Dialog erledigen lässt. */
export type StockDialogRequest =
  /** Produkt bearbeiten: Name, Marke, Packungsgröße, Vorlaufzeit, Barcodes. */
  | { kind: "product"; product_id: string }
  /** MHD und Zone einer Charge oder einzelner Packungen ändern. */
  | { kind: "packages"; package_ids: readonly string[] }
  /**
   * Entnehmen oder löschen, seit 0.8.0 ohne Frage nach dem Grund: Eine einzelne Packung geht sofort,
   * bei mehreren fragt das Blatt „Welche?“ (Vorauswahl `selection`). `verb` ist der gedrückte Knopf.
   */
  | { kind: "remove"; package_ids: readonly string[]; verb: RemovalVerb; selection?: "all" | "none" }
  /** Von Hand einlagern. */
  | { kind: "store"; product_id?: string; zone_id?: string | null }
  /** Nachdruck: für eine oder mehrere Packungen ein neues Etikett anfordern. */
  | { kind: "labels"; package_ids: readonly string[] };

export interface StockDialogs {
  open: (request: StockDialogRequest) => void;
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
 * den Inhalt der Ansicht (`refocusContent`), nach dem Blatt „Welche?“ ebenso.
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

  const close = useCallback(() => setRequest(null), []);
  const closeRemoved = useCallback(() => {
    setRequest(null);
    setRemovals((count) => count + 1);
  }, []);
  const open = useCallback((next: StockDialogRequest) => {
    if (next.kind === "remove") {
      const context = removal.current;
      const present = new Set(context.entries.map((entry) => entry.pkg.id));
      const ids = next.package_ids.filter((id) => present.has(id));
      const [only] = ids;
      if (ids.length === 1 && only !== undefined) {
        if (!removing.current.has(only)) {
          removing.current.add(only);
          void removePackages(context, ids, next.verb)
            .catch((caught: unknown) => {
              context.toast.show({ message: errorText(caught, { not_found: "Diese Packung gibt es nicht mehr." }), tone: "danger" });
            })
            .finally(() => {
              removing.current.delete(only);
              refocusContent();
            });
        }
        return;
      }
    }
    setRequest(next);
    setSerial((current) => current + 1);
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
        onClose={close}
        onRemoved={closeRemoved}
      />
    );
  } else if (request?.kind === "store") {
    element = <StoreDialog key={serial} stock={stock} productId={request.product_id} zoneId={request.zone_id} onClose={close} />;
  } else if (request?.kind === "labels") {
    element = <LabelsDialog key={serial} stock={stock} packageIds={request.package_ids} onClose={close} />;
  }

  return { open, element };
}
