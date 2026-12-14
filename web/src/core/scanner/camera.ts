/**
 * Die Kamera für den Scanner (docs/recherche.md, Abschnitt 1).
 *
 * - Rückkamera, 1920 × 1080 angefordert: Kleine Codes brauchen die Auflösung.
 * - Gesucht wird die Hauptkamera (seit 0.8.0 zuerst am Namen, `findMainCamera`): Am iPhone heißt
 *   sie je nach Sprache „Back Camera", „Rückkamera" und so fort (`MAIN_CAMERA_NAMES`); sonst ist
 *   es der eindeutig kürzeste Name unter den Rückkameras, denn die übrigen Linsen tragen einen
 *   Zusatz („Triple", „Dual Wide", „Ultraweitwinkel", „Tele"). Nach Fähigkeiten sehen Haupt- und
 *   Dual-Kamera gleich aus; bis 0.7 gewann am Pro-iPhone die zuerst genannte Dual-Kamera.
 * - Nennt die Liste keine Blickrichtung (Firefox, Safari vor 17), zählt als Rückkamera, was nicht
 *   nach vorderer klingt (`isFrontName`). Blickt die am kürzesten Namen erkannte Kamera nach dem
 *   Öffnen doch nach vorn, gilt sie nicht: Dann wählt der Scanner wie ohne brauchbare Namen.
 * - iPhone: Die Mehrfachkamera („Triple", „Dual Wide") wechselt selbstständig die Linse
 *   (WebKit 262416). Gemieden wird sie, weil sie nicht die Hauptkamera ist; die Wahl merkt sich
 *   die App (`prefs.scan_camera_id`) und prüft beim Start nur noch den Namen.
 * - Android: Die Namen („camera2 0, facing back") verraten keine Hauptkamera. Dort bleibt die
 *   gemerkte Kamera, außer sie blickt nach vorn und es gibt eine andere, die nicht als vordere
 *   gilt. Nach vorn blickt sie laut Liste, laut ihrer Spur oder, wenn die Liste keine Blickrichtung
 *   nennt, laut Namen; ein Laptop mit nur einer Kamera bleibt also bei ihr. Ist keine gemerkt oder
 *   taugt sie so nicht, wählt der Browser (`facingMode: "environment"`), und nur wenn seine Kamera
 *   erkennbar nicht taugt (`shouldLookForBetterCamera`, etwa eine Weitwinkel-Linse ohne
 *   Autofokus), wird nach Fähigkeiten (`getCapabilities()`) gesucht: bevorzugt eine Kamera mit
 *   Dauerfokus. Die Reihenfolge steht in scanner.ts (`openPreferred`).
 * - Taschenlampe und Zoom gibt es nur, wenn die Kamera sie meldet.
 */

export type CameraErrorKind =
  /** Kein sicherer Kontext (http://<LAN-IP>): Der Browser gibt die Kamera nicht her. */
  | "insecure"
  /** Der Browser kennt die Kamera-Schnittstelle nicht. */
  | "unsupported"
  /** Der Anwender oder das System hat den Zugriff verweigert. */
  | "denied"
  /** Es gibt keine Kamera. */
  | "not_found"
  /** Die Kamera ist belegt oder reagiert nicht. */
  | "in_use"
  /** Alles andere. */
  | "failed";

export class CameraError extends Error {
  constructor(
    readonly kind: CameraErrorKind,
    message?: string,
  ) {
    super(message ?? kind);
    this.name = "CameraError";
  }
}

interface Range {
  min?: number;
  max?: number;
  step?: number;
}

/** `MediaTrackCapabilities` samt der Felder aus „Image Capture", die TypeScript noch nicht kennt. */
export interface CameraCapabilities {
  deviceId?: string;
  facingMode?: string[];
  torch?: boolean;
  zoom?: Range;
  focusMode?: string[];
  focusDistance?: Range;
}

export interface CameraInfo {
  deviceId: string;
  label: string;
  /** Blickrichtung, soweit der Browser sie ohne Öffnen der Kamera verrät. */
  facing: "back" | "front" | "unknown";
}

export interface OpenCamera {
  stream: MediaStream;
  track: MediaStreamTrack;
  /** Kennung der geöffneten Kamera; null, wenn der Browser sie nicht nennt. */
  deviceId: string | null;
  capabilities: CameraCapabilities;
}

const WANTED_SIZE = { width: { ideal: 1920 }, height: { ideal: 1080 } };

function mediaDevices(): MediaDevices {
  const devices = (globalThis.navigator as Navigator | undefined)?.mediaDevices;
  if (!devices || typeof devices.getUserMedia !== "function") {
    const insecure = typeof globalThis.isSecureContext === "boolean" && !globalThis.isSecureContext;
    throw new CameraError(insecure ? "insecure" : "unsupported");
  }
  return devices;
}

function toCameraError(error: unknown): CameraError {
  if (error instanceof CameraError) {
    return error;
  }
  const name = error instanceof Error ? error.name : "";
  const message = error instanceof Error ? error.message : String(error);
  if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") {
    return new CameraError("denied", message);
  }
  if (name === "NotFoundError" || name === "DevicesNotFoundError" || name === "OverconstrainedError") {
    return new CameraError("not_found", message);
  }
  if (name === "NotReadableError" || name === "TrackStartError" || name === "AbortError") {
    return new CameraError("in_use", message);
  }
  return new CameraError("failed", message);
}

export function capabilitiesOf(track: MediaStreamTrack): CameraCapabilities {
  try {
    return typeof track.getCapabilities === "function" ? (track.getCapabilities() as CameraCapabilities) : {};
  } catch {
    return {};
  }
}

export function stopStream(stream: MediaStream | null | undefined): void {
  for (const track of stream?.getTracks() ?? []) {
    try {
      track.stop();
    } catch {
      // schon beendet
    }
  }
}

/**
 * Öffnet eine Kamera: die genannte, sonst die Rückkamera nach Wahl des Browsers.
 * @throws CameraError
 */
export async function openCamera(deviceId: string | null): Promise<OpenCamera> {
  const devices = mediaDevices();
  const video: MediaTrackConstraints = deviceId === null ? { facingMode: { ideal: "environment" }, ...WANTED_SIZE } : { deviceId: { exact: deviceId }, ...WANTED_SIZE };
  let stream: MediaStream;
  try {
    stream = await devices.getUserMedia({ audio: false, video });
  } catch (error) {
    throw toCameraError(error);
  }
  const track = stream.getVideoTracks()[0];
  if (!track) {
    stopStream(stream);
    throw new CameraError("not_found");
  }
  const capabilities = capabilitiesOf(track);
  // Dauerfokus einschalten, wo die Kamera ihn kennt: Etiketten werden aus der Nähe gelesen.
  if (capabilities.focusMode?.includes("continuous")) {
    await track.applyConstraints({ advanced: [{ focusMode: "continuous" } as MediaTrackConstraintSet] }).catch(() => undefined);
  }
  let openedId: string | null = null;
  try {
    openedId = track.getSettings().deviceId ?? null;
  } catch {
    openedId = null;
  }
  return { stream, track, deviceId: openedId ?? deviceId, capabilities };
}

/** Alle Kameras des Geräts. Namen gibt es erst, nachdem der Anwender den Zugriff erlaubt hat. */
export async function listCameras(): Promise<CameraInfo[]> {
  let devices: MediaDeviceInfo[];
  try {
    devices = await mediaDevices().enumerateDevices();
  } catch {
    return [];
  }
  const cameras: CameraInfo[] = [];
  for (const device of devices) {
    if (device.kind !== "videoinput" || device.deviceId === "") {
      continue;
    }
    let facing: CameraInfo["facing"] = "unknown";
    try {
      // InputDeviceInfo.getCapabilities gibt es in Chrome und Safari 17, nicht überall.
      const modes = (device as MediaDeviceInfo & { getCapabilities?: () => CameraCapabilities }).getCapabilities?.().facingMode ?? [];
      if (modes.includes("environment")) {
        facing = "back";
      } else if (modes.includes("user")) {
        facing = "front";
      }
    } catch {
      facing = "unknown";
    }
    cameras.push({ deviceId: device.deviceId, label: device.label, facing });
  }
  return cameras;
}

// ------------------------------------------------------------------------------------------
// Auswahl nach Namen (seit 0.8.0)
// ------------------------------------------------------------------------------------------

/**
 * So heißt die Hauptkamera eines iPhones oder iPads (Weitwinkel, 1×), je nach Sprache des Geräts.
 * Verglichen wird ohne Rücksicht auf Groß- und Kleinschreibung und Leerzeichen am Rand.
 */
export const MAIN_CAMERA_NAMES: readonly string[] = ["Back Camera", "Rückkamera", "Kamera auf der Rückseite", "Rückseitige Kamera"];

/**
 * Namen, die eine Kamera ohne bekannte Blickrichtung als vordere verraten. Französisch („avant"),
 * Italienisch („anteriore") und Niederländisch („voorzijde", „voorkant") stehen dabei, weil die
 * Frontkamera dort kürzer heißt als die Hauptkamera; in den Namen der Rückkameras („arrière",
 * „posteriore", „achterzijde", „achterkant") kommt keiner dieser Wortteile vor.
 */
const FRONT_NAME = /front|vorder|user|selfie|facetime|truedepth|avant|anterior|voorzijde|voorkant/i;

/**
 * Klingt der Name nach vorderer Kamera (`FRONT_NAME`)? Zählt nur, wo die Liste keine Blickrichtung
 * nennt: für die Rückkameras (`backCameras`) und für eine gemerkte Kamera (`facesFront` in scanner.ts).
 */
export function isFrontName(label: string): boolean {
  return FRONT_NAME.test(label);
}

function nameKey(label: string): string {
  return label.trim().replace(/\s+/g, " ").toLowerCase();
}

const MAIN_NAME_KEYS = new Set(MAIN_CAMERA_NAMES.map(nameKey));

/** Trägt die Kamera einen der Namen der Hauptkamera (`MAIN_CAMERA_NAMES`)? */
export function isMainCameraName(label: string | null | undefined): boolean {
  return typeof label === "string" && MAIN_NAME_KEYS.has(nameKey(label));
}

/**
 * Die Rückkameras einer Liste, die bekannten zuerst: Blickrichtung „back", dann die ohne bekannte
 * Blickrichtung, deren Name nicht nach vorderer Kamera klingt. Die Reihenfolge bleibt sonst, wie
 * der Browser sie liefert.
 */
export function backCameras(cameras: readonly CameraInfo[]): CameraInfo[] {
  return [
    ...cameras.filter((camera) => camera.facing === "back"),
    ...cameras.filter((camera) => camera.facing === "unknown" && !isFrontName(camera.label)),
  ];
}

/** Woran die Hauptkamera erkannt wurde: an einem festen Namen oder am eindeutig kürzesten. */
export type MainCameraRule = "name" | "shortest";

export interface MainCamera {
  camera: CameraInfo;
  rule: MainCameraRule;
}

/**
 * Die Hauptkamera unter den Rückkameras, erkannt am Namen; null, wenn die Namen sie nicht verraten.
 *
 * 1. Ein Name aus `MAIN_CAMERA_NAMES`.
 * 2. Sonst der eindeutig kürzeste Name: Am iPhone tragen alle anderen Linsen einen Zusatz
 *    („Back Triple Camera", „Rückseitige Ultraweitwinkel-Kamera"). Gibt es nur eine Rückkamera,
 *    ist sie es. Fehlt ein Name (vor der Erlaubnis) oder sind die kürzesten gleich lang (Android:
 *    „camera2 0, facing back", „camera2 2, facing back"), verraten die Namen nichts.
 */
export function findMainCamera(cameras: readonly CameraInfo[]): MainCamera | null {
  const candidates = backCameras(cameras);
  const named = candidates.find((camera) => isMainCameraName(camera.label));
  if (named) {
    return { camera: named, rule: "name" };
  }
  if (candidates.length === 0 || candidates.some((camera) => camera.label.trim() === "")) {
    return null;
  }
  const shortest = Math.min(...candidates.map((camera) => camera.label.trim().length));
  const [only, ...others] = candidates.filter((camera) => camera.label.trim().length === shortest);
  return only && others.length === 0 ? { camera: only, rule: "shortest" } : null;
}

// ------------------------------------------------------------------------------------------
// Auswahl nach Fähigkeiten
// ------------------------------------------------------------------------------------------

/** Kürzester Abstand, auf den die Hauptkamera eines Handys scharf stellt, liegt unter dieser Grenze (Meter). */
const MAIN_CAMERA_MAX_NEAR_FOCUS = 0.35;
/** Darunter stellt nur ein Ultraweitwinkel mit Makro scharf, oder eine Mehrfachkamera, die es enthält. */
const MACRO_NEAR_FOCUS = 0.05;

/**
 * Eine Mehrfachkamera, die selbstständig die Linse wechselt: WebKit zählt dort den Zoom ab
 * dem Ultraweitwinkel, der kleinste Wert liegt also unter 1.
 */
export function isMultiLensCamera(capabilities: CameraCapabilities): boolean {
  return typeof capabilities.zoom?.min === "number" && capabilities.zoom.min < 1;
}

/**
 * Bewertet eine Kamera für das Lesen kleiner Codes aus der Nähe. Höher ist besser.
 *
 *   Rückseite                         +100   (Vorderseite −100)
 *   Mehrfachkamera                     −50   wechselt selbstständig die Linse
 *   Nahgrenze der Hauptkamera          +40   stellt ab etwa 10 bis 20 cm scharf
 *   Dauerfokus ohne Angabe der Grenze  +30
 *   Nahgrenze unter 5 cm               +10   Ultraweitwinkel: Codes werden im Bild sehr klein
 *   Tele oder Fixfokus                  +0
 *   Taschenlampe                        +5
 */
export function scoreCamera(capabilities: CameraCapabilities): number {
  let score = 0;
  const facing = capabilities.facingMode ?? [];
  if (facing.includes("environment")) {
    score += 100;
  } else if (facing.includes("user")) {
    score -= 100;
  }
  if (isMultiLensCamera(capabilities)) {
    score -= 50;
  }
  const near = capabilities.focusDistance?.min;
  if (typeof near === "number") {
    if (near <= MACRO_NEAR_FOCUS) {
      score += 10;
    } else if (near <= MAIN_CAMERA_MAX_NEAR_FOCUS) {
      score += 40;
    }
  } else if (capabilities.focusMode?.includes("continuous")) {
    score += 30;
  }
  if (capabilities.torch === true) {
    score += 5;
  }
  return score;
}

/**
 * Lohnt es sich, nach einer besseren Rückkamera zu suchen? Ja bei einer Mehrfachkamera, bei
 * einem Ultraweitwinkel und bei einer Kamera, die ihren Fokus meldet, aber keinen Dauerfokus hat.
 * Meldet die Kamera gar nichts über ihren Fokus (Webcam, mancher Browser), bleibt es bei ihr.
 */
export function shouldLookForBetterCamera(capabilities: CameraCapabilities): boolean {
  if (capabilities.facingMode?.includes("user")) {
    return false;
  }
  if (isMultiLensCamera(capabilities)) {
    return true;
  }
  const near = capabilities.focusDistance?.min;
  if (typeof near === "number") {
    return near <= MACRO_NEAR_FOCUS || near > MAIN_CAMERA_MAX_NEAR_FOCUS;
  }
  return Array.isArray(capabilities.focusMode) && capabilities.focusMode.length > 0 && !capabilities.focusMode.includes("continuous");
}

/** Höchstens so viele weitere Kameras werden zum Vergleich geöffnet. */
const MAX_PROBES = 4;

/** Ist `label` kürzer als `than`? Ein leerer Name verrät nichts. */
function shorterName(label: string, than: string): boolean {
  const left = label.trim();
  const right = than.trim();
  return left !== "" && right !== "" && left.length < right.length;
}

/**
 * Sucht unter den übrigen Rückkameras eine, die besser zum Scannen taugt als die geöffnete,
 * und liefert die beste geöffnet zurück. Dafür muss jede Kandidatin kurz geöffnet werden:
 * Nur eine laufende Kamera verrät ihre Fähigkeiten. Geöffnet werden die Kameras mit bekannter
 * Blickrichtung zuerst; bei gleicher Bewertung gewinnt der kürzere Name (seit 0.8.0), wie bei
 * der Hauptkamera am iPhone.
 *
 * @param current      die bereits geöffnete Kamera; sie wird dabei geschlossen
 * @param stillWanted  false bricht ab (die Ansicht wurde inzwischen verlassen)
 */
export async function findBestBackCamera(
  current: OpenCamera,
  stillWanted: () => boolean,
  open: (deviceId: string | null) => Promise<OpenCamera> = openCamera,
  list: () => Promise<CameraInfo[]> = listCameras,
): Promise<OpenCamera> {
  const cameras = await list();
  const candidates = backCameras(cameras.filter((camera) => camera.deviceId !== current.deviceId)).slice(0, MAX_PROBES);
  if (candidates.length === 0 || !stillWanted()) {
    return current;
  }
  // Am iPhone läuft immer nur eine Kamera: erst schließen, dann die nächste öffnen.
  stopStream(current.stream);
  let bestId = current.deviceId;
  let bestScore = scoreCamera(current.capabilities);
  let bestLabel = cameras.find((camera) => camera.deviceId === current.deviceId)?.label || (current.track.label ?? "");
  for (const candidate of candidates) {
    if (!stillWanted()) {
      break;
    }
    try {
      const probe = await open(candidate.deviceId);
      const score = scoreCamera(probe.capabilities);
      stopStream(probe.stream);
      if (score > bestScore || (score === bestScore && shorterName(candidate.label, bestLabel))) {
        bestScore = score;
        bestId = candidate.deviceId;
        bestLabel = candidate.label;
      }
    } catch {
      // Diese Kamera lässt sich nicht öffnen: keine Kandidatin.
    }
  }
  try {
    return await open(bestId);
  } catch (error) {
    // Die beste ließ sich nicht noch einmal öffnen: zurück zur Wahl des Browsers.
    if (bestId !== null) {
      return open(null);
    }
    throw error;
  }
}

/** Schaltet die Taschenlampe. Liefert, ob es gelungen ist. */
export async function setTorch(track: MediaStreamTrack, on: boolean): Promise<boolean> {
  try {
    await track.applyConstraints({ advanced: [{ torch: on } as MediaTrackConstraintSet] });
    return true;
  } catch {
    return false;
  }
}

/**
 * Mit diesem Zoom beginnt der Scanner am iPhone und iPad. Die feste Rückkamera (Mehrfachkameras
 * werden gemieden, WebKit 262416) stellt bei den Pro-Modellen erst ab etwa 15 bis 20 cm scharf;
 * wer einen Barcode bildfüllend vor die Kamera hält, ist näher dran und bekommt ein unscharfes
 * Bild. Apple rät für das Scannen von Codes deshalb, so weit zu zoomen, dass der Anwender von
 * selbst weiter weg geht (WWDC21 „What's new in camera capture", Beispiel AVCamBarcode). Nach
 * dessen Rechnung braucht ein Barcode von 37 mm, der den halben Auswertungsausschnitt füllen soll,
 * bei 15 bis 20 cm Nahgrenze einen Zoom von etwa 1,5 bis 2. Safari meldet `zoom` seit 2023
 * (WebKit 253646); wo er fehlt, bleibt es bei 1.
 */
export const APPLE_START_ZOOM = 2;

/**
 * Der Zoom, mit dem eine eben geöffnete Kamera beginnen soll, oder null, wenn er bleiben soll.
 * Nur am iPhone und iPad, nur bei einer festen Kamera (kleinster Zoom 1) und nur, wenn sie den
 * Zoom so weit kann.
 */
export function startZoom(capabilities: CameraCapabilities, appleMobile: boolean): number | null {
  const zoom = capabilities.zoom;
  if (!appleMobile || typeof zoom?.min !== "number" || typeof zoom.max !== "number" || zoom.min < 1 || zoom.max < APPLE_START_ZOOM) {
    return null;
  }
  return APPLE_START_ZOOM;
}

/** Setzt den Zoom innerhalb der gemeldeten Grenzen. Liefert den gesetzten Wert oder null. */
export async function setZoom(track: MediaStreamTrack, value: number, range: Range): Promise<number | null> {
  const clamped = Math.min(range.max ?? value, Math.max(range.min ?? value, value));
  try {
    await track.applyConstraints({ advanced: [{ zoom: clamped } as MediaTrackConstraintSet] });
    return clamped;
  } catch {
    return null;
  }
}
