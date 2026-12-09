// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/navPatterns.messages.ts
// The own text of the kit navigation and notice patterns (Tabs v2 "More", Callout, PageHeader `back`, PageNotFound),
// English and Vietnamese. Kept apart from kit.messages.ts so these patterns ship without touching the shared catalogue.

import { defineMessages } from "./i18n";

export const NAV_PATTERN_MESSAGES = defineMessages(
  {
    tabsMore: "More",
    tabsMoreWith: (label: string) => `More: ${label}`,
    tabsMoreList: "More sections",
    calloutDismiss: "Dismiss",
    backTo: (label: string) => `Back to ${label}`,
    notFoundTitle: "Page not found",
    notFoundBody: "This page does not exist or has moved. Check the address, or go back and pick the page from the menu.",
    notFoundHome: "Go to the start page",
  },
  {
    tabsMore: "Thêm",
    tabsMoreWith: (label: string) => `Thêm: ${label}`,
    tabsMoreList: "Các mục khác",
    calloutDismiss: "Ẩn",
    backTo: (label: string) => `Quay lại ${label}`,
    notFoundTitle: "Không tìm thấy trang",
    notFoundBody: "Trang này không tồn tại hoặc đã chuyển chỗ. Hãy kiểm tra địa chỉ, hoặc quay lại và chọn trang trong menu.",
    notFoundHome: "Về trang bắt đầu",
  },
);
