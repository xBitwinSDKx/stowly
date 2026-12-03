/**
 * Der Server ohne Entwicklungsmodus: mit einem Passwort aus der App und ganz ohne.
 * Jeder Test startet seinen eigenen Server.
 */
import { afterEach, expect, it } from "vitest";

import { disposeDevices, expectCoreError, newDevice, PASSWORD, value } from "./support/device";
import { startServer, type ServerHandle } from "./support/server";

let server: ServerHandle | null = null;

afterEach(async () => {
  await disposeDevices();
  await server?.dispose();
  server = null;
});

const HOUSEHOLD = "ein langes Haushalts-Passwort";

it("lässt ohne Passwort niemanden herein und sagt es", async () => {
  server = await startServer({ dev: false });
  const health = (await (await fetch(`${server.url}/api/health`)).json()) as { configured: boolean; app: string };
  expect(health).toMatchObject({ app: "stowly", configured: false });

  const device = await newDevice(server.url, "Küche");
  await expectCoreError(device.login("stowly"), "not_configured");
  expect(value(device.core.session.state)).toEqual({ status: "signed_out", reason: "never", last_device_name: null });
  // Der Server ist erreichbar, nur nicht eingerichtet.
  expect(device.status.online).toBe(true);
  // Die Hinweise auf der Konsole nennen den Grund: Wer Stowly jetzt öffnet, vergibt das Passwort (setup.e2e.test.ts).
  expect(server.output()).toContain("Noch kein Passwort");
});

it("meldet mit dem Passwort aus der App an, auch nach einem Neustart; die API-Dokumentation gibt es nur beim Entwickeln", async () => {
  const handle = await startServer({ dev: false });
  server = handle;
  // Das erste Passwort vergibt die App (setup.e2e.test.ts); danach steht es nur als Hash in der Datenbank.
  const kitchen = await newDevice(handle.url, "Küche");
  await kitchen.core.session.createPassword(HOUSEHOLD, "Küche");
  await handle.stop();
  await handle.start();
  expect(((await (await fetch(`${handle.url}/api/health`)).json()) as { configured: boolean }).configured).toBe(true);

  // Ohne `--dev` gilt das Passwort des Entwicklungsmodus nicht.
  const stranger = await newDevice(handle.url, "Fremdes Gerät");
  await expectCoreError(stranger.login(PASSWORD), "invalid_password");

  const device = await newDevice(handle.url, "Flur");
  await device.login(HOUSEHOLD);
  expect(value(device.core.session.state).status).toBe("signed_in");
  expect(value(device.core.data.zones)).toHaveLength(1);
  // Wer vor dem Neustart angemeldet war, bleibt es.
  await kitchen.sync();

  expect((await fetch(`${handle.url}/api/docs`)).status).toBe(404);
  expect((await fetch(`${handle.url}/api/openapi.json`)).status).toBe(404);
  // Unbekannte Pfade unter /api antworten im Fehlerformat.
  const unknown = await fetch(`${handle.url}/api/gibt-es-nicht`);
  expect(unknown.status).toBe(404);
  expect(((await unknown.json()) as { error: { code: string } }).error.code).toBe("not_found");
});
