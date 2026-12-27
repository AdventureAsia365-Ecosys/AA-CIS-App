// app/admin/s1-rewrite/tourLink.ts — AA-1307: the deep link /admin/s1-rewrite?tour_id=<id> (the tour detail panel, the
// ready list): the tour it names, when the list holds it. The page selects that tour; it never starts a run.

export function linkedTour<T extends { tour_id: string }>(search: string, tours: T[]): T | null {
  const id = new URLSearchParams(search).get("tour_id");
  return tours.find((x) => x.tour_id === id) ?? null;
}

/** Opens the page's deep link: selects its tour, or says that the list no longer holds it. Nothing without a link. */
export function openTourLink<T extends { tour_id: string }>(
  search: string, tours: T[], act: { pick: (tour: T) => void; gone: () => void },
): void {
  const tour = linkedTour(search, tours);
  if (tour) act.pick(tour);
  else if (new URLSearchParams(search).get("tour_id")) act.gone();
}

/** "Rewrite" in the ready list. True when the page dealt with it: the tour is selected here (also while a run is going:
 * the run lives on the server, AA-1305). False when the run list does not hold the tour (it did not load, or it is
 * older): the link then opens the page on that tour. */
export function rewriteHere<T extends { tour_id: string }>(tourId: string, tours: T[], act: { pick: (tour: T) => void }): boolean {
  const tour = tours.find((x) => x.tour_id === tourId);
  if (tour) act.pick(tour);
  return tour !== undefined;
}
