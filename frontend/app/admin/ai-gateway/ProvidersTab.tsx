"use client";
// app/admin/ai-gateway/ProvidersTab.tsx — AA-804 (UI part 1): the Providers tab of AI providers.
//
// One row per paid source from GET /api/admin/ai-gateway/providers (backend api/services/ai_gateway.py): every LLM
// connection, Jev, DataForSEO and Geoapify, in three kit Sections (LLM connections, Decisions, Data providers) above
// three summary tiles. Each row: status (+ why), health, spend today / this month, the budget (monthly per
// connection, the provider-wide daily cap), and the balance or today's credits. The overview is read-only.
// AA-804 UI part 2: two more views of the tab (`?view=`): Connections (ConnectionsPanel: switch a connection on or
// off, limits, monthly budget, test call; secret name and base URL read-only) and Jev credit (JevCreditPanel: the
// top-up ledger), both moved here from Settings. A Bedrock connection is named by its AWS account ID
// (lib/llmConnections connectionName + useAwsAccounts), never by a key.
// C4 (S262 wave 4): each row also says its access state, last probe and failure domain (registry v2, migration 322:
// from the row itself for Jev / DataForSEO / Geoapify, from GET /api/admin/llm-connections and the availability read
// for an LLM connection; a field the API does not send is not shown), and the two direct vendor APIs carry the
// "warm path" label (root ADR 0009 decision 2). Below the LLM connections: "Re-queue refused jobs" (POST
// /api/admin/job-runner/jobs/retry-llm-denied, ops.write): a dry run first, its numbers in a confirm dialog, then
// the real re-queue, one batch of 50 at a time (the server's apply cap), with "Check the next batch" after it.
// AA-1025 C1 (S263 gateway plan): an "Errors · latency" column (calls, error %, p50 / p95 of the last 24 h and 7 d,
// from the API's `stats`), the access state as a badge, a Switch off / Switch on button for Jev, DataForSEO and
// Geoapify (the B1 switch their clients read; confirm dialog, then PATCH /api/admin/llm-connections/{key}), the
// partner CRM's AI row (LLM section) and its Bedrock Guardrails row (Guards section), and the static Mapbox row
// (Data providers, link to the vendor console).
// AA-1025 C1 follow-up: the Switch and Re-queue buttons show only when GET /api/admin/ai-gateway/access says this
// session may use them (usePageAccess: the API's own route policy), so a read-only session (the Dev E2E admin) sees
// no button and one line saying why; the API still answers 403 to a write it refuses. The tables are 1080 px at least
// (was 1160: the last column was cut at 1440 with the sidebar open).
// AA-1025 B3 / B5: the Health cell of Jev / DataForSEO / Geoapify says their shared circuit (open until, the probe,
// failures in a row); a vendor API connection shows its balance estimated from the credit ledger, whose view
// (`?view=credit`, ProviderCreditPanel) records top-ups and balance reads and sets the low-balance threshold.
// AA-1310: the App profiles card (the AI switch and daily budget of each app) moved to Budgets; a line links there.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Power, RotateCcw } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import {
  formatUsd, Badge, Button, ConfirmModal, DataTable, DateText, ErrorState, K, KpiTile, LinkButton, Section, Tabs, apiGet, apiSend, mono,
  useT, useToast, type ColumnDef, SPACE, TYPE,
} from "../../_kit";
import {
  ERROR_CLASSES, PROVIDERS_API, PROVIDER_VIEWS, RETRY_LLM_DENIED_API, STATS_WINDOWS, accessTone, circuitLine,
  errorRateTone,
  groupRows, heldGroups, isAccessState, isReadOnlyRefusal, latencyText, needsLook, nextRequeueSince, pct,
  providerSwitch, registryFacts, requeueBody, statusTone, statusWordKey, warmPathOf,
  type ErrorLevels, type HeldGroup, type ProviderRow, type ProviderView, type ProvidersResp, type RegistryFacts,
  type RetryLlmDeniedResp,
} from "@/lib/aiGateway";
import { accountName } from "@/lib/awsAccounts";
import { connectionName } from "@/lib/llmConnections";
import { useAccountText, useAwsAccounts } from "../_components/useAwsAccounts";
import { ConnectionsPanel } from "./ConnectionsPanel";
import { JevCreditPanel } from "./JevCreditPanel";
import { ProviderCreditPanel } from "./ProviderCreditPanel";
import { ACCESS, M, REASON, STATUS } from "./messages";
import { useDomainText } from "./useDomainText";
import { useErrorClassText } from "./useErrorClassText";
import { useLlmConnections } from "./useLlmConnections";
import { usePageAccess } from "./usePageAccess";

export const PROVIDERS_KEY = ["ai-gateway", "providers"] as const;

/** The provider tables' least width. At 1440 px the column is 1440 - 236 (sidebar) - 72 (page padding) - 6 (scrollbar)
 *  - 2 (card border) = 1124 px; 1080 leaves 44 px (lessons: Frontend, keep >= 20 px between a table's least width and
 *  its frame). 1160 cut the last column (Balance) by about 32 px. Narrower screens scroll inside the card. */
export const PROVIDER_TABLE_MIN_WIDTH = 1080;   // technical-constant: layout width, the card scrolls

const small = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.45 } as const;

function Lines({ children }: { children: React.ReactNode }) {
  return <div style={{ display: "grid", gap: SPACE["2xs"], minWidth: 0 }}>{children}</div>;
}

/** A provider row with the registry facts the overview found for it (C4). */
type Row = ProviderRow & { facts: RegistryFacts; levels?: ErrorLevels };

function ProviderCell({ row }: { row: Row }) {
  const t = useT(M);
  const dir = useAwsAccounts();
  const accountText = useAccountText();
  const domainText = useDomainText();
  const sub = row.group === "llm" && row.connection_key
    ? connectionName({ connection_key: row.connection_key, kind: row.provider, account_id: row.account_id },
      dir, accountText)
    : null;
  const warm = warmPathOf(row);
  // N4 (C4 polish): a connection without an account ID is named by its label in the failure domain, never its key
  const own = sub && sub !== row.connection_key ? sub : row.label;
  const domain = row.facts.failure_domain ? domainText(row.facts.failure_domain, row.group === "llm" ? own : null) : null;
  return (
    <Lines>
      <span style={{ fontWeight: 600, color: K.ink }}>{row.label}</span>
      {sub && <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.muted2 }}>{sub}</span>}
      <span style={small}>
        {row.data_scope === "aws_only" ? t("scopeAws") : row.data_scope === "vendor_direct" ? t("scopeVendor") : ""}
        {!row.enabled ? `${row.data_scope ? " · " : ""}${t("off")}` : ""}
        {row.configured === false ? ` · ${t("notConfigured")}` : ""}
      </span>
      {row.switch === "crm_settings" && <span style={small}>{t("crmSettings")}</span>}
      {row.usage_url && (
        <a href={row.usage_url} target="_blank" rel="noopener noreferrer" data-testid={`ai-gateway-usage-${row.key}`}
          style={{ ...small, color: K.accentDeep, display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
          {t("mapboxUsage")} <ExternalLink size={11} aria-hidden />
        </a>
      )}
      {warm && (
        <span data-testid={`ai-gateway-warm-${row.key}`} title={t(warm === "anthropic" ? "warmAnthropicHelp" : "warmOpenaiHelp")}
          style={{ display: "inline-flex", marginTop: SPACE["2xs"] }}>
          <Badge tone="purple" dot={false} style={{ whiteSpace: "nowrap" }}>
            {t(warm === "anthropic" ? "warmAnthropic" : "warmOpenai")}
          </Badge>
        </span>
      )}
      {domain && <span style={small} data-testid={`ai-gateway-domain-${row.key}`}>{t("failureDomain")} {domain}</span>}
    </Lines>
  );
}

function StatusCell({ row, onSwitch, switching }: { row: Row; onSwitch?: (r: Row) => void; switching?: boolean }) {
  const t = useT(M);
  const ts = useT(STATUS);
  const tr = useT(REASON);
  const ta = useT(ACCESS);
  const access = row.facts.access_state;
  // F8: an LLM connection with no calls in the window says "No recent calls" (the Routing words); any other row,
  // and any row with a reason, keeps its own status (lib/aiGateway statusWordKey).
  const statusWord = ts(statusWordKey(row));
  return (
    <Lines>
      <span><Badge tone={statusTone(row.status)} style={{ whiteSpace: "nowrap" }}>{statusWord}</Badge></span>
      {row.status_reason && row.status_reason in REASON.en && (
        <span style={small}>{tr(row.status_reason as keyof typeof REASON.en)}</span>
      )}
      {access !== undefined && (
        <span style={{ ...small, display: "inline-flex", alignItems: "center", gap: SPACE.xs, flexWrap: "wrap" }}
          data-testid={`ai-gateway-access-${row.key}`}>
          {t("accessLabel")}{" "}
          <Badge tone={accessTone(access)} dot={false} style={{ whiteSpace: "nowrap" }}>
            {isAccessState(access) ? ta(access) : (access ?? ta("unknown"))}
          </Badge>
        </span>
      )}
      {row.error && <span style={{ ...small, color: K.danger }}>{row.error}</span>}
      {onSwitch && providerSwitch(row) && (
        <span data-testid={`ai-gateway-switch-${row.key}`} style={{ display: "inline-flex", marginTop: SPACE.xs }}>
          <Button size="sm" variant="secondary" disabled={switching} onClick={() => onSwitch(row)}
            ariaLabel={t("switchLabel", row.label)} title={t("switchLabel", row.label)}>
            <Power size={12} /> {row.enabled ? t("switchOff") : t("switchOn")}
          </Button>
        </span>
      )}
    </Lines>
  );
}

function ProbeLine({ row }: { row: Row }) {
  const t = useT(M);
  if (row.facts.last_probe_at === undefined) return null;
  return row.facts.last_probe_at
    ? <span style={small}>{t("lastProbe")} <DateText value={row.facts.last_probe_at} relative /></span>
    : <span style={small}>{t("neverProbed")}</span>;
}

/** AA-1025 B3: the shared circuit of a Jev / DataForSEO / Geoapify row (open until, the probe, failures in a row). */
function CircuitLine({ row }: { row: Row }) {
  const t = useT(M);
  const errorText = useErrorClassText();
  const c = circuitLine(row.circuit);
  if (!c) return null;
  const cls = errorText(c.cls ?? "other") ?? c.cls ?? "other";
  if (c.kind === "failing") {
    return <span style={{ ...small, color: K.amber }} data-testid={`ai-gateway-circuit-${row.key}`}>
      {t("circuitFailing", c.failures)}</span>;
  }
  return (
    <span style={{ ...small, color: K.danger }} data-testid={`ai-gateway-circuit-${row.key}`}>
      {c.kind === "open" ? <>{t("circuitOpen", cls)} {c.until ? <DateText value={c.until} relative /> : "—"}</>
        : t("circuitHalfOpen", cls)}
    </span>
  );
}

function HealthCell({ row }: { row: Row }) {
  const t = useT(M);
  const errorText = useErrorClassText();
  const h = row.health;
  if (!h) return <Lines><span style={small}>—</span><ProbeLine row={row} /><CircuitLine row={row} /></Lines>;
  if (row.group === "decide") {
    return (
      <Lines>
        <span style={small}>{t("jevCalls", h.calls ?? 0, h.errors ?? 0)}</span>
        {h.mean_latency_ms != null && <span style={small}>{t("meanLatency", h.mean_latency_ms)}</span>}
        <ProbeLine row={row} />
        <CircuitLine row={row} />
      </Lines>
    );
  }
  return (
    <Lines>
      {h.last_ok_at
        ? <span style={small}>{t("lastAnswer")} <DateText value={h.last_ok_at} relative /></span>
        : <span style={small}>{t("noCalls")}</span>}
      <ProbeLine row={row} />
      {h.last_error_class && (
        <span style={{ ...small, color: K.amber }}>{t("lastError", errorText(h.last_error_class) ?? "")}</span>
      )}
      {!!h.open_models && <span style={{ ...small, color: K.danger }}>{t("openModels", h.open_models)}</span>}
      {!h.open_models && !!h.failing_models && (
        <span style={{ ...small, color: K.amber }}>{t("failingModels", h.failing_models)}</span>
      )}
      {!!h.known_refused_models && <span style={small}>{t("knownRefused", h.known_refused_models)}</span>}
    </Lines>
  );
}

/** AA-1025 C1: calls, error rate and latency of the last 24 h and 7 d (API `stats`). */
function CallsCell({ row }: { row: Row }) {
  const t = useT(M);
  const st = row.stats;
  if (row.status === "untracked") return <span style={small}>{t("statsNotLogged")}</span>;
  if (!st) return <span style={small}>—</span>;
  // the CRM rows come from its daily totals (whole UTC days, no answer time): label the windows as days
  const daily = row.stats_basis === "utc_days";
  return (
    <Lines>
      {STATS_WINDOWS.map((w) => {
        const s = st[w];
        if (!s) return null;
        return (
          <span key={w} style={small} data-testid={`ai-gateway-stats-${row.key}-${w}`}>
            <strong style={{ color: K.ink }}>{daily ? t("dayWindowLabel", w) : t("windowLabel", w)}</strong>{" "}
            {s.calls === 0 && s.refused === 0 && !s.expected_refused
              ? t("noStatsCalls")
              : (
                <>
                  {t("statsLine", s.calls, pct(s.error_pct ?? 0))}
                  {errorRateTone(s.error_pct, row.levels) !== "neutral" && (
                    <>{" "}<Badge tone={errorRateTone(s.error_pct, row.levels)} dot={false}>{pct(s.error_pct)}</Badge></>
                  )}
                  {s.latency_p50_ms != null && <><br />{t("latencyLine", latencyText(s.latency_p50_ms),
                    latencyText(s.latency_p95_ms))}</>}
                  {s.refused > 0 && <><br />{t("refusedLine", s.refused)}</>}
                  {!!s.expected_refused && <><br />{t("expectedLine", s.expected_refused)}</>}
                </>
              )}
          </span>
        );
      })}
      {daily && <span style={small} data-testid={`ai-gateway-stats-${row.key}-daily`}>{t("statsDaily")}</span>}
    </Lines>
  );
}

function BudgetCell({ row }: { row: Row }) {
  const t = useT(M);
  const m = row.monthly_budget;
  const d = row.daily_cap;
  if (!m && !d) return <span style={small}>{t("noCap")}</span>;
  return (
    <Lines>
      {m && (
        <span style={small}>
          {t("monthly")} <strong style={{ color: K.ink }}>{formatUsd(m.month_spent_usd)}</strong>{" "}
          {t("ofCap", formatUsd(m.monthly_budget_usd))} · {pct(m.used_pct)}
        </span>
      )}
      {d && (
        <span style={small}>
          {t("daily")} <strong style={{ color: K.ink }}>{formatUsd(d.spent_today_usd)}</strong>{" "}
          {t("ofCap", formatUsd(d.per_day_usd))} · {pct(d.used_pct)} · {d.hard_stop ? t("hardStop") : t("alertOnly")}
        </span>
      )}
    </Lines>
  );
}

function BalanceCell({ row }: { row: Row }) {
  const t = useT(M);
  const b = row.balance;
  const c = row.credits;
  if (c) {
    return (
      <Lines>
        <span style={{ fontFamily: mono, color: K.ink }}>{t("creditsToday", c.used_today, c.daily_limit)}</span>
        <span style={small}>{pct(c.used_pct)}</span>
      </Lines>
    );
  }
  if (!b) return <span style={small}>—</span>;
  if (b.usd == null) return <span style={small}>{t("notRead")}</span>;
  return (
    <Lines>
      <span>
        <strong style={{ fontFamily: mono, color: b.below_threshold ? K.danger : K.ink }}>{formatUsd(b.usd)}</strong>{" "}
        <span style={small}>{t("left")}{b.estimated ? ` (${t("estimated")})` : ""}</span>
      </span>
      <span style={small}>{b.threshold_usd == null ? t("noThreshold") : t("threshold", formatUsd(b.threshold_usd))}</span>
      {b.as_of && <span style={small}>{t("asOf")} <DateText value={b.as_of} relative /></span>}
    </Lines>
  );
}

function SpendCell({ row, which }: { row: Row; which: "today" | "month" }) {
  const t = useT(M);
  const s = row.spend;
  if (!s) return <span style={small}>—</span>;
  if (which === "today") return <span style={{ fontFamily: mono }}>{formatUsd(s.today_usd)}</span>;
  const live = row.live_calls_month;
  return (
    <Lines>
      <span style={{ fontFamily: mono, color: K.ink }}>{formatUsd(s.month_usd)}</span>
      <span style={small}>{t("calls", s.month_calls)}{live != null ? ` · ${t("liveCalls", live)}` : ""}</span>
    </Lines>
  );
}

function ProviderTable({ id, rows, loading, empty, onSwitch, switching }: {
  id: string; rows: Row[]; loading: boolean; empty?: string; onSwitch?: (r: Row) => void; switching?: boolean;
}) {
  const t = useT(M);
  const columns = useMemo<ColumnDef<Row, unknown>[]>(() => [
    { id: "provider", header: t("colProvider"), accessorKey: "label", cell: ({ row }) => <ProviderCell row={row.original} /> },
    { id: "status", header: t("colStatus"), accessorKey: "status",
      cell: ({ row }) => <StatusCell row={row.original} onSwitch={onSwitch} switching={switching} /> },
    { id: "health", header: t("colHealth"), enableSorting: false, cell: ({ row }) => <HealthCell row={row.original} /> },
    { id: "calls", header: t("colCalls"), accessorFn: (r) => r.error_pct ?? -1,
      cell: ({ row }) => <CallsCell row={row.original} /> },
    { id: "today", header: t("colToday"), accessorFn: (r) => r.spend?.today_usd ?? 0, meta: { align: "right" },
      cell: ({ row }) => <SpendCell row={row.original} which="today" /> },
    { id: "month", header: t("colMonth"), accessorFn: (r) => r.spend?.month_usd ?? 0, meta: { align: "right" },
      cell: ({ row }) => <SpendCell row={row.original} which="month" /> },
    { id: "budget", header: t("colBudget"), enableSorting: false, cell: ({ row }) => <BudgetCell row={row.original} /> },
    { id: "balance", header: t("colBalance"), enableSorting: false, cell: ({ row }) => <BalanceCell row={row.original} /> },
  ], [t, onSwitch, switching]);
  return (
    <DataTable<Row>
      tableId={id} data={rows} columns={columns} getRowId={(r) => r.key} loading={loading}
      searchable={false} paginate={false} stickyHeader={false} tableMinWidth={PROVIDER_TABLE_MIN_WIDTH}
      emptyTitle={empty ?? "—"}
    />
  );
}

function ProvidersOverview({ onOpenBudgets }: { onOpenBudgets: () => void }) {
  const t = useT(M);
  const toast = useToast();
  const qc = useQueryClient();
  const access = usePageAccess();
  const canSwitch = access.can("provider_switch");
  // AA-1025 C1: the provider switch (Jev, DataForSEO, Geoapify): confirm, then the B1 PATCH
  const [pending, setPending] = useState<Row | null>(null);
  const [switchError, setSwitchError] = useState("");
  const switchMut = useMutation({
    mutationFn: (row: Row) => {
      const sw = providerSwitch(row);
      if (!sw) throw new Error("not switchable");
      return apiSend(sw.path, { method: "PATCH", body: sw.body, admin: true });
    },
    onSuccess: (_r, row) => {
      toast.success(t("switchDone", row.label, !row.enabled));
      setPending(null);
      setSwitchError("");
      qc.invalidateQueries({ queryKey: [...PROVIDERS_KEY] });
      qc.invalidateQueries({ queryKey: ["llm-connections"] });
    },
    onError: (e) => setSwitchError(isReadOnlyRefusal(e) ? t("switchReadOnly")
      : e instanceof Error ? e.message : String(e)),
  });
  const askSwitch = useCallback((row: Row) => { setSwitchError(""); setPending(row); }, []);
  const q = useQuery({
    queryKey: PROVIDERS_KEY,
    queryFn: () => apiGet<ProvidersResp>(PROVIDERS_API, { admin: true }),
    refetchInterval: 120_000,
    refetchIntervalInBackground: false,
  });
  // C4: the registry facts of the LLM connections (shared caches with the Connections view and Routing). Both reads
  // are optional: before migration 322 or on an error the lines are simply not shown.
  const conns = useLlmConnections();
  const avail = useQuery({
    queryKey: ["llm-availability", 24],
    queryFn: () => apiGet<{ connections?: { connection_key: string; failure_domain?: string | null }[] }>(
      "/api/admin/llm-availability?hours=24", { admin: true }),
    refetchInterval: 60_000,
  });
  const data = q.data;
  const groups = useMemo(() => {
    const withFacts = (data?.providers ?? []).map((r): Row => {
      if (r.group === "llm") {
        return { ...r, levels: data?.error_levels,
          facts: registryFacts(r.connection_key, conns.data?.connections, avail.data?.connections) };
      }
      const facts: RegistryFacts = {};
      if ("failure_domain" in r) facts.failure_domain = r.failure_domain;
      if ("access_state" in r) facts.access_state = r.access_state;
      if ("last_probe_at" in r) facts.last_probe_at = r.last_probe_at;
      return { ...r, levels: data?.error_levels, facts };
    });
    return groupRows(withFacts);
  }, [data, conns.data, avail.data]);
  const look = data ? needsLook(data.providers) : undefined;
  // AA-1127: the AI (LLM) part of the month, the same figure as Overview and Spend (an older API sends none).
  const monthHint = (since: string, llm: number | null | undefined) =>
    llm == null ? t("tileMonthHint", since) : t("tileMonthLlmHint", since, formatUsd(llm));

  if (q.error) {
    return <ErrorState message={`${t("loadError")}: ${(q.error as Error).message}`} onRetry={() => q.refetch()} />;
  }

  // minmax(0, 1fr): a DataTable with tableMinWidth must not widen the column (lessons: Frontend, S254).
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.lg }}
      data-testid={data ? "ai-gateway-ready" : undefined}>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(220px, 100%), 1fr))", gap: SPACE.md }}>
        <KpiTile label={t("tileMonth")} value={data ? formatUsd(data.totals.month_usd, { form: "whole" }) : undefined}
          hint={data ? monthHint(data.month_start.slice(0, 10), data.totals.llm_month_usd) : undefined} />
        <KpiTile label={t("tileToday")} value={data ? formatUsd(data.totals.today_usd, { form: "whole" }) : undefined}
          hint={t("tileTodayHint")} />
        <KpiTile label={t("tileLook")} value={look}
          valueTone={look ? "warning" : undefined}
          hint={data ? (look ? t("tileLookHint", data.providers.length) : t("tileAllOk")) : undefined} />
      </div>
      {access.readOnly && (
        <div role="status" style={small} data-testid="ai-gateway-read-only">{t("readOnlyNotice")}</div>
      )}
      {data && data.errors.length > 0 && (
        <div role="status" style={{ ...small, color: K.danger }}>{t("sourceErrors")}</div>
      )}
      <div style={{ ...small, display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center" }}
        data-testid="ai-gateway-profiles-moved">
        <span>{t("profilesMoved")}</span><LinkButton onClick={onOpenBudgets}>{t("openBudgets")}</LinkButton>
      </div>
      <Section title={t("groupLlm")} description={t("groupLlmHelp")} padded={false}>
        <ProviderTable id="ai-gateway-llm" rows={groups.llm} loading={!data} empty={t("emptyLlm")} />
        {data?.unattributed_llm && data.unattributed_llm.month_calls > 0 && (
          <div style={{ ...small, padding: `${SPACE.sm} ${SPACE.lg}`, borderTop: `1px solid ${K.line}` }}>
            <strong style={{ color: K.ink }}>{t("unattributed")}</strong>{" "}
            <span style={{ fontFamily: mono }}>
              {formatUsd(data.unattributed_llm.today_usd)} · {formatUsd(data.unattributed_llm.month_usd)}
            </span>{" "}
            · {t("calls", data.unattributed_llm.month_calls)}. {t("unattributedHelp")}
          </div>
        )}
      </Section>
      <RequeueRefusedJobs canRun={access.can("requeue")} />
      <Section title={t("groupDecide")} description={t("groupDecideHelp")} padded={false}>
        <ProviderTable id="ai-gateway-decide" rows={groups.decide} loading={!data} onSwitch={canSwitch ? askSwitch : undefined}
          switching={switchMut.isPending} />
      </Section>
      <Section title={t("groupData")} description={t("groupDataHelp")} padded={false}>
        <ProviderTable id="ai-gateway-data" rows={groups.data} loading={!data} onSwitch={canSwitch ? askSwitch : undefined}
          switching={switchMut.isPending} />
      </Section>
      {(!data || groups.guard.length > 0) && (
        <Section title={t("groupGuard")} description={t("groupGuardHelp")} padded={false}>
          <ProviderTable id="ai-gateway-guard" rows={groups.guard} loading={!data} />
        </Section>
      )}
      <div style={small}>{t("traceHint")}</div>
      <ConfirmModal open={pending !== null} onClose={() => { setPending(null); setSwitchError(""); }}
        onConfirm={() => pending && switchMut.mutate(pending)}
        title={pending ? (pending.enabled ? t("switchOffTitle", pending.label) : t("switchOnTitle", pending.label)) : ""}
        body={pending?.enabled ? t("switchOffBody") : t("switchOnBody")}
        confirmLabel={pending?.enabled ? t("switchOffConfirm") : t("switchOnConfirm")}
        destructive={!!pending?.enabled} busy={switchMut.isPending} error={switchError || null}
        testId="ai-gateway-switch-confirm" />
    </div>
  );
}

// ── re-queue the jobs an LLM account block failed (AA-1018): dry run → confirm → real ──────────────────────────────
// One batch at a time (lib/aiGateway REQUEUE_BATCH = the server's apply cap): the dry run reads the same rows from the
// same `since` as the apply right after it, so "Re-queue N jobs" re-queues N. When more rows follow, "Check the next
// batch" runs a new dry run from where the last batch ended (nextRequeueSince).

/** One held group as people read it: connections named by account ID or vendor (never a key), classes in words. */
function useHeldText(): (g: HeldGroup) => string {
  const t = useT(M);
  const ta = useT(ACCESS);
  const errorText = useErrorClassText();
  const dir = useAwsAccounts();
  const accountText = useAccountText();
  const conns = useLlmConnections();
  return (g) => {
    const name = (key: string) => {
      const row = conns.data?.connections?.find((c) => c.connection_key === key);
      // a key the registry read did not return: accountName (account ID, vendor name or "Retired account"), never the key
      return row ? connectionName(row, dir, accountText) : accountName(key, dir, accountText);
    };
    const names = g.keys.length ? g.keys.map(name).join(", ") : t("requeueAConnection");
    const cls = g.classes.length
      ? g.classes.map((c) => (isAccessState(c) ? ta(c)
        : (ERROR_CLASSES as readonly string[]).includes(c) ? errorText(c) : t("requeueRefused")))
        .join(", ")
      : t("requeueRefused");
    switch (g.type) {
      case "connection": return t("requeueHeldConnection", g.jobs, names, cls);
      case "same_class": return t("requeueHeldSameClass", g.jobs, names, cls);
      case "kind_unknown": return t("requeueHeldKindUnknown", g.jobs, g.kind ?? "—");
      default: return t("requeueHeldKindRefuses", g.jobs, g.kind ?? "—");
    }
  };
}

/** What the last real re-queue did, shown under the card until the next check. */
interface LastRun { requeued: number; expected: number; next: string | null }

function RequeueRefusedJobs({ canRun }: { canRun: boolean }) {
  const t = useT(M);
  const toast = useToast();
  const qc = useQueryClient();
  const heldText = useHeldText();
  const [preview, setPreview] = useState<RetryLlmDeniedResp | null>(null);
  const [last, setLast] = useState<LastRun | null>(null);
  const [error, setError] = useState("");
  // N4 (C4 polish): the read-only E2E session gets 403 `e2e_read_only` on the dry run (a POST); say so in words
  const [readOnly, setReadOnly] = useState(false);
  const fail = (e: unknown) => {
    setReadOnly(isReadOnlyRefusal(e));
    setError(isReadOnlyRefusal(e) ? t("requeueReadOnly") : e instanceof Error ? e.message : String(e));
  };
  const run = (dryRun: boolean, since?: string | null) =>
    apiSend<RetryLlmDeniedResp>(RETRY_LLM_DENIED_API, { method: "POST", body: requeueBody(dryRun, since), admin: true });
  const dry = useMutation({
    mutationFn: (since: string | null) => run(true, since),
    onSuccess: (r) => { setError(""); setPreview(r); },
    onError: fail,
  });
  const real = useMutation({
    // the dry run's own window, so the apply reads the rows the dialog counted
    mutationFn: (p: RetryLlmDeniedResp) => run(false, p.since),
    onSuccess: (r, p) => {
      setPreview(null);
      setLast({ requeued: r.requeued, expected: p.eligible, next: nextRequeueSince(r) });
      toast.success(t("requeueDone", r.requeued));
      qc.invalidateQueries({ queryKey: ["llm-availability"] });
      qc.invalidateQueries({ queryKey: [...PROVIDERS_KEY] });
    },
    onError: fail,
  });
  const check = (since: string | null) => { setLast(null); dry.mutate(since); };
  const held = preview ? heldGroups(preview.held, preview.blocked_connections) : [];
  // nothing eligible in a full batch (held jobs fill it): the confirm button checks the next batch instead
  const nextFromPreview = preview && preview.eligible === 0 ? nextRequeueSince(preview) : null;
  const busy = dry.isPending || real.isPending;
  return (
    <Section title={t("requeueTitle")} description={t("requeueHelp")} testId="ai-gateway-requeue"
      actions={canRun ? (
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => check(null)}
          testId="ai-gateway-requeue-dry-run">
          <RotateCcw size={13} /> {dry.isPending ? t("requeueChecking") : t("requeueButton")}
        </Button>
      ) : undefined}>
      {error
        ? readOnly
          ? <div role="status" style={small} data-testid="ai-gateway-requeue-read-only">{error}</div>
          : <div role="alert" style={{ ...small, color: K.danger }}>{error}</div>
        : last
          ? (
            <div style={{ display: "grid", gap: SPACE.xs, justifyItems: "start" }} data-testid="ai-gateway-requeue-last">
              <span style={small}>{t("requeueLast", last.requeued, last.expected)}</span>
              {last.next && (
                <>
                  <span style={small}>{t("requeueLastMore")}</span>
                  <Button size="sm" variant="secondary" disabled={busy} onClick={() => check(last.next)}
                    testId="ai-gateway-requeue-next">
                    {t("requeueNext")}
                  </Button>
                </>
              )}
            </div>
          )
          : canRun
            ? <div style={small}>{t("requeueIdle")}</div>
            : <div role="status" style={small} data-testid="ai-gateway-requeue-read-only">{t("requeueReadOnly")}</div>}
      <ConfirmModal open={preview !== null} onClose={() => setPreview(null)} onConfirm={() => {
        if (preview && preview.eligible > 0) real.mutate(preview);
        else if (nextFromPreview) check(nextFromPreview);
        else setPreview(null);
      }}
        title={t("requeueConfirmTitle")} busy={busy} testId="ai-gateway-requeue-confirm"
        confirmLabel={preview && preview.eligible > 0 ? t("requeueConfirm", preview.eligible)
          : nextFromPreview ? t("requeueNext") : t("requeueNothing")}
        error={error || null}
        body={preview && (
          <div style={{ display: "grid", gap: SPACE.xs, fontSize: TYPE.small, color: K.body }}>
            <span>{t("requeueMatched", preview.matched, preview.since.slice(0, 10))}</span>
            <span><strong style={{ color: K.ink }}>{t("requeueEligible", preview.eligible)}</strong></span>
            {preview.held_count > 0 && <span>{t("requeueHeld", preview.held_count)}</span>}
            {held.map((g) => (
              <span key={`${g.type}|${g.keys.join(",")}|${g.kind ?? ""}`} style={{ ...small, overflowWrap: "anywhere" }}>
                · {heldText(g)}
              </span>
            ))}
            {Object.keys(preview.blocked_connections).length > 0 && (
              <span style={small}>{t("requeueStillRefused", Object.keys(preview.blocked_connections).length)}</span>
            )}
            {preview.more && <span style={small}>{t("requeueMore", preview.limit)}</span>}
          </div>
        )} />
    </Section>
  );
}

const VIEW_LABEL = {
  overview: "viewOverview", connections: "viewConnections", "jev-credit": "viewJevCredit", credit: "viewCredit",
} as const;

/** The Providers tab: the overview (default) or one of its editing views, picked with underline tabs. */
export default function ProvidersTab({ view, onView, onOpenBudgets }: {
  view: ProviderView; onView: (v: ProviderView) => void; onOpenBudgets: () => void;
}) {
  const t = useT(M);
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.lg }}>
      <Tabs variant="underline" ariaLabel={t("viewsLabel")} testId="ai-gateway-provider-views"
        tabs={PROVIDER_VIEWS.map((v) => ({ key: v, label: t(VIEW_LABEL[v]) }))}
        active={view} onChange={(k) => onView(k as ProviderView)} />
      {view === "overview" && <ProvidersOverview onOpenBudgets={onOpenBudgets} />}
      {view === "connections" && <ConnectionsPanel />}
      {view === "jev-credit" && <JevCreditPanel />}
      {view === "credit" && <ProviderCreditPanel />}
    </div>
  );
}
