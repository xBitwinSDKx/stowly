/**
 * Ein nachgestellter älterer Druckdienst als HTTP-Server unter 127.0.0.1: Er antwortet auf `/v1/health`
 * und `POST /v1/jobs/{id}` so, wie es ein Druckdienst dieser Version täte, ohne dessen Code. Damit prüfen
 * die Tests, was die App einem älteren Pi schickt und was nicht (docs/etiketten.md, 4.1).
 *
 * - `/v1/health` nennt Version, `template_schemas` (fehlt vor 0.5.0, dann kann der Dienst nur Format 1)
 *   und mit `?nonce=` den Nachweis über das Token, wie der echte Dienst. `certificate` und `network` gibt
 *   es erst seit 0.8.0; ein älterer Dienst nennt sie nicht.
 * - `POST /v1/jobs/{id}` nimmt nur Vorlagen der Formate an, die er meldet, und „druckt“ sie sofort
 *   (`printed`). Ein anderes Format lehnt er ab, mit dem Satz des Renderers von 0.7.1.
 *
 * Er führt Buch über jede Anfrage (Methode und Pfad) und über jeden eingereichten Auftrag samt Vorlage.
 */
import { createHmac, randomUUID } from "node:crypto";
import { createServer, type IncomingMessage, type Server } from "node:http";
import type { AddressInfo } from "node:net";

export interface OldPrintOptions {
  /** Die Version, die der Dienst meldet, etwa "0.7.1". */
  version: string;
  /** Die Formate, die er rendert; null: Er meldet keine (vor 0.5.0), kann also nur Format 1. */
  templateSchemas: number[] | null;
  /** Das Token des Dienstes (mindestens 16 Zeichen). */
  token: string;
}

/** Ein Auftrag, wie er beim Dienst ankam. */
export interface OldPrintJob {
  id: string;
  template: Record<string, unknown> | null;
}

export interface OldPrintService {
  /** Adresse ohne Schrägstrich am Ende, etwa "http://127.0.0.1:53124". */
  readonly url: string;
  readonly token: string;
  /** Jede Anfrage als „METHODE /pfad“, in ihrer Reihenfolge. */
  readonly received: string[];
  /** Jeder eingereichte Auftrag, auch abgelehnte. */
  readonly jobs: OldPrintJob[];
  close(): Promise<void>;
}

function readBody(request: IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    request.on("data", (chunk: Buffer) => chunks.push(chunk));
    request.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    request.on("error", reject);
  });
}

/** Startet den nachgestellten Dienst mit einem Drucker „bild“ für die 62-mm-Rolle. */
export async function startOldPrintService(options: OldPrintOptions): Promise<OldPrintService> {
  const bootId = randomUUID();
  const received: string[] = [];
  const jobs: OldPrintJob[] = [];
  // Ohne Angabe kann ein Druckdienst nur Format 1 (docs/etiketten.md, 4.1).
  const renders = options.templateSchemas ?? [1];

  const server: Server = createServer((request, response) => {
    const url = new URL(request.url ?? "/", "http://127.0.0.1");
    received.push(`${request.method ?? "GET"} ${url.pathname}`);
    response.setHeader("content-type", "application/json");
    response.setHeader("cache-control", "no-store");
    if (request.method === "GET" && url.pathname === "/v1/health") {
      const nonce = url.searchParams.get("nonce");
      response.end(
        JSON.stringify({
          app: "stowly-print",
          version: options.version,
          protocol: 1,
          boot_id: bootId,
          uptime_s: 12,
          proof: nonce === null ? null : createHmac("sha256", options.token).update(nonce).digest("hex"),
          host: null,
          printers: [
            {
              name: "bild",
              driver: "image",
              model: null,
              capabilities: { dpi: 300, media: { width_mm: 62, length_mm: null, printable_px: 696 }, cutter: true, colors: ["black"], status_query: true, confirms_print: true },
              status: { reachable: true, ready: true, media_detected: null, errors: [] },
            },
          ],
          ...(options.templateSchemas === null ? {} : { template_schemas: options.templateSchemas }),
        }),
      );
      return;
    }
    const job = /^\/v1\/jobs\/([^/]+)$/.exec(url.pathname);
    if (job && request.method === "POST") {
      void readBody(request).then((text) => {
        let template: Record<string, unknown> | null = null;
        try {
          const body = JSON.parse(text) as { template?: unknown };
          template = typeof body.template === "object" && body.template !== null ? (body.template as Record<string, unknown>) : null;
        } catch {
          template = null;
        }
        const id = job[1] ?? "";
        jobs.push({ id, template });
        const schema = template?.schema;
        if (typeof schema !== "number" || !renders.includes(schema)) {
          response.statusCode = 422;
          response.end(JSON.stringify({ error: { code: "invalid_request", message: `Die Vorlage hat ein unbekanntes Format (schema ${String(schema)}).`, details: null } }));
          return;
        }
        response.statusCode = 201;
        response.end(JSON.stringify({ id, state: "printed", printer: "bild", boot_id: bootId, error: null, position: null }));
      });
      return;
    }
    response.statusCode = 404;
    response.end(JSON.stringify({ error: { code: "not_found", message: "Unbekannt.", details: null } }));
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const url = `http://127.0.0.1:${String((server.address() as AddressInfo).port)}`;

  return {
    url,
    token: options.token,
    received,
    jobs,
    close: async () => {
      server.closeAllConnections();
      await new Promise<void>((resolve) => server.close(() => resolve()));
    },
  };
}
