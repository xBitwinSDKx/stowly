# Prüfliste für die Zielumgebung

Auf dem Entwicklungsrechner laufen Server, Druckdienst und App zusammen: automatische Tests auf allen Seiten, dazu ein Durchgang im Browser mit dem Bild-Treiber. Alles, was Docker, echte Handys, einen echten Drucker oder den Raspberry Pi braucht, ließ sich dort nicht prüfen. Diese Liste führt in der Reihenfolge hindurch, in der man es tut.

Die Kürzel in Klammern verweisen auf die Tabellen mit Befehl und erwartetem Ergebnis: A bis P in [`betrieb.md`](betrieb.md) (Abschnitt „Prüfliste für die Zielumgebung"), P bis V in [`../pi/README.md`](../pi/README.md). P gibt es in beiden; welches gemeint ist, sagt der Eintrag. Wo etwas anders ausgeht als beschrieben, hilft zuerst die Fehlersuche in `betrieb.md`, Abschnitt 11.

## A. Container

- [ ] **1.** Nur wer selbst baut ([`betrieb.md`](betrieb.md), Abschnitt 12; braucht Internet): Beide Stufen laufen durch, dazu `fonts-dejavu-core` und `libusb-1.0-0`. Das veröffentlichte Image baut und startet GitHub Actions vor jedem Release. (A1–A3, F1)
  - Die drei Aufrufe `pip install` laufen durch: die Sperrdatei `server/requirements.lock`, Druckdienst und Server, die Brother-Bibliothek. „Building wheel for packbits" erscheint, „Installing build dependencies" nirgends; danach „Successfully uninstalled setuptools-78.1.1" und „No broken requirements found."
  - `docker compose run --rm --no-deps stowly pip freeze` zeigt dieselben Versionen wie `server/requirements.lock` und `print/requirements-brother.txt`, kein setuptools.
- [ ] **2.** `docker compose up -d`: Der Container wird `healthy`. `/api/health`, `/` und `/sw.js` antworten. Der Dienst läuft als Benutzer `stowly`; `/data` und `/data/print` gehören ihm. (A4–A8, F5)
- [ ] **3.** Log ansehen (A9, F2–F4):
  - kein Traceback
  - „Etikett-Vorlagen übernommen"
  - „Druckdienst unter /print bereit"
  - „Schriften der Etiketten:" nennt dreimal eine Datei unter `…/stowly_print/fonts/`, nicht „eingebaut"
  - `brother_ql` und `usb` lassen sich importieren
- [ ] **4.** Anmelden per `curl`. Nach `restart` und nach `down`/`up` sind die Daten noch da. Die Ports 8010 und 8443 sind im Heimnetz erreichbar, wie in der Compose-Datei eingetragen. Im Log steht die Zeile zu Open Food Facts. `docker compose stop` endet in höchstens 15 Sekunden, auch während eine App auf ein Etikett wartet, und in deutlich unter 5 Sekunden, während nur ein Scan auf das Nachschlagen wartet. (A10–A15, F9)

**Stand 14.11.2026** (Synology mit DSM 6.2.4, Docker 20.10.3, `docker-compose` 1.28.5; [`betrieb.md`](betrieb.md), Abschnitt 4.4):
- **1. teilweise:** Beide Stufen bauen durch, die drei `pip install` wie beschrieben, bis „No broken requirements found.". Offen: `pip freeze`.
- **2. teilweise:** Der Container läuft; `/api/health` (`"configured": true`), `/` und `/sw.js` antworten. Offen: Zustand `healthy`, Benutzer und Rechte.
- Stolpersteine, beide in Abschnitt 4.4 beschrieben: `sudo` fand `docker` nicht, und einmal brach pip mit `ReadTimeoutError` ab (Internet des NAS). Der zweite Lauf ging durch.

## B. HTTPS davor

- [ ] **5.** Nginx Proxy Manager (B1–B5) oder Tailscale (B6–B8) einrichten. Die Kopfzeile `Content-Security-Policy` kommt unverändert durch (H1). `/print/v1/health` ohne Token antwortet mit 401 (F7).

**Stand 14.11.2026:** Statt Nginx Proxy Manager der Reverse Proxy von DSM, unter `https://<IP des NAS>:8443` mit einem Zertifikat der Stowly Drucker-CA ([`betrieb.md`](betrieb.md), Abschnitt 4.4). Die Kopfzeile `Content-Security-Policy` kommt unverändert durch, `/print/v1/health` ohne Token antwortet mit 401, `/`, `/sw.js` und das Manifest kommen mit `Cache-Control: no-cache`.

## C. Handys über die HTTPS-Adresse

- [ ] **6.** Auf Android und iPhone: öffnen ohne Zertifikatswarnung, installieren, anmelden (C1–C4).
  - Android: Der Hinweis „Stowly als App installieren" erscheint einmal; sonst Einstellungen → Diese App → „Stowly installieren". Dort auch die Zeile „Lokaler Speicher" ansehen: Nach der Installation sollte sie „dauerhaft" zeigen.
  - iPhone und iPad: Die Anleitung „Zum Home-Bildschirm" erscheint (auch auf einem iPad, das sich als Mac ausgibt). Danach vom Home-Bildschirm öffnen und dort anmelden.
  - Die Kamera in der Scan-Ansicht erlauben; das Bild erscheint.
  - Mit VoiceOver (iPhone) bzw. TalkBack (Android): In „Von Hand einlagern" auf „Einlagern" tippen. Angesagt wird „beschäftigt" bzw. „nicht verfügbar", der Fokus bleibt auf der Schaltfläche, danach wird der Dialog „Eingelagert" angesagt.
  - Mit der Bildschirmtastatur: In Einstellungen → Geräte „Umbenennen", neuen Namen tippen, zweimal schnell die Eingabetaste: Das Gerät wird genau einmal umbenannt.

**Stand 14.11.2026:** Am iPhone (iOS 27) öffnet sich die App vom NAS ohne Zertifikatswarnung, ließ sich installieren und anmelden. Offen: Android und die Unterpunkte oben.

## D. Drucker am Server

- [ ] **7.** Einen Drucker „am Server" mit dem Bild-Treiber anlegen, als Standarddrucker wählen, eine Packung einlagern. Erwartet: „gedruckt"; „Etikett ansehen" zeigt das Etikett mit echten Umlauten; das zweite Handy sieht „gedruckt" nach seinem nächsten Abgleich. (F6)
- [ ] **8.** Den Brother anlegen, im Netz oder per USB (nur mit selbst gebautem Image, [`betrieb.md`](betrieb.md), Abschnitt 12; F12). Nach dem Anlegen steht der Fokus auf „Verbindung prüfen"; erwartet „Der Druckdienst antwortet" und „verbunden, bereit, Etiketten eingelegt".
  - Gegenproben: Drucker aus ergibt „nicht verbunden" (F11), Rolle heraus ergibt „Etiketten leer".
  - Einlagern: „gesendet" (Netz) oder „gedruckt" (USB). Bei USB den Drucker aus- und wieder einschalten: Er druckt danach weiter. (F10, F13, F14)
- [ ] **9.** Zuordnung: Standarddrucker und den Drucker einer Zone umstellen; „Druckt für …" auf den Drucker-Karten stimmt.
- [ ] **10.** Mit „Etiketten" an von Hand und über die Scan-Ansicht einlagern: Das Etikett kommt aus dem Drucker der Zone. Nachdruck über eine Charge („Etikett") und im Packungs-Dialog. Zonen → QR-Code → „Vorschau des Etiketts" → „Etikett drucken".
  - Bei langsamem Server (großer Bestand, schwaches WLAN): „Jetzt drucken" ist spätestens nach etwa 10 Sekunden wieder frei, das Etikett druckt nach dem Abgleich von selbst. „Verbindung prüfen" an einem eben angelegten Drucker am Server meldet höchstens kurz „unbekannter Drucker".
- [ ] **11.** **Ab hier die beiden Langzeitproben anstoßen:** ein Folienetikett (DK-22212) auf eine Gefrierdose bei −18 °C und ein Papieretikett (DK-22205) ins Regal (V1, V2, F15); das iPhone acht Tage nicht öffnen (C10). Ausgewertet wird in Abschnitt L.
- [ ] **12.** Hängender Druck mit dem Bild-Treiber: `hang` in `simulate.txt` schreiben, einlagern, `docker compose restart`, Datei entfernen (F8).
  - Erwartet: Das Etikett wird „unklar"; es entsteht kein Bild, und nichts druckt von selbst nach.
  - In der App erscheint „Wurde das Etikett gedruckt?"; „Nein" bietet „Erneut drucken" an.
  - Bei mehreren: „Alle gedruckt" oder einzeln beantworten.
  - Die Scan-Ansicht wird von der Nachfrage nicht unterbrochen.

## E. Raspberry Pi

- [ ] **13.** SD-Karte, Zertifikat (S4), `install.sh` zweimal hintereinander, Dienst, Rechte, Journal (`pi/README.md` Abschnitte 1–4, P1–P8).
- [ ] **14.** QL-800 am Pi (Q1–Q6, Q8):
  - „Editor Lite" am Drucker an ergibt `offline`, aus ergibt „bereit".
  - Probedruck: Umlaute stimmen, der QR-Code ist lesbar.
  - Deckel offen, Rolle heraus, Kabel gezogen: Die App nennt jeweils den Grund.
  - Drucker aus und wieder ein: Er druckt, ohne dass der Dienst neu gestartet wird.
- [ ] **15.** Access Point: Android „verbunden bleiben", iPhone, DHCP, WLAN-QR-Code am Kellereingang (R1–R5).
- [ ] **16.** Die Zertifizierungsstelle auf Android und iPhone installieren; `https://10.71.83.1:8443/v1/health` öffnet sich ohne Warnung (S1, S2).

**Stand 14.11.2026** (Raspberry Pi 5 mit Raspberry Pi OS Lite 64-bit, Brother QL-570 am USB, im Heim-WLAN):
- **13. teilweise:** SD-Karte, `install.sh` zweimal hintereinander und der Dienst laufen; die Versionen aus Trixie sind wie in P2 erwartet. Offen: Zertifikat (S4), Rechte, Journal.
- **14. teilweise, mit dem QL-570 statt QL-800:** Der Probedruck kam und sah gut aus. Offen: Umlaute und QR-Code genau ansehen, Deckel, Rolle, Kabel, Drucker aus und ein.
- **Behoben** dabei: die falsche Meldung „Speicher nur lesbar" (`print/stowly_print/health.py`).

**Stand 12.12.2026** (Raspberry Pi Zero W mit Raspberry Pi OS Lite 32-bit, Trixie, armv6l, Python 3.13; Brother QL-600 mit 29-mm-Endlosrolle):
- **13. teilweise:** `install.sh` lief über den Kopplungsweg zweimal durch, mit Stowly 0.7.0 und 0.7.1, samt Erkennung des Druckers. Der Pi Zero W mit 32 Bit geht damit. Mehr unter AA.

**Stand 26.12.2026**, am Gerät mit 0.8.0 (Pi Zero W, QL-600):
- **13. teilweise:** `install.sh`, das Koppeln und die Erkennung des Druckers am USB laufen auf dem Pi Zero W auch mit 0.8.0. Offen: Rechte, Journal.
- **15. teilweise:** Das eigene WLAN ist eingerichtet, das iPhone tritt ihm von selbst bei. Offen: Android, der WLAN-QR-Code.

## F. Direktdruck aus der App

**Stand 14.11.2026:**
- Aus der App unter `http://localhost:8010` (Chrome/Edge am PC im Heimnetz) ließ sich der Pi über `http://<Adresse des Pi>:8080` als Drucker anlegen, prüfen und bedrucken.
- Danach am iPhone (iOS 27, App vom Home-Bildschirm, App über einen HTTPS-Testaufbau am PC statt `stowly.home`):
  - Der Pi war über HTTPS mit einem Zertifikat der Stowly Drucker-CA erreichbar; „Verbindung prüfen" klappte.
  - Ein neues Produkt einlagern: Der Name kam sofort, das Etikett kam direkt nach dem Anlegen.
  - Stolperstein: Der Schalter unter Zertifikatsvertrauenseinstellungen war aus. Safari ließ sich mit „trotzdem besuchen" täuschen, die App meldete „antwortet auf keiner Adresse" (`pi/README.md`, Abschnitt 2).
- Danach dasselbe mit der App vom NAS (`https://<IP des NAS>:8443`, [`betrieb.md`](betrieb.md), Abschnitt 4.4): Drucker am iPhone angelegt, „Verbindung prüfen" klappte, das Etikett kam. Der Ursprung der App musste dafür in `origins` des Pi.
- Offen: im Keller-WLAN, Android, die Gegenproben.

**Stand 26.12.2026**, am iPhone mit 0.8.0 (Pi Zero W, QL-600):
- **20. teilweise:** Im eigenen WLAN des Pi, ohne Verbindung zum Server, gescannt und eingelagert; jedes Etikett kam sofort. Offen: Android, „steht aus“ und das Drucken von selbst, die Gegenproben.

- [ ] **17.** Über die HTTPS-Adresse der App einen Drucker „Direkt (Raspberry Pi)" anlegen: `https://10.71.83.1:8443`, `http://10.71.83.1:8080`, Token (T1). Im WLAN des Pi „Verbindung prüfen": Chrome fragt einmal nach dem Zugriff auf das lokale Netzwerk, erlauben. Erwartet: „erreicht über https://…"; die Karte zeigt den Rechner des Pi und „zuletzt gesehen".
- [ ] **18.** Gegenproben (T5):
  - Die Nachfrage ablehnen ergibt „Der Browser hat den Zugriff auf das lokale Netzwerk abgelehnt."
  - Ein falsches Token ergibt „Die Gegenstelle hat sich nicht als Druckdienst von Stowly ausgewiesen."
  - Die App über `http://` geöffnet ergibt „Direktdruck geht nur über die HTTPS-Adresse."
  - Den Ursprung der App aus `origins` des Pi entfernt ergibt „Der Druckdienst antwortet, lässt diese App aber nicht zu."
- [ ] **19.** Die Nachfrage des Browsers. Sie ließ sich auf dem Entwicklungsrechner nicht auslösen; bitte genau hinsehen:
  - Einmal erst nach 5 bis 10 Sekunden erlauben: Die Prüfung geht noch durch.
  - Einmal erst nach mehr als 20 Sekunden erlauben: Was aussteht, druckt kurz danach von selbst.
  - In den Einstellungen der Seite erlauben: Es druckt ohne Tipp. Danach wieder entziehen.
  - Android 17: ohne die Systemerlaubnis für Chrome „nicht erreichbar", mit ihr druckt es.
- [ ] **20.** Zwei Packungen in den Keller einlagern, auf Android und iPhone: Die Etiketten kommen in der Reihenfolge der Packungen, Zustand „gedruckt" (T3). Oben im Haus einlagern ergibt „steht aus"; im Keller die App sichtbar machen, dann druckt es von selbst nach 5 bis 60 Sekunden.
- [ ] **21.** Zwei Handys: A lagert oben im Haus eine Packung in den Keller ein; das Etikett bleibt „ausstehend". B gleicht oben ab, geht in den Keller, tippt in der Drucker-Ansicht bei diesem Etikett auf „Hier drucken" und druckt es. Wieder oben gleichen beide ab: A druckt das Etikett nicht mehr.
- [ ] **22.** Nur HTTP (die HTTPS-Adresse vorübergehend aus dem Drucker entfernen), auf Android: Nachfrage, Druck, kein Fehler wegen gemischter Inhalte (T2).
- [ ] **23.** iPhone: in Safari „prüfen" und drucken, danach dasselbe aus der installierten App. **Bitte melden, wenn es aus der installierten App nicht geht** (S3); dann bleibt am iPhone der Notweg aus Schritt 25.
- [ ] **24.** Ein Etikett auslösen und sofort das WLAN aus- und wieder einschalten: Es kommt höchstens ein Etikett; ist der Ausgang unklar, fragt die App (T4). 20 Packungen auf einmal: alle in ihrer Reihenfolge, keines doppelt (Q7).
- [ ] **25.** Notweg über die Seite des Druckdienstes (T6), auch am iPhone:
  - Die Nachfrage des Browsers ablehnen, „Jetzt drucken": Es erscheinen der Satz zur Erlaubnis und „Über die Seite des Druckers drucken".
  - Ein neuer Tab öffnet sich. Greift der Popup-Blocker ein, zeigt die App den Verweis „Seite des Druckers öffnen".
  - Die Seite nennt die Zahl der Etiketten; „Drucken" zeigt je Etikett ein Ergebnis.
  - Zurück in der App die Nachfrage beantworten; danach ist der Verweis verschwunden.
  - Die Seite vor dem Beantworten noch einmal öffnen: Es wird nichts doppelt gedruckt. Mehr als 20 Etiketten brauchen einen zweiten Aufruf.
- [ ] **26.** Die App läuft unter `https://stowly.home` und das Handy ist im Keller-WLAN: einmal „prüfen", danach druckt die App dort von selbst.
  - Eine halbe Stunde im Keller mit offener App, Pi erreichbar, Server nicht: „ungesendet" in der Kopfzeile wächst nicht im Minutentakt. Zurück im Heim-WLAN kommt je Drucker genau ein Zustand beim Server an, der jüngste.
- [ ] **27.** Zurück im Heim-WLAN: Auf dem zweiten Gerät erscheint der Zustand des Pi mit „zuletzt gesehen" (T7).
- [ ] **28.** Den Pi stromlos machen und wieder einschalten: WLAN und Dienst kommen von selbst; die App sieht eine neue `boot_id` und druckt nichts nach (R6).

## G. Scannen

- [ ] **29.** An iPhone und Android:
  - Ein Etikett aus 15 bis 25 cm: bucht aus, mit Ton (Android auch Vibration) und „Rückgängig".
  - Im Regal aus 50 bis 100 cm: „Näher ran", kein Ton, nichts gebucht. Langsam näher: bucht ab etwa 35 cm.
  - Ein Barcode in der Hand, Etiketten im Hintergrund: Nur das Einlagern geht auf.
  - Ein Zonen-Etikett aus 1 m und aus der Nähe: wechselt die Zone.
  - Greift die Schwelle falsch, den Wert `MIN_LABEL_SIDE_RATIO` (Scan-Kern der App) anpassen lassen.
  - iPhone: Die Scan-Ansicht startet mit „2×", wenn Safari für die Kamera einen Zoom anbietet; ein ruhig gehaltener Barcode aus etwa 20 cm ist scharf und wird in etwa einer halben Sekunde erkannt. Steht dort kein „2×", bitte melden, ebenso den Namen der Kamera unter „Kamera wechseln".
  - Nach „Abbrechen" im Einlager-Dialog mit dem Barcode weiter im Bild: Der Dialog geht nicht von selbst wieder auf, die Ansicht sagt „Zum erneuten Scannen kurz wegschwenken". Kurz wegschwenken und wieder draufhalten: Der Dialog geht wieder auf.
  - Nach Eingabe des MHD mit der Tastatur läuft das Kamerabild weiter.
  - „Kein MHD" zeigt den Spinner an „Kein MHD", nicht an „Einlagern".
- [ ] **29a.** Nachschlagen beim Scannen, mit Internet am Server: Ein unbekannter echter Barcode öffnet den Dialog sofort; nach ein bis vier Sekunden stehen Name, Marke und Größe darin, mit „Von Open Food Facts (ODbL)" und Bild. Einlagern geht schon vorher.
  - Name schon getippt, bevor die Antwort kommt: Er bleibt stehen.
  - Denselben Barcode noch einmal scannen: Der Name ist sofort da; im Log steht nur eine Zeile „gefunden".
  - Ohne Netz am Handy: der bisherige Hinweis, kein Warten. Ein ladeninterner Code (beginnt mit 2) wird nicht nachgeschlagen.

## H. Offline und Abgleich

- [ ] **30.** Flugmodus, Änderungen auf beiden Handys, ein Konflikt (eines entnimmt, das andere ändert das MHD), Geräteliste, ein Gerät sperren; das Gerät „Prüfung" aus A10 sperren (C5–C9).
- [ ] **30a.** Ausfall und Rückkehr, App offen und angemeldet: Container stoppen, binnen etwa 15 Sekunden steht „Offline"; starten, binnen etwa 15 Sekunden „Aktuell", ohne Zutun. Im Log des Servers höchstens eine Abfrage `/api/health` je 15 Sekunden, auch mit zwei offenen Fenstern; ist die App im Hintergrund, keine.

## I. Content-Security-Policy an den Geräten

- [ ] **31.** Die Konsole des Browsers auf Desktop, Android und iPhone ansehen, dazu ein älteres iOS und einmal `STOWLY_CSP=off` (H2–H5).

## J. Sicherung

- [ ] **32.** „Jetzt sichern", die Sicherung herunterladen, mit `age` prüfen, in der App zurückspielen (D1–D6). Seit 0.4.0 gibt es nur noch die verschlüsselte Sicherung.

## K. Aktualisieren

- [ ] **33.** Aktualisieren nach [`betrieb.md`](betrieb.md), Abschnitt 9: mit Docker Compose `docker compose pull` und `docker compose up -d`, per Mausklick „Update installieren“ in der App (E1–E3). In der App:
  - Das Band „Neue Fassung der App“ (bis 0.8.0 „Neue Version“) erscheint nach dem nächsten Öffnen oder binnen einer Stunde, ab 0.9.0 gleich nach dem Update des Servers, nicht mitten in einem Dialog.
  - „Neu laden“ (bis 0.8.0 „Jetzt aktualisieren“) lädt genau einmal neu; die Version steht unter Einstellungen → Über.
  - Zwei Tabs: Der im Hintergrund lädt von selbst neu. Ein sichtbarer bietet die neue Version an oder zeigt die Sperre „Stowly wurde aktualisiert" mit einer Schaltfläche zum Neuladen.
  - Danach offline jede Ansicht öffnen.
- [ ] **34.** Pi: Overlay an, eine Probedatei ist nach dem Neustart verschwunden, aktualisieren trotz Schreibschutz, Overlay aus (U1–U4).

**Stand 26.12.2026:**
- **33. teilweise:** Der Server ließ sich in Docker von 0.7.1 auf 0.8.0 aktualisieren. Die Unterpunkte sind offen.

## L. Nach vier Wochen

- [ ] **35.** Gefrierdose und Regal: Das Etikett haftet, der QR-Code ist mit beiden Handys lesbar, auch bereift (V1, V2, F15). Das iPhone hat seinen Bestand nach acht Tagen Pause noch (C10).
- [ ] **36.** Das Aussehen der gedruckten Etiketten (V3). Mit der mitgelieferten Schrift DejaVu ist es auf dem Entwicklungsrechner als Bild geprüft und nachgemessen, aber nicht auf Papier:
  - Lange Produktnamen stehen in zwei Zeilen, werden kleiner und enden notfalls mit „…".
  - ID und Einlagerdatum stehen vollständig da. **Bitte melden, falls eines davon mit „…" endet.**
  - In der Zeile darunter steht die Packungsgröße vor der Marke. Ein sehr langer Markenname endet mit „…", die Größe bleibt stehen („330 ml · COCA-COLA SERVIC…").

# Stufe 2

Auf dem Entwicklungsrechner geprüft:
- alle automatischen Tests
- im Browser gegen den echten Server: Einkaufsliste, Mindestbestand mit automatischem Eintrag, FIFO-Hinweis, Statistik und die Zustände in den Einstellungen
- der Sensor per Aufruf
- eine automatische Sicherung, entschlüsselt und geöffnet

Am iPhone (iOS 27, Testaufbau mit eigener CA, 14.11.2026) kamen Testnachricht und Tagesnachricht an. Am selben Tag lief Stowly erstmals mit Docker auf einer Synology (Abschnitt A); auch von dort kam die Testnachricht an.

Offen sind Android, Home Assistant mit Bring!, die automatische Sicherung auf dem Server und das echte Programm `age`.

## M. Umstieg

- [ ] **37.** Den Server mit den Daten aus Stufe 1 aktualisieren (Punkt 33). Im Log läuft die Migration 0003 ohne Fehler; Bestand und Einstellungen sind unverändert.
- [ ] **38.** Ein Gerät mit der App aus Stufe 1, das noch ungesendete Änderungen hat:
  - Es zeigt „Jetzt aktualisieren".
  - Danach lädt es einmal alles neu und sendet seine Änderungen.
  - Anmeldung, Gerätename, Ton und Kamera bleiben.
- [ ] **39.** Eine neue Version kommt beim nächsten Öffnen der App an: Stowly sucht beim Start danach, nicht erst nach einer Stunde.

## N. Einkaufsliste, Mindestbestand, FIFO

- [ ] **40.** Mindestbestand setzen und unterschreiten:
  - Die Bestandsliste zeigt sofort „fehlt n".
  - Mit Verbindung steht der Eintrag binnen Sekunden auf der Einkaufsliste, ohne Netz nach dem nächsten Abgleich.
- [ ] **41.** Eigene Einträge, mit Produkt und als freier Text, im Keller ohne Netz anlegen und abhaken, danach abgleichen. Ein Produkt mit eigenem Eintrag einlagern: Der Eintrag ist erledigt.
- [ ] **42.** Scannen: Nach der letzten Packung eines Produkts ohne Mindestbestand bietet die Scan-Ansicht „Auf die Einkaufsliste" an, bei einem Produkt mit Mindestbestand nicht.
- [ ] **43.** FIFO: Eine neuere Packung per Scan entnehmen, während eine ältere desselben Produkts da ist. Erwartet:
  - „Älter: … · MHD … · Zone" neben „Rückgängig"
  - „Rückgängig" bucht zurück, danach die ältere scannen.
  - Mit echten Etiketten prüfen.

## O. Statistik

- [ ] **44.** Am Handy (375 px):
  - kein waagrechtes Scrollen, in beiden Themen lesbar
  - im Flugmodus der Hinweis
  - Je eine Packung als verbraucht, entsorgt und „falsch erfasst" entnehmen: Im laufenden Monat steigen „verbraucht" und „entsorgt" um je 1, „falsch erfasst" zählt nicht. Seit 0.8.0 fragt Stowly nicht mehr nach dem Grund: eine frische und eine abgelaufene Packung entnehmen, eine dritte frische ebenso und ihren Grund in der Lösch-Historie auf „falsch erfasst“ ändern (138).

## P. Automatische Sicherung

- [ ] **45.** Die Sicherung in der App einrichten (Abschnitt V) und einen eigenen Ordner `./backups` für uid 10001 anlegen und als `/backups` einbinden ([`betrieb.md`](betrieb.md), Abschnitt 8; D7–D9).
- [ ] **46.** Nach dem Start liegt `stowly-…sqlite3.gz.age` mit den Rechten 0600 im Ordner. Die App zeigt unter „Sicherung" Uhrzeit, letzte Sicherung und die gekürzten Schlüssel.
- [ ] **47.** Probe-Entschlüsselung mit jedem privaten Schlüssel: `age -d -i … | gunzip | head -c 15` zeigt `SQLite format 3`. Danach an einer Testkopie zurückspielen (D10–D13).
- [ ] **48.** Den Ordner nicht beschreibbar machen: Die App meldet den Fehler und nach 48 Stunden die Warnung.

## Q. Push

- [x] **49.** iPhone, installierte App, iOS 27, Testaufbau: Testnachricht und Tagesnachricht kommen an. Titel „Testnachricht" bzw. „MHD-Hinweis", darunter von iOS „from" mit dem Namen der App (14.11.2026).
- [ ] **50.** Dasselbe auf dem eigenen Server mit eurer CA (I1–I6), dazu die Tagesnachricht „nur Neues" (I8–I12).
  - **Stand 14.11.2026:** Vom NAS (DSM, Zertifikat der Stowly Drucker-CA) kam die Testnachricht an. Offen: die Tagesnachricht „nur Neues".
- [ ] **51.** Android, Chrome, im Browser und installiert:
  - Testnachricht senden.
  - Tippen auf die Testnachricht öffnet die Einstellungen, auf die Tagesnachricht die Warnungen, ohne die App neu zu laden.
- [ ] **52.** iPhone: Tippen auf eine Mitteilung öffnet Stowly.
  - **Bekannte Grenze unter iOS 27:** Stowly öffnet am Anfang, nicht in der Zielansicht ([`integrationen.md`](integrationen.md), Abschnitt 4.5).
  - Mit dem eigenen Server und späteren iOS-Fassungen erneut versuchen; ändert sich etwas, bitte melden.
- [ ] **53.** Benachrichtigungen im Browser blockieren und wieder erlauben: Die Zeile in den Einstellungen wechselt ohne Neuladen.

## R. Home Assistant und Bring!

- [ ] **54.** Home Assistant einrichten ([`betrieb.md`](betrieb.md), Abschnitt 17), dann Bring! hin und zurück (J1–J13).
  - **Stand 14.11.2026** (Stowly auf dem NAS, HA im Heimnetz per http, die echte Bring!-Liste statt einer Testliste):
    - J1: Ein HA-Benutzer ohne Administratorrechte genügt. Die App zeigt „ok".
    - J2: Ein Eintrag aus Stowly stand nach wenigen Minuten in Bring!, mit der Spezifikation „1× · Stowly".
    - J10: HA neu gestartet, während der Artikel in Bring! stand: In Stowly blieb er offen.
    - J7: In Bring! abgehakt, danach in Stowly erledigt.
    - Offen: J3–J6, J8, J9, J11, J13.
  - Dabei die offenen Fragen aus [`integrationen.md`](integrationen.md), Abschnitt 9 beantworten und melden: Sie bestimmen, ob Stowly Namen kürzen oder länger auf gelöschte Artikel warten muss.
- [ ] **55.** Den Sensor in HA einrichten und den Satz vorlesen lassen (K1–K6).
  - **Stand 14.11.2026:**
    - K1–K3: Mit Token kommt die Zusammenfassung; ohne Token und mit dem Sensor-Token an `/api/devices` jeweils 401.
    - K4: In HA haben `sensor.stowly` und die drei Vorlagen-Sensoren Werte, über HTTPS zum NAS mit `verify_ssl: false` (Home Assistant OS, K6).
    - Offen: K5, die Ansage.
- [ ] **55a.** Die Liste aller Waren in HA: der zweite Sensor und die Markdown-Karte aus [`betrieb.md`](betrieb.md), Abschnitt 18.4 (K7, K8). Abgelaufenes steht rot, bald Fälliges orange, je Zone eine Tabelle.

## S. Bedienung

- [ ] **56.** Tastatur am Desktop:
  - Zonen mit Enter umsortieren: Der Fokus bleibt am Knopf.
  - In der Lösch-Historie mit Enter wiederherstellen: Der Fokus geht an die nächste Zeile.
  - Ein Gerät umbenennen und während des Speicherns Escape drücken: Nichts schließt.
- [ ] **57.** Zeitangaben: Was vorgestern war, heißt „vor 2 Tagen", nicht „gestern".

## T. Updates über GitHub

- [ ] **58.** Einrichten nach [`betrieb.md`](betrieb.md), Abschnitt 9: fertiges Image; für das Update per Knopf der Updater-Container, mit Docker Compose von Hand (L1).

**Stand 16.11.2026** (Synology DSM 6.2.4, Image von ghcr.io, Updater im DSM-Aufgabenplaner):
- **58, L1:** Der NAS lädt das fertige Image statt zu bauen; der Updater meldet sich jede Minute. Stolperstein: Der Zeitplan von DSM lief erst nur in einer Stunde des Tages; richtig ist erste Ausführungszeit 00:00, alle 1 Minute, letzte 23:59 (`betrieb.md` 9.2, Stand 0.6.1).
- **L3:** Die Vorabversion `v0.2.0-rc.3` hat kein `:latest` und kein „Latest"-Release; `releases/latest` blieb leer.
- **59, L4:** Nach dem Veröffentlichen von 0.2.1 bot die App die neue Version an.
- **60, L5, L6:** „Update installieren" in der App: Anforderung, Updater übernimmt, lädt 0.2.1, hält Stowly an, sichert die Datenbank (`before-0.2.0-…sqlite3`), stellt die `.env` um (Besitzer bleibt, `.env.bak` daneben), startet; nach gut einer Minute „healthy" und „Aktualisiert von 0.2.0 auf 0.2.1".
- Offen: L2 (Bremse beim Suchen), L7, L8, die Push-Nachricht zur neuen Version auf dem iPhone bestätigen.
- [ ] **59.** Suchen, Vorabversion und neue Version (L2–L4): Die Push-Nachricht kommt einmal je Version.
- [ ] **60.** Ein Update per Knopf in der App (L5, L6): Daten und Anmeldungen bleiben, die Handys holen sich die neue App.
- [ ] **61.** Gegenproben (L7, L8): Ein gescheiterter Download lässt die alte Version laufen; ohne Updater gibt es kein Installieren.

## U. Einrichtung per Mausklick und HTTPS durch Stowly

- [ ] **62.** Einen frischen Container per Mausklick in DSM anlegen und den Assistenten bis „Fertig" durchgehen ([`betrieb.md`](betrieb.md), Abschnitt 19; M1–M10).
- [ ] **63.** Ein Update per Knopf über den Updater-Container, danach den Container in DSM neu starten (M11, M12).
- [x] **64.** Eine Installation mit Docker Compose und Reverse Proxy umstellen: neue CA, HTTPS durch Stowly, den Pi neu koppeln (M8, M13; [`plan-einrichtung.md`](plan-einrichtung.md), „Probe und Umstieg"; 16.11.2026).

**Stand 16.11.2026** (Synology DSM 6.2.4; ein Testcontainer mit `0.3.0-rc.4` von Docker Hub neben dem laufenden Stowly, Ports 8020 und 8444; iPhone mit iOS 27):
- **M1:** Die Registrierung von DSM findet das Image auf Docker Hub; der Download läuft durch.
- **M2:** Der Container läuft ohne Umgebungsvariablen. Stolperstein: Die Ports standen zuerst in der Spalte „Container-Port", dann antwortet niemand. `betrieb.md` 19.1 zeigt die Spalten jetzt als Tabelle, Abschnitt 11 nennt das Anzeichen.
- **M3, M4:** „Willkommen bei Stowly", Passwort am PC vergeben, der Assistent öffnete sich; das iPhone sah danach die Anmeldung.
- **M5, M7:** Am iPhone das Profil der neuen CA installiert und das Vertrauen eingeschaltet. Die Prüfung wurde grün, der Wechsel auf `https://<NAS>:8444` mit Anmeldung gelang: iOS nimmt die CA mit Name Constraints an. Das Zertifikat hat Stowly beim Setzen des Passworts für die IP des NAS neu ausgestellt. Weil auf dem NAS der Reverse Proxy 8443 belegt, stand unter „Erweitert" der Port 8444.
- **M9:** Der Updater-Container entstand über den Aufgabenplaner, die App zeigt „Updater bereit"; DSM nimmt den Befehl an. Gefunden:
  - Bei einer Vorabversion nennt der Befehl das Image mit `:0.3.0` statt `:0.3.0-rc.4`. Von Hand korrigiert; die Korrektur kommt mit 0.3.1.
  - Die Aufgabe nicht „Stowly-Updater" nennen, wenn die Aufgabe des Host-Updaters (`betrieb.md` 9.2, Stand 0.6.1) schon so heißt.
- **64:** Der Umstieg des NAS auf 0.3.0 gelang:
  - Update per Knopf über den Host-Updater.
  - Neue CA aufs iPhone.
  - Proxy-Regel gelöscht, Stowly selbst auf 8443 (`docker-compose.override.yml`).
  - Die App am iPhone und Home Assistant laufen weiter.
- **M8:** Das neue Koppeln des Pi scheiterte mit 0.3.0, denn Docker auf DSM stellt jede Anfrage mit 172.19.0.1 zu. Mit 0.3.1 und der Rückprüfung gelang es („Vorhandenen Drucker übernehmen"):
  - Zertifikat der neuen CA für die IP, `stowly-drucker.local` und `10.71.83.1`.
  - Selbsttest und Testetikett durch.
  - Direktdruck vom iPhone über HTTPS.
- **M11:** Mit 0.3.0 war M11 nicht prüfbar, denn die Vorabversion meldet sich schon als 0.3.0. Mit 0.3.1 dann per Knopf:
  - Der Updater-Container ersetzte den Testcontainer.
  - Daten, Zertifikate und Ports blieben.
  - Dein Stowly kam gleichzeitig über den Host-Updater auf 0.3.1.
- **M13** zum Teil: Die Anmeldung mit dem Passwort aus der `.env` geht nach dem Umstieg weiter. Ob sich der Assistent von selbst öffnet, ist nicht eigens geprüft.
- Offen: M5 (Fingerabdruck mit dem Log vergleichen), M6, M10, M12.

## V. Stufe B: Sicherung und Home Assistant in der App (0.4.0)

Automatisch geprüft, auch gegen den echten Server samt Neustart beim Zurückspielen und mit einem nachgebildeten Home Assistant. Am NAS erst an einem Testcontainer per Mausklick, dann am eigenen Stowly; Home Assistant zuerst gegen eine Probe-Liste in HA, nicht gegen die echte Bring!-Liste.

- [ ] **65.** Im Assistenten des Testcontainers die Sicherung einrichten ([`betrieb.md`](betrieb.md), Abschnitt 8.2): Schlüssel erzeugen und an zwei Orten aufheben, mit dem Haushalts-Passwort übernehmen, prüfen, „Jetzt sichern", den Schalter einmal aus (N1–N5).
- [ ] **66.** Eine Sicherung herunterladen und am Rechner mit `age` und der Schlüsseldatei aus der App öffnen (N6, D10).
- [ ] **67.** Erst ohne, dann mit zweitem Ordner `/backups` in DSM (Abschnitt 19.4); einmal ohne Schreibrecht für Benutzer 10001: Stowly weicht in den Datenordner aus und sagt es (N3, N7, N8).
- [ ] **68.** Daten ändern, zurückspielen, die Gegenproben mit falschem Schlüssel und Passwort, dann „Rückgängig" und „Alte Datenbank löschen" (N9–N13). Die Handys laden neu, niemand muss sich neu anmelden.
- [ ] **69.** Ein frischer Container mit derselben Sicherung: „Aus einer Sicherung wiederherstellen", danach die sichere Verbindung neu, die Tokens für HA fehlen (N14–N16).
- [ ] **70.** Home Assistant am Testcontainer gegen eine Probe-Liste („Local To-do"): Verbindung, Liste, Wechsel der Liste, Sensor-Token mit YAML (N17–N19, N21, N22).
**Stand 16.11.2026** (Synology DSM 6.2.4; Testcontainer per Mausklick mit `v0.4.0-rc.2`, rc.1 scheiterte im Bau an einem Test, der nur unter Linux lief; am PC über http):
- **65:** Schlüssel erzeugen und als Datei speichern, mit dem Test-Passwort übernehmen, „Jetzt sichern", Herunterladen, „Schlüssel prüfen" mit der Datei: alles wie beschrieben (N1, N3, N4). Ohne zweiten Ordner landete die Sicherung im Datenordner.
- **67:** Mit zweitem Ordner `/backups` (in DSM per „Bearbeiten" → Volume am gestoppten Container) zeigte die App den eigenen Ordner, und „Jetzt sichern" legte die Datei dort ab (N7). Offen: der Fall ohne Schreibrecht (N8).
- **68:** Etwas Neues angelegt, zurückgespielt: Stowly startete neu, die App lud von selbst neu, angemeldet blieb sie, das Neue fehlte; „Rückgängig" brachte es zurück (N9, N12). Offen: die Gegenproben mit falschem Schlüssel und Passwort (N10), ein zweites Gerät (N11), „Alte Datenbank löschen" (N13).
- **69:** Ein zweiter frischer Container mit derselben Sicherung: „Aus einer Sicherung wiederherstellen" mit dem Passwort der Sicherung, nach dem Neustart angemeldet, die Daten waren da (N14).
- **70:** Gegen zwei Probe-Listen („Local To-do") in HA: Verbindung prüfen, Liste wählen, Zustand „ok"; ein Eintrag erschien in HA, in HA abgehakt war er in Stowly erledigt; nach dem Wechsel auf die zweite Liste wurde nichts abgehakt, der offene Eintrag ging in die neue Liste (N17, N19). Das YAML für den Sensor erschien (N21 nur bis dahin).
- Offen außerdem: 66 (Öffnen mit `age` am Rechner), N16 (Hinweis über http nur gesehen, nicht eigens geprüft), N18, N22.
- [ ] **71.** Das eigene Stowly per Knopf auf 0.4.0:
  - Home Assistant bleibt, wie bisher eingerichtet, in der Umgebung des Containers; die App zeigt die Werte nur an, und „Verbindung prüfen" listet „Zuhause" (N20).
  - Die Sicherung in der App einrichten. Dabei prüfen, ob uid 10001 in `./backups` schreiben darf; sonst zeigt die App „Der eigene Ordner wird nicht benutzt" (oder, mit einem Ordner aus der Umgebung, „… nicht beschreibbar").
  - Erste Sicherung, dann „Schlüssel prüfen".

**Stand 16.11.2026, spät** (eigenes NAS):
- **71** lief anders als geplant:
  - Das alte Stowly lief zuletzt mit 0.4.0 (`ghcr.io/xbitwinsdkx/stowly:0.4.0`).
  - Dann hat der Anwender es per Mausklick neu aufgesetzt: Image `xbitwinsdkx/stowly:latest`, eigener Datenordner, Ports 8010 und 8443.
  - Er hat mit frischen Daten angefangen; zurückgespielt wurde nichts. Die alte Installation samt Volume ist entfernt.
- **Assistent und Pi:**
  - Der Assistent erzeugte eine neue CA.
  - Der Pi koppelte sich mit dem Befehl aus der App. Die Rückprüfung klappte hinter dem NAT von Docker auch hier.
  - Dabei kam der Druckdienst von 0.3.1 auf 0.4.0, mit einem Zertifikat der neuen CA; der Selbsttest über HTTP und HTTPS lief durch.
  - Das Testetikett übersprang er, weil der Drucker aus war.
- **Sicherung in der App** (N1, N2 zum Teil, N4):
  - Schlüssel erzeugt und übernommen, dann gegen einen neuen getauscht und den alten entfernt.
  - „Jetzt sichern"; „Schlüssel prüfen" passte.
- **Home Assistant in der App** (N17; N21 ohne „Neu erzeugen"):
  - Adresse, Token, „Verbindung prüfen", Liste „Zuhause", „Speichern".
  - Sensor-Token erzeugt, die Zeile in die `secrets.yaml` von HA übernommen, HA neu gestartet: Laut Anwender läuft beides.
  - `/api/ha/summary` antwortete vorher mit 503 „nicht eingerichtet", danach ohne Token mit 401.
- **N20** entfällt am eigenen NAS: Ohne `.env` kommt nichts mehr aus der Umgebung.
- **Gefunden:** Mit ausgeschaltetem Drucker zeigt die Druckerkarte grün „Der Druckdienst antwortet." neben rot „nicht verbunden". Das wirkte widersprüchlich. Der Rat, den Drucker einzuschalten oder das USB-Kabel zu prüfen, gehört sichtbarer in die Karte.
- **Updater:** Den Updater-Container legte eine einmalige Aufgabe im DSM-Aufgabenplaner an, mit dem Befehl aus Einrichtung → „Updates“. Stowly zeigt „Updater bereit“. Die Aufgabe des Host-Updaters der alten Installation ist weg.

## W. Etiketten gestalten, Produktdaten und Druckerkarte (0.5.0)

Automatisch geprüft, auch gegen den echten Server und Druckdienst mit Bild-Treiber. Am NAS erst an einem Testcontainer per Mausklick, dann am eigenen Stowly; schmale und gestanzte Rollen erst, wenn so eine Rolle da ist.

- [ ] **72.** Testcontainer mit der Vorabversion und einem Drucker am Server mit Bild-Treiber: der Editor mit jedem Papier, Vorschau und gedrucktes PNG vergleichen, auch gedreht und gestanzt (O1 bis O7).
- [ ] **73.** Am Testcontainer „Online abfragen" an einem gescannten Produkt (O12 bis O15).
- [ ] **74.** Das eigene Stowly per Knopf auf 0.5.0: Etikett gestalten (62 mm endlos, andere Länge), Probedruck am QL-570 noch mit Druckdienst 0.4.0 (O8); ein Papier, das 0.4.0 nicht kann, bleibt ausstehend (O9).
- [ ] **75.** Den Pi neu koppeln, das sudo-Passwort tippt der Anwender; danach „Rolle: 62 mm endlos" und der Abgleich der Rolle (O10); QL-570 aus und wieder an (O11).
- [ ] **76.** „Online abfragen" an einem offline angelegten Produkt, mit Bild (O12, O13).
- [ ] **77.** Schmale oder gestanzte Rolle am QL-570, sobald eine da ist: Die Karte nennt die Rolle, das Etikett passt, mit der falschen Rolle druckt er nichts. Ungeprüft ist, ob der QL-570 bei gestanzten Rollen ihre Länge meldet: Steht in `GET /v1/health` bei `loaded` eine Länge von `null`, passt die gestanzte Rolle zu keinem Papier, und jeder Druck darauf endet mit `media_mismatch`; dann den Treiber nachbessern.

**Stand 17.11.2026** (eigenes NAS, Synology DSM 6.2.4; den Testcontainer hat der Anwender übersprungen, weil sein Stowly noch nicht in Benutzung ist, deshalb entfallen 72 und 73):
- **74, Update per Knopf:** Es hing bei „wird installiert“, obwohl Stowly 0.5.0 schon lief und „healthy“ war; es fehlte nur der Abschluss.
  - Ursache: Während des Updates lief die DSM-Aufgabe mit dem alten Updater-Befehl mehrmals. Angestoßen hatte das der Hinweis „Der Updater ist älter als Stowly: Befehl erneut ausführen“.
  - Jedes `docker rm -f stowly-updater` brach den Abschluss ab. Ein neuer Updater übernimmt ein fremdes, angefangenes Update erst, wenn die Sperre 30 Minuten alt ist.
  - Gelöst per SSH: den Updater mit dem neuen Befehl aus der App angelegt und die verwaiste Sperre `update/lock` entfernt. Der Updater übernahm („Wiederanlauf“), fand die neue Version „healthy“ und entfernte den alten Container: „Aktualisiert von 0.4.0 auf 0.5.0.“
  - Umgesetzt in 0.5.1 (X): Solange ein Update läuft, rät die App nicht zum Neuanlegen des Updaters. Eine Sperre, deren Container nicht mehr existiert, übernimmt der Updater nach einer Minute.
- **74, Etiketten:** Laut Anwender liefen O1 bis O3 am PC über http und O8 am iPhone wie beschrieben. Bei O8 waren es 62 mm endlos und 40 mm Länge, Probedruck am QL-570 mit Druckdienst 0.4.0. Bei O9 blieb der Probedruck mit „29 mm endlos“ ausstehend, und die Karte zeigte „Druckdienst 0.4.0 kann dieses Papier nicht“ mit „Neu koppeln“.
- **75 und 76** (O10 bis O15): auf Wunsch des Anwenders übersprungen. Der Pi bleibt vorerst bei Druckdienst 0.4.0. Für ein anderes Papier als 62 mm endlos muss er neu gekoppelt werden.

## X. Update per Knopf robuster (0.5.1)

Automatisch geprüft:
- **Übernahme:** Der Updater übernimmt die Sperre eines gelöschten Updaters nach einer Minute und bringt das Update bis „done“ zu Ende, auch wenn die Sperre schon älter als 30 Minuten ist. Ein `stop`, das Docker nach dem Löschen noch zu Ende führt, sieht er dabei schon als beendet.
- **Keine vorzeitige Übernahme:** solange es den alten noch gibt (auch angehalten oder beim Löschen), wenn Docker nicht antwortet, und ohne Journal. Einem laufenden Besitzer nimmt keiner die Sperre weg, auch keine alte. In den übrigen Fällen gilt die alte Regel mit 30 Minuten.
- **Journal:** Wer weiterführt, trägt sich ein; ein zweiter lebender Updater hält sich dann heraus, auch mit seiner eigenen, älteren ID in der Hand. Ohne eigene Container-ID führt keiner weiter.
- **Wiederanlauf nach `stopping`:** Hält Docker Stowly noch an, wartet der Updater bis zu 45 Sekunden und startet es dann wieder; sonst meldet er, dass es weiterläuft.
- **Rückweg nach einem Absturz:**
  - Die Datenbank geht zurück, auch wenn der neue Container schon gelöscht war (`phase=rollback`) oder sein `start` beim Absturz noch unterwegs war.
  - Kein zweites Mal, wenn die alte Version schon wieder läuft (`phase=restored`).
  - Einen alten Container, der auf der Datenbank der neuen nicht healthy wird, hält der Updater vorher an.
  - Lief die alte Version seit der Sicherung und läuft sie mit der jetzigen Datenbank, bleibt diese.
  - Die ersetzte Datenbank liegt als `replaced-…` in `update/`.
  - Ohne alten Container wird der neue gestartet statt gelöscht.
- **Server:** Nach einer Stunde „wird installiert“ sagt `state_message`, wo man nachsieht.
- **App:**
  - Während eines Updates zeigt sie keinen Befehl für den Updater, nach „done“ ohne Neuladen wieder.
  - Nach einer Stunde zeigt sie den Befehl, auch bei einem aktuellen Updater, mit dem Rat, ins Log zu sehen. Gemessen wird mit der Uhr des NAS.
  - Meldet sich der Updater gar nicht, zeigt sie ihn mit einer Warnung.

- [ ] **78.** Das eigene Stowly per Knopf auf 0.5.1 bringen. Noch während „wird installiert“ Einrichtung → Updates öffnen: Dort steht kein Befehl, sondern „Gerade läuft ein Update …“. Nach „Aktualisiert auf 0.5.1“ erscheinen Hinweis und Befehl (M14).
- [ ] **79.** Den Updater mit dem neuen Befehl erneuern (M15). Die Übernahme der Sperre am NAS nicht absichtlich herbeiführen; sie ist automatisch geprüft.

**Stand 17.11.2026** (eigenes NAS):
- **78:** Das Update per Knopf von 0.5.0 auf 0.5.1 lief in gut einer Minute ohne Zwischenfall. Der Updater 0.5.0 hielt Stowly an, sicherte, startete 0.5.1, fand es „healthy“ und räumte das alte Image 0.4.0 auf: „Aktualisiert von 0.5.0 auf 0.5.1.“ Ob Einrichtung → Updates währenddessen den neuen Hinweis zeigte (M14), ist nicht eigens angesehen.
- **79:** Den Updater per SSH mit demselben Befehl erneuert, den die App zeigt: Image 0.5.1, `--volumes-from` des neuen Containers. Vorher prüfte ein Skript, dass `update/state` „done“ für 0.5.1 meldet. Das Lebenszeichen kommt seitdem mit Version 0.5.1 (M15, in der App nicht eigens angesehen).

## Y. Was koche ich? (0.6.0)

Automatisch geprüft, ohne einen echten Aufruf bei Anthropic. Die Tests bilden die API nach; der Server-Teil steckt in `server/tests`, die App in vitest und e2e gegen den echten Server.
- **Schlüssel:**
  - Er steht nie in einer Antwort, im Log (auch DEBUG), in den Dateien der Datenbank, in einer Sicherung oder einem Ereignis.
  - Er geht nur in der Kopfzeile an `api.anthropic.com`, auch wenn Variablen `ANTHROPIC_*` gesetzt sind.
  - Die Umgebung geht vor der App; eine falsche Form gibt 422 ohne den Wert.
  - Fehlt die Datei nach dem Zurückspielen, sagt es `problem`.
- **Anfrage:** `effort` low, festes Schema, kein Parameter `thinking`, kein Sampling, keine Tools; Kopf und `fallbacks` nur bei Opus und Sonnet.
- **Vorratsliste:**
  - Reihenfolge und FIFO; Platzhalter fallen weg.
  - Höchstens 300 Produkte, die gewählten Zutaten auch jenseits der Grenze.
  - Keine Zone, kein Barcode, keine Kennung im Prompt.
- **Antwort:** unbekannte Schlüssel fallen weg, Namen aus Stowly, alles gesäubert und gekürzt; Ablehnung mit und ohne Kategorie; Antwort über das Ersatzmodell.
- **Fehler:** jede Zeile der Tabelle in `integrationen.md`, 13.6, samt Gutschrift.
- **Bremsen:**
  - eine Anfrage zugleich, 30 Sekunden je Gerät, 20 am Tag;
  - der Tageswechsel in `STOWLY_TIMEZONE`, auch ein Rücksprung der Uhr;
  - der Zähler übersteht einen Neustart.
- **Wiederholung:** ein zweiter Versuch nur, wenn der erste sicher nichts gekostet hat; nach dem Senden abgebrochen zählt, nicht gesendet zählt nicht; `x-should-retry: false` gilt.
- **Aufträge:** 202, dann `running` und `done`; ein fremdes Gerät bekommt 404; nach 15 Minuten weg.
- **App:**
  - Suchbegriffe und Links (nur Cookidoo und Chefkoch);
  - Vorwahl und `?mit=`;
  - Karten, „Fehlendes auf die Einkaufsliste“ ohne Doppelte;
  - Einstellungen mit gesperrtem Schlüssel aus der Umgebung;
  - alle Fehlertexte.

**Unabhängige Sicherheitsprüfung, 17.11.2026:** Server und App, mit Proben gegen eine nachgebildete API; kein Fund hoch oder mittel.
- **Behoben:**
  - die Zählung bei der Wiederholung (jetzt ohne die des SDK) und ein langes `retry-after`;
  - `no-store` auf allen Fehlerantworten;
  - die Prüfung bei kaputter oder fremder Antwort;
  - kürzere Felder im Prompt, die die höchsten Kosten senken;
  - Namen nur aus unsichtbaren Zeichen;
  - der Rücksprung der Uhr;
  - das Laden des SDK außerhalb der Ereignisschleife;
  - die Zwischendatei der `.env` im Updater für Docker Compose.
- **Bewusst so gelassen:**
  - Die gekürzte Meldung von Anthropic bei 400 steht im Log.
  - Ein als Feldname geschickter Schlüssel kommt im 422 an denselben Absender zurück.
  - Proxy- und Zertifikatsvariablen wirken (`betrieb.md`, 21.4).
  - Das Passwortfeld könnte der Passwortmanager des Browsers zum Speichern anbieten, wie beim Token für Home Assistant.

Am Gerät, mit dem eigenen Schlüssel (`betrieb.md`, Tabelle P); den Schlüssel trägt der Anwender selbst ein:
- [ ] **80.** Vorabversion `0.6.0-rc.1` am eigenen Stowly oder in einem Testcontainer: Seite, Vorwahl, Begriffe ändern und beide Such-Links, am PC und am iPhone, auch aus der installierten App und mit Umlauten (P1 bis P4).
- [ ] **81.** Schlüssel eintragen und „Prüfen“ (P5).
- [ ] **82.** Ein Durchgang je Modell mit Wunsch: Antwortzeit, Qualität, Kosten in der Console, Ersatzmodell bei einer Ablehnung, falls eine vorkommt (P6, P7). Danach `COOK_EFFORT` gegebenenfalls nachstellen. Nimmt Anthropic den Kopf für das Ersatzmodell nicht an, ihn abschalten.
- [ ] **83.** „Fehlendes auf die Einkaufsliste“ bis zu Bring! (P8).
- [ ] **84.** Bremse je Gerät, Rückkehr auf die Seite, Zähler nach einem Neustart, offline (P9 bis P12).
- [ ] **85.** Log und Arbeitsspeicher am NAS (P13, P14).

**Stand 17.11.2026** (eigenes NAS; den Testcontainer hat der Anwender übersprungen, daher direkt `v0.6.0` auf demselben Commit wie rc.1):
- **Update per Knopf:** von 0.5.1 auf 0.6.0 ohne Zwischenfall. Der Updater 0.5.1 sicherte die Datenbank, fand 0.6.0 nach 38 Sekunden „healthy“ und entfernte das alte Image 0.5.0. Am Updater im Container hat sich nichts geändert; dass die App ihn als älter meldet, ist harmlos.
- **81 und 82, nur mit Opus 5.5:** Den Schlüssel hat der Anwender selbst eingetragen. Die Vorschläge kamen nach etwa 10 Sekunden, laut Anwender. Damit nimmt das Konto auch den Kopf für das Ersatzmodell an; sonst hätte Anthropic jede Anfrage mit Opus abgelehnt.
- **80, 83 bis 85 und die Durchgänge mit Sonnet und Haiku:** auf Wunsch des Anwenders übersprungen.
- **Wunsch daraus:** „Was koche ich?“ gehört in die Hauptnavigation neben die Einkaufsliste, umgesetzt in 0.6.1.

## Z. Compose zum Kopieren und Einführung am NAS (0.7.0)

Automatisch geprüft: alle Suiten und der Image-Test in GitHub Actions. Bei jedem Push laufen alle sieben Stufen; im Release startet und prüft er das Image, bevor es hochgeladen wird (Stufen 1 bis 3 und das Update aus Stufe 5, [`plan-0.7.md`](plan-0.7.md), Teil 5). Am NAS bleibt, was GitHub Actions nicht kann: DSM 6.2.4, Docker 20.10.3 und der Aufgabenplaner. Ablauf nach [`plan-0.7.md`](plan-0.7.md), „Einführung bei dir“. Ergebnis und Datum kommen jeweils unter die Punkte.

**Vorher, im Terminal des Containers** (DSM → Docker → Container → `stowly` → Details → Terminal → Erstellen). Die Ausgaben zeigen Namen und Versionen, keine Geheimnisse:
- [ ] **86.** `python -m stowly --version`: erwartet `stowly 0.6.1`. Dann geht der Notweg fürs Passwort (`--set-password`) später ohne SSH.
- [ ] **87.** `env | grep -o '^STOWLY_[A-Z_]*' | sort`: erwartet genau die neun Namen, die das Image 0.6.1 selbst setzt (Liste in [`plan-0.7.md`](plan-0.7.md), „Einführung bei dir“), keinen eigenen.
- [ ] **88.** `env | grep _IMAGE_TAG`: erwartet eine Zeile, die auf `=0.6.1` endet. Endet sie auf `=0.4.0`, hängen alte Werte am Container; das hält 0.7.0 aus.
- [ ] **89.** `id -u`: erwartet `10001`. Bei `0` braucht `--set-password` später SSH und `docker exec -it -u stowly` ([`betrieb.md`](betrieb.md), 19.2).

**Stand 04.12.2026:** nicht gemeldet; der Anwender hat gleich aktualisiert (91 bis 96).

**Vorabversion:**
- [ ] **90.** `v0.7.0-rc.1` kommt erst, wenn der Image-Test grün ist; das eigene Stowly bietet sie nicht an. Freiwillig ein Testcontainer damit per Mausklick (leerer Ordner, Ports 8020 und 8444). Dort „Nach neuen Versionen suchen“ aus lassen und den Befehl für den Updater nicht ausführen: Er ersetzte den Updater des echten Stowly, denn der heißt immer `stowly-updater`.

**Stand 04.12.2026:** `v0.7.0-rc.1` auf `97fec08`, nachdem der volle Lauf auf dem Arbeitszweig grün war (Tests #31: alle sieben Stufen, 192 Prüfungen); im Release-Lauf #24 war der Image-Test (Stufen 1 bis 3 und 5) ebenfalls grün. Den Testcontainer hat der Anwender übersprungen. `v0.7.0` kam am selben Tag auf denselben Commit (Release #25); seitdem zeigt `latest` auf ghcr.io und Docker Hub auf 0.7.0.

**Am NAS, nach `v0.7.0`.** Unverzichtbar sind 91 bis 94, gleich nacheinander; 95 und 96 dürfen ein paar Tage warten.
- [ ] **91.** „Jetzt sichern“ und die Sicherung herunterladen.
- [ ] **92.** „Update installieren“. Erwartet nach ein bis zwei Minuten „Aktualisiert auf 0.7.0“ (in `update/log` „Aktualisiert von 0.6.1 auf 0.7.0.“). Steht dort „gescheitert“, hat der Updater 0.6.1 samt Datenbank zurückgeholt; der Grund steht in `update/log` im Datenordner (in der File Station).
- [ ] **93.** Die App am Handy über `https://<NAS>:8443` öffnen, denn HTTPS prüft keine Probe. Sicherung, Home Assistant, Sensor, Benachrichtigungen und KI-Vorschläge stehen wie vorher.
- [ ] **94.** Gleich danach, bevor in DSM etwas am Container geöffnet wird: unter Registrierung `latest` von `xbitwinsdkx/stowly` neu laden. Lokal ist `latest` wohl noch 0.4.0; legte DSM beim „Bearbeiten“ daraus neu an, startete Stowly nicht. Die Daten bleiben dabei heil.
- [ ] **95.** Den Updater erneuern: den neuen Befehl aus Einrichtung → „Updates“ einmal über den Aufgabenplaner ausführen. Erwartet unter Einrichtung → „Updates“ „Updater-Container bereit“; der Hinweis „Der Updater ist älter als Stowly“ verschwindet nach etwa einer halben Minute von selbst, auch auf der offenen Seite (die Version steht als `version=0.7.0` in `update/updater` im Datenordner). Nimmt DSM den Befehl nicht an, hilft der Befehl mit Image-Namen aus [`betrieb.md`](betrieb.md), 19.3.
- [ ] **96.** Im Terminal des Containers `env | grep -o '^STOWLY_[A-Z_]*'`: erwartet keine Namen, oder nur den aus 88 (`…_IMAGE_TAG`), wenn er dort auf `=0.4.0` endete; die Klonregel des Updaters lässt ihn stehen. Dazu nachsehen, ob das Protokoll des Containers „Ohne Wirkung, nichts zu tun“ nennt: Was dort steht, ist harmlos, auch weitere Namen, solange kein „Konfigurationsfehler“ erscheint. Die Umgebung nur unter Details ansehen, nie über „Bearbeiten“.

**Stand 04.12.2026:** Das Update per Knopf von 0.6.1 auf 0.7.0 ist durch, laut Anwender („Update ist durch“). 94 (`latest` neu geladen) hat er am 05.12. bestätigt; 91 und 93 hat er nicht einzeln gemeldet. 95 und 96 sind offen.

**Rückweg von Hand,** nur wenn 0.7.0 nicht läuft:
- [ ] **97.** 0.7.0 bringt keine Migration, und das Image 0.6.1 liegt noch am NAS. Den Container von 0.7.0 anhalten und in DSM einen aus `xbitwinsdkx/stowly:0.6.1` anlegen, mit demselben Ordner und denselben Ports. Erwartet: Stowly 0.6.1 mit den Daten von eben.

**Stand 04.12.2026:** nicht nötig, 0.7.0 läuft.

## AA. Brother QL-600 am Pi (0.7.1)

Automatisch geprüft: Das Koppeln erkennt die Produktnummer 20c0 als QL-600 und trägt ihn statt des alten Modells ein. Ein Brother mit unbekannter Nummer behält das Modell, und der Hinweis sagt, wo man es ändert; ohne Drucker am USB nennt der Hinweis das eingetragene Modell, und die App rät, den Drucker einzuschalten und noch einmal zu koppeln. Der Treiber schickt dem QL-600 den Datenstrom des QL-570 samt Umschaltung in den Rastermodus und liest seine Statusmeldung. Am Gerät ist der QL-600 noch nicht geprüft; seine Produktnummer und Statusmeldung stammen aus Brothers Unterlagen.

- [ ] **98.** QL-600 an den Pi, einschalten, `lsusb -d 04f9:`: erwartet `04f9:20c0` (Q9). Fehlt die Zeile: Ein-Taste, Kabel, Buchse.
- [ ] **99.** Stowly am NAS per Knopf auf 0.7.1. Erwartet „Aktualisiert auf 0.7.1“. Erst danach koppeln: Der Pi holt den Druckdienst vom laufenden Stowly.
- [ ] **100.** Den Pi neu koppeln, mit eingeschaltetem QL-600 (Drucker → „Raspberry Pi koppeln“, dann „Vorhandenen Drucker übernehmen“; das sudo-Passwort tippt der Anwender). Erwartet: „Am USB erkannt: Brother QL-600.“, das Testetikett kommt, die App zeigt „Gekoppelt: QL-600 am Pi …“ (Q9). Steht stattdessen „Am USB hängt noch kein Brother-Drucker“ (die App zeigt dann „Gekoppelt: Drucker am Pi …“), war er aus: Ein-Taste, noch einmal koppeln. Der Name des Druckers in Stowly bleibt; hieß er nach dem alten Modell, über „Bearbeiten“ auf seiner Karte umbenennen.
- [ ] **101.** Probedruck aus der App: endet „gedruckt“; die Karte nennt die Rolle (62 mm endlos).
- [ ] **102.** Nach über einer Stunde ohne Druck noch einmal `lsusb -d 04f9:` (Q10). Fehlt er, hat er sich selbst ausgeschaltet; dann vor dem Drucken die Ein-Taste drücken oder die Abschaltung mit Brothers „Printer Setting Tool“ am PC abstellen.

**Stand 12.12.2026** (Pi Zero W wie unter E, QL-600 mit 29-mm-Endlosrolle, Stowly 0.7.1 in Docker hinter einem eigenen Reverse Proxy mit eigener CA):
- **98 und 100 sinngemäß:** Mit Stowly 0.7.1 erkennt das Koppeln den QL-600 (`04f9:20c0`) und trägt ihn ein; mit 0.7.0 kannte es ihn noch nicht.
- **101 sinngemäß:** Der Probedruck aus der App kommt, die Karte zeigt „bereit".
- **Davor** nannte die App den Pi unter allen drei Adressen „nicht erreichbar". Den Geräten fehlte das Vertrauen in die CA von Stowly, und die http-Adresse scheitert aus der HTTPS-App an Mixed Content. Abhilfe dort: ein Zertifikat der eigenen CA in `tls/pi.crt`. Neu koppeln überschreibt es bis 0.7.1; das und die pauschale Meldung ändert 0.8.0 (`docs/plan-0.8.md`, Teil 1).
- Der Selbsttest übersprang das Testetikett mit `media_mismatch`: Die Konfiguration nennt 62 mm, eingelegt waren 29 mm. Aus der App druckt der Pi trotzdem, denn jede Vorlage bringt ihr Papier mit.
- Ein mit Kennwort exportierter Schlüssel ließ HTTPS still wegfallen; im Journal stand nur „[SSL] PEM lib".

## AB. Koppeln mit fester Adresse (0.8.0)

Automatisch geprüft: Erkennt das Koppeln den Brother am USB, gilt sein Modell, auch wenn `--model` ein anderes nennt; es bekommt nur der erste Brother mit Adresse am USB, jeder andere Drucker behält seines. `--model` gilt nur, wenn das Koppeln für den eingetragenen Drucker kein Modell erkennt: kein Brother am USB, ein Brother mit unbekannter Produktnummer, den die Adresse anspricht, oder bei einer neuen Konfiguration eine `--address`, die keinen Brother am USB anspricht (etwa `tcp://…`). Spricht die Adresse einer bisherigen Konfiguration den Brother am USB nicht an, bleibt ihr Modell, auch gegen `--model`. `--model` und `--address` zählen ohne Rand, leer wie nicht angegeben; ungültige weist `pair` ab, bevor es den Code einlöst. Spricht die Adresse den Brother am USB nicht an (andere Produkt- oder Seriennummer), bleibt auch sie, und das Koppeln nennt am Ende, was einzutragen ist: `usb://04f9` nur, wenn er allein am USB hängt und kein anderer Brother-Eintrag eine Adresse am USB hat, sonst mit Produktnummer, bei Verwechslungsgefahr auch mit Seriennummer. Hängen mehrere Brother am USB, geht es um einen, den die Adresse nennt, sonst um einen, den kein anderer Eintrag nennt, sonst um den ersten in sysfs; dabei zählt zuerst, dass kein anderer Eintrag ihn nennt, dann, dass der Treiber ihn sieht (nicht im Editor-Lite-Modus). Nennt ein anderer Eintrag den gewählten gezielter (Seriennummer vor Produktnummer vor nur `usb://04f9`), bleibt das Modell, ohne Hinweis, außer die Adresse spricht mehrere an, die der Treiber sieht (dann wie im nächsten Satz). Spricht die Adresse mehrere an, die der Treiber sieht, nennt das Koppeln für jeden eine eigene Adresse (mit Produktnummer, bei gleicher auch mit Seriennummer; trennt keine Adresse zwei gleiche, entfällt der Hinweis); haben sie verschiedene Produktnummern, bekommt der Drucker keins ihrer Modelle (eine bisherige Konfiguration behält ihres, eine neue bekommt `--model`, sonst `QL-800`). Steckt der gewählte im Editor-Lite-Modus, kommt nur der Hinweis dazu, mit dem Zusatz, danach noch einmal zu koppeln, wenn sonst ein Rat zur Konfiguration käme, wenn die Adresse daneben einen anspricht, den der Treiber sieht (dann bleibt auch das Modell), oder wenn seine Nummer kein Modell nennt (im Editor-Lite-Modus meist die des Massenspeichers, beim QL-700 2049; dann bleibt das Modell ungeprüft). Hat kein Brother der Konfiguration eine gültige Adresse am USB, sagt das Koppeln, wie der Brother dort unter einem freien Namen (`usb`, sonst `usb-2` …) hineinkommt; hängt keiner dort, sagt es, dass `--model` nichts ändert. Als erkannt nennt die Ausgabe nur, was am USB erkannt ist, nie das Modell aus `--model`. Am Gerät ungeprüft: ob sysfs die Seriennummer so liefert, wie der Treiber sie über USB liest (105).

- [ ] **103.** Beim ersten Koppeln mit Stowly ab 0.8.0 am NAS, das durchläuft (in 111, Ablauf wie 100; mit einem eigenen Zertifikat in `tls/` das nach `cert --own` in 116): erwartet wie bisher „Am USB erkannt: Brother QL-600.“ und kein Hinweis zur Adresse (bei `address` `usb://04f9`).
- [ ] **104.** Freiwillig, danach. Mit Schreibschutz vorher `sudo bash /opt/stowly-print/pi/overlay.sh off` und neu starten. Dann `sudo nano /etc/stowly-print/stowly-print.toml`, bei `address` `usb://04f9:2028` eintragen (die Nummer des alten QL-570) und mit eingeschaltetem QL-600 neu koppeln (Ablauf wie 100). Erwartet: „Am USB erkannt: Brother QL-600.“; vor dem Selbsttest der Hinweis „Am USB hängt ein Brother QL-600 (Produktnummer 20c0), doch in /etc/stowly-print/stowly-print.toml steht address = "usb://04f9:2028": …“ mit dem Rat zu `address = "usb://04f9"`; im Selbsttest „Testetikett: ok, übersprungen: Drucker meldet offline“; `model` und `address` in der Datei unverändert; die App meldet „Gekoppelt: QL-600 am Pi …“ ohne den Satz „Am Pi hing beim Koppeln kein Etikettendrucker am USB …“. Zurück: `address` wieder auf `usb://04f9` (steht bei `model` nicht schon `QL-600`, auch das eintragen), `sudo systemctl restart stowly-print`; ein Probedruck endet „gedruckt“. Mit Schreibschutz zuletzt `sudo bash /opt/stowly-print/pi/overlay.sh on` und neu starten.
- [ ] **105.** Freiwillig, zur Seriennummer: auf dem Pi `for d in /sys/bus/usb/devices/*; do grep -qx 04f9 $d/idVendor 2>/dev/null && cat $d/serial 2>/dev/null; done` (so liest sie das Koppeln) und `sudo lsusb -v -d 04f9:20c0 | grep iSerial` (so liest sie der Treiber). Kommt aus der ersten Zeile nichts und zeigt lsusb `iSerial 0`, meldet der QL-600 keine; dann entfällt der Rest. Weichen die beiden ab, bitte melden. Sind sie gleich: wenn gewünscht, wie in 104 bei `address` `usb://04f9:20c0/<Nummer>` eintragen und neu koppeln. Erwartet: „Am USB erkannt: Brother QL-600.“, kein Hinweis zur Adresse, das Testetikett kommt. Danach zurück wie in 104 (`address` wieder `usb://04f9`, `sudo systemctl restart stowly-print`, mit Schreibschutz zuletzt `overlay.sh on`).

**Stand 26.12.2026**, am Gerät mit 0.8.0 (Pi Zero W, QL-600):
- **103 sinngemäß:** Das Koppeln erkennt den QL-600 am USB, der Drucker ist danach „bereit“. Offen: ob ein Hinweis zur Adresse erschien.

## AC. Kamera am iPhone (0.8.0)

Automatisch geprüft, mit Attrappen der Kameras: Der Scanner erkennt die Hauptkamera an festen Namen oder am eindeutig kürzesten Namen der Rückkameras, auch mit Kameras in der Reihenfolge von WebKit und in einer anderen Sprache. Nennt die Liste keine Blickrichtung (Firefox, Safari vor 17), nimmt er nie die Frontkamera: Auf Französisch, Italienisch und Niederländisch erkennt er sie am Namen, sonst an der Blickrichtung ihrer Spur. Eine früher gemerkte Ultraweitwinkel-, Dual- oder Frontkamera ersetzt er beim ersten Start; „Kamera wechseln“ merkt er sich nicht. Verraten die Namen nichts (Android), bleibt es wie bisher: die gemerkte Kamera, sonst die des Browsers, und nur wenn diese nicht taugt, eine nach Fähigkeiten. Eine gemerkte Frontkamera ersetzt er dabei auch, wenn die Liste keine Blickrichtung nennt: Er erkennt sie an ihrer Spur oder am Namen. Nennt die Liste nur eine Rückkamera (etwa Chrome mit „camera2 0“ und „camera2 1“), gilt sie als Hauptkamera; „Wahl:“ zeigt dann „Hauptkamera, erkannt am kürzesten Namen der Rückkameras“, auch nach einer früher gemerkten Frontkamera. Ein Laptop mit nur einer Kamera bleibt bei ihr. Die echten Namen unter iOS 27 und die Frage nach der Kamera zeigt erst das Gerät ([`recherche.md`](recherche.md), Abschnitt 1).

- [ ] **106.** iPhone, am besten ein Pro-Modell und eines mit Dual-Kamera, in Safari: `https://<NAS>:8443/scan?diagnose` öffnen und die Kamera erlauben. Erwartet unter „Kamera:“ die Hauptkamera, ohne Zusatz wie Triple, Dual, Ultra oder Tele, und unter „Wahl:“ „Hauptkamera, erkannt am Namen“ oder „Hauptkamera, erkannt am kürzesten Namen der Rückkameras“. Die Zeile „Kameras:“ bitte abschreiben und melden: Sie ergänzt die festen Namen. Wenn möglich einmal mit der Sprache Englisch am iPhone wiederholen: erwartet unter „Kamera:“ „Back Camera“.
- [ ] **106a.** In der Web-App, mit der schon unter 0.7 gescannt wurde (gemerkt ist dort am Pro-iPhone meist die Dual-Kamera): Das erste Scannen nach dem Update öffnet die Hauptkamera, mit „2×“ wie bisher; ein Barcode aus etwa 20 cm ist scharf. Dabei öffnet es einmal zwei Kameras nacheinander: Bitte melden, wie oft iOS nach der Kamera fragt.
- [ ] **107.** Dort „Kamera wechseln“: „Wahl:“ zeigt „über „Kamera wechseln“, gilt bis zum Verlassen des Scanners“. Den Scanner verlassen und wieder öffnen (die Kamera-Infos bleiben in diesem Tab an): wieder die Hauptkamera wie in 106. „Ausblenden“ im Kasten (seit 0.9.0) oder `?diagnose=0` schaltet die Infos aus.
- [ ] **108.** In der Web-App vom Home-Bildschirm scannen. Eine Adresszeile hat sie nicht; die Kamera-Infos öffnet dort seit 0.9.0 Einstellungen → „Über“ → „Kamera-Infos“. Erwartet:
  - Beim ersten Scannen nach dem Start fragt iOS einmal nach der Kamera.
  - Den Scanner verlassen und wieder öffnen: keine neue Frage.
  - Stowly ganz schließen (im App-Umschalter nach oben wischen), neu öffnen und scannen: wieder genau eine Frage (WebKit-Fehler 327237). Fragt es öfter, bitte melden.
- [ ] **109.** In der Web-App bei der Frage „Nicht erlauben“ tippen: „Stowly darf die Kamera nicht benutzen“. Dann „Kamera erneut versuchen“ und „Erlauben“: Das Bild erscheint. Fragt iOS dabei nicht mehr, Stowly ganz schließen und neu öffnen.
- [ ] **110.** Freiwillig, der Weg ganz ohne Frage ([`betrieb.md`](betrieb.md), Abschnitt 7): Stowly in Safari öffnen, in den Website-Einstellungen die Kamera auf „Erlauben“ stellen. Erwartet: Scannen ohne Frage, auch nachdem Safari ganz geschlossen war. Bitte melden, wie die Menüs unter iOS 27 heißen („Website-Einstellungen“, beim Hinzufügen zum Home-Bildschirm „Als Web-App öffnen“).
- [ ] **110a.** Android, Chrome: `https://<NAS>:8443/scan?diagnose`. Erwartet unter „Wahl:“ „gemerkte Kamera; …“, „durch den Browser; …“ oder „nach Fähigkeiten; …“, bei nur einer Rückkamera in der Zeile „Kameras:“ „Hauptkamera, erkannt am kürzesten Namen der Rückkameras“, und das Bild ist das der Hauptkamera (nicht weitwinklig, ein Barcode aus etwa 20 cm scharf). Sonst bitte die Zeilen „Kamera:“ und „Kameras:“ melden.
- [ ] **110b.** Freiwillig, Android mit Firefox: `https://<NAS>:8443/scan?diagnose`. Erwartet unter „Wahl:“ „gemerkte Kamera; …“, „durch den Browser; …“ oder „nach Fähigkeiten; …“, nie die Frontkamera. War dort unter 0.7 die Frontkamera gemerkt, steht beim ersten Scannen „durch den Browser; …“, danach „gemerkte Kamera; …“. Nennt die Zeile „Kameras:“ nur eine Rückkamera, steht jedes Mal „Hauptkamera, erkannt am kürzesten Namen der Rückkameras“. Bitte die Zeile „Kameras:“ melden.

**Stand 26.12.2026**, am iPhone 14 Pro, App vom Home-Bildschirm (0.8.0):
- Beim Öffnen des Scanners füllt der Rahmen mal die ganze Breite, mal ist er ein kleineres Rechteck. Wahrscheinliche Ursache ist kein Linsenwechsel: iOS liefert das Bild erst quer und dreht es kurz danach, und der Rahmen richtete sich nach der Größe des Bilds. 0.9.0 ändert das (149).
- **106 bis 108** sind offen; welche Kamera läuft, zeigt ab 0.9.0 auch die Web-App (152).

## AD. Etiketten gedreht und übereinander (0.8.0)

Automatisch geprüft: Ohne die neuen Angaben bleibt jede Vorlage Byte für Byte wie in 0.7.1. Gedrehte Etiketten werden Format 3; der Druckdienst 0.8.0 setzt es, einem älteren stellt die App sie nicht zu. Der QR-Code wird nie kleiner als die bisherige Stufe „klein“. Steht der Regler „Größe“ auf den Punkten einer Stufe, schickt die App die Stufe nur, wo deren Feld passt, sonst `module_px`; das entscheidet sie nach jedem Wechsel von Papier, Länge, Drehung oder Lage neu. Was nicht passt, lehnt der Server mit einem Satz und einem Vorschlag ab, der wirklich hilft. Packungs-ID und Einlagerdatum stehen nur dann in einer Zeile, wenn das Datum dort ungekürzt passt; der Server misst es wie beim Rendern. Die Packungs-ID misst er in ihrer kleinsten Schrift mit der breitesten möglichen ID, nicht nur mit „A2B3C“; so wird keine echte ID gekürzt. Am Gerät ungeprüft: Lage, Ränder und Schnitt auf einem echten QL, ob sich die kleinsten Codes scannen lassen, und Schrift von 2 mm auf Thermopapier.

- [ ] **111.** Erst Stowly am NAS auf 0.8.0. Noch mit dem alten Druckdienst auf dem Pi die Gestaltung aus 112 speichern und eine Packung einlagern. Erwartet: Die Karte des Druckers zeigt „Druckdienst … kann noch keine gedrehten Etiketten.“ mit „Neu koppeln“, der Editor „Der Druckdienst … kann noch keine gedrehten Etiketten. Neu koppeln aktualisiert ihn.“ (seit 0.9.0 mit „(zuletzt bekannt)“, solange der Pi nicht gerade geantwortet hat); das Etikett bleibt ausstehend, nichts druckt. Dann den Pi neu koppeln (Ablauf wie 100): So bekommt er den Druckdienst 0.8.0. Liegt auf ihm noch ein eigenes Zertifikat in `tls/` (wie unter AA, Stand 12.12.), dabei 116: Das erste Koppeln hält dann an, und was hier und in 103 erwartet ist, gilt für das Koppeln nach `cert --own`. Nach „Verbindung prüfen“ ist die Meldung fort, und das ausstehende Etikett druckt gedreht (von selbst oder mit „Jetzt drucken“).
- [ ] **112.** QL-600 mit der 29-mm-Endlosrolle. Unter Drucker → Abschnitt „Etiketten“ → „Etiketten gestalten“ für das Packungs-Etikett „Länge in mm“ auf etwa 50, „Um 90° drehen“ an und beim QR-Code „Lage“ „übereinander“. Passen die Felder nicht, sagt es die Vorschau; dann beim MHD eine kleinere „Schrift“ oder das kurze „Datum“ wählen. Speichern, eine Packung einlagern. Erwartet: Das Etikett steht hochkant wie in der Vorschau, nichts ist abgeschnitten, der Schnitt sitzt, und der QR-Code bucht die Packung beim Scannen aus.
- [ ] **112a.** Wie 112, aber nur Packungs-ID und Einlagerdatum direkt nacheinander, beim Einlagerdatum das lange „Datum“, bei der Packungs-ID eine kleine „Schrift“. Erwartet: Steht das Datum neben der ID, ist es vollständig (ohne „…“); sonst steht es darunter, wie in der Vorschau.
- [ ] **113.** Dasselbe mit „Lage“ „rechts“, den Regler „Größe“ auf den kleinsten Wert und eine Schrift von 2 mm: Der Code lässt sich mit beiden Handys scannen, und die Schrift ist lesbar.
- [ ] **113a.** Dasselbe mit „Größe“ auf dem größten Wert, den die Vorschau zulässt: Der Code lässt sich scannen. Bitte melden, aus welchem Abstand er schon bucht: rechnerisch aus etwa dem 23-Fachen der Kante, die die App zeigt (bei 42,7 mm knapp 1 m); so weit weg zählt dann auch ein solches Etikett im Regal dahinter ([`etiketten.md`](etiketten.md), Abschnitt 2).
- [ ] **113b.** 29-mm-Endlosrolle, Zonen-Etikett: „Länge in mm“ 50, ungedreht, „Lage“ „links“, den Regler „Größe“ ganz nach rechts. Erwartet: Speichern geht ohne „zu groß“, das Etikett druckt wie in der Vorschau, und der Code öffnet beim Scannen die Zone.
- [ ] **114.** Mit 62-mm-Rolle (wo vorhanden): gedreht und „übereinander“, die Länge etwa 60 mm; dazu einmal gedreht bei 29 mm Länge mit so wenigen Feldern, wie die Vorschau verlangt. Erwartet wie 112.
- [ ] **115.** Ungedreht wie bisher: Ein Etikett ohne die neuen Angaben sieht aus wie unter 0.7.1.

**Stand 26.12.2026**, am Gerät mit 0.8.0 (Pi Zero W, QL-600):
- **111 teilweise:** Nach dem Update des Servers stand die Meldung auf der Karte. Nach dem Koppeln war sie mit „Verbindung prüfen“ fort, nach jedem Neuladen aber wieder da: Ohne frische Antwort kannte die App nur die Version vom Koppeln. Behoben in 0.9.0 (140). Offen: ob das ausstehende Etikett gedreht druckte.

## AE. Zertifikat des Pi (0.8.0)

Automatisch geprüft: Ein eigenes Zertifikat außerhalb von `tls/` lässt das Koppeln stehen. Liegt in `tls/` eines, das nicht vom letzten Koppeln stammt, hält das Koppeln an, bevor es den Code einlöst, und nennt `cert --own` und `cert --stowly`. `/v1/health` meldet Herkunft, Aussteller und Ablauf. Nach dem Koppeln, auch auf einem anderen Gerät, warnt die App nicht mehr mit dem Ablauf, den der Pi vorher beim Prüfen gemeldet hat; ein eigenes Zertifikat bleibt, mit dem Zusatz, dass der Pi es vor dem letzten Koppeln gemeldet hat. Scheitert danach das Prüfen, nennt der Rat auch die CA von Stowly und bietet sie zum Laden an. Ein gelungenes Prüfen nach dem Koppeln nimmt Zusatz und Download wieder weg, auch nach „Weiter“ und „Zurück“ im Assistenten. Ein Pi mit 0.7.x fragt beim Koppeln sein installiertes Programm, nicht das aus dem Paket. Leitet ein Reverse Proxy auf den HTTPS-Port von Stowly weiter und setzt dabei eine der üblichen Kopfzeilen, gilt er als Reverse Proxy. Die App nennt die neuen Gründe „Zertifikat“ und „Mixed Content“ nach festen Regeln. Kommt die Einrichtung über einen Reverse Proxy und könnte der Browser beim Prüfen nach dem lokalen Netzwerk fragen, prüft sie erst auf „Prüfen“ und wartet dann bis zu 15 Sekunden. Ob die Browser so scheitern und fragen, wie die Regeln annehmen, zeigt erst das Gerät.

- [ ] **116.** Nur wo ein eigenes Zertifikat noch in `tls/` liegt (wie unter AA, Stand 12.12.), und zwar aus 111 heraus als erstes Koppeln mit Stowly 0.8.0: den Pi neu koppeln. Erwartet „Koppeln angehalten: [https] nutzt …“ mit beiden Befehlen. Konfiguration und Zertifikate sind unverändert, `install.sh` meldet es ohne „FEHLER“ (`echo $?` zeigt `3`), und der Code aus der App gilt weiter, solange der Dialog in Stowly offen bleibt. Läuft auf dem Pi noch 0.7.x, installiert es vorher („Das installierte Programm kennt den Befehl cert noch nicht; …“) und endet mit „Angehalten (Meldung oben). Das Programm ist neu …“; die App zeigt dann weiter „Der Pi richtet sich ein …“. Hält es mit 0.7.x auf dem Pi stattdessen schon vor der Installation mit „Koppeln angehalten“ an, bitte melden; hat der Pi schon 0.8.0, ist genau das richtig. Den Befehl mit `--own` ausführen und noch einmal koppeln (derselbe Befehl, solange der Code gilt): läuft durch und meldet, dass HTTPS weiter das eigene Zertifikat nutzt ([`../pi/README.md`](../pi/README.md), S6 und S7).
- [ ] **117.** Ein eigenes Zertifikat nach `cert --own`: noch einmal neu koppeln. Erwartet: Es bleibt, und die Geräte erreichen den Pi weiter über HTTPS.
- [ ] **118.** „Verbindung prüfen“ auf der Karte des Pi: Die Zeile „HTTPS“ nennt „eigenes Zertifikat (Aussteller …) bis …“ bzw. „Zertifikat von Stowly bis …“, oder „aus“.
- [ ] **119.** Ein Handy, das der CA nicht vertraut, über die https-Adresse des Pi: „Verbindung prüfen“ nennt „Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.“ `https://<Adresse des Pi>:8443/v1/health` in einem neuen Tab zeigt die Warnung des Browsers.
- [ ] **120.** App über HTTPS, der Pi nur mit http-Adresse (die https-Adresse unter „Bearbeiten“ vorübergehend entfernen): In Safari nennt „Verbindung prüfen“ „Der Browser sperrt die http-Adresse des Pi.“ In Chrome ab 142 fragt Chrome stattdessen nach dem lokalen Netzwerk, und nach „Zulassen“ druckt es. Danach die https-Adresse wieder eintragen.
- [ ] **120a.** Freiwillig, nur mit Reverse Proxy unter einem öffentlichen Namen (etwa über NAT-Loopback) und Android mit Chrome ab 142, die CA von Stowly installiert: Einrichtung → „Sichere Verbindung“. Erwartet: „Nicht geprüft, ob dieses Gerät der CA von Stowly vertraut.“ mit „Prüfen“; Chrome fragt nicht von selbst, auch nicht nach dem Wechsel in eine andere App und zurück. „Prüfen“ tippen, die Frage nach dem lokalen Netzwerk erst nach etwa 10 Sekunden mit „Zulassen“ beantworten: „Dieses Gerät vertraut der CA von Stowly.“ Bitte melden, ob Chrome die Frage stehen lässt, wenn man länger als 15 Sekunden wartet (dann „Nicht bestätigt …“, und „Erneut prüfen“ hilft).
- [ ] **120b.** Freiwillig, nur mit einem Reverse Proxy, der auf den HTTPS-Port von Stowly weiterleitet (in DSM etwa Ziel HTTPS, `localhost`, 8443): Ein Gerät, das der CA von Stowly nicht vertraut, öffnet Stowly über den Proxy → Einrichtung → „Sichere Verbindung“. Erwartet: „… nicht über das HTTPS von Stowly, sondern über einen anderen Weg …“, darunter die Prüfung, die mit „Nicht bestätigt, dass dieses Gerät der CA von Stowly vertraut.“ endet. Steht dort „Scannen, Offline-Betrieb und Direktdruck gehen damit auf diesem Gerät.“, setzt der Proxy keine der üblichen Kopfzeilen: bitte melden, welcher Proxy.

**Stand 26.12.2026**, am Gerät mit 0.8.0 (Pi Zero W, eigenes Zertifikat):
- **116 erledigt:** Das erste Koppeln erkannte das eigene Zertifikat, hielt mit Exit-Code 3 an, bevor es etwas änderte, und nannte beide Befehle. Nach `cert --own` und demselben Befehl aus der App lief es durch.
- **118 mit eigenem Zertifikat erledigt:** Die Karte nennt „eigenes Zertifikat (Aussteller …) bis …“ und Druckdienst 0.8.0.
- **119** entfiel: Die Geräte vertrauten der eigenen CA schon.

## AF. WLAN des Pi (0.8.0)

Automatisch geprüft, nur mit Attrappen von NetworkManager, hostapd, dnsmasq, iw und systemd: Wechsel in beide Richtungen, Rückfall nach 60 Sekunden bzw. 2 Minuten, die Adresse aus dem Zertifikat, der Modus über Strom aus und an mit Schreibschutz, die Übernahme aus 0.7.x, auch neben einem Netzwerkkabel und nach einem Abbruch von `install.sh` an jeder Stelle, samt einer Reichweite aus der App dazwischen, dass ein Auftrag, den der Helfer eine Minute nicht abgeholt hat, verworfen wird und nie mehr läuft, dass der Helfer nicht ins Heim-WLAN wechselt, solange `99-stowly-ap.conf` aus 0.7.x liegt, und ein Start mit Kabel im selben Netz. Auf echter Hardware lief davon nichts. Die Schritte mit Befehlen und Erwartungen stehen in [`../pi/README.md`](../pi/README.md), Prüfliste R, U5, U5a, U5b, U5c und U6; hier nur, was zählt.

- [ ] **121.** Einrichten und hin und zurück (R1, R7): In der App „WLAN des Pi …“ → „Eigenes WLAN“ → „Umschalten“, dann zurück ins „Heim-WLAN“. Zählt: Der Pi ist im eigenen WLAN unter derselben Adresse erreichbar wie im Heim-WLAN, und „Verbindung prüfen“ gelingt in beiden.
- [ ] **122.** Handys im eigenen WLAN (R2 bis R5): Zählt: Im Keller druckt das iPhone über HTTPS, einmal mit dem Zertifikat von Stowly und einmal mit einem eigenen (AE).
- [ ] **123.** Strom aus und an (R6, R9), ohne und mit Schreibschutz, je nach einem Wechsel in beide Richtungen: Zählt: Der Pi kommt im zuletzt gewählten WLAN wieder, und die App erreicht ihn. Bitte die Zeit vom Einschalten bis zur Adresse am Handy notieren.
- [ ] **124.** Reichweite je Stufe am selben Ort (R10): Zählt: Die Signalstärke am Handy fällt von „normal“ über „mittel“ zu „gering“. Bleibt sie gleich, fällt die Auswahl vor dem Release heraus.
- [ ] **125.** Nur mit eigenem WLAN aus 0.7.x, ohne Netzwerkkabel (U5): nach dem Aktualisieren und dem nächsten Neustart dasselbe WLAN unter der Adresse aus dem Zertifikat statt 10.71.83.1. Eine von Hand eingetragene Adresse 10.71.83.1 geht dann nicht mehr.
- [ ] **125a.** Nur mit eigenem WLAN aus 0.7.x und Netzwerkkabel im Heimnetz (U5a): `install.sh` meldet „… feste Adresse 10.71.83.1/24 wie bisher (…)“, und nach dem Neustart ist der Pi im eigenen WLAN weiter unter 10.71.83.1 erreichbar; Umschalten aus der App geht.
- [ ] **125b.** Freiwillig, mit Netzwerkkabel im Heimnetz und gespeichertem eigenem WLAN ohne `--address` (R12): neu starten. Zählt: Der Pi bleibt im Heim-WLAN unter seiner Adresse dort, und die App nennt den Grund.

**Stand 26.12.2026**, am Gerät mit 0.8.0 (Pi Zero W, eigenes Zertifikat):
- **121 teilweise:** `install.sh` richtete den WLAN-Helfer von selbst ein („Heim-WLAN, gilt auch nach Strom aus und an“), das eigene WLAN kam mit `access-point.sh` dazu und läuft. Offen: der Weg hin und zurück aus der App.
- **122 mit eigenem Zertifikat erledigt:** Das iPhone tritt dem WLAN des Pi von selbst bei und druckt dort (F, 20). Offen: mit dem Zertifikat von Stowly.
- **123 bis 125b** sind offen.

## AG. Funktionen ein- und ausschalten (0.8.0)

Automatisch geprüft: Fehlt ein Schalter oder ist er unlesbar, gilt er als an; die KI nur zusammen mit „Was koche ich?“. Mit KI aus lehnt der Server Vorschläge und die Prüfung des Schlüssels vor allem anderen ab, auch für ältere Apps, und der Schlüssel bleibt; ein Auftrag, der beim Ausschalten schon läuft, schickt keinen weiteren Versuch an Anthropic, scheitert mit dem Satz aus den Einstellungen und zählt nicht. Mit Einkaufsliste aus bekommt Bring! nichts, und der Sensor meldet sie leer. Kennt ein älterer Server einen Schalter noch nicht, lehnt er nur diesen Befehl ab, und der Sync-Status sagt, dass der Server älter als die App ist.

- [ ] **126.** Am PC unter Einstellungen → „Funktionen“ „Statistik“ und „Einkaufsliste“ ausschalten. Am iPhone die App öffnen: Nach dem Abgleich fehlen Symbol und Menüeintrag der Statistik, die Einkaufsliste im Menü samt Zahl und ihre Kachel im Bestand, alle Knöpfe „Auf die Einkaufsliste“ und das Feld „Mindestbestand“. Wieder an: alles wieder da, die Einträge der Liste auch.
- [ ] **127.** Mit Bring!: Einkaufsliste aus. Erwartet: Der Sensor aus [`betrieb.md`](betrieb.md), Abschnitt 18, meldet sie leer. Einen Eintrag aus Stowly in Bring! abhaken, dann die Liste wieder einschalten: Nach dem nächsten Lauf ist er auch in Stowly erledigt ([`integrationen.md`](integrationen.md), 5.4).
- [ ] **128.** „Vorschläge von Claude“ aus: „Was koche ich?“ zeigt Zutaten und Such-Links, keine Vorschläge von Claude, und unter Einstellungen → „KI-Vorschläge“ steht „Ausgeschaltet“. Erwartet: Im Protokoll des Containers erscheint keine neue Zeile „KI-Vorschläge: Auftrag gestartet …“, und in der Konsole von Anthropic kommt keine Anfrage dazu. Wieder an: Vorschläge gehen ohne neuen Schlüssel. Gegenprobe: am PC aus und am iPhone vor dessen Abgleich auf „Was koche ich?“ nach Vorschlägen fragen: „Ausgeschaltet“, nicht „Kein API-Schlüssel“.
- [ ] **129.** „Was koche ich?“ aus: Menüpunkt, der Knopf bei den Warnungen und der Abschnitt „KI-Vorschläge“ fehlen. `/kochen` zeigt „„Was koche ich?“ ist ausgeschaltet“, und „Zu den Einstellungen“ springt zu „Funktionen“.
- [ ] **130.** Am iPhone im Flugmodus einen Schalter umlegen: Er gilt dort sofort. Flugmodus aus: Nach dem Abgleich gilt er auch am PC.
- [ ] **130a.** Freiwillig, gleich nach dem Update des Servers: am PC „Statistik“ ausschalten, bevor die App am iPhone sich aktualisiert hat. Erwartet: Solange die ältere App läuft, zeigt sie die Statistik noch; nach ihrer Aktualisierung fehlt sie, und der Schalter steht weiter auf aus.

## AH. Zugänge für andere Programme (0.8.0)

Automatisch geprüft: Ein Zugang gilt nur für seine Art und nur zum Lesen; Geräte- und Sensor-Token gelten dort nicht. Antwort, Reihenfolge, Kürzung, Parameter und Fehler wie in [`integrationen.md`](integrationen.md), Abschnitt 14; der Kalender nach RFC 5545; die Bremse mit 429; `no-store` auch auf Fehlern; das Log des Servers ohne den Schlüssel der Kalender-Adresse. Ein „Rückgängig“ nach dem Update auf eine Datenbank, die ein Zurückspielen unter 0.7.x hinterließ, behält die Zugänge; die alte Datenbank kommt dafür in einer Kopie zuerst auf den neuen Stand. Die fremden Programme lagen nicht vor; ihre Einstellungen in [`betrieb.md`](betrieb.md), Abschnitt 23, stammen aus deren Doku.

- [ ] **131.** In der App über die HTTPS-Adresse unter Einstellungen → „Zugänge für andere Programme“ einen Zugang „Programme (API)“ anlegen; Schlüssel und Adresse mit „Kopieren“ übernehmen, einmal am iPhone und einmal am PC (danach steht kurz „Kopiert“ da, und eingefügt ist der ganze Wert). Mit curl wie in 23.6: JSON mit `today`, `count` und `items`. Ohne Schlüssel: 401. Der Zugang zeigt danach „zuletzt benutzt …“ statt „noch nie benutzt“.
- [ ] **132.** Homepage (23.3): Die Kachel zeigt die Zahlen, die Liste Name und Zone mit Abstand. Bitte melden, ob Homepage der eigenen CA vertraut und wie.
- [ ] **133.** Home Assistant (23.4): `sensor.stowly_ablauf` hat eine Zahl als Zustand und die Liste in `items`; die Markdown-Karte zeigt sie. Im Log von HA keine Warnung zur Größe der Attribute.
- [ ] **134.** Node-RED (23.5): `msg.payload.items` im Knoten **debug**, `msg.statusCode` 200.
- [ ] **135.** Kalender (23.7): einen Zugang „Kalender-Adresse“ anlegen und die Adresse am iPhone als Kalenderabo eintragen, mit der eigenen CA von Stowly. Erwartet: ganztägige Termine „MHD: …“ an den Tagen des MHD, ohne Erinnerung. Dieselbe Adresse in Home Assistant als „Remote Calendar“: dieselben Termine.
- [ ] **136.** Im Protokoll des Containers steht der Kalender als `/api/read/v1/calendar/…`, ohne Schlüssel.
- [ ] **137.** Beide Zugänge in der App löschen: curl bekommt sofort 401, der Kalender beim nächsten Abruf 404 und keine neuen Termine.
- [ ] **137a.** In einem zweiten Browser am PC anmelden und dort eine Kalender-Adresse anlegen. Dann am iPhone unter „Geräte“ diesen Browser abmelden: Der Dialog nennt die Adresse, schon angekreuzt; danach „„…“ ist abgemeldet; 1 Zugang gelöscht“, und die Adresse fehlt unter „Zugänge für andere Programme“.
- [ ] **137b.** Freiwillig, nur wenn vor dem Update unter 0.7.x zurückgespielt wurde und unter „Zurückspielen“ noch „Rückgängig“ steht ([`betrieb.md`](betrieb.md), 8.3): einen Zugang anlegen und mit curl prüfen, dann „Rückgängig“. Erwartet: Stowly startet neu, alle Geräte bleiben angemeldet, curl bekommt weiter 200, und unter „Funktionen“ sind alle Schalter an.
- [ ] **137c.** Im zweiten Browser am PC (137a) eine neue Kalender-Adresse anlegen und dort über das Geräte-Menü „Abmelden“ wählen: Die Rückfrage nennt die Adresse mit Namen und sagt, dass sie weiter gilt und wo sie sich löschen lässt. „Abbrechen“, dann die Adresse unter „Zugänge für andere Programme“ löschen.

**Stand 26.12.2026**, mit 0.8.0:
- **132 auf anderem Weg:** Homepage zeigt die Zahlen aus `/api/ha/summary` (`total`, `state`, `expired`) mit dem Sensor-Token aus [`betrieb.md`](betrieb.md), Abschnitt 18, im Widget `customapi`. Auch das geht. Offen: der Weg mit einem eigenen Zugang (23.3).

## AI. Entnehmen ohne Rückfrage (0.8.0)

Automatisch geprüft: Abgelaufenes geht als entsorgt, alles andere als verbraucht, je Grund ein Aufruf; „Rückgängig“ holt die Packungen zurück; Entnahmen kurz hintereinander sammelt eine Meldung, die bis 8 Sekunden nach der letzten „Rückgängig“ für alle anbietet; ist sie abgelaufen, geschlossen oder verdrängt, beginnt die nächste eine neue. Ein Tipp auf eine einzelne Packung öffnet das Blatt, solange ein Entnehmen läuft, bis eine halbe Sekunde danach sowie nach einem Blatt oder einem Tipp auf eine Meldung; ein zweiter Tipp auf dieselbe Packung tut nichts. Das Angebot der Einkaufsliste steht 8 Sekunden ab dem zuletzt geleerten Produkt und nennt alle, die in dieser Zeit leer wurden, auch über eine neue Meldung hinweg; „Rückgängig“ nimmt nur die eigenen heraus, und nach Ablauf, ✕, Verdrängen oder „Auf die Einkaufsliste“ nennt ein neues nur, was danach leer wird; beim Scannen bleibt es bei „verbraucht“ mit dem Knopf „Entsorgt“.

- [ ] **138.** Im Bestand an einem Produkt mit einer frischen Packung „Löschen“ (am Handy hochkant seit 0.9.0 im Menü „⋯“): Sie ist mit einem Tipp weg, ohne Frage nach dem Grund; eine Meldung bietet 8 Sekunden lang „Rückgängig“ an. „Rückgängig“ tippen: Die Packung ist wieder da. Dann noch einmal löschen, unter „Details“ an einer Charge mit mehreren Packungen (gleiches MHD und gleiche Zone) „Entnehmen“ (das Blatt fragt nur, welche; eine Charge mit einer Packung geht mit dem Tipp) und bei den Warnungen eine abgelaufene Packung entnehmen. Einmal mit Tastatur am PC und einmal mit VoiceOver: Nach dem Tipp ist der Fokus nicht verloren, sondern im Inhalt der Ansicht, und die Seite springt nicht.
- [ ] **138a.** Am PC oder an einem großen Handy quer (ab 768 px Breite; darunter steht „Löschen“ im Menü „⋯“), im Bestand drei Produkte mit je einer Packung und ohne Mindestbestand zügig nacheinander „Löschen“, mit etwa einer Sekunde Abstand (ein Tipp in der halben Sekunde danach öffnet zum Schutz vor Doppeltipps das Blatt „Packungen löschen“, siehe 138c). Erwartet: eine Meldung, die mitzählt (bis „3 Packungen gelöscht“), daneben ein Angebot, das alle drei nennt, mit „Auf die Einkaufsliste“; keine weitere Meldung. Etwa 7 Sekunden nach dem letzten Tipp „Rückgängig“: Alle drei sind wieder da, das Angebot ist fort. Mit VoiceOver: Nach jedem Tipp wird die neue Zahl angesagt.
- [ ] **138b.** Ebenso, wieder ab 768 px Breite: ein Produkt mit einer Packung löschen und nur die Meldung „„…“ gelöscht“ mit ✕ schließen: Das Angebot bleibt. Eine Sekunde später ein zweites Produkt mit einer Packung löschen: Die neue Meldung nennt nur das zweite, das Angebot beide. „Rückgängig“: Nur das zweite ist wieder da; das Angebot nennt nur noch das erste und ist etwa 8 Sekunden nach dem zweiten Löschen fort. Dann ein Produkt löschen, im Angebot „Auf die Einkaufsliste“ tippen und eine Sekunde später ein weiteres löschen: Das neue Angebot nennt nur das weitere. Mit VoiceOver: Das geänderte Angebot wird angesagt.
- [ ] **138c.** Schutz vor Doppeltipps. Am PC auf „Löschen“ eines Produkts mit einer Packung doppelklicken, unter dem eines mit einer Packung steht. Am Handy im Blatt eines Produkts mit zwei Packungen „Alle 2 Packungen“ ankreuzen und auf „2 löschen“ doppeltippen; dann auf ✕ einer Meldung doppeltippen, die über der Zeile eines Produkts mit einer Packung liegt, und (seit 0.9.0) hochkant doppelt auf „⋯“ eines solchen Produkts. Mit der Tastatur bei einem Produkt mit zwei Packungen Enter auf „Löschen“, eine Packung ankreuzen und löschen, gleich danach noch einmal Enter. Erwartet jedes Mal: Weg ist nur, was gemeint war; der zweite Klick, Tipp oder das zweite Enter tut nichts oder öffnet das Blatt „Packungen löschen“ mit einer Packung, und „Abbrechen“ lässt sie stehen. Bei „⋯“ kann der zweite Tipp auch einen anderen Eintrag des Menüs treffen oder es schließen, nach dem ✕ einer Meldung die Details aufklappen; gelöscht wird dabei nichts. Eine Sekunde später geht sie wieder mit einem Tipp.
- [ ] **139.** In der Lösch-Historie: Die frischen Packungen stehen als „verbraucht“, die abgelaufene als „entsorgt“. Den Grund einer Packung auf „falsch erfasst“ ändern: Die Statistik zählt sie danach nicht mehr (44).

## AJ. Drucker im Blick (0.9.0)

Automatisch geprüft: Symbol und Karte in allen Zuständen; wann die App nach dem Drucker sieht, wen sie fragt und wann sie es dem Server meldet, mit Zeitgebern von Hand; Gerätename, Version und eigener Kontakt gegen den echten Server und den echten Druckdienst. Am Gerät ungeprüft: wie schnell das Symbol nach einem Wechsel des WLANs am iPhone folgt, ob 4 Sekunden für die Antwort eines Pi Zero W reichen und ob das Nachsehen den Drucker wach hält.

- [ ] **140.** Nur wo die Karte nach jedem Neuladen „… kann noch keine gedrehten Etiketten“ zeigte (111): Stowly nach dem Update auf einem Handy zuerst dort öffnen, wo es den Server erreicht, und „Jetzt aktualisieren“ tippen (ab 0.9.0 heißt der Knopf „Neu laden“); dann im WLAN des Pi öffnen, danach wieder dort, wo es den Server erreicht. Erwartet: Der Hinweis ist auf allen Geräten fort und bleibt es, auch nach dem Neuladen am PC. Bis dahin steht „(zuletzt bekannt)“ dabei.
- [ ] **141.** iPhone, Web-App, im WLAN des Pi, Drucker an, Rolle eingelegt: Stowly öffnen und nichts antippen. Erwartet: Nach einigen Sekunden steht neben der Wolke das Drucker-Symbol mit Haken, in Grau. Drucker ausschalten, nach einer Minute Stowly verlassen und wieder öffnen: Kreuz.
- [ ] **142.** Das iPhone vom WLAN des Pi ins Heim-WLAN und zurück wechseln, während Stowly offen ist. Erwartet: Das Symbol folgt binnen einer halben Minute, durchgestrichen im Heim-WLAN (der Pi ist im eigenen), mit Haken im WLAN des Pi. Bitte melden, wenn es länger dauert.
- [ ] **143.** Danach am PC, der den Pi nicht erreicht, die Seite „Drucker“ öffnen und nichts prüfen. Erwartet: „Zuletzt gesehen … durch „<Name des iPhones>““ mit Temperatur und Laufzeit von da; dazu „Dieses Gerät hat den Drucker noch nicht erreicht.“ oder keine Zeile, wenn der Browser erst fragen müsste. In Firefox und Chrome fragt der Browser beim Öffnen nicht nach dem lokalen Netzwerk.
- [ ] **144.** Im Heim-WLAN, der Pi im eigenen (wie in 142): zwei Packungen mit Etikett einlagern. Erwartet: Das Symbol ist durchgestrichen, bernsteinfarben und zeigt „2“; auf anderen Geräten bleibt es grau und ohne Zahl. Zurück ins WLAN des Pi, Drucker an: Binnen etwa einer Minute drucken die Etiketten, und die Zahl verschwindet. Dort mit ausgeschaltetem Drucker ein Etikett: Es gilt gleich als fehlgeschlagen, und das Symbol ist ein graues Kreuz ohne Zahl; nach dem Einschalten „Erneut drucken“.
- [ ] **145.** Android, Chrome, ohne je „Verbindung prüfen“ getippt zu haben: Stowly öffnen. Erwartet: keine Frage nach dem lokalen Netzwerk; erst „Verbindung prüfen“ löst sie aus.
- [ ] **146.** Q10 noch einmal, jetzt mit Stowly offen und sichtbar im WLAN des Pi (die App sieht dann alle fünf Minuten nach): Bitte melden, ob der Drucker sich noch von selbst ausschaltet.
- [ ] **147.** Nur mit eigenem Zertifikat in `tls/` und noch 0.7.x auf dem Pi (116): den Pi koppeln, bis er anhält und der Dialog „Der Pi richtet sich ein …“ zeigt. Den Dialog schließen, auf dem Pi `cert --own` ausführen, dann denselben Befehl innerhalb von 30 Minuten noch einmal. Erwartet: Das Koppeln läuft durch. Den Dialog zwischendurch wieder öffnen: derselbe Befehl mit Restzeit, am Ende „Gekoppelt: …“. Ab 0.8.0 hält der Pi an, bevor er sich meldet: Der Dialog zeigt weiter „Wartet auf den Pi …“ und muss offen bleiben, sonst gilt der Code nicht mehr.
- [ ] **148.** Einen Tag lang kein Gerät ins WLAN des Pi bringen. Erwartet: Die Karte zeigt „zuletzt bereit“ in Grau und sagt, dass der Stand alt ist.

**Stand 27.12.2026** (Raspberry Pi 5, QL-600): Der Pi ist mit 0.9.0 neu gekoppelt, laut Anwender. Die Prüfungen am Pi hat er übersprungen; 140 bis 148 sind offen.

## AK. Kamera am iPhone (0.9.0)

Automatisch geprüft, mit nachgespielten Bildgrößen: Das Bild erscheint erst, wenn es hochkant ist oder die Wartezeit um ist; der Rahmen richtet sich nie nach der Bildgröße; der Zoom wird je Gerät gemerkt, auch der verkleinerte. Gescannt wird schon vor dem Einblenden. Wie iOS das Bild wirklich liefert und ob das Neusetzen ein zu kleines Bild richtet, zeigt erst das Gerät.

- [x] **149.** iPhone, Web-App, ohne Kamera-Infos: den Scanner zehnmal öffnen und verlassen. Erwartet: rund eine Sekunde ein drehender Ring, dann füllt das Bild die Fläche; der Rahmen ist jedes Mal gleich groß und springt nicht.
- [ ] **150.** Dasselbe mit den Kamera-Infos (Einstellungen → „Über“ → „Kamera-Infos“). Beide Durchgänge sind nötig: Der Kasten zeichnet die Seite jede Sekunde neu und kann den Fehler verdecken. Die Zeile „Bildgrößen bisher“ nach dem ersten Öffnen ablesen: erwartet erst quer, dann nach etwa einer halben Sekunde hochkant. Danach näher heran, weiter weg und kippen; mehr als zwei Einträge bitte melden, ebenso ein zu kleines Bild nur ohne Kasten.
- [ ] **151.** Sperren und entsperren, die App wechseln und zurück, einmal reihum „Kamera wechseln“, das Gerät mit laufendem Scanner quer und wieder hochkant drehen. Erwartet: Nach jedem Schritt füllt das Bild die Fläche, und der Rahmen bleibt darin.
- [ ] **152.** In den Kamera-Infos steht unter „Kamera:“ die Hauptkamera (106). Zeigt der Kasten eine andere, bitte die Zeilen „Kamera:“, „Kameras:“ und „Wahl:“ melden. „Ausblenden“ tippen: Der Kasten ist fort und kommt auch über „Jetzt scannen“ nicht wieder.
- [ ] **153.** Den Zoom auf 1× stellen. Scanner verlassen und öffnen, Stowly ganz schließen und öffnen, die Kamera wechseln: immer 1×. Dasselbe mit 2×; dort die Taschenlampe einschalten: Das Bild bleibt gleich nah. Ein Etikett wird in normalem Abstand erkannt. Unter Android ebenso mit 2×.

**Stand 27.12.2026**, am iPhone mit 0.9.0:
- **149 erledigt:** Der Scanner, mehrmals geöffnet und verlassen: Nach etwa einer Sekunde füllt das Bild die Fläche, und der Rahmen springt nicht.
- **153 teilweise:** Auf 1× gestellt, steht der Zoom auch nach dem Schließen von Stowly wieder auf 1×. Offen: Wechsel der Kamera, 2× mit Taschenlampe, Android.
- **150 bis 152** sind offen.

## AL. Bestand und MHD am Handy (0.9.0)

Automatisch geprüft: Zeile, Menü und Details mit denselben Aktionen wie am PC; Reihenfolge samt Richtung bleibt je Gerät; ein Tipp in der halben Sekunde nach dem Öffnen des Menüs löscht nichts; das MHD-Feld versteht dieselben Eingaben wie beim Einlagern, und leer gespeichert ändert es nichts. In Chrome bei 320 bis 430 px Breite angesehen, nicht in Safari.

- [x] **154.** iPhone, Web-App, Bestand hochkant. Erwartet: Beschriftungen der Kacheln in einer Zeile, jede Zeile der Liste gleich hoch, nichts ragt rechts hinaus.
- [ ] **155.** Im Auswahlfeld über der Liste (ab Werk „Produkt: A bis Z“) „Menge: viel zuerst“ wählen, Stowly im App-Umschalter schließen und neu öffnen: Auswahl und Reihenfolge sind geblieben, und iOS vergrößert die Seite beim Antippen nicht. Ein großes Handy quer drehen (ab 768 px Breite): dieselbe Reihenfolge, mit Pfeil am Spaltenkopf. Dort umdrehen und zurück hochkant: Die neue Richtung steht auch hier.
- [ ] **156.** Eine Zeile antippen, dann „⋯“. Erwartet: Die Zeile klappt die Details auf, mit Bild, falls es eines gibt; „⋯“ öffnet das Menü von unten, und der letzte Eintrag liegt über dem Strich am unteren Rand. „Löschen“ bei einer Packung: sofort weg, mit „Rückgängig“; bei mehreren fragt das Blatt, welche. Bitte melden, wenn die Liste dabei springt.
- [ ] **157.** Details → „Bearbeiten“, ins Feld „MHD“ tippen. Erwartet: Das Feld ist leer, darüber steht „Bisher …“, die Tastatur hat Ziffern und Komma, und das Feld bleibt über ihr sichtbar. `231227` tippen, mit ✕ leeren (die Tastatur bleibt offen), `23,12,27` tippen: beide Male „Verstanden: 23.12.2027 …“. Mit geschlossener Tastatur auf ✕ tippen: Bitte melden, wenn sie nicht aufklappt. Leer speichern: Das MHD ist unverändert. „MHD entfernen“ ankreuzen und speichern: Es ist weg.
- [ ] **158.** Mit VoiceOver über eine Zeile wischen. Erwartet: Details mit Name, Menge, Zonen, das kritischste MHD, dann „Menü: <Name>“. Nach dem Schließen des Menüs steht der Fokus wieder darauf.
- [ ] **159.** Android, Chrome: 154, 156 und 157 je einmal. Punkt und Komma werden beide verstanden.

**Stand 27.12.2026**, am iPhone mit 0.9.0:
- **154 erledigt:** Hochkant steht jedes Produkt in einer Zeile, und rechts ragt nichts hinaus.
- **155 teilweise:** „Menge: viel zuerst“ bleibt nach dem Schließen von Stowly gewählt. Offen: das Querformat.
- **157 teilweise:** `231227` im Feld „MHD“ zeigt „Verstanden: 23.12.2027 …“. Offen: ✕, leer speichern, „MHD entfernen“.
- **156, 158 und 159** sind offen.

## AM. Neue Version (0.9.0)

Automatisch geprüft: Der Hinweis steht auf jeder Seite, sobald der Server eine neuere Version kennt, und verschwindet, wenn das Update läuft oder die Suche aus ist; Sprünge landen beim Abschnitt, auch wenn die Seite noch nachlädt. Prüfen lässt sich das am Gerät zum ersten Mal mit dem Update von 0.9.0 auf 0.9.1: 160 und 161 vor dem Installieren, 162 dabei. Das eigene NAS läuft seit dem 27.12.2026 mit 0.9.0.

- [ ] **160.** iPhone, Web-App, eine neuere Version ist veröffentlicht, die Suche ist an, und der Server kennt die Version schon (die Push-Nachricht kam, oder auf einem anderen Gerät „Nach Updates suchen“ getippt): Stowly öffnen. Erwartet: binnen etwa einer Minute ein Punkt am Menü-Knopf; VoiceOver liest „Menü, Version … verfügbar“. Im Menü die erste Zeile antippen: Die Überschrift „Aktualisierung“ steht direkt unter der Kopfzeile und bleibt dort. Auf die Wolke tippen und zurückwischen: Die Seite steht wieder dort. Am PC steht derselbe Hinweis über „Abmelden“.
- [ ] **161.** Die Push-Nachricht „Neue Version“ antippen, auf einem Gerät bei geschlossener, auf einem anderen bei offener App (sie kommt je Version einmal), dort einmal mit offenem Scanner und unter Android einmal, nachdem Stowly lange im Hintergrund war. Erwartet: der Abschnitt „Aktualisierung“ (unter iOS öffnet ein Tipp Stowly womöglich nur am Anfang).
- [ ] **162.** Das Update installieren. Erwartet: Der Hinweis verschwindet; danach kommt das Band „Neue Fassung der App“, und „Neu laden“ lädt genau einmal neu.

## AN. Rückrufe prüfen (0.9.0)

Automatisch geprüft, mit selbst geschriebenen Meldungen und einem nachgebildeten Portal: Lesen der MHD-Angaben und Barcodes, Vergleich in beiden Stufen, Ausblenden auf mehreren Geräten und ohne Verbindung, Push genau einmal je Treffer, Störungen des Portals, der Schalter. Ob der Abruf vom echten Portal aus dem Container gelingt, zeigt erst der Betrieb (163).

- [x] **163.** Nach dem Update, mit etwas im Bestand, zwischen 8 und 21 Uhr: Seite „Warnungen“ öffnen, einige Minuten nach dem Start des Servers. Erwartet am Fuß: „Rückrufe zuletzt geprüft: heute, …“ mit der Zahl der Meldungen, dazu „Kein Hinweis heißt nicht, dass es keinen Rückruf gibt.“ Steht dort, dass Stowly das Portal nicht erreicht oder die Liste anders aussieht, bitte melden, mit den Zeilen aus dem Log, die „Rückrufe:“ enthalten (`docker compose logs stowly`).
- [ ] **164.** Am nächsten Tag nach 19 Uhr noch einmal: Der Zeitpunkt ist von heute, zwischen 17 und 19 Uhr.
- [ ] **165.** Zur Probe eines Treffers: auf lebensmittelwarnung.de eine Meldung mit klarem MHD heraussuchen, die mindestens einen Tag alt ist (neuere kennt Stowly womöglich erst nach dem nächsten Abruf), und in „Von Hand einlagern“ ein Produkt mit Name, Marke und MHD wie in der Meldung anlegen. Erwartet nach dem nächsten Abgleich: im Bestand ein Hinweis über den Kennzahlen und das Kennzeichen an der Zeile, unter „Warnungen“ ganz oben eine Karte mit Grund, Hersteller, MHD und Charge.
- [ ] **166.** iPhone, Web-App: dort „Meldung ansehen“ antippen. Erwartet: Die Meldung öffnet sich, und der Weg zurück führt in Stowly. Danach ohne Verbindung (Flugmodus): Die Karte ist weiter da.
- [ ] **167.** Auf dem iPhone ohne Verbindung „Nicht betroffen“ antippen, dann die Verbindung einschalten. Erwartet: Der Hinweis ist sofort fort, ohne dass die Seite springt, nach dem Abgleich auch auf dem zweiten Gerät. „Wieder zeigen“ am Fuß holt ihn auf beiden zurück. Stehen dort zwei Karten, einmal schnell doppelt auf „Nicht betroffen“ tippen: Nur die erste verschwindet. Dann „Entnehmen“: In der Lösch-Historie steht „entsorgt“, auch bei gutem MHD.
- [ ] **168.** Push: Kommt zu einem neuen Treffer eine Nachricht „Rückruf prüfen“, sie antippen. Erwartet: die Seite „Warnungen“ beim Abschnitt „Rückrufe“ (unter iOS öffnet ein Tipp Stowly womöglich nur am Anfang).
- [ ] **169.** Einstellungen → „Funktionen“ → „Rückrufe prüfen“ aus. Erwartet: Auf allen Geräten sind Hinweise und Fußzeile fort. Wieder an: Nach dem nächsten Abruf sind sie da, ohne neue Push-Nachricht zu schon Gemeldetem.
- [ ] **170.** Nach einigen Wochen: Wie viele Hinweise kamen, und wie viele waren falsch? Bitte melden, bei falschen mit Name und Marke des Produkts und dem Link der Meldung.

**Stand 27.12.2026** (eigenes NAS, 0.9.0):
- **163 erledigt:** Nach dem Update steht unter „Warnungen“ „Rückrufe zuletzt geprüft: heute, …“. Der Server hat die Liste also zum ersten Mal vom echten Portal geladen und gelesen.
- **164 bis 170** sind offen.

## AO. Eigenes WLAN in der App einrichten (0.9.0)

Automatisch geprüft, mit Attrappen für hostapd, NetworkManager und die SD-Karte: alle Angaben und ihre Grenzen, jeder Fehler mit seinem Satz, Zusammenführen mit der bisherigen Einrichtung, der Weg am Schreibschutz vorbei, die Rettungsdatei, und dass das Passwort in keiner Antwort und keinem Log steht. Am Gerät ungeprüft ist alles, was Dateirechte, Dauer und das WLAN selbst betrifft; die genaueren Schritte stehen in [`../pi/README.md`](../pi/README.md), Prüfliste R13 bis R18 (Nummern in Klammern).

- [ ] **171.** Vor dem Koppeln, mit dem Druckdienst aus 0.8.0: auf der Karte des Druckers „Verbindung prüfen“, dann „WLAN des Pi …“. Erwartet: Umschalten geht wie bisher, und der Dialog sagt, dass Einrichten (mit eigenem WLAN: Name oder Passwort ändern) erst nach dem Neukoppeln geht. Dann den Pi neu koppeln, im Heim-WLAN (Ablauf wie 100).
- [ ] **172.** (R13) Der Pi ist im Heim-WLAN und hat noch kein eigenes (sonst zuerst 178), das Gerät erreicht ihn über https: „Verbindung prüfen“, „WLAN des Pi …“, Name und Passwort eingeben oder den Vorschlag nehmen, „Einrichten“. Erwartet: Beim Tippen schreibt die Tastatur nicht von selbst groß und korrigiert nichts; danach „Geschafft“ mit Name, Passwort und QR-Code. Bitte melden, wie lange es am Pi Zero W dauert (geschätzt 5 bis 15 Sekunden, die Grenze ist 30), und ob das Handy dabei ein eigenes Passwort einsetzen oder das eingegebene sichern will.
- [ ] **173.** (R14) Passwort kopieren, Häkchen setzen, „Jetzt umschalten“. In den WLAN-Einstellungen das WLAN des Pi wählen und einfügen, dann zurück zu Stowly. Erwartet: Der Dialog mit Passwort und QR-Code steht noch da. Danach ein zweites Handy mit dem QR-Code verbinden: Es tritt dem WLAN bei, und Stowly erreicht den Pi dort über https.
- [ ] **174.** (R16) Dasselbe mit eingeschaltetem Schreibschutz (`overlay.sh on`): im Heim-WLAN den Namen ändern, umschalten, Strom aus und an. Erwartet: Der Pi kommt mit dem neuen Namen und im gewählten WLAN wieder.
- [ ] **175.** (R15) Im Heim-WLAN nur den Kanal ändern, das Passwort leer lassen. Erwartet: Nach dem Umschalten verbinden sich die Handys wieder, ohne neues Passwort. Freiwillig: ein Name mit Leerzeichen und Sonderzeichen sowie ein Passwort nur aus Ziffern; bitte melden, welches Handy dann per QR-Code beitritt.
- [ ] **176.** Der Pi ist im Heim-WLAN. Auf einem Gerät, das seinem Zertifikat nicht vertraut, „Verbindung prüfen“. Erwartet am iPhone: Die Karte nennt das Zertifikat, und „WLAN des Pi …“ fehlt. In Chrome ab 142 (PC oder Android): Der Pi antwortet über http, und der Dialog erklärt (mit eigenem WLAN nach „Name oder Passwort ändern“), dass Einrichten https braucht, mit „CA von Stowly laden“ (nicht bei einem eigenen Zertifikat); Felder gibt es dort nicht.
- [ ] **177.** (R18) Rettungsdatei: Der Pi ist im eigenen WLAN. SD-Karte in einen PC, auf der Boot-Partition eine leere Datei `stowly-heim-wlan` anlegen (mit oder ohne `.txt`), Pi starten. Erwartet: Er ist im Heim-WLAN, und die Datei ist fort. Einmal mit und einmal ohne Schreibschutz.
- [ ] **178.** (R17) Im Heim-WLAN „Entfernen …“, dann „Entfernen“. Erwartet: „Eigenes WLAN entfernt.“, und der Dialog bietet wieder „Einrichten“ an; nach Strom aus und an ist der Pi im Heim-WLAN.

**Stand 27.12.2026:** 171 bis 178 sind offen; die Prüfungen am Pi hat der Anwender übersprungen (AJ).

## AP. Einfügemarke am iPhone (0.9.1)

Automatisch geprüft, mit den Maßen des iPhone 14 Pro nachgerechnet: „Einlagern“ und „Von Hand eingeben“ enden in der App vom Home-Bildschirm mit und ohne Tastatur am unteren Rand. In Chrome liegen beide in fünf Fenstergrößen wie vorher. Ob die Marke jetzt im Feld steht, zeigt nur das iPhone. Bei anderen stand sie nicht jedes Mal falsch, an einem iPhone nur bei 2 von rund 40 Versuchen. Auch fünf gute Versuche beweisen deshalb noch nichts: Bitte auch später melden, wenn sie wieder unter dem Feld steht.

- [ ] **179.** iPhone, App vom Home-Bildschirm. Unter Einstellungen → „Über“ steht bei „Version“ vorn „Stowly 0.9.1“; steht dort noch „Stowly 0.9.0“, zuerst im Band „Neue Fassung der App“ auf „Neu laden“ tippen. Dann im Bestand nach unten scrollen, unten den runden Knopf mit dem Plus antippen, einen Barcode scannen und das MHD-Feld antippen; fünfmal, davon zweimal, nachdem Stowly ganz geschlossen war (im App-Umschalter nach oben wischen). Erwartet: Die Einfügemarke steht im Feld, auch nach den ersten Ziffern. Das Blatt schließt unten an die Tastatur an, und „Einlagern“ ist ganz zu sehen.
- [ ] **180.** Ein unbekanntes Produkt scannen: erst „Name“ antippen, dann das MHD-Feld. Erwartet: Die Marke steht jedes Mal im angetippten Feld. Beim Namen darf ein Teil der Knöpfe hinter der Tastatur liegen, beim MHD-Feld nicht.
- [ ] **181.** Die Tastatur schließen: Das Blatt sitzt am unteren Rand, ohne Streifen darunter, und bleibt stehen, wenn man daran nach oben oder unten zieht. Dann einlagern. Danach zwei weitere Produkte wie im Alltag, ohne den Scanner zu verlassen: scannen, ins MHD-Feld tippen, das Datum eingeben und bei offener Tastatur „Einlagern“ antippen. Nach jedem Einlagern gleich unten bei der Menge „+“ und wieder „−“ antippen. Erwartet: Die Marke steht jedes Mal im Feld, die Scan-Ansicht füllt danach wieder den Bildschirm, und die Knöpfe reagieren dort, wo sie zu sehen sind.
- [ ] **182.** Im Scanner „Von Hand“ antippen und eine Packungs-ID eintippen. Erwartet: Die Marke steht im Feld. Bitte melden, ob das Feld gleich über der Tastatur steht oder erst nach dem ersten Zeichen.
- [ ] **183.** Im Bestand das letzte Produkt antippen, damit es aufklappt, ganz nach unten scrollen, bei einer Packung „Bearbeiten“ und dann das MHD-Feld antippen; ein paarmal, danach auch bei anderen Produkten. Dieser Dialog ist unverändert: Bitte melden, wenn die Marke dort unter dem Feld steht.

**Stand 02.01.2027:** 179 bis 183 sind offen.
