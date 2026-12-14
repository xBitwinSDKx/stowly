/**
 * Zugänge für andere Programme (seit 0.8.0; docs/plan-0.8.md, Teil 6): der echte Kern (src/core/admin.ts,
 * nachgeladen) gegen die Nachbildung des Servers, mit Höchstzahl, „gibt es nicht mehr“, einem gesperrten
 * Gerät, offline und einem Server vor 0.8.0.
 */
import { afterEach, describe, expect, it } from "vitest";

import { ENDPOINTS, LIMITS, READ_TOKEN_TEXTS, readTokensFull } from "@/contract";

import { FAKE_PASSWORD } from "./testing/fake-api";
import { disposeAll, expectCoreError, signedIn, start } from "./testing/harness";

afterEach(disposeAll);

describe("Zugänge für andere Programme", () => {
  it("legt Zugänge beider Arten an; den Schlüssel gibt es nur in der Antwort", async () => {
    const { core, server, network, clock } = await signedIn();
    expect(await core.readTokens.list()).toEqual({ tokens: [], limit: LIMITS.read_tokens });

    const api = await core.readTokens.create({ name: "  Homepage  ", kind: "api" });
    // Der Name geht gekürzt hinaus: Der Server selbst kürzt nicht.
    const sent = network.calls.find((call) => call.method === "POST" && call.path === ENDPOINTS.create_read_token.path);
    expect(sent?.body).toEqual({ name: "Homepage", kind: "api" });
    expect(api.token).toMatchObject({ name: "Homepage", kind: "api", created_by: "Testgerät", last_used_at: null });
    expect(api.path).toBe("/api/read/v1/expiring");
    expect(api.secret).toMatch(/^[A-Za-z0-9_-]{43}$/);

    clock.advance(60_000);
    const calendar = await core.readTokens.create({ name: "Kalender", kind: "calendar" });
    expect(calendar.path).toBe(`/api/read/v1/calendar/${calendar.secret}.ics`);
    expect(calendar.secret).not.toBe(api.secret);

    // Die Liste: neueste zuerst, und nirgends ein Schlüssel.
    const listed = await core.readTokens.list();
    expect(listed.tokens.map((token) => token.name)).toEqual(["Kalender", "Homepage"]);
    const listCall = network.calls.filter((call) => call.method === "GET" && call.path === ENDPOINTS.list_read_tokens.path).at(-1);
    expect(JSON.stringify(listed)).not.toContain(api.secret);
    expect(listCall).toBeDefined();

    // „zuletzt benutzt“ schreibt ein Abruf des anderen Programms.
    expect(server.useReadToken(api.secret, "api")).toBe(true);
    expect(server.useReadToken(api.secret, "calendar")).toBe(false);
    expect((await core.readTokens.list()).tokens.find((token) => token.id === api.token.id)?.last_used_at).not.toBeNull();
  });

  it("prüft Name und Art ohne Anfrage", async () => {
    const { core, network } = await signedIn();
    const before = network.calls.length;
    expect((await expectCoreError(core.readTokens.create({ name: "   ", kind: "api" }), "invalid")).message).toBe("Der Zugang braucht einen Namen, etwa „Homepage“.");
    expect((await expectCoreError(core.readTokens.create({ name: "x".repeat(LIMITS.read_token_name + 1), kind: "api" }), "invalid")).message).toBe(
      `Der Name ist zu lang (höchstens ${LIMITS.read_token_name} Zeichen).`,
    );
    await expectCoreError(core.readTokens.create({ name: "Homepage", kind: "ical" as "api" }), "invalid");
    expect(network.calls.length).toBe(before);
    // Genau an der Grenze geht es.
    await core.readTokens.create({ name: "x".repeat(LIMITS.read_token_name), kind: "api" });
  });

  it("nennt die Höchstzahl (409, details.limit) und löscht: danach gilt der Zugang nicht mehr", async () => {
    const { core, server } = await signedIn();
    const created = [];
    for (let index = 0; index < LIMITS.read_tokens; index += 1) {
      created.push(await core.readTokens.create({ name: `Programm ${String(index)}`, kind: "api" }));
    }
    const full = await expectCoreError(core.readTokens.create({ name: "Einer zu viel", kind: "calendar" }), "conflict");
    expect(full.message).toBe(readTokensFull(LIMITS.read_tokens));
    expect(full.message).toBe("Es gibt schon 20 Zugänge für andere Programme. Bitte erst einen löschen.");
    expect(full.details).toMatchObject({ status: 409, limit: LIMITS.read_tokens });

    const first = created[0];
    if (!first) {
      throw new Error("kein Zugang angelegt");
    }
    await core.readTokens.remove(first.token.id);
    expect(server.useReadToken(first.secret)).toBe(false);
    expect((await core.readTokens.list()).tokens).toHaveLength(LIMITS.read_tokens - 1);
    // Danach ist wieder Platz für einen.
    await core.readTokens.create({ name: "Kalender", kind: "calendar" });

    // Zweimal löschen, auch von einem anderen Gerät aus: „gibt es nicht mehr“.
    const gone = await expectCoreError(core.readTokens.remove(first.token.id), "not_found");
    expect(gone.message).toBe(READ_TOKEN_TEXTS.gone);
    await expectCoreError(core.readTokens.remove(""), "not_found");
  });

  it("nennt das Gerät mit seinem heutigen Namen", async () => {
    const { core } = await signedIn();
    const created = await core.readTokens.create({ name: "Home Assistant", kind: "api" });
    const self = (await core.devices.list()).find((device) => device.current);
    if (!self) {
      throw new Error("kein eigenes Gerät");
    }
    await core.devices.rename(self.id, "Laptop");
    expect((await core.readTokens.list()).tokens[0]).toMatchObject({ created_by: "Laptop", created_by_id: self.id });
    expect(created.token.created_by_id).toBe(self.id);
  });

  it("ein gesperrtes Gerät beendet seine Zugänge nicht", async () => {
    const { core, server, another, dbName } = await signedIn();
    // Ein zweites Gerät legt eine Kalender-Adresse an; dieses Gerät sperrt es danach.
    const phone = await another({ dbName: `${dbName}-handy` });
    await phone.session.login(FAKE_PASSWORD, "Handy");
    const calendar = await phone.readTokens.create({ name: "Kalender", kind: "calendar" });
    const phoneId = calendar.token.created_by_id ?? "";
    const self = (await core.devices.list()).find((device) => device.current);
    expect(phoneId).not.toBe("");
    expect(phoneId).not.toBe(self?.id);
    await core.devices.revoke(phoneId);
    expect((await core.devices.list()).find((device) => device.id === phoneId)?.revoked_at).not.toBeNull();

    // Der Schlüssel gilt weiter, und der Zugang steht in der Liste, mit dem gesperrten Gerät als Herkunft.
    expect(server.useReadToken(calendar.secret, "calendar")).toBe(true);
    expect((await core.readTokens.list()).tokens.find((token) => token.id === calendar.token.id)).toMatchObject({ created_by: "Handy", created_by_id: phoneId });
  });

  it("braucht den Server und eine Anmeldung", async () => {
    const { core, network } = await signedIn();
    network.offline = true;
    expect((await expectCoreError(core.readTokens.list(), "offline")).message).toBe("Der Server ist nicht erreichbar.");
    await expectCoreError(core.readTokens.create({ name: "Homepage", kind: "api" }), "offline");
    await expectCoreError(core.readTokens.remove("80000000-0000-4000-8000-000000000001"), "offline");

    const fresh = await start();
    await expectCoreError(fresh.core.readTokens.list(), "unauthorized");
  });

  it("sagt bei einem Server vor 0.8.0, dass es Stowly 0.8.0 braucht", async () => {
    const { core, server } = await signedIn();
    server.before080 = true;
    const refused = await expectCoreError(core.readTokens.list(), "not_supported");
    expect(refused.message).toBe(READ_TOKEN_TEXTS.unsupported);
    expect((await expectCoreError(core.readTokens.create({ name: "Homepage", kind: "api" }), "not_supported")).message).toBe(READ_TOKEN_TEXTS.unsupported);
    // Löschen trifft dort ins Leere: „gibt es nicht mehr“.
    await expectCoreError(core.readTokens.remove("80000000-0000-4000-8000-000000000001"), "not_found");
  });
});
