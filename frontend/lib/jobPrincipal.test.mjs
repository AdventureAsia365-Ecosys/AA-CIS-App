// AA-1200 (Q9) — the Jobs "By" column never shows an internal issue number, for old or new rows.
import { test } from "node:test";
import assert from "node:assert/strict";
import { LEGACY_SCHEDULERS, principalLabel, shortActor } from "./jobPrincipal.ts";

const ISSUE = /(?<![A-Za-z0-9])(?:aa|crm|kan|pr|con)-?\d/i;

test("a new scheduler principal reads as its job kind", () => {
  assert.equal(principalLabel("scheduler:ops-status-sample"), "Scheduler · ops status sample");
  assert.equal(principalLabel("scheduler:recompute_sweep"), "Scheduler · recompute sweep");
  assert.equal(principalLabel("scheduler:ops-status-sample", { scheduler: "Lịch tự động" }), "Lịch tự động · ops status sample");
});

test("old issue-numbered principals map to their job kind", () => {
  assert.equal(principalLabel("scheduler:aa-1140"), "Scheduler · ops status sample");
  assert.equal(principalLabel("scheduler:AA-917"), "Scheduler · writing signal fact filter");
  assert.equal(principalLabel("scheduler:aa-1024-d2"), "Scheduler · llm model lifecycle");
});

test("an old value shared by several kinds reads 'several jobs' without the row's kind", () => {
  assert.equal(principalLabel("scheduler:aa-1093"), "Scheduler · several jobs");
  assert.equal(principalLabel("scheduler:aa-1003", { scheduler: "Lịch tự động", several: "nhiều việc" }),
    "Lịch tự động · nhiều việc");
});

test("the row's own kind wins for an old value shared by several kinds", () => {
  assert.equal(principalLabel("scheduler:aa-1093", { kind: "tenant_erasure_saga" }), "Scheduler · tenant erasure saga");
  assert.equal(principalLabel("scheduler:aa-1003", { kind: "report_email" }), "Scheduler · report email");
});

test("an unknown issue-numbered principal shows no number", () => {
  assert.equal(principalLabel("scheduler:aa-9999"), "Scheduler");
  assert.equal(principalLabel("scheduler:aa1073-departures"), "Scheduler");
});

test("no label ever carries an issue number", () => {
  for (const old of Object.keys(LEGACY_SCHEDULERS)) {
    assert.doesNotMatch(principalLabel(`scheduler:aa-${old}`), ISSUE, old);
    assert.doesNotMatch(principalLabel(`scheduler:aa-${old}`, { scheduler: "Lịch tự động" }), ISSUE, old);
  }
});

test("other principals pass through", () => {
  assert.equal(principalLabel("admin:1a2b3c4d"), "admin:1a2b3c4d");
  assert.equal(principalLabel("tenant:abc"), "tenant:abc");
  assert.equal(principalLabel(null), "—");
});

test("a staff id is cut for a table cell; anything else stays whole", () => {
  assert.equal(shortActor("admin:7c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f"), "admin:7c1d2e3f…");
  assert.equal(shortActor("admin"), "admin");
  assert.equal(shortActor("Scheduler · tenant erasure saga"), "Scheduler · tenant erasure saga");
  assert.equal(shortActor(null), "—");
});
