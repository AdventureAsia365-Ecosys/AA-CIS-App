// frontend/lib/eslintKit.test.mjs
// AA-994 S1c (root ADR 0016 decision 7): the UI kit conformance rules in app/_kit/core/eslint-kit.mjs — one
// RuleTester suite per rule (valid + invalid TSX, parsed by the TypeScript parser the app lints with), the presets,
// and the frontend's eslint.config.mjs wiring (kit preset at `error` on page code, the kit itself exempt).
// Needs node_modules (eslint, @typescript-eslint/parser). Run: npm run test:unit (CI: Frontend Lint).

import assert from "node:assert/strict";
import { join } from "node:path";
import { after, describe, it, test } from "node:test";
import { fileURLToPath } from "node:url";

import tsParser from "@typescript-eslint/parser";
import { ESLint, RuleTester } from "eslint";

import {
  ACCENT_TEXT_RULES, BRAND_RULES, DATE_FIELD_RULES, LEGACY_MODULES, MONEY_RULES, NATIVE_DIALOG_RULES, PRESETS, RULES, SCALE_RULES,
  STAGED_RULES, isModule, kitConfig, kitRules, moneyConfig, plugin, resolveImport,
} from "../app/_kit/core/eslint-kit.mjs";
import { newRules } from "../scripts/kit-new-rules.mjs";

RuleTester.describe = describe;
RuleTester.it = it;
RuleTester.itOnly = it.only;
RuleTester.afterAll = after;

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const PAGE = join(FRONTEND, "app", "admin", "example", "page.tsx");

const tester = new RuleTester({
  languageOptions: {
    parser: tsParser,
    parserOptions: { ecmaFeatures: { jsx: true } },
  },
});
const page = (code, extra = {}) => ({ code, filename: PAGE, ...extra });
const bad = (code, n = 1, extra = {}) => page(code, { errors: Array.from({ length: n }, () => ({ messageId: "kit" })), ...extra });

tester.run("aa-kit/no-raw-main", RULES["no-raw-main"], {
  valid: [
    page(`const P = () => <AdminMain><PageHeader title="x" /></AdminMain>;`),
    page(`const P = () => <PageFrame variant="split" />;`),
    page(`const s = "<main>"; const P = () => <section role="main" />;`),
  ],
  invalid: [
    bad(`const P = () => <main style={{ padding: 28 }}>x</main>;`),
    bad(`const P = () => <div><main /></div>;`),
  ],
});

tester.run("aa-kit/no-raw-table", RULES["no-raw-table"], {
  valid: [page(`const P = () => <DataTable columns={c} data={d} />;`), page(`const P = () => <Table />;`)],
  invalid: [bad(`const P = () => <table><tbody><tr><td>1</td></tr></tbody></table>;`)],
});

tester.run("aa-kit/no-raw-dialog", RULES["no-raw-dialog"], {
  valid: [
    page(`const P = () => <Modal open title="x" />;`),
    page(`const P = () => <div role="region" />;`),
    page(`const P = ({ r }) => <div role={r} />;`),
  ],
  invalid: [
    bad(`const P = () => <div role="dialog" aria-modal="true" />;`),
    bad(`const P = () => <div role={"alertdialog"} />;`),
    bad(`const P = () => <div role={\`dialog\`} />;`),
    bad(`const P = () => <dialog open />;`),
  ],
});

tester.run("aa-kit/no-hex-colour", RULES["no-hex-colour"], {
  valid: [
    page(`const P = () => <div style={{ color: K.accent, border: \`1px solid \${K.line}\` }} />;`),
    page(`const P = () => <a href="#add">Add</a>;`),
    page(`const P = () => <section id="#fed" data-x="#abc" aria-label="#cafe" />;`),
    page(`const label = "Order #1234 is ready";`),
    page(`const t = "Issue #12 and #abc in text";`),
    page(`const v = "rgb(var(--x))";`),
    page(`import x from "#abc"; type T = "#fff";`),
    page(`const P = () => <input placeholder="#1234" title="#abc" alt="#fed" />;`),
    page(`const ref = "#1024"; const issue = "#123";`),
  ],
  invalid: [
    bad(`const RED = "#ff0000";`),
    bad(`const P = () => <div style={{ color: "#fff" }} />;`),
    bad(`const P = () => <div style={{ border: "1px solid #E5E7EB" }} />;`),
    bad(`const P = () => <div style={{ boxShadow: \`0 1px 2px \${a} #0003\` }} />;`),
    bad(`const C = { background: "linear-gradient(#000, #fff)" };`),
    bad(`const shade = "rgba(0, 0, 0, 0.4)";`),
    bad(`const P = () => <div style={{ background: "hsl(210 40% 50%)" }} />;`),
    bad(`const P = () => <div className="bg-[#1F2933] p-2" />;`),
    bad(`const P = () => <svg><path fill="#DB9628" /></svg>;`),
    bad(`const P = () => <input type="color" value="#123456" />;`),
    bad(`const BLACK = "#000"; `),
    bad(`const P = () => <div style={{ color: "#123" }} />;`),
    bad(`const C = { borderColor: "#1234" };`),
  ],
});

tester.run("aa-kit/no-hand-styled-button", RULES["no-hand-styled-button"], {
  valid: [
    page(`const P = () => <Button variant="ghost" onClick={f}>x</Button>;`),
    page(`const P = () => <button type="button" onClick={f} aria-label="Close">x</button>;`),
  ],
  invalid: [
    bad(`const P = () => <button style={{ padding: 4 }}>x</button>;`),
    bad(`const P = () => <button className="btn">x</button>;`),
  ],
});

tester.run("aa-kit/no-raw-aa-var", RULES["no-raw-aa-var"], {
  valid: [
    page(`const P = () => <div style={{ color: K.muted }} />;`),
    page(`const c = useChartColors({ a: "--aa-gold" });`),
  ],
  invalid: [
    bad(`const P = () => <div style={{ color: "var(--aa-muted)" }} />;`),
    bad(`const b = \`1px solid var( --aa-line)\`;`),
    bad(`const P = () => <div className="text-[var(--aa-ink)]" />;`),
  ],
});

tester.run("aa-kit/no-aa-var-definition", RULES["no-aa-var-definition"], {
  valid: [
    page(`const P = () => <div style={{ ["--bk-gap"]: "4px", color: K.ink }} />;`),
    page(`el.style.setProperty("--tp-hero", "1");`),
    page(`const c = useChartColors({ a: "--aa-gold" }); const s = "color: var(--aa-ink)";`),
  ],
  invalid: [
    bad(`const P = () => <div style={{ "--aa-accent": "red" }} />;`),
    bad(`const P = () => <div style={{ [\`--aa-x\`]: 1 }} />;`),
    bad(`document.documentElement.style.setProperty("--aa-ink", v);`),
    bad(`const css = \`:root { --aa-ink: #000; }\`;`),
  ],
});

tester.run("aa-kit/no-legacy-kit", RULES["no-legacy-kit"], {
  valid: [
    page(`import { Button } from "@/app/_kit";`),
    page(`import { Btn } from "./adminUiNext";`),
    page(`import x from "adminUi";`),
    page(`import { Btn } from "../_components/adminUi";`, { filename: join(FRONTEND, "app", "portal", "x", "page.tsx") }),
  ],
  invalid: [
    bad(`import { Btn } from "@/app/admin/_components/adminUi";`),
    bad(`import { Btn } from "../_components/adminUi";`),
    bad(`import { Card } from "./adminUi";`, 1, { filename: join(FRONTEND, "app", "admin", "_components", "X.tsx") }),
    bad(`export { Btn } from "../_components/adminUi.tsx";`),
    bad(`const m = import("@/app/portal/_components/ui");`),
    bad(`import { PageHeader } from "../_components/ui";`, 1, { filename: join(FRONTEND, "app", "portal", "x", "page.tsx") }),
    bad(`import { Thing } from "./old";`, 1, { options: [{ modules: [{ path: "app/admin/example/old" }] }] }),
    bad(`import { Btn } from "../_components/adminUi";`, 1, { options: [{ root: "/somewhere/else" }] }),
  ],
});

tester.run("aa-kit/no-class-name", RULES["no-class-name"], {
  valid: [
    page(`const P = () => <div style={{ padding: 4 }} />;`),
    page(`const L = ({ c }) => <html lang="en" className={KIT_FONT_CLASS}><body className="x">{c}</body></html>;`),
  ],
  invalid: [bad(`const P = () => <div className="p-4" />;`)],
});

tester.run("aa-kit/no-raw-form-control", RULES["no-raw-form-control"], {
  valid: [
    page(`const P = () => <Field label="Name"><Input value={v} onChange={f} /></Field>;`),
    page(`const P = () => <><Select options={o} /><Textarea /><Checkbox label="x" /><DateField value="" onChange={f} /></>;`),
    page(`const P = () => <form><input type="hidden" name="csrf" value={t} /></form>;`),
    page(`const P = () => <input type={"file"} hidden ref={r} onChange={f} />;`),
    page(`const s = "<input>";`),
  ],
  invalid: [
    bad(`const P = () => <input value={v} onChange={f} />;`),
    bad(`const P = () => <input type="checkbox" checked={c} />;`),
    bad(`const P = () => <input type={t} />;`),
    bad(`const P = () => <select><option>a</option></select>;`),
    bad(`const P = () => <textarea rows={3} />;`),
    bad(`const P = () => <div><input /><select /></div>;`, 2),
  ],
});

tester.run("aa-kit/no-accent-text", RULES["no-accent-text"], {
  valid: [
    page(`const P = () => <span style={{ color: K.accentDeep }}>Live</span>;`),
    page(`const P = () => <span style={{ background: K.accent, borderColor: A.gold }} />;`),
    page(`const s = { color: K.accentDeep, fill: K.accent, stroke: A.gold };`),
    page(`const P = () => <p className="text-accent-deep bg-accent border-accent" />;`),
    page(`const s = { color: "var(--aa-accent-deep)" };`),
  ],
  invalid: [
    bad(`const P = () => <span style={{ color: K.accent }}>Live</span>;`),
    bad(`const s = { color: A.gold };`),
    bad(`const s = { color: "var(--aa-accent)" };`),
    bad(`const s = { color: on ? K.accent : K.muted };`),
    bad(`const P = () => <p className="font-semibold text-accent" />;`),
    bad(`const P = () => <p className="hover:text-accent" />;`),
    bad(`const P = () => <p className="text-[var(--aa-gold)]" />;`),
  ],
});

// AA-1217 — rule 11: no browser confirm() / alert() / prompt(); a local function of the same name is fine.
tester.run("aa-kit/no-native-dialog", RULES["no-native-dialog"], {
  valid: [
    page(`async function f(ask) { if (!(await ask({ title: "x" }))) return; }`),
    page(`function confirm() { return true; } const ok = confirm();`),
    page(`import { alert } from "./x"; alert("y");`),
    page(`const P = ({ prompt }) => prompt("x");`),
    page(`const x = { confirm() {} }; x.confirm(); toast.error("no");`),
    page(`const window = { alert() {} }; window.alert("local object");`),
  ],
  invalid: [
    bad(`if (!confirm("Delete?")) {}`),
    bad(`window.confirm("Delete?");`),
    bad(`alert("Failed");`),
    bad(`const n = window.prompt("Name?");`),
    bad(`globalThis.alert("x"); self.prompt("y");`, 2),
    bad(`window?.confirm?.("x");`),
    bad(`window["alert"]("x");`),
  ],
});

// AA-1242 — rule 16: no native date input (type="date"), on a raw <input> or the kit <Input>; other types and an
// object with type "date" (a settings or column schema) are fine.
tester.run("aa-kit/no-native-date-input", RULES["no-native-date-input"], {
  valid: [
    page(`const P = () => <DateField value={d} onChange={setD} />;`),
    page(`const P = () => <Input type="text" />;`),
    page(`const P = () => <Input type="datetime" />;`),
    page(`const P = ({ type }) => <Input type={type} />;`),
    page(`const schema = { key: "valid_from", type: "date" };`),
  ],
  invalid: [
    bad(`const P = () => <input type="date" />;`),
    bad(`const P = () => <Input type="date" value={d} onChange={(e) => setD(e.target.value)} />;`),
    bad(`const P = () => <Input type={"date"} />;`),
    bad(`const P = () => <Input type={\`date\`} />;`),
  ],
});

// AA-1227 — rule 14: no use of the raw BRAND palette in page code; the K tokens and a local BRAND are fine.
tester.run("aa-kit/no-brand-object", RULES["no-brand-object"], {
  valid: [
    page(`import { K } from "@/app/_kit"; const P = () => <p style={{ color: K.accentDeep }} />;`),
    page(`const BRAND = { a: 1 }; const x = BRAND.a;`),
    page(`import { FONT_SANS } from "@/app/_kit"; const f = FONT_SANS;`),
    page(`import { BRAND } from "@/app/_kit";`),
    page(`import * as kit from "@/app/_kit"; const c = kit.K.accentDeep; const { K } = kit;`),
    page(`const BRAND = 1; export { BRAND };`),
  ],
  invalid: [
    bad(`import { BRAND } from "@/app/_kit"; const P = () => <p style={{ color: BRAND.accentDeep }} />;`),
    bad(`import { BRAND as B } from "../_kit/core/brand"; const c = B.accent; const d = B["slate"];`, 2),
    bad(`import { BRAND } from "@/app/_kit"; const palette = BRAND;`),
    // S308 review: through a namespace import, destructured from it, and handed on by a re-export.
    bad(`import * as kit from "@/app/_kit"; const c = kit.BRAND.gold; const d = kit["BRAND"].slate;`, 2),
    bad(`import * as kit from "@/app/_kit"; const { BRAND, K } = kit;`),
    bad(`export { BRAND } from "@/app/_kit";`),
    bad(`export { BRAND as palette } from "../_kit/core/brand";`),
  ],
});

// AA-1248 (S300 audit P2-14): rule 15, no money formatted by hand.
tester.run("aa-kit/no-raw-money", RULES["no-raw-money"], {
  valid: [
    page(`import { formatUsd } from "@/app/_kit"; const a = formatUsd(r.cost_usd, { form: "whole" });`),
    page(`import { Money } from "@/app/_kit"; const P = ({ v }) => <Money amount={v} currency="USD" form="unit" per="call" />;`),
    page(`const { formatUsd: usdText } = useFormat(); const a = usdText(x);`),
    page(`const pct = (n) => \`\${(n * 100).toFixed(1)}%\`; const s = share.toFixed(2); const t = tokens.toLocaleString();`),
    page(`const p = budget_pct.toFixed(0); const c = cost_count.toLocaleString("en-GB");`),
    page(`const re = new RegExp(\`^\${x}$\`); const s = "$" + "1"; const label = "$0 per run";`),
    page(`const fmt = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 }); const usdPct = (a) => a;`),
    page(`function money(key, header) { return { key, header }; } const t = "Total in USD";`),
  ],
  invalid: [
    bad(`const a = \`$\${n.toFixed(2)}\`;`, 1),
    bad(`const a = r.cost_usd == null ? "—" : \`$\${r.cost_usd.toFixed(4)}\`;`, 2),
    bad(`const a = "$" + total;`),
    bad(`const a = \`<$\${v}\`;`),
    bad(`const a = \`\${amount.toFixed(2)} USD\`;`, 2),
    bad(`const a = n.toFixed(2) + " USD";`),
    bad(`const a = Number(r.price_usd_monthly).toFixed(2);`),
    bad(`const a = row.original.llm_cost_today_usd.toLocaleString("en-US");`),
    bad(`const a = (spend ?? 0).toFixed(3);`),
    bad(`const f = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });`),
    bad(`const a = v.toLocaleString("en-US", { style: "currency", currency: "USD" });`),
    bad(`function usd(v) { return String(v); }`),
    bad(`export const fmtUsd = (n) => String(n);`),
    bad(`const formatPrice = function (n) { return String(n); };`),
    bad(`function fmtUsd2(n) { return String(n); }`),
  ],
});

// AA-1201 rule 12: raw font sizes (style key, SVG attribute, font shorthand, CSS text, Tailwind arbitrary size).
tester.run("aa-kit/no-raw-font-size", RULES["no-raw-font-size"], {
  valid: [
    page(`const P = () => <div style={{ fontSize: TYPE.body, ...TEXT.caption }} />;`),
    page(`const P = ({ fz }) => <div style={{ fontSize: fz }} />;`),
    page(`const s = { fontSize: "inherit" }; const t = { fontSize: "120%" }; const u = { fontSize: 0 };`),
    page(`const P = ({ sm }) => <div style={{ fontSize: sm ? TYPE.caption : TYPE.small }} />;`),
    page(`const s = { font: "inherit" }; const t = { lineHeight: 1.4, padding: 13 };`),
    page(`const P = () => <p className="text-body text-muted text-[var(--x)] text-[#fff]">x</p>;`),
    page(`const P = () => <text fontSize={TYPE.caption}>x</text>;`),
    page(`type S = { fontSize: 13 }; const label = "Size 13px";`),
  ],
  invalid: [
    bad(`const P = () => <div style={{ fontSize: 13 }} />;`),
    bad(`const s = { fontSize: "0.8rem" }; const t = { "font-size": "12px" };`, 2),
    bad(`const P = ({ sm }) => <div style={{ fontSize: sm ? 12 : TYPE.small }} />;`),
    bad(`const P = ({ fz }) => <span style={{ fontSize: fz - 1 }} />;`),
    bad(`const P = () => <span style={{ font: "600 13px Poppins" }} />;`),
    bad(`const P = () => <text fontSize={11}>x</text>;`),
    bad(`const P = () => <text fontSize="11">x</text>;`),
    bad(`const css = \`.x{font-size: 14px}\`;`),
    bad(`const P = () => <p className="md:text-[13px] font-medium">x</p>;`),
    bad(`const c = cn("text-[0.8rem]", ok);`),
  ],
});

// AA-1201 rule 13: raw spacing lengths (padding*, margin*, gap) and Tailwind arbitrary spacing classes.
tester.run("aa-kit/no-raw-spacing", RULES["no-raw-spacing"], {
  valid: [
    page(`const P = () => <div style={{ padding: SPACE.md, gap: space(5), margin: 0, marginLeft: "auto" }} />;`),
    page(`const s = { padding: \`\${SPACE.sm} \${SPACE.md}\`, margin: "0 auto", paddingTop: "10%" };`),
    page(`const s = { padding: pad, gap: g, width: 320, top: 12, borderWidth: 1 };`),
    page(`const P = () => <div className="p-3 gap-2 mt-[var(--x)] px-gutter" />;`),
    page(`type S = { gap: 6 }; const copy = "gap: 6px";`),
  ],
  invalid: [
    bad(`const P = () => <div style={{ padding: 12, gap: 6 }} />;`, 2),
    bad(`const s = { padding: "6px 10px" };`),
    bad(`const s = { margin: "0 0 0 -1px" };`),
    bad(`const s = { paddingInline: \`\${SPACE.sm} 14px\` };`),
    bad(`const s = { "margin-top": "1.5rem", rowGap: "4px" };`, 2),
    bad(`const P = ({ sm }) => <div style={{ gap: sm ? 4 : SPACE.sm }} />;`),
    bad(`const P = ({ depth }) => <div style={{ paddingLeft: depth * 12 }} />;`),
    bad(`const P = () => <div className="flex gap-[6px] -mt-[2px]" />;`),
    bad(`const c = clsx("p-[13px]", "space-y-[3px]");`, 2),
  ],
});

test("resolveImport maps the @/ alias and relative paths to app-root paths without extension", () => {
  const root = "/r";
  assert.equal(resolveImport("@/app/_kit", "/r/app/x/page.tsx", root), "app/_kit");
  assert.equal(resolveImport("../_components/adminUi.tsx", "/r/app/admin/x/page.tsx", root), "app/admin/_components/adminUi");
  assert.equal(resolveImport("./ui/index", "/r/app/portal/_components/a.tsx", root), "app/portal/_components/ui");
  assert.equal(resolveImport("react", "/r/app/x.tsx", root), null);
  // ESLint started from another folder (an editor at the repo root): still recognised by the path suffix.
  const outside = resolveImport("../_components/adminUi", "/repo/frontend/app/admin/x/page.tsx", "/elsewhere");
  assert.equal(outside, "/repo/frontend/app/admin/_components/adminUi");
  assert.ok(isModule(outside, "app/admin/_components/adminUi"));
  assert.ok(!isModule("/repo/frontend/app/admin/_components/notadminUi", "app/admin/_components/adminUi"));
  assert.deepEqual(LEGACY_MODULES.map((m) => m.path), ["app/admin/_components/adminUi", "app/portal/_components/ui"]);
});

test("presets: inline = rules 1-7, 9 + no-class-name; tailwind = rules 1-7, 9; every rule exists and is error", () => {
  const shared = [
    "no-raw-main", "no-raw-table", "no-raw-dialog", "no-hex-colour", "no-hand-styled-button", "no-raw-aa-var",
    "no-aa-var-definition", "no-legacy-kit",
  ];
  assert.deepEqual(PRESETS.tailwind, shared);
  assert.deepEqual(PRESETS.inline, [...shared, "no-class-name"]);
  for (const n of PRESETS.inline) assert.ok(plugin.rules[n], `rule ${n} is defined`);
  assert.ok(Object.values(kitRules("inline")).every((s) => s === "error"));
  assert.throws(() => kitRules("nope"), /unknown preset/);
  const cfg = kitConfig({ preset: "tailwind", files: ["app/**/*.tsx"], rules: { "aa-kit/no-raw-table": "off" } });
  assert.equal(cfg.rules["aa-kit/no-raw-table"], "off");
  assert.equal(cfg.rules["aa-kit/no-raw-main"], "error");
  assert.equal(cfg.plugins["aa-kit"], plugin);
  assert.throws(() => kitConfig({ preset: "inline", files: [] }), /needs `files`/);
});

test("staged rule 8 is in the plugin but in no preset, so a kit sync never turns a consumer's lint red", () => {
  assert.deepEqual(STAGED_RULES, { "aa-kit/no-raw-form-control": "error" });
  for (const name of Object.keys(STAGED_RULES)) {
    const short = name.replace(/^aa-kit\//, "");
    assert.ok(plugin.rules[short], `${short} is defined`);
    for (const [preset, names] of Object.entries(PRESETS)) assert.ok(!names.includes(short), `${short} not in ${preset}`);
  }
  const cfg = kitConfig({ preset: "inline", files: ["app/**/*.tsx"], rules: STAGED_RULES });
  assert.equal(cfg.rules["aa-kit/no-raw-form-control"], "error");
  // AA-1199: rule 10 is staged on its own, outside STAGED_RULES (which every consumer already turns on).
  assert.deepEqual(ACCENT_TEXT_RULES, { "aa-kit/no-accent-text": "error" });
  assert.ok(plugin.rules["no-accent-text"]);
  for (const names of Object.values(PRESETS)) assert.ok(!names.includes("no-accent-text"));
  // AA-1217: rule 11 is staged on its own too.
  assert.deepEqual(NATIVE_DIALOG_RULES, { "aa-kit/no-native-dialog": "error" });
  assert.ok(plugin.rules["no-native-dialog"]);
  for (const names of Object.values(PRESETS)) assert.ok(!names.includes("no-native-dialog"));
  // AA-1227: rule 14 is staged on its own too.
  assert.deepEqual(BRAND_RULES, { "aa-kit/no-brand-object": "error" });
  assert.ok(plugin.rules["no-brand-object"]);
  for (const names of Object.values(PRESETS)) assert.ok(!names.includes("no-brand-object"));
  // AA-1248: rule 15 is staged on its own too; moneyConfig() runs it alone on lib/ code.
  assert.deepEqual(MONEY_RULES, { "aa-kit/no-raw-money": "error" });
  assert.ok(plugin.rules["no-raw-money"]);
  for (const names of Object.values(PRESETS)) assert.ok(!names.includes("no-raw-money"));
  assert.deepEqual(moneyConfig({ files: ["lib/**/*.ts"] }).rules, { "aa-kit/no-raw-money": "error" });
  assert.throws(() => moneyConfig({ files: [] }), /needs `files`/);
  // AA-1242: rule 16 is staged on its own too.
  assert.deepEqual(DATE_FIELD_RULES, { "aa-kit/no-native-date-input": "error" });
  assert.ok(plugin.rules["no-native-date-input"]);
  for (const names of Object.values(PRESETS)) assert.ok(!names.includes("no-native-date-input"));
  // AA-1201: rules 12-13 are staged on their own too (a kit sync must not turn a consumer's lint red).
  assert.deepEqual(SCALE_RULES, { "aa-kit/no-raw-font-size": "error", "aa-kit/no-raw-spacing": "error" });
  for (const n of ["no-raw-font-size", "no-raw-spacing"]) {
    assert.ok(plugin.rules[n]);
    for (const names of Object.values(PRESETS)) assert.ok(!names.includes(n));
  }
});

test("kit-new-rules: a rule is new only when on at the head and off at the base for every file listing it", async () => {
  const supp = { "app/a.tsx": { N: { count: 2 }, R: { count: 1 } }, "app/b.tsx": { N: { count: 1 }, M: { count: 1 } } };
  const head = async () => ({ rules: { N: [2], R: [2], M: [2] } });
  const base = async (f) => ({ rules: { R: [2], ...(f === "app/b.tsx" ? { M: [0] } : { M: [2] }) } });
  // N: off everywhere at the base -> new. R: on at the base -> not new. M: off at the base only for b.tsx; it is listed
  // only under b.tsx, so it is new too.
  assert.deepEqual(await newRules(supp, head, base), ["M", "N"]);
  const baseOnForA = async (f) => ({ rules: f === "app/a.tsx" ? { N: [2], R: [2] } : {} });
  assert.deepEqual(await newRules(supp, head, baseOnForA), ["M", "N@app/b.tsx"],
    "N ran at the base for a.tsx: not new as a whole, only for b.tsx (AA-1228)");
  const headOff = async () => ({ rules: { N: [0] } });
  assert.deepEqual(await newRules(supp, headOff, async () => ({ rules: {} })), [], "off at the head: not new");
});

test("kit-new-rules: AA-1228 a rule new for only some of its files is printed as rule@file for those files", async () => {
  const supp = { "app/a.tsx": { R: { count: 1 } }, "app/_kit/Shell.tsx": { R: { count: 4 }, N: { count: 1 } } };
  const head = async () => ({ rules: { R: [2], N: [2] } });
  // R ran on the pages at the base but not on the shell: only the shell's entry is new. N is new everywhere it is listed.
  const base = async (f) => ({ rules: f === "app/a.tsx" ? { R: [2] } : {} });
  assert.deepEqual(await newRules(supp, head, base), ["N", "R@app/_kit/Shell.tsx"]);
  const baseAll = async () => ({ rules: { R: [2], N: [2] } });
  assert.deepEqual(await newRules(supp, head, baseAll), [], "on at the base everywhere: nothing");
});

test("frontend eslint.config.mjs: kit preset at error on page code, the kit folder exempt", async () => {
  const eslint = new ESLint({ cwd: FRONTEND });
  const pageCfg = await eslint.calculateConfigForFile(join(FRONTEND, "app", "admin", "x", "page.tsx"));
  for (const n of [...PRESETS.inline, "no-raw-form-control", "no-accent-text", "no-native-dialog", "no-raw-font-size", "no-raw-spacing",
    "no-brand-object", "no-raw-money", "no-native-date-input"]) {
    assert.deepEqual(pageCfg.rules[`aa-kit/${n}`], [2], `aa-kit/${n} is error on admin pages`);
  }
  const loginCfg = await eslint.calculateConfigForFile(join(FRONTEND, "app", "login", "LoginForm.tsx"));
  assert.deepEqual(loginCfg.rules["aa-kit/no-raw-main"], [2], "every app/** file, not only admin");
  const coreCfg = await eslint.calculateConfigForFile(join(FRONTEND, "app", "_kit", "core", "DataTable.tsx"));
  assert.equal(coreCfg.rules["aa-kit/no-raw-main"], undefined, "the kit core (DataTable, Modal, Drawer) is exempt");
  // AA-1228 (S300 audit P1-04): every path that renders UI is linted, the CIS-local kit parts and components/ too.
  for (const file of [["app", "_kit", "AdminShell.tsx"], ["app", "_kit", "SidebarApps.tsx"], ["components", "X.tsx"]]) {
    const cfg = await eslint.calculateConfigForFile(join(FRONTEND, ...file));
    for (const n of [...PRESETS.inline, "no-raw-form-control", "no-brand-object", "no-raw-spacing"]) {
      assert.deepEqual(cfg.rules[`aa-kit/${n}`], [2], `aa-kit/${n} on ${file.join("/")}`);
    }
  }
  const kxCfg = await eslint.calculateConfigForFile(join(FRONTEND, "app", "_kit", "adminTokens.ts"));
  assert.equal(kxCfg.rules["aa-kit/no-raw-aa-var"], undefined, "the KX token names are the var() mapping itself");
  const libCfg = await eslint.calculateConfigForFile(join(FRONTEND, "lib", "contrast.mjs"));
  assert.equal(libCfg.rules["aa-kit/no-hex-colour"], undefined, "lib/ helpers are not page code");
  // S308 review: rule 14 alone covers the shared code that renders nothing (lib/, root .ts files).
  for (const file of [["lib", "x.ts"], ["proxy.ts"]]) {
    const cfg = await eslint.calculateConfigForFile(join(FRONTEND, ...file));
    assert.deepEqual(cfg.rules["aa-kit/no-brand-object"], [2], `rule 14 on ${file.join("/")}`);
    assert.deepEqual(cfg.rules["aa-kit/no-raw-money"], [2], `rule 15 on ${file.join("/")} (AA-1248)`);
    assert.equal(cfg.rules["aa-kit/no-raw-main"], undefined, `no page rule on ${file.join("/")}`);
  }
});

test("a raw <main> in a new page fails lint with the kit message (the PR evidence case)", async () => {
  const eslint = new ESLint({ cwd: FRONTEND });
  const [r] = await eslint.lintText(
    `export default function Page() {\n  return <main>hello</main>;\n}\n`,
    { filePath: join(FRONTEND, "app", "admin", "s1c-proof", "page.tsx") },
  );
  const kit = r.messages.filter((m) => m.ruleId === "aa-kit/no-raw-main");
  assert.equal(kit.length, 1);
  assert.equal(kit[0].severity, 2);
  assert.match(kit[0].message, /PageFrame/);
});
