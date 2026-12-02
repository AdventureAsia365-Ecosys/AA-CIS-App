// lib/issueIds.ts — keep internal references out of text a page shows (AA-994; AA-1220 widens the set).
//
// Our own copy never carries one (guards: tests/unit/test_aa994_no_issue_ids_in_ui.py and the kit copy check
// `check-kit-copy.mjs --copy-text`). Text the page shows from elsewhere does: the API reference (/admin/api-docs)
// renders the OpenAPI document, the Docs reader and the AI gateway Guide render the repo's Markdown, and the Reports
// drawer renders the report registry. Those keep their references as engineering notes; stripInternalRefs() takes
// them out at display time, so the reader sees the sentence without the reference.
//
// An internal reference is one of:
//   - an issue ID: "AA-123", "AA-646/650", with its slice words ("AA-665 C3", "AA-916 WM-06", "AA-1025 H1a")
//   - a work-session code: "S278", "S241" (S + three digits)
//   - a Jira key of the business tracker: "PR-20", "KAN-20", "CON-5"
// Repo names ("AA-Partner", "AA-CIS-App") and words ("AA-authored") are kept: an ID always has digits.

/** One reference, without its slice words. The look-behind keeps "MS300" or "XAA-1" intact. */
const ID = String.raw`(?<![A-Za-z0-9-])(?:AA-[0-9]+(?:\/[0-9]+)?|S[0-9]{3}|(?:PR|KAN|CON)-[0-9]+)(?![0-9])`;
/** A slice word after an issue ID always holds a digit ("C3", "H1a", "WM-06", "S4"), so a real word never matches; a
 *  session code is a reference of its own, never a slice. At most three slice words: a bounded run keeps every pattern
 *  linear on a long run of references (no polynomial backtracking, CodeQL js/polynomial-redos). */
const SLICE = String.raw`(?!S[0-9]{3}(?![0-9]))[A-Z][A-Z.-]*[0-9][A-Za-z0-9]{0,2}(?![A-Za-z0-9])`;
const REF = String.raw`${ID}(?:[ \t]+${SLICE}){0,3}`;

/** Cheap test before the regexes run. */
const ANY = new RegExp(ID);
// "AA-123 — ", "AA-123 C3 — ", "S278: ", "AA-646/650 (B) — " at the start of a text or a line.
const LEAD = new RegExp(String.raw`(^|\n)[ \t]*${REF}(?:[ \t]+\([^()\n]*\))?[ \t]*(?:—|–|:)[ \t]*`, "g");
// "(AA-123)", "(AA-123, S278)", "(AA-123 C2 / AA-456)": a parenthesis that holds only references. One reference, then
// (separator, reference) pairs: the separator is required between two references, so the pattern cannot split a run
// of references in more than one way (no exponential backtracking, CodeQL js/redos).
const PAREN = new RegExp(String.raw`[ \t]*\([ \t]*${REF}(?:[ \t]*(?:[,/;]|and)[ \t]*${REF})*[ \t]*\)`, "g");
// "AA-123, " or "S278; " at the head of a list.
const HEAD = new RegExp(String.raw`${REF}[ \t]*[,;][ \t]*`, "g");
// ", AA-123" or "; AA-123 C2" at the end of a parenthesis or a clause.
const TAIL = new RegExp(String.raw`[ \t]*[,;/][ \t]*${REF}(?=[)\].,;:\n|]|$)`, "g");
// Anything left: the bare reference.
const BARE = new RegExp(REF, "g");

/** The text without its internal references; whitespace at the start of a line is kept (Markdown indentation). */
function stripProse(text: string): string {
  if (!text || !ANY.test(text)) return text;
  return text
    .replace(LEAD, "$1")
    .replace(PAREN, "")
    .replace(HEAD, "")
    .replace(TAIL, "")
    .replace(BARE, "")
    .replace(/\([ \t]*[,/;][ \t]*/g, "(")
    .replace(/[ \t]*[,/;][ \t]*\)/g, ")")
    .replace(/\([ \t]*\)/g, "")
    .replace(/(\S)[ \t]{2,}/g, "$1 ")
    .replace(/[ \t]+([,.;:)])/g, "$1");
}

/** A short text (a title, a sentence, a field of a registry row) without internal references, trimmed. */
export function stripInternalRefs(text: string): string {
  if (!text || !ANY.test(text)) return text;
  return stripProse(text).trim();
}

/** AA-994 name kept for its callers: the same as stripInternalRefs(). */
export const stripIssueIds = stripInternalRefs;

/** A Markdown page without internal references. Line by line, so the structure stays (indentation, list markers,
 *  tables, and the line numbers a reader maps to heading anchors); a fenced block and an inline code span are left
 *  as written (they quote code or a file name). */
export function stripInternalRefsMarkdown(markdown: string): string {
  if (!markdown || !ANY.test(markdown)) return markdown;
  let fence: string | null = null;
  return markdown.split("\n").map((line) => {
    const f = /^\s*(```+|~~~+)/.exec(line);
    if (f) {
      if (fence === null) fence = f[1][0];
      else if (f[1][0] === fence) fence = null;
      return line;
    }
    if (fence !== null || !ANY.test(line)) return line;
    // odd parts are inline code spans: kept as written
    return line.split(/(`[^`]*`)/).map((part, i) => (i % 2 ? part : stripProse(part))).join("").replace(/[ \t]+$/, "");
  }).join("\n");
}

const TEXT_KEYS = new Set(["description", "summary", "title"]);

/** A copy of a JSON document with stripInternalRefs() applied to every description / summary / title string. */
export function stripIssueIdsDeep<T>(value: T): T {
  if (Array.isArray(value)) return value.map((v) => stripIssueIdsDeep(v)) as T;
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([k, v]) => [
      k,
      TEXT_KEYS.has(k) && typeof v === "string" ? stripInternalRefs(v) : stripIssueIdsDeep(v),
    ])) as T;
  }
  return value;
}

/** An ad-hoc script's stage carries its issue or session in the code ("adhoc_aa1200", "adhoc_s298_aa1186"; the
 *  workspace rule for scripts that call a model). A page shows the stage family "adhoc"; the full code stays in a
 *  tooltip for the engineer who needs it (AA-1220). Any other stage is shown as it is. */
export function stageShown(stage: string): string {
  return /^adhoc[_-]/i.test(stage) && /(?:aa[-_]?[0-9]{3,4}|s[0-9]{3})(?![0-9])/i.test(stage) ? "adhoc" : stage;
}
