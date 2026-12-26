# Stowly – Plan: elf Punkte (0.9.0)

Freigegeben am 26.12.2026, alles zusammen in einer Version.

## Kontext

Es geht um elf Punkte (R-01 bis R-11): drei Fehler und acht Wünsche. Neun davon sind klein und klar:

| Punkt | Ergebnis |
|---|---|
| R-01 | Gibt es eine neue Version, steht es auf jeder Seite, dezent. |
| R-02 | „Druckdienst 0.7.1 kann noch keine gedrehten Etiketten“ kommt nicht mehr, wenn der Pi längst neuer ist. |
| R-04 | Der Rahmen des Scanners springt am iPhone nicht mehr; immer die Hauptkamera. |
| R-05 | Beim Bearbeiten einer Packung dasselbe MHD-Feld wie beim Einlagern. |
| R-06, R-07 | Das Gerät merkt sich die Sortierung des Bestands und den Zoom des Scanners. |
| R-08 | Bestand am Handy hochkant: eine Zeile je Produkt, Sortieren, Kacheln ohne unnötigen Umbruch. |
| R-09, R-10 | Ein Druckersymbol neben der Wolke. Jedes Gerät sieht von selbst nach dem Drucker und meldet, was es sieht. |

Zwei sind groß, und um sie geht es unten:

- **R-11:** Stowly vergleicht den Bestand mit den Meldungen von lebensmittelwarnung.de (Teil 1).
- **R-03:** Das eigene WLAN des Pi lässt sich in der App einrichten, ohne Terminal (Teil 2).

**Wie der Plan entstand:** Alle Punkte sind am Code untersucht und von einem zweiten Prüfer gegengelesen. Für die Rückrufe sind die echten Meldungen des Portals ausgezählt. Für den Teil am Pi gibt es einen Prototyp, der mit Attrappen läuft.

## Entschieden

1. **Alles in einer Version:** 0.9.0, über den Update-Knopf wie immer.
2. **Zwei Stufen bei den Rückrufen,** nicht nur Barcode und MHD. Nur 6 von 233 Meldungen nennen im öffentlichen Verzeichnis einen Barcode, der Wunsch wörtlich träfe also fast nie.
3. **Rückrufe prüfen ist ab Werk an** und lässt sich unter „Funktionen“ abschalten.
4. **Eine Rettungsdatei für den Pi,** falls jemand das Passwort des eigenen WLANs vergisst (Teil 2).

## Teil 1 – Rückrufe prüfen

**Ergebnis:** Einmal am Tag lädt der Server die öffentliche Liste und vergleicht sie bei sich mit dem Bestand. Passt etwas, steht es auf allen Geräten.

### Wann ein Hinweis kommt

| Stufe | Bedingung |
|---|---|
| „Rückruf“ (rot) | Barcode und MHD der Packung stehen in der Meldung. |
| „Rückruf prüfen“ (gelb) | Name und MHD passen. Oder der Barcode steht in der Meldung, aber das MHD fehlt oder ist nur ein Monat. |

Passt das MHD nicht, gibt es keinen Hinweis. Bundesland und Packungsgröße entscheiden nie.

**Wie oft liegt es daneben?** Simuliert mit echten Produktnamen und gewürfelten MHD: 0,08 falsche Hinweise je 100 Packungen (mit dem fertigen Code 0,10), bei von Hand getippten Namen ohne Marke 0,27. Geschätzt ein bis zwei unnötige im Jahr.

### Was du siehst

- **Seite Warnungen, ganz oben:** je Meldung eine Karte. Sie zeigt deine Packungen (Name, MHD, Zone, IDs) und daneben, was die Meldung nennt: Grund, Hersteller, MHD und Charge. So lässt sich am Regal vergleichen, auch ohne Verbindung. Dazu das Datum und ein Link zur Meldung.
- **Bestand:** ein Hinweis über den Kennzahlen und ein Kennzeichen an der Zeile des Produkts.
- **Push:** eine Nachricht je neuem Treffer.
- **Home Assistant und Homepage:** eine Zahl mehr, die Packungen mit Hinweis.
- **„Was koche ich?“** lässt diese Packungen aus.

Zwei Knöpfe je Karte:
- **„Nicht betroffen“** blendet den Hinweis auf allen Geräten aus, auch ohne Verbindung getippt. Ändert das Portal die Meldung (etwa jede dritte), kommt er wieder. „Wieder zeigen“ holt Ausgeblendetes zurück.
- **„Entnehmen“** bucht die Packungen als entsorgt.

Die Karte sagt nur, was belegt ist:
- „Rückruf“: „Barcode und MHD stehen in der Meldung.“ Nennt sie eine Charge, dazu: „Bitte die Charge mit der auf der Packung vergleichen.“
- „Rückruf prüfen“: „Name und MHD passen zur Meldung. Hersteller und Charge zeigen, ob deine Packung gemeint ist.“
- Am Fuß der Seite: wann zuletzt geprüft wurde, wie viele Meldungen sich vergleichen ließen, und „Kein Hinweis heißt nicht, dass es keinen Rückruf gibt.“

### Was nach außen geht

Ein Abruf am Tag an eine feste Adresse, für alle gleich. Kein Barcode, kein Name und kein MHD verlässt den Server. Das Portal sieht die Internetadresse deines Anschlusses und „Stowly“ mit der Version.

### Regeln

- Der Abruf läuft abends zwischen 17 und 19 Uhr, der erste zwischen 8 und 21 Uhr. Nur mit eingeschaltetem Schalter und nicht leerem Bestand; nach einem Fehler frühestens nach 2 Stunden wieder.
- Was du zwischen zwei Abrufen einlagerst, vergleicht der Server sofort mit der gespeicherten Liste.
- Jeder Abruf ersetzt die ganze Liste. Aufgehobene Meldungen verschwinden damit.
- Klappt der Abruf 48 Stunden lang nicht, sagt die Seite das. Vorhandene Hinweise bleiben mit ihrem Datum stehen.
- Die Liste steht in keiner Sicherung.

### Nicht enthalten

- **Die Einzelseiten des Portals.** Dort steht der Barcode öfter (bei etwa 30 von 100). Die meisten dieser Meldungen findet Stowly aber schon am Namen, und das Auslesen der Seiten bricht leicht. Lässt sich später ergänzen.
- Ein eigener Hinweis schon beim Scannen, der Kalender, Meldungen zu Kosmetik und Gebrauchsgegenständen.

### Technik

- **Quelle:** der öffentliche RSS-Feed des Portals für Lebensmittel. Eine andere maschinenlesbare Quelle bietet das Portal nicht. Barcodes stehen darin nur als Freitext, das MHD in vielen Schreibweisen.
- **Abruf** (`server/stowly/recalls.py`, neu): 20 Sekunden, höchstens 5 MB, keine Weiterleitung, keine Cookies. Nur UTF-8 ohne DOCTYPE und ENTITY, geprüft am dekodierten Text. Angenommen wird die Liste ab 20 Meldungen, wenn mindestens die Hälfte ein lesbares MHD hat; sonst bleibt die alte. Abgelegt als `/data/recalls/feed.xml`, nur für den Server lesbar.
- **Namensvergleich:** Es passt die Marke und mindestens ein Wort des Namens, oder mindestens zwei Worte und 60 % des Namens. Bei Produkten ohne Marke müssen alle Worte passen und das MHD auf den Tag genau.
- **Rechnen:** am Server, nach der Transaktion des Abgleichs. Neu gerechnet wird nur, wenn sich Liste, Bestand oder Ausgeblendetes ändert (1000 Packungen in etwa 55 ms am PC). Ein Fehler darin stört den Abgleich nie.
- **Erster Schritt:** Der Server lernt, mit einer fehlenden Zeile in den Einstellungen umzugehen. Heute bricht der Abgleich dabei ab. Damit kommt der neue Schalter ohne Migration aus.
- **Vertrag, nur freiwillige Zusätze:** `recalls` in der Antwort des Abgleichs (höchstens 20 Treffer, lange Angaben gekürzt), der Schalter `recalls_enabled`, der Befehl `recall.dismiss`, je eine Zahl in `/api/ha/summary` und `/api/read/v1/expiring`. Protokoll 2 bleibt.
- **Rückweg:** keine Migration, also geht es zurück auf 0.8.0. Ausgeblendetes steht in `server_config`.
- **App:** Der Stand liegt am Gerät und ist auch ohne Verbindung da. „Zurückgerufen“ wird berechnet wie „abgelaufen“ und steht nicht am Produkt. Gebaut wird auf der neuen Handyliste (R-08).
- **Tests:** Leser und Vergleich mit selbst geschriebenen Meldungen und erfundenen Marken; ein nachgebildetes Portal für die Ende-zu-Ende-Tests. Kein Test geht ins Netz.

**Aufwand:** mittel.

## Teil 2 – Eigenes WLAN in der App einrichten

**Ergebnis:** Auf der Karte des Druckers öffnet „WLAN des Pi …“ auch dann, wenn noch kein eigenes WLAN eingerichtet ist. Name und Passwort eingeben oder vorschlagen lassen, „Einrichten“, danach „Jetzt umschalten“. Ändern und Entfernen gehen im selben Dialog.

### Was du siehst

- **Einrichten:** Feld für den Namen, Feld für das Passwort mit Vorschlag (16 Zeichen in Vierergruppen), Anzeigen und „Anderes vorschlagen“. Land und Kanal stehen unter „Weitere Angaben“ (Vorgabe Deutschland, Kanal 6).
- **Geschafft:** Name und Passwort mit „Kopieren“ und ein QR-Code für andere Handys. Stowly zeigt das Passwort nur jetzt; „Jetzt umschalten“ geht erst mit dem Häkchen „Ich habe das Passwort notiert“. Die Reichweite wählst du dort mit.
- **Ändern:** Ein leeres Passwort heißt „bleibt“. So müssen die Handys nicht neu verbunden werden, wenn sich nur der Kanal ändert.

### Regeln

- **Das Passwort geht nur über HTTPS** direkt an den Pi. Über eine http-Adresse schickt die App es nie, auch nicht als Ausweichweg. Es steht weder am Server noch in Logs oder Sicherungen. Am Pi kann es nur root lesen, wie heute.
- **Geändert wird nur im Heim-WLAN.** Das steht im Dialog, bevor du tippst.
- Name 1 bis 32, Passwort 8 bis 63 Zeichen, ohne Umlaute. Ein verstecktes WLAN bleibt versteckt.
- Antwortet der Pi nicht rechtzeitig, bleibt das Passwort stehen, und die App fragt nach, was gespeichert wurde.

### Rettungsdatei

Liegt beim Start eine leere Datei `stowly-heim-wlan` auf der Boot-Partition der SD-Karte, geht der Pi zurück ins Heim-WLAN und löscht sie. Das geht an jedem PC. Ohne sie hilft bei vergessenem Passwort nur SSH aus dem eigenen WLAN oder Tastatur und Bildschirm.

### Was du dafür tun musst

Den Pi nach dem Update einmal neu koppeln, also noch einmal im Terminal. Nur so bekommt er den neuen Druckdienst. Bis dahin sagt der Dialog das. `access-point.sh` geht weiter wie bisher und bleibt der andere Weg, falls am Gerät etwas hakt.

### Technik

- **Am Pi:** neuer Aufruf `POST /v1/network/setup`, nur über HTTPS und mit dem vorhandenen Token. Der Druckdienst legt den Auftrag ab (nur für ihn und root lesbar), der vorhandene Helfer prüft und speichert ihn, auch am Schreibschutz vorbei, in einem Zyklus. Das Passwort steht nie in einer Shell-Variable, einem Argument oder im Journal.
- **Kennzeichen:** `/v1/health` meldet freiwillig, dass der Pi das kann. Ein älterer Druckdienst bekommt den Satz „einmal neu koppeln“.
- **Gehört dazu:** Bleibt ein Auftrag liegen, startet der Helfer nicht mehr endlos neu. Die Texte, die auf `access-point.sh` verweisen, ziehen mit.
- **Server und Datenbank** ändern sich nicht.

**Aufwand:** groß (Druckdienst, Helfer, Kern der App, Dialog, Doku).

## Ablauf und Prüfung

1. Zuerst die neun kleinen Punkte, denn die Rückrufe bauen auf der neuen Handyliste auf. Danach Teil 1 und Teil 2 nebeneinander.
2. Am Ende eine Gegenprüfung über alles und alle Tests noch einmal.
3. Veröffentlicht wird erst auf dein Wort.
4. An den Geräten prüfst du mit der fertigen Version. Fehler behebt die nächste kleine Version.
   - **Teil 1:** ob der Abruf aus dem Container am NAS gelingt, der Tipp auf die Push-Nachricht am iPhone, der Link zur Meldung aus der Web-App. Nach einigen Wochen: wie viele Hinweise kamen und wie viele falsch waren.
   - **Teil 2:** wie lange das Einrichten am Pi Zero W dauert (geschätzt 5 bis 15 Sekunden, Grenze 30), einmal mit Schreibschutz, danach Strom aus und an, der Beitritt mit dem QR-Code, die Rettungsdatei.

## Risiken

- **Falsche Sicherheit:** Meldungen ohne lesbares MHD (23 von 233) findet Stowly nur, wenn sie einen Barcode nennen. Deshalb der Satz am Fuß der Seite.
- **Der Feed kann sich ohne Ankündigung ändern.** Dann meldet die App, dass sie nicht prüfen kann, und es braucht ein Update.
- **Der Teil am Pi** ist mit Attrappen geprüft, nicht auf echter Hardware, vor allem Dateirechte und Schreibschutz.
