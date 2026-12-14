import { useId, useState, type FormEvent } from "react";

import {
  formatTimestamp,
  isCoreError,
  READ_TOKEN_TEXTS,
  readTokensFull,
  useCore,
  type ReadToken,
  type ReadTokenCreated,
  type ReadTokenKind,
  type ReadTokenList,
} from "@/contract";
import { insecureNetwork } from "@/features/backup/texts";
import { ConfirmDialog, errorText, List, ListRow, Notice, Section, timeAgo, useNow } from "@/ui";
import { Button, Dialog, dialogFocus, SegmentedControl, Spinner, TextField, useToast } from "@/ui/base";
import { CopyField } from "@/ui/CopyField";
import { CloudOffIcon, KeyIcon, LockOpenIcon, PlusIcon, TrashIcon, WarningIcon } from "@/ui/icons";

import type { LoadedResource } from "./loaded";
import styles from "./SettingsPage.module.css";

/** Die beiden Arten von Zugängen, wie die App sie nennt. */
export const READ_TOKEN_KINDS: Record<ReadTokenKind, string> = {
  api: "Programme (API)",
  calendar: "Kalender-Adresse",
};

/** Was die Liste und die Antworten des Servers ohne ihn sagen. */
export const READ_TOKENS_OFFLINE = "Die Zugänge für andere Programme kennt nur der Server, und der ist gerade nicht erreichbar.";
const CHANGE_OFFLINE = "Dafür braucht es den Server, und der ist gerade nicht erreichbar.";

/** Wo der Schlüssel eines Zugangs der Art „api“ gilt (docs/integrationen.md, „Lese-Schnittstelle“). */
export const READ_API_PATH = "/api/read/v1/expiring";

/** Der Satz zur Kalender-Adresse beim Anlegen (docs/plan-0.8.md, Teil 6). */
export const CALENDAR_WARNING = "Wer diese Adresse kennt, sieht eure Ablaufdaten. Nicht weitergeben; bei Verdacht löschen und neu anlegen.";

/** Was der Dialog vor dem Anlegen sagt: Der Schlüssel ist nur einmal zu sehen. */
export const SHOWN_ONCE = "Den Schlüssel zeigt Stowly nur einmal, gleich nach dem Anlegen. Danach lässt er sich nicht mehr anzeigen, nur löschen und neu anlegen.";

/** Was der Dialog nach dem Anlegen sagt, bevor man ihn schließt. */
export const GONE_AFTER_CLOSE = "Nur jetzt zu sehen: Nach dem Schließen zeigt Stowly den Schlüssel nie wieder.";

/** Der Verweis auf die Anleitung mit den Beispielen. */
export const READ_ACCESS_DOCS = "Beispiele für Homepage, Home Assistant, Node-RED und den Kalender: docs/betrieb.md, Abschnitt „Zugänge für andere Programme“.";

/** Wofür eine Art gut ist, unter der Wahl. */
const KIND_HINTS: Record<ReadTokenKind, string> = {
  api: "Für Homepage, Home Assistant, Node-RED oder curl: liest, was bald abläuft, als JSON. Der Schlüssel geht in die Kopfzeile.",
  calendar: "Für ein Kalender-Abo am iPhone, in Thunderbird oder in Home Assistant: jedes MHD als ganztägiger Termin. Der Schlüssel steckt in der Adresse.",
};

/**
 * Die Zeile unter dem Namen eines Zugangs: Art, angelegt wann und auf welchem Gerät, zuletzt benutzt.
 * @param now jetzt, in Millisekunden (für „vor 5 Minuten")
 */
export function describeReadToken(token: ReadToken, now: number): string {
  const created = `angelegt am ${formatTimestamp(token.created_at)}${token.created_by === null ? "" : ` auf „${token.created_by}“`}`;
  const used = token.last_used_at === null ? "noch nie benutzt" : `zuletzt benutzt ${timeAgo(token.last_used_at, now)}`;
  return `${READ_TOKEN_KINDS[token.kind]} · ${created} · ${used}`;
}

/** Was der Dialog zum Anlegen nach dem Anlegen zeigt: Schlüssel und Adresse, je nach Art. */
function Created({ created, origin }: { created: ReadTokenCreated; origin: string }) {
  const http = insecureNetwork(window.location);
  return (
    <div className={styles.push}>
      <Notice tone="warn" icon={<WarningIcon />} title="Jetzt kopieren" role="status">
        {GONE_AFTER_CLOSE}
      </Notice>
      {created.token.kind === "calendar" ? (
        <>
          <p className={styles.muted}>Diese Adresse im Kalender abonnieren. Sie enthält den Schlüssel.</p>
          <CopyField value={`${origin}${created.path}`} label="Adresse des Kalenders" />
          <Notice tone="neutral" icon={<KeyIcon />}>
            {CALENDAR_WARNING}
          </Notice>
        </>
      ) : (
        <>
          <CopyField value={created.secret} label="Schlüssel" />
          <p className={styles.muted}>Abrufen unter dieser Adresse:</p>
          <CopyField value={`${origin}${created.path}`} label="Adresse" />
          <p className={styles.muted}>
            Das Programm schickt den Schlüssel bei jedem Abruf in der Kopfzeile mit: <code>Authorization: Bearer</code>, ein Leerzeichen, dann der Schlüssel.
          </p>
        </>
      )}
      {http ? (
        <Notice tone="warn" icon={<LockOpenIcon />}>
          Diese Seite läuft über http: Der Schlüssel ginge unverschlüsselt durchs Netz. Über die HTTPS-Adresse von Stowly geöffnet, steht hier die passende Adresse.
        </Notice>
      ) : null}
    </div>
  );
}

interface CreateDialogProps {
  onClose: () => void;
  /** Ein Zugang ist angelegt (oder die Grenze erreicht): die Liste neu laden. */
  onChanged: () => void;
}

/** Neuer Zugang: Name und Art; danach einmal der Schlüssel. */
function CreateDialog({ onClose, onChanged }: CreateDialogProps) {
  const core = useCore();
  const formId = useId();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ReadTokenKind>("api");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<ReadTokenCreated | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setCreated(await core.readTokens.create({ name, kind }));
      onChanged();
    } catch (caught) {
      setError(errorText(caught, { offline: CHANGE_OFFLINE }));
      if (isCoreError(caught, "conflict")) {
        // Ein anderes Gerät hat inzwischen angelegt: Die Liste zeigt dann die Grenze.
        onChanged();
      }
    } finally {
      setBusy(false);
    }
  }

  if (created) {
    return (
      <Dialog
        open
        onClose={onClose}
        title={`Zugang „${created.token.name}“ angelegt`}
        variant="sheet"
        footer={
          <Button variant="primary" onClick={onClose}>
            Fertig
          </Button>
        }
      >
        <Created created={created} origin={window.location.origin} />
      </Dialog>
    );
  }

  return (
    <Dialog
      open
      onClose={onClose}
      busy={busy}
      title="Neuer Zugang"
      variant="sheet"
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>
            Abbrechen
          </Button>
          <Button type="submit" form={formId} variant="primary" icon={<KeyIcon />} busy={busy}>
            Anlegen
          </Button>
        </>
      }
    >
      <form id={formId} className={styles.form} onSubmit={(event) => void submit(event)} noValidate>
        <TextField
          ref={dialogFocus}
          label="Name"
          hint="Wofür er ist, etwa „Homepage“ oder „Kalender Handy“."
          autoComplete="off"
          value={name}
          onChange={(event) => setName(event.target.value)}
          error={error}
        />
        <SegmentedControl<ReadTokenKind>
          label="Art"
          block
          value={kind}
          onChange={setKind}
          options={[
            { value: "api", label: READ_TOKEN_KINDS.api },
            { value: "calendar", label: READ_TOKEN_KINDS.calendar },
          ]}
        />
        <p className={styles.muted}>{KIND_HINTS[kind]}</p>
        <Notice tone="info" icon={<KeyIcon />}>
          {SHOWN_ONCE}
        </Notice>
      </form>
    </Dialog>
  );
}

export interface ReadAccessSectionProps {
  /** Die Zugänge vom Server (`core.readTokens.list`); die Geräte brauchen sie beim Abmelden auch. */
  tokens: LoadedResource<ReadTokenList>;
}

/**
 * „Zugänge für andere Programme“ (seit 0.8.0; docs/plan-0.8.md, Teil 6): Schlüssel, mit denen
 * Homepage, Home Assistant, Node-RED oder ein Kalender lesen, was bald abläuft. Nie ein Gerät, nie
 * schreiben. Der Schlüssel steht nur einmal da, gleich nach dem Anlegen; die Liste zeigt Art, Herkunft
 * und wann er zuletzt benutzt wurde. Braucht den Server.
 */
export function ReadAccessSection({ tokens }: ReadAccessSectionProps) {
  const core = useCore();
  const toast = useToast();
  const now = useNow();
  const [creating, setCreating] = useState(false);
  const [removing, setRemoving] = useState<ReadToken | null>(null);
  const state = tokens.state;
  const list = state.status === "ready" ? state.value : null;
  const full = list !== null && list.tokens.length >= list.limit;

  async function remove(token: ReadToken) {
    try {
      await core.readTokens.remove(token.id);
      toast.show({ message: `Zugang „${token.name}“ gelöscht.`, tone: "success" });
    } catch (caught) {
      // Schon weg, etwa von einem anderen Gerät gelöscht: Das Ziel ist erreicht.
      if (!isCoreError(caught, "not_found")) {
        throw caught;
      }
      toast.show({ message: READ_TOKEN_TEXTS.gone, tone: "neutral" });
    }
    setRemoving(null);
    tokens.reload();
  }

  return (
    <Section
      id="zugaenge"
      title="Zugänge für andere Programme"
      description="Damit lesen Programme wie Homepage, Home Assistant oder Node-RED, was bald abläuft, und ein Kalender zeigt die Ablaufdaten. Sie lesen nur; ändern können sie nichts."
      actions={
        list ? (
          <Button size="sm" icon={<PlusIcon />} disabled={full} onClick={() => setCreating(true)}>
            Neuer Zugang
          </Button>
        ) : undefined
      }
    >
      {state.status === "loading" ? (
        <List>
          <ListRow label={<span className={styles.muted}>Zugänge werden geladen …</span>}>
            <Spinner label="Zugänge werden geladen" />
          </ListRow>
        </List>
      ) : state.status === "error" ? (
        state.code === "not_supported" ? (
          <Notice tone="info" role="status">
            {state.message}
          </Notice>
        ) : (
          <Notice
            tone={state.offline ? "warn" : "danger"}
            icon={state.offline ? <CloudOffIcon /> : undefined}
            role="status"
            action={
              <Button size="sm" onClick={tokens.reload}>
                Erneut versuchen
              </Button>
            }
          >
            {state.message}
          </Notice>
        )
      ) : state.value.tokens.length === 0 ? (
        <p className={styles.muted}>Noch kein Zugang. „Neuer Zugang“ legt einen an, mit einem eigenen Schlüssel je Programm oder Kalender.</p>
      ) : (
        <List>
          {state.value.tokens.map((token) => (
            <ListRow key={token.id} label={token.name} hint={describeReadToken(token, now)}>
              <Button size="sm" variant="ghost" icon={<TrashIcon />} aria-label={`Löschen: ${token.name}`} onClick={() => setRemoving(token)}>
                Löschen
              </Button>
            </ListRow>
          ))}
        </List>
      )}
      {full ? (
        <Notice tone="info" role="status">
          {readTokensFull(list.limit)}
        </Notice>
      ) : null}
      <p className={styles.foot}>{READ_ACCESS_DOCS}</p>

      {creating ? <CreateDialog onClose={() => setCreating(false)} onChanged={tokens.reload} /> : null}
      <ConfirmDialog
        open={removing !== null}
        onClose={() => setRemoving(null)}
        title={`Zugang „${removing?.name ?? ""}“ löschen?`}
        confirmLabel="Löschen"
        tone="danger"
        onConfirm={() => (removing ? remove(removing) : undefined)}
        errorText={(caught) => errorText(caught, { offline: CHANGE_OFFLINE })}
      >
        <p>
          {removing?.kind === "calendar"
            ? "Kalender mit dieser Adresse bekommen sofort keine Ablaufdaten mehr."
            : "Programme mit diesem Schlüssel bekommen sofort nichts mehr."}{" "}
          Rückgängig machen lässt sich das nicht; ein neuer Zugang bekommt einen neuen Schlüssel.
        </p>
      </ConfirmDialog>
    </Section>
  );
}
