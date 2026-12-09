// frontend/lib/roleGuide.ts
// AA-1392 — the "Your job here" link of the Today page (/admin/today): the role guide of the root docs
// (docs/guides/roles-who-does-what.md, its Vietnamese copy roles-who-does-what.vi.md), opened in the docs reader
// (/admin/docs) at the section of the signed-in person's role. Pure, tested in lib/roleGuide.test.mjs.
//
// The section follows what the person may do, never a role name (a custom role holds capabilities, not a built-in
// name): the business owner marker first (the My work summary's viewer.is_business_owner), then an administrator
// (settings.write: the tech lead), then a content worker (content.write: the content + B2B staff member's custom
// "Content" role, Content Team, Content Lead), else the guide's table of the roles nobody holds today.
//
// The anchors are the reader's own heading slugs (lib/docsReader.ts slugify, prefixed "doc-"). The page language
// follows the admin UI language (the page picks ROLE_GUIDE or its Vietnamese twin ROLE_GUIDE_VI in
// lib/roleGuide.vi.ts with useLocalized): a Vietnamese UI opens the .vi.md copy at its own Vietnamese heading, since
// the reader shows a translation link through its original with that language chosen and keeps the address hash.
// S309 UAT F1: the link names its language (?lang=en|vi, lib/docsReader.ts addressDocLang), so the reader opens it in
// that language even after the viewer once followed the other one (the address language is never remembered).
// lib/roleGuide.test.mjs checks that every anchor is slugify() of the guide heading it names.

import { readerHref, type DocLang } from "./docsReader.ts";

export type RoleGuideSection = "tech_lead" | "business_owner" | "content_b2b" | "other";

export interface RoleGuideDoc {
  /** The page in the docs bundle (repo-relative path, as the reader's ?path= takes it). */
  path: string;
  /** The page's language, named in the link (?lang=). */
  lang: DocLang;
  /** The heading of each section, as the page writes it. */
  headings: Record<RoleGuideSection, string>;
  /** The reader's slug of each heading (slugify: lower case, punctuation dropped, each space a "-"). */
  anchors: Record<RoleGuideSection, string>;
}

/** The English guide. */
export const ROLE_GUIDE: RoleGuideDoc = {
  path: "docs/guides/roles-who-does-what.md",
  lang: "en",
  headings: {
    tech_lead: "Tech lead (admin)",
    business_owner: "Business owner",
    content_b2b: "Content + B2B staff member",
    other: "Other roles in the code (unused today)",
  },
  anchors: {
    tech_lead: "tech-lead-admin",
    business_owner: "business-owner",
    content_b2b: "content--b2b-staff-member",
    other: "other-roles-in-the-code-unused-today",
  },
};

export interface RoleGuideFacts {
  /** The business owner marker (My work summary viewer.is_business_owner). */
  businessOwner: boolean;
  /** May change platform settings (settings.write): an administrator. */
  admin: boolean;
  /** Does content work (content.write). */
  contentWorker: boolean;
}

/** The guide section of the signed-in person, from what they may do. */
export function roleGuideSection(f: RoleGuideFacts): RoleGuideSection {
  if (f.businessOwner) return "business_owner";
  if (f.admin) return "tech_lead";
  if (f.contentWorker) return "content_b2b";
  return "other";
}

/** The docs reader address of the guide (English or Vietnamese) at that section. */
export function roleGuideHref(doc: RoleGuideDoc, section: RoleGuideSection): string {
  return readerHref({ path: doc.path, lang: doc.lang, hash: `#doc-${encodeURIComponent(doc.anchors[section])}` });
}
