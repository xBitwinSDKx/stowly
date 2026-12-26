/**
 * Einstellungen → „Funktionen“ auf der Attrappe (seit 0.8.0; docs/plan-0.8.md, Teil 5): vier Schalter für
 * den ganzen Haushalt, sofort auch ohne Server; was mit ihnen verschwindet; ein Server vor 0.8.0 lehnt
 * sie ab; die KI-Vorschläge und Bring! sagen, wenn sie ruhen.
 */
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CoreError, formatTimestamp, ROUTES, type HaStatus, type Live } from "@/contract";
import { renderApp } from "@/app/render.test-setup";
import { AI_SWITCHED_OFF, aiOffText } from "@/features/cook/texts";
import type { MockScenario } from "@/mock";

import { describeAi } from ".";
import { FEATURE_HINTS, SWITCHES_REFUSED } from "./FeaturesSection";
import { describeHa } from "./HomeAssistantSection";

function value<T>(live: Live<T>): T {
  const current = live.get();
  if (current === undefined) {
    throw new Error("Live-Wert ist noch nicht geladen");
  }
  return current;
}

function open(scenarios: MockScenario[] = [], path: string = ROUTES.settings) {
  return renderApp({ scenarios }, path);
}

async function features(): Promise<HTMLElement> {
  await screen.findByRole("heading", { name: "Einstellungen", level: 1 });
  return screen.getByRole("region", { name: "Funktionen" });
}

function toggle(region: HTMLElement, name: string): HTMLElement {
  return within(region).getByRole("switch", { name });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Funktionen", () => {
  it("steht nach „Haushalt“, sagt, für wen sie gilt, und erklärt jeden Schalter", async () => {
    open();
    const region = await features();
    const titles = screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent);
    expect(titles.slice(titles.indexOf("Haushalt"), titles.indexOf("Haushalt") + 4)).toEqual(["Haushalt", "Funktionen", "Geräte", "Zugänge für andere Programme"]);
    expect(region).toHaveAttribute("id", "funktionen");
    expect(within(region).getByText("Gilt für alle Geräte des Haushalts: auf diesem sofort, auf den anderen beim nächsten Abgleich. Gelöscht wird dabei nichts.")).toBeInTheDocument();
    expect(within(region).getAllByRole("switch").map((element) => element.getAttribute("aria-checked"))).toEqual(["true", "true", "true", "true"]);
    expect(toggle(region, "Was koche ich?")).toHaveAccessibleDescription(FEATURE_HINTS.cook);
    expect(toggle(region, "Vorschläge von Claude")).toHaveAccessibleDescription(FEATURE_HINTS.ai);
    expect(toggle(region, "Einkaufsliste")).toHaveAccessibleDescription(FEATURE_HINTS.shopping);
    expect(toggle(region, "Statistik")).toHaveAccessibleDescription(FEATURE_HINTS.stats);
  });

  it("schaltet sofort und für alle Geräte: Statistik und Einkaufsliste verschwinden aus der Navigation", async () => {
    const core = open();
    const region = await features();
    const update = vi.spyOn(core.settings, "update");
    await userEvent.click(toggle(region, "Statistik"));
    expect(update).toHaveBeenCalledWith({ stats_enabled: false });
    expect(value(core.data.settings).stats_enabled).toBe(false);
    expect(toggle(region, "Statistik")).toHaveAttribute("aria-checked", "false");
    expect(await screen.findByText("Einstellung gespeichert")).toBeInTheDocument();
    const more = screen.getByRole("navigation", { name: "Weitere Bereiche" });
    expect(within(more).queryByRole("link", { name: "Statistik" })).not.toBeInTheDocument();

    await userEvent.click(toggle(region, "Einkaufsliste"));
    expect(value(core.data.settings).shopping_enabled).toBe(false);
    expect(within(screen.getByRole("navigation", { name: "Hauptnavigation" })).queryByRole("link", { name: /Einkaufsliste/ })).not.toBeInTheDocument();

    await userEvent.click(toggle(region, "Statistik"));
    expect(within(screen.getByRole("navigation", { name: "Weitere Bereiche" })).getByRole("link", { name: "Statistik" })).toBeInTheDocument();
  });

  it("nimmt mit „Was koche ich?“ die Vorschläge von Claude und ihren Abschnitt weg", async () => {
    const core = open(["ai-ready"]);
    const region = await features();
    expect(await screen.findByRole("region", { name: "KI-Vorschläge" })).toBeInTheDocument();
    await userEvent.click(toggle(region, "Was koche ich?"));
    expect(value(core.data.settings)).toMatchObject({ cook_enabled: false, ai_enabled: true });

    const ai = toggle(region, "Vorschläge von Claude");
    expect(ai).toHaveAttribute("aria-checked", "false");
    expect(ai).toBeDisabled();
    expect(ai).toHaveAccessibleDescription(FEATURE_HINTS.aiNeedsCook);
    expect(screen.queryByRole("region", { name: "KI-Vorschläge" })).not.toBeInTheDocument();
    const about = screen.getByRole("region", { name: "Über" });
    expect(within(about).getByText("ausgeschaltet")).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "Hauptnavigation" })).queryByRole("link", { name: "Was koche ich?" })).not.toBeInTheDocument();

    // Wieder an: Die KI war nie aus, sie kommt mit.
    await userEvent.click(toggle(region, "Was koche ich?"));
    expect(toggle(region, "Vorschläge von Claude")).toHaveAttribute("aria-checked", "true");
    expect(await screen.findByRole("region", { name: "KI-Vorschläge" })).toBeInTheDocument();
  });

  it("schaltet auch ohne Verbindung", async () => {
    const core = open(["offline"]);
    const region = await features();
    const pending = value(core.sync.status).pending;
    await userEvent.click(toggle(region, "Einkaufsliste"));
    expect(value(core.data.settings).shopping_enabled).toBe(false);
    expect(value(core.sync.status).pending).toBe(pending + 1);
  });

  it("ist das Ziel der Hinweise auf „Funktionen“: Der Rahmen springt hierher (`useAnchor`)", async () => {
    const scroll = vi.fn();
    Object.defineProperty(Element.prototype, "scrollIntoView", { value: scroll, configurable: true, writable: true });
    try {
      open(["features-off"], ROUTES.cook);
      await userEvent.click(await screen.findByRole("link", { name: "Zu den Einstellungen" }));
      const region = await features();
      await waitFor(() => expect(scroll).toHaveBeenCalledWith({ block: "start" }));
      expect(scroll.mock.contexts.at(-1)).toBe(region);
    } finally {
      delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
    }
  });
});

describe("Server vor 0.8.0", () => {
  it("lehnt die Schalter ab: Der Schalter springt zurück, der Sync-Status und der Abschnitt sagen, warum", async () => {
    const core = open(["server-before-080"]);
    const region = await features();
    // Er kennt die Schalter nicht: Alles gilt als an.
    expect(within(region).getAllByRole("switch").map((element) => element.getAttribute("aria-checked"))).toEqual(["true", "true", "true", "true"]);

    act(() => core.control.setOnline(false));
    await userEvent.click(toggle(region, "Einkaufsliste"));
    // Auf diesem Gerät gilt es sofort.
    expect(toggle(region, "Einkaufsliste")).toHaveAttribute("aria-checked", "false");

    act(() => core.control.setOnline(true));
    await waitFor(() => expect(toggle(region, "Einkaufsliste")).toHaveAttribute("aria-checked", "true"));
    expect(value(core.data.settings)).not.toHaveProperty("shopping_enabled");
    const notice = await within(region).findByRole("status");
    expect(notice).toHaveTextContent("Nicht übernommen");
    expect(notice).toHaveTextContent(SWITCHES_REFUSED);
    expect(value(core.sync.problems)[0]?.message).toBe("Der Befehl entspricht nicht dem Vertrag: settings.update.changes.shopping_enabled (extra_forbidden).");

    // Der Sync-Status nennt die abgelehnte Änderung und sagt, dass der Server älter als 0.8.0 ist.
    await userEvent.click(within(screen.getByRole("navigation", { name: "Weitere Bereiche" })).getByRole("link", { name: /Sync-Status/ }));
    expect(
      await screen.findByText("Das Umlegen der Schalter unter „Funktionen“ wurde nicht übernommen: Der Server ist älter als 0.8.0 und kennt sie nicht."),
    ).toBeInTheDocument();
    await userEvent.click(within(screen.getByRole("navigation", { name: "Hauptnavigation" })).getByRole("link", { name: "Einstellungen" }));

    // Ausblenden nimmt den Hinweis weg, auch aus dem Sync-Status.
    await userEvent.click(within(await features()).getByRole("button", { name: "Ausblenden" }));
    await waitFor(() => expect(value(core.sync.problems)).toEqual([]));
    expect(within(screen.getByRole("region", { name: "Funktionen" })).queryByText(SWITCHES_REFUSED)).not.toBeInTheDocument();
  });
});

describe("KI-Vorschläge ausgeschaltet", () => {
  it("sagt das ohne Formular, der Schlüssel bleibt und lässt sich nur entfernen", async () => {
    const core = open(["ai-off"]);
    await features();
    const region = await screen.findByRole("region", { name: "KI-Vorschläge" });
    const notice = await within(region).findByRole("status");
    expect(notice).toHaveTextContent("Ausgeschaltet");
    expect(notice).toHaveTextContent(aiOffText(true));
    expect(within(notice).getByRole("link", { name: "Zu den Funktionen" })).toHaveAttribute("href", `${ROUTES.settings}#funktionen`);
    expect(within(region).queryByLabelText("API-Schlüssel von Anthropic")).not.toBeInTheDocument();
    expect(within(region).queryByRole("button", { name: "Prüfen" })).not.toBeInTheDocument();
    expect(within(region).queryByRole("combobox", { name: "Modell" })).not.toBeInTheDocument();
    // Der Hinweis zum Datenschutz steht immer da.
    expect(within(region).getByText("Datenschutz")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Über" })).getByText("ausgeschaltet")).toBeInTheDocument();

    await userEvent.click(await within(region).findByRole("button", { name: "Entfernen" }));
    await userEvent.click(within(screen.getByRole("dialog", { name: "API-Schlüssel entfernen?" })).getByRole("button", { name: "Entfernen" }));
    expect(await within(region).findByText(aiOffText(false), { exact: false })).toBeInTheDocument();
    expect((await core.ai.load()).key_set).toBe(false);
  });

  it("lädt die Einrichtung neu, sobald der Schalter wieder an ist", async () => {
    const core = open(["ai-off"]);
    const region = await features();
    const load = vi.spyOn(core.ai, "load");
    await userEvent.click(toggle(region, "Vorschläge von Claude"));
    const ai = screen.getByRole("region", { name: "KI-Vorschläge" });
    expect(await within(ai).findByText("eingerichtet")).toBeInTheDocument();
    expect(load).toHaveBeenCalled();
    expect(within(ai).getByRole("button", { name: "Prüfen" })).toBeEnabled();
  });

  it("sagt beim Prüfen, wenn der Server sie noch für aus hält", async () => {
    const core = open(["ai-ready"]);
    await features();
    const region = await screen.findByRole("region", { name: "KI-Vorschläge" });
    vi.spyOn(core.ai, "check").mockRejectedValue(new CoreError("not_configured", "Vorschläge von Claude sind ausgeschaltet.", { status: 503, reason: "disabled" }));
    await userEvent.click(await within(region).findByRole("button", { name: "Prüfen" }));
    expect(await within(region).findByRole("alert")).toHaveTextContent(AI_SWITCHED_OFF);
  });

  it("beschreibt die Zeile unter „Über“ nach den Schaltern", () => {
    const config = { configured: true, model: "claude-opus-5-5" as const };
    expect(describeAi(config, { cook: true, ai: true }).value).toBe("Anthropic (Claude Opus 5.5)");
    expect(describeAi(config, { cook: true, ai: false })).toEqual({
      value: "ausgeschaltet",
      hint: "Vorschläge von Claude sind unter „Funktionen“ ausgeschaltet; „Was koche ich?“ bietet nur die Such-Links. Ein gespeicherter API-Schlüssel bleibt.",
    });
    expect(describeAi(null, { cook: false, ai: false }).hint).toBe(
      "„Was koche ich?“ ist unter „Funktionen“ ausgeschaltet, mit ihm die Vorschläge von Claude. Ein gespeicherter API-Schlüssel bleibt.",
    );
  });
});

describe("Bring! ohne Einkaufsliste", () => {
  const base: HaStatus = {
    configured: true,
    problem: null,
    entity: "todo.einkaufsliste",
    state: "ok",
    last_ok_at: "2026-11-13T09:55:00.000Z",
    last_error: null,
    last_error_at: null,
    linked: 2,
    sensor: true,
  };
  const now = Date.parse("2026-11-13T10:00:00.000Z");

  it("sagt in der Zeile, dass Bring! nichts bekommt, bis die Liste wieder an ist", () => {
    const sentence = "Die Einkaufsliste ist unter „Funktionen“ ausgeschaltet: Bring! bekommt nichts, bis sie wieder an ist.";
    expect(describeHa(base, now, false)).toEqual({ value: "ruht", hint: sentence, notice: null, features: true });
    // Auch eine Störung tritt dahinter zurück: Solange die Liste aus ist, fragt der Server Bring! nicht.
    expect(describeHa({ ...base, state: "unreachable" }, now, false)).toMatchObject({ value: "ruht", notice: null });
    expect(describeHa({ ...base, configured: false }, now, false)).toMatchObject({ value: "aus", hint: `Nicht eingerichtet. ${sentence}`, notice: null });
    // Was an der Einrichtung fehlt, bleibt gesagt.
    expect(describeHa({ ...base, configured: false, problem: "Für Home Assistant fehlt noch der Token." }, now, false)).toMatchObject({
      value: "aus",
      hint: `Nur halb eingerichtet: Unten fehlt noch etwas. ${sentence}`,
      notice: { tone: "warn", text: "Für Home Assistant fehlt noch der Token." },
    });
    // An: wie bisher.
    expect(describeHa(base, now, true).hint).toBe(`Zuletzt gelungen vor 5 Minuten (${formatTimestamp(base.last_ok_at ?? "")}). Gerade stehen 2 Einträge in Bring!.`);
  });

  it("zeigt den Weg zum Schalter in der Zeile", async () => {
    open(["ha-ok", "features-off"]);
    await features();
    const region = screen.getByRole("region", { name: "Home Assistant und Bring!" });
    expect(await within(region).findByText("ruht")).toBeInTheDocument();
    expect(within(region).getByRole("link", { name: "Zu den Funktionen" })).toHaveAttribute("href", `${ROUTES.settings}#funktionen`);
  });
});
