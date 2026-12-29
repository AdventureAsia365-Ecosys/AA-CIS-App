// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/combobox.messages.ts
// AA-1243 — the text of the kit's Combobox, TourPicker and TourListPicker, English and Vietnamese. What an option says (a
// country, a length, a badge) comes from the app.

import { defineMessages } from "./i18n";

export const COMBOBOX_MESSAGES = defineMessages(
  {
    short: (n: number) => `Type at least ${n} ${n === 1 ? "letter" : "letters"}.`,
    searching: "Searching…",
    none: "Nothing matches. Try other words.",
    results: (n: number) => `${n} ${n === 1 ? "result" : "results"}`,
    failed: "The search did not work.",
    retry: "Retry",
    fromPrice: "from",
    chosen: (n: number) => `${n} ${n === 1 ? "tour" : "tours"} chosen`,
    remove: "Take off the list",
  },
  {
    short: (n: number) => `Gõ ít nhất ${n} chữ cái.`,
    searching: "Đang tìm…",
    none: "Không có kết quả. Hãy thử từ khác.",
    results: (n: number) => `${n} kết quả`,
    failed: "Không tìm được.",
    retry: "Thử lại",
    fromPrice: "từ",
    chosen: (n: number) => `Đã chọn ${n} tour`,
    remove: "Bỏ khỏi danh sách",
  },
);
