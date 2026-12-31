// frontend/scripts/kit-tokens.mjs — writes the values of design-tokens/*.json (the DTCG source, AA-1298) into
// app/_kit/core/tokens.css. Only values change: the order, the selectors and the comments of tokens.css stay.
// It also writes design-tokens/figma/, the files the Figma variables import takes.
//
// Run from frontend/ after a change in design-tokens/:   npm run kit:tokens
// First it makes each `$value` again from the token's css text (or a colour from its hex), so one edit is enough.
// `--check` only reports (exit 1 when something is stale); lib/kitTokensSource.test.mjs and lib/kitTokensFigma.test.mjs check the same in CI.

import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { SOURCES, SOURCE_DIR, loadSources, readModel, sourceTexts, writeCss } from "../lib/kitTokens.mjs";
import { FIGMA_README, figmaTexts } from "../lib/kitTokensFigma.mjs";

const CHECK = process.argv.includes("--check");
const SOURCE = new URL("../design-tokens/", import.meta.url);
const CSS = new URL("../app/_kit/core/tokens.css", import.meta.url);

/** The files whose text differs from what they should be: [{ url, label, text }], and the changed CSS values. */
function plan() {
  const texts = sourceTexts(loadSources(SOURCE));
  const sources = Object.fromEntries(Object.entries(texts).map(([k, t]) => [k, JSON.parse(t)]));
  const css = writeCss(readFileSync(CSS, "utf8"), readModel(sources));
  const files = Object.entries(texts).map(([k, text]) =>
    ({ url: new URL(SOURCES[k].file, SOURCE), label: `${SOURCE_DIR}/${SOURCES[k].file}`, text }));
  for (const [path, text] of Object.entries(figmaTexts(sources, readFileSync(new URL(FIGMA_README, SOURCE), "utf8")))) {
    files.push({ url: new URL(path, SOURCE), label: `${SOURCE_DIR}/${path}`, text });
  }
  files.push({ url: CSS, label: "tokens.css", text: css.css });
  return { stale: files.filter((f) => !existsSync(f.url) || readFileSync(f.url, "utf8") !== f.text), changes: css.changes };
}

try {
  const { stale, changes } = plan();
  for (const c of changes) console.log(`kit-tokens: --aa-${c.name} in ${c.selector}: ${c.from} -> ${c.to} (${c.file})`);
  if (!stale.length) console.log("kit-tokens: tokens.css has the values of design-tokens");
  else if (CHECK) {
    console.error(`kit-tokens: stale: ${stale.map((f) => f.label).join(", ")}; edit design-tokens, then npm run kit:tokens`);
    process.exitCode = 1;
  } else {
    for (const f of stale) writeFileSync(f.url, f.text);
    console.log(`kit-tokens: wrote ${stale.map((f) => f.label).join(", ")}`);
    if (changes.length) console.log("kit-tokens: tokens.css is a kit core file: run npm run kit:manifest, then sync the consumers");
  }
} catch (e) {
  console.error(`kit-tokens: ${e.message}`);
  process.exitCode = 1;
}
