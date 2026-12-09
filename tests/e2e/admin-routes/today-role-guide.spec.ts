// tests/e2e/admin-routes/today-role-guide.spec.ts
// AA-1392 — Today's "Your job here" link (frontend/lib/roleGuide.ts) opens the role guide in the docs reader at the
// signed-in person's section: the tech lead at "Tech lead (admin)", the business owner (the summary's
// viewer.is_business_owner) at "Business owner", a content role at "Content + B2B staff member"; a Vietnamese UI
// opens the .vi.md copy at its own heading. The click must land on the heading (its id in the reader is
// doc-<slug>), not on the top of the page. S309 UAT F1: the link names its language (&lang=), and following the
// Vietnamese link once never makes the English link open in Vietnamese afterwards.
//
// Same project and setup as admin-routes.spec.ts (the runner's own `next start` against stub-api.mjs, the unsigned
// stand-in session). The Today summary and the docs bundle are answered in the browser from the fixtures below: a
// guide with the real section headings and invented filler text, long enough that each section starts below the fold.

import { expect, test, type Page } from "@playwright/test";

const STAND_IN_TOKEN = "admin-route-check-stand-in";
const EN_PATH = "docs/guides/roles-who-does-what.md";
const VI_PATH = "docs/guides/roles-who-does-what.vi.md";
const AT = "2026-12-01T02:00:00Z";

const filler = (n: number) =>
  Array.from({ length: n }, (_, i) => `Paragraph ${i + 1} of the section, written for this check only.`).join("\n\n");
const guide = (headings: string[]) =>
  [`# Roles`, filler(30), ...headings.flatMap((h) => [`## ${h}`, filler(30)])].join("\n\n");
const EN_MD = guide(["Tech lead (admin)", "Business owner", "Content + B2B staff member",
  "Other roles in the code (unused today)"]);
const VI_MD = guide(["Tech lead (quản trị)", "Chủ doanh nghiệp", "Nhân viên content + B2B",
  "Các vai trò khác trong code (hôm nay chưa dùng)"]);

const entry = (path: string, lang: string, extra: Record<string, unknown>) => ({
  repo: "AA-Ecosys", path, id: "GUIDE-X", title: "Roles", description: null, type: "reference", status: "draft",
  audience: ["staff"], owner: "tech-lead", last_reviewed: "2026-12-01", generated: false, access: "staff", bytes: 1000,
  lang, nav: "guides", nav_order: 1, ...extra,
});
const SOURCE = { repo: "AA-Ecosys", sha: "0123456789abcdef", ref: "master" };
const MANIFEST = {
  generated_at: AT, rule: "v1", source: SOURCE, search: { available: false },
  pages: [
    entry(EN_PATH, "en", { translations: [{ lang: "vi", path: VI_PATH, title: "Vai trò" }] }),
    entry(VI_PATH, "vi", { translation_of: EN_PATH, title: "Vai trò" }),
  ],
  assets: [], counts: { shown: 1, owner_only_shown: 0, hidden_owner_only: 0 }, is_owner: false, can_feedback: false,
  loaded_at: AT, cache_ttl_s: 300,
};

const summary = (businessOwner: boolean, role: string) => ({
  role, generated_at: AT, contract: "open_items.v1", viewer: { is_business_owner: businessOwner }, tiles: [],
});

async function setUp(page: Page, baseURL: string | undefined, o: { role: string; businessOwner?: boolean; lang?: string }) {
  const url = baseURL ?? "http://localhost:3001";
  await page.context().addCookies([
    { name: "cis_admin_token", value: STAND_IN_TOKEN, url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: o.role, url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
    ...(o.lang ? [{ name: "cis_lang", value: o.lang, url, sameSite: "Lax" as const }] : []),
  ]);
  await page.route("**/api/admin/my-work/summary*", (r) =>
    r.fulfill({ status: 200, json: summary(o.businessOwner ?? false, o.role) }));
  await page.route("**/api/admin/docs/manifest*", (r) => r.fulfill({ status: 200, json: MANIFEST }));
  await page.route("**/api/admin/docs/page?*", (r) => {
    const path = new URL(r.request().url()).searchParams.get("path");
    const page = MANIFEST.pages.find((p) => p.path === path);
    if (!page) return r.fulfill({ status: 404, json: { detail: "not published" } });
    return r.fulfill({ status: 200, json: { page, markdown: path === VI_PATH ? VI_MD : EN_MD, source: SOURCE,
      generated_at: AT } });
  });
}

/** Opens Today, checks the link's section and address, clicks it and checks the reader shows that heading. */
async function followLink(page: Page, section: string, path: string, slug: string) {
  await page.goto("/admin/today", { waitUntil: "load" });
  await expect(page.getByTestId("today-ready")).toBeAttached();
  const link = page.getByTestId("today-role-guide-link");
  await expect(link).toHaveAttribute("data-section", section);
  const lang = path === VI_PATH ? "vi" : "en";
  await expect(link).toHaveAttribute("href",
    `/admin/docs?path=${encodeURIComponent(path)}&lang=${lang}#doc-${encodeURIComponent(slug)}`);
  await link.click();
  await expect(page).toHaveURL(/\/admin\/docs\?path=docs%2Fguides%2Froles-who-does-what\.md/);
  const heading = page.locator(`[id="doc-${slug}"]`);
  await expect(heading).toBeVisible();
  await expect(heading).toBeInViewport();
}

test.describe.configure({ mode: "parallel" });

test("the tech lead's link lands on the tech lead section", async ({ page, baseURL }) => {
  await setUp(page, baseURL, { role: "admin" });
  await followLink(page, "tech_lead", EN_PATH, "tech-lead-admin");
  await expect(page.getByTestId("today-role-guide-link")).toHaveCount(0);
});

test("the business owner's link lands on the business owner section", async ({ page, baseURL }) => {
  await setUp(page, baseURL, { role: "admin", businessOwner: true });
  await followLink(page, "business_owner", EN_PATH, "business-owner");
});

test("a content role's link lands on the content + B2B staff member section", async ({ page, baseURL }) => {
  await setUp(page, baseURL, { role: "content" });
  await followLink(page, "content_b2b", EN_PATH, "content--b2b-staff-member");
});

test("a Vietnamese UI opens the Vietnamese copy at its own heading", async ({ page, baseURL }) => {
  await setUp(page, baseURL, { role: "admin", lang: "vi" });
  await followLink(page, "tech_lead", VI_PATH, "tech-lead-quản-trị");
  await expect(page.getByTestId("docs-lang-switch")).toBeVisible();
});

test("S309 UAT F1: after the Vietnamese link, the English link still lands on the English heading", async ({ page, baseURL }) => {
  await setUp(page, baseURL, { role: "admin", lang: "vi" });
  await followLink(page, "tech_lead", VI_PATH, "tech-lead-quản-trị");
  await expect(page).toHaveURL(/lang=vi/);
  const stored = await page.evaluate(() => window.localStorage.getItem("aa_docs_lang"));
  expect(stored).toBeNull();                                   // a link's language is never remembered
  await page.context().addCookies([{ name: "cis_lang", value: "en", url: baseURL ?? "http://localhost:3001",
    sameSite: "Lax" }]);
  await followLink(page, "tech_lead", EN_PATH, "tech-lead-admin");
  await expect(page.locator("article[lang]")).toHaveAttribute("lang", "en");
});

