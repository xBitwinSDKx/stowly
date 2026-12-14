/**
 * Die Attrappe des Offline-Kerns: `import { createMockCore } from "@/mock"`.
 *
 * - Starten der App auf der Attrappe: `npm run dev:mock` (siehe src/entry.mock.ts)
 * - In Tests: `createMockCore({ latency: 0 })`, bei Bedarf mit eigenen Daten über `data`
 *
 * Nur Tests und src/entry.mock.ts dürfen die Attrappe importieren.
 */
export {
  createMockCore,
  HA_TOKEN_MISSING,
  MOCK_BACKUP_KEYS,
  MOCK_BACKUP_SECRET,
  MOCK_HA_URL,
  MOCK_PASSWORD,
  MOCK_SCENARIOS,
  MOCK_UPDATER_COMMAND,
  type MockControl,
  type MockCore,
  type MockNetworkPermission,
  type MockOptions,
  type MockPushPermission,
  type MockScenario,
} from "./core";
export { AI_KEY_LOST, MOCK_AI_DAILY_MAX } from "./cook";
export { derived, LiveValue } from "./live";
export {
  createEmptyData,
  createSampleData,
  createSingleZoneData,
  DEVICE_IDS,
  PRINTER_IDS,
  sampleBarcode,
  samplePackageId,
  sampleUuid,
  ZONE_IDS,
  type MockData,
} from "./sample";
export { MockScanPage } from "./ScanPlaceholder";
