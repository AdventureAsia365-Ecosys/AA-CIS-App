// frontend/lib/uploadA11y.test.mjs
// AA-1230 (S310 live check, axe "label" critical) — Content › Upload: the unnamed "Tours to check per file" number box is
// gone (AA-1488: the preview checks every tour), and the axe baseline does not list it.
// Run: npm run test:unit. Source-level, like the Photos page check in kitA11y.test.mjs; the browser half is the UI
// smoke's axe gate (tests/e2e/smoke/axe-baseline.json no longer lists the finding).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const UPLOAD = join(FRONTEND, "app", "admin", "upload");

test("the page asks for no number of tours: the preview checks every tour a save takes (AA-1488)", () => {
  const src = readFileSync(join(UPLOAD, "SelectFiles.tsx"), "utf8");
  assert.doesNotMatch(src, /<Input\b|type="number"/);
  assert.doesNotMatch(readFileSync(join(UPLOAD, "messages.ts"), "utf8"), /^\s+(maxTours|minMax|partlyChecked):/m);
});

test("the axe baseline no longer holds the Upload page's unnamed number box", () => {
  const baseline = JSON.parse(readFileSync(join(FRONTEND, "..", "tests", "e2e", "smoke", "axe-baseline.json"), "utf8"));
  const upload = baseline.pages["/admin/upload"] ?? [];
  assert.equal(upload.filter((e) => e.rule === "label").length, 0);
});
