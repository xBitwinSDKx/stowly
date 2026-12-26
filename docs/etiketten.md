# Etiketten und Druck

Verbindlicher Vertrag für alles rund ums Etikett in Stufe 1: was im QR-Code steht, wie das Etikett aufgebaut ist, wie die App einen Druckauftrag stellt und wie der Druckdienst antwortet. Der Sync selbst steht in [`sync-protokoll.md`](sync-protokoll.md), die technischen Hintergründe in [`recherche.md`](recherche.md), Abschnitte 3 bis 8.

## 1. Überblick

- Jede Packung bekommt ein Etikett mit ihrer 5-stelligen ID als Klartext und als QR-Code. Jede Zone kann ein Etikett mit ihrem QR-Code bekommen.
- **Ein Druckauftrag enthält nur Daten und die Vorlage. Gerendert wird dort, wo der Drucker hängt**, weil nur diese Stelle Etikettengröße und Auflösung kennt.
- Es gibt einen Druckdienst (`stowly_print`) mit einer Schnittstelle, der an zwei Stellen läuft:
  - **im Stowly-Server** unter `/print`, für Drucker im Heimnetz (`Printer.connection = "server"`),
  - **eigenständig auf dem Raspberry Pi** im Keller, den das Handy direkt anspricht (`connection = "direct"`). Der Pi hat kein Internet, keine Verbindung zum Server und keine Uhr.
- Solange kein Drucker da ist, erzeugt der Bild-Treiber das Etikett als PNG.
- Jeder Auftrag hat eine eigene Kennung. **Eine Wiederholung druckt nie doppelt; ein mitten im Druck unterbrochener Auftrag wird nie automatisch wiederholt**, die App fragt nach.
- **Zugestellt wird ein Etikett immer von dem Gerät, das es angefordert hat**, an den Druckdienst seines Druckers, beim Server wie beim Pi mit denselben Aufrufen. Der Sync trägt das Etikett als Datensatz und seine Zustände, nicht den Druckauftrag (Abschnitt 4.1).

## 2. QR-Inhalte

| Etikett | Inhalt | Beispiel | QR-Code |
|---|---|---|---|
| Packung | `STOWLY/P/` + Packungs-ID | `STOWLY/P/A2B3C` | Version 1 (21 × 21 Module), Fehlerkorrektur Q |
| Zone | `STOWLY/Z/` + Zonen-UUID als 32 große Hex-Zeichen ohne Bindestriche | `STOWLY/Z/3F2B8C1E5A474D099B6E0C1D2E3F4A5B` | Version 3 (29 × 29 Module), Fehlerkorrektur Q |

- Beide Inhalte bestehen nur aus Zeichen des alphanumerischen QR-Modus (`0–9`, `A–Z`, `/`). Dadurch passt das Packungs-Etikett mit 14 Zeichen in Version 1 bei Fehlerkorrektur Q (Grenze: 16 Zeichen), der kleinsten und damit am gröbsten druckbaren Form. Eine Adresse (`https://…`) passt nicht und wäre an den Namen der Installation gebunden.
- **Lesen:** Leerraum am Rand entfernen, in Großbuchstaben wandeln, dann muss der ganze Inhalt passen:
  - `^STOWLY/P/([0-9A-HJKMNP-TV-Z]{5})$` ist eine Packung,
  - `^STOWLY/Z/([0-9A-F]{32})$` ist eine Zone (die 32 Zeichen werden zur UUID in kanonischer Schreibweise),
  - alles andere ist kein Stowly-Code. Die Korrektur verwechselter Zeichen (`O` zu `0`) gilt nur für die Eingabe von Hand, nicht für QR-Inhalte.
- **Scannen:** Der Scanner liest die Formate `qr_code`, `ean_13`, `ean_8` und `upc_a` (Namen der BarcodeDetector-API) und ordnet selbst ein: Etikett einer Packung, Etikett einer Zone, Produkt-Barcode oder unbekannt. Ein QR-Code ist nie ein Produkt-Barcode, ein Strichcode nie ein Etikett.
- **Mindestgröße im Bild:** Das Etikett einer Packung oder Zone zählt beim Scannen erst, wenn die Kante seines QR-Codes mindestens **7 %** der Kante des Auswertungsquadrats misst (benannte Konstante im Scanner, `MIN_LABEL_SIDE_RATIO = 0.07`). Gemessen wird der Code selbst (Mittel der vier Kanten aus den Eckpunkten der Erkennung), ohne Ruhezone. Ist ein Etikett erkannt, aber kleiner, bucht die App nichts, sondern zeigt „Näher ran". Für Produkt-Barcodes gilt die Grenze nicht. Herleitung: Der Code des Packungs-Etiketts ist 16 mm breit (3.2), der des Zonen-Etiketts knapp 20 mm. Das Auswertungsquadrat (80 % der kürzeren Bildseite) erfasst bei einer üblichen Hauptkamera (etwa 43° über die kürzere Seite) eine Fläche mit rund 0,63 × Abstand Kantenlänge. Ein Packungs-Etikett füllt damit bei 20 cm Abstand etwa 13 %, bei 30 cm 8,5 %, bei 36 cm 7 %, bei 60 cm 4 % und bei 1 m 2,5 % der Kante. Wer ein Etikett bewusst scannt, hält es näher als 30 cm; das Etikett im Regal dahinter ist weiter weg als 50 cm. Die Schwelle liegt dazwischen. Sie hängt vom Bildwinkel der Kamera ab und ist an echten Geräten zu bestätigen. Seit 0.8.0 lässt sich die Größe des Codes wählen (3.2, `module_px`), die Schwelle bleibt aber relativ: Ein Code von 10,7 mm zählt erst unter etwa 24 cm Abstand, einer von 42,7 mm schon aus knapp 1 m.
- Als Code: `packageQr`, `zoneQr`, `parseQr`, `classifyScan` in `web/src/contract/qr.ts`; `package_qr`, `zone_qr`, `parse_qr` in `server/stowly/contract/ids.py`. Gemeinsame Beispiele: [`vectors.json`](vectors.json).

## 3. Das Etikett

### 3.1 Material und Maße

- Vorgabe: Brother DK-Endlosrolle, 62 mm breit, auf 29 mm Länge geschnitten: Papier DK-22205 fürs Regal, Folie DK-22212 für den Gefrierschrank.
- Bei 300 dpi sind das **696 × 342 Pixel** (druckbare Breite × Länge), also etwa 58,9 × 29 mm Zeichenfläche. Die 62 mm liegen quer zur Laufrichtung, das Etikett wird im Querformat gelesen und nicht gedreht.
- Gedruckt wird rein schwarz-weiß (1 Bit), ohne Graustufen.
- **Papier-Katalog** (seit 0.5.0, `print/stowly_print/media.py`): Endlosrollen mit 18, 29, 38, 50, 54 und 62 mm, dazu gestanzte Etiketten bis 62 mm Breite (17 × 54 bis 62 × 100 mm). Die Kennung folgt Brother (`62`, `62x29`), die Werte der Tabelle von brother_ql_next: je Papier Art (`endless`, `die_cut`), Breite, bei gestanzten die Länge, dazu die druckbaren Punkte bei 300 dpi quer zur Laufrichtung und bei gestanzten in Laufrichtung. Gestanzte Etiketten sind in Laufrichtung kürzer bedruckbar, als sie lang sind (62 × 29 mm: 271 statt 342 Punkte). Auf Endlosrollen ist ein Etikett 25 bis 100 mm lang. Nicht im Katalog: Rollen über 62 mm, zweifarbige und runde Etiketten, die 12-mm-Rolle (darauf passt kein QR-Code mit 6 Punkten je Modul).
- **Ohne Drehung liegt das Etikett quer:** Ist es in Laufrichtung länger, als die Rolle breit ist, dreht der Renderer das Bild um 90° (Format 2, 3.4). Das betrifft etwa 29 mm endlos, 29 × 90 und 62 × 100 gestanzt und die 62-mm-Rolle ab einer Länge über 62 mm. Seit 0.8.0 lässt sich das Etikett zusätzlich um 90° drehen (`turned`, 3.2); dann steht es meist hochkant, etwa 25,9 × 50 mm auf der 29-mm-Rolle bei 50 mm Länge (Format 3, 3.4).

### 3.2 Aufbau

```
+--------------------------------------------------------------+
|  +-----------+   Basmati Reis                                |
|  |           |   1 kg · Kornhaus                             |
|  |    QR     |   MHD 25.03.2027                              |
|  |           |   -----------------------------------------   |
|  +-----------+   A2B3C                          13.11.2026   |
+--------------------------------------------------------------+
```

- Links der QR-Code in einem Feld von 24 mm. Module sind immer ganze Pixel: Bei 300 dpi ergibt das für das Packungs-Etikett 9 Pixel je Modul, der Code ohne Ruhezone ist 16 mm breit. Untergrenze sind 6 Pixel je Modul; darunter verweigert der Renderer.
- Rechts Produktname (bis zu zwei Zeilen, wird bei Bedarf kleiner), Packungsgröße und Marke, das MHD, darunter die ID groß in Festbreitenschrift und klein das Datum des Einlagerns.
- Das Zonen-Etikett zeigt links den QR-Code (27 mm), rechts groß den Namen der Zone und darunter „Lagerzone".

**Gestaltung** (seit 0.5.0; Drucker → „Etiketten gestalten"): Der Haushalt wählt ein Papier für alle Drucker (3.1) und je Etikettenart, Packung und Zone, eine Gestaltung (`LabelLayout`):

- **Länge**, nur auf Endlosrollen, 25 bis 100 mm; seit 0.8.0 dazu **um 90° drehen** (unten);
- **QR-Code** links oder rechts, seit 0.8.0 auch übereinander mit den Feldern; er ist immer drauf. Seine Größe: bis 0.7.x klein, mittel oder groß, seit 0.8.0 in Punkten je Modul (unten). Die kleinste scannt noch sicher (mindestens 6 Pixel je Modul);
- **Felder** von oben nach unten, je an oder aus, mit einer Schrift von 2,0 bis 12,0 mm (seit 0.8.0; bis 0.7.x klein, mittel oder groß), der Name mit 1 bis 3 Zeilen. Packung: Name, Größe · Marke, Größe allein, Marke allein, MHD, Einlagerdatum, Packungs-ID, Zone, eigener Text. Zone: Name, „Lagerzone", eigener Text. Stehen Packungs-ID und Einlagerdatum direkt nacheinander, teilen sie sich wie bisher die unterste Zeile;
- **Datum** lang (25.03.2027) oder kurz (25.03.27), ein **eigener Text** bis 40 Zeichen und eine **Trennlinie** über der untersten Zeile.

Die Anordnung übernimmt der Server (`server/stowly/labels.py`): QR-Code als Quadrat an der gewählten Seite, die Felder untereinander daneben (übereinander: in ihrer Spalte), Größen in festen Millimetern, auf jedem Papier dieselben. Er erzeugt daraus die Vorlagen (3.4) und verteilt sie über den Sync wie die mitgelieferten. Vor dem Speichern rendert er jede Vorlage mit Beispiel- und Grenzdaten, die Packungs-ID auch in der breitesten Form, die es in ihrer kleinsten Schrift gibt; passt etwas gar nicht, lehnt er mit einem Satz ab, statt ein unlesbares Etikett zu speichern. Ohne eigene Gestaltung gelten die mitgelieferten Vorlagen unverändert, mit demselben `hash`.

**Seit 0.8.0** (`LabelLayout.turned`, `LabelQr.side` = `stacked` mit `LabelQr.split`, `LabelQr.module_px`, `LabelField.size_mm`; wie die App sie anbietet: [`betrieb.md`](betrieb.md), 14.6):

- **Gedreht** (`turned`, in der App „Um 90° drehen“): um 90° gegenüber der Lage, die das Papier vorgibt; Breite und Höhe tauschen. Auf der 29-mm-Rolle wird bei 50 mm Länge aus 50 × 25,9 mm ein Hochformat von 25,9 × 50 mm, bei 27 mm Länge aus 25,9 × 26,9 mm ein Querformat von 26,9 × 25,9 mm; auf der 62-mm-Rolle bei 29 mm Länge sind es 29,0 × 58,9 mm. Gedreht ergibt immer Format 3 (3.4), auch auf der 62-mm-Rolle; drucken kann es erst ein Druckdienst ab 0.8.0 (4.1).
- **Übereinander** (`stacked`): Der QR-Code steht waagerecht in der Mitte, in der Spalte der Felder. Die ersten `split` Felder stehen darüber, die übrigen darunter. `null` oder 0: QR-Code oben, 0,5 mm vom Rand; mehr, als Felder da sind: unten; sonst so mittig, wie die Zeilen es zulassen. Die Felder nutzen die ganze Breite (je 0,5 mm Rand), mit 1,5 mm Abstand zum QR-Code. Ein eingeschalteter, aber leerer eigener Text zählt bei `split` mit. Bei `left` und `right` verwirft der Server `split`. In der App ist der QR-Code dafür eine eigene Zeile in der Liste der Felder, die mit den Pfeilen wandert.
- **Packungs-ID und Einlagerdatum** teilen sich übereinander eine Zeile nur auf derselben Seite des QR-Codes und nur, wenn das Datum in seiner kleinsten Schrift ungekürzt neben die ID passt (der Server misst es wie beim Rendern); sonst stehen sie untereinander. Auf 29 mm hochkant ist das meist so.
- **Trennlinie** übereinander: über der untersten Zeile der Felder unter dem QR-Code (gibt es dort keine, der Felder darüber), mit je 0,6 mm Abstand, und nur, wenn dort mindestens zwei Zeilen stehen. So steht sie nie direkt am QR-Code; bei nur einer Zeile entfällt sie, auch wenn sie eingeschaltet ist.
- **QR-Code in Punkten je Modul** (`module_px`, 6 bis 24, gilt statt `size`): Gedruckt wird genau diese Modulgröße, mit einer Ruhezone von 3 Modulen je Seite. Die App zeigt die Kante des Codes ohne Ruhezone in mm. Packung (21 Module): 10,7 mm bei 6 Punkten, 16,0 mm bei 9, 42,7 mm bei 24. Zone (29 Module): 14,7 mm bei 6, 46,7 mm bei 19; ab 20 Punkten passt eine Zone auf kein Papier. Wie groß es höchstens geht, hängt von Papier, Lage und Feldern ab; passt es nicht, lehnt der Server ab (`loc` `qr.module_px`). Kleiner als 6 Punkte geht absichtlich nicht: Aus der Nähe, die ein kleinerer Code bräuchte, stellt die Hauptkamera nicht scharf. Die Stufen von bis 0.7.x nennt `LABEL_QR_STAGE_MODULE_PX` (Packung 6, 9 und 11 Punkte, Zone 6, 7 und 8), ihr Feld samt Ruhezone `LABEL_QR_STAGE_MM`. Steht der Regler der App auf den Punkten einer Stufe, schickt sie die Stufe ohne `module_px`, aber nur, wo deren Feld passt; sonst `module_px` mit diesen Punkten. Nach einem anderen Papier, einer anderen Länge, Drehung oder Lage entscheidet sie neu. So bleibt die Vorlage aus 0.7.1, wo die Stufe passt, und auf 62 × 29 mm geht etwa das Packungs-Etikett mit 9 Punkten (16,0 mm).
- **Schrift in mm** (`size_mm`, 2,0 bis 12,0 mm, gilt statt `size`): Wird es eng, verkleinert der Server die Schrift in Schritten von 0,2 mm bis zu einer Untergrenze, die er aus den Stufen ableitet (nie unter 2,0 mm). Danach kürzt der Renderer Name und Nebenfelder mit „…“; Packungs-ID, MHD und Einlagerdatum kürzt er nie, dann lehnt der Server ab. Die Stufen nennt `LABEL_FONT_MM_STAGES` (etwa der Name auf dem Packungs-Etikett: 3,4, 4,2 und 5,2 mm).
- **Ablehnen:** Seit 0.8.0 schlägt der Satz nur vor, was wirklich hilft, etwa „Für so viele Felder ist das Etikett zu klein: ein Feld weglassen oder drehen und länger machen.“ Übereinander nennt er bei zu vielen Feldern „kleiner wählen“ nur, wenn alle Felder in der kleinsten Schrift passen, und „QR-Code kleiner wählen“, wenn ein kleinerer QR-Code hilft; hilft nur dieser, zeigt `loc` auf ihn (`qr.size` bzw. `qr.module_px`). Für Gestaltungen ohne die neuen Angaben sind Annahme, Ablehnung und `loc` wie in 0.7.1; ein Test hält die Vorlagen aus 0.7.1 fest.
- **Ein Server vor 0.8.0** kennt die neuen Felder nicht und lehnt eine Gestaltung damit ab; die App sagt dann „Das braucht Stowly 0.8.0 am Server. …“. Eine Gestaltung ohne die neuen Felder ergibt dieselben Vorlagen wie bisher.

### 3.3 Daten

Die App schickt dem Druckdienst **fertig formatierte Zeichenketten**: Der Pi hat keine Uhr und kennt keine Sprache. Leere Zeichenketten sind erlaubt; die Vorlage lässt die Zeile dann weg.

Packung (`PackageLabelData`, erzeugt von `packageLabelData()` in `web/src/contract/labels.ts`):

| Feld | Inhalt | Beispiel |
|---|---|---|
| `qr` | QR-Inhalt | `STOWLY/P/A2B3C` |
| `id` | Packungs-ID | `A2B3C` |
| `title` | Produktname; bei Platzhaltern der Barcode | `Basmati Reis` |
| `subtitle` | Packungsgröße und Marke, mit ` · ` verbunden; darf leer sein. Die Größe steht vorn, anders als in der App: Eine zu lange Zeile kürzt der Renderer am Ende, und das trifft dann die Marke (`labelSubtitle()`) | `1 kg · Kornhaus` |
| `best_before` | MHD als `TT.MM.JJJJ`; leer = keines | `25.03.2027` |
| `stored` | Tag des Einlagerns als `TT.MM.JJJJ` | `13.11.2026` |
| `zone` | Name der Zone. Seit 0.5.0 immer gefüllt (ob er gedruckt wird, entscheidet die Vorlage); ältere Apps schickten ihn nur bei mehr als einer Zone | `Keller` |
| `brand` | seit 0.5.0: Marke allein; darf leer sein | `Kornhaus` |
| `quantity` | seit 0.5.0: Packungsgröße allein; darf leer sein | `1 kg` |
| `best_before_short` | seit 0.5.0: MHD als `TT.MM.JJ`; leer = keines | `25.03.27` |
| `stored_short` | seit 0.5.0: Tag des Einlagerns als `TT.MM.JJ` | `13.11.26` |

Eine App vor 0.5.0 schickt die neuen Felder nicht; eine Vorlage, die sie nutzt, lässt die Zeile dann weg (`when`).

Zone (`ZoneLabelData`, erzeugt von `zoneLabelData()`): `qr`, `title` (Name der Zone), `subtitle` („Lagerzone").

### 3.4 Vorlage

Die Vorlage ist ein JSON-Objekt, das der Renderer deutet. **Sie reist mit jedem Auftrag**, damit ein Druckdienst ohne Netz nie aktualisiert werden muss, wenn sich das Etikett ändert.

- Die mitgelieferten Vorlagen liegen in `print/stowly_print/templates/` (`package-62x29.json`, `zone-62x29.json`).
- Der Server übernimmt sie beim Start in die Tabelle `label_templates` und verteilt sie über den Sync (`LabelTemplate { key: "package" | "zone", hash, body, updated_at }`). Ändert sich eine Vorlage, ändert sich ihr `hash` (16 Hex-Zeichen des SHA-256 über das kanonische JSON), und alle Geräte bekommen sie neu.
- **Die App reicht `body` unverändert als `template` weiter** und deutet es nicht. Für die App ist die Vorlage undurchsichtig.

Format (`"schema": 1`); alle Maße in Millimetern, Ursprung oben links:

```json
{
  "schema": 1,
  "name": "package-62x29",
  "media": { "width_mm": 62, "length_mm": 29 },
  "design": { "width_mm": 58.9, "height_mm": 29.0 },
  "elements": [
    { "type": "qr", "x": 0.5, "y": 2.5, "size": 24.0, "value": "{qr}", "ec": "Q", "quiet": 4, "min_module_px": 6 },
    { "type": "text", "x": 26.0, "y": 1.5, "w": 32.4, "h": 9.6, "value": "{title}", "font": "bold", "size": 4.2, "min_size": 3.0, "max_lines": 2 },
    { "type": "text", "x": 26.0, "y": 15.0, "w": 32.4, "h": 5.2, "value": "MHD {best_before}", "font": "bold", "size": 4.2, "when": "best_before" },
    { "type": "line", "x1": 26.0, "y1": 20.8, "x2": 58.4, "y2": 20.8, "width": 0.25 }
  ]
}
```

| Schlüssel | Bedeutung |
|---|---|
| `media` | Material, für das die Vorlage gedacht ist: Breite der Rolle und Schnittlänge |
| `design` | Zeichenfläche, auf die sich alle Koordinaten beziehen. Der Renderer skaliert sie gleichmäßig auf die druckbare Fläche des Druckers und zentriert sie. So passt dieselbe Vorlage auf jede Auflösung. |
| `elements` | Elemente in Zeichenreihenfolge |

Elemente:

| `type` | Felder | Verhalten |
|---|---|---|
| `text` | `x`, `y`, `w`, `h`, `value`, `font` (`regular`, `bold`, `mono`), `size`, `min_size` (= `size`), `max_lines` (1), `align` (`left`, `center`, `right`), `valign` (`top`, `middle`, `bottom`) | Der Text wird im Kasten umbrochen. Passt er nicht, wird die Schrift in Schritten von 0,2 mm bis `min_size` verkleinert; reicht das nicht, endet die letzte Zeile mit „…". `size` ist die Schriftgröße in mm. |
| `qr` | `x`, `y`, `size`, `value`, `ec` (`L`, `M`, `Q`, `H`; Vorgabe `Q`), `quiet` (Ruhezone in Modulen, Vorgabe 4), `min_module_px` (Vorgabe 6) | Kleinste Version, die den Inhalt bei mindestens `ec` fasst. Modulgröße = größte ganze Pixelzahl, mit der Code samt Ruhezone in das Feld passt; der Code wird im Feld zentriert. Unter `min_module_px` scheitert das Rendern (`render_failed`). |
| `line` | `x1`, `y1`, `x2`, `y2`, `width` | Linie, mindestens 1 Pixel breit |
| `rect` | `x`, `y`, `w`, `h`, `fill` (false), `stroke` (0,25) | Rechteck, gefüllt oder als Rahmen |

Für alle Elemente:

- `value` setzt Daten über `{feld}` ein. Fehlende Felder sind leer. Geschweifte Klammern im Text werden verdoppelt (`{{`).
- `when: "feld"` zeichnet das Element nur, wenn `data[feld]` nicht leer ist.
- Unbekannte Elementtypen und ein unbekanntes `schema` lehnt der Renderer ab (`render_failed`), statt zu raten.
- **Grenzen** (seit 0.5.0, gegen feindliche Vorlagen etwa aus einer gefälschten Sicherung): Ein Textkasten wird auf das Etikett beschnitten; liegt er ganz daneben, wird er nicht gezeichnet. `size` darf höchstens so groß sein, wie das Etikett hoch ist, zwischen `size` und `min_size` liegen höchstens 50 Schritte (10 mm), `max_lines` höchstens 20. Die Zeichenfläche (`design`) misst mindestens 1 mm je Seite. Rechtecke, Rahmen und Linien zeichnet der Renderer nur, soweit sie auf dem Etikett liegen; ein Rahmen ab der halben kleineren Seite füllt den Kasten. Ein QR-Code darf höchstens so groß sein wie die längere Seite des Etiketts. Je Etikett gibt es ein festes Rechenbudget; eine Vorlage, die es aufbraucht, endet als `render_failed` („Das Etikett ist zu aufwendig zu setzen …"). Gewöhnliche Etiketten brauchen davon einen kleinen Bruchteil. Scheitert die Schrift an einer einzelnen Größe, scheitert nur diese; die Schriftdatei bleibt.
- Schriften: die Familie DejaVu (frei lizenziert). `regular` ist `DejaVuSans.ttf`, `bold` ist `DejaVuSans-Bold.ttf`, `mono` ist `DejaVuSansMono-Bold.ttf`. Die drei Dateien liegen im Paket (`print/stowly_print/fonts/`): DejaVu 2.37, unverändert aus `dejavu-fonts-ttf-2.37.tar.bz2` von der Seite des Projekts, samt Lizenztext (`DejaVu-LICENSE.txt`); ein Test hält ihre Prüfsummen fest. Der Renderer sucht jede Datei zuerst dort, dann unter den Schriften des Systems (`/usr/share/fonts/truetype/dejavu/`, Debian-Paket `fonts-dejavu-core`). Das Container-Image und das Installationsskript des Pi installieren dieses Paket zusätzlich, als Rückfall; im Betrieb wird auf dem Pi nichts nachgeladen. Fehlt eine Datei an beiden Stellen, nimmt der Renderer die in Pillow eingebaute Schrift und meldet das im Log, statt zu scheitern. Welche Schrift für `regular`, `bold` und `mono` gilt, nennt der Druckdienst beim Start im Log. Zeichen, die eine Schrift nicht hat, schreibt der Renderer lesbar aus („ü" als „ue", „ß" als „ss"); das betrifft nur die eingebaute Schrift, DejaVu hat sie alle. Die Tests legen die Schriftquelle selbst fest, damit ihre Referenzbilder nicht davon abhängen, welche Schriften auf dem Rechner liegen; die Referenzbilder entstehen mit der eingebauten Schrift, zwei Tests messen die Vorlagen mit den mitgelieferten Dateien nach (ID und Einlagerdatum vollständig, in der Größe der Vorlage).
- Ein Renderer ohne Angabe eines Druckers (Vorschau am Server) rechnet mit der Vorgabe dieser Stufe: 62-mm-Rolle bei 300 dpi, also 696 Pixel druckbare Breite, Länge aus `media.length_mm` der Vorlage (342 Pixel).

**Format 2** (`"schema": 2`, seit 0.5.0) gilt für jedes Papier des Katalogs (3.1) und jede Drehung. Der Server erzeugt so die Vorlagen aus der Gestaltung des Haushalts (3.2), außer für die 62-mm-Endlosrolle bis 62 mm Länge: Die bleibt Format 1, damit auch ein Druckdienst vor 0.5.0 sie druckt. Alles wie Format 1, dazu:

```json
{
  "schema": 2,
  "name": "package",
  "media": { "id": "29", "kind": "endless", "width_mm": 29, "length_mm": 62 },
  "rotate": 90,
  "design": { "width_mm": 62.0, "height_mm": 25.9 },
  "elements": [ "… wie bei Format 1 …" ]
}
```

| Schlüssel | Bedeutung |
|---|---|
| `media.id` | Kennung im Papier-Katalog, wie bei Brother (`62`, `29`, `62x29`, `29x90`). Ein unbekanntes `id` lehnt der Renderer ab (`render_failed`). |
| `media.kind` | `endless` oder `die_cut` |
| `media.width_mm` | Breite der Rolle |
| `media.length_mm` | Länge des Etiketts in Laufrichtung: bei Endlosrollen aus der Gestaltung, bei gestanzten die des Etiketts |
| `rotate` | `0` oder `90`; `90` genau dann, wenn das Etikett in Laufrichtung länger ist, als die Rolle breit ist (`media.rotated()`). Die Leserichtung liegt dann längs zur Rolle. Passt `rotate` nicht zum Papier, lehnt der Renderer ab. |
| `design` | Zeichenfläche **in Leserichtung**, Koordinaten wie bei Format 1 |

- **Druckbare Fläche:** quer zur Laufrichtung `printable_width_px` des Papiers; in Laufrichtung bei Endlosrollen `mm_to_px(length_mm)` (abgerundet, 29 mm sind 342 Pixel), bei gestanzten `printable_length_px`. In Leserichtung ist die Fläche bei `rotate: 0` (quer × längs) breit × hoch, bei `rotate: 90` (längs × quer).
- **Rendern:** in Leserichtung, `design` gleichmäßig auf diese Fläche skaliert und zentriert, wie bei Format 1. Bei `rotate: 90` dreht der Druckweg das fertige Bild danach um 90° gegen den Uhrzeigersinn (Pillow `Image.Transpose.ROTATE_90`). Was an den Treiber geht (und was der Bild-Treiber ablegt), hat also immer quer × längs Pixel. `/v1/render` und die Vorschau am Server (`POST /api/labels/preview`) liefern das Bild ungedreht, so wie man es liest.
- **Papier je Auftrag:** Der Druckdienst druckt eine Vorlage im Format 2 genau für ihr Papier, auch gestanzt (Abschnitt 6). Die Vorlage gilt dabei mehr als `media` in der Konfiguration; die ist nur noch die Vorgabe für Vorlagen ohne Papier.
- **Format 1 mit Papier:** Erzeugt der Server eine Vorlage im Format 1 (62 mm endlos, nicht gedreht), nennt `media` zusätzlich `id` und `kind`. Ein Druckdienst vor 0.5.0 übergeht beides. Fehlen sie (die mitgelieferten Vorlagen), gilt die 62-mm-Endlosrolle (`DEFAULT_PAPER_ID`).

**Format 3** (`"schema": 3`, seit 0.8.0) ist Format 2 mit frei gewählter Drehung: `rotate` ist `0` oder `90`, gleich welches Papier. Der Server erzeugt es nur für gedrehte Gestaltungen (`LabelLayout.turned`, 3.2) und schreibt dann die Gegenrichtung zu der, die das Papier vorgibt: `rotate: 0`, wo Format 2 `90` verlangt, und umgekehrt. So wird etwa auf der 29-mm-Rolle bei 50 mm Länge aus 50 × 25,9 mm ein Hochformat von 25,9 × 50 mm. Alles andere wie Format 2; ein Druckdienst vor 0.8.0 kennt Format 3 nicht.

- **Wer was kann:** `ServiceHealth.template_schemas` nennt die Formate, die ein Druckdienst rendert (seit 0.5.0 `[1, 2]`, seit 0.8.0 `[1, 2, 3]`); fehlt die Angabe, kann er nur Format 1. Die App liest aus einer Vorlage nur `schema` und `media.id` und stellt ein Etikett, dessen Format der Dienst nicht kann, nicht zu (`outdated`, 4.1).

## 4. Etiketten des Haushalts (`PrintJob`)

Ob ein Etikett noch aussteht, sollen alle Geräte sehen. Deshalb ist jedes Etikett ein synchronisierter Datensatz. Seine `id` ist zugleich die Kennung des Auftrags beim Druckdienst.

| Feld | Bedeutung |
|---|---|
| `id` | UUID, vom Gerät erzeugt |
| `kind` | `package` oder `zone` |
| `package_id` / `zone_id` | worum es geht; genau eines ist gesetzt |
| `printer_id` | ausdrücklich gewählter Drucker oder `null` |
| `state` | siehe unten |
| `error` | Fehlercode bei `failed` |
| `boot_id` | `boot_id` des Druckdienstes, der den Auftrag angenommen hat |
| `device_id` | Gerät, das das Etikett angefordert hat |
| `created_at`, `updated_at` | |

Zustände:

| `state` | Bedeutung | Endzustand |
|---|---|---|
| `pending` | angefordert, noch bei keinem Druckdienst angekommen: „ausstehend" | nein |
| `queued` | vom Druckdienst angenommen, wartet | nein |
| `printing` | wird gedruckt | nein |
| `printed` | gedruckt und vom Gerät bestätigt, oder vom Anwender bestätigt | ja |
| `sent` | an den Drucker übertragen; der Transport kann nicht bestätigen | ja |
| `failed` | sicher nicht gedruckt | ja |
| `unknown` | Ausgang offen (Verbindung oder Strom mitten im Druck weg): Die App fragt „Wurde das Etikett gedruckt?" | bis zur Antwort |
| `cancelled` | vom Anwender verworfen | ja |

Regeln:

- **Anfordern:** Befehl `print.request`. Beim Einlagern fordert die App je Packung ein Etikett an, wenn die Geräte-Einstellung „Etiketten" an ist. **Etiketten gibt es nur, wenn der Haushalt mindestens einen Drucker hat:** Ohne Drucker fordert die App keine an, sonst würden beim Einrichten des ersten Druckers alte Etiketten nachgedruckt.
- **Entnommen vor dem Druck:** Wird eine Packung entnommen, solange ihr Etikett noch `pending` ist, verwirft die App es (`print.report` mit `cancelled`). Wiederherstellen holt es nicht zurück; ein neues Etikett fordert der Anwender ausdrücklich an.
- **Fortschritt:** Das Gerät, das zustellt, meldet mit `print.report`, was daraus geworden ist: `queued`, sobald der Dienst angenommen hat, und den Endzustand (4.1). Hängt der Drucker am Server, schreibt der Server den Zustand zusätzlich selbst fort (5.8), damit er auch ankommt, wenn das Gerät inzwischen offline ist. Es gilt die jeweils jüngste Meldung, und sie gilt als Ganzes: Sie ersetzt Zustand, `printer_id`, `boot_id` und `error` so, wie sie im Befehl stehen; was sie nicht nennt, ist danach `null` ([`sync-protokoll.md`](sync-protokoll.md), 6.6). Wer meldet, schickt also den Drucker und die `boot_id` jedes Mal mit. Ausnahme: Ein Zwischenstand (`queued`, `printing`) ändert nie ein Etikett, das schon einen Ausgang hat (`printed`, `sent`, `failed`, `unknown`) oder verworfen ist, gleich welchen Zeitpunkt er trägt; das gilt auch für das, was der Server selbst fortschreibt (5.8).
- **Ein neuer Versuch ist ein neues Etikett** mit neuer Kennung (`print.request`). Das alte bleibt, wie es ist. Ein Auftrag druckt nie zweimal.
- **Antwort auf die Nachfrage** bei `unknown`: „Ja" meldet `printed`, „Nein" meldet `failed` mit `error: "not_printed"`; danach bietet die App einen neuen Versuch an.
- **Welcher Drucker:** `PrintJob.printer_id`, sonst der Drucker der Zone (bei Packungen die Zone, in der die Packung jetzt liegt), sonst `HouseholdSettings.default_printer_id`. Ein gelöschter Drucker zählt auf jeder Stufe als nicht gesetzt. Gibt es keinen, bleibt das Etikett `pending`. Entschieden wird bei jedem Zustellversuch neu; als Code: `printerIdForJob` in `web/src/contract/labels.ts`.
- **Ausnahme: Was schon hinausging, bleibt bei seinem Drucker.** Ein Etikett, das das Gerät schon einmal abgeschickt hat (ohne Antwort, 5.4) oder das beim Dienst wartet, geht bei jedem weiteren Versuch an denselben Drucker, auch wenn sich die Zuordnung geändert hat oder er inzwischen gelöscht ist: Nur sein Dienst weiß, ob es gedruckt wurde. Antwortet ein gelöschter Drucker nicht mehr, lässt sich das Etikett verwerfen, auch ein wartendes; druckt es der Dienst später doch, ist das kein doppelter Druck.
- **Drucker löschen** (`printer.delete`) setzt `zones.printer_id` und `default_printer_id`, die auf ihn zeigten, auf `null`, im Server wie in der lokalen Vorwegnahme der App ([`sync-protokoll.md`](sync-protokoll.md), 6.6).
- Ein Etikett bleibt `pending`, solange es nachweislich bei keinem Druckdienst angekommen ist. Es wird später zugestellt (4.1).

### 4.1 Zustellen

**Wer:** Nur das Gerät, das ein Etikett angefordert hat (`device_id`), stellt es zu, an den Drucker am Server genauso wie an den Pi. Nur dieses Gerät weiß, ob es den Auftrag schon einmal abgeschickt hat; deshalb braucht „nie doppelt" keine Absprache zwischen Geräten. Alle anderen Geräte zeigen das Etikett an und können es verwerfen. Will jemand es an einem anderen Gerät drucken, wird das alte verworfen und ein neues angefordert (in der App ein Schritt: „hier drucken"). Die Gerätekennung wechselt mit jeder Anmeldung; Etiketten, die ein Gerät vor einer Sperre angefordert und schon abgeglichen hatte, gehören danach keinem angemeldeten Gerät mehr und bleiben stehen, bis jemand sie verwirft oder übernimmt.

**Wann:** nach dem Anfordern, nach jedem gelungenen Sync, beim Start der App, wenn sie wieder sichtbar wird, und auf Wunsch sofort. Solange eigene Etiketten ausstehen und die App sichtbar ist, versucht sie es von selbst erneut: nach 5, 15 und 60 Sekunden, danach alle 60 Sekunden. An einen Drucker am Server geht ein Etikett erst, wenn seine Anforderung abgeglichen ist (das Etikett also im Server existiert); an den Pi sofort, auch ohne Server. Verlangt der Anwender das Zustellen (`print.flush`) und wartet eine solche Anforderung noch in der Outbox, gleicht die App vorher ab; ebenso vor „Verbindung prüfen“ (`printers.probe`) bei einem Drucker am Server, den der Server noch nicht kennt (angelegt oder geändert, noch nicht abgeglichen). Auf diesen Abgleich wartet sie höchstens 10 Sekunden. Dauert er länger, läuft er weiter, und das Zustellen (oder die Abfrage) beginnt trotzdem: Was der Server dann noch nicht kennt, bleibt ausstehend und geht hinaus, sobald der Abgleich fertig ist, wie nach einem `404 not_found`; „Verbindung prüfen“ meldet dann `unknown_printer`.

**Wie**, je Drucker und Versuch:

1. Zustand abfragen (`GET /v1/health`, 5.5) und die `boot_id` merken. Ein Abruf gilt für den ganzen Versuch, nicht je Etikett.
2. Die Etiketten in der Reihenfolge ihrer Anforderung (`created_at`, dann `id`) nacheinander einreichen, nie nebeneinander: So kommen sie in der Reihenfolge der Packungen aus dem Drucker. Fordert die App mehrere Etiketten in einem Schritt an (Einlagern, Nachdruck), tragen sie dasselbe `created_at`; ihre Kennungen vergibt sie deshalb aufsteigend in der Reihenfolge der Packungen.
3. **Vor dem ersten Absenden** hält die App dauerhaft fest (lokale Datenbank, nicht im Sync): Kennung, Drucker, Adresse, die `boot_id` und den **Inhalt** des Auftrags (Vorlage und Daten). Jede Wiederholung schickt genau diesen Inhalt und genau diese `boot_id` wieder, auch wenn sich Produktname oder Vorlage inzwischen geändert haben oder der Dienst neu gestartet ist (5.4). Die Adresse ist nur Auskunft: Eine Wiederholung geht an die Adresse des Druckers, die gerade antwortet und sich ausweist; dass es derselbe Dienst im selben Lauf ist, sichern Nachweis und `boot_id`.
4. Das Ergebnis melden (`print.report`): `queued`, sobald der Dienst angenommen hat, und den Endzustand; jeweils mit `printer_id` (der Drucker, an den es ging) und `boot_id`. `printing` muss nicht eigens gemeldet werden.

Ein Versuch hat zwei Teile. Zuerst werden alle Drucker der Reihe nach bedient: einreichen, was aussteht, und einmal abfragen, was schon beim Dienst ist. Eingereicht wird mit `wait=5`, wenn die App von selbst zustellt (kommt der Endzustand gleich mit, genügt eine Meldung), und mit `wait=0` auf Wunsch des Anwenders: Dann wartet er auf den Bericht (`print.flush` erfüllt sich nach diesem Teil). Danach wird im Hintergrund nachgefragt (`wait=10`, höchstens 60 Sekunden je Drucker); will ein neuer Versuch zustellen, auch der eines anderen Tabs, bricht das Nachfragen ab und der neue fragt selbst wieder nach.

Die Daten des Etiketts entstehen beim ersten Absenden aus dem, was die App dann zeigt (`packageLabelData`, `zoneLabelData`). Seit 0.5.0 stehen alle Felder aus 3.3 immer drin; was gedruckt wird, entscheidet die Vorlage.

**Zu alter Druckdienst** (seit 0.5.0): Vor dem Einreichen vergleicht die App das Format der Vorlage (`schema`) mit `ServiceHealth.template_schemas` (5.5; fehlt die Angabe, kann der Dienst nur Format 1). Kann er es nicht, stellt sie das Etikett nicht zu: Es bleibt `pending`, mit dem Grund `outdated` („Der Druckdienst auf dem Pi ist zu alt für dieses Papier. Neu koppeln aktualisiert ihn."; seit 0.8.0 bei Format 3: „Der Druckdienst <Version> kann noch keine gedrehten Etiketten. Neu koppeln aktualisiert ihn.“). So wird nie auf falschem Papier und nie falsch gedreht gedruckt. Aus der Vorlage liest die App nur `schema` und `media.id`; sonst bleibt sie undurchsichtig. Der Notweg über die Seite des Druckdienstes (5.7) reicht die Vorlage weiter wie bisher; ein alter Dienst lehnt sie dort sichtbar ab (`render_failed`).

Ohne frische Antwort urteilt die App nach den Versionen, die sie kennt: der zuletzt gesehenen (`PrinterStatus.version`, seit 0.9.0) und der vom Koppeln. Kann eine davon das Format, gibt es keinen Hinweis. Sonst nennt sie die Version als „zuletzt bekannt“ und sagt dazu, dass einmal „Verbindung prüfen“ genügt, falls der Pi inzwischen neuer ist. Bis 0.8.0 galt allein die Version vom Koppeln, und der Hinweis kam nach einem Update des Pi mit jedem Neuladen wieder.

Was die Antwort des Dienstes für das Etikett heißt:

| Antwort | Etikett |
|---|---|
| 201 oder 200 mit `ServiceJob` | Zustand des Auftrags: `queued`/`printing` wird `queued`, ein Endzustand wird übernommen (`failed` mit `error.code`). Solange kein Endzustand da ist, fragt die App nach (`GET /v1/jobs/{id}?wait=10`), höchstens 60 Sekunden je Versuch; danach beim nächsten Versuch. |
| keine Antwort (Zeitüberschreitung, Abbruch) | bleibt, wie es ist. Der nächste Versuch schickt denselben Auftrag wieder (Schritt 3); der Dienst druckt ihn höchstens einmal. |
| 409 `boot_mismatch` | noch nie abgeschickt: mit der neuen `boot_id` einreichen. Schon einmal abgeschickt: `unknown`, die App fragt nach. |
| 409 `job_conflict` | der Dienst kennt die Kennung schon: dessen Zustand übernehmen (`GET /v1/jobs/{id}`) |
| 404 `unknown_printer`, 400 `invalid_request`, 422 `render_failed` | `failed` mit diesem Code |
| 401 `unauthorized` | bleibt `pending`. Am Pi stimmt das Token des Druckers nicht: Die App versucht es an diesem Drucker erst wieder, wenn er geändert wurde oder der Anwender es ausdrücklich verlangt. Am Server ist das Gerät abgemeldet. |
| 503 `queue_full`, 404 `not_found` und 409 `not_pending` (beide nur am Server, 5.8) | bleibt `pending`; die App gleicht ab und versucht es später. Antwortet schon die Abfrage des Zustands am Server mit einem Fehler (503, solange sein Druckdienst nicht läuft), nennt die App den Grund `unavailable`, nicht „Server nicht erreichbar“ |
| Dienst nicht erreichbar | bleibt `pending` |

Zeitgrenzen der App: Zustand 1,5 Sekunden, Einreichen 10 Sekunden, Nachfragen mit `wait=10` 15 Sekunden. Kann die Abfrage des Zustands die Nachfrage des Browsers nach dem lokalen Netzwerk auslösen (Erlaubnis noch offen, 5.6) und kommt der Versuch vom Anwender, bekommt sie bis zu 15 Sekunden, damit er die Nachfrage beantworten kann; alle Adressen eines Druckers zusammen höchstens 20 Sekunden.

**Fehlercodes eines Etiketts** (`PrintJob.error`): die Drucker-Codes aus 5.5 (`no_media`, `media_mismatch`, `cover_open`, `cutter_jam`, `overheated`, `busy`, `offline`, `config`, `unknown`), dazu `unknown_printer`, `invalid_request`, `render_failed`, `cancelled` (am Dienst verworfen), `interrupted` (bei `unknown`: mitten im Druck unterbrochen), `handoff` (bei `unknown`: an die Seite des Druckdienstes übergeben, 5.7) und `not_printed` (der Anwender hat auf die Nachfrage mit Nein geantwortet). Die Oberfläche hat zu jedem einen Satz und zeigt unbekannte Codes unverändert.

**Zustand des Druckers weiterreichen:** Nach einer gelungenen Abfrage eines direkten Druckers erzeugt die App `printer.report` mit `boot_id`, dem Zustand des angesprochenen Druckers (`status`), dem des Rechners (`host`) und seit 0.9.0 der Version des Dienstes (`version`). So sehen ihn auch die Geräte, die ihn selbst nicht erreichen. Wie oft:

- „Verbindung prüfen“: immer.
- Zustellen und Umschalten des WLANs: höchstens einmal je Minute und Drucker.
- Die leise Nachfrage (4.2): höchstens alle 15 Minuten, gleich, welches Gerät zuletzt gemeldet hat, und ohne eigenen Abgleich; der nächste nimmt sie mit.
- Hat sich etwas geändert, immer sofort: `boot_id`, `reachable`, `ready`, `media_detected`, `errors`, seit 0.9.0 auch eine andere Version als die zuletzt bekannte.
- Nie, solange der Drucker `busy` meldet (seit 0.9.0): „Beschäftigt“ gilt nur für den Augenblick und bliebe sonst bei allen stehen, bis wieder jemand den Drucker sieht.

Für Drucker am Server meldet kein Gerät; der Server schreibt selbst (5.8). Im Keller wartet die Meldung im Gerät, bis es den Server wieder erreicht. Erst dann sehen sie die anderen.

### 4.2 Nach dem Drucker sehen

Seit 0.9.0 fragt die App auch ohne Etikett leise nach, ob der Drucker da ist (`GET /v1/health`, nur lesend; `DeliveryEngine.look`, der Takt in `web/src/core/print/watch.ts`). Daraus entstehen das Drucker-Symbol neben der Wolke, die Zeile „Dieses Gerät: …“ auf der Karte des Druckers und die Meldung an den Server (4.1).

- **Anlässe:** Start der App, wieder sichtbar, geänderte Erlaubnis fürs lokale Netzwerk, der Server wird erreichbar oder ist es nicht mehr (daran merkt die App den Wechsel ins WLAN des Pi und zurück), ein Drucker ist neu oder hat andere Adressen, die Drucker-Seite öffnet sich. Antwortet dann ein Drucker nicht, den dieses Gerät in den letzten 7 Tagen erreicht hat, fragt sie nach 5 und nach 15 Sekunden noch einmal.
- **Takt:** dazu alle 5 Minuten, solange die App sichtbar ist, ohne Wiederholungen. Im Hintergrund und im Service Worker nie.
- **Wer gefragt wird:** alle Drucker gleichzeitig, neben dem Zustellen her. Ausgelassen wird, wer in der letzten Minute geantwortet hat, außer der Server wurde seitdem erreichbar oder fiel weg, oder die App kam seitdem wieder nach vorn (dann kann das WLAN ein anderes sein); bei Takt und Wiederholung auch ein direkter Drucker, den dieses Gerät 7 Tage lang nicht erreicht hat; und einer, der das Token abgelehnt hat (wie beim Zustellen).
- **Nie mit einer Frage des Browsers:** Ist die Erlaubnis noch offen (5.6), unterbleibt die Nachfrage. Gibt der Browser darüber keine Auskunft (Safari, ältere Firefox), fragt die App nur, wenn sie installiert läuft oder dieses Gerät den Drucker schon einmal erreicht hat.
- **Zeitgrenze:** 4 Sekunden je Drucker für alle Adressen zusammen. Zuerst kommt die Adresse des letzten Erfolgs, bei mehreren höchstens 2,5 Sekunden lang. Den zweiten Versuch ohne CORS (5.6) und Schlüsse auf Zertifikat oder gemischte Inhalte gibt es hier nicht.

Was dabei herauskommt, merkt sich jedes Gerät für sich (`PrinterContact` in `web/src/contract/core.ts`), bei jedem Kontakt, auch durch „Verbindung prüfen“, das Zustellen und das Umschalten des WLANs:

| `state` | Bedeutung |
|---|---|
| `ready` | Der Dienst hat geantwortet, der Drucker kann drucken; `busy` zählt mit. |
| `not_ready` | Der Dienst hat geantwortet, der Drucker druckt so nicht: aus, falsche Rolle, dem Dienst unbekannt, oder der Dienst ist zu alt für das Papier des Haushalts (`outdated`). |
| `unreachable` | Keine brauchbare Antwort. |
| `null` | In diesem Lauf noch nicht gefragt, oder der Browser müsste erst fragen. |

`reached_at` nennt die letzte Antwort an dieses Gerät. Es übersteht den Neustart, nicht das Abmelden. „Nicht erreichbar“ zeigt das Symbol nur, wenn dieses Gerät den Drucker in den letzten 7 Tagen erreicht hat, sonst „Zustand unbekannt“: Ein PC, der den Pi im Keller nie sieht, meldet keinen Fehler. Farbig wird das Symbol nur, wenn eigene Etiketten auf einen Drucker warten, der nicht bereit ist.

- **Das Symbol** (`web/src/features/printers/reach.ts`) steht für alle Drucker zusammen: Warten eigene Etiketten auf einen, der nicht bereit ist, zeigt es diesen, sonst den besten Zustand. Die Zahl daneben zählt nur Etiketten dieses Geräts, denen ein Drucker zugeteilt ist. Der Tooltip hat eine Zeile je Drucker; am Handy steht der Zustand als Text in der Menüzeile „Drucker“, solange keine Etiketten offen sind und er bekannt ist.
- **Die Karte** sagt in einer Zeile dasselbe in Worten: „Dieses Gerät: erreichbar und bereit.“, „… erreichbar, aber nicht bereit.“ (liegt es am Druckdienst, mit dem Grund; was dem Drucker fehlt, steht unter „Zuletzt gesehen“), „… gerade nicht erreichbar, zuletzt erreicht …“ oder „Dieses Gerät hat den Drucker noch nicht erreicht.“ Direkt nach „Verbindung prüfen“ fehlt die Zeile; dann gilt dessen Ergebnis. Es bleibt stehen, bis der Dienst diesem Gerät wieder antwortet und es anders steht (`state`, `problem` und `trouble`: was dem Drucker fehlt).

### Drucker (`Printer`) und ihr Zustand (`PrinterStatus`)

| Feld | Bedeutung |
|---|---|
| `id`, `name` | |
| `connection` | `server`: der Server steuert den Drucker. `direct`: das Gerät spricht selbst mit einem Druckdienst. Ändert sich nie. |
| `server` | nur bei `server`: `driver` (`brother_ql`, `image`), `model` (z. B. `QL-820NWB`), `address` (`tcp://192.168.1.60:9100`, `usb://04f9:209b`), `media` (Rollenkennung des Treibers, z. B. `62`). In dieser Stufe ist `media` immer `62` (62-mm-Endlosrolle). `model` ist die Bezeichnung, die der Treiber kennt; die App schlägt `QL-800`, `QL-810W` und `QL-820NWB` vor und lässt freie Eingabe zu. Passen Modell, Adresse oder Rolle nicht zum Treiber, bleibt der Drucker gespeichert und meldet den Fehler `config` (5.5). Beim Bild-Treiber sind `model` und `address` `null`. |
| `direct` | nur bei `direct`: `urls` (Adressen in der Reihenfolge der Versuche), `token`, `printer` (Name des Druckers im Druckdienst oder `null`) |
| `created_at`, `updated_at`, `deleted_at` | |

`PrinterStatus` hält je Drucker fest, was zuletzt gesehen wurde: `printer_id`, `observed_at`, `boot_id`, `status` (`DriverStatus`), `host` (`HostHealth`, nur beim Pi), seit 0.9.0 dazu `device_name` und `version`. `device_name` ist der Name des Geräts, das ihn gesehen hat, wie es jetzt heißt; `null` beim Drucker am Server und nach dem Zurückspielen einer Sicherung, die das Gerät nicht kennt. `version` ist die zuletzt bekannte Version des Druckdienstes, vom Koppeln oder aus einer Sichtung danach; `null` ohne Kopplung. Der Pi kann sich nicht selbst melden; **das Handy bringt seinen Zustand beim nächsten Sync mit** (Befehl `printer.report`). Die Karte zeigt deshalb „Zuletzt gesehen … durch „<Gerät>““, keinen Herzschlag. Ist der Stand älter als einen Tag, sagt das Kennzeichen „zuletzt …“ und verliert seine Farbe: Er ist dann eine Erinnerung, kein Urteil. Gemeldet wird nur, wenn der Dienst erreicht wurde; „nicht erreichbar" ist keine Meldung, sondern das Ausbleiben einer.

Das Token eines direkten Druckers steht im Sync, weil alle Geräte des Haushalts dort drucken sollen. Es steht nie im Ereignisprotokoll.

## 5. Protokoll des Druckdienstes

Dieselbe Schnittstelle am Server und am Pi. Datentypen: `print/stowly_print/model.py` (Quelle) und `ServiceJobRequest`, `ServiceJob`, `ServiceHealth`, `ServicePrinter`, `PrinterCapabilities`, `DriverStatus`, `HostHealth` in `web/src/contract/api.gen.ts`.

### 5.1 Adressen und Anmeldung

| | Server | Pi |
|---|---|---|
| Basis | `<Adresse der App>/print` | jede Adresse aus `Printer.direct.urls`, z. B. `https://192.168.1.20:8443` und `http://192.168.1.20:8080` (eigenes WLAN bis 0.7.x: `10.71.83.1`) |
| Token | das Geräte-Token | `Printer.direct.token` (fest, in der Konfiguration des Pi) |
| Lesende Aufrufe | brauchen das Token | offen |
| Schreibende Aufrufe | brauchen das Token | brauchen das Token |
| Name des Druckers im Auftrag (`printer`) | die `Printer.id`; ohne Angabe 404 `unknown_printer` | `Printer.direct.printer`, `null` = Standarddrucker des Dienstes (der erste in seiner Liste) |

Das Token kommt entweder als `Authorization: Bearer <token>` oder im JSON-Rumpf als `"token"`, am Server wie am Pi. Der Vergleich läuft in konstanter Zeit. Als schreibend gelten Einreichen, Verwerfen und die Vorschau (`/v1/render`: Rendern kostet Rechenzeit); lesend sind `/v1/health`, `/v1/printers`, `GET /v1/jobs/{id}` und `/v1/jobs/{id}/image`.

### 5.2 Ohne Vorabanfrage zum Pi

Eine HTTPS-Seite, die einen anderen Ursprung anspricht, löst bei `PUT`, `DELETE`, einem `Authorization`-Kopf oder `Content-Type: application/json` eine CORS-Vorabanfrage aus. Auf dem Weg vom Handy zum Pi ist jede zusätzliche Anfrage eine zusätzliche Fehlerquelle. Deshalb gilt für den Pi:

- **Lesende Aufrufe sind einfache `GET` ohne eigene Kopfzeilen** und brauchen kein Token. Was sie liefern, ist nicht geheim; Auftragskennungen sind nicht zu erraten.
- **Schreibende Aufrufe sind `POST` mit `Content-Type: text/plain`**, der Rumpf ist JSON und enthält das Token. Der Dienst liest den Rumpf immer als JSON, gleich welcher `Content-Type` gesetzt ist.
- Für andere Aufrufer (curl, der Server selbst) nimmt der Dienst dieselben Aufrufe auch als `PUT`/`DELETE` mit `Authorization`-Kopf an.
- Der Dienst antwortet mit `Access-Control-Allow-Origin` genau für die in seiner Konfiguration genannten Ursprünge der App (und `Vary: Origin`), beantwortet Vorabanfragen (`OPTIONS`) trotzdem korrekt und setzt dabei auch `Access-Control-Allow-Private-Network: true`.

### 5.3 Aufrufe

| Aufruf | Zweck | Antwort |
|---|---|---|
| `GET /v1/health?nonce=<n>&media=<Papier>` | Erreichbarkeit, `boot_id`, Zustand des Rechners, Drucker mit Zustand und eingelegter Rolle, Formate der Vorlage; `media` seit 0.5.0, optional (5.5) | 200 `ServiceHealth` |
| `GET /v1/printers` | Fähigkeiten und Zustand aller Drucker | 200 `{ "printers": ServicePrinter[] }` |
| `POST /v1/jobs/{id}?wait=<s>` (auch `PUT`) | Auftrag einreichen | 201 `ServiceJob` (neu) oder 200 `ServiceJob` (schon bekannt) |
| `GET /v1/jobs/{id}?wait=<s>` | Zustand eines Auftrags | 200 `ServiceJob`; 404 `not_found` |
| `POST /v1/jobs/{id}/cancel` (auch `DELETE /v1/jobs/{id}`) | Auftrag verwerfen, solange er wartet | 200 `ServiceJob` mit `state: "failed"`, `error.code: "cancelled"`; 409 `not_cancellable` |
| `POST /v1/render` | Vorschau: `{ template, data, printer? }` rendern, ohne zu drucken | 200 `image/png` in der Größe des Druckers; ohne `printer` am Pi für den Standarddrucker, am Server für die Vorgabe aus 3.4. Nennt die Vorlage ein Papier (Format 2, oder Format 1 mit `media.id`), in dessen Größe und in Leserichtung, ungedreht |
| `GET /v1/jobs/{id}/image` | das gerenderte Etikett eines Auftrags, nur beim Bild-Treiber | 200 `image/png`; 404 |
| `GET /p` | nur am Pi: Seite, die Aufträge selbst einreicht (5.7) | 200 `text/html` |
| `POST /v1/network` | nur am Pi, seit 0.8.0: WLAN umschalten oder die Reichweite im eigenen WLAN einstellen (unten) | 202 `NetworkInfo` (der Helfer führt den Auftrag aus) oder 200 `NetworkInfo` (nichts zu tun); 404 `not_found`, wo der Dienst nicht umschalten kann; 409 `network_conflict` |
| `POST /v1/network/setup` | nur am Pi und nur über HTTPS, seit 0.9.0: das eigene WLAN einrichten, ändern oder entfernen (unten) | 200 `NetworkInfo`, erst wenn gespeichert ist; 404 `not_found`, wo der Dienst es nicht kann; 409 `network_conflict` |

`wait` (0 bis 30 Sekunden, Vorgabe 0): Die Antwort wartet so lange auf einen Endzustand, beim Einreichen nach dem Annehmen. Gerendert wird schon beim Einreichen: Was sich nicht rendern lässt, wird nicht angenommen (422).

Die Liste der Drucker (`/v1/printers` und `printers` in `/v1/health`) hat eine feste Reihenfolge; am Pi ist der erste Eintrag der Standarddrucker. Ein Dienst merkt sich jeden Auftrag, den er in diesem Lauf gesehen hat, auch erledigte und verworfene (am Pi mindestens die letzten 10 000, am Server mindestens 90 Tage). Mehr als 100 wartende Aufträge nimmt er nicht an (`queue_full`).

Auftrag (`ServiceJobRequest`):

```json
{
  "token": "…",
  "printer": null,
  "template": { "schema": 1, "…": "…" },
  "data": { "qr": "STOWLY/P/A2B3C", "id": "A2B3C", "title": "Basmati Reis", "…": "…" },
  "copies": 1,
  "cut": true,
  "expect_boot_id": "c0ffee00-…"
}
```

Entweder `template` und `data` oder `png`: ein fertiges 1-Bit-PNG in exakt passender Größe, Base64, als Notausgang. `copies` 1 bis 20. Geprüft wird die Nutzlast von `JobRequest.from_dict`; unbekannte Schlüssel übergeht sie. Ein Rumpf über der Grenze (ein PNG-Auftrag samt Base64-Aufschlag) ist `invalid_request`.

Reihenfolge der Prüfungen beim Einreichen; die erste Verletzung bestimmt die Antwort:

1. Ein zu großer Rumpf (`invalid_request`), ohne ihn ganz zu lesen.
2. Anmeldung (`unauthorized`). Ohne gültiges Token erfährt der Aufrufer sonst nichts, auch nicht, dass der Rumpf kein JSON ist.
3. Form: Rumpf, `wait` und Kennung (`invalid_request`).
4. Lauf (`boot_mismatch`), dann die Kennung: schon bekannt mit gleichem Inhalt liefert den vorhandenen Zustand, mit anderem `job_conflict`.
5. Nur am Server: das Etikett (`not_found`, `not_pending`). Ein verworfenes Etikett meldet so `not_pending`, auch wenn sein Drucker inzwischen gelöscht ist.
6. Drucker (`unknown_printer`), Platz in der Warteschlange (`queue_full`), zuletzt das Rendern (`render_failed`).

Antwort (`ServiceJob`): `id`, `state` (`queued`, `printing`, `printed`, `sent`, `failed`, `unknown`), `printer`, `boot_id`, `error` (`{ code, message }` oder `null`), `position` (Platz in der Warteschlange, 0 = als Nächstes; sonst `null`).

Fehler haben denselben Rumpf wie am Server: `{ "error": { "code", "message", "details" } }`.

| HTTP | `code` | Wann |
|---|---|---|
| 400 | `invalid_request` | Nutzlast verletzt den Vertrag |
| 401 | `unauthorized` | Token fehlt oder ist falsch |
| 404 | `not_found` | Auftrag unbekannt; am Server auch: Es gibt kein Etikett mit dieser Kennung |
| 404 | `unknown_printer` | diesen Drucker hat der Dienst nicht |
| 409 | `job_conflict` | dieselbe Kennung mit anderem Inhalt |
| 409 | `boot_mismatch` | `expect_boot_id` passt nicht; `details.boot_id` nennt die aktuelle |
| 409 | `not_cancellable` | der Auftrag wartet nicht mehr |
| 409 | `not_pending` | nur am Server: Das Etikett ist laut Datenbestand verworfen oder schon erledigt |
| 409 | `network_conflict` | nur am Pi, seit 0.8.0 (`POST /v1/network`, seit 0.9.0 auch `/v1/network/setup`): Das WLAN lässt sich gerade nicht umschalten oder einrichten; `details.reason` nennt den Grund (unten) |
| 422 | `render_failed` | Vorlage oder Daten lassen sich nicht rendern |
| 503 | `queue_full` | zu viele wartende Aufträge |

**WLAN umschalten** (`POST /v1/network`, seit 0.8.0, nur am Pi; Anleitung: [`../pi/README.md`](../pi/README.md), Abschnitt 6). Rumpf (`NetworkRequest`) wie bei einem Auftrag: ein JSON-Objekt, gern als `text/plain`, mit dem Token im Rumpf oder als `Authorization: Bearer`. Darin `mode` (`home` = Heim-WLAN, `own` = eigenes WLAN) und `power` (`normal`, `medium`, `low`); was fehlt, bleibt. Der Dienst selbst hat keine Rechte: Er legt den Auftrag als eine Zeile nach `/run/stowly-print/`, und der WLAN-Helfer des Pi (`network.sh`, als root) prüft ihn, löscht ihn und führt ihn aus, einen Wechsel erst nach 3 Sekunden, damit die Antwort noch ankommt.

- 202 mit `NetworkInfo`: Der Auftrag liegt beim Helfer. `switching` ist nur bei einem Wechsel des Modus `true`; dann verschwindet der Pi kurz darauf aus diesem WLAN. 200: nichts zu tun.
- Die Reichweite gilt nur im eigenen WLAN, dort sofort; im Heim-WLAN bleibt sie gespeichert, bis der Pi wechselt.
- 400 `invalid_request`: kein Objekt, weder `mode` noch `power`, oder ein unbekannter Wert. 401 `unauthorized` wie bei Aufträgen.
- 404 `not_found` („Dieser Druckdienst kann das WLAN nicht umschalten.“), ohne Anmeldung: ein Druckdienst vor 0.8.0, der im Server, oder am Pi fehlt der Helfer. Dann fehlt auch `network` in `/v1/health` (5.5).
- 409 `network_conflict` mit `details.reason`: `not_set_up` (das eigene WLAN ist nicht eingerichtet), `switching` (ein Wechsel läuft schon oder ein Auftrag wartet), `unavailable` (der Auftrag ließ sich nicht ablegen, oder der Helfer hat einen älteren seit einer Minute nicht abgeholt; diesen verwirft der Pi dabei, ausgeführt wird er nicht mehr, und der nächste Versuch legt einen neuen ab).
- Wie der Wechsel ausging, zeigt `/v1/health` danach im anderen WLAN; scheiterte er, ist der Pi wieder im bisherigen, und `network.error` nennt den Grund.

**Eigenes WLAN einrichten** (`POST /v1/network/setup`, seit 0.9.0, nur am Pi; Anleitung: [`../pi/README.md`](../pi/README.md), Abschnitt 6). Rumpf (`NetworkSetup`) und Token wie beim Umschalten. Darin `ssid` (1 bis 32 Zeichen), `password` (8 bis 63 Zeichen, beide nur druckbares ASCII), `channel` (1 bis 13), `country` (zwei Großbuchstaben) und `remove` (`true` = entfernen; die übrigen Angaben zählen dann nicht).

- **Was fehlt, bleibt.** Beim ersten Einrichten sind `ssid` und `password` Pflicht; ohne weitere Angaben gelten Kanal 6 und Land `DE`. Was nur `access-point.sh` einstellt (`--hidden`, `--interface`, `--address`), bleibt dabei ebenfalls.
- **Umgeschaltet wird dabei nicht:** Der Pi bleibt im Heim-WLAN, bis ein `POST /v1/network` kommt.
- **Ablauf:** Der Dienst legt den Auftrag nach `/run/stowly-print/`, nur für ihn und root lesbar. Der WLAN-Helfer nimmt ihn, führt ihn mit der bisherigen Einrichtung zusammen, prüft und speichert, auch am Schreibschutz vorbei. Der Dienst antwortet, wenn der Helfer fertig ist, spätestens nach 30 Sekunden.
- **Das Passwort** nimmt der Dienst nur über HTTPS an und gibt es nie wieder heraus: Es steht in keiner Antwort, keiner Meldung und keinem Log, auch nicht in `/v1/health`. Am Pi liegt es, wie bei `access-point.sh`, in einer Datei, die nur root lesen darf.
- 200 mit `NetworkInfo`: gespeichert. `own_ssid` ist der neue Name, nach dem Entfernen `null`.
- 404 `not_found` wie beim Umschalten, ebenso von einem Druckdienst 0.8.0, der den Aufruf nicht kennt; `network.can_set_up` in `/v1/health` (5.5) sagt es vorher.
- 409 `network_conflict` mit `details.reason`:
  - `https_required`: Die Anfrage kam über http. Geprüft vor Token und Rumpf.
  - `own_active`: Der Pi ist gerade im eigenen WLAN; einrichten, ändern und entfernen geht nur im Heim-WLAN.
  - `switching`: Ein Wechsel läuft, oder ein Auftrag wartet.
  - `takeover_unfinished`: Es liegen noch Reste des eigenen WLANs aus 0.7 da; einmal `install.sh` oder `access-point.sh` räumt sie weg.
  - `setup_failed`: Der Helfer konnte nicht speichern; es gilt, was vorher galt.
  - `no_answer`: Der Helfer hat nicht rechtzeitig geantwortet. Ob gespeichert ist, zeigt `own_ssid` später.
  - `unavailable`: Der Auftrag ließ sich nicht ablegen, oder der Helfer hat ihn 30 Sekunden lang nicht abgeholt; dann nimmt der Dienst ihn zurück, und ausgeführt wird er nicht.
- 401 `unauthorized` wie bei Aufträgen. 400 `invalid_request`: nichts angegeben oder ein ungültiger Wert; die Meldung nennt das Feld, nie den Wert.
- Die App schickt den Auftrag nur an `https://`-Adressen des Druckers, nie als Ausweichweg über http, und wartet 40 Sekunden.

### 5.4 Nie doppelt drucken

- **Derselbe Auftrag noch einmal** (gleiche Kennung, gleicher Inhalt): Der Dienst druckt nicht, sondern liefert den vorhandenen Zustand. Der Inhalt ist `printer`, `template`, `data`, `png`, `copies`, `cut` (`JobRequest.content_hash`); `token` und `expect_boot_id` gehören nicht dazu. Gleiche Kennung mit anderem Inhalt: 409 `job_conflict`.
- **Verworfene Aufträge bleiben bekannt** (`failed` / `cancelled`), damit eine verspätete Wiederholung nicht doch noch druckt.
- **Neustart:** Am Server liegt der Auftragsspeicher in einer Datei. Wartende Aufträge laufen nach einem Neustart weiter; ein Auftrag, der beim Absturz gerade druckte, wird `unknown`. Auf dem Pi liegt der Speicher im RAM und stirbt mit dem Strom. Deshalb trägt jede Antwort eine **`boot_id`**: am Pi bei jedem Start neu, am Server dauerhaft dieselbe.
- **`expect_boot_id`:** Die App fragt vor dem Einreichen den Zustand ab (`/v1/health`) und schickt die dabei gesehene `boot_id` mit. Bei einer Wiederholung schickt sie die `boot_id`, die sie beim **ersten** Absenden festgehalten hat, nie eine neuere. Hat der Dienst inzwischen neu gestartet, antwortet er mit 409 `boot_mismatch` und nimmt nichts an.
  - Hatte die App den Auftrag bis dahin **noch nie abgeschickt**, reicht sie ihn mit der neuen `boot_id` ein.
  - Hatte sie ihn **schon einmal abgeschickt** und keine Antwort bekommen, weiß niemand, ob gedruckt wurde: Das Etikett wird `unknown`, die App fragt nach.
- **Abgeschickt ohne Antwort** (Zeitüberschreitung, Verbindungsabbruch): Die App schickt beim nächsten Versuch denselben Auftrag noch einmal, mit derselben Kennung, demselben Inhalt und derselben `expect_boot_id`. Läuft der Dienst noch im selben Lauf, liefert er den vorhandenen Zustand oder nimmt den Auftrag jetzt erst an; beides druckt höchstens einmal, auch wenn die erste Sendung verspätet doch noch ankommt. Läuft er in einem neuen Lauf: `boot_mismatch`, also `unknown`. Dasselbe gilt für ein Etikett, das beim Schließen der App `queued` war: Die App fragt beim nächsten Versuch nach (`GET /v1/jobs/{id}`); antwortet ein neuer Lauf oder kennt der Dienst den Auftrag nicht mehr, ist es `unknown`.
- **Der Inhalt bleibt derselbe:** Weil die App den Inhalt beim ersten Absenden festhält (4.1), führt eine Wiederholung nie zu `job_conflict`, auch wenn das Produkt inzwischen einen Namen bekommen hat.

### 5.5 Erreichbar und echt?

`GET /v1/health?nonce=<n>` mit einer frischen Zufallsfolge (16 bis 64 Zeichen aus `A–Z a–z 0–9 _ -`), Abbruch nach 1,5 Sekunden. Die Antwort enthält

```
proof = hex( HMAC-SHA256( Schlüssel = Token, Nachricht = nonce ) )
```

Die App rechnet nach (WebCrypto). So geht ein fremdes Gerät, das im falschen WLAN zufällig dieselbe Adresse hat, nicht als Drucker durch. Am Server entfällt die Prüfung: Dort bürgt die Verbindung selbst.

`ServiceHealth`: `app` (immer `"stowly-print"`), `version`, `protocol` (derzeit 1), `boot_id`, `uptime_s`, `proof`, `host` (`HostHealth` oder `null`), `printers`, seit 0.5.0 `template_schemas` (die Formate der Vorlage, die der Dienst rendert, 3.4; fehlt = `[1]`). Je Drucker (`ServicePrinter`) seit 0.5.0 `loaded`: die eingelegte Rolle (`ServicePaper`: `id` im Katalog oder `null`, `kind`, `width_mm`, `length_mm`), `null` = unbekannt.

Seit 0.8.0 außerdem:

- `certificate` (`CertificateInfo`): das Zertifikat, mit dem der Dienst HTTPS spricht. `origin` ist `stowly`, wenn es genau die Datei vom letzten Koppeln ist (ihre SHA-256 steht in `pairing.json`; bei einer `pairing.json` aus 0.7.x zählt der Ablauf), sonst `own`. Dazu `issuer` (Aussteller: CN, sonst O) und `not_after` (Ablauf, ISO 8601 in UTC), jeweils `null` = unbekannt. `certificate` ist `null` ohne HTTPS und bei einem älteren Dienst. Nur zur Anzeige: Welche Adressen es deckt und ob ein Gerät ihm traut, leitet die App daraus nicht ab.
- `network` (`NetworkInfo`), nur am Pi: `mode` (`home`, `own`), `address` (IPv4-Adresse an `wlan0` oder `null`), `own_ssid` (Name des eigenen WLANs; `null` = nicht eingerichtet, dann bietet die App kein Umschalten an, mit `can_set_up` aber das Einrichten), `can_set_up` (seit 0.9.0: Der Dienst nimmt `POST /v1/network/setup` an; fehlt die Angabe, ist es ein Druckdienst 0.8.0), `power` (`normal`, `medium`, `low`; gilt nur im eigenen WLAN), `switching` (ein Wechsel läuft), `persistent` (`false`: Der Modus gilt nur bis zum Ausschalten, weil die Karte sich nicht beschreiben ließ) und `error` (warum der letzte Wechsel scheiterte, nur einer der festen Sätze des Helfers; `null` = keiner). Den Namen des Heim-WLANs und Passwörter nennt der Pi nie: `/v1/health` ist ohne Token lesbar. `network` ist `null` beim Druckdienst im Server, bei einem älteren Dienst, ohne den WLAN-Helfer und wenn sich das WLAN nicht abfragen ließ.

`media=<Papier>` (seit 0.5.0, optional): Die App nennt das Papier des Haushalts. Dann vergleicht der Dienst die eingelegte Rolle damit statt mit `media` aus seiner Konfiguration und meldet bei einer anderen Rolle `media_mismatch`. Eine Kennung, die er nicht kennt, übergeht er. Ein Dienst vor 0.5.0 übergeht den Parameter ganz.

Was der Rechner ehrlich melden kann (`HostHealth`, jedes Feld darf `null` = unbekannt sein): `uptime_s`, `temperature_c`, `throttled`, `undervoltage` (auf der Pi-Zero-Reihe immer `null`, sie hat keinen Detektor), `storage_errors` und `storage_read_only` (nur Symptome der SD-Karte), `overlay_used_pct`, `memory_available_mb`.

Zustand eines Druckers (`DriverStatus`): `reachable`, `ready`, `media_detected` (jeweils `null` = lässt sich nicht feststellen), `errors` mit diesen Codes: `no_media`, `media_mismatch`, `cover_open`, `cutter_jam`, `overheated`, `busy`, `offline`, `config`, `unknown`. `config` heißt: Der Treiber kann mit den Angaben zum Drucker nichts anfangen (unbekanntes Modell, unlesbare Adresse, unbekannte Rolle, oder die Treiber-Bibliothek fehlt); der Drucker steht dann trotzdem in der Liste, mit `reachable: false`, damit die App den Grund zeigen kann. Ein Auftrag an ihn endet als `failed` mit `config`.

Die App prüft den Nachweis mit WebCrypto und braucht dafür wie für die Erlaubnis aus 5.6 einen sicheren Kontext: Über `http://<LAN-IP>` gibt es keinen Direktdruck, nur den Druck über den Server.

### 5.6 Der Weg vom Handy zum Pi

Die App versucht die Adressen aus `Printer.direct.urls` der Reihe nach. Vorgesehen sind zwei:

1. **HTTPS** mit einem Zertifikat auf die IP-Adresse des Pi, ausgestellt von einer Zertifizierungsstelle, der die Geräte vertrauen. Der robuste Weg für beide Plattformen, auf dem iPhone der einzige.
2. **HTTP** an die private IP-Adresse. Geht nur in Chrome ab 142 (Android und Desktop) über Local Network Access: Die App setzt `targetAddressSpace: "local"`, der Browser fragt einmal je Ursprung um Erlaubnis. Die erste Anfrage muss von einer Seite kommen, nicht vom Service Worker; die Nachfrage kann jederzeit kommen und abgelehnt werden.

Was die App dabei beachtet:

- **Nur von der Seite aus.** Aufrufe an einen direkten Drucker macht nie der Service Worker: Der Browser fragt nur dort um Erlaubnis, wo ein Fenster ist.
- **`targetAddressSpace`** setzt die App bei jeder Anfrage an einen direkten Drucker passend zur Adresse: `"loopback"` für 127.0.0.0/8, `[::1]` und `localhost` (Entwicklung), sonst `"local"`. Browser ohne Local Network Access übergehen die Angabe.
- **Die Nachfrage des Browsers** kann bei jeder Anfrage kommen, auch bei einer selbsttätigen im Hintergrund. Lehnt der Anwender ab, gilt der Drucker als nicht benutzbar (`permission`), bis er die Erlaubnis in den Einstellungen des Browsers erteilt; die App sagt, wo. Wo der Browser es anbietet, liest sie den Stand der Erlaubnis vorab (Permissions API, Namen `local-network` und `loopback-network`, in älteren Versionen `local-network-access`):
  - abgelehnt: Es geht keine Anfrage hinaus (`permission`).
  - noch offen: Eine Anfrage darf nur auf eine Handlung des Anwenders hin hinausgehen (`print.flush`, `printers.probe`, seit 0.8.0 auch die Prüfung der Einrichtung, ob dieses Gerät der CA von Stowly vertraut), denn sie kann die Nachfrage auslösen; dann bekommt sie mehr Zeit (4.1, Zeitgrenzen). Selbsttätig wartet die App. Ausnahme: Hat der Anwender unter „Sichere Verbindung“ einmal „Prüfen“ oder „Erneut prüfen“ getippt, prüft die Einrichtung danach jedes Mal von selbst, wenn die Seite wieder sichtbar wird, auch wenn der Browser noch fragen kann. Das gilt, bis der Anwender den Schritt verlässt. Kommt die App selbst aus dem lokalen Netzwerk, fragt der Browser nie und meldet trotzdem dauerhaft „noch offen“: Hat eine Anfrage auf Wunsch des Anwenders eine Antwort bekommen und steht die Erlaubnis danach weiter auf „noch offen“, merkt sich das Gerät diesen Adressraum und stellt dort von da an auch selbsttätig zu. Dasselbe lernt die Prüfung der Einrichtung; das Gelernte gilt für beide.
  - erteilt oder keine Auskunft: Die Anfrage läuft.
  - Ändert sich die Erlaubnis (der Anwender antwortet erst, nachdem die auslösende Anfrage aufgegeben hat), stellt die App sofort zu.
- **Fehlt der Ursprung der App in der Konfiguration des Dienstes,** scheitert die Anfrage für die App wie ein Netzfehler. Sie unterscheidet das durch eine zweite Anfrage ohne CORS (`mode: "no-cors"`): Kommt darauf eine Antwort, ist der Dienst da, lässt diese App aber nicht mitlesen (`blocked`).
- **Warum es scheitert** (seit 0.8.0): Den Grund eines Netzfehlers nennt kein Browser. Scheitert eine Adresse sofort und hat auch die Anfrage ohne CORS keine Antwort, nimmt die App, was naheliegt:
  - eine `https`-Adresse mit IP: `certificate`, „Dieses Gerät vertraut dem Zertifikat des Pi nicht, oder HTTPS am Pi ist aus.“ Nicht bei einem Namen (`stowly-pi.local`), dort kann es ebenso die Namensauflösung sein; und nicht, wenn an derselben IP eine andere Adresse ohne solchen Grund ebenso sofort scheiterte (dann ist der Pi dort gar nicht erreichbar).
  - eine `http`-Adresse aus einer Seite über HTTPS, solange der Browser keine Erlaubnis fürs lokale Netz kennt: `mixed_content`, „Der Browser sperrt die http-Adresse des Pi.“ Chrome ab 142 kennt sie und lässt solche Anfragen mit `targetAddressSpace` zu. Das zählt nur, wenn keine Adresse bis zur Zeitgrenze schwieg; sonst ist der Pi womöglich gar nicht da.
  - Bei mehreren Adressen gilt der Grund, der am meisten hilft: `permission`, dann was geantwortet hat (`blocked`, `not_verified`), dann `certificate`, dann `mixed_content`, zuletzt `unreachable`. Ohne Netz (`navigator.onLine` ist `false`) und solange eine Adresse auf die Nachfrage des Browsers wartet, bleibt es bei `unreachable`.
  - Bis 0.7.x sah ein Zertifikat, dem der Browser nicht traut, für die App aus wie „nicht erreichbar“.

Erreicht die App den Dienst auf keinem Weg, bleibt das Etikett `pending`.

Angesprochen wird der Pi immer über seine IP-Adresse, nie über einen Namen: In seinem WLAN gibt es keine Namensauflösung, auf die Verlass wäre.

### 5.7 Notweg: die Seite des Druckdienstes

Darf der Browser den Pi aus der App heraus nicht ansprechen (iPhone, wenn die installierte App das Zertifikat nicht annimmt), bleibt ein Weg von Hand: Die App öffnet eine Seite, die der Pi selbst ausliefert, und diese Seite reicht die Aufträge bei ihrem eigenen Ursprung ein. Dafür braucht es weder CORS noch eine Erlaubnis.

- Adresse: `<Basis>/p#<Nutzlast>`. Die App nimmt die erste Adresse aus `Printer.direct.urls`, die mit `http://` beginnt, sonst die erste. Die Nutzlast steht im Fragment und erreicht den Dienst nie als Teil der Adresse.
- Nutzlast: UTF-8-JSON, Base64 in der URL-Form (`-` und `_`, ohne `=`):

  ```json
  {
    "v": 1,
    "token": "…",
    "printer": null,
    "template": { "schema": 1, "…": "…" },
    "jobs": [ { "id": "3f2b8c1e-…", "data": { "qr": "STOWLY/P/A2B3C", "…": "…" } } ],
    "back": "https://stowly.home/drucker"
  }
  ```

  Höchstens 20 Aufträge je Aufruf, alle mit derselben Vorlage (Packungs- und Zonen-Etiketten getrennt). `back` ist die Adresse, zu der die Seite einen Verweis „Zurück zu Stowly" zeigt, oder `null`; angenommen werden nur `http:`- und `https:`-Adressen, und die Seite leitet nie von selbst weiter.
- Die Seite ist eine einzelne HTML-Datei ohne fremde Dateien. Sie zeigt, wie viele Etiketten sie drucken wird, wartet auf einen Tipp auf „Drucken", fragt dann den Zustand ab (`/v1/health`) und reicht die Aufträge in ihrer Reihenfolge ein (`POST /v1/jobs/{id}?wait=30`, mit der eben gesehenen `boot_id` als `expect_boot_id`). Zu jedem Etikett zeigt sie das Ergebnis im Klartext.
- Die Kennungen sind die der Etiketten. Ein zweiter Aufruf derselben Adresse druckt deshalb nichts doppelt, solange der Dienst im selben Lauf ist.
- In der App gelten die übergebenen Etiketten danach als `unknown` mit `error: "handoff"`: Sie erfährt den Ausgang nicht und fragt „Wurde das Etikett gedruckt?". Erreicht sie den Dienst später doch und kennt er den Auftrag, übernimmt sie dessen Ausgang (einen Zwischenstand nicht, 4).
- **Übergeben werden nur Etiketten, die die App noch nie abgeschickt hat.** Eines, das schon hinausging und auf eine Antwort wartet (5.4), bleibt `pending` und wird auf dem normalen Weg geklärt: Die Seite reichte es mit der `boot_id` ein, die sie selbst eben gesehen hat, und nach einem Neustart des Pi druckte es womöglich ein zweites Mal. Bleibt so nichts übrig, sagt die App das, statt eine leere Seite zu öffnen.

### 5.8 Der Druckdienst im Server

Der Server bindet denselben Dienst unter `/print` ein (`/print/v1/health` und so weiter). Was dort anders ist als am Pi:

- **Anmeldung:** Jeder Aufruf braucht das Geräte-Token (`Authorization: Bearer`), auch die lesenden. Fehler kommen im Format des Servers; 401 behandelt die App wie überall (das Gerät ist abgemeldet). CORS-Kopfzeilen und die Seite `/p` gibt es dort nicht.
- **Drucker:** alle nicht gelöschten `Printer` mit `connection = "server"`, unter ihrer `Printer.id` als Name. Ändert ein Sync-Befehl einen Drucker, gilt das für den nächsten Auftrag und die nächste Abfrage. Der Dienst hat keinen Standarddrucker. Hat der Haushalt eine eigene Gestaltung (3.2), ist deren Papier die Vorgabe dieser Drucker statt `media` aus ihrer Konfiguration (seit 0.5.0): Auch eine Abfrage ohne `?media=` vergleicht die eingelegte Rolle dann mit dem Papier, auf das gedruckt wird.
- **Nur bekannte Etiketten:** Ein Auftrag wird nur angenommen, wenn es ein Etikett (`PrintJob`) mit dieser Kennung gibt und es `pending` ist. Sonst 404 `not_found` (die Anforderung ist noch nicht abgeglichen) oder 409 `not_pending` (verworfen oder erledigt). Ein Auftrag, den der Dienst schon kennt, liefert wie immer seinen Zustand.
- **Zustand fortschreiben:** Mit dem Annehmen und bei jedem Wechsel schreibt der Server Zustand, `printer_id`, `boot_id` und `error` des Etiketts selbst (Regel in [`sync-protokoll.md`](sync-protokoll.md), 6.6), damit er auch ankommt, wenn das Gerät inzwischen offline ist. Das Gerät meldet trotzdem; beide Meldungen sagen dasselbe. Ein am Dienst verworfener Auftrag (`failed` mit `cancelled`) wird für das Etikett `cancelled` ohne Fehler, so wie es das Gerät meldet; ein unterbrochener `unknown` mit `interrupted`. Ein Zwischenstand ändert kein Etikett, das schon einen Ausgang hat (4).
- **Läuft der Druckdienst im Server nicht** (er ließ sich beim Start nicht einrichten, etwa weil sein Verzeichnis nicht beschreibbar ist), antwortet jeder Aufruf unter `/print` mit 503 `queue_full` und dem Grund im Klartext; der Rest des Servers läuft weiter. Die App lässt die Etiketten ausstehen und nennt den Grund `unavailable`.
- **Zustand der Drucker:** Der Server schreibt `PrinterStatus` seiner Drucker selbst: nach jedem Auftrag und bei jeder Abfrage durch eine App, höchstens einmal je Minute und Drucker, außer es hat sich etwas geändert. Wie die App (4.1) schreibt er `busy` seit 0.9.0 nie. `host` ist `null`.
- **Auftragsspeicher und `boot_id`** liegen in einer Datei im Datenverzeichnis und überleben den Neustart: Wartende Aufträge laufen weiter, einer, der beim Absturz gerade druckte, wird `unknown` (5.4).
- **Bild-Treiber:** schreibt je Auftrag ein PNG ins Datenverzeichnis; `GET /print/v1/jobs/{id}/image` liefert es. So lässt sich der ganze Weg ohne Drucker ansehen.

## 6. Treiber-Schnittstelle

Ein Treiber ist eine Druckersprache auf einem Transport (`print/stowly_print/drivers/base.py`):

```python
class Driver(Protocol):
    def capabilities(self) -> Capabilities: ...   # dpi, media, cutter, colors, status_query, confirms_print
    def status(self) -> DriverStatus: ...          # reachable, ready, media_detected, errors
    def print(self, image, cut=True) -> PrintOutcome: ...   # "printed" | "sent" | "failed"
```

- `capabilities()` spricht das Gerät nicht an: Der Renderer braucht die Werte auch, wenn der Drucker aus ist.
- `status()` wirft nicht; ein nicht erreichbares Gerät ist `reachable=False`. Kann der Treiber mit seiner Konfiguration nichts anfangen, meldet er `config` (5.5).
- **Papier je Auftrag** (seit 0.5.0): Ein Treiber, der das kann, bietet zusätzlich `for_paper(paper)` (derselbe Treiber für ein Papier aus dem Katalog: sein `print` druckt genau dafür und vergleicht vorher die eingelegte Rolle, sein `status` meldet `media_mismatch`, wenn die Rolle nicht passt oder das Modell das Papier nicht kann), `loaded` (die eingelegte Rolle der letzten Abfrage oder `None`) und `last_error`/`last_message` (Code und Satz, wenn `print` `failed` geliefert hat, etwa „Eingelegt: 62 mm endlos; das Etikett braucht 29 × 90 mm gestanzt."). Der Auftragsdienst fragt mit `getattr` danach; ein Treiber ohne druckt wie bisher auf dem Papier seiner Konfiguration. Den Zustand fragt der Dienst je Drucker höchstens einmal je 2 Sekunden vom Gerät ab (`probe()` liefert ein `Reading`), und jeder Vergleich mit einem Papier (`?media=`) rechnet aus derselben Antwort. Wer den Zustand fortschreibt (am Server `PrinterStatus`), erfährt nur den Vergleich mit dem Papier der Konfiguration; am Server ist das bei eigener Gestaltung das Papier des Haushalts (5.8). Brother über TCP 9100 hat keinen Abgleich der Rolle, nur die Prüfung des Modells. `media` in der Konfiguration ist nur noch die Vorgabe für Vorlagen ohne Papier; erlaubt ist jedes Papier des Katalogs, sonst `config`. Der Brother-Treiber druckt auch gestanzte Etiketten und lehnt Papier ab, das ein Modell nicht kann (der QL-570 kann alle des Katalogs; QL-500, -550, -560, -650TD und die großen QL-1050/1060N/1100 keine gestanzten unter 295 bzw. 301 druckbaren Punkten Länge, also nicht 62 × 29, 52 × 29, 54 × 29 und 23 × 23). Der Bild-Treiber meldet keine eingelegte Rolle und nie `media_mismatch`.
- `print()` bekommt ein 1-Bit-Bild in exakt passender Größe und blockiert, bis das Ergebnis feststeht. `printed` nur, wenn das Gerät bestätigt hat (Brother über USB); `sent`, wenn der Transport nur schreiben kann (Brother über TCP 9100); `failed`, wenn sicher nichts gedruckt wurde. Bricht der Vorgang mittendrin ab und ist der Ausgang offen, wirft die Methode: Der Auftrag wird `unknown`.
- Vorgesehene Treiber: `brother_ql` (über `brother_ql_next`, fest gepinnt und nur in diesem Modul importiert), `image` (schreibt PNG), später `zpl`.

Das Paket `stowly_print` darf weder FastAPI noch pydantic voraussetzen und muss unter Python 3.12 und 3.13 laufen: Auf dem Pi gibt es `pydantic-core` nicht als fertiges Paket. Der Dienst baut auf Starlette und uvicorn aus den Systempaketen von Raspberry Pi OS (Starlette 0.46); der Server bringt über FastAPI eine neuere Starlette mit. Verwendet werden darf nur, was es in beiden gibt.
