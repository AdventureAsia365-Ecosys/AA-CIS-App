// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/dataTableCards.tsx
// AA-1236 — the DataTable's phone card list and its body states, moved out of DataTable.tsx (AA-1097 size ratchet):
//   - DataTableCards: AA-752 phone card mode (< 768px). The first visible non-select column is the card title; the
//     next columns are label/value rows (only the ones with a `priority` when any has one, dataTableView.ts
//     phoneCardColumns); `phoneCard` draws the body itself. The selection checkbox (if on) sits top-right of each card.
//     With `groupBy` each group is a role="group" named by its key, under a label.
//   - GroupHeader: the words of a group (the page's `groupLabel`, else the key) and its row count.
//   - DataTableLoading: the loader (AA-1230 a role="status" region), card-shaped on a phone (AA-760).
//   - DataTableNoMatch: "No rows match" + Clear filters (AA-1236).

import { flexRender, type Cell, type Row } from "@tanstack/react-table";
import { SearchX } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./Buttons";
import { columnLabel } from "./dataTableHeader";
import { rowOpenProps } from "./dataTableRows";
import { phoneCardColumns } from "./dataTableView";
import { EmptyState, SkeletonBar, SkeletonStyle, TableSkeleton } from "./primitives";
import { KIT_MESSAGES } from "./kit.messages";
import { K, TYPE, RADIUS, SPACE } from "./tokens";
import { useT } from "./useI18n";

/** AA-760 — `meta: { hideLabelOnCard: true }`: phone card mode shows the cell without its label. */
export function hideLabelOnCard(def: { meta?: unknown }): boolean {
  return (def.meta as { hideLabelOnCard?: boolean } | undefined)?.hideLabelOnCard === true;
}

/** A group's words and its row count (table header row and phone group label). */
export function GroupHeader<T>({ groupKey, rows, groupLabel }: {
  groupKey: string;
  rows: T[];
  groupLabel?: (key: string, rows: T[]) => ReactNode;
}) {
  return (
    <>
      {groupLabel ? groupLabel(groupKey, rows) : groupKey}
      <span style={{ marginLeft: SPACE.sm, fontWeight: 500, color: K.muted }}>{rows.length}</span>
    </>
  );
}

type CardOptions<T> = {
  onRowClick?: (row: T) => void;
  rowTestId?: (row: T) => string;
  phoneCard?: (row: T) => ReactNode;
  /** The kit word for a blank header ("Actions"). */
  actionsWord: string;
};

function CardField<T>({ cell, actionsWord }: { cell: Cell<T, unknown>; actionsWord: string }) {
  const content = flexRender(cell.column.columnDef.cell, cell.getContext());
  if (hideLabelOnCard(cell.column.columnDef)) {
    return <div style={{ display: "flex", justifyContent: "flex-end" }}>{content}</div>;
  }
  return (
    <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: SPACE.md }}>
      <span style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, flexShrink: 0 }}>
        {columnLabel(cell.column.columnDef.header, cell.column.id, actionsWord)}
      </span>
      <span style={{ fontSize: TYPE.small, color: K.body, minWidth: 0, textAlign: "right" }}>{content}</span>
    </div>
  );
}

function CardBody<T>({ row, title, phoneCard }: { row: Row<T>; title?: Cell<T, unknown>; phoneCard?: (row: T) => ReactNode }) {
  if (phoneCard) return <div data-kit-card-template="" style={{ flex: 1, minWidth: 0 }}>{phoneCard(row.original)}</div>;
  return (
    <div className="aa-dt-card-title" style={{ flex: 1, minWidth: 0, fontSize: TYPE.body, fontWeight: 600, color: K.ink }}>
      {title && flexRender(title.column.columnDef.cell, title.getContext())}
    </div>
  );
}

function DataTableCard<T>({ row, opts }: { row: Row<T>; opts: CardOptions<T> }) {
  const cells = row.getVisibleCells();
  const dataCells = cells.filter((c) => c.column.id !== "__select");
  const titleCell = dataCells[0];
  const selectCell = cells.find((c) => c.column.id === "__select");
  const order = phoneCardColumns(dataCells.map((c) => ({ id: c.column.id, meta: c.column.columnDef.meta })), titleCell?.column.id);
  const restCells = opts.phoneCard ? [] : order.flatMap((id) => dataCells.filter((c) => c.column.id === id));
  const selected = row.getIsSelected();
  return (
    <div
      data-testid={opts.rowTestId ? opts.rowTestId(row.original) : "kit-datatable-row"}
      data-kit-row=""
      {...rowOpenProps(opts.onRowClick, row.original)}
      style={{
        border: `1px solid ${selected ? K.accentBorder : K.line}`,
        borderRadius: RADIUS.lg,
        background: selected ? K.accentTint : K.card,
        padding: "12px 14px",
        cursor: opts.onRowClick ? "pointer" : undefined,
      }}
    >
      <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
        <CardBody row={row} title={titleCell} phoneCard={opts.phoneCard} />
        {selectCell && <div style={{ flexShrink: 0 }}>{flexRender(selectCell.column.columnDef.cell, selectCell.getContext())}</div>}
      </div>
      {restCells.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 10 }}>
          {restCells.map((cell) => <CardField key={cell.id} cell={cell} actionsWord={opts.actionsWord} />)}
        </div>
      )}
    </div>
  );
}

/** The phone card list (groups when `grouped`). */
export function DataTableCards<T>({ groups, grouped, caption, groupLabel, ...opts }: CardOptions<T> & {
  groups: { key: string; rows: Row<T>[] }[];
  grouped: boolean;
  caption?: string;
  groupLabel?: (key: string, rows: T[]) => ReactNode;
}) {
  return (
    <div data-testid="kit-datatable-body" role={caption ? "region" : undefined} aria-label={caption}
      style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {/* Title cells are written for a narrow desktop column (one line + ellipsis); on a card the
          title is the main content, so let it wrap. */}
      <style>{`.aa-dt-card-title, .aa-dt-card-title * { white-space: normal !important; max-width: none !important; overflow-wrap: anywhere; }`}</style>
      {groups.map((g) => {
        const cards = g.rows.map((row) => <DataTableCard key={row.id} row={row} opts={opts} />);
        if (!grouped) return cards;
        return (
          <div key={`g:${g.key}`} role="group" aria-label={g.key} data-kit-group={g.key}
            style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
            <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.ink3, paddingTop: SPACE.xs }}>
              <GroupHeader groupKey={g.key} rows={g.rows.map((r) => r.original)} groupLabel={groupLabel} />
            </div>
            {cards}
          </div>
        );
      })}
    </div>
  );
}

/** The loader: card-shaped on a phone (a table grid made the layout jump), a table skeleton on a wide screen. */
export function DataTableLoading({ isPhone, cols, label }: { isPhone: boolean; cols: number; label: string }) {
  if (!isPhone) {
    return (
      <div role="status" aria-busy="true" aria-label={label} style={{ padding: SPACE.lg }}>
        <TableSkeleton rows={6} cols={cols} />
      </div>
    );
  }
  return (
    <div role="status" aria-busy="true" aria-label={label} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SkeletonStyle />
      {[0, 1, 2, 3].map((i) => (
        <div key={i} style={{ border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, background: K.card, padding: "12px 14px", display: "flex", flexDirection: "column", gap: 10 }}>
          <SkeletonBar w={`${70 - i * 8}%`} h={14} />
          <SkeletonBar w="45%" h={11} />
          <SkeletonBar w="30%" h={11} />
        </div>
      ))}
    </div>
  );
}

/** AA-1236 — the no-match state: the search or the page's filters left no row. Clear shows when `canClear`. */
export function DataTableNoMatch({ title, description, canClear, onClear }: {
  title?: string;
  description?: string;
  canClear: boolean;
  onClear: () => void;
}) {
  const t = useT(KIT_MESSAGES);
  return (
    <div data-testid="kit-datatable-nomatch">
      <EmptyState icon={<SearchX size={30} aria-hidden />} title={title ?? t("noMatchTitle")}
        description={description ?? t("noMatchDescription")}
        action={canClear && (
          <Button variant="secondary" size="sm" onClick={onClear} testId="kit-datatable-clear-filters">
            {t("resetFilters")}
          </Button>
        )} />
    </div>
  );
}
