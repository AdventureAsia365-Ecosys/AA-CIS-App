// frontend/lib/reviewKeys.ts — AA-1303: the J / K rule and the neighbour rule of the review screens. The Review Queue
// workspace moves between the findings of one tour with them (app/admin/review/useFindingNav.ts); Compliance and Supply
// copy move between records (app/admin/_components/ReviewPanel.tsx). Pure, tested in lib/reviewKeys.test.mjs.

type KeyTarget = { tagName?: string; isContentEditable?: boolean } | null;

/** A key typed into a text field (or an editable element) belongs to that field. */
export function inTextField(target: KeyTarget): boolean {
  if (!target) return false;
  return !!target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName ?? "");
}

const NAV_KEYS: Record<string, 1 | -1> = { j: 1, k: -1 };

/** J (next) or K (previous) pressed on the page itself, else null. */
export function navKey(e: Pick<KeyboardEvent, "key" | "altKey" | "ctrlKey" | "metaKey" | "defaultPrevented">,
  target: KeyTarget): 1 | -1 | null {
  if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || inTextField(target)) return null;
  return NAV_KEYS[e.key.toLowerCase()] ?? null;
}

export interface Neighbours { index: number; prev: string | null; next: string | null }

/** The records before and after `currentId` in the order of the list; the ends do not wrap. A record that is not in the
 *  list has no previous one, and the first of the list is its next. */
export function neighbours(ids: readonly string[], currentId: string): Neighbours {
  const index = ids.indexOf(currentId);
  return { index, prev: index > 0 ? ids[index - 1] : null, next: ids[index + 1] ?? null };
}
