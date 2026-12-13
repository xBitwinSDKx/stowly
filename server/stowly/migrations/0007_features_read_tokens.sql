-- Stowly, Schema-Version 7 (0.8.0): Schalter für Funktionen und Lese-Zugänge (docs/plan-0.8.md, Teil 5
-- und Teil 6).

-- Vier neue Einstellungen des Haushalts, je mit eigener Feld-Uhr wie notify_time: „Was koche ich?“,
-- Vorschläge von Claude, Einkaufsliste und Statistik. Alle an. Nur in einer Datenbank, die schon
-- Einstellungen hat; eine neue stattet db.seed_defaults vollständig aus. updated_at bleibt der bisherige
-- Stand und settings_rev steigt nicht: Geändert hat niemand etwas, und die App lädt beim Umstieg ohnehin
-- alles neu.
INSERT INTO settings (key, value, updated_at)
SELECT 'cook_enabled', 'true', (SELECT max(updated_at) FROM settings)
WHERE EXISTS (SELECT 1 FROM settings)
  AND NOT EXISTS (SELECT 1 FROM settings WHERE key = 'cook_enabled');

INSERT INTO settings (key, value, updated_at)
SELECT 'ai_enabled', 'true', (SELECT max(updated_at) FROM settings)
WHERE EXISTS (SELECT 1 FROM settings)
  AND NOT EXISTS (SELECT 1 FROM settings WHERE key = 'ai_enabled');

INSERT INTO settings (key, value, updated_at)
SELECT 'shopping_enabled', 'true', (SELECT max(updated_at) FROM settings)
WHERE EXISTS (SELECT 1 FROM settings)
  AND NOT EXISTS (SELECT 1 FROM settings WHERE key = 'shopping_enabled');

INSERT INTO settings (key, value, updated_at)
SELECT 'stats_enabled', 'true', (SELECT max(updated_at) FROM settings)
WHERE EXISTS (SELECT 1 FROM settings)
  AND NOT EXISTS (SELECT 1 FROM settings WHERE key = 'stats_enabled');

-- Lese-Zugänge für andere Programme (stowly/readtokens.py). Nicht im Sync: Die Geräte lesen sie über
-- GET /api/read-tokens. Gelöscht wird nie physisch; ein gelöschter gilt sofort nicht mehr.
CREATE TABLE read_tokens (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('api', 'calendar')),
    token_hash      TEXT NOT NULL UNIQUE,  -- SHA-256 des Schlüssels (hex), nie der Schlüssel selbst
    created_at      TEXT NOT NULL,
    -- Das Gerät, das ihn angelegt hat, mit seinem Namen von damals. Kein Fremdschlüssel: Ein Zurückspielen
    -- behält Geräte und Zugänge der laufenden Datenbank, und ein gesperrtes Gerät beendet keinen Zugang.
    created_by_id   TEXT,
    created_by_name TEXT,
    last_used_at    TEXT,                  -- höchstens etwa einmal je Minute geschrieben
    deleted_at      TEXT
) STRICT;
CREATE INDEX read_tokens_live ON read_tokens (deleted_at, created_at);
