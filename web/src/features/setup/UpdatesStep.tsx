import { useState } from "react";

import { useCore, type UpdateStatus } from "@/contract";
import { useIntegrations } from "@/features/settings/integrations";
import { loadedValue, useLoaded } from "@/features/settings/loaded";
import settingsStyles from "@/features/settings/SettingsPage.module.css";
import { ScriptNotice, UPDATE_POLL_MS, updateSwitchHint } from "@/features/settings/UpdateSection";
import { errorText, List, Notice, timeAgo, useNow, useVisibleInterval } from "@/ui";
import { Spinner, Switch, useToast } from "@/ui/base";
import { CircleCheckIcon, CloudOffIcon, InfoIcon, WarningIcon } from "@/ui/icons";
import { CopyField } from "@/ui/CopyField";

import styles from "./SetupPage.module.css";
import { isOlderVersion } from "./steps";
import { SETUP_OFFLINE } from "./useSetup";

/** Die zwei Befehle für ein Update mit Docker Compose (docs/betrieb.md, Abschnitt 9). */
export const COMPOSE_UPDATE = "docker compose pull\ndocker compose up -d";

/** Welcher Updater sich meldet, in Worten. */
function kindText(update: UpdateStatus): string {
  return update.updater_kind === "container" ? "Updater-Container" : update.updater_kind === "script" ? "Update-Skript auf dem Rechner" : "Updater";
}

/** Die Zeile „Updater-Container bereit, zuletzt vor 1 Minute.“, je nach Art des Updaters. */
export function updaterText(update: UpdateStatus, now: number): string {
  const seen = update.updater_seen_at ? `, zuletzt ${timeAgo(update.updater_seen_at, now)}` : "";
  return `${kindText(update)} bereit${seen}.`;
}

/**
 * So lange gilt ein Update als laufend. Danach ist eher der Updater hängen geblieben, und der Befehl zum
 * Erneuern erscheint wieder (das Laden des Images allein darf bis zu 3 × 15 Minuten dauern).
 */
export const UPDATE_RUNNING_MAX_MS = 60 * 60_000;

/**
 * Läuft gerade ein Update („angefordert" oder „wird installiert", seit höchstens UPDATE_RUNNING_MAX_MS)?
 * Dann nicht zum Erneuern des Updaters raten: Der Befehl löscht den laufenden Updater (docker rm -f), und
 * das Update bricht mittendrin ab (docs/betrieb.md, 19.3). Gemessen nur mit Zeiten des NAS (seit
 * state_at bis zum letzten Herzschlag des Updaters); die Uhr des Geräts kann falsch gehen.
 */
export function updateRunning(update: UpdateStatus): boolean {
  if (update.state !== "requested" && update.state !== "installing") {
    return false;
  }
  const since = update.state_at ? Date.parse(update.state_at) : Number.NaN;
  const seen = update.updater_seen_at ? Date.parse(update.updater_seen_at) : Number.NaN;
  return Number.isNaN(since) || Number.isNaN(seen) || seen - since < UPDATE_RUNNING_MAX_MS;
}

/** Ein Update steht länger als UPDATE_RUNNING_MAX_MS auf „angefordert" oder „wird installiert". */
function updateStuck(update: UpdateStatus): boolean {
  return (update.state === "requested" || update.state === "installing") && !updateRunning(update);
}

/**
 * „Updates": der Schalter „Nach neuen Versionen suchen", dazu die zwei Wege, auf denen eine neue Version
 * auf den Rechner kommt (docs/betrieb.md, Abschnitt 9): mit Docker Compose von Hand, per Mausklick
 * angelegt mit dem Updater-Container. Meldet der sich nicht, die Anleitung für den Aufgabenplaner von
 * DSM mit dem fertigen Befehl; die App fragt dann alle 10 Sekunden nach. Ebenso, solange ein Update
 * läuft (danach erscheint gegebenenfalls der Hinweis zum Erneuern) und solange der Updater älter ist als
 * Stowly: So verschwindet der Hinweis von selbst, sobald sich der erneuerte meldet.
 */
export function UpdatesStep({ onChanged }: { onChanged: () => void }) {
  const core = useCore();
  const toast = useToast();
  const now = useNow();
  const serverConfig = useLoaded(() => core.serverConfig.load(), SETUP_OFFLINE);
  const integrations = useIntegrations();
  const [toggling, setToggling] = useState(false);
  const config = loadedValue(serverConfig.state);
  const update = integrations.state.status === "ready" ? integrations.state.value.update : null;
  const enabled = config?.update.enabled ?? update?.configured ?? false;

  // Bis sich der Updater meldet, solange ein Update läuft und solange er älter ist als Stowly (bis sich der
  // erneuerte meldet): alle 10 Sekunden nachfragen, nur bei sichtbarer Seite.
  useVisibleInterval(
    integrations.reload,
    UPDATE_POLL_MS,
    enabled &&
      update !== null &&
      (!update.updater_ready || update.state === "requested" || update.state === "installing" || isOlderVersion(update.updater_version, update.current)),
  );

  async function toggle(next: boolean) {
    setToggling(true);
    try {
      serverConfig.set(await core.serverConfig.update({ update_enabled: next }));
      integrations.reload();
      onChanged();
    } catch (caught) {
      toast.show({ message: errorText(caught, { offline: SETUP_OFFLINE }), tone: "danger" });
    } finally {
      setToggling(false);
    }
  }

  const failed = serverConfig.state.status === "error" ? serverConfig.state : integrations.state.status === "error" ? integrations.state : null;

  return (
    <>
      <p className={styles.lead}>Neue Versionen von Stowly erscheinen auf GitHub. Der Server sucht danach; wie sie auf den Rechner kommen, hängt davon ab, wie Stowly angelegt ist.</p>
      {failed ? (
        <Notice tone={failed.offline ? "warn" : "danger"} icon={failed.offline ? <CloudOffIcon /> : <WarningIcon />} role="status">
          {failed.message}
        </Notice>
      ) : null}
      {config ? (
        <List>
          <div className={settingsStyles.switchRow}>
            <Switch
              label="Nach neuen Versionen suchen"
              hint={updateSwitchHint(config.update)}
              checked={config.update.enabled}
              disabled={toggling}
              onChange={(next) => void toggle(next)}
            />
          </div>
        </List>
      ) : failed ? null : (
        <p className={styles.actions}>
          <Spinner size={18} label="Einstellungen werden geladen" />
        </p>
      )}
      {enabled && update ? <Updater update={update} now={now} /> : null}
    </>
  );
}

/** Mit Docker Compose: von Hand, nach einer Sicherung; einen Updater-Container gibt es dort nicht. */
function ComposeWay() {
  return (
    <section className={styles.block}>
      <h3 className={styles.subtitle}>Mit Docker Compose</h3>
      <p>Aktualisiert wird von Hand: in den Einstellungen unter „Sicherung“ erst „Jetzt sichern“, dann auf dem Rechner im Ordner der Compose-Datei:</p>
      <CopyField value={COMPOSE_UPDATE} label="Befehle für Docker Compose" />
      <p>Den Updater unten nicht anlegen. Anleitung: docs/betrieb.md, Abschnitt 9.</p>
    </section>
  );
}

function Updater({ update, now }: { update: UpdateStatus; now: number }) {
  const command = update.updater_command ?? null;
  const running = updateRunning(update);
  if (update.updater_ready) {
    const outdated = isOlderVersion(update.updater_version, update.current);
    // Hängt ein Update über eine Stunde, gibt es den Befehl auch für einen aktuellen Updater: Ein erneuerter
    // übernimmt das Update nach einer Minute.
    const stuck = updateStuck(update);
    return (
      <section className={styles.block}>
        <Notice tone="success" role="status" icon={<CircleCheckIcon />} title={updaterText(update, now)}>
          Updates lassen sich in den Einstellungen unter „Aktualisierung“ installieren.
        </Notice>
        {update.updater_kind === "script" ? <ScriptNotice /> : null}
        {outdated && running ? (
          <Notice tone="info" icon={<InfoIcon />}>
            Gerade läuft ein Update. Den Updater erst danach erneuern; der Befehl würde das Update abbrechen.
          </Notice>
        ) : null}
        {outdated && !running ? (
          <Notice tone="warn" icon={<WarningIcon />}>
            Der Updater ist älter als Stowly: Befehl erneut ausführen.
          </Notice>
        ) : null}
        {stuck ? (
          <Notice tone="info" icon={<InfoIcon />}>
            Das Update läuft seit über einer Stunde. Vorher in update/log im Datenordner nachsehen: Der Befehl ersetzt den Updater, der daran arbeitet. Der neue übernimmt nach etwa einer Minute; den Befehl nicht wiederholen, sonst beginnt die Minute von vorn.
          </Notice>
        ) : null}
        {((outdated && !running) || stuck) && command ? <CopyField value={command} label="Befehl für den Updater" /> : null}
      </section>
    );
  }
  return (
    <>
      <ComposeWay />
      <section className={styles.block}>
        <h3 className={styles.subtitle}>Per Mausklick angelegt</h3>
        {running ? (
          <Notice tone="warn" icon={<WarningIcon />}>
            Gerade läuft ein Update, aber der Updater meldet sich nicht; beim Laden eines großen Images kann das dauern. Den Befehl erst ausführen, wenn sich nach einigen Minuten nichts ändert: Er bricht ein laufendes Update ab.
          </Notice>
        ) : null}
        <p>Etwa in DSM: Für Updates per Knopf braucht Stowly einen kleinen zweiten Container, den Updater. Er wird einmal über den Aufgabenplaner von DSM angelegt:</p>
        <ol className={styles.steps}>
          <li>Systemsteuerung → Aufgabenplaner → Erstellen → Geplante Aufgabe → Benutzerdefiniertes Skript.</li>
          <li>Reiter „Allgemein“: Benutzer root.</li>
          <li>Reiter „Aufgabeneinstellungen“: den Befehl unten einfügen, OK.</li>
          <li>Die Aufgabe markieren → „Ausführen“.</li>
          <li>Sobald hier „Updater-Container bereit“ steht, die Aufgabe wieder löschen.</li>
        </ol>
        {command ? (
          <CopyField value={command} label="Befehl für den Updater" />
        ) : (
          <Notice tone="info" icon={<InfoIcon />}>
            Stowly erkennt seinen Container nicht, deshalb gibt es hier keinen fertigen Befehl. Den Updater-Container beschreibt docs/betrieb.md, Abschnitt 19.3.
          </Notice>
        )}
        <p className={styles.actions}>
          <Spinner size={18} />
          <span>Wartet auf den Updater; Stowly fragt alle {String(UPDATE_POLL_MS / 1000)} Sekunden nach.</span>
        </p>
      </section>
    </>
  );
}
