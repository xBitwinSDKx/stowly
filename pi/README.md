# Raspberry Pi als Druckserver im Keller

Der Pi steht beim Etikettendrucker und nimmt Etiketten direkt vom Handy an, über HTTPS (Port 8443) und HTTP (Port 8080). Er bleibt im Heim-WLAN oder spannt im Keller ein eigenes WLAN ohne Internet auf (`https://10.71.83.1:8443`); dann hat er keine Verbindung zum Server und keine Uhr, und den Zustand von Pi und Drucker bringt das Handy beim nächsten Abgleich mit. Seit Stowly 0.3.0 koppelt man ihn mit einem Befehl (Abschnitt „Der einfache Weg"). Protokoll: [`../docs/etiketten.md`](../docs/etiketten.md), Hintergrund: [`../docs/recherche.md`](../docs/recherche.md), Abschnitte 3 bis 8.

> **Stand: teilweise am Gerät geprüft (14.11.2026).** Auf einem Raspberry Pi 5 mit Raspberry Pi OS Lite (64-bit, Trixie) und einem Brother QL-570 am USB liefen:
> - `install.sh` zweimal (Erstinstallation und Aktualisierung)
> - der Probedruck
> - der Direktdruck aus der App über HTTP, von einem PC im Heimnetz aus (`http://localhost:…` als Ursprung)
>
> Dabei fiel ein Fehler auf und ist behoben: Wegen `ProtectSystem=strict` meldete der Dienst „Speicher nur lesbar", obwohl die Karte beschreibbar war.
>
> Am 12.12.2026 gemeldet, auf einem Raspberry Pi Zero W mit Raspberry Pi OS Lite (32-bit, Trixie) und einem Brother QL-600 mit 29-mm-Rolle:
> - `install.sh` über den Kopplungsweg, zweimal
> - die Erkennung des QL-600 beim Koppeln (ab Stowly 0.7.1)
> - der Direktdruck aus der App über HTTPS, mit einem Zertifikat aus einer eigenen CA statt der von Stowly
>
> Noch nicht am Gerät ausprobiert sind:
> - der Access Point
> - HTTPS mit dem Zertifikat von Stowly vom Handy
> - der Schreibschutz
> - der QL-800
>
> Bitte beim Aufsetzen die [Prüfliste](#prüfliste-am-gerät) abhaken und Abweichungen melden.

## Was hier liegt

| Datei | Wofür |
|---|---|
| `install.sh` | installiert den Druckdienst als Systemdienst (braucht Internet) |
| `access-point.sh` | macht das WLAN des Pi zum Access Point (danach kein Internet mehr) |
| `overlay.sh` | schaltet den Schreibschutz der SD-Karte ein und aus |
| `make-cert.sh` | Zertifikat für HTTPS auf die IP-Adresse des Pi (auf jedem Rechner mit bash) |
| `stowly-print.example.toml` | Beispiel der Konfiguration (Abschnitt [Konfiguration](#konfiguration)) |
| `stowly-print.service`, `99-stowly-brother.rules`, `journald-stowly.conf` | Systemdienst, udev-Regel, Grenzen des Journals; spielt `install.sh` ein |

Die Skripte werden mit `sudo bash pi/…` aufgerufen; sie brauchen dafür kein Ausführungsrecht.

## Einkaufsliste

| Was | Hinweis |
|---|---|
| Raspberry Pi Zero 2 W (der Zero W geht auch) | Der Zero 2 W startet schneller und hat keine Sonderfälle der alten Prozessorarchitektur |
| Netzteil 5 V, mindestens 2,5 A, Micro-USB | Der Zero kann Unterspannung nicht melden; ein schwaches Netzteil zeigt sich nur in seltsamen Fehlern |
| microSD-Karte, 16 bis 32 GB, „High Endurance" oder A1 | |
| USB-OTG-Adapter (Micro-USB-Stecker auf USB-A-Buchse) | für das Druckerkabel |
| Brother QL-800 (USB) | alternativ QL-820NWBc; den kann auch der Server über das Netz ansprechen. Der ältere **QL-570** (nur USB) geht ebenso, am Pi 5 geprüft; der **QL-600** (nur USB) auch, am Gerät noch nicht geprüft. |
| Endlosrollen 62 mm: DK-22205 (Papier, Regal), DK-22212 (Folie, Gefrierschrank) | Etiketten werden auf 29 mm geschnitten. Seit 0.5.0 gehen auch andere Brother-Rollen bis 62 mm, endlos und gestanzt; das Papier wählt der Haushalt in der App (Drucker → „Etiketten gestalten“) |
| zum Einrichten: Rechner mit SD-Kartenleser und Raspberry Pi Imager, Heim-WLAN mit Internet | nur für die Installation |

**Raspberry Pi 5** statt Zero (am 14.11.2026 geprüft):
- Raspberry Pi OS Lite **64-bit** nehmen.
- Der Drucker kommt direkt an eine USB-A-Buchse, ohne OTG-Adapter.
- Netzteil: das offizielle mit 27 W, USB-C.
- Alles Weitere gilt unverändert.

Führt ein Netzwerkkabel in den Keller, geht es einfacher: ein gewöhnlicher WLAN-Access-Point dort, und der Server druckt direkt auf einen Netzwerkdrucker ([`../docs/betrieb.md`](../docs/betrieb.md), Abschnitt 14).

## Der einfache Weg: koppeln (seit Stowly 0.3.0)

Läuft Stowly mit HTTPS durch Stowly selbst ([`../docs/betrieb.md`](../docs/betrieb.md), Abschnitt 20), richtet sich der Pi mit einem einzigen Befehl ein. Zertifikat, Token und erlaubte Adressen bekommt er von Stowly, und der Drucker erscheint von selbst in der App.

1. **SD-Karte** wie in Abschnitt 1 beschreiben: Hostname, der mit `stowly` beginnt (etwa `stowly-pi`; nur dann bekommt der Pi ein Zertifikat auch für `<hostname>.local`), Benutzer, **Heim-WLAN**, SSH an. Den Drucker per USB anschließen und den Pi einschalten.
2. **Befehl holen:** In Stowly im Einrichtungsassistenten beim Schritt „Drucker" oder unter Drucker → „Raspberry Pi koppeln" einen Code erzeugen. Die App zeigt einen fertigen Befehl wie

   ```
   curl -fsSL http://192.168.1.10:8010/api/pi/install.sh | sudo sh -s -- ABCD-EFGH
   ```

   Der Code gilt 30 Minuten und nur einmal. Soll ein schon angelegter Drucker bleiben (etwa ein von Hand eingerichteter Pi), dort „vorhandenen Drucker übernehmen" wählen.
3. **Auf dem Pi ausführen:** am PC mit `ssh <benutzer>@stowly-pi.local` anmelden, den Befehl einfügen, das Passwort für `sudo` eingeben.
   - Der Pi meldet sich sofort bei Stowly; die App zeigt „Der Pi richtet sich ein …".
   - Er installiert, was fehlt (beim ersten Mal einige Minuten), und erkennt das Modell des Druckers.
   - Er erzeugt seinen Schlüssel selbst. Dieser verlässt den Pi nie; Stowly signiert nur den Antrag.
   - Er druckt ein Testetikett.
4. **In der App:** „Gekoppelt", der Drucker ist da und, falls es noch keinen gab, der Standarddrucker. „Verbindung prüfen" zeigt, dass das Handy ihn erreicht.

Wer dem Befehl nicht blind trauen will, lädt das Skript erst und liest es: `curl -fsSL http://<NAS>:8010/api/pi/install.sh -o stowly-install.sh`, `less stowly-install.sh`, dann `sudo sh stowly-install.sh <CODE>`. Der Befehl läuft absichtlich über HTTP im Heimnetz: Vor dem Koppeln vertraut der Pi der CA von Stowly noch nicht.

Stowly signiert nur eine Adresse, unter der es den Pi geprüft hat: Während des Koppelns fragt es ihn unter seiner gemeldeten Adresse auf Port 8080 nach einem Nachweis für genau diesen Antrag (seit 0.3.1, [`../docs/sync-protokoll.md`](../docs/sync-protokoll.md), 11.8). So klappt das Koppeln auch hinter Docker auf DSM, wo jede Anfrage scheinbar aus dem Netz von Docker kommt. Den Nachweis liefert der Pi selbst; sein Druckdienst ruht dafür einige Sekunden und startet danach wieder. Port 8080 des Pi muss für Stowly also erreichbar sein. Wechselt die IP-Adresse des Pi später, neu koppeln.

Was `install.sh --pair` darüber hinaus tut: Es installiert nur fehlende Pakete (auch beim Weg von Hand), die Brother-Bibliothek nur, wenn die festgelegten Versionen fehlen, und wartet, falls beim ersten Start noch ein anderes apt läuft. Die Kopplung selbst erledigt `/opt/stowly-print/venv/bin/python -m stowly_print pair --server <Adresse> --code <CODE>`, die Probe danach `… -m stowly_print selftest` (HTTP; HTTPS, mit dem Zertifikat von Stowly gegen `ca.crt`, mit einem eigenen gegen die Adressen der App; die eingelegte Rolle; Testetikett; `--no-test-print` ohne Druck). Beide lassen sich auch von Hand aufrufen. Ob deine Geräte der CA trauen, prüft der Selbsttest nicht; dafür „Verbindung prüfen“ in der App. `--model` gilt nur, wenn das Koppeln für den eingetragenen Drucker kein Modell erkennt: kein Brother am USB, ein Brother mit unbekannter Produktnummer, den die Adresse anspricht, oder bei einer neuen Konfiguration eine `--address`, die keinen Brother am USB anspricht (etwa `tcp://…`). Spricht die Adresse einer bisherigen Konfiguration den Brother am USB nicht an, bleibt ihr Modell, auch gegen `--model`. Ebenso, wenn ihn ein anderer Eintrag gezielter anspricht, etwa mit `usb://04f9:209b` gegenüber `usb://04f9`. Spricht die Adresse mehrere Brother am USB an, nennt das Koppeln Adressen, die je einen davon ansprechen; sind es verschiedene Modelle, bekommt der Drucker keins davon: Eine bisherige Konfiguration behält ihres, eine neue bekommt `--model` (Vorgabe `QL-800`). `--address` gilt nur für eine neue Konfiguration; danach zählt die Adresse in der Konfiguration.

**Neu koppeln** mit demselben Befehl und einem neuen Code, etwa bei neuer IP-Adresse, nach einem Druckertausch oder bevor das Zertifikat von Stowly nach 825 Tagen abläuft; die App warnt 60 Tage vorher. Ein eigenes Zertifikat (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)) lässt neu koppeln stehen; wann es abläuft, bestimmt deine CA. Token und Drucker samt Namen bleiben. Erkennt das Koppeln den Drucker am USB, trägt es dessen Modell beim ersten Brother mit Adresse am USB ein (den QL-600 ab Stowly 0.7.1); jeder andere Drucker der Konfiguration behält seines, auch ein Brother im Netz. Nach einem Tausch muss der neue dafür eingeschaltet am Pi hängen; hängt auch der alte noch dort und spricht die Adresse beide an (`usb://04f9`), bleibt das Modell, und das Koppeln nennt die Adressen der beiden (seit 0.8.0). Nennt die Adresse ein bestimmtes Modell oder Gerät (Produkt- oder Seriennummer, etwa `usb://04f9:2028` vom alten QL-570) und hängt ein anderer Brother am USB, bleiben Modell und Adresse, und das Koppeln nennt am Ende, was einzutragen ist (seit 0.8.0). Steckt der Brother am USB im Editor-Lite-Modus, sagt das Koppeln nur das; dann den Modus ausschalten (Abschnitt 5) und noch einmal koppeln, damit es Modell und Adresse prüft. Ist der Pi schon Access Point (Abschnitt 6), erreicht er Stowly nicht. Mit Schreibschutz (Abschnitt 9) hält das Koppeln seit 0.8.0 an, bevor es den Code einlöst oder etwas schreibt, und nennt den Weg; bis 0.7.x schrieb es in den Arbeitsspeicher, und nach dem nächsten Neustart galt wieder die alte Kopplung. Dann in dieser Reihenfolge (was nicht eingerichtet ist, entfällt): `sudo bash /opt/stowly-print/pi/overlay.sh off`, neu starten; `sudo bash /opt/stowly-print/pi/access-point.sh --remove`, neu starten; koppeln; `access-point.sh` mit denselben Angaben wie beim Einrichten, neu starten; zuletzt `overlay.sh on`, neu starten.

Der Access Point (Abschnitt 6), der WLAN-QR-Code (8) und der Schreibschutz (9) gehen nach dem Koppeln wie unten beschrieben; die Skripte liegen dann unter `/opt/stowly-print/pi/`. Die Abschnitte 2 bis 5 und 7 sind der Weg von Hand, für Stowly hinter einem eigenen Reverse Proxy oder zum Nachvollziehen.

## Wer wem vertrauen muss

Beim Direktdruck spricht das Gerät den Pi selbst an, an Stowly vorbei. Daraus folgt:

- **Nur Geräte, die direkt drucken,** müssen der Zertifizierungsstelle (CA) hinter dem Zertifikat des Pi trauen: nach dem Koppeln der CA von Stowly (`http://<NAS>:8010/api/setup/ca.crt`, [`../docs/betrieb.md`](../docs/betrieb.md), Abschnitt 20.3), mit einem eigenen Zertifikat deiner CA. Ein Gerät, das nie direkt druckt, braucht für den Pi keine.
- **Ein Reverse Proxy vor Stowly ändert daran nichts.** Sein Zertifikat gilt für die App, nicht für den Pi; der Pi bekommt beim Koppeln trotzdem eines der CA von Stowly. Trauen deine Geräte schon einer eigenen CA, kann der Pi auch eines von ihr nutzen (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)).
- **Die http-Adresse des Pi hilft einer App über HTTPS kaum:** Der Browser blockt sie als „Mixed Content“. Ausnahme ist Chrome ab Version 142 mit der Erlaubnis fürs lokale Netz; er fragt einmal je Ursprung. Sonst bleibt „Über die Seite des Druckers drucken“ (`http://<Pi>:8080/p`, Abschnitt 7).

## Eigenes Zertifikat

Seit 0.8.0 kann der Pi statt des Zertifikats von Stowly eines deiner eigenen CA nutzen, etwa der CA, der deine Geräte schon trauen. Neu koppeln lässt es dann stehen.

1. **Schlüssel und Antrag auf dem Pi erzeugen,** damit der Schlüssel den Pi nie verlässt; je Adresse, unter der die App den Pi anspricht, ein `--ip` oder `--dns` (nach dem Koppeln nennt `cert` sie):

   ```
   bash /opt/stowly-print/pi/make-cert.sh csr --ip 192.168.1.20 --dns stowly-drucker.local
   ```

   Das legt `stowly-zertifikat/pi.key` und `stowly-zertifikat/pi.csr` an.
2. **Den Antrag bei deiner CA unterschreiben lassen,** auf dem Rechner, auf dem sie liegt: mit `subjectAltName` für jede Adresse des Pi, `extendedKeyUsage = serverAuth` (Geräte von Apple verlangen das) und höchstens 825 Tagen. Den Schlüssel der CA nie auf den Pi legen. Gibt es Zwischenzertifikate, gehören sie in dieselbe Datei, hinter das Zertifikat des Pi: `cat unterschrieben.crt zwischen.crt > pi.crt`.
3. **Einspielen,** nachdem `pi.crt` nach `stowly-zertifikat/` auf den Pi kopiert ist:

   ```
   sudo /opt/stowly-print/venv/bin/python -P -m stowly_print cert --own stowly-zertifikat/pi.crt stowly-zertifikat/pi.key
   ```

   `cert --own` prüft vorher: Der Schlüssel passt und hat kein Kennwort, das Zertifikat gilt noch, erlaubt `serverAuth` und deckt mindestens eine Adresse der App (aus `pairing.json`). Dann legt es beides nach `/etc/stowly-print/eigen/` (den Schlüssel mit 0600 für `stowly-print`; dort sieht ihn der Dienst, unter `/home` und `/tmp` nicht), stellt `[https]` in der Konfiguration um und startet den Dienst neu. Passt etwas nicht, ändert es nichts und sagt, warum. Die Dateien in `stowly-zertifikat/` braucht danach niemand mehr.
4. **Prüfen:** `sudo /opt/stowly-print/venv/bin/python -P -m stowly_print selftest --no-test-print`, dann in der App „Verbindung prüfen“.

`cert` allein zeigt das geltende Zertifikat: Herkunft, Aussteller, Ablauf, Namen und Adressen und welche Adressen der App es deckt. Mit Schreibschutz (Abschnitt 9) ändern `cert --own` und `cert --stowly` nichts und nennen den Weg über `overlay.sh off`.

**Neu koppeln** behält ein eigenes Zertifikat außerhalb von `tls/`; das von Stowly kommt nur als Rückweg nach `/etc/stowly-print/tls/`. Das gilt, wenn Zertifikat und Schlüssel beide außerhalb liegen; nennt `[https]` nur eines von beiden außerhalb, stellt das Koppeln beide auf `tls/` und sagt es. **Zurück** auf das Zertifikat von Stowly: `sudo /opt/stowly-print/venv/bin/python -P -m stowly_print cert --stowly`. Liegt in `tls/` keins vom letzten Koppeln, legt es das dortige als datierte Kopie (`pi.crt.<Datum>.bak`) daneben; danach neu koppeln.

**Von Hand in `tls/` gelegt** (etwa mit `install.sh --cert`, Abschnitt 4): Ein solches Zertifikat stammt nicht vom Koppeln. Das Koppeln hält dann an, bevor es den Code einlöst, und nennt beide Wege: behalten mit `cert --own` und den Dateien aus `tls/`, ersetzen mit `cert --stowly`. Danach den Befehl aus der App noch einmal ausführen.

## Ablauf von Hand in Kürze

Die Reihenfolge ist wichtig: Der Pi braucht Internet nur beim Installieren und verliert es, sobald er Access Point ist.

1. SD-Karte beschreiben, Pi mit dem Heim-WLAN starten
2. Zertifikat erzeugen (am eigenen Rechner)
3. Dateien auf den Pi kopieren
4. `install.sh` (mit Internet)
5. Drucker anschließen, Probedruck
6. `access-point.sh`, neu starten: ab jetzt eigenes WLAN, kein Internet
7. Drucker in Stowly anlegen, vom Handy aus prüfen
8. WLAN-QR-Code an den Kellereingang
9. `overlay.sh on`: Schreibschutz, als letzter Schritt

## 1. SD-Karte

Im Raspberry Pi Imager:

- Gerät: der eigene Pi. Betriebssystem: „Raspberry Pi OS (other)" → **„Raspberry Pi OS Lite (32-bit)"** (Trixie; für den Zero 2 W geht auch 64-bit).
- Einstellungen anpassen: Hostname (etwa `stowly-drucker`), Benutzer und Passwort, **WLAN des Hauses** (nur für die Installation), Zeitzone und Tastatur, unter „Dienste" **SSH mit öffentlichem Schlüssel**.
- Schreiben, Karte in den Pi, Strom an. Der erste Start dauert auf dem Zero W einige Minuten.

Dann vom eigenen Rechner: `ssh <benutzer>@stowly-drucker.local` (oder über die IP-Adresse, die der Router zeigt).

## 2. Zertifikat

HTTPS ist auf dem iPhone der einzige Weg zum Pi und auf Android der robustere. Das Zertifikat gilt für die IP-Adresse des Pi in seinem eigenen WLAN (Vorgabe `10.71.83.1`), nie für einen Namen. Am eigenen Rechner im Ordner des Repositorys (Linux, macOS oder Git Bash unter Windows):

```
bash pi/make-cert.sh ca --ip 10.71.83.1
```

Das erzeugt in `stowly-zertifikat/` eine eigene Zertifizierungsstelle (`stowly-ca.crt`, `stowly-ca.key`, zehn Jahre) und ein Zertifikat für den Pi (`pi.crt`, `pi.key`, 825 Tage). Das Skript nennt am Ende das Ablaufdatum und den Fingerabdruck der Zertifizierungsstelle.

- **Vorhandene Zertifizierungsstelle**, der die Handys schon vertrauen: `bash pi/make-cert.sh issue --ip 10.71.83.1 --ca-cert meine-ca.crt --ca-key meine-ca.key` (Zwischenzertifikate mit `--chain`). Oder nur einen Antrag erzeugen und dort unterschreiben lassen: `bash pi/make-cert.sh csr --ip 10.71.83.1`; danach mit `bash pi/make-cert.sh show pi.crt` prüfen, dass die IP-Adresse und `serverAuth` darin stehen.
- Immer gilt: Subject Alternative Name mit der IP-Adresse, `extendedKeyUsage = serverAuth`, höchstens 825 Tage (länger nimmt das iPhone nicht an), Schlüssel nur für den Besitzer lesbar.
- `stowly-ca.key` gehört nicht auf den Pi und nicht ins Repository. Wer sie verliert, braucht beim nächsten Zertifikat eine neue Zertifizierungsstelle und muss sie neu auf jedes Handy bringen.
- **Ablauf:** Das Zertifikat des Pi läuft nach 825 Tagen ab (`bash pi/make-cert.sh show stowly-zertifikat/pi.crt` zeigt `notAfter`). Ein abgelaufenes Zertifikat sieht für die App aus wie „nicht erreichbar". Rechtzeitig mit `issue` ein neues ausstellen und nach [Aktualisieren](#aktualisieren-trotz-schreibschutz) einspielen. Die Zertifizierungsstelle selbst gilt zehn Jahre.

### Zertifizierungsstelle auf dem Handy

Einmal je Handy `stowly-ca.crt` installieren (nicht `pi.crt`):

- **Android:** Datei aufs Handy bringen (Mail, Cloud, USB). Einstellungen → Sicherheit und Datenschutz → Weitere Sicherheitseinstellungen → Verschlüsselung und Anmeldedaten → Zertifikat installieren → **CA-Zertifikat** → Datei wählen. Die Bezeichnungen weichen je nach Hersteller ab. Chrome vertraut danach dem Pi.
- **iPhone:** Datei per AirDrop, Mail oder aus „Dateien" öffnen → „Profil geladen". Einstellungen → Allgemein → VPN und Geräteverwaltung → das Profil „Stowly Drucker-CA" → Installieren. **Danach zusätzlich:** Einstellungen → Allgemein → Info → Zertifikatsvertrauenseinstellungen → „Stowly Drucker-CA" einschalten. Ohne diesen zweiten Schritt vertraut Safari dem Pi nicht.
- Probe (im WLAN des Pi, nach Schritt 6): `https://10.71.83.1:8443/v1/health` im Browser zeigt JSON mit `"app":"stowly-print"`, ohne Warnung.
- **Eine Warnung nicht wegklicken.** Bietet Safari „Diese Verbindung ist nicht privat" mit „Website trotzdem besuchen" an, fehlt der Schalter unter Zertifikatsvertrauenseinstellungen. Mit der Ausnahme zeigt Safari die Seite, die App aber meldet „Der Druckdienst antwortet auf keiner Adresse". Am iPhone gesehen (14.11.2026).

## 3. Dateien auf den Pi

Gebraucht werden nur die Ordner `print/` und `pi/` und das Zertifikat. Vom eigenen Rechner aus dem Ordner des Repositorys:

```
ssh <benutzer>@stowly-drucker.local mkdir -p stowly
scp -r print pi <benutzer>@stowly-drucker.local:stowly/
scp stowly-zertifikat/pi.crt stowly-zertifikat/pi.key <benutzer>@stowly-drucker.local:stowly/
```

## 4. Installieren (mit Internet)

Auf dem Pi:

```
cd ~/stowly
sudo bash pi/install.sh --origin https://stowly.home --cert pi.crt --key pi.key
```

- `--origin` ist die Adresse, unter der die App läuft (ohne Pfad), etwa `https://stowly.home` oder `https://<rechner>.<tailnet>.ts.net`; mehrfach möglich. Nur von diesen Ursprüngen darf die App den Pi direkt ansprechen.
- `--model` (Vorgabe `QL-800`; auch `QL-810W`, `QL-820NWB`, `QL-570`, `QL-600` und die übrigen der Brother-Bibliothek) und `--address` (Vorgabe `usb://04f9` = der erste Brother am USB) nur, wenn es nicht der QL-800 am USB ist.
- `sudo` fragt beim Benutzer aus dem Imager nach dessen Passwort. Wer den Pi von einem anderen Rechner aus einrichtet, startet den Befehl per `ssh -t …`, damit die Frage dort ankommt.
- Das Skript sagt vor jedem Schritt, was es tut, und bricht bei einem Fehler ab: Systempakete (`python3-pil`, `python3-usb`, `python3-segno`, `python3-starlette`, `python3-uvicorn`, `python3-venv`, `python3-setuptools`, `fonts-dejavu-core`, `libusb-1.0-0`, `hostapd`, `dnsmasq`, `qrencode`, dazu `overlayroot` für den Schreibschutz am Ende), Benutzer `stowly-print` in der Gruppe `plugdev`, Programm in `/opt/stowly-print` (venv mit den Systempaketen, kein FastAPI, kein pydantic), die Brother-Bibliothek von PyPI auf Version und Prüfsumme festgelegt, udev-Regel, Konfiguration, Journal nur im Arbeitsspeicher (höchstens 16 MB), Systemdienst mit `Restart=always`, zuletzt eine Probe.
- Gebaut wird mit `python3-setuptools` aus Debian, ohne eigene Bau-Umgebung: das Programm und `packbits` (gibt es nur als Quellpaket). So lädt pip nichts, was nicht in `print/requirements-brother.txt` mit Prüfsumme steht.
- Am Ende steht das **Token** des Druckers: Es kommt in Stowly beim Drucker ins Feld „Token" (Schritt 7) und steht auch in `/etc/stowly-print/stowly-print.toml`.
- Wiederholbar: Ein zweiter Lauf bringt Programm, Dienst und Regeln auf den neuen Stand und lässt die Konfiguration samt Token stehen.

## 5. Drucker anschließen

- **Editor-Lite-Modus aus:** Beim QL-800 leuchtet sonst die grüne Lampe „Editor Lite", und der Drucker meldet sich als USB-Speicher statt als Drucker. Die Taste gedrückt halten, bis die Lampe aus ist.
- Rolle einlegen (62 mm endlos), Drucker per USB-Kabel und OTG-Adapter an die **Daten-Buchse** des Pi (beim Zero die mittlere, „USB", nicht „PWR"), Drucker einschalten.
- `lsusb` zeigt eine Zeile mit `04f9:` (beim QL-800 `04f9:209b`, beim QL-570 `04f9:2028`, beim QL-600 `04f9:20c0`). QL-570 und QL-600 haben keinen Editor-Lite-Modus.
- **QL-600:** Er kann sich nach einer Weile ohne Druck selbst ausschalten (Auto Power Off). Dann fehlt er bei `lsusb`, und die App zeigt ihn als nicht verbunden, bis jemand die Ein-Taste drückt. Abstellen lässt sich das mit Brothers „Printer Setting Tool“ (Einstellung „Auto Power Off“) an einem PC mit Brothers Druckertreiber, an dem der Drucker per USB hängt.
- `curl -s http://127.0.0.1:8080/v1/health` zeigt beim Drucker `"reachable":true,"ready":true`. Sonst [Fehlersuche](#fehlersuche).

**Probedruck** ohne App (druckt ein Etikett „Probedruck"):

```
sudo /opt/stowly-print/venv/bin/python - <<'EOF'
import json, tomllib, urllib.request, uuid
from stowly_print.templates import load_builtin
config = tomllib.load(open("/etc/stowly-print/stowly-print.toml", "rb"))
body = {"token": config["token"], "template": load_builtin("package"),
        "data": {"qr": "STOWLY/P/A2B3C", "id": "A2B3C", "title": "Probedruck", "subtitle": "Stowly",
                 "best_before": "", "stored": "", "zone": ""}}
request = urllib.request.Request(f"http://127.0.0.1:8080/v1/jobs/probe-{uuid.uuid4().hex[:12]}?wait=20",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "text/plain"})
print(urllib.request.urlopen(request, timeout=30).read().decode())
EOF
```

Erwartet: `"state":"printed"` und ein Etikett aus dem Drucker.

## 6. Access Point

Ab jetzt hat der Pi kein Internet mehr. Vorher prüfen: Dienst läuft, Probedruck klappt.

```
sudo bash pi/access-point.sh --ssid Stowly-Keller --generate-password
sudo reboot
```

- Statt `--generate-password` geht `--password '…'` (8 bis 63 Zeichen) oder `--password-file`; ohne Angabe fragt das Skript nach. Ein erzeugtes Passwort zeigt es am Ende an, zusammen mit dem Inhalt des WLAN-QR-Codes.
- WPA2 (CCMP), Kanal 6, Land `DE`, Adresse `10.71.83.1/24` (änderbar mit `--channel`, `--country`, `--address`; dann auch das Zertifikat für die neue Adresse ausstellen). Die Handys bekommen per DHCP eine Adresse aus `10.71.83.50` bis `10.71.83.150`.
- Kein vorgetäuschtes Internet: Der Pi nennt sich als Router, leitet aber nichts weiter, und er hat kein DNS. Android fragt deshalb beim Verbinden „Dieses Netzwerk hat keinen Internetzugriff. Verbunden bleiben?": **Ja**, sonst schickt Chrome die Anfragen an den Pi ins Mobilnetz. Das iPhone bleibt nach einmaligem Verbinden.
- **Sichtbare SSID** ist die Vorgabe. `--hidden` versteckt sie; davon rät Apple ab, iPhones verbinden sich dann unzuverlässig.
- Wirksam wird alles erst beim Neustart. Danach erreicht man den Pi nur noch im WLAN „Stowly-Keller": Laptop oder Handy damit verbinden, `ssh <benutzer>@10.71.83.1`. Zurück zum Heim-WLAN: `sudo bash pi/access-point.sh --remove`, neu starten.
- Probe: Handy mit dem WLAN verbinden, `http://10.71.83.1:8080/v1/health` öffnen.

## 7. Drucker in Stowly anlegen

In der App unter Einstellungen → Drucker → „Drucker hinzufügen", Art „direkt (Raspberry Pi)":

| Feld | Wert |
|---|---|
| Adressen, in dieser Reihenfolge | `https://10.71.83.1:8443` und `http://10.71.83.1:8080` |
| Token | das Token aus Schritt 4 |
| Drucker im Dienst | leer lassen (= der erste Drucker der Konfiguration) |

- Der Ursprung der App muss in der Konfiguration des Pi stehen (`origins`, Schritt 4). Fehlt er, zeigt die App den Drucker als „blockiert".
- Danach mit dem Handy im WLAN des Pi „Verbindung prüfen". Die App weist den Pi über `nonce` und `proof` nach; ein fremdes Gerät unter derselben Adresse geht nicht als Drucker durch.
- **HTTP** geht nur in Chrome ab Version 142 (Local Network Access); Chrome fragt einmal je Ursprung um Erlaubnis. Auf dem iPhone geht nur HTTPS. Klappt keins von beiden, bietet die App „Über die Seite des Druckers drucken" an (`http://10.71.83.1:8080/p`, docs/etiketten.md 5.7).

## 8. WLAN-QR-Code für den Kellereingang

`access-point.sh` zeigt den QR-Code im Terminal und seinen Inhalt (`WIFI:T:WPA;S:…;P:…;;`). Zum Ausdrucken auf einem beliebigen Rechner mit `qrencode`:

```
qrencode -o wlan-keller.png 'WIFI:T:WPA;S:Stowly-Keller;P:<Passwort>;;'
```

Ausdrucken und an den Kellereingang kleben: Die Kamera-App beider Handys verbindet damit ohne Tippen. Der Code enthält das Passwort.

## 9. Schreibschutz der SD-Karte

Als **letzter, eigener Schritt**, wenn alles läuft: Danach geht jede Änderung am System beim Neustart verloren. Die Karte wird nicht mehr beschrieben und übersteht so auch plötzliche Stromausfälle. Der Druckdienst hält seine Aufträge ohnehin nur im Arbeitsspeicher.

```
sudo bash pi/overlay.sh on
sudo reboot
sudo bash pi/overlay.sh status     # nach dem Neustart: "Overlay jetzt: an", Boot-Partition "nur lesbar"
```

Das Skript benutzt `raspi-config` (`raspi-config nonint do_overlayfs 0`): Das trägt `overlayroot=tmpfs` in die Kernel-Befehlszeile ein (Paket `overlayroot`, kommt mit `install.sh`) und macht die Boot-Partition in `/etc/fstab` nur lesbar. Klappt es nicht, von Hand: `sudo raspi-config` → Performance Options → Overlay File System → „Ja" für das Overlay und „Ja" für die schreibgeschützte Boot-Partition.

Zurück: `sudo bash pi/overlay.sh off` (oder derselbe Menüpunkt mit „Nein"), neu starten. Danach ist das Wurzelverzeichnis wieder beschreibbar, die Boot-Partition aber noch nicht: Die ändert `raspi-config` nur, solange kein Overlay läuft. Zum Aktualisieren genügt das. Braucht ein Systemupdate (`apt`) die Boot-Partition, nach dem Neustart ein zweites Mal `sudo bash pi/overlay.sh off` und noch einmal neu starten.

## Aktualisieren trotz Schreibschutz

Der Pi hat kein Internet; neue Dateien kommen über sein WLAN.

1. Laptop mit dem WLAN des Pi verbinden. `ssh <benutzer>@10.71.83.1`, dort `sudo bash ~/stowly/pi/overlay.sh off`, `sudo reboot`. Die Boot-Partition bleibt dabei nur lesbar; für die Schritte hier ist das recht.
2. Neue Ordner hinüberkopieren: `scp -r print pi <benutzer>@10.71.83.1:stowly/`
3. Auf dem Pi: `cd ~/stowly && sudo bash pi/install.sh --offline` (ohne Internet: nur das Programm, Dienst und Regeln neu; Konfiguration und Token bleiben). Ein neues Zertifikat zusätzlich mit `--cert pi.crt --key pi.key`.
4. Konfiguration ändern (Token, Ursprünge, Drucker): `sudo nano /etc/stowly-print/stowly-print.toml`, dann `sudo systemctl restart stowly-print`.
5. Braucht ein Update neue Pakete oder eine neue Brother-Bibliothek (das steht dann in den Änderungen): `sudo bash pi/access-point.sh --remove`, neu starten (der Pi verbindet sich wieder mit dem Heim-WLAN), `sudo bash pi/install.sh`, dann wieder `access-point.sh` mit denselben Angaben, neu starten. Ein Systemupdate (`sudo apt full-upgrade`) braucht zusätzlich die beschreibbare Boot-Partition (Abschnitt 9, „Zurück").
6. Zuletzt `sudo bash pi/overlay.sh on`, `sudo reboot`.

## Konfiguration

`/etc/stowly-print/stowly-print.toml` (Beispiel: [`stowly-print.example.toml`](stowly-print.example.toml)). Nach einer Änderung: `sudo systemctl restart stowly-print`; mit Schreibschutz vorher `overlay.sh off`.

| Schlüssel | Bedeutung | Vorgabe |
|---|---|---|
| `token` | Token des Druckers, mindestens 16 Zeichen; dasselbe steht in Stowly beim Drucker | Pflicht |
| `origins` | Ursprünge der App, die direkt drucken dürfen, etwa `["https://stowly.home"]` | `[]` |
| `log_level` | `critical`, `error`, `warning`, `info`, `debug` | `info` |
| `[http]` `enabled`, `host`, `port` | HTTP-Zugang | an, `0.0.0.0`, `8080` |
| `[https]` `enabled`, `host`, `port`, `certificate`, `key` | HTTPS-Zugang; nur mit Zertifikat und Schlüssel. Taugen die nicht, bleibt HTTPS aus und HTTP läuft trotzdem; den Grund nennt das Journal. Ein eigenes Zertifikat stellt `cert --own` ein (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)) | aus, `0.0.0.0`, `8443` |
| `[[printers]]` | Drucker in fester Reihenfolge; **der erste ist der Standarddrucker** | mindestens einer |
| … `name` | Name im Druckdienst (Buchstaben, Ziffern, `-`, `_`, `.`) | Pflicht |
| … `driver` | `brother_ql` oder `image` | Pflicht |
| … `model` | Brother: `QL-800`, `QL-810W`, `QL-820NWB` (auch `QL-820NWBc`), `QL-570`, `QL-600` und die übrigen der Bibliothek | – |
| … `address` | `usb://04f9` (der erste Brother am USB; hängen dort mehrere, entscheidet ihre Reihenfolge am USB, dann also eine feste Adresse wie die folgenden; beim ersten Brother mit Adresse am USB sagt es das Koppeln und nennt die Adressen), `usb://04f9:209b` (nur dieses Modell), `usb://04f9:209b/<Seriennummer>` (nur dieses Gerät) oder `tcp://192.168.1.60:9100` | – |
| … `media` | Vorgabe-Rolle für Vorlagen ohne Papier (die mitgelieferten). Seit 0.5.0 nennt jede Vorlage aus der Gestaltung ihr Papier, und der Druckdienst druckt genau dafür; `media` ist nur noch die Vorgabe | `62` |
| … `directory` | nur `image`: wohin die PNG-Dateien kommen | Pflicht bei `image` |

Unbrauchbare Angaben zu einem Drucker (unbekanntes Modell, falsche Adresse, fehlende Bibliothek) halten den Dienst nicht auf: Der Drucker steht in der Liste und meldet `config`, der Grund steht im Journal. Ein Fehler in der Datei selbst (kein Token, kaputtes TOML) verhindert den Start mit einer Meldung im Journal.

## Fehlersuche

| Beobachtung | Was tun |
|---|---|
| Läuft der Dienst? | `systemctl status stowly-print`; Meldungen: `journalctl -u stowly-print -e` (Tokens stehen nie darin) |
| Antwortet er? | auf dem Pi `curl -s http://127.0.0.1:8080/v1/health`; vom Handy im WLAN des Pi `http://10.71.83.1:8080/v1/health` |
| HTTPS? | von einem Laptop im WLAN des Pi: `curl --cacert stowly-ca.crt https://10.71.83.1:8443/v1/health`; Herkunft, Ablauf und die Adressen der App, die das Zertifikat deckt: `sudo /opt/stowly-print/venv/bin/python -P -m stowly_print cert` |
| HTTPS bleibt aus, im Journal „HTTPS bleibt aus: …“ | Der Grund steht dabei; HTTP läuft trotzdem. „Der Schlüssel ist mit Kennwort geschützt“: Der Dienst startet ohne Eingabe und fragt nie danach; ohne Kennwort ablegen (`openssl pkey -in alt.key -out neu.key`) und mit `cert --own` einspielen. „Der Schlüssel passt nicht zum Zertifikat“: `cert` zeigt, welche Dateien `[https]` nennt; das passende Paar mit `cert --own` einspielen. „… ist für stowly-print nicht lesbar“ oder „… fehlt“: Unter `/home`, `/root` und `/tmp` sieht der Dienst nichts; `cert --own` legt Kopien nach `/etc/stowly-print/eigen/` (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)) |
| Drucker meldet `offline` | nicht am USB gefunden: eingeschaltet (der QL-600 schaltet sich womöglich selbst aus)? Editor-Lite-Modus aus? Kabel an der Daten-Buchse? `lsusb`. Nach einem Druckertausch: Eine Adresse mit Produktnummer (`usb://04f9:2028`) passt nur auf das alte Modell, eine mit Seriennummer nur auf das alte Gerät; in der Konfiguration bei `address` `usb://04f9` eintragen und den Dienst neu starten, wie unten bei „Anderer Drucker am Pi“. Neu koppeln schreibt die Adresse nicht um, nennt aber beim ersten Brother mit Adresse am USB am Ende, was einzutragen ist (seit 0.8.0) |
| Drucker meldet `config` | Modell, Adresse oder Rolle passen nicht, oder die Brother-Bibliothek fehlt; Grund im Journal |
| Anderer Drucker am Pi, etwa QL-600 statt QL-570 | neu koppeln, mit eingeschaltetem Drucker (mit Access Point oder Schreibschutz in der Reihenfolge unter „Neu koppeln“ im Abschnitt „Der einfache Weg“): Das Koppeln erkennt das Modell am USB (den QL-600 ab Stowly 0.7.1); steht bei `address` die Produkt- oder Seriennummer des alten, nennt es stattdessen, was einzutragen ist (seit 0.8.0). Ohne neues Koppeln: `sudo nano /etc/stowly-print/stowly-print.toml`, bei `model` das Modell eintragen (steht bei `address` die Produkt- oder Seriennummer des alten, dort auch `usb://04f9`), dann `sudo systemctl restart stowly-print`; mit Schreibschutz vorher `overlay.sh off` und neu starten, danach `overlay.sh on` und wieder neu starten (Abschnitt 9). `curl -s http://127.0.0.1:8080/v1/health` zeigt danach das Modell und unter `status`, ob er erreichbar ist |
| `no_media`, `cover_open`, `media_mismatch` | Rolle leer, Deckel offen, andere Rolle eingelegt als das Etikett braucht (seit 0.5.0 mit Satz, etwa „Eingelegt: 62 mm endlos; das Etikett braucht 29 × 90 mm gestanzt.“; es geht nichts an den Drucker) |
| App zeigt den Drucker als „blockiert" | Ursprung der App fehlt in `origins` |
| App zeigt „nicht erreichbar", Browser aber geht | Zertifikat (Handy vertraut der Zertifizierungsstelle nicht, iPhone: volles Vertrauen fehlt, abgelaufen) oder Android ohne „Verbunden bleiben" |
| WLAN erscheint nicht | `systemctl status hostapd`, `journalctl -u hostapd -e`; Land (`--country`) passend? `nmcli device status` muss `wlan0` als `unmanaged` zeigen, sonst greift NetworkManager ein; `rfkill list` darf für das WLAN keine Sperre zeigen |
| Handy bekommt keine Adresse | `systemctl status dnsmasq`, `ip address show wlan0` muss `10.71.83.1/24` zeigen. dnsmasq startet erst nach `network-online.target`; kurz nach dem Einschalten etwas warten |
| Overlay ist nach dem Neustart nicht an | `grep -o overlayroot=tmpfs /proc/cmdline` (fehlt: `overlay.sh on` wiederholen); `dpkg -s overlayroot` (fehlt: Aktualisieren, Schritt 5) |
| Etikett blieb „unklar" | Der Druck wurde unterbrochen (Strom, Kabel). Nichts druckt von selbst nach; in der App beantworten |
| Koppeln hält an: „Koppeln angehalten: [https] nutzt /etc/stowly-print/tls/pi.crt …“ | In `tls/` liegt ein Zertifikat, das nicht vom letzten Koppeln stammt, etwa von `install.sh --cert`. Geändert ist nichts, der Code gilt weiter. Behalten: `cert --own` mit den Dateien aus `tls/`; ersetzen: `cert --stowly`; beide Befehle stehen vollständig in der Meldung. Danach den Befehl aus der App noch einmal (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)) |
| Koppeln oder `cert` meldet „Der Schreibschutz ist an“ | wie angezeigt: `overlay.sh off`, neu starten, den Befehl wiederholen, `overlay.sh on`, neu starten (Abschnitt 9). Geändert ist bis dahin nichts |
| Koppeln endet mit „… besteht er die Rückprüfung …" | Stowly erreicht den Pi unter seiner gemeldeten Adresse nicht auf Port 8080. Pi und Stowly im selben Netz (nicht im Gäste-WLAN)? Keine Firewall vor Port 8080? Belegt ein anderer Dienst den Port, meldet das Koppeln das vorher. Danach den Befehl mit neuem Code wiederholen |

Ein Etikett, das beim Neustart des Pi noch nicht gedruckt war, kennt der Dienst danach nicht mehr (jeder Start hat eine neue `boot_id`); die App fragt dann nach, statt doppelt zu drucken.

## Ohne Pi ausprobieren

Derselbe Dienst läuft auf jedem Rechner mit Python 3.12 und dem Paket `stowly_print` (samt Starlette und uvicorn), zum Beispiel aus dem Repository heraus mit dem Bild-Treiber, der jedes Etikett als PNG schreibt. Eine Datei `probe.toml`:

```toml
token = "probe-token-0123456789abcdef"
origins = ["http://localhost:5173", "http://127.0.0.1:8010"]

[http]
host = "127.0.0.1"
port = 8021

# freiwillig, mit einem Zertifikat aus make-cert.sh für 127.0.0.1:
# [https]
# host = "127.0.0.1"
# port = 8022
# certificate = "zertifikat/pi.crt"
# key = "zertifikat/pi.key"

[[printers]]
name = "bild"
driver = "image"
directory = "etiketten"
```

Start: `python -m stowly_print serve --config probe.toml` (relative Pfade gelten ab dem Ordner der Datei). Die Etiketten liegen dann in `etiketten/`; die Seite des Druckdienstes unter `http://127.0.0.1:8021/p`. `python -m stowly_print sample --out muster` rendert die beiden Vorlagen mit Beispieldaten und den Schriften dieses Rechners.

Für Tests lässt sich der Bild-Treiber stören: eine Datei `simulate.txt` im Verzeichnis der Etiketten mit `fail` (oder `fail:cover_open`), `hang` (hängt, bis die Datei verschwindet) oder `abort` (bricht mittendrin ab).

## Was die Skripte auf dem Pi anlegen

| Skript | Dateien |
|---|---|
| `install.sh` | Benutzer `stowly-print`; `/opt/stowly-print/` (venv, README); `/etc/stowly-print/stowly-print.toml` und `tls/`; `/etc/systemd/system/stowly-print.service`; `/etc/udev/rules.d/99-stowly-brother.rules`; `/etc/systemd/journald.conf.d/stowly.conf` |
| `install.sh --pair` (zusätzlich) | `/opt/stowly-print/pi/` (die Skripte für später: `access-point.sh`, `overlay.sh` …); `/etc/stowly-print/pairing.json` (Server, Drucker, Ablauf des Zertifikats, kein Token; seit 0.8.0 auch die SHA-256 des Zertifikats von Stowly, die Adressen der App und die SHA-256 der geschriebenen Dateien); `/etc/stowly-print/tls/ca.crt`; die vorige Konfiguration und die vorigen Zertifikate als `*.bak`. Eine `.bak`, die nicht vom Koppeln stammt, bleibt seit 0.8.0 vorher als datierte Kopie (`*.<Datum>.bak`, eine je Inhalt); nach dem Update von 0.7.x kann das einmal vorkommen |
| `… -m stowly_print cert --own` (seit 0.8.0) | `/etc/stowly-print/eigen/` (0750, Gruppe `stowly-print`) mit `pi.crt` (0644) und `pi.key` (0600, gehört `stowly-print`), die vorigen als `*.bak`; `[https]` in der Konfiguration, die vorige als `stowly-print.toml.bak`. `cert --stowly` legt ein fremdes `tls/pi.crt` samt Schlüssel als datierte Kopie daneben |
| `access-point.sh` | `/etc/hostapd/hostapd.conf` (enthält das WLAN-Passwort, nur für root); `/etc/dnsmasq.d/stowly-ap.conf`; `/etc/NetworkManager/conf.d/99-stowly-ap.conf`; `/etc/systemd/system/stowly-ap-address.service`; `/etc/sysctl.d/99-stowly-ap.conf`; über `raspi-config` das Land (`cfg80211.ieee80211_regdom=DE` in `/boot/firmware/cmdline.txt`) |
| `overlay.sh` | Einstellungen von `raspi-config`: `overlayroot=tmpfs` in `/boot/firmware/cmdline.txt`, `ro` für die Boot-Partition in `/etc/fstab` |

## Lizenz der Brother-Bibliothek

Die Bibliothek `brother_ql_next` steht unter der GPL-3.0. Stowly liefert sie nicht mit: `install.sh` (und das Container-Image) laden sie auf Version und Prüfsumme festgelegt von PyPI nach, und nur das Treiber-Modul `stowly_print/drivers/brother_ql.py` lädt sie, erst beim Benutzen. Ohne sie läuft der Druckdienst mit dem Bild-Treiber weiter; ein Brother-Drucker meldet dann `config`. Wer Stowly samt dieser Bibliothek an andere weitergibt, muss deren GPL-Bedingungen einhalten.

## Prüfliste am Gerät

Alles hier ließ sich auf dem Entwicklungsrechner nicht prüfen. Bitte der Reihe nach; hinter jedem Schritt steht, was zu sehen sein muss.

Die Skripte sind gegen die Quellen geprüft (Paketlisten von Debian, Raspbian und Raspberry Pi für Trixie, Quelltext von `raspi-config` im Zweig `trixie`, Debian-Pakete von hostapd und dnsmasq, NetworkManager 1.52). Was sich nur am Gerät klären lässt, steht in P2, P8, R1, R6, U1 und U4.

### P. Pi und Druckdienst

| # | Schritt | Erwartet |
|---|---|---|
| P1 | Pi mit frischer Karte starten, `ssh` | Anmeldung klappt, `cat /etc/os-release` nennt Trixie |
| P2 | `sudo bash pi/install.sh --origin … --cert pi.crt --key pi.key` | läuft durch; die Probe am Ende zeigt `stowly-print` mit der Version des Releases und den Drucker; Token wird angezeigt. Bei der Brother-Bibliothek steht „Building wheel for packbits", aber kein „Installing build dependencies". Die Versionen aus Trixie: Starlette 0.46.1, uvicorn 0.32.0, Pillow 11.1.0, segno 1.6.6; bitte die Zeile notieren |
| P3 | `install.sh` gleich noch einmal | läuft durch, „gibt es schon; sie bleibt, wie sie ist", Token unverändert |
| P4 | `systemctl status stowly-print`, `journalctl -u stowly-print -e` | `active (running)`, Meldungen „Druckdienst … hört auf http://0.0.0.0:8080" und „https://0.0.0.0:8443"; kein Token im Journal |
| P5 | `id stowly-print`, `ls -l /etc/stowly-print/tls/` | Gruppe `plugdev`; `pi.key` gehört `stowly-print`, Rechte `-rw-------` |
| P6 | `sudo systemctl kill -s KILL stowly-print`, nach 5 s `systemctl status stowly-print` | läuft wieder (Restart=always) |
| P7 | `journalctl --disk-usage`, `ls /var/log/journal` | Journal nur im Arbeitsspeicher (`/run/log/journal`) |
| P8 | `/opt/stowly-print/venv/bin/python -c "import uvloop"` | läuft meist ohne Fehler: `python3-uvicorn` aus Debian zieht uvloop nach. Der Druckdienst legt trotzdem asyncio und h11 fest, wie in den Tests (`print/stowly_print/__main__.py`). Beide Zugänge (P4) und HTTPS (S1, T3) laufen; sonst bitte melden |

### Q. Drucker

| # | Schritt | Erwartet |
|---|---|---|
| Q1 | QL-800 mit Editor Lite **an** anschließen, `/v1/health` | Drucker `offline` |
| Q2 | Editor Lite aus | binnen Sekunden `reachable: true, ready: true, media_detected: true` |
| Q3 | Probedruck (Abschnitt 5) | Etikett 62 × 29 mm, sauber geschnitten; QR-Code lesbar (Handy-Kamera zeigt `STOWLY/P/A2B3C`), Text scharf, Umlaute richtig (DejaVu) |
| Q4 | Deckel öffnen, `/v1/health`; dann Probedruck | `cover_open`; Auftrag endet `failed` mit `cover_open`, nichts gedruckt |
| Q5 | Rolle entnehmen, Probedruck | `failed` mit `no_media` |
| Q6 | Während eines Drucks das USB-Kabel ziehen | Auftrag endet `unknown` (`interrupted`); nach dem Wiedereinstecken druckt nichts nach |
| Q7 | 20 Etiketten hintereinander (App: 20 Packungen einlagern) | alle in Reihenfolge, keines doppelt; `/v1/health` bleibt währenddessen erreichbar |
| Q8 | Drucker aus und wieder ein, dann Probedruck | druckt ohne Neustart des Dienstes (sonst bitte melden) |
| Q9 | QL-600 statt QL-570 anschließen und einschalten, `lsusb -d 04f9:`; mit Stowly ab 0.7.1 neu koppeln, Probedruck aus der App | `04f9:20c0`; die Kopplung meldet „Am USB erkannt: Brother QL-600.“, das Testetikett kommt; die App zeigt „Gekoppelt: QL-600 am Pi …“; `/v1/health` zeigt `"model":"QL-600"` und `"ready":true`; der Probedruck endet „gedruckt“. Der Name in Stowly bleibt (umbenennen über „Bearbeiten“ auf der Karte) |
| Q10 | QL-600 über eine Stunde ohne Druck stehen lassen, dann `lsusb -d 04f9:` | Fehlt er, hat er sich selbst ausgeschaltet (Auto Power Off): `offline`, bis jemand die Ein-Taste drückt. Steht er noch da, ist die Abschaltung aus oder länger eingestellt. Bitte in beiden Fällen melden |

### R. Access Point und Handys

| # | Schritt | Erwartet |
|---|---|---|
| R1 | `access-point.sh`, Neustart | WLAN „Stowly-Keller" sichtbar; `ip address show wlan0` zeigt `10.71.83.1/24`; `nmcli device status` zeigt `wlan0` als `unmanaged`; `systemctl is-active stowly-ap-address hostapd dnsmasq` dreimal `active`; `iw dev wlan0 info` zeigt `type AP`; `iw reg get` nennt `country DE` |
| R2 | Android verbinden | Frage „kein Internet, verbunden bleiben?" → Ja; `http://10.71.83.1:8080/v1/health` öffnet; mobile Daten gehen weiter (andere Seiten laden) |
| R3 | iPhone verbinden | `http://10.71.83.1:8080/v1/health` öffnet in Safari |
| R4 | Beide Handys: Adresse im WLAN | aus `10.71.83.50` bis `10.71.83.150`, Router `10.71.83.1`, kein DNS-Server |
| R5 | WLAN-QR-Code mit der Kamera-App beider Handys | verbindet ohne Tippen |
| R6 | Pi stromlos machen, wieder einschalten (mit Overlay) | WLAN und Druckdienst kommen von selbst; neue `boot_id`. Bitte die Zeit vom Einschalten bis zur Adresse am Handy notieren: dnsmasq startet erst nach `network-online.target` |

### S. Zertifikat

| # | Schritt | Erwartet |
|---|---|---|
| S1 | Android: `stowly-ca.crt` installieren, `https://10.71.83.1:8443/v1/health` in Chrome | JSON, Schloss ohne Warnung |
| S2 | iPhone: Profil installieren, volles Vertrauen einschalten, dieselbe Adresse in Safari | JSON ohne Warnung |
| S3 | iPhone: dieselbe Adresse aus der installierten Stowly-App heraus („Verbindung prüfen") | erreichbar. Bitte melden, falls nicht (offener Punkt im Plan) |
| S4 | `bash pi/make-cert.sh show pi.crt` | `IP Address:10.71.83.1`, `TLS Web Server Authentication`, Laufzeit 825 Tage |
| S5 | Gekoppelter Pi: `sudo /opt/stowly-print/venv/bin/python -P -m stowly_print cert`, dann `journalctl -u stowly-print -e` | „(von Stowly, vom letzten Koppeln)“, Aussteller der CA von Stowly, die Adressen der App „gedeckt“; im Journal „HTTPS mit dem Zertifikat von Stowly …, gültig bis …“ |
| S6 | Eigenes Zertifikat nach Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat): `make-cert.sh csr` auf dem Pi, an der eigenen CA unterschreiben, `cert --own`; dann `selftest --no-test-print` und „Verbindung prüfen“ in der App | „Der Dienst ist neu gestartet.“; `ls -l /etc/stowly-print/eigen/` zeigt `pi.key` mit `-rw-------` für `stowly-print`; Selbsttest „HTTPS: ok, eigenes Zertifikat …“; die App erreicht den Pi über HTTPS. Bitte melden, ob ein iPhone das Zertifikat annimmt |
| S7 | Danach neu koppeln, dann `cert --stowly` | Das Koppeln läuft durch und meldet „HTTPS nutzt weiter das eigene Zertifikat …“; `cert --stowly` stellt zurück und startet den Dienst neu |
| S8 | Schlüssel mit Kennwort (`openssl pkey -in pi.key -aes256 -out geheim.key`), `cert --own pi.crt geheim.key` | bricht sofort ab mit „Der Schlüssel ist mit Kennwort geschützt …“, ohne nach dem Kennwort zu fragen; nichts geändert |
| S9 | Mit Schreibschutz (`overlay.sh status`: an) `cert --stowly` und den Befehl zum Koppeln aus der App | beide melden „Der Schreibschutz ist an“ und ändern nichts; der Code gilt danach noch |

### T. Direktdruck aus der App

| # | Schritt | Erwartet |
|---|---|---|
| T1 | Drucker in Stowly anlegen (Abschnitt 7), „Verbindung prüfen" | erreichbar, Zustand des Pi (Temperatur, Speicher) sichtbar |
| T2 | Android, nur HTTP (HTTPS-Adresse vorübergehend entfernen) | Chrome fragt nach dem lokalen Netzwerk; nach „Zulassen" druckt es |
| T3 | Android und iPhone über HTTPS: Packung einlagern | Etikett kommt; in der App „gedruckt" |
| T4 | Etikett auslösen, sofort WLAN aus, wieder an | höchstens ein Etikett; die App fragt bei Unklarheit nach |
| T5 | Ursprung der App aus `origins` entfernen, Dienst neu starten, „Verbindung prüfen" | „blockiert" |
| T6 | iPhone: „Über die Seite des Druckers drucken" | Seite `http://10.71.83.1:8080/p` zeigt die Etiketten, „Drucken" druckt, Ergebnis je Etikett; noch einmal öffnen und drucken: nichts doppelt |
| T7 | Nach dem Drucken zurück ins Heim-WLAN, App öffnen | Zustand des Pi erscheint beim nächsten Abgleich auf dem zweiten Gerät („zuletzt gesehen") |

### U. Schreibschutz und Aktualisieren

| # | Schritt | Erwartet |
|---|---|---|
| U1 | `overlay.sh on`, Neustart, `overlay.sh status` | „Overlay jetzt: an", „Boot-Partition jetzt: nur lesbar (ro)"; „Wurzelverzeichnis: overlay …"; `grep /boot/firmware /etc/fstab` zeigt genau ein `ro` |
| U2 | Datei anlegen (`touch ~/x`), Neustart | Datei ist weg |
| U3 | Aktualisieren nach Abschnitt „Aktualisieren trotz Schreibschutz" | Dienst läuft danach mit neuem Stand, Token unverändert |
| U4 | `overlay.sh off`, Neustart, `overlay.sh status`; dann `overlay.sh off` ein zweites Mal, Neustart, `overlay.sh status` | erst „Overlay jetzt: aus", Boot-Partition noch „nur lesbar (ro)"; nach dem zweiten Mal „Boot-Partition jetzt: beschreibbar (rw)" |

### V. Etiketten im Alltag

| # | Schritt | Erwartet |
|---|---|---|
| V1 | Folienetikett (DK-22212) auf eine Gefrierdose, vier Wochen bei −18 °C | haftet noch; QR-Code mit beiden Handys lesbar, auch bereift |
| V2 | Papieretikett (DK-22205) im Regal, mehrere Wochen | lesbar, löst sich nicht |
| V3 | Lange Produktnamen | zwei Zeilen, kleiner, notfalls „…"; die ID und das Einlagerdatum rechts unten vollständig (die Felder sind für die mitgelieferte Schrift DejaVu bemessen und damit nachgemessen: ID bei 6 mm, Datum bei 2,4 mm; reicht es nicht, werden sie etwas kleiner statt gekürzt). Bitte melden, wenn eines davon mit „…" endet |
