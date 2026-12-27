// frontend/lib/toursMissing.ts — AA-1316: "Tours missing data" (/admin/tours). The API shape of GET
// /admin/tours-missing-data (api/services/tours_missing.py), the URLs, and the CSV of the filtered tours. The page
// computes no gap: what is missing, the counts and the order come from the API. Pure: no React.

export const TOURS_MISSING_PAGE = "/admin/tours";
export const TOURS_MISSING_API = "/api/admin/tours-missing-data";
export const PAGE_SIZE = 50;   // technical-constant: rows of the first view; the person picks another size in the table
/** The largest page the API serves; the CSV reads the filtered tours in pages of it. */
export const MAX_PAGE_SIZE = 200;   // technical-constant: the page_size bound of api/routers/admin_tours_missing.py
/** The API's name for a tour whose source row has no country. */
export const NO_COUNTRY = "No country";

export interface MissingItemCount {
  id: string;
  label: string;
  group: string;
  kind: "must" | "backlog" | "info";
  drill: string | null;
  /** Tours of the scope that miss it; null = not known (its source could not be read), never shown as 0. */
  missing: number | null;
  /** Tours whose gap is accepted (kept on purpose); they do not list the item. */
  expected: number;
  unknown: number;
  reason: string | null;
}

export interface CountryGaps {
  country: string;
  live: number;
  with_gap: number;
  gaps: number;
  missing: Record<string, number | null>;
}

export interface TourGaps {
  catalog_key: string;
  tour_id: string;
  name: string | null;
  country: string;
  gaps: number;
  items: string[];
  unknown: string[];
}

export interface ToursMissing {
  as_of: string;
  stale: boolean;
  live: number;
  with_gap: number;
  items: MissingItemCount[];
  country_names: string[];
  countries: CountryGaps[];
  tours: { total: number; page: number; page_size: number; rows: TourGaps[] };
}

export interface Filter { country?: string; item?: string }

function query(f: Filter, page?: number, size?: number): string {
  const p = new URLSearchParams();
  if (f.country) p.set("country", f.country);
  if (f.item) p.set("item", f.item);
  if (page) p.set("page", String(page));
  if (size) p.set("page_size", String(size));
  const qs = p.toString();
  return qs ? `?${qs}` : "";
}

/** The page opened on a filter (the Data coverage rows, a country of the table). */
export function toursMissingHref(f: Filter): string {
  return `${TOURS_MISSING_PAGE}${query(f)}`;
}

export function toursMissingApi(f: Filter, page: number, size: number): string {
  return `${TOURS_MISSING_API}${query(f, page, size)}`;
}

/** The page number of the URL (1 when absent or not a page number). */
export function pageOf(raw: string): number {
  const n = Number(raw);
  return Number.isInteger(n) && n > 0 ? n : 1;
}

export type ItemMap = ReadonlyMap<string, MissingItemCount>;

export function itemsById(data: Pick<ToursMissing, "items"> | undefined): ItemMap {
  return new Map((data?.items ?? []).map((i) => [i.id, i]));
}

/** The items a country misses in most tours: the `n` largest counts that need work, information rows left out. */
export function topItems(c: CountryGaps, items: ItemMap, n: number): { item: MissingItemCount; count: number }[] {
  return Object.entries(c.missing)
    .flatMap(([id, count]) => {
      const item = items.get(id);
      return item && item.kind !== "info" && count ? [{ item, count }] : [];
    })
    .sort((a, b) => b.count - a.count)
    .slice(0, n);
}

/** The items not known in this scope, one entry per item. */
export function unknownItems(data: Pick<ToursMissing, "items">): MissingItemCount[] {
  return data.items.filter((i) => i.unknown > 0);
}

/** What the list of the chosen item may claim: `unread` = its check could not be read, so an empty list means "not
 *  known", never "0 tours"; `accepted` = tours left out because their gap is kept on purpose; `unknown` = tours of a
 *  readable item it is not known for. */
export function listClaim(item: MissingItemCount | undefined): { unread: boolean; accepted: number; unknown: number } {
  const unread = item?.missing === null;
  return { unread, accepted: item?.expected ?? 0, unknown: unread ? 0 : item?.unknown ?? 0 };
}

/** The badge colour of an item: a defect red, known work amber, information grey (as the tour workspace). */
export function kindTone(kind: MissingItemCount["kind"]): "danger" | "warning" | "neutral" {
  return ({ must: "danger", backlog: "warning", info: "neutral" } as const)[kind];
}

/** Every tour of the filter, page after page (the table shows one page; the CSV holds what the filter shows).
 *  A page past the end answers the last page again: when the list got shorter meanwhile, those rows are already held. */
export async function allTours(f: Filter, get: (url: string) => Promise<ToursMissing>): Promise<TourGaps[]> {
  const rows: TourGaps[] = [];
  for (let page = 1; ; page += 1) {
    const { tours } = await get(toursMissingApi(f, page, MAX_PAGE_SIZE));
    if (tours.page !== page) return rows;
    rows.push(...tours.rows);
    if (!tours.rows.length || rows.length >= tours.total) return rows;
  }
}

export interface CsvWords { country: string; tour: string; key: string; gaps: string; missing: string; unknown: string }

export function csvColumns(items: ItemMap, w: CsvWords): { header: string; value: (t: TourGaps) => unknown }[] {
  const labels = (ids: string[]) => ids.map((i) => items.get(i)?.label ?? i).join("; ");
  return [
    { header: w.country, value: (t) => t.country },
    { header: w.tour, value: (t) => t.name ?? "" },
    { header: w.key, value: (t) => t.catalog_key },
    { header: w.gaps, value: (t) => t.gaps },
    { header: w.missing, value: (t) => labels(t.items) },
    { header: w.unknown, value: (t) => labels(t.unknown) },
  ];
}
