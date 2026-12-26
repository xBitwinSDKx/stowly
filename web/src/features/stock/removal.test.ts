/**
 * Entnehmen ohne Frage nach dem Grund (seit 0.8.0): Grund je Packung, ein Aufruf je Grund, die
 * Meldung mit „Rückgängig“ und das Angebot der Einkaufsliste nach der letzten Packung; Entnahmen kurz
 * hintereinander in einer Meldung, und das Angebot mit seiner eigenen Zeit.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { CoreError, todayLocal, type Core, type Live } from "@/contract";
import { createMockCore, type MockCore } from "@/mock";
import type { ToastApi, ToastOptions } from "@/ui/base";

import { buildEntries, type StockEntry } from "./model";
import { emptiedProducts, removalMessage, removalPlan, removalReason, removePackages, UNDO_MS, type RemovalContext } from "./removal";

function value<T>(live: Live<T>): T {
  const current = live.get();
  if (current === undefined) {
    throw new Error("Live-Wert ist noch nicht geladen");
  }
  return current;
}

/** Der Bestand der Attrappe, wie ihn die Ansichten sehen. */
function entriesOf(core: Core): StockEntry[] {
  return buildEntries(value(core.data.packages), value(core.data.products), value(core.data.zones), value(core.data.settings), todayLocal());
}

function idsOf(entries: readonly StockEntry[], name: string): string[] {
  return entries.filter((entry) => entry.product?.name === name).map((entry) => entry.pkg.id);
}

/**
 * Meldungen zum Mitlesen: was gezeigt wurde und was wieder weg ist. `close` ist das ✕ an einer offenen
 * Meldung; es, `dismissAll` und das Verdrängen rufen ihr `onDismiss` wie `ToastProvider`: Dort stehen
 * höchstens drei Meldungen, und eine neue verdrängt die älteste.
 */
function fakeToast() {
  const shown: (ToastOptions & { id: string })[] = [];
  const dismissed: string[] = [];
  /** Die offenen Meldungen, die älteste zuerst; eine ersetzte rückt wie dort nach hinten. */
  const open = new Map<string, ToastOptions>();
  const api: ToastApi = {
    show(options) {
      const id = options.id ?? `toast-${String(shown.length)}`;
      shown.push({ ...options, id });
      open.delete(id);
      open.set(id, options);
      for (const [pushed, other] of [...open].slice(0, -3)) {
        open.delete(pushed);
        other.onDismiss?.();
      }
      return id;
    },
    dismiss: (id) => {
      dismissed.push(id);
      open.delete(id);
    },
    dismissAll: () => {
      const closing = [...open.values()];
      open.clear();
      for (const options of closing) {
        options.onDismiss?.();
      }
    },
  };
  const close = (id: string | undefined) => {
    const options = open.get(id ?? "");
    open.delete(id ?? "");
    options?.onDismiss?.();
  };
  return { api, shown, dismissed, close };
}

function setup(): { core: MockCore; entries: StockEntry[] } {
  const core = createMockCore({ latency: 0 });
  return { core, entries: entriesOf(core) };
}

describe("Grund und Aufrufe", () => {
  it("setzt abgelaufen als entsorgt, alles andere als verbraucht", () => {
    expect(removalReason("expired")).toBe("discarded");
    expect(removalReason("soon")).toBe("consumed");
    expect(removalReason("ok")).toBe("consumed");
    expect(removalReason("none")).toBe("consumed");
  });

  it("teilt eine gemischte Auswahl in einen Aufruf je Grund, verbraucht zuerst", () => {
    const { entries } = setup();
    const oats = entries.filter((entry) => entry.product?.name === "Haferflocken");
    const expired = oats.find((entry) => entry.state === "expired")?.pkg.id;
    const fresh = oats.find((entry) => entry.state !== "expired")?.pkg.id;
    expect(removalPlan(entries, [expired ?? "", fresh ?? ""])).toEqual([
      { reason: "consumed", ids: [fresh] },
      { reason: "discarded", ids: [expired] },
    ]);
    expect(removalPlan(entries, [fresh ?? ""])).toEqual([{ reason: "consumed", ids: [fresh] }]);
  });

  it("nimmt einen vorgegebenen Grund für alle, ob abgelaufen oder nicht", () => {
    const { entries } = setup();
    const oats = idsOf(entries, "Haferflocken");
    expect(oats).toHaveLength(2);
    expect(removalPlan(entries, oats, "discarded")).toEqual([{ reason: "discarded", ids: oats }]);
  });

  it("lässt weg, was nicht mehr im Bestand ist: Für eine entnommene Packung änderte remove nur den Grund", () => {
    const { core, entries } = setup();
    const removed = value(core.data.removedPackages)[0]?.id ?? "";
    expect(removalPlan(entries, [removed, "P-WEG"])).toEqual([]);
  });
});

describe("Meldung", () => {
  it("nennt das Produkt und nimmt das Wort des gedrückten Knopfs", () => {
    const { entries } = setup();
    const [flour] = idsOf(entries, "Weizenmehl Type 405");
    const lentils = idsOf(entries, "Rote Linsen");
    expect(removalMessage(entries, [flour ?? ""], "delete")).toBe("„Weizenmehl Type 405“ gelöscht");
    expect(removalMessage(entries, [flour ?? ""], "take")).toBe("„Weizenmehl Type 405“ entnommen");
    expect(removalMessage(entries, lentils, "take")).toBe("2 Packungen „Rote Linsen“ entnommen");
    expect(removalMessage(entries, [flour ?? "", ...lentils], "delete")).toBe("3 Packungen gelöscht");
  });
});

describe("Letzte Packung", () => {
  it("meint die Produkte ohne Mindestbestand, die danach leer sind", () => {
    const { entries } = setup();
    const names = (ids: readonly string[]) => emptiedProducts(entries, ids).map((product) => product.name);
    const flour = idsOf(entries, "Weizenmehl Type 405");
    const butter = idsOf(entries, "Butter");
    const rice = idsOf(entries, "Basmati Reis");
    expect(names(flour)).toEqual(["Weizenmehl Type 405"]);
    // Butter hat einen Mindestbestand: Den Eintrag legt der Server an.
    expect(names(butter)).toEqual([]);
    // Eine von vier Packungen: Es bleibt etwas.
    expect(names(rice.slice(0, 1))).toEqual([]);
    // Zwei Produkte auf einmal leer: Seit das Angebot mehrere nennen kann, beide.
    expect(names([...flour, ...idsOf(entries, "Rote Linsen"), ...rice.slice(0, 1)]).sort()).toEqual(["Rote Linsen", "Weizenmehl Type 405"]);
  });
});

describe("removePackages", () => {
  it("entnimmt, meldet 8 Sekunden mit „Rückgängig“ und bietet danach die Einkaufsliste an", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    const flour = idsOf(entries, "Weizenmehl Type 405");
    expect(await removePackages({ core, toast: toast.api, entries, shopping: true }, flour, "delete")).toEqual(flour);
    expect(value(core.data.removedPackages).find((pkg) => pkg.id === flour[0])?.removal_reason).toBe("consumed");

    const [message, offer] = toast.shown;
    expect(message).toMatchObject({ message: "„Weizenmehl Type 405“ gelöscht", duration: UNDO_MS, action: { label: "Rückgängig" } });
    expect(UNDO_MS).toBe(8000);
    expect(offer).toMatchObject({ message: "„Weizenmehl Type 405“ ist nicht mehr im Bestand.", action: { label: "Auf die Einkaufsliste" } });

    // „Rückgängig“ stellt alle wieder her und nimmt das Angebot zurück.
    message?.action?.onAction();
    expect(toast.dismissed).toEqual([offer?.id]);
    await vi.waitFor(() => expect(value(core.data.packages).map((pkg) => pkg.id)).toContain(flour[0]));
  });

  it("bietet mit ausgeschalteter Einkaufsliste nichts an", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    await removePackages({ core, toast: toast.api, entries, shopping: false }, idsOf(entries, "Olivenöl"), "take");
    expect(toast.shown.map((shown) => shown.message)).toEqual(["„Olivenöl“ entnommen"]);
  });

  it("meldet bei einem Fehler, was bis dahin entnommen ist, samt „Rückgängig“, und gibt den Fehler weiter", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    const remove = core.stock.remove.bind(core.stock);
    vi.spyOn(core.stock, "remove").mockImplementation(async (ids, reason) => {
      if (reason === "discarded") {
        throw new CoreError("not_found");
      }
      await remove(ids, reason);
    });
    const oats = idsOf(entries, "Haferflocken");
    await expect(removePackages({ core, toast: toast.api, entries, shopping: true }, oats, "delete")).rejects.toThrow(CoreError);
    expect(toast.shown).toHaveLength(1);
    expect(toast.shown[0]).toMatchObject({ message: "„Haferflocken“ gelöscht", action: { label: "Rückgängig" } });
    expect(value(core.data.packages).filter((pkg) => oats.includes(pkg.id))).toHaveLength(1);
  });

  it("bucht mit vorgegebenem Grund alles in einem Aufruf", async () => {
    const { core, entries } = setup();
    const remove = vi.spyOn(core.stock, "remove");
    const oats = idsOf(entries, "Haferflocken");
    await removePackages({ core, toast: fakeToast().api, entries, shopping: false }, oats, "take", "discarded");
    expect(remove.mock.calls).toEqual([[oats, "discarded"]]);
  });

  it("tut nichts, wenn keine der Packungen mehr im Bestand ist", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    const remove = vi.spyOn(core.stock, "remove");
    expect(await removePackages({ core, toast: toast.api, entries, shopping: true }, ["P-WEG"], "take")).toEqual([]);
    expect(remove).not.toHaveBeenCalled();
    expect(toast.shown).toEqual([]);
  });

  it("sagt nach der letzten Packung, wenn das Produkt schon auf der Liste steht", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    await removePackages({ core, toast: toast.api, entries, shopping: true }, idsOf(entries, "Olivenöl"), "take");
    const offer = toast.shown[1];
    expect(offer?.message).toBe("„Olivenöl“ ist nicht mehr im Bestand und steht schon auf der Einkaufsliste.");
    expect(offer?.action).toBeUndefined();
  });

  it("sagt, wenn „Rückgängig“ nicht klappt", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    vi.spyOn(core.stock, "restore").mockRejectedValue(new CoreError("not_found"));
    const flour = idsOf(entries, "Weizenmehl Type 405");
    await removePackages({ core, toast: toast.api, entries, shopping: false }, flour, "delete");
    toast.shown[0]?.action?.onAction();
    await vi.waitFor(() => expect(toast.shown[1]).toMatchObject({ message: "Rückgängig hat nicht geklappt. Der Eintrag existiert nicht mehr.", tone: "danger" }));
    expect(value(core.data.packages).map((pkg) => pkg.id)).not.toContain(flour[0]);
  });
});

/**
 * Entnahmen kurz hintereinander (seit 0.8.0): Eine Meldung sammelt sie, solange sie offen ist. Bekäme
 * jede ihre eigene, verdrängten schnelle Tipps das „Rückgängig“ der ersten, denn es stehen höchstens
 * drei Meldungen da.
 */
describe("Folge von Entnahmen", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  /** Die Meldungen mit „Rückgängig“ nach dem Entnehmen und die Angebote der Einkaufsliste, je in der Reihenfolge. */
  function split(shown: readonly (ToastOptions & { id: string })[]) {
    return {
      removed: shown.filter((toast) => /(gelöscht|entnommen)$/.test(toast.message)),
      offers: shown.filter((toast) => toast.message.includes("nicht mehr im Bestand")),
    };
  }

  /** Entnimmt mit dem Bestand, wie er gerade ist: So sieht ihn die Ansicht beim nächsten Tipp. */
  function remover(core: MockCore, toast: ToastApi, shopping = true) {
    return (names: readonly string[], verb: "delete" | "take") => {
      const entries = entriesOf(core);
      const context: RemovalContext = { core, toast, entries, shopping };
      return removePackages(context, names.flatMap((name) => idsOf(entries, name)), verb);
    };
  }

  function stocked(core: Core): string[] {
    return value(core.data.packages).map((pkg) => pkg.id);
  }

  it("sammelt Entnahmen, solange die Meldung offen ist: feste Kennung, die Summe, „Rückgängig“ für alle", async () => {
    vi.useFakeTimers({ toFake: ["performance"] });
    const { core, entries } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api);
    const ids = ["Weizenmehl Type 405", "Rote Linsen", "Erbsen (TK)"].flatMap((name) => idsOf(entries, name));
    expect(ids).toHaveLength(5);

    await remove(["Weizenmehl Type 405"], "delete");
    // Kurz bevor die Meldung abläuft: Die zweite Entnahme gehört noch dazu …
    vi.advanceTimersByTime(UNDO_MS - 1);
    await remove(["Rote Linsen"], "take");
    // … und gibt ihr wieder volle 8 Sekunden: Die dritte, fast 16 nach der ersten, auch.
    vi.advanceTimersByTime(UNDO_MS - 1);
    await remove(["Erbsen (TK)"], "take");

    const { removed, offers } = split(toast.shown);
    // Löschen und Entnehmen gemischt: das Wort des zuletzt gedrückten Knopfs.
    expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "3 Packungen entnommen", "5 Packungen entnommen"]);
    expect(removed[2]).toMatchObject({ id: removed[0]?.id, duration: UNDO_MS, action: { label: "Rückgängig" } });
    expect(new Set(removed.map((shown) => shown.id)).size).toBe(1);
    expect(offers.map((shown) => shown.message)).toEqual([
      "„Weizenmehl Type 405“ ist nicht mehr im Bestand.",
      "„Weizenmehl Type 405“ und „Rote Linsen“ sind nicht mehr im Bestand.",
      "„Weizenmehl Type 405“, „Rote Linsen“ und „Erbsen (TK)“ sind nicht mehr im Bestand.",
    ]);
    expect(offers[2]).toMatchObject({ id: offers[0]?.id, duration: UNDO_MS, action: { label: "Auf die Einkaufsliste" } });
    expect(new Set(offers.map((shown) => shown.id)).size).toBe(1);

    // „Rückgängig“ holt alle fünf Packungen zurück und nimmt das Angebot zurück.
    removed[2]?.action?.onAction();
    expect(toast.dismissed).toEqual([offers[0]?.id]);
    await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining(ids)));
  });

  it("nennt bei einem Produkt seinen Titel, auch über mehrere Entnahmen", async () => {
    const { core } = setup();
    const toast = fakeToast();
    const entries = entriesOf(core);
    const [first, second] = idsOf(entries, "Basmati Reis");
    const context: RemovalContext = { core, toast: toast.api, entries, shopping: true };
    await removePackages(context, [first ?? ""], "take");
    await removePackages({ ...context, entries: entriesOf(core) }, [second ?? ""], "take");
    expect(split(toast.shown).removed.map((shown) => shown.message)).toEqual(["„Basmati Reis“ entnommen", "2 Packungen „Basmati Reis“ entnommen"]);
  });

  it("beginnt nach Ablauf der Meldung eine neue Folge; deren „Rückgängig“ holt nur ihre Packungen zurück", async () => {
    vi.useFakeTimers({ toFake: ["performance"] });
    const { core, entries } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api);
    const flour = idsOf(entries, "Weizenmehl Type 405");
    const oil = idsOf(entries, "Olivenöl");

    await remove(["Weizenmehl Type 405"], "delete");
    vi.advanceTimersByTime(UNDO_MS);
    await remove(["Olivenöl"], "delete");

    const { removed, offers } = split(toast.shown);
    expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "„Olivenöl“ gelöscht"]);
    // Das Angebot nennt nur noch das Produkt der neuen Folge.
    expect(offers[1]?.message).toBe("„Olivenöl“ ist nicht mehr im Bestand und steht schon auf der Einkaufsliste.");

    removed[1]?.action?.onAction();
    await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining(oil)));
    expect(stocked(core)).not.toContain(flour[0]);
  });

  it("endet mit „Rückgängig“: Eine Entnahme danach bekommt wieder eine eigene Meldung", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api);
    const flour = idsOf(entries, "Weizenmehl Type 405");
    const oil = idsOf(entries, "Olivenöl");

    await remove(["Weizenmehl Type 405"], "delete");
    split(toast.shown).removed[0]?.action?.onAction();
    await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining(flour)));
    await remove(["Olivenöl"], "take");

    const { removed, offers } = split(toast.shown);
    expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "„Olivenöl“ entnommen"]);
    expect(offers.at(-1)?.message).toBe("„Olivenöl“ ist nicht mehr im Bestand und steht schon auf der Einkaufsliste.");
    removed[1]?.action?.onAction();
    await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining([...flour, ...oil])));
  });

  it("endet, wenn der Anwender die Meldung schließt: Die nächste Entnahme bekommt eine eigene, und ihr „Rückgängig“ holt nur sie zurück", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api);
    const flour = idsOf(entries, "Weizenmehl Type 405");
    const lentils = idsOf(entries, "Rote Linsen");

    await remove(["Weizenmehl Type 405"], "delete");
    toast.close(split(toast.shown).removed[0]?.id);
    await remove(["Rote Linsen"], "delete");

    const { removed, offers } = split(toast.shown);
    expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "2 Packungen „Rote Linsen“ gelöscht"]);
    // Das Angebot ging mit der Meldung nicht zu: Es nimmt die Linsen der neuen Folge dazu.
    expect(offers.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ ist nicht mehr im Bestand.", "„Weizenmehl Type 405“ und „Rote Linsen“ sind nicht mehr im Bestand."]);

    removed[1]?.action?.onAction();
    await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining(lentils)));
    expect(stocked(core)).not.toContain(flour[0]);
  });

  it("bietet die Produkte eines geschlossenen Angebots nicht wieder an; die Meldung mit „Rückgängig“ zählt weiter", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api);
    const flour = idsOf(entries, "Weizenmehl Type 405");
    const lentils = idsOf(entries, "Rote Linsen");

    await remove(["Weizenmehl Type 405"], "delete");
    toast.close(split(toast.shown).offers[0]?.id);
    await remove(["Rote Linsen"], "delete");

    const { removed, offers } = split(toast.shown);
    expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "3 Packungen gelöscht"]);
    expect(offers.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ ist nicht mehr im Bestand.", "„Rote Linsen“ ist nicht mehr im Bestand."]);

    removed[1]?.action?.onAction();
    await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining([...flour, ...lentils])));
  });

  it("endet mit der Sitzung (dismissAll): Die nächste Entnahme beginnt eine neue Folge", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api);
    const flour = idsOf(entries, "Weizenmehl Type 405");

    await remove(["Weizenmehl Type 405"], "delete");
    toast.api.dismissAll();
    await remove(["Rote Linsen"], "take");

    const { removed, offers } = split(toast.shown);
    expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "2 Packungen „Rote Linsen“ entnommen"]);
    expect(offers.at(-1)?.message).toBe("„Rote Linsen“ ist nicht mehr im Bestand.");
    removed[1]?.action?.onAction();
    await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining(idsOf(entries, "Rote Linsen"))));
    expect(stocked(core)).not.toContain(flour[0]);
  });

  it("zählt mit, was vor einem gescheiterten Aufruf entnommen ist, und gibt den Fehler weiter", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api);
    const original = core.stock.remove.bind(core.stock);
    vi.spyOn(core.stock, "remove").mockImplementation(async (ids, reason) => {
      if (reason === "discarded") {
        throw new CoreError("not_found");
      }
      await original(ids, reason);
    });
    const flour = idsOf(entries, "Weizenmehl Type 405");
    const oats = entries.filter((entry) => entry.product?.name === "Haferflocken");
    const fresh = oats.filter((entry) => entry.state !== "expired").map((entry) => entry.pkg.id);

    await remove(["Weizenmehl Type 405"], "delete");
    // Je Grund ein Aufruf: Die frische Packung geht, die abgelaufene scheitert.
    await expect(remove(["Haferflocken"], "delete")).rejects.toThrow(CoreError);

    const { removed, offers } = split(toast.shown);
    expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "2 Packungen gelöscht"]);
    // Die Haferflocken sind nicht leer: kein neues Angebot.
    expect(offers.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ ist nicht mehr im Bestand."]);
    removed[1]?.action?.onAction();
    await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining([...flour, ...fresh])));
  });

  it("sagt im Angebot, was schon auf der Liste steht, und setzt mit einem Tipp die übrigen darauf", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api);
    const create = vi.spyOn(core.shopping, "create");
    const flour = entries.find((entry) => entry.product?.name === "Weizenmehl Type 405")?.product;

    await remove(["Weizenmehl Type 405"], "delete");
    await remove(["Olivenöl"], "delete");
    const offer = split(toast.shown).offers.at(-1);
    expect(offer?.message).toBe("„Weizenmehl Type 405“ und „Olivenöl“ sind nicht mehr im Bestand; „Olivenöl“ steht schon auf der Einkaufsliste.");

    offer?.action?.onAction();
    await vi.waitFor(() => expect(toast.shown.at(-1)?.message).toBe("„Weizenmehl Type 405“ steht jetzt auf der Einkaufsliste. „Olivenöl“ stand schon dort."));
    expect(create.mock.calls).toEqual([[{ product_id: flour?.id }]]);
    const added = value(core.data.shoppingItems).find((item) => item.product_id === flour?.id && item.done_at === null && item.deleted_at === null);
    expect(added).toMatchObject({ origin: "manual", quantity: null });

    // „Rückgängig“ dieser Meldung löscht den eben angelegten Eintrag wieder.
    expect(toast.shown.at(-1)).toMatchObject({ tone: "success", action: { label: "Rückgängig" } });
    toast.shown.at(-1)?.action?.onAction();
    await vi.waitFor(() => expect(value(core.data.shoppingItems).some((item) => item.id === added?.id)).toBe(false));
  });

  it("setzt mehrere geleerte Produkte zusammen auf die Liste, mit einer Meldung", async () => {
    const { core } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api);
    await remove(["Weizenmehl Type 405"], "delete");
    await remove(["Rote Linsen"], "delete");
    await remove(["Erbsen (TK)"], "delete");
    const offer = split(toast.shown).offers.at(-1);
    expect(offer?.message).toBe("„Weizenmehl Type 405“, „Rote Linsen“ und „Erbsen (TK)“ sind nicht mehr im Bestand.");

    offer?.action?.onAction();
    await vi.waitFor(() => expect(toast.shown.at(-1)?.message).toBe("„Weizenmehl Type 405“, „Rote Linsen“ und „Erbsen (TK)“ stehen jetzt auf der Einkaufsliste."));
    const open = value(core.data.shoppingItems).filter((item) => item.done_at === null && item.deleted_at === null);
    const products = value(core.data.products).filter((product) => ["Weizenmehl Type 405", "Rote Linsen", "Erbsen (TK)"].includes(product.name));
    expect(products.map((product) => open.filter((item) => item.product_id === product.id).length)).toEqual([1, 1, 1]);
  });

  it("bietet nichts mehr an, wenn alle geleerten Produkte schon auf der Liste stehen", async () => {
    const { core, entries } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api);
    const flour = entries.find((entry) => entry.product?.name === "Weizenmehl Type 405")?.product;
    await core.shopping.create({ product_id: flour?.id ?? "" });

    await remove(["Weizenmehl Type 405"], "delete");
    await remove(["Olivenöl"], "delete");
    const offer = split(toast.shown).offers.at(-1);
    expect(offer?.message).toBe("„Weizenmehl Type 405“ und „Olivenöl“ sind nicht mehr im Bestand und stehen schon auf der Einkaufsliste.");
    expect(offer?.action).toBeUndefined();
  });

  it("sagt, wenn nur ein Teil auf die Liste kam", async () => {
    const { core } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api);
    await remove(["Weizenmehl Type 405"], "delete");
    await remove(["Rote Linsen"], "delete");
    const create = core.shopping.create.bind(core.shopping);
    vi.spyOn(core.shopping, "create")
      .mockImplementationOnce((input) => create(input))
      .mockRejectedValueOnce(new CoreError("not_found"));

    split(toast.shown).offers.at(-1)?.action?.onAction();
    await vi.waitFor(() =>
      expect(toast.shown.at(-1)).toMatchObject({ message: "Nur „Weizenmehl Type 405“ kam auf die Einkaufsliste. Eines der Produkte gibt es nicht mehr.", tone: "danger" }),
    );
  });

  it("bietet mit ausgeschalteter Einkaufsliste auch in einer Folge nichts an", async () => {
    const { core } = setup();
    const toast = fakeToast();
    const remove = remover(core, toast.api, false);
    await remove(["Weizenmehl Type 405"], "delete");
    await remove(["Olivenöl"], "delete");
    expect(toast.shown.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "2 Packungen gelöscht"]);
  });

  /**
   * Das Angebot der Einkaufsliste hat seine eigene Zeit: Es endet nicht mit der Meldung mit
   * „Rückgängig“, sondern wenn es abläuft, geschlossen oder verdrängt wird oder seine Aktion läuft.
   */
  describe("Angebot der Einkaufsliste", () => {
    /** Entnimmt eine einzelne Packung, wie ein Tipp unter „Details“. */
    function takeOne(core: MockCore, toast: ToastApi, id: string): Promise<string[]> {
      return removePackages({ core, toast, entries: entriesOf(core), shopping: true }, [id], "take");
    }

    function productId(entries: readonly StockEntry[], name: string): string | undefined {
      return entries.find((entry) => entry.product?.name === name)?.product?.id;
    }

    it("bleibt nach ✕ an der Meldung offen und nimmt das Produkt der neuen Folge dazu; deren „Rückgängig“ nimmt nur dieses heraus", async () => {
      vi.useFakeTimers({ toFake: ["performance"] });
      const { core, entries } = setup();
      const toast = fakeToast();
      const remove = remover(core, toast.api);
      const create = vi.spyOn(core.shopping, "create");
      const flour = idsOf(entries, "Weizenmehl Type 405");
      const lentils = idsOf(entries, "Rote Linsen");

      await remove(["Weizenmehl Type 405"], "delete");
      vi.advanceTimersByTime(2000);
      toast.close(split(toast.shown).removed[0]?.id);
      await remove(["Rote Linsen"], "delete");

      const { removed, offers } = split(toast.shown);
      // Eine neue Folge mit eigener Meldung …
      expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "2 Packungen „Rote Linsen“ gelöscht"]);
      // … aber dasselbe Angebot: Es nennt beide und steht ab jetzt wieder volle 8 Sekunden.
      expect(offers.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ ist nicht mehr im Bestand.", "„Weizenmehl Type 405“ und „Rote Linsen“ sind nicht mehr im Bestand."]);
      expect(offers[1]).toMatchObject({ id: offers[0]?.id, duration: UNDO_MS });

      // „Rückgängig“ 3 Sekunden später holt nur die Linsen zurück: Das Angebot nennt nur noch das Mehl,
      // für die restliche Zeit bis zu seinem Ende.
      vi.advanceTimersByTime(3000);
      removed[1]?.action?.onAction();
      const rest = split(toast.shown).offers.at(-1);
      expect(rest).toMatchObject({ id: offers[0]?.id, message: "„Weizenmehl Type 405“ ist nicht mehr im Bestand.", duration: UNDO_MS - 3000, action: { label: "Auf die Einkaufsliste" } });
      expect(toast.dismissed).toEqual([]);
      await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining(lentils)));
      expect(stocked(core)).not.toContain(flour[0]);

      // Seine Aktion setzt nur das Mehl auf die Liste.
      rest?.action?.onAction();
      await vi.waitFor(() => expect(toast.shown.at(-1)?.message).toBe("„Weizenmehl Type 405“ steht jetzt auf der Einkaufsliste."));
      expect(create.mock.calls).toEqual([[{ product_id: productId(entries, "Weizenmehl Type 405") }]]);
    });

    it("bleibt ebenso offen, wenn neuere Meldungen nur die mit „Rückgängig“ verdrängen", async () => {
      const { core, entries } = setup();
      const toast = fakeToast();
      const remove = remover(core, toast.api);

      await remove(["Weizenmehl Type 405"], "delete");
      // Zwei andere Meldungen verdrängen die älteste, die mit „Rückgängig“; eine davon geht wieder.
      const other = toast.api.show({ message: "Andere Meldung" });
      toast.api.show({ message: "Noch eine Meldung" });
      toast.close(other);
      await remove(["Rote Linsen"], "delete");

      const { removed, offers } = split(toast.shown);
      expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "2 Packungen „Rote Linsen“ gelöscht"]);
      expect(offers.at(-1)?.message).toBe("„Weizenmehl Type 405“ und „Rote Linsen“ sind nicht mehr im Bestand.");

      removed[1]?.action?.onAction();
      expect(split(toast.shown).offers.at(-1)?.message).toBe("„Weizenmehl Type 405“ ist nicht mehr im Bestand.");
      await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining(idsOf(entries, "Rote Linsen"))));
      expect(stocked(core)).not.toContain(idsOf(entries, "Weizenmehl Type 405")[0]);
    });

    it("beginnt nach seinem Ablauf ein neues, auch in derselben Folge: Es nennt nur, was danach leer wird", async () => {
      vi.useFakeTimers({ toFake: ["performance"] });
      const { core, entries } = setup();
      const toast = fakeToast();
      const remove = remover(core, toast.api);
      const [rice] = idsOf(entries, "Basmati Reis");
      const ids = [...idsOf(entries, "Weizenmehl Type 405"), rice ?? "", ...idsOf(entries, "Rote Linsen")];

      await remove(["Weizenmehl Type 405"], "delete");
      // Eine von vier Packungen Reis hält die Folge offen; leer wird dabei nichts, und das Angebot läuft ab.
      vi.advanceTimersByTime(5000);
      await takeOne(core, toast.api, rice ?? "");
      vi.advanceTimersByTime(4000);
      await remove(["Rote Linsen"], "delete");

      const { removed, offers } = split(toast.shown);
      expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "2 Packungen entnommen", "4 Packungen gelöscht"]);
      expect(offers.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ ist nicht mehr im Bestand.", "„Rote Linsen“ ist nicht mehr im Bestand."]);
      expect(offers[1]).toMatchObject({ duration: UNDO_MS, action: { label: "Auf die Einkaufsliste" } });

      // „Rückgängig“ holt alle vier Packungen der Folge zurück und schließt das Angebot.
      removed[2]?.action?.onAction();
      expect(toast.dismissed).toEqual([offers[1]?.id]);
      await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining(ids)));
    });

    it("endet mit „Auf die Einkaufsliste“: Ein späteres nennt nur, was danach leer wird", async () => {
      const { core, entries } = setup();
      const toast = fakeToast();
      const remove = remover(core, toast.api);
      const create = vi.spyOn(core.shopping, "create");

      await remove(["Weizenmehl Type 405"], "delete");
      split(toast.shown).offers[0]?.action?.onAction();
      await vi.waitFor(() => expect(toast.shown.at(-1)?.message).toBe("„Weizenmehl Type 405“ steht jetzt auf der Einkaufsliste."));
      await remove(["Rote Linsen"], "delete");

      const { removed, offers } = split(toast.shown);
      // Dieselbe Folge: Die Meldung zählt weiter …
      expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "3 Packungen gelöscht"]);
      // … das Angebot beginnt neu und nennt das Mehl nicht noch einmal.
      expect(offers.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ ist nicht mehr im Bestand.", "„Rote Linsen“ ist nicht mehr im Bestand."]);
      offers[1]?.action?.onAction();
      await vi.waitFor(() => expect(toast.shown.at(-1)?.message).toBe("„Rote Linsen“ steht jetzt auf der Einkaufsliste."));
      expect(create.mock.calls).toEqual([[{ product_id: productId(entries, "Weizenmehl Type 405") }], [{ product_id: productId(entries, "Rote Linsen") }]]);
    });

    it("ist zu, wenn neuere Meldungen es verdrängen, wie nach ✕: Ein später geleertes Produkt bekommt ein neues, ohne die früheren", async () => {
      const { core, entries } = setup();
      const toast = fakeToast();
      const remove = remover(core, toast.api);
      const [rice] = idsOf(entries, "Basmati Reis");
      const ids = [...idsOf(entries, "Weizenmehl Type 405"), rice ?? "", ...idsOf(entries, "Rote Linsen")];

      await remove(["Weizenmehl Type 405"], "delete");
      // Eine Packung Reis zeigt die Meldung mit „Rückgängig“ neu: Jetzt ist das Angebot die älteste
      // Meldung, und zwei andere verdrängen es.
      await takeOne(core, toast.api, rice ?? "");
      toast.api.show({ message: "Andere Meldung" });
      toast.api.show({ message: "Noch eine Meldung" });
      await remove(["Rote Linsen"], "delete");

      const { removed, offers } = split(toast.shown);
      // Die Folge läuft weiter …
      expect(removed.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ gelöscht", "2 Packungen entnommen", "4 Packungen gelöscht"]);
      // … das Angebot beginnt neu und nennt das Mehl nicht wieder.
      expect(offers.map((shown) => shown.message)).toEqual(["„Weizenmehl Type 405“ ist nicht mehr im Bestand.", "„Rote Linsen“ ist nicht mehr im Bestand."]);

      removed[2]?.action?.onAction();
      expect(toast.dismissed).toEqual([offers[1]?.id]);
      await vi.waitFor(() => expect(stocked(core)).toEqual(expect.arrayContaining(ids)));
    });
  });
});
