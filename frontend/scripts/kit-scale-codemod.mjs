// frontend/scripts/kit-scale-codemod.mjs — move raw font sizes and spacing in page code onto the kit scales (AA-1288).
//
// AA-1201 added the productive type scale (TYPE: caption 12, small 13, body 14, h3 16, h2 20, h1 24, metric 28) and the
// 4 px spacing scale (SPACE / space(): 2, 4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 96) to core/tokens.ts, with the lint
// rules aa-kit/no-raw-font-size and aa-kit/no-raw-spacing and every existing literal frozen in eslint-suppressions.json.
// This codemod rewrites the literals those rules report into tokens, so the suppressions can be pruned:
//
//   fontSize: 13            -> fontSize: TYPE.small         (on the scale: pixel-identical, the tokens are rem of 16)
//   fontSize: "12.5px"      -> fontSize: TYPE.small         (snap, S300 audit M1: half steps to the nearest step,
//   fontSize: 11            -> fontSize: TYPE.caption        sizes under 12 px up to the 12 px floor)
//   padding: "8px 12px"     -> padding: `${SPACE.sm} ${SPACE.md}`
//   gap: compact ? 4 : 8    -> gap: compact ? SPACE.xs : SPACE.sm
//
// Not rewritten by default (they stay in the suppressions for a reviewed slice): off-scale spacing (6, 10, 14 px ...),
// font sizes the audit did not snap (15, 17, 18, 22 px ...), and every size inside a JSX attribute that is not a style
// (`tick={{ fontSize: 11 }}` on a chart, `<text fontSize={11}>`: SVG presentation attributes). Never rewritten: negative
// margins (the kit has no negative token), em units, unitless number strings (invalid CSS today, so a token would change
// what renders), template literals with expressions, arithmetic, the `font` shorthand and CSS text. A file that already
// defines its own TYPE, SPACE or space is skipped. The token names are imported from the app's kit barrel (app/_kit),
// added to an existing barrel import when there is one.
//
// The reviewed mode (AA-1288 slice 2), --off-scale: every positive spacing length snaps to the nearest SPACE step and
// every font size to the nearest TYPE step, a tie going to the SMALLER step (6 -> 4, 10 -> 8, 14 -> 12, 18 -> 16 px;
// font 15 -> 14, 18 -> 16, 22 -> 20, 26 -> 24). A smaller step never adds overflow, and one rule for both scales keeps
// the result predictable. 36 px, the kit frame inset, is never snapped (FRAME_ALIGNED_PX: a split-page header repeats
// it to line up with the frame). A non-zero length never snaps to 0 (1 px -> 2); font sizes under 12 px go up to the 12 px
// floor and above 28 px down to 28 (metric). The audit's half-step table (FONT_SNAP: 12.5 -> 13, 13.5 -> 14) keeps
// precedence, so slice 1 and slice 2 agree. --svg also rewrites SVG presentation attributes (a chart's tick fontSize,
// `<text fontSize={11}>`): var() resolves in a presentation attribute in current browsers (checked in Chromium: font-size
// "var(--x)" computes to the variable's size), and the kit lint allows no inline disable for them.
//
// Run from frontend/ (then `npx eslint --prune-suppressions` and `npx tsc --noEmit`):
//   node scripts/kit-scale-codemod.mjs [--no-snap] [--off-scale] [--svg] [--dry] [--exclude <path>]... [paths... (default: app)]

import { dirname, relative, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));

/** Font sizes on the productive scale (px -> TYPE step). */
export const FONT_STEPS = { 12: "caption", 13: "small", 14: "body", 16: "h3", 20: "h2", 24: "h1", 28: "metric" };
/** Off-scale font sizes the S300 audit (M1) moves: half steps to the nearest step, labels under 12 px to the floor. */
export const FONT_SNAP = { 9.5: "caption", 10: "caption", 10.5: "caption", 11: "caption", 11.5: "caption", 12.5: "small", 13.5: "body" };
/** Spacing steps (px -> token expression), the names tokens.ts gives them (20 px has no name: space(5)). */
export const SPACE_EXPR = {
  2: 'SPACE["2xs"]', 4: "SPACE.xs", 8: "SPACE.sm", 12: "SPACE.md", 16: "SPACE.lg", 20: "space(5)", 24: "SPACE.xl",
  32: 'SPACE["2xl"]', 40: 'SPACE["3xl"]', 48: 'SPACE["4xl"]', 64: 'SPACE["5xl"]', 96: 'SPACE["6xl"]',
};
const FONT_PX = Object.keys(FONT_STEPS).map(Number).sort((a, b) => a - b);
const SPACE_PX = Object.keys(SPACE_EXPR).map(Number).sort((a, b) => a - b);

/** The step of `steps` (ascending) nearest to `px`; a tie goes to the smaller step. */
export function nearestStep(px, steps) {
  let best = steps[0];
  for (const s of steps) if (Math.abs(s - px) < Math.abs(best - px)) best = s;
  return best;
}

/** Lengths the off-scale snap never moves: 36 px is the kit PageFrame's desktop inset (core/PageFrame.tsx, 28 / 36 / 56
 *  px), which split-page headers and inner panes repeat so their text lines up with every other page; snapping it to
 *  32 would misalign them. The codemod leaves them for a hand edit to the kit token FRAME_INSET (core/tokens.ts,
 *  `isPhone ? SPACE.lg : FRAME_INSET`); negative margins likewise go by hand to negSpace(step) / NEG_HAIRLINE. */
export const FRAME_ALIGNED_PX = new Set([36]);

/** The SPACE expression for a positive spacing length in px, or null. `offScale` snaps any length (--off-scale)
 *  except the frame-aligned ones. */
export function spaceExpr(px, offScale = false) {
  if (!(px > 0)) return null;
  if (SPACE_EXPR[px]) return SPACE_EXPR[px];
  return offScale && !FRAME_ALIGNED_PX.has(px) ? SPACE_EXPR[nearestStep(px, SPACE_PX)] : null;
}

const FONT_KEYS = new Set(["fontSize", "font-size"]);
const SPACING_KEYS = new Set(["gap", "rowGap", "columnGap", "row-gap", "column-gap"].concat(
  ...["padding", "margin"].map((b) => ["", "Top", "Right", "Bottom", "Left", "Inline", "Block", "InlineStart",
    "InlineEnd", "BlockStart", "BlockEnd"].flatMap((s) => [b + s, s ? `${b}-${s.replace(/([a-z])([A-Z])/g, "$1-$2").toLowerCase()}` : b])),
));
/** A px or rem length, the only units converted (em depends on the parent size). */
const LENGTH = /^(\d*\.?\d+)(px|rem)$/;

/** px of one CSS token ("13px", "0.75rem"), 0 for "0", else null. */
export function tokenPx(tok) {
  if (tok === "0") return 0;
  const m = LENGTH.exec(tok);
  if (!m) return null;
  const n = Number.parseFloat(m[1]);
  return m[2] === "rem" ? n * 16 : n;
}

/** The TYPE expression for a font size in px, or null. `snap` allows the audit's off-scale moves; `offScale` (which
 *  implies them) snaps any other positive size to the nearest step (--off-scale). */
export function fontExpr(px, snap = true, offScale = false) {
  let step = FONT_STEPS[px] ?? (snap || offScale ? FONT_SNAP[px] : undefined);
  if (!step && offScale && px > 0) step = FONT_STEPS[nearestStep(px, FONT_PX)];
  return step ? `TYPE.${step}` : null;
}

const KEEP = { keep: true };
const nameOf = (expr) => (expr.startsWith("space(") ? "space" : "SPACE");

/** The token for one raw size in px, or null: { text, names, px, to }. `mode`: { snap, offScale }. */
function leafFor(px, kind, mode) {
  const expr = kind === "font" ? fontExpr(px, mode.snap, mode.offScale) : spaceExpr(px, mode.offScale);
  if (!expr) return null;
  return { text: expr, names: new Set([kind === "font" ? "TYPE" : nameOf(expr)]), px, to: expr };
}

/** One token of a spacing shorthand: its text in the new template ("auto", "0", "${SPACE.sm}"), or null. */
function shorthandPart(tok, names, mode) {
  if (tok === "auto") return "auto";
  const px = tokenPx(tok);
  if (px === 0) return "0";
  const expr = px == null ? null : spaceExpr(px, mode.offScale);
  if (!expr) return null;
  names.add(nameOf(expr));
  return `\${${expr}}`;
}

/** A spacing string: "8px" -> SPACE.sm, "8px 12px" -> `${SPACE.sm} ${SPACE.md}`; null when a length is off the scale. */
function convertSpacingString(toks, mode) {
  const names = new Set();
  const parts = toks.map((t) => shorthandPart(t, names, mode));
  if (parts.includes(null)) return null;
  if (!names.size) return KEEP;
  return { text: parts.length === 1 ? parts[0].slice(2, -1) : `\`${parts.join(" ")}\``, names };
}

/** A string literal: a font size ("12.5px") or a spacing value / shorthand. Unitless number strings are not CSS
 *  lengths (the browser drops them today), so they stay. */
function convertString(value, kind, mode) {
  const toks = value.trim().split(/\s+/);
  if (!toks.some((t) => /\d/.test(t) && t !== "0")) return KEEP;
  if (kind === "space") return convertSpacingString(toks, mode);
  const px = toks.length === 1 ? tokenPx(toks[0]) : null;
  return px ? leafFor(px, kind, mode) : null;
}

/** Two branches (ternary, `||` / `??`): converted only when every raw branch has a token. `join` builds the text. */
function convertPair(left, right, kind, src, mode, join) {
  const a = convertLeaf(left, kind, src, mode);
  const b = convertLeaf(right, kind, src, mode);
  if (!a || !b) return null;
  if (a.keep && b.keep) return KEEP;
  const text = (r, n) => (r.keep ? src.getText(n) : r.text);
  return {
    text: join(text(a, left), text(b, right)),
    names: new Set([...(a.names ?? []), ...(b.names ?? [])]),
    parts: [a, b].filter((r) => !r.keep),
  };
}

/** Node types that never hold a raw literal themselves (an identifier, TYPE.body, space(2)). */
const NOT_RAW = new Set(["Identifier", "MemberExpression", "CallExpression", "ChainExpression"]);

/** How a value converts: { text, names, ... } for a raw size with a token, KEEP for a value with no raw size, null
 *  when it holds a raw size this codemod leaves (off the scale, arithmetic, unary minus, templates, casts). */
function convertLeaf(node, kind, src, mode) {
  if (node.type === "Literal") {
    if (typeof node.value === "number") return node.value === 0 ? KEEP : leafFor(node.value, kind, mode);
    return typeof node.value === "string" ? convertString(node.value, kind, mode) : null;
  }
  if (node.type === "ConditionalExpression") {
    return convertPair(node.consequent, node.alternate, kind, src, mode,
      (a, b) => `${src.getText(node.test)} ? ${a} : ${b}`);
  }
  if (node.type === "LogicalExpression") {
    return convertPair(node.left, node.right, kind, src, mode, (a, b) => `${a} ${node.operator} ${b}`);
  }
  return NOT_RAW.has(node.type) ? KEEP : null;
}

/** The static key of an object property ("fontSize", "padding-top"); "" for a computed key. */
function propKey(node) {
  if (node.computed) return "";
  if (node.key.type === "Identifier") return node.key.name;
  if (node.key.type === "Literal") return String(node.key.value);
  return "";
}

const jsxName = (n) => (n.type === "JSXIdentifier" ? n.name : n.type === "JSXNamespacedName" ? `${n.namespace.name}:${n.name.name}` : "");
/** False when the property sits under a JSX attribute that is not a style (a chart's `tick={{ fontSize }}`). */
function inStyleContext(node) {
  for (let p = node.parent; p; p = p.parent) {
    if (p.type === "JSXAttribute") {
      const n = jsxName(p.name);
      return n === "style" || /Style$/.test(n);
    }
  }
  return true;
}

/** Where a new first import goes in a file with no import or directive: above the doc comment attached to the first
 *  statement (the comment run right above it), below the file's header comment. */
function firstAnchor(sc, program) {
  const first = program.body[0];
  if (!first) return program;
  const comments = sc.getCommentsBefore(first);
  let anchor = first;
  for (let i = comments.length - 1; i >= 0; i--) {
    if (comments[i].loc.end.line < anchor.loc.start.line - 1) break;
    anchor = comments[i];
  }
  // The run reaches the file's first comment: that is the header, keep it above the import.
  return anchor === comments[0] ? first : anchor;
}

/** True when `name` resolves, from `node`, to something other than a module-level binding. */
function shadowed(sourceCode, node, name) {
  for (let s = sourceCode.getScope(node); s && s.type !== "module" && s.type !== "global"; s = s.upper) {
    if (s.set.has(name)) return true;
  }
  return false;
}

/** Counters of the last run (module level: ESLint clones rule options, so an object passed there is not shared). */
export const STATS = { files: new Set(), font: {}, space: 0, spaceSnaps: {}, skippedFiles: [] };

/** Where the token names come from for one file. Page code: the kit barrel (app/_kit), or core/tokens (which the
 *  barrel re-exports) when the page imports only kit core modules, so a test that transpiles the page next to the core
 *  alone keeps resolving it. Inside the kit itself (the CIS shell under app/_kit): always core/tokens, since a barrel
 *  import from inside the kit is a cycle. */
function importPlan(program, filename, kitDir) {
  const fileDir = dirname(filename);
  const tokensFile = resolve(kitDir, "core/tokens");
  const inKit = !relative(kitDir, fileDir).startsWith("..");
  const resolved = (v) => {
    if (v === "@/app/_kit") return kitDir;
    if (v.startsWith("@/")) return resolve(FRONTEND, v.slice(2));
    return v.startsWith(".") ? resolve(fileDir, v) : null;
  };
  const sourceOf = (decl) => resolved(String(decl.source.value));
  const isSource = (decl) => {
    const r = sourceOf(decl);
    return r === tokensFile || (!inKit && r === kitDir);
  };
  const imports = program.body.filter((s) => s.type === "ImportDeclaration");
  const coreOnly = !imports.some((d) => sourceOf(d) === kitDir)
    && imports.some((d) => (sourceOf(d) ?? "").startsWith(`${kitDir}/core/`));
  const named = imports.filter((d) => d.importKind !== "type" && isSource(d)
    && d.specifiers.some((x) => x.type === "ImportSpecifier"));
  return {
    imports,
    isSource,
    // Prefer the barrel import when the file has both.
    existing: named.find((d) => sourceOf(d) !== tokensFile) ?? named[0],
    target: inKit || coreOnly ? tokensFile : kitDir,
    fileDir,
  };
}

/** True when the module binds `name` to the kit's own export of that name (an import from the barrel or core/tokens). */
function isKitImport(variable, name, plan) {
  const def = variable.defs[0];
  if (def?.type !== "ImportBinding" || def.parent.importKind === "type" || !plan.isSource(def.parent)) return false;
  return def.node.type === "ImportSpecifier" && (def.node.imported.name ?? def.node.imported.value) === name;
}

/** The names the file already imports from the kit, or null when the file binds one of them to something else. */
function namesInScope(sc, needed, plan) {
  const moduleScope = sc.scopeManager.globalScope.childScopes.find((s) => s.type === "module")
    ?? sc.scopeManager.globalScope;
  const have = new Set();
  for (const name of needed) {
    const v = moduleScope.set.get(name);
    if (!v) continue;
    if (!isKitImport(v, name, plan)) return null;
    have.add(name);
  }
  return have;
}

/** The fix that brings `missing` into scope: added to the existing kit import, or a new import line. */
function importFix(fixer, sc, program, plan, missing) {
  if (plan.existing) {
    const named = plan.existing.specifiers.filter((x) => x.type === "ImportSpecifier");
    return fixer.insertTextAfter(named[named.length - 1], `, ${missing.join(", ")}`);
  }
  let rel = relative(plan.fileDir, plan.target).split("\\").join("/");
  if (!rel.startsWith(".")) rel = `./${rel}`;
  const line = `import { ${missing.join(", ")} } from "${rel}";`;
  const last = plan.imports[plan.imports.length - 1];
  if (last) return fixer.insertTextAfter(last, `\n${line}`);
  const directives = program.body.filter((s) => s.type === "ExpressionStatement" && s.directive);
  const d = directives[directives.length - 1];
  return d ? fixer.insertTextAfter(d, `\n\n${line}`) : fixer.insertTextBefore(firstAnchor(sc, program), `${line}\n\n`);
}

/** Every converted leaf of a result (a ternary holds two; a spacing shorthand counts as one leaf with no px). */
const leavesOf = (r) => (r.parts ? r.parts.flatMap(leavesOf) : [r]);

function count(stats, filename, converted) {
  stats.files.add(relative(FRONTEND, filename));
  for (const p of converted) {
    for (const leaf of leavesOf(p.r)) {
      if (p.kind !== "font") stats.space += 1;
      if (leaf.px == null) continue;
      const same = p.kind === "font" ? FONT_STEPS[leaf.px] : SPACE_EXPR[leaf.px];
      const key = `${leaf.px} -> ${leaf.to} (${same ? "same size" : "snap"})`;
      const bucket = p.kind === "font" ? stats.font : stats.spaceSnaps;
      bucket[key] = (bucket[key] ?? 0) + 1;
    }
  }
}

/** The values found in one file, rewritten at Program:exit (when the file's imports and scopes are known). */
function finishFile(context, program, pending, opts, stats) {
  const sc = context.sourceCode;
  const where = relative(FRONTEND, context.filename);
  const plan = importPlan(program, context.filename, opts.kitDir ?? resolve(FRONTEND, "app/_kit"));
  const have = namesInScope(sc, new Set(pending.flatMap((p) => [...p.r.names])), plan);
  if (!have) {
    stats?.skippedFiles.push(`${where} (defines its own TYPE / SPACE / space)`);
    return;
  }
  const safe = pending.filter((p) => ![...p.r.names].some((n) => shadowed(sc, p.node, n)));
  if (safe.length < pending.length) stats?.skippedFiles.push(`${where} (shadowed name, ${pending.length - safe.length} values)`);
  if (!safe.length) return;
  const missing = [...new Set(safe.flatMap((p) => [...p.r.names]))].filter((n) => !have.has(n)).sort();
  context.report({
    node: program,
    messageId: "m",
    data: { what: "kit scale codemod" },
    fix(fixer) {
      const fixes = safe.map((p) => fixer.replaceText(p.node, p.r.text));
      if (missing.length) fixes.push(importFix(fixer, sc, program, plan, missing));
      return fixes;
    },
  });
  if (stats) count(stats, context.filename, safe);
}

/** The value of a JSX attribute `fontSize={11}` / `fontSize="11"` (an SVG presentation attribute), or null. */
function svgFontValue(node) {
  if (jsxName(node.name) !== "fontSize" || !node.value) return null;
  if (node.value.type === "Literal") return node.value;
  return node.value.type === "JSXExpressionContainer" ? node.value.expression : null;
}

/** A JSX attribute `fontSize` (--svg): its converted value wrapped in an expression container. */
function svgAttributeFix(node, context, mode) {
  const value = svgFontValue(node);
  if (!value) return null;
  const literal = value.type === "Literal" && typeof value.value === "string" && /^\s*\d*\.?\d+\s*$/.test(value.value);
  const r = literal ? leafFor(Number(value.value), "font", mode) : convertLeaf(value, "font", context.sourceCode, mode);
  if (!r || r.keep) return null;
  return { node: node.value, kind: "font", r: { ...r, text: `{${r.text}}` } };
}

/** The fix-producing rule. Options: [{ snap, offScale, svg, kitDir, stats }] (offScale: the reviewed nearest-step
 *  snap; svg: also SVG presentation attributes; kitDir: absolute path of app/_kit; stats: false keeps STATS untouched,
 *  for tests). */
export const codemodRule = {
  meta: { type: "suggestion", fixable: "code", schema: false, messages: { m: "{{what}}" } },
  create(context) {
    const opts = context.options[0] ?? {};
    const mode = { snap: opts.snap !== false, offScale: opts.offScale === true };
    const stats = opts.stats === false ? null : STATS;
    const pending = [];
    return {
      Property(node) {
        const k = propKey(node);
        const kind = FONT_KEYS.has(k) ? "font" : SPACING_KEYS.has(k) ? "space" : null;
        if (!kind || !(opts.svg || inStyleContext(node))) return;
        const r = convertLeaf(node.value, kind, context.sourceCode, mode);
        if (r && !r.keep) pending.push({ node: node.value, kind, r });
      },
      JSXAttribute(node) {
        const p = opts.svg ? svgAttributeFix(node, context, mode) : null;
        if (p) pending.push(p);
      },
      "Program:exit"(program) {
        if (pending.length) finishFile(context, program, pending, opts, stats);
      },
    };
  },
};

/** The command line: flags, `--exclude <path>` pairs, and the paths to rewrite. */
function parseArgs(argv) {
  const excludes = [];
  const paths = [];
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--exclude") excludes.push(argv[++i]);
    else if (!argv[i].startsWith("--")) paths.push(argv[i]);
  }
  const has = (flag) => argv.includes(flag);
  return { snap: !has("--no-snap"), offScale: has("--off-scale"), svg: has("--svg"), dry: has("--dry"), excludes, paths };
}

/** The run summary: files and values rewritten, each font move and off-scale spacing snap, and the skipped files. */
function printStats(stats, dry) {
  const fontTotal = Object.values(stats.font).reduce((a, b) => a + b, 0);
  console.log(`kit-scale-codemod${dry ? " (dry run)" : ""}: ${stats.files.size} files, ${fontTotal} font sizes, ${stats.space} spacing values`);
  for (const [k, n] of Object.entries(stats.font).sort()) console.log(`  font ${k}: ${n}`);
  for (const [k, n] of Object.entries(stats.spaceSnaps).sort()) if (!SPACE_EXPR[Number.parseFloat(k)]) console.log(`  space ${k}: ${n}`);
  for (const s of stats.skippedFiles) console.log(`  skipped: ${s}`);
}

async function main(argv) {
  const { ESLint } = await import("eslint");
  const tsParser = (await import("@typescript-eslint/parser")).default;
  const { snap, offScale, svg, dry, excludes, paths } = parseArgs(argv);
  const eslint = new ESLint({
    cwd: FRONTEND,
    overrideConfigFile: true,
    fix: !dry,
    overrideConfig: [
      {
        files: ["**/*.{ts,tsx}"],
        ignores: ["app/_kit/core/**", "app/global-error.tsx", "**/*.d.ts", ...excludes],
        languageOptions: { parser: tsParser, parserOptions: { ecmaFeatures: { jsx: true } } },
        linterOptions: { reportUnusedDisableDirectives: "off" },
        plugins: { codemod: { rules: { scale: codemodRule } } },
        rules: { "codemod/scale": ["error", { snap, offScale, svg, kitDir: resolve(FRONTEND, "app/_kit") }] },
      },
    ],
  });
  const results = await eslint.lintFiles(paths.length ? paths : ["app"]);
  if (!dry) await ESLint.outputFixes(results);
  printStats(STATS, dry);
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  main(process.argv.slice(2)).catch((e) => {
    console.error(e);
    process.exit(1);
  });
}
