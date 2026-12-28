// lib/placeCardsView.ts — AA-1156 (S286 live check F1): the AA Catalogue › Place cards list view (status filter,
// place search, page) as a query string, both ways. The page reads it through useLinkFilters (useSearchParams), so
// a link with ?status=auto_checked opens the list filtered after a client-side click, not only on a direct load.
// AA-1314: `view` names one of two views, This week (the weekly sample, a counted queue) and All cards; and the rules
// of a verdict: which cards are left, which a bulk action sends and what one PATCH carries. Pure, so node --test
// checks it (lib/placeCardsView.test.mjs).

/** The view a URL names; "" = none, the page opens the reader's default. */
export type CardsViewName = "week" | "all";
export interface PlaceCardsView { view: CardsViewName | ""; status: string; q: string; page: number }

function viewName(p: URLSearchParams): CardsViewName | "" {
  const v = p.get("view");
  if (v === "week" || v === "all") return v;
  // A link from before the views existed filters the list: it opens All cards.
  return p.get("status") || p.get("q") || p.get("page") ? "all" : "";
}

/** The view a query string asks for (`?view=&status=&q=&page=`, page 1-based in the URL, 0-based here). */
export function placeCardsViewFromSearch(search: string): PlaceCardsView {
  const p = new URLSearchParams(search);
  return { view: viewName(p), status: p.get("status") ?? "", q: p.get("q") ?? "", page: Math.max(0, (Number(p.get("page")) || 1) - 1) };
}

/** The query string of a view, without "?" (empty for the default view). */
export function placeCardsSearch(v: PlaceCardsView): string {
  const p = new URLSearchParams();
  if (v.view) p.set("view", v.view);
  if (v.status) p.set("status", v.status);
  if (v.q) p.set("q", v.q);
  if (v.page) p.set("page", String(v.page + 1));
  return p.toString();
}

/** What the page shows: This week only for a reader who gives verdicts (the API refuses the sample to others). */
export function shownView(named: CardsViewName | "", givesVerdicts: boolean): CardsViewName {
  return givesVerdicts ? named || "week" : "all";
}

// ── verdicts ────────────────────────────────────────────────────────────────────────────────────────────────────────

export type Verdict = "verified" | "rejected";
/** Why a sampled card is rejected: the card names the wrong place, or one of its facts is wrong. */
export type ErrorKind = "identity" | "fact";

export interface JudgedCard {
  card_id: string;
  /** null: the sampled card is gone (merged into another). */
  status: string | null;
  sampled_verdict?: { status: string } | null;
}

/** The sample a verdict is recorded on. Only a holder of quality.write labels the sample; the content role keeps the
 *  plain verdict (docs/context/content-role-charter.md), so for her there is none. */
export type SampleRef = string | null;

/** The verdict a card already has: the sample's own for a sampled verdict, else the card's status. */
const verdictOf = (c: JudgedCard, sample: SampleRef) => (sample ? c.sampled_verdict?.status ?? null : c.status);

/** Whether a card of the weekly sample still waits for this reader. */
export function isLeft(c: JudgedCard, sample: SampleRef): boolean {
  if (c.status === null) return false;
  return sample ? !c.sampled_verdict : c.status === "auto_checked";
}

/** The weekly sample split into what is left, what is checked and how many cards are gone. */
export function splitSample<C extends JudgedCard>(cards: readonly C[], sample: SampleRef): { left: C[]; checked: C[]; gone: number } {
  const there = cards.filter((c) => c.status !== null);
  return { left: there.filter((c) => isLeft(c, sample)), checked: there.filter((c) => !isLeft(c, sample)),
    gone: cards.length - there.length };
}

/** The selected cards a verdict is sent for: not those that already have it. */
export function verdictTargets<C extends JudgedCard>(cards: readonly C[], verdict: Verdict, sample: SampleRef): C[] {
  return cards.filter((c) => c.status !== null && verdictOf(c, sample) !== verdict);
}

/** A reject on the sample must say what is wrong. */
export const needsErrorKind = (verdict: Verdict, sample: SampleRef): boolean => verdict === "rejected" && sample !== null;

/** The body of PATCH /place-cards/{id}. */
export function verdictBody(verdict: Verdict, sample: SampleRef, kind: ErrorKind | null) {
  return {
    status: verdict,
    ...(sample ? { sample_id: sample } : {}),
    ...(needsErrorKind(verdict, sample) && kind ? { error_kind: kind } : {}),
  };
}
