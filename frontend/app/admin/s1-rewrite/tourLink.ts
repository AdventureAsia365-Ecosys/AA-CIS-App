// app/admin/s1-rewrite/tourLink.ts — AA-1307: the deep link /admin/s1-rewrite?tour_id=<id> (the tour detail panel, the
// ready list): the tour it names, when the list holds it. The page selects that tour; it never starts a run.

export function linkedTour<T extends { tour_id: string }>(search: string, tours: T[]): T | null {
  const id = new URLSearchParams(search).get("tour_id");
  return tours.find((x) => x.tour_id === id) ?? null;
}

/** "Rewrite" in the ready list. True when the page dealt with it: the tour is selected here, or a run is in progress and
 * the person is told (leaving the page would stop following the run). False when the run list does not hold the tour (it
 * did not load, or it is older): the link then opens the page on that tour. */
export function rewriteHere<T extends { tour_id: string }>(
  tourId: string, tours: T[], running: boolean, act: { busy: () => void; pick: (tour: T) => void },
): boolean {
  const tour = tours.find((x) => x.tour_id === tourId);
  if (running) act.busy();
  else if (tour) act.pick(tour);
  return running || tour !== undefined;
}
