# Stowly – Plan: Wunschliste und eigenes Zertifikat am Pi (0.8.0)

## Kontext

Zwei Anstöße kamen am 13.12.2026:

1. **Auswertung aus einer zweiten Installation.** Dort läuft Stowly hinter einem eigenen Reverse Proxy mit eigener CA, dazu ein Pi Zero W mit QL-600 und 29-mm-Rolle.
   - Mit 0.7.1 erkennt das Koppeln den QL-600, gedruckt hat er trotzdem nicht.
   - Ursache: Die Geräte vertrauten der CA von Stowly nicht, und die http-Adresse scheitert aus der HTTPS-App (Mixed Content).
   - Behoben hast du es mit einem Zertifikat aus deiner CA in `tls/pi.crt`. Neu koppeln überschreibt es aber, und eine zweite Kopplung löscht auch die einzige Sicherung.
2. **Deine Änderungswunschliste** mit zehn Punkten.

Dazu liegen die Korrekturen am Koppeln fertig und geprüft im Arbeitsbaum (geplant als 0.7.2). Du willst alles zusammen veröffentlichen, also als **0.8.0**. Bis dahin geht nichts nach GitHub.

**Wie der Plan entstand:** Zum Zertifikat haben drei Prüfer deine Auswertung am Code nachgeprüft. Drei Entwürfe wurden von zwei Gutachtern bewertet, einer mit Blick auf Sicherheit, einer auf deinen Aufwand. Die Wunschliste haben acht Leser am Code eingeordnet, je einer pro Bereich, mit Recherche zu iOS, Browsern und dem Pi.

## Von dir entschieden

- Alles in einer Version: 0.8.0.
- Abschaltbar werden „Was koche ich?“, „KI-Vorschläge“, „Einkaufsliste“ und „Statistik“, jeweils für alle Geräte.
- Die Ablauf-API bedient Homepage (gethomepage.dev), Home Assistant, Kalender-Abos (iCal) sowie Skripte und Node-RED.
- Die Kamera-Frage kommt in der Web-App einmal je App-Start. Das legt iOS fest; der Code ändert sich dafür nicht, nur Anleitung und Hinweistext.
- Auf dem Etikett darf der QR-Code auch zwischen den Texten stehen.
- Ein WLAN-Wechsel aus Stowly gilt auch mit Schreibschutz über Strom aus und an.
- Signalstärke: drei Stufen zum Verringern und eine Anleitung für mehr Reichweite.

## Mit der Freigabe entschieden

Diese Punkte waren offen. Mit der Freigabe am 13.12.2026 gilt jeweils die Empfehlung.

1. **Eigenes Zertifikat: eine Regel am Pi statt einer Einstellung in der App.** Empfehlung: die Regel.
   - Zeigt `[https]` in der Konfiguration des Pi auf Dateien außerhalb von `tls/`, lässt neu koppeln sie stehen. Ein Befehl am Pi legt dein Zertifikat mit den richtigen Rechten dorthin.
   - Die Druckerkarte zeigt, welches Zertifikat gilt und bis wann.
   - Gegen eine Einstellung „Stowly-CA / extern“ spricht: Was gilt, steht ohnehin am Pi. Eine Einstellung wäre eine zweite Wahrheit, die erst beim nächsten Koppeln wirkt.
2. **Gleiche Adresse im eigenen WLAN: automatisch und in einem kleinen Netz.** Empfehlung: automatisch.
   - Der Pi nimmt im eigenen WLAN die Adresse, für die sein Zertifikat gilt, also die aus dem Heim-WLAN. Eine neue Einstellung gibt es nicht.
   - Das WLAN des Pi bekommt nur ein kleines Netz um diese Adresse (/28) statt des ganzen Heimnetzes. So stört ein VPN ins Heimnetz auf dem Handy nicht.
   - Die Alternative wäre `--address` von Hand bei jedem Einrichten.
3. **Schrift- und QR-Größe in Millimetern statt drei Stufen.** Empfehlung: Millimeter.
   - Die drei Stufen „klein | mittel | groß“ gibt es schon, aber ohne sichtbare Beschriftung. In der Vorschau sehen „mittel“ und „groß“ beim Namen oft gleich aus.
   - Auf der 29-mm-Rolle passen heute nur zwei der drei QR-Größen, mit Schritten wären es fünf.
   - Die Alternative wäre, die drei Stufen nur zu beschriften.
4. **Einkaufsliste aus heißt: Sie ruht, nichts wird gelöscht.** Empfehlung: ruhen.
   - Die App blendet sie überall aus, und Bring! bekommt nichts mehr. Der Server führt die Einträge zum Mindestbestand still weiter.
   - Wer sie wieder einschaltet, sieht die aktuelle Liste, und Bring! gleicht weiter ab.

## Teil 1 – Eigenes Zertifikat am Pi

**Ziel:**
- Neu koppeln lässt ein eigenes Zertifikat stehen und ersetzt nie still eines, das nicht von Stowly stammt.
- Pi und App sagen, welches Zertifikat gilt, bis wann, und warum HTTPS nicht geht.

**Am Pi** (`print/stowly_print`, `pi/`):
- **Pfad-Regel:** `build_config` (`pairing.py:875-884`) setzt `[https]` heute fest auf `tls/pi.crt` und `tls/pi.key`.
  - Künftig gilt: Zeigen `certificate` und `key` beide auf Dateien außerhalb von `tls/`, bleiben sie. `host` und `port` setzt es wie bisher.
  - Verglichen wird der Pfadtext, nach `normpath` und ohne Verweisen zu folgen; zwei führende Schrägstriche zählen wie einer. Steht nur einer der beiden außerhalb, stellt das Koppeln beide auf `tls/` und sagt das.
  - `tls/` gehört allein dem Koppeln. Das neue Zertifikat von Stowly legt es auch dann dorthin, als Rückweg.
- **Sicherheitsnetz vor dem Einlösen des Codes:** Nutzt `[https]` `tls/pi.crt`, die Datei stammt aber nicht vom letzten Koppeln, hält `pair` an. Es schreibt nichts, und der Code bleibt gültig.
  - Erkannt wird das an der SHA-256 der Datei. `pairing.json` hält sie künftig fest.
  - Bei einer `pairing.json` aus 0.7.x zählt der Ablauf, den sie nennt. Ohne `pairing.json` gilt eine vorhandene Datei als fremd.
  - Eine Prüfung der Kette gegen `tls/ca.crt` entscheidet nicht: Wer `ca.crt` mit ersetzt hat, verlöre sonst sein Zertifikat still.
  - Die Meldung nennt Aussteller und Ablauf und zwei Befehle: „behalten“ (`cert --own` mit den Dateien aus `tls/`) und „ersetzen“ (`cert --stowly`). Danach führst du denselben Befehl aus der App noch einmal aus.
- **Neuer Befehl `cert`**, wie `selftest` aufgerufen (`sudo /opt/stowly-print/venv/bin/python -P -m stowly_print cert …`):
  - `cert` allein zeigt das geltende Zertifikat: Herkunft, Aussteller, Ablauf, Namen und die Adressen der App, die es deckt.
  - `cert --own CRT KEY` prüft beides und legt es nach `/etc/stowly-print/eigen`. Der Schlüssel bekommt 0600 und gehört `stowly-print`. Dann stellt der Befehl `[https]` um und startet den Dienst neu.
    - Geprüft wird: der Dienst kann beides lesen, auch wegen `ProtectHome` und `PrivateTmp`; der Schlüssel passt und hat kein Kennwort; das Zertifikat gilt noch und erlaubt `serverAuth`; es deckt mindestens eine Adresse der App.
  - `cert --stowly` stellt zurück auf `tls/`. Ein fremdes `tls/pi.crt` legt es vorher als datierte Kopie ab.
  - Bei eingeschaltetem Schreibschutz verweigern `cert` und `pair` die Änderung, bevor sie etwas tun. Die Erkennung gibt es schon (`health.py:96-114`). Heute schreibt `pair` dann in den RAM, und nach dem Neustart gilt wieder das alte.
- **Sicherungen:** `keep_backup` (`pairing.py:1373-1383`) hält nur eine Generation. Eine `.bak` mit fremdem Inhalt wird künftig nie überschrieben, stattdessen entsteht eine datierte Kopie.
- **Kein Kennwortdialog, klare Gründe:** Jedes Laden eines Schlüssels nutzt einen Rückruf, der sofort abbricht. Das gilt für den Start (`_usable_tls`, `__main__.py:94-107`), für `pair`, `selftest` und `cert`.
  - Bei einem Schlüssel ohne Kennwort wird der Rückruf nie gerufen. Ohne ihn fragt OpenSSL im SSH-Terminal und hielte den Lauf an.
  - Statt „[SSL] PEM lib“ steht der Grund im Klartext, etwa „Schlüssel ist mit Kennwort geschützt“, „Schlüssel passt nicht zum Zertifikat“ oder „für stowly-print nicht lesbar“.
  - Das Startlog nennt Herkunft und Ablauf und warnt 60 Tage vorher.
- **Selbsttest:**
  - Mit eigenem Zertifikat prüft er nicht gegen die CA von Stowly und verlangt nicht die Adresse 10.71.83.1 (`pairing.py:1523-1543`).
  - Er vergleicht das ausgelieferte Zertifikat mit der Datei und prüft, welche Adressen der App es deckt; `pairing.json` hält dafür künftig `urls` fest. Dazu kommt der Ablauf.
  - FEHLER meldet er nur, wenn keine Adresse gedeckt ist, das Zertifikat abgelaufen ist oder HTTPS nicht antwortet. Einzelne ungedeckte Adressen und ein naher Ablauf sind nur Hinweise.
  - `VERIFY_X509_STRICT` schaltet er ausdrücklich ab. Python 3.13 auf dem Pi setzt ihn, und dann scheiterte die Prüfung an einem Zertifikat ohne Authority Key Identifier.
  - Er sagt dazu, dass er nicht prüft, ob deine Geräte der CA trauen.
- **Rolle im Selbsttest:** Eine neue Zeile nennt die eingelegte und die eingetragene Rolle und erklärt, dass `media` nur für Etiketten ohne eigenes Papier gilt.
  - Scheitert das eingebaute Testetikett am Rendern, ist das künftig eine Auskunft statt FEHLER.
  - Heute scheitert der Selbsttest mit `media = "29"`: Die Vorlage des Testetiketts passt nicht auf 29 mm.

**Vertrag (0.8.0):**
- `/v1/health` bekommt oben ein optionales Feld `certificate` mit Herkunft (`stowly` oder `own`), Aussteller und Ablauf. Es dient nur der Anzeige; Adressen oder Vertrauen leitet nichts daraus ab.
- Das Feld steht nicht unter `host`: Die App reicht `host` ungeprüft an `printer.report` weiter (`engine.ts:823`), und ein älterer Server lehnt unbekannte Felder ab.

**In der App:**
- Die Druckerkarte zeigt „eigenes Zertifikat (Aussteller …) bis …“ oder „Zertifikat von Stowly bis …“.
  - Die Warnung vor dem Ablauf nimmt das gemeldete Datum, sonst das aus der Kopplung.
  - Ihr Text (`features/printers/index.tsx:253`) verspricht „Neu koppeln stellt ein neues Zertifikat aus“ nur noch für das von Stowly.
- **Zwei neue Gründe statt „antwortet auf keiner Adresse“:**
  - `certificate`: Eine https-Adresse mit IP scheitert sofort, auch ohne CORS. Text: „Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.“
  - `mixed_content`: Die App läuft über HTTPS, eine http-Adresse scheitert sofort, und der Browser kennt keine Erlaubnis fürs lokale Netz.
  - Den TLS-Fehler selbst nennt kein Browser. Die Texte bleiben deshalb vorsichtig, und der Rat nennt eine Probe im Browser.
  - Gebaut wird das in `core/print/connect.ts:184-203`, `texts.ts`, `features/printers/model.ts`, `PrinterCard.tsx` und der Attrappe.
- Der Rat sagt „CA von Stowly“ statt „Zertifikat des Pi“ (`model.ts:134-136`). Neben dem Hinweis stehen der Download der CA und „Über die Seite des Druckers drucken“.
- **Einrichtung** (`features/setup/SecureStep.tsx:89-93`): Kommt die Seite über einen fremden HTTPS-Weg, etwa deinen Reverse Proxy, verspricht sie nicht mehr „Direktdruck geht“.
  - Sie sagt, dass ein gekoppelter Pi ein Zertifikat der CA von Stowly bekommt, und prüft mit `reachesSecurely`, ob dieses Gerät ihr traut. Ein Fehlschlag heißt nur „nicht bestätigt“.
  - Könnte die Prüfung die Nachfrage des Browsers nach dem lokalen Netzwerk auslösen (`setup.secureCheckMayPrompt`), steht dort „Nicht geprüft …“ mit „Prüfen“. Geprüft wird dann erst auf diesen Tipp, mit bis zu 15 s Zeit für die Antwort wie beim Direktdruck.
- **Kopplungsdialog** (`PairPi.tsx:154`): nennt „64-bit“, beim Pi Zero W aber „32-bit“.

**Doku:**
- In `pi/README.md`:
  - ein Abschnitt „Wer wem vertrauen muss“: Nur Geräte, die direkt drucken, brauchen die CA hinter dem Zertifikat des Pi. Ein Reverse Proxy davor ändert daran nichts. Dazu Mixed Content, mit der Ausnahme Chrome ab 142;
  - ein Abschnitt „Eigenes Zertifikat“: am besten mit `make-cert.sh csr` auf dem Pi, damit der Schlüssel ihn nie verlässt. Den CA-Schlüssel nie auf den Pi legen, die Kette in die Datei schreiben;
  - Zeilen in der Fehlersuche;
  - der Stand: Pi Zero W und QL-600 gemeldet.
- `docs/betrieb.md` 20 bekommt denselben Satz.
- Im CHANGELOG unter „Von Hand“: Liegt dein Zertifikat in `tls/`, hält das erste Koppeln mit 0.8.0 an und nennt `cert --own`.

**Nicht enthalten:** Schlüssel oder Zertifikate über Stowly hochladen, eine Zwischen-CA in Stowly und Anträge, die Stowly zum Signieren an deine CA weiterreicht. Die Gutachter verwerfen das aus Sicherheitsgründen oder wegen des Aufwands.

## Teil 2 – Kamera (Wünsche 1 und 2)

**Heute:**
- Ohne gemerkte Kamera fordert der Scanner „irgendeine Rückkamera“ an. WebKit nimmt dann die erste in der Reihenfolge Triple, Dual Wide, Ultra Wide, Dual, Hauptkamera, Tele. Auf Pro-iPhones ist das die Triple-Kamera, die selbst die Linse wechselt (WebKit-Fehler 262416).
- Danach prüft der Scanner bis zu 4 weitere Kameras nach ihren Fähigkeiten (`core/scanner/camera.ts:192-304`). Hauptkamera und Dual-Kamera sehen dabei gleich aus, und bei Gleichstand gewinnt die zuerst gelistete Dual-Kamera. Deshalb nimmt ein Pro-iPhone heute die „Rückseitige Dual-Kamera“.
- Die gefundene Kamera merkt sich das Gerät für immer (`prefs.scan_camera_id`), auch eine über „Kamera wechseln“ gewählte (`scanner.ts:375-394`).

**Wunsch 1: immer die Hauptkamera**
- Der Scanner erkennt die Hauptkamera am Namen:
  - an festen Namen wie „Back Camera“ und „Rückkamera“, ergänzt um die echten Namen aus `/scan?diagnose` unter iOS 27;
  - sonst am eindeutig kürzesten Namen unter den Rückkameras. Nur die Hauptkamera hat keinen Zusatz wie Dual, Ultra oder Tele.
- **Start:** Er öffnet die gemerkte Kamera und prüft sie am Namen der Spur (`track.label`). Ist es nicht die Hauptkamera oder ist keine gemerkt, liest er die Liste, öffnet die Hauptkamera und merkt sie (`openPreferred`, `scanner.ts:627-654`).
- Liefert der Browser keine brauchbaren Namen, wie oft bei Android, bleibt die Wahl nach Fähigkeiten. Dabei kommen Rückkameras zuerst, und bei Gleichstand gewinnt der kürzere Name.
- „Kamera wechseln“ gilt nur, bis man den Scanner verlässt.
- Der Start mit 2× Zoom bleibt: Zoom statt Tele- oder Makrolinse.
- Eine falsch gemerkte Kamera aus einer älteren Version ersetzt die neue Version beim ersten Start von selbst.

**Wunsch 2: Kamera-Frage**
- Die Web-App vom Home-Bildschirm fragt einmal je App-Start. iOS merkt sich die Erlaubnis dort nur, solange die App läuft, und bietet kein dauerhaftes „Erlauben“ (WebKit-Fehler 327237, offen, iOS 26 und 27). Im Code ist das nicht lösbar.
- `docs/betrieb.md` (Abschnitt 7, iPhone) beschreibt:
  - die eine Frage je App-Start;
  - den Weg ganz ohne Frage: Stowly in Safari öffnen, oder beim Hinzufügen zum Home-Bildschirm „Als Web-App öffnen“ ausschalten. Dann in den Website-Einstellungen die Kamera auf „Erlauben“ stellen;
  - die Folgen dieses Wegs: keine Push-Nachrichten, eine eigene Anmeldung, und Safari löscht die lokale Kopie nach sieben Tagen ohne Besuch.
- Der Text bei verweigerter Kamera (`features/scan/texts.ts:25-29`) passt künftig zur iPhone-App: erneut versuchen und „Erlauben“ tippen; hilft das nicht, Stowly ganz schließen und neu öffnen.
- `docs/recherche.md` ersetzt den offenen Punkt durch den Befund samt Quellen.

**Tests:**
- Namensregeln.
- Ein Gerät mit den Kameras in WebKit-Reihenfolge und mit Dual-Kamera.
- Alle Blickrichtungen „unknown“.
- Eine gemerkte Ultraweitwinkel- oder Dual-Kamera wird ersetzt.
- Das Umschalten wird nicht gemerkt.

## Teil 3 – Etiketten (Wunsch 3)

**Heute:**
- Der Editor bietet ein festes Layout, das der Server erzeugt (`server/stowly/labels.py`). Der QR-Code steht als Quadrat links oder rechts, die Felder untereinander daneben (`LabelLayout`, `contract/api.py:1251-1320`).
- Schrift je Feld und QR-Größe gibt es in drei Stufen, sichtbar nur als „klein | mittel | groß“ ohne Beschriftung (`features/labels/index.tsx:87-90, 437-442`).
- Gedreht wird automatisch, genau dann, wenn das Etikett länger ist, als die Rolle breit ist. Jeder Druckdienst ab 0.5 lehnt im Format 2 eine andere Drehung ab (`print/stowly_print/render.py:637-650`).
- Auf der 29-mm-Rolle lehnt der Server das vorgegebene Packungs-Etikett bei 29 und 40 mm Länge ab; bei 50 mm geht es nur mit kleinem QR-Code.

**Künftig:**
1. **Um 90° drehen:** ein Schalter unter der Länge, je Etikettenart.
   - Auf der 29-mm-Rolle bei 50 mm Länge ergibt das ein Hochformat von 25,9 × 50 mm.
   - Vertrag: `LabelLayout.turned` (Vorgabe aus).
   - Gedrehte Etiketten werden **Format 3**: Format 2 mit frei wählbarer Drehung. Alles Ungedrehte bleibt Format 1 oder 2.
   - Am Pi: `render.py` (`_paper`) erlaubt die freie Drehung nur im Format 3, und `TEMPLATE_SCHEMAS` wird `(1, 2, 3)` (`model.py:23-26`).
2. **QR-Code: links, rechts oder übereinander.** Bei „übereinander“ ist der QR-Code eine Zeile in der Feldliste und wandert mit den Pfeilen: ganz oben, ganz unten oder zwischen die Texte.
   - Vertrag: `LabelQrSide` bekommt `stacked`. Dazu kommt `LabelQr.split`: so viele Felder stehen über dem QR-Code.
   - Schaltet man ein Feld darüber ab, zieht die App `split` mit. Der Server begrenzt den Wert auf die Zahl der Felder.
3. **Schrift je Text in Millimetern:** je Feld ein Regler „Schrift 4,2 mm“, von 2,0 bis 12,0 mm in Schritten von 0,2 mm.
   - Vertrag: `LabelField.size_mm`.
   - Wird es eng, verkleinert der Generator wie bis heute; die Untergrenze leitet er selbst ab. Packungs-ID und Daten werden nie gekürzt, das prüft der Server beim Speichern.
4. **QR-Größe als Kante in mm:** ein Regler, intern in ganzen Punkten je Modul, ab 6 aufwärts.
   - Beispiel Packung auf 62 mm bei 29 mm Länge: 10,7 / 12,4 / 14,2 / 16,0 / 17,8 / 19,6 / 21,3 mm.
   - Vertrag: `LabelQr.module_px`.
   - Kleiner als heute geht absichtlich nicht, weil die Hauptkamera aus der Nähe nicht scharf stellt.
5. Die Regler sind sichtbar beschriftet („Schrift“, „Lage“, „Größe“). Die Vorschau zeigt eine echte Packung aus dem Bestand statt des Beispiels mit überlangem Namen.

**Ältere Geräte:**
- Alle neuen Angaben sind freiwillig. Ohne sie entsteht genau die heutige Vorlage mit gleichem `hash`; das sichert vorab ein Goldentest. Sonst bekämen alle Geräte neue Vorlagen.
- „Übereinander“ und die Größen in mm druckt jeder Pi ab 0.5. Nur gedrehte Etiketten brauchen den neuen Druckdienst.
- Die App sieht das an `template_schemas`. Bis zum neuen Druckdienst bleiben gedrehte Etiketten mit dem Grund `outdated` ausstehend („Der Druckdienst 0.7.1 kann noch keine gedrehten Etiketten. Neu koppeln aktualisiert ihn.“) und werden nie falsch gedruckt.
  - Die Mindestversion je Format kennt `features/printers/verdict.ts:183-208`, und `features/labels/model.ts:151-162` bestimmt das Format.
  - Der Editor warnt je Pi, etwa: „Der Druckdienst 0.7.1 kann noch keine gedrehten Etiketten. Neu koppeln aktualisiert ihn.“
- Eine ältere App im Cache behält unbekannte Angaben beim Speichern, kann sie aber nicht einstellen.

**Dateien:**
- `server/stowly/labels.py`: Zweig „übereinander“ mit zwei Bändern; Drehung in `area_of`.
- `features/labels/*`, `mock/labels.ts`, `core/print/texts.ts` (Text zu `outdated`).
- `docs/etiketten.md` 3.1 bis 3.4.

## Teil 4 – WLAN des Pi (Wünsche 4, 5 und 8)

**Heute:**
- Das eigene WLAN des Pi stellen hostapd und dnsmasq bereit (`pi/access-point.sh`), fest unter 10.71.83.1/24. Es gilt erst nach einem Neustart.
- Zurück ins Heim-WLAN geht es nur per SSH: `--remove` und Neustart.
- Die App kennt den Pi nur unter den Adressen der Kopplung: Heimnetz-IP, `.local` und http. Im eigenen WLAN erreicht sie ihn deshalb nur über `.local`, und ein eigenes Zertifikat passt dort zu keiner Adresse.
- Der Druckdienst läuft ohne Rechte (`NoNewPrivileges`, `ProtectSystem=strict`), und es gibt bewusst keine sudo-Regel.
- Am Gerät noch nicht geprüft sind das eigene WLAN, HTTPS vom Handy, der Schreibschutz und der Pi Zero (Prüfliste R, S und U).

**Wunsch 8: gleiche Adresse im eigenen WLAN**
- **Adresse:** `access-point.sh` wählt sie selbst. Es nimmt die private IPv4 aus dem Zertifikat, das der Druckdienst benutzt (`[https] certificate`), außer 10.71.83.1.
  - Stehen mehrere darin, nimmt es die, die `wlan0` gerade hat.
  - Nach dem Koppeln ist das die Heimnetz-Adresse, die Stowly geprüft und in die App geschrieben hat. Bei einem eigenen Zertifikat ist es dessen WLAN-IP.
- **Netz:** ein kleines Netz um diese Adresse (/28, bei Randlage größer).
  - Die Handys bekommen per DHCP Adressen daraus, nie die des Pi. Heute kann der Bereich sie enthalten.
  - Der Pi bleibt Router ohne DNS und ohne Weiterleitung.
- **Rückfall:** Ohne Zertifikat oder mit einem nur für 10.71.83.1 bleibt es bei 10.71.83.1/24. `--address` geht weiter vor.
- **Schutz fürs Heimnetz:** dnsmasq darf nie im Heim-WLAN laufen, sonst verteilte es dort Adressen. Es bindet sich an `wlan0`, hängt an hostapd (`BindsTo`) und startet nur im Modus „eigenes WLAN“.
  - Hat eine zweite Schnittstelle (eth0) eine Adresse im selben Netz, bricht das Skript mit Rat ab.
- **Code:** Die Rechnung steckt in einer getesteten Funktion `print/stowly_print/access_point.py`, nur mit der Standardbibliothek.
  - `access-point.sh` ruft Python künftig mit `-P` auf. Heute fehlt das, obwohl das Skript als root läuft. Der Test in `test_pi_bundle.py` prüft es mit.
- 10.71.83.1 bleibt im Zertifikat von Stowly, für eingerichtete Pi.
- Die Anleitung rät, dem Pi im Router eine feste Adresse zu geben (FRITZ!Box: „IPv4-Adresse dauerhaft zuweisen“).

**Wunsch 4: umschalten aus Stowly**
- **In der App:**
  - Die Druckerkarte zeigt „WLAN: Heim-WLAN“ oder „WLAN: eigenes WLAN „Stowly-Keller““.
  - Der Knopf „WLAN des Pi …“ bietet beide Wege an, jeweils mit einem Satz, was danach gilt. Beispiel: „Danach erreichst du den Pi nur im WLAN „Stowly-Keller“. Das Passwort steht auf dem QR-Code vom Einrichten.“
  - Den Knopf gibt es nur, wenn die App den Pi gerade erreicht und das eigene WLAN eingerichtet ist. Eingerichtet wird es wie heute einmal mit `access-point.sh`.
- **Auslöser ohne Rechte:** Der Druckdienst schreibt nur einen Auftrag aus einer Zeile nach `/run/stowly-print/`, das mit dem Neustart verfällt.
  - Eine systemd-Pfad-Unit startet daraufhin den Helfer `pi/network.sh` als root. Es braucht weder sudo noch polkit, und die Härtung bleibt.
  - Der Helfer prüft den Auftrag streng: fester Wortschatz, nur eine gewöhnliche Datei, höchstens 64 Byte. Er löscht ihn sofort und wartet 3 s, damit die Antwort noch an die App geht.
- **Wechsel ohne Neustart:**
  - Ins eigene WLAN: NetworkManager gibt `wlan0` frei, dann kommen Adresse, hostapd und dnsmasq.
  - Ins Heim-WLAN: in umgekehrter Reihenfolge; danach übernimmt NetworkManager wieder.
- **Selbstprüfung mit Rückfall:**
  - Das eigene WLAN muss binnen 60 s laufen, das Heim-WLAN binnen 2 min verbunden sein. Sonst schaltet der Pi zurück und vermerkt den Grund.
  - Eine Bestätigung aus der App verlangt er nicht, denn der Ablauf ist „zu Hause umschalten, dann in den Keller tragen“.
- **Dauerhaft:**
  - Dauerhaft gespeichert wird nur eine Datei mit dem Modus. Alles andere stellt der Pi beim Start danach ein, als Laufzeit-Konfiguration unter `/run`.
  - `access-point.sh` trennt dafür „einrichten“ von „einschalten“. Ein schon eingerichtetes eigenes WLAN übernimmt das Aktualisieren.
  - Mit Schreibschutz schreibt der Helfer genau diese Datei kurz an ihm vorbei auf die Karte; das hast du entschieden. Misslingt das, gilt der Wechsel bis zum Ausschalten, und die App sagt das.
- **Schnittstelle:**
  - `POST /v1/network` gibt es nur am Pi, nicht im Druckdienst des Servers. Er nimmt text/plain mit dem Token im Rumpf.
  - `/v1/health` bekommt das freiwillige Feld `network` mit Modus, WLAN-Name, Adresse, Wechsel läuft, letztem Fehler, „gilt dauerhaft“ und Reichweite. Das Passwort steht nie darin.
- Ein älterer Druckdienst bekommt den Satz: „Umschalten kann erst der neue Druckdienst; einmal neu koppeln.“
- Der Server ändert sich nicht. Dank Wunsch 8 braucht die Adressliste keinen Eintrag mehr für 10.71.83.1.
- `install.sh` spielt die Units ein und nimmt das Paket `iw` auf. `overlay.sh status` nennt den Modus.

**Wunsch 5: Reichweite**
- **Einstellung:** im Dialog, nur im eigenen WLAN: „Reichweite: normal | mittel | gering“.
  - Der Helfer setzt dafür `iw dev wlan0 set txpower` auf `auto`, `fixed 1200` oder `fixed 600`, also auto, 12 oder 6 dBm. Die endgültigen Werte kommen aus der Messung.
  - Mehr als „normal“ gibt es nie. Bei brcmfmac schaltet ein fester hoher Wert womöglich die gesetzlichen Grenzen ab.
  - Die Stufe steht in derselben Datei wie der Modus. Die eigene Unit `stowly-hostapd.service` setzt sie per `ExecStartPost` nach jedem Start neu, denn der Treiber merkt sie sich nicht. (Umgesetzt mit eigenen Units statt eines Drop-ins für `hostapd.service` von Debian: Debian maskiert hostapd, und sein dnsmasq ist ein DNS-Dienst.)
- **Messung vor v0.8.0** am Pi Zero W, mit `iw dev wlan0 info` und der Signalstärke am Handy, je Stufe am selben Ort. Wirken die Stufen nicht, fällt die Auswahl vor dem Release wieder heraus.
- **Abschnitt „Reichweite“ in `pi/README.md`:**
  - Mehr Reichweite geht per Software nicht, die Vorgabe ist schon die erlaubte Höchstleistung (100 mW bei 2,4 GHz).
  - Was hilft: den Pi nicht auf den Boden und nicht hinter Metall oder die Tiefkühltruhe stellen, einen anderen Kanal wählen (`--channel`), einen WLAN-Stick mit Antenne über einen USB-Hub nutzen, oder einen gewöhnlichen Access Point im Keller aufstellen.
  - Der Pi Zero W hat nur eine USB-Buchse für Daten, und an der hängt der Drucker.

## Teil 5 – Funktionen abschalten (Wunsch 6)

**Wie:**
- Vier Schalter in den Einstellungen des Haushalts: `cook_enabled`, `ai_enabled`, `shopping_enabled` und `stats_enabled`, alle mit der Vorgabe an.
- Jeder hat eine eigene Feld-Uhr, deshalb vier Einzelwerte statt einer Liste. Sonst überschrieben sich zwei Geräte, die verschiedene Schalter umlegen.
- Sie werden über `settings.update` geändert, auch offline, und gehören zur Sicherung.
- Bestehende Datenbanken bekommen sie über die Migration 0007.
- Im Vertrag sind sie freiwillig mit der Vorgabe an. Das Protokoll bleibt 2.
- In der App liefert ein Helfer `featuresOf(settings)` die Schalter. Fehlt ein Feld, gilt es als an, und die KI gilt nur zusammen mit „Was koche ich?“.
- Neuer Abschnitt „Funktionen“ in den Einstellungen nach „Haushalt“, mit dem Hinweis, dass er für alle Geräte gilt.

**Was jeweils verschwindet:**
- **„Was koche ich?“:**
  - Es verschwinden der Menüpunkt am PC und am Handy, der Eintrag im Geräte-Menü, der Knopf „Was koche ich daraus?“ bei den Warnungen und der Abschnitt „KI-Vorschläge“.
  - Die Adresse `/kochen` bleibt und zeigt einen Hinweis mit dem Weg zum Schalter.
- **„KI-Vorschläge“:**
  - Die Seite bleibt mit den Such-Links, aber ohne „Vorschläge von Claude“. Der API-Schlüssel bleibt gespeichert.
  - Der Server lehnt `POST /api/cook/ideas` vor allem anderen ab (`cook.py:509-520`): 503 mit dem Grund `disabled`. So geht auch von älteren Apps nichts an Anthropic.
  - `GET /api/server-config/ai` meldet dann „nicht eingerichtet“ samt einem Satz.
- **„Einkaufsliste“:**
  - Es verschwinden der Menüpunkt samt Zahl, die Kachel im Bestand und alle Knöpfe „Auf die Einkaufsliste“: im Bestand, beim Scannen, in der Meldung nach der letzten Packung und auf den Karten von Claude.
  - Das Feld „Mindestbestand“ verschwindet aus den Dialogen; sein Wert bleibt.
  - Der Server führt die Liste still weiter. Bring! bekommt nichts, solange sie aus ist (`bring.py`), und die Zusammenfassung für Home Assistant meldet sie leer (`summary.py`).
- **„Statistik“:** Symbol und Menüeintrag verschwinden, die Adresse zeigt einen Hinweis. Am Server ändert sich nichts.

**Wann es wirkt:**
- Auf dem eigenen Gerät sofort, auch offline; auf den anderen Geräten beim nächsten Abgleich, also beim Öffnen oder nach etwa einer Minute.
- Ältere Apps im Cache zeigen alles, bis sie neu geladen sind. Die KI sperrt der Server trotzdem.

**Dateien:**
- Server: `contract/entities.py:186-199`, `contract/commands.py:171-182`, `db.py` (`DEFAULT_SETTINGS`), `records.py` (`SETTINGS_KEYS`), `migrations/0007_*.sql`, `cook.py`, `aiconfig.py`, `bring.py`, `summary.py`.
- App:
  - `app/features.ts` (neu), `destinations.ts`, `Shell.tsx`, `MobileMenu.tsx`;
  - `features/settings`, `cook`, `warnings`, `shopping/ShoppingButton.tsx`, `scan/ScanPage.tsx`, `stock/*`;
  - `core/api/catalog.ts`, `core/commands/apply.ts`, `core/api/data.ts`;
  - Attrappe und Testserver.

## Teil 6 – Was läuft ab und wo liegt es: Lese-Schnittstelle (Wunsch 7)

**Heute:**
- `GET /api/ha/summary` und `/api/ha/stock` mit dem Sensor-Token gibt es schon; sie bleiben unverändert.
- Wer mehr lesen will, braucht ein volles Geräte-Token, das auch schreiben darf.

**Zugänge für andere Programme:**
- Ein neuer Abschnitt in den Einstellungen nach „Geräte“. Dort legt man einen Zugang mit Namen an, etwa „Homepage“ oder „Node-RED“.
- **Schlüssel:** 32 Zufallsbytes, nur einmal sichtbar. Gespeichert wird nur seine SHA-256, in der neuen Tabelle `read_tokens`: Name, Art (`api` oder `calendar`), Hash, angelegt wann und von welchem Gerät, zuletzt benutzt, gelöscht.
- **Verwaltung:**
  - Höchstens 20 Zugänge. Jeder lässt sich einzeln löschen und gilt dann sofort nicht mehr.
  - Die Liste zeigt „angelegt am … auf …“ und „zuletzt benutzt …“.
  - Verwalten braucht ein Geräte-Token.
- **Grenzen:** Ein Zugang ist nie ein Gerät und darf nur lesen, nur unter `/api/read/v1/*`. Der Sensor-Token gilt weiter nur für `/api/ha/*`.

**`GET /api/read/v1/expiring`**, der Schlüssel nur als `Authorization: Bearer`:
- **Filter:**
  - `days` (0–3650): Ohne `days` gilt die Vorlaufzeit je Produkt, also genau die Seite Warnungen.
  - `expired`: `include`, `exclude` oder `only`.
  - `zone`: Kennung oder Name. Eine gelöschte Zone führt zu ihrem Ziel, eine unbekannte ergibt 400.
- **Antwort:**
  - oben `today`, `timezone`, die Zahlen `expired` und `soon`, `count`, `truncated` und `updated_at`;
  - darunter `items`, ein Eintrag je Produkt, MHD und Zone, mit `name`, `label`, Produkt, Marke, Menge, MHD, Tagen, Stufe, Zone und den Packungs-IDs in FIFO-Reihenfolge.
- **Für Homepage:**
  - `name` und `label` sind fertig formatiert, etwa „2× Joghurt“ und „Keller · in 3 Tagen“. So passen sie direkt in das Widget `customapi` mit `display: dynamic-list`.
  - Die Zahlen oben passen in eine Kachel (`block`).
- **Sortierung und Grenze:** nach MHD, Name und Reihenfolge der Zonen; höchstens 500 Einträge.
- **Betrieb:**
  - no-store auch bei Fehlern.
  - Kein CORS: Homepage, Home Assistant und Node-RED holen die Daten von ihrem Server aus, nicht im Browser.
  - Höchstens 60 Abrufe je Minute und Zugang, sonst 429 mit `Retry-After`.
  - Die Version steht im Pfad, Felder kommen nur hinzu.

**Kalender-Abo** über `GET /api/read/v1/calendar/{schlüssel}.ics`, mit einer eigenen Art Zugang „Kalender-Adresse“. Sie gilt nur für den Kalender, nie für JSON.
- **Termine:**
  - Je Produkt und MHD ein ganztägiger Termin mit dem Titel „MHD: Joghurt (2×)“, den Zonen als Ort und den Packungs-IDs als Beschreibung.
  - Die UID bleibt fest, Erinnerungen gibt es nicht, höchstens 1000 Termine.
  - Format nach RFC 5545.
- **Die Adresse ist der Schlüssel,** denn Kalender können keine Kopfzeilen senden:
  - Ein Filter am Zugriffslog ersetzt ihn durch „…“ (`__main__.py`).
  - Im Log deines Reverse Proxy steht er trotzdem; die Anleitung sagt das.
  - Die App warnt beim Anlegen: „Wer diese Adresse kennt, sieht eure Ablaufdaten. Nicht weitergeben; bei Verdacht löschen und neu anlegen.“
- **Wer sie abonnieren kann:** iPhone (Kalenderabo), Thunderbird und „Remote Calendar“ in Home Assistant, das alle 24 h abruft. Google Kalender erreicht das Heimnetz nicht.

**Doku:**
- `docs/integrationen.md`: neuer Abschnitt „Lese-Schnittstelle“ als Vertrag.
- `docs/betrieb.md`: Beispiele für Homepage (`customapi` mit `headers` und `dynamic-list`, dazu eine Kachel mit den Zahlen), den `rest`-Sensor in Home Assistant mit `?days=3`, Node-RED (`http request` mit Bearer), curl/jq sowie den Kalender auf iPhone, Thunderbird und in Home Assistant.

**Dateien:**
- Server, neu: `readtokens.py`, `expiring.py`, `calendar.py`, `api/read.py`, `api/readtokens.py`.
- Server, geändert: `api/__init__.py`, `errors.py` (`NO_STORE_PATHS`), `app.py` (Bremse im Speicher wie `auth.LoginGuard`), `__main__.py`, `test_contract.py`.
- Migration 0007, zusammen mit den Schaltern.
- App: `features/settings/ReadAccessSection.tsx` (neu), `contract/core.ts`, `core/admin.ts`, Attrappe und Testserver.

## Teil 7 – Löschen ohne Nachfrage (Wunsch 9)

**Heute:**
- Gefragt wird an einer Stelle, im Dialog „Packungen entnehmen“ (`features/stock/RemoveDialog.tsx:216-221`): „Warum?“ mit Verbraucht, Entsorgt oder Falsch erfasst.
- Den Dialog öffnen drei Knöpfe:
  - „Löschen“ an der Produktzeile; er bucht immer „verbraucht“;
  - „Entnehmen“ unter „Details“;
  - „Entnehmen“ in den Warnungen.
- Beim Scannen fragt Stowly schon heute nicht.

**Künftig:**
- Stowly fragt nirgends mehr nach dem Grund, und es gibt keinen Schalter dafür.
- Eine einzelne Packung ist mit einem Tipp weg. Die Meldung bietet 8 Sekunden lang „Rückgängig“, wie heute nach dem Dialog.
- Stehen mehrere Packungen zur Wahl, fragt ein Blatt nur noch „Welche?“, denn das Etikett bestimmt, welche Packung geht.
- **Den Grund setzt die App selbst:** abgelaufen zählt als „entsorgt“, alles andere als „verbraucht“. Das ist die Regel, die „Details“ und die Warnungen heute vorwählen.
  - Wer es genau will, ändert den Grund in der Lösch-Historie (`features/history/index.tsx:46-66`), auch auf „falsch erfasst“. Dort lässt sich die Packung auch 30 Tage lang wiederherstellen.
- Dialog und Meldung nehmen das Wort des gedrückten Knopfs. Heute steht nach „Löschen“ der Titel „Packungen entnehmen“.

**Technik:**
- Nur die App ändert sich. Der Server bekommt weiter einen der drei Gründe, Vertrag und Protokoll bleiben gleich.
- Die Logik aus `RemoveDialog.submit` (`:98-142`) wandert in eine gemeinsame Funktion. Bei gemischter Auswahl gibt es je Grund einen Aufruf.
- Der Fokus fällt nach dem Verschwinden der Zeile auf den Inhalt (`app/focus.ts`, `refocusContent`).
- Die Texte der Statistik zu „falsch erfasst“ passt die App an (`features/stats/index.tsx:137-138, 218-219`).
- Folge: Falsch Erfasstes zählt in der Statistik als verbraucht, bis jemand es umstellt. Mindestbestand, Einkaufsliste und Bring! hängen nicht am Grund.

## Später – der Drucker als gewöhnlicher Etikettendrucker (Wunsch 10)

Nicht in 0.8.0. Wenn es so weit ist:
1. **Erst am Gerät prüfen** (Pi Zero W, QL-600, 29 mm), mit CUPS und dem freien Treiber `printer-driver-ptouch`.
   - Der Treiber kennt den QL-600, führt ihn aber als „unverified“.
   - Die Warteschlange „Etiketten“ wird für AirPrint, Mopria und IPP freigegeben.
   - Offen ist, ob iPhone und Android brauchbare 29-mm-Etiketten liefern und wie lange der Zero W dafür braucht.
2. **Taugt es,** schreibe ich eine Anleitung in `pi/README.md`, auch für Windows über den eingebauten IPP-Treiber.
   - Dazu kommt eine kleine Änderung im Treiber: Hält CUPS den Drucker, meldet der Druckdienst „beschäftigt“ statt „aus“ und wartet vor dem Druck bis etwa 15 s.
3. **Taugt es nicht,** bekommt der Pi eine Seite `/etikett`: Text und QR-Code tippen, Vorschau, drucken, über die vorhandenen Aufrufe und mit Token.

Dann zu klären:
- Darf jedes Gerät im WLAN drucken? Eine CUPS-Freigabe kennt kein Token.
- Nutzt du am PC den P-touch Editor?

LPrint scheidet aus, denn sein Brother-Treiber ist experimentell. Mit Wunsch 8 hat der Pi in beiden WLANs dieselbe Adresse; das hilft einem Windows-Drucker, der per IP eingetragen ist.

## Vertrag und ältere Geräte

0.7 hat den Vertrag eingefroren: `server/tests/test_contract_compat.py` verlangt Gleichheit mit 0.6.1, kein Feld darf dazukommen. 0.8.0 öffnet ihn für Zusätze, die nichts Älteres stören.

- **Ältere App im Cache gegen den neuen Server:** Sie prüft nur, was sie braucht (`core/http.ts`, `isRecord` und `isText`). Zusätzliche Felder in Antworten stören sie nicht.
- **Der Vergleich** nimmt künftig 0.7.1 als Grundlage, also `git show v0.7.1:docs/openapi.json`, gekürzt wie heute mit `skeleton`. Erlaubt sind:
  - neue Pfade;
  - neue Felder, die keine Pflicht sind;
  - neue Werte einer Aufzählung nur aus einer Liste im Test, je mit Begründung.
  - Alles andere scheitert wie heute: Was fehlt, umbenannt ist, einen anderen Typ hat oder enger wird.
  - Auf der Liste steht nur `LabelQrSide.stacked`. Jeder weitere neue Wert braucht dort eine Begründung.
- **Sync:** Protokoll 2 bleibt, solange alles Neue in Befehlen und Einstellungen freiwillig ist. Eine ältere App sendet ihre Befehle ohne die neuen Schlüssel und ändert sie damit nicht (`docs/sync-protokoll.md` 6.5).
  - Läuft nach einem Rückweg ein älterer Server, lehnt er das Umschalten der neuen Schalter ab. Das betrifft nur diesen Befehl: Der Sync-Status sagt es, und der Schalter springt zurück.
- **Migration 0007** legt die vier Schalter und die Tabelle der Zugänge an.
  - Sicherungen aus 0.8.0 lassen sich danach nicht mehr in 0.7.x zurückspielen, wie nach jeder Migration.
  - Der Rückweg des Updaters spielt die Datenbank von vor dem Update zurück.
- **Etiketten:** Die neuen Angaben der Gestaltung sind freiwillig, und ohne sie bleibt jede Vorlage Byte für Byte gleich. Nur gedrehte Etiketten werden Format 3.
- **Druckdienst auf dem Pi:** `/v1/health` bekommt nur freiwillige Felder: `certificate` und `network`. `POST /v1/network` gibt es nur am Pi. Was ein älterer Druckdienst nicht kann, meldet die App wie bisher mit „Neu koppeln aktualisiert ihn“.

## Umsetzung

Die Arbeit läuft wie bisher als Workflows mit dem Modell der Sitzung. Die Worker committen nicht. In jeder Runde fasst jede Datei nur einer an, und jede Runde endet mit allen Suiten grün.

| Wer | Dateien |
|---|---|
| ich | Plan, Vertrag (`server/stowly/contract/`, die neuen Felder in `print/stowly_print/model.py`, `docs/openapi.json`, `web/src/contract/api.gen.ts`, `test_contract_compat.py` samt Vorlage), `CHANGELOG.md`, `docs/pruefliste.md`, `scripts/image_smoke.py`, Commits |
| Pi | `print/`, `pi/`: Teil 1, Format 3, Adresse im eigenen WLAN, WLAN-Helfer, Reichweite |
| Server | `server/stowly/` ohne `contract/`, `server/tests/` ohne den Vergleich: Generator der Etiketten, Schalter, Lese-Schnittstelle, Kalender, Migration 0007 |
| App A | `web/src/core/print`, `features/printers` (Zertifikat, neue Gründe, WLAN-Dialog), `features/labels`, `features/setup`, Attrappe und Testhilfen in Runde 1 |
| App B | `web/src/core/scanner`, `features/scan`, `stock`, `shopping`, `warnings`, `stats`, `history`, `settings`, `cook`, `app/`, Attrappe und Testhilfen in Runde 2 |
| Doku | `docs/` außer Prüfliste, `README.md` |
| e2e | `web/e2e` |

- **Runde 0, ich:**
  - Die Korrekturen am Koppeln kommen als eigener Commit auf `main`, nur lokal.
  - Der Plan kommt als `docs/plan-0.8.md` ins Repository.
  - Den Vertrag für alle Teile baue ich vorab, samt neuem Vergleich gegen 0.7.1. So arbeiten alle Worker gegen dieselben Felder.
  - Der Goldentest hält die heutigen Etiketten-Vorlagen fest, bevor jemand den Generator anfasst.
  - Der Image-Test startet Stufe 5 künftig von 0.7.0. Das läuft an deinem NAS; der Commit `280083a` nahm 0.7.1 an.
  - Die Prüfliste vermerkt, was gemeldet wurde: Der QL-600 wird erkannt und druckt, und der Pi Zero W mit 32 Bit läuft mit `install.sh`.
  - Der wacklige Servertest `test_auth.py::test_device_list_marks_the_current_device` bekommt eine feste Reihenfolge. Vermutlich fehlt sie bei gleichem `created_at` (`api/devices.py:24`).
- **Runde 1:** Pi, Server und App A parallel.
- **Runde 2:** App B, Doku und e2e.
- **Runde 3:** Prüfrunden als Workflow mit Widerlegern, je Teil ein Prüfer, bis nichts Wichtiges mehr kommt. Danach `python scripts/release.py 0.8.0`. Der Abschnitt 0.8.0 im CHANGELOG bleibt unter 4000 Zeichen und beginnt mit „Von Hand“.
- **Runde 4, mit dir:**
  - `v0.8.0-rc.1` erst auf dein Wort. Nur das Tag geht nach GitHub; der Release-Lauf prüft das Image, bevor er es hochlädt, und `latest` bleibt 0.7.1.
  - Danach prüfst du an den Geräten nach der neuen Prüfliste, auch das eigene WLAN selbst (R1 bis R6) und die Messung der Reichweite.
  - Was dort scheitert, behebe ich vor `v0.8.0`, bei Bedarf mit einem weiteren rc.
  - `v0.8.0` und `main` gehen erst auf dein Wort nach GitHub.

## Verifikation

- **Lokal:**
  - ruff;
  - pytest für Server und Druckdienst, darunter `pi/network.sh` und `access-point.sh` mit Attrappen für systemctl, nmcli, iw und ip;
  - der Vergleich des Vertrags mit 0.7.1 und der Goldentest der Etiketten;
  - Typen und vitest;
  - der Bau samt Bündelgröße;
  - e2e, darunter eine gedrehte Gestaltung am echten Druckdienst mit Bild-Treiber, die Schalter auf zwei Geräten und ein Lese-Zugang.
- **GitHub Actions,** erst mit dem rc: dieselben Tests und der Image-Test, Stufe 5 von 0.7.0 aus.
- **An deinen Geräten:** ein neuer Abschnitt der Prüfliste für alles, was kein Test kann.
  - **Kamera:** In Safari zeigt `/scan?diagnose` unter „Kamera:“ die Hauptkamera, auch nach „Kamera wechseln“, Verlassen und erneutem Öffnen. Die Web-App fragt einmal je Start.
  - **Etiketten:** gedreht und übereinander auf 29 mm am QL-600 und auf 62 mm. Bei einem älteren Druckdienst sagt die App „kann noch keine gedrehten Etiketten“.
  - **Zertifikat:** Neu koppeln mit eigenem Zertifikat lässt es stehen. Liegt es noch in `tls/`, hält das Koppeln an und nennt `cert --own`.
  - **WLAN:**
    - Wechsel in beide Richtungen aus der App, mit und ohne Schreibschutz, jeweils danach Strom aus und an.
    - Im Keller druckt das iPhone über HTTPS mit dem Zertifikat von Stowly und mit einem eigenen.
    - Die Reichweite wird je Stufe gemessen.
  - **Schalter:** am PC umlegen, dann in der Web-App des iPhones nach dem Öffnen prüfen. Ist die KI aus, geht keine Anfrage an Anthropic.
  - **Lese-Schnittstelle:** das Widget in Homepage, der `rest`-Sensor in Home Assistant, Node-RED und curl. Dazu das Kalender-Abo am iPhone mit eigener CA und in Home Assistant.
  - **Löschen:** ein Tipp, „Rückgängig“, der Grund lässt sich in der Lösch-Historie ändern.

## Risiken

- **Ungeprüfte Hardware:** Das eigene WLAN, der Schreibschutz und der Pi Zero sind am Gerät noch nicht geprüft (Prüfliste R, S und U), und der WLAN-Wechsel baut darauf auf.
  - Die Tests decken nur die Logik ab, mit Attrappen. Ob `wlan0` zur Laufzeit sauber zwischen NetworkManager und hostapd wechselt, zeigt erst das Gerät.
- **Am Schreibschutz vorbei zu schreiben ist neu.** Ein Stromausfall genau dabei könnte die Datei mit dem Modus beschädigen. Dann startet der Pi im Heim-WLAN.
- **Reichweite:** Die Firmware des Pi setzt die Stufen vielleicht nur teilweise um. Dann fällt die Auswahl vor dem Release heraus.
- **Kameranamen** hängen an Sprache und iOS-Version. Passt keiner, gilt die Regel „kürzester Name“, sonst die Wahl nach Fähigkeiten.
- **Etiketten:** Ändert der Generator aus Versehen bestehende Vorlagen, bekämen alle Geräte neue. Davor schützt der Goldentest.
- **Kalender-Adresse:** Sie steht im Log des Reverse Proxy, in den Kalender-Einstellungen und womöglich in iCloud. Wer sie hat, sieht Namen, MHD, Zonen und Packungs-IDs, mehr nicht.
- **Neuer Druckdienst nötig:** Gedrehte Etiketten, die Regel fürs eigene Zertifikat, der WLAN-Wechsel und die gleiche Adresse brauchen ihn. Ältere Pi drucken alles andere weiter, und die App sagt „Neu koppeln“.
- **Vertrag:** 0.8.0 öffnet den eingefrorenen Vertrag. Der neue Vergleich muss genau die Zusätze zulassen und sonst alles melden wie bisher.

## Nicht enthalten

- Schlüssel oder Zertifikate über Stowly hochladen, eine Zwischen-CA und Anträge an deine CA (siehe Teil 1).
- Eine Auswahl der Kamera in den Einstellungen; eine Kamera, die nach dem Scannen weiterläuft.
- Freie Gestaltung in Millimetern; QR-Codes kleiner als heute.
- Das eigene WLAN aus der App einrichten (Name, Passwort). Ein selbsttätiger Wechsel ins eigene WLAN beim Start, wenn das Heim-WLAN fehlt. Der Hotspot von NetworkManager.
- Mehr Sendeleistung als die Vorgabe.
- Schalter für Warnungen, Home Assistant, Drucken, Open Food Facts und Benachrichtigungen.
- Eine allgemeine API mit Rechten, CSV, CORS oder Webhooks. Regal und Fach als eigene Ebene: „Wo“ ist die Zone, fein benannt etwa „Keller – Regal 2“.
- Wunsch 10, siehe „Später“.

## Nachträge aus Runde 0

Vier Prüfer und ihre Gegenprüfer haben den Vertrag vor Runde 1 gelesen. Daraus folgt:

- **Rückweg auf 0.7.x und Etiketten:** Ein Server vor 0.8.0 lehnt eine Gestaltung mit den neuen Angaben ab, auch mit ihrem Vorgabewert. Die App sendet `turned`, `qr.module_px`, `qr.split` und `fields[].size_mm` deshalb nur, wenn sie abweichen; `qr.module_px` auf den Punkten einer Stufe nur dort, wo das Feld der Stufe nicht passt, also wo auch 0.7.x die Stufe ablehnt. Nach einem Rückweg scheitern so nur Gestaltungen, die das Neue nutzen.
- **Drehen:** `turned` heißt „um 90° gegenüber der Lage, die das Papier vorgibt“, meist ein Hochformat. Die Vorlage hat dann immer Format 3. Der Druckdienst kann Format 3 seit Runde 0 (`template_schemas` `[1, 2, 3]`).
- **QR in Punkten:** Mit `module_px` gelten 3 Module Ruhezone (`LABEL_QR_QUIET_MODULES`), wie bei der kleinsten Stufe. So passen auf 62 mm 6 bis 12 Punkte (10,7 bis 21,3 mm) und auf der 29-mm-Rolle bei 50 mm Länge sechs Größen statt fünf.
- **Stufen für die Regler:** Der Vertrag nennt die Schrift der Stufen in mm und die Punkte je Modul der QR-Stufen (`LABEL_FONT_MM_STAGES`, `LABEL_QR_STAGE_MODULE_PX`). Der Goldentest hält sie gleich mit dem Generator.
- **`split`:** Bei links und rechts verwirft der Server `split`, statt die Gestaltung abzulehnen. Eine ältere App behält den Wert beim Wechsel der Seite, und dieselbe Gestaltung ergibt so dieselbe Vorlage.
- **Herkunft des Zertifikats:** `stowly` nur für die Datei vom letzten Koppeln (SHA-256 in `pairing.json`), sonst `own`, auch wenn die Datei in `tls/` liegt.
- **WLAN umschalten:**
  - `POST /v1/network` antwortet 202, wenn der Helfer etwas tut, und 200, wenn nichts zu tun ist. Dazu kommen 400, 401, 404 (älterer Dienst oder kein Helfer) und 409 `network_conflict` mit `details.reason` `not_set_up`, `switching` oder `unavailable`.
  - `error` enthält nur feste Sätze des Helfers.
  - Den Namen des Heim-WLANs meldet der Pi nicht, denn `/v1/health` ist ohne Token lesbar.
  - Den Auftrag öffnet der Helfer, ohne Verweisen zu folgen, und prüft Eigentümer und Größe. Seinen Zustand schreibt er nur in ein Verzeichnis von root.
- **KI aus:** `GET /api/server-config/ai` meldet `configured: false` mit einem Satz. Auch `POST /api/server-config/ai/check` antwortet dann 503 `not_configured` mit `reason` `disabled`. So geht nichts an Anthropic.
- **Lese-Zugänge:**
  - Beim Zurückspielen kommen sie aus dem laufenden Stowly, wie die Geräte.
  - `ReadToken.created_by_id` nennt das Gerät. Einen Zugang beendet erst sein Löschen, nicht das Sperren des Geräts.
  - `/api/read-tokens` antwortet mit `no-store`.
  - Den Kalender-Schlüssel ersetzt ein Filter am Logger `uvicorn.access` im Zugriffslog.
  - Die Bremse zählt nur Abrufe mit gültigem Zugang.
  - `soon` zählt nur die Warnstufe „bald“; neu ist `ok`.
  - Eine Zone per Name gilt ohne Unterschied zwischen Groß und Klein, für alle lebenden Zonen dieses Namens.
- **Weitergereichte Felder:** `HostHealth` und `DriverStatus` bekommen auch freiwillig keine neuen Felder, denn die App reicht sie an `printer.report` weiter. Der Vergleichstest prüft das jetzt.

## Nachträge aus Runde 3

Prüfrunden mit Gegenprüfern über den fertigen Stand. Was dabei vom Plan abweicht oder ihn ergänzt:

- **Löschen in Folge (Teil 7):** Drei schnelle Tipps verdrängten das erste „Rückgängig“, denn es stehen höchstens drei Meldungen. Entnahmen kurz hintereinander sammelt deshalb eine Meldung („3 Packungen gelöscht“), die ab der letzten 8 Sekunden steht; ihr „Rückgängig“ holt alle zurück. Das Angebot „Auf die Einkaufsliste“ nennt alle Produkte, die in seiner Zeit leer wurden. Schließen mit ✕ und Verdrängen beenden Meldung und Folge (`onDismiss` in `ui/base/Toast.tsx`).
- **Doppeltipp beim Löschen (Teil 7):** Solange ein Entnehmen mit einem Tipp läuft und eine halbe Sekunde danach, eine halbe Sekunde nachdem ein Blatt der Ansicht zugegangen ist (auch mit „Abbrechen“ oder „Speichern“), und nach einem Tipp außerhalb des Inhalts, etwa auf eine Meldung, öffnet ein Tipp auch bei einer einzelnen Packung das Blatt „Welche?“ (`SETTLE_MS` in `features/stock/dialogs.tsx`). Sonst nähme der zweite Tipp eines Doppeltipps oder ein zweites Enter die nachgerückte Zeile mit. „Abbrechen“ lässt sie stehen; ein zweiter Tipp auf dieselbe Packung tut nichts.
- **Abmelden dieses Geräts (Teil 6):** Die Rückfrage nennt die Zugänge für andere Programme, die das Gerät angelegt hat. Sie gelten weiter; löschen lassen sie sich wie bisher unter „Zugänge für andere Programme“.
- **Packungs-ID beim Speichern (Teil 3):** Der Server misst die ID auch mit der breitesten Endung in ihrer kleinsten Schrift. K, R und Y ragen in DejaVuSansMono-Bold bei manchen Größen einen Punkt über ihre Zelle.
- **Übernahme des eigenen WLANs aus 0.7.x (Teil 4):** `install.sh` schaltet den Helfer vor der Übernahme ein und hält davor in `network.conf` das eigene WLAN fest, solange `hostapd.service` aus 0.7.x eingeschaltet ist; die Reichweite darin bleibt. Endet der Lauf mittendrin, kommt beim nächsten Start das alte oder schon das neue eigene WLAN, nie keins. Die Pfad-Unit für Aufträge schaltet es ebenso vorher ein, startet sie aber erst nach der Übernahme: Nach einem Abbruch holt der Helfer Aufträge der App ab und lehnt den Wechsel ins Heim-WLAN mit `takeover_unfinished` ab, und eine Reichweite aus der App in dieser Zeit lässt den Pi nach der Übernahme nicht im Heim-WLAN starten. Einen Auftrag, den niemand abgeholt hat, verwirft der Druckdienst nach einer Minute beim nächsten Versuch (409 `unavailable`), `install.sh` schon, bevor es die Pfad-Unit startet; ausgeführt wird er nie mehr.
- **Eigenes Zertifikat nach dem Koppeln (Teil 1):** Ob ein gemeldetes eigenes Zertifikat das Koppeln überstanden hat oder mit `cert --stowly` ersetzt wurde, sagt die Kopplung nicht. Bis zum nächsten gelungenen Prüfen nennt der Rat deshalb beide CAs und bietet „CA von Stowly laden“ an; die Warnung behält das eigene Datum mit einem Zusatz.

## Nachträge aus Runde 4

Der Release-Lauf von `v0.8.0-rc.1` und eine Prüfung vor rc.2. Was dabei vom Plan abweicht oder ihn ergänzt:

- **Release-Lauf von rc.1 (Teil 1):** Er scheiterte an einem Test des Druckdienstes, der nur unter Linux anders ausgeht: Liegt die fehlende Datei unter `/tmp`, sagt die Meldung zu Recht dazu, dass der Dienst dort nichts sieht. Der Test erwartet das jetzt. Veröffentlicht wurde nichts.
- **Image-Test, Weg zurück (Runde 4):** Stufe 5 geht zuletzt von Hand auf 0.7.0 zurück, auf demselben Datenordner. Seit Migration 0007 verweigert 0.7.0 dort den Start, denn die Datenbank des Kandidaten ist neuer (`docs/betrieb.md`, Abschnitt 9). Vorher legt deshalb ein Wegwerf-Container aus 0.7.0 die Kopie zurück, die der Updater vor dem ersten Update in `update/` ablegte. Der Prüfstand bildet die Verweigerung jetzt nach; bisher kannten seine nachgebildeten älteren Versionen 0007 schon. Gefunden vor rc.2.
