/**
 * Entnehmen ohne Frage nach dem Grund (seit 0.8.0): Grund je Packung, ein Aufruf je Grund, die
 * Meldung mit „Rückgängig“ und das Angebot der Einkaufsliste nach der letzten Packung.
 */
import { describe, expect, it, vi } from "vitest";

import { CoreError, todayLocal, type Core, type Live } from "@/contract";
import { createMockCore, type MockCore } from "@/mock";
import type { ToastApi, ToastOptions } from "@/ui/base";

import { buildEntries, type StockEntry } from "./model";
import { emptiedProduct, removalMessage, removalPlan, removalReason, removePackages, UNDO_MS } from "./removal";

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

/** Meldungen zum Mitlesen: was gezeigt wurde und was wieder weg ist. */
function fakeToast() {
  const shown: (ToastOptions & { id: string })[] = [];
  const dismissed: string[] = [];
  const api: ToastApi = {
    show(options) {
      const id = options.id ?? `toast-${String(shown.length)}`;
      shown.push({ ...options, id });
      return id;
    },
    dismiss: (id) => void dismissed.push(id),
    dismissAll: () => undefined,
  };
  return { api, shown, dismissed };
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
  it("meint genau ein Produkt ohne Mindestbestand, das danach leer ist", () => {
    const { entries } = setup();
    const flour = idsOf(entries, "Weizenmehl Type 405");
    const butter = idsOf(entries, "Butter");
    const rice = idsOf(entries, "Basmati Reis");
    expect(emptiedProduct(entries, flour)?.name).toBe("Weizenmehl Type 405");
    // Butter hat einen Mindestbestand: Den Eintrag legt der Server an.
    expect(emptiedProduct(entries, butter)).toBeUndefined();
    // Eine von vier Packungen: Es bleibt etwas.
    expect(emptiedProduct(entries, rice.slice(0, 1))).toBeUndefined();
    // Zwei Produkte auf einmal leer: kein Angebot für eines davon.
    expect(emptiedProduct(entries, [...flour, ...idsOf(entries, "Rote Linsen")])).toBeUndefined();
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
});
