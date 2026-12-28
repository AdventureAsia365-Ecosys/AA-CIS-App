// frontend/lib/roleTabs.ts
// AA-1431 (owner meeting 17/12/2026: standard roles only, each role sees only its tabs, administrators see every tab and
// set the list) — the tabs of the CIS admin and the rule that narrows a role's pages to them. Plain data and pure
// functions (no React), read by lib/rbac.ts canSeePage / canSeeNavItem (sidebar, bottom bar, ⌘K palette and the
// proxy's page gate), the Roles & permissions editor and lib/roleTabs.test.mjs.
//
// A tab is one entry of the admin navigation (lib/adminIa.ts): a CIS page's id is its href without "/admin/"
// ("review", "places/cards", "platform/staff"), a Booking page of the Trade group is "booking" + its path
// ("booking", "booking/b2b-desk"). Not tabs, so every signed-in person keeps them: Today (the landing page), the
// person's own Security page, and the pages outside the navigation (Notifications, the not-allowed page).
//
// AA-1316: an entry with `withTab` is not a tab either: it follows the tab it names ("Tours missing data" shows to the
// roles that see Master Content), so a page added next to another one needs no change of the stored setting.
//
// The tab list of a role comes from the setting cis.platform.role_tabs (backend api/core/role_tabs.py, the same TABS;
// tests/unit/test_aa1431_role_tabs.py keeps the two lists equal): GET /admin/session `tabs`, /auth/verify-admin
// `role_tabs`, and the cis_tabs display cookie. `null` = no narrowing (an administrator, a role the setting does not
// list): the capabilities alone decide. AA-1110: the business owner's session has an `admin` list in `role_tabs`
// (every tab but the setting cis.platform.business_owner_hidden_tabs); other administrators have none. The tabs only
// narrow: a listed tab the capabilities do not open stays hidden.

import { ADMIN_IA, type IaItem } from "./adminIa.ts";

/** The pages that are never a tab (always shown when the capabilities open them). */
export const UNTABBED_PAGES: readonly string[] = ["/admin/today"];

/** The tab id of a navigation item, or null when the item is not a tab (hidden slot, personal page, Today). */
export function tabIdOf(item: Pick<IaItem, "href" | "external" | "hidden" | "personal" | "withTab">): string | null {
  if (item.hidden || item.personal || item.withTab) return null;
  if (item.external) {
    const path = item.href.replace(/^\/+|\/+$/g, "");
    return path ? `${item.external}/${path}` : item.external;
  }
  if (UNTABBED_PAGES.includes(item.href) || !item.href.startsWith("/admin/")) return null;
  return item.href.slice("/admin/".length).replace(/\/+$/, "");
}

/** Every tab, in navigation order. */
export const TAB_IDS: readonly string[] = ADMIN_IA.flatMap((g) => g.items.map(tabIdOf))
  .filter((id): id is string => id !== null);

/** The routes of each CIS tab (its href and its `also` sub-pages), longest first, for tabOf. */
const TAB_ROUTES: readonly { route: string; tab: string }[] = ADMIN_IA
  .flatMap((g) => g.items)
  .flatMap((it) => {
    const tab = tabIdOf(it);
    if (!tab || it.external) return [];
    return [it.href, ...(it.also ?? [])].map((route) => ({ route, tab }));
  })
  .sort((a, b) => b.route.length - a.route.length);

/** The pages that follow another page's tab (`withTab`): the exact path only, a page below it (one tour's workspace)
 *  stays outside the tabs. */
const FOLLOWED_TAB: ReadonlyMap<string, string> = new Map(ADMIN_IA.flatMap((g) => g.items)
  .flatMap((it) => (it.withTab ? [[it.href, it.withTab] as const] : [])));

/** The tab that decides whether a navigation item shows: its own, or the one it follows. */
export function shownWithTab(item: Pick<IaItem, "href" | "external" | "hidden" | "personal" | "withTab">): string | null {
  return item.withTab ?? tabIdOf(item);
}

/** A role's tabs: an array narrows, null (or missing) narrows nothing. */
export type Tabs = readonly string[] | null | undefined;

/** The tab of a CIS page path (the longest tab route that is the path or a parent of it), or null for a page outside
 *  the tabs. */
export function tabOf(pathname: string): string | null {
  const path = pathname.replace(/\/+$/, "") || "/";
  const followed = FOLLOWED_TAB.get(path);
  if (followed) return followed;
  for (const { route, tab } of TAB_ROUTES) {
    if (path === route || path.startsWith(route + "/")) return tab;
  }
  return null;
}

/** Does the tab list show the CIS page at `pathname`? A page outside the tabs always shows; null tabs narrow nothing. */
export function tabShown(tabs: Tabs, pathname: string): boolean {
  if (!Array.isArray(tabs)) return true;
  const tab = tabOf(pathname);
  return tab === null || tabs.includes(tab);
}

/** A navigation item as the nav model or lib/adminIa.ts holds it: `tab` (app/_kit/adminNav.tsx NavEntry, whose external
 *  href is already a full URL) wins over the id derived from `href`. */
export interface TabbedItem {
  href: string;
  external?: string | boolean;
  personal?: boolean;
  hidden?: boolean;
  tab?: string | null;
}

/** Does the tab list show this navigation item? (an external item by its own tab id) */
export function itemTabShown(tabs: Tabs, item: TabbedItem): boolean {
  if (!Array.isArray(tabs)) return true;
  let tab: string | null;
  if (item.tab !== undefined) tab = item.tab;
  else if (item.external === "booking") tab = tabIdOf({ ...item, external: "booking" });
  else if (item.external) return false;   // an external item without a known tab id: never shown to a narrowed role
  else return tabShown(tabs, item.href);
  return tab === null || tabs.includes(tab);
}

/** The tabs of `role` in a role -> tabs matrix (the setting), or null when the role is not narrowed. */
export function tabsForRole(matrix: unknown, role: string | null | undefined): readonly string[] | null {
  if (!role || !matrix || typeof matrix !== "object" || Array.isArray(matrix)) return null;
  const list = (matrix as Record<string, unknown>)[role];
  if (!Array.isArray(list)) return null;
  return list.filter((t): t is string => typeof t === "string" && TAB_IDS.includes(t));
}

/** The cis_tabs display cookie: "*" = no narrowing, else the tab ids joined by commas ("" = no tab at all). */
export const TABS_ALL = "*";

export function tabsCookieValue(tabs: Tabs): string {
  return Array.isArray(tabs) ? tabs.join(",") : TABS_ALL;
}

/** The tabs a cis_tabs cookie value holds; a missing cookie (an older session) or "*" narrows nothing. */
export function parseTabsCookie(raw: string | null | undefined): readonly string[] | null {
  if (raw === null || raw === undefined) return null;
  const value = decodeURIComponent(raw);
  if (value === TABS_ALL) return null;
  return value.split(",").filter((t) => TAB_IDS.includes(t));
}
