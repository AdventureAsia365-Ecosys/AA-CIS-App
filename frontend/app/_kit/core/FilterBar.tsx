// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/FilterBar.tsx
// AA-994 S4a — list filters, upstreamed from AA-Booking `ui/booking/FilterBar.tsx` (inline styles instead of Tailwind):
// a search box, selects, a date range and "Reset filters". State lives in the URL query (`useUrlFilters`), so a
// filtered list can be bookmarked and shared; changing a filter drops the `page` key.
//
// One fixed shape on every list. Row 1: the search box, then the `tools` slot at the right. Row 2: every filter with
// its label inline ("Status [All statuses]"), all 36px high, and "Reset filters" at the right. "Reset filters" is
// always drawn (disabled while every filter is at its default), so the bar never changes width when a filter is set.
//
// `layout="toolbar"`: the bar sits inside a DataTable toolbar (`toolbarExtra`); its root is then `display: contents`,
// so row 1 shares the toolbar line with the table's own buttons and row 2 (`order: 2`, full width) drops below them.
// The toolbar must be a wrapping flex row for that (the DataTable toolbar is).
//
// AA-1235 (S300 UI audit P2-02): `segments` (one choice of a few, the kit SegmentedControl, kept in the URL like a
// select); below 768 px row 2 folds into a "Filters (n)" button that opens a sheet (the kit Drawer) holding the same
// controls, and the active filters show as removable chips under the bar (FilterChips; `chips="always"` shows them on
// a wide screen too). "Clear filters" is a muted text button (it was red): clearing filters loses nothing. The chip
// and count rules are plain functions in filterState.ts.
//
// next/navigation's useSearchParams: a statically rendered page wraps the bar in <Suspense>.

import { useEffect, useMemo, useState, useSyncExternalStore, type CSSProperties, type ReactNode } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Search, SlidersHorizontal } from "lucide-react";
import { Button, LinkButton, SegmentedControl } from "./Buttons";
import { DateField } from "./DateField";
import { Drawer } from "./Drawer";
import { FilterChips } from "./FilterChips";
import { filterBarState, searchBoxAfterUrlChange } from "./filterState";
import { formatDay } from "./format";
import { K, TYPE, RADIUS, sans, SPACE } from "./tokens";
import { KIT_MESSAGES } from "./kit.messages";
import { useLang, useT } from "./useI18n";
import { useIsPhone } from "./useMediaQuery";
import { changedQuery, pendingQueryStore, shownQuery, stillPending, withWrite, type FilterChanges } from "./urlFilters";

export interface FilterSelect {
  key: string;
  label: string;
  /** Label of the empty value (no filter). */
  allLabel: string;
  options: { value: string; label: string }[];
  /** Fixed width in px. Set it when the options load after the page (staff names, countries, facets): a native select
   *  sizes itself to its longest option, so it would grow when they arrive and shift the bar and the list below it. */
  width?: number;
}

/** AA-1235 — one choice of a few as a segmented control (the kit SegmentedControl), kept in the URL like a select.
 *  Give one option the value "" (e.g. "All"): it is the default, chosen while the key is not in the URL. */
export interface FilterSegment {
  key: string;
  label: string;
  options: { value: string; label: string }[];
}

const PENDING = pendingQueryStore(() => window);
const nothingPending = () => null;

/** Read / write list filters in the URL query. `set` / `setMany` remove empty values and the `page` key. AA-1243: a
 *  change shows at once in every reader, before the URL has moved, and the next change builds on it (urlFilters.ts). */
export function useUrlFilters() {
  const router = useRouter();
  const pathname = usePathname();
  const urlParams = useSearchParams();
  const url = urlParams.toString();
  const pending = useSyncExternalStore(PENDING.subscribe, PENDING.get, nothingPending);
  useEffect(() => { PENDING.put(stillPending(pending, pathname, url)); }, [pending, pathname, url]);
  const shown = shownQuery(pending, pathname, url);
  const params = useMemo(
    () => (shown === url ? urlParams : (new URLSearchParams(shown) as unknown as typeof urlParams)),
    [shown, url, urlParams]);
  const get = (key: string) => params.get(key) ?? "";
  function setMany(changes: FilterChanges) {
    const next = changedQuery(shownQuery(PENDING.get(), pathname, url), changes);
    PENDING.put(withWrite(PENDING.get(), pathname, url, next));
    router.replace(next ? `${pathname}?${next}` : pathname, { scroll: false });
  }
  return { get, set: (key: string, value: string | null) => setMany({ [key]: value }), setMany, params };
}

/** The look of every filter control (36px high); give page-specific controls in `children` the same style and the
 *  `FILTER_CONTROL_CLASS` class (focus ring). */
export const filterControlStyle: CSSProperties = {
  height: 36,
  boxSizing: "border-box",
  borderRadius: RADIUS.md,
  border: `1px solid ${K.borderInput}`,
  background: K.card,
  padding: `0 ${SPACE.md}`,
  fontSize: TYPE.small,
  fontFamily: sans,
  color: K.ink,
  outline: "none",
};
export const FILTER_CONTROL_CLASS = "aa-kit-filter-control";

const FILTER_CSS =
  `.${FILTER_CONTROL_CLASS}:focus{border-color:${K.accentDeep} !important;box-shadow:0 0 0 1px ${K.accentDeep}}` +
  `.${FILTER_CONTROL_CLASS}[aria-invalid="true"]{border-color:${K.danger} !important}`;

const SR_ONLY: CSSProperties = {
  position: "absolute", width: 1, height: 1, padding: 0, margin: -1, overflow: "hidden",
  clip: "rect(0, 0, 0, 0)", whiteSpace: "nowrap", border: 0,
};

/** An inline label + control pair, the one shape of every filter (use it for page-specific controls too). */
export function FilterField({ label, children, as = "label", stacked = false }: {
  label: string;
  children: ReactNode;
  as?: "label" | "div";
  /** AA-1235: the label above the control at full width (the phone filter sheet). */
  stacked?: boolean;
}) {
  const Tag = as;
  return (
    <Tag
      data-kit-filter=""
      style={stacked
        ? { display: "flex", flexDirection: "column", alignItems: "stretch", minWidth: 0, gap: SPACE.xs, fontFamily: sans }
        : { display: "flex", minWidth: 0, maxWidth: "100%", alignItems: "center", gap: 6, fontFamily: sans }}
    >
      <span style={{ flexShrink: 0, whiteSpace: "nowrap", fontSize: TYPE.caption, fontWeight: 500, color: K.muted }}>{label}</span>
      {children}
    </Tag>
  );
}

export function FilterBar({
  search,
  selects = [],
  segments = [],
  dateRange,
  extraKeys = [],
  extraChips = [],
  chips: chipsMode = "auto",
  tools,
  children,
  layout = "block",
  testId = "kit-filterbar",
}: {
  search?: { key?: string; placeholder: string };
  selects?: FilterSelect[];
  /** AA-1235: one choice of a few (SegmentedControl) per entry, in the URL. */
  segments?: FilterSegment[];
  dateRange?: { fromKey: string; toKey: string; label: string };
  /** URL keys owned by `children` controls: they count as active filters and "Clear filters" clears them. */
  extraKeys?: string[];
  /** AA-1235: chips for `extraKeys` (a label, and the value's label when the raw value is an id). */
  extraChips?: { key: string; label: string; valueLabel?: (value: string) => string }[];
  /** AA-1235: the active-filter chips: "auto" (default) = on a phone only, where the controls are in the sheet;
   *  "always" = on every width; "never". */
  chips?: "auto" | "always" | "never";
  /** Tools at the right of row 1, after the search box (e.g. Export CSV on a list without a DataTable toolbar). */
  tools?: ReactNode;
  /** Page-specific controls in row 2 (wrap each in FilterField). */
  children?: ReactNode;
  /** "toolbar": inside a DataTable toolbar (root `display: contents`). */
  layout?: "block" | "toolbar";
  /** Root test id; the reset button is `<testId>-reset`. */
  testId?: string;
}) {
  const t = useT(KIT_MESSAGES);
  const lang = useLang();
  const isPhone = useIsPhone();
  const [sheetOpen, setSheetOpen] = useState(false);
  const { get, set, setMany } = useUrlFilters();
  const searchKey = search?.key ?? "q";
  const urlQ = get(searchKey);
  const [q, setQ] = useState(urlQ);
  // The box follows the URL when it changes outside the box (a table's "Clear filters", a chip, back/forward); the
  // echo of the box's own write keeps what is typed (filterState.ts searchBoxAfterUrlChange). React's
  // "previous value in state" pattern: no effect, no extra paint with the old text.
  const [seenUrlQ, setSeenUrlQ] = useState(urlQ);
  const [written, setWritten] = useState<string | null>(null);
  if (urlQ !== seenUrlQ) {
    setSeenUrlQ(urlQ);
    setWritten(null);
    setQ(searchBoxAfterUrlChange({ url: urlQ, written, typed: q }));
  }

  // Debounce the search box into the URL (~300 ms). setState only in the timer callback.
  useEffect(() => {
    if (!search) return;
    if (q === urlQ) return;
    const id = window.setTimeout(() => {
      const value = q.trim();
      setWritten(value);
      set(searchKey, value || null);
    }, 300);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const { keys, active, chipList, sheetCount, folded, hasRow2, showChips } = filterBarState({
    spec: { selects, segments, dateRange, extraChips, extraKeys },
    get,
    formatDate: (v) => formatDay(v, lang),
    searchKey: search && searchKey,
    typed: q,
    hasChildren: !!children,
    isPhone,
    chips: chipsMode,
  });
  const clearAll = () => {
    setQ("");
    setMany(Object.fromEntries(keys.map((k) => [k, null])));
  };
  const removeChip = (id: string) => {
    const chip = chipList.find((c) => c.id === id);
    if (chip) setMany(Object.fromEntries(chip.keys.map((k) => [k, null])));
  };

  /** The filter controls: in row 2 (wide) or stacked in the sheet (phone). */
  const controls = (stacked: boolean) => (
    <>
      {selects.map((s) => (
        <FilterField key={s.key} label={s.label} stacked={stacked}>
          <select
            value={get(s.key)}
            onChange={(e) => set(s.key, e.target.value || null)}
            className={FILTER_CONTROL_CLASS}
            style={{
              ...filterControlStyle, minWidth: 0, maxWidth: "100%",
              ...(stacked ? { width: "100%" } : s.width ? { width: s.width } : {}),
            }}
          >
            <option value="">{s.allLabel}</option>
            {s.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </FilterField>
      ))}
      {segments.map((s) => (
        <FilterField key={s.key} label={s.label} as="div" stacked={stacked}>
          <SegmentedControl
            label={s.label}
            size="sm"
            options={s.options}
            value={get(s.key)}
            onChange={(v) => set(s.key, v || null)}
            testId={`${testId}-seg-${s.key}`}
          />
        </FilterField>
      ))}
      {dateRange && (
        <FilterField label={dateRange.label} as="div" stacked={stacked}>
          <span style={{ display: "flex", minWidth: 0, alignItems: "center", gap: SPACE.xs }}>
            <DateField
              aria-label={t("rangeFrom", dateRange.label)}
              placeholder={t("dateFrom")}
              value={get(dateRange.fromKey)}
              max={get(dateRange.toKey) || undefined}
              onChange={(v) => set(dateRange.fromKey, v || null)}
              className={FILTER_CONTROL_CLASS}
              style={{ ...filterControlStyle, width: 132 }}
            />
            <span aria-hidden style={{ color: K.muted2 }}>–</span>
            <DateField
              aria-label={t("rangeTo", dateRange.label)}
              placeholder={t("dateTo")}
              value={get(dateRange.toKey)}
              min={get(dateRange.fromKey) || undefined}
              onChange={(v) => set(dateRange.toKey, v || null)}
              className={FILTER_CONTROL_CLASS}
              style={{ ...filterControlStyle, width: 132 }}
            />
          </span>
        </FilterField>
      )}
      {children}
    </>
  );

  return (
    <div
      className="aa-kit-filterbar"
      role="search"
      data-testid={testId}
      style={
        layout === "toolbar"
          ? { display: "contents" }
          : { display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: SPACE.md, rowGap: SPACE.md, minWidth: 0,
            fontFamily: sans }
      }
    >
      <style href="aa-kit-filterbar" precedence="default">{FILTER_CSS}</style>
      {search && (
        <label
          data-kit-filter-row="1"
          style={{ position: "relative", minWidth: folded ? 0 : 200, maxWidth: 420, flex: "1 1 240px" }}
        >
          <span style={SR_ONLY}>{search.placeholder}</span>
          <Search
            size={15}
            aria-hidden
            style={{
              position: "absolute", left: 12, top: "50%", transform: "translateY(-50%)", color: K.muted2,
              pointerEvents: "none",
            }}
          />
          <input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder={search.placeholder}
            className={FILTER_CONTROL_CLASS}
            style={{ ...filterControlStyle, width: "100%", paddingLeft: 36 }}
          />
        </label>
      )}
      {folded && (
        <span data-kit-filter-row="1" style={{ order: 1, display: "inline-flex" }}>
          <Button variant="secondary" size="sm" onClick={() => setSheetOpen(true)} aria-haspopup="dialog"
            aria-expanded={sheetOpen} testId={`${testId}-open`} style={{ height: 36 }}>
            <SlidersHorizontal size={14} aria-hidden /> {t("filtersButton", sheetCount)}
          </Button>
        </span>
      )}
      {tools && (
        <span data-kit-filter-row="1" style={{ order: 1, marginLeft: "auto", display: "flex", alignItems: "center", gap: SPACE.sm }}>
          {tools}
        </span>
      )}
      {hasRow2 && (
        <div
          data-kit-filter-row="2"
          style={{
            order: 2, display: "flex", minWidth: 0, flexBasis: "100%", flexWrap: "wrap", alignItems: "center",
            columnGap: 10, rowGap: SPACE.sm, fontFamily: sans,
          }}
        >
          {controls(false)}
          {keys.length > 0 && (
            <LinkButton
              tone="muted"
              disabled={!active}
              testId={`${testId}-reset`}
              onClick={clearAll}
              style={{ marginLeft: "auto", height: 36, padding: `0 ${SPACE.xs}`, whiteSpace: "nowrap" }}
            >
              {t("resetFilters")}
            </LinkButton>
          )}
        </div>
      )}
      {showChips && chipList.length > 0 && (
        <div data-kit-filter-row="3" style={{ order: 3, flexBasis: "100%", minWidth: 0 }}>
          <FilterChips chips={chipList} onRemove={removeChip} onClear={clearAll} testId={`${testId}-chips`} />
        </div>
      )}
      {folded && (
        <Drawer
          open={sheetOpen}
          onClose={() => setSheetOpen(false)}
          title={t("filtersTitle")}
          testId={`${testId}-sheet`}
          footer={
            <span style={{ display: "flex", width: "100%", alignItems: "center", justifyContent: "space-between", gap: SPACE.md }}>
              <LinkButton tone="muted" disabled={!active} onClick={clearAll} testId={`${testId}-sheet-clear`}>
                {t("resetFilters")}
              </LinkButton>
              <Button size="sm" onClick={() => setSheetOpen(false)} testId={`${testId}-sheet-done`}>
                {t("showResults")}
              </Button>
            </span>
          }
        >
          <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, fontFamily: sans }}>{controls(true)}</div>
        </Drawer>
      )}
    </div>
  );
}
