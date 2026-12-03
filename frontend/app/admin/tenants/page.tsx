"use client";
// app/admin/tenants/page.tsx — AA-159: lifecycle stats + country + count fix
// AA-473: Gate A removed entirely (ADR-2026-038 §0.2) — a new tenant is is_active=true
// immediately, no onboarding approval step left. The "Onboarding" tab and its pending-tenant
// UI (added AA-389, trimmed AA-472) are gone.
// AA-797: three states (active / suspended / offboarded). Suspend <-> active is the status
// toggle (PATCH body); Offboard (reason required) revokes the key and replaces the old unaudited
// Delete; Restore (tech lead decision, 14/10/2026) brings an offboarded tenant back with its data and settings
// and a new key.
// AA-766 (S236): Tenant 360 — Settings editors (plan, RPM, markets, channels, posts/week), and new
// Cost, Quality (per T10 gate + edit rate) and Markets tabs, in ./_components (admin-only data).
// AA-994: text in the UI language (messages.ts, _components/tenant360.messages.ts); values from the API stay as sent.
// AA-1031 (S264): Members tab (Content studio memberships: invite, send again, change role, remove), ./_components.
// AA-1028 R1 slice 3: Subscription tab (subscriptions, entitlements, overrides, add-ons); the create modal's tier choices
// come from the plan catalogue (useContentTiers), not a hard-coded list.
// AA-1116: New tenant (./_components/CreateTenantModal) runs the tenant_provision saga with its add-ons; a CRM add-on
// sets up the CRM agency and invites its owner in the same request.
// AA-1035 (directory capability UI): the write controls follow the role (lib/tenantDirectory.ts): New tenant and
// Offboard / Restore need tenant.write, the status pill toggles for tenant.write or billing.write, and the
// unmapped-markets banner (tenant.read) is not even fetched for the desk roles. The backend stays the authority.

import { Suspense, useState, useEffect, useCallback } from "react";
import { TenantActivity } from "./TenantActivity";
import { useRouter, useSearchParams } from "next/navigation";
import {
  Plus, RefreshCw, ChevronRight,
  AlertCircle, Loader2, CheckCircle, Ban, Globe, RotateCcw,
} from "lucide-react";
import {
  Button, PageFrame, Modal, PageHeader, useT, Textarea,
  K, serif, mono, sans, Section, Eyebrow, Badge, LoadingScreen,
  DataTable, type ColumnDef,
  type Tone,
  ButtonGroup, ChipButton, Pressable, useAdminIdentity, useCanWrite, useConfirm, SPACE, TYPE, space,
} from "../../_kit";
import { legacyTenantLinkTarget, tenant360Href } from "@/lib/adminIa";
import { tenantDirectoryControls, type TenantDirectoryControls } from "@/lib/tenantDirectory";
import { CreateTenantModal, OutcomeList, type TenantNotice } from "./_components/CreateTenantModal";
import type { Lifecycle, Tenant, TenantStatus } from "./_components/tenantRow";
import { TEN } from "./messages";

// ─── Types ────────────────────────────────────────────────────────────────────

type StatusFilter = "all" | TenantStatus;
const TENANT_STATUS_STYLE: Record<
  TenantStatus, { label: "statusActive" | "statusSuspended" | "statusOffboarded"; tone: Tone }
> = {
  active:     { label: "statusActive",     tone: "success" },
  suspended:  { label: "statusSuspended",  tone: "warning" },
  offboarded: { label: "statusOffboarded", tone: "danger" },
};

// AA-1036 R3 slice 3 (root ADR 0019 d6): no tenant API key is issued, rotated or shown any more; create and restore
// end in a small result dialog (TenantNotice, ./_components/CreateTenantModal) instead of the old one-time key dialog.

// AA-629 Tier 2 — GET /admin/unmapped-market-requests
interface UnmappedMarketRequest {
  country_code: string; tenant_count: number;
  first_seen_at: string | null; last_requested_at: string | null; tenant_ids: string[];
}

const PLAN_BADGE: Record<string, Tone> = {
  starter: "info", growth: "purple", business: "success", internal: "accent",
};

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
          <span style={{ fontSize: TYPE.caption, color: K.muted2, marginLeft: "auto" }}>{t("total", sourceTotal)}</span>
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
          <span style={{ fontSize: TYPE.caption, color: K.muted2, marginLeft: "auto" }}>{t("total", masterTotal)}</span>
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


// ─── Tenant Row ───────────────────────────────────────────────────────────────

async function errorDetail(res: Response, fallback: string): Promise<string> {
  const body = await res.json().catch(() => ({}));
  return typeof body?.detail === "string" ? body.detail : fallback;
}

// AA-797 — Offboard needs a reason (offboarding audit trail): the account becomes offboarding (no studio sign-in)
// and queued jobs are cancelled. Data and settings are kept, so Restore can bring the tenant back.
function OffboardModal({ tenant, onClose, onDone }: {
  tenant: Tenant; onClose: () => void; onDone: () => void;
}) {
  const t = useT(TEN);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit() {
    if (!reason.trim()) { setError(t("reasonRequired")); return; }
    setBusy(true); setError("");
    try {
      const res = await fetch(`/api/admin/tenants/${tenant.tenant_id}/offboard`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: reason.trim() }),
      });
      if (!res.ok) { setError(await errorDetail(res, t("offboardFailed"))); return; }
      onDone();
    } catch { setError(t("connectionError")); } finally { setBusy(false); }
  }
  return (
    <Modal open onClose={busy ? () => {} : onClose} title={t("offboardTitle", tenant.name)}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>{t("cancel")}</Button>
          <Button variant="danger" onClick={submit} disabled={busy}>
            {busy && <Loader2 size={13} style={{ animation: "spin 1s linear infinite" }} />} {t("offboard")}
          </Button>
        </>
      }>
      <p style={{ margin: `0 0 ${SPACE.md}`, fontSize: TYPE.small, color: K.muted }}>
        {t("offboardBody")}
      </p>
      <label style={{ display: "block", fontSize: TYPE.caption, fontWeight: 600, color: K.ink, marginBottom: SPACE.xs }}>{t("reasonLabel")}</label>
      <Textarea value={reason} onChange={e => setReason(e.target.value)} rows={3}
        style={{ width: "100%", boxSizing: "border-box", padding: SPACE.sm, borderRadius: 8, border: `1px solid ${K.line}`,
          background: K.bg, color: K.ink, fontSize: TYPE.small, fontFamily: "inherit", resize: "vertical" }} />
      {error && (
        <div style={{ marginTop: SPACE.sm, fontSize: TYPE.caption, color: K.danger, display: "flex", alignItems: "center", gap: SPACE.xs }}>
          <AlertCircle size={13} /> {error}
        </div>
      )}
    </Modal>
  );
}

interface RestoreResult {
  tenant_id: string; tenant_name: string;
  cancelled_jobs: { id: string; kind: string }[];
}

// AA-797 — Restore (tech lead decision, 14/10/2026): offboarded -> active with the same plan, brand rules,
// config and content; jobs the offboard cancelled are not re-run. AA-1036: no API key is issued.
function RestoreModal({ tenant, onClose, onDone }: {
  tenant: Tenant; onClose: () => void; onDone: (r: RestoreResult) => void;
}) {
  const t = useT(TEN);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit() {
    setBusy(true); setError("");
    try {
      const res = await fetch(`/api/admin/tenants/${tenant.tenant_id}/restore`, { method: "POST" });
      if (!res.ok) { setError(await errorDetail(res, t("restoreFailed"))); return; }
      onDone(await res.json());
    } catch { setError(t("connectionError")); } finally { setBusy(false); }
  }
  return (
    <Modal open onClose={busy ? () => {} : onClose} title={t("restoreTitle", tenant.name)}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>{t("cancel")}</Button>
          <Button variant="primary" onClick={submit} disabled={busy}>
            {busy && <Loader2 size={13} style={{ animation: "spin 1s linear infinite" }} />} {t("restore")}
          </Button>
        </>
      }>
      <p style={{ margin: `0 0 ${SPACE.sm}`, fontSize: TYPE.small, color: K.muted }}>
        {t("restoreBody")}
      </p>
      <ul style={{ margin: `0 0 ${SPACE.xs}`, paddingLeft: SPACE.lg, fontSize: TYPE.small, color: K.muted }}>
        <li>{t("restoreSignIn")}</li>
        <li>{t("restoreJobsA")} <strong style={{ color: K.ink }}>{t("restoreJobsB")}</strong>{t("restoreJobsC")}</li>
      </ul>
      {error && (
        <div style={{ marginTop: SPACE.sm, fontSize: TYPE.caption, color: K.danger, display: "flex", alignItems: "center", gap: SPACE.xs }}>
          <AlertCircle size={13} /> {error}
        </div>
      )}
    </Modal>
  );
}

// AA-1006: the tenant list is a kit DataTable (a card per tenant on a phone); the status toggle and the row actions are
// small components that keep their own state (busy, error, the offboard / restore dialogs), and Detail opens the
// tenant at its Tenant 360 route (AA-1039 R6 rest; a kit Drawer before, a table row expanded under the tenant first).
function tenantStatus(tenant: Tenant): TenantStatus {
  return tenant.status ?? (tenant.is_active ? "active" : "suspended");
}

function tenantLifecycle(tenant: Tenant): Lifecycle {
  return tenant.lifecycle ?? {
    source_active: 0, source_superseded: 0, source_trashed: 0,
    master_active: 0, master_inactive: 0, master_trashed: 0,
  };
}

/** Status pill that toggles active <-> suspended (AA-797; offboarded is read-only). A role that may not suspend or
 *  resume (AA-1035: neither tenant.write nor billing.write) gets the pill as read-only text. AA-1217 (S300 audit
 *  P0-07): a click opens a confirm naming the tenant and the consequence; suspend needs a reason, resume takes an
 *  optional note; the API writes it into the status audit row. */
function TenantStatusToggle({ tenant, onChanged, canToggle }: {
  tenant: Tenant; onChanged: () => void; canToggle: boolean;
}) {
  const t = useT(TEN);
  const [toggling, setToggling] = useState(false);
  const [rowError, setRowError] = useState("");
  const status = tenantStatus(tenant);
  const offboarded = status === "offboarded";
  const chip = TENANT_STATUS_STYLE[status];
  const { confirm, confirmDialog } = useConfirm();

  async function toggle() {
    if (offboarded) return;
    const suspending = status === "active";
    const answer = await confirm({
      title: t(suspending ? "suspendTitle" : "resumeTitle"),
      objectLabel: t("tenantObject"),
      object: tenant.name,
      consequence: t(suspending ? "suspendConsequence" : "resumeConsequence"),
      confirmLabel: t(suspending ? "suspendAction" : "resumeAction"),
      destructive: suspending,
      reason: { label: t(suspending ? "suspendReason" : "resumeReason"), required: suspending, maxLength: 2000 },
      testId: "tenant-status-confirm",
    });
    if (!answer) return;
    setToggling(true); setRowError("");
    try {
      const res = await fetch(`/api/admin/tenants/${tenant.tenant_id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_active: !suspending, ...(answer.reason ? { reason: answer.reason } : {}) }),
      });
      if (!res.ok) { setRowError(await errorDetail(res, t("statusUpdateFailed"))); return; }
      onChanged();
    } catch { setRowError(t("connectionError")); } finally { setToggling(false); }
  }

  if (!canToggle) return <Badge tone={chip.tone} dot={false}>{t(chip.label)}</Badge>;
  // AA-1131 (S283 UI audit): offboarded is read-only, so it is plain text with its hint, not a disabled button (a
  // disabled kit button is drawn at half opacity, which left the danger chip unreadable in dark mode).
  if (offboarded) {
    return <span title={t("offboardedHint")}><Badge tone={chip.tone} dot={false}>{t(chip.label)}</Badge></span>;
  }
  const toggleTitle = status === "active" ? t("suspendHint") : t("resumeHint");
  return (
    <div onClick={e => e.stopPropagation()}>
      {confirmDialog}
      <Pressable display="inline" onClick={toggle} disabled={toggling} title={toggleTitle}>
        <Badge tone={chip.tone} dot={false}>{toggling ? "…" : t(chip.label)}</Badge>
      </Pressable>
      {rowError && (
        <div style={{ marginTop: SPACE.xs, fontSize: TYPE.caption, color: K.danger, display: "flex", alignItems: "center", gap: SPACE.xs }}>
          <AlertCircle size={12} /> {rowError}
        </div>
      )}
    </div>
  );
}

/** Offboard / restore (same slot, AA-1035: tenant.write only) and Detail (every role). */
function TenantActions({ tenant, onChanged, onRestored, onOpen, canOffboardRestore }: {
  tenant: Tenant;
  onChanged: () => void;
  onRestored: (r: RestoreResult) => void;
  onOpen: (tenantId: string) => void;
  canOffboardRestore: boolean;
}) {
  const t = useT(TEN);
  const [offboarding, setOffboarding] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const offboarded = tenantStatus(tenant) === "offboarded";
  return (
    <div onClick={e => e.stopPropagation()}>
      <ButtonGroup label={t("actionsFor", tenant.name)} gap="sm">
        {canOffboardRestore && (offboarded ? (
          <Button size="sm" variant="ghost" onClick={() => setRestoring(true)} title={t("restoreHint")}>
            <RotateCcw size={12} /> {t("restore")}
          </Button>
        ) : (
          <Button size="sm" variant="danger" onClick={() => setOffboarding(true)} title={t("offboardHint")}>
            <Ban size={12} /> {t("offboard")}
          </Button>
        ))}
        <Button size="sm" variant="ghost" onClick={() => onOpen(tenant.tenant_id)}>
          <ChevronRight size={12} /> {t("detail")}
        </Button>
      </ButtonGroup>
      {canOffboardRestore && offboarding && (
        <OffboardModal tenant={tenant} onClose={() => setOffboarding(false)}
          onDone={() => { setOffboarding(false); onChanged(); }} />
      )}
      {canOffboardRestore && restoring && (
        <RestoreModal tenant={tenant} onClose={() => setRestoring(false)}
          onDone={r => { setRestoring(false); onRestored(r); }} />
      )}
    </div>
  );
}

function TenantsTable({ tenants, onChanged, onRestored, onOpen, controls }: {
  tenants: Tenant[];
  onChanged: () => void;
  onRestored: (r: RestoreResult) => void;
  onOpen: (tenantId: string) => void;
  controls: TenantDirectoryControls;
}) {
  const t = useT(TEN);
  const columns: ColumnDef<Tenant, unknown>[] = [
    { id: "tenant", header: t("colTenant"), accessorKey: "name", cell: ({ row: { original: x } }) => (
      <div>
        <div style={{ fontWeight: 600, color: K.ink, fontSize: TYPE.small }}>{x.name}</div>
        <div style={{ display: "flex", alignItems: "center", gap: SPACE.xs, marginTop: SPACE["2xs"], flexWrap: "wrap" }}>
          <code style={{ fontSize: TYPE.caption, color: K.muted, fontFamily: mono }}>{x.slug}</code>
          {x.country && (
            <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE["2xs"], fontSize: TYPE.caption, color: K.muted2 }}>
              <Globe size={10} />
              {x.country}
            </span>
          )}
        </div>
      </div>
    ) },
    { id: "plan", header: t("plan"), accessorKey: "plan_tier", cell: ({ row: { original: x } }) => (
      <div>
        <Badge tone={PLAN_BADGE[x.plan_tier] ?? "neutral"}>{x.plan_tier}</Badge>
        <div style={{ fontSize: TYPE.caption, color: K.muted2, marginTop: SPACE.xs }}>
          {x.posts_per_week != null ? t("postsPerWeek", x.posts_per_week) : "—"}
        </div>
      </div>
    ) },
    { id: "lifecycle", header: t("colLifecycle"), enableSorting: false,
      cell: ({ row: { original: x } }) => <div style={{ minWidth: 200 }}><LifecycleBar lc={tenantLifecycle(x)} /></div> },
    { id: "sourceActive", header: t("colSourceActive"), accessorFn: (x) => tenantLifecycle(x).source_active, meta: { align: "right" },
      cell: ({ row: { original: x } }) => (
        <div>
          <div style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink }}>{t("activeCount", tenantLifecycle(x).source_active)}</div>
          <div style={{ fontSize: TYPE.caption, color: K.success }}>{t("calls", x.this_month.api_calls_used.toLocaleString())}</div>
        </div>
      ) },
    { id: "quota", header: t("colQuota"), accessorFn: (x) => x.this_month.quota_tours_pct, meta: { align: "right" },
      cell: ({ row: { original: x } }) => <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("tourQuota", x.this_month.quota_tours_pct)}</span> },
    { id: "status", header: t("colStatus"), accessorFn: (x) => tenantStatus(x),
      cell: ({ row: { original: x } }) => (
        <TenantStatusToggle tenant={x} onChanged={onChanged} canToggle={controls.statusToggle} />
      ) },
    { id: "actions", header: "", enableSorting: false, enableHiding: false, meta: { hideLabelOnCard: true },
      cell: ({ row: { original: x } }) => (
        <TenantActions tenant={x} onChanged={onChanged} onRestored={onRestored} onOpen={onOpen}
          canOffboardRestore={controls.offboardRestore} />
      ) },
  ];
  return (
    <DataTable<Tenant>
      tableId="admin-tenants"
      data={tenants}
      columns={columns}
      getRowId={(x) => x.tenant_id}
      onRowClick={(x) => onOpen(x.tenant_id)}
      rowTestId={() => "tenant-row"}
      searchPlaceholder={t("searchTenants")}
      searchText={(x) => [x.name, x.slug, x.tenant_id, x.country].filter(Boolean).join(" ")}
      paginate={false}
      emptyTitle={t("noTenants")}
    />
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

function TenantsPageInner() {
  const tr = useT(TEN);
  const router = useRouter();
  // AA-1039 R6 rest: Tenant 360 is its own route (/admin/tenants/<id>); a row opens it. An old deep link
  // (/admin/tenants?tenant=<id>[&tab=cost]: bookmarks, the ⌘K palette and Job drawer links before this change) is replaced
  // by the route (TenantsRouter below), so it never lands on the bare Directory.
  const openTenant = useCallback((tenantId: string) => router.push(tenant360Href(tenantId)), [router]);
  // AA-1035: the controls this role may use (the role reads "" until the identity cookie is read: no controls).
  // AA-1215: a read-only session (view-as, read-only role, Dev E2E identity) gets none of them.
  const mayWrite = useCanWrite();
  const controls = tenantDirectoryControls(useAdminIdentity().role, mayWrite);
  const showUnmapped = controls.unmappedMarkets;
  const [tenants, setTenants]       = useState<Tenant[]>([]);
  const [loading, setLoading]       = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [notice, setNotice]         = useState<TenantNotice | null>(null);
  const [error, setError]           = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  // AA-629 Tier 2 — best-effort, tolerate failure so the whole page still loads without it.
  const [unmappedMarkets, setUnmappedMarkets] = useState<UnmappedMarketRequest[]>([]);

  // The fetches alone (state set only once an answer arrives), so the mount effect can call it; `loading` starts true.
  const fetchTenants = useCallback(() => {
    // AA-797 — this page manages suspended/offboarded tenants too; other callers stay active-only.
    const tenantsP = fetch("/api/admin/tenants?include_inactive=true")
      .then(async (res) => {
        if (!res.ok) { setError(tr("loadError")); return; }
        const data = await res.json();
        setError("");
        setTenants(data.tenants ?? []);
      })
      .catch(() => setError(tr("connectionError")))
      .finally(() => setLoading(false));
    return tenantsP;
  }, [tr]);
  // AA-1035: only a role with tenant.read asks (the API answers 403 to every desk role); its own effect, so the call
  // goes out once the role is known and never for a role without the read.
  const fetchUnmapped = useCallback(() => fetch("/api/admin/unmapped-market-requests")
    .then(r => r.ok ? r.json() : null)
    .then(d => setUnmappedMarkets(d?.requests ?? []))
    .catch(() => setUnmappedMarkets([])), []);
  // silent = refresh in place after a row action (keeps expanded rows; no loading screen).
  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    if (showUnmapped) fetchUnmapped();
    await fetchTenants();
  }, [fetchTenants, fetchUnmapped, showUnmapped]);

  useEffect(() => { fetchTenants(); }, [fetchTenants]);
  useEffect(() => { if (showUnmapped) fetchUnmapped(); }, [showUnmapped, fetchUnmapped]);

  function restored(r: RestoreResult) {
    const n = r.cancelled_jobs?.length ?? 0;
    setNotice({
      tenant_id: r.tenant_id, tenant_name: r.tenant_name,
      title: tr("tenantRestored"),
      note: n ? tr("restoredJobs", n, r.cancelled_jobs.map(j => j.kind).join(", "))
        : tr("restoredNoJobs"),
    });
    load(true);
  }

  const statusOf = (t: Tenant): TenantStatus => t.status ?? (t.is_active ? "active" : "suspended");
  const countBy = (st: TenantStatus) => tenants.filter(t => statusOf(t) === st).length;
  const totalActive     = countBy("active");
  const shown = statusFilter === "all" ? tenants : tenants.filter(t => statusOf(t) === statusFilter);
  const totalSrcActive  = tenants.reduce((s, t) => s + (t.lifecycle?.source_active ?? 0), 0);
  const totalMstrActive = tenants.reduce((s, t) => s + (t.lifecycle?.master_active ?? 0), 0);

  return (
    <>
        <PageFrame>
          <PageHeader
            title={tr("title")}
            description={tr("description", totalActive, totalSrcActive.toLocaleString(), totalMstrActive.toLocaleString())}
            actions={
              <>
                <Button variant="secondary" onClick={() => load()}><RefreshCw size={13} /> {tr("refresh")}</Button>
                {controls.create && (
                  <Button variant="primary" onClick={() => setShowCreate(true)}><Plus size={14} /> {tr("newTenant")}</Button>
                )}
              </>
            }
          />

          {error && (
            <div style={{ marginBottom: SPACE.lg, padding: `${SPACE.sm} ${SPACE.md}`, background: K.dangerSoft, border: `1px solid ${K.dangerBorder}`, borderRadius: 8, fontSize: TYPE.small, color: K.danger, display: "flex", alignItems: "center", gap: SPACE.sm }}>
              <AlertCircle size={14} /> {error}
            </div>
          )}

          {/* AA-629 Tier 2 — tenants waiting on a market outside DFS_LOCATION_MAP. Data-driven
              visibility for the Tier 3 decision (add the market? worth the DFS spend?) — no
              action here, just the queue. */}
          {showUnmapped && unmappedMarkets.length > 0 && (
            <div style={{ marginBottom: SPACE.lg, padding: `${SPACE.sm} ${SPACE.md}`, background: K.amberSoft, border: `1px solid ${K.amber}`, borderRadius: 8, fontSize: TYPE.small, color: K.ink, display: "flex", alignItems: "flex-start", gap: SPACE.sm }}>
              <Globe size={14} style={{ marginTop: SPACE["2xs"], flexShrink: 0, color: K.amber }} />
              <span>
                {unmappedMarkets.map((u, i) => (
                  <span key={u.country_code}>
                    {i > 0 && " · "}
                    <strong>{u.tenant_count}</strong> {tr("waitingOnMarket", u.tenant_count)} <strong>{u.country_code}</strong> {tr("notSupported")}
                  </span>
                ))}
              </span>
            </div>
          )}

          {/* Summary cards */}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(150px,1fr))", gap: SPACE.md, marginBottom: space(5) }}>
            {[
              { label: tr("statusActive"),     value: String(totalActive),               color: K.success },
              { label: tr("statusSuspended"),  value: String(countBy("suspended")),      color: K.amber },
              { label: tr("statusOffboarded"), value: String(countBy("offboarded")),     color: K.danger },
              { label: tr("masterActive"),     value: totalMstrActive.toLocaleString(),  color: K.ink },
            ].map(c => (
              <Section key={c.label}>
                <Eyebrow>{c.label}</Eyebrow>
                <div style={{ fontFamily: sans, fontVariantNumeric: "tabular-nums", fontSize: TYPE.h1, fontWeight: 600, color: c.color, letterSpacing: "-0.02em" }}>{c.value}</div>
              </Section>
            ))}
          </div>

          {/* AA-797 — status filter */}
          <div style={{ display: "flex", gap: SPACE.xs, marginBottom: SPACE.md, flexWrap: "wrap" }}>
            {(["all", "active", "suspended", "offboarded"] as StatusFilter[]).map(f => {
              const on = statusFilter === f;
              const n = f === "all" ? tenants.length : countBy(f);
              return (
                <ChipButton key={f} size="sm" selected={on} onClick={() => setStatusFilter(f)}>
                  {f === "all" ? tr("all") : tr(TENANT_STATUS_STYLE[f].label)} ({n})
                </ChipButton>
              );
            })}
          </div>

          {/* AA-1140: tenant activity and quota outliers moved here from the old Overview (ops.read only) */}
          <TenantActivity />

          {/* Table */}
          <Section padded={false} style={{ overflow: "hidden" }} bodyStyle={{ padding: loading ? 0 : SPACE.md }}>
            {loading ? <LoadingScreen message={tr("loadingTenants")} /> : (
              <TenantsTable tenants={shown} onChanged={() => load(true)} onRestored={restored}
                onOpen={openTenant} controls={controls} />
            )}
          </Section>
        </PageFrame>


      {controls.create && showCreate && <CreateTenantModal onClose={() => setShowCreate(false)} onCreated={k => { setShowCreate(false); setNotice(k); load(); }} />}
      {notice && <TenantNoticeModal notice={notice} onClose={() => setNotice(null)} />}
    </>
  );
}
