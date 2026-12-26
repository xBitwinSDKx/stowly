# Stowly

Selbst gehostete Lagerverwaltung für Lebensmittel. Jede Packung bekommt beim Einlagern ein Etikett mit einer 5-stelligen ID (Klartext und QR-Code), wird per Handy-Scan ein- und ausgebucht und erscheint in einer nach Produkt gruppierten Bestandsliste mit dem kritischsten MHD. Die App funktioniert im Keller ohne Netz und gleicht ab, sobald der Server wieder erreichbar ist.

**Stand:** Stufe 1 und 2 sind gebaut und laufen auf einer Synology mit DSM 6.2.4; seit 0.2.0 erscheint Stowly als fertiges Image auf GitHub. Version 0.3 brachte den Einrichtungsassistenten, Stufe A (Passwort, HTTPS durch Stowly, Raspberry Pi, Updates, Benachrichtigungen). Stufe B (0.4.0, [`docs/plan-einrichtung-b.md`](docs/plan-einrichtung-b.md)) holt Sicherung, Zurückspielen und Home Assistant mit Bring! in die App; sie ist mit automatischen Tests geprüft, am NAS noch nicht. 0.5 brachte den Editor für Etiketten, 0.6 die Seite „Was koche ich?“ mit Such-Links zu Cookidoo und Chefkoch und Vorschlägen von Claude ([`docs/plan-0.6.md`](docs/plan-0.6.md)). 0.7 macht die Compose-Datei zum Kopieren: das fertige Image, fünf Umgebungsvariablen, alles andere in der App ([`docs/plan-0.7.md`](docs/plan-0.7.md)). Was am Gerät geprüft und was offen ist, führt [`docs/pruefliste.md`](docs/pruefliste.md); die Tabellen mit Befehl und erwartetem Ergebnis stehen in [`docs/betrieb.md`](docs/betrieb.md) und [`pi/README.md`](pi/README.md). Offene Annahmen zu Home Assistant: [`docs/integrationen.md`](docs/integrationen.md), Abschnitt 9.

## Aufbau

| Ordner | Inhalt |
|---|---|
| `server/` | Python 3.12, FastAPI, SQLite: maßgeblicher Bestand, Sync, Anmeldung. Paket `stowly`. |
| `print/` | Paket `stowly_print`: Etikett rendern, Druckertreiber, Auftragsdienst. Läuft im Server und eigenständig auf dem Raspberry Pi; ohne FastAPI und pydantic. Die Schriften der Etiketten (DejaVu, frei lizenziert) liegen samt Lizenztext im Paket. |
| `web/` | React, TypeScript, Vite: eine App für Desktop und Handy, die immer auf ihrer lokalen Kopie arbeitet. |
| `pi/` | Installation des Druckdienstes auf dem Raspberry Pi samt Anleitung und Prüfliste. |
| `docs/` | Plan, technische Grundlagen und die Verträge. |

In `web/src`:

| Ordner | Inhalt |
|---|---|
| `contract/` | Der Vertrag als Code: erzeugte Datentypen (`api.gen.ts`), Schnittstelle des Offline-Kerns (`core.ts`), gemeinsame Regeln (IDs, QR, Barcodes, Zeit, MHD, Etikett-Daten, Mindestbestand und Einkaufsliste, FIFO). |
| `core/` | Der Offline-Kern: lokale Datenbank, Outbox, Sync, Scanner. |
| `mock/` | Attrappe des Kerns mit Beispieldaten, ohne Server. |
| `ui/` | Design-System: Tokens (`tokens.css`), Thema, Grundbausteine (`ui/base`). |
| `features/` | Die Ansichten: Bestand, Einkaufsliste, Zonen, Warnungen, Was koche ich?, Lösch-Historie, Statistik, Drucker, Einstellungen, Sync, Anmeldung, Scannen. |
| `app/` | Rahmen der App: Routen, Navigation, Anmelde-Schranke. |

## Verträge

- [`docs/sync-protokoll.md`](docs/sync-protokoll.md): Datenmodell, Sync-Aufruf, Befehle, Konfliktregeln, Einkaufsliste und automatische Einträge, ID-Vorrat, Anmeldung, Endpunkte, Fehlerformat, Zeit
- [`docs/integrationen.md`](docs/integrationen.md): Zeitplan, Sicherungen, Web-Push, Home Assistant mit Bring!, Sensor, Umgebungsvariablen und Argumente des Servers, Such-Links und Vorschläge von Claude, seit 0.8.0 die Lese-Schnittstelle für andere Programme, seit 0.9.0 der Abgleich mit Rückrufen
- [`docs/etiketten.md`](docs/etiketten.md): QR-Inhalte, Aufbau des Etiketts, Protokoll des Druckdienstes
- [`docs/openapi.json`](docs/openapi.json) und `web/src/contract/api.gen.ts`: dieselben Datentypen für beide Seiten, erzeugt aus den Python-Modellen in `server/stowly/contract/` und `print/stowly_print/model.py`
- [`docs/vectors.json`](docs/vectors.json): gemeinsame Beispiele, gegen die Server und Web-App getestet werden (auch Warnstufen nach dem MHD, die Reihenfolge nach FIFO und die automatischen Einträge der Einkaufsliste)
- `server/stowly/migrations/`: das Datenbankschema (`0001_initial.sql`) und seine Ergänzungen als nummerierte Migrationen (`0003` für Stufe 2)

Die Quelle der Datentypen ist Python. Nach einer Änderung an den Modellen:

```
python -m stowly.contract.export          # schreibt docs/openapi.json und web/src/contract/api.gen.ts
python -m stowly.contract.export --check  # prüft nur
```

## Entwickeln

Der Code läuft unter Windows (Entwickeln, Testen) und Linux (Betrieb). Alle Textdateien haben LF-Zeilenenden (`.gitattributes`). Die Befehle unten gelten in jeder Shell; `python` steht für das Python der Umgebung (`.venv\Scripts\python.exe` unter Windows, `.venv/bin/python` unter Linux).

### Einrichten

```
python -m venv .venv                      # Python 3.12
python -m pip install -e "./print[dev]" -e "./server[dev]"
cd web
npm ci                                    # Node 22.12 oder neuer
```

### Server und Druckdienst

```
cd server
python -m pytest                          # Tests des Servers
cd ../print
python -m pytest                          # Tests des Druckdienstes
cd ..
python -m ruff check server print         # Stilprüfung
python -m ruff format server print        # Formatierung
```

### Web-App

Alles im Ordner `web`:

```
npm run dev:mock        # Oberfläche auf der Attrappe, ohne Server (http://localhost:5173)
npm run dev             # echte App; /api und /print gehen an http://127.0.0.1:8010 (anderes Ziel: STOWLY_API)
npm run dev:fake        # echte App gegen eine nachgebaute Schnittstelle (src/core/testing/fake-api.ts)
npm run typecheck       # alle Typprüfungen
npm test                # alle Tests, die ohne Server auskommen
npm run test:e2e        # der echte Kern gegen den echten Server (siehe unten)
npm run build           # baut nach web/dist (das liefert der Server aus)
npm run build:mock      # baut die Attrappe nach web/dist-mock
```

Einzelne Bereiche lassen sich getrennt prüfen:

| Bereich | Typprüfung | Tests |
|---|---|---|
| Vertrag (`src/contract`) | in beiden enthalten | `npm run test:contract` |
| Oberfläche (`src/ui`, `src/app`, `src/features` ohne `scan`, `src/mock`) | `npm run typecheck:ui` | `npm run test:ui` |
| Kern und Scannen (`src/core`, `src/features/scan`) | `npm run typecheck:core` | `npm run test:core` |
| Service Worker (`src/sw.ts`) | `npm run typecheck:sw` | – |
| Ganze App mit echtem Kern | `npm run typecheck:app` | `npm test` |
| Kern gegen den echten Server (`e2e`) | `npm run typecheck:e2e` | `npm run test:e2e` |

`npm run test:e2e` startet für jede Testdatei den echten Server als eigenen Prozess (`python -m stowly --dev` mit freiem Port, temporärem Datenverzeichnis und leerem Ordner für die Web-App: `--port`, `--data-dir`, `--web-dir`; Open Food Facts und Rückrufe ausgeschaltet) und lässt den echten Offline-Kern dagegen laufen; `e2e/delivery.e2e.test.ts` startet dazu den eigenständigen Druckdienst (`python -m stowly_print serve`, Bild-Treiber) als zweiten Prozess, wie er auf dem Pi läuft, und zählt die Drucke an seinem Bild-Verzeichnis. `e2e/cook.e2e.test.ts` bildet die Anthropic-API unter `127.0.0.1` nach (`e2e/support/anthropic.ts`) und lenkt den Server mit `--dev --anthropic-url http://127.0.0.1:<port>` dorthin; an Anthropic geht dabei nichts. Ebenso fragt der Server in `e2e/lookup.e2e.test.ts` mit `--off-url` einen Ersatz für Open Food Facts unter `127.0.0.1`. `e2e/recalls.e2e.test.ts` lenkt ihn mit `--recall-url` auf ein nachgebildetes Portal der Lebensmittelwarnungen (`e2e/support/portal.ts`); das echte fragt kein Test. `e2e/print-network.e2e.test.ts` startet den Druckdienst auch mit HTTPS und einem Ersatz für den WLAN-Helfer des Pi (`e2e/support/wlan_helper.py`); das braucht Node ab 22.19 oder 24.5. `e2e/start.e2e.test.ts` prüft den Start selbst: mit Resten älterer Versionen in der Umgebung, mit einem Tippfehler im Namen und mit einer gestrichenen Variable, die den Start verweigert. `npm run test:e2e` gehört nicht zu `npm test`, weil es die Python-Umgebung des Servers braucht. Das Python dafür ist das aus `.venv` im Repository oder das aus der Umgebungsvariable `STOWLY_E2E_PYTHON`. Die Zufallsfolgen (`e2e/random.e2e.test.ts`) laufen mit festen Startwerten; andere wählt die Umgebungsvariable `STOWLY_E2E_SEEDS`, zum Beispiel `1-50` oder `7,8,9`.

Ein anderer Port: `npm run dev:mock -- --port 8012 --strictPort`. Was die Ausgangslagen und Eingriffe der Attrappe bedeuten, steht am Kopf von `web/src/mock/core.ts`. Passwort der Attrappe: `stowly`.

- **Ausgangslagen** wählt die Adresse, auch mehrere mit Komma (`?mock=offline,push-on`): `empty`, `single-zone`, `signed-out`, `revoked`, `offline`, `problems`, `update`, `update-required`, `insecure`, `ios`, `installable`, `no-lookup`, `large` (gut 2000 Packungen), `at-pi` (der direkte Drucker ist erreichbar) und `printer-trouble`. Seit Stufe 2 dazu `push-off`, `push-on`, `push-denied`, `push-not-configured` und `push-unsupported` (Push in diesem Zustand), `backup-warning` (die letzte gelungene Sicherung liegt drei Tage zurück, seither scheitert sie), `backup-problem` (der Ordner für die Sicherungen ist nicht beschreibbar), `push-rate-limited` (Push an; die erste Testnachricht scheitert mit `rate_limited`, sieben Sekunden später geht es), `stats-empty` (eine leere Statistik) und für Home Assistant `ha-ok`, `ha-pending`, `ha-unreachable`, `ha-unauthorized` und `ha-problem` (halb eingerichtet). Ohne eine davon ist Home Assistant aus. Seit Stufe B der Einrichtung dazu `backup-none` (keine Sicherung eingerichtet: kein Schlüssel, Ablage im Datenordner), `backup-app` (Sicherung in der App: ein Schlüssel, eigener Ordner `/backups`), `ha-token-missing` (in der App eingerichtet, aber der Token fehlt wie nach einem Zurückspielen) und `restore-preview` (jede Datei gilt als Sicherung, jeder gültige geheime Schlüssel passt; vor zwei Tagen wurde schon einmal zurückgespielt, „Rückgängig" geht noch). Seit 0.6.0 für die Vorschläge von Claude:
  - `ai-ready`: eingerichtet, heute schon 3 von 20 Anfragen;
  - `ai-key-missing`: Er fehlt nach einem Zurückspielen;
  - `ai-refused`: Claude lehnt jede Anfrage ab;
  - `ai-busy`: Anthropic bremst;
  - `ai-limit`: Die 20 Anfragen für heute sind verbraucht;
  - `ai-slow`: Ein Auftrag braucht etwa 5 Sekunden.

  Ohne eine davon gibt es keinen Schlüssel. Seit 0.9.0 dazu:
  - Rückrufe: `recalls` (drei offene Hinweise, ein ausgeblendeter), `recalls-first` (noch nie geprüft), `recalls-unreachable`, `recalls-format` (der Abruf scheitert) und `recalls-none` (der Server prüft nicht);
  - WLAN des Pi: `pi-no-own-wlan` (noch nicht eingerichtet), auch zusammen mit `pi-http` oder `pi-untrusted` (nur über http zu erreichen) oder `pi-080` (der Druckdienst kann es noch nicht).
- **Eingriffe** über `stowlyMock` in der Konsole des Browsers, etwa `stowlyMock.setOnline(false)`, `setPiReachable(true)`, `setPiProblem("permission")` oder `setPrintOutcome("unknown")`. Seit Stufe 2 dazu `setPushState("denied")`, `setPushPermission("default")` (die Antwort auf die nächste Frage nach der Erlaubnis), `setPushTestResult("gone")` (die Antwort des Push-Dienstes auf die nächsten Testnachrichten) `setIntegrations({ timezone: "Europe/Vienna" })` (ersetzt Teile des Zustands der Integrationen; die Zeitzone gilt auch für die Monate der Statistik; `null` stellt die Beispiele der Ausgangslage wieder her) und `setHaState("unreachable")` (jeder Zustand von Home Assistant, mit dem Satz des Servers als letztem Fehler). Seit 0.6.0 dazu `setAiCheckResult("key_rejected")` (das Ergebnis von „Prüfen“) und `setCookOutcome("timeout")` (wie die nächsten Aufträge ausgehen, `"done"` oder ein Grund aus `CookFailure`). Seit 0.9.0 dazu `setRecalls(…)` (ein eigener Stand der Rückrufe), `setPiSetupConflict("setup_failed")` und `losePiSetupAnswer()` (das nächste Einrichten am Pi scheitert mit diesem Grund oder bleibt ohne Antwort).
- **Einkaufsliste:** Was der Server selbst schreibt (automatische Einträge, Sperre, Erledigen durch Einlagern; Protokoll 7.6), spielt die Attrappe beim nachgespielten Abgleich nach: mit ihrer Verzögerung, ohne Server erst nach `stowlyMock.setOnline(true)`.
- **Statistik:** Die Attrappe rechnet sie wie der Server aus allen Packungen, auch denen jenseits der Aufbewahrungsdauer; die Beispieldaten haben dafür einen Verlauf über gut 13 Monate.
- **Scannen:** Die Attrappe zeigt unter `/scan` einen Platzhalter; mit `/scan?scan=real` lädt der Entwicklungsserver die echte Scan-Ansicht auf den Beispieldaten.

Wer darf was importieren, prüft `src/contract/boundaries.test.ts`.

## Starten

Ein Prozess auf Port 8010 liefert Schnittstelle und Web-App, genau wie später im Container:

```
cd web
npm run build
cd ..
python -m stowly --dev
```

Dann <http://localhost:8010>. Im Entwicklungsmodus (`--dev`) legt der erste Start das Haushalts-Passwort `stowly` an, als Hash wie jedes Passwort; ein in der App geändertes bleibt. Unter `/api/docs` steht die Beschreibung der Schnittstelle.

Wo der Server lauscht und seine Dateien findet, steht im Code. Aus dem Repository gestartet, lauscht er an `127.0.0.1:8010` ohne HTTPS, legt die Datenbank in `data/` im Repository und liefert die Web-App aus `web/dist`. Für Entwicklung und Tests ändern das Argumente, keine Umgebungsvariablen: `--port`, `--https-port`, `--data-dir`, `--web-dir` und `--host`, etwa `python -m stowly --dev --port 8012 --https-port 8444 --data-dir <Ordner>`. Alle nennt `python -m stowly --help`. Aus der Umgebung liest der Server nur die fünf Variablen unter [Betrieb](#betrieb) ([`docs/integrationen.md`](docs/integrationen.md), Abschnitt 7).

Aus dem **übergeordneten** Ordner heraus gestartet, hält Python den Ordner `stowly` selbst für das Paket. Dort deshalb mit `-P` starten: `python -P -m stowly --dev`.

## Betrieb

Ausgeliefert wird ein Linux-Container für `linux/amd64`: das Image `xbitwinsdkx/stowly` auf Docker Hub, dasselbe unter `ghcr.io/xbitwinsdkx/stowly`. Diese Datei als `docker-compose.yml` speichern (sie liegt so auch im Repository):

```yaml
services:
  stowly:
    image: xbitwinsdkx/stowly:latest
    container_name: stowly
    restart: unless-stopped
    ports:
      - "8010:8010" # Web-App über HTTP
      - "8443:8443" # Web-App über HTTPS
    environment:
      - STOWLY_TIMEZONE=Europe/Berlin
    volumes:
      - stowly-data:/data
volumes:
  stowly-data:
    name: stowly-data
```

- **Start:** im Ordner der Datei `docker compose up -d`, dann `http://<IP-Adresse des Rechners>:8010` öffnen, etwa `http://192.168.1.10:8010`. Wer die Seite zuerst öffnet, vergibt das Haushalts-Passwort; der Einrichtungsassistent führt durch den Rest.
- **Aktualisieren:** in der App unter Einstellungen → Sicherung „Jetzt sichern“, dann `docker compose pull` und `docker compose up -d`. Neue Versionen meldet die App.
- **Passwort vergessen:** `docker compose exec stowly python -m stowly --set-password` setzt ein neues, ohne Neustart; angemeldete Geräte bleiben angemeldet.

Alles andere stellt man in der App ein: Passwort, Sicherung, Benachrichtigungen, Updates, Home Assistant und den Schlüssel für die Vorschläge von Claude. Als Umgebungsvariablen liest Stowly nur diese fünf; jede weitere kommt als eigene Zeile unter `environment` dazu, etwa `- STOWLY_OFF_ENABLED=0`:

| Variable | Wofür | Ohne sie |
|---|---|---|
| `STOWLY_TIMEZONE` | Zeitzone für „heute“ und alle Uhrzeiten, als IANA-Name | `Europe/Berlin` |
| `STOWLY_OFF_ENABLED` | `0`: Barcodes nie bei Open Food Facts nachschlagen und keine Rückrufe prüfen | `1` |
| `STOWLY_LOG_LEVEL` | Fehlersuche: `debug` zeigt mehr | `info` |
| `STOWLY_CSP` | ersetzt die Regel, was der Browser laden darf (Content-Security-Policy); `off` schaltet sie ab | die eingebaute Regel |
| `STOWLY_HA_CA` | Pfad zur eigenen Zertifizierungsstelle, falls Home Assistant über HTTPS ein eigenes Zertifikat hat, etwa `/data/ha-ca.pem` | die des Systems |

Andere Namen mit `STOWLY_` nennt der Start im Protokoll. Gab es einen davon bis 0.6.1 und fiele ohne ihn still etwas aus, startet Stowly nicht und sagt, wohin der Wert jetzt gehört ([`CHANGELOG.md`](CHANGELOG.md), 0.7.0). Die Anleitung steht in [`docs/betrieb.md`](docs/betrieb.md): Abschnitt 3 (Start mit Docker Compose), 9 (Aktualisieren, auf beiden Wegen) und 19 (per Mausklick in DSM, mit dem Notweg fürs Passwort).

**HTTPS.** Auf Port 8443 spricht Stowly selbst HTTPS, mit einem Zertifikat aus seiner eigenen Zertifizierungsstelle; der Einrichtungsassistent zeigt, wie die Geräte ihr vertrauen. **Offline-Betrieb, Installation als App und Kamera funktionieren nur über die HTTPS-Adresse**: Das verlangen die Browser. Über `http://<LAN-IP>:8010` läuft Stowly nur als Online-Webseite ohne Scan. Ein Reverse Proxy davor (Nginx Proxy Manager, der von Synology DSM, Tailscale) geht auch, ist aber nicht nötig. Stowly ist für das Heimnetz gebaut: die Ports nicht ins Internet freigeben.

**Abhängigkeiten.** Die Python-Pakete im Image sind auf Version und Prüfsumme festgelegt: `server/requirements.lock` für Server und Druckdienst, `print/requirements-brother.txt` für die Brother-Bibliothek. Es sind die Versionen, mit denen die Tests laufen. Wer in einer `pyproject.toml` eine Abhängigkeit ergänzt oder in der Entwicklungsumgebung eine aktualisiert, erneuert die Sperrdatei: im Ordner `server` `python tests/test_requirements_lock.py`. Sonst schlägt genau dieser Test fehl. Anleitung: [`docs/betrieb.md`](docs/betrieb.md), Abschnitt 9.1.

**Releases und Updates.** Jede Version erscheint auf GitHub als Release und als Image `xbitwinsdkx/stowly:X.Y.Z` auf Docker Hub und unter `ghcr.io/xbitwinsdkx/stowly`, ohne die Brother-Bibliothek (wer sie braucht, baut selbst: [`docs/betrieb.md`](docs/betrieb.md), Abschnitt 12). Bevor ein Image hochgeladen wird, startet und prüft GitHub Actions es (`scripts/image_smoke.py`). Mit Docker Compose wird von Hand aktualisiert, wie oben. Wer den Container per Mausklick angelegt hat, etwa in Synology DSM, aktualisiert per Knopf in der App; das Update führt der Updater-Container aus ([`docs/betrieb.md`](docs/betrieb.md), Abschnitt 19.3). Veröffentlichen: [`docs/betrieb.md`](docs/betrieb.md), Abschnitt 9.4; was sich je Version ändert: [`CHANGELOG.md`](CHANGELOG.md).

Betrieben wird Stowly bisher auf einer Synology mit DSM 6.2.4, per Mausklick angelegt ([`docs/betrieb.md`](docs/betrieb.md), Abschnitt 19). Auf dem Entwicklungsrechner gibt es kein Docker.

## Rechte

Alle Rechte vorbehalten. Der Code ist zum Ansehen öffentlich, eine Lizenz zum Verwenden, Ändern oder Weitergeben gibt es nicht. Beiträge von außen nimmt das Repository nicht an.

## Hinweise

- Produktdaten und Vorschaubilder stammen von [Open Food Facts](https://world.openfoodfacts.org) (ODbL). Dabei gehen die Barcodes unbekannter Produkte an deren Server, schon beim Scannen (damit der Name gleich im Dialog steht), auch wenn danach nichts eingelagert wird; abschaltbar mit `STOWLY_OFF_ENABLED=0`.
- Rückrufe (seit 0.9.0): Einmal am Tag lädt der Server die öffentliche Liste von [lebensmittelwarnung.de](https://www.lebensmittelwarnung.de) und vergleicht sie bei sich mit dem Bestand. Das Portal sieht dabei nur die Internetadresse des Anschlusses und „Stowly“ mit der Version, nichts vom Bestand. Abschaltbar in der App unter „Funktionen“ ([`docs/betrieb.md`](docs/betrieb.md), Abschnitt 25).
- Vorschläge von Claude (seit 0.6.0) gibt es nur mit einem eigenen API-Schlüssel von Anthropic, und nur auf Knopfdruck. Dann gehen Name, Marke, Größe und Anzahl der Produkte im Bestand mit den Tagen bis zum MHD an Anthropic, dazu der Wunsch und die gewählten Zutaten; nie Zonen, Barcodes, Bilder, Geräte oder die Einkaufsliste. Die Kosten trägt das Konto des Schlüssels ([`docs/integrationen.md`](docs/integrationen.md), Abschnitt 13). Die Such-Links zu Cookidoo und Chefkoch öffnet das Gerät selbst; diese Seiten sehen nur die Suchbegriffe.
- Bezeichner im Code sind englisch, Oberfläche, Kommentare und Dokumentation deutsch.
