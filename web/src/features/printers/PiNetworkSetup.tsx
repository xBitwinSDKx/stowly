import { useState, type FormEvent } from "react";

import type { Printer, ServiceCertificate, ServiceNetwork, ServiceNetworkSetup } from "@/contract";
import { Checkbox, FieldGroup, focusFirstInvalid, Notice, Select, type SelectOption } from "@/ui";
import { Button, IconButton, TextField } from "@/ui/base";
import { CopyField } from "@/ui/CopyField";
import { EyeIcon, EyeOffIcon, RefreshIcon, WarningIcon } from "@/ui/icons";
import { QrCode } from "@/ui/QrCode";

import { CertificateHelp } from "./PrinterCard";
import styles from "./PrintersPage.module.css";
import { httpsAdvice, setupErrors, suggestPassword, wifiQr, type WlanDraft } from "./wlanSetup";

/*
 * Die Ansichten des Dialogs „WLAN des Pi“ rund um das eigene WLAN (seit 0.9.0). Der Dialog, sein Zustand und die
 * Aufträge an den Pi stehen in PiNetwork.tsx.
 */

/** Kanäle im Band von 2,4 GHz, die einander nicht stören. Leer heißt: nicht mitschicken. */
function channelOptions(change: boolean): SelectOption<string>[] {
  return [
    { value: "", label: change ? "wie bisher" : "6 (Vorgabe)" },
    { value: "1", label: "1" },
    ...(change ? [{ value: "6", label: "6" }] : []),
    { value: "11", label: "11" },
  ];
}

function countryOptions(change: boolean): SelectOption<string>[] {
  return [
    { value: "", label: change ? "wie bisher" : "Deutschland (Vorgabe)" },
    ...(change ? [{ value: "DE", label: "Deutschland" }] : []),
    { value: "AT", label: "Österreich" },
    { value: "CH", label: "Schweiz" },
    { value: "LI", label: "Liechtenstein" },
    { value: "LU", label: "Luxemburg" },
  ];
}

export interface SetupFormProps {
  /** Die Schaltfläche zum Abschicken steht im Fuß des Dialogs. */
  id: string;
  /** Der jetzige Name des eigenen WLANs; null beim ersten Einrichten. */
  current: string | null;
  draft: WlanDraft;
  /** Der Auftrag, den die Felder gerade ergeben (`setupRequest`). */
  request: ServiceNetworkSetup;
  busy: boolean;
  onDraft: (changes: Partial<WlanDraft>) => void;
  /** Die Angaben sind in Ordnung und sollen zum Pi. */
  onSave: () => void;
}

/** Name und Passwort des eigenen WLANs festlegen oder ändern, dazu Kanal und Land. */
export function SetupForm({ id, current, draft, request, busy, onDraft, onSave }: SetupFormProps) {
  const change = current !== null;
  const [visible, setVisible] = useState(true);
  // Ein Fehler steht erst da, wenn das Feld verlassen oder das Formular abgeschickt ist, nicht beim ersten Buchstaben.
  const [marked, setMarked] = useState({ ssid: false, password: false });
  const errors = setupErrors(request);
  const plain = { autoCapitalize: "none", autoCorrect: "off", spellCheck: false, readOnly: busy };

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) {
      return;
    }
    setMarked({ ssid: errors.ssid !== null, password: errors.password !== null });
    if (errors.ssid !== null || errors.password !== null) {
      focusFirstInvalid(id);
      return;
    }
    onSave();
  }

  return (
    <form id={id} className={styles.networkDialog} onSubmit={submit} noValidate>
      {change ? (
        <p>Was leer oder unverändert ist, bleibt. Einrichten und ändern geht nur, solange der Pi im Heim-WLAN ist; dort bleibt er, bis du umschaltest.</p>
      ) : (
        <>
          <p>Der Pi ist im Heim-WLAN. Reicht es am Drucker nicht aus, etwa im Keller, spannt der Pi ein eigenes WLAN auf: Handys verbinden sich direkt mit ihm und drucken, auch ohne Internet.</p>
          <p>Hier legst du Name und Passwort dafür fest. Einrichten und ändern geht nur, solange der Pi im Heim-WLAN ist; dort bleibt er, bis du umschaltest.</p>
        </>
      )}
      <TextField
        {...plain}
        label="Name des WLANs"
        value={draft.ssid}
        onChange={(event) => onDraft({ ssid: event.target.value })}
        onBlur={() => setMarked((now) => ({ ...now, ssid: errors.ssid !== null }))}
        autoComplete="off"
        placeholder={current ?? undefined}
        hint="So steht es in der WLAN-Liste der Handys. Bitte nicht wie das Heim-WLAN nennen."
        error={marked.ssid ? errors.ssid : null}
      />
      <TextField
        {...plain}
        label={change ? "Neues Passwort" : "Passwort"}
        type={visible ? "text" : "password"}
        value={draft.password}
        onChange={(event) => onDraft({ password: event.target.value })}
        onBlur={() => setMarked((now) => ({ ...now, password: errors.password !== null }))}
        // Sichtbar ist es für den Browser ein gewöhnliches Textfeld: Ohne „off“ behält Chrome das Passwort im Formularverlauf.
        autoComplete={visible ? "off" : "new-password"}
        placeholder={change ? "bleibt wie bisher" : undefined}
        hint={
          draft.password !== draft.password.trim()
            ? "Am Rand steht ein Leerzeichen; es gehört zum Passwort."
            : change
              ? "Leer lassen: bleibt wie bisher. Ein neues hat mindestens 8 Zeichen, keine Umlaute."
              : "Ein Vorschlag von Stowly. Ein eigenes geht auch: mindestens 8 Zeichen, keine Umlaute."
        }
        error={marked.password ? errors.password : null}
        trailing={
          <IconButton label={visible ? "Passwort verbergen" : "Passwort anzeigen"} size="sm" aria-pressed={visible} onClick={() => setVisible(!visible)}>
            {visible ? <EyeOffIcon /> : <EyeIcon />}
          </IconButton>
        }
      />
      <div className={styles.inlineActions}>
        <Button
          size="sm"
          disabled={busy}
          onClick={() => {
            onDraft({ password: suggestPassword() });
            setMarked((now) => ({ ...now, password: false }));
          }}
        >
          {draft.password === "" ? "Passwort vorschlagen" : "Anderes vorschlagen"}
        </Button>
      </div>
      {change && (request.ssid !== undefined || request.password !== undefined) ? (
        <p>Nach dem Umschalten muss sich jedes Handy einmal neu verbinden.</p>
      ) : null}
      <details className={styles.wlanDetails}>
        <summary>Weitere Angaben</summary>
        <div className={styles.networkDialog}>
          <Select
            label="Kanal"
            value={draft.channel}
            onChange={(channel) => onDraft({ channel })}
            disabled={busy}
            options={channelOptions(change)}
            hint="Nur ändern, wenn das eigene WLAN stockt, weil viele andere in der Nähe sind."
          />
          <Select
            label="Land"
            value={draft.country}
            onChange={(country) => onDraft({ country })}
            disabled={busy}
            options={countryOptions(change)}
            hint="Bestimmt, auf welchen Kanälen und wie stark der Pi funken darf."
          />
          <p className={styles.small}>Die Reichweite wählst du beim Umschalten.</p>
        </div>
      </details>
    </form>
  );
}

export interface SetupAccessProps {
  ssid: string;
  /** Das neue Passwort; null, wenn das bisherige bleibt: Das kennt Stowly nicht. */
  password: string | null;
  /** „Ich habe das Passwort notiert.“; ohne Angabe fragt niemand mehr danach. */
  noted?: { value: boolean; onChange: (value: boolean) => void };
}

/** Name und Passwort zum Abschreiben, Kopieren und für andere Handys als QR-Code. */
export function SetupAccess({ ssid, password, noted }: SetupAccessProps) {
  return (
    <>
      <FieldGroup label="Name">
        <CopyField value={ssid} label="Name des WLANs" />
      </FieldGroup>
      {password === null ? null : (
        <>
          <FieldGroup label="Passwort">
            <CopyField value={password} label="Passwort des WLANs" />
          </FieldGroup>
          {noted ? (
            <Checkbox checked={noted.value} onChange={noted.onChange}>
              Ich habe das Passwort notiert.
            </Checkbox>
          ) : null}
          <figure className={styles.wlanQr}>
            <QrCode value={wifiQr(ssid, password)} title={`WLAN-QR-Code für „${ssid}“`} />
            <figcaption>
              Andere Handys: nach dem Umschalten die Kamera auf den Code halten und den Hinweis antippen. Dieses Gerät: Passwort kopieren, nach dem Umschalten in den WLAN-Einstellungen „{ssid}“
              wählen und einfügen.
            </figcaption>
          </figure>
        </>
      )}
    </>
  );
}

export interface OwnWlanProps {
  network: ServiceNetwork;
  /** Ein Wechsel läuft: Solange führt von hier nichts weg. */
  busy: boolean;
  onChange: () => void;
  onRemove: () => void;
}

/** Unter dem Umschalten: was am eigenen WLAN selbst zu ändern ist, oder warum es gerade nicht geht. */
export function OwnWlan({ network, busy, onChange, onRemove }: OwnWlanProps) {
  if (network.can_set_up !== true) {
    return <p className={styles.small}>Name oder Passwort hier ändern kann erst der neue Druckdienst; einmal neu koppeln.</p>;
  }
  if (network.mode === "own") {
    return <p className={styles.small}>Name und Passwort ändern oder das eigene WLAN entfernen geht nur im Heim-WLAN: erst umschalten.</p>;
  }
  return (
    <div className={styles.wlanManage}>
      <p className={styles.wlanTitle}>Eigenes WLAN „{network.own_ssid}“</p>
      <p className={styles.small}>Das Passwort zeigt Stowly nicht noch einmal. Ein iPhone, das schon verbunden war, zeigt es unter Einstellungen → WLAN; sonst einfach ein neues festlegen.</p>
      <div className={styles.inlineActions}>
        <Button size="sm" disabled={busy} onClick={onChange}>
          Name oder Passwort ändern
        </Button>
        <Button size="sm" disabled={busy} onClick={onRemove}>
          Entfernen …
        </Button>
      </div>
    </div>
  );
}

function RepairButton({ onRepair }: { onRepair: () => void }) {
  return (
    <Button size="sm" icon={<RefreshIcon />} onClick={onRepair}>
      Neu koppeln
    </Button>
  );
}

/** Noch kein eigenes WLAN: der erste Satz, wo sich hier gerade keines einrichten lässt. */
export function NothingSetUp() {
  return <p>Jetzt: Heim-WLAN. Ein eigenes WLAN ist noch nicht eingerichtet.</p>;
}

/** Der Druckdienst ist zu alt, um ein eigenes WLAN einzurichten. */
export function SetupOutdated({ onRepair }: { onRepair: () => void }) {
  return (
    <Notice tone="warn" icon={<WarningIcon />} action={<RepairButton onRepair={onRepair} />}>
      Von hier aus einrichten kann es erst der neue Druckdienst: einmal neu koppeln; Token und Drucker bleiben.
    </Notice>
  );
}

/** Der Pi antwortete zuletzt nicht über https, und anders schickt Stowly kein Passwort: woran es liegt, und was hilft. */
export function HttpsNeeded({ printer, certificate, onRepair }: { printer: Printer; certificate: ServiceCertificate | null | undefined; onRepair: () => void }) {
  const { text, repair } = httpsAdvice(printer, certificate);
  return (
    <>
      <Notice
        tone="warn"
        icon={<WarningIcon />}
        title="Einrichten, ändern und entfernen geht nur über eine sichere Verbindung (https) zum Pi."
        action={repair ? <RepairButton onRepair={onRepair} /> : undefined}
      >
        {text}
      </Notice>
      {/* Der Pi hat sein Zertifikat eben selbst genannt: Es ist das jetzige, nicht das von vor dem Koppeln. */}
      {repair ? null : <CertificateHelp printer={printer} certificate={certificate} beforePairing={false} />}
    </>
  );
}
