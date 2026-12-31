// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/commandPalette.ts
// AA-1293 — the rules of the kit CommandPalette (CommandPalette.tsx), without React: which actions and pages match, how a
// source is asked and what its answer means, which answers belong to the words typed now, and the order of the rows.

import type { ReactNode } from "react";

export interface PaletteRow {
  key: string;
  label: string;
  sub?: string | null;
  icon?: ReactNode;
  /** Where it goes: the app's `onNavigate` opens it. */
  href?: string;
  /** Another app of the same host (a full page load), for the app's `onNavigate`. */
  external?: boolean;
  /** More words that find a page row ("jobs", its name in the other language). */
  keywords?: readonly string[];
  /** Instead of `href`: what the row does. The palette closes first. */
  run?: () => void;
  /** A source whose one request answers several kinds names each row's heading here (default: the source's title). */
  group?: string;
}

export type PaletteAnswer = { rows: readonly PaletteRow[]; /** A line above the rows. */ notice?: string } | {
  /** The search refused the words, and why, in the page's language. */
  refusal: string;
};

/** Something the palette searches. The app builds the rows and leaves out what the person may not open. */
export interface PaletteSource {
  id: string;
  title: string;
  /** `signal` stops when the words change. A thrown error becomes one line under the source's title. */
  search: (term: string, signal: AbortSignal) => Promise<PaletteAnswer>;
}

export interface PaletteAction {
  id: string;
  label: string;
  keywords?: readonly string[];
  icon?: ReactNode;
  /** `run`, or `href` for an action that is a page. */
  run?: () => void;
  href?: string;
  external?: boolean;
  /** The keys that do the same, only shown (the page registers them with useShortcuts). */
  shortcut?: string;
}

/** How a source stands: its answer, or "failed". A source without an entry has not answered yet. */
export type SourceState = PaletteAnswer | "failed";

/** The answers so far, and the words they answer. */
export interface PaletteAnswers { term: string; by: Readonly<Record<string, SourceState>> }

export const NO_ANSWERS: PaletteAnswers = { term: "", by: {} };

/** The answers with one more; one to newer words drops those to the older words. */
export function withAnswer(prev: PaletteAnswers, term: string, sourceId: string, state: SourceState): PaletteAnswers {
  return { term, by: { ...(prev.term === term ? prev.by : {}), [sourceId]: state } };
}

/** Ask one source; null = the words changed while it was looking, so nobody wants the answer. */
export async function askSource(source: PaletteSource, term: string, signal: AbortSignal): Promise<SourceState | null> {
  let state: SourceState;
  try {
    state = await source.search(term, signal);
  } catch {
    state = "failed";
  }
  return signal.aborted ? null : state;
}

/** Are the words long enough for the sources? An empty box never searches. */
export function searches(term: string, minChars: number): boolean {
  return term.length >= Math.max(1, minChars);
}

/** Without case and accents, so "da lat" finds "Đà Lạt". */
export function foldText(text: string): string {
  return text.replace(/[\u0111\u0110]/g, "d").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

/** Every word typed is in the label or the keywords. */
export function matchesTerm(item: { label: string; keywords?: readonly string[] }, term: string): boolean {
  const text = foldText([item.label, ...(item.keywords ?? [])].join(" "));
  return foldText(term).split(/\s+/).every((word) => text.includes(word));
}

/** One line of the palette: a row with the action it stands for, if any. `key` is unique over all groups. */
export interface PaletteItem { key: string; row: PaletteRow; action?: PaletteAction }
export interface PaletteGroup { id: string; title: string; items: PaletteItem[] }

/** The actions that match, the last one registered under an id. */
export function actionGroup(actions: readonly PaletteAction[], term: string, title: string): PaletteGroup {
  const byId = new Map(actions.map((a) => [a.id, a]));
  const items = [...byId.values()].filter((a) => matchesTerm(a, term)).map((action) => ({
    key: `action/${action.id}`,
    row: { key: action.id, label: action.label, icon: action.icon, href: action.href, external: action.external },
    action,
  }));
  return { id: "actions", title, items };
}

export function pageGroup(pages: readonly PaletteRow[], term: string, title: string): PaletteGroup {
  return { id: "pages", title, items: pages.filter((p) => matchesTerm(p, term)).map((row) => ({ key: `page/${row.key}`, row })) };
}

/** The rows of one source, under its title or under the headings its rows name, in the order of the answer. */
function sourceGroups(source: PaletteSource, state: SourceState | undefined): PaletteGroup[] {
  if (state === undefined || state === "failed" || "refusal" in state) return [];
  const groups = new Map<string, PaletteItem[]>();
  for (const row of state.rows) {
    const title = row.group ?? source.title;
    groups.set(title, [...(groups.get(title) ?? []), { key: `${source.id}/${title}/${row.key}`, row }]);
  }
  return [...groups].map(([title, items]) => ({ id: `${source.id}/${title}`, title, items }));
}

/** Everything the palette lists for these words: actions, pages, then the sources in the app's order. */
export function paletteGroups({ term, actions, pages, sources, answers, words }: {
  term: string;
  actions: readonly PaletteAction[];
  pages: readonly PaletteRow[];
  sources: readonly PaletteSource[];
  answers: PaletteAnswers;
  words: { actions: string; pages: string };
}): PaletteGroup[] {
  const by = answers.term === term ? answers.by : {};   // never a row that answers other words
  return [
    actionGroup(actions, term, words.actions),
    pageGroup(pages, term, words.pages),
    ...sources.flatMap((s) => sourceGroups(s, by[s.id])),
  ].filter((g) => g.items.length > 0);
}

export function flattenGroups(groups: readonly PaletteGroup[]): PaletteItem[] {
  return groups.flatMap((g) => g.items);
}

/** The place of the marked row, found by its key: rows that arrive later above it do not move the mark. The first row
 *  when nothing is marked, or the marked one is gone; -1 without rows. */
export function activeIndex(items: readonly PaletteItem[], activeKey: string | null): number {
  if (items.length === 0) return -1;
  return Math.max(0, items.findIndex((i) => i.key === activeKey));
}

export interface PaletteNote { key: string; kind: "refusal" | "failed" | "notice"; source: string; text?: string }

/** The lines above the rows: what a source refused, which one failed, and what an answer adds. */
export function paletteNotes(sources: readonly PaletteSource[], answers: PaletteAnswers, term: string): PaletteNote[] {
  if (answers.term !== term) return [];
  return sources.flatMap((s): PaletteNote[] => {
    const state = answers.by[s.id];
    if (state === undefined) return [];
    if (state === "failed") return [{ key: s.id, kind: "failed", source: s.title }];
    if ("refusal" in state) return [{ key: s.id, kind: "refusal", source: s.title, text: state.refusal }];
    return state.notice ? [{ key: s.id, kind: "notice", source: s.title, text: state.notice }] : [];
  });
}

export type PaletteStatus = "short" | "searching" | "none" | "results";

/** What the palette says about its list; null = nothing (an empty box, or a note says it already). */
export function paletteStatus({ term, minChars, sources, answers, count }: {
  term: string; minChars: number; sources: readonly PaletteSource[]; answers: PaletteAnswers; count: number;
}): PaletteStatus | null {
  if (!term) return null;
  if (sources.length > 0) {
    if (!searches(term, minChars)) return "short";
    if (answers.term !== term || sources.some((s) => !(s.id in answers.by))) return "searching";
  }
  if (count > 0) return "results";
  return paletteNotes(sources, answers, term).some((n) => n.kind !== "notice") ? null : "none";
}
