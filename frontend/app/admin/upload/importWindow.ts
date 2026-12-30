// app/admin/upload/importWindow.ts — the time window of Recent imports (the `uploaded` URL key).

const DAY_MS = 86_400_000;
const DAYS: Record<string, number | undefined> = { today: 1, week: 7 };

/** The earliest import time of the window, as the API takes it. An unknown window (an old link) shows everything: null. */
export function sinceOf(when: string, now: number): string | null {
  const days = DAYS[when];
  return days ? new Date(now - days * DAY_MS).toISOString() : null;
}
