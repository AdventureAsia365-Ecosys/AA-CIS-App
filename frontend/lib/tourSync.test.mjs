// AA-1428 — the rules of the Tour sync section (lib/tourSync.ts) and of Today's row.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  TOUR_SYNC_ANCHOR, countKinds, exampleHref, exampleLabel, rowKind, say, verdictOf, visibleRows,
} from "./tourSync.ts";
import { todayRows } from "./openItems.ts";

const check = (id, severity, state, n = 0) => ({
  id, severity, state, n, dataset: "atoms", en: `${id}.`, vi: `${id} vi.`, example_kind: "tour", examples: [],
  repair: { kind: "job", how: "j", en: "Do.", vi: "Làm." },
});
const CHECKS = [
  check("a_fine", "must_be_zero", "ok"), check("b_list", "information", "differs", 9),
  check("c_skipped", "must_be_zero", "skipped"), check("d_wrong", "must_be_zero", "differs", 2),
  check("e_info_error", "information", "error"), check("f_wrong", "must_be_zero", "differs", 1),
  check("g_never", "must_be_zero", "not_run"),
];

test("what is wrong comes first, then what is not proven, then the lists", () => {
  assert.deepEqual(visibleRows(CHECKS, false).map((c) => c.id), ["d_wrong", "f_wrong", "c_skipped", "g_never", "b_list"]);
  assert.equal(visibleRows(CHECKS, true).length, CHECKS.length);
  assert.deepEqual(visibleRows(CHECKS, true).slice(-2).map((c) => c.id), ["a_fine", "e_info_error"]);
  assert.deepEqual(countKinds(CHECKS), { wrong: 2, unproven: 2, list: 1, fine: 2 });
  assert.equal(rowKind({ severity: "information", state: "skipped" }), "fine");
});

test("an unknown answer never reads as passed", () => {
  assert.equal(verdictOf(null), "never");
  assert.equal(verdictOf({ status: "passed" }), "passed");
  assert.equal(verdictOf({ status: "failed" }), "failed");
  assert.equal(verdictOf({ status: "something new" }), "not_ready");
});

test("a tour example opens the tour, another id is text", () => {
  assert.equal(exampleHref("tour", "t 1"), "/admin/master-content?tour=t%201");
  assert.equal(exampleHref("photo", "p1"), null);
  assert.equal(exampleLabel({ id: "0123456789", name: " Velmora Walk " }), "Velmora Walk");
  assert.equal(exampleLabel({ id: "0123456789", name: null }), "01234567");
  assert.equal(say(CHECKS[0], "vi"), "a_fine vi.");
  assert.equal(say(CHECKS[0], "en"), "a_fine.");
});

const TEXT = { queueLabel: (k) => k, open: "Open", alerts: "alerts", tourSync: "Tours out of step",
  tourSyncUnproven: "Not checked for too long" };
const SUMMARY = { role: "admin", tiles: [], generated_at: "2026-12-17T00:00:00Z", viewer: { is_business_owner: false } };

test("Today shows the failing checks as one counted Do row that opens the section", () => {
  const rows = todayRows({ ...SUMMARY, tour_sync: { count: 3, oldest_at: "2026-12-16T20:00:00Z",
    href: `/admin/data-coverage#${TOUR_SYNC_ANCHOR}` } }, TEXT);
  assert.equal(rows.length, 1);
  assert.deepEqual([rows[0].band, rows[0].count, rows[0].countsTowardTotal, rows[0].href, rows[0].label],
    ["do", 3, true, "/admin/data-coverage#tour-sync", "Tours out of step"]);
});

test("Today says when no check has proved anything for too long; a failing check comes first", () => {
  const since = "2026-12-14T02:00:00Z", href = `/admin/data-coverage#${TOUR_SYNC_ANCHOR}`;
  const row = (tour_sync) => todayRows({ ...SUMMARY, tour_sync: { href, ...tour_sync } }, TEXT).map(
    (r) => [r.label, r.count, r.oldestAt, r.countsTowardTotal]);
  assert.deepEqual(row({ count: 0, unproven_since: since }), [["Not checked for too long", 1, since, true]]);
  assert.deepEqual(row({ count: 2, oldest_at: "2026-12-13T02:00:00Z", unproven_since: since }),
    [["Tours out of step", 2, "2026-12-13T02:00:00Z", true]]);
  assert.deepEqual(row({ count: 0, unproven_since: null }), []);
});

test("no row when nothing fails, for the business owner, or for an answer of an older API", () => {
  for (const s of [SUMMARY, { ...SUMMARY, tour_sync: null }, { ...SUMMARY, tour_sync: { count: 0, href: "/x" } },
    { ...SUMMARY, viewer: { is_business_owner: true }, tour_sync: { count: 3, href: "/admin/data-coverage" } }]) {
    assert.deepEqual(todayRows(s, TEXT), []);
  }
});

test("the section is on the page under the anchor Today opens", () => {
  const page = readFileSync(new URL("../app/admin/data-coverage/page.tsx", import.meta.url), "utf8");
  const section = readFileSync(new URL("../app/admin/data-coverage/TourSync.tsx", import.meta.url), "utf8");
  assert.match(page, /<TourSync \/>/);
  assert.match(section, /id=\{TOUR_SYNC_ANCHOR\}/);
});
