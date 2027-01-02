"use client";
// app/_kit/useAdminShell.tsx
// AA-1297: what the CIS admin passes to the kit AppShell (core/AppShell.tsx): the menu of this role, the phone's bottom
// bar, the name of the page and the account menu, as finished data. The kit draws them; what is decided here is which
// page a person sees and which one is current.
//
// - The groups, items and icons come from adminNav.tsx (lib/adminIa.ts), filtered by role and tabs (AA-1431). A section
//   keeps the id of its English label, so what a person has folded (aa_nav_groups:cis-admin) stays folded.
// - The current item is the longest match (/admin/tenants/agencies is CRM agencies, not the Directory at /admin/tenants);
//   a page of Booking admin (Trade, AA-1037) never is: it opens in the same tab, a full page load.
// - The Review Queue shows its pending count, one request shared by the sidebar and the bottom bar.

import type { ReactNode } from "react";
import { usePathname } from "next/navigation";
import { ClipboardList, Gauge, Inbox, Library, ListChecks, LogOut, Settings, ShieldCheck } from "lucide-react";
import { canSeePage, isStaffRole, landingPage } from "@/lib/rbac";
import { RBAC_MESSAGES } from "@/lib/rbac.messages";
import { LOGIN_PATH, logoutNavigationTarget } from "@/lib/staffLogout";
import { isActiveEntry, pageSection, pageTitle, useNavLabel, visibleGroups, type NavGroup } from "./adminNav";
import type { ShellAccount } from "./core/appShell";
import { navBadgeText } from "./core/NavGroup";
import type { ShellItem } from "./core/sideNav";
import { navGroupId } from "./core/sidebarStore";
import { useT } from "./core/useI18n";
import { SHELL_MESSAGES } from "./shell.messages";
import { useAdminIdentity } from "./useAdminIdentity";
import { useReviewPendingCount } from "./useReviewPendingCount";
import { useRoleTabs } from "./useRoleTabs";

const REVIEW_PAGE = "/admin/review";

// AA-1156 / AA-1190: Today first for every role that lands there; Overview only for a role that may open Overview but
// not Today (none of the built-in roles today: an administrator reaches it from the Today rows).
const BOTTOM: readonly { href: string; label: string; icon: ReactNode; unlessCanSee?: string }[] = [
  { href: "/admin/today", label: "Today", icon: <Inbox size={20} /> },
  { href: "/admin/overview", label: "Overview", icon: <Gauge size={20} />, unlessCanSee: "/admin/today" },
  { href: REVIEW_PAGE, label: "Review", icon: <ClipboardList size={20} /> },
  { href: "/admin/master-content", label: "Master", icon: <Library size={20} /> },
  { href: "/admin/jobs", label: "Jobs", icon: <ListChecks size={20} /> },
];

/** A one-item group named like its item needs no title over it. */
function groupTitle(group: NavGroup): string | null {
  return group.items.length === 1 && group.items[0].label === group.label ? null : group.label;
}

/** The menu, the bottom bar, the brand link and the crumb for this person on this page. */
export function useAdminNav() {
  const pathname = usePathname() ?? "";
  const { role } = useAdminIdentity();
  const tabs = useRoleTabs();
  const pending = useReviewPendingCount();
  const t = useT(SHELL_MESSAGES);
  const navLabel = useNavLabel();
  const groups = visibleGroups(role, tabs);

  const item = (href: string, label: string, icon: ReactNode): ShellItem => ({
    id: href, href, icon, label: navLabel(label),
    ...(href === REVIEW_PAGE && pending ? { count: pending, countLabel: t("waiting", navBadgeText(pending)) } : null),
  });
  const title = (group: NavGroup) => {
    const label = groupTitle(group);
    return label && navLabel(label);
  };
  const section = pageSection(pathname);

  return {
    sections: groups.map((g) => ({
      id: navGroupId(g.label),
      label: title(g),
      items: g.items.map((n) => ({ ...item(n.href, n.label, n.icon), open: n.external ? "app" as const : "page" as const })),
    })),
    activeId: groups.flatMap((g) => g.items).find((n) => isActiveEntry(n, pathname))?.href ?? null,
    bottomItems: BOTTOM
      .filter((b) => canSeePage(role, b.href, tabs) && !(b.unlessCanSee && canSeePage(role, b.unlessCanSee, tabs)))
      .map((b) => item(b.href, b.label, b.icon)),
    brand: {
      href: landingPage(role), name: "Adventure Asia", detail: t("adminSubtitle"), label: t("logoAria"), title: t("logoTitle"),
      testId: "sidebar-logo",
    },
    crumb: { section: section ? navLabel(section) : t("admin"), page: navLabel(pageTitle(pathname)) },
  };
}

// AA-816 (C4): a full navigation, not the router. For a Cognito session the logout route answers with the Cognito /logout
// URL, which must be visited to clear the managed-login cookie (otherwise the next sign-in is silent for up to an hour);
// a legacy session gets "/login". Only those two shapes are followed (logoutNavigationTarget); anything else is /login.
async function signOut() {
  let target = LOGIN_PATH;
  try {
    const res = await fetch("/api/auth/admin-logout", { method: "POST" });
    const data = (await res.json().catch(() => ({}))) as { redirect?: unknown };
    target = logoutNavigationTarget(data.redirect);
  } catch {
    // ignore: go to /login either way; the proxy checks the session again on the next request.
  }
  window.location.assign(target);
}

export function useAdminAccount(): ShellAccount {
  const t = useT(SHELL_MESSAGES);
  const roleLabel = useT(RBAC_MESSAGES);
  const { userName, role, roleName } = useAdminIdentity();   // AA-1155: roleName = a custom role's name
  return {
    name: userName,
    detail: isStaffRole(role) ? roleLabel(role) : roleName,
    initials: userName.charAt(0).toUpperCase(),
    actions: [
      { id: "settings", label: t("settings"), icon: <Settings size={15} />, href: "/admin/settings" },
      // AA-1366: the person's own Security page (password, authenticator app), outside the admin shell: a full load.
      { id: "security", label: t("security"), icon: <ShieldCheck size={15} />, href: "/security", open: "app" },
      { id: "sign-out", label: t("signOut"), icon: <LogOut size={15} />, onSelect: () => void signOut() },
    ],
  };
}
