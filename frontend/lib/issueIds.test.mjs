// AA-994 — stripIssueIds(): the API reference shows route docstrings without their issue references.
import { test } from "node:test";
import assert from "node:assert/strict";
import { stripIssueIds, stripIssueIdsDeep } from "./issueIds.ts";

test("drops a leading reference", () => {
  assert.equal(stripIssueIds("AA-941 — lock an agency"), "lock an agency");
  assert.equal(stripIssueIds("AA-665 C3 — forecast"), "forecast");
  assert.equal(stripIssueIds("AA-646/650: the active run"), "the active run");
  assert.equal(stripIssueIds("AA-916 WM-06 — optional body"), "optional body");
  assert.equal(stripIssueIds("line one\nAA-12 — line two"), "line one\nline two");
});

test("drops parentheses that hold only references, and trailing ones", () => {
  assert.equal(stripIssueIds("served after a retire (AA-977)."), "served after a retire.");
  assert.equal(stripIssueIds("writer (AA-620, AA-763) stage"), "writer stage");
  assert.equal(stripIssueIds("Lambda (daily, AA-627)"), "Lambda (daily)");
});

test("drops a bare reference and keeps everything else", () => {
  assert.doesNotMatch(stripIssueIds("through the AA-720 path"), /AA-[0-9]/);
  assert.equal(stripIssueIds("AA-authored content"), "AA-authored content");
  assert.equal(stripIssueIds("no reference here"), "no reference here");
});

test("deep strip touches only text keys", () => {
  const spec = { paths: { "/x": { get: { summary: "AA-1 — one", operationId: "AA-2" } } },
                 components: { schemas: { S: { description: "a (AA-3)", properties: { description: { type: "string" } } } } } };
  const out = stripIssueIdsDeep(spec);
  assert.equal(out.paths["/x"].get.summary, "one");
  assert.equal(out.paths["/x"].get.operationId, "AA-2");
  assert.equal(out.components.schemas.S.description, "a");
  assert.deepEqual(out.components.schemas.S.properties.description, { type: "string" });
});

test("a long run of references does not hang (no exponential backtracking)", () => {
  const evil = "(AA-0" + "\tAA-0".repeat(5000) + "!";
  const t0 = Date.now();
  stripIssueIds(evil);
  assert.ok(Date.now() - t0 < 500, "stripIssueIds took too long");
  assert.equal(stripIssueIds("x (AA-1 C2 / AA-2) y"), "x y");
  assert.equal(stripIssueIds("x (AA-1 and AA-2) y"), "x y");
});

// AA-1220: session codes and Jira keys are internal references too; Markdown keeps its structure.
import { stripInternalRefs, stripInternalRefsMarkdown } from "./issueIds.ts";

test("drops session codes and Jira keys like issue IDs", () => {
  assert.equal(stripInternalRefs("as built on 2026-11-01 (S263), refreshed (S265)"), "as built on 2026-11-01, refreshed");
  assert.equal(stripInternalRefs("the first paragraph (S278, AA-1095; serving moved)"), "the first paragraph (serving moved)");
  assert.equal(stripInternalRefs("Jira comment under the weekly report epic PR-20."), "Jira comment under the weekly report epic.");
  assert.equal(stripInternalRefs("KAN-20: compare the B2B design"), "compare the B2B design");
  assert.equal(stripInternalRefs("S278: serving moved"), "serving moved");
});

test("keeps look-alikes that are not references", () => {
  for (const s of ["S3 bucket", "MS3000 model", "AA-Partner repo", "PR #1332", "PROD-1 host", "Page 2 of 5",
    "SKU S30 is short", "CIS 370"]) {
    assert.equal(stripInternalRefs(s), s);
  }
});

test("slice words hold a digit, so a real word after a reference stays", () => {
  assert.equal(stripInternalRefs("AA-1025 H1a — the gate"), "the gate");
  assert.equal(stripInternalRefs("since S278 Bedrock serves chat"), "since Bedrock serves chat");
});

test("Markdown: indentation, tables, fences, code spans and line count stay", () => {
  const md = [
    "## Admin docs page allowlist (AA-898)",
    "  - nested item (S241, AA-880)",
    "| A | S256, AA-1020 |",
    "`S278` stays in code",
    "```",
    "PR-20 stays in a fence",
    "```",
  ].join("\n");
  const out = stripInternalRefsMarkdown(md);
  assert.equal(out, [
    "## Admin docs page allowlist",
    "  - nested item",
    "| A | |",
    "`S278` stays in code",
    "```",
    "PR-20 stays in a fence",
    "```",
  ].join("\n"));
  assert.equal(out.split("\n").length, md.split("\n").length);
});

test("a long run of session codes does not hang", () => {
  const t0 = Date.now();
  stripInternalRefs("(S100" + "\tS100".repeat(5000) + "!");
  stripInternalRefs("AA-1" + " C1".repeat(20000) + "!");
  assert.ok(Date.now() - t0 < 500);
});

import { stageShown } from "./issueIds.ts";

test("stageShown hides the issue or session in an ad-hoc stage code", () => {
  assert.equal(stageShown("adhoc_aa1200"), "adhoc");
  assert.equal(stageShown("adhoc_s298_aa1186"), "adhoc");
  assert.equal(stageShown("adhoc_backfill"), "adhoc_backfill");
  assert.equal(stageShown("s1_generate"), "s1_generate");
});
