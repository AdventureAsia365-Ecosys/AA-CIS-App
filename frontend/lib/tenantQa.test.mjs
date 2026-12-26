// AA-1309: the filters of the Tenant content QA pages as API queries, the saved views, the gate table, the checks.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  SAVED_VIEWS, countChecks, escalationHref, failRate, groupByGate, pageIndexOf, piecesQuery, reviewLogQueries,
  savedViewOf, slateQuery, statsQuery, windowStart,
} from "./tenantQa.ts";

const url = (query) => { const p = new URLSearchParams(query); return (k) => p.get(k) ?? ""; };

test("the pieces list asks for one page with every filter of the URL", () => {
  assert.equal(piecesQuery(url("")).toString(), "limit=50&offset=0&sort=created_at&sort_dir=desc");
  const q = piecesQuery(url("tenant=t1&channel=blog&from=2026-12-01&to=2026-12-02&status=held&gate=F2&q=a+b&label=as_is"
    + "&published=no&page=3&sort=status&dir=asc"));
  assert.deepEqual(Object.fromEntries(q), {
    tenant_id: "t1", channel: "blog", date_from: "2026-12-01", date_to: "2026-12-02", status: "held", gate: "F2",
    q: "a b", label: "as_is", published: "no", limit: "50", offset: "100", sort: "status", sort_dir: "asc" });
  assert.equal(pageIndexOf(url("page=-4")), 0);
  assert.equal(pageIndexOf(url("page=x")), 0);
});

test("each saved view recognises its own filters and keeps the reader's others", () => {
  for (const v of SAVED_VIEWS) {
    const p = new URLSearchParams({ tenant: "t1", gate: "F2" });
    for (const [k, value] of Object.entries(v.filters)) if (value) p.set(k, value);
    assert.equal(savedViewOf((k) => p.get(k) ?? ""), v.key);
  }
  assert.equal(savedViewOf(url("status=held&published=yes")), null);
});

test("gates: one row per gate, channels in their usual order, the most failures first", () => {
  const c = (gate, channel, runs, failed, blocking_failed = 0) => ({ gate, channel, runs, failed, blocking_failed });
  const { groups, channels } = groupByGate([c("A", "email", 10, 1), c("B", "zine", 4, 3, 2), c("A", "blog", 10, 1)]);
  assert.deepEqual(channels, ["blog", "email", "zine"]);
  assert.deepEqual(groups.map((g) => [g.gate, g.runs, g.failed, g.blocking_failed]), [["B", 4, 3, 2], ["A", 20, 2, 0]]);
  assert.equal(failRate(groups[0]), 0.75);
  assert.equal(failRate(undefined), 0);
  assert.equal(windowStart(30, new Date("2026-12-26T10:00:00Z")), "2026-11-26");
  assert.equal(statsQuery(url("tenant=t1&channel=blog")).toString(), "tenant_id=t1");
});

test("review log: one bar for every read; the escalations have no channel", () => {
  const q = reviewLogQueries(url("tenant=t1&channel=blog&from=2026-12-01"));
  assert.equal(q.escalations, "tenant_id=t1&date_from=2026-12-01&limit=200");
  assert.equal(q.statistics, "tenant_id=t1&channel=blog&date_from=2026-12-01");
  assert.equal(escalationHref("a/b"), "/admin/tenant-qa/quality?tab=versions&version=a%2Fb");
  assert.deepEqual(countChecks([{ check_id: "x" }, { check_id: "y" }, { check_id: "y" }]), [["y", 2], ["x", 1]]);
});

test("slate: starts on what the tenant acted on, `all` drops the state", () => {
  assert.equal(slateQuery(url("tenant=t1")).get("state"), "picked,used");
  assert.equal(slateQuery(url("tenant=t1&state=cut")).get("state"), "cut");
  assert.equal(slateQuery(url("tenant=t1&state=all")).get("state"), null);
  assert.equal(slateQuery(url("tenant=t1&page=2&seed=mismatch")).toString(),
    "tenant_id=t1&seed_fit=mismatch&limit=50&offset=50&state=picked%2Cused");
});
