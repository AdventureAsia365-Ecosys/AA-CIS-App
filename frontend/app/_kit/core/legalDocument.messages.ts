// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/legalDocument.messages.ts
// The own words of LegalDocument (core/LegalDocument.tsx), English and Vietnamese. The document's text is the page's.

import { defineMessages } from "./i18n";

export const LEGAL_DOCUMENT_MESSAGES = defineMessages(
  {
    onThisPage: "On this page",
    inBrief: "In brief",
    providers: "AI providers",
    data: "What they receive",
    check: "Who checks",
  },
  {
    onThisPage: "Trong trang này",
    inBrief: "Tóm tắt",
    providers: "Nhà cung cấp AI",
    data: "Họ nhận gì",
    check: "Ai kiểm tra",
  },
);
