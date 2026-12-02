// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/changeDiff.ts
// AA-1226 (S300 UI/UX audit, internal-keys finding) — the words of a before / after change, for ChangeDiff.tsx and for
// any text that carries stored values (an audit summary). Staff never read a raw key, enum, id or ISO string:
//   field keys      "trip_plan_id" -> "Trip plan", "start_date" -> "Start date" (or the app's own label)
//   enum values     "pre_departure" -> the app's label, else "Pre departure" (format.ts enumLabel)
//   ids             a UUID -> the name the app resolved for it, else "Linked record" (the id only in the tooltip)
//   dates, instants "2026-12-04" -> "4 Dec 2026"; "2026-12-03T00:12+00:00" -> the viewer's local date and time
//   booleans        Yes / No; lists joined; a nested object as "Label: value" pairs
// Pure (no React): the component and unit tests call the same functions. The UI language comes in a DiffFormat
// (ChangeDiff.tsx useDiffFormat builds it from the kit i18n).

import { enumLabel, isEnumToken, isIsoDay } from "./format";

/** The formatters and words of one UI language (ChangeDiff.tsx `useDiffFormat`). */
export interface DiffFormat {
  /** A calendar day "YYYY-MM-DD" -> "4 Dec 2026". */
  day: (value: string) => string;
  /** An instant with a zone -> the viewer's local date and time. */
  instant: (value: string) => string;
  yes: string;
  no: string;
  /** The text of an id that has no resolved name. */
  linked: string;
}

/** What the app knows about its own fields and values. */
export interface DiffLabels {
  /** Field key -> label ("pax" -> "Travellers"); a key not listed is put in words. */
  fieldLabels?: Readonly<Record<string, string>>;
  /** The label of an enum value of a field (`status` + "on_trip" -> "On trip"); nullish -> the value in words. */
  valueLabel?: (field: string, value: string) => string | null | undefined;
  /** Id -> display name (resolved by the server for the ids on screen). */
  names?: Readonly<Record<string, string>>;
}

export interface DiffCell {
  /** The text shown; "" when the side has no value (rendered as a dash). */
  text: string;
  /** A tooltip with the stored value when the text is a label for it (an id, an enum, a timestamp). */
  title?: string;
}

export interface ChangeRow {
  field: string;
  label: string;
  before: DiffCell;
  after: DiffCell;
  changed: boolean;
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const UUID_IN_TEXT = /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi;
// An instant written by a server: date, time, optional seconds and fraction, and a zone (Z or an offset). A time with no
// zone is left as written: its zone is unknown.
const INSTANT = String.raw`\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}(?::?\d{2})?)`;
const INSTANT_RE = new RegExp(`^${INSTANT}$`);
const INSTANT_IN_TEXT = new RegExp(`\\b${INSTANT}(?![\\d:])`, "g");
const DAY_IN_TEXT = /\b\d{4}-\d{2}-\d{2}\b/g;
// An id fragment a server wrote into a sentence or label ("from hold 1e629798", "Departure 07d2d49d… · Room"): exactly 8
// lower-case hex characters with a digit and a letter, as a word of its own (not a hex colour, not part of a UUID).
const FRAGMENT_IN_TEXT = /(^|\s)(?=[0-9a-f]{0,7}\d)(?=[0-9a-f]{0,7}[a-f])[0-9a-f]{8}…?(?=$|[\s·,;:)\]])/g;
// A stored label that starts with a UUID ("<tour uuid> 2026-12-04") or is a lower-case kind and 8 digits
// ("hold 12345678": an all-digit id prefix).
const UUID_LEAD = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?:\s|$)/i;
const KIND_DIGITS = /^[a-z][a-z ]{0,30} \d{8}$/;
// An enum key inside free text: lower-case words joined by underscores ("pre_departure"), never a plain word.
// Not part of an e-mail, a path or a file name ("first_name@…", "price_setup.xlsx").
const ENUM_IN_TEXT = /(?<![\w@./-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w@/-]|\.\w)/g;
const MAX_LIST = 10;
const MAX_PAIRS = 6;

/** True for a full UUID. */
export function isUuid(value: unknown): value is string {
  return typeof value === "string" && UUID_RE.test(value);
}

/** True when a label is an id rather than a name: a UUID, or a run of 8+ hex characters with both digits and letters,
 *  alone or after one word ("1e629798", "hold 1e629798", "1e629798…"), a text that starts with a UUID, or a
 *  lower-case kind and an 8-digit id prefix ("hold 12345678"). Such a text is never a primary label. */
export function looksLikeId(text: string | null | undefined): boolean {
  const t = (text ?? "").trim().replace(/…$/, "");
  if (!t) return false;
  if (UUID_RE.test(t) || UUID_LEAD.test(t) || KIND_DIGITS.test(t)) return true;
  const m = /^(?:[A-Za-z][A-Za-z ]{0,30} )?([0-9a-f-]{8,})$/i.exec(t);
  return !!m && /\d/.test(m[1]) && /[a-f]/i.test(m[1]);
}

/** A field key in words: the app's label, else the key without its `_id` / `_ids` ending, in sentence case. */
export function fieldWords(field: string, labels?: DiffLabels): string {
  const own = labels?.fieldLabels?.[field];
  if (own) return own;
  if (field === "id") return "ID";
  const base = field.replace(/_ids?$/, "");
  return enumLabel(isEnumToken(base) ? base : field);
}

function enumWords(field: string, value: string, labels?: DiffLabels): string {
  return labels?.valueLabel?.(field, value) || enumLabel(value);
}

/** Free text with stored values in it (an audit summary): instants in local time, days formatted, known ids named
 *  (an id with no name reads "Linked record"), id fragments dropped ("from hold 1e629798" -> "from hold"), enum keys
 *  in words, "->" as an arrow. Other text is left as written. A name is localized too (a departure name carries its
 *  ISO day). */
export function localizeText(text: string, fmt: DiffFormat, labels?: DiffLabels): string {
  return text
    .replace(FRAGMENT_IN_TEXT, "")
    .replace(UUID_IN_TEXT, (id) => {
      const name = labels?.names?.[id.toLowerCase()] ?? labels?.names?.[id];
      // The name goes through the steps below like the rest of the text (its ISO day is formatted once).
      return name ? name.replace(UUID_IN_TEXT, fmt.linked) : fmt.linked;
    })
    .replace(INSTANT_IN_TEXT, (v) => fmt.instant(v))
    .replace(DAY_IN_TEXT, (v) => (isIsoDay(v) ? fmt.day(v) : v))
    .replace(ENUM_IN_TEXT, (v) => enumWords("", v, labels))
    .replace(/\s->\s/g, " → ")
    .trimStart();
}

/** The kinds of stored value, each with its own formatter in VALUE_TEXT. */
type ValueKind = "empty" | "boolean" | "number" | "string" | "list" | "object" | "other";
type ValueText = (field: string, value: unknown, fmt: DiffFormat, labels?: DiffLabels) => DiffCell;

const KIND_OF_TYPE: Readonly<Record<string, ValueKind>> = {
  boolean: "boolean", number: "number", string: "string", object: "object",
};

function valueKind(value: unknown): ValueKind {
  if (value === undefined || value === null || value === "") return "empty";
  if (Array.isArray(value)) return "list";
  return KIND_OF_TYPE[typeof value] ?? "other";
}

/** The name the app resolved for an id (keys are lower case; the id as written is tried too). */
function resolvedName(id: string, labels?: DiffLabels): string | undefined {
  const names = labels?.names;
  return names?.[id.toLowerCase()] ?? names?.[id];
}

function idText(id: string, fmt: DiffFormat, labels?: DiffLabels): DiffCell {
  const name = resolvedName(id, labels);
  return { text: name ? localizeText(name, fmt, labels) : fmt.linked, title: id };
}

function stringText(field: string, value: unknown, fmt: DiffFormat, labels?: DiffLabels): DiffCell {
  const s = value as string;
  if (isUuid(s)) return idText(s, fmt, labels);
  if (INSTANT_RE.test(s)) return { text: fmt.instant(s), title: s };
  if (isIsoDay(s)) return { text: fmt.day(s) };
  if (isEnumToken(s)) return { text: enumWords(field, s, labels), title: s };
  return { text: localizeText(s, fmt, labels) };
}

/** The text of one item of a list or one value of a pair: a dash when it has none. */
function itemText(field: string, value: unknown, fmt: DiffFormat, labels?: DiffLabels): string {
  return diffValueText(field, value, fmt, labels).text || "—";
}

/** "+n" for the items past `max`, else nothing. */
function overflow(count: number, max: number): string[] {
  return count > max ? [`+${count - max}`] : [];
}

function listText(field: string, value: unknown, fmt: DiffFormat, labels?: DiffLabels): DiffCell {
  const items = value as unknown[];
  const parts = items.slice(0, MAX_LIST).map((v) => itemText(field, v, fmt, labels));
  return { text: [...parts, ...overflow(items.length, MAX_LIST)].join(", ") };
}

function objectText(_field: string, value: unknown, fmt: DiffFormat, labels?: DiffLabels): DiffCell {
  const entries = Object.entries(value as Record<string, unknown>);
  const pairs = entries.slice(0, MAX_PAIRS).map(([k, v]) => `${fieldWords(k, labels)}: ${itemText(k, v, fmt, labels)}`);
  return { text: [...pairs, ...overflow(entries.length, MAX_PAIRS)].join("; ") };
}

const VALUE_TEXT: Readonly<Record<ValueKind, ValueText>> = {
  empty: () => ({ text: "" }),
  boolean: (_field, value, fmt) => ({ text: value ? fmt.yes : fmt.no }),
  number: (_field, value) => ({ text: String(value) }),
  string: stringText,
  list: listText,
  object: objectText,
  other: (_field, value) => ({ text: String(value) }),
};

/** One stored value as text (see the file header). `field` picks the enum labels. */
export function diffValueText(field: string, value: unknown, fmt: DiffFormat, labels?: DiffLabels): DiffCell {
  return VALUE_TEXT[valueKind(value)](field, value, fmt, labels);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asRecord(value: unknown): Record<string, unknown> {
  return isRecord(value) ? value : {};
}

function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
}

function isBlank(value: unknown): boolean {
  return (value ?? null) === null;
}

type ChangeRowsResult = { rows: ChangeRow[]; unchanged: number };

function fieldRow(field: string, before: unknown, after: unknown, changed: boolean, fmt: DiffFormat, labels?: DiffLabels): ChangeRow {
  return {
    field, label: fieldWords(field, labels), changed,
    before: diffValueText(field, before, fmt, labels), after: diffValueText(field, after, fmt, labels),
  };
}

/** Two plain values: one "value" row, none when both sides are empty. */
function plainRows(before: unknown, after: unknown, fmt: DiffFormat, labels?: DiffLabels): ChangeRowsResult {
  if (before == null && after == null) return { rows: [], unchanged: 0 };
  return { rows: [fieldRow("value", before, after, !same(before, after), fmt, labels)], unchanged: 0 };
}

/** One row per field of two records: an update keeps the changed fields and counts the rest; a create or delete keeps
 *  every field that has a value on either side. */
function recordRows(
  b: Record<string, unknown>,
  a: Record<string, unknown>,
  update: boolean,
  hidden: ReadonlySet<string>,
  fmt: DiffFormat,
  labels?: DiffLabels,
): ChangeRowsResult {
  const fields = [...new Set([...Object.keys(b), ...Object.keys(a)])].filter((f) => !hidden.has(f));
  const rows: ChangeRow[] = [];
  let unchanged = 0;
  for (const field of fields) {
    const changed = !same(b[field], a[field]);
    if (update && !changed) unchanged += 1;
    else if (update || !isBlank(b[field]) || !isBlank(a[field])) {
      rows.push(fieldRow(field, b[field], a[field], update ? changed : true, fmt, labels));
    }
  }
  return { rows, unchanged };
}

/** The rows of a change. An update (both sides are objects) lists only the fields that changed and counts the rest
 *  in `unchanged`; a create or delete (one side) lists every field it has. Two plain values make one "value" row.
 *  `hide` drops fields that are not worth a row (internal ids the page already names). */
export function changeRows(
  before: unknown,
  after: unknown,
  fmt: DiffFormat,
  labels?: DiffLabels & { hide?: readonly string[] },
): ChangeRowsResult {
  if (!isRecord(before) && !isRecord(after)) return plainRows(before, after, fmt, labels);
  const hidden = new Set(labels?.hide ?? []);
  const update = isRecord(before) && isRecord(after);
  return recordRows(asRecord(before), asRecord(after), update, hidden, fmt, labels);
}
