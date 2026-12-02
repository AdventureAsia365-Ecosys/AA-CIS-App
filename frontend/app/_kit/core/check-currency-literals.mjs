// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/check-currency-literals.mjs — no hand-kept currency list in app code (AA-1219, S300 UI audit P0-09).
// Dependency-free Node (>= 18) script, vendored with the core into every consumer app.
//
// The platform offers only the enabled currencies (CIS Platform › Settings › Enabled currencies, AA-1191; USD only
// for now). A page that keeps its own array of codes (["USD", "EUR", "VND"]) offers what the setting closed, so every
// currency picker is the kit `CurrencySelect` (core/CurrencySelect.tsx) and any narrower list (an engine's selling
// currencies) comes from the app's API. This check fails on an array literal that holds two or more different ISO 4217 codes
// as string literals, anywhere in the scanned code outside this core folder.
//
// Usage:
//   node <core>/check-currency-literals.mjs <dir>... [--ignore <path>]...
//     <dir>       a folder to scan (.ts .tsx .js .jsx .mjs .cjs), relative to the working directory
//     --ignore    a file or folder to skip, relative to the working directory (repeatable)
//   Always skipped: node_modules, .next, dist, build, coverage, this core folder, test code (*.test.*, *.spec.*,
//   e2e/, tests/, __tests__/: fixtures may hold any currency) and comments.
// Exit codes: 0 none found, 1 literal lists found (file:line on stderr), 2 usage error.
// The baseline is zero (AA-1219 Done-when): there is no suppressions file, a new list is fixed, not frozen.

import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const CORE = dirname(fileURLToPath(import.meta.url));
const EXT = /\.(ts|tsx|js|jsx|mjs|cjs)$/;
const SKIP_DIRS = new Set(["node_modules", ".next", "dist", "build", "coverage", "e2e", "tests", "__tests__", ".git"]);
const TEST_FILE = /\.(test|spec)\.[a-z]+$/;
const ISO = new Set(typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("currency") : []);

/** The source with every comment replaced by spaces (line breaks kept), strings and template literals left as they
 *  are, so line numbers stay true and a list in a comment is not reported. */
export function stripComments(src) {
  let out = "";
  let i = 0;
  while (i < src.length) {
    const [chunk, next] = token(src, i);
    out += chunk;
    i = next;
  }
  return out;
}

/** The token at `i` as [text to keep, next index]: a whole string literal, a blanked comment, or one character. */
function token(src, i) {
  const c = src[i];
  if (c === '"' || c === "'" || c === "`") return stringLiteral(src, i);
  if (c === "/" && src[i + 1] === "/") return blanked(src, i, lineEnd(src, i));
  if (c === "/" && src[i + 1] === "*") return blanked(src, i, blockEnd(src, i));
  return [c, i + 1];
}

function stringLiteral(src, i) {
  const quote = src[i];
  let j = i + 1;
  while (j < src.length && src[j] !== quote) j += src[j] === "\\" ? 2 : 1;
  return [src.slice(i, j + 1), j + 1];
}

function lineEnd(src, i) {
  const end = src.indexOf("\n", i);
  return end === -1 ? src.length : end;
}

function blockEnd(src, i) {
  const end = src.indexOf("*/", i + 2);
  return end === -1 ? src.length : end + 2;
}

function blanked(src, from, to) {
  return [src.slice(from, to).replace(/[^\n]/g, " "), to];
}

/** The array literals of `src` with two or more different ISO 4217 codes as string literals: [{ line, codes }]. */
export function currencyLists(src, iso = ISO) {
  const code = stripComments(src);
  const hits = [];
  const arrays = /\[[^[\]]*\]/g;
  let m;
  while ((m = arrays.exec(code))) {
    const codes = [...new Set([...m[0].matchAll(/(["'`])([A-Z]{3})\1/g)].map((x) => x[2]).filter((c) => iso.has(c)))];
    if (codes.length >= 2) hits.push({ line: code.slice(0, m.index).split("\n").length, codes });
  }
  return hits;
}

function walk(dir, ignore, files) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (ignore.some((p) => path === p || path.startsWith(p + sep))) continue;
    const st = statSync(path);
    if (st.isDirectory()) {
      if (!SKIP_DIRS.has(name) && path !== CORE) walk(path, ignore, files);
    } else if (EXT.test(name) && !TEST_FILE.test(name)) {
      files.push(path);
    }
  }
}

/** { dirs, ignore } of the command line, or null on a usage error. */
function parseArgs(argv) {
  const dirs = [];
  const ignore = [];
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === "--ignore" && argv[i + 1]) {
      ignore.push(resolve(argv[i + 1]));
      i += 1;
    } else if (a.startsWith("-")) {
      return null;
    } else {
      dirs.push(resolve(a));
    }
  }
  return dirs.length ? { dirs, ignore } : null;
}

function main(argv) {
  const args = parseArgs(argv);
  if (!args) return usage();
  const { dirs, ignore } = args;
  if (!ISO.size) {
    console.error("check-currency-literals: this Node has no Intl.supportedValuesOf (Node >= 18 needed)");
    return 2;
  }
  const files = [];
  for (const d of dirs) walk(d, ignore, files);
  let found = 0;
  for (const f of files) {
    for (const h of currencyLists(readFileSync(f, "utf8"))) {
      found += 1;
      console.error(`${relative(process.cwd(), f)}:${h.line}: literal currency list [${h.codes.join(", ")}]: use the`
        + " kit CurrencySelect / useEnabledCurrencies, or a list served by the API");
    }
  }
  if (found) {
    console.error(`check-currency-literals: ${found} literal currency list(s) in ${files.length} file(s)`);
    return 1;
  }
  console.log(`check-currency-literals: 0 literal currency lists in ${files.length} file(s)`);
  return 0;
}

function usage() {
  console.error("usage: node check-currency-literals.mjs <dir>... [--ignore <path>]...");
  return 2;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exit(main(process.argv.slice(2)));
}
