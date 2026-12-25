// frontend/lib/uploadA11y.test.mjs
// AA-1230 (S310 live check, axe "label" critical at 1440 and 390 px) — Content › Upload: the "Tours to check per file"
// number box is named by its visible label (htmlFor / id) and described by its range hint, in English and Vietnamese.
// Run: npm run test:unit. Source-level, like the Photos page check in kitA11y.test.mjs; the browser half is the UI
// smoke's axe gate (tests/e2e/smoke/axe-baseline.json no longer lists the finding).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const UPLOAD = join(FRONTEND, "app", "admin", "upload");

test("the max-tours number box is named by its visible label and described by its range hint", () => {
  const src = readFileSync(join(UPLOAD, "SelectFiles.tsx"), "utf8");
  const inputs = [...src.matchAll(/<Input\b[^>]*type="number"[^>]*>/g)].map(([tag]) => tag);
  assert.equal(inputs.length, 1, "one number box on the page");
  const [input] = inputs;
  const id = input.match(/\bid="([^"]+)"/)?.[1];
  assert.ok(id, `the number box has an id: ${input}`);
  assert.match(src, new RegExp(`<label htmlFor="${id}"[^>]*>\\s*\\{t\\("maxTours"\\)\\}\\s*</label>`));
  const hint = input.match(/aria-describedby="([^"]+)"/)?.[1];
  assert.ok(hint, "the number box points at its hint");
  assert.match(src, new RegExp(`<span id="${hint}"[^>]*>\\s*\\{t\\("minMax", limits\\.max_tours\\)\\}\\s*</span>`));
});

test("the label and the hint exist in English and Vietnamese", () => {
  const messages = readFileSync(join(UPLOAD, "messages.ts"), "utf8");
  for (const key of ["maxTours", "minMax"]) {
    const found = [...messages.matchAll(new RegExp(`^\\s+${key}: (.+),$`, "gm"))].map((m) => m[1]);
    assert.equal(found.length, 2, `${key}: one English and one Vietnamese text`);
    assert.notEqual(found[0], found[1], `${key} is translated`);
  }
});

test("the axe baseline no longer holds the Upload page's unnamed number box", () => {
  const baseline = JSON.parse(readFileSync(join(FRONTEND, "..", "tests", "e2e", "smoke", "axe-baseline.json"), "utf8"));
  const upload = baseline.pages["/admin/upload"] ?? [];
  assert.equal(upload.filter((e) => e.rule === "label").length, 0);
});
