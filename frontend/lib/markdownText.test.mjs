// AA-1220 — lib/markdownText.ts: the words of a Markdown page change, its links, images and code do not. Runs on the
// real remark parser the renderer uses, with the transform the Docs reader passes (strip internal references, then
// account IDs). Invented account IDs and names only.
import assert from "node:assert/strict";
import { test } from "node:test";
import { unified } from "unified";
import remarkParse from "remark-parse";
import remarkGfm from "remark-gfm";
import remarkRehype from "remark-rehype";

import { remarkTransformText } from "./markdownText.ts";
import { stripInternalRefsText } from "./issueIds.ts";
import { MAIN_ACCOUNT, LLM_ACCOUNT, withAccountIds } from "./awsAccounts.ts";

// the same keys the page sees, spelled through the one file allowed to (AA-998 guard)
const DIR = {
  [LLM_ACCOUNT]: { account_id: "444455556666", name: "444455556666", label: null, role: "llm" },
  [MAIN_ACCOUNT]: { account_id: "111122223333", name: "111122223333", label: null, role: "main" },
};
const shown = (text) => withAccountIds(stripInternalRefsText(text), DIR);

async function hast(md, fn = shown) {
  const proc = unified().use(remarkParse).use(remarkGfm).use(remarkTransformText, fn).use(remarkRehype);
  return proc.run(proc.parse(md));
}
const text = (n) => (n.type === "text" ? n.value : (n.children ?? []).map(text).join(""));
function all(n, tag, out = []) {
  if (n.type === "element" && n.tagName === tag) out.push(n);
  for (const c of n.children ?? []) all(c, tag, out);
  return out;
}

test("a link target with an issue ID, a session code or an account key stays; its words change", async () => {
  const k = LLM_ACCOUNT;
  const tree = await hast([
    `See the [postmortem of the ${k} refusal](../ops/postmortems/2026-10-29-${k}-bedrock-access-refusal.md).`,
    "Notes: [the export](../../linear-export/zz-project/AA-1165.md) and [S300 log](../sessions/S300.md).",
    `Anchor: [Bedrock on ${k}](#${k}-bedrock).`,
  ].join("\n\n"));
  const links = all(tree, "a");
  assert.deepEqual(links.map((a) => a.properties.href), [
    `../ops/postmortems/2026-10-29-${k}-bedrock-access-refusal.md`,
    "../../linear-export/zz-project/AA-1165.md",
    "../sessions/S300.md",
    `#${k}-bedrock`,
  ]);
  assert.deepEqual(links.map(text), ["postmortem of the 444455556666 refusal", "the export", "log",
    "Bedrock on 444455556666"]);
});

test("an image keeps its source; its alt text is shown without references", async () => {
  const tree = await hast("![AA-1220 before](img/AA-1220-before.png)");
  const [img] = all(tree, "img");
  assert.equal(img.properties.src, "img/AA-1220-before.png");
  assert.equal(img.properties.alt, "before");
});

test("an external URL (autolink or bare) keeps its address and its text", async () => {
  const url = "https://zz.example/browse/PR-20";
  const tree = await hast(`Jira: <${url}> and ${url}/x`);
  const links = all(tree, "a");
  assert.deepEqual(links.map((a) => a.properties.href), [url, `${url}/x`]);
  assert.deepEqual(links.map(text), [url, `${url}/x`]);
});

test("a fenced block and a code span with an account key stay as written", async () => {
  const k = `${MAIN_ACCOUNT.slice(0, 3)}1`; // a retired key in a runbook command
  const tree = await hast([
    `Run \`aws sts get-caller-identity --profile ${k}-admin\` first (AA-998).`,
    "",
    "```bash",
    `aws sts get-caller-identity --profile ${k}-admin`,
    `terraform -chdir=accounts/${k}-bedrock plan   # S278`,
    "```",
  ].join("\n"));
  const codes = all(tree, "code").map(text);
  assert.deepEqual(codes, [
    `aws sts get-caller-identity --profile ${k}-admin`,
    `aws sts get-caller-identity --profile ${k}-admin\nterraform -chdir=accounts/${k}-bedrock plan   # S278\n`,
  ]);
  assert.equal(text(all(tree, "p")[0]), `Run aws sts get-caller-identity --profile ${k}-admin first.`);
});

test("a link that is only a reference goes, with the parenthesis around it", async () => {
  const tree = await hast("Done ([AA-1165](../../linear-export/AA-1165.md)), then the rest.");
  assert.equal(all(tree, "a").length, 0);
  assert.equal(text(all(tree, "p")[0]), "Done, then the rest.");
});

test("prose, headings, table cells and list items read without references, structure unchanged", async () => {
  const tree = await hast([
    "## Admin docs page allowlist (AA-898)",
    "",
    "- item (S241, AA-880)",
    "  - nested **AA-1042 C2** — bold reference",
    "",
    "| A | Live |",
    "|---|---|",
    "| x | S256, AA-1020 |",
  ].join("\n"));
  assert.equal(text(all(tree, "h2")[0]), "Admin docs page allowlist");
  assert.deepEqual(all(tree, "li").map((li) => text(li).trim().split("\n")[0]), ["item", "nested — bold reference"]);
  assert.equal(text(all(tree, "td")[1]).trim(), "");
});

test("without a transform the plugin changes nothing", async () => {
  const md = "Text AA-1 (S300) [x](AA-2.md)";
  const tree = await hast(md, null);
  assert.equal(text(all(tree, "p")[0]), "Text AA-1 (S300) x");
});
