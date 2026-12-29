// lib/opsStatusTabs.ts — AA-1300: the three tabs of the Ecosystem status page (Now, Trends, Reference), pure and
// unit-tested (aa1300Tabs.test.mjs): which tab a link opens, what each tab asks the API, and the URL after a tab
// click, a view change, a reset or a saved view. `tab` is where the person is, not part of the view: "Reset view"
// keeps it and a saved view does not hold it (the API refuses keys it does not know).

import { parseView, savedViewQuery, statusQuery, type AttentionItem, type View } from "./opsStatus.ts";

export const STATUS_TABS = ["now", "trends", "reference"] as const;
export type StatusTab = (typeof STATUS_TABS)[number];
type Getter = (key: string) => string;

/** The view keys only one tab reads. A link from before the tabs (or a saved view) that holds one opens that tab. */
const TAB_KEYS: readonly (readonly [StatusTab, readonly string[]])[] = [
  ["trends", ["compare", "hide", "ann", "chg"]], ["reference", ["svc", "ev"]],
];

const isTab = (v: string | null): v is StatusTab => (STATUS_TABS as readonly string[]).includes(v ?? "");
const getterOf = (search: string): Getter => {
  const p = new URLSearchParams(search);
  return (k) => p.get(k) ?? "";
};

/** The open tab: `tab` when it names one, else the tab of the first view key only one tab reads, else Now. */
export function tabOf(get: Getter): StatusTab {
  const named = get("tab");
  if (isTab(named)) return named;
  return TAB_KEYS.find(([, keys]) => keys.some((k) => get(k)))?.[0] ?? "now";
}

/** The query after a tab click: always names the tab. */
export function tabQuery(search: string, tab: StatusTab): string {
  const next = new URLSearchParams(search);
  next.set("tab", tab);
  return next.toString();
}

/** A written query that must not move the person: when the tab was read from a view key (a default value removes its
 *  key from the URL), or the change would move it, the query names the tab they are on. */
export function stayOnTab(before: string, after: string): string {
  if (isTab(new URLSearchParams(after).get("tab"))) return after;
  const tab = tabOf(getterOf(before));
  return tab === "now" && tabOf(getterOf(after)) === "now" ? after : tabQuery(after, tab);
}

/** The query of an opened saved view: the tab of the view's own keys, not the one the person was on. */
export function openedViewQuery(search: string, query: Record<string, string>): string {
  const next = new URLSearchParams(savedViewQuery(search, query));
  next.delete("tab");
  return next.toString();
}

/** What a tab asks the API. Only Trends draws the previous period, so only Trends asks for it (`compare` may still be
 *  in the URL of another tab); `part` comes last. */
export function tabStatusQuery(tab: StatusTab, v: Pick<View, "range" | "from" | "to" | "compare">): string {
  return `${statusQuery({ ...v, compare: tab === "trends" && v.compare })}&part=${tab}`;
}

/** What the page asks first when it opens without any key; Today reads the same answer (one request for both). */
export const STATUS_DEFAULT_QUERY = tabStatusQuery("now", parseView(() => ""));

/** Is `prev` the query of the same tab? Only then may its answer stay on screen while the next one loads: another
 *  tab's answer lacks the sections of this one. */
export function samePart(prev: unknown, query: string): boolean {
  return typeof prev === "string"
    && new URLSearchParams(prev).get("part") === new URLSearchParams(query).get("part");
}

/** The whole-build query to ask instead when an API older than this page refuses the part (422 on `part`), or null: a
 *  range the server refuses (code bad_range) is an answer, not an old API. */
export function wholeQueryAfter(e: { status?: number; code?: string | null } | null | undefined, query: string):
  string | null {
  if (e?.status !== 422 || e.code === "bad_range") return null;
  const q = new URLSearchParams(query);
  q.delete("part");
  return q.toString();
}

/** The attention rows to list before "Show all": `limit` of them (cis.ops.status_now_items), open ones before the ones
 *  set aside, in the order of the list. Without a limit in the answer (an older API) every row. */
export function firstRows(rows: readonly AttentionItem[], limit: number | null | undefined): AttentionItem[] {
  if (limit == null || rows.length <= limit) return [...rows];
  const first = new Set([...rows.filter((r) => r.status === "open"), ...rows.filter((r) => r.status !== "open")]
    .slice(0, limit).map((r) => r.id));
  return rows.filter((r) => first.has(r.id));
}
