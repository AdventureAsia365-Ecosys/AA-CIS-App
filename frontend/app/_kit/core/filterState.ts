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
//   - The search box follows the URL: a change from outside the box replaces its text; the echo of its own write
//     does not (searchBoxAfterUrlChange).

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

type Getter = (key: string) => string;

/** Chips of option filters (selects, segments): the option's label, or the raw value no option has. */
function optionChips(list: FilterStateSpec["selects"], get: Getter): FilterChip[] {
  return (list ?? []).flatMap((s) => {
    const v = get(s.key);
    return v ? [{ id: s.key, label: s.label, value: optionLabel(s.options, v), keys: [s.key] }] : [];
  });
}

/** The date range's one chip ("a – b", "≥ a" or "≤ b"), or none. */
function dateRangeChip(dr: FilterStateSpec["dateRange"], get: Getter, formatDate: (value: string) => string): FilterChip[] {
  if (!dr) return [];
  const from = get(dr.fromKey);
  const to = get(dr.toKey);
  if (!from && !to) return [];
  const value = from && to ? `${formatDate(from)} – ${formatDate(to)}` : from ? `≥ ${formatDate(from)}` : `≤ ${formatDate(to)}`;
  return [{ id: `${dr.fromKey}|${dr.toKey}`, label: dr.label, value, keys: [dr.fromKey, dr.toKey] }];
}

/** Chips of the page's own keys that have a label. */
function extraChipList(list: FilterStateSpec["extraChips"], get: Getter): FilterChip[] {
  return (list ?? []).flatMap((x) => {
    const v = get(x.key);
    return v ? [{ id: x.key, label: x.label, value: x.valueLabel ? x.valueLabel(v) : v, keys: [x.key] }] : [];
  });
}

/** The chips of the active filters, in the bar's order. `formatDate` turns a yyyy-mm-dd value into the app's form. */
export function filterChips(spec: FilterStateSpec, get: Getter, formatDate: (value: string) => string = (v) => v): FilterChip[] {
  return [
    ...optionChips(spec.selects, get),
    ...optionChips(spec.segments, get),
    ...dateRangeChip(spec.dateRange, get, formatDate),
    ...extraChipList(spec.extraChips, get),
  ];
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

/** Every URL key the bar owns ("Clear filters" clears them all): search, selects, segments, date range, page keys. */
export function filterKeys(spec: FilterStateSpec, searchKey?: string): string[] {
  const dr = spec.dateRange;
  return [
    ...(searchKey ? [searchKey] : []),
    ...(spec.selects ?? []).map((s) => s.key),
    ...(spec.segments ?? []).map((s) => s.key),
    ...(dr ? [dr.fromKey, dr.toKey] : []),
    ...(spec.extraKeys ?? []),
  ];
}

/** Everything the FilterBar decides from its props, the URL and the width (FilterBar.tsx only draws). */
export function filterBarState(o: {
  spec: FilterStateSpec;
  get: Getter;
  formatDate: (value: string) => string;
  /** The search box's URL key, when the bar has one. */
  searchKey?: string;
  /** The text in the search box (not yet debounced into the URL). */
  typed: string;
  /** The page's own controls (`children`). */
  hasChildren: boolean;
  isPhone: boolean;
  chips: "auto" | "always" | "never";
}) {
  const { spec, get } = o;
  const keys = filterKeys(spec, o.searchKey);
  const hasControls = [spec.selects?.length, spec.segments?.length, spec.dateRange, o.hasChildren].some(Boolean);
  // Phone: the controls move into the sheet; the search box and the tools stay in the bar.
  const folded = o.isPhone && hasControls;
  return {
    keys,
    active: keys.some((k) => get(k)) || o.typed.trim() !== "",
    chipList: filterChips(spec, get, o.formatDate),
    sheetCount: activeFilterCount(spec, get),
    folded,
    hasRow2: !folded && (hasControls || keys.length > 0),
    showChips: o.chips === "always" || (o.chips === "auto" && folded),
  };
}

/** The search box after the URL's search value changed. A change from outside the box (a table's "Clear filters", a
 *  chip, back/forward) wins: the box shows the URL's value. The echo of the box's own debounced write (`written`, the
 *  trimmed text it put in the URL) is not an outside change: the box keeps what is typed, which may hold a trailing
 *  space or letters typed since the write. */
export function searchBoxAfterUrlChange(o: { url: string; written: string | null; typed: string }): string {
  return o.written !== null && o.url === o.written ? o.typed : o.url;
}
