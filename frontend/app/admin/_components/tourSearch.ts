// app/admin/_components/tourSearch.ts
// AA-1243 — the search of the kit TourPicker in the CIS admin: GET /admin/photos/tours?q= (active tours of every country
// by name, length or SKU; at most 50 rows). It has no price and no "can be sold" flag, so an option shows the country, the
// length and the supplier. The option's id is what the page keeps:
//
//   TOUR_SEARCH      the tour id (raw_tours.tour_id): a build, a batch, a lookup.
//   TOUR_KEY_SEARCH  the catalogue key (raw_tours.source_key): AA content, which the CRM matches on.
//
//   <TourPicker {...TOUR_SEARCH} value={tour} onChange={setTour} />

import { apiGet, type TourOption } from "../../_kit";

type Row = {
  id: string; source_key: string; name: string; country: string | null; duration: string | null; supplier: string | null;
};

const searchBy = (key: "id" | "source_key") => async (term: string, signal: AbortSignal): Promise<TourOption[]> => {
  const { tours } = await apiGet<{ tours: Row[] }>(`/api/admin/photos/tours?${new URLSearchParams({ q: term })}`, { signal });
  // No key, no option: the API of the release before sends no source_key.
  return tours.filter((r) => r[key])
    .map((r) => ({ id: r[key], title: r.name, country: r.country, length: r.duration, note: r.supplier }));
};

// technical-constant: the route refuses fewer than 2 letters and more than 80
const LIMITS = { minChars: 2, maxLength: 80 } as const;
export const TOUR_SEARCH = { search: searchBy("id"), ...LIMITS };
export const TOUR_KEY_SEARCH = { search: searchBy("source_key"), ...LIMITS };
