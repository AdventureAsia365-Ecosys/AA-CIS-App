// AA-1127 C4 (S283 UI audit): Tenant content QA layout. Content quality fits 1440 and 390, every QA page uses
// the kit filter bar inside the content column (AA-1309), and a server-paged table has one search box (the page's), never the kit's.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (p) => readFileSync(join(FRONTEND, p), "utf8");
const QA = ["quality", "review-log", "slate", "compliance"];

test("the QA sub-nav is a row above the content on every QA page (no 200 px column)", () => {
  const nav = read("app/admin/_components/SocialContentSubNav.tsx");
  assert.match(nav, /useMediaQuery\(SPLIT_QUERY\) \|\| !catalogue/);
  assert.match(nav, /useMediaQuery\(SPLIT_QUERY\) \|\| stack/);
  for (const page of QA) {
    const src = read(`app/admin/tenant-qa/${page}/page.tsx`);
    assert.match(src, /<SocialContentSplit gap=\{16\} stack>/, page);
  }
});

test("Content quality: gates in one bounded column, title capped, dates in the kit format, filters wrap", () => {
  const src = read("app/admin/tenant-qa/quality/PiecesList.tsx");
  assert.match(src, /header: w\("colChecks"\)/);
  assert.doesNotMatch(src, /colWarnings/);
  assert.match(src, /\.\.\.oneLine, maxWidth: 260/);
  assert.doesNotMatch(src, /fmtTime\(/);
  assert.match(src, /<FilterBar /);
  const m = read("app/admin/tenant-qa/quality/workspace.messages.ts");
  assert.equal(m.match(/colChecks:/g)?.length, 2, "English and Vietnamese");
});

test("the shared tenant picker never grows wider than its row", () => {
  const src = read("app/admin/_components/TenantSelect.tsx");
  assert.match(src, /inlineFieldStyle: React\.CSSProperties = \{[^}]*maxWidth: "min\(100%, 280px\)"/);
  assert.match(src, /inlineSearchStyle: React\.CSSProperties = \{[^}]*maxWidth: "100%"/);
});

test("every QA page: the shared tenant / channel filters in a kit FilterBar, read from the URL behind Suspense", () => {
  const bars = { quality: "PiecesList.tsx", "review-log": "page.tsx", slate: "SlateSection.tsx", compliance: "page.tsx" };
  for (const [page, file] of Object.entries(bars)) {
    const src = read(`app/admin/tenant-qa/${page}/${file}`);
    assert.match(src, /<FilterBar /, page);
    assert.match(src, /useQaFilters\(/, page);
    assert.doesNotMatch(src, /TenantSelect|type="date"/, page);
    assert.match(read(`app/admin/tenant-qa/${page}/page.tsx`), /<Suspense fallback=\{null\}>/, page);
  }
});

test("one search box on tables whose page has its own search", () => {
  for (const file of ["quality/PiecesList.tsx", "quality/VersionsTab.tsx", "slate/SlateSection.tsx"]) {
    assert.match(read(`app/admin/tenant-qa/${file}`), /searchable=\{false\}/, file);
  }
  assert.match(read("app/admin/places/cards/page.tsx"), /searchable=\{false\}/);
  assert.match(read("app/admin/tenants/assignments/Assignments.tsx"), /searchable=\{false\}/);
});
