/**
 * Etiketten gestalten auf der Attrappe (docs/plan-0.5.md, 1; seit 0.8.0 docs/plan-0.8.md, Teil 3):
 * Formular, Reihenfolge, entprellte Vorschau, Sätze des Servers, ohne Server, Probedruck und Hinweise je
 * Drucker; dazu Drehen, der QR-Code übereinander, Regler für Schrift und QR-Code, die Vorschau mit einer
 * echten Packung und was beim Speichern hinausgeht.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CoreError, ROUTES, type Core, type LabelDesign, type LabelPreview, type LabelPreviewInput, type LabelTemplatesInfo } from "@/contract";
import { App } from "@/app/App";
import { renderApp } from "@/app/render.test-setup";
import { createMockCore, MockScanPage, type MockCore, type MockOptions } from "@/mock";

/** Die Angaben seit 0.8.0: Bei der Vorgabe gehen sie nie hinaus. */
const SINCE_080 = /"(turned|module_px|split|size_mm)"/;

function mock(options: MockOptions = {}): MockCore {
  return createMockCore({ latency: 0, ...options });
}

function renderWith(core: Core): () => void {
  window.history.replaceState(null, "", ROUTES.labels);
  return render(<App core={core} scanPage={MockScanPage} />).unmount;
}

async function ready(): Promise<void> {
  await screen.findByRole("heading", { name: "Etiketten gestalten", level: 1 });
  await screen.findByLabelText("Papier für alle Drucker");
}

/** Die Zeilen in der Reihenfolge der Liste, eingeschaltete mit „+“; der QR-Code (bei „übereinander“) als „+qr“. */
function fieldOrder(): string[] {
  return within(screen.getByRole("list", { name: "Felder" }))
    .getAllByRole("listitem")
    .map((item) => (item.dataset.field === "qr" ? "+qr" : `${within(item).getByRole("switch").getAttribute("aria-checked") === "true" ? "+" : "-"}${item.dataset.field ?? ""}`));
}

/** Die Zeile eines Felds in der Liste. */
function fieldItem(field: string): HTMLElement {
  const item = screen.getByRole("list", { name: "Felder" }).querySelector<HTMLElement>(`[data-field="${field}"]`);
  if (!item) {
    throw new Error(`Keine Zeile für ${field}`);
  }
  return item;
}

function button(name: string): HTMLElement {
  return screen.getByRole("button", { name });
}

function slider(name: string): HTMLInputElement {
  return screen.getByRole("slider", { name }) as HTMLInputElement;
}

/** Zieht einen Regler auf einen Wert, wie die Hand es täte. */
function slide(name: string, value: number): void {
  fireEvent.change(slider(name), { target: { value: String(value) } });
}

function isLocked(element: HTMLElement): boolean {
  return element.hasAttribute("disabled") || element.getAttribute("aria-disabled") === "true";
}

async function choose(group: string, option: string): Promise<void> {
  await userEvent.click(within(screen.getByRole("radiogroup", { name: group })).getByRole("radio", { name: option }));
}

/** Ein Kern der Attrappe, der jede Vorschau festhält. */
function recording(base: MockCore): { core: Core; asked: LabelPreviewInput[] } {
  const asked: LabelPreviewInput[] = [];
  const core: Core = {
    ...base,
    labels: {
      ...base.labels,
      preview: (input) => {
        asked.push(input);
        return base.labels.preview(input);
      },
    },
  };
  return { core, asked };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Etiketten gestalten", () => {
  it("zeigt Papier, Reiter und die Felder der Gestaltung", async () => {
    renderApp({}, ROUTES.labels);
    await ready();
    expect(screen.getByLabelText("Papier für alle Drucker")).toHaveDisplayValue("62 mm endlos");
    expect(screen.getByLabelText("Länge in mm")).toHaveValue("29");
    expect(fieldOrder()).toEqual(["+title", "+subtitle", "+best_before", "+id", "+stored", "-quantity", "-brand", "-zone", "-text"]);
    // Der Name hat Zeilen, die anderen Felder nicht.
    expect(screen.getByLabelText("Zeilen: Produktname")).toHaveDisplayValue("2 Zeilen");
    expect(screen.queryByLabelText("Zeilen: MHD")).not.toBeInTheDocument();
    expect(screen.getByText("Es gelten die mitgelieferten Etiketten.")).toBeInTheDocument();

    // Der Reiter „Zone" zeigt die Felder eines Zonen-Etiketts.
    await choose("Etikettenart", "Zone");
    expect(fieldOrder()).toEqual(["+title", "+subtitle", "-text"]);
    expect(screen.getByRole("heading", { name: "Zonen-Etikett" })).toBeInTheDocument();
    // Ohne Datum auf dem Zonen-Etikett.
    expect(screen.queryByRole("radiogroup", { name: "Datum" })).not.toBeInTheDocument();
  });

  it("ordnet Felder mit Pfeilen, schaltet sie an und aus und speichert für den ganzen Haushalt", async () => {
    const core = renderApp({}, ROUTES.labels);
    const save = vi.spyOn(core.labels, "save");
    await ready();
    expect(isLocked(button("Speichern"))).toBe(true);

    await userEvent.click(button("Nach unten: Produktname"));
    expect(fieldOrder().slice(0, 2)).toEqual(["+subtitle", "+title"]);
    // Ganz oben gibt es kein „nach oben", ganz unten kein „nach unten".
    expect(isLocked(button("Nach oben: Größe · Marke"))).toBe(true);
    expect(isLocked(button("Nach unten: Eingelagert am"))).toBe(true);

    await userEvent.click(screen.getByRole("switch", { name: "Marke" }));
    expect(fieldOrder()).toContain("+brand");
    expect(fieldOrder().indexOf("+brand")).toBe(5);
    await userEvent.click(screen.getByRole("switch", { name: "MHD" }));
    expect(fieldOrder()).toContain("-best_before");
    await userEvent.click(button("Kleiner: Schrift: Packungs-ID"));
    await userEvent.selectOptions(screen.getByLabelText("Zeilen: Produktname"), "3 Zeilen");
    await choose("Lage des QR-Codes", "rechts");
    await choose("Datum", "kurz (25.03.27)");
    await userEvent.type(screen.getByLabelText("Inhalt des eigenen Texts"), "Vorrat Oma");

    await userEvent.click(button("Speichern"));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    const design = save.mock.calls[0]?.[0];
    expect(design?.package).toEqual({
      length_mm: 29,
      qr: { side: "right", size: "m" },
      fields: [
        { field: "subtitle", size: "m", lines: null },
        { field: "title", size: "m", lines: 3 },
        { field: "id", size: "m", lines: null, size_mm: 5.8 },
        { field: "stored", size: "s", lines: null },
        { field: "brand", size: "s", lines: null },
      ],
      date: "short",
      text: "Vorrat Oma",
      divider: true,
    });
    expect(await screen.findByText(/Gestaltung gespeichert\. Alle Geräte bekommen die neue Vorlage/)).toBeInTheDocument();
    expect(screen.getByText("Eigene Gestaltung des Haushalts.")).toBeInTheDocument();
    expect(isLocked(button("Speichern"))).toBe(true);
    // Der Server kennt sie jetzt.
    expect((await core.labels.design()).design.package.text).toBe("Vorrat Oma");
  });

  it("fragt die Länge nur bei Endlosrollen; gestanzte Etiketten haben ihre feste Länge", async () => {
    const core = renderApp({}, ROUTES.labels);
    const save = vi.spyOn(core.labels, "save");
    await ready();
    await userEvent.selectOptions(screen.getByLabelText("Papier für alle Drucker"), "62 × 29 mm gestanzt");
    expect(screen.queryByLabelText("Länge in mm")).not.toBeInTheDocument();
    expect(screen.getByText("Gestanzte Etiketten haben eine feste Länge.")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Papier für alle Drucker"), "29 mm endlos");
    expect(screen.getByLabelText("Länge in mm")).toHaveValue("29");
    await userEvent.click(button("Speichern"));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0]?.[0]).toMatchObject({ paper: "29", package: { length_mm: 29 }, zone: { length_mm: 29 } });
  });

  it("zeichnet die Vorschau erst 300 ms nach der letzten Änderung, höchstens zwei zugleich, mit Hinweisen", async () => {
    const base = mock();
    const asked: LabelPreviewInput[] = [];
    const answers: ((preview: LabelPreview) => void)[] = [];
    let open = 0;
    let mostOpen = 0;
    const core: Core = {
      ...base,
      labels: {
        ...base.labels,
        preview: (input) => {
          asked.push(input);
          open += 1;
          mostOpen = Math.max(mostOpen, open);
          return new Promise<LabelPreview>((resolve) => {
            answers.push((preview) => {
              open -= 1;
              resolve(preview);
            });
          });
        },
      },
    };
    const reply = (index: number, notes: string[] = []) => answers[index]?.({ png: "iVBORw0KGgo=", width_px: 696, height_px: 342, notes });
    renderWith(core);
    await ready();
    // Die erste Vorschau: eine echte Packung aus dem Bestand.
    await waitFor(() => expect(asked).toHaveLength(1));
    expect(asked[0]).toMatchObject({ kind: "package", paper: "62", data: { qr: expect.stringMatching(/^STOWLY\/P\//) } });

    // Schnelles Tippen: eine Anfrage, nach der letzten Änderung.
    await userEvent.type(screen.getByLabelText("Inhalt des eigenen Texts"), "Vorrat");
    await waitFor(() => expect(asked).toHaveLength(2));
    expect(asked[1]?.layout.text).toBe("Vorrat");
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(asked).toHaveLength(2);

    // Beide laufen noch: Die dritte wartet, bis eine fertig ist, und fragt dann nach dem neuesten Stand.
    await userEvent.type(screen.getByLabelText("Inhalt des eigenen Texts"), "!");
    await new Promise((resolve) => setTimeout(resolve, 400));
    await userEvent.type(screen.getByLabelText("Inhalt des eigenen Texts"), "?");
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(asked).toHaveLength(2);
    reply(0);
    await waitFor(() => expect(asked).toHaveLength(3));
    expect(asked[2]?.layout.text).toBe("Vorrat!?");
    expect(mostOpen).toBe(2);

    // Eine ältere Antwort überschreibt keine neuere; die Hinweise stehen unter der Vorschau.
    reply(2, ["Name auf 3,0 mm verkleinert und gekürzt."]);
    expect(await screen.findByRole("list", { name: "Hinweise zur Vorschau" })).toHaveTextContent("Name auf 3,0 mm verkleinert und gekürzt.");
    reply(1);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.getByRole("list", { name: "Hinweise zur Vorschau" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Vorschau des Packungs-Etiketts" })).toHaveAttribute("src", "data:image/png;base64,iVBORw0KGgo=");
    // Keine der Vorschauen trug die Angaben seit 0.8.0: Die Gestaltung ist die Vorgabe.
    expect(asked.map((input) => JSON.stringify(input.layout)).filter((layout) => SINCE_080.test(layout))).toEqual([]);
  });

  it("zeigt in der Vorschau eine echte Packung aus dem Bestand; das Beispiel bleibt wählbar", async () => {
    const base = mock();
    const { core, asked } = recording(base);
    renderWith(core);
    await ready();
    await waitFor(() => expect(asked).toHaveLength(1));
    const content = screen.getByLabelText("Inhalt der Vorschau");
    const chosen = (content as HTMLSelectElement).value;
    expect(chosen).not.toBe("");
    expect(within(content).getByRole("option", { selected: true })).not.toHaveTextContent("Beispiel mit langem Namen");
    // Die Daten der gewählten Packung, mit MHD, wie beim Drucken.
    const pkg = (await base.data.packages.get())?.find((candidate) => candidate.id === chosen);
    expect(pkg?.best_before).not.toBeNull();
    expect(asked[0]?.data).toMatchObject({ id: chosen, qr: `STOWLY/P/${chosen}` });
    expect(asked[0]?.data?.title).not.toBe("");

    // Das Beispiel mit langem Namen: ohne Daten, der Server nimmt sein eigenes.
    await userEvent.selectOptions(content, "Beispiel mit langem Namen");
    await waitFor(() => expect(asked).toHaveLength(2));
    expect(asked[1]?.data).toBeNull();

    // Die Zone zeigt eine echte Zone.
    await choose("Etikettenart", "Zone");
    await waitFor(() => expect(asked).toHaveLength(3));
    expect(asked[2]).toMatchObject({ kind: "zone", data: { subtitle: "Lagerzone", qr: expect.stringMatching(/^STOWLY\/Z\//) } });
  });

  it("beschriftet die Regler sichtbar und zeigt Schrift und QR-Code in mm", async () => {
    renderApp({}, ROUTES.labels);
    await ready();
    // Je Feld „Schrift“ mit dem Wert der Stufe, solange niemand den Regler bewegt.
    const title = fieldItem("title");
    expect(within(title).getByText("Schrift")).toBeInTheDocument();
    expect(within(title).getByText("4,2 mm")).toBeInTheDocument();
    expect(slider("Schrift: Produktname")).toHaveAttribute("aria-valuetext", "4,2 mm");
    expect(slider("Schrift: Produktname")).toHaveAttribute("min", "2");
    expect(slider("Schrift: Produktname")).toHaveAttribute("max", "12");
    expect(slider("Schrift: Packungs-ID")).toHaveAttribute("aria-valuetext", "6,0 mm");
    // Der QR-Code: „Lage“ und „Größe“, die Kante in mm; dazu, warum es nicht kleiner geht.
    expect(screen.getByText("Lage")).toBeInTheDocument();
    expect(screen.getByText("Größe")).toBeInTheDocument();
    expect(within(screen.getByRole("radiogroup", { name: "Lage des QR-Codes" })).getAllByRole("radio").map((radio) => radio.textContent)).toEqual(["links", "rechts", "übereinander"]);
    expect(slider("Größe des QR-Codes")).toHaveAttribute("aria-valuetext", "16,0 mm");
    expect(screen.getByText("Kleiner als 10,7 mm geht nicht: Aus der Nähe, die ein kleinerer Code bräuchte, stellt die Hauptkamera nicht scharf.")).toBeInTheDocument();
    // Auf 62 mm bei 29 mm Länge geht es von 10,7 bis 21,3 mm.
    expect(slider("Größe des QR-Codes")).toHaveAttribute("min", "6");
    expect(slider("Größe des QR-Codes")).toHaveAttribute("max", "12");
    slide("Größe des QR-Codes", 12);
    expect(slider("Größe des QR-Codes")).toHaveAttribute("aria-valuetext", "21,3 mm");
    expect(isLocked(button("Größer: Größe des QR-Codes"))).toBe(true);
    slide("Größe des QR-Codes", 6);
    expect(slider("Größe des QR-Codes")).toHaveAttribute("aria-valuetext", "10,7 mm");
    expect(isLocked(button("Kleiner: Größe des QR-Codes"))).toBe(true);
    // Das Zonen-Etikett hat einen größeren QR-Code (29 Module): kleiner als 14,7 mm geht dort nicht.
    await choose("Etikettenart", "Zone");
    expect(slider("Größe des QR-Codes")).toHaveAttribute("aria-valuetext", formatEdge(29 * 8));
    expect(screen.getByText(/^Kleiner als 14,7 mm geht nicht/)).toBeInTheDocument();
  });

  it("gilt als ungeändert, wenn ein Regler oder Schalter wieder auf der Vorgabe steht", async () => {
    const core = renderApp({}, ROUTES.labels);
    const save = vi.spyOn(core.labels, "save");
    await ready();
    // Die Antwort des Servers trägt die Vorgaben ausdrücklich; der Entwurf danach nicht.
    expect((await core.labels.design()).design.package).toMatchObject({ turned: false, qr: { module_px: null, split: null } });
    await userEvent.click(button("Größer: Schrift: Produktname"));
    expect(slider("Schrift: Produktname")).toHaveAttribute("aria-valuetext", "4,4 mm");
    expect(within(fieldItem("title")).getByText("4,4 mm")).toBeInTheDocument();
    expect(isLocked(button("Speichern"))).toBe(false);
    await userEvent.click(button("Kleiner: Schrift: Produktname"));
    expect(isLocked(button("Speichern"))).toBe(true);
    await userEvent.click(screen.getByRole("switch", { name: "Um 90° drehen" }));
    expect(isLocked(button("Speichern"))).toBe(false);
    await userEvent.click(screen.getByRole("switch", { name: "Um 90° drehen" }));
    expect(isLocked(button("Speichern"))).toBe(true);
    slide("Größe des QR-Codes", 7);
    expect(isLocked(button("Speichern"))).toBe(false);
    slide("Größe des QR-Codes", 9);
    expect(isLocked(button("Speichern"))).toBe(true);

    // Eine echte Änderung: Gespeichert wird ohne die Angaben, die ihrer Vorgabe gleichen.
    await userEvent.type(screen.getByLabelText("Inhalt des eigenen Texts"), "x");
    await userEvent.click(button("Speichern"));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(JSON.stringify(save.mock.calls[0]?.[0])).not.toMatch(SINCE_080);
  });

  it("dreht ein Etikett um 90°: Format 3, die Vorschau hochkant", async () => {
    const core = renderApp({}, ROUTES.labels);
    const save = vi.spyOn(core.labels, "save");
    await ready();
    const turn = screen.getByRole("switch", { name: "Um 90° drehen" });
    expect(turn).toHaveAttribute("aria-checked", "false");
    expect(screen.getByText("Gedreht steht es hochkant, 29 mm breit und 58,9 mm hoch.")).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: "Vorschau des Packungs-Etiketts" }, { timeout: 2000 })).toHaveAttribute("width", "696");

    await userEvent.click(turn);
    expect(turn).toHaveAttribute("aria-checked", "true");
    // Daneben bleibt hochkant kein Platz für die Felder: der Satz der Prüfung. Übereinander passt es.
    expect(await screen.findByText(/^Neben dem QR-Code bleibt zu wenig Platz für die Felder/, {}, { timeout: 2000 })).toBeInTheDocument();
    await choose("Lage des QR-Codes", "übereinander");
    await waitFor(() => expect(screen.getByRole("img", { name: "Vorschau des Packungs-Etiketts" })).toHaveAttribute("height", "696"), { timeout: 2000 });
    const image = screen.getByRole("img", { name: "Vorschau des Packungs-Etiketts" });
    expect(image).toHaveAttribute("width", "342");
    expect(image.closest("figure")).toHaveClass("portrait");

    await userEvent.click(button("Speichern"));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    const design = save.mock.calls[0]?.[0] as LabelDesign;
    expect(design.package).toMatchObject({ turned: true, qr: { side: "stacked", size: "m" } });
    // Der QR-Code steht oben: split 0 gilt wie null und geht nicht hinaus; die Zone bleibt ungedreht.
    expect("split" in design.package.qr).toBe(false);
    expect("turned" in design.zone).toBe(false);
    expect(await screen.findByText(/Gestaltung gespeichert/)).toBeInTheDocument();
    // Gedreht ergibt Vorlagen im Format 3.
    await expect.poll(async () => (await core.labels.templates()).schema).toBe(3);
  });

  it("lässt den QR-Code bei „übereinander“ mit den Pfeilen zwischen die Felder wandern", async () => {
    const core = renderApp({}, ROUTES.labels);
    const save = vi.spyOn(core.labels, "save");
    await ready();
    await choose("Lage des QR-Codes", "übereinander");
    // Der QR-Code ist eine Zeile der Liste, erst ganz oben.
    expect(fieldOrder().slice(0, 6)).toEqual(["+qr", "+title", "+subtitle", "+best_before", "+id", "+stored"]);
    expect(within(fieldItem("qr")).queryByRole("switch")).not.toBeInTheDocument();
    expect(isLocked(button("Nach oben: QR-Code"))).toBe(true);
    await userEvent.click(button("Nach unten: QR-Code"));
    await userEvent.click(button("Nach unten: QR-Code"));
    expect(fieldOrder().slice(0, 6)).toEqual(["+title", "+subtitle", "+qr", "+best_before", "+id", "+stored"]);
    // Ein Feld darüber geht aus: Der QR-Code bleibt unter dem übrigen.
    await userEvent.click(screen.getByRole("switch", { name: "Produktname" }));
    expect(fieldOrder().slice(0, 5)).toEqual(["+subtitle", "+qr", "+best_before", "+id", "+stored"]);
    // Ein Feld kommt dazu: ans Ende der Texte, der QR-Code bleibt, wo er ist.
    await userEvent.click(screen.getByRole("switch", { name: "Marke" }));
    expect(fieldOrder().slice(0, 6)).toEqual(["+subtitle", "+qr", "+best_before", "+id", "+stored", "+brand"]);
    // Ganz nach unten: Dort ist „nach unten“ gesperrt.
    for (let step = 0; step < 4; step += 1) {
      await userEvent.click(button("Nach unten: QR-Code"));
    }
    expect(fieldOrder().slice(0, 6)).toEqual(["+subtitle", "+best_before", "+id", "+stored", "+brand", "+qr"]);
    expect(isLocked(button("Nach unten: QR-Code"))).toBe(true);
    await userEvent.click(button("Nach oben: QR-Code"));
    await userEvent.click(button("Nach oben: QR-Code"));
    await userEvent.click(button("Nach oben: QR-Code"));

    // Gespeichert wird die Reihenfolge der Felder und, wie viele über dem QR-Code stehen (split).
    await userEvent.click(screen.getByRole("switch", { name: "Größe · Marke" }));
    await userEvent.click(screen.getByRole("switch", { name: "Marke" }));
    expect(fieldOrder().slice(0, 4)).toEqual(["+best_before", "+qr", "+id", "+stored"]);
    const length = screen.getByLabelText("Länge in mm");
    await userEvent.clear(length);
    await userEvent.type(length, "50");
    await userEvent.tab();
    slide("Größe des QR-Codes", 6);
    await userEvent.click(button("Speichern"));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    const sent = save.mock.calls[0]?.[0] as LabelDesign;
    expect(sent.package.fields.map((field) => field.field)).toEqual(["best_before", "id", "stored"]);
    expect(sent.package.qr).toEqual({ side: "stacked", size: "m", module_px: 6, split: 1 });
    expect(await screen.findByText(/Gestaltung gespeichert/)).toBeInTheDocument();
    expect((await core.labels.design()).design.package.qr).toEqual({ side: "stacked", size: "m", module_px: 6, split: 1 });

    // Zurück auf „links“: Der QR-Code verlässt die Liste, split gilt nicht mehr.
    await choose("Lage des QR-Codes", "links");
    expect(screen.getByRole("list", { name: "Felder" }).querySelector('[data-field="qr"]')).toBeNull();
    expect(screen.queryByRole("button", { name: "Nach unten: QR-Code" })).not.toBeInTheDocument();
  });

  it("zeigt den Satz des Servers, wenn die Gestaltung nicht passt: in der Vorschau und beim Speichern", async () => {
    renderApp({}, ROUTES.labels);
    await ready();
    // 25 mm lang, und alles groß: zu voll.
    const length = screen.getByLabelText("Länge in mm");
    await userEvent.clear(length);
    await userEvent.type(length, "25");
    await userEvent.tab();
    for (const name of ["Packungsgröße", "Marke", "Zone"]) {
      await userEvent.click(screen.getByRole("switch", { name }));
    }
    const sentence = "Für so viele Felder ist das Etikett zu kurz: ein Feld weglassen, kleiner wählen oder länger machen.";
    expect(await screen.findByText(sentence, {}, { timeout: 2000 })).toBeInTheDocument();
    await userEvent.click(button("Speichern"));
    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
    // Verwerfen holt den gespeicherten Stand zurück.
    await userEvent.click(button("Verwerfen"));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Länge in mm")).toHaveValue("29");
    expect(fieldOrder()).toEqual(["+title", "+subtitle", "+best_before", "+id", "+stored", "-quantity", "-brand", "-zone", "-text"]);
  });

  it("zeigt beim Papierwechsel, was nicht passt, und wechselt beim Speichern zur betroffenen Etikettenart", async () => {
    const core = renderApp({}, ROUTES.labels);
    await ready();
    // Auf 62 × 29 mm gestanzt sind knapp 23 mm bedruckbar: Das Feld der QR-Stufe der Vorgabe (24 mm) passt nicht. Der
    // Regler bleibt auf 16,0 mm, jetzt als module_px, und so passt der QR-Code; zu viel sind nur die Felder.
    await userEvent.selectOptions(screen.getByLabelText("Papier für alle Drucker"), "62 × 29 mm gestanzt");
    expect(slider("Größe des QR-Codes")).toHaveAttribute("aria-valuetext", "16,0 mm");
    const fieldsSentence = "Für so viele Felder ist das Etikett zu klein: ein Feld weglassen oder kleiner wählen.";
    expect(await screen.findByText(fieldsSentence, {}, { timeout: 2000 })).toBeInTheDocument();
    // Das alte Bild passt nicht mehr dazu: Es steht nicht mehr da.
    expect(screen.queryByRole("img", { name: "Vorschau des Packungs-Etiketts" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("switch", { name: "Größe · Marke" }));
    expect(await screen.findByRole("img", { name: "Vorschau des Packungs-Etiketts" }, { timeout: 2000 })).toBeInTheDocument();
    // Gespeichert wird beides: Am Zonen-Etikett ist der QR-Code auch mit den Punkten der Stufe zu groß. Die Seite wechselt dorthin.
    const qrSentence = "Der QR-Code ist für dieses Etikett zu groß: kleiner wählen oder ein größeres Papier nehmen.";
    await userEvent.click(button("Speichern"));
    expect(await screen.findByRole("alert")).toHaveTextContent(`Zonen-Etikett: ${qrSentence}`);
    expect(within(screen.getByRole("radiogroup", { name: "Etikettenart" })).getByRole("radio", { name: "Zone" })).toHaveAttribute("aria-checked", "true");
    slide("Größe des QR-Codes", 6);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await userEvent.click(button("Speichern"));
    expect(await screen.findByText(/Gestaltung gespeichert/)).toBeInTheDocument();
    expect((await core.labels.design()).design).toMatchObject({ paper: "62x29", package: { length_mm: null, qr: { size: "m", module_px: 9 } }, zone: { qr: { module_px: 6 } } });
  });

  it("lässt den QR-Regler beim Papierwechsel stehen: Hin und zurück ändert nichts, auf 62 × 29 mm gilt 16,0 mm als module_px", async () => {
    const { core, asked } = recording(mock());
    const save = vi.spyOn(core.labels, "save");
    renderWith(core);
    await ready();
    await waitFor(() => expect(asked).toHaveLength(1));
    const paperSelect = screen.getByLabelText("Papier für alle Drucker");
    // Hin und zurück: Auf 62 mm endlos passt die Stufe wieder, es ist wieder die Vorgabe.
    await userEvent.selectOptions(paperSelect, "62 × 29 mm gestanzt");
    await userEvent.selectOptions(paperSelect, "62 mm endlos");
    expect(isLocked(button("Speichern"))).toBe(true);
    await waitFor(() => expect(asked.length).toBeGreaterThan(1), { timeout: 2000 });
    expect(asked.filter((input) => input.paper === "62").map((input) => JSON.stringify(input.layout)).filter((layout) => SINCE_080.test(layout))).toEqual([]);

    // Auf 62 × 29 mm: Der Regler auf 8 und zurück auf 9 Punkte (16,0 mm) bleibt module_px; die Stufe passt dort nicht.
    await userEvent.selectOptions(paperSelect, "62 × 29 mm gestanzt");
    await userEvent.click(screen.getByRole("switch", { name: "Größe · Marke" }));
    slide("Größe des QR-Codes", 8);
    slide("Größe des QR-Codes", 9);
    expect(slider("Größe des QR-Codes")).toHaveAttribute("aria-valuetext", "16,0 mm");
    expect(await screen.findByRole("img", { name: "Vorschau des Packungs-Etiketts" }, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.queryByText(/^Der QR-Code ist für dieses Etikett zu groß/)).not.toBeInTheDocument();
    await userEvent.click(button("Speichern"));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0]?.[0].package.qr).toEqual({ side: "left", size: "m", module_px: 9 });
  });

  it("entscheidet nach Länge, Drehung und Lage neu, ob der QR-Regler die Stufe oder module_px meint", async () => {
    const { core, asked } = recording(mock());
    renderWith(core);
    await ready();
    await choose("Etikettenart", "Zone");
    await waitFor(() => expect(asked.at(-1)?.kind).toBe("zone"));
    const lastZoneQr = () => asked.filter((input) => input.kind === "zone").at(-1)?.layout.qr;
    const length = screen.getByLabelText("Länge in mm");
    // 25 mm lang: kürzer als das Feld der Stufe „groß“ (27 mm). Der Regler bleibt auf 19,6 mm, als module_px.
    await userEvent.clear(length);
    await userEvent.type(length, "25");
    await userEvent.tab();
    expect(slider("Größe des QR-Codes")).toHaveAttribute("aria-valuetext", formatEdge(29 * 8));
    await waitFor(() => expect(lastZoneQr()).toEqual({ side: "left", size: "l", module_px: 8 }), { timeout: 2000 });
    expect(await screen.findByRole("img", { name: "Vorschau des Zonen-Etiketts" }, { timeout: 2000 })).toBeInTheDocument();
    // 28 mm lang: Die Stufe passt wieder.
    await userEvent.clear(length);
    await userEvent.type(length, "28");
    await userEvent.tab();
    await waitFor(() => expect(lastZoneQr()).toEqual({ side: "left", size: "l" }), { timeout: 2000 });
    // Gedreht ist es 27,9 mm breit: Daneben fehlt der Rand an der Seite, übereinander passt die Stufe.
    await userEvent.click(screen.getByRole("switch", { name: "Um 90° drehen" }));
    await waitFor(() => expect(lastZoneQr()).toEqual({ side: "left", size: "l", module_px: 8 }), { timeout: 2000 });
    await choose("Lage des QR-Codes", "übereinander");
    await waitFor(() => expect(lastZoneQr()).toEqual({ side: "stacked", size: "l" }), { timeout: 2000 });
    expect(slider("Größe des QR-Codes")).toHaveAttribute("aria-valuetext", formatEdge(29 * 8));
  });

  it("bleibt ohne Server lesbar; Vorschau und Speichern brauchen ihn", async () => {
    const core = renderApp({}, ROUTES.labels);
    await ready();
    core.control.setOnline(false);
    expect(await screen.findByText("Ohne Verbindung zum Server")).toBeInTheDocument();
    await userEvent.click(button("Nach unten: Produktname"));
    expect(isLocked(button("Speichern"))).toBe(true);
    expect(screen.getByText("Speichern geht, sobald der Server wieder erreichbar ist.")).toBeInTheDocument();
    expect(screen.getByText("Die Vorschau zeichnet der Server, und der ist gerade nicht erreichbar.")).toBeInTheDocument();
    expect(isLocked(button("Auf Vorgabe zurücksetzen"))).toBe(true);
    // Der Server ist zurück: Speichern geht wieder, das Ungespeicherte ist noch da.
    core.control.setOnline(true);
    await waitFor(() => expect(isLocked(button("Speichern"))).toBe(false));
    expect(fieldOrder().slice(0, 2)).toEqual(["+subtitle", "+title"]);
  });

  it("behält eine ungespeicherte Änderung nur an einer neuen Angabe, wenn die Seite neu lädt", async () => {
    const core = mock();
    const design = vi.spyOn(core.labels, "design");
    const unmount = renderWith(core);
    await ready();
    unmount();
    // Ohne Server geöffnet: die zuletzt geladene Gestaltung, und der Versuch zu laden scheitert.
    core.control.setOnline(false);
    renderWith(core);
    await ready();
    await waitFor(() => expect(design).toHaveBeenCalledTimes(2));
    await userEvent.click(screen.getByRole("switch", { name: "Um 90° drehen" }));
    // Der Server ist zurück: Die Seite lädt neu, und das Drehen bleibt stehen.
    core.control.setOnline(true);
    await waitFor(() => expect(design).toHaveBeenCalledTimes(3));
    await waitFor(() => expect(isLocked(button("Speichern"))).toBe(false));
    expect(screen.getByRole("switch", { name: "Um 90° drehen" })).toHaveAttribute("aria-checked", "true");
  });

  it("sagt beim Öffnen ohne Server, wo die Gestaltung liegt, und nennt das Papier laut den Vorlagen", async () => {
    const core = renderApp({ scenarios: ["offline", "labels-die-cut"] }, ROUTES.labels);
    expect(await screen.findByText("Die Gestaltung liegt beim Server, und der ist gerade nicht erreichbar.")).toBeInTheDocument();
    expect(await screen.findByText(/Papier für alle Drucker laut den Vorlagen auf diesem Gerät: 62 × 29 mm gestanzt\./)).toBeInTheDocument();
    // Der Server ist zurück: Die Seite lädt von selbst.
    core.control.setOnline(true);
    await ready();
    expect(screen.getByLabelText("Papier für alle Drucker")).toHaveDisplayValue("62 × 29 mm gestanzt");
  });

  it("bietet den Probedruck erst an, wenn alles gespeichert und die neue Vorlage da ist, und nur für eine echte Packung", async () => {
    const base = mock();
    let synced: LabelTemplatesInfo | null = null;
    const core: Core = { ...base, labels: { ...base.labels, templates: async () => synced ?? base.labels.templates() } };
    const request = vi.spyOn(base.print, "requestPackageLabels");
    renderWith(core);
    await ready();
    // Die Vorschau zeigt von sich aus eine echte Packung: Probedruck geht.
    await waitFor(() => expect(isLocked(button("Probedruck"))).toBe(false));

    // Mit dem Beispiel nicht.
    const content = screen.getByLabelText("Inhalt der Vorschau");
    await userEvent.selectOptions(content, "Beispiel mit langem Namen");
    expect(isLocked(button("Probedruck"))).toBe(true);
    expect(screen.getByText("Für einen Probedruck oben eine Packung aus dem Bestand wählen.")).toBeInTheDocument();

    const option = within(content)
      .getAllByRole("option")
      .find((entry) => entry.textContent?.startsWith("Basmati Reis"));
    await userEvent.selectOptions(content, option?.getAttribute("value") ?? "");
    await waitFor(() => expect(isLocked(button("Probedruck"))).toBe(false));
    await userEvent.click(button("Probedruck"));
    await waitFor(() => expect(request).toHaveBeenCalledWith([option?.getAttribute("value")]));
    expect(await screen.findByText(/Probedruck angefordert/)).toBeInTheDocument();

    // Geändert: erst speichern.
    await userEvent.click(button("Nach unten: Produktname"));
    expect(isLocked(button("Probedruck"))).toBe(true);
    expect(screen.getByText("Probedruck geht nach dem Speichern.")).toBeInTheDocument();

    // Gespeichert, aber der Abgleich hat die neue Vorlage noch nicht gebracht.
    synced = await base.labels.templates();
    await userEvent.click(button("Speichern"));
    expect(await screen.findByText("Die neue Vorlage kommt mit dem nächsten Abgleich; danach geht der Probedruck.")).toBeInTheDocument();
    expect(isLocked(button("Probedruck"))).toBe(true);
    synced = null;
    await base.sync.now();
    await waitFor(() => expect(isLocked(button("Probedruck"))).toBe(false));
  });

  it("setzt auf die Vorgabe zurück, nach Rückfrage", async () => {
    const core = renderApp({ scenarios: ["labels-custom"] }, ROUTES.labels);
    await ready();
    expect(screen.getByLabelText("Länge in mm")).toHaveValue("50");
    expect(screen.getByText("Eigene Gestaltung des Haushalts.")).toBeInTheDocument();
    await userEvent.click(button("Auf Vorgabe zurücksetzen"));
    const dialog = screen.getByRole("dialog", { name: "Auf Vorgabe zurücksetzen?" });
    expect(dialog).toHaveTextContent("Die eigene Gestaltung geht dabei verloren.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Zurücksetzen" }));
    expect(await screen.findByText("Es gelten wieder die mitgelieferten Etiketten.")).toBeInTheDocument();
    expect(screen.getByLabelText("Länge in mm")).toHaveValue("29");
    expect((await core.labels.design()).is_default).toBe(true);
  });

  it("sagt je Drucker, wenn das Papier nicht passt: alter Druckdienst, andere Rolle", async () => {
    const core = renderApp({ scenarios: ["pi-outdated"] }, ROUTES.labels);
    await ready();
    expect(screen.getByLabelText("Papier für alle Drucker")).toHaveDisplayValue("29 mm endlos");
    const drucker = screen.getByRole("region", { name: "Drucker" });
    // Ohne frische Antwort derselbe Satz wie auf der Karte des Druckers …
    expect(drucker).toHaveTextContent("Keller (Pi): Der Druckdienst 0.4.0 (zuletzt bekannt) kann dieses Papier nicht. Neu koppeln aktualisiert ihn.");
    expect(within(drucker).getByRole("link", { name: "Zu den Druckern" })).toHaveAttribute("href", ROUTES.printers);
    // … und nach dem Prüfen, was der Druckdienst selbst gemeldet hat.
    core.control.setPiReachable(true);
    await userEvent.click(within(drucker).getByRole("button", { name: "Eingelegte Rollen prüfen" }));
    await waitFor(() => expect(drucker).toHaveTextContent("Keller (Pi): Der Druckdienst 0.4.0 kann nur 62 mm endlos. Neu koppeln aktualisiert ihn."));
    // Mit der 62-mm-Rolle bis 62 mm Länge kann es auch der alte Dienst: kein Hinweis.
    await userEvent.selectOptions(screen.getByLabelText("Papier für alle Drucker"), "62 mm endlos");
    expect(drucker).not.toHaveTextContent("Druckdienst 0.4.0");
  });

  it("warnt je Pi, der noch keine gedrehten Etiketten kann, und speichert trotzdem", async () => {
    const core = renderApp({ scenarios: ["pi-outdated"] }, ROUTES.labels);
    await ready();
    const drucker = screen.getByRole("region", { name: "Drucker" });
    await userEvent.click(screen.getByRole("switch", { name: "Um 90° drehen" }));
    expect(screen.getByText("Gedreht steht es hochkant, 25,9 mm breit und 50 mm hoch.")).toBeInTheDocument();
    expect(drucker).toHaveTextContent("Keller (Pi): Der Druckdienst 0.4.0 (zuletzt bekannt) kann noch keine gedrehten Etiketten. Neu koppeln aktualisiert ihn.");
    expect(drucker).not.toHaveTextContent("kann dieses Papier nicht");
    expect(within(drucker).getByRole("link", { name: "Zu den Druckern" })).toHaveAttribute("href", ROUTES.printers);
    // Gespeichert werden darf trotzdem: hochkant mit dem QR-Code über den Feldern.
    expect(isLocked(button("Speichern"))).toBe(false);
    await choose("Lage des QR-Codes", "übereinander");
    slide("Größe des QR-Codes", 6);
    await userEvent.click(button("Speichern"));
    expect(await screen.findByText(/Gestaltung gespeichert/)).toBeInTheDocument();
    expect((await core.labels.design()).design.package).toMatchObject({ turned: true, qr: { side: "stacked", module_px: 6 } });
    // Auch die 62-mm-Rolle braucht gedreht den neuen Druckdienst.
    await userEvent.selectOptions(screen.getByLabelText("Papier für alle Drucker"), "62 mm endlos");
    expect(drucker).toHaveTextContent("Der Druckdienst 0.4.0 (zuletzt bekannt) kann noch keine gedrehten Etiketten.");
  });

  it("warnt nicht vor einem Pi, den ein Gerät mit einem neueren Druckdienst gesehen hat als beim Koppeln", async () => {
    const base = mock({ scenarios: ["pi-outdated"] });
    const seen = base.data.printerStatus.get()?.map((entry) => ({ ...entry, version: "0.8.0" }));
    const load = vi.spyOn(base.setup, "load");
    renderWith({ ...base, data: { ...base.data, printerStatus: { get: () => seen, subscribe: () => () => undefined } } });
    await ready();
    // Erst mit der Kopplung (0.4.0) hätte die Seite etwas zu sagen.
    await waitFor(() => expect(load).toHaveBeenCalled());
    const status = await act(async () => load.mock.results.at(-1)?.value as ReturnType<Core["setup"]["load"]>);
    expect(status.paired_printers.map((entry) => entry.version)).toEqual(["0.4.0"]);
    expect(screen.getByRole("region", { name: "Drucker" })).not.toHaveTextContent("Druckdienst 0.4.0");
  });

  it("prüft auf Wunsch die eingelegten Rollen", async () => {
    const core = renderApp({ scenarios: ["labels-die-cut", "at-pi"] }, ROUTES.labels);
    const probe = vi.spyOn(core.printers, "probe");
    await ready();
    const drucker = screen.getByRole("region", { name: "Drucker" });
    expect(drucker).not.toHaveTextContent("Eingelegt ist");
    await userEvent.click(within(drucker).getByRole("button", { name: "Eingelegte Rollen prüfen" }));
    await waitFor(() => expect(drucker).toHaveTextContent("Keller (Pi): Eingelegt ist 62 mm endlos."));
    expect(probe).toHaveBeenCalledTimes(2);
    // Mit dem passenden Papier: alles gut.
    await userEvent.selectOptions(screen.getByLabelText("Papier für alle Drucker"), "62 mm endlos");
    expect(drucker).toHaveTextContent("Die geprüften Drucker passen zu diesem Papier.");
  });

  it("meldet einen Fehler beim Laden mit dem Satz des Kerns", async () => {
    const base = mock();
    const core: Core = {
      ...base,
      labels: {
        ...base.labels,
        design: async () => {
          throw new CoreError("not_supported", "Dieser Server kennt die Gestaltung noch nicht.");
        },
      },
    };
    renderWith(core);
    expect(await screen.findByText("Dieser Server kennt die Gestaltung noch nicht.")).toBeInTheDocument();
  });
});

/** Die Kante eines QR-Codes aus seinen Punkten, wie die Seite sie zeigt. */
function formatEdge(points: number): string {
  return `${((points * 25.4) / 300).toLocaleString("de-DE", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} mm`;
}
