// frontend/lib/kitTokens.mjs
// AA-1298: the design tokens source (frontend/design-tokens/*.json, DTCG format 2025.10) and how its values get into
// app/_kit/core/tokens.css. Pure functions plus one file reader; Node only, no packages (the contrast test runs before
// npm ci). The command line is scripts/kit-tokens.mjs, the guide docs/context/kit-tokens-source.md.
//
// The JSON holds VALUES; tokens.css keeps the order, the selectors and the comments that explain each value. The
// generator writes a value in place, so a token that is in only one of the two is an error that names it.

import { readFileSync } from "node:fs";
import { isDeepStrictEqual } from "node:util";

export const EXT = "com.adventureasia.css";
export const SOURCE_DIR = "frontend/design-tokens";
export const CSS_FILE = "frontend/app/_kit/core/tokens.css";

/** Each source file and the tokens.css block it fills. */
export const SOURCES = {
  scale: { file: "base.tokens.json", selector: ":root" },
  light: { file: "theme.light.tokens.json", selector: ':root, [data-theme="light"]' },
  dark: { file: "theme.dark.tokens.json", selector: '[data-theme="dark"]' },
  roles: { file: "roles.tokens.json", selector: ":root, body, [data-theme]" },
};
const THEMES = ["light", "dark"];

/** A token may refer to its own tier or to a lower one. `scale` is the theme-free tier. */
export const TIER_LEVEL = { scale: 0, palette: 0, role: 1, component: 2 };

/** The three roles that read a sidebar colour: AA-1227 defined them over the older `side-*` names, and turning the
 *  link round would change tokens.css. A new link upwards fails; one of these that goes away must leave the list. */
export const UPWARD_LINKS = ["surface-inverse", "fg-on-inverse", "fg-on-inverse-subtle"];

const NUM = "-?(?:\\d+\\.?\\d*|\\.\\d+)";
const ALIAS = /^\{([^{}]+)\}$/;

/** "{palette.accent}" → "palette.accent"; null when the value is not a reference. */
export const aliasPath = (value) => (typeof value === "string" ? ALIAS.exec(value)?.[1] ?? null : null);

/** The four source files, parsed. `dir` is a file: URL of the folder, with a trailing slash. */
export function loadSources(dir = new URL("../design-tokens/", import.meta.url)) {
  return Object.fromEntries(Object.entries(SOURCES).map(([key, { file }]) =>
    [key, JSON.parse(readFileSync(new URL(file, dir), "utf8"))]));
}

const isObject = (v) => Boolean(v) && typeof v === "object";

function tokenOf(path, node) {
  const { name = "", tier, css } = node.$extensions?.[EXT] ?? {};
  return { path, name: String(name).replace(/^--aa-/, ""), tier, type: node.$type, value: node.$value, css, node };
}

/** Every token of one file: { path, name (without --aa-), tier, type, value, css, node }. */
export function flatten(doc) {
  const walk = (node, path) => Object.entries(node).filter(([key]) => !key.startsWith("$")).flatMap(([key, child]) => {
    const here = [...path, key];
    if (!isObject(child)) throw new Error(`${here.join(".")}: neither a token nor a group`);
    return "$value" in child ? [tokenOf(here.join("."), child)] : walk(child, here);
  });
  return walk(doc, []);
}

/** The values a file sets under another selector (a breakpoint, reduced motion, the app shell):
 *  { "<selector>": { "--aa-name": "css text" } }. */
export const scopesOf = (doc) => doc.$extensions?.[EXT]?.scopes ?? {};

// ── CSS text <-> DTCG value ─────────────────────────────────────────────────────────────────────────────────────

/** "#DB9628" (and an alpha) → the DTCG colour value. */
export function colorValue(hex, alpha = 1) {
  if (!/^#[0-9a-f]{6}$/i.test(String(hex))) throw new Error(`not a #rrggbb colour: ${hex}`);
  const components = [1, 3, 5].map((i) => Number((parseInt(hex.slice(i, i + 2), 16) / 255).toFixed(4)));
  return { colorSpace: "srgb", components, alpha, hex };
}

function colorFromCss(css) {
  if (css === "transparent") return colorValue("#000000", 0);
  const m = /^rgba\((\d+), (\d+), (\d+), ([\d.]+)\)$/.exec(css);
  if (!m) return colorValue(css);
  return colorValue(`#${m.slice(1, 4).map((c) => Number(c).toString(16).padStart(2, "0")).join("")}`.toUpperCase(),
    Number(m[4]));
}

function unitFromCss(css, units) {
  if (css === "0") return { value: 0, unit: units[0] };
  const m = new RegExp(`^(${NUM})(${units.join("|")})$`).exec(css);
  if (!m) throw new Error(`not a value in ${units.join(" or ")}: ${css}`);
  return { value: Number(m[1]), unit: m[2] };
}

function shadowFromCss(css) {
  const layers = css.split(/,\s*(?![^(]*\))/).map((layer) => {
    const m = new RegExp(`^(inset )?(${NUM}(?:px)?) (${NUM}(?:px)?) (${NUM}(?:px)?)(?: (${NUM}(?:px)?))? (rgba\\(.+\\))$`)
      .exec(layer);
    if (!m) throw new Error(`shadow layer not understood: ${layer}`);
    const [offsetX, offsetY, blur, spread] = [m[2], m[3], m[4], m[5] ?? "0"].map((v) => unitFromCss(v, ["px"]));
    return { color: colorFromCss(m[6]), offsetX, offsetY, blur, spread, inset: Boolean(m[1]) };
  });
  return layers.length === 1 ? layers[0] : layers;
}

function numberFromCss(css) {
  const m = new RegExp(`^(${NUM})(%?)$`).exec(css);
  if (!m) throw new Error(`not a number: ${css}`);
  return m[2] ? Number(m[1]) / 100 : Number(m[1]);
}

function mixOrColour(css, pathOf) {
  const mix = /^color-mix\(in srgb, var\(--aa-([\w-]+)\) /.exec(css);
  if (!mix) return colorFromCss(css);
  const path = pathOf(mix[1]);
  if (!path) throw new Error(`color-mix of an unknown token: --aa-${mix[1]}`);
  return `{${path}}`;
}

function easingFromCss(css) {
  const m = /^cubic-bezier\((.+)\)$/.exec(css);
  if (!m) throw new Error(`not a cubic-bezier(): ${css}`);
  return m[1].split(/,\s*/).map(Number);
}

/** Per $type, how a CSS text becomes the DTCG value. */
const FROM_CSS = {
  color: mixOrColour,
  dimension: (css) => unitFromCss(/^clamp\(.+, ([^,]+)\)$/.exec(css)?.[1] ?? css, ["px", "rem"]),
  duration: (css) => unitFromCss(css, ["ms", "s"]),
  number: numberFromCss,
  fontFamily: (css) =>
    css.replace(/var\(--[\w-]+, ("[^"]+")\)/g, "$1").split(/,\s*/).map((f) => f.replace(/^"|"$/g, "")),
  cubicBezier: easingFromCss,
  shadow: shadowFromCss,
};

/** The DTCG value of a CSS text. A clamp() size gives its upper bound (the desktop size), a percentage a fraction, a
 *  color-mix() the reference to the colour it starts from (the text is exact, DTCG has no form for a mix). */
export function valueFromCss(type, css, pathOf = () => null) {
  if (!Object.hasOwn(FROM_CSS, type)) throw new Error(`unknown $type: ${type}`);
  return FROM_CSS[type](css, pathOf);
}

/** The CSS text of a token that is not a reference: its own `css` text, else written from the value. */
function cssOf(token) {
  if (token.css !== undefined) return token.css;
  const { type, value } = token;
  if (type === "color" && value.alpha === 1) return value.hex;
  if (type === "dimension" || type === "duration") return `${value.value}${value.unit}`;
  if (type === "number") return String(value);
  throw new Error(`a ${type} like this needs its CSS text in $extensions["${EXT}"].css`);
}

// ── The model: checked tokens of the four files ─────────────────────────────────────────────────────────────────

/** Each token on its own: tier, path, CSS name, $type, the right file, no double. */
function tokenProblems(key, tokens) {
  const seen = new Set();
  return tokens.flatMap((t) => {
    const checks = [
      [t.tier in TIER_LEVEL, `unknown tier "${t.tier}"`],
      [t.path === `${t.tier}.${t.name}`, `the path must be <tier>.<CSS name without --aa->, got ${t.tier}.${t.name}`],
      [t.node.$extensions?.[EXT]?.name === `--aa-${t.name}`, "the CSS name must start with --aa-"],
      [Object.hasOwn(FROM_CSS, t.type), `unknown $type "${t.type}"`],
      [(t.tier === "scale") === (key === "scale"), `tier ${t.tier} does not belong in this file`],
      [!seen.has(t.name), "defined twice"],
    ];
    seen.add(t.name);
    return checks.filter(([ok]) => !ok).map(([, msg]) => `${SOURCES[key].file} ${t.path}: ${msg}`);
  });
}

/** A theme-free name, a theme name and a role name never meet. */
function overlapProblems(files) {
  const theme = new Set([...files.light, ...files.dark].map((t) => t.name));
  const roles = new Set(files.roles.map((t) => t.name));
  return [
    ...files.roles.filter((t) => theme.has(t.name)).map((t) => `--aa-${t.name}: a role is also a theme token`),
    ...files.scale.filter((t) => theme.has(t.name) || roles.has(t.name))
      .map((t) => `--aa-${t.name}: a theme-free token is also in a theme or a role`),
  ];
}

/** Light and dark: the same names, each with the same $type, tier and reference. */
function themeProblems({ light, dark }) {
  const [inLight, inDark] = [light, dark].map((list) => new Map(list.map((t) => [t.name, t])));
  const form = (t) => [t.type, t.tier, aliasPath(t.value)].join(" ");
  return [
    ...light.filter((t) => !inDark.has(t.name)).map((t) => `--aa-${t.name}: only in ${SOURCES.light.file}, both themes need it`),
    ...dark.filter((t) => !inLight.has(t.name)).map((t) => `--aa-${t.name}: only in ${SOURCES.dark.file}, both themes need it`),
    ...light.filter((t) => inDark.has(t.name) && form(t) !== form(inDark.get(t.name)))
      .map((t) => `--aa-${t.name}: the $type, the tier or the reference differs between light and dark`),
  ];
}

/** One step of a reference: what is wrong with `t` referring to `next`. */
function linkProblems(t, next) {
  const out = [];
  if (next.type !== t.type) out.push(`${t.path}: a ${t.type} refers to a ${next.type}`);
  if (TIER_LEVEL[next.tier] > TIER_LEVEL[t.tier] && !UPWARD_LINKS.includes(t.name)) {
    out.push(`${t.path}: a ${t.tier} token refers up to ${next.path}`);
  }
  return out;
}

/** Follow the references of one token to the end: every target exists, no cycle, every step allowed. */
function chainProblems(byPath, start) {
  const out = [];
  const trail = [start.path];
  for (let t = start; aliasPath(t.value);) {
    const next = byPath.get(aliasPath(t.value));
    if (!next) return [...out, `${t.path}: refers to ${t.value}, which does not exist`];
    if (trail.includes(next.path)) return [...out, `${start.path}: reference cycle ${trail.join(" -> ")}`];
    out.push(...linkProblems(t, next));
    trail.push(next.path);
    t = next;
  }
  return out;
}

/** An entry of UPWARD_LINKS that no longer refers up must leave the list. */
function staleUpwardLinks({ files, light }) {
  const up = new Set([...files.light, ...files.roles]
    .filter((t) => TIER_LEVEL[light.get(aliasPath(t.value))?.tier] > TIER_LEVEL[t.tier]).map((t) => t.name));
  return UPWARD_LINKS.filter((name) => !up.has(name)).map((name) => `--aa-${name}: no longer refers up, take it out of UPWARD_LINKS`);
}

/** The tokens whose $value is not what their css text or hex gives. */
function valueProblems(model) {
  return Object.entries(SOURCES).flatMap(([key, { file }]) => model.files[key].flatMap((t) => {
    try {
      if (isDeepStrictEqual(expectedValue(model, t), t.value)) return [];
      return [`${file} ${t.path}: $value does not match its ${t.css === undefined ? "hex" : "css text"}; run npm run kit:tokens`];
    } catch (e) {
      return [`${file} ${t.path}: ${e.message}`];
    }
  }));
}

/** Every token by file, with lookups. Throws one Error that lists every problem found (names, tiers, types, themes that
 *  differ, references, a CSS text and a value that disagree). `checkValues: false` skips the last check: the generator
 *  repairs it. */
export function readModel(sources, { checkValues = true } = {}) {
  const files = Object.fromEntries(Object.keys(SOURCES).map((key) => [key, flatten(sources[key])]));
  const byPath = (theme) => new Map([...files[theme], ...files.roles].map((t) => [t.path, t]));
  const model = { sources, files, light: byPath("light"), dark: byPath("dark") };
  const problems = [
    ...Object.keys(SOURCES).flatMap((key) => tokenProblems(key, files[key])),
    ...overlapProblems(files),
    ...themeProblems(files),
    ...THEMES.flatMap((theme) => [...model[theme].values()]
      .flatMap((t) => chainProblems(model[theme], t).map((msg) => `${theme} ${msg}`))),
    ...files.scale.filter((t) => aliasPath(t.value)).map((t) => `base ${t.path}: a theme-free token holds its own value`),
    ...staleUpwardLinks(model),
  ];
  if (checkValues && !problems.length) problems.push(...valueProblems(model));
  if (problems.length) throw new Error([...new Set(problems)].join("\n"));
  return model;
}

/** What `$value` must be: made from the css text when the token has one, a colour from its hex, else as written. */
function expectedValue(model, t) {
  const pathOf = (name) => [...model.files.light, ...model.files.roles].find((x) => x.name === name)?.path ?? null;
  if (t.css !== undefined) return valueFromCss(t.type, t.css, pathOf);
  if (t.type === "color" && !aliasPath(t.value)) return colorValue(t.value?.hex, t.value?.alpha ?? 1);
  return t.value;
}

/** The last token a reference chain leads to, in one theme. */
export function resolveToken(model, theme, token) {
  let t = token;
  while (aliasPath(t.value) && t.css === undefined) t = model[theme].get(aliasPath(t.value));
  return t;
}

/** The CSS text of every token of one file, keyed without the prefix. A theme file writes the value a reference leads
 *  to; the roles file writes the reference itself (`var(--aa-ink)`), so a tenant theme and a pinned subtree still count. */
export function cssValues(model, key) {
  return Object.fromEntries(model.files[key].map((t) => {
    try {
      if (key === "roles" && t.css === undefined && aliasPath(t.value)) {
        return [t.name, `var(--aa-${model.light.get(aliasPath(t.value)).name})`];
      }
      return [t.name, cssOf(THEMES.includes(key) ? resolveToken(model, key, t) : t)];
    } catch (e) {
      throw new Error(`${SOURCES[key].file} ${t.path}: ${e.message}`);
    }
  }));
}

// ── tokens.css: find the values, put the source's in ────────────────────────────────────────────────────────────

/** Every `--aa-*` declaration of a stylesheet: { selector, name, value, start, end } (offsets of the value). Comments
 *  are ignored; a block in an at-rule gets the selector "<at-rule> <selector>". */
export function cssDeclarations(css) {
  const code = css.replace(/\/\*[\s\S]*?\*\//g, (c) => c.replace(/[^\n]/g, " "));
  const out = [];
  const stack = [];
  let from = 0;
  const read = (end) => {
    for (const m of code.slice(from, end).matchAll(/(--aa-[\w-]+)(\s*:\s*)([^;]+)/g)) {
      const start = from + m.index + m[1].length + m[2].length;
      const value = m[3].trimEnd();
      out.push({ selector: stack.join(" "), name: m[1].slice(5), value, start, end: start + value.length });
    }
  };
  for (let i = 0; i < code.length; i += 1) {
    if (code[i] === "{") {
      stack.push(code.slice(from, i).slice(code.slice(from, i).lastIndexOf(";") + 1).trim().replace(/\s+/g, " "));
      from = i + 1;
    } else if (code[i] === "}") {
      read(i);
      stack.pop();
      from = i + 1;
    }
  }
  return out;
}

/** What each block of tokens.css must hold: Map selector → { file, values }. */
function wantedBlocks(model) {
  const want = new Map();
  for (const [key, { file, selector }] of Object.entries(SOURCES)) {
    const scopes = Object.entries(scopesOf(model.sources[key])).map(([scope, values]) =>
      [scope, Object.fromEntries(Object.entries(values).map(([n, v]) => [n.replace(/^--aa-/, ""), v]))]);
    for (const [block, values] of [[selector, cssValues(model, key)], ...scopes]) {
      if (want.has(block)) throw new Error(`${file}: the block "${block}" is defined twice`);
      want.set(block, { file, values });
    }
  }
  return want;
}

/** The names that are in only one of tokens.css and the source, or twice in one block. */
function nameProblems(declarations, want) {
  const idOf = (selector, name) => `${selector} ${name}`;
  const seen = new Set();
  const inCss = declarations.flatMap(({ selector, name }) => {
    const [block, id] = [want.get(selector), idOf(selector, name)];
    if (seen.has(id)) return [`--aa-${name}: twice in the tokens.css block ${selector}`];
    seen.add(id);
    if (block && Object.hasOwn(block.values, name)) return [];
    return [`--aa-${name}: in the tokens.css block ${selector} but not in ${SOURCE_DIR}/${block?.file ?? "*.json"}; add it there`];
  });
  const inJson = [...want].flatMap(([selector, { file, values }]) =>
    Object.keys(values).filter((name) => !seen.has(idOf(selector, name))).map((name) =>
      `--aa-${name}: in ${SOURCE_DIR}/${file} but not in the tokens.css block ${selector}; add a line for it there, with its reason`));
  return [...inCss, ...inJson];
}

/** tokens.css with every value taken from the source, and the list of values that changed. Throws one Error that names
 *  every token that is in only one of the two. */
export function writeCss(css, model) {
  const want = wantedBlocks(model);
  const declarations = cssDeclarations(css);
  const problems = nameProblems(declarations, want);
  if (problems.length) throw new Error(problems.join("\n"));
  const changes = [];
  let out = "";
  let at = 0;
  for (const d of declarations) {
    const { file, values } = want.get(d.selector);
    const value = values[d.name];
    if (value !== d.value) changes.push({ name: d.name, selector: d.selector, file, from: d.value, to: value });
    out += css.slice(at, d.start) + value;
    at = d.end;
  }
  return { css: out + css.slice(at), changes };
}

// ── The JSON text ───────────────────────────────────────────────────────────────────────────────────────────────

const inline = (v) => {
  if (Array.isArray(v)) return `[${v.map(inline).join(", ")}]`;
  if (isObject(v)) return `{ ${Object.entries(v).map(([k, x]) => `${JSON.stringify(k)}: ${inline(x)}`).join(", ")} }`;
  return JSON.stringify(v);
};

/** The one layout of a token file: groups indented, each token on one line (a value change is a one-line diff). */
export function formatDoc(doc) {
  const block = (node, pad) => {
    const lines = Object.entries(node).map(([k, v]) => {
      const nested = isObject(v) && !Array.isArray(v) && !("$value" in v);
      return `${pad}  ${JSON.stringify(k)}: ${nested ? block(v, `${pad}  `) : inline(v)}`;
    });
    return `{\n${lines.join(",\n")}\n${pad}}`;
  };
  return `${block(doc, "")}\n`;
}

/** The source files' text with every `$value` made again from its css text or hex: { key: text }. */
export function sourceTexts(sources) {
  const copy = structuredClone(sources);
  const model = readModel(copy, { checkValues: false });
  return Object.fromEntries(Object.keys(SOURCES).map((key) => {
    for (const t of model.files[key]) {
      try {
        t.node.$value = expectedValue(model, t);
      } catch (e) {
        throw new Error(`${SOURCES[key].file} ${t.path}: ${e.message}`);
      }
    }
    return [key, formatDoc(copy[key])];
  }));
}
