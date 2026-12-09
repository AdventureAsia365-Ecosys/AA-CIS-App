"use client";
// app/admin/tenant-qa/quality/page.tsx — AA-769 "08 · Content Quality".
//
// Since AA-770 the tenant always receives T2/T9 content and sees no gate, score, held state or
// flag. This page is where AA admins see all of it, for every tenant, to improve the system:
//   Pieces        — every T9 piece: final status (held = admin label), failed blocking gates and
//                   warn flags read from gate_ledger (never held_reason, which names only the first
//                   gate), attempts, LLM cost; drawer = highlighted text + writer inputs.
//   Tour versions — every T2 tenant tour version with its score / QA state / escalations;
//                   AA-802: the drawer corrects a sentence in the tenant's unpublished copy.
//   Gate stats    — per gate and channel: runs, fails, blocking fails; per tenant outcomes.
// AA-1039 (R6 rest): the Place cards tab moved to AA Catalogue › Place cards (/admin/places/cards, same roles);
//   `?tab=cards` answers 307 there (lib/adminIa.ts ADMIN_ROUTE_MOVES).
// AA-791: Pieces has a human-label column + filter (latest label per piece) once migration 231 is
//   applied; the drawer's "Label" section saves one. Before 231 both are hidden.
// UI kit + react-query; view state in the URL (tab, filters, page) like the Jobs page.
// API: /admin/content-quality/* via the BFF.
// AA-994: every string comes from messages.ts / drawer.messages.ts (English default, Vietnamese when picked).
// AA-1127 C4 (S283 UI audit): the QA sub-nav is a row above the content (no 200 px column), the blocking and warning
// gates share one column and the title is capped at 240 px, so every column fits the pane at 1440; the filters wrap
// inside 390 px; the kit table search is off (it searched only the page on screen; the page's own box asks the
// server); dates use the kit format of the UI language.

import { useQuery } from "@tanstack/react-query";
import { useCallback, useMemo, useState, useSyncExternalStore } from "react";
import type { SortingState } from "@tanstack/react-table";
import { SeedLine } from "../../_components/SeedLine";
import { TenantSelect } from "../../_components/TenantSelect";
import type { TenantRef } from "@/lib/tenants";
import SocialContentSubNav, { SocialContentSplit } from "../../_components/SocialContentSubNav";
import {
  formatUsd, K, mono,
  Badge, DataTable, PageHeader, StatusBadge, Tabs, ToastProvider, apiGet, useFormat, useT,
  type ColumnDef,
  PageFrame,
  Input, Select, SPACE, TYPE,
} from "../../../_kit";
import { GATE_LABEL_MESSAGES } from "@/lib/gateLabels.messages";
import PieceDrawer from "./PieceDrawer";
import { LabelBadge } from "./PieceLabel";
import TourVersionDrawer from "./TourVersionDrawer";
import {
  LABEL_NAMES, type GateStat, type Paged, type PieceLabelValue, type PieceRow, type PiecesPage, type TenantStat,
  type VersionRow,
} from "./shared";
import { LABEL_NAME, M, STATUS } from "./messages";
import { useCqText, useLookup } from "./useCqText";

type TabKey = "pieces" | "versions" | "stats";
const PAGE_SIZE = 50;

interface View {
  tab: TabKey; tenant: string; channel: string; status: string; gate: string; q: string; label: string;
  sort: string; dir: "asc" | "desc"; page: number; piece: string | null; version: string | null;
}
const EMPTY: View = { tab: "pieces", tenant: "", channel: "", status: "", gate: "", q: "", label: "", sort: "created_at",
                      dir: "desc", page: 0, piece: null, version: null };

function readView(): View {
  if (typeof window === "undefined") return { ...EMPTY };
  const p = new URLSearchParams(window.location.search);
  const t = p.get("tab");
  return {
    tab: t === "versions" || t === "stats" ? t : "pieces",
    tenant: p.get("tenant") ?? "", channel: p.get("channel") ?? "", status: p.get("status") ?? "",
    gate: p.get("gate") ?? "", q: p.get("q") ?? "", label: p.get("label") ?? "", sort: p.get("sort") ?? "created_at",
    dir: p.get("dir") === "asc" ? "asc" : "desc", page: Math.max(0, (Number(p.get("page")) || 1) - 1),
    piece: p.get("piece"), version: p.get("version"),
  };
}

const noopSubscribe = () => () => {};

function writeView(v: View) {
  if (typeof window === "undefined") return;
  const p = new URLSearchParams();
  (["tenant", "channel", "status", "gate", "q", "label"] as const).forEach((k) => { if (v[k]) p.set(k, v[k]); });
  if (v.tab !== "pieces") p.set("tab", v.tab);
  if (v.sort !== "created_at") p.set("sort", v.sort);
  if (v.dir !== "desc") p.set("dir", v.dir);
  if (v.page) p.set("page", String(v.page + 1));
  if (v.piece) p.set("piece", v.piece);
  if (v.version) p.set("version", v.version);
  const qs = p.toString();
  window.history.replaceState(null, "", qs ? `?${qs}` : window.location.pathname);
}

const inputStyle: React.CSSProperties = {
  fontSize: TYPE.caption, padding: `${SPACE.xs} ${SPACE.sm}`, border: `1px solid ${K.line}`, borderRadius: 6, background: K.card, color: K.ink3,
  maxWidth: "100%",
};
/** The filter row of a tab: wraps, and never wider than the table (390 px). */
const filterRow: React.CSSProperties = {
  display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center", minWidth: 0, maxWidth: "100%",
};

function GateChips({ gates, tone }: { gates: string[]; tone: "danger" | "warning" }) {
  const { gateLabel } = useCqText();
  if (!gates.length) return <span style={{ color: K.muted }}>—</span>;
  return (
    <span style={{ display: "inline-flex", gap: SPACE.xs, flexWrap: "wrap" }}>
      {gates.map((g) => <span key={g} title={g}><Badge tone={tone} dot={false}>{gateLabel(g)}</Badge></span>)}
    </span>
  );
}

/** AA-1127 C4: blocking fails, then warnings, in one bounded column (both stay on screen at 1440). */
function GateResults({ failed, flagged }: { failed: string[]; flagged: string[] }) {
  if (!failed.length && !flagged.length) return <span style={{ color: K.muted }}>—</span>;
  return (
    <span style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, maxWidth: 260 }}>
      {failed.length > 0 && <GateChips gates={failed} tone="danger" />}
      {flagged.length > 0 && <GateChips gates={flagged} tone="warning" />}
    </span>
  );
}

function PieceStatus({ s }: { s: string }) {
  const status = useLookup(STATUS);
  const map: Record<string, string> = { approved: "succeeded", held: "failed", failed: "failed", processing: "running" };
  return <StatusBadge status={map[s] ?? s} label={status(s)} />;
}

// ── Pieces ──────────────────────────────────────────────────────────────────────────────────────
function PiecesTab({ view, update, tenants }: { view: View; update: (p: Partial<View>) => void; tenants: TenantStat[] }) {
  const t = useT(M);
  const g = useT(GATE_LABEL_MESSAGES);
  const labelName = useT(LABEL_NAME);
  const status = useT(STATUS);
  const { gateFilter } = useCqText();
  const { formatDateTime } = useFormat();
  const qs = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(view.page * PAGE_SIZE),
                                   sort: view.sort, sort_dir: view.dir });
  if (view.tenant) qs.set("tenant_id", view.tenant);
  if (view.channel) qs.set("channel", view.channel);
  if (view.status) qs.set("status", view.status);
  if (view.gate) qs.set("gate", view.gate);
  if (view.q) qs.set("q", view.q);
  if (view.label) qs.set("label", view.label);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["cq-pieces", qs.toString()],
    queryFn: () => apiGet<PiecesPage>(`/api/admin/content-quality/pieces?${qs}`, { admin: true }),
  });
  const labelsEnabled = !!data?.labels_enabled;
  const columns = useMemo<ColumnDef<PieceRow, unknown>[]>(() => [
    { id: "created_at", accessorKey: "created_at", header: t("colWritten"),
      cell: (c) => <span style={{ whiteSpace: "nowrap", color: K.muted }}>{formatDateTime(c.row.original.created_at)}</span> },
    { id: "tenant", accessorKey: "tenant_name", header: t("colTenant") },
    { id: "channel", accessorKey: "channel", header: t("colChannel") },
    // AA-863 — under the title: the Segment the piece was written for and its seed place · country,
    // with a warning badge when the seed does not fit the Subject (SeedLine).
    { id: "title", accessorKey: "title", header: t("colTitleSeed"), enableSorting: false,
      cell: (c) => (
        <span style={{ display: "block", maxWidth: 240, minWidth: 0 }}>
          <span style={{ display: "block", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={c.row.original.title ?? ""}>{c.row.original.title ?? "—"}</span>
          <SeedLine seed={c.row.original.seed} showSegment />
        </span>
      ) },
    { id: "status", accessorKey: "status", header: t("colStatus"), cell: (c) => <PieceStatus s={c.row.original.status} /> },
    // AA-791 — the latest human label (and how many people labelled), once migration 231 is applied.
    // Sits right after Status (S239) so it is on screen at 1440 px; the gate-chip columns after it
    // can be wide and used to push it into the horizontal scroll.
    ...(labelsEnabled ? [{ id: "label", header: t("colLabel"), enableSorting: false,
      cell: (c) => {
        const r = c.row.original;
        if (!r.label) return <span style={{ color: K.muted }}>—</span>;
        return (
          <span style={{ display: "inline-flex", gap: SPACE.xs, alignItems: "center" }}>
            <LabelBadge label={r.label} />
            {(r.label_count ?? 0) > 1 && <span style={{ fontSize: TYPE.caption, color: K.muted }}>×{r.label_count}</span>}
          </span>
        );
      } } as ColumnDef<PieceRow, unknown>] : []),
    { id: "gates", header: t("colGateResults"), enableSorting: false,
      cell: (c) => <GateResults failed={c.row.original.failed_gates} flagged={c.row.original.flag_gates} /> },
    { id: "attempt", accessorKey: "attempt_number", header: t("colAttempt"),
      cell: (c) => <span style={{ fontFamily: mono }}>{c.row.original.attempt_number}</span> },
    { id: "cost_usd", accessorKey: "cost_usd", header: t("colCost"),
      cell: (c) => <span style={{ fontFamily: mono }}>{formatUsd(c.row.original.cost_usd, { form: "unit" })}</span> },
  ], [labelsEnabled, t, formatDateTime]);
  const sorting: SortingState = [{ id: view.sort, desc: view.dir === "desc" }];
  return (
    <DataTable<PieceRow>
      data={data?.data ?? []} columns={columns} tableId="admin-content-quality-pieces"
      getRowId={(r) => r.piece_id} loading={isLoading}
      error={error ? (error instanceof Error ? error.message : String(error)) : null} onRetry={() => refetch()}
      serverPagination={{ pageIndex: view.page, pageSize: PAGE_SIZE, total: data?.total ?? 0,
                          onChange: (pageIndex) => update({ page: pageIndex }) }}
      pageSize={PAGE_SIZE} manualSorting sorting={sorting}
      onSortingChange={(next) => { const s = next[0]; update(s ? { sort: s.id, dir: s.desc ? "desc" : "asc", page: 0 } : { sort: "created_at", dir: "desc", page: 0 }); }}
      enableCsv csvFilename="content-quality-pieces" stickyHeader maxBodyHeight="calc(100vh - 380px)" tableMinWidth={1040}
      searchable={false}
      emptyTitle={t("piecesEmpty")} emptyDescription={t("piecesEmptyDesc")}
      onRowClick={(r) => update({ piece: r.piece_id })}
      toolbarExtra={
        <div style={filterRow}>
          <Input value={view.q} onChange={(e) => update({ q: e.target.value, page: 0 })} placeholder={t("searchPieces")}
                 aria-label={t("searchPiecesAria")} style={{ ...inputStyle, minWidth: 180 }} />
          <TenantFilter value={view.tenant} onChange={(tenant) => update({ tenant, page: 0 })} tenants={tenants} />
          <Select value={view.channel} onChange={(e) => update({ channel: e.target.value, page: 0 })} aria-label={t("channelAria")} style={inputStyle}>
            <option value="">{t("allChannels")}</option>
            {["blog", "linkedin", "facebook", "instagram", "tiktok", "email", "landing_page", "ads"].map((c) => <option key={c} value={c}>{c}</option>)}
          </Select>
          <Select value={view.status} onChange={(e) => update({ status: e.target.value, page: 0 })} aria-label={t("statusAria")} style={inputStyle}>
            <option value="">{t("allStatuses")}</option>
            {(["approved", "held", "failed", "processing"] as const).map((s) => <option key={s} value={s}>{status(s)}</option>)}
          </Select>
          <Select value={view.gate} onChange={(e) => update({ gate: e.target.value, page: 0 })} aria-label={t("gateAria")} style={{ ...inputStyle, maxWidth: 220 }}>
            <option value="">{g("anyGate")}</option>
            {gateFilter.active.map((o) => <option key={o.value} value={o.value}>{o.text}</option>)}
            <optgroup label={g("retiredGroup")}>
              {gateFilter.retired.map((o) => <option key={o.value} value={o.value}>{o.text}</option>)}
            </optgroup>
          </Select>
          {labelsEnabled && (
            <Select value={view.label} onChange={(e) => update({ label: e.target.value, page: 0 })} aria-label={t("labelAria")} style={inputStyle}>
              <option value="">{t("anyLabel")}</option>
              <option value="labelled">{t("labelled")}</option>
              <option value="unlabelled">{t("notLabelled")}</option>
              {(Object.keys(LABEL_NAMES) as PieceLabelValue[]).map((l) => <option key={l} value={l}>{labelName(l)}</option>)}
            </Select>
          )}
        </div>
      }
    />
  );
}

// AA-919 S254: the shared admin tenant picker (by name, searchable when there are many). It still offers only the
// tenants of the 30-day stats, as the hand-rolled select did; the tenant in the URL stays picked either way.
function TenantFilter({ value, onChange, tenants }: { value: string; onChange: (id: string) => void; tenants: TenantStat[] }) {
  const t = useT(M);
  const ids = useMemo(() => new Set(tenants.map((t) => t.tenant_id)), [tenants]);
  const offer = useCallback((t: TenantRef) => ids.has(t.tenant_id), [ids]);
  return <TenantSelect inline hideLabel includeInactive offer={offer} value={value} onChange={onChange} placeholder={t("allTenants")} />;
}

// ── T2 tour versions ── (drawer: TourVersionDrawer.tsx, AA-802 silent correction)
function VersionsTab({ view, update, tenants }: { view: View; update: (p: Partial<View>) => void; tenants: TenantStat[] }) {
  const t = useT(M);
  const { bindingLabel } = useCqText();
  const { formatDateTime } = useFormat();
  const qs = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(view.page * PAGE_SIZE) });
  if (view.tenant) qs.set("tenant_id", view.tenant);
  if (view.q) qs.set("q", view.q);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["cq-versions", qs.toString()],
    queryFn: () => apiGet<Paged<VersionRow>>(`/api/admin/content-quality/tour-versions?${qs}`, { admin: true }),
  });
  const columns = useMemo<ColumnDef<VersionRow, unknown>[]>(() => [
    { accessorKey: "created_at", header: t("colWritten"), cell: (c) => <span style={{ color: K.muted, whiteSpace: "nowrap" }}>{formatDateTime(c.row.original.created_at)}</span> },
    { accessorKey: "tenant_name", header: t("colTenant") },
    { accessorKey: "tour_name", header: t("colTour") },
    { accessorKey: "version_number", header: t("colVersion") },
    { accessorKey: "status", header: t("colStatus") },
    { accessorKey: "quality_score", header: t("colScore"), cell: (c) => <span style={{ fontFamily: mono }}>{c.row.original.quality_score ?? "—"}</span> },
    { accessorKey: "qa_status", header: t("colQa"), cell: (c) => <span>{c.row.original.qa_status ?? "—"}{c.row.original.qa_auto_passed ? t("qaAuto") : ""}</span> },
    { id: "judge_binding", accessorKey: "judge_binding", header: t("colSetBy"), enableSorting: false,
      cell: (c) => <span style={{ whiteSpace: "nowrap" }}>{bindingLabel(c.row.original.judge_binding)}</span> },
    { id: "brand_claims_flagged", accessorKey: "brand_claims_flagged", header: t("colBrandClaims"), enableSorting: false,
      cell: (c) => {
        const n = c.row.original.brand_claims_flagged;
        return n == null ? <span style={{ color: K.muted }}>—</span> : n === 0 ? <span style={{ color: K.muted }}>0</span>
          : <Badge tone="warning" dot={false}>{t("notInSource", n)}</Badge>;
      } },
    { accessorKey: "escalations", header: t("colEscalations") },
    { accessorKey: "cost_usd", header: t("colCost"), cell: (c) => <span style={{ fontFamily: mono }}>{formatUsd(c.row.original.cost_usd, { form: "unit" })}</span> },
  ], [t, bindingLabel, formatDateTime]);
  return (
    <DataTable<VersionRow>
      data={data?.data ?? []} columns={columns} tableId="admin-content-quality-versions" getRowId={(r) => r.id}
      loading={isLoading} error={error ? String(error) : null} onRetry={() => refetch()}
      serverPagination={{ pageIndex: view.page, pageSize: PAGE_SIZE, total: data?.total ?? 0, onChange: (i) => update({ page: i }) }}
      pageSize={PAGE_SIZE} enableCsv csvFilename="content-quality-t2" stickyHeader tableMinWidth={980} searchable={false}
      emptyTitle={t("versionsEmpty")} onRowClick={(r) => update({ version: r.id })}
      toolbarExtra={
        <div style={filterRow}>
          <Input value={view.q} onChange={(e) => update({ q: e.target.value, page: 0 })} placeholder={t("searchTour")} aria-label={t("searchToursAria")} style={inputStyle} />
          <TenantFilter value={view.tenant} onChange={(tenant) => update({ tenant, page: 0 })} tenants={tenants} />
        </div>
      }
    />
  );
}

// ── Gate stats ──────────────────────────────────────────────────────────────────────────────────
function StatsTab({ gates, tenants, loading }: { gates: GateStat[]; tenants: TenantStat[]; loading: boolean }) {
  const t = useT(M);
  const { gateLabel } = useCqText();
  const gateCols = useMemo<ColumnDef<GateStat, unknown>[]>(() => [
    { accessorKey: "gate", header: t("colGate"), cell: (c) => <span><b>{gateLabel(c.row.original.gate)}</b> <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.muted }}>{c.row.original.gate}</span></span> },
    { accessorKey: "channel", header: t("colChannel") },
    { accessorKey: "runs", header: t("colRuns") },
    { accessorKey: "failed", header: t("colFailed") },
    { accessorKey: "blocking_failed", header: t("colBlockingFails") },
    { id: "rate", header: t("colFailRate"), accessorFn: (r) => (r.runs ? r.failed / r.runs : 0),
      cell: (c) => <span style={{ fontFamily: mono }}>{Math.round((c.getValue() as number) * 100)}%</span> },
  ], [t, gateLabel]);
  const tenantCols = useMemo<ColumnDef<TenantStat, unknown>[]>(() => [
    { accessorKey: "tenant_name", header: t("colTenant") },
    { accessorKey: "pieces", header: t("colPieces") },
    { accessorKey: "approved", header: t("colApproved") },
    { accessorKey: "held", header: t("colHeld") },
    { accessorKey: "failed", header: t("colFailed") },
    { accessorKey: "cost_usd", header: t("colLlmCost"), cell: (c) => <span style={{ fontFamily: mono }}>{formatUsd(c.row.original.cost_usd, { form: "unit" })}</span> },
  ], [t]);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg }}>
      <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("statsNote")}</div>
      <DataTable<GateStat> data={gates} columns={gateCols} tableId="admin-cq-gate-stats" getRowId={(r) => `${r.gate}-${r.channel}`}
                           loading={loading} enableCsv csvFilename="gate-stats" pageSize={50} emptyTitle={t("statsEmpty")} />
      <DataTable<TenantStat> data={tenants} columns={tenantCols} tableId="admin-cq-tenant-stats" getRowId={(r) => r.tenant_id}
                             loading={loading} pageSize={25} emptyTitle={t("statsEmpty")} />
    </div>
  );
}

function Page() {
  const t = useT(M);
  const tabs: { key: TabKey; label: string }[] = [
    { key: "pieces", label: t("tabPieces") },
    { key: "versions", label: t("tabVersions") },
    { key: "stats", label: t("tabStats") },
  ];
  // The server renders EMPTY; the URL is read only once hydrated (server snapshot false). Reading
  // window.location in the first render made deep links (?piece=, ?tab=) a hydration mismatch
  // (React #418) and the root re-render reset the dark theme.
  const hydrated = useSyncExternalStore(noopSubscribe, () => true, () => false);
  const [edited, setEdited] = useState<View | null>(null);
  const view = edited ?? (hydrated ? readView() : EMPTY);
  const update = (patch: Partial<View>) => { const n = { ...view, ...patch }; writeView(n); setEdited(n); };
  const stats = useQuery({
    queryKey: ["cq-stats"],
    queryFn: () => apiGet<{ gates: GateStat[]; tenants: TenantStat[] }>(`/api/admin/content-quality/stats?days=30`, { admin: true }),
  });
  const tenants = stats.data?.tenants ?? [];
  return (
    <PageFrame>
      <PageHeader title={t("title")} description={t("description")} />
      <SocialContentSplit gap={16} stack>
        <SocialContentSubNav active="content_quality" />
        {/* width/maxWidth 100%: in the phone column layout (SocialContentSplit < 980px) a flex-start child would
            shrink-wrap to its widest row and overflow the page (UI smoke, 390px). */}
        <div data-testid="content-quality-ready" style={{ flex: 1, minWidth: 0, width: "100%", maxWidth: "100%", display: "flex", flexDirection: "column", gap: SPACE.md }}>
          <Tabs tabs={tabs} active={view.tab} onChange={(k) => update({ ...EMPTY, tab: k as TabKey })} />
          {view.tab === "pieces" && <PiecesTab view={view} update={update} tenants={tenants} />}
          {view.tab === "versions" && <VersionsTab view={view} update={update} tenants={tenants} />}
          {view.tab === "stats" && <StatsTab gates={stats.data?.gates ?? []} tenants={tenants} loading={stats.isLoading} />}
        </div>
      </SocialContentSplit>
      {view.piece && <PieceDrawer pieceId={view.piece} onClose={() => update({ piece: null })} />}
      {view.version && <TourVersionDrawer id={view.version} onClose={() => update({ version: null })} />}
    </PageFrame>
  );
}

export default function ContentQualityPage() {
  return <ToastProvider><Page /></ToastProvider>;
}
