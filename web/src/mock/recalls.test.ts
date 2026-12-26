/**
 * Rückrufe in der Attrappe (seit 0.9.0): die Ausgangslagen "recalls…", „Nicht betroffen“ und der Schalter. Sie verhält
 * sich dabei wie der Kern (src/core/recalls.test.ts); die Hinweise passen zu den Beispieldaten.
 */
import { describe, expect, it, vi } from "vitest";

import { dismissedRecalls, NO_RECALLS, openRecalls, recallLevels, type Live, type RecallState } from "@/contract";

import { createMockCore, createSampleData, MOCK_SCENARIOS, type MockCore } from ".";

const NOW = new Date("2026-11-13T10:00:00.000Z");

function mock(options: Parameters<typeof createMockCore>[0] = {}) {
  return createMockCore({ latency: 0, now: () => NOW, ...options });
}

function value<T>(live: Live<T>): T {
  const current = live.get();
  if (current === undefined) {
    throw new Error("Live-Wert ist noch nicht geladen");
  }
  return current;
}

/** Die Hinweise mit Stufe, Grund und den Namen und MHD ihrer Packungen im Bestand. */
function shown(core: MockCore, matches: typeof openRecalls) {
  const products = new Map(value(core.data.products).map((product) => [product.id, product.name]));
  return matches(value(core.data.recalls), value(core.data.packages)).map(({ hit, packages }) => [
    hit.level,
    hit.basis,
    hit.lots !== null,
    packages.map((pkg) => `${products.get(pkg.product_id) ?? ""} ${pkg.best_before ?? "ohne MHD"}`),
  ]);
}

const OPEN = [
  ["recall", "barcode", true, ["Haferflocken 2026-11-10"]],
  ["check", "name", true, Array.from({ length: 4 }, () => "Thunfisch in Öl 2029-05-01")],
  ["check", "barcode", false, ["Apfelmus ohne MHD", "Apfelmus ohne MHD"]],
];
const DISMISSED = [["check", "name", false, ["Rote Linsen 2027-11-13", "Rote Linsen 2027-11-13"]]];

describe("Ausgangslagen", () => {
  it("hat ohne Ausgangslage geprüft und nichts gefunden; ohne Bestand noch nicht geprüft", () => {
    expect(value(mock().data.recalls)).toEqual({ checked_at: "2026-11-12T17:12:00.000Z", problem: null, reports: 233, compared: 210, hits: [], more: 0 });
    expect(value(mock({ scenarios: ["empty"] }).data.recalls)).toEqual(NO_RECALLS);
  });

  it("zeigt mit recalls je einen Hinweis jeder Art und einen ausgeblendeten, passend zu den Beispieldaten", () => {
    const core = mock({ scenarios: ["recalls"] });
    expect(shown(core, openRecalls)).toEqual(OPEN);
    expect(shown(core, dismissedRecalls)).toEqual(DISMISSED);
    // Die andere Packung Haferflocken ist nicht betroffen.
    const oats = value(core.data.products).find((product) => product.name === "Haferflocken");
    const levels = recallLevels(value(core.data.recalls), value(core.data.packages));
    expect(value(core.data.packages).filter((pkg) => pkg.product_id === oats?.id).map((pkg) => levels.get(pkg.id))).toEqual(["recall", undefined]);
    for (const hit of value(core.data.recalls)?.hits ?? []) {
      expect(hit.key).toMatch(/^[0-9a-f]{16}$/);
      expect(hit.url).toMatch(/^https:\/\/www\.lebensmittelwarnung\.de\/.+beispiel/);
    }
  });

  it("behält mit einer Störung die Hinweise, seit drei Tagen ungeprüft", () => {
    for (const problem of ["unreachable", "format"] as const) {
      const core = mock({ scenarios: [`recalls-${problem}`] });
      expect(value(core.data.recalls)).toMatchObject({ problem, checked_at: "2026-11-10T10:00:00.000Z" });
      expect(shown(core, openRecalls)).toEqual(OPEN);
    }
  });

  it("kennt „noch nie geprüft“, einen Server ohne Rückrufe und Daten ohne passende Packungen", () => {
    expect(value(mock({ scenarios: ["recalls-first"] }).data.recalls)).toEqual(NO_RECALLS);
    expect(value(mock({ scenarios: ["recalls-none"] }).data.recalls)).toBeNull();
    expect(value(mock({ scenarios: ["server-before-080"] }).data.recalls)).toBeNull();
    expect(value(mock({ scenarios: ["empty", "recalls"] }).data.recalls)?.hits).toEqual([]);
    expect(MOCK_SCENARIOS.filter((name) => name.startsWith("recalls"))).toEqual(["recalls", "recalls-first", "recalls-unreachable", "recalls-format", "recalls-none"]);
  });
});

describe("Nicht betroffen und der Schalter", () => {
  it("blendet aus und zeigt wieder, auch ohne Verbindung; ohne Wirkung zählt es nicht als Änderung", async () => {
    const core = mock({ scenarios: ["recalls", "offline"] });
    const pending = () => value(core.sync.status).pending;
    const before = pending();
    const [first] = openRecalls(value(core.data.recalls), value(core.data.packages));
    const ids = first?.packages.map((pkg) => pkg.id) ?? [];
    const key = first?.hit.key ?? "";
    await core.recalls.dismiss(key, ids, true);
    expect(shown(core, openRecalls)).toEqual(OPEN.slice(1));
    expect(pending()).toBe(before + 1);
    await core.recalls.dismiss(key, ids, true);
    await core.recalls.dismiss("1111111111111111", ids, true);
    expect(pending()).toBe(before + 1);
    await core.recalls.dismiss(key, ids, false);
    expect(shown(core, openRecalls)).toEqual(OPEN);
    expect(pending()).toBe(before + 2);
    await expect(core.recalls.dismiss("x", ids, true)).rejects.toMatchObject({ code: "invalid" });
    await expect(core.recalls.dismiss(key, [], true)).rejects.toMatchObject({ code: "invalid" });
  });

  it("ist mit dem Schalter sofort leer und danach wieder da; mit features-off von Anfang an", async () => {
    const core = mock({ scenarios: ["recalls", "offline"] });
    const before = value(core.data.recalls);
    await core.settings.update({ recalls_enabled: false });
    expect(value(core.data.recalls)).toEqual(NO_RECALLS);
    await core.settings.update({ recalls_enabled: true });
    expect(value(core.data.recalls)).toBe(before);

    const off = mock({ scenarios: ["recalls", "features-off"] });
    expect(value(off.data.recalls)).toEqual(NO_RECALLS);
    await off.settings.update({ recalls_enabled: true });
    expect(shown(off, openRecalls)).toEqual(OPEN);
    const none = mock({ scenarios: ["recalls-none", "features-off"] });
    expect(value(none.data.recalls)).toBeNull();
  });

  it("nimmt einen eigenen Stand (setRecalls) und eigene Daten", () => {
    const core = mock();
    const listener = vi.fn();
    core.data.recalls.subscribe(listener);
    const state: RecallState = { ...NO_RECALLS, checked_at: NOW.toISOString(), reports: 24, compared: 20, more: 3 };
    core.control.setRecalls(state);
    expect(value(core.data.recalls)).toBe(state);
    core.control.setRecalls(null);
    expect(value(core.data.recalls)).toBeNull();
    expect(listener).toHaveBeenCalledTimes(2);
    expect(value(mock({ data: { ...createSampleData(NOW), recalls: state } }).data.recalls)).toBe(state);
  });
});
