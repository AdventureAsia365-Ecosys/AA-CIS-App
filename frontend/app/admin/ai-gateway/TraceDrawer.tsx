"use client";
// app/admin/ai-gateway/TraceDrawer.tsx — AA-804 (UI parts 1 and 3): the Trace drawer of AI providers.
//
// Every logged paid call of one job, or of one tour, in time order, from GET /api/admin/ai-gateway/trace?job_id= or
// ?tour_id= (backend api/services/ai_gateway.py trace_job / trace_tour): the LLM call log, the Jev decision log, the
// DataForSEO call log and the geocoder log. Opened by the page's `?trace=job:<id>` / `?trace=tour:<id>` link (the
// Jobs drawer's and the tour panel's "Open trace", the decisions log, a Calls row). Shown as a kit TraceTimeline
// (default) or a table, with a kit LatencyStrip of the calls. Since ledger v2 a refused attempt is a $0 row with its
// class; older rows have no outcome or latency, which the drawer says. An account is named through lib/awsAccounts
// accountName (an AWS account ID or the vendor API's name), never by its key.
// C4 (live finding F2): the table fits the drawer at 1440 (stage and what share a column, tokens sit under the cost,
// compact cells, a wider drawer) and neither the table nor the timeline has its own height cap: the drawer scrolls.

import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import {
  formatUsd, ApiError, Badge, DataTable, DateText, Drawer, Eyebrow, K, LatencyStrip, SegmentedControl, StatusBadge,
  TraceTimeline, apiGet, mono, serif, useT, type ColumnDef, type TimelineEvent, SPACE, TYPE,
} from "../../_kit";
import {
  TRACE_SOURCES, callTone, callsHref, tracePath, traceHref, type TraceEvent, type TraceResp, type TraceTarget,
} from "@/lib/aiGateway";
import { accountName } from "@/lib/awsAccounts";
import { useAccountText, useAwsAccounts } from "../_components/useAwsAccounts";
import { M, OUTCOME, SOURCE } from "./messages";
import { useErrorClassText } from "./useErrorClassText";

type Row = TraceEvent & { _i: number };

const small = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.45 } as const;

function Line({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ display: "flex", gap: SPACE.sm, fontSize: TYPE.small, padding: `${SPACE["2xs"]} 0`, flexWrap: "wrap" }}>
      <span style={{ color: K.muted, minWidth: 110 }}>{label}</span>
      <span style={{ color: K.body, minWidth: 0, overflowWrap: "anywhere" }}>{children}</span>
    </div>
  );
}

export default function TraceDrawer({ target, onClose }: { target: TraceTarget; onClose: () => void }) {
  const t = useT(M);
  const tsrc = useT(SOURCE);
  const tout = useT(OUTCOME);
  const errorText = useErrorClassText();
  const dir = useAwsAccounts();
  const accountText = useAccountText();
  const [view, setView] = useState<"timeline" | "table">("timeline");
  const q = useQuery({
    queryKey: ["ai-gateway", "trace", target.kind, target.id],
    queryFn: () => apiGet<TraceResp>(tracePath(target), { admin: true }),
    retry: false,
  });
  const data = q.data;
  const rows = useMemo<Row[]>(() => (data?.events ?? []).map((e, i) => ({ ...e, _i: i })), [data]);
  const timeline = useMemo<TimelineEvent[]>(() => rows.map((e) => {
    const outcomeText = (o: string | null) =>
      o != null && o in OUTCOME.en ? tout(o as keyof typeof OUTCOME.en) : (o ?? "—");
    const who = [e.model ?? e.provider, e.account ? accountName(e.account, dir, accountText) || null : null]
      .filter(Boolean).join(" · ");
    const err = typeof e.detail?.error === "string" ? e.detail.error : null;
    return {
      id: String(e._i), at: e.at, label: tsrc(e.source), tone: callTone(e.outcome),
      title: <><span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{e.stage ?? e.what ?? "—"}</span>
        {" "}<span style={{ color: K.muted }}>{outcomeText(e.outcome)}</span></>,
      detail: [who, errorText(e.error_class), err?.slice(0, 120)].filter(Boolean).join(" · ") || null,
      amount: formatUsd(e.cost_usd, { form: "unit" }), durationMs: e.latency_ms,
    };
  }), [rows, dir, accountText, tsrc, tout, errorText]);

  const columns = useMemo<ColumnDef<Row, unknown>[]>(() => [
    { id: "at", header: t("colWhen"), accessorKey: "at",
      cell: ({ row }) => <span style={{ whiteSpace: "nowrap" }}><DateText value={row.original.at} withTime /></span> },
    { id: "source", header: t("colSource"), accessorKey: "source",
      cell: ({ row }) => <Badge dot={false}>{tsrc(row.original.source)}</Badge> },
    { id: "stage", header: t("colStageWhat"), accessorFn: (r) => r.stage ?? r.what ?? "",
      cell: ({ row: { original: e } }) => (
        <span style={{ display: "grid", gap: SPACE["2xs"], fontFamily: mono, fontSize: TYPE.caption, overflowWrap: "anywhere" }}>
          <span>{e.stage ?? "—"}</span>
          {e.what && e.what !== e.stage && <span style={{ color: K.muted }}>{e.what}</span>}
        </span>
      ) },
    { id: "model", header: t("colModel"), accessorFn: (r) => r.model ?? r.provider ?? "",
      cell: ({ row: { original: e } }) => (
        <span style={{ display: "grid", gap: SPACE["2xs"], fontFamily: mono, fontSize: TYPE.caption, overflowWrap: "anywhere" }}>
          <span>{e.model ?? e.provider ?? "—"}</span>
          {e.account && <span style={{ color: K.muted }}>{accountName(e.account, dir, accountText)}</span>}
        </span>
      ) },
    { id: "outcome", header: t("colOutcome"), accessorFn: (r) => r.outcome ?? "",
      cell: ({ row: { original: e } }) => {
        const known = e.outcome != null && e.outcome in OUTCOME.en;
        const err = typeof e.detail?.error === "string" ? e.detail.error : null;
        return (
          <span style={{ display: "grid", gap: SPACE["2xs"], justifyItems: "start" }}>
            <Badge tone={callTone(e.outcome)} dot={false}>
              {known ? tout(e.outcome as keyof typeof OUTCOME.en) : (e.outcome ?? "—")}
            </Badge>
            {err && <span style={{ ...small, color: K.danger }} title={err}>{err.slice(0, 80)}</span>}
          </span>
        );
      } },
    { id: "cost", header: t("colCostTokens"), accessorFn: (r) => r.cost_usd ?? 0, meta: { align: "right" },
      cell: ({ row: { original: e } }) => (
        <span style={{ display: "grid", gap: SPACE["2xs"], justifyItems: "end", fontFamily: mono, whiteSpace: "nowrap" }}>
          <span>{formatUsd(e.cost_usd, { form: "unit" })}</span>
          {(e.tokens_in != null || e.tokens_out != null) && (
            <span style={{ ...small, fontFamily: mono }} title={t("colTokens")}>
              {e.tokens_in ?? 0} / {e.tokens_out ?? 0}</span>
          )}
        </span>
      ) },
    { id: "latency", header: t("colLatency"), accessorFn: (r) => r.latency_ms ?? -1, meta: { align: "right" },
      cell: ({ row }) => <span style={{ fontFamily: mono, whiteSpace: "nowrap" }}>
        {row.original.latency_ms == null ? "—" : `${row.original.latency_ms} ms`}</span> },
  ], [t, tsrc, tout, dir, accountText]);

  const notFound = q.error instanceof ApiError && q.error.status === 404;
  const job = data?.job ?? null;
  const tour = data?.tour ?? null;
  const subtitle = job ? job.kind : tour ? t("traceTour") : "";
  const header = (
    <span style={{ display: "flex", alignItems: "center", gap: SPACE.sm, minWidth: 0, maxWidth: "100%" }}>
      <span style={{ fontFamily: serif, fontSize: TYPE.h3, fontWeight: 500, color: K.ink, minWidth: 0, overflow: "hidden",
        textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={subtitle}>
        {t("traceTitle")}{subtitle ? ` · ${subtitle}` : ""}
      </span>
      {job && <span style={{ flexShrink: 0, display: "inline-flex" }}><StatusBadge status={job.status} /></span>}
    </span>
  );

  return (
    <Drawer open onClose={onClose} title={header} width={1000}>
      <div data-testid="ai-gateway-trace">
        {q.isLoading && <div style={small}>{t("traceLoading")}</div>}
        {q.error && (
          <div role="alert" style={{ fontSize: TYPE.small, color: K.danger }}>
            {notFound ? (target.kind === "tour" ? t("traceNotFoundTour") : t("traceNotFound"))
              : t("traceLoadError", (q.error as Error).message)}
          </div>
        )}
        {data && (
          <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.md }}
            data-testid="ai-gateway-trace-ready">
            <div>
              {job && (
                <Line label={t("traceJob")}>
                  <span style={{ fontFamily: mono }}>{job.id}</span>{" · "}
                  <a href={`/admin/jobs?job=${encodeURIComponent(job.id)}`} style={{ color: K.accentDeep }}>
                    {t("traceOpenJob")}</a>
                  {" · "}
                  <a href={callsHref({ job_id: job.id })} style={{ color: K.accentDeep }}>{t("tabCalls")}</a>
                </Line>
              )}
              {job && data.window && (
                <Line label={t("traceWindow")}>
                  <DateText value={data.window.from} withTime /> → <DateText value={job.finished_at} withTime />
                </Line>
              )}
              {tour && (
                <Line label={t("traceTour")}>
                  <span style={{ fontFamily: mono }}>{tour.id}</span>{" · "}{t("traceTourJobs", tour.jobs_total)}
                </Line>
              )}
              {tour && tour.jobs.length > 0 && (
                <Line label={t("traceJob")}>
                  <span style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
                    {tour.jobs.slice(0, 12).map((j) => (
                      <a key={j.id} href={traceHref(j.id)} style={{ color: K.accentDeep, fontFamily: mono, fontSize: TYPE.caption }}
                        title={j.id}>{j.kind}</a>
                    ))}
                  </span>
                </Line>
              )}
              <Line label={t("colCost")}>
                <strong style={{ color: K.ink }}>{t("traceTotals", data.totals.events, formatUsd(data.totals.cost_usd))}</strong>
              </Line>
            </div>
            <div>
              <Eyebrow>{t("traceSources")}</Eyebrow>
              <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
                {TRACE_SOURCES.map((s) => {
                  const v = data.sources[s];
                  return (
                    <Badge key={s} tone={v.error ? "danger" : v.events ? "info" : "neutral"} dot={false}>
                      {tsrc(s)}: {v.read ? t("traceSourceLine", v.events, formatUsd(v.cost_usd)) : t("traceNotReadSource")}
                    </Badge>
                  );
                })}
              </div>
              {TRACE_SOURCES.filter((s) => data.sources[s].error).map((s) => (
                <div key={s} style={{ ...small, color: K.danger, marginTop: SPACE.xs }}>{data.sources[s].error}</div>
              ))}
            </div>
            <div style={{ display: "grid", gap: SPACE.xs }}>
              {data.notes.includes("job_not_started") && <div style={small}>{t("noteNotStarted")}</div>}
              {data.notes.includes("truncated") && <div style={small}>{t("noteTruncated", data.limit_per_source)}</div>}
              {data.notes.includes("rows_before_ledger_v2") && <div style={small}>{t("noteBeforeV2")}</div>}
              {data.notes.includes("jobs_truncated") && tour && (
                <div style={small}>{t("noteJobsTruncated", tour.jobs.length)}</div>
              )}
              {data.notes.includes("jobs_unreadable") && <div style={small}>{t("noteJobsUnreadable")}</div>}
            </div>
            {rows.length > 0 && (
              <div>
                <Eyebrow>{t("traceLatency")}</Eyebrow>
                <LatencyStrip testId="ai-gateway-trace-latency"
                  points={rows.map((e) => ({ ms: e.latency_ms, tone: callTone(e.outcome) === "danger" ? "danger"
                    : "info" }))} />
              </div>
            )}
            <SegmentedControl label={t("traceView")} size="sm" value={view} onChange={setView}
              testId="ai-gateway-trace-view"
              options={[{ value: "timeline", label: t("traceViewTimeline") },
                { value: "table", label: t("traceViewTable") }]} />
            {view === "timeline" ? (
              <TraceTimeline events={timeline} testId="ai-gateway-trace-timeline"
                emptyText={target.kind === "tour" ? t("traceEmptyTour") : t("traceEmpty")} />
            ) : (
              <DataTable<Row>
                tableId="ai-gateway-trace-events" data={rows} columns={columns} getRowId={(r) => String(r._i)}
                searchable={false} paginate={false} compact stickyHeader={false} tableMinWidth={900}
                emptyTitle={target.kind === "tour" ? t("traceEmptyTour") : t("traceEmpty")}
              />
            )}
          </div>
        )}
      </div>
    </Drawer>
  );
}
