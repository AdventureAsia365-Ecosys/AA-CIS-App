// frontend/lib/reviewDays.ts — AA-1375 / AA-1376 / AA-1377: the Review Queue's per-day editor, the pure parts.
// The API (GET /admin/review-queue/{id}/findings, services/quality/review_days.py) cuts the itinerary into pieces that
// concatenate back to the exact text: preamble + for each day heading + lead + body + trail. A day's body is edited
// here, and so is the preamble (key PREAMBLE): the text before the first heading, which is the whole itinerary when no
// canonical heading can be read or the itinerary is empty, so such a tour can still be fixed by hand. joinDays puts
// edited pieces back the way the API's join_days does, so an unedited tour is the same string. A day's title (the
// heading after its locked "Day N — " prefix, heading_prefix) is editable too (titles), never its day number.
// Finding spans are character offsets in Python code points: highlight() slices by code points (Array.from), never
// by UTF-16 units, so an emoji or another astral character before a span does not shift it.

export type Severity = "block" | "confirm" | "warning";

export type ReviewDay = {
  index: number;
  day: number;
  last_day: number;
  title: string;
  heading: string;
  /** The locked start of the heading ("Day 4-5 — "); the rest of the heading is the editable title. */
  heading_prefix: string;
  lead: string;
  body: string;
  trail: string;
  findings: number;
  /** Fact lines ("Meals: B, L", "Overnight: …") copied verbatim from the source day: marked, never findings. */
  source_facts: Span[];
};

export type Span = { start: number; end: number };

/** The edit key of the preamble (day indexes start at 0). */
export const PREAMBLE = -1;

export type ReviewFinding = {
  day: number | null;
  day_index: number | null;
  field: string;
  item: number | null;
  start: number | null;
  end: number | null;
  code: string;
  severity: Severity;
  message: string;
  /** "heading": the span is inside the day's heading (a word in its title); null: inside the body or the field. */
  part?: "heading" | null;
  /** AA-1428: only on a source-check finding: the sentence beside what the supplier wrote, and the answer. */
  check?: SourceCheck;
};

/** AA-1428: a reviewer's answer about one sentence. `basis` (kept only) is optional: where the fact comes from. */
export type SentenceAnswer = {
  kind: "kept" | "unsupported"; basis: "in_source" | "background" | null; by: string | null; by_name: string | null;
  at: string | null;
};

/** A part of the source: a field, or one day of the itinerary. */
export type SourcePlace = { field: string; day: number | null };

/** A passage of the source; `whole`: no close sentence was found, so this is the whole day or field. `at` is its place
 * in `source_fields` (code points). */
export type SourcePassage = SourcePlace & {
  text: string; whole: boolean; at: { index: number; start: number; end: number } | null;
};

export type CutProblem = "policy" | "fact_line" | "title" | "only_sentence" | "day_prose" | "highlights_min" | "seo_meta";

export type SourceCheck = {
  /** The whole sentence around the checked words. */
  sentence: string;
  subject_key: string | null;
  /** Every checked piece of the sentence (the checker stops at "St."): an answer is sent for all of them. */
  subject_keys: string[];
  /** Why this sentence has no answer here: no stored check to answer, or elephant riding (its own finding). */
  blocked: "not_logged" | "policy" | null;
  /** The reasons, the strongest first. */
  codes: string[];
  answer: SentenceAnswer | null;
  /** It was kept before, but the sentence in front of it changed since. */
  asked_again: boolean;
  /** Numbers and names the source does not have (usually none). */
  missing: string[];
  /** The closest passage by our own word match, never the checker's reason; null: nothing close. */
  passage: SourcePassage | null;
  /** The fact stands in a day this sentence was not compared with. */
  elsewhere: SourcePassage | null;
  compared: SourcePlace[];
  /** Why the sentence cannot be removed (services/quality/sentence_cut.py); null or missing: it can. */
  cut_problem?: CutProblem | null;
};

/** One field or day of the source as the supplier wrote it. */
export type SourceField = SourcePlace & { last_day: number | null; text: string };

export type SourceDay = { day: number; last_day: number; text: string };

export type ReviewWorkspace = {
  review_id: string;
  tour_id: string;
  review_status: string;
  version: { id: string; version_num: number };
  draft: {
    id: string; version_num: number; base_version_num: number; reason: string | null; edited_at: string | null;
    checks_passed: boolean | null;
  } | null;
  draft_conflict: { version_num: number; base_version_num: number } | null;
  text_from: "draft" | "version";
  text_sha: string;
  fields: Record<string, unknown>;
  /** AA-1428: the hash of each stored field, sent back with a save of that field. */
  field_shas?: Record<string, string>;
  preamble: string;
  days: ReviewDay[];
  findings: ReviewFinding[];
  /** AA-1428: the sentences a reviewer kept: listed, never counted as something to look at. */
  kept?: ReviewFinding[];
  counts: Record<Severity, number>;
  source_days: SourceDay[];
  /** AA-1428: the whole source, every field and line. */
  source_fields?: SourceField[];
  notes: string[];
  human_attest_publish: boolean;
  two_person_publish: boolean;
  /** AA-1407: the publish gate's answer for this caller (null: Publish to Master would pass the gate); missing from
   *  an older API. */
  publish_refusal?: string | null;
  publish_refusal_message?: string | null;
};

/** The itinerary with `edits` ({day index: new body}, PREAMBLE: new preamble) and `titles` ({day index: new title})
 * put back (services/quality/review_days.join_days). An edited preamble keeps a blank line before the first heading. */
export function joinDays(preamble: string, days: ReviewDay[], edits: Record<number, string> = {},
  titles: Record<number, string> = {}): string {
  let out = PREAMBLE in edits ? editedPreamble(edits[PREAMBLE], days.length > 0) : preamble;
  for (const raw of days) {
    const d = raw.index in titles ? { ...raw, heading: editedHeading(raw, titles[raw.index]) } : raw;
    out += d.index in edits ? editedDay(d, edits[d.index]) : d.heading + d.lead + d.body + d.trail;
  }
  return out;
}

/** The heading with a new title after its locked prefix, on one line (services/quality/review_days.edited_heading).
 * An empty title keeps the stored heading: a heading with no title would read the next line as its title. */
export function editedHeading(d: Pick<ReviewDay, "heading" | "heading_prefix">, title: string | undefined): string {
  const clean = (title ?? "").split(/\s+/).filter(Boolean).join(" ");
  if (!clean) return d.heading;
  const rest = d.heading.slice(d.heading_prefix.length);
  return d.heading_prefix + clean + rest.slice(rest.trimEnd().length);
}

/** The editable title of a day: its heading after the locked prefix, trimmed. */
export function headingTitle(d: Pick<ReviewDay, "heading" | "heading_prefix">): string {
  return d.heading.slice(d.heading_prefix.length).trim();
}

/** An edited preamble, trimmed, with a blank line before the first heading when there is one. */
function editedPreamble(value: string | undefined, hasDays: boolean): string {
  const next = (value ?? "").trim();
  return next && hasDays ? `${next}\n\n` : next;
}

/** One day with an edited body (trimmed); a day whose stored body was empty gets it on the line under the heading. */
function editedDay(d: ReviewDay, value: string | undefined): string {
  const next = (value ?? "").trim();
  if (d.body || !next) return d.heading + d.lead + next + d.trail;
  return d.heading + "\n" + next + (d.lead.includes("\n") ? d.lead : d.lead ? "\n\n" : "");
}

/** The findings of one day's body, most severe first, then in text order. */
export function dayFindings(findings: ReviewFinding[], index: number): ReviewFinding[] {
  return bySeverity(findings.filter((f) => f.field === "aa_itineraries" && f.day_index === index && f.part !== "heading"));
}

/** The findings inside one day's heading (spans inside `heading`), most severe first. */
export function headingFindings(findings: ReviewFinding[], index: number): ReviewFinding[] {
  return bySeverity(findings.filter((f) => f.field === "aa_itineraries" && f.day_index === index && f.part === "heading"));
}

function bySeverity(findings: ReviewFinding[]): ReviewFinding[] {
  const rank: Record<Severity, number> = { block: 0, confirm: 1, warning: 2 };
  return [...findings].sort((a, b) => rank[a.severity] - rank[b.severity] || (a.start ?? -1) - (b.start ?? -1));
}

/** The days the editor shows: only those with a finding (or edited), unless showAll. */
export function visibleDays(days: ReviewDay[], showAll: boolean, edited: Set<number> = new Set()): ReviewDay[] {
  return showAll ? days : days.filter((d) => d.findings > 0 || edited.has(d.index));
}

/** The findings that are about the tour, not a place in its text (a missing source day, an empty itinerary). */
export function tourFindings(findings: ReviewFinding[]): ReviewFinding[] {
  return findings.filter((f) => f.field === "aa_itineraries" && f.day_index === null && f.start == null);
}

/** The findings inside the preamble (an itinerary finding with no day but a span), most severe first. */
export function preambleFindings(findings: ReviewFinding[]): ReviewFinding[] {
  const rank: Record<Severity, number> = { block: 0, confirm: 1, warning: 2 };
  return findings
    .filter((f) => f.field === "aa_itineraries" && f.day_index === null && f.start != null)
    .sort((a, b) => rank[a.severity] - rank[b.severity] || (a.start ?? -1) - (b.start ?? -1));
}

/** Is the preamble editor shown: no readable day (the whole itinerary is the preamble), text before the first
 * heading, or an edit of it already made. */
export function showPreamble(ws: Pick<ReviewWorkspace, "preamble" | "days">, edits: Record<number, string>): boolean {
  return ws.days.length === 0 || ws.preamble.trim() !== "" || PREAMBLE in edits;
}

/** A piece of text: plain, highlighted for a finding, and / or inside a fact line copied from the source. */
export type Piece = { text: string; finding: ReviewFinding | null; fact: boolean };

type Cut = { s: number; e: number };

/** The finding spans to mark, clipped to the text: overlapping spans keep the first (earliest, then longest). */
function shownSpans(findings: ReviewFinding[], clip: (s: number, e: number) => Cut): (Cut & { f: ReviewFinding })[] {
  const spans = findings
    .filter((f) => f.start != null && f.end != null && f.end > f.start)
    .map((f) => ({ ...clip(f.start as number, f.end as number), f }))
    .filter((x) => x.e > x.s)
    .sort((a, b) => a.s - b.s || b.e - a.e);
  const shown: (Cut & { f: ReviewFinding })[] = [];
  let at = 0;
  for (const sp of spans) {
    if (sp.s < at) continue;                       // overlaps a span already shown
    shown.push(sp);
    at = sp.e;
  }
  return shown;
}

/** `text` cut into pieces (code-point offsets). Findings: overlapping spans keep the first, most severe. Fact spans
 * are a background layer under the findings (a finding inside a fact line stays visible). */
export function highlight(text: string, findings: ReviewFinding[], facts: Span[] = []): Piece[] {
  const chars = Array.from(text);
  const n = chars.length;
  const clip = (s: number, e: number) => ({ s: Math.max(0, s), e: Math.min(n, e) });
  const shown = shownSpans(findings, clip);
  const factSpans = facts.map((x) => clip(x.start, x.end)).filter((x) => x.e > x.s);
  const cuts = [...new Set([0, n, ...shown.flatMap((x) => [x.s, x.e]), ...factSpans.flatMap((x) => [x.s, x.e])])]
    .sort((a, b) => a - b);
  const out: Piece[] = [];
  for (let i = 0; i + 1 < cuts.length; i++) {
    const [s, e] = [cuts[i], cuts[i + 1]];
    const finding = shown.find((x) => x.s <= s && e <= x.e)?.f ?? null;
    const fact = factSpans.some((x) => x.s <= s && e <= x.e);
    const last = out[out.length - 1];
    const piece = chars.slice(s, e).join("");
    if (last && last.finding === finding && last.fact === fact) last.text += piece;
    else out.push({ text: piece, finding, fact });
  }
  if (out.length === 0) out.push({ text: "", finding: null, fact: false });
  return out;
}

/** The source days that cover a written day block (a ranged "Day 4-5" shows source days 4 and 5). */
export function sourceFor(sources: SourceDay[], day: ReviewDay): SourceDay[] {
  return sources.filter((s) => s.last_day >= day.day && s.day <= day.last_day);
}

/** The codes the person must tick before Publish to Master, each once, in the API's order. */
export function confirmCodes(findings: ReviewFinding[]): string[] {
  return [...new Set(findings.filter((f) => f.severity === "confirm").map((f) => f.code))];
}

/** Can Publish to Master be pressed: the switch is on, an edited copy exists, nothing blocks, every code is ticked. */
export function canPublish(ws: Pick<ReviewWorkspace, "human_attest_publish" | "draft" | "findings">,
  ticked: Set<string>, dirty: boolean): boolean {
  if (!ws.human_attest_publish || !ws.draft || dirty) return false;
  if (ws.findings.some((f) => f.severity === "block")) return false;
  return confirmCodes(ws.findings).every((c) => ticked.has(c));
}

/** The `fields` body of a draft save: the edited plain fields and the itinerary rebuilt from its days (bodies and
 * titles). */
export function draftFields(ws: Pick<ReviewWorkspace, "preamble" | "days">, edits: Record<number, string>,
  plain: Record<string, unknown>, titles: Record<number, string> = {}): Record<string, unknown> {
  const out: Record<string, unknown> = { ...plain };
  if (Object.keys(edits).length || Object.keys(titles).length) {
    out.aa_itineraries = joinDays(ws.preamble, ws.days, edits, titles);
  }
  return out;
}
