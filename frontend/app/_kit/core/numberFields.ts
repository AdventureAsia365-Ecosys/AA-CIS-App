// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/numberFields.ts
// AA-1243 — the pure rules of the kit's typed fields: number text (NumberStepper, PercentField) and the day of a year
// (MonthDayField). No React and no clock, so the fields, the pages and the tests use the same rules.
//
// Numbers stay decimal text: a value is read into whole units and a scale (BigInt), never into a float, so
// 0.1 + 0.2 is "0.3" and "12.50" is compared exactly.

/** A limit or a step as an app's API sends it: a number, a decimal string, or nothing. */
export type NumberLimit = number | string | null | undefined;

export type NumberTextError = "notNumber" | "belowMin" | "aboveMax" | "tooManyDecimals";

type Decimal = { units: bigint; scale: number };

const ZERO = BigInt(0);
const NUMBER_TEXT = /^(-?)(\d+)(?:\.(\d+))?$/;

function pow10(n: number): bigint {
  return BigInt(`1${"0".repeat(n)}`);
}

function decimalOf(text: string): Decimal | null {
  const m = NUMBER_TEXT.exec(text);
  if (!m) return null;
  const units = BigInt(m[2] + (m[3] ?? ""));
  return { units: m[1] ? -units : units, scale: (m[3] ?? "").length };
}

/** A limit or step as a decimal; nothing when it is unset or unreadable (then it does not limit). A very small or
 *  large number prints with an exponent ("1e-7"), which is shifted into plain digits. */
function limitOf(limit: NumberLimit): Decimal | null {
  if (limit == null) return null;
  const [digits, exponent] = String(limit).trim().toLowerCase().split("e");
  const base = decimalOf(digits);
  if (!base || exponent === undefined) return base;
  const shift = Number(exponent);
  if (!Number.isInteger(shift)) return null;
  const scale = base.scale - shift;
  return scale >= 0 ? { units: base.units, scale } : { units: base.units * pow10(-scale), scale: 0 };
}

function unitsAt(d: Decimal, scale: number): bigint {
  return d.units * pow10(scale - d.scale);
}

function compare(a: Decimal, b: Decimal): number {
  const scale = Math.max(a.scale, b.scale);
  const diff = unitsAt(a, scale) - unitsAt(b, scale);
  return diff < ZERO ? -1 : diff > ZERO ? 1 : 0;
}

/** Plain digits without trailing zeros after the point: "13", "0.3", "-2.5". */
function decimalText({ units, scale }: Decimal): string {
  const negative = units < ZERO;
  const digits = String(negative ? -units : units).padStart(scale + 1, "0");
  const whole = digits.slice(0, digits.length - scale);
  const fraction = scale > 0 ? digits.slice(-scale).replace(/0+$/, "") : "";
  return `${negative ? "-" : ""}${whole}${fraction ? `.${fraction}` : ""}`;
}

function rangeError(n: Decimal, min: NumberLimit, max: NumberLimit): "belowMin" | "aboveMax" | null {
  const low = limitOf(min);
  if (low && compare(n, low) < 0) return "belowMin";
  const high = limitOf(max);
  return high && compare(n, high) > 0 ? "aboveMax" : null;
}

/** Reads a typed number: null for an empty box, the trimmed text, or why it is not accepted. The digits stay as typed
 *  ("12.50" is not shortened) and an out-of-range number is reported, never changed. The decimal mark is a point: "12,5"
 *  is not a number, because "1,000" could be read two ways. `decimals` counts the digits written after the point. */
export function parseNumberText(
  text: string | null | undefined,
  { min, max, decimals = 0 }: { min?: NumberLimit; max?: NumberLimit; decimals?: number } = {},
): { value: string } | { error: NumberTextError } | null {
  const value = (text ?? "").trim();
  if (value === "") return null;
  const n = decimalOf(value);
  if (!n) return { error: "notNumber" };
  if (n.scale > decimals) return { error: "tooManyDecimals" };
  const error = rangeError(n, min, max);
  return error ? { error } : { value };
}

/** The value one step on (a negative step goes down), exact in decimals and kept inside min / max.
 *  - A step that would pass a limit lands on it; a value outside the range steps back to the nearest limit.
 *  - At or past the limit in the step's direction the value comes back unchanged (the button is then disabled).
 *  - An empty box starts at 0, or at the nearest limit when 0 is out of range. Text that is no number is unchanged. */
export function stepValue(value: string | null | undefined, step: NumberLimit, min?: NumberLimit, max?: NumberLimit): string {
  const text = value ?? "";
  const by = limitOf(step);
  if (!by || by.units === ZERO) return text;
  const low = limitOf(min);
  const high = limitOf(max);
  const into = (d: Decimal) => (low && compare(d, low) < 0 ? low : high && compare(d, high) > 0 ? high : d);
  if (text.trim() === "") return decimalText(into({ units: ZERO, scale: 0 }));
  const from = decimalOf(text.trim());
  if (!from) return text;
  const up = by.units > ZERO;
  const limit = up ? high : low;
  if (limit && (up ? compare(from, limit) >= 0 : compare(from, limit) <= 0)) return text;
  const scale = Math.max(from.scale, by.scale);
  return decimalText(into({ units: unitsAt(from, scale) + unitsAt(by, scale), scale }));
}

// ── The day of a year ("MM-DD") ──────────────────────────────────────────────────────────────────────────────────

const MONTH_DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];

/** The days of a month (1 to 12), 29 for February (the value has no year); 31 while no month is chosen. */
export function daysInMonth(month: number): number {
  return MONTH_DAYS[month - 1] ?? 31;
}

/** "03-31" as its month and day; null when the text is not a day of the year ("02-30", "3-1"). */
export function parseMonthDay(value: string | null | undefined): { month: number; day: number } | null {
  const m = /^(\d{2})-(\d{2})$/.exec(value ?? "");
  if (!m) return null;
  const month = Number(m[1]);
  const day = Number(m[2]);
  return month >= 1 && month <= 12 && day >= 1 && day <= daysInMonth(month) ? { month, day } : null;
}

/** The stored text of a month and a day: monthDayText(2, 29) is "02-29". */
export function monthDayText(month: number, day: number): string {
  return `${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}
