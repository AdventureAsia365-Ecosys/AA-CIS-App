"use client";
// app/admin/jobs/page.tsx — AA-721 Jobs page on the UI kit + react-query, AA-755 server
// pagination/sort/filters + tabs.
//
// What it shows: the durable job queue (shared.job, AA-650) — what is queued/running, what finished,
// what it cost — in three tabs: "Jobs" (a server-paged/sorted/filtered table), "Queue & workers"
// (the worker panel for the separate aa-cis-dev-worker ECS service + the queue-by-kind view) and
// "Job kinds" (the registered-kind table). API: /admin/job-runner/* (NOT /admin/jobs, the older
// AA-223 run-tour poll). Built on the kit DataTable / StatusBadge / Drawer / PageHeader / Tabs and
// react-query (useQuery + refetchInterval for the poll on the CURRENT page only, useMutation
// for cancel/retry) — no setInterval, no hand-rolled fetch loop.
//
// Polling budget (S241, Vercel Fluid CPU — the S240 audit put this page at ~25 % of CIS function
// invocations): the poll runs every 30 s and ONLY while the last response shows queued/running work
// (`hasActiveWork`); an idle queue is fetched once, then again on window focus, a filter/page change,
// the Refresh button or after cancel/retry. Hidden tabs never poll (refetchIntervalInBackground
// false). The list asks for `fields=summary` (no payload/result blobs — the drawer reads them from
// /jobs/{id}); an older API ignores the param and still works. Default page size 25.
//
// URL state (AA-755): tab, kind, status, created_by, since, until, q, sort, dir, page, page_size are
// all kept in the URL via history.replaceState (same approach as the older deep links), so a view is
// shareable and survives a refresh. A link that arrives while the page is open changes the view too, and
// `?job=<id>&act=retry` asks "Retry?" (AA-1293, useJobsUrl.ts).
//
// Server contract: the list endpoint takes page/page_size/sort/sort_dir + since/until/created_by/q
// and returns a `total`/`pagination` block that counts ALL filter-matching rows. An older Dev API
// (e.g. the Vercel preview before the backend ships) returns no `total` and ignores the new params —
// the page still renders then: it falls back to `jobs.length` as the total, keeps the server default
// order, applies the search client-side, and the column sort is silently not applied
// (supportsServer=false). The smoke stays green on the preview.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { Suspense, useMemo, useRef, useState } from "react";
import {
  K, LoadingScreen, mono,
  Button,
  PageHeader,
  StatusBadge,
  Tabs,
  ToastProvider,
  apiGet,
  apiSend,
  useToast, PageFrame, formatUsd, useT, useLang,
  ChipButton, useConfirm, type Translator, SPACE, TYPE,
} from "../../_kit";
import { fmtCount } from "@/lib/numberFormat";
import { JOBS } from "./messages";
import JobDrawer from "./JobDrawer";
import JobsTable from "./JobsTable";
import QueuePanel from "./QueuePanel";
import JobKinds from "./JobKinds";
import { useJobsUrl } from "./useJobsUrl";
import {
  STATUSES, fmtSeconds, jevBlock, stepProgress,
  type Count, type Job, type JobAction, type Kind, type WorkerHealthResp,
} from "./jobsShared";

const REFRESH_MS = 30_000;
// 25 is the default; 100/200 stay so an old `?page_size=100` deep link keeps working.
const PAGE_SIZES = [25, 50, 100, 200];
const DEFAULT_PAGE_SIZE = 25;
type TabKey = "jobs" | "queue" | "kinds";

interface Pagination { page: number; page_size: number; total: number; pages: number }
interface JobsResp { jobs: Job[]; total?: number; pagination?: Pagination }
interface SummaryResp { counts: Count[]; kinds: Kind[]; max_releases?: number }

/** Statuses that mean the queue still has work in flight — the only time the page polls. */
const ACTIVE_STATUSES = new Set(["queued", "running"]);

/** True when any of the three responses shows queued/running work: the 30-day summary counts, the
 * current page rows, or the worker panel's live (not time-bound) queue/running view. */
function hasActiveWork(d: { jobs: Job[]; counts: Count[]; workers: WorkerHealthResp | null } | undefined): boolean {
  if (!d) return false;
  if (d.counts.some(c => ACTIVE_STATUSES.has(c.status) && c.n > 0)) return true;
  if (d.jobs.some(j => ACTIVE_STATUSES.has(j.status))) return true;
  const w = d.workers;
  return !!w && ((w.running ?? []).some(r => r.n > 0) || (w.queued ?? []).some(q => q.n > 0));
}

/** First sample seen per (job, step): the ETA is (total - done) / observed rate since then. */
type Sample = { step: string; done: number; t: number };

// ── URL-synced view state ───────────────────────────────────────────────────────────────────────
// All of it lives in one object so a single `update()` can merge, reset the page on a filter change
// and write the URL in one place (no per-field setter, no effect that calls setState).
interface View {
  tab: TabKey;
  kind: string;
  status: string;
  createdBy: string;
  since: string;      // ISO date (yyyy-mm-dd) or "" — fed straight to the API `since`
  until: string;      // ISO date — API `until`
  q: string;
  tourId: string;
  sort: string;
  dir: "asc" | "desc";
  page: number;       // 0-based
  pageSize: number;
  job: string | null; // open drawer
}

const EMPTY_VIEW: View = {
  tab: "jobs", kind: "", status: "", createdBy: "", since: "", until: "", q: "", tourId: "",
  sort: "created_at", dir: "desc", page: 0, pageSize: DEFAULT_PAGE_SIZE, job: null,
};

/** Read the view once from the URL as lazy initial state (not in an effect — the React Compiler
 * forbids setState in effects; AGENTS.md / AA-739 pattern). Null-safe for SSR. */
function readView(): View {
  if (typeof window === "undefined") return { ...EMPTY_VIEW };
  const p = new URLSearchParams(window.location.search);
  const tabRaw = p.get("tab");
  const tab: TabKey = tabRaw === "queue" || tabRaw === "kinds" ? tabRaw : "jobs";
  const dir = p.get("dir") === "asc" ? "asc" : "desc";
  const ps = Number(p.get("page_size"));
  const page = Math.max(0, (Number(p.get("page")) || 1) - 1);
  return {
    tab,
    kind: p.get("kind") ?? "",
    status: p.get("status") ?? "",
    createdBy: p.get("created_by") ?? "",
    since: p.get("since") ?? "",
    until: p.get("until") ?? "",
    q: p.get("q") ?? "",
    tourId: p.get("tour_id") ?? "",
    sort: p.get("sort") ?? "created_at",
    dir,
    page: Number.isFinite(page) ? page : 0,
    pageSize: PAGE_SIZES.includes(ps) ? ps : DEFAULT_PAGE_SIZE,
    job: p.get("job"),
  };
}

/** The view of the address as it is now; the same object when nothing changed. In an updater, so it runs after the
 *  changes queued before it, which write the address themselves. */
function viewOfUrl(prev: View): View {
  const next = readView();
  return JSON.stringify(next) === JSON.stringify(prev) ? prev : next;
}

/** Write only the non-default fields to the URL (replaceState — no history spam, matches the old
 * deep-link behaviour). `tour_id` and `job` keep their original param names. */
function writeView(v: View) {
  if (typeof window === "undefined") return;
  const p = new URLSearchParams();
  if (v.tab !== "jobs") p.set("tab", v.tab);
  if (v.kind) p.set("kind", v.kind);
  if (v.status) p.set("status", v.status);
  if (v.createdBy) p.set("created_by", v.createdBy);
  if (v.since) p.set("since", v.since);
  if (v.until) p.set("until", v.until);
  if (v.q) p.set("q", v.q);
  if (v.tourId) p.set("tour_id", v.tourId);
  if (v.sort !== "created_at") p.set("sort", v.sort);
  if (v.dir !== "desc") p.set("dir", v.dir);
  if (v.page > 0) p.set("page", String(v.page + 1));
  if (v.pageSize !== DEFAULT_PAGE_SIZE) p.set("page_size", String(v.pageSize));
  if (v.job) p.set("job", v.job);
  const qs = p.toString();
  window.history.replaceState(null, "", qs ? `?${qs}` : window.location.pathname);
}

// Which fields are filters — changing any of them resets the page to 0.
const FILTER_KEYS: (keyof View)[] = ["kind", "status", "createdBy", "since", "until", "q", "tourId"];

/** AA-1217 — the kit confirm of a job action (was the browser's confirm()). AA-1083: releasing a recompute held above
 *  its Jev cap names the estimate the staff member approves. */
const JOB_CONFIRM = {
  cancel: { consequence: "cancelConsequence", label: "cancel" },
  retry: { consequence: "retryConsequence", label: "retry" },
  "release-jev-cap": { consequence: "releaseConsequence", label: "release" },
} as const;

function jobConfirm(t: Translator<typeof JOBS.en>, jb: Job, action: JobAction) {
  const id = jb.id.slice(0, 8);
  const estimate = jevBlock(jb)?.estimate?.usd;
  const title = action === "release-jev-cap"
    ? t("confirmRelease", id, formatUsd(estimate))
    : t(action === "cancel" ? "confirmCancel" : "confirmRetry", jb.kind, id);
  const c = JOB_CONFIRM[action];
  return { title, consequence: t(c.consequence), confirmLabel: t(c.label), destructive: action === "cancel",
    cancelLabel: action === "cancel" ? t("keepJob") : undefined };
}

function JobsPageInner() {
  const t = useT(JOBS);
  const lang = useLang();
  const toast = useToast();
  const { confirm, confirmDialog } = useConfirm();   // AA-1217: the kit ConfirmModal, not the browser's confirm()
  const qc = useQueryClient();

  const [view, setView] = useState<View>(() => readView());

  /** Merge a patch into the view, reset the page when a filter changed, and sync the URL. */
  const update = (patch: Partial<View>) => {
    setView((prev) => {
      const touchesFilter = FILTER_KEYS.some((k) => k in patch && patch[k] !== prev[k]);
      const next: View = { ...prev, ...patch };
      if (touchesFilter && !("page" in patch)) next.page = 0;
      writeView(next);
      return next;
    });
  };

  const { tab, kind, status, createdBy, since, until, q, tourId, sort, dir, page, pageSize, job: open } = view;

  // First sample per (job, step) for the ETA rate. Tracked in the queryFn (which runs outside
  // render, so a ref is safe there) and the resulting ETA map is returned as part of the query
  // data — the render path never touches the ref (React Compiler: no refs/impure calls in render).
  const samples = useRef<Map<string, Sample>>(new Map());

  // ── Query: jobs (current page) + summary + workers, polled together every 30 s while there is
  // queued/running work (see the header). The query key carries every server-side filter + sort +
  // page so any change re-fetches; the poll stays on the CURRENT page + filters only.
  const qs = new URLSearchParams({
    page: String(page + 1), page_size: String(pageSize), sort, sort_dir: dir, fields: "summary",
  });
  if (kind) qs.set("kind", kind);
  if (status) qs.set("status", status);
  if (createdBy) qs.set("created_by", createdBy);
  if (since) qs.set("since", since);
  if (until) qs.set("until", until);
  if (q) qs.set("q", q);
  if (tourId) qs.set("tour_id", tourId);

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ["jobs", kind, status, createdBy, since, until, q, tourId, page, pageSize, sort, dir],
    queryFn: async () => {
      const [j, s, w] = await Promise.all([
        apiGet<JobsResp>(`/api/admin/job-runner/jobs?${qs}`, { admin: true }),
        apiGet<SummaryResp>(`/api/admin/job-runner/summary`, { admin: true }),
        // The worker panel is optional: an older API (before AA-687) has no /workers.
        apiGet<WorkerHealthResp>(`/api/admin/job-runner/workers`, { admin: true }).catch(() => null),
      ]);
      const jobs = j.jobs ?? [];
      // AA-755 fallback: an older API returns no `total` — use the page length and mark the page as
      // not server-driven (no server sort, no multi-page pager, search runs client-side).
      const supportsServer = typeof j.total === "number";
      const total = supportsServer ? (j.total as number) : jobs.length;
      const t = Date.now();
      // Update the first-seen sample per (job, step) and compute the ETA for each running job.
      const etas: Record<string, string | null> = {};
      for (const jb of jobs) {
        const p = stepProgress(jb);
        const prev = samples.current.get(jb.id);
        if (p && (!prev || prev.step !== p.step || p.done < prev.done)) {
          samples.current.set(jb.id, { step: p.step, done: p.done, t });
        }
        const first = samples.current.get(jb.id);
        if (!p || !first || first.step !== p.step || p.done <= first.done) {
          etas[jb.id] = null;
        } else {
          const rate = (p.done - first.done) / ((t - first.t) / 1000);
          etas[jb.id] = rate > 0 ? fmtSeconds((p.total - p.done) / rate) : null;
        }
      }
      return {
        jobs, etas, now: t, total, supportsServer,
        counts: s.counts ?? [], kinds: s.kinds ?? [],
        maxReleases: typeof s.max_releases === "number" ? s.max_releases : 3,
        workers: w as WorkerHealthResp | null,
      };
    },
    placeholderData: (prev) => prev,
    // Keep polling while there is no data yet (first load failed — e.g. a transient 502 or a slow
    // verify-admin 401): the queue state is unknown, so retry on the interval like JobDrawer does.
    refetchInterval: (query) =>
      query.state.data === undefined || hasActiveWork(query.state.data) ? REFRESH_MS : false,
    refetchIntervalInBackground: false,
    // Idle queue = no poll, so every mount (incl. client-side navigation back within the global
    // 30 s staleTime) and every return to the tab fetches once, to pick up work enqueued elsewhere.
    staleTime: 0,
    refetchOnMount: "always",
    refetchOnWindowFocus: true,
  });
  const polling = data === undefined || hasActiveWork(data);

  const jobs = useMemo(() => data?.jobs ?? [], [data]);
  const counts = data?.counts ?? [];
  const kinds = useMemo(() => data?.kinds ?? [], [data]);
  const maxReleases = data?.maxReleases ?? 3;
  const health = data?.workers ?? null;
  const etas = useMemo(() => data?.etas ?? {}, [data]);
  const now = data?.now ?? 0;
  const total = data?.total ?? jobs.length;
  const supportsServer = data?.supportsServer ?? false;

  // ── cancel / retry via useMutation ──
  const actM = useMutation({
    mutationFn: ({ job, action }: { job: Job; action: JobAction }) =>
      apiSend(`/api/admin/job-runner/jobs/${job.id}/${action}`, { method: "POST", admin: true }),
    onSuccess: (_r, { action }) => {
      toast.success(action === "cancel" ? t("cancelRequested") : action === "release-jev-cap" ? t("releasedToast") : t("requeued"));
      qc.invalidateQueries({ queryKey: ["jobs"] });
      qc.invalidateQueries({ queryKey: ["job", open] });
    },
    onError: (e, { action }) =>
      toast.error(t(action === "cancel" ? "cancelFailed" : action === "release-jev-cap" ? "releaseFailed" : "retryFailed",
        e instanceof Error ? e.message : String(e))),
  });

  const act = async (jb: Job, action: JobAction) => {
    if (await confirm(jobConfirm(t, jb, action))) actM.mutate({ job: jb, action });
  };
  useJobsUrl({ onUrl: () => setView(viewOfUrl), retry: (jb) => void act(jb, "retry") });
  const busyId = actM.isPending ? (actM.variables?.job.id ?? null) : null;

  const expected = (k: string) => kinds.find(x => x.kind === k)?.expected_seconds;

  // Status filter chips (counts across the 30-day summary, respecting the kind filter).
  const byStatus = STATUSES.map(s => ({
    status: s,
    n: counts.filter(c => c.status === s && (!kind || c.kind === kind)).reduce((a, c) => a + c.n, 0),
  }));
  const cost30d = counts.filter(c => !kind || c.kind === kind).reduce((a, c) => a + c.cost_usd, 0);
  // Distinct created_by values on the current page, for the "Created by" picker (free text also ok).
  const createdByOptions = useMemo(
    () => Array.from(new Set(jobs.map(j => j.created_by).filter((x): x is string => !!x))).sort(),
    [jobs],
  );

  // First load only: show the full-page spinner. Later refetches keep the UI visible.
  if (isLoading && !data) return <PageFrame><LoadingScreen message={t("loading")} /></PageFrame>;

  return (
    <PageFrame>
      {confirmDialog}
      <PageHeader
        title={t("title")}
        description={t("description",
          !data
            ? t("pollRetrying")
            : polling
              ? t("pollActive")
              : t("pollIdle"),
        )}
        actions={
          <>
            {tourId && (
              <ChipButton size="sm" selected onClick={() => update({ tourId: "" })} title={t("clearTour")}
                style={{ fontFamily: mono }}>
                {t("tourChip", tourId.slice(0, 8))}
              </ChipButton>
            )}
            <Button size="sm" onClick={() => refetch()}>
              <RefreshCw size={12} style={{ marginRight: SPACE.xs, animation: isFetching ? "spin .8s linear infinite" : undefined }} />{t("refresh")}
            </Button>
          </>
        }
      />
      <style>{`@keyframes spin{to{transform:rotate(360deg)}}`}</style>

      {isError && (
        <div style={{ marginBottom: SPACE.md, padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: 8, background: K.dangerSoft, color: K.danger, border: `1px solid ${K.dangerBorder}`, fontSize: TYPE.small }}>
          {t("loadError", error instanceof Error ? error.message : String(error))}
        </div>
      )}

      <div style={{ display: "flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap", marginBottom: SPACE.lg }}>
        <Tabs
          tabs={[
            { key: "jobs", label: t("tabJobs") },
            { key: "queue", label: t("tabQueue") },
            { key: "kinds", label: t("tabKinds") },
          ]}
          active={tab}
          onChange={(k) => update({ tab: k as TabKey })}
        />
        <div style={{ marginLeft: "auto", fontSize: TYPE.caption, color: K.muted, alignSelf: "center" }}>
          {t("cost30d")} <span style={{ fontFamily: mono, color: K.ink }}>{formatUsd(cost30d, { lang })}</span>
        </div>
      </div>

      {tab === "jobs" && (
        <>
          {/* Status filter chips — clicking sets the status filter, clicking the active one clears it. */}
          {/* AA-1127 C3: the chips count the last 30 days (the API's summary window); the table below has no time
              limit, so the window is named here. */}
          <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center", marginBottom: SPACE.lg }}
            data-testid="jobs-status-chips">
            <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("statusWindow")}</span>
            {byStatus.map(s => (
              <ChipButton key={s.status} selected={status === s.status}
                onClick={() => update({ status: status === s.status ? "" : s.status })}
                style={{ borderRadius: 8, padding: `${SPACE.sm} ${SPACE.md}`, gap: SPACE.sm }}>
                <StatusBadge status={s.status} />
                <span style={{ fontFamily: mono, fontSize: TYPE.small, color: K.ink }}>{fmtCount(s.n, lang)}</span>
              </ChipButton>
            ))}
          </div>

          <JobsTable
            jobs={jobs}
            kinds={kinds}
            etas={etas}
            now={now}
            maxReleases={maxReleases}
            busyId={busyId}
            page={page}
            pageSize={pageSize}
            pageSizeOptions={PAGE_SIZES}
            total={total}
            supportsServer={supportsServer}
            onPageChange={(pi, ps) => update(ps !== pageSize ? { pageSize: ps, page: 0 } : { page: pi })}
            sort={sort}
            sortDir={dir}
            onSortChange={(s, d) => update({ sort: s, dir: d, page: 0 })}
            kind={kind}
            status={status}
            createdBy={createdBy}
            createdByOptions={createdByOptions}
            since={since}
            until={until}
            q={q}
            onKindChange={(v) => update({ kind: v })}
            onStatusChange={(v) => update({ status: v })}
            onCreatedByChange={(v) => update({ createdBy: v })}
            onSinceChange={(v) => update({ since: v })}
            onUntilChange={(v) => update({ until: v })}
            onQChange={(v) => update({ q: v })}
            onRowClick={(id) => update({ job: id })}
            onAct={act}
            loading={isLoading && !data}
            error={isError ? (error instanceof Error ? error.message : t("loadErrorShort")) : null}
            onRetry={() => refetch()}
          />
        </>
      )}

      {tab === "queue" && (
        <QueuePanel health={health} kinds={kinds} now={now} />
      )}

      {tab === "kinds" && (
        <JobKinds kinds={kinds} counts={counts} onPick={(k, s) => update({ kind: k, status: s, tab: "jobs" })} />
      )}

      {open && (
        <JobDrawer
          jobId={open}
          refetchMs={REFRESH_MS}
          expectedOf={expected}
          workerAlive={health ? health.workers.some((w) => w.alive) : null}
          maxReleases={maxReleases}
          eta={etas[open] ?? null}
          onClose={() => update({ job: null })}
          onAct={act}
          busy={busyId === open}
        />
      )}
    </PageFrame>
  );
}

export default function JobsPage() {
  return (
    <ToastProvider>
      {/* useSearchParams (useJobsUrl) needs a boundary. */}
      <Suspense fallback={null}><JobsPageInner /></Suspense>
    </ToastProvider>
  );
}
