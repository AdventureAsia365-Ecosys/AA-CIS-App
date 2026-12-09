// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/eslint-kit.mjs — the UI kit conformance rules (AA-994 S1c, root ADR 0016 decision 7).
// Dependency-free ESLint 9 flat-config plugin, vendored with the core into every consumer app, so the rule text is
// byte-identical everywhere. No plugin package: the rules are plain ESTree/JSX visitors.
//
// Use (eslint.config.mjs of an app):
//   import { kitConfig } from "./app/_kit/core/eslint-kit.mjs";          // Booking / TripPlanner: ./ui/core/…
//   export default defineConfig([
//     …,
//     kitConfig({ preset: "inline", files: ["app/**/*.{ts,tsx}"], ignores: ["app/_kit/**"] }),
//   ]);
// Presets: `inline` (CIS admin, portal, CRM web: inline styles + `K`, also no `className` in pages) and `tailwind`
// (Booking, TripPlanner). Every rule is `error`; existing violations live in the app's eslint-suppressions.json
// (ESLint >= 9.24 bulk suppressions), which CI only lets shrink (check-kit-copy.mjs --suppressions).
// An app turns a rule off with `rules`, e.g. TripPlanner: { "aa-kit/no-raw-table": "off" } (ADR 0016 plan G2, G5).
//
// Rules (ADR 0016 decision 7):
//   1 no-raw-main            no <main> in pages: PageFrame (alias AdminMain) owns the page frame
//   2 no-raw-table           no <table> outside DataTable
//   3 no-raw-dialog          no <dialog> / role="dialog" outside Drawer / Modal
//   4 no-hex-colour          no hex / rgb() / hsl() colour literal in page code: K (inline) or a token utility
//   5 no-hand-styled-button  no <button style=…> / <button className=…>: the kit Button, LinkButton, IconButton,
//                            SegmentedControl, ChipButton, Switch, ButtonGroup, ListButton, Pressable (core
//                            Buttons.tsx), Tabs
//   6 no-raw-aa-var          no `var(--aa-…)` string in page code: K (inline) or the Tailwind token
//   7 no-aa-var-definition   no `--aa-*` custom property set from JS (style key, setProperty, CSS text); CSS files are
//                            checked by check-kit-copy.mjs --css, since ESLint does not lint CSS
//   8 no-raw-form-control    no <input> / <select> / <textarea> in pages: Field + Input, Select, Textarea, Checkbox,
//                            Radio, DateField (AA-994 S6a). <input type="hidden"> and type="file" stay allowed (no
//                            visible control / no kit file picker yet). STAGED: in no preset yet, an app turns it on
//                            with `rules: STAGED_RULES` once its suppressions hold the existing uses (CIS S6a, Partner
//                            S6c, Booking S6d); the close-out (S6f) moves it into the presets. Adding it to a preset
//                            now would turn every consumer's lint red on the next kit sync.
//   9 no-legacy-kit          no import of a legacy primitive module the kit replaces (CIS adminUi, portal ui.tsx)
//  10 no-accent-text         no brand gold as a text colour (AA-1199, S300 audit Q3: light --aa-accent is 2.3-2.5:1
//                            on card and page): `color: K.accent` / `A.gold` / "var(--aa-accent)", or the Tailwind
//                            `text-accent`. Text takes accentDeep (5.83:1); accent stays for backgrounds, borders and
//                            icons (an icon's colour is fine: freeze it in the suppressions or give it `fill`/`stroke`).
//                            STAGED on its own (ACCENT_TEXT_RULES): an app turns it on once its suppressions hold the
//                            existing uses (CIS first, AA-1199).
//  11 no-native-dialog       no browser dialog: confirm(), alert() or prompt(), bare or on window / globalThis / self
//                            (AA-1217, S300 audit M11). A confirm is the kit ConfirmModal (`useConfirm()` awaits it),
//                            a light change takes an undo toast (`undoableToast`), an error a toast or an inline
//                            message. A local function or variable named confirm/alert/prompt is not flagged. STAGED on
//                            its own (NATIVE_DIALOG_RULES): CIS turns it on with no use left; each consumer turns it on
//                            in its sync PR with its existing uses frozen in eslint-suppressions.json (shrinking).
//  12 no-raw-font-size       no raw font size (AA-1201, S300 audit M1 / P1-03): a number or a px / rem / em / pt length
//                            as `fontSize` (style key or SVG attribute) or inside a `font` shorthand, a Tailwind
//                            arbitrary size `text-[13px]`, or arithmetic on a size literal (`fz - 1`). Inline: TYPE.<step>
//                            or TEXT.<step> from core/tokens.ts (caption 12, small 13, body 14, h3 16, h2 20, h1 24,
//                            metric 30); Tailwind: the token text classes. `inherit`, a percentage, a keyword or a
//                            variable is not flagged. STAGED (SCALE_RULES).
//  13 no-raw-spacing         no raw spacing length (AA-1201): a non-zero number or px / rem / em / pt length as padding*,
//                            margin*, gap, rowGap or columnGap (style key), or a Tailwind arbitrary spacing class
//                            (`p-[13px]`, `gap-[6px]`, `mt-[2rem]`). Inline: SPACE.<name> or space(<step>) from
//                            core/tokens.ts (0, 2, 4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 96); Tailwind: the scale
//                            classes; a negative margin: negSpace(<step>) or NEG_HAIRLINE (-1 px); the page frame's
//                            36 px side inset: FRAME_INSET / FRAME_PADDING (AA-1288). 0, `auto`, a percentage and a
//                            variable are not flagged. STAGED (SCALE_RULES): an
//                            app turns rules 12 and 13 on with its existing literals frozen in eslint-suppressions.json,
//                            whose counts may only shrink (each codemod PR prunes them).
//  14 no-brand-object        no use of the core's raw brand palette `BRAND` (core/brand.ts) in page code (AA-1227, S300
//                            audit 5.4): its hex values ignore the dark theme and a tenant's brand. Read the token
//                            (K.<name> inline, the Tailwind token class). Any binding imported under the name BRAND is
//                            flagged, wherever it is imported from, and so are `ns.BRAND` / `const { BRAND } = ns` on a
//                            namespace import and a re-export `export { BRAND } from`. STAGED on its own (BRAND_RULES):
//                            CIS turns it on with no use left; each consumer turns it on in its sync PR with its uses
//                            frozen. brandConfig() applies it alone to code outside the preset's files (components/,
//                            lib/), where the other page rules do not apply.
//  15 no-raw-money           no money formatted by hand (AA-1248, S300 audit P2-14): a "$" before an interpolation
//                            (`$${n}`) or concatenated ("$" + n), a ".toFixed()" / ".toLocaleString()" whose number or
//                            text is money (a name with usd, cost, price, amount, spend, budget, fee, revenue, margin,
//                            money or dollar, or followed by " USD"), an Intl / toLocaleString `style: "currency"`, and
//                            a local money formatter (a function named usd, fmtUsd, formatUsd, fmtMoney, formatPrice,
//                            fmtCost…). Money is the kit Money, formatMoney / formatUsd or useFormat().formatUsd
//                            (core/format.ts: one rule, forms "cents" / "whole" / "unit"). STAGED on its own
//                            (MONEY_RULES); moneyConfig() applies it to lib/ code outside the page preset's files.
//   - no-class-name          (inline preset only) no `className` on JSX in pages (the root <html> / <body> may carry
//                            the next/font classes, AA-1199)

import { dirname, isAbsolute, relative, resolve, sep } from "node:path";

const KIT = "the UI kit (barrel app/_kit, Booking/TripPlanner ui/)";
const REF = "(root ADR 0016 decision 7)";

// ---- helpers -------------------------------------------------------------------------------------------------------

/** The plain name of a JSX element or attribute (`main`, `role`, `aria-label`); "" for member/namespaced names. */
function jsxName(name) {
  if (!name) return "";
  if (name.type === "JSXIdentifier") return name.name;
  if (name.type === "JSXNamespacedName") return `${name.namespace.name}:${name.name.name}`;
  return "";
}

/** The static string of a JSX attribute value: "x", {"x"} or {`x`} (no expressions); null otherwise. */
function attrString(value) {
  if (!value) return null;
  if (value.type === "Literal" && typeof value.value === "string") return value.value;
  if (value.type === "JSXExpressionContainer") {
    const e = value.expression;
    if (e.type === "Literal" && typeof e.value === "string") return e.value;
    if (e.type === "TemplateLiteral" && e.expressions.length === 0) return e.quasis[0].value.cooked ?? "";
  }
  return null;
}

/** The text of a string literal or a template literal (expressions become one space); null for other nodes. */
function stringText(node) {
  if (node.type === "Literal" && typeof node.value === "string") return node.value;
  if (node.type === "TemplateLiteral") return node.quasis.map((q) => q.value.cooked ?? q.value.raw).join(" ");
  return null;
}

/** True when a string node is the source of an import/export or a TypeScript literal type (not page values). */
function isModuleOrType(node) {
  const p = node.parent;
  if (!p) return false;
  if ((p.type === "ImportDeclaration" || p.type === "ExportAllDeclaration" || p.type === "ExportNamedDeclaration"
    || p.type === "ImportExpression") && p.source === node) return true;
  if (p.type === "TSLiteralType" || p.type === "TSExternalModuleReference" || p.type === "TSImportType") return true;
  if (p.type === "Property" && p.key === node && !p.computed) return true; // an object key is not a value
  return false;
}

/** Visit every string-like value once: string literals and template literals (not tagged templates' tags). */
function stringVisitors(check) {
  return {
    Literal(node) {
      if (typeof node.value === "string" && !isModuleOrType(node)) check(node, node.value);
    },
    TemplateLiteral(node) {
      if (node.parent && node.parent.type === "TSLiteralType") return;
      check(node, stringText(node));
    },
  };
}

function ancestors(context, node) {
  const sc = context.sourceCode ?? context.getSourceCode();
  return sc.getAncestors ? sc.getAncestors(node) : context.getAncestors();
}

// ---- rule 4: colour literals ---------------------------------------------------------------------------------------

const HEX = "#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})";
/** A string that is only a colour: "#fff", " #1A2B3C ". */
const HEX_ALONE = new RegExp(`^\\s*${HEX}\\s*$`);
/** A hex colour inside a longer CSS-ish text: after start, space, comma, paren, colon or [ ; not followed by a word. */
const HEX_IN_TEXT = new RegExp(`(?:^|[\\s,(:\\[])${HEX}(?![\\w-])`);
/** A Tailwind arbitrary value holding a colour: bg-[#fff], text-[rgb(0,0,0)], [color:#000]. */
const HEX_IN_BRACKETS = new RegExp(`\\[[^\\]]*(?:${HEX}|(?:rgba?|hsla?)\\()[^\\]]*\\]`);
/** rgb()/rgba()/hsl()/hsla() with a literal first value (not `rgb(var(--x))`). */
const COLOUR_FN = /\b(?:rgba?|hsla?)\(\s*[\d.]/i;
/** Words that make a string CSS text, so a "#abc" inside it is a colour and not "Order #abc". */
const CSS_WORDS = /\b(?:solid|dashed|dotted|double|inset|(?:linear|radial|conic)-gradient)\b|\d(?:px|rem|em)\b/;
/** JSX attributes whose values are styling. */
const STYLE_ATTRS = new Set([
  "style", "className", "class", "fill", "stroke", "color", "stopColor", "floodColor", "lightingColor", "background",
]);
/** JSX attributes whose values are never colours (anchors, ids, routes, visible or spoken text). */
const NON_COLOUR_ATTRS = new Set([
  "href", "to", "id", "htmlFor", "key", "name", "src", "target", "rel", "type", "placeholder", "title", "alt", "label",
]);
/** An all-digit hex that reads as a number ("#123", "#1024"), not a colour: 3 or 4 digits that are not one repeated
 *  digit ("#000" and "#3333" stay colours). Only outside a style attribute or a colour-ish key. */
const NUMBER_LIKE_HEX = /^\s*#(?!(\d)\1+\s*$)\d{3,4}\s*$/;
/** Object keys whose values are colours. */
const COLOUR_KEY = /colou?r|background|border|outline|fill|stroke|shadow|caret|decoration|gradient/i;

function keyName(prop) {
  if (!prop || prop.type !== "Property") return "";
  if (prop.key.type === "Identifier" && !prop.computed) return prop.key.name;
  if (prop.key.type === "Literal") return String(prop.key.value);
  return "";
}

/** Why a string is a hard-coded colour in this position, or null. */
function colourProblem(context, node, text) {
  if (text == null || text.length > 2000) return null;
  const anc = ancestors(context, node);
  let attr = null;
  for (let i = anc.length - 1; i >= 0; i--) {
    if (anc[i].type === "JSXAttribute") { attr = jsxName(anc[i].name); break; }
  }
  if (attr && (NON_COLOUR_ATTRS.has(attr) || attr.startsWith("aria-") || attr.startsWith("data-"))) return null;
  if (COLOUR_FN.test(text)) return "an rgb()/hsl() colour";
  if (HEX_IN_BRACKETS.test(text) && (attr === "className" || attr === "class")) return "a Tailwind arbitrary colour";
  const parent = node.parent;
  const inStyle = attr != null && STYLE_ATTRS.has(attr);
  const colourKey = parent && parent.type === "Property" && parent.value === node && COLOUR_KEY.test(keyName(parent));
  if (HEX_ALONE.test(text)) return inStyle || colourKey || !NUMBER_LIKE_HEX.test(text) ? "a hex colour" : null;
  if (!HEX_IN_TEXT.test(text)) return null;
  return inStyle || colourKey || CSS_WORDS.test(text) ? "a hex colour" : null;
}

// ---- rules 12-13: type and spacing scale (AA-1201) -----------------------------------------------------------------

/** A length with a unit in CSS-ish text: 13px, .5rem, 1.2em, 10pt (not 0, not a percentage). */
const LENGTH = /(?<![\w.#-])-?(\d*\.?\d+)(?:px|rem|em|pt)(?![\w-])/g;
/** True when a CSS-ish text holds a non-zero length with a unit. */
function hasRawLength(text) {
  if (text == null) return false;
  for (const m of text.matchAll(LENGTH)) if (Number.parseFloat(m[1]) !== 0) return true;
  return false;
}
const isNumberLiteral = (n) => n.type === "Literal" && typeof n.value === "number" && n.value !== 0;
/** A plain number string ("13", " 0.5 "), not zero. */
const NUMBER_TEXT = /^\s*-?\d*\.?\d+\s*$/;
function rawLiteral(node) {
  if (typeof node.value === "number") return node.value !== 0;
  if (typeof node.value !== "string") return false;
  return hasRawLength(node.value) || (NUMBER_TEXT.test(node.value) && Number.parseFloat(node.value) !== 0);
}
const ARITHMETIC = new Set(["+", "-", "*", "/"]);
/** How rawLength reads each node type (types not listed are never raw). */
const RAW_BY_TYPE = {
  Literal: rawLiteral,
  TemplateLiteral: (n) => n.quasis.some((q) => hasRawLength(q.value.cooked ?? q.value.raw)),
  UnaryExpression: (n) => rawLength(n.argument),
  BinaryExpression: (n) => ARITHMETIC.has(n.operator)
    && [n.left, n.right].some((side) => isNumberLiteral(side) || rawLength(side)),
  ConditionalExpression: (n) => rawLength(n.consequent) || rawLength(n.alternate),
  LogicalExpression: (n) => rawLength(n.left) || rawLength(n.right),
  TSAsExpression: (n) => rawLength(n.expression),
  TSSatisfiesExpression: (n) => rawLength(n.expression),
  TSNonNullExpression: (n) => rawLength(n.expression),
};
/** True when an expression is (or chooses between, or computes with) a raw size: a non-zero number, a string or
 *  template text holding a non-zero px / rem / em / pt length, or arithmetic with a number literal (`fz - 1`).
 *  A plain number string ("13") counts too. Identifiers, members (TYPE.body, SPACE.sm), calls and keywords do not. */
function rawLength(node) {
  const read = node && RAW_BY_TYPE[node.type];
  return read ? read(node) : false;
}
/** The static key of an object property ("fontSize", "padding-top"); "" for a computed key. */
function propKey(node) {
  if (node.computed) return "";
  if (node.key.type === "Identifier") return node.key.name;
  if (node.key.type === "Literal") return String(node.key.value);
  return "";
}
const SPACING_KEYS = new Set(["gap", "rowGap", "columnGap", "row-gap", "column-gap"].concat(
  ...["padding", "margin"].map((b) => ["", "Top", "Right", "Bottom", "Left", "Inline", "Block", "InlineStart",
    "InlineEnd", "BlockStart", "BlockEnd"].flatMap((s) => [b + s, s ? `${b}-${s.replace(/([a-z])([A-Z])/g, "$1-$2").toLowerCase()}` : b])),
));
/** A `font` shorthand with a size: "600 13px Poppins", "12px/1.4 sans-serif". */
const FONT_SHORTHAND_SIZE = /(?:^|\s)(?:\d*\.?\d+)(?:px|rem|em|pt)(?:\/\S+)?\s+\S/;
/** CSS text with a raw font-size declaration: "font-size: 13px" (a class block in a <style> string). */
const CSS_FONT_SIZE = /font-size\s*:\s*-?(?:\d*\.?\d+)(?:px|rem|em|pt)/;
/** A Tailwind arbitrary font size: text-[13px], md:text-[0.8rem], text-[length:12px] (not text-[#fff] or text-[var(…)]). */
const TW_TEXT_SIZE = /(?:^|[\s:])!?text-\[(?:length:)?\d*\.?\d+(?:px|rem|em|pt)?\]/;
/** A Tailwind arbitrary spacing class: p-[13px], -mt-[6px], gap-x-[10px], space-y-[3px], px-[1.5rem]. */
const TW_SPACING = /(?:^|[\s:])!?-?(?:p[xytrblse]?|m[xytrblse]?|gap(?:-[xy])?|space-[xy])-\[\d*\.?\d+(?:px|rem|em|pt)?\]/;

// ---- rule 9: legacy kit modules ------------------------------------------------------------------------------------

/** Legacy primitive layers the kit replaces (ADR 0016 context 5), as paths from the app root without extension. */
export const LEGACY_MODULES = [
  { path: "app/admin/_components/adminUi", use: "Button, Badge, Tabs, DataTable, Section… from the kit barrel" },
  { path: "app/portal/_components/ui", use: "the kit barrel (PageHeader, Button, Badge, DataTable…)" },
];
const CODE_SUFFIX = /(?:\/index)?\.(?:tsx?|jsx?|mjs|cjs)$|\/index$/;

/** The path an import resolves to, "/"-separated without extension: app-root-relative for the `@/` alias and for
 *  relative imports inside root, absolute otherwise; null for packages. */
export function resolveImport(spec, filename, root) {
  let abs;
  if (spec.startsWith("@/")) abs = resolve(root, spec.slice(2));
  else if (spec.startsWith("./") || spec.startsWith("../")) abs = resolve(dirname(filename), spec);
  else if (isAbsolute(spec)) abs = spec;
  else return null;
  const rel = relative(root, abs);
  const out = rel.startsWith("..") || isAbsolute(rel) ? abs : rel;
  return out.split(sep).join("/").replace(CODE_SUFFIX, "");
}

/** True when a resolved import is the legacy module `path` (exact, or ending in /path when ESLint runs from another
 *  folder than the app root, e.g. an editor at the repo root). */
export function isModule(target, path) {
  return target === path || target.endsWith(`/${path}`);
}

// ---- rules ---------------------------------------------------------------------------------------------------------

const rule = (description, message, create, schema = []) => ({
  meta: { type: "problem", docs: { description }, messages: { kit: message }, schema },
  create,
});

export const RULES = {
  "no-raw-main": rule(
    "No raw <main> in pages; the kit PageFrame (AdminMain) renders the page frame",
    `No raw <main> in page code: render the kit PageFrame (alias AdminMain) from ${KIT}. ${REF}`,
    (context) => ({
      JSXOpeningElement(node) {
        if (jsxName(node.name) === "main") context.report({ node, messageId: "kit" });
      },
    }),
  ),

  "no-raw-table": rule(
    "No raw <table> outside the kit DataTable",
    `No raw <table> in page code: use the kit DataTable from ${KIT}. ${REF}`,
    (context) => ({
      JSXOpeningElement(node) {
        if (jsxName(node.name) === "table") context.report({ node, messageId: "kit" });
      },
    }),
  ),

  "no-raw-dialog": rule(
    "No hand-rolled dialog (<dialog> or role=\"dialog\") outside the kit Modal / Drawer",
    `No hand-rolled dialog in page code: use the kit Modal, ConfirmModal or Drawer from ${KIT}. ${REF}`,
    (context) => ({
      JSXOpeningElement(node) {
        if (jsxName(node.name) === "dialog") context.report({ node, messageId: "kit" });
      },
      JSXAttribute(node) {
        if (jsxName(node.name) !== "role") return;
        const v = attrString(node.value);
        if (v === "dialog" || v === "alertdialog") context.report({ node, messageId: "kit" });
      },
    }),
  ),

  "no-hex-colour": {
    meta: {
      type: "problem",
      docs: { description: "No hex / rgb() / hsl() colour literal in page code" },
      messages: {
        kit: `No hard-coded colour ({{what}}) in page code: use K.<token> (inline styles) or a token utility class, so both themes and the contrast checks apply. ${REF}`,
      },
      schema: [],
    },
    create: (context) => stringVisitors((node, text) => {
      const what = colourProblem(context, node, text);
      if (what) context.report({ node, messageId: "kit", data: { what } });
    }),
  },

  "no-hand-styled-button": rule(
    "No <button> with its own style or className; use the kit Button",
    "No hand-styled <button> in page code: use the kit Button (dashed for \"add …\"), LinkButton (text link), " +
      "IconButton (icon only, label required), SegmentedControl (one choice of a few), ChipButton, Switch, " +
      "Tabs variant=\"underline\", " +
      `ListButton (popup list rows, menu items) or Pressable (a photo tile, a card) from ${KIT}. ${REF}`,
    (context) => ({
      JSXOpeningElement(node) {
        if (jsxName(node.name) !== "button") return;
        const styled = node.attributes.some((a) => a.type === "JSXAttribute"
          && ["style", "className", "class"].includes(jsxName(a.name)));
        if (styled) context.report({ node, messageId: "kit" });
      },
    }),
  ),

  "no-raw-aa-var": rule(
    "No var(--aa-*) string in page code; use K (inline) or the Tailwind token",
    `No raw var(--aa-…) in page code: use K.<token> from ${KIT} (inline preset) or the Tailwind token class. ${REF}`,
    (context) => stringVisitors((node, text) => {
      if (text && /var\(\s*--aa-/.test(text)) context.report({ node, messageId: "kit" });
    }),
  ),

  "no-aa-var-definition": rule(
    "No --aa-* custom property defined from JS; tokens live only in core/tokens.css",
    "No --aa-* definition outside the kit core tokens.css: give app variables the app's own prefix (--bk-*, " +
      `--tp-*, --crm-*) or change the token in AA-CIS-App frontend/app/_kit/core/tokens.css. ${REF}`,
    (context) => {
      const definesInText = (text) => text != null && /(?<![\w-])--aa-[\w-]+\s*:/.test(text);
      return {
        Property(node) {
          const k = node.key;
          const name = k.type === "Literal" ? k.value : k.type === "TemplateLiteral" ? stringText(k) : null;
          if (typeof name === "string" && name.trim().startsWith("--aa-")) context.report({ node: k, messageId: "kit" });
        },
        CallExpression(node) {
          const c = node.callee;
          const isSet = c.type === "MemberExpression" && !c.computed && c.property.name === "setProperty";
          const arg = node.arguments[0];
          const name = arg ? stringText(arg) : null;
          if (isSet && typeof name === "string" && name.trim().startsWith("--aa-")) {
            context.report({ node: arg, messageId: "kit" });
          }
        },
        ...stringVisitors((node, text) => {
          if (definesInText(text)) context.report({ node, messageId: "kit" });
        }),
      };
    },
  ),

  "no-legacy-kit": {
    meta: {
      type: "problem",
      docs: { description: "No import of a legacy primitive module the kit replaces (CIS adminUi, portal ui.tsx)" },
      messages: {
        kit: `"{{spec}}" is a legacy primitive layer the kit replaces: import {{use}}. Existing imports are in eslint-suppressions.json until AA-994 migrates them. ${REF}`,
      },
      schema: [{
        type: "object",
        properties: {
          root: { type: "string" },
          modules: {
            type: "array",
            items: {
              type: "object",
              properties: { path: { type: "string" }, use: { type: "string" } },
              required: ["path"],
              additionalProperties: false,
            },
          },
        },
        additionalProperties: false,
      }],
    },
    create(context) {
      const opts = context.options[0] || {};
      const root = opts.root || context.cwd || (context.getCwd && context.getCwd()) || process.cwd();
      const modules = opts.modules || LEGACY_MODULES;
      const filename = context.filename || context.getFilename();
      const check = (source) => {
        if (!source || source.type !== "Literal" || typeof source.value !== "string") return;
        const target = resolveImport(source.value, filename, root);
        const hit = target && modules.find((m) => isModule(target, m.path));
        if (hit) context.report({ node: source, messageId: "kit", data: { spec: source.value, use: hit.use || KIT } });
      };
      return {
        ImportDeclaration: (node) => check(node.source),
        ExportNamedDeclaration: (node) => check(node.source),
        ExportAllDeclaration: (node) => check(node.source),
        ImportExpression: (node) => check(node.source),
      };
    },
  },

  "no-raw-form-control": {
    meta: {
      type: "problem",
      docs: { description: "No raw <input> / <select> / <textarea> in page code; use the kit form controls" },
      messages: {
        kit: `No raw <{{tag}}> in page code: use the kit form controls (Field with Input, Select, Textarea, Checkbox, Radio or DateField) from ${KIT}. ${REF}`,
      },
      schema: [],
    },
    create: (context) => ({
      JSXOpeningElement(node) {
        const tag = jsxName(node.name);
        if (tag !== "input" && tag !== "select" && tag !== "textarea") return;
        if (tag === "input") {
          const typeAttr = node.attributes.find((a) => a.type === "JSXAttribute" && jsxName(a.name) === "type");
          const type = typeAttr ? attrString(typeAttr.value) : null;
          if (type === "hidden" || type === "file") return;
        }
        context.report({ node, messageId: "kit", data: { tag } });
      },
    }),
  },

  "no-accent-text": {
    meta: {
      type: "problem",
      docs: { description: "No brand gold (accent) as a text colour; use accentDeep" },
      messages: {
        kit: "Brand gold as text is under 3:1 (WCAG AA needs 4.5:1): use K.accentDeep (Tailwind text-accent-deep); keep the accent for backgrounds, borders and icons. (AA-1199)",
      },
      schema: [],
    },
    create: (context) => {
      const ACCENT_KEYS = new Set(["accent", "gold"]);
      const ACCENT_VAR = /^\s*var\(--aa-(?:accent|gold)\)\s*$/;
      const TW_ACCENT_TEXT = /(?:^|[\s:])!?text-(?:accent|\[var\(--aa-(?:accent|gold)\)\])(?![\w-])/;
      const isAccentValue = (v) => {
        if (!v) return false;
        if (v.type === "MemberExpression" && !v.computed && v.property.type === "Identifier") {
          return ACCENT_KEYS.has(v.property.name);
        }
        if (v.type === "Literal" && typeof v.value === "string") return ACCENT_VAR.test(v.value);
        if (v.type === "ConditionalExpression") return isAccentValue(v.consequent) || isAccentValue(v.alternate);
        if (v.type === "LogicalExpression") return isAccentValue(v.right);
        return false;
      };
      const keyName = (p) => (p.key.type === "Identifier" ? p.key.name : p.key.type === "Literal" ? String(p.key.value) : "");
      return {
        Property(node) {
          if (node.computed || keyName(node) !== "color") return;
          if (isAccentValue(node.value)) context.report({ node, messageId: "kit" });
        },
        JSXAttribute(node) {
          const n = jsxName(node.name);
          if (n !== "className" && n !== "class") return;
          const text = attrString(node.value);
          if (text != null && TW_ACCENT_TEXT.test(text)) context.report({ node, messageId: "kit" });
        },
      };
    },
  },

  "no-native-dialog": {
    meta: {
      type: "problem",
      docs: { description: "No browser confirm() / alert() / prompt(); use the kit ConfirmModal, an undo toast or a toast" },
      messages: {
        kit: "No browser {{name}}(): use the kit ConfirmModal (useConfirm) for a confirm or a typed value, undoableToast for a light change, a toast or an inline message for an error, from " + `${KIT}. (AA-1217)`,
      },
      schema: [],
    },
    create: (context) => {
      const NAMES = new Set(["confirm", "alert", "prompt"]);
      const HOSTS = new Set(["window", "globalThis", "self"]);
      const sc = context.sourceCode ?? context.getSourceCode();
      /** True when `name` resolves to a declaration in the file (a local function, import or parameter). */
      const isLocal = (node, name) => {
        let scope = sc.getScope ? sc.getScope(node) : context.getScope();
        while (scope) {
          const v = scope.set.get(name);
          if (v && v.defs.length > 0) return true;
          scope = scope.upper;
        }
        return false;
      };
      const memberName = (m) => (m.computed
        ? (m.property.type === "Literal" && typeof m.property.value === "string" ? m.property.value : "")
        : m.property.type === "Identifier" ? m.property.name : "");
      return {
        CallExpression(node) {
          const c = node.callee.type === "ChainExpression" ? node.callee.expression : node.callee;
          if (c.type === "Identifier" && NAMES.has(c.name) && !isLocal(node, c.name)) {
            context.report({ node, messageId: "kit", data: { name: c.name } });
            return;
          }
          if (c.type === "MemberExpression" && c.object.type === "Identifier" && HOSTS.has(c.object.name)
            && NAMES.has(memberName(c)) && !isLocal(node, c.object.name)) {
            context.report({ node, messageId: "kit", data: { name: memberName(c) } });
          }
        },
      };
    },
  },

  "no-brand-object": {
    meta: {
      type: "problem",
      docs: { description: "No raw brand palette (BRAND) in page code; read the theme-aware token (K / Tailwind)" },
      messages: {
        kit: "No BRAND in page code: its raw hex values ignore the dark theme and a tenant's brand. Read the token (K.<name> inline, the Tailwind token class) from " + `${KIT}. (AA-1227)`,
      },
      schema: [],
    },
    create: (context) => {
      const sc = context.sourceCode ?? context.getSourceCode();
      const nameOf = (n) => (n.type === "Identifier" ? n.name : n.value);
      const isBrandKey = (key, computed) => (computed ? key.type === "Literal" && key.value === "BRAND"
        : key.type === "Identifier" && key.name === "BRAND");
      /** The nodes that read BRAND off a namespace reference: `ns.BRAND`, `ns["BRAND"]`, `const { BRAND } = ns`. */
      const brandReadsOf = (id) => {
        const parent = id.parent;
        if (parent.type === "MemberExpression" && parent.object === id) {
          return isBrandKey(parent.property, parent.computed) ? [parent] : [];
        }
        if (parent.type !== "VariableDeclarator" || parent.init !== id || parent.id.type !== "ObjectPattern") return [];
        return parent.id.properties.filter((p) => p.type === "Property" && isBrandKey(p.key, p.computed));
      };
      return {
        ImportSpecifier(node) {
          if (nameOf(node.imported) !== "BRAND") return;
          for (const v of sc.getDeclaredVariables(node)) {
            for (const ref of v.references) context.report({ node: ref.identifier, messageId: "kit" });
          }
        },
        // S308 review: `import * as kit from …; kit.BRAND.gold` or `const { BRAND } = kit` read it through a namespace.
        ImportNamespaceSpecifier(node) {
          for (const v of sc.getDeclaredVariables(node)) {
            for (const ref of v.references) {
              for (const hit of brandReadsOf(ref.identifier)) context.report({ node: hit, messageId: "kit" });
            }
          }
        },
        // A page re-exporting it (`export { BRAND } from "@/app/_kit"`) hands it on to other code.
        ExportSpecifier(node) {
          if (node.parent.source && nameOf(node.local) === "BRAND") context.report({ node, messageId: "kit" });
        },
      };
    },
  },

  "no-raw-money": {
    meta: {
      type: "problem",
      docs: { description: "No money formatted by hand; use the kit Money / formatMoney / formatUsd (one money rule)" },
      messages: {
        kit: "No money formatted by hand ({{what}}): use the kit Money, formatUsd / formatMoney or useFormat().formatUsd, whose form sets the precision (\"cents\" in tables, \"whole\" in tiles, \"unit\" with a unit), from " + `${KIT}. (AA-1248)`,
      },
      schema: [],
    },
    create: (context) => {
      const NUMBER_TO_TEXT = new Set(["toFixed", "toLocaleString", "toPrecision"]);
      const FORMATTER = /^(?:(?:fmt|format|to)?usd\d*|(?:fmt|format)(?:usd|money|price|cost|amount|dollars?)\w*)$/i;
      const MONEY_NAME = /usd|cost|price|amount|spend|budget|fee|revenue|margin|money|dollar/i;
      const NOT_MONEY = /pct|percent|ratio|share|count|tokens|calls|_n$|ms$/i;
      const unwrap = (n) => (n && (n.type === "ChainExpression" || n.type === "TSNonNullExpression"
        || n.type === "TSAsExpression") ? unwrap(n.expression) : n);
      /** The name a value is read from: `x`, `r.cost_usd`, `Number(r.cost_usd)`, `(a ?? 0)`; "" when none. */
      const valueName = (n) => {
        const e = unwrap(n);
        if (!e) return "";
        if (e.type === "Identifier") return e.name;
        if (e.type === "MemberExpression") {
          return !e.computed && e.property.type === "Identifier" ? e.property.name : valueName(e.object);
        }
        if (e.type === "CallExpression" && e.arguments.length >= 1) return valueName(e.arguments[0]);
        if (e.type === "LogicalExpression") return valueName(e.left);
        return "";
      };
      /** `x.toFixed(…)` / `x.toLocaleString(…)`: the receiver node, else null. */
      const numberToText = (n) => {
        const e = unwrap(n);
        if (!e || e.type !== "CallExpression") return null;
        const c = unwrap(e.callee);
        if (c.type !== "MemberExpression" || c.computed || c.property.type !== "Identifier") return null;
        return NUMBER_TO_TEXT.has(c.property.name) ? c.object : null;
      };
      const isMoneyName = (name) => !!name && MONEY_NAME.test(name) && !NOT_MONEY.test(name);
      const hasCurrencyStyle = (args) => args.some((a) => a && a.type === "ObjectExpression" && a.properties.some((p) =>
        p.type === "Property" && !p.computed && ((p.key.type === "Identifier" && p.key.name === "style")
          || (p.key.type === "Literal" && p.key.value === "style"))
        && p.value.type === "Literal" && p.value.value === "currency"));
      const startsWithCode = (text) => /^\s?USD\b/.test(text);
      const report = (node, what) => context.report({ node, messageId: "kit", data: { what } });
      const checkFormatterName = (node, name) => {
        if (name && FORMATTER.test(name)) report(node, `local formatter ${name}`);
      };
      return {
        TemplateLiteral(node) {
          node.quasis.forEach((q, i) => {
            if (i >= node.expressions.length) return;
            const text = q.value.cooked ?? q.value.raw;
            if (/\$$/.test(text)) report(node, "\"$\" before a value");
            const next = node.quasis[i + 1];
            if (next && startsWithCode(next.value.cooked ?? next.value.raw) && numberToText(node.expressions[i])) {
              report(node, "toFixed / toLocaleString with USD");
            }
          });
        },
        BinaryExpression(node) {
          if (node.operator !== "+") return;
          const l = node.left;
          const r = node.right;
          if (l.type === "Literal" && typeof l.value === "string" && /\$$/.test(l.value)
            && !(r.type === "Literal")) report(node, "\"$\" + a value");
          if (r.type === "Literal" && typeof r.value === "string" && startsWithCode(r.value) && numberToText(l)) {
            report(node, "toFixed / toLocaleString with USD");
          }
        },
        CallExpression(node) {
          const receiver = numberToText(node);
          if (receiver && isMoneyName(valueName(receiver))) {
            report(node, `${unwrap(node.callee).property.name} on ${valueName(receiver)}`);
            return;
          }
          const c = unwrap(node.callee);
          const isLocale = c.type === "MemberExpression" && !c.computed && c.property.type === "Identifier"
            && c.property.name === "toLocaleString";
          if (isLocale && hasCurrencyStyle(node.arguments)) report(node, "style: currency");
          const isIntl = c.type === "MemberExpression" && !c.computed && c.object.type === "Identifier"
            && c.object.name === "Intl" && c.property.type === "Identifier" && c.property.name === "NumberFormat";
          if (isIntl && hasCurrencyStyle(node.arguments)) report(node, "style: currency");
        },
        NewExpression(node) {
          const c = unwrap(node.callee);
          const isIntl = c.type === "MemberExpression" && !c.computed && c.object.type === "Identifier"
            && c.object.name === "Intl" && c.property.type === "Identifier" && c.property.name === "NumberFormat";
          if (isIntl && hasCurrencyStyle(node.arguments)) report(node, "style: currency");
        },
        FunctionDeclaration(node) {
          if (node.id) checkFormatterName(node.id, node.id.name);
        },
        VariableDeclarator(node) {
          const init = unwrap(node.init);
          if (node.id.type === "Identifier" && init
            && (init.type === "ArrowFunctionExpression" || init.type === "FunctionExpression")) {
            checkFormatterName(node.id, node.id.name);
          }
        },
      };
    },
  },

  "no-raw-font-size": {
    meta: {
      type: "problem",
      docs: { description: "No raw font size in page code; use the kit type scale (TYPE / TEXT, Tailwind token classes)" },
      messages: {
        kit: "Raw font size ({{what}}): use TYPE.<step> or TEXT.<step> from the kit (caption 12, small 13, body 14, h3 16, h2 20, h1 24, metric 30) or the Tailwind token text class, so every page reads one type scale. (AA-1201)",
      },
      schema: [],
    },
    create: (context) => {
      const report = (node, what) => context.report({ node, messageId: "kit", data: { what } });
      return {
        Property(node) {
          const k = propKey(node);
          if (k === "fontSize" || k === "font-size") {
            if (rawLength(node.value)) report(node, "fontSize");
          } else if (k === "font") {
            const t = stringText(node.value);
            if (t != null && FONT_SHORTHAND_SIZE.test(t)) report(node, "font shorthand");
          }
        },
        JSXAttribute(node) {
          if (jsxName(node.name) !== "fontSize" || !node.value) return;
          const v = node.value.type === "JSXExpressionContainer" ? node.value.expression : node.value;
          if (rawLength(v)) report(node, "fontSize attribute");
        },
        ...stringVisitors((node, text) => {
          if (text && TW_TEXT_SIZE.test(text)) report(node, "Tailwind text-[…]");
          else if (text && CSS_FONT_SIZE.test(text)) report(node, "font-size in CSS text");
        }),
      };
    },
  },

  "no-raw-spacing": {
    meta: {
      type: "problem",
      docs: { description: "No raw spacing length in page code; use the kit spacing scale (SPACE / space(), Tailwind scale classes)" },
      messages: {
        kit: "Raw spacing ({{what}}): use SPACE.<name> or space(<step>) from the kit (0, 2, 4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 96) or a Tailwind scale class, so every page keeps one rhythm; negative: negSpace(<step>) or NEG_HAIRLINE, the frame inset: FRAME_INSET. (AA-1201)",
      },
      schema: [],
    },
    create: (context) => {
      const report = (node, what) => context.report({ node, messageId: "kit", data: { what } });
      return {
        Property(node) {
          const k = propKey(node);
          if (SPACING_KEYS.has(k) && rawLength(node.value)) report(node, k);
        },
        ...stringVisitors((node, text) => {
          if (text && TW_SPACING.test(text)) report(node, "Tailwind arbitrary spacing");
        }),
      };
    },
  },

  "no-class-name": rule(
    "No className on JSX in pages (inline preset: inline style + K tokens)",
    `No className on JSX in page code: use inline style with K.<token> and the kit components from ${KIT}. ${REF}`,
    (context) => ({
      JSXAttribute(node) {
        const n = jsxName(node.name);
        if (n !== "className" && n !== "class") return;
        // AA-1199: the root layout's <html> / <body> carry the next/font variable classes (core/fonts.ts KIT_FONT_CLASS).
        const tag = node.parent && node.parent.type === "JSXOpeningElement" ? jsxName(node.parent.name) : "";
        if (tag === "html" || tag === "body") return;
        context.report({ node, messageId: "kit" });
      },
    }),
  ),
};

export const plugin = { meta: { name: "aa-kit", version: "1.4.0" }, rules: RULES };

const SHARED = [
  "no-raw-main", "no-raw-table", "no-raw-dialog", "no-hex-colour", "no-hand-styled-button", "no-raw-aa-var",
  "no-aa-var-definition", "no-legacy-kit",
];
/** ADR 0016 decision 7: `inline` = CIS admin, portal, CRM web; `tailwind` = Booking, TripPlanner. */
export const PRESETS = { inline: [...SHARED, "no-class-name"], tailwind: SHARED };

/** Rules in the plugin but in no preset yet (see rule 8 above): an app opts in with `kitConfig({ …, rules: STAGED_RULES })`
 *  in the same PR that freezes its existing uses in eslint-suppressions.json. */
export const STAGED_RULES = { "aa-kit/no-raw-form-control": "error" };

/** Rule 10 (AA-1199), staged on its own: STAGED_RULES is already on in every consumer, so adding it there would turn
 *  their lint red on the next kit sync. An app adds `...ACCENT_TEXT_RULES` in the PR that freezes its existing uses. */
export const ACCENT_TEXT_RULES = { "aa-kit/no-accent-text": "error" };

/** Rule 11 (AA-1217), staged on its own like rule 10: an app adds `...NATIVE_DIALOG_RULES` in the PR that removes or
 *  freezes (eslint-suppressions.json) its existing browser confirm() / alert() / prompt() calls. */
export const NATIVE_DIALOG_RULES = { "aa-kit/no-native-dialog": "error" };

/** Rules 12-13 (AA-1201), staged on their own like rules 10 and 11: an app adds `...SCALE_RULES` in the PR that freezes
 *  its existing raw font sizes and spacing in eslint-suppressions.json (`npx eslint --suppress-rule aa-kit/no-raw-font-size
 *  --suppress-rule aa-kit/no-raw-spacing`); the counts then only shrink, one codemod PR at a time. */
export const SCALE_RULES = { "aa-kit/no-raw-font-size": "error", "aa-kit/no-raw-spacing": "error" };

/** Rule 14 (AA-1227), staged on its own like rules 10-13: an app adds `...BRAND_RULES` in the PR that removes or freezes
 *  (eslint-suppressions.json) its existing BRAND uses. */
export const BRAND_RULES = { "aa-kit/no-brand-object": "error" };

/** Rule 15 (AA-1248), staged on its own like rules 10-14: an app adds `...MONEY_RULES` in the PR that folds (or freezes
 *  in eslint-suppressions.json) its local money formatters into the kit formatMoney / formatUsd / Money. */
export const MONEY_RULES = { "aa-kit/no-raw-money": "error" };

/** Rule 15 alone on `files` (shared code outside the page preset's files: lib/; AA-1248). */
export function moneyConfig({ files, ignores = [] }) {
  if (!Array.isArray(files) || files.length === 0) throw new Error("eslint-kit: moneyConfig needs `files`");
  return { name: "aa-kit/money", files, ignores, plugins: { "aa-kit": plugin }, rules: { ...MONEY_RULES } };
}

/** Rule 14 alone on `files` (code outside the page preset's files: components/, lib/; S308 review). */
export function brandConfig({ files, ignores = [] }) {
  if (!Array.isArray(files) || files.length === 0) throw new Error("eslint-kit: brandConfig needs `files`");
  return { name: "aa-kit/brand", files, ignores, plugins: { "aa-kit": plugin }, rules: { ...BRAND_RULES } };
}

/** The rule map of a preset, every rule at `severity` (default "error"). */
export function kitRules(preset, severity = "error") {
  const names = PRESETS[preset];
  if (!names) throw new Error(`eslint-kit: unknown preset "${preset}" (${Object.keys(PRESETS).join(", ")})`);
  return Object.fromEntries(names.map((n) => [`aa-kit/${n}`, severity]));
}

/** One flat-config object: the plugin plus a preset on `files` minus `ignores`; `rules` overrides single rules. */
export function kitConfig({ preset, files, ignores = [], severity = "error", rules = {} }) {
  if (!Array.isArray(files) || files.length === 0) throw new Error("eslint-kit: kitConfig needs `files`");
  return {
    name: `aa-kit/${preset}`,
    files,
    ignores,
    plugins: { "aa-kit": plugin },
    rules: { ...kitRules(preset, severity), ...rules },
  };
}

export default plugin;
