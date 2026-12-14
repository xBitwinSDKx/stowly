import { useCallback, useEffect, useId, useState, type FormEvent } from "react";

import { formatTimestamp, isCoreError, useCore, useLive, type Device, type ReadToken, type ReadTokenList } from "@/contract";
import { useLogout } from "@/features/auth/logout";
import { Checkbox, ConfirmDialog, errorText, List, ListRow, Notice, plural, Section, timeAgo, useNow } from "@/ui";
import { Badge, Button, Dialog, dialogFocus, Spinner, TextField, useToast } from "@/ui/base";
import { CloudOffIcon, RefreshIcon } from "@/ui/icons";

import type { LoadedResource } from "./loaded";
import { READ_TOKEN_KINDS } from "./ReadAccessSection";
import styles from "./SettingsPage.module.css";

type State = { status: "loading" } | { status: "ready"; devices: Device[] } | { status: "error"; offline: boolean; message: string };

/** Eigenes Gerät zuerst, dann die angemeldeten nach „zuletzt gesehen", zuletzt die gesperrten. */
export function sortDevices(devices: readonly Device[]): Device[] {
  const rank = (device: Device) => (device.current ? 0 : device.revoked_at === null ? 1 : 2);
  return [...devices].sort((a, b) => rank(a) - rank(b) || (b.last_seen_at ?? "").localeCompare(a.last_seen_at ?? "") || a.name.localeCompare(b.name, "de"));
}

function RenameDialog({ device, onClose, onRenamed }: { device: Device; onClose: () => void; onRenamed: (device: Device) => void }) {
  const core = useCore();
  const formId = useId();
  const [name, setName] = useState(device.name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    if (trimmed === "") {
      setError("Bitte einen Namen eingeben.");
      return;
    }
    if (trimmed === device.name) {
      onClose();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onRenamed(await core.devices.rename(device.id, trimmed));
      onClose();
    } catch (caught) {
      setError(errorText(caught, { offline: "Zum Umbenennen braucht es den Server, und der ist gerade nicht erreichbar.", not_found: "Dieses Gerät gibt es nicht mehr." }));
      setBusy(false);
    }
  }

  return (
    <Dialog
      open
      onClose={onClose}
      busy={busy}
      title="Gerät umbenennen"
      size="sm"
      variant="sheet"
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>
            Abbrechen
          </Button>
          <Button type="submit" form={formId} variant="primary" busy={busy}>
            Speichern
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={(event) => void submit(event)} noValidate>
        <TextField ref={dialogFocus} label="Name des Geräts" value={name} onChange={(event) => setName(event.target.value)} autoComplete="off" error={error} />
      </form>
    </Dialog>
  );
}

/**
 * Seit 0.8.0: die Zugänge für andere Programme, die ein Gerät angelegt hat (`created_by_id`). Sie gelten
 * weiter, wenn es abgemeldet wird; der Dialog zum Abmelden nennt sie deshalb.
 */
export function tokensOf(device: Pick<Device, "id">, tokens: LoadedResource<ReadTokenList> | undefined): ReadToken[] {
  return tokens?.state.status === "ready" ? tokens.state.value.tokens.filter((token) => token.created_by_id === device.id) : [];
}

/** Was der Dialog zum Abmelden über die Zugänge des Geräts sagt. */
function OwnTokens({ device, tokens, chosen, onChoose }: { device: Device; tokens: readonly ReadToken[]; chosen: ReadonlySet<string>; onChoose: (id: string, on: boolean) => void }) {
  const calendar = tokens.some((token) => token.kind === "calendar");
  return (
    <>
      <p>
        Auf „{device.name}“ {tokens.length === 1 ? "wurde ein Zugang" : `wurden ${plural(tokens.length, "Zugang", "Zugänge")}`} für andere Programme angelegt. Zugänge gelten
        weiter, auch wenn das Gerät abgemeldet ist. Angekreuzte löscht Stowly gleich mit.
      </p>
      <div>
        {tokens.map((token) => (
          <Checkbox key={token.id} checked={chosen.has(token.id)} onChange={(on) => onChoose(token.id, on)}>
            „{token.name}“ ({READ_TOKEN_KINDS[token.kind]})
          </Checkbox>
        ))}
      </div>
      {calendar ? (
        <p className={styles.muted}>
          Eine Kalender-Adresse steckt meist im Kalender des Geräts selbst: Wer es findet, sieht damit weiter eure Ablaufdaten. Steckt sie in Home Assistant oder im
          Kalender eines anderen Geräts, geht sie mit diesem Gerät nicht verloren; dann den Haken entfernen.
        </p>
      ) : null}
    </>
  );
}

/**
 * Die Zugänge des Geräts im Dialog zum Abmelden. Solange die Liste lädt, sagt der Dialog das; ließ sie
 * sich nicht laden, sagt er, dass Zugänge des Geräts weiter gelten. Ein Server vor 0.8.0 kennt keine
 * Zugänge: Dann fragt der Dialog wie bisher.
 */
function RevokeTokens({
  device,
  tokens,
  chosen,
  onChoose,
}: {
  device: Device;
  tokens: LoadedResource<ReadTokenList> | undefined;
  chosen: ReadonlySet<string>;
  onChoose: (id: string, on: boolean) => void;
}) {
  const state = tokens?.state;
  if (state?.status === "loading") {
    return <p className={styles.muted}>Zugänge werden geladen …</p>;
  }
  if (state?.status === "error") {
    return state.code === "not_supported" ? null : (
      <p>
        Ob auf „{device.name}“ Zugänge für andere Programme angelegt wurden, ließ sich nicht laden. Solche Zugänge gelten auch nach dem Abmelden weiter; löschen lassen sie sich
        unter „Zugänge für andere Programme“.
      </p>
    );
  }
  const own = tokensOf(device, tokens);
  return own.length > 0 ? <OwnTokens device={device} tokens={own} chosen={chosen} onChoose={onChoose} /> : null;
}

export interface DevicesSectionProps {
  /**
   * Seit 0.8.0: die Zugänge für andere Programme (`core.readTokens.list`), wie der Abschnitt darunter sie
   * lädt. Beim Abmelden eines anderen Geräts nennt der Dialog die, die es angelegt hat, und bietet an, sie mit
   * zu löschen; Kalender-Adressen sind vorgewählt, auch wenn die Liste erst nach dem Öffnen des Dialogs kommt.
   * Das eigene geht über die Rückfrage aus features/auth/logout.tsx; sie nennt seine Zugänge nur. Nach dem
   * Umbenennen eines Geräts mit Zugängen lädt der Abschnitt die Liste neu, denn sie nennt es beim Namen.
   */
  readTokens?: LoadedResource<ReadTokenList>;
}

/**
 * Die Geräte des Haushalts: Liste mit „zuletzt gesehen", umbenennen, einzeln abmelden.
 * Braucht den Server; ohne ihn sagt der Abschnitt das und bietet einen neuen Versuch an.
 */
export function DevicesSection({ readTokens }: DevicesSectionProps = {}) {
  const core = useCore();
  const toast = useToast();
  const logout = useLogout();
  const online = useLive(core.sync.status)?.online;
  const now = useNow();
  const [state, setState] = useState<State>({ status: "loading" });
  const [renaming, setRenaming] = useState<Device | null>(null);
  const [revoking, setRevoking] = useState<Device | null>(null);
  // Die Auswahl im Dialog zum Abmelden; null heißt: noch nicht geändert. Bis dahin sind die
  // Kalender-Adressen des Geräts angekreuzt (sie stecken meist im Gerät selbst), auch die, die erst
  // nach dem Öffnen des Dialogs mit der Liste kommen.
  const [picked, setPicked] = useState<ReadonlySet<string> | null>(null);
  const revokingTokens = revoking ? tokensOf(revoking, readTokens) : [];
  const chosen: ReadonlySet<string> = picked ?? new Set(revokingTokens.filter((token) => token.kind === "calendar").map((token) => token.id));

  const load = useCallback(async () => {
    setState((current) => (current.status === "ready" ? current : { status: "loading" }));
    try {
      setState({ status: "ready", devices: await core.devices.list() });
    } catch (caught) {
      setState({
        status: "error",
        offline: isCoreError(caught, "offline"),
        message: errorText(caught, { offline: "Die Geräteliste liegt auf dem Server, und der ist gerade nicht erreichbar." }),
      });
    }
  }, [core]);

  // Beim Öffnen laden, und noch einmal, sobald sich die Erreichbarkeit des Servers ändert.
  useEffect(() => {
    void load();
  }, [load, online]);

  function askRevoke(device: Device) {
    setPicked(null);
    setRevoking(device);
  }

  function choose(id: string, on: boolean) {
    setPicked((current) => {
      const next = new Set(current ?? chosen);
      if (on) {
        next.add(id);
      } else {
        next.delete(id);
      }
      return next;
    });
  }

  async function revoke(device: Device) {
    await core.devices.revoke(device.id);
    // Erst das Gerät, dann seine Zugänge: Ist es abgemeldet, zählt das; ein Zugang lässt sich auch später löschen.
    const doomed = tokensOf(device, readTokens).filter((token) => chosen.has(token.id));
    let removed = 0;
    for (const token of doomed) {
      try {
        await core.readTokens.remove(token.id);
        removed += 1;
      } catch (caught) {
        if (isCoreError(caught, "not_found")) {
          removed += 1;
        }
      }
    }
    const failed = doomed.length - removed;
    toast.show(
      failed > 0
        ? {
            message: `„${device.name}“ ist abgemeldet. ${plural(failed, "Zugang ließ", "Zugänge ließen")} sich nicht löschen; das geht unter „Zugänge für andere Programme“.`,
            tone: "warn",
          }
        : { message: removed > 0 ? `„${device.name}“ ist abgemeldet; ${plural(removed, "Zugang", "Zugänge")} gelöscht` : `„${device.name}“ ist abgemeldet`, tone: "success" },
    );
    setRevoking(null);
    if (doomed.length > 0) {
      readTokens?.reload();
    }
    await load();
  }

  return (
    <Section
      id="geraete"
      title="Geräte"
      description="Jedes angemeldete Gerät hat einen eigenen Zugang und lässt sich einzeln abmelden, etwa wenn ein Handy verloren geht."
      actions={
        state.status === "ready" ? (
          <Button size="sm" variant="ghost" icon={<RefreshIcon />} onClick={() => void load()}>
            Aktualisieren
          </Button>
        ) : undefined
      }
    >
      {state.status === "loading" ? (
        <List>
          <ListRow label={<span className={styles.muted}>Geräte werden geladen …</span>}>
            <Spinner label="Geräte werden geladen" />
          </ListRow>
        </List>
      ) : state.status === "error" ? (
        <Notice
          tone={state.offline ? "warn" : "danger"}
          icon={state.offline ? <CloudOffIcon /> : undefined}
          role="status"
          action={
            <Button size="sm" onClick={() => void load()}>
              Erneut versuchen
            </Button>
          }
        >
          {state.message}
        </Notice>
      ) : (
        <List>
          {sortDevices(state.devices).map((device) => {
            const revoked = device.revoked_at !== null;
            return (
              <ListRow
                key={device.id}
                label={
                  <span className={styles.deviceName}>
                    <span className={revoked ? styles.muted : undefined}>{device.name}</span>
                    {device.current ? <Badge tone="accent">Dieses Gerät</Badge> : null}
                    {revoked ? <Badge>abgemeldet</Badge> : null}
                  </span>
                }
                hint={
                  revoked && device.revoked_at
                    ? `Abgemeldet am ${formatTimestamp(device.revoked_at)}`
                    : device.last_seen_at
                      ? `Zuletzt gesehen ${timeAgo(device.last_seen_at, now)} (${formatTimestamp(device.last_seen_at)})`
                      : "Noch nie gesehen"
                }
              >
                {revoked ? null : (
                  <>
                    <Button size="sm" aria-label={`Umbenennen: ${device.name}`} onClick={() => setRenaming(device)}>
                      Umbenennen
                    </Button>
                    <Button
                      size="sm"
                      aria-label={`Abmelden: ${device.name}`}
                      // Das eigene Gerät geht den Weg mit der Rückfrage zu ungesendeten Änderungen; sie nennt auch
                      // seine Zugänge für andere Programme.
                      onClick={() => (device.current ? logout() : askRevoke(device))}
                    >
                      Abmelden
                    </Button>
                  </>
                )}
              </ListRow>
            );
          })}
        </List>
      )}

      {renaming ? (
        <RenameDialog
          key={renaming.id}
          device={renaming}
          onClose={() => setRenaming(null)}
          onRenamed={(renamed) => {
            setState((current) =>
              current.status === "ready" ? { status: "ready", devices: current.devices.map((device) => (device.id === renamed.id ? renamed : device)) } : current,
            );
            // Die Zugänge nennen das Gerät, das sie angelegt hat, mit seinem heutigen Namen (`created_by`):
            // Hat es welche, die Liste neu laden. Sie bleibt dabei stehen, bis die neue da ist.
            if (tokensOf(renamed, readTokens).length > 0) {
              readTokens?.reload();
            }
          }}
        />
      ) : null}
      <ConfirmDialog
        open={revoking !== null}
        onClose={() => setRevoking(null)}
        title={`„${revoking?.name ?? ""}“ abmelden?`}
        confirmLabel="Abmelden"
        tone="danger"
        onConfirm={() => (revoking ? revoke(revoking) : undefined)}
        errorText={(caught) => errorText(caught, { offline: "Zum Abmelden braucht es den Server, und der ist gerade nicht erreichbar.", not_found: "Dieses Gerät gibt es nicht mehr." })}
      >
        <p>Das Gerät verliert seinen Zugang und muss sich mit dem Haushalts-Passwort neu anmelden. Was es noch nicht gesendet hat, reicht es danach nach.</p>
        {revoking ? <RevokeTokens device={revoking} tokens={readTokens} chosen={chosen} onChoose={choose} /> : null}
      </ConfirmDialog>
    </Section>
  );
}
