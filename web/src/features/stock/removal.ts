/**
 * Entnehmen und Löschen ohne Frage nach dem Grund (seit 0.8.0; docs/plan-0.8.md, Teil 7).
 *
 * Gemeinsam für „Löschen“ an der Produktzeile, „Entnehmen“ unter „Details“ und „Entnehmen“ bei den
 * Warnungen, ob nach einem Tipp oder nach dem Blatt „Welche?“ (`RemoveDialog`). Den Grund setzt die
 * App je Packung selbst (`removalReason`); wer es genau will, ändert ihn in der Lösch-Historie, auch
 * auf „falsch erfasst“. Der Server bekommt weiter einen der drei Gründe.
 *
 * Danach bietet eine Meldung 8 Sekunden lang „Rückgängig“ an. War es die letzte Packung eines
 * Produkts ohne Mindestbestand, bietet eine zweite Meldung „Auf die Einkaufsliste“ an oder sagt, dass
 * es dort schon steht; das nur, solange die Einkaufsliste eingeschaltet ist.
 */
import { productTitle, type Core, type ExpiryState, type Product, type RemovalReason } from "@/contract";
import { addProductToShopping, openItemFor } from "@/features/shopping/actions";
import { errorText, packagesText } from "@/ui";
import type { ToastApi } from "@/ui/base";

import type { StockEntry } from "./model";

/** Welcher Knopf gedrückt wurde: „Löschen“ an der Produktzeile oder „Entnehmen“. */
export type RemovalVerb = "delete" | "take";

/** Die Wörter eines Knopfs: auf ihm selbst, im Blatt „Welche?“ und in der Meldung danach. */
export const REMOVAL_WORDS: Readonly<Record<RemovalVerb, { label: string; verb: string; done: string }>> = {
  delete: { label: "Löschen", verb: "löschen", done: "gelöscht" },
  take: { label: "Entnehmen", verb: "entnehmen", done: "entnommen" },
};

/** So lange bieten die Meldungen nach dem Entnehmen ihre Schaltfläche an. */
export const UNDO_MS = 8000;

/** Kennung der Meldung, die nach dem Entnehmen der letzten Packung die Einkaufsliste anbietet. */
const LAST_PACKAGE_TOAST = "stock-last-package";

/**
 * Der Grund, den die App beim Entnehmen selbst setzt: Abgelaufenes ist entsorgt, alles andere
 * verbraucht. Dieselbe Regel wählten bis 0.7 „Details“ und die Warnungen im Dialog vor.
 */
export function removalReason(state: ExpiryState): RemovalReason {
  return state === "expired" ? "discarded" : "consumed";
}

/** Ein Aufruf von `stock.remove`: diese Packungen mit diesem Grund. */
export interface RemovalStep {
  reason: RemovalReason;
  ids: string[];
}

/**
 * Die Packungen je Grund, verbraucht vor entsorgt. Was nicht mehr im Bestand ist, fehlt: Für eine
 * schon entnommene Packung änderte `stock.remove` nur den Grund.
 */
export function removalPlan(entries: readonly StockEntry[], ids: readonly string[]): RemovalStep[] {
  const wanted = new Set(ids);
  const consumed: string[] = [];
  const discarded: string[] = [];
  for (const entry of entries) {
    if (wanted.has(entry.pkg.id)) {
      (removalReason(entry.state) === "discarded" ? discarded : consumed).push(entry.pkg.id);
    }
  }
  const steps: RemovalStep[] = [
    { reason: "consumed", ids: consumed },
    { reason: "discarded", ids: discarded },
  ];
  return steps.filter((step) => step.ids.length > 0);
}

/**
 * Was die Meldung sagt, mit dem Wort des gedrückten Knopfs: „„Joghurt“ gelöscht“, „2 Packungen
 * „Joghurt“ entnommen“, bei mehreren Produkten „5 Packungen entnommen“.
 */
export function removalMessage(entries: readonly StockEntry[], ids: readonly string[], verb: RemovalVerb): string {
  const done = REMOVAL_WORDS[verb].done;
  const wanted = new Set(ids);
  const products = new Map<string, Product | undefined>();
  for (const entry of entries) {
    if (wanted.has(entry.pkg.id)) {
      products.set(entry.pkg.product_id, entry.product);
    }
  }
  const [only] = [...products.values()];
  if (products.size !== 1) {
    return `${packagesText(ids.length)} ${done}`;
  }
  const title = productTitle(only);
  return ids.length === 1 ? `„${title}“ ${done}` : `${packagesText(ids.length)} „${title}“ ${done}`;
}

/**
 * Das Produkt, dessen letzte Packungen gerade entnommen werden, falls es genau eines ist; sonst undefined.
 * Produkte mit Mindestbestand zählen nicht: Für sie legt der Server den Eintrag der Einkaufsliste
 * selbst an, und die Bestandsliste zeigt sie weiter mit „fehlt n“.
 */
export function emptiedProduct(entries: readonly StockEntry[], removing: readonly string[]): Product | undefined {
  const leaving = new Set(removing);
  const products = new Map<string, Product | undefined>();
  for (const entry of entries) {
    if (leaving.has(entry.pkg.id)) {
      products.set(entry.pkg.product_id, entry.product);
    }
  }
  const emptied = [...products].filter(([productId]) => !entries.some((entry) => entry.pkg.product_id === productId && !leaving.has(entry.pkg.id)));
  const [only] = emptied;
  if (emptied.length !== 1 || !only) {
    return undefined;
  }
  const product = only[1];
  return product && product.min_stock === null ? product : undefined;
}

/** Was `removePackages` braucht. */
export interface RemovalContext {
  core: Core;
  toast: ToastApi;
  /** Der Bestand vor dem Entnehmen: Er bestimmt die Gründe und ob es die letzte Packung ist. */
  entries: readonly StockEntry[];
  /** Ist die Einkaufsliste an (`useFeatures`)? Sonst bietet keine Meldung sie an. */
  shopping: boolean;
}

/** Nach der letzten Packung: dasselbe Angebot wie in der Chargen-Ansicht („Auf die Einkaufsliste“). */
function offerShopping(core: Core, toast: ToastApi, product: Product): void {
  const title = productTitle(product);
  toast.show(
    openItemFor(core.data.shoppingItems.get(), product.id)
      ? { id: LAST_PACKAGE_TOAST, message: `„${title}“ ist nicht mehr im Bestand und steht schon auf der Einkaufsliste.`, duration: UNDO_MS }
      : {
          id: LAST_PACKAGE_TOAST,
          message: `„${title}“ ist nicht mehr im Bestand.`,
          duration: UNDO_MS,
          action: { label: "Auf die Einkaufsliste", onAction: () => void addProductToShopping(core, toast, product) },
        },
  );
}

/**
 * Entnimmt Packungen, ohne nach dem Grund zu fragen: je Grund ein Aufruf (`removalPlan`), danach die
 * Meldung mit „Rückgängig“ für alle und nach der letzten Packung eines Produkts das Angebot der
 * Einkaufsliste. Auch „entsorgt“ bekommt es, denn das Produkt fehlt danach genauso.
 * @returns die entnommenen Packungen; leer, wenn keine davon mehr im Bestand war
 * @throws wenn ein Aufruf scheitert. Was bis dahin entnommen ist, meldet die Meldung trotzdem, samt „Rückgängig“.
 */
export async function removePackages({ core, toast, entries, shopping }: RemovalContext, ids: readonly string[], verb: RemovalVerb): Promise<string[]> {
  const plan = removalPlan(entries, ids);
  const emptied = shopping ? emptiedProduct(entries, plan.flatMap((step) => step.ids)) : undefined;
  const removed: string[] = [];
  let failure: { error: unknown } | null = null;
  for (const step of plan) {
    try {
      await core.stock.remove(step.ids, step.reason);
    } catch (error) {
      failure = { error };
      break;
    }
    removed.push(...step.ids);
  }
  if (removed.length > 0) {
    toast.show({
      message: removalMessage(entries, removed, verb),
      duration: UNDO_MS,
      action: {
        label: "Rückgängig",
        onAction: () => {
          // Mit den Packungen ist auch das Angebot der Einkaufsliste hinfällig.
          toast.dismiss(LAST_PACKAGE_TOAST);
          core.stock.restore(removed).catch((caught: unknown) => {
            toast.show({ message: `Rückgängig hat nicht geklappt. ${errorText(caught)}`, tone: "danger" });
          });
        },
      },
    });
  }
  if (failure !== null) {
    throw failure.error;
  }
  if (emptied) {
    offerShopping(core, toast, emptied);
  }
  return removed;
}
