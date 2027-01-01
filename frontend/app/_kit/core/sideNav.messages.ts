// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/sideNav.messages.ts
// The own text of the kit sidebar (core/SideNav.tsx), English and Vietnamese. Labels of the items, the brand and the
// counts come from the app, already translated.

import { defineMessages } from "./i18n";

export const SIDE_NAV_MESSAGES = defineMessages(
  {
    sidebar: "Sidebar",
    primary: "Primary",
    collapse: "Collapse",
    expandSidebar: "Expand sidebar",
    collapseSidebar: "Collapse sidebar",
    expandSidebarKey: "Expand sidebar ([)",
    collapseSidebarKey: "Collapse sidebar ([)",
    sidebarKey: "Collapse or expand the sidebar",
    closeMenu: "Close menu",
  },
  {
    sidebar: "Thanh bên",
    primary: "Điều hướng chính",
    collapse: "Thu gọn",
    expandSidebar: "Mở rộng thanh bên",
    collapseSidebar: "Thu gọn thanh bên",
    expandSidebarKey: "Mở rộng thanh bên ([)",
    collapseSidebarKey: "Thu gọn thanh bên ([)",
    sidebarKey: "Thu gọn hoặc mở rộng thanh bên",
    closeMenu: "Đóng menu",
  },
);
