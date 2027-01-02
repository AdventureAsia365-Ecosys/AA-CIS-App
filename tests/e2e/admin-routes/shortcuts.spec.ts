// tests/e2e/admin-routes/shortcuts.spec.ts
// AA-1294 — the keys of the kit ShellFrame in a real app shell (CIS admin, as the administrator on the stub API): `?`
// opens the list once, also on the page that shows the kit gallery (its shells are embedded and listen to nothing);
// Ctrl K toggles the palette, also from a text field; under a dialog neither opens anything; the switch "Single-key
// shortcuts" stops `?` and leaves Ctrl K. The palette and the list themselves: visual/kit-palette.spec.ts.
import { expect, test, type Page } from "@playwright/test";

const list = (page: Page) => page.getByTestId("kit-shortcuts");
const palette = (page: Page) => page.getByRole("dialog", { name: "Global search" });

test.beforeEach(async ({ context, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
});

/** Opens a page and waits until the shell hears its keys. */
async function ready(page: Page, path: string) {
  await page.goto(path);
  await expect(async () => {
    await page.keyboard.press("?");
    await expect(list(page)).toBeVisible({ timeout: 1_000 });
  }).toPass({ timeout: 20_000 });
}

test("? opens one list, Ctrl K toggles the palette, and neither opens over the other", async ({ page }) => {
  await ready(page, "/admin/jobs");
  await expect(list(page).getByTestId("kit-shortcut").last()).toHaveText("Show this list?");
  await page.keyboard.press("Control+k");
  await expect(palette(page), "not over a dialog").toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(list(page)).toHaveCount(0);

  await page.keyboard.press("Control+k");
  await expect(palette(page)).toBeVisible();
  await page.keyboard.press("?");
  await expect(list(page), "not over a dialog, and ? is text in the box").toHaveCount(0);
  await page.keyboard.press("Control+k");
  await expect(palette(page), "Ctrl K closes its own palette from the text box").toHaveCount(0);
});

test("the switch stops ?, not Ctrl K", async ({ page }) => {
  await ready(page, "/admin/jobs");
  await list(page).getByRole("switch", { name: "Single-key shortcuts" }).click();
  await page.keyboard.press("Escape");
  await expect(list(page)).toHaveCount(0);
  await page.keyboard.press("?");
  await page.keyboard.press("Control+k");
  await expect(palette(page)).toBeVisible();
  await expect(list(page)).toHaveCount(0);
});

test("the page with the kit gallery opens one list, not one per shell", async ({ page }) => {
  await ready(page, "/admin/platform/ui-kit");
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "Gallery" }).click();
  await expect(page.getByTestId("kit-gallery-palette-open")).toBeAttached();
  await page.keyboard.press("?");
  await expect(list(page)).toHaveCount(1);
  await expect(list(page).getByTestId("kit-shortcut"), "the demo page's keys stay in its own shell: [, Ctrl K and ?").toHaveCount(3);
});
