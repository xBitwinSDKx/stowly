/**
 * Wahl der Kamera am Namen (seit 0.8.0) und nach Fähigkeiten (docs/recherche.md, Abschnitt 1).
 * Die Werte unten sind die, die iPhones und Android-Geräte der Recherche nach melden; an echten
 * Geräten geprüft ist die Auswahl nicht. Die englischen Namen sind die von WebKit; die spanischen
 * stehen für eine Sprache, die die feste Liste nicht kennt.
 */
import { describe, expect, it } from "vitest";

import {
  APPLE_START_ZOOM,
  backCameras,
  findBestBackCamera,
  findMainCamera,
  isFrontName,
  isMainCameraName,
  isMultiLensCamera,
  MAIN_CAMERA_NAMES,
  scoreCamera,
  shouldLookForBetterCamera,
  startZoom,
  type CameraCapabilities,
  type CameraInfo,
  type OpenCamera,
} from "./camera";

const back = ["environment"];

// iPhone Pro: Die Mehrfachkamera zählt den Zoom ab dem Ultraweitwinkel und stellt dank ihm ab 2 cm scharf.
const IPHONE_TRIPLE: CameraCapabilities = { facingMode: back, zoom: { min: 0.5, max: 10 }, focusDistance: { min: 0.02, max: 1 }, torch: true };
const IPHONE_WIDE: CameraCapabilities = { facingMode: back, zoom: { min: 1, max: 10 }, focusDistance: { min: 0.15, max: 1 }, torch: true };
const IPHONE_ULTRA_WIDE: CameraCapabilities = { facingMode: back, zoom: { min: 1, max: 10 }, focusDistance: { min: 0.02, max: 1 }, torch: true };
const IPHONE_TELE: CameraCapabilities = { facingMode: back, zoom: { min: 1, max: 10 }, focusDistance: { min: 0.8, max: 1 }, torch: true };
const IPHONE_FRONT: CameraCapabilities = { facingMode: ["user"], zoom: { min: 1, max: 4 } };
// Android: Die Hauptkamera hat Dauerfokus und Taschenlampe, die Weitwinkel-Linse einen festen Fokus.
const ANDROID_MAIN: CameraCapabilities = { facingMode: back, focusMode: ["manual", "single-shot", "continuous"], torch: true, zoom: { min: 1, max: 8 } };
const ANDROID_WIDE_FIXED: CameraCapabilities = { facingMode: back, focusMode: ["manual"], zoom: { min: 1, max: 8 } };
const WEBCAM: CameraCapabilities = {};

describe("Bewertung", () => {
  it("erkennt die Mehrfachkamera, die selbstständig die Linse wechselt", () => {
    expect(isMultiLensCamera(IPHONE_TRIPLE)).toBe(true);
    expect([IPHONE_WIDE, IPHONE_ULTRA_WIDE, IPHONE_TELE, ANDROID_MAIN, WEBCAM].map(isMultiLensCamera)).toEqual([false, false, false, false, false]);
  });

  it("zieht am iPhone die feste Hauptkamera allen anderen vor", () => {
    const ranked = [
      ["triple", IPHONE_TRIPLE],
      ["wide", IPHONE_WIDE],
      ["ultra", IPHONE_ULTRA_WIDE],
      ["tele", IPHONE_TELE],
      ["front", IPHONE_FRONT],
    ] as const;
    const order = [...ranked].sort((a, b) => scoreCamera(b[1]) - scoreCamera(a[1])).map(([name]) => name);
    expect(order).toEqual(["wide", "ultra", "tele", "triple", "front"]);
  });

  it("zieht auf Android die Kamera mit Dauerfokus und Taschenlampe vor", () => {
    expect(scoreCamera(ANDROID_MAIN)).toBeGreaterThan(scoreCamera(ANDROID_WIDE_FIXED));
  });

  it("sucht nur dann nach einer besseren Kamera, wenn die geöffnete erkennbar ungeeignet ist", () => {
    expect(shouldLookForBetterCamera(IPHONE_TRIPLE)).toBe(true);
    expect(shouldLookForBetterCamera(IPHONE_ULTRA_WIDE)).toBe(true);
    expect(shouldLookForBetterCamera(IPHONE_TELE)).toBe(true);
    expect(shouldLookForBetterCamera(ANDROID_WIDE_FIXED)).toBe(true);
    expect(shouldLookForBetterCamera(IPHONE_WIDE)).toBe(false);
    expect(shouldLookForBetterCamera(ANDROID_MAIN)).toBe(false);
    // Eine Kamera, die nichts über sich verrät, bleibt: Es gibt nichts, wonach sich wählen ließe.
    expect(shouldLookForBetterCamera(WEBCAM)).toBe(false);
    expect(shouldLookForBetterCamera(IPHONE_FRONT)).toBe(false);
  });
});

function fakeDevices(devices: Record<string, CameraCapabilities>, broken: string[] = [], labels: Record<string, string> = {}) {
  const opened: (string | null)[] = [];
  const running = new Set<string>();
  const first = Object.keys(devices)[0] ?? "";
  const open = async (deviceId: string | null): Promise<OpenCamera> => {
    opened.push(deviceId);
    const id = deviceId ?? first;
    if (broken.includes(id)) {
      throw new Error("lässt sich nicht öffnen");
    }
    running.add(id);
    const track = { label: labels[id] ?? "", stop: () => running.delete(id) } as unknown as MediaStreamTrack;
    const stream = { getTracks: () => [track] } as unknown as MediaStream;
    return { stream, track, deviceId: id, capabilities: devices[id] ?? {} };
  };
  const list = async (): Promise<CameraInfo[]> =>
    Object.entries(devices).map(([deviceId, capabilities]) => ({
      deviceId,
      label: labels[deviceId] ?? "",
      facing: capabilities.facingMode?.includes("user") ? "front" : capabilities.facingMode?.includes("environment") ? "back" : "unknown",
    }));
  return { open, list, opened, running };
}

describe("Suche nach der besten Rückkamera", () => {
  it("wählt am iPhone Pro statt der Dreifachkamera die feste Hauptkamera", async () => {
    const devices = fakeDevices({ front: IPHONE_FRONT, triple: IPHONE_TRIPLE, wide: IPHONE_WIDE, ultra: IPHONE_ULTRA_WIDE, tele: IPHONE_TELE });
    const current = await devices.open("triple");
    const best = await findBestBackCamera(current, () => true, devices.open, devices.list);
    expect(best.deviceId).toBe("wide");
    // Die Frontkamera wird gar nicht erst geöffnet, und am Ende läuft nur die gewählte.
    expect(devices.opened).not.toContain("front");
    expect([...devices.running]).toEqual(["wide"]);
  });

  it("bleibt bei der geöffneten Kamera, wenn keine andere besser ist", async () => {
    const devices = fakeDevices({ main: ANDROID_MAIN, wide: ANDROID_WIDE_FIXED, front: IPHONE_FRONT });
    const current = await devices.open("main");
    const best = await findBestBackCamera(current, () => true, devices.open, devices.list);
    expect(best.deviceId).toBe("main");
    expect([...devices.running]).toEqual(["main"]);
  });

  it("überspringt Kameras, die sich nicht öffnen lassen", async () => {
    const devices = fakeDevices({ wide: ANDROID_WIDE_FIXED, depth: {}, main: ANDROID_MAIN }, ["depth"]);
    const current = await devices.open("wide");
    const best = await findBestBackCamera(current, () => true, devices.open, devices.list);
    expect(best.deviceId).toBe("main");
  });

  it("nimmt bei gleicher Bewertung die Kamera mit dem kürzeren Namen, nicht die zuerst genannte (seit 0.8.0)", async () => {
    // Hauptkamera und Dual-Kamera melden dieselben Fähigkeiten; WebKit nennt die Dual-Kamera zuerst.
    const devices = fakeDevices({ triple: IPHONE_TRIPLE, dual: IPHONE_WIDE, wide: IPHONE_WIDE }, [], { triple: "Back Triple Camera", dual: "Back Dual Camera", wide: "Back Camera" });
    const current = await devices.open("triple");
    expect((await findBestBackCamera(current, () => true, devices.open, devices.list)).deviceId).toBe("wide");

    // Ohne Namen bleibt es bei der zuerst gefundenen.
    const nameless = fakeDevices({ triple: IPHONE_TRIPLE, dual: IPHONE_WIDE, wide: IPHONE_WIDE });
    const first = await nameless.open("triple");
    expect((await findBestBackCamera(first, () => true, nameless.open, nameless.list)).deviceId).toBe("dual");
  });

  it("öffnet die Rückkameras vor denen ohne bekannte Blickrichtung (seit 0.8.0)", async () => {
    // Vier Kameras ohne Blickrichtung (etwa Tiefensensoren) vor der Hauptkamera: Sie würden die Proben aufbrauchen.
    const devices = fakeDevices({ wide: ANDROID_WIDE_FIXED, ext1: {}, ext2: {}, ext3: {}, ext4: {}, main: ANDROID_MAIN });
    const current = await devices.open("wide");
    const best = await findBestBackCamera(current, () => true, devices.open, devices.list);
    expect(best.deviceId).toBe("main");
    expect(devices.opened.slice(0, 2)).toEqual(["wide", "main"]);
  });

  it("öffnet nichts weiter, wenn es keine Kandidatin gibt oder die Ansicht verlassen wurde", async () => {
    const single = fakeDevices({ only: IPHONE_TRIPLE });
    const current = await single.open("only");
    expect(await findBestBackCamera(current, () => true, single.open, single.list)).toBe(current);

    const devices = fakeDevices({ triple: IPHONE_TRIPLE, wide: IPHONE_WIDE });
    const opened = await devices.open("triple");
    expect(await findBestBackCamera(opened, () => false, devices.open, devices.list)).toBe(opened);
    expect(devices.opened).toEqual(["triple"]);
  });
});

/** Kameras, wie `listCameras` sie liefert. */
function cameras(labels: string[], facing: (label: string) => CameraInfo["facing"] = (label) => (/front|frontal/i.test(label) ? "front" : "back")): CameraInfo[] {
  return labels.map((label, index) => ({ deviceId: `id${String(index)}`, label, facing: facing(label) }));
}

/** Ein iPhone Pro, Kameras in der Reihenfolge von WebKit: Triple, Dual Wide, Ultra Wide, Dual, Hauptkamera, Tele, vorn. */
const WEBKIT = ["Back Triple Camera", "Back Dual Wide Camera", "Back Ultra Wide Camera", "Back Dual Camera", "Back Camera", "Back Telephoto Camera", "Front Camera"];
const OTHER_LANGUAGE = [
  "Cámara trasera triple",
  "Cámara trasera dual gran angular",
  "Cámara trasera ultra gran angular",
  "Cámara trasera dual",
  "Cámara trasera",
  "Cámara trasera teleobjetivo",
  "Cámara frontal",
];

describe("Hauptkamera am Namen (seit 0.8.0)", () => {
  it("kennt die festen Namen, ohne Rücksicht auf Groß- und Kleinschreibung und Leerzeichen", () => {
    expect(MAIN_CAMERA_NAMES).toEqual(expect.arrayContaining(["Back Camera", "Rückkamera", "Kamera auf der Rückseite", "Rückseitige Kamera"]));
    for (const name of MAIN_CAMERA_NAMES) {
      expect(isMainCameraName(name)).toBe(true);
    }
    expect(isMainCameraName("  back  camera ")).toBe(true);
    expect(isMainCameraName("RÜCKSEITIGE KAMERA")).toBe(true);
    for (const other of ["Back Dual Camera", "Back Ultra Wide Camera", "Rückseitige Dual-Kamera", "Rückseitige Ultraweitwinkel-Kamera", "Front Camera", "", null, undefined]) {
      expect(isMainCameraName(other)).toBe(false);
    }
  });

  it("findet sie in der Reihenfolge von WebKit am festen Namen, sonst am kürzesten", () => {
    expect(findMainCamera(cameras(WEBKIT))).toEqual({ camera: { deviceId: "id4", label: "Back Camera", facing: "back" }, rule: "name" });
    expect(findMainCamera(cameras(OTHER_LANGUAGE))).toEqual({ camera: { deviceId: "id4", label: "Cámara trasera", facing: "back" }, rule: "shortest" });
  });

  it("findet sie bei einem iPhone mit Dual-Kamera", () => {
    expect(findMainCamera(cameras(["Back Dual Wide Camera", "Back Ultra Wide Camera", "Back Camera", "Front Camera"]))?.camera.label).toBe("Back Camera");
    expect(findMainCamera(cameras(["Cámara trasera dual gran angular", "Cámara trasera ultra gran angular", "Cámara trasera", "Cámara frontal"]))).toMatchObject({
      camera: { label: "Cámara trasera" },
      rule: "shortest",
    });
  });

  it("findet sie auch ohne bekannte Blickrichtung; die Frontkamera verrät ihr Name", () => {
    const unknown = () => "unknown" as const;
    expect(findMainCamera(cameras(WEBKIT, unknown))).toMatchObject({ camera: { label: "Back Camera" }, rule: "name" });
    // „Cámara frontal“ ist so kurz wie „Cámara trasera“, zählt aber als vordere Kamera nicht mit.
    expect(findMainCamera(cameras(OTHER_LANGUAGE, unknown))).toMatchObject({ camera: { label: "Cámara trasera" }, rule: "shortest" });
    expect(backCameras(cameras(["Vordere Kamera", "FaceTime HD Camera", "Webcam"], unknown)).map((camera) => camera.label)).toEqual(["Webcam"]);
  });

  it("verrät die Frontkamera auch auf Französisch, Italienisch und Niederländisch am Namen, wo sie am kürzesten heißt", () => {
    // Angenommene Namen (nicht am Gerät geprüft), ohne bekannte Blickrichtung wie in Safari vor 17.
    const unknown = () => "unknown" as const;
    const french = ["Caméra arrière triple", "Caméra arrière double", "Caméra arrière", "Caméra arrière téléobjectif", "Caméra avant"];
    const italian = ["Fotocamera posteriore tripla", "Fotocamera posteriore doppia", "Fotocamera posteriore", "Fotocamera anteriore"];
    const dutch = ["Camera aan achterzijde (drievoudig)", "Camera aan achterzijde", "Camera aan voorzijde"];
    expect(findMainCamera(cameras(french, unknown))).toMatchObject({ camera: { label: "Caméra arrière" }, rule: "shortest" });
    expect(findMainCamera(cameras(italian, unknown))).toMatchObject({ camera: { label: "Fotocamera posteriore" }, rule: "shortest" });
    expect(findMainCamera(cameras(dutch, unknown))).toMatchObject({ camera: { label: "Camera aan achterzijde" }, rule: "shortest" });
    // Die Rückkameras dieser Sprachen zählen weiter mit.
    const backs = ["Caméra arrière", "Fotocamera posteriore", "Camera aan achterzijde", "Camera aan achterkant"];
    const fronts = ["Caméra avant", "Fotocamera anteriore", "Camera aan voorzijde", "Camera aan voorkant"];
    expect(backCameras(cameras([...backs, ...fronts], unknown)).map((camera) => camera.label)).toEqual(backs);
  });

  it("sagt nichts, wenn die Namen nichts verraten", () => {
    // Android: alle gleich lang
    expect(findMainCamera(cameras(["camera2 0, facing back", "camera2 1, facing front", "camera2 2, facing back"]))).toBeNull();
    // Vor der Erlaubnis gibt es keine Namen.
    expect(findMainCamera(cameras(["", "", ""], () => "back"))).toBeNull();
    // Zwei gleich kurze Rückkameras
    expect(findMainCamera(cameras(["Kamera A", "Kamera B", "Kamera Tele"]))).toBeNull();
    expect(findMainCamera([])).toBeNull();
    expect(findMainCamera(cameras(["Front Camera"]))).toBeNull();
  });

  it("erkennt eine vordere Kamera am Namen, auch an den Namen von Firefox", () => {
    // Die Namen von Firefox für Android sind angenommen, nicht am Gerät geprüft.
    for (const front of ["Front Camera", "Vordere Kamera", "FaceTime HD Camera", "Caméra avant", "camera2 1, facing front", "Camera 1, Facing front, Orientation 270"]) {
      expect(isFrontName(front)).toBe(true);
    }
    for (const other of ["Back Camera", "Rückkamera", "Integrierte Kamera", "camera2 0, facing back", "Camera 0, Facing back, Orientation 90", ""]) {
      expect(isFrontName(other)).toBe(false);
    }
  });

  it("nimmt eine einzelne Rückkamera als Hauptkamera", () => {
    expect(findMainCamera(cameras(["USB-Kamera"], () => "unknown"))).toMatchObject({ camera: { label: "USB-Kamera" }, rule: "shortest" });
  });

  it("zieht bekannte Rückkameras denen ohne Blickrichtung vor", () => {
    const list: CameraInfo[] = [
      { deviceId: "a", label: "Back Camera", facing: "unknown" },
      { deviceId: "b", label: "Back Camera", facing: "back" },
    ];
    expect(findMainCamera(list)?.camera.deviceId).toBe("b");
  });
});

describe("Zoom beim Start", () => {
  it("beginnt am iPhone mit der festen Kamera gezoomt, damit man weit genug weg bleibt, um scharf zu sehen", () => {
    expect(APPLE_START_ZOOM).toBe(2);
    expect(startZoom(IPHONE_WIDE, true)).toBe(2);
    expect(startZoom(IPHONE_ULTRA_WIDE, true)).toBe(2);
  });

  it("lässt den Zoom anderswo, bei der Mehrfachkamera und ohne genug Zoom, wie er ist", () => {
    expect(startZoom(IPHONE_WIDE, false)).toBeNull();
    expect(startZoom(ANDROID_MAIN, false)).toBeNull();
    expect(startZoom(IPHONE_TRIPLE, true)).toBeNull();
    expect(startZoom({ facingMode: back, zoom: { min: 1, max: 1.5 } }, true)).toBeNull();
    expect(startZoom({ facingMode: back }, true)).toBeNull();
    expect(startZoom(WEBCAM, true)).toBeNull();
  });
});
