// app/admin/_components/tourSearch.ts
// AA-1243 — the search of the kit TourPicker in the CIS admin: GET /admin/photos/tours?q= (active tours of every country
// by name, length or SKU; at most 50 rows). It has no price and no "can be sold" flag, so an option shows the country, the
// length and the supplier. The option's id is the tour id (raw_tours.tour_id).
//
//   <TourPicker {...TOUR_SEARCH} value={tour} onChange={setTour} />

import { apiGet, type TourOption } from "../../_kit";

type Row = { id: string; name: string; country: string | null; duration: string | null; supplier: string | null };

async function search(term: string, signal: AbortSignal): Promise<TourOption[]> {
  const { tours } = await apiGet<{ tours: Row[] }>(`/api/admin/photos/tours?${new URLSearchParams({ q: term })}`, { signal });
  return tours.map((r) => ({ id: r.id, title: r.name, country: r.country, length: r.duration, note: r.supplier }));
}

// technical-constant: the route refuses fewer than 2 letters and more than 80
export const TOUR_SEARCH = { search, minChars: 2, maxLength: 80 } as const;
