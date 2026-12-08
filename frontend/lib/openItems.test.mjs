// frontend/lib/openItems.test.mjs
// AA-1254 — the CIS Today page's rows (lib/openItems.ts) and the bell helpers (lib/notifications.ts). Checks:
//   1. a queue that fits in its listed items shows its items; a larger one shows as one queue row (never both);
//   2. bands come from the backend, an unknown band falls back to the tile's group;
//   3. the business owner does not see the Engineering rows or the deploy chip (display filter only);
//   4. unread alerts are one Keep an eye on row, never in the total; the kit total equals the counted tiles;
//   5. the bell links only to an admin page the person may open, and never shows a raw event key.
// Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";

import { needsTotal } from "../app/_kit/core/needsYouNow.ts";
import { TODAY_API, totalWaiting } from "./myWork.ts";
import { bandFor, deployChip, hidesEngineering, showsItems, todayRows } from "./openItems.ts";
import { notifLink, notifTitle, notificationsApi } from "./notifications.ts";
import { canSeePage } from "./rbac.ts";

const TEXT = { queueLabel: (k) => `L:${k}`, open: "Open", alerts: "Unread alerts" };
const AT = "2026-12-08T03:00:00Z";

function tile(key, group, extra = {}) {
  return { key, capability: "x", group, counts_toward_total: group !== "watch", filter: {}, available: true, count: 0,
    oldest_at: null, href: `/admin/x/${key}`, ...extra };
}
const item = (id, band = "decide") => ({ id, label: `Item ${id}`, type: "Tour", href: `/admin/review?tour_id=${id}`,
  entered_at: AT, due_at: null, band });

const SUMMARY = {
  role: "admin", generated_at: AT, contract: "open_items.v1", viewer: { is_business_owner: false },
  deploy_hold: { state: "hold", reasons: ["1 rerun wave(s) open"] },
  alerts: { count: 4, oldest_at: AT, href: "/admin/notifications" },
  tiles: [
    tile("review_waiting", "approve", { count: 2, band: "late", items: [item("a", "late"), item("b", "decide")] }),
    tile("supply_drafts", "work", { count: 40, band: "do", due_at: AT, items: [item("c", "late")] }),
    tile("ops_open_problems", "platform", { count: 1, band: "late", items: [] }),
    tile("aa_content_drafts", "work", { count: 0, band: "do", items: [] }),
    tile("place_cards_to_review", "watch", { count: 12, band: "watch" }),
    tile("not_in_this_build", "work", { count: 9 }),
  ],
};

test("API: Today asks for five items per queue", () => {
  assert.equal(TODAY_API, "/api/admin/my-work/summary?items=5");
});

test("1. items when the whole queue is listed, one queue row when it is larger", () => {
  const rows = todayRows(SUMMARY, TEXT);
  const ids = rows.map((r) => r.id);
  assert.deepEqual(ids.filter((i) => i.startsWith("review_waiting")), ["review_waiting:a", "review_waiting:b"]);
  assert.ok(ids.includes("supply_drafts") && !ids.some((i) => i.startsWith("supply_drafts:")), "40 > 1 listed: queue");
  const supply = rows.find((r) => r.id === "supply_drafts");
  assert.equal(supply.kind, "queue");
  assert.equal(supply.count, 40);
  assert.equal(supply.href, "/admin/x/supply_drafts");
  assert.equal(supply.label, "L:supply_drafts");
  assert.ok(!ids.includes("not_in_this_build"), "an unknown key is not drawn");
  const a = rows.find((r) => r.id === "review_waiting:a");
  assert.equal(a.action.href, "/admin/review?tour_id=a");
  assert.equal(a.reason, "L:review_waiting");
  assert.equal(showsItems({ ...SUMMARY.tiles[0], available: false }), false);
  assert.equal(todayRows(undefined, TEXT), undefined, "loading: the kit skeleton");
});

test("2. bands from the backend, the group when the band is unknown", () => {
  assert.equal(bandFor("late", "approve"), "late");
  assert.equal(bandFor("someday", "approve"), "decide");
  assert.equal(bandFor(undefined, "work"), "do");
  assert.equal(bandFor(null, "platform"), "do");
  assert.equal(bandFor(undefined, "watch"), "watch");
  const rows = todayRows(SUMMARY, TEXT);
  assert.equal(rows.find((r) => r.id === "review_waiting:b").band, "decide");
  assert.equal(rows.find((r) => r.id === "place_cards_to_review").band, "watch");
});

test("3. the business owner: no Engineering rows, no deploy chip", () => {
  assert.equal(deployChip(SUMMARY), "hold");
  assert.ok(todayRows(SUMMARY, TEXT).some((r) => r.id === "ops_open_problems"));
  const owner = { ...SUMMARY, viewer: { is_business_owner: true } };
  assert.ok(hidesEngineering(owner));
  assert.equal(deployChip(owner), null);
  assert.ok(!todayRows(owner, TEXT).some((r) => r.id.startsWith("ops_open_problems")));
  assert.equal(deployChip({ ...SUMMARY, deploy_hold: null }), null, "no chip for a caller without ops.read");
  assert.equal(deployChip({ ...SUMMARY, deploy_hold: { state: "weird", reasons: [] } }), "unknown");
});

test("4. alerts are a watch row outside the total; the kit total equals the counted tiles", () => {
  const rows = todayRows(SUMMARY, TEXT);
  const alerts = rows.find((r) => r.id === "alerts_unread");
  assert.deepEqual([alerts.band, alerts.count, alerts.countsTowardTotal, alerts.href],
    ["watch", 4, false, "/admin/notifications"]);
  const known = SUMMARY.tiles.filter((x) => x.key !== "not_in_this_build");
  assert.equal(needsTotal(rows).total, totalWaiting(known));   // 2 + 40 + 1 + 0 (watch out)
});

test("5. bell rows: readable title, link only to a page the person may open", () => {
  assert.equal(notifTitle({ title: "AI spending passed a budget line", event_type: "spend_budget_alert" }),
    "AI spending passed a budget line");
  assert.equal(notifTitle({ title: "spend_budget_alert", event_type: "spend_budget_alert" }), "Spend budget alert");
  assert.equal(notifTitle({ title: "", event_type: "platform.jev_credit.low" }), "Platform jev credit low");
  const can = (role) => (p) => canSeePage(role, p);
  assert.equal(notifLink({ href: "/admin/spend" }, can("admin")), "/admin/spend");
  assert.equal(notifLink({ href: "/admin/spend" }, can("content")), null, "no dead link for a role that may not open it");
  assert.equal(notifLink({ href: "https://evil.example/x" }, can("admin")), null);
  assert.equal(notifLink({ href: "//evil.example/admin/x" }, can("admin")), null);
  assert.equal(notifLink({ href: null }, can("admin")), null);
  assert.ok(canSeePage("viewer", "/admin/notifications"), "every staff role may open View all");
  assert.equal(notificationsApi({ limit: 50, offset: 100, unreadOnly: true }),
    "/api/admin/notifications?unread_only=true&limit=50&offset=100");
});
