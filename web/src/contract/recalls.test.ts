/** Hinweise auf Rückrufe: offen, ausgeblendet, höchste Stufe je Packung und was „Nicht betroffen“ ändert. */
import { describe, expect, it } from "vitest";

import type { RecallHit, RecallState } from "./api.gen";
import { checkRecallDismiss } from "./input";
import { dismissedRecalls, dismissRecall, NO_RECALLS, openRecalls, recallChanges, recallLevels, shownRecalls } from "./recalls";

const OATS = "a1b2c3d4e5f60718";
const TUNA = "0f1e2d3c4b5a6978";

function hit(key: string, packageIds: string[], changes: Partial<RecallHit> = {}): RecallHit {
  return {
    key,
    level: "check",
    basis: "name",
    title: "Beispielkost ruft Haferflocken zurück",
    url: "https://www.lebensmittelwarnung.de/DE/Meldungen/beispiel-haferflocken.html",
    date: "2026-11-12",
    reason: null,
    manufacturer: null,
    best_before: null,
    lots: null,
    package_ids: packageIds,
    dismissed_ids: [],
    ...changes,
  };
}

function state(...hits: RecallHit[]): RecallState {
  return { checked_at: "2026-11-13T16:42:08.120Z", problem: null, reports: 233, compared: 210, hits, more: 0 };
}

const pkg = (id: string, removedAt: string | null = null) => ({ id, removed_at: removedAt });
/** Je Hinweis der Schlüssel und die IDs der Packungen. */
const short = (matches: readonly { hit: RecallHit; packages: readonly { id: string }[] }[]) => matches.map((match) => [match.hit.key, ...match.packages.map((entry) => entry.id)]);

describe("Hinweise und Bestand", () => {
  const packages = [pkg("A0001"), pkg("A0002"), pkg("A0003", "2026-11-13T10:00:00.000Z"), pkg("B0001")];

  it("nennt offen, was im Bestand und nicht ausgeblendet ist, in der Reihenfolge von package_ids", () => {
    const recalls = state(hit(OATS, ["A0002", "A0003", "A0001"]), hit(TUNA, ["B0001", "WEG01"]));
    // A0003 ist entnommen, WEG01 kennt dieses Gerät nicht.
    expect(short(openRecalls(recalls, packages))).toEqual([
      [OATS, "A0002", "A0001"],
      [TUNA, "B0001"],
    ]);
    expect(openRecalls(recalls, packages)[0]?.packages[0]).toBe(packages[1]);
    expect(dismissedRecalls(recalls, packages)).toEqual([]);
  });

  it("trennt Ausgeblendetes je Packung und lässt Hinweise ohne Packung weg", () => {
    const recalls = state(hit(OATS, ["A0001", "A0002"], { dismissed_ids: ["A0001"] }), hit(TUNA, ["B0001"], { dismissed_ids: ["B0001"] }), hit("1111111111111111", ["A0003"]));
    expect(short(openRecalls(recalls, packages))).toEqual([[OATS, "A0002"]]);
    expect(short(dismissedRecalls(recalls, packages))).toEqual([
      [OATS, "A0001"],
      [TUNA, "B0001"],
    ]);
  });

  it("liefert je Packung die höchste offene Stufe, gleich in welcher Reihenfolge", () => {
    const check = hit(TUNA, ["A0001", "A0002"]);
    const recall = hit(OATS, ["A0002", "B0001"], { level: "recall", dismissed_ids: ["B0001"] });
    const expected = new Map([["A0001", "check"], ["A0002", "recall"]]);
    expect(recallLevels(state(check, recall), packages)).toEqual(expected);
    expect(recallLevels(state(recall, check), packages)).toEqual(expected);
    // Ausgeblendet ist nur der Hinweis der höheren Stufe: Der andere zählt weiter.
    expect(recallLevels(state({ ...recall, dismissed_ids: ["A0002"] }, check), packages).get("A0002")).toBe("check");
  });

  it("nimmt null und undefined als nichts", () => {
    const recalls = state(hit(OATS, ["A0001"]));
    for (const none of [null, undefined]) {
      expect(openRecalls(none, packages)).toEqual([]);
      expect(openRecalls(recalls, none)).toEqual([]);
      expect(dismissedRecalls(none, packages)).toEqual([]);
      expect(dismissedRecalls(recalls, none)).toEqual([]);
      expect(recallLevels(none, packages)).toEqual(new Map());
      expect(recallLevels(recalls, none)).toEqual(new Map());
    }
  });

  it("ist mit ausgeschaltetem Schalter leer; ein fehlender Schalter gilt als an, und null bleibt null", () => {
    const recalls = state(hit(OATS, ["A0001"]));
    expect(shownRecalls(recalls, false)).toBe(NO_RECALLS);
    expect(NO_RECALLS).toMatchObject({ checked_at: null, problem: null, hits: [] });
    expect(shownRecalls(recalls, true)).toBe(recalls);
    expect(shownRecalls(recalls, undefined)).toBe(recalls);
    expect(shownRecalls(null, false)).toBeNull();
  });
});

describe("„Nicht betroffen“ und wieder zeigen", () => {
  const recalls = state(hit(OATS, ["A0001", "A0002", "A0003"], { dismissed_ids: ["A0002"] }), hit(TUNA, ["B0001"]));

  it("ändert nur Packungen des Hinweises mit diesem Schlüssel", () => {
    const hidden = dismissRecall(recalls, OATS, ["A0003", "A0001", "B0001"], true);
    expect(hidden?.hits.map((entry) => entry.dismissed_ids)).toEqual([["A0001", "A0002", "A0003"], []]);
    expect(dismissRecall(hidden, OATS, ["A0002"], false)?.hits[0]?.dismissed_ids).toEqual(["A0001", "A0003"]);
    // Die Vorlage bleibt, wie sie war.
    expect(recalls.hits[0]?.dismissed_ids).toEqual(["A0002"]);
  });

  it("lässt den Stand, wie er ist, wenn sich nichts ändert", () => {
    expect(dismissRecall(recalls, OATS, ["A0002"], true)).toBe(recalls);
    expect(dismissRecall(recalls, OATS, ["A0001"], false)).toBe(recalls);
    expect(dismissRecall(recalls, OATS, ["B0001"], true)).toBe(recalls);
    expect(dismissRecall(recalls, "1111111111111111", ["A0001"], true)).toBe(recalls);
    expect(dismissRecall(null, OATS, ["A0001"], true)).toBeNull();
  });

  it("gilt für jeden Hinweis derselben Meldung", () => {
    // Eine Packung trifft über den Barcode, eine andere nur über den Namen: zwei Hinweise, ein Schlüssel.
    const twice = state(hit(OATS, ["A0001"], { level: "recall", basis: "barcode" }), hit(OATS, ["A0002"]));
    expect(recallChanges(twice, OATS, ["A0001", "A0002"], true)).toEqual(["A0001", "A0002"]);
    expect(dismissRecall(twice, OATS, ["A0001", "A0002"], true)?.hits.map((entry) => entry.dismissed_ids)).toEqual([["A0001"], ["A0002"]]);
  });

  it("nennt nur die Packungen, an denen sich etwas ändert", () => {
    expect(recallChanges(recalls, OATS, ["A0001", "A0002", "B0001"], true)).toEqual(["A0001"]);
    expect(recallChanges(recalls, OATS, ["A0001", "A0002"], false)).toEqual(["A0002"]);
    expect(recallChanges(null, OATS, ["A0001"], true)).toEqual([]);
  });

  it("zeigt auch einen Hinweis wieder, den der Server gerade nicht nennt, aber nur, wenn er welche weglässt", () => {
    const unknown = "1111111111111111";
    expect(recallChanges({ ...recalls, more: 1 }, unknown, ["A0001"], false)).toEqual(["A0001"]);
    expect(recallChanges({ ...recalls, more: 1 }, unknown, ["A0001"], true)).toEqual([]);
    expect(recallChanges(recalls, unknown, ["A0001"], false)).toEqual([]);
    // Was er nennt, ändert sich wie sonst.
    expect(recallChanges({ ...recalls, more: 1 }, OATS, ["A0001", "A0002"], false)).toEqual(["A0002"]);
  });
});

describe("Prüfung vor dem Befehl", () => {
  it("verlangt den Schlüssel einer Meldung und 1 bis 500 Packungs-IDs, jede einmal", () => {
    expect(checkRecallDismiss(OATS, ["A0001", "A0002", "A0001"])).toEqual(["A0001", "A0002"]);
    for (const key of ["", "A1B2C3D4E5F60718", "a1b2c3d4e5f6071", `${OATS}0`, "g1b2c3d4e5f60718", 7, null]) {
      expect(() => checkRecallDismiss(key, ["A0001"]), String(key)).toThrow("Kein gültiger Schlüssel einer Meldung.");
    }
    const tooMany = Array.from({ length: 501 }, (_, n) => String(n).padStart(5, "0"));
    expect(checkRecallDismiss(OATS, tooMany.slice(1))).toHaveLength(500);
    for (const ids of [[], tooMany, ["kurz"], [null], "A0001", undefined]) {
      expect(() => checkRecallDismiss(OATS, ids), JSON.stringify(ids)?.slice(0, 40)).toThrow("Erwartet sind 1 bis 500 gültige Packungs-IDs.");
    }
  });
});
