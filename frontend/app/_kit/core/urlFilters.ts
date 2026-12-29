// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/urlFilters.ts
// AA-1243 — the query a list shows while its URL is on the way (FilterBar.tsx useUrlFilters). router.replace moves the
// URL a moment after the click. Read from the URL alone, a second quick click compared itself with the old value (the
// SegmentedControl dropped a click back to it) and wrote on top of the old query (two quick changes of different keys
// lost the first one). So the last query written is kept until the URL has caught up, and every reader takes it from
// here: the filter bar and the page's list call useUrlFilters on their own, so it is shared, not one hook's state.
//
// Rules (plain functions, no React):
//   - while the URL still holds the query the first pending write started from, or one of the earlier pending writes,
//     the last written query shows;
//   - any other query or another path in the URL is someone else's navigation (a link, back / forward): the URL wins;
//   - back / forward drops the pending query at once, also when it lands on the query the write started from.

/** Queries written to the URL and not yet all in it. */
export interface PendingQuery {
  path: string;
  /** The URL's query when the first of them was written. */
  from: string;
  /** The written queries, oldest first; the last one is what the person chose. */
  sent: readonly string[];
}

export type FilterChanges = Record<string, string | null>;

/** `query` with the changes: an empty value removes its key, and any change drops `page` unless it sets it. */
export function changedQuery(query: string, changes: FilterChanges): string {
  const next = new URLSearchParams(query);
  for (const [k, v] of Object.entries(changes)) {
    if (v) next.set(k, v);
    else next.delete(k);
  }
  if (!("page" in changes)) next.delete("page");
  return next.toString();
}

/** The pending queries once the URL reads `path` and `url`; null when nothing is on the way any more. */
export function stillPending(p: PendingQuery | null, path: string, url: string): PendingQuery | null {
  if (!p || p.path !== path || p.sent[p.sent.length - 1] === url) return null;
  return p.from === url || p.sent.includes(url) ? p : null;
}

/** The query to show: the last one written while it is on the way, else the URL's. */
export function shownQuery(p: PendingQuery | null, path: string, url: string): string {
  return stillPending(p, path, url)?.sent.at(-1) ?? url;
}

/** The pending queries after writing `query`. */
export function withWrite(p: PendingQuery | null, path: string, url: string, query: string): PendingQuery | null {
  const now = stillPending(p, path, url);
  return stillPending({ path, from: now?.from ?? url, sent: [...(now?.sent ?? []), query] }, path, url);
}

/** The one pending query of the page (the browser has one URL). It is only written from an event, never on the server.
 *  `events` is the window (a test passes its own). */
export function pendingQueryStore(events: () => Pick<Window, "addEventListener" | "removeEventListener">) {
  let pending: PendingQuery | null = null;
  const readers = new Set<() => void>();
  const put = (next: PendingQuery | null) => {
    if (next === pending) return;
    pending = next;
    readers.forEach((r) => r());
  };
  const drop = () => put(null);
  return {
    get: () => pending,
    put,
    subscribe(reader: () => void) {
      if (readers.size === 0) events().addEventListener("popstate", drop);
      readers.add(reader);
      return () => {
        readers.delete(reader);
        if (readers.size > 0) return;
        // The last list has left the page: a write that never reached the URL must not come back with the next one.
        events().removeEventListener("popstate", drop);
        pending = null;
      };
    },
  };
}
