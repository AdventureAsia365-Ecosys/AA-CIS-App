// tests/e2e/admin-routes/density.spec.ts
// AA-1295 — the table density switch in the CIS topbar, as the administrator on the stub API: it changes the tables of the
// page at once, the choice survives a reload, and below 1024 px the switch gives its room to the
// breadcrumb and the search box. The kit parts:
// visual/kit-density.spec.ts.
import { expect, test } from "@playwright/test";

test.beforeEach(async ({ context, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
});

test("the topbar switch changes the tables and is remembered; a narrow topbar has none", async ({ page }) => {
  // The gallery's first table has rows without a backend and no padding of its own.
  const openGallery = async () => {
    await page.goto("/admin/platform/ui-kit");
    await expect(async () => {
      await page.getByRole("tab", { name: "Gallery" }).click();
      await expect(page.locator('[data-kit-gallery="table"]')).toBeVisible({ timeout: 1_000 });
    }).toPass({ timeout: 20_000 });
  };
  await openGallery();
  const group = page.getByRole("banner").getByRole("group", { name: "Table density" });
  const compact = group.getByRole("button", { name: "Compact" });
  const cell = page.locator('[data-kit-gallery="table"] td').first();
  await expect(cell).toHaveCSS("padding", "13px 16px");
  await expect(async () => {
    await compact.click();
    await expect(compact).toHaveAttribute("aria-pressed", "true", { timeout: 500 });
  }).toPass({ timeout: 15_000 });
  await expect(cell).toHaveCSS("padding", "6px 10px");

  await openGallery();
  await expect(page.locator("html")).toHaveAttribute("data-density", "compact");
  await expect(compact).toHaveAttribute("aria-pressed", "true");
  await expect(cell).toHaveCSS("padding", "6px 10px");

  await page.setViewportSize({ width: 1024, height: 800 });
  await expect(group).toBeVisible();
  expect(await page.getByRole("banner").evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
  await page.setViewportSize({ width: 1023, height: 800 });
  await expect(group).toBeHidden();
  await expect(cell, "the choice still applies").toHaveCSS("padding", "6px 10px");
});
