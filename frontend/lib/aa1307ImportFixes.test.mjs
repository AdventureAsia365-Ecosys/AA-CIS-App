// frontend/lib/aa1307ImportFixes.test.mjs — AA-1307 review fixes: "Rewrite" in the ready list always answers, the link of
// the import result lands on the ready list without pulling a person back, and the limits in force are read again after
// a refusal. Run: npm run test:unit.

import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { previewFile, saveFile } from "../app/admin/upload/importApi.ts";
import * as importFiles from "../app/admin/upload/importFiles.ts";
import * as tourLink from "../app/admin/s1-rewrite/tourLink.ts";

const path = (rel) => fileURLToPath(new URL(rel, import.meta.url));
const read = (rel) => readFileSync(path(rel), "utf8");
const tours = [{ tour_id: "t1" }, { tour_id: "t2" }];

function pressRewrite(tourId, list, running) {
  const did = [];
  const handled = tourLink.rewriteHere(tourId, list, running, { busy: () => did.push("busy"), pick: (x) => did.push(x.tour_id) });
  return { handled, did };
}

test("Rewrite in the ready list selects the tour, says why during a run, or lets the link open the tour", () => {
  assert.deepEqual(pressRewrite("t2", tours, false), { handled: true, did: ["t2"] });
  // Leaving the page during a run would stop following it, so the person stays and is told.
  assert.deepEqual(pressRewrite("t2", tours, true), { handled: true, did: ["busy"] });
  assert.deepEqual(pressRewrite("t2", [], true), { handled: true, did: ["busy"] });
  // The run list did not load, or it is older than the ready list.
  assert.deepEqual(pressRewrite("t2", [], false), { handled: false, did: [] });
  assert.match(read("../app/admin/s1-rewrite/ToursReady.tsx"), /if \(onRewrite\(r\.tour_id\)\) e\.preventDefault\(\);/);
  assert.match(read("../app/admin/s1-rewrite/page.tsx"), /busy: \(\) => toast\.info\(readyText\("busy"\)\)/);
  assert.equal(read("../app/admin/s1-rewrite/toursReady.messages.ts").match(/^\s+busy: "/gm)?.length, 2, "EN and VI");
});

test("a link to a tour selects it, and says so when the tour is gone", () => {
  const open = (search) => {
    const did = [];
    tourLink.openTourLink(search, tours, { pick: (x) => did.push(x.tour_id), gone: () => did.push("gone") });
    return did;
  };
  assert.deepEqual(open("?tour_id=t2"), ["t2"]);
  assert.deepEqual(open("?tour_id=trashed"), ["gone"]);
  assert.deepEqual(open("?ready_country=VN"), []);
  assert.equal(read("../app/admin/s1-rewrite/toursReady.messages.ts").match(/^\s+gone: "/gm)?.length, 2, "EN and VI");
});

test("a refused preview of chosen tabs reads the limits again", () => {
  assert.match(read("../app/admin/upload/WorkbookTabsPanel.tsx"), /catch \(err\) \{[^}]*\}\);\s*onFailed\(\);/);
  assert.match(read("../app/admin/upload/FileCard.tsx"), /onFailed=\{\(\) => void flow\.retryLimits\(\)\}/);
});

/** The parts of `window` the scroll uses, and a section that counts its scrolls. */
function page(hash) {
  const listeners = new Map();
  const win = {
    location: { hash, pathname: "/admin/s1-rewrite", search: "?ready_file=a.xlsx" },
    history: { replaceState: (_s, _t, url) => { win.location.hash = new URL(url, "http://x").hash; win.url = url; } },
    addEventListener: (type, fn) => listeners.set(type, fn),
    removeEventListener: (type) => listeners.delete(type),
  };
  const section = { scrolls: 0, scrollIntoView() { this.scrolls += 1; } };
  return { win, section, listeners, fire: (type) => listeners.get(type)?.() };
}

async function anchorScroll(win) {
  assert.ok(existsSync(path("../app/admin/s1-rewrite/anchorScroll.ts")), "anchorScroll.ts");
  return (await import("../app/admin/s1-rewrite/anchorScroll.ts")).anchorScroll(win, "tours-ready");
}

test("the ready list is scrolled to again once its rows are loaded, and then never again", async () => {
  const { win, section, listeners } = page("#tours-ready");
  const scroll = await anchorScroll(win);
  scroll.to(section, false);
  scroll.to(section, true);
  assert.equal(section.scrolls, 2);
  assert.equal(listeners.size, 0);
  assert.equal(win.url, "/admin/s1-rewrite?ready_file=a.xlsx", "the filters of the link stay");
  scroll.to(section, true);
  // Refresh draws the section anew: that must not scroll either.
  (await anchorScroll(win)).to(section, true);
  assert.equal(section.scrolls, 2);
});

test("a person who scrolls, presses or types before the rows are loaded is not pulled back", async () => {
  for (const type of ["wheel", "touchmove", "pointerdown", "keydown"]) {
    const { win, section, fire } = page("#tours-ready");
    const scroll = await anchorScroll(win);
    scroll.to(section, false);
    fire(type);
    scroll.to(section, true);
    (await anchorScroll(win)).to(section, true);
    assert.equal(section.scrolls, 1, type);
  }
});

test("without the anchor nothing scrolls, and leaving before the rows are loaded keeps the anchor", async () => {
  const plain = page("");
  (await anchorScroll(plain.win)).to(plain.section, true);
  assert.deepEqual([plain.section.scrolls, plain.listeners.size, plain.win.url], [0, 0, undefined]);
  const left = page("#tours-ready");
  (await anchorScroll(left.win)).cancel();
  assert.deepEqual([left.listeners.size, left.win.location.hash], [0, "#tours-ready"]);
});

test("a save sends no preview number, so a limit lowered meanwhile cannot refuse it", async (t) => {
  const sent = [];
  t.mock.method(globalThis, "fetch", async (_url, init) => { sent.push(JSON.parse(init.body)); return Response.json({ status: "done" }); });
  const failed = (s) => `failed ${s}`;
  await previewFile({ s3Key: "k", maxTours: 80 }, failed);
  await saveFile({ s3Key: "k", maxTours: 80, tabs: ["A"] }, failed);
  assert.deepEqual([sent[0].dry_run, sent[0].max_tours], [true, 80]);
  assert.deepEqual([sent[1].dry_run, "max_tours" in sent[1], sent[1].tabs], [false, false, ["A"]]);
});

test("the preview number follows the limits in force, also one typed before they changed", () => {
  const limits = { max_file_mb: 50, default_tours: 50, max_tours: 500 };
  assert.equal(importFiles.toursAsked(null, limits), 50);
  assert.equal(importFiles.toursAsked(400, limits), 400);
  assert.equal(importFiles.toursAsked(400, { ...limits, max_tours: 300 }), 300);
  assert.equal(importFiles.toursAsked(null, null), 1);
});

test("the limits are read again on a new import and after a failed preview or save", () => {
  const src = read("../app/admin/upload/useImport.ts");
  assert.match(src, /status: "error", parseError: [^\n]*\n\s*void retryLimits\(\);/);
  assert.match(src, /status: "error", commitError: [^\n]*\n\s*void retryLimits\(\);/);
  assert.match(src, /reset: \(\) => \{[^}]*void retryLimits\(\);/);
});
