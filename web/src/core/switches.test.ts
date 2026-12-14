/**
 * Funktionen ein- und ausschalten (seit 0.8.0; docs/plan-0.8.md, Teil 5): die Schalter über
 * `settings.update`, auch offline, ein Server vor 0.8.0, der sie ablehnt, und die KI, die der Server
 * ausgeschaltet nicht mehr einrichtet (503 `disabled`).
 */
import { afterEach, describe, expect, it } from "vitest";

import type { HouseholdSettings } from "@/contract";

import { FAKE_AI_OFF, FAKE_COOK_OFF, FAKE_KEY_KEPT } from "./testing/fake-server";
import { commandsOf, disposeAll, expectCoreError, signedIn, value } from "./testing/harness";

afterEach(disposeAll);

const KEY = "sk-ant-api03-schluessel-fuer-die-tests";

describe("Schalter der Funktionen", () => {
  it("schalten sofort, auch offline, und gehen als settings.update an den Server", async () => {
    const { core, network, server } = await signedIn();
    expect(value(core.data.settings)).toMatchObject({ cook_enabled: true, ai_enabled: true, shopping_enabled: true, stats_enabled: true });

    network.offline = true;
    await core.settings.update({ cook_enabled: false, shopping_enabled: false });
    // Auf diesem Gerät gilt es sofort; die übrigen Schalter bleiben.
    expect(value(core.data.settings)).toMatchObject({ cook_enabled: false, ai_enabled: true, shopping_enabled: false, stats_enabled: true });
    expect(value(core.sync.status).pending).toBe(1);

    network.offline = false;
    await core.sync.now();
    const sent = commandsOf(server.syncRequests.at(-1)).filter((command) => command.type === "settings.update");
    expect(sent).toEqual([expect.objectContaining({ changes: { cook_enabled: false, shopping_enabled: false } })]);
    expect(value(core.data.settings)).toMatchObject({ cook_enabled: false, shopping_enabled: false });
    expect(value(core.sync.problems)).toEqual([]);

    // Ein anderes Gerät schaltet die Statistik aus: Es kommt mit dem Abgleich.
    server.act({ type: "settings.update", changes: { stats_enabled: false } });
    await core.sync.now();
    expect(value(core.data.settings).stats_enabled).toBe(false);
  });

  it("nimmt nur an oder aus; ohne Wirkung entsteht kein Befehl", async () => {
    const { core } = await signedIn();
    const refused = await expectCoreError(core.settings.update({ cook_enabled: "aus" as unknown as boolean }), "invalid");
    expect(refused.message).toBe("Ein Schalter ist an oder aus.");
    await expectCoreError(core.settings.update({ ai_enabled: null as unknown as boolean }), "invalid");
    await core.settings.update({});
    expect(value(core.sync.status).pending).toBe(0);
  });

  it("lässt die anderen Schalter unberührt, wenn ein Server vor 0.8.0 keine liefert", async () => {
    const { core, server } = await signedIn();
    // Wie nach dem Zurückgehen auf 0.7.x: Die Einstellungen kommen ohne Schalter.
    server.before080 = true;
    server.putSettings({ warn_days: 10 });
    await core.sync.now();
    const settings: Partial<HouseholdSettings> = value(core.data.settings);
    expect(settings.warn_days).toBe(10);
    expect(settings).not.toHaveProperty("cook_enabled");
    // Ein Befehl ohne Schalter geht weiter durch und fügt keine hinzu.
    await core.settings.update({ warn_days: 12 });
    await core.sync.now();
    expect(value(core.data.settings)).not.toHaveProperty("stats_enabled");
    expect(value(core.sync.problems)).toEqual([]);
  });
});

describe("Server vor 0.8.0 (nach dem Zurückgehen auf 0.7.x)", () => {
  it("lehnt einen Schalter ab: Sync-Problem mit dem Satz von 0.7.1, und der Schalter springt zurück", async () => {
    const { core, server } = await signedIn();
    server.before080 = true;
    await core.settings.update({ cook_enabled: false });
    expect(value(core.data.settings).cook_enabled).toBe(false);

    await core.sync.now();
    const [problem] = value(core.sync.problems);
    expect(problem).toMatchObject({
      status: "rejected",
      code: "invalid",
      message: "Der Befehl entspricht nicht dem Vertrag: settings.update.changes.cook_enabled (extra_forbidden).",
      command: { type: "settings.update", changes: { cook_enabled: false } },
    });
    // Wieder, was der Server hat: Dort war „Was koche ich?“ an.
    expect(value(core.data.settings).cook_enabled).toBe(true);
    expect(value(core.sync.status).pending).toBe(0);

    // Zwei Schalter in einem Befehl: Der Satz nennt den ersten und zählt den Rest.
    await core.settings.update({ shopping_enabled: false, stats_enabled: false });
    await core.sync.now();
    expect(value(core.sync.problems)[0]?.message).toBe("Der Befehl entspricht nicht dem Vertrag: settings.update.changes.shopping_enabled (extra_forbidden) und 1 weitere.");
    expect(value(core.data.settings)).toMatchObject({ shopping_enabled: true, stats_enabled: true });
  });
});

describe("KI in den Einstellungen ausgeschaltet", () => {
  it("meldet die Einrichtung als „nicht eingerichtet“ mit dem Satz des Servers; der Schlüssel bleibt", async () => {
    const { core } = await signedIn();
    await core.ai.update({ key: KEY });
    expect(await core.ai.load()).toMatchObject({ configured: true, key_set: true, problem: null });

    await core.settings.update({ ai_enabled: false });
    await core.sync.now();
    const off = await core.ai.load();
    expect(off).toMatchObject({ configured: false, key_set: true, problem: `${FAKE_AI_OFF}${FAKE_KEY_KEPT}` });
    expect(off.problem).toBe("Vorschläge von Claude sind in den Einstellungen unter „Funktionen“ ausgeschaltet; der API-Schlüssel bleibt gespeichert.");
    expect(off.key_set_at).not.toBeNull();

    // „Was koche ich?“ aus nimmt die Vorschläge mit, und der Satz sagt das.
    await core.settings.update({ ai_enabled: true, cook_enabled: false });
    await core.sync.now();
    expect((await core.ai.load()).problem).toBe("„Was koche ich?“ ist in den Einstellungen unter „Funktionen“ ausgeschaltet; der API-Schlüssel bleibt gespeichert.");

    // Ohne Schlüssel endet der Satz mit „ausgeschaltet.“
    await core.ai.update({ key: null });
    expect((await core.ai.load()).problem).toBe(`${FAKE_COOK_OFF}.`);

    // Wieder an: eingerichtet wie zuvor, sobald ein Schlüssel da ist.
    await core.settings.update({ cook_enabled: true });
    await core.sync.now();
    await core.ai.update({ key: KEY });
    expect(await core.ai.load()).toMatchObject({ configured: true, problem: null });
  });

  it("lehnt Prüfen und Vorschläge mit not_configured und details.reason disabled ab, vor allem anderen", async () => {
    const { core, server } = await signedIn();
    await core.ai.update({ key: KEY });
    await core.settings.update({ ai_enabled: false });
    await core.sync.now();

    const check = await expectCoreError(core.ai.check(), "not_configured");
    expect(check.message).toBe(`${FAKE_AI_OFF}${FAKE_KEY_KEPT}`);
    expect(check.details).toMatchObject({ status: 503, reason: "disabled" });
    // Auch mit einem Schlüssel in der Anfrage geht nichts an Anthropic.
    expect((await expectCoreError(core.ai.check({ key: KEY }), "not_configured")).details).toMatchObject({ reason: "disabled" });
    expect(server.aiChecks).toEqual([]);

    // Vorschläge: auch ohne Produkt im Bestand zuerst „ausgeschaltet“, nicht „kein Produkt“.
    const start = await expectCoreError(core.ai.start({}), "not_configured");
    expect(start.details).toMatchObject({ reason: "disabled" });
    expect(start.message).toBe(`${FAKE_AI_OFF}${FAKE_KEY_KEPT}`);
    expect(server.cookStarts).toEqual([]);
  });
});
