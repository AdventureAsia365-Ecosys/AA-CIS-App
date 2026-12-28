// frontend/lib/contentWorkspace.ts
// AA-1148 — the content workspace (AA Catalogue › Content workspace): hand-made tours tied to an AA supplier of
// Booking, and the report of old tours whose supplier is only the sheet's text. Plain data and pure helpers (no
// React), shared by the pages under app/admin/content-workspace/ and lib/contentWorkspace.test.mjs.
//
// API (CIS BFF /api/admin → api/routers/admin_content_workspace.py): options, suppliers, places (the catalog place
// picker, AA-1181), photos (the photo library of the image picker, AA-1181 f), tours (list, create, read, save facts),
// supplier-links (report, link, apply suggestions). The wording of a hand-made tour is edited with the tour draft
// routes of AA-1146 (app/admin/_components/TourDraftEditor.tsx). A published tour's facts save is a facts draft
// (AA-1181 d), published or discarded through the fact-draft routes of the tour (factDraftApi).

import type { SendProblem, SentMark } from "./handOver";
export const CW_API = "/api/admin/content-workspace";
export const CW_PAGE = "/admin/content-workspace";
/** The fact-draft routes of a tour (api/routers/admin_pipeline/fact_drafts.py): GET, POST …/publish, DELETE. */
export const factDraftApi = (tourId: string): string => `/api/admin/tours/${encodeURIComponent(tourId)}/fact-draft`;
/** The publish of a facts draft: a content workspace draft carries the version the reviewer saw (409
 *  fact_draft_changed when someone saved it since); a sheet draft has none. */
export const factDraftPublishUrl = (tourId: string, version?: string | null): string =>
  `${factDraftApi(tourId)}/publish${version ? `?expected_version=${encodeURIComponent(version)}` : ""}`;

export type Meal = "breakfast" | "lunch" | "dinner";
export const MEALS: readonly Meal[] = ["breakfast", "lunch", "dinner"];
/** A tour type code of the setting cis.content.manual_tour.tour_types (admin data, not a code list). */
export type TourType = string;
export interface TourTypeOption { code: string; label: string; label_vi: string }

export interface DayForm {
  title: string;
  places: string[];
  meals: Meal[];
  overnight: string;
  description: string;
  photos: string[];           // photo library ids (shared.place_photo), in gallery order (AA-1181 f)
}

export interface FactsForm {
  name: string;
  country: string;            // ISO 3166-1 alpha-2, "" when not chosen
  supplier_id: string;        // "" when not chosen
  summary: string;
  nights: string;             // a text box: "" = not said yet
  days: DayForm[];
  inclusions: string[];
  exclusions: string[];
  group_min: string;
  group_max: string;
  tour_type: TourType;        // "" when not chosen
  guide_languages: string[];
  best_time_to_go: string;
  cover_photo: string;        // a photo library id, "" when no cover (AA-1181 f)
}

export interface Limits { max_days: number; min_inclusions: number; min_exclusions: number; bulk_max: number }
export interface Supplier {
  id: string; code: string | null; company_name: string | null; categories: string[];
  country_code: string | null; status: string;
}
export interface Options {
  countries: { iso2: string; name: string }[];
  limits: Limits;
  // Business option lists an administrator edits in Platform > Settings (CIS 478).
  tour_types: TourTypeOption[];
  quick_inclusions: string[];
  quick_exclusions: string[];
  suppliers_available: boolean;
  two_person_publish: boolean;
  // The place picker (Platform > Settings, CIS 501): places per search, whether a place outside the catalog may be typed.
  place_picker?: PlacePickerOptions;
  // The image picker (Platform > Settings, CIS 505): cover required, photos per day, photos per library search.
  images?: ImageOptions;
}
export interface ImageOptions { cover_required: boolean; max_day_photos: number; search_limit: number }
/** A photo of the library (shared.place_photo, served at /content/photos/<id>): what the picker and the editor show. */
export interface PhotoInfo {
  id: string; path: string; url_small: string; url_large: string; available: boolean; place_label: string | null;
  place: string | null; country: string | null; credit: string | null; width: number | null; height: number | null;
  /** Library search only: km from the nearest place of the tour's day cards (null: the photo has no place). */
  distance_km?: number | null;
}
export interface PlacePickerOptions { search_limit: number; typed_allowed: boolean }
/** A catalog place (shared.destinations) offered by the place picker. */
export interface CatalogPlace {
  id: string; name: string; country: string | null; country_iso2: string | null;
  /** AA-1314: a label only, nothing is refused on it (services/content_workspace/places.py kind_of). */
  kind?: PlaceKind;
}
export type PlaceKind = "place" | "area" | "route";
export interface CheckItem {
  key: string; ok: boolean; required: boolean; message: string; params: Record<string, unknown>;
}
export type TourState = "draft" | "live" | "live_changes" | "paused" | "retired";
export interface StoredFacts {
  name?: string; summary?: string; nights?: number | null; days?: Partial<DayForm>[]; inclusions?: string[];
  exclusions?: string[]; group_min?: number | null; group_max?: number | null; tour_type?: TourType | null;
  tour_type_label?: string | null;
  guide_languages?: string[]; best_time_to_go?: string; country?: string | null; supplier_id?: string | null;
  saved_at?: string; cover_photo?: string | null;
}
/** One line of a facts draft's diff: a served column (text), the cover or a day's photos (ids). */
export interface DraftField {
  field: string; day?: number; before: unknown; after: unknown; current: unknown; stale: boolean;
}
/** The open facts draft of a published hand-made tour (AA-1181 d): it waits for review; the served tour keeps the
 *  live facts until a person publishes it. */
export interface FactsDraft {
  id: number; kind: "workspace"; version: string | null; author: string; editors: string[]; reason: string;
  created_at: string | null; stale: string[]; fields: DraftField[];
  /** AA-1407: the publish gate's answer for this caller (null: Publish passes the gate); missing from an older API. */
  publish_refusal?: string | null;
  publish_refusal_message?: string | null;
  /** AA-1407 PR 3: its send mark and why Send would be refused now (null: it may be sent); missing on an older API. */
  sent_for_approval?: SentMark | null;
  send_problem?: SendProblem | null;
}
export interface TourView {
  tour_id: string;
  entry_origin: "sheet" | "manual";
  state: TourState;
  editable: boolean;
  facts_two_person: boolean;  // published + two-person publishing on: a second person publishes the facts draft
  reason_required: boolean;   // published: a save needs a reason and becomes the facts draft
  facts_draft?: FactsDraft | null;
  facts: StoredFacts;
  country_name: string | null;
  provider: string | null;
  supplier: Supplier | null;
  sku?: string | null;        // AA-1427: the tour's SKU (the editor's SKU panel, any active tour)
  active?: boolean;           // AA-1427: the active version, not trashed (only it takes a SKU)
  checklist: CheckItem[];
  completeness: number;
  has_draft: boolean;
  published_at: string | null;
  locked: boolean;
  from_price: { amount: string; currency: string; basis: string; pax: number; season: string | null } | null;
  limits: Limits;
  images?: Record<string, PhotoInfo> | null;   // the picked photos (null: the library cannot be read)
}
export interface TourRow {
  tour_id: string; name: string; country: string | null; supplier_id: string | null; supplier_name: string | null;
  state: TourState; days: number; created_at: string | null;
}
export interface UnlinkedRow {
  tour_id: string; name: string; provider: string | null; country: string | null; country_iso2: string | null;
  live: boolean; entry_origin: "sheet" | "manual";
  suggestion: { id: string; company_name: string; code: string | null } | null;
}

export const emptyDay = (): DayForm => ({
  title: "", places: [], meals: [], overnight: "", description: "", photos: [],
});

export function emptyForm(): FactsForm {
  return {
    name: "", country: "", supplier_id: "", summary: "", nights: "", days: [emptyDay()], inclusions: [],
    exclusions: [], group_min: "", group_max: "", tour_type: "", guide_languages: [], best_time_to_go: "",
    cover_photo: "",
  };
}

const num = (v: number | null | undefined): string => (v === null || v === undefined ? "" : String(v));
const str = (v: string | null | undefined): string => v ?? "";
const list = <T,>(v: readonly T[] | null | undefined): T[] => [...(v ?? [])];

function dayOf(d: Partial<DayForm>): DayForm {
  return {
    title: str(d.title), places: list(d.places), meals: list(d.meals), overnight: str(d.overnight),
    description: str(d.description), photos: list(d.photos),
  };
}

/** The form of a stored tour (GET tours/{id} facts). */
export function formOf(f: StoredFacts): FactsForm {
  return {
    name: str(f.name), country: str(f.country), supplier_id: str(f.supplier_id), summary: str(f.summary),
    nights: num(f.nights), days: list(f.days).map(dayOf), inclusions: list(f.inclusions),
    exclusions: list(f.exclusions), group_min: num(f.group_min), group_max: num(f.group_max),
    tour_type: f.tour_type ?? "", guide_languages: list(f.guide_languages), best_time_to_go: str(f.best_time_to_go),
    cover_photo: str(f.cover_photo),
  };
}

const intOrNull = (s: string): number | null => {
  const t = s.trim();
  if (!/^\d+$/.test(t)) return null;
  return Number(t);
};

/** The API body of a form (POST tours, PUT tours/{id}/facts). */
export function bodyOf(form: FactsForm): Record<string, unknown> {
  return {
    name: form.name, country: form.country || null, supplier_id: form.supplier_id || null, summary: form.summary,
    nights: intOrNull(form.nights), days: form.days, inclusions: form.inclusions, exclusions: form.exclusions,
    group_min: intOrNull(form.group_min), group_max: intOrNull(form.group_max), tour_type: form.tour_type || null,
    guide_languages: form.guide_languages, best_time_to_go: form.best_time_to_go, cover_photo: form.cover_photo || null,
  };
}

/** The tour type choices of the form: the options in force, plus the type the tour already holds when an
 * administrator has removed it since (shown with the label it was saved with), so the form never loses it. */
export function tourTypeChoices(options: TourTypeOption[], current: string, currentLabel: string | null | undefined,
  lang: string): { value: string; label: string }[] {
  const out = options.map((o) => ({ value: o.code, label: lang === "vi" ? o.label_vi || o.label : o.label }));
  if (current && !options.some((o) => o.code === current)) out.push({ value: current, label: currentLabel || current });
  return out;
}

/** The label a tour's type was saved with (shown when an administrator has removed the type since). */
export const savedTypeLabel = (view: TourView | null): string | null => view?.facts.tour_type_label ?? null;

export type NoticeKey = "readOnlySheet" | "readOnlyRole" | "liveNote" | "factsTwoPerson";

/** The plain notes above the editor, in order: a sheet tour is read-only here, the role only reads, a published tour's
 * facts go live on save (with a reason), or (two-person publishing on) a published tour's facts are read-only. */
export function noticeKeys(view: TourView | null, writer: boolean): NoticeKey[] {
  const out: NoticeKey[] = [];
  if (view?.entry_origin === "sheet") out.push("readOnlySheet");
  if (!writer) return [...out, "readOnlyRole"];
  if (view?.facts_two_person) out.push("factsTwoPerson");
  else if (view?.reason_required && view.editable) out.push("liveNote");
  return out;
}

/** The diff fields of a facts draft whose value is text (a served column); the others are photo ids. */
export const DRAFT_TEXT_FIELDS = ["src_name", "country", "provider", "supplier_id", "duration", "group_size",
  "src_summary", "src_itineraries", "inclusions", "exclusions", "src_description", "best_time_to_go"] as const;
export type DraftTextField = typeof DRAFT_TEXT_FIELDS[number];

/** A diff value as one short line: text trimmed to `max` characters, a photo list as its count, nothing as "—". */
export function draftValue(v: unknown, max = 240): string | number {
  if (Array.isArray(v)) return v.length;
  if (v == null || v === "") return "—";
  const s = typeof v === "object" ? JSON.stringify(v) : String(v);
  return s.length > max ? `${s.slice(0, max)}…` : s;
}

/** Which actions a person has on a facts draft: publish (content.publish or review.act, not stale) and discard
 *  (content.write). The two-person rule is the API's (403 same_person / two_person_required). */
export function draftActions(draft: FactsDraft | null | undefined, perms: { publish: boolean; write: boolean }) {
  if (!draft) return { publish: false, discard: false, blocked: false };
  const blocked = draft.stale.length > 0;
  return { publish: perms.publish && !blocked, discard: perms.write, blocked };
}

/** The editor's React key: a new, published or discarded facts draft remounts the form with what the API holds. */
export const editorKey = (tourId: string | null, view: TourView | null | undefined): string =>
  `${tourId ?? "new"}:${view?.facts_draft?.id ?? "live"}`;

/** A stable text of the form, to tell whether it changed since the last save. */
export const formKey = (form: FactsForm): string => JSON.stringify(bodyOf(form));

/** Split a typed line into list items ("Water, guide; tickets" → three), trimmed, empty ones dropped. */
export function splitItems(text: string): string[] {
  return text.split(/[,;\n]/).map((s) => s.trim()).filter(Boolean);
}

/** Add items to a list once each (case-blind). */
export function addItems(list: string[], items: string[]): string[] {
  const seen = new Set(list.map((x) => x.toLowerCase()));
  const out = [...list];
  for (const it of items) {
    if (!seen.has(it.toLowerCase())) {
      seen.add(it.toLowerCase());
      out.push(it);
    }
  }
  return out;
}

/** Move day `from` to `to` (both 0-based, clamped). */
export function moveDay(days: DayForm[], from: number, to: number): DayForm[] {
  const t = Math.max(0, Math.min(days.length - 1, to));
  if (from === t || from < 0 || from >= days.length) return days;
  const out = [...days];
  const [d] = out.splice(from, 1);
  out.splice(t, 0, d);
  return out;
}

/** A copy of day `i` right after it. */
export function duplicateDay(days: DayForm[], i: number): DayForm[] {
  const d = days[i];
  if (!d) return days;
  const copy: DayForm = { ...d, places: [...d.places], meals: [...d.meals], photos: [...d.photos] };
  return [...days.slice(0, i + 1), copy, ...days.slice(i + 1)];
}

/** "3 days, 2 nights" hint in the form: the usual nights for the days typed. */
export const usualNights = (days: number): number => Math.max(days - 1, 0);

export function stateTone(state: TourState): "neutral" | "success" | "warning" | "danger" | "info" {
  switch (state) {
    case "live": return "success";
    case "live_changes": return "warning";
    case "paused": return "warning";
    case "retired": return "danger";
    default: return "info";
  }
}

/** The page of one tour (the editor). */
export const tourHref = (tourId: string): string => `${CW_PAGE}/${encodeURIComponent(tourId)}`;

/** The unlinked report's API URL with its filters. */
export function unlinkedUrl(p: { country?: string; q?: string; onlySuggested?: boolean; limit: number; offset: number }): string {
  const s = new URLSearchParams();
  if (p.country) s.set("country", p.country);
  if (p.q?.trim()) s.set("q", p.q.trim());
  if (p.onlySuggested) s.set("only_suggested", "true");
  s.set("limit", String(p.limit));
  s.set("offset", String(p.offset));
  return `${CW_API}/supplier-links?${s.toString()}`;
}

/** The required items that are not done, in list order. */
export const missingItems = (items: CheckItem[]): CheckItem[] => items.filter((i) => i.required && !i.ok);

// ── AA-1181 (g): the supplier fields filled from the Booking supplier record ────────────────────────────────────────

export type PrefilledField = "country";

/** The form change of picking supplier `id`: the supplier, and the fields the Booking record fills (supply.supplier.v1
 * carries the supplier's country; the provider name is set by the API from the record). A field is filled only while
 * it is empty and the value is one the form offers, so a choice the person made is never overwritten. */
export function supplierPrefill(form: FactsForm, id: string, suppliers: readonly Supplier[],
  countries: readonly { iso2: string }[]): { patch: Partial<FactsForm>; filled: PrefilledField[] } {
  const patch: Partial<FactsForm> = { supplier_id: id };
  const filled: PrefilledField[] = [];
  const s = suppliers.find((x) => x.id === id);
  const cc = (s?.country_code ?? "").trim().toUpperCase();
  if (!form.country && cc && countries.some((c) => c.iso2 === cc)) {
    patch.country = cc;
    filled.push("country");
  }
  return { patch, filled };
}

/** The supplier record shown under the picker: the one picked from the list, else the one the tour is linked to. */
export function supplierRecord(id: string, suppliers: readonly Supplier[] | null,
  linked: Supplier | null | undefined): Supplier | null {
  if (!id) return null;
  return (suppliers ?? []).find((s) => s.id === id) ?? (linked?.id === id ? linked : null);
}

// ── AA-1181 (c): the catalog place picker of the day cards ──────────────────────────────────────────────────────────

/** The catalog key of a place name, close to the API's (services/places/names.name_norm): accents, case and
 * punctuation do not count ("Hội An" = "hoi-an"). Used to tell an exact catalog match from a typed name. */
export function placeKey(name: string): string {
  return name.replace(/[\u0111\u0110]/g, "d").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/'/g, "").replace(/[^a-z0-9]+/g, " ").trim().replace(/^(the|a|an) /, "");
}

/** The picker's search URL (empty query: no request). */
export function placesUrl(q: string, country: string): string {
  const s = new URLSearchParams({ q: q.trim() });
  if (country) s.set("country", country);
  return `${CW_API}/places?${s.toString()}`;
}

/** The catalog result that is the typed text itself, if any (then "add as typed" is not offered). */
export const exactPlace = (q: string, results: readonly CatalogPlace[]): CatalogPlace | undefined =>
  results.find((r) => placeKey(r.name) === placeKey(q));

export interface PlaceGroup { key: string; country: string | null; items: CatalogPlace[] }

/** AA-1314: the search results by country: the tour's country first, then the others by name, unknown last. The order
 *  inside a group is the API's. Without a tour country every group is in name order. */
export function groupPlaces(results: readonly CatalogPlace[], tourCountry: string): PlaceGroup[] {
  const groups = new Map<string, PlaceGroup>();
  for (const r of results) {
    const key = r.country_iso2 ?? r.country ?? "";
    const group = groups.get(key) ?? { key, country: null, items: [] };
    group.country ??= r.country ?? r.country_iso2;
    group.items.push(r);
    groups.set(key, group);
  }
  const home = tourCountry.trim().toUpperCase();
  const rank = (g: PlaceGroup) => (g.key === "" ? 2 : home && g.key.toUpperCase() === home ? 0 : 1);
  return [...groups.values()].sort((a, b) => rank(a) - rank(b) || (a.country ?? "").localeCompare(b.country ?? ""));
}

/** What the editor knows about a place name: picked from the catalog or typed in this session (by catalog key). */
export type PlaceMarks = Record<string, "catalog" | "typed">;

/** The typed names the API's required list reports (item day_places_catalog), as catalog keys. */
export function typedFromChecklist(items: readonly CheckItem[] | undefined): Set<string> {
  const item = (items ?? []).find((i) => i.key === "day_places_catalog");
  const names = Array.isArray(item?.params?.places) ? (item.params.places as string[]) : [];
  return new Set(names.map(placeKey));
}

/** Whether a day card's place is a typed one: typed in this session, or reported typed by the API and not picked from
 * the catalog since. */
export function isTypedPlace(name: string, marks: PlaceMarks, serverTyped: ReadonlySet<string>): boolean {
  const k = placeKey(name);
  return marks[k] === "typed" || (marks[k] !== "catalog" && serverTyped.has(k));
}

// ── AA-1181 (f): images from the photo library ───────────────────────────────────────────────────────────────────────

/** The photo library search URL: the tour's country (none: every country), a typed search and the day's places (their
 * photos first). */
export function photosUrl(q: string, country: string, places: readonly string[], nearCountry = ""): string {
  const s = new URLSearchParams();
  if (q.trim()) s.set("q", q.trim());
  if (country) s.set("country", country);
  for (const p of places.slice(0, 12)) s.append("place", p);
  // The tour's country, sent even when "only this country" is off: the API finds the day places there and lists the
  // photos nearest to them first (S300, O8).
  if (nearCountry) s.set("near_country", nearCountry);
  return `${CW_API}/photos?${s.toString()}`;
}

/** Why the open library shows no photo: the country has none at all (nothing was searched), or the search found none.
 *  null: there are photos, or it is not known yet. */
export function libraryNone(s: { known: boolean; items: number; country: string; query: string }): "country" | "search" | null {
  if (!s.known || s.items > 0) return null;
  return s.country && !s.query ? "country" : "search";
}

/** Whole km from the tour's places worth showing under a library photo: none for an unknown distance or under 1 km
 *  (a photo of the place itself). */
export function photoDistanceKm(p: PhotoInfo | undefined): number | null {
  const km = p?.distance_km;
  return typeof km === "number" && Number.isFinite(km) && km >= 1 ? Math.round(km) : null;
}

/** Add a photo to a day's list once, at the end, while the day holds fewer than `max` (the setting); else unchanged. */
export function addPhoto(photos: readonly string[], id: string, max: number): string[] {
  if (photos.includes(id) || (max > 0 && photos.length >= max)) return [...photos];
  return [...photos, id];
}

/** What the editor knows about photo ids: the tour's picks (API) and the library results seen in this session. */
export function mergePhotoInfo(known: Readonly<Record<string, PhotoInfo>>,
  more: readonly PhotoInfo[] | Readonly<Record<string, PhotoInfo>> | null | undefined): Record<string, PhotoInfo> {
  const list = Array.isArray(more) ? more : Object.values(more ?? {});
  if (!list.length) return known as Record<string, PhotoInfo>;
  const out = { ...known };
  for (const p of list) out[p.id] = p;
  return out;
}

/** The short caption of a photo: its place (or label) and its credit ("Hoi An · Photo: Zz Studio"). */
export function photoCaption(p: PhotoInfo | undefined, creditWord: string): string {
  if (!p) return "";
  const where = p.place || p.place_label || "";
  const credit = p.credit ? `${creditWord}: ${p.credit}` : "";
  return [where, credit].filter(Boolean).join(" · ");
}
