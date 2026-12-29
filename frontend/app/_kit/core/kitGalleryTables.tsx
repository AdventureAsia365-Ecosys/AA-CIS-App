// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/kitGalleryTables.tsx
// The kit gallery's table entries, moved out of KitGallery.tsx (AA-1097 size ratchet, AA-1236): the AA-1131 table
// whose rows open a Drawer (entry "table"), and the AA-1236 table states (entry "table-states": groups, no match,
// light chrome), and the AA-1243 selection (entry "table-selection"). Invented demo rows only.

import { useMemo, useRef, useState } from "react";
import { Button } from "./Buttons";
import { DataTable, type ColumnDef } from "./DataTable";
import { Drawer } from "./Drawer";
import { Field, Input } from "./FormControls";
import { StatusBadge } from "./primitives";
import { K, TYPE, SPACE } from "./tokens";
import { GALLERY_MESSAGES } from "./kitGallery.messages";
import { useT } from "./useI18n";

export type DemoTrip = { id: string; name: string; days: number; status: string };

// Invented demo rows (no real tour): five, so the three-row page shows the pager and its page-size select.
export const DEMO_TRIPS: DemoTrip[] = [
  { id: "t1", name: "Lantern Valley Walk", days: 4, status: "approved" },
  { id: "t2", name: "Misty Ridge Cycle", days: 6, status: "pending" },
  { id: "t3", name: "Coral Bay Kayak", days: 3, status: "approved" },
  { id: "t4", name: "Pine Hollow Trek", days: 8, status: "held" },
  { id: "t5", name: "Salt Flat Sunrise", days: 2, status: "rejected" },
];

/** AA-1131 — a DataTable whose rows open a Drawer: keyboard rows (Tab, Enter), the drawer's name, initial focus, trap and
 *  focus return, and the named page-size select. The visual job's keyboard check drives this entry. */
export function TableDemo() {
  const t = useT(GALLERY_MESSAGES);
  const [open, setOpen] = useState<DemoTrip | null>(null);
  const noteRef = useRef<HTMLInputElement>(null);
  const columns = useMemo<ColumnDef<DemoTrip, unknown>[]>(() => [
    { id: "name", header: t("colTrip"), accessorKey: "name" },
    // No column meta here (the meta keys the kit reads are declared in DataTable.tsx; TableStatesDemo uses `priority`).
    { id: "days", header: t("colDays"), accessorKey: "days" },
    { id: "status", header: t("colStatus"), accessorKey: "status", cell: (c) => <StatusBadge status={c.row.original.status} /> },
  ], [t]);
  return (
    <div data-kit-gallery-state="drawer-open" style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
      <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("tableHint")}</div>
      <DataTable<DemoTrip> data={DEMO_TRIPS} columns={columns} tableId="kit-gallery-trips" getRowId={(r) => r.id}
        pageSize={3} pageSizeOptions={[3, 10]} searchable={false} onRowClick={setOpen} />
      <Drawer open={open !== null} onClose={() => setOpen(null)} title={open?.name} initialFocusRef={noteRef}
        testId="kit-gallery-drawer"
        footer={<Button size="sm" onClick={() => setOpen(null)}>{t("drawerSave")}</Button>}>
        {open && (
          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
              <StatusBadge status={open.status} />
              <span>{t("drawerDays", open.days)}</span>
            </div>
            <div>{t("drawerBody")}</div>
            <Field label={t("drawerNote")}>
              <Input ref={noteRef} defaultValue="" />
            </Field>
          </div>
        )}
      </Drawer>
    </div>
  );
}

/** AA-1236 — the DataTable states: groups (a header row per status), the no-match state of a filtered list, and the
 *  light chrome of a list that fits one page. Column `priority` (the phone card) is set on the grouped table. */
export function TableStatesDemo() {
  const t = useT(GALLERY_MESSAGES);
  const columns = useMemo<ColumnDef<DemoTrip, unknown>[]>(() => [
    { id: "name", header: t("colTrip"), accessorKey: "name" },
    { id: "days", header: t("colDays"), accessorKey: "days", meta: { priority: 1 } },
    { id: "status", header: t("colStatus"), accessorKey: "status", cell: (c) => <StatusBadge status={c.row.original.status} /> },
  ], [t]);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
      <DataTable<DemoTrip> data={DEMO_TRIPS} columns={columns} tableId="kit-gallery-grouped" getRowId={(r) => r.id}
        searchable={false} paginate={false} groupBy={(r) => r.status} groupLabel={(k) => <StatusBadge status={k} />}
        caption={t("tableGrouped")} />
      <DataTable<DemoTrip> data={[]} columns={columns} tableId="kit-gallery-nomatch" getRowId={(r) => r.id}
        searchable={false} filtered noMatchTitle={t("tableNoMatch")} onClearFilters={() => {}} />
      <DataTable<DemoTrip> data={DEMO_TRIPS.slice(0, 2)} columns={columns} tableId="kit-gallery-light"
        getRowId={(r) => r.id} searchable={false} caption={t("tableLight")} />
    </div>
  );
}

/** AA-1243 — selection owned by the page (`selectedIds`): one row ticked, so the header box is half ticked and the bulk
 *  bar shows. The keyboard check drives this entry: Tab to a header sorts, and on a phone "Select all" ticks every card. */
export function TableSelectionDemo() {
  const t = useT(GALLERY_MESSAGES);
  const [ids, setIds] = useState<string[]>(["t2"]);
  const columns = useMemo<ColumnDef<DemoTrip, unknown>[]>(() => [
    { id: "name", header: t("colTrip"), accessorKey: "name" },
    { id: "days", header: t("colDays"), accessorKey: "days", meta: { align: "right" } },
    { id: "status", header: t("colStatus"), accessorKey: "status", cell: (c) => <StatusBadge status={c.row.original.status} /> },
  ], [t]);
  return (
    <DataTable<DemoTrip> data={DEMO_TRIPS} columns={columns} tableId="kit-gallery-selection" getRowId={(r) => r.id}
      searchable={false} caption={t("tableSelection")} enableSelection selectedIds={ids} onSelectedIdsChange={setIds}
      bulkActions={({ selectedRows, clearSelection }) => (
        <Button size="sm" onClick={clearSelection}>{t("tableApprove", selectedRows.length)}</Button>
      )} />
  );
}
