// frontend/lib/kitNeedsYouNow.test.mjs
// AA-1234 (root D5 "Today inbox") — the kit NeedsYouNow (app/_kit/core/needsYouNow.ts + NeedsYouNow.tsx), the KpiTile
// v2 additions (core/KpiTile.tsx), the kit link (core/KitLink.tsx) and formatNumber (core/format.ts).
// Run: npm run test:unit.
//
// Like kitLoadError.test.mjs, the core TS is transpiled into a temporary folder inside frontend/ (so react resolves)
// and rendered with react-dom/server. Checks:
//   1. the rules: band order and unknown bands, counts, watch and countsTowardTotal=false never in the total, empty
//      queues folded, an unavailable queue shown (never a 0), the sort (band, due, oldest, server order);
//   2. a zero is "all clear" only when every source answered; a missing source makes the total a floor;
//   3. due and age parts: a calendar day is due at the end of its day in the viewer's zone (the same rule for the sort
//      and the chip), "soon" within 24 h, no 7-day cut-off;
//   4. the component: fixed-height skeleton = the loaded body's min height (no layout shift), bands in order, watch
//      note, "Show N more", source chips with the checked-at time and a named Retry, the all clear vs "not an all
//      clear yet", the next-job link, the folded empty queues, one action link per row, no money in the kit text;
//   5. KpiTile v2: grouped numbers, delta tone and words, target with the edit link outside the tile link (no nested
//      link), the InfoTip button never inside a link (the info is the link's description), the sparkline and its
//      words, "not enough data" never a 0, the same structure loading and loaded (no layout shift: a hintless v1 tile
//      has no meta line in either state, `reserveHint` and `delta` keep it in both);
//   6. the KitLinkProvider's component is used for every kit link; Vietnamese catalogue complete; the gallery has the
//      entries the visual spec opens.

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
let N; // needsYouNow.ts
let C; // NeedsYouNow.tsx
let KT; // KpiTile.tsx
let KL; // KitLink.tsx
let F; // format.ts
let M; // needsYouNow.messages.ts
let I; // useI18n.ts
let L; // i18n.ts
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-needs-");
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
  const load = (n) => import(pathToFileURL(join(dir, n)).href);
  [N, C, KT, KL, F, M, I, L] = await Promise.all([
    load("needsYouNow.mjs"), load("NeedsYouNow.mjs"), load("KpiTile.mjs"), load("KitLink.mjs"), load("format.mjs"),
    load("needsYouNow.messages.mjs"), load("useI18n.mjs"), load("i18n.mjs"),
  ]);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
// 9 Oct 2026, 07:05 UTC (the gallery's fixed "now").
const NOW = Date.UTC(2026, 9, 9, 7, 5);
const go = "/x";

const item = (id, band, extra = {}) => ({ kind: "item", id, band, title: `Title ${id}`, action: { label: "Open it", href: `${go}/${id}` }, ...extra });
const queue = (id, band, count, extra = {}) => ({ kind: "queue", id, band, label: `Queue ${id}`, count, href: `${go}/${id}`, ...extra });
const ok = (id, extra = {}) => ({ id, label: id.toUpperCase(), state: "ok", checkedAt: "2026-10-09T07:04:00Z", ...extra });

// ── 1. rules ───────────────────────────────────────────────────────────────────────────────────────────────────────

test("bands: the display order, and an unknown band reads as waiting (a newer server never hides a row)", () => {
  assert.deepEqual([...N.NEEDS_BANDS], ["late", "due_today", "decide", "do", "waiting", "watch"]);
  assert.equal(N.bandOf({ band: "decide" }), "decide");
  assert.equal(N.bandOf({ band: "do" }), "do");
  assert.equal(N.bandOf({ band: "someday" }), "waiting");
  assert.equal(N.bandOf({ band: "late" }), "late");
});

test("counts: an item is one, a queue its count; unavailable and junk counts are 0; watch and opted-out queues never count", () => {
  assert.equal(N.rowCount(item("a", "late")), 1);
  assert.equal(N.rowCount(queue("q", "waiting", 312)), 312);
  assert.equal(N.rowCount(queue("q", "waiting", null, { available: false })), 0);
  assert.equal(N.rowCount(queue("q", "waiting", -4)), 0);
  assert.equal(N.rowCount(queue("q", "waiting", Number.NaN)), 0);
  assert.equal(N.countsToward(item("a", "watch")), false);
  assert.equal(N.countsToward(queue("q", "waiting", 5, { countsTowardTotal: false })), false);
  assert.equal(N.countsToward(queue("q", "late", 5)), true);
});

test("hasWork: items always, queues above zero, an unavailable queue too (it says so, never a 0)", () => {
  assert.equal(N.hasWork(item("a", "waiting")), true);
  assert.equal(N.hasWork(queue("q", "waiting", 0)), false);
  assert.equal(N.hasWork(queue("q", "waiting", 2)), true);
  assert.equal(N.hasWork(queue("q", "waiting", null, { available: false })), true);
});

test("sort: band, then the earliest due, then the oldest; ties keep the server's order", () => {
  const rows = [
    item("w-new", "waiting", { since: "2026-10-08T00:00:00Z" }),
    item("w-old", "waiting", { since: "2026-10-01T00:00:00Z" }),
    item("l-nodue", "late"),
    item("l-due", "late", { dueAt: "2026-10-05" }),
    item("tie-1", "watch"),
    item("tie-2", "watch"),
    item("d", "due_today", { dueAt: "2026-10-09T10:00:00Z" }),
  ];
  assert.deepEqual(N.sortRows(rows).map((r) => r.id), ["l-due", "l-nodue", "d", "w-old", "w-new", "tie-1", "tie-2"]);
});

test("sort and due chip share the day rule: a day-only row sorts at the end of its local day", () => {
  const instant = item("instant", "waiting", { dueAt: "2026-10-10T12:00:00Z" });
  const day = item("day", "waiting", { dueAt: "2026-10-10" });
  const expected = Date.UTC(2026, 9, 10, 12) <= dayEnd(2026, 10, 10) ? ["instant", "day"] : ["day", "instant"];
  assert.deepEqual(N.sortRows([day, instant]).map((r) => r.id), expected);
  assert.deepEqual(N.sortRows([instant, day]).map((r) => r.id), expected);
});

test("split: bands with work only, in order; empty queues apart; the input is not mutated", () => {
  const rows = [queue("empty", "waiting", 0), item("w", "waiting"), queue("held", "watch", 3), item("l", "late")];
  const copy = JSON.stringify(rows);
  const { bands, empty } = N.splitNeeds(rows);
  assert.deepEqual(bands.map((b) => b.band), ["late", "waiting", "watch"]);
  assert.deepEqual(empty.map((q) => q.id), ["empty"]);
  assert.equal(JSON.stringify(rows), copy);
});

// ── 2. totals and trust ────────────────────────────────────────────────────────────────────────────────────────────

test("total: late + due today + waiting, never watch; late counted apart", () => {
  const rows = [item("l", "late"), queue("q", "late", 2), queue("w", "waiting", 312), queue("h", "watch", 14),
    queue("p", "waiting", 9, { countsTowardTotal: false })];
  const s = N.needsTotal(rows, [ok("cis")]);
  assert.equal(s.total, 315);
  assert.equal(s.late, 3);
  assert.equal(s.complete, true);
  assert.equal(s.allClear, false);
});

test("a zero is all clear only when every source answered", () => {
  assert.equal(N.needsTotal([], []).allClear, true, "one implicit source that answered");
  assert.equal(N.needsTotal([], [ok("cis"), ok("booking")]).allClear, true);
  const failed = N.needsTotal([], [ok("cis"), { id: "booking", label: "Booking", state: "error" }]);
  assert.equal(failed.allClear, false);
  assert.deepEqual(failed.failed, ["Booking"]);
  const pending = N.needsTotal([queue("h", "watch", 5)], [{ id: "cis", label: "CIS", state: "loading" }]);
  assert.equal(pending.allClear, false);
  assert.deepEqual(pending.pending, ["CIS"]);
});

// ── 3. time parts ──────────────────────────────────────────────────────────────────────────────────────────────────

test("durations: minutes (at least 1), hours, days with no 7-day cut-off", () => {
  assert.deepEqual(N.durationParts(10_000), { unit: "min", n: 1 });
  assert.deepEqual(N.durationParts(3 * 3600_000 + 5), { unit: "h", n: 3 });
  assert.deepEqual(N.durationParts(40 * 86400_000), { unit: "d", n: 40 });
  assert.deepEqual(N.durationParts(-5), { unit: "min", n: 1 });
});

/** End of a calendar day in the zone the test runs in (the viewer's zone in a browser). */
const dayEnd = (y, m, d) => new Date(y, m - 1, d, 23, 59, 59, 999).getTime();

test("due: a calendar day is late only after its day; within 24 h is soon; later is a day; junk is null", () => {
  assert.equal(N.dueInstant("2026-10-07"), dayEnd(2026, 10, 7), "a day is due at its local end");
  assert.equal(N.dueInstant("2026-10-09T05:00:00Z"), Date.UTC(2026, 9, 9, 5));
  assert.equal(N.dueInstant("nonsense"), null);
  assert.deepEqual(N.dueParts("2026-10-07", NOW), { kind: "late", by: N.durationParts(NOW - dayEnd(2026, 10, 7)) });
  assert.equal(N.dueParts("2026-10-09", NOW).kind, "later", "today's day is not late during the day");
  assert.equal(N.dueParts("2026-10-09T05:00:00Z", NOW).kind, "late");
  assert.deepEqual(N.dueParts("2026-10-09T05:00:00Z", NOW).by, { unit: "h", n: 2 });
  assert.equal(N.dueParts("2026-10-09T17:00:00Z", NOW).kind, "soon");
  assert.equal(N.dueParts("2026-10-12T17:00:00Z", NOW).kind, "later");
  assert.equal(N.dueParts("nonsense", NOW), null);
  assert.equal(N.dueParts(null, NOW), null);
  assert.deepEqual(N.ageParts("2026-10-06T07:05:00Z", NOW), { unit: "d", n: 3 });
  assert.equal(N.ageParts(undefined, NOW), null);
});

test("formatNumber: grouped digits per UI language, capped decimals, signed deltas, junk is a dash", () => {
  assert.equal(F.formatNumber(4859), "4,859");
  assert.equal(F.formatNumber(4859, "vi"), "4.859");
  assert.equal(F.formatNumber(2.456), "2.46");
  assert.equal(F.formatNumber(2.456, "en", { maxDecimals: 0 }), "2");
  assert.equal(F.formatNumber(37, "en", { signed: true }), "+37");
  assert.equal(F.formatNumber(-12.5, "en", { signed: true, maxDecimals: 1 }), "-12.5");
  assert.equal(F.formatNumber(0, "en", { signed: true }), "0");
  assert.equal(F.formatNumber(null), "—");
  assert.equal(F.formatNumber("x"), "—");
});

// ── 4. the component ───────────────────────────────────────────────────────────────────────────────────────────────

function heightOf(html, attr, prop) {
  const re = new RegExp(`${attr}[^>]*style="[^"]*${prop}:(\\d+)px`);
  const m = re.exec(html);
  return m ? Number(m[1]) : null;
}

test("loading: a fixed-height skeleton exactly as tall as the room the loaded body keeps (no layout shift)", () => {
  const loading = render(h(C.NeedsYouNow, { rows: undefined, now: NOW, reserveRows: 4 }));
  assert.match(loading, /aria-busy="true"/);
  assert.match(loading, /role="status" aria-label="Loading what needs you"/);
  const skel = heightOf(loading, "data-kit-needs-skeleton=\"\"", "height");
  const loaded = render(h(C.NeedsYouNow, { rows: [], now: NOW, reserveRows: 4 }));
  const body = heightOf(loaded, "data-kit-needs-body=\"\"", "min-height");
  assert.ok(skel && skel > 4 * C.NEEDS_ROW_HEIGHT, `skeleton height ${skel}`);
  assert.equal(body, skel);
  assert.equal((loading.match(/data-kit-needs-row/g) ?? []).length, 0);
});

test("bands in order with their rows, the watch note, Show N more, one action link per row", () => {
  const rows = [
    queue("held", "watch", 14, { countsTowardTotal: false }),
    ...[1, 2, 3, 4].map((i) => item(`w${i}`, "waiting", { since: `2026-10-0${i}T00:00:00Z` })),
    item("late1", "late", { dueAt: "2026-10-07", type: "Supplier bill", reason: "Payment date passed" }),
  ];
  const html = render(h(C.NeedsYouNow, { rows, now: NOW, perBand: 3 }));
  const order = [...html.matchAll(/data-kit-needs-band="([a-z_]+)"/g)].map((m) => m[1]);
  assert.deepEqual(order, ["late", "waiting", "watch"]);
  assert.ok(html.includes("Not counted in the total"));
  assert.ok(html.includes("Show 1 more"), "a band folds past perBand");
  assert.equal((html.match(/data-kit-needs-row="item"/g) ?? []).length, 4, "1 late + 3 of the 4 waiting");
  assert.match(html, /href="\/x\/late1"[^>]*data-testid="kit-needs-action-late1"|data-testid="kit-needs-action-late1"[^>]*href="\/x\/late1"/);
  assert.ok(html.includes("Supplier bill · </span>Title late1") || html.includes("Supplier bill<!-- --> · </span>"));
  assert.match(html, /\d+ (d|h) late/);
  assert.ok(html.includes("waiting"));
  assert.ok(html.includes("5 waiting on you · 1 late"), html.match(/kit-needs-summary"[^>]*>([^<]*)/)?.[1]);
  assert.match(html, /<h2 [^>]*>Needs you now/, "the block heading is h2 by default");
  assert.equal((html.match(/<h3 /g) ?? []).length, 3, "one h3 per band");
  const more = html.match(/<button[^>]*data-testid="kit-needs-more-waiting"[^>]*>/)?.[0] ?? "";
  const controls = more.match(/aria-controls="([^"]+)"/)?.[1];
  assert.ok(controls && html.includes(`<ul id="${controls}"`), "Show N more controls the band's list");
  assert.ok(!/\$|USD|VND/.test(html.replace(/data-[a-z-]+="[^"]*"/g, "")), "the kit adds no money");
});

test("queue row: the count, the oldest age, the queue's own action; unavailable says so, never 0", () => {
  const html = render(h(C.NeedsYouNow, {
    rows: [queue("covers", "waiting", 312, { oldestAt: "2026-09-30T07:05:00Z", actionLabel: "Open the oldest" }),
      queue("gone", "waiting", null, { available: false })],
    now: NOW,
  }));
  assert.ok(html.includes("312 waiting · oldest 9 d"));
  assert.ok(html.includes(">Open the oldest<"));
  assert.ok(html.includes("Not available yet"));
  assert.ok(html.includes(">Open<"), "the default action label");
  assert.match(html, /aria-label="Open the oldest: Queue covers"|aria-label="Open the oldest: [^"]+"/);
  assert.match(html, /aria-label="Open: [^"]+"[^>]*title="Open"/, "each action names its row; the label is the title");
  assert.match(html, /data-kit-needs-band-count="312"/, "the band count is the items, not the rows");
  assert.ok(html.includes('title="312 items in this band"'));
});

test("headingLevel: the block and band headings move down together under an existing h2", () => {
  const html = render(h(C.NeedsYouNow, { rows: [item("a", "late")], now: NOW, headingLevel: 3 }));
  assert.match(html, /<h3 [^>]*>Needs you now/);
  assert.match(html, /<h4 [^>]*>.*Late/);
  assert.ok(!/<h2 /.test(html));
});

test("a zero with watch rows still shown is not called an all clear", () => {
  const html = render(h(C.NeedsYouNow, { rows: [queue("held", "watch", 14), queue("p", "waiting", 3, { countsTowardTotal: false })], now: NOW }));
  assert.ok(!html.includes("All clear"), html.match(/kit-needs-summary"[^>]*>([^<]*)/)?.[1]);
  assert.ok(html.includes("Nothing counted is waiting on you. The rows below are shown but not in the total."));
});

test("sources: checked-at chips, a failed source with its last time and a named Retry; the total becomes a floor", () => {
  const html = render(h(C.NeedsYouNow, {
    rows: [item("a", "waiting")],
    now: NOW,
    sources: [ok("cis"), { id: "booking", label: "Booking", state: "error", checkedAt: "2026-10-09T06:40:00Z", onRetry: () => {} },
      { id: "partner", label: "Partner", state: "loading" }],
  }));
  assert.match(html, /aria-label="Where these rows come from"/);
  assert.ok(html.includes("CIS · checked"));
  assert.ok(html.includes("Booking · could not refresh, last checked"));
  assert.ok(html.includes("Partner · checking…"));
  assert.match(html, /<time dateTime="2026-10-09T06:40:00Z"/);
  assert.match(html, /aria-label="Retry Booking"/);
  assert.ok(html.includes("At least 1 waiting on you"));
  assert.ok(html.includes("Booking did not answer, so the total may be higher."));
  assert.ok(html.includes(">1+<"), "the header badge marks the floor");
});

test("clock: one app formatter writes every source chip's checked-at time (AA-1459: the server and browser zones differed)", () => {
  const seen = [];
  const clock = (iso, now) => {
    seen.push([iso, now]);
    return `T<${iso}>`;
  };
  const html = render(h(C.NeedsYouNow, {
    rows: [item("a", "waiting")], now: NOW, clock,
    sources: [ok("crm"), ok("studio"), { id: "partner", label: "Partner", state: "loading", checkedAt: "2026-10-09T06:00:00Z" }],
  }));
  assert.equal((html.match(/T&lt;2026-10-09T07:04:00Z&gt;/g) ?? []).length, 2, "both answered chips print the formatter's text");
  assert.deepEqual(seen, [["2026-10-09T07:04:00Z", NOW], ["2026-10-09T07:04:00Z", NOW]], "a loading chip shows no time");
  assert.ok(!html.includes("T&lt;2026-10-09T06:00:00Z&gt;"));
});

test("all clear only when every source answered; otherwise 'not an all clear yet'; the next job either way", () => {
  const next = { label: "Content has 25 tasks waiting", href: "/admin/supply-content" };
  const clear = render(h(C.NeedsYouNow, { rows: [], now: NOW, sources: [ok("cis"), ok("booking")], nextJob: next }));
  assert.match(clear, /data-kit-needs-empty="all-clear"/);
  assert.ok(clear.includes("All clear: nothing is waiting on you."));
  assert.match(clear, /href="\/admin\/supply-content"[^>]*>Next: Content has 25 tasks waiting/);
  const unsure = render(h(C.NeedsYouNow, {
    rows: [], now: NOW, sources: [ok("cis"), { id: "booking", label: "Booking", state: "error" }], nextJob: next,
  }));
  assert.match(unsure, /data-kit-needs-empty="unconfirmed"/);
  assert.ok(!unsure.includes("All clear"), "a missing source never gives an all clear");
  assert.ok(unsure.includes("Booking · did not answer"));
  assert.ok(unsure.includes("Nothing from the sources that answered; Booking did not answer."), "no 'At least 0'");
  assert.ok(!unsure.includes("At least 0"));
  assert.ok(unsure.includes("Next: Content has 25 tasks waiting"));
});

test("queues with nothing waiting fold into one closed line with aria-expanded", () => {
  const html = render(h(C.NeedsYouNow, { rows: [item("a", "waiting"), queue("s", "waiting", 0), queue("e", "waiting", 0)], now: NOW }));
  assert.match(html, /aria-expanded="false"[^>]*data-testid="kit-needs-empty-toggle"|data-testid="kit-needs-empty-toggle"[^>]*aria-expanded="false"/);
  assert.ok(html.includes("Nothing waiting in 2 queues"));
  assert.ok(!html.includes("kit-needs-empty-s"), "closed: the list is not rendered");
});

test("due chips: late in red words, a clock time within a day, a day later on", () => {
  const late = render(h(C.DueChip, { dueAt: "2026-10-09T05:00:00Z", now: NOW }));
  assert.ok(late.includes("2 h late"));
  const soon = render(h(C.DueChip, { dueAt: "2026-10-09T08:05:00Z", now: NOW }));
  assert.match(soon, /due \d{2}:\d{2}/);
  // 23 h ahead lands on the next local day in every zone where NOW + 23 h crosses midnight; assert the wording only
  // when it does, so the test holds in any TZ.
  const next = Date.UTC(2026, 9, 10, 6, 5);
  const crosses = new Date(NOW).toDateString() !== new Date(next).toDateString();
  const tomorrow = render(h(C.DueChip, { dueAt: new Date(next).toISOString(), now: NOW }));
  assert.equal(tomorrow.includes("due tomorrow "), crosses, tomorrow);
  const later = render(h(C.DueChip, { dueAt: "2026-10-20", now: NOW }));
  assert.ok(later.includes("due 20 Oct 2026"));
  assert.equal(render(h(C.DueChip, { dueAt: null, now: NOW })), "");
});

// ── 5. KpiTile v2 ──────────────────────────────────────────────────────────────────────────────────────────────────

test("v1 call sites render as before: no link, no meta line without a hint, a string value as given", () => {
  const html = render(h(KT.KpiTile, { label: "Bookings", value: "128" }));
  assert.ok(!html.includes("<a"));
  assert.ok(!html.includes("data-kit-kpi-meta"));
  assert.ok(html.includes(">128<"));
  const withInfo = render(h(KT.KpiTile, { label: "Bookings", value: "128", info: "Where from" }));
  assert.ok(withInfo.includes("<button"), "the InfoTip stays a button without href");
});

test("a number value is grouped, with its unit; decimals capped", () => {
  assert.ok(render(h(KT.KpiTile, { label: "Live tours", value: 4859 })).includes(">4,859<"));
  assert.ok(render(h(KT.KpiTile, { label: "Lead", value: 2.44, unit: "d", decimals: 1 })).includes(">2.4 d<"));
  assert.ok(render(h(KT.KpiTile, { label: "Share", value: 97, unit: "%" })).includes(">97%<"));
});

test("href: the number is a link titled with info; the InfoTip button is not inside it; the edit-target link is outside it", () => {
  const html = render(h(KT.KpiTile, {
    label: "Live tours", value: 4859, href: "/admin/tours", info: "Live tours on the catalogue", testId: "k",
    target: { value: 5000, editHref: "/admin/platform/settings#targets" },
  }));
  assert.match(html, /<a href="\/admin\/tours" title="Live tours on the catalogue"/);
  assert.ok(!html.includes("<button"), "no button nested in the link");
  const firstClose = html.indexOf("</a>");
  const secondOpen = html.indexOf("<a", html.indexOf("<a") + 2);
  assert.ok(secondOpen > firstClose, "the edit-target link comes after the tile link closes (no nested links)");
  assert.ok(html.includes("Target 5,000 · 97% of target"));
  assert.match(html, /href="\/admin\/platform\/settings#targets"[^>]*>Edit target</);
  const noEdit = render(h(KT.KpiTile, { label: "x", value: 1, target: { value: 10 } }));
  assert.ok(!noEdit.includes("Edit target"), "no edit link without editHref (the person may not change it)");
});

test("delta: tone by the good direction, the direction in words for a screen reader, signed number", () => {
  assert.equal(KT.deltaTone({ value: 37 }), "success");
  assert.equal(KT.deltaTone({ value: -3 }), "danger");
  assert.equal(KT.deltaTone({ value: -3, good: "down" }), "success");
  assert.equal(KT.deltaTone({ value: 5, good: "none" }), "neutral");
  assert.equal(KT.deltaTone({ value: 0 }), "neutral");
  const html = render(h(KT.KpiTile, { label: "Lead", value: 2.4, delta: { value: -12.5, percent: true, good: "down", label: "vs last week" } }));
  assert.match(html, /data-kit-kpi-delta="success"/);
  assert.ok(html.includes(">down </span>-12.5%"), html.match(/data-kit-kpi-delta[^]*?<\/span><\/span>/)?.[0]);
  assert.ok(html.includes("vs last week"));
});

test("sparkline: points spread over the box; fewer than 2 draw nothing; a hidden sentence for a screen reader", () => {
  assert.deepEqual(KT.sparkPoints([1]), []);
  const pts = KT.sparkPoints([0, 10], 24);
  assert.deepEqual(pts, [[0, 22], [100, 2]]);
  assert.deepEqual(KT.sparkPoints([5, 5], 24).map((p) => p[1]), [12, 12], "a flat line sits in the middle");
  const html = render(h(KT.KpiTile, { label: "Live tours", value: 4859, trend: [4610, 4700, 4859] }));
  // AA-1232: the kit Sparkline: the drawing is hidden and never a tab stop, the words are a visually hidden sentence.
  assert.match(html, /<div data-kit-kpi-spark=""><span data-kit-sparkline=""/);
  assert.match(html, /<svg aria-hidden="true" focusable="false"/);
  assert.doesNotMatch(html, /role="img"/);
  assert.match(html, />Trend over 3 points, from 4,610 to 4,859<\/span>/);
});

test("not enough data: a dash and the words, never a 0, no delta and no percent of target", () => {
  const html = render(h(KT.KpiTile, {
    label: "Gross margin", value: 0, notEnoughData: true, delta: { value: 3 }, target: { value: 18 }, unit: "%",
  }));
  assert.ok(html.includes(">—<"));
  assert.ok(html.includes("Not enough data yet"));
  assert.ok(!html.includes("data-kit-kpi-delta"));
  assert.ok(!html.includes("of target"));
  assert.ok(render(h(KT.KpiTile, { label: "m", value: null, notEnoughData: "No supplier costs recorded yet" }))
    .includes("No supplier costs recorded yet"));
});

/** The structure of a tile: its data-kit-* markers and the tags, without text, values or skeleton bars. */
function shape(html) {
  return [...html.matchAll(/data-kit-kpi(?:-[a-z]+)?="[^"]*"/g)].map((m) => m[0].replace(/=".*"/, ""))
    .filter((a) => a !== "data-kit-kpi-value").join(" ");
}

test("no layout shift: a hintless v1 tile has the same structure loading and loaded (no meta line in either)", () => {
  for (const size of ["md", "sm"]) {
    const loading = render(h(KT.KpiTile, { label: "Bookings", value: undefined, size }));
    const loaded = render(h(KT.KpiTile, { label: "Bookings", value: "128", size }));
    assert.ok(!loading.includes("data-kit-kpi-meta"), "a hintless loading tile draws no meta line (v1)");
    assert.equal(shape(loading), shape(loaded), size);
  }
  const hintLoading = render(h(KT.KpiTile, { label: "Bookings", value: undefined, hint: "since Monday" }));
  const hintLoaded = render(h(KT.KpiTile, { label: "Bookings", value: 12, hint: "since Monday" }));
  assert.equal(shape(hintLoading), shape(hintLoaded));
  assert.ok(hintLoading.includes("since Monday"), "a hint is shown as given while loading, as v1 did");
});

test("reserveHint and delta keep the meta line in both states; trend null keeps the sparkline room", () => {
  const reservedLoading = render(h(KT.KpiTile, { label: "x", value: undefined, reserveHint: true }));
  const reservedLoaded = render(h(KT.KpiTile, { label: "x", value: 3, reserveHint: true }));
  assert.match(reservedLoading, /data-kit-kpi-meta=""/);
  assert.equal(shape(reservedLoading), shape(reservedLoaded));
  const deltaLoading = render(h(KT.KpiTile, { label: "x", value: undefined, delta: { value: 3 } }));
  const deltaLoaded = render(h(KT.KpiTile, { label: "x", value: 9, delta: { value: 3 } }));
  assert.match(deltaLoading, /data-kit-kpi-meta=""/);
  assert.match(deltaLoaded, /data-kit-kpi-meta=""/);
  const noData = render(h(KT.KpiTile, { label: "x", value: null, notEnoughData: true, reserveHint: true }));
  assert.equal(shape(reservedLoading), shape(noData).replace(" data-kit-kpi-nodata", ""));
  const spark = render(h(KT.KpiTile, { label: "Live tours", value: undefined, trend: null }));
  assert.match(spark, /height:24px/);
  assert.match(spark, /role="status"/);
});

test("with href the info is the link's description (aria-describedby on a hidden node) and its title", () => {
  const html = render(h(KT.KpiTile, { label: "x", value: 1, href: "/y", info: "Counted from the live catalogue" }));
  const id = html.match(/aria-describedby="([^"]+)"/)?.[1];
  assert.ok(id, html);
  assert.match(html, new RegExp(`<span id="${id.replace(/[^\w-]/g, (c) => `\\${c}`)}" hidden="" data-kit-kpi-info="">Counted from the live catalogue</span>`));
  assert.match(html, /title="Counted from the live catalogue"/);
});

// ── 6. link provider, catalogue, gallery ───────────────────────────────────────────────────────────────────────────

test("KitLinkProvider: every kit link renders the app's component; linkAs wins for one block", () => {
  const Mine = (p) => h("a", { ...p, "data-mine": "1" }, p.children);
  const Other = (p) => h("a", { ...p, "data-other": "1" }, p.children);
  const html = render(h(KL.KitLinkProvider, { component: Mine },
    h(C.NeedsYouNow, { rows: [item("a", "late")], now: NOW }),
    h(KT.KpiTile, { label: "x", value: 1, href: "/y" }),
    h(KT.KpiTile, { label: "x", value: 1, href: "/z", linkAs: Other })));
  assert.equal((html.match(/data-mine="1"/g) ?? []).length, 2);
  assert.equal((html.match(/data-other="1"/g) ?? []).length, 1);
});

test("Vietnamese: the catalogue is complete and the component speaks it inside a vi provider", () => {
  assert.deepEqual(L.missingTranslations(M.NEEDS_MESSAGES), []);
  const store = L.createLangStore({ cookieName: "kit_needs_test" });
  const html = render(h(I.I18nProvider, { store, initialLang: "vi" },
    h(C.NeedsYouNow, { rows: [item("a", "late", { dueAt: "2026-10-05T07:05:00Z" })], now: NOW })));
  assert.ok(html.includes("Việc cần bạn"));
  assert.ok(html.includes("trễ 4 ngày"));
  assert.ok(render(h(I.I18nProvider, { store, initialLang: "vi" }, h(KT.KpiTile, { label: "x", value: 4859 }))).includes(">4.859<"));
});

test("the gallery shows both entries the visual spec opens, and the barrel exports the new parts", () => {
  const gallery = readFileSync(join(CORE, "KitGallery.tsx"), "utf8");
  for (const id of ['id="kpi-v2"', 'id="needs-you-now"', '"kit-gallery-needs-loading"', '"kit-gallery-needs-clear"',
    '"kit-gallery-needs-full"', '"kit-gallery-needs-unconfirmed"']) {
    assert.ok(gallery.includes(id), id);
  }
  const barrel = readFileSync(join(CORE, "..", "index.ts"), "utf8");
  for (const name of ["NeedsYouNow", "KitLinkProvider", "needsTotal", "formatNumber", "NEEDS_MESSAGES"]) {
    assert.match(barrel, new RegExp(`\\b${name}\\b`), name);
  }
});

// ── 6. S308 visual refresh v2: the KPI tile treatment ─────────────────────────────────────────────────────────────

test("v2 tile: Poppins 600 tabular value at TYPE.metric, a 3px tone edge on top, card elevation", () => {
  const html = render(h(KT.KpiTile, { label: "Bookings", value: 12 }));
  const value = html.match(/data-kit-kpi-value="" style="([^"]*)"/)[1];
  assert.match(value, /font-family:var\(--font-poppins/);
  assert.match(value, /font-size:var\(--aa-type-metric\)/);
  assert.match(value, /font-variant-numeric:tabular-nums/);
  assert.match(html, /border-top:3px solid var\(--aa-accent\)/, "no tone: the accent edge (a tenant's on its pages)");
  assert.match(html, /box-shadow:var\(--aa-elev-1\)/);
  assert.match(render(h(KT.KpiTile, { label: "Late", value: 3, valueTone: "danger" })), /border-top:3px solid var\(--aa-danger-solid\)/,
    "valueTone is the default tone");
  assert.match(render(h(KT.KpiTile, { label: "Due", value: 3, tone: "warning", valueTone: "danger" })),
    /border-top:3px solid var\(--aa-warning-solid\)/, "tone wins over valueTone");
});

test("v2 tile: the icon sits in a tile tinted in the tone, before the label", () => {
  const html = render(h(KT.KpiTile, { label: "Collected", value: 9, tone: "success", icon: h("svg", { id: "i" }) }));
  const at = html.indexOf('data-kit-kpi-icon="success"');
  assert.ok(at > 0 && at < html.indexOf(">Collected<"), "icon tile first");
  assert.match(html, /data-kit-kpi-icon="success" style="[^"]*background:var\(--aa-green-soft\)[^"]*border:1px solid var\(--aa-success-border\)/);
  assert.equal(KT.kpiTone({}), "accent");
});
