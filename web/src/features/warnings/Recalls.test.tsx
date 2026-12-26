/**
 * Rückrufe auf der Seite Warnungen, auf der Attrappe (seit 0.9.0): die Karten, „Nicht betroffen“ und „Wieder zeigen“,
 * „Entnehmen“ als entsorgt, der Fuß in jedem Zustand und die Seite ohne Rückrufe.
 */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { App } from "@/app/App";
import { renderApp } from "@/app/render.test-setup";
import { CoreError, formatDate, formatTimestamp, NO_RECALLS, PUSH_PATHS, ROUTES, type Core, type Live, type Package, type RecallHit, type RecallState } from "@/contract";
import { SETTLE_MS } from "@/features/stock/dialogs";
import { UNDO_MS } from "@/features/stock/removal";
import { createMockCore, MockScanPage, type MockCore, type MockScenario } from "@/mock";

function value<T>(live: Live<T>): T {
  const current = live.get();
  if (current === undefined) {
    throw new Error("Live-Wert ist noch nicht geladen");
  }
  return current;
}

const OATS = "Mühlenglück Haferflocken, 500 g";
const TUNA = "Nordkap Thunfisch in Öl, 150 g";
const APPLE = "Obstwiese Apfelmus, 700 g";
const LENTILS = "Kornhaus Rote Linsen, 500 g";
const DISCLAIMER = "Kein Hinweis heißt nicht, dass es keinen Rückruf gibt.";

async function open(scenarios: MockScenario[] = ["recalls"], path: string = ROUTES.warnings): Promise<MockCore> {
  const core = renderApp({ scenarios }, path);
  await screen.findByRole("heading", { name: "Warnungen", level: 1 });
  return core;
}

function state(core: Core): RecallState {
  const recalls = value(core.data.recalls);
  if (recalls === null) {
    throw new Error("Die Attrappe prüft keine Rückrufe");
  }
  return recalls;
}

/** Die Packungen eines Produkts im Bestand. */
function packagesOf(core: Core, name: string): Package[] {
  const product = value(core.data.products).find((candidate) => candidate.name === name);
  return value(core.data.packages).filter((pkg) => pkg.product_id === product?.id);
}

/** Ein eigener Stand mit einem Hinweis aus den Beispieldaten, in Teilen geändert. */
function show(core: MockCore, title: string, changes: Partial<RecallHit>): void {
  const recalls = state(core);
  const hit = recalls.hits.find((candidate) => candidate.title === title);
  if (!hit) {
    throw new Error(`Hinweis ${title} fehlt`);
  }
  act(() => core.control.setRecalls({ ...recalls, hits: [{ ...hit, ...changes }] }));
}

function section(): HTMLElement {
  return screen.getByRole("region", { name: "Rückrufe" });
}

/** Die Titel der Karten von oben nach unten. */
function titles(): string[] {
  return screen.queryAllByRole("article").map((card) => within(card).getByRole("heading", { level: 3 }).textContent);
}

function card(title: string): HTMLElement {
  return within(section()).getByRole("article", { name: title });
}

function tapCard(title: string, label: "Nicht betroffen" | "Entnehmen"): Promise<void> {
  return userEvent.click(within(card(title)).getByRole("button", { name: `${label}: ${title}` }));
}

/** Was die Meldung nennt: Beschriftung und Text. */
function facts(title: string): (string | null)[][] {
  const texts = within(card(title)).getAllByRole("definition");
  return within(card(title))
    .getAllByRole("term")
    .map((term, position) => [term.textContent, texts[position]?.textContent ?? null]);
}

describe("Karten", () => {
  it("stehen über allem anderen, das Dringendste zuerst; der Abschnitt ist das Ziel von Push und Bestand", async () => {
    await open();
    expect(within(screen.getByRole("main")).getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent)).toEqual(["Rückrufe", "Abgelaufen", "Läuft bald ab"]);
    expect(`${ROUTES.warnings}#${section().id}`).toBe(PUSH_PATHS.recalls);
    expect(titles()).toEqual([OATS, TUNA, APPLE]);
    expect(screen.getByText("Rückrufe, Abgelaufenes und bald Ablaufendes, das Dringendste zuerst.")).toBeInTheDocument();
  });

  it("zeigen Stufe, Datum, die eigenen Packungen und zum Vergleichen, was die Meldung nennt", async () => {
    const core = await open();
    const [hit] = state(core).hits;
    const expired = packagesOf(core, "Haferflocken").find((pkg) => pkg.id === hit?.package_ids[0]);
    const oats = card(OATS);
    expect(within(oats).getByText("Rückruf")).toBeInTheDocument();
    expect(oats).toHaveTextContent(`Meldung vom ${formatDate(hit?.date ?? "")}`);
    expect(within(oats).getByRole("heading", { name: "Haferflocken", level: 4 })).toBeInTheDocument();
    expect(oats).toHaveTextContent("Mühlenglück · 500 g");
    expect(oats).toHaveTextContent(`${formatDate(expired?.best_before ?? "")}seit 3 Tagen abgelaufen`);
    expect(oats).toHaveTextContent("Vorratsregal");
    // Nur die eine Packung: Die andere hat ein anderes MHD.
    expect(within(oats).getAllByRole("listitem").at(-1)).toHaveTextContent(expired?.id ?? "");
    expect(oats).toHaveTextContent("1 ×");
    expect(within(oats).getByText("Barcode und MHD stehen in der Meldung. Bitte die Charge mit der auf der Packung vergleichen.")).toBeInTheDocument();
    expect(facts(OATS)).toEqual([
      ["Grund", "Nachweis von Schimmelpilzgiften (Ochratoxin A)"],
      ["Hersteller", "Beispielkost GmbH, Musterstadt"],
      ["MHD", formatDate(expired?.best_before ?? "")],
      ["Charge", "L 2618 A"],
    ]);

    expect(within(card(TUNA)).getByText("Rückruf prüfen")).toBeInTheDocument();
    expect(within(card(TUNA)).getByText("Name und MHD passen zur Meldung. Hersteller und Charge zeigen, ob deine Packung gemeint ist.")).toBeInTheDocument();
    expect(card(TUNA)).toHaveTextContent("4 ×");
  });

  it("nennen beim Barcode ohne MHD, was zu tun ist, und lassen weg, was in der Meldung fehlt", async () => {
    await open();
    const apple = card(APPLE);
    expect(within(apple).getByText("ohne MHD")).toBeInTheDocument();
    expect(within(apple).getByText("Der Barcode steht in der Meldung. Ob das MHD betroffen ist, bitte auf der Packung nachsehen.")).toBeInTheDocument();
    expect(facts(APPLE).map(([label]) => label)).toEqual(["Grund", "MHD"]);
  });

  it("fassen die Packungen je Produkt und MHD zusammen, auch wenn eine Meldung mehrere Produkte trifft", async () => {
    const core = await open();
    const ids = [...packagesOf(core, "Haferflocken"), ...packagesOf(core, "Rote Linsen")].map((pkg) => pkg.id);
    show(core, TUNA, { package_ids: ids });
    expect(titles()).toEqual([TUNA]);
    expect(within(card(TUNA)).getAllByRole("heading", { level: 4 }).map((heading) => heading.textContent)).toEqual(["Haferflocken", "Haferflocken", "Rote Linsen"]);

    await tapCard(TUNA, "Entnehmen");
    const dialog = screen.getByRole("dialog", { name: "Packungen entnehmen" });
    expect(within(dialog).getByText("2 Produkte")).toBeInTheDocument();
    expect(within(dialog).getByRole("checkbox", { name: "Alle 4 Packungen" })).toBeChecked();
  });

  it("verweisen in einem neuen Fenster auf die Meldung, und nur auf das Portal", async () => {
    const core = await open();
    const link = within(card(OATS)).getByRole("link", { name: "Meldung ansehen" });
    expect(link).toHaveAttribute("href", state(core).hits[0]?.url);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");

    show(core, OATS, { url: "https://www.lebensmittelwarnung.de.example.org/beispiel.html" });
    expect(titles()).toEqual([OATS]);
    expect(within(card(OATS)).queryByRole("link")).not.toBeInTheDocument();
  });

  it("stehen allein auf der Seite, wenn sonst nichts abläuft", async () => {
    const core = await open();
    const affected = state(core).hits.flatMap((hit) => hit.package_ids);
    show(core, APPLE, {});
    await act(() =>
      core.stock.remove(
        value(core.data.packages)
          .map((pkg) => pkg.id)
          .filter((id) => !affected.includes(id) || packagesOf(core, "Haferflocken").some((pkg) => pkg.id === id)),
        "consumed",
      ),
    );
    expect(titles()).toEqual([APPLE]);
    expect(within(screen.getByRole("main")).getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent)).toEqual(["Rückrufe"]);
    expect(screen.queryByText(/Nichts läuft/)).not.toBeInTheDocument();
    expect(screen.queryByText("0 Packungen")).not.toBeInTheDocument();
  });

  it("lassen dieselbe Packung darunter noch einmal unter „Abgelaufen“ stehen", async () => {
    await open();
    expect(within(screen.getByRole("region", { name: "Abgelaufen" })).getByRole("heading", { name: "Haferflocken", level: 3 })).toBeInTheDocument();
    expect(screen.getByText("8 Packungen")).toBeInTheDocument();
  });

  it("zeigen dieselbe Meldung zweimal, wenn sie Packungen in zwei Stufen trifft", async () => {
    // React meldet hier, wenn zwei Karten denselben Schlüssel haben.
    const error = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const core = await open();
    const [hit] = state(core).hits;
    if (!hit) {
      throw new Error("Hinweis fehlt");
    }
    const other = packagesOf(core, "Haferflocken").filter((pkg) => !hit.package_ids.includes(pkg.id));
    act(() => core.control.setRecalls({ ...state(core), hits: [hit, { ...hit, level: "check", package_ids: other.map((pkg) => pkg.id) }] }));
    expect(titles()).toEqual([OATS, OATS]);
    expect(within(section()).getAllByText(/^Rückruf( prüfen)?$/).map((mark) => mark.textContent)).toEqual(["Rückruf", "Rückruf prüfen"]);
    expect(error).not.toHaveBeenCalled();
    error.mockRestore();
  });
});

describe("Nicht betroffen", () => {
  it("blendet den Hinweis mit einem Tipp aus, auch ohne Verbindung, und „Rückgängig“ holt ihn zurück", async () => {
    const core = await open(["recalls", "offline"]);
    const dismiss = vi.spyOn(core.recalls, "dismiss");
    const hit = state(core).hits.find((candidate) => candidate.title === TUNA);
    const pending = value(core.sync.status).pending;

    await tapCard(TUNA, "Nicht betroffen");
    expect(dismiss.mock.calls).toEqual([[hit?.key, hit?.package_ids, true]]);
    expect(titles()).toEqual([OATS, APPLE]);
    expect(value(core.sync.status).pending).toBe(pending + 1);
    expect(screen.getByText("2 Hinweise ausgeblendet.")).toBeInTheDocument();
    // Die Karte ist fort, mit ihr der Knopf: Der Fokus geht an den Inhalt.
    expect(screen.getByRole("main")).toHaveFocus();

    expect(await screen.findByText("Ausgeblendet")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Rückgängig" }));
    expect(dismiss).toHaveBeenLastCalledWith(hit?.key, hit?.package_ids, false);
    await waitFor(() => expect(titles()).toEqual([OATS, TUNA, APPLE]));
    expect(screen.getByText("1 Hinweis ausgeblendet.")).toBeInTheDocument();
  });

  it("gilt nur für die gezeigten Packungen: Was schon ausgeblendet oder entnommen ist, geht nicht mit", async () => {
    const core = await open();
    const dismiss = vi.spyOn(core.recalls, "dismiss");
    const [first = "", second = "", ...rest] = packagesOf(core, "Thunfisch in Öl").map((pkg) => pkg.id);
    show(core, TUNA, { package_ids: [first, second, ...rest], dismissed_ids: [first] });
    await act(() => core.stock.remove([second], "consumed"));
    expect(card(TUNA)).toHaveTextContent("2 ×");
    await tapCard(TUNA, "Nicht betroffen");
    expect(dismiss.mock.calls).toEqual([[expect.any(String), rest, true]]);
  });

  it("lässt mit dem letzten Hinweis den Abschnitt verschwinden; „Wieder zeigen“ holt alle ausgeblendeten zurück", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      await open();
      for (const title of [OATS, TUNA, APPLE]) {
        await user.click(within(card(title)).getByRole("button", { name: `Nicht betroffen: ${title}` }));
        act(() => vi.advanceTimersByTime(SETTLE_MS));
      }
      expect(screen.queryByRole("region", { name: "Rückrufe" })).not.toBeInTheDocument();
      expect(screen.getByText("Abgelaufene und bald ablaufende Packungen, das Dringendste zuerst.")).toBeInTheDocument();
      expect(screen.getByText("4 Hinweise ausgeblendet.")).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Wieder zeigen" }));
      await waitFor(() => expect(titles()).toEqual([OATS, TUNA, APPLE, LENTILS]));
      expect(screen.queryByText(/ausgeblendet\.$/)).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Wieder zeigen" })).not.toBeInTheDocument();
      expect(screen.getByRole("main")).toHaveFocus();
    } finally {
      vi.useRealTimers();
    }
  });

  it("nimmt den zweiten Tipp eines Doppeltipps nicht für den nächsten Hinweis", async () => {
    // Die Uhr der Frist steht: So lange auch ein Tipp hier braucht, er kommt sofort danach.
    vi.useFakeTimers({ toFake: ["performance"] });
    try {
      await open();
      await tapCard(OATS, "Nicht betroffen");
      // Die nächste Karte rückt an dieselbe Stelle.
      await tapCard(TUNA, "Nicht betroffen");
      expect(titles()).toEqual([TUNA, APPLE]);
      vi.advanceTimersByTime(SETTLE_MS);
      await tapCard(TUNA, "Nicht betroffen");
      expect(titles()).toEqual([APPLE]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("gibt jedem ausgeblendeten Hinweis sein eigenes „Rückgängig“, so lange wie beim Entnehmen", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      await open();
      const undo = () => screen.queryAllByRole("button", { name: "Rückgängig" });
      await user.click(within(card(OATS)).getByRole("button", { name: `Nicht betroffen: ${OATS}` }));
      act(() => vi.advanceTimersByTime(3000));
      await user.click(within(card(TUNA)).getByRole("button", { name: `Nicht betroffen: ${TUNA}` }));
      expect(undo()).toHaveLength(2);
      act(() => vi.advanceTimersByTime(UNDO_MS - 2000));
      expect(undo()).toHaveLength(1);
      await user.click(undo()[0] as HTMLElement);
      await waitFor(() => expect(titles()).toEqual([TUNA, APPLE]));
      expect(undo()).toHaveLength(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it("sagt, wenn das Ausblenden oder „Rückgängig“ nicht klappt", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      const core = await open();
      const dismiss = vi.spyOn(core.recalls, "dismiss").mockRejectedValueOnce(new CoreError("not_found"));
      const tap = () => user.click(within(card(OATS)).getByRole("button", { name: `Nicht betroffen: ${OATS}` }));
      await tap();
      expect(await screen.findByText("Der Eintrag existiert nicht mehr.")).toBeInTheDocument();
      expect(screen.queryByText("Ausgeblendet")).not.toBeInTheDocument();
      expect(titles()).toEqual([OATS, TUNA, APPLE]);

      act(() => vi.advanceTimersByTime(SETTLE_MS));
      await tap();
      dismiss.mockRejectedValueOnce(new CoreError("not_found"));
      await user.click(await screen.findByRole("button", { name: "Rückgängig" }));
      expect(await screen.findByText("Rückgängig hat nicht geklappt. Der Eintrag existiert nicht mehr.")).toBeInTheDocument();
      expect(titles()).toEqual([TUNA, APPLE]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("sagt, wenn „Wieder zeigen“ nicht klappt", async () => {
    const core = await open();
    vi.spyOn(core.recalls, "dismiss").mockRejectedValueOnce(new CoreError("not_found"));
    await userEvent.click(screen.getByRole("button", { name: "Wieder zeigen" }));
    expect(await screen.findByText("Der Eintrag existiert nicht mehr.")).toBeInTheDocument();
    expect(screen.getByText("1 Hinweis ausgeblendet.")).toBeInTheDocument();
  });
});

describe("Entnehmen", () => {
  it("bucht eine einzelne Packung mit einem Tipp als entsorgt, auch wenn ihr MHD noch gut ist", async () => {
    const core = await open();
    const [fresh] = packagesOf(core, "Weizenmehl Type 405");
    show(core, OATS, { package_ids: [fresh?.id ?? ""] });
    await tapCard(OATS, "Entnehmen");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await waitFor(() => expect(value(core.data.removedPackages).find((pkg) => pkg.id === fresh?.id)?.removal_reason).toBe("discarded"));
    expect(screen.getByText("„Weizenmehl Type 405“ entnommen")).toBeInTheDocument();
    // Ohne die Packung kein Hinweis, auch bevor der Server geantwortet hat.
    expect(titles()).toEqual([]);
  });

  it("fragt bei mehreren, welche, und sagt dabei, dass sie als entsorgt zählen", async () => {
    const core = await open();
    const remove = vi.spyOn(core.stock, "remove");
    const ids = packagesOf(core, "Thunfisch in Öl").map((pkg) => pkg.id);
    await tapCard(TUNA, "Entnehmen");
    const dialog = screen.getByRole("dialog", { name: "Packungen entnehmen" });
    expect(within(dialog).getByRole("checkbox", { name: "Alle 4 Packungen" })).toBeChecked();
    expect(dialog).toHaveTextContent(
      "Die Packungen zählen als entsorgt; ändern lässt sich das in der Lösch-Historie, auch auf „falsch erfasst“. Dort lassen sich die Packungen 30 Tage lang wiederherstellen.",
    );
    await userEvent.click(within(dialog).getByRole("checkbox", { name: new RegExp(ids[0] ?? "") }));
    await userEvent.click(within(dialog).getByRole("button", { name: "3 entnehmen" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(remove).toHaveBeenCalledTimes(1);
    expect(remove.mock.calls[0]?.[1]).toBe("discarded");
    expect([...(remove.mock.calls[0]?.[0] ?? [])].sort()).toEqual(ids.slice(1).sort());
    // Die vierte ist noch da und mit ihr der Hinweis.
    expect(card(TUNA)).toHaveTextContent("1 ×");
  });

  it("fragt gleich nach „Nicht betroffen“ auch bei einer einzelnen: Der Tipp galt womöglich der Karte davor", async () => {
    vi.useFakeTimers({ toFake: ["performance"] });
    try {
      const core = await open();
      const oats = packagesOf(core, "Haferflocken");
      await tapCard(TUNA, "Nicht betroffen");
      await tapCard(OATS, "Entnehmen");
      expect(screen.getByRole("dialog", { name: "Packungen entnehmen" })).toHaveTextContent(
        "Die Packung zählt als entsorgt; ändern lässt sich das in der Lösch-Historie, auch auf „falsch erfasst“. Dort lassen sich die Packungen 30 Tage lang wiederherstellen.",
      );
      expect(packagesOf(core, "Haferflocken")).toEqual(oats);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("Fuß", () => {
  const foot = (text: string | RegExp) => screen.queryByText(text);

  it("sagt, wann geprüft wurde und wie weit das trägt, auch wenn nichts abläuft und kein Hinweis offen ist", async () => {
    const core = await open(["empty"]);
    act(() => core.control.setRecalls({ ...NO_RECALLS, checked_at: new Date().toISOString(), reports: 233, compared: 210 }));
    expect(screen.getByRole("heading", { name: "Nichts läuft in nächster Zeit ab" })).toBeInTheDocument();
    const time = formatTimestamp(value(core.data.recalls)?.checked_at ?? "").split(", ")[1] ?? "";
    expect(foot(`Rückrufe zuletzt geprüft: heute, ${time}. 210 von 233 Meldungen ließen sich vergleichen, die übrigen nennen kein lesbares MHD. ${DISCLAIMER}`)).toBeInTheDocument();
    expect(foot(/ausgeblendet/)).not.toBeInTheDocument();
  });

  it("sagt vor dem ersten Mal, wann geprüft wird", async () => {
    await open(["recalls-first"]);
    expect(foot("Rückrufe prüft Stowly zum ersten Mal zwischen 8 und 21 Uhr.")).toBeInTheDocument();
    expect(foot(/zuletzt geprüft/)).not.toBeInTheDocument();
  });

  it("sagt bei leerem Bestand, worauf die Prüfung wartet", async () => {
    await open(["empty"]);
    expect(foot("Rückrufe prüft Stowly, sobald etwas eingelagert ist.")).toBeInTheDocument();
  });

  it("nennt eine Störung als Hinweis und lässt die bisherigen Rückrufe stehen", async () => {
    const core = await open(["recalls-unreachable"]);
    const since = formatTimestamp(state(core).checked_at ?? "");
    const notice = foot(`Stowly erreicht lebensmittelwarnung.de seit dem ${since.slice(0, 6)} nicht. Bisherige Hinweise bleiben stehen.`);
    expect(notice?.closest(".notice")).toHaveClass("warn");
    expect(foot(new RegExp(`^Rückrufe zuletzt geprüft: ${since}\\.`))).toBeInTheDocument();
    expect(titles()).toEqual([OATS, TUNA, APPLE]);

    act(() => core.control.setRecalls({ ...NO_RECALLS, problem: "unreachable" }));
    expect(foot("Stowly erreicht lebensmittelwarnung.de nicht; Rückrufe werden gerade nicht geprüft.")?.closest(".notice")).toHaveClass("warn");
    expect(foot(/zuletzt geprüft|zum ersten Mal/)).not.toBeInTheDocument();
  });

  it("sagt, wenn die Liste anders aussieht als erwartet", async () => {
    await open(["recalls-format"]);
    const notice = foot(
      "Die Liste von lebensmittelwarnung.de sieht anders aus als erwartet; Rückrufe werden gerade nicht geprüft. Bitte nach einem Update von Stowly sehen.",
    );
    expect(notice?.closest(".notice")).toHaveClass("warn");
  });

  it("kündigt an, wenn es mehr Hinweise gibt als gezeigt", async () => {
    const core = await open();
    const more = "Weitere Hinweise folgen, sobald die gezeigten erledigt sind.";
    expect(foot(more)).not.toBeInTheDocument();
    act(() => core.control.setRecalls({ ...state(core), hits: state(core).hits.slice(0, 3), more: 2 }));
    expect(foot(more)).toBeInTheDocument();
  });

  it("zählt Ausgeblendete nur, solange ihre Packungen da sind", async () => {
    const core = await open();
    expect(foot("1 Hinweis ausgeblendet.")).toBeInTheDocument();
    await act(() => core.stock.remove(packagesOf(core, "Rote Linsen").map((pkg) => pkg.id), "consumed"));
    expect(foot(/ausgeblendet/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Wieder zeigen" })).not.toBeInTheDocument();
  });
});

describe("Ohne Rückrufe", () => {
  function expectNothing() {
    expect(screen.queryByRole("region", { name: "Rückrufe" })).not.toBeInTheDocument();
    expect(within(screen.getByRole("main")).queryByText(/Rückruf|lebensmittelwarnung/)).not.toBeInTheDocument();
    expect(screen.getByText("Abgelaufene und bald ablaufende Packungen, das Dringendste zuerst.")).toBeInTheDocument();
    expect(screen.getByText("8 Packungen")).toBeInTheDocument();
  }

  it("sieht die Seite aus wie zuvor, wenn der Server nicht prüft oder älter ist", async () => {
    await open(["recalls-none"]);
    expectNothing();
  });

  it("sieht sie so aus, solange die App den Stand noch lädt", async () => {
    const core = createMockCore({ latency: 0 });
    const loading: Live<never> = { get: () => undefined, subscribe: () => () => undefined };
    const slow: Core = { ...core, data: { ...core.data, recalls: loading } };
    window.history.replaceState(null, "", ROUTES.warnings);
    render(<App core={slow} scanPage={MockScanPage} />);
    await screen.findByRole("heading", { name: "Warnungen", level: 1 });
    expectNothing();
  });

  it("nimmt der Schalter Hinweise und Fuß weg", async () => {
    const core = await open();
    await act(() => core.settings.update({ recalls_enabled: false }));
    expectNothing();
  });

  it("kommt man über den Verweis einer alten Nachricht auf die Seite, und der Fuß erklärt den Stand", async () => {
    await open([], PUSH_PATHS.recalls);
    expect(screen.queryByRole("region", { name: "Rückrufe" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Abgelaufen" })).toBeInTheDocument();
    expect(screen.getByText(/^Rückrufe zuletzt geprüft: /)).toHaveTextContent(DISCLAIMER);
  });
});
