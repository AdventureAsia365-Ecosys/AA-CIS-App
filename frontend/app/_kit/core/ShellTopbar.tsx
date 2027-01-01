// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/ShellTopbar.tsx
// AA-1297 — the one top bar of every app shell, drawn from data (core/appShell.ts): the menu button of the phone drawer,
// the crumb, the search trigger, the language, density and theme switches, the app's own `tools` (its bell, its
// assistant) and the account menu. The look is the CIS admin's. Rendered in the `topbar` slot of a ShellFrame, which
// gives it the drawer and the palette; what changes with the width is CSS (appShell.ts).

import { useSyncExternalStore, type ReactNode } from "react";
import { Menu, Monitor, Moon, Search, Sun } from "lucide-react";
import { AccountMenu } from "./AccountMenu";
import { TOPBAR_CSS, type ShellAccount, type ShellChoice, type ShellCrumb } from "./appShell";
import { APP_SHELL_MESSAGES } from "./appShell.messages";
import { IconButton, Pressable } from "./Buttons";
import type { Density } from "./density";
import { DensitySwitch } from "./DensitySwitch";
import { LangSwitch } from "./LangSwitch";
import { useShell } from "./ShellFrame";
import type { ThemeChoice } from "./theme";
import { K, RADIUS, SPACE, TYPE, sans } from "./tokens";
import { useHydrated } from "./useHydrated";
import { useT } from "./useI18n";

export interface ShellTopbarProps {
  /** null: a page outside the menu. */
  crumb?: ShellCrumb | null;
  /** What the search box says ("Search tours, jobs…"); it opens the palette. Without it there is no search. */
  searchLabel?: string;
  /** Between the switches and the account: what only this app has (a bell, an assistant). */
  tools?: ReactNode;
  /** The app's theme store. */
  theme: ShellChoice<ThemeChoice>;
  /** The app's density store; without one there is no switch. Hidden below 1024 px. */
  density?: ShellChoice<Density>;
  /** false: the app sets the language elsewhere (default true). */
  langSwitch?: boolean;
  account: ShellAccount;
  /** `crumb` also gives `<crumb>-title`; `account` gives `<account>-panel` and `<account>-detail`. */
  testIds?: { bar?: string; menu?: string; crumb?: string; search?: string; theme?: string; account?: string };
}

export function ShellTopbar({
  crumb, searchLabel, tools, theme, density, langSwitch = true, account, testIds = {},
}: ShellTopbarProps) {
  return (
    <>
      <style href="aa-kit-topbar" precedence="default">{TOPBAR_CSS}</style>
      <header
        data-kit-top="bar"
        data-testid={testIds.bar}
        style={{ background: K.card, borderBottom: `1px solid ${K.line}`, fontFamily: sans }}
      >
        <MenuButton testId={testIds.menu} />
        {crumb && <Crumb crumb={crumb} testId={testIds.crumb} />}
        {/* Takes the free room with or without a search box, so what follows stays at the right edge. */}
        <div style={{ flex: 1, minWidth: 0, display: "flex", justifyContent: "center" }}>
          {searchLabel && <SearchBox label={searchLabel} testId={testIds.search} />}
        </div>
        <div data-kit-top="end">
          {searchLabel && <SearchIcon />}
          {langSwitch && <LangSwitch />}
          {density && <DensityChoice store={density} />}
          <ThemeSwitch store={theme} testId={testIds.theme} />
          {tools}
          <AccountMenu account={account} testId={testIds.account} />
        </div>
      </header>
    </>
  );
}

/** Opens the drawer; only below the frame's breakpoint. */
function MenuButton({ testId }: { testId?: string }) {
  const t = useT(APP_SHELL_MESSAGES);
  const shell = useShell();
  if (!shell) return null;
  return (
    <span data-kit-top="menu">
      <IconButton
        variant="plain" label={t("openMenu")} testId={testId} onClick={shell.openDrawer}
        aria-controls={shell.sidebarId} aria-expanded={shell.drawerOpen} style={{ ...PHONE_ICON, color: K.ink3 }}
      >
        <Menu size={20} />
      </IconButton>
    </span>
  );
}

function Crumb({ crumb: { section, page }, testId }: { crumb: ShellCrumb; testId?: string }) {
  return (
    <div data-testid={testId} style={{ display: "flex", alignItems: "center", gap: SPACE.xs, minWidth: 0, overflow: "hidden", fontSize: TYPE.small }}>
      {section && <span data-kit-top="crumb-root" style={{ color: K.muted2, flexShrink: 0 }}>{section}</span>}
      {section && <span data-kit-top="crumb-root" aria-hidden="true" style={{ color: K.muted2, flexShrink: 0 }}>/</span>}
      <span data-testid={testId && `${testId}-title`} title={page}
        style={{ fontWeight: 600, color: K.ink, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
        {page}
      </span>
    </div>
  );
}

/** A button that looks like a search field. Its visible words are its name (WCAG 2.5.3); the key is aria-keyshortcuts. */
function SearchBox({ label, testId }: { label: string; testId?: string }) {
  const shell = useShell();
  const mac = useHydrated() && /mac|iphone|ipad/i.test(navigator.userAgent);
  return (
    <Pressable
      data-kit-top="search"
      testId={testId}
      onClick={shell?.openPalette}
      aria-keyshortcuts="Control+K Meta+K"
      style={{
        display: undefined,   // in the CSS: a phone has the icon instead
        alignItems: "center", gap: SPACE.sm, maxWidth: 420, minWidth: 0, overflow: "hidden", padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: RADIUS.pill,
        border: `1px solid ${K.line}`, background: K.bg, color: K.muted, fontFamily: sans, fontSize: TYPE.small,
      }}
    >
      <Search size={15} style={{ flexShrink: 0 }} />
      <span style={{ flex: 1, textAlign: "left", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{label}</span>
      <kbd aria-hidden="true" data-kit-top="key" style={{
        fontFamily: sans, fontSize: TYPE.caption, color: K.muted, border: `1px solid ${K.line}`, borderRadius: RADIUS.sm,
        padding: `0 ${SPACE.sm}`, background: K.card, flexShrink: 0,
      }}>{mac ? "⌘K" : "Ctrl K"}</kbd>
    </Pressable>
  );
}

function SearchIcon() {
  const t = useT(APP_SHELL_MESSAGES);
  const shell = useShell();
  return (
    <span data-kit-top="search-icon">
      <IconButton variant="plain" label={t("search")} onClick={shell?.openPalette} style={{ ...PHONE_ICON, color: K.ink3 }}>
        <Search size={18} />
      </IconButton>
    </span>
  );
}

function useChoice<T>(store: ShellChoice<T>): T {
  return useSyncExternalStore(store.subscribe, store.getSnapshot, store.getServerSnapshot);
}

function DensityChoice({ store }: { store: ShellChoice<Density> }) {
  return <span data-kit-top="density"><DensitySwitch density={useChoice(store)} onChange={store.setChoice} /></span>;
}

const THEMES = [
  { key: "light", label: "themeLight", Icon: Sun },
  { key: "dark", label: "themeDark", Icon: Moon },
  { key: "system", label: "themeSystem", Icon: Monitor },
] as const;

/** One button: light, dark, then the system's. */
function ThemeSwitch({ store, testId }: { store: ShellChoice<ThemeChoice>; testId?: string }) {
  const t = useT(APP_SHELL_MESSAGES);
  const choice = useChoice(store);
  const i = THEMES.findIndex((o) => o.key === choice);
  const { label, Icon } = THEMES[i];
  const next = THEMES[(i + 1) % THEMES.length];
  return (
    <IconButton
      variant="plain"
      testId={testId}
      onClick={() => store.setChoice(next.key)}
      title={t("themeTitle", t(label), t(next.label))}
      label={t("themeAria", t(label), t(next.label))}
      style={{ width: 36, height: 36, color: choice === "system" ? K.muted : K.accent }}
    >
      <Icon size={16} />
    </IconButton>
  );
}

const PHONE_ICON = { width: 40, height: 40 } as const;
