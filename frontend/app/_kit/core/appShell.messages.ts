// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/appShell.messages.ts
// The own text of the kit top bar, account menu and bottom bar (core/ShellTopbar.tsx, AccountMenu.tsx, BottomBar.tsx),
// English and Vietnamese. Everything else in them comes from the app, already translated.

import { defineMessages } from "./i18n";

export const APP_SHELL_MESSAGES = defineMessages(
  {
    openMenu: "Open navigation menu",
    search: "Search",
    theme: "Theme",
    themeLight: "Light",
    themeDark: "Dark",
    themeSystem: "System",
    themeTitle: (current: string, next: string) => `Theme: ${current}. Click for ${next}`,
    themeAria: (current: string, next: string) => `Theme: ${current}. Switch to ${next}`,
    account: "Account",
    accountMenu: "Account menu",
    // The visible name first (WCAG 2.5.3).
    accountMenuFor: (name: string) => `${name}, account menu`,
    primaryMobile: "Primary (mobile)",
    menu: "Menu",
  },
  {
    openMenu: "Mở menu điều hướng",
    search: "Tìm kiếm",
    theme: "Giao diện",
    themeLight: "Sáng",
    themeDark: "Tối",
    themeSystem: "Theo hệ thống",
    themeTitle: (current: string, next: string) => `Giao diện: ${current}. Bấm để đổi sang ${next}`,
    themeAria: (current: string, next: string) => `Giao diện: ${current}. Đổi sang ${next}`,
    account: "Tài khoản",
    accountMenu: "Menu tài khoản",
    accountMenuFor: (name: string) => `${name}, menu tài khoản`,
    primaryMobile: "Điều hướng chính (di động)",
    menu: "Menu",
  },
);
