# Raspberry Pi als Druckserver im Keller

Der Pi steht beim Etikettendrucker und nimmt Etiketten direkt vom Handy an, über HTTPS (Port 8443) und HTTP (Port 8080). Er bleibt im Heim-WLAN oder spannt im Keller ein eigenes WLAN ohne Internet auf, unter derselben Adresse wie im Heim-WLAN. Umschalten geht aus der App (seit 0.8.0), einrichten auch (seit 0.9.0). Im eigenen WLAN hat er keine Verbindung zum Server und keine Uhr, und den Zustand von Pi und Drucker bringt das Handy beim nächsten Abgleich mit. Seit Stowly 0.3.0 koppelt man ihn mit einem Befehl (Abschnitt „Der einfache Weg"). Protokoll: [`../docs/etiketten.md`](../docs/etiketten.md), Hintergrund: [`../docs/recherche.md`](../docs/recherche.md), Abschnitte 3 bis 8.

> **Stand: teilweise am Gerät geprüft (14.11.2026).** Auf einem Raspberry Pi 5 mit Raspberry Pi OS Lite (64-bit, Trixie) und einem Brother QL-570 am USB liefen:
> - `install.sh` zweimal (Erstinstallation und Aktualisierung)
> - der Probedruck
> - der Direktdruck aus der App über HTTP, von einem PC im Heimnetz aus (`http://localhost:…` als Ursprung)
>
> Dabei fiel ein Fehler auf und ist behoben: Wegen `ProtectSystem=strict` meldete der Dienst „Speicher nur lesbar", obwohl die Karte beschreibbar war.
>
> Am 12.12.2026 auf einem Raspberry Pi Zero W mit Raspberry Pi OS Lite (32-bit, Trixie) und einem Brother QL-600 mit 29-mm-Rolle:
> - `install.sh` über den Kopplungsweg, zweimal
> - die Erkennung des QL-600 beim Koppeln (ab Stowly 0.7.1)
> - der Direktdruck aus der App über HTTPS, mit einem Zertifikat aus einer eigenen CA statt der von Stowly
>
> Am 26.12.2026 auf demselben Pi Zero W mit Stowly 0.8.0:
> - das eigene WLAN (Access Point), eingerichtet mit `access-point.sh`: Das iPhone tritt ihm von selbst bei und druckt darin über HTTPS, ohne Verbindung zum Server
> - `cert --own` und das Anhalten des Koppelns vor einem fremden Zertifikat
>
> Noch nicht am Gerät ausprobiert sind:
> - seit 0.9.0: das eigene WLAN in der App einrichten, ändern und entfernen, und die Rettungsdatei
> - Umschalten aus der App hin und zurück, die Reichweite, das eigene WLAN mit Android und die Übernahme eines eigenen WLANs aus 0.7.x
> - HTTPS mit dem Zertifikat von Stowly vom Handy
> - der Schreibschutz, auch auf dem Pi Zero, und dass `install.sh` und das Koppeln davor anhalten (seit 0.8.0)
> - `cert --stowly`
> - der QL-800
>
> Bitte beim Aufsetzen die [Prüfliste](#prüfliste-am-gerät) abhaken und Abweichungen melden.

## Was hier liegt

| Datei | Wofür |
|---|---|
| `install.sh` | installiert den Druckdienst als Systemdienst (braucht Internet) |
| `access-point.sh` | richtet das eigene WLAN des Pi im Terminal ein (Name, Passwort, Kanal); in der App geht das seit 0.9.0 auch |
| `network.sh` | schaltet zwischen Heim-WLAN und eigenem WLAN um, stellt die Reichweite ein und richtet das eigene WLAN ein, wenn der Auftrag dazu aus der App kommt; per SSH ein Rettungsweg (seit 0.8.0) |
| `overlay.sh` | schaltet den Schreibschutz der SD-Karte ein und aus |
| `make-cert.sh` | Zertifikat für HTTPS auf die IP-Adresse des Pi (auf jedem Rechner mit bash) |
| `stowly-print.example.toml` | Beispiel der Konfiguration (Abschnitt [Konfiguration](#konfiguration)) |
| `stowly-print.service`, `99-stowly-brother.rules`, `journald-stowly.conf` | Systemdienst, udev-Regel, Grenzen des Journals; spielt `install.sh` ein |
| `stowly-network.service`, `stowly-network-request.path`, `stowly-network-request.service`, `stowly-hostapd.service`, `stowly-dnsmasq.service` | Units des WLAN-Helfers `network.sh` (seit 0.8.0); spielt `install.sh` ein. Eigene Units statt der Dienste `hostapd` und `dnsmasq` von Debian; sie starten nie von selbst, hostapd und dnsmasq startet nur der Helfer |

Die Skripte werden mit `sudo bash pi/…` aufgerufen; sie brauchen dafür kein Ausführungsrecht.

## Einkaufsliste

| Was | Hinweis |
|---|---|
| Raspberry Pi Zero 2 W (der Zero W geht auch) | Der Zero 2 W startet schneller und hat keine Sonderfälle der alten Prozessorarchitektur |
| Netzteil 5 V, mindestens 2,5 A, Micro-USB | Der Zero kann Unterspannung nicht melden; ein schwaches Netzteil zeigt sich nur in seltsamen Fehlern |
| microSD-Karte, 16 bis 32 GB, „High Endurance" oder A1 | |
| USB-OTG-Adapter (Micro-USB-Stecker auf USB-A-Buchse) | für das Druckerkabel |
| Brother QL-800 (USB) | alternativ QL-820NWBc; den kann auch der Server über das Netz ansprechen. Der ältere **QL-570** (nur USB) geht ebenso, am Pi 5 geprüft; der **QL-600** (nur USB) auch, an einem Pi Zero W (12.12.2026). |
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

Was `install.sh --pair` darüber hinaus tut: Es installiert nur fehlende Pakete (auch beim Weg von Hand), die Brother-Bibliothek nur, wenn die festgelegten Versionen fehlen, und wartet, falls beim ersten Start noch ein anderes apt läuft. Die Kopplung selbst erledigt `/opt/stowly-print/venv/bin/python -m stowly_print pair --server <Adresse> --code <CODE>`, die Probe danach (Schritt „Selbsttest: HTTP, HTTPS, Rolle, Testetikett“) `… -m stowly_print selftest` (HTTP; HTTPS, mit dem Zertifikat von Stowly gegen `ca.crt`, mit einem eigenen gegen die Adressen der App; die eingelegte Rolle; Testetikett; `--no-test-print` ohne Druck). Beide lassen sich auch von Hand aufrufen. Ob die Geräte der CA trauen, prüft der Selbsttest nicht; dafür „Verbindung prüfen“ in der App. `--model` gilt nur, wenn das Koppeln für den eingetragenen Drucker kein Modell erkennt: kein Brother am USB, ein Brother mit unbekannter Produktnummer, den die Adresse anspricht, oder bei einer neuen Konfiguration eine `--address`, die keinen Brother am USB anspricht (etwa `tcp://…`). Spricht die Adresse einer bisherigen Konfiguration den Brother am USB nicht an, bleibt ihr Modell, auch gegen `--model`. Ebenso, wenn ihn ein anderer Eintrag gezielter anspricht, etwa mit `usb://04f9:209b` gegenüber `usb://04f9`. Spricht die Adresse mehrere Brother am USB an, nennt das Koppeln Adressen, die je einen davon ansprechen; sind es verschiedene Modelle, bekommt der Drucker keins davon: Eine bisherige Konfiguration behält ihres, eine neue bekommt `--model` (Vorgabe `QL-800`). `--address` gilt nur für eine neue Konfiguration; danach zählt die Adresse in der Konfiguration.

**Angehalten** (seit 0.8.0): Ist der Schreibschutz an (Abschnitt 9) oder nutzt `[https]` ein Zertifikat in `tls/`, das nicht vom letzten Koppeln stammt (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)), hält das Koppeln an, bevor es den Code einlöst. `install.sh` endet dann ohne „FEHLER“ mit „Angehalten, geändert ist nichts (Meldung oben).“ (Exit-Code 3); darüber steht, wie es weitergeht. Der Code aus der App gilt weiter, solange er nicht abgelaufen ist; den Dialog in Stowly so lange offen lassen, denn Schließen macht den Code ungültig, solange der Pi sich noch nicht gemeldet hat.

**Neu koppeln** mit demselben Befehl und einem neuen Code, etwa bei neuer IP-Adresse, nach einem Druckertausch oder bevor das Zertifikat von Stowly nach 825 Tagen abläuft; die App warnt 60 Tage vorher. Ein eigenes Zertifikat (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)) lässt neu koppeln stehen; wann es abläuft, bestimmt die eigene CA. Token und Drucker samt Namen bleiben. Erkennt das Koppeln den Drucker am USB, trägt es dessen Modell beim ersten Brother mit Adresse am USB ein (den QL-600 ab Stowly 0.7.1); jeder andere Drucker der Konfiguration behält seines, auch ein Brother im Netz. Nach einem Tausch muss der neue dafür eingeschaltet am Pi hängen; hängt auch der alte noch dort und spricht die Adresse beide an (`usb://04f9`), bleibt das Modell, und das Koppeln nennt die Adressen der beiden (seit 0.8.0). Nennt die Adresse ein bestimmtes Modell oder Gerät (Produkt- oder Seriennummer, etwa `usb://04f9:2028` vom alten QL-570) und hängt ein anderer Brother am USB, bleiben Modell und Adresse, und das Koppeln nennt am Ende, was einzutragen ist (seit 0.8.0). Steckt der Brother am USB im Editor-Lite-Modus, sagt das Koppeln nur das; dann den Modus ausschalten (Abschnitt 5) und noch einmal koppeln, damit es Modell und Adresse prüft. Ist der Pi gerade in seinem eigenen WLAN (Abschnitt 6), erreicht er Stowly nicht: vorher in der App beim Pi „WLAN des Pi …“ → „Heim-WLAN“ wählen (oder per SSH `sudo bash /opt/stowly-print/pi/network.sh home`), nach dem Koppeln wieder zurück. Das eigene WLAN bleibt dabei eingerichtet. Läuft auf dem Pi noch ein Druckdienst vor 0.8.0 (die Karte sagt „Umschalten kann erst der neue Druckdienst …“), gibt es beides noch nicht. Dann einmal wie bis 0.7.x: `sudo bash /opt/stowly-print/pi/access-point.sh --remove`, neu starten, koppeln, danach das eigene WLAN mit denselben Angaben in der App einrichten und umschalten (Abschnitt 6). Oder ohne Koppeln über „Aktualisieren trotz Schreibschutz“ (`install.sh --offline`); das übernimmt das eigene WLAN, und nach dem Neustart geht das Umschalten aus der App. Mit Schreibschutz (Abschnitt 9) hält das Koppeln seit 0.8.0 an, bevor es den Code einlöst oder etwas schreibt, und nennt den Weg; bis 0.7.x schrieb es in den Arbeitsspeicher, und nach dem nächsten Neustart galt wieder die alte Kopplung. Dann in dieser Reihenfolge (was nicht eingerichtet ist, entfällt): `sudo bash /opt/stowly-print/pi/overlay.sh off`, neu starten; ins Heim-WLAN umschalten (App oder `network.sh home`; mit 0.7.x `access-point.sh --remove` und neu starten); koppeln; wieder ins eigene WLAN umschalten (mit 0.7.x ist es nach `--remove` nicht mehr eingerichtet: vorher in der App mit denselben Angaben einrichten); zuletzt `overlay.sh on`, neu starten.

Das eigene WLAN (Abschnitt 6), der WLAN-QR-Code (8) und der Schreibschutz (9) gehen nach dem Koppeln wie unten beschrieben; die Skripte liegen dann unter `/opt/stowly-print/pi/`. Die Abschnitte 2 bis 5 und 7 sind der Weg von Hand, für Stowly hinter einem eigenen Reverse Proxy oder zum Nachvollziehen.

## Wer wem vertrauen muss

Beim Direktdruck spricht das Gerät den Pi selbst an, an Stowly vorbei. Daraus folgt:

- **Nur Geräte, die direkt drucken,** müssen der Zertifizierungsstelle (CA) hinter dem Zertifikat des Pi trauen: nach dem Koppeln der CA von Stowly (`http://<NAS>:8010/api/setup/ca.crt`, [`../docs/betrieb.md`](../docs/betrieb.md), Abschnitt 20.3), mit einem eigenen Zertifikat der CA, die es ausgestellt hat. Ein Gerät, das nie direkt druckt, braucht für den Pi keine.
- **Ein Reverse Proxy vor Stowly ändert daran nichts.** Sein Zertifikat gilt für die App, nicht für den Pi; der Pi bekommt beim Koppeln trotzdem eines der CA von Stowly. Trauen die Geräte schon einer eigenen CA, kann der Pi auch eines von ihr nutzen (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)).
- **Die http-Adresse des Pi hilft einer App über HTTPS kaum:** Der Browser blockt sie als „Mixed Content“. Ausnahme ist Chrome ab Version 142 mit der Erlaubnis fürs lokale Netz; er fragt einmal je Ursprung. Sonst bleibt „Über die Seite des Druckers drucken“ (`http://<Pi>:8080/p`, Abschnitt 7).
- **Seit 0.8.0 nennt die App den Grund,** statt nur „nicht erreichbar“: „Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.“ oder „Der Browser sperrt die http-Adresse des Pi.“ Was dann hilft, steht in der [Fehlersuche](#fehlersuche). Nach „Verbindung prüfen“ zeigt die Karte des Druckers, welches Zertifikat der Pi nutzt und bis wann: „HTTPS: Zertifikat von Stowly bis …“, „HTTPS: eigenes Zertifikat (Aussteller …) bis …“ oder „HTTPS: aus“; 60 Tage vor dem Ablauf gelb, danach rot.

## Eigenes Zertifikat

Seit 0.8.0 kann der Pi statt des Zertifikats von Stowly eines aus einer eigenen CA nutzen, etwa der, der die Geräte im Haus schon trauen. Neu koppeln lässt es dann stehen.

1. **Schlüssel und Antrag auf dem Pi erzeugen,** damit der Schlüssel den Pi nie verlässt; je Adresse, unter der die App den Pi anspricht, ein `--ip` oder `--dns` (nach dem Koppeln nennt `cert` sie):

   ```
   bash /opt/stowly-print/pi/make-cert.sh csr --ip 192.168.1.20 --dns stowly-drucker.local
   ```

   Das legt `stowly-zertifikat/pi.key` und `stowly-zertifikat/pi.csr` an.
2. **Den Antrag bei der eigenen CA unterschreiben lassen,** auf dem Rechner, auf dem sie liegt: mit `subjectAltName` für jede Adresse des Pi, `extendedKeyUsage = serverAuth` (Geräte von Apple verlangen das) und höchstens 825 Tagen. Den Schlüssel der CA nie auf den Pi legen. Gibt es Zwischenzertifikate, gehören sie in dieselbe Datei, hinter das Zertifikat des Pi: `cat unterschrieben.crt zwischen.crt > pi.crt`.
3. **Einspielen,** nachdem `pi.crt` nach `stowly-zertifikat/` auf den Pi kopiert ist:

   ```
   sudo /opt/stowly-print/venv/bin/python -P -m stowly_print cert --own stowly-zertifikat/pi.crt stowly-zertifikat/pi.key
   ```

   `cert --own` prüft vorher: Der Schlüssel passt und hat kein Kennwort, das Zertifikat gilt noch, erlaubt `serverAuth` und deckt mindestens eine Adresse der App (aus `pairing.json`; ohne Kopplung, auf dem Weg von Hand, prüft es nur das Zertifikat selbst). Dann legt es beides nach `/etc/stowly-print/eigen/` (den Schlüssel mit 0600 für `stowly-print`; dort sieht ihn der Dienst, unter `/home` und `/tmp` nicht), stellt `[https]` in der Konfiguration um und startet den Dienst neu. Passt etwas nicht, ändert es nichts und sagt, warum. Es liest beide Dateien genau einmal und legt genau das ab, was es geprüft hat. Die Dateien in `stowly-zertifikat/` braucht danach niemand mehr.
4. **Prüfen:** `sudo /opt/stowly-print/venv/bin/python -P -m stowly_print selftest --no-test-print`, dann in der App „Verbindung prüfen“.

`cert` allein zeigt das geltende Zertifikat: Herkunft, Aussteller, Ablauf, Namen und Adressen und welche Adressen der App es deckt. Mit Schreibschutz (Abschnitt 9) ändern `cert --own` und `cert --stowly` nichts und nennen den Weg über `overlay.sh off`.

**Neu koppeln** behält ein eigenes Zertifikat außerhalb von `tls/`; das von Stowly kommt nur als Rückweg nach `/etc/stowly-print/tls/`. Das gilt, wenn Zertifikat und Schlüssel beide außerhalb liegen; nennt `[https]` nur eines von beiden außerhalb, stellt das Koppeln beide auf `tls/` und sagt es. **Zurück** auf das Zertifikat von Stowly: `sudo /opt/stowly-print/venv/bin/python -P -m stowly_print cert --stowly`. Liegt in `tls/` keins vom letzten Koppeln, legt es das dortige als datierte Kopie (`pi.crt.<Datum>.bak`) daneben; danach neu koppeln.

**Von Hand in `tls/` gelegt** (etwa mit `install.sh --cert` bis 0.7.x; seit 0.8.0 legt `install.sh --cert` es nach `eigen/`, Abschnitt 4): Ein solches Zertifikat stammt nicht vom Koppeln. Das Koppeln hält dann an, bevor es den Code einlöst, und nennt beide Wege: behalten mit `cert --own` und den Dateien aus `tls/`, ersetzen mit `cert --stowly`. Danach den Befehl aus der App noch einmal ausführen; der Dialog in Stowly muss so lange offen bleiben (ist der Code abgelaufen oder der Dialog zu, mit einem neuen).

**Nach dem Update von 0.7.x** kommt dieses Anhalten erst nach der Installation: Erst das neue Programm kennt `cert`. `install.sh` sagt das vorher („Das installierte Programm kennt den Befehl cert noch nicht; die Installation läuft deshalb weiter.“) und endet mit „Angehalten (Meldung oben). Das Programm ist neu und der Dienst läuft damit; Konfiguration und Zertifikate sind unverändert. Gekoppelt ist der Pi erst, wenn nach dem Schritt oben derselbe Befehl aus Stowly noch einmal durchläuft; der Code gilt ab dem ersten Lauf 30 Minuten.“ Selbsttest und Testetikett entfallen dann; sie kommen mit dem nächsten Lauf. Die App zeigt bis dahin weiter „Der Pi richtet sich ein …“; der nächste Lauf geht mit demselben Code, solange er gilt.

## Ablauf von Hand in Kürze

Die Reihenfolge ist wichtig: Der Pi braucht Internet nur beim Installieren. Im eigenen WLAN hat er keins; zurück ins Heim-WLAN geht es seit 0.8.0 jederzeit aus der App.

1. SD-Karte beschreiben, Pi mit dem Heim-WLAN starten
2. Zertifikat erzeugen (am eigenen Rechner)
3. Dateien auf den Pi kopieren
4. `install.sh` (mit Internet)
5. Drucker anschließen, Probedruck
6. Eigenes WLAN einrichten: nach Schritt 7 in der App, oder gleich hier mit `access-point.sh`; umschalten dann in der App oder mit `network.sh own` (darin kein Internet)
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

HTTPS ist auf dem iPhone der einzige Weg zum Pi und auf Android der robustere. Das Zertifikat gilt für IP-Adressen des Pi, nie für einen Namen. Bis 0.7.x war das die Adresse im eigenen WLAN (Vorgabe `10.71.83.1`). Seit 0.8.0 nimmt das eigene WLAN die Adresse aus dem Zertifikat (Abschnitt 6): Wer die Adresse des Pi im Heim-WLAN aufnimmt (`--ip 192.168.1.20`) und sie im Router fest zuweist, erreicht ihn in beiden WLANs unter derselben Adresse. Ein Zertifikat nur für `10.71.83.1` gilt wie bisher. Am eigenen Rechner im Ordner des Repositorys (Linux, macOS oder Git Bash unter Windows):

```
bash pi/make-cert.sh ca --ip 10.71.83.1
```

Das erzeugt in `stowly-zertifikat/` eine eigene Zertifizierungsstelle (`stowly-ca.crt`, `stowly-ca.key`, zehn Jahre) und ein Zertifikat für den Pi (`pi.crt`, `pi.key`, 825 Tage). Das Skript nennt am Ende das Ablaufdatum und den Fingerabdruck der Zertifizierungsstelle.

- **Vorhandene Zertifizierungsstelle**, der die Handys schon vertrauen: `bash pi/make-cert.sh issue --ip 10.71.83.1 --ca-cert meine-ca.crt --ca-key meine-ca.key` (Zwischenzertifikate mit `--chain`). Oder nur einen Antrag erzeugen und dort unterschreiben lassen: `bash pi/make-cert.sh csr --ip 10.71.83.1`; danach mit `bash pi/make-cert.sh show pi.crt` prüfen, dass die IP-Adresse und `serverAuth` darin stehen.
- Immer gilt: Subject Alternative Name mit der IP-Adresse, `extendedKeyUsage = serverAuth`, höchstens 825 Tage (länger nimmt das iPhone nicht an), Schlüssel nur für den Besitzer lesbar.
- `stowly-ca.key` gehört nicht auf den Pi und nicht ins Repository. Wer sie verliert, braucht beim nächsten Zertifikat eine neue Zertifizierungsstelle und muss sie neu auf jedes Handy bringen.
- **Ablauf:** Das Zertifikat des Pi läuft nach 825 Tagen ab (`bash pi/make-cert.sh show stowly-zertifikat/pi.crt` zeigt `notAfter`). Bis 0.7.x sah ein abgelaufenes Zertifikat für die App aus wie „nicht erreichbar"; seit 0.8.0 zeigt die Karte des Druckers den Ablauf (60 Tage vorher gelb), und danach meldet die App „Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.“ Rechtzeitig mit `issue` ein neues ausstellen und mit `cert --own` einspielen (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat); mit Schreibschutz wie unter [Aktualisieren](#aktualisieren-trotz-schreibschutz)). Die Zertifizierungsstelle selbst gilt zehn Jahre.

### Zertifizierungsstelle auf dem Handy

Einmal je Handy `stowly-ca.crt` installieren (nicht `pi.crt`):

- **Android:** Datei aufs Handy bringen (Mail, Cloud, USB). Einstellungen → Sicherheit und Datenschutz → Weitere Sicherheitseinstellungen → Verschlüsselung und Anmeldedaten → Zertifikat installieren → **CA-Zertifikat** → Datei wählen. Die Bezeichnungen weichen je nach Hersteller ab. Chrome vertraut danach dem Pi.
- **iPhone:** Datei per AirDrop, Mail oder aus „Dateien" öffnen → „Profil geladen". Einstellungen → Allgemein → VPN und Geräteverwaltung → das Profil „Stowly Drucker-CA" → Installieren. **Danach zusätzlich:** Einstellungen → Allgemein → Info → Zertifikatsvertrauenseinstellungen → „Stowly Drucker-CA" einschalten. Ohne diesen zweiten Schritt vertraut Safari dem Pi nicht.
- Probe (im WLAN des Pi, nach Schritt 6): `https://10.71.83.1:8443/v1/health` (oder die Adresse aus Abschnitt 6) im Browser zeigt JSON mit `"app":"stowly-print"`, ohne Warnung.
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
- Das Skript sagt vor jedem Schritt, was es tut, und bricht bei einem Fehler ab: Systempakete (`python3-pil`, `python3-usb`, `python3-segno`, `python3-starlette`, `python3-uvicorn`, `python3-venv`, `python3-setuptools`, `fonts-dejavu-core`, `libusb-1.0-0`, `openssl`, `qrencode`, `hostapd`, `dnsmasq`, `iw`, dazu `overlayroot` für den Schreibschutz am Ende), Benutzer `stowly-print` in der Gruppe `plugdev`, Programm in `/opt/stowly-print` (venv mit den Systempaketen, kein FastAPI, kein pydantic), die Brother-Bibliothek von PyPI auf Version und Prüfsumme festgelegt, udev-Regel, die Skripte nach `/opt/stowly-print/pi/`, Konfiguration, Journal nur im Arbeitsspeicher (höchstens 16 MB), Systemdienst mit `Restart=always`, seit 0.8.0 der WLAN-Helfer (Abschnitt 6; hostapd und dnsmasq von Debian bleiben aus), zuletzt eine Probe.
- Gebaut wird mit `python3-setuptools` aus Debian, ohne eigene Bau-Umgebung: das Programm und `packbits` (gibt es nur als Quellpaket). So lädt pip nichts, was nicht in `print/requirements-brother.txt` mit Prüfsumme steht.
- Am Ende steht das **Token** des Druckers: Es kommt in Stowly beim Drucker ins Feld „Token" (Schritt 7) und steht auch in `/etc/stowly-print/stowly-print.toml`.
- **`--cert` und `--key`** (seit 0.8.0): `install.sh` prüft sie zuerst wie `cert --own` und bricht ab, bevor es etwas installiert, wenn sie nicht taugen. Danach legt es sie nach `/etc/stowly-print/eigen/`, und `[https]` zeigt darauf; neu koppeln lässt sie stehen (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)). Bis 0.7.x lagen sie in `tls/`. Mit `--pair` gehen sie nicht: Dort kommt das Zertifikat von Stowly, ein eigenes spielt danach `cert --own` ein.
- **Mit Schreibschutz** (Abschnitt 9) hält `install.sh` seit 0.8.0 vor allem anderen an, denn was es schriebe, wäre nach dem nächsten Neustart fort. Es nennt den Weg über `overlay.sh off` und endet ohne „FEHLER“ mit „Angehalten, geändert ist nichts (Meldung oben).“ (Exit-Code 3).
- Wiederholbar: Ein zweiter Lauf bringt Programm, Dienst und Regeln auf den neuen Stand und lässt die Konfiguration samt Token stehen; mit `--cert` stellt er nur `[https]` auf das neue Zertifikat.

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

## 6. Eigenes WLAN (Access Point)

Reicht das Heim-WLAN im Keller nicht, spannt der Pi ein eigenes WLAN auf, mit dem sich die Handys verbinden. Eingerichtet wird es einmal, im Heim-WLAN: seit 0.9.0 in der App, ohne App mit `access-point.sh`. Danach schaltet man es in der App ein und aus, ohne Neustart. Vorher prüfen: Dienst läuft, Probedruck klappt.

### In der App einrichten

Voraussetzungen:

- **Druckdienst ab 0.9.0:** Nach dem Update von Stowly den Pi einmal neu koppeln (Drucker → „Raspberry Pi koppeln“, dann „Vorhandenen Drucker übernehmen“; Abschnitt „Der einfache Weg“). Token und Drucker bleiben dabei. Beim Weg von Hand `install.sh` noch einmal laufen lassen.
- **https:** Das Gerät erreicht den Pi über seine https-Adresse; „Verbindung prüfen“ nennt sie. Beim Weg von Hand deckt das Zertifikat dafür auch die Adresse im Heim-WLAN (Abschnitt 2). Das Passwort geht nur über HTTPS und direkt an den Pi, nie über http und nie an den Server.
- **Heim-WLAN:** Der Pi ist im Heim-WLAN. Im eigenen WLAN lässt sich nichts einrichten, ändern oder entfernen.

So geht es:

1. Einstellungen → Drucker → „Verbindung prüfen“, dann auf der Karte des Pi „WLAN des Pi …“.
2. Name eingeben (1 bis 32 Zeichen, nicht wie das Heim-WLAN) und Passwort (8 bis 63 Zeichen), beide ohne Umlaute, oder den Vorschlag nehmen. Land und Kanal stehen unter „Weitere Angaben“ (Vorgabe Deutschland, Kanal 6).
3. „Einrichten“. Der Pi speichert und bleibt im Heim-WLAN. Das dauert einige Sekunden, höchstens 30, und geht auch mit Schreibschutz (Abschnitt 9).
4. Das Passwort notieren: Stowly zeigt es nur jetzt, danach kennt es nur der Pi. Der QR-Code daneben verbindet andere Handys.
5. „Ich habe das Passwort notiert.“ ankreuzen, dann „Jetzt umschalten“, oder „Fertig“ und später wie unter [Umschalten](#umschalten).

**Name, Passwort oder Kanal ändern** geht im selben Dialog. Was leer oder unverändert ist, bleibt; mit einem leeren Passwort gilt also das bisherige. Nach einem neuen Namen oder Passwort muss sich jedes Handy einmal neu verbinden, nach einem neuen Kanal nicht. Es gilt ab dem nächsten Wechsel ins eigene WLAN. Was nur `access-point.sh` einstellt (`--hidden`, `--address`, `--interface`), bleibt.

**Entfernen** geht auch dort: Der Pi vergisst Name und Passwort und bleibt im Heim-WLAN.

### Passwort vergessen

- **iPhone, das schon verbunden war:** Es zeigt das Passwort unter Einstellungen → WLAN, beim eigenen WLAN des Pi.
- **Der Pi ist im Heim-WLAN,** oder ein Gerät kommt noch in sein eigenes und schaltet ihn um: in der App ein neues festlegen.
- **Sonst die Rettungsdatei** (seit 0.9.0). Sie bringt den Pi ohne Anmeldung zurück ins Heim-WLAN, auch mit Schreibschutz:
  1. Pi ausschalten, SD-Karte in einen PC stecken. Die Boot-Partition erscheint als Laufwerk `bootfs` (dort liegen auch `config.txt` und `cmdline.txt`). Will Windows einen weiteren Datenträger formatieren: abbrechen, das ist das System des Pi.
  2. Dort eine leere Datei `stowly-heim-wlan` anlegen. Hängt der PC `.txt` an, ist das recht; Groß- und Kleinschreibung ist egal.
  3. Karte zurück in den Pi und ihn dort einschalten, wo das Heim-WLAN hinreicht. Er verbindet sich damit, auch nach jedem weiteren Start, und löscht die Datei.
  4. In der App ein neues Passwort festlegen.

  Verloren geht dabei nichts: Das eigene WLAN bleibt eingerichtet. Lässt sich die Datei nicht löschen, gilt sie beim nächsten Start wieder; dann am PC löschen. Bei einem eigenen WLAN aus 0.7.x, das noch nicht übernommen ist, bewirkt sie nichts (unten, „Aus 0.7.x“).

### Ohne App: access-point.sh

Der andere Weg, im Terminal des Pi und nach `install.sh` (Abschnitt 4 oder „Der einfache Weg“), etwa wenn kein Gerät den Pi über https erreicht oder das eigene WLAN eine feste Adresse braucht (`--address`, unten).

```
sudo bash /opt/stowly-print/pi/access-point.sh --ssid Stowly-Keller --generate-password --stay-home
```

- `--stay-home`: nur einrichten; der Pi bleibt im Heim-WLAN, auch nach dem Neustart, bis man umschaltet. Ohne `--stay-home` gilt das eigene WLAN ab dem nächsten Neustart, wie bis 0.7.x; gleich geht es aus der App oder mit `network.sh own` (unten).
- Statt `--generate-password` geht `--password '…'` (8 bis 63 Zeichen) oder `--password-file`; ohne Angabe fragt das Skript nach. Ein erzeugtes Passwort zeigt es am Ende an, zusammen mit dem WLAN-QR-Code (Abschnitt 8).
- WPA2 (CCMP), Kanal 6, Land `DE` (änderbar mit `--channel` und `--country`). Vorher nennt das Skript die Adresse, die der Pi im eigenen WLAN hätte, und den Bereich für die Handys.
- Ein zweiter Lauf schreibt alles neu, auch den Modus nach dem Neustart (mit oder ohne `--stay-home`). Läuft das eigene WLAN gerade, gelten neuer Name, neues Passwort und neuer Kanal ab dem nächsten Wechsel oder Neustart.
- **Sichtbare SSID** ist die Vorgabe. `--hidden` versteckt sie; davon rät Apple ab, iPhones verbinden sich dann unzuverlässig. Der QR-Code aus der App nennt das Verstecken nicht (der von `access-point.sh` schon); damit tritt ein Handy womöglich nicht bei, dann das Netz von Hand eintragen.
- Mit Schreibschutz (Abschnitt 9) bricht das Skript ab; erst `overlay.sh off`, neu starten. Ohne den WLAN-Helfer aus `install.sh` ab 0.8.0 bricht es ebenfalls ab und sagt, was fehlt.

### Umschalten

In der App unter Einstellungen → Drucker, auf der Karte des Pi „WLAN des Pi …“, dann „Heim-WLAN“ oder „Eigenes WLAN“ und „Umschalten“. Den Knopf gibt es, wenn der Pi eben geantwortet hat („Verbindung prüfen“); ist noch kein eigenes WLAN eingerichtet, führt er zum Einrichten (seit 0.9.0). Der Pi wechselt wenige Sekunden nach seiner Antwort und ist im bisherigen WLAN dann nicht mehr zu erreichen: Handy mit dem anderen WLAN verbinden, dann „Verbindung prüfen“. Der gedachte Ablauf: zu Hause umschalten, dann den Pi in den Keller tragen.

- Die Karte zeigt danach „WLAN: Heim-WLAN“ oder „WLAN: eigenes WLAN „Stowly-Keller““, im eigenen WLAN dazu die Reichweite, während eines Wechsels „Wechsel: läuft gerade“ und nach einem gescheiterten „Letzter Wechsel:“ mit dem Satz des Pi.
- Der Pi prüft sich selbst. Läuft das eigene WLAN nach 60 Sekunden nicht, geht er zurück ins Heim-WLAN. Ist das Heim-WLAN nach 2 Minuten nicht verbunden, geht er zurück ins eigene. Den Grund zeigt die App beim nächsten Prüfen.
- Der Modus gilt auch nach Strom aus und an, mit Schreibschutz ebenso: Der Pi schreibt dafür genau eine Datei (`/etc/stowly-print/network.conf`) kurz am Schreibschutz vorbei auf die Karte. Geht das nicht, zeigt die App „gilt bis zum Ausschalten“.
- Im eigenen WLAN hat der Pi kein Internet und keine Verbindung zum Server. Kein vorgetäuschtes Internet: Der Pi nennt sich als Router, leitet aber nichts weiter, und er hat kein DNS. Android fragt deshalb beim Verbinden „Dieses Netzwerk hat keinen Internetzugriff. Verbunden bleiben?“: **Ja**, sonst schickt Chrome die Anfragen an den Pi ins Mobilnetz. Das iPhone bleibt nach einmaligem Verbinden.
- Ein Druckdienst vor 0.8.0 kann nicht umschalten; die Karte sagt dann „Umschalten kann erst der neue Druckdienst; einmal neu koppeln.“

### Gleiche Adresse in beiden WLANs

Im eigenen WLAN behält der Pi die Adresse, die er im Heim-WLAN hat, etwa `192.168.1.20`: die aus seinem Zertifikat (nach dem Koppeln die, die Stowly geprüft und in die App geschrieben hat; bei einem eigenen Zertifikat dessen Adresse im Heimnetz). So gilt das Zertifikat in beiden WLANs, und die App braucht keine zweite Adresse. Das Netz des eigenen WLANs ist klein, hier `192.168.1.16/28`; liegt die Adresse am Rand eines solchen Netzes, wird es größer. Die Handys bekommen Adressen daraus, hier `192.168.1.21` bis `192.168.1.30`, nie die des Pi. Gerechnet wird bei jedem Wechsel neu.

- **Feste Adresse im Router:** Damit die Adresse bleibt, sollte der Router sie dem Pi immer geben. In der FRITZ!Box etwa unter Heimnetz → Netzwerk, beim Pi „Bearbeiten“, dann die Einstellung, die ihm immer dieselbe IPv4-Adresse zuweist; ihr Wortlaut hängt von der Fassung von FRITZ!OS ab. Bekommt der Pi doch eine andere, einmal neu koppeln (Abschnitt „Der einfache Weg“); beim nächsten Wechsel nimmt er die neue.
- Nennt das Zertifikat mehrere Adressen im Heimnetz, gilt die, die der Pi gerade hat, sonst die vom letzten Wechsel, sonst die erste.
- Ohne passendes Zertifikat (eingerichtet von Hand ohne Koppeln, oder eins nur für `10.71.83.1`) gilt `10.71.83.1/24` wie bis 0.7.x; die Handys bekommen dann `10.71.83.50` bis `10.71.83.150`. `--address` legt eine Adresse fest, etwa `--address 10.71.83.1/24` (privat, Präfix /16 bis /29), und geht immer vor; dann das Zertifikat auch für diese Adresse ausstellen.
- Hat der Pi zusätzlich eine Adresse im selben Netz, etwa über ein Netzwerkkabel, schaltet er nicht ins eigene WLAN um, auch nicht beim Start (dort wartet er dafür bis zu 30 Sekunden, bis NetworkManager das Kabel eingerichtet hat). Er bleibt im Heim-WLAN unter seiner Adresse dort; die App nennt den Grund („Eine andere Schnittstelle des Pi (etwa das Netzwerkkabel) hat eine Adresse im selben Netz wie das eigene WLAN. …“). Dann das Kabel abziehen oder mit `--address` ein anderes Netz wählen.

### Von Hand per SSH

Ein Rettungsweg, etwa wenn die App den Pi nicht erreicht:

```
sudo bash /opt/stowly-print/pi/network.sh status     # WLAN, Adresse, Reichweite, letzter Fehler
sudo bash /opt/stowly-print/pi/network.sh home       # ins Heim-WLAN
sudo bash /opt/stowly-print/pi/network.sh own        # ins eigene WLAN
```

Läuft die SSH-Verbindung über das WLAN, das gerade geht, reißt sie ab; der Wechsel läuft trotzdem weiter (Verlauf: `journalctl -u stowly-network-manual`). Im eigenen WLAN: Laptop mit „Stowly-Keller“ verbinden, `ssh <benutzer>@192.168.1.20` (die Adresse nennt `network.sh status`, in der App steht sie beim Drucker unter „Bearbeiten“; ohne passendes Zertifikat `10.71.83.1`). Geht gar nichts: die Rettungsdatei ([Passwort vergessen](#passwort-vergessen)), oder Tastatur und Bildschirm an den Pi, dann derselbe Befehl.

**Entfernen ohne App:** `sudo bash /opt/stowly-print/pi/access-point.sh --remove`. Ist der Pi gerade im eigenen WLAN, wechselt er zuerst ins Heim-WLAN; klappt das nicht, bleibt alles, wie es ist. Danach bleibt er im Heim-WLAN, auch nach dem Neustart. Ein eigenes WLAN aus 0.7.x, das nicht übernommen ist (Absatz „Aus 0.7.x“), entfernt `--remove` wie bis 0.7.x, ohne Wechsel: Es läuft bis zum Neustart weiter (`sudo reboot`), danach gilt das Heim-WLAN. Endete die Übernahme mittendrin, erst `install.sh` noch einmal laufen lassen; bis dahin bricht `--remove` mit „Nichts entfernt.“ ab.

**Aus 0.7.x:** Ein damit eingerichtetes eigenes WLAN übernimmt `install.sh` beim Aktualisieren (`access-point.sh --migrate`): Name, Passwort, Kanal, Land und Sichtbarkeit bleiben, und der Pi bleibt im eigenen WLAN. Bis zum nächsten Neustart läuft es noch auf die alte Art; danach schaltet es der neue Helfer, und das Umschalten aus der App geht. Endet `install.sh` mittendrin (Strg+C, SSH-Verbindung weg, Strom weg), kommt beim nächsten Start trotzdem ein eigenes WLAN: das alte, solange die Übernahme hostapd aus 0.7.x noch nicht abgeschaltet hat, sonst schon das neue. Im ersten Fall zeigt `journalctl -u stowly-network -b` „Beim Start: eigenes WLAN aus 0.7.x (Übernahme unterbrochen); install.sh noch einmal laufen lassen.“ Ein neuer Lauf von `install.sh` bringt die Übernahme zu Ende. Bis dahin wechselt der Pi nicht ins Heim-WLAN, weder aus der App noch mit `network.sh home` („Die Übernahme des eigenen WLANs aus 0.7.x ist nicht fertig: …“): `/etc/NetworkManager/conf.d/99-stowly-ap.conf` aus 0.7.x hält NetworkManager von wlan0 fern, bis die Übernahme sie entfernt. Die Reichweite lässt sich bis dahin schon einstellen (App oder `network.sh power`); sie bleibt, und nach der Übernahme startet der Pi im eigenen WLAN. Scheitert die Übernahme, etwa weil die erste Zeile von `/etc/hostapd/hostapd.conf` von Hand geändert ist, sagt `install.sh` das („Das eigene WLAN aus 0.7.x bleibt, wie es ist (Meldung oben); …“). Das alte eigene WLAN läuft dann weiter wie bisher, auch nach jedem Neustart. `network.sh status` zeigt „Eigenes WLAN: läuft, aber nicht mit access-point.sh eingerichtet …“, und die App zeigt „WLAN: eigenes WLAN“ ohne Namen und ohne „WLAN des Pi …“. Umschaltbar wird es mit `access-point.sh` und denselben Angaben. Bis dahin lehnt `network.sh home` den Wechsel ab, ohne etwas anzuhalten; ganz entfernen geht mit `access-point.sh --remove` wie bis 0.7.x, wirksam ab dem Neustart.

- **Die Adresse ändert sich dabei** (ohne Netzwerkkabel, etwa beim Pi Zero W): Nach dem Neustart hat der Pi im eigenen WLAN die Adresse aus seinem Zertifikat, nach dem Koppeln also meist die aus dem Heim-WLAN, statt `10.71.83.1`. Eine von Hand in der App eingetragene Adresse mit `10.71.83.1` geht dann nicht mehr: beim Drucker unter „Bearbeiten“ entfernen; die Adressen aus dem Koppeln gelten jetzt auch im eigenen WLAN.
- **Am Netzwerkkabel bleibt `10.71.83.1/24`:** Hat beim Aktualisieren eine andere Schnittstelle eine Adresse im Heimnetz (10.x, 172.16–31.x, 192.168.x), meist das Kabel, behält die Übernahme `10.71.83.1/24` als feste Adresse wie bis 0.7.x. `install.sh` sagt das: „Übernommen: „Stowly-Keller“, Kanal 6, Land DE, feste Adresse 10.71.83.1/24 wie bisher (…)“; in der Klammer steht der Grund, etwa „eth0 hängt mit 192.168.1.30/24 im Heimnetz“ oder „eth0 liegt im selben Netz wie 192.168.1.20 aus dem Zertifikat“. Mit der Adresse aus dem Zertifikat läge das eigene WLAN im Netz des Kabels, spätestens nach dem Koppeln darüber, und der Pi schaltete nicht um. Eine von Hand eingetragene Adresse mit `10.71.83.1` gilt weiter. Wer trotzdem dieselbe Adresse wie im Heim-WLAN will (etwa weil das Kabel in einem anderen Netz hängt), ruft `access-point.sh` mit denselben Angaben noch einmal auf, ohne `--address`.
- War die Adresse mit `--address` auf ein anderes Netz als `10.71.83.1/24` gestellt, bleibt diese. Ein Zertifikat nur für `10.71.83.1` (Weg von Hand) behält `10.71.83.1`.
- Wurde das eigene WLAN vor dem Aktualisieren mit `access-point.sh --remove` entfernt (der Weg bis 0.7.x), gibt es nichts zu übernehmen: dann mit denselben Angaben neu einrichten, in der App oder mit `access-point.sh --stay-home`.

Probe: Handy mit dem eigenen WLAN verbinden, `http://192.168.1.20:8080/v1/health` öffnen (ohne passendes Zertifikat `http://10.71.83.1:8080/v1/health`).

## Reichweite

Im eigenen WLAN lässt sich die Reichweite **verringern**, etwa damit das WLAN nicht bis auf die Straße reicht: in der App bei „WLAN des Pi …“ unter „Reichweite“ (normal, mittel, gering) mit „Übernehmen“, oder per SSH:

```
sudo bash /opt/stowly-print/pi/network.sh power mittel     # normal, mittel oder gering
```

- „normal“ ist die Vorgabe des Treibers, „mittel“ etwa 12 dBm, „gering“ etwa 6 dBm (`iw dev wlan0 set txpower auto`, `fixed 1200`, `fixed 600`). Was der Treiber wirklich eingestellt hat, zeigen `iw dev wlan0 info` (Zeile `txpower`) und `network.sh status` („wirksam laut iw: … dBm“). Ob der WLAN-Chip des Pi Zero die Einstellung befolgt, ist am Gerät noch nicht geprüft (Prüfliste R10).
- Sie gilt nur im eigenen WLAN, sofort. Im Heim-WLAN bleibt sie gespeichert und gilt beim nächsten Wechsel.

**Mehr Reichweite geht per Software nicht:** Die Vorgabe ist schon die erlaubte Höchstleistung (100 mW bei 2,4 GHz). Die App sagt dazu: „Mehr als „normal“ geht nicht: Das ist schon die höchste erlaubte Sendeleistung. Weniger hält das eigene WLAN näher beim Pi.“ Was hilft:

- Der Aufstellort: nicht auf den Boden, nicht hinter Metall oder die Tiefkühltruhe; lieber hoch und frei.
- Ein anderer Kanal, wenn die WLANs der Nachbarn stören: 1 oder 11, im Heim-WLAN in der App unter „WLAN des Pi …“ (das Passwort leer lassen) oder mit `access-point.sh`, denselben Angaben und `--channel`. Er gilt ab dem nächsten Wechsel ins eigene WLAN.
- Ein WLAN-Stick mit Antenne. Der Pi Zero W hat nur eine USB-Buchse für Daten, und an der hängt der Drucker; es braucht also einen USB-Hub. Mit `access-point.sh … --interface wlan1` spannt der Stick das eigene WLAN auf. Bleibt `wlan0` dabei im Heim-WLAN, braucht das eigene WLAN ein anderes Netz: `--address 10.71.83.1/24`. Ungeprüft.
- Ein gewöhnlicher Access Point oder Repeater des Heim-WLANs im Keller. Dann bleibt der Pi einfach im Heim-WLAN.

## 7. Drucker in Stowly anlegen

In der App unter Einstellungen → Drucker → „Drucker hinzufügen", Art „direkt (Raspberry Pi)":

| Feld | Wert |
|---|---|
| Adressen, in dieser Reihenfolge | `https://10.71.83.1:8443` und `http://10.71.83.1:8080`; mit einem Zertifikat auch für die Adresse im Heim-WLAN (Abschnitt 2) stattdessen diese, etwa `https://192.168.1.20:8443` und `http://192.168.1.20:8080` |
| Token | das Token aus Schritt 4 |
| Drucker im Dienst | leer lassen (= der erste Drucker der Konfiguration) |

- Der Ursprung der App muss in der Konfiguration des Pi stehen (`origins`, Schritt 4). Fehlt er, zeigt die App den Drucker als „blockiert".
- Danach mit dem Handy im WLAN des Pi „Verbindung prüfen". Die App weist den Pi über `nonce` und `proof` nach; ein fremdes Gerät unter derselben Adresse geht nicht als Drucker durch.
- **HTTP** geht nur in Chrome ab Version 142 (Local Network Access); Chrome fragt einmal je Ursprung um Erlaubnis. Auf dem iPhone geht nur HTTPS. Klappt keins von beiden, bietet die App „Über die Seite des Druckers drucken" an (`http://<Adresse des Pi>:8080/p`, docs/etiketten.md 5.7).

## 8. WLAN-QR-Code für den Kellereingang

Die App zeigt den QR-Code nach dem Einrichten und nach einem neuen Passwort, `access-point.sh` im Terminal, dazu seinen Inhalt (`WIFI:T:WPA;S:…;P:…;;`). Zum Ausdrucken auf einem beliebigen Rechner mit `qrencode`:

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

Das WLAN lässt sich auch mit Schreibschutz umschalten (seit 0.8.0) und das eigene in der App einrichten, ändern und entfernen (seit 0.9.0): Modus, Reichweite und Einrichtung gelten auch nach Strom aus und an. `overlay.sh status` nennt das WLAN und ob es so bleibt. `install.sh`, `access-point.sh`, das Koppeln und `cert --own` halten dagegen an und nennen den Weg über `overlay.sh off`. Auf einem Pi, auf dem Stowly noch nie installiert war, gibt es `overlay.sh` unter `/opt` noch nicht; das Koppeln nennt dann `sudo raspi-config nonint do_overlayfs 1`, und das tut auch `overlay.sh off`.

Das Skript benutzt `raspi-config` (`raspi-config nonint do_overlayfs 0`): Das trägt `overlayroot=tmpfs` in die Kernel-Befehlszeile ein (Paket `overlayroot`, kommt mit `install.sh`) und macht die Boot-Partition in `/etc/fstab` nur lesbar. Klappt es nicht, von Hand: `sudo raspi-config` → Performance Options → Overlay File System → „Ja" für das Overlay und „Ja" für die schreibgeschützte Boot-Partition.

Zurück: `sudo bash pi/overlay.sh off` (oder derselbe Menüpunkt mit „Nein"), neu starten. Danach ist das Wurzelverzeichnis wieder beschreibbar, die Boot-Partition aber noch nicht: Die ändert `raspi-config` nur, solange kein Overlay läuft. Zum Aktualisieren genügt das. Braucht ein Systemupdate (`apt`) die Boot-Partition, nach dem Neustart ein zweites Mal `sudo bash pi/overlay.sh off` und noch einmal neu starten.

## Aktualisieren trotz Schreibschutz

Im eigenen WLAN hat der Pi kein Internet; neue Dateien kommen über sein WLAN (oder im Heim-WLAN, dann geht auch Schritt 5 ohne Umweg). Die neuen Ordner `print/` und `pi/` vorher im Heim-WLAN auf den Laptop holen: aus dem Repository (Abschnitt 3) oder als Paket von Stowly, `curl -fsSLO http://<NAS>:8010/api/pi/bundle.tar.gz` (unter Windows `curl.exe`) und `tar -xzf bundle.tar.gz`; sie liegen dann im Ordner `stowly/`, und Schritt 2 läuft von dort.

1. Laptop mit dem WLAN des Pi verbinden. `ssh <benutzer>@<Adresse des Pi>` (Abschnitt 6; ohne passendes Zertifikat `10.71.83.1`. Ein Pi, der noch 0.7.x hat, ist im eigenen WLAN bis zum Neustart nach Schritt 3 unter `10.71.83.1` bzw. der mit `--address` gewählten Adresse), dort `sudo bash /opt/stowly-print/pi/overlay.sh off`, `sudo reboot`. Die Boot-Partition bleibt dabei nur lesbar; für die Schritte hier ist das recht.
2. Neue Ordner hinüberkopieren: `ssh <benutzer>@<Adresse des Pi> mkdir -p stowly`, dann `scp -r print pi <benutzer>@<Adresse des Pi>:stowly/`
3. Auf dem Pi: `cd ~/stowly && sudo bash pi/install.sh --offline` (ohne Internet: nur das Programm, Dienst und Regeln neu; Konfiguration und Token bleiben). Ein neues eigenes Zertifikat zusätzlich mit `--cert pi.crt --key pi.key` (beide Dateien in `~/stowly`, sonst mit ihrem Pfad); es kommt wie mit `cert --own` nach `/etc/stowly-print/eigen/`. Ein eigenes WLAN aus 0.7.x übernimmt es dabei (Abschnitt 6, „Aus 0.7.x“). Bricht der Lauf ab, etwa weil die SSH-Verbindung abreißt, Schritt 3 noch einmal. Ohne Neustart dazwischen ist der Pi weiter unter `10.71.83.1` erreichbar; nach einem Neustart je nach Stelle dort oder schon unter der Adresse aus dem Zertifikat. Danach einmal Stowly mit einem Gerät im WLAN des Pi öffnen oder dort „Verbindung prüfen“: So erfahren alle Geräte die neue Version des Druckdienstes (seit 0.9.0). Bis dahin urteilt die App nach der alten, etwa bei gedrehten Etiketten.
4. Konfiguration ändern (Token, Ursprünge, Drucker): `sudo nano /etc/stowly-print/stowly-print.toml`, dann `sudo systemctl restart stowly-print`.
5. Braucht ein Update neue Pakete oder eine neue Brother-Bibliothek (das steht dann in den Änderungen): in der App aufs Heim-WLAN umschalten (oder `sudo bash /opt/stowly-print/pi/network.sh home`), `cd ~/stowly && sudo bash pi/install.sh`, dann wieder ins eigene WLAN umschalten. Neu einrichten muss man es nicht. Bis 0.7.x ging das nur über `access-point.sh --remove` und zwei Neustarts. Ein Systemupdate (`sudo apt full-upgrade`) braucht zusätzlich die beschreibbare Boot-Partition (Abschnitt 9, „Zurück").
6. Zuletzt `sudo bash /opt/stowly-print/pi/overlay.sh on`, `sudo reboot`.

## Konfiguration

`/etc/stowly-print/stowly-print.toml` (Beispiel: [`stowly-print.example.toml`](stowly-print.example.toml)). Nach einer Änderung: `sudo systemctl restart stowly-print`; mit Schreibschutz vorher `overlay.sh off`.

| Schlüssel | Bedeutung | Vorgabe |
|---|---|---|
| `token` | Token des Druckers, mindestens 16 Zeichen; dasselbe steht in Stowly beim Drucker | Pflicht |
| `origins` | Ursprünge der App, die direkt drucken dürfen, etwa `["https://stowly.home"]` | `[]` |
| `log_level` | `critical`, `error`, `warning`, `info`, `debug` | `info` |
| `[http]` `enabled`, `host`, `port` | HTTP-Zugang | an, `0.0.0.0`, `8080` |
| `[https]` `enabled`, `host`, `port`, `certificate`, `key` | HTTPS-Zugang; nur mit Zertifikat und Schlüssel. Taugen die nicht, bleibt HTTPS aus und HTTP läuft trotzdem; den Grund nennt das Journal. Ein eigenes Zertifikat stellt `cert --own` oder `install.sh --cert` ein (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)) | aus, `0.0.0.0`, `8443` |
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
| Antwortet er? | auf dem Pi `curl -s http://127.0.0.1:8080/v1/health`; vom Handy im WLAN des Pi `http://<Adresse des Pi>:8080/v1/health` (die Adresse nennt `network.sh status`) |
| HTTPS? | von einem Laptop im WLAN des Pi: `curl --cacert stowly-ca.crt https://<Adresse des Pi>:8443/v1/health`; Herkunft, Ablauf und die Adressen der App, die das Zertifikat deckt: `sudo /opt/stowly-print/venv/bin/python -P -m stowly_print cert` |
| HTTPS bleibt aus, im Journal „HTTPS bleibt aus: …“ | Der Grund steht dabei; HTTP läuft trotzdem. „Der Schlüssel ist mit Kennwort geschützt“: Der Dienst startet ohne Eingabe und fragt nie danach; ohne Kennwort ablegen (`openssl pkey -in alt.key -out neu.key`) und mit `cert --own` einspielen. „Der Schlüssel passt nicht zum Zertifikat“: `cert` zeigt, welche Dateien `[https]` nennt; das passende Paar mit `cert --own` einspielen. „… ist für stowly-print nicht lesbar“ oder „… fehlt“: Unter `/home`, `/root` und `/tmp` sieht der Dienst nichts; `cert --own` legt Kopien nach `/etc/stowly-print/eigen/` (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)) |
| Drucker meldet `offline` | nicht am USB gefunden: eingeschaltet (der QL-600 schaltet sich womöglich selbst aus)? Editor-Lite-Modus aus? Kabel an der Daten-Buchse? `lsusb`. Nach einem Druckertausch: Eine Adresse mit Produktnummer (`usb://04f9:2028`) passt nur auf das alte Modell, eine mit Seriennummer nur auf das alte Gerät; in der Konfiguration bei `address` `usb://04f9` eintragen und den Dienst neu starten, wie unten bei „Anderer Drucker am Pi“. Neu koppeln schreibt die Adresse nicht um, nennt aber beim ersten Brother mit Adresse am USB am Ende, was einzutragen ist (seit 0.8.0) |
| Drucker meldet `config` | Modell, Adresse oder Rolle passen nicht, oder die Brother-Bibliothek fehlt; Grund im Journal |
| Anderer Drucker am Pi, etwa QL-600 statt QL-570 | neu koppeln, mit eingeschaltetem Drucker (im eigenen WLAN oder mit Schreibschutz in der Reihenfolge unter „Neu koppeln“ im Abschnitt „Der einfache Weg“): Das Koppeln erkennt das Modell am USB (den QL-600 ab Stowly 0.7.1); steht bei `address` die Produkt- oder Seriennummer des alten, nennt es stattdessen, was einzutragen ist (seit 0.8.0). Ohne neues Koppeln: `sudo nano /etc/stowly-print/stowly-print.toml`, bei `model` das Modell eintragen (steht bei `address` die Produkt- oder Seriennummer des alten, dort auch `usb://04f9`), dann `sudo systemctl restart stowly-print`; mit Schreibschutz vorher `overlay.sh off` und neu starten, danach `overlay.sh on` und wieder neu starten (Abschnitt 9). `curl -s http://127.0.0.1:8080/v1/health` zeigt danach das Modell und unter `status`, ob er erreichbar ist |
| `no_media`, `cover_open`, `media_mismatch` | Rolle leer, Deckel offen, andere Rolle eingelegt als das Etikett braucht (seit 0.5.0 mit Satz, etwa „Eingelegt: 62 mm endlos; das Etikett braucht 29 × 90 mm gestanzt.“; es geht nichts an den Drucker) |
| App zeigt den Drucker als „blockiert" | Ursprung der App fehlt in `origins` |
| App: „Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.“ (seit 0.8.0) | Die https-Adresse scheiterte sofort. Probe, wie die App sie anbietet: `https://<Adresse des Pi>:8443/v1/health` im Browser dieses Geräts. Warnt er vor dem Zertifikat, fehlt dem Gerät die CA (iPhone: auch das volle Vertrauen, Abschnitt 2), oder das Zertifikat ist abgelaufen (`cert` zeigt den Ablauf). Lädt die Seite gar nicht, ist HTTPS am Pi aus (`cert`; Journal „HTTPS bleibt aus: …“) oder der Pi nicht erreichbar. Beim Zertifikat von Stowly bietet die App „CA von Stowly laden“, ebenso nach einem Koppeln, vor dem der Pi ein eigenes gemeldet hat (dann nennt sie beide CAs, bis „Verbindung prüfen“ ihn wieder erreicht); ein abgelaufenes ersetzt neu koppeln, ein eigenes `cert --own` |
| App: „Der Browser sperrt die http-Adresse des Pi.“ (seit 0.8.0) | Stowly läuft über HTTPS, und daraus lässt der Browser keine Anfrage an eine http-Adresse zu (Mixed Content; nur Chrome ab 142 mit der Erlaubnis fürs lokale Netz). Fehlt beim Drucker unter „Bearbeiten“ die https-Adresse des Pi: neu koppeln. Bis dahin „Über die Seite des Druckers drucken“ |
| App zeigt „nicht erreichbar", Browser aber geht | Android im eigenen WLAN ohne „Verbunden bleiben" (Abschnitt 6). Bis 0.7.x zeigte die App so auch Probleme mit dem Zertifikat (Zeilen darüber) |
| Welches WLAN gerade? | `sudo bash /opt/stowly-print/pi/network.sh status`: Modus, Adresse, Reichweite, ob es nach Strom aus und an gilt, letzter Fehler. Verlauf: `journalctl -u stowly-network -u stowly-network-request -u stowly-network-manual -b` |
| WLAN erscheint nicht | `systemctl status stowly-hostapd`, `journalctl -u stowly-hostapd -b`; Land passend (in der App unter „Weitere Angaben“, sonst `--country`)? `nmcli device status` muss `wlan0` als `unmanaged` zeigen, sonst greift NetworkManager ein; `rfkill list` darf für das WLAN keine Sperre zeigen. Nach 60 Sekunden ohne eigenes WLAN geht der Pi von selbst zurück ins Heim-WLAN |
| Handy bekommt keine Adresse | `systemctl status stowly-dnsmasq`; `ip address show wlan0` muss die Adresse aus `network.sh status` zeigen. dnsmasq läuft nur im eigenen WLAN, nie im Heim-WLAN |
| „WLAN des Pi …" fehlt in der App | Der Pi hat eben nicht geantwortet („Verbindung prüfen“), oder ihm fehlt der WLAN-Helfer (`install.sh` noch einmal). Oder ein eigenes WLAN aus 0.7.x läuft, das nicht übernommen ist (Zeile zu `network.sh status` weiter unten). Ein Druckdienst vor 0.8.0 kann nicht umschalten: einmal neu koppeln (aus dem eigenen WLAN eines Pi mit 0.7.x wie unter „Neu koppeln“) |
| App meldet „nicht eingerichtet“ oder „kein eigenes WLAN mehr eingerichtet“ | In der App einrichten oder `access-point.sh --stay-home` laufen lassen (Abschnitt 6) |
| Einrichten in der App: erst mit dem neuen Druckdienst | Auf dem Pi läuft noch 0.8.x: einmal neu koppeln (Abschnitt „Der einfache Weg“) |
| Einrichten in der App: nur über https (`https_required`) | Das Gerät erreicht den Pi gerade nur über http, und darüber geht kein Passwort. Diesem Gerät die CA hinter dem Zertifikat des Pi geben (Abschnitt „Wer wem vertrauen muss“), oder ein Gerät nehmen, das den Pi schon über https erreicht. Steht auf der Karte „HTTPS: aus“, oder fehlt beim Drucker unter „Bearbeiten“ die https-Adresse: neu koppeln. Steht dort die http-Adresse vor der https-Adresse: umdrehen. Ohne https geht `access-point.sh` |
| Einrichten in der App: Der Pi ist im eigenen WLAN (`own_active`) | erst ins Heim-WLAN umschalten, dann einrichten, ändern oder entfernen |
| Einrichten in der App: Reste aus 0.7.x (`takeover_unfinished`) | Am Pi liegt noch das eigene WLAN aus 0.7.x. `install.sh` noch einmal laufen lassen; meldet es, dass das alte bleibt, wie es ist, `access-point.sh` mit denselben Angaben (Abschnitt 6, „Aus 0.7.x“) |
| Einrichten in der App: nicht gespeichert (`setup_failed`) | Es gilt, was vorher galt. `journalctl -u stowly-network-request -b` nennt den Grund, nie das Passwort. Steht dort „Eine brauchbare Einrichtung gibt es noch nicht; …“: noch einmal, mit Name und Passwort. Sonst ließ sich die Karte nicht beschreiben: `df -h /`, mit Schreibschutz `df -h /media/root-ro` (voll?), neu starten; hilft das nicht, ist womöglich die Karte defekt |
| Einrichten in der App: keine Antwort (`no_answer`) | Der Pi brauchte länger als 30 Sekunden und hat vielleicht trotzdem gespeichert. „Verbindung prüfen“: Nennt „WLAN des Pi …“ den neuen Namen, ist er gespeichert. Im Zweifel noch einmal mit denselben Angaben, das schadet nie. Verlauf: `journalctl -u stowly-network-request -b` |
| Passwort des eigenen WLANs vergessen | Abschnitt 6, [Passwort vergessen](#passwort-vergessen) |
| Der Pi bleibt trotz Rettungsdatei im eigenen WLAN | Liegt sie auf der Boot-Partition, neben `config.txt`, und heißt sie genau `stowly-heim-wlan` (oder mit `.txt`)? Ein Ordner mit dem Namen zählt nicht. `journalctl -u stowly-network -b` zeigt „Beim Start: Auf der Boot-Partition liegt stowly-heim-wlan, also Heim-WLAN.“ Sie wirkt erst mit dem Druckdienst ab 0.9.0 und nicht bei einem eigenen WLAN aus 0.7.x, das noch nicht übernommen ist |
| App meldet „wechselt gerade schon“ | Ein Wechsel läuft, samt Selbstprüfung und Rückfall höchstens etwa 4 Minuten; danach noch einmal. Holt der Helfer den Auftrag gar nicht ab, meldet ein Versuch nach einer Minute „kann gerade nicht umschalten“ (Zeile darunter) |
| App meldet „kann gerade nicht umschalten“ oder beim Einrichten, dass der Pi keine Aufträge annimmt | Der WLAN-Helfer hat den vorigen Auftrag eine Minute lang nicht abgeholt (bis dahin zeigte die Karte „Wechsel: läuft gerade“), einen zum Einrichten 30 Sekunden lang nicht, oder der Auftrag ließ sich nicht ablegen. Einen liegen gebliebenen Auftrag verwirft der Druckdienst dabei (`journalctl -u stowly-print -b`: „… ist verworfen …“); ausgeführt wird er nicht mehr, auch nicht später. `systemctl status stowly-network-request.path` muss `active (waiting)` zeigen; sonst `install.sh` wiederholen (einen dann noch liegenden Auftrag verwirft es, bevor es die Pfad-Unit startet). Ein Neustart des Pi hilft meist. Danach in der App noch einmal umschalten |
| Nach dem Umschalten ist der Pi nicht zu finden | Im anderen WLAN suchen: Im eigenen WLAN hat er dieselbe Adresse wie im Heim-WLAN (Abschnitt 6). Scheitert ein Wechsel, ist er nach wenigen Minuten wieder im bisherigen WLAN. Rettungsweg: SSH oder Tastatur und Bildschirm, dann `sudo bash /opt/stowly-print/pi/network.sh home`; ohne beides die Rettungsdatei (Abschnitt 6, [Passwort vergessen](#passwort-vergessen)) |
| App zeigt „gilt bis zum Ausschalten“ | Die Karte ließ sich nicht beschreiben (Schreibschutz). `network.sh status` zeigt dasselbe; `journalctl -u stowly-network-request -b` nennt, was beim Schreiben scheiterte. Nach Strom aus und an gilt der vorige Modus |
| Eigenes WLAN geht nicht: andere Schnittstelle im selben Netz | Der Pi bleibt im Heim-WLAN unter seiner Adresse dort, auch nach einem Neustart. Netzwerkkabel abziehen, oder mit `access-point.sh … --address 10.71.83.1/24` ein anderes Netz wählen |
| Reichweite ändert sich nicht | `iw dev wlan0 info` zeigt bei `txpower`, was der Treiber eingestellt hat. Manche Firmware übergeht die Einstellung; dann hilft nur der Aufstellort (Abschnitt [Reichweite](#reichweite)) |
| Nach dem Update von 0.7.x erreicht die App den Pi im eigenen WLAN nicht mehr | Ohne Netzwerkkabel beim Aktualisieren hat der Pi seit dem ersten Neustart danach dort die Adresse aus seinem Zertifikat, meist die aus dem Heim-WLAN, nicht mehr `10.71.83.1` (Abschnitt 6, „Aus 0.7.x“). Eine von Hand eingetragene Adresse mit `10.71.83.1` geht dann nicht mehr; die Adressen aus dem Koppeln gelten jetzt auch im eigenen WLAN. Hing dabei ein Kabel im Heimnetz, bleibt `10.71.83.1` (die Meldung „Übernommen: …“ von `install.sh` sagt es). `network.sh status` nennt die Adresse |
| `network.sh status`: „Eigenes WLAN: läuft, aber nicht mit access-point.sh eingerichtet …“; in der App fehlt „WLAN des Pi …“ | Die Übernahme aus 0.7.x scheiterte (Meldung von `install.sh`, Abschnitt 6, „Aus 0.7.x“); das alte eigene WLAN läuft wie bisher. `access-point.sh` mit denselben Angaben einmal laufen lassen, dann in der App „Verbindung prüfen“ |
| `journalctl -u stowly-network -b`: „Beim Start: eigenes WLAN aus 0.7.x (Übernahme unterbrochen); install.sh noch einmal laufen lassen.“ | `install.sh` endete mitten in der Übernahme aus 0.7.x. Das alte eigene WLAN läuft wie bisher; `network.sh status` nennt schon das eingerichtete WLAN. Ins Heim-WLAN wechselt der Pi erst nach der Übernahme (die App nimmt den Wechsel an; nach „Verbindung prüfen“ zeigt die Karte „Letzter Wechsel: Die Übernahme des eigenen WLANs aus 0.7.x ist nicht fertig: …“), weil `99-stowly-ap.conf` aus 0.7.x NetworkManager bis dahin von wlan0 fernhält. `install.sh` wie unter „Aktualisieren trotz Schreibschutz“ noch einmal laufen lassen, dann neu starten |
| `network.sh home`: „FEHLER: Das eigene WLAN aus 0.7.x ist nicht übernommen: erst access-point.sh mit denselben Angaben, oder access-point.sh --remove und neu starten.“ | Die Übernahme aus 0.7.x scheiterte (Abschnitt 6, „Aus 0.7.x“). Angehalten ist nichts: Scheiterte der Wechsel, brächte der Pi das alte eigene WLAN nicht wieder. Umschaltbar wird es mit `access-point.sh` und denselben Angaben; ganz weg mit `access-point.sh --remove` und `sudo reboot` |
| `network.sh home`: „FEHLER: Die Übernahme des eigenen WLANs aus 0.7.x ist nicht fertig: erst install.sh noch einmal laufen lassen.“ | Wie bei „Beim Start: eigenes WLAN aus 0.7.x (Übernahme unterbrochen) …“ zwei Zeilen weiter oben |
| Overlay ist nach dem Neustart nicht an | `grep -o overlayroot=tmpfs /proc/cmdline` (fehlt: `overlay.sh on` wiederholen); `dpkg -s overlayroot` (fehlt: Aktualisieren, Schritt 5) |
| Etikett blieb „unklar" | Der Druck wurde unterbrochen (Strom, Kabel). Nichts druckt von selbst nach; in der App beantworten |
| Koppeln hält an: „Koppeln angehalten: [https] nutzt /etc/stowly-print/tls/pi.crt …“ | In `tls/` liegt ein Zertifikat, das nicht vom letzten Koppeln stammt, etwa von `install.sh --cert` bis 0.7.x. Geändert ist nichts, der Code gilt weiter, solange der Dialog in Stowly offen ist; nach dem Update von 0.7.x ist das Programm schon neu und läuft. Behalten: `cert --own` mit den Dateien aus `tls/`; ersetzen: `cert --stowly`; beide Befehle stehen vollständig in der Meldung. Danach den Befehl aus der App noch einmal (Abschnitt [Eigenes Zertifikat](#eigenes-zertifikat)) |
| Koppeln, `install.sh`, `cert` oder `access-point.sh` meldet „Der Schreibschutz ist an“ | wie angezeigt: `overlay.sh off` (auf einem Pi ohne frühere Installation `sudo raspi-config nonint do_overlayfs 1`), neu starten, den Befehl wiederholen, `overlay.sh on`, neu starten (Abschnitt 9). Geändert ist bis dahin nichts |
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
| `install.sh` | Benutzer `stowly-print`; `/opt/stowly-print/` (venv, README) und `/opt/stowly-print/pi/` (die Skripte für später: `access-point.sh`, `network.sh`, `overlay.sh` …); `/etc/stowly-print/stowly-print.toml` und `tls/`, mit `--cert` seit 0.8.0 `eigen/` wie bei `cert --own`; `/etc/systemd/system/stowly-print.service`; `/etc/udev/rules.d/99-stowly-brother.rules`; `/etc/systemd/journald.conf.d/stowly.conf`; seit 0.8.0 die Units des WLAN-Helfers (`stowly-network.service`, `stowly-network-request.path`, `stowly-network-request.service`, `stowly-hostapd.service`, `stowly-dnsmasq.service`) in `/etc/systemd/system/`; bei einem eigenen WLAN aus 0.7.x, das noch von selbst startet, vor der Übernahme `/etc/stowly-print/network.conf` mit dem Modus „eigenes WLAN“ (die Reichweite darin bleibt) |
| `install.sh --pair` (zusätzlich) | `/etc/stowly-print/pairing.json` (Server, Drucker, Ablauf des Zertifikats, kein Token; seit 0.8.0 auch die SHA-256 des Zertifikats von Stowly, die Adressen der App und die SHA-256 der geschriebenen Dateien); `/etc/stowly-print/tls/ca.crt`; die vorige Konfiguration und die vorigen Zertifikate als `*.bak`. Eine `.bak`, die nicht vom Koppeln stammt, bleibt seit 0.8.0 vorher als datierte Kopie (`*.<Datum>.bak`, eine je Inhalt). Nach dem Update von 0.7.x kann das bei den ersten beiden Kopplungen vorkommen, weil 0.7.x nicht festhielt, was es schrieb: beim ersten für jede `.bak` aus 0.7.x, die sich von ihrer Datei unterscheidet (meist `pi.crt.bak` und `pi.key.bak`; `stowly-print.toml.bak`, wenn das letzte Koppeln mit 0.7.x die Konfiguration geändert hat), beim zweiten noch für Konfiguration und `ca.crt` aus 0.7.x, wenn das erste Koppeln mit 0.8.0 sie geändert hat |
| `… -m stowly_print cert --own` (seit 0.8.0) | `/etc/stowly-print/eigen/` (0750, Gruppe `stowly-print`) mit `pi.crt` (0644) und `pi.key` (0600, gehört `stowly-print`), die vorigen als `*.bak`; `[https]` in der Konfiguration, die vorige als `stowly-print.toml.bak`. `cert --stowly` legt ein fremdes `tls/pi.crt` samt Schlüssel als datierte Kopie daneben |
| `access-point.sh` | `/etc/stowly-print/access-point.conf` (Name, Passwort, Kanal, Land; nur für root lesbar); `/etc/stowly-print/network.conf` (Modus nach dem Neustart); über `raspi-config` das Land (`cfg80211.ieee80211_regdom=DE` in `/boot/firmware/cmdline.txt`). Ein eigenes WLAN aus 0.7.x (`/etc/hostapd/hostapd.conf`, `/etc/dnsmasq.d/stowly-ap.conf`, `/etc/NetworkManager/conf.d/99-stowly-ap.conf`, `stowly-ap-address.service`, `/etc/sysctl.d/99-stowly-ap.conf`) räumt es weg; läuft es noch, bleiben seine Dateien bis zum nächsten Lauf. Die Dienste `hostapd` und `dnsmasq` von Debian bleiben aus |
| `network.sh` | dauerhaft nur `/etc/stowly-print/network.conf` (Modus und Reichweite) und, wenn die App das eigene WLAN einrichtet, `/etc/stowly-print/access-point.conf` wie bei `access-point.sh` (eine `/etc/hostapd/hostapd.conf` aus 0.7.x räumt es dabei weg); mit Schreibschutz beide auf der Karte unter dem Overlay. Alles andere unter `/run`, fort mit dem Neustart: `/run/stowly-network/` (Zustand `state.json`, Konfiguration von hostapd mit dem Passwort, nur für root, und von dnsmasq; beim Einrichten kurz `access-point.new` mit dem Passwort, nur für root, und die Antwort `setup-answer`), `/run/NetworkManager/conf.d/99-stowly-network.conf` (gibt `wlan0` im eigenen WLAN frei). Der Druckdienst legt seine Aufträge nach `/run/stowly-print/`, den zum Einrichten nur für sich und root lesbar; der Helfer löscht sie beim Abholen |
| `overlay.sh` | Einstellungen von `raspi-config`: `overlayroot=tmpfs` in `/boot/firmware/cmdline.txt`, `ro` für die Boot-Partition in `/etc/fstab` |

## Lizenz der Brother-Bibliothek

Die Bibliothek `brother_ql_next` steht unter der GPL-3.0. Stowly liefert sie nicht mit: `install.sh` (und das Container-Image) laden sie auf Version und Prüfsumme festgelegt von PyPI nach, und nur das Treiber-Modul `stowly_print/drivers/brother_ql.py` lädt sie, erst beim Benutzen. Ohne sie läuft der Druckdienst mit dem Bild-Treiber weiter; ein Brother-Drucker meldet dann `config`. Wer Stowly samt dieser Bibliothek an andere weitergibt, muss deren GPL-Bedingungen einhalten.

## Prüfliste am Gerät

Alles hier ließ sich auf dem Entwicklungsrechner nicht prüfen. Bitte der Reihe nach; hinter jedem Schritt steht, was zu sehen sein muss.

Die Skripte sind gegen die Quellen geprüft (Paketlisten von Debian, Raspbian und Raspberry Pi für Trixie, Quelltext von `raspi-config` im Zweig `trixie`, Debian-Pakete von hostapd und dnsmasq, NetworkManager 1.52). Was sich nur am Gerät klären lässt, steht in P2, P8, P9, R1, R6 bis R18, U1 und U4 bis U6.

### P. Pi und Druckdienst

| # | Schritt | Erwartet |
|---|---|---|
| P1 | Pi mit frischer Karte starten, `ssh` | Anmeldung klappt, `cat /etc/os-release` nennt Trixie |
| P2 | `sudo bash pi/install.sh --origin … --cert pi.crt --key pi.key` | läuft durch; vor den Paketen „Eigenes Zertifikat prüfen (wie cert --own)“ und „pi.crt und pi.key taugen für HTTPS; sie kommen nach /etc/stowly-print/eigen.“ Endet es dort mit „openssl fehlt (Paket openssl). …“, fehlt openssl im frischen Image: `sudo apt install openssl`, dann noch einmal, und bitte melden. Auf dem Pi Zero W bitte notieren, wie lange es von „System prüfen“ bis zu den Paketen dauert. Die Probe am Ende zeigt `stowly-print` mit der Version des Releases und den Drucker; Token wird angezeigt. Bei der Brother-Bibliothek steht „Building wheel for packbits", aber kein „Installing build dependencies". Die Versionen aus Trixie: Starlette 0.46.1, uvicorn 0.32.0, Pillow 11.1.0, segno 1.6.6; bitte die Zeile notieren |
| P3 | `install.sh` gleich noch einmal | läuft durch, „gibt es schon; sie bleibt, wie sie ist", Token unverändert |
| P4 | `systemctl status stowly-print`, `journalctl -u stowly-print -e` | `active (running)`, Meldungen „Druckdienst … hört auf http://0.0.0.0:8080" und „https://0.0.0.0:8443", mit `--cert` aus P2 auch „HTTPS mit eigenem Zertifikat /etc/stowly-print/eigen/pi.crt, Aussteller …, gültig bis …“; kein Token im Journal |
| P5 | `id stowly-print`, `ls -l /etc/stowly-print/eigen/` (bis 0.7.x lag das Zertifikat aus `--cert` in `tls/`) | Gruppe `plugdev`; `pi.key` gehört `stowly-print`, Rechte `-rw-------` |
| P6 | `sudo systemctl kill -s KILL stowly-print`, nach 5 s `systemctl status stowly-print` | läuft wieder (Restart=always) |
| P7 | `journalctl --disk-usage`, `ls /var/log/journal` | Journal nur im Arbeitsspeicher (`/run/log/journal`) |
| P8 | `/opt/stowly-print/venv/bin/python -c "import uvloop"` | läuft meist ohne Fehler: `python3-uvicorn` aus Debian zieht uvloop nach. Der Druckdienst legt trotzdem asyncio und h11 fest, wie in den Tests (`print/stowly_print/__main__.py`). Beide Zugänge (P4) und HTTPS (S1, T3) laufen; sonst bitte melden |
| P9 | Mit Schreibschutz (`overlay.sh status`: an) `sudo bash pi/install.sh --offline`, danach `echo $?` | Hält vor allem anderen an: „Der Schreibschutz ist an: Was install.sh jetzt schriebe, …“ mit dem Weg, darunter „Angehalten, geändert ist nichts (Meldung oben).“, nirgends „FEHLER“; `echo $?` zeigt `3` |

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

### R. Eigenes WLAN und Handys

Vorher: Pi gekoppelt (Abschnitt „Der einfache Weg“), Druckdienst ab 0.8.0, für R13 bis R18 ab 0.9.0, der Router gibt ihm fest seine Adresse (hier `192.168.1.20`; die echte eintragen). Bitte melden, wie die Einstellung dafür im eigenen Router heißt (Abschnitt 6, „Gleiche Adresse in beiden WLANs“). Ohne passendes Zertifikat (Weg von Hand) gilt stattdessen `10.71.83.1`, mit den Handys in `10.71.83.50` bis `10.71.83.150`.

| # | Schritt | Erwartet |
|---|---|---|
| R1 | Eigenes WLAN „Stowly-Keller“ einrichten, in der App (R13) oder mit `access-point.sh --ssid Stowly-Keller --generate-password --stay-home`, dann in der App „WLAN des Pi …“ → „Eigenes WLAN“ → „Umschalten“ | Antwort sofort; nach wenigen Sekunden WLAN „Stowly-Keller“ sichtbar. Über das neue WLAN per SSH: `network.sh status` zeigt „eigenes WLAN“; `ip address show wlan0` zeigt `192.168.1.20/28`; `nmcli device status` zeigt `wlan0` als `unmanaged`; `systemctl is-active stowly-hostapd stowly-dnsmasq` zweimal `active`; `systemctl is-active hostapd dnsmasq` (die von Debian) zweimal `inactive`; `iw dev wlan0 info` zeigt `type AP`; `iw reg get` nennt `country DE` |
| R2 | Android verbinden | Frage „kein Internet, verbunden bleiben?“ → Ja; `http://192.168.1.20:8080/v1/health` öffnet, `https://192.168.1.20:8443/v1/health` ohne Warnung; mobile Daten gehen weiter (andere Seiten laden) |
| R3 | iPhone verbinden | `https://192.168.1.20:8443/v1/health` öffnet in Safari; die App druckt |
| R4 | Beide Handys: Adresse im WLAN | aus `192.168.1.21` bis `192.168.1.30`, Router `192.168.1.20`, kein DNS-Server |
| R5 | WLAN-QR-Code mit der Kamera-App beider Handys | verbindet ohne Tippen |
| R6 | Pi stromlos machen, wieder einschalten (mit Overlay, im eigenen WLAN) | WLAN und Druckdienst kommen von selbst wieder, im eigenen WLAN; neue `boot_id`. Bitte die Zeit vom Einschalten bis zur Adresse am Handy notieren |
| R7 | In der App „Heim-WLAN“, Handy zurück ins Heim-WLAN | Pi binnen 2 Minuten im Heim-WLAN unter `192.168.1.20`; „Verbindung prüfen“ klappt; `systemctl is-active stowly-dnsmasq` zeigt `inactive`; `journalctl -u stowly-network-request -b` zeigt beide Wechsel |
| R8 | Rückfall: das Heim-WLAN am Router kurz abschalten, in der App „Heim-WLAN“ wählen | Nach etwa 2 Minuten ist der Pi wieder im eigenen WLAN; die App zeigt dort „Letzter Wechsel: Das Heim-WLAN war nach 2 Minuten nicht verbunden. Der Pi ist wieder im eigenen WLAN.“ Router wieder an |
| R9 | Mit Overlay: in der App umschalten, gleich danach `findmnt /media/root-ro`; dann Pi stromlos, wieder ein | `findmnt` zeigt schon vor dem Ausschalten wieder `ro` (sonst steht im Journal „bleibt bis zum Neustart beschreibbar“, bitte melden); Pi kommt im zuletzt gewählten WLAN; `overlay.sh status` nennt es mit „gilt auch nach Strom aus und an“ |
| R10 | Reichweite je Stufe, am selben Ort (etwa zwei Räume weiter): in der App „normal“, „mittel“, „gering“ | Je Stufe notieren: `iw dev wlan0 info` (Zeile `txpower`) und die Signalstärke am Handy (Android: WLAN-Details in dBm; iPhone: Balken). Erwartet: deutlich schwächer von Stufe zu Stufe. Bleibt der Wert gleich, übergeht die Firmware die Einstellung; dann fällt die Auswahl vor dem Release heraus ([`../docs/plan-0.8.md`](../docs/plan-0.8.md), Teil 4) |
| R11 | Per SSH im Heim-WLAN `sudo bash /opt/stowly-print/pi/network.sh own`, dann vom Laptop im eigenen WLAN `… network.sh home` | Die SSH-Verbindung reißt ab, der Wechsel läuft weiter; `journalctl -u stowly-network-manual -b` zeigt ihn |
| R12 | Pi im eigenen WLAN (eingerichtet ohne `--address`) ausschalten, ein Netzwerkkabel ins Heimnetz stecken, wieder einschalten | Der Pi bleibt im Heim-WLAN: `ip address show wlan0` zeigt seine Adresse dort; die App zeigt „Letzter Wechsel: Eine andere Schnittstelle des Pi (etwa das Netzwerkkabel) …“. In `journalctl -b -o short-monotonic -u NetworkManager -u stowly-network` steht die Zeile von NetworkManager mit der Adresse von eth0 vor „Das eigene WLAN kam beim Start nicht hoch (own_conflict). Der Pi bleibt im Heim-WLAN.“; bitte notieren, wie lange es von „Beim Start: eigenes WLAN.“ bis dahin dauert |
| R13 | Pi im Heim-WLAN, noch ohne eigenes WLAN: in der App „WLAN des Pi …“, Name „Stowly-Keller“, das vorgeschlagene Passwort, „Einrichten“. Einmal ohne und einmal mit Schreibschutz | „Geschafft“ mit Name, Passwort und QR-Code. Bitte die Zeit von „Einrichten“ bis dahin notieren (Pi Zero W: geschätzt 5 bis 15 Sekunden, die Grenze sind 30). `sudo ls -l /etc/stowly-print/access-point.conf` zeigt `-rw-------` und `root root`; `ls /run/stowly-print /run/stowly-network` zeigt weder `network-request` noch `access-point.new`; `journalctl -u stowly-print -u stowly-network-request -b` nennt den Auftrag, nirgends das Passwort |
| R14 | „Jetzt umschalten“; ein zweites Handy mit dem QR-Code aus der App verbinden | Es tritt ohne Tippen bei, „Verbindung prüfen“ erreicht den Pi dort über https |
| R15 | Zurück im Heim-WLAN nur den Kanal ändern (1 oder 11), das Passwort leer lassen, umschalten | `iw dev wlan0 info` nennt den neuen Kanal; die Handys verbinden sich von selbst wieder, ohne neues Passwort |
| R16 | Mit Schreibschutz im Heim-WLAN den Namen ändern, gleich danach `findmnt /media/root-ro`; umschalten, Pi stromlos, wieder ein | `findmnt` zeigt schon vor dem Ausschalten `ro`; das eigene WLAN kommt mit dem neuen Namen; `sudo ls -l /media/root-ro/etc/stowly-print/access-point.conf` zeigt `-rw-------` und `root root` |
| R17 | Mit Schreibschutz im Heim-WLAN das eigene WLAN in der App entfernen, Pi stromlos, wieder ein | Der Pi ist im Heim-WLAN, der Dialog bietet das Einrichten an; `access-point.conf` gibt es auch unter `/media/root-ro/etc/stowly-print/` nicht mehr |
| R18 | Rettungsdatei (Abschnitt 6, [Passwort vergessen](#passwort-vergessen)): Pi im eigenen WLAN ausschalten, die Datei am PC anlegen, einschalten; danach noch einmal neu starten. Einmal ohne und einmal mit Schreibschutz | Beide Male kommt der Pi im Heim-WLAN hoch. Nach dem ersten Start zeigt `journalctl -u stowly-network -b` „Beim Start: Auf der Boot-Partition liegt stowly-heim-wlan, also Heim-WLAN.“ und keinen „Hinweis“, nach dem zweiten „Beim Start: Heim-WLAN.“; `ls /boot/firmware` zeigt die Datei nicht mehr, `findmnt /boot/firmware` mit Schreibschutz wieder `ro`. Umschalten ins eigene WLAN geht danach wie vorher |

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
| S10 | Pi mit 0.7.x und eigenem Zertifikat in `tls/` (etwa von Hand über `tls/pi.crt` gelegt): den Befehl zum Koppeln aus der App, danach `echo $?` | Vor den Paketen „Hinweis: [https] nutzt /etc/stowly-print/tls/pi.crt … Das installierte Programm kennt den Befehl cert noch nicht; die Installation läuft deshalb weiter.“; nach der Installation „Koppeln angehalten: …“ mit den Befehlen zum Behalten und Ersetzen, am Ende „Angehalten (Meldung oben). Das Programm ist neu …“; `echo $?` zeigt `3`. Danach `cert --own /etc/stowly-print/tls/pi.crt /etc/stowly-print/tls/pi.key`, und derselbe Befehl aus der App koppelt (ist der Code abgelaufen, mit einem neuen) |

### T. Direktdruck aus der App

| # | Schritt | Erwartet |
|---|---|---|
| T1 | Drucker in Stowly anlegen (Abschnitt 7), „Verbindung prüfen" | erreichbar, Zustand des Pi (Temperatur, Speicher) sichtbar |
| T2 | Android, nur HTTP (HTTPS-Adresse vorübergehend entfernen) | Chrome fragt nach dem lokalen Netzwerk; nach „Zulassen" druckt es |
| T3 | Android und iPhone über HTTPS: Packung einlagern | Etikett kommt; in der App „gedruckt" |
| T4 | Etikett auslösen, sofort WLAN aus, wieder an | höchstens ein Etikett; die App fragt bei Unklarheit nach |
| T5 | Ursprung der App aus `origins` entfernen, Dienst neu starten, „Verbindung prüfen" | „blockiert" |
| T6 | iPhone: „Über die Seite des Druckers drucken" | Seite `http://<Adresse des Pi>:8080/p` zeigt die Etiketten, „Drucken" druckt, Ergebnis je Etikett; noch einmal öffnen und drucken: nichts doppelt |
| T7 | Nach dem Drucken zurück ins Heim-WLAN, App öffnen | Zustand des Pi erscheint beim nächsten Abgleich auf dem zweiten Gerät („zuletzt gesehen") |

### U. Schreibschutz und Aktualisieren

| # | Schritt | Erwartet |
|---|---|---|
| U1 | `overlay.sh on`, Neustart, `overlay.sh status` | „Overlay jetzt: an", „Boot-Partition jetzt: nur lesbar (ro)"; „Wurzelverzeichnis: overlay …"; `grep /boot/firmware /etc/fstab` zeigt genau ein `ro` |
| U2 | Datei anlegen (`touch ~/x`), Neustart | Datei ist weg |
| U3 | Aktualisieren nach Abschnitt „Aktualisieren trotz Schreibschutz" | Dienst läuft danach mit neuem Stand, Token unverändert |
| U4 | `overlay.sh off`, Neustart, `overlay.sh status`; dann `overlay.sh off` ein zweites Mal, Neustart, `overlay.sh status` | erst „Overlay jetzt: aus", Boot-Partition noch „nur lesbar (ro)"; nach dem zweiten Mal „Boot-Partition jetzt: beschreibbar (rw)" |
| U5 | Pi mit eigenem WLAN aus 0.7.x, ohne Netzwerkkabel: Aktualisieren (Abschnitt „Aktualisieren trotz Schreibschutz“), dann neu starten | Vor dem Neustart läuft das alte WLAN weiter; danach dasselbe WLAN (Name, Passwort) unter der Adresse aus dem Zertifikat; `network.sh status` nennt „eigenes WLAN“; Umschalten aus der App geht |
| U5a | Pi mit eigenem WLAN aus 0.7.x und Netzwerkkabel im Heimnetz: mit dem Befehl aus der App koppeln, das Kabel bleibt stecken; danach ohne Heim-WLAN in Reichweite neu starten | `install.sh` meldet „Übernommen: … feste Adresse 10.71.83.1/24 wie bisher (eth0 …)“; nach dem Neustart dasselbe WLAN unter `10.71.83.1`, die Handys in `10.71.83.50` bis `10.71.83.150`; `network.sh status` nennt „eigenes WLAN“ ohne „Letzter Fehler“; Umschalten aus der App geht |
| U5b | Wie U5, aber `install.sh --offline` mittendrin abbrechen (Strg+C oder SSH-Verbindung trennen, etwa gleich nach „Übernommen: …“), dann neu starten. Im Fall „Übernahme unterbrochen“ in Reichweite des Heim-WLANs in der App „WLAN des Pi …“ → „Heim-WLAN“, dann per SSH `nmcli -t -f DEVICE,STATE device` und `sudo bash /opt/stowly-print/pi/network.sh home`; danach `install.sh --offline` und derselbe Wechsel noch einmal | Ein eigenes WLAN ist da: das alte unter `10.71.83.1` oder schon das neue. `journalctl -u stowly-network -b` zeigt je nach Stelle nichts, „… (nicht übernommen) …“, „… (Übernahme unterbrochen) …“ oder „Beim Start: eigenes WLAN.“; `systemctl is-active hostapd stowly-hostapd` zeigt nie zweimal `active`. Bei „Übernahme unterbrochen“ nimmt die App den Auftrag an („Der Pi wechselt jetzt ins Heim-WLAN …“), der Pi bleibt aber im alten eigenen WLAN. Das Handy dort lassen und nach einigen Sekunden „Verbindung prüfen“; zeigt die Karte noch „Wechsel: läuft gerade“, etwas später noch einmal. Dann zeigt sie „Letzter Wechsel: Die Übernahme des eigenen WLANs aus 0.7.x ist nicht fertig: …“. `systemctl is-enabled stowly-network-request.path` zeigt `enabled`, `/run/stowly-print/network-request` gibt es nicht mehr, `systemctl is-active hostapd` zeigt `active`, `nmcli` zeigt `wlan0:unmanaged`, und `network.sh home` endet mit diesem „FEHLER: …“. Nach `install.sh --offline`, noch vor dem Neustart, klappt der Wechsel: `nmcli -t -f DEVICE,STATE device` zeigt `wlan0:connected`; zurück ins eigene WLAN geht auch. Danach `install.sh --offline` noch einmal und neu starten: wie U5 |
| U5c | Wie U5b bis „Übernahme unterbrochen“ (abbrechen gleich nach „Übernommen: …“, neu starten). In der App bei „WLAN des Pi …“ die Reichweite „gering“ übernehmen, dann per SSH `sudo bash /opt/stowly-print/pi/network.sh status`. Danach `install.sh --offline` und gleich `sudo reboot`, ohne umzuschalten | Die App nimmt die Reichweite an und zeigt nicht „gilt bis zum Ausschalten“. `network.sh status` zeigt „WLAN: eigenes WLAN „…“, gilt auch nach Strom aus und an“ und „Gespeichert: eigenes WLAN, Reichweite gering“. Nach dem Neustart das neue eigene WLAN: `journalctl -u stowly-network -b` zeigt „Beim Start: eigenes WLAN.“, `network.sh status` „Reichweite im eigenen WLAN: gering“, und `iw dev wlan0 info` zeigt bei `txpower` etwa 6 dBm, sofern der Chip sie befolgt (Abschnitt Reichweite) |
| U6 | Wie U5, aber vor `install.sh` die erste Zeile von `/etc/hostapd/hostapd.conf` löschen (sie endet mit „geschrieben von pi/access-point.sh“). Nach dem Neustart in der App „Verbindung prüfen“; dann per SSH im eigenen WLAN `sudo bash /opt/stowly-print/pi/network.sh home`; dann `access-point.sh` mit denselben Angaben (Schreibschutz aus, Abschnitt 9) und noch einmal „Verbindung prüfen“. Zweiter Durchgang statt `access-point.sh`: `sudo bash /opt/stowly-print/pi/access-point.sh --remove`, dann `sudo reboot` | `install.sh` meldet „Das eigene WLAN aus 0.7.x bleibt, wie es ist (Meldung oben); …“ und läuft weiter. Nach dem Neustart: `systemctl is-active hostapd dnsmasq` zweimal `active`; `journalctl -u stowly-network -b` zeigt „Beim Start: eigenes WLAN aus 0.7.x (nicht übernommen); umschalten geht erst nach access-point.sh.“; `network.sh status --short` zeigt „WLAN: eigenes WLAN, gilt auch nach Strom aus und an“; die App zeigt „WLAN: eigenes WLAN“ ohne „WLAN des Pi …“. `network.sh home` endet sofort mit „FEHLER: Das eigene WLAN aus 0.7.x ist nicht übernommen: …“; die SSH-Verbindung bleibt, `systemctl is-active hostapd dnsmasq` zeigt weiter zweimal `active`. Nach `access-point.sh` ist „WLAN des Pi …“ da. Mit `--remove`: Vor „Weiter?“ steht „Wie bis 0.7.x gilt das erst ab dem Neustart …“, am Ende „Entfernt. Jetzt neu starten: sudo reboot“; bis dahin bleiben die Handys verbunden, `systemctl is-enabled hostapd` zeigt `disabled`. Nach dem Neustart zeigt `journalctl -u stowly-network -b` „Beim Start: Heim-WLAN.“ und `nmcli -t -f DEVICE,STATE device` `wlan0:connected`; ein weiteres `install.sh --offline` zeigt „Eigenes WLAN aus 0.7.x: entfernt, nur Reste wegräumen“ |
| U7 | Frischer Pi, Stowly nie installiert, Schreibschutz über `sudo raspi-config` (Performance Options → Overlay File System → „Ja“), neu gestartet: den Befehl zum Koppeln aus der App | „Der Schreibschutz ist an …“ mit dem ersten Schritt `sudo raspi-config nonint do_overlayfs 1`, darunter „Angehalten, geändert ist nichts …“; installiert ist nichts. Nach dem Schritt und `sudo reboot` koppelt derselbe Befehl (ist der Code abgelaufen, mit einem neuen); das abschließende `sudo bash /opt/stowly-print/pi/overlay.sh on` geht |

### V. Etiketten im Alltag

| # | Schritt | Erwartet |
|---|---|---|
| V1 | Folienetikett (DK-22212) auf eine Gefrierdose, vier Wochen bei −18 °C | haftet noch; QR-Code mit beiden Handys lesbar, auch bereift |
| V2 | Papieretikett (DK-22205) im Regal, mehrere Wochen | lesbar, löst sich nicht |
| V3 | Lange Produktnamen | zwei Zeilen, kleiner, notfalls „…"; die ID und das Einlagerdatum rechts unten vollständig (die Felder sind für die mitgelieferte Schrift DejaVu bemessen und damit nachgemessen: ID bei 6 mm, Datum bei 2,4 mm; reicht es nicht, werden sie etwas kleiner statt gekürzt). Bitte melden, wenn eines davon mit „…" endet |
