// frontend/lib/adminSearch.ts — AA-1293: what the command palette lists for an answer of GET /admin/search: tours, tenants
// and jobs under their own headings, without the rows whose page the role's tabs hide (AA-1431), and next to a failed job
// a row that retries it. Pure, tested in lib/adminSearch.test.mjs; app/_kit/AdminPalette.tsx draws the rows.

/** From how many letters the search is asked. */
// technical-constant: a protocol bound, GET /admin/search answers nothing to fewer (MIN_Q_LEN in admin_search.py)
export const SEARCH_MIN_CHARS = 2;
/** How long the typing pauses before the search is asked. */
// technical-constant: a typing pause, UI only
export const SEARCH_DEBOUNCE_MS = 200;

export const JOBS_PATH = "/admin/jobs";
/** The action "Retry a job": the list of the failed ones. */
export const FAILED_JOBS_HREF = `${JOBS_PATH}?status=failed`;

export const jobHref = (id: string) => `${JOBS_PATH}?job=${encodeURIComponent(id)}`;
/** Opens the job and asks "Retry?" (app/admin/jobs/useJobsUrl.ts); the link alone retries nothing. */
export const retryJobHref = (id: string) => `${jobHref(id)}&act=retry`;

export interface SearchResult {
  tours?: { tour_id: string; name: string; src_name: string; country: string | null; master: boolean; trashed: boolean }[];
  tenants?: { tenant_id: string; name: string; slug: string; is_active: boolean }[];
  jobs?: { id: string; kind: string; status: string; created_at: string | null }[];
}

export interface SearchWords {
  groupTours: string; groupTenants: string; groupJobs: string;
  tourTrashed: string; tourMaster: string; tourRaw: string; tenantActive: string; tenantInactive: string;
  retryJob: (kind: string, id: string) => string;
}

export type SearchRowKind = "tour" | "tenant" | "job" | "retry";
export interface SearchRow { kind: SearchRowKind; key: string; label: string; sub?: string; href: string; group: string }

const line = (...parts: (string | null)[]) => parts.filter(Boolean).join(" · ");

/** `shown`: may this person open the page at this path? `mayRetry`: may this session retry a job? */
export function searchRows(found: SearchResult, { words: w, shown, mayRetry, tenantHref }: {
  words: SearchWords; shown: (path: string) => boolean; mayRetry: boolean; tenantHref: (id: string) => string;
}): SearchRow[] {
  const tours = (found.tours ?? []).map((tr): SearchRow => ({
    kind: "tour", key: tr.tour_id, group: w.groupTours, label: tr.name || tr.src_name,
    sub: line(tr.country, tourState(tr, w)), href: `/admin/master-content?tour=${encodeURIComponent(tr.tour_id)}`,
  }));
  const tenants = (found.tenants ?? []).map((tn): SearchRow => ({
    kind: "tenant", key: tn.tenant_id, group: w.groupTenants, label: tn.name,
    sub: line(tn.slug, tn.is_active ? w.tenantActive : w.tenantInactive), href: tenantHref(tn.tenant_id),
  }));
  const jobs = (found.jobs ?? []).flatMap((j): SearchRow[] => {
    const short = j.id.slice(0, 8);
    const job: SearchRow = { kind: "job", key: j.id, group: w.groupJobs, label: j.kind, sub: line(short, j.status), href: jobHref(j.id) };
    if (!mayRetry || j.status !== "failed") return [job];
    return [job, { kind: "retry", key: `retry-${j.id}`, group: w.groupJobs, label: w.retryJob(j.kind, short), href: retryJobHref(j.id) }];
  });
  return [...tours, ...tenants, ...jobs].filter((r) => shown(r.href.split("?")[0]));
}

function tourState(tour: { master: boolean; trashed: boolean }, w: SearchWords): string {
  if (tour.trashed) return w.tourTrashed;
  return tour.master ? w.tourMaster : w.tourRaw;
}
