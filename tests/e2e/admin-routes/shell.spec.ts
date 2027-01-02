// tests/e2e/admin-routes/shell.spec.ts
// AA-1297: the CIS admin's shell, drawn by the kit AppShell from app/_kit/useAdminShell.tsx, on the built admin with the
// stub API: how each kind of link opens, what a person stored before still counts (rail, folded groups, theme, density), the
// account menu by keyboard, signing out, a role with few tabs, the phone drawer and the phone's top bar (no page name cut), Vietnamese, and no hydration error. The kit
// parts on their own: visual/kit-side-nav.spec.ts and visual/kit-app-shell.spec.ts.
// SHELL_SHOTS=<folder> also saves a picture of every state (1440, 1024, 390 px; light and dark; EN and VI).

import { expect, test, type Page } from "@playwright/test";

const BOOKING = "https://booking.lumiguides.it.com";

interface Who { role?: string; lang?: string; tabs?: string; stored?: Record<string, string>; pending?: number }

async function open(page: Page, baseURL: string | undefined, path: string, { role = "admin", lang = "en", tabs, stored = {}, pending = 12 }: Who = {}) {
  const url = baseURL ?? "http://localhost:3001";
  const cookie = (name: string, value: string) => ({ name, value, url, sameSite: "Lax" as const });
  await page.context().addCookies([
    { ...cookie("cis_admin_token", "admin-route-check-stand-in"), httpOnly: true },
    cookie("cis_role", role), cookie("cis_user", "Route%20Check%20Admin"), cookie("cis_lang", lang),
    ...(tabs === undefined ? [] : [cookie("cis_tabs", tabs)]),
  ]);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (/hydrat|did not match|Minified React/i.test(m.text())) errors.push(m.text()); });
  await page.addInitScript((kv) => {
    if (sessionStorage.getItem("seeded")) return;   // a reload keeps what the page stored itself
    sessionStorage.setItem("seeded", "1");
    for (const [k, v] of Object.entries(kv)) localStorage.setItem(k, v);
  }, stored);
  await page.route(/\/api\/admin\/review-queue\?status=pending&page=1&page_size=1$/, (r) =>
    r.fulfill({ status: 200, json: { items: [], pagination: { total: pending } } }));
  await page.goto(path, { waitUntil: "load" });
  await expect(side(page)).toHaveAttribute("data-hydrated", "true", { timeout: 20_000 });
  return errors;
}

const side = (page: Page) => page.getByTestId("admin-sidebar");
const nav = (page: Page) => page.getByTestId("admin-nav");
const width = (page: Page) => side(page).evaluate((el) => Math.round(el.getBoundingClientRect().width));
const account = (page: Page) => page.getByRole("button", { name: "Route Check Admin, account menu" });

test("links: a page through the router, another app's page in this tab, one current item, the count in the name", async ({ page, baseURL }) => {
  const errors = await open(page, baseURL, "/admin/review", { stored: { "aa_nav_groups:cis-admin": "trade=open" } });
  await expect(nav(page).locator('[aria-current="page"]')).toHaveCount(1);
  await expect(nav(page).locator('[aria-current="page"]')).toHaveAccessibleName("Review Queue 12 waiting");
  const trade = nav(page).locator(`a[href^="${BOOKING}/"]`);
  expect(await trade.count()).toBeGreaterThan(0);
  for (const a of await trade.all()) expect(await a.getAttribute("target")).toBeNull();
  await page.evaluate(() => { (window as unknown as { kept: boolean }).kept = true; });
  await nav(page).getByRole("link", { name: "Master Content" }).click();
  await expect(page).toHaveURL(/\/admin\/master-content/);
  await expect(nav(page).locator('[aria-current="page"]')).toHaveAccessibleName("Master Content");
  expect(await page.evaluate(() => (window as unknown as { kept?: boolean }).kept), "the app was not loaded again").toBe(true);
  expect(errors).toEqual([]);
});

test("the longest match is the current item, and the crumb names it", async ({ page, baseURL }) => {
  await open(page, baseURL, "/admin/tenants/agencies");
  await expect(nav(page).locator('[aria-current="page"]')).toHaveAttribute("href", "/admin/tenants/agencies");
  await expect(page.getByRole("banner")).toContainText(/Tenants\s*\/\s*CRM agencies/);
});

test("what was stored before still counts: the rail, the folded groups, the theme and the density", async ({ page, baseURL }) => {
  const stored = { cis_sidebar: "collapsed", "aa_nav_groups:cis-admin": "platform=open,tenants=closed", cis_theme: "dark", cis_density: "compact" };
  const errors = await open(page, baseURL, "/admin/review", { stored });
  await expect(side(page)).toHaveAttribute("data-collapsed", "true");
  await expect.poll(() => width(page)).toBe(68);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).toHaveAttribute("data-density", "compact");
  await expect(nav(page).getByRole("button")).toHaveCount(0);   // no group header in the rail, every item shown
  await expect(nav(page).getByRole("link", { name: "Jobs" })).toBeVisible();
  await expect(page.getByTestId("sidebar-app-booking")).toBeVisible();
  await page.getByTestId("sidebar-collapse").click();
  await expect.poll(() => width(page)).toBe(236);
  await expect(page.getByTestId("nav-group-platform-toggle")).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByTestId("nav-group-tenants-toggle")).toHaveAttribute("aria-expanded", "false");
  await page.getByRole("button", { name: "Theme: Dark. Switch to System" }).click();
  await page.reload({ waitUntil: "load" });
  await expect(side(page)).toHaveAttribute("data-collapsed", "false");
  await expect(page.getByRole("button", { name: "Theme: System. Switch to Light" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("the Apps list stands outside the folding menu, named, above Collapse", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 620 });
  await open(page, baseURL, "/admin/review");
  const apps = side(page).getByRole("group", { name: "Apps" });
  for (const id of ["sidebar-app-booking", "sidebar-app-tripplanner", "sidebar-collapse"]) await expect(page.getByTestId(id)).toBeInViewport({ ratio: 1 });
  await expect(apps.getByRole("link")).toHaveCount(2);
  await expect(apps.getByRole("button")).toHaveCount(0);
  await expect(page.getByTestId("sidebar-app-booking")).toHaveAttribute("target", "_blank");
});

test("1024 px with the sidebar open, in Vietnamese: the top bar fits and nothing in it overlaps", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1024, height: 800 });
  await open(page, baseURL, "/admin/review", { lang: "vi" });
  const bar = page.getByRole("banner");
  expect(await bar.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
  const search = bar.getByRole("button", { name: /^Tìm tour/ });
  const out = await search.evaluate((el) => [...el.children].filter((c) => c.getClientRects().length > 0
    && c.getBoundingClientRect().right > el.getBoundingClientRect().right + 1).length);
  expect(out, "parts that stick out of the search box").toBe(0);
});

test("the account menu by keyboard: Esc gives the focus back, Settings goes through the router", async ({ page, baseURL }) => {
  await open(page, baseURL, "/admin/review");
  await account(page).focus();
  await page.keyboard.press("Enter");
  const item = (name: string) => page.getByRole("menuitem", { name });
  await expect(item("Settings")).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(item("Security")).toBeFocused();
  await expect(item("Security")).toHaveAttribute("href", "/security");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(account(page)).toBeFocused();
  await page.keyboard.press("Enter");
  await item("Settings").click();
  await expect(page).toHaveURL(/\/admin\/settings/);
});

test("signing out follows the Cognito address of the answer, and nothing else", async ({ page, baseURL }) => {
  const cognito = "https://staff-auth.example.test/logout?client_id=demo&logout_uri=https%3A%2F%2Fadmin.example.test%2Flogin";
  await page.route("https://staff-auth.example.test/**", (r) => r.fulfill({ status: 200, contentType: "text/html", body: "signed out" }));
  for (const [redirect, lands] of [[cognito, /^https:\/\/staff-auth\.example\.test\/logout\?client_id=demo/], ["https://elsewhere.example.test/", /\/login/]] as const) {
    await open(page, baseURL, "/admin/review");
    await page.unroute("**/api/auth/admin-logout");
    await page.route("**/api/auth/admin-logout", async (r) => {
      expect(r.request().method()).toBe("POST");
      await page.context().clearCookies();
      await r.fulfill({ status: 200, json: { redirect } });
    });
    await account(page).click();
    await page.getByRole("menuitem", { name: "Sign out" }).click();
    await expect(page).toHaveURL(lands);
  }
});

test("a role with few tabs sees only those, in the sidebar and in the bottom bar", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/admin/session", (r) => r.fulfill({ status: 200, json: { role: "content", read_only: false, tabs: ["review"] } }));
  await open(page, baseURL, "/admin/review", { role: "content", tabs: "review" });
  const bar = page.getByTestId("admin-bottom-nav");
  await expect(bar.getByRole("link", { name: "Review 12 waiting" })).toHaveAttribute("aria-current", "page");
  await expect(bar.getByRole("link", { name: "Master" })).toHaveCount(0);
  await expect(bar.getByRole("link", { name: "Jobs" })).toHaveCount(0);
  await expect(nav(page).locator('a[href="/admin/master-content"], a[href="/admin/jobs"]')).toHaveCount(0);
});

test("a phone: the drawer opens from both buttons at full width whatever is stored, a link closes it, Vietnamese", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const errors = await open(page, baseURL, "/admin/review", { lang: "vi", stored: { cis_sidebar: "collapsed" } });
  await expect(side(page)).not.toBeInViewport();
  await page.getByTestId("admin-bottom-nav").getByRole("button", { name: "Menu" }).click();
  await expect(side(page)).toBeInViewport({ ratio: 1 });
  expect(await width(page)).toBe(264);
  await expect(side(page).getByRole("group", { name: "Ứng dụng" })).toBeVisible();
  await expect(page.getByTestId("sidebar-collapse")).toBeHidden();
  await page.keyboard.press("Escape");
  await expect(side(page)).not.toBeInViewport();
  await page.getByRole("banner").getByRole("button", { name: "Mở menu điều hướng" }).click();
  await nav(page).locator('a[href="/admin/master-content"]').click();
  await expect(page).toHaveURL(/\/admin\/master-content/);
  await expect(side(page)).not.toBeInViewport();
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide, "the page scrolls sideways").toBeLessThanOrEqual(0);
  expect(errors).toEqual([]);
});

test("a phone: the language and theme switches are in the account menu, and only there", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const errors = await open(page, baseURL, "/admin/review");
  const bar = page.getByRole("banner");
  const shownLang = page.getByTestId("lang-switch").filter({ visible: true });
  const barTheme = bar.getByRole("button", { name: /^(Theme|Giao diện): / });
  await expect(shownLang).toHaveCount(0);
  await expect(barTheme).toHaveCount(0);
  await account(page).click();
  await shownLang.getByRole("button", { name: "VI" }).click();
  await bar.getByRole("radiogroup", { name: "Giao diện" }).getByRole("radio", { name: "Tối" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload({ waitUntil: "load" });
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).toHaveAttribute("lang", "vi");
  // The same menu on a wide screen: the switches are in the bar, and no one finds them twice.
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(barTheme).toHaveCount(1);
  await bar.locator('button[aria-haspopup="menu"]').click();
  await expect(shownLang).toHaveCount(1);
  await expect(bar.getByRole("radiogroup")).toHaveCount(0);
  expect(errors).toEqual([]);
});

for (const lang of ["en", "vi"]) {
  test(`a phone: the top bar cuts no page's name at 390 (${lang})`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, baseURL, "/admin/review", { lang });
    await page.evaluate(() => document.fonts.ready);
    const names = await page.evaluate(() => {
      // Every name the crumb can show from the menu, each put in the crumb in turn.
      const title = document.querySelector<HTMLElement>('header[data-kit-top="bar"] span[title]')!;
      const labels = [...document.querySelectorAll<HTMLElement>('[data-testid="admin-nav"] a [data-kit-nav="label"]')].map((e) => e.textContent!);
      return [title.textContent!, ...labels].map((name) => {
        title.textContent = name;
        return { name, over: title.scrollWidth - title.clientWidth, room: title.parentElement!.clientWidth };
      });
    });
    expect(names.length).toBeGreaterThan(25);
    expect(names.filter((n) => n.over > 0)).toEqual([]);
  });
}

const SHOTS = process.env.SHELL_SHOTS;
for (const size of [1440, 1024, 390]) for (const theme of ["light", "dark"]) for (const lang of ["en", "vi"]) {
  test(`pictures ${size} ${theme} ${lang}`, async ({ page, baseURL }) => {
    test.skip(!SHOTS, "SHELL_SHOTS is not set");
    const shot = (state: string) => page.screenshot({ path: `${SHOTS}/${size}-${theme}-${lang}-${state}.png` });
    await page.setViewportSize({ width: size, height: size === 390 ? 844 : 900 });
    const errors = await open(page, baseURL, "/admin/review", { lang, stored: { cis_theme: theme, "aa_nav_groups:cis-admin": "platform=open" } });
    await shot("page");
    await page.getByRole("banner").locator('button[aria-haspopup="menu"]').click();
    await expect(page.getByRole("menuitem")).toHaveCount(3);
    await shot("account-menu");
    await page.keyboard.press("Escape");
    if (size === 390) {
      await page.getByTestId("admin-bottom-nav").getByRole("button").click();
      await page.waitForTimeout(400);   // the drawer slides in
      await shot("drawer");
    } else {
      await page.getByTestId("nav-group-aa-catalogue-toggle").click();
      await shot("folded-group");
      await page.getByTestId("sidebar-collapse").click();
      await page.waitForTimeout(400);
      await shot("rail");
    }
    expect(errors).toEqual([]);
  });
}
