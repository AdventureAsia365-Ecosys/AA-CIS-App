// frontend/lib/kitChangeDiff.test.mjs
// AA-1226 — the kit ChangeDiff (app/_kit/core/changeDiff.ts + ChangeDiff.tsx). Run: npm run test:unit.
//
// The core TS is transpiled with the TypeScript compiler into a temporary folder inside frontend/ (as in
// kitTimeline.test.mjs) and rendered with react-dom/server. Checks:
//   1. field keys and enum values in words, the app's own labels first;
//   2. ids: the resolved name, else "Linked record" with the id only in the tooltip; never a UUID as text;
//   3. instants and days through the formatters; booleans, lists, nested objects;
//   4. an update lists only changed fields and counts the rest; a create lists its fields; plain values;
//   5. localizeText: instants, days, ids, enum keys and arrows inside a sentence; e-mails and file names untouched;
//   6. looksLikeId; a resolved name and free text never leave a raw ISO day, a UUID or an id fragment;
//   7. the component: a table with a header row, one row per change, the unchanged line, no UUID in the text.

import assert from "node:assert/strict";
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createRequire } from "node:module";
import { scratchDir } from "./testScratch.mjs";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const CORE = join(FRONTEND, "app", "_kit", "core");
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");

let dir;
let D; // changeDiff module
let C; // ChangeDiff component module
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-render-");
  for (const name of readdirSync(CORE).filter((n) => /\.(ts|tsx)$/.test(n))) {
    const src = readFileSync(join(CORE, name), "utf8");
    const out = ts.transpileModule(src, {
      compilerOptions: {
        module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
        verbatimModuleSyntax: false, isolatedModules: true,
      },
      fileName: name,
    }).outputText.replace(/(from\s+|import\s*\(\s*|import\s+)(["'])(\.\/[^"']+)\2/g, "$1$2$3.mjs$2");
    writeFileSync(join(dir, name.replace(/\.(ts|tsx)$/, ".mjs")), out);
  }
  D = await import(pathToFileURL(join(dir, "changeDiff.mjs")).href);
  C = await import(pathToFileURL(join(dir, "ChangeDiff.mjs")).href);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const FMT = { day: (v) => `day(${v})`, instant: (v) => `at(${v})`, yes: "Yes", no: "No", linked: "Linked record" };
const SUP = "00000000-0000-4000-8000-0000000000a1";
const OTHER = "00000000-0000-4000-8000-0000000000ff";
const UUID_IN = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;

test("field keys and enum values in words, the app's labels first", () => {
  assert.equal(D.fieldWords("start_date"), "Start date");
  assert.equal(D.fieldWords("trip_plan_id"), "Trip plan");
  assert.equal(D.fieldWords("supplier_rate_ids"), "Supplier rate");
  assert.equal(D.fieldWords("id"), "ID");
  assert.equal(D.fieldWords("llm_cost"), "LLM cost");
  assert.equal(D.fieldWords("pax", { fieldLabels: { pax: "Travellers" } }), "Travellers");
  const labels = { valueLabel: (f, v) => (f === "status" && v === "on_trip" ? "On the trip" : null) };
  assert.equal(D.diffValueText("status", "on_trip", FMT, labels).text, "On the trip");
  assert.equal(D.diffValueText("status", "pre_departure", FMT, labels).text, "Pre departure");
  assert.equal(D.diffValueText("status", "pre_departure", FMT, labels).title, "pre_departure");
});

test("ids show their name, else a plain fallback, never the UUID as text", () => {
  const names = { [SUP]: "Riverside Hotel Co" };
  assert.deepEqual(D.diffValueText("supplier_id", SUP, FMT, { names }), { text: "Riverside Hotel Co", title: SUP });
  assert.deepEqual(D.diffValueText("supplier_id", SUP.toUpperCase(), FMT, { names }), { text: "Riverside Hotel Co", title: SUP.toUpperCase() });
  assert.deepEqual(D.diffValueText("supplier_id", OTHER, FMT, { names }), { text: "Linked record", title: OTHER });
  assert.equal(D.diffValueText("ids", [SUP, OTHER], FMT, { names }).text, "Riverside Hotel Co, Linked record");
});

test("a resolved name is localized too: a departure name's ISO day is formatted, once", () => {
  const names = { [SUP]: "Ha Long Bay Cruise · 2026-12-04" };
  const cell = D.diffValueText("departure_id", SUP, FMT, { names });
  assert.deepEqual(cell, { text: "Ha Long Bay Cruise · day(2026-12-04)", title: SUP });
  assert.equal(D.localizeText(`Moved to ${SUP}`, FMT, { names }), "Moved to Ha Long Bay Cruise · day(2026-12-04)");
  const rows = D.changeRows(null, { departure_id: SUP, nested: { departure_id: SUP } }, FMT, { names }).rows;
  for (const r of rows) {
    assert.match(r.after.text, /Ha Long Bay Cruise · day\(2026-12-04\)/, r.field);
    assert.doesNotMatch(r.after.text, /day\(day\(|· 2026-12-04/, r.field);
  }
});

test("instants, days, booleans, lists and nested objects", () => {
  assert.deepEqual(D.diffValueText("expires_at", "2026-12-03T00:12+00:00", FMT), {
    text: "at(2026-12-03T00:12+00:00)", title: "2026-12-03T00:12+00:00",
  });
  assert.equal(D.diffValueText("expires_at", "2026-12-03T00:12:05.123Z", FMT).text, "at(2026-12-03T00:12:05.123Z)");
  assert.equal(D.diffValueText("start_date", "2026-12-04", FMT).text, "day(2026-12-04)");
  assert.equal(D.diffValueText("active", false, FMT).text, "No");
  assert.equal(D.diffValueText("pax", 2, FMT).text, "2");
  assert.equal(D.diffValueText("x", null, FMT).text, "");
  assert.equal(D.diffValueText("tags", Array.from({ length: 12 }, (_, i) => i), FMT).text, "0, 1, 2, 3, 4, 5, 6, 7, 8, 9, +2");
  assert.equal(D.diffValueText("terms", { free_cancel_days: 30, kind: "net_rate" }, FMT).text, "Free cancel days: 30; Kind: Net rate");
  assert.equal(D.diffValueText("notes", "Call on 2026-12-04", FMT).text, "Call on day(2026-12-04)");
});

test("every value kind: empty sides, lists and pairs with gaps, long objects, other types", () => {
  assert.deepEqual(D.diffValueText("x", undefined, FMT), { text: "" });
  assert.deepEqual(D.diffValueText("x", "", FMT), { text: "" });
  assert.equal(D.diffValueText("active", true, FMT).text, "Yes");
  assert.equal(D.diffValueText("pax", 0, FMT).text, "0");
  assert.equal(D.diffValueText("tags", [], FMT).text, "");
  assert.equal(D.diffValueText("tags", ["Room 2", null, ""], FMT).text, "Room 2, —, —");
  assert.equal(D.diffValueText("terms", {}, FMT).text, "");
  assert.equal(D.diffValueText("terms", { note: null }, FMT).text, "Note: —");
  const wide = Object.fromEntries(Array.from({ length: 8 }, (_, i) => [`k${i}`, i]));
  assert.equal(D.diffValueText("terms", wide, FMT).text, "K0: 0; K1: 1; K2: 2; K3: 3; K4: 4; K5: 5; +2");
  assert.equal(D.diffValueText("rows", [{ pax: 2 }, [1, 2]], FMT).text, "Pax: 2, 1, 2");
  assert.equal(D.diffValueText("big", 12n, FMT).text, "12");
  assert.deepEqual(D.diffValueText("status", "on_trip", FMT), { text: "On trip", title: "on_trip" });
});

test("an update lists the changed fields and counts the rest; a create lists its fields", () => {
  const upd = D.changeRows({ status: "active", pax: 2, note: null }, { status: "released", pax: 2, note: null }, FMT);
  assert.deepEqual(upd.rows.map((r) => [r.label, r.before.text, r.after.text, r.changed]), [["Status", "Active", "Released", true]]);
  assert.equal(upd.unchanged, 2);
  const create = D.changeRows(null, { code: "TC-000042", pax: 2, notes: null, supplier_id: SUP }, FMT, { hide: ["supplier_id"] });
  assert.deepEqual(create.rows.map((r) => r.label), ["Code", "Pax"]);
  assert.equal(create.unchanged, 0);
  assert.deepEqual(D.changeRows("Old text", "New text", FMT).rows.map((r) => [r.label, r.before.text, r.after.text]), [["Value", "Old text", "New text"]]);
  assert.deepEqual(D.changeRows(null, undefined, FMT), { rows: [], unchanged: 0 });
  const del = D.changeRows({ code: "TC-000042", notes: null, pax: 0 }, null, FMT);
  assert.deepEqual(del.rows.map((r) => [r.label, r.before.text, r.after.text, r.changed]), [["Code", "TC-000042", "", true], ["Pax", "0", "", true]]);
  const added = D.changeRows({ pax: 2 }, { pax: 2, notes: "Late arrival" }, FMT, { hide: ["pax"] });
  assert.deepEqual(added.rows.map((r) => [r.label, r.before.text, r.after.text]), [["Notes", "", "Late arrival"]]);
  assert.equal(added.unchanged, 0);
  assert.equal(D.changeRows(2, 2, FMT).rows[0].changed, false);
});

test("localizeText rewrites stored values inside a sentence", () => {
  const names = { [SUP]: "Riverside Hotel Co" };
  assert.equal(
    D.localizeText("pre_departure -> on_trip (automatic: travel dates, 2026-12-01)", FMT),
    "Pre departure → On trip (automatic: travel dates, day(2026-12-01))",
  );
  assert.equal(D.localizeText("B2B hold of 1 lines until 2026-12-03T00:12+00:00", FMT), "B2B hold of 1 lines until at(2026-12-03T00:12+00:00)");
  assert.equal(D.localizeText(`Moved to ${SUP}`, FMT, { names }), "Moved to Riverside Hotel Co");
  assert.equal(D.localizeText("Mail first_name@example.test the price_setup.xlsx", FMT), "Mail first_name@example.test the price_setup.xlsx");
  assert.equal(D.localizeText("Starts 2026-02-30 at 10:00", FMT), "Starts 2026-02-30 at 10:00");
});

test("localizeText never leaves an id: unnamed UUIDs read Linked record, id fragments are dropped", () => {
  assert.equal(D.localizeText(`sales: ${OTHER} -> ${SUP}`, FMT, { names: { [SUP]: "Mai" } }), "sales: Linked record → Mai");
  assert.equal(D.localizeText("Created TC-000042 (B2B, confirmed) from hold 1e629798", FMT), "Created TC-000042 (B2B, confirmed) from hold");
  assert.equal(D.localizeText("Departure 07d2d49d… · Room", FMT), "Departure · Room");
  // Not fragments: a hex colour, a date-like number, a plain word, a UUID head, a longer code.
  for (const keep of ["Colour #1e629798", "Batch 20261204", "deadbeef", "TC-000042 V2", "Ref AB1E629798"]) {
    assert.equal(D.localizeText(keep, FMT), keep, keep);
  }
});

test("looksLikeId", () => {
  for (const id of [SUP, "1e629798", "hold 1e629798", "desk booking 1e629798", "07d2d49d…", "hold 12345678", `${SUP} 2026-12-04`]) {
    assert.ok(D.looksLikeId(id), id);
  }
  for (const label of ["TC-000042", "TC-000042 V2", "Riverside Hotel Co", "2026-12-04", "20261204", "Invoice 20261204", "deadbeef", "", null]) {
    assert.ok(!D.looksLikeId(label), String(label));
  }
});

test("ChangeDiff renders a labelled table with no UUID in its text", () => {
  const html = render(React.createElement(C.ChangeDiff, {
    before: { status: "pre_departure", supplier_id: SUP, pax: 2 },
    after: { status: "on_trip", supplier_id: OTHER, pax: 2 },
    names: { [SUP]: "Riverside Hotel Co" },
    testId: "diff",
  }));
  assert.match(html, /^<div data-testid="diff"/);
  assert.match(html, /<table aria-label="Changes"/);
  assert.equal((html.match(/<tr/g) ?? []).length, 3); // header + 2 changed rows
  const text = html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
  assert.match(text, /Status Pre departure On trip/);
  assert.match(text, /Supplier Riverside Hotel Co Linked record/);
  assert.match(text, /1 field did not change/);
  assert.doesNotMatch(text, UUID_IN);
  const none = render(React.createElement(C.ChangeDiff, { before: { a: 1 }, after: { a: 1 } }));
  assert.match(none, /No field changed/);
});
