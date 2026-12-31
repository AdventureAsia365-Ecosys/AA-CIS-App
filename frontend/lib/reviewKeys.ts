// frontend/lib/reviewKeys.ts — AA-1303: the neighbour rule of the review screens Compliance and Supply copy, whose J / K
// move between records (app/admin/_components/ReviewPanel.tsx). The keys themselves are kit shortcuts (AA-1294,
// app/_kit/core/shortcuts.ts). Pure, tested in lib/reviewKeys.test.mjs.

export interface Neighbours { index: number; prev: string | null; next: string | null }

/** The records before and after `currentId` in the order of the list; the ends do not wrap. A record that is not in the
 *  list has no previous one, and the first of the list is its next. */
export function neighbours(ids: readonly string[], currentId: string): Neighbours {
  const index = ids.indexOf(currentId);
  return { index, prev: index > 0 ? ids[index - 1] : null, next: ids[index + 1] ?? null };
}
