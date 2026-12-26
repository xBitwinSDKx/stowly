/**
 * Ein nachgebildetes Portal der Lebensmittelwarnungen als HTTP-Server unter 127.0.0.1, für die Tests der Rückrufe
 * gegen den echten Stowly-Server (recalls.e2e.test.ts). Der Server lädt seine Liste hier, wenn er mit
 * `--dev --recall-url http://127.0.0.1:<port>` läuft; das echte Portal fragt kein Test.
 *
 * Es antwortet auf jede Anfrage mit derselben Liste in der Form, die der Server liest (server/stowly/recallfeed.py):
 * RSS mit Titel, Adresse, Zeitpunkt und einer Beschreibung als HTML mit benannten Feldern. Darin stehen die Meldungen
 * des Tests (`reports`) und 25 belanglose (`others`): Unter 20 nähme der Server die Liste nicht an. Marken, Firmen und
 * Meldungen sind erfunden.
 *
 * Es führt Buch über jede Anfrage: Methode, ganze Adresse, alle Kopfzeilen und den Rumpf. Mit jeder Antwort setzt es
 * ein Cookie; zurückkommen darf es nie.
 */
import { createServer, type IncomingHttpHeaders, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";

/** Eine Meldung. Was fehlt, nennt sie nicht. Die Texte der Felder sind HTML, wie beim Portal. */
export interface PortalReport {
  /** Macht ihre Adresse eindeutig (`reportUrl`). */
  number: number;
  title: string;
  /** Wann sie erschien. Ändert das Portal eine Meldung, bleibt die Adresse, und der Zeitpunkt ist neu. */
  published: string;
  /** Feld „Haltbarkeit“. */
  bestBefore: string;
  /** Feld „Produktbezeichnung“. Einen Barcode erkennt der Server nur hinter „EAN“ oder einem ähnlichen Wort. */
  product?: string;
  lots?: string;
  reason?: string;
  manufacturer?: string;
}

export interface PortalRequest {
  method: string;
  /** Pfad samt Abfrage, wie angefragt. */
  path: string;
  headers: IncomingHttpHeaders;
  /** Der Rumpf als Text; leer ohne. */
  body: string;
}

const BRANDS = ["Beispielkost", "Beispielhof", "Musterkost", "Mustergarten", "Testkost"];
const GOODS = ["Erbsensuppe", "Grillkäse", "Kräutertee", "Nussriegel", "Rapsöl"];

/** Sie passen zu nichts im Bestand: Ihr MHD liegt Jahre zurück. */
const OTHERS: readonly PortalReport[] = BRANDS.flatMap((brand, row) =>
  GOODS.map((goods, column) => ({
    number: 1000 + row * GOODS.length + column,
    title: `${brand} ${goods}`,
    published: "2026-11-13T09:30:00Z",
    bestBefore: `${String(row + 10)}.0${String(column + 1)}.2019`,
    reason: "Fremdkörper",
    manufacturer: `${brand} GmbH, Musterstadt`,
  })),
);

/** Die Adresse einer Meldung beim echten Portal: Nur solche nimmt der Server an. Abrufen darf sie niemand. */
export function reportUrl(number: number): string {
  return `https://www.lebensmittelwarnung.de/___meldung-${String(number)}.html`;
}

function escapeXml(text: string): string {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function itemOf(report: PortalReport): string {
  const fields: [string, string | undefined][] = [
    ["Grund der Meldung", report.reason],
    ["Hersteller / Inverkehrbringer", report.manufacturer],
    ["Produktbezeichnung/ -beschreibung", report.product],
    ["Haltbarkeit", report.bestBefore],
    ["Chargennummer / Los-Kennzeichnung", report.lots],
  ];
  const description = fields.map(([name, text]) => (text === undefined ? "" : `<b>${name}:</b> ${text}<br/>`)).join("");
  const published = new Date(report.published).toUTCString().replace("GMT", "+0000");
  return `<item><title>${escapeXml(report.title)}</title><link>${reportUrl(report.number)}</link><pubDate>${published}</pubDate><description>${escapeXml(description)}</description></item>`;
}

async function readBody(request: IncomingMessage): Promise<string> {
  const chunks: Buffer[] = [];
  for await (const chunk of request) {
    chunks.push(chunk as Buffer);
  }
  return Buffer.concat(chunks).toString("utf8");
}

export class FakePortal {
  /** Die Meldungen, um die es im Test geht. */
  reports: readonly PortalReport[] = [];
  /** Die belanglosen dazu. */
  others: readonly PortalReport[] = OTHERS;
  /** Der Status jeder Antwort. */
  status = 200;
  /** Ein langsames Portal: Jede Antwort wartet darauf. */
  hold: Promise<void> | null = null;
  /** Alle Anfragen in ihrer Reihenfolge. */
  readonly requests: PortalRequest[] = [];
  /** Adresse ohne Schrägstrich am Ende, etwa "http://127.0.0.1:53124". */
  url = "";
  private server: Server | null = null;

  async start(): Promise<void> {
    const server = createServer((request, response) => {
      void this.handle(request, response).catch(() => response.destroy());
    });
    await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
    this.server = server;
    this.url = `http://127.0.0.1:${String((server.address() as AddressInfo).port)}`;
  }

  async close(): Promise<void> {
    const server = this.server;
    this.server = null;
    if (server) {
      server.closeAllConnections();
      await new Promise<void>((resolve) => server.close(() => resolve()));
    }
  }

  private async handle(request: IncomingMessage, response: ServerResponse): Promise<void> {
    const body = await readBody(request);
    this.requests.push({ method: request.method ?? "", path: request.url ?? "", headers: request.headers, body });
    await this.hold;
    const items = [...this.reports, ...this.others].map(itemOf).join("");
    response.writeHead(this.status, { "content-type": "text/xml;charset=utf-8", "set-cookie": "besuch=1; Path=/" });
    response.end(`<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Alle Meldungen</title>${items}</channel></rss>`);
  }
}
