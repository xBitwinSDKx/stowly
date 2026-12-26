/**
 * Der Vertrag der Web-App an einer Stelle: `import { … } from "@/contract"`.
 *
 * Dieser Ordner ist für beide Web-Worker eingefroren. Er enthält
 *   api.gen.ts   Datentypen und Konstanten, erzeugt aus den Python-Modellen des Servers
 *   core.ts      Schnittstelle des Offline-Kerns
 *   errors.ts    Fehler des Kerns
 *   ids.ts, qr.ts, barcode.ts, time.ts, mhd.ts, labels.ts   gemeinsame Regeln als Funktionen
 *   shopping.ts  Mindestbestand und Einkaufsliste (Stufe 2)
 *   fifo.ts      welche Packung als Nächstes dran ist (Stufe 2)
 *   recalls.ts   Hinweise auf Rückrufe und der Bestand (seit 0.9.0)
 *   input.ts     Eingabegrenzen und ihre Prüfung, gemeinsam für Kern und Attrappe
 *   wlan.ts      Prüfregeln für das eigene WLAN des Pi, auch für den Dialog (seit 0.9.0)
 *   routes.ts    Adressen der Ansichten
 *   platform.ts  auf welchem Gerät die App läuft (iPhone, Android, Windows, Mac)
 *   react.tsx    Anbindung an React
 */
export * from "./api.gen";
export * from "./barcode";
export * from "./core";
export * from "./errors";
export * from "./fifo";
export * from "./ids";
export * from "./input";
export * from "./labels";
export * from "./mhd";
export * from "./platform";
export * from "./qr";
export * from "./react";
export * from "./recalls";
export * from "./routes";
export * from "./shopping";
export * from "./time";
export * from "./wlan";

/** Version der Web-App, beim Bauen eingesetzt. */
export const APP_VERSION: string = __APP_VERSION__;

/** Zeitpunkt des Bauens (ISO 8601): Zwei Stände derselben Version unterscheiden sich daran. */
export const APP_BUILD: string = __APP_BUILD__;

/** Der Stand zum Anzeigen, in deutscher Ortszeit: „14.11.2026, 01:15". Leer, wenn er nicht lesbar ist. */
export function formatBuild(build: string = APP_BUILD): string {
  const date = new Date(build);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return new Intl.DateTimeFormat("de-DE", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
}
