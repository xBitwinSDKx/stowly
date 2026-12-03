/**
 * Der Start des echten Servers und was an seinem Container von älteren Versionen übrig ist
 * (docs/plan-0.7.md, Abschnitt 2).
 *
 * Wo Stowly lauscht und seine Dateien findet, steht im Code; aus der Umgebung liest der Server nur
 * wenige Namen. Jeden anderen gesetzten Namen mit STOWLY_ nennt der Start auf der Standardfehlerausgabe,
 * je Art in einer Zeile mit festem Anfang und nie mit dem Wert:
 *
 * - „Ohne Wirkung, nichts zu tun: “ Reste eines älteren Images, etwa STOWLY_HOST=0.0.0.0; Stowly läuft.
 * - „Unbekannt, ohne Wirkung: “ Namen, die Stowly nicht kennt, etwa ein Tippfehler; Stowly läuft.
 * - „Konfigurationsfehler: “ je Variable, mit der Stowly still anders liefe als eingestellt, eine Zeile
 *   mit der Abhilfe; der Start endet mit Exit-Code 2. Dazu gehört jede Variable, deren Wert in die App
 *   gehört (Passwort, Kontakt, Schlüssel, Home Assistant, Updates): Die Abhilfe nennt den Ort dort.
 *
 * Leere Werte zählen als nicht gesetzt. Jeder Test startet seinen eigenen Server.
 */
import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { networkInterfaces } from "node:os";
import { basename, join } from "node:path";

import { afterEach, expect, inject, it } from "vitest";

import { ENDPOINTS, type ServerConfig } from "@/contract";

import { disposeDevices, signedIn } from "./support/device";
import { RawClient } from "./support/raw";
import { isListening, startServer, startUntilExit, type ServerHandle } from "./support/server";

const NO_EFFECT = "Ohne Wirkung, nichts zu tun: ";
const UNKNOWN = "Unbekannt, ohne Wirkung: ";
const CONFIG_ERROR = "Konfigurationsfehler: ";
/** Das Repository der Releases; es steht fest im Server (config.UPDATE_REPO). */
const RELEASES = "xBitwinSDKx/stowly";

/**
 * Variablen, deren Wert in die App gehört, je mit dem Ort, den die Abhilfe nennt: ein Bereich der Einstellungen
 * (die Überschriften in web/src/features/settings) oder, für das Passwort, der Befehl im Terminal des Containers.
 */
const IN_THE_APP: Readonly<Record<string, string>> = {
  STOWLY_PASSWORD: "python -m stowly --set-password",
  STOWLY_PUSH_CONTACT: "„Einrichtung und Zugang“",
  STOWLY_BACKUP_RECIPIENTS: "„Sicherung“",
  STOWLY_HA_URL: "„Home Assistant und Bring!“",
  STOWLY_HA_TOKEN: "„Home Assistant und Bring!“",
  STOWLY_HA_TODO_ENTITY: "„Home Assistant und Bring!“",
  STOWLY_HA_SUMMARY_TOKEN: "„Sensor-Token erzeugen“",
  STOWLY_ANTHROPIC_API_KEY: "„KI-Vorschläge“",
  STOWLY_UPDATE_REPO: "„Nach neuen Versionen suchen“",
};

let server: ServerHandle | null = null;
let standIn: Server | null = null;

afterEach(async () => {
  await disposeDevices();
  await server?.dispose();
  server = null;
  const stand = standIn;
  standIn = null;
  if (stand !== null) {
    stand.closeAllConnections();
    await new Promise<void>((resolve) => stand.close(() => resolve()));
  }
});

/** Die Zeilen von `text`, die mit `start` beginnen. */
function linesStarting(text: string, start: string): string[] {
  return text.split(/\r?\n/).filter((line) => line.startsWith(start));
}

/**
 * Die Namen der einen Zeile „<start>A, B (Satz)“, wie der Server sie schreibt: mit Komma und Leerzeichen
 * getrennt, der Satz in Klammern am Ende darf fehlen. Leer ohne eine solche Zeile.
 */
function namesIn(text: string, start: string): string[] {
  const lines = linesStarting(text, start);
  if (lines.length > 1) {
    throw new Error(`Mehr als eine Zeile „${start.trim()}“:\n${lines.join("\n")}`);
  }
  const listed = (lines[0] ?? "").slice(start.length).replace(/ \(.*\)$/, "");
  return listed === "" ? [] : listed.split(", ");
}

/** Die IPv4-Adressen dieses Rechners außer denen des Loopbacks, etwa die im Heimnetz. */
function otherAddresses(): string[] {
  return Object.values(networkInterfaces())
    .flatMap((entries) => entries ?? [])
    .filter((entry) => entry.family === "IPv4" && !entry.internal)
    .map((entry) => entry.address);
}

/** Ein Ersatz für Open Food Facts unter 127.0.0.1, der jede Frage mit 404 beantwortet; liefert seine Adresse. */
async function offStandIn(): Promise<string> {
  const stand = createServer((_request, response) => {
    response.statusCode = 404;
    response.end();
  });
  await new Promise<void>((resolve) => stand.listen(0, "127.0.0.1", resolve));
  standIn = stand;
  return `http://127.0.0.1:${String((stand.address() as AddressInfo).port)}`;
}

it("startet mit Resten eines älteren Images, nennt sie ohne Wert in einer Zeile und bleibt bei seinem Ort", async () => {
  // Wie an einem Container von 0.6.1: Werte, die das alte Image setzte, dazu leere Zeilen. Die alte Vorlage
  // hatte eine für jeden Namen, dessen Wert in die App gehört.
  const empty = ["STOWLY_PORT", "STOWLY_DATA_DIR", "STOWLY_PASSWORD", "STOWLY_PUSH_CONTACT"];
  const handle = await startServer({ env: { STOWLY_HOST: "0.0.0.0", STOWLY_UPDATE_REPO_DEFAULT: "beispiel/stowly", ...Object.fromEntries(empty.map((name) => [name, ""])) } });
  server = handle;
  expect((await fetch(`${handle.url}/api/health`)).status).toBe(200);

  await expect.poll(() => namesIn(handle.stderr(), NO_EFFECT)).toEqual(["STOWLY_HOST", "STOWLY_UPDATE_REPO_DEFAULT"]);
  const stderr = handle.stderr();
  expect(stderr).not.toContain("0.0.0.0");
  expect(stderr).not.toContain("beispiel");
  expect(linesStarting(stderr, UNKNOWN)).toEqual([]);
  expect(linesStarting(stderr, CONFIG_ERROR)).toEqual([]);
  // Leer heißt nicht gesetzt: kein Wort über diese Namen, obwohl ein Wert in ihnen den Start verweigerte.
  for (const name of empty) {
    expect(stderr).not.toContain(name);
  }

  // Ohne Wirkung: Updates kämen aus dem Repository der Releases ...
  const raw = await RawClient.login(handle.url);
  const config = (await (await raw.request("GET", ENDPOINTS.get_server_config.path)).json()) as ServerConfig;
  expect(config.update.repo).toBe(RELEASES);
  // ... und der Server lauscht wie im Quell-Checkout nur unter 127.0.0.1, unter keiner anderen Adresse dieses Rechners.
  const others = otherAddresses();
  const reachable = await Promise.all(others.map((address) => isListening(handle.port, address)));
  expect(others.filter((_address, index) => reachable[index])).toEqual([]);
});

it("verweigert den Start mit gestrichenen Variablen: Exit-Code 2, je eine Zeile mit Abhilfe, nie der Wert, nichts angelegt", async () => {
  // Ein eigener Port und ein anderer Datenordner: Mit beiden liefe Stowly still anders als eingestellt.
  const elsewhere = join(inject("runDir"), `anderswo-${randomBytes(6).toString("hex")}`);
  const ended = await startUntilExit({ env: { STOWLY_PORT: "9123", STOWLY_DATA_DIR: elsewhere } });
  expect(ended.status, ended.output).toBe(2);

  // Alle Funde auf einmal, je in einer eigenen Zeile mit dem Namen und einem Satz Abhilfe.
  const errors = linesStarting(ended.stderr, CONFIG_ERROR);
  expect(errors, ended.stderr).toHaveLength(2);
  const port = errors.find((line) => line.startsWith(`${CONFIG_ERROR}STOWLY_PORT `));
  const data = errors.find((line) => line.startsWith(`${CONFIG_ERROR}STOWLY_DATA_DIR `));
  // Den Port verlegt die Port-Zuordnung von Docker, nie ein Argument; die Daten gehören nach /data.
  expect(port).toContain("Port-Zuordnung");
  expect(port).not.toContain("--port");
  expect(data).toContain("/data");

  // Nie der Wert, auch sonst nirgends in der Ausgabe.
  expect(ended.output).not.toContain("9123");
  expect(ended.output).not.toContain(basename(elsewhere));
  // Verweigert heißt: nichts angelegt, weder im Datenordner noch dort, wohin die Variable zeigte.
  expect(ended.dataFiles).toEqual([]);
  expect(existsSync(elsewhere)).toBe(false);
});

it("verweigert den Start mit Werten, die in die App gehören: je Name eine Zeile mit dem Ort dort, nie der Wert", async () => {
  // Jeder Wert verweigert den Start, einen harmlosen gibt es hier nicht. Je Name einer, der nur in diesem
  // Lauf vorkommt: Stünde er irgendwo in der Ausgabe, fiele es auf.
  const env = Object.fromEntries(Object.keys(IN_THE_APP).map((name) => [name, randomBytes(12).toString("hex")]));
  const ended = await startUntilExit({ env });
  expect(ended.status, ended.output).toBe(2);

  const errors = linesStarting(ended.stderr, CONFIG_ERROR);
  expect(errors, ended.stderr).toHaveLength(Object.keys(IN_THE_APP).length);
  for (const [name, place] of Object.entries(IN_THE_APP)) {
    const line = errors.find((entry) => entry.startsWith(`${CONFIG_ERROR}${name} `));
    expect(line, `${name}\n${ended.stderr}`).toContain(place);
  }
  for (const value of Object.values(env)) {
    expect(ended.output).not.toContain(value);
  }
  expect(ended.dataFiles).toEqual([]);
});

it("nennt einen Tippfehler als unbekannt; er bleibt ohne Wirkung, und Stowly schlägt weiter nach", async () => {
  // Gemeint war STOWLY_OFF_ENABLED=0. Nachgeschlagen wird bei einem Ersatz unter 127.0.0.1, den hier niemand fragt.
  const handle = await startServer({ offUrl: await offStandIn(), env: { STOWLY_OFF_ENABLD: "0" } });
  server = handle;

  await expect.poll(() => namesIn(handle.stderr(), UNKNOWN)).toEqual(["STOWLY_OFF_ENABLD"]);
  expect(linesStarting(handle.stderr(), NO_EFFECT)).toEqual([]);
  expect(linesStarting(handle.stderr(), CONFIG_ERROR)).toEqual([]);
  const device = await signedIn(handle.url, "Küche");
  expect(device.status.lookup_enabled).toBe(true);
});
