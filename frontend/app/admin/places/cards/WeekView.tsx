"use client";
// app/admin/places/cards/WeekView.tsx — AA-1314: the weekly sample of place cards as a counted queue (AA-1402, GET
// /admin/content-quality/place-cards/sample): the cards still to check, each with why it was drawn. A holder of
// quality.write labels the sample (each verdict carries the sample id, a reject says what is wrong); the content role
// gives a plain verdict (docs/context/content-role-charter.md). No sample yet (404) is not an error.

import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import {
  ApiError, apiGet, Badge, Button, ChipButton, DataTable, K, LoadError, LoadingScreen, Section, SPACE, TYPE,
  useAdminIdentity, useFormat, useT, type ColumnDef,
} from "../../../_kit";
import { splitSample } from "@/lib/placeCardsView";
import { can } from "@/lib/rbac";
import { useCodeText } from "../../_components/useCodeText";
import { FactsCell, PlaceCell, StatusBadge } from "./cells";
import type { PlaceCardSample, SampleCard } from "./shared";
import { PC, PV, STRATUM } from "./messages";
import { BulkVerdicts, CardActions, SAMPLE_KEY, useVerdicts } from "./verdicts";

/** The newest weekly sample; null = none has been drawn yet. */
async function readSample(): Promise<PlaceCardSample | null> {
  try {
    return await apiGet<PlaceCardSample>("/api/admin/content-quality/place-cards/sample", { admin: true });
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

/** The sample and its split for this reader. Read only when `on`: the API refuses it to a reader without verdicts. */
export function useWeek(on: boolean) {
  const { role } = useAdminIdentity();
  const read = useQuery({ queryKey: [SAMPLE_KEY], queryFn: readSample, enabled: on });
  const sampleId = can(role, "quality.write") ? read.data?.sample_id ?? null : null;
  const split = useMemo(() => (read.data ? splitSample(read.data.cards, sampleId) : null), [read.data, sampleId]);
  return { read, sampleId, split };
}
export type Week = ReturnType<typeof useWeek>;

export default function WeekView({ week, onAll }: { week: Week; onAll: () => void }) {
  const v = useT(PV);
  const { read, split } = week;
  if (read.isError) return <SampleError read={read} />;
  if (read.data === undefined) return <LoadingScreen message={v("loadingWeek")} />;
  if (!read.data || !split) {
    return (
      <Section bodyStyle={{ display: "grid", gap: SPACE.sm, justifyItems: "start" }}>
        <b>{v("noSample")}</b>
        <span style={{ fontSize: TYPE.small, color: K.muted }}>{v("noSampleDesc")}</span>
        <Button size="sm" onClick={onAll}>{v("allCards")}</Button>
      </Section>
    );
  }
  return <WeekCards sample={read.data} split={split} sampleId={week.sampleId} />;
}

function SampleError({ read }: { read: UseQueryResult<PlaceCardSample | null> }) {
  const v = useT(PV);
  return <LoadError what={v("theWeek")} detail={read.error?.message} retrying={read.isFetching} onRetry={() => read.refetch()} />;
}

function WeekCards({ sample, split, sampleId }: {
  sample: PlaceCardSample; split: NonNullable<Week["split"]>; sampleId: string | null;
}) {
  const t = useT(PC);
  const v = useT(PV);
  const { verdicts, selectedIds, setSelectedIds, dialog } = useVerdicts(sampleId);
  const stratum = useCodeText(STRATUM);
  const { formatDate } = useFormat();
  const [checked, setChecked] = useState(false);
  const columns = useMemo<ColumnDef<SampleCard, unknown>[]>(() => [
    { accessorKey: "display_name", header: t("colPlace"), cell: (c) => <PlaceCell card={c.row.original} /> },
    { id: "facts", header: t("colCheckedFacts"), enableSorting: false, cell: (c) => <FactsCell card={c.row.original} /> },
    { accessorKey: "stratum", header: v("whyDrawn"), cell: (c) => <Badge dot={false}>{stratum(c.row.original.stratum)}</Badge> },
    { accessorKey: "atoms", header: t("colAtoms") },
    { accessorKey: "status", header: t("colStatus"), cell: (c) => <StatusBadge status={c.row.original.status} /> },
    { id: "actions", header: "", enableSorting: false, cell: (c) => <CardActions card={c.row.original} verdicts={verdicts} /> },
  ], [stratum, t, v, verdicts]);
  const rows = checked ? split.checked : split.left;
  const show = (next: boolean) => {
    setChecked(next);
    setSelectedIds([]);
  };
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.md, minWidth: 0 }}>
      <p data-testid="place-cards-week" style={{ margin: 0, fontSize: TYPE.small, color: K.body }}>
        {v("weekLine", sample.week ?? formatDate(sample.created_at), split.checked.length, split.checked.length + split.left.length)}
        {split.gone > 0 && ` ${v("gone", split.gone)}`}
      </p>
      <DataTable<SampleCard> key={checked ? "checked" : "left"} data={rows} columns={columns} tableId="admin-place-cards-week"
        getRowId={(c) => c.card_id} enableSelection={verdicts.allowed}
        selectedIds={selectedIds} onSelectedIdsChange={setSelectedIds}
        bulkActions={({ selectedRows }) => <BulkVerdicts cards={selectedRows} verdicts={verdicts} />}
        pageSize={50} tableMinWidth={900} searchable={false}
        emptyTitle={checked ? v("noneChecked") : v("weekDone")} emptyDescription={checked ? undefined : v("weekDoneDesc")}
        toolbarExtra={
          <div role="group" aria-label={v("showCards")} style={{ display: "flex", gap: SPACE.sm }}>
            <ChipButton size="sm" selected={!checked} onClick={() => show(false)}>{v("toCheck", split.left.length)}</ChipButton>
            <ChipButton size="sm" selected={checked} onClick={() => show(true)}>{v("checked", split.checked.length)}</ChipButton>
          </div>
        } />
      {dialog}
    </div>
  );
}
