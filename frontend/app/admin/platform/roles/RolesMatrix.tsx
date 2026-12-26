"use client";
// app/admin/platform/roles/RolesMatrix.tsx — Platform › Roles & permissions (AA-1155 spec task T10, R5.4).
//
// Read-only: every app's staff roles from GET /api/admin/platform/roles (backend api/core/staff_roles.py
// roles_catalogue, staff.read; BFF admin only, lib/rbac.ts API_READ_RULES "platform"). CIS built-in and custom roles
// with their permissions plus a CIS permission matrix, Booking built-in roles (their permissions are the Booking
// code's) and custom roles, the three CRM staff groups as fixed rows, TripPlanner as "no staff roles". No person, no
// agent or test identity, no issue id (lib/rolesMatrix.ts visibleRows). Kit components only; pure helpers in
// lib/rolesMatrix.ts.
// AA-1311: one CIS permission matrix, grouped by area, a plain label per permission (lib/permissionLabels.ts) with its
// code under it; the header stays in view while the table scrolls and every cell reads "Yes" or "No". A phone lists the
// roles that hold each permission. The filter narrows the matrix too.
// AA-1431: the tabs each standard role sees (RoleTabsSection.tsx), the one part of this page an administrator edits.

import { useQuery } from "@tanstack/react-query";
import { Check, ShieldCheck } from "lucide-react";
import { useMemo, useState, type CSSProperties } from "react";
import {
  Badge, DataTable, ErrorState, InfoTip, Input, K, PageFrame, PageHeader, Section, TableSkeleton, apiGet, mono, useLang,
  useT, type ColumnDef, SPACE, TYPE, space,
} from "../../../_kit";
import { permissionLabel, permissionRows, type PermissionRow } from "@/lib/permissionLabels";
import { PERMISSION_AREAS } from "@/lib/permissionLabels.messages";
import {
  ROLES_PATH, canViewAsRow, cisCapabilityColumns, filterMatrix, matchesFilter, matrixRows, rowsForApp, type MatrixRow,
  type RoleApp, type RolesCatalogue,
} from "@/lib/rolesMatrix";
import { ROLES } from "./messages";
import { RoleTabsSection } from "./RoleTabsSection";
import { RoleViewStart } from "./RoleViewStart";

const small = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.5 } as const;
/** The matrix columns: a role's name wraps between words, so nine built-in roles fit a laptop next to the permission. */
const ROLE_HEADER: CSSProperties = { display: "inline-block", width: "min-content", minWidth: 48, whiteSpace: "normal" };
const PERMISSION_COLUMN = 220;

type RT = ReturnType<typeof useRolesT>;
function useRolesT() {
  return useT(ROLES);
}

/** What a role may do, in its app's table: a CIS role by its number of permissions (the matrix below names them). */
function Permissions({ row, t }: { row: MatrixRow; t: RT }) {
  if (row.capabilities === null) {
    return <span style={small}>{row.app === "crm" ? t("definedInCrm") : t("definedInBooking")}</span>;
  }
  if (row.capabilities.length === 0) return <span style={small}>{t("noPermissions")}</span>;
  if (row.app === "cis") return <span>{t("permissionCount", row.capabilities.length)}</span>;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: `${SPACE.xs} ${SPACE.xs}` }}>
      {row.capabilities.map((c) => (
        <code key={c} style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.ink3, background: K.line2, borderRadius: 4,
          padding: `${SPACE["2xs"]} ${SPACE.xs}` }}>{c}</code>
      ))}
    </div>
  );
}

function KindBadges({ row, t }: { row: MatrixRow; t: RT }) {
  const kind = row.kind === "custom" ? t("kindCustom") : row.kind === "group" ? t("kindGroup") : t("kindBuiltin");
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs }}>
      <Badge tone={row.kind === "custom" ? "info" : "neutral"} dot={false}>{kind}</Badge>
      {row.archived && <Badge tone="warning" dot={false}>{t("archived")}</Badge>}
    </div>
  );
}

function AppTable({ app, rows, t, testId, canViewAs = false }: {
  app: RoleApp; rows: MatrixRow[]; t: RT; testId: string; canViewAs?: boolean;
}) {
  const columns = useMemo<ColumnDef<MatrixRow, unknown>[]>(() => [
    { id: "role", header: t("colRole"), accessorFn: (r) => r.label,
      cell: ({ row: { original: r } }) => (
        <div style={{ display: "grid", gap: SPACE["2xs"], minWidth: 0 }}>
          <span style={{ fontSize: TYPE.small, color: K.ink, fontWeight: 600 }}>{r.label}</span>
          <span style={{ ...small, fontFamily: mono, wordBreak: "break-all" }}>{r.code}</span>
        </div>
      ) },
    { id: "kind", header: t("colKind"), accessorFn: (r) => r.kind,
      cell: ({ row: { original: r } }) => <KindBadges row={r} t={t} /> },
    ...(app === "crm" ? [] : [{
      id: "based", header: t("colBasedOn"), accessorFn: (r: MatrixRow) => r.basedOn ?? "",
      cell: ({ row: { original: r } }: { row: { original: MatrixRow } }) => (
        <span style={{ ...small, fontFamily: mono }}>{r.basedOn ?? "—"}</span>
      ),
    } as ColumnDef<MatrixRow, unknown>]),
    { id: "perms", header: t("colPermissions"), accessorFn: (r) => (r.capabilities ?? []).join(" "),
      cell: ({ row: { original: r } }) => <Permissions row={r} t={t} /> },
    // AA-1157: the owner's read-only "view as" (CIS rows only; the API re-checks owner and downward).
    ...(canViewAs && app === "cis" ? [{
      id: "viewAs", header: "", enableSorting: false,
      cell: ({ row: { original: r } }: { row: { original: MatrixRow } }) => (
        canViewAsRow(r) ? <RoleViewStart role={r.code} label={r.label} /> : null
      ),
    } as ColumnDef<MatrixRow, unknown>] : []),
  ], [app, t, canViewAs]);
  return (
    <DataTable<MatrixRow> tableId={testId} data={rows} columns={columns} getRowId={(r) => r.id} searchable={false}
      paginate={false} compact tableMinWidth={720} />
  );
}

/** Visually hidden text of a cell: the tick is a drawing, a screen reader reads "Yes" or "No". */
const SR_ONLY: CSSProperties = {
  position: "absolute", width: 1, height: 1, padding: 0, margin: 0, overflow: "hidden", clip: "rect(0, 0, 0, 0)",
  whiteSpace: "nowrap", border: 0,
};

function HoldsCell({ holds, t }: { holds: boolean; t: RT }) {
  return (
    <span title={holds ? t("yes") : t("no")} style={{ position: "relative", display: "inline-flex", color: holds ? K.success : K.muted }}>
      {holds ? <Check size={14} aria-hidden="true" /> : <span aria-hidden="true">·</span>}
      <span style={SR_ONLY}>{holds ? t("yes") : t("no")}</span>
    </span>
  );
}

/** A permission in plain words with its code under it (the code alone when it has no words yet). */
function PermissionName({ p }: { p: PermissionRow }) {
  return (
    <div style={{ display: "grid", gap: SPACE["2xs"], minWidth: 0 }}>
      {p.label && <span style={{ fontSize: TYPE.small, color: K.ink }}>{p.label}</span>}
      <span style={{ ...small, fontFamily: mono, overflowWrap: "anywhere" }}>{p.code}</span>
    </div>
  );
}

const holdsPermission = (r: MatrixRow, code: string) => (r.capabilities ?? []).includes(code);

/** A phone has no room for a column per role: each permission names the roles that hold it. */
function PermissionCard({ p, roles, t }: { p: PermissionRow; roles: MatrixRow[]; t: RT }) {
  const holders = roles.filter((r) => holdsPermission(r, p.code)).map((r) => r.label);
  return (
    <div style={{ display: "grid", gap: SPACE.xs }}>
      <PermissionName p={p} />
      <span style={{ fontSize: TYPE.small, color: K.body }}>{t("heldBy", holders.join(", ") || t("nobody"))}</span>
    </div>
  );
}

function CisMatrix({ rows, query, t }: { rows: MatrixRow[]; query: string; t: RT }) {
  const lang = useLang();
  const areas = useT(PERMISSION_AREAS);
  const roles = useMemo(() => rowsForApp(rows, "cis").filter((r) => !r.archived), [rows]);
  const data = useMemo(() => permissionRows(cisCapabilityColumns(roles), lang), [roles, lang]);
  const view = useMemo(() => filterMatrix(roles, data, query), [roles, data, query]);
  const columns = useMemo<ColumnDef<PermissionRow, unknown>[]>(() => [
    { id: "permission", accessorKey: "code", enableSorting: false,
      header: () => (
        <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
          {t("colPermission")} <InfoTip text={t("matrixHelp")} label={t("matrixHelpLabel")} />
        </span>
      ),
      cell: ({ row: { original: p } }) => <div style={{ minWidth: PERMISSION_COLUMN }}><PermissionName p={p} /></div> },
    ...view.roles.map((r) => ({
      id: r.id, enableSorting: false, accessorFn: (p: PermissionRow) => holdsPermission(r, p.code),
      header: () => <span style={ROLE_HEADER}>{r.label}</span>,
      cell: ({ row: { original: p } }: { row: { original: PermissionRow } }) => <HoldsCell holds={holdsPermission(r, p.code)} t={t} />,
    } as ColumnDef<PermissionRow, unknown>)),
  ], [view.roles, t]);
  if (!view.roles.length || !view.permissions.length) return null;
  return (
    <Section title={t("matrixTitle")} description={t("matrixIntro")} padded={false} testId="roles-cis-matrix">
      <DataTable<PermissionRow> tableId="roles-cis-matrix" data={view.permissions} columns={columns} getRowId={(p) => p.code}
        rowTestId={(p) => `permission-${p.code}`} caption={t("matrixTitle")} groupBy={(p) => areas(p.area)}
        phoneCard={(p) => <PermissionCard p={p} roles={view.roles} t={t} />} searchable={false} paginate={false}
        columnPicker={false} compact stickyHeader maxBodyHeight="75vh" />
    </Section>
  );
}

/** One app's section: the custom-roles notices, then its table (or "nothing matches"). */
function AppSection({ app, rows, t, title, note, customAvailable = true, noCustom = false, canViewAs = false }: {
  app: RoleApp; rows: MatrixRow[]; t: RT; title: string; note: string; customAvailable?: boolean; noCustom?: boolean;
  canViewAs?: boolean;
}) {
  return (
    <Section title={title} description={note} padded={false} testId={`roles-app-${app}`}>
      {!customAvailable && <div style={{ ...small, color: K.amber, padding: `${SPACE.sm} ${space(5)}` }} role="status">
        {t("customUnavailable")}</div>}
      {noCustom && <div style={{ ...small, padding: `${SPACE.sm} ${space(5)}` }}>{t("noCustom")}</div>}
      {rows.length ? <AppTable app={app} rows={rows} t={t} testId={`roles-${app}`} canViewAs={canViewAs} />
        : <div style={{ ...small, padding: `${SPACE.md} ${space(5)}` }}>{t("noMatch")}</div>}
    </Section>
  );
}

function Loaded({ data }: { data: RolesCatalogue }) {
  const t = useRolesT();
  const [query, setQuery] = useState("");
  const lang = useLang();
  const all = useMemo(() => matrixRows(data), [data]);
  const shown = useMemo(() => all.filter((r) => r.kind === "none"
    || matchesFilter(r, query, r.app === "cis" ? (c) => permissionLabel(c, lang) : undefined)), [all, query, lang]);
  const noBookingCustom = data.booking.custom_available && data.booking.custom.length === 0 && !query;
  return (
    <>
      <div style={{ maxWidth: 360 }}>
        <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("filter")} aria-label={t("filter")}
          data-testid="roles-filter" />
      </div>
      {!query && <RoleTabsSection />}
      <AppSection app="cis" rows={rowsForApp(shown, "cis")} t={t} title={t("appCis")} note={t("appCisNote")}
        customAvailable={data.cis.custom_available} canViewAs={data.can_view_as === true} />
      <CisMatrix rows={all} query={query} t={t} />
      <AppSection app="booking" rows={rowsForApp(shown, "booking")} t={t} title={t("appBooking")}
        note={t("appBookingNote")} customAvailable={data.booking.custom_available} noCustom={noBookingCustom} />
      <AppSection app="crm" rows={rowsForApp(shown, "crm")} t={t} title={t("appCrm")} note={t("appCrmNote")} />
      {rowsForApp(shown, "tripplanner").length > 0 && (
        <Section title={t("appTripPlanner")} testId="roles-app-tripplanner">
          <div style={small}>{t("noStaffRoles")}</div>
        </Section>
      )}
    </>
  );
}

export default function RolesMatrix() {
  const t = useRolesT();
  const q = useQuery({ queryKey: ["platform-roles"], queryFn: () => apiGet<RolesCatalogue>(ROLES_PATH) });
  return (
    <PageFrame>
      <PageHeader
        title={<span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm }}><ShieldCheck size={18} /> {t("title")}</span>}
        description={t("intro")}
      />
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.md }}>
        {q.isLoading && <TableSkeleton rows={8} cols={4} />}
        {q.isError && <ErrorState message={`${t("loadError")}: ${(q.error as Error).message}`}
          onRetry={() => void q.refetch()} />}
        {q.data && <Loaded data={q.data} />}
      </div>
    </PageFrame>
  );
}
