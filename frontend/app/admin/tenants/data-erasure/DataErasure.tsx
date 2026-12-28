"use client";
// app/admin/tenants/data-erasure/DataErasure.tsx — AA-839: Platform › Jobs › Data erasure.
//
// The operator side of the data_erasure job kind (runbook AA-Ecosys docs/legal/dsar-erasure-runbook.md, sections 2-5):
//   1. Settings: apply on/off here, tenant retention window, DRY RUN max age, registered tables (GET /erasure).
//   2. Subject + DRY RUN: an offboarded tenant, or a traveller by the sha256 of the address (hashed in the browser).
//      The page polls the job and shows the plan: rows per table and action, blockers, unregistered tables, S3 and
//      secrets, S3 keys held in rows, the per-app checklist, the fingerprint and the tenant state.
//   3. Apply: only for a succeeded, unblocked DRY RUN with apply on (ApplyPanel.tsx). Then the apply result
//      (verification from a new connection, audit row) and a verification DRY RUN.
//   4. History: the recent data_erasure jobs, so the drill is observable.
//
// API through the BFF (/api/admin/job-runner/*; admin only: lib/rbac.ts PAGE_RULES, API_READ_RULES and
// API_WRITE_RULES, backend tenant.read / tenant.write):
//   GET  /api/admin/job-runner/erasure
//   POST /api/admin/job-runner/erasure/run          DRY RUN (default) or apply
//   GET  /api/admin/job-runner/jobs/{id}            polled every 3 s while queued / running only
//   GET  /api/admin/job-runner/jobs?kind=data_erasure  history, polled every 10 s only while a row is active
//   GET  /api/admin/tenant-names                     the offboarded tenants for the picker (lib/tenants.ts TENANTS_API)
// The selected DRY RUN and apply job ids live in the URL (?job=…&apply=…), so a reload or a deploy between the
// DRY RUN and the apply keeps the page. The traveller hash is kept only in memory (for the verification run).
// AA-1190 (S296 live check): the tab and the jobs are read with useSearchParams (useLinkFilters, lib/erasureView.ts),
// never window.location: on a client-side <Link> click (the My work tile ?tab=offboarding) the page renders before
// the browser URL changes, so a window.location read opened the DRY RUN tab. Needs the Suspense boundary in page.tsx.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, RefreshCw, RotateCcw } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import {
  PageLink, Badge, Button, DataTable, ErrorState, K, PageHeader, StatusBadge, TableSkeleton, Tabs, apiGet, mono,
  useCanWrite, useFormat, useT, type ColumnDef, SPACE, TYPE, Callout, Fact, FactList, Section,
} from "../../../_kit";
import {
  ERASURE_API, ERASURE_KIND, JOBS_API, detailMessage, isTerminal, isVerifyRun, jobHash, jobMode, jobSubject,
  jobTenant, subjectLabel, totalsSentence,
  type ErasureJob, type ErasureSettings, type ErasureWords, type JobsPage, type TenantOption,
} from "@/lib/dataErasure";
import { erasureSearch, erasureTabFromSearch, erasureViewFromSearch, type ErasureView } from "@/lib/erasureView";
import { TENANTS_API, TENANTS_QUERY_KEY, tenantSearchText } from "@/lib/tenants";
import { useLinkFilters } from "../../_components/useLinkFilters";
import { TenantName } from "../../_components/TenantSelect";
import ApplyPanel, { type SendResult } from "./ApplyPanel";
import ErasurePlan from "./ErasurePlan";
import SubjectForm from "./SubjectForm";
import { useErasureWords, NOTICE_GAP, SECTION_GAP } from "./erasureUi";
import { ER } from "./messages";
import { principalLabel, shortActor } from "@/lib/jobPrincipal";
import { TO } from "./offboarding.messages";
import TenantOffboarding from "./TenantOffboarding";

const JOB_POLL_MS = 3_000;
const HISTORY_POLL_MS = 10_000;
const HISTORY_SIZE = 20;

/** Write the page's view into the URL without a navigation (Next syncs useSearchParams with it). */
function writeSearch(qs: string) {
  if (typeof window === "undefined") return;
  window.history.replaceState(null, "", qs ? `?${qs}` : window.location.pathname);
}

/** POST /erasure/run through the BFF. Never throws; a refusal carries the API's own reason. */
async function runErasure(body: Record<string, unknown>, w: ErasureWords, noAnswer: string): Promise<SendResult> {
  let res: Response;
  try {
    res = await fetch(`${ERASURE_API}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    // A rejected fetch does not prove the request never arrived (reset, proxy timeout after the BFF got it).
    return {
      ok: false,
      status: 0,
      message: noAnswer,
    };
  }
  let data: Record<string, unknown> = {};
  try {
    data = (await res.json()) as Record<string, unknown>;
  } catch {
    /* non-JSON body */
  }
  if (res.ok) return { ok: true, data };
  return { ok: false, status: res.status, message: detailMessage(res.status, data.detail, w) };
}

function useJob(id: string | null) {
  return useQuery({
    queryKey: ["erasure-job", id],
    queryFn: () => apiGet<ErasureJob>(`${JOBS_API}/${encodeURIComponent(id!)}`),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data && isTerminal(q.state.data.status) ? false : JOB_POLL_MS),
    refetchIntervalInBackground: false,
  });
}

/** The Apply panel shows under a succeeded erasure DRY RUN while no apply is in view; AA-1215: only to a session that
 *  may change data (canWrite: tenant.write and not a read-only session). */
function applyPanelShown(canWrite: boolean, dryJob: ErasureJob | undefined, applyInView: boolean): boolean {
  return canWrite && !!dryJob && dryJob.kind === ERASURE_KIND && dryJob.status === "succeeded"
    && jobMode(dryJob) === "dry_run" && !applyInView;
}

export default function DataErasure() {
  const t = useT(ER);
  // AA-1215: DRY RUN, apply and the verification run need tenant.write AND a session that may change data.
  const canWrite = useCanWrite("tenant.write");
  const to = useT(TO);
  // AA-1093 L2: the Tenant offboarding tab (the erasure saga across the apps); kept in the URL (?tab=offboarding)
  const search = useSearchParams().toString();
  const [tab, setTab] = useLinkFilters(erasureTabFromSearch);
  const pickTab = (k: string) => {
    const next = k === "offboarding" ? "offboarding" : "subjects";
    setTab(next);
    writeSearch(erasureSearch(search, { tab: next }));
  };
  const w = useErasureWords();
  const { formatDateTime } = useFormat();
  const qc = useQueryClient();
  const [view, setView] = useLinkFilters(erasureViewFromSearch);
  const update = (patch: Partial<ErasureView>) => {
    const next = { ...view, ...patch };
    setView(next);
    writeSearch(erasureSearch(search, next));
  };
  // A coarse clock for the DRY RUN age and the retention window (event handler state, not render-time Date.now()).
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(id);
  }, []);
  // Traveller hash of this page session only (memory), for the verification DRY RUN after an apply.
  const [travellerHash, setTravellerHash] = useState<string | null>(null);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  const settings = useQuery({
    queryKey: ["erasure-settings"],
    queryFn: () => apiGet<ErasureSettings>(ERASURE_API),
    staleTime: 60_000,
  });
  const tenants = useQuery({
    queryKey: TENANTS_QUERY_KEY,  // the shared tenant list (lib/tenants.ts), one cache with every tenant picker
    queryFn: () => apiGet<{ tenants: TenantOption[] }>(TENANTS_API),
    staleTime: 60_000,
  });
  const history = useQuery({
    queryKey: ["erasure-history"],
    queryFn: () => apiGet<JobsPage>(`${JOBS_API}?kind=${ERASURE_KIND}&page_size=${HISTORY_SIZE}`),
    refetchInterval: (q) => ((q.state.data?.jobs ?? []).some((j) => !isTerminal(j.status)) ? HISTORY_POLL_MS : false),
    refetchIntervalInBackground: false,
  });
  const dry = useJob(view.job);
  const applied = useJob(view.apply);

  const tenantById = useMemo(
    () => new Map((tenants.data?.tenants ?? []).map((t) => [t.tenant_id, t])),
    [tenants.data],
  );
  const tenantName = useMemo(() => (id: string | null) => {
    if (!id) return null;
    const t = tenantById.get(id);
    return t ? `${t.name} (${t.slug})` : id;
  }, [tenantById]);

  const refreshHistory = () => qc.invalidateQueries({ queryKey: ["erasure-history"] });

  /** runErasure, plus a history refresh when no answer came back (the request may have been enqueued). */
  const send = async (body: Record<string, unknown>): Promise<SendResult> => {
    const out = await runErasure(body, w, t("noAnswer"));
    if (!out.ok && out.status === 0) void refreshHistory();
    return out;
  };

  const startDryRun = (jobId: string, hash: string | null) => {
    if (hash) setTravellerHash(hash);
    update({ job: jobId, apply: null });
    void refreshHistory();
  };

  const startApply = (jobId: string) => {
    update({ apply: jobId });
    void refreshHistory();
  };

  const applyJob = applied.data;
  const dryJob = dry.data;

  const runVerification = async () => {
    const src = applyJob ?? dryJob;
    if (!src) return;
    setVerifyError(null);
    const subject = jobSubject(src);
    let body: Record<string, unknown>;
    if (subject === "tenant") {
      body = { subject: "tenant", tenant_id: jobTenant(src) };
    } else {
      const hash = travellerHash ?? (dryJob ? jobHash(dryJob) : null);
      if (!hash) {
        setVerifyError(t("hashLeft"));
        return;
      }
      body = { subject: "traveller", email_sha256: hash, verify: true };
    }
    const out = await send(body);
    if (!out.ok) {
      setVerifyError(out.message);
      return;
    }
    update({ job: String(out.data.job_id), apply: null });
    void refreshHistory();
  };

  const openFromHistory = (j: ErasureJob) => {
    if (jobMode(j) === "apply") {
      const src = j.payload?.dry_run_job_id;
      update({ apply: j.id, job: typeof src === "string" ? src : null });
    } else {
      update({ job: j.id, apply: null });
    }
    // PageFrame is the scroll region, not the window: scroll the panel into view in whichever ancestor scrolls.
    document.querySelector('[data-testid="data-erasure-ready"]')?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const s = settings.data;
  const columns = useMemo<ColumnDef<ErasureJob, unknown>[]>(() => [
    {
      accessorKey: "created_at",
      header: t("colStarted"),
      cell: (c) => <span style={{ fontSize: TYPE.small, whiteSpace: "nowrap" }}>{formatDateTime(c.row.original.created_at)}</span>,
    },
    {
      id: "subject",
      accessorFn: (j) => jobSubject(j) ?? "",
      header: t("colSubject"),
      cell: (c) => {
        const j = c.row.original;
        return jobSubject(j) === "tenant"
          ? <TenantName id={jobTenant(j)} style={{ fontSize: TYPE.small }} />
          : <span style={{ fontSize: TYPE.small }}>{t("traveller")}</span>;
      },
    },
    {
      id: "mode",
      accessorFn: (j) => (jobMode(j) === "apply" ? "apply" : isVerifyRun(j) ? "verify" : "dry_run"),
      header: t("colMode"),
      cell: (c) => {
        const j = c.row.original;
        return jobMode(j) === "apply" ? <Badge tone="danger" dot={false}>{t("modeApply")}</Badge>
          : isVerifyRun(j) ? <Badge tone="info" dot={false}>{t("modeVerify")}</Badge>
            : <Badge tone="neutral" dot={false}>DRY RUN</Badge>;
      },
    },
    { accessorKey: "status", header: t("colStatus"), cell: (c) => <StatusBadge status={c.row.original.status} /> },
    {
      id: "totals",
      accessorFn: (j) => totalsSentence(j.result?.totals, w),
      header: t("colRows"),
      cell: (c) => {
        const r = c.row.original.result;
        return (
          <span style={{ fontSize: TYPE.small, color: K.body }}>
            {r ? totalsSentence(r.totals, w) : "—"}
            {r?.blocked ? <> · <Badge tone="danger" dot={false}>{t("blockedWord")}</Badge></> : null}
            {jobMode(c.row.original) === "apply" && r?.verified !== undefined
              ? <> · <Badge tone={r.verified ? "success" : "danger"} dot={false}>{r.verified ? t("verifiedWord") : t("notVerifiedWord")}</Badge></>
              : null}
          </span>
        );
      },
    },
    {
      id: "fingerprint",
      accessorFn: (j) => j.result?.fingerprint ?? "",
      header: t("colFingerprint"),
      cell: (c) => <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{c.row.original.result?.fingerprint?.slice(0, 8) ?? "—"}</span>,
    },
    {
      accessorKey: "created_by",
      header: t("colBy"),
      // A staff id is cut like the Audit log's actor and stays on one line; "overflow-wrap: anywhere" let the table
      // squeeze this column to one character a line.
      cell: (c) => <span style={{ fontSize: TYPE.caption, color: K.muted }} title={c.row.original.created_by ?? undefined}>
        {shortActor(principalLabel(c.row.original.created_by, { kind: c.row.original.kind, scheduler: t("scheduler") }))}</span>,
    },
    {
      id: "open",
      header: "",
      enableSorting: false,
      cell: (c) => (
        <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap" }} onClick={(e) => e.stopPropagation()}>
          <Button size="sm" variant="secondary" onClick={() => openFromHistory(c.row.original)}>{t("open")}</Button>
          <PageLink
            href={`/admin/jobs?job=${encodeURIComponent(c.row.original.id)}`}
            style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.caption, color: K.accentDeep }}
          >
            {t("job")} <ExternalLink size={11} />
          </PageLink>
        </div>
      ),
    },
    // openFromHistory only calls update (stable setState); TenantName follows the shared tenants query itself
    // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [t, w, formatDateTime]);

  if (settings.isLoading) {
    return (
      <div>
        <PageHeader title={t("title")} description={t("descShort")} />
        <TableSkeleton rows={4} cols={4} />
      </div>
    );
  }
  if (settings.error) {
    return (
      <div>
        <PageHeader title={t("title")} />
        <ErrorState message={(settings.error as Error).message} onRetry={() => void settings.refetch()} />
      </div>
    );
  }

  // Hidden as soon as an apply id is in view (not only once the apply job has loaded): a second click on
  // "Apply erasure" while the new job loads would enqueue a second apply (the job refuses it, single-use DRY RUN).
  const isErasureJob = !!dryJob && dryJob.kind === ERASURE_KIND;
  const showApplyPanel = applyPanelShown(canWrite, dryJob, !!view.apply);

  return (
    <div data-testid="data-erasure-ready" style={{ minWidth: 0 }}>
      <PageHeader
        title={t("title")}
        description={
          <>
            {t("descLead")}{" "}
            AA-Ecosys <span style={{ fontFamily: mono }}>docs/legal/dsar-erasure-runbook.md</span>.
          </>
        }
        actions={
          <Button variant="ghost" size="sm" onClick={() => { void settings.refetch(); void refreshHistory(); }}>
            <RefreshCw size={13} /> {t("refresh")}
          </Button>
        }
      />

      <div style={{ marginBottom: SPACE.lg }}>
        <Tabs variant="underline" ariaLabel={t("title")} active={tab} onChange={pickTab} testId="data-erasure-tabs"
          tabs={[{ key: "subjects", label: to("tabSubjects") }, { key: "offboarding", label: to("tabOffboarding") }]} />
      </div>

      <div hidden={tab !== "offboarding"} data-testid="data-erasure-offboarding-pane">
        <TenantOffboarding active={tab === "offboarding"} />
      </div>

      <div hidden={tab !== "subjects"} data-testid="data-erasure-subjects-pane">

      <Section style={SECTION_GAP} title={t("settingsTitle")} testId="erasure-settings">
        <FactList minColumn={160}>
          {[
            {
              label: t("factApply"),
              value: s?.apply_enabled
                ? <Badge tone="danger">{t("applyEnabled")}</Badge>
                : <Badge tone="neutral">{t("applyOff")}</Badge>,
            },
            { label: t("factRetention"), value: t("retentionValue", String(s?.tenant_retention_days ?? "—")) },
            { label: t("factValidFor"), value: t("hours", String(s?.dry_run_max_age_hours ?? "—")) },
            { label: t("factTenantTables"), value: s?.tenant_tables.length ?? "—" },
            { label: t("factTravellerScans"), value: s?.traveller_scans.length ?? "—" },
          ].map((it) => <Fact key={it.label} label={it.label}>{it.value}</Fact>)}
        </FactList>
        {s?.apply_enabled && (
          <div style={{ marginTop: SPACE.md }}>
            <Callout tone="warning" role="alert" style={NOTICE_GAP}>
              {t("applyOnWarning")}
            </Callout>
          </div>
        )}
      </Section>

      <SubjectForm
        canWrite={canWrite}
        tenants={tenants.data?.tenants}
        tenantsError={tenants.error ? (tenants.error as Error).message : null}
        retentionDays={s?.tenant_retention_days}
        now={now}
        send={send}
        onStarted={startDryRun}
      />

      {view.job && (
        dry.error ? (
          <Section style={SECTION_GAP} title="DRY RUN">
            <ErrorState message={(dry.error as Error).message} onRetry={() => void dry.refetch()} />
          </Section>
        ) : dryJob && !isErasureJob ? (
          <Section style={SECTION_GAP} title="DRY RUN" testId="erasure-not-erasure">
            <Callout tone="warning" role="alert" style={NOTICE_GAP}>
              {t("notErasureLead")} <span style={{ fontFamily: mono }}>{dryJob.kind}</span>{t("notErasureTail")}
            </Callout>
          </Section>
        ) : dryJob ? (
          <ErasurePlan job={dryJob} tenantName={tenantName(jobTenant(dryJob))} />
        ) : (
          <Section style={SECTION_GAP} title="DRY RUN"><TableSkeleton rows={3} cols={3} /></Section>
        )
      )}

      {showApplyPanel && dryJob && (
        <ApplyPanel
          key={dryJob.id}
          job={dryJob}
          settings={s}
          now={now}
          history={history.data?.jobs ?? []}
          subjectName={subjectLabel(dryJob, tenantById.get(jobTenant(dryJob) ?? ""), w)}
          send={send}
          onStarted={startApply}
        />
      )}

      {view.apply && (
        applied.error ? (
          <Section style={SECTION_GAP} title={t("sectionApply")}>
            <ErrorState message={(applied.error as Error).message} onRetry={() => void applied.refetch()} />
          </Section>
        ) : applyJob ? (
          <>
            <ErasurePlan job={applyJob} tenantName={tenantName(jobTenant(applyJob))} />
            {isTerminal(applyJob.status) && (
              <Section style={SECTION_GAP} title={t("sectionNext")} testId="erasure-next">
                <p style={{ margin: `0 0 ${SPACE.sm}`, fontSize: TYPE.small, color: K.body, lineHeight: 1.5 }}>
                  {applyJob.status === "succeeded"
                    ? t("nextSucceeded")
                    : t("nextFailed")}
                </p>
                {canWrite && applyJob.status === "succeeded" && (
                  <Button variant="secondary" onClick={runVerification}>
                    <RotateCcw size={13} /> {t("runVerification")}
                  </Button>
                )}
                {verifyError && <div style={{ marginTop: SPACE.sm }}><Callout tone="warning" role="alert" style={NOTICE_GAP}>{verifyError}</Callout></div>}
              </Section>
            )}
          </>
        ) : (
          <Section style={SECTION_GAP} title={t("sectionApply")}><TableSkeleton rows={3} cols={3} /></Section>
        )
      )}

      <Section style={SECTION_GAP} title={t("historyTitle")} testId="erasure-history">
        <DataTable
          tableId="data-erasure-history"
          data={history.data?.jobs ?? []}
          columns={columns}
          getRowId={(j) => j.id}
          searchText={(j) => tenantSearchText(jobTenant(j), tenantById, j.id, j.created_by)}
          loading={history.isLoading}
          error={history.error ? (history.error as Error).message : null}
          onRetry={() => void history.refetch()}
          paginate={false}
          tableMinWidth={860}
          emptyTitle={t("historyEmpty")}
          emptyDescription={t("historyEmptyDesc")}
        />
      </Section>
      </div>
    </div>
  );
}
