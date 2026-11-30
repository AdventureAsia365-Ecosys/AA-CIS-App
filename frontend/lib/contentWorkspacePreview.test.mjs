// frontend/lib/contentWorkspacePreview.test.mjs
// AA-1181 (b) — "Preview on TripPlanner" in the hand-made tour editor (lib/contentWorkspacePreview.ts). Checks:
//   1. the URL of the issue route;
//   2. who may make a link (writer, hand-made, not retired);
//   3. refusal codes map to messages, unknown codes to the generic error;
//   4. expiry and the reset key;
//   5. every message key exists in English and Vietnamese and the editor's aside renders the panel.
// Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  PREVIEW_ERROR_KEYS, canPreview, msUntilExpiry, previewErrorKey, previewIssueUrl, previewResetKey,
} from "./contentWorkspacePreview.ts";

const TOUR = "11111111-1111-4111-8111-111111111111";

test("1. the issue route", () => {
  assert.equal(previewIssueUrl(TOUR), `/api/admin/content-workspace/tours/${TOUR}/tripplanner-preview`);
  assert.equal(previewIssueUrl("a/b"), "/api/admin/content-workspace/tours/a%2Fb/tripplanner-preview");
});

test("2. only a writer previews a hand-made tour that is not retired", () => {
  assert.equal(canPreview({ entry_origin: "manual", state: "draft" }, true), true);
  assert.equal(canPreview({ entry_origin: "manual", state: "live_changes" }, true), true);
  assert.equal(canPreview({ entry_origin: "manual", state: "draft" }, false), false);
  assert.equal(canPreview({ entry_origin: "sheet", state: "live" }, true), false);
  assert.equal(canPreview({ entry_origin: "manual", state: "retired" }, true), false);
  assert.equal(canPreview(null, true), false);
});

test("3. refusal codes", () => {
  assert.equal(previewErrorKey("preview_unavailable"), "tpvUnavailable");
  assert.equal(previewErrorKey("preview_retired"), "tpvRetired");
  assert.equal(previewErrorKey("preview_hand_made_only"), "tpvHandMadeOnly");
  assert.equal(previewErrorKey("something_else"), "tpvError");
  assert.equal(previewErrorKey(null), "tpvError");
});

test("4. expiry and reset key", () => {
  const link = { expires_at: "2026-11-30T10:30:00+00:00" };
  assert.equal(msUntilExpiry(link, Date.parse("2026-11-30T10:29:59Z")), 1000);
  assert.equal(msUntilExpiry(link, Date.parse("2026-11-30T10:30:00Z")), 0);
  assert.equal(msUntilExpiry(link, Date.parse("2026-11-30T11:00:00Z")), 0);
  assert.equal(msUntilExpiry({ expires_at: "nonsense" }, 0), 0);
  assert.equal(previewResetKey({ tour_id: TOUR, facts: { saved_at: "t1" } }), `${TOUR}:t1`);
  assert.notEqual(previewResetKey({ tour_id: TOUR, facts: { saved_at: "t2" } }), `${TOUR}:t1`);
});

test("5. messages in both languages and the panel in the aside", () => {
  const messages = readFileSync(new URL("../app/admin/content-workspace/messages.ts", import.meta.url), "utf8");
  const keys = [...Object.values(PREVIEW_ERROR_KEYS), "tpvError", "tpvTitle", "tpvIntro", "tpvMake", "tpvMaking",
    "tpvOpen", "tpvCopy", "tpvCopied", "tpvCopyFailed", "tpvExpires", "tpvExpired", "tpvRules", "tpvUnsaved",
    "tpvNoWriter"];
  for (const k of keys) {
    const count = messages.split(`\n    ${k}:`).length - 1;
    assert.equal(count, 2, `${k} must be in English and Vietnamese (found ${count})`);
  }
  const editor = readFileSync(
    new URL("../app/admin/content-workspace/_parts/TourWorkspaceEditor.tsx", import.meta.url), "utf8");
  assert.match(editor, /<TripPlannerPreview\b/);
});
