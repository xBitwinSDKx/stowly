/**
 * Die Attrappe seit 0.8.0: Schalter der Funktionen (Teil 5), Zugänge für andere Programme (Teil 6) und
 * die Etiketten nach Runde 1. Sie verhält sich dabei wie Kern und Server (src/contract/core.ts).
 */
import { describe, expect, it } from "vitest";

import { CoreError, LIMITS, READ_TOKEN_TEXTS, type Live } from "@/contract";

import { createMockCore, DEVICE_IDS } from ".";
import { mockFilledDesign, mockLayoutProblem, MOCK_DEFAULT_DESIGN } from "./labels";

const NOW = new Date("2026-11-13T10:00:00.000Z");

function mock(options: Parameters<typeof createMockCore>[0] = {}) {
  return createMockCore({ latency: 0, now: () => NOW, ...options });
}

function value<T>(live: Live<T>): T {
  const current = live.get();
  if (current === undefined) {
    throw new Error("Live-Wert ist noch nicht geladen");
  }
  return current;
}

async function expectCoreError(action: Promise<unknown>, code: CoreError["code"]): Promise<CoreError> {
  try {
    await action;
  } catch (error) {
    expect(error).toBeInstanceOf(CoreError);
    expect((error as CoreError).code).toBe(code);
    return error as CoreError;
  }
  throw new Error(`Erwartet war CoreError ${code}`);
}

const AI_OFF_KEPT = "Vorschläge von Claude sind in den Einstellungen unter „Funktionen“ ausgeschaltet; der API-Schlüssel bleibt gespeichert.";
const COOK_OFF = "„Was koche ich?“ ist in den Einstellungen unter „Funktionen“ ausgeschaltet.";

describe("Schalter der Funktionen", () => {
  it("sind anfangs alle an und wirken sofort, auch ohne Verbindung", async () => {
    const core = mock({ scenarios: ["offline"] });
    expect(value(core.data.settings)).toMatchObject({ cook_enabled: true, ai_enabled: true, shopping_enabled: true, stats_enabled: true });
    const pending = value(core.sync.status).pending;
    await core.settings.update({ shopping_enabled: false, stats_enabled: false });
    expect(value(core.data.settings)).toMatchObject({ shopping_enabled: false, stats_enabled: false, cook_enabled: true });
    expect(value(core.sync.status).pending).toBe(pending + 1);
  });

  it("nehmen nur an oder aus", async () => {
    const core = mock();
    const refused = await expectCoreError(core.settings.update({ cook_enabled: "aus" as unknown as boolean }), "invalid");
    expect(refused.message).toBe("Ein Schalter ist an oder aus.");
    expect(value(core.data.settings).cook_enabled).toBe(true);
  });

  it("gibt es als Ausgangslagen: alles aus oder nur die KI", () => {
    expect(value(mock({ scenarios: ["features-off"] }).data.settings)).toMatchObject({ cook_enabled: false, ai_enabled: false, shopping_enabled: false, stats_enabled: false });
    expect(value(mock({ scenarios: ["ai-off"] }).data.settings)).toMatchObject({ cook_enabled: true, ai_enabled: false, shopping_enabled: true, stats_enabled: true });
  });

  it("lehnt ein Server vor 0.8.0 beim Abgleich ab: Der Schalter springt zurück, und das Problem nennt den Grund", async () => {
    const core = mock({ scenarios: ["server-before-080"] });
    expect(value(core.data.settings)).not.toHaveProperty("cook_enabled");
    core.control.setOnline(false);
    await core.settings.update({ cook_enabled: false, warn_days: 5 });
    // Bis zum Abgleich gilt es auf diesem Gerät.
    expect(value(core.data.settings)).toMatchObject({ cook_enabled: false, warn_days: 5 });

    core.control.setOnline(true);
    await expect.poll(() => value(core.sync.problems).length).toBe(1);
    // Der ganze Befehl ist abgelehnt, auch die Vorlaufzeit darin.
    expect(value(core.data.settings)).not.toHaveProperty("cook_enabled");
    expect(value(core.data.settings).warn_days).not.toBe(5);
    expect(value(core.sync.problems)[0]).toMatchObject({
      status: "rejected",
      code: "invalid",
      message: "Der Befehl entspricht nicht dem Vertrag: settings.update.changes.cook_enabled (extra_forbidden).",
      command: { type: "settings.update", changes: { cook_enabled: false, warn_days: 5 } },
    });

    // Zwei Schalter in einem Befehl: der Satz von 0.7.1 mit „und 1 weitere“.
    await core.settings.update({ shopping_enabled: false, stats_enabled: false });
    await expect.poll(() => value(core.sync.problems).length).toBe(2);
    expect(value(core.sync.problems)[0]?.message).toBe("Der Befehl entspricht nicht dem Vertrag: settings.update.changes.shopping_enabled (extra_forbidden) und 1 weitere.");
    expect(value(core.data.settings)).not.toHaveProperty("shopping_enabled");
  });
});

describe("Vorschläge von Claude ausgeschaltet", () => {
  it("meldet die Einrichtung als nicht eingerichtet, mit dem Satz des Servers", async () => {
    const core = mock({ scenarios: ["ai-off"] });
    expect(await core.ai.load()).toMatchObject({ key_set: true, configured: false, problem: AI_OFF_KEPT });
    await core.settings.update({ cook_enabled: false });
    expect(await core.ai.load()).toMatchObject({ configured: false, problem: "„Was koche ich?“ ist in den Einstellungen unter „Funktionen“ ausgeschaltet; der API-Schlüssel bleibt gespeichert." });
    // Ohne Schlüssel endet der Satz ohne ihn.
    const plain = mock({ scenarios: ["features-off"] });
    expect(await plain.ai.load()).toMatchObject({ key_set: false, configured: false, problem: COOK_OFF });
    await plain.settings.update({ cook_enabled: true });
    expect((await plain.ai.load()).problem).toBe("Vorschläge von Claude sind in den Einstellungen unter „Funktionen“ ausgeschaltet.");
  });

  it("lehnt Prüfen und Fragen vor allem anderen ab (503, Grund disabled)", async () => {
    const core = mock({ scenarios: ["ai-off"] });
    const check = await expectCoreError(core.ai.check({}), "not_configured");
    expect(check.message).toBe(AI_OFF_KEPT);
    expect(check.details).toMatchObject({ reason: "disabled" });
    const start = await expectCoreError(core.ai.start({ wish: "", focus: [] }), "not_configured");
    expect(start.details).toMatchObject({ reason: "disabled" });

    await core.settings.update({ ai_enabled: true });
    expect(await core.ai.load()).toMatchObject({ configured: true, problem: null });
    expect((await core.ai.check({})).state).toBe("ok");
  });
});

describe("Zugänge für andere Programme", () => {
  it("zeigt ein paar Beispiele, das neueste zuerst, mit dem heutigen Namen des Geräts", async () => {
    const core = mock();
    const list = await core.readTokens.list();
    expect(list.limit).toBe(LIMITS.read_tokens);
    expect(list.tokens.map((token) => [token.name, token.kind])).toEqual([
      ["Kalender Handy", "calendar"],
      ["Home Assistant", "api"],
      ["Homepage", "api"],
      ["Node-RED", "api"],
    ]);
    expect(list.tokens[3]).toMatchObject({ created_by_id: DEVICE_IDS.tablet, last_used_at: null });
    expect(list.tokens.every((token) => !("secret" in token))).toBe(true);
  });

  it("legt beide Arten an: Der Schlüssel steht nur in der Antwort, die Adresse richtet sich nach der Art", async () => {
    const core = mock({ scenarios: ["empty"] });
    expect((await core.readTokens.list()).tokens).toEqual([]);
    const api = await core.readTokens.create({ name: "  Homepage  ", kind: "api" });
    expect(api.secret).toMatch(/^[A-Za-z0-9_-]{43}$/);
    expect(api.path).toBe("/api/read/v1/expiring");
    expect(api.token).toMatchObject({ name: "Homepage", kind: "api", created_by_id: DEVICE_IDS.current, last_used_at: null });
    const calendar = await core.readTokens.create({ name: "Kalender", kind: "calendar" });
    expect(calendar.path).toBe(`/api/read/v1/calendar/${calendar.secret}.ics`);
    expect(calendar.secret).not.toBe(api.secret);
    expect((await core.readTokens.list()).tokens.map((token) => token.name)).toEqual(["Kalender", "Homepage"]);
  });

  it("prüft die Eingaben, hält die Grenze und löscht", async () => {
    const core = mock({ scenarios: ["read-tokens-full"] });
    expect((await expectCoreError(core.readTokens.create({ name: " ", kind: "api" }), "invalid")).message).toBe("Der Zugang braucht einen Namen, etwa „Homepage“.");
    await expectCoreError(core.readTokens.create({ name: "x".repeat(LIMITS.read_token_name + 1), kind: "api" }), "invalid");
    await expectCoreError(core.readTokens.create({ name: "Uhr", kind: "mqtt" as "api" }), "invalid");

    const tokens = (await core.readTokens.list()).tokens;
    expect(tokens).toHaveLength(LIMITS.read_tokens);
    const full = await expectCoreError(core.readTokens.create({ name: "Noch einer", kind: "api" }), "conflict");
    expect(full.message).toBe("Es gibt schon 20 Zugänge für andere Programme. Bitte erst einen löschen.");
    expect(full.details).toMatchObject({ limit: LIMITS.read_tokens });

    const first = tokens[0];
    if (!first) {
      throw new Error("Kein Zugang");
    }
    await core.readTokens.remove(first.id);
    expect((await core.readTokens.list()).tokens).toHaveLength(LIMITS.read_tokens - 1);
    expect((await expectCoreError(core.readTokens.remove(first.id), "not_found")).message).toBe(READ_TOKEN_TEXTS.gone);
    expect((await core.readTokens.create({ name: "Noch einer", kind: "api" })).token.name).toBe("Noch einer");
  });

  it("braucht Server und Anmeldung, und einen Server ab 0.8.0", async () => {
    const offline = mock({ scenarios: ["offline"] });
    await expectCoreError(offline.readTokens.list(), "offline");
    const old = mock({ scenarios: ["server-before-080"] });
    expect((await expectCoreError(old.readTokens.list(), "not_supported")).message).toBe(READ_TOKEN_TEXTS.unsupported);
    await expectCoreError(old.readTokens.create({ name: "Homepage", kind: "api" }), "not_supported");
    await expectCoreError(old.readTokens.remove("80000000-0000-4000-8000-000000000001"), "not_found");
    await expectCoreError(mock({ scenarios: ["signed-out"] }).readTokens.list(), "unauthorized");
  });
});

describe("Etiketten wie der Server seit 0.8.0", () => {
  it("rät bei zu wenig Platz neben dem QR-Code nur, was passt", () => {
    const plain = MOCK_DEFAULT_DESIGN.package;
    expect(mockLayoutProblem("package", "62", { ...plain, turned: true })).toBe(
      "Neben dem QR-Code bleibt zu wenig Platz für die Felder: QR-Code kleiner wählen, nicht drehen, übereinander stellen, das Etikett länger machen oder ein größeres Etikett nehmen.",
    );
    expect(mockLayoutProblem("package", "29", { ...plain, length_mm: 29 })).toBe(
      "Neben dem QR-Code bleibt zu wenig Platz für die Felder: das Etikett länger machen oder ein größeres Etikett nehmen.",
    );
  });

  it("speichert aufgefüllt und zeichnet die Vorschau für die Art, die die App nennt", async () => {
    const core = mock();
    const { design } = await core.labels.design();
    const { turned: _turned, ...withoutTurned } = design.package;
    const saved = await core.labels.save({ ...design, package: { ...withoutTurned, length_mm: 40 } });
    expect(saved.design).toEqual(mockFilledDesign({ ...design, package: { ...design.package, length_mm: 40 } }));
    expect(saved.design.package.turned).toBe(false);
    // Ein Etikett der Zone mit den Feldern einer Packung: Die Art der Anfrage zählt, nicht die Felder.
    await expectCoreError(core.labels.preview({ kind: "zone", paper: "62", layout: design.package, data: null }), "invalid");
  });
});
