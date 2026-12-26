/**
 * Wann die App von selbst nach ihren Druckern sieht (watch.ts), mit Zeitgebern von Hand und Runden, die der Test
 * selbst beendet. Was eine Runde fragt und welche Anlässe es gibt, prüft contacts.test.ts.
 */
import { describe, expect, it } from "vitest";

import type { LookKind } from "./engine";
import { LOOK_INTERVAL_MS, PrinterWatch } from "./watch";

function setup(options: { auto?: boolean } = {}) {
  const pending = new Map<number, { delay: number; callback: () => void }>();
  const rounds: LookKind[] = [];
  let next = 1;
  let visible = true;
  let finishRound: ((worthwhile: boolean) => void) | null = null;
  const watch = new PrinterWatch({
    look: (kind) => {
      expect(finishRound, "zwei Runden nebeneinander").toBeNull();
      rounds.push(kind);
      return new Promise((resolve) => {
        finishRound = resolve;
      });
    },
    isVisible: () => visible,
    timers: {
      set(callback, delayMs) {
        const handle = next;
        next += 1;
        pending.set(handle, { delay: delayMs, callback });
        return handle;
      },
      clear: (handle) => pending.delete(handle as number),
    },
    ...options,
  });
  return {
    watch,
    /** Die Runden bisher. */
    rounds,
    delays: () => [...pending.values()].map((entry) => entry.delay),
    /** Beendet die laufende Runde und lässt laufen, was darauf wartet. */
    async finish(worthwhile = false) {
      expect(finishRound, "keine Runde läuft").not.toBeNull();
      finishRound?.(worthwhile);
      finishRound = null;
      await settled();
    },
    /** Der einzige Zeitgeber läuft ab. */
    fire() {
      const [entry] = [...pending];
      expect(pending.size).toBe(1);
      pending.clear();
      entry?.[1].callback();
    },
    setVisible(value: boolean) {
      visible = value;
      watch.notifyVisibility(value);
    },
  };
}

/** Lässt die erfüllten Versprechen weiterlaufen. */
async function settled(): Promise<void> {
  for (let step = 0; step < 10; step += 1) {
    await Promise.resolve();
  }
}

/** Ist das Versprechen schon erfüllt? */
async function isDone(promise: Promise<void>): Promise<boolean> {
  let done = false;
  void promise.then(() => {
    done = true;
  });
  await settled();
  return done;
}

describe("Ein Anlass", () => {
  it("fragt sofort; lohnt es sich, noch einmal nach 5 und nach 15 Sekunden, dann nur noch im Takt", async () => {
    const { watch, rounds, delays, finish, fire } = setup();
    watch.kick();
    expect(rounds).toEqual(["occasion"]);
    expect(delays()).toEqual([]);
    await finish(true);
    expect(delays()).toEqual([5_000]);
    fire();
    await finish(true);
    expect(delays()).toEqual([15_000]);
    fire();
    await finish(true);
    expect(delays()).toEqual([LOOK_INTERVAL_MS]);
    expect(rounds).toEqual(["occasion", "repeat", "repeat"]);
  });

  it("wiederholt nicht, sobald es sich nicht mehr lohnt", async () => {
    const { watch, delays, finish, fire } = setup();
    watch.kick();
    await finish(true);
    fire();
    await finish(false);
    expect(delays()).toEqual([LOOK_INTERVAL_MS]);
  });

  it("beginnt von vorn, auch mitten in den Wiederholungen", async () => {
    const { watch, rounds, delays, finish, fire } = setup();
    watch.kick();
    await finish(true);
    fire();
    await finish(true);
    expect(delays()).toEqual([15_000]);
    watch.kick();
    expect(delays()).toEqual([]);
    await finish(true);
    expect(delays()).toEqual([5_000]);
    expect(rounds).toEqual(["occasion", "repeat", "occasion"]);
  });

  it("wartet auf die laufende Runde; mehrere währenddessen führen zu genau einer danach", async () => {
    const { watch, rounds, delays, finish, fire } = setup();
    watch.kick();
    watch.kick();
    watch.kick();
    expect(rounds).toEqual(["occasion"]);
    await finish(true);
    // Die Wiederholung entfällt: Die neue Runde läuft schon.
    expect(rounds).toEqual(["occasion", "occasion"]);
    expect(delays()).toEqual([]);
    await finish();
    expect(rounds).toHaveLength(2);
    expect(delays()).toEqual([LOOK_INTERVAL_MS]);

    // Auch während einer Runde des Taktes.
    fire();
    watch.kick();
    await finish();
    expect(rounds).toEqual(["occasion", "occasion", "repeat", "occasion"]);
  });
});

describe("Der Takt", () => {
  it("fragt alle 5 Minuten und wiederholt nie", async () => {
    const { watch, rounds, delays, finish, fire } = setup();
    watch.kick();
    await finish();
    for (let turn = 0; turn < 3; turn += 1) {
      expect(delays()).toEqual([LOOK_INTERVAL_MS]);
      fire();
      await finish(true);
    }
    expect(LOOK_INTERVAL_MS).toBe(300_000);
    expect(rounds).toEqual(["occasion", "repeat", "repeat", "repeat"]);
  });
});

describe("Im Hintergrund", () => {
  it("enden Takt und Wiederholungen, und ein Anlass bewirkt nichts; sichtbar beginnt es von vorn", async () => {
    const { watch, rounds, delays, finish, setVisible } = setup();
    watch.kick();
    await finish(true);
    expect(delays()).toEqual([5_000]);
    setVisible(false);
    expect(delays()).toEqual([]);
    watch.kick();
    expect(rounds).toHaveLength(1);

    setVisible(true);
    expect(rounds).toEqual(["occasion", "occasion"]);
    await finish();
    expect(delays()).toEqual([LOOK_INTERVAL_MS]);
    setVisible(false);
    expect(delays()).toEqual([]);
  });

  it("merkt sich eine Runde, die beim Verbergen lief, nichts vor", async () => {
    const { watch, rounds, delays, finish, setVisible } = setup();
    watch.kick();
    const asked = watch.refresh();
    setVisible(false);
    await finish(true);
    expect(rounds).toHaveLength(1);
    expect(delays()).toEqual([]);
    // Wer auf eine Runde danach wartet, wartet nicht ewig.
    expect(await isDone(asked)).toBe(true);
  });
});

describe("Auf Wunsch (refresh)", () => {
  it("erfüllt sich nach der Runde", async () => {
    const { watch, finish } = setup();
    const asked = watch.refresh();
    expect(await isDone(asked)).toBe(false);
    await finish(true);
    expect(await isDone(asked)).toBe(true);
  });

  it("wartet während einer laufenden Runde auf die nächste", async () => {
    const { watch, rounds, finish } = setup();
    const first = watch.refresh();
    const second = watch.refresh();
    const third = watch.refresh();
    await finish();
    expect(await isDone(first)).toBe(true);
    expect(await isDone(second)).toBe(false);
    await finish();
    expect(await isDone(second)).toBe(true);
    expect(await isDone(third)).toBe(true);
    expect(rounds).toHaveLength(2);
  });

  it("fragt auch ohne selbsttätigen Betrieb, dann aber ohne Wiederholung und Takt", async () => {
    const { watch, rounds, delays, finish, setVisible } = setup({ auto: false });
    watch.kick();
    setVisible(false);
    setVisible(true);
    expect(rounds).toEqual([]);
    const asked = watch.refresh();
    await finish(true);
    expect(await isDone(asked)).toBe(true);
    expect(rounds).toEqual(["occasion"]);
    expect(delays()).toEqual([]);
  });

  it("fragt im Hintergrund und nach dem Beenden nicht, erfüllt sich aber", async () => {
    const { watch, rounds, delays, finish, setVisible } = setup();
    setVisible(false);
    expect(await isDone(watch.refresh())).toBe(true);
    setVisible(true);
    watch.stop();
    // Die laufende Runde endet noch, ohne etwas vorzumerken.
    await finish(true);
    expect(delays()).toEqual([]);
    watch.kick();
    expect(await isDone(watch.refresh())).toBe(true);
    expect(rounds).toHaveLength(1);
  });
});
