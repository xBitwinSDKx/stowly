/**
 * Der Druckdienst am PC und der im Server schalten kein WLAN um (seit 0.8.0; docs/plan-0.8.md, Teil 5). Das
 * gibt es nur auf dem Pi mit installiertem Helfer (print/stowly_print/network.py, `control`).
 *
 * Ohne Steuerung (print/stowly_print/http.py, `create_app`) nennt `/v1/health` kein WLAN (`network` ist null), und
 * `POST /v1/network` antwortet 404, wie ein Druckdienst vor 0.8.0, der den Pfad nicht kennt. Das geschieht vor
 * der Anmeldung und vor dem Lesen des Rumpfs: Ein falsches Token oder ein kaputter Rumpf ändert daran nichts.
 * Die App bietet das Umschalten dann nicht an.
 */
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import type { ErrorBody, ServiceHealth } from "@/contract";

import { disposeDevices, signedIn } from "./support/device";
import { startPrintService, type PrintServiceHandle } from "./support/print";
import { RawClient } from "./support/raw";
import { startServer, type ServerHandle } from "./support/server";

const NO_NETWORK = "Dieser Druckdienst kann das WLAN nicht umschalten.";

/**
 * Kein WLAN in `/v1/health`. Heute steht `network` mit null da; der Vertrag (`network?: ServiceNetwork | null`)
 * und der Docstring von `control` lassen auch zu, dass es fehlt, und für die App ist beides dasselbe.
 */
function expectNoNetworkInHealth(health: Pick<ServiceHealth, "network"> | null | undefined): void {
  expect(health).toBeTruthy();
  expect(health?.network ?? null).toBeNull();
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

/** `POST /v1/network` mit einem Rumpf als Text und Kopfzeilen nach Wahl; erwartet 404 `not_found`. */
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

  it("die App sieht kein WLAN zum Umschalten", async () => {
    const device = await signedIn(server.url, "Handy");
    const printer = await device.core.printers.create({ name: "Pi am PC", connection: "direct", direct: { urls: [pi.url], token: pi.token, printer: null } });
    const probe = await device.core.printers.probe(printer.id);
    expect(probe).toMatchObject({ reachable: true, problem: null });
    expectNoNetworkInHealth(probe.health);
  });
});

describe("Druckdienst im Server (/print)", () => {
  it("nennt in /v1/health kein WLAN und antwortet auf POST /v1/network mit 404, auch einem angemeldeten Gerät", async () => {
    const raw = await RawClient.login(server.url, "Prüfer");
    const response = await raw.request("GET", "/print/v1/health");
    expect(response.status).toBe(200);
    expectNoNetworkInHealth((await response.json()) as ServiceHealth);

    const url = `${server.url}/print/v1/network`;
    const wanted = JSON.stringify({ mode: "own" });
    await expectNoNetwork(url, wanted, {});
    await expectNoNetwork(url, wanted, { authorization: "Bearer kein-geraete-token" });
    await expectNoNetwork(url, wanted, { authorization: `Bearer ${raw.token}` });
    // Zum Vergleich: Ohne Token weist derselbe Dienst einen Auftrag ab, den es gibt.
    const job = await fetch(`${server.url}/print/v1/jobs/0b9a4f7e-3c1d-4e2a-9f80-5d6c7b8a9e10`, { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
    expect(job.status).toBe(401);
  });
});
