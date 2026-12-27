// frontend/lib/jobDiagnosis.test.mjs — AA-1311: why a job did not simply succeed, the one next step, and when Retry is
// offered. Invented jobs; the error texts have the shapes shared/jobs/worker.py and queue.py write. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { canRetry, diagnoseJob, errorCause, retryBlocked, runnerHold, stepHref } from "./jobDiagnosis.ts";

const NOW = Date.parse("2026-12-20T05:00:00Z");
const ago = (s) => new Date(NOW - s * 1000).toISOString();
const job = (over = {}) => ({ kind: "example_kind", status: "failed", error: null, progress: null, non_retryable: false, ...over });
const tell = (over, ctx = {}) => {
  const d = diagnoseJob(job(over), { now: NOW, workerAlive: true, ...ctx });
  return d && [d.state, d.cause, d.next].join(" ");
};

test("a cause is named only when the class, the code or the runner's own words say it", () => {
  for (const [error, cause] of [
    ["TimeoutError: ", "timeout"], ["ReadTimeout: example", "timeout"], ["ConnectError: example", "connection"],
    ["RateLimitError: example", "busy"], ["ConnectionResetError: example", "connection"],
    ["ClientError: An error occurred (ThrottlingException) when calling the Example operation", "busy"],
    ["ClientError: An error occurred (ValidationError) when calling the Example operation", "unknown"],
    ["llm_access_denied: every example model refused", "llmRefused"],
    ["llm_access_denied: stage 'example_stage' is switched off", "stageOff"],
    ["t9_piece_failed: TimeoutError: example", "pieceFailed"],
    ["lease expired (worker stopped); no attempts left", "workerLost"],
    ["stopped mid-run 3 times (the worker process keeps stopping while this job runs)", "restarts"],
    ["rescheduled 600 times without finishing", "waitedOut"],
    ["ValueError: the example timeout and connection words are only in the message", "unknown"],
    ["KeyError: 'example'", "unknown"], ["", "noError"], [null, "noError"],
  ]) assert.equal(errorCause(error), cause, String(error));
});

test("a failed job: the cause and one next step", () => {
  assert.equal(tell({ error: "TimeoutError: " }), "failed timeout retryOnce");
  assert.equal(tell({ error: "KeyError: 'example'" }), "failed unknown readError");
  assert.equal(tell({}), "failed noError readError");
  assert.equal(tell({ error: "NonRetryable: payload needs example_id", non_retryable: true }), "failed refused newRun");
  assert.equal(tell({ error: "slug_taken: example", non_retryable: true }), "failed refused newRun");
  assert.equal(tell({ error: "t9_piece_failed: example", non_retryable: true }), "failed pieceFailed rewritePiece");
  assert.equal(tell({ error: "lease expired (worker stopped); no attempts left" }), "failed workerLost checkWorkers");
});

test("Retry: every unsuccessful end but a NonRetryable failure", () => {
  for (const status of ["failed", "stopped_budget", "cancelled"]) assert.equal(canRetry(job({ status })), true, status);
  for (const status of ["queued", "running", "succeeded"]) assert.equal(canRetry(job({ status })), false, status);
  assert.equal(canRetry(job({ non_retryable: true })), false);
  assert.equal(retryBlocked(job({ non_retryable: true })), true);
  assert.equal(canRetry({ status: "failed" }), true);   // an API without the field
});

test("a held job: a cap, a tenant budget, any other limit, or a wave the runner holds back", () => {
  const held = (error, kind = "example_kind") => tell({ status: "stopped_budget", error, kind });
  assert.equal(held("recompute_jev_cap: example", "recompute"), "held jevCap release");
  assert.equal(held("tenant_ai_budget_approval: example"), "held tenantBudget approveTenant");
  assert.equal(held("example daily budget reached"), "held budget raiseBudget");
  const wave = { status: "queued", progress: { wave_db_hold: "Example cap reached." } };
  assert.equal(tell(wave), "held waveHold waitHold");
  assert.equal(runnerHold(job(wave)), "Example cap reached.");
  assert.equal(runnerHold(job({ ...wave, status: "running" })), null);
});

test("a queued job: waiting its turn needs no words, a failed attempt or a restart does", () => {
  assert.equal(tell({ status: "queued" }), null);
  assert.equal(tell({ status: "queued", error: "ReadTimeout: example" }), "retrying timeout waitQueued");
  assert.equal(tell({ status: "queued", progress: { last_released_at: ago(20), attempt_started_at: ago(90) } }),
    "retrying restarts waitQueued");
  // released once, picked up again and put back to wait for a provider: an ordinary wait
  assert.equal(tell({ status: "queued", progress: { last_released_at: ago(90), attempt_started_at: ago(20) } }), null);
  assert.equal(tell({ status: "queued" }, { workerAlive: false }), "stuck noWorker startWorker");
  assert.equal(tell({ status: "queued" }, { workerAlive: null }), null);   // unknown is not "no worker"
});

test("a running job: a lost lease and a slow run are stuck; the slow clock starts at this attempt", () => {
  const run = (over = {}, ctx = {}) => tell({ status: "running", locked_until: ago(-60), started_at: ago(30), ...over },
    { expectedSeconds: 100, ...ctx });
  assert.equal(run(), null);
  assert.equal(run({ locked_until: ago(5) }), "stuck leaseOver waitReaper");
  assert.equal(run({ started_at: ago(500) }), "stuck slow watch");
  assert.equal(run({ started_at: ago(500), progress: { attempt_started_at: ago(30) } }), null);
  assert.equal(run({ started_at: ago(500), cancel_requested: true }), null);
  assert.equal(run({ started_at: ago(500) }, { expectedSeconds: undefined }), null);
  assert.equal(run({ error: "ConnectError: example" }), "retrying connection waitRunning");
});

test("a job that succeeded or was cancelled has nothing to explain", () => {
  assert.equal(tell({ status: "succeeded" }), null);
  assert.equal(tell({ status: "cancelled", error: "cancelled by admin" }), null);
});

test("a next step links to the page where it is done", () => {
  assert.equal(stepHref("llmAccounts", null), "/admin/ai-gateway?tab=providers");
  assert.equal(stepHref("approveTenant", "/admin/tenants/example"), "/admin/tenants/example");
  assert.equal(stepHref("newRun", "/admin/tenants/example"), null);
});

test("every cause and step has words in both languages, without an issue code", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
  const lib = read("./jobDiagnosis.ts"), words = read("../app/admin/jobs/messages.ts");
  const names = (type) => [...lib.split(`export type ${type} =`)[1].split(";")[0].matchAll(/"(\w+)"/g)].map((m) => m[1]);
  for (const key of [...names("JobState").map((s) => `state_${s}`), ...names("JobCause").map((c) => `why_${c}`),
    ...names("JobStep").map((s) => `next_${s}`)]) {
    const lines = [...words.matchAll(new RegExp(`^    ${key}: "(.+)",$`, "gm"))].map((m) => m[1]);
    assert.equal(lines.length, 2, key);
    for (const line of lines) assert.doesNotMatch(line, /AA-\d/);
  }
});
