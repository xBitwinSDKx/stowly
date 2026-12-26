/**
 * Tipp auf eine Mitteilung bei offener App: Der Service Worker schickt das Ziel als Nachricht,
 * die App wechselt die Ansicht ohne Neuladen (docs/integrationen.md, 4.5).
 */
import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { NAVIGATE_MESSAGE, PUSH_PATHS, ROUTES } from "@/contract";
import { setTestViewport } from "@/ui/testing";

import { renderApp } from "./render.test-setup";

/** Nachgebildeter `navigator.serviceWorker`: nur Nachrichten. */
class FakeContainer extends EventTarget {
  started = 0;
  startMessages() {
    this.started += 1;
  }
  send(data: unknown) {
    this.dispatchEvent(new MessageEvent("message", { data }));
  }
}

const original = Object.getOwnPropertyDescriptor(navigator, "serviceWorker");

afterEach(() => {
  if (original) {
    Object.defineProperty(navigator, "serviceWorker", original);
  } else {
    Reflect.deleteProperty(navigator, "serviceWorker");
  }
});

function install(): FakeContainer {
  const container = new FakeContainer();
  Object.defineProperty(navigator, "serviceWorker", { value: container, configurable: true });
  return container;
}

describe("Tipp auf eine Mitteilung bei offener App", () => {
  it("wechselt zur Ansicht aus der Nachricht des Service Workers", async () => {
    const container = install();
    renderApp();
    await screen.findByRole("heading", { name: "Bestand", level: 1 });
    expect(container.started).toBeGreaterThan(0);

    act(() => container.send({ type: NAVIGATE_MESSAGE, url: `${window.location.origin}/warnungen` }));
    expect(await screen.findByRole("heading", { name: "Warnungen", level: 1 })).toBeInTheDocument();
  });

  it("führt auch aus dem Scanner zum Ziel, obwohl er außerhalb des Rahmens steht", async () => {
    const container = install();
    renderApp({}, ROUTES.scan);
    await waitFor(() => expect(container.started).toBeGreaterThan(0));
    act(() => container.send({ type: NAVIGATE_MESSAGE, url: `${window.location.origin}${PUSH_PATHS.daily}` }));
    expect(await screen.findByRole("heading", { name: "Warnungen", level: 1 })).toBeInTheDocument();
  });

  it("bleibt stehen, wo die App schon am Ziel ist; nur zu einem Abschnitt springt sie noch einmal, ohne Eintrag im Verlauf", async () => {
    const container = install();
    renderApp({}, PUSH_PATHS.daily);
    await screen.findByRole("heading", { name: "Warnungen", level: 1 });
    const state: unknown = window.history.state;
    const entries = window.history.length;
    act(() => container.send({ type: NAVIGATE_MESSAGE, url: `${window.location.origin}${PUSH_PATHS.daily}` }));
    expect(window.history.state).toBe(state);

    act(() => container.send({ type: NAVIGATE_MESSAGE, url: `${window.location.origin}${PUSH_PATHS.update}` }));
    await waitFor(() => expect(window.location.hash).toBe("#aktualisierung"));
    expect(window.history.length).toBe(entries + 1);
    const arrived: unknown = window.history.state;
    act(() => container.send({ type: NAVIGATE_MESSAGE, url: `${window.location.origin}${PUSH_PATHS.update}` }));
    // Ein neuer Aufruf derselben Adresse: `useAnchor` springt damit wieder zum Abschnitt.
    await waitFor(() => expect(window.history.state).not.toEqual(arrived));
    expect(window.history.length).toBe(entries + 1);
  });

  it("übergeht fremde Ziele und andere Nachrichten", async () => {
    const container = install();
    renderApp();
    await screen.findByRole("heading", { name: "Bestand", level: 1 });

    act(() => {
      container.send({ type: NAVIGATE_MESSAGE, url: "https://example.org/warnungen" });
      container.send({ type: "SKIP_WAITING" });
      container.send("stowly:navigate");
    });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.getByRole("heading", { name: "Bestand", level: 1 })).toBeInTheDocument();
  });

  it("schließt am Handy das offene Menü, sonst stünde es vor dem Ziel; ebenso bei „Zurück“", async () => {
    setTestViewport(375);
    const container = install();
    renderApp();
    await screen.findByRole("heading", { name: "Bestand", level: 1 });
    await userEvent.click(screen.getByRole("button", { name: "Menü" }));
    expect(screen.getByRole("dialog", { name: "Menü" })).toBeInTheDocument();
    act(() => container.send({ type: NAVIGATE_MESSAGE, url: `${window.location.origin}${PUSH_PATHS.daily}` }));
    expect(await screen.findByRole("heading", { name: "Warnungen", level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Menü" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Menü" }));
    expect(screen.getByRole("dialog", { name: "Menü" })).toBeInTheDocument();
    act(() => window.history.back());
    expect(await screen.findByRole("heading", { name: "Bestand", level: 1 })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Menü" })).not.toBeInTheDocument());
  });
});
