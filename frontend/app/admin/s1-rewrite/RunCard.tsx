"use client";
// app/admin/s1-rewrite/RunCard.tsx — AA-1305: one rewrite run from the server's state: who started it, how far it is,
// each tour's status, stage and result, and Stop for the tours that still wait. It stays readable after the run ended.

import { useState } from "react";
import Link from "next/link";
import {
  apiSend, Badge, Button, DataTable, DateText, K, LinkButton, Section, SPACE, TYPE, useConfirm, useT, useToast,
  type ColumnDef,
} from "../../_kit";
import { endedCount, outcomeKey, type RewriteRun, type RunTour, type TourRunStatus } from "./rewriteRun";
import { RR } from "./rewriteRun.messages";
import { StageProgressBar } from "./StageProgressBar";

const TONES: Record<TourRunStatus, "neutral" | "warning" | "success" | "danger"> = {
  queued: "neutral", running: "warning", done: "success", failed: "danger", stopped: "neutral", skipped: "neutral",
};
const COUNTS = [["running", "nRunning"], ["queued", "nQueued"], ["done", "nDone"], ["failed", "nFailed"],
  ["stopped", "nStopped"], ["skipped", "nSkipped"]] as const;
const SEO: Record<string, "seoQueued" | "seoRunning" | "seoSucceeded"> = {
  queued: "seoQueued", running: "seoRunning", succeeded: "seoSucceeded",
};
const note = { fontSize: TYPE.small, color: K.muted } as const;

/** The status of one tour, with its stage while it is being rewritten (also used by the tour list of the page). */
export function TourRunBadge({ tour }: { tour: RunTour }) {
  const t = useT(RR);
  return (
    <div>
      <Badge tone={TONES[tour.status]}>{t(tour.status)}</Badge>
      {tour.status === "running" && <StageProgressBar stage={tour.stage} isRetry={tour.retrying} />}
    </div>
  );
}

/** What a tour's rewrite led to, in words; nothing while it waits or runs. */
function TourResult({ tour }: { tour: RunTour }) {
  const t = useT(RR);
  if (tour.status === "skipped") return <>{t("whySkipped")}</>;
  if (tour.status === "failed") {
    return <>{t(tour.failure === "budget" ? "whyBudget" : tour.failure === "ai_refused" ? "whyAi_refused" : "whyError")}</>;
  }
  const key = tour.status === "done" ? outcomeKey(tour.outcome) : null;
  return <>{key ? t(key) : "—"}</>;
}

function useStop(run: RewriteRun, onChanged: () => void) {
  const t = useT(RR);
  const toast = useToast();
  const { confirm, confirmDialog } = useConfirm();
  const [busy, setBusy] = useState(false);
  const stop = async () => {
    const ok = await confirm({
      title: t("stopTitle"), object: t("stopObject", run.counts.queued),
      consequence: t("stopConsequence", run.counts.running), confirmLabel: t("stopConfirm"), destructive: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      const out = await apiSend<{ stopped: number }>(`/api/admin/s1/runs/${run.run_id}/stop`, { admin: true });
      toast.success(t("stopped_n", out.stopped));
    } catch {
      toast.error(t("stopFailed"));
    } finally {
      setBusy(false);
      onChanged();
    }
  };
  return { stop, busy, confirmDialog };
}

function Progress({ run }: { run: RewriteRun }) {
  const t = useT(RR);
  const ended = endedCount(run);
  return (
    <div role="progressbar" aria-label={t("progressLabel")} aria-valuemin={0} aria-valuemax={run.total} aria-valuenow={ended}
      aria-valuetext={t("ended", ended, run.total)}
      style={{ height: 6, borderRadius: 3, background: K.line, overflow: "hidden", margin: `${SPACE.md} 0` }}>
      <div style={{ height: "100%", width: `${(ended / Math.max(run.total, 1)) * 100}%`, background: K.success }} />
    </div>
  );
}

/** Who started the run, in words. */
function useStarter(run: RewriteRun): string {
  const t = useT(RR);
  if (run.mine) return t("startedByYou");
  return run.started_by ? t("startedBy", run.started_by) : t("startedByUnknown");
}

function useColumns(onLive: (tour: RunTour) => void): ColumnDef<RunTour, unknown>[] {
  const t = useT(RR);
  return [
    { id: "tour", header: t("colTour"), accessorFn: (x) => x.name ?? "",
      cell: ({ row: { original: x } }) => <span style={{ fontWeight: 500, color: K.ink }}>{x.name ?? t("unknownTour")}</span> },
    { id: "status", header: t("colStatus"), accessorKey: "status", cell: ({ row: { original: x } }) => (
      <div>
        <TourRunBadge tour={x} />
        {x.status === "running" && (
          <LinkButton size="sm" style={{ marginTop: SPACE.xs, fontSize: TYPE.caption }} onClick={() => onLive(x)}>
            {t("liveView")}
          </LinkButton>
        )}
      </div>
    ) },
    { id: "score", header: t("colScore"), accessorFn: (x) => x.quality_score ?? -1, meta: { align: "right" },
      cell: ({ row: { original: x } }) => <>{x.quality_score != null ? x.quality_score.toFixed(1) : "—"}</> },
    { id: "result", header: t("colResult"), enableSorting: false,
      cell: ({ row: { original: x } }) => <TourResult tour={x} /> },
  ];
}

/** How far the run is: the bar, the counts, the keyword data, and that the page may be closed. */
function RunState({ run }: { run: RewriteRun }) {
  const t = useT(RR);
  return (
    <>
      <Progress run={run} />
      <div data-testid="s1-run-counts" style={{ ...note, display: "flex", gap: SPACE.md, flexWrap: "wrap" }}>
        <strong style={{ color: K.ink }}>{t("ended", endedCount(run), run.total)}</strong>
        {COUNTS.filter(([s]) => run.counts[s] > 0).map(([s, key]) => <span key={s}>{t(key, run.counts[s])}</span>)}
      </div>
      {run.active && run.seo_data && <div style={{ ...note, marginTop: SPACE.xs }}>{t(SEO[run.seo_data] ?? "seoOther")}</div>}
      {run.active && <div style={{ ...note, marginTop: SPACE.xs }}>{t("closeNote")}</div>}
    </>
  );
}

export function RunCard({ run, onChanged, onLive }: {
  run: RewriteRun; onChanged: () => void; onLive: (tour: RunTour) => void;
}) {
  const t = useT(RR);
  const { stop, busy, confirmDialog } = useStop(run, onChanged);
  const [open, setOpen] = useState(run.active);
  const starter = useStarter(run);
  const columns = useColumns(onLive);
  return (
    <Section
      testId="s1-run-card" style={{ marginBottom: SPACE.lg }}
      title={<span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm }}>
        {t("title")} <Badge tone={run.active ? "warning" : "success"}>{t(run.active ? "going" : "finished")}</Badge>
      </span>}
      description={<>{starter} · <DateText value={run.started_at} withTime /></>}
      actions={
        <>
          {run.can_stop && <Button size="sm" variant="secondary" disabled={busy} onClick={() => void stop()}>{t("stop")}</Button>}
          {!run.active && run.counts.done > 0 && (
            <Link href="/admin/master-content" style={{ fontSize: TYPE.small, color: K.accentDeep }}>{t("viewMaster")}</Link>
          )}
        </>
      }
    >
      <RunState run={run} />
      <LinkButton size="sm" aria-expanded={open} style={{ marginTop: SPACE.sm }} onClick={() => setOpen(!open)}>
        {open ? t("hideTours") : t("showTours", run.total)}
      </LinkButton>
      {open && (
        <div style={{ marginTop: SPACE.sm }}>
          <DataTable<RunTour> tableId="s1-run-tours" caption={t("title")} data={run.tours} columns={columns}
            getRowId={(x) => x.tour_id} searchable={false} columnPicker={false} pageSize={10} />
        </div>
      )}
      {confirmDialog}
    </Section>
  );
}
