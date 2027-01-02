# Änderungen

Jede Version, die auf GitHub erscheint, steht hier. Der Abschnitt einer Version wird zum Text ihres Releases; die App zeigt ihn unter Einstellungen → Aktualisierung. Muss beim Umstieg etwas von Hand geschehen (Compose-Datei, Umgebungsvariablen, der Updater), steht es unter „Von Hand“.

## 0.9.1

Von Hand: nichts. Wer eine Version überspringt, braucht deren Schritte „Von Hand“ (Releases auf GitHub).

Einfügemarke beim Einlagern am iPhone.

- **Einfügemarke am iPhone:** In der App vom Home-Bildschirm blinkte sie (der Cursor) beim Einlagern manchmal unter dem MHD-Feld statt darin. In den beiden Dialogen des Scanners, „Einlagern“ und „Von Hand eingeben“, ist das behoben, am Gerät aber noch nicht geprüft. Andere Dialoge mit Textfeldern, etwa „Packung bearbeiten“ im Bestand, sind unverändert; dort könnte es auch vorkommen.

## 0.9.0

Von Hand: Den Pi einmal neu koppeln, wenn sich sein eigenes WLAN in der App einrichten lassen soll (Drucker → „Raspberry Pi koppeln“, dann „Vorhandenen Drucker übernehmen“). Nur so bekommt er den neuen Druckdienst, den auch die Datei `stowly-heim-wlan` (unten) braucht; alles andere geht auch mit dem alten. Ist der Pi gerade in seinem eigenen WLAN, vorher in der App ins Heim-WLAN umschalten. Wer eine Version überspringt, braucht zusätzlich deren Schritte „Von Hand“ (Releases auf GitHub).

Rückrufe im Bestand erkennen, das WLAN des Pi in der App einrichten, der Drucker auf allen Geräten im Blick und der Bestand am Handy in einer Zeile je Produkt.

- **Rückrufe:** Einmal am Tag lädt der Server die Liste von lebensmittelwarnung.de und vergleicht sie bei sich mit dem Bestand; davon geht nichts nach außen. „Rückruf“: Barcode und MHD stehen in der Meldung. „Rückruf prüfen“: Name und MHD passen. Unter „Warnungen“ steht, was die Meldung zu Grund, Hersteller und Charge sagt, dazu Datum und Link; „Nicht betroffen“ blendet sie auf allen Geräten aus. Neue Treffer kommen auch als Push. Ab Werk an, abschaltbar unter Einstellungen → Funktionen.
- **Eigenes WLAN des Pi:** Name und Passwort vergibt man jetzt in der App, ohne Terminal: auf der Karte des Druckers „Verbindung prüfen“, dann „WLAN des Pi …“. Ändern und Entfernen gehen dort auch, andere Handys verbinden sich per QR-Code. Das Passwort geht nur über HTTPS und direkt an den Pi. Ist es vergessen, bringt eine leere Datei `stowly-heim-wlan` auf der Boot-Partition der SD-Karte den Pi zurück ins Heim-WLAN.
- **Drucker neben der Wolke:** Ein Symbol zeigt, wie dieses Gerät den Drucker erreicht: Haken bereit, Kreuz nicht bereit, durchgestrichen nicht erreichbar. Eine Zahl daneben sind eigene Etiketten, die auf ihn warten.
- **Wer den Drucker zuletzt sah:** Die App sieht jetzt von selbst nach dem Drucker und meldet, was sie sieht. Seine Karte zeigt auf allen Geräten „Zuletzt gesehen … durch „<Gerät>““, auch am PC, der das WLAN des Pi nie erreicht.
- **Veraltete Warnung behoben:** „Druckdienst 0.7.1 kann noch keine gedrehten Etiketten“ kam nach jedem Neuladen wieder, obwohl der Pi neuer war. Jetzt genügt es, dass ein Gerät ihn einmal gesehen hat.
- **Koppeln:** Den Dialog zu schließen, während der Pi sich einrichtet, bricht das Koppeln nicht mehr ab, und der erste Drucker wird auch dann Standarddrucker.
- **Bestand am Handy:** Hochkant steht jedes Produkt in einer Zeile. Antippen zeigt die Details, dort auch das Produktbild; alles andere steht im Menü „⋯“, auch „Löschen“. Sortieren geht jetzt auch hochkant, und die Kacheln brechen nicht mehr unnötig um.
- **Gemerkt je Gerät:** die Sortierung des Bestands und der Zoom des Scanners.
- **MHD beim Bearbeiten:** dasselbe Feld wie beim Einlagern, mit Komma auf der Tastatur und „Verstanden: …“ (`231227` wird 23.12.2027). Ein leeres Feld lässt das Datum jetzt stehen; entfernt wird es mit „MHD entfernen“.
- **Kamera am iPhone:** Der Rahmen springt beim Öffnen nicht mehr. Das Bild erscheint erst, wenn iOS es gedreht hat, etwa eine Sekunde nach dem Öffnen; gescannt wird schon vorher. Welche Kamera läuft, zeigen die „Kamera-Infos“ unter Einstellungen → Über, jetzt auch in der Web-App.
- **Neue Version:** Gibt es eine, steht es auf jeder Seite, am PC über „Abmelden“, am Handy als Punkt am Menü. Die Push-Nachricht dazu öffnet gleich den Abschnitt „Aktualisierung“ (unter iOS womöglich nur Stowly). Das Band für neue Dateien der App heißt jetzt „Neue Fassung der App“ mit „Neu laden“.

## 0.8.0

Von Hand: Liegt am Pi ein eigenes Zertifikat in `tls/`, installiert das erste Koppeln mit 0.8.0 den neuen Druckdienst und hält dann an, bevor es Zertifikat oder Konfiguration ändert. Es nennt die Befehle zum Behalten (`cert --own`) und zum Ersetzen (`cert --stowly`); danach den Befehl aus der App noch einmal ausführen, mit einem neuen Code, falls er abgelaufen ist. Hat der Pi ein eigenes WLAN aus 0.7.x und kein Kabel, muss er zum ersten Koppeln noch wie bis 0.7.x ins Heim-WLAN (pi/README.md, „Neu koppeln“). Nach seinem Aktualisieren (Koppeln oder `install.sh --offline`) hat er im eigenen WLAN ab dem Neustart danach die Adresse aus dem Heim-WLAN statt 10.71.83.1; erst dann eine von Hand eingetragene Adresse 10.71.83.1 beim Drucker entfernen; SSH geht dann auch dort über die Heimnetz-Adresse. Hängt er beim Aktualisieren zugleich per Kabel im Heimnetz, bleibt es bei 10.71.83.1. Sonst nichts: Den neuen Druckdienst bekommt der Pi wie gewohnt beim nächsten Koppeln. Sicherungen aus 0.8.0 lassen sich nicht mehr in 0.7.x zurückspielen. Wer eine Version überspringt, braucht zusätzlich deren Schritte „Von Hand“ (Releases auf GitHub).

Funktionen abschalten, Ablaufdaten für andere Programme, Etiketten frei gestalten und das WLAN des Pi aus der App.

- **Funktionen:** Unter Einstellungen → Funktionen lassen sich „Was koche ich?“, „Vorschläge von Claude“, „Einkaufsliste“ und „Statistik“ für alle Geräte ausschalten. Ist die KI aus, sperrt sie auch der Server; der Schlüssel bleibt. Die Einkaufsliste ruht dann: Nichts wird gelöscht, Bring! bekommt nichts.
- **Zugänge für andere Programme:** Was abläuft und wo es liegt, lesen Homepage, Home Assistant, Node-RED und Skripte über `/api/read/v1/expiring`, Kalender als Abo (iCal). Jeder Zugang hat einen eigenen Schlüssel und darf nur lesen. Beispiele in docs/betrieb.md, Abschnitt 23.
- **Löschen ohne Nachfrage:** Ein Tipp, dann 8 Sekunden „Rückgängig“; schnell nacheinander Gelöschtes sammelt eine Meldung, deren „Rückgängig“ alles zurückholt. Bei mehreren Packungen fragt Stowly nur „Welche?“. Den Grund setzt Stowly selbst (abgelaufen: entsorgt, sonst verbraucht); ändern lässt er sich in der Lösch-Historie.
- **Kamera:** Am iPhone nimmt der Scanner immer die Hauptkamera, auch bei mehreren Linsen, und ersetzt eine früher gemerkte andere; auf Android bleibt eine gemerkte Rückkamera. Eine gemerkte Frontkamera ersetzt er überall, wo es eine andere gibt. „Kamera wechseln“ gilt bis zum Verlassen. Die Web-App am iPhone fragt einmal je Start nach der Kamera; das legt iOS fest, docs/betrieb.md nennt den Weg ohne Frage.
- **Etiketten:** Um 90° drehen, den QR-Code über, unter oder zwischen die Texte setzen, Schrift je Text und QR-Größe in Millimetern. Ohne neue Angaben bleibt jedes Etikett, wie es war. Gedrehte Etiketten druckt erst der neue Druckdienst; bis dahin warten sie, und die App sagt, dass neu koppeln ihn aktualisiert.
- **Eigenes Zertifikat am Pi:** Neu koppeln lässt es stehen, der Befehl `cert` zeigt und setzt es. Mit Schreibschutz hält das Koppeln an, statt nur in den Arbeitsspeicher zu schreiben. Die Druckerkarte nennt Zertifikat und Ablauf, und statt „antwortet nicht“ sagt sie, wenn dem Zertifikat nicht vertraut wird oder die http-Adresse aus HTTPS scheitert. Über einen Reverse Proxy prüft die Einrichtung, ob das Gerät der CA von Stowly vertraut, auch wenn er auf den HTTPS-Port von Stowly weiterleitet.
- **WLAN des Pi:** Heim-WLAN oder eigenes WLAN, umschaltbar aus der Druckerkarte, ohne Neustart und auch mit Schreibschutz dauerhaft. Im eigenen WLAN behält der Pi seine Adresse, damit das Zertifikat passt. Die Reichweite lässt sich in drei Stufen verringern.
- **Koppeln:** Das am USB erkannte Modell geht vor `--model`. Nennt die Adresse ein anderes Gerät, etwa `usb://04f9:2028` vom alten QL-570, bleibt sie, und der Pi sagt, was einzutragen ist.

## 0.7.1

Von Hand: Hängt am Pi ein QL-600 oder seit dem letzten Koppeln ein anderes Brother-Modell: erst Stowly auf 0.7.1 aktualisieren, dann den Drucker einschalten und den Pi neu koppeln (Drucker → „Raspberry Pi koppeln“, dann „Vorhandenen Drucker übernehmen“). Dabei holt der Pi den neuen Druckdienst vom laufenden Stowly. Sonst nichts. Wer von 0.6.x kommt, braucht zusätzlich die Schritte „Von Hand“ von 0.7.0 (Release 0.7.0 auf GitHub).

Brother QL-600 am Raspberry Pi.

- **QL-600:** Das Koppeln erkennt ihn am USB und trägt ihn als Modell ein. Bisher blieb das alte Modell stehen, und die Kopplung meldete nur eine unbekannte Produktnummer. Am Gerät ist der QL-600 noch nicht geprüft.
- **Hinweise beim Koppeln:** Bei einem Brother mit unbekannter Produktnummer nennt der Pi das Modell, mit dem der Druckdienst druckt, und wo man es ändert. Hängt kein Drucker am USB, nennt er das eingetragene Modell, und die App rät, den Drucker einzuschalten und noch einmal zu koppeln.

## 0.7.0

Von Hand, je nachdem, wie Stowly läuft:

- **Per Mausklick in DSM, ohne eigene Umgebungsvariablen:** vorher nichts. Danach in DSM unter Registrierung `latest` von `xbitwinsdkx/stowly` neu laden, bevor am Container etwas bearbeitet wird; sonst legt DSM ihn womöglich aus einem alten Image neu an. Dann den Updater erneuern: den neuen Befehl aus Einrichtung → Updates einmal ausführen (docs/betrieb.md, Abschnitt 19.3). Alte Zeilen unter „Umgebung“ dürfen bleiben.
- **Eigene Umgebungsvariablen:** Steht eine gestrichene noch am Container, startet 0.7.0 nicht und nennt sie samt Abhilfe. Per Knopf läuft dann 0.6.1 weiter; den Grund zeigt `update/log` im Datenordner. Deshalb vorher (in der App „Jetzt sichern“, in DSM `latest` neu laden; das Bearbeiten bringt womöglich 0.7.0, dann den Updater erneuern) die Zeile löschen, neu starten und den Wert eintragen, meist in der App unter Einstellungen:
  - `STOWLY_PUSH_CONTACT`: Einrichtung und Zugang.
  - `STOWLY_BACKUP_RECIPIENTS`: Sicherung.
  - `STOWLY_HA_URL`, `STOWLY_HA_TOKEN`, `STOWLY_HA_TODO_ENTITY`: Home Assistant und Bring!.
  - `STOWLY_HA_SUMMARY_TOKEN`: dort „Sensor-Token erzeugen“, den neuen Token in die `secrets.yaml` von Home Assistant, dann HA neu starten.
  - `STOWLY_ANTHROPIC_API_KEY`: KI-Vorschläge.
  - `STOWLY_UPDATE_REPO`: Aktualisierung, Schalter „Nach neuen Versionen suchen“.
  - `STOWLY_PASSWORD`: Das Passwort gilt weiter, wenn 0.3.0 oder neuer einmal damit lief. Vergessen: `python -m stowly --set-password` im Terminal des Containers.
  - Eigener Wert in `STOWLY_HOST`, `STOWLY_PORT` oder `STOWLY_HTTPS_PORT`: die Port-Zuordnung von Docker, etwa `9000:8010`; in `STOWLY_BACKUP_DIR`: den Ordner als `/backups` einbinden.
  - `STOWLY_BACKUP_TIME` darf bleiben; die Uhrzeit steht in der App, Vorgabe 03:30.
- **Docker Compose,** in dieser Reihenfolge (wer beim alten Skript bleibt: nur Schritt 1):
  1. Noch unter 0.6.1 die gestrichenen Zeilen aus der `.env` nehmen, wie eben. Die neue Datei liest keine `.env`: Was dort bliebe, fiele ohne Meldung aus, auch die Sicherung.
  2. Die neue `docker-compose.yml` mit dem alten Volume, sonst startet Stowly leer: unter `stowly-data` die Zeilen `external: true` und `name: stowly_stowly-data` (den Namen zeigt `docker volume ls`). Was weiter gelten soll, etwa `STOWLY_OFF_ENABLED=0`, kommt unter `environment`, der Ordner `./backups` als `- ./backups:/backups`.
  3. Ports: Bisher war nur `127.0.0.1:8010` offen, jetzt sind es 8010 und 8443 im Heimnetz. Liegt ein Reverse Proxy auf 8443, die Zeile ändern.
  4. Die Aufgabe löschen, die das Update-Skript jede Minute startete; mit der neuen Datei kann es nicht arbeiten.

  Mehr in docs/betrieb.md, Abschnitt 3.
- **Ohne Docker** läuft Stowly nur noch aus dem geklonten Repository.

Compose-Datei zum Kopieren, Einstellungen nur noch in der App.

- **Compose-Datei zum Kopieren:** `docker-compose.yml` startet das fertige Image `xbitwinsdkx/stowly:latest`, ohne Bau und ohne `.env`. Aktualisiert wird von Hand: „Jetzt sichern“, `docker compose pull`, `docker compose up -d`.
- **5 statt 29 Umgebungsvariablen:** `STOWLY_TIMEZONE`, `STOWLY_OFF_ENABLED`, `STOWLY_LOG_LEVEL`, `STOWLY_CSP`, `STOWLY_HA_CA`. Alles andere steht in der App und ist dort nicht mehr gesperrt. Andere Namen nennt der Start im Protokoll, nie mit dem Wert.
- **Image ohne `ENV`:** Ports und Ordner stehen im Code; in DSM zeigt ein neuer Container unter „Umgebung“ nur noch die Zeilen des Basis-Images.
- **Healthcheck:** Er fragt über die Netzadresse des Containers statt über 127.0.0.1.
- **Passwort vergessen:** `python -m stowly --set-password` setzt ein neues, ohne Neustart.
- **Updater-Befehl:** Er fragt Docker nach dem Image des laufenden Containers.
- **Image-Test:** Vor jedem Release prüft GitHub Actions das Image, auch beim Update von 0.6.1; erst dann wird es hochgeladen.
- **Entfällt:** das Update-Skript für Docker Compose, `.env.example` und `docker-compose.usb.yml` (Brother direkt am Server: selbst bauen, docs/betrieb.md, Abschnitt 12).

## 0.6.1

„Was koche ich?“ in der Hauptnavigation.

- **Navigation:** „Was koche ich?“ steht jetzt gleich hinter der Einkaufsliste, am PC in der Seitenleiste und am Handy oben im Menü. Unter „Weitere Bereiche“ fällt es dafür weg.

Von Hand: nichts.

## 0.6.0

Was koche ich? Rezeptideen aus dem Vorrat, zuerst mit dem, was bald abläuft.

- **Neue Seite „Was koche ich?“** unter „Weitere Bereiche“, dazu der Knopf „Was koche ich daraus?“ auf der Seite Warnungen.
  - Vorgewählt sind zwei bis drei Zutaten, die bald ablaufen, als kurze Suchbegriffe: „Spaghetti“ statt „Barilla Spaghetti n.5 500 g“.
  - Ein Tipp ändert einen Begriff; weitere Zutaten kommen aus dem Vorrat dazu.
- **Such-Links:** „Bei Cookidoo suchen“ und „Bei Chefkoch suchen“ öffnen die Suche mit diesen Zutaten, ohne Einrichtung und auch offline.
- **Vorschläge von Claude:** Mit einem eigenen API-Schlüssel von Anthropic schlägt Claude drei Gerichte vor, auf Wunsch etwa „vegetarisch, schnell, für 2“.
  - Jede Karte zeigt die Zeit, was aus dem Vorrat hineinkommt (mit MHD), was fehlt, die Zubereitung und Links zu Ähnlichem bei Cookidoo und Chefkoch.
  - „Fehlendes auf die Einkaufsliste“ übernimmt die fehlenden Zutaten, von dort auch nach Bring!.
- **Einstellungen → „KI-Vorschläge“:** den Schlüssel eintragen, prüfen (kostet nichts) und entfernen; das Modell wählen: Opus 5.5 (Vorgabe), Sonnet 5.5 oder Haiku 5.5. Der Schlüssel liegt nur auf dem Server und in keiner Sicherung. `STOWLY_ANTHROPIC_API_KEY` in der Umgebung geht vor.
- **Datenschutz und Kosten:**
  - An Anthropic geht nur auf Knopfdruck: Name, Marke, Größe und Anzahl je Produkt im Bestand (höchstens 300) mit den Tagen bis zum MHD, dazu der Wunsch und die gewählten Zutaten.
  - Nie dabei sind Zonen, Barcodes, Bilder, Geräte und die Einkaufsliste.
  - Die Kosten trägt das Konto des Schlüssels, grob 7 Cent je Anfrage mit Opus. Höchstens 20 Anfragen am Tag gehen für den Haushalt hinaus.
- **Updater für Docker Compose:** Die Zwischendatei, über die er die Version in die `.env` schreibt, ist jetzt nur für root lesbar und wird neu angelegt. Lässt sie sich nicht schreiben, bleibt die `.env` unberührt.

Von Hand: Für den Betrieb nichts. Für die Vorschläge von Claude einen API-Schlüssel auf console.anthropic.com anlegen, am besten einen eigenen für Stowly mit Ausgabenlimit, und unter Einstellungen → „KI-Vorschläge“ eintragen (docs/betrieb.md, Abschnitt 21). Die Such-Links brauchen keinen.

## 0.5.1

Update per Knopf robuster.

- **Kein Neuanlegen mitten im Update:** Einrichtung → Updates riet nach dem Neustart der neuen Version „Der Updater ist älter als Stowly: Befehl erneut ausführen“, auch während das Update noch lief. Der Befehl löscht aber den laufenden Updater, und das Update blieb bei „wird installiert“ stehen.
  - Jetzt steht dort, solange ein Update läuft: „Gerade läuft ein Update. Den Updater erst danach erneuern“. Den Befehl zeigt die App erst nach „Aktualisiert auf …“, ohne Neuladen.
  - Hängt ein Update über eine Stunde, erscheint der Befehl wieder, auch bei einem aktuellen Updater, mit dem Rat, zuerst ins Log zu sehen. Einstellungen → Aktualisierung sagt es dann ebenfalls. Gemessen wird mit der Uhr des NAS, nicht mit der des Handys.
  - Meldet sich der Updater mitten im Update gar nicht, warnt die App vor dem Befehl.
- **Updater übernimmt nach einer Minute:** Wird der Updater-Container gelöscht, während er ein Update abschließt, bringt sein Nachfolger es nach einer Minute zu Ende oder kehrt zur alten Version zurück. Bisher wartete er 30 Minuten. Die Minute braucht es, weil Docker einen schon angenommenen Aufruf, etwa das Anhalten, auch ohne den gelöschten Updater zu Ende führt. Stirbt der Updater schon beim Laden des Images, bleibt es bei 30 Minuten; die alte Version läuft dann unverändert weiter.
- **Wiederanlauf beim Anhalten:** Startet ein Updater neu oder wird er ersetzt, während Docker Stowly gerade anhält, wartet er, bis es steht, und startet es wieder. Bisher konnte Stowly danach aus bleiben, obwohl es hieß, es laufe weiter.
- **Zwei Updater gleichzeitig:** Wer ein abgebrochenes Update weiterführt, trägt sich ins Journal ein. Ein zweiter Updater hält sich dann heraus, statt dasselbe Update gleichzeitig weiterzuführen. Einem Updater, der noch läuft, nimmt keiner mehr die Sperre weg.
- **Ohne eigene Container-ID** verwirft ein Updater kein abgebrochenes Update mehr. Er lässt es liegen, bis ein Updater mit ID es zu Ende bringt.
- **Rückweg nach einem Absturz:** Brach der Weg zurück zur alten Version mittendrin ab, nachdem der neue Container schon gelöscht war, lief die alte Version danach auf der Datenbank der neuen; bei neuerem Schema startete sie gar nicht. Jetzt geht die Datenbank beim Wiederanlauf zurück, mit diesen Vorsichten:
  - kein zweites Mal, wenn die alte Version schon wieder läuft;
  - nie unter einem laufenden Stowly;
  - nicht, wenn die alte Version seit der Sicherung lief (etwa von Hand gestartet) und mit der jetzigen Datenbank läuft, denn dann hat sie womöglich neue Daten.

  Die ersetzte Datenbank hebt der Updater als `update/replaced-<zeit>.sqlite3` auf. Fehlt der alte Container, löscht er den neuen nicht mehr.

Von Hand: Nach dem Update auf 0.5.1 den Updater einmal erneuern, mit dem Befehl aus Einrichtung → Updates und auf demselben Weg wie beim Anlegen (docs/betrieb.md, Abschnitt 19.3). Erst dann übernimmt auch der Updater nach einer Minute.

## 0.5.0

Etiketten gestalten, Produktdaten neu abfragen und eine Druckerkarte, die sagt, was zu tun ist.

- **Etiketten gestalten:** Drucker → „Etiketten gestalten". Ein Papier für alle Drucker: Endlosrollen von 18 bis 62 mm, auf Wunsch quer bedruckt, und gestanzte Etiketten bis 62 mm Breite. Je für Packungs- und Zonen-Etiketten: Länge (bei Endlosrollen), QR-Code links oder rechts in drei Größen, welche Felder in welcher Reihenfolge und Größe, Datum lang oder kurz, ein eigener Text und die Trennlinie. Neue Felder: Zone, Marke und Größe einzeln, kurzes Datum. Die Vorschau zeigt das echte Etikett; „Probedruck" druckt eines zum Vergleich. Wer den Editor nie öffnet, bekommt die Etiketten wie bisher.
- **Produktdaten neu abfragen:** „Online abfragen" oben in „Produkt bearbeiten" fragt Open Food Facts jetzt, auch für einen Barcode, der früher unbekannt war. Name, Marke, Größe und Bild stehen nebeneinander; übernommen wird nur, was angehakt ist, und gespeichert erst mit „Speichern".
- **Druckerkarte:** Grün nur noch, wenn Druckdienst und Drucker bereit sind. Antwortet der Pi, der Drucker aber nicht, steht gelb, was zu tun ist (Drucker einschalten, USB-Kabel prüfen). Nach „Verbindung prüfen" steht die eingelegte Rolle in der Karte. Beim Koppeln eines Pi gilt dasselbe.
- **Druckdienst 0.5.0:** druckt jedes Papier des Katalogs, auch gestanzt, und vergleicht vor jedem Druck die eingelegte Rolle mit dem Etikett. Passt sie nicht, druckt er nichts und sagt, welche Rolle fehlt.

Von Hand: Für ein anderes Papier als die 62-mm-Endlosrolle braucht der Pi den neuen Druckdienst. Dafür den Pi einmal neu koppeln: Drucker → „Raspberry Pi koppeln" → „Vorhandenen Drucker übernehmen"; Token und Drucker bleiben. Bis dahin bleiben solche Etiketten ausstehend, statt falsch gedruckt zu werden. Mit der 62-mm-Rolle und bis 62 mm Länge druckt auch der alte Druckdienst die neuen Etiketten.

## 0.4.0

Der Einrichtungsassistent, Stufe B: Sicherung und Home Assistant geführt in der App, ohne Neustart. Die Umgebung geht weiter vor.

- **Sicherung in der App:** Den Schlüssel erzeugt der Browser; nur der öffentliche geht an Stowly, den geheimen hebt man an zwei Orten auf. Ihn prüfen, Uhrzeit und Schalter einstellen, einen Schlüssel hinzufügen nur mit dem Haushalts-Passwort. Die Sicherungen gehen nach `/backups`, wenn dort ein eigener, beschreibbarer Ordner eingebunden ist, sonst in den Datenordner, mit Hinweis. „Jetzt sichern" und die Sicherungen im Ordner zum Herunterladen, verschlüsselt.
- **Zurückspielen in der App:** in den Einstellungen mit Passwort und Rückfrage. Geräte, Passwort, Push und Einstellungen bleiben; Stowly startet neu, alle Geräte laden neu, und sieben Tage lang geht „Rückgängig". Beim ersten Start steht „Aus einer Sicherung wiederherstellen" neben dem Passwort, für einen Umzug oder ein neues NAS.
- **Home Assistant in der App:** Adresse und Token eintragen, „Verbindung prüfen" zeigt die Listen von HA, dazu „Sensor-Token erzeugen" mit fertigem YAML zum Kopieren. Die Tokens liegen außerhalb der Datenbank und jeder Sicherung.
- **Listenwechsel sicher:** Ein Wechsel der Liste in HA hakt nichts mehr ab. Die Einträge bleiben in der alten Liste stehen und gehen neu in die neue.
- **Assistent:** neue Schritte „Sicherung" und „Home Assistant". Wer die Einrichtung schon abgeschlossen hat, findet sie unter Einstellungen → „Einrichtung und Zugang" zum Nachholen.
- **Sicherheit:** Produktbilder nur noch als JPEG, PNG oder WebP; die Grenze für Anfragen gilt auch ohne `Content-Length`.

Von Hand: Die unverschlüsselte Sicherung zum Herunterladen gibt es nicht mehr; herunterladen lassen sich nur noch die verschlüsselten aus dem Ordner. Wer `STOWLY_BACKUP_*` oder `STOWLY_HA_*` in der `.env` hat, behält das; die App zeigt es an und sperrt es. `STOWLY_BACKUP_DIR=/backups` und `STOWLY_BACKUP_TIME=03:30` aus der früheren `.env.example` dürfen raus: Dann wählt Stowly den Ordner selbst, und die Uhrzeit lässt sich in der App einstellen (docs/betrieb.md, Abschnitt 8.5).

## 0.3.1

- **Raspberry Pi koppeln hinter Docker auf DSM:** Das Koppeln scheiterte mit „Stowly sieht den Pi unter einer anderen Adresse (172.19.0.1) …", denn Docker auf DSM stellt jede Anfrage mit der Adresse seines eigenen Netzes zu. Jetzt prüft Stowly bei jeder Kopplung die gemeldete Adresse selbst nach: Der Pi weist sich dort während des Koppelns auf Port 8080 für genau diesen Antrag aus; sein Druckdienst ruht dafür einige Sekunden. Ein Zertifikat gibt es nur für eine Adresse, unter der wirklich dieser Pi antwortet. Ein Kopplungscode verlängert sich nur noch beim ersten Melden des Pi.
- **Updater-Container bei Vorabversionen:** Der Befehl aus dem Assistenten nannte bei einer Vorabversion ein Image, das es noch nicht gab (`:0.3.0` statt `:0.3.0-rc.4`), und der Updater-Container startete nicht. Das Image kennt jetzt sein Tag (`STOWLY_IMAGE_TAG`).

## 0.3.0

Der Einrichtungsassistent, Stufe A: Container per Mausklick anlegen, alles Weitere geführt in der App.

- **Erstes Passwort in der App:** Gibt es noch kein Passwort, zeigt Stowly „Willkommen bei Stowly", und wer die Seite zuerst öffnet, legt es fest. `STOWLY_PASSWORD` geht weiter vor. Ändern geht unter Einstellungen → „Einrichtung und Zugang".
- **HTTPS durch Stowly selbst:** eigene Zertifizierungsstelle, Zertifikat für die Adresse des NAS, ein zweiter Listener auf Port 8443. Ein Reverse Proxy ist nicht mehr nötig. Der Assistent führt auf jedem Gerät durch das Vertrauen.
- **Raspberry Pi mit einem Befehl koppeln:** Der Pi lädt alles von Stowly, bekommt sein Zertifikat, und der Drucker erscheint von selbst.
- **Einstellungen in der App:** Push-Kontakt und der Schalter „Nach Updates suchen". Die Umgebung geht weiter vor.
- **Updater-Container:** Updates per Knopf auch für einen Container, der per Mausklick in DSM entstand.
- **Docker Hub:** Das Image erscheint zusätzlich auf Docker Hub; DSM findet es dort über die Suche.
- **Sicherheit:** Der Updater folgt in `/data/update` keinen symbolischen Links mehr.
- **Druckdienst:** meldet jetzt die Version des Releases (bisher immer 0.1.0). `install.sh` installiert nur noch fehlende Pakete; neu ist `install.sh --pair`.

Von Hand, für Installationen mit Docker Compose: den Ordner `updater/` neu auf den Rechner kopieren. Wer HTTPS durch Stowly will: `docker-compose.override.yml` mit Port 8443 und `STOWLY_PUBLISH=8010` (docs/betrieb.md, Abschnitt 20.2).

## 0.2.1

Probe des Updates per Knopf in der App. Stowly selbst ändert sich nicht.

## 0.2.0

Die erste Version auf GitHub.

- **Stufe 2:**
  - Mindestbestand und Einkaufsliste mit automatischen Einträgen, die Einkaufsliste in Bring! über Home Assistant.
  - Sensor und Liste aller Waren für Home Assistant.
  - Benachrichtigungen per Web-Push, FIFO-Hinweis beim Scannen, Statistik.
  - Automatische, verschlüsselte Sicherungen.
- **Updates über GitHub:** Der Server meldet neue Versionen, und die App installiert sie per Knopf. Das erledigt der Updater auf dem Rechner, mit Sicherung vorher und Rückkehr zur alten Version, falls die neue nicht startet.
- **Fertiges Image:** `ghcr.io/<konto>/stowly`, ohne die Brother-Bibliothek. Einen Brother-Drucker direkt am Server gibt es nur mit einem selbst gebauten Image; über den Raspberry Pi geht alles wie bisher.
- **Synology DSM:** Der Betrieb ist in `docs/betrieb.md` beschrieben.

Von Hand, einmal: `docker-compose.yml` und den Ordner `updater/` auf den Rechner kopieren. In der `.env` `STOWLY_IMAGE`, `STOWLY_VERSION` und `STOWLY_UPDATE_REPO` setzen. Dann die Aufgabe für den Updater anlegen (docs/betrieb.md, Abschnitt 9).
