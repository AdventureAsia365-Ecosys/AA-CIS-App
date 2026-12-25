// app/admin/s1-rewrite/tourLink.ts — AA-1307: the deep link /admin/s1-rewrite?tour_id=<id> (the tour detail panel, the
// ready list): the tour it names, when the list holds it. The page selects that tour; it never starts a run.

export function linkedTour<T extends { tour_id: string }>(search: string, tours: T[]): T | null {
  const id = new URLSearchParams(search).get("tour_id");
  return tours.find((x) => x.tour_id === id) ?? null;
}
