/**
 * Der Druckdienst am PC und der im Server schalten kein WLAN um (seit 0.8.0; docs/plan-0.8.md, Teil 5) und richten
 * keines ein (seit 0.9.0; docs/plan-0.9.md, Teil 2). Das gibt es nur auf dem Pi mit installiertem Helfer
 * (print/stowly_print/network.py, `control`).
 *
 * Ohne Steuerung (print/stowly_print/http.py, `create_app`) nennt `/v1/health` kein WLAN (`network` ist null), und
 * `POST /v1/network` und `POST /v1/network/setup` antworten 404, wie ein Druckdienst, der den Pfad nicht kennt. Das
 * geschieht vor der Anmeldung und vor dem Lesen des Rumpfs: Ein falsches Token oder ein kaputter Rumpf ändert daran
 * nichts. Die App bietet dann beides nicht an.
 *
 * Mit Steuerung: Der Kern richtet das eigene WLAN über den echten Druckdienst ein, ändert und entfernt es. Den Helfer
 * ersetzt dabei support/wlan_helper.py; was pi/network.sh am Pi damit tut, zeigt dieser Test nicht. Das Passwort geht
 * nur über HTTPS hinaus und steht danach nirgends als in der Datei des Helfers.
 */
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import type { ErrorBody, ServiceHealth } from "@/contract";

import { disposeDevices, expectCoreError, signedIn, type Device } from "./support/device";
import { startPrintService, type PrintServiceHandle } from "./support/print";
import { RawClient } from "./support/raw";
import { startServer, type ServerHandle } from "./support/server";

const NO_NETWORK = "Dieser Druckdienst kann das WLAN nicht umschalten.";
const PASSWORD = "nur-ein-Beispiel-123";

/**
 * Kein WLAN in `/v1/health`. Heute steht `network` mit null da; der Vertrag (`network?: ServiceNetwork | null`)
 * und der Docstring von `control` lassen auch zu, dass es fehlt, und für die App ist beides dasselbe.
 */
function expectNoNetworkInHealth(health: Pick<ServiceHealth, "network"> | null | undefined): void {
  expect(health).toBeTruthy();
  expect(health?.network ?? null).toBeNull();
  expect(JSON.stringify(health)).not.toContain("can_set_up");
}

let server: ServerHandle;
let pi: PrintServiceHandle;

beforeAll(async () => {
  [server, pi] = await Promise.all([startServer(), startPrintService()]);
});

afterAll(async () => {
  await disposeDevices();
  await Promise.all([server?.dispose(), pi?.dispose()]);
});

/** `POST /v1/network` oder `/v1/network/setup` mit einem Rumpf als Text und Kopfzeilen nach Wahl; erwartet 404 `not_found`. */
async function expectNoNetwork(url: string, body: string, headers: Record<string, string>): Promise<void> {
  const response = await fetch(url, { method: "POST", headers: { "content-type": "application/json", ...headers }, body });
  const what = `${url} ${JSON.stringify(headers)} ${body}`;
  expect(response.status, what).toBe(404);
  expect(response.headers.get("www-authenticate"), what).toBeNull();
  const answer = (await response.json()) as ErrorBody;
  expect(answer.error, what).toEqual({ code: "not_found", message: NO_NETWORK, details: null });
}

describe("Druckdienst am PC (eigenständig, wie am Pi gestartet)", () => {
  it("nennt in /v1/health kein WLAN", async () => {
    const response = await fetch(`${pi.url}/v1/health`, { headers: { authorization: `Bearer ${pi.token}` } });
    expect(response.status).toBe(200);
    const health = (await response.json()) as ServiceHealth;
    expect(health.app).toBe("stowly-print");
    expectNoNetworkInHealth(health);
    // Ohne HTTPS gibt es auch kein Zertifikat.
    expect(health.certificate ?? null).toBeNull();
    expectNoNetworkInHealth(await pi.health());
  });

  it("antwortet auf POST /v1/network mit 404, ohne nach dem Token zu fragen", async () => {
    const url = `${pi.url}/v1/network`;
    const wanted = JSON.stringify({ mode: "own" });
    await expectNoNetwork(url, wanted, {});
    await expectNoNetwork(url, wanted, { authorization: "Bearer falsches-token-0123456789" });
    await expectNoNetwork(url, wanted, { authorization: `Bearer ${pi.token}` });
    await expectNoNetwork(url, JSON.stringify({ mode: "home", power: "off", token: pi.token }), {});
    // Auch ein Rumpf, der sonst 400 oder 422 ergäbe.
    await expectNoNetwork(url, "{kein json", { authorization: `Bearer ${pi.token}` });
    await expectNoNetwork(url, JSON.stringify({ mode: "irgendwo" }), { authorization: `Bearer ${pi.token}` });
  });

  it("antwortet ebenso auf POST /v1/network/setup", async () => {
    const url = `${pi.url}/v1/network/setup`;
    const wanted = { ssid: "Stowly-Keller", password: PASSWORD };
    await expectNoNetwork(url, JSON.stringify(wanted), {});
    await expectNoNetwork(url, JSON.stringify(wanted), { authorization: "Bearer falsches-token-0123456789" });
    await expectNoNetwork(url, JSON.stringify(wanted), { authorization: `Bearer ${pi.token}` });
    await expectNoNetwork(url, JSON.stringify({ ...wanted, token: pi.token }), {});
    await expectNoNetwork(url, "{kein json", { authorization: `Bearer ${pi.token}` });
    await expectNoNetwork(url, JSON.stringify({ channel: 99 }), { authorization: `Bearer ${pi.token}` });
  });

  it("die App sieht kein WLAN zum Umschalten", async () => {
    const device = await signedIn(server.url, "Handy");
    const printer = await device.core.printers.create({ name: "Pi am PC", connection: "direct", direct: { urls: [pi.url], token: pi.token, printer: null } });
    const probe = await device.core.printers.probe(printer.id);
    expect(probe).toMatchObject({ reachable: true, problem: null });
    expectNoNetworkInHealth(probe.health);
  });
});

describe("Druckdienst im Server (/print)", () => {
  it("nennt in /v1/health kein WLAN und antwortet auf POST /v1/network und /v1/network/setup mit 404, auch einem angemeldeten Gerät", async () => {
    const raw = await RawClient.login(server.url, "Prüfer");
    const response = await raw.request("GET", "/print/v1/health");
    expect(response.status).toBe(200);
    expectNoNetworkInHealth((await response.json()) as ServiceHealth);

    const url = `${server.url}/print/v1/network`;
    const wanted = JSON.stringify({ mode: "own" });
    await expectNoNetwork(url, wanted, {});
    await expectNoNetwork(url, wanted, { authorization: "Bearer kein-geraete-token" });
    await expectNoNetwork(url, wanted, { authorization: `Bearer ${raw.token}` });
    const own = JSON.stringify({ ssid: "Stowly-Keller", password: PASSWORD });
    await expectNoNetwork(`${url}/setup`, own, {});
    await expectNoNetwork(`${url}/setup`, own, { authorization: "Bearer kein-geraete-token" });
    await expectNoNetwork(`${url}/setup`, own, { authorization: `Bearer ${raw.token}` });
    await expectNoNetwork(`${url}/setup`, "{kein json", { authorization: `Bearer ${raw.token}` });
    // Zum Vergleich: Ohne Token weist derselbe Dienst einen Auftrag ab, den es gibt.
    const job = await fetch(`${server.url}/print/v1/jobs/0b9a4f7e-3c1d-4e2a-9f80-5d6c7b8a9e10`, { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
    expect(job.status).toBe(401);
  });
});

describe("Druckdienst mit WLAN-Helfer (wie am Pi)", () => {
  let service: PrintServiceHandle;

  beforeAll(async () => {
    service = await startPrintService({ wlan: true });
  });

  afterAll(async () => {
    await service?.dispose();
  });

  /** Ein Drucker an diesem Druckdienst, den die App unter diesen Adressen sucht. */
  async function printerAt(device: Device, urls: string[]): Promise<string> {
    return (await device.core.printers.create({ name: "Pi im Keller", connection: "direct", direct: { urls, token: service.token, printer: null } })).id;
  }

  it("richtet das eigene WLAN über HTTPS ein, ändert und entfernt es, und das Passwort bleibt beim Pi", async () => {
    const device = await signedIn(server.url, "Handy");
    const id = await printerAt(device, [service.httpsUrl, service.url]);
    expect((await device.core.printers.probe(id)).health?.network).toMatchObject({ mode: "home", own_ssid: null, can_set_up: true });

    const first = await device.core.printers.setUpNetwork(id, { ssid: "Stowly-Keller", password: PASSWORD });
    expect(first).toMatchObject({ mode: "home", own_ssid: "Stowly-Keller", switching: false, can_set_up: true });
    expect(service.wlanSetup()).toContain(`\nssid=Stowly-Keller\npassword=${PASSWORD}\ncountry=DE\nchannel=6\n`);
    // Nur der Kanal: Name und Passwort bleiben, ohne dass die App sie noch einmal nennt.
    await device.core.printers.setUpNetwork(id, { channel: 11 });
    expect(service.wlanSetup()).toContain(`\nssid=Stowly-Keller\npassword=${PASSWORD}\ncountry=DE\nchannel=11\n`);

    for (const base of [service.httpsUrl, service.url]) {
      const health = await (await fetch(`${base}/v1/health`, { headers: { authorization: `Bearer ${service.token}` } })).text();
      expect(health).toContain("Stowly-Keller");
      expect(health).not.toContain(PASSWORD);
    }

    expect(await device.core.printers.setUpNetwork(id, { remove: true })).toMatchObject({ own_ssid: null, can_set_up: true });
    expect(service.wlanSetup()).toBeNull();
    expect((await device.core.printers.probe(id)).health?.network).toMatchObject({ own_ssid: null });

    const orders = device.net.printCalls.filter((call) => call.method === "POST");
    expect(orders.map(({ url, body }) => [url, body])).toEqual(
      [{ ssid: "Stowly-Keller", password: PASSWORD }, { channel: 11 }, { remove: true }].map((order) => [`${service.httpsUrl}/v1/network/setup`, { ...order, token: service.token }]),
    );
    // Der Server erfährt nichts davon, und das Log des Druckdienstes nennt nur, dass etwas eingerichtet wird.
    await device.sync();
    expect(JSON.stringify(device.net.syncs)).not.toContain(PASSWORD);
    expect(service.output()).toContain("eigenes WLAN einrichten");
    expect(service.output()).not.toContain(PASSWORD);
  });

  it("schickt das Passwort nie über http, und der Druckdienst nähme es dort nicht an", async () => {
    const device = await signedIn(server.url, "Handy");
    const wanted = { ssid: "Stowly-Drucker", password: PASSWORD };
    const before = service.wlanSetup();
    // Ohne https-Adresse sendet der Kern gar nichts, nicht einmal eine Abfrage.
    const refused = await expectCoreError(device.core.printers.setUpNetwork(await printerAt(device, [service.url]), wanted), "conflict");
    expect(refused.details).toEqual({ reason: "https_required" });
    // Antwortet der Pi nur unter seiner http-Adresse, ist sie kein Ausweg.
    device.net.unreachable.add(service.httpsUrl);
    await expectCoreError(device.core.printers.setUpNetwork(await printerAt(device, [service.httpsUrl, service.url]), wanted), "offline");
    expect(device.net.printCalls).toEqual([]);

    // Der Druckdienst lehnt ab, bevor er Token und Rumpf ansieht.
    for (const body of [JSON.stringify({ ...wanted, token: service.token }), JSON.stringify(wanted), "{kein json"]) {
      const response = await fetch(`${service.url}/v1/network/setup`, { method: "POST", headers: { "content-type": "text/plain" }, body });
      expect(response.status, body).toBe(409);
      expect(((await response.json()) as ErrorBody).error, body).toMatchObject({ code: "network_conflict", details: { reason: "https_required" } });
    }
    expect(service.wlanSetup()).toBe(before);
  });
});
