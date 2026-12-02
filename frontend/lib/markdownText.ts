// lib/markdownText.ts — AA-1220: change the words a Markdown page shows, never its links, images or code.
//
// A remark (mdast) plugin for react-markdown (MarkdownView `transformText`). The Docs reader, the AI gateway Guide and
// the Reports drawer show repo Markdown without internal references and with AWS account IDs in place of account keys
// (lib/issueIds, lib/awsAccounts). Rewriting the Markdown source broke the page: link targets, image paths, URLs and
// runbook commands carry the same tokens ("../implementation-notes/<issue>.md", "--profile <key>-admin"), so a link no
// longer resolved and a copied command no longer worked. The plugin runs on the parsed tree instead:
//   - only `text` nodes (prose, headings, table cells, link text) and an image's alt text change;
//   - a link target, an image source, a reference definition, an inline code span, a fenced block (a Mermaid diagram
//     too) and raw HTML (dropped by the renderer anyway) are left as written;
//   - an autolink (a bare URL or <https://…>, its text is the URL) is left as written: its text is the address;
//   - a link (or a bold / italic run) whose whole text is a reference ("[<issue>](../notes/<issue>.md)") goes with its
//     text: an empty link would be an invisible target, so its words join the text around it and are stripped there.
// Source lines do not move, so heading anchors built from the raw page (docsReader outline) still match.

export type TextTransform = (text: string) => string;

type MdNode = {
  type: string;
  value?: string;
  url?: string;
  alt?: string | null;
  children?: MdNode[];
  position?: { start?: unknown; end?: unknown };
};

const SKIP = new Set(["code", "inlineCode", "html", "definition", "math", "inlineMath"]);
/** Inline wrappers whose words alone may be a reference: a link, an emphasis, a strikethrough. */
const WRAPS = new Set(["link", "linkReference", "strong", "emphasis", "delete"]);

function textOf(node: MdNode): string {
  if (node.type === "text") return node.value ?? "";
  if (node.type === "inlineCode") return node.value ?? "";
  return (node.children ?? []).map(textOf).join("");
}

function onlyText(node: MdNode): boolean {
  return (node.children ?? []).every((c) => c.type === "text" || (c.children !== undefined && onlyText(c)));
}

/** A link whose text is its own address (GFM autolink literal, <https://…>, mailto:). */
function isAutolink(node: MdNode): boolean {
  if (node.type !== "link" || !node.url) return false;
  const text = textOf(node);
  return !!text && [text, `http://${text}`, `https://${text}`, `mailto:${text}`].includes(node.url);
}

/** The transformed words with no space at an edge where the source had none ("[S300 log](…)" reads "log", not " log"). */
function sameEdges(before: string, after: string): string {
  let out = after;
  if (!/^\s/.test(before)) out = out.replace(/^\s+/, "");
  if (!/\s$/.test(before)) out = out.replace(/\s+$/, "");
  return out;
}

/** A link or an emphasis whose words would all go: its words, to join the text around it; else null. */
function emptiedWords(k: MdNode, fn: TextTransform): string | null {
  if (!WRAPS.has(k.type) || isAutolink(k) || !onlyText(k)) return null;
  const words = textOf(k);
  return words.trim() && !fn(words).trim() ? words : null;
}

/** A link or an emphasis that would show nothing becomes plain words (then stripped with the text around it). */
function unwrapEmptied(kids: MdNode[], fn: TextTransform): void {
  kids.forEach((k, i) => {
    const words = emptiedWords(k, fn);
    if (words !== null) kids[i] = { type: "text", value: words, position: k.position };
  });
}

/** Adjacent text nodes are one run of words (a pattern such as "(<issue>, <session>)" may span them). */
function mergeText(kids: MdNode[]): void {
  for (let i = kids.length - 1; i > 0; i -= 1) {
    const [prev, cur] = [kids[i - 1], kids[i]];
    if (prev.type !== "text" || cur.type !== "text") continue;
    prev.value = (prev.value ?? "") + (cur.value ?? "");
    prev.position = prev.position && cur.position ? { start: prev.position.start, end: cur.position.end } : undefined;
    kids.splice(i, 1);
  }
}

/** A node whose children are left as written: code, raw HTML, a definition, an autolink. */
const untouched = (node: MdNode): boolean => SKIP.has(node.type) || isAutolink(node);

function walk(node: MdNode, fn: TextTransform): void {
  if (node.type === "image" || node.type === "imageReference") {
    if (node.alt) node.alt = fn(node.alt).trim();
    return;
  }
  if (untouched(node) || !node.children) return;
  const kids = node.children;
  unwrapEmptied(kids, fn);
  mergeText(kids);
  for (const k of kids) {
    if (k.type === "text") k.value = sameEdges(k.value ?? "", fn(k.value ?? ""));
    else walk(k, fn);
  }
  node.children = kids.filter((k) => k.type !== "text" || k.value !== "");
}

/** The remark plugin: `remarkPlugins={[remarkGfm, [remarkTransformText, fn]]}`. Without a function it does nothing. */
export function remarkTransformText(fn?: TextTransform | null) {
  return (tree: unknown) => {
    if (fn) walk(tree as MdNode, fn);
  };
}
