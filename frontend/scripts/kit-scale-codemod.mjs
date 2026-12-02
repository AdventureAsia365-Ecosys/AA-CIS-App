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
// Not rewritten (they stay in the suppressions for a later, reviewed slice): off-scale spacing (6, 10, 14 px ...),
// negative margins, font sizes the audit did not snap (15, 17, 18, 22 px ...), em units, unitless number strings
// (invalid CSS today, so a token would change what renders), template literals with expressions, arithmetic, the
// `font` shorthand, CSS text, and every size inside a JSX attribute that is not a style (`tick={{ fontSize: 11 }}` on a
// chart is an SVG presentation attribute, where var() does not resolve). A file that already defines its own TYPE,
// SPACE or space is skipped. The token names are imported from the app's kit barrel (app/_kit), added to an existing
// barrel import when there is one.
//
// Run from frontend/ (then `npx eslint --prune-suppressions` and `npx tsc --noEmit`):
//   node scripts/kit-scale-codemod.mjs [--no-snap] [--dry] [--exclude <path>]... [paths... (default: app)]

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

/** The TYPE expression for a font size in px, or null. `snap` allows the audit's off-scale moves. */
export function fontExpr(px, snap = true) {
  const step = FONT_STEPS[px] ?? (snap ? FONT_SNAP[px] : undefined);
  return step ? `TYPE.${step}` : null;
}

/** How one value leaf converts: { text, names, change } for a raw literal, { keep: true } for a non-raw leaf, null when
 *  the leaf is raw but has no token. `kind` is "font" or "space". */
function convertLeaf(node, kind, src, snap) {
  if (node.type === "Literal" && typeof node.value === "number") {
    if (node.value === 0) return { keep: true };
    const px = node.value;
    return leafFor(px, kind, snap);
  }
  if (node.type === "Literal" && typeof node.value === "string") {
    const toks = node.value.trim().split(/\s+/);
    if (!toks.some((t) => /\d/.test(t) && t !== "0")) return { keep: true };
    if (kind === "font") {
      if (toks.length !== 1) return null;
      const px = tokenPx(toks[0]);
      return px == null || px === 0 ? null : leafFor(px, kind, snap);
    }
    const parts = [];
    const names = new Set();
    let raw = false;
    for (const t of toks) {
      if (t === "auto") { parts.push("auto"); continue; }
      const px = tokenPx(t);
      if (px == null) return null;
      if (px === 0) { parts.push("0"); continue; }
      const expr = SPACE_EXPR[px];
      if (!expr) return null;
      raw = true;
      names.add(expr.startsWith("space(") ? "space" : "SPACE");
      parts.push(`\${${expr}}`);
    }
    if (!raw) return { keep: true };
    const text = parts.length === 1 ? parts[0].slice(2, -1) : `\`${parts.join(" ")}\``;
    return { text, names, change: `${node.value.trim()}` };
  }
  if (node.type === "ConditionalExpression") {
    const a = convertLeaf(node.consequent, kind, src, snap);
    const b = convertLeaf(node.alternate, kind, src, snap);
    if (!a || !b) return null;
    if (a.keep && b.keep) return { keep: true };
    const t = (r, n) => (r.keep ? src.getText(n) : r.text);
    return {
      text: `${src.getText(node.test)} ? ${t(a, node.consequent)} : ${t(b, node.alternate)}`,
      names: new Set([...(a.names ?? []), ...(b.names ?? [])]),
      change: [a.change, b.change].filter(Boolean).join(", "),
      parts: [a, b].filter((r) => !r.keep),
    };
  }
  if (node.type === "LogicalExpression") {
    const a = convertLeaf(node.left, kind, src, snap);
    const b = convertLeaf(node.right, kind, src, snap);
    if (!a || !b) return null;
    if (a.keep && b.keep) return { keep: true };
    const t = (r, n) => (r.keep ? src.getText(n) : r.text);
    return {
      text: `${t(a, node.left)} ${node.operator} ${t(b, node.right)}`,
      names: new Set([...(a.names ?? []), ...(b.names ?? [])]),
      change: [a.change, b.change].filter(Boolean).join(", "),
      parts: [a, b].filter((r) => !r.keep),
    };
  }
  // Identifiers, members, calls: not raw. Anything else that may hold a raw size (arithmetic, unary minus, template
  // literals, `as` casts) is left for a hand edit.
  if (["Identifier", "MemberExpression", "CallExpression", "ChainExpression"].includes(node.type)) return { keep: true };
  return null;
}

function leafFor(px, kind, snap) {
  if (kind === "font") {
    const expr = fontExpr(px, snap);
    return expr ? { text: expr, names: new Set(["TYPE"]), change: `${px}`, px, to: expr } : null;
  }
  const expr = SPACE_EXPR[px];
  return expr ? { text: expr, names: new Set([expr.startsWith("space(") ? "space" : "SPACE"]), change: `${px}` } : null;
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
export const STATS = { files: new Set(), font: {}, space: 0, skippedFiles: [] };

/** The fix-producing rule. Options: [{ snap, kitDir }] (kitDir: absolute path of app/_kit). */
export const codemodRule = {
  meta: { type: "suggestion", fixable: "code", schema: false, messages: { m: "{{what}}" } },
  create(context) {
    const opts = context.options[0] ?? {};
    const snap = opts.snap !== false;
    const stats = opts.stats === false ? null : STATS;
    const sc = context.sourceCode;
    const filename = context.filename;
    const pending = [];
    return {
      Property(node) {
        const k = propKey(node);
        const kind = FONT_KEYS.has(k) ? "font" : SPACING_KEYS.has(k) ? "space" : null;
        if (!kind || node.value.type === "ObjectExpression") return;
        if (!inStyleContext(node)) return;
        const r = convertLeaf(node.value, kind, sc, snap);
        if (!r || r.keep) return;
        pending.push({ node: node.value, kind, r });
      },
      "Program:exit"(program) {
        if (!pending.length) return;
        const needed = new Set(pending.flatMap((p) => [...p.r.names]));
        const kitDir = opts.kitDir ?? resolve(FRONTEND, "app/_kit");
        const fileDir = dirname(filename);
        // Where the names come from: the kit barrel (app/_kit) for page code, or core/tokens (which the barrel
        // re-exports). Inside the kit itself (the CIS shell under app/_kit) always core/tokens: a barrel import from
        // inside the kit is a cycle. A page that imports only kit core modules (no barrel) gets core/tokens too, so a
        // test that transpiles the page next to the core alone keeps resolving it.
        const tokensFile = resolve(kitDir, "core/tokens");
        const inKit = !relative(kitDir, fileDir).startsWith("..");
        const resolved = (v) => (v === "@/app/_kit" ? kitDir : v.startsWith("@/") ? resolve(FRONTEND, v.slice(2))
          : v.startsWith(".") ? resolve(fileDir, v) : null);
        const isBarrel = (srcValue) => {
          const r = resolved(srcValue);
          return r === tokensFile || (!inKit && r === kitDir);
        };
        const importsKit = (want) => program.body.some((s) => s.type === "ImportDeclaration" && want(resolved(String(s.source.value))));
        const coreOnly = !importsKit((r) => r === kitDir) && importsKit((r) => r != null && r.startsWith(`${kitDir}/core/`));
        const target = inKit || coreOnly ? tokensFile : kitDir;
        const imports = program.body.filter((s) => s.type === "ImportDeclaration");
        // Names already bound in the module: fine only when they are the barrel's own export.
        const moduleScope = sc.scopeManager.globalScope.childScopes.find((s) => s.type === "module")
          ?? sc.scopeManager.globalScope;
        const have = new Set();
        for (const name of needed) {
          const v = moduleScope.set.get(name);
          if (!v) continue;
          const def = v.defs[0];
          const ok = def?.type === "ImportBinding" && def.parent.importKind !== "type"
            && isBarrel(String(def.parent.source.value))
            && def.node.type === "ImportSpecifier" && (def.node.imported.name ?? def.node.imported.value) === name;
          if (!ok) {
            if (stats) stats.skippedFiles.push(`${relative(FRONTEND, filename)} (own ${name})`);
            return;
          }
          have.add(name);
        }
        const safe = pending.filter((p) => ![...p.r.names].some((n) => shadowed(sc, p.node, n)));
        if (stats && safe.length < pending.length) stats.skippedFiles.push(`${relative(FRONTEND, filename)} (shadowed name, ${pending.length - safe.length} values)`);
        if (!safe.length) return;
        const missing = [...new Set(safe.flatMap((p) => [...p.r.names]))].filter((n) => !have.has(n)).sort();
        const candidates = imports.filter((s) => s.importKind !== "type" && isBarrel(String(s.source.value))
          && s.specifiers.some((x) => x.type === "ImportSpecifier"));
        // Prefer the barrel import when the file has both.
        const barrel = candidates.find((s) => resolved(String(s.source.value)) !== tokensFile) ?? candidates[0];
        context.report({
          node: program,
          messageId: "m",
          data: { what: "kit scale codemod" },
          fix(fixer) {
            const fixes = safe.map((p) => fixer.replaceText(p.node, p.r.text));
            if (missing.length) {
              if (barrel) {
                const named = barrel.specifiers.filter((x) => x.type === "ImportSpecifier");
                fixes.push(fixer.insertTextAfter(named[named.length - 1], `, ${missing.join(", ")}`));
              } else {
                let rel = relative(fileDir, target).split("\\").join("/");
                if (!rel.startsWith(".")) rel = `./${rel}`;
                const line = `import { ${missing.join(", ")} } from "${rel}";`;
                const last = imports[imports.length - 1];
                if (last) fixes.push(fixer.insertTextAfter(last, `\n${line}`));
                else {
                  const directives = program.body.filter((s) => s.type === "ExpressionStatement" && s.directive);
                  const d = directives[directives.length - 1];
                  fixes.push(d ? fixer.insertTextAfter(d, `\n\n${line}`) : fixer.insertTextBefore(firstAnchor(sc, program), `${line}\n\n`));
                }
              }
            }
            return fixes;
          },
        });
        if (stats) {
          stats.files.add(relative(FRONTEND, filename));
          for (const p of safe) {
            const leaves = p.r.parts ?? [p.r];
            for (const leaf of leaves) {
              if (p.kind === "font") {
                const key = FONT_STEPS[leaf.px] ? `${leaf.px} -> ${leaf.to} (same size)` : `${leaf.px} -> ${leaf.to} (snap)`;
                stats.font[key] = (stats.font[key] ?? 0) + 1;
              } else {
                stats.space += 1;
              }
            }
          }
        }
      },
    };
  },
};

async function main(argv) {
  const { ESLint } = await import("eslint");
  const tsParser = (await import("@typescript-eslint/parser")).default;
  const args = [...argv];
  const snap = !args.includes("--no-snap");
  const dry = args.includes("--dry");
  const excludes = [];
  const paths = [];
  for (let i = 0; i < args.length; i++) {
    if (args[i] === "--exclude") excludes.push(args[++i]);
    else if (!args[i].startsWith("--")) paths.push(args[i]);
  }
  const stats = STATS;
  const eslint = new ESLint({
    cwd: FRONTEND,
    overrideConfigFile: true,
    fix: !dry,
    overrideConfig: [
      {
        files: ["**/*.{ts,tsx}"],
        ignores: ["app/_kit/core/**", "**/*.d.ts", ...excludes],
        languageOptions: { parser: tsParser, parserOptions: { ecmaFeatures: { jsx: true } } },
        linterOptions: { reportUnusedDisableDirectives: "off" },
        plugins: { codemod: { rules: { scale: codemodRule } } },
        rules: { "codemod/scale": ["error", { snap, kitDir: resolve(FRONTEND, "app/_kit") }] },
      },
    ],
  });
  const results = await eslint.lintFiles(paths.length ? paths : ["app"]);
  if (!dry) await ESLint.outputFixes(results);
  const fontTotal = Object.values(stats.font).reduce((a, b) => a + b, 0);
  console.log(`kit-scale-codemod${dry ? " (dry run)" : ""}: ${stats.files.size} files, ${fontTotal} font sizes, ${stats.space} spacing values`);
  for (const [k, n] of Object.entries(stats.font).sort()) console.log(`  font ${k}: ${n}`);
  for (const s of stats.skippedFiles) console.log(`  skipped: ${s}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  main(process.argv.slice(2)).catch((e) => {
    console.error(e);
    process.exit(1);
  });
}
