// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/filterState.ts
// AA-1235 — what the FilterBar shows about its own state, as plain functions (no React, no router): the chips of the
// active filters ("Country: Vietnam") and the count on the phone "Filters (n)" button. FilterBar.tsx reads the URL
// and draws; this file decides, so a unit test checks the rules without a Next.js router.
//
// Rules:
//   - A chip per active filter in the order of the bar: selects, segments, the date range, then the page's own keys
//     (`extraChips`). The search box never makes a chip: it stays visible on every width.
//   - A select or segment chip shows the option's label, not the raw URL value; a value no option has (an old link)
//     still shows, as the raw value, so the person can remove it.
//   - The date range is one chip ("Created: 01/10/2026 – 31/10/2026", or one side only); removing it clears both keys.
//   - A segment's default is its option with the value "" (an "All" option): that state is not a filter.
//   - The phone button counts the chips plus the page's own keys that have no chip label (extraKeys).

export interface FilterOption {
  value: string;
  label: string;
}

/** One chip of an active filter. `keys` are the URL keys its remove button clears. */
export interface FilterChip {
  id: string;
  label: string;
  value: string;
  keys: string[];
}

export interface FilterStateSpec {
  selects?: { key: string; label: string; options: FilterOption[] }[];
  segments?: { key: string; label: string; options: FilterOption[] }[];
  dateRange?: { fromKey: string; toKey: string; label: string };
  /** The page's own controls (FilterBar `children`) that have a chip: the URL key, its label, the value's label. */
  extraChips?: { key: string; label: string; valueLabel?: (value: string) => string }[];
  /** The page's own URL keys (FilterBar `extraKeys`): they count as filters even without a chip. */
  extraKeys?: string[];
}

function optionLabel(options: FilterOption[], value: string): string {
  return options.find((o) => o.value === value)?.label ?? value;
}

/** The chips of the active filters, in the bar's order. `formatDate` turns a yyyy-mm-dd value into the app's form. */
export function filterChips(
  spec: FilterStateSpec,
  get: (key: string) => string,
  formatDate: (value: string) => string = (v) => v,
): FilterChip[] {
  const chips: FilterChip[] = [];
  for (const s of spec.selects ?? []) {
    const v = get(s.key);
    if (v) chips.push({ id: s.key, label: s.label, value: optionLabel(s.options, v), keys: [s.key] });
  }
  for (const s of spec.segments ?? []) {
    const v = get(s.key);
    if (v) chips.push({ id: s.key, label: s.label, value: optionLabel(s.options, v), keys: [s.key] });
  }
  const dr = spec.dateRange;
  if (dr) {
    const from = get(dr.fromKey);
    const to = get(dr.toKey);
    if (from || to) {
      const value = from && to ? `${formatDate(from)} – ${formatDate(to)}` : from ? `≥ ${formatDate(from)}` : `≤ ${formatDate(to)}`;
      chips.push({ id: `${dr.fromKey}|${dr.toKey}`, label: dr.label, value, keys: [dr.fromKey, dr.toKey] });
    }
  }
  for (const x of spec.extraChips ?? []) {
    const v = get(x.key);
    if (v) chips.push({ id: x.key, label: x.label, value: x.valueLabel ? x.valueLabel(v) : v, keys: [x.key] });
  }
  return chips;
}

/** The number on the phone "Filters (n)" button: every active chip plus each set page key without a chip. */
export function activeFilterCount(spec: FilterStateSpec, get: (key: string) => string): number {
  const chips = filterChips(spec, get);
  const withChip = new Set(chips.flatMap((c) => c.keys));
  const extra = (spec.extraKeys ?? []).filter((k) => get(k) && !withChip.has(k)).length;
  return chips.length + extra;
}

/** The chip's visible text ("Country: Vietnam"); the remove button's name starts with the kit's "Remove". */
export function chipText(chip: Pick<FilterChip, "label" | "value">): string {
  return `${chip.label}: ${chip.value}`;
}
