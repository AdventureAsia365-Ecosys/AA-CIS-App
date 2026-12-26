"use client";
// app/admin/tenants/page.tsx — the tenant list. AA-1308: the status counts are filter tabs (in the URL, `?status=`), a
// "Usage vs quota" column, and the actions of a row in one kit menu; the activity of the last 7 days is under the list,
// so on a phone the first tenant is on the first screen (measured by the browser test tenants-list.spec.ts).
// AA-473: Gate A removed entirely (ADR-2026-038 §0.2) — a new tenant is is_active=true
// immediately, no onboarding approval step left.
// AA-797: three states (active / suspended / offboarded). Suspend <-> resume is a confirmed PATCH; Offboard (reason
// required) replaces the old unaudited Delete; Restore (tech lead decision, 14/10/2026) brings an offboarded tenant
// back with its data and settings. All of them: _components/TenantRowMenu.tsx.
// AA-994: text in the UI language (messages.ts); values from the API stay as sent.
// AA-1116: New tenant (./_components/CreateTenantModal) runs the tenant_provision saga with its add-ons; a CRM add-on
// sets up the CRM agency and invites its owner in the same request.
// AA-1035 (directory capability UI): the write controls follow the role (lib/tenantDirectory.ts): New tenant and
// Offboard / Restore need tenant.write, Suspend / Resume tenant.write or billing.write, and the
// unmapped-markets notice (tenant.read) is not even fetched for the desk roles. The backend stays the authority.

import { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle, Globe, Plus, RefreshCw } from "lucide-react";
import {
  Badge, Button, Callout, DataTable, K, LinkButton, Modal, PageFrame, PageHeader, SPACE, Section, TYPE, Tabs, mono,
  serif, tabFromSearch, useAdminIdentity, useCanWrite, useT, NEG_HAIRLINE, type ColumnDef,
} from "../../_kit";
import { legacyTenantLinkTarget, tenant360Href } from "@/lib/adminIa";
import { tenantDirectoryControls } from "@/lib/tenantDirectory";
import { CreateTenantModal, OutcomeList, type TenantNotice } from "./_components/CreateTenantModal";
import { PanelError, PanelLoading } from "./_components/PanelState";
import { TenantRowMenu, type RestoreResult } from "./_components/TenantRowMenu";
import { PLAN_BADGE, TENANT_STATUS_STYLE, TenantStatusBadge, tenantStatus } from "./_components/TenantStatus";
import { TenantUsageCell } from "./_components/TenantUsage";
import type { Lifecycle, Tenant } from "./_components/tenantRow";
import { showParam } from "./_components/showParam";
import { useTenants } from "./_components/useTenants";
import { TenantActivity } from "./TenantActivity";
import { TEN } from "./messages";

const STATUS_TABS = ["all", "active", "suspended", "offboarded"] as const;
type StatusFilter = (typeof STATUS_TABS)[number];

const showStatus = (key: string) => showParam("status", key);

// ─── Lifecycle Bar ────────────────────────────────────────────────────────────

function StatPill({ n, label, color }: { n: number; label: string; color: string }) {
  return (
    <span title={label} style={{
      display: "inline-flex", alignItems: "center", gap: SPACE["2xs"],
      fontSize: TYPE.caption, fontWeight: n > 0 ? 600 : 400,
      color: n > 0 ? color : K.muted2,
    }}>
      <span style={{ width: 6, height: 6, borderRadius: "50%", background: n > 0 ? color : K.line, flexShrink: 0 }} />
      {n}
    </span>
  );
}


function LifecycleBar({ lc }: { lc: Lifecycle }) {
  const t = useT(TEN);
  const sourceTotal = lc.source_active + lc.source_superseded + lc.source_trashed;
  const masterTotal = lc.master_active + lc.master_inactive + lc.master_trashed;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      {/* Source row */}
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm }}>
        <span style={{ fontSize: TYPE.caption, color: K.muted2, width: 42, flexShrink: 0 }}>{t("source")}</span>
        <div style={{ display: "flex", gap: SPACE.sm }}>
          <StatPill n={lc.source_active}     label={t("active")}     color={K.success} />
          <StatPill n={lc.source_superseded} label={t("superseded")} color={K.accentDeep} />
          <StatPill n={lc.source_trashed}    label={t("trashed")}    color={K.danger} />
        </div>
        {sourceTotal > 0 && (
          <span style={{ fontSize: TYPE.caption, color: K.muted2, marginLeft: "auto", whiteSpace: "nowrap" }}>{t("total", sourceTotal)}</span>
        )}
      </div>
      {/* Master row */}
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm }}>
        <span style={{ fontSize: TYPE.caption, color: K.muted2, width: 42, flexShrink: 0 }}>{t("master")}</span>
        <div style={{ display: "flex", gap: SPACE.sm }}>
          <StatPill n={lc.master_active}   label={t("active")}   color={K.success} />
          <StatPill n={lc.master_inactive} label={t("inactive")} color={K.muted} />
          <StatPill n={lc.master_trashed}  label={t("trashed")}  color={K.danger} />
        </div>
        {masterTotal > 0 && (
          <span style={{ fontSize: TYPE.caption, color: K.muted2, marginLeft: "auto", whiteSpace: "nowrap" }}>{t("total", masterTotal)}</span>
        )}
      </div>
    </div>
  );
}

// ─── Result dialog (create / restore) ─────────────────────────────────────────

function TenantNoticeModal({ notice, onClose }: { notice: TenantNotice; onClose: () => void }) {
  const t = useT(TEN);
  return (
    <Modal
      open
      onClose={onClose}
      width={460}
      ariaLabel={notice.title}
      testId="tenant-notice-modal"
      footer={<Button variant="primary" onClick={onClose}>{t("done")}</Button>}
    >
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, marginBottom: SPACE.sm, fontFamily: serif, fontSize: TYPE.h3,
        fontWeight: 600, color: K.success }}>
        <CheckCircle size={20} color={K.success} />
        {notice.title}
      </div>
      <p style={{ fontSize: TYPE.small, color: K.muted, margin: 0 }}>
        <strong style={{ color: K.ink }}>{notice.tenant_name}</strong> {notice.note}
      </p>
      {notice.outcome && <OutcomeList rows={notice.outcome} />}
    </Modal>
  );
}


// ─── The list ─────────────────────────────────────────────────────────────────

const NO_LIFECYCLE: Lifecycle = {
  source_active: 0, source_superseded: 0, source_trashed: 0, master_active: 0, master_inactive: 0, master_trashed: 0,
};

function TenantName({ tenant }: { tenant: Tenant }) {
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ fontWeight: 600, color: K.ink, fontSize: TYPE.small, overflowWrap: "anywhere" }}>{tenant.name}</div>
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.xs, marginTop: SPACE["2xs"], flexWrap: "wrap" }}>
        <code style={{ fontSize: TYPE.caption, color: K.muted, fontFamily: mono }}>{tenant.slug}</code>
        {tenant.country && (
          <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE["2xs"], fontSize: TYPE.caption, color: K.muted }}>
            <Globe size={10} aria-hidden="true" />
            {tenant.country}
          </span>
        )}
      </div>
    </div>
  );
}

function TenantPlan({ tenant }: { tenant: Tenant }) {
  const t = useT(TEN);
  return (
    <div>
      <Badge tone={PLAN_BADGE[tenant.plan_tier] ?? "neutral"}>{tenant.plan_tier}</Badge>
      <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE.xs }}>
        {tenant.posts_per_week != null ? t("postsPerWeek", tenant.posts_per_week) : "—"}
      </div>
    </div>
  );
}

function TenantsTable({ tenants, filtered, onOpen, menu }: {
  tenants: Tenant[]; filtered: boolean; onOpen: (tenantId: string) => void; menu: (x: Tenant) => React.ReactNode;
}) {
  const t = useT(TEN);
  const columns: ColumnDef<Tenant, unknown>[] = [
    { id: "tenant", header: t("colTenant"), accessorKey: "name", cell: ({ row }) => <TenantName tenant={row.original} /> },
    { id: "plan", header: t("plan"), accessorKey: "plan_tier", cell: ({ row }) => <TenantPlan tenant={row.original} /> },
    { id: "usage", header: t("colUsage"), accessorFn: (x) => x.this_month.quota_tours_pct,
      cell: ({ row }) => <TenantUsageCell tenant={row.original} /> },
    { id: "lifecycle", header: t("colLifecycle"), accessorFn: (x) => (x.lifecycle ?? NO_LIFECYCLE).source_active,
      cell: ({ row }) => <div style={{ minWidth: 180 }}><LifecycleBar lc={row.original.lifecycle ?? NO_LIFECYCLE} /></div> },
    { id: "status", header: t("colStatus"), accessorFn: (x) => tenantStatus(x),
      cell: ({ row }) => <TenantStatusBadge tenant={row.original} /> },
    { id: "actions", header: "", enableSorting: false, enableHiding: false, meta: { align: "right" },
      cell: ({ row }) => menu(row.original) },
  ];
  return (
    <DataTable<Tenant>
      tableId="admin-tenants"
      caption={t("title")}
      data={tenants}
      columns={columns}
      getRowId={(x) => x.tenant_id}
      onRowClick={(x) => onOpen(x.tenant_id)}
      rowTestId={() => "tenant-row"}
      searchPlaceholder={t("searchTenants")}
      searchLabel={t("searchTenants")}
      searchText={(x) => [x.name, x.slug, x.tenant_id, x.country].filter(Boolean).join(" ")}
      paginate={false}
      filtered={filtered}
      onClearFilters={() => showStatus("all")}
      emptyTitle={t("noTenants")}
      phoneCard={(x) => (
        <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
          <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: SPACE.sm }}>
            <TenantName tenant={x} />
            {menu(x)}
          </div>
          <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
            <TenantStatusBadge tenant={x} />
            <Badge tone={PLAN_BADGE[x.plan_tier] ?? "neutral"}>{x.plan_tier}</Badge>
          </div>
          <TenantUsageCell tenant={x} />
        </div>
      )}
    />
  );
}

// ─── Unsupported markets (AA-629 Tier 2) ──────────────────────────────────────
// Tenants waiting on a market outside DFS_LOCATION_MAP: data for the decision to add the market, no action here.

interface UnmappedMarketRequest {
  country_code: string; tenant_count: number;
  first_seen_at: string | null; last_requested_at: string | null; tenant_ids: string[];
}

function UnmappedMarkets() {
  const t = useT(TEN);
  const [open, setOpen] = useState(false);
  // Best effort: the list never waits for it, and a failed read shows nothing.
  const { data: markets = [] } = useQuery({
    queryKey: ["admin-unmapped-markets"],
    queryFn: async () => {
      const res = await fetch("/api/admin/unmapped-market-requests");
      if (!res.ok) throw new Error(String(res.status));
      return ((await res.json()).requests ?? []) as UnmappedMarketRequest[];
    },
  });
  if (markets.length === 0) return null;
  const waiting = new Set(markets.flatMap((m) => m.tenant_ids ?? [])).size;
  return (
    <Callout tone="warning" testId="tenant-unmapped-markets" style={{ marginBottom: SPACE.md }}>
      {t("marketsWaiting", waiting, markets.length)}{" "}
      <LinkButton onClick={() => setOpen(!open)} aria-expanded={open}>{t(open ? "hide" : "show")}</LinkButton>
      {open && (
        <div style={{ marginTop: SPACE.xs }}>
          {markets.map((m) => `${m.country_code} (${m.tenant_count})`).join(" · ")}
        </div>
      )}
    </Callout>
  );
}

// ─── Main Page ────────────────────────────────────────────────────────────────

export default function TenantsPage() {
  // useSearchParams() needs a Suspense boundary in the App Router.
  return (
    <Suspense fallback={null}>
      <TenantsRouter />
    </Suspense>
  );
}

/** An old `?tenant=<id>` link goes to the Tenant 360 route (replace: the old URL leaves no history entry). */
function TenantsRouter() {
  const router = useRouter();
  const target = legacyTenantLinkTarget(useSearchParams().toString());
  useEffect(() => {
    if (target) router.replace(target);
  }, [target, router]);
  return target ? null : <TenantsPageInner />;
}

/** The status tabs with their counts (no count before the list is read). */
function StatusTabs({ tenants, active }: { tenants: Tenant[] | undefined; active: StatusFilter }) {
  const t = useT(TEN);
  const count = (f: StatusFilter) => tenants && (f === "all" ? tenants.length : tenants.filter((x) => tenantStatus(x) === f).length);
  return (
    <div style={{ borderBottom: `1px solid ${K.line}`, marginBottom: SPACE.md }}>
      <Tabs variant="underline" gap={18} ariaLabel={t("statusTabs")} testId="tenant-status-tabs" active={active} onChange={showStatus}
        tabs={STATUS_TABS.map((f) => ({ key: f, label: t(f === "all" ? "all" : TENANT_STATUS_STYLE[f].label), count: count(f) }))}
        style={{ marginBottom: NEG_HAIRLINE }} />
    </div>
  );
}

/** The card of the list: loading, failed (Retry), or the tenants of the open status tab. */
function TenantList({ q, status, onOpen, menu }: {
  q: ReturnType<typeof useTenants>; status: StatusFilter; onOpen: (tenantId: string) => void; menu: (x: Tenant) => React.ReactNode;
}) {
  const t = useT(TEN);
  const shown = q.data?.filter((x) => status === "all" || tenantStatus(x) === status);
  return (
    <Section padded={false} style={{ overflow: "hidden", marginBottom: SPACE.lg }} bodyStyle={{ padding: SPACE.md }}>
      {shown ? <TenantsTable tenants={shown} filtered={status !== "all"} onOpen={onOpen} menu={menu} />
        : q.isError ? <PanelError message={t("loadError")} onRetry={() => q.refetch()} />
          : <PanelLoading label={t("loadingTenants")} rows={6} cols={5} />}
    </Section>
  );
}

/** What went wrong while the list stays on screen: a refused status change, a refresh that failed. */
function ListProblems({ stale, actionError }: { stale: boolean; actionError: string }) {
  const t = useT(TEN);
  return (
    <>
      {stale && <Callout tone="danger" style={{ marginBottom: SPACE.md }}>{t("refreshFailed")}</Callout>}
      {actionError && <Callout tone="danger" testId="tenant-action-error" style={{ marginBottom: SPACE.md }}>{actionError}</Callout>}
    </>
  );
}

function listSummary(rows: Tenant[], t: ReturnType<typeof useT<typeof TEN.en>>): string {
  return t("description", rows.filter((x) => tenantStatus(x) === "active").length,
    sumOf(rows, (lc) => lc.source_active), sumOf(rows, (lc) => lc.master_active));
}

const sumOf = (rows: Tenant[], pick: (lc: Lifecycle) => number) =>
  rows.reduce((n, x) => n + pick(x.lifecycle ?? NO_LIFECYCLE), 0).toLocaleString();

function TenantsPageInner() {
  const tr = useT(TEN);
  const router = useRouter();
  const openTenant = useCallback((tenantId: string) => router.push(tenant360Href(tenantId)), [router]);
  // AA-1035: the controls this role may use (the role reads "" until the identity cookie is read: no controls).
  // AA-1215: a read-only session (view-as, read-only role, Dev E2E identity) gets none of them.
  const mayWrite = useCanWrite();
  const controls = tenantDirectoryControls(useAdminIdentity().role, mayWrite);
  const listQ = useTenants();
  const tenants = listQ.data;
  const status = (tabFromSearch(useSearchParams().toString(), "status", STATUS_TABS) ?? "all") as StatusFilter;
  const [showCreate, setShowCreate] = useState(false);
  const [notice, setNotice] = useState<TenantNotice | null>(null);
  const [actionError, setActionError] = useState("");
  const reload = () => { void listQ.refetch(); };

  function restored(r: RestoreResult) {
    const n = r.cancelled_jobs?.length ?? 0;
    setNotice({
      tenant_id: r.tenant_id, tenant_name: r.tenant_name,
      title: tr("tenantRestored"),
      note: n ? tr("restoredJobs", n, r.cancelled_jobs.map(j => j.kind).join(", "))
        : tr("restoredNoJobs"),
    });
    reload();
  }

  return (
    <>
      <PageFrame>
        <PageHeader
          title={tr("title")}
          description={tenants && listSummary(tenants, tr)}
          actions={
            <>
              <Button variant="secondary" onClick={reload} disabled={listQ.isFetching}><RefreshCw size={13} /> {tr("refresh")}</Button>
              {controls.create && (
                <Button variant="primary" onClick={() => setShowCreate(true)}><Plus size={14} /> {tr("newTenant")}</Button>
              )}
            </>
          }
        />

        <ListProblems stale={listQ.isError && !!tenants} actionError={actionError} />
        {controls.unmappedMarkets && <UnmappedMarkets />}

        <StatusTabs tenants={tenants} active={status} />
        <TenantList q={listQ} status={status} onOpen={openTenant} menu={(x) => (
          <TenantRowMenu tenant={x} controls={controls} onOpen={openTenant} onChanged={reload} onRestored={restored}
            onError={setActionError} />
        )} />

        {/* AA-1140: tenant activity of the last 7 days and the quota outliers (ops.read only) */}
        <TenantActivity />
      </PageFrame>

      {controls.create && showCreate && <CreateTenantModal onClose={() => setShowCreate(false)} onCreated={k => { setShowCreate(false); setNotice(k); reload(); }} />}
      {notice && <TenantNoticeModal notice={notice} onClose={() => setNotice(null)} />}
    </>
  );
}
