/**
 * Die Scan-Ansicht mit nachgebildetem Scanner (unter jsdom gibt es keine Kamera): was sie von
 * seinem Zustand zeigt, wann sie ihn anhält und weiterlaufen lässt und woran ihre Blätter hängen.
 */
import { readFileSync } from "node:fs";

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CoreProvider, ROUTES, type DevicePrefs, type ScanResult } from "@/contract";
import type { ScannerDiagnostics, ScannerOptions, ScannerState } from "@/core/scanner";
import { createMockCore, sampleBarcode } from "@/mock";
import { ToastProvider } from "@/ui/base";

import { ScanPage } from "./ScanPage";

const NOW = new Date("2026-11-13T10:00:00.000Z");

/** Ein Scanner ohne Kamera: Der Test setzt seinen Zustand und meldet Codes. */
const scanners = vi.hoisted(() => [] as { calls: string[]; options: ScannerOptions; zoomWorks: boolean; set(changes: Partial<ScannerState>): void; scan(result: ScanResult): void }[]);

vi.mock("@/core/scanner", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/core/scanner")>();
  class FakeScanner {
    readonly calls: string[] = [];
    zoomWorks = true;
    private value: ScannerState = {
      status: "running",
      error: null,
      engine: "worker",
      cameraId: "cam",
      cameras: [],
      torch: { available: false, on: false },
      zoom: null,
      picture_ready: true,
      wake_lock: false,
      too_small: false,
      rescan: false,
    };
    private readonly listeners = new Set<() => void>();
    readonly state = {
      get: () => this.value,
      subscribe: (listener: () => void) => {
        this.listeners.add(listener);
        return () => this.listeners.delete(listener);
      },
    };

    constructor(readonly options: ScannerOptions) {
      scanners.push(this);
    }

    set(changes: Partial<ScannerState>): void {
      this.value = { ...this.value, ...changes };
      for (const listener of [...this.listeners]) {
        listener();
      }
    }

    scan(result: ScanResult): void {
      this.options.onScan(result);
    }

    async start(): Promise<void> {
      this.calls.push("start");
    }
    stop(): void {
      this.calls.push("stop");
    }
    dispose(): void {
      this.calls.push("dispose");
    }
    pause(): void {
      this.calls.push("pause");
    }
    resume(): void {
      this.calls.push("resume");
    }
    async switchCamera(): Promise<void> {}
    async setTorch(): Promise<void> {}
    async setZoom(value: number): Promise<boolean> {
      this.calls.push(`zoom ${String(value)}`);
      return this.zoomWorks;
    }
    diagnostics(): ScannerDiagnostics {
      return {
        apple_mobile: true,
        engine: "worker",
        camera: "Rückkamera",
        camera_choice: "main_name",
        cameras: [],
        capabilities: null,
        settings: null,
        video: null,
        frame: null,
        display: null,
        sizes: [],
        nudges: 0,
        fps: null,
        starts: 1,
        paused: false,
        detect_ms: { last: null, average: null },
      };
    }
  }
  return { ...original, Scanner: FakeScanner };
});

async function setup(prefs: Partial<DevicePrefs> = {}) {
  const core = createMockCore({ latency: 0, now: () => NOW });
  await core.prefs.update(prefs);
  const router = createMemoryRouter([{ path: ROUTES.scan, element: <ScanPage /> }], { initialEntries: [ROUTES.scan] });
  render(
    <CoreProvider core={core}>
      <ToastProvider>
        <RouterProvider router={router} />
      </ToastProvider>
    </CoreProvider>,
  );
  return { core, user: userEvent.setup() };
}

async function scanner() {
  await waitFor(() => expect(scanners.length).toBeGreaterThan(0));
  const current = scanners.at(-1);
  if (!current) {
    throw new Error("Kein Scanner");
  }
  return current;
}

describe("Nach dem Dialog zum Einlagern", () => {
  it("hält die Auswertung an, solange der Dialog offen ist, und lässt sie danach weiterlaufen", async () => {
    const { user } = await setup();
    const fake = await scanner();
    act(() => fake.scan({ kind: "product", barcode: sampleBarcode(1) }));
    let dialog = await screen.findByRole("dialog", { name: "Einlagern" });
    await waitFor(() => expect(fake.calls.at(-1)).toBe("pause"));

    // Abbrechen: Es geht weiter.
    await user.click(within(dialog).getByRole("button", { name: "Schließen" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Einlagern" })).not.toBeInTheDocument());
    await waitFor(() => expect(fake.calls.at(-1)).toBe("resume"));

    // Einlagern: ebenso.
    act(() => fake.scan({ kind: "product", barcode: sampleBarcode(1) }));
    dialog = await screen.findByRole("dialog", { name: "Einlagern" });
    await waitFor(() => expect(fake.calls.at(-1)).toBe("pause"));
    await user.click(within(dialog).getByRole("button", { name: "Kein MHD" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Einlagern" })).not.toBeInTheDocument());
    await waitFor(() => expect(fake.calls.at(-1)).toBe("resume"));
  });

  it("sagt, dass kurzes Wegschwenken genügt, solange der Barcode von eben noch im Bild ist", async () => {
    await setup();
    const fake = await scanner();
    expect(await screen.findByText(/Barcode zum Einlagern/)).toBeInTheDocument();
    act(() => fake.set({ rescan: true }));
    expect(screen.getByText("Zum erneuten Scannen kurz wegschwenken")).toBeInTheDocument();
    expect(screen.queryByText(/Barcode zum Einlagern/)).not.toBeInTheDocument();
    act(() => fake.set({ rescan: false }));
    expect(screen.queryByText("Zum erneuten Scannen kurz wegschwenken")).not.toBeInTheDocument();
    expect(screen.getByText(/Barcode zum Einlagern/)).toBeInTheDocument();
  });
});

describe("Kamerabild und Rahmen (seit 0.9.0)", () => {
  const loading = () => screen.queryByRole("status", { name: "Die Kamera wird geöffnet" });

  it("zeigt die Ladeanzeige, bis das Kamerabild steht, dann Bild, Rahmen und Hinweis; bei einem Fehler statt ihrer den neuen Versuch", async () => {
    await setup();
    const fake = await scanner();
    act(() => fake.set({ picture_ready: false }));
    expect(loading()).toBeInTheDocument();
    expect(screen.queryByText(/Barcode zum Einlagern/)).not.toBeInTheDocument();
    expect(document.querySelector(".frame")).toBeNull();
    expect(document.querySelector("video")).toHaveClass("videoHidden");

    act(() => fake.set({ picture_ready: true }));
    expect(loading()).not.toBeInTheDocument();
    expect(screen.getByText(/Barcode zum Einlagern/)).toBeInTheDocument();
    expect(document.querySelector(".frame")).not.toBeNull();
    expect(document.querySelector("video")).not.toHaveClass("videoHidden");

    act(() => fake.set({ status: "error", error: "in_use", picture_ready: false }));
    expect(loading()).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Kamera erneut versuchen" })).toBeInTheDocument();
  });

  it("misst den Rahmen an der Fläche statt am Kamerabild: Dreht iOS es, springt er nicht", async () => {
    await setup();
    await scanner();
    const video = document.querySelector("video") as HTMLVideoElement;
    const viewfinder = video.parentElement as HTMLElement;
    // So groß ist die Fläche an einem iPhone. Am Bild gemessen, spränge der Rahmen dort von 361 auf 314 Pixel.
    Object.defineProperty(viewfinder, "clientWidth", { get: () => 393 });
    Object.defineProperty(viewfinder, "clientHeight", { get: () => 564 });
    for (const [width, height] of [[1920, 1080], [1080, 1920]] as const) {
      Object.defineProperty(video, "videoWidth", { configurable: true, get: () => width });
      Object.defineProperty(video, "videoHeight", { configurable: true, get: () => height });
      act(() => void video.dispatchEvent(new Event("resize")));
      // 80 % der kürzeren Seite, wie der ausgewertete Ausschnitt (CROP_FRACTION).
      const { style } = viewfinder.querySelector(".frame") as HTMLElement;
      expect([style.width, style.height]).toEqual(["80cqmin", "80cqmin"]);
    }
    // Ohne diese Angabe misst sich cqmin am Bildschirm statt an der Fläche. (Die Tests laufen in web/.)
    const css = new TextDecoder().decode(readFileSync("src/features/scan/ScanPage.module.css"));
    expect(css).toMatch(/\.viewfinder \{[^}]*container-type: size;/);
  });
});

describe("Zoom (seit 0.9.0)", () => {
  const zoom = { min: 1, max: 10, step: 0.1, value: 2 };

  it("gibt dem Scanner den gemerkten Zoom mit und merkt den neu gewählten", async () => {
    const { core, user } = await setup({ scan_zoom: 2 });
    const fake = await scanner();
    expect(fake.options.zoom).toBe(2);
    act(() => fake.set({ zoom }));
    await user.click(screen.getByRole("button", { name: "Zoom auf 1-fach stellen" }));
    expect(fake.calls).toContain("zoom 1");
    await waitFor(() => expect(core.prefs.value.get()?.scan_zoom).toBe(1));
    act(() => fake.set({ zoom: { ...zoom, value: 1 } }));
    await user.click(screen.getByRole("button", { name: "Zoom auf 2-fach stellen" }));
    await waitFor(() => expect(core.prefs.value.get()?.scan_zoom).toBe(2));
  });

  it("merkt nichts, wenn die Kamera den Zoom verweigert", async () => {
    const { core, user } = await setup();
    const fake = await scanner();
    fake.zoomWorks = false;
    act(() => fake.set({ zoom }));
    await user.click(screen.getByRole("button", { name: "Zoom auf 1-fach stellen" }));
    expect(fake.calls).toContain("zoom 1");
    expect(core.prefs.value.get()?.scan_zoom).toBeNull();
  });

  it("lässt den gemerkten stehen, wenn die Kamera weniger kann, und führt auch dort zurück auf 1×", async () => {
    const { core, user } = await setup({ scan_zoom: 2 });
    const fake = await scanner();
    act(() => fake.set({ zoom: { ...zoom, max: 1.5, value: 1.5 } }));
    expect(core.prefs.value.get()?.scan_zoom).toBe(2);
    await user.click(screen.getByRole("button", { name: "Zoom auf 1-fach stellen" }));
    await waitFor(() => expect(core.prefs.value.get()?.scan_zoom).toBe(1));
  });
});

describe("Kamera-Infos (seit 0.9.0 auch ohne Adresszeile)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
    window.history.replaceState(null, "", "/");
  });

  it("nennen Kamera und Maße, bleiben in diesem Tab an und gehen mit „Ausblenden“ wieder aus", async () => {
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockImplementation(function (this: HTMLElement) {
      return this.classList.contains("frame") ? 314 : this.classList.contains("viewfinder") ? 393 : 0;
    });
    window.history.replaceState(null, "", "/scan?diagnose");
    const { user } = await setup();
    const infos = await screen.findByRole("group", { name: "Kamera-Infos" });
    expect(infos).toHaveTextContent("Kamera: Rückkamera");
    expect(infos).toHaveTextContent("Fläche: 393 × 0 · Rahmen 314 × 0");
    expect(window.sessionStorage.getItem("stowly-diagnose")).toBe("1");
    await user.click(screen.getByRole("button", { name: "Ausblenden" }));
    expect(screen.queryByRole("group", { name: "Kamera-Infos" })).not.toBeInTheDocument();
    expect(window.sessionStorage.getItem("stowly-diagnose")).toBeNull();
  });
});

describe("Verweigerte Kamera (seit 0.8.0)", () => {
  it("sagt, was am iPhone hilft: erneut versuchen und „Erlauben“, sonst Stowly ganz schließen", async () => {
    const { user } = await setup();
    const fake = await scanner();
    act(() => fake.set({ status: "error", error: "denied" }));
    expect(screen.getByRole("heading", { name: "Stowly darf die Kamera nicht benutzen" })).toBeInTheDocument();
    expect(
      screen.getByText(
        /^Tippe auf „Kamera erneut versuchen“ und dann auf „Erlauben“\. Hilft das nicht, schließe Stowly ganz und öffne es neu\. Im Browser lässt sich die Kamera auch in den Einstellungen der Website erlauben\./,
      ),
    ).toBeInTheDocument();

    const starts = fake.calls.filter((call) => call === "start").length;
    await user.click(screen.getByRole("button", { name: "Kamera erneut versuchen" }));
    expect(fake.calls.filter((call) => call === "start")).toHaveLength(starts + 1);
  });
});

describe("Blätter in der App vom Home-Bildschirm am iPhone (seit 0.9.1)", () => {
  /** Die Regeln einer CSS-Datei, je mit den Bedingungen (@supports, @media), unter denen sie gelten. */
  function rulesOf(file: string) {
    const element = document.createElement("style");
    element.textContent = new TextDecoder().decode(readFileSync(file)).replace(/:global\(([^)]*)\)/g, "$1");
    document.head.append(element);
    const collect = (rules: CSSRuleList, when: string[]): { selector: string; style: CSSStyleDeclaration; when: string[] }[] =>
      Array.from(rules).flatMap((rule) => {
        if ("selectorText" in rule) {
          const { selectorText: selector, style } = rule as CSSStyleRule;
          return [{ selector, style, when }];
        }
        if (!("conditionText" in rule)) {
          return [];
        }
        const { conditionText, cssRules } = rule as CSSConditionRule;
        return collect(cssRules, [...when, conditionText]);
      });
    const found = collect((element.sheet as CSSStyleSheet).cssRules, []);
    element.remove();
    return (selector: string) => {
      const rule = found.find((candidate) => candidate.selector === selector);
      if (!rule) {
        throw new Error(`${file} hat keine Regel für ${selector}`);
      }
      return rule;
    };
  }

  /**
   * jsdom rechnet kein Layout. Deshalb setzt der Test die Höhen eines iPhone 14 Pro ein: Nur lvh und vh
   * messen den ganzen Bildschirm, % und svh lassen die Statusleiste weg, dvh wechselt mit der Tastatur.
   */
  function pixels(value: string, keyboard: boolean): number {
    const full: Record<string, number> = { "%": 793, svh: 793, dvh: keyboard ? 793 : 852, lvh: 852, vh: 852 };
    return [...value.matchAll(/(- )?([\d.]+)(%|[dls]?vh)/g)].reduce((sum, [, minus, amount, unit = ""]) => sum + ((minus ? -1 : 1) * Number(amount) * (full[unit] ?? Number.NaN)) / 100, 0);
  }

  it("hängen beide an der Seite: „Von Hand eingeben“ und „Einlagern“", async () => {
    const { user } = await setup();
    const fake = await scanner();
    await user.click(screen.getByRole("button", { name: "Von Hand" }));
    const byHand = await screen.findByRole("dialog", { name: "Von Hand eingeben" });
    expect(byHand).toHaveClass("pageSheet");
    await user.click(within(byHand).getByRole("button", { name: "Schließen" }));
    act(() => fake.scan({ kind: "product", barcode: sampleBarcode(1) }));
    expect(await screen.findByRole("dialog", { name: "Einlagern" })).toHaveClass("pageSheet");
  });

  it("enden mit und ohne Tastatur am unteren Rand des Bildschirms", () => {
    const scan = rulesOf("src/features/scan/ScanPage.module.css");
    const sheet = scan(".pageSheet");
    const root = scan("#root:has(.page)");
    const html = scan("html:has(.pageSheet[open])");
    expect(sheet.style.position).toBe("absolute");
    const [top, bottom = ""] = sheet.style.getPropertyValue("inset-block").split(/ (.*)/);
    expect(top).toBe("auto");
    for (const keyboard of [false, true]) {
      // Ein absolutes Blatt misst sich an der Seite ohne Statusleiste (100%), nicht am Fenster.
      expect(pixels("100%", keyboard) - pixels(bottom, keyboard)).toBe(852);
      // So hoch muss auch die Seite bleiben, sonst steht nach der Tastatur unten ein leerer Streifen.
      expect(pixels(root.style.minHeight, keyboard)).toBe(852);
    }
    expect(html.style.getPropertyValue("overscroll-behavior-y")).toBe("none");

    // Alle drei gelten nur in dieser App und nur dort, wo ein Blatt unten sitzt.
    const [narrow = ""] = rulesOf("src/ui/base/Dialog.module.css")(".sheet").when;
    expect(narrow).toContain("max-width");
    expect(sheet.when).toEqual(["(-webkit-touch-callout: none)", `(display-mode: standalone) and ${narrow}`]);
    expect([root.when, html.when]).toEqual([sheet.when, sheet.when]);
    // Die Ansicht selbst scrollt nicht. Auf einer scrollenden Seite stünde ein Blatt so an der falschen Stelle.
    expect(scan(".page").style.position).toBe("fixed");
  });
});
