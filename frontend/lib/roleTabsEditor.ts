// frontend/lib/roleTabsEditor.ts
// AA-1431 — the pure helpers of the tabs-per-role editor on Platform › Roles & permissions
// (app/admin/platform/roles/RoleTabsSection.tsx): the API shape of GET / PUT /api/admin/platform/role-tabs
// (api/routers/admin_role_tabs.py), the rows (one per tab, grouped like the menu), which boxes are locked (a tab the
// role's permissions do not open: ticking it would show nothing) and the body of a save. Tested in
// lib/roleTabs.test.mjs.

import { ADMIN_IA } from "./adminIa.ts";
import { canSeeNavItem } from "./rbac.ts";
import { tabIdOf } from "./roleTabs.ts";

export const ROLE_TABS_PATH = "/api/admin/platform/role-tabs";

export interface RoleTabsView {
  tabs: string[];
  roles: string[];
  matrix: Record<string, string[]>;
  defaults: Record<string, string[]>;
  version: number;
  stored: boolean;
  available: boolean;
  can_edit: boolean;
}

export interface TabRow {
  id: string;
  /** The menu group and page names (English; the page translates them with the nav labels). */
  group: string;
  label: string;
}

/** One row per tab the API knows, in menu order, with its group and page name. */
export function tabRows(view: Pick<RoleTabsView, "tabs">): TabRow[] {
  const known = new Set(view.tabs);
  return ADMIN_IA.flatMap((g) => g.items.flatMap((it) => {
    const id = tabIdOf(it);
    return id && known.has(id) ? [{ id, group: g.label, label: it.label }] : [];
  }));
}

/** Does the role's permissions open this tab's page? (a locked box otherwise: the tab could never show) */
export function capsOpenTab(role: string, tab: string): boolean {
  const item = ADMIN_IA.flatMap((g) => g.items).find((it) => tabIdOf(it) === tab);
  return !!item && canSeeNavItem(role, item, null);
}

/** The matrix with one box flipped. */
export function toggleTab(matrix: Record<string, string[]>, role: string, tab: string): Record<string, string[]> {
  const held = new Set(matrix[role] ?? []);
  if (held.has(tab)) held.delete(tab);
  else held.add(tab);
  return { ...matrix, [role]: [...held] };
}

/** Is the draft different from what is stored? (order does not count) */
export function tabsChanged(a: Record<string, string[]>, b: Record<string, string[]>, roles: readonly string[]): boolean {
  return roles.some((r) => {
    const x = new Set(a[r] ?? []);
    const y = new Set(b[r] ?? []);
    return x.size !== y.size || [...x].some((t) => !y.has(t));
  });
}

/** The PUT body: every role's tabs (locked ones dropped: they never show), the version the person saw. */
export function roleTabsBody(view: RoleTabsView, draft: Record<string, string[]>): {
  tabs: Record<string, string[]>; base_version: number;
} {
  const tabs: Record<string, string[]> = {};
  for (const role of view.roles) {
    const held = new Set(draft[role] ?? []);
    tabs[role] = view.tabs.filter((t) => held.has(t) && capsOpenTab(role, t));
  }
  return { tabs, base_version: view.version };
}
