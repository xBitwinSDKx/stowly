/**
 * Was das Drucker-Symbol im Rahmen sagt: Zustand, Beschriftung und Satz je Drucker, mehrere Drucker in
 * einem Symbol, und welche Etiketten zählen.
 */
import { describe, expect, it } from "vitest";

import type { Printer, PrinterContact, PrinterStatus, PrintJob } from "@/contract";
import { createSampleData, DEVICE_IDS } from "@/mock";

import { viewJob, type PrintData } from "./jobs";
import { summarizeReach } from "./reach";

const NOW = Date.parse("2026-11-13T12:00:00.000Z");
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
const ago = (ms: number) => new Date(NOW - ms).toISOString();

const sample = createSampleData();
const printers = new Map(["Keller", "Küche", "Büro"].map((name): [string, Printer] => [name, { ...(sample.printers[0] as Printer), id: name, name }]));
const data: PrintData = { printers, zones: new Map(), packages: new Map(), products: new Map(), settings: null };

/** Der letzte Kontakt zu einem Drucker; `reached`: vor so vielen Millisekunden erreicht, null = nie. */
function contact(printer: string, state: PrinterContact["state"], reached: number | null = 0): PrinterContact {
  return { printer_id: printer, state, problem: null, error: null, trouble: null, checked_at: state === null ? null : ago(0), reached_at: reached === null ? null : ago(reached) };
}

/** Ein Etikett dieses Geräts; ohne Angabe ausstehend. */
function label(printer: string | null, changes: Partial<PrintJob> = {}): PrintJob {
  return { ...(sample.printJobs[0] as PrintJob), printer_id: printer, state: "pending", device_id: DEVICE_IDS.current, ...changes };
}

function reach(contacts: PrinterContact[], labels: PrintJob[] = [], status: PrinterStatus[] = []) {
  const waiting = labels.map((job) => viewJob(job, data, DEVICE_IDS.current)).filter((view) => view.group === "waiting");
  return summarizeReach(contacts, { data, status: new Map(status.map((entry) => [entry.printer_id, entry])), waiting }, NOW);
}

describe("Zustand, Beschriftung und Satz", () => {
  const seen: PrinterStatus = { ...(sample.printerStatus[0] as PrinterStatus), printer_id: "Keller", observed_at: ago(2 * HOUR) };

  it.each<[string, PrinterContact, PrinterStatus[], string, string, string]>([
    ["bereit", contact("Keller", "ready"), [], "ready", "bereit", "„Keller“ ist erreichbar und bereit."],
    ["antwortet, ist aber nicht bereit", contact("Keller", "not_ready"), [], "not_ready", "nicht bereit", "„Keller“ antwortet, ist aber nicht bereit. Warum, steht unter Drucker."],
    [
      "gerade nicht erreichbar",
      contact("Keller", "unreachable", 2 * HOUR),
      [seen],
      "unreachable",
      "nicht erreichbar",
      "„Keller“ ist von diesem Gerät aus gerade nicht erreichbar. Zuletzt erreicht vor 2 Stunden.",
    ],
    [
      "seit genau sieben Tagen nicht erreicht",
      contact("Keller", "unreachable", 7 * DAY),
      [],
      "unreachable",
      "nicht erreichbar",
      "„Keller“ ist von diesem Gerät aus gerade nicht erreichbar. Zuletzt erreicht vor 7 Tagen.",
    ],
    ["seit über sieben Tagen nicht erreicht", contact("Keller", "unreachable", 7 * DAY + MINUTE), [seen], "unknown", "Zustand unbekannt", "Dieses Gerät hat „Keller“ zuletzt vor 7 Tagen erreicht."],
    [
      "nie erreicht, aber von einem anderen Gerät gesehen",
      contact("Keller", "unreachable", null),
      [seen],
      "unknown",
      "Zustand unbekannt",
      "Dieses Gerät hat „Keller“ noch nicht erreicht. Zuletzt gesehen vor 2 Stunden.",
    ],
    ["nie erreicht und nie gesehen", contact("Keller", null, null), [], "unknown", "Zustand unbekannt", "Dieses Gerät hat „Keller“ noch nicht erreicht."],
    ["noch nicht gefragt", contact("Keller", null, 12 * DAY), [seen], "unknown", "Zustand unbekannt", "Dieses Gerät hat „Keller“ zuletzt vor 12 Tagen erreicht."],
  ])("%s", (_name, entry, status, tone, text, detail) => {
    expect(reach([entry], [], status)).toEqual({ tone, label: text, detail, waiting: 0 });
  });

  it("ohne Drucker gibt es nichts zu sagen", () => {
    expect(reach([])).toBeNull();
  });
});

describe("Eigene Etiketten", () => {
  it("zählen in jedem Zustand, in dem sie noch auf den Drucker warten", () => {
    const labels = (["pending", "queued", "printing", "unknown", "failed", "printed"] as const).map((state) => label("Keller", { state }));
    expect(reach([contact("Keller", "unreachable", HOUR)], labels)).toMatchObject({ tone: "unreachable", waiting: 3 });
  });

  it.each(["not_ready", "unreachable", null] as const)("zählen, solange der Drucker nicht bereit ist (%s)", (state) => {
    expect(reach([contact("Keller", state)], [label("Keller")])).toMatchObject({ waiting: 1 });
  });

  it("zählen auch auf einem Gerät, das den Drucker nie erreicht", () => {
    expect(reach([contact("Keller", "unreachable", null)], [label("Keller")])).toMatchObject({ tone: "unknown", waiting: 1 });
  });

  it("zählen nicht, wenn der Drucker bereit ist: Dann gehen sie gerade hinaus", () => {
    expect(reach([contact("Keller", "ready")], [label("Keller")])).toMatchObject({ tone: "ready", waiting: 0 });
  });

  it("zählen nicht ohne Drucker, und fremde nie", () => {
    const labels = [label(null), label("Keller", { device_id: DEVICE_IDS.phone })];
    expect(reach([contact("Keller", "unreachable")], labels)).toMatchObject({ waiting: 0 });
  });
});

describe("Mehrere Drucker", () => {
  it("zeigt den besten Zustand und im Tooltip jeden in seiner Zeile", () => {
    const all = [contact("Keller", null, null), contact("Küche", "unreachable", HOUR), contact("Büro", "not_ready")];
    expect(reach(all)).toEqual({
      tone: "not_ready",
      label: "nicht bereit",
      detail: [
        "Dieses Gerät hat „Keller“ noch nicht erreicht.",
        "„Küche“ ist von diesem Gerät aus gerade nicht erreichbar. Zuletzt erreicht vor einer Stunde.",
        "„Büro“ antwortet, ist aber nicht bereit. Warum, steht unter Drucker.",
      ].join("\n"),
      waiting: 0,
    });
    expect(reach(all.slice(0, 2))).toMatchObject({ tone: "unreachable" });
    expect(reach([...all, contact("Küche", "ready")])).toMatchObject({ tone: "ready" });
  });

  it("zeigt den, auf den eigene Etiketten warten, auch wenn ein anderer bereit ist", () => {
    const all = [contact("Küche", "ready"), contact("Keller", "unreachable", HOUR), contact("Büro", "not_ready")];
    expect(reach(all, [label("Küche"), label("Keller"), label("Keller")])).toMatchObject({ tone: "unreachable", waiting: 2 });
    // Warten sie auf mehrere: die Summe, und von diesen wieder der beste Zustand.
    expect(reach(all, [label("Keller"), label("Keller"), label("Büro")])).toMatchObject({ tone: "not_ready", waiting: 3 });
  });
});
