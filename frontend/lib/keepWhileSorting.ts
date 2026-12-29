// lib/keepWhileSorting.ts — AA-1243: React Query's `placeholderData` for a list the server sorts. A sort or a page change
// is a new query, so without it the table shows its loader, the header leaves the page and the keyboard focus is lost.
// The rows stay on screen only while the other parameters are the same: another tenant or filter never shows the last
// one's rows under its own name. The query key ends with the request's query string (or path).

const VIEW_KEYS = ["sort", "dir", "sort_dir", "limit", "offset"];

function filtersOf(request: unknown): string {
  const text = String(request);
  const params = new URLSearchParams(text.startsWith("/") ? text.split("?")[1] : text);
  VIEW_KEYS.forEach((k) => params.delete(k));
  params.sort();
  return params.toString();
}

/** `placeholderData: keepWhileSorting(request)`, where `request` is also the last part of the query key. */
export function keepWhileSorting(request: string) {
  return <T>(prev: T | undefined, prevQuery: { queryKey: readonly unknown[] } | undefined): T | undefined =>
    prevQuery && filtersOf(prevQuery.queryKey.at(-1)) === filtersOf(request) ? prev : undefined;
}
