import { describe, expect, it } from "vitest";

import type { ScannerDiagnostics } from "@/core/scanner";

import { describeDiagnostics } from "./ScanPage";

describe("Kamera-Infos (?diagnose)", () => {
  it("nennt Stand, Gerät, Erkennung, Kamera und Zoom so, wie der Browser sie meldet", () => {
    const info: ScannerDiagnostics = {
      apple_mobile: true,
      engine: "worker",
      camera: "Rückseitige Kamera",
      camera_choice: "main_name",
      cameras: ["Rückseitige Kamera", "Rückseitige Ultraweitwinkel-Kamera"],
      capabilities: { zoom: { min: 1, max: 10, step: 0.1 }, focusMode: ["continuous", "manual"] },
      settings: { zoom: 1, width: 1920, height: 1080 },
      video: "1920 × 1080",
      frame: 864,
      display: "390 × 560",
      sizes: ["1920 × 1080 (0 ms)", "1080 × 1920 (510 ms)"],
      nudges: 3,
      fps: 30,
      starts: 1,
      paused: false,
      detect_ms: { last: 12.3, average: 10.5 },
    };
    const text = describeDiagnostics(info, "14.11.2026, 01:15", { viewfinder: "393 × 564", frame: "314 × 314", screen: "393 × 852", installed: true });
    expect(text).toContain("Stowly 0.0.0-test, Stand 14.11.2026, 01:15");
    expect(text).toContain("iPhone/iPad erkannt: ja · installierte App: ja");
    expect(text).toContain("Erkennung: worker · zuletzt 12.3 ms · Mittel 10.5 ms");
    expect(text).toContain("Kamera: Rückseitige Kamera");
    expect(text).toContain("Wahl: Hauptkamera, erkannt am Namen");
    expect(text).toContain("Kameras: Rückseitige Kamera | Rückseitige Ultraweitwinkel-Kamera");
    expect(text).toContain("Bild: 1920 × 1080 · Ausschnitt 864 · angezeigt 390 × 560");
    expect(text).toContain("Bildgrößen bisher: 1920 × 1080 (0 ms) → 1080 × 1920 (510 ms) · neu gesetzt: 3×");
    expect(text).toContain("Fläche: 393 × 564 · Rahmen 314 × 314 · Bildschirm 393 × 852");
    expect(text).toContain("Bilder je Sekunde: 30 · Kamera geöffnet: 1× · wertet aus");
    expect(text).toContain("Zoom möglich: min 1 · max 10 · step 0.1");
    expect(text).toContain("Zoom eingestellt: 1");
    expect(text).toContain("Fokus möglich: continuous, manual · Abstand –");
  });

  it("kommt ohne Kamera und ohne Angaben des Browsers aus", () => {
    const text = describeDiagnostics(
      {
        apple_mobile: false,
        engine: null,
        camera: null,
        camera_choice: null,
        cameras: [],
        capabilities: null,
        settings: null,
        video: null,
        frame: null,
        display: null,
        sizes: [],
        nudges: 0,
        fps: null,
        starts: 0,
        paused: true,
        detect_ms: { last: null, average: null },
      },
      "",
    );
    expect(text.split("\n")[0]).toBe("Stowly 0.0.0-test");
    expect(text).toContain("Zoom möglich: –");
    expect(text).toContain("Kamera: –");
    expect(text).toContain("Wahl: –");
  });

  it("nennt die Regel, nach der die Kamera gewählt wurde (seit 0.8.0)", () => {
    const base: ScannerDiagnostics = {
      apple_mobile: true,
      engine: "worker",
      camera: "Back Camera",
      camera_choice: null,
      cameras: [],
      capabilities: null,
      settings: null,
      video: null,
      frame: null,
      display: null,
      sizes: [],
      nudges: 0,
      fps: null,
      starts: 1,
      paused: false,
      detect_ms: { last: null, average: null },
    };
    const line = (choice: ScannerDiagnostics["camera_choice"]) =>
      describeDiagnostics({ ...base, camera_choice: choice }, "")
        .split("\n")
        .find((entry) => entry.startsWith("Wahl: "));
    expect(line("shortest_name")).toBe("Wahl: Hauptkamera, erkannt am kürzesten Namen der Rückkameras");
    expect(line("remembered")).toBe("Wahl: gemerkte Kamera; die Namen verraten keine Hauptkamera");
    expect(line("capabilities")).toBe("Wahl: nach Fähigkeiten; die Namen verraten keine Hauptkamera");
    expect(line("browser")).toBe("Wahl: durch den Browser; die Namen verraten keine Hauptkamera");
    expect(line("main_failed")).toBe("Wahl: durch den Browser; die Hauptkamera ließ sich nicht öffnen");
    expect(line("switched")).toBe("Wahl: über „Kamera wechseln“, gilt bis zum Verlassen des Scanners");
  });
});
