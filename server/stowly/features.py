"""Schalter für Funktionen des Haushalts (seit 0.8.0; docs/plan-0.8.md, Teil 5).

Einstellungen wie ``notify_time``, je mit eigener Feld-Uhr und über ``settings.update`` geändert, auch
offline: „Was koche ich?“, Vorschläge von Claude, Einkaufsliste, Statistik und (seit 0.9.0) Rückrufe prüfen.
Sie gehören dem Haushalt und kommen mit jeder Sicherung. Der Server liest sie bei Gebrauch, also wirkt eine
Änderung ohne Neustart.

Ein Schalter ohne Zeile in ``settings`` gilt überall als an (``enabled``, ``records.settings_values``), und das
erste Umlegen legt sie an. So braucht ein neuer Schalter keine Migration, und der Weg zurück zur Version davor
bleibt offen.

Was am Server daran hängt:

* KI aus (``ai_enabled`` oder ``cook_enabled``): ``aiconfig`` meldet „nicht eingerichtet“, und
  ``POST /api/cook/ideas`` sowie ``POST /api/server-config/ai/check`` lehnen vor allem anderen mit 503
  ab. Der API-Schlüssel bleibt gespeichert.
* Einkaufsliste aus: Sie ruht. Der Server führt die Einträge zum Mindestbestand still weiter, Bring! bekommt
  nichts (``bring.py``), und die Zusammenfassung für Home Assistant meldet sie leer (``summary.py``).
* Statistik aus: nichts; die App blendet sie aus.
* Rückrufe aus: kein Abruf und keine Hinweise; die gespeicherte Liste wird gelöscht (``recalls.py``).
"""

import json
import sqlite3

COOK = "cook_enabled"
AI = "ai_enabled"
SHOPPING = "shopping_enabled"
STATS = "stats_enabled"
RECALLS = "recalls_enabled"
SWITCHES = (COOK, AI, SHOPPING, STATS, RECALLS)


def enabled(con: sqlite3.Connection, key: str) -> bool:
    """Ist die Funktion an? Nur ein ausdrückliches ``false`` schaltet sie aus: Fehlt die Zeile oder ist sie
    unlesbar, gilt sie als an, wie in der App (``featuresOf``)."""
    row = con.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return True
    try:
        return json.loads(row[0]) is not False
    except (TypeError, ValueError):
        return True


def ai_enabled(con: sqlite3.Connection) -> bool:
    """Vorschläge von Claude gibt es nur, wenn beide an sind: sie selbst und „Was koche ich?“."""
    return enabled(con, COOK) and enabled(con, AI)


def shopping_enabled(con: sqlite3.Connection) -> bool:
    return enabled(con, SHOPPING)


def recalls_enabled(con: sqlite3.Connection) -> bool:
    return enabled(con, RECALLS)
