// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/DataTable.tsx
// AA-662 — the shared table for every UI-v2 page, built on TanStack Table (@tanstack/react-table v8).
//
// Features (all optional, enabled by props):
//   - per-column filtering (global search box; column filters via column meta)
//   - multi-sort (shift-click headers)
//   - column show/hide menu
//   - client-side pagination with a sticky footer
//   - sticky header
//   - row selection + a bulk-action bar
//   - saved views (localStorage, per user)
//   - CSV export of the current (filtered) rows
//
// AA-1008: `rowTestId` gives each row its own data-testid (an app whose tests and scenarios name rows, e.g. the
// AA-Partner trip ledger's `line-<id>`); every row also carries `data-kit-row`.
//
// S251: a sorted header carries `aria-sort` ("ascending" / "descending"; an unsorted header has none, as WAI-ARIA
// advises), so a screen reader hears the sort. `compact` narrows the cell padding (10 px a side instead of 16 px) for a
// wide table that must fit its page without a sideways scroll (tenant portal My Content).
//
// AA-1230: the loader is a role="status" region (axe aria-prohibited-attr); blank headers: dataTableHeader.tsx.
//
// Column meta (S243): `meta: { align: "right" }` right-aligns a column's header AND cells (numbers),
// so a header sits over its right-aligned values. AA-760: `meta: { hideLabelOnCard: true }` drops the
// column's label row label in phone card mode (an actions column: the button says what it does). `paginate={false}` shows every row and no pager,
// for a page that loads more rows itself (keyset "load older") — one paging mechanism, not two.
//
// AA-1131: with `onRowClick` a row is a keyboard target (dataTableRows.tsx); the page-size select is named.
//
// S280 (AA-1096): `searchText` (row → extra text the search matches: a slug, an id), `searchLabel` (the box's accessible
// name) and `initialSearch` (the box's text on mount); dataTableSearch.ts.
//
// AA-1236 (S300 UI audit P2-03, dataTableView.ts holds the rules):
//   - a no-match state: when the search box or the page's filters (`filtered`) leave no row, the body says "No rows
//     match" with a "Clear filters" button (`noMatchTitle`, `noMatchDescription`, `onClearFilters`), never the empty
//     state of a list that has nothing;
//   - `groupBy` (+ `groupLabel`): a header row per group (table) or a labelled group of cards (phone);
//   - column `meta: { priority: n }`: a phone card shows the title, then only the columns with a priority (1 first);
//     `phoneCard` replaces the card body with the page's own template;
//   - light chrome: when every row fits the smallest page size, no pager and no column picker (`columnPicker` forces
//     it on or off), and no empty toolbar;
//   - `caption`: the table's caption (visually hidden) and the name of its scroll region.
//
// Client-side by default (filter/sort/paginate the rows it is given). AA-739: pass
// `serverPagination` when the page holds only one server page of a larger set — the pager and the
// page-size select then drive the server (pageIndex/pageSize/total come from the caller). Search
// and column sort still act on the rows of the current page only.

import {
  ColumnDef,
  ColumnFiltersState,
  SortingState,
  VisibilityState,
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type Row,
  type RowData,
  type RowSelectionState,
  type Table as RTable,
} from "@tanstack/react-table";
import { ArrowDown, ArrowLeftRight, ArrowUp, ChevronLeft, ChevronRight, Columns3, Download, Save, Search, SearchX } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { downloadCsv, toCsv } from "./csv";
import { K, TYPE, RADIUS, sans, SPACE } from "./tokens";
import { EmptyState, SkeletonBar, SkeletonStyle, TableSkeleton } from "./primitives";
import { LoadError } from "./LoadError";
import { useIsPhone } from "./useMediaQuery";
import { KIT_MESSAGES } from "./kit.messages";
import { useT } from "./useI18n";
import { deleteView, listViews, saveView, viewNameQuestion, type SavedView } from "./savedViews";
import { searchBoxText, searchFilterState, searchOptions, searchQueryOf } from "./dataTableSearch";
import { DataTableStyles, TABLE_SEARCH_PROPS, rowOpenProps } from "./dataTableRows";
import { HeaderContent, columnLabel } from "./dataTableHeader";
export { columnLabel } from "./dataTableHeader";
import { useConfirm } from "./Modal";
import { Button } from "./Buttons";
import { bodyState, groupRows, lightChrome, phoneCardColumns } from "./dataTableView";

declare module "@tanstack/react-table" {
  // AA-1236: the column meta keys the kit reads (TanStack's documented module augmentation; both type parameters are
  // required by it). An app may add its own keys the same way; a key declared twice must keep the same type.
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData extends RowData, TValue> {
    /** "right": header and cells right-aligned (numbers). */
    align?: string;
    /** Phone card mode: the cell takes the card's full width without its label (an actions cell). */
    hideLabelOnCard?: boolean;
    /** AA-1236: phone card mode shows the title column and only the columns with a priority, 1 first. */
    priority?: number;
  }
}

/** Visually hidden, read by a screen reader (the caption). */
const SR_ONLY: CSSProperties = {
  position: "absolute", width: 1, height: 1, padding: 0, margin: -1, overflow: "hidden",
  clip: "rect(0, 0, 0, 0)", whiteSpace: "nowrap", border: 0,
};

type PersistedState = {
  sorting: SortingState;
  columnVisibility: VisibilityState;
  columnFilters: ColumnFiltersState;
  globalFilter: string;
  pageSize: number;
};

export type DataTableProps<T> = {
  data: T[];
  columns: ColumnDef<T, unknown>[];
  /** Stable id — namespaces saved views + column-visibility persistence. */
  tableId: string;
  getRowId: (row: T) => string;
  /** AA-1008: a row's own data-testid (e.g. `line-<id>`), for an app whose tests and scenarios name rows; default
   *  "kit-datatable-row". Every row also carries `data-kit-row` (the kit's own hook, whatever the test id). */
  rowTestId?: (row: T) => string;

  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;

  // Search
  searchable?: boolean;
  searchPlaceholder?: string;
  searchLabel?: string; // S280: the box's accessible name (default "Search this table")
  searchText?: (row: T) => string | null | undefined; // S280: extra text a row matches (a slug, an id)
  initialSearch?: string; // S280: the box's text on mount

  // Selection + bulk
  enableSelection?: boolean;
  bulkActions?: (ctx: {
    selectedRows: T[];
    clearSelection: () => void;
  }) => React.ReactNode;

  // Pagination
  pageSize?: number;
  pageSizeOptions?: number[];
  /** AA-739: server-side pagination. `data` is the current server page; `total` is the row count
   * across all pages (after server filters). The pager calls `onChange(pageIndex, pageSize)`. */
  serverPagination?: {
    pageIndex: number;
    pageSize: number;
    total: number;
    onChange: (pageIndex: number, pageSize: number) => void;
  };

  // Saved views
  enableSavedViews?: boolean;
  userId?: string;

  // CSV
  enableCsv?: boolean;
  csvFilename?: string;

  // Empty state
  emptyTitle?: string;
  emptyDescription?: string;
  /** AA-760 — the empty state's way forward (a link or button), shown under the description. */
  emptyAction?: React.ReactNode;

  /** AA-1236 — the page filtered `data` before handing it over (its own filter bar, a server query): when no row is
   *  left the table shows the no-match state, not the empty state. The table's own search box counts by itself. */
  filtered?: boolean;
  /** AA-1236 — the no-match state's words (default "No rows match" and a hint to change or clear the filters). */
  noMatchTitle?: string;
  noMatchDescription?: string;
  /** AA-1236 — clears the page's filters; the no-match state's "Clear filters" calls it (and clears the search box). */
  onClearFilters?: () => void;

  /** AA-1236 — the group of a row: a header row per group (table) or a labelled group (phone cards). Groups come in the
   *  order of their first row on the page; rows keep their order inside a group. */
  groupBy?: (row: T) => string;
  /** AA-1236 — the group header's text (default: the group key). */
  groupLabel?: (key: string, rows: T[]) => React.ReactNode;
  /** AA-1236 — the body of a phone card, drawn by the page (the selection checkbox and the row click stay the kit's). */
  phoneCard?: (row: T) => React.ReactNode;
  /** AA-1236 — the Columns button: default only when the rows do not fit one smallest page (light chrome). */
  columnPicker?: boolean;
  /** AA-1236 — the table's caption (visually hidden) and the name of its scroll region. */
  caption?: string;

  /** S243 — false: render every row, no page-size select or pager (the caller pages, e.g. keyset
   * "load older"). Ignored with `serverPagination`. Default true. */
  paginate?: boolean;

  // Extra toolbar content (filters etc.), rendered left of the built-in toolbar buttons.
  toolbarExtra?: React.ReactNode;

  stickyHeader?: boolean;
  maxBodyHeight?: number | string;
  /** AA-601 — minimum table width in px. When the columns need more room than the wrapper has (e.g.
   * a wide actions column), the table keeps this width and the wrapper (overflow:auto) scrolls
   * horizontally with a visible scrollbar, instead of squeezing columns and clipping their content. */
  tableMinWidth?: number;
  /** S251 — narrower cell padding (10 px a side instead of 16 px) for a table with many columns. Default false. */
  compact?: boolean;

  /** AA-755 — opt-in controlled + server-side sorting. When `onSortingChange` is given the caller
   * owns the sort state (`sorting`), the table never sorts the rows itself (`manualSorting`), and a
   * header click is reported to the caller to re-fetch the page from the server. Omit all three for
   * the default client-side multi-sort used everywhere else (no behaviour change). */
  sorting?: SortingState;
  onSortingChange?: (next: SortingState) => void;
  manualSorting?: boolean;

  /** Optional: make rows clickable (e.g. open a detail drawer). Cells that stopPropagation (like
   * an actions cell) won't trigger it. */
  onRowClick?: (row: T) => void;
};

const toolbarBtn: React.CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  gap: 6,
  padding: "7px 12px",
  borderRadius: RADIUS.pill,
  border: `1px solid ${K.line}`,
  background: K.card,
  color: K.ink3,
  fontSize: TYPE.caption,
  fontWeight: 600,
  cursor: "pointer",
  fontFamily: sans,
};

export function DataTable<T>(props: DataTableProps<T>) {
  const {
    data,
    columns,
    tableId,
    getRowId,
    rowTestId,
    loading = false,
    error = null,
    onRetry,
    searchable = true,
    searchPlaceholder: searchPlaceholderProp,
    searchLabel: searchLabelProp,
    searchText,
    initialSearch,
    enableSelection = false,
    bulkActions,
    pageSize = 25,
    pageSizeOptions = [10, 25, 50, 100],
    serverPagination,
    enableSavedViews = false,
    userId = "anon",
    enableCsv = false,
    csvFilename = "export",
    emptyTitle: emptyTitleProp,
    emptyDescription,
    emptyAction,
    filtered = false,
    noMatchTitle,
    noMatchDescription,
    onClearFilters,
    groupBy,
    groupLabel,
    phoneCard,
    columnPicker,
    caption,
    toolbarExtra,
    stickyHeader = true,
    maxBodyHeight,
    tableMinWidth,
    compact = false,
    paginate = true,
    onRowClick,
    sorting: controlledSorting,
    onSortingChange: controlledOnSortingChange,
    manualSorting = false,
  } = props;
  const t = useT(KIT_MESSAGES);
  const box = searchBoxText(t, searchPlaceholderProp, searchLabelProp);
  const emptyTitle = emptyTitleProp ?? t("emptyTitle");

  const [internalSorting, setInternalSorting] = useState<SortingState>([]);
  // AA-755 — when the caller controls sorting (server-side), use its state + handler; otherwise the
  // table owns it (default client-side multi-sort, unchanged for every other page).
  const sortingControlled = controlledOnSortingChange != null;
  const sorting = sortingControlled ? (controlledSorting ?? []) : internalSorting;
  const setSorting = sortingControlled ? undefined : setInternalSorting;
  const [columnFilters, setColumnFilters] = useState<ColumnFiltersState>([]);
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>({});
  const [globalFilter, setGlobalFilter] = useState(() => initialSearch ?? "");
  // S280: with `searchText`, the filter state keys on the rows' search texts (dataTableSearch.searchFilterState, a
  // string compared by value): a page's lookup that loads after the query was typed re-runs the search.
  const tableGlobalFilter = searchFilterState(data, searchText, globalFilter);
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});
  const [showCols, setShowCols] = useState(false);
  const [showViews, setShowViews] = useState(false);
  const [views, setViews] = useState<SavedView<PersistedState>[]>([]);
  const [pageSizeState, setPageSizeState] = useState(pageSize);

  // AA-752 — phone card mode (< 768px): render each row as a card (first column = title, the rest
  // as label/value rows) instead of a horizontally-scrolling table.
  const isPhone = useIsPhone();

  // S262 (AA-804 live findings F2 / F3) — a table wider than its box scrolls inside it; say so under the table while it
  // really overflows (measured, like ScrollX: an overlay scrollbar is invisible until touched), and let the keyboard
  // scroll it (the box is focusable then).
  const [scrollEl, setScrollEl] = useState<HTMLDivElement | null>(null);
  const [overflowsX, setOverflowsX] = useState(false);
  useEffect(() => {
    const el = scrollEl;
    if (!el || typeof ResizeObserver === "undefined") return;
    const measure = () => setOverflowsX(el.scrollWidth > el.clientWidth + 1);
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    if (el.firstElementChild) ro.observe(el.firstElementChild);
    return () => ro.disconnect();
  }, [scrollEl]);

  // Load saved views once on mount (client only).
  useEffect(() => {
    if (enableSavedViews) {
      setViews(listViews<PersistedState>(tableId, userId));
    }
  }, [enableSavedViews, tableId, userId]);

  const selectCol: ColumnDef<T, unknown> | null = useMemo(() => {
    if (!enableSelection) return null;
    return {
      id: "__select",
      size: 36,
      enableSorting: false,
      enableHiding: false,
      header: ({ table }: { table: RTable<T> }) => (
        <input
          type="checkbox"
          aria-label={t("selectAll")}
          checked={table.getIsAllRowsSelected()}
          ref={(el) => {
            if (el) el.indeterminate = table.getIsSomeRowsSelected();
          }}
          onChange={table.getToggleAllRowsSelectedHandler()}
          style={{ cursor: "pointer" }}
        />
      ),
      cell: ({ row }) => (
        <input
          type="checkbox"
          aria-label={t("selectRow")}
          checked={row.getIsSelected()}
          onChange={row.getToggleSelectedHandler()}
          onClick={(e) => e.stopPropagation()}
          style={{ cursor: "pointer" }}
        />
      ),
    };
  }, [enableSelection, t]);

  const allColumns = useMemo(
    () => (selectCol ? [selectCol, ...columns] : columns),
    [selectCol, columns],
  );

  const sp = serverPagination;
  const table = useReactTable<T>({
    data,
    columns: allColumns,
    state: {
      sorting, columnFilters, columnVisibility, globalFilter: tableGlobalFilter, rowSelection,
      ...(sp ? { pagination: { pageIndex: sp.pageIndex, pageSize: sp.pageSize } } : {}),
    },
    ...(sp
      ? {
          manualPagination: true,
          pageCount: Math.max(1, Math.ceil(sp.total / Math.max(1, sp.pageSize))),
          onPaginationChange: (updater) => {
            const cur = { pageIndex: sp.pageIndex, pageSize: sp.pageSize };
            const next = typeof updater === "function" ? updater(cur) : updater;
            sp.onChange(next.pageIndex, next.pageSize);
          },
        }
      : {}),
    getRowId: (row) => getRowId(row),
    enableRowSelection: enableSelection,
    enableMultiSort: true,
    manualSorting,
    onSortingChange: (updater) => {
      const next = typeof updater === "function" ? updater(sorting) : updater;
      if (controlledOnSortingChange) controlledOnSortingChange(next);
      else setSorting?.(next);
    },
    onColumnFiltersChange: setColumnFilters,
    onColumnVisibilityChange: setColumnVisibility,
    onGlobalFilterChange: (u) => setGlobalFilter((cur) => searchQueryOf(typeof u === "function" ? u(cur) : u)),
    onRowSelectionChange: setRowSelection,
    ...searchOptions(searchText), // S280: dataTableSearch.ts
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    ...(paginate || sp ? { getPaginationRowModel: getPaginationRowModel() } : {}),
  });

  // Keep the table's page size in sync with the local control (client mode only — in server mode
  // the caller owns pageSize and setPageSize would round-trip through onChange).
  useEffect(() => {
    if (!sp) table.setPageSize(pageSizeState);
  }, [pageSizeState, table, sp]);

  const selectedRows = table.getSelectedRowModel().rows.map((r) => r.original);
  const clearSelection = () => setRowSelection({});

  // ── Saved views ──
  const applyView = (v: SavedView<PersistedState>) => {
    const nextSorting = v.state.sorting ?? [];
    if (controlledOnSortingChange) controlledOnSortingChange(nextSorting);
    else setSorting?.(nextSorting);
    setColumnVisibility(v.state.columnVisibility ?? {});
    setColumnFilters(v.state.columnFilters ?? []);
    setGlobalFilter(v.state.globalFilter ?? "");
    setPageSizeState(v.state.pageSize ?? pageSize);
    setShowViews(false);
  };
  const { confirm: askViewName, confirmDialog: viewNameDialog } = useConfirm();   // AA-1217: a kit dialog, no prompt()
  const handleSaveView = async () => {
    const name = (await askViewName(viewNameQuestion(t)))?.reason;
    if (!name) return;
    setViews(saveView<PersistedState>(tableId, userId, name,
      { sorting, columnVisibility, columnFilters, globalFilter, pageSize: pageSizeState }));
  };
  const handleDeleteView = (id: string) => {
    setViews(deleteView<PersistedState>(tableId, userId, id));
  };

  // ── CSV ──
  const exportCsv = () => {
    const rows = table.getFilteredRowModel().rows.map((r) => r.original);
    const cols = table
      .getVisibleLeafColumns()
      .filter((c) => c.id !== "__select")
      .map((c) => ({
        header:
          typeof c.columnDef.header === "string" ? c.columnDef.header : c.id,
        value: (row: T) => {
          const accessorFn = (c.columnDef as { accessorFn?: (r: T) => unknown }).accessorFn;
          const accessorKey = (c.columnDef as { accessorKey?: string }).accessorKey;
          if (accessorFn) return accessorFn(row);
          if (accessorKey) return (row as Record<string, unknown>)[accessorKey];
          return "";
        },
      }));
    downloadCsv(csvFilename, toCsv(rows, cols));
  };

  const hideMenuRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (hideMenuRef.current && !hideMenuRef.current.contains(e.target as Node)) {
        setShowCols(false);
        setShowViews(false);
      }
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  const totalFiltered = sp ? sp.total : table.getFilteredRowModel().rows.length;
  const pageRows = table.getRowModel().rows;
  const pageIndex = table.getState().pagination.pageIndex;
  const pageCount = table.getPageCount();
  const effPageSize = sp ? sp.pageSize : pageSizeState;
  const padX = compact ? 10 : 16;

  // AA-1236 (dataTableView.ts): which body, and whether the chrome is light.
  const searchActive = searchQueryOf(globalFilter).trim() !== "" || columnFilters.length > 0;
  const state = bodyState({
    total: totalFiltered,
    shown: table.getFilteredRowModel().rows.length,
    dataCount: data.length,
    searchActive,
    filtered,
  });
  const chromeRows = sp ? sp.total : data.length;
  const light = lightChrome(chromeRows, effPageSize, pageSizeOptions);
  const showColumns = columnPicker ?? !light;
  const showPager = (paginate || sp) && !light;
  const hasToolbar = searchable || !!toolbarExtra || enableSavedViews || showColumns || enableCsv;
  const clearAll = () => {
    setGlobalFilter("");
    setColumnFilters([]);
    onClearFilters?.();
  };
  const groups = groupBy
    ? groupRows(pageRows, (r) => groupBy(r.original))
    : [{ key: "", rows: pageRows }];
  // AA-752 — phone card mode (< 768px). First visible non-select column is the card title; the next columns render as
  // label/value rows (AA-1236: only the ones with a `priority` when any has one; `phoneCard` draws the body itself).
  // The selection checkbox (if on) sits top-right of each card, so bulk selection + row actions still work.
  const renderCard = (row: Row<T>) => {
    const cells = row.getVisibleCells();
    const titleCell = cells.find((c) => c.column.id !== "__select");
    const selectCell = cells.find((c) => c.column.id === "__select");
    const order = phoneCardColumns(
      cells.filter((c) => c.column.id !== "__select").map((c) => ({ id: c.column.id, meta: c.column.columnDef.meta })),
      titleCell?.column.id,
    );
    const restCells = order.flatMap((id) => cells.filter((c) => c.column.id === id));
    return (
      <div
        key={row.id}
        data-testid={rowTestId ? rowTestId(row.original) : "kit-datatable-row"}
        data-kit-row=""
        {...rowOpenProps(onRowClick, row.original)}
        style={{
          border: `1px solid ${row.getIsSelected() ? K.accentBorder : K.line}`,
          borderRadius: RADIUS.lg,
          background: row.getIsSelected() ? K.accentTint : K.card,
          padding: "12px 14px",
          cursor: onRowClick ? "pointer" : undefined,
        }}
      >
        <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
          {phoneCard ? (
            <div data-kit-card-template="" style={{ flex: 1, minWidth: 0 }}>{phoneCard(row.original)}</div>
          ) : (
            <div
              className="aa-dt-card-title"
              style={{ flex: 1, minWidth: 0, fontSize: TYPE.body, fontWeight: 600, color: K.ink }}
            >
              {titleCell && flexRender(titleCell.column.columnDef.cell, titleCell.getContext())}
            </div>
          )}
          {selectCell && (
            <div style={{ flexShrink: 0 }}>
              {flexRender(selectCell.column.columnDef.cell, selectCell.getContext())}
            </div>
          )}
        </div>
        {!phoneCard && restCells.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 10 }}>
            {restCells.map((cell) => {
              const header = cell.column.columnDef.header;
              const label = columnLabel(header, cell.column.id, t("actionsColumn"));
              if (hideLabelOnCard(cell.column.columnDef)) {
                return (
                  <div key={cell.id} style={{ display: "flex", justifyContent: "flex-end" }}>
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </div>
                );
              }
              return (
                <div
                  key={cell.id}
                  style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: SPACE.md }}
                >
                  <span
                    style={{
                      fontSize: TYPE.caption,
                      fontWeight: 600,
                      color: K.muted,
                      flexShrink: 0,
                    }}
                  >
                    {label}
                  </span>
                  <span style={{ fontSize: TYPE.small, color: K.body, minWidth: 0, textAlign: "right" }}>
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    );
  };
  const groupHeader = (key: string, rows: Row<T>[]): ReactNode => (
    <>
      {groupLabel ? groupLabel(key, rows.map((r) => r.original)) : key}
      <span style={{ marginLeft: SPACE.sm, fontWeight: 500, color: K.muted }}>{rows.length}</span>
    </>
  );

  return (
    <div style={{ fontFamily: sans, position: "relative" }}>
      <DataTableStyles />
      {viewNameDialog}
      {/* Toolbar (AA-1236: none when it would be empty) */}
      {hasToolbar && (
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 10,
          marginBottom: SPACE.md,
          flexWrap: "wrap",
        }}
      >
        {searchable && (
          // AA-760 — full width on a phone (it stopped at ~313 px and left a ragged gap).
          <div style={{ position: "relative", ...(isPhone ? { flex: "1 1 100%", minWidth: 0 } : {}) }}>
            <Search
              size={14}
              style={{
                position: "absolute",
                left: 11,
                top: "50%",
                transform: "translateY(-50%)",
                color: K.muted2,
              }}
            />
            <input
              value={globalFilter}
              onChange={(e) => setGlobalFilter(e.target.value)}
              placeholder={box.placeholder}
              aria-label={box.label}
              {...TABLE_SEARCH_PROPS}
              style={{
                padding: "7px 12px 7px 32px",
                borderRadius: RADIUS.pill,
                border: `1px solid ${K.borderInput}`,
                fontSize: TYPE.small,
                fontFamily: sans,
                color: K.ink,
                minWidth: isPhone ? 0 : 220,
                width: isPhone ? "100%" : undefined,
                boxSizing: "border-box",
                outline: "none",
              }}
            />
          </div>
        )}

        {toolbarExtra}

        <div style={{ flex: 1 }} />

        {enableSavedViews && (
          <div ref={hideMenuRef} style={{ position: "relative" }}>
            <button style={toolbarBtn} onClick={() => { setShowViews((v) => !v); setShowCols(false); }}>
              <Save size={13} /> {t("views")}
            </button>
            {showViews && (
              <div style={menuBox}>
                <button style={menuItem} onClick={handleSaveView}>
                  {t("saveCurrentView")}
                </button>
                {views.length === 0 && (
                  <div style={{ ...menuItem, color: K.muted2, cursor: "default" }}>
                    {t("noSavedViews")}
                  </div>
                )}
                {views.map((v) => (
                  <div
                    key={v.id}
                    style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}
                  >
                    <button style={{ ...menuItem, flex: 1 }} onClick={() => applyView(v)}>
                      {v.name}
                    </button>
                    <button
                      style={{ ...menuItem, color: K.danger, width: "auto" }}
                      onClick={() => handleDeleteView(v.id)}
                      aria-label={t("deleteView", v.name)}
                    >
                      ×
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {showColumns && (
        <div style={{ position: "relative" }}>
          <button style={toolbarBtn} onClick={() => { setShowCols((v) => !v); setShowViews(false); }}>
            <Columns3 size={13} /> {t("columns")}
          </button>
          {showCols && (
            <div style={menuBox}>
              {table
                .getAllLeafColumns()
                .filter((c) => c.id !== "__select" && c.getCanHide())
                .map((c) => (
                  <label key={c.id} style={{ ...menuItem, display: "flex", gap: SPACE.sm, alignItems: "center" }}>
                    <input
                      type="checkbox"
                      checked={c.getIsVisible()}
                      onChange={c.getToggleVisibilityHandler()}
                    />
                    {columnLabel(c.columnDef.header, c.id, t("actionsColumn"))}
                  </label>
                ))}
            </div>
          )}
        </div>
        )}

        {enableCsv && (
          <button style={toolbarBtn} onClick={exportCsv}>
            <Download size={13} /> CSV
          </button>
        )}
      </div>
      )}

      {/* Bulk action bar */}
      {enableSelection && selectedRows.length > 0 && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: SPACE.md,
            padding: "10px 14px",
            marginBottom: 10,
            borderRadius: RADIUS.md,
            background: K.accentTint,
            border: `1px solid ${K.accentBorder}`,
          }}
        >
          <span style={{ fontSize: TYPE.small, fontWeight: 600, color: K.accentDeep }}>
            {t("selected", selectedRows.length)}
          </span>
          <div style={{ display: "flex", gap: SPACE.sm, flex: 1 }}>
            {bulkActions?.({ selectedRows, clearSelection })}
          </div>
          <button
            style={{ ...toolbarBtn, border: "none", background: "transparent", color: K.accentDeep }}
            onClick={clearSelection}
          >
            {t("clear")}
          </button>
        </div>
      )}

      {/* Body */}
      {error ? (
        // AA-1221 (S300 audit B3-4): a failed read is the kit LoadError (alert, warning icon, Retry), not the empty
        // state's look, so an outage never reads as "nothing here". The kit sentence always shows; the consumer's
        // `error` (often a raw "Failed to fetch" or "HTTP 500") is only the muted detail under it.
        <div style={{ padding: SPACE.lg }}>
          <LoadError bare detail={error} onRetry={onRetry} testId="kit-datatable-error" />
        </div>
      ) : loading ? (
        isPhone ? (
          // AA-760 — card-shaped on a phone, like the loaded view (a table grid made the layout jump).
          <div role="status" aria-busy="true" aria-label={t("loading")} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <SkeletonStyle />
            {[0, 1, 2, 3].map((i) => (
              <div key={i} style={{ border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, background: K.card, padding: "12px 14px", display: "flex", flexDirection: "column", gap: 10 }}>
                <SkeletonBar w={`${70 - i * 8}%`} h={14} />
                <SkeletonBar w="45%" h={11} />
                <SkeletonBar w="30%" h={11} />
              </div>
            ))}
          </div>
        ) : (
          <div role="status" aria-busy="true" aria-label={t("loading")} style={{ padding: SPACE.lg }}>
            <TableSkeleton rows={6} cols={Math.min(allColumns.length, 5)} />
          </div>
        )
      ) : state === "nomatch" ? (
        <div data-testid="kit-datatable-nomatch">
          <EmptyState icon={<SearchX size={30} aria-hidden />} title={noMatchTitle ?? t("noMatchTitle")}
            description={noMatchDescription ?? t("noMatchDescription")}
            action={searchActive || onClearFilters ? (
              <Button variant="secondary" size="sm" onClick={clearAll} testId="kit-datatable-clear-filters">
                {t("resetFilters")}
              </Button>
            ) : undefined} />
        </div>
      ) : state === "empty" ? (
        <EmptyState title={emptyTitle} description={emptyDescription} action={emptyAction} />
      ) : isPhone ? (
        // AA-752 — phone card mode (< 768px). First visible non-select column is the card title;
        // the remaining visible columns render as label/value rows. The selection checkbox (if on)
        // sits top-right of each card, so bulk selection + row actions still work.
        <div data-testid="kit-datatable-body" role={caption ? "region" : undefined} aria-label={caption}
          style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {/* Title cells are written for a narrow desktop column (one line + ellipsis); on a card the
              title is the main content, so let it wrap. */}
          <style>{`.aa-dt-card-title, .aa-dt-card-title * { white-space: normal !important; max-width: none !important; overflow-wrap: anywhere; }`}</style>
          {groups.map((g) => {
            const cards = g.rows.map((row) => renderCard(row));
            if (!groupBy) return cards;
            return (
              <div key={`g:${g.key}`} role="group" aria-label={g.key} data-kit-group={g.key}
                style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
                <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.ink3, paddingTop: SPACE.xs }}>
                  {groupHeader(g.key, g.rows)}
                </div>
                {cards}
              </div>
            );
          })}
        </div>
      ) : (
        <div
          ref={setScrollEl}
          data-kit-scroll=""
          data-overflows={overflowsX ? "true" : "false"}
          tabIndex={overflowsX ? 0 : undefined}
          role={overflowsX || caption ? "region" : undefined}
          aria-label={caption ?? (overflowsX ? t("scrollHint") : undefined)}
          style={{
            border: `1px solid ${K.line}`,
            borderRadius: RADIUS.lg,
            overflow: "auto",
            maxHeight: maxBodyHeight,
            background: K.card,
            boxShadow: K.elev1,
          }}
        >
          <table style={{ width: "100%", minWidth: tableMinWidth, borderCollapse: "collapse" }}>
            {caption && <caption style={SR_ONLY}>{caption}</caption>}
            <thead>
              {table.getHeaderGroups().map((hg) => (
                <tr key={hg.id}>
                  {hg.headers.map((header) => {
                    const canSort = header.column.getCanSort();
                    const sorted = header.column.getIsSorted();
                    const align = columnAlign(header.column.columnDef);
                    return (
                      <th
                        key={header.id}
                        aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : undefined}
                        onClick={canSort ? header.column.getToggleSortingHandler() : undefined}
                        style={{
                          padding: `10px ${padX}px`,
                          fontSize: TYPE.caption,
                          // S308 v2: a sunken header band in sentence case (no upper case tracking).
                          fontWeight: 600,
                          color: K.muted,
                          textAlign: align,
                          background: K.surfaceSunken,
                          borderBottom: `1px solid ${K.line}`,
                          cursor: canSort ? "pointer" : "default",
                          userSelect: "none",
                          position: stickyHeader ? "sticky" : "relative",
                          top: stickyHeader ? 0 : undefined,
                          zIndex: stickyHeader ? 1 : undefined,
                          whiteSpace: "nowrap",
                        }}
                      >
                        <span style={{
                          display: "inline-flex", alignItems: "center", gap: SPACE.xs,
                          flexDirection: align === "right" ? "row-reverse" : "row",
                        }}>
                          <HeaderContent header={header.column.columnDef.header} id={header.column.id}
                            actionsWord={t("actionsColumn")}
                            render={() => flexRender(header.column.columnDef.header, header.getContext())} />
                          {sorted === "asc" && <ArrowUp size={12} />}
                          {sorted === "desc" && <ArrowDown size={12} />}
                        </span>
                      </th>
                    );
                  })}
                </tr>
              ))}
            </thead>
            <tbody data-testid="kit-datatable-body">
              {groups.map((g) => [
                groupBy ? (
                  <tr key={`g:${g.key}`} data-kit-group={g.key}>
                    <th colSpan={table.getVisibleLeafColumns().length} scope="colgroup"
                      style={{
                        padding: `${SPACE.sm} ${padX}px`, textAlign: "left", fontSize: TYPE.caption, fontWeight: 600,
                        color: K.ink3, background: K.surfaceSunken, borderBottom: `1px solid ${K.line}`,
                      }}>
                      {groupHeader(g.key, g.rows)}
                    </th>
                  </tr>
                ) : null,
                ...g.rows.map((row) => (
                <tr
                  key={row.id}
                  data-testid={rowTestId ? rowTestId(row.original) : "kit-datatable-row"}
                  data-kit-row=""
                  {...rowOpenProps(onRowClick, row.original)}
                  style={{
                    background: row.getIsSelected() ? K.accentTint : "transparent",
                    cursor: onRowClick ? "pointer" : undefined,
                  }}
                >
                  {row.getVisibleCells().map((cell) => (
                    <td
                      key={cell.id}
                      style={{
                        padding: `${compact ? 12 : 13}px ${padX}px`,
                        fontSize: TYPE.small,
                        color: K.body,
                        borderBottom: `1px solid ${K.line2}`,
                        textAlign: columnAlign(cell.column.columnDef),
                      }}
                    >
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </td>
                  ))}
                </tr>
                )),
              ])}
            </tbody>
          </table>
        </div>
      )}
      {!isPhone && overflowsX && scrollEl && !loading && !error && state === "rows" && (
        <div
          data-testid="kit-datatable-scroll-hint"
          style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 6, fontSize: TYPE.caption, color: K.muted, fontFamily: sans }}
        >
          <ArrowLeftRight size={12} aria-hidden /> {t("scrollHint")}
        </div>
      )}

      {/* Footer / pagination */}
      {showPager && !loading && !error && state === "rows" && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: SPACE.md,
            marginTop: SPACE.md,
            flexWrap: "wrap",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10, fontSize: TYPE.caption, color: K.muted }}>
            <span>
              {t(
                "rangeOf",
                (pageIndex * effPageSize + 1).toLocaleString(),
                Math.min((pageIndex + 1) * effPageSize, totalFiltered).toLocaleString(),
                totalFiltered.toLocaleString(),
              )}
            </span>
            <select
              aria-label={t("rowsPerPage")} data-kit-page-size=""
              value={effPageSize}
              onChange={(e) =>
                sp ? sp.onChange(0, Number(e.target.value)) : setPageSizeState(Number(e.target.value))
              }
              style={{ padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: RADIUS.sm, border: `1px solid ${K.borderInput}`,
                fontSize: TYPE.caption, fontFamily: sans, color: K.ink3, cursor: "pointer" }}
            >
              {pageSizeOptions.map((n) => (
                <option key={n} value={n}>
                  {t("perPage", n)}
                </option>
              ))}
            </select>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <button
              style={{ ...toolbarBtn, padding: "6px 10px", opacity: table.getCanPreviousPage() ? 1 : 0.4 }}
              onClick={() => table.previousPage()}
              disabled={!table.getCanPreviousPage()}
              aria-label={t("previousPage")}
            >
              <ChevronLeft size={14} />
            </button>
            <span style={{ fontSize: TYPE.caption, color: K.muted, minWidth: 70, textAlign: "center" }}>
              {t("pageOf", pageIndex + 1, Math.max(pageCount, 1))}
            </span>
            <button
              style={{ ...toolbarBtn, padding: "6px 10px", opacity: table.getCanNextPage() ? 1 : 0.4 }}
              onClick={() => table.nextPage()}
              disabled={!table.getCanNextPage()}
              aria-label={t("nextPage")}
            >
              <ChevronRight size={14} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/** AA-760 — `meta: { hideLabelOnCard: true }`: phone card mode shows the cell without its label. */
function hideLabelOnCard(def: { meta?: unknown }): boolean {
  return (def.meta as { hideLabelOnCard?: boolean } | undefined)?.hideLabelOnCard === true;
}

/** `meta: { align: "right" }` on a column definition → "right"; anything else → "left". */
function columnAlign(def: { meta?: unknown }): "left" | "right" {
  const meta = def.meta as { align?: string } | undefined;
  return meta?.align === "right" ? "right" : "left";
}

const menuBox: React.CSSProperties = {
  position: "absolute",
  top: "calc(100% + 6px)",
  right: 0,
  minWidth: 200,
  background: K.surfaceRaised,
  border: `1px solid ${K.line}`,
  borderRadius: RADIUS.md,
  boxShadow: K.elev2,
  padding: 6,
  zIndex: 50,
  maxHeight: 300,
  overflow: "auto",
};

const menuItem: React.CSSProperties = {
  display: "block",
  width: "100%",
  textAlign: "left",
  padding: "7px 10px",
  borderRadius: RADIUS.sm,
  border: "none",
  background: "transparent",
  fontSize: TYPE.small,
  color: K.ink3,
  cursor: "pointer",
  fontFamily: sans,
};

// Re-export so callers can type their column definitions without importing react-table directly.
export type { ColumnDef } from "@tanstack/react-table";
export { createColumnHelper } from "@tanstack/react-table";
