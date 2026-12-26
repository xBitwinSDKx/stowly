/**
 * Kalendertag und Monat in der Zeitzone des Servers (STOWLY_TIMEZONE), über `Intl`.
 *
 * Die Tests nehmen „heute" und den laufenden Monat aus den Antworten des Servers (`updated_at`
 * des Sensors, `end` der Statistik) und rechnen Zeitpunkte damit um: So wackelt nichts, wenn ein
 * Test über Mitternacht läuft.
 */

function parts(timezone: string, moment: Date | string): Record<"year" | "month" | "day", string> {
  const formatter = new Intl.DateTimeFormat("en-CA", { timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit" });
  const found = formatter.formatToParts(typeof moment === "string" ? new Date(moment) : moment);
  const part = (type: Intl.DateTimeFormatPartTypes) => found.find((entry) => entry.type === type)?.value ?? "";
  return { year: part("year").padStart(4, "0"), month: part("month"), day: part("day") };
}

/** Kalendertag eines Zeitpunkts in der Zeitzone, "YYYY-MM-DD". */
export function dayIn(timezone: string, moment: Date | string): string {
  const { year, month, day } = parts(timezone, moment);
  return `${year}-${month}-${day}`;
}

/** Kalendermonat eines Zeitpunkts in der Zeitzone, "YYYY-MM". */
export function monthIn(timezone: string, moment: Date | string): string {
  const { year, month } = parts(timezone, moment);
  return `${year}-${month}`;
}

/** Alle Monate von `start` bis `end` ("YYYY-MM"), beide eingeschlossen, aufsteigend. */
export function monthsFrom(start: string, end: string): string[] {
  const index = (month: string) => Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7)) - 1;
  const result: string[] = [];
  for (let current = index(start); current <= index(end); current += 1) {
    result.push(`${String(Math.floor(current / 12)).padStart(4, "0")}-${String((current % 12) + 1).padStart(2, "0")}`);
  }
  return result;
}

/** Ein Monat `n` Monate vor oder nach `month` ("YYYY-MM"). */
export function shiftMonth(month: string, n: number): string {
  const current = Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7)) - 1 + n;
  return `${String(Math.floor(current / 12)).padStart(4, "0")}-${String((current % 12) + 1).padStart(2, "0")}`;
}

/**
 * Eine Zeitzone, in der es gerade zwischen `hour` Uhr und der vollen Stunde danach ist. Es gibt sie für jede Stunde: Die
 * Zonen reichen von 12 Stunden nach bis 14 Stunden vor UTC. Die IANA-Namen `Etc/GMT±N` haben das umgekehrte
 * Vorzeichen: `Etc/GMT-3` liegt drei Stunden vor UTC.
 */
export function zoneAt(hour: number, now: Date = new Date()): string {
  let offset = hour - now.getUTCHours();
  if (offset > 14) {
    offset -= 24;
  } else if (offset < -12) {
    offset += 24;
  }
  if (offset === 0) {
    return "Etc/GMT";
  }
  return offset > 0 ? `Etc/GMT-${String(offset)}` : `Etc/GMT+${String(-offset)}`;
}

/**
 * Seit 0.8.0: eine Zeitzone, in der es gerade Mittag ist (zwischen 12 und 13 Uhr). Ein Server in dieser
 * Zone hat für die nächsten elf Stunden dasselbe „heute“: Tests, die Tage wörtlich erwarten, laufen so zu
 * jeder Tageszeit gleich und nie über Mitternacht.
 */
export function noonZone(now: Date = new Date()): string {
  return zoneAt(12, now);
}
