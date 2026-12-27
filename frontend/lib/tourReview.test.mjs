// frontend/lib/tourReview.test.mjs — AA-1304: which decision the tour workspace offers for a held version, by state and
// by role. Run: node --test --experimental-strip-types --no-warnings lib/tourReview.test.mjs

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const R = await import("./tourReview.ts");
const { can } = await import("./rbac.ts");
const { workspaceAccess } = await import("./reviewWorkspace.ts");
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf-8");

const NONE = { mustFix: 0, confirm: 0, source: 0 };

test("open checks: must fix, confirmations and unanswered sentences; a riding sentence is not counted twice", () => {
  assert.deepEqual(R.openChecks([{ severity: "block" }, { severity: "confirm" }, { severity: "warning" },
    { severity: "warning", check: { blocked: null } }, { severity: "warning", check: { blocked: "not_logged" } },
    { severity: "warning", check: { blocked: "policy" } }]), { mustFix: 1, confirm: 1, source: 2 });
  assert.deepEqual(R.openChecks([]), NONE);
});

test("a tour with open checks is never released from the workspace", () => {
  for (const open of [{ ...NONE, mustFix: 1 }, { ...NONE, source: 1 }]) {
    for (const hasDraft of [true, false]) assert.equal(R.heldAction({ open, hasDraft, canApprove: true }), "queue");
  }
  assert.equal(R.heldAction({ open: { ...NONE, confirm: 1 }, hasDraft: false, canApprove: true }), "queue");
});

test("an edited draft goes through the publish dialog; a clean version through the queue's own Approve rule", () => {
  assert.equal(R.heldAction({ open: { ...NONE, confirm: 2 }, hasDraft: true, canApprove: false }), "publish");
  assert.equal(R.heldAction({ open: NONE, hasDraft: true, canApprove: true }), "publish");
  assert.equal(R.heldAction({ open: NONE, hasDraft: false, canApprove: true }), "approve");
  assert.equal(R.heldAction({ open: NONE, hasDraft: false, canApprove: false }), "queue");
});

/** The decider of a built-in role, with the API's refusal for it, through the review page's own access rule. */
const of = (role, refusal, over = {}) => {
  const access = workspaceAccess({ canWrite: can(role, "content.write"), canAct: can(role, "review.act"),
    canPublish: can(role, "content.publish"), draftConflict: false, reviewStatus: "pending", publishRefusal: refusal });
  return R.decider({ canWrite: true, canAct: can(role, "review.act"), mayPublish: access.mayPublish,
    refusal: access.refusal, mode: null, ...over });
};

test("roles: an administrator and a content lead decide, a writer and a reader see who does", () => {
  for (const role of ["admin", "content_lead"]) {
    assert.deepEqual(of(role, null), { release: true, reject: true, note: null }, role);
    assert.deepEqual(of(role, "same_person"), { release: false, reject: true, note: "same_person" }, role);
    // an owner's view-as session, or the read-only E2E identity
    assert.deepEqual(of(role, null, { canWrite: false }), { release: false, reject: false, note: "held_for_approval" }, role);
  }
  assert.deepEqual(of("content", "approval_required"), { release: false, reject: false, note: "approval_required" });
  assert.deepEqual(of("content", null, { mode: "approval_required" }), { release: false, reject: false, note: "approval_required" });
  assert.deepEqual(of("viewer", null), { release: false, reject: false, note: "held_for_approval" });
});

test("one rule and one route: the workspace calls the Review Queue's hooks and dialogs, no API path of its own", () => {
  const src = read("../app/admin/tours/[key]/HeldReview.tsx");
  for (const name of ["useRowDecisions", "useReviewActions", "PublishDialog", "ReasonActionModal", "canApproveRow", "publishBlock",
    "ApprovalNote"]) assert.match(src, new RegExp(`\\b${name}\\b`), name);
  assert.doesNotMatch(src, /apiSend|\/api\/admin|method:/);
  assert.match(read("../app/admin/review/page.tsx"), /useRowDecisions\(/);
});
