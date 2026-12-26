/**
 * Der Ablauf des Scanners mit nachgebildeter Kamera und Erkennung: Start und Stopp (auch
 * doppelt, wie React es im Entwicklungsmodus tut), Hintergrund, Wiederholungen, Rückfälle.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ScanResult } from "@/contract";

import { CameraError, type CameraCapabilities, type CameraInfo, type OpenCamera } from "./camera";
import { RESCAN_GAP_MS, ScanDeduper } from "./dedupe";
import type { CodeDetector, DetectorKind } from "./detector";
import { playFeedback, setFeedbackActive, unlockAudio } from "./feedback";
import type { DetectedCode } from "./formats";
import { PICTURE_SETTLE_MS, PICTURE_TURN_MS, Scanner, STALL_RESTART_MS, STALL_RESTART_SPACING_MS, type ScannerOptions } from "./scanner";

const PACKAGE = { rawValue: "STOWLY/P/A2B3C", format: "qr_code", center: { x: 50, y: 50 }, side: 200 } satisfies DetectedCode;
const ZONE = { rawValue: "STOWLY/Z/3F2B8C1E5A474D099B6E0C1D2E3F4A5B", format: "qr_code", center: { x: 10, y: 10 }, side: 200 } satisfies DetectedCode;
const PRODUCT = { rawValue: "4006381333931", format: "ean_13", center: { x: 50, y: 50 }, side: 120 } satisfies DetectedCode;

/** Derselbe Code an anderer Stelle des ausgewerteten Ausschnitts (800 × 800 Bildpunkte, Mitte bei 400/400). */
function at(code: DetectedCode, x: number, y: number): DetectedCode {
  return { ...code, center: { x, y } };
}

/**
 * Eine Umgebung mit nachgebildeter Kamera, Erkennung und Uhr. Die Kameras heißen wie ihre Kennung,
 * außer `labels` sagt anderes; ihre Blickrichtung folgt `facingMode`, außer `facing` sagt anderes.
 */
function setup(
  config: {
    cameraId?: string | null;
    zoom?: number | null;
    devices?: Record<string, CameraCapabilities>;
    labels?: Record<string, string>;
    facing?: Record<string, CameraInfo["facing"]>;
    engine?: DetectorKind;
    appleMobile?: boolean;
  } = {},
) {
  const devices = config.devices ?? { cam: {} };
  const labelOf = (id: string) => config.labels?.[id] ?? id;
  const running = new Set<object>();
  const opened: (string | null)[] = [];
  const chosen: string[] = [];
  const scans: ScanResult[] = [];
  const state = {
    visibleCodes: [] as DetectedCode[],
    detectFails: false,
    openError: null as CameraError | null,
    openGate: null as Promise<void> | null,
    /** Darauf wartet das Laden der Erkennung; scheitert es, lädt sie nicht. */
    detectorGate: null as Promise<void> | null,
    missing: [] as string[],
    now: 0,
    /** So oft wurde die Liste der Kameras gelesen. */
    lists: 0,
    /** Höchstens so viele Kameras liefen gleichzeitig (am iPhone läuft immer nur eine). */
    peak: 0,
    detections: 0,
    fallbacks: 0,
    /** Das System hat das Video angehalten (iOS, wenn sich die Tastatur öffnet); `play()` hebt es auf. */
    systemPaused: false,
    /** Die Kamera liefert keine neuen Bilder mehr, auch nach `play()`; erst eine neu geöffnete wieder. */
    frozen: false,
    plays: 0,
    /** Was der Scanner an der Kamera eingestellt hat (`applyConstraints`). */
    constraints: [] as MediaTrackConstraints[],
    /** Zeigte das Video die Kamera schon, als `applyConstraints` kam? (iOS: danach zu kleines Bild) */
    constrainedWhileShown: [] as boolean[],
    /** Die Kamera verweigert `applyConstraints`. */
    constraintFails: false,
    /** Breite und Höhe des Kamerabilds. */
    size: [1000, 1000] as [number, number],
  };

  const video = document.createElement("video");
  // jsdom liefert weder Bildgröße noch Bilder: so tun, als liefe die Kamera.
  Object.defineProperty(video, "videoWidth", { get: () => (video.srcObject ? state.size[0] : 0) });
  Object.defineProperty(video, "videoHeight", { get: () => (video.srcObject ? state.size[1] : 0) });
  Object.defineProperty(video, "readyState", { get: () => (video.srcObject ? 4 : 0) });
  let source: unknown = null;
  Object.defineProperty(video, "srcObject", { get: () => source, set: (value) => (source = value) });
  // Die Abspielposition läuft mit der Uhr, solange neue Bilder kommen.
  let position = 0;
  Object.defineProperty(video, "currentTime", {
    get: () => {
      if (source !== null && !state.systemPaused && !state.frozen) {
        position = state.now / 1000;
      }
      return position;
    },
  });
  Object.defineProperty(video, "paused", { get: () => source === null || state.systemPaused });
  video.play = () => {
    state.plays += 1;
    state.systemPaused = false;
    return Promise.resolve();
  };
  video.pause = () => undefined;

  const detector = (kind: DetectorKind): CodeDetector => ({
    kind,
    async detect() {
      state.detections += 1;
      if (state.detectFails && kind === "native") {
        throw new Error("Barcode detection service unavailable.");
      }
      return state.visibleCodes;
    },
    dispose: () => undefined,
  });

  const options: ScannerOptions = {
    video,
    cameraId: config.cameraId ?? null,
    zoom: config.zoom,
    onScan: (result) => scans.push(result),
    onCameraChosen: (deviceId) => chosen.push(deviceId),
    deps: {
      now: () => state.now,
      appleMobile: () => config.appleMobile ?? false,
      async openCamera(deviceId) {
        opened.push(deviceId);
        if (state.openGate) {
          await state.openGate;
        }
        if (state.openError) {
          throw state.openError;
        }
        const id = deviceId ?? Object.keys(devices)[0] ?? "cam";
        if (state.missing.includes(id)) {
          throw new CameraError("not_found");
        }
        // Eine neu geöffnete Kamera liefert wieder Bilder.
        state.frozen = false;
        const handle = {};
        running.add(handle);
        state.peak = Math.max(state.peak, running.size);
        const track = {
          label: labelOf(id),
          stop: () => running.delete(handle),
          addEventListener: () => undefined,
          applyConstraints: async (constraints: MediaTrackConstraints) => {
            if (state.constraintFails) {
              throw new Error("OverconstrainedError");
            }
            state.constraints.push(constraints);
            state.constrainedWhileShown.push(source !== null);
          },
        } as unknown as MediaStreamTrack;
        const stream = { getTracks: () => [track] } as unknown as MediaStream;
        return { stream, track, deviceId: id, capabilities: devices[id] ?? {} } satisfies OpenCamera;
      },
      async listCameras(): Promise<CameraInfo[]> {
        state.lists += 1;
        return Object.entries(devices).map(([deviceId, capabilities]) => ({
          deviceId,
          label: labelOf(deviceId),
          facing: config.facing?.[deviceId] ?? (capabilities.facingMode?.includes("user") ? "front" : "back"),
        }));
      },
      createDetector: async () => {
        if (state.detectorGate) {
          await state.detectorGate;
        }
        return detector(config.engine ?? "worker");
      },
      createZxingFallback: async () => {
        state.fallbacks += 1;
        return detector("worker");
      },
    },
  };
  const scanner = new Scanner(options);
  return { scanner, video, state, running, opened, chosen, scans };
}

/** Lässt die Schleife `ms` Millisekunden laufen (Uhr des Scanners und Zeitgeber zusammen). */
async function run(env: ReturnType<typeof setup>, ms: number): Promise<void> {
  const step = 100;
  for (let elapsed = 0; elapsed < ms; elapsed += step) {
    env.state.now += step;
    await vi.advanceTimersByTimeAsync(step);
  }
}

function setVisibility(value: "visible" | "hidden"): void {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => value });
  document.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
  vi.useFakeTimers();
  // jsdom zeichnet nicht: Eine Zeichenfläche, die nichts tut, genügt der Schleife.
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
    drawImage: () => undefined,
    getImageData: () => new ImageData(new Uint8ClampedArray(4), 1, 1),
  } as unknown as CanvasRenderingContext2D);
});

afterEach(() => {
  setVisibility("visible");
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("Start und Stopp", () => {
  it("öffnet die Kamera, scannt und gibt sie beim Stopp wieder frei", async () => {
    const env = setup();
    await env.scanner.start();
    expect(env.scanner.state.get()).toMatchObject({ status: "running", engine: "worker", cameraId: "cam", error: null });
    expect(env.running.size).toBe(1);
    expect(env.video.srcObject).not.toBeNull();
    await run(env, 300);
    expect(env.state.detections).toBeGreaterThan(1);

    env.scanner.stop();
    expect(env.scanner.state.get().status).toBe("idle");
    expect(env.running.size).toBe(0);
    expect(env.video.srcObject).toBeNull();
    // Nach dem Stopp wird nichts mehr ausgewertet.
    const before = env.state.detections;
    await run(env, 500);
    expect(env.state.detections).toBe(before);
  });

  it("hält doppeltes Starten und einen Stopp mitten im Öffnen aus", async () => {
    const env = setup();
    let open: () => void = () => undefined;
    env.state.openGate = new Promise<void>((resolve) => {
      open = resolve;
    });
    // Wie React im Entwicklungsmodus: starten, sofort stoppen, wieder starten.
    const first = env.scanner.start();
    env.scanner.stop();
    const second = env.scanner.start();
    const third = env.scanner.start();
    open();
    await Promise.all([first, second, third]);

    expect(env.scanner.state.get().status).toBe("running");
    // Genau eine Kamera läuft; die des abgebrochenen Starts ist wieder geschlossen.
    expect(env.running.size).toBe(1);
    env.scanner.dispose();
    expect(env.running.size).toBe(0);
  });

  it("lässt nach einem Stopp während des Öffnens keine Kamera laufen", async () => {
    const env = setup();
    let open: () => void = () => undefined;
    env.state.openGate = new Promise<void>((resolve) => {
      open = resolve;
    });
    const starting = env.scanner.start();
    env.scanner.dispose();
    open();
    await starting;
    expect(env.running.size).toBe(0);
    expect(env.scanner.state.get().status).toBe("idle");
    expect(env.video.srcObject).toBeNull();
  });

  it("gibt die Kamera frei, wenn die App in den Hintergrund geht, und nimmt sie danach wieder", async () => {
    const env = setup();
    await env.scanner.start();
    setVisibility("hidden");
    expect(env.running.size).toBe(0);
    expect(env.scanner.state.get().status).toBe("idle");

    setVisibility("visible");
    await run(env, 100);
    expect(env.scanner.state.get().status).toBe("running");
    expect(env.running.size).toBe(1);

    // Nach einem ausdrücklichen Stopp bleibt sie auch bei der Rückkehr aus.
    env.scanner.stop();
    setVisibility("hidden");
    setVisibility("visible");
    await run(env, 100);
    expect(env.running.size).toBe(0);
  });

  it("meldet verständlich, warum die Kamera nicht läuft", async () => {
    for (const kind of ["denied", "not_found", "insecure", "unsupported", "in_use"] as const) {
      const env = setup();
      env.state.openError = new CameraError(kind);
      await env.scanner.start();
      expect(env.scanner.state.get()).toMatchObject({ status: "error", error: kind });
      expect(env.running.size).toBe(0);
      // Ein neuer Versuch gelingt, sobald das Hindernis weg ist.
      env.state.openError = null;
      await env.scanner.start();
      expect(env.scanner.state.get().status).toBe("running");
      env.scanner.dispose();
    }
  });
});

describe("Kamera", () => {
  it("beginnt am iPhone mit 2× Zoom, wenn die Kamera ihn kann; sonst bleibt er, wie er ist", async () => {
    const zoomable = { cam: { facingMode: ["environment"], zoom: { min: 1, max: 10, step: 0.1 } } };
    const iphone = setup({ appleMobile: true, devices: zoomable });
    await iphone.scanner.start();
    expect(iphone.state.constraints).toEqual([{ advanced: [{ zoom: 2 }] }]);
    // Der Zoom kommt, bevor das Video die Kamera zeigt: Änderte er das Bild danach, zeigte iOS es
    // mitunter kleiner als seine Fläche.
    expect(iphone.state.constrainedWhileShown).toEqual([false]);
    expect(iphone.scanner.state.get().zoom).toEqual({ min: 1, max: 10, step: 0.1, value: 2 });
    expect(iphone.scanner.diagnostics()).toMatchObject({ apple_mobile: true, starts: 1, paused: false });
    iphone.scanner.dispose();

    const android = setup({ appleMobile: false, devices: zoomable });
    await android.scanner.start();
    expect(android.state.constraints).toEqual([]);
    expect(android.scanner.state.get().zoom?.value).toBe(1);
    android.scanner.dispose();

    // Ohne Zoom (oder mit zu wenig) gibt es nichts einzustellen.
    const plain = setup({ appleMobile: true, devices: { cam: { facingMode: ["environment"] } } });
    await plain.scanner.start();
    expect(plain.state.constraints).toEqual([]);
    expect(plain.scanner.state.get().zoom).toBeNull();
  });

  it("beginnt mit dem gemerkten Zoom, bevor das Video die Kamera zeigt, begrenzt auf das, was sie kann (seit 0.9.0)", async () => {
    const zoomable = (min: number, max: number) => ({ cam: { facingMode: ["environment"], zoom: { min, max, step: 0.1 } } });
    const cases = [
      { appleMobile: true, zoom: 1, devices: zoomable(1, 10), applied: 1 },
      { appleMobile: true, zoom: 2, devices: zoomable(1, 10), applied: 2 },
      { appleMobile: false, zoom: 2, devices: zoomable(1, 8), applied: 2 },
      { appleMobile: false, zoom: 1, devices: zoomable(0.5, 8), applied: 1 },
      { appleMobile: false, zoom: 2, devices: zoomable(1, 1.8), applied: 1.8 },
    ];
    for (const { applied, ...config } of cases) {
      const env = setup(config);
      await env.scanner.start();
      expect(env.state.constraints).toEqual([{ advanced: [{ zoom: applied }] }]);
      expect(env.state.constrainedWhileShown).toEqual([false]);
      expect(env.scanner.state.get().zoom?.value).toBe(applied);
      env.scanner.dispose();
    }
    // Ohne Zoom an der Kamera zählt der gemerkte nicht.
    const plain = setup({ zoom: 2, devices: { cam: { facingMode: ["environment"] } } });
    await plain.scanner.start();
    expect(plain.state.constraints).toEqual([]);
    expect(plain.scanner.state.get().zoom).toBeNull();
  });

  it("behält den gewählten Zoom nach dem Hintergrund und an der nächsten Kamera (seit 0.9.0)", async () => {
    const zoom = { min: 1, max: 10, step: 0.1 };
    const env = setup({ appleMobile: true, devices: { a: { facingMode: ["environment"], zoom }, b: { facingMode: ["environment"], zoom } } });
    await env.scanner.start();
    expect(env.scanner.state.get().zoom?.value).toBe(2);
    await expect(env.scanner.setZoom(1)).resolves.toBe(true);

    setVisibility("hidden");
    setVisibility("visible");
    await run(env, 100);
    expect(env.scanner.state.get()).toMatchObject({ status: "running", zoom: { value: 1 } });

    await env.scanner.switchCamera();
    expect(env.scanner.state.get()).toMatchObject({ cameraId: "b", zoom: { value: 1 } });

    // Verweigert die Kamera den Zoom, gilt er auch künftig nicht.
    env.state.constraintFails = true;
    await expect(env.scanner.setZoom(2)).resolves.toBe(false);
    env.state.constraintFails = false;
    setVisibility("hidden");
    setVisibility("visible");
    await run(env, 100);
    expect(env.scanner.state.get().zoom?.value).toBe(1);
  });

  it("begrenzt den Zoom an einer Kamera, die weniger kann, ohne den Wunsch zu vergessen (seit 0.9.0)", async () => {
    const env = setup({ zoom: 2, devices: { a: { zoom: { min: 1, max: 10, step: 0.1 } }, b: { zoom: { min: 1, max: 1.8, step: 0.1 } }, c: {} } });
    await env.scanner.start();
    await run(env, 100);
    await env.scanner.switchCamera();
    expect(env.scanner.state.get()).toMatchObject({ cameraId: "b", zoom: { value: 1.8 } });
    // Auch hier gewählt, gilt der Wunsch und nicht der begrenzte Wert.
    await env.scanner.setZoom(1);
    await expect(env.scanner.setZoom(2)).resolves.toBe(true);
    expect(env.scanner.state.get().zoom?.value).toBe(1.8);
    await env.scanner.switchCamera();
    expect(env.scanner.state.get()).toMatchObject({ cameraId: "c", zoom: null });
    await env.scanner.switchCamera();
    expect(env.scanner.state.get()).toMatchObject({ cameraId: "a", zoom: { value: 2 } });
  });

  it("merkt sich die gewählte Kamera", async () => {
    const env = setup();
    await env.scanner.start();
    expect(env.opened).toEqual([null]);
    expect(env.chosen).toEqual(["cam"]);
  });

  it("öffnet die gemerkte Kamera direkt und sucht nicht erneut", async () => {
    const env = setup({ cameraId: "wide", devices: { triple: { facingMode: ["environment"], zoom: { min: 0.5, max: 10 } }, wide: { facingMode: ["environment"], zoom: { min: 1, max: 10 }, focusDistance: { min: 0.15 } } } });
    await env.scanner.start();
    expect(env.opened).toEqual(["wide"]);
    expect(env.chosen).toEqual([]);
    expect(env.scanner.state.get()).toMatchObject({ cameraId: "wide", zoom: { min: 1, max: 10, value: 1 }, torch: { available: false } });
  });

  it("sucht am iPhone einmal die feste Rückkamera und merkt sie", async () => {
    const env = setup({
      devices: {
        triple: { facingMode: ["environment"], zoom: { min: 0.5, max: 10 }, focusDistance: { min: 0.02 }, torch: true },
        wide: { facingMode: ["environment"], zoom: { min: 1, max: 10 }, focusDistance: { min: 0.15 }, torch: true },
        front: { facingMode: ["user"] },
      },
    });
    await env.scanner.start();
    expect(env.scanner.state.get()).toMatchObject({ status: "running", cameraId: "wide", torch: { available: true, on: false } });
    expect(env.chosen).toEqual(["wide"]);
    expect(env.running.size).toBe(1);
  });

  it("wählt neu, wenn es die gemerkte Kamera nicht mehr gibt", async () => {
    const env = setup({ cameraId: "weg" });
    env.state.missing = ["weg"];
    await env.scanner.start();
    expect(env.opened).toEqual(["weg", null]);
    expect(env.scanner.state.get()).toMatchObject({ status: "running", cameraId: "cam" });
    expect(env.chosen).toEqual(["cam"]);
  });

  it("schaltet auf Wunsch zur nächsten Kamera um, bis der Scanner verlassen wird, und merkt die Wahl nicht", async () => {
    const devices = { a: { facingMode: ["environment"] }, front: { facingMode: ["user"] }, b: { facingMode: ["environment"] } };
    const env = setup({ cameraId: "a", devices });
    await env.scanner.start();
    await run(env, 100);
    expect(env.scanner.state.get().cameras.map((camera) => camera.deviceId)).toEqual(["a", "front", "b"]);

    await env.scanner.switchCamera();
    expect(env.scanner.state.get().cameraId).toBe("b");
    expect(env.scanner.diagnostics().camera_choice).toBe("switched");
    await run(env, 100);
    await env.scanner.switchCamera();
    // Erst die Rückkameras, dann die vordere.
    expect(env.scanner.state.get().cameraId).toBe("front");
    expect(env.running.size).toBe(1);

    // Auch nach dem Hintergrund bleibt es bei der gewechselten Kamera, solange der Scanner offen ist.
    setVisibility("hidden");
    setVisibility("visible");
    await run(env, 100);
    expect(env.scanner.state.get().cameraId).toBe("front");
    // Seit 0.8.0 merkt sich das Gerät den Wechsel nicht mehr.
    expect(env.chosen).toEqual([]);
    env.scanner.dispose();

    // Wer den Scanner wieder öffnet, beginnt mit der gemerkten Kamera.
    const again = setup({ cameraId: "a", devices });
    await again.scanner.start();
    expect(again.opened).toEqual(["a"]);
    expect(again.scanner.state.get().cameraId).toBe("a");
  });
});

/** Ein iPhone Pro: die Kameras in der Reihenfolge, in der WebKit sie nennt, dazu die Frontkamera. */
const WEBKIT_ORDER: Record<string, CameraCapabilities> = {
  triple: { facingMode: ["environment"], zoom: { min: 0.5, max: 15 }, focusDistance: { min: 0.02 }, torch: true },
  dualwide: { facingMode: ["environment"], zoom: { min: 0.5, max: 5 }, focusDistance: { min: 0.02 }, torch: true },
  ultra: { facingMode: ["environment"], zoom: { min: 1, max: 5 }, focusDistance: { min: 0.02 }, torch: true },
  dual: { facingMode: ["environment"], zoom: { min: 1, max: 15 }, focusDistance: { min: 0.15 }, torch: true },
  main: { facingMode: ["environment"], zoom: { min: 1, max: 10 }, focusDistance: { min: 0.15 }, torch: true },
  tele: { facingMode: ["environment"], zoom: { min: 1, max: 10 }, focusDistance: { min: 0.8 }, torch: true },
  front: { facingMode: ["user"], zoom: { min: 1, max: 4 } },
};
const WEBKIT_LABELS = {
  triple: "Back Triple Camera",
  dualwide: "Back Dual Wide Camera",
  ultra: "Back Ultra Wide Camera",
  dual: "Back Dual Camera",
  main: "Back Camera",
  tele: "Back Telephoto Camera",
  front: "Front Camera",
};
/** Dieselben Kameras in einer Sprache, deren Namen die feste Liste nicht kennt: Dann zählt der kürzeste. */
const OTHER_LANGUAGE = {
  triple: "Cámara trasera triple",
  dualwide: "Cámara trasera dual gran angular",
  ultra: "Cámara trasera ultra gran angular",
  dual: "Cámara trasera dual",
  main: "Cámara trasera",
  tele: "Cámara trasera teleobjetivo",
  front: "Cámara frontal",
};
/** Dieselben Kameras auf Französisch (angenommene Namen): Die Frontkamera heißt am kürzesten, ihr Name verrät sie aber. */
const FRENCH = {
  triple: "Caméra arrière triple",
  dualwide: "Caméra arrière double grand-angle",
  ultra: "Caméra arrière ultra grand-angle",
  dual: "Caméra arrière double",
  main: "Caméra arrière",
  tele: "Caméra arrière téléobjectif",
  front: "Caméra avant",
};
/**
 * Dieselben Kameras in einer Sprache, deren Wort für die Frontkamera die Namensregel nicht kennt
 * (angelehnt an Türkisch, nicht am Gerät geprüft): Sie heißt am kürzesten, und erst ihre Spur
 * verrät, dass sie nach vorn blickt.
 */
const FRONT_NOT_NAMED = {
  triple: "Arka Üçlü Kamera",
  dualwide: "Arka Çift Geniş Kamera",
  ultra: "Arka Ultra Geniş Kamera",
  dual: "Arka Çift Kamera",
  main: "Arka Kamera",
  tele: "Arka Telefoto Kamera",
  front: "Ön Kamera",
};
/** Safari vor 17 nennt in der Liste keine Blickrichtung; die Spur einer geöffneten Kamera schon. */
const NO_FACING = Object.fromEntries(Object.keys(WEBKIT_ORDER).map((id) => [id, "unknown" as const]));
/** Ein iPhone mit nur zwei Kameras (etwa iPhone 8), beide ohne Blickrichtung in der Liste. */
const TWO_CAMERAS = { back: WEBKIT_ORDER.main ?? {}, front: WEBKIT_ORDER.front ?? {} };
const TWO_NO_FACING = { back: "unknown", front: "unknown" } as const;

describe("Das Kamerabild am iPhone (seit 0.9.0)", () => {
  const LANDSCAPE: [number, number] = [1920, 1080];
  const PORTRAIT: [number, number] = [1080, 1920];
  /** Länger bleibt das Bild nach seinem ersten Eintreffen nie verdeckt; dazu zwei Runden der Schleife. */
  const LONGEST_WAIT_MS = PICTURE_TURN_MS + PICTURE_SETTLE_MS + 200;

  /** Der Überstand des Videos: Ändert er sich, übernimmt WebKit die Größe des Bilds neu. */
  const bleed = (env: ReturnType<typeof setup>) => env.video.style.getPropertyValue("--video-bleed");

  function screenSize(width: number, height: number): void {
    vi.spyOn(window, "innerWidth", "get").mockReturnValue(width);
    vi.spyOn(window, "innerHeight", "get").mockReturnValue(height);
  }

  beforeEach(() => screenSize(393, 852));

  it("zeigt es erst, wenn iOS es hochkant gedreht hat und es steht; gescannt wird schon vorher", async () => {
    const env = setup({ appleMobile: true });
    env.state.size = LANDSCAPE;
    env.state.visibleCodes = [PACKAGE];
    await env.scanner.start();
    await run(env, 500);
    expect(env.scanner.state.get()).toMatchObject({ status: "running", picture_ready: false });
    expect(env.scans).toHaveLength(1);

    // Solange es sich noch dreht, bleibt das Video in Ruhe: Zwei Anstöße kurz nacheinander fasste WebKit zusammen.
    expect(bleed(env)).toBe("");
    env.state.size = PORTRAIT;
    await run(env, 100);
    expect(bleed(env)).toBe("2px");
    await run(env, PICTURE_SETTLE_MS - 150);
    expect(env.scanner.state.get().picture_ready).toBe(false);
    await run(env, 200);
    expect(env.scanner.state.get().picture_ready).toBe(true);
    expect(env.scanner.diagnostics().sizes).toEqual(["1920 × 1080 (0 ms)", expect.stringMatching(/^1080 × 1920 \(\d+ ms\)$/)]);

    // Dreht iOS es später noch einmal kurz, bleibt es sichtbar.
    env.state.size = LANDSCAPE;
    await run(env, 300);
    expect(env.scanner.state.get().picture_ready).toBe(true);
  });

  it("wartet auf die Drehung höchstens eine Sekunde", async () => {
    const env = setup({ appleMobile: true });
    env.state.size = LANDSCAPE;
    await env.scanner.start();
    await run(env, PICTURE_TURN_MS);
    expect(env.scanner.state.get().picture_ready).toBe(false);
    await run(env, PICTURE_SETTLE_MS + 200);
    expect(env.scanner.state.get().picture_ready).toBe(true);
  });

  it("wartet mit quer gehaltenem Gerät nicht auf Hochformat", async () => {
    screenSize(852, 393);
    const env = setup({ appleMobile: true });
    env.state.size = LANDSCAPE;
    await env.scanner.start();
    await run(env, PICTURE_SETTLE_MS + 200);
    expect(env.scanner.state.get().picture_ready).toBe(true);
  });

  it.each<[string, (env: ReturnType<typeof setup>) => Promise<void>]>([
    ["„Kamera wechseln“", (env) => env.scanner.switchCamera()],
    [
      "„Kamera wechseln“, wenn sich die nächste nicht öffnen lässt,",
      (env) => {
        env.state.missing = ["b"];
        return env.scanner.switchCamera();
      },
    ],
    [
      "dem Hintergrund",
      async (env) => {
        setVisibility("hidden");
        setVisibility("visible");
        await run(env, 100);
      },
    ],
    [
      "einem stehenden Bild",
      async (env) => {
        env.state.frozen = true;
        await run(env, STALL_RESTART_MS + 100);
      },
    ],
    [
      "einem Fehler und „Kamera erneut versuchen“",
      async (env) => {
        env.state.openError = new CameraError("in_use");
        setVisibility("hidden");
        setVisibility("visible");
        await run(env, 100);
        expect(env.scanner.state.get()).toMatchObject({ status: "error", picture_ready: false });
        env.state.openError = null;
        await env.scanner.start();
      },
    ],
  ])("zeigt es nach %s wieder, auch wenn iOS es nie dreht", async (_name, reopen) => {
    const env = setup({ appleMobile: true, devices: { a: {}, b: {} } });
    env.state.size = LANDSCAPE;
    await env.scanner.start();
    await run(env, LONGEST_WAIT_MS);
    expect(env.scanner.state.get()).toMatchObject({ status: "running", picture_ready: true });

    await reopen(env);
    expect(env.scanner.diagnostics().starts).toBe(2);
    expect(env.scanner.state.get()).toMatchObject({ status: "running", picture_ready: false });
    await run(env, LONGEST_WAIT_MS);
    expect(env.scanner.state.get().picture_ready).toBe(true);
  });

  it.each<[string, (env: ReturnType<typeof setup>, round: number) => unknown]>([
    ["iOS es immer wieder dreht", (env, round) => (env.state.size = round % 2 === 0 ? PORTRAIT : LANDSCAPE)],
    ["der Zoom immer wieder wechselt", (env, round) => env.scanner.setZoom(round % 2 === 0 ? 1 : 2)],
  ])("lässt es auch dann nicht länger verdeckt, wenn %s", async (_name, change) => {
    const env = setup({ appleMobile: true, devices: { cam: { zoom: { min: 1, max: 10, step: 0.1 } } } });
    env.state.size = LANDSCAPE;
    await env.scanner.start();
    for (let round = 0; round * 300 < LONGEST_WAIT_MS; round += 1) {
      await change(env, round);
      await run(env, 300);
    }
    expect(env.scanner.state.get().picture_ready).toBe(true);
  });

  it("rechnet ab dem ersten Bild, auch wenn es spät kommt und schon ein Dialog offen ist", async () => {
    const env = setup({ appleMobile: true });
    env.state.size = [0, 0];
    await env.scanner.start();
    env.scanner.pause();
    await run(env, 5_000);
    env.state.size = PORTRAIT;
    await run(env, 200);
    expect(env.scanner.state.get()).toMatchObject({ status: "running", picture_ready: false });
    await run(env, PICTURE_SETTLE_MS);
    expect(env.scanner.state.get().picture_ready).toBe(true);
  });

  it("steht oft schon, bis die Erkennung geladen ist; lädt sie nicht, wartet der nächste Versuch von vorn", async () => {
    const env = setup({ appleMobile: true });
    env.state.size = PORTRAIT;
    // Wie in Safari: Der Browser meldet jedes Bild selbst, auch bevor ausgewertet wird.
    Object.assign(env.video, { requestVideoFrameCallback: (callback: () => void) => window.setTimeout(callback, 50) });
    let fail: (reason: Error) => void = () => undefined;
    env.state.detectorGate = new Promise<void>((_resolve, reject) => {
      fail = reject;
    });
    const start = env.scanner.start();
    await run(env, PICTURE_SETTLE_MS + 200);
    expect(env.scanner.state.get()).toMatchObject({ status: "starting", picture_ready: true });
    fail(new Error("offline"));
    await start;
    expect(env.scanner.state.get()).toMatchObject({ status: "error", error: "detector", picture_ready: false });

    env.state.detectorGate = null;
    await env.scanner.start();
    expect(env.scanner.state.get()).toMatchObject({ status: "running", picture_ready: false });
    await run(env, LONGEST_WAIT_MS);
    expect(env.scanner.state.get().picture_ready).toBe(true);
  });

  it("setzt es bei einer kurzen Drehung mittendrin nie zweimal in weniger als 450 Millisekunden", async () => {
    const env = setup({ appleMobile: true });
    env.state.size = PORTRAIT;
    await env.scanner.start();
    await run(env, 3_000);
    const times: number[] = [];
    const set = env.video.style.setProperty.bind(env.video.style);
    vi.spyOn(env.video.style, "setProperty").mockImplementation((name, value) => {
      times.push(env.state.now);
      set(name, value);
    });
    env.state.size = LANDSCAPE;
    await run(env, 200);
    env.state.size = PORTRAIT;
    await run(env, 3_000);
    expect(times.length).toBeGreaterThanOrEqual(4);
    expect(Math.min(...times.slice(1).map((time, index) => time - (times[index] as number)))).toBeGreaterThanOrEqual(PICTURE_SETTLE_MS);
    expect(env.scanner.state.get().picture_ready).toBe(true);
  });

  it("setzt das Video nach jeder Änderung dreimal neu und lässt den Überstand jedes Mal stehen", async () => {
    const env = setup({ appleMobile: true });
    env.state.size = PORTRAIT;
    await env.scanner.start();
    await run(env, 100);
    expect(bleed(env)).toBe("2px");
    await run(env, 300);
    expect(bleed(env)).toBe("2px");
    await run(env, 200);
    expect(bleed(env)).toBe("1px");
    await run(env, 1_000);
    expect(bleed(env)).toBe("2px");
    await run(env, 3_000);
    expect(bleed(env)).toBe("2px");
    expect(env.scanner.diagnostics().nudges).toBe(3);

    // Nach dem Hintergrund kommt ein neuer Strom in dasselbe Video: noch einmal, wieder mit einer echten Änderung.
    setVisibility("hidden");
    expect(env.scanner.state.get().picture_ready).toBe(false);
    setVisibility("visible");
    await run(env, 100);
    expect(bleed(env)).toBe("1px");
    await run(env, 2_000);
    expect(env.scanner.diagnostics().nudges).toBe(6);
    expect(env.scanner.state.get().picture_ready).toBe(true);

    // Nach dem Verlassen ändert sich nichts mehr.
    const last = bleed(env);
    env.scanner.dispose();
    await run(env, 2_000);
    expect(bleed(env)).toBe(last);
  });

  it("zeigt es auf Android und am Desktop sofort und lässt das Video, wie es ist", async () => {
    const env = setup({ appleMobile: false });
    env.state.size = LANDSCAPE;
    await env.scanner.start();
    expect(env.scanner.state.get()).toMatchObject({ status: "running", picture_ready: true });
    await run(env, 2_000);
    expect(bleed(env)).toBe("");
    expect(env.scanner.diagnostics()).toMatchObject({ sizes: [], nudges: 0 });
  });
});

describe("Hauptkamera (seit 0.8.0)", () => {
  it("öffnet am iPhone mit Kameras in der Reihenfolge von WebKit die Hauptkamera, merkt sie und beginnt mit 2× Zoom", async () => {
    const env = setup({ appleMobile: true, devices: WEBKIT_ORDER, labels: WEBKIT_LABELS });
    await env.scanner.start();
    // Der Browser gibt die Triple-Kamera; erkannt wird die Hauptkamera an ihrem Namen, ohne die anderen zu öffnen.
    expect(env.opened).toEqual([null, "main"]);
    expect(env.chosen).toEqual(["main"]);
    expect(env.running.size).toBe(1);
    expect(env.scanner.state.get()).toMatchObject({ status: "running", cameraId: "main", zoom: { min: 1, max: 10, value: 2 } });
    expect(env.state.constraints).toEqual([{ advanced: [{ zoom: 2 }] }]);
    expect(env.scanner.diagnostics()).toMatchObject({ camera: "Back Camera", camera_choice: "main_name" });
  });

  it("erkennt die Hauptkamera in einer anderen Sprache am kürzesten Namen", async () => {
    const env = setup({ devices: WEBKIT_ORDER, labels: OTHER_LANGUAGE });
    await env.scanner.start();
    expect(env.opened).toEqual([null, "main"]);
    expect(env.chosen).toEqual(["main"]);
    expect(env.scanner.diagnostics().camera_choice).toBe("shortest_name");
  });

  it("nimmt bei einem iPhone mit Dual-Kamera die Hauptkamera, nicht die zuerst genannte Dual-Kamera", async () => {
    const devices = { dualwide: WEBKIT_ORDER.dualwide ?? {}, ultra: WEBKIT_ORDER.ultra ?? {}, main: WEBKIT_ORDER.main ?? {}, front: WEBKIT_ORDER.front ?? {} };
    for (const labels of [WEBKIT_LABELS, OTHER_LANGUAGE]) {
      const env = setup({ devices, labels });
      await env.scanner.start();
      expect(env.scanner.state.get().cameraId).toBe("main");
      expect(env.chosen).toEqual(["main"]);
      env.scanner.dispose();
    }
  });

  it("erkennt die Hauptkamera auch, wenn der Browser keine Blickrichtung nennt", async () => {
    const facing = Object.fromEntries(Object.keys(WEBKIT_ORDER).map((id) => [id, "unknown" as const]));
    for (const labels of [WEBKIT_LABELS, OTHER_LANGUAGE]) {
      const env = setup({ devices: WEBKIT_ORDER, labels, facing });
      await env.scanner.start();
      // Die Frontkamera („Front Camera“, „Cámara frontal“) zählt am Namen nicht mit, obwohl sie so kurz ist.
      expect(env.scanner.state.get().cameraId).toBe("main");
      expect(env.chosen).toEqual(["main"]);
      env.scanner.dispose();
    }
  });

  it("nimmt ohne Blickrichtung nicht die Frontkamera, auch wenn sie auf Französisch am kürzesten heißt", async () => {
    // „Caméra avant“ verrät sie am Namen: Geöffnet wird sie gar nicht erst.
    const pro = setup({ appleMobile: true, devices: WEBKIT_ORDER, labels: FRENCH, facing: NO_FACING });
    await pro.scanner.start();
    expect(pro.opened).toEqual([null, "main"]);
    expect(pro.chosen).toEqual(["main"]);
    expect(pro.scanner.diagnostics()).toMatchObject({ camera: "Caméra arrière", camera_choice: "shortest_name" });
    pro.scanner.dispose();

    // Beim ersten Start und mit einer früher gemerkten Frontkamera: Es gilt die Rückkamera.
    for (const cameraId of [null, "front"]) {
      const env = setup({ appleMobile: true, cameraId, devices: TWO_CAMERAS, labels: { back: FRENCH.main, front: FRENCH.front }, facing: TWO_NO_FACING });
      await env.scanner.start();
      expect(env.scanner.state.get().cameraId).toBe("back");
      expect(env.chosen).toEqual(["back"]);
      expect(env.running.size).toBe(1);
      expect(env.state.peak).toBe(1);
      env.scanner.dispose();
    }
  });

  it("verwirft eine Frontkamera, die nur am kürzesten Namen gewählt ist, an ihrer Spur, merkt sie nicht und wählt wie ohne brauchbare Namen", async () => {
    // Pro-iPhone: Die Kamera des Browsers ist die Triple-Kamera; die Suche nach Fähigkeiten findet die Hauptkamera.
    const first = setup({ appleMobile: true, devices: WEBKIT_ORDER, labels: FRONT_NOT_NAMED, facing: NO_FACING });
    await first.scanner.start();
    expect(first.opened.slice(0, 3)).toEqual([null, "front", null]);
    expect(first.scanner.state.get().cameraId).toBe("main");
    expect(first.chosen).toEqual(["main"]);
    expect(first.scanner.diagnostics().camera_choice).toBe("capabilities");
    expect(first.running.size).toBe(1);
    expect(first.state.peak).toBe(1);
    first.scanner.dispose();

    // Eine gemerkte Frontkamera bestätigt der kürzeste Name nicht mehr.
    const remembered = setup({ appleMobile: true, cameraId: "front", devices: WEBKIT_ORDER, labels: FRONT_NOT_NAMED, facing: NO_FACING });
    await remembered.scanner.start();
    expect(remembered.opened.slice(0, 2)).toEqual(["front", null]);
    expect(remembered.scanner.state.get().cameraId).toBe("main");
    expect(remembered.chosen).toEqual(["main"]);
    expect(remembered.running.size).toBe(1);
    expect(remembered.state.peak).toBe(1);
    remembered.scanner.dispose();

    // iPhone mit zwei Kameras: Die Kamera des Browsers taugt, es bleibt bei ihr.
    for (const cameraId of [null, "front"]) {
      const env = setup({ appleMobile: true, cameraId, devices: TWO_CAMERAS, labels: { back: FRONT_NOT_NAMED.main, front: FRONT_NOT_NAMED.front }, facing: TWO_NO_FACING });
      await env.scanner.start();
      expect(env.opened).toEqual(cameraId === null ? [null, "front", null] : ["front", null]);
      expect(env.scanner.state.get().cameraId).toBe("back");
      expect(env.chosen).toEqual(["back"]);
      expect(env.scanner.diagnostics().camera_choice).toBe("browser");
      expect(env.running.size).toBe(1);
      expect(env.state.peak).toBe(1);
      env.scanner.dispose();
    }

    // Mit nur einer Kamera (Laptop) bleibt es bei ihr, auch wenn ihre Spur nach vorn blickt.
    const laptop = setup({ devices: { cam: { facingMode: ["user"] } }, labels: { cam: "Integrierte Kamera" }, facing: { cam: "unknown" } });
    await laptop.scanner.start();
    expect(laptop.opened).toEqual([null]);
    expect(laptop.chosen).toEqual(["cam"]);
  });

  it("ersetzt beim ersten Start eine früher gemerkte Ultraweitwinkel-, Dual- oder Frontkamera", async () => {
    for (const remembered of ["ultra", "dual", "dualwide", "front"]) {
      const env = setup({ cameraId: remembered, devices: WEBKIT_ORDER, labels: WEBKIT_LABELS });
      await env.scanner.start();
      expect(env.opened).toEqual([remembered, "main"]);
      expect(env.chosen).toEqual(["main"]);
      expect(env.running.size).toBe(1);
      expect(env.scanner.state.get().cameraId).toBe("main");
      env.scanner.dispose();
    }
  });

  it("nimmt die Wahl des Browsers, wenn sich die Hauptkamera nicht öffnen lässt", async () => {
    const env = setup({ devices: WEBKIT_ORDER, labels: WEBKIT_LABELS });
    env.state.missing = ["main"];
    await env.scanner.start();
    expect(env.opened).toEqual([null, "main", null]);
    expect(env.scanner.state.get()).toMatchObject({ status: "running", cameraId: "triple" });
    expect(env.scanner.diagnostics().camera_choice).toBe("main_failed");
    expect(env.running.size).toBe(1);
  });

  it("öffnet eine gemerkte Hauptkamera direkt und liest dafür nicht einmal die Liste", async () => {
    const env = setup({ cameraId: "main", devices: WEBKIT_ORDER, labels: { ...WEBKIT_LABELS, main: "Rückseitige Kamera" } });
    const lists = () => env.state.lists;
    await env.scanner.start();
    expect(env.opened).toEqual(["main"]);
    expect(env.chosen).toEqual([]);
    expect(env.scanner.diagnostics().camera_choice).toBe("main_name");
    // Gelesen wird die Liste nur einmal, nach dem Start, für „Kamera wechseln“.
    await run(env, 100);
    expect(lists()).toBe(1);
  });
});

describe("Kamera ohne brauchbare Namen (Android)", () => {
  const ANDROID: Record<string, CameraCapabilities> = {
    wide: { facingMode: ["environment"], focusMode: ["manual"], zoom: { min: 1, max: 8 } },
    main: { facingMode: ["environment"], focusMode: ["manual", "single-shot", "continuous"], torch: true, zoom: { min: 1, max: 8 } },
    front: { facingMode: ["user"], focusMode: ["continuous"] },
  };
  const LABELS = { wide: "camera2 2, facing back", main: "camera2 0, facing back", front: "camera2 1, facing front" };
  /**
   * Firefox für Android (angenommene Namen, nicht am Gerät geprüft): Die Liste nennt keine Blickrichtung,
   * und die beiden Rückkameras heißen gleich lang; die Namen verraten also keine Hauptkamera.
   */
  const FIREFOX: Record<string, CameraCapabilities> = {
    back0: { facingMode: ["environment"] },
    front1: { facingMode: ["user"] },
    back2: { facingMode: ["environment"] },
  };
  const FIREFOX_LABELS = { back0: "Camera 0, Facing back, Orientation 90", front1: "Camera 1, Facing front, Orientation 270", back2: "Camera 2, Facing back, Orientation 90" };
  const FIREFOX_FACING = { back0: "unknown", front1: "unknown", back2: "unknown" } as const;

  it("wählt nach Fähigkeiten, wenn die Kamera des Browsers nicht taugt, und merkt die Wahl", async () => {
    const env = setup({ devices: ANDROID, labels: LABELS });
    await env.scanner.start();
    expect(env.scanner.state.get().cameraId).toBe("main");
    expect(env.chosen).toEqual(["main"]);
    expect(env.opened).not.toContain("front");
    expect(env.scanner.diagnostics().camera_choice).toBe("capabilities");
  });

  it("bleibt bei der gemerkten Rückkamera, ohne zu suchen", async () => {
    const env = setup({ cameraId: "main", devices: ANDROID, labels: LABELS });
    await env.scanner.start();
    expect(env.opened).toEqual(["main"]);
    expect(env.chosen).toEqual([]);
    expect(env.scanner.diagnostics().camera_choice).toBe("remembered");
  });

  it("ersetzt eine gemerkte Frontkamera (bis 0.7 merkte „Kamera wechseln“ auch sie)", async () => {
    const env = setup({ cameraId: "front", devices: ANDROID, labels: LABELS });
    await env.scanner.start();
    expect(env.opened[0]).toBe("front");
    expect(env.scanner.state.get().cameraId).toBe("main");
    expect(env.chosen).toEqual(["main"]);
    expect(env.running.size).toBe(1);
  });

  it("ersetzt eine gemerkte Frontkamera auch ohne Blickrichtung in der Liste (Firefox), an ihrer Spur oder an ihrem Namen", async () => {
    // Einmal meldet ihre Spur „user“, einmal meldet keine Kamera etwas über sich: Dann verrät sie der Name.
    for (const devices of [FIREFOX, { back0: {}, front1: {}, back2: {} }]) {
      const env = setup({ cameraId: "front1", devices, labels: FIREFOX_LABELS, facing: FIREFOX_FACING });
      await env.scanner.start();
      // Erst die gemerkte, dann, nachdem sie geschlossen ist, die Wahl des Browsers.
      expect(env.opened).toEqual(["front1", null]);
      expect(env.scanner.state.get()).toMatchObject({ status: "running", cameraId: "back0" });
      expect(env.chosen).toEqual(["back0"]);
      expect(env.scanner.diagnostics().camera_choice).toBe("browser");
      expect(env.running.size).toBe(1);
      expect(env.state.peak).toBe(1);
      env.scanner.dispose();
    }

    // Eine gemerkte Rückkamera bleibt: „Facing back“ klingt nicht nach vorn.
    const back = setup({ cameraId: "back2", devices: FIREFOX, labels: FIREFOX_LABELS, facing: FIREFOX_FACING });
    await back.scanner.start();
    expect(back.opened).toEqual(["back2"]);
    expect(back.chosen).toEqual([]);
    expect(back.scanner.diagnostics().camera_choice).toBe("remembered");
  });

  it("nimmt die einzige Rückkamera der Liste als Hauptkamera am kürzesten Namen, auch nach einer gemerkten Frontkamera (Chrome und Firefox)", async () => {
    // Nennt die Liste nur eine Rückkamera, verraten die Namen sie doch: „Wahl:“ zeigt dann die Hauptkamera,
    // erkannt am kürzesten Namen, bei jedem Start (Prüfliste 110a und 110b).
    const chrome = { devices: { main: ANDROID.main ?? {}, front: ANDROID.front ?? {} }, labels: { main: LABELS.main, front: LABELS.front } };
    const firefox = {
      devices: { back0: FIREFOX.back0 ?? {}, front1: FIREFOX.front1 ?? {} },
      labels: { back0: FIREFOX_LABELS.back0, front1: FIREFOX_LABELS.front1 },
      facing: { back0: "unknown", front1: "unknown" } as const,
    };
    for (const [browser, back, front] of [
      [chrome, "main", "front"],
      [firefox, "back0", "front1"],
    ] as const) {
      for (const remembered of [null, back, front]) {
        const env = setup({ ...browser, cameraId: remembered });
        await env.scanner.start();
        // Eine gemerkte Frontkamera ist zu, bevor die Rückkamera aufgeht.
        expect(env.opened).toEqual(remembered === null ? [null] : remembered === back ? [back] : [front, back]);
        expect(env.scanner.state.get()).toMatchObject({ status: "running", cameraId: back });
        expect(env.scanner.diagnostics().camera_choice).toBe("shortest_name");
        expect(env.running.size).toBe(1);
        expect(env.state.peak).toBe(1);
        // Gemerkt ist danach die Rückkamera, neu oder wie schon vorher.
        expect(env.chosen).toEqual(remembered === back ? [] : [back]);
        const kept = env.chosen.at(-1) ?? remembered;
        env.scanner.dispose();

        const again = setup({ ...browser, cameraId: kept });
        await again.scanner.start();
        expect(again.opened).toEqual([back]);
        expect(again.chosen).toEqual([]);
        expect(again.scanner.diagnostics().camera_choice).toBe("shortest_name");
        expect(again.state.peak).toBe(1);
        again.scanner.dispose();
      }
    }
  });

  it("ersetzt sie ebenso am iPhone vor iOS 17, wenn die kürzesten Namen gleich lang sind", async () => {
    // Angenommene Namen: Haupt- und Frontkamera heißen gleich lang, und keiner klingt nach vorn. Erst die Spur verrät sie.
    const devices = { dual: { facingMode: ["environment"] }, main: { facingMode: ["environment"] }, front: { facingMode: ["user"] } };
    const labels = { dual: "背面デュアルカメラ", main: "背面カメラ", front: "前面カメラ" };
    const env = setup({ appleMobile: true, cameraId: "front", devices, labels, facing: { dual: "unknown", main: "unknown", front: "unknown" } });
    await env.scanner.start();
    // Es gilt die Wahl des Browsers (in der Nachbildung die zuerst genannte Kamera), wie ohne gemerkte.
    expect(env.opened).toEqual(["front", null]);
    expect(env.scanner.state.get()).toMatchObject({ status: "running", cameraId: "dual" });
    expect(env.chosen).toEqual(["dual"]);
    expect(env.running.size).toBe(1);
    expect(env.state.peak).toBe(1);
  });

  it("lässt einen Laptop mit nur einer Kamera bei ihr, auch wenn sie nach vorn blickt", async () => {
    // Nach vorn blickt sie laut Liste, nur laut ihrer Spur oder nur laut Namen.
    const laptops: [CameraInfo["facing"], CameraCapabilities, string][] = [
      ["front", { facingMode: ["user"] }, "Integrierte Kamera"],
      ["unknown", { facingMode: ["user"] }, "Integrierte Kamera"],
      ["unknown", {}, "FaceTime HD Camera"],
    ];
    for (const [facing, capabilities, label] of laptops) {
      const env = setup({ cameraId: "cam", devices: { cam: capabilities }, labels: { cam: label }, facing: { cam: facing } });
      await env.scanner.start();
      expect(env.opened).toEqual(["cam"]);
      expect(env.scanner.state.get()).toMatchObject({ status: "running", cameraId: "cam" });
      expect(env.chosen).toEqual([]);
      env.scanner.dispose();
    }
  });
});

describe("Auswertung", () => {
  it("meldet einen Code einmal und ignoriert ihn, solange er im Bild bleibt", async () => {
    const env = setup();
    await env.scanner.start();
    env.state.visibleCodes = [PACKAGE];
    await run(env, 3_000);
    expect(env.scans).toEqual([{ kind: "package", package_id: "A2B3C" }]);

    // Zwei Sekunden nicht zu sehen: Danach zählt er wieder.
    env.state.visibleCodes = [];
    await run(env, 2_100);
    env.state.visibleCodes = [PACKAGE];
    await run(env, 300);
    expect(env.scans).toHaveLength(2);
  });

  it("ordnet selbst ein, was er sieht, und meldet von mehreren Codes nur den in der Bildmitte", async () => {
    const env = setup();
    await env.scanner.start();
    env.state.visibleCodes = [ZONE];
    await run(env, 200);
    expect(env.scans).toEqual([{ kind: "zone", zone_id: "3f2b8c1e-5a47-4d09-9b6e-0c1d2e3f4a5b" }]);

    // Ein Etikett am Rand, der Produkt-Barcode näher an der Mitte: Solange beide im Bild sind, zählt nur der Barcode.
    env.state.visibleCodes = [at(PACKAGE, 60, 60), at(PRODUCT, 400, 400)];
    await run(env, 3_000);
    expect(env.scans).toEqual([
      { kind: "zone", zone_id: "3f2b8c1e-5a47-4d09-9b6e-0c1d2e3f4a5b" },
      { kind: "product", barcode: "4006381333931" },
    ]);
  });

  it("löst beim Wegziehen der Packung keinen zweiten Vorgang aus", async () => {
    const env = setup();
    await env.scanner.start();
    // Das Etikett in der Mitte, daneben der Barcode derselben Packung.
    env.state.visibleCodes = [at(PRODUCT, 700, 400), at(PACKAGE, 400, 400)];
    await run(env, 1_500);
    expect(env.scans).toEqual([{ kind: "package", package_id: "A2B3C" }]);

    // Beim Wegziehen wandert der Barcode allein durch die Bildmitte.
    env.state.visibleCodes = [at(PRODUCT, 400, 400)];
    await run(env, 1_500);
    expect(env.scans).toHaveLength(1);

    // Wer danach bewusst auf ihn zielt, wird bedient.
    await run(env, 1_000);
    expect(env.scans).toEqual([
      { kind: "package", package_id: "A2B3C" },
      { kind: "product", barcode: "4006381333931" },
    ]);
  });

  it("sperrt einen gemeldeten Code weiter, auch wenn inzwischen auf einen anderen gezielt wurde", async () => {
    const env = setup();
    await env.scanner.start();
    // Eingelagert; das Produkt bleibt am Bildrand liegen, während ein Etikett gescannt wird.
    env.state.visibleCodes = [at(PRODUCT, 400, 400)];
    await run(env, 300);
    env.state.visibleCodes = [at(PRODUCT, 700, 400), at(PACKAGE, 400, 400)];
    await run(env, 300);
    expect(env.scans).toHaveLength(2);

    // Das Etikett ist weg, das Produkt liegt noch da: Es wird nicht noch einmal eingelagert.
    env.state.visibleCodes = [at(PRODUCT, 400, 400)];
    await run(env, 5_000);
    expect(env.scans).toHaveLength(2);
  });

  it("meldet fremde Codes erst nach einer halben Sekunde und nie neben etwas Bekanntem", async () => {
    const env = setup();
    await env.scanner.start();
    const foreign = { rawValue: "https://example.org/aktion", format: "qr_code", center: { x: 400, y: 400 }, side: 200 } satisfies DetectedCode;

    // Der Werbe-QR wird zuerst lesbar, der Barcode daneben einen Augenblick später.
    env.state.visibleCodes = [foreign];
    await run(env, 300);
    expect(env.scans).toEqual([]);
    env.state.visibleCodes = [foreign, at(PRODUCT, 700, 400)];
    await run(env, 300);
    expect(env.scans).toEqual([{ kind: "product", barcode: "4006381333931" }]);

    // Beim Wegziehen bleibt der fremde Code allein im Bild: keine Fehlermeldung.
    env.state.visibleCodes = [foreign];
    await run(env, 1_500);
    expect(env.scans).toHaveLength(1);

    // Auch nicht, nachdem der Dialog zum Einlagern lange offen war.
    env.state.visibleCodes = [foreign, at(PRODUCT, 700, 400)];
    await run(env, 200);
    env.scanner.pause();
    await run(env, 5_000);
    env.scanner.resume();
    env.state.visibleCodes = [foreign];
    await run(env, 1_500);
    expect(env.scans).toHaveLength(1);

    // Ein fremder Code allein wird gemeldet, sobald er eine halbe Sekunde zu sehen war.
    env.state.visibleCodes = [];
    await run(env, 2_500);
    env.state.visibleCodes = [foreign];
    await run(env, 400);
    expect(env.scans).toHaveLength(1);
    await run(env, 300);
    expect(env.scans).toEqual([
      { kind: "product", barcode: "4006381333931" },
      { kind: "unknown", raw: "https://example.org/aktion", format: "qr_code" },
    ]);
  });

  it("wertet nichts aus, solange angehalten ist, und meldet danach nicht sofort denselben Code", async () => {
    const env = setup();
    await env.scanner.start();
    env.state.visibleCodes = [PRODUCT];
    await run(env, 200);
    expect(env.scans).toHaveLength(1);

    // Der Dialog für das MHD ist offen; das Produkt liegt weiter vor der Kamera.
    env.scanner.pause();
    const before = env.state.detections;
    await run(env, 5_000);
    expect(env.state.detections).toBe(before);
    env.scanner.resume();
    await run(env, 1_000);
    expect(env.scans).toHaveLength(1);

    // Erst weglegen, dann wieder zeigen: jetzt zählt er.
    env.state.visibleCodes = [];
    await run(env, 2_100);
    env.state.visibleCodes = [PRODUCT];
    await run(env, 200);
    expect(env.scans).toHaveLength(2);
  });

  it("wechselt auf die mitgelieferte Erkennung, wenn die eingebaute wiederholt versagt", async () => {
    const env = setup({ engine: "native" });
    await env.scanner.start();
    expect(env.scanner.state.get().engine).toBe("native");
    env.state.detectFails = true;
    env.state.visibleCodes = [PACKAGE];
    await run(env, 1_000);
    expect(env.state.fallbacks).toBe(1);
    expect(env.scanner.state.get()).toMatchObject({ status: "running", engine: "worker" });
    expect(env.scans).toEqual([{ kind: "package", package_id: "A2B3C" }]);
  });

  it("überlebt einen Fehler in der Auswertung eines Scans", async () => {
    const env = setup();
    const error = vi.spyOn(console, "error").mockImplementation(() => undefined);
    let calls = 0;
    const scanner = new Scanner({
      video: env.video,
      cameraId: null,
      onScan: () => {
        calls += 1;
        throw new Error("kaputt");
      },
      deps: (env.scanner as unknown as { deps: ScannerOptions["deps"] }).deps,
    });
    await scanner.start();
    env.state.visibleCodes = [PACKAGE];
    await run(env, 300);
    env.state.visibleCodes = [PRODUCT];
    await run(env, 300);
    expect(calls).toBe(2);
    expect(error).toHaveBeenCalled();
    scanner.dispose();
  });
});

describe("Nach einem Dialog", () => {
  /** Der Barcode löst den Dialog aus, der Dialog ist eine Weile offen, dann zu. */
  async function scanThroughDialog(env: ReturnType<typeof setup>, openMs = 5_000): Promise<void> {
    await env.scanner.start();
    env.state.visibleCodes = [PRODUCT];
    await run(env, 200);
    expect(env.scans).toEqual([{ kind: "product", barcode: "4006381333931" }]);
    env.scanner.pause();
    await run(env, openMs);
    env.scanner.resume();
  }

  it("öffnet ihn nicht von selbst wieder, solange der Barcode im Bild bleibt, und sagt, was hilft", async () => {
    const env = setup();
    await scanThroughDialog(env);
    await run(env, 10_000);
    expect(env.scans).toHaveLength(1);
    expect(env.scanner.state.get().rescan).toBe(true);
    // Kurze Aussetzer der Erkennung bei ruhig gehaltenem Code zählen nicht als Wegschwenken.
    for (let dropout = 0; dropout < 5; dropout += 1) {
      env.state.visibleCodes = [];
      await run(env, 600);
      env.state.visibleCodes = [PRODUCT];
      await run(env, 300);
    }
    expect(env.scans).toHaveLength(1);
  });

  it("zählt denselben Barcode wieder, sobald er kurz nicht zu sehen war; der Hinweis geht", async () => {
    const env = setup();
    await scanThroughDialog(env);
    await run(env, 1_000);
    expect(env.scanner.state.get().rescan).toBe(true);
    env.state.visibleCodes = [];
    await run(env, RESCAN_GAP_MS);
    expect(env.scanner.state.get().rescan).toBe(false);
    env.state.visibleCodes = [PRODUCT];
    await run(env, 200);
    expect(env.scans).toEqual([
      { kind: "product", barcode: "4006381333931" },
      { kind: "product", barcode: "4006381333931" },
    ]);
    expect(RESCAN_GAP_MS).toBeLessThanOrEqual(1_000);
  });

  it("lässt ein Etikett (es bucht ohne Rückfrage) nach dem Dialog erst nach zwei Sekunden wieder zählen", async () => {
    const env = setup();
    await env.scanner.start();
    env.state.visibleCodes = [PACKAGE];
    await run(env, 200);
    env.scanner.pause();
    await run(env, 5_000);
    env.scanner.resume();
    await run(env, 1_000);
    expect(env.scanner.state.get().rescan).toBe(false);
    env.state.visibleCodes = [];
    await run(env, 1_000);
    env.state.visibleCodes = [PACKAGE];
    await run(env, 500);
    expect(env.scans).toHaveLength(1);
    env.state.visibleCodes = [];
    await run(env, 2_100);
    env.state.visibleCodes = [PACKAGE];
    await run(env, 200);
    expect(env.scans).toHaveLength(2);
  });

  it("startet das Video wieder, wenn das System es angehalten hat (iOS nach der Tastatur)", async () => {
    const env = setup();
    await env.scanner.start();
    env.state.visibleCodes = [PRODUCT];
    await run(env, 200);
    env.scanner.pause();
    // Im Dialog öffnet sich die Tastatur; iOS hält das Video an, das Bild steht.
    env.state.systemPaused = true;
    await run(env, 5_000);
    const plays = env.state.plays;
    env.scanner.resume();
    expect(env.state.plays).toBe(plays + 1);
    // Es läuft wieder: Ein anderer Code wird erkannt, ohne dass die Kamera neu geöffnet wird.
    env.state.visibleCodes = [PACKAGE];
    await run(env, 300);
    expect(env.scans).toEqual([
      { kind: "product", barcode: "4006381333931" },
      { kind: "package", package_id: "A2B3C" },
    ]);
    expect(env.opened).toHaveLength(1);
  });

  it("öffnet die Kamera neu, wenn trotzdem keine neuen Bilder kommen; was gesperrt war, bleibt gesperrt", async () => {
    const env = setup();
    await scanThroughDialog(env);
    // Das letzte Bild steht, und es zeigt noch den Barcode von eben.
    env.state.frozen = true;
    await run(env, STALL_RESTART_MS - 500);
    expect(env.opened).toHaveLength(1);
    await run(env, 1_000);
    expect(env.opened).toHaveLength(2);
    expect(env.running.size).toBe(1);
    await vi.waitFor(() => expect(env.scanner.state.get().status).toBe("running"));
    // Das neue Bild zeigt noch denselben Barcode: kein neuer Dialog. Ein anderer Code zählt.
    await run(env, 2_000);
    expect(env.scans).toHaveLength(1);
    env.state.visibleCodes = [PACKAGE];
    await run(env, 300);
    expect(env.scans).toHaveLength(2);

    // Steht es gleich wieder, wird nicht ständig neu geöffnet: frühestens 15 Sekunden später.
    env.state.frozen = true;
    await run(env, STALL_RESTART_MS + 1_000);
    expect(env.opened).toHaveLength(2);
    await run(env, STALL_RESTART_SPACING_MS);
    expect(env.opened).toHaveLength(3);
  });

  it("öffnet nicht neu, solange seit dem Öffnen noch nie ein Bild kam", async () => {
    const env = setup();
    env.state.frozen = true;
    const open = env.scanner.start();
    // `openCamera` taut die Kamera auf; diese hier liefert trotzdem nie ein Bild.
    await open;
    env.state.frozen = true;
    await run(env, 30_000);
    expect(env.opened).toHaveLength(1);
  });
});

describe("Wiederholungen", () => {
  it("ignoriert denselben Wert zwei Sekunden lang, gerechnet ab der letzten Sichtung", () => {
    const deduper = new ScanDeduper();
    expect(deduper.accept("a", 0)).toBe(true);
    expect(deduper.accept("a", 1_900)).toBe(false);
    expect(deduper.accept("a", 3_800)).toBe(false);
    expect(deduper.accept("b", 3_900)).toBe(true);
    expect(deduper.accept("a", 5_800)).toBe(true);
    deduper.forget("a");
    expect(deduper.accept("a", 5_900)).toBe(true);
    // Nach einer Pause (hier von 6 s bis 20 s) gilt als gerade gesehen, was davor im Bild war.
    deduper.refresh(20_000, 6_000);
    expect(deduper.accept("a", 21_000)).toBe(false);
    expect(deduper.accept("a", 23_100)).toBe(true);
  });

  it("hält nach einer Pause nur gesperrt, was beim Anhalten noch im Bild war", () => {
    const deduper = new ScanDeduper();
    expect(deduper.accept("alt", 0)).toBe(true);
    expect(deduper.accept("im-bild", 9_000)).toBe(true);
    // Der Dialog öffnet sich bei 10 s und schließt bei 30 s.
    deduper.refresh(30_000, 10_000);
    // Was beim Öffnen noch vor der Kamera lag, bleibt gesperrt ...
    expect(deduper.accept("im-bild", 30_100)).toBe(false);
    // ... was schon lange weg war, zählt sofort wieder.
    expect(deduper.accept("alt", 30_100)).toBe(true);
  });

  it("stellt zurück, was beim Melden eines anderen Codes mit im Bild war, ohne die Frist zu verlängern", () => {
    const deduper = new ScanDeduper();
    deduper.hold("b", 1_000);
    expect(deduper.check("b", 1_500)).toBe("held");
    expect(deduper.check("b", 2_900)).toBe("held");
    // Die Frist läuft ab der Zurückstellung, nicht ab der letzten Sichtung.
    expect(deduper.check("b", 3_000)).toBe("new");
    expect(deduper.check("b", 3_100)).toBe("repeat");

    // Ein schon gemeldeter Wert bleibt über die Frist hinaus gesperrt, solange er im Bild ist.
    expect(deduper.check("c", 10_000)).toBe("new");
    deduper.hold("c", 10_100);
    expect(deduper.check("c", 11_900)).toBe("held");
    expect(deduper.check("c", 12_200)).toBe("repeat");

    // Eine Sichtung am Rand hält nur schon Gemeldetes gesperrt.
    deduper.see("d", 20_000);
    expect(deduper.check("d", 20_100)).toBe("new");
    deduper.see("d", 21_900);
    expect(deduper.check("d", 23_000)).toBe("repeat");

    deduper.hold("e", 30_000);
    deduper.forget("e");
    expect(deduper.check("e", 30_100)).toBe("new");
  });
});

describe("Rückmeldung", () => {
  class FakeAudioContext {
    static instances: FakeAudioContext[] = [];
    state = "suspended";
    currentTime = 0;
    destination = {};
    started = 0;
    constructor() {
      FakeAudioContext.instances.push(this);
    }
    resume() {
      this.state = "running";
      return Promise.resolve();
    }
    suspend() {
      this.state = "suspended";
      return Promise.resolve();
    }
    createOscillator() {
      return { type: "sine", frequency: { value: 0 }, connect: () => undefined, start: () => (this.started += 1), stop: () => undefined };
    }
    createGain() {
      return { gain: { setValueAtTime: () => undefined, exponentialRampToValueAtTime: () => undefined }, connect: () => undefined };
    }
  }

  it("gibt Ton erst nach der ersten Berührung und nur, wenn er eingeschaltet ist; Vibration nur, wo es sie gibt", async () => {
    vi.stubGlobal("AudioContext", FakeAudioContext);
    const vibrate = vi.fn();
    // Ohne navigator.vibrate (Safari) passiert nichts und nichts wirft.
    expect(() => playFeedback("success", { sound: true, vibration: true })).not.toThrow();
    Object.defineProperty(navigator, "vibrate", { configurable: true, value: vibrate });

    playFeedback("success", { sound: true, vibration: true });
    // Noch nicht entsperrt: kein Ton, aber Vibration.
    expect(FakeAudioContext.instances.reduce((sum, context) => sum + context.started, 0)).toBe(0);
    expect(vibrate).toHaveBeenCalledTimes(1);

    // Die erste Berührung entsperrt; solange nicht gescannt wird, ruht die Tonausgabe wieder.
    unlockAudio();
    const context = FakeAudioContext.instances[0];
    expect(context?.state).toBe("running");
    await Promise.resolve();
    await Promise.resolve();
    expect(context?.state).toBe("suspended");
    setFeedbackActive(true);
    expect(context?.state).toBe("running");
    playFeedback("success", { sound: true, vibration: false });
    expect(context?.started).toBe(2);
    playFeedback("error", { sound: false, vibration: true });
    expect(context?.started).toBe(2);
    expect(vibrate).toHaveBeenLastCalledWith([80, 60, 80]);

    // Am iPhone hält das System den Ton im Hintergrund an: Vor dem nächsten Ton wird er wieder aufgenommen.
    if (context) {
      context.state = "interrupted";
    }
    playFeedback("notice", { sound: true, vibration: false });
    expect(context?.state).toBe("running");
    expect(context?.started).toBe(3);
    setFeedbackActive(false);
    expect(context?.state).toBe("suspended");
    Reflect.deleteProperty(navigator, "vibrate");
    vi.unstubAllGlobals();
  });
});

describe("Mindestgröße eines Etiketts im Bild", () => {
  /** Derselbe Code mit einer anderen Kantenlänge im ausgewerteten Ausschnitt (800 Bildpunkte Kante). */
  const sized = (code: DetectedCode, side: number): DetectedCode => ({ ...code, side });
  // 7 % von 800 Bildpunkten sind 56.
  const SMALL = 55;
  const BIG = 57;

  it("meint mit Zoom denselben Abstand: Bei 2× muss das Etikett im Bild doppelt so groß sein", async () => {
    const env = setup({ appleMobile: true, devices: { cam: { facingMode: ["environment"], zoom: { min: 1, max: 10, step: 0.1 } } } });
    await env.scanner.start();
    expect(env.scanner.state.get().zoom?.value).toBe(2);
    // 10 % des Ausschnitts: ohne Zoom genug, mit 2× (das Etikett im Regal dahinter) nicht.
    env.state.visibleCodes = [sized(at(PACKAGE, 400, 400), 80)];
    await run(env, 1_000);
    expect(env.scans).toEqual([]);
    expect(env.scanner.state.get().too_small).toBe(true);
    // Zurück auf 1×: Jetzt zählt es.
    await env.scanner.setZoom(1);
    await run(env, 200);
    expect(env.scans).toEqual([{ kind: "package", package_id: "A2B3C" }]);
  });

  it("bucht ein zu kleines Etikett nicht und zeigt „Näher ran“; beim Näherkommen zählt es sofort", async () => {
    const env = setup();
    await env.scanner.start();
    env.state.visibleCodes = [sized(at(PACKAGE, 400, 400), SMALL)];
    await run(env, 3_000);
    expect(env.scans).toEqual([]);
    expect(env.scanner.state.get().too_small).toBe(true);

    // Näher: Jetzt misst die Kante mehr als 7 % des Ausschnitts. Es galt bisher als nicht gesehen.
    env.state.visibleCodes = [sized(at(PACKAGE, 400, 400), BIG)];
    await run(env, 100);
    expect(env.scans).toEqual([{ kind: "package", package_id: "A2B3C" }]);
    await run(env, 700);
    expect(env.scanner.state.get().too_small).toBe(false);
  });

  it("nimmt den Hinweis kurz nach dem Verschwinden des Etiketts zurück", async () => {
    const env = setup();
    await env.scanner.start();
    env.state.visibleCodes = [sized(at(ZONE, 400, 400), SMALL)];
    await run(env, 300);
    expect(env.scanner.state.get().too_small).toBe(true);
    env.state.visibleCodes = [];
    await run(env, 500);
    expect(env.scanner.state.get().too_small).toBe(true);
    await run(env, 300);
    expect(env.scanner.state.get().too_small).toBe(false);
    expect(env.scans).toEqual([]);
  });

  it("lässt ein kleines Etikett im Hintergrund in Ruhe, wenn ein anderer gültiger Code im Bild ist", async () => {
    const env = setup();
    await env.scanner.start();
    // Das Etikett im Regal liegt sogar näher an der Bildmitte als der Barcode in der Hand.
    env.state.visibleCodes = [sized(at(PACKAGE, 400, 400), SMALL), at(PRODUCT, 600, 400)];
    await run(env, 3_000);
    expect(env.scans).toEqual([{ kind: "product", barcode: "4006381333931" }]);
    expect(env.scanner.state.get().too_small).toBe(false);

    // Der Barcode ist weg, das Etikett kommt näher: Es war nicht zurückgestellt, nur nicht gezählt.
    env.state.visibleCodes = [sized(at(PACKAGE, 400, 400), BIG)];
    await run(env, 100);
    expect(env.scans).toHaveLength(2);
  });

  it("gilt nicht für Produkt-Barcodes und nicht für fremde Codes", async () => {
    const env = setup();
    await env.scanner.start();
    env.state.visibleCodes = [sized(at(PRODUCT, 400, 400), 10)];
    await run(env, 200);
    expect(env.scans).toEqual([{ kind: "product", barcode: "4006381333931" }]);
    expect(env.scanner.state.get().too_small).toBe(false);
  });

  it("zählt ein Etikett, dessen Größe sich nicht messen lässt", async () => {
    const env = setup();
    await env.scanner.start();
    env.state.visibleCodes = [{ ...PACKAGE, center: null, side: null }];
    await run(env, 200);
    expect(env.scans).toEqual([{ kind: "package", package_id: "A2B3C" }]);
  });

  it("zeigt den Hinweis nicht für ein eben gescanntes Etikett, das weggezogen wird, und bucht es nicht noch einmal", async () => {
    const env = setup();
    await env.scanner.start();
    env.state.visibleCodes = [sized(at(PACKAGE, 400, 400), 200)];
    await run(env, 300);
    expect(env.scans).toHaveLength(1);
    // Die Packung wandert weg, das Etikett wird kleiner, bleibt aber im Bild.
    env.state.visibleCodes = [sized(at(PACKAGE, 400, 400), 30)];
    await run(env, 4_000);
    expect(env.scanner.state.get().too_small).toBe(false);
    // Kommt es wieder näher, ohne zwischendurch verschwunden zu sein, ist es dasselbe Etikett.
    env.state.visibleCodes = [sized(at(PACKAGE, 400, 400), 200)];
    await run(env, 500);
    expect(env.scans).toHaveLength(1);
  });

  it("zeigt den Hinweis auch, wenn daneben nur ein fremder Code liegt, und meldet den fremden nicht", async () => {
    const env = setup();
    await env.scanner.start();
    const foreign = { rawValue: "https://example.org/aktion", format: "qr_code", center: { x: 420, y: 400 }, side: 200 } satisfies DetectedCode;
    env.state.visibleCodes = [foreign, sized(at(ZONE, 600, 400), SMALL)];
    await run(env, 2_000);
    expect(env.scans).toEqual([]);
    expect(env.scanner.state.get().too_small).toBe(true);
  });
});
