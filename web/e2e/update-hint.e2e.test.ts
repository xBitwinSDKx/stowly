/**
 * Der Hinweis auf eine neue Version von Stowly (docs/integrationen.md, 10.4): Er kommt mit jedem Abgleich,
 * also auf jedes Gerät, bleibt ohne Verbindung stehen und verschwindet, sobald die Suche aus ist.
 *
 * GitHub wird nie gefragt: Den Schalter und das gefundene Release legt der Test selbst in die Datenbank des
 * Servers. Die Suche läuft dabei nicht an, denn vom Schalter erfährt sie nur über die Schnittstelle.
 */
import { spawnSync } from "node:child_process";
import { join } from "node:path";

import { afterAll, afterEach, beforeAll, expect, it } from "vitest";

import { disposeDevices, signedIn } from "./support/device";
import { pythonPath, startServer, type ServerHandle } from "./support/server";

let server: ServerHandle;

beforeAll(async () => {
  server = await startServer();
});

afterAll(async () => {
  await server?.dispose();
});

afterEach(disposeDevices);

/** Als hätte der Server bei eingeschalteter Suche dieses Release gefunden (`updates.py`, `job_runs`). */
function storeRelease(handle: ServerHandle, version: string): void {
  const script = [
    "import json, sqlite3, sys",
    "at = '2026-12-26T10:00:00.000Z'",
    "con = sqlite3.connect(sys.argv[1], timeout=10)",
    "con.execute(\"INSERT OR REPLACE INTO server_config (key, value, updated_at) VALUES ('update_enabled', 'true', ?)\", (at,))",
    "con.execute(\"INSERT OR REPLACE INTO job_runs (job, last_date, last_at, state) VALUES ('update_check', ?, ?, ?)\", (at[:10], at, json.dumps({'latest': sys.argv[2]})))",
    "con.commit()",
  ].join("\n");
  const result = spawnSync(pythonPath(), ["-I", "-c", script, join(handle.dataDir, "stowly.sqlite3"), version], { encoding: "utf8" });
  if (result.status !== 0) {
    throw new Error(`Das Release ließ sich nicht ablegen: ${result.stderr}`);
  }
}

it("nennt eine neuere Version auf jedem Gerät, auch ohne Verbindung, und nicht mehr, wenn die Suche aus ist", async () => {
  const kitchen = await signedIn(server.url, "Küche");
  const cellar = await signedIn(server.url, "Keller");
  // Ab Werk sucht der Server nicht.
  expect(kitchen.net.lastSync.response?.update_version).toBeNull();
  expect(kitchen.status.update_version).toBeNull();

  // Die Version, die schon läuft, ist keine neue.
  const { version } = (await (await fetch(`${server.url}/api/health`)).json()) as { version: string };
  storeRelease(server, version);
  await kitchen.sync();
  expect(kitchen.status.update_version).toBeNull();

  storeRelease(server, "99.0.0");
  for (const device of [kitchen, cellar]) {
    await device.sync();
    expect(device.net.lastSync.response?.update_version).toBe("99.0.0");
    expect(device.status.update_version).toBe("99.0.0");
  }

  // Ohne Verbindung bleibt der Hinweis stehen, auch nach dem Neuladen.
  cellar.net.online = false;
  await cellar.reload();
  expect(cellar.status.update_version).toBe("99.0.0");

  await kitchen.core.serverConfig.update({ update_enabled: false });
  cellar.net.online = true;
  for (const device of [kitchen, cellar]) {
    await device.sync();
    expect(device.status.update_version).toBeNull();
  }
});
