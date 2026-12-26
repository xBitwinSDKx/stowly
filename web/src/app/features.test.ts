import { describe, expect, it } from "vitest";

import { featuresOf } from "./features";

describe("featuresOf", () => {
  it("lässt alles an, solange die Schalter fehlen (Server vor 0.8.0, vor dem ersten Abgleich)", () => {
    const all = { cook: true, ai: true, shopping: true, stats: true, recalls: true };
    expect(featuresOf(undefined)).toEqual(all);
    expect(featuresOf(null)).toEqual(all);
    expect(featuresOf({})).toEqual(all);
  });

  it("folgt jedem Schalter einzeln", () => {
    expect(featuresOf({ shopping_enabled: false })).toEqual({ cook: true, ai: true, shopping: false, stats: true, recalls: true });
    expect(featuresOf({ stats_enabled: false })).toEqual({ cook: true, ai: true, shopping: true, stats: false, recalls: true });
    expect(featuresOf({ ai_enabled: false })).toEqual({ cook: true, ai: false, shopping: true, stats: true, recalls: true });
    expect(featuresOf({ recalls_enabled: false })).toEqual({ cook: true, ai: true, shopping: true, stats: true, recalls: false });
  });

  it("schaltet die KI mit „Was koche ich?“ ab, auch wenn ihr eigener Schalter an ist", () => {
    expect(featuresOf({ cook_enabled: false, ai_enabled: true })).toEqual({ cook: false, ai: false, shopping: true, stats: true, recalls: true });
  });
});
