// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/tabsUrl.ts
// Tabs v2 (S300 UI audit P2-04): the pure rules behind `<Tabs urlParam="tab">`, so the open tab survives a reload, a
// Back and a shared link. No React, no window: Tabs.tsx reads and writes the location, these only compute.
//
//   tabFromSearch("?tab=merges&x=1", "tab", ["coverage", "merges"])  → "merges"
//   tabFromSearch("?tab=nope", "tab", ["coverage", "merges"])         → null (an unknown key is ignored)
//   searchWithTab("?x=1", "tab", "merges")                             → "?x=1&tab=merges"
//   searchWithTab("?x=1&tab=merges", "tab", null)                      → "?x=1" (null removes the param)

/** The tab a query string asks for: the value of `param` when it is one of `keys`, else null. */
export function tabFromSearch(search: string, param: string, keys: readonly string[]): string | null {
  if (!param) return null;
  const value = new URLSearchParams(search).get(param);
  return value !== null && keys.includes(value) ? value : null;
}

/** The query string with `param` set to `key` (removed when `key` is null), other params kept in order. "" when
 *  nothing is left, else it starts with "?". */
export function searchWithTab(search: string, param: string, key: string | null): string {
  const qs = new URLSearchParams(search);
  if (key === null) qs.delete(param);
  else qs.set(param, key);
  const out = qs.toString();
  return out ? `?${out}` : "";
}

/** The visible tabs and the overflow ("More") of a strip that shows `overflowAfter` tabs. With no limit, or a limit
 *  that leaves at most one tab behind, every tab stays visible (a "More" holding one tab saves nothing). */
export function splitOverflow<T>(tabs: readonly T[], overflowAfter?: number): { visible: T[]; more: T[] } {
  const n = overflowAfter === undefined ? tabs.length : Math.max(1, Math.floor(overflowAfter));
  if (tabs.length - n < 2) return { visible: [...tabs], more: [] };
  return { visible: tabs.slice(0, n), more: tabs.slice(n) };
}
