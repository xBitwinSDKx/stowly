import { ROUTES, useCore, useLive } from "@/contract";
import { useFeatures } from "@/app/features";
import { addProductToShopping, openItemFor } from "@/features/shopping/actions";
import { List, ListButton, ListLink } from "@/ui";
import { Dialog, useToast } from "@/ui/base";
import { AddToListIcon, CheckIcon, LayersIcon, PackagePlusIcon, PencilIcon, TrashIcon } from "@/ui/icons";

import type { StockDialogRequest } from "./dialogs";
import styles from "./dialogs.module.css";
import type { ProductGroup } from "./model";

export interface ProductMenuProps {
  /** Die Zeile beim Öffnen: So bleibt das Menü stehen, auch wenn sie dahinter verschwindet. */
  group: ProductGroup;
  /** Die Zeile, wie sie jetzt ist (mit den Filtern der Liste). */
  current: () => ProductGroup;
  /** Sind die Details der Zeile gerade aufgeklappt? */
  detailsOpen: boolean;
  onDetails: () => void;
  onOpen: (request: StockDialogRequest) => void;
  onClose: () => void;
}

/**
 * Das Menü „⋯“ einer Zeile der Bestandsliste am Handy: von unten eingeschoben wie das Hauptmenü, jeder
 * Eintrag mit dem Daumen erreichbar. „Löschen“ steht zuletzt; ob es fragt, entscheidet `useStockDialogs`.
 */
export function ProductMenu({ group, current, detailsOpen, onDetails, onOpen, onClose }: ProductMenuProps) {
  const core = useCore();
  const toast = useToast();
  const features = useFeatures();
  const items = useLive(core.data.shoppingItems);
  const { product } = group;
  const listed = product !== undefined && openItemFor(items, product.id) !== undefined;

  return (
    <Dialog open onClose={onClose} title={group.title} variant="sheet" size="sm">
      <div className={styles.form}>
        {group.subtitle !== "" ? <p className={styles.muted}>{group.subtitle}</p> : null}
        <List>
          <ListButton
            icon={<LayersIcon size={20} />}
            label={detailsOpen ? "Details ausblenden" : "Details zeigen"}
            onClick={() => {
              onClose();
              onDetails();
            }}
          />
          {product ? <ListButton icon={<PencilIcon size={20} />} label="Produkt bearbeiten" onClick={() => onOpen({ kind: "product", product_id: group.product_id })} /> : null}
          {product ? (
            <ListButton
              icon={<PackagePlusIcon size={20} />}
              label={group.count === 0 ? "Einlagern" : "Weitere einlagern"}
              onClick={() => onOpen({ kind: "store", product_id: group.product_id, zone_id: group.zone_ids.length === 1 ? group.zone_ids[0] : null })}
            />
          ) : null}
          {product && features.shopping ? (
            listed ? (
              <ListLink to={ROUTES.shopping} icon={<CheckIcon size={20} />} label="Steht auf der Einkaufsliste" onClick={onClose} />
            ) : (
              <ListButton
                icon={<AddToListIcon size={20} />}
                label="Auf die Einkaufsliste"
                onClick={() => {
                  onClose();
                  void addProductToShopping(core, toast, product);
                }}
              />
            )
          ) : null}
          {group.count > 0 ? (
            <ListButton
              icon={<TrashIcon size={20} />}
              tone="danger"
              label="Löschen"
              onClick={() =>
                onOpen({
                  kind: "remove",
                  verb: "delete",
                  package_ids: current().entries.map((entry) => entry.pkg.id),
                  selection: "none",
                })
              }
            />
          ) : null}
        </List>
      </div>
    </Dialog>
  );
}
