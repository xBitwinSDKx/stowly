import { useCallback, useContext, useEffect, useState, type ReactNode } from "react";

import { isCoreError, useCore, useLive, type ReadToken } from "@/contract";
import { ConfirmDialog, errorText, plural } from "@/ui";

import { LogoutContext } from "./logout-context";

/** „A“, „B“ und „C“. */
function quotedNames(names: readonly string[]): string {
  const quoted = names.map((name) => `„${name}“`);
  return quoted.length > 1 ? `${quoted.slice(0, -1).join(", ")} und ${quoted.at(-1) ?? ""}` : quoted.join("");
}

/**
 * Seit 0.8.0: was die Rückfrage über die Zugänge für andere Programme sagt, die auf diesem Gerät
 * angelegt wurden. Mit dem Abmelden geht das Geräte-Token, und ohne Token lässt sich hier kein Zugang
 * mehr löschen; deshalb nennt sie auch den Weg über ein anderes Gerät.
 */
function ownTokensText(tokens: readonly ReadToken[]): string {
  const names = quotedNames(tokens.map((token) => token.name));
  return tokens.length === 1
    ? `Auf diesem Gerät wurde ein Zugang für andere Programme angelegt: ${names}. Er gilt auch nach dem Abmelden weiter; löschen lässt er sich unter „Zugänge für andere Programme“, jetzt oder später von einem anderen Gerät aus.`
    : `Auf diesem Gerät wurden ${plural(tokens.length, "Zugang", "Zugänge")} für andere Programme angelegt: ${names}. Sie gelten auch nach dem Abmelden weiter; löschen lassen sie sich unter „Zugänge für andere Programme“, jetzt oder später von einem anderen Gerät aus.`;
}

/**
 * Stellt `useLogout()` bereit und zeichnet die Rückfrage dazu.
 *
 * Abmelden löscht die lokale Kopie, deshalb wird immer nachgefragt. Liegen ungesendete
 * Änderungen vor (laut Sync-Zustand oder weil der Kern `pending_changes` meldet), sagt die
 * Rückfrage das ausdrücklich; erst nach dieser Bestätigung wird mit `discard_pending` abgemeldet.
 *
 * Seit 0.8.0 nennt sie auch die Zugänge für andere Programme, die dieses Gerät angelegt hat
 * (`created_by_id`): Sie gelten weiter, und abgemeldet kann das Gerät sie nicht mehr löschen. Die
 * Rückfrage lädt sie beim Öffnen. Ließen sie sich nicht laden (ohne Server, Server vor 0.8.0) oder
 * gibt es keine, fragt sie wie bisher.
 */
export function LogoutProvider({ children }: { children: ReactNode }) {
  const core = useCore();
  const status = useLive(core.sync.status);
  const session = useLive(core.session.state);
  const deviceId = session?.status === "signed_in" ? session.device.id : null;
  const [open, setOpen] = useState(false);
  /** Vom Kern gemeldete Zahl, falls er `pending_changes` geworfen hat. */
  const [reported, setReported] = useState<number | null>(null);
  /** Die Zugänge, die dieses Gerät angelegt hat; leer, bis die Liste da ist. */
  const [ownTokens, setOwnTokens] = useState<readonly ReadToken[]>([]);

  const pending = reported ?? status?.pending ?? 0;

  const request = useCallback(() => {
    setReported(null);
    setOwnTokens([]);
    setOpen(true);
  }, []);

  // Die Zugänge laden, sobald die Rückfrage offen ist. Eine Antwort, die erst nach dem Schließen kommt,
  // zählt nicht mehr: Beim nächsten Öffnen wird neu geladen.
  useEffect(() => {
    if (!open || deviceId === null) {
      return;
    }
    let current = true;
    void (async () => {
      try {
        const list = await core.readTokens.list();
        if (current) {
          setOwnTokens(list.tokens.filter((token) => token.created_by_id === deviceId));
        }
      } catch {
        // Ohne Server, mit einem Server vor 0.8.0 (not_supported) oder abgebrochen: Die Rückfrage bleibt, wie sie war.
      }
    })();
    return () => {
      current = false;
    };
  }, [core, deviceId, open]);

  async function confirm() {
    try {
      await core.session.logout(pending > 0 ? { discard_pending: true } : undefined);
      setOpen(false);
    } catch (error) {
      if (isCoreError(error, "pending_changes")) {
        // Seit dem Öffnen der Rückfrage ist etwas dazugekommen: erst noch einmal fragen.
        const count = Number(error.details.pending);
        setReported(Number.isFinite(count) && count > 0 ? count : 1);
        return;
      }
      throw error;
    }
  }

  return (
    <LogoutContext.Provider value={request}>
      {children}
      <ConfirmDialog
        open={open}
        onClose={() => setOpen(false)}
        title={pending > 0 ? "Ungesendete Änderungen verwerfen?" : "Dieses Gerät abmelden?"}
        confirmLabel={pending > 0 ? "Verwerfen und abmelden" : "Abmelden"}
        tone={pending > 0 ? "danger" : "primary"}
        onConfirm={confirm}
        errorText={(error) => errorText(error)}
      >
        {pending > 0 ? (
          <>
            <p>
              <strong>{plural(pending, "Änderung", "Änderungen")}</strong> von diesem Gerät {pending === 1 ? "ist" : "sind"} noch nicht beim Server
              angekommen. Beim Abmelden {pending === 1 ? "geht sie" : "gehen sie"} verloren.
            </p>
            <p>Besser erst abgleichen, sobald der Server erreichbar ist, und danach abmelden.</p>
          </>
        ) : (
          <p>
            Die lokale Kopie der Daten wird von diesem Gerät gelöscht; der Bestand selbst bleibt erhalten. Für die nächste Anmeldung braucht es das
            Haushalts-Passwort und eine Verbindung zum Server.
          </p>
        )}
        {ownTokens.length > 0 ? <p>{ownTokensText(ownTokens)}</p> : null}
      </ConfirmDialog>
    </LogoutContext.Provider>
  );
}

/** Startet das Abmelden dieses Geräts (mit Rückfrage). Nur innerhalb von `LogoutProvider`. */
export function useLogout(): () => void {
  const request = useContext(LogoutContext);
  if (request === null) {
    throw new Error("useLogout() außerhalb von <LogoutProvider> aufgerufen.");
  }
  return request;
}
