# Stowly – Plan: Compose zum Kopieren, Variablen nur wo nötig (0.7.0)

## Kontext

Du hast zwei Dinge bemängelt:
1. Compose-Datei und `.env` sehen alt aus und zeigen nicht auf das veröffentlichte Image. Gewünscht ist eine Variante zum Kopieren; niemand soll erst ein Skript ausführen oder Dateien holen müssen.
2. Der Code ist aufgebläht: Für fast jede Einstellung gibt es eine Umgebungsvariable. Die soll es nur geben, wo sie nötig ist.

**Der Stand heute:** Stowly liest 29 Umgebungsvariablen (`server/stowly/config.py:594-661`). Neun davon setzt das Image selbst als `ENV` (`Dockerfile:99-107`), zehn sind ein zweiter Weg neben der App und sperren dort die Einstellung. Die Compose-Datei baut selbst und verlangt eine `.env` mit 131 Zeilen Vorlage.

**Ziel:**
1. Eine Compose-Datei zum Kopieren, ohne `.env` und ohne Skript.
2. Umgebungsvariablen nur, wo es keinen anderen Ort gibt: 5 statt 29. Das Image setzt keine mehr.
3. Dein NAS übersteht das Update, und GitHub Actions beweist das vorher am gebauten Image.

**Bilanz, grob:** 13 → 0 `ENV`-Zeilen im Image, `config.py` 673 → rund 430 Zeilen, das Update-Skript samt Tests (892 Zeilen) weg, `.env.example` (131 Zeilen) weg. Keine Migration der Datenbank.

**Wie der Plan entstand:** Bestandsaufnahme aller 54 Variablen, drei unabhängige Entwürfe, drei Gutachten, eine Gegenprüfung. Was dein NAS betrifft, habe ich danach selbst am Code nachgesehen: Der Updater dort (0.5.1) ist Zeile für Zeile der von heute, und alle Werte, die ein altes Image je gesetzt hat, sind von 0.2.0 bis 0.6.1 dieselben.

## Ausgangspunkte

**Von dir:**
- Eine Compose-Datei im Stil deines Vorbilds, mit dem veröffentlichten Image, zum Kopieren.
- Variablen nur, wo nötig.

**Von mir gesetzt** (sag, wenn du es anders willst):
- **Mit Compose aktualisiert man von Hand** (zwei Befehle). Der Updater-Container bleibt für Container ohne Compose, also für dein NAS.
- **0.7.0 darf brechen,** wenn im CHANGELOG unter „Von Hand“ steht, was zu tun ist. Nichts fällt still aus.
- **GitHub Actions startet das gebaute Image,** bevor es veröffentlicht wird. Heute startet kein Test das Image; ein falsch gebautes fiele erst an deinem NAS auf.

## Entschieden

Freigegeben am 01.12.2026; überall gilt die Empfehlung.

1. **Eine gestrichene Variable ist noch gesetzt: Start verweigern statt nur warnen.**
   Empfehlung: verweigern, wenn sonst etwas still ausfiele, etwa die Sicherung, deren Schlüssel nur in der Variable standen. Stowly nennt alle Funde auf einmal, je mit Abhilfe und nie mit dem Wert. Per Knopf läuft nach höchstens drei Minuten wieder 0.6.1. Leere Werte und Reste eines alten Images zählen nicht. Dein NAS trifft es nicht, solange dort keine eigene Variable gesetzt ist; das sehen wir vorher nach („Einführung bei dir“).
2. **Vergessenes Passwort: ein Befehl im Container statt `STOWLY_PASSWORD`.**
   Empfehlung: der Befehl `python -m stowly --set-password`. Er wirkt ohne Neustart. Die Variable verlangte in DSM „Container anhalten → Bearbeiten“ und hielte Vorrang, Sperre in der App und rund 100 Zeilen Tests am Leben. Bei „nein“ bleibt sie als sechste Variable.
3. **`updater/stowly-update.sh` entfällt ganz,** also kein Update per Knopf mit Docker Compose.
   Empfehlung: ja. Es ist genau das Skript, das man erst holen und jede Minute als root starten muss, und mit der neuen Datei kann es nicht arbeiten. Dein NAS nutzt es nicht.
4. **Ein Arbeitszweig `arbeit/0.7` darf nach GitHub, ohne Release.**
   Empfehlung: ja. Am Entwicklungsrechner gibt es kein Docker; nur auf GitHub kann der Image-Test laufen, bevor ein Tag entsteht. `main`, `latest` und die Seite auf Docker Hub bleiben bis zum Release unberührt. Der Zweig ist öffentlich sichtbar wie das Repository, veröffentlicht nichts und wird danach gelöscht.
5. **Fünf Variablen bleiben** (Tabelle unten).
   Empfehlung: ja. Zeitzone und Open Food Facts braucht man wirklich. Log-Stufe, CSP und die Zertifizierungsstelle für Home Assistant sind seltene Auswege ohne Ort in der App und kosten zusammen rund 30 Zeilen. Sag, wenn eine davon auch weg soll.
6. **`docker-compose.usb.yml` entfällt.** Selbst bauen (Brother direkt am Server) wird ein kurzer Abschnitt in der Doku.
   Empfehlung: ja. Die Datei wirkt nur mit selbst gebautem Image; das veröffentlichte enthält die Brother-Bibliothek nicht.

## So sieht es für dich aus

**Im Alltag ändert sich nichts:** dieselbe App, dieselben Daten, das Update per Knopf.

**Die Datei,** wortgleich als `docker-compose.yml` im Repository, im README, in `docs/betrieb.md` 3 und auf Docker Hub:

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

- **Start:** `docker compose up -d`, dann `http://<IP>:8010`.
- **Aktualisieren:** in der App „Jetzt sichern“, dann `docker compose pull` und `docker compose up -d`.
- Eine `.env` gibt es nicht mehr. Dasselbe Image liegt auch unter `ghcr.io/xbitwinsdkx/stowly`.

**Die Variablen, die bleiben:**

| Variable | Wofür | Ohne sie |
|---|---|---|
| `STOWLY_TIMEZONE` | Zeitzone für „heute“ und alle Uhrzeiten | `Europe/Berlin` |
| `STOWLY_OFF_ENABLED` | `0`: Barcodes nie bei Open Food Facts nachschlagen | `1` |
| `STOWLY_LOG_LEVEL` | Fehlersuche: `debug` zeigt mehr | `info` |
| `STOWLY_CSP` | ersetzt die Regel, was der Browser laden darf (Content-Security-Policy); `off` schaltet sie ab | die Vorgabe |
| `STOWLY_HA_CA` | Pfad zur eigenen Zertifizierungsstelle, falls Home Assistant über https ein eigenes Zertifikat hat | die des Systems |

Alles andere steht in der App; nichts ist dort mehr gesperrt. In DSM zeigt ein neuer Container unter „Umgebung“ nur noch fünf Zeilen des Basis-Images. An deinem können alte Zeilen stehen bleiben; sie bewirken nichts.

**In der App:**
- Einrichtung → Updates nennt zwei Wege: „Mit Docker Compose“ (die zwei Befehle, dazu „Den Updater unten nicht anlegen“) und „Per Mausklick angelegt“ mit dem Updater-Container.
- Vergessenes Passwort: `python -m stowly --set-password` im Terminal des Containers, ohne Neustart.

**Von Hand** (im CHANGELOG ganz oben):
- **Dein Fall (Mausklick in DSM, keine eigenen Variablen):** vorher nichts. Danach in DSM `latest` neu laden (sonst nähme DSM beim „Bearbeiten“ womöglich das alte 0.4.0) und den Updater erneuern (er läuft noch mit 0.5.1). Die Schritte stehen unter „Einführung bei dir“.
- **Eigene Umgebungsvariablen:** Mit einer gestrichenen startet 0.7.0 nicht und nennt sie; per Knopf läuft dann 0.6.1 weiter. Den Grund zeigt `update/log` im Datenordner (am NAS in der File Station). Vorher also: Zeile löschen, neu starten, Wert in der App eintragen:
  - **Einstellungen:** `STOWLY_PUSH_CONTACT` (Einrichtung und Zugang), `STOWLY_BACKUP_RECIPIENTS` (Sicherung), `STOWLY_HA_URL`, `STOWLY_HA_TOKEN`, `STOWLY_HA_TODO_ENTITY` (Home Assistant und Bring!), `STOWLY_ANTHROPIC_API_KEY` (KI-Vorschläge), `STOWLY_UPDATE_REPO` (Schalter „Nach neuen Versionen suchen“).
  - **`STOWLY_HA_SUMMARY_TOKEN`:** „Sensor-Token erzeugen“; der neue Token muss in die `secrets.yaml` von Home Assistant, dann HA neu starten.
  - **`STOWLY_PASSWORD`:** gilt weiter, wenn 0.3.0 oder neuer einmal damit lief (`auth.py:330-350`).
  - **Eigener Wert** in `STOWLY_HOST`, `STOWLY_PORT`, `STOWLY_HTTPS_PORT`: die Port-Zuordnung von Docker, etwa `9000:8010`; in `STOWLY_BACKUP_DIR`: den Ordner als `/backups` einbinden.
- **Docker Compose,** in dieser Reihenfolge:
  1. **Noch unter 0.6.1 die gestrichenen Zeilen aus der `.env` nehmen,** wie eben. Die neue Datei reicht die `.env` nicht durch: Was dort bliebe, fiele ohne Meldung aus, auch die Sicherung (`serverconfig.py:271-277`).
  2. **Die neue Datei mit dem alten Volume,** sonst startet Stowly leer: unter `stowly-data` die Zeilen `external: true` (das Volume gibt es schon) und `name: stowly_stowly-data` (`docker volume ls` zeigt den Namen). Was weiter gelten soll, etwa `STOWLY_OFF_ENABLED=0`, kommt unter `environment`, der Ordner `./backups` als `- ./backups:/backups`.
  3. **Ports:** Bisher war nur `127.0.0.1:8010` offen (`docker-compose.yml:27-30`), jetzt sind es 8010 und 8443 im Heimnetz. Liegt auf 8443 ein Reverse Proxy, die Zeile ändern.
  4. **Die Aufgabe des Skripts löschen.** Sonst meldet die App weiter „Updater bereit“, und jedes Update per Knopf scheitert. Auch wer bei alter Datei und Skript bleibt, braucht Schritt 1: Sonst scheitert jeder Start von 0.7.0 (`updater/stowly-update.sh:314-346`).
- **Ohne Docker** läuft Stowly nur noch aus dem geklonten Repository.

## 1. Compose und Doku

- **Dateien:** `docker-compose.yml` wird wörtlich die Datei oben, 15 statt 58 Zeilen. Gelöscht: `.env.example`, `docker-compose.usb.yml`, der Ordner `updater/`.
- **`docs/betrieb.md`:**
  - 3 neu: Datei, Tabelle, der Kasten „Von einer älteren Compose-Datei kommen“ und freiwillige Zeilen: Log begrenzen, `cap_drop: ALL`, `no-new-privileges` (so lief die alte Datei).
  - 8.5 und 21.3 entfallen; 9 beschreibt beide Wege; 12 schrumpft auf „Selbst bauen“ mit dem USB-Block; 17.4 nimmt die CA aus dem Datenordner (`STOWLY_HA_CA=/data/ha-ca.pem`) statt aus einer Override-Datei.
  - 19: `xbitwinsdkx/stowly` statt `<konto>`, der Notweg fürs Passwort, der neue Befehl, vor jedem „Bearbeiten“ in DSM `latest` neu laden. Die Nummern 9 und 19 bleiben, weil Meldungen sie nennen.
  - Dazu jede Stelle mit `.env`, `--build`, `docker-compose.override.yml`, `git pull` oder dem Ordner des Repositorys: 1, 4, 10, 11, 13 bis 15, 17, 18, 20 und die Prüflisten A bis N.
- **Übrige Doku:** README (der Abschnitt „Betrieb“ ist heute überholt), `docs/integrationen.md` (7, 10, 12), `docs/sync-protokoll.md`, `docs/pruefliste.md` (neuer Abschnitt Z), `docs/dockerhub.md` (alle fünf Variablen).
- **Doku-Tests** (`server/tests/test_install_docs.py`, neu):
  - Die Compose-Datei ist an vier Stellen dieselbe und passt zu `EXPOSE` und `VOLUME`.
  - Kein gestrichener Name und keines der Wörter `.env`, `env_file`, `docker-compose.override.yml`, `stowly_stowly-data`, `TZ` in README, `docs/`, `server/stowly`, `web/src` und den Kommentaren des Dockerfiles (`Dockerfile:23, 43, 80-82`). Ausnahmen: CHANGELOG, der Kasten in `betrieb.md` 3, alte Pläne, datierte Einträge der Prüfliste. `test_dockerhub_description.py:91-99` vergleicht künftig mit `ENVIRONMENT`.
  - Zugabe, nicht verlangt, aber billig: Verweise „docs/betrieb.md, Abschnitt N“ aus dem Code treffen eine Überschrift; der neueste Abschnitt im CHANGELOG hat höchstens 4000 Zeichen (mehr zeigt die App nicht, `contract/api.py:71`).

## 2. Variablen im Server

- **Eine Regel statt einer Tabelle aller Namen:** `config.py` kennt, was es liest (`ENVIRONMENT`), und eine Abbruch-Liste (`REFUSED`: je Name ein Satz, bei sieben Namen der harmlose alte Wert).
  - **Abbruch,** wenn sonst etwas still ausfiele oder woanders liefe: Exit-Code 2, alle Funde auf einmal, je ein Satz Abhilfe, nie ein Wert. Für `STOWLY_HOST` und `STOWLY_PORT` nennt der Satz die Port-Zuordnung von Docker, nie `--host` oder `--port`.
  - **Nur genannt** wird jeder andere gesetzte Name mit `STOWLY_`: eine Warnzeile, Stowly läuft. Früher gültige Namen (Reste eines älteren Images, Namen der alten Vorlage) stehen unter „Ohne Wirkung, nichts zu tun:“, damit niemand sie in DSM löscht; der Rest unter „Unbekannt, ohne Wirkung:“, auch Tippfehler wie `STOWLY_OFF_ENABLD`.
  - **Leer heißt nicht gesetzt,** wie heute (`config.py:107-111`); nur `STOWLY_OFF_ENABLED=` heißt weiter „aus“ (`config.py:36`). Sonst startete 0.7.0 an keiner Compose-Anlage nach Vorlage: Sie hat zehn leere Zeilen der Abbruch-Liste (`.env.example:12-90`).
  - **Tests:** jeder der 29 Namen von 0.6.1 und der fünf Compose-Namen, mit harmlosem und mit eigenem Wert; die Vorlage von 0.6.1 als Umgebung startet.
  - Die Abbruch-Liste ist Übergangscode: Sie kann mit einer späteren Version wieder entfallen.
- **Schicksal jeder Variablen:** in der Tabelle am Ende. Den Start verweigern außer den Namen unter „Eigene Umgebungsvariablen“ auch ein eigener Wert in `STOWLY_DATA_DIR`, `STOWLY_WEB_DIR` oder `STOWLY_PI_BUNDLE` und, weil nur noch Argument, `STOWLY_DEV`, `STOWLY_OFF_URL`, `STOWLY_ANTHROPIC_BASE_URL`.
- **`STOWLY_HA_CA` bleibt,** wie sie ist. Eine Datei `ha-ca.pem` im Datenordner wäre ein neuer Mechanismus gewesen; eine ersetzte Datei hätte ohne Hash im Fingerabdruck nie gewirkt (`haconfig.py:196`).
- **Vorrang fällt:** in `serverconfig.py`, `haconfig.py`, `hacheck.py` und `aiconfig.py`, samt jedem 409 „kommt aus der Umgebung“.
- **Passwort:** Es zählt nur noch der Hash; `--dev` legt `stowly` beim ersten Start als Hash an. `--set-password` weigert sich unter einem anderen Benutzer als dem Besitzer der Datenbank: Als root hinterließe es Dateien, die der Server (Benutzer 10001) nicht schreiben kann.
- **Vertrag:** Kein Feld fällt weg, keines kommt dazu; es entfällt nur der Wert `env`. Eine zwischengespeicherte ältere App verlangt die Quellen nur als Text (`web/src/core/http.ts:470, 493, 497`). Das prüft neu ein Test gegen `docs/openapi.json` von 0.6.1; die heutige Prüfung vergleicht nur Modelle mit erzeugten Dateien (`server/tests/test_contract.py:29-34`).
- **Entwicklung und Tests** nehmen Argumente: neu `--https-port`, `--data-dir`, `--web-dir`, dazu `--off-url` und `--anthropic-url` (nur mit `--dev`, nur 127.0.0.1).

## 3. Das Image

- **Ein Mechanismus: Der Ort steht im Code.** `config.py` unterscheidet schon heute Quell-Checkout und Installation und wählt danach `/data` (`config.py:90-92, 597-604`). Künftig gilt das für alles:
  - **Im Image (installiert):** Adresse `0.0.0.0`, HTTP 8010, HTTPS 8443, Daten `/data`, Web-App `/app/web`, Pi-Paket `/app/pi-bundle.tar.gz`.
  - **Im Quell-Checkout:** `127.0.0.1`, 8010, kein HTTPS, `data/`, `web/dist`, das Pi-Paket im Speicher.
  - **„Installiert“ heißt Image.** Ein ohne Docker nach site-packages installierter Server startet nicht mehr; diesen Betrieb nannte nur die Vorlage (`.env.example:120-125`).
- **Dockerfile:** keine `ENV`-Zeile. Auch die drei Bau-Argumente fallen: Das Repository der Releases wird die Konstante `UPDATE_REPO`, Herkunft und Tag braucht das Image nicht mehr (Teil 4). Wörtlich wie in 0.6.1 bleiben `FROM python:3.12-slim`, der Benutzer `stowly` (uid 10001), `WORKDIR /app`, `VOLUME`, `EXPOSE` und `CMD ["python", "-m", "stowly"]`; ein pytest hält sie fest.
- **Unvollständig heißt: kein Start.** Fehlen im Image `index.html` oder das Pi-Paket, endet der Start mit Exit-Code 3. Dieselbe Prüfung bricht als `python -m stowly --check` schon den Bau ab.
- **„healthy“ heißt erreichbar:**
  - Heute fragt die Probe (der Healthcheck) 127.0.0.1 und bleibt grün, wenn der Server nur dort lauscht; der Updater löscht dann den alten Container (`updater/run.py:1149-1169`).
  - Neu: `python -m stowly.healthcheck`, rund 40 Zeilen. Es fragt `/api/health` über die eigene Netzadresse des Containers, fest auf 8010; ohne Netz gilt 127.0.0.1. Wer im Container `--host` oder `--port` verstellt, wird deshalb nie healthy.
  - Es lädt nur die Standardbibliothek, nicht `stowly.config`: Der Import kostet hier rund 50 ms, am NAS ein Vielfaches, bei 5 Sekunden Frist. Ein Test hält das fest, der Image-Test misst die Dauer.
- **Warum dein Update das aushält.** Der Updater am NAS (0.5.1) ist der Code von heute: `git diff v0.5.1 HEAD -- server/stowly/updater` ist leer. Seine Klonregel (`updater/clone.py:63-96`), nachgerechnet:
  - Gleicht die Umgebung dem alten Image, bleibt nichts kleben; Befehl und Probe kommen vom neuen Image.
  - Ein abweichender Rest wie `STOWLY_IMAGE_TAG=0.4.0` bleibt kleben; niemand liest ihn mehr.
  - Lässt sich das alte Image nicht ansehen oder schreibt DSM sein Profil zurück, klebt alles: derselbe Befehl, die festen Werte, und die alte Probe bekommt Antwort.

## 4. Updater und Texte der App

- **Das Skript entfällt** samt 30 Tests. Mit der neuen Datei kann es nicht arbeiten: Es verlangt `STOWLY_IMAGE` und `STOWLY_VERSION` als X.Y.Z in einer `.env` (`updater/stowly-update.sh:214-219, 319`). Das Protokoll in `/data/update` bleibt.
- **Der Befehl für den Updater-Container** fragt Docker nach dem Image des laufenden Containers:

  ```
  img=$(/usr/local/bin/docker inspect --format '{{.Image}}' <ID>) && { /usr/local/bin/docker rm -f stowly-updater; /usr/local/bin/docker run -d --name stowly-updater … --volumes-from <ID> "$img" python -m stowly.updater; }
  ```

  - Der Updater läuft so immer mit dem Image des Servers, auch bei einer Vorabversion.
  - Gelöscht wird der alte erst, wenn die Abfrage gelang: Eine vergessene Aufgabe mit alter ID richtet nichts mehr an.
- **Der Updater** liest keine Umgebung mehr (`updater/run.py:1420-1421`). An einem Compose-Ziel schreibt er kein Lebenszeichen (`update/updater`) und löscht sein altes: Die App zeigt nicht mehr „Updater bereit“ (heute: bereit, Absage erst beim Installieren, `updater/run.py:1032-1033`).
- **Texte:**
  - Einstellungen → Aktualisierung: Hat sich nie ein Updater gemeldet, steht statt „lässt sich nicht installieren“ ein Hinweis mit beiden Wegen.
  - Meldet sich noch das alte Skript (es tut das, solange seine Aufgabe läuft, `updater/stowly-update.sh:96-120`), steht dabei: Es arbeitet nur mit der alten Compose-Datei samt `.env`; sonst die Aufgabe löschen.
  - Nach einem gescheiterten Update nennt die App auch den Weg von Hand und `docker rm -f stowly-updater`.
  - Alle Sperren entfallen: rund 125 Zeilen App, 160 in Attrappe und Fake-Server.

## 5. Tests und der Start des Images in GitHub Actions

- **Ein Skript,** `scripts/image_smoke.py`, nur Standardbibliothek.
  - **Es prüft den Kandidaten, nichts anderes:** Jede Stufe vergleicht die Image-ID des laufenden Containers mit der des Kandidaten, und nichts lädt nach (`up --pull never`). Sonst holte Compose für `xbitwinsdkx/stowly:latest` das veröffentlichte 0.6.1, und Grün bewiese nichts.
  - **Bei jedem Push** auf `main` und `arbeit/**`: alle sieben Stufen, üblich gut 10 Minuten; der Job hat eine Frist von 50 Minuten, damit der Hinweis am Ende auch im schlechtesten Fall noch entsteht.
  - **Im Release** zwischen Bau und Hochladen (heute ein Schritt, `release.yml:111-128`): die Stufen 1 bis 3 und das Update aus Stufe 5, dann derselbe Bau aus dem Cache und ein Vergleich der Image-ID. Bei Rot wird nichts veröffentlicht. Die Gegenproben (Stufe 7) prüfen Code, nicht den Bau, und bleiben dem Push. Frist 45 statt 30 Minuten. Dazu prüft `scripts/release.py --check` dort, dass `UPDATE_REPO` das Repository des Laufs nennt; ein Fork ohne eigenes `UPDATE_REPO` fragte sonst das Original nach neuen Versionen.
  - **Die alten Images** 0.5.1 und 0.6.1 kommen von `ghcr.io` ohne Anmeldung (so in Runde 0 bewiesen), sonst von Docker Hub; der Lauf bleibt bei `contents: read`.
- **Stufen:**
  1. **Abbild:** Die Umgebung hat genau die fünf Namen des Basis-Images, darunter `PYTHON_VERSION` und `PYTHON_SHA256`; die Probe ist die neue.
  2. **Compose:** `docker-compose.yml` unverändert, dazu einmal mit den freiwilligen Zeilen. Vom Runner aus, also von außen: `/api/health` über 8010, die Web-App, HTTPS über 8443, das Pi-Paket. Passwort setzen, `down` und `up`: Es gilt noch.
  3. **Reste:** das neue Image mit allen 13 alten Werten, altem Befehl und alter Probe, dazu mit der Vorlage von 0.6.1 als Umgebung: healthy, von außen erreichbar, das Log nennt die Reste.
  4. **Verweigerter Start:** `STOWLY_PORT` allein und zusammen mit `STOWLY_DATA_DIR` enden mit Exit-Code 2 und nennen den Namen, nie den Wert; ab Runde 2 auch `STOWLY_BACKUP_RECIPIENTS`. Die Werte entstehen im Lauf, nie 9000, denn die Abhilfe nennt selbst „9000:8010“. Ein Image ohne `index.html` endet mit Exit-Code 3.
  5. **Dein Weg, mit echten Teilen:** eine Registry im Lauf mit dem veröffentlichten 0.6.1 und dem Kandidaten als 99.0.0 (ausgedacht), ein Container wie aus DSM (0.6.1, Umgebung von 0.4.0), der Updater aus dem Image 0.5.1.
     - Vorher über die Schnittstelle eingerichtet, was dein NAS nutzt: Passwort, Push-Kontakt, Sicherung, Update-Schalter, Home Assistant (Adresse, Token, Liste), Sensor-Token, API-Schlüssel. Alles Testwerte, die der Lauf selbst erzeugt.
     - **Das Update** endet mit `done`: healthy, von außen über HTTP und HTTPS erreichbar, die neue Probe. Alles Eingerichtete gilt weiter, „Jetzt sichern“ legt eine Datei in den Ordner, die Zertifizierungsstelle hat denselben Fingerabdruck, das Geräte-Token von vorher gilt.
     - Danach der Befehl aus der App, wörtlich, mit `sh` und `bash` (der Lauf verlinkt `/usr/local/bin/docker`, `updater/command.py:18`), ein Update durch den neuen Updater und der Rückweg von Hand auf 0.6.1.
     - **Stand 11.12.2026:** Seit 0.7.2 startet Stufe 5 von der Version beim Anwender (`RUNNING_VERSION` im Skript) und geht auf sie zurück; 0.6.1 bleibt Quelle der Reste (Stufen 1 und 3) und Ausgangspunkt von Stufe 7.
  6. **Compose-Ziel:** der Befehl aus der App gegen den Container aus Stufe 2: kein Lebenszeichen.
  7. **Gegenproben:** Ein Image, das nur an 127.0.0.1 lauscht, und ein Container mit einer verweigerten Variable (in Runde 1 `STOWLY_DEV=1`, solange der zweite Weg noch wirkt; ab Runde 2 `STOWLY_PUSH_CONTACT`) enden mit `failed`; 0.6.1 läuft wieder, healthy und von außen erreichbar. Eine eigene Stufe, weil ein Rot hier etwas anderes heißt: Ein Update kam durch, das scheitern muss.
- **Suiten:** Server 2108 → rund 2060, Web-App 1479 → rund 1450, e2e 106 → rund 104 (nur lokal, vor jedem Tag). Kein Test hängt am Kalendertag.

## Umsetzung

Wie bisher, jetzt mit Fable 5.2 (dem Modell der Sitzung) und maximalem Aufwand; die Worker committen nicht. Jede Runde läuft als Workflow und endet mit allen Suiten grün, auch e2e. Je Runde fasst jede Datei nur einer an. Mir gehören der Plan, der Vertrag (`server/stowly/contract/`, `docs/openapi.json`, `web/src/contract/api.gen.ts`, `test_contract_compat.py`) und die Starteinträge der Vorschau außerhalb des Repositorys.

| Runde | Wer | Dateien |
|---|---|---|
| 0 | Prüfstand | `scripts/image_smoke.py`, `server/tests/test_image_smoke.py`, `.github/workflows/tests.yml` |
| 1, 2 | Server | `server/stowly` ohne `contract/` und `healthcheck.py`; `server/tests`, soweit nicht anders vergeben |
| 1 | Image | `Dockerfile`, `server/stowly/healthcheck.py`, `scripts/*`, `.github/workflows/*`, `test_healthcheck.py`, `test_image*.py` |
| 1, 2 | e2e | `web/e2e` |
| 2 | Web-App | `web/src` außer `contract/api.gen.ts` |
| 2 | Compose und Pipeline | `docker-compose.yml`, die gelöschten Dateien, `.gitignore`, `.dockerignore`, `.gitattributes`, `Dockerfile` (Kommentare), `.github/workflows/*`, `scripts/*`, `test_install_docs.py`, `test_dockerhub_description.py`, `test_image*.py` |
| 2 | Doku 1 | `docs/betrieb.md` |
| 2 | Doku 2 | `README.md`, `CHANGELOG.md`, die übrigen Anleitungen unter `docs/` |

- **Runde 0, der Prüfstand zuerst,** auf dem Zweig `arbeit/0.7`; `tests.yml` läuft bei `push` auch für `arbeit/**` (bleibt als Regel).
  - Der Zweig beginnt beim lokalen `main`. Damit geht auch der Test-Fix von heute mit (feste Uhr in den Tests zu „Was koche ich?“); `main` auf GitHub bleibt bis zum Release rot, es sei denn, du willst den Fix vorab dort haben.
  - Fest für alle Arbeiter: die Namen `ENVIRONMENT`, `REFUSED`, `UPDATE_REPO` in `config.py` und die Zeilenanfänge „Konfigurationsfehler:“ (wie heute), „Ohne Wirkung, nichts zu tun:“, „Unbekannt, ohne Wirkung:“.
  - Fertig, wenn Stufe 2 (mit der Datei von Docker Hub) und das Update aus Stufe 5 gegen den unveränderten Stand grün sind; erst dann sagt ein Rot etwas über 0.7.0. Den Befehl aus der App gibt es dort noch nicht (`updater/command.py:57-58`); der Schritt beginnt mit Runde 1.
- **Runde 1, das Image ohne Umgebung:** die Teile 3 und 4 und aus Teil 2 die Regel; der zweite Weg wirkt noch.
  - Vertrag und `web/src` fasst niemand an: Drei Beschreibungen (`contract/api.py:551, 698, 803`), der Hinweis mit `STOWLY_IMAGE_REF` (`UpdatesStep.tsx:180`) und der Befehl der Attrappe (`web/src/mock/core.ts:568-569`) bleiben eine Runde alt.
  - Fertig, wenn das Dockerfile keine `ENV`-Zeile hat und alle sieben Stufen grün sind; die Stufen 4 und 7 nehmen dafür Namen, die schon in Runde 1 verweigert werden.
- **Runde 2, der zweite Weg entfällt, Compose zum Kopieren.**
  - Server, je Schritt pytest grün: Passwort; Push, Updates, Sicherung; Home Assistant und Sensor; KI-Schlüssel; zuletzt die ganze Abbruch-Liste.
  - Vertrag: vorab der Test gegen 0.6.1; der Wert `env` fällt erst am Ende, sonst scheiterte jeder noch nicht umgebaute Zweig (`serverconfig.py:171, 178, 369-380`). `test_contract.py` bleibt unberührt; es prüft keine Enum-Werte.
  - Web-App: kein Vergleich mit `"env"` bleibt. e2e: neu der Start mit gestrichener Variable und mit dem Rest `STOWLY_HOST=0.0.0.0`.
  - Doku 1: `web/src/features/settings/haSnippet.test.ts` liest jeden `yaml`-Block aus `betrieb.md`; kein neuer darf `rest:`, `template:` oder `recorder:` am Zeilenanfang haben.
  - Compose und Pipeline: der Image-Test im Release (Teil 5): in `release.yml` zwischen Bau und Hochladen die Stufen 1 bis 3 und das Update aus Stufe 5, danach derselbe Bau aus dem Cache mit Vergleich der Image-ID, Frist 45 statt 30 Minuten. Dazu fallen die Verweise auf `updater/stowly-update.sh` in `server/stowly` (etwa `updater/run.py`, `api/update.py`, `updates.py`); `test_install_docs.py` sucht auch danach.
  - Fertig, wenn `config.py` genau fünf Namen liest, die Typprüfung der App ohne `env` durchläuft, alle sieben Stufen grün sind und `release.yml` das Image vor dem Hochladen startet.
- **Runde 3, prüfen und Vorabversion:** alles aus „Verifikation“, zwei Gegenprüfer, nur lesend (Verhalten, Texte), `python scripts/release.py 0.7.0`. `v0.7.0-rc.1` kommt nur auf einen Commit, dessen voller Lauf auf dem Zweig grün war, und erst auf dein Wort; `latest` zeigt weiter auf 0.6.1.
- **Runde 4, mit dir:** `v0.7.0` auf demselben Commit, wieder erst auf dein Wort. `main` schiebe ich erst danach, denn `dockerhub.yml` überträgt die Beschreibung sofort. Dann die Punkte der Einführung; die Ergebnisse kommen nach `docs/pruefliste.md`, Abschnitt Z.

## Einführung bei dir

**Schon heute, zwei Minuten:** DSM → Docker → Container → `stowly` → Details → Terminal → Erstellen. Dort vier Zeilen tippen und mir schicken, was erscheint. Die zweite Zeile zeigt nur Namen, keine Werte; so landet kein Geheimnis im Chat.
- `python -m stowly --version`: Bei `stowly 0.6.1` geht der neue Notweg fürs Passwort ohne SSH.
- `env | grep -o '^STOWLY_[A-Z_]*' | sort`: Erwartet sind genau die neun Namen des Images (`STOWLY_DATA_DIR`, `STOWLY_HOST`, `STOWLY_HTTPS_PORT`, `STOWLY_IMAGE_REF`, `STOWLY_IMAGE_TAG`, `STOWLY_PI_BUNDLE`, `STOWLY_PORT`, `STOWLY_UPDATE_REPO_DEFAULT`, `STOWLY_WEB_DIR`). So ist „keine eigenen Variablen“ nachgesehen statt angenommen.
- `echo $STOWLY_IMAGE_TAG`: Erwartet ist `0.6.1`. Bei `0.4.0` hängen alte Werte am Container; das hält der Plan aus.
- `id -u`: Erwartet ist `10001`. Bei `0` braucht der Passwort-Befehl SSH und `docker exec -u stowly`.

**Vorabversion:** `v0.7.0-rc.1` kommt erst, wenn der Image-Test grün ist. Dein Stowly bietet sie nicht an.
- Ein Testcontainer damit (leerer Ordner, Ports 8020 und 8444) ist freiwillig: Stufe 5 fährt deinen Weg, und bei einem Fehlschlag kehrt der Updater selbst zurück.
- **Dort „Nach neuen Versionen suchen“ aus lassen.** Dann zeigt der Assistent den Befehl für den Updater gar nicht (`UpdatesStep.tsx:69, 119`). Ausgeführt ersetzte er den Updater deines echten Stowly, denn er heißt immer `stowly-updater` (`updater/command.py:17, 42`).

**Am NAS, nach `v0.7.0`:**
1. „Jetzt sichern“ und die Sicherung herunterladen.
2. „Update installieren“. Erwartet nach ein bis zwei Minuten: „Aktualisiert auf 0.7.0“ (in `update/log` „Aktualisiert von 0.6.1 auf 0.7.0.“). Steht dort „gescheitert“, hat der Updater 0.6.1 samt Datenbank zurückgeholt (`updater/run.py:1175-1220`); der Grund steht in `update/log`.
3. Ansehen: die App am Handy über `https://<NAS>:8443`, denn HTTPS prüft keine Probe; Sicherung, Home Assistant, Sensor, Benachrichtigungen und KI-Vorschläge stehen wie vorher.
4. **Gleich danach, bevor du in DSM etwas am Container öffnest:** unter Registrierung `latest` von `xbitwinsdkx/stowly` neu laden. Lokal ist `latest` wohl noch 0.4.0, denn der Updater lädt nur feste Versionen. Legt DSM beim „Bearbeiten“ daraus neu an, startet Stowly nicht (`db.py:120-127`); die Daten bleiben heil.
5. Den Updater erneuern: den neuen Befehl aus Einrichtung → Updates über den Aufgabenplaner ausführen. Erwartet unter Einrichtung → Updates: „Updater-Container bereit“, und der Hinweis „Der Updater ist älter als Stowly“ verschwindet nach etwa einer halben Minute von selbst, auch auf der offenen Seite (die Version steht als `version=0.7.0` in `update/updater`). Nimmt DSM ihn nicht an, hilft der Befehl mit Image-Namen aus `docs/betrieb.md` 19.3.
6. Melden: welche Namen `env | grep -o '^STOWLY_[A-Z_]*'` im Terminal jetzt zeigt (erwartet: keine, oder nur `STOWLY_IMAGE_TAG`, wenn er vorher auf `0.4.0` stand; die Klonregel lässt ihn stehen) und ob das Protokoll „Ohne Wirkung, nichts zu tun“ nennt. Was dort steht, ist harmlos, auch weitere Namen, solange kein „Konfigurationsfehler“ erscheint. „Umgebung“ nur unter Details ansehen, nie über „Bearbeiten“.

Unverzichtbar sind 1 bis 4; 5 und 6 dürfen ein paar Tage warten.

**Rückweg von Hand:** 0.7.0 bringt keine Migration, und das Image 0.6.1 liegt noch am NAS: einen Container daraus mit demselben Ordner und denselben Ports anlegen. Stufe 5 prüft genau das.

## Verifikation

- **Lokal:** ruff, pytest (Server, Druckdienst), Vertragsprüfung, Typen, vitest, Bau samt Bündelgröße, e2e.
- **GitHub Actions:** dieselben Tests und der Image-Test: voll bei jedem Push, im Release am Image, das hochgeladen wird.
- **Am NAS:** was Actions nicht kann (DSM, Docker 20.10.3, Aufgabenplaner): die Punkte der Einführung.

## Risiken

- **Ein falsch gebautes Image wird healthy, ist aber nicht erreichbar oder ohne Web-App.** Vier Lagen: Der Bau bricht ab; der Server verweigert den Start; die Probe fragt über die eigene Adresse; Stufe 5 lässt den alten Updater ein kaputtes Image zurückrollen. Klebt die alte Probe, tragen die ersten zwei allein. Irrt die neue, führt das zurück auf 0.6.1, nie zum gelöschten Container.
- **Nur HTTPS fällt aus.** Die Probe zählt HTTPS nicht mit, denn Stowly lässt HTTP mit Absicht weiterlaufen (`__main__.py:219-229`). Dann gilt das Update als gelungen, der alte Container ist weg, und die Handys erreichen Stowly nicht. Dagegen stehen die Stufen 2 und 5 am selben Image und Punkt 3 am NAS; zurück geht es von Hand mit 0.6.1.
- **DSM legt beim „Bearbeiten“ aus dem alten `latest` neu an.** Die Falle besteht schon heute. Der Plan fängt sie nicht ab, er beugt vor: Punkt 4, der Satz in `betrieb.md` 19, die einzige Anleitung der App zum Bearbeiten (Sicherung, zweiter Ordner) nennt zuerst das Neuladen von `latest`.
- **Der Runner ist nicht dein NAS:** neueres Docker, kein DSM, kein Aufgabenplaner. Der Prüfstand läuft deshalb zuerst gegen den heutigen Stand; scheitert der alte Updater schon dort, läuft Stufe 5 in `docker:20.10-dind` (ungeprüft). Den neuen Befehl prüft am NAS erst Punkt 5; scheitert schon die Abfrage, bleibt der alte Updater.
- **Umstieg von der alten Compose-Datei:** Stehen die Schlüssel der Sicherung nur in der `.env`, sichert Stowly danach nicht mehr, ohne Meldung: der einzige Weg zu echtem Datenverlust im Plan. Dagegen steht nur die Reihenfolge unter „Von Hand“. Dich betrifft das nicht. Mit `docker-compose` 1.28.5 (DSM 6.2) ist die neue Datei zudem nie geprüft; freiwillig am NAS: `docker-compose config`.
- **Umfang:** Der Image-Test ist der größte neue Baustein (ein Skript, sieben Stufen). Er ist Prüfcode, kein Teil von Stowly, und der einzige Beweis vor deinem NAS. Schlanker ginge es nur mit weniger Sicherheit beim Update per Knopf.

## Nicht enthalten

- **Compose:** kein Update per Knopf, kein Updater als zweiter Dienst. Der Updater zieht das lokale `latest` nicht nach.
- **Übergang:** keine Übernahme alter Werte in die App, keine zweite Lesart.
- **App:** keine Einstellung für Zeitzone, Open Food Facts, Log-Stufe, CSP oder die CA für Home Assistant.
- **Betrieb ohne Docker** aus einem installierten Paket; kein `--pi-bundle`.
- **Vertrag:** Die Quellen-Felder und der Wert `script` bleiben; aufgeräumt wird später.
- **Updater:** keine Änderung an Ablauf, Rückweg, `clone.py` und `docker.py`.

## Anhang: jede Variable auf einen Blick

| Variable | Künftig | Ist sie noch gesetzt |
|---|---|---|
| `STOWLY_TIMEZONE`, `STOWLY_OFF_ENABLED`, `STOWLY_LOG_LEVEL`, `STOWLY_CSP`, `STOWLY_HA_CA` | bleiben | wirkt wie bisher |
| `STOWLY_HOST`, `STOWLY_PORT`, `STOWLY_HTTPS_PORT` | fest im Code: im Image `0.0.0.0`, 8010, 8443; außen regelt es die Port-Zuordnung von Docker | alter Wert des Images: nur genannt; eigener Wert: kein Start |
| `STOWLY_DATA_DIR`, `STOWLY_WEB_DIR`, `STOWLY_PI_BUNDLE` | fest im Code: `/data`, `/app/web`, `/app/pi-bundle.tar.gz`; für Tests Argumente | alter Wert: nur genannt; eigener Wert: kein Start |
| `STOWLY_BACKUP_DIR` | fest: `/backups`, wenn eingebunden und beschreibbar, sonst `/data/backups` | `/backups`: nur genannt; anderer Wert: kein Start |
| `STOWLY_UPDATE_REPO_DEFAULT` | Konstante `UPDATE_REPO` im Code | nur genannt |
| `STOWLY_IMAGE_REF`, `STOWLY_IMAGE_TAG` | entfallen; der Updater-Befehl fragt Docker | nur genannt |
| `STOWLY_PASSWORD` | nur noch in der App; Notweg `--set-password` | kein Start |
| `STOWLY_PUSH_CONTACT`, `STOWLY_BACKUP_RECIPIENTS`, `STOWLY_HA_URL`, `STOWLY_HA_TOKEN`, `STOWLY_HA_TODO_ENTITY`, `STOWLY_HA_SUMMARY_TOKEN`, `STOWLY_ANTHROPIC_API_KEY`, `STOWLY_UPDATE_REPO` | nur noch in der App | kein Start, mit dem Ort in der App |
| `STOWLY_BACKUP_TIME` | nur noch in der App, sonst 03:30 | nur genannt |
| `STOWLY_OFF_CONTACT` | entfällt ersatzlos | nur genannt |
| `STOWLY_DEV`, `STOWLY_OFF_URL`, `STOWLY_ANTHROPIC_BASE_URL` | nur noch Argumente für Entwicklung und Tests | kein Start |
| `STOWLY_IMAGE`, `STOWLY_VERSION`, `STOWLY_PUBLISH`, `STOWLY_VOLUME`, `STOWLY_USB_GID` | stehen fest in der Compose-Datei oder entfallen | nur genannt, falls sie über eine alte `.env` im Container ankommen |
| `TZ` | entfällt; die Zeitzone ist `STOWLY_TIMEZONE` | ohne Meldung: Stowly nennt nur Namen mit `STOWLY_`, und `TZ` las es nie |
| sechs Hebel des Skripts (`STOWLY_CONTAINER`, `STOWLY_PROJECT_DIR`, …) | entfallen mit dem Skript | kamen nie im Container an |
| `PYTHONUNBUFFERED`, `PYTHONDONTWRITEBYTECODE` | entfallen | ohne Belang |
| `PIP_NO_CACHE_DIR`, `PIP_DISABLE_PIP_VERSION_CHECK` | nur noch beim Bau (`ARG`), in keinem Container | ohne Belang |
| `PATH`, `LANG`, `GPG_KEY`, `PYTHON_VERSION`, `PYTHON_SHA256` | kommen aus dem Basis-Image und bleiben | unverändert |
| Proxy- und Zertifikatsvariablen (`HTTPS_PROXY`, `SSL_CERT_FILE`, …) | Standard von Python, ohne eigenen Code | unverändert |
| `STOWLY_BROTHER` (Bau), `STOWLY_E2E_*`, `STOWLY_API` (Tests) | bleiben; kein Betreiber sieht sie | unverändert |

## Anhang: jede Variable mit Begründung

Die Fassung für die Umsetzung. „Noch gesetzt“ meint: Die Variable steht beim Start von 0.7.0 noch am Container.

| Variable | Schicksal | Im Einzelnen |
|---|---|---|
| `STOWLY_TIMEZONE` | bleibt | Einzige Zeile unter `environment` der Compose-Datei. Prüfung wie bisher (`server/stowly/config.py:120-131`), Vorgabe `Europe/Berlin`. |
| `STOWLY_OFF_ENABLED` | bleibt | Einziger Schalter dagegen, dass Barcodes das Haus verlassen; kein Gegenstück in der App. Steht in der Tabelle, nicht in der Datei. Ein leerer Wert heißt weiter „aus“ (`server/stowly/config.py:36`); die Doku sagt das künftig. Ein Tippfehler im Namen steht beim Start unter „Unbekannt, ohne Wirkung“. |
| `STOWLY_LOG_LEVEL` | bleibt | Muss vor dem Start feststehen und hat kein Gegenstück in der App (`server/stowly/config.py:625-629`). Nur in der Tabelle. |
| `STOWLY_CSP` | bleibt | Ausweg für alte Safari-Versionen und zum Verschärfen (`docs/betrieb.md`, Abschnitt 13). In der App wäre eine falsche Policy eine Aussperrung. Nur in der Tabelle. |
| `STOWLY_HA_CA` | bleibt | Bleibt unverändert als fünfte Variable (`server/stowly/config.py:235-251`): Sie hat keinen Ort in der App, und sie zu behalten kostet keine Zeile und bricht niemanden. `docs/betrieb.md` 17.4 beschreibt sie künftig ohne Override-Datei: die PEM-Datei in den Datenordner legen und `STOWLY_HA_CA=/data/ha-ca.pem` setzen. Die Alternative (Datei `ha-ca.pem` ohne Variable) wäre ein neuer Mechanismus; siehe Entscheidung 5. |
| `STOWLY_HOST` | ersetzt | Der Ort im Code: im Image `0.0.0.0`, im Quell-Checkout `127.0.0.1`; `--host` bleibt für Entwicklung und Tests. Noch gesetzt: `0.0.0.0` gilt als Rest des alten Images und steht unter „Ohne Wirkung, nichts zu tun“. Ein anderer Wert verweigert den Start; der Satz nennt die Port-Zuordnung von Docker (etwa `127.0.0.1:8010:8010`), nie `--host`. |
| `STOWLY_PORT` | ersetzt | Im Container fest 8010; außen regelt es die Port-Zuordnung von Docker, `--port` bleibt für Tests. Rest 8010 nur genannt. Ein anderer Wert verweigert den Start mit dem Hinweis auf die Port-Zuordnung (etwa `9000:8010`), sonst wäre der Container gesund, aber unerreichbar. Die neue Probe fragt fest 8010. |
| `STOWLY_HTTPS_PORT` | ersetzt | Im Image fest 8443, im Quell-Checkout aus; Tests nehmen `--https-port`. Rest 8443 nur genannt, ein anderer Wert verweigert den Start. Eine leere Zeile gilt als nicht gesetzt und schaltet HTTPS nicht mehr ab. |
| `STOWLY_DATA_DIR` | ersetzt | Fest `/data` im Image, `data/` im Quell-Checkout; Tests und e2e nehmen `--data-dir`. Auch der Updater liest sie nicht mehr (`server/stowly/updater/run.py:1420`). Rest `/data` nur genannt; ein anderer Wert verweigert den Start, sonst begänne Stowly mit leerem Ordner. |
| `STOWLY_WEB_DIR` | ersetzt | Fest `/app/web` im Image, `web/dist` im Quell-Checkout; e2e nimmt `--web-dir`. Fehlt dort `index.html`, startet das Image nicht (Exit-Code 3). Rest `/app/web` nur genannt, ein anderer Wert verweigert den Start. |
| `STOWLY_PI_BUNDLE` | ersetzt | Fest `/app/pi-bundle.tar.gz` im Image; im Quell-Checkout baut der Server das Paket im Speicher. Kein Argument `--pi-bundle`: Ein ohne Docker nach site-packages installierter Server wird nicht mehr unterstützt. Rest mit dem alten Wert nur genannt, ein anderer Wert verweigert den Start. |
| `STOWLY_IMAGE_REF` | entfällt | Ersatzlos: Der Befehl für den Updater fragt Docker nach dem Image des laufenden Containers; der Rückfall im Updater fällt (`server/stowly/updater/run.py:1034, 1421`). Noch gesetzt, mit jedem Wert: nur genannt, unter „Ohne Wirkung, nichts zu tun“. |
| `STOWLY_IMAGE_TAG` | entfällt | Ersatzlos, aus demselben Grund. Damit ist der einzige Rest aus dem DSM-Profil, der wirklich schadete (`0.4.0` im Befehl), gegenstandslos. Noch gesetzt: nur genannt. |
| `STOWLY_UPDATE_REPO_DEFAULT` | ersetzt | Konstante `UPDATE_REPO` in `config.py`; `update.available` ist damit immer wahr, das Feld bleibt für ältere Apps. `scripts/release.py --check` vergleicht sie mit dem Repository. Noch gesetzt: nur genannt. |
| `STOWLY_UPDATE_REPO` | entfällt | Der Schalter „Nach neuen Versionen suchen“ in der App entscheidet allein. Noch gesetzt: Start verweigert, sonst fragte still niemand mehr GitHub. Nach der Anleitung von 0.2.0 steht sie in jeder alten `.env` (`CHANGELOG.md:115`): Auch das alte Skript arbeitet deshalb erst weiter, wenn die Zeile fort und der Schalter an ist. |
| `STOWLY_PASSWORD` | entfällt | Das Passwort gibt es nur noch in der App. Der Hash gilt weiter, wenn 0.3.0 oder neuer einmal mit der Variable lief: Seither übernimmt der Server sie bei jedem Start (`server/stowly/auth.py:330-350`); wer von 0.2.x kommt, aktualisiert erst auf 0.6.1. Notweg: `python -m stowly --set-password` im Container, ohne Neustart; der Befehl weigert sich unter einem anderen Benutzer als dem Besitzer der Datenbank. Noch gesetzt: Start verweigert, denn auf einem frischen Datenordner gälte sie still nicht. Entscheidung 2: Bei „nein“ bleibt sie als sechste Variable. |
| `STOWLY_PUSH_CONTACT` | entfällt | Kontakt in der App (seit 0.3.0). Noch gesetzt: Start verweigert, mit dem Ort in der App (Einstellungen → Einrichtung und Zugang). |
| `STOWLY_BACKUP_RECIPIENTS` | entfällt | Schlüssel in der App (seit 0.4.0, Einstellungen → Sicherung). Noch gesetzt: Start verweigert, ohne den Wert zu nennen; sonst ruhte die Sicherung unbemerkt (`server/stowly/serverconfig.py:271-277`). Wer zur neuen Compose-Datei wechselt, ohne die Schlüssel vorher in die App zu übertragen, bekommt diese Meldung nie: Dagegen steht nur die Reihenfolge unter „Von Hand“. |
| `STOWLY_BACKUP_TIME` | entfällt | Uhrzeit in der App, sonst 03:30. Noch gesetzt: nur genannt. Gesichert wird weiter, und 03:30 stand in der alten Vorlage (`CHANGELOG.md:76`). |
| `STOWLY_BACKUP_DIR` | ersetzt | Die Wahl steht fest im Code: `/backups`, wenn eingebunden und beschreibbar, sonst `/data/backups` (`server/stowly/serverconfig.py:330-346`). Noch gesetzt: `/backups` (alte Vorlage) nur genannt; ein anderer Wert verweigert den Start mit „den Ordner als /backups einbinden“. |
| `STOWLY_HA_URL` | entfällt | Verbindung zu Home Assistant in der App (seit 0.4.0, Einstellungen → Home Assistant und Bring!). Noch gesetzt: Start verweigert. |
| `STOWLY_HA_TOKEN` | entfällt | Wie `STOWLY_HA_URL`; der Token liegt dann in `/data/secrets`. Die Meldung nennt nie den Wert. |
| `STOWLY_HA_TODO_ENTITY` | entfällt | Wie `STOWLY_HA_URL`; die Liste wählt man in der App nach „Verbindung prüfen“. |
| `STOWLY_HA_SUMMARY_TOKEN` | entfällt | Den Sensor-Token erzeugt nur noch die App; der neue Token gehört in die `secrets.yaml` von Home Assistant, danach HA neu starten. Noch gesetzt: Start verweigert. |
| `STOWLY_ANTHROPIC_API_KEY` | entfällt | Schlüssel in der App (Einstellungen → KI-Vorschläge; kam mit 0.6.0 zugleich mit der Variable). Noch gesetzt: Start verweigert, ohne den Wert. |
| `STOWLY_ANTHROPIC_BASE_URL` | nur Tests | Wird das Argument `--anthropic-url`, nur mit `--dev` und nur `http://127.0.0.1:<port>`. Als Variable gesetzt: Start verweigert. |
| `STOWLY_OFF_URL` | nur Tests | Wird das Argument `--off-url` mit derselben Prüfung (nur `--dev`, nur 127.0.0.1); heute geht jede Adresse durch (`server/stowly/config.py:639`). Als Variable gesetzt: Start verweigert. |
| `STOWLY_OFF_CONTACT` | entfällt | Ersatzlos; der User-Agent ist „Stowly/<Version>“. Noch gesetzt: nur genannt, es fällt nichts aus. |
| `STOWLY_DEV` | entfällt | Nur noch das Argument `--dev`. Noch gesetzt: Start verweigert, sonst fiele still das Passwort `stowly` weg. Keine Variable am Container kann es mehr einschalten. |
| `STOWLY_IMAGE` | entfällt | Die Compose-Datei nennt `xbitwinsdkx/stowly:latest` fest. Kommt sie über eine alte `.env` und `env_file` noch in den Container, wird sie nur genannt („Ohne Wirkung, nichts zu tun“). |
| `STOWLY_VERSION` | entfällt | Mit `:latest` und dem Update von Hand ohne Zweck. Wer eine feste Version will, schreibt das Tag in die Zeile `image`. Im Container noch gesetzt: nur genannt. |
| `STOWLY_PUBLISH` | entfällt | Die Ports stehen fest in der Datei. Beim Umstieg beachten: Die alte Vorgabe war `127.0.0.1:8010` ohne 8443 (`docker-compose.yml:27-30`), die neue Datei öffnet 8010 und 8443 im Heimnetz. Nur lokal hinter einem Reverse Proxy: `127.0.0.1:8010:8010`. |
| `STOWLY_VOLUME` | entfällt | Las nur das Skript (`updater/stowly-update.sh:96-97`); das Volume heißt in der Datei fest `stowly-data`. Wer von der alten Datei kommt, trägt sein altes Volume mit `external: true` und `name: stowly_stowly-data` ein. |
| `STOWLY_USB_GID` | entfällt | Entfällt mit `docker-compose.usb.yml`; der Block für Selbstbauer in `docs/betrieb.md` nennt fest 46. |
| `TZ` | entfällt | Las nie jemand; fällt aus Vorlage und Doku. `STOWLY_TIMEZONE` bleibt die einzige Zeitzone. |
| `STOWLY_CONTAINER` | entfällt | Variable des Skripts (`updater/stowly-update.sh:32`); entfällt mit ihm. Sie kam nie im Container an. |
| `STOWLY_PROJECT_DIR`, `STOWLY_PULL_TRIES`, `STOWLY_PULL_PAUSE_S`, `STOWLY_HEALTH_TRIES`, `STOWLY_UPDATER_POLL_S` | entfällt | Hebel der Skript-Tests (`updater/stowly-update.sh:29, 33-36`); entfallen mit Skript und Tests. Das Skript las sie nur aus seiner eigenen Prozessumgebung; im Container kamen sie nie an. |
| `PYTHONUNBUFFERED` | entfällt | Ohne Ersatz: Stowly und uvicorn schreiben über `logging`, das nach jeder Zeile leert (`server/stowly/__main__.py:240-246`). Die e2e-Starter setzen sie für ihre Prozesse weiter selbst. |
| `PYTHONDONTWRITEBYTECODE` | entfällt | Zur Laufzeit ohne Wirkung (uid 10001 darf nicht nach site-packages schreiben), stand aber in jedem per Mausklick angelegten Container. |
| `PIP_NO_CACHE_DIR` | ersetzt | `ARG` statt `ENV`: wirkt beim Bau, steht in keinem Container. |
| `PIP_DISABLE_PIP_VERSION_CHECK` | ersetzt | `ARG` statt `ENV`, wie `PIP_NO_CACHE_DIR`. |
| `PATH`, `LANG`, `GPG_KEY`, `PYTHON_VERSION`, `PYTHON_SHA256` | bleibt | Kommen aus `python:3.12-slim` und sind künftig die einzigen Zeilen unter „Umgebung“ in DSM (`server/tests/fixtures/dsm_container_inspect.json:96-101`). Stufe 1 des Image-Tests verlangt genau diese fünf Namen. Das Basis-Image wechselt in 0.7.0 nicht, damit ein klebender `PATH` passt. |
| `STOWLY_BROTHER` | bleibt | Bau-Argument, kein `ENV` (`Dockerfile:62`); hält die GPL-Bibliothek aus dem veröffentlichten Image (`.github/workflows/release.yml:116`). Kein Betreiber des fertigen Images sieht es. |
| `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, `NO_PROXY`, `SSL_CERT_FILE`, `SSL_CERT_DIR` | bleibt | Standardvariablen von httpx2 und ssl ohne eigenen Code; weiter nur im Abschnitt „Netz“ von `docs/betrieb.md` 21 genannt, dort um `HTTP_PROXY` und `NO_PROXY` ergänzt. |
| `SSLKEYLOGFILE` | bleibt | Standardvariable von ssl und httpx2 ohne eigenen Code. Bleibt und wird nicht dokumentiert. |
| `WEB_CONCURRENCY`, `FORWARDED_ALLOW_IPS` | bleibt | Liest uvicorn selbst (`.venv/Lib/site-packages/uvicorn/config.py:358-363`). Bei Stowly ohne Wirkung: ein eigener `uvicorn.Server` je Listener und `proxy_headers=False` (`server/stowly/__main__.py:109-116`). Bleiben ohne eigenen Code und werden nicht dokumentiert. |
| `STOWLY_E2E_PYTHON` | nur Tests | Welches Python die e2e-Tests starten (`web/e2e/support/server.ts:72`); der Server sieht sie nie. |
| `STOWLY_E2E_SEEDS` | nur Tests | Startwerte der Zufallstests (`web/e2e/random.e2e.test.ts:26`). |
| `STOWLY_API` | nur Tests | Ziel des Vite-Proxys beim Entwickeln (`web/vite.config.ts:57`); das README nennt sie künftig bei `npm run dev`. |
| `PYTHONIOENCODING` | nur Tests | Setzen nur die Starter der e2e-Tests, für lesbare Umlaute unter Windows. |
| `DOCKERHUB_IMAGE`, `HAS_HUB`, `npm_package_version` | bleibt | Werte der Pipeline und des Baus; kein Betreiber sieht sie. `DOCKERHUB_IMAGE` bestimmt nur noch die Tags, nicht mehr einen Wert im Image. |
