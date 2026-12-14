/**
 * Die Lese-Schnittstelle für andere Programme Ende zu Ende (seit 0.8.0; docs/plan-0.8.md, Teil 6): über HTTP,
 * wie ein Dashboard, Home Assistant, ein Skript oder ein Kalender sie abrufen, gegen den echten Server.
 *
 * - **Zugänge** (`/api/read-tokens`): Ein Gerät legt sie an. Den Schlüssel gibt es nur in der Antwort auf das
 *   Anlegen, nie in der Liste oder einem Ereignis. Gelöscht gilt einer sofort nicht mehr; höchstens 20.
 * - **`GET /api/read/v1/expiring`** mit einem Zugang der Art api als Bearer: Felder, Sortierung, `days`,
 *   `expired` und `zone` (Kennung, auch eine gelöschte, oder Name).
 * - **Kalender** (`/api/read/v1/calendar/<schlüssel>.ics`) mit einem Zugang der Art calendar: RFC 5545 und
 *   dieselbe UID bei jedem Abruf. Das Log des Servers zeigt den Schlüssel nicht, auch nicht im Modus trace.
 * - Jeder Zugang gilt nur für seine Art und nur dort; ein Geräte- oder der Sensor-Token gilt dort nicht. Jede
 *   Antwort trägt `Cache-Control: no-store`, auch ein Fehler, und CORS gibt es nicht. Die Bremse lässt 60
 *   Abrufe je Minute und Zugang durch, danach kommt 429 mit `Retry-After`.
 *
 * Der Server läuft in einer Zeitzone, in der gerade Mittag ist (`noonZone`). So gelten die wörtlich
 * erwarteten Tage zu jeder Tageszeit, und kein Lauf geht über Mitternacht.
 */
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import {
  addDays,
  compareFifo,
  LIMITS,
  type ErrorBody,
  type ErrorInfo,
  type EventRecord,
  type Package,
  type ReadExpiring,
  type ReadExpiringItem,
  type ReadTokenCreated,
  type ReadTokenKind,
  type ReadTokenList,
} from "@/contract";

import { dayIn, noonZone } from "./support/calendar";
import { firstZone } from "./support/data";
import { disposeDevices, signedIn, until, value } from "./support/device";
import { RawClient } from "./support/raw";
import { startServer, type ServerHandle } from "./support/server";

/**
 * So viele Abrufe je Minute und Zugang lässt der Server durch: READ_RATE_PER_MIN im Vertrag des Servers
 * (server/stowly/contract/api.py). Die App braucht den Wert nicht, darum steht er nicht in api.gen.ts.
 */
const RATE_PER_MIN = 60;
const EXPIRING = "/api/read/v1/expiring";
const CALENDAR = "/api/read/v1/calendar/";
/** So steht ein Abruf des Kalenders im Zugriffslog (server/stowly/accesslog.py). */
const HIDDEN = "/api/read/v1/calendar/…";
const TIMEZONE = noonZone();

/** Ein langer Name mit Umlauten, Komma und Semikolon: Im Kalender wird er maskiert und gefaltet. */
const LONG = "Würzige Gemüsebrühe, klar; für Suppen, Soßen und Eintöpfe aus Großmutters Küche";

let server: ServerHandle;
/** Das Gerät, das die Zugänge verwaltet (Geräte-Token). */
let admin: RawClient;
let sensorToken = "";
/** „heute“ des Servers, als die Daten entstanden. */
let today = "";
const zoneIds = new Map<string, string>();
const productIds = new Map<string, string>();
const products = new Map<string, { brand: string; quantity: string }>();
/** Alle Packungen, wie der Server sie hat (auch die entnommene). */
let packages: Package[] = [];

function zoneId(name: string): string {
  const id = zoneIds.get(name);
  if (id === undefined) {
    throw new Error(`Die Zone ${name} gibt es im Test nicht.`);
  }
  return id;
}

function productId(name: string): string {
  const id = productIds.get(name);
  if (id === undefined) {
    throw new Error(`Das Produkt ${name} gibt es im Test nicht.`);
  }
  return id;
}

beforeAll(async () => {
  // Mit dem Zugriffslog von uvicorn (Stufe info): Darin darf der Schlüssel des Kalenders nicht stehen.
  server = await startServer({ env: { STOWLY_TIMEZONE: TIMEZONE, STOWLY_LOG_LEVEL: "info" } });
  admin = await RawClient.login(server.url, "Verwaltung");
  today = dayIn(TIMEZONE, new Date());

  const kitchen = await signedIn(server.url, "Küche");
  sensorToken = await kitchen.core.haConfig.createSensorToken();
  zoneIds.set("Vorrat", firstZone(kitchen).id);
  for (const name of ["Keller", "Kühlschrank", "Altes Regal", "Zwischenlager", "KÜHLSCHRANK"]) {
    zoneIds.set(name, (await kitchen.core.zones.create({ name })).id);
  }
  // [Produkt, Marke, Größe, eigene Vorlaufzeit, Zone, Tage bis zum MHD (null: ohne MHD), Packungen]
  const stock: [string, string, string, number | null, string, number | null, number][] = [
    ["Joghurt", "Hof", "500 g", null, "Kühlschrank", 2, 2],
    ["Joghurt", "Hof", "500 g", null, "Keller", 2, 1],
    ["Apfelmus", "", "", null, "Vorrat", 2, 1],
    ["Milch", "Weide", "1 l", null, "Kühlschrank", -3, 1],
    ["Milch", "Weide", "1 l", null, "Vorrat", -1, 1],
    ["Reis", "", "1 kg", null, "Keller", 0, 1],
    ["Nudeln", "", "", null, "Altes Regal", 1, 1],
    ["Bohnen", "", "", 2, "Keller", 5, 1],
    ["Mehl", "", "", null, "Vorrat", 100, 1],
    ["Butter", "", "", null, "KÜHLSCHRANK", 3, 1],
    [LONG, "", "", null, "Vorrat", 40, 1],
    ["Salz", "", "", null, "Vorrat", null, 1],
    ["Quark", "", "", null, "Kühlschrank", 1, 1],
  ];
  for (const [name, brand, quantity, warnDays, zone, days, count] of stock) {
    const known = productIds.get(name);
    const stored = await kitchen.core.stock.store({
      product: known === undefined ? { kind: "new", name, brand, quantity, warn_days: warnDays } : { kind: "existing", product_id: known },
      zone_id: zoneId(zone),
      best_before: days === null ? null : addDays(today, days),
      count,
      labels: false,
    });
    productIds.set(name, stored.product.id);
    products.set(name, { brand, quantity });
  }
  // Der Quark ist gegessen. Das alte Regal geht ins Zwischenlager und das später in den Keller: Die Kennung
  // des Regals führt über beide Löschungen zum Keller.
  const quark = value(kitchen.core.data.packages).filter((pkg) => pkg.product_id === productId("Quark"));
  await kitchen.core.stock.remove(
    quark.map((pkg) => pkg.id),
    "consumed",
  );
  await kitchen.core.zones.remove(zoneId("Altes Regal"), zoneId("Zwischenlager"));
  await kitchen.core.zones.remove(zoneId("Zwischenlager"), zoneId("Keller"));
  await kitchen.sync();
  packages = (await admin.snapshot()).packages;
  await disposeDevices();
});

afterAll(async () => {
  await disposeDevices();
  await server?.dispose();
});

/** Ein Abruf mit einem Schlüssel als Bearer; `null`: ohne Kopfzeile. */
function get(path: string, token: string | null, headers: Record<string, string> = {}): Promise<Response> {
  return fetch(server.url + path, { headers: token === null ? headers : { ...headers, authorization: `Bearer ${token}` } });
}

/** `GET /api/read/v1/expiring` mit Erfolg; prüft die Kopfzeilen, die jede Antwort tragen muss. */
async function expiring(token: string, query = ""): Promise<ReadExpiring> {
  const response = await get(EXPIRING + query, token);
  expect(response.status, query).toBe(200);
  expect(response.headers.get("cache-control"), query).toBe("no-store");
  expect(response.headers.get("content-type"), query).toContain("application/json");
  const body = (await response.json()) as ReadExpiring;
  expect(body.today, query).toBe(today);
  return body;
}

/** Ein Fehler im Format des Vertrags, auch er mit `no-store`. */
async function failure(response: Response, status: number, code: string): Promise<ErrorInfo> {
  expect(response.status).toBe(status);
  expect(response.headers.get("cache-control")).toBe("no-store");
  const body = (await response.json()) as ErrorBody;
  expect(body.error.code).toBe(code);
  return body.error;
}

async function createToken(name: string, kind: ReadTokenKind): Promise<ReadTokenCreated> {
  const response = await admin.request("POST", "/api/read-tokens", { name, kind });
  expect(response.status).toBe(201);
  expect(response.headers.get("cache-control")).toBe("no-store");
  return (await response.json()) as ReadTokenCreated;
}

/** Die Liste der Zugänge, dazu ihr Text: Der darf keinen Schlüssel enthalten. */
async function tokenList(): Promise<{ list: ReadTokenList; text: string }> {
  const response = await admin.request("GET", "/api/read-tokens");
  expect(response.status).toBe(200);
  expect(response.headers.get("cache-control")).toBe("no-store");
  const text = await response.text();
  return { list: JSON.parse(text) as ReadTokenList, text };
}

async function removeToken(id: string): Promise<void> {
  const response = await admin.request("DELETE", `/api/read-tokens/${id}`);
  expect(response.status).toBe(204);
}

/**
 * Ein erwarteter Eintrag: Produkt, MHD und Zone mit den Packungen dort, älteste zuerst. `when` ist der Teil
 * hinter der Zone im fertigen Text („heute“, „in 3 Tagen“, „seit gestern abgelaufen“).
 */
function entry(product: string, zone: string, days: number, state: ReadExpiringItem["state"], when: string): ReadExpiringItem {
  const bestBefore = addDays(today, days);
  const own = packages.filter((pkg) => pkg.product_id === productId(product) && pkg.best_before === bestBefore && pkg.zone_id === zoneId(zone) && pkg.removed_at === null).sort(compareFifo);
  expect(own.length, `${product} in ${zone}`).toBeGreaterThan(0);
  const details = products.get(product) ?? { brand: "", quantity: "" };
  return {
    name: own.length > 1 ? `${String(own.length)}× ${product}` : product,
    label: `${zone} · ${when}`,
    product_id: productId(product),
    product,
    brand: details.brand,
    quantity: details.quantity,
    count: own.length,
    best_before: bestBefore,
    days,
    state,
    zone_id: zoneId(zone),
    zone,
    packages: own.map((pkg) => pkg.id),
  };
}

// Die Einträge, wie der Server sie sortiert: nach MHD, Name und der Reihenfolge der Zonen (Vorrat, Keller,
// Kühlschrank, …, KÜHLSCHRANK). Nudeln lagen im alten Regal und sind über das Zwischenlager im Keller.
const MILK_OLD = () => entry("Milch", "Kühlschrank", -3, "expired", "seit 3 Tagen abgelaufen");
const MILK = () => entry("Milch", "Vorrat", -1, "expired", "seit gestern abgelaufen");
const RICE = () => entry("Reis", "Keller", 0, "soon", "heute");
const NOODLES = () => entry("Nudeln", "Keller", 1, "soon", "morgen");
const APPLES = () => entry("Apfelmus", "Vorrat", 2, "soon", "in 2 Tagen");
const YOGHURT_CELLAR = () => entry("Joghurt", "Keller", 2, "soon", "in 2 Tagen");
const YOGHURT_FRIDGE = () => entry("Joghurt", "Kühlschrank", 2, "soon", "in 2 Tagen");
const BUTTER = () => entry("Butter", "KÜHLSCHRANK", 3, "soon", "in 3 Tagen");
// Eigene Vorlaufzeit 2 Tage: in 5 Tagen ist noch nicht „bald“.
const BEANS = () => entry("Bohnen", "Keller", 5, "ok", "in 5 Tagen");
const BROTH = () => entry(LONG, "Vorrat", 40, "ok", "in 40 Tagen");
const FLOUR = () => entry("Mehl", "Vorrat", 100, "ok", "in etwa 3 Monaten");

describe("Zugänge verwalten", () => {
  it("legt einen Zugang an: den Schlüssel gibt es nur in dieser Antwort, nie in der Liste oder einem Ereignis", async () => {
    const created = await createToken("Dashboard", "api");
    expect(created.token).toMatchObject({ name: "Dashboard", kind: "api", created_by: "Verwaltung", created_by_id: admin.deviceId, last_used_at: null });
    // 32 Zufallsbytes, URL-sicher.
    expect(created.secret).toMatch(/^[A-Za-z0-9_-]{43}$/);
    expect(created.path).toBe(EXPIRING);

    const before = await tokenList();
    expect(before.list.limit).toBe(LIMITS.read_tokens);
    expect(before.list.tokens.find((token) => token.id === created.token.id)).toEqual(created.token);
    expect(before.text).not.toContain(created.secret);

    const events: EventRecord[] = await admin.events({ entity: "read_token", entity_id: created.token.id });
    expect(events.map((event) => [event.type, event.data])).toEqual([["read_token.created", { name: "Dashboard", kind: "api" }]]);
    expect(events[0]?.device_id).toBe(admin.deviceId);
    expect(JSON.stringify(events)).not.toContain(created.secret);

    // Der erste Abruf trägt „zuletzt benutzt“ ein.
    await expiring(created.secret);
    const after = await tokenList();
    const used = after.list.tokens.find((token) => token.id === created.token.id);
    expect(used?.last_used_at).not.toBeNull();
    expect(Date.parse(used?.last_used_at ?? "")).toBeGreaterThanOrEqual(Date.parse(created.token.created_at));
    expect(after.text).not.toContain(created.secret);

    // Neueste zuerst.
    const newer = await createToken("Kalender im Flur", "calendar");
    expect((await tokenList()).list.tokens.slice(0, 2).map((token) => token.id)).toEqual([newer.token.id, created.token.id]);
    await removeToken(newer.token.id);
    await removeToken(created.token.id);
  });

  it("prüft Name und Art; Verwalten braucht ein Geräte-Token", async () => {
    for (const body of [{ name: "", kind: "api" }, { name: "x".repeat(LIMITS.read_token_name + 1), kind: "api" }, { name: "Skript", kind: "device" }, { name: "Skript" }]) {
      const error = await failure(await admin.request("POST", "/api/read-tokens", body), 422, "invalid_request");
      expect(error.message.length, JSON.stringify(body)).toBeGreaterThan(0);
    }
    expect((await fetch(`${server.url}/api/read-tokens`)).status).toBe(401);
    const created = await createToken("x".repeat(LIMITS.read_token_name), "api");
    for (const [method, path] of [
      ["GET", "/api/read-tokens"],
      ["POST", "/api/read-tokens"],
      ["DELETE", `/api/read-tokens/${created.token.id}`],
    ] as const) {
      const response = await fetch(server.url + path, {
        method,
        headers: { authorization: `Bearer ${created.secret}`, "content-type": "application/json" },
        body: method === "POST" ? JSON.stringify({ name: "Eigener", kind: "api" }) : undefined,
      });
      await failure(response, 401, "unauthorized");
    }
    await removeToken(created.token.id);
  });

  it("löscht einen Zugang: Er gilt sofort nicht mehr", async () => {
    const api = await createToken("Automatisierung", "api");
    const calendar = await createToken("Familienkalender", "calendar");
    await expiring(api.secret);
    expect((await get(calendar.path, null)).status).toBe(200);

    await removeToken(api.token.id);
    await removeToken(calendar.token.id);
    const gone = await failure(await get(EXPIRING, api.secret), 401, "unauthorized");
    expect(gone.message).toBe("Nicht angemeldet.");
    expect((await failure(await get(calendar.path, null), 404, "not_found")).message).toBe("Diese Kalender-Adresse gilt nicht (mehr).");

    // Ein zweites Mal gibt es ihn nicht mehr.
    const again = await failure(await admin.request("DELETE", `/api/read-tokens/${api.token.id}`), 404, "not_found");
    expect(again.message).toBe("Diesen Lese-Zugang gibt es nicht (mehr).");
    const { list, text } = await tokenList();
    expect(list.tokens.map((token) => token.id)).not.toContain(api.token.id);
    expect(text).not.toContain(api.secret);
    const events = await admin.events({ entity: "read_token", entity_id: calendar.token.id });
    expect(events.map((event) => [event.type, event.data])).toEqual([
      ["read_token.deleted", { name: "Familienkalender", kind: "calendar" }],
      ["read_token.created", { name: "Familienkalender", kind: "calendar" }],
    ]);
    expect(JSON.stringify(events)).not.toContain(calendar.secret);
  });

  it("nimmt höchstens 20 Zugänge an; danach 409, bis einer gelöscht ist", async () => {
    const existing = (await tokenList()).list.tokens.length;
    const made: ReadTokenCreated[] = [];
    for (let index = existing; index < LIMITS.read_tokens; index += 1) {
      made.push(await createToken(`Zugang ${String(index + 1)}`, index % 2 === 0 ? "api" : "calendar"));
    }
    try {
      expect((await tokenList()).list.tokens).toHaveLength(LIMITS.read_tokens);
      const refused = await failure(await admin.request("POST", "/api/read-tokens", { name: "Einer zu viel", kind: "api" }), 409, "conflict");
      expect(refused).toMatchObject({ message: "Es gibt schon 20 Lese-Zugänge. Bitte erst einen löschen.", details: { limit: LIMITS.read_tokens } });
      expect((await tokenList()).list.tokens.map((token) => token.name)).not.toContain("Einer zu viel");

      // Ein gelöschter zählt nicht mehr.
      const first = made.shift();
      if (first) {
        await removeToken(first.token.id);
      }
      made.push(await createToken("Wieder Platz", "api"));
    } finally {
      for (const token of made) {
        await removeToken(token.token.id);
      }
    }
    expect((await tokenList()).list.tokens).toHaveLength(existing);
  });
});

describe("GET /api/read/v1/expiring", () => {
  let key = "";

  beforeAll(async () => {
    key = (await createToken("Dashboard-Kachel", "api")).secret;
  });

  it("liefert ohne Parameter, was bald abläuft, und Abgelaufenes: je Produkt, MHD und Zone, sortiert, mit allen Feldern", async () => {
    const body = await expiring(key);
    expect(body).toMatchObject({ today, timezone: TIMEZONE, expired: 2, soon: 7, ok: 0, count: 8, truncated: false });
    expect(Date.parse(body.updated_at)).not.toBeNaN();
    expect(dayIn(TIMEZONE, body.updated_at)).toBe(today);
    expect(body.items).toEqual([MILK_OLD(), MILK(), RICE(), NOODLES(), APPLES(), YOGHURT_CELLAR(), YOGHURT_FRIDGE(), BUTTER()]);
    // Zwei Joghurt im Kühlschrank: ein Eintrag „2× Joghurt“ mit beiden Packungen, älteste zuerst.
    expect(YOGHURT_FRIDGE()).toMatchObject({ name: "2× Joghurt", count: 2 });
    // Ohne MHD (Salz) und entnommen (Quark) fehlt.
    const shown = new Set(body.items.map((item) => item.product_id));
    expect(shown.has(productId("Salz"))).toBe(false);
    expect(shown.has(productId("Quark"))).toBe(false);
  });

  it("days: alles, was in 0 bis days Tagen abläuft, auch über die Vorlaufzeit hinaus", async () => {
    const none = await expiring(key, "?days=0");
    expect(none.items).toEqual([MILK_OLD(), MILK(), RICE()]);
    expect(none).toMatchObject({ expired: 2, soon: 1, ok: 0, count: 3 });

    const five = await expiring(key, "?days=5");
    expect(five.items).toEqual([MILK_OLD(), MILK(), RICE(), NOODLES(), APPLES(), YOGHURT_CELLAR(), YOGHURT_FRIDGE(), BUTTER(), BEANS()]);
    expect(five).toMatchObject({ expired: 2, soon: 7, ok: 1, count: 9 });

    const hundred = await expiring(key, "?days=100");
    expect(hundred.items).toEqual([MILK_OLD(), MILK(), RICE(), NOODLES(), APPLES(), YOGHURT_CELLAR(), YOGHURT_FRIDGE(), BUTTER(), BEANS(), BROTH(), FLOUR()]);
    expect(hundred).toMatchObject({ expired: 2, soon: 7, ok: 3, count: 11 });
    // Bis 99 Tage fehlt das Mehl (in 100 Tagen).
    expect((await expiring(key, "?days=99")).items.map((item) => item.product)).not.toContain("Mehl");
  });

  it("expired: include (Vorgabe), exclude, only; mit only zählt days nicht", async () => {
    expect((await expiring(key, "?expired=include")).items).toEqual((await expiring(key)).items);
    const without = await expiring(key, "?days=5&expired=exclude");
    expect(without.items).toEqual([RICE(), NOODLES(), APPLES(), YOGHURT_CELLAR(), YOGHURT_FRIDGE(), BUTTER(), BEANS()]);
    expect(without).toMatchObject({ expired: 0, soon: 7, ok: 1, count: 7 });
    for (const query of ["?expired=only", "?expired=only&days=0", "?expired=only&days=100"]) {
      const only = await expiring(key, query);
      expect(only.items, query).toEqual([MILK_OLD(), MILK()]);
      expect(only, query).toMatchObject({ expired: 2, soon: 0, ok: 0, count: 2 });
    }
  });

  it("zone: nach Kennung, nach gelöschter Kennung (auch über zwei Löschungen) und nach Name", async () => {
    const cellar = [RICE(), NOODLES(), YOGHURT_CELLAR()];
    expect((await expiring(key, `?zone=${zoneId("Keller")}`)).items).toEqual(cellar);
    expect((await expiring(key, `?zone=${zoneId("Keller").toUpperCase()}`)).items).toEqual(cellar);
    // Das alte Regal ging ins Zwischenlager, das in den Keller.
    expect((await expiring(key, `?zone=${zoneId("Altes Regal")}`)).items).toEqual(cellar);
    expect((await expiring(key, `?zone=${zoneId("Zwischenlager")}`)).items).toEqual(cellar);
    // Ein Name gilt ohne Unterschied zwischen Groß und Klein und ohne Leerraum am Rand.
    expect((await expiring(key, `?zone=${encodeURIComponent(" keller ")}`)).items).toEqual(cellar);
    // Zwei lebende Zonen heißen so (Kühlschrank und KÜHLSCHRANK), auch in zerlegter Schreibweise (NFD).
    const fridges = [MILK_OLD(), YOGHURT_FRIDGE(), BUTTER()];
    expect((await expiring(key, `?zone=${encodeURIComponent("Kühlschrank")}`)).items).toEqual(fridges);
    expect((await expiring(key, `?zone=${encodeURIComponent("Kühlschrank".normalize("NFD"))}`)).items).toEqual(fridges);
    expect((await expiring(key, `?zone=${zoneId("KÜHLSCHRANK")}`)).items).toEqual([BUTTER()]);
    // Mit days und expired zusammen.
    const cellarSoon = await expiring(key, `?zone=Keller&days=5&expired=exclude`);
    expect(cellarSoon.items).toEqual([RICE(), NOODLES(), YOGHURT_CELLAR(), BEANS()]);
    expect(cellarSoon).toMatchObject({ expired: 0, soon: 3, ok: 1, count: 4 });
  });

  it("antwortet auf Unbekanntes mit 400, auf ungültige Parameter mit 422, jedes Mal mit no-store", async () => {
    const unknownId = await failure(await get(`${EXPIRING}?zone=0b9a4f7e-3c1d-4e2a-9f80-5d6c7b8a9e10`, key), 400, "invalid_request");
    expect(unknownId).toMatchObject({ message: "Eine Zone mit dieser Kennung gibt es nicht.", details: { errors: [{ loc: ["query", "zone"] }] } });
    const unknownName = await failure(await get(`${EXPIRING}?zone=Dachboden`, key), 400, "invalid_request");
    expect(unknownName).toMatchObject({ message: "Eine Zone namens „Dachboden“ gibt es nicht.", details: { errors: [{ loc: ["query", "zone"] }] } });
    // Den Namen einer gelöschten Zone gibt es nicht mehr: Ein Name gilt nur für lebende Zonen.
    const deletedName = await failure(await get(`${EXPIRING}?zone=${encodeURIComponent("Altes Regal")}`, key), 400, "invalid_request");
    expect(deletedName.message).toBe("Eine Zone namens „Altes Regal“ gibt es nicht.");

    for (const query of ["?days=-1", `?days=${String(LIMITS.warn_days + 1)}`, "?days=bald", "?expired=maybe", "?zone=", `?zone=${"x".repeat(LIMITS.zone_name + 1)}`]) {
      const invalid = await failure(await get(EXPIRING + query, key), 422, "invalid_request");
      expect(invalid.message.length, query).toBeGreaterThan(0);
    }
    expect((await expiring(key, `?days=${String(LIMITS.warn_days)}`)).count).toBe(11);
  });

  it("kennt kein CORS: weder bei einem Abruf mit Origin noch bei einer Vorabanfrage", async () => {
    const origin = "https://dashboard.example";
    const plain = await get(EXPIRING, key, { origin });
    expect(plain.status).toBe(200);
    expect(plain.headers.get("access-control-allow-origin")).toBeNull();
    expect(plain.headers.get("access-control-allow-credentials")).toBeNull();
    const preflight = await fetch(server.url + EXPIRING, { method: "OPTIONS", headers: { origin, "access-control-request-method": "GET", "access-control-request-headers": "authorization" } });
    expect(preflight.status).toBe(405);
    expect(preflight.headers.get("access-control-allow-origin")).toBeNull();
    expect(preflight.headers.get("access-control-allow-headers")).toBeNull();
    expect(preflight.headers.get("cache-control")).toBe("no-store");
    const calendar = await createToken("CORS-Kalender", "calendar");
    const ics = await get(calendar.path, null, { origin });
    expect(ics.status).toBe(200);
    expect(ics.headers.get("access-control-allow-origin")).toBeNull();
    await removeToken(calendar.token.id);
  });
});

describe("Wer gilt wo", () => {
  it("bei expiring gilt nur ein Zugang der Art api; ein Lese-Schlüssel gilt nirgends sonst", async () => {
    const api = await createToken("Skript", "api");
    const calendar = await createToken("Kalender", "calendar");

    // Ohne, mit Unsinn, mit dem Geräte-Token, dem Sensor-Token oder dem Kalender-Schlüssel: 401.
    for (const [what, token] of [
      ["ohne", null],
      ["Unsinn", "kein-schluessel"],
      ["Gerät", admin.token],
      ["Sensor", sensorToken],
      ["Kalender", calendar.secret],
    ] as const) {
      const response = await get(EXPIRING, token);
      expect(response.status, what).toBe(401);
      expect(response.headers.get("www-authenticate"), what).toBe("Bearer");
      expect(response.headers.get("cache-control"), what).toBe("no-store");
    }
    // Den Schlüssel nimmt der Server nur aus Authorization, nicht aus der Adresse.
    expect((await get(`${EXPIRING}?token=${api.secret}`, null)).status).toBe(401);
    await expiring(api.secret);

    // Der api-Schlüssel gilt nicht als Kalender-Adresse, und ein Kalender fragt ohne Kopfzeile.
    const asCalendar = await failure(await get(`${CALENDAR}${api.secret}.ics`, null), 404, "not_found");
    expect(asCalendar.message).toBe("Diese Kalender-Adresse gilt nicht (mehr).");
    expect((await get(`${CALENDAR}${api.secret}.ics`, api.secret)).status).toBe(404);

    // Ein Lese-Schlüssel gilt sonst nirgends: weder bei den Geräten noch beim Abgleich, dem Sensor, den
    // Ereignissen, der Verwaltung der Zugänge oder dem Druckdienst im Server.
    const elsewhere: [string, string][] = [
      ["POST", "/api/sync"],
      ["GET", "/api/ha/summary"],
      ["GET", "/api/ha/stock"],
      ["GET", "/api/devices"],
      ["GET", "/api/events"],
      ["GET", "/api/read-tokens"],
      ["GET", "/api/labels/design"],
    ];
    for (const secret of [api.secret, calendar.secret]) {
      for (const [method, path] of elsewhere) {
        const response = await fetch(server.url + path, {
          method,
          headers: { authorization: `Bearer ${secret}`, "content-type": "application/json" },
          body: method === "POST" ? JSON.stringify({}) : undefined,
        });
        expect(response.status, `${method} ${path}`).toBe(401);
      }
      const print = await fetch(`${server.url}/print/v1/printers`, { headers: { authorization: `Bearer ${secret}` } });
      expect(print.status, "Druckdienst im Server").toBe(401);
    }
    // Der Sensor-Token gilt weiter, wo er gilt.
    expect((await get("/api/ha/summary", sensorToken)).status).toBe(200);
    await removeToken(api.token.id);
    await removeToken(calendar.token.id);
  });
});

/** Ein Kalender als Text, entfaltet in Zeilen und seine Termine als Eigenschaften. */
interface Calendar {
  raw: Uint8Array;
  text: string;
  lines: string[];
  events: Map<string, string>[];
}

function parseCalendar(raw: Uint8Array): Calendar {
  const text = new TextDecoder("utf-8", { fatal: true }).decode(raw);
  const lines = text.replace(/\r\n /g, "").split("\r\n");
  expect(lines.pop()).toBe("");
  const events: Map<string, string>[] = [];
  let current: Map<string, string> | null = null;
  for (const line of lines) {
    if (line === "BEGIN:VEVENT") {
      current = new Map();
    } else if (line === "END:VEVENT" && current) {
      events.push(current);
      current = null;
    } else if (current) {
      const colon = line.indexOf(":");
      current.set(line.slice(0, colon), line.slice(colon + 1));
    }
  }
  return { raw, text, lines, events };
}

/** Wie der Kalender einen Text maskiert (RFC 5545, 3.3.11). */
function escaped(text: string): string {
  return text.replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\n/g, "\\n");
}

function compact(day: string): string {
  return day.replace(/-/g, "");
}

describe("Kalender-Abo", () => {
  it("liefert RFC 5545: text/calendar, CRLF, gefaltete Zeilen ohne geteilte Zeichen, dieselbe UID bei jedem Abruf", async () => {
    const access = await createToken("Familienkalender", "calendar");
    expect(access.path).toBe(`${CALENDAR}${access.secret}.ics`);
    const response = await get(access.path, null);
    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toBe("text/calendar; charset=utf-8");
    expect(response.headers.get("cache-control")).toBe("no-store");
    const first = parseCalendar(new Uint8Array(await response.arrayBuffer()));

    // Jede Zeile endet mit CRLF; keine ist länger als 75 Oktette, und keine Faltung teilt ein Zeichen.
    for (let index = 0; index < first.raw.length; index += 1) {
      if (first.raw[index] === 0x0a) {
        expect(first.raw[index - 1], `Zeilenende bei Byte ${String(index)}`).toBe(0x0d);
      }
    }
    expect(first.text.endsWith("END:VCALENDAR\r\n")).toBe(true);
    const physical = first.text.split("\r\n").slice(0, -1);
    for (const line of physical) {
      expect(new TextEncoder().encode(line).length, line).toBeLessThanOrEqual(75);
    }
    const folded = physical.filter((line) => line.startsWith(" "));
    expect(folded.length).toBeGreaterThan(0);
    let offset = 0;
    for (const line of first.text.split("\r\n")) {
      const bytes = first.raw.slice(offset, offset + new TextEncoder().encode(line).length);
      expect(() => new TextDecoder("utf-8", { fatal: true }).decode(bytes), line).not.toThrow();
      offset += bytes.length + 2;
    }

    expect(first.lines.slice(0, 8)).toEqual([
      "BEGIN:VCALENDAR",
      "VERSION:2.0",
      expect.stringMatching(/^PRODID:-\/\/Stowly\/\/Stowly \S+\/\/DE$/) as unknown as string,
      "CALSCALE:GREGORIAN",
      "METHOD:PUBLISH",
      "X-WR-CALNAME:Stowly – MHD",
      "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
      "X-PUBLISHED-TTL:PT1H",
    ]);
    expect(first.lines.at(-1)).toBe("END:VCALENDAR");
    // Erinnerungen gibt es nicht: Wann jemand erinnert werden will, stellt er im Kalender ein.
    expect(first.text).not.toContain("VALARM");

    // Je Produkt und MHD ein Termin, auch abgelaufene, nach MHD und Name; ohne MHD und entnommen fehlt.
    const expected: [string, number][] = [
      ["Milch", -3],
      ["Milch", -1],
      ["Reis", 0],
      ["Nudeln", 1],
      ["Apfelmus", 2],
      ["Joghurt", 2],
      ["Butter", 3],
      ["Bohnen", 5],
      [LONG, 40],
      ["Mehl", 100],
    ];
    expect(first.events.map((event) => event.get("UID"))).toEqual(expected.map(([name, days]) => `${productId(name)}-${compact(addDays(today, days))}@stowly`));
    for (const event of first.events) {
      expect(event.get("DTSTAMP")).toMatch(/^\d{8}T\d{6}Z$/);
      expect(event.get("TRANSP")).toBe("TRANSPARENT");
    }

    // Joghurt: drei Packungen in zwei Zonen, die Zonen als Ort, die Packungs-IDs je Zone.
    const yoghurt = first.events[5];
    const cellar = YOGHURT_CELLAR().packages;
    const fridge = YOGHURT_FRIDGE().packages;
    expect(yoghurt && Object.fromEntries(yoghurt)).toMatchObject({
      "DTSTART;VALUE=DATE": compact(addDays(today, 2)),
      "DTEND;VALUE=DATE": compact(addDays(today, 3)),
      SUMMARY: "MHD: Joghurt (3×)",
      LOCATION: "Keller\\, Kühlschrank",
      DESCRIPTION: escaped(`Keller: ${cellar.join(", ")}\nKühlschrank: ${fridge.join(", ")}`),
    });
    // Komma und Semikolon im Namen sind maskiert; die lange Zeile ist gefaltet.
    expect(first.events[8]?.get("SUMMARY")).toBe(`MHD: ${escaped(LONG)}`);
    expect(physical.some((line) => line.startsWith("SUMMARY:MHD: Würzige"))).toBe(true);
    expect(physical).not.toContain(`SUMMARY:MHD: ${escaped(LONG)}`);
    // Die Nudeln liegen inzwischen im Keller.
    expect(first.events[3]?.get("LOCATION")).toBe("Keller");

    // Ein zweiter Abruf: dieselben Termine mit denselben UIDs; nur DTSTAMP darf wandern.
    const second = parseCalendar(new Uint8Array(await (await get(access.path, null)).arrayBuffer()));
    expect(second.events.map((event) => event.get("UID"))).toEqual(first.events.map((event) => event.get("UID")));
    const stable = (calendar: Calendar) => calendar.lines.filter((line) => !line.startsWith("DTSTAMP:"));
    expect(stable(second)).toEqual(stable(first));
    await removeToken(access.token.id);
  });

  it("zeigt den Schlüssel nicht im Log des Servers, auch nicht bei einem unbekannten", async () => {
    const access = await createToken("Log-Prüfung", "calendar");
    const unknown = `unbekannt-${access.secret.slice(0, 8)}-schluessel`;
    const logged = () => server.output().split(HIDDEN).length - 1;
    const before = logged();
    expect((await get(access.path, null)).status).toBe(200);
    expect((await get(`${CALENDAR}${unknown}.ics?alarm=1`, null)).status).toBe(404);
    // Mit doppeltem Schrägstrich trifft es die Route nicht, der Schlüssel stünde aber im Log.
    expect((await get(`/api//read/v1/calendar/${access.secret}.ics`, null)).status).toBe(404);
    // Das Zugriffslog schreibt jede Zeile; erst wenn die letzte da ist, ist alles drin.
    await until(() => logged() >= before + 3, "drei Abrufe des Kalenders im Zugriffslog");
    const log = server.output();
    expect(log).toContain(`"GET ${HIDDEN} HTTP/1.1" 200`);
    expect(log).toContain(`"GET ${HIDDEN} HTTP/1.1" 404`);
    expect(log).not.toContain(access.secret);
    expect(log).not.toContain(unknown);
    await removeToken(access.token.id);
  });

  it("zeigt keinen Lese-Schlüssel im Log, auch mit STOWLY_LOG_LEVEL=trace, wo uvicorn jede Anfrage samt Adresse protokolliert", async () => {
    const traced = await startServer({ env: { STOWLY_LOG_LEVEL: "trace" } });
    try {
      const manager = await RawClient.login(traced.url, "Verwaltung");
      const created = async (kind: ReadTokenKind): Promise<ReadTokenCreated> => {
        const response = await manager.request("POST", "/api/read-tokens", { name: `Spur ${kind}`, kind });
        expect(response.status).toBe(201);
        return (await response.json()) as ReadTokenCreated;
      };
      const calendar = await created("calendar");
      const api = await created("api");
      const ics = await fetch(`${traced.url}${calendar.path}?refresh=1`);
      expect(ics.status).toBe(200);
      await ics.arrayBuffer();
      const json = await fetch(traced.url + EXPIRING, { headers: { authorization: `Bearer ${api.secret}` } });
      expect(json.status).toBe(200);
      await json.arrayBuffer();
      // uvicorn schreibt im Modus trace den Scope jeder Anfrage (uvicorn.asgi), dazu die Zeile des Zugriffslogs.
      await until(() => traced.output().includes(`'path': '${HIDDEN}'`) && traced.output().includes(`"GET ${HIDDEN} HTTP/1.1" 200`), "Scope und Zugriffslog des Kalenders");
      const log = traced.output();
      expect(log).toContain("ASGI [");
      expect(log).not.toContain(calendar.secret);
      expect(log).not.toContain(api.secret);
      expect(log).not.toContain("refresh=1");
    } finally {
      await traced.dispose();
    }
  });
});

describe("Bremse", () => {
  it(`lässt ${String(RATE_PER_MIN)} Abrufe je Minute und Zugang durch, dann 429 mit Retry-After; andere Zugänge laufen weiter`, async () => {
    const busy = await createToken("Fleißiges Skript", "api");
    const calm = await createToken("Ruhiges Skript", "api");
    for (let index = 0; index < RATE_PER_MIN; index += 1) {
      const response = await get(EXPIRING, busy.secret);
      expect(response.status, `Abruf ${String(index + 1)}`).toBe(200);
      await response.arrayBuffer();
    }
    const limited = await get(EXPIRING, busy.secret);
    const error = await failure(limited, 429, "rate_limited");
    const wait = Number(limited.headers.get("retry-after"));
    expect(wait).toBeGreaterThanOrEqual(1);
    expect(wait).toBeLessThanOrEqual(60);
    expect(error).toMatchObject({ message: `Zu viele Abrufe mit diesem Zugang. Bitte in ${String(wait)} Sekunden erneut versuchen.`, details: { retry_after_s: wait } });
    // Die Bremse kommt vor der Prüfung der Parameter; ein abgewiesener Abruf zählt nicht weiter.
    await failure(await get(`${EXPIRING}?days=-1`, busy.secret), 429, "rate_limited");
    // Ein anderer Zugang und ein unbekannter Schlüssel sind davon nicht betroffen.
    await expiring(calm.secret);
    expect((await get(EXPIRING, "kein-schluessel")).status).toBe(401);
    // Gelöscht ist er ungültig, nicht gebremst.
    await removeToken(busy.token.id);
    await failure(await get(EXPIRING, busy.secret), 401, "unauthorized");
    await removeToken(calm.token.id);
  });

  it("bremst das Kalender-Abo genauso, je Zugang", async () => {
    const feed = await createToken("Kalender, der zu oft fragt", "calendar");
    const other = await createToken("Kalender daneben", "calendar");
    for (let index = 0; index < RATE_PER_MIN; index += 1) {
      const response = await get(feed.path, null);
      expect(response.status, `Abruf ${String(index + 1)}`).toBe(200);
      await response.arrayBuffer();
    }
    const limited = await get(feed.path, null);
    const error = await failure(limited, 429, "rate_limited");
    const wait = Number(limited.headers.get("retry-after"));
    expect(wait).toBeGreaterThanOrEqual(1);
    expect(wait).toBeLessThanOrEqual(60);
    expect(error.details).toEqual({ retry_after_s: wait });
    const calm = await get(other.path, null);
    expect(calm.status).toBe(200);
    await calm.arrayBuffer();
    await removeToken(feed.token.id);
    await removeToken(other.token.id);
  });
});
