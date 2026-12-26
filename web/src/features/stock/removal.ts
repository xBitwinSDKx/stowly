/**
 * Entnehmen und Löschen ohne Frage nach dem Grund (seit 0.8.0; docs/plan-0.8.md, Teil 7).
 *
 * Gemeinsam für „Löschen“ an der Produktzeile, „Entnehmen“ unter „Details“ und „Entnehmen“ bei den
 * Warnungen, ob nach einem Tipp oder nach dem Blatt „Welche?“ (`RemoveDialog`). Den Grund setzt die
 * App je Packung selbst (`removalReason`); wer es genau will, ändert ihn in der Lösch-Historie, auch
 * auf „falsch erfasst“. Der Server bekommt weiter einen der drei Gründe. Seit 0.9.0 kann die Ansicht
 * den Grund vorgeben: Was wegen eines Rückrufs geht, ist entsorgt, auch wenn das MHD noch gut ist.
 *
 * Danach bietet eine Meldung 8 Sekunden lang „Rückgängig“ an. Entnahmen kurz hintereinander sammelt
 * sie, solange sie offen ist (`RemovalRun`): Sie zählt mit, bleibt ab der letzten Entnahme wieder
 * 8 Sekunden stehen, und „Rückgängig“ holt alle Packungen der Folge zurück. Ist sie zu (abgelaufen,
 * geschlossen, verdrängt), beginnt die nächste Entnahme eine neue Folge.
 *
 * War es die letzte Packung eines Produkts ohne Mindestbestand, bietet eine zweite Meldung „Auf die
 * Einkaufsliste“ an oder sagt, dass es dort schon steht; das nur, solange die Einkaufsliste
 * eingeschaltet ist. Dieses Angebot hat seine eigene Zeit (`ShoppingOffer`): Solange es offen ist,
 * nimmt es jedes weitere geleerte Produkt dazu, auch aus einer neuen Folge, und steht ab da wieder
 * 8 Sekunden. Es endet, wenn es abläuft, geschlossen oder verdrängt wird oder seine Aktion läuft.
 * „Rückgängig“ an der Meldung einer Folge nimmt nur die Produkte heraus, die diese Folge geleert hat.
 */
import { productTitle, type Core, type ExpiryState, type Product, type RemovalReason, type ShoppingItem } from "@/contract";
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

/**
 * So lange bieten die Meldungen nach dem Entnehmen ihre Schaltfläche an: „Rückgängig“ ab der letzten
 * Entnahme, das Angebot der Einkaufsliste ab dem zuletzt geleerten Produkt.
 */
export const UNDO_MS = 8000;

/** Kennung der Meldung mit „Rückgängig“: Eine weitere Entnahme der Folge ersetzt sie, statt eine zweite danebenzustellen. */
const REMOVED_TOAST = "stock-removed";

/**
 * Kennung der Meldung, die nach dem Entnehmen der letzten Packung die Einkaufsliste anbietet: Ein
 * weiteres geleertes Produkt ersetzt sie, statt eine zweite danebenzustellen.
 */
const LAST_PACKAGE_TOAST = "stock-last-package";

/** Kennung der Meldung, nachdem „Auf die Einkaufsliste“ mehrere Produkte auf einmal daraufgesetzt hat. */
const SHOPPING_TOAST = "stock-shopping";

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
 * @param reason gilt für alle; ohne Angabe entscheidet je Packung `removalReason`
 */
export function removalPlan(entries: readonly StockEntry[], ids: readonly string[], reason?: RemovalReason): RemovalStep[] {
  const wanted = new Set(ids);
  const byReason: Record<RemovalReason, string[]> = { consumed: [], discarded: [], mistake: [] };
  for (const entry of entries) {
    if (wanted.has(entry.pkg.id)) {
      byReason[reason ?? removalReason(entry.state)].push(entry.pkg.id);
    }
  }
  return (["consumed", "discarded", "mistake"] as const).map((each) => ({ reason: each, ids: byReason[each] })).filter((step) => step.ids.length > 0);
}

/** Die Titel der Produkte dieser Packungen, je Produkt einer. */
function productTitles(entries: readonly StockEntry[], ids: readonly string[]): Map<string, string> {
  const wanted = new Set(ids);
  const titles = new Map<string, string>();
  for (const entry of entries) {
    if (wanted.has(entry.pkg.id)) {
      titles.set(entry.pkg.product_id, productTitle(entry.product));
    }
  }
  return titles;
}

/** Der Satz der Meldung aus Zahl der Packungen und Titeln ihrer Produkte; den Titel nennt er nur bei einem Produkt. */
function removedText(count: number, titles: readonly string[], verb: RemovalVerb): string {
  const done = REMOVAL_WORDS[verb].done;
  const [only] = titles;
  if (titles.length !== 1 || only === undefined) {
    return `${packagesText(count)} ${done}`;
  }
  return count === 1 ? `„${only}“ ${done}` : `${packagesText(count)} „${only}“ ${done}`;
}

/**
 * Was die Meldung sagt, mit dem Wort des gedrückten Knopfs: „„Joghurt“ gelöscht“, „2 Packungen
 * „Joghurt“ entnommen“, bei mehreren Produkten „5 Packungen entnommen“.
 */
export function removalMessage(entries: readonly StockEntry[], ids: readonly string[], verb: RemovalVerb): string {
  return removedText(ids.length, [...productTitles(entries, ids).values()], verb);
}

/**
 * Die Produkte, deren letzte Packungen gerade entnommen werden, in der Reihenfolge des Bestands.
 * Produkte mit Mindestbestand zählen nicht: Für sie legt der Server den Eintrag der Einkaufsliste
 * selbst an, und die Bestandsliste zeigt sie weiter mit „fehlt n“.
 */
export function emptiedProducts(entries: readonly StockEntry[], removing: readonly string[]): Product[] {
  const leaving = new Set(removing);
  const remaining = new Set(entries.filter((entry) => !leaving.has(entry.pkg.id)).map((entry) => entry.pkg.product_id));
  const emptied = new Map<string, Product>();
  for (const entry of entries) {
    const product = entry.product;
    if (leaving.has(entry.pkg.id) && !remaining.has(entry.pkg.product_id) && product && product.min_stock === null) {
      emptied.set(product.id, product);
    }
  }
  return [...emptied.values()];
}

/** Die Titel in Anführungszeichen, aufgezählt: „A“ und „B“; „A“, „B“ und „C“. */
function titleList(titles: readonly string[]): string {
  const quoted = titles.map((title) => `„${title}“`);
  const last = quoted.pop() ?? "";
  return quoted.length === 0 ? last : `${quoted.join(", ")} und ${last}`;
}

function titlesOf(products: readonly Product[]): string[] {
  return products.map((product) => productTitle(product));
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

/**
 * Entnahmen, deren Meldung noch offen ist. Ohne sie bekäme jede Entnahme eine eigene Meldung.
 * `ToastProvider` zeigt nur die letzten drei: Drei schnelle Tipps verdrängten so das „Rückgängig“
 * der ersten nach gut zwei Sekunden, schon zwei das Angebot der Einkaufsliste.
 */
interface RemovalRun {
  core: Core;
  /** Alle Packungen der Folge: „Rückgängig“ holt sie zusammen zurück. */
  ids: Set<string>;
  /** Je Produkt der Folge sein Titel: Ist es nur eines, nennt die Meldung es. */
  titles: Map<string, string>;
  /**
   * Die Produkte, deren letzte Packung in der Folge ging (ohne Mindestbestand): Ihr „Rückgängig“ nimmt
   * genau sie aus dem Angebot der Einkaufsliste, nicht die einer früheren Folge.
   */
  emptied: Set<string>;
  /**
   * Bis dahin ist die Meldung offen: jede Entnahme `UNDO_MS` ab jetzt, wie der Zeitgeber der Meldung.
   * Gemessen mit `performance.now()`, das wie die Zeitgeber des Browsers nicht mit der Uhr springt.
   */
  until: number;
}

/**
 * Das Angebot der Einkaufsliste nach der letzten Packung. Es gehört zu keiner Folge: Schließt der
 * Anwender nur die Meldung mit „Rückgängig“ oder wird sie verdrängt, steht es weiter, und was die
 * nächste Folge leert, kommt dazu, statt das noch offene Angebot zu ersetzen.
 */
interface ShoppingOffer {
  core: Core;
  /** Die geleerten Produkte in der Reihenfolge, in der sie leer wurden. */
  products: Map<string, Product>;
  /** Bis dahin steht das Angebot: jedes weitere geleerte Produkt `UNDO_MS` ab jetzt, gemessen wie `RemovalRun.until`. */
  until: number;
}

/**
 * Die laufende Folge je Meldungsbereich, also für die ganze App: Die Meldung bleibt beim Wechsel der
 * Seite stehen, und eine Entnahme bei den Warnungen gehört dann zur selben Folge wie eine im Bestand.
 * Ohne Zeitgeber: Ob die Folge noch läuft, entscheidet die nächste Entnahme an der Uhr; dass ihre
 * Meldung vorher zuging, sagt deren `onDismiss` (`endRun`).
 */
const runs = new WeakMap<ToastApi, RemovalRun>();

/** Das Angebot je Meldungsbereich, ebenso ohne Zeitgeber: Uhr und `onDismiss` (`endOffer`) sagen, ob es offen ist. */
const offers = new WeakMap<ToastApi, ShoppingOffer>();

/** Die offene Folge; ist ihre Meldung abgelaufen, geschlossen, verdrängt oder mit „Rückgängig“ zurückgenommen, eine neue. */
function currentRun(core: Core, toast: ToastApi, now: number): RemovalRun {
  const run = runs.get(toast);
  if (run && run.core === core && now < run.until) {
    return run;
  }
  const fresh: RemovalRun = { core, ids: new Set(), titles: new Map(), emptied: new Set(), until: now };
  runs.set(toast, fresh);
  return fresh;
}

/** Beendet die Folge, falls sie noch die laufende ist: Die nächste Entnahme beginnt eine neue. */
function endRun(toast: ToastApi, run: RemovalRun): void {
  if (runs.get(toast) === run) {
    runs.delete(toast);
  }
}

/**
 * Das offene Angebot: gezeigt und noch nicht zu, also weder abgelaufen noch geschlossen, verdrängt oder
 * mit der Sitzung zu, seine Aktion nicht gewählt und nicht ganz mit „Rückgängig“ zurückgenommen.
 */
function openOffer(core: Core, toast: ToastApi, now: number): ShoppingOffer | undefined {
  const offer = offers.get(toast);
  return offer && offer.core === core && now < offer.until ? offer : undefined;
}

/** Das offene Angebot, sonst ein neues, leeres. */
function currentOffer(core: Core, toast: ToastApi, now: number): ShoppingOffer {
  const open = openOffer(core, toast, now);
  if (open) {
    return open;
  }
  const fresh: ShoppingOffer = { core, products: new Map(), until: now };
  offers.set(toast, fresh);
  return fresh;
}

/** Beendet das Angebot, falls es noch das offene ist: Ein später geleertes Produkt bekommt ein neues, ohne diese. */
function endOffer(toast: ToastApi, offer: ShoppingOffer): void {
  if (offers.get(toast) === offer) {
    offers.delete(toast);
  }
}

/**
 * Zeigt die Meldung mit „Rückgängig“ für die ganze Folge, unter ihrer festen Kennung: Der Zeitgeber
 * der Meldung beginnt damit von vorn. Das Wort ist das des zuletzt gedrückten Knopfs; „gelöscht“ und
 * „entnommen“ meinen dasselbe, und so passt die Meldung zu dem, was eben getippt wurde.
 */
function showRemoved(toast: ToastApi, run: RemovalRun, verb: RemovalVerb): void {
  toast.show({
    id: REMOVED_TOAST,
    message: removedText(run.ids.size, [...run.titles.values()], verb),
    duration: UNDO_MS,
    // Geschlossen, verdrängt oder mit der Sitzung zu: Das Entnommene bleibt es, und die Folge endet mit
    // ihrer Meldung. Zählte eine Entnahme danach noch mit, holte ihr „Rückgängig“ auch das zurück.
    // Das Angebot der Einkaufsliste steht weiter; es hat seine eigene Zeit.
    onDismiss: () => endRun(toast, run),
    action: {
      label: "Rückgängig",
      onAction: () => {
        // Die Folge endet: Eine Entnahme danach bekommt wieder eine eigene Meldung.
        endRun(toast, run);
        // Was die Folge geleert hat, ist gleich wieder da: Für diese Produkte ist das Angebot hinfällig.
        withdrawFromOffer(toast, run);
        run.core.stock.restore([...run.ids]).catch((caught: unknown) => {
          toast.show({ message: `Rückgängig hat nicht geklappt. ${errorText(caught)}`, tone: "danger" });
        });
      },
    },
  });
}

/**
 * „Rückgängig“ einer Folge: Ihre geleerten Produkte fallen aus dem offenen Angebot. Bleiben welche aus
 * einer früheren Folge, deren Entnahme schon gilt, nennt das Angebot nur noch sie und steht bis zu
 * seinem Ende; sonst ist es fort.
 */
function withdrawFromOffer(toast: ToastApi, run: RemovalRun): void {
  const now = performance.now();
  const offer = openOffer(run.core, toast, now);
  if (!offer) {
    return;
  }
  const before = offer.products.size;
  for (const productId of run.emptied) {
    offer.products.delete(productId);
  }
  if (offer.products.size === before) {
    return;
  }
  if (offer.products.size === 0) {
    endOffer(toast, offer);
    toast.dismiss(LAST_PACKAGE_TOAST);
    return;
  }
  showOffer(toast, offer, offer.until - now);
}

/**
 * Nach der letzten Packung: dasselbe Angebot wie in der Chargen-Ansicht („Auf die Einkaufsliste“), für
 * alle Produkte des Angebots, so lange wie angegeben. Es behält seine Kennung: Ein weiteres geleertes
 * Produkt ersetzt die Meldung, statt eine zweite danebenzustellen.
 */
function showOffer(toast: ToastApi, offer: ShoppingOffer, duration: number): void {
  const { core } = offer;
  const products = [...offer.products.values()];
  const items = core.data.shoppingItems.get();
  const listed = products.filter((product) => openItemFor(items, product.id));
  const names = titleList(titlesOf(products));
  const one = products.length === 1;
  // Geschlossen, verdrängt oder mit der Sitzung zu: Das Angebot ist vorbei und kommt nicht wieder.
  const onDismiss = () => endOffer(toast, offer);
  if (listed.length === products.length) {
    toast.show({
      id: LAST_PACKAGE_TOAST,
      message: one ? `${names} ist nicht mehr im Bestand und steht schon auf der Einkaufsliste.` : `${names} sind nicht mehr im Bestand und stehen schon auf der Einkaufsliste.`,
      duration,
      onDismiss,
    });
    return;
  }
  const already = listed.length === 0 ? "" : `; ${titleList(titlesOf(listed))} ${listed.length === 1 ? "steht" : "stehen"} schon auf der Einkaufsliste`;
  toast.show({
    id: LAST_PACKAGE_TOAST,
    message: `${names} ${one ? "ist" : "sind"} nicht mehr im Bestand${already}.`,
    duration,
    onDismiss,
    action: {
      label: "Auf die Einkaufsliste",
      onAction: () => {
        // Erledigt: Ein später geleertes Produkt bekommt ein eigenes Angebot, ohne diese noch einmal zu nennen.
        endOffer(toast, offer);
        void addAllToShopping(core, toast, products);
      },
    },
  });
}

/**
 * „Auf die Einkaufsliste“ im Angebot: Ein Produkt geht wie in der Chargen-Ansicht
 * (`addProductToShopping`). Mehrere kommen als eigene Einträge ohne Menge darauf, soweit sie dort
 * nicht schon offen stehen, mit einer Meldung und einem „Rückgängig“ für alle neuen Einträge.
 */
async function addAllToShopping(core: Core, toast: ToastApi, products: readonly Product[]): Promise<void> {
  const [only] = products;
  if (products.length === 1 && only) {
    await addProductToShopping(core, toast, only);
    return;
  }
  const items = core.data.shoppingItems.get();
  const listed = products.filter((product) => openItemFor(items, product.id));
  const missing = products.filter((product) => !listed.includes(product));
  if (missing.length === 0) {
    toast.show({ id: SHOPPING_TOAST, message: `${titleList(titlesOf(listed))} stehen schon auf der Einkaufsliste.` });
    return;
  }
  const added: Product[] = [];
  const created: ShoppingItem[] = [];
  try {
    for (const product of missing) {
      created.push(await core.shopping.create({ product_id: product.id }));
      added.push(product);
    }
  } catch (caught) {
    const reason = errorText(caught, { not_found: "Eines der Produkte gibt es nicht mehr." });
    toast.show({
      id: SHOPPING_TOAST,
      message: added.length === 0 ? reason : `Nur ${titleList(titlesOf(added))} ${added.length === 1 ? "kam" : "kamen"} auf die Einkaufsliste. ${reason}`,
      tone: "danger",
    });
    return;
  }
  const already = listed.length === 0 ? "" : ` ${titleList(titlesOf(listed))} ${listed.length === 1 ? "stand" : "standen"} schon dort.`;
  toast.show({
    id: SHOPPING_TOAST,
    message: `${titleList(titlesOf(added))} ${added.length === 1 ? "steht" : "stehen"} jetzt auf der Einkaufsliste.${already}`,
    tone: "success",
    action: {
      label: "Rückgängig",
      onAction: () => {
        Promise.all(created.map((item) => core.shopping.remove(item.id))).catch((caught: unknown) =>
          toast.show({ message: `Rückgängig hat nicht geklappt. ${errorText(caught)}`, tone: "danger" }),
        );
      },
    },
  });
}

/**
 * Entnimmt Packungen, ohne nach dem Grund zu fragen: je Grund ein Aufruf (`removalPlan`), danach die
 * Meldung mit „Rückgängig“ und nach der letzten Packung eines Produkts das Angebot der Einkaufsliste.
 * Auch „entsorgt“ bekommt es, denn das Produkt fehlt danach genauso. Ist die Meldung einer früheren
 * Entnahme noch offen, nimmt sie diese mit auf (`RemovalRun`); ein offenes Angebot nimmt die geleerten
 * Produkte ebenso auf (`ShoppingOffer`).
 * @param reason wie bei `removalPlan`
 * @returns die entnommenen Packungen; leer, wenn keine davon mehr im Bestand war
 * @throws wenn ein Aufruf scheitert. Was bis dahin entnommen ist, meldet die Meldung trotzdem, samt „Rückgängig“.
 */
export async function removePackages(
  { core, toast, entries, shopping }: RemovalContext,
  ids: readonly string[],
  verb: RemovalVerb,
  reason?: RemovalReason,
): Promise<string[]> {
  const removed: string[] = [];
  let failure: { error: unknown } | null = null;
  for (const step of removalPlan(entries, ids, reason)) {
    try {
      await core.stock.remove(step.ids, step.reason);
    } catch (error) {
      failure = { error };
      break;
    }
    removed.push(...step.ids);
  }
  if (removed.length > 0) {
    // Erst nach den Aufrufen: Ging die Meldung inzwischen zu, beginnt hier eine neue Folge.
    const now = performance.now();
    const run = currentRun(core, toast, now);
    for (const id of removed) {
      run.ids.add(id);
    }
    for (const [productId, title] of productTitles(entries, removed)) {
      run.titles.set(productId, title);
    }
    run.until = now + UNDO_MS;
    showRemoved(toast, run, verb);
    if (failure === null && shopping) {
      const emptied = emptiedProducts(entries, removed);
      if (emptied.length > 0) {
        // Erst nach der Meldung mit „Rückgängig“ gefragt: Hat sie das Angebot eben verdrängt (es stehen
        // höchstens drei Meldungen da), ist es zu, und hier beginnt ein neues.
        const offer = currentOffer(core, toast, now);
        for (const product of emptied) {
          run.emptied.add(product.id);
          offer.products.set(product.id, product);
        }
        offer.until = now + UNDO_MS;
        showOffer(toast, offer, UNDO_MS);
      }
    }
  }
  if (failure !== null) {
    throw failure.error;
  }
  return removed;
}
