import { describe, expect, it } from "vitest";

import { NO_RECALLS, type RecallHit, type RecallState } from "@/contract";

import { checkedText, dismissedText, matchText, moreToCome, problemText, reportFacts, reportUrl } from "./recallTexts";

const HIT: RecallHit = {
  key: "0123456789abcdef",
  level: "check",
  basis: "name",
  title: "Musterhof Haferflocken, 500 g",
  url: "https://www.lebensmittelwarnung.de/DE/Meldungen/beispiel.html",
  date: "2026-12-24",
  reason: "Fremdkörper",
  manufacturer: "Beispielkost GmbH, Musterstadt",
  best_before: "23.03.2027",
  lots: "L 2618 A",
  package_ids: ["A2B3C", "D4E5F"],
  dismissed_ids: [],
};

const TODAY = "2026-12-26";
/** Uhrzeit des Geräts: So hängt nichts davon ab, wo der Test läuft. */
const at = (day: number, month = 12, year = 2026) => new Date(year, month - 1, day, 17, 42).toISOString();
const state = (changes: Partial<RecallState>): RecallState => ({ ...NO_RECALLS, checked_at: at(26), reports: 233, compared: 210, ...changes });

describe("matchText", () => {
  it("nennt beim Rückruf Barcode und MHD, die Charge nur, wenn die Meldung eine nennt", () => {
    expect(matchText({ ...HIT, level: "recall", basis: "barcode" })).toBe("Barcode und MHD stehen in der Meldung. Bitte die Charge mit der auf der Packung vergleichen.");
    expect(matchText({ ...HIT, level: "recall", basis: "barcode", lots: null })).toBe("Barcode und MHD stehen in der Meldung.");
  });

  it("nennt beim Namen, was die Packung zeigt, und nichts, was die Meldung verschweigt", () => {
    expect(matchText(HIT)).toBe("Name und MHD passen zur Meldung. Hersteller und Charge zeigen, ob deine Packung gemeint ist.");
    expect(matchText({ ...HIT, lots: null })).toBe("Name und MHD passen zur Meldung. Der Hersteller zeigt, ob deine Packung gemeint ist.");
    expect(matchText({ ...HIT, manufacturer: null })).toBe("Name und MHD passen zur Meldung. Die Charge zeigt, ob deine Packung gemeint ist.");
    expect(matchText({ ...HIT, manufacturer: null, lots: null })).toBe("Name und MHD passen zur Meldung. Ob deine Packung gemeint ist, bitte in der Meldung nachsehen.");
  });

  it("schickt beim Barcode zur Packung, wenn die Meldung ein MHD nennt, sonst in die Meldung", () => {
    expect(matchText({ ...HIT, basis: "barcode" })).toBe("Der Barcode steht in der Meldung. Ob das MHD betroffen ist, bitte auf der Packung nachsehen.");
    expect(matchText({ ...HIT, basis: "barcode", best_before: null })).toBe("Der Barcode steht in der Meldung. Ob deine Packung gemeint ist, bitte in der Meldung nachsehen.");
  });
});

describe("reportFacts", () => {
  it("nennt Grund, Hersteller, MHD und Charge und lässt weg, was fehlt", () => {
    expect(reportFacts(HIT)).toEqual([
      { label: "Grund", text: "Fremdkörper" },
      { label: "Hersteller", text: "Beispielkost GmbH, Musterstadt" },
      { label: "MHD", text: "23.03.2027" },
      { label: "Charge", text: "L 2618 A" },
    ]);
    expect(reportFacts({ ...HIT, manufacturer: null, lots: null }).map((fact) => fact.label)).toEqual(["Grund", "MHD"]);
    expect(reportFacts({ reason: null, manufacturer: null, best_before: null, lots: null })).toEqual([]);
  });
});

describe("reportUrl", () => {
  it("führt nur zum Portal", () => {
    expect(reportUrl(HIT)).toBe(HIT.url);
    for (const url of [
      "",
      "http://www.lebensmittelwarnung.de/DE/Meldungen/beispiel.html",
      "https://www.lebensmittelwarnung.de.example.org/beispiel.html",
      "https://www.lebensmittelwarnung.de@example.org/beispiel.html",
      "https://example.org/https://www.lebensmittelwarnung.de/",
      "javascript:alert(1)//https://www.lebensmittelwarnung.de/",
    ]) {
      expect(reportUrl({ url }), url).toBeNull();
    }
  });
});

describe("checkedText", () => {
  it("sagt, wann zuletzt geprüft wurde und wie viele Meldungen sich vergleichen ließen", () => {
    const rest = "210 von 233 Meldungen ließen sich vergleichen, die übrigen nennen kein lesbares MHD. Kein Hinweis heißt nicht, dass es keinen Rückruf gibt.";
    expect(checkedText(state({}), TODAY, true)).toBe(`Rückrufe zuletzt geprüft: heute, 17:42. ${rest}`);
    expect(checkedText(state({ checked_at: at(25) }), TODAY, true)).toBe(`Rückrufe zuletzt geprüft: gestern, 17:42. ${rest}`);
    expect(checkedText(state({ checked_at: at(24) }), TODAY, true)).toBe(`Rückrufe zuletzt geprüft: 24.12.2026, 17:42. ${rest}`);
    // Geht die Uhr des Geräts nach, steht das Datum da.
    expect(checkedText(state({ checked_at: at(27) }), TODAY, true)).toBe(`Rückrufe zuletzt geprüft: 27.12.2026, 17:42. ${rest}`);
  });

  it("spricht nicht von übrigen, wenn sich alle vergleichen ließen", () => {
    expect(checkedText(state({ compared: 233 }), TODAY, true)).toBe(
      "Rückrufe zuletzt geprüft: heute, 17:42. Alle 233 Meldungen ließen sich vergleichen. Kein Hinweis heißt nicht, dass es keinen Rückruf gibt.",
    );
  });

  it("sagt vor dem ersten Mal, wann es so weit ist", () => {
    expect(checkedText(NO_RECALLS, TODAY, true)).toBe("Rückrufe prüft Stowly zum ersten Mal zwischen 8 und 21 Uhr.");
    expect(checkedText(NO_RECALLS, TODAY, false)).toBe("Rückrufe prüft Stowly, sobald etwas eingelagert ist.");
  });

  it("schweigt, wenn schon der erste Versuch scheiterte: Das sagt die Störung", () => {
    expect(checkedText({ ...NO_RECALLS, problem: "unreachable" }, TODAY, true)).toBeNull();
    expect(checkedText({ ...NO_RECALLS, problem: "format" }, TODAY, false)).toBeNull();
  });
});

describe("problemText", () => {
  it("nennt die Störung und seit wann, mit dem Tag des letzten Erfolgs", () => {
    expect(problemText(state({}))).toBeNull();
    expect(problemText(state({ checked_at: at(24), problem: "unreachable" }))).toBe(
      "Stowly erreicht lebensmittelwarnung.de seit dem 24.12. nicht. Bisherige Hinweise bleiben stehen.",
    );
    expect(problemText({ ...NO_RECALLS, problem: "unreachable" })).toBe("Stowly erreicht lebensmittelwarnung.de nicht; Rückrufe werden gerade nicht geprüft.");
    expect(problemText(state({ problem: "format" }))).toBe(
      "Die Liste von lebensmittelwarnung.de sieht anders aus als erwartet; Rückrufe werden gerade nicht geprüft. Bitte nach einem Update von Stowly sehen.",
    );
  });
});

describe("moreToCome", () => {
  const dismissed = { ...HIT, dismissed_ids: HIT.package_ids };

  it("kündigt weitere Hinweise an, solange alle gezeigten offen sind", () => {
    expect(moreToCome({ hits: [HIT, { ...HIT, dismissed_ids: ["A2B3C"] }], more: 3 })).toBe(true);
    expect(moreToCome({ hits: [HIT], more: 0 })).toBe(false);
  });

  it("zählt ausgeblendete nicht: Steht einer von ihnen da, sind auch die übrigen ausgeblendet", () => {
    expect(moreToCome({ hits: [HIT, dismissed], more: 3 })).toBe(false);
  });
});

describe("dismissedText", () => {
  it("nennt die Zahl", () => {
    expect(dismissedText(1)).toBe("1 Hinweis ausgeblendet.");
    expect(dismissedText(3)).toBe("3 Hinweise ausgeblendet.");
  });
});
