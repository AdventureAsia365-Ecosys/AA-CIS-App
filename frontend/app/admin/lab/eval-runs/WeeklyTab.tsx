"use client";
// app/admin/lab/eval-runs/WeeklyTab.tsx — AA-1281: Writing Lab › Eval runs › Weekly. The weekly golden-subset eval:
// a few fixed golden samples per writer, rewritten each week by today's writers, checked by the pinned claim judge and
// compared with the stored baseline under a weekly spending cap. Read-only and $0 (GET
// /api/admin/writing-memory/eval-runs/weekly: settings in force, this week's spend, the last runs grouped by week;
// counts only, no text). A row opens the run in the Eval runs tab (its samples and outputs).

import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useMemo } from "react";
import {
  formatUsd, Badge, DataTable, ErrorState, KpiTile, Section, apiGet, mono, useFormat, type ColumnDef, SPACE, TYPE,
} from "../../../_kit";
import type { Translator } from "../../../_kit/core/i18n";
import {
  WEEKLY_LIMIT, claimsShift, evalRunHref, weeklyRows, weeklyTone, weeklyUrl,
  type WeeklyRun, type WeeklyView,
} from "@/lib/evalRuns";
import { ER } from "./messages";

type T = Translator<typeof ER.en>;

const code = (v: React.ReactNode) => <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{v ?? "—"}</span>;
const tiles: React.CSSProperties = {
  display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 170px), 1fr))", gap: SPACE.md,
  marginBottom: SPACE.lg,
};
const NO_ROWS: WeeklyRun[] = [];

function pairedCell(r: WeeklyRun, t: T): React.ReactNode {
  if (r.skipped_reason) {
    return <span style={{ fontSize: TYPE.caption }}>
      {t("weeklySkipped", r.fits_samples ?? 0, r.planned ?? 0, formatUsd(r.share_usd), formatUsd(r.need_usd))}</span>;
  }
  return <span style={{ fontSize: TYPE.caption }}>{t("weeklyPaired", r.paired ?? 0, r.planned ?? 0)}</span>;
}

function boundCell(r: WeeklyRun): React.ReactNode {
  if (r.upper_bound == null) return "—";
  return code(`${r.upper_bound.toFixed(2)} / ${(r.margin_claims ?? 0).toFixed(1)}`);
}

function weeklyColumns(t: T, formatDateTime: (d: string) => string): ColumnDef<WeeklyRun, unknown>[] {
  return [
    { accessorKey: "week", header: t("colWeek"), cell: (c) => code(c.row.original.week) },
    { accessorKey: "stage", header: t("colWriter"),
      cell: (c) => code(`${c.row.original.stage ?? "—"} · ${c.row.original.writer ?? "—"}`) },
    { accessorKey: "verdict", header: t("colVerdict"),
      cell: (c) => <Badge tone={weeklyTone(c.row.original.verdict)}>{c.row.original.verdict ?? "—"}</Badge> },
    { id: "paired", header: t("colPaired"), cell: (c) => pairedCell(c.row.original, t) },
    { id: "claims", header: t("colClaimsShift"), cell: (c) => code(claimsShift(c.row.original)) },
    { id: "bound", header: t("colBound"), cell: (c) => boundCell(c.row.original) },
    { accessorKey: "cost_usd", header: t("colCost"), cell: (c) => code(formatUsd(c.row.original.cost_usd)) },
    { accessorKey: "created_at", header: t("colCreated"),
      cell: (c) => <span style={{ whiteSpace: "nowrap", fontSize: TYPE.caption }}>
        {formatDateTime(c.row.original.created_at)}</span> },
  ];
}

function WeeklyTiles({ v, t }: { v: WeeklyView; t: T }) {
  const s = v.settings;
  return (
    <div style={tiles} data-testid="weekly-eval-tiles">
      <KpiTile size="sm" label={t("weeklyThisWeek", v.this_week.week)} value={formatUsd(v.this_week.spent_usd, { form: "whole" })}
        hint={t("weeklyCapLeft", formatUsd(s.cap_usd), formatUsd(v.this_week.left_usd))} />
      <KpiTile size="sm" label={t("weeklySchedule")} value={s.enabled ? t("weeklyOn") : t("weeklyOff")}
        hint={t("weeklyScheduleHint")} />
      <KpiTile size="sm" label={t("weeklySamples")} value={s.items_per_stage} hint={t("weeklySamplesHint")} />
      <KpiTile size="sm" label={t("weeklyMargin")} value={s.margin_claims} hint={t("weeklyMarginHint")} />
    </div>
  );
}

export default function WeeklyTab({ t }: { t: T }) {
  const router = useRouter();
  const { formatDateTime } = useFormat();
  const q = useQuery({
    queryKey: ["eval-runs", "weekly", WEEKLY_LIMIT],
    queryFn: () => apiGet<WeeklyView>(weeklyUrl()),
    staleTime: 60_000,
  });
  const cols = useMemo(() => weeklyColumns(t, formatDateTime), [t, formatDateTime]);
  const rows = useMemo(() => weeklyRows(q.data), [q.data]);
  if (q.error) {
    const message = q.error instanceof Error && q.error.message ? q.error.message : t("loadError");
    return <ErrorState message={message} onRetry={() => q.refetch()} />;
  }
  return (
    <Section title={t("weeklyTitle")} description={t("weeklyHelp")} testId="weekly-eval">
      {q.data && <WeeklyTiles v={q.data} t={t} />}
      <DataTable tableId="weekly-eval" data={rows.length ? rows : NO_ROWS} columns={cols} loading={q.isLoading}
        getRowId={(r) => r.run_id} compact searchable={false} paginate={false} tableMinWidth={860}
        emptyTitle={t("weeklyNone")}
        onRowClick={(r) => router.push(evalRunHref(r.run_id))} />
    </Section>
  );
}
