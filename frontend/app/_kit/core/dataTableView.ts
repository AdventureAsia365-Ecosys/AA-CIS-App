// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/dataTableView.ts
// AA-1236 (S300 UI audit P2-03) — the DataTable's view rules as plain functions (no React), so a unit test checks
// them without rendering:
//   - bodyState: what the body shows. "nomatch" when rows exist but the search or filters hide every one (the table's
//     own search box, or the page says `filtered`), "empty" when there is nothing at all, else "rows". A filtered
//     list that shows "No hand-made tours yet" reads as data loss; "No rows match" + "Clear filters" does not.
//   - lightChrome: the whole list fits the smallest page size, so the pager and the column picker would only be
//     noise; the table hides them.
//   - groupRows: rows in groups (`groupBy`), groups in the order their first row comes, rows keeping their order
//     inside a group (a stable partition of the sorted page).
//   - phoneCardColumns: which columns a phone card shows. With no `priority` meta, every visible column (as before).
//     With it, the title column, then the columns that have a priority (1 first), then the unlabelled ones
//     (`hideLabelOnCard`, an actions cell); a column without a priority stays on the wide table only.

export type BodyState = "empty" | "nomatch" | "rows";

/** What the table body shows (loading and error are decided before this). */
export function bodyState({ total, shown, dataCount, searchActive, filtered }: {
  /** Rows after the search and filters (the server total with server paging). */
  total: number;
  /** Rows the current page shows after the table's own search (equals `total` without paging). */
  shown: number;
  /** Rows the table was given. */
  dataCount: number;
  /** The table's own search box or column filters hold a value. */
  searchActive: boolean;
  /** The page filtered the rows before handing them over (`filtered` prop). */
  filtered: boolean;
}): BodyState {
  if (searchActive && dataCount > 0 && shown === 0) return "nomatch";
  if (total > 0) return "rows";
  return filtered ? "nomatch" : "empty";
}

/** True when every row fits one page at the current page size and at the smallest one (pager and column picker
 *  hidden): no page size the person could pick would add a second page. */
export function lightChrome(rowCount: number, pageSize: number, pageSizeOptions: readonly number[]): boolean {
  const smallest = pageSizeOptions.length ? Math.min(...pageSizeOptions) : Infinity;
  return rowCount <= pageSize && rowCount <= smallest;
}

/** Rows in groups, in the order of each group's first row; the order inside a group is kept. */
export function groupRows<R>(rows: readonly R[], keyOf: (row: R) => string): { key: string; rows: R[] }[] {
  const groups = new Map<string, R[]>();
  for (const r of rows) {
    const k = keyOf(r);
    const list = groups.get(k);
    if (list) list.push(r);
    else groups.set(k, [r]);
  }
  return Array.from(groups, ([key, list]) => ({ key, rows: list }));
}

/** The meta the phone card reads (typed loosely: an app may type ColumnMeta with its own keys). */
function cardMeta(meta: unknown): { priority?: number; hideLabelOnCard?: boolean } {
  return (meta as { priority?: number; hideLabelOnCard?: boolean } | undefined) ?? {};
}

/** The ids of the columns a phone card shows after its title, in order (see the header). */
export function phoneCardColumns(columns: readonly { id: string; meta?: unknown }[], titleId: string | undefined): string[] {
  const rest = columns.filter((c) => c.id !== titleId);
  const prioritised = rest.filter((c) => typeof cardMeta(c.meta).priority === "number");
  if (prioritised.length === 0) return rest.map((c) => c.id);
  const ranked = prioritised
    .map((c, i) => ({ id: c.id, p: cardMeta(c.meta).priority as number, i }))
    .sort((a, b) => a.p - b.p || a.i - b.i)
    .map((c) => c.id);
  const unlabelled = rest.filter((c) => cardMeta(c.meta).hideLabelOnCard && !ranked.includes(c.id)).map((c) => c.id);
  return [...ranked, ...unlabelled];
}

/** The table's chrome for its rows: the body state, whether the no-match state can clear, and which of the pager, the
 *  Columns button and the toolbar show. */
export function tableChrome(o: {
  total: number;
  shown: number;
  dataCount: number;
  pageSize: number;
  pageSizeOptions: readonly number[];
  searchActive: boolean;
  filtered?: boolean;
  /** The page's `columnPicker` (undefined = by light chrome). */
  columnPicker?: boolean;
  /** `paginate` (client paging on). */
  paginate: boolean;
  /** Server paging (its total sizes the chrome). */
  server?: { total: number };
  /** The page can clear its own filters (`onClearFilters`). */
  pageClears: boolean;
  /** What else the toolbar holds besides the Columns button. */
  toolbar: { search: boolean; extra: boolean; views: boolean; csv: boolean };
}): { state: BodyState; canClear: boolean; showColumns: boolean; showPager: boolean; hasToolbar: boolean } {
  const state = bodyState({ ...o, filtered: o.filtered === true });
  const chromeRows = o.server ? o.server.total : o.dataCount;
  const light = lightChrome(chromeRows, o.pageSize, o.pageSizeOptions);
  const showColumns = o.columnPicker ?? !light;
  const t = o.toolbar;
  return {
    state,
    canClear: o.searchActive || o.pageClears,
    showColumns,
    showPager: (o.paginate || !!o.server) && !light,
    hasToolbar: t.search || t.extra || t.views || t.csv || showColumns,
  };
}

/** The page's rows in groups (`groupBy`), or one unnamed group holding them all. */
export function pageGroups<R extends { original: unknown }>(
  rows: readonly R[],
  groupBy: ((row: R["original"]) => string) | undefined,
): { key: string; rows: R[] }[] {
  return groupBy ? groupRows(rows, (r) => groupBy(r.original)) : [{ key: "", rows: [...rows] }];
}

/** The scroll box's region attributes: a region named by the caption, else (while it overflows) by the scroll hint;
 *  focusable only while it overflows (the keyboard scrolls it). */
export function scrollRegionProps(overflows: boolean, caption: string | undefined, hint: string) {
  const named = caption ?? (overflows ? hint : undefined);
  return {
    tabIndex: overflows ? 0 : undefined,
    role: named ? "region" : undefined,
    "aria-label": named,
  } as const;
}

/** AA-1243 — the page sizes the pager offers: the page's options, plus the size in use when it is not one of them. */
export function pageSizeChoices(options: readonly number[], current: number): number[] {
  return options.includes(current) ? [...options] : [...options, current].sort((a, b) => a - b);
}

/** AA-1243 — a page size picked in the pager or restored by a saved view. It is remembered (a saved view keeps it) and
 *  given to the table, except with server paging: there the table's setPageSize would ask the server for a page. */
export function setClientPageSize(size: number, o: { server: boolean; remember: (n: number) => void; table: (n: number) => void }) {
  o.remember(size);
  if (!o.server) o.table(size);
}
