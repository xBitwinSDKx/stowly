/**
 * „Packungen bearbeiten" für sich, auch mit Packungen, die nicht aus einer Charge stammen: verschiedene
 * MHD auf einmal, Feld und Ankreuzfeld zugleich. Der Weg dorthin steht in StockPage.test.tsx.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { addDays, CoreProvider, formatDate, todayLocal, type Package } from "@/contract";
import { createMockCore, ZONE_IDS, type MockCore } from "@/mock";
import { ToastProvider } from "@/ui/base";

import { PackagesDialog } from "./PackagesDialog";
import { useStock } from "./useStock";

function Example({ ids, onClose }: { ids: readonly string[]; onClose: () => void }) {
  const stock = useStock();
  return stock.ready ? <PackagesDialog stock={stock} packageIds={ids} onClose={onClose} /> : null;
}

function packagesOf(core: MockCore, name: string): Package[] {
  const product = core.data.products.get()?.find((candidate) => candidate.name === name);
  return (core.data.packages.get() ?? []).filter((pkg) => pkg.product_id === product?.id);
}

/** Der Dialog für alle Packungen eines Produkts. */
async function openFor(name: string) {
  const core = createMockCore({ latency: 0 });
  await waitFor(() => expect(core.data.packages.get()).toBeDefined());
  const before = packagesOf(core, name);
  const update = vi.spyOn(core.stock, "update");
  const onClose = vi.fn();
  render(
    <CoreProvider core={core}>
      <ToastProvider>
        <Example ids={before.map((pkg) => pkg.id)} onClose={onClose} />
      </ToastProvider>
    </CoreProvider>,
  );
  const dialog = await screen.findByRole("dialog", { name: /^Packungen? bearbeiten$/ });
  return {
    core,
    before,
    update,
    onClose,
    dialog: within(dialog),
    field: within(dialog).getByLabelText("MHD"),
    save: () => userEvent.click(within(dialog).getByRole("button", { name: "Speichern" })),
  };
}

const today = todayLocal();

describe("Packungen mit verschiedenen MHD", () => {
  it("sagt es über dem Feld und ändert ohne Eingabe kein MHD", async () => {
    const { core, before, update, onClose, dialog, field, save } = await openFor("Passierte Tomaten");
    expect(new Set(before.map((pkg) => pkg.best_before)).size).toBe(2);
    expect(field).toHaveValue("");
    expect(field).toHaveAccessibleDescription("Bisher verschiedene MHD. Leer lassen = bleiben so.");
    expect(dialog.getByRole("checkbox", { name: "MHD entfernen" })).not.toBeChecked();

    await userEvent.selectOptions(dialog.getByLabelText("Zone"), "Kühlschrank");
    await save();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(update).toHaveBeenCalledExactlyOnceWith(before.map((pkg) => pkg.id).sort(), { zone_id: ZONE_IDS.fridge });
    const byId = (packages: Package[]) => Object.fromEntries(packages.map((pkg) => [pkg.id, pkg.best_before]));
    expect(byId(packagesOf(core, "Passierte Tomaten"))).toEqual(byId(before));
  });

  it("setzt ein eingegebenes Datum bei allen gewählten", async () => {
    const { core, before, field, save, onClose } = await openFor("Passierte Tomaten");
    await userEvent.type(field, "23,12,31");
    expect(field).toHaveAccessibleDescription(/^Verstanden: 23\.12\.2031/);
    await save();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(packagesOf(core, "Passierte Tomaten").map((pkg) => pkg.best_before)).toEqual(before.map(() => "2031-12-23"));
  });
});

describe("Feld und „MHD entfernen“ zugleich", () => {
  it("entfernt: Das Ankreuzfeld gilt, das Feld ist leer und gesperrt; ohne Haken steht die Eingabe wieder da", async () => {
    const { before, update, onClose, dialog, field, save } = await openFor("Kidneybohnen");
    await userEvent.type(field, "231231");
    const remove = dialog.getByRole("checkbox", { name: "MHD entfernen" });
    await userEvent.click(remove);
    expect(field).toHaveValue("");
    expect(field).toBeDisabled();
    expect(field).toHaveAccessibleDescription("Das MHD wird entfernt.");

    await userEvent.click(remove);
    expect(field).toHaveValue("231231");
    expect(field).toBeEnabled();
    expect(field).toHaveAccessibleDescription(/^Verstanden: 23\.12\.2031/);

    await userEvent.click(remove);
    await save();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(update).toHaveBeenCalledExactlyOnceWith(before.map((pkg) => pkg.id).sort(), { best_before: null });
  });

  it("entfernt auch, wenn im Feld etwas Unlesbares steht", async () => {
    const { update, onClose, dialog, field, save } = await openFor("Kidneybohnen");
    await userEvent.type(field, "4006381333931");
    await save();
    expect(field).toBeInvalid();
    expect(onClose).not.toHaveBeenCalled();

    await userEvent.click(dialog.getByRole("checkbox", { name: "MHD entfernen" }));
    await save();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(update).toHaveBeenCalledExactlyOnceWith(expect.any(Array), { best_before: null });
  });
});

describe("Nichts zu ändern", () => {
  it("bietet ohne MHD kein Entfernen an und speichert leer nichts", async () => {
    const { update, onClose, dialog, field, save } = await openFor("Apfelmus");
    expect(field).toHaveAccessibleDescription("Bisher kein MHD. Leer lassen = bleibt so.");
    expect(dialog.queryByRole("checkbox", { name: "MHD entfernen" })).not.toBeInTheDocument();
    await save();
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(update).not.toHaveBeenCalled();
  });

  it("speichert nichts, wenn das bisherige MHD noch einmal eingegeben wird", async () => {
    const { update, onClose, field, save } = await openFor("Kidneybohnen");
    const date = formatDate(addDays(today, 700));
    expect(field).toHaveAccessibleDescription(`Bisher ${date}. Leer lassen = bleibt so.`);
    await userEvent.type(field, date);
    await save();
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(update).not.toHaveBeenCalled();
  });
});
