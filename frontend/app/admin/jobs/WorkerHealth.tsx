"use client";
// app/admin/jobs/WorkerHealth.tsx — AA-721 worker panel. Jobs run in a SEPARATE ECS service
// (aa-cis-dev-worker, `python -m shared.jobs.worker`), not inside the API container
// (JOB_WORKER_IN_API=false). The /workers endpoint returns up to 20 rows, most of them dead
// history, so by default we show live workers only, grouped by task_revision (a deploy brings up a
// newer revision; the old one drains, AA-711). A "show stopped (n)" toggle reveals the rest.
// Queue depth + running per worker + reaper totals complete the picture. shared.job_worker (mig 178).

import { useState } from "react";
import { Server } from "lucide-react";
import { ago, fmtSeconds, type Kind, type Worker, type WorkerHealthResp } from "./jobsShared";
import { Badge, Button, DataTable, Eyebrow, K, Section, mono, useFormat, useT, SPACE, TYPE } from "../../_kit";
import { JOBS } from "./messages";

function WorkerRow({ w, now }: { w: Worker; now: number }) {
  const t = useT(JOBS);
  const { formatDateTime: fmtTime } = useFormat();
  const agoT = (iso: string | null) => ago(iso, now, (d) => t("ago", d));
  const reaped = [...(w.last_reaped?.requeued ?? []), ...(w.last_reaped?.failed ?? [])];
  return (
    <div style={{ fontSize: TYPE.small, color: K.body, marginBottom: SPACE.sm }}>
      <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
        <span
          style={{ width: 8, height: 8, borderRadius: 4, background: w.alive ? K.success : K.muted2, display: "inline-block" }}
          aria-label={w.alive ? t("alive") : t("stopped")}
        />
        <span style={{ fontFamily: mono, color: K.ink3 }}>{w.host}</span>
        {w.alive ? (
          <span style={{ color: K.muted }}>
            {t("seenUp", agoT(w.last_seen_at), fmtSeconds((now - new Date(w.started_at).getTime()) / 1000))}
          </span>
        ) : (
          <span style={{ color: K.muted }}>
            {w.stopped_at ? t("stoppedAgo", agoT(w.stopped_at)) : t("silentSince", fmtTime(w.last_seen_at))}
          </span>
        )}
        <Badge tone={w.running_jobs >= w.max_parallel ? "warning" : "neutral"}>{t("runningOf", w.running_jobs, w.max_parallel)}</Badge>
      </div>
      <div style={{ color: K.muted, fontSize: TYPE.caption, marginTop: SPACE["2xs"], marginLeft: SPACE.lg }}>
        {t("reaper", w.reaped_requeued, w.reaped_failed)}
        {w.last_reap_at && <>{t("last", fmtTime(w.last_reap_at))}{reaped.length > 0 && ` (${reaped.map(id => id.slice(0, 8)).join(", ")})`}</>}
      </div>
    </div>
  );
}

export default function WorkerHealth({ health, kinds, now }: { health: WorkerHealthResp | null; kinds: Kind[]; now: number }) {
  const t = useT(JOBS);
  const [showStopped, setShowStopped] = useState(false);
  if (!health) return null;

  const alive = health.workers.filter(w => w.alive);
  const stopped = health.workers.filter(w => !w.alive);

  // Group the shown workers by their ECS task-definition revision (AA-711): a deploy brings up a
  // newer revision that takes over while the old one drains, so a transient two-revision view is
  // expected right after a deploy.
  const shown = showStopped ? health.workers : alive;
  const byRevision = new Map<number | null, Worker[]>();
  for (const w of shown) {
    const key = w.task_revision;
    (byRevision.get(key) ?? byRevision.set(key, []).get(key)!).push(w);
  }
  const revisions = Array.from(byRevision.keys()).sort((a, b) => (b ?? -1) - (a ?? -1));

  // Totals for the per-kind queue table (running per kind across all live workers, queue depth).
  const runningByKind: Record<string, number> = {};
  for (const r of health.running) runningByKind[r.kind] = (runningByKind[r.kind] ?? 0) + r.n;
  const queuedByKind = Object.fromEntries(health.queued.map(q => [q.kind, q]));
  const kindNames = Array.from(new Set([...kinds.map(k => k.kind), ...Object.keys(runningByKind), ...Object.keys(queuedByKind)]));
  const orphanRunning = health.running.filter(r => !r.worker_id || !alive.some(w => w.worker_id === r.worker_id));

  return (
    <Section style={{ marginBottom: SPACE.lg }} bodyStyle={{ padding: SPACE.lg }}>
      <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", marginBottom: SPACE.sm, flexWrap: "wrap" }}>
        <Server size={14} style={{ color: K.muted }} />
        <span style={{ fontSize: TYPE.caption, color: K.muted }}>
          {t("separateLead")}<span style={{ fontFamily: mono, color: K.ink3 }}>aa-cis-dev-worker</span>{t("separateTail")}
        </span>
      </div>

      <div style={{ display: "flex", gap: SPACE.xl, flexWrap: "wrap" }}>
        <div style={{ flex: "1 1 340px", minWidth: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, marginBottom: SPACE.xs }}>
            <Eyebrow>{t("workers")}</Eyebrow>
            {stopped.length > 0 && (
              <Button size="sm" variant="ghost" aria-expanded={showStopped} onClick={() => setShowStopped(v => !v)}
                style={{ marginLeft: "auto" }}>
                {showStopped ? t("hideStopped") : t("showStopped", stopped.length)}
              </Button>
            )}
          </div>

          {alive.length === 0 && !showStopped ? (
            <div style={{ fontSize: TYPE.small, color: K.danger }}>
              {t("noLiveWorker", health.alive_seconds)}
            </div>
          ) : (
            revisions.map(rev => {
              const list = byRevision.get(rev) ?? [];
              return (
                <div key={String(rev)} style={{ marginBottom: SPACE.sm }}>
                  <div style={{ fontSize: TYPE.caption, color: K.muted2, marginBottom: SPACE.xs }}>
                    {t("taskDef")} {rev == null ? t("unknown") : <span style={{ fontFamily: mono, color: K.ink3 }}>:{rev}</span>}
                    {" · "}{t("workerCount", list.length)}
                  </div>
                  {list.map(w => <WorkerRow key={w.worker_id} w={w} now={now} />)}
                </div>
              );
            })
          )}

          {orphanRunning.length > 0 && (
            <div style={{ fontSize: TYPE.caption, color: K.amber, marginTop: SPACE.xs }}>
              {t("orphan", orphanRunning.reduce((a, r) => a + r.n, 0))}
            </div>
          )}
        </div>

        <div style={{ flex: "1 1 340px", minWidth: 0 }}>
          <Eyebrow>{t("queueByKind")}</Eyebrow>
          <DataTable<{ kind: string }>
            tableId="jobs-queue-by-kind"
            data={kindNames.map(kind => ({ kind }))}
            getRowId={(r) => r.kind}
            searchable={false}
            paginate={false}
            compact
            columns={[
              { id: "kind", header: t("colKind"), accessorKey: "kind",
                cell: ({ row }) => <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.ink3 }}>{row.original.kind}</span> },
              { id: "running", header: t("runningCap"), accessorFn: (r) => runningByKind[r.kind] ?? 0, cell: ({ row }) => {
                const cap = kinds.find(x => x.kind === row.original.kind)?.concurrency;
                const run = runningByKind[row.original.kind] ?? 0;
                return <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: cap != null && run >= cap ? K.amber : K.body }}>{run}/{cap ?? "?"}</span>;
              } },
              { id: "queued", header: t("queuedReady"), accessorFn: (r) => queuedByKind[r.kind]?.n ?? 0, cell: ({ row }) => {
                const q = queuedByKind[row.original.kind];
                return <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{q ? `${q.n} (${q.ready})` : "0"}</span>;
              } },
              { id: "oldest", header: t("oldestQueued"), accessorFn: (r) => queuedByKind[r.kind]?.oldest_created_at ?? "", cell: ({ row }) => {
                const q = queuedByKind[row.original.kind];
                return <span style={{ fontSize: TYPE.caption, color: K.muted }}>{q?.oldest_created_at ? ago(q.oldest_created_at, now, (d) => t("ago", d)) : "—"}</span>;
              } },
            ]}
          />
        </div>
      </div>
    </Section>
  );
}
