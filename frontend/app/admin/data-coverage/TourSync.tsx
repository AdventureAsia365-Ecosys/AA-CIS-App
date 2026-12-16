"use client";
// app/admin/data-coverage/TourSync.tsx — AA-1428: the section Tour sync of Data coverage (Today's row opens it). Read
// only: what the newest check found, where, and how to put it right; one button runs the check again (ops.write).
// API: GET /api/admin/tour-sync, POST /api/admin/tour-sync/run (backend api/routers/admin_tour_sync.py). It asks again
// only while a check is queued or running. Rules: lib/tourSync.ts.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { RefreshCw } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import {
  Badge, Button, Callout, DataTable, DateText, ErrorState, K, SPACE, Section, SkeletonBar, TYPE, apiGet, apiSend, mono,
  sans, space, useCanWrite, useLang, useT, useToast, type Translator,
} from "../../_kit";
import {
  ACTIVE_REFETCH_MS, EXAMPLES_SHOWN, TOUR_SYNC_ANCHOR, TOUR_SYNC_API, TOUR_SYNC_RUN_API, exampleHref, exampleLabel,
  rowKind, say, verdictOf, visibleRows, type Lang, type RowKind, type TourSyncAnswer, type TourSyncCheck, type TourSyncRun,
  type Verdict,
} from "@/lib/tourSync";
import { TOUR_SYNC } from "./tourSync.messages";

type T = Translator<typeof TOUR_SYNC.en>;
const QUERY_KEY = ["tour-sync"] as const;

export function TourSync() {
  const t = useT(TOUR_SYNC);
  const query = useQuery({
    queryKey: QUERY_KEY,
    queryFn: () => apiGet<TourSyncAnswer>(TOUR_SYNC_API),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
    refetchInterval: (q) => (q.state.data?.active_job_id ? ACTIVE_REFETCH_MS : false),
  });
  const data = query.data;
  return (
    // the anchor stands before the data does, so Today's link lands on it
    <div id={TOUR_SYNC_ANCHOR} style={{ scrollMarginTop: space(11), marginBottom: SPACE.xl }}>
      <Section title={t("title")} description={t("description")} testId="tour-sync"
        actions={<RunButton active={Boolean(data?.active_job_id)} />} bodyStyle={{ display: "grid", gap: SPACE.md }}>
        {query.isError && !data && (
          <ErrorState message={(query.error as Error).message || t("loadError")} onRetry={() => query.refetch()} />
        )}
        {query.isPending && [0, 1, 2].map((i) => <SkeletonBar key={i} w="100%" h={28} />)}
        {data && <Result data={data} />}
      </Section>
    </div>
  );
}

function RunButton({ active }: { active: boolean }) {
  const t = useT(TOUR_SYNC);
  const toast = useToast();
  const qc = useQueryClient();
  const may = useCanWrite("ops.write");
  const start = useMutation({
    mutationFn: () => apiSend<{ job_id: string; created: boolean }>(TOUR_SYNC_RUN_API, { body: {} }),
    onSuccess: (res) => {
      toast.success(res.created ? t("queued") : t("alreadyRunning"));
      void qc.invalidateQueries({ queryKey: QUERY_KEY });
    },
    onError: (e: Error) => toast.error(e.message || t("runError")),
  });
  if (!may) return null;
  const busy = active || start.isPending;
  return (
    <Button variant="secondary" size="sm" onClick={() => start.mutate()} disabled={busy} title={t("runTitle")}>
      <RefreshCw size={13} /> {busy ? t("running") : t("runNow")}
    </Button>
  );
}

const VERDICT_TONE = { passed: "success", failed: "danger", not_ready: "warning", never: "neutral" } as const;

function verdictLabel(t: T, v: Verdict, failing: number): string {
  return { passed: t("passed"), failed: t("failed", failing), not_ready: t("notReady"), never: t("never") }[v];
}

/** The sentence under the verdict when the run proves nothing (or never ran). */
function verdictNote(t: T, v: Verdict, jobs: number): string | null {
  if (v === "not_ready") return t("notReadyWhy", jobs);
  return v === "never" ? t("neverWhy") : null;
}

/** The verdict of the newest run, when it was made, and what to do when it proves nothing. */
function VerdictLine({ run }: { run: TourSyncRun | null }) {
  const t = useT(TOUR_SYNC);
  const verdict = verdictOf(run);
  const note = verdictNote(t, verdict, run?.queue_open ?? 0);
  return (
    <div style={{ display: "grid", gap: SPACE.sm }}>
      <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }} data-testid="tour-sync-verdict"
        data-verdict={verdict}>
        <Badge tone={VERDICT_TONE[verdict]}>{verdictLabel(t, verdict, run?.failing ?? 0)}</Badge>
        {run && <span style={muted}>{t("checkedAt")} <DateText value={run.finished_at} withTime /></span>}
      </div>
      {note && <p style={{ ...muted, margin: 0 }}>{note}</p>}
    </div>
  );
}

function Result({ data }: { data: TourSyncAnswer }) {
  const t = useT(TOUR_SYNC);
  const [all, setAll] = useState(false);
  return (
    <>
      <VerdictLine run={data.run} />
      {data.run && (
        <>
          <Checks rows={visibleRows(data.checks, all)} empty={t("allFine")} />
          <div>
            <Button variant="ghost" size="sm" onClick={() => setAll((x) => !x)}>
              {all ? t("showOpen") : t("showAll", data.checks.length)}
            </Button>
          </div>
        </>
      )}
      <Overrides rows={data.closed_with_reason ?? []} />
    </>
  );
}

const KIND_TONE = { wrong: "danger", unproven: "warning", list: "neutral", fine: "success" } as const;

function kindLabel(t: T, k: RowKind): string {
  return { wrong: t("kindWrong"), unproven: t("kindUnproven"), list: t("kindList"), fine: t("kindFine") }[k];
}

function Checks({ rows, empty }: { rows: TourSyncCheck[]; empty: string }) {
  const t = useT(TOUR_SYNC);
  const lang = useLang() as Lang;
  const columns = useMemo(() => buildColumns(t, lang), [t, lang]);
  if (rows.length === 0) return <p style={{ ...muted, margin: 0 }}>{empty}</p>;
  return (
    <DataTable<TourSyncCheck> tableId="tour-sync-checks" data={rows} columns={columns} getRowId={(r) => r.id} compact
      paginate={false} searchable={false} enableCsv={false} />
  );
}

function Where({ check }: { check: TourSyncCheck }) {
  const t = useT(TOUR_SYNC);
  const shown = check.examples.slice(0, EXAMPLES_SHOWN);
  const rest = check.examples.length - shown.length;
  return (
    <span style={{ display: "grid", gap: SPACE.xs, fontSize: TYPE.small }}>
      {shown.map((e) => {
        const href = exampleHref(check.example_kind, e.id);
        return href
          ? <Link key={e.id} href={href} style={{ color: K.accentDeep, overflowWrap: "anywhere" }}>{exampleLabel(e)}</Link>
          : <span key={e.id} title={e.id} style={{ fontFamily: mono, color: K.body }}>{exampleLabel(e)}</span>;
      })}
      {rest > 0 && <span style={muted}>{t("more", rest)}</span>}
    </span>
  );
}

const buildColumns = (t: T, lang: Lang): ColumnDef<TourSyncCheck, unknown>[] => [
  {
    id: "what", header: t("colWhat"), accessorFn: (r) => say(r, lang), enableSorting: false,
    cell: ({ row }) => {
      const kind = rowKind(row.original);
      return (
        <span style={{ display: "grid", gap: SPACE.xs, justifyItems: "start", whiteSpace: "normal" }}
          data-testid={`tour-sync-${row.original.id}`} data-kind={kind}>
          <Badge tone={KIND_TONE[kind]}>{kindLabel(t, kind)}</Badge>
          <span>{say(row.original, lang)}</span>
        </span>
      );
    },
  },
  {
    id: "count", header: t("colCount"), accessorFn: (r) => r.n, enableSorting: false, meta: { align: "right" },
    cell: ({ row }) => (
      <span style={{ display: "grid", fontVariantNumeric: "tabular-nums" }}>
        <span>{row.original.n ?? "–"}</span>
        {row.original.older ? <span style={muted}>{t("older", row.original.older)}</span> : null}
      </span>
    ),
  },
  {
    id: "where", header: t("colWhere"), enableSorting: false,
    cell: ({ row }) => (row.original.examples.length ? <Where check={row.original} /> : null),
  },
  {
    id: "repair", header: t("colRepair"), enableSorting: false,
    cell: ({ row }) => (rowKind(row.original) === "fine" ? null : (
      <span style={{ display: "grid", gap: SPACE.xs, whiteSpace: "normal" }}>
        <span>{say(row.original.repair, lang)}</span>
        <span style={{ ...muted, fontFamily: mono, overflowWrap: "anywhere" }}>{row.original.repair.how}</span>
      </span>
    )),
  },
];

function Overrides({ rows }: { rows: NonNullable<TourSyncAnswer["closed_with_reason"]> }) {
  const t = useT(TOUR_SYNC);
  if (rows.length === 0) return null;
  return (
    <Callout tone="neutral" title={t("overrides")} testId="tour-sync-overrides">
      {rows.map((w) => (
        <div key={`${w.name}${w.closed_at}`}>
          <DateText value={w.closed_at} /> · {t("overrideLine", w.name, w.reason)}
        </div>
      ))}
    </Callout>
  );
}

const muted: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, fontFamily: sans, lineHeight: 1.5 };
