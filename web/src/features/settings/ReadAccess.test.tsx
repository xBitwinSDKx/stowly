/**
 * Einstellungen → „Zugänge für andere Programme“ auf der Attrappe (seit 0.8.0; docs/plan-0.8.md, Teil 6):
 * die Liste, Anlegen beider Arten mit dem Schlüssel genau einmal, Löschen, die Grenze, Fehler; dazu das
 * Abmelden eines Geräts, das Zugänge angelegt hat.
 */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CoreError, formatTimestamp, READ_TOKEN_TEXTS, ROUTES, type ReadToken, type ReadTokenList } from "@/contract";
import { App } from "@/app/App";
import { renderApp } from "@/app/render.test-setup";
import { createMockCore, DEVICE_IDS, MockScanPage, type MockCore, type MockScenario } from "@/mock";

import { CALENDAR_WARNING, describeReadToken, GONE_AFTER_CLOSE, READ_ACCESS_DOCS, READ_TOKENS_OFFLINE, SHOWN_ONCE } from "./ReadAccessSection";

const TITLE = "Zugänge für andere Programme";

function open(scenarios: MockScenario[] = []) {
  return renderApp({ scenarios }, ROUTES.settings);
}

/**
 * Wie `open`, aber `core.readTokens.list` antwortet über `answer`, schon beim ersten Laden der
 * Einstellungen: So lässt sich die Liste zurückhalten oder scheitern lassen.
 */
function openWithList(answer: (list: () => Promise<ReadTokenList>) => Promise<ReadTokenList>): MockCore {
  window.history.replaceState(null, "", ROUTES.settings);
  const core = createMockCore({ latency: 0 });
  const list = core.readTokens.list.bind(core.readTokens);
  vi.spyOn(core.readTokens, "list").mockImplementation(() => answer(list));
  render(createElement(App, { core, scanPage: MockScanPage }));
  return core;
}

/** Der Abschnitt, sobald die Liste geladen ist (oder ihr Fehler da ist). */
async function section(): Promise<HTMLElement> {
  await screen.findByRole("heading", { name: "Einstellungen", level: 1 });
  const region = screen.getByRole("region", { name: TITLE });
  await waitFor(() => expect(within(region).queryByText("Zugänge werden geladen …")).not.toBeInTheDocument());
  return region;
}

function names(region: HTMLElement): string[] {
  return within(region)
    .getAllByRole("button", { name: /^Löschen: / })
    .map((button) => button.getAttribute("aria-label")?.replace("Löschen: ", "") ?? "");
}

async function create(name: string, kind: "Programme (API)" | "Kalender-Adresse"): Promise<HTMLElement> {
  await userEvent.click(within(screen.getByRole("region", { name: TITLE })).getByRole("button", { name: "Neuer Zugang" }));
  const dialog = screen.getByRole("dialog", { name: "Neuer Zugang" });
  await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), name);
  await userEvent.click(within(dialog).getByRole("radio", { name: kind }));
  await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));
  return screen.findByRole("dialog", { name: `Zugang „${name.trim()}“ angelegt` });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Liste", () => {
  it("zeigt die Zugänge, den neuesten zuerst, mit Art, Herkunft und letzter Nutzung", async () => {
    open();
    const region = await section();
    expect(names(region)).toEqual(["Kalender Handy", "Home Assistant", "Homepage", "Node-RED"]);
    expect(within(region).getByText(/^Programme \(API\) · angelegt am .* auf „Altes Tablet“ · noch nie benutzt$/)).toBeInTheDocument();
    expect(within(region).getByText(/^Kalender-Adresse · angelegt am .* auf „Handy Küche“ · zuletzt benutzt vor /)).toBeInTheDocument();
    expect(within(region).getByText(READ_ACCESS_DOCS)).toBeInTheDocument();
  });

  it("beschreibt einen Zugang in einer Zeile", () => {
    const now = Date.parse("2026-11-13T10:00:00.000Z");
    const token: ReadToken = {
      id: "80000000-0000-4000-8000-000000000009",
      name: "Homepage",
      kind: "api",
      created_at: "2026-11-01T08:00:00.000Z",
      created_by: "Laptop",
      created_by_id: DEVICE_IDS.current,
      last_used_at: "2026-11-13T09:55:00.000Z",
    };
    expect(describeReadToken(token, now)).toBe(`Programme (API) · angelegt am ${formatTimestamp(token.created_at)} auf „Laptop“ · zuletzt benutzt vor 5 Minuten`);
    expect(describeReadToken({ ...token, kind: "calendar", created_by: null, last_used_at: null }, now)).toBe(
      `Kalender-Adresse · angelegt am ${formatTimestamp(token.created_at)} · noch nie benutzt`,
    );
  });

  it("sagt ohne Server, was fehlt, und versucht es auf Wunsch erneut", async () => {
    open(["offline"]);
    const region = await section();
    expect(within(region).getByRole("status")).toHaveTextContent(READ_TOKENS_OFFLINE);
    expect(within(region).getByRole("button", { name: "Erneut versuchen" })).toBeInTheDocument();
    expect(within(region).queryByRole("button", { name: "Neuer Zugang" })).not.toBeInTheDocument();
  });

  it("sagt bei einem Server vor 0.8.0, dass es ihn erst braucht", async () => {
    open(["server-before-080"]);
    const region = await section();
    expect(within(region).getByRole("status")).toHaveTextContent(READ_TOKEN_TEXTS.unsupported);
    expect(within(region).queryByRole("button", { name: "Erneut versuchen" })).not.toBeInTheDocument();
  });
});

describe("Anlegen", () => {
  it("zeigt für Programme Schlüssel, Adresse und die Kopfzeile genau einmal", async () => {
    const core = open(["empty"]);
    const region = await section();
    expect(within(region).getByText(/Noch kein Zugang/)).toBeInTheDocument();
    await userEvent.click(within(region).getByRole("button", { name: "Neuer Zugang" }));
    // Vorher sagt der Dialog, dass der Schlüssel nur einmal zu sehen ist.
    expect(within(screen.getByRole("dialog", { name: "Neuer Zugang" })).getByText(SHOWN_ONCE)).toBeInTheDocument();
    await userEvent.click(within(screen.getByRole("dialog", { name: "Neuer Zugang" })).getByRole("button", { name: "Abbrechen" }));

    const created = vi.spyOn(core.readTokens, "create");
    const dialog = await create("  Homepage  ", "Programme (API)");
    expect(created).toHaveBeenCalledWith({ name: "  Homepage  ", kind: "api" });
    const answer = await created.mock.results[0]?.value;
    expect(within(dialog).getByText(GONE_AFTER_CLOSE)).toBeInTheDocument();
    const key = within(dialog).getByRole("group", { name: "Schlüssel" });
    expect(key).toHaveTextContent(answer.secret);
    expect(answer.secret).toMatch(/^[A-Za-z0-9_-]{43}$/);
    expect(within(key).getByRole("button", { name: "Kopieren" })).toBeInTheDocument();
    expect(within(dialog).getByRole("group", { name: "Adresse" })).toHaveTextContent(`${window.location.origin}/api/read/v1/expiring`);
    expect(dialog).toHaveTextContent("Authorization: Bearer");

    await userEvent.click(within(dialog).getByRole("button", { name: "Fertig" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(answer.secret);
    await waitFor(() => expect(names(region)).toEqual(["Homepage"]));
    expect(within(region).getByText(/^Programme \(API\) · angelegt am .* auf „Dieses Gerät“ · noch nie benutzt$/)).toBeInTheDocument();
  });

  it("zeigt für den Kalender die ganze Adresse und warnt, sie weiterzugeben", async () => {
    const core = open(["empty"]);
    await section();
    const created = vi.spyOn(core.readTokens, "create");
    const dialog = await create("Kalender Tablet", "Kalender-Adresse");
    const answer = await created.mock.results[0]?.value;
    expect(within(dialog).getByRole("group", { name: "Adresse des Kalenders" })).toHaveTextContent(`${window.location.origin}/api/read/v1/calendar/${answer.secret}.ics`);
    expect(within(dialog).getByText(CALENDAR_WARNING)).toBeInTheDocument();
    expect(within(dialog).queryByRole("group", { name: "Schlüssel" })).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Fertig" }));
    await waitFor(() => expect(within(screen.getByRole("region", { name: TITLE })).getByText("Kalender Tablet")).toBeInTheDocument());
  });

  it("sagt, was am Namen fehlt, und bleibt offen", async () => {
    open(["empty"]);
    const region = await section();
    await userEvent.click(within(region).getByRole("button", { name: "Neuer Zugang" }));
    const dialog = screen.getByRole("dialog", { name: "Neuer Zugang" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    expect(await within(dialog).findByText("Der Zugang braucht einen Namen, etwa „Homepage“.")).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Neuer Zugang" })).toBeInTheDocument();
  });

  it("sagt die Grenze, bevor der Server sie meldet", async () => {
    open(["read-tokens-full"]);
    const region = await section();
    expect(within(region).getByRole("button", { name: "Neuer Zugang" })).toBeDisabled();
    expect(within(region).getByText("Es gibt schon 20 Zugänge für andere Programme. Bitte erst einen löschen.")).toBeInTheDocument();
  });

  it("zeigt den Satz des Kerns, wenn der Server die Grenze meldet (ein anderes Gerät war schneller)", async () => {
    const core = open();
    const region = await section();
    vi.spyOn(core.readTokens, "create").mockRejectedValue(new CoreError("conflict", "Es gibt schon 20 Zugänge für andere Programme. Bitte erst einen löschen.", { status: 409, limit: 20 }));
    await userEvent.click(within(region).getByRole("button", { name: "Neuer Zugang" }));
    const dialog = screen.getByRole("dialog", { name: "Neuer Zugang" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), "Uhr");
    await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    expect(await within(dialog).findByText("Es gibt schon 20 Zugänge für andere Programme. Bitte erst einen löschen.")).toBeInTheDocument();
  });

  it("sagt ohne Server, dass es ihn braucht", async () => {
    const core = open();
    const region = await section();
    vi.spyOn(core.readTokens, "create").mockRejectedValue(new CoreError("offline", "Der Server ist nicht erreichbar."));
    await userEvent.click(within(region).getByRole("button", { name: "Neuer Zugang" }));
    const dialog = screen.getByRole("dialog", { name: "Neuer Zugang" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), "Uhr");
    await userEvent.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    expect(await within(dialog).findByText("Dafür braucht es den Server, und der ist gerade nicht erreichbar.")).toBeInTheDocument();
  });
});

describe("Löschen", () => {
  it("fragt nach und löscht; danach gilt der Zugang nicht mehr", async () => {
    const core = open();
    const region = await section();
    await userEvent.click(within(region).getByRole("button", { name: "Löschen: Node-RED" }));
    const dialog = screen.getByRole("dialog", { name: "Zugang „Node-RED“ löschen?" });
    expect(dialog).toHaveTextContent("Programme mit diesem Schlüssel bekommen sofort nichts mehr.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText("Zugang „Node-RED“ gelöscht.")).toBeInTheDocument();
    await waitFor(() => expect(names(region)).not.toContain("Node-RED"));
    expect((await core.readTokens.list()).tokens.map((token) => token.name)).not.toContain("Node-RED");
  });

  it("nimmt es hin, wenn ein anderes Gerät schneller war", async () => {
    const core = open();
    const region = await section();
    await core.readTokens.remove("80000000-0000-4000-8000-000000000004");
    await userEvent.click(within(region).getByRole("button", { name: "Löschen: Kalender Handy" }));
    const dialog = screen.getByRole("dialog", { name: "Zugang „Kalender Handy“ löschen?" });
    expect(dialog).toHaveTextContent("Kalender mit dieser Adresse bekommen sofort keine Ablaufdaten mehr.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText(READ_TOKEN_TEXTS.gone)).toBeInTheDocument();
    await waitFor(() => expect(names(region)).not.toContain("Kalender Handy"));
  });
});

describe("Gerät abmelden", () => {
  it("nennt die Zugänge des Geräts, wählt die Kalender-Adresse vor und löscht sie mit", async () => {
    const core = open();
    const region = await section();
    await userEvent.click(screen.getByRole("button", { name: "Abmelden: Handy Küche" }));
    const dialog = screen.getByRole("dialog", { name: "„Handy Küche“ abmelden?" });
    expect(dialog).toHaveTextContent("Auf „Handy Küche“ wurden 2 Zugänge für andere Programme angelegt.");
    expect(within(dialog).getByRole("checkbox", { name: "„Kalender Handy“ (Kalender-Adresse)" })).toBeChecked();
    expect(within(dialog).getByRole("checkbox", { name: "„Home Assistant“ (Programme (API))" })).not.toBeChecked();
    // Warum vorgewählt, und wann der Haken besser weg ist: Ein Abo in Home Assistant geht mit dem Gerät nicht verloren.
    expect(dialog).toHaveTextContent(
      "Eine Kalender-Adresse steckt meist im Kalender des Geräts selbst: Wer es findet, sieht damit weiter eure Ablaufdaten. Steckt sie in Home Assistant oder im Kalender eines anderen Geräts, geht sie mit diesem Gerät nicht verloren; dann den Haken entfernen.",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Abmelden" }));

    expect(await screen.findByText("„Handy Küche“ ist abgemeldet; 1 Zugang gelöscht")).toBeInTheDocument();
    expect(core.control.snapshot().devices.find((device) => device.id === DEVICE_IDS.phone)?.revoked_at).not.toBeNull();
    await waitFor(() => expect(names(region)).toEqual(["Home Assistant", "Homepage", "Node-RED"]));
  });

  it("wählt die Kalender-Adresse auch vor, wenn die Liste erst nach dem Öffnen des Dialogs kommt", async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    openWithList(async (list) => {
      const answer = await list();
      await held;
      return answer;
    });
    await screen.findByRole("heading", { name: "Einstellungen", level: 1 });
    await userEvent.click(await screen.findByRole("button", { name: "Abmelden: Handy Küche" }));
    const dialog = screen.getByRole("dialog", { name: "„Handy Küche“ abmelden?" });
    // Solange die Liste lädt, sagt der Dialog das.
    expect(within(dialog).getByText("Zugänge werden geladen …")).toBeInTheDocument();
    expect(within(dialog).queryByRole("checkbox")).not.toBeInTheDocument();

    await act(async () => {
      release();
    });
    expect(await within(dialog).findByRole("checkbox", { name: "„Kalender Handy“ (Kalender-Adresse)" })).toBeChecked();
    expect(within(dialog).getByRole("checkbox", { name: "„Home Assistant“ (Programme (API))" })).not.toBeChecked();
    expect(within(dialog).queryByText("Zugänge werden geladen …")).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Abmelden" }));

    expect(await screen.findByText("„Handy Küche“ ist abgemeldet; 1 Zugang gelöscht")).toBeInTheDocument();
    await waitFor(() => expect(names(screen.getByRole("region", { name: TITLE }))).toEqual(["Home Assistant", "Homepage", "Node-RED"]));
  });

  it("sagt, wenn sich die Zugänge nicht laden ließen, dass die des Geräts weiter gelten", async () => {
    openWithList(() => Promise.reject(new CoreError("internal", "Etwas ging schief.")));
    await screen.findByRole("heading", { name: "Einstellungen", level: 1 });
    await userEvent.click(await screen.findByRole("button", { name: "Abmelden: Handy Küche" }));
    const dialog = screen.getByRole("dialog", { name: "„Handy Küche“ abmelden?" });
    expect(await within(dialog).findByText(/ließ sich nicht laden/)).toHaveTextContent(
      "Ob auf „Handy Küche“ Zugänge für andere Programme angelegt wurden, ließ sich nicht laden. Solche Zugänge gelten auch nach dem Abmelden weiter; löschen lassen sie sich unter „Zugänge für andere Programme“.",
    );
    expect(within(dialog).queryByRole("checkbox")).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Abmelden" }));
    expect(await screen.findByText("„Handy Küche“ ist abgemeldet")).toBeInTheDocument();
  });

  it("löscht auch beide, und meldet, was nicht ging", async () => {
    const core = open();
    await section();
    vi.spyOn(core.readTokens, "remove").mockRejectedValue(new CoreError("offline", "Der Server ist nicht erreichbar."));
    await userEvent.click(screen.getByRole("button", { name: "Abmelden: Handy Küche" }));
    const dialog = screen.getByRole("dialog", { name: "„Handy Küche“ abmelden?" });
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "„Home Assistant“ (Programme (API))" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Abmelden" }));
    expect(
      await screen.findByText("„Handy Küche“ ist abgemeldet. 2 Zugänge ließen sich nicht löschen; das geht unter „Zugänge für andere Programme“."),
    ).toBeInTheDocument();
  });

  it("fragt wie bisher, wenn die Zugänge nicht bekannt sind (Server vor 0.8.0)", async () => {
    open(["server-before-080"]);
    await section();
    await userEvent.click(await screen.findByRole("button", { name: "Abmelden: Handy Küche" }));
    const dialog = screen.getByRole("dialog", { name: "„Handy Küche“ abmelden?" });
    expect(within(dialog).queryByRole("checkbox")).not.toBeInTheDocument();
    expect(dialog).not.toHaveTextContent("Zugänge für andere Programme");
  });
});
