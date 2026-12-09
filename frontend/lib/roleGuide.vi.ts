// frontend/lib/roleGuide.vi.ts
// AA-1392 — the Vietnamese twin of ROLE_GUIDE (lib/roleGuide.ts): the guide's Vietnamese copy, its headings and the
// reader's slugs of them. Picked with useLocalized({ en: ROLE_GUIDE, vi: ROLE_GUIDE_VI }).

import type { RoleGuideDoc } from "./roleGuide.ts";

export const ROLE_GUIDE_VI: RoleGuideDoc = {
  path: "docs/guides/roles-who-does-what.vi.md",
  lang: "vi",
  headings: {
    tech_lead: "Tech lead (quản trị)",
    business_owner: "Chủ doanh nghiệp",
    content_b2b: "Nhân viên content + B2B",
    other: "Các vai trò khác trong code (hôm nay chưa dùng)",
  },
  anchors: {
    tech_lead: "tech-lead-quản-trị",
    business_owner: "chủ-doanh-nghiệp",
    content_b2b: "nhân-viên-content--b2b",
    other: "các-vai-trò-khác-trong-code-hôm-nay-chưa-dùng",
  },
};
