/**
 * Sync-Probleme als deutsche Sätze: was nicht übernommen wurde und warum.
 * Abgeleitet aus der Art des Befehls (`command.type`) und dem Grund (`code`).
 * Reine Logik ohne React.
 */
import {
  FEATURE_SWITCHES,
  productTitle,
  shoppingItemTitle,
  type Command,
  type Package,
  type Printer,
  type PrintJob,
  type Product,
  type RejectCode,
  type ShoppingItem,
  type SyncProblem,
  type Zone,
} from "@/contract";

/** Was die Sätze nachschlagen dürfen. Fehlt etwas, steht ein allgemeiner Ausdruck im Satz. */
export interface ProblemLookup {
  products: readonly Product[];
  zones: readonly Zone[];
  printers: readonly Printer[];
  /** Bestand und Lösch-Historie. */
  packages: readonly Package[];
  /** Die Etiketten, um bei „Stand nicht gemeldet" sagen zu können, um welches es ging. */
  printJobs?: readonly PrintJob[];
  /** Die Einkaufsliste, um einen Eintrag beim Namen nennen zu können. */
  shoppingItems?: readonly ShoppingItem[];
}

export interface ProblemText {
  /** Ein ganzer Satz: was nicht übernommen wurde und warum. */
  text: string;
  /** Was jetzt zu tun ist, falls es etwas zu tun gibt. */
  advice: string | null;
  /** Die Bearbeitung liegt in der Lösch-Historie und lässt sich dort übernehmen. */
  inHistory: boolean;
}

function quoted(name: string): string {
  return `„${name}“`;
}

/** Ein Hauptwort in den Fällen, die die Sätze brauchen. */
interface Noun {
  /** Wer? „die Zone „Keller“" (zugleich der Wen-Fall nach „für") */
  nom: string;
  /** Wem? „der Zone „Keller“" */
  dat: string;
}

function capital(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Was der Befehl tun sollte, als Satzanfang bis vor „…, weil". */
function subject(command: Command, lookup: ProblemLookup): string {
  const product = (id: string): Noun => {
    const found = lookup.products.find((candidate) => candidate.id === id);
    return found
      ? { nom: `das Produkt ${quoted(productTitle(found))}`, dat: `dem Produkt ${quoted(productTitle(found))}` }
      : { nom: "ein Produkt", dat: "einem Produkt" };
  };
  const zone = (id: string): Noun => {
    const found = lookup.zones.find((candidate) => candidate.id === id);
    return found ? { nom: `die Zone ${quoted(found.name)}`, dat: `der Zone ${quoted(found.name)}` } : { nom: "eine Zone", dat: "einer Zone" };
  };
  const printer = (id: string): Noun => {
    const found = lookup.printers.find((candidate) => candidate.id === id);
    return found
      ? { nom: `der Drucker ${quoted(found.name)}`, dat: `dem Drucker ${quoted(found.name)}` }
      : { nom: "ein Drucker", dat: "einem Drucker" };
  };
  /** „die Packung A2B3C (Basmati Reis)" */
  const pkg = (id: string, productId?: string): Noun => {
    const owner = productId ?? lookup.packages.find((candidate) => candidate.id === id)?.product_id;
    const found = owner === undefined ? undefined : lookup.products.find((candidate) => candidate.id === owner);
    const suffix = found ? ` (${productTitle(found)})` : "";
    return { nom: `die Packung ${id}${suffix}`, dat: `der Packung ${id}${suffix}` };
  };
  /** Der Name eines Eintrags der Einkaufsliste in Anführungszeichen, oder null, wenn er nicht bekannt ist. */
  const entry = (id: string): string | null => {
    const found = lookup.shoppingItems?.find((candidate) => candidate.id === id);
    if (!found) {
      return null;
    }
    const product = found.product_id === null ? undefined : lookup.products.find((candidate) => candidate.id === found.product_id);
    return quoted(shoppingItemTitle(found, product));
  };

  switch (command.type) {
    case "product.create": {
      const name = command.name?.trim() || command.barcodes?.[0];
      return `${name ? `Das Produkt ${quoted(name)}` : "Ein neues Produkt"} wurde nicht angelegt`;
    }
    case "product.update":
      return `Die Änderung an ${product(command.product_id).dat} wurde nicht übernommen`;
    case "product.add_barcode":
      return `Der Barcode ${command.barcode} wurde ${product(command.product_id).dat} nicht zugeordnet`;
    case "product.remove_barcode":
      return `Der Barcode ${command.barcode} wurde nicht von ${product(command.product_id).dat} entfernt`;
    case "product.merge":
      return `${capital(product(command.source_id).nom)} wurde nicht mit ${product(command.target_id).dat} zusammengeführt`;
    case "package.create":
      return `${capital(pkg(command.package_id, command.product_id).nom)} wurde nicht eingelagert`;
    case "package.update":
      return `Die Änderung an ${pkg(command.package_id).dat} wurde nicht übernommen`;
    case "package.remove":
      return `${capital(pkg(command.package_id).nom)} wurde nicht entnommen`;
    case "package.restore":
      return `${capital(pkg(command.package_id).nom)} wurde nicht wiederhergestellt`;
    case "zone.create":
      return `Die Zone ${quoted(command.name)} wurde nicht angelegt`;
    case "zone.update":
      return `Die Änderung an ${zone(command.zone_id).dat} wurde nicht übernommen`;
    case "zone.delete":
      return `${capital(zone(command.zone_id).nom)} wurde nicht gelöscht`;
    case "settings.update":
      return "Die Änderung an den Einstellungen des Haushalts wurde nicht übernommen";
    case "printer.create":
      return `Der Drucker ${quoted(command.name)} wurde nicht angelegt`;
    case "printer.update":
      return `Die Änderung an ${printer(command.printer_id).dat} wurde nicht übernommen`;
    case "printer.delete":
      return `${capital(printer(command.printer_id).nom)} wurde nicht gelöscht`;
    case "printer.report":
      return `Der Zustand von ${printer(command.printer_id).dat} wurde nicht gemeldet`;
    case "print.request":
      if (command.package_id) {
        return `Das Etikett für ${pkg(command.package_id).nom} wurde nicht angefordert`;
      }
      return command.zone_id ? `Das Etikett für ${zone(command.zone_id).nom} wurde nicht angefordert` : "Ein Etikett wurde nicht angefordert";
    case "print.report": {
      const job = lookup.printJobs?.find((candidate) => candidate.id === command.job_id);
      if (job?.package_id) {
        return `Der Stand des Etiketts für ${pkg(job.package_id).nom} wurde nicht übernommen`;
      }
      return job?.zone_id ? `Der Stand des Etiketts für ${zone(job.zone_id).nom} wurde nicht übernommen` : "Der Stand eines Etiketts wurde nicht übernommen";
    }
    case "shopping_item.create": {
      const found = command.product_id ? lookup.products.find((candidate) => candidate.id === command.product_id) : undefined;
      const name = command.text?.trim() || (found ? productTitle(found) : "");
      return `${name ? `Der Eintrag ${quoted(name)}` : "Ein Eintrag"} wurde nicht auf die Einkaufsliste gesetzt`;
    }
    case "shopping_item.update": {
      const name = entry(command.item_id);
      const what = name ? `${name} auf der Einkaufsliste` : "eines Eintrags der Einkaufsliste";
      // Nur Abhaken oder Wiederöffnen: das beim Namen nennen; sonst ist es eine Änderung an Text oder Menge.
      const onlyDone = command.changes.done !== undefined && command.changes.text === undefined && command.changes.quantity === undefined;
      if (onlyDone) {
        return `${command.changes.done ? "Das Abhaken" : "Das Wiederöffnen"} ${name ? `von ${what}` : what} wurde nicht übernommen`;
      }
      return `Die Änderung an ${name ? what : "einem Eintrag der Einkaufsliste"} wurde nicht übernommen`;
    }
    case "shopping_item.delete": {
      const name = entry(command.item_id);
      return name ? `Der Eintrag ${name} wurde nicht von der Einkaufsliste gelöscht` : "Ein Eintrag der Einkaufsliste wurde nicht gelöscht";
    }
    case "recall.dismiss": {
      const owners = lookup.products.filter((candidate) => lookup.packages.some((entry) => entry.product_id === candidate.id && command.package_ids.includes(entry.id)));
      const [only] = owners;
      const what = only && owners.length === 1 ? `Der Hinweis auf einen Rückruf von ${quoted(productTitle(only))}` : "Ein Hinweis auf einen Rückruf";
      return `${what} wurde nicht ${command.dismissed === false ? "wieder gezeigt" : "ausgeblendet"}`;
    }
  }
}

/** Warum der Server abgelehnt hat, als Nebensatz ohne Punkt. */
function reason(command: Command, code: RejectCode | null, message: string | null): string {
  switch (code) {
    case "invalid":
      return "weil der Server die Angaben für ungültig hält";
    case "id_conflict":
      return command.type === "package.create" ? "weil ihre ID schon vergeben ist" : "weil es diese Kennung auf dem Server schon gibt";
    case "last_zone":
      return "weil die letzte Zone nicht gelöscht werden kann";
    case "internal":
      return "weil im Server ein Fehler aufgetreten ist";
    case "not_found":
      switch (command.type) {
        case "package.create":
          return "weil es ihr Produkt oder ihre Zone auf dem Server nicht gibt";
        case "package.update":
        case "package.remove":
        case "package.restore":
          return "weil es die Packung auf dem Server nicht gibt";
        case "product.update":
        case "product.add_barcode":
        case "product.remove_barcode":
          return "weil es das Produkt auf dem Server nicht gibt";
        case "product.merge":
          return "weil es eines der beiden Produkte auf dem Server nicht gibt";
        case "zone.update":
          return "weil es die Zone auf dem Server nicht mehr gibt";
        case "zone.delete":
          return "weil es die Zone oder die Zielzone auf dem Server nicht gibt";
        case "printer.update":
        case "printer.delete":
        case "printer.report":
          return "weil es den Drucker auf dem Server nicht mehr gibt";
        case "print.request":
          return command.package_id
            ? "weil es die Packung auf dem Server nicht gibt"
            : command.zone_id
              ? "weil es die Zone auf dem Server nicht mehr gibt"
              : "weil es die Packung oder die Zone auf dem Server nicht gibt";
        case "print.report":
          return "weil es dieses Etikett auf dem Server nicht gibt";
        case "shopping_item.create":
          return "weil es das Produkt auf dem Server nicht gibt";
        default:
          return "weil es den Eintrag auf dem Server nicht gibt";
      }
    default:
      return message ? `Meldung des Servers: ${message.replace(/[.\s]+$/, "")}` : "der Server nennt keinen Grund";
  }
}

/**
 * Ein Server vor 0.8.0 kennt die Schalter unter „Funktionen“ nicht, einer vor 0.9.0 weder den für Rückrufe noch
 * `recall.dismiss`. Er lehnt den Befehl als ungültig ab, einen `settings.update` samt allem, was sonst darin steht.
 * Der allgemeine Satz („für ungültig hält“) ließe einen Fehler des Anwenders vermuten. Bei den Schaltern dieselbe
 * Bedingung wie `refusedSwitches` (features/settings/FeaturesSection.tsx). null für alles andere.
 */
function refusedByOlderServer(problem: SyncProblem, lookup: ProblemLookup): ProblemText | null {
  const { command } = problem;
  const olderServer = (what: string, unknown: string): ProblemText => ({
    text: `${what}: Der Server ist älter als die App und kennt ${unknown} noch nicht.`,
    advice: "Erst den Server aktualisieren, dann noch einmal versuchen.",
    inHistory: false,
  });
  if (problem.status !== "rejected" || problem.code !== "invalid") {
    return null;
  }
  if (command.type === "recall.dismiss") {
    return olderServer(subject(command, lookup), "Rückrufe");
  }
  if (command.type !== "settings.update") {
    return null;
  }
  const changes = Object.entries(command.changes).filter(([, value]) => value !== undefined);
  const switches: readonly string[] = FEATURE_SWITCHES;
  if (!changes.some(([key]) => switches.includes(key))) {
    return null;
  }
  // Die Seite schickt jeden Schalter für sich; stand doch mehr darin, ging auch das nicht durch.
  const others = changes.some(([key]) => !switches.includes(key));
  return others
    ? olderServer(subject(command, lookup), "einen der Schalter unter „Funktionen“")
    : olderServer("Das Umlegen eines Schalters unter „Funktionen“ wurde nicht übernommen", "ihn");
}

/**
 * Beschreibt ein Sync-Problem in einem deutschen Satz.
 *
 * - "rejected": Der Server hat die Änderung abgelehnt; sie ist verworfen. Mit eigenem Satz, wenn ein
 *   älterer Server die Schalter unter „Funktionen“ oder Rückrufe noch nicht kennt.
 * - "displaced": Die Bearbeitung traf eine schon entnommene Packung (Löschen gewinnt).
 *   Sie liegt in der Lösch-Historie und lässt sich beim Wiederherstellen übernehmen.
 */
export function describeProblem(problem: SyncProblem, lookup: ProblemLookup): ProblemText {
  const { command } = problem;
  if (problem.status === "displaced") {
    const id = "package_id" in command && command.package_id ? command.package_id : null;
    const owner = id === null ? undefined : lookup.packages.find((candidate) => candidate.id === id)?.product_id;
    const product = owner === undefined ? undefined : lookup.products.find((candidate) => candidate.id === owner);
    const what = id === null ? "einer Packung" : product ? `der Packung ${id} (${productTitle(product)})` : `der Packung ${id}`;
    return {
      text: `Die Bearbeitung ${what} kam zu spät: Die Packung war schon entnommen.`,
      advice: "Die Bearbeitung liegt in der Lösch-Historie und lässt sich dort beim Wiederherstellen übernehmen.",
      inHistory: true,
    };
  }

  const older = refusedByOlderServer(problem, lookup);
  if (older) {
    return older;
  }

  const why = reason(command, problem.code, problem.message);
  const text = why.startsWith("weil") ? `${subject(command, lookup)}, ${why}.` : `${subject(command, lookup)}; ${why}.`;
  let advice: string | null = null;
  if (problem.code === "id_conflict" && command.type === "package.create") {
    // Der Kern hat die noch nicht gedruckten Etiketten dazu schon verworfen; ein gedrucktes klebt vielleicht schon.
    advice =
      "Die Packung ist nicht im Bestand. Wurde für sie schon ein Etikett gedruckt, muss es weg: Die ID gehört einer anderen Packung. Danach die Packung neu einlagern; sie bekommt eine neue ID und ein neues Etikett.";
  } else if (problem.code === "not_found" && command.type === "print.request") {
    advice = "Das Etikett ist verworfen. Gibt es die Packung oder die Zone noch, lässt es sich dort neu anfordern.";
  } else if (problem.code === "not_found" && command.type === "print.report") {
    advice = "Für ein schon gedrucktes Etikett ändert das nichts; es bleibt gültig.";
  } else if (problem.code === "internal") {
    advice = "Bitte die Änderung noch einmal vornehmen.";
  }
  return { text, advice, inHistory: false };
}
