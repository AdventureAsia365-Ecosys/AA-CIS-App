// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/kitGalleryLegal.messages.ts
// Demo text of KitGalleryLegal.tsx, English and Vietnamese. Invented names only; not legal text of any app.

import { defineMessages } from "./i18n";

export const GALLERY_LEGAL_MESSAGES = defineMessages(
  {
    entry: "LegalDocument: a legal page",
    title: "Privacy notice",
    status: "Draft",
    meta: "Example v1 · 4 May 2030",
    notice: "An example page of River Lantern Travel, a company that does not exist.",
    intro: "This example shows the layout of a legal page.",
    collectTitle: "1. What we collect",
    collect: "We keep the name of your lantern.",
    collectMore: "Nothing else is kept in this example.",
    aiTitle: "2. AI features",
    aiAfter: "AI can make mistakes.",
    factTitle: "Route ideas",
    factPurpose: "Suggests the next stop of a river trip.",
    factProvider: "Example AI",
    factData: "The stops you picked.",
    factCheck: "You decide which idea to use.",
    contactTitle: "3. Contact",
    contact: "Ask at the landing stage.",
  },
  {
    entry: "LegalDocument: một trang pháp lý",
    title: "Thông báo quyền riêng tư",
    status: "Bản nháp",
    meta: "Ví dụ v1 · 4 tháng 5, 2030",
    notice: "Trang ví dụ của River Lantern Travel, một công ty không có thật.",
    intro: "Ví dụ này cho thấy bố cục của một trang pháp lý.",
    collectTitle: "1. Chúng tôi thu thập gì",
    collect: "Chúng tôi lưu tên chiếc đèn lồng của bạn.",
    collectMore: "Ví dụ này không lưu gì khác.",
    aiTitle: "2. Tính năng AI",
    aiAfter: "AI có thể sai.",
    factTitle: "Gợi ý lộ trình",
    factPurpose: "Gợi ý điểm dừng tiếp theo của chuyến đi trên sông.",
    factProvider: "AI ví dụ",
    factData: "Các điểm dừng bạn đã chọn.",
    factCheck: "Bạn quyết định dùng gợi ý nào.",
    contactTitle: "3. Liên hệ",
    contact: "Hỏi tại bến thuyền.",
  },
);
