// frontend/lib/publishRefusal.test.mjs
// AA-1407: a staff role whose publishing goes to an approver sees who approves instead of Publish / Approve / Promote /
// Make current / Unpublish. The rule is the API's (publish_refusal per item, content_publish per session); the page
// only reads it, and a missing flag (an older API) keeps today's button. The notes are English and Vietnamese with no
// issue ids, and each page wires the flag.
// Run: npm run test:unit (node --test with --experimental-strip-types).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const read = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf8");
const lib = () => import("./publishRefusal.ts");

test("showPublish falls back to the capability when the flag is missing", async () => {
  const { showPublish } = await lib();
  assert.equal(showPublish(true, undefined), true);
  assert.equal(showPublish(false, undefined), false);
  assert.equal(showPublish(true, null), true);
  assert.equal(showPublish(false, null), false);
});

test("showPublish hides for every non-null code, and the note shows only to a holder of the capability", async () => {
  const { showPublish, noteRefusal } = await lib();
  for (const code of ["approval_required", "two_person_required", "same_person", "held_for_approval", "new_code"]) {
    assert.equal(showPublish(true, code), false, code);
    assert.equal(noteRefusal(true, code), code);
    assert.equal(noteRefusal(false, code), null);
  }
  assert.equal(noteRefusal(true, null), null);
  assert.equal(noteRefusal(true, undefined), null);
});

test("the session mode refuses Approve and Make current only for the two session-level codes", async () => {
  const { modeRefusal } = await lib();
  assert.equal(modeRefusal("approval_required"), "approval_required");
  assert.equal(modeRefusal("two_person_required"), "two_person_required");
  assert.equal(modeRefusal("publishes"), null);
  assert.equal(modeRefusal(null), null);
  assert.equal(modeRefusal(undefined), null);
});

test("supply split: the writer keeps Reject, loses Publish, Publish again and Unpublish", async () => {
  const { supplyActions } = await lib();
  const writer = supplyActions(true, { publish_refusal: "approval_required", republish_refusal: "approval_required",
    unpublish_refusal: "approval_required" });
  assert.deepEqual(writer, { reject: true, publish: false, republish: false, unpublish: false,
    publishNote: "approval_required", republishNote: "approval_required", unpublishNote: "approval_required" });
  const lead = supplyActions(true, { publish_refusal: null, republish_refusal: null, unpublish_refusal: null });
  assert.deepEqual([lead.reject, lead.publish, lead.republish, lead.unpublish, lead.publishNote], [true, true, true, true, null]);
  // an older API (no flags) keeps today's buttons
  const old = supplyActions(true, {});
  assert.deepEqual([old.publish, old.republish, old.unpublish, old.unpublishNote], [true, true, true, null]);
  // without review.act: nothing, and no note
  const viewer = supplyActions(false, { publish_refusal: "approval_required" });
  assert.deepEqual([viewer.reject, viewer.publish, viewer.publishNote], [false, false, null]);
});

test("showPromote: only an approved version, then the server flag (a draft never shows Promote to anyone)", async () => {
  const { showPromote } = await lib();
  // the writer: the list flags approved versions only; every other status has no flag (null)
  assert.equal(showPromote(true, { status: "draft", publish_refusal: null }), false);
  assert.equal(showPromote(true, { status: "published", publish_refusal: null }), false);
  assert.equal(showPromote(true, { status: "rejected", publish_refusal: null }), false);
  assert.equal(showPromote(true, { status: "hitl", publish_refusal: null }), false);
  assert.equal(showPromote(true, { status: "approved", publish_refusal: "approval_required" }), false);
  // a lead: an approved version with no refusal shows Promote; an older API (no flag) too
  assert.equal(showPromote(true, { status: "approved", publish_refusal: null }), true);
  assert.equal(showPromote(true, { status: "approved" }), true);
  // no capability or no status: never
  assert.equal(showPromote(false, { status: "approved", publish_refusal: null }), false);
  assert.equal(showPromote(true, { publish_refusal: null }), false);
});

test("refusalKey maps each gate code to a note, an unknown code to the server's message", async () => {
  const { refusalKey } = await lib();
  assert.equal(refusalKey("approval_required"), "approvalRequired");
  assert.equal(refusalKey("two_person_required"), "twoPersonRequired");
  assert.equal(refusalKey("same_person"), "samePerson");
  assert.equal(refusalKey("held_for_approval"), "heldForApproval");
  assert.equal(refusalKey("something_else"), null);
});

test("the notes exist in English and Vietnamese, without issue ids", () => {
  const msgs = read("../app/admin/_components/ApprovalNote.messages.ts");
  for (const key of ["approvalRequired", "twoPersonRequired", "samePerson", "heldForApproval", "unpublishApproval",
    "waitingFor", "waitingForApprover", "approverPublishes"]) {
    assert.equal(msgs.split("\n").filter((l) => l.trim().startsWith(`${key}:`)).length, 2, key);
  }
  for (const l of msgs.split("\n").filter((x) => !x.trim().startsWith("//"))) assert.doesNotMatch(l, /AA-\d+/);
});

test("every page that offered a refused button reads the server flag", () => {
  const wired = {
    "../app/admin/_components/TourDraftEditor.tsx": /showPublish\(mayPublish, state\.publish_refusal\)/,
    "../app/admin/_components/TourFactDraft.tsx": /showPublish\(holdsPublish, state\.publish_refusal\)/,
    "../app/admin/content-workspace/_parts/FactsDraftPanel.tsx": /draft\.publish_refusal/,
    "../app/admin/supply-content/SupplyContentDetail.tsx": /supplyActions\(canReview, d\)/,
    "../app/admin/master-content/page.tsx": /showPromote\(canPromote, v\)/,
    "../app/admin/_components/TourDetailPanelV2.tsx": /<MakeCurrentButton variant="secondary"/,
    "../app/admin/_components/MakeCurrentButton.tsx": /modeRefusal\(mode\)/,
    "../app/admin/review/page.tsx": /modeRefusal\(publishMode\)/,
    "../app/admin/review/ReviewWorkspace.tsx": /publishRefusal: ws\.publish_refusal/,
  };
  for (const [file, re] of Object.entries(wired)) assert.match(read(file), re, file);
  // supply content: Publish again is replaced by who publishes it, not hidden without a word
  const supply = read("../app/admin/supply-content/SupplyContentDetail.tsx");
  assert.match(supply, /<ApprovalNote code=\{acts\.republishNote\}/);
  assert.match(supply, /<RepublishControl acts=\{acts\}/);
  assert.doesNotMatch(supply, /\{acts\.republish && published && republishable && \(/);
  // master content: Make current is a publish capability now, not content.write
  assert.doesNotMatch(read("../app/admin/master-content/page.tsx"), /const canPromote = can\(role, "content\.write"\)/);
  // the Review Queue hides Dismiss on a held row for a role that sends content for approval (AA-1302: in the row menu)
  assert.match(read("../app/admin/review/page.tsx"), /const holdsForApproval = publishMode === "approval_required"/);
  assert.match(read("../app/admin/review/RowActions.tsx"), /const dismissHidden = holdsForApproval && item\.heldForApproval;/);
  assert.match(read("../app/admin/review/RowActions.tsx"), /if \(!dismissHidden\) items\.push\(\{ label: t\("dismiss"\)/);
});

test("holdsPublishCap: content.publish or review.act", async () => {
  const { holdsPublishCap } = await lib();
  assert.equal(holdsPublishCap("admin"), true);
  assert.equal(holdsPublishCap("content"), true);
  assert.equal(holdsPublishCap("viewer"), false);
  assert.equal(holdsPublishCap("finance"), false);
});
