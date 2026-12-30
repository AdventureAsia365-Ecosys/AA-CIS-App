// tests/e2e/admin-routes/status-tabs.spec.ts
// AA-1300 Done-when: the Now tab of the Ecosystem status page fits one 1440x900 screen (the page was 15,952 px in the
// S300 audit), and each tab reads and shows only its own part. Same project and setup as admin-routes.spec.ts (the
// runner's own `next start` against stub-api.mjs, the unsigned stand-in administrator session). The stub gives every tab
// the same whole answer, so the status read is answered here instead: four apps, an objective, more attention items than
// the setting lists, and per `part` ONLY the sections that part shows. App health of one app opens in a drawer from its
// row, asks only for that app, and gives the focus back. Invented values only.

import { expect, test, type Page, type Route } from "@playwright/test";

const STAND_IN_TOKEN = "admin-route-check-stand-in";
const AT = "2026-12-01T03:00:00+00:00";
const LISTED = 3;      // thresholds.status_now_items of the answer below
const ITEMS = 7;       // more than that, one of them set aside
const APPS = ["cis", "tripplanner", "booking", "crm"];
const ok = (data: unknown) => ({ status: "ok", as_of: AT, refresh_s: 300, data });
const none = { status: "unavailable", reason: "fixture", message: "Not in this fixture." };

const item = (i: number) => ({ id: `zz-item-${i}`, severity: i < 2 ? "sev2" : "sev3", app: APPS[i % 4],
  title: `Invented problem ${i} with a title long enough to need the whole line of the row it is on, and then some more`,
  detail: `Invented detail ${i}`, since: AT, count: 1, status: i === ITEMS - 1 ? "acked" : "open", source: "ECS",
  links: [{ label: "Jobs", href: "/admin/jobs" }] });
const app = (id: string) => ({ app: id, label: id, overall: { status: "ok" }, deployed_sha: "dev-1a2b3c4d5e", ready: "ready",
  workers: 1, health: { state: "ok", sampled_at: AT }, activity: { status: "ok", items: [] },
  traffic: { status: "ok", requests: 12345, errors: 12, error_rate_pct: 0.1, p95_ms: 420, errors_level: "ok", p95_level: "warn" } });
const burn = { burn: 0.4, events: 900, bad: 1, state: "ok" };
const SLO = { rules: { target_pct: 99.5, window_days: 30, budget_warn_pct: 25, budget_warn_key: "k", min_requests: 50,
  fast: { window_min: 60, factor: 14 }, slow: { window_hours: 6, factor: 6 }, target_key: "k", window_key: "k", fast_window_key: "k",
  fast_factor_key: "k", slow_window_key: "k", slow_factor_key: "k" }, sample_minutes: 5,
  rows: APPS.map((a) => ({ app: a, label: a, measured: true, basis: "requests", availability_pct: 99.9, target_pct: 99.5,
    budget_left_pct: 80, events: 1000, bad: 1, below_target: false, fast: burn, slow: burn })) };
const signals = { status: "ok", as_of: AT, refresh_s: 300, deploys: [], alarm_bands: [], annotations: [],
  apps: Object.fromEntries(APPS.map((a) => [a, { measured: true, rate_per_min: [1, 2], error_pct: [0, 0], p95_ms: [300, 420],
    requests: [15, 30] }])) };

const SECTIONS: Record<string, Record<string, unknown>> = {
  now: { signals, apps: ok(APPS.map(app)), anomaly: ok({ rows: [], ready: true }), slo: ok(SLO) },
  trends: { signals, jobs: none, ai: none, cost: none, forecast: none, slo: ok(SLO),
    changes: ok({ rows: [], counts: {}, types: [], unavailable: {} }) },
  reference: { runtimes: none, resources: none, events: ok([]), delivery: none, external: none },
};
function answer(part: string) {
  const base = {
    generated_at: AT, environment: "dev", previous: null, buckets: ["2026-12-01T02:30:00+00:00", "2026-12-01T02:45:00+00:00"],
    range: { key: "24h", start: "2026-11-30T03:00:00+00:00", end: AT, step_s: 900, span_s: 86400 },
    thresholds: { stale_factor: { value: 3, key: "k" }, history_days: { value: 14, key: "k" },
      status_now_items: { value: LISTED, key: "k" } },
    sections: SECTIONS[part],
    sources: Object.keys(SECTIONS[part]).map((section) => ({ section, source: "Invented", refresh_s: 300, as_of: AT, state: "ok" })),
    viewer: { can_ack: true },
  };
  if (part === "reference") return { ...base, pipelines: [] };
  if (part !== "now") return base;
  return { ...base,
    verdict: { status: "attention", open: ITEMS - 1, set_aside: 1, unknown: [], attention: Array.from({ length: ITEMS }, (_, i) => item(i)),
      resolved: [{ id: "r1", app: "cis", text: "Invented, resolved", t: AT, t2: AT }],
      chips: { alarms_firing: 1, open_alerts: 2, deploy_gate: "open", deploy_gate_blocked_by: [] } },
    acks: { rules: { reason_min_chars: 20, ack_hours: 24, mute_max_days: 7, snooze_hours: [1], snooze_tomorrow_hour: 8 },
      recent: [{ id: 1, item_id: "zz", app: "cis", severity: "sev3", title: "Invented", action: "ack", state: "acked", by: "zz",
        by_name: "Zz", at: AT, until: AT, reason: "Invented reason", cleared_at: null, cleared_by_name: null, cleared_reason: null }] } };
}
const INCIDENT = { incident_id: 7, title: "Invented incident", severity: "sev2", status: "investigating", app: "cis", item_id: null,
  owner: "zz", owner_name: "Zz", summary: null, declared_by: "zz", declared_by_name: "Zz", declared_at: AT, updated_at: AT,
  resolved_at: null };

const SHA = "1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b";
const HOST = "ip-10-9-8-7.example.internal:41:zz9";
const card = (id: string, own: object) => ({ id, label: id, repo_url: "https://example.com/repo", status: "ok",
  overall: { status: "ok", reason: `Invented reason of ${id}`, basis: ["Health check"] }, probe: { status: "ok", reason: "" },
  traffic: { state: "ok", reason: null, has_data: true, requests: 1234567, errors: 0, error_rate_pct: 0, throttles: 0, p95_ms: 420,
    alarms_total: 3, alarms_firing: 0, kind: "apigw", resources: ["zz"], window_hours: 24, as_of: AT }, ...own,
  generated_at: AT, _cached: false });
const probed = { health_url: "https://example.com/health", git_sha: SHA, commit_url: "https://example.com/commit",
  health: { http_status: 200, status: "ok" }, ready: { http_status: 200, status: "ok", db: "ok", schema_version: "zz-001" } };
const CARDS: Record<string, object> = {
  cis: card("cis", { api: { git_sha: SHA, commit_url: "https://example.com/commit", task_revision: 12 }, parity: true, problems: [],
    workers: [{ worker_id: HOST, git_sha: SHA, commit_url: "https://example.com/commit", task_revision: 12, running_jobs: 2,
      last_seen_at: AT }], schema: { version: "900", required: "900", status: "ok", db: "ok" },
    deploy_gate: { active: 0, by_status: {}, safe_to_deploy: true, exempt_kinds: [] } }),
  tripplanner: card("tripplanner", { spend_today: { cost_usd: 1.5, calls: 12, by_stage: [], cap_usd: 10, pct_of_cap: 15,
    cap_label: "invented cap", level: "ok", since: "00:00 UTC", stages: ["zz_stage"] }, ai: { paused: false, reason: null } }),
  booking: card("booking", probed),
  crm: card("crm", probed),
};
const CRM_JOBS = { status: "ok", kinds: [{ kind: "zz_invented_reminder_kind", queued: 4, running: 1, failed_24h: 0,
  oldest_queued_age_s: 3780 }] };
/** What only that app's body shows. */
const OWN: Record<string, string> = { cis: "platform-cis-workers", tripplanner: "platform-tp-spend",
  booking: "platform-app-booking-health", crm: "platform-app-crm-jobs" };

type Seen = { status: string[]; paths: string[]; crashes: string[] };
/** Answer the page's own reads; `status` may answer one status read itself (true = answered). */
async function serve(page: Page, status?: (route: Route, part: string | null) => Promise<boolean>): Promise<Seen> {
  const seen: Seen = { status: [], paths: [], crashes: [] };
  page.on("pageerror", (e) => seen.crashes.push(String(e.message)));
  page.on("request", (r) => {
    const u = new URL(r.url());
    if (u.pathname.startsWith("/api/admin/")) seen.paths.push(u.pathname.slice("/api/admin/".length));
  });
  await page.route("**/api/admin/overview/incidents", (r) => r.fulfill({ json: { incidents: [INCIDENT], open: 1,
    lessons_url: "https://example.com/lessons" } }));
  await page.route("**/api/admin/platform/apps/**", (r) => {
    const rest = new URL(r.request().url()).pathname.split("/platform/apps/")[1];
    return r.fulfill({ json: rest === "crm/jobs" ? CRM_JOBS : CARDS[rest] });
  });
  await page.route("**/api/admin/overview/status?*", async (route) => {
    const u = new URL(route.request().url());
    seen.status.push(u.search.slice(1));
    const part = u.searchParams.get("part");
    if (status && await status(route, part)) return;
    await route.fulfill({ json: answer(part ?? "now") });
  });
  return seen;
}

test.beforeEach(async ({ context, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: STAND_IN_TOKEN, url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
});

const main = (page: Page) => page.locator('main[data-kit-frame="page"]');
const tab = (page: Page, i: number) => page.getByTestId("status-tabs").getByRole("tab").nth(i);

for (const lang of ["en", "vi"]) {
  test(`Now fits one 1440x900 screen with four apps, an open incident and more items than listed (${lang})`, async ({
    page, context, baseURL }) => {
    await context.addCookies([{ name: "cis_lang", value: lang, url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
    await page.setViewportSize({ width: 1440, height: 900 });
    const seen = await serve(page);
    await page.goto("/admin/overview");
    await expect(page.getByTestId("status-app-crm")).toBeVisible({ timeout: 20_000 });
    await expect(page.getByTestId("status-incident-open-7")).toBeVisible();
    await expect(tab(page, 0)).toHaveText(lang === "vi" ? "Hiện tại" : "Now");
    await expect(page.getByTestId("status-verdict-title")).toContainText(String(ITEMS - 1));   // the count of ALL items
    await expect(page.getByTestId("status-attention").getByRole("listitem")).toHaveCount(LISTED);
    for (const a of APPS) await expect(page.getByTestId(`status-app-${a}`)).toBeVisible();
    const m = await main(page).evaluate((el) => ({ scroll: el.scrollHeight, client: el.clientHeight }));
    expect(m.scroll, `Now is ${m.scroll} px in a ${m.client} px frame`).toBeLessThanOrEqual(m.client);

    await page.getByTestId("status-att-all").click();
    await expect(page.getByTestId("status-attention").getByRole("listitem")).toHaveCount(ITEMS);
    await page.getByTestId("status-att-zz-item-0-details").click();
    await expect(page.getByTestId("status-att-zz-item-0")).toContainText("Invented detail 0");
    expect(seen.crashes).toEqual([]);
  });
}

test("each tab sends only its own requests, also while the next answer is slow", async ({ page }) => {
  let release = () => {};
  const held = new Promise<void>((r) => { release = r; });
  const seen = await serve(page, async (_route, part) => { if (part === "trends") await held; return false; });
  await page.goto("/admin/overview");
  await expect(page.getByTestId("status-verdict-title")).toBeVisible({ timeout: 20_000 });
  expect(new Set(seen.status)).toEqual(new Set(["range=24h&part=now"]));
  for (const p of ["overview/tenants", "overview/views", "ops-assist/track", "ops-assist/changes", "ops-assist/replays"]) {
    expect(seen.paths, `${p} on Now`).not.toContain(p);
  }

  // Trends is slow: the answer of Now (no changes, no cost) must not be drawn as Trends
  await tab(page, 1).click();
  await expect(page).toHaveURL(/tab=trends/);
  await expect(page.getByTestId("status-tab-trends")).toBeVisible();
  await expect(page.getByTestId("status-body")).toHaveCount(0);
  release();
  await expect(page.getByTestId("status-signals")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("status-changes")).toBeVisible();
  await expect(page.getByTestId("status-verdict")).toHaveCount(0);
  expect(seen.paths).not.toContain("ops-assist/changes");

  await tab(page, 2).click();
  await expect(page.getByTestId("status-services")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("status-assistant")).toBeVisible();
  await expect(page.getByTestId("status-signals")).toHaveCount(0);
  expect(new Set(seen.status)).toEqual(new Set(["range=24h&part=now", "range=24h&part=trends", "range=24h&part=reference"]));
  expect(seen.crashes).toEqual([]);
});

test("the tab stays: reload, leave and come back, switch the last old-link key off, reset", async ({ page }) => {
  const seen = await serve(page);
  await page.goto("/admin/overview?compare=1");
  await expect(page.getByTestId("status-tab-trends")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("status-signals")).toBeVisible({ timeout: 20_000 });
  expect(seen.status).toContain("range=24h&compare=true&part=trends");
  await page.getByTestId("status-compare").getByRole("switch").click();
  await expect(page).toHaveURL(/\?tab=trends$/);
  await expect(page.getByTestId("status-tab-trends")).toBeVisible();

  await tab(page, 2).click();
  await page.reload();
  await expect(page.getByTestId("status-tab-reference")).toBeVisible({ timeout: 20_000 });
  await page.goto("/admin/jobs");
  await page.goBack();
  await expect(page.getByTestId("status-tab-reference")).toBeVisible({ timeout: 20_000 });

  await page.goto("/admin/overview?svc=attention");
  await expect(page.getByTestId("status-services")).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: "Reset view" }).click();
  await expect(page).toHaveURL(/\?tab=reference$/);
});

test("the arrow keys move between the tabs", async ({ page }) => {
  await serve(page);
  await page.goto("/admin/overview");
  await expect(page.getByTestId("status-verdict-title")).toBeVisible({ timeout: 20_000 });
  await tab(page, 0).focus();
  await page.keyboard.press("ArrowRight");
  await expect(tab(page, 1)).toBeFocused();
  await expect(page.getByTestId("status-tab-trends")).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByTestId("status-tab-reference")).toBeVisible();
});

test("an API that does not know a part yet is asked for everything", async ({ page }) => {
  const seen = await serve(page, async (route, part) => {
    if (part !== "reference") return false;
    await route.fulfill({ status: 422, json: { detail: [{ loc: ["query", "part"], msg: "String should match pattern" }] } });
    return true;
  });
  await page.goto("/admin/overview?tab=reference");
  await expect(page.getByTestId("status-services")).toBeVisible({ timeout: 20_000 });
  expect(seen.status.slice(0, 2)).toEqual(["range=24h&part=reference", "range=24h"]);
});

for (const [i, key] of ["now", "trends", "reference"].entries()) {
  test(`390 px: ${key} has no sideways scroll`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await serve(page);
    await page.goto(`/admin/overview?tab=${key}`);
    await expect(tab(page, i)).toHaveAttribute("aria-selected", "true", { timeout: 20_000 });
    await expect(page.getByTestId("status-body")).toBeVisible({ timeout: 20_000 });
    if (key === "trends") await expect(page.getByTestId("status-signals")).toBeVisible({ timeout: 20_000 });
    const m = await main(page).evaluate((el) => ({ scroll: el.scrollWidth, client: el.clientWidth }));
    expect(m.scroll).toBeLessThanOrEqual(m.client);
  });
}

const drawer = (page: Page) => page.getByTestId("app-drawer");
const appReads = (seen: Seen) => seen.paths.filter((p) => p.startsWith("platform/apps"));

test("a row opens App health of that app only, and Escape gives the focus back to the row", async ({ page }) => {
  const seen = await serve(page);
  await page.goto("/admin/overview", { waitUntil: "networkidle" });
  await expect(page.getByTestId("status-app-crm")).toBeVisible({ timeout: 20_000 });
  expect(appReads(seen), "a closed drawer asks nothing").toEqual([]);

  const asked: string[] = [];
  for (const [i, a] of APPS.entries()) {
    const row = page.getByTestId(`status-app-${a}`);
    if (i % 2) await row.click();
    else { await row.focus(); await page.keyboard.press("Enter"); }
    await expect(drawer(page).getByTestId(OWN[a])).toBeVisible();
    await expect(drawer(page).getByRole("heading", { level: 2 })).toHaveCount(1);
    await expect(drawer(page)).toContainText(`Invented reason of ${a}`);
    await expect(drawer(page)).toContainText("1,234,567 requests");
    await expect(page).toHaveURL(new RegExp(`[?]appHealth=${a}$`));
    if (a === "crm") await expect(drawer(page)).toContainText("1 h 03 m");
    asked.push(`platform/apps/${a}`, ...(a === "crm" ? ["platform/apps/crm/jobs"] : []));
    expect(appReads(seen)).toEqual(asked);
    await page.keyboard.press("Escape");
    await expect(drawer(page)).toHaveCount(0);
    await expect(row).toBeFocused();
    await expect(page).toHaveURL(/[/]admin[/]overview$/);
  }
  expect(seen.crashes).toEqual([]);
});

/** Reasons as the API sends them (codes next to the English), for the rows and the drawers of two apps. */
const BEHIND = { reason: "no live worker; schema/db not ready (schema_behind)",
  reasons: [{ code: "no_live_worker" }, { code: "schema_not_ready", status: "schema_behind" }] };
const ALL_OK = { reason: "Health check passes and traffic looks normal", reasons: [{ code: "all_ok" }] };
const SAID = {
  en: { all: "Health check passes and traffic looks normal", row: "Healthy", sick: "Needs a look", ready: "schema behind",
    worker: "no live worker", probe: "503 not ready", db: "db not configured", due: "2 zz_kind jobs due soon",
    gate: "1 rerun wave open", note: "TripPlanner has no health check yet", cap: "Daily cap",
    not: /không|Ổn định/ },
  vi: { all: "Kiểm tra sức khoẻ đạt và lưu lượng bình thường", row: "Ổn định", sick: "Cần xem lại", ready: "schema chưa kịp",
    worker: "không có worker nào đang chạy", probe: "503 chưa sẵn sàng", db: "db chưa cấu hình",
    due: "2 job zz_kind sắp đến hạn", gate: "1 wave chạy lại đang mở", note: "TripPlanner chưa có kiểm tra sức khoẻ",
    cap: "Hạn mức ngày",
    not: /Health check|no live worker|rerun wave|Needs a look|invented cap|schema behind|not.ready|not.configured|due soon/ },
} as const;

for (const lang of ["en", "vi"] as const) {
  for (const width of [1440, 390]) {
    test(`the status reason follows the page language in the rows and the drawer (${lang}, ${width} px)`, async ({
      page, context, baseURL }) => {
      await context.addCookies([{ name: "cis_lang", value: lang, url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
      await page.setViewportSize({ width, height: 900 });
      const say = SAID[lang];
      const seen = await serve(page, async (route, part) => {
        const a = answer(part ?? "now") as { sections: Record<string, unknown> };
        const rows = APPS.map((id) => (id === "cis"
          ? { ...app(id), overall: { status: "degraded", ...BEHIND }, ready: "schema_behind" }
          : { ...app(id), overall: { status: "ok", ...ALL_OK }, ready: "ok" }));
        await route.fulfill({ json: { ...a, sections: { ...a.sections, apps: ok(rows) } } });
        return true;
      });
      const cis = { ...CARDS.cis, status: "degraded", overall: { status: "degraded", ...BEHIND, basis: ["Health check"] },
        probe: { status: "degraded", ...BEHIND }, problems: BEHIND.reason.split("; "), parity: false, workers: [],
        schema: { version: "899", required: "900", status: "schema_behind", db: "ok" },
        deploy_gate: { active: 0, by_status: {}, safe_to_deploy: false, exempt_kinds: [], open_waves: 1, blocking_running: {},
          blocking_due: { zz_kind: 2 }, exec_scripts: [], exec_scripts_error: null,
          blocked_by: ["1 rerun wave(s) open", "2 zz_kind job(s) due"] } };
      const tp = { ...CARDS.tripplanner, overall: { status: "ok", ...ALL_OK, basis: [] }, note: "TripPlanner, sent in English" };
      const probeDown = { reason: "/health/ready answered 503",
        reasons: [{ code: "endpoint_answered", path: "/health/ready", http_status: 503 }] };
      const booking = { ...CARDS.booking, status: "degraded", overall: { status: "degraded", ...probeDown, basis: ["Health check"] },
        probe: { status: "degraded", ...probeDown },
        ready: { http_status: 503, status: "not_ready", db: "not_configured", schema_version: null } };
      await page.route("**/api/admin/platform/apps/booking", (r) => r.fulfill({ json: booking }));
      await page.route("**/api/admin/platform/apps/cis", (r) => r.fulfill({ json: cis }));
      await page.route("**/api/admin/platform/apps/tripplanner", (r) => r.fulfill({ json: tp }));

      await page.goto("/admin/overview");
      await expect(page.getByTestId("status-app-cis")).toContainText(say.sick, { timeout: 20_000 });
      await expect(page.locator("html")).toHaveAttribute("lang", lang);
      await expect(page.getByTestId("status-app-cis")).toContainText(say.ready);
      await expect(page.getByTestId("status-app-booking")).toContainText(say.row);
      await expect(page.getByTestId("status-app-booking").locator(`[title^="${say.all}"]`)).toHaveCount(1);

      await page.getByTestId("status-app-cis").click();
      await expect(page.getByTestId("platform-app-cis-health")).toContainText(say.worker);
      for (const text of [say.gate, say.due]) await expect(drawer(page)).toContainText(text);
      expect(await drawer(page).innerText()).not.toMatch(say.not);
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/cis-${lang}-${width}.png` });
      await page.goto("/admin/overview?appHealth=tripplanner");
      for (const text of [say.all, say.note, say.cap]) await expect(drawer(page)).toContainText(text, { timeout: 20_000 });
      expect(await drawer(page).innerText()).not.toMatch(say.not);
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/tp-${lang}-${width}.png` });
      await page.goto("/admin/overview?appHealth=booking");
      for (const text of [say.probe, say.db]) await expect(drawer(page)).toContainText(text, { timeout: 20_000 });
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/booking-${lang}-${width}.png` });
      expect(await drawer(page).innerText()).not.toMatch(say.not);
      expect(seen.crashes).toEqual([]);
    });
  }
}

test("the old App health page is one redirect to the status page, and has no menu entry", async ({ page }) => {
  await serve(page);
  const old = await page.request.get("/admin/platform/apps", { maxRedirects: 0 });
  expect(old.status()).toBe(307);
  expect(old.headers().location).toMatch(/[/]admin[/]overview$/);
  await page.goto("/admin/overview");
  await expect(page.getByTestId("status-app-crm")).toBeVisible({ timeout: 20_000 });
  await expect(page.locator('a[href="/admin/platform/apps"]')).toHaveCount(0);
});

test("Reference: a service's app name opens the drawer of that app, and a link per app is listed", async ({ page }) => {
  const seen = await serve(page, async (route, part) => {
    const a = answer(part ?? "now") as { sections: Record<string, unknown> };
    const row = (subject: string, id: string) => ({ kind: "ecs_service", subject, app: id, role: "api", state: "ok",
      running: 1, desired: 1, cells: ["ok"], uptime_pct: 100, budget_left_pct: 100 });
    await route.fulfill({ json: { ...a, sections: { ...a.sections,
      runtimes: ok({ slo_pct: 99.5, rows: [row("zz-booking-api", "booking"), row("zz-shared", "shared")] }) } } });
    return true;
  });
  await page.goto("/admin/overview?tab=reference");
  const services = page.getByTestId("status-services");
  await services.getByRole("button", { name: "Booking", exact: true }).click({ timeout: 20_000 });
  await expect(drawer(page)).toContainText("Invented reason of booking");
  expect(appReads(seen)).toEqual(["platform/apps/booking"]);
  await expect(page).toHaveURL(/[?]tab=reference&appHealth=booking$/);
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("status-drill").locator('a[href*="appHealth="]')).toHaveCount(4);
});

test("a worker is named by number; its id is only what the copy button copies", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await serve(page);
  await page.goto("/admin/overview?appHealth=cis", { waitUntil: "networkidle" });
  const workers = drawer(page).getByTestId("platform-cis-workers");
  await expect(workers).toContainText("Worker 1");
  await expect(workers).toContainText("rev 12 · 2 running");
  expect(await drawer(page).innerHTML()).not.toContain(HOST);
  await workers.getByRole("button", { name: "Copy Worker 1" }).click();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(HOST);
});

test("a link opens the drawer over its tab; closing keeps the rest of the address", async ({ page }) => {
  const seen = await serve(page);
  await page.goto("/admin/overview?range=6h&tab=reference&appHealth=booking");
  await expect(drawer(page)).toContainText("Invented reason of booking", { timeout: 20_000 });
  await expect(page.getByTestId("platform-frontends")).toBeVisible({ timeout: 20_000 });
  expect(appReads(seen)).toEqual(["platform/apps/booking"]);
  await page.keyboard.press("Escape");
  await expect(drawer(page)).toHaveCount(0);
  await expect(page).toHaveURL(/[?]range=6h&tab=reference$/);
});

test("an app the console does not know, and a role that may not read App health, get a plain sentence", async ({ page }) => {
  const seen = await serve(page);
  await page.goto("/admin/overview?appHealth=zz-unknown");
  await expect(page.getByTestId("app-drawer-unknown")).toBeVisible({ timeout: 20_000 });
  expect(appReads(seen)).toEqual([]);

  let asked = 0;
  await page.route("**/api/admin/platform/apps/crm", (r) => { asked += 1; return r.fulfill({ status: 403, json: { detail: "forbidden" } }); });
  await page.goto("/admin/overview?appHealth=crm", { waitUntil: "networkidle" });
  await expect(page.getByTestId("app-drawer-refused")).toContainText("Your role cannot open this", { timeout: 20_000 });
  expect(asked, "a refusal is not asked again").toBe(1);
  expect(seen.paths).not.toContain("platform/apps/crm/jobs");
  expect(seen.crashes).toEqual([]);
});

test("390 px: the drawer covers the screen and nothing in it scrolls sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await serve(page);
  for (const a of APPS) {
    await page.goto(`/admin/overview?appHealth=${a}`);
    await expect(drawer(page).getByTestId(OWN[a])).toBeVisible({ timeout: 20_000 });
    const m = await drawer(page).evaluate((el) => ({ width: el.getBoundingClientRect().width,
      over: Array.from(el.querySelectorAll("*")).filter((x) => x.scrollWidth > x.clientWidth + 1
        && ["auto", "scroll"].includes(getComputedStyle(x).overflowX)).length }));
    expect(m, a).toEqual({ width: 390, over: 0 });
  }
});
