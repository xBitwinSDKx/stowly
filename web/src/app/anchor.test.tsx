/**
 * Der Sprung zu einem Abschnitt (`useAnchor`): Er wartet auf sein Ziel, hält es fest, solange die Seite
 * noch wächst, und lässt los, sobald jemand selbst scrollt. Bei „Zurück“ hält er ebenso die gemerkte Stelle.
 * Dazu jeder Verweis mit „#“, den die App hat.
 */
import { act, fireEvent, render, waitFor } from "@testing-library/react";
import { useState } from "react";
import { createMemoryRouter, Outlet, ScrollRestoration } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PUSH_PATHS, ROUTES } from "@/contract";

import { useAnchor } from "./anchor";
import { renderApp } from "./render.test-setup";

/** Wohin der Haken gesprungen ist, der Reihe nach. Der Router springt ohne `block` und zählt hier nicht. */
let jumps: Element[] = [];

/** jsdom misst nichts: Die Größe der Seite ändert hier der Test. */
class FakeResizeObserver {
  static readonly observing = new Set<FakeResizeObserver>();
  static resize(): void {
    for (const observer of [...FakeResizeObserver.observing]) {
      observer.changed();
    }
  }
  constructor(private readonly changed: () => void) {}
  observe(): void {
    FakeResizeObserver.observing.add(this);
  }
  disconnect(): void {
    FakeResizeObserver.observing.delete(this);
  }
}

/** Wohin die Seite gescrollt wurde, vom Router und vom Haken. */
const scrollTo = vi.fn();

beforeEach(() => {
  jumps = [];
  scrollTo.mockClear();
  vi.stubGlobal("scrollTo", scrollTo);
  Element.prototype.scrollIntoView = function (this: Element, options) {
    if (typeof options === "object" && options.block === "start") {
      jumps.push(this);
    }
  };
  vi.stubGlobal("ResizeObserver", FakeResizeObserver);
});

afterEach(() => {
  delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const TARGET = "/seite#abschnitt";

/** Ein Rahmen mit zwei Ansichten, davor eine ohne ihn; `present`: Der Abschnitt der zweiten steht von Anfang an da. */
function open(start: string, present = true) {
  let show: (version: number) => void = () => undefined;
  function Frame() {
    useAnchor();
    return (
      <>
        <Outlet />
        <ScrollRestoration />
      </>
    );
  }
  function Target() {
    const [version, setVersion] = useState(present ? 1 : 0);
    show = setVersion;
    // Eine neue Fassung ist ein neues Element, wie beim Platzhalter eines nachgeladenen Abschnitts.
    return version > 0 ? <section key={version} id="abschnitt" /> : null;
  }
  const router = createMemoryRouter(
    [
      { path: "/assistent", element: null },
      {
        element: <Frame />,
        children: [
          { path: "/", element: null },
          { path: "/seite", element: <Target /> },
        ],
      },
    ],
    { initialEntries: [start] },
  );
  render(<RouterProvider router={router} />);
  return {
    go: (to: string, options?: { replace: boolean }) => act(() => router.navigate(to, options)),
    back: () => act(() => router.navigate(-1)),
    show: (version = 1) => act(async () => show(version)),
  };
}

describe("useAnchor", () => {
  it("springt, sobald das Ziel erscheint", async () => {
    const app = open("/", false);
    await app.go(TARGET);
    expect(jumps).toEqual([]);
    await app.show();
    expect(jumps).toEqual([document.getElementById("abschnitt")]);
  });

  it("springt bei jeder neuen Größe der Seite wieder, auch zum Nachfolger eines Platzhalters", async () => {
    const app = open("/");
    await app.go(TARGET);
    expect(jumps).toHaveLength(1);
    FakeResizeObserver.resize();
    expect(jumps).toHaveLength(2);
    await app.show(2);
    FakeResizeObserver.resize();
    expect(jumps).toHaveLength(3);
    expect(jumps[2]).not.toBe(jumps[0]);
    expect(jumps[2]).toBe(document.getElementById("abschnitt"));
  });

  it("braucht ohne ResizeObserver nur einen Sprung, sobald das Ziel da ist", async () => {
    vi.stubGlobal("ResizeObserver", undefined);
    const app = open("/", false);
    await app.go(TARGET);
    await app.show();
    expect(jumps).toHaveLength(1);
    await app.show(2);
    expect(jumps).toHaveLength(1);
  });

  it.each(["wheel", "touchStart", "pointerDown", "keyDown"] as const)("lässt los, sobald jemand selbst eingreift: %s", async (input) => {
    const app = open("/");
    await app.go(TARGET);
    fireEvent[input](document.body);
    FakeResizeObserver.resize();
    expect(jumps).toHaveLength(1);
  });

  // Ein Tipp auf die Statusleiste des iPhones oder ein Vorleseprogramm scrollt ohne eine dieser Eingaben.
  it.each(["bei einem Abschnitt", "aus dem Assistenten", "bei „Zurück“"])("lässt auch los, wenn sich nur die Stelle ändert: %s", async (arrival) => {
    const height = vi.spyOn(document.documentElement, "scrollHeight", "get").mockReturnValue(5_000);
    const app = open(arrival === "aus dem Assistenten" ? "/assistent" : "/");
    if (arrival !== "bei „Zurück“") {
      await app.go(TARGET);
    } else {
      await app.go("/seite");
      await app.go("/");
      await app.back();
    }
    const held = () => jumps.length + scrollTo.mock.calls.length;
    // Verschiebt der Browser sie, weil die Seite darüber wächst, hält der Haken weiter fest.
    height.mockReturnValue(5_600);
    vi.stubGlobal("scrollY", 600);
    fireEvent.scroll(window);
    const before = held();
    FakeResizeObserver.resize();
    expect(held()).toBe(before + 1);
    // Ein Bruchteil eines Pixels ist nur gerundet.
    vi.stubGlobal("scrollY", 600.5);
    fireEvent.scroll(window);
    FakeResizeObserver.resize();
    expect(held()).toBe(before + 2);
    vi.stubGlobal("scrollY", 0);
    fireEvent.scroll(window);
    FakeResizeObserver.resize();
    expect(held()).toBe(before + 2);
    expect(FakeResizeObserver.observing.size).toBe(0);
  });

  it("hält beim Start auch fest, wenn der Browser selbst springt", async () => {
    vi.spyOn(document.documentElement, "scrollHeight", "get").mockReturnValue(5_000);
    open(TARGET);
    vi.stubGlobal("scrollY", 1_200);
    fireEvent.scroll(window);
    FakeResizeObserver.resize();
    expect(jumps).toHaveLength(2);
  });

  it("wartet nach einem Eingriff auch nicht weiter auf das Ziel", async () => {
    const app = open("/", false);
    await app.go(TARGET);
    fireEvent.wheel(document.body);
    await app.show();
    expect(jumps).toEqual([]);
  });

  it("hält höchstens zehn Sekunden", async () => {
    vi.useFakeTimers();
    const app = open("/");
    await app.go(TARGET);
    vi.advanceTimersByTime(9_999);
    FakeResizeObserver.resize();
    expect(jumps).toHaveLength(2);
    vi.advanceTimersByTime(1);
    FakeResizeObserver.resize();
    expect(jumps).toHaveLength(2);
  });

  it("lässt los, wenn die Ansicht wechselt", async () => {
    const app = open("/");
    await app.go(TARGET);
    await app.go("/");
    expect(FakeResizeObserver.observing.size).toBe(0);
  });

  it("springt bei „Zurück“ nicht: Es gilt die gemerkte Stelle", async () => {
    const app = open("/");
    await app.go(TARGET);
    await app.go("/");
    await app.back();
    FakeResizeObserver.resize();
    expect(document.getElementById("abschnitt")).toBeInTheDocument();
    expect(jumps).toHaveLength(1);
  });

  it.each([TARGET, "/seite"])("holt bei „Zurück“ zu %s die gemerkte Stelle nach, solange die Seite noch wächst, bis jemand eingreift", async (address) => {
    const app = open("/");
    await app.go(address);
    vi.stubGlobal("scrollY", 2_500);
    await app.go("/");
    vi.stubGlobal("scrollY", 0);
    scrollTo.mockClear();
    await app.back();
    // Der Router stellt sie einmal her. Danach wächst die Seite: Der Haken bleibt dran.
    const once = scrollTo.mock.calls.length;
    expect(scrollTo).toHaveBeenLastCalledWith(0, 2_500);
    FakeResizeObserver.resize();
    expect(scrollTo.mock.calls.slice(once)).toEqual([[0, 2_500]]);
    fireEvent.wheel(document.body);
    FakeResizeObserver.resize();
    expect(scrollTo).toHaveBeenCalledTimes(once + 1);
  });

  it("hält beim Wechsel zu einer anderen Ansicht keine Stelle: Sie beginnt oben", async () => {
    const app = open("/seite");
    vi.stubGlobal("scrollY", 2_500);
    await app.go("/");
    scrollTo.mockClear();
    await app.go("/seite");
    expect(FakeResizeObserver.observing.size).toBe(0);
    expect(scrollTo.mock.calls).not.toContainEqual([0, 2_500]);
  });

  it("springt beim Start der App, aber nicht, wenn jemand zu dieser Adresse zurückkommt", async () => {
    const app = open(TARGET);
    expect(jumps).toHaveLength(1);
    await app.go("/");
    await app.back();
    expect(document.getElementById("abschnitt")).toBeInTheDocument();
    expect(jumps).toHaveLength(1);
  });

  it("springt beim zweiten Tipp auf denselben Verweis wieder", async () => {
    const app = open("/");
    await app.go(TARGET);
    fireEvent.wheel(document.body);
    // So wechselt ein Verweis zur Adresse, die schon offen ist.
    await app.go(TARGET, { replace: true });
    expect(jumps).toHaveLength(2);
  });

  it("übergeht Adressen ohne Anker und einen, der sich nicht lesen lässt", async () => {
    const app = open("/");
    await app.go("/seite");
    await app.go("/seite#%E0%A4%A");
    expect(FakeResizeObserver.observing.size).toBe(0);
    expect(jumps).toEqual([]);
    // Die Ansicht steht noch da: Der unlesbare Anker reißt sie nicht mit.
    expect(document.getElementById("abschnitt")).toBeInTheDocument();
  });
});

describe("Neuladen", () => {
  it("springt wieder zum Abschnitt: Der Eintrag im Verlauf trägt dann seinen alten Schlüssel", async () => {
    renderApp({}, PUSH_PATHS.update, { usr: null, key: "abcd1234", idx: 1 });
    await waitFor(() => expect(jumps.at(-1)?.id).toBe("aktualisierung"));
  });
});

describe("Verweise in der App", () => {
  it.each([
    PUSH_PATHS.update,
    PUSH_PATHS.recalls,
    `${ROUTES.settings}#app`,
    `${ROUTES.settings}#funktionen`,
    `${ROUTES.settings}#ki`,
    `${ROUTES.settings}#ki-datenschutz`,
    `${ROUTES.printers}#etiketten`,
  ])("%s kommt an", async (path) => {
    renderApp({ scenarios: ["recalls"] }, path);
    await waitFor(() => expect(jumps.at(-1)?.id).toBe(path.split("#")[1]));
  });
});
