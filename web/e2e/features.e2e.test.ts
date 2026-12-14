/**
 * Schalter für Funktionen Ende zu Ende (seit 0.8.0; docs/plan-0.8.md, Teil 5): „Was koche ich?“, Vorschläge von
 * Claude, Einkaufsliste und Statistik. Sie gehören dem Haushalt, gehen mit dem Abgleich an alle Geräte und haben
 * je eine eigene Feld-Uhr. Der Server liest sie bei Gebrauch (server/stowly/features.py).
 *
 * - **Zwei Geräte** mit dem echten Kern: Was eines schaltet, auch offline, sieht das andere nach seinem
 *   Abgleich. Schalten beide zugleich verschiedene Schalter, bleiben beide; beim selben gilt die spätere
 *   Änderung, auch wenn die frühere zuletzt ankommt.
 * - **KI aus** (`ai_enabled` oder `cook_enabled`): `POST /api/cook/ideas` und `POST /api/server-config/ai/check`
 *   antworten 503 `not_configured` mit `details.reason: disabled`, und an Anthropic (hier nachgebildet,
 *   support/anthropic.ts) geht nichts. `GET /api/server-config/ai` meldet `configured: false` mit dem Satz als
 *   `problem`; der Schlüssel bleibt gespeichert. Wieder an, geht alles wie vorher.
 * - **Einkaufsliste aus:** Sie ruht. Das nachgebildete Home Assistant (support/ha.ts) bekommt für Bring! nichts,
 *   weder hin noch zurück, und die Zusammenfassung für den Sensor meldet sie leer. Der Server führt sie still
 *   weiter, auch die Einträge zum Mindestbestand. Wieder an, gleicht Bring! mit der aktuellen Liste ab.
 *
 * Für die Reaktionen des Servers schaltet ein Prüfgerät über die Schnittstelle (support/raw.ts): So hängen sie
 * nicht an der App.
 */
import { randomUUID } from "node:crypto";

import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import { LIMITS, type AiConfig, type CookJob, type ErrorBody, type HaSummary, type HouseholdSettings, type SettingsChanges } from "@/contract";

import { FakeAnthropic } from "./support/anthropic";
import { firstZone } from "./support/data";
import { disposeDevices, MINUTE, signedIn, until, value, type Device } from "./support/device";
import { FakeHomeAssistant } from "./support/ha";
import { expectSameAsServer, RawClient } from "./support/raw";
import { sleep, startServer, type ServerHandle } from "./support/server";

type Switches = Pick<HouseholdSettings, "cook_enabled" | "ai_enabled" | "shopping_enabled" | "stats_enabled">;

const ALL_ON: Required<Switches> = { cook_enabled: true, ai_enabled: true, shopping_enabled: true, stats_enabled: true };

/** Die Sätze des Servers (server/stowly/aiconfig.py). */
const AI_OFF = "Vorschläge von Claude sind in den Einstellungen unter „Funktionen“ ausgeschaltet";
const COOK_OFF = "„Was koche ich?“ ist in den Einstellungen unter „Funktionen“ ausgeschaltet";
const KEY_KEPT = "; der API-Schlüssel bleibt gespeichert.";

/** Schaltet über die Schnittstelle, wie es ein Gerät mit `settings.update` täte. */
async function switchTo(raw: RawClient, changes: SettingsChanges): Promise<void> {
  const answer = await raw.send([{ type: "settings.update", changes }]);
  expect(answer.results.map((result) => result.status)).toEqual(["applied"]);
}

/** Die Schalter, wie ein Gerät sie gerade sieht. */
function switchesOf(device: Device): Switches {
  const settings = value(device.core.data.settings);
  return { cook_enabled: settings?.cook_enabled, ai_enabled: settings?.ai_enabled, shopping_enabled: settings?.shopping_enabled, stats_enabled: settings?.stats_enabled };
}

describe("Zwei Geräte", () => {
  let server: ServerHandle;
  let raw: RawClient;

  beforeAll(async () => {
    server = await startServer();
    raw = await RawClient.login(server.url, "Prüfer");
  });

  afterAll(async () => {
    await server?.dispose();
  });

  afterEach(async () => {
    await disposeDevices();
    // Jeder Test beginnt mit allem an; die Änderung des Prüfgeräts ist die späteste und gilt.
    await switchTo(raw, ALL_ON);
  });

  it("was ein Gerät schaltet, auch offline, sieht das andere nach seinem Abgleich", async () => {
    const kitchen = await signedIn(server.url, "Küche");
    const cellar = await signedIn(server.url, "Keller");
    expect(switchesOf(cellar)).toEqual(ALL_ON);

    // Online: gilt auf dem Gerät sofort, beim anderen nach seinem Abgleich.
    await kitchen.core.settings.update({ shopping_enabled: false });
    expect(switchesOf(kitchen).shopping_enabled).toBe(false);
    await kitchen.sync();
    expect(switchesOf(cellar).shopping_enabled).toBe(true);
    await cellar.sync();
    expect(switchesOf(cellar)).toEqual({ ...ALL_ON, shopping_enabled: false });
    await expectSameAsServer(cellar, raw);

    // Das andere Gerät schaltet sie wieder an.
    await cellar.core.settings.update({ shopping_enabled: true });
    await cellar.sync();
    await kitchen.sync();
    expect(switchesOf(kitchen).shopping_enabled).toBe(true);

    // Offline: gilt auf dem Gerät sofort, wartet in der Outbox und kommt mit dem nächsten Abgleich an.
    kitchen.net.online = false;
    await kitchen.core.settings.update({ shopping_enabled: false });
    expect(switchesOf(kitchen).shopping_enabled).toBe(false);
    expect(kitchen.status.pending).toBe(1);
    await kitchen.trySync();
    expect(kitchen.status).toMatchObject({ online: false, pending: 1 });
    await cellar.sync();
    expect(switchesOf(cellar).shopping_enabled).toBe(true);

    kitchen.net.online = true;
    await kitchen.sync();
    await cellar.sync();
    expect(switchesOf(cellar)).toEqual({ ...ALL_ON, shopping_enabled: false });
    const snapshot = await expectSameAsServer(kitchen, raw);
    await expectSameAsServer(cellar, raw);
    expect(snapshot.settings).toMatchObject({ shopping_enabled: false });
  });

  it("je Schalter eine Feld-Uhr: Verschiedene Schalter zugleich bleiben beide, beim selben gilt die spätere Änderung", async () => {
    const kitchen = await signedIn(server.url, "Küche");
    const cellar = await signedIn(server.url, "Keller");

    // Die Küche schaltet offline die Einkaufsliste aus, der Keller danach online die Statistik.
    kitchen.net.online = false;
    await kitchen.core.settings.update({ shopping_enabled: false });
    await cellar.core.settings.update({ stats_enabled: false });
    await cellar.sync();
    kitchen.net.online = true;
    await kitchen.sync();
    await cellar.sync();
    for (const device of [kitchen, cellar]) {
      expect(switchesOf(device), device.name).toEqual({ ...ALL_ON, shopping_enabled: false, stats_enabled: false });
      await expectSameAsServer(device, raw);
    }

    // Derselbe Schalter: Der Keller schaltet die Einkaufsliste jetzt an. Die Küche hatte sie früher (vor fünf
    // Minuten, ohne Netz) ausgeschaltet und dabei „Was koche ich?“ dazu; das kommt erst danach an.
    await cellar.core.settings.update({ shopping_enabled: true });
    await cellar.sync();
    await kitchen.ago(5 * MINUTE, () => kitchen.core.settings.update({ shopping_enabled: false, cook_enabled: false }));
    await kitchen.sync();
    await cellar.sync();
    for (const device of [kitchen, cellar]) {
      expect(switchesOf(device), device.name).toEqual({ ...ALL_ON, stats_enabled: false, cook_enabled: false });
      await expectSameAsServer(device, raw);
    }
    // Das Protokoll nennt die unterlegene Änderung.
    const events = await raw.events({ entity: "settings" });
    const last = events.find((event) => event.type === "settings.updated" && event.device_id === kitchen.session.id);
    expect(last?.data).toMatchObject({ changes: { cook_enabled: { old: true, new: false } }, superseded: { shopping_enabled: false } });
  });
});

describe("KI aus", () => {
  let fake: FakeAnthropic;
  let server: ServerHandle;
  /** Schaltet. */
  let admin: RawClient;
  /** Fragt nach Vorschlägen und prüft. */
  let cook: RawClient;

  beforeAll(async () => {
    fake = new FakeAnthropic();
    await fake.start();
    // Mit Stufe info: Beim Start nennt der Server den Satz.
    server = await startServer({ anthropicUrl: fake.url, env: { STOWLY_LOG_LEVEL: "info" } });
    admin = await RawClient.login(server.url, "Einstellungen");
    cook = await RawClient.login(server.url, "Küche");
  });

  afterAll(async () => {
    await disposeDevices();
    await server?.dispose();
    await fake?.close();
  });

  async function aiConfig(): Promise<AiConfig> {
    const response = await cook.request("GET", "/api/server-config/ai");
    expect(response.status).toBe(200);
    expect(response.headers.get("cache-control")).toBe("no-store");
    return (await response.json()) as AiConfig;
  }

  /** 503 `not_configured` mit `details.reason: disabled` und dem Satz, auch sie mit no-store. */
  async function expectDisabled(response: Response, message: string): Promise<void> {
    expect(response.status).toBe(503);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(((await response.json()) as ErrorBody).error).toEqual({ code: "not_configured", message, details: { reason: "disabled" } });
  }

  /** Vorschläge holen, prüfen mit dem gespeicherten und mit einem eingegebenen Schlüssel: alles 503. */
  async function expectRefused(message: string): Promise<void> {
    await expectDisabled(await cook.request("POST", "/api/cook/ideas", {}), message);
    await expectDisabled(await cook.request("POST", "/api/cook/ideas", { wish: "etwas Schnelles" }), message);
    await expectDisabled(await cook.request("POST", "/api/server-config/ai/check", {}), message);
    await expectDisabled(await cook.request("POST", "/api/server-config/ai/check", { key: fake.key }), message);
    // Eine falsche Eingabe bleibt zuerst ein Fehler der Eingabe.
    expect((await cook.request("POST", "/api/cook/ideas", { wish: "x".repeat(LIMITS.cook_wish + 1) })).status).toBe(422);
  }

  it("lehnt Vorschläge und die Prüfung ab, ohne Anthropic zu fragen; der Schlüssel bleibt; wieder an geht alles", { timeout: 120_000 }, async () => {
    // Ein Produkt mit Namen im Bestand: Ohne lehnte der Server Vorschläge mit 409 ab.
    const pantry = await signedIn(server.url, "Speisekammer");
    await pantry.core.stock.store({ product: { kind: "new", name: "Spaghetti", quantity: "500 g" }, zone_id: firstZone(pantry).id, best_before: null, count: 2 });
    await pantry.sync();
    await disposeDevices();

    // Ohne Schlüssel und KI aus: Der Schalter geht vor; der Satz nennt keinen Schlüssel.
    await switchTo(admin, { ai_enabled: false });
    expect(await aiConfig()).toMatchObject({ key_set: false, configured: false, problem: `${AI_OFF}.` });
    await expectRefused(`${AI_OFF}.`);

    // Den Schlüssel einzutragen geht auch so; er bleibt gespeichert, wirkt aber nicht.
    const saved = await cook.request("PATCH", "/api/server-config/ai", { key: fake.key });
    expect(saved.status).toBe(200);
    const withKey = (await saved.json()) as AiConfig;
    expect(withKey).toMatchObject({ source: "app", key_set: true, configured: false, problem: AI_OFF + KEY_KEPT });
    expect(withKey.key_set_at).not.toBeNull();
    expect(await aiConfig()).toEqual(withKey);
    await expectRefused(AI_OFF + KEY_KEPT);

    // „Was koche ich?“ aus und Vorschläge an: genauso aus, mit dem Satz zu „Was koche ich?“.
    await switchTo(admin, { ai_enabled: true, cook_enabled: false });
    expect(await aiConfig()).toMatchObject({ key_set: true, key_set_at: withKey.key_set_at, configured: false, problem: COOK_OFF + KEY_KEPT });
    await expectRefused(COOK_OFF + KEY_KEPT);
    // Beides aus: Der Satz nennt „Was koche ich?“, denn daran hängen die Vorschläge.
    await switchTo(admin, { ai_enabled: false });
    expect((await aiConfig()).problem).toBe(COOK_OFF + KEY_KEPT);

    // Bis hier ging nichts an Anthropic.
    expect(fake.requests).toEqual([]);

    // Beim Start nennt der Server den Satz im Log; der Schlüssel steht dort nie.
    await server.stop();
    await server.start();
    expect(server.output()).toContain(`KI-Vorschläge: ${COOK_OFF}${KEY_KEPT}`);
    expect(server.output()).not.toContain(fake.key);
    await expectRefused(COOK_OFF + KEY_KEPT);
    expect(fake.requests).toEqual([]);

    // Wieder an: wie vorher, ohne Neustart und ohne den Schlüssel neu einzutragen.
    await switchTo(admin, { ai_enabled: true, cook_enabled: true });
    expect(await aiConfig()).toMatchObject({ key_set: true, key_set_at: withKey.key_set_at, configured: true, problem: null });
    const checked = await cook.request("POST", "/api/server-config/ai/check", {});
    expect(checked.status).toBe(200);
    expect(await checked.json()).toMatchObject({ state: "ok" });
    expect(fake.requests.map((request) => `${request.method} ${request.path}`)).toEqual([expect.stringMatching(/^GET \/v1\/models\//) as unknown as string]);

    const started = await cook.request("POST", "/api/cook/ideas", {});
    expect(started.status).toBe(202);
    const job = (await started.json()) as CookJob;
    let done = job;
    await until(async () => {
      done = (await (await cook.request("GET", `/api/cook/ideas/${job.id}`)).json()) as CookJob;
      return done.state !== "running";
    }, "Vorschläge fertig", 30_000);
    expect(done).toMatchObject({ state: "done", problem: null, used_today: 1 });
    expect(done.result?.ideas.length).toBeGreaterThan(0);
    expect(fake.calls("/v1/messages")).toHaveLength(1);
    expect(fake.requests.every((request) => request.authorized)).toBe(true);
  });
});

describe("Einkaufsliste aus", () => {
  let ha: FakeHomeAssistant;
  let server: ServerHandle;

  beforeAll(async () => {
    ha = new FakeHomeAssistant();
    await ha.start();
    server = await startServer();
  });

  afterAll(async () => {
    await disposeDevices();
    await server?.dispose();
    await ha?.close();
  });

  /** Die Artikel der Liste in HA. */
  function bring(): { summary: string; status: string }[] {
    return ha.lists.find((list) => list.entity_id === "todo.einkaufsliste")?.items ?? [];
  }

  /** Wartet, bis HA `ms` lang keine Anfrage mehr bekommen hat: Dann ist ein Lauf des Abgleichs fertig. */
  async function quiet(ms: number): Promise<void> {
    let count = ha.requests.length;
    let since = Date.now();
    const deadline = Date.now() + 30_000;
    while (Date.now() - since < ms) {
      if (Date.now() > deadline) {
        throw new Error("Home Assistant bekommt nach 30 s immer noch Anfragen.");
      }
      await sleep(100);
      if (ha.requests.length !== count) {
        count = ha.requests.length;
        since = Date.now();
      }
    }
  }

  it("ruht: Bring! bekommt nichts, der Sensor meldet sie leer; der Server führt sie weiter, und wieder an gleicht Bring! ab", { timeout: 120_000 }, async () => {
    const kitchen = await signedIn(server.url, "Küche");
    await kitchen.core.haConfig.update({ url: ha.url, token: ha.token, entity: "todo.einkaufsliste" });
    await until(async () => (await kitchen.core.integrations.load()).ha.state === "ok", "Abgleich mit Home Assistant läuft", 40_000);
    const sensorToken = await kitchen.core.haConfig.createSensorToken();
    const summary = async (): Promise<HaSummary> => {
      const response = await fetch(`${server.url}/api/ha/summary`, { headers: { authorization: `Bearer ${sensorToken}` } });
      expect(response.status).toBe(200);
      return (await response.json()) as HaSummary;
    };
    // Zwei Prüfgeräte: Eines schaltet, das andere schreibt die Liste. Dessen Einträge sind drei Minuten alt
    // (länger als die zwei Minuten, die ein Eintrag offen sein muss, bevor er nach Bring! geht); ein Gerät
    // schickt seine Befehle nie früher als seinen letzten, darum schaltet ein anderes.
    const admin = await RawClient.login(server.url, "Einstellungen");
    const list = await RawClient.login(server.url, "Liste");
    const old = { ageMs: 3 * MINUTE };

    // An: Ein Eintrag geht nach Bring!, und der Sensor zählt ihn.
    const coffee = randomUUID();
    await list.send([{ type: "shopping_item.create", item_id: coffee, text: "Kaffee" }], old);
    await until(() => bring().some((item) => item.summary === "Kaffee"), "Kaffee in Bring!", 30_000);
    await quiet(1_500);
    expect(await summary()).toMatchObject({ shopping: 1, shopping_list: ["Kaffee"], message: "Nichts läuft bald ab. Auf der Einkaufsliste steht 1 Eintrag." });

    // Aus: ein neuer Eintrag, ein Produkt mit Mindestbestand ohne Packung, und in Bring! wird Kaffee abgehakt.
    await switchTo(admin, { shopping_enabled: false });
    const before = ha.requests.length;
    const tea = randomUUID();
    await list.send([{ type: "shopping_item.create", item_id: tea, text: "Tee" }], old);
    await list.send([{ type: "product.create", product_id: randomUUID(), name: "Butter", min_stock: 2 }], old);
    const bought = bring().find((item) => item.summary === "Kaffee");
    if (bought) {
      bought.status = "completed";
    }
    // Länger als die 5 s, nach denen eine Änderung der Liste einen Lauf weckt: Er fragt HA nicht.
    await sleep(8_000);
    expect(ha.requests.slice(before)).toEqual([]);
    expect(bring().map((item) => item.summary)).not.toContain("Tee");
    expect(await summary()).toMatchObject({ shopping: 0, shopping_list: [], message: "Nichts läuft bald ab." });
    // Der Server führt die Liste weiter: Kaffee ist offen (das Abhaken kam nicht zurück), Tee neu, und
    // für die Butter gibt es einen Eintrag zum Mindestbestand.
    const resting = await list.snapshot();
    const open = resting.shopping_items.filter((item) => item.done_at === null && item.deleted_at === null);
    expect(open.map((item) => item.text || item.origin).sort()).toEqual(["Kaffee", "Tee", "min_stock"]);
    expect(open.find((item) => item.origin === "min_stock")).toMatchObject({ quantity: 2 });
    // Der Zustand des Abgleichs bleibt, wie er war.
    expect((await kitchen.core.integrations.load()).ha.state).toBe("ok");

    // Wieder an: Der nächste Lauf holt das Abhaken zurück und legt Tee und Butter an.
    await switchTo(admin, { shopping_enabled: true });
    await until(() => ["Tee", "Butter"].every((name) => bring().some((item) => item.summary === name)), "Tee und Butter in Bring!", 30_000);
    await quiet(1_500);
    const synced = await list.snapshot();
    expect(synced.shopping_items.find((item) => item.id === coffee)?.done_at).not.toBeNull();
    expect(synced.shopping_items.find((item) => item.id === tea)?.done_at).toBeNull();
    expect(await summary()).toMatchObject({ shopping: 2, shopping_list: ["Tee", "Butter (fehlt 2)"], message: "Nichts läuft bald ab. Auf der Einkaufsliste stehen 2 Einträge." });
    expect(ha.requests.every((request) => request.authorized || request.path === "/api/")).toBe(true);
  });
});
