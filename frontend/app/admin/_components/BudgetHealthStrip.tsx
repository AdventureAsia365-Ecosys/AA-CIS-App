"use client";
// app/admin/_components/BudgetHealthStrip.tsx — AA-1310: "is spend OK" in one strip, on top of AI & spend › Spend and
// AI gateway. One line per budget with a day or month cap: the period by name, spent, cap, percent, state, and the last
// warning when it rang in the running or the previous period. The figures and states come from GET
// /api/admin/ai-gateway/budget-health, which reads them through the functions that ring the bell
// (api/services/budget_health.py); nothing is worked out again here.
//
// Closed, the strip shows the answer and the lines that need a look; "Show all" opens the table. A bell's link
// (`?budget=<key>&notice=<id>`) puts its own line first. Kit only.

import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { useCallback, useMemo, useState } from "react";
import {
  Badge, Button, DataTable, ErrorState, K, RADIUS, SPACE, Section, SkeletonBar, SkeletonStyle, TYPE,
  apiGet, formatDay, useFormat, useLang, useT, type ColumnDef,
} from "../../_kit";
import {
  HEALTH_TONE, attentionLines, budgetHealthPath, headline, lineId, rangForShare, wholePct,
  type BudgetHealthResp, type BudgetLine, type BudgetPeriod,
} from "@/lib/budgetHealth";
import { budgetProviderLabel } from "@/lib/aiGateway";
import { monthText } from "@/lib/awsBills";
import { connectionName } from "@/lib/llmConnections";
import { HEALTH } from "./budgetHealth.messages";
import { useAccountText, useAwsAccounts } from "./useAwsAccounts";

const small = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.45 } as const;
const num = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" } as const;
const BAR = { success: K.success, warning: K.amber, danger: K.danger, neutral: K.muted2 } as const;
const CENTRAL = {
  app: "central_app", stage: "central_stage", job: "central_job", eval: "central_eval", adhoc: "central_adhoc",
} as const;
const STAGE = { tp_compose: "stage_tp_compose", tp_search_embed: "stage_tp_search_embed" } as const;

/** What a line is a budget of, in words. */
type Tm = ReturnType<typeof useT<typeof HEALTH.en>>;

const targetOf = (x: BudgetLine) => (x.scope.includes(":") ? x.scope.slice(x.scope.indexOf(":") + 1) : x.scope);

/** The name of a line per tier; the connection tier needs the account list and is named in useLineName. */
const LINE_NAME: Record<Exclude<BudgetLine["tier"], "connection">, (x: BudgetLine, t: Tm) => string> = {
  provider: (x, t) => t("tier_provider", budgetProviderLabel(x.provider)),
  job: (x, t) => t("tier_job", budgetProviderLabel(x.provider), targetOf(x)),
  app: (x, t) => t("tier_app_cap", x.label ?? x.scope),
  app_stage: (x, t) => {
    const stage = targetOf(x);
    return t("tier_app_stage", x.label ?? x.scope, stage in STAGE ? t(STAGE[stage as keyof typeof STAGE]) : stage);
  },
  tenant: (x, t) => t("tier_tenant", x.label ?? targetOf(x)),
  copy_refresh: (_x, t) => t("tier_copy_refresh"),
  central: (x, t) => {
    const key = CENTRAL[x.scope.split(":")[0] as keyof typeof CENTRAL];
    return key ? t(key, targetOf(x)) : x.scope;
  },
};

function useLineName(): (x: BudgetLine) => string {
  const t = useT(HEALTH);
  const dir = useAwsAccounts();
  const accountText = useAccountText();
  return useCallback((x: BudgetLine) => (x.tier === "connection"
    ? t("tier_connection", connectionName({
      connection_key: x.connection_key ?? targetOf(x), kind: x.kind ?? "", account_id: x.account_id ?? null,
    }, dir, accountText))
    : LINE_NAME[x.tier](x, t)), [t, dir, accountText]);
}

function usePeriodText(): (period: BudgetPeriod, name: string) => string {
  const t = useT(HEALTH);
  const lang = useLang();
  return useCallback((period: BudgetPeriod, name: string) => (period === "day"
    ? t("dayUtc", formatDay(name, lang)) : t("monthUtc", monthText(name, lang))), [t, lang]);
}

/** The last bell of the line, with the figures and the period it rang with. */
function WarningText({ x }: { x: BudgetLine }) {
  const t = useT(HEALTH);
  const { formatUsd } = useFormat();
  const periodText = usePeriodText();
  const w = x.warning;
  if (!w) return null;
  const period = periodText(w.period, w.period_name);
  const text = rangForShare(w, x.alert_pct)
    ? t(w.running ? "warnedNow" : "warnedPast", period, wholePct(w.used_pct), formatUsd(w.spent_usd), formatUsd(w.cap_usd))
    : t("warnedStop", period, w.message);
  return <span data-testid="budget-health-warning" style={{ ...small, overflowWrap: "anywhere" }}>{text}</span>;
}

function UsedBar({ x }: { x: BudgetLine }) {
  return (
    <span aria-hidden="true" style={{ display: "block", height: 6, borderRadius: RADIUS.sm, background: K.line2,
      overflow: "hidden", width: "100%" }}>
      <span style={{ display: "block", height: "100%", width: `${Math.min(100, Math.max(0, x.used_pct))}%`,
        background: BAR[HEALTH_TONE[x.state]] }} />
    </span>
  );
}

function StateBadge({ x }: { x: BudgetLine }) {
  const t = useT(HEALTH);
  return <Badge tone={HEALTH_TONE[x.state]} dot={false} style={{ whiteSpace: "nowrap" }}>{t(`state_${x.state}`)}</Badge>;
}

function AttentionLine({ x, focused }: { x: BudgetLine; focused: boolean }) {
  const t = useT(HEALTH);
  const { formatUsd } = useFormat();
  const name = useLineName();
  const periodText = usePeriodText();
  return (
    <li data-testid="budget-health-line" data-budget={x.key} data-focused={focused || undefined}
      style={{ display: "grid", gap: SPACE.xs, minWidth: 0, padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: RADIUS.md,
        border: `1px solid ${focused ? K.accent : K.line}`, background: K.card }}>
      <span style={{ display: "flex", flexWrap: "wrap", gap: `${SPACE.xs} ${SPACE.sm}`, alignItems: "center", minWidth: 0,
        fontSize: TYPE.small, color: K.ink }}>
        {focused && <Badge tone="info" dot={false}>{t("fromNotice")}</Badge>}
        <b style={{ overflowWrap: "anywhere" }}>{name(x)}</b>
        <span style={small}>{periodText(x.period, x.period_name)}</span>
        <span style={{ ...num, marginLeft: "auto" }}>{t("spentOf", formatUsd(x.spent_usd), formatUsd(x.cap_usd))}</span>
        <b style={num} data-testid="budget-health-pct">{wholePct(x.used_pct)}</b>
        <StateBadge x={x} />
      </span>
      <UsedBar x={x} />
      <WarningText x={x} />
    </li>
  );
}

function AllLines({ lines }: { lines: BudgetLine[] }) {
  const t = useT(HEALTH);
  const { formatUsd } = useFormat();
  const name = useLineName();
  const periodText = usePeriodText();
  const columns = useMemo<ColumnDef<BudgetLine, unknown>[]>(() => [
    { id: "budget", header: t("colBudget"), accessorFn: (x) => name(x),
      cell: (c) => (
        <span style={{ display: "grid", gap: SPACE["2xs"], minWidth: 0 }}>
          <span style={{ fontWeight: 600, overflowWrap: "anywhere" }}>{name(c.row.original)}</span>
          <WarningText x={c.row.original} />
        </span>
      ) },
    { id: "period", header: t("colPeriod"), accessorKey: "period_name",
      cell: (c) => <span>{periodText(c.row.original.period, c.row.original.period_name)}</span> },
    { id: "spent", header: t("colSpent"), accessorKey: "spent_usd", meta: { align: "right" },
      cell: (c) => <span style={num}>{formatUsd(c.row.original.spent_usd)}</span> },
    { id: "cap", header: t("colCap"), accessorKey: "cap_usd", meta: { align: "right" },
      cell: (c) => <span style={num}>{formatUsd(c.row.original.cap_usd)}</span> },
    { id: "used", header: t("colUsed"), accessorKey: "used_pct", meta: { align: "right" },
      cell: (c) => (
        <span style={{ display: "grid", gap: SPACE["2xs"], justifyItems: "end" }}>
          <b style={num}>{wholePct(c.row.original.used_pct)}</b>
          <span style={small}>{t("alertAt", wholePct(c.row.original.alert_pct), c.row.original.stops)}</span>
        </span>
      ) },
    { id: "state", header: t("colState"), accessorKey: "state", cell: (c) => <StateBadge x={c.row.original} /> },
  ], [t, name, periodText, formatUsd]);
  return (
    <DataTable<BudgetLine> tableId="budget-health" data={lines} columns={columns} getRowId={lineId} paginate={false}
      stickyHeader={false} tableMinWidth={760} />
  );
}

function Answer({ data }: { data: BudgetHealthResp }) {
  const t = useT(HEALTH);
  const { counts, lines } = data;
  const h = headline(data);
  const parts = [counts.reached > 0 && t("someReached", counts.reached), counts.warning > 0 && t("someNear", counts.warning)]
    .filter(Boolean);
  return (
    <b data-testid="budget-health-answer" data-answer={h}
      style={{ fontSize: TYPE.body, color: h === "reached" ? K.danger : K.ink }}>
      {h === "unknown" ? t("unknown") : h === "ok" ? t("allOk", lines.length) : parts.join(" ")}
    </b>
  );
}

function SourceErrors({ data }: { data: BudgetHealthResp }) {
  const t = useT(HEALTH);
  if (data.errors.length === 0) return null;
  const names = data.errors.map(({ source }) => (`source_${source}` in HEALTH.en
    ? t(`source_${source}` as "source_warnings") : source));
  return <div role="status" style={{ ...small, color: K.danger }}>{t("sourceError", names.join(", "))}</div>;
}

function StripBody({ data, asked }: { data: BudgetHealthResp; asked: boolean }) {
  const t = useT(HEALTH);
  const [all, setAll] = useState(false);
  const attention = attentionLines(data.lines, data.focus);
  return (
    <>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center", justifyContent: "space-between" }}>
        <Answer data={data} />
        <Button size="sm" variant="secondary" onClick={() => setAll(!all)} aria-expanded={all} testId="budget-health-all">
          {all ? t("showLess") : t("showAll", data.lines.length)}
        </Button>
      </div>
      <SourceErrors data={data} />
      {asked && !data.focus && <div role="status" style={small}>{t("noticeNoLine")}</div>}
      {attention.length > 0 && (
        <ul style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.sm, margin: 0, padding: 0,
          listStyle: "none" }}>
          {attention.map((x) => <AttentionLine key={lineId(x)} x={x} focused={x.key === data.focus} />)}
        </ul>
      )}
      {all && <AllLines lines={data.lines} />}
      <div style={small}>{t("zone")} {t("notListed")}</div>
    </>
  );
}

export default function BudgetHealthStrip() {
  const t = useT(HEALTH);
  const params = useSearchParams();
  const budget = params.get("budget");
  const notice = params.get("notice");
  const q = useQuery({
    queryKey: ["budget-health", budget, notice],
    queryFn: () => apiGet<BudgetHealthResp>(budgetHealthPath(budget, notice), { admin: true }),
    staleTime: 60_000,
    refetchInterval: 120_000,
    refetchIntervalInBackground: false,
  });
  return (
    <Section title={t("title")} testId="budget-health" style={{ marginBottom: SPACE.lg }}
      bodyStyle={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.sm }}>
      {q.data ? <StripBody data={q.data} asked={!!(budget || notice)} />
        : q.isError ? <ErrorState message={`${t("loadError")}: ${(q.error as Error).message}`} onRetry={() => void q.refetch()} />
          : <><SkeletonStyle /><SkeletonBar w="40%" h={16} /></>}
    </Section>
  );
}
