// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/format.ts
// AA-994 S4a — money, calendar-day and relative-time helpers of the kit, upstreamed from AA-Booking
// (`ui/booking/Money.tsx`, `ui/booking/dates.ts`, `ui/booking/DateText.tsx`). Money.tsx, DateText.tsx and
// DateField.tsx render with them.
//
// Pure and import-free on purpose: unit tests (CIS lib/kitFormat.test.mjs) load this file with Node's type stripping,
// which resolves only relative files with their extension. The `lang` argument is the kit UI language ("en" | "vi",
// core/i18n.ts) written out, so this file needs no import; components pass `useLang()`.
//
// Formats (one per UI language, never the runtime locale, so server and client render the same text):
//   formatMoney("1845", "USD")        -> "1,845.00 USD"   (vi: "1.845,00 USD")   the one money rule, AA-1248 (below)
//   formatUsd(12.3, { form: "whole" }) -> "12 USD"        KPI tiles; "unit" for a price per call (sub-cent digits)
//   formatDay("2026-10-09")           -> "9 Oct 2026"     (vi: "9 thg 10, 2026") a calendar day, never shifted by zone
//   parseDayInput("28/10/2026")       -> "2026-10-28"     day first, never US order
//   relativeParts(t, now)             -> { unit: "h", n: 3 }  for "3 h ago"; null when older than 7 days
//   formatNumber(4859)                -> "4,859"          (vi: "4.859")  grouped digits, AA-1234

type UiLang = "en" | "vi";

const NUMBER_LOCALE: Readonly<Record<UiLang, string>> = { en: "en-GB", vi: "vi-VN" };

// ── money ───────────────────────────────────────────────────────────────────────────────────────────────────────

const minorUnitsCache = new Map<string, number>();

/** The currency's minor units (USD 2, VND 0, KWD 3), so amounts always show them; 2 for an unknown or bad code. */
export function minorUnits(code: string): number {
  if (!/^[A-Z]{3}$/.test(code)) return 2;
  let digits = minorUnitsCache.get(code);
  if (digits === undefined) {
    try {
      digits = new Intl.NumberFormat("en", { style: "currency", currency: code }).resolvedOptions()
        .maximumFractionDigits ?? 2;
    } catch {
      digits = 2;
    }
    minorUnitsCache.set(code, digits);
  }
  return digits;
}

// The one money display rule (AA-1248, S300 UI audit P2-14). USD is the only currency the platform offers (S295,
// setting cis.billing.enabled_currencies); a stored value in another currency keeps its own code. Every app shows money
// through formatMoney / formatUsd (or the Money component) and never with toFixed / toLocaleString / a "$" of its own
// (eslint-kit rule 15 `no-raw-money`):
//   - the mark: the amount, a space, the ISO code ("1,845.00 USD"); never a bare "$", so a figure reads the same in
//     every app, a document and an export;
//   - the form says the precision, by where the amount sits:
//       "cents" (default; tables, totals, budgets, prices): the currency's minor units, "1,845.00 USD"; an amount
//               below one minor unit is "<0.01 USD", never a row of zeros;
//       "whole" (KPI tiles, chart axes): whole units, "1,845 USD"; below one unit "<1 USD"; `compact` from a
//               thousand: "12.3K USD";
//       "unit"  (a price per call, per 1K tokens, per night): sub-cent digits only here, up to 4 significant digits
//               below one unit ("0.00026 USD / 1K tokens"); the unit is `per` or the column header;
//     `exact` (a stored value people edit: a setting, a bound, a proposal): every digit of the amount as given, never
//               rounded, at least the minor units ("0.002 USD", "0.125 USD", "2.00 USD");
//     a chart axis in the "whole" form needs whole-number ticks (Recharts `allowDecimals={false}`), or 0.5 and 0.75
//     both read "<1 USD";
//   - the sign: "-12.00 USD" for a negative amount; `signed` writes "+12.00 USD" for a change (never "+0.00");
//   - rounding: half away from zero (Intl), on the amount as given (formatted, never re-computed).

/** Where an amount sits, which sets its precision (AA-1248): see the rule above. */
export type MoneyForm = "whole" | "cents" | "unit";

export interface MoneyOptions {
  /** Default "cents". */
  form?: MoneyForm;
  /** The unit of a "unit" amount, already in the UI language ("call", "1K tokens"): "0.0042 USD / call". */
  per?: string;
  /** "+12.00 USD" for a change; zero and an empty value carry no sign. */
  signed?: boolean;
  /** "whole" form only: "12.3K USD" from a thousand. */
  compact?: boolean;
  /** Every digit of the amount as given, never rounded, at least the minor units ("0.002 USD"): a stored value people
   *  edit (a setting, its bounds, a proposal), where rounding would hide the value in force. Overrides `form`. */
  exact?: boolean;
}

type FixedFormat = (d: number, max?: number) => (n: number) => string;

function fixedFormat(locale: string): FixedFormat {
  return (d, max = d) => new Intl.NumberFormat(locale, { minimumFractionDigits: d, maximumFractionDigits: max }).format;
}

/** "whole" form: whole units, "<1" below one, compact ("12.3K") from a thousand when asked. */
function wholeDigits(abs: number, locale: string, compact: boolean): string {
  const fixed = fixedFormat(locale);
  if (abs === 0) return fixed(0)(0);
  if (abs < 1) return `<${fixed(0)(1)}`;
  if (!compact || abs < 1000) return fixed(0)(abs);
  // Upper-case K / M in English (en-GB writes "12.3k", "1.3m": a lower-case m reads as minutes or metres).
  const compactLocale = locale === NUMBER_LOCALE.en ? "en" : locale;
  return new Intl.NumberFormat(compactLocale, { notation: "compact", maximumFractionDigits: 1 }).format(abs);
}

/** "cents" and "unit" forms: the minor units; "<0.01" below one minor unit ("cents"), or up to 4 significant digits
 *  below one unit ("unit": 0.5 -> "0.50", 0.0123 -> "0.0123", 0.00026 -> "0.00026"). */
function minorDigits(abs: number, digits: number, form: MoneyForm, locale: string): string {
  const fixed = fixedFormat(locale);
  if (abs === 0) return fixed(digits)(0);
  if (form === "unit" && abs < 1) {
    return fixed(digits, Math.min(12, Math.max(digits, Math.ceil(-Math.log10(abs)) + 3)))(abs);
  }
  const step = 10 ** -digits;
  return abs < step ? `<${fixed(digits)(step)}` : fixed(digits)(abs);
}

/** The decimals of `abs` as written in its shortest form (0.002 -> 3, 1.5e-7 -> 8), at most 20. */
function writtenDecimals(abs: number): number {
  const [mantissa, exp] = String(abs).split("e");
  const frac = (mantissa.split(".")[1] ?? "").length;
  return Math.min(20, Math.max(0, frac - Number(exp ?? 0)));
}

/** The `exact` digits: all the written decimals, at least the currency's minor units. */
function exactDigits(abs: number, digits: number, locale: string): string {
  const d = Math.max(digits, writtenDecimals(abs));
  return fixedFormat(locale)(d)(abs);
}

/** "-" for a negative amount, "+" for a positive one when `signed`, nothing for zero. */
function moneySign(n: number, signed: boolean | undefined): string {
  if (n === 0) return "";
  if (n < 0) return "-";
  return signed ? "+" : "";
}

/** The digits of `abs` in `form` for the currency `code` ("" = no code: 2 decimals). */
function moneyBody(abs: number, code: string, form: MoneyForm, locale: string, compact: boolean,
  exact = false): string {
  if (exact) return exactDigits(abs, code ? minorUnits(code) : 2, locale);
  if (form === "whole") return wholeDigits(abs, locale, compact);
  return minorDigits(abs, code ? minorUnits(code) : 2, form, locale);
}

/**
 * Money in the one display rule (above): the amount plus its ISO code, "1,845.00 USD". Amounts arrive from APIs as
 * decimal strings or numbers; they are formatted, never re-computed. Empty or unreadable: "—". No code: the number
 * alone, with 2 decimals.
 */
export function formatMoney(
  amount: string | number | null | undefined,
  currency: string | null | undefined,
  lang: UiLang = "en",
  opts: MoneyOptions = {},
): string {
  const n = toFiniteNumber(amount);
  if (n === null) return "—";
  const code = (currency || "").toUpperCase().trim();
  const form = opts.form ?? "cents";
  const body = moneyBody(Math.abs(n), code, form, NUMBER_LOCALE[lang] ?? "en-GB", !!opts.compact, !!opts.exact);
  const text = `${moneySign(n, opts.signed)}${body}${code ? ` ${code}` : ""}`;
  return form === "unit" && opts.per ? `${text} / ${opts.per}` : text;
}

/** A USD amount in the one display rule: formatUsd(1845) -> "1,845.00 USD", formatUsd(12345, { form: "whole",
 *  compact: true }) -> "12.3K USD", formatUsd(0.00026, { form: "unit", per: "1K tokens" }) -> "0.00026 USD / 1K
 *  tokens". USD is the base currency (core/currency.ts BASE_CURRENCY); "—" for an empty value. */
export function formatUsd(
  amount: string | number | null | undefined,
  opts: MoneyOptions & { lang?: UiLang } = {},
): string {
  return formatMoney(amount, "USD", opts.lang ?? "en", opts);
}

// ── plain numbers (AA-1234) ─────────────────────────────────────────────────────────────────────────────────────

/** A count or measure with the UI language's digit grouping: formatNumber(4859) -> "4,859" (vi: "4.859"). At most
 *  `maxDecimals` decimals (default 2, trailing zeros dropped); `signed` writes "+12" / "-3" (never "+0"), for a delta.
 *  Empty or unreadable: "—". */
export function formatNumber(
  value: number | string | null | undefined,
  lang: UiLang = "en",
  opts: { maxDecimals?: number; signed?: boolean } = {},
): string {
  const n = toFiniteNumber(value);
  if (n === null) return "—";
  return new Intl.NumberFormat(NUMBER_LOCALE[lang] ?? "en-GB", {
    maximumFractionDigits: Math.max(0, Math.min(6, opts.maxDecimals ?? 2)),
    signDisplay: opts.signed ? "exceptZero" : "auto",
  }).format(n);
}

/** A number from a number or a numeric string; null for empty or unreadable. */
function toFiniteNumber(value: number | string | null | undefined): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : null;
}

// ── calendar days ───────────────────────────────────────────────────────────────────────────────────────────────
// A date-only value ("2026-10-09": a due date, a trip start) is a calendar day, not an instant: `new Date()` reads it
// as UTC midnight and shows the day before west of Greenwich, so days are always formatted in UTC here.

const ISO_DAY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

const MONTHS: Readonly<Record<string, number>> = {
  jan: 1, january: 1, feb: 2, february: 2, mar: 3, march: 3, apr: 4, april: 4, may: 5, jun: 6, june: 6,
  jul: 7, july: 7, aug: 8, august: 8, sep: 9, sept: 9, september: 9, oct: 10, october: 10, nov: 11, november: 11,
  dec: 12, december: 12,
};

function pad2(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

/** The ISO day for year / month / day, or null when that day does not exist (31 Feb). */
function toIsoDay(y: number, m: number, d: number): string | null {
  if (!Number.isInteger(y) || !Number.isInteger(m) || !Number.isInteger(d)) return null;
  if (y < 1900 || y > 2999 || m < 1 || m > 12 || d < 1) return null;
  const t = new Date(Date.UTC(y, m - 1, d));
  if (t.getUTCFullYear() !== y || t.getUTCMonth() !== m - 1 || t.getUTCDate() !== d) return null;
  return `${y}-${pad2(m)}-${pad2(d)}`;
}

/** True for a real calendar day written "YYYY-MM-DD". */
export function isIsoDay(value: string | null | undefined): value is string {
  if (!value) return false;
  const m = ISO_DAY_RE.exec(value);
  return !!m && toIsoDay(Number(m[1]), Number(m[2]), Number(m[3])) === value;
}

const DAY_FORMAT = { day: "numeric", month: "short", year: "numeric" } as const;

/** "2026-10-09" -> "9 Oct 2026" with no time-zone shift. A full timestamp is shown as the viewer's day; empty,
 *  unreadable or a day that does not exist ("2026-02-30"): "—". */
export function formatDay(value: string | null | undefined, lang: UiLang = "en"): string {
  if (!value) return "—";
  const locale = NUMBER_LOCALE[lang] ?? "en-GB";
  if (!isIsoDay(value)) {
    if (ISO_DAY_RE.test(value)) return "—";
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? "—" : d.toLocaleDateString(locale, DAY_FORMAT);
  }
  const [y, m, d] = value.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(locale, { ...DAY_FORMAT, timeZone: "UTC" });
}

/** What a person typed in a date field -> "YYYY-MM-DD", "" for an empty field, null when it is not a date.
 *  Accepts day-first numbers ("28/10/2026", "28-10-2026", "28.10.26"), English month names ("28 Oct 2026",
 *  "Oct 28 2026") and ISO ("2026-10-28"). Never month-first numbers: "10/11/2026" is 10 November. */
export function parseDayInput(text: string): string | null {
  const t = text.trim().toLowerCase().replace(/,/g, " ").replace(/\s+/g, " ");
  if (t === "") return "";
  let m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(t);
  if (m) return toIsoDay(Number(m[1]), Number(m[2]), Number(m[3]));
  m = /^(\d{1,2})[/.\-\s](\d{1,2})[/.\-\s](\d{2}|\d{4})$/.exec(t);
  if (m) {
    const y = m[3].length === 2 ? 2000 + Number(m[3]) : Number(m[3]);
    return toIsoDay(y, Number(m[2]), Number(m[1]));
  }
  m = /^(\d{1,2})(?:st|nd|rd|th)? ([a-z]+)\.? (\d{4})$/.exec(t);
  if (m && MONTHS[m[2]]) return toIsoDay(Number(m[3]), MONTHS[m[2]], Number(m[1]));
  m = /^([a-z]+)\.? (\d{1,2})(?:st|nd|rd|th)? (\d{4})$/.exec(t);
  if (m && MONTHS[m[1]]) return toIsoDay(Number(m[3]), MONTHS[m[1]], Number(m[2]));
  return null;
}

// ── relative time ───────────────────────────────────────────────────────────────────────────────────────────────

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

export type RelativeParts = { unit: "now" } | { unit: "min" | "h" | "d"; n: number };

/** How long ago an instant was, for list "Updated" columns: under a minute (or in the future) "now", then whole
 *  minutes, hours, days; null when older than 7 days (show the absolute date) or unreadable. DateText words it. */
export function relativeParts(value: string | number | Date, now: number = Date.now()): RelativeParts | null {
  const t = value instanceof Date ? value.getTime() : new Date(value).getTime();
  if (Number.isNaN(t)) return null;
  const diff = now - t;
  if (diff < MINUTE) return { unit: "now" };
  if (diff < HOUR) return { unit: "min", n: Math.floor(diff / MINUTE) };
  if (diff < DAY) return { unit: "h", n: Math.floor(diff / HOUR) };
  if (diff < 7 * DAY) return { unit: "d", n: Math.floor(diff / DAY) };
  return null;
}

// ── Enum labels (AA-1199) ─────────────────────────────────────────────────────────────────────────────────────────
// A raw machine value shown as a label ("held_volume" -> "Held volume", "llm" -> "LLM"). The kit Badge applies it to a
// plain lower-case token child, so a status written straight from the API reads in sentence case without upper case.
const ENUM_ACRONYMS: Readonly<Record<string, string>> = {
  ai: "AI", api: "API", aws: "AWS", dfs: "DFS", id: "ID", llm: "LLM", pii: "PII", seo: "SEO", sla: "SLA", url: "URL",
  csv: "CSV", pdf: "PDF", gpt: "GPT", rds: "RDS", ecs: "ECS", s3: "S3", cpu: "CPU", ok: "OK", vat: "VAT", sms: "SMS",
};

/** True for a raw lower-case machine token: "held_volume", "ingested", "s1_generate" (no space, no capital). */
export function isEnumToken(value: string): boolean {
  return /^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$/.test(value);
}

/** "held_volume" -> "Held volume"; known acronyms in capitals ("llm_error" -> "LLM error"); other text unchanged. */
export function enumLabel(value: string): string {
  if (!isEnumToken(value)) return value;
  const words = value.split("_").map((w) => ENUM_ACRONYMS[w] ?? w);
  const first = words[0];
  words[0] = first === first.toLowerCase() ? first.charAt(0).toUpperCase() + first.slice(1) : first;
  return words.join(" ");
}
