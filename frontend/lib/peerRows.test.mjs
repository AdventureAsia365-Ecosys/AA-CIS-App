// lib/peerRows.test.mjs — AA-1390: what the CIS Today and the sidebar's Apps list show from GET /admin/today/peers.
// Run: node --test --experimental-strip-types lib/peerRows.test.mjs (CI runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { needsTotal } from "../app/_kit/core/needsYouNow.ts";
import {
  BOOKING_QUEUES, TODAY_PEERS_API, bookingRows, bookingSource, bookingStatus, bookingTotal,
} from "./peerRows.ts";

const text = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");
const REGISTRY = JSON.parse(text("../../docs/contracts/rules/workqueue.registry.v1.json"));
const AT = "2026-12-08T01:12:00Z";
const queue = (key, counted, extra = {}) => ({
  key, band: REGISTRY.apps.booking.queues[key]?.band ?? "do", counted, late: null, due_today: null,
  available: counted !== null, ...extra,
});
const read = (state, queues = [], extra = {}) => ({
  data: { peers: [
    { app: "booking", state, checked_at: ["ok", "partial", "stale"].includes(state) ? AT : null, age_s: 5, queues, ...extra },
    { app: "partner", state: "none", checked_at: null, age_s: null, queues: [] },
  ] },
  isError: false,
  isFetching: false,
});
const LOADING = { data: undefined, isError: false, isFetching: true };
const FAILED = { data: undefined, isError: true, isFetching: false };
const WORDS = { label: (key) => `Booking: ${key}`, blocked: (s) => `blocked ${s}`, open: "Open" };
const retry = () => undefined;
const summary = (r) => needsTotal(bookingRows(r, WORDS), bookingSource(r, retry));

test("the Booking queues equal the registry, in its order", () => {
  const expected = Object.entries(REGISTRY.apps.booking.queues).map(([key, q]) => {
    const query = new URLSearchParams(q.query).toString();
    return [key, { path: q.path + (query ? `?${query}` : ""), countsTowardTotal: q.counts_toward_total }];
  });
  assert.deepEqual(Object.entries(BOOKING_QUEUES), expected);
});

test("the CRM has no queue yet: when its keys arrive, the CRM becomes a source here too", () => {
  assert.deepEqual(REGISTRY.apps.partner.queues, {});
});

test("every queue has the registry's English name and a Vietnamese one", () => {
  const messages = text("../app/admin/today/peers.messages.ts");
  for (const [key, q] of Object.entries(REGISTRY.apps.booking.queues)) {
    const names = [...messages.matchAll(new RegExp(`^    ${key}: "(.+)",$`, "gm"))].map((m) => m[1]);
    assert.equal(names.length, 2, key);
    assert.equal(names[0], q.label, key);
    assert.notEqual(names[1], q.label, key);
  }
});

test("each answer becomes one state; only none and disabled are silent", () => {
  const states = {
    ok: "fresh", partial: "fresh", stale: "old", unavailable: "failed", rate_limited: "failed", none: "hidden",
    disabled: "hidden", link_required: "blocked", mfa_required: "blocked", view_as: "blocked", something_new: "failed",
  };
  for (const [state, status] of Object.entries(states)) {
    const r = read(state);
    assert.equal(bookingStatus(r), status, state);
    assert.equal(bookingSource(r, retry).length, status === "hidden" ? 0 : 1, state);
    if (status !== "hidden" && status !== "fresh") {
      assert.equal(summary(r).allClear, false, state);
      assert.equal(bookingTotal(r), null, state);
    }
  }
  assert.equal(bookingStatus(read("rate_limited", [], { checked_at: AT })), "old");
  assert.equal(bookingStatus({ ...LOADING, data: { peers: [] } }), "failed");
});

test("loading and a failed read are never an all clear and never a number", () => {
  assert.equal(bookingSource(LOADING, retry)[0].state, "loading");
  assert.equal(bookingSource(FAILED, retry)[0].state, "error");
  assert.equal(bookingSource({ ...FAILED, isFetching: true }, retry)[0].state, "loading"); // the Retry is out
  for (const r of [LOADING, FAILED]) assert.equal(summary(r).allClear, false);
  assert.equal(bookingTotal(FAILED), null);
});

test("rows: registry order, waiting only, no number is not 0, an unknown key is dropped", () => {
  const r = read("partial", [
    queue("contracts_ending_soon", 7), queue("supplier_bills_to_approve", 3), queue("stop_sales_to_review", 0),
    queue("supplier_bills_to_pay", null), queue("trip_checks_overdue", 2), queue("brand_new_key", 9),
  ]);
  const rows = bookingRows(r, WORDS);
  assert.deepEqual(rows.map((x) => [x.id, x.count, x.available, x.band]), [
    ["booking:trip_checks_overdue", 2, true, "late"],
    ["booking:contracts_ending_soon", 7, true, "watch"],
    ["booking:supplier_bills_to_approve", 3, true, "decide"],
    ["booking:supplier_bills_to_pay", null, false, "decide"],
  ]);
  assert.equal(rows[2].href, "https://booking.lumiguides.it.com/billing?bill_status=received&approvable=me");
  assert.equal(rows[2].label, "Booking: supplier_bills_to_approve");
  assert.equal(needsTotal(rows).total, 5); // watch never counts
  assert.equal(bookingTotal(r), null); // one queue has no number
});

test("every queue opens a page of Booking admin", () => {
  const all = Object.keys(BOOKING_QUEUES).map((key) => queue(key, 1));
  const rows = bookingRows(read("ok", all), WORDS);
  assert.equal(rows.length, all.length);
  for (const row of rows) assert.equal(new URL(row.href).origin, "https://booking.lumiguides.it.com");
});

test("available false wins over a number that came with it", () => {
  const r = read("partial", [queue("my_open_cases", 4, { available: false }), queue("b2b_on_request", 0, { available: false })]);
  assert.deepEqual(bookingRows(r, WORDS).map((x) => x.count), [null, null]);
});

test("a fresh answer with nothing waiting is an all clear; the last counts after a failure are not", () => {
  const fresh = read("ok", [queue("my_open_cases", 0)]);
  assert.equal(summary(fresh).allClear, true);
  assert.equal(bookingTotal(fresh), 0);
  const old = read("stale", [queue("my_open_cases", 0)]);
  assert.equal(summary(old).allClear, false);
  assert.equal(bookingSource(old, retry)[0].checkedAt, AT);
  assert.equal(bookingTotal(old), null);
  assert.equal(bookingStatus({ ...fresh, isError: true }), "old"); // CIS's own refresh failed
});

test("a state that stops the count is one row without a number", () => {
  for (const state of ["link_required", "mfa_required", "view_as"]) {
    const [row, ...rest] = bookingRows(read(state), WORDS);
    assert.equal(rest.length, 0);
    assert.deepEqual([row.label, row.available, row.count, row.href],
      [`blocked ${state}`, false, null, "https://booking.lumiguides.it.com/today"]);
  }
});

test("the sidebar's number: the total of Today's rows; nothing before Today asked or without access", () => {
  const r = read("ok", [queue("supplier_bills_to_approve", 3), queue("trip_checks_overdue", 2), queue("contracts_ending_soon", 7)]);
  assert.equal(bookingTotal(r), 5);
  assert.equal(bookingTotal(r), summary(r).total);
  assert.equal(bookingTotal({ data: undefined, isError: false, isFetching: false }), undefined);
  assert.equal(bookingTotal(read("none")), undefined);
  assert.equal(bookingTotal(read("disabled")), undefined);
});

test("only Today asks: the sidebar, on every page, reads the answer that is there", () => {
  assert.equal(TODAY_PEERS_API, "/api/admin/today/peers");
  assert.match(text("../app/_kit/SidebarApps.tsx"), /useTodayPeers\(false\)/);
  assert.match(text("../app/admin/today/page.tsx"), /useTodayPeers\(!!data\)/);
  assert.match(text("../app/_kit/useTodayPeers.ts"), /enabled: ask,/);
  assert.doesNotMatch(text("../app/_kit/useTodayPeers.ts"), /refetchInterval/);
});
