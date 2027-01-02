// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitGalleryAppShell.tsx
// AA-1297 — the gallery entries "app-shell" (a whole AppShell in a box; its account menu opened is the pixel state
// `account-menu-open`), "phone-bar" (the phone's top bar with the switches in it and in the account menu, opened as the
// pixel state `phone-account-menu-open`) and "bottom-bar" (the phone's bar, shown at every width here). `contain: layout` keeps the drawer
// and the bar, which are fixed to the screen in an app, inside the box. The switches of the demo change nothing but
// themselves, except the language, which is the gallery's own.

import type { ReactNode } from "react";
import {
  Bell, BookOpen, Briefcase, CreditCard, Globe, House, Inbox, LogOut, Settings,
} from "lucide-react";
import { AppShell } from "./AppShell";
import { phoneTopbarCss, type ShellAccount, type ShellChoice } from "./appShell";
import { BottomBar } from "./BottomBar";
import { IconButton } from "./Buttons";
import { GALLERY_APP_SHELL_MESSAGES } from "./kitGalleryAppShell.messages";
import type { ShellItem, ShellSection } from "./sideNav";
import { ShellTopbar } from "./ShellTopbar";
import { K, RADIUS, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

type EntryFrame = (p: { id: string; title: string; children: ReactNode }) => ReactNode;

/** A choice that lives as long as the page. An app passes its createThemeStore / createDensityStore store. */
function demoChoice<T>(initial: T): ShellChoice<T> {
  let value = initial;
  const listeners = new Set<() => void>();
  return {
    subscribe: (cb) => { listeners.add(cb); return () => { listeners.delete(cb); }; },
    getSnapshot: () => value,
    getServerSnapshot: () => initial,
    setChoice: (next) => { value = next; listeners.forEach((l) => l()); },
  };
}
const THEME = demoChoice<"light" | "dark" | "system">("system");
const DENSITY = demoChoice<"comfortable" | "compact">("comfortable");

const BOX = { contain: "layout", border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, overflow: "hidden" } as const;

function useDemoItems(size: number): { home: ShellItem; requests: ShellItem; cases: ShellItem; alerts: ShellItem } {
  const t = useT(GALLERY_APP_SHELL_MESSAGES);
  return {
    home: { id: "home", href: "#kit-gallery-shell-home", label: t("home"), icon: <House size={size} /> },
    requests: { id: "requests", href: "#kit-gallery-shell-requests", label: t("requests"), icon: <Inbox size={size} />, count: 12, countLabel: t("waiting", "12") },
    cases: { id: "cases", href: "#kit-gallery-shell-cases", label: t("cases"), icon: <Briefcase size={size} /> },
    alerts: { id: "alerts", href: "#kit-gallery-shell-alerts", label: t("alerts"), icon: <Bell size={size} />, count: 120, countLabel: t("waiting", "99+") },
  };
}

function useDemoAccount(): ShellAccount {
  const t = useT(GALLERY_APP_SHELL_MESSAGES);
  return {
    name: "Mai Demo",
    detail: t("role"),
    initials: "MD",
    actions: [
      { id: "settings", label: t("settings"), icon: <Settings size={15} />, href: "#kit-gallery-shell-settings" },
      { id: "billing", label: t("billing"), icon: <CreditCard size={15} />, href: "#kit-gallery-shell-billing", open: "app" },
      { id: "website", label: t("website"), icon: <Globe size={15} />, href: "#kit-gallery-shell-website", open: "tab" },
      { id: "sign-out", label: t("signOut"), icon: <LogOut size={15} />, onSelect: () => {}, testId: "kit-gallery-sign-out" },
    ],
    extra: <a href="#kit-gallery-shell-terms" style={{ color: K.muted }}>{t("terms")}</a>,
  };
}

function AppShellDemo() {
  const t = useT(GALLERY_APP_SHELL_MESSAGES);
  const { home, requests, cases } = useDemoItems(16);
  const phone = useDemoItems(20);
  const sections: ShellSection[] = [
    { id: "home", label: null, items: [home] },
    { id: "work", label: t("work"), items: [requests, cases, { id: "tours", href: "#kit-gallery-shell-tours", label: t("tours"), icon: <BookOpen size={16} /> }] },
    { id: "settings", label: null, atBottom: true, items: [
      { id: "settings", href: "#kit-gallery-shell-settings", label: t("settings"), icon: <Settings size={16} /> },
    ] },
  ];
  return (
    <div data-kit-gallery-state="account-menu-open" style={{ ...BOX, height: 480 }}>
      <AppShell
        embedded
        appName={t("name")}
        sidebarId="kit-gallery-app-shell-drawer"
        mainId="kit-gallery-app-shell-main"
        mainStyle={{ padding: SPACE.lg, fontSize: TYPE.small, color: K.body }}
        navLabel={t("title")}
        navScope="kit-gallery-app"
        brand={{ href: "#kit-gallery-shell-home", name: t("name"), detail: t("detail"), label: t("brand") }}
        sections={sections}
        activeId="requests"
        bottomItems={[phone.home, phone.requests, phone.cases]}
        crumb={{ section: t("work"), page: t("requests") }}
        searchLabel={t("searchLabel")}
        theme={THEME}
        density={DENSITY}
        tools={<IconButton variant="plain" label={t("alerts")}><Bell size={16} /></IconButton>}
        account={useDemoAccount()}
        testIds={{
          side: "kit-gallery-app-shell-side", bar: "kit-gallery-topbar", menu: "kit-gallery-menu", search: "kit-gallery-search",
          theme: "kit-gallery-theme", account: "kit-gallery-account", bottom: "kit-gallery-app-shell-bottom",
        }}
      >
        {t("body")}
      </AppShell>
    </div>
  );
}

/** The phone's top bar with both places of its switches, shown at every width here. The box is a 390 px phone without the
 *  48 px of the menu button, which needs a ShellFrame around the bar. */
function PhoneBarDemo() {
  const t = useT(GALLERY_APP_SHELL_MESSAGES);
  const account = useDemoAccount();
  return (
    <div data-kit-gallery-box="phone-bar" data-kit-gallery-state="phone-account-menu-open" style={{ display: "flex", flexWrap: "wrap", gap: SPACE.lg }}>
      <style href="aa-kit-gallery-phonebar" precedence="default">
        {phoneTopbarCss('[data-kit-gallery-box="phone-bar"] [data-kit-top="bar"]')}
      </style>
      {([["bar", "inBar", 60], ["account", "inAccount", 400]] as const).map(([where, text, height]) => (
        <div key={where} style={{ width: 342, maxWidth: "100%" }}>
          <p style={{ margin: `0 0 ${SPACE.sm}`, fontSize: TYPE.caption, color: K.muted }}>{t(text)}</p>
          <div style={{ ...BOX, height, background: K.surfacePage }}>
            <ShellTopbar
              crumb={{ section: t("work"), page: t("invoices") }}
              searchLabel={t("searchLabel")}
              theme={THEME}
              phoneSwitches={where}
              tools={<IconButton variant="plain" label={t("alerts")}><Bell size={16} /></IconButton>}
              account={account}
              testIds={{ bar: `kit-gallery-phone-${where}`, crumb: `kit-gallery-phone-${where}-crumb`, account: `kit-gallery-phone-${where}-menu` }}
            />
          </div>
        </div>
      ))}
    </div>
  );
}

function BottomBarDemo() {
  const { home, requests, cases, alerts } = useDemoItems(20);
  return (
    <div data-kit-gallery-box="bottom-bar" style={{ ...BOX, maxWidth: 390, height: 120, background: K.surfacePage }}>
      {/* An app shows the bar on a phone only. */}
      <style href="aa-kit-gallery-bottombar" precedence="default">
        {'[data-kit-gallery-box="bottom-bar"] [data-kit-bottom] { display: flex; position: absolute; left: 0; right: 0; bottom: 0; height: 60px; box-sizing: border-box; }'}
      </style>
      <BottomBar embedded items={[home, requests, cases, alerts]} activeId="requests" testId="kit-gallery-bottom-bar" />
    </div>
  );
}

export function AppShellEntries({ Entry }: { Entry: EntryFrame }) {
  const t = useT(GALLERY_APP_SHELL_MESSAGES);
  return (
    <>
      <Entry id="app-shell" title={t("title")}>
        <AppShellDemo />
      </Entry>
      <Entry id="phone-bar" title={t("phoneTitle")}>
        <PhoneBarDemo />
      </Entry>
      <Entry id="bottom-bar" title={t("bottomTitle")}>
        <BottomBarDemo />
      </Entry>
    </>
  );
}
