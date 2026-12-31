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

const TYPES = ["color", "dimension", "duration", "number", "fontFamily", "cubicBezier", "shadow"];
const NUM = "-?(?:\\d+\\.?\\d*|\\.\\d+)";
const ALIAS = /^\{([^{}]+)\}$/;

/** "{palette.accent}" → "palette.accent"; null when the value is not a reference. */
export const aliasPath = (value) => (typeof value === "string" ? ALIAS.exec(value)?.[1] ?? null : null);

/** The four source files, parsed. `dir` is a file: URL of the folder, with a trailing slash. */
export function loadSources(dir = new URL("../design-tokens/", import.meta.url)) {
  return Object.fromEntries(Object.entries(SOURCES).map(([key, { file }]) =>
    [key, JSON.parse(readFileSync(new URL(file, dir), "utf8"))]));
}

/** Every token of one file: { path, name (without --aa-), tier, type, value, css, node }. */
export function flatten(doc) {
  const out = [];
  const walk = (node, path) => {
    for (const [key, child] of Object.entries(node)) {
      if (key.startsWith("$")) continue;
      const here = [...path, key];
      if (child && typeof child === "object" && "$value" in child) {
        const ext = child.$extensions?.[EXT] ?? {};
        out.push({ path: here.join("."), name: String(ext.name ?? "").replace(/^--aa-/, ""), tier: ext.tier,
          type: child.$type, value: child.$value, css: ext.css, node: child });
      } else if (child && typeof child === "object") walk(child, here);
      else throw new Error(`${here.join(".")}: neither a token nor a group`);
    }
  };
  walk(doc, []);
  return out;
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

/** The DTCG value of a CSS text. A clamp() size gives its upper bound (the desktop size), a percentage a fraction, a
 *  color-mix() the reference to the colour it starts from (the text is exact, DTCG has no form for a mix). */
export function valueFromCss(type, css, pathOf = () => null) {
  if (type === "color") {
    const mix = /^color-mix\(in srgb, var\(--aa-([\w-]+)\) /.exec(css);
    if (!mix) return colorFromCss(css);
    const path = pathOf(mix[1]);
    if (!path) throw new Error(`color-mix of an unknown token: --aa-${mix[1]}`);
    return `{${path}}`;
  }
  if (type === "dimension") {
    const clamp = /^clamp\(.+, ([^,]+)\)$/.exec(css);
    return unitFromCss(clamp ? clamp[1] : css, ["px", "rem"]);
  }
  if (type === "duration") return unitFromCss(css, ["ms", "s"]);
  if (type === "number") {
    const m = new RegExp(`^(${NUM})(%?)$`).exec(css);
    if (!m) throw new Error(`not a number: ${css}`);
    return m[2] ? Number(m[1]) / 100 : Number(m[1]);
  }
  if (type === "fontFamily") {
    return css.replace(/var\(--[\w-]+, ("[^"]+")\)/g, "$1").split(/,\s*/).map((f) => f.replace(/^"|"$/g, ""));
  }
  if (type === "cubicBezier") {
    const m = /^cubic-bezier\((.+)\)$/.exec(css);
    if (!m) throw new Error(`not a cubic-bezier(): ${css}`);
    return m[1].split(/,\s*/).map(Number);
  }
  if (type === "shadow") return shadowFromCss(css);
  throw new Error(`unknown $type: ${type}`);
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

/** Every token by file, with lookups. Throws one Error that lists every problem found (names, tiers, types, themes that differ,
 *  references, a CSS text and a value that disagree). `checkValues: false` skips the last check: the generator repairs it. */
export function readModel(sources, { checkValues = true } = {}) {
  const problems = [];
  const files = {};
  for (const [key, { file }] of Object.entries(SOURCES)) {
    files[key] = flatten(sources[key]);
    const seen = new Set();
    for (const t of files[key]) {
      const bad = (msg) => problems.push(`${file} ${t.path}: ${msg}`);
      if (!(t.tier in TIER_LEVEL)) bad(`unknown tier "${t.tier}"`);
      if (t.path !== `${t.tier}.${t.name}`) bad(`the path must be <tier>.<CSS name without --aa->, got ${t.tier}.${t.name}`);
      if (t.node.$extensions?.[EXT]?.name !== `--aa-${t.name}`) bad("the CSS name must start with --aa-");
      if (!TYPES.includes(t.type)) bad(`unknown $type "${t.type}"`);
      if ((t.tier === "scale") !== (key === "scale")) bad(`tier ${t.tier} does not belong in this file`);
      if (seen.has(t.name)) bad("defined twice");
      seen.add(t.name);
    }
  }
  // A theme-free name, a theme name and a role name never meet.
  const themeNames = new Set([...files.light, ...files.dark].map((t) => t.name));
  for (const t of files.roles) if (themeNames.has(t.name)) problems.push(`--aa-${t.name}: a role is also a theme token`);
  for (const t of files.scale) {
    if (themeNames.has(t.name) || files.roles.some((r) => r.name === t.name)) {
      problems.push(`--aa-${t.name}: a theme-free token is also in a theme or a role`);
    }
  }
  const [light, dark] = THEMES.map((k) => new Map(files[k].map((t) => [t.name, t])));
  for (const name of themeNames) {
    const [l, d] = [light.get(name), dark.get(name)];
    if (!l || !d) problems.push(`--aa-${name}: only in ${SOURCES[l ? "light" : "dark"].file}, both themes need it`);
    else if (l.type !== d.type || l.tier !== d.tier || aliasPath(l.value) !== aliasPath(d.value)) {
      problems.push(`--aa-${name}: the $type, the tier or the reference differs between light and dark`);
    }
  }

  const model = { sources, files };
  const upward = new Set();
  for (const theme of THEMES) {
    const byPath = new Map([...files[theme], ...files.roles].map((t) => [t.path, t]));
    model[theme] = byPath;
    for (const start of byPath.values()) {
      const trail = [start.path];
      let t = start;
      while (aliasPath(t.value)) {
        const next = byPath.get(aliasPath(t.value));
        if (!next) { problems.push(`${theme} ${t.path}: refers to ${t.value}, which does not exist`); break; }
        if (trail.includes(next.path)) { problems.push(`${theme} ${start.path}: reference cycle ${trail.join(" -> ")}`); break; }
        if (next.type !== t.type) problems.push(`${theme} ${t.path}: a ${t.type} refers to a ${next.type}`);
        if (TIER_LEVEL[next.tier] > TIER_LEVEL[t.tier]) {
          upward.add(t.name);
          if (!UPWARD_LINKS.includes(t.name)) problems.push(`${theme} ${t.path}: a ${t.tier} token refers up to ${next.path}`);
        }
        trail.push(next.path);
        t = next;
      }
    }
  }
  for (const t of files.scale) if (aliasPath(t.value)) problems.push(`base ${t.path}: a theme-free token holds its own value`);
  for (const name of UPWARD_LINKS) {
    if (themeNames.size && !upward.has(name)) problems.push(`--aa-${name}: no longer refers up, take it out of UPWARD_LINKS`);
  }
  if (checkValues && !problems.length) {
    for (const [key, { file }] of Object.entries(SOURCES)) {
      for (const t of files[key]) {
        try {
          if (!isDeepStrictEqual(expectedValue(model, key, t), t.value)) {
            problems.push(`${file} ${t.path}: $value does not match its ${t.css === undefined ? "hex" : "css text"}; run npm run kit:tokens`);
          }
        } catch (e) {
          problems.push(`${file} ${t.path}: ${e.message}`);
        }
      }
    }
  }
  if (problems.length) throw new Error([...new Set(problems)].join("\n"));
  return model;
}

/** What `$value` must be: made from the css text when the token has one, a colour from its hex, else as written. */
function expectedValue(model, key, t) {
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

/** tokens.css with every value taken from the source, and the list of values that changed. Throws one Error that names
 *  every token that is in only one of the two. */
export function writeCss(css, model) {
  const want = new Map();
  for (const [key, { file, selector }] of Object.entries(SOURCES)) {
    want.set(selector, { file, values: cssValues(model, key) });
    for (const [scope, values] of Object.entries(scopesOf(model.sources[key]))) {
      if (want.has(scope)) throw new Error(`${file}: the scope "${scope}" is defined twice`);
      want.set(scope, { file, values: Object.fromEntries(Object.entries(values).map(([n, v]) => [n.replace(/^--aa-/, ""), v])) });
    }
  }
  const problems = [];
  const changes = [];
  const seen = new Set();
  let out = "";
  let at = 0;
  for (const d of cssDeclarations(css)) {
    const block = want.get(d.selector);
    const id = `${d.selector} ${d.name}`;
    if (seen.has(id)) problems.push(`--aa-${d.name}: twice in the tokens.css block ${d.selector}`);
    seen.add(id);
    if (!block || !Object.hasOwn(block.values, d.name)) {
      problems.push(`--aa-${d.name}: in the tokens.css block ${d.selector} but not in ${SOURCE_DIR}/${block?.file ?? "*.json"}; add it there`);
      continue;
    }
    const value = block.values[d.name];
    if (value !== d.value) changes.push({ name: d.name, selector: d.selector, file: block.file, from: d.value, to: value });
    out += css.slice(at, d.start) + value;
    at = d.end;
  }
  for (const [selector, { file, values }] of want) {
    for (const name of Object.keys(values)) {
      if (!seen.has(`${selector} ${name}`)) {
        problems.push(`--aa-${name}: in ${SOURCE_DIR}/${file} but not in the tokens.css block ${selector}; add a line for it there, with its reason`);
      }
    }
  }
  if (problems.length) throw new Error(problems.join("\n"));
  return { css: out + css.slice(at), changes };
}

// ── The JSON text ───────────────────────────────────────────────────────────────────────────────────────────────

const inline = (v) => {
  if (Array.isArray(v)) return `[${v.map(inline).join(", ")}]`;
  if (v && typeof v === "object") return `{ ${Object.entries(v).map(([k, x]) => `${JSON.stringify(k)}: ${inline(x)}`).join(", ")} }`;
  return JSON.stringify(v);
};

/** The one layout of a token file: groups indented, each token on one line (a value change is a one-line diff). */
export function formatDoc(doc) {
  const block = (node, pad) => {
    const lines = Object.entries(node).map(([k, v]) => {
      const nested = v && typeof v === "object" && !Array.isArray(v) && !("$value" in v);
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
        t.node.$value = expectedValue(model, key, t);
      } catch (e) {
        throw new Error(`${SOURCES[key].file} ${t.path}: ${e.message}`);
      }
    }
    return [key, formatDoc(copy[key])];
  }));
}
