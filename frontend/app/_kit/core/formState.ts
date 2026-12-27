// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/formState.ts
// AA-1238 — the pure rules of the kit form hook (core/useKitForm.ts): what is unsaved, which errors show, and how a
// save or a newer server value meets what the person typed meanwhile. No React, no DOM.

/** One form's values: plain JSON-like values by field name (text, numbers as text, booleans, lists of them). */
export type FormValues = Record<string, unknown>;
export type FieldName<V> = Extract<keyof V, string>;
export type FieldErrors<V> = Partial<Record<FieldName<V>, string>>;

const same = (a: unknown, b: unknown) => a === b || JSON.stringify(a) === JSON.stringify(b);
export const fieldNames = <V extends object>(values: V) => Object.keys(values) as FieldName<V>[];

/** True when a field differs from the saved values. */
export function isUnsaved<V extends object>(values: V, saved: V): boolean {
  return fieldNames(values).some((k) => !same(values[k], saved[k]));
}

/** The fields still at `from` move to `to`; what was changed since stays as typed. */
export function moveUntouched<V extends object>(values: V, from: V, to: V): V {
  const next = { ...values };
  for (const k of fieldNames(to)) if (same(values[k], from[k])) next[k] = to[k];
  return next;
}

/** The names that have an error, in the order given. */
export function invalidNames<V>(errors: FieldErrors<V>): FieldName<V>[] {
  return (Object.keys(errors) as FieldName<V>[]).filter((k) => !!errors[k]);
}

/** The errors to show: the page's own rule for a field that was left, and what the server refused until it changes. */
export function shownErrors<V>(
  own: FieldErrors<V>, touched: ReadonlySet<string>, refused: FieldErrors<V>,
): FieldErrors<V> {
  const shown: FieldErrors<V> = {};
  for (const k of invalidNames(own)) if (touched.has(k)) shown[k] = own[k];
  for (const k of invalidNames(refused)) shown[k] = refused[k];
  return shown;
}
