// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/check-kit-copy.mjs — integrity check of the UI kit core (AA-994 S1a, root ADR 0016 decision 5).
// Dependency-free Node (>= 18) script, vendored with the core into every consumer app.
//
// Usage:
//   node <core>/check-kit-copy.mjs            consumer copy: every file the profile lists is present and has the sha256
//                                             of MANIFEST.json; no extra file; MANIFEST.json matches kit.lock.json
//   node <core>/check-kit-copy.mjs --self     canonical copy (AA-CIS-App): MANIFEST.json is current, every file has
//                                             the header line, and core imports nothing outside itself
//   node <core>/check-kit-copy.mjs --css <app-root>
//                                             no CSS file under <app-root> defines an `--aa-*` variable, except this
//                                             core's tokens.css (ADR 0016 decisions 3c, 4; AA-994 S1b)
//   node <core>/check-kit-copy.mjs --suppressions <base.json> <head.json>
//                                             the ESLint bulk-suppressions file only shrinks (ADR 0016 decision 7,
//                                             AA-994 S1c, plan guard G11): no entry (file + rule) grows against the
//                                             base branch's file, no rule's total grows, a new entry only carries
//                                             violations of a deleted/renamed file (per rule: new entries <= entries
//                                             of files that are gone), and no entry names a file that no longer exists
//                                             (paths are relative to <head.json>'s folder). With --base-files <list>
//                                             (the base commit's paths, one per line, relative to the same folder) a
//                                             new entry must also be in a file the base did not have.
//                                             With --new-rules <rule,rule> (the rules the change switches on, which the
//                                             base did not run; AA-994 S6a) a listed rule with no suppression at the
//                                             base may start its baseline: its entries are not growth. Once merged
//                                             the rule has a base total, so from the next change on it only shrinks.
//                                             An item `<rule>@<file>` (AA-1228: the lint scope widened to a file the
//                                             rule did not cover at the base) lets that one entry start its baseline
//                                             even when the rule has a base total; the rule's total may grow by
//                                             exactly those entries, every other entry still only shrinks.
//   node <core>/check-kit-copy.mjs --no-kit-disable <dir> [--ignore <path>]...
//                                             no code file under <dir> (minus the --ignore paths, relative to <dir>)
//                                             switches a kit rule off inline: no bare eslint-disable[-line|-next-line]
//                                             (it disables every rule) and no directive or config comment naming an
//                                             aa-kit/ rule; the suppressions file is the only baseline (ADR 0016 d7)
//   node <core>/check-kit-copy.mjs --copy-text <dir> [--ignore <path>]...
//                                             user copy under <dir> (AA-1200, S300 UI/UX audit Q10): no message string
//                                             (files *messages.ts, i18n*.ts) glues two sentences ("date.Next"), none
//                                             holds a UUID or an id fragment used as a label ("hold 1e629798",
//                                             AA-1226), and no .tsx line ends a sentence in a `{t("….")}` that
//                                             the next line continues with an inline `{…}` (JSX drops that line break,
//                                             so the sentences glue); add `{" "}` or make the next element a block.
//                                             AA-1220: no message string carries an internal label: an issue ID
//                                             ("AA-123", "aa1200"), a work-session code ("S278"), a Jira key ("PR-20",
//                                             "KAN-20", "CON-5") or an internal AWS account key ("acc2")
//   node <core>/check-kit-copy.mjs --copy-text <dir> --tenant [--ignore <path>]...
//                                             the same for copy an agency or a traveller reads (AA-1220), plus no
//                                             internal score shown as a label ("Score {n}", "SCORE {0}")
//   options: --dir <path> (default: this script's folder), --profile full|tokens (default: kit.lock.json's, else full),
//            --lock <path> (default: the nearest kit.lock.json in up to 4 parent folders)
// Exit codes: 0 fine, 1 problems found (listed on stderr), 2 usage error.
//
// The functions are exported for the CIS manifest generator (frontend/scripts/kit-manifest.mjs) and unit tests
// (frontend/lib/kitCore.test.mjs); the script only runs its CLI when executed directly.

import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

export const HEADER =
  "UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked " +
  "byte for byte (kit.lock.json).";
export const CANONICAL = { repo: "AdventureAsia365-Ecosys/AA-CIS-App", path: "frontend/app/_kit/core" };
export const MANIFEST = "MANIFEST.json";
/** ADR 0016 decision 2: the files of the `tokens` profile (TripPlanner), when they exist in core. AA-1033 adds
 * `aiNotice.messages.ts` and the one file it imports, `i18n.ts` (no React), so TripPlanner's B2C notice says the same
 * sentence as the kit. AA-1038 R5 slice 3 adds `brandTheme.ts` (import-free): the runtime brand-token layer of a
 * tenant's planner. AA-1201 adds the Web Vitals reporter (`webVitals.ts` and `WebVitalsReporter.tsx`, which imports only
 * it, react and next), so TripPlanner reports its Web Vitals with the same code as the other apps, and `axe-gate.mjs`
 * (+ its `.d.mts`, node-only): the accessibility ratchet of every app's UI smoke, TripPlanner's visual run included.
 * AA-1248 adds `eslint-kit-money.mjs`, the module of lint rule 15 that eslint-kit.mjs imports. AA-1346 adds
 * `LegalDocument.tsx` and its messages, the one layout of the legal pages (server-only markup, tokens and i18n). */
export const TOKENS_PROFILE = [
  "tokens.css", "tokens.ts", "brand.ts", "theme.ts", "i18n.ts", "aiNotice.messages.ts", "brandTheme.ts",
  "webVitals.ts", "WebVitalsReporter.tsx", "check-kit-copy.mjs", "eslint-kit.mjs", "eslint-kit-money.mjs",
  "axe-gate.mjs", "axe-gate.d.mts", "LegalDocument.tsx", "legalDocument.messages.ts", MANIFEST,
];
/** ADR 0016 decision 1: the only packages a core file may import (plus `next/*` and, in .mjs scripts, `node:*`). */
export const ALLOWED_PACKAGES = [
  "react", "react-dom", "next", "lucide-react", "@tanstack/react-table", "@tanstack/react-query",
];
const FIX_COPY = "edit AA-CIS-App frontend/app/_kit/core, then sync (tools/kit/kit-sync.sh); never edit the copy";
const FIX_SELF = "run `node scripts/kit-manifest.mjs` in frontend/ and commit MANIFEST.json";
const CODE_EXT = /\.(ts|tsx|mts|mjs|js|jsx)$/;
/** Folders the CSS check never enters (dependencies, build output, test reports). */
const CSS_SKIP_DIRS = new Set([
  "node_modules", ".next", ".vercel", ".git", "out", "build", "dist", "coverage", "test-results", "playwright-report",
]);
/** An `--aa-*` custom property definition (`--aa-name:`); a `var(--aa-name)` read never has the colon. */
const AA_DEFINITION = /(?<![\w-])--aa-[\w-]+\s*:/g;
const FIX_CSS = "define `--aa-*` values only in AA-CIS-App frontend/app/_kit/core/tokens.css; app variables use the " +
  "app's own prefix (--bk-*, --tp-*, --crm-*)";

export function sha256(buf) {
  return createHash("sha256").update(buf).digest("hex");
}

/** Every file under dir, as sorted "/"-separated relative paths. */
export function listFiles(dir) {
  const out = [];
  const walk = (d) => {
    for (const name of readdirSync(d)) {
      const p = join(d, name);
      if (statSync(p).isDirectory()) walk(p);
      else out.push(relative(dir, p).split(sep).join("/"));
    }
  };
  walk(dir);
  return out.sort();
}

/** A manifest entry's hash: `{ "sha256": "…" }`, or a bare string (the format kit-sync.sh also reads). */
function fileHash(entry) {
  return entry && typeof entry === "object" ? entry.sha256 : entry;
}

/** The manifest of a core folder: header, canonical source, profiles and the sha256 of every file but itself. */
export function buildManifest(dir) {
  const files = listFiles(dir).filter((f) => f !== MANIFEST);
  const present = new Set([...files, MANIFEST]);
  return {
    _header: HEADER,
    adr: "root ADR 0016",
    canonical: CANONICAL,
    generator: "frontend/scripts/kit-manifest.mjs",
    profiles: { tokens: TOKENS_PROFILE.filter((f) => present.has(f)) },
    // { sha256 } objects, not bare strings: a bare hex next to "tokens.ts" reads as an API key to gitleaks.
    files: Object.fromEntries(files.map((f) => [f, { sha256: sha256(readFileSync(join(dir, f))) }])),
  };
}

/** MANIFEST.json as written to disk (stable: sorted keys come from listFiles, 2-space indent, final newline). */
export function manifestText(dir) {
  return JSON.stringify(buildManifest(dir), null, 2) + "\n";
}

/** Source with comments removed (same length: comments become spaces). With `maskStrings`, the contents of string
 *  and template literals become spaces too, so text inside a string never looks like code. */
export function stripComments(src, { maskStrings = false } = {}) {
  let out = "";
  let i = 0;
  const blank = (s) => s.replace(/[^\n]/g, " ");
  while (i < src.length) {
    const c = src[i];
    const n = src[i + 1];
    if (c === "/" && n === "/") {
      const end = src.indexOf("\n", i);
      const stop = end < 0 ? src.length : end;
      out += blank(src.slice(i, stop));
      i = stop;
    } else if (c === "/" && n === "*") {
      const end = src.indexOf("*/", i + 2);
      const stop = end < 0 ? src.length : end + 2;
      out += blank(src.slice(i, stop));
      i = stop;
    } else if (c === '"' || c === "'" || c === "`") {
      let j = i + 1;
      while (j < src.length && src[j] !== c) j += src[j] === "\\" ? 2 : 1;
      const body = src.slice(i + 1, Math.min(j, src.length));
      out += c + (maskStrings ? blank(body) : body) + (j < src.length ? c : "");
      i = j + 1;
    } else {
      out += c;
      i++;
    }
  }
  return out;
}

/** The module specifiers a source file imports or re-exports (static, side-effect, dynamic and require). The
 *  patterns run on the masked source (strings blanked) and the specifier is read back from the same offsets. */
export function importSpecifiers(src) {
  const code = stripComments(src);
  const masked = stripComments(src, { maskStrings: true });
  const out = [];
  const patterns = [
    /(?:^|[^\w$.])(?:import|export)\s+(?:type\s+)?[^'"`;()]*?\bfrom\s*(["'])[^"'\n]*\1/dg,
    /(?:^|[^\w$.])import\s*(["'])[^"'\n]*\1/dg,
    /(?:^|[^\w$.])import\s*\(\s*(["'])[^"'\n]*\1\s*\)/dg,
    /(?:^|[^\w$.])require\s*\(\s*(["'])[^"'\n]*\1\s*\)/dg,
  ];
  for (const re of patterns) {
    for (const m of masked.matchAll(re)) {
      const open = m.indices[1][0];
      const close = masked.indexOf(m[1], open + 1);
      out.push(code.slice(open + 1, close));
    }
  }
  return out;
}

function packageName(spec) {
  const parts = spec.split("/");
  return spec.startsWith("@") ? parts.slice(0, 2).join("/") : parts[0];
}

/** Why one import of a core file breaks the closed set, or null when it is allowed. */
export function importProblem(spec, file, dir) {
  if (spec.startsWith("./")) {
    if (spec.split("/").includes("..")) return `"${spec}" climbs out of core`;
    const base = join(dir, dirname(file), spec);
    const cands = [base, ...[".ts", ".tsx", ".mjs", ".js"].map((e) => base + e),
      ...["index.ts", "index.tsx"].map((e) => join(base, e))];
    return cands.some((p) => existsSync(p) && statSync(p).isFile()) ? null : `"${spec}" is not a file in core`;
  }
  if (spec.startsWith(".") || spec.startsWith("/")) return `"${spec}" points outside core (only ./ imports)`;
  if (spec.startsWith("@/") || spec.startsWith("~/")) return `"${spec}" uses an app path alias`;
  if (spec.startsWith("node:")) return file.endsWith(".mjs") ? null : `"${spec}" (node builtins only in .mjs scripts)`;
  const pkg = packageName(spec);
  if (pkg === "next" ? spec.startsWith("next/") : ALLOWED_PACKAGES.includes(pkg)) return null;
  return `"${spec}" is not an allowed package (${ALLOWED_PACKAGES.join(", ")}, next/*)`;
}

/** Import-closure problems of a core folder: every code file imports only ./ files of core and allowed packages. */
export function closureProblems(dir) {
  const out = [];
  for (const f of listFiles(dir).filter((x) => CODE_EXT.test(x))) {
    for (const spec of importSpecifiers(readFileSync(join(dir, f), "utf8"))) {
      const why = importProblem(spec, f, dir);
      if (why) out.push(`${f}: ${why}`);
    }
  }
  return out;
}

/** The tokens profile must be closed too: its code files import only each other (TripPlanner gets only these). */
export function profileClosureProblems(dir, profile) {
  const set = new Set(profile);
  const out = [];
  for (const f of profile.filter((x) => CODE_EXT.test(x) && existsSync(join(dir, x)))) {
    for (const spec of importSpecifiers(readFileSync(join(dir, f), "utf8"))) {
      if (!spec.startsWith("./")) continue;
      const names = [spec, ...[".ts", ".tsx", ".mjs"].map((e) => spec + e)].map((s) => s.slice(2));
      const target = names.find((s) => set.has(s));
      if (!target) out.push(`${f}: tokens profile file imports "${spec}", which is not in the tokens profile`);
    }
  }
  return out;
}

/** Files of a core folder without the header line (line 1 of code/CSS files, `_header` of JSON). */
export function headerProblems(dir) {
  const out = [];
  for (const f of listFiles(dir)) {
    const text = readFileSync(join(dir, f), "utf8");
    if (f.endsWith(".json")) {
      let ok = false;
      try { ok = JSON.parse(text)._header === HEADER; } catch { /* reported below */ }
      if (!ok) out.push(`${f}: no "_header" with the kit core header line`);
    } else if (f.endsWith(".css")) {
      if (text.split("\n", 1)[0] !== `/* ${HEADER} */`) out.push(`${f}: line 1 is not the kit core header line`);
    } else if (CODE_EXT.test(f)) {
      if (text.split("\n", 1)[0] !== `// ${HEADER}`) out.push(`${f}: line 1 is not the kit core header line`);
    } else {
      out.push(`${f}: unexpected file type in core`);
    }
  }
  return out;
}

/** CIS self-check: manifest current, headers, closure (core and the tokens profile). */
export function selfProblems(dir) {
  const out = [];
  const path = join(dir, MANIFEST);
  if (!existsSync(path)) out.push(`${MANIFEST} is missing; ${FIX_SELF}`);
  else if (readFileSync(path, "utf8") !== manifestText(dir)) out.push(`${MANIFEST} is stale; ${FIX_SELF}`);
  out.push(...headerProblems(dir), ...closureProblems(dir));
  out.push(...profileClosureProblems(dir, buildManifest(dir).profiles.tokens));
  return out;
}

/** CSS with its comments blanked (same length, newlines kept, so offsets still give line numbers). */
export function stripCssComments(css) {
  return css.replace(/\/\*[\s\S]*?(?:\*\/|$)/g, (m) => m.replace(/[^\n]/g, " "));
}

/** The `--aa-*` definitions in a CSS text, as [line, name] pairs (comments ignored). */
export function aaDefinitions(css) {
  const code = stripCssComments(css);
  return [...code.matchAll(AA_DEFINITION)].map((m) => [
    code.slice(0, m.index).split("\n").length, m[0].replace(/\s*:$/, ""),
  ]);
}

/** ADR 0016 decisions 3c and 4 (G10 of the AA-994 plan): every `.css` file under root, except the core tokens file,
 *  defines no `--aa-*` variable. One problem per definition, as "path:line: …". */
export function cssDefinitionProblems(root, tokensPath) {
  const allowed = resolve(tokensPath);
  const out = [];
  const walk = (d) => {
    for (const ent of readdirSync(d, { withFileTypes: true })) {
      const p = join(d, ent.name);
      if (ent.isDirectory()) {
        if (!CSS_SKIP_DIRS.has(ent.name)) walk(p);
      } else if (ent.name.endsWith(".css") && resolve(p) !== allowed) {
        const rel = relative(root, p).split(sep).join("/");
        for (const [line, name] of aaDefinitions(readFileSync(p, "utf8"))) {
          out.push(`${rel}:${line}: defines ${name}`);
        }
      }
    }
  };
  walk(resolve(root));
  return out;
}

/** The nearest kit.lock.json above a consumer core folder (portal/app/_kit/core → portal/kit.lock.json). */
export function findLock(dir) {
  let d = resolve(dir);
  for (let i = 0; i < 4; i++) {
    d = dirname(d);
    const p = join(d, "kit.lock.json");
    if (existsSync(p)) return p;
  }
  return null;
}

/** Consumer check: the copy in dir equals its MANIFEST.json for the profile, and the lock names this manifest. */
export function copyProblems(dir, { profile, lockPath } = {}) {
  const out = [];
  const mpath = join(dir, MANIFEST);
  if (!existsSync(mpath)) return [`${MANIFEST} is missing in ${dir}; ${FIX_COPY}`];
  let manifest;
  try {
    manifest = JSON.parse(readFileSync(mpath, "utf8"));
  } catch (e) {
    return [`${MANIFEST} is not JSON: ${e.message}`];
  }
  const mf = manifest && manifest.files;
  const files = mf && typeof mf === "object" && !Array.isArray(mf) ? mf : null;
  if (!files) return [`${MANIFEST} has no "files" map; ${FIX_COPY}`];

  let lock = null;
  if (lockPath) {
    try {
      lock = JSON.parse(readFileSync(lockPath, "utf8"));
    } catch (e) {
      out.push(`${lockPath} is not JSON: ${e.message}`);
    }
  }
  const prof = profile || (lock && lock.profile) || "full";
  if (prof !== "full" && prof !== "tokens") return [...out, `unknown profile "${prof}" (full, tokens)`];
  if (lock && lock.manifest_sha256 && lock.manifest_sha256 !== sha256(readFileSync(mpath))) {
    out.push(`${MANIFEST} is not the one ${lockPath} records (manifest_sha256); ${FIX_COPY}`);
  }

  const listed = prof === "tokens"
    ? ((manifest.profiles && manifest.profiles.tokens) || TOKENS_PROFILE).filter((f) => f !== MANIFEST)
    : Object.keys(files);
  const expected = new Set([...listed, MANIFEST]);
  for (const f of listed) {
    const p = join(dir, f);
    if (!(f in files)) out.push(`${f}: in the ${prof} profile but not in ${MANIFEST}`);
    else if (!existsSync(p)) out.push(`${f}: missing; ${FIX_COPY}`);
    else if (sha256(readFileSync(p)) !== fileHash(files[f])) out.push(`${f}: differs from ${MANIFEST}; ${FIX_COPY}`);
  }
  for (const f of listFiles(dir)) if (!expected.has(f)) out.push(`${f}: extra file in the kit core copy; ${FIX_COPY}`);
  return out;
}

/** An ESLint suppressions file as { file: { rule: count } }; throws on a shape ESLint would not write. */
export function readSuppressions(text, label = "suppressions") {
  let data;
  try { data = JSON.parse(text); } catch (e) { throw new Error(`${label} is not JSON: ${e.message}`); }
  if (!data || typeof data !== "object" || Array.isArray(data)) throw new Error(`${label} is not an object`);
  const out = {};
  for (const [file, rules] of Object.entries(data)) {
    if (!rules || typeof rules !== "object" || Array.isArray(rules)) throw new Error(`${label}: "${file}" is not a rule map`);
    out[file] = {};
    for (const [rule, entry] of Object.entries(rules)) {
      const n = entry && entry.count;
      if (!Number.isInteger(n) || n < 0) throw new Error(`${label}: "${file}" ${rule} has no integer count`);
      out[file][rule] = n;
    }
  }
  return out;
}

/** Suppressed violations per rule, summed over files. */
export function suppressionTotals(supp) {
  const t = {};
  for (const rules of Object.values(supp)) for (const [rule, n] of Object.entries(rules)) t[rule] = (t[rule] || 0) + n;
  return t;
}

const FIX_SUPP = "fix the new violation instead of suppressing it (never `eslint --suppress-all` for new code); " +
  "after fixing old ones run `npx eslint --prune-suppressions` and commit eslint-suppressions.json";

/** Plan guard G11: what grew in head against base, plus entries for files that are gone (root = head's folder).
 *  A new entry (file + rule the base did not list) is a move: per rule, new entries may carry at most what the files
 *  that are gone carried (gone = missing under root; without root, absent from head), and with `baseFiles` (the base
 *  commit's paths) a new entry must be in a file the base did not have. So fixing one old violation never buys a
 *  new one elsewhere. */
/** The rules a change switches on, as two tests: a whole rule (`starts`, only from a zero base total) and, AA-1228,
 *  a rule for one more file (`scoped`, a `<rule>@<file>` item: the lint scope widened). */
function switchedOn(newRules, bt) {
  return {
    starts: (rule) => !!newRules && newRules.has(rule) && !bt[rule],
    scoped: (rule, file) => !!newRules && newRules.has(`${rule}@${file}`),
  };
}

const bump = (acc, key, n) => { acc[key] = (acc[key] || 0) + n; };

/** Per rule, what the base's files that are gone (deleted / renamed) carried. */
function vanishedTotals(base, gone) {
  const vanished = {};
  for (const [file, rules] of Object.entries(base)) {
    if (gone(file)) for (const [rule, n] of Object.entries(rules)) bump(vanished, rule, n);
  }
  return vanished;
}

/** One head entry against the base: a grown entry, or a new one (a move, a whole new rule or a widened scope). */
function entryProblem(file, rule, n, ctx) {
  const was = ctx.base[file] && ctx.base[file][rule];
  if (was !== undefined) return n > was ? `${file}: ${rule} suppressed ${was} -> ${n}` : null;
  if (ctx.on.starts(rule)) return null;
  if (ctx.on.scoped(rule, file)) { bump(ctx.scopedTotals, rule, n); return null; }
  bump(ctx.added, rule, n);
  return ctx.baseFiles && ctx.baseFiles.has(file)
    ? `${file}: new ${rule} suppression in a file that already existed at the base (fix it instead)`
    : null;
}

/** Per rule: the total may grow only by a widened scope's entries, and new entries only carry gone files' ones. */
function totalProblem(rule, ht, bt, ctx, vanished) {
  if (ctx.on.starts(rule)) return null;
  const [was, scoped, added, moved] = [bt[rule] || 0, ctx.scopedTotals[rule] || 0, ctx.added[rule] || 0, vanished[rule] || 0];
  if (ht[rule] > was + scoped) {
    const why = scoped ? ` (${scoped} from files newly in the rule's scope)` : "";
    return `${rule}: ${was} -> ${ht[rule]} suppressed in total${why}`;
  }
  return added > moved ? `${rule}: ${added} new suppressed entries but only ${moved} came from deleted/renamed files` : null;
}

export function suppressionProblems(base, head, { root, baseFiles, newRules } = {}) {
  const out = [];
  const bt = suppressionTotals(base);
  const ctx = { base, baseFiles, on: switchedOn(newRules, bt), added: {}, scopedTotals: {} };
  const gone = (file) => (root ? !existsSync(join(root, file)) : !(file in head));
  const vanished = vanishedTotals(base, gone);
  for (const [file, rules] of Object.entries(head)) {
    for (const [rule, n] of Object.entries(rules)) out.push(entryProblem(file, rule, n, ctx));
    if (root && !existsSync(join(root, file))) {
      out.push(`${file}: listed but the file no longer exists (eslint --prune-suppressions only sees linted files; ` +
        "delete the entry, or move it with a rename)");
    }
  }
  const ht = suppressionTotals(head);
  for (const rule of Object.keys(ht).sort()) out.push(totalProblem(rule, ht, bt, ctx, vanished));
  return out.filter(Boolean);
}

/** A base file list (`git ls-tree -r --name-only`, one path per line) as a Set; `prefix` is stripped. */
export function readFileList(text, prefix = "") {
  const out = new Set();
  for (const line of text.split("\n")) {
    const p = line.trim();
    if (p) out.add(prefix && p.startsWith(prefix) ? p.slice(prefix.length) : p);
  }
  return out;
}

// ---- inline disables of kit rules (ADR 0016 decision 7: the suppressions file is the only baseline) ---------------

/** An ESLint directive or inline-config comment, as ESLint reads them (the comment text, trimmed, starts with the
 *  keyword; so `/** eslint-disable *\/` is no directive): `// eslint-disable-next-line …` (to the end of the line),
 *  `/* eslint-disable … *\/` or `/* eslint aa-kit/x: off *\/` (to the end of the comment, over lines). Groups 1-2 are
 *  the keyword and the rest of a line comment, groups 3-4 the same for a block comment. */
const KW = "(eslint-disable(?:-next-line|-line)?|eslint)";
const ESLINT_DIRECTIVE = new RegExp(`\\/\\/[ \\t]*${KW}(?=\\s|$)([^\\n]*)|\\/\\*\\s*${KW}(?=\\s|\\*\\/)([\\s\\S]*?)(?:\\*\\/|$)`, "g");
const FIX_DISABLE = "do not switch kit rules off inline: use the kit component or token; a violation that existed " +
  "before is already in eslint-suppressions.json (bulk suppressions are the only baseline, root ADR 0016 decision 7)";

/** The comments in a source text that can switch an aa-kit rule off, as [line, why] pairs: a bare
 *  eslint-disable[-line|-next-line] (every rule, kit rules included), or a directive / `/* eslint … *\/` config
 *  comment that names an aa-kit/ rule. A text match: a directive written inside a string counts too. */
export function kitDisableDirectives(src) {
  const out = [];
  for (const m of src.matchAll(ESLINT_DIRECTIVE)) {
    const keyword = m[1] || m[3];
    const rest = m[1] ? m[2] : m[4];
    const rules = rest.split(/\s--\s|^--\s/)[0].trim();
    const line = src.slice(0, m.index).split("\n").length;
    if (keyword === "eslint") {
      if (/aa-kit\//.test(rules)) out.push([line, "an inline config comment sets an aa-kit/ rule"]);
    } else if (!rules) {
      out.push([line, `a bare ${keyword} switches every rule off, the kit rules too (name the rule)`]);
    } else if (/(?:^|[\s,])aa-kit\//.test(rules)) {
      out.push([line, `${keyword} names an aa-kit/ rule`]);
    }
  }
  return out;
}

/** Every code file under root (minus `ignore`, paths relative to root) with a kit-disabling comment, as
 *  "path:line: why". */
export function kitDisableProblems(root, { ignore = [] } = {}) {
  const top = resolve(root);
  const skip = new Set(ignore.map((p) => resolve(top, p)));
  const out = [];
  const walk = (d) => {
    for (const ent of readdirSync(d, { withFileTypes: true })) {
      const p = join(d, ent.name);
      if (skip.has(resolve(p))) continue;
      if (ent.isDirectory()) {
        if (!CSS_SKIP_DIRS.has(ent.name)) walk(p);
      } else if (CODE_EXT.test(ent.name)) {
        const rel = relative(top, p).split(sep).join("/");
        for (const [line, why] of kitDisableDirectives(readFileSync(p, "utf8"))) out.push(`${rel}:${line}: ${why}`);
      }
    }
  };
  walk(top);
  return out;
}

// ---- user copy (AA-1200, S300 UI/UX audit Q10) --------------------------------------------------------------------

/** Files that hold user-facing message strings: `*.messages.ts`, `messages.ts`, `i18n*.ts` (and .tsx/.mjs/.js). */
export const MESSAGE_FILE = /(?:^|[./])messages\.(?:ts|tsx|mts|mjs|js)$|^i18n[\w-]*\.(?:ts|tsx|mts|mjs|js)$/;
/** Two sentences glued: a lowercase letter, a full stop, an uppercase letter ("later date.B2B rule"). */
const SENTENCE_JOIN = /\p{Ll}\.\p{Lu}/u;
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;
/** AA-1226: an id fragment used as a label ("hold 1e629798", "Record 07d2d49d"): a standalone run of 8+ hex characters
 *  with both a digit and a letter (a word or a number never has both). */
const ID_FRAGMENT = /(?<![\w#-])(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{8,}(?![\w-])/i;
/** A JSX expression that ends a sentence (`{t("….")}`, `{a ? b : t("…!")}`) and a line break before the next `{`. */
const JSX_SENTENCE_END = /[.!?]["'`]\s*\)\s*\}[ \t]*\r?\n[ \t]*\{/g;
const BLOCK_TAGS = new Set(["div", "p", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6", "section", "table", "br"]);
/** AA-1220: internal labels a reader must never see in a message, as [regex, what] pairs. A repo name ("AA-Partner"),
 *  an S3 bucket ("S3"), a GitHub PR number ("PR #12") or a word ("account", "accent") never matches. */
export const INTERNAL_LABELS = Object.freeze([
  [/(?<![A-Za-z0-9-])(?:AA-[0-9]+|aa[-_]?[0-9]{3,4}(?![0-9]))/, "an issue ID"],
  [/(?<![A-Za-z0-9-])S[0-9]{3}(?![0-9])/, "a work-session code"],
  [/(?<![A-Za-z0-9-])(?:PR|KAN|CON)-[0-9]+/, "a Jira key"],
  [/(?<![A-Za-z0-9_])acc[0-9]+(?![0-9])/, "an internal AWS account key (show the account ID)"],
]);
/** AA-1220, tenant copy only: an internal score shown as a label, a message that is just "Score {n}" / "SCORE: {0}".
 *  A reader's own result ("Your score: {score}%", "Best score: {pct}%") is copy, not an internal score. */
export const TENANT_SCORE = /^\s*score\s*:?\s*(?:\{|\$\{)/i;
const FIX_COPY_TEXT = "write one sentence per message or end it with a space; never put an id in user copy (show a " +
  "name, or a plain fallback such as \"an AA tour\"); in JSX add {\" \"} after the sentence or make the next element " +
  "a block (className block / flex / grid); no issue ID, session code, Jira key or account key in copy (account: show " +
  "the account ID at run time); tenants see content only, never an internal score";

/** The string and template literals of a source text (comments ignored), as [line, body] pairs. */
export function stringLiterals(src) {
  const code = stripComments(src);
  const out = [];
  let i = 0;
  while (i < code.length) {
    const c = code[i];
    if (c === '"' || c === "'" || c === "`") {
      let j = i + 1;
      while (j < code.length && code[j] !== c) j += code[j] === "\\" ? 2 : 1;
      out.push([code.slice(0, i).split("\n").length, code.slice(i + 1, Math.min(j, code.length))]);
      i = j + 1;
    } else {
      i++;
    }
  }
  return out;
}

/** Whether the JSX after a sentence-ending expression continues inline: a `{" "}` or a block element does not. */
function continuesInline(after) {
  if (/^\{\s*["'`]\s/.test(after)) return false;
  const tag = after.match(/<([A-Za-z][\w.]*)([^>]*)>/);
  const beforeTag = tag ? after.slice(0, tag.index) : after;
  if (/[\w$]\(\s*["'`]/.test(beforeTag)) return true; // text (a t("…") call) comes before any element
  if (!tag) return true;
  if (BLOCK_TAGS.has(tag[1])) return false;
  return !/className=\{?\s*["'`][^"'`]*\b(?:block|flex|grid|table)\b/.test(tag[2]);
}

/** Copy problems of one file as [line, why] pairs: glued sentences, UUIDs, id fragments and internal labels in message
 *  strings (message files; with `tenant`, also an internal score), and JSX sentence glue (.tsx files). */
export function copyTextIssues(name, src, { tenant = false } = {}) {
  const out = [];
  if (MESSAGE_FILE.test(name)) {
    for (const [line, body] of stringLiterals(src)) {
      for (const why of messageIssues(body, tenant)) out.push([line, why]);
    }
  }
  if (name.endsWith(".tsx")) out.push(...jsxGlueIssues(src));
  return out;
}

/** The problems of one message string (why, for each). */
function messageIssues(body, tenant) {
  const out = [];
  const quoted = `"${body.slice(0, 80)}"`;
  // A dotted key ("duty.region.VN") has no space; a sentence join is inside text.
  if (/\s/.test(body) && SENTENCE_JOIN.test(body)) out.push(`two sentences glued without a space: ${quoted}`);
  if (UUID.test(body)) out.push(`a UUID in a message: ${quoted}`);
  else if (ID_FRAGMENT.test(body)) out.push(`an id fragment as a label in a message: ${quoted}`);
  for (const [re, what] of INTERNAL_LABELS) {
    if (re.test(body)) out.push(`${what} in a message: ${quoted}`);
  }
  if (tenant && TENANT_SCORE.test(body)) out.push(`an internal score in tenant copy: ${quoted}`);
  return out;
}

/** JSX sentence glue in a .tsx file, as [line, why] pairs. */
function jsxGlueIssues(src) {
  const out = [];
  const code = stripComments(src);
  for (const m of code.matchAll(JSX_SENTENCE_END)) {
    const end = m.index + m[0].length - 1; // the next "{"
    if (continuesInline(code.slice(end, end + 400))) {
      out.push([code.slice(0, m.index).split("\n").length,
        "a sentence ends a JSX expression and the next line continues inline: the line break is dropped"]);
    }
  }
  return out;
}

/** Every copy problem under root (minus `ignore`, relative to root; test files skipped), as "path:line: why". */
export function copyTextProblems(root, { ignore = [], tenant = false } = {}) {
  const top = resolve(root);
  const skip = new Set(ignore.map((p) => resolve(top, p)));
  const out = [];
  const walk = (d) => {
    for (const ent of readdirSync(d, { withFileTypes: true })) {
      const p = join(d, ent.name);
      if (skip.has(resolve(p))) continue;
      if (ent.isDirectory()) {
        if (!CSS_SKIP_DIRS.has(ent.name)) walk(p);
      } else if (CODE_EXT.test(ent.name) && !/\.(?:test|spec)\./.test(ent.name)) {
        const rel = relative(top, p).split(sep).join("/");
        for (const [line, why] of copyTextIssues(ent.name, readFileSync(p, "utf8"), { tenant })) {
          out.push(`${rel}:${line}: ${why}`);
        }
      }
    }
  };
  walk(top);
  return out;
}

function copyTextMain(root, ignore, tenant = false) {
  if (!existsSync(root) || !statSync(root).isDirectory()) {
    console.error(`check-kit-copy: --copy-text ${root} is not a folder`);
    return 2;
  }
  const problems = copyTextProblems(root, { ignore, tenant });
  if (problems.length) {
    console.error(`check-kit-copy: user copy problems under ${root}: ${problems.length}`);
    for (const p of problems) console.error(`  - ${p}`);
    console.error(`  fix: ${FIX_COPY_TEXT}`);
    return 1;
  }
  console.log(`check-kit-copy: user copy under ${root} (sentence joins, UUIDs and id fragments, internal labels` +
    `${tenant ? ", internal scores" : ""}, JSX glue): OK`);
  return 0;
}

/** Print each baseline this change starts: a rule switched on, or (AA-1228, `<rule>@<file>`) one file it newly covers. */
function logBaselines(base, head, newRules) {
  const bt = suppressionTotals(base);
  const ht = suppressionTotals(head);
  for (const item of [...(newRules || [])].sort()) {
    if (!bt[item] && ht[item]) console.log(`check-kit-copy: ${item} is switched on by this change: baseline of ${ht[item]}`);
    const at = item.indexOf("@", 1); // a rule id may itself start with "@" (@typescript-eslint/…)
    if (at < 0) continue;
    const [rule, file] = [item.slice(0, at), item.slice(at + 1)];
    const n = !(base[file] || {})[rule] && (head[file] || {})[rule];
    if (n) console.log(`check-kit-copy: ${rule} newly covers ${file}: baseline of ${n}`);
  }
}

function suppressionMain(basePath, headPath, baseFilesPath, newRules) {
  for (const [what, p] of [["base file", basePath], ["--base-files list", baseFilesPath]]) {
    if (p && !existsSync(p)) {
      console.error(`check-kit-copy: --suppressions ${what} ${p} does not exist`);
      return 2;
    }
  }
  let base, head;
  try {
    base = readSuppressions(readFileSync(basePath, "utf8"), basePath);
    head = existsSync(headPath) ? readSuppressions(readFileSync(headPath, "utf8"), headPath) : {};
  } catch (e) {
    console.error(`check-kit-copy: ${e.message}`);
    return 1;
  }
  const baseFiles = baseFilesPath ? readFileList(readFileSync(baseFilesPath, "utf8")) : undefined;
  const sum = (s) => Object.values(suppressionTotals(s)).reduce((a, b) => a + b, 0);
  const problems = suppressionProblems(base, head, { root: dirname(resolve(headPath)), baseFiles, newRules });
  if (problems.length) {
    console.error(`check-kit-copy: ESLint suppressions grew or are stale (${headPath} vs ${basePath}): ` +
      `${problems.length} problem(s)`);
    for (const p of problems) console.error(`  - ${p}`);
    console.error(`  fix: ${FIX_SUPP}`);
    return 1;
  }
  logBaselines(base, head, newRules);
  console.log(`check-kit-copy: ESLint suppressions did not grow: ${sum(base)} -> ${sum(head)} suppressed violations ` +
    `in ${Object.keys(head).length} file(s): OK`);
  return 0;
}

function noKitDisableMain(root, ignore) {
  if (!existsSync(root) || !statSync(root).isDirectory()) {
    console.error(`check-kit-copy: --no-kit-disable ${root} is not a folder`);
    return 2;
  }
  const problems = kitDisableProblems(root, { ignore });
  if (problems.length) {
    console.error(`check-kit-copy: inline switches of kit rules under ${root}: ${problems.length}`);
    for (const p of problems) console.error(`  - ${p}`);
    console.error(`  fix: ${FIX_DISABLE}`);
    return 1;
  }
  console.log(`check-kit-copy: no inline disable of a kit rule under ${root}: OK`);
  return 0;
}

/** The options that take one folder or file path (resolved against the working directory). */
const PATH_FLAGS = Object.freeze({
  "--css": "css", "--base-files": "baseFiles", "--no-kit-disable": "noDisable", "--copy-text": "copyText",
  "--dir": "dir", "--lock": "lock",
});

/** The folder scans that run on their own (no kit folder needed): their exit code, else null. */
function folderScan(opts) {
  if (opts.noDisable) return noKitDisableMain(opts.noDisable, opts.ignore);
  if (opts.copyText) return copyTextMain(opts.copyText, opts.ignore, opts.tenant);
  return null;
}

function parseArgs(argv) {
  const opts = {
    supp: null, baseFiles: null, newRules: null, noDisable: null, copyText: null, ignore: [], self: false, css: null,
    tenant: false,
    dir: dirname(fileURLToPath(import.meta.url)), profile: null, lock: undefined,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const val = () => {
      if (i + 1 >= argv.length) throw new Error(`${a} needs a value`);
      return argv[++i];
    };
    if (a === "--self") opts.self = true;
    else if (a === "--tenant") opts.tenant = true;
    else if (Object.hasOwn(PATH_FLAGS, a)) opts[PATH_FLAGS[a]] = resolve(val());
    else if (a === "--suppressions") opts.supp = [resolve(val()), resolve(val())];
    else if (a === "--new-rules") opts.newRules = new Set(val().split(",").map((r) => r.trim()).filter(Boolean));
    else if (a === "--ignore") opts.ignore.push(val());
    else if (a === "--profile") opts.profile = val();
    else throw new Error(`unknown argument ${a}`);
  }
  return opts;
}

export function main(argv) {
  let opts;
  try { opts = parseArgs(argv); } catch (e) {
    console.error(`check-kit-copy: ${e.message}`);
    return 2;
  }
  if (opts.supp) return suppressionMain(...opts.supp, opts.baseFiles, opts.newRules);
  const scanned = folderScan(opts);
  if (scanned !== null) return scanned;
  if (opts.css) {
    if (!existsSync(opts.css) || !statSync(opts.css).isDirectory()) {
      console.error(`check-kit-copy: --css ${opts.css} is not a folder`);
      return 2;
    }
    const problems = cssDefinitionProblems(opts.css, join(opts.dir, "tokens.css"));
    if (problems.length) {
      console.error(`check-kit-copy: --aa-* definitions outside the kit core under ${opts.css}: ${problems.length}`);
      for (const p of problems) console.error(`  - ${p}`);
      console.error(`  fix: ${FIX_CSS}`);
      return 1;
    }
    console.log(`check-kit-copy: no --aa-* definition outside ${join(opts.dir, "tokens.css")} under ${opts.css}: OK`);
    return 0;
  }
  const lockPath = opts.lock === undefined ? findLock(opts.dir) : opts.lock;
  const problems = opts.self ? selfProblems(opts.dir) : copyProblems(opts.dir, { profile: opts.profile, lockPath });
  const what = opts.self ? "kit core (canonical self-check)" : `kit core copy${lockPath ? ` (${lockPath})` : ""}`;
  if (problems.length) {
    console.error(`check-kit-copy: ${what} at ${opts.dir}: ${problems.length} problem(s)`);
    for (const p of problems) console.error(`  - ${p}`);
    return 1;
  }
  console.log(`check-kit-copy: ${what} at ${opts.dir}: OK`);
  return 0;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exit(main(process.argv.slice(2)));
}
