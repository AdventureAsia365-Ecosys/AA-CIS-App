"use client";
// app/admin/platform/roles/RoleTabsSection.tsx — AA-1431 (owner meeting 17/12/2026): the tabs each standard role sees,
// on Platform › Roles & permissions. One row per menu tab (grouped like the menu), one column per role: Administrator
// always ticked (never narrowed), each other built-in role a box per tab; a box is locked where the role's permissions
// do not open the page. An administrator on a company sign-in saves the list (PUT /api/admin/platform/role-tabs,
// api/routers/admin_role_tabs.py: the setting cis.platform.role_tabs through the settings registry, audited); everyone
// else reads it. Pure helpers in lib/roleTabsEditor.ts. Kit components only.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import {
  Button, Callout, Checkbox, DataTable, ErrorState, K, Section, TableSkeleton, apiGet, apiSend, useT, SPACE, TYPE,
  type ColumnDef,
} from "../../../_kit";
import { useNavLabel } from "../../../_kit/adminNav";
import { RBAC_MESSAGES } from "@/lib/rbac.messages";
import {
  ROLE_TABS_PATH, capsOpenTab, roleTabsBody, tabRows, tabsChanged, toggleTab, type RoleTabsView, type TabRow,
} from "@/lib/roleTabsEditor";
import { ROLE_TABS } from "./RoleTabsSection.messages";

export const ROLE_TABS_KEY = ["platform-role-tabs"] as const;

type Draft = Record<string, string[]>;
type Outcome = { kind: "ok" | "error"; message: string } | null;

/** The table: tab names at the left, Administrator, then one column of boxes per role. */
function TabsTable({ view, draft, editable, onToggle }: {
  view: RoleTabsView; draft: Draft; editable: boolean; onToggle: (role: string, tab: string) => void;
}) {
  const t = useT(ROLE_TABS);
  const roleName = useT(RBAC_MESSAGES) as (key: string) => string;
  const navLabel = useNavLabel();
  const rows = useMemo(() => tabRows(view), [view]);
  const columns = useMemo<ColumnDef<TabRow, unknown>[]>(() => [
    { id: "tab", header: t("colTab"), accessorFn: (r) => r.label, enableSorting: false,
      cell: ({ row: { original: r } }) => (
        <div style={{ display: "grid", gap: SPACE["2xs"], minWidth: 0 }}>
          <span style={{ fontSize: TYPE.small, color: K.ink, fontWeight: 600 }}>{navLabel(r.label)}</span>
          <span style={{ fontSize: TYPE.caption, color: K.muted }}>{navLabel(r.group)}</span>
        </div>
      ) },
    { id: "admin", header: roleName("admin"), enableSorting: false,
      cell: () => <Checkbox checked disabled aria-label={t("always")} title={t("always")} onChange={() => {}} /> },
    ...view.roles.map((role) => ({
      id: role, header: roleName(role), enableSorting: false,
      cell: ({ row: { original: r } }: { row: { original: TabRow } }) => {
        const open = capsOpenTab(role, r.id);
        const label = `${roleName(role)}: ${navLabel(r.label)}`;
        return (
          <Checkbox data-testid={`role-tab-${role}-${r.id}`} aria-label={open ? label : `${label} (${t("locked")})`}
            title={open ? t("shows") : t("locked")} disabled={!editable || !open}
            checked={open && (draft[role] ?? []).includes(r.id)} onChange={() => onToggle(role, r.id)} />
        );
      },
    } as ColumnDef<TabRow, unknown>)),
  ], [view.roles, draft, editable, onToggle, t, roleName, navLabel]);
  return (
    <DataTable<TabRow> tableId="role-tabs" data={rows} columns={columns} getRowId={(r) => r.id} searchable={false}
      paginate={false} compact tableMinWidth={220 + (view.roles.length + 1) * 104} />
  );
}

/** The editor once the list is loaded: the table, the save / discard / default buttons and the outcome. */
function Loaded({ view }: { view: RoleTabsView }) {
  const t = useT(ROLE_TABS);
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Draft>(view.matrix);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<Outcome>(null);
  const editable = view.can_edit && !busy;
  const dirty = tabsChanged(draft, view.matrix, view.roles);
  const atDefault = !tabsChanged(draft, view.defaults, view.roles);
  const save = async () => {
    setBusy(true);
    try {
      const next = await apiSend<RoleTabsView>(ROLE_TABS_PATH, { method: "PUT", body: roleTabsBody(view, draft) });
      qc.setQueryData(ROLE_TABS_KEY, next);
      setDraft(next.matrix);
      setOutcome({ kind: "ok", message: t("saved") });
    } catch (e) {
      setOutcome({ kind: "error", message: e instanceof Error ? e.message : String(e) });
    }
    setBusy(false);
  };
  return (
    <>
      {!view.available && <Callout tone="warning">{t("unavailable")}</Callout>}
      {view.available && !view.can_edit && <Callout tone="info">{t("readOnly")}</Callout>}
      {outcome && <Callout tone={outcome.kind === "ok" ? "success" : "danger"} role={outcome.kind === "ok" ? "status" : "alert"}
        onDismiss={() => setOutcome(null)} testId="role-tabs-outcome">{outcome.message}</Callout>}
      <TabsTable view={view} draft={draft} editable={editable}
        onToggle={(role, tab) => { setOutcome(null); setDraft((d) => toggleTab(d, role, tab)); }} />
      {view.can_edit && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, padding: `${SPACE.sm} 0` }}>
          <Button size="sm" testId="role-tabs-save" disabled={!dirty || busy} onClick={() => void save()}>
            {busy ? t("saving") : t("save")}</Button>
          <Button size="sm" variant="secondary" testId="role-tabs-discard" disabled={!dirty || busy}
            onClick={() => setDraft(view.matrix)}>{t("discard")}</Button>
          <Button size="sm" variant="ghost" testId="role-tabs-default" disabled={atDefault || busy}
            onClick={() => setDraft(view.defaults)}>{t("reset")}</Button>
        </div>
      )}
    </>
  );
}

export function RoleTabsSection() {
  const t = useT(ROLE_TABS);
  const q = useQuery({ queryKey: ROLE_TABS_KEY, queryFn: () => apiGet<RoleTabsView>(ROLE_TABS_PATH) });
  return (
    <Section title={t("title")} description={t("intro")} testId="roles-tabs-per-role"
      bodyStyle={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      {q.isLoading && <TableSkeleton rows={8} cols={5} />}
      {q.isError && <ErrorState message={`${t("loadError")}: ${(q.error as Error).message}`}
        onRetry={() => void q.refetch()} />}
      {q.data && <Loaded key={q.data.version} view={q.data} />}
    </Section>
  );
}
