"use client";
// app/admin/spend/page.tsx — AI & spend › Spend (AA-1039 R6 slice 3, root ADR 0019 d13: one Spend page). It was AA-665
// Cost Operations at /admin/cost-ops (and AA-622 "External Spend" at /admin/llm-usage before that); both old URLs
// answer 307 here, the query string kept (lib/adminIa.ts ADMIN_ROUTE_MOVES, next.config.ts). The "Cost per app" page
// (/admin/platform/cost, AA-884) is its By app tab (CostByApp.tsx; 307 to ?tab=apps).
// Real LLM + DataForSEO cost, viewable by TENANT and by ACCOUNT (both are first-class filter/group dimensions), model,
// stage; the AA-505/AA-617 LLM tree (account/fallback/tokens) + AA-618 DFS log. Tabs: Overview (+ AA-665 C3 month-end
// forecast vs budget, ForecastPanel), AI & data spend (views LLM, DataForSEO (+ C2 runs by job, DfsRunsPanel), Jev
// (JevPanel, the Jev Decisions endpoints)), AWS bill (the AA-623 Cost Explorer reconciliation), By app (one UTC month
// per app, AWS and AI together) and Monthly bills (AA-1197, AwsBills.tsx): month views of their own (SpendMonthViews).
// Deep link: /admin/spend?tab=<key>. AA-804 UI part 2: Budgets moved to AI gateway › Budgets; the old
// `?tab=budgets` link is replaced in the browser by the new page (lib/aiGateway RETIRED_COST_OPS_TABS).
// AA-804 UI part 3: the LLM, DataForSEO and Jev tabs became the views of one "AI & data spend" tab
// (`?tab=spend&view=llm|dfs|jev`), which also shows TripPlanner's AI spend caps per stage (AA-1015); the old
// `?tab=llm|dfs|jev` links are replaced in the browser by the merged tab (exactly one `tab` value).
// AA-994: text in the UI language (messages.ts, panels.messages.ts, byApp.messages.ts); tenant labels, stages, roles,
// models, endpoints, markets and AWS service names from the API stay as sent.

import { Suspense, useState, useEffect, useCallback, useMemo, type CSSProperties } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertTriangle, ChevronRight, ChevronDown, Cpu, Search, Wallet, Building2 } from "lucide-react";
import {
  ResponsiveContainer, AreaChart, Area, XAxis, YAxis, Tooltip, CartesianGrid, Legend,
} from "recharts";
import DfsRunsPanel from "./DfsRunsPanel";
import ForecastPanel from "./ForecastPanel";
import JevPanel from "./JevPanel";
import {
  Button, SegmentedControl, Tabs, PageFrame, PageHeader, formatUsd, useFormat, useT, Select,
  K, serif, sans, mono, Section, Eyebrow, Badge, LoadingScreen, KpiTile, CHART_TOOLTIP,
  DataTable, KX, LinkButton, Modal, Pressable, WriteOnly, type ColumnDef, type Tone, SPACE, TYPE, space, DateField,
} from "../../_kit";
import { useChartColors } from "../../_kit/useTheme";
import { useAccountText, useAwsAccounts } from "../_components/useAwsAccounts";
import {
  LLM_ACCOUNT, MAIN_ACCOUNT, RETIRED_ACCOUNT, accountLabel, accountName, extraLiveAccounts, isLiveAccount,
  type AwsAccounts,
} from "@/lib/awsAccounts";
import {
  RETIRED_COST_OPS_TABS, SPEND_TAB, SPEND_VIEWS, parseSpendView, retiredTabTarget, type SpendView,
} from "@/lib/aiGateway";
import { MONTH_VIEW_TAB_ITEMS, MonthView, isMonthView } from "./SpendMonthViews";
import BudgetHealthStrip from "../_components/BudgetHealthStrip";
import { COST } from "./messages";

// ── Types ──────────────────────────────────────────────────────────────────

interface Branch {
  tenant_id: string | null;
  tenant_label: string;
  model: string;
  stage: string;
  role: string;
  account: string;
  provider: string;
  fallback_count: number;
  call_count: number;
  total_cost_usd: number;
  tokens_in_total: number;
  tokens_out_total: number;
  ok_count: number;
  ok_eligible_count: number;
  ok_rate: number | null;
  avg_atoms_extracted: number | null;
  avg_output_len_chars: number | null;
  truncated_count: number;
  last_call_at: string | null;
}

interface DfsBranch {
  endpoint: string;
  tenant_id: string | null;
  tenant_label: string;
  call_count: number;
  live_count: number;
  cache_hit_count: number;
  cache_hit_rate: number | null;
  total_cost_usd: number;
  keywords_total: number;
  last_call_at: string | null;
}
interface DfsSummary {
  total_calls: number; live_calls: number; cache_hits: number;
  total_cost_usd: number; cache_hit_rate: number | null;
}
interface DfsCountry {
  location_code: number | null; country: string;
  call_count: number; live_count: number; cache_hit_count: number;
  cache_hit_rate: number | null; total_cost_usd: number; keywords_total: number;
}
interface DailyPoint { day: string; source: "llm" | "dfs"; cost_usd: number; call_count: number; }
interface DfsBalance {  // AA-627 — latest stored DataForSEO account balance (not a live call)
  balance_usd: number | null; currency: string | null; threshold_usd: number;
  below_threshold: boolean; fetched_at: string | null; has_data: boolean;
}
interface CostExplorerAccount {  // AA-623 — one account's stored CE spend in the window
  // account_key: the internal key of a live account, or "retired" (AA-998 history), from the backend (AA-902);
  // null if unresolved. Shown as the account ID (lib/awsAccounts.ts), never as the key.
  account_id: string; account_key?: string | null; total_usd: number; bedrock_usd: number; other_usd: number;
}
interface CostExplorerService {
  account_id: string; account_key?: string | null; service: string; amount_usd: number; is_bedrock: boolean;
}
interface CostExplorerData {  // AA-623 — stored CE days for the page window (never a live call on page load)
  accounts: CostExplorerAccount[]; services: CostExplorerService[];
  total_usd: number | null; bedrock_usd: number | null; fetched_at: string | null; has_data: boolean;
  period_start: string; period_end_exclusive: string; covered_from?: string; covered_to?: string;
}
interface StageConfig {
  stage: string; role: string; provider: string; model_id: string; account_route: string | null;
}
interface CallRow {  // AA-622 fallback drill-down — GET /admin/llm-usage/calls
  id: string; tenant_id: string | null; stage: string; role: string; model: string;
  account: string | null; provider: string | null; fallback_used: boolean;
  tokens_in: number | null; tokens_out: number | null; cost_usd: number;
  stop_reason: string | null; created_at: string | null;
}

const ROLE_COLOR: Record<string, Tone> = { writer: "accent", judge: "success", validate: "neutral" };
// AA-998: one LLM account. "retired" groups the older llm_call_log rows of the former fallback account (history
// only, shown without an ID). AWS accounts are named by their account ID (lib/awsAccounts.ts), never by the key.
const ACCOUNTS = [LLM_ACCOUNT, MAIN_ACCOUNT, "openai", "anthropic", "typesafe", RETIRED_ACCOUNT, "unknown"] as const;
/** AA-1095: the account buckets in display order, with the directory's other Bedrock satellites after the LLM one. */
function accountBuckets(dir?: AwsAccounts | null): string[] {
  return [LLM_ACCOUNT, ...extraLiveAccounts(dir), ...ACCOUNTS.slice(1)];
}
const ACCOUNT_COLOR: Record<string, string> = {
  [LLM_ACCOUNT]: K.slate, [MAIN_ACCOUNT]: K.success, openai: K.ink3, anthropic: K.ink3, typesafe: K.accent,
  [RETIRED_ACCOUNT]: K.accent, unknown: K.muted,
};
// Buckets that are not an AWS account (message keys of messages.ts COST).
const OTHER_ACCOUNT_META: Record<
  string,
  {
    label: "acctOpenaiLong" | "acctAnthropicLong" | "acctJevLong" | "acctLegacyLong";
    short: "acctOpenai" | "acctAnthropic" | "acctJev" | "acctLegacy";
  }
> = {
  openai:  { label: "acctOpenaiLong", short: "acctOpenai" },
  anthropic: { label: "acctAnthropicLong", short: "acctAnthropic" },
  // AA-660 — Jev decisions (shared/llm_client/decide.py); details per stage in /admin/decisions.
  typesafe: { label: "acctJevLong", short: "acctJev" },
  unknown: { label: "acctLegacyLong", short: "acctLegacy" },
};

/** Account names in the UI language: `short` = the AWS account ID, "Retired account", or OpenAI / Jev / legacy;
 *  `long` = the name for the LLM estimate (every AWS line of it is Bedrock); `name` / `label` = lib/awsAccounts. */
function useAcctNames() {
  const t = useT(COST);
  const dir = useAwsAccounts();
  const text = useAccountText();
  return useMemo(() => ({
    short: (k: string) => (OTHER_ACCOUNT_META[k] ? t(OTHER_ACCOUNT_META[k].short) : accountName(k, dir, text)),
    long: (k: string) => {
      if (OTHER_ACCOUNT_META[k]) return t(OTHER_ACCOUNT_META[k].label);
      return isLiveAccount(k, dir) ? t("acctBedrock", accountLabel(k, dir, text)) : t("acctRetiredBedrock", text.retired);
    },
    name: (k: string | null | undefined) => accountName(k, dir, text),
    label: (k: string | null | undefined) => accountLabel(k, dir, text),
  }), [t, dir, text]);
}
// AA-623 — Cost Explorer rows carry the same account key the token estimate uses (account_key, set by the backend
// since AA-902), so they line up with the estimated (token) breakdown. An unresolved account keeps its raw ID.
const ceKey = (r: { account_id: string; account_key?: string | null }) => r.account_key ?? r.account_id;
const ceName = (r: { account_id: string; account_key?: string | null }, name: (k: string) => string) =>
  r.account_key ? name(r.account_key) : r.account_id;
// Cost Explorer covers WHOLE accounts, so these labels must not say "Bedrock": the main account runs the
// infrastructure (ECS/RDS/ELB/ElastiCache...) and native Claude is blocked there — its Bedrock line is only
// Cohere Embed / Palmyra. accountLabel() adds the role ("main infrastructure" / "LLM").

// The `account` column is NULL for OpenAI calls (no AWS account) and for any row written before
// AA-617 added the column; both COALESCE to "unknown" in the backend. To keep OpenAI distinct from
// truly-unknown legacy rows, we key the account dimension off `provider` when account is unknown:
// provider="openai" -> "openai" bucket, otherwise "unknown". Real Bedrock rows carry a live account key; any other
// logged account is the AA-998 retired fallback account's history -> "retired". Gateway S6: a vendor-API row now
// stores its connection key ("openai-direct", "anthropic-direct") as the account; it is keyed by its provider too,
// never "retired".
function acctKey(b: { account: string; provider: string }, dir?: AwsAccounts | null): string {
  if (b.provider === "openai") return "openai";
  if (b.provider === "anthropic") return "anthropic";
  if (b.account === "unknown") {
    if (b.provider === "typesafe") return "typesafe";   // AA-660 — Jev
    return "unknown";
  }
  return isLiveAccount(b.account, dir) ? b.account : RETIRED_ACCOUNT;
}

function fmtInt(n: number): string { return n.toLocaleString("en-US"); }
function pct(n: number | null): string { return n == null ? "—" : `${Math.round(n * 100)}%`; }
function tenantKey(b: { tenant_id: string | null; tenant_label: string }): string {
  return b.tenant_id ?? b.tenant_label;  // platform/aa_internal rows have null id -> use label
}

const DAY_OPTIONS = [7, 30, 90];
const DATE_INPUT: CSSProperties = {
  fontSize: TYPE.small, padding: `${SPACE.xs} ${SPACE.xs}`, borderRadius: 7, border: `1px solid ${K.line}`,
  background: K.card, color: K.ink2, fontFamily: sans,
};

// ── Shared quality cell ──────────────────────────────────────────────────────

function QualityCell({ b }: { b: Branch }) {
  const t = useT(COST);
  if (b.ok_eligible_count > 0) {
    const p = Math.round((b.ok_rate ?? 0) * 100);
    const color = p >= 80 ? K.success : p >= 50 ? K.amber : K.danger;
    return (
      <span style={{ color, fontWeight: 600 }}>
        {p}% <span style={{ color: K.muted2, fontWeight: 400 }}>({b.ok_count}/{b.ok_eligible_count})</span>
      </span>
    );
  }
  if (b.avg_atoms_extracted != null) return <span style={{ color: K.ink3 }}>{t("atomsPerCall", b.avg_atoms_extracted.toFixed(1))}</span>;
  if (b.avg_output_len_chars != null) return <span style={{ color: K.ink3 }}>{t("charsPerCall", Math.round(b.avg_output_len_chars))}</span>;
  return <span style={{ color: K.muted2 }}>—</span>;
}

function AcctDot({ account }: { account: string }) {
  const names = useAcctNames();
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.caption, color: K.muted }}>
      <span style={{ width: 7, height: 7, borderRadius: "50%", background: ACCOUNT_COLOR[account] ?? K.muted, flexShrink: 0 }} />
      {names.short(account)}
    </span>
  );
}

// AA-1006: the cost tables are kit DataTables; `cc` is a column helper (right-aligned numbers, optional mono and colour).
function cc<T>(id: string, header: string, value: (r: T) => string | number, render: (r: T) => React.ReactNode,
  opts: { right?: boolean; mono?: boolean; color?: (r: T) => string | undefined; weight?: number } = {}): ColumnDef<T, unknown> {
  return {
    id, header, accessorFn: value, meta: opts.right ? { align: "right" } : undefined,
    cell: ({ row }) => (
      <span style={{ fontFamily: opts.mono ? mono : undefined, color: opts.color?.(row.original), fontWeight: opts.weight }}>
        {render(row.original)}
      </span>
    ),
  };
}

// ── Spend-by-tenant table (LLM) — the primary per-tenant view ──────────────

interface TenantRow {
  key: string; label: string; tenantId: string | null;
  cost: number; calls: number; tokens: number;
  fallback: number; truncated: number; okCount: number; okElig: number;
  byAccount: Record<string, number>;  // account -> cost
  models: Set<string>;
}

function buildTenantRows(branches: Branch[], dir?: AwsAccounts | null): TenantRow[] {
  const m = new Map<string, TenantRow>();
  for (const b of branches) {
    const k = tenantKey(b);
    let r = m.get(k);
    if (!r) {
      r = { key: k, label: b.tenant_label, tenantId: b.tenant_id, cost: 0, calls: 0, tokens: 0, fallback: 0,
            truncated: 0, okCount: 0, okElig: 0, byAccount: {}, models: new Set() };
      m.set(k, r);
    }
    r.cost += b.total_cost_usd; r.calls += b.call_count;
    r.tokens += b.tokens_in_total + b.tokens_out_total;
    r.fallback += b.fallback_count; r.truncated += b.truncated_count;
    r.okCount += b.ok_count; r.okElig += b.ok_eligible_count;
    const ak = acctKey(b, dir);
    r.byAccount[ak] = (r.byAccount[ak] ?? 0) + b.total_cost_usd;
    r.models.add(b.model);
  }
  return [...m.values()].sort((a, b) => b.cost - a.cost);
}

function TenantSpendTable({ branches, onFallbackClick }: {
  branches: Branch[];
  onFallbackClick: (tenantId: string | null, label: string) => void;
}) {
  const t = useT(COST);
  const names = useAcctNames();
  const dir = useAwsAccounts();
  const rows = useMemo(() => buildTenantRows(branches, dir), [branches, dir]);
  const accountsPresent = useMemo(
    () => accountBuckets(dir).filter(a => branches.some(b => acctKey(b, dir) === a)), [branches, dir]);
  if (rows.length === 0) return <div style={{ color: K.muted2, fontSize: TYPE.small, padding: `${SPACE.sm} 0` }}>{t("noLlmInRange")}</div>;
  return (
    <DataTable<TenantRow>
      tableId="cost-llm-by-tenant"
      data={rows}
      getRowId={(r) => r.key}
      searchable={false}
      paginate={false}
      compact
      columns={[
        { id: "tenant", header: t("colTenant"), accessorKey: "label", cell: ({ row: { original: r } }) => (
          <span>
            <span style={{ fontWeight: 600, color: K.ink2 }}>{r.label}</span>
            <span style={{ color: K.muted2, fontSize: TYPE.caption, marginLeft: SPACE.xs }}>{t("models", r.models.size)}</span>
          </span>
        ) },
        cc<TenantRow>("cost", t("colCost"), (r) => r.cost, (r) => formatUsd(r.cost), { right: true, mono: true, weight: 600 }),
        cc<TenantRow>("calls", t("colCalls"), (r) => r.calls, (r) => fmtInt(r.calls), { right: true }),
        cc<TenantRow>("tokens", t("colTokens"), (r) => r.tokens, (r) => fmtInt(r.tokens), { right: true }),
        cc<TenantRow>("perK", t("colPerKTok"), (r) => (r.tokens > 0 ? r.cost / r.tokens : 0),
          (r) => (r.tokens > 0 ? formatUsd((r.cost / r.tokens) * 1000, { form: "unit" }) : "—"), { right: true, mono: true, color: () => K.muted }),
        cc<TenantRow>("pass", t("colPass"), (r) => (r.okElig > 0 ? r.okCount / r.okElig : -1),
          (r) => (r.okElig > 0 ? pct(r.okCount / r.okElig) : "—"), { right: true }),
        { id: "fallback", header: t("colFallback"), accessorFn: (r) => (r.calls > 0 ? r.fallback / r.calls : -1), meta: { align: "right" },
          cell: ({ row: { original: r } }) => r.fallback > 0 ? (
            <LinkButton tone="inherit" onClick={() => onFallbackClick(r.tenantId, r.label)} title={t("viewFallback")}
              style={{ color: K.amber, textDecoration: "underline" }}>
              {pct(r.fallback / r.calls)}
            </LinkButton>
          ) : <span style={{ color: K.muted2 }}>{r.calls > 0 ? "0%" : "—"}</span> },
        ...accountsPresent.map((a) => cc<TenantRow>(`acct:${a}`, names.short(a), (r) => r.byAccount[a] ?? 0,
          (r) => (r.byAccount[a] ? formatUsd(r.byAccount[a]) : "—"),
          { right: true, mono: true, color: (r) => (r.byAccount[a] ? K.ink3 : K.muted2) })),
      ]}
    />
  );
}

// ── LLM tree — leaf + generic collapsible group (works for either grouping order) ────────────
// C4 polish (N1, S262): on a phone every row wraps its middle (name, calls, $/1K) and keeps the cost on the right
// (`minWidth: 0` + `flexShrink: 0`, never cut by the card's `overflow: hidden`); the indents shrink with the width.
const TREE_MID = {
  flex: "1 1 auto", minWidth: 0, display: "flex", flexWrap: "wrap", alignItems: "baseline", columnGap: SPACE.sm, rowGap: SPACE["2xs"],
} as const;
const TREE_COST = { flexShrink: 0, whiteSpace: "nowrap", marginLeft: "auto", fontFamily: mono } as const;

function StageLeaf({ b }: { b: Branch }) {
  const t = useT(COST);
  const { formatDateTime } = useFormat();
  const fbPct = b.call_count > 0 ? b.fallback_count / b.call_count : 0;
  const dir = useAwsAccounts();
  return (
    <div style={{
      display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: SPACE.sm, rowGap: SPACE.xs,
      padding: `${SPACE.sm} 0 ${SPACE.sm} min(${SPACE["5xl"]}, 8vw)`, borderBottom: `1px solid ${K.line2}`,
    }}>
      <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.ink, minWidth: "min(150px, 100%)", overflowWrap: "anywhere" }}>
        {b.stage}</span>
      <Badge tone={ROLE_COLOR[b.role] ?? "neutral"}>{b.role}</Badge>
      <AcctDot account={acctKey(b, dir)} />
      <span style={{ fontSize: TYPE.caption, color: K.muted2, minWidth: 110 }}>{b.tenant_label}</span>
      <span style={{ fontSize: TYPE.caption, color: K.muted, minWidth: 60 }}>{fmtInt(b.call_count)}</span>
      <span style={{ fontSize: TYPE.caption, color: K.ink2, minWidth: 84, fontFamily: mono, whiteSpace: "nowrap" }}>
        {formatUsd(b.total_cost_usd)}</span>
      <span style={{ fontSize: TYPE.caption, minWidth: 120 }}><QualityCell b={b} /></span>
      {b.fallback_count > 0 && <Badge tone="warning">{t("fbBadge", Math.round(fbPct * 100))}</Badge>}
      {b.truncated_count > 0 && <Badge tone="danger">{t("truncBadge", b.truncated_count)}</Badge>}
      <span style={{ fontSize: TYPE.caption, color: K.muted2, marginLeft: "auto" }}>
        {formatDateTime(b.last_call_at)}
      </span>
    </div>
  );
}

// mid-level node (model within account, or account within tenant, etc.)
function SubNode({ label, sublabel, branches, indent, dotColor }: {
  label: string; sublabel?: string; branches: Branch[]; indent: number; dotColor?: string;
}) {
  const t = useT(COST);
  const [open, setOpen] = useState(false);
  const cost = branches.reduce((s, b) => s + b.total_cost_usd, 0);
  const calls = branches.reduce((s, b) => s + b.call_count, 0);
  const tok = branches.reduce((s, b) => s + b.tokens_in_total + b.tokens_out_total, 0);
  const perK = tok > 0 ? (cost / tok) * 1000 : 0;
  return (
    <div>
      <Pressable aria-expanded={open} onClick={() => setOpen(o => !o)} style={{
        display: "flex", alignItems: "center", gap: SPACE.sm, width: "100%", minWidth: 0,
        padding: `${SPACE.sm} 0 ${SPACE.sm} min(${indent}px, 4vw)`, background: "none", border: "none", cursor: "pointer",
        borderBottom: `1px solid ${K.line2}`, textAlign: "left",
      }}>
        {open ? <ChevronDown size={14} color={K.muted} style={{ flexShrink: 0 }} />
          : <ChevronRight size={14} color={K.muted} style={{ flexShrink: 0 }} />}
        {dotColor && <span style={{ width: 8, height: 8, borderRadius: "50%", background: dotColor, flexShrink: 0 }} />}
        <span style={TREE_MID}>
          <span style={{ fontFamily: mono, fontSize: TYPE.small, color: K.ink2, fontWeight: 600, overflowWrap: "anywhere" }}>
            {label}</span>
          {sublabel && <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>{sublabel}</span>}
          <span style={{ fontSize: TYPE.caption, color: K.muted2, whiteSpace: "nowrap" }}>{t("calls", fmtInt(calls))}</span>
          {tok > 0 && (
            <span style={{ fontSize: TYPE.caption, color: K.muted2, fontFamily: mono, whiteSpace: "nowrap" }}>
              {t("perK", formatUsd(perK, { form: "unit" }))}</span>
          )}
        </span>
        <span data-testid="cost-tree-node-cost" style={{ ...TREE_COST, fontSize: TYPE.caption, color: K.ink3 }}>{formatUsd(cost)}</span>
      </Pressable>
      {open && branches.map((b, i) => <StageLeaf key={`${b.stage}-${b.tenant_label}-${b.account}-${i}`} b={b} />)}
    </div>
  );
}

// top-level card group (account, or tenant, depending on the toggle)
function TopGroup({ label, sublabel, dotColor, branches, groupBy }: {
  label: string; sublabel: string; dotColor: string; branches: Branch[];
  groupBy: "account" | "tenant";
}) {
  const [open, setOpen] = useState(true);
  const t = useT(COST);
  const names = useAcctNames();
  const dir = useAwsAccounts();
  const cost = branches.reduce((s, b) => s + b.total_cost_usd, 0);
  const calls = branches.reduce((s, b) => s + b.call_count, 0);
  // second-level key: if grouped by account -> break down by model; if by tenant -> by account
  const sub = useMemo(() => {
    const m = new Map<string, Branch[]>();
    for (const b of branches) {
      const k = groupBy === "account" ? b.model : acctKey(b, dir);
      if (!m.has(k)) m.set(k, []);
      m.get(k)!.push(b);
    }
    return m;
  }, [branches, groupBy, dir]);
  return (
    <Section padded={false} style={{ overflow: "hidden" }}>
      <Pressable aria-expanded={open} onClick={() => setOpen(o => !o)} style={{
        display: "flex", alignItems: "center", gap: SPACE.sm, width: "100%", minWidth: 0,
        padding: `${SPACE.md} min(${SPACE.lg}, 4vw)`, background: "none", border: "none", cursor: "pointer", textAlign: "left",
      }}>
        {open ? <ChevronDown size={15} color={K.ink} style={{ flexShrink: 0 }} />
          : <ChevronRight size={15} color={K.ink} style={{ flexShrink: 0 }} />}
        {dotColor && <span style={{ width: 9, height: 9, borderRadius: "50%", background: dotColor, flexShrink: 0 }} />}
        <span style={TREE_MID}>
          <span style={{ fontFamily: serif, fontSize: TYPE.body, color: K.ink, fontWeight: 500, overflowWrap: "anywhere" }}>
            {label}</span>
          <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>
            {t("groupSub", sublabel, fmtInt(calls), sub.size, groupBy === "account")}</span>
        </span>
        <span data-testid="cost-tree-group-cost" style={{ ...TREE_COST, fontSize: TYPE.small, color: K.ink2, fontWeight: 600 }}>
          {formatUsd(cost)}</span>
      </Pressable>
      {open && (
        <div style={{ padding: `0 min(${SPACE.lg}, 4vw) ${SPACE.sm}` }}>
          {[...sub.entries()].map(([k, bs]) => (
            <SubNode
              key={k}
              label={groupBy === "account" ? k : names.short(k)}
              dotColor={groupBy === "tenant" ? ACCOUNT_COLOR[k] : undefined}
              branches={bs}
              indent={38}
            />
          ))}
        </div>
      )}
    </Section>
  );
}

// ── Overview: horizontal bar ─────────────────────────────────────────────────

function Bar({ rows, total, colorOf }: {
  rows: { key: string; label: string; cost: number }[]; total: number; colorOf: (k: string) => string;
}) {
  const t = useT(COST);
  if (rows.length === 0) return <div style={{ color: K.muted2, fontSize: TYPE.small }}>{t("noSpendYet")}</div>;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      {rows.map(r => {
        const w = total > 0 ? (r.cost / total) * 100 : 0;
        return (
          <div key={r.key}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: TYPE.caption, marginBottom: SPACE.xs }}>
              <span style={{ color: K.ink2 }}>{r.label}</span>
              <span style={{ fontFamily: mono, color: K.ink3 }}>{formatUsd(r.cost)} <span style={{ color: K.muted2 }}>({Math.round(w)}%)</span></span>
            </div>
            <div style={{ height: 8, background: K.line2, borderRadius: 999, overflow: "hidden" }}>
              <div style={{ width: `${w}%`, height: "100%", background: colorOf(r.key), borderRadius: 999 }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ── Fallback drill-down modal (AA-622) ───────────────────────────────────────
// Opened from a fallback% figure; fetches the actual calls that fell back
// (fallback_used=true) for the current tenant/day filter so admin can see which
// stage/model/account rotated and when — the "why is fallback high" answer.

function FallbackModal({ tenantId, tenantLabel, rangeQs, rangeLabel, onClose }: {
  tenantId: string | null; tenantLabel: string | null; rangeQs: string; rangeLabel: string; onClose: () => void;
}) {
  const t = useT(COST);
  const { formatDateTime } = useFormat();
  const [calls, setCalls] = useState<CallRow[] | null>(null);
  const [err, setErr] = useState("");
  const dir = useAwsAccounts();
  useEffect(() => {
    const qs = new URLSearchParams(rangeQs);
    qs.set("fallback_used", "true");
    qs.set("limit", "200");
    if (tenantId) qs.set("tenant_id", tenantId);
    fetch(`/api/admin/llm-usage/calls?${qs.toString()}`)
      .then(r => r.ok ? r.json() : Promise.reject(r.status))
      .then(d => setCalls(d.calls))
      .catch(() => setErr(t("loadFallbackError")));
  }, [tenantId, rangeQs, t]);
  return (
    <Modal
      open
      onClose={onClose}
      width={920}
      title={
        <div>
          <div style={{ fontFamily: serif, fontSize: TYPE.h3, color: K.ink, fontWeight: 500 }}>{t("fallbackCalls")}</div>
          <div style={{ fontSize: TYPE.caption, color: K.muted2, fontWeight: 400 }}>
            {tenantLabel ? t("tenantIs", tenantLabel) : t("allTenants")} · {rangeLabel} · {t("fallbackSub")}
          </div>
        </div>
      }
      ariaLabel={t("fallbackCalls")}
      footer={<Button size="sm" variant="ghost" onClick={onClose}>{t("close")}</Button>}
    >
      {err && <div style={{ color: K.danger, fontSize: TYPE.small, padding: SPACE.xl }}>{err}</div>}
      {!err && calls == null && <LoadingScreen message={t("loadingFallback")} />}
      {!err && calls != null && calls.length === 0 && (
        <div style={{ color: K.muted, fontSize: TYPE.small, padding: SPACE["2xl"], textAlign: "center" }}>{t("noFallback")}</div>
      )}
      {!err && calls != null && calls.length > 0 && (
        <DataTable<CallRow>
          tableId="cost-fallback-calls"
          data={calls}
          getRowId={(c) => c.id}
          searchable={false}
          paginate={false}
          compact
          maxBodyHeight="60vh"
          columns={[
            cc<CallRow>("when", t("colWhen"), (c) => c.created_at ?? "", (c) => formatDateTime(c.created_at), { color: () => K.muted }),
            cc<CallRow>("stage", t("colStage"), (c) => c.stage, (c) => c.stage, { mono: true }),
            cc<CallRow>("model", t("colModel"), (c) => c.model, (c) => c.model, { mono: true }),
            { id: "account", header: t("colAccount"), accessorFn: (c) => c.account ?? "",
              cell: ({ row: { original: c } }) => <AcctDot account={acctKey({ account: c.account ?? "unknown", provider: c.provider ?? "" }, dir)} /> },
            cc<CallRow>("cost", t("colCost"), (c) => c.cost_usd ?? 0, (c) => formatUsd(c.cost_usd, { form: "unit" }), { right: true, mono: true }),
            cc<CallRow>("stop", t("colStop"), (c) => c.stop_reason ?? "", (c) => c.stop_reason ?? "—", { color: () => K.muted2 }),
          ]}
        />
      )}
    </Modal>
  );
}

// ═══════════════════════ PAGE ═══════════════════════════════════════════════

const TABS = [
  { key: "overview", label: "tabOverview" }, { key: SPEND_TAB, label: "tabSpend" }, { key: "aws", label: "tabAws" },
  ...MONTH_VIEW_TAB_ITEMS,   // By app, Monthly bills, Statement (AA-1197 slice 3)
] as const;
const VIEW_LABEL: Record<SpendView, "tabLlm" | "tabDfs" | "tabJev"> = { llm: "tabLlm", dfs: "tabDfs", jev: "tabJev" };

/** Rewrite one query parameter in the address bar without a navigation (the page keeps its state). */
function setParam(name: string, value: string | null): void {
  try {
    const url = new URL(window.location.href);
    if (value == null) url.searchParams.delete(name);
    else url.searchParams.set(name, value);
    window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
  } catch {
    /* the address bar is a convenience */
  }
}

export default function CostOperationsPage() {
  // useSearchParams() needs a Suspense boundary in the App Router.
  return (
    <Suspense fallback={null}>
      <CostOperationsRouter />
    </Suspense>
  );
}

/** A retired tab's link goes to its new page (replace: no history entry for the old URL); any other renders. */
function CostOperationsRouter() {
  const router = useRouter();
  const target = retiredTabTarget(RETIRED_COST_OPS_TABS, useSearchParams().get("tab"));
  useEffect(() => {
    if (target) router.replace(target);
  }, [target, router]);
  return target ? null : <CostOperationsInner />;
}

function CostOperationsInner() {
  const t = useT(COST);
  const { formatDate, formatDateTime } = useFormat();
  const names = useAcctNames();
  const dir = useAwsAccounts();
  const params = useSearchParams();
  const wanted = params.get("tab");
  const [days, setDays] = useState(30);
  const [tab, setTabState] = useState<string>(() => (TABS.some(x => x.key === wanted) ? wanted! : "overview"));
  const [view, setViewState] = useState<SpendView>(() => parseSpendView(params.get("view")));
  const setTab = (k: string) => {
    setTabState(k);
    setParam("tab", k === "overview" ? null : k);
    setParam("view", k === SPEND_TAB && view !== "llm" ? view : null);
  };
  const setView = (v: SpendView) => {
    setViewState(v);
    setParam("view", v === "llm" ? null : v);
  };
  // The Jev view and the By app tab load their own data (the page's spend fetch, its loading and error states, its
  // day window and its tenant / account filters do not apply).
  const jevView = tab === SPEND_TAB && view === "jev";
  const ownView = isMonthView(tab);   // By app and Monthly bills: a month view of their own
  const selfLoading = jevView || ownView;
  const tabs = useMemo(() => TABS.map(x => ({ key: x.key, label: t(x.label) })), [t]);
  const [branches, setBranches] = useState<Branch[] | null>(null);
  const [dfs, setDfs] = useState<{ summary: DfsSummary; branches: DfsBranch[] } | null>(null);
  const [countries, setCountries] = useState<DfsCountry[] | null>(null);
  const [daily, setDaily] = useState<DailyPoint[] | null>(null);
  const [configs, setConfigs] = useState<StageConfig[] | null>(null);
  const [dfsBalance, setDfsBalance] = useState<DfsBalance | null>(null);  // AA-627
  const [costExplorer, setCostExplorer] = useState<CostExplorerData | null>(null);  // AA-623
  const [ceChecking, setCeChecking] = useState(false);  // AA-623 — manual "Refresh from AWS" in flight
  const [ceCheckMsg, setCeCheckMsg] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  // filters (apply to LLM + DFS)
  const [tenantFilter, setTenantFilter] = useState<string | null>(null);
  const [acctFilter, setAcctFilter] = useState<string | null>(null);
  const [groupBy, setGroupBy] = useState<"account" | "tenant">("tenant");
  // AA-622 fallback drill-down: {tenantId, label} when open (tenantId null = all tenants)
  const [fbModal, setFbModal] = useState<{ tenantId: string | null; label: string | null } | null>(null);

  // AA-601 part B — recharts stroke/fill are SVG attributes; resolve the theme colours to concrete
  // values for portability (Chromium resolves var() in SVG attrs, other engines/exports do not).
  const chart = useChartColors({
    gold: "--aa-gold", green: "--aa-green", line: "--aa-line", line2: "--aa-line2", muted: "--aa-muted",
  });

  // One time window for the whole page (LLM, DFS, trend, fallback drill-down AND Cost Explorer):
  // a rolling preset, or a custom from/to date range (UTC calendar days, "to" inclusive) — e.g.
  // "from the day X shipped". Both sides of the AWS-actual vs estimated comparison use it.
  // `days` of a custom window = its start to today (the Jev summary takes a rolling day count), set when applied.
  const [custom, setCustom] = useState<{ start: string; end: string; days: number } | null>(null);
  const [draftStart, setDraftStart] = useState("");
  const [draftEnd, setDraftEnd] = useState("");
  const rangeQs = custom ? `start=${custom.start}&end=${custom.end}` : `days=${days}`;
  const rangeLabel = custom ? `${custom.start} → ${custom.end}` : t("lastDays", days);
  const windowDays = custom ? custom.days : days;
  // Days the window spans (a custom window: start to end, inclusive), for the DFS runs time match (max 31 days).
  const windowSpanDays = custom
    ? Math.round((Date.parse(`${custom.end}T00:00:00Z`) - Date.parse(`${custom.start}T00:00:00Z`)) / 86400000) + 1
    : days;
  const applyCustom = () => {
    if (!draftStart) return;
    const end = draftEnd || new Date().toISOString().slice(0, 10);
    if (draftStart > end) return;
    const sinceStart = Math.ceil((Date.now() - new Date(`${draftStart}T00:00:00Z`).getTime()) / 86400000);
    setCustom({ start: draftStart, end, days: Math.max(1, sinceStart) });
  };

  const load = useCallback((qs: string) => {
    setLoading(true);
    Promise.all([
      fetch(`/api/admin/llm-usage/tree?${qs}`).then(r => r.ok ? r.json() : Promise.reject(r.status)),
      fetch(`/api/admin/dfs-usage?${qs}`).then(r => r.ok ? r.json() : Promise.reject(r.status)),
      fetch(`/api/admin/dfs-usage/by-country?${qs}`).then(r => r.ok ? r.json() : Promise.reject(r.status)),
      fetch(`/api/admin/spend/daily?${qs}`).then(r => r.ok ? r.json() : Promise.reject(r.status)),
      fetch(`/api/admin/llm-config`).then(r => r.ok ? r.json() : Promise.reject(r.status)),
      // AA-627 — latest stored DFS balance (reads the daily snapshot, never a live DFS call).
      // Tolerate failure (older deploys / empty table) so the whole page still loads.
      fetch(`/api/admin/dfs-balance`).then(r => r.ok ? r.json() : null).catch(() => null),
      // AA-623 — stored AWS Cost Explorer days for the same window (reads only, never a live CE
      // call on page load — CE pricing costs ~$0.01/request). Same tolerate-failure pattern as dfs-balance.
      fetch(`/api/admin/cost-explorer?${qs}`).then(r => r.ok ? r.json() : null).catch(() => null),
    ])
      .then(([tree, dfsData, byCountry, dailyData, cfg, balance, ce]) => {
        setBranches(tree.branches);
        setDfs({ summary: dfsData.summary, branches: dfsData.branches });
        setCountries(byCountry.countries);
        setDaily(dailyData.points);
        setConfigs(cfg.stages);
        setDfsBalance(balance ?? null);
        setCostExplorer(ce ?? null);
        setError("");
      })
      .catch(() => setError(t("loadError")))
      .finally(() => setLoading(false));
  }, [t]);

  // AA-623 — manually trigger a fresh AWS Cost Explorer fetch (admin-secret gated on the BFF
  // proxy), then reload the stored snapshot. Mirrors the loading-flag + inline-message pattern
  // other admin pages use for POST actions (e.g. brand/page.tsx's activate button).
  const runCostExplorerCheck = useCallback(() => {
    setCeChecking(true);
    setCeCheckMsg("");
    fetch(`/api/admin/cost-explorer/check?${rangeQs}`, { method: "POST" })
      .then(r => r.ok ? r.json() : Promise.reject(r.status))
      .then((result: { row_count: number; errors: Record<string, string> }) => {
        const errCount = Object.keys(result.errors || {}).length;
        setCeCheckMsg(
          errCount > 0
            ? t("ceFetchedErrors", result.row_count, errCount)
            : t("ceFetched", result.row_count)
        );
        return fetch(`/api/admin/cost-explorer?${rangeQs}`).then(r => r.ok ? r.json() : null).catch(() => null);
      })
      .then((ce) => setCostExplorer(ce ?? null))
      .catch(() => setCeCheckMsg(t("ceRefreshFailed")))
      .finally(() => setCeChecking(false));
  }, [rangeQs, t]);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- initial + range-change fetch, same pattern as every admin page
  useEffect(() => { load(rangeQs); }, [rangeQs, load]);

  const allBranches = useMemo(() => branches ?? [], [branches]);
  const allDfs = useMemo(() => dfs?.branches ?? [], [dfs]);

  // tenant options built from BOTH sources so a DFS-only tenant still appears
  const tenantOptions = useMemo(() => {
    const m = new Map<string, string>();
    for (const b of allBranches) m.set(tenantKey(b), b.tenant_label);
    for (const b of allDfs) m.set(tenantKey(b), b.tenant_label);
    return [...m.entries()].map(([key, label]) => ({ key, label })).sort((a, b) => a.label.localeCompare(b.label));
  }, [allBranches, allDfs]);
  const acctOptions = useMemo(
    () => accountBuckets(dir).filter(a => allBranches.some(b => acctKey(b, dir) === a)), [allBranches, dir]);

  // filtered views
  const llm = useMemo(() => allBranches.filter(b =>
    (!tenantFilter || tenantKey(b) === tenantFilter) && (!acctFilter || acctKey(b, dir) === acctFilter)
  ), [allBranches, tenantFilter, acctFilter, dir]);
  const dfsRows = useMemo(() => allDfs.filter(b =>
    !tenantFilter || tenantKey(b) === tenantFilter
  ), [allDfs, tenantFilter]);

  // aggregates (respect filters)
  const llmCost = llm.reduce((s, b) => s + b.total_cost_usd, 0);
  const llmCalls = llm.reduce((s, b) => s + b.call_count, 0);
  const llmTokens = llm.reduce((s, b) => s + b.tokens_in_total + b.tokens_out_total, 0);
  const llmFallback = llm.reduce((s, b) => s + b.fallback_count, 0);
  const llmTruncated = llm.reduce((s, b) => s + b.truncated_count, 0);
  const okElig = llm.reduce((s, b) => s + b.ok_eligible_count, 0);
  const okCount = llm.reduce((s, b) => s + b.ok_count, 0);
  const dfsCost = dfsRows.reduce((s, b) => s + b.total_cost_usd, 0);
  const dfsCalls = dfsRows.reduce((s, b) => s + b.call_count, 0);
  const dfsLive = dfsRows.reduce((s, b) => s + b.live_count, 0);
  const dfsCacheHits = dfsRows.reduce((s, b) => s + b.cache_hit_count, 0);
  const dfsCacheRate = dfsCalls > 0 ? dfsCacheHits / dfsCalls : null;
  const totalSpend = llmCost + dfsCost;

  // Overview breakdowns
  const spendByAccount = useMemo(() => {
    const m = new Map<string, number>();
    for (const b of llm) { const ak = acctKey(b, dir); m.set(ak, (m.get(ak) ?? 0) + b.total_cost_usd); }
    const rows = [...m.entries()].map(([key, cost]) => ({ key, label: names.long(key), cost }));
    if (dfsCost > 0) rows.push({ key: "dfs", label: t("dfsThirdParty"), cost: dfsCost });
    return rows.sort((a, b) => b.cost - a.cost);
  }, [llm, dfsCost, names, t, dir]);
  // AA-623 — Cost Explorer per account, Bedrock vs infra, next to the token estimate for the same
  // account. Only Bedrock-on-AWS estimate is comparable: OpenAI/legacy rows never hit an AWS bill.
  const ceByAccount = useMemo(() => {
    const estByAcct = new Map<string, number>();
    for (const b of allBranches) {
      const k = acctKey(b, dir);
      estByAcct.set(k, (estByAcct.get(k) ?? 0) + b.total_cost_usd);
    }
    return (costExplorer?.accounts ?? []).map(a => {
      const key = ceKey(a);
      // The account ID with its role; the retired account without its ID (AA-998); an unresolved key its raw ID.
      const label = a.account_key ? names.label(a.account_key) : a.account_id;
      return { ...a, key, label, estimated: estByAcct.get(key) ?? 0 };
    });
  }, [costExplorer, allBranches, names, dir]);
  const bedrockEstimated = ceByAccount.reduce((s, r) => s + r.estimated, 0);
  const ceTopServices = useMemo(() => (costExplorer?.services ?? []).slice(0, 10), [costExplorer]);
  // Stored CE days only cover windows someone clicked "Refresh from AWS" for — flag gaps.
  const ceGap = useMemo(() => {
    if (!costExplorer?.has_data || !costExplorer.covered_from || !costExplorer.covered_to) return null;
    const lastWanted = new Date(new Date(costExplorer.period_end_exclusive).getTime() - 86400000).toISOString().slice(0, 10);
    const missingStart = costExplorer.covered_from > costExplorer.period_start;
    // CE finalizes a day ~24h late, so the day before the latest fetch is the most we can expect.
    const dayBeforeFetch = costExplorer.fetched_at
      ? new Date(new Date(costExplorer.fetched_at).getTime() - 86400000).toISOString().slice(0, 10)
      : lastWanted;
    const missingEnd = costExplorer.covered_to < (lastWanted < dayBeforeFetch ? lastWanted : dayBeforeFetch);
    return missingStart || missingEnd ? `${costExplorer.covered_from} → ${costExplorer.covered_to}` : null;
  }, [costExplorer]);
  const spendByTenant = useMemo(() => {
    const m = new Map<string, { label: string; cost: number }>();
    for (const b of llm) { const k = tenantKey(b); const c = m.get(k) ?? { label: b.tenant_label, cost: 0 }; c.cost += b.total_cost_usd; m.set(k, c); }
    for (const b of dfsRows) { const k = tenantKey(b); const c = m.get(k) ?? { label: b.tenant_label, cost: 0 }; c.cost += b.total_cost_usd; m.set(k, c); }
    return [...m.entries()].map(([key, v]) => ({ key, label: v.label, cost: v.cost })).sort((a, b) => b.cost - a.cost);
  }, [llm, dfsRows]);
  const stageRanking = useMemo(() => {
    const m = new Map<string, { cost: number; calls: number }>();
    for (const b of llm) { const c = m.get(b.stage) ?? { cost: 0, calls: 0 }; c.cost += b.total_cost_usd; c.calls += b.call_count; m.set(b.stage, c); }
    return [...m.entries()].map(([stage, v]) => ({ stage, ...v })).sort((a, b) => b.cost - a.cost).slice(0, 10);
  }, [llm]);

  // LLM tree grouped by the toggle
  const llmTree = useMemo(() => {
    const m = new Map<string, Branch[]>();
    for (const b of llm) {
      const k = groupBy === "account" ? acctKey(b, dir) : tenantKey(b);
      if (!m.has(k)) m.set(k, []);
      m.get(k)!.push(b);
    }
    // sort groups by cost desc
    return [...m.entries()].sort((a, b) =>
      b[1].reduce((s, x) => s + x.total_cost_usd, 0) - a[1].reduce((s, x) => s + x.total_cost_usd, 0));
  }, [llm, groupBy, dir]);

  const trend = useMemo(() => {
    const m = new Map<string, { day: string; llm: number; dfs: number }>();
    for (const p of daily ?? []) { const row = m.get(p.day) ?? { day: p.day, llm: 0, dfs: 0 }; row[p.source] = p.cost_usd; m.set(p.day, row); }
    return [...m.values()].sort((a, b) => a.day.localeCompare(b.day)).map(r => ({ ...r, label: r.day.slice(5) }));
  }, [daily]);

  // DFS per-tenant + per-endpoint tables
  const dfsByTenant = useMemo(() => {
    const m = new Map<string, { label: string; cost: number; calls: number; live: number; cache: number; kw: number }>();
    for (const b of dfsRows) {
      const k = tenantKey(b); const r = m.get(k) ?? { label: b.tenant_label, cost: 0, calls: 0, live: 0, cache: 0, kw: 0 };
      r.cost += b.total_cost_usd; r.calls += b.call_count; r.live += b.live_count; r.cache += b.cache_hit_count; r.kw += b.keywords_total;
      m.set(k, r);
    }
    return [...m.values()].sort((a, b) => b.cost - a.cost);
  }, [dfsRows]);

  const tenantLabelOf = (k: string | null) => k == null ? null : (tenantOptions.find(t => t.key === k)?.label ?? k);
  const filterActive = tenantFilter || acctFilter;

  return (
      <PageFrame>
        <PageHeader
          title={t("title")}
          description={t("description")}
          actions={ownView ? undefined :
            <>
              {DAY_OPTIONS.map(d => (
                <Button key={d} size="sm" variant={!custom && days === d ? "primary" : "secondary"}
                     onClick={() => { setCustom(null); setDays(d); }}>{t("days", d)}</Button>
              ))}
              <span style={{ width: 1, height: 20, background: K.line, margin: `0 ${SPACE.xs}` }} />
              <DateField value={draftStart} onChange={setDraftStart} aria-label={t("fromUtc")}
                     style={{ ...DATE_INPUT, borderColor: custom ? K.ink3 : K.line }} />
              <span style={{ fontSize: TYPE.caption, color: K.muted }}>→</span>
              <DateField value={draftEnd} onChange={setDraftEnd} aria-label={t("toUtc")}
                     style={{ ...DATE_INPUT, borderColor: custom ? K.ink3 : K.line }} />
              <Button size="sm" variant={custom ? "primary" : "secondary"} onClick={applyCustom}
                   disabled={!draftStart || (!!draftEnd && draftStart > draftEnd)}>{t("apply")}</Button>
            </>
          }
        />

        <BudgetHealthStrip />

        {/* Filters — tenant + account, apply to every tab but By app (a month view of its own) */}
        {!ownView && <Section style={{ marginBottom: SPACE.lg }} bodyStyle={{ padding: `${SPACE.md} ${SPACE.lg}` }}>
          {/* S262 C4 (live finding F1): every part may wrap and shrink, so the account chips never push the page
              sideways on a phone (the row measured 747 px at 390). */}
          <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.lg, alignItems: "center", minWidth: 0 }}>
            <div style={{ display: "flex", gap: SPACE.xs, alignItems: "center", minWidth: 0, maxWidth: "100%" }}>
              <Building2 size={14} color={K.muted} style={{ flexShrink: 0 }} />
              <span style={{ fontSize: TYPE.caption, color: K.muted, marginRight: SPACE.xs }}>{t("tenant")}</span>
              <Select aria-label={t("tenant")} value={tenantFilter ?? ""} onChange={e => setTenantFilter(e.target.value || null)}
                style={{ fontSize: TYPE.small, padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: 7, border: `1px solid ${K.line}`, background: K.card, color: K.ink2, fontFamily: sans, cursor: "pointer", minWidth: 0, maxWidth: "100%" }}>
                <option value="">{t("allTenants")}</option>
                {tenantOptions.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}
              </Select>
            </div>
            <div data-testid="cost-ops-account-filter"
              style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs, alignItems: "center", minWidth: 0, maxWidth: "100%" }}>
              <span style={{ fontSize: TYPE.caption, color: K.muted, marginRight: SPACE["2xs"] }}>{t("account")}</span>
              <Button size="sm" variant={acctFilter === null ? "primary" : "secondary"} onClick={() => setAcctFilter(null)}>{t("all")}</Button>
              {acctOptions.map(a => (
                <Button key={a} size="sm" variant={acctFilter === a ? "primary" : "secondary"} onClick={() => setAcctFilter(a)}>{names.short(a)}</Button>
              ))}
            </div>
            {filterActive && (
              <Button size="sm" variant="ghost" onClick={() => { setTenantFilter(null); setAcctFilter(null); }}>{t("clear")}</Button>
            )}
          </div>
        </Section>}

        <div style={{ marginBottom: space(5) }}>
          <Tabs tabs={tabs} active={tab} onChange={setTab} />
        </div>

        {/* AA-627 — low DFS balance banner (all tabs). The daily check writes the snapshot; this
            reflects the latest stored value, not a live call. */}
        {dfsBalance?.has_data && dfsBalance.below_threshold && (
          <Section style={{ marginBottom: SPACE.lg, background: K.dangerTint, border: `1px solid ${K.danger}` }} bodyStyle={{ padding: `${SPACE.md} ${SPACE.lg}` }}>
            <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, color: K.danger, fontSize: TYPE.body, fontWeight: 600 }}>
              <AlertTriangle size={16} style={{ flexShrink: 0 }} />
              <span>
                {t("dfsLowA", formatUsd(dfsBalance.balance_usd ?? 0), formatUsd(dfsBalance.threshold_usd))}
                {dfsBalance.fetched_at && (
                  <span style={{ fontWeight: 400, color: K.muted, marginLeft: SPACE.xs }}>
                    {t("asOf", formatDateTime(dfsBalance.fetched_at))}
                  </span>
                )}
              </span>
            </div>
          </Section>
        )}

        {/* AA-804 UI part 3 — AI & data spend: one view per paid source. AA-1310: TripPlanner's caps are on AI gateway ›
            Budgets; its daily cap is a line of the strip above. */}
        {tab === SPEND_TAB && (
          <div data-testid="cost-spend-tab" style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.md,
            marginBottom: SPACE.lg }}>
            <SegmentedControl label={t("spendView")} value={view} onChange={setView} testId="cost-spend-view"
              options={SPEND_VIEWS.map((v) => ({ value: v, label: t(VIEW_LABEL[v]) }))} />
          </div>
        )}

        {/* AA-665 C1 — Jev spend and credit from the Jev Decisions endpoints; the page's window (max 90 days) applies. */}
        {jevView && <JevPanel days={windowDays} />}

        {/* AA-1039 R6 slice 3 — the "Cost per app" page as By app; AA-1197 Monthly bills (their own month pickers). */}
        <MonthView tab={tab} onOpenSpend={() => setTab(SPEND_TAB)} />

        {!selfLoading && loading && <LoadingScreen message={t("loadingSpend")} />}
        {!selfLoading && !loading && error && (
          <Section bodyStyle={{ textAlign: "center", padding: SPACE["3xl"] }}>
            <div style={{ color: K.danger, marginBottom: SPACE.md }}>{error}</div>
            <Button variant="secondary" onClick={() => load(rangeQs)}>{t("retry")}</Button>
          </Section>
        )}

        {!selfLoading && !loading && !error && (
          <>
            {/* ═══════════ OVERVIEW ═══════════ */}
            {tab === "overview" && (
              <>
                {/* AA-665 C3 — this month's forecast vs budget (its own fetch; the date window does not apply). */}
                <ForecastPanel />
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 180px), 1fr))", gap: SPACE.md, marginBottom: space(5) }}>
                  <KpiTile label={t("totalSpend")} value={formatUsd(totalSpend, { form: "whole" })} hint={t("totalSpendSub", rangeLabel, !!filterActive)} icon={<Wallet size={16} />} />
                  <KpiTile label={t("llmCost")} value={formatUsd(llmCost, { form: "whole" })} hint={t("callsTok", fmtInt(llmCalls), fmtInt(llmTokens))} icon={<Cpu size={16} />} />
                  <KpiTile label={t("dfsCostLong")} value={formatUsd(dfsCost, { form: "whole" })} hint={t("callsCache", fmtInt(dfsCalls), pct(dfsCacheRate))} hintTone="success" icon={<Search size={16} />} />
                  <KpiTile label={t("tenantsActive")} value={fmtInt(spendByTenant.length)} hint={t("fbTrunc", fmtInt(llmFallback), fmtInt(llmTruncated))} icon={<Building2 size={16} />} />
                </div>

                <Section style={{ marginBottom: space(5) }}>
                  <Eyebrow>{t("trend")}</Eyebrow>
                  {trend.length === 0 ? (
                    <div style={{ color: K.muted2, fontSize: TYPE.small, padding: `${SPACE["2xl"]} 0`, textAlign: "center" }}>{t("noSpendIn", rangeLabel)}</div>
                  ) : (
                    <ResponsiveContainer width="100%" height={240}>
                      <AreaChart data={trend} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke={chart.line2} vertical={false} />
                        <XAxis dataKey="label" tick={{ fontSize: TYPE.caption, fill: chart.muted }} stroke={chart.line} />
                        <YAxis allowDecimals={false} tick={{ fontSize: TYPE.caption, fill: chart.muted }} stroke={chart.line} tickFormatter={(v) => formatUsd(v, { form: "whole", compact: true })} />
                        <Tooltip {...CHART_TOOLTIP} formatter={(v) => formatUsd(Number(v) || 0)} />
                        <Legend wrapperStyle={{ fontSize: TYPE.caption }} />
                        <Area type="monotone" dataKey="llm" name="LLM" stackId="1" stroke={chart.gold} fill={chart.gold} fillOpacity={0.33} />
                        <Area type="monotone" dataKey="dfs" name="DataForSEO" stackId="1" stroke={chart.green} fill={chart.green} fillOpacity={0.33} />
                      </AreaChart>
                    </ResponsiveContainer>
                  )}
                  <div style={{ fontSize: TYPE.caption, color: K.muted2, marginTop: SPACE.xs }}>{t("trendNote")}</div>
                </Section>

                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 320px), 1fr))", gap: space(5), marginBottom: space(5) }}>
                  <Section>
                    <Eyebrow>{t("spendByTenant")}</Eyebrow>
                    <Bar rows={spendByTenant} total={spendByTenant.reduce((s, r) => s + r.cost, 0)} colorOf={() => K.accent} />
                  </Section>
                  <Section>
                    <Eyebrow>{t("spendByAccount")}</Eyebrow>
                    <Bar rows={spendByAccount} total={totalSpend} colorOf={(k) => k === "dfs" ? K.success : (ACCOUNT_COLOR[k] ?? K.muted)} />
                  </Section>
                </div>

                <Section style={{ marginBottom: space(5) }}>
                  <Eyebrow>{t("topStages")}</Eyebrow>
                  {stageRanking.length === 0 ? (
                    <div style={{ color: K.muted2, fontSize: TYPE.small }}>{t("noLlmYet")}</div>
                  ) : (
                    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
                      {stageRanking.map(s => (
                        <div key={s.stage} style={{ display: "flex", alignItems: "center", gap: SPACE.sm, fontSize: TYPE.small }}>
                          <span style={{ fontFamily: mono, color: K.ink2, minWidth: 160 }}>{s.stage}</span>
                          <span style={{ color: K.muted2 }}>{t("calls", fmtInt(s.calls))}</span>
                          <span style={{ marginLeft: "auto", fontFamily: mono, color: K.ink3 }}>{formatUsd(s.cost)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </Section>

                <Section style={{ background: KX.sideBg, borderColor: KX.sidePanel }}>
                  <Eyebrow tone="onDark">{t("reconcile")}</Eyebrow>
                  <div style={{ fontSize: TYPE.small, color: KX.onDark, opacity: 0.75, lineHeight: 1.6 }}>
                    {t("reconcileA")} <code style={{ fontFamily: mono }}>llm_call_log</code> + <code style={{ fontFamily: mono }}>dfs_call_log</code>{" "}
                    {t("reconcileB")}<b>{names.name(LLM_ACCOUNT)}</b>{t("reconcileC")}{names.name(MAIN_ACCOUNT)}{t("reconcileD")}
                  </div>
                </Section>
              </>
            )}

            {/* ═══════════ AWS BILL (AA-665 C1: the AA-623 Cost Explorer panel, moved off the Overview) ═══════════ */}
            {tab === "aws" && (
              <>
                {/* AA-623 — AWS actual (Cost Explorer) vs estimated (token) reconciliation. Reads
                    the latest stored snapshot only (never a live CE call on page load — CE pricing
                    itself costs ~$0.01/request); "Refresh from AWS" triggers a fresh fetch on demand. */}
                <Section style={{ marginBottom: space(5) }}>
                  <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", marginBottom: SPACE.sm }}>
                    <Eyebrow style={{ marginBottom: 0 }}>{t("awsVsEst")}</Eyebrow>
                    <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm }}>
                      {ceCheckMsg && <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>{ceCheckMsg}</span>}
                      <WriteOnly>{/* AA-1127 C3: paid Cost Explorer call, hidden when read-only */}<Button size="sm"
                        variant="secondary" onClick={runCostExplorerCheck} disabled={ceChecking}>{ceChecking ? t("refreshing") : t("refreshAws")}</Button></WriteOnly>
                    </div>
                  </div>

                  {!costExplorer?.has_data ? (
                    <div style={{ color: K.muted2, fontSize: TYPE.small, padding: `${SPACE.lg} 0`, textAlign: "center" }}>
                      {t("noCeData", rangeLabel)}
                    </div>
                  ) : (
                    <>
                      {ceGap && (
                        <div style={{ fontSize: TYPE.caption, color: K.amber, marginBottom: SPACE.sm, display: "flex", alignItems: "center", gap: SPACE.xs }}>
                          <AlertTriangle size={13} style={{ flexShrink: 0 }} /> {t("ceGap", ceGap)}
                        </div>
                      )}
                      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: SPACE.md, marginBottom: SPACE.md }}>
                        <KpiTile
                          label={t("bedrockActual")}
                          value={formatUsd(costExplorer.bedrock_usd ?? 0, { form: "whole" })}
                          hint={costExplorer.fetched_at ? t("ceAsOf", formatDateTime(costExplorer.fetched_at)) : "CE"}
                         
                        />
                        <KpiTile
                          label={t("bedrockEstimated")}
                          value={formatUsd(bedrockEstimated, { form: "whole" })}
                          hint={t("bedrockEstSub", rangeLabel)}
                        />
                        <KpiTile
                          label={t("awsInfra")}
                          value={formatUsd((costExplorer.total_usd ?? 0) - (costExplorer.bedrock_usd ?? 0), { form: "whole" })}
                          hint={t("awsInfraSub", formatUsd(costExplorer.total_usd ?? 0))}
                        />
                      </div>
                      <DataTable<(typeof ceByAccount)[number]>
                        tableId="cost-ce-by-account"
                        data={ceByAccount}
                        getRowId={(r) => r.key}
                        searchable={false}
                        paginate={false}
                        compact
                        columns={[
                          cc("account", t("colAccount"), (r) => r.label, (r) => r.label),
                          cc("bedrock", t("colBedrockActual"), (r) => r.bedrock_usd ?? 0, (r) => formatUsd(r.bedrock_usd), { right: true, mono: true }),
                          cc("estimated", t("colBedrockEst"), (r) => r.estimated, (r) => formatUsd(r.estimated), { right: true, mono: true, color: () => K.muted }),
                          cc("infra", t("colInfra"), (r) => r.other_usd ?? 0, (r) => formatUsd(r.other_usd), { right: true, mono: true, color: () => K.muted }),
                          cc("total", t("colAccountTotal"), (r) => r.total_usd ?? 0, (r) => formatUsd(r.total_usd), { right: true, mono: true }),
                        ]}
                      />
                      {ceTopServices.length > 0 && (
                        <details style={{ marginTop: SPACE.sm }}>
                          <summary style={{ fontSize: TYPE.caption, color: K.muted, cursor: "pointer" }}>{t("topServices")}</summary>
                          <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, marginTop: SPACE.sm }}>
                            {ceTopServices.map(s => (
                              <div key={`${s.account_id}-${s.service}`} style={{ display: "flex", gap: SPACE.sm, fontSize: TYPE.caption }}>
                                <span style={{ color: K.muted2, minWidth: 44, fontFamily: mono }}>{ceName(s, names.name)}</span>
                                <span style={{ color: s.is_bedrock ? K.accentDeep : K.ink2 }}>{s.service}</span>
                                <span style={{ marginLeft: "auto", fontFamily: mono, color: K.ink3 }}>{formatUsd(s.amount_usd)}</span>
                              </div>
                            ))}
                          </div>
                        </details>
                      )}
                      <div style={{ fontSize: TYPE.caption, color: K.muted2, marginTop: SPACE.sm }}>
                        {t("ceNoteA")}{names.name(MAIN_ACCOUNT)}{t("ceNoteB")}
                      </div>
                    </>
                  )}
                </Section>

              </>
            )}

            {/* ═══════════ LLM ═══════════ */}
            {tab === SPEND_TAB && view === "llm" && (
              <>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 160px), 1fr))", gap: SPACE.md, marginBottom: SPACE.lg }}>
                  <KpiTile label={t("llmCost")} value={formatUsd(llmCost, { form: "whole" })} hint={filterActive ? t("filtered") : rangeLabel} />
                  <KpiTile label={t("colCalls")} value={fmtInt(llmCalls)} hint={t("tokens", fmtInt(llmTokens))} />
                  <KpiTile label={t("passRate")} value={okElig > 0 ? pct(okCount / okElig) : "—"} hint={okElig > 0 ? `${okCount}/${okElig}` : t("noSignal")} />
                  <div onClick={() => llmFallback > 0 && setFbModal({ tenantId: tenantFilter, label: tenantLabelOf(tenantFilter) })}
                       style={{ cursor: llmFallback > 0 ? "pointer" : "default" }} title={llmFallback > 0 ? t("viewFallbackCalls") : undefined}>
                    <KpiTile label={t("fallbackStat")} value={llmCalls > 0 ? pct(llmFallback / llmCalls) : "—"} hint={t("fallbackSubStat", fmtInt(llmFallback))} hintTone="warning" />
                  </div>
                  <KpiTile label={t("truncated")} value={llmCalls > 0 ? pct(llmTruncated / llmCalls) : "—"} hint={t("truncatedSub", fmtInt(llmTruncated))} hintTone="danger" />
                </div>

                <Section padded={false} style={{ marginBottom: SPACE.lg, overflow: "hidden" }}>
                  <div style={{ padding: `${SPACE.md} ${SPACE.lg}` }}><Eyebrow style={{ marginBottom: 0 }}>{t("spendByTenant")}{acctFilter ? ` · ${names.short(acctFilter)}` : ""}</Eyebrow></div>
                  <div style={{ padding: `0 ${SPACE.lg} ${SPACE.lg}` }}>
                    <TenantSpendTable branches={llm} onFallbackClick={(tid, label) => setFbModal({ tenantId: tid, label })} />
                  </div>
                </Section>

                <div style={{ display: "flex", gap: SPACE.xs, marginBottom: SPACE.md, alignItems: "center" }}>
                  <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("groupBy")}</span>
                  <Button size="sm" variant={groupBy === "tenant" ? "primary" : "secondary"} onClick={() => setGroupBy("tenant")}>{t("groupTenant")}</Button>
                  <Button size="sm" variant={groupBy === "account" ? "primary" : "secondary"} onClick={() => setGroupBy("account")}>{t("groupAccount")}</Button>
                </div>

                {llmTree.length === 0 ? (
                  <Section bodyStyle={{ textAlign: "center", padding: SPACE["3xl"] }}><div style={{ color: K.muted, fontSize: TYPE.small }}>{t("noLlmFilter")}</div></Section>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
                    {llmTree.map(([k, bs]) => {
                      const isAcct = groupBy === "account";
                      const label = isAcct ? names.long(k) : (bs[0]?.tenant_label ?? k);
                      const dot = isAcct ? (ACCOUNT_COLOR[k] ?? K.muted) : K.accent;
                      const sublabel = isAcct ? t("subAccount") : t("subTenant");
                      return <TopGroup key={k} label={label} sublabel={sublabel} dotColor={dot} branches={bs} groupBy={groupBy} />;
                    })}
                  </div>
                )}

                <Section style={{ marginTop: space(5) }}>
                  <Eyebrow>{t("modelConfig")}</Eyebrow>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 420px), 1fr))", gap: `${SPACE.xs} ${SPACE.xl}` }}>
                    {(configs ?? []).map(c => (
                      <div key={c.stage} style={{ display: "flex", alignItems: "center", gap: SPACE.sm, fontSize: TYPE.small, padding: `${SPACE.xs} 0`, borderBottom: `1px solid ${K.line2}` }}>
                        <span style={{ fontFamily: mono, color: K.ink2, minWidth: 150 }}>{c.stage}</span>
                        <Badge tone={ROLE_COLOR[c.role] ?? "neutral"}>{c.role}</Badge>
                        <span style={{ marginLeft: "auto", fontFamily: mono, color: K.ink3 }}>{c.model_id}{c.account_route ? ` · ${names.name(c.account_route)}` : ""}</span>
                      </div>
                    ))}
                  </div>
                </Section>
              </>
            )}

            {/* ═══════════ DFS ═══════════ */}
            {tab === SPEND_TAB && view === "dfs" && (
              <>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 150px), 1fr))", gap: SPACE.md, marginBottom: SPACE.lg }}>
                  {/* AA-627 — account balance (remaining), distinct from cost (spent). Latest daily snapshot. */}
                  <KpiTile
                    label={t("accountBalance")}
                    value={dfsBalance?.has_data ? formatUsd(dfsBalance.balance_usd ?? 0, { form: "whole" }) : "—"}
                    hint={dfsBalance?.has_data && dfsBalance.fetched_at
                      ? t("asOfDay", formatDate(dfsBalance.fetched_at))
                      : t("noReading")}
                    hintTone={dfsBalance?.below_threshold ? "danger" : "success"}
                  />
                  <KpiTile label={t("dfsCost")} value={formatUsd(dfsCost, { form: "whole" })} hint={filterActive ? t("filtered") : rangeLabel} hintTone="success" />
                  <KpiTile label={t("totalCalls")} value={fmtInt(dfsCalls)} />
                  <KpiTile label={t("liveCalls")} value={fmtInt(dfsLive)} hint={t("realHttp")} hintTone="warning" />
                  <KpiTile label={t("cacheHits")} value={fmtInt(dfsCacheHits)} />
                  <KpiTile label={t("cacheHitRate")} value={pct(dfsCacheRate)} hint={t("dfsAttributable")} />
                </div>

                {/* AA-665 C2 — DataForSEO spend by the job that made the calls (not tenant-filtered). */}
                <DfsRunsPanel rangeQs={rangeQs} rangeLabel={rangeLabel} windowDays={windowSpanDays} />

                <Section padded={false} style={{ overflow: "hidden", marginBottom: space(5) }}>
                  <div style={{ padding: `${SPACE.md} ${SPACE.lg}` }}><Eyebrow style={{ marginBottom: 0 }}>{t("spendByTenant")}</Eyebrow></div>
                  {dfsByTenant.length === 0 ? (
                    <div style={{ color: K.muted2, fontSize: TYPE.small, padding: `0 ${SPACE.lg} ${SPACE.xl}` }}>{t("noDfsFilter")}</div>
                  ) : (
                    <DataTable<(typeof dfsByTenant)[number] & { rowId: string }>
                      tableId="cost-dfs-by-tenant"
                      data={dfsByTenant.map((r, i) => ({ ...r, rowId: String(i) }))}
                      getRowId={(r) => r.rowId}
                      searchable={false}
                      paginate={false}
                      compact
                      columns={[
                        cc("tenant", t("colTenant"), (r) => r.label, (r) => r.label, { color: () => K.ink2, weight: 600 }),
                        cc("cost", t("colCost"), (r) => r.cost, (r) => formatUsd(r.cost), { right: true, mono: true, weight: 600 }),
                        cc("calls", t("colCalls"), (r) => r.calls, (r) => fmtInt(r.calls), { right: true }),
                        cc("live", t("colLive"), (r) => r.live, (r) => fmtInt(r.live), { right: true }),
                        cc("cache", t("colCache"), (r) => r.cache, (r) => fmtInt(r.cache), { right: true, color: () => K.muted }),
                        cc("cachePct", t("colCachePct"), (r) => (r.calls > 0 ? r.cache / r.calls : -1),
                          (r) => pct(r.calls > 0 ? r.cache / r.calls : null), { right: true }),
                        cc("kw", t("colKeywords"), (r) => r.kw, (r) => fmtInt(r.kw), { right: true }),
                        cc("perKw", t("colPerKeyword"), (r) => (r.kw > 0 ? r.cost / r.kw : -1),
                          (r) => (r.kw > 0 ? formatUsd(r.cost / r.kw, { form: "unit" }) : "—"), { right: true, mono: true, color: () => K.muted }),
                      ]}
                    />
                  )}
                </Section>

                <Section padded={false} style={{ overflow: "hidden", marginBottom: space(5) }}>
                  <div style={{ padding: `${SPACE.md} ${SPACE.lg}` }}><Eyebrow style={{ marginBottom: 0 }}>{t("spendByEndpoint")}</Eyebrow></div>
                  {dfsRows.length === 0 ? (
                    <div style={{ color: K.muted2, fontSize: TYPE.small, padding: `0 ${SPACE.lg} ${SPACE.xl}` }}>{t("noDfsFilter")}</div>
                  ) : (
                    <DataTable<DfsBranch & { rowId: string }>
                      tableId="cost-dfs-by-endpoint"
                      data={dfsRows.map((b, i) => ({ ...b, rowId: String(i) }))}
                      getRowId={(b) => b.rowId}
                      searchable={false}
                      paginate={false}
                      compact
                      columns={[
                        cc("endpoint", t("colEndpoint"), (b) => b.endpoint, (b) => b.endpoint, { mono: true }),
                        cc("tenant", t("colTenant"), (b) => b.tenant_label, (b) => b.tenant_label, { color: () => K.muted }),
                        cc("cost", t("colCost"), (b) => b.total_cost_usd, (b) => formatUsd(b.total_cost_usd), { right: true, mono: true }),
                        cc("live", t("colLive"), (b) => b.live_count, (b) => fmtInt(b.live_count), { right: true }),
                        cc("cache", t("colCache"), (b) => b.cache_hit_count, (b) => fmtInt(b.cache_hit_count), { right: true, color: () => K.muted }),
                        cc("cachePct", t("colCachePct"), (b) => b.cache_hit_rate ?? -1, (b) => pct(b.cache_hit_rate), { right: true }),
                        cc("kw", t("colKeywords"), (b) => b.keywords_total, (b) => fmtInt(b.keywords_total), { right: true }),
                      ]}
                    />
                  )}
                </Section>

                <Section padded={false} style={{ overflow: "hidden" }}>
                  <div style={{ padding: `${SPACE.md} ${SPACE.lg}` }}><Eyebrow style={{ marginBottom: 0 }}>{t("spendByMarket")}</Eyebrow></div>
                  {(countries?.length ?? 0) === 0 ? (
                    <div style={{ color: K.muted2, fontSize: TYPE.small, padding: `0 ${SPACE.lg} ${SPACE.xl}` }}>{t("noMarket")}</div>
                  ) : (
                    <DataTable<DfsCountry & { rowId: string }>
                      tableId="cost-dfs-by-market"
                      data={(countries ?? []).map((c, i) => ({ ...c, rowId: String(i) }))}
                      getRowId={(c) => c.rowId}
                      searchable={false}
                      paginate={false}
                      compact
                      columns={[
                        cc("market", t("colMarket"), (c) => c.country ?? "", (c) => c.country),
                        cc("cost", t("colCost"), (c) => c.total_cost_usd, (c) => formatUsd(c.total_cost_usd), { right: true, mono: true }),
                        cc("calls", t("colCalls"), (c) => c.call_count, (c) => fmtInt(c.call_count), { right: true }),
                        cc("live", t("colLive"), (c) => c.live_count, (c) => fmtInt(c.live_count), { right: true }),
                        cc("cachePct", t("colCachePct"), (c) => c.cache_hit_rate ?? -1, (c) => pct(c.cache_hit_rate), { right: true }),
                        cc("kw", t("colKeywords"), (c) => c.keywords_total, (c) => fmtInt(c.keywords_total), { right: true }),
                      ]}
                    />
                  )}
                  <div style={{ fontSize: TYPE.caption, color: K.muted2, padding: `0 ${SPACE.lg} ${SPACE.md}` }}>{t("marketNote")}</div>
                </Section>
              </>
            )}
          </>
        )}

        {fbModal && (
          <FallbackModal tenantId={fbModal.tenantId} tenantLabel={fbModal.label} rangeQs={rangeQs} rangeLabel={rangeLabel} onClose={() => setFbModal(null)} />
        )}
      </PageFrame>
  );
}
