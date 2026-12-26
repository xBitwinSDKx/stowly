/**
 * Wann die App von selbst nachsieht, ob dieses Gerät die Drucker erreicht (`DeliveryEngine.look`,
 * docs/etiketten.md, 4.2; seit 0.9.0):
 *
 * - auf einen Anlass hin sofort: beim Start, wenn die App wieder sichtbar wird, wenn der Server
 *   erreichbar wird oder wegfällt (oft ein anderes WLAN), wenn sich die Erlaubnis des Browsers für
 *   das lokale Netzwerk ändert, wenn ein Drucker neu oder über andere Angaben erreichbar ist, und
 *   auf Wunsch (`printers.refresh`). Lohnt es sich, noch einmal nach 5 und nach 15 Sekunden: Ein
 *   Handy ist nach dem Aufwachen womöglich noch nicht wieder im WLAN;
 * - im Takt alle 5 Minuten, solange die App sichtbar ist, ohne solche Wiederholungen.
 *
 * Es läuft nie mehr als eine Runde zugleich; ein Anlass währenddessen führt zu genau einer danach.
 * Im Hintergrund fragt die App nicht.
 *
 * Wie der Zeitplan des Zustellens kennt diese Klasse weder `window` noch den Store.
 */
import { DEFAULT_TIMERS, type SchedulerTimers } from "../sync/scheduler";
import type { LookKind } from "./engine";

/** Wartezeiten vor den Wiederholungen nach einem Anlass. */
export const LOOK_REPEAT_DELAYS_MS: readonly number[] = [5_000, 15_000];
export const LOOK_INTERVAL_MS = 5 * 60_000;

export interface PrinterWatchDeps {
  /** Eine Runde: fragt die Drucker und sagt, ob sich eine Wiederholung lohnt. Wirft nicht. */
  look(kind: LookKind): Promise<boolean>;
  /** Ist die App sichtbar? */
  isVisible(): boolean;
  timers?: SchedulerTimers;
  /** false: Es wird nie von selbst gefragt, nur über `refresh()`. Vorgabe true. */
  auto?: boolean;
}

export class PrinterWatch {
  private readonly timers: SchedulerTimers;
  private readonly automatic: boolean;
  private running = false;
  /** Anlässe seit dem Beginn der laufenden Runde; sie warten auf die nächste. */
  private waiting: (() => void)[] = [];
  /** Die nächste Wiederholung oder der Takt. */
  private timer: unknown = null;
  private stopped = false;

  constructor(private readonly deps: PrinterWatchDeps) {
    this.timers = deps.timers ?? DEFAULT_TIMERS;
    this.automatic = deps.auto ?? true;
  }

  /** Beendet Takt und Wiederholungen. Eine laufende Runde läuft zu Ende. */
  stop(): void {
    this.stopped = true;
    this.clearTimer();
  }

  /** Ein Anlass, von selbst nachzufragen. Ohne Wirkung im Hintergrund und mit `auto: false`. */
  kick(): void {
    if (this.automatic) {
      void this.refresh();
    }
  }

  /** Fragt jetzt nach. Erfüllt sich nach einer Runde, die danach begonnen hat; im Hintergrund sofort und ohne Runde. */
  refresh(): Promise<void> {
    if (this.stopped || !this.deps.isVisible()) {
      return Promise.resolve();
    }
    return new Promise<void>((resolve) => {
      this.waiting.push(resolve);
      if (!this.running) {
        void this.round("occasion", LOOK_REPEAT_DELAYS_MS);
      }
    });
  }

  /** Die App ist sichtbar geworden oder in den Hintergrund gegangen. */
  notifyVisibility(visible: boolean): void {
    if (visible) {
      this.kick();
    } else {
      this.clearTimer();
    }
  }

  private async round(kind: LookKind, repeats: readonly number[]): Promise<void> {
    this.clearTimer();
    this.running = true;
    const served = this.waiting.splice(0);
    const worthwhile = await this.deps.look(kind);
    this.running = false;
    const active = !this.stopped && this.deps.isVisible();
    const again = active && this.waiting.length > 0;
    for (const resolve of again ? served : [...served, ...this.waiting.splice(0)]) {
      resolve();
    }
    if (again) {
      void this.round("occasion", LOOK_REPEAT_DELAYS_MS);
    } else if (active && this.automatic) {
      const [delay = LOOK_INTERVAL_MS, ...rest] = worthwhile ? repeats : [];
      this.timer = this.timers.set(() => {
        this.timer = null;
        void this.round("repeat", rest);
      }, delay);
    }
  }

  private clearTimer(): void {
    if (this.timer !== null) {
      this.timers.clear(this.timer);
      this.timer = null;
    }
  }
}
