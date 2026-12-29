// lib/tourIds.ts — AA-1243: a list of tours the page keeps as text (one id per line) and shows by name. Reading the text
// stays with its page (parseTourIds in aiGateway.ts, parseTours in aaContent.ts); here are the two edits of the picker
// and the question for the names, GET /admin/tour-options. Pure: testable with node --test.

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

// technical-constant: the most ids one call of the route takes (IDS_MAX in api/routers/admin_tour_options.py)
const IDS_PER_CALL = 100;

export interface TourName { id: string; name: string; country: string | null; duration: string | null }

/** The text with one more id on its own line; the lines already there stay as typed. */
export function withId(text: string, id: string): string {
  const kept = text.trimEnd();
  return kept ? `${kept}\n${id}` : id;
}

/** The text without an id, whatever its case; `separator` is the one the page reads the text with. */
export function withoutId(text: string, id: string, separator: RegExp): string {
  const gone = id.toLowerCase();
  return text.split(separator).map((x) => x.trim()).filter((x) => x && x.toLowerCase() !== gone).join("\n");
}

/** The ids whose names can be asked: UUIDs only (one other id would refuse its whole call), each once, sorted. */
export function askable(ids: readonly string[]): string[] {
  return [...new Set(ids.map((id) => id.trim().toLowerCase()).filter((id) => UUID_RE.test(id)))].sort();
}

/** The calls that name `ids` (askable() ones). */
export function nameCalls(ids: readonly string[]): string[] {
  const calls: string[] = [];
  for (let i = 0; i < ids.length; i += IDS_PER_CALL) {
    calls.push(`/api/admin/tour-options?${new URLSearchParams(ids.slice(i, i + IDS_PER_CALL).map((id) => ["ids", id]))}`);
  }
  return calls;
}
