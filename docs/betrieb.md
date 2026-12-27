# Betrieb

Anleitung für den Betreiber einer Stowly-Installation: starten, erreichbar machen, auf den Handys installieren, sichern, aktualisieren. Was Stowly ist und wie es aufgebaut ist, steht in [`../README.md`](../README.md) und [`plan-stufe-1.md`](plan-stufe-1.md).

> **Stand.** `Dockerfile` und `docker-compose.yml` sind auf dem Entwicklungsrechner **nicht gebaut und nicht gestartet** worden: Dort gibt es kein Docker. Gebaut und gestartet wird das Image in GitHub Actions: Vor jedem Release startet der Image-Test es mit der Compose-Datei aus Abschnitt 3 und spielt ein Update wie per Knopf durch (Abschnitt 9.4). Auch Reverse Proxy, Zertifikate, Drucker und die Installation auf den Handys ließen sich nur beschreiben, nicht ausprobieren. Geprüft ist der Server selbst samt Druckdienst mit dem Bild-Treiber (automatische Tests und Durchläufe von Hand unter Windows, die Web-App mit eingeschalteter Content-Security-Policy im Browser). Alles Übrige prüft die [Prüfliste](#prüfliste-für-die-zielumgebung) am Ende; bitte beim ersten Aufsetzen Schritt für Schritt abhaken und Abweichungen melden. Aus Stufe 2 sind die automatische Sicherung, die Benachrichtigungen samt Tagesnachricht, die Zeitzone, der Abgleich mit Bring! über Home Assistant und der Sensor für Home Assistant bisher nur mit automatischen Tests geprüft (Testschlüssel für age, nachgebildete Push-Dienste, ein nachgebildetes Home Assistant, eingestellte Uhr); am Gerät, mit `age` und am echten Home Assistant prüfen sie D7 bis D13, I, J und K. Sicherung, Zurückspielen und Home Assistant in der App (0.4.0) sind mit automatischen Tests geprüft, auch gegen den echten Server und ein nachgebildetes Home Assistant; am NAS und an den Geräten prüft sie N. Für den Raspberry Pi gibt es eine eigene Anleitung samt Prüfliste: [`../pi/README.md`](../pi/README.md). Am 14.11.2026 liefen Bau und Start erstmals in einer Zielumgebung, auf einer Synology mit DSM 6.2.4 (Abschnitt 4.4); was dort geprüft ist, steht in [`pruefliste.md`](pruefliste.md).

## 1. Überblick

- Stowly läuft als **ein Container mit einem Prozess**. Er liefert die Web-App und die Schnittstelle auf Port 8010 über HTTP und seit 0.3.0 dieselbe App auf Port 8443 über HTTPS, mit einer eigenen Zertifizierungsstelle (Abschnitt 20).
- **Das Image** liegt fertig auf Docker Hub (`xbitwinsdkx/stowly`) und auf GitHub (`ghcr.io/xbitwinsdkx/stowly`), für Rechner mit x86-64 (linux/amd64).
- **Am einfachsten** legt man den Container per Mausklick in der Docker-Oberfläche des NAS an und richtet alles Weitere im Einrichtungsassistenten der App ein: Passwort, Zertifikat, Raspberry Pi, Sicherung, Updates, Benachrichtigungen, Home Assistant (Abschnitt 19). Eine Kommandozeile braucht es dafür nicht.
- **Mit Kommandozeile** startet man es mit Docker Compose und der Datei zum Kopieren aus Abschnitt 3; aktualisiert wird dann von Hand (Abschnitt 9.3).
- **Ein Reverse Proxy davor** geht weiter, nötig ist er nicht. Beschrieben sind Nginx Proxy Manager mit eigener Zertifizierungsstelle (Abschnitt 4), der Reverse Proxy von Synology DSM (Abschnitt 4.4) und Tailscale (Abschnitt 5).
- **Selbst bauen** muss nur, wer einen Brother-Drucker vom Server aus ansteuert oder keinen Rechner mit x86-64 hat (Abschnitt 12). Ohne Docker läuft Stowly nur aus dem geklonten Repository (ebenfalls Abschnitt 12).
- **Offline-Betrieb, Kamera und die Installation als App gehen nur über die HTTPS-Adresse** (Abschnitt 6).
- Alle Daten liegen in **einer SQLite-Datei** in einem Docker-Volume (Abschnitt 10).

## 2. Voraussetzungen

| Was | Wofür |
|---|---|
| Rechner mit Debian 13, ohne Bildschirm, x86-64 (amd64) | Zielsystem; jedes Linux mit Docker sollte genauso gehen. Das fertige Image gibt es nur für amd64, auf anderen Rechnern selbst bauen (Abschnitt 12) |
| Docker Engine mit Compose-Plugin (`docker compose version` zeigt Version 2 oder neuer) | Betrieb des Containers (Abschnitt 3); per Mausklick in DSM genügt das Paket „Docker“ bzw. „Container Manager“ (Abschnitt 19) |
| Internet beim ersten Start und für Updates | lädt das Image von Docker Hub. Wer selbst baut, lädt die Quellen von GitHub, die Basis-Images und die Pakete von npm und PyPI (von PyPI nur Dateien, die auf Version und Prüfsumme festgelegt sind, Abschnitte 9.1 und 12) |
| wenige hundert MB Plattenplatz je Image, für einen eigenen Bau etwa 1 GB | Images; die Datenbank selbst bleibt klein |
| HTTPS: Stowly selbst mit eigener Zertifizierungsstelle (Abschnitt 20) **oder** ein Reverse Proxy (Nginx Proxy Manager, Synology DSM, Tailscale) | siehe Abschnitte 4, 4.4, 5 und 20 |
| eine feste IP-Adresse des NAS im Heimnetz (im Router einstellen) | Zertifikat und Adresse der App hängen daran (Abschnitt 6) |
| im Betrieb optional Internet | für das Nachschlagen bei Open Food Facts, für Rückrufe (ein Abruf am Tag bei lebensmittelwarnung.de, Abschnitt 25) und für Benachrichtigungen (die Push-Dienste von Apple, Google, Mozilla und Microsoft, Abschnitt 15) |
| für die Sicherung: einen Ort für den geheimen Schlüssel (USB-Stick, Passwort-Manager) | Den Schlüssel erzeugt die App im Browser (Abschnitt 8.2). `age` auf einem eigenen Rechner braucht nur der Notweg auf der Kommandozeile (8.4), auf dem Server nie. |
| optional Home Assistant mit der Integration Bring! | die Einkaufsliste in Bring! (Abschnitt 17) und der Sensor mit Ansage (Abschnitt 18) |

## 3. Start mit Docker Compose

Die Datei als `docker-compose.yml` in einen eigenen Ordner legen, etwa `~/stowly`:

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

Dasselbe Image liegt auch unter `ghcr.io/xbitwinsdkx/stowly`. Wer eine feste Version will, schreibt sie in die Zeile `image`, etwa `xbitwinsdkx/stowly:0.7.0`; Einzelheiten zum Aktualisieren stehen in Abschnitt 9.3. Das ältere `docker-compose` mit Bindestrich versteht die Datei ab Version 1.27; ob es sie liest, zeigt `docker-compose config`.

Was die Datei festlegt:

- **Ports:** 8010 für HTTP und 8443 für HTTPS, beide im ganzen Heimnetz erreichbar. Über HTTP holen sich die Geräte das Zertifikat, und der Raspberry Pi koppelt sich darüber; die Handys arbeiten über HTTPS (Abschnitte 6 und 20). Ist ein Port auf dem Rechner schon belegt, links einen anderen nehmen, etwa `"8444:8443"`; rechts steht der Port im Container, der bleibt. Nur für einen Reverse Proxy auf demselben Rechner: `"127.0.0.1:8010:8010"` und die Zeile für 8443 löschen (Abschnitt 4.3).
- **Volume:** Alles, was Stowly speichert, liegt im Volume `stowly-data` (Abschnitt 10). `docker compose down` lässt es bestehen.
- **Neustart:** `unless-stopped` startet Stowly nach einem Neustart des Rechners von selbst wieder, ebenso nach dem Zurückspielen einer Sicherung (Abschnitt 8.3).
- **Umgebung:** nur die Zeitzone; die übrigen Variablen stehen in der Tabelle unten.

Nach dem Start:

```
docker compose ps                              # Zustand "healthy" nach etwa 30 Sekunden
curl -s http://127.0.0.1:8010/api/health       # {"app":"stowly","status":"ok",...,"configured":false}
docker compose logs -f stowly                  # Meldungen des Servers
```

Dann `http://<IP>:8010` im Browser öffnen: Wer die Seite zuerst öffnet, vergibt das Haushalts-Passwort, und der Einrichtungsassistent führt durch den Rest (Abschnitt 19.2). Bis dahin meldet der Server `"configured": false`, und im Log steht „Noch kein Passwort: Wer Stowly jetzt öffnet, vergibt es.“

Diese Variablen gibt es; alles andere stellt man in der App ein:

| Variable | Wofür | Ohne sie |
|---|---|---|
| `STOWLY_TIMEZONE` | Zeitzone für „heute“ und alle Uhrzeiten, als IANA-Name wie `Europe/Vienna` (Abschnitt 16) | `Europe/Berlin` |
| `STOWLY_OFF_ENABLED` | `0`: Barcodes nie bei Open Food Facts nachschlagen und keine Rückrufe prüfen (seit 0.9.0). `1`: unbekannte Barcodes nachschlagen, höchstens 10 Abfragen je Minute, und Rückrufe prüfen (Abschnitt 25; einzeln abschaltbar in der App) | `1` |
| `STOWLY_LOG_LEVEL` | Fehlersuche: `debug` zeigt mehr; ebenso `warning`, `error` … | `info` |
| `STOWLY_CSP` | ersetzt die Regel, was der Browser laden darf (Content-Security-Policy); `off` schaltet sie ab (Abschnitt 13) | die Vorgabe |
| `STOWLY_HA_CA` | Pfad zur eigenen Zertifizierungsstelle, falls Home Assistant über https ein eigenes Zertifikat hat, etwa `/data/ha-ca.pem` (Abschnitt 17.4) | die des Systems |

- Eine Variable steht als eigene Zeile unter `environment`, etwa `- STOWLY_OFF_ENABLED=0`, und gilt nach `docker compose up -d`. Beim Container per Mausklick steht sie in seinen Einstellungen unter „Umgebung“ (Abschnitt 19.1).
- Ein leerer Wert gilt als nicht gesetzt. Nur `STOWLY_OFF_ENABLED=` ohne Wert heißt „aus“.
- Jeder Wert wird beim Start geprüft. Ein Fehler beendet den Start mit „Konfigurationsfehler: …“ und dem Namen der Variable (`docker compose logs stowly`); den Wert nennt die Meldung nie.
- Weitere Namen mit `STOWLY_` liest Stowly nicht. Das Log nennt sie beim Start, und Stowly läuft: Reste älterer Versionen unter „Ohne Wirkung, nichts zu tun“, alles andere unter „Unbekannt, ohne Wirkung“, etwa ein Tippfehler wie `STOWLY_OFF_ENABLD`.
- Eine Variable, die es nicht mehr gibt und deren Wert sonst still ausfiele, beendet dagegen den Start mit „Konfigurationsfehler: STOWLY_… gibt es nicht mehr.“ und einem Satz Abhilfe, alle Funde auf einmal. Wohin welcher Wert gehört, steht im Kasten am Ende dieses Abschnitts.

**Freiwillige Zeilen.** So lief die Compose-Datei bis 0.6.1: ohne besondere Rechte und mit begrenztem Log (höchstens drei Dateien zu 10 MB). Wer das will, fügt die Zeilen unter `stowly:` ein, so weit eingerückt wie `image:`:

```yaml
security_opt:
  - no-new-privileges:true
cap_drop:
  - ALL
logging:
  driver: json-file
  options:
    max-size: "10m"
    max-file: "3"
```

Hinweise:

- Ein geändertes Passwort lässt angemeldete Geräte angemeldet. Einzelne Geräte meldet man in der App unter „Einstellungen → Geräte“ ab; das sperrt ihr Token.
- Nach 5 falschen Passwörtern innerhalb von 5 Minuten lehnt der Server 60 Sekunden lang jede Anmeldung ab, für alle gemeinsam.
- Ein vergessenes Passwort setzt `docker compose exec stowly python -m stowly --set-password` neu. Der Befehl fragt es zweimal ab, ohne es anzuzeigen; es gilt ohne Neustart, und angemeldete Geräte bleiben angemeldet. Per Mausklick in DSM: Abschnitt 19.2.
- Der Container läuft als eigener Benutzer ohne Rechte (UID 10001). Wer statt des Volumes einen Ordner des Rechners einhängt (`./data:/data`), muss ihn diesem Benutzer geben: `sudo chown 10001:10001 data`. Dasselbe gilt für den Ordner der Sicherungen (Abschnitt 8.1).

> **Von einer älteren Compose-Datei kommen.** Bis 0.6.1 baute die Compose-Datei das Image selbst oder nahm es mit `STOWLY_IMAGE` und `STOWLY_VERSION` aus der `.env`, reichte die ganze `.env` mit `env_file` in den Container, und Updates spielte das Skript `updater/stowly-update.sh` ein. Der Umstieg geht in dieser Reihenfolge:
>
> 1. **Noch unter 0.6.1 die gestrichenen Zeilen aus der `.env` nehmen,** `docker compose up -d`, dann die Werte in der App eintragen (Tabelle unten; solange eine Zeile in der `.env` steht, ist das Feld in der App gesperrt). Die neue Datei reicht die `.env` nicht mehr durch: Was dort bliebe, fiele ohne Meldung aus, auch die Sicherung, wenn ihre Schlüssel nur in `STOWLY_BACKUP_RECIPIENTS` stehen.
> 2. **Die neue Datei mit dem alten Volume,** sonst startet Stowly leer. Das alte Volume heißt meist `stowly_stowly-data` (`docker volume ls` zeigt den Namen). Unter `stowly-data` kommen die Zeilen `external: true` (das Volume gibt es schon) und `name: stowly_stowly-data`:
>
>    ```yaml
>    volumes:
>      stowly-data:
>        external: true
>        name: stowly_stowly-data
>    ```
>
>    Was weiter gelten soll, etwa `STOWLY_OFF_ENABLED=0`, kommt unter `environment`, der Ordner `./backups` als `- ./backups:/backups` unter `volumes` des Dienstes (Abschnitt 8.1). Eine `docker-compose.override.yml` liest Compose weiter von selbst mit; was sie ergänzt, gehört vorher in die neue Datei, etwa das Netz des Proxys (Abschnitt 4.3). Die Zertifizierungsstelle für Home Assistant kommt in den Datenordner (Abschnitt 17.4), und `"8443:8443"` steht schon drin. Danach die Override-Datei löschen.
>
>    Die neue Datei ersetzt die alte im selben Ordner. Wer sie in einen anderen Ordner legt, ruft vorher im alten `docker compose down` auf (sonst ist der Name `stowly` belegt) und schreibt `./backups` mit dem vollen Pfad.
> 3. **Ports:** Bisher war nur `127.0.0.1:8010` offen, jetzt sind es 8010 und 8443 im Heimnetz. Liegt auf 8443 ein Reverse Proxy, die Zeile ändern, etwa auf `"8444:8443"`. Soll Stowly nur für einen Proxy auf demselben Rechner erreichbar sein, wie bisher `"127.0.0.1:8010:8010"` und ohne 8443; `STOWLY_PUBLISH` wirkt nicht mehr. Dann `docker compose up -d`.
> 4. **Die Aufgabe des Skripts löschen:** in DSM im Aufgabenplaner, unter Debian mit `sudo systemctl disable --now stowly-update.timer`. Mit der neuen Datei kann das Skript nicht arbeiten; solange seine Aufgabe läuft, meldet es sich trotzdem bei Stowly, und die App zeigt „Das frühere Update-Skript meldet sich noch“. Aktualisiert wird künftig von Hand (Abschnitt 9.3). Auch wer bei alter Datei und Skript bleibt, braucht Schritt 1: Sonst scheitert jeder Start von 0.7.0.
>
> Die `.env` braucht es danach nicht mehr; sie enthält Passwort und Tokens, also löschen, ebenso den Ordner `updater/`.
>
> **Eigene Umgebungsvariablen.** Mit einer gestrichenen startet 0.7.0 nicht und nennt sie. Das gilt ebenso für eigene Variablen an einem Container per Mausklick in DSM (Abschnitt 19): Dort läuft nach einem Update per Knopf dann 0.6.1 weiter, und den Grund zeigt `update/log` im Datenordner (am NAS in der File Station). Vorher also (in DSM: erst in der App „Jetzt sichern“ und unter Registrierung `latest` neu laden, Abschnitt 19) die Zeile löschen, neu starten und den Wert in der App eintragen:
>
> | Variable | Wohin |
> |---|---|
> | `STOWLY_PASSWORD` | Zeile löschen. Das Passwort gilt weiter, wenn Stowly 0.3.0 oder neuer einmal damit lief; von 0.2.x also erst auf 0.6.1 aktualisieren. Sonst hat der Bestand danach kein Passwort: Das erste vergibt, wer Stowly zuerst öffnet, wie bei einem neuen Stowly, oder `--set-password` setzt es. Ein vergessenes setzt `--set-password` neu (Hinweise oben). |
> | `STOWLY_PUSH_CONTACT` | Einstellungen → „Einrichtung und Zugang“, Kontakt für Push (Abschnitt 15) |
> | `STOWLY_BACKUP_RECIPIENTS` | Einstellungen → „Sicherung“: „Öffentlichen Schlüssel hinzufügen“, je Schlüssel einmal (Abschnitt 8.2) |
> | `STOWLY_BACKUP_TIME` | Uhrzeit unter „Sicherung“, sonst 03:30; die Zeile ist ohne Wirkung und darf bleiben |
> | `STOWLY_HA_URL`, `STOWLY_HA_TOKEN`, `STOWLY_HA_TODO_ENTITY` | Einstellungen → „Home Assistant und Bring!“ → „Verbindung“ (Abschnitt 17.2) |
> | `STOWLY_HA_SUMMARY_TOKEN` | dort unter „Sensor“: „Sensor-Token erzeugen“. Der neue Token muss in die `secrets.yaml` von Home Assistant, dann HA neu starten (Abschnitt 18.1). |
> | `STOWLY_ANTHROPIC_API_KEY` | Einstellungen → „KI-Vorschläge“ (Abschnitt 21.2) |
> | `STOWLY_UPDATE_REPO` | Einstellungen → „Aktualisierung“, Schalter „Nach neuen Versionen suchen“ |
> | `STOWLY_HOST`, `STOWLY_PORT`, `STOWLY_HTTPS_PORT` mit eigenem Wert | die Port-Zuordnung von Docker, etwa `"9000:8010"` oder `"127.0.0.1:8010:8010"` |
> | `STOWLY_BACKUP_DIR` mit eigenem Ordner | den Ordner im Container als `/backups` einbinden (Abschnitt 8.1); mit dem Wert `/backups` ist die Zeile ohne Wirkung |
> | `STOWLY_DATA_DIR` mit eigenem Ordner | den Ordner im Container als `/data` einbinden |
> | `STOWLY_WEB_DIR`, `STOWLY_PI_BUNDLE`, `STOWLY_DEV`, `STOWLY_OFF_URL`, `STOWLY_ANTHROPIC_BASE_URL` | löschen; es gibt sie nur noch als Argumente für Entwicklung und Tests oder gar nicht |
> | `STOWLY_TIMEZONE`, `STOWLY_OFF_ENABLED`, `STOWLY_LOG_LEVEL`, `STOWLY_CSP`, `STOWLY_HA_CA` | bleiben, unter `environment`; für `STOWLY_HA_CA` liegt die Datei jetzt im Datenordner (Abschnitt 17.4) |
> | `STOWLY_IMAGE`, `STOWLY_VERSION`, `STOWLY_PUBLISH`, `STOWLY_VOLUME`, `STOWLY_USB_GID`, `STOWLY_OFF_CONTACT`, `TZ` | ohne Wirkung |
> | was ein älteres Image selbst setzte: `STOWLY_IMAGE_REF`, `STOWLY_IMAGE_TAG`, `STOWLY_UPDATE_REPO_DEFAULT`, dazu `STOWLY_HOST`, `STOWLY_PORT`, `STOWLY_HTTPS_PORT`, `STOWLY_DATA_DIR`, `STOWLY_WEB_DIR`, `STOWLY_PI_BUNDLE` mit dem Wert von damals | ohne Wirkung; in DSM dürfen die Zeilen stehen bleiben (Abschnitt 19.1) |
>
> Woran der Start scheitert, nennt das Log als „Konfigurationsfehler: STOWLY_… gibt es nicht mehr.“ mit einem Satz Abhilfe, nie mit dem Wert, und alle Funde auf einmal (`docker compose logs stowly`).

## 4. Nginx Proxy Manager mit eigener Zertifizierungsstelle

Ziel: Die App ist im Heimnetz unter `https://stowly.home` erreichbar, mit einem Zertifikat der eigenen Zertifizierungsstelle, der die Geräte bereits vertrauen.

### 4.1 Name: Pi-hole

In Pi-hole unter „Local DNS → DNS Records" einen Eintrag anlegen: `stowly.home` → IP-Adresse des Rechners, auf dem **Nginx Proxy Manager** läuft. Die Handys müssen Pi-hole als DNS-Server benutzen (üblicherweise über DHCP des Routers).

Löst ein Handy den Namen nicht auf:

- Android: „Privates DNS" auf „Automatisch" oder „Aus" stellen. Ein fest eingetragener Anbieter umgeht Pi-hole.
- iPhone: für dieses WLAN „IP-Adress-Tracking beschränken" bzw. iCloud Privat-Relay prüfen.

### 4.2 Zertifikat

Mit der eigenen Zertifizierungsstelle ein Serverzertifikat für `stowly.home` ausstellen. Damit auch das iPhone es annimmt:

- der Name steht als **Subject Alternative Name** (`DNS:stowly.home`); der Common Name allein genügt nicht,
- erweiterte Schlüsselverwendung `serverAuth`,
- Gültigkeit **höchstens 825 Tage**,
- RSA mit mindestens 2048 Bit oder ECDSA, Signatur mit SHA-256.

In Nginx Proxy Manager unter „SSL Certificates → Add SSL Certificate → Custom" Zertifikat und Schlüssel hochladen (ein Zwischenzertifikat, falls es eines gibt, dazu).

Das Wurzelzertifikat muss auf jedem Handy installiert sein:

- Android: Einstellungen → Sicherheit → Verschlüsselung und Anmeldedaten → Zertifikat installieren → CA-Zertifikat.
- iPhone: Zertifikat öffnen (Mail, AirDrop, Download in Safari) → Einstellungen → „Profil geladen" → Installieren. Danach **zusätzlich** Einstellungen → Allgemein → Info → Zertifikatsvertrauenseinstellungen → volles Vertrauen für das Wurzelzertifikat einschalten.
- Eine Warnung „Diese Verbindung ist nicht privat" in Safari nicht mit „Website trotzdem besuchen" wegklicken: Dann wirkt die Seite erreichbar, die App aber meldet „Server nicht erreichbar". Die Warnung heißt fast immer, dass der Schalter oben fehlt.

### 4.3 Proxy Host

In Nginx Proxy Manager unter „Hosts → Proxy Hosts → Add Proxy Host":

| Feld | Wert |
|---|---|
| Domain Names | `stowly.home` |
| Scheme | `http` |
| Forward Hostname / IP, Forward Port | siehe unten; Port `8010` |
| **Cache Assets** | **aus** |
| Block Common Exploits | nach Belieben |
| Websockets Support | nicht nötig |
| SSL → SSL Certificate | das Zertifikat aus 4.2 |
| SSL → Force SSL, HTTP/2 Support | an |

**„Cache Assets" muss aus bleiben.** Die Option speichert Skripte im Proxy zwischen und entfernt die `Cache-Control`-Angaben des Servers. Der Service Worker (`/sw.js`) käme dann verspätet auf die Geräte, und eine neue Version der App bliebe hängen.

Wohin der Proxy weiterleitet, hängt davon ab, wo er läuft:

| Nginx Proxy Manager läuft … | Forward Hostname / IP | zusätzlich |
|---|---|---|
| als Container **auf demselben Rechner** (der übliche Fall) | `stowly` | gemeinsames Docker-Netz, siehe unten |
| auf demselben Rechner mit `network_mode: host` oder ohne Docker | `127.0.0.1` | nichts |
| auf einem **anderen** Rechner | IP-Adresse des Stowly-Rechners | Port 8010 ist im Heimnetz schon offen (Abschnitt 3); in der Firewall auf den Proxy beschränken |

Ein Container erreicht `127.0.0.1` des Rechners nicht. Läuft Nginx Proxy Manager als Container auf demselben Rechner, bekommt Stowly deshalb Zugang zu dessen Netz. Den Namen des Netzes zeigt

```
docker inspect <Name des NPM-Containers> --format '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}'
```

Damit in der Compose-Datei aus Abschnitt 3 unter `stowly:` diese Zeilen einfügen, so weit eingerückt wie `image:`,

```yaml
networks:
  - proxy
```

und am Ende der Datei, ohne Einrückung:

```yaml
networks:
  proxy:
    external: true
    name: <Name des Netzes von Nginx Proxy Manager>
```

Danach `docker compose up -d`. Im Proxy Host steht dann `stowly` als Forward Hostname.

Probe von einem Rechner im Heimnetz: `https://stowly.home/api/health` zeigt `"app":"stowly"`, ohne Zertifikatswarnung.

### 4.4 Synology DSM

Erprobt am 14.11.2026 auf DSM 6.2.4 (Docker 20.10.3, `docker-compose` 1.28.5, Kernel 3.10 ohne seccomp) mit einer FRITZ!Box als DNS-Server im Heimnetz, mit der Compose-Datei von damals. HTTPS übernimmt hier der Reverse Proxy von DSM, Nginx Proxy Manager braucht es nicht. Die Images (Debian 13) laufen auch auf dem alten Kernel. Einfacher ist auf einer Synology der Weg per Mausklick (Abschnitt 19); dort macht Stowly HTTPS selbst.

**Die Compose-Datei** aus Abschnitt 3 in einen Ordner auf dem NAS legen, etwa mit der File Station. Der Reverse Proxy von DSM, wie unten eingerichtet, belegt Port 8443: in der Datei die Zeile für 8443 löschen.

**Starten** per SSH in diesem Ordner. `docker-compose` liegt unter `/usr/local/bin`, und das fehlt `sudo` im Suchpfad:

```
sudo env PATH="/usr/local/bin:$PATH" /usr/local/bin/docker-compose up -d
```

Mit der Datei aus Abschnitt 3 ist das auf DSM 6.2 noch nicht erprobt; ob `docker-compose` 1.28.5 sie versteht, zeigt derselbe Befehl mit `config` statt `up -d`. Aktualisieren wie in Abschnitt 9.3, mit `docker-compose` statt `docker compose`.

**Adresse ohne eigenen DNS-Server.** Eine FRITZ!Box löst keine eigenen Namen wie `stowly.home` auf, nur Gerätenamen unter `.fritz.box`. Ohne Pi-hole oder einen anderen eigenen DNS-Server nimmt man die feste IP-Adresse des NAS mit einem freien Port, etwa `https://<IP des NAS>:8443`. Das Zertifikat trägt dann die IP-Adresse als Subject Alternative Name. Ausstellen lässt es sich mit der Zertifizierungsstelle des Pi; vertraut ihr das Handy schon, braucht es kein weiteres Profil:

```
bash pi/make-cert.sh issue --ip <IP des NAS> --key-type rsa \
  --ca-cert stowly-zertifikat/stowly-ca.crt --ca-key stowly-zertifikat/stowly-ca.key \
  --out stowly-zertifikat/nas
```

Die Dateien heißen auch hier `pi.crt` und `pi.key`. Die IP-Adresse des NAS muss fest sein. Wechselt sie, passt das Zertifikat nicht mehr, und mit der Adresse wechselt der Speicher der App (Abschnitt 6): Sie muss auf jedem Handy neu installiert werden.

**In DSM 6.2** (in DSM 7 heißen die Stellen ähnlich):

1. Systemsteuerung → Sicherheit → Zertifikat → Hinzufügen → „Neues Zertifikat hinzufügen" → „Zertifikat importieren", **nicht** als Standardzertifikat festlegen. Privater Schlüssel `pi.key`, Zertifikat `pi.crt`, kein Zwischenzertifikat. Lehnt DSM den Schlüssel ab, ihn mit `openssl rsa -in pi.key -traditional -out pi-rsa.key` umwandeln und `pi-rsa.key` nehmen.
2. Systemsteuerung → Anwendungsportal → Reverse Proxy → Erstellen: Quelle `HTTPS`, Hostname `*`, Port `8443`; Ziel `HTTP`, Hostname `127.0.0.1`, Port `8010`. HSTS aus, keine eigenen Kopfzeilen. `127.0.0.1` statt `localhost`, denn der Container ist nur über IPv4 erreichbar.
3. Sicherheit → Zertifikat → Konfigurieren: beim Eintrag für Port 8443 das importierte Zertifikat wählen.

DSM reicht `Cache-Control` und `Content-Security-Policy` unverändert durch, begrenzt die Größe von Anfragen nicht und wartet 60 Sekunden auf eine Antwort; das genügt Stowly.

Dazu:

- **Druckdienst:** Der Pi muss die neue Adresse als Ursprung kennen: `https://<IP des NAS>:8443` in `origins` (`pi/README.md`, Abschnitt „Konfiguration"), danach `sudo systemctl restart stowly-print`.
- **Noch nicht erprobt:** ein eigener Ordner für die Sicherungen (`- ./backups:/backups`, Abschnitt 8.1) auf einer Freigabe von DSM. Dort entscheidet die Windows-ACL der Freigabe über den Zugriff, nicht allein `chown 10001:10001`. Darf Stowly nicht hinein, nimmt es den Datenordner und sagt es (Abschnitt 8.1).

## 5. Tailscale

Die Alternative ohne eigene Zertifizierungsstelle: Tailscale stellt den Namen und ein öffentlich gültiges Zertifikat. Die App ist dann auf allen Geräten des eigenen Tailnets erreichbar, zu Hause wie unterwegs, und nirgends sonst.

1. Tailscale auf dem Stowly-Rechner installieren und anmelden (`tailscale up`).
2. In der Verwaltung von Tailscale **MagicDNS** und **HTTPS-Zertifikate** einschalten.
3. Auf dem Stowly-Rechner:

   ```
   sudo tailscale serve --bg 8010
   tailscale serve status
   ```

   Das veröffentlicht `http://127.0.0.1:8010` als `https://<rechnername>.<tailnet>.ts.net` innerhalb des Tailnets. Soll Stowly nur über Tailscale erreichbar sein, in der Compose-Datei `"127.0.0.1:8010:8010"` statt `"8010:8010"` schreiben und die Zeile für 8443 löschen (Abschnitt 3). (Die Schreibweise von `tailscale serve` hat sich über die Versionen geändert; im Zweifel `tailscale serve --help`.)
4. Auf jedem Handy die Tailscale-App installieren und im selben Tailnet anmelden.

**Nicht** `tailscale funnel` verwenden: Das stellte Stowly ins offene Internet. Dafür ist die Anmeldung mit einem einzigen Haushalts-Passwort nicht gedacht.

## 6. Warum nur die HTTPS-Adresse zählt

Browser erlauben eine Reihe von Funktionen nur in einem „sicheren Kontext", also über HTTPS. Für Stowly sind das genau die wichtigen:

- **Service Worker**: ohne ihn keine App ohne Netz, keine Installation, kein Abgleich im Hintergrund,
- **Kamera**: ohne sie kein Scannen,
- dauerhafter Speicher für die lokale Kopie, „Bildschirm wach halten" und die eingebaute Barcode-Erkennung.

Über `http://<IP-Adresse>:8010` läuft Stowly deshalb nur als gewöhnliche Online-Webseite: Bestand ansehen und bearbeiten geht, Scannen und Arbeiten ohne Netz nicht. Das taugt für eine schnelle Probe am Rechner, nicht für den Alltag. Auf den Handys immer die HTTPS-Adresse verwenden, und immer **dieselbe**: Jede Adresse hat im Browser ihren eigenen Speicher, also ihre eigene lokale Kopie und ihre eigene Anmeldung.

## 7. Installation als App

Auf jedem Handy einmal. Danach meldet sich das Gerät mit dem Haushalts-Passwort an und gibt sich einen Namen (etwa „Handy Küche"); unter diesem Namen erscheint es in der Geräteliste.

**Android (Chrome)**

1. `https://stowly.home` (oder die Tailscale-Adresse) in Chrome öffnen. Es darf keine Zertifikatswarnung erscheinen.
2. Menü ⋮ → „App installieren" (je nach Version „Zum Startbildschirm hinzufügen") → Installieren.
3. Stowly vom Startbildschirm öffnen, anmelden, beim ersten Scannen den Zugriff auf die Kamera erlauben.

**iPhone (Safari)**

1. Die Adresse in **Safari** öffnen (nicht in einem anderen Browser).
2. Teilen-Symbol → „Zum Home-Bildschirm" → Hinzufügen.
3. Stowly **vom Home-Bildschirm** öffnen und dort anmelden. Die installierte App hat einen eigenen Speicher: Eine Anmeldung in Safari gilt für sie nicht.
4. Beim Scannen den Zugriff auf die Kamera erlauben. Die App fragt danach bei jedem Start einmal (unten).

Auf dem iPhone ist die Installation nötig: Safari löscht die lokalen Daten einer Webseite, die sieben Tage lang nicht besucht wurde. Apps auf dem Home-Bildschirm sind davon ausgenommen.

**Die Kamera am iPhone:**

- **Eine Frage je Start:** Die App vom Home-Bildschirm fragt bei jedem Start einmal nach der Kamera. Ein „Erlauben“ gilt, bis die App ganz geschlossen ist. Ein dauerhaftes „Erlauben“ wie für eine Webseite in Safari bietet iOS dort nicht an (WebKit-Fehler 327237, [`recherche.md`](recherche.md), Abschnitt 1).
- **Aus Versehen abgelehnt:** In Stowly „Kamera erneut versuchen“ tippen, dann „Erlauben“. Hilft das nicht, Stowly ganz schließen und neu öffnen.
- **Ganz ohne Frage** geht es nur im Browser: Stowly in Safari öffnen, oder beim Hinzufügen zum Home-Bildschirm „Als Web-App öffnen“ ausschalten. Dann in Safari für die Adresse von Stowly unter „Website-Einstellungen“ die Kamera auf „Erlauben“ stellen. Der Preis: keine Benachrichtigungen (Abschnitt 15), eine eigene Anmeldung, und Safari löscht die lokale Kopie nach sieben Tagen ohne Besuch (oben).
- **Immer die Hauptkamera:** Seit 0.8.0 öffnet der Scanner immer die Hauptkamera, nicht die Mehrfach-, Ultraweitwinkel- oder Telekamera; die Mehrfachkamera wechselt am iPhone von selbst die Linse (WebKit-Fehler 262416). „Kamera wechseln“ gilt nur, bis der Scanner verlassen wird. Welche Kamera läuft und nach welcher Regel, zeigen die „Kamera-Infos“ unter Einstellungen → „Über“ (seit 0.9.0; im Browser auch `/scan?diagnose`). „Ausblenden“ im Kasten schaltet sie wieder ab.
- **Das Bild kommt etwa eine Sekunde nach dem Öffnen** (seit 0.9.0): iOS liefert es zuerst quer und dreht es kurz danach. Bis es steht, dreht sich ein Ring; gescannt wird schon. Bleibt das Bild kleiner als seine Fläche, den Scanner verlassen und wieder öffnen, und bitte die „Kamera-Infos“ melden.
- **Zoom:** Der Scanner beginnt mit dem zuletzt gewählten Zoom, jedes Gerät für sich (seit 0.9.0). Ohne Wahl beginnen iPhone und iPad mit 2×.

## 8. Sicherung

Seit 0.4.0 richtet man die Sicherung in der App ein: unter Einstellungen → „Sicherung" oder im Assistenten (Abschnitt 19.2). Es gibt nur noch die **verschlüsselte Sicherung** im Ordner auf dem Server, jede Nacht von selbst und auf Knopfdruck („Jetzt sichern"). Genau diese Dateien lassen sich auch herunterladen. Die unverschlüsselte Sicherung zum Herunterladen aus 0.3.x gibt es nicht mehr.

Eine Sicherung ist eine vollständige, in sich stimmige Kopie der Datenbank, gezogen bei laufendem Betrieb: Bestand, Lösch-Historie, Einkaufsliste, Ereignisprotokoll, Produktbilder, die Liste der Geräte (ohne deren Tokens, nur Prüfsummen), seit 0.8.0 die Zugänge für andere Programme (ebenso nur Prüfsummen), der Hash des Haushalts-Passworts, die Zugangsdaten eingerichteter Drucker, der Schlüssel des Servers für Benachrichtigungen und die Einstellungen aus der App. Nicht darin ist, was daneben im Datenordner liegt (Abschnitt 10): die Zertifizierungsstelle, die Tokens für Home Assistant und den Sensor, der Druckdienst.

### 8.1 Automatische, verschlüsselte Sicherung

Jeden Tag zur eingestellten Uhrzeit (Vorgabe `03:30`, in `STOWLY_TIMEZONE`) legt der Server eine Datei `stowly-JJJJ-MM-TT-HHMM.sqlite3.gz.age` in den Ordner: gepackt und im Format [age](https://age-encryption.org) an **öffentliche Schlüssel** verschlüsselt. Die geheimen Schlüssel dazu hat nur der Haushalt (8.2); wer Server oder Ordner erbeutet, kann die Sicherungen nicht lesen.

- **Aufbewahrung:** die Sicherungen der 7 neuesten Tage, der 4 neuesten Wochen und der 12 neuesten Monate (gezählt werden Tage, Wochen und Monate, *an denen* es eine gibt; nach einem langen Ausfall bleiben also die letzten erhalten). Aufgeräumt wird nur nach einer gelungenen Sicherung und nur unter den eigenen Dateien; andere Dateien im Ordner fasst der Server nie an.
- **Nachholen:** War der Server zur Uhrzeit aus, macht er die Sicherung gleich nach dem Start, auch abends. Scheitert sie, versucht er es jede Stunde wieder, bis eine des Tages gelingt.
- **Auf Knopfdruck:** „Jetzt sichern" legt dieselbe Datei an, höchstens einmal je Minute, auch bei ausgeschaltetem Schalter. Sie zählt als Sicherung des Tages: Die automatische läuft an diesem Tag nicht noch einmal.
- **Ohne Schlüssel** ruht die Sicherung. Sobald es einen gibt, beginnt sie, ohne Neustart; ist die Uhrzeit heute schon vorbei, kommt die erste gleich.
- **Kein Klartext im Ordner:** Der Server schreibt in eine Zwischendatei (`.stowly-backup-….tmp`, schon verschlüsselt, Rechte `0600`) und benennt sie erst um, wenn sie vollständig auf der Platte steht.

**Der Ordner.** Stowly wählt ihn selbst, bei jeder Sicherung neu, in dieser Reihenfolge:

| Ordner im Container | wann |
|---|---|
| `/backups` | wenn dort ein eigener Ordner eingebunden ist und der Benutzer des Containers (10001) hineinschreiben darf. Bei Docker Compose ist das die Zeile `- ./backups:/backups` (unten), in DSM ein zweiter Ordner (Abschnitt 19.4). |
| `/data/backups` | sonst, im Datenordner. Stowly legt ihn vor der ersten Sicherung an (Rechte `0700`). |

**Ein eigener Ordner mit Docker Compose:** in der Compose-Datei aus Abschnitt 3 unter `volumes` des Dienstes die Zeile `- ./backups:/backups` ergänzen, dann im Ordner der Compose-Datei:

```
mkdir -p backups
sudo chown 10001:10001 backups
sudo chmod 700 backups
docker compose up -d
```

Fehlt der Ordner auf dem Rechner, legt Docker ihn beim Start für root an; dann darf Stowly nicht hinein und nimmt den Datenordner.

Ist `/backups` eingebunden, aber nicht beschreibbar, gehen die Sicherungen in den Datenordner, und die App sagt es unter „Sicherung" („Der eigene Ordner wird nicht benutzt"): „Der eigene Ordner /backups ist eingebunden, taugt aber nicht: Der Ordner für Sicherungen ist nicht beschreibbar (Benutzer 10001). Die Sicherungen gehen deshalb in den Datenordner." Abhilfe bei Docker Compose: `sudo chown 10001:10001 backups`; in DSM das Schreibrecht wie in 19.4. Danach nimmt Stowly `/backups` von selbst, ohne Neustart. Ins Log kommt der Hinweis einmal je Start.

Beim Start nennt das Log die wirksame Einrichtung: „Automatische Sicherung täglich um 03:30 nach /backups an 2 Schlüssel." oder „Keine automatische Sicherung: …" mit dem Grund.

**Ein Ordner auf derselben Platte ersetzt keine Kopie außer Haus.** Er hilft gegen Fehlbedienung und kaputte Daten, nicht gegen einen Plattenschaden, Diebstahl, Brand oder einen Fehler, der den ganzen Rechner trifft. Für `/data/backups` gilt das erst recht: Geht der Datenträger kaputt, sind Daten und Sicherungen zugleich weg. Die Dateien deshalb regelmäßig an einen anderen Ort kopieren (anderer Rechner, externe Platte, auch ein Cloud-Speicher: Sie sind verschlüsselt), auf einer Synology etwa mit Hyper Backup oder Cloud Sync, sonst etwa mit `rsync -a <benutzer>@<server>:~/stowly/backups/ /pfad/zur/kopie/`.

### 8.2 Einrichten in der App

Unter Einstellungen → „Sicherung", im Assistenten im Schritt „Sicherung":

1. **Schlüssel erzeugen.** Der Browser erzeugt ein Schlüsselpaar für age, auch über http. Den geheimen Teil (`AGE-SECRET-KEY-1…`) zeigt Stowly nur jetzt: zum Kopieren und mit **Als Datei speichern** als `stowly-schluessel-JJJJ-MM-TT.txt` (dasselbe Format wie von `age-keygen`). **Den geheimen Schlüssel an zwei Orten aufheben**, etwa auf einem USB-Stick und im Passwort-Manager: Nur mit ihm lässt sich eine Sicherung zurückspielen, und Stowly speichert ihn nicht. Erst nach dem Haken „Ich habe ihn gesichert." und mit dem **Haushalts-Passwort** schickt **Schlüssel übernehmen** den öffentlichen Schlüssel (`age1…`) an Stowly; der geheime verlässt das Gerät nie.
2. **Weitere Schlüssel**, höchstens 10: noch einmal „Schlüssel erzeugen", oder **Öffentlichen Schlüssel hinzufügen** für einen, der schon anderswo liegt (etwa aus `age-keygen -o stowly-schluessel-1.txt` auf einem eigenen Rechner; die Datei mit dem geheimen Schlüssel gehört nie auf den Server). Jeder geheime Schlüssel öffnet jede neue Sicherung allein. Einen geheimen Schlüssel schickt die App an dieser Stelle nie an den Server, und der Server lehnt ihn ab. **Entfernen** wirkt nur für neue Sicherungen; ältere lassen sich mit dem entfernten Schlüssel weiter öffnen.

   **Einen Schlüssel hinzuzufügen braucht das Haushalts-Passwort**, auch den ersten, ob erzeugt oder eingefügt. Wer einen Schlüssel hinzufügt, kann jede künftige Sicherung öffnen, samt Passwort-Hash, Schlüssel des Servers für Benachrichtigungen und Push-Abos. Ein falsches Passwort ergibt „Das Haushalts-Passwort stimmt nicht."; das erzeugte Paar bleibt stehen, und es lässt sich gleich noch einmal versuchen. Falsche Passwörter zählen wie bei der Anmeldung: nach 5 in 5 Minuten 60 Sekunden Sperre, gemeinsam mit der Anmeldung (Abschnitt 3, Hinweise). Entfernen braucht kein Passwort. Hat ein anderes Gerät die Schlüssel inzwischen geändert, sagt die App es; dann neu laden und noch einmal versuchen.
3. **Uhrzeit** (Zeit des Servers, Vorgabe 03:30) und Schalter **Automatische Sicherung**. Ohne Einstellung ist er an. Aus heißt: Stowly sichert nicht von selbst; „Jetzt sichern" geht trotzdem.
4. **Ordner** zeigt, wohin die Sicherungen gehen (8.1). Liegt er im Datenordner, steht der Rat dabei, einen zweiten Ordner einzubinden (19.4) oder den Ordner wegzukopieren.
5. **Jetzt sichern** als Probe. Im Assistenten ist der Schritt erledigt, sobald die Sicherung wirkt und eine gelungen ist.
6. **Schlüssel prüfen:** den aufgehobenen geheimen Schlüssel einfügen oder die Schlüsseldatei wählen. Der Browser errechnet daraus den öffentlichen und vergleicht ihn mit den gespeicherten: „Der Schlüssel passt" oder „Der Schlüssel passt nicht". Nichts davon geht an den Server. Ab und zu wiederholen, mit jedem aufgehobenen Schlüssel.

Unter „Ordner und Sicherungen" stehen die Sicherungen im Ordner, neueste zuerst (höchstens 50), je mit **Herunterladen**: die verschlüsselte Datei, wie sie dort liegt. Öffnen lässt sie sich mit dem geheimen Schlüssel, in Stowly (8.3) oder mit `age` (8.4). Darüber zeigt die App die letzte gelungene Sicherung mit Größe, einen Fehler und den nächsten Versuch; nach 48 Stunden ohne gelungene Sicherung warnt sie. Ist die Sicherung nur zum Teil eingerichtet, nennt sie den Grund, etwa „Es fehlt ein öffentlicher Schlüssel …" oder „Die automatische Sicherung ist ausgeschaltet."

### 8.3 Zurückspielen in der App

Stowly nimmt seine verschlüsselten Sicherungen (`.sqlite3.gz.age`), dazu gepackte (`.sqlite3.gz`) und reine Datenbanken (`.sqlite3`, etwa die Sicherung zum Herunterladen aus 0.3.x); nur die verschlüsselten brauchen einen Schlüssel. Eine Datei darf höchstens 512 MiB groß sein, entpackt höchstens 2 GiB, und auf der Platte braucht es etwa dreimal so viel Platz, wie die Datei groß ist. Ein Reverse Proxy davor kann große Dateien schon vorher abweisen. Kommen beim Hochladen 60 Sekunden lang keine Daten oder dauert es länger als 20 Minuten, bricht Stowly ab und löscht das schon Hochgeladene. Eine hochgeladene Datei und eine geprüfte Sicherung gelten 30 Minuten; was abgelaufen ist, räumt Stowly alle 5 Minuten weg. Ein neues Hochladen oder Prüfen ersetzt das vorige erst, wenn es gelingt.

**Laufender Stowly:** Einstellungen → „Sicherung" → „Zurückspielen …":

1. **Datei wählen.** Sie wird hochgeladen, mit Fortschritt.
2. **Schlüssel eingeben:** den geheimen Schlüssel einfügen oder die Schlüsseldatei wählen, dann **Prüfen**. Stowly entschlüsselt im Arbeitsspeicher, prüft die Datenbank genau und bringt eine Kopie auf den eigenen Stand. Den Schlüssel speichert und loggt es nie. Passt er nicht, lässt sich gleich ein anderer versuchen, ohne neues Hochladen.
3. **Was in der Sicherung steckt:** Stand, Produkte, Vorräte, Zonen, Einkaufsliste, Geräte und ob ein Haushalts-Passwort darin ist.
4. Das **jetzige Haushalts-Passwort** eingeben, **Zurückspielen …**, die Rückfrage „Sicherung jetzt einspielen?" mit **Einspielen** bestätigen.

Stowly startet dann neu und tauscht die Datenbank, bevor etwas sie öffnet. Das dauert meist unter einer Minute; danach lädt die Seite neu. Die geprüfte Sicherung gilt 30 Minuten, danach braucht es ein neues Hochladen. Was danach gilt:

- **Der Bestand kommt aus der Sicherung.** Aus dem laufenden Stowly bleiben die Geräte samt Anmeldungen und Sperren, seit 0.8.0 die Zugänge für andere Programme (Abschnitt 23; die aus der Sicherung gelten nicht), das Haushalts-Passwort, für Benachrichtigungen der Schlüssel des Servers und die Abos, die Einstellungen aus der App und die Läufe der Aufgaben. Niemand wird abgemeldet, und gesperrte Geräte bleiben gesperrt.
- **Alle Geräte holen den Bestand beim nächsten Abgleich vollständig neu** (neue Kennung des Datenbestands). Auf den Handys ist nichts zu tun. Änderungen, die ein Gerät noch nicht abgeglichen hatte, sendet es erneut; was schon in der Sicherung steckt, erkennt der Server und führt es nicht doppelt aus.
- Was nach der Sicherung geschah und schon abgeglichen war, ist weg: Das ist der Sinn des Zurückspielens.
- **Kennungen:** Packungen, die erst nach der Sicherung entstanden, behalten ihre Kennungen als reserviert. So bekommt kein schon gedrucktes Etikett eine Kennung ein zweites Mal.
- **Bring!:** Zu welcher Liste in Home Assistant die gespiegelten Artikel gehören, kommt mit der Sicherung (17.5). Eine Sicherung aus 0.3.x weiß das nicht: Dann vergisst Stowly diese Artikel, ohne etwas abzuhaken, und spiegelt die offenen Einträge neu.
- **Was wegfällt:** Produktbilder, die kein JPEG, PNG oder WebP sind oder deren Inhalt nicht dazu passt (das Produkt hat dann kein Bild; das Log nennt ihre Zahl), und Kopplungen eines Pi, die in der Sicherung noch offen waren: Sie gelten als abgebrochen, für den Pi einen neuen Kopplungscode erzeugen.
- **Rückgängig:** Sieben Tage lang hebt Stowly die Datenbank von vor dem Zurückspielen auf (`/data/restore/previous.sqlite3`). Unter „Zurückspielen" stehen so lange **Rückgängig** (holt sie auf demselben Weg zurück, mit Neustart; auch das lässt sich wieder umkehren) und **Alte Datenbank löschen** (danach geht Rückgängig nicht mehr). Nach sieben Tagen löscht Stowly sie selbst. Stammt sie noch aus 0.7.x (zurückgespielt vor dem Update), bringt Rückgängig zuerst eine Kopie davon auf den eigenen Stand. Auch dann bleibt aus dem laufenden Stowly alles, was der erste Punkt nennt, samt den Zugängen für andere Programme. Die Schalter unter „Funktionen“ (Abschnitt 22) sind danach alle an; eine Datenbank aus 0.7.x kennt sie nicht.

**Erster Start auf einem neuen Rechner** (Umzug, Plattenausfall): „Willkommen bei Stowly" bietet neben dem ersten Passwort **Aus einer Sicherung wiederherstellen**:

1. **Sicherung wählen**, dann wie oben Schlüssel und Vorschau.
2. Das **Passwort aus der Sicherung** eingeben; das zeigt zugleich, dass die Sicherung echt ist. Enthält sie keins, legt man ein neues fest (mindestens 8 Zeichen); die Geräte aus der Sicherung gelten dann nicht mehr, seit 0.8.0 ebenso ihre Zugänge für andere Programme.
3. Den **Namen dieses Geräts** eingeben, **Wiederherstellen**.

Stowly startet neu, und dieses Gerät ist danach angemeldet. Weil die Zertifizierungsstelle auf dem neuen Rechner neu ist, beginnt der Assistent mit der sicheren Verbindung (Abschnitt 19.2). Die Tokens für Home Assistant und den Sensor stehen in keiner Sicherung und sind neu einzutragen (20.4). Das alles geht nur, solange es kein Passwort gibt, und nur im Heimnetz, wie das erste Passwort. Ein erstes Passwort und dieses Zurückspielen schließen sich aus; wer zuerst kommt, gewinnt. Ein Rückgängig gibt es beim ersten Start nicht.

**Über http** geht der geheime Schlüssel unverschlüsselt durchs Heimnetz; die App weist darauf hin („Unverschlüsselte Verbindung"). Sicherer ist es über die HTTPS-Adresse von Stowly (Abschnitt 20).

**Wenn etwas nicht passt,** sagt die App warum:

| Meldung | Grund |
|---|---|
| „Der Schlüssel passt nicht zu dieser Sicherung." | Die Sicherung ist für einen anderen Schlüssel verschlüsselt. „Schlüssel prüfen" (8.2) zeigt, ob ein aufgehobener Schlüssel zu den gespeicherten passt. |
| „Das ist kein geheimer age-Schlüssel (AGE-SECRET-KEY-1…)." | Etwas anderes eingefügt; für einen öffentlichen Schlüssel (`age1…`) gibt es einen eigenen Satz. |
| „Das ist keine Sicherung von Stowly …", „Das ist keine Datenbank von Stowly." | eine fremde Datei, oder eine Datenbank mit anderem Aufbau, mit Triggern oder Views (unter welchem Namen auch immer). Der Aufbau muss Zeichen für Zeichen dem aus den Migrationen gleichen; was abweicht, nennt das Log. |
| „Die Datei ist beschädigt oder unvollständig." | abgeschnitten oder verändert: eine andere Sicherung nehmen |
| „Die Sicherung stammt von einem neueren Stowly …" | erst Stowly aktualisieren |
| „Gerade läuft ein Update. Zurückspielen geht erst danach." | Updates und Zurückspielen schließen sich aus; umgekehrt wartet auch ein Update. |
| „Beim Hochladen kamen 60 Sekunden lang keine Daten …", „Das Hochladen dauerte länger als 20 Minuten …" | Verbindung zu langsam oder unterbrochen: noch einmal hochladen, am besten im Heimnetz. |
| „Zu viele Versuche. Nächster Versuch in …" | Hochladen und Prüfen gehen einzeln und höchstens sechsmal in 10 Minuten; falsche Passwörter zählen wie bei der Anmeldung. |
| „Das Zurückspielen ist gescheitert: … Die bisherige Datenbank läuft weiter." | Beim Neustart ging etwas schief; der Grund steht im Satz und im Log. Stowly startet dann normal, ohne Neustart-Schleife. Kommt der Neustart erst mehr als 10 Minuten nach dem Einspielen, verwirft Stowly die Sicherung. |

Für den Neustart ersetzt Stowly seinen eigenen Prozess; der Container läuft weiter. Gelingt das nicht, endet der Prozess, und Docker startet den Container neu (dafür muss der automatische Neustart an sein, 19.1); getauscht wird dann dort.

### 8.4 Notweg auf der Kommandozeile

Nur, wenn es in der App nicht geht, etwa bei einem Stowly vor 0.4.0 oder wenn er gar nicht mehr startet, und mit Docker Compose. Dafür braucht es `age` auf einem eigenen Rechner (Debian `sudo apt install age`, macOS `brew install age`; für Windows nennt die Seite des Projekts die Wege). Die Schlüsseldatei aus der App (8.2) nimmt `age` so, wie sie ist.

**Probe-Entschlüsselung**, ab und zu und mit jedem geheimen Schlüssel:

```
age -d -i stowly-schluessel-2026-11-16.txt stowly-2026-11-16-0330.sqlite3.gz.age | gunzip | head -c 15
```

Es muss `SQLite format 3` erscheinen. Gründlicher, mit dem Programm `sqlite3`: `age -d -i stowly-schluessel-….txt stowly-….sqlite3.gz.age | gunzip > probe.sqlite3`, dann `sqlite3 probe.sqlite3 "PRAGMA integrity_check; SELECT COUNT(*) FROM packages;"` (zeigt `ok` und die Zahl der Packungen); `probe.sqlite3` danach löschen.

**Zurückspielen:** entschlüsseln und entpacken, Server anhalten, Datei ersetzen, neue Kennung, starten:

```
age -d -i stowly-schluessel-2026-11-16.txt stowly-2026-11-16-0330.sqlite3.gz.age | gunzip > stowly-2026-11-16.sqlite3
docker compose stop
docker compose run --rm -T --no-deps stowly sh -c \
  'rm -f /data/stowly.sqlite3-wal /data/stowly.sqlite3-shm && cat > /data/stowly.sqlite3' \
  < stowly-2026-11-16.sqlite3
docker compose run --rm --no-deps stowly python -m stowly --new-dataset
docker compose up -d
```

- Der dritte Befehl schreibt die Datei als der Benutzer des Containers ins Volume; so stimmen die Rechte.
- `--new-dataset` gibt dem Datenbestand eine neue Kennung und endet; danach holen alle Geräte den Bestand vollständig neu. Eine Sicherung von Stowly bringt zwar eine eigene Kennung mit; war dieselbe Datei aber schon einmal eingespielt, kennen die Geräte sie bereits. Andere Kopien der Datenbank (Schnappschuss des Volumes, Kopie der Datei bei angehaltenem Server, Sicherung des ganzen Rechners) tragen die alte; ohne neue Kennung behielten die Geräte Packungen, die es auf dem Server nicht mehr gibt. Der Befehl schadet nie.
- **Anders als in der App** behält dieser Weg nichts aus der laufenden Datenbank: Geräte, Passwort, Abos für Benachrichtigungen und die Einstellungen aus der App kommen aus der Sicherung, und Kennungen von Packungen, die erst nach der Sicherung entstanden, sind nicht reserviert. Geräte, die erst nach der Sicherung angemeldet wurden, melden sich neu an; ihre lokalen Daten und ungesendeten Änderungen bleiben dabei erhalten. Abos für Benachrichtigungen, die nach der Sicherung entstanden sind, fehlen; die App meldet sich beim nächsten Start von selbst neu an.

## 9. Aktualisieren

Wie ein Update geht, hängt davon ab, wie der Container entstand:

| Container | Update | Abschnitt |
|---|---|---|
| mit Docker Compose (Abschnitt 3) | von Hand: in der App „Jetzt sichern“, dann `docker compose pull` und `docker compose up -d` | 9.3 |
| per Mausklick in DSM (Abschnitt 19) | per Knopf in der App; eingespielt wird es vom Updater-Container | 9.2, 19.3 |

Für beide gilt:

- Ob es eine neue Version gibt, zeigt die App unter Einstellungen → „Aktualisierung“ samt Änderungen, solange dort der Schalter „Nach neuen Versionen suchen“ an ist; je Version kommt einmal eine Push-Nachricht. Seit 0.9.0 steht dazu auf jeder Seite ein Hinweis: am PC „Version X.Y.Z verfügbar“ über „Abmelden“, am Handy ein Punkt am Menü-Knopf und dieselbe Zeile oben im Menü.
- Vorher sichern: in der App „Jetzt sichern“ und die Sicherung herunterladen (Abschnitt 8).
- Die Datenbank bringt der Server beim Start selbst auf den neuen Stand (Migrationen).
- Zurück auf eine ältere Version geht nicht mit einer neueren Datenbank: Der Server verweigert dann den Start mit einer Meldung. Dafür ist die Sicherung von vorher da.
- Die Web-App auf den Geräten lädt ihre neue Fassung selbst, sobald sie den Server das nächste Mal erreicht, und bietet sie mit „Neu laden“ an (bis 0.8.0 „Jetzt aktualisieren“). Passen App und Server einmal nicht zusammen, fordert die App zum Aktualisieren auf; ungesendete Änderungen bleiben erhalten.
- Muss beim Umstieg auf eine Version etwas von Hand geschehen, steht es im Changelog unter „Von Hand“.

Alte Images räumt `docker image prune` weg.

### 9.1 Python-Pakete im Image, Abhängigkeiten erneuern

Das Image installiert die Python-Pakete aus zwei Dateien, in denen jede Datei von PyPI auf Version und Prüfsumme festgelegt ist: `server/requirements.lock` (alles, was Server und Druckdienst zur Laufzeit brauchen, dazu setuptools für den Bau) und `print/requirements-brother.txt` (die Brother-Bibliothek). pip löst dabei nichts auf und lädt nichts ungeprüft nach; weicht eine Datei auf PyPI von ihrer Prüfsumme ab, bricht der Bau ab. Ein Bau in einem Jahr bekommt so dieselben Versionen wie heute, und es sind die, mit denen die Tests liefen. Neuere Versionen kommen nur mit einer neuen Sperrdatei ins Repository. Der Raspberry Pi nimmt Pillow, Starlette und uvicorn aus Debian; für ihn gilt nur `print/requirements-brother.txt` ([`../pi/README.md`](../pi/README.md)).

**Abhängigkeiten erneuern** am Entwicklungsrechner (dieselbe Anleitung steht am Kopf von `server/requirements.lock`):

1. Die gewünschten Versionen in der Entwicklungsumgebung einspielen, etwa `python -m pip install -U -e "./print[dev]" -e "./server[dev]"`, und alle Prüfungen laufen lassen: `python -m pytest` in `server` und `print`, `npm run test:e2e` in `web`.
2. Im Ordner `server`: `python tests/test_requirements_lock.py`. Das schreibt `requirements.lock` neu: Pakete und Versionen aus den Metadaten der Umgebung, die Prüfsummen aller Dateien jeder Version von PyPI.
3. `git diff server/requirements.lock` lesen (neue Pakete, neue Versionen, Lizenzen), dann `python -m pytest tests/test_requirements_lock.py` und das Image bauen (Prüfliste F1).

Wer eine Abhängigkeit ergänzt oder aktualisiert und die Sperrdatei vergisst, merkt es an `server/tests/test_requirements_lock.py`: Der Test nennt, was fehlt oder abweicht. `print/requirements-brother.txt` wird von Hand gepflegt (Versionen und Prüfsummen aus `https://pypi.org/pypi/<name>/<version>/json`); der Test prüft, dass der Brother-Bibliothek zusammen mit der Sperrdatei nichts fehlt.

### 9.2 Per Knopf in der App, mit dem Updater-Container

Für einen Container, der per Mausklick in DSM entstand (Abschnitt 19). Der Server merkt selbst, wenn eine neue Version als „latest“ veröffentlicht ist, und die App bietet sie unter Einstellungen → „Aktualisierung“ an. Ein Tipp auf „Update installieren“ legt eine Anforderung im Datenordner ab. Ausgeführt wird sie vom **Updater-Container** `stowly-updater`, denn der Server selbst darf Docker nicht bedienen. Der Updater läuft aus demselben Image wie der Server und nimmt dessen Datenordner mit. Regeln und Dateien: [`integrationen.md`](integrationen.md), Abschnitt 10.

**Einmal einrichten:** im Assistenten im Schritt „Updates“ (Abschnitt 19.2) den Schalter „Nach neuen Versionen suchen“ einschalten und den Updater-Container mit dem Befehl von dort anlegen (19.3). Danach steht in der Einrichtung im Schritt „Updates“ „Updater-Container bereit“.

**Was beim Update geschieht** (etwa ein bis zwei Minuten):
- Der Updater lädt das neue Image; scheitert das, läuft die alte Version unverändert weiter.
- Er hält Stowly an und legt eine Kopie der Datenbank in `update/` im Datenordner ab (`before-<alt>-<zeit>.sqlite3`; die drei neuesten bleiben).
- Er legt den Container mit dem neuen Image neu an, mit denselben Ports, Ordnern, Umgebung und Neustart-Regel, und startet ihn. Wird der Container binnen drei Minuten nicht „healthy“, spielt er die Kopie zurück und startet die alte Version.
- Das Ergebnis zeigt die App, die Einzelheiten stehen in `update/log` im Datenordner. Die Web-App auf den Geräten bietet danach „Neu laden“ an (bis 0.8.0 „Jetzt aktualisieren“).
- Eine ältere Version installiert der Updater nicht: Zurück geht es nur mit der Sicherung (Abschnitt 8.3).

**Grenzen:**
- Nicht für Docker Compose: Neben einem Container aus Docker Compose läuft der Updater zwar, meldet sich aber nicht bereit, und die App bietet kein Installieren an. Dort wird von Hand aktualisiert (9.3).
- Der Updater-Container läuft als root und bedient Docker über dessen Socket. Ein eigenes Netz hat er nicht; das Image lädt Docker selbst.
- Meldet die App nach einem Update, dass der Updater älter ist als Stowly, den Befehl noch einmal ausführen, aber erst, wenn das Update fertig ist (19.3).

### 9.3 Von Hand mit Docker Compose

Für einen Container aus der Compose-Datei (Abschnitt 3), im Ordner der Datei:

1. In der App „Jetzt sichern“ und die Sicherung herunterladen (Abschnitt 8).
2. Steht in der Zeile `image` eine feste Version (Abschnitt 3), dort die neue eintragen.
3. Das neue Image holen und den Container damit neu anlegen:

   ```
   docker compose pull
   docker compose up -d
   docker compose logs --tail 50 stowly
   ```

Nach etwa einer halben Minute zeigt `docker compose ps` wieder „healthy“.

Neben einem Container aus Docker Compose den Updater-Container (19.3) nicht anlegen, und den Container nicht in der Docker-Oberfläche von DSM bearbeiten: Compose ist dann nicht mehr im Bilde.

Zurück geht es nur mit der Sicherung von vorher (Abschnitt 8.3), denn eine ältere Version startet nicht mit einer neueren Datenbank.

### 9.4 Eine neue Version veröffentlichen

Am Entwicklungsrechner, im Repository:

1. In `CHANGELOG.md` einen Abschnitt `## X.Y.Z` schreiben. Muss beim Umstieg etwas von Hand geschehen, kommt es dort unter „Von Hand".
2. `python scripts/release.py X.Y.Z` setzt die Nummer an allen Stellen. Danach alle Prüfungen laufen lassen, committen („Version X.Y.Z") und das Tag setzen: `git tag vX.Y.Z`.
3. `git push` und `git push origin vX.Y.Z`. GitHub Actions (`.github/workflows/release.yml`) testet, baut das Image ohne die Brother-Bibliothek und startet es, bevor es hochgeladen wird: Der Image-Test (`scripts/image_smoke.py`) prüft das Image selbst, die Compose-Datei aus Abschnitt 3 samt den freiwilligen Zeilen, einen Container mit den Resten von 0.6.1 und ein Update wie per Knopf in DSM. Ist er rot, wird nichts veröffentlicht. Sonst lädt GitHub Actions das Image hoch, zunächst ohne Tag; erst wenn es dieselbe Image-ID hat wie das geprüfte, bekommt es seine Tags, und danach erscheint das Release als „latest". Erst dann sieht es der Server. Scheitert ein Tag, bleiben die schon gesetzten stehen (alle auf dem geprüften Image), und es gibt kein Release; „Re-run failed jobs“ wiederholt den Job. Als „latest" (Image `:latest` und Release) gilt nur die höchste Version unter allen Tags `vX.Y.Z`; die vorige verliert die Markierung dabei von selbst. Eine später nachgereichte ältere Nummer bekommt sie nicht.

Ein Tag mit Zusatz (`vX.Y.Z-rc.1`) durchläuft dasselbe als Vorabversion: Das Image heißt `:X.Y.Z-rc.1`, es gibt kein `:latest`, und das Release ist als Vorabversion markiert. Der Server bietet es nicht an; so lässt sich die Pipeline gefahrlos ausprobieren. Bei jedem Push läuft der Image-Test vollständig, mit allen Stufen (`.github/workflows/tests.yml`).

Das Image setzt keine Umgebungsvariable. Wo der Server nach neuen Versionen fragt, steht im Code: `UPDATE_REPO` in `server/stowly/config.py`. Ein Fork setzt es auf sein eigenes Repository (Besitzer/Name); sonst scheitert sein Release mit „UPDATE_REPO nennt ein anderes Repository als GITHUB_REPOSITORY“. Der Befehl für den Updater-Container (19.3) fragt Docker nach dem Image des laufenden Containers.

Beim allerersten Image muss das Paket auf GitHub einmal öffentlich gestellt werden (Paket `stowly` → Package settings → Change visibility → Public). Sonst kann der Rechner es nicht ohne Anmeldung laden.

**Docker Hub** (seit 0.3.0, damit DSM das Image über seine Suche findet): einmal ein kostenloses Konto anlegen und dort einen Zugangs-Token mit „Read, Write, Delete" erzeugen. Zum Hochladen der Images reichte „Read & Write"; die Beschreibung ändern darf nur ein Token mit dem dritten Recht. Im Repository auf GitHub unter Settings → Secrets and variables → Actions die Secrets `DOCKERHUB_USERNAME` und `DOCKERHUB_TOKEN` sowie die Variable `DOCKERHUB_IMAGE` (etwa `xbitwinsdkx/stowly`) anlegen. Fehlt der Token, baut die Pipeline nur für ghcr.io.

**Beschreibung auf Docker Hub:** Kurzbeschreibung (sie erscheint in der Suche von Docker Hub und DSM) und Übersicht stehen in [`dockerhub.md`](dockerhub.md): oben zwischen zwei Zeilen `---` die Kurzbeschreibung mit höchstens 100 Bytes, darunter die Übersicht mit der Compose-Datei zum Kopieren, höchstens 25 000 Bytes.
- **Setzen:** `.github/workflows/dockerhub.yml` überträgt beides, sobald sich die Datei auf `main` ändert, und von Hand (Actions → „Docker Hub" → „Run workflow"). Ob es geklappt hat, sagt die Meldung „gesetzt und nachgeprüft" am Lauf. Reicht der Token nicht, scheitert nur dieser Lauf, mit einem Satz dazu; das Release hängt nicht daran.
- **Nicht auf Docker Hub selbst ändern:** Der nächste Lauf überschreibt es.
- **Passend zu `latest`:** Der Text gilt für die Version hinter `latest`. Wer Ports, Datenordner oder die Variablen ändert, zieht `dockerhub.md` nach: `server/tests/test_install_docs.py` vergleicht die Compose-Datei an ihren vier Stellen (`docker-compose.yml`, README, Abschnitt 3 hier und `dockerhub.md`) und mit dem Dockerfile, `server/tests/test_dockerhub_description.py` die genannten Variablen mit `config.py`. Ändert eine Version den Text, die Datei erst pushen, wenn das Release fertig ist.

## 10. Wo die Daten liegen

| Was | Wo |
|---|---|
| Datenbank mit allem: Bestand, Einkaufsliste, Produktbilder, Geräte und ihre Abos für Benachrichtigungen, Ereignisprotokoll, der Schlüssel des Servers für Benachrichtigungen, was Stowly zuletzt nach Bring! geschrieben hat, die Einstellungen aus der App (ohne Tokens) | Docker-Volume `stowly-data`, im Container `/data/stowly.sqlite3` (im Betrieb dazu `-wal` und `-shm`) |
| Druckdienst des Servers: Auftragsspeicher samt `boot_id`, Bilder des Bild-Treibers | im selben Volume unter `/data/print/` (`jobs.sqlite3`, `images/`). Nicht in den Sicherungen; geht er verloren, fragt die App bei offenen Etiketten nach, statt doppelt zu drucken |
| Sicherungen, verschlüsselt | `/backups`, wenn dort ein eigener Ordner eingebunden ist (Docker Compose: die Zeile `- ./backups:/backups`; DSM: Abschnitt 19.4), sonst im Volume unter `/data/backups/` (Abschnitt 8.1); die geheimen Schlüssel dazu nur beim Haushalt |
| Tokens aus der App: für Home Assistant und den Sensor; der API-Schlüssel für die Vorschläge von Claude | im Volume unter `/data/secrets/` (Ordner `0700`, Dateien `0600`); nicht in den Sicherungen (Abschnitte 17.2, 18.1, 21) |
| Zurückspielen: die hochgeladene Datei, die geprüfte Kopie und 7 Tage lang die Datenbank von vor dem Zurückspielen (`previous.sqlite3`) | im Volume unter `/data/restore/` (`0700`); nicht in den Sicherungen (Abschnitt 8.3) |
| Rückrufe (seit 0.9.0): die zuletzt geladene Liste von lebensmittelwarnung.de | im Volume als `/data/recalls/feed.xml`; nicht in den Sicherungen, der Server lädt sie täglich neu (Abschnitt 25) |
| Einstellungen des Servers | die fünf Variablen aus Abschnitt 3 in der Compose-Datei bzw. in den Einstellungen des Containers in DSM; alles, was in der App eingestellt wurde (Push-Kontakt, Updates, Sicherung, Adresse und Liste von Home Assistant, Modell und Tageszähler der Vorschläge von Claude, ausgeblendete Rückrufe, Stand der Einrichtung), in der Datenbank (`server_config`), das Passwort nur als Hash, die Tokens aus der App in `/data/secrets/` |
| Zertifizierungsstelle und Zertifikat für HTTPS (Abschnitt 20) | im Volume unter `/data/tls/`; nicht in den Sicherungen, beim Umzug den ganzen Datenordner mitnehmen |
| eigene Anpassungen: Ports, Netz des Proxys, Ordner der Sicherungen | in der Compose-Datei (Abschnitte 3, 4.3 und 8.1) |
| die Zertifizierungsstelle für Home Assistant | im Volume als `/data/ha-ca.pem`, falls angelegt (Abschnitt 17.4) |
| lokale Kopie je Gerät, ungesendete Änderungen, Token | im Browser-Speicher des Handys (IndexedDB) |

Das Volume findet `docker volume inspect stowly-data` (unter Debian üblicherweise `/var/lib/docker/volumes/stowly-data/_data`). `docker compose down` lässt es bestehen; erst `docker compose down -v` löscht es und damit den ganzen Haushalt. Beim Container per Mausklick (Abschnitt 19) ist der Datenordner der Ordner, der unter `/data` eingebunden ist, etwa `docker/stowly`.

**Was neben der Datenbank liegt** (`/data/tls`, `/data/secrets`, `/data/restore`, `/data/recalls`, `/data/print`, eine `ha-ca.pem`), steht in keiner Sicherung. Wer umzieht, nimmt deshalb den ganzen Datenordner mit (Abschnitt 20.4). Sonst entsteht eine neue Zertifizierungsstelle, und die Tokens für Home Assistant und den Sensor sowie der API-Schlüssel für Anthropic sind neu einzutragen.

Im Log des Servers (`docker compose logs stowly`) stehen Zugriffe und Hinweise, nie Passwort, Tokens, API-Schlüssel oder ein geheimer Schlüssel. Von den Vorschlägen von Claude stehen dort nur Modell, Tokens und die Kennung der Anfrage, nie Vorratsliste, Wunsch oder Antwort.

## 11. Wenn etwas nicht geht

| Beobachtung | Wahrscheinliche Ursache |
|---|---|
| `/api/health` zeigt `"configured": false`; die App zeigt „Willkommen bei Stowly" | Es gibt noch kein Passwort. In der App vergeben (Abschnitt 19.2). |
| Statt der App erscheint eine Seite „Stowly kann nicht in seinen Datenordner schreiben" | Der eingebundene Ordner gehört einem anderen Benutzer. Abhilfe steht auf der Seite (Abschnitt 19.1). |
| `http://<NAS>:8010` lädt nicht, der Container läuft aber | In DSM steht die Zahl in der Spalte „Container-Port" statt „Lokaler Port"; links steht dann eine Zahl wie 49159. Container anhalten, bearbeiten, links 8010 und 8443 eintragen, rechts 8010 und 8443 (Abschnitt 19.1). |
| Die App meldet „Noch keine sichere Verbindung", obwohl das Zertifikat installiert ist | iPhone: Schalter unter Zertifikatsvertrauenseinstellungen aus; Windows: Browser nicht neu gestartet; oder Port 8443 in DSM in der falschen Spalte („Container-Port" statt „Lokaler Port", Abschnitt 19.1). |
| Die Startseite zeigt „die Web-App ist noch nicht gebaut" (Status 503) | Nur beim Betrieb aus dem geklonten Repository: im Ordner `web` `npm ci` und `npm run build` (Abschnitt 12). Im Image startet Stowly ohne Web-App gar nicht (Exit-Code 3, siehe unten). |
| Der Proxy meldet „502 Bad Gateway" | Er erreicht den Container nicht: Tabelle in Abschnitt 4.3 (gemeinsames Netz oder die Port-Zuordnung in der Compose-Datei). |
| Zertifikatswarnung auf dem Handy | Wurzelzertifikat nicht installiert, auf dem iPhone das volle Vertrauen nicht eingeschaltet, oder dem Zertifikat fehlt der Subject Alternative Name. |
| Die App meldet, der Server sei nicht erreichbar, obwohl die Adresse im Browser aufgeht | Der Proxy liefert unter `/api/health` etwas anderes als Stowly; Probe B3. |
| Scannen fehlt oder die App lässt sich nicht installieren | Die App läuft über `http://` statt über die HTTPS-Adresse (Abschnitt 6). |
| Eine neue Version kommt nicht auf den Handys an | „Cache Assets" im Proxy ist an; Probe B4. |
| Gescannte Produkte bleiben ohne Namen | Der Container kommt nicht ins Internet, oder Open Food Facts kennt den Barcode nicht; Probe A14. Der Name lässt sich immer von Hand eintragen. |
| „Stowly erreicht lebensmittelwarnung.de … nicht“ auf der Seite Warnungen (seit 0.9.0) | Der Container kommt nicht ins Internet, oder das Portal antwortet seit zwei Tagen nicht. Stowly versucht es alle zwei Stunden; bisherige Hinweise bleiben stehen (Abschnitt 25). |
| „Die Liste von lebensmittelwarnung.de sieht anders aus als erwartet …“ (seit 0.9.0) | Das Portal hat den Aufbau seiner Liste geändert. Hilft nur eine neuere Version von Stowly (Abschnitt 9). |
| Nach dem Zurückspielen auf der Kommandozeile: Fehler „readonly database" im Log | Die Datei gehört nicht dem Benutzer des Containers. Nach Abschnitt 8.4 einspielen oder `chown 10001:10001` auf die Datei im Volume. |
| Beim Zurückspielen: „Der Schlüssel passt nicht zu dieser Sicherung." | Die Sicherung ist für einen anderen Schlüssel verschlüsselt. Unter „Sicherung" zeigt „Schlüssel prüfen", ob ein aufgehobener Schlüssel zu den gespeicherten passt (Abschnitt 8.2). |
| Unter „Zurückspielen" steht „Das Zurückspielen ist gescheitert: …" | Beim Neustart ging etwas schief; die bisherige Datenbank läuft weiter. Grund im Satz und im Log (Abschnitt 8.3). |
| „Beim ersten Start lässt sich eine Sicherung nur im Heimnetz zurückspielen …" | Die Seite ist über einen Namen oder eine Adresse außerhalb des Heimnetzes offen: Stowly über seine IP-Adresse öffnen, etwa `http://192.168.1.10:8010`. |
| Die Anmeldung wird trotz richtigem Passwort abgelehnt (zu viele Fehlversuche) | Sperre nach 5 falschen Passwörtern; 60 Sekunden warten. |
| Ein Update per Knopf steht lange auf „wird installiert“, Stowly läuft aber schon mit der neuen Version | Der Updater wurde mitten im Update ersetzt, meist weil sein Befehl (DSM-Aufgabe) währenddessen noch einmal lief. Ein Updater ab 0.5.1 übernimmt das angefangene Update eine Minute, nachdem der alte Updater-Container gelöscht wurde. Starb der alte schon beim Laden des Images, oder ist der neue älter als 0.5.1, wartet er 30 Minuten und bringt es dann zu Ende. Den Befehl nie während „wird installiert“ ausführen (Abschnitt 19.3). Die Schritte stehen in `update/log` im Datenordner. |
| Etiketten für einen Drucker am Server bleiben „ausstehend" | Sagt die App „Der Druckdienst des Servers läuft nicht": Im Log steht „Der Druckdienst des Servers ließ sich nicht starten", meist ist `/data/print` nicht beschreibbar (`docker compose exec stowly ls -ld /data/print`); `/print/…` antwortet dann mit 503. Sonst ist das Etikett noch nicht abgeglichen; die App versucht es nach dem nächsten Abgleich wieder („Jetzt drucken" gleicht vorher ab). |
| Im Log „Schrift DejaVuSans… fehlt" | Die Etiketten entstehen mit einer Ersatzschrift ohne Umlaute. Die Schriften liegen im Paket `stowly_print` (Ordner `fonts`) und im Image zusätzlich als `fonts-dejavu-core`; fehlen sie an beiden Stellen, ist die Installation unvollständig: ein selbst gebautes Image mit `docker build --no-cache` neu bauen (Abschnitt 12), beim fertigen Image bitte melden; ohne Docker `sudo apt install fonts-dejavu-core` und den Server neu starten. |
| Ein Brother am Server meldet `config` | Modell, Adresse oder Rolle passen nicht, oder die Brother-Bibliothek fehlt: Im fertigen Image fehlt sie immer (Abschnitte 12 und 14.5). Grund im Log (Abschnitt 14). |
| Der Container startet nicht; im Log „Konfigurationsfehler: STOWLY_…" | Ein Wert unter `environment` hat die falsche Form: Die Meldung nennt die Variable und was erwartet ist, nie den Wert. Korrigieren, dann `docker compose up -d`; in DSM (vorher `latest` neu laden, Abschnitt 19) unter „Umgebung“ des Containers (Abschnitt 19.1). |
| Der Container startet nicht; im Log „Konfigurationsfehler: STOWLY_… gibt es nicht mehr. …“ | Am Container steht noch eine Variable, die es nicht mehr gibt. Die Zeile löschen (in DSM vorher `latest` neu laden, Abschnitt 19) und den Wert in der App eintragen; der Satz nach der Meldung nennt die Stelle, und das Log nennt alle Funde auf einmal. Wohin welcher Wert gehört: Kasten am Ende von Abschnitt 3. Nach einem Update per Knopf läuft die alte Version weiter; den Grund zeigt `update/log` im Datenordner. |
| Im Log beim Start „Ohne Wirkung, nichts zu tun: …“ | Reste einer älteren Version am Container. Nichts zu tun; die Zeilen dürfen bleiben. |
| Im Log beim Start „Unbekannt, ohne Wirkung: …“ | Ein Name mit `STOWLY_`, den Stowly nicht kennt, vielleicht ein Tippfehler wie `STOWLY_OFF_ENABLD`. Stowly läuft, aber die Einstellung wirkt nicht: den Namen mit der Tabelle in Abschnitt 3 vergleichen. |
| Der Container startet nicht; im Log „Die Installation ist unvollständig: …“ (Exit-Code 3) | Das Image ist falsch gebaut: Ihm fehlt die Web-App oder das Paket für den Raspberry Pi. Ein selbst gebautes neu bauen (Abschnitt 12); beim fertigen Image bitte melden. |
| Das Haushalts-Passwort ist vergessen | `docker compose exec stowly python -m stowly --set-password` (Abschnitt 3, Hinweise); per Mausklick in DSM über das Terminal des Containers (Abschnitt 19.2). |
| Unter „Aktualisierung“ steht „Das frühere Update-Skript meldet sich noch“ | Seine Aufgabe auf dem Rechner läuft noch; mit der neuen Compose-Datei kann es nicht arbeiten. Die Aufgabe löschen (Kasten am Ende von Abschnitt 3) und von Hand aktualisieren (Abschnitt 9.3). |
| „… ist nicht beschreibbar (Benutzer 10001)." | Der Benutzer des Containers darf nicht in den Ordner der Sicherungen schreiben. Docker Compose: `sudo chown 10001:10001 backups`; DSM: Schreibrecht wie in Abschnitt 19.4. Der nächste Versuch kommt nach einer Stunde von selbst, oder gleich mit „Jetzt sichern". |
| Unter „Sicherung" steht „Der eigene Ordner wird nicht benutzt" | `/backups` ist eingebunden, aber Benutzer 10001 darf nicht hineinschreiben; die Sicherungen gehen so lange in den Datenordner. Docker Compose: `sudo chown 10001:10001 backups`; DSM: Schreibrecht wie in Abschnitt 19.4. |
| Die App nennt bei der Sicherung „Es fehlt ein öffentlicher Schlüssel …" | Uhrzeit oder Schalter ist in der App eingestellt, aber es gibt keinen Schlüssel: in der App „Schlüssel erzeugen" (Abschnitt 8.2). |
| „Benachrichtigungen" fehlen in der App oder melden „nicht eingerichtet" | Es fehlt der Kontakt für die Push-Dienste: in der App unter Einstellungen → „Einrichtung und Zugang“ eintragen (Abschnitt 15). |
| Die Testnachricht meldet „Der Push-Dienst lehnt ab (403). Stimmt der Kontakt für die Push-Dienste?“ | Der Kontakt ist keine gültige E-Mail- oder `https:`-Adresse; Apple prüft das streng. |
| Die Testnachricht meldet „nicht erreichbar" | Der Container kommt nicht ins Internet (die Push-Dienste von Apple, Google, Mozilla und Microsoft). |
| Die Tagesnachricht kommt nicht | Sie kommt nur, wenn seit der letzten etwas neu bald fällig oder abgelaufen ist, und nur bis 21 Uhr (Abschnitt 15.1). Unter „Einstellungen" nennt die App den letzten Lauf und einen Fehler; im Log steht „Tagesnachricht: nichts Neues." oder „… kein Abo erreicht". |
| Unter „Home Assistant" steht „Home Assistant lehnt den Token ab." | Der Token ist falsch, oder er wurde in HA gelöscht: neuen langlebigen Token anlegen (Abschnitt 17.2) und in der App unter „Zugangs-Token" → „Ersetzen" eintragen. |
| „Der Token für Home Assistant fehlt (steht in keiner Sicherung); bitte neu eintragen." | Nach dem Zurückspielen auf einem neuen Rechner oder einem Umzug ohne Datenordner: den Token in der App neu eintragen (Abschnitt 17.2). Ebenso „Der Sensor-Token fehlt …": neu erzeugen und in HA eintragen (18.1). |
| „Die Liste todo.… gibt es in Home Assistant nicht." | Die Liste stimmt nicht: in der App „Verbindung prüfen" und eine Liste wählen. In HA zeigt „Entwicklerwerkzeuge → Zustände" die Listen unter `todo.`. |
| „Die Liste ist in Home Assistant gerade nicht verfügbar." | HA startet gerade neu, oder die Integration Bring! hat ein Problem (in HA unter „Geräte & Dienste"). Stowly versucht es alle zwei Minuten wieder; die Einkaufsliste in Stowly bleibt, wie sie ist. |
| „Home Assistant ist nicht erreichbar." | Adresse in der App falsch, ein Name auf `.local` (löst im Container nicht auf: IP nehmen), Firewall oder HA aus. Probe aus dem Container: `docker compose exec stowly python -c "import httpx2; print(httpx2.get('http://192.168.1.20:8123/api/').status_code)"` zeigt `401` (erreichbar; ohne Token lehnt HA ab). |
| „… Zertifikat nicht vertraut, siehe STOWLY_HA_CA." | HA läuft per https mit eigenem Zertifikat: Abschnitt 17.4. |
| „Home Assistant antwortet mit …" | Ein Fehler in HA; Einzelheiten im Log von HA, bei Stowly steht nur Status und Pfad. „… kennt todo.get_items nicht so (400)": HA liefert über seine Schnittstelle keine Antworten von Diensten (`?return_response`); HA aktualisieren. |
| Ein Eintrag erscheint nicht in Bring! | Er ist keine zwei Minuten offen, oder er hat keinen Namen (ein Platzhalter, der noch auf Open Food Facts wartet), oder in Bring! steht schon ein Artikel desselben Namens: Dann bindet Stowly den Eintrag an ihn, statt einen zweiten anzulegen (Abschnitt 17.1). |
| Der Sensor in HA ist „nicht verfügbar", im Log von HA steht 401 | In `secrets.yaml` fehlt `Bearer ` vor dem Token, oder er stimmt nicht mit dem Sensor-Token überein, etwa nach „Neu erzeugen" (Abschnitt 18.1). Bei 503: Es gibt keinen Sensor-Token; in der App erzeugen (18.1). Bei einem Fehler zum Zertifikat: Abschnitt 18.3. |
| Die App bleibt nach einer Änderung an `STOWLY_CSP` leer, oder die Konsole des Browsers meldet „Content Security Policy" | Die eigene Policy verbietet etwas, das die App braucht: zurück zur Vorgabe (`STOWLY_CSP` leer) und Abschnitt 13. |
| Unter „KI-Vorschläge“ steht „Der API-Schlüssel für die KI-Vorschläge fehlt (steht in keiner Sicherung); bitte neu eintragen.“ | Nach dem Zurückspielen auf einem neuen Rechner oder einem Umzug ohne Datenordner: den Schlüssel in der App neu eintragen (Abschnitt 21.2). |
| „Anthropic lehnt den API-Schlüssel ab. …“ (bei „Prüfen“ oder einem Vorschlag) | Der Schlüssel ist falsch oder wurde in der Console gelöscht: neuen anlegen (21.1) und in der App unter „Ersetzen“ eintragen. |
| „Für das Konto des API-Schlüssels gibt es kein Guthaben, oder die Abrechnung ist nicht eingerichtet …“ | In der Console von Anthropic Guthaben aufladen oder die Abrechnung einrichten. Die Anfrage zählt nicht zum Tageslimit. Meldet Anthropic das als gewöhnlichen Fehler (400), steht in der App „Anthropic hat die Anfrage nicht angenommen …“ und im Log der Satz von Anthropic. |
| „Das gewählte Modell steht für diesen API-Schlüssel nicht bereit. …“ | Das Modell ist für das Konto nicht freigeschaltet oder wurde abgekündigt: ein anderes wählen, „Prüfen“. |
| „Anthropic ist nicht erreichbar (Internetverbindung oder DNS des Servers prüfen).“ | Der Container kommt nicht ins Internet, oder eine Firewall sperrt `api.anthropic.com`: Probe in Abschnitt 21.4. Im Log steht die Art des Fehlers. |
| „Anthropic bremst gerade …“ oder „Anthropic ist gerade überlastet oder gestört. …“ | Eine kurze Wartezeit hat Stowly schon selbst abgewartet und es noch einmal versucht. Später noch einmal; die Anfrage zählt nicht. Kommt es oft vor, in der Console die Grenzen des Kontos ansehen. |
| „Die Verbindung zu Anthropic ist während der Anfrage abgebrochen. …“ | Das Netz des Servers war kurz weg, nachdem die Anfrage schon unterwegs war. Noch einmal; die Anfrage zählt, denn Anthropic kann sie berechnet haben. |
| „Claude hat nicht rechtzeitig geantwortet. …“ | Claude brauchte zu lange; ein Auftrag wartet höchstens 90 Sekunden. Noch einmal, oder Sonnet bzw. Haiku wählen. Die Anfrage zählt, denn Anthropic kann sie berechnet haben. |
| „Claude lehnt diese Anfrage ab. …“ | Der Wunsch oder ein Produktname führte zur Ablehnung. Bei Opus und Sonnet antwortet sonst meist schon ein Ersatzmodell; den Wunsch umformulieren. |
| Mit Opus und Sonnet scheitert jede Anfrage mit „Anthropic hat die Anfrage nicht angenommen …“, mit Haiku nicht | Vermutlich nimmt Anthropic den Kopf für das Ersatzmodell (`server-side-fallback-2026-07-01`) für dieses Konto nicht an; im Log steht der Satz von Anthropic mit der Kennung der Anfrage. Bis zu einem Update Haiku wählen. |
| „Heute sind schon 20 Anfragen an Claude gegangen …“ | Das Tageslimit des Haushalts ist erreicht; um Mitternacht (`STOWLY_TIMEZONE`) geht es wieder. Die Such-Links gehen weiter. |
| Die Karte eines Druckers am Pi meldet „Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.“ (seit 0.8.0) | Die https-Adresse des Pi scheiterte sofort. Meist fehlt diesem Gerät das Vertrauen in die CA hinter dem Zertifikat des Pi (Abschnitt 20.5), oder das Zertifikat ist abgelaufen. Probe und Abhilfe: [`../pi/README.md`](../pi/README.md), Fehlersuche. |
| Die Karte eines Druckers am Pi meldet „Der Browser sperrt die http-Adresse des Pi.“ (seit 0.8.0) | Stowly läuft über HTTPS, und daraus lässt der Browser keine Anfrage an eine http-Adresse zu (Mixed Content, Abschnitt 20.5). Fehlt beim Drucker unter „Bearbeiten“ die https-Adresse des Pi: neu koppeln. Bis dahin „Über die Seite des Druckers drucken“. |
| Karte oder Editor meldet „… kann noch keine gedrehten Etiketten.“ (seit 0.8.0) | Die Gestaltung ist gedreht (Abschnitt 14.6), der Druckdienst auf dem Pi ist älter als 0.8.0. Steht „(zuletzt bekannt)“ dabei, urteilt Stowly nach der letzten Sichtung; ist der Pi inzwischen neuer, genügt einmal „Verbindung prüfen“ mit einem Gerät in seinem WLAN. Sonst den Pi neu koppeln („Raspberry Pi koppeln“, dann „Vorhandenen Drucker übernehmen“). Bis dahin bleiben seine Etiketten ausstehend; falsch gedruckt wird nichts. |
| Das Drucker-Symbol neben der Wolke ist durchgestrichen oder zeigt ein Kreuz (seit 0.9.0) | Durchgestrichen: Dieses Gerät erreicht den Drucker gerade nicht, hat ihn aber in den letzten 7 Tagen erreicht; meist ist es in einem anderen WLAN als der Pi. Kreuz: Der Druckdienst antwortet, der Drucker druckt so nicht (aus, falsche Rolle, Druckdienst zu alt). Ein Tipp öffnet die Drucker-Seite; „Verbindung prüfen“ nennt Grund und Rat. Eine Zahl daneben sind eigene Etiketten, die auf einen Drucker warten, der nicht bereit ist. |
| Das WLAN des Pi lässt sich nicht einrichten oder umschalten, oder der Pi ist danach nicht zu finden (seit 0.8.0) | [`../pi/README.md`](../pi/README.md), Fehlersuche (Zeilen zum WLAN) und Abschnitt 6. |
| „Was koche ich?“, die Einkaufsliste oder die Statistik fehlt im Menü (seit 0.8.0) | Sie ist unter Einstellungen → „Funktionen“ ausgeschaltet, für alle Geräte (Abschnitt 22). Über ihre Adresse geöffnet, zeigt die Seite den Weg dorthin. |
| Unter „KI-Vorschläge“ steht „Vorschläge von Claude sind in den Einstellungen unter „Funktionen“ ausgeschaltet …“ | Der Schalter unter „Funktionen“ ist aus (Abschnitt 22). Der Schlüssel bleibt gespeichert und gilt nach dem Einschalten wieder. |
| Unter „Funktionen“: „Der Server ist älter als die App und kennt den Schalter noch nicht; …“ (0.8.x: „Die Schalter braucht Stowly 0.8.0 am Server. …“) | Die App ist neuer als der Server, etwa nach einem Rückweg auf eine ältere Version. Der Schalter springt zurück; erst den Server aktualisieren (Abschnitt 9), dann noch einmal versuchen. |
| Ein Programm bekommt von `/api/read/v1/expiring` 401, ein Kalender 404 (seit 0.8.0) | Der Schlüssel stimmt nicht, ist von der anderen Art oder der Zugang ist gelöscht: neu anlegen (Abschnitt 23.1). Bei 401 auch prüfen, ob `Bearer` und ein Leerzeichen vor dem Schlüssel stehen. |
| „Zu viele Abrufe mit diesem Zugang. …“ (429) | Mehr als 60 Abrufe in einer Minute mit einem Zugang, meist ein zu kurzes Intervall; bei Homepage zählt `refreshInterval` in Millisekunden. Je Programm einen eigenen Zugang nehmen (Abschnitt 23.1). |

## 12. Selbst bauen

Das fertige Image (Abschnitt 3) enthält die Brother-Bibliothek nicht (Abschnitt 14.5), und es gibt es nur für amd64. Wer einen Brother-Drucker vom Server aus ansteuert, im Heimnetz (14.2) oder am USB des Servers (14.3), baut das Image selbst, ebenso, wer einen anderen Rechner hat (ungeprüft). Dafür braucht es Docker, `git` auf dem Rechner und Internet für die Quellen, die Basis-Images und die Pakete von npm und PyPI (Abschnitt 9.1). Docker holt die Quellen zum Tag einer Version selbst von GitHub; auf dem Rechner bleibt kein Ordner davon zurück:

```
docker build --build-arg STOWLY_BROTHER=1 -t stowly:0.7.0-brother https://github.com/xBitwinSDKx/stowly.git#v0.7.0
```

`STOWLY_BROTHER=1` ist die Vorgabe und nimmt die Brother-Bibliothek auf; das fertige Image entsteht mit `0`. Der Bau dauert einige Minuten (die Web-App wird im Image mitgebaut) und bricht ab, wenn der Installation etwas fehlt (Exit-Code 3). In der Compose-Datei aus Abschnitt 3 dann `image: stowly:0.7.0-brother` statt `image: xbitwinsdkx/stowly:latest` eintragen und `docker compose up -d`.

Ein selbst gebautes Image gibt es nur auf diesem Rechner: `docker compose pull` findet dafür nichts. Für eine neue Version in der App „Jetzt sichern“, mit dem Tag der neuen Version noch einmal bauen (etwa `#v0.7.1` und `-t stowly:0.7.1-brother`), den neuen Namen in die Zeile `image` schreiben, dann `docker compose up -d`. Wer ein Image mit der Brother-Bibliothek an andere weitergibt, muss deren GPL-Bedingungen einhalten (Abschnitt 14.5).

**Drucker am USB des Servers:** In der Compose-Datei unter `stowly:` die Zeilen unter `volumes` so ergänzen und die übrigen dazusetzen, so weit eingerückt wie `image:`:

```yaml
volumes:
  - stowly-data:/data
  - /dev/bus/usb:/dev/bus/usb
device_cgroup_rules:
  - "c 189:* rmw"
group_add:
  - "46"
```

Eingebunden wird der ganze USB-Baum statt eines festen Gerätepfads, denn die Nummer des Geräts ändert sich bei jedem Einstecken; `device_cgroup_rules` erlaubt dem Container die USB-Geräte (Hauptnummer 189). `group_add` gibt dem Prozess die Gruppe `plugdev`, der die udev-Regel den Drucker gibt: 46 unter Debian, sonst zeigt `getent group plugdev` die Nummer. Danach `docker compose up -d`. Die udev-Regel und die Einstellungen in der App stehen in Abschnitt 14.3.

**Ohne Docker** läuft Stowly nur aus dem geklonten Repository, eingerichtet wie im [README](../README.md) beschrieben. Dort lauscht es an `127.0.0.1` auf Port 8010, ohne HTTPS, mit den Daten in `data/` im Repository. Für den Betrieb im Heimnetz braucht es `--host`, `--https-port` und `--data-dir`, etwa `python -m stowly --host 0.0.0.0 --https-port 8443 --data-dir <Ordner>`.

## 13. Content-Security-Policy

Jede Antwort der Web-App trägt eine Content-Security-Policy (Kopfzeile `Content-Security-Policy`). Sie verbietet Inline-Skripte und fremde Quellen und schränkt so ein, was eingeschleuster Code im Browser tun könnte. Die Schnittstelle (`/api`) und der Druckdienst (`/print`) liefern keine Seiten und tragen keine; einzig die Produktbilder unter `/api/images` kommen seit 0.4.0 mit `default-src 'none'; sandbox`, damit der Browser sie nur als Bild nimmt.

| `STOWLY_CSP` | Wirkung |
|---|---|
| nicht gesetzt oder leer | die Vorgabe unten |
| `off` | keine Policy |
| etwas anderes | genau dieser Wert ersetzt die Vorgabe |

In der Compose-Datei steht ein eigener Wert als ganze Zeile in doppelten Anführungszeichen, denn die Policy enthält `: ` und `;`, etwa `- "STOWLY_CSP=default-src 'self'; img-src 'self' blob: data:"`. In DSM kommt der Wert ohne Anführungszeichen unter „Umgebung“ des Containers (vorher in der App „Jetzt sichern“ und unter Registrierung `latest` neu laden, Abschnitt 19).

Die Vorgabe ist vorsichtig gewählt, damit nichts bricht:

```
default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline';
img-src 'self' blob: data:; font-src 'self' data:; connect-src 'self' http: https:;
media-src 'self' blob: data:; worker-src 'self' blob:; manifest-src 'self'; object-src 'none';
base-uri 'self'; form-action 'self'; frame-ancestors 'none'
```

- `script-src`: nur Dateien der App (es gibt kein Inline-Skript), dazu `'wasm-unsafe-eval'` für die Barcode-Erkennung per WebAssembly. Safari vor Version 16 (iOS 15 und älter) kennt diese Angabe nicht und verweigert dann das WebAssembly; dort fällt die Erkennung aus. Abhilfe für solche Geräte: `'unsafe-eval'` zusätzlich in `script-src` oder `STOWLY_CSP=off`.
- `style-src 'unsafe-inline'`: Die App setzt Stil-Attribute.
- `img-src blob: data:`: die Vorschau der Etiketten und eingebettete Bilder; Produktbilder kommen von `/api/images`.
- `connect-src http: https:`: Der Direktdruck spricht frei eingetragene Adressen im Heimnetz an (`https://10.71.83.1:8443`, `http://10.71.83.1:8080`). Enger geht es nur mit den eigenen Adressen, etwa `connect-src 'self' https://10.71.83.1:8443 http://10.71.83.1:8080`.
- `worker-src`: der Worker der Barcode-Erkennung und der Service Worker, beide aus eigener Datei.
- `frame-ancestors 'none'`: Keine fremde Seite darf Stowly einbetten.

Der Reverse Proxy sollte keine eigene Policy dazusetzen: Zwei Policies gelten beide, und was eine verbietet, bleibt verboten. Ob die Policy ankommt: `curl -sI https://stowly.home/ | grep -i content-security-policy`. Verstöße meldet der Browser in seiner Konsole („Content Security Policy …"); Prüfschritte in Prüfliste H.

## 14. Drucker

Stowly druckt an zwei Stellen mit derselben Schnittstelle (`docs/etiketten.md`): im Server unter `/print` für Drucker im Heimnetz und auf dem Raspberry Pi im Keller, den die Handys direkt ansprechen. Drucker werden in der App unter Einstellungen → Drucker angelegt. Ein Drucker „am Server" wirkt sofort, ohne Neustart.

Der Druckdienst des Servers legt seine Daten im Volume ab (`/data/print/`): einen Auftragsspeicher (`jobs.sqlite3`) mit der `boot_id`, damit ein Neustart nichts doppelt druckt, und die Bilder des Bild-Treibers. Nach einem Neustart laufen wartende Etiketten weiter; eines, das gerade druckte, gilt als „unklar", und die App fragt, ob es herauskam. Nichts wird von selbst ein zweites Mal gedruckt.

### 14.1 Bild-Treiber zum Ausprobieren

Ohne Drucker: In der App einen Drucker „am Server" mit dem Treiber „Bild (PNG)" anlegen und als Standarddrucker wählen. Jedes Etikett wird dann als PNG geschrieben (`/data/print/images/<Kennung>.png`) und lässt sich in der App unter „Etikett ansehen" anzeigen. Aufgehoben werden die Bilder höchstens 30 Tage und höchstens die letzten 1000.

Für Tests lässt sich der Treiber stören: `docker compose exec stowly sh -c 'echo hang > /data/print/images/simulate.txt'` (auch `fail`, `fail:cover_open`, `abort`); entfernen mit `docker compose exec stowly rm /data/print/images/simulate.txt`.

### 14.2 Netzwerkdrucker (empfohlen)

Ein Brother QL-820NWBc (oder QL-810W) im Heimnetz, mit fester Adresse (Reservierung im Router). In der App: Treiber „Brother QL", Modell `QL-820NWB`, Adresse `tcp://192.168.1.60:9100`, Rolle `62`.

- Der Treiber „Brother QL“ braucht die Brother-Bibliothek, und die gibt es nur in einem selbst gebauten Image (Abschnitte 12 und 14.5). Mit dem fertigen Image meldet der Drucker `config`.
- Der Container erreicht Rechner im Heimnetz von selbst; Port 9100 des Druckers muss offen sein.
- Über das Netz kann der Treiber nur senden: Ein Etikett endet als „gesendet" statt „gedruckt", und „Etiketten leer" zeigt der Drucker selbst, nicht Stowly.

### 14.3 Drucker am USB des Servers

Möglich, aber nicht empfohlen: Ein Container bekommt keine Hotplug-Ereignisse; nach dem Aus- und Einschalten des Druckers kann ein Neustart des Containers nötig sein. Es braucht ein selbst gebautes Image und einige Zeilen in der Compose-Datei (Abschnitt 12), dazu einmal auf dem Rechner eine udev-Regel, damit die Gruppe `plugdev` den Drucker öffnen darf:

```
echo 'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="04f9", MODE="0660", GROUP="plugdev"' \
  | sudo tee /etc/udev/rules.d/99-stowly-brother.rules
sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=usb
```

Danach den Drucker neu einstecken. In der App: Treiber „Brother QL", Modell `QL-800`, Adresse `usb://04f9:209b` (Produktnummer aus `lsusb`). Am USB bestätigt der Drucker den Druck („gedruckt") und meldet „Etiketten leer" vorab. Beim QL-800 muss der Editor-Lite-Modus aus sein.

### 14.4 Raspberry Pi im Keller

Seit 0.3.0 koppelt man den Pi mit einem Befehl, den die App zeigt: im Einrichtungsassistenten (Abschnitt 19.2) oder unter Drucker → „Raspberry Pi koppeln". Der Pi lädt alles von Stowly, bekommt ein Zertifikat der CA von Stowly (Abschnitt 20), und der Drucker erscheint von selbst in der App. Für den Befehl muss Port 8010 im Heimnetz erreichbar sein. Eigene Anleitung samt Prüfliste und dem Weg von Hand: [`../pi/README.md`](../pi/README.md).

**Eigenes WLAN des Pi einrichten** (seit 0.9.0): Steht der Pi dort, wo das Heim-WLAN nicht hinreicht, macht er sein eigenes. Eingerichtet wird es in der App, ohne Terminal: auf der Karte des Druckers „Verbindung prüfen“, dann „WLAN des Pi …“, Name und Passwort vergeben oder den Vorschlag nehmen und „Einrichten“. Danach zeigt Stowly beides einmal mit QR-Code für die anderen Handys; notieren, denn später zeigt es das Passwort nicht mehr. Ändern und Entfernen gehen im selben Dialog.

- **Voraussetzung:** Der Pi ist nach dem Update auf 0.9.0 einmal neu gekoppelt (nur so bekommt er den neuen Druckdienst), er ist im Heim-WLAN, und das Gerät erreicht ihn über https. Das Passwort geht nur über HTTPS direkt an den Pi; über http schickt die App es nie, und der Server bekommt es nicht zu sehen.
- **Passwort vergessen:** Ein Handy, das schon verbunden war, zeigt es in seinen WLAN-Einstellungen. Sonst die SD-Karte in einen PC stecken und auf der Boot-Partition eine leere Datei `stowly-heim-wlan` anlegen (mit oder ohne `.txt`), dann den Pi dort einschalten, wo das Heim-WLAN hinreicht: Er verbindet sich damit und löscht die Datei. Dort lässt sich ein neues Passwort setzen. Die Datei wirkt erst mit dem Druckdienst ab 0.9.0 und nicht bei einem eigenen WLAN aus 0.7.x, das noch nicht übernommen ist.
- `access-point.sh` geht weiter und bleibt der Weg ohne App ([`../pi/README.md`](../pi/README.md), Abschnitt 6).

**WLAN des Pi umschalten** (seit 0.8.0): Hat der Pi ein eigenes WLAN, schaltet ihn die App um: auf der Karte des Druckers „Verbindung prüfen“, dann „WLAN des Pi …“ und „Heim-WLAN“ oder „Eigenes WLAN“, im eigenen WLAN dazu die „Reichweite“. Danach erreicht ihn nur ein Gerät im gewählten WLAN; bei fester Adresse im Heim-WLAN hat er im eigenen dieselbe. Kommt das eigene WLAN nicht hoch, kehrt der Pi von selbst ins Heim-WLAN zurück. Ein eigenes WLAN aus 0.7.x übernimmt `install.sh` beim Aktualisieren; hängt der Pi dabei über eine andere Schnittstelle im Heimnetz (meist ein Netzwerkkabel), bleibt es bei `10.71.83.1`; scheitert die Übernahme, läuft das alte eigene WLAN weiter, nur ohne Umschalten aus der App, bis `access-point.sh` es einrichtet ([`../pi/README.md`](../pi/README.md), Abschnitt 6, „Aus 0.7.x“). Einrichten, Umschalten von Hand, Reichweite und Fehlersuche: [`../pi/README.md`](../pi/README.md), Abschnitt 6 und „Reichweite“. Das eigene WLAN läuft auf einem Pi Zero W; das Einrichten aus der App und die Reichweite sind am Gerät noch nicht geprüft.

**Wer den Drucker zuletzt gesehen hat** (seit 0.9.0): Im Keller erreicht den Pi oft nur ein Handy. Es bringt mit, was es dort gesehen hat, und sobald seine App den Server wieder erreicht, zeigt die Karte des Druckers auf allen Geräten „Zuletzt gesehen … durch „<Gerät>““ mit Zustand, Rolle, Temperatur, SD-Karte und Speicher von diesem Moment. Dafür muss niemand drucken oder „Verbindung prüfen“ tippen: Solange Stowly offen ist, sieht die App von selbst nach dem Drucker, beim Öffnen, beim Wechsel des WLANs und alle 5 Minuten. Den Namen des Geräts ändert man unter Einstellungen → „Geräte“. Ist der Stand älter als einen Tag, steht das dabei.

### 14.5 Schriften und Brother-Bibliothek

- Die Etiketten werden mit DejaVu gesetzt. Die drei Schriftdateien liefert Stowly selbst mit (Paket `stowly_print`, Ordner `fonts`: DejaVu 2.37 samt Lizenztext `DejaVu-LICENSE.txt`); so sehen die Etiketten am Server und am Pi gleich aus. Das Image enthält sie zusätzlich als Systempaket `fonts-dejavu-core`, als Rückfall. Beim Start nennt der Druckdienst im Log, welche Schrift er nimmt („Schriften der Etiketten: regular: …/stowly_print/fonts/DejaVuSans.ttf, …“). Fehlt die Schrift an beiden Stellen, druckt Stowly mit einer Ersatzschrift ohne Umlaute („ü“ wird „ue“) und meldet das im Log. Die Lizenz von DejaVu erlaubt das Weitergeben, solange ihr Text dabei bleibt.
- Die Brother-Bibliothek `brother_ql_next` steht unter der GPL-3.0. Sie gehört nicht zum Quelltext von Stowly: Das Image lädt sie beim Bau auf Version und Prüfsumme festgelegt von PyPI nach (`print/requirements-brother.txt`; `packbits` gibt es nur als Quellpaket und wird mit dem setuptools aus der Sperrdatei gebaut, Abschnitt 9.1), und nur der Brother-Treiber lädt sie, erst beim Benutzen. Wer ein Image mit ihr an andere weitergibt, muss deren GPL-Bedingungen einhalten. Das fertige Image (Abschnitt 9.4) entsteht deshalb ohne sie (`--build-arg STOWLY_BROTHER=0`): Ein Brother-Drucker am Server meldet dort `config`, im Heimnetz wie am USB. Wer einen braucht, baut das Image selbst (Abschnitt 12); ohne Angabe ist die Bibliothek dabei. Der Raspberry Pi installiert sie für sich selbst.

### 14.6 Etiketten gestalten (seit 0.8.0)

Die Gestaltung unter Drucker → Abschnitt „Etiketten“ → „Etiketten gestalten“ gilt für alle Drucker des Haushalts. Seit 0.8.0 gibt es dort:

- **„Um 90° drehen“** unter „Länge in mm“: Der Inhalt des Etiketts dreht sich um 90°. Der Satz darunter sagt, wie es dann steht, mit Breite und Höhe.
- **„QR-Code“** mit „Lage“ (links, rechts oder übereinander) und dem Regler „Größe“ für die Kantenlänge in mm. Übereinander steht der QR-Code als eigene Zeile zwischen den Feldern und wandert mit deren Pfeilen.
- **„Schrift“** je Feld als Regler in mm, statt der Stufen bis 0.7.x.

Kleiner als die bisherige Stufe „klein“ wird der QR-Code absichtlich nicht (beim Packungs-Etikett etwa 10,7 mm, beim Zonen-Etikett 14,7 mm): Aus der Nähe, die ein kleinerer Code bräuchte, stellt die Hauptkamera nicht scharf. Was nicht passt, sagt die Vorschau; Packungs-ID, MHD und Einlagerdatum kürzt Stowly nie. Die Regeln stehen in [`etiketten.md`](etiketten.md), 3.1 und 3.2.

- **Gedrehte Etiketten druckt erst der Druckdienst 0.8.0.** Kennt Stowly nur einen älteren, melden die Karte des Druckers und der Editor „… kann noch keine gedrehten Etiketten.“ mit „Neu koppeln“; ist der Pi schon neuer, genügt einmal „Verbindung prüfen“. Bis dahin bleiben seine Etiketten ausstehend; falsch gedruckt wird nichts. Der Druckdienst im Server kommt mit dem Update von Stowly.
- **Ein Server vor 0.8.0** kennt Drehen, „übereinander“ und Größen in mm nicht und lehnt eine solche Gestaltung ab; die App sagt es.

## 15. Benachrichtigungen (Web-Push)

Stowly schickt selbst Benachrichtigungen an die Handys, über die Push-Dienste der Browser (Apple, Google, Mozilla, Microsoft), ohne fremden Dienst dazwischen: einmal am Tag eine Nachricht „nur Neues" (15.1), je neuer Version eine (Abschnitt 9), seit 0.9.0 nach dem täglichen Abruf der Rückrufe eine über neue Treffer (Abschnitt 25), dazu auf Wunsch eine Testnachricht.

**Einrichten:** in der App unter Einstellungen → „Einrichtung und Zugang“ den Kontakt für Push eintragen, im Assistenten im Schritt „Benachrichtigungen“ (Abschnitt 19.2).

- Der Kontakt ist eine E-Mail-Adresse (Stowly setzt `mailto:` davor) oder eine `https://`-Adresse, unter der der Betreiber erreichbar ist. Die Push-Dienste bekommen ihn mit jeder Nachricht zu sehen; **Apple lehnt Nachrichten ohne gültigen Kontakt ab**. Ohne Kontakt ist Push aus, und der Server meldet der App „nicht eingerichtet".
- Den Schlüssel, mit dem der Server seine Nachrichten unterschreibt, legt er beim ersten Start selbst an und bewahrt ihn in der Datenbank auf (er kommt mit jeder Sicherung mit). Beim Zurückspielen in der App behält ein laufender Stowly seinen Schlüssel und die Abos (Abschnitt 8.3). Kommt der Schlüssel aus einer älteren Sicherung (Notweg, 8.4), melden sich die Geräte beim nächsten Start von selbst neu an.
- Der Container braucht dafür Zugang ins Internet (ausgehend, https). Angesprochen werden nur Adressen der bekannten Push-Dienste; ein Gerät kann den Server keine Anfragen ins Heimnetz schicken lassen.

**Auf den Handys:** unter „Einstellungen → Dieses Gerät" einschalten (der Browser fragt dabei um Erlaubnis), dann „Testnachricht senden".

- Benachrichtigungen gehen nur über die **HTTPS-Adresse** (Abschnitt 6).
- **iPhone:** erst ab iOS 16.4 und **nur in der installierten App** (Abschnitt 7, vom Home-Bildschirm geöffnet). In Safari selbst erklärt die App das, statt einen Knopf zu zeigen.
- **Android:** in Chrome auch ohne Installation.
- Wird ein Gerät abgemeldet oder unter „Geräte" gesperrt, endet auch sein Abo.

### 15.1 Die Tagesnachricht

Einmal am Tag schickt Stowly allen Geräten mit Benachrichtigungen eine Nachricht, **aber nur, wenn seit der letzten Nachricht etwas neu bald fällig oder abgelaufen ist**, etwa „Neu bald fällig: Joghurt (16.11.). Insgesamt 3 bald, 1 abgelaufen." Tippen öffnet die Warnungen.

- **Uhrzeit:** Die stellt jeder in der App ein (Einstellungen, Vorgabe 17:00). Sie gilt für den ganzen Haushalt und in der Zeitzone des Servers (`STOWLY_TIMEZONE`, Abschnitt 16), nicht in der des Handys; weicht die ab, nennt die App die Zeitzone des Servers dazu.
- **Nachholen:** War der Server zur Uhrzeit aus, kommt die Nachricht nach dem Start, aber **nur bis 21 Uhr** (bei einer Uhrzeit ab 21 Uhr: höchstens eine Stunde später, bis Mitternacht). Danach fällt sie für diesen Tag aus; die nächste deckt alles ab, was seither neu ist.
- **Neu** ist eine Packung, die seit der letzten Nachricht in „bald" oder „abgelaufen" kam, auch eine frisch eingelagerte, die schon so weit ist, und eine, die ein Gerät erst jetzt abgeglichen hat. Je Packung kommen höchstens zwei Nachrichten: einmal „bald", einmal „abgelaufen".
- Ändert jemand die Uhrzeit, nachdem die Nachricht heute schon kam, kommt heute keine zweite.
- Ein Handy ohne Netz bekommt nach dem Funkloch nur die neueste Nachricht; älter als einen Tag wird keine.
- **Zustand** in der App unter „Einstellungen": letzter Lauf, letzte verschickte Nachricht und ein Fehler, wenn sie kein einziges Gerät erreicht hat. Im Log steht je Lauf eine Zeile („Tagesnachricht: …").

## 16. Zeitzone

„Heute" (für das MHD in Sensor und Tagesnachricht, die Monate der Statistik, die Dateinamen der Sicherungen) und alle Uhrzeiten (die der Sicherung und die der Tagesnachricht, beide in den Einstellungen der App) gelten in `STOWLY_TIMEZONE`, Vorgabe `Europe/Berlin`. Erlaubt ist jeder IANA-Name, genau so geschrieben (`Europe/Vienna`, `UTC`); ein unbekannter Name beendet den Start mit einem Konfigurationsfehler. Die Zeitzonendaten bringt Stowly selbst mit; andere Einstellungen der Zeitzone des Rechners oder Containers spielen dafür keine Rolle. Gespeicherte Zeitpunkte sind immer UTC; die App zeigt sie in der Zeitzone des Handys und nennt die Zeitzone des Servers dazu, wenn sie abweicht.

Sommer- und Winterzeit brauchen nichts: Fällt die Uhrzeit einer Aufgabe in die Lücke beim Umstellen auf Sommerzeit (etwa 02:30), läuft sie mit dem Sprung um 03:00; gibt es sie beim Umstellen auf Winterzeit zweimal, läuft sie beim ersten Mal.

## 17. Einkaufsliste nach Bring! über Home Assistant

Die Einkaufsliste von Stowly erscheint über eine To-do-Liste von Home Assistant (HA) in Bring!, und was in Bring! abgehakt oder gelöscht wird, ist in Stowly erledigt. Stowly kennt dafür nur einen Token von HA, nie Zugangsdaten für Bring!. Ohne HA funktioniert die Einkaufsliste genauso, nur ohne Bring!. Ist die Einkaufsliste unter „Funktionen“ ausgeschaltet (seit 0.8.0, Abschnitt 22), ruht auch der Abgleich: Bring! bekommt nichts, bis sie wieder an ist.

### 17.1 Was Stowly tut

| In Stowly | In Bring! |
|---|---|
| ein Eintrag, seit zwei Minuten offen, mit Namen | ein Artikel mit dem Namen und der Menge als Spezifikation, etwa „fehlt 2 · Stowly", „3× · Stowly" oder nur „Stowly" |
| die Menge ändert sich („fehlt 2" → „fehlt 1") | die Spezifikation wird nachgeführt |
| abgehakt, gelöscht oder durch Einlagern erledigt | abgehakt: Der Artikel wandert zu „zuletzt gekauft" |
| ein automatischer Eintrag verschwindet, weil der Bestand reicht | Der Artikel wird entfernt, nicht abgehakt: So steht nichts als „gekauft" da, was niemand gekauft hat. |
| umbenannt | nichts |

| In Bring! | In Stowly |
|---|---|
| Artikel abgehakt | Die Einträge dazu sind erledigt (eingekauft); ein automatischer Eintrag kommt erst nach dem nächsten Einlagern wieder. |
| Artikel gelöscht | ebenso, sobald er zweimal nacheinander fehlt (etwa vier Minuten) |
| eigener neuer Artikel | nichts: Was ihr selbst in Bring! eintragt, übernimmt Stowly nicht. |

- **Zwei Minuten** wartet ein Eintrag, bevor er nach Bring! geht: Zeit für Rückgängig und Tippfehler. Ein Platzhalter ohne Namen (der Barcode wartet noch auf Open Food Facts) geht erst, wenn er einen Namen hat.
- **Takt:** Stowly gleicht alle zwei Minuten ab, dazu wenige Sekunden nach jeder Änderung an der Einkaufsliste. Bring! selbst aktualisiert sich in HA etwa alle 90 Sekunden: Ein Haken in der App von Bring! kommt nach einigen Minuten in Stowly an.
- **Ein Artikel je Name:** Namen gelten als gleich, wenn sie sich nur in Groß- und Kleinschreibung und Leerzeichen unterscheiden. Mehrere Einträge desselben Namens teilen sich einen Artikel; die Spezifikation kommt vom ältesten.
- **Eure Artikel bleiben unberührt:** Steht ein Artikel desselben Namens schon in Bring!, legt Stowly keinen zweiten an, ändert ihn nicht und hakt ihn nie ab. Hakt ihn jemand ab, gilt der Eintrag in Stowly als eingekauft. Das gilt auch für einen Artikel, den Stowly angelegt und abgehakt hat und den danach jemand aus „zuletzt gekauft" zurückholt: Von da an gehört er euch.
- **Wieder geöffnet:** Ein Eintrag, dessen Artikel in Bring! schon abgehakt ist, geht neu nach Bring!.

### 17.2 Einrichten

Seit 0.4.0 geht das in der App, ohne Neustart. In HA:

1. Die Integration **Bring!** einrichten (Einstellungen → Geräte & Dienste → Integration hinzufügen → Bring!). Jede Liste von Bring! erscheint als To-do-Liste, etwa `todo.zuhause` (Bring! nennt seine erste Liste „Zuhause"). Nicht verwechseln mit der eingebauten Einkaufsliste von HA, die bei deutscher Sprache `todo.einkaufsliste` heißt.
2. Einen **eigenen HA-Benutzer** für Stowly anlegen (Einstellungen → Personen → Benutzer). Administratorrechte sollte er nicht brauchen (Prüfliste J1). So lässt sich der Zugang später einzeln sperren, und im Verlauf von HA steht, was Stowly geändert hat.
3. Als dieser Benutzer anmelden, dann Profil → Sicherheit → **Langlebige Zugangs-Token** → Token erstellen (Name „Stowly"). HA zeigt den Token nur einmal.

In Stowly unter Einstellungen → „Home Assistant und Bring!" → „Verbindung", im Assistenten im Schritt „Home Assistant":

4. **Adresse von Home Assistant** eintragen, etwa `http://192.168.1.20:8123`, und den Token unter **Zugangs-Token** einfügen.
   - Die Adresse ist die IP von HA oder ein Name aus dem eigenen DNS (Pi-hole); Namen auf `.local` lösen im Container nicht auf. http oder https, ohne Pfad, Abfrage und Benutzerangabe; ein `/` am Ende fällt weg. Läuft HA per https mit eigenem Zertifikat: 17.4.
   - Nicht erlaubt sind Link-local-, Multicast- und unbestimmte Adressen (etwa `169.254.…` oder `0.0.0.0`) und IP-Adressen in ungewohnter Schreibweise („Eine IP-Adresse bitte in der üblichen Schreibweise, etwa 192.168.1.20."). Diese Regeln gelten für die eingetragene Adresse; einen Namen löst Stowly dafür nicht auf.
5. **Verbindung prüfen:** Stowly fragt HA, höchstens 12 Sekunden lang, und speichert dabei nichts. Unter **Liste in Home Assistant** stehen danach die To-do-Listen von HA mit der Zahl ihrer offenen Einträge, etwa „Zuhause (3 offen)". Die mit Bring! verbundene wählen; „Von Hand eingeben …" nimmt die Kennung direkt (`todo.…`).
6. **Speichern.** Kurz danach steht unter „Bring! über Home Assistant" „verbunden", im Log „Home Assistant: Abgleich mit todo.zuhause läuft."

Was „Verbindung prüfen" sagen kann:

| Meldung | Bedeutung |
|---|---|
| „Verbindung zu Home Assistant steht; 3 To-do-Listen gefunden." | Adresse und Token stimmen. Folgt „Die Liste todo.… gibt es dort nicht.", stimmt die gespeicherte Liste nicht. |
| „Home Assistant antwortet. Bitte einen langlebigen Zugangs-Token eintragen …" | Die Adresse stimmt, der Token fehlt. |
| „Home Assistant lehnt den Token ab." | Der Token ist falsch oder in HA gelöscht. |
| „Unter dieser Adresse antwortet kein Home Assistant." | anderer Dienst oder falscher Port |
| „Home Assistant ist nicht erreichbar." | Adresse, Netz, Firewall oder HA aus; beim Zertifikat „… Zertifikat nicht vertraut, siehe STOWLY_HA_CA." (17.4) |
| „Die Adresse leitet weiter (301); Stowly folgt dem nicht. …" | etwa http statt https oder ein anderer Port: die Adresse eintragen, unter der HA selbst antwortet |
| „Gerade erst geprüft. Bitte ein paar Sekunden warten." | höchstens eine Prüfung zugleich und eine in 3 Sekunden |

**Der Token** liegt außerhalb der Datenbank, in `/data/secrets` (Abschnitt 10), und gilt nur für die Adresse, für die er eingetragen wurde. Eine neue Adresse braucht ihn deshalb noch einmal („Für eine neue Adresse braucht es den Token noch einmal."); so lässt er sich nicht an einen anderen Rechner umleiten. Er steht nie in der Datenbank, einer Sicherung, dem Log oder einer Antwort an die App; die App zeigt nur, wann er gespeichert wurde, und bietet **Ersetzen** an. Fehlermeldungen nennen den Status und den Pfad des Aufrufs, nie den Token. Nach dem Zurückspielen auf einem neuen Rechner oder einem Umzug ohne Datenordner fehlt er, und die App sagt es: „Der Token für Home Assistant fehlt (steht in keiner Sicherung); bitte neu eintragen." (20.4).

**Verbindung entfernen** vergisst Adresse, Token und Liste. Die Einkaufsliste in Stowly bleibt; in Bring! erscheint nichts Neues mehr.

Eine eigene Zertifizierungsstelle für HA gibt es nur über die Variable `STOWLY_HA_CA` (17.4).

### 17.3 Was der Zustand in der App sagt

Die Meldungen schreibt der Server; die App zeigt sie mit dem Zeitpunkt des letzten Erfolgs und des Fehlers.

| Zustand | In der App | Meldung | Was tun |
|---|---|---|---|
| `ok` | verbunden | – (der letzte Abgleich ist gelungen) | – |
| `pending` | eingerichtet | – (seit dem Start oder der letzten Änderung noch kein Abgleich) | einen Moment warten |
| `unauthorized` | Token abgelehnt | „Home Assistant lehnt den Token ab." | neuen Token anlegen (17.2, Schritt 3), unter „Zugangs-Token" → „Ersetzen" eintragen |
| `not_found` | Liste fehlt | „Die Liste todo.… gibt es in Home Assistant nicht." | „Verbindung prüfen" und eine Liste wählen (17.2, Schritt 5) |
| `unavailable` | Liste nicht verfügbar | „Die Liste ist in Home Assistant gerade nicht verfügbar." (etwa beim Neustart von HA oder wenn Bring! nicht antwortet) | nichts; es geht von selbst weiter |
| `unreachable` | nicht erreichbar | „Home Assistant ist nicht erreichbar." (Netz, Zeitüberschreitung nach 10 Sekunden), beim Zertifikat „… Zertifikat nicht vertraut, siehe STOWLY_HA_CA." | Adresse, Firewall, 17.4 |
| `error` | Fehler | „Home Assistant antwortet mit 500.", „… antwortet unerwartet." oder „Die Antwort von Home Assistant ist zu groß (mehr als 8 MiB)." | Log von HA |
| `off` | aus | – (nicht eingerichtet) | 17.2 |

Ist nur ein Teil eingerichtet, nennt die App, was fehlt, etwa „Für Home Assistant fehlt noch die To-do-Liste." oder „Der Token für Home Assistant fehlt (steht in keiner Sicherung); bitte neu eintragen." Außerdem nennt die App die Zahl der offenen Einträge, die gerade in Bring! stehen. Solange etwas nicht geht, bleibt die Einkaufsliste in Stowly vollständig; der nächste Versuch kommt nach zwei Minuten. Ins Log schreibt Stowly nur einen Wechsel des Zustands, nicht jeden gescheiterten Versuch.

### 17.4 Eigene Zertifizierungsstelle

Läuft HA im Heimnetz per http, entfällt dieser Schritt. Läuft HA per https mit einem Zertifikat der eigenen Zertifizierungsstelle, muss Stowly ihr vertrauen. Das geht nur über die Variable `STOWLY_HA_CA`, auch wenn Adresse, Token und Liste aus der App kommen. Die Zertifizierungsstelle liegt dafür im Datenordner:

1. Die Zertifizierungsstelle (das Wurzelzertifikat im Format PEM, nicht den Schlüssel) als `ha-ca.pem` in den Datenordner legen, im Container `/data/ha-ca.pem`. Mit Docker Compose: `docker cp ha-ca.pem stowly:/data/ha-ca.pem`; per Mausklick in DSM mit der File Station in den Ordner, der unter `/data` eingebunden ist (etwa `docker/stowly`). Der Benutzer des Containers (10001) muss die Datei lesen dürfen (`chmod 644 ha-ca.pem` vor dem Kopieren).
2. `STOWLY_HA_CA=/data/ha-ca.pem` unter `environment` in die Compose-Datei schreiben (`- STOWLY_HA_CA=/data/ha-ca.pem`), dann `docker compose up -d`. In DSM: erst in der App „Jetzt sichern“ und unter Registrierung `latest` neu laden (Abschnitt 19), dann Container anhalten, unter „Umgebung“ dieselbe Variable mit dem Wert `/data/ha-ca.pem` hinzufügen, wieder starten.

Als Adresse von HA (in der App) gilt der Name, auf den das Zertifikat ausgestellt ist, etwa `https://ha.example:8123`. Lässt sich die Datei nicht lesen oder ist sie kein PEM, beendet der Server den Start mit einem Konfigurationsfehler. Stowly vertraut dann dieser Zertifizierungsstelle, zusätzlich zu denen des Systems, im Abgleich und bei „Verbindung prüfen". Gelesen wird die Datei beim Start; eine ersetzte gilt nach einem Neustart des Containers. Allein gesetzt ist `STOWLY_HA_CA` keine halbe Einrichtung: Die Verbindung lässt sich trotzdem in der App eintragen.

### 17.5 Neustart von HA und andere Ausfälle

- **HA startet neu:** Erst ist HA nicht erreichbar, dann meldet es die Liste eine Weile als `unavailable`. In beiden Fällen schreibt Stowly nichts und zählt kein Fehlen; der Zustand in der App sagt es.
- **Kurz eine leere Liste:** Als in Bring! gelöscht gilt ein Artikel erst, wenn er **zweimal nacheinander** fehlt, während HA und die Liste erreichbar sind. Ein Neustart, der die Liste einen Abgleich lang leer zeigt, leert so nicht die Liste von Stowly.
- **Fehlen zählt nur bei Artikeln, die schon einmal in der Liste standen.** Ändert HA oder Bring! beim Anlegen den Namen (etwa gekürzt), sieht Stowly den Artikel nie: Er gilt dann nie als gelöscht oder abgehakt, und nach zehn Minuten steht einmal eine Warnung im Log („… steht zehn Minuten nach dem Anlegen noch nicht in der Liste").
- **Ohne Antwort von HA auf das Anlegen** (Zeitüberschreitung) gilt der Artikel als angelegt: lieber so als ein zweiter Artikel desselben Namens.
- **Die Liste wechseln** hakt seit 0.4.0 nichts mehr ab. Stowly merkt sich, zu welcher Liste seine gespiegelten Artikel gehören. Liest es zum ersten Mal erfolgreich eine andere Liste, vergisst es die Artikel der alten und löst die Bindungen der Einkaufsliste, in einem Schritt; die offenen Einträge gehen danach neu in die neue Liste. **In der alten Liste bleiben sie stehen:** dort von Hand löschen. Stehen gerade Einträge in Bring!, fragt die App vor dem Speichern nach („Liste wechseln?"). Im Log steht „Home Assistant: Liste gewechselt (todo.neu statt todo.alt): … Nichts wird abgehakt."
- **Nach dem Zurückspielen** kommt mit der Sicherung auch, zu welcher Liste ihre Artikel gehören (8.3). Eine Sicherung aus 0.3.x weiß das nicht: Dann vergisst Stowly diese Artikel wie bei einem Wechsel, ohne etwas abzuhaken. Stehen sie noch offen in Bring!, bindet Stowly die Einträge an sie, statt zweite anzulegen; diese Artikel behandelt es dann wie eure eigenen (17.1).

## 18. Sensor für Home Assistant

HA liest über seine `rest`-Integration eine Zusammenfassung: Zustand des Sensors ist die Zahl der Packungen, die bald ablaufen (heute eingeschlossen); dazu abgelaufene, alle, das nächste ablaufende Produkt, die Länge der Einkaufsliste, kurze Listen und ein fertiger Satz zum Vorlesen wie „Heute laufen 2 Packungen ab: Joghurt. 1 Packung ist abgelaufen. Auf der Einkaufsliste stehen 4 Einträge." „Heute" ist der Tag in `STOWLY_TIMEZONE`. Der Endpunkt `/api/ha/summary` liest nur und hat einen eigenen Token, der nirgends sonst gilt; ein Geräte-Token gilt dort nicht. Ansagen und Lichter baut ihr in HA als Automation; Stowly schickt keinen Webhook. Ist die Einkaufsliste unter „Funktionen“ ausgeschaltet (seit 0.8.0, Abschnitt 22), meldet der Sensor sie leer: `shopping` ist 0, und der Satz nennt sie nicht. Wer mehr lesen will, etwa für Homepage oder einen Kalender, nimmt einen eigenen Zugang (Abschnitt 23).

### 18.1 Token

In der App unter Einstellungen → „Home Assistant und Bring!" → „Sensor", im Assistenten im Schritt „Home Assistant": **Sensor-Token erzeugen**. Stowly erzeugt einen Token aus 64 Hex-Zeichen und zeigt gleich das YAML für HA mit diesem Token zum Kopieren (18.2). Später:

- **YAML zeigen:** dasselbe noch einmal, mit dem gespeicherten Token.
- **Neu erzeugen:** Der bisherige gilt dann nicht mehr; HA braucht den neuen in der `secrets.yaml`.
- **Entfernen:** Danach liest HA keine Zusammenfassung mehr, Stowly antwortet mit 503.

Jede Änderung gilt sofort, ohne Neustart. Der Sensor-Token liegt wie der Token für HA in `/data/secrets`, in keiner Sicherung. Nach dem Zurückspielen auf einem neuen Rechner oder einem Umzug ohne Datenordner fehlt er, und die App sagt es: „Der Sensor-Token fehlt (steht in keiner Sicherung); bitte neu erzeugen."

Probe, ohne HA (`-k` nur bei eigener Zertifizierungsstelle, die der Rechner nicht kennt):

```
curl -s -H "Authorization: Bearer …" https://stowly.example/api/ha/summary
```

zeigt JSON mit `"state"` und `"message"`. Ohne Token antwortet Stowly mit 401. Gibt es in der App keinen Sensor-Token, antwortet es mit 503 und einem Satz, der auf die App verweist („Der Sensor ist auf diesem Server nicht eingerichtet …“).

### 18.2 In Home Assistant

**Aus der App:** Nach „Sensor-Token erzeugen" oder „YAML zeigen" (18.1) stehen beide Dateien fertig zum Kopieren da, der erste Block für die `secrets.yaml`, der zweite für die `configuration.yaml`. Darin stehen die Adresse, unter der die App gerade offen ist, der Token, der Sensor mit den Vorlagen-Sensoren von unten und der Bestand aus 18.4 samt `recorder:`. Die App deshalb über ihre HTTPS-Adresse öffnen; über http weist sie darauf hin. Läuft Stowly mit seiner eigenen Zertifizierungsstelle, die HA nicht kennt, steht `verify_ssl: false` mit einem Kommentar dabei (18.3). Danach HA neu starten.

**Von Hand:** den Token mit `Bearer ` davor in die `secrets.yaml` von HA:

```yaml
# secrets.yaml
stowly_summary_auth: "Bearer …"
```

In die `configuration.yaml` (die Adresse ist die HTTPS-Adresse von Stowly, Abschnitt 4 oder 5):

```yaml
# configuration.yaml
rest:
  - resource: https://stowly.example/api/ha/summary
    headers:
      Authorization: !secret stowly_summary_auth
    scan_interval: 300
    timeout: 10
    sensor:
      - name: Stowly
        unique_id: stowly_summary
        value_template: "{{ value_json.state }}"
        unit_of_measurement: Packungen
        json_attributes:
          - today
          - expired
          - recalled
          - total
          - next
          - shopping
          - soon_list
          - expired_list
          - shopping_list
          - message

template:
  - sensor:
      - name: Stowly abgelaufen
        unique_id: stowly_expired
        state: "{{ state_attr('sensor.stowly', 'expired') | int(0) }}"
        unit_of_measurement: Packungen
      - name: Stowly Einkaufsliste
        unique_id: stowly_shopping
        state: "{{ state_attr('sensor.stowly', 'shopping') | int(0) }}"
        unit_of_measurement: Einträge
      - name: Stowly Ansage
        unique_id: stowly_message
        state: "{{ state_attr('sensor.stowly', 'message') }}"
```

Seit 0.9.0 nennt die Zusammenfassung dazu `recalled`: Packungen, zu denen ein Rückruf passt (Abschnitt 25). Wer das YAML schon vor 0.9.0 übernommen hat, ergänzt dafür `- recalled` unter `json_attributes`.

Danach HA neu starten (oder unter Entwicklerwerkzeuge „REST-Entitäten neu laden"). Der Sensor `sensor.stowly` aktualisiert sich alle fünf Minuten. Der Satz hat höchstens 255 Zeichen, die Listen höchstens fünf Einträge mit je höchstens 40 Zeichen: So passen auch die Vorlagen-Sensoren in die Grenze von HA für den Zustand einer Entität.

Beispiel-Ansage am Morgen, als Automation mit Zeit-Auslöser (`tts.home_assistant_cloud` und `media_player.kueche` durch die eigenen ersetzen):

```yaml
automation:
  - alias: Stowly am Morgen
    triggers:
      - trigger: time
        at: "07:30:00"
    conditions:
      - condition: template
        value_template: >-
          {{ states('sensor.stowly') | int(0) > 0 or state_attr('sensor.stowly', 'expired') | int(0) > 0 }}
    actions:
      - action: tts.speak
        target:
          entity_id: tts.home_assistant_cloud
        data:
          media_player_entity_id: media_player.kueche
          message: "{{ state_attr('sensor.stowly', 'message') }}"
```

### 18.3 Zertifikat: HA muss Stowly vertrauen

Die `rest`-Integration kennt nur `verify_ssl: true` (Vorgabe) oder `false`, keine eigene Zertifizierungsstelle. Je nach Aufbau:

- **Stowly mit öffentlich gültigem Zertifikat** (Tailscale, Abschnitt 5, wenn HA im selben Tailnet ist): nichts zu tun.
- **HA im Container, eigene Zertifizierungsstelle:** HA nimmt statt seiner eingebauten Liste die Datei aus der Umgebungsvariable `REQUESTS_CA_BUNDLE`. Diese Datei muss alle Zertifizierungsstellen enthalten, die HA braucht: die öffentliche Liste (etwa `/etc/ssl/certs/ca-certificates.crt` eines Debian-Rechners) und dahinter das eigene Wurzelzertifikat. Die Datei in den Container von HA einbinden und die Variable dort setzen. Ungeprüft; Prüfliste K6.
- **Sonst** (etwa Home Assistant OS): `verify_ssl: false` unter `resource` ergänzen. Die Verbindung bleibt verschlüsselt, das Zertifikat wird nicht geprüft; der Token des Sensors erlaubt nur, diese Zusammenfassung zu lesen.

Die andere Richtung, Stowly vertraut HA, steht in 17.4.

### 18.4 Liste aller Waren

Ein zweiter Sensor holt mit demselben Token die Liste aller Waren im Bestand, je Zone (`/api/ha/stock`, Inhalt in [`integrationen.md`](integrationen.md), 6.3). Sein Zustand ist die Zahl der Packungen; die Liste steht im Attribut `zones` und ist für eine Markdown-Karte gedacht.

Das YAML aus der App (18.2) enthält diesen Sensor und den Abschnitt `recorder:` schon. Von Hand in die `configuration.yaml`, unter den vorhandenen Abschnitt `rest:` aus 18.2 (die Adresse und `verify_ssl` wie dort):

```yaml
rest:
  - resource: https://stowly.example/api/ha/stock
    headers:
      Authorization: !secret stowly_summary_auth
    scan_interval: 300
    timeout: 10
    sensor:
      - name: Stowly Bestand
        unique_id: stowly_stock
        value_template: "{{ value_json.state }}"
        unit_of_measurement: Packungen
        json_attributes:
          - product_count
          - zones
          - truncated

recorder:
  exclude:
    entities:
      - sensor.stowly_bestand
```

Der Abschnitt `recorder:` nimmt den Sensor aus der Historie von HA. Ohne ihn warnt HA ab etwa 150 Einträgen, die Attribute seien größer als 16 KB, und speichert sie nicht. Steht `recorder:` schon in der Datei, kommt `exclude` dort hinein. Danach die Konfiguration prüfen und HA neu starten.

Die Karte: im Dashboard „Karte hinzufügen" → „Markdown", dann im Code-Editor:

```yaml
type: markdown
title: Bestand
content: |
  {%- set zones = state_attr('sensor.stowly_bestand', 'zones') or [] %}
  {%- for zone in zones %}
  ### {{ zone.name }} ({{ zone.count }})
  | Produkt | Anz. | MHD |
  |:--|--:|--:|
  {%- for p in zone.products %}
  | {{ p.name }} | {{ p.count }} | {% if p.state == 'expired' %}<font color="#d32f2f">{{ p.mhd }}</font>{% elif p.state == 'soon' %}<font color="#ef6c00">{{ p.mhd }}</font>{% else %}{{ p.mhd or '–' }}{% endif %} |
  {%- endfor %}

  {% else %}
  Nichts im Bestand.
  {%- endfor %}
  {%- if state_attr('sensor.stowly_bestand', 'truncated') %}

  *Die Liste ist gekürzt.*
  {%- endif %}
```

Je Zone eine Tabelle, darin nach MHD; abgelaufene Daten rot, bald fällige orange, ohne MHD ein Strich. Die Bindestriche in `{%-` sorgen dafür, dass die Zeilen einer Tabelle ohne Leerzeilen aufeinander folgen; sonst zerfällt die Tabelle. Wer statt nach Zonen lieber eine einzige Liste will, ändert nur die Vorlage: Die Daten enthalten alles.

## 19. Per Mausklick in DSM, mit dem Einrichtungsassistenten

Der einfachste Weg auf einer Synology: den Container in der Docker-Oberfläche anlegen, alles Weitere führt die App. Beschrieben für DSM 6.2 (Paket „Docker"); in DSM 7 heißt das Paket „Container Manager", die Schritte sind ähnlich.

**Vor jedem „Bearbeiten“ in DSM** (etwa für einen zweiten Ordner, 19.4) in der App „Jetzt sichern“ (wenn Stowly läuft) und unter **Registrierung** das Image `xbitwinsdkx/stowly` mit dem Tag `latest` neu laden. Ist `latest` neuer als die laufende Version, bringt das Bearbeiten womöglich gleich dieses Update mit, am Updater vorbei: ohne seine Kopie der Datenbank und ohne seinen Rückweg. Den Updater dann erneuern, sobald Einrichtung → Updates ihn als älter meldet (19.3). Der Updater lädt nur feste Versionen; das `latest` auf dem NAS bleibt deshalb auf dem Stand des letzten Downloads unter **Registrierung**. DSM legt den Container beim Bearbeiten womöglich aus diesem alten Image neu an. Kennt dieses Image die Datenbank noch nicht, startet Stowly nicht (Log: „Die Datenbank hat Schema-Version …“); sonst läuft still die ältere Version, und Einstellungen → „Aktualisierung“ nennt sie als „Installierte Version“. Die Daten bleiben in beiden Fällen unversehrt. Ein bloßer Neustart nimmt wieder dasselbe alte Image. Abhilfe: in der App „Jetzt sichern“ (wenn Stowly läuft) und unter **Registrierung** `latest` neu laden, dann den Container anhalten, **Bearbeiten** → **Übernehmen** und wieder starten. Notfalls den Container löschen (der Ordner mit den Daten bleibt) und wie in 19.1 aus dem eben neu geladenen `latest` neu anlegen, mit denselben Ordnern, Ports und Variablen aus Abschnitt 3 (vor dem Löschen unter **Details** ablesen). Der Updater findet den neuen Container von selbst.

### 19.1 Container anlegen

1. **Feste IP-Adresse:** Im Router dem NAS eine feste IP-Adresse geben, falls noch nicht geschehen. Zertifikat und Adresse der App hängen daran.
2. **Image laden:** Docker → **Registrierung** → nach `stowly` suchen → `xbitwinsdkx/stowly` markieren → **Download** → Tag `latest`.
3. **Starten:** Docker → **Image** → `xbitwinsdkx/stowly` markieren → **Starten**. Containername `stowly`, dann **Erweiterte Einstellungen**:
   - Reiter **Erweiterte Einstellungen:** Haken bei „Automatischen Neustart aktivieren".
   - Reiter **Volume:** **Ordner hinzufügen** → im Ordner `docker` mit **Ordner erstellen** einen Ordner `stowly` anlegen und auswählen → Mount-Pfad `/data`. Freiwillig, besser auf einem anderen Datenträger: ein zweiter Ordner mit Mount-Pfad `/backups` für die Sicherungen (19.4).
   - Reiter **Port-Einstellungen:** DSM zeigt zwei Zeilen; links „Lokaler Port" mit „Automatisch", rechts „Container-Port" mit 8010 bzw. 8443. **Nur links** etwas eintragen, rechts nichts ändern:

     | Lokaler Port (links) | Container-Port (rechts) |
     |---|---|
     | 8010 | 8010 |
     | 8443 | 8443 |

     Stowly hört im Container immer auf 8010 und 8443. Steht rechts eine andere Zahl, antwortet niemand; das ist die häufigste Falle dieser Oberfläche (die Spalten sehen gleich aus). Steht ein Port auf dem NAS schon anderweitig in Gebrauch (etwa 8443 beim Reverse Proxy von DSM), links einen anderen nehmen, etwa 8444; der Assistent fragt dann unter „Erweitert" danach.
   - Reiter **Umgebung:** Umgebungsvariablen braucht es keine. Ein neuer Container zeigt hier nur die Zeilen des Basis-Images (`PATH`, `LANG`, `GPG_KEY`, `PYTHON_VERSION`, `PYTHON_SHA256`). Wer eine der fünf Variablen aus Abschnitt 3 braucht, etwa `STOWLY_OFF_ENABLED` mit dem Wert `0`, fügt sie hier hinzu.
4. **Übernehmen → Weiter → Übernehmen.** Nach etwa 30 Sekunden steht der Container unter **Container** auf „Wird ausgeführt".

Ein Container, der mit einer älteren Version angelegt wurde, zeigt unter „Umgebung“ weitere Zeilen mit `STOWLY_` und `PYTHON`, die das damalige Image mitbrachte. Sie dürfen stehen bleiben und bewirken nichts; das Log nennt sie beim Start unter „Ohne Wirkung, nichts zu tun“. Selbst eingetragene Variablen dagegen, außer den fünf aus Abschnitt 3, vor dem Update auf 0.7.0 löschen und ihre Werte in der App eintragen: Kasten am Ende von Abschnitt 3.

Lässt sich der Ordner nicht beschreiben (etwa ein Ordner mit Windows-ACL), zeigt `http://<NAS>:8010` statt der App eine Hilfeseite mit Ursache und Abhilfe: in der File Station beim Ordner → Eigenschaften → Berechtigung → „Jeder" mit Lesen und Schreiben; bei Docker Compose `sudo chown -R 10001:10001 <Ordner>`. Die Hilfeseite prüft alle 10 Sekunden neu. Ist der Ordner beschreibbar, beendet sie sich, und Docker startet Stowly neu (automatischer Neustart muss dafür an sein). Im Log steht dann „Der Datenordner ist jetzt beschreibbar".

Ohne Passwort steht im Log des Containers „Noch kein Passwort: Wer Stowly jetzt öffnet, vergibt es." Daran erkennt man, dass der Assistent wartet.

### 19.2 Der Assistent

`http://<IP des NAS>:8010` im Browser öffnen, am besten am PC.

1. **Willkommen:** Passwort für den Haushalt zweimal eingeben, dazu den Namen des Geräts. Wer die Seite zuerst öffnet, vergibt das Passwort; deshalb gleich nach dem Anlegen des Containers erledigen. Daneben steht **Aus einer Sicherung wiederherstellen**, für einen Umzug oder ein neues NAS: Die Sicherung bringt den ganzen Bestand und ihr Passwort mit (Abschnitt 8.3).
2. **Sichere Verbindung:** Stowly hat schon ein Zertifikat für die Adresse, unter der die Seite offen ist. Das Zertifikat der Zertifizierungsstelle auf jedes Gerät laden und ihm vertrauen; der Assistent zeigt die Schritte für iPhone/iPad, Android, Windows und Mac (Abschnitt 20.3) und prüft, ob es geklappt hat. Dann „Zur sicheren Adresse wechseln" und dort einmal anmelden.
3. **Drucker:** SD-Karte für den Raspberry Pi vorbereiten (Raspberry Pi Imager: Raspberry Pi OS Lite, Hostname mit `stowly` am Anfang wie `stowly-pi`, Benutzer, Heim-WLAN, SSH), den Drucker per USB anschließen, dann den Befehl aus dem Assistenten per SSH auf dem Pi ausführen. Der Pi richtet sich ein, koppelt sich mit Stowly und druckt ein Testetikett ([`../pi/README.md`](../pi/README.md)).
4. **Sicherung:** „Schlüssel erzeugen", den geheimen Schlüssel an zwei Orten aufheben und mit dem Haushalts-Passwort übernehmen, dann Uhrzeit, Ordner und „Jetzt sichern" als Probe (Abschnitt 8.2). Erledigt ist der Schritt, sobald die Sicherung wirkt und eine gelungen ist. Wo die Sicherungen liegen, zeigt der Schritt; besser als der Datenordner ist ein zweiter Ordner (19.4).
5. **Updates:** Den Schalter „Nach neuen Versionen suchen“ einschalten und für Updates per Knopf den Updater-Container einmal mit dem Befehl aus diesem Schritt anlegen (19.3). Der Schritt nennt auch den Weg für Docker Compose; dort gibt es keinen Updater-Container (Abschnitt 9.3).
6. **Benachrichtigungen:** eine Kontakt-Adresse für die Push-Dienste eintragen, dann auf dem Gerät einschalten. Auf dem iPhone geht das nur in der App auf dem Home-Bildschirm (Abschnitt 7).
7. **Home Assistant:** Adresse und Token eintragen, „Verbindung prüfen", die Liste wählen, „Speichern"; danach „Sensor-Token erzeugen" mit dem YAML für HA (Abschnitte 17.2 und 18.1). Wer kein Home Assistant hat, überspringt den Schritt.
8. **Fertig:** jeder Schritt mit seinem Stand. Übersprungene lassen sich hier mit „Nachholen" oder später unter Einstellungen → „Einrichtung und Zugang" nachholen.

Wer die Einrichtung schon abgeschlossen hat, etwa vor dem Update auf 0.4.0, dem drängt sich der Assistent nicht auf. Öffnet man ihn unter Einstellungen → „Einrichtung und Zugang", beginnt er bei „Fertig"; Sicherung und Home Assistant stehen dort als offen, mit „Nachholen".

**Ein vergessenes Passwort** setzt man im Terminal des Containers neu: Docker → **Container** → `stowly` markieren → **Details** → Reiter **Terminal** → **Erstellen**, dann im neuen Terminal

```
python -m stowly --set-password
```

Der Befehl fragt das neue Passwort zweimal ab, ohne es anzuzeigen (mindestens 8 Zeichen). Es gilt sofort, ohne Neustart; angemeldete Geräte bleiben angemeldet. Das Terminal von DSM sollte als der Benutzer des Containers laufen (`id -u` zeigt `10001`). Weigert sich der Befehl, weil er unter einem anderen Benutzer läuft, geht es per SSH auf dem NAS, mit dem Namen des Containers (etwa `stowly`) für `<Container>`. `docker` liegt dort unter `/usr/local/bin`, und das fehlt `sudo` im Suchpfad (Abschnitt 4.4):

```
sudo /usr/local/bin/docker exec -it -u stowly <Container> python -m stowly --set-password
```

Gehört die Datenbank selbst einem anderen Benutzer, etwa nach einem Umzug per File Station, weigert sich der Befehl auch als `stowly` und nennt den Ausweg: per SSH den ganzen Datenordner dem Benutzer des Containers geben, wie bei der Hilfeseite (19.1), mit `sudo chown -R 10001:10001 <Ordner>` für den Ordner, den der Container als `/data` einbindet (etwa `/volume1/docker/stowly`). Dann den Befehl noch einmal aufrufen. Denselben Rat gibt er, wenn sich das Passwort nicht speichern lässt, weil neben der Datenbank Dateien oder der Ordner selbst einem anderen Benutzer gehören.

### 19.3 Der Updater-Container

DSM 6.2 kann in der Oberfläche den Socket von Docker nicht in einen Container einbinden. Den Updater-Container legt deshalb einmal der Aufgabenplaner an ([`integrationen.md`](integrationen.md), 10.7):

1. Systemsteuerung → **Aufgabenplaner** → Erstellen → **Geplante Aufgabe** → **Benutzerdefiniertes Skript**.
2. Reiter **Allgemein:** Name `Stowly-Updater anlegen`, Benutzer `root`. Reiter **Zeitplan:** beliebig, die Aufgabe wird nur einmal von Hand ausgeführt.
3. Reiter **Aufgabeneinstellungen:** den Befehl aus der App einfügen, wie er dort steht (im Assistenten Einrichtung → Updates; nach dem Abschluss der Einrichtung über Einstellungen → „Einrichtung und Zugang“). OK.
4. Die Aufgabe markieren → **Ausführen**. Nach wenigen Sekunden steht in der App unter Einrichtung → Updates „Updater-Container bereit“.
5. Die Aufgabe wieder löschen. Der Updater-Container `stowly-updater` läuft von selbst weiter, auch nach einem Neustart des NAS.

Der Befehl fragt Docker zuerst nach dem Image des laufenden Stowly; so stammt der Updater immer aus demselben Image wie der Server, auch bei einer Vorabversion. Erst wenn diese Abfrage gelang, löscht er den alten Updater und legt den neuen an. Neben einem Container aus Docker Compose den Updater nicht anlegen (Abschnitt 9.3).

**Nimmt DSM den Befehl nicht an** (etwa wegen der Abfrage in `$( … )`), geht es mit dem Namen des Images statt der Abfrage:

```
/usr/local/bin/docker rm -f stowly-updater; /usr/local/bin/docker run -d --name stowly-updater --restart unless-stopped --user 0:0 --network none --read-only --tmpfs /tmp --no-healthcheck -v /var/run/docker.sock:/var/run/docker.sock --volumes-from <Container> xbitwinsdkx/stowly:<Version> python -m stowly.updater
```

`<Container>` ist die Kennung aus dem Befehl der App oder der Name des Containers, etwa `stowly`. `<Version>` ist die Version, mit der Stowly gerade läuft (die App nennt sie unter Einstellungen → „Aktualisierung“), etwa `0.7.0`. Unter dieser Nummer liegt jedes Image auf Docker Hub, auch eines, das als `latest` geladen wurde. Anders bei einer Vorabversion: Die App nennt die Nummer der fertigen Version, es gilt aber der Tag, unter dem ihr Image geladen wurde, etwa `0.7.1-rc.1` (in DSM unter Docker → **Image**). Kam das Image von GitHub, heißt es `ghcr.io/xbitwinsdkx/stowly:<Version>`.

Meldet die App nach einem Update, dass der Updater älter ist als Stowly, den Befehl auf dieselbe Weise noch einmal ausführen; er ersetzt den alten Updater. Das aber erst, wenn das Update fertig ist und Einstellungen → Aktualisierung „Aktualisiert auf …“ zeigt; kam das Update ohne den Updater, etwa beim Bearbeiten in DSM (Abschnitt 19, Anfang), erscheint das nicht, und der Befehl darf gleich laufen. Der Befehl löscht den laufenden Updater (`docker rm -f`), und ein Update, das er gerade abschließt, bricht dann mittendrin ab. Seit 0.5.1 gilt:
- **Kein Befehl während eines Updates:** Die App zeigt ihn nicht, solange ein Update läuft und der Updater sich meldet, höchstens eine Stunde lang (gemessen mit der Uhr des NAS).
- **Nach einer Stunde:** Hängt das Update so lange, zeigt die App den Befehl wieder, auch bei einem aktuellen Updater, mit dem Rat, zuerst `update/log` im Datenordner anzusehen. Einstellungen → Aktualisierung sagt dann ebenfalls, wo man nachsieht.
- **Updater meldet sich nicht:** Läuft ein Update und der Updater meldet sich gar nicht, zeigt die App den Befehl mit einer Warnung. Er könnte gerade ein großes Image laden.
- **Übernahme nach einer Minute:** Ein erneuerter Updater übernimmt ein so abgebrochenes Update nach einer Minute statt nach 30. Das gilt ab dem Anhalten des alten Containers; während das Image noch lädt, gibt es noch kein Journal, und es bleibt bei 30 Minuten.

### 19.4 Ein zweiter Ordner für die Sicherungen

Ohne weiteres Zutun legt Stowly die Sicherungen in den Datenordner (`docker/stowly/backups`, im Container `/data/backups`). Geht der Datenträger kaputt, sind Daten und Sicherungen zugleich weg. Besser liegen sie in einem zweiten Ordner, am besten auf einem anderen Datenträger:

1. In der App „Jetzt sichern“, dann Docker → **Registrierung** → `xbitwinsdkx/stowly` → **Download** → Tag `latest`, damit DSM beim Bearbeiten kein altes Image nimmt (Abschnitt 19, Anfang).
2. Docker → **Container** → `stowly` anhalten → **Bearbeiten**.
3. Reiter **Volume:** **Ordner hinzufügen** → einen Ordner wählen oder mit **Ordner erstellen** anlegen, etwa `stowly-backups` → Mount-Pfad `/backups`.
4. **Übernehmen**, dann den Container wieder starten.

Stowly findet den Ordner von selbst; eine Umgebungsvariable braucht es nicht. Unter Einstellungen → „Sicherung" steht danach als Ordner `/backups` („Ein eigener Ordner, in DSM als /backups eingebunden"), und die nächste Sicherung landet dort. Die älteren bleiben im Datenordner liegen; Stowly zeigt und räumt nur den wirksamen Ordner.

**Schreibrecht:** Ein Ordner, den DSM unter `docker` anlegt, ist für Stowly (Benutzer 10001) beschreibbar. Bei einem anderen freigegebenen Ordner, etwa mit Windows-ACL, kann das fehlen. Dann zeigt die App „Der eigene Ordner wird nicht benutzt" mit dem Grund, und die Sicherungen gehen weiter in den Datenordner (8.1). Abhilfe wie in 19.1: in der File Station beim Ordner → Eigenschaften → Berechtigung → „Jeder" (oder der Benutzer 10001) mit Lesen und Schreiben. Danach nimmt Stowly den Ordner von selbst, ohne Neustart.

**Statt eines zweiten Ordners** lässt sich der Ordner der Sicherungen mit Hyper Backup oder Cloud Sync regelmäßig auf ein anderes Gerät oder in die Cloud kopieren; die Sicherungen sind verschlüsselt.

## 20. HTTPS durch Stowly selbst

Seit 0.3.0 kann Stowly HTTPS ohne Reverse Proxy: Es hat eine eigene Zertifizierungsstelle (CA), stellt sich selbst ein Zertifikat aus und antwortet im Container auf Port 8443. Einzelheiten: [`integrationen.md`](integrationen.md), Abschnitt 11.

### 20.1 Was Stowly dafür tut

- **CA:** beim ersten Start eine neue, 10 Jahre gültig, in `/data/tls`. Sie beglaubigt nur Adressen im Heimnetz (private IP-Adressen, Namen wie `.local`, `.home.arpa`, `.fritz.box`). Liegen schon `ca.crt` und `ca.key` in `/data/tls`, nimmt Stowly diese.
- **Zertifikat:** für die Adressen, unter denen die App aufgerufen wird; Stowly lernt sie beim Einrichten. Weitere lassen sich im Assistenten unter „Erweitert" eintragen. Es gilt 397 Tage und wird 60 Tage vor Ablauf ohne Neustart erneuert.
- **Die Geräte vertrauen der CA einmal;** danach gilt jedes neue Zertifikat von selbst, auch das eines gekoppelten Pi. Für den Pi brauchen das nur Geräte, die direkt drucken (20.5).

### 20.2 Freigeben

- **Mausklick-Weg (19.1):** Port 8443 in der Spalte „Lokaler Port" eintragen. Ein anderer lokaler Port geht auch; der Assistent lernt ihn beim ersten Aufruf über HTTPS, vorher fragt er unter „Erweitert".
- **Docker Compose:** Die Datei aus Abschnitt 3 veröffentlicht 8010 und 8443 im Heimnetz; über HTTP holen sich die Geräte das Zertifikat, und der Pi-Installer kommt darüber. Ist 8443 auf dem Rechner schon belegt, etwa von einem Reverse Proxy, links einen anderen Port nehmen, etwa `"8444:8443"`; der Assistent fragt dann unter „Erweitert“ danach.
- Ein Reverse Proxy davor geht weiter wie in Abschnitt 4. Der HTTPS-Listener bleibt dann ungenutzt; der Assistent erkennt die sichere Adresse.

### 20.3 Das Zertifikat auf den Geräten

Jedes Gerät, das Stowly über HTTPS öffnet, braucht das Zertifikat der CA einmal. Der Assistent führt durch die Schritte; hier zum Nachschlagen. Das Zertifikat liegt unter `http://<NAS>:8010/api/setup/ca.crt`.

- **iPhone und iPad** (nur Safari): Zertifikat laden → „Erlauben" → Einstellungen → oben „Profil geladen" (sonst Allgemein → VPN und Geräteverwaltung) → Installieren. Dann Allgemein → Info → Zertifikatsvertrauenseinstellungen → den Schalter bei „Stowly CA …" einschalten. Ohne diesen Schalter vertraut Safari dem Zertifikat nicht.
- **Android:** Zertifikat laden, in den Einstellungen nach „Zertifikat installieren" suchen → „CA-Zertifikat" → die Datei wählen. Android verlangt dafür eine Displaysperre.
- **Windows:** Datei öffnen → „Zertifikat installieren…" → Aktueller Benutzer → „Alle Zertifikate in folgendem Speicher speichern" → „Vertrauenswürdige Stammzertifizierungsstellen". Danach den Browser neu starten.
- **Mac:** Datei doppelklicken, im Schlüsselbund „Anmeldung" hinzufügen, den Eintrag öffnen → Vertrauen → „Immer vertrauen".

Den Fingerabdruck der CA zeigt die App unter Einstellungen → „Einrichtung und Zugang"; zum Vergleich steht er auch im Log des Containers.

### 20.4 Sichern und umziehen

`/data/tls` (die CA) und `/data/secrets` (die Tokens für Home Assistant und den Sensor, der API-Schlüssel für Anthropic) gehören zum Datenordner, aber zu keiner Sicherung (Abschnitt 8). Für einen Umzug auf einen anderen Rechner deshalb:

1. Stowly anhalten und den **ganzen Datenordner** mitnehmen (DSM: der Ordner unter `/data`, etwa `docker/stowly`; Docker Compose: das Volume `stowly-data`, Abschnitt 10), dazu den Ordner der Sicherungen, wenn er außerhalb liegt.
2. Auf dem neuen Rechner den Container mit diesem Ordner anlegen (19.1). Dieselbe CA, dieselben Tokens, alle Anmeldungen: Es läuft weiter wie vorher.

Geht das nicht, etwa nach einem Plattenausfall, bleibt die Sicherung: beim ersten Start „Aus einer Sicherung wiederherstellen" (8.3). Dann entsteht eine neue CA: Jedes Gerät muss ihr neu vertrauen und jeder Pi neu gekoppelt werden; der Assistent beginnt mit der sicheren Verbindung. Die Tokens für Home Assistant und den Sensor fehlen und sind neu einzutragen bzw. neu zu erzeugen (17.2, 18.1), ebenso der API-Schlüssel für Anthropic (21.2); die App sagt es.

### 20.5 Direktdruck: wer dem Pi vertrauen muss

Beim Direktdruck spricht das Gerät den Pi selbst an, an Stowly vorbei (Abschnitt 14.4). Daraus folgt:

- **Nur Geräte, die direkt drucken,** brauchen das Vertrauen in die CA hinter dem Zertifikat des Pi: nach dem Koppeln die CA von Stowly (20.3), bei einem eigenen Zertifikat am Pi (seit 0.8.0) die CA, die es ausgestellt hat.
- **Ein Reverse Proxy vor Stowly ändert daran nichts.** Sein Zertifikat gilt für die App, nicht für den Pi.
- **Hinter einem Reverse Proxy prüft die Einrichtung** unter „Sichere Verbindung“, ob dieses Gerät der CA von Stowly vertraut (seit 0.8.0). Das gilt auch, wenn der Reverse Proxy auf den HTTPS-Port von Stowly weiterleitet, sofern er eine der üblichen Kopfzeilen setzt (etwa `X-Forwarded-For`); sonst hält Stowly die Seite für sein eigenes HTTPS. Kann der Browser dabei nach der Erlaubnis fürs lokale Netz fragen (Chrome ab Version 142), steht dort „Nicht geprüft …“, und geprüft wird erst auf „Prüfen“. Dann wartet die Prüfung bis zu 15 Sekunden statt 4, damit Zeit bleibt, die Nachfrage zu beantworten.
- **Die http-Adresse des Pi hilft einer App über HTTPS kaum:** Der Browser blockt sie als „Mixed Content“. Ausnahme ist Chrome ab Version 142 mit der Erlaubnis fürs lokale Netz. Sonst bleibt „Über die Seite des Druckers drucken“.
- **Seit 0.8.0 nennt die Karte des Druckers den Grund** (Abschnitt 11) und nach „Verbindung prüfen“, welches Zertifikat der Pi nutzt und bis wann.

Einzelheiten und das eigene Zertifikat am Pi: [`../pi/README.md`](../pi/README.md), Abschnitte „Wer wem vertrauen muss“ und „Eigenes Zertifikat“.

## 21. Was koche ich? Vorschläge von Claude

Die Seite „Was koche ich?“ steht in der Hauptnavigation gleich hinter der Einkaufsliste, in der Seitenleiste und oben im Menü am Handy (seit 0.6.1; in 0.6.0 unter „Weitere Bereiche“). Sie sucht mit Zutaten aus dem Vorrat bei Cookidoo und Chefkoch; das geht ohne Einrichtung, auch offline. Vorschläge von Claude brauchen einen API-Schlüssel von Anthropic. Die Regeln stehen in [`integrationen.md`](integrationen.md), Abschnitt 13. Seit 0.8.0 lassen sich die Seite und die Vorschläge unter Einstellungen → „Funktionen“ ausschalten (Abschnitt 22); dann geht nichts an Anthropic, und ein gespeicherter Schlüssel bleibt.

### 21.1 Schlüssel anlegen

1. Auf console.anthropic.com ein Konto anlegen oder sich anmelden und Guthaben aufladen. Die Kosten trägt dieses Konto.
2. Am besten einen eigenen Schlüssel nur für Stowly anlegen und ein Ausgabenlimit setzen, wie es die Console anbietet.
3. Den Schlüssel (`sk-ant-…`) gleich kopieren; die Console zeigt ihn nur einmal.

### 21.2 In der App eintragen

1. Einstellungen → „KI-Vorschläge“: den Schlüssel einfügen und „Speichern“. Die App zeigt danach nur „gesetzt“, nie den Schlüssel.
2. „Prüfen“: Anthropic bestätigt Schlüssel und Modell. Das kostet keine Tokens.
3. Das Modell wählen:
   - **Opus 5.5** (Vorgabe): die besten Vorschläge, grob 7 Cent je Anfrage.
   - **Sonnet 5.5**: etwa halb so teuer.
   - **Haiku 5.5**: unter einem Cent.

Der Schlüssel liegt danach nur auf dem Server in `/data/secrets` (Abschnitt 10) und in keiner Sicherung. Nach dem Zurückspielen auf einem anderen Rechner ist er neu einzutragen; die App sagt es. Eine Umgebungsvariable gibt es dafür nicht; auch `ANTHROPIC_API_KEY` liest Stowly nicht.

### 21.3 Was an Anthropic geht

Nur auf Knopfdruck („Vorschläge von Claude“) und nur vom Server aus:

- je Produkt im Bestand, höchstens 300: Name, Marke, Größe und Anzahl, dazu die Tage bis zum MHD;
- das heutige Datum, der Wunsch und die gewählten Zutaten.

Nie dabei sind Zonen, Barcodes, Bilder, Kennungen, Geräte und die Einkaufsliste. Höchstens 20 Anfragen am Tag gehen für den ganzen Haushalt hinaus, eine zugleich und je Gerät mit 30 Sekunden Abstand. Was Anthropic nicht berechnet hat (etwa ein abgelehnter Schlüssel), zählt nicht.

### 21.4 Netz

Der Container braucht Zugang zu `https://api.anthropic.com`. Probe aus dem Container:

```
docker compose exec stowly python -c "import httpx2; print(httpx2.get('https://api.anthropic.com/v1/models').status_code)"
```

Sie zeigt `401`: erreichbar, nur ohne Schlüssel abgelehnt. Beim Container per Mausklick heißt es `docker exec <container> python …`.

Ein Proxy aus der Umgebung des Containers (`HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, Ausnahmen in `NO_PROXY`) gilt auch für diese Verbindung; TLS bleibt dabei bis zu Anthropic geschlossen. `SSL_CERT_FILE` und `SSL_CERT_DIR` ersetzen die Zertifizierungsstellen, denen Stowly vertraut. Diese Variablen setzt nur, wer die Verbindung bewusst umlenken will.

## 22. Funktionen ein- und ausschalten

Seit 0.8.0 lassen sich Teile von Stowly für den ganzen Haushalt ausblenden: in der App unter Einstellungen → „Funktionen“. Vom Bestand wird dabei nichts gelöscht; wieder eingeschaltet, ist alles wie vorher da.

| Schalter | Ausgeschaltet |
|---|---|
| „Was koche ich?“ | Es fehlen der Menüpunkt, der Knopf „Was koche ich daraus?“ bei den Warnungen und in den Einstellungen der Abschnitt „KI-Vorschläge“. Die Seite `/kochen` zeigt nur den Weg zum Schalter. Die Vorschläge von Claude sind damit ebenfalls aus. |
| „Vorschläge von Claude“ | Auf „Was koche ich?“ bleiben Zutaten und Such-Links; nichts geht an Anthropic. Ein gespeicherter API-Schlüssel bleibt. Bedienen lässt sich der Schalter nur, wenn „Was koche ich?“ an ist. |
| „Einkaufsliste“ | Es fehlen die Liste im Menü samt Zahl, ihre Kachel im Bestand, alle Knöpfe „Auf die Einkaufsliste“ und das Feld „Mindestbestand“; dessen Wert bleibt, und der Bestand zeigt weiter, was zum Mindestbestand fehlt („fehlt …“, „Unter Mindestbestand“). Die Seite `/einkaufsliste` zeigt den Weg zum Schalter. Die Einträge bleiben. |
| „Rückrufe prüfen“ (seit 0.9.0) | Der Server lädt die Liste von lebensmittelwarnung.de nicht mehr und löscht die gespeicherte; Hinweise und Push dazu entfallen (Abschnitt 25). Was als „nicht betroffen“ ausgeblendet war, bleibt es nach dem Einschalten. |
| „Statistik“ | Es fehlen Symbol und Menüeintrag; die Seite `/statistik` zeigt den Weg zum Schalter. Wieder an, zählt sie auch die Zeit dazwischen. |

**Wann es wirkt:**

- Auf dem Gerät, an dem der Schalter umgelegt wird, sofort, auch ohne Verbindung.
- Auf den anderen Geräten beim nächsten Abgleich, meist beim Öffnen der App.
- Eine ältere App, die noch im Speicher eines Handys liegt, kennt die Schalter nicht und zeigt alles, bis sie sich aktualisiert hat (Abschnitt 9).
- Ein älterer Server, der einen Schalter noch nicht kennt, lehnt die Änderung ab, und der Schalter springt zurück. Die App sagt es unter „Funktionen“ („Der Server ist älter als die App und kennt den Schalter noch nicht; …“) und im Sync-Status („Das Umlegen eines Schalters unter „Funktionen“ wurde nicht übernommen: Der Server ist älter als die App und kennt ihn noch nicht.“).

**Was der Server dazu tut:**

- **Vorschläge von Claude aus** (auch mit „Was koche ich?“ aus): Der Server lehnt jede Anfrage nach Vorschlägen und jedes „Prüfen“ des Schlüssels ab, auch von einer älteren App; an Anthropic geht nichts. Ein Auftrag, der beim Ausschalten schon läuft, schickt danach nichts mehr dorthin; nur eine schon gesendete Anfrage läuft zu Ende. Endet er deshalb, zählt die Anfrage nicht. Wo die App die Vorschläge noch zeigt, meldet sie dann „Etwas ging schief“ mit dem Satz zum Ausschalten. Ist „Was koche ich?“ an, steht unter „KI-Vorschläge“ dann „Vorschläge von Claude sind in den Einstellungen unter „Funktionen“ ausgeschaltet; der API-Schlüssel bleibt gespeichert.“ Der Schlüssel bleibt in `/data/secrets` und gilt nach dem Einschalten wieder.
- **Einkaufsliste aus:** Sie ruht. Einträge zum Mindestbestand führt der Server still weiter. Bring! bekommt nichts, auch kein Abhaken; was in Bring! abgehakt wird, übernimmt Stowly erst nach dem Einschalten (Abschnitt 17). Die Zusammenfassung für Home Assistant meldet die Liste leer (Abschnitt 18). Unter „Home Assistant und Bring!“ sagt die App, dass die Einkaufsliste aus ist.
- **Statistik aus:** nur in der App.

Die Schalter gehören zum Haushalt wie die übrigen Einstellungen und kommen mit jeder Sicherung. Technisch: [`sync-protokoll.md`](sync-protokoll.md), 3.4, und [`integrationen.md`](integrationen.md), Abschnitt 12.

## 23. Zugänge für andere Programme

Seit 0.8.0 lesen andere Programme, was bald abläuft und wo es liegt: Homepage, Home Assistant, Node-RED, Skripte und Kalender. Sie lesen nur; ändern können sie nichts. Jedes Programm bekommt einen eigenen Zugang mit eigenem Schlüssel. Die Schnittstelle als Vertrag: [`integrationen.md`](integrationen.md), Abschnitt 14.

### 23.1 Zugang anlegen

1. In der App unter Einstellungen → „Zugänge für andere Programme“ → „Neuer Zugang“.
2. Einen **Namen** eintragen, wofür er ist (etwa „Homepage“), und die **Art** wählen:
   - „Programme (API)“ für Homepage, Home Assistant, Node-RED oder curl. Der Schlüssel geht in die Kopfzeile `Authorization: Bearer <SCHLÜSSEL>`.
   - „Kalender-Adresse“ für ein Kalender-Abo. Der Schlüssel steckt in der Adresse.
3. Schlüssel und Adresse **gleich kopieren.** Stowly zeigt den Schlüssel nur dieses eine Mal; danach lässt sich der Zugang nur löschen und neu anlegen.

Die App dafür über ihre HTTPS-Adresse öffnen: Dann stimmt die angezeigte Adresse, und der Schlüssel geht nicht unverschlüsselt durchs Netz. Die Liste zeigt je Zugang, wann und auf welchem Gerät er angelegt und wann er zuletzt benutzt wurde. Ein Haushalt hat höchstens 20 Zugänge. „Löschen“ beendet einen Zugang sofort.

- **Je Programm ein eigener Zugang,** bei Homepage je Widget: Dann lässt sich jeder einzeln löschen, und „zuletzt benutzt“ zeigt, welches Programm noch fragt.
- **Höchstens 60 Abrufe je Minute** und Zugang; darüber antwortet Stowly mit 429 und nennt die Wartezeit. Für eine Übersicht reicht ein Abruf alle fünf Minuten.
- **Ein abgemeldetes Gerät beendet seine Zugänge nicht.** Beim Abmelden eines anderen Geräts unter „Geräte“ nennt die App die Zugänge, die auf ihm angelegt wurden, und bietet an, sie mitzulöschen. Kalender-Adressen sind dabei vorgewählt, denn sie stecken meist im Kalender des Geräts selbst. Steckt eine in Home Assistant oder im Kalender eines anderen Geräts, den Haken entfernen: Sie geht mit dem Gerät nicht verloren. Meldet man dieses Gerät selbst ab (Zeile „Dieses Gerät“, Abschnitt „Abmelden“ oder Menü), nennt die Rückfrage seine Zugänge nur mit Namen; sie gelten weiter. Wer das Gerät weitergibt, löscht sie vorher unter „Zugänge für andere Programme“ oder später von einem anderen Gerät aus.
- **Zurückspielen** und **Rückgängig** lassen die Zugänge, wie sie sind (Abschnitt 8.3).
- **Kein Browser:** Die Programme holen die Daten von ihrem eigenen Rechner aus. Aus einer Webseite heraus geht es nicht (kein CORS).

### 23.2 Was die Programme bekommen

`GET /api/read/v1/expiring` mit dem Schlüssel in der Kopfzeile. Antwort, gekürzt auf zwei Einträge:

```json
{
  "today": "2026-12-14",
  "timezone": "Europe/Berlin",
  "expired": 1,
  "soon": 2,
  "ok": 0,
  "count": 2,
  "recalled": 0,
  "truncated": false,
  "updated_at": "2026-12-14T06:30:00.000Z",
  "items": [
    {
      "name": "Quark",
      "label": "Kühlschrank · seit gestern abgelaufen",
      "product_id": "0b6f3c2a-1d4e-4f5a-9c8b-7e6d5c4b3a21",
      "product": "Quark",
      "brand": "",
      "quantity": "500 g",
      "count": 1,
      "best_before": "2026-12-13",
      "days": -1,
      "state": "expired",
      "zone_id": "5e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b",
      "zone": "Kühlschrank",
      "packages": ["7K3QM"]
    },
    {
      "name": "2× Joghurt",
      "label": "Kühlschrank · heute",
      "product_id": "9a1b2c3d-4e5f-4a6b-8c7d-0e1f2a3b4c5d",
      "product": "Joghurt",
      "brand": "",
      "quantity": "150 g",
      "count": 2,
      "best_before": "2026-12-14",
      "days": 0,
      "state": "soon",
      "zone_id": "5e2d1c0b-9a8f-4e7d-8c6b-5a4f3e2d1c0b",
      "zone": "Kühlschrank",
      "packages": ["7K3QN", "8B2XT"]
    }
  ]
}
```

- **Je Eintrag** ein Produkt mit einem MHD in einer Zone. `name` und `label` sind fertig zum Anzeigen, `packages` nennt die Packungs-IDs, älteste zuerst. Oben stehen die Zahlen der Packungen (`expired`, `soon`, `ok`) und der Einträge (`count`), seit 0.9.0 auch die der Packungen im ganzen Bestand, zu denen ein Rückruf passt (`recalled`, Abschnitt 25).
- **Reihenfolge:** frühestes MHD zuerst. Höchstens 500 Einträge; mehr zeigt `truncated`, die Zahlen oben zählen trotzdem alles.
- **Ohne Parameter** kommt, was auf der Seite Warnungen steht: bald Ablaufendes nach der Vorlaufzeit je Produkt und alles Abgelaufene.
- **Parameter**, an die Adresse angehängt (etwa `?days=7&expired=exclude`):
  - `days` (0 bis 3650): alles, was in höchstens so vielen Tagen abläuft; `0` heißt nur heute.
  - `expired`: `include` (Vorgabe: Abgelaufenes dazu, gleich wie alt), `exclude` (ohne Abgelaufenes) oder `only` (nur Abgelaufenes).
  - `zone`: nur eine Zone, mit ihrem Namen (`zone=Keller`) oder ihrer Kennung. Groß und klein zählt beim Namen nicht; Umlaute und Leerzeichen gehören URL-kodiert in die Adresse.
- **Neue Felder** können mit späteren Versionen dazukommen; vorhandene bleiben.

In den Beispielen steht `https://stowly.example` für die HTTPS-Adresse von Stowly und `<SCHLÜSSEL>` für den kopierten Schlüssel.

### 23.3 Homepage

In der Konfiguration von Homepage beim Dienst ein Widget `customapi`. Als Kachel mit den Zahlen:

```yaml
widget:
  type: customapi
  url: https://stowly.example/api/read/v1/expiring
  refreshInterval: 300000
  headers:
    Authorization: Bearer <SCHLÜSSEL>
  mappings:
    - field: soon
      label: Bald
      format: number
    - field: expired
      label: Abgelaufen
      format: number
```

Als Liste, mit einem zweiten Zugang:

```yaml
widget:
  type: customapi
  url: https://stowly.example/api/read/v1/expiring?expired=exclude
  refreshInterval: 300000
  headers:
    Authorization: Bearer <SCHLÜSSEL>
  display: dynamic-list
  mappings:
    items: items
    name: name
    label: label
    limit: 8
```

- **Rückrufe** (seit 0.9.0): In der Kachel zeigt ein weiterer Eintrag unter `mappings` mit `field: recalled` und `label: Rückruf`, wie viele Packungen betroffen sein könnten (Abschnitt 25).
- `name` steht links („2× Joghurt“), `label` rechts („Kühlschrank · heute“).
- **Für Listen** `expired=exclude` setzen, gern zusammen mit `days` (etwa `?days=7&expired=exclude`): Sonst stehen die ältesten abgelaufenen Packungen oben. `days` allein lässt Abgelaufenes in der Liste (Vorgabe `include`).
- `refreshInterval` zählt in Millisekunden; ohne die Zeile fragt Homepage alle 10 Sekunden. 300000 sind fünf Minuten.
- **Eigene CA:** Homepage läuft mit Node.js und vertraut einer eigenen CA nicht von selbst. Node.js liest zusätzliche Zertifizierungsstellen aus der Datei, die die Umgebungsvariable `NODE_EXTRA_CA_CERTS` nennt; für Homepage ist das ungeprüft.

### 23.4 Home Assistant

Den Schlüssel mit `Bearer ` davor in die `secrets.yaml` von HA, unter einem eigenen Namen:

```yaml
# secrets.yaml, Zugang für Home Assistant
stowly_read_auth: "Bearer <SCHLÜSSEL>"
```

In die `configuration.yaml`, als weiterer Eintrag unter dem vorhandenen Abschnitt `rest:` (18.2):

```yaml
rest:
  - resource: https://stowly.example/api/read/v1/expiring?days=3&expired=exclude
    headers:
      Authorization: !secret stowly_read_auth
    scan_interval: 300
    timeout: 10
    sensor:
      - name: Stowly Ablauf
        unique_id: stowly_read_expiring
        value_template: "{{ value_json.soon + value_json.ok }}"
        unit_of_measurement: Packungen
        json_attributes:
          - count
          - truncated
          - items
```

- Der Zustand ist die Zahl der Packungen, die in den nächsten drei Tagen ablaufen; `items` ist die Liste dazu.
- **Nur Zahlen:** ohne `?days=…` und ohne `items` unter `json_attributes`, mit `value_json.soon` als Zustand. Dann gilt die Vorlaufzeit je Produkt wie auf der Seite Warnungen.
- **Größe:** Der Recorder von HA speichert keine Attribute über 16 KiB. Mit `days=3` bleibt `items` meist darunter; sonst `items` weglassen oder den Sensor wie in 18.4 vom Recorder ausschließen.
- **Eigene CA:** für `verify_ssl` gilt dasselbe wie in 18.3.
- Danach die Konfiguration prüfen und HA neu starten.

Als Markdown-Karte, wie in 18.4:

```yaml
type: markdown
title: Läuft bald ab
content: |
  {%- for i in state_attr('sensor.stowly_ablauf', 'items') or [] %}
  - {{ i.name }}: {{ i.label }}
  {%- endfor %}
```

### 23.5 Node-RED

1. Ein Knoten **function** setzt die Kopfzeile:

   ```
   msg.headers = {};
   msg.headers["Authorization"] = "Bearer <SCHLÜSSEL>";
   return msg;
   ```

2. Dahinter ein Knoten **http request** mit der Methode GET und der Adresse `https://stowly.example/api/read/v1/expiring?expired=exclude`; die Antwort als JSON-Objekt zurückgeben lassen.
3. Danach steht die Antwort in `msg.payload`, etwa die Liste in `msg.payload.items`, und der Status in `msg.statusCode`: 401 heißt falscher Schlüssel, 429 zu viele Abrufe.

Im Knoten **http request** selbst keine Kopfzeile `Authorization` eintragen: Kopfzeilen im Knoten überschreiben die aus `msg.headers`. Den Takt gibt ein Knoten **inject** vor, für eine Übersicht alle fünf Minuten. Mit einer eigenen CA braucht der Knoten **http request** eine TLS-Konfiguration, die ihr vertraut; ungeprüft.

### 23.6 curl und jq

```
curl -s -H "Authorization: Bearer <SCHLÜSSEL>" "https://stowly.example/api/read/v1/expiring?days=7" \
  | jq -r '.items[] | "\(.name): \(.label)"'
```

zeigt etwa:

```
Quark: Kühlschrank · seit gestern abgelaufen
2× Joghurt: Kühlschrank · heute
```

Eine Zone mit Umlaut im Namen kodiert curl selbst: `curl -s -G -H "Authorization: Bearer <SCHLÜSSEL>" --data-urlencode "zone=Kühlschrank" https://stowly.example/api/read/v1/expiring`. Mit einer eigenen CA, die der Rechner nicht kennt, `--cacert` mit ihrem Wurzelzertifikat (20.3) angeben. Ohne gültigen Schlüssel antwortet Stowly mit 401.

### 23.7 Kalender

Ein Zugang der Art „Kalender-Adresse“ liefert eine Adresse wie `https://stowly.example/api/read/v1/calendar/<SCHLÜSSEL>.ics`. Darin steht je Produkt und MHD ein ganztägiger Termin, etwa „MHD: Joghurt (2×)“, mit den Zonen als Ort und den Packungs-IDs in der Beschreibung, ohne Erinnerung. Abgelaufenes steht darin, solange es im Bestand ist; bei mehr als 1000 Terminen fallen die spätesten weg.

- **iPhone:** in den Einstellungen unter Kalender ein Kalenderabo hinzufügen und die Adresse einfügen (die Namen der Menüs wechseln mit der Version von iOS). Läuft Stowly mit seiner eigenen CA, muss das iPhone ihr voll vertrauen (20.3).
- **Thunderbird:** einen neuen Kalender im Netzwerk anlegen und die Adresse einfügen. Thunderbird führt eine eigene Liste von Zertifizierungsstellen; eine eigene CA gehört dort hinein. Ungeprüft.
- **Home Assistant:** Einstellungen → Geräte & Dienste → Integration hinzufügen → „Remote Calendar“ (seit HA 2025.4), mit einem Namen und der Adresse. HA holt den Kalender beim Start und danach alle 24 Stunden. Vertraut HA der eigenen CA nicht (18.3), dort die Prüfung des Zertifikats ausschalten.
- **Google Kalender** holt Abos von Googles Servern aus, und die erreichen das Heimnetz nicht.

**Wer die Adresse kennt, sieht eure Ablaufdaten.** Nicht weitergeben; bei Verdacht den Zugang löschen und neu anlegen. Das Log von Stowly zeigt statt der Adresse nur `/api/read/v1/calendar/…`. Im Log eines Reverse Proxy davor steht sie samt Schlüssel.

## 24. Entnehmen ohne Rückfrage

Seit 0.8.0 fragt Stowly beim Entnehmen nicht mehr nach dem Grund:

- „Löschen“ an der Produktzeile (am Handy hochkant im Menü „⋯“ der Zeile, seit 0.9.0), „Entnehmen“ unter „Details“ und bei den Warnungen: Eine einzelne Packung ist mit einem Tipp weg. Stehen mehrere zur Wahl, fragt ein Blatt nur noch, welche.
- Schutz vor Doppeltipps: Solange ein solches Entnehmen läuft und eine halbe Sekunde danach fragt das Blatt auch bei einer einzelnen Packung, ebenso eine halbe Sekunde, nachdem ein Blatt zugegangen ist (auch mit „Abbrechen“ oder „Speichern“) oder das Menü „⋯“ aufgegangen ist, und nach einem Tipp außerhalb der Liste, etwa auf eine Meldung. So nimmt der zweite Tipp eines Doppeltipps oder ein zweites Enter keine Packung ungefragt mit; „Abbrechen“ lässt sie stehen. Ein zweiter Tipp auf dieselbe Packung tut nichts.
- Den Grund setzt die App selbst: Abgelaufenes ist „entsorgt“, alles andere „verbraucht“.
- Danach bietet eine Meldung 8 Sekunden lang „Rückgängig“ an. Was entnommen wird, solange sie offen ist, kommt in dieselbe Meldung („3 Packungen gelöscht“, bei einem Produkt „2 Packungen „Basmati Reis“ entnommen“) und gibt ihr wieder 8 Sekunden; „Rückgängig“ holt dann alles zurück. Ist sie abgelaufen, mit ✕ geschlossen oder von neueren Meldungen verdrängt, bekommt die nächste Entnahme eine eigene.
- War es die letzte Packung eines Produkts ohne Mindestbestand und ist die Einkaufsliste an, bietet eine zweite Meldung „Auf die Einkaufsliste“ an. Sie steht 8 Sekunden ab dem zuletzt geleerten Produkt und nennt alle, die in dieser Zeit leer wurden, auch wenn die Meldung mit „Rückgängig“ schon zu ist. „Rückgängig“ nimmt nur die Produkte heraus, die es zurückholt; für die übrigen bleibt das Angebot bis zu seinem Ende. Ist es abgelaufen, geschlossen oder verdrängt oder hat man „Auf die Einkaufsliste“ getippt, nennt ein späteres Angebot nur, was danach leer wird.
- Ändern lässt sich der Grund in der Lösch-Historie, auch auf „falsch erfasst“.
- Beim Scannen bleibt es, wie es war: Die Packung gilt als verbraucht, und der Knopf „Entsorgt“ ändert das gleich.

Für die Statistik zählt falsch Erfasstes deshalb als verbraucht oder entsorgt, bis sein Grund in der Lösch-Historie auf „falsch erfasst“ steht.

## 25. Rückrufe prüfen

Seit 0.9.0 lädt der Server einmal am Tag die öffentliche Liste der Lebensmittelwarnungen von lebensmittelwarnung.de und vergleicht sie bei sich mit dem Bestand. Passt eine Meldung, steht es auf allen Geräten. Ab Werk ist das an; abschalten lässt es sich unter Einstellungen → „Funktionen“ → „Rückrufe prüfen“ (Abschnitt 22) oder zusammen mit Open Food Facts über `STOWLY_OFF_ENABLED=0` (Abschnitt 3).

**Zwei Stufen:**

| Hinweis | Wann |
|---|---|
| „Rückruf“ (rot) | Barcode und MHD der Packung stehen in der Meldung. |
| „Rückruf prüfen“ (gelb) | Name und MHD passen zur Meldung. Oder der Barcode steht darin, aber das MHD fehlt, ist nicht eindeutig oder nur ein Monat. |

- Die meisten Meldungen nennen in der Liste keinen Barcode. Deshalb ist „Rückruf prüfen“ der Normalfall: eine Vermutung, die der Blick auf Hersteller und Charge klärt.
- Passt das MHD nicht, kommt kein Hinweis. Bundesland und Packungsgröße spielen keine Rolle.
- **Kein Hinweis heißt nicht, dass es keinen Rückruf gibt.** Manche Meldungen nennen kein lesbares MHD, und Stowly kennt nur, was im Bestand steht. Der Fuß der Seite Warnungen sagt, wie viele Meldungen sich vergleichen ließen.

**Wo es steht:**

- **Warnungen**, ganz oben: je Meldung eine Karte mit den eigenen Packungen und dem, was die Meldung zu Grund, Hersteller, MHD und Charge sagt, dazu ihr Datum und ein Link. So lässt sich am Regal vergleichen, auch ohne Verbindung.
- **Kopfzeile und Menü:** Die Zahl bei den Warnungen zählt diese Packungen mit, jede nur einmal; bei einem „Rückruf“ ist sie rot.
- **Bestand:** ein Hinweis über den Kennzahlen und ein Kennzeichen an der Zeile des Produkts, unter „Details“ auch an der Charge.
- **Push:** nach dem täglichen Abruf eine Nachricht über neue Treffer, mehrere zusammen in einer, auf Geräten mit Benachrichtigungen (Abschnitt 15).
- **Home Assistant und andere Programme:** die Zahl `recalled` (Abschnitte 18.2 und 23.2).
- **„Was koche ich?“** lässt diese Packungen aus; andere vom selben Produkt bleiben.

**Was zu tun ist:**

- **„Nicht betroffen“** blendet den Hinweis für diese Packungen auf allen Geräten aus, auch ohne Verbindung. Ändert das Portal die Meldung, kommt er wieder. „Wieder zeigen“ am Fuß der Seite holt Ausgeblendetes zurück.
- **„Entnehmen“** bucht die Packungen als entsorgt.

**Wann geprüft wird:** abends zwischen 17 und 19 Uhr, das erste Mal zwischen 8 und 21 Uhr, sobald etwas im Bestand ist; nach einem Fehler frühestens zwei Stunden später. Was dazwischen eingelagert wird, vergleicht der Server sofort mit der gespeicherten Liste. Klappt der Abruf zwei Tage lang nicht, sagt es die Seite Warnungen.

**Was nach außen geht:** ein Abruf am Tag an eine feste Adresse, für alle gleich. Das Portal sieht die Internetadresse des Anschlusses und „Stowly“ mit der Version. Kein Barcode, kein Name und kein MHD verlässt den Server. Erst wer den Link zur Meldung öffnet, ruft sie mit dem eigenen Gerät ab.

Technisch: [`integrationen.md`](integrationen.md), Abschnitt 15.

## Prüfliste für die Zielumgebung

Alles hier ließ sich auf dem Entwicklungsrechner nicht prüfen. Bitte der Reihe nach; hinter jedem Schritt steht, was zu sehen sein muss.

### A. Container auf Debian 13

| # | Schritt | Erwartet |
|---|---|---|
| A1 | `docker --version`, `docker compose version` | Docker Engine vorhanden, Compose in Version 2 oder neuer |
| A2 | Die Datei aus Abschnitt 3 als `docker-compose.yml` in einen leeren Ordner legen, dort `docker compose config` | zeigt die Datei ohne Fehler |
| A3 | `docker compose pull`, dann `docker image inspect xbitwinsdkx/stowly:latest --format '{{json .Config.Env}}'` | Das Image ist geladen. Seine Umgebung enthält nur `PATH`, `LANG`, `GPG_KEY`, `PYTHON_VERSION` und `PYTHON_SHA256`, keine Variable mit `STOWLY_`. |
| A4 | `docker compose up -d`, nach 40 Sekunden `docker compose ps` | Zustand `running (healthy)` |
| A5 | `curl -s http://127.0.0.1:8010/api/health` | JSON mit `"app":"stowly"` und `"configured":false`, solange es kein Passwort gibt |
| A6 | `curl -sI http://127.0.0.1:8010/` | `200`, `content-type: text/html` |
| A7 | `curl -sI http://127.0.0.1:8010/sw.js` | `200`, `content-type: text/javascript`, `cache-control: no-cache` |
| A8 | `docker compose exec stowly id` und `docker compose exec stowly ls -l /data` | `uid=10001(stowly)`; `stowly.sqlite3` gehört `stowly` |
| A9 | `docker compose logs stowly` | kein Traceback; beim ersten Start „Etikett-Vorlagen übernommen: package, zone" |
| A10 | Das Passwort in der App vergeben (`http://<IP des Rechners>:8010`, Abschnitt 19.2), dann anmelden: `curl -s -X POST http://127.0.0.1:8010/api/auth/login -H 'Content-Type: application/json' -d '{"password":"<Passwort>","device_name":"Prüfung"}'` | JSON mit `token` und `device`. Mit falschem Passwort: `401` und `invalid_password`. (Das Gerät „Prüfung" später in der App sperren.) |
| A11 | `docker compose restart`, danach A5 | antwortet wieder; das Gerät „Prüfung" steht noch in der Geräteliste (Daten überleben den Neustart) |
| A12 | `docker compose down`, `docker compose up -d`, danach A5 | wie A11: Das Volume bleibt |
| A13 | Vom Netz aus, ohne Proxy: `curl http://<IP des Rechners>:8010/api/health` von einem anderen Rechner | JSON mit `"app":"stowly"`: Die Datei öffnet 8010 und 8443 im Heimnetz. Mit `"127.0.0.1:8010:8010"` in der Datei dagegen **keine** Verbindung |
| A14 | In der Scan-Ansicht einen echten, noch unbekannten Barcode scannen (oder von Hand eingeben), dann `docker compose logs stowly \| grep "Open Food Facts"` | Im Dialog stehen nach ein, zwei Sekunden Name, Marke und Größe; im Log eine Zeile mit „gefunden" oder „unbekannt". Nach dem Einlagern hat das Produkt Name und Bild. „fehlgeschlagen (ConnectError)" hieße: Der Container kommt nicht ins Internet. |
| A15 | `docker compose stop` | endet binnen weniger Sekunden, ohne dass Docker nach 10 Sekunden hart beendet |
| A16 | `docker compose exec stowly python -m stowly --set-password`, ein neues Passwort zweimal eingeben; dann anmelden wie in A10, einmal mit dem alten, einmal mit dem neuen Passwort | Die Eingabe erscheint nicht; danach steht dort „Das Haushalts-Passwort ist neu gesetzt. …“. Ohne Neustart gilt nur noch das neue Passwort; das Gerät „Prüfung" bleibt angemeldet |
| A17 | Dasselbe als root: `docker compose exec -u root stowly python -m stowly --set-password` | Der Befehl weigert sich mit Exit-Code 2, ändert nichts und nennt den Aufruf mit `-u stowly` |

### B. Reverse Proxy

Variante Nginx Proxy Manager:

| # | Schritt | Erwartet |
|---|---|---|
| B1 | Auf einem Rechner im Heimnetz: `nslookup stowly.home` | die IP-Adresse des Proxys |
| B2 | Proxy Host nach Abschnitt 4.3 anlegen, „Cache Assets" aus | – |
| B3 | `https://stowly.home/api/health` im Browser | JSON mit `"app":"stowly"`, Schloss-Symbol ohne Warnung |
| B4 | `curl -sI https://stowly.home/sw.js` | `cache-control: no-cache` (der Proxy hat die Angabe nicht verändert) |
| B5 | `http://stowly.home` | leitet auf `https://` um |

Variante Tailscale:

| # | Schritt | Erwartet |
|---|---|---|
| B6 | `tailscale serve status` | zeigt die Weiterleitung auf `http://127.0.0.1:8010` |
| B7 | `https://<rechnername>.<tailnet>.ts.net/api/health` auf einem Gerät im Tailnet | JSON mit `"app":"stowly"`, gültiges Zertifikat |
| B8 | dieselbe Adresse von einem Gerät **außerhalb** des Tailnets | nicht erreichbar |

### C. Handys

Je einmal auf dem Android-Gerät und dem iPhone, über die HTTPS-Adresse:

| # | Schritt | Erwartet |
|---|---|---|
| C1 | Adresse im Browser öffnen (Android: Chrome, iPhone: Safari) | Anmeldeseite, keine Zertifikatswarnung |
| C2 | Als App installieren (Abschnitt 7) | Symbol auf dem Startbildschirm; Android: bitte notieren, ob „App installieren" oder nur „Zum Startbildschirm hinzufügen" angeboten wird |
| C3 | App vom Startbildschirm öffnen, anmelden | öffnet ohne Adressleiste; der Bestand erscheint |
| C4 | Scannen öffnen | Nachfrage nach der Kamera, danach Kamerabild |
| C5 | Flugmodus an, App schließen und neu öffnen | App startet und zeigt den Bestand |
| C6 | Im Flugmodus eine Packung einlagern, Flugmodus aus | die Änderung erscheint binnen einer Minute auf dem zweiten Gerät |
| C7 | Dasselbe Feld derselben Packung auf beiden Geräten ohne Netz ändern, dann beide ans Netz | beide zeigen danach denselben Wert: den der späteren Änderung |
| C8 | In der App: Einstellungen → Geräte | beide Handys mit Namen und „zuletzt gesehen" |
| C9 | Ein Gerät dort sperren | das gesperrte Gerät verlangt beim nächsten Abgleich die Anmeldung; seine Daten sind noch da |
| C10 | iPhone: die App acht Tage nicht öffnen, dann im Flugmodus öffnen | Bestand ist noch da (die installierte App verliert ihre Daten nicht) |

### D. Sicherung und Zurückspielen

Die Abläufe in der App prüft N; hier geht es um die Dateien auf dem Server, den eigenen Ordner und den Notweg.

| # | Schritt | Erwartet |
|---|---|---|
| D1 | In der App „Jetzt sichern" (Abschnitt 8.2), dann die neueste Sicherung herunterladen | Datei `stowly-JJJJ-MM-TT-HHMM.sqlite3.gz.age`, so groß wie in der Liste |
| D2 | Auf einem Rechner mit `age` und `sqlite3`: `age -d -i stowly-schluessel-….txt stowly-….sqlite3.gz.age \| gunzip > probe.sqlite3`, dann `sqlite3 probe.sqlite3 "PRAGMA integrity_check; SELECT COUNT(*) FROM packages;"` | `ok` und die Zahl der Packungen; `probe.sqlite3` danach löschen |
| D3 | Danach in der App eine Packung einlagern (sie fehlt in der Sicherung) | – |
| D4 | Diese Sicherung in der App zurückspielen (Abschnitt 8.3) | Vorschau mit Stand und Zahlen; nach dem Neustart lädt die Seite neu; `docker compose exec stowly ls -l /data` zeigt `stowly.sqlite3` im Besitz von `stowly` |
| D5 | Beide Handys öffnen | Sie gleichen ab und zeigen den Stand der Sicherung; die Packung aus D3 ist weg; niemand muss sich neu anmelden |
| D6 | Nur wer Schnappschüsse des Volumes zurückspielen will: `docker compose run --rm --no-deps stowly python -m stowly --new-dataset` | Ausgabe „Neue Kennung des Datenbestands: …"; nach dem Start holen beide Handys den Bestand neu |
| D7 | Nur mit Docker Compose: in der App zwei Schlüssel (Abschnitt 8.2), dann einen eigenen Ordner nach Abschnitt 8.1 einbinden (`- ./backups:/backups`, Ordner für Benutzer 10001), `docker compose up -d`, `docker compose logs stowly` | „Automatische Sicherung täglich um 03:30 nach /backups an 2 Schlüssel."; ist 03:30 heute vorbei, gleich danach „Sicherung geschrieben: stowly-….sqlite3.gz.age"; unter „Ordner“ zeigt die App `/backups` |
| D8 | `ls -l backups` auf dem Rechner | eine Datei `stowly-JJJJ-MM-TT-HHMM.sqlite3.gz.age` mit Rechten `-rw-------`, Besitzer 10001; keine `.tmp`-Datei |
| D9 | In der App „Einstellungen → Sicherung" | „Letzte gelungene" mit Uhrzeit und Größe, die gekürzten Schlüssel (`age1…`), „Nächster Versuch"; keine Warnung |
| D10 | Probe-Entschlüsselung nach 8.4 mit **jedem** geheimen Schlüssel | beide Male `SQLite format 3`; mit `sqlite3`: `ok` und die Zahl der Packungen |
| D11 | Eine Sicherung auf dem Notweg zurückspielen (8.4, samt `--new-dataset`) | Befehle laufen ohne Fehler; danach wie D5. Geräte, die erst nach der Sicherung angemeldet wurden, melden sich neu an |
| D12 | Mit dem eigenen Ordner aus D7: `sudo chown root:root backups`, in der App „Sicherung" ansehen und „Jetzt sichern"; danach wieder `sudo chown 10001:10001 backups` | „Der eigene Ordner wird nicht benutzt" mit dem Grund „… nicht beschreibbar (Benutzer 10001)"; „Jetzt sichern" schreibt nach `/data/backups`. Nach dem Zurücksetzen nimmt Stowly `/backups` wieder, ohne Neustart |
| D13 | Die Sicherungen an einen anderen Ort kopieren (Abschnitt 8.1, „Kopie außer Haus") | Die Kopie lässt sich wie in D10 öffnen |

### E. Aktualisieren

| # | Schritt | Erwartet |
|---|---|---|
| E1 | In der App „Jetzt sichern“, dann `docker compose pull`, `docker compose up -d` (Abschnitt 9.3) | neuer Container mit dem neuen Image, `healthy`; Bestand unverändert |
| E2 | App auf einem Handy öffnen | arbeitet weiter; zeigt gegebenenfalls, dass eine neue Version bereitsteht |
| E3 | Eine feste Version in die Zeile `image` schreiben, etwa `xbitwinsdkx/stowly:0.7.0`, dann `docker compose up -d` | `docker compose ps` zeigt das Image mit dieser Version; Bestand unverändert |
| E4 | Nur mit selbst gebautem Image: neu bauen wie in Abschnitt 12, den Namen in die Zeile `image`, `docker compose up -d` | neuer Container, `healthy`; Bestand unverändert |

### F. Druck am Server

| # | Schritt | Erwartet |
|---|---|---|
| F1 | Das Image selbst bauen wie in Abschnitt 12 (`docker build --build-arg STOWLY_BROTHER=1 …`) | Im zweiten Teil laufen `apt-get install fonts-dejavu-core libusb-1.0-0` und die drei `pip install` durch: die Sperrdatei (nur Wheels, darunter `pillow`, `pydantic_core`, `cryptography`, `cffi` und `pyrage` für `manylinux…_x86_64` bzw. `…_aarch64`), Druckdienst und Server („Successfully built stowly-print stowly-server", ohne Download), die Brother-Bibliothek („Building wheel for packbits", aber nirgends „Installing build dependencies"). Danach „Successfully uninstalled setuptools-78.1.1" und „No broken requirements found." |
| F2 | `docker compose exec stowly python -c "import stowly_print, pathlib; print(sorted(p.name for p in (pathlib.Path(stowly_print.__file__).parent / 'fonts').iterdir()))"` | `DejaVu-LICENSE.txt`, `DejaVuSans-Bold.ttf`, `DejaVuSans.ttf`, `DejaVuSansMono-Bold.ttf`; dieselben drei Schriften liegen als Rückfall unter `/usr/share/fonts/truetype/dejavu/` |
| F3 | Mit dem selbst gebauten Image aus F1: `docker compose exec stowly python -c "import brother_ql, usb; print('ok')"` | `ok`; mit dem fertigen Image dagegen ein `ModuleNotFoundError` |
| F4 | `docker compose logs stowly` nach dem Start | „Druckdienst unter /print bereit (boot_id …)"; „Schriften der Etiketten:“ nennt dreimal eine Datei unter `…/stowly_print/fonts/` (die mitgelieferten DejaVu-Schriften), nicht „eingebaut“; keine Meldung „Schrift … fehlt" |
| F5 | `docker compose exec stowly ls -l /data/print` | `jobs.sqlite3` und `images/`, beide im Besitz von `stowly` |
| F6 | In der App einen Drucker „am Server" mit dem Bild-Treiber anlegen, als Standarddrucker wählen, eine Packung einlagern | Etikett „gedruckt"; „Etikett ansehen" zeigt es mit echten Umlauten; auf dem zweiten Handy erscheint „gedruckt" nach dem nächsten Abgleich |
| F7 | `curl -s https://stowly.home/print/v1/health` (ohne Token) | `401` mit `"code":"unauthorized"` |
| F8 | `docker compose exec stowly sh -c 'echo hang > /data/print/images/simulate.txt'`, Packung einlagern, `docker compose restart`, Datei wieder entfernen | Das Etikett ist danach „unklar" (Druck unterbrochen), es entsteht kein Bild, nichts druckt nach |
| F9 | `docker compose stop` | endet binnen etwa 10 Sekunden, auch wenn gerade eine App auf ein Etikett wartet |
| F10 | Mit dem selbst gebauten Image: Netzwerkdrucker (Abschnitt 14.2) anlegen, Packung einlagern | Etikett kommt aus dem Drucker; in der App „gesendet" |
| F11 | Netzwerkdrucker ausschalten, „Verbindung prüfen" | nicht erreichbar (`offline`) |
| F12 | Nur USB: udev-Regel nach Abschnitt 14.3, die Compose-Datei nach Abschnitt 12 ergänzen, `docker compose up -d`, dann `docker compose exec stowly python -c "import usb.core; print([hex(d.idProduct) for d in usb.core.find(find_all=True, idVendor=0x04f9)])"` | die Produktnummer des Druckers, z. B. `['0x209b']` |
| F13 | Nur USB: Drucker mit `usb://04f9:209b` anlegen, Packung einlagern | „gedruckt" (am USB bestätigt der Drucker) |
| F14 | Nur USB: Drucker aus- und einschalten, wieder drucken | druckt; falls erst nach `docker compose restart`, bitte melden |
| F15 | Etiketten aus dem Gefrierschrank (DK-22212, vier Wochen bei −18 °C) mit beiden Handys scannen | haftet, QR-Code lesbar |

### G. Raspberry Pi

Die eigene Prüfliste in [`../pi/README.md`](../pi/README.md#prüfliste-am-gerät) (P bis V): Installation, Drucker, eigenes WLAN mit Umschalten und Reichweite, Zertifikat auf Android und iPhone, Direktdruck über HTTPS und HTTP, Seite des Druckdienstes, Schreibschutz.

### H. Content-Security-Policy

| # | Schritt | Erwartet |
|---|---|---|
| H1 | `curl -sI https://stowly.home/ \| grep -i content-security-policy` | die Vorgabe aus Abschnitt 13 (Proxy hat nichts verändert oder hinzugefügt) |
| H2 | Desktop-Chrome: App öffnen, Entwicklertools → Konsole, anmelden, Bestand, Einstellungen, Drucker, „Etikett ansehen", Scannen | keine Meldung „Content Security Policy" |
| H3 | Android (Chrome, per USB-Debugging an `chrome://inspect`) und iPhone (Safari, Web-Inspektor am Mac): Scannen mit Kamera, ein Etikett direkt zum Pi drucken | Kamera und Erkennung laufen, Druck geht; keine Meldung „Content Security Policy" |
| H4 | Ein iPhone mit iOS 15 oder älter, falls vorhanden: Scannen | Erkennung läuft; sonst Abschnitt 13 (`'unsafe-eval'` oder `STOWLY_CSP=off`) |
| H5 | `- STOWLY_CSP=off` unter `environment` der Compose-Datei, `docker compose up -d`, dann H1 | keine Kopfzeile mehr; danach die Zeile wieder löschen |

### I. Benachrichtigungen und Zeitzone

| # | Schritt | Erwartet |
|---|---|---|
| I1 | Den Kontakt für Push in der App eintragen (Abschnitt 15), vorher einmal `betrieb` (keine Adresse) | Die E-Mail-Adresse wird gespeichert; `betrieb` lehnt die App ab und nennt den Grund |
| I2 | Android, Chrome, HTTPS-Adresse: „Einstellungen → Dieses Gerät" → Benachrichtigungen einschalten, erlauben, „Testnachricht senden" | Die App meldet „Der Push-Dienst hat die Nachricht angenommen."; binnen Sekunden erscheint „Testnachricht" mit „Benachrichtigungen kommen auf diesem Gerät an."; Tippen öffnet die Einstellungen |
| I3 | iPhone (ab iOS 16.4), **installierte** App: dasselbe | wie I2. In Safari ohne Installation erklärt die App, dass es erst nach der Installation geht |
| I4 | Eine zweite Testnachricht sofort danach | „Bitte in … Sekunden erneut versuchen" (höchstens eine je 10 Sekunden) |
| I5 | Das Gerät unter „Geräte" abmelden, dann `docker compose exec stowly python -c "import sqlite3; print(sqlite3.connect('/data/stowly.sqlite3').execute('SELECT COUNT(*) FROM push_subscriptions').fetchone())"` | Das Abo des abgemeldeten Geräts ist weg |
| I6 | `docker compose logs stowly` nach den Testnachrichten | „Push an web.push.apple.com angenommen (201)" o. ä.; nie die volle Adresse eines Abos, nie ein Schlüssel |
| I7 | `- STOWLY_TIMEZONE=Mars/Olympus` unter `environment`, `docker compose up -d`, Log ansehen; danach zurück | „Konfigurationsfehler: STOWLY_TIMEZONE …", ohne den Wert; mit gültigem Namen startet der Server und nennt „Zeitzone des Servers: …" |
| I8 | Die Uhrzeit der Tagesnachricht in der App auf eine Viertelstunde von jetzt stellen; eine Packung einlagern, deren MHD in drei Tagen ist | Zur Uhrzeit (spätestens eine Minute danach) kommt auf jedem Gerät mit Benachrichtigungen „Neu bald fällig: … Insgesamt … bald, … abgelaufen."; Tippen öffnet die Warnungen. Im Log „Tagesnachricht: 1 Packung neu, angenommen bei … von … Abos." |
| I9 | Danach die Uhrzeit auf eine Viertelstunde später stellen | heute keine zweite Nachricht |
| I10 | Am nächsten Tag zur Uhrzeit, ohne dass etwas Neues bald fällig wurde | keine Nachricht; im Log „Tagesnachricht: nichts Neues."; in der App ist der letzte Lauf von heute |
| I11 | iPhone im Flugmodus über die Uhrzeit hinweg, danach wieder ans Netz | die Nachricht kommt nach dem Funkloch, einmal |
| I12 | Server zur Uhrzeit aus (`docker compose stop`), vor 21 Uhr wieder an, mit etwas Neuem | die Nachricht kommt gleich nach dem Start; nach 21 Uhr gestartet: an diesem Tag keine mehr |

### J. Einkaufsliste nach Bring! über Home Assistant

Mit der Liste, die ihr wirklich nutzt, oder mit einer Probe-Liste: Seit 0.4.0 hakt ein späterer Wechsel nichts mehr ab (17.5). Die Probe-Einträge danach in Bring! löschen, nach einem Wechsel auch in der alten Liste. Abgeglichen wird alle zwei Minuten; Bring! braucht in HA bis zu 90 Sekunden.

| # | Schritt | Erwartet |
|---|---|---|
| J1 | Abschnitt 17.2 durchgehen, mit einem eigenen HA-Benutzer **ohne** Administratorrechte | Log: „Home Assistant: Abgleich mit todo.… läuft."; in der App „verbunden" (Zustand `ok`). Sonst bitte melden, mit der Meldung aus der App. |
| J2 | In Stowly einen Eintrag „Milch Probe" anlegen | nach zwei bis vier Minuten in Bring! als „Milch Probe" mit der Spezifikation „Stowly" |
| J3 | Einen Mindestbestand setzen und unterschreiten (automatischer Eintrag „fehlt 2"), dann eine Packung einlagern | in Bring! mit „fehlt 2 · Stowly", danach „fehlt 1 · Stowly" |
| J4 | „Milch Probe" in Stowly abhaken | in Bring! unter „zuletzt gekauft" |
| J5 | Den Mindestbestand wieder erreichen (einlagern) | Der automatische Artikel verschwindet aus Bring!, ohne unter „zuletzt gekauft" zu stehen. |
| J6 | In Bring! einen Artikel „Kaffee Probe" anlegen, in Stowly einen Eintrag „kaffee probe" | Kein zweiter Artikel in Bring!; in der App zählt „in Bring!" den Eintrag mit. Den Eintrag in Stowly abhaken: In Bring! bleibt „Kaffee Probe" stehen. |
| J7 | Einen gespiegelten Artikel in der App von Bring! abhaken | nach einigen Minuten in Stowly erledigt; ein automatischer Eintrag kommt bis zum nächsten Einlagern nicht wieder |
| J8 | Einen gespiegelten Artikel in Bring! löschen | in Stowly erledigt, nach zwei Abgleichen (etwa vier bis sechs Minuten) |
| J9 | Einen in Stowly erledigten Eintrag wieder öffnen | Er geht nach zwei Minuten wieder nach Bring! (zurück aus „zuletzt gekauft" oder als neuer Artikel: bitte notieren, welches) |
| J10 | HA neu starten, während Einträge in Bring! stehen | In der App zeitweise „nicht erreichbar" oder „Liste nicht verfügbar"; danach „verbunden". Kein Eintrag in Stowly ist erledigt. |
| J11 | Den Token absichtlich verfälschen (in der App unter „Zugangs-Token" → „Ersetzen"); danach zurück | „Home Assistant lehnt den Token ab."; die Einkaufsliste in Stowly bleibt unverändert |
| J12 | Nur bei HA über https mit eigener Zertifizierungsstelle: Abschnitt 17.4; einmal ohne `STOWLY_HA_CA` | ohne: „… Zertifikat nicht vertraut, siehe STOWLY_HA_CA."; mit: „verbunden" |
| J13 | `docker compose logs stowly \| grep -i "home assistant"` | Wechsel des Zustands und erledigte Einträge, nie der Token und nie die Adresse von HA |

### K. Sensor für Home Assistant

| # | Schritt | Erwartet |
|---|---|---|
| K1 | Sensor-Token nach 18.1 in der App erzeugen, `curl` wie dort | JSON mit `state`, `today`, `expired`, `total`, `next`, `shopping`, den Listen und `message` |
| K2 | Dasselbe ohne Token und mit dem Token eines Geräts | beide Male 401 |
| K3 | Den Sensor-Token an `/api/devices` schicken | 401 |
| K4 | Das YAML aus der App oder die Schnipsel aus 18.2 in HA, HA neu starten | `sensor.stowly` mit der Zahl der bald ablaufenden Packungen und allen Attributen; die drei Vorlagen-Sensoren mit Werten |
| K5 | Die Automation „Stowly am Morgen" auf eine Minute von jetzt stellen | Der Satz wird vorgelesen. |
| K6 | Nur mit eigener Zertifizierungsstelle: 18.3 (`REQUESTS_CA_BUNDLE` im Container von HA, sonst `verify_ssl: false`) | Der Sensor bekommt Werte; im Log von HA kein Fehler zum Zertifikat. Bitte notieren, welcher Weg ging. |
| K7 | `curl` wie in 18.1, aber an `/api/ha/stock` | JSON mit `state`, `product_count`, `zones` (je Zone `name`, `count`, `products`) und `truncated` |
| K8 | Sensor und Karte aus 18.4 in HA, HA neu starten | `sensor.stowly_bestand` mit der Zahl der Packungen; die Karte zeigt je Zone eine Tabelle, abgelaufene Daten rot, bald fällige orange; im Log von HA keine Warnung zur Größe der Attribute |

### L. Updates über GitHub

| # | Schritt | Erwartet |
|---|---|---|
| L1 | Container per Mausklick (19.1), Schalter „Nach neuen Versionen suchen“ an, Updater-Container nach 19.3 anlegen | In der Einrichtung im Schritt „Updates“: „Updater-Container bereit, zuletzt …“; unter „Aktualisierung“ die installierte Version; in `update/updater` im Datenordner ein frisches `seen_at` |
| L2 | „Nach Updates suchen“, zweimal schnell hintereinander | Das erste Mal der Stand von GitHub; das zweite Mal der Hinweis, in einer Minute erneut zu suchen |
| L3 | Eine Vorabversion veröffentlichen (`vX.Y.Z-rc.1`, 9.4) | Das Image `:X.Y.Z-rc.1` liegt auf ghcr.io; die App bietet nichts an |
| L4 | Eine neue Version veröffentlichen (9.4) | Nach dem nächsten Suchen „Neue Version“ mit den Änderungen; eine Push-Nachricht „Stowly X.Y.Z ist verfügbar.“, nur einmal |
| L5 | „Update installieren“, Rückfrage bestätigen | „Angefordert“, dann „Wird installiert“, dann nach ein bis zwei Minuten „Aktualisiert auf X.Y.Z“; Bestand und Geräte unverändert; auf den Handys „Neue Fassung der App“ mit „Neu laden“ |
| L6 | In `update/` im Datenordner und in DSM beim Container `stowly` nachsehen | `before-<alt>-<zeit>.sqlite3`; der Container läuft mit dem Image der neuen Version, mit denselben Ports, Ordnern und derselben Umgebung |
| L7 | Eine Anforderung für eine Version, die es nicht gibt (von Hand: `update/request` mit `version=9.9.9`) | Nach einer Minute „gescheitert“: Das Image ließ sich nicht laden; die alte Version läuft weiter |
| L8 | Den Container `stowly-updater` elf Minuten lang anhalten, dann Einrichtung → Updates öffnen (eine schon offene Seite neu laden); danach den Container wieder starten | In der Einrichtung im Schritt „Updates“ statt „Updater-Container bereit, zuletzt …“ die Anleitung mit „Wartet auf den Updater“; nach dem Start nach wenigen Sekunden wieder „Updater-Container bereit, zuletzt …“. Unter „Aktualisierung“ nur bei einer neueren Version „Stowly X.Y.Z lässt sich nicht installieren“ („Der Updater auf dem Rechner meldet sich nicht …“) statt „Update installieren“ |
| L9 | Nur mit Docker Compose: den Befehl aus Einrichtung → Updates trotzdem ausführen (unter Debian vorher `sudo ln -s /usr/bin/docker /usr/local/bin/docker`, denn der Befehl ruft Docker dort auf, wie am NAS), nach einer Minute nachsehen, danach `docker rm -f stowly-updater` | Vor dem Löschen: `docker ps` zeigt `stowly-updater`, im Datenordner fehlt `update/updater`, und Einrichtung → Updates zeigt weiter „Wartet auf den Updater“ |

### M. Einrichtung per Mausklick und HTTPS durch Stowly (0.3.0)

| # | Schritt | Erwartet |
|---|---|---|
| M1 | In DSM: Image `xbitwinsdkx/stowly` über die Registrierung suchen und laden (19.1) | Die Suche findet es; der Download läuft durch |
| M2 | Container wie in 19.1 anlegen, ohne Umgebungsvariablen | Nach etwa 30 Sekunden „Wird ausgeführt“; im Ordner `docker/stowly` liegen `stowly.sqlite3`, `print/`, `tls/` |
| M3 | `http://<NAS>:8010` öffnen | „Willkommen bei Stowly“ statt der Anmeldung |
| M4 | Passwort vergeben (zweimal, mindestens 8 Zeichen) | Angemeldet, der Assistent öffnet sich; ein zweites Gerät, das jetzt die Seite öffnet, sieht die Anmeldung |
| M5 | Sichere Verbindung: Zertifikat am iPhone laden, Profil installieren, Vertrauen einschalten | Die App meldet „Dieses Gerät vertraut Stowly“; der Fingerabdruck in der App stimmt mit dem im Log des Containers überein |
| M6 | Name Constraints: in Safari eine Seite im Internet öffnen | Funktioniert wie vorher; die CA beglaubigt nur Adressen im Heimnetz (Einzelheiten [`integrationen.md`](integrationen.md), 11.2) |
| M7 | „Zur sicheren Adresse wechseln“, dort anmelden | `https://<NAS>:8443/einrichtung` ohne Warnung; der Assistent macht beim Drucker weiter |
| M8 | Drucker: Befehl am frischen Pi ausführen | Die App zeigt „Der Pi richtet sich ein …“, dann „Gekoppelt“; der Pi druckt ein Testetikett; „Verbindung prüfen“ gelingt am iPhone über HTTPS |
| M9 | Updates: Schalter ein, Updater-Container über den Aufgabenplaner anlegen (19.3) | „Updater-Container bereit“ nach wenigen Sekunden; in DSM ein Container `stowly-updater` |
| M10 | Benachrichtigungen: Kontakt eintragen, in der installierten App einschalten, Testnachricht | Die Testnachricht kommt an |
| M11 | Eine neue Version veröffentlichen, dann „Update installieren“ | Der Updater-Container tauscht den Container aus; „Aktualisiert auf X.Y.Z“; Daten, Ports, Ordner und Neustart-Regel bleiben; in DSM keine Reste wie `stowly-vorher` |
| M12 | Container in DSM neu starten | Stowly kommt mit denselben Zertifikaten zurück; kein neues Profil nötig |
| M13 | Compose-Installation mit Reverse Proxy auf 0.3.0 aktualisieren | Anmeldung mit dem bisherigen Passwort geht weiter; der Assistent öffnet sich nicht von selbst; unter Einstellungen → „Einrichtung und Zugang“ steht „Sichere Verbindung“ als erledigt, sobald die App über HTTPS läuft |
| M14 | Ab 0.5.1: „Update installieren“, dann noch während „wird installiert“ Einrichtung → Updates öffnen | Statt „Der Updater ist älter als Stowly: Befehl erneut ausführen.“ steht „Gerade läuft ein Update. Den Updater erst danach erneuern; der Befehl würde das Update abbrechen.“, ohne Befehl; nach „Aktualisiert auf X.Y.Z“ erscheinen Hinweis und Befehl |
| M15 | Den Updater danach mit dem Befehl aus Einrichtung → Updates erneuern (19.3) | „Updater-Container bereit“; der gelbe Hinweis verschwindet von selbst, etwa eine halbe Minute nachdem der neue Updater läuft, auch auf der offenen Seite; in DSM läuft `stowly-updater` mit dem Image der neuen Version |

### N. Sicherung und Home Assistant in der App (0.4.0)

Erst in einem Testcontainer (19.1), dann am eigenen Stowly. Home Assistant gegen eine Probe-Liste in HA (etwa „Local To-do"), nicht gegen die echte Bring!-Liste.

| # | Schritt | Erwartet |
|---|---|---|
| N1 | Im Assistenten (oder Einstellungen → Sicherung) „Schlüssel erzeugen", „Als Datei speichern", Haken „Ich habe ihn gesichert.", „Haushalts-Passwort" eingeben, „Schlüssel übernehmen"; vorher einmal mit falschem Passwort | Datei `stowly-schluessel-JJJJ-MM-TT.txt` mit `# public key: age1…` und dem geheimen Schlüssel; „Schlüssel übernehmen" geht erst nach dem Haken. Mit falschem Passwort „Das Haushalts-Passwort stimmt nicht.", das Paar bleibt stehen; mit richtigem steht der Schlüssel gekürzt in der Liste, und der geheime ist aus der Ansicht verschwunden. „Entfernen" fragt nicht nach dem Passwort |
| N2 | „Schlüssel prüfen" mit der Datei aus N1; dann mit einem fremden geheimen Schlüssel (etwa aus `age-keygen`); dann mit dem öffentlichen | „Der Schlüssel passt"; „Der Schlüssel passt nicht"; „Kein geheimer Schlüssel". Im Log des Servers nichts davon |
| N3 | Ohne zweiten Ordner unter „Ordner" nachsehen | `/data/backups`, mit dem Rat, einen zweiten Ordner einzubinden oder den Ordner wegzukopieren |
| N4 | „Jetzt sichern", gleich danach noch einmal | „Sicherung angelegt: stowly-….sqlite3.gz.age"; das zweite Mal „Jetzt sichern geht höchstens einmal je Minute"; im Assistenten ist „Sicherung" erledigt |
| N5 | Schalter „Automatische Sicherung" aus; nach einer Minute „Jetzt sichern" | „Aus: Stowly sichert nicht von selbst. …"; „Jetzt sichern" geht trotzdem; „Nächster Versuch" zeigt „–". Danach den Schalter wieder an |
| N6 | Eine Sicherung „Herunterladen", am Rechner `age -d -i stowly-schluessel-….txt stowly-….sqlite3.gz.age \| gunzip \| head -c 15` | `SQLite format 3` |
| N7 | Einen zweiten Ordner `/backups` in DSM einbinden (19.4), dann „Jetzt sichern" | „Ordner" zeigt `/backups` („Ein eigener Ordner, in DSM als /backups eingebunden"); die neue Sicherung liegt im zweiten Ordner |
| N8 | Denselben Ordner für Benutzer 10001 schreibgeschützt machen, „Sicherung" neu laden; danach wieder Schreibrecht | Hinweis „Der eigene Ordner wird nicht benutzt" mit dem Grund; „Jetzt sichern" schreibt nach `/data/backups`. Mit Schreibrecht nimmt Stowly `/backups` wieder, ohne Neustart |
| N9 | Eine Packung einlagern, dann Einstellungen → Sicherung → „Zurückspielen …" mit einer Sicherung von vorher: Datei, Schlüssel, „Prüfen", jetziges Passwort, „Einspielen" | Vorschau mit Stand und Zahlen; „Stowly startet neu …", nach unter einer Minute lädt die Seite neu; die Packung ist weg; Geräteliste und Anmeldungen wie vorher; die Testnachricht (Abschnitt 15) kommt weiter an |
| N10 | Dasselbe mit einem falschen Schlüssel, dann mit einem falschen Passwort | „Der Schlüssel passt nicht zu dieser Sicherung."; „Das Passwort stimmt nicht." Nichts ist eingespielt |
| N11 | Das zweite Handy öffnen | Es lädt den Bestand neu, ohne neue Anmeldung; die Packung aus N9 ist auch dort weg |
| N12 | „Rückgängig", Rückfrage bestätigen | Stowly startet neu; die Packung aus N9 ist wieder da; „Rückgängig gemacht am …", wieder mit „Rückgängig" |
| N13 | „Alte Datenbank löschen" | Die Zeile mit „Rückgängig" verschwindet; `/data/restore/previous.sqlite3` ist weg |
| N14 | Ein frischer Container (19.1, eigener Datenordner, andere Ports): „Aus einer Sicherung wiederherstellen" mit einer Sicherung und ihrem Schlüssel, Passwort aus der Sicherung, Gerätename | Nach dem Neustart ist das Gerät angemeldet; der Assistent beginnt mit „Sichere Verbindung"; der Bestand ist der aus der Sicherung |
| N15 | Danach Einstellungen → „Home Assistant und Bring!" (falls die Sicherung eine Verbindung aus der App hatte) | „Der Token für Home Assistant fehlt (steht in keiner Sicherung); bitte neu eintragen."; beim Sensor „Er fehlt (steht in keiner Sicherung) …". Neu eingetragen bzw. neu erzeugt läuft beides wieder |
| N16 | Das Zurückspielen über `http://` öffnen, bis zum Schlüssel | Hinweis „Unverschlüsselte Verbindung" |
| N17 | Home Assistant in der App einrichten (17.2): Adresse, Token, „Verbindung prüfen", Liste wählen, „Speichern" | „Verbindung zu Home Assistant steht; … gefunden."; die Listen mit der Zahl offener Einträge; nach dem Speichern ohne Neustart „verbunden"; im Log „Home Assistant: Abgleich mit todo.… läuft." und nirgends der Token |
| N18 | Nur die Adresse ändern (etwa die IP statt eines Namens), ohne Token | „Für eine neue Adresse braucht es den Token noch einmal." |
| N19 | Mit Einträgen in Bring! eine andere Liste wählen, „Speichern" | Rückfrage „Liste wechseln?"; danach ist in Stowly nichts erledigt, die offenen Einträge erscheinen in der neuen Liste, in der alten bleiben sie stehen |
| N20 | Am eigenen Stowly, wenn HA bisher über Umgebungsvariablen eingerichtet war: nach dem Umstieg (Kasten am Ende von Abschnitt 3) Adresse, Token und Liste in der App eintragen | „Verbindung prüfen" zeigt die Listen von HA; nach „Speichern" „verbunden“, ohne Neustart |
| N21 | „Sensor-Token erzeugen", das YAML in HA übernehmen, HA neu starten; dann „Neu erzeugen" | Der Sensor hat Werte (wie K4); nach „Neu erzeugen" bekommt HA mit dem alten Token 401, bis das neue YAML drin ist |
| N22 | „Entfernen" beim Sensor-Token, dann `curl` wie in 18.1 | 503 mit „Der Sensor ist auf diesem Server nicht eingerichtet …" |

### O. Etiketten gestalten, Produktdaten und Druckerkarte (0.5.0)

Erst in einem Testcontainer (19.1) mit einem Drucker am Server mit Bild-Treiber, dann am eigenen Stowly mit dem Pi. Schmale und gestanzte Rollen erst, wenn so eine Rolle da ist.

| # | Schritt | Erwartet |
|---|---|---|
| O1 | Drucker → Abschnitt „Etiketten" → „Etiketten gestalten", ohne etwas zu ändern | Papier „62 mm endlos"; die Vorschau zeigt die Etiketten wie bisher; „Speichern" und „Verwerfen" gehen erst nach einer Änderung |
| O2 | Reiter „Packung": Länge 40 mm, QR-Code rechts und groß (seit 0.8.0: „Lage“ rechts, „Größe“ weit nach oben), ein Feld mit den Pfeilen verschieben, „Zone" an | Die Vorschau folgt kurz nach jeder Änderung; passt etwas nur verkleinert oder gekürzt, steht es darunter |
| O3 | Felder anschalten und vergrößern, bis es nicht mehr passt; „Speichern" | Ein Satz wie „Für so viele Felder ist das Etikett zu kurz: ein Feld weglassen, kleiner wählen oder länger machen."; gespeichert ist nichts |
| O4 | Eine passende Gestaltung „Speichern", dann an einem zweiten Gerät abgleichen und dort ein Etikett drucken | Beide Geräte drucken die neue Gestaltung; ein Etikett, das vorher schon unterwegs war, bleibt, wie es war |
| O5 | „Probedruck" mit einer Packung aus dem Bestand | Das Etikett entspricht der Vorschau; am Testcontainer liegt das PNG des Bild-Treibers in der Größe des Papiers |
| O6 | Papier „29 mm endlos", Länge 62 mm, Probedruck am Bild-Treiber | Die Vorschau liegt quer, wie man das Etikett liest; das PNG ist gedreht (306 × 732 Pixel) |
| O7 | Papier „62 × 29 mm gestanzt", Probedruck am Bild-Treiber | PNG mit 696 × 271 Pixeln |
| O8 | Eigenes Stowly, Pi noch mit Druckdienst 0.4.0: 62 mm endlos, Länge 40 mm, Probedruck am QL-570 | Druckt wie gestaltet |
| O9 | Eigenes Stowly, Pi noch mit 0.4.0: Papier „29 mm endlos" speichern und ein Etikett anfordern | Es bleibt ausstehend: „Der Druckdienst auf dem Pi ist zu alt für dieses Papier. Neu koppeln aktualisiert ihn."; die Druckerkarte zeigt „Druckdienst 0.4.0 kann dieses Papier nicht" mit „Neu koppeln" |
| O10 | Den Pi neu koppeln („Vorhandenen Drucker übernehmen"), dann „Verbindung prüfen"; mit Papier „29 mm endlos" bei eingelegter 62-mm-Rolle drucken; danach „Auf Vorgabe zurücksetzen" | Druckdienst 0.5.0, „Rolle: 62 mm endlos" in der Karte; der Druck endet mit „Eingelegt: 62 mm endlos; das Etikett braucht 29 mm endlos.", und es kommt nichts aus dem Drucker; nach dem Zurücksetzen druckt er wieder |
| O11 | QL-570 ausschalten, „Verbindung prüfen"; einschalten, noch einmal | Gelb „Der Pi antwortet, der Drucker nicht." mit dem Rat, ihn einzuschalten und das USB-Kabel zu prüfen; danach grün „Drucker bereit." |
| O12 | „Produkt bearbeiten" an einem offline angelegten Produkt mit Barcode, „Online abfragen" | Name, Marke, Größe und Bild „jetzt" und „Open Food Facts" nebeneinander, abweichende vorgehakt; Quelle „Daten von Open Food Facts (ODbL)" |
| O13 | „Übernehmen", dann „Speichern" | Felder und Bild sind gespeichert; ein zweites Gerät zeigt das Bild nach dem Abgleich |
| O14 | Gleich noch einmal „Online abfragen" | „Open Food Facts bremst gerade; in einer Minute noch einmal." |
| O15 | Ein Produkt ohne Barcode oder nur mit ladeninternem Code (beginnt mit 2); dann eines mit Barcode, aber offline | Kein Knopf; offline ist er gesperrt und sagt warum |

### P. Was koche ich? (0.6.0)

Am eigenen Stowly oder in einem Testcontainer (19.1), mit Bestand. Den API-Schlüssel trägt der Anwender selbst ein (21.2); er erscheint nie im Chat, in einem Log oder einem Bildschirmfoto.

| # | Schritt | Erwartet |
|---|---|---|
| P1 | „Was koche ich?“ öffnen, am PC über die Seitenleiste, am Handy über das Menü | Zwei bis drei Zutaten vorgewählt, das Dringendste zuerst, als kurze Begriffe („Spaghetti“ statt Marke und Größe) |
| P2 | Einen Begriff antippen und ändern, eine Zutat aus dem Vorrat dazunehmen; „Bei Cookidoo suchen“, dann „Bei Chefkoch suchen“ | Beide öffnen in einem neuen Tab eine Suche mit genau diesen Begriffen, auch mit Umlauten (etwa „Kürbis“); am iPhone auch aus der installierten App |
| P3 | Warnungen → „Was koche ich daraus?“ | Die Seite öffnet mit dieser Zutat vorgewählt |
| P4 | Ohne Schlüssel: den Teil „Vorschläge von Claude“ ansehen | Ein Hinweis mit Link zu Einstellungen → „KI-Vorschläge“; die Such-Links gehen |
| P5 | Einstellungen → „KI-Vorschläge“: Schlüssel eintragen, „Speichern“, „Prüfen“ | „gesetzt“, nie der Schlüssel; „Prüfen“ meldet Erfolg; in der Console von Anthropic keine Kosten dafür |
| P6 | Wunsch „vegetarisch, schnell“, Opus 5.5, „Vorschläge von Claude“ | Fortschritt mit Sekunden, nach etwa 15 bis 45 Sekunden drei Karten: Titel, Zeit, Kurzbeschreibung, „Aus dem Vorrat“ mit MHD, „Fehlt“, Zubereitung zum Aufklappen, „Ähnliches bei Cookidoo“ und „… bei Chefkoch“, Hinweis „Allergene und Haltbarkeit selbst prüfen“; kein Gericht mit Fleisch oder Fisch |
| P7 | Dasselbe mit Sonnet 5.5 und mit Haiku 5.5 | Je drei Karten; Antwortzeit und Kosten in der Console notieren |
| P8 | Auf einer Karte „Fehlendes auf die Einkaufsliste“ | Die angehakten Zutaten stehen auf der Einkaufsliste, ohne Doppelte; ein zweites Gerät sieht sie nach dem Abgleich; mit Home Assistant stehen sie nach höchstens zwei Minuten in Bring! |
| P9 | Gleich noch einmal „Vorschläge von Claude“ | Ein Satz mit der Wartezeit (30 Sekunden je Gerät); danach geht es, und „heute n von 20“ zählt mit |
| P10 | Während Claude überlegt, die Seite verlassen und zurückkehren | Der Fortschritt und dann das Ergebnis erscheinen wieder |
| P11 | Stowly neu starten (Container anhalten und starten), dann Einstellungen → „KI-Vorschläge“ | „heute n von 20“ steht wie vor dem Neustart |
| P12 | Offline (Flugmodus) die Seite öffnen | Die Such-Links gehen (die Rezeptseiten brauchen dann Netz); der Teil zu Claude sagt, dass er offline nicht geht |
| P13 | Log des Servers ansehen | Je Anfrage Modell, Tokens und Kennung der Anfrage; kein Produktname, kein Wunsch, kein Schlüssel |
| P14 | Arbeitsspeicher des Containers (DSM: Container → Übersicht) vor und während einer Anfrage | Messwert notieren; das SDK von Anthropic wird erst bei der ersten Anfrage geladen |
