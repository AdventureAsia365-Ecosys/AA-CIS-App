// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/record.messages.ts
// The own text of the record page patterns (RecordLayout, FactList, the external KitLink), English and Vietnamese.

import { defineMessages } from "./i18n";

export const RECORD_MESSAGES = defineMessages(
  {
    facts: "Key facts",
    side: "People, tasks and tags",
    showFacts: "Show all facts",
    hideFacts: "Hide facts",
    notSet: "Not set",
    copy: (label: string) => `Copy ${label}`,
    copied: "Copied",
    copyFailed: "Could not copy. Select the text and copy it.",
    newTab: "(opens in a new tab)",
  },
  {
    facts: "Thông tin chính",
    side: "Người phụ trách, việc cần làm và nhãn",
    showFacts: "Xem tất cả thông tin",
    hideFacts: "Ẩn bớt thông tin",
    notSet: "Chưa có",
    copy: (label: string) => `Sao chép ${label}`,
    copied: "Đã sao chép",
    copyFailed: "Không sao chép được. Hãy chọn chữ rồi tự sao chép.",
    newTab: "(mở trong tab mới)",
  },
);
