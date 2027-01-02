"use client";
// app/_kit/AdminShell.tsx
// AA-752 — the single admin shell. The admin layout (app/admin/layout.tsx) renders it once around
// every admin page; no page renders a sidebar itself any more.
//
// AA-1297: the kit draws the shell (core AppShell: the sidebar, the top bar with the account menu, the phone's bottom bar,
// in the ShellFrame); this file passes the CIS configuration. The menu, the crumb and the account are in
// useAdminShell.tsx; what only CIS has stands in slots: the Apps list (SidebarApps), the bell, the view-as banner and the
// palette. Every page renders the kit PageFrame, which is the scroll region (`main="page"`). KitLinkProvider is around
// all of it: a kit link, in the menu or on a page, moves through the Next router instead of loading the app again.
//
// AA-994: the shell renders the one I18nProvider of the admin (language from the `cis_lang` cookie, English by
// default), so the topbar switch changes the text of the shell and of every page below it.
//
// AA-1127 C3: the shell also renders the kit ReadOnlyProvider with the API's read-only hint for this session
// (useSessionAccess, GET /admin/session), so a page hides its run / save / paid buttons with useReadOnly() / WriteOnly.
// AA-1157: inside an owner's "view as a lower role" session the hint is read-only too (reason view_as) and the
// StaffViewAsBanner sits above the page.
// AA-1217: the shell renders one kit ToastProvider for every admin page, so any page can show a toast (an API error
// that used to be a browser alert(), an undo toast); a page that mounts its own provider keeps using its own.
// S300 UI audit K-7 (PageHeader v2): the shell gives every page its name in the IA (the nav label of the route, in the UI
// language) through the kit PageIaProvider, so a PageHeader without `title` says what the nav and the top bar crumb
// say; the tab's app name is the one product name (lib/productName.ts).

import { useCallback } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { PRODUCT_NAME } from "../../lib/productName";
import { navLabelIn, pageSection, pageTitle } from "./adminNav";
import { AdminPalette } from "./AdminPalette";
import { AppShell } from "./core/AppShell";
import type { Lang } from "./core/i18n";
import { KitLinkProvider } from "./core/KitLink";
import { PageIaProvider } from "./core/PageHeaderParts";
import { ReadOnlyProvider } from "./core/ReadOnly";
import { ToastProvider } from "./core/Toast";
import { I18nProvider, useT } from "./core/useI18n";
import { densityStore } from "./density";
import { langStore } from "./i18n";
import { NotificationsBell } from "./NotificationsBell";
import { SessionKeepAlive } from "./SessionKeepAlive";
import { SHELL_MESSAGES } from "./shell.messages";
import { SidebarApps } from "./SidebarApps";
import { StaffViewAsBanner } from "./StaffViewAsBanner";
import { themeStore } from "./theme";
import { useAdminAccount, useAdminNav } from "./useAdminShell";
import { useSessionAccess } from "./useSessionAccess";

// The names the browser tests read.
const TEST_IDS = { side: "admin-sidebar", nav: "admin-nav", collapse: "sidebar-collapse", bottom: "admin-bottom-nav" };

export function AdminShell({ children }: { children: React.ReactNode }) {
  const { readOnly } = useSessionAccess();
  return (
    <I18nProvider store={langStore}>
      <ReadOnlyProvider readOnly={readOnly}>
        {/* AA-816: refreshes a Cognito session while the page stays open (no-op for legacy). */}
        <SessionKeepAlive />
        <KitLinkProvider component={Link}>
          {/* The page renders the kit AdminMain as its frame and scroll region (never a hand-written <main>). */}
          <AdminFrame><ToastProvider><AdminPageIa>{children}</AdminPageIa></ToastProvider></AdminFrame>
        </KitLinkProvider>
      </ReadOnlyProvider>
    </I18nProvider>
  );
}

/** The kit shell with the CIS menu, account and slots. Inside the I18nProvider: its texts follow the language. */
function AdminFrame({ children }: { children: React.ReactNode }) {
  const nav = useAdminNav();
  const account = useAdminAccount();
  const t = useT(SHELL_MESSAGES);
  return (
    <AppShell
      {...nav}
      account={account}
      appName={PRODUCT_NAME}
      main="page"
      navScope="cis-admin"
      sidebarId="admin-sidebar-drawer"
      sidebarFoot={<SidebarApps />}
      searchLabel={t("searchPlaceholder")}
      tools={<NotificationsBell />}
      theme={themeStore}
      density={densityStore}
      phoneSwitches="account"
      banner={() => <StaffViewAsBanner />}
      palette={(c) => <AdminPalette open={c.paletteOpen} onClose={c.closePalette} />}
      testIds={TEST_IDS}
    >
      {children}
    </AppShell>
  );
}

/** The current route's IA entry (nav label and group), or null outside the nav. Each reader names it in its own
 *  language (PageIaValue): a page part that hydrates late still matches its server HTML. */
function AdminPageIa({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() ?? "";
  const value = useCallback((lang: Lang) => {
    const section = pageSection(pathname);
    return section ? { title: navLabelIn(pageTitle(pathname), lang), section: navLabelIn(section, lang) } : null;
  }, [pathname]);
  return <PageIaProvider value={value}>{children}</PageIaProvider>;
}
