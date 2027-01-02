// frontend/lib/kitTokensFigma.mjs
// AA-1298: the tokens source (design-tokens/*.json) as files the Figma variables import accepts. One file is one mode:
// figma/theme/light + dark make the collection "AA theme", figma/scale/base makes "AA scale". Written by
// scripts/kit-tokens.mjs, never by hand. One way only: a change made in Figma does not come back to the code.
//
// What the import takes (Figma help, "Modes for variables", read 31/12/2026): sRGB colours, dimensions in px, durations
// in seconds, one font name, numbers; a reference inside one file. Everything else is left out and listed in the README.

import { readSourceTokens } from "./contrast.mjs";
import { aliasPath, colorValue, formatDoc, readModel } from "./kitTokens.mjs";

export const FIGMA_FILES = { light: "figma/theme/light.tokens.json", dark: "figma/theme/dark.tokens.json", scale: "figma/scale/base.tokens.json" };
export const FIGMA_README = "figma/README.md";
const REM_PX = 16;

/** Why Figma cannot take a token as a variable; null when it can. */
export function leftOutReason({ type, css = "" }) {
  if (type === "shadow") return "a shadow (in Figma: an effect style)";
  if (type === "cubicBezier") return "an easing curve";
  if (css.startsWith("clamp(")) return "a fluid size, it follows the window width";
  if (css.endsWith("%")) return "a percentage used in a colour mix";
  return null;
}

/** The value in a form the import accepts. */
function figmaValue({ type, value }) {
  if (type === "dimension") return { value: value.unit === "rem" ? value.value * REM_PX : value.value, unit: "px" };
  if (type === "duration") return { value: value.unit === "ms" ? value.value / 1000 : value.value, unit: "s" };
  if (type === "fontFamily") return [value].flat()[0];
  return value;
}

/** { docs: { light, dark, scale }, leftOut: [{ name, reason }] } from the parsed source files. */
export function figmaExport(sources) {
  const model = readModel(sources);
  const resolved = readSourceTokens(sources);
  const leftOut = new Map();
  const docs = {};
  for (const key of Object.keys(FIGMA_FILES)) {
    const doc = {};
    for (const t of key === "scale" ? model.files.scale : model[key].values()) {
      const reason = leftOutReason(t);
      if (reason) { leftOut.set(t.name, reason); continue; }
      let $value = figmaValue(t);
      // A color-mix() refers to the colour it starts from: Figma gets the mixed colour instead.
      if (aliasPath(t.value) && t.css !== undefined) $value = colorValue(resolved[key][t.name].toUpperCase());
      (doc[t.tier] ??= {})[t.name] = { $type: t.type, $value };
    }
    docs[key] = doc;
  }
  return { docs, leftOut: [...leftOut].map(([name, reason]) => ({ name, reason })) };
}

const START = "<!-- kit-tokens:start (written by npm run kit:tokens) -->";
const END = "<!-- kit-tokens:end -->";
const count = (doc) => Object.values(doc).reduce((n, group) => n + Object.keys(group).length, 0);

/** The README with its counts and its left-out list made again between the two markers. */
export function figmaReadme(readme, { docs, leftOut }) {
  const [from, to] = [readme.indexOf(START), readme.indexOf(END)];
  if (from < 0 || to < from) throw new Error(`${FIGMA_README}: the kit-tokens markers are missing`);
  const body = [
    "| Collection | Modes | Variables |", "|---|---|---|",
    `| AA theme | light, dark | ${count(docs.light)} |`, `| AA scale | one | ${count(docs.scale)} |`, "",
    `Left out (${leftOut.length}), because a Figma variable cannot hold them:`, "",
    "| Token | Why |", "|---|---|", ...leftOut.map((t) => `| \`--aa-${t.name}\` | ${t.reason} |`),
  ];
  return `${readme.slice(0, from)}${START}\n\n${body.join("\n")}\n\n${readme.slice(to)}`;
}

/** Every generated file: { path under design-tokens/: text }. */
export function figmaTexts(sources, readme) {
  const out = figmaExport(sources);
  return {
    ...Object.fromEntries(Object.entries(FIGMA_FILES).map(([key, path]) => [path, formatDoc(out.docs[key])])),
    [FIGMA_README]: figmaReadme(readme, out),
  };
}
