// frontend/lib/todayRoles.test.mjs
// AA-1434 (standard roles, tech lead S314: a role sees only the tiles and tabs it needs, administrators see all) — the
// CIS Today page per role. Checks:
//   1. per built-in role, which tiles Today draws with the seeded tabs (cis.platform.role_tabs default), and that every
//      drawn row links to a page that role can open (lib/rbac.ts canSeePage with its tabs);
//   2. the tabs only narrow: a tab an administrator takes away from a role takes its tiles off that role's Today,
//      an administrator keeps every tile;
//   3. the writer's own queue (the Review Queue rows assigned to her while she may not publish) is drawn first, in its
//      own list, and is not in the main list; for a publisher the same tile stays in the main list;
//   4. the place card review tile is gone (AA-1402 part A);
//   5. the tabs come from the shell's source (app/_kit/useRoleTabs.ts, lib/sessionAccess.ts sessionTabs): the API's
//      answer wins over a null cookie (a view-as session, a role whose tabs changed after sign-in).
// Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { MY_WORK_TILES } from "./myWork.ts";
import { hasOwnQueue, isOwnQueue, nextWatchTile, OWN_QUEUE_TILE, pagePath, todayRows } from "./openItems.ts";
import { canSeePage, capabilitiesOf } from "./rbac.ts";
import { sessionTabs } from "./sessionAccess.ts";

const TEXT = { queueLabel: (k) => `L:${k}`, open: "Open", alerts: "Unread alerts", tourSync: "Sync",
  tourSyncUnproven: "Unproven" };
const AT = "2026-12-20T03:00:00Z";

/** The seeded tabs per role (the migration's default of cis.platform.role_tabs, compiled into shared/settings). */
function seededTabs() {
  const defs = JSON.parse(readFileSync(new URL("../../shared/settings/compiled_defaults.json", import.meta.url), "utf8"));
  const find = (o) => {
    if (Array.isArray(o)) {
      for (const v of o) {
        if (v && v.key === "cis.platform.role_tabs") return v;
        const r = find(v);
        if (r) return r;
      }
    } else if (o && typeof o === "object") {
      if (o["cis.platform.role_tabs"]) return o["cis.platform.role_tabs"];
      for (const v of Object.values(o)) {
        const r = find(v);
        if (r) return r;
      }
    }
    return null;
  };
  const row = find(defs);
  assert.ok(row, "cis.platform.role_tabs is in shared/settings/compiled_defaults.json");
  return row.default_value;
}
const SEED = seededTabs();

/** A summary holding every tile the role's capabilities hold (the backend sends tiles by capability). `group` per key
 *  as the backend would send it for that role (the writer's assigned rows are her "work"). */
function summaryFor(role, groups = {}) {
  const caps = capabilitiesOf(role);
  const tiles = MY_WORK_TILES.filter((t) => caps.includes(t.capability)).map((t) => ({
    key: t.key, capability: t.capability, group: groups[t.key] ?? "approve", counts_toward_total: true,
    filter: {}, available: true, count: 7, oldest_at: AT, band: "do", href: t.path,
  }));
  return { role, generated_at: AT, contract: "open_items.v1", viewer: { is_business_owner: false }, tiles };
}

const canOpenFor = (role, tabs) => (path) => canSeePage(role, path, tabs);
const tabsOf = (role) => (role === "admin" ? null : (SEED[role] ?? null));

// The tiles each built-in role sees on Today with the seeded tabs (admin: every tile).
const EXPECTED = {
  admin: ["settings_to_approve", "compliance_exceptions_to_approve", "erasure_to_approve", "review_assigned_to_me",
    "review_waiting", "content_to_publish", "supply_drafts", "supply_no_description", "aa_content_drafts",
    "compliance_holds", "ops_open_problems", "review_held_by_policy", "sent_for_approval", "tours_without_cover",
    "s1_decided_for_you"],
  content_lead: ["review_assigned_to_me", "review_waiting", "content_to_publish", "supply_drafts",
    "supply_no_description", "aa_content_drafts", "compliance_holds", "review_held_by_policy", "sent_for_approval",
    "tours_without_cover", "s1_decided_for_you"],
  content: ["review_assigned_to_me", "review_waiting", "supply_drafts", "supply_no_description", "aa_content_drafts",
    "review_held_by_policy", "sent_for_approval", "tours_without_cover", "s1_decided_for_you"],
  tenant_qa: ["compliance_holds"],
  customer_success: [],
  support: [],
  finance: [],
  ai_ops: [],
  viewer: [],
};

test("1. per role: the tiles Today draws with the seeded tabs, each opening a page the role can open", () => {
  for (const [role, keys] of Object.entries(EXPECTED)) {
    const canOpen = canOpenFor(role, tabsOf(role));
    const rows = todayRows(summaryFor(role), TEXT, { canOpen });
    assert.deepEqual(rows.map((r) => r.id), keys, role);
    for (const r of rows) assert.ok(canSeePage(role, pagePath(r.href), tabsOf(role)), `${role}: ${r.href} opens`);
  }
});

test("2. the tabs only narrow: a tab taken away takes its tiles off Today; an administrator keeps every tile", () => {
  const narrowed = SEED.content.filter((tab) => tab !== "photos" && tab !== "supply-content");
  const rows = todayRows(summaryFor("content"), TEXT, { canOpen: canOpenFor("content", narrowed) });
  const ids = rows.map((r) => r.id);
  for (const gone of ["tours_without_cover", "supply_drafts", "supply_no_description"]) assert.ok(!ids.includes(gone));
  assert.ok(ids.includes("review_waiting"), "the Review Queue tab is still there");
  // a tab list that names a page the capabilities do not open does not widen anything
  const widened = [...SEED.tenant_qa, "platform/settings"];
  assert.deepEqual(todayRows(summaryFor("tenant_qa"), TEXT, { canOpen: canOpenFor("tenant_qa", widened) })
    .map((r) => r.id), ["compliance_holds"]);
  assert.equal(todayRows(summaryFor("admin"), TEXT, { canOpen: canOpenFor("admin", null) }).length,
    EXPECTED.admin.length);
  // the empty-page pointer never names a hidden queue
  const watchOnly = summaryFor("content", { tours_without_cover: "watch" });
  assert.equal(nextWatchTile(watchOnly, canOpenFor("content", SEED.content))?.key, "tours_without_cover");
  assert.equal(nextWatchTile(watchOnly, canOpenFor("content", narrowed)), undefined);
});

test("3. the writer's own queue first, in its own list, not repeated in the main list", () => {
  const canOpen = canOpenFor("content", SEED.content);
  const writer = summaryFor("content", { [OWN_QUEUE_TILE]: "work", review_waiting: "watch" });
  assert.equal(hasOwnQueue(writer, canOpen), true);
  const own = todayRows(writer, TEXT, { canOpen, part: "own" });
  const rest = todayRows(writer, TEXT, { canOpen, part: "rest" });
  assert.deepEqual(own.map((r) => r.id), [OWN_QUEUE_TILE]);
  assert.ok(!rest.some((r) => r.id === OWN_QUEUE_TILE));
  assert.equal(own.length + rest.length, todayRows(writer, TEXT, { canOpen }).length, "nothing lost, nothing twice");
  // a publisher's assigned rows are approval work (already in the Review Queue tiles): no own list
  const lead = summaryFor("content_lead");
  assert.equal(isOwnQueue(lead.tiles.find((t) => t.key === OWN_QUEUE_TILE)), false);
  assert.equal(hasOwnQueue(lead, canOpenFor("content_lead", SEED.content_lead)), false);
  // her tabs hide the Review Queue: no own list either
  assert.equal(hasOwnQueue(writer, canOpenFor("content", SEED.content.filter((t) => t !== "review"))), false);
});

test("4. the place card review tile is gone (AA-1402 part A)", () => {
  assert.ok(!MY_WORK_TILES.some((t) => t.key === "place_cards_to_review" || t.path === "/admin/places/cards"));
});

test("5. the API's tabs win over a null cookie, and the page reads the shell's source", () => {
  // the owner viewing as the writer: the cookie carries no tabs (null = no narrowing), the API answers the writer's tabs
  const hint = { role: "content", read_only: true, reason: "view_as", tabs: SEED.content.filter((t) => t !== "review") };
  const tabs = sessionTabs(hint, null);
  assert.deepEqual(tabs, hint.tabs);
  const writer = summaryFor("content", { [OWN_QUEUE_TILE]: "work" });
  const rows = todayRows(writer, TEXT, { canOpen: canOpenFor("content", tabs) });
  for (const r of rows) assert.ok(canSeePage("content", pagePath(r.href), tabs), `${r.href} opens under the API tabs`);
  assert.ok(rows.length < todayRows(writer, TEXT, { canOpen: canOpenFor("content", null) }).length,
    "the API tabs narrow what a null cookie would show");
  // Today and usePlatformStatus take the tabs from useRoleTabs, never the cookie-only useAdminIdentity().tabs
  const page = readFileSync(new URL("../app/admin/today/page.tsx", import.meta.url), "utf8");
  assert.match(page, /useRoleTabs\(\)/);
  assert.doesNotMatch(page, /\{[^}]*\btabs\b[^}]*\}\s*=\s*useAdminIdentity\(\)/);
});
