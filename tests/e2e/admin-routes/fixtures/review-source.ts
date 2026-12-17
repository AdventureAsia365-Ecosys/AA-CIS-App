// tests/e2e/admin-routes/fixtures/review-source.ts — AA-1428: one review of the Review Queue with doubtful sentences, as
// GET /admin/review-queue/{id}/findings answers it (services/quality/sentence_source.py). Invented tour text only.

export const REVIEW_ID = "3f1c0d9e-6a59-4c1e-9d0b-2f8a7c1d2e31";
const TOUR_ID = "7a1c0d9e-6a59-4c1e-9d0b-2f8a7c1d2e32";

export const IT = "It was built by fishermen long ago.";
export const CHAPEL = "The old chapel stands on the hill.";
export const BREAKFAST = "Breakfast is included at the hotel.";
export const PATH = "The fern path to the falls is gentle and shaded.";
export const RIDE = "Enjoy an elephant ride to the river bank.";
export const PIER = "The old pier at dusk is the best place to rest";
export const LODGE = "The lodge has twelve rooms.";

const BODY1 = `Meet your guide at the pier. ${BREAKFAST}`;
const BODY2 = `${PATH} ${BREAKFAST} ${RIDE}`;
const SUMMARY = `${CHAPEL} ${IT} ${LODGE}`;

const SOURCE = [
  { field: "name", day: null, last_day: null, text: "Quillmoor Coast 3D" },
  { field: "summary", day: null, last_day: null, text: "An easy coast walk.\nVisit the chapel on the hill, kept by the fishermen of the village." },
  { field: "itineraries", day: null, last_day: null, text: "Please bring good shoes." },
  { field: "itineraries", day: 1, last_day: 1, text: "Day 1: Arrive in Quillmoor.\nBreakfast at the Brindle Inn." },
  { field: "itineraries", day: 2, last_day: 2, text: "Day 2: Larkspur valley\nFern walk in the valley to the falls." },
  { field: "itineraries", day: 3, last_day: 3, text: "Day 3: Bus to the station." },
];
const passage = (index: number, quote: string, whole = false) => {
  const row = SOURCE[index];
  const start = row.text.indexOf(quote);
  return { field: row.field, day: row.day, text: quote, whole, at: { index, start, end: start + quote.length } };
};
const COMPARED = [{ field: "summary", day: null }, { field: "itineraries", day: 1 }, { field: "itineraries", day: 2 }];

const check = (sentence: string, key: string | null, over = {}) => ({ sentence, subject_key: key,
  subject_keys: key ? [key] : [], blocked: null as string | null,
  codes: ["CLAIM_UNCERTAIN"], answer: null as unknown, asked_again: false, missing: [] as string[], passage: null as unknown,
  elsewhere: null as unknown, compared: COMPARED, ...over });
const at = (text: string, sentence: string) => ({ start: text.indexOf(sentence), end: text.indexOf(sentence) + sentence.length });
const inDay = (day: number, body: string, sentence: string, c: ReturnType<typeof check>) => ({ day, day_index: day - 1,
  field: "aa_itineraries", item: null, ...at(body, sentence), code: c.codes[0], severity: "warning", message: "m", part: null, check: c });
const inField = (field: string, text: string, sentence: string, c: ReturnType<typeof check>, item: number | null = null) => ({
  day: null, day_index: null, field, item, ...at(text, sentence), code: c.codes[0], severity: "warning", message: "m", part: null, check: c });

export const FINDINGS = () => [
  { day: 2, day_index: 1, field: "aa_itineraries", item: null, ...at(BODY2, "elephant ride"), code: "ELEPHANT_RIDING",
    severity: "confirm", message: "Elephant riding: 'elephant ride'.", part: null },
  inDay(1, BODY1, BREAKFAST, check(BREAKFAST, "k-day1", { passage: passage(3, "Breakfast at the Brindle Inn.") })),
  inDay(2, BODY2, PATH, check(PATH, "k-path", { passage: passage(4, "Fern walk in the valley to the falls.") })),
  inDay(2, BODY2, BREAKFAST, check(BREAKFAST, "k-day2", { passage: passage(4, SOURCE[4].text, true),
    elsewhere: passage(3, "Breakfast at the Brindle Inn.") })),
  inDay(2, BODY2, RIDE, check(RIDE, "k-ride", { blocked: "policy" })),
  inField("aa_summary", SUMMARY, IT, check(IT, "k-it", { passage: passage(1, "Visit the chapel on the hill, kept by the fishermen of the village.") })),
  inField("aa_summary", SUMMARY, LODGE, check(LODGE, null, { blocked: "not_logged", codes: ["UNSUPPORTED_NUMBER"], missing: ["12"] })),
  inField("aa_highlights", PIER, PIER, check(PIER, "k-pier"), 1),
];

const day = (n: number, title: string, body: string) => ({ index: n - 1, day: n, last_day: n, title,
  heading: `Day ${n} — ${title}`, heading_prefix: `Day ${n} — `, lead: "\n", body, trail: n < 3 ? "\n\n" : "", findings: 0, source_facts: [] });

export function workspace(over: Record<string, unknown> = {}) {
  const findings = FINDINGS();
  const days = [day(1, "Arrive", BODY1), day(2, "Ferns", BODY2), day(3, "Depart", "A bus takes you to the station.")]
    .map((d) => ({ ...d, findings: findings.filter((f) => f.day_index === d.index).length }));
  return {
    review_id: REVIEW_ID, tour_id: TOUR_ID, review_status: "pending", version: { id: "v-1", version_num: 4 }, draft: null,
    draft_conflict: null, text_from: "version", text_sha: "a".repeat(64),
    fields: {
      aa_name: "Quillmoor Coast", aa_subtitle: "Three gentle days by the sea", aa_summary: SUMMARY, aa_description: "Walk the coast.",
      aa_highlights: ["The falls of the Larkspur valley", PIER, "Fern gullies", "Wharf lanes"],
      aa_itineraries: days.map((d) => d.heading + d.lead + d.body + d.trail).join(""), mobile_card_text: "A coast walk.",
      seo_title: "Quillmoor Coast: three easy days", seo_meta: "Walk the Quillmoor coast over three easy days.", seo_keywords_used: ["coast walk"],
      og_tags: null,
    },
    preamble: "", days, findings, kept: [], counts: { block: 0, confirm: 1, warning: findings.length - 1 },
    source_days: SOURCE.filter((r) => r.day != null).map((r) => ({ day: r.day, last_day: r.last_day, text: r.text })),
    source_fields: SOURCE, notes: [], human_attest_publish: true, two_person_publish: false, publish_refusal: null,
    publish_refusal_message: null, ...over,
  };
}

export const QUEUE_ROW = { id: REVIEW_ID, tour_id: TOUR_ID, generated_content_id: "v-1", aa_name: "Quillmoor Coast",
  src_name: "Quillmoor Coast 3D", country: "Thailand", version_num: 4, review_status: "pending", gate_failures: [] };
