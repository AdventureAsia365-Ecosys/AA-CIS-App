import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

import {
  ACCENT_TEXT_RULES, BRAND_RULES, DATE_FIELD_RULES, MONEY_RULES, NATIVE_DIALOG_RULES, SCALE_RULES, STAGED_RULES, brandConfig,
  kitConfig, moneyConfig,
} from "./app/_kit/core/eslint-kit.mjs";

// AA-994 S1c (root ADR 0016 decision 7) — UI kit conformance rules, shipped with the kit core
// (app/_kit/core/eslint-kit.mjs, byte-identical in every app that vendors the core). The `inline` preset
// (inline style + K tokens) runs at `error` on all page code under app/; the kit itself (app/_kit/**: the
// shell, DataTable, Modal, Drawer, PageFrame) is exempt because it is where the raw elements belong.
// Rules: no raw <main> / <table> / dialog, no hard-coded colour, no hand-styled <button>, no var(--aa-*)
// string, no --aa-* definition from JS, no import of the legacy adminUi / portal ui.tsx layers, no className,
// and (AA-994 S6a, the staged rule CIS turns on first) no raw <input> / <select> / <textarea>: the kit Field + Input,
// Select, Textarea, Checkbox, Radio, DateField. AA-1199 (S300 audit Q3): the staged rule 10 `no-accent-text` too (no
// brand gold as a text colour: K.accentDeep), CIS first; the existing uses that are icons or decoration are frozen.
// AA-1217 (S300 audit M11): the staged rule 11 `no-native-dialog` (no browser confirm() / alert() / prompt(): the kit
// ConfirmModal via useConfirm, undoableToast, a toast), CIS first and with no use left.
// AA-1201 (S300 audit M1 / P1-03): the staged rules 12 `no-raw-font-size` and 13 `no-raw-spacing` (the kit type and
// spacing scale: TYPE / TEXT, SPACE / space() from core/tokens.ts), CIS first; every existing literal is frozen in
// eslint-suppressions.json and the count only shrinks (codemod PRs by area: shell, tables, pages).
// AA-1227 (S308): the staged rule 14 `no-brand-object` (no raw BRAND palette in page code: the theme-aware K token), CIS
// first and with no use left; brandConfig() runs it alone on lib/ and the root .ts files too.
// AA-1248 (S309, S300 UI audit P2-14): the staged rule 15 `no-raw-money` (no money formatted by hand: the kit Money,
// formatUsd / formatMoney, useFormat().formatUsd, one rule with the forms "cents" / "whole" / "unit"), CIS first and
// with no use left; moneyConfig() runs it on lib/ and the root .ts files too.
// AA-1242 (S309, S300 audit P2-09): the staged rule 16 `no-native-date-input` (no type="date": the kit DateField, which
// shows the kit day format and reads a typed day back in words), CIS first and with no use left.
// AA-1228 (S309, S300 UI audit P1-04): every path that renders UI is in the kit lint, not only the pages: the CIS-local
// kit parts (app/_kit/** minus the core: the admin shell, sidebar, topbar, command palette, Markdown and Mermaid views)
// and components/**. Only two paths stay out, each with its reason:
//   - app/_kit/core/**: the kit itself, where the raw elements belong (linted by its own RuleTester suite);
//   - app/_kit/adminTokens.ts: the KX token names, the `var(--aa-…)` mapping itself (as core/tokens.ts is for K).
// The shell's existing violations were frozen in eslint-suppressions.json when the paths came in (CI lets a rule that
// is new for a file start its baseline once: scripts/kit-new-rules.mjs prints rule@file, AA-1228); they only shrink.
//
// Existing violations (of these and of the Next rules) are frozen in eslint-suppressions.json (ESLint bulk
// suppressions). The file may only shrink: CI ("Frontend Lint") runs `eslint --prune-suppressions`, fails when
// the committed file differs from the pruned one, and fails when an entry grows against the base branch
// (app/_kit/core/check-kit-copy.mjs --suppressions; a new entry only for a deleted/renamed file's violations).
// After fixing violations: npx eslint --prune-suppressions. Never run --suppress-all to hide a new violation, and
// never switch a kit rule off inline (`eslint-disable… aa-kit/…` or a bare `eslint-disable`): CI fails on it
// (check-kit-copy.mjs --no-kit-disable). Disables that name other rules (react-hooks/…) stay allowed.
const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),

  kitConfig({
    preset: "inline",
    files: ["app/**/*.{ts,tsx,js,jsx,mjs}", "components/**/*.{ts,tsx,js,jsx,mjs}"],
    ignores: ["app/_kit/core/**", "app/_kit/adminTokens.ts"],
    rules: {
      ...STAGED_RULES, ...ACCENT_TEXT_RULES, ...NATIVE_DIALOG_RULES, ...SCALE_RULES, ...BRAND_RULES, ...MONEY_RULES,
      ...DATE_FIELD_RULES,
    },
  }),
  // Rule 14 alone on the shared code that renders nothing (S308 review): helpers in lib/ and the root .ts files.
  brandConfig({ files: ["lib/**/*.{ts,tsx,js,jsx}", "*.ts"] }),
  // Rule 15 on the shared helpers too (AA-1248): lib/ is where most local money formatters lived.
  moneyConfig({ files: ["lib/**/*.{ts,tsx,js,jsx}", "*.ts"] }),
]);

export default eslintConfig;
