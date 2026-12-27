// frontend/lib/kitPropose.test.mjs
// AA-1241 (S300 UI audit P2-08, Booking batch B5 P1, decision D4) — the kit propose / approve pattern:
// core/ProposeDrawer.tsx and core/PendingBand.tsx. Like kitRoleGate.test.mjs, the core TSX is transpiled into a
// temporary folder inside frontend/ and rendered with react-dom/server. Checks:
//   1. the pure rules: who sees Submit (gate, read-only session), when Submit is off (busy, required reason, required
//      approver), the approver options, the band fold and which actions a row offers;
//   2. ProposeDrawer: title, object band, intro, fields, "What changes" (ChangeDiff of `change` + the page's preview),
//      the reason field, the approver select or the "who can approve" line, the fixed footer; nothing when closed;
//   3. the safe-write layer: a read-only session and a locked or pending gate hide Submit; a locked gate shows its note;
//   4. PendingBand: nothing when empty; one row per proposal with who / when / reason / who it waits for; Withdraw only
//      for the maker, Approve / Reject only for a second person who may decide and only when wired (Reject apart from
//      Approve with `canReject`, the maker's own Approve with `selfApprove`); the confirm's reason fields take the app's
//      limit (`reasons`); the fold; a read-only session hides the actions;
//   5. Vietnamese text and the barrel exports;
//   6. the kit Drawer gives Escape to the top dialog only (a ProposeDrawer opened over another drawer).
// Run: npm run test:unit.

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
let P; // ProposeDrawer module
let D; // Drawer module
let B; // PendingBand module
let R; // ReadOnly module
let I; // useI18n module
let PM; // propose.messages module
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
  P = await import(pathToFileURL(join(dir, "ProposeDrawer.mjs")).href);
  B = await import(pathToFileURL(join(dir, "PendingBand.mjs")).href);
  D = await import(pathToFileURL(join(dir, "Drawer.mjs")).href);
  R = await import(pathToFileURL(join(dir, "ReadOnly.mjs")).href);
  I = await import(pathToFileURL(join(dir, "useI18n.mjs")).href);
  PM = await import(pathToFileURL(join(dir, "propose.messages.mjs")).href);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
const NOOP = () => {};

// ── pure rules ──────────────────────────────────────────────────────────────────────────────────────────────────

test("proposeWritable: no gate = writable, a gate only when allowed, never in a read-only session", () => {
  assert.equal(P.proposeWritable(undefined, false), true);
  assert.equal(P.proposeWritable(undefined, true), false);
  assert.equal(P.proposeWritable({ allowed: true, role: "a pricing manager" }, false), true);
  assert.equal(P.proposeWritable({ allowed: true, role: "a pricing manager" }, true), false);
  assert.equal(P.proposeWritable({ allowed: false, role: "a pricing manager" }, false), false);
  assert.equal(P.proposeWritable({ allowed: null, role: "a pricing manager" }, false), false);
});

test("proposeBlocked: busy, an empty required reason and a missing required approver block Submit", () => {
  const base = { busy: false, reason: { required: true }, text: "Supplier rates rose", approverRequired: false, approver: "" };
  assert.equal(P.proposeBlocked(base), false);
  assert.equal(P.proposeBlocked({ ...base, busy: true }), true);
  assert.equal(P.proposeBlocked({ ...base, text: "   " }), true);
  assert.equal(P.proposeBlocked({ ...base, reason: { required: false }, text: "" }), false);
  assert.equal(P.proposeBlocked({ ...base, reason: false, text: "" }), false);
  assert.equal(P.proposeBlocked({ ...base, approverRequired: true }), true);
  assert.equal(P.proposeBlocked({ ...base, approverRequired: true, approver: "a" }), false);
});

test("approverOptions: 'anyone' first unless one is required; disabled people stay disabled", () => {
  const list = [{ value: "a", label: "Ilse Varga" }, { value: "b", label: "Tomas Reyes", disabled: true }];
  assert.deepEqual(P.approverOptions(list, false, "Anyone").map((o) => o.value), ["", "a", "b"]);
  assert.deepEqual(P.approverOptions(list, true, "Anyone").map((o) => o.value), ["a", "b"]);
  assert.equal(P.approverOptions(list, true, "Anyone")[1].disabled, true);
});

test("visiblePending folds after max rows unless expanded", () => {
  const rows = [1, 2, 3, 4, 5];
  assert.deepEqual(B.visiblePending(rows, 3, false), [1, 2, 3]);
  assert.deepEqual(B.visiblePending(rows, 3, true), rows);
  assert.deepEqual(B.visiblePending(rows.slice(0, 3), 3, false), [1, 2, 3]);
});

test("pendingActions: Withdraw for the maker, Approve / Reject for a second person who may decide, only when wired", () => {
  const all = { withdraw: true, approve: true, reject: true };
  assert.deepEqual(B.pendingActions({ mine: true }, all), { withdraw: true, approve: false, reject: false });
  // the maker never decides their own proposal, even if a flag says they may
  assert.deepEqual(B.pendingActions({ mine: true, canApprove: true }, all), { withdraw: true, approve: false, reject: false });
  assert.deepEqual(B.pendingActions({ canApprove: true }, all), { withdraw: false, approve: true, reject: true });
  assert.deepEqual(B.pendingActions({}, all), { withdraw: false, approve: false, reject: false });
  assert.deepEqual(B.pendingActions({ canApprove: true }, { withdraw: true, approve: true, reject: false }),
    { withdraw: false, approve: true, reject: false });
});

test("pendingActions: canReject apart from canApprove (a row the API still rejects but no longer approves)", () => {
  const all = { withdraw: true, approve: true, reject: true };
  // a day passed: the API refuses Approve (409) but takes Reject: the band offers Reject only
  assert.deepEqual(B.pendingActions({ canApprove: false, canReject: true }, all), { withdraw: false, approve: false, reject: true });
  assert.deepEqual(B.pendingActions({ canApprove: true, canReject: false }, all), { withdraw: false, approve: true, reject: false });
  // without canReject, Reject follows canApprove
  assert.deepEqual(B.pendingActions({ canApprove: true }, all), { withdraw: false, approve: true, reject: true });
  // the maker never rejects their own proposal
  assert.deepEqual(B.pendingActions({ mine: true, canReject: true }, all), { withdraw: true, approve: false, reject: false });
});

test("pendingActions: selfApprove offers Approve on the viewer's own row, never Reject", () => {
  const all = { withdraw: true, approve: true, reject: true };
  assert.deepEqual(B.pendingActions({ mine: true, canApprove: true, selfApprove: true }, all), { withdraw: true, approve: true, reject: false });
  // selfApprove without the API's canApprove offers nothing more
  assert.deepEqual(B.pendingActions({ mine: true, selfApprove: true }, all), { withdraw: true, approve: false, reject: false });
});

test("pendingConfirm: the reason fields take the app's limit and words; Withdraw asks only when the app wants one", () => {
  const tr = (key, ...a) => { const v = PM.PROPOSE_MESSAGES.en[key]; return typeof v === "function" ? v(...a) : v; };
  const rej = B.pendingConfirm("reject", tr, { reasons: { reject: { maxLength: 300 } } });
  assert.deepEqual(rej.reason, { label: "Why it is rejected", required: true, maxLength: 300 });
  assert.equal(rej.destructive, true);
  // no app limit: the kit confirm's own default applies (maxLength undefined)
  assert.equal(B.pendingConfirm("reject", tr, {}).reason.maxLength, undefined);
  assert.equal(B.pendingConfirm("withdraw", tr, {}).reason, undefined);
  assert.deepEqual(B.pendingConfirm("withdraw", tr, { reasons: { withdraw: { maxLength: 300 } } }).reason,
    { label: "Why it is withdrawn", required: true, maxLength: 300 });
  assert.equal(B.pendingConfirm("withdraw", tr, { reasons: { withdraw: { required: false, label: "Note" } } }).reason.required, false);
  assert.equal(B.pendingConfirm("approve", tr, { reasons: { reject: { maxLength: 300 } } }).reason, undefined);
});

test("pendingConfirm: the app's consequence first; a self-approval says it is flagged", () => {
  const tr = (key, ...a) => { const v = PM.PROPOSE_MESSAGES.en[key]; return typeof v === "function" ? v(...a) : v; };
  assert.equal(B.pendingConfirm("withdraw", tr, { consequences: { withdraw: "Its day stays taken" } }).consequence, "Its day stays taken");
  const self = B.pendingConfirm("approve", tr, { self: true });
  assert.match(self.consequence, /self-approval/);
  assert.equal(self.confirmLabel, "Approve (self)");
  assert.equal(B.pendingConfirm("approve", tr, { self: true, consequences: { selfApprove: "Flagged for review" } }).consequence,
    "Flagged for review");
  assert.equal(B.pendingConfirm("approve", tr, {}).confirmLabel, "Approve");
});

test("isTopDialog: Escape belongs to the last open modal dialog only (a drawer over a drawer)", () => {
  const under = { id: "calendar" };
  const over = { id: "propose" };
  const doc = (list) => ({ querySelectorAll: () => list });
  assert.equal(D.isTopDialog(over, doc([under, over])), true);
  assert.equal(D.isTopDialog(under, doc([under, over])), false);
  assert.equal(D.isTopDialog(under, doc([under])), true);
  assert.equal(D.isTopDialog(under, doc([])), true);
});

// ── ProposeDrawer ───────────────────────────────────────────────────────────────────────────────────────────────

const drawer = (props = {}, wrap = (x) => x) => render(wrap(h(P.ProposeDrawer, {
  open: true, onClose: NOOP, onSubmit: NOOP, title: "Propose a new margin", objectLabel: "Channel", object: "Agency sales",
  intro: "Prices use it from its start day.",
  change: { before: { target_margin: "16%" }, after: { target_margin: "18%" }, fieldLabels: { target_margin: "Target margin" } },
  ...props,
}, h("input", { "aria-label": "Target margin", defaultValue: "18" }))));

test("drawer: title, object band, intro, fields, the preview, reason, who can approve and the footer", () => {
  const html = drawer();
  assert.match(html, /role="dialog"/);
  assert.match(html, />Propose a new margin</);
  assert.match(html, /data-kit-propose="object"[^>]*><span[^>]*>Channel<\/span>Agency sales/);
  assert.match(html, /Prices use it from its start day\./);
  assert.match(html, /aria-label="Target margin" value="18"/);
  assert.match(html, /data-kit-propose="preview"/);
  assert.match(html, />What changes</);
  assert.match(html, /16%/);
  assert.match(html, /18%/);
  assert.match(html, /Why this change/);
  assert.match(html, /data-kit-propose="reason"/);
  assert.match(html, /A second person approves it before it takes effect\. You cannot approve your own proposal\./);
  assert.match(html, />Cancel</);
  assert.match(html, /data-testid="propose-drawer-submit"[^>]*>Submit for approval</);
  // the order: fields, preview, reason, who
  const at = (s) => html.indexOf(s);
  assert.ok(at("Target margin\" value") < at("data-kit-propose=\"preview\""));
  assert.ok(at("data-kit-propose=\"preview\"") < at("data-kit-propose=\"reason\""));
  assert.ok(at("data-kit-propose=\"reason\"") < at("data-kit-propose=\"who\""));
});

test("drawer: closed renders nothing", () => {
  assert.equal(drawer({ open: false }), "");
});

test("drawer: approvers replace the who line with a select, 'anyone' first; the app's own who line wins", () => {
  const html = drawer({ approvers: [{ value: "a", label: "Ilse Varga" }, { value: "b", label: "Tomas Reyes" }] });
  assert.match(html, /Who approves/);
  assert.match(html, /<select[^>]*data-kit-propose="approver"/);
  assert.match(html, /<option value=""( selected="")?>Anyone who may approve<\/option><option value="a">Ilse Varga<\/option>/);
  assert.doesNotMatch(html, /data-kit-propose="who"/);
  const own = drawer({ whoCanApprove: "Another pricing manager or the business owner approves it." });
  assert.match(own, /Another pricing manager or the business owner approves it\./);
});

test("drawer: reason false hides the field; a required reason marks it; a page preview shows under the diff", () => {
  assert.doesNotMatch(drawer({ reason: false }), /data-kit-propose="reason"/);
  const req = drawer({ reason: { required: true, label: "Reason for the approver" } });
  assert.match(req, /Reason for the approver<span aria-hidden="true"[^>]*>\*<\/span>/);
  // a required reason starts empty, so Submit is off
  assert.match(req, /<button[^>]*disabled=""[^>]*data-testid="propose-drawer-submit"|data-testid="propose-drawer-submit"[^>]*disabled=""/);
  const pre = drawer({ change: undefined, preview: h("p", null, "A party of 2 pays 1,240 USD") });
  assert.match(pre, /What changes/);
  assert.match(pre, /A party of 2 pays 1,240 USD/);
});

test("drawer: busy shows Submitting… and the API error shows as an alert", () => {
  const html = drawer({ busy: true, error: "A rule for this channel already starts on that day." });
  assert.match(html, /Submitting…/);
  assert.match(html, /role="alert"[^>]*>A rule for this channel already starts on that day\./);
});

test("drawer: onSaveDraft adds Save as draft beside Submit (a write control too)", () => {
  const html = drawer({ onSaveDraft: NOOP });
  assert.match(html, /data-testid="propose-drawer-draft"[^>]*>Save as draft</);
  assert.ok(html.indexOf("propose-drawer-draft") < html.indexOf("propose-drawer-submit"));
  assert.doesNotMatch(drawer({}), /propose-drawer-draft/);
  assert.doesNotMatch(drawer({ onSaveDraft: NOOP }, (x) => h(R.ReadOnlyProvider, { readOnly: true }, x)), /propose-drawer-draft/);
});

test("band: the app's consequence sentences replace the kit's", () => {
  // the confirm only renders after a click; the prop is accepted and the band still renders
  assert.match(band({ consequences: { withdraw: "Its day stays taken." } }), /Waiting for approval/);
});

test("drawer: a read-only session hides Submit; Cancel stays", () => {
  const html = drawer({}, (x) => h(R.ReadOnlyProvider, { readOnly: true }, x));
  assert.doesNotMatch(html, /propose-drawer-submit/);
  assert.match(html, />Cancel</);
});

test("drawer: a locked gate shows the note, disables the fields and hides Submit; a pending one hides Submit too", () => {
  const locked = drawer({ gate: { allowed: false, role: "a pricing manager", holder: "Ilse Varga" } });
  assert.match(locked, /Only a pricing manager can change this\./);
  assert.match(locked, /<fieldset disabled=""/);
  assert.doesNotMatch(locked, /propose-drawer-submit/);
  const pending = drawer({ gate: { allowed: null, role: "a pricing manager" } });
  assert.doesNotMatch(pending, /propose-drawer-submit/);
  assert.doesNotMatch(pending, /Only a pricing manager/);
  const open = drawer({ gate: { allowed: true, role: "a pricing manager" } });
  assert.match(open, /propose-drawer-submit/);
  assert.doesNotMatch(open, /<fieldset disabled=""/);
});

// ── PendingBand ─────────────────────────────────────────────────────────────────────────────────────────────────

const ITEMS = [
  { id: "p1", title: "Agency sales: margin 18% from 1 Jan 2027", at: "2026-10-08T09:30:00Z", reason: "Supplier rates rose", mine: true },
  { id: "p2", title: "Exchange rate EUR: 0.93 per USD", by: "Ilse Varga", canApprove: true },
  { id: "p3", title: "Gold tier discount: 6%", by: "Ilse Varga", approver: "Tomas Reyes" },
  { id: "p4", title: "Holiday event: Lantern Night", by: "Ilse Varga", canApprove: true },
];
const band = (props = {}, wrap = (x) => x) => render(wrap(h(B.PendingBand, {
  items: ITEMS, onWithdraw: NOOP, onApprove: NOOP, onReject: NOOP, ...props,
})));

test("band: nothing when no proposal waits", () => {
  assert.equal(band({ items: [] }), "");
});

test("band: the title counts every proposal, rows fold after max with 'Show all n'", () => {
  const html = band();
  assert.match(html, /Waiting for approval \(4\)/);
  assert.equal((html.match(/data-testid="pending-band-row"/g) ?? []).length, 3);
  assert.match(html, /data-testid="pending-band-more"[^>]*>Show all 4</);
  const all = band({ max: 10 });
  assert.equal((all.match(/data-testid="pending-band-row"/g) ?? []).length, 4);
  assert.doesNotMatch(all, /pending-band-more/);
});

test("band: who, the reason and who it waits for", () => {
  const html = band({ max: 10 });
  assert.match(html, /Proposed by you/);
  assert.match(html, /Proposed by Ilse Varga/);
  assert.match(html, /Reason: Supplier rates rose/);
  assert.match(html, /Waiting for Tomas Reyes/);
  assert.match(html, /Waiting for a second person/);
});

test("band: Withdraw for the maker only, Approve / Reject for a second person who may decide", () => {
  const html = band({ max: 10 });
  const row = (id) => html.slice(html.indexOf(`data-pending-id="${id}"`), html.indexOf("</li>", html.indexOf(`data-pending-id="${id}"`)));
  assert.match(row("p1"), /pending-band-row-withdraw/);
  assert.doesNotMatch(row("p1"), /pending-band-row-approve|pending-band-row-reject/);
  assert.match(row("p2"), /pending-band-row-approve/);
  assert.match(row("p2"), /pending-band-row-reject/);
  assert.doesNotMatch(row("p2"), /pending-band-row-withdraw/);
  // p3: someone else's, the viewer may not decide: no action at all
  assert.doesNotMatch(row("p3"), /<button/);
});

test("band: a day-passed row offers Reject only; the maker's self-approval reads 'Approve (self)'", () => {
  const html = band({ items: [
    { id: "d1", title: "Exchange rate EUR from 1 Mar", by: "Ilse Varga", canApprove: false, canReject: true },
    { id: "s1", title: "Gold tier discount: 7%", mine: true, canApprove: true, selfApprove: true },
  ] });
  const row = (id) => html.slice(html.indexOf(`data-pending-id="${id}"`), html.indexOf("</li>", html.indexOf(`data-pending-id="${id}"`)));
  assert.match(row("d1"), /pending-band-row-reject/);
  assert.doesNotMatch(row("d1"), /pending-band-row-approve/);
  assert.match(row("s1"), /data-testid="pending-band-row-approve"[^>]*>Approve \(self\)</);
  assert.doesNotMatch(row("s1"), /pending-band-row-reject/);
});

test("band: actions the app did not wire are not offered; a read-only session hides every action", () => {
  const html = band({ max: 10, onApprove: undefined, onReject: undefined });
  assert.doesNotMatch(html, /pending-band-row-approve|pending-band-row-reject/);
  assert.match(html, /pending-band-row-withdraw/);
  const ro = band({ max: 10 }, (x) => h(R.ReadOnlyProvider, { readOnly: true }, x));
  assert.doesNotMatch(ro, /pending-band-row-(withdraw|approve|reject)/);
  assert.match(ro, /Agency sales: margin 18%/);
});

test("Vietnamese text in a Vietnamese provider", () => {
  const store = { subscribe: () => () => {}, getSnapshot: () => "vi", setLang: () => {} };
  const vi = (el) => render(h(I.I18nProvider, { store, initialLang: "vi" }, el));
  const b = vi(h(B.PendingBand, { items: ITEMS, onWithdraw: NOOP }));
  assert.match(b, /Đang chờ duyệt \(4\)/);
  assert.match(b, /Bạn đề xuất/);
  assert.match(b, /Rút lại/);
  const d = vi(h(P.ProposeDrawer, { open: true, onClose: NOOP, onSubmit: NOOP, title: "Đề xuất biên mới" }));
  assert.match(d, /Gửi để duyệt/);
  assert.match(d, /Lý do thay đổi/);
});

test("the barrel exports the pattern and the headers state the API stays the authority", () => {
  const barrel = readFileSync(join(FRONTEND, "app", "_kit", "index.ts"), "utf8");
  for (const name of ["ProposeDrawer", "PendingBand", "PROPOSE_MESSAGES", "proposeWritable", "pendingActions", "pendingConfirm"]) {
    assert.match(barrel, new RegExp(`\\b${name}\\b`));
  }
  assert.match(readFileSync(join(CORE, "ProposeDrawer.tsx"), "utf8"), /the API stays the authority/);
  assert.match(readFileSync(join(CORE, "PendingBand.tsx"), "utf8"), /the API stays the\s+(\/\/ )?authority/);
});
