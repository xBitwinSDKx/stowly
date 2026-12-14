/**
 * Texte der Scan-Ansicht, die mehr als eine Zeile brauchen: Warum läuft die Kamera nicht,
 * und was hilft?
 */
import type { CameraChoice, ScannerErrorKind } from "@/core/scanner";

export interface CameraProblem {
  title: string;
  text: string;
  /** Lohnt ein neuer Versuch, ohne dass der Anwender vorher etwas ändert? */
  retry: boolean;
}

export const CAMERA_PROBLEMS: Record<ScannerErrorKind, CameraProblem> = {
  insecure: {
    title: "Die Kamera braucht die sichere Adresse",
    text: "Über diese Adresse (http) gibt der Browser die Kamera nicht frei. Öffne Stowly über seine HTTPS-Adresse, dann funktioniert auch das Scannen.",
    retry: false,
  },
  unsupported: {
    title: "Dieser Browser gibt die Kamera nicht her",
    text: "Der Browser bietet Webseiten hier keinen Zugriff auf die Kamera.",
    retry: false,
  },
  // Seit 0.8.0 für die iPhone-App: Vom Home-Bildschirm fragt iOS einmal je App-Start und merkt sich
  // die Antwort nur, solange die App läuft (WebKit 327237). Ein „Nein“ gilt also bis zum Neustart.
  denied: {
    title: "Stowly darf die Kamera nicht benutzen",
    text:
      "Tippe auf „Kamera erneut versuchen“ und dann auf „Erlauben“. Hilft das nicht, schließe Stowly ganz und öffne es neu. " +
      "Im Browser lässt sich die Kamera auch in den Einstellungen der Website erlauben.",
    retry: true,
  },
  not_found: {
    title: "Keine Kamera gefunden",
    text: "An diesem Gerät ist keine Kamera angeschlossen oder freigegeben.",
    retry: true,
  },
  in_use: {
    title: "Die Kamera ist belegt",
    text: "Eine andere App oder ein anderer Tab benutzt sie gerade. Schließe sie dort und versuche es erneut.",
    retry: true,
  },
  detector: {
    title: "Die Erkennung ließ sich nicht laden",
    text: "Der Teil der App, der Barcodes liest, fehlt noch auf diesem Gerät. Lade die Seite einmal mit Netz neu.",
    retry: true,
  },
  failed: {
    title: "Die Kamera lässt sich nicht starten",
    text: "Der Browser meldet einen Fehler beim Öffnen der Kamera.",
    retry: true,
  },
};

export const MANUAL_HINT = "Packungs-ID oder Barcode lassen sich auch von Hand eingeben.";

export const MANUAL_ERRORS = {
  empty: "Bitte eine Packungs-ID oder einen Barcode eingeben.",
  barcode: "Die Prüfziffer dieses Barcodes stimmt nicht. Bitte noch einmal vergleichen.",
  unknown: "Das ist weder eine Packungs-ID (5 Zeichen) noch ein Barcode (8, 12 oder 13 Ziffern).",
} as const;

/** Ein Etikett ist erkannt, im Bild aber zu klein, um zu zählen (das Etikett im Regal dahinter). */
export const CLOSER_HINT = "Näher ran";

/** Der Barcode von eben ist nach dem Dialog noch im Bild: Er zählt erst wieder, wenn er kurz weg war. */
export const RESCAN_HINT = "Zum erneuten Scannen kurz wegschwenken";

/** Was beim Einlagern eines unbekannten Barcodes über Name und Bild gesagt wird. */
export const STORE_HINTS = {
  /** Der Server schlägt diesen Barcode nach. */
  lookup: "Name und Bild ergänzt Stowly, sobald der Server den Barcode nachgeschlagen hat.",
  /** Ladeninterner Code oder abgeschaltetes Nachschlagen: Es kommt nichts von selbst. */
  manual: "Diesen Barcode schlägt Stowly nicht nach. Trag den Namen am besten gleich ein; später geht es auch am Produkt.",
  /** Gerade wird nachgeschlagen (`products.lookup`); einlagern geht trotzdem schon. */
  looking: "Wird bei Open Food Facts nachgeschlagen …",
  /** Im leeren Namensfeld, solange nachgeschlagen wird. */
  looking_placeholder: "wird nachgeschlagen …",
  /** Open Food Facts kennt den Barcode nicht. */
  not_found: "Open Food Facts kennt diesen Barcode nicht. Trag den Namen am besten gleich ein.",
  /** Die Quelle eines gefundenen Namens (docs/sync-protokoll.md, Abschnitt 10). */
  source: "Von Open Food Facts (ODbL)",
} as const;

/** Nach dem Entnehmen der letzten Packung eines Produkts (Plan von Stufe 2, Entscheidung 1). */
export const SHOPPING_TEXTS = {
  /** Der Knopf. */
  add: "Auf die Einkaufsliste",
  /** Das Produkt stand schon offen auf der Liste (eigener oder automatischer Eintrag). */
  already: "Steht schon auf der Einkaufsliste.",
  /** Eben über den Knopf dazugekommen. */
  added: "Steht jetzt auf der Einkaufsliste.",
} as const;

/** Halbsätze zum Stand der Etiketten nach dem Einlagern; Einzahl und Mehrzahl. */
export const LABEL_STATUS_TEXTS = {
  pending: ["Etikett steht aus", "Etiketten stehen aus"],
  printing: ["Etikett wird gedruckt", "Etiketten werden gedruckt"],
  printed: ["Etikett gedruckt", "Etiketten gedruckt"],
  problem: ["Etikett nicht gedruckt", "Nicht alle Etiketten gedruckt"],
} as const;

/**
 * Nach welcher Regel die laufende Kamera gewählt wurde, für `/scan?diagnose` (seit 0.8.0): So lässt
 * sich am Gerät ablesen, ob die Namen die Hauptkamera verraten haben.
 */
export const CAMERA_CHOICE_TEXTS: Record<CameraChoice, string> = {
  main_name: "Hauptkamera, erkannt am Namen",
  shortest_name: "Hauptkamera, erkannt am kürzesten Namen der Rückkameras",
  remembered: "gemerkte Kamera; die Namen verraten keine Hauptkamera",
  capabilities: "nach Fähigkeiten; die Namen verraten keine Hauptkamera",
  browser: "durch den Browser; die Namen verraten keine Hauptkamera",
  main_failed: "durch den Browser; die Hauptkamera ließ sich nicht öffnen",
  switched: "über „Kamera wechseln“, gilt bis zum Verlassen des Scanners",
};
