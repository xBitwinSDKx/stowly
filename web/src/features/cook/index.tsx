import { useMemo, useState } from "react";
import { useLocation } from "react-router";

import { ROUTES } from "@/contract";
import { useFeatures } from "@/app/features";
import { Page, PageLoading } from "@/app/Page";
import { groupByProduct, withoutRecalls } from "@/features/stock/model";
import { useStock, type StockData } from "@/features/stock/useStock";
import { EmptyState, Section } from "@/ui";
import { ButtonLink } from "@/ui/base";
import { ChefHatIcon, SettingsIcon } from "@/ui/icons";

import { AiIdeas } from "./AiIdeas";
import { Ingredients } from "./Ingredients";
import { cookCandidates, ingredientTerms, preselect, requestedIds, type Ingredient } from "./model";
import { SearchLinks } from "./SearchLinks";

const TITLE = "Was koche ich?";
const DESCRIPTION = "Rezeptideen aus dem Vorrat, zuerst mit dem, was bald abläuft.";

/** Seit 0.8.0: wo „Was koche ich?“ und die Vorschläge von Claude ein- und ausgeschaltet werden. */
const FEATURES = { pathname: ROUTES.settings, hash: "#funktionen" };

/** Eine gewählte Zutat, wie die Seite sie sich merkt: welcher Kandidat, mit welchem Begriff. */
interface Choice {
  key: string;
  term: string;
}

function CookContent({ stock, search, ai }: { stock: StockData; search: string; ai: boolean }) {
  const groups = useMemo(() => groupByProduct(withoutRecalls(stock.entries), stock.zones), [stock.entries, stock.zones]);
  // In den Karten von Claude steht auch, was seit dem Auftrag nur noch mit Hinweis auf einen Rückruf da ist.
  const byProduct = useMemo(
    () => new Map([...groupByProduct(stock.entries, stock.zones), ...groups].map((group) => [group.product_id, group])),
    [stock.entries, stock.zones, groups],
  );
  const candidates = useMemo(() => cookCandidates(groups), [groups]);
  // Die Vorwahl gilt beim Öffnen; was danach im Bestand geschieht, ändert die Wahl nicht, nur was wegfällt.
  const [choices, setChoices] = useState<Choice[]>(() => preselect(candidates, requestedIds(search)).map((candidate) => ({ key: candidate.key, term: candidate.term })));
  const ingredients = useMemo(() => {
    const byKey = new Map(candidates.map((candidate) => [candidate.key, candidate]));
    return choices.flatMap((choice): Ingredient[] => {
      const candidate = byKey.get(choice.key);
      return candidate ? [{ candidate, term: choice.term }] : [];
    });
  }, [candidates, choices]);

  if (candidates.length === 0 && cookCandidates([...byProduct.values()]).length > 0) {
    // Zutaten sind da, aber nur mit Hinweis auf einen Rückruf: „Nichts im Vorrat“ stimmte nicht.
    return (
      <EmptyState
        icon={<ChefHatIcon size={26} />}
        title="Erst die Rückrufe prüfen"
        actions={
          <ButtonLink to={{ pathname: ROUTES.warnings, hash: "#rueckrufe" }} variant="primary">
            Zu den Rückrufen
          </ButtonLink>
        }
      >
        Zu allem mit Namen im Vorrat passt eine Meldung. Was dort „Nicht betroffen“ ist, schlägt diese Seite wieder vor.
      </EmptyState>
    );
  }

  if (candidates.length === 0) {
    return (
      <EmptyState
        icon={<ChefHatIcon size={26} />}
        title="Nichts im Vorrat"
        actions={
          <ButtonLink to={ROUTES.stock} variant="primary">
            Zum Bestand
          </ButtonLink>
        }
      >
        Sobald etwas mit Namen eingelagert ist, schlägt diese Seite Rezepte daraus vor.
      </EmptyState>
    );
  }

  return (
    <>
      <Section title="Zutaten" description="Vorgewählt ist, was bald abläuft, das Dringendste zuerst.">
        <Ingredients ingredients={ingredients} candidates={candidates} onChange={(next) => setChoices(next.map((entry) => ({ key: entry.candidate.key, term: entry.term })))} />
      </Section>
      <Section title="Rezepte suchen" description="Bei Cookidoo (Thermomix) und Chefkoch, mit den Begriffen der Zutaten. Das geht auch ohne Verbindung zum Server.">
        <SearchLinks terms={ingredientTerms(ingredients)} />
      </Section>
      {ai ? (
        <Section title="Vorschläge von Claude" id="claude" description="Drei Gerichte, die den Vorrat aufbrauchen, mit den gewählten Zutaten vorn.">
          <AiIdeas ingredients={ingredients} groups={byProduct} />
        </Section>
      ) : null}
    </>
  );
}

/**
 * Was koche ich? (seit 0.6.0; docs/plan-0.6.md): Zutaten aus dem Vorrat, vorgewählt nach Dringlichkeit,
 * als Chips mit Suchbegriff; Such-Links zu Cookidoo und Chefkoch, die die App selbst baut (auch offline);
 * darunter Vorschläge von Claude über den Server. `?mit=<Produkt-ID>` wählt genau diese Zutaten vor.
 *
 * Seit 0.8.0 lässt sich beides unter „Funktionen“ ausschalten (`useFeatures`): „Was koche ich?“ ganz,
 * dann zeigt die Adresse nur den Weg zum Schalter; oder nur die Vorschläge von Claude, dann bleiben
 * Zutaten und Such-Links.
 *
 * Seit 0.9.0 ist eine Packung mit offenem Hinweis auf einen Rückruf keine Zutat (`withoutRecalls`).
 */
export function CookPage() {
  const features = useFeatures();
  return features.cook ? <CookView ai={features.ai} /> : <CookOff />;
}

/** Die Seite selbst, solange „Was koche ich?“ an ist. */
function CookView({ ai }: { ai: boolean }) {
  const stock = useStock();
  const { search } = useLocation();
  return (
    <Page title={TITLE} description={DESCRIPTION}>
      {stock.ready ? <CookContent key={search} stock={stock} search={search} ai={ai} /> : <PageLoading label="Vorrat wird geladen …" />}
    </Page>
  );
}

/** Ausgeschaltet: was das heißt und wo es wieder angeht. Fragt weder den Bestand noch den Server. */
function CookOff() {
  return (
    <Page title={TITLE}>
      <EmptyState
        icon={<ChefHatIcon size={26} />}
        title="„Was koche ich?“ ist ausgeschaltet"
        actions={
          <ButtonLink to={FEATURES} icon={<SettingsIcon />}>
            Zu den Einstellungen
          </ButtonLink>
        }
      >
        Der Schalter steht in den Einstellungen unter „Funktionen“ und gilt für alle Geräte. Mit ihm ruhen auch die Vorschläge von Claude; ein gespeicherter API-Schlüssel
        bleibt.
      </EmptyState>
    </Page>
  );
}
