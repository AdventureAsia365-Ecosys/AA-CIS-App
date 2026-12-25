// frontend/lib/aa1307ImportFlow.test.mjs — AA-1307: Import tours only imports. The rules of the flow (limits, steps, card
// counts, the link of the result), Recent imports' window, and the ready list that moved to Rewrite with every action,
// filter and link. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
  cardCounts, clampTours, filesToSave, flowStep, nothingNew, overTourLimit, readyListLink, resultKind, showResult,
  sortChosen,
} from "../app/admin/upload/importFiles.ts";
import { inWindow } from "../app/admin/upload/importWindow.ts";
import { bringsTour, canConfirm } from "../app/admin/upload/stagingDecisions.ts";
import { linkedTour } from "../app/admin/s1-rewrite/tourLink.ts";
import { uploadFileName } from "./uploadFileName.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf8");
const MB = 1024 * 1024;
const f = (status, more = {}) => ({ id: status, file: { name: "a.xlsx" }, status, expanded: false, ...more });
const parsed = (found, more = {}) => ({ parseResult: { status: "parsed", tours_found: found, ...more } });

test("the size limit in force decides which files are taken, and every refused file is named", () => {
  const files = [{ name: "a.xlsx", size: 20 * MB }, { name: "B.XLSX", size: 20 * MB + 1 }, { name: "c.csv", size: 1 }];
  const at20 = sortChosen(files, 20);
  assert.deepEqual([at20.taken.map((x) => x.name), at20.tooLarge, at20.wrongType], [["a.xlsx"], ["B.XLSX"], ["c.csv"]]);
  assert.deepEqual(sortChosen(files, 21).tooLarge, []);
});

test("the number of tours stays between 1 and the highest one allowed", () => {
  assert.deepEqual([0, -3, NaN, 7.9, 500, 501].map((n) => clampTours(n, 500)), [1, 1, 1, 7, 500, 500]);
  assert.equal(clampTours(80, 60), 60);
});

test("no limit is written in the import page: the numbers come from the API", () => {
  const dir = fileURLToPath(new URL("../app/admin/upload/", import.meta.url));
  for (const name of readdirSync(dir).filter((n) => /\.tsx?$/.test(n))) {
    assert.doesNotMatch(readFileSync(dir + name, "utf8").replace(/^\s*\/\/.*$/gm, ""), /50 \* 1024|\b50 MB|\bmax(Tours)?=\{?500|max 500|useState\(50\)/, name);
  }
  assert.match(read("../app/admin/upload/importApi.ts"), /\/api\/admin\/upload-limits/);
});

test("the step follows the files, and a retry of one file keeps the others", () => {
  assert.equal(flowStep([], false, false), 1);
  assert.equal(flowStep([f("uploading"), f("parsed")], true, false), 2);
  assert.equal(flowStep([f("parsed"), f("error")], true, false), 3);
  assert.equal(flowStep([f("error")], true, false), 3);
  assert.equal(flowStep([f("committing"), f("done")], true, true), 4);
  assert.equal(flowStep([f("done")], true, true), 5);
  assert.equal(flowStep([f("done"), f("error")], true, false), 4);
  assert.equal(showResult([f("done")], true), false);
  assert.equal(showResult([f("done"), f("uploading")], false), false);
  assert.equal(showResult([f("done"), f("error")], false), true);
  assert.equal(showResult([f("error")], false), false);
});

test("a file over the tour limit is not sent to Save", () => {
  const files = [f("parsed", { ...parsed(501), id: "long" }), f("parsed", { ...parsed(500), id: "ok" }), f("blocked-file")];
  assert.ok(overTourLimit(files[0], 500));
  assert.deepEqual(filesToSave(files, 500).map((x) => x.id), ["ok"]);
});

test("the card counts: the plan after the preview, the facts after the save", () => {
  assert.equal(cardCounts(f("pending")), null);
  assert.equal(cardCounts(f("blocked-file", { parseResult: { status: "blocked" } })), null);
  const plan = f("parsed", parsed(9, { ready_count: 5, review_count: 1, blocked_count: 3 }));
  assert.deepEqual(cardCounts(plan), { parsed: 9, landed: 5, review: 1, dropped: 3, failed: 0 });
  const saved = { ...plan, status: "done", commitResult: { status: "done", tours_written: 4, tours_staged: 1, rows_parsed: 9, rows_dropped: 4, rows_failed: 1 } };
  assert.deepEqual(cardCounts(saved), { parsed: 9, landed: 4, review: 1, dropped: 3, failed: 1 });
  assert.equal(nothingNew(saved), false);
  assert.equal(nothingNew(f("done", { commitResult: { status: "duplicate", tour_count: 0 } })), true);
});

test("the result opens the ready list of Rewrite, on the one file that brought tours", () => {
  const done = (id, n) => f("done", { id, s3Key: `raw-inbox/t/${id}_x.xlsx`, commitResult: { status: "done", tours_written: n } });
  assert.equal(readyListLink([done("a", 2), done("b", 0)]), "/admin/s1-rewrite?ready_file=a_x.xlsx#tours-ready");
  assert.equal(readyListLink([done("a", 2), done("b", 1)]), "/admin/s1-rewrite#tours-ready");
});

test("the result says ready for rewrite only when a tour landed or a decision brought one", () => {
  const saved = (landed, staged) => f("done", { commitResult: { status: "done", tours_written: landed, tours_staged: staged } });
  const none = { brought: 0, waiting: 0 };
  assert.equal(resultKind([saved(0, 3)], none), "decided");                      // Bypass for every row
  assert.equal(resultKind([saved(0, 3)], { brought: 0, waiting: 3 }), "waiting"); // Skip, decide later
  assert.equal(resultKind([saved(0, 3)], { brought: 1, waiting: 2 }), "ready");
  assert.equal(resultKind([saved(2, 1)], { brought: 0, waiting: 1 }), "ready");
  assert.equal(resultKind([saved(0, 0), f("error")], none), "nothing");
  assert.deepEqual(["bypass", "merge", "replace", "keep_both", "restore", "create_new"].filter(bringsTour), ["replace", "create_new"]);
  assert.equal(readyListLink([{ ...saved(2, 1), s3Key: "raw-inbox/t/a_x.xlsx" }], 1), "/admin/s1-rewrite#tours-ready");
});

test("a retry while duplicates are open keeps the review on screen, its picks, and the other imports' reviews", () => {
  // The step leaves 5 while the retried file runs, so the review must not hang on the step.
  assert.equal(flowStep([f("done"), f("committing")], true, true), 4);
  const flow = read("../app/admin/upload/ImportFlow.tsx");
  assert.match(flow, /\{flow\.duplicatesOpen && \([^\n]*\n\s*<DuplicateReview [^>]*busy=\{flow\.busy\}/);
  assert.doesNotMatch(flow, /flow\.step === 5/);
  const review = read("../app/admin/upload/DuplicateReview.tsx");
  assert.doesNotMatch(review, /<Decisions key=/, "a longer list must not reset the picks");
  assert.match(review, /locked=\{busy \|\| !upToDate\}/);
  assert.match(review, /canConfirm\(submitting \|\| locked,/);
  assert.equal(canConfirm(true, [{ staging_id: "s1" }], {}, {}), false);
  assert.match(read("../app/admin/upload/useImport.ts"), /prev\.filter\(\(id\) => !batchIds\.includes\(id\)\)/);
});

test("Recent imports: the time window, and sortable columns", () => {
  const now = Date.parse("2026-12-25T12:00:00Z");
  assert.equal(inWindow(null, "", now), true);
  assert.equal(inWindow(null, "week", now), false);
  assert.equal(inWindow("2026-12-25T01:00:00Z", "today", now), true);
  assert.equal(inWindow("2026-12-20T12:00:00Z", "today", now), false);
  assert.equal(inWindow("2026-12-20T12:00:00Z", "week", now), true);
  const src = read("../app/admin/upload/RecentImports.tsx");
  assert.equal(src.match(/enableSorting: false/g)?.length, 1, "only the import ID does not sort");
});

test("?tour_id= names one tour of the run list", () => {
  const tours = [{ tour_id: "t1" }, { tour_id: "t2" }];
  assert.equal(linkedTour("?tour_id=t2", tours), tours[1]);
  assert.equal(linkedTour("?tour_id=gone", tours), null);
  assert.equal(linkedTour("", tours), null);
});

test("the stored file name is shown without its UUID", () => {
  assert.equal(uploadFileName("aa130700-0000-4000-8000-000000000001_north.xlsx"), "north.xlsx");
  assert.equal(uploadFileName(null), "—");
});

test("the ready list is on Rewrite with its actions, filters and links, and no longer on Import tours", () => {
  const ready = read("../app/admin/s1-rewrite/ToursReady.tsx");
  for (const part of ["/api/admin/tours-ready", "/api/admin/tours-trashed", "/api/admin/tours/${tourId}/${action}", '"trash"', '"restore"',
    'method: "PATCH"', '"ready_country"', '"ready_file"', "/admin/s1-rewrite?tour_id=${r.tour_id}", "await confirm({", "destructive: true"]) {
    assert.ok(ready.includes(part), part);
  }
  assert.match(read("../app/admin/s1-rewrite/page.tsx"), /<ToursReady onRewrite=\{rewriteFromReady\}/);
  const dir = fileURLToPath(new URL("../app/admin/upload/", import.meta.url));
  for (const name of readdirSync(dir).filter((n) => /\.tsx?$/.test(n))) {
    assert.doesNotMatch(readFileSync(dir + name, "utf8"), /tours-ready"|tours-trashed|\/trash`|\/restore`/, name);
  }
  // An old filtered link of the import page still opens the list.
  assert.match(read("../next.config.ts"), /\["ready_country", "ready_file"\][\s\S]{0,200}destination: "\/admin\/s1-rewrite"/);
});

test("both pages are open to the same staff, so moving the list changed nobody's access", () => {
  const rbac = read("./rbac.ts");
  const rule = (p) => rbac.match(new RegExp(`prefix: "${p}", (caps: .*?) \\}`))?.[1];
  assert.ok(rule("/admin/upload"));
  assert.equal(rule("/admin/upload"), rule("/admin/s1-rewrite"));
});

test("the page uses the kit toast only, and shows no issue number", () => {
  for (const rel of ["../app/admin/upload/messages.ts", "../app/admin/s1-rewrite/toursReady.messages.ts"]) {
    assert.doesNotMatch(read(rel).replace(/^\s*\/\/.*$/gm, ""), /AA-\d+/);
  }
  assert.doesNotMatch(read("../app/admin/upload/useImport.ts"), /setTimeout/);
});
