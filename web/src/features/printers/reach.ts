/**
 * Erreicht dieses Gerät den Drucker gerade? Für das Symbol neben der Wolke und die Zeile „Drucker“ im
 * Menü (seit 0.9.0), aus dem letzten eigenen Kontakt (`core.printers.contacts`).
 *
 * Die Form des Symbols zeigt den Zustand, die Farbe nur, dass etwas zu tun ist: `waiting` zählt die
 * eigenen Etiketten, die auf einen Drucker warten, der nicht bereit ist. Wer seinen Drucker selten
 * einschaltet, sieht so keine Warnung ohne Grund.
 *
 * Liegt wie jobs.ts im Hauptpaket und holt deshalb nichts aus model.ts oder verdict.ts (siehe dort).
 */
import { useCore, useLive, type PrinterContact, type PrinterStatus } from "@/contract";
import { timeAgo, useNow } from "@/ui";

import { usePrinting, type Printing } from "./usePrinting";

/** Vom besten Zustand zum schlechtesten: Von mehreren Druckern zeigt das Symbol den besten. */
const TONES = ["ready", "not_ready", "unreachable", "unknown"] as const;
type ReachTone = (typeof TONES)[number];

const LABELS: Record<ReachTone, string> = {
  ready: "bereit",
  not_ready: "nicht bereit",
  unreachable: "nicht erreichbar",
  unknown: "Zustand unbekannt",
};

export interface PrinterReach {
  tone: ReachTone;
  /** Der Zustand in ein, zwei Wörtern. */
  label: string;
  /** Ein Satz je Drucker, jeder in seiner Zeile: der Tooltip. */
  detail: string;
  /** So viele eigene Etiketten warten auf einen Drucker, der nicht bereit ist. */
  waiting: number;
}

/** So lange sagt ein Fehlschlag etwas über den Drucker. Danach ist dieses Gerät wohl selbst meist woanders. */
const REACHED_WITHIN_MS = 7 * 86_400_000;

function describe({ state, reached_at }: PrinterContact, name: string, seen: PrinterStatus | undefined, now: number): Pick<PrinterReach, "tone" | "detail"> {
  if (state === "ready") {
    return { tone: "ready", detail: `„${name}“ ist erreichbar und bereit.` };
  }
  if (state === "not_ready") {
    return { tone: "not_ready", detail: `„${name}“ antwortet, ist aber nicht bereit. Warum, steht unter Drucker.` };
  }
  if (reached_at === null) {
    const last = seen ? ` Zuletzt gesehen ${timeAgo(seen.observed_at, now)}.` : "";
    return { tone: "unknown", detail: `Dieses Gerät hat „${name}“ noch nicht erreicht.${last}` };
  }
  if (state === "unreachable" && now - Date.parse(reached_at) <= REACHED_WITHIN_MS) {
    return { tone: "unreachable", detail: `„${name}“ ist von diesem Gerät aus gerade nicht erreichbar. Zuletzt erreicht ${timeAgo(reached_at, now)}.` };
  }
  return { tone: "unknown", detail: `Dieses Gerät hat „${name}“ zuletzt ${timeAgo(reached_at, now)} erreicht.` };
}

/**
 * Alle Drucker in einem Symbol: Warten eigene Etiketten auf einen, der nicht bereit ist, zeigt es diesen,
 * sonst den besten Zustand. null = es gibt keinen Drucker.
 */
export function summarizeReach(
  contacts: readonly PrinterContact[],
  { data, status, waiting }: Pick<Printing, "data" | "status" | "waiting">,
  now: number,
): PrinterReach | null {
  const printers = contacts.map((contact) => {
    const id = contact.printer_id;
    const printer = describe(contact, data.printers.get(id)?.name ?? "", status.get(id), now);
    const own = waiting.filter((view) => view.own && view.printer?.id === id).length;
    return { ...printer, waiting: printer.tone === "ready" ? 0 : own };
  });
  const blocked = printers.filter((printer) => printer.waiting > 0);
  const shown = blocked.length > 0 ? blocked : printers;
  const tone = TONES.find((candidate) => shown.some((printer) => printer.tone === candidate));
  if (tone === undefined) {
    return null;
  }
  return {
    tone,
    label: LABELS[tone],
    detail: printers.map((printer) => printer.detail).join("\n"),
    waiting: blocked.reduce((sum, printer) => sum + printer.waiting, 0),
  };
}

/** Der Zustand der Drucker für den Rahmen der App; null, solange es keinen gibt. */
export function usePrinterReach(): PrinterReach | null {
  const core = useCore();
  const contacts = useLive(core.printers.contacts);
  const printing = usePrinting();
  const now = useNow(60_000);
  return summarizeReach(contacts ?? [], printing, now);
}
