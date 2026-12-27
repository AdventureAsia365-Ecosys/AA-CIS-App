"use client";
// app/admin/ai-gateway/RoutingTab.tsx — AA-804 UI part 2 / AA-1017: the Routing tab of AI providers (was the Stages
// sub-tab of Settings › LLM Models, AA-686).
//
// One row per stage, grouped like the pipeline (llmShared.ts STAGE_GROUPS): the primary model (PATCH
// /api/admin/llm-config/{stage}), the route the gateway really runs (chain + shadow), and the fallback / shadow editor
// (StageRouteEditor, PATCH /api/admin/llm-config/{stage}/route). The LLM availability card sits on top (AA-900) and the
// Jev questions per stage at the bottom (read-only, from the Jev Decisions summary).
// The per-stage account select (AA-1017 D10) shows only while a stage still routes to another account than the LLM
// account (lib/aiGateway accountRouteMatters); hidden, the save sends the row's own account route back unchanged.
// GET /api/admin/llm-config keeps its path and access (the S1 rewrite page reads it too). Kit only.
// C4 (S262 wave 4, AA-1018 UI): each stage carries the failure-domain rule's answer (GET /api/admin/llm-availability
// `invariant`, report only): "Fallback in another failure domain" or "No fallback in another failure domain" with why.
// An API without the report shows no badge.
// Route governance (S263, ADR 0009 decision 12): a new primary model of a writer / judge stage asks for the eval run
// that backs it, or a break-glass reason (ChangeEvidenceFields in the confirm dialog); a save that breaks the
// failure-domain rule comes back with `warnings` (report only), shown as an info toast.
// AA-1039 R6 slice 1 (S266): "Routing by data class" (root ADR 0019 TL-12: personal-data stages stay on US routes,
// content stages may go global) lists the stages per `pii_class` once the API sends it; until then an empty state
// says so. Read only (lib/aiGateway stagesByDataClass).

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import {
  formatUsd, Badge, Button, ConfirmModal, DataTable, EmptyState, ErrorState, K, LoadingScreen, Section, Select, Spinner, apiGet, apiSend,
  mono, useFormat, useLocalized, useT, useToast, type ColumnDef, SPACE, TYPE, negSpace,
} from "../../_kit";
import {
  accountRouteMatters, actorLabel, invariantByStage, stagesByDataClass, type Invariant, type InvariantStage,
} from "@/lib/aiGateway";
import { accountName } from "@/lib/awsAccounts";
import { useAccountText, useAwsAccounts } from "../_components/useAwsAccounts";
import {
  HIDDEN_STAGES, ROLE_TONE, STAGE_GROUPS, STAGE_LABELS, type StageConfigRow, type StageRoute, withVia,
} from "./llmShared";
import { STAGE_GROUP_LABELS_VI, STAGE_LABELS_VI } from "./llmShared.vi";
import { LlmAvailabilityCard } from "./LlmAvailabilityCard";
import { StageCoverageCard } from "./StageCoverageCard";
import { MODELS } from "./models.messages";
import {
  ChangeEvidenceFields, EMPTY_EVIDENCE, evidenceBody, evidenceReady, needsEvidence,
  type ChangeEvidence,
} from "./ChangeEvidenceFields";
import { StageRouteEditor } from "./StageRouteEditor";
import { usePageAccess } from "./usePageAccess";
import { useDomainText } from "./useDomainText";
import { useReasonRule } from "../_components/usePageLimits";

const STAGE_GROUP_LABELS: Record<string, string> = Object.fromEntries(STAGE_GROUPS.map((g) => [g.key, g.label]));

export const LLM_CONFIG_KEY = ["llm-config"] as const;

interface LlmConfigResp {
  stages: StageConfigRow[];
}

const small = { fontSize: TYPE.caption, color: K.muted2, lineHeight: 1.5 } as const;

// ── Route line (read-only summary of chain + shadow) ───────────────────────────────────────────────────────────────
function RouteLine({ route }: { route?: StageRoute }) {
  const t = useT(MODELS);
  if (!route || route.chain.length === 0) return null;
  const chip = (label: string, via: string | null | undefined, key: string, tone: "main" | "fb" | "shadow") => (
    <Badge key={key} tone={tone === "main" ? "accent" : "neutral"} dot={false}>
      <span style={{ fontWeight: tone === "main" ? 600 : 400, opacity: tone === "shadow" ? 0.75 : 1 }}>
        {label}{via ? ` · ${via}` : ""}
      </span>
    </Badge>
  );
  return (
    <div data-testid="llm-route-line" style={{
      width: "100%", display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.caption, color: K.muted2,
    }}>
      <span>{t("route")}</span>
      {route.chain.map((i, n) => (
        <span key={`${i.model_id}-${n}`} style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
          {n > 0 && <span aria-hidden>→</span>}
          {chip(i.label, i.via, i.model_id, n === 0 ? "main" : "fb")}
        </span>
      ))}
      {route.shadow && (
        <>
          <span style={{ marginLeft: SPACE.sm }}>{t("shadowCompare", route.shadow.sample_pct)}</span>
          {chip(route.shadow.label, route.shadow.via, "shadow", "shadow")}
        </>
      )}
    </div>
  );
}

// ── Failure-domain badge (AA-1018 invariant, report only) ─────────────────────────────────────────────────────────
function DomainBadge({ result }: { result: InvariantStage }) {
  const t = useT(MODELS);
  const domainText = useDomainText();
  const others = result.other_domains.map((d) => domainText(d)).filter(Boolean).join("; ");
  // AA-642 A1: a declared degrade mode passes the rule without a second domain (status "degrade").
  const degrade = result.status === "degrade" && result.degrade_mode;
  const why = degrade ? t("domainDegradeWhy", t("degradeMode", result.degrade_mode ?? ""))
    : result.ok ? t("domainOkWhy", others)
    : result.primary_domain ? t("domainBreachOne", domainText(result.primary_domain) ?? "") : t("domainBreachNone");
  return (
    <span data-testid={`llm-domain-${result.stage}`} title={why}
      style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, minWidth: 0, flexWrap: "wrap" }}>
      <Badge tone={degrade ? "info" : result.ok ? "success" : "warning"} dot={false}
        style={{ whiteSpace: "nowrap" }}>
        {degrade ? t("domainDegrade") : result.ok ? t("domainOk") : t("domainBreach")}
      </Badge>
    </span>
  );
}

function DomainLine({ result }: { result: InvariantStage }) {
  const t = useT(MODELS);
  const domainText = useDomainText();
  if (result.ok) return null;
  return (
    <div style={{ fontSize: TYPE.caption, color: K.amber, lineHeight: 1.5 }}>
      {result.primary_domain ? t("domainBreachOne", domainText(result.primary_domain) ?? "") : t("domainBreachNone")}
    </div>
  );
}

// ── Primary-model row (PATCH /llm-config/{stage}) + its route editor ───────────────────────────────────────────────
function ModelRow({ row, showAccount, domain }: {
  row: StageConfigRow; showAccount: boolean; domain?: InvariantStage;
}) {
  const t = useT(MODELS);
  const rule = useReasonRule("high_impact");
  const { formatDateTime } = useFormat();
  const stageLabels = useLocalized({ en: STAGE_LABELS, vi: STAGE_LABELS_VI });
  const toast = useToast();
  const qc = useQueryClient();
  const [modelId, setModelId] = useState(row.model_id);
  const [accountRoute, setAccountRoute] = useState(row.account_route ?? "");
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState("");
  const [evidence, setEvidence] = useState<ChangeEvidence>(EMPTY_EVIDENCE);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);
  const awsAccounts = useAwsAccounts();
  const accountText = useAccountText();
  // AA-1025 C1 follow-up: a session the API would refuse sees the route as text: selects locked, no Save.
  const locked = !usePageAccess().can("routing");

  const accountSelect = showAccount && row.account_route_options.length > 0;
  const dirty = modelId !== row.model_id || (accountSelect && accountRoute !== (row.account_route ?? ""));
  const modelLabel = (id: string) => {
    const o = row.options.find((x) => x.model_id === id);
    return o ? withVia(o.label, o.via) : id;
  };
  // A route outside the options (a non-Claude stage has none) still shows the account ID, never the key (AA-998).
  const acctLabel = (v: string) =>
    row.account_route_options.find((o) => o.value === v)?.label ?? accountName(v, awsAccounts, accountText);

  // A new primary model of a writer / judge stage needs its evidence (an account-only save does not).
  const askEvidence = needsEvidence(row.role, row.stage, row.gated) && modelId !== row.model_id;

  const mut = useMutation({
    mutationFn: (body: { model_id: string; account_route: string | null; eval_run_id?: string;
                         break_glass_reason?: string }) =>
      apiSend<StageConfigRow & { warnings?: string[] }>(`/api/admin/llm-config/${row.stage}`,
        { method: "PATCH", body, admin: true }),
    onSuccess: (data) => {
      const warning = data?.warnings?.[0];
      if (warning) toast.info(t("savedWithWarning", warning));
      else toast.success(t("modelSaved", row.stage));
      setError("");
      setEvidence(EMPTY_EVIDENCE);
      qc.invalidateQueries({ queryKey: LLM_CONFIG_KEY });
    },
    onError: (e) => {
      setError(e instanceof Error ? e.message : t("saveFailed"));
      setModelId(row.model_id);
      setAccountRoute(row.account_route ?? "");
    },
  });

  function confirmSave() {
    if (askEvidence && !evidenceReady(evidence, rule)) {
      setEvidenceError(t("evidenceMissing", rule.range));
      return;
    }
    setConfirming(false);
    setError("");
    setEvidenceError(null);
    // Hidden select: send the row's own route back, so a model change never moves the stage to another account.
    const route = accountSelect ? accountRoute || null : row.account_route;
    mut.mutate({ model_id: modelId, account_route: route, ...(askEvidence ? evidenceBody(evidence) : {}) });
  }

  const saving = mut.isPending;
  const selected = row.options.find((o) => o.model_id === modelId);
  const nextRoute = accountSelect ? accountRoute : row.account_route ?? "";

  return (
    <div data-testid={`llm-model-row-${row.stage}`} style={{
      display: "flex", flexDirection: "column", gap: SPACE.sm, padding: `${SPACE.md} 0`, borderBottom: `1px solid ${K.line2}`,
    }}>
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap" }}>
        <div style={{ minWidth: 0, flex: "1 1 200px" }}>
          <div style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.ink, fontWeight: 600 }}>{row.stage}</div>
          <div style={{ fontSize: TYPE.caption, color: K.muted2 }}>
            {stageLabels[row.stage] ?? STAGE_LABELS[row.stage] ?? row.stage}
          </div>
        </div>
        <Badge tone={ROLE_TONE[row.role] ?? "neutral"} dot={false}>{row.role}</Badge>
        {domain && <DomainBadge result={domain} />}
        {row.is_active === false && (
          <span data-testid={`llm-stage-off-${row.stage}`} title={t("stageOffWhy", row.disabled_reason ?? "—")}>
            <Badge tone="danger" dot={false} style={{ whiteSpace: "nowrap" }}>{t("stageOff")}</Badge>
          </span>
        )}
        <Select size="sm" data-testid={`llm-model-select-${row.stage}`} aria-label={t("primaryFor", row.stage)}
          value={modelId} onChange={(e) => setModelId(e.target.value)} disabled={saving || locked}
          style={{ flex: "1 1 260px", minWidth: 0 }}
          options={row.options.map((o) => ({
            value: o.model_id, disabled: !o.available,
            label: `${withVia(o.label, o.via)}${!o.available ? t("notAvailable") : ""}`,
          }))} />
        {!selected?.available && selected?.reason ? (
          <span title={selected.reason} style={{ display: "inline-flex", color: K.amber }}>
            <AlertTriangle size={13} />
          </span>
        ) : null}
        {accountSelect && (
          <Select size="sm" data-testid={`llm-account-select-${row.stage}`} aria-label={t("accountFor", row.stage)}
            value={accountRoute} onChange={(e) => setAccountRoute(e.target.value)} disabled={saving || locked}
            style={{ flex: "0 1 180px", minWidth: 0 }}
            options={row.account_route_options.map((o) => ({ value: o.value, label: o.label }))} />
        )}
        <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap" }}>
          {error && <span style={{ fontSize: TYPE.caption, color: K.danger }}>{error}</span>}
          <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>
            {row.updated_at ? formatDateTime(row.updated_at) : "—"} ·{" "}
            {actorLabel(row, t("staffMember"), (ref) => t("staffLogin", ref)) ?? "—"}
          </span>
          {!locked && (
            <Button variant="secondary" size="sm" disabled={!dirty || saving} onClick={() => setConfirming(true)}
              testId={`llm-model-save-${row.stage}`}>
              {saving ? <Spinner size={12} /> : null}
              {saving ? t("saving") : t("save")}
            </Button>
          )}
        </div>
      </div>

      <RouteLine route={row.route} />
      {domain && <DomainLine result={domain} />}

      {/* AA-686 — fallback chain + shadow A/B editor */}
      <StageRouteEditor row={row} readOnly={locked} />

      <ConfirmModal
        open={confirming}
        onClose={() => { setConfirming(false); setEvidenceError(null); }}
        onConfirm={confirmSave}
        title={t("changeModelTitle", row.stage)}
        confirmLabel={t("confirmChange")}
        body={
          <div>
            <p style={{ fontSize: TYPE.small, color: K.muted, marginTop: 0, marginBottom: SPACE.md }}>{t("changeModelBody")}</p>
            <div style={{
              background: K.line2, borderRadius: 8, padding: `${SPACE.sm} ${SPACE.md}`, fontSize: TYPE.small, fontFamily: mono,
              color: K.ink2,
            }}>
              {modelLabel(row.model_id)}{row.account_route ? ` (${acctLabel(row.account_route)})` : ""}
              {" → "}
              {modelLabel(modelId)}{nextRoute ? ` (${acctLabel(nextRoute)})` : ""}
            </div>
            {askEvidence && (
              <ChangeEvidenceFields stage={row.stage} value={evidence} error={evidenceError}
                onChange={(next) => { setEvidence(next); setEvidenceError(null); }} />
            )}
          </div>
        }
      />
    </div>
  );
}

// ── Jev questions per stage (read-only) ────────────────────────────────────────────────────────────────────────────
interface JevQuestionRow {
  question_key: string; stage: string; kind: string; mode: "off" | "shadow" | "enforce";
  accept_floor: number | null; reject_ceiling: number | null; calibration_ref: string | null;
  verdicts: number; acted: number; cost_usd: number;
}
interface JevSummaryResp { questions?: JevQuestionRow[] }

const MODE_TONE = { off: "neutral", shadow: "info", enforce: "accent" } as const;

function JevStagesCard() {
  const t = useT(MODELS);
  const q = useQuery({
    queryKey: ["decisions-summary", 7],
    queryFn: () => apiGet<JevSummaryResp>("/api/admin/decisions/summary?days=7", { admin: true }),
  });
  const rows = useMemo(() => q.data?.questions ?? [], [q.data]);
  const columns = useMemo<ColumnDef<JevQuestionRow, unknown>[]>(() => [
    { accessorKey: "stage", header: t("colStage"),
      cell: (c) => <span style={{ fontFamily: mono }}>{c.row.original.stage}</span> },
    { accessorKey: "question_key", header: t("colQuestion"),
      cell: (c) => <span style={{ fontFamily: mono }}>{c.row.original.question_key}</span> },
    { accessorKey: "mode", header: t("colMode"),
      cell: (c) => <Badge tone={MODE_TONE[c.row.original.mode] ?? "neutral"} dot={false}>{c.row.original.mode}</Badge> },
    { id: "bands", header: t("colBands"), enableSorting: false,
      cell: (c) => (
        <span style={{ fontFamily: mono }}>{c.row.original.accept_floor ?? "—"} / {c.row.original.reject_ceiling ?? "—"}</span>
      ) },
    { id: "calibration", header: t("colCalibration"), accessorFn: (r) => (r.calibration_ref ? 1 : 0),
      cell: (c) => (
        <span style={{ color: K.muted }}>{c.row.original.calibration_ref ? t("calibrated") : t("notCalibrated")}</span>
      ) },
    { id: "verdicts", header: t("colVerdicts"), accessorKey: "verdicts", meta: { align: "right" },
      cell: (c) => <span style={{ fontFamily: mono }}>{t("verdictsActed", c.row.original.verdicts, c.row.original.acted)}</span> },
    { id: "cost", header: t("colCost7d"), accessorKey: "cost_usd", meta: { align: "right" },
      cell: (c) => <span style={{ fontFamily: mono }}>{formatUsd(c.row.original.cost_usd)}</span> },
  ], [t]);
  return (
    <Section title={t("jevTitle")}
      description={<>{t("jevIntroA")} <b>{t("jevIntroB")}</b> {t("jevIntroC")}{" "}
        <a href="/admin/decisions" style={{ color: K.accentDeep }}>{t("jevDecisions")}</a>.</>}
      padded={false}>
      <DataTable<JevQuestionRow>
        tableId="ai-gateway-jev-stages" data={rows} columns={columns} getRowId={(r) => r.question_key}
        loading={q.isLoading} error={q.isError ? t("loadJevStagesError") : null} onRetry={() => q.refetch()}
        searchable={false} paginate={false} stickyHeader={false} tableMinWidth={760}
        emptyTitle={t("noJevQuestions")}
      />
    </Section>
  );
}

// ── the tab ────────────────────────────────────────────────────────────────────────────────────────────────────────
export default function RoutingTab() {
  const t = useT(MODELS);
  const groupLabels = useLocalized({ en: STAGE_GROUP_LABELS, vi: STAGE_GROUP_LABELS_VI });
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: LLM_CONFIG_KEY,
    queryFn: () => apiGet<LlmConfigResp>("/api/admin/llm-config", { admin: true }),
  });
  const rows = useMemo(() => data?.stages ?? [], [data]);
  const showAccount = useMemo(() => accountRouteMatters(rows), [rows]);
  // Same cache as the availability card above (one read for both).
  const avail = useQuery({
    queryKey: ["llm-availability", 24],
    queryFn: () => apiGet<{ invariant?: Invariant }>("/api/admin/llm-availability?hours=24", { admin: true }),
    refetchInterval: 60_000,
  });
  const domains = useMemo(() => invariantByStage(avail.data?.invariant), [avail.data]);

  if (isLoading && !data) return <LoadingScreen message={t("loadingConfig")} />;
  if (isError || !data) {
    return (
      <ErrorState message={`${t("loadConfigError")}${error instanceof Error ? `: ${error.message}` : ""}`}
        onRetry={() => refetch()} />
    );
  }

  const byStage = Object.fromEntries(rows.map((r) => [r.stage, r]));
  return (
    <div data-testid="ai-gateway-routing-ready"
      style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.lg }}>
      <LlmAvailabilityCard />
      <StageCoverageCard />
      <p style={{ ...small, margin: 0 }}>
        {t("stagesIntroA")} <b>{t("stagesIntroB")}</b>{t("stagesIntroC")} <b>{t("stagesIntroD")}</b>{" "}
        {t("stagesIntroE")}
        {!showAccount && <> {t("accountHidden")}</>}
      </p>
      {STAGE_GROUPS.map((group) => {
        const stages = group.stages.filter((s) => !HIDDEN_STAGES.has(s) && byStage[s]);
        if (stages.length === 0) return null;
        return (
          <Section key={group.key} title={groupLabels[group.key] ?? group.label}>
            <div style={{ marginTop: negSpace(3) }}>
              {stages.map((stage) => (
                <ModelRow key={stage} row={byStage[stage]} showAccount={showAccount} domain={domains[stage]} />
              ))}
            </div>
          </Section>
        );
      })}
      <DataClassCard rows={rows} />
      <JevStagesCard />
    </div>
  );
}

// ── Routing by data class (AA-1039) ────────────────────────────────────────────────────────────────────────────────
function DataClassCard({ rows }: { rows: StageConfigRow[] }) {
  const t = useT(MODELS);
  const stageLabels = useLocalized({ en: STAGE_LABELS, vi: STAGE_LABELS_VI });
  const summary = stagesByDataClass(rows.filter((r) => !HIDDEN_STAGES.has(r.stage)));
  const name = (s: string) => stageLabels[s] ?? s;
  const line = (label: string, note: string, stages: string[], testId: string) => (
    <div data-testid={testId} style={{ display: "grid", gap: SPACE.xs }}>
      <div style={{ fontSize: TYPE.small, color: K.ink, fontWeight: 600 }}>
        {label} <span style={{ ...small, fontWeight: 400 }}>{note}</span>
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs }}>
        {stages.length === 0 ? <span style={small}>{t("dataClassNone")}</span>
          : stages.map((s) => <Badge key={s} tone="neutral" dot={false}>{name(s)}</Badge>)}
      </div>
    </div>
  );
  return (
    <Section title={t("dataClassTitle")}>
      <div data-testid="ai-gateway-data-class" style={{ display: "grid", gap: SPACE.md }}>
        <p style={{ ...small, margin: 0 }}>{t("dataClassIntro")}</p>
        {summary ? (
          <>
            {line(t("dataClassPii"), t("dataClassPiiNote"), summary.pii, "ai-gateway-data-class-pii")}
            {line(t("dataClassContent"), t("dataClassContentNote"), summary.content, "ai-gateway-data-class-content")}
            {summary.unclassified.length > 0 && line(t("dataClassUnset"), t("dataClassUnsetNote"),
              summary.unclassified, "ai-gateway-data-class-unset")}
            {summary.freeText && line(t("dataClassFreeText"), t("dataClassFreeTextNote"), summary.freeText,
              "ai-gateway-data-class-free-text")}
          </>
        ) : (
          <EmptyState title={t("dataClassEmptyTitle")} description={t("dataClassEmptyBody")} />
        )}
      </div>
    </Section>
  );
}
