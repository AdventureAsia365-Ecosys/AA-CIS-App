"use client";
// app/_kit/AdminShell.tsx
// AA-752 — the single admin shell. The admin layout (app/admin/layout.tsx) renders it once around
// every admin page; no page renders a sidebar itself any more.
//
// AA-1008 (S6e, root ADR 0016 decision 1): the frame is the kit core ShellFrame; this file is the CIS
// configuration of it. Layout: [Sidebar | (Topbar over the page content)]. Every page renders the kit
// AdminMain / PageFrame (the standard padding, phone rule and its own scroll), which is the scroll region
// (`main="page"`). Below 768px the ShellFrame turns the sidebar into an off-canvas drawer opened by the
// topbar ☰ or the BottomNav "More", with the backdrop and Esc; the fixed BottomNav appears (globals.css).
// The ⌘K / Ctrl K palette state is the ShellFrame's too.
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

import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";
import { BottomNav } from "./BottomNav";
import { CommandPalette } from "./CommandPalette";
import { SessionKeepAlive } from "./SessionKeepAlive";
import { ShellFrame } from "./core/ShellFrame";
import { ReadOnlyProvider } from "./core/ReadOnly";
import { ToastProvider } from "./core/Toast";
import { PageIaProvider } from "./core/PageHeaderParts";
import { usePathname } from "next/navigation";
import { useCallback } from "react";
import { navLabelIn, pageSection, pageTitle } from "./adminNav";
import { PRODUCT_NAME } from "../../lib/productName";
import type { Lang } from "./core/i18n";
import { I18nProvider } from "./core/useI18n";
import { langStore } from "./i18n";
import { useSessionAccess } from "./useSessionAccess";
import { StaffViewAsBanner } from "./StaffViewAsBanner";

export function AdminShell({ children }: { children: React.ReactNode }) {
  const { readOnly } = useSessionAccess();
  return (
    <I18nProvider store={langStore}>
      <ReadOnlyProvider readOnly={readOnly}>
        {/* AA-816: refreshes a Cognito session while the page stays open (no-op for legacy). */}
        <SessionKeepAlive />
        <ShellFrame
          drawerBelow={768}
          main="page"
          appName={PRODUCT_NAME}
          sidebarId="admin-sidebar-drawer"
          sidebar={(c) => <Sidebar drawerOpen={c.drawerOpen} onNavigate={c.closeDrawer} />}
          topbar={(c) => <Topbar onOpenSearch={c.openPalette} onOpenMenu={c.openDrawer} />}
          banner={() => <StaffViewAsBanner />}
          bottomNav={(c) => <BottomNav onOpenMore={c.openDrawer} />}
          palette={(c) => <CommandPalette open={c.paletteOpen} onClose={c.closePalette} />}
        >
          {/* The page renders the kit AdminMain as its frame and scroll region (never a hand-written <main>). */}
          <ToastProvider><AdminPageIa>{children}</AdminPageIa></ToastProvider>
        </ShellFrame>
      </ReadOnlyProvider>
    </I18nProvider>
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
