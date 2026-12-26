/**
 * Hinweise auf Rückrufe ausblenden und wieder zeigen (`Core.recalls`, docs/sync-protokoll.md 6.6).
 *
 * Die Hinweise selbst kommen nur vom Server (docs/integrationen.md, Abschnitt 15): Der Kern vergleicht nichts,
 * auch nicht eben Eingelagertes. Was sie an einem Hinweis nicht ändert, schickt die Methode nicht mit; bleibt
 * nichts übrig, entsteht kein Befehl (Regel 7 in src/contract/core.ts). Einen Hinweis, den der Server über der Grenze
 * von 20 gerade weglässt, holt sie trotzdem zurück (`recallChanges`).
 */
import type { RecallsApi } from "@/contract/core";
import { checkRecallDismiss } from "@/contract/input";
import { recallChanges } from "@/contract/recalls";

import type { CoreRuntime } from "./runtime";

export function createRecallsApi(runtime: CoreRuntime): RecallsApi {
  return {
    dismiss(key, packageIds, dismissed) {
      return runtime.change((mutation) => {
        const packages = recallChanges(mutation.draft.recalls, key, checkRecallDismiss(key, packageIds), dismissed);
        if (packages.length > 0) {
          mutation.emit({ type: "recall.dismiss", key, package_ids: packages, dismissed });
        }
      });
    },
  };
}
