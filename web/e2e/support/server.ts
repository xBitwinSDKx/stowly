/**
 * Startet den echten Stowly-Server aus dem Quell-Checkout als eigenen Prozess.
 *
 *   python -P -m stowly --dev --port <frei> --data-dir <Daten> --web-dir <leer>
 *
 * Wo er lauscht und seine Dateien findet, sagen ihm Argumente (server/stowly/__main__.py); die Umgebung
 * trägt nur, was ein Test braucht.
 *
 * - Python: die Umgebungsvariable STOWLY_E2E_PYTHON, sonst das aus `.venv` im Repository
 *   (`.venv\Scripts\python.exe` unter Windows, `.venv/bin/python` sonst). Darin muss der Server aus
 *   diesem Repository installiert sein (`pip install -e`): Nur im Quell-Checkout lauscht er an 127.0.0.1
 *   und ohne HTTPS. Ein anderswo installierter Server hält sich für das Image und startet hier nicht.
 * - Port: ein freier, vom Betriebssystem vergeben (`--port`); nie 8010 bis 8013 (die gehören den
 *   Starteinträgen beim Entwickeln). HTTPS nur, wenn ein Test einen Port dafür nennt (`httpsPort`).
 * - Daten: ein eigenes Verzeichnis unter dem temporären Verzeichnis des Testlaufs (`--data-dir`).
 * - Web-App: ein leeres Verzeichnis (`--web-dir`). Der Server liefert nur die Schnittstelle, gleich ob
 *   web/dist gebaut ist.
 * - Umgebung: nichts von dem, was beim Entwickler mit STOWLY_ beginnt; dazu die Log-Stufe warning und,
 *   was ein Test nennt (`env`).
 * - Open Food Facts und die Rückrufe sind ausgeschaltet (STOWLY_OFF_ENABLED=0). Nur wer einen Ersatz unter
 *   127.0.0.1 nennt, behält die Vorgabe des Servers, an: mit `offUrl` für das Nachschlagen (`--off-url`,
 *   lookup.e2e.test.ts), mit `recallUrl` für die Liste der Rückrufe (`--recall-url`, recalls.e2e.test.ts).
 *   Statt der Anthropic-API fragt der Server ebenso nur eine Nachbildung (`anthropicUrl`, cook.e2e.test.ts).
 *   Kein Test ruft einen fremden Dienst auf.
 * - Passwort: Mit `--dev` legt der erste Start „stowly“ als Hash an (`PASSWORD` in device.ts), wie jedes
 *   andere Passwort in der Datenbank. Ohne (`dev: false`) gibt es keins, bis die App das erste setzt.
 *
 * Wer `startServer` ruft, ruft am Ende `dispose()` (in `afterAll`). Scheitert das, räumen
 * der Prozess selbst (Ereignis "exit") und zuletzt global-setup.ts auf. `startUntilExit` ist für einen
 * Start, der von selbst enden soll (start.e2e.test.ts), und räumt selbst auf.
 */
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createConnection, createServer } from "node:net";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { inject } from "vitest";

import { killTree } from "./process";

/** Wurzel des Repositorys (web/e2e/support liegt drei Ebenen darunter). */
const REPO_ROOT = fileURLToPath(new URL("../../../", import.meta.url));

const START_TIMEOUT_MS = 40_000;
const STOP_TIMEOUT_MS = 10_000;
/** Ports der Starteinträge beim Entwickeln; ein Test belegt sie nie. */
const RESERVED_PORTS = new Set([8010, 8011, 8012, 8013]);
/** Ein Ersatz für einen fremden Dienst: nur auf diesem Rechner. So verlangt es auch der Server. */
const LOCAL_URL = /^http:\/\/127\.0\.0\.1:\d+$/;
/** Hier antwortet niemand. */
const NOWHERE = "http://127.0.0.1:1";

export interface ServerOptions {
  /** Zusätzliche Umgebungsvariablen für den Server. */
  env?: Record<string, string>;
  /** false: ohne `--dev`; dann legt der Start kein Passwort an. Vorgabe true. */
  dev?: boolean;
  /** Ein HTTPS-Listener auf diesem Port (`--https-port`); ohne hat der Server im Quell-Checkout keinen. */
  httpsPort?: number;
  /**
   * Ein Ersatz für Open Food Facts, `http://127.0.0.1:<port>` (`--off-url`, nur mit `--dev`). Nur damit
   * bleibt das Nachschlagen an; ohne ist es aus (STOWLY_OFF_ENABLED=0).
   */
  offUrl?: string;
  /**
   * Ein Ersatz für das Portal der Rückrufe, `http://127.0.0.1:<port>` (`--recall-url`, nur mit `--dev`). Nur damit
   * prüft der Server Rückrufe. Derselbe Schalter gilt für das Nachschlagen; ohne `offUrl` geht das ins Leere.
   */
  recallUrl?: string;
  /** Eine Nachbildung der Anthropic-API, `http://127.0.0.1:<port>` (`--anthropic-url`, nur mit `--dev`). */
  anthropicUrl?: string;
  /** Läuft vor dem ersten Start mit dem leeren Datenverzeichnis (etwa, um eine Störung vorzubereiten). */
  prepareData?: (dataDir: string) => void;
}

export interface CliResult {
  status: number | null;
  stdout: string;
  stderr: string;
}

export interface ServerHandle {
  /** Adresse ohne Schrägstrich am Ende, z. B. "http://127.0.0.1:53124". */
  readonly url: string;
  readonly port: number;
  readonly dataDir: string;
  readonly running: boolean;
  /** Startet den Server (wieder), mit denselben Argumenten: derselbe Port, dasselbe Datenverzeichnis. */
  start(): Promise<void>;
  /** Beendet den Prozess. Port und Daten bleiben für `start()`. */
  stop(): Promise<void>;
  /**
   * `python -P -m stowly` mit den Argumenten des Servers und `args`, in derselben Umgebung: für eine
   * Aufgabe, die endet, ohne den Server zu starten (etwa `--new-dataset`).
   */
  cli(args: readonly string[]): CliResult;
  /** Alles, was der Server bisher ausgegeben hat. */
  output(): string;
  /** Was der Server bisher auf die Standardfehlerausgabe geschrieben hat, auch die Zeilen des Starts zur Umgebung. */
  stderr(): string;
  /** Beendet den Prozess und löscht das Datenverzeichnis. */
  dispose(): Promise<void>;
}

/** Was ein Start ergab, den der Server von selbst beendete (`startUntilExit`). */
export interface ExitedStart {
  /** Der Exit-Code; null, wenn der Server nach 40 s noch lief (dann hat `startUntilExit` ihn beendet). */
  readonly status: number | null;
  /** Alles, was der Server ausgegeben hat. */
  readonly output: string;
  /** Was davon auf der Standardfehlerausgabe stand. */
  readonly stderr: string;
  /** Was danach im Datenverzeichnis lag, sortiert. */
  readonly dataFiles: string[];
}

/** Das Python mit Server und Druckdienst (`stowly`, `stowly_print`). */
export function pythonPath(): string {
  const configured = process.env.STOWLY_E2E_PYTHON?.trim();
  if (configured) {
    return configured;
  }
  const fallback = process.platform === "win32" ? join(REPO_ROOT, ".venv", "Scripts", "python.exe") : join(REPO_ROOT, ".venv", "bin", "python");
  if (!existsSync(fallback)) {
    throw new Error(
      `Kein Python für den Server gefunden (${fallback}). Lege die Umgebung an (README.md, „Entwickeln") ` +
        "oder setze STOWLY_E2E_PYTHON auf ein Python, in dem der Server aus diesem Repository installiert ist (pip install -e).",
    );
  }
  return fallback;
}

export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** Wahr, wenn `promise` binnen `ms` Millisekunden erfüllt ist; der Zeitgeber bleibt danach nicht stehen. */
async function within(promise: Promise<unknown>, ms: number): Promise<boolean> {
  let timer: NodeJS.Timeout | undefined;
  const timeout = new Promise<boolean>((resolve) => {
    timer = setTimeout(() => resolve(false), ms);
  });
  try {
    return await Promise.race([promise.then(() => true), timeout]);
  } finally {
    clearTimeout(timer);
  }
}

/** Ein freier Port, vom Betriebssystem vergeben; nie einer der Starteinträge beim Entwickeln. */
export async function freePort(): Promise<number> {
  let port = await anyPort();
  while (RESERVED_PORTS.has(port)) {
    port = await anyPort();
  }
  return port;
}

function anyPort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.once("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const address = probe.address();
      const port = typeof address === "object" && address !== null ? address.port : 0;
      probe.close(() => resolve(port));
    });
  });
}

/** Wahr, wenn unter der Adresse `host` auf dem Port jemand Verbindungen annimmt. */
export function isListening(port: number, host = "127.0.0.1"): Promise<boolean> {
  return new Promise((resolve) => {
    const socket = createConnection({ host, port });
    const done = (result: boolean) => {
      socket.destroy();
      resolve(result);
    };
    socket.setTimeout(1_000, () => done(false));
    socket.once("connect", () => done(true));
    socket.once("error", () => done(false));
  });
}

/** Die Umgebung des Servers: nichts von dem, was beim Entwickler zufällig gesetzt ist. */
function serverEnv(options: ServerOptions): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (!key.toUpperCase().startsWith("STOWLY_")) {
      env[key] = value;
    }
  }
  return {
    ...env,
    ...(options.offUrl === undefined ? { STOWLY_OFF_ENABLED: "0" } : {}),
    STOWLY_LOG_LEVEL: "warning",
    PYTHONUNBUFFERED: "1",
    PYTHONIOENCODING: "utf-8",
    ...options.env,
  };
}

/** Die Argumente nach `python -P -m stowly`: wo der Server lauscht, seine Ordner und die Ersatzdienste. */
function serverArgs(options: ServerOptions, port: number, dataDir: string, webDir: string): string[] {
  const args = options.dev === false ? [] : ["--dev"];
  args.push("--port", String(port), "--data-dir", dataDir, "--web-dir", webDir);
  if (options.httpsPort !== undefined) {
    args.push("--https-port", String(options.httpsPort));
  }
  if (options.offUrl !== undefined) {
    args.push("--off-url", options.offUrl);
  }
  if (options.recallUrl !== undefined) {
    args.push("--recall-url", options.recallUrl);
  }
  if (options.anthropicUrl !== undefined) {
    args.push("--anthropic-url", options.anthropicUrl);
  }
  return args;
}

/** Ein Server vor seinem ersten Start: eigenes Verzeichnis, freier Port, Argumente und Umgebung. */
interface Home {
  readonly dir: string;
  readonly dataDir: string;
  /** Die Prozessnummer, solange der Server läuft (für das Aufräumen in global-setup.ts). */
  readonly pidFile: string;
  readonly port: number;
  readonly args: string[];
  readonly env: NodeJS.ProcessEnv;
}

let serverCount = 0;

async function prepare(wanted: ServerOptions): Promise<Home> {
  const options = wanted.recallUrl === undefined ? wanted : { offUrl: NOWHERE, ...wanted };
  const env = serverEnv(options);
  // Sicherung: Ein Test darf das Nachschlagen und die Rückrufe nur gegen einen Ersatz auf diesem Rechner einschalten.
  if (env.STOWLY_OFF_ENABLED !== "0" && !LOCAL_URL.test(options.offUrl ?? "")) {
    throw new Error("Open Food Facts darf in Tests nur mit einem Ersatz unter http://127.0.0.1:<port> eingeschaltet werden (offUrl, also --off-url).");
  }
  if (options.recallUrl !== undefined && !LOCAL_URL.test(options.recallUrl)) {
    throw new Error("Rückrufe darf ein Test nur mit einem Ersatz unter http://127.0.0.1:<port> prüfen (recallUrl, also --recall-url).");
  }
  serverCount += 1;
  const dir = mkdtempSync(join(inject("runDir"), `server-${process.pid}-${serverCount}-`));
  const dataDir = join(dir, "data");
  const webDir = join(dir, "web");
  mkdirSync(dataDir);
  mkdirSync(webDir);
  options.prepareData?.(dataDir);
  const port = await freePort();
  return { dir, dataDir, pidFile: `${dir}.pid`, port, args: serverArgs(options, port, dataDir, webDir), env };
}

/** Laufende Server dieses Testprozesses; endet der Prozess, enden sie mit. */
const running = new Set<ChildProcess>();
let exitHookInstalled = false;

function installExitHook(): void {
  if (exitHookInstalled) {
    return;
  }
  exitHookInstalled = true;
  process.on("exit", () => {
    for (const child of running) {
      killTree(child.pid);
    }
  });
}

/** Ein gestarteter Prozess des Servers. */
interface Launched {
  readonly child: ChildProcess;
  /** Erfüllt, sobald der Prozess geendet hat und seine Ausgabe ganz gelesen ist. */
  readonly closed: Promise<void>;
}

/** Startet `python -P -m stowly` mit den Argumenten von `home`; die Ausgabe geht an `output` (alles) und `stderr`. */
function launch(python: string, home: Home, output: string[], stderr: string[]): Launched {
  installExitHook();
  const child = spawn(python, ["-P", "-m", "stowly", ...home.args], {
    cwd: home.dir,
    env: home.env,
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  running.add(child);
  const closed = new Promise<void>((resolve) => child.once("close", () => resolve()));
  // Als Text gelesen: Ein Umlaut, der auf zwei Stücke der Ausgabe fällt, bleibt ganz.
  child.stdout?.setEncoding("utf8");
  child.stderr?.setEncoding("utf8");
  child.stdout?.on("data", (text: string) => output.push(text));
  child.stderr?.on("data", (text: string) => {
    output.push(text);
    stderr.push(text);
  });
  child.once("exit", () => running.delete(child));
  if (child.pid !== undefined) {
    writeFileSync(home.pidFile, String(child.pid), "utf8");
  }
  return { child, closed };
}

export async function startServer(options: ServerOptions = {}): Promise<ServerHandle> {
  const python = pythonPath();
  const home = await prepare(options);
  const { port, dataDir } = home;
  const url = `http://127.0.0.1:${port}`;
  const output: string[] = [];
  const errors: string[] = [];
  let child: ChildProcess | null = null;

  const isRunning = () => child !== null && child.exitCode === null && child.signalCode === null;

  async function start(): Promise<void> {
    if (isRunning()) {
      throw new Error("Der Server läuft schon.");
    }
    const { child: started, closed } = launch(python, home, output, errors);
    child = started;
    let spawnError: Error | null = null;
    started.once("error", (error) => {
      spawnError = error;
    });

    const deadline = Date.now() + START_TIMEOUT_MS;
    for (;;) {
      if (spawnError !== null) {
        throw new Error(`Der Server ließ sich nicht starten (${python}): ${String(spawnError)}`);
      }
      if (started.exitCode !== null || started.signalCode !== null) {
        // Erst die ganze Ausgabe: Sie nennt den Grund, etwa einen Konfigurationsfehler (Exit-Code 2).
        await within(closed, 2_000);
        throw new Error(`Der Server hat sich beim Start beendet (Code ${String(started.exitCode)}).\n${output.join("")}`);
      }
      try {
        const response = await fetch(`${url}/api/health`, { signal: AbortSignal.timeout(2_000) });
        const body = (await response.json()) as { app?: unknown };
        if (response.ok && body.app === "stowly") {
          return;
        }
      } catch {
        // noch nicht bereit
      }
      if (Date.now() > deadline) {
        await stop();
        throw new Error(`Der Server hat nach ${START_TIMEOUT_MS / 1000} s nicht geantwortet.\n${output.join("")}`);
      }
      await sleep(100);
    }
  }

  async function stop(): Promise<void> {
    const current = child;
    child = null;
    if (current === null) {
      return;
    }
    if (current.exitCode === null && current.signalCode === null) {
      const exited = new Promise<void>((resolve) => current.once("exit", () => resolve()));
      if (process.platform === "win32") {
        killTree(current.pid);
      } else {
        // Erst höflich: uvicorn fährt dann geordnet herunter.
        current.kill("SIGTERM");
      }
      const force = setTimeout(() => killTree(current.pid), STOP_TIMEOUT_MS / 2);
      await within(exited, STOP_TIMEOUT_MS);
      clearTimeout(force);
    }
    running.delete(current);
    rmSync(home.pidFile, { force: true });
    // Erst wenn niemand mehr auf dem Port hört, ist der Server wirklich weg.
    const deadline = Date.now() + STOP_TIMEOUT_MS;
    while (await isListening(port)) {
      if (Date.now() > deadline) {
        throw new Error(`Der Server auf Port ${port} ließ sich nicht beenden.`);
      }
      await sleep(100);
    }
  }

  function cli(args: readonly string[]): CliResult {
    const result = spawnSync(python, ["-P", "-m", "stowly", ...home.args, ...args], {
      cwd: home.dir,
      env: home.env,
      encoding: "utf8",
      windowsHide: true,
      timeout: 60_000,
    });
    return { status: result.status, stdout: result.stdout ?? "", stderr: result.stderr ?? "" };
  }

  async function dispose(): Promise<void> {
    await stop();
    rmSync(home.dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 250 });
  }

  const handle: ServerHandle = {
    url,
    port,
    dataDir,
    get running() {
      return isRunning();
    },
    start,
    stop,
    cli,
    output: () => output.join(""),
    stderr: () => errors.join(""),
    dispose,
  };
  try {
    await start();
  } catch (error) {
    await dispose().catch(() => undefined);
    throw error;
  }
  return handle;
}

/**
 * Startet den Server wie `startServer`, wartet aber, bis er von selbst endet: für einen Start, den er
 * verweigern soll. Läuft er nach 40 s noch, beendet ihn das hier (Exit-Code null). Danach ist sein
 * Verzeichnis gelöscht.
 */
export async function startUntilExit(options: ServerOptions = {}): Promise<ExitedStart> {
  const python = pythonPath();
  const home = await prepare(options);
  const output: string[] = [];
  const stderr: string[] = [];
  const { child, closed } = launch(python, home, output, stderr);
  let spawnError: Error | null = null;
  child.once("error", (error) => {
    spawnError = error;
  });
  try {
    const ended = await within(closed, START_TIMEOUT_MS);
    if (!ended) {
      killTree(child.pid);
      await within(closed, STOP_TIMEOUT_MS);
    }
    if (spawnError !== null) {
      throw new Error(`Der Server ließ sich nicht starten (${python}): ${String(spawnError)}`);
    }
    return {
      status: ended ? child.exitCode : null,
      output: output.join(""),
      stderr: stderr.join(""),
      dataFiles: readdirSync(home.dataDir).sort(),
    };
  } finally {
    running.delete(child);
    rmSync(home.pidFile, { force: true });
    rmSync(home.dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 250 });
  }
}
