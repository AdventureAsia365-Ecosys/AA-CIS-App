// frontend/lib/draftChanged.ts — AA-1238: does an editor's draft differ from what was opened or last saved? For
// useUnsavedClose. Text is compared without the spaces around it, and a list in a draft is a set of picks (roles,
// capabilities, countries), so a pick taken off and put back is no change.

function plain(v: unknown): unknown {
  if (typeof v === "string") return v.trim();
  if (Array.isArray(v)) return v.map((x) => JSON.stringify(plain(x))).sort();
  if (v && typeof v === "object") {
    return Object.entries(v).filter(([, x]) => x !== undefined).sort(([a], [b]) => (a < b ? -1 : 1))
      .map(([k, x]) => [k, plain(x)]);
  }
  return v;
}

export function draftChanged<T>(now: T, start: T): boolean {
  return JSON.stringify(plain(now)) !== JSON.stringify(plain(start));
}
