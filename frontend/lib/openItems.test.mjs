// frontend/lib/openItems.test.mjs
// AA-1254 — the CIS Today page's rows (lib/openItems.ts) and the bell helpers (lib/notifications.ts). Checks:
//   1. a queue that fits in its listed items shows its items; a larger one shows as one queue row (never both);
//   2. bands come from the backend, an unknown band falls back to the tile's group;
//   3. the business owner does not see the Engineering rows or the deploy chip (display filter only);
//   4. unread alerts are one Keep an eye on row, never in the total; the kit total equals the counted tiles;
//   5. the bell links only to an admin page the person may open, and never shows a raw event key;
//   6. one platform number: with the status page as source, Today's platform rows add up to the page's own "N things
//      need you" (drills left out) and the backend's narrower platform tile is left off.
// Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";

import { needsTotal } from "../app/_kit/core/needsYouNow.ts";
import { TODAY_API, totalWaiting } from "./myWork.ts";
import {
  bandFor, deployChip, hidesEngineering, platformRows, rowDue, showsItems, STATUS_PAGE, STATUS_REPLACES_TILE,
  todayRows,
} from "./openItems.ts";
import { verdictWithoutDrills } from "./opsStatus.ts";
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

const att = (id, severity, status = "open", since = AT) => ({ id, severity, status, since, app: "cis", title: `T ${id}`,
  detail: "", count: 1, source: "x", links: [] });
const verdict = (attention, open) => ({ status: open ? "attention" : "ok", open, attention, unknown: [], resolved: [],
  chips: { alarms_firing: 0, open_alerts: open, deploy_gate: "open", deploy_gate_blocked_by: [] } });
const PT = { label: "Platform: needs you", open: "Open" };

test("6. platform rows equal the status page's headline count", () => {
  // the page's own headline count (drills hidden by default)
  const headline = (v) => verdictWithoutDrills(v).open;
  const small = verdict([att("health-cis", "sev1"), att("main-red", "sev3"), att("drill-1", "sev2"),
    att("alarm-x", "sev2", "acked")], 3);
  const rows = platformRows(small, PT);
  assert.deepEqual(rows.map((r) => [r.kind, r.band, r.action?.href]),
    [["item", "late", STATUS_PAGE], ["item", "do", STATUS_PAGE]], "open items by name, drills and set-aside out");
  assert.equal(needsTotal(rows).total, headline(small));

  const big = verdict(Array.from({ length: 7 }, (_, i) => att(`check-${i}`, i ? "sev3" : "sev2")), 7);
  const [folded, ...rest] = platformRows(big, PT);
  assert.equal(rest.length, 0);
  assert.equal(folded.kind, "queue");
  assert.equal(folded.band, "due_today");
  assert.equal(folded.href, STATUS_PAGE);
  assert.equal(needsTotal([folded]).total, headline(big));

  assert.deepEqual(platformRows(verdict([], 0), PT), []);
  assert.deepEqual(platformRows(undefined, PT), []);
});

test("6b. with the status page as source the backend platform tile is left off Today", () => {
  const withTile = todayRows(SUMMARY, TEXT);
  assert.ok(withTile.some((r) => r.id === STATUS_REPLACES_TILE || r.id.startsWith(`${STATUS_REPLACES_TILE}:`)));
  const without = todayRows(SUMMARY, TEXT, { statusSource: true });
  assert.ok(!without.some((r) => r.id === STATUS_REPLACES_TILE || r.id.startsWith(`${STATUS_REPLACES_TILE}:`)));
  assert.equal(withTile.length - without.length, 1);
});

test("AA-1406 F3: a watch row never shows a due date, another band keeps it", () => {
  assert.equal(rowDue("watch", AT), null);
  assert.equal(rowDue("decide", AT), AT);
  assert.equal(rowDue("late", undefined), null);
});
