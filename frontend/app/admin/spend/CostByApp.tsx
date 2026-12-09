"use client";
// app/admin/spend/CostByApp.tsx (was app/admin/platform/cost/CostByApp.tsx)
// AA-884 (S241 admin console GĐ10) — what each app cost in one UTC month (month to date for the current one), AWS
// and AI together, plus LLM spend by app.
// AA-1039 R6 slice 3 (root ADR 0019 d13): the "Cost per app" page became the By app tab of AI & spend › Spend
// (app/admin/spend/page.tsx); /admin/platform/cost answers 307 to /admin/spend?tab=apps. It renders inside the Spend
// page frame (no PageFrame / PageHeader of its own); `onOpenSpend` switches the page to its AI & data spend tab.
//
// API: GET /api/admin/platform/cost?month=YYYY-MM (backend api/routers/admin_platform_ops.py →
// services/platform_cost.py cost_by_app(), the console's ONE cost module — AA-858's overview card reads the
// same function, so the two pages agree; spend.read = admin; BFF API_READ_RULES "platform").
//   - AWS = acc2 Cost Explorer grouped by the App cost-allocation tag (stored snapshot). Untagged spend is its
//     own row ("Not assigned to an app") with a per-service breakdown. Shared tags are their own rows, never split.
//   - AI = the LLM gateway's estimates by app (quality_signal.app). The part billed on acc2 (Bedrock there) is
//     already inside AWS, so Total = AWS + AI − "AI on the acc2 bill" = AWS + "AI outside the AWS bill".
// S243 — one presentation with the Overview card: backend row labels (platform_cost ROW_LABELS), the same columns
// (lib/costWording), a KPI strip that adds up on screen (AWS + AI estimate − AI already on the bill = Total),
// right-aligned numeric headers (kit DataTable meta.align), and data sources in a collapsed "Data sources" block.
//   - The GET may refresh a stale month itself (one CE request, ~$0.01, at most about once a day per window,
//     behind a Redis lock); "Refresh from AWS" is the explicit POST /api/admin/cost-explorer/check (spend.write,
//     admin; the same call as Cost Operations, plus the App-tag request) for this month's window.
// No polling: one load per month viewed.
// AA-1127 (C2): a daily job (cost_explorer_refresh) keeps the stored figures current; `ce_freshness` shows their age as
// an "AWS figures fresh / stale" badge (CeFreshness.tsx, the stale window is a Platform › Settings value).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, ChevronRight, CloudDownload, Info } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import {
  formatUsd, Badge,
  Button,
  DataTable,
  Drawer,
  ErrorState,
  K,
  RADIUS,
  SkeletonBar,
  SkeletonStyle,
  apiGet,
  apiSend,
  mono,
  sans,
  useFormat,
  useLang,
  useT,
  type ColumnDef,
  type Tone,
  Input, LinkButton, WriteOnly, SPACE, TYPE,
} from "../../_kit";
import { shownSum } from "@/lib/costWording";
import { COST_WORDING } from "@/lib/costWording.messages";
import type { Lang } from "../../_kit/core/i18n";
import {
  currentUtcMonth,
  lastIncludedDay,
  type CeCheckResp,
  type CostResp,
  type CostRow,
  type CostRowKind,
  type SatelliteLine,
} from "@/lib/platform";
import { COST } from "./byApp.messages";
import { CeFreshnessBadge } from "./CeFreshness";

type KindWord = "kindApp" | "kindLlm" | "kindShared" | "kindOther" | "kindUntagged";
const KIND_TONE: Record<CostRowKind, { tone: Tone; label: KindWord }> = {
  app: { tone: "accent", label: "kindApp" },
  llm_app: { tone: "purple", label: "kindLlm" },
  shared_tag: { tone: "info", label: "kindShared" },
  other_tag: { tone: "neutral", label: "kindOther" },
  untagged: { tone: "warning", label: "kindUntagged" },
};

const MONTH_RE = /^\d{4}-\d{2}$/;

function monthLabel(month: string, lang: Lang = "en"): string {
  const d = new Date(`${month}-01T00:00:00Z`);
  return Number.isNaN(d.getTime())
    ? month
    : d.toLocaleString(lang === "vi" ? "vi-VN" : "en-US", { month: "long", year: "numeric", timeZone: "UTC" });
}

export default function CostByApp({ onOpenSpend }: { onOpenSpend: () => void }) {
  const t = useT(COST);
  const qc = useQueryClient();
  const [thisMonth] = useState(() => currentUtcMonth());
  // `?month=YYYY-MM` (the monthly report's link, the old /admin/platform/cost?month= links through the 307) opens that
  // month; anything else, or a future month, opens this one.
  const wanted = useSearchParams().get("month");
  const [month, setMonth] = useState(() => (wanted && MONTH_RE.test(wanted) && wanted <= thisMonth ? wanted : thisMonth));
  const key = ["platform-cost", month] as const;

  const cost = useQuery({
    queryKey: key,
    queryFn: () => apiGet<CostResp>(`/api/admin/platform/cost?month=${encodeURIComponent(month)}`),
    staleTime: 60_000,
    retry: false,
  });
  const data = cost.data;

  const check = useMutation({
    mutationFn: (win: { start: string; end: string }) =>
      apiSend<CeCheckResp>(
        `/api/admin/cost-explorer/check?start=${win.start}&end=${win.end}`,
        { method: "POST" },
      ),
    onSettled: () => qc.invalidateQueries({ queryKey: ["platform-cost", month] }),
  });
  const refreshFromAws = () => {
    if (!data) return;
    check.mutate({ start: data.period_start, end: lastIncludedDay(data.period_end_exclusive) });
  };

  return (
    <div data-testid="spend-by-app" style={{ display: "flex", flexDirection: "column", minWidth: 0 }}>
      <SkeletonStyle />
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.md, alignItems: "center", justifyContent: "space-between",
        marginBottom: SPACE.md, minWidth: 0 }}>
        <div style={{ ...noteStyle, fontSize: TYPE.small, flex: "1 1 320px", minWidth: 0 }}>
          {t("description")}{" "}
          <LinkButton onClick={onOpenSpend}>{t("costOps")}</LinkButton>.
        </div>
          <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
            <label style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.caption, color: K.muted, fontFamily: sans }}>
              {t("month")}
              <Input
                type="month"
                value={month}
                max={thisMonth}
                onChange={(e) => { if (MONTH_RE.test(e.target.value) && e.target.value <= thisMonth) setMonth(e.target.value); }}
                aria-label={t("monthAria")}
                style={{
                  padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: RADIUS.md, border: `1px solid ${K.line}`, background: K.card,
                  color: K.ink, fontSize: TYPE.small, fontFamily: sans, maxWidth: "100%", minWidth: 0,
                }}
              />
            </label>
            {/* AA-1127 C3: a paid AWS read (Cost Explorer) and a write; hidden in a read-only session. */}
            <WriteOnly>
              <Button variant="secondary" size="sm" onClick={refreshFromAws} disabled={!data || check.isPending}
                title={t("refreshTitle")}>
                <CloudDownload size={13} /> {check.isPending ? t("fetching") : t("refreshAws")}
              </Button>
            </WriteOnly>
          </div>
      </div>

      {check.isError && (
        <div style={{ ...noteStyle, color: K.danger, marginBottom: SPACE.md }}>
          {t("refreshFailed", (check.error as Error)?.message || t("unknownError"))}
        </div>
      )}
      {check.data && <CheckOutcome r={check.data} />}

      {cost.isError ? (
        <ErrorState message={(cost.error as Error)?.message || t("loadError")} onRetry={() => cost.refetch()} />
      ) : !data ? (
        <CostSkeleton />
      ) : (
        <div data-testid="platform-cost-ready" style={{ display: "flex", flexDirection: "column", gap: SPACE.lg }}>
          <Summary data={data} />
          <DataStatus data={data} />
          <CostTable data={data} />
          <LlmByApp data={data} onOpenSpend={onOpenSpend} />
          <DataSources sources={data.sources} />
        </div>
      )}
    </div>
  );
}

// ── shared bits ─────────────────────────────────────────────────────────────────────────────

const noteStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, fontFamily: sans, lineHeight: 1.5 };

const panelStyle: React.CSSProperties = {
  background: K.card, border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, padding: `${SPACE.md} ${SPACE.md}`,
  fontFamily: sans, fontSize: TYPE.small, color: K.ink, minWidth: 0,
};

function CostSkeleton() {
  return (
    <div style={{ ...panelStyle, display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      <SkeletonBar w="40%" h={16} />
      <SkeletonBar />
      <SkeletonBar />
      <SkeletonBar w="85%" />
    </div>
  );
}

function CheckOutcome({ r }: { r: CeCheckResp }) {
  const t = useT(COST);
  const { formatDate } = useFormat();
  const errs = Object.entries(r.errors ?? {});
  return (
    <div style={{ ...noteStyle, marginBottom: SPACE.md, color: errs.length ? K.amber : K.success }}>
      {t("fetched", formatDate(r.period_start), formatDate(lastIncludedDay(r.period_end_exclusive)), r.row_count,
        r.app_tag_row_count ?? 0)}
      {errs.length > 0 && t("errors", errs.map(([k, v]) => `${k}: ${v}`).join("; "))}
    </div>
  );
}

function Stat({ label, value, title, testId, op, strong }: {
  label: string; value: string; title?: string; testId?: string; op?: string; strong?: boolean;
}) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, minWidth: 0 }}>
      {op && <span aria-hidden style={{ fontSize: TYPE.h3, fontWeight: 600, color: K.muted, width: 12, textAlign: "center" }}>{op}</span>}
      <div data-testid={testId} title={title} style={{
        ...panelStyle, display: "flex", flexDirection: "column", gap: SPACE["2xs"], padding: `${SPACE.sm} ${SPACE.md}`, flex: 1,
        background: strong ? K.bg : K.card,
      }}>
        <span style={{ fontSize: TYPE.caption, color: K.muted, display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
          {label} {title && <Info size={11} />}
        </span>
        <span data-testid={testId ? `${testId}-value` : undefined}
          style={{ fontSize: TYPE.h3, fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>{value}</span>
      </div>
    </div>
  );
}

/** The KPI strip adds up on screen: AWS bill + AI estimate − AI already on the AWS bill = Total. */
function Summary({ data }: { data: CostResp }) {
  const t = useT(COST);
  const cw = useT(COST_WORDING);
  const lang = useLang();
  const aws = data.aws.total_usd;
  const untaggedPct = aws ? Math.round((100 * data.aws.untagged_usd) / aws) : null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      <div data-testid="platform-cost-kpis" style={{
        display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 170px), 1fr))", gap: SPACE.sm,
      }}>
        <Stat label={cw("awsBill")} value={aws == null ? "—" : formatUsd(shownSum(aws), { form: "whole" })} title={cw("awsBillSrc")} testId="platform-cost-aws" />
        <Stat op="+" label={cw("aiEstimate")} value={formatUsd(shownSum(data.totals.ai_usd), { form: "whole" })}
          title={t("aiEstimateTitle")} testId="platform-cost-ai" />
        <Stat op="−" label={cw("aiOnBill")} value={formatUsd(shownSum(data.totals.ai_in_aws_acc2_usd), { form: "whole" })} title={cw("aiOnBillSrc")}
          testId="platform-cost-ai-on-bill" />
        <Stat op="=" strong label={t("total", monthLabel(data.month, lang))}
          value={formatUsd(shownSum(data.aws.total_usd, data.totals.ai_usd, -(data.totals.ai_in_aws_acc2_usd ?? 0)))}
          testId="platform-cost-total" />
      </div>
      {untaggedPct != null && (
        <div style={noteStyle} title={t("untaggedTitle")}>
          {t("untagged", formatUsd(data.aws.untagged_usd), untaggedPct)}
        </div>
      )}
    </div>
  );
}

function DataStatus({ data }: { data: CostResp }) {
  const t = useT(COST);
  const lang = useLang();
  const { formatDate, formatDateTime } = useFormat();
  const r = data.refresh;
  let refreshLine: React.ReactNode = null;
  if (r.attempted && r.ok) {
    refreshLine = <span style={{ color: K.success }}>{t("ceFetched", r.ce_requests ?? 1, formatUsd(r.est_cost_usd ?? 0.01))}</span>;
  } else if (r.attempted && r.ok === false) {
    refreshLine = <span style={{ color: K.danger }}>{t("autoFailed", r.error ?? t("unknownError"))}</span>;
  } else if (r.stale) {
    refreshLine = <span style={{ color: K.amber }}>{t("stale", r.stale_reason ?? r.reason ?? "")} {r.skipped ? "" : t("useRefresh")}</span>;
  }
  return (
    <div style={{ ...noteStyle, display: "flex", flexDirection: "column", gap: SPACE["2xs"] }}>
      <CeFreshnessBadge f={data.ce_freshness} />
      {data.aws.has_data ? (
        <span>
          {t("covers", formatDate(data.aws.covered_from), formatDate(data.aws.covered_to), formatDateTime(data.aws.fetched_at))}
        </span>
      ) : (
        <span style={{ color: K.amber }}>{t("noAws", monthLabel(data.month, lang))}</span>
      )}
      {refreshLine}
      {data.crm_llm && data.crm_llm.status !== "ok" && data.crm_llm.status !== "not_requested" && (
        <span style={{ color: K.amber }} data-testid="cost-crm-llm-missing">
          {t("crmMissing", data.crm_llm.reason ?? data.crm_llm.status)}
        </span>
      )}
    </div>
  );
}

// ── the table ───────────────────────────────────────────────────────────────────────────────
// Kit DataTable (sort, CSV); a row with a breakdown (AWS services, AI by provider / account) opens it in a
// Drawer — the Untagged row's per-service list is the one people need most (AA-828).

const num: React.CSSProperties = { display: "block", textAlign: "right", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" };

function hasBreakdown(r: CostRow): boolean {
  return r.services.length > 0 || r.ai_by_source.length > 0;
}

function CostTable({ data }: { data: CostResp }) {
  const t = useT(COST);
  const cw = useT(COST_WORDING);
  const lang = useLang();
  const [openApp, setOpenApp] = useState<string | null>(null);
  const open = data.apps.find((r) => r.app === openApp) ?? null;
  const columns = useMemo<ColumnDef<CostRow, unknown>[]>(() => [
    {
      id: "app",
      accessorFn: (r) => r.label,
      header: t("colApp"),
      cell: (c) => {
        const r = c.row.original;
        return (
          <span style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], minWidth: 0 }}>
            <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, flexWrap: "wrap" }}>
              <span style={{ fontWeight: 600 }}>{r.label}</span>
              {r.kind !== "app" && <Badge tone={KIND_TONE[r.kind].tone} dot={false}>{t(KIND_TONE[r.kind].label)}</Badge>}
            </span>
            {r.hint && <span style={{ ...noteStyle, whiteSpace: "normal" }}>{r.hint}</span>}
            {hasBreakdown(r) && (
              <span style={{ fontSize: TYPE.caption, color: K.accentDeep, display: "inline-flex", alignItems: "center", gap: SPACE["2xs"] }}>
                {t("breakdown")} <ChevronRight size={11} />
              </span>
            )}
          </span>
        );
      },
    },
    {
      accessorKey: "aws_usd",
      header: cw("awsBill"),
      meta: { align: "right" },
      cell: (c) => <span style={num} title={cw("awsBillSrc")}>{formatUsd(shownSum(c.row.original.aws_usd))}</span>,
    },
    {
      accessorKey: "ai_outside_aws_usd",
      header: cw("aiOutside"),
      meta: { align: "right" },
      cell: (c) => {
        const r = c.row.original;
        return (
          <span style={{ ...num, color: r.ai_outside_aws_usd ? K.body : K.muted }}
            title={r.ai_in_aws_acc2_usd
              ? t("outsideTitle", cw("aiEstimate"), formatUsd(r.ai_usd), formatUsd(r.ai_in_aws_acc2_usd))
              : cw("aiOutsideSrc")}>
            {formatUsd(shownSum(r.ai_usd, -r.ai_in_aws_acc2_usd))}
          </span>
        );
      },
    },
    {
      accessorKey: "total_usd",
      header: t("colTotal"),
      meta: { align: "right" },
      cell: (c) => {
        const r = c.row.original;
        return (
          <span style={{ ...num, fontWeight: 600 }} title={`${cw("awsBill")} + ${cw("aiOutside").toLowerCase()}`}>
            {formatUsd(shownSum(r.aws_usd, r.ai_usd, -r.ai_in_aws_acc2_usd))}
          </span>
        );
      },
    },
  ], [t, cw]);

  return (
    <section style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      <div style={{ fontWeight: 600, fontSize: TYPE.body, fontFamily: sans }}>{t("byApp")}</div>
      <DataTable<CostRow>
        tableId="platform-cost"
        data={data.apps}
        columns={columns}
        getRowId={(r) => r.app}
        pageSize={50}
        enableCsv
        csvFilename={`cis-cost-per-app-${data.month}.csv`}
        emptyTitle={t("noCost")}
        emptyDescription={t("nothingFor", monthLabel(data.month, lang))}
        onRowClick={(r) => setOpenApp(hasBreakdown(r) ? r.app : null)}
        tableMinWidth={640}
      />
      <div data-testid="platform-cost-totals" style={{
        ...panelStyle, display: "flex", flexWrap: "wrap", gap: `${SPACE.xs} ${SPACE.lg}`, justifyContent: "flex-end", fontSize: TYPE.small,
      }}>
        <span><span style={{ color: K.muted }}>{cw("awsBill")}</span> <strong>{data.totals.aws_usd == null ? "—" : formatUsd(shownSum(data.totals.aws_usd))}</strong></span>
        <span><span style={{ color: K.muted }}>+ {cw("aiOutside")}</span> <strong>{formatUsd(shownSum(data.totals.ai_usd, -(data.totals.ai_in_aws_acc2_usd ?? 0)))}</strong></span>
        <span><span style={{ color: K.muted }}>{t("totalEq")}</span> <strong>{formatUsd(shownSum(data.totals.aws_usd, data.totals.ai_usd, -(data.totals.ai_in_aws_acc2_usd ?? 0)))}</strong></span>
      </div>
      <Drawer open={!!open} onClose={() => setOpenApp(null)} title={open ? `${open.label} · ${monthLabel(data.month, lang)}` : t("breakdown")}>
        {open && <Breakdown r={open} />}
      </Drawer>
    </section>
  );
}

function Breakdown({ r }: { r: CostRow }) {
  const t = useT(COST);
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 260px), 1fr))", gap: SPACE.lg }}>
      {r.services.length > 0 && (
        <div>
          <div style={{ ...noteStyle, marginBottom: SPACE.xs }}>
            {t("awsServices")}{r.aws_tags.length > 0 && r.aws_tags.some(Boolean) ? t("tag", r.aws_tags.filter(Boolean).join(", ")) : ""}
          </div>
          <ul style={listStyle}>
            {r.services.map((s, i) => (
              <li key={`${s.service}-${i}`} style={lineStyle}>
                <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                  {s.service} {s.is_bedrock && <Badge tone="purple" dot={false}>Bedrock</Badge>}
                </span>
                <span style={num}>{formatUsd(s.amount_usd)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {r.ai_by_source.length > 0 && (
        <div>
          <div style={{ ...noteStyle, marginBottom: SPACE.xs }}>{t("aiBySource", r.ai_calls.toLocaleString("en-US"))}</div>
          <ul style={listStyle}>
            {r.ai_by_source.map((s, i) => (
              <li key={`${s.provider}-${s.account}-${i}`} style={lineStyle}>
                <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                  <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{s.provider ?? t("unknown")}</span>
                  {s.account_name && <span style={{ color: K.muted, fontFamily: mono }}> · {s.account_name}</span>}
                  <span style={{ color: K.muted }}>{t("calls", s.calls.toLocaleString("en-US"))}</span>
                  {s.billed_in_aws_acc2 && <span style={{ color: K.muted }} title={t("onBillTitle")}>{t("onBill")}</span>}
                </span>
                <span style={num}>{formatUsd(s.cost_usd)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

const listStyle: React.CSSProperties = { margin: 0, padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: SPACE.xs, fontSize: TYPE.small };
const lineStyle: React.CSSProperties = { display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: `${SPACE["2xs"]} ${SPACE.md}`, alignItems: "baseline" };

// ── LLM spend by app ────────────────────────────────────────────────────────────────────────

function LlmByApp({ data, onOpenSpend }: { data: CostResp; onOpenSpend: () => void }) {
  const t = useT(COST);
  const lang = useLang();
  const { formatDateTime } = useFormat();
  const rows = data.apps.filter((r) => r.ai_usd > 0 || r.ai_calls > 0).sort((a, b) => b.ai_usd - a.ai_usd);
  const max = Math.max(0, ...rows.map((r) => r.ai_usd));
  const sats: SatelliteLine[] = data.llm_satellites.lines ?? [];
  return (
    <section data-testid="platform-cost-llm" style={{ ...panelStyle, display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      <div style={{ fontWeight: 600, fontSize: TYPE.body }}>{t("aiByApp")}</div>
      <div style={noteStyle}>{t("aiByAppNote")}</div>
      {rows.length === 0 ? (
        <div style={noteStyle}>{t("noLlm", monthLabel(data.month, lang))}</div>
      ) : (
        <ul style={{ ...listStyle, gap: SPACE.sm, fontSize: TYPE.small }}>
          {rows.map((r) => (
            <li key={r.app} style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
              <div style={lineStyle}>
                <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                  <span style={{ fontWeight: 600 }}>{r.label}</span>
                  <span style={{ color: K.muted, fontSize: TYPE.caption }}>{t("calls", r.ai_calls.toLocaleString("en-US"))}</span>
                </span>
                <span style={{ ...num, fontWeight: 600 }}>{formatUsd(r.ai_usd)}</span>
              </div>
              <div aria-hidden style={{ height: 6, borderRadius: RADIUS.pill, background: K.line2, overflow: "hidden" }}>
                <div style={{ width: `${max ? Math.max(1, (100 * r.ai_usd) / max) : 0}%`, height: "100%", background: K.accent }} />
              </div>
            </li>
          ))}
        </ul>
      )}
      {sats.length > 0 && (
        <div style={{ borderTop: `1px solid ${K.line}`, paddingTop: SPACE.sm, display: "flex", flexDirection: "column", gap: SPACE.xs }}>
          <div style={{ ...noteStyle, display: "inline-flex", alignItems: "center", gap: SPACE.xs }} title={data.sources.llm_satellites}>
            {t("otherAccounts")} <Info size={11} />
          </div>
          {sats.map((s, i) => (
            <div key={s.key ?? i} style={{ ...lineStyle, fontSize: TYPE.small }}>
              <span style={{ fontFamily: mono }}>{s.label ?? s.account_id ?? t("awsAccount")}</span>
              <span style={num}>
                {t("satLine", s.ce_bedrock_usd == null ? t("notFetched") : formatUsd(s.ce_bedrock_usd), formatUsd(s.llm_log_estimate_usd))}
              </span>
            </div>
          ))}
          {data.llm_satellites.ce_fetched_at && (
            <div style={noteStyle}>{t("ceFrom", formatDateTime(data.llm_satellites.ce_fetched_at))}</div>
          )}
        </div>
      )}
      <span style={{ display: "inline-flex", fontSize: TYPE.small }}>
        <LinkButton onClick={onOpenSpend}>{t("perProvider")} <ArrowRight size={11} /></LinkButton>
      </span>
    </section>
  );
}

// ── data sources (collapsed) ────────────────────────────────────────────────────────────────

/** Where each number comes from, for whoever needs the exact tables — out of the way of the plain copy (S243). */
function DataSources({ sources }: { sources: Record<string, string> }) {
  const t = useT(COST);
  const cw = useT(COST_WORDING);
  const SOURCE_LABEL: Record<string, string> = {
    aws_usd: cw("awsBill"),
    ai_usd: cw("aiEstimate"),
    ai_outside_aws_usd: cw("aiOutside"),
    total_usd: t("colTotal"),
    llm_satellites: t("otherAiAccounts"),
  };
  return (
    <details data-testid="platform-cost-sources" style={{ ...noteStyle }}>
      <summary style={{ cursor: "pointer", fontWeight: 600 }}>{t("dataSources")}</summary>
      <ul style={{ margin: `${SPACE.xs} 0 0`, paddingLeft: SPACE.lg, display: "flex", flexDirection: "column", gap: SPACE["2xs"] }}>
        {Object.entries(sources).map(([k, v]) => (
          <li key={k} style={{ overflowWrap: "anywhere" }}>
            <strong>{SOURCE_LABEL[k] ?? k}</strong>: <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{v}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
