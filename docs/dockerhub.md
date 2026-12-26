---
short_description: "Lagerverwaltung für Lebensmittel: Etiketten mit QR-Code, Scan am Handy, offline, MHD-Warnungen"
---

# Stowly

Selbst gehostete Lagerverwaltung für Lebensmittel. Jede Packung bekommt beim Einlagern ein Etikett mit QR-Code, wird per Handy ein- und ausgebucht und steht mit ihrem Mindesthaltbarkeitsdatum in der Bestandsliste. Die App läuft im Browser, funktioniert im Keller auch ohne Netz und gleicht ab, sobald der Server wieder erreichbar ist. Die Oberfläche ist deutsch.

- **Bestand:** nach Produkt und Zone, mit Warnungen vor dem Ablauf und einer Einkaufsliste mit Mindestbestand
- **Rückrufe:** täglicher Abgleich des Bestands mit den Meldungen von lebensmittelwarnung.de, gerechnet auf dem eigenen Server
- **Etiketten:** Druck auf Brother QL über einen Raspberry Pi als Druckstation
- **Was koche ich?** Rezeptsuche bei Cookidoo und Chefkoch mit Zutaten aus dem Vorrat, auf Wunsch mit Vorschlägen von Claude (eigener API-Schlüssel von Anthropic)
- **Dazu:** Benachrichtigungen, verschlüsselte Sicherung, Home Assistant mit Bring!, HTTPS ohne Reverse Proxy

Quelltext, Anleitung und die Änderungen je Version: <https://github.com/xBitwinSDKx/stowly>

## Start mit Docker Compose

Stowly braucht einen Rechner mit x86-64 (amd64) und Docker, am besten mit fester IP-Adresse im Heimnetz. Diese Datei als `docker-compose.yml` speichern:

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

Dann im selben Ordner starten:

```
docker compose up -d
```

Mit dem älteren `docker-compose` (ab 1.27, etwa auf Synology DSM 6.2) heißt der Befehl `docker-compose up -d`. Auf einer Synology geht es auch ohne Kommandozeile; die Anleitung steht im Repository.

Danach `http://<IP-Adresse des Rechners>:8010` im Browser öffnen, etwa `http://192.168.1.10:8010`. Wer die Seite zuerst öffnet, vergibt das Passwort für den Haushalt: am besten gleich nach dem Start. Der Einrichtungsassistent führt dann durch sichere Verbindung, Drucker, Sicherung, Updates, Benachrichtigungen und Home Assistant; jeder Schritt lässt sich überspringen.

Stowly ist für das Heimnetz gebaut: Die Ports nicht ins Internet freigeben.

## Einstellungen

Fast alles stellt man in der App ein: Passwort, Sicherung, Benachrichtigungen, Updates, Home Assistant und den Schlüssel für die Vorschläge von Claude. Als Umgebungsvariablen liest Stowly nur diese fünf. In der Compose-Datei steht die erste; jede weitere kommt als eigene Zeile unter `environment` dazu, etwa `- STOWLY_OFF_ENABLED=0`:

| Variable | Bedeutung | Vorgabe |
|---|---|---|
| `STOWLY_TIMEZONE` | Zeitzone für „heute“ und alle Uhrzeiten, als IANA-Name | `Europe/Berlin` |
| `STOWLY_OFF_ENABLED` | Namen und Bilder gescannter Produkte bei Open Food Facts nachschlagen. Dabei gehen die Barcodes unbekannter Produkte dorthin. `0` schaltet es ab, ebenso den täglichen Abruf der Rückrufe bei lebensmittelwarnung.de; der geht auch einzeln in der App aus und verrät nichts vom Bestand. | `1` |
| `STOWLY_LOG_LEVEL` | wie ausführlich das Protokoll ist; `debug` zeigt bei der Fehlersuche mehr | `info` |
| `STOWLY_CSP` | ersetzt die Regel, was der Browser laden darf (Content-Security-Policy); `off` schaltet sie ab | die eingebaute Regel |
| `STOWLY_HA_CA` | Pfad im Container zur eigenen Zertifizierungsstelle, falls Home Assistant über HTTPS mit eigenem Zertifikat läuft, etwa `/data/ha-ca.pem` | die Zertifizierungsstellen des Systems |

Andere Variablen mit dem Anfang `STOWLY_` nennt das Protokoll beim Start. Gab es eine davon bis 0.6.1 und fiele ohne sie still etwas aus, startet Stowly nicht und sagt, was zu tun ist, etwa wo der Wert jetzt in der App steht. Ein vergessenes Passwort setzt `docker compose exec stowly python -m stowly --set-password` neu, ohne Neustart.

## Ports und Daten

| Angabe | Bedeutung |
|---|---|
| `8010` | die Web-App über HTTP |
| `8443` | die Web-App über HTTPS, mit einem Zertifikat aus Stowlys eigener Zertifizierungsstelle. Scannen mit der Kamera, der Betrieb ohne Netz und die Installation als App verlangen HTTPS; der Assistent zeigt, wie die Geräte dem Zertifikat vertrauen. |
| `/data` | alles, was Stowly speichert: Datenbank, Bilder, Zertifikate und Sicherungen |

Die Sicherungen liegen damit im selben Volume wie die Daten: regelmäßig eine herunterladen oder einen zweiten Ordner dafür einbinden (Anleitung im Repository). `docker compose down -v` löscht das Volume samt Sicherungen. Zertifikate und Tokens stehen in keiner Sicherung; bei einem Umzug deshalb das ganze Volume mitnehmen.

## Aktualisieren

Mit dieser Compose-Datei wird von Hand aktualisiert; die App meldet neue Versionen. Vorher in der App unter Einstellungen → Sicherung „Jetzt sichern“ wählen und die Sicherung herunterladen; dafür muss die Sicherung eingerichtet sein. Dann:

```
docker compose pull
docker compose up -d
```

Wer den Container per Mausklick angelegt hat, etwa in Synology DSM, aktualisiert per Knopf: „Update installieren“ in der App, ausgeführt vom Updater-Container, dessen Befehl der Schritt „Updates“ im Assistenten zeigt. Mit dieser Compose-Datei den Updater-Container nicht anlegen.

## Tags

- `latest`: die neueste fertige Version
- `X.Y.Z`: eine feste Version, etwa `0.6.1`
- `X.Y.Z-rc.N`: Vorabversionen zum Ausprobieren

Das Image gibt es für `linux/amd64`; der Server läuft darin ohne root als Benutzer 10001. Die Brother-Bibliothek (GPL-3.0) ist nicht enthalten: Einen Brother-Drucker, den der Server selbst anspricht (am USB oder im Netzwerk), gibt es nur mit einem selbst gebauten Image. Der Druck über den Raspberry Pi braucht das nicht.
