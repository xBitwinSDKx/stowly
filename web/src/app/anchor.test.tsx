/**
 * Der Sprung zu einem Abschnitt (`useAnchor`): Er wartet auf sein Ziel, hält es fest, solange die Seite
 * noch wächst, und lässt los, sobald jemand selbst scrollt. Dazu jeder Verweis mit „#“, den die App hat.
 */
import { act, fireEvent, render, waitFor } from "@testing-library/react";
import { useState } from "react";
import { createMemoryRouter, Outlet } from "react-router";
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

beforeEach(() => {
  jumps = [];
  Element.prototype.scrollIntoView = function (this: Element, options) {
    if (typeof options === "object" && options.block === "start") {
      jumps.push(this);
    }
  };
  vi.stubGlobal("ResizeObserver", FakeResizeObserver);
});

afterEach(() => {
  delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const TARGET = "/seite#abschnitt";

/** Ein Rahmen mit zwei Ansichten; `present`: Der Abschnitt der zweiten steht von Anfang an da. */
function open(start: string, present = true) {
  let show: (version: number) => void = () => undefined;
  function Frame() {
    useAnchor();
    return <Outlet />;
  }
  function Target() {
    const [version, setVersion] = useState(present ? 1 : 0);
    show = setVersion;
    // Eine neue Fassung ist ein neues Element, wie beim Platzhalter eines nachgeladenen Abschnitts.
    return version > 0 ? <section key={version} id="abschnitt" /> : null;
  }
  const router = createMemoryRouter(
    [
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

describe("Verweise in der App", () => {
  it.each([
    PUSH_PATHS.update,
    `${ROUTES.settings}#app`,
    `${ROUTES.settings}#funktionen`,
    `${ROUTES.settings}#ki`,
    `${ROUTES.settings}#ki-datenschutz`,
    `${ROUTES.printers}#etiketten`,
  ])("%s kommt an", async (path) => {
    renderApp({}, path);
    await waitFor(() => expect(jumps.at(-1)?.id).toBe(path.split("#")[1]));
  });
});
