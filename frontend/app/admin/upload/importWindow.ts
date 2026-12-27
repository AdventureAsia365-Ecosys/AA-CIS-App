// app/admin/upload/importWindow.ts — the time window of Recent imports (the `uploaded` URL key).

export type ImportWindow = "" | "today" | "week";

const DAY_MS = 86_400_000;
const DAYS: Record<string, number | undefined> = { today: 1, week: 7 };

/** Is the import inside the window? An unknown window (an old link) shows everything; an import without a date only that. */
export function inWindow(at: string | null, when: ImportWindow, now: number): boolean {
  const days = DAYS[when];
  if (!days) return true;
  return at !== null && now - new Date(at).getTime() <= days * DAY_MS;
}
