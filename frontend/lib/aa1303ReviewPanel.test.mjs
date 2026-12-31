// frontend/lib/aa1303ReviewPanel.test.mjs — AA-1303 guard: Compliance and Supply copy review in one panel with one set of
// keys. What the pages do is tested in a browser (tests/e2e/admin-routes/review-panel.spec.ts). Run: npm run test:unit
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const ADMIN = fileURLToPath(new URL("../app/admin/", import.meta.url));
const read = (rel) => readFileSync(ADMIN + rel, "utf8");
const FLAG = read("tenant-qa/compliance/FlagDrawer.tsx");
const SUPPLY = read("supply-content/SupplyContentDetail.tsx");
const PANEL = read("_components/ReviewPanel.tsx");

test("both pages use the one ReviewPanel, each in its frame", () => {
  assert.match(FLAG, /import \{[^}]*\bReviewPanel\b[^}]*\} from "\.\.\/\.\.\/_components\/ReviewPanel"/);
  assert.match(SUPPLY, /import \{[^}]*\bReviewPanel\b[^}]*\} from "\.\.\/_components\/ReviewPanel"/);
  assert.match(FLAG, /<ReviewPanel frame="drawer"/);
  assert.match(SUPPLY, /<ReviewPanel frame="page"/);
  assert.doesNotMatch(FLAG, /<Drawer\b/);
});

test("the keys are the panel's: no second listener on the two pages, one rule for J / K", () => {
  for (const dir of ["tenant-qa/compliance", "supply-content"]) {
    const files = readdirSync(ADMIN + dir, { recursive: true }).map(String).filter((f) => /\.tsx?$/.test(f));
    assert.ok(files.length > 2, dir);
    for (const f of files) assert.doesNotMatch(read(`${dir}/${f}`), /keydown|onKeyDown|useShortcuts/, `${dir}/${f}`);
  }
  for (const src of [PANEL, read("review/useFindingNav.ts"), read("_components/DecisionKeys.tsx")]) {
    assert.match(src, /\buseShortcuts\(/);
    assert.doesNotMatch(src, /keydown|onKeyDown/, "the kit's listener is the only one");
  }
});

test("A and R only move the focus, and only to a control this person has", () => {
  const keys = read("_components/DecisionKeys.tsx");
  assert.match(keys, /\)\?\.focus\(\);/);
  assert.doesNotMatch(keys, /\.click\(|onClick|mutate|apiSend/);
  assert.match(SUPPLY, /approve=\{acts\.publish \? \{/);
  assert.match(SUPPLY, /reject=\{mayReview \? \{/);
  assert.match(read("review/ActionBar.tsx"), /approve: mayPublish \? \{/);
});

test("the panel fetches nothing", () => {
  assert.doesNotMatch(PANEL, /useQuery|useMutation|apiGet|apiSend|fetch\(/);
});

test("Release needs quality.write in a session that may write; the button and the reason go together", () => {
  assert.match(FLAG, /const mayWrite = useCanWrite\("quality\.write", \{ e2eAllowlisted: true \}\);/);
  assert.match(FLAG, /const mayRelease = flag\.kind === "subject_gate" && flag\.state === "open" && mayWrite;/);
  assert.match(FLAG, /const decisions = mayRelease \? \(/);
  assert.match(FLAG, /\{mayRelease && \(\s*<Field label=\{t\("releaseReason"\)\}/);
  assert.match(SUPPLY, /const mayReview = useCanWrite\("review\.act"\);/);
});

test("the panel says the same things in English and Vietnamese, without an issue id", () => {
  const src = read("_components/reviewPanel.messages.ts");
  const [en, vi] = src.slice(src.indexOf("defineMessages(")).split(/\n  \},\n  \{\n/);
  const keys = (part) => [...part.matchAll(/^ {4}(\w+):/gm)].map((m) => m[1]);
  assert.ok(keys(en).length >= 8);
  assert.deepEqual(keys(en), keys(vi));
  assert.doesNotMatch(en + vi, /AA-\d/);
});

test("the Days tab tells only a session that may edit how to edit", () => {
  const src = read("review/days.messages.ts");
  assert.deepEqual([...src.matchAll(/daysHelpRead: "([^"]+)"/g)].map((m) => m[1]),
    ["Only the days to fix are shown.", "Chỉ hiện các ngày cần sửa."]);
  assert.equal((src.match(/daysHelpEdit: "/g) ?? []).length, 2);
  assert.match(read("review/DaysTab.tsx"), /readOnly \? td\("daysHelpRead"\) :/);
});
