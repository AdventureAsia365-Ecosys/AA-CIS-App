// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/dataTableSelection.tsx
// AA-1243 — the DataTable's selection:
//   - selectAllState: what a "select all" box shows, for the header box and the phone row alike. It counts only the
//     rows the box covers, so ids left from another server page never half-tick a page with no tick on it.
//   - SelectAllBox (table header) and PhoneSelectAll (a labelled row above the phone cards). Both cover the rows that
//     pass the search, on every client page; with server paging that is the loaded page.
//   - useTableSelection: the table's own state, or the caller's ids (`selectedIds` + `onSelectedIdsChange`).

import type { RowSelectionState, Table, Updater } from "@tanstack/react-table";
import { useMemo, useState } from "react";
import { KIT_MESSAGES } from "./kit.messages";
import { K, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

export interface SelectAllState {
  /** Rows the box covers. */
  total: number;
  selected: number;
  all: boolean;
  some: boolean;
}

/** The state of a "select all" box over `rows`; selected ids of rows it does not cover are not counted. */
export function selectAllState(rows: readonly { id: string }[], selection: Readonly<Record<string, boolean>>): SelectAllState {
  const total = rows.length;
  const selected = rows.filter((r) => selection[r.id]).length;
  return { total, selected, all: total > 0 && selected === total, some: selected > 0 && selected < total };
}

function stateOf<T>(table: Table<T>): SelectAllState {
  return selectAllState(table.getFilteredRowModel().rows, table.getState().rowSelection);
}

function AllBox<T>({ table, state, label }: { table: Table<T>; state: SelectAllState; label?: string }) {
  return (
    <input
      type="checkbox"
      aria-label={label}
      checked={state.all}
      ref={(el) => {
        if (el) el.indeterminate = state.some;
      }}
      onChange={(e) => table.toggleAllRowsSelected(e.target.checked)}
      style={{ cursor: "pointer" }}
    />
  );
}

/** The box of the table header. */
export function SelectAllBox<T>({ table }: { table: Table<T> }) {
  const t = useT(KIT_MESSAGES);
  return <AllBox table={table} state={stateOf(table)} label={t("selectAll")} />;
}

/** "Select all (n)" above the phone cards; nothing without selection or with fewer than two rows. */
export function PhoneSelectAll<T>({ table }: { table: Table<T> }) {
  const t = useT(KIT_MESSAGES);
  const state = stateOf(table);
  if (!table.options.enableRowSelection || state.total < 2) return null;
  return (
    <label data-testid="kit-datatable-select-all"
      style={{ display: "flex", alignItems: "center", gap: SPACE.sm, minHeight: 44, padding: `0 ${SPACE.md}`, cursor: "pointer",
        fontSize: TYPE.small, fontWeight: 600, color: K.ink3 }}>
      <AllBox table={table} state={state} />
      {t("selectAllRows", state.total)}
    </label>
  );
}

/** The ids as TanStack's selection state, and back. */
export function selectionOf(ids: readonly string[]): RowSelectionState {
  return Object.fromEntries(ids.map((id) => [id, true]));
}
export function idsOf(selection: RowSelectionState): string[] {
  return Object.keys(selection).filter((id) => selection[id]);
}

/** The selection of one table. With `selectedIds` the caller owns it and hears every change through `onChange`. */
export function useTableSelection(selectedIds: readonly string[] | undefined, onChange: ((ids: string[]) => void) | undefined) {
  const [own, setOwn] = useState<RowSelectionState>({});
  const given = useMemo(() => (selectedIds ? selectionOf(selectedIds) : null), [selectedIds]);
  if (!given) return { rowSelection: own, setRowSelection: setOwn, clearSelection: () => setOwn({}) };
  return {
    rowSelection: given,
    setRowSelection: (u: Updater<RowSelectionState>) => onChange?.(idsOf(typeof u === "function" ? u(given) : u)),
    clearSelection: () => onChange?.([]),
  };
}
