// frontend/lib/aa1494ImportHistory.test.mjs — AA-1494: the import history is paged by the server, one import has a report
// and an undo. The rules of the page, its words, and the download path of the BFF. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { IH } from "../app/admin/upload/ImportHistory.messages.ts";
import {
  KEPT_REASONS, canUndo, historyUrl, oldVersionHref, reportUrl, undoDoes, undoUrl,
} from "../app/admin/upload/importHistory.ts";
import { downloadHeaders, isDownloadPath } from "./downloadHeaders.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(`../app/admin/upload/${rel}`, import.meta.url)), "utf8");
const BATCH = "aa149400-0000-4000-8000-000000000001";

test("the page, the search and the time window go to the server", () => {
  assert.equal(historyUrl({ index: 0, size: 20, search: " ", since: null }), "/api/admin/upload-history?page=1&page_size=20");
  const url = new URL(historyUrl({ index: 2, size: 50, search: "a&b", since: "2026-12-18T12:00:00.000Z" }), "http://x");
  assert.deepEqual(Object.fromEntries(url.searchParams),
    { page: "3", page_size: "50", q: "a&b", since: "2026-12-18T12:00:00.000Z" });
});

test("undo is offered only while the server takes it", () => {
  const row = (state, batch_id = BATCH) => ({ batch_id, undo: { state } });
  assert.equal(canUndo(row("open")), true);
  for (const state of ["undone", "expired", "off", "not_recorded", "unfinished"]) assert.equal(canUndo(row(state)), false);
  assert.equal(canUndo(row("open", null)), false);
  assert.equal(canUndo({ batch_id: BATCH }), false, "an API of before the undo");
  assert.equal(undoDoes({ remove: 0, waiting: 0, kept: [] }), false);
  assert.equal(undoDoes({ remove: 0, waiting: 2, kept: [] }), true);
});

test("only a replaced tour links to its old version", () => {
  assert.equal(oldVersionHref({ reason: "replaced", previous_tour_id: "t1" }), "/admin/master-content?tour=t1");
  assert.equal(oldVersionHref({ reason: "replaced", previous_tour_id: null }), null);
  assert.equal(oldVersionHref({ reason: "edited", previous_tour_id: "t1" }), null);
});

test("every reason a tour stays has words in both languages", () => {
  for (const lang of ["en", "vi"]) for (const r of KEPT_REASONS) assert.ok(IH[lang][`why_${r}`], `${lang} ${r}`);
  assert.deepEqual(Object.keys(IH.en), Object.keys(IH.vi));
  assert.equal(IH.en.confirm(17), "Remove 17 tours");
  assert.equal(IH.en.confirm(1), "Remove 1 tour");
});

test("the undo sends the count the person saw and reads the list again after a refusal", () => {
  const src = read("UndoImport.tsx");
  assert.match(src, /apiSend<UndoResult>\(undoUrl\(batch\), \{ body: \{ remove \} \}\)/);
  assert.match(src, /void plan\.refetch\(\)/);
  assert.equal(undoUrl(BATCH), `/api/admin/upload-history/${BATCH}/undo`);
});

test("the BFF forwards the file name of the report, and of nothing else in the history", () => {
  const path = reportUrl(BATCH).replace("/api/admin/", "");
  const up = { get: (n) => (n === "content-disposition" ? 'attachment; filename="import-aa149400.csv"' : null) };
  assert.deepEqual(downloadHeaders(path, up), { "content-disposition": 'attachment; filename="import-aa149400.csv"' });
  assert.equal(isDownloadPath("upload-history"), false);
  assert.equal(isDownloadPath(`upload-history/${BATCH}/undo-preview`), false);
});
