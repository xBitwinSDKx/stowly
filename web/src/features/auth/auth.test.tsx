/**
 * Anmeldung: Vorschlag für den Gerätenamen, Meldungen zu jedem Fehler, Wartezeit, der Hinweis zum
 * vergessenen Passwort.
 */
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CoreError } from "@/contract";
import { renderApp } from "@/app/render.test-setup";
import { MOCK_PASSWORD } from "@/mock";
import { setTestViewport } from "@/ui/testing";

import { loginErrorText, suggestDeviceName, waitText } from ".";

afterEach(() => {
  vi.useRealTimers();
});

async function submit(password = MOCK_PASSWORD): Promise<void> {
  await userEvent.type(screen.getByLabelText("Haushalts-Passwort"), password);
  await userEvent.click(screen.getByRole("button", { name: "Anmelden" }));
}

describe("Vorschlag für den Gerätenamen", () => {
  it("richtet sich nach Bedienung und Bildschirmgröße und bleibt neutral", () => {
    setTestViewport(1280);
    expect(suggestDeviceName()).toBe("Rechner");
    setTestViewport(375);
    expect(suggestDeviceName()).toBe("Handy");
    setTestViewport(1024, true);
    expect(suggestDeviceName()).toBe("Tablet");
  });
});

describe("waitText", () => {
  it("nennt Sekunden und Minuten", () => {
    expect(waitText(0.2)).toBe("1 Sekunde");
    expect(waitText(42)).toBe("42 Sekunden");
    expect(waitText(60)).toBe("1 Minute");
    expect(waitText(61)).toBe("2 Minuten");
    expect(waitText(300)).toBe("5 Minuten");
  });
});

describe("loginErrorText", () => {
  it("hat für jeden Fehler der Anmeldung einen eigenen Satz", () => {
    expect(loginErrorText(new CoreError("invalid_password"))).toBe("Das Passwort stimmt nicht.");
    expect(loginErrorText(new CoreError("not_configured"))).toContain("noch kein Haushalts-Passwort gesetzt");
    expect(loginErrorText(new CoreError("offline"))).toContain("Der Server ist nicht erreichbar.");
    expect(loginErrorText(new CoreError("protocol_mismatch"))).toContain("passt nicht zum Server");
    expect(loginErrorText(new CoreError("invalid", "Der Name des Geräts ist zu lang (höchstens 60 Zeichen)."))).toBe("Der Name des Geräts ist zu lang (höchstens 60 Zeichen).");
    expect(loginErrorText(new CoreError("invalid"))).toContain("Bitte das Passwort und einen Namen");
    // Hält ein anderer Tab die lokale Datenbank fest, sagt der Kern genau das.
    expect(loginErrorText(new CoreError("not_supported", "Ein anderer Tab mit einer älteren Version von Stowly hält die lokalen Daten fest."))).toBe(
      "Ein anderer Tab mit einer älteren Version von Stowly hält die lokalen Daten fest.",
    );
    expect(loginErrorText(new Error("kaputt"))).toBe("Die Anmeldung ist fehlgeschlagen. Bitte noch einmal versuchen.");
  });
});

describe("Anmeldung", () => {
  it("verlangt Passwort und Gerätenamen, bevor sie den Kern fragt", async () => {
    const core = renderApp({ scenarios: ["signed-out"] });
    const login = vi.spyOn(core.session, "login");

    await userEvent.click(screen.getByRole("button", { name: "Anmelden" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Bitte das Haushalts-Passwort eingeben.");

    await userEvent.type(screen.getByLabelText("Haushalts-Passwort"), "x");
    await userEvent.clear(screen.getByLabelText("Name dieses Geräts"));
    await userEvent.click(screen.getByRole("button", { name: "Anmelden" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Bitte diesem Gerät einen Namen geben.");
    expect(login).not.toHaveBeenCalled();
  });

  it("sagt aufklappbar, wie ein vergessenes Passwort neu gesetzt wird: einmal, am Login", async () => {
    renderApp({ scenarios: ["signed-out"] });
    const summary = screen.getByText("Passwort vergessen?");
    const details = summary.closest("details");
    expect(details).not.toHaveAttribute("open");
    const hint = screen.getByText(/^Ein neues setzt, wer den Server betreibt/);
    expect(hint).not.toBeVisible();

    await userEvent.click(summary);
    expect(details).toHaveAttribute("open");
    expect(hint).toBeVisible();
    expect(hint).toHaveTextContent(
      "Ein neues setzt, wer den Server betreibt: im Terminal des Containers python -m stowly --set-password eingeben. Es gilt sofort, ohne Neustart; angemeldete Geräte bleiben angemeldet. Anleitung: docs/betrieb.md, Abschnitt 19; mit Docker Compose Abschnitt 3.",
    );
    expect(within(hint).getByText("python -m stowly --set-password").tagName).toBe("CODE");
    expect(screen.getAllByText("Passwort vergessen?")).toHaveLength(1);
    // Aufklappen meldet nicht an.
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("zeigt das Passwort auf Wunsch im Klartext", async () => {
    renderApp({ scenarios: ["signed-out"] });
    const password = screen.getByLabelText("Haushalts-Passwort");
    expect(password).toHaveAttribute("type", "password");
    await userEvent.click(screen.getByRole("button", { name: "Passwort anzeigen" }));
    expect(password).toHaveAttribute("type", "text");
    await userEvent.click(screen.getByRole("button", { name: "Passwort verbergen" }));
    expect(password).toHaveAttribute("type", "password");
  });

  it("meldet mit dem vorgeschlagenen Gerätenamen an", async () => {
    const core = renderApp({ scenarios: ["signed-out"] });
    await submit();
    expect(await screen.findByRole("heading", { name: "Bestand" })).toBeInTheDocument();
    expect(core.session.state.get()).toMatchObject({ status: "signed_in", device: { name: "Rechner" } });
  });

  it("sagt, wenn der Server nicht erreichbar ist", async () => {
    renderApp({ scenarios: ["signed-out", "offline"] });
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("Der Server ist nicht erreichbar. Zum Anmelden braucht es eine Verbindung zum Server.");
  });

  it.each([
    ["not_configured", "Auf dem Server ist noch kein Haushalts-Passwort gesetzt."],
    ["protocol_mismatch", "Diese Version der App passt nicht zum Server."],
  ] as const)("erklärt %s", async (code, text) => {
    const core = renderApp({ scenarios: ["signed-out"] });
    vi.spyOn(core.session, "login").mockRejectedValue(new CoreError(code));
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
  });

  it("nennt nach zu vielen Fehlversuchen die Wartezeit und sperrt die Schaltfläche so lange", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const core = renderApp({ scenarios: ["signed-out"] });
    vi.spyOn(core.session, "login").mockRejectedValueOnce(new CoreError("rate_limited", "Zu viele Fehlversuche.", { retry_after_s: 42 }));

    await user.type(screen.getByLabelText("Haushalts-Passwort"), "falsch");
    await user.click(screen.getByRole("button", { name: "Anmelden" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Zu viele Fehlversuche");
    expect(screen.getByRole("alert")).toHaveTextContent("Nächster Versuch in 42 Sekunden.");
    expect(screen.getByRole("button", { name: "Anmelden" })).toBeUnavailable();

    act(() => {
      vi.advanceTimersByTime(30_000);
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Nächster Versuch in 12 Sekunden.");

    act(() => {
      vi.advanceTimersByTime(13_000);
    });
    await waitFor(() => expect(screen.getByRole("button", { name: "Anmelden" })).toBeAvailable());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("weist auf die Folgen einer http-Adresse hin", () => {
    renderApp({ scenarios: ["signed-out", "insecure"] });
    expect(screen.getByText("Kein Scannen über diese Adresse")).toBeInTheDocument();
  });

  it("bestätigt das Abmelden", async () => {
    const core = renderApp();
    await screen.findByRole("heading", { name: "Bestand" });
    await act(async () => {
      await core.session.logout();
    });
    expect(await screen.findByText("Abgemeldet")).toBeInTheDocument();
    expect(screen.getByText("Die lokale Kopie der Daten wurde von diesem Gerät gelöscht.")).toBeInTheDocument();
  });
});

describe("Anmeldung nach einer Sperre oder dem Abmelden", () => {
  it("schlägt den Namen vor, unter dem das Gerät zuletzt angemeldet war", async () => {
    const core = renderApp({ scenarios: ["revoked"] });
    expect(screen.getByText("Dieses Gerät wurde abgemeldet")).toBeInTheDocument();
    // Nicht „Rechner": So steht das Gerät nach der Sperre nicht unter zweitem Namen in der Geräteliste.
    expect(screen.getByLabelText("Name dieses Geräts")).toHaveValue("Dieses Gerät");
    await submit();
    await screen.findByRole("heading", { name: "Bestand" });
    expect(core.session.state.get()).toMatchObject({ status: "signed_in", device: { name: "Dieses Gerät" } });
  });

  it("bleibt beim neutralen Vorschlag, wenn das Gerät noch nie angemeldet war", () => {
    renderApp({ scenarios: ["signed-out"] });
    expect(screen.getByLabelText("Name dieses Geräts")).toHaveValue("Rechner");
  });

  it("zeigt bei einem zu langen Gerätenamen den genauen Satz des Kerns", async () => {
    renderApp({ scenarios: ["signed-out"] });
    await userEvent.clear(screen.getByLabelText("Name dieses Geräts"));
    await userEvent.type(screen.getByLabelText("Name dieses Geräts"), "g".repeat(61));
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("Der Name des Geräts ist zu lang (höchstens 60 Zeichen).");
  });

  it("bietet auch vor der Anmeldung an, eine neue Fassung der App zu laden", async () => {
    const core = renderApp({ scenarios: ["signed-out", "update"] });
    const applyUpdate = vi.spyOn(core.app, "applyUpdate");
    expect(screen.getByText("Neue Fassung der App")).toBeInTheDocument();
    expect(screen.getByText("Sie ist geladen und gilt, sobald Stowly neu geladen ist.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Neu laden" }));
    expect(applyUpdate).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(screen.queryByText("Neue Fassung der App")).not.toBeInTheDocument());
  });
});
