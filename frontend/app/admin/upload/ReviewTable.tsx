"use client";
// app/admin/upload/ReviewTable.tsx — AA-1491: the rows of Duplicate Review as one table (cards on a phone): both tours with
// SKU, days, provider and words, how alike the itineraries are, on sale or not, and the decision. Select rows for one
// decision; Compare opens both itineraries.

import { useState } from "react";
import { Button, DataTable, K, SPACE, TYPE, useCanWrite, useT, type ColumnDef } from "../../_kit";
import { BulkBar } from "./BulkBar";
import { CompareDrawer } from "./CompareDrawer";
import { DR } from "./DuplicateReview.messages";
import type { MergeChoice } from "./MergePanel";
import { DecisionCell, Likeness, NewTour, OldTour } from "./ReviewCells";
import type { BulkDecision, RowResult } from "./reviewRows";
import type { Decision, StagingItem } from "./stagingDecisions";

export interface ReviewTableProps {
  items: StagingItem[];
  decisions: Record<string, Decision | undefined>;
  merges: Record<string, MergeChoice>;
  results: Record<string, RowResult>;
  submitted: Record<string, boolean>;
  disabled: boolean;
  selected: string[];
  onSelected: (ids: string[]) => void;
  onDecision: (id: string, d: Decision | undefined) => void;
  onMerge: (id: string, c: MergeChoice) => void;
  onNoted: (id: string, note: string) => void;
  onBulk: (rows: StagingItem[], decision: BulkDecision, reason: string) => void;
}

export function ReviewTable(p: ReviewTableProps) {
  const t = useT(DR);
  const canWrite = useCanWrite("content.write");
  const [openId, setOpenId] = useState<string | null>(null);
  const open = p.items.find((i) => i.staging_id === openId);

  function choose(item: StagingItem, d: Decision | undefined) {
    p.onDecision(item.staging_id, d);
    if (d === "merge") setOpenId(item.staging_id);      // a merge asks for a reason and its choices
  }
  const decision = (item: StagingItem) => {
    const id = item.staging_id;
    return (
      <DecisionCell item={item} decision={p.decisions[id]} result={p.results[id]} disabled={p.disabled}
        needsReason={id !== openId && p.decisions[id] === "merge" && !p.merges[id]?.ready} onDecision={(d) => choose(item, d)} />
    );
  };
  const compare = (item: StagingItem) => (
    <Button size="sm" variant="secondary" style={{ whiteSpace: "nowrap" }} aria-label={t("compareFor", item.incoming.src_name || "—")}
      onClick={() => setOpenId(item.staging_id)}>{t("compare")}</Button>
  );
  const columns: ColumnDef<StagingItem, unknown>[] = [
    { id: "new", header: t("colNew"), accessorFn: (i) => i.incoming.src_name ?? "", cell: ({ row }) => <NewTour item={row.original} /> },
    { id: "old", header: t("colOld"), accessorFn: (i) => i.existing.src_name ?? "", cell: ({ row }) => <OldTour item={row.original} /> },
    { id: "likeness", header: t("colLikeness"), accessorFn: (i) => i.likeness ?? -1, cell: ({ row }) => <Likeness item={row.original} /> },
    { id: "compare", header: t("compare"), enableSorting: false, cell: ({ row }) => compare(row.original) },
    { id: "decision", header: t("colDecision"), enableSorting: false, cell: ({ row }) => decision(row.original) },
  ];
  return (
    <>
      <DataTable<StagingItem>
        tableId="upload-duplicate-review" caption={t("caption")} data={p.items} columns={columns} getRowId={(i) => i.staging_id}
        searchText={(i) => [i.incoming.src_name, i.incoming.sku, i.incoming.provider, i.existing.src_name, i.existing.sku].join(" ")}
        rowTestId={() => "staged-row"} compact columnPicker={false} tableMinWidth={920} pageSize={50}
        enableSelection selectedIds={p.selected} onSelectedIdsChange={p.onSelected}
        bulkActions={({ selectedRows }) => <BulkBar selected={selectedRows} sent={p.submitted} disabled={p.disabled} onRun={p.onBulk} />}
        phoneCard={(i) => (
          <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
            <NewTour item={i} />
            <OldTour item={i} />
            {i.matched_tour_id && <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("colLikeness")}</div>}
            {i.matched_tour_id && <Likeness item={i} />}
            <div>{compare(i)}</div>
            {decision(i)}
          </div>
        )}
      />
      <CompareDrawer item={open} onClose={() => setOpenId(null)} merge={open && p.merges[open.staging_id]}
        merging={!!open && p.decisions[open.staging_id] === "merge" && !p.submitted[open.staging_id]}
        canNote={canWrite && !!open && !p.submitted[open.staging_id]} onNoted={p.onNoted}
        onMerge={(c) => open && p.onMerge(open.staging_id, c)}>
        {open && decision(open)}
      </CompareDrawer>
    </>
  );
}
