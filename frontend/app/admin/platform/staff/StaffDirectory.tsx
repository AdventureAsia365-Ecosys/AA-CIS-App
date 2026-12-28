"use client";
// app/admin/platform/staff/StaffDirectory.tsx
// AA-883 (S241 admin console GĐ2, design §5.4) — Platform › People & access › Staff: who has a CIS
// staff account, with which role, and whether it is active.
//
// API: GET /api/admin/platform/staff and /api/admin/platform/staff/{id} (backend
// api/routers/admin_platform.py, admin only: staff_policy staff.read + BFF API_READ_RULES). Since
// AA-816 C6 a row also carries the work email, display name, owner flag, last sign-in, whether a
// company sign-in (Cognito) is linked, and the Booking role (shared.staff_app_grant). AA-1031: and the CRM
// (AA-Partner) staff roles (shared.staff_crm_grant): a "CRM role" column (in the CSV too) and a drawer field.
//
// AA-816 C6 writes (StaffManage.tsx): a platform owner on a company sign-in creates accounts and
// changes roles / access from this page; everyone else sees it read-only. Who may write comes from
// the list's `viewer` block (lib/rbac.ts canWriteStaff); the backend refuses everyone else anyway.
//
// AA-1311: the table comes first, the directory health callout after it; the drawer has three blocks (Access, Sign-in,
// Record) and a link to the audit log filtered on the account.
//
// The drawer is driven by local state; the URL follows it (/admin/platform/staff/{id}) through
// history.replaceState, so a deep link (from Booking later, §6.3) opens the same drawer. The initial
// id comes from the [id] route as a prop — no setState in an effect (React Compiler).

import { useQuery } from "@tanstack/react-query";
import { Check, Copy, ExternalLink, RefreshCw, UserPlus } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import {
  Badge,
  Button,
  DataTable,
  Drawer,
  ErrorState,
  Fact,
  FactList,
  K,
  KitLink,
  PageHeader,
  RADIUS,
  apiGet,
  mono,
  sans,
  useFormat,
  useT,
  type ColumnDef,
  type Tone, PageFrame,
  Checkbox, useCanWrite, SPACE, TYPE, space, } from "../../../_kit";
import { canAddLockStaff, canWriteStaff, type StaffViewer } from "@/lib/rbac";
import { NO_DELEGATE_ROLES, type DelegateRoles } from "@/lib/staffAddLock";
import { cisRoleOf } from "@/lib/rolesMatrix";
import { BOOKING_ADMIN_URL, bookingStaffUrl } from "@/lib/apps";
import {
  CreateStaffModal,
  OutcomeBanner,
  StaffManagePanel,
  crmRolesOf,
  useStaffWords,
  type Outcome,
  type StaffAccount,
} from "./StaffManage";
import { AddLockPanel } from "./AddLockPanel";
import DirectoryHealth, { DirectoryHealthLink } from "./DirectoryHealth";
import { PresetEditor } from "./PresetEditor";
import { RoleEditor } from "./RoleEditor";
import { STAFF } from "./messages";

export type { StaffAccount } from "./StaffManage";

interface StaffListResp {
  staff: StaffAccount[];
  total: number;
  active: number;
  active_by_role: Record<string, number>;
  /** AA-1031: false until the database update for CRM roles is applied (CRM fields read-only). */
  crm_roles_available?: boolean;
  viewer?: StaffViewer;
}

const LIST_KEY = ["platform-staff"] as const;
const BASE_PATH = "/admin/platform/staff";
/** The audit log filtered on one account: `q` matches the actor ("admin:<id>") and the object id; every kind of actor. */
const auditTrailPath = (id: string) => `/admin/platform/audit?scope=all&q=${encodeURIComponent(id)}`;

const ROLE_TONE: Record<string, Tone> = { admin: "accent", content: "purple" };

function RoleBadge({ role }: { role: string }) {
  const { roleLabel } = useStaffWords();
  return <Badge tone={ROLE_TONE[role] ?? "neutral"} dot={false}>{roleLabel(role)}</Badge>;
}

function ActiveBadge({ active }: { active: boolean }) {
  const t = useT(STAFF);
  return <Badge tone={active ? "success" : "neutral"}>{active ? t("active") : t("disabled")}</Badge>;
}

function BookingLink({ id, label }: { id: string; label?: string }) {
  const t = useT(STAFF);
  return (
    <a
      href={bookingStaffUrl(id)}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(e) => e.stopPropagation()}
      title={t("bookingLinkTitle")}
      style={{
        display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.small, fontWeight: 600,
        color: K.accentDeep, textDecoration: "none", whiteSpace: "nowrap", fontFamily: sans,
      }}
    >
      {label ?? t("openInBooking")} <ExternalLink size={12} />
    </a>
  );
}

function setUrl(id: string | null): void {
  if (typeof window === "undefined") return;
  window.history.replaceState(window.history.state, "", id ? `${BASE_PATH}/${encodeURIComponent(id)}` : BASE_PATH);
}

/** AA-1215: the API's viewer block AND a session that may change data (the API folds in the same read-only rule). */
function useStaffWrite(viewer: StaffViewer | null | undefined): boolean {
  const mayWrite = useCanWrite();
  return canWriteStaff(viewer) && mayWrite;
}

/** AA-1110: the business owner's roles to hand out when this session may only add staff and lock or unlock; else null.
 *  The API's can_add_lock decides for a Dev-only E2E session: it is true only for the one whose allow-list holds these
 *  routes (api/core/e2e_staff.py E2E_ADD_LOCK_WRITES); a read-only role and a view-as session still get nothing. */
function useAddLock(viewer: StaffViewer | null | undefined): DelegateRoles | null {
  const mayWrite = useCanWrite(undefined, { e2eAllowlisted: true });
  return canAddLockStaff(viewer) && mayWrite ? viewer?.delegate_roles ?? NO_DELEGATE_ROLES : null;
}

/** The sentence under the title: what this session may do here. */
function accessNote(viewer: StaffViewer | undefined, canWrite: boolean, addLock: DelegateRoles | null):
  "canWrite" | "canAddLock" | "readOnlyLegacy" | "readOnly" {
  if (canWrite) return "canWrite";
  if (addLock) return "canAddLock";
  return viewer?.auth === "legacy" ? "readOnlyLegacy" : "readOnly";
}

export default function StaffDirectory({ initialId = null }: { initialId?: string | null }) {
  const t = useT(STAFF);
  const { formatDate, formatDateTime } = useFormat();
  const { roleLabel, bookingRoleLabel, crmRolesLabel } = useStaffWords();
  const [openId, setOpenId] = useState<string | null>(initialId);
  const [creating, setCreating] = useState(false);
  const [pageOutcome, setPageOutcome] = useState<Outcome | null>(null);

  const list = useQuery({
    queryKey: LIST_KEY,
    queryFn: () => apiGet<StaffListResp>("/api/admin/platform/staff"),
    staleTime: 60_000,
  });
  const staff = useMemo(() => list.data?.staff ?? [], [list.data]);
  // Disabled accounts are kept (audit history, Booking references) but hidden by default (S242).
  const [showDisabled, setShowDisabled] = useState(false);
  const disabledCount = useMemo(() => staff.filter((s) => !s.is_active).length, [staff]);
  const visibleStaff = useMemo(() => (showDisabled ? staff : staff.filter((s) => s.is_active)), [staff, showDisabled]);
  const viewer = list.data?.viewer;
  const canWrite = useStaffWrite(viewer);
  const addLock = useAddLock(viewer);
  const canAdd = canWrite || addLock !== null;
  const crmAvailable = list.data?.crm_roles_available !== false;

  const open = (id: string) => { setOpenId(id); setUrl(id); };
  const close = () => { setOpenId(null); setUrl(null); };

  const columns = useMemo<ColumnDef<StaffAccount, unknown>[]>(() => [
    {
      id: "name",
      accessorFn: (r) => `${r.display_name ?? ""} ${r.username} ${r.email ?? ""}`,
      header: t("colName"),
      cell: (c) => <NameCell s={c.row.original} />,
    },
    // AA-1155: a custom holder shows its custom role, not the built-in base the row keeps
    { id: "role", accessorFn: (r) => cisRoleOf(r), header: t("colCisRole"),
      cell: (c) => <RoleBadge role={cisRoleOf(c.row.original)} /> },
    {
      id: "booking_role",
      accessorFn: (r) => r.booking_role ?? "",
      header: t("colBookingRole"),
      cell: (c) => <span style={{ color: c.row.original.booking_role ? K.ink : K.muted }}>{bookingRoleLabel(c.row.original.booking_role)}</span>,
    },
    {
      // AA-1031: every CRM role in words; the accessor text is what search and the CSV export use.
      id: "crm_roles",
      accessorFn: (r) => (crmRolesOf(r).length ? crmRolesLabel(crmRolesOf(r)) : ""),
      header: t("colCrmRole"),
      cell: (c) => {
        const roles = crmRolesOf(c.row.original);
        return <span style={{ color: roles.length ? K.ink : K.muted }}>{crmRolesLabel(roles)}</span>;
      },
    },
    {
      id: "status",
      accessorFn: (r) => (r.is_active ? "active" : "inactive"),
      header: t("colStatus"),
      cell: (c) => <ActiveBadge active={c.row.original.is_active} />,
    },
    {
      accessorKey: "last_login_at",
      header: t("colLastSignIn"),
      cell: (c) => (c.row.original.last_login_at ? formatDateTime(c.row.original.last_login_at) : <span style={{ color: K.muted }}>{t("never")}</span>),
    },
    {
      id: "invited",
      accessorFn: (r) => r.last_invited_at ?? r.last_invite_requested_at ?? "",
      header: t("colLastInvited"),
      cell: (c) => {
        const s = c.row.original;
        if (!s.invite_status) return <span style={{ color: K.muted }}>{t("never")}</span>;
        if (s.invite_status === "queued") return <Badge tone="info" dot={false}>{t("sending")}</Badge>;
        if (s.invite_status === "not_sent") return <Badge tone="warning" dot={false}>{t("notSent")}</Badge>;
        return s.last_invited_at ? formatDate(s.last_invited_at) : t("sent");
      },
    },
    { accessorKey: "created_at", header: t("colCreated"), cell: (c) => formatDate(c.row.original.created_at) },
    {
      id: "booking",
      header: t("colBooking"),
      enableSorting: false,
      cell: (c) => <BookingLink id={c.row.original.id} />,
    },
  ], [t, formatDate, formatDateTime, bookingRoleLabel, crmRolesLabel]);

  const counts = list.data;

  return (
    <PageFrame>
      <PageHeader
        title={t("title")}
        description={
          <>
            {t("signsInTo")}{" "}
            <a href={BOOKING_ADMIN_URL} target="_blank" rel="noopener noreferrer" style={{ color: K.accentDeep, fontWeight: 600 }}>
              {t("bookingAdmin")}
            </a>
            . {t(accessNote(viewer, canWrite, addLock))}
          </>
        }
        actions={
          <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
            {canAdd && (
              <Button variant="primary" size="sm" onClick={() => { setPageOutcome(null); setCreating(true); }}>
                <UserPlus size={13} /> {t("addStaff")}
              </Button>
            )}
            <Button variant="secondary" size="sm" onClick={() => list.refetch()} disabled={list.isFetching}>
              <RefreshCw size={13} /> {t("refresh")}
            </Button>
          </div>
        }
      />

      {pageOutcome && (
        <div style={{ marginBottom: SPACE.md }}>
          <OutcomeBanner outcome={pageOutcome} onRetried={setPageOutcome} />
        </div>
      )}
      {canAdd && (
        <CreateStaffModal open={creating} onClose={() => setCreating(false)} crmAvailable={crmAvailable}
          delegate={addLock ?? undefined}
          onDone={(o) => { setCreating(false); setPageOutcome(o); }} />
      )}

      {/* Two totals, then one "Active by role" chip holding every role count, so the strip is at most
          two rows at 390px (S241 UI verify: five separate chips wrapped to three rows). */}
      {counts && (
        <div data-testid="staff-counts" style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", marginBottom: SPACE.lg }}>
          <CountChip label={t("accounts")} value={counts.total} />
          <CountChip label={t("active")} value={counts.active} />
          {Object.keys(counts.active_by_role).length > 0 && (
            <div data-testid="staff-counts-by-role" style={{ ...chipStyle, flexWrap: "wrap", rowGap: SPACE["2xs"] }}>
              <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("activeByRole")}</span>
              {Object.entries(counts.active_by_role).map(([role, n]) => (
                <span key={role} style={{ display: "inline-flex", alignItems: "baseline", gap: SPACE.xs, whiteSpace: "nowrap" }}>
                  <span style={{ fontSize: TYPE.body, fontWeight: 600, color: K.ink }}>{n}</span>
                  <span style={{ fontSize: TYPE.caption, color: K.muted }}>{roleLabel(role).toLowerCase()}</span>
                </span>
              ))}
            </div>
          )}
          <DirectoryHealthLink />
        </div>
      )}

      {/* AA-1311: the table comes first; a failed read shows in its place, and the directory health callout follows. */}
      <DataTable<StaffAccount>
        tableId="platform-staff"
        data={visibleStaff}
        columns={columns}
        getRowId={(r) => r.id}
        loading={list.isLoading}
        error={list.isError ? ((list.error as Error)?.message || t("loadError")) : null}
        onRetry={() => list.refetch()}
        searchable
        searchPlaceholder={t("searchPlaceholder")}
        searchText={(r) => [r.id, roleLabel(cisRoleOf(r)), r.booking_role ? bookingRoleLabel(r.booking_role) : ""].join(" ")}
        toolbarExtra={disabledCount > 0 && (
          <label data-testid="staff-show-disabled"
            style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm, fontSize: TYPE.small, color: K.ink, cursor: "pointer", fontFamily: sans }}>
            <Checkbox checked={showDisabled} onChange={(e) => setShowDisabled(e.target.checked)} />
            {t("showDisabled", disabledCount)}
          </label>
        )}
        enableCsv
        csvFilename="cis-staff.csv"
        emptyTitle={t("emptyTitle")}
        emptyDescription={t("emptyDescription")}
        onRowClick={(r) => open(r.id)}
        rowTestId={() => "staff-row"}
        tableMinWidth={1080}
      />

      <DirectoryHealth />

      {/* AA-1155 T14 / T13: the people-role presets and the CIS custom roles, as data an owner edits (others read).
          AA-1110: not for the business owner, whose Add staff form already lists the roles she may give. */}
      {!addLock && (
        <div style={{ display: "flex", flexDirection: "column", gap: space(5), marginTop: SPACE.xl }}>
          <PresetEditor />
          <RoleEditor />
        </div>
      )}

      <StaffDrawer id={openId} fallback={staff.find((s) => s.id === openId) ?? null} onClose={close}
        canWrite={canWrite} addLock={addLock} selfId={viewer?.admin_id ?? null} crmAvailable={crmAvailable} />
    </PageFrame>
  );
}

const chipStyle: React.CSSProperties = {
  display: "flex", alignItems: "baseline", gap: SPACE.sm, padding: `${SPACE.sm} ${SPACE.md}`, minWidth: 0,
  background: K.card, border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, fontFamily: sans,
};

function CountChip({ label, value }: { label: string; value: number }) {
  return (
    <div style={chipStyle}>
      <span style={{ fontSize: TYPE.h3, fontWeight: 600, color: K.ink }}>{value}</span>
      <span style={{ fontSize: TYPE.caption, color: K.muted }}>{label}</span>
    </div>
  );
}

/** The owner, business-owner (AA-1155) and break-glass marks of an account. */
function AccountMarks({ s }: { s: StaffAccount }) {
  const t = useT(STAFF);
  return (
    <>
      {s.is_owner && <Badge tone="accent" dot={false}>{t("owner")}</Badge>}
      {s.is_business_owner && <Badge tone="info" dot={false}>{t("businessOwner")}</Badge>}
      {s.breakglass && <Badge tone="warning" dot={false}>{t("breakGlass")}</Badge>}
    </>
  );
}

function NameCell({ s }: { s: StaffAccount }) {
  const t = useT(STAFF);
  return (
    <span style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], minWidth: 0 }}>
      <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, flexWrap: "wrap" }}>
        <span style={{ fontWeight: 600, color: K.ink }}>{s.display_name || s.username}</span>
        <AccountMarks s={s} />
      </span>
      <span style={{ fontSize: TYPE.caption, color: K.muted }}>{s.email ?? t("noWorkEmail", s.username)}</span>
    </span>
  );
}

/** One block of the drawer: a heading and its label / value rows. */
function Block({ title, testId, children }: { title: string; testId: string; children: React.ReactNode }) {
  return (
    <section data-testid={testId}>
      <h3 style={{ margin: `0 0 ${SPACE.sm}`, fontSize: TYPE.body, fontWeight: 600, color: K.ink }}>{title}</h3>
      <FactList layout="rows">{children}</FactList>
    </section>
  );
}

/** AA-1311: the account in three blocks: what it may do, how it signs in, and its record. The link opens the audit log
 *  on this account's id: what the person did and what was changed on the account. */
function StaffFacts({ s }: { s: StaffAccount }) {
  const t = useT(STAFF);
  const { formatDateTime } = useFormat();
  const { roleLabel, bookingRoleLabel, crmRolesLabel, inviteLabel } = useStaffWords();
  return (
    <>
      <Block title={t("blockAccess")} testId="staff-block-access">
        <Fact label={t("colCisRole")}>{roleLabel(cisRoleOf(s))}</Fact>
        {/* AA-816 C6: the Booking role is the shared.staff_app_grant row, written here together with the
            booking-<role> Cognito group. */}
        <Fact label={t("colBookingRole")}>{bookingRoleLabel(s.booking_role)}</Fact>
        {/* AA-1031: shared.staff_crm_grant rows, written here with the crm-* Cognito groups. */}
        <Fact label={t("colCrmRole")}>{crmRolesLabel(crmRolesOf(s))}</Fact>
        <Fact label={t("fStatus")}>{s.is_active ? t("active") : t("disabledLong")}</Fact>
      </Block>
      <Block title={t("blockSignIn")} testId="staff-block-sign-in">
        <Fact label={t("fWorkEmail")}>{s.email || t("noCompanySignIn")}</Fact>
        <Fact label={t("fUsername")}>{s.username}</Fact>
        <Fact label={t("fCompanySignIn")}>{s.linked ? t("linked") : t("notLinked")}</Fact>
        <Fact label={t("colLastSignIn")}>{s.last_login_at ? formatDateTime(s.last_login_at) : t("never")}</Fact>
        {/* S242: the invitation e-mail (SES), read from the audit log; "Resend invite" is in Manage access. */}
        <Fact label={t("colLastInvited")}>{inviteLabel(s, formatDateTime)}</Fact>
      </Block>
      <Block title={t("blockRecord")} testId="staff-block-record">
        <Fact label={t("colCreated")}>{formatDateTime(s.created_at)}</Fact>
        <Fact label={t("fUpdated")}>{formatDateTime(s.updated_at)}</Fact>
        {/* Full width, one line, with a copy button (S241 UI verify: the UUID wrapped at 390px). */}
        <Fact wide label={t("fAccountId")}><AccountId id={s.id} /></Fact>
        <Fact wide label={t("fHistory")}>
          <KitLink look="inline" href={auditTrailPath(s.id)} data-testid="staff-audit-trail">{t("seeAuditTrail")}</KitLink>
        </Fact>
      </Block>
    </>
  );
}

function StaffDrawer({ id, fallback, onClose, canWrite, addLock, selfId, crmAvailable }: {
  id: string | null;
  fallback: StaffAccount | null;
  onClose: () => void;
  canWrite: boolean;
  /** AA-1110: the business owner's roles to hand out, when she may only lock and unlock here. */
  addLock: DelegateRoles | null;
  selfId: string | null;
  crmAvailable: boolean;
}) {
  const t = useT(STAFF);
  // The last write's outcome, kept per account id so it survives the panel remounting after a refresh.
  const [outcome, setOutcome] = useState<{ id: string; outcome: Outcome } | null>(null);
  const detail = useQuery({
    queryKey: ["platform-staff", id],
    queryFn: () => apiGet<StaffAccount>(`/api/admin/platform/staff/${encodeURIComponent(id ?? "")}`),
    enabled: !!id,
    staleTime: 60_000,
    retry: false,
  });
  const s = detail.data ?? fallback;
  const notFound = !s && detail.isError;

  return (
    <Drawer
      open={!!id}
      onClose={onClose}
      title={s ? (s.display_name || s.username) : notFound ? t("staffAccount") : t("loading")}
      footer={id && s ? <BookingLink id={s.id} label={t("openThisInBooking")} /> : undefined}
    >
      {notFound && (
        <ErrorState message={(detail.error as Error)?.message || t("notFound")} />
      )}
      {s && (
        <div data-testid="staff-detail-ready" style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, fontFamily: sans }}>
          <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
            <RoleBadge role={cisRoleOf(s)} />
            <ActiveBadge active={s.is_active} />
            <AccountMarks s={s} />
          </div>
          <StaffFacts s={s} />
          {outcome && outcome.id === s.id && (
            <OutcomeBanner outcome={outcome.outcome} onRetried={(o) => setOutcome({ id: s.id, outcome: o })} />
          )}
          {canWrite ? (
            <StaffManagePanel key={`${s.id}:${s.role}:${s.booking_role ?? ""}:${crmRolesOf(s).join(",")}:${s.is_active}`}
              staff={s} selfId={selfId} crmAvailable={crmAvailable}
              onOutcome={(o) => setOutcome({ id: s.id, outcome: o })} />
          ) : addLock ? (
            <AddLockPanel key={`${s.id}:${s.is_active}`} staff={s} selfId={selfId} delegateRoles={addLock}
              onOutcome={(o) => setOutcome({ id: s.id, outcome: o })} />
          ) : (
            <div style={{ fontSize: TYPE.small, color: K.muted, lineHeight: 1.5 }}>
              {t("ownerOnly")}
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
}

type CopyState = "idle" | "copied" | "failed";

function AccountId({ id }: { id: string }) {
  const t = useT(STAFF);
  const [state, setState] = useState<CopyState>("idle");
  const idRef = useRef<HTMLSpanElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const flash = (next: CopyState, ms: number) => {
    setState(next);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setState("idle"), ms);
  };
  // Fallback when the Clipboard API is missing (non-secure origin, old browser) or refuses: select
  // the id so a Ctrl/Cmd+C copies it, and say so next to the button.
  const selectId = () => {
    const el = idRef.current;
    const sel = typeof window !== "undefined" ? window.getSelection() : null;
    if (!el || !sel) return;
    const range = document.createRange();
    range.selectNodeContents(el);
    sel.removeAllRanges();
    sel.addRange(range);
  };
  const copy = () => {
    const clip = typeof navigator !== "undefined" ? navigator.clipboard : undefined;
    if (!clip?.writeText) {
      selectId();
      flash("failed", 6000);
      return;
    }
    clip.writeText(id).then(
      () => flash("copied", 2000),
      () => { selectId(); flash("failed", 6000); },
    );
  };

  return (
    <span style={{ display: "flex", alignItems: "center", gap: SPACE.sm, minWidth: 0, flexWrap: "wrap", rowGap: SPACE.xs }}>
      <span ref={idRef} data-testid="staff-account-id" title={id} style={{
        fontFamily: mono, fontSize: TYPE.caption, color: K.ink2, whiteSpace: "nowrap", overflow: "hidden",
        textOverflow: "ellipsis", minWidth: 0, maxWidth: "100%", padding: `${SPACE["2xs"]} ${SPACE.sm}`, background: K.line2,
        borderRadius: RADIUS.sm, userSelect: "all",
      }}>
        {id}
      </span>
      {/* 28×28 minimum hit area (the icon alone was ~22px tall). */}
      <Button variant="ghost" size="sm" onClick={copy} ariaLabel={t("copyAria")}
        title={t("copyTitle")} style={{ flexShrink: 0, minWidth: 28, minHeight: 28, padding: `${SPACE.xs} ${SPACE.sm}` }}>
        {state === "copied" ? <Check size={12} /> : <Copy size={12} />}
      </Button>
      <span role="status" aria-live="polite" data-testid="staff-account-id-copy-status"
        style={{ fontSize: TYPE.caption, fontWeight: 500, color: state === "failed" ? K.danger : K.success }}>
        {state === "copied" && t("copied")}
        {state === "failed" && t("copyFailed")}
      </span>
    </span>
  );
}
