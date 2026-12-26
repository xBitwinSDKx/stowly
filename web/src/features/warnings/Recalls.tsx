/**
 * Rückrufe auf der Seite Warnungen (seit 0.9.0): je Hinweis eine Karte mit den eigenen Packungen und dem, was die
 * Meldung nennt, dazu am Ende der Seite der Stand der Prüfung. Verglichen hat der Server; ob wirklich die eigene
 * Packung gemeint ist, sieht nur, wer sie in der Hand hält.
 */
import { Fragment, useId } from "react";

import { formatDate, useCore, type Core, type RecallMatch } from "@/contract";
import { useFeatures } from "@/app/features";
import type { StockDialogs } from "@/features/stock/dialogs";
import { packageGroups } from "@/features/stock/model";
import { RecallBadge } from "@/features/stock/recalls";
import { UNDO_MS } from "@/features/stock/removal";
import type { StockData } from "@/features/stock/useStock";
import { errorText, Notice, Section } from "@/ui";
import { Button, cx, useToast } from "@/ui/base";
import { ExternalLinkIcon, WarningIcon } from "@/ui/icons";

import { GroupList } from "./GroupList";
import styles from "./Recalls.module.css";
import { checkedText, dismissedText, matchText, moreToCome, problemText, reportFacts, reportUrl } from "./recallTexts";

interface RecallProps {
  stock: StockData;
  dialogs: StockDialogs;
}

function packageIds({ packages }: RecallMatch): string[] {
  return packages.map((pkg) => pkg.id);
}

async function dismissAll(core: Core, matches: readonly RecallMatch[], dismissed: boolean): Promise<void> {
  for (const match of matches) {
    await core.recalls.dismiss(match.hit.key, packageIds(match), dismissed);
  }
}

function RecallCard({ match, stock, dialogs }: RecallProps & { match: RecallMatch }) {
  const core = useCore();
  const toast = useToast();
  const titleId = useId();
  const { hit } = match;
  const ids = new Set(packageIds(match));
  const groups = packageGroups(
    stock.entries.filter((entry) => ids.has(entry.pkg.id)),
    stock.zones,
  );
  const facts = reportFacts(hit);
  const url = reportUrl(hit);

  async function dismiss() {
    try {
      await dismissAll(core, [match], true);
    } catch (caught) {
      toast.show({ message: errorText(caught), tone: "danger" });
      return;
    }
    toast.show({
      message: "Ausgeblendet",
      duration: UNDO_MS,
      action: {
        label: "Rückgängig",
        onAction: () => {
          dismissAll(core, [match], false).catch((caught: unknown) => {
            toast.show({ message: `Rückgängig hat nicht geklappt. ${errorText(caught)}`, tone: "danger" });
          });
        },
      },
    });
  }

  return (
    <article className={cx(styles.card, hit.level === "recall" && styles.recall)} aria-labelledby={titleId}>
      <header className={styles.head}>
        <div className={styles.mark}>
          <RecallBadge level={hit.level} />
          <span className={styles.date}>Meldung vom {formatDate(hit.date)}</span>
        </div>
        <h3 id={titleId} className={styles.title}>
          {hit.title}
        </h3>
      </header>
      <GroupList groups={groups} multiZone={stock.multiZone} />
      <p>{matchText(hit)}</p>
      {facts.length > 0 ? (
        <div className={styles.report}>
          <p className={styles.caption}>Laut Meldung</p>
          <dl className={styles.facts}>
            {facts.map(({ label, text }) => (
              <Fragment key={label}>
                <dt>{label}</dt>
                <dd>{text}</dd>
              </Fragment>
            ))}
          </dl>
        </div>
      ) : null}
      <div className={styles.actions}>
        {url !== null ? (
          <a className={styles.link} href={url} target="_blank" rel="noopener noreferrer">
            <ExternalLinkIcon size={16} aria-hidden="true" />
            Meldung ansehen
          </a>
        ) : null}
        <Button size="sm" aria-label={`Nicht betroffen: ${hit.title}`} onClick={() => dialogs.guard(dismiss)}>
          Nicht betroffen
        </Button>
        <Button
          size="sm"
          aria-label={`Entnehmen: ${hit.title}`}
          // Was wegen eines Rückrufs geht, isst niemand mehr: entsorgt, auch wenn das MHD noch gut ist.
          onClick={() => dialogs.open({ kind: "remove", verb: "take", package_ids: packageIds(match), selection: "all", reason: "discarded" })}
        >
          Entnehmen
        </Button>
      </div>
    </article>
  );
}

/** Die offenen Hinweise, das Dringendste zuerst; ohne solche nichts. `rueckrufe` ist das Ziel von Push und Bestand (`PUSH_PATHS.recalls`). */
export function RecallSection({ stock, dialogs }: RecallProps) {
  const { open } = stock.recalls;
  if (open.length === 0) {
    return null;
  }
  return (
    <Section id="rueckrufe" title="Rückrufe">
      <ul className={styles.cards}>
        {open.map((match) => (
          // Dieselbe Meldung kann mehrmals dastehen, je Stufe und Grund einmal.
          <li key={`${match.hit.key}|${match.hit.level}|${match.hit.basis}`}>
            <RecallCard match={match} stock={stock} dialogs={dialogs} />
          </li>
        ))}
      </ul>
    </Section>
  );
}

/** Der Fuß der Seite: wann geprüft wurde und wie weit das trägt, eine Störung und was ausgeblendet ist. Nur, wenn der Server prüft. */
export function RecallFoot({ stock, dialogs }: RecallProps) {
  const core = useCore();
  const toast = useToast();
  const { recalls } = useFeatures();
  const { state, dismissed } = stock.recalls;
  if (!recalls || !state) {
    return null;
  }
  const problem = problemText(state);
  const checked = checkedText(state, stock.today, stock.entries.length > 0);

  async function showAgain() {
    try {
      await dismissAll(core, dismissed, false);
    } catch (caught) {
      toast.show({ message: errorText(caught), tone: "danger" });
    }
  }

  return (
    <div className={styles.foot}>
      {problem !== null ? (
        <Notice tone="warn" icon={<WarningIcon />}>
          {problem}
        </Notice>
      ) : null}
      {moreToCome(state) ? <p>Weitere Hinweise folgen, sobald die gezeigten erledigt sind.</p> : null}
      {checked !== null ? <p>{checked}</p> : null}
      {dismissed.length > 0 ? (
        <p className={styles.dismissed}>
          {dismissedText(dismissed.length)}
          <Button size="sm" variant="ghost" onClick={() => dialogs.guard(showAgain)}>
            Wieder zeigen
          </Button>
        </p>
      ) : null}
    </div>
  );
}
