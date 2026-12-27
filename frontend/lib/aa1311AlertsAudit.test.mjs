// AA-1311: the pure rules of the Alerts on-call view (lib/alertsCatalogue.ts) and of the Audit log's events
// (lib/auditEvents.ts, lib/platform.ts auditQuery).
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  QUICK, appOptions, firingRows, firingSince, matchesRow, meaning, nextStep, quickChange, quickCount, quickOf, receiversOf,
} from "./alertsCatalogue.ts";
import { AREAS, REQUEST_ACTIONS, eventLabel, objectHref, objectKind } from "./auditEvents.ts";
import { EMPTY_AUDIT_FILTERS, auditQuery } from "./platform.ts";

const row = (over) => ({
  id: "x", name: "aa-test-api-down", app: "cis", app_label: "CIS", component: "api", type: "metric",
  source: "cloudwatch", severity: "ticket", mutable: true, condition: "HealthyHostCount < 1", threshold: "1",
  threshold_source: "Terraform", editable_via: "terraform", edit_href: null, channel: ["alerts topic (ALARM + OK)"],
  runbook: null, owner_role: "tech lead", state: "OK", state_since: null, last_alert_at: null, account_id: null,
  freshness: null, coverage_gap: null, description: null, ...over,
});

test("what fires now: page severity first, then the newest; quiet rows are not in it", () => {
  const rows = [
    row({ name: "quiet" }),
    row({ name: "old-ticket", state: "ALARM", state_since: "2026-12-01T00:00:00Z" }),
    row({ name: "new-ticket", state: "ALARM", last_alert_at: "2026-12-05T00:00:00Z" }),
    row({ name: "untagged", state: "ALARM", severity: null, state_since: "2026-12-09T00:00:00Z" }),
    row({ name: "paged", state: "ALARM", severity: "page", state_since: "2026-11-01T00:00:00Z" }),
  ];
  assert.deepEqual(firingRows(rows).map((r) => r.name), ["paged", "new-ticket", "old-ticket", "untagged"]);
  assert.deepEqual(firingSince(rows[2]), { at: "2026-12-05T00:00:00Z", exact: false });
});

test("the meaning is one sentence and the next step the rest", () => {
  const alarm = row({ description: "The API has no healthy task (e.g. after 5.2 s). Check the last deploy." });
  assert.equal(meaning(alarm), "The API has no healthy task (e.g. after 5.2 s).");
  assert.equal(nextStep(alarm), "Check the last deploy.");
  const check = row({ type: "in_app_check", condition: "Job queue starved", description: "Check the Jobs page." });
  assert.equal(meaning(check), "Job queue starved");
  assert.equal(nextStep(check), "Check the Jobs page.");
  assert.equal(meaning(row({})), "HealthyHostCount < 1");
  assert.equal(nextStep(row({ description: "One sentence only." })), null);
});

test("a chip's count is the number of rows it leaves; the standing in-app note is no gap", () => {
  const rows = [row({ state: "ALARM", severity: "page" }), row({ severity: null, coverage_gap: "no tag" }),
    row({ source: "cis", type: "in_app_check", coverage_gap: "Runs in the API process" })];
  assert.deepEqual(QUICK.map((k) => quickCount(rows, k)), [3, 1, 1, 1, 1]);
  for (const k of QUICK) {
    const c = quickChange(k);
    const f = { q: "", app: "", type: "", edit: "", state: c.state ?? "", severity: c.severity ?? "", gaps: c.gaps ?? "" };
    assert.equal(quickOf(f), k);
    assert.equal(rows.filter((r) => matchesRow(r, f)).length, quickCount(rows, k));
  }
  assert.equal(quickOf({ state: "firing", severity: "page", gaps: "" }), null);
  assert.deepEqual(appOptions(rows), [{ value: "cis", label: "CIS (3)" }]);
});

test("who gets it: confirmed addresses of the row's topics, and no guess about another app's mail", () => {
  const page = {
    bootstrap: { email: "fixed@example.com", state: "confirmed" }, ops_fallback_email: "fallback@example.com",
    recipients: [{ email: "all@example.com", status: "confirmed", topic: "alerts" },
      { email: "wait@example.com", status: "pending", topic: "alerts" },
      { email: "phone@example.com", status: "confirmed", topic: "page" }],
  };
  assert.deepEqual(receiversOf(row({}), page), ["all@example.com", "fixed@example.com"]);
  assert.deepEqual(receiversOf(row({ channel: ["alerts topic", "page topic"] }), page),
    ["all@example.com", "phone@example.com", "fixed@example.com"]);
  assert.deepEqual(receiversOf(row({ channel: ["page topic"] }), { ...page, recipients: [] }), []);
  assert.deepEqual(receiversOf(row({ source: "cis", channel: ["admin bell", "alerts topic e-mail (once)"] }), page),
    ["all@example.com", "fallback@example.com"]);
  // The live set-up: the fallback address is the fixed one, so the API sends null for it. SNS state does not matter.
  const same = { bootstrap: { email: "fixed@example.com", state: null }, ops_fallback_email: null,
    ops_fallback_is_bootstrap: true, recipients: [] };
  assert.deepEqual(receiversOf(row({ source: "cis", channel: ["admin bell", "alerts topic e-mail (once)"] }), same),
    ["fixed@example.com"]);
  assert.equal(receiversOf(row({ source: "booking", channel: ["alerts topic e-mail"] }), page), null);
  assert.equal(receiversOf(row({ channel: ["SNS topic other"] }), page), null);
  assert.equal(receiversOf(row({}), undefined), null);
  const unread = { ...page, recipients: [], bootstrap: { email: "fixed@example.com", state: null } };
  assert.equal(receiversOf(row({}), unread), null, "an unread subscription state is not 'nobody'");
});

test("audit query: changes and staff rows by default; the URL's values are checked", () => {
  assert.equal(auditQuery(EMPTY_AUDIT_FILTERS, null, 50), "view=changes&scope=staff&limit=50");
  const q = new URLSearchParams(auditQuery(
    { view: "all", scope: "all", q: " mai ", action: "tenant.", since: "2026-12-01", until: "2026-12-31" }, "c1", 25));
  assert.deepEqual(Object.fromEntries(q), { view: "all", scope: "all", limit: "25", q: "mai", action: "tenant.",
    since: "2026-12-01T00:00:00Z", until: "2027-01-01T00:00:00Z", cursor: "c1" });
  const bad = auditQuery({ ...EMPTY_AUDIT_FILTERS, view: "x", scope: "x", since: "2026-02-31", until: "soon" }, null, 50);
  assert.equal(bad, "view=changes&scope=staff&limit=50");
});

test("events read in words in both languages; an unknown key has none and never throws", () => {
  assert.equal(eventLabel("settings.value_approved"), "Setting change approved");
  assert.equal(eventLabel("settings.value_approved", "vi"), "Đã duyệt đổi cài đặt");
  for (const k of ["brand.new_event", "constructor", "", null]) assert.equal(eventLabel(k), null);
  for (const k of REQUEST_ACTIONS) assert.ok(eventLabel(k));
  assert.equal(new Set(AREAS.map((a) => a.value)).size, AREAS.length);
});

test("an object links to its admin page only when it has one", () => {
  const href = (resource_type, resource_id) => objectHref({ resource_type, resource_id });
  assert.equal(href("tenant", "t-1"), "/admin/tenants/t-1");
  assert.equal(href("raw_tour", "a/b"), "/admin/tours/a%2Fb");
  assert.equal(href("setting", "cis.ops.alert_recipients_max@t-1"),
    "/admin/platform/settings?app=cis&key=cis.ops.alert_recipients_max");
  assert.equal(href("review_queue", "00000000-0000-4000-8000-000000000001"),
    "/admin/review/00000000-0000-4000-8000-000000000001");
  assert.equal(href("review_queue", "batch:12"), null);
  assert.equal(href("constructor", "x"), null);
  assert.equal(href("tenant", null), null);
  assert.equal(objectKind("tenant_tour_version"), "tenant tour version");
});
