// frontend/lib/aa1300Tabs.test.mjs — AA-1300: the three tabs of the Ecosystem status page (lib/opsStatusTabs.ts): which
// tab a link opens, what each tab asks, where a view change, a reset and a saved view leave the person, and the first
// attention rows of Now. Invented values only.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { resolveAdminRoute } from "./adminIa.ts";
import { nextViewQuery, parseView, resetViewQuery, RESET_VIEW } from "./opsStatus.ts";
import {
  STATUS_DEFAULT_QUERY, STATUS_TABS, appHealthQuery, firstRows, openedViewQuery, rowHealth, samePart, stayOnTab, tabOf, tabQuery, tabStatusQuery,
  wholeQueryAfter,
} from "./opsStatusTabs.ts";

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (p) => readFileSync(join(FRONTEND, p), "utf8");
const getter = (qs) => { const p = new URLSearchParams(qs); return (k) => p.get(k) ?? ""; };
const tab = (qs) => tabOf(getter(qs));

test("the open tab: named, else the tab of an old link's keys, else Now", () => {
  assert.equal(tab(""), "now");
  assert.equal(tab("range=6h&apps=cis&sev=sev1&st=open&sort=att:since:desc"), "now");
  for (const k of ["compare=1", "hide=traffic:cis", "ann=deploy", "chg=wave"]) assert.equal(tab(k), "trends", k);
  for (const k of ["svc=attention", "ev=sev1"]) assert.equal(tab(k), "reference", k);
  for (const k of ["q", "conn", "chg"]) assert.equal(tab(`sort=${k}:n:desc`), "trends", k);
  for (const k of ["svc", "ev"]) assert.equal(tab(`sort=att:since:desc,${k}:n:asc`), "reference", k);
  assert.equal(tab("tab=now&compare=1"), "now");
  assert.equal(tab("tab=reference&chg=wave"), "reference");
  assert.equal(tab("tab=zz&svc=attention"), "reference");
  assert.equal(tab("tab=zz"), "now");
});

test("an app row shows the worse of App health and the health check, and says when the check has no answer", () => {
  const row = (overall, state) => rowHealth({ overall: { status: overall }, health: state && { state, sampled_at: "" } });
  assert.deepEqual(row("healthy", "ok"), { status: "healthy", unsampled: null });
  assert.deepEqual(row("healthy", "down"), { status: "down", unsampled: null });
  assert.deepEqual(row("down", "degraded"), { status: "down", unsampled: null });
  assert.deepEqual(row("healthy", "no_sample"), { status: "healthy", unsampled: "no_sample" });
  assert.deepEqual(row("healthy", null), { status: "healthy", unsampled: null });
});

test("a tab click always names the tab and keeps the view", () => {
  assert.equal(tabQuery("range=6h", "trends"), "range=6h&tab=trends");
  assert.equal(tabQuery("compare=1&tab=trends", "now"), "compare=1&tab=now");
});

test("a change that empties an old link's keys leaves the person on the tab they are on", () => {
  const change = (search, c) => stayOnTab(search, nextViewQuery(search, c));
  assert.equal(tab(change("compare=1", { compare: false })), "trends");
  assert.equal(tab(change("svc=attention", { svc: "all" })), "reference");
  assert.equal(tab(stayOnTab("compare=1&range=6h", resetViewQuery("compare=1&range=6h"))), "trends");
  assert.equal(stayOnTab("svc=attention", resetViewQuery("svc=attention")), "tab=reference");
  // an explicit tab stays as it is, and Now keeps a clean address
  assert.equal(stayOnTab("tab=trends&compare=1", resetViewQuery("tab=trends&compare=1")), "tab=trends");
  assert.equal(change("", { range: "6h" }), "range=6h");
  assert.equal(stayOnTab("range=6h", resetViewQuery("range=6h")), "");
});

test("a saved view opens the tab of its own keys, whatever tab the person is on", () => {
  assert.equal(tab(openedViewQuery("tab=trends&compare=1", { sev: "sev1" })), "now");
  assert.equal(tab(openedViewQuery("tab=trends", { svc: "attention" })), "reference");
  assert.equal(tab(openedViewQuery("tab=now&other=keep", { compare: "1" })), "trends");
  assert.equal(openedViewQuery("tab=trends&other=keep", { range: "7d" }), "other=keep&range=7d");
  assert.ok(!("tab" in RESET_VIEW), "tab is not part of the view: the API refuses a saved view with an unknown key");
});

test("each tab asks for its own part, the range first; only Trends asks for the previous period", () => {
  const v = parseView(getter("range=6h&compare=1"));
  assert.equal(tabStatusQuery("now", v), "range=6h&part=now");
  assert.equal(tabStatusQuery("trends", v), "range=6h&compare=true&part=trends");
  assert.equal(tabStatusQuery("reference", v), "range=6h&part=reference");
});

test("Today and Now share one request, also when the URL still holds compare", () => {
  assert.equal(STATUS_DEFAULT_QUERY, "range=24h&part=now");
  assert.equal(tabStatusQuery("now", parseView(getter("tab=now&compare=1"))), STATUS_DEFAULT_QUERY);
  const today = read("app/admin/today/usePlatformStatus.ts");
  assert.match(today, /queryKey: \[STATUS_QUERY_KEY, STATUS_DEFAULT_QUERY\]/);
  assert.match(read("app/admin/overview/page.tsx"), /queryKey: \[STATUS_QUERY_KEY, q\]/);
});

test("only the same tab's answer stays on screen while the next one loads", () => {
  assert.equal(samePart("range=24h&part=now", "range=6h&part=now"), true);
  assert.equal(samePart("range=24h&part=now", "range=24h&part=trends"), false);
  assert.equal(samePart(undefined, "range=24h&part=now"), false);
});

test("an API that refuses the part is asked for everything; a refused range is not asked again", () => {
  assert.equal(wholeQueryAfter({ status: 422, code: null }, "range=6h&part=reference"), "range=6h");
  assert.equal(wholeQueryAfter({ status: 422, code: "bad_range" }, "range=custom&part=reference"), null);
  assert.equal(wholeQueryAfter({ status: 503, code: null }, "range=6h&part=reference"), null);
  assert.equal(wholeQueryAfter(undefined, "range=6h&part=reference"), null);
});

test("the App health drawer has its own URL key: opening and closing keep the view and the tab", () => {
  assert.equal(appHealthQuery("range=6h&apps=cis", "crm"), "range=6h&apps=cis&appHealth=crm");
  assert.equal(appHealthQuery("range=6h&appHealth=crm", "booking"), "range=6h&appHealth=booking");
  assert.equal(appHealthQuery("range=6h&appHealth=crm", ""), "range=6h");
  assert.equal(appHealthQuery("appHealth=crm", ""), "");
  assert.equal(tab("appHealth=booking"), "now");
  assert.equal(tab("compare=1&appHealth=booking"), "trends");
  assert.ok(!("appHealth" in RESET_VIEW), "not part of the view: the API refuses a saved view with an unknown key");
});

test("App health: the drawer is its only place (the old page answers a redirect), no table name, no private host name", () => {
  const dir = "app/admin/platform/apps";
  assert.match(read(`${dir}/_app/AppDrawer.tsx`), /<AppBody card=/);
  assert.equal(resolveAdminRoute("/admin/platform/apps"), "/admin/overview");
  assert.match(read(`${dir}/_app/AppDrawer.tsx`), /queryKey: \["platform-apps", id\]/);
  assert.match(read("app/admin/overview/_status/ReferenceTab.tsx"), /<FrontendsSection \/>/);
  assert.doesNotMatch(read(`${dir}/messages.ts`), /crm\.job|three web|Vercel/);
  assert.doesNotMatch(read(`${dir}/_app/AppBody.tsx`), /toLocaleString|en-US/);
  // the full worker id only behind the copy button
  assert.deepEqual(read(`${dir}/_app/CisBody.tsx`).match(/[\w={]+\{?w(orker)?\.worker_id\}/g), ["key={w.worker_id}", "copy={w.worker_id}"]);
});

test("the first attention rows: the setting's number, open ones first, in the list's order; no setting = all", () => {
  const row = (id, status = "open") => ({ id, status });
  const rows = [row("a", "snoozed"), row("b"), row("c"), row("d", "muted"), row("e")];
  const ids = (n) => firstRows(rows, n).map((r) => r.id);
  assert.deepEqual(ids(3), ["b", "c", "e"]);
  assert.deepEqual(ids(4), ["a", "b", "c", "e"]);
  assert.deepEqual(ids(undefined), ["a", "b", "c", "d", "e"]);
  assert.deepEqual(ids(5), ["a", "b", "c", "d", "e"]);
});

test("page wiring: one URL writer, controlled kit Tabs, one mounted tab, charts loaded on demand", () => {
  const page = read("app/admin/overview/page.tsx");
  assert.equal(page.match(/history\.replaceState\(/g).length, 1);
  assert.doesNotMatch(page, /urlParam=|setMany/);
  assert.match(page, /role="tabpanel"/);
  assert.match(page, /samePart\(prevQuery\?\.queryKey\[1\], q\)/);
  const trends = read("app/admin/overview/_status/TrendsTab.tsx");
  assert.match(trends, /dynamic\(\(\) => import\("\.\/Signals"\)/);
  for (const f of ["page.tsx", "_status/NowTab.tsx", "_status/ReferenceTab.tsx", "_status/TrendsTab.tsx"]) {
    assert.doesNotMatch(read(`app/admin/overview/${f}`), /from "(recharts|\.\/Signals|\.\/_status\/Signals)"/, f);
  }
  assert.match(read("app/admin/overview/_status/NowTab.tsx"), /limit=\{data\.thresholds\.status_now_items\?\.value\}/);
  assert.deepEqual([...STATUS_TABS], ["now", "trends", "reference"]);
});
