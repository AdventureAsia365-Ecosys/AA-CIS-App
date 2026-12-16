// lib/photoReview.ts — AA-1414: the pure part of Content › Photos › Review (app/admin/photos/ReviewPanel.tsx): the shapes
// GET /admin/photos/review answers, the key of an item, what is said about a candidate tour, and the body of each
// decision. No React, no fetch (lib/photoReview.test.mjs).

export type ReviewList = "folder" | "place" | "country";
export const REVIEW_LISTS: readonly ReviewList[] = ["folder", "place", "country"];

export type Candidate = {
  tour_id: string; name: string; days: number | null; country: string; score: number; rule: string; name_score: number;
  days_off: number | null; supplier: "same" | "other" | "unknown"; places: { found: number; of: number } | null;
};
export type FolderItem = {
  drive_folder_id: string; folder_path: string; folder_name: string | null; photos: number; state: string;
  reason: string | null; candidates: Candidate[]; version: number; country: string;
  country_iso2: string; source: string;
  tour: { id: string; name: string; duration: string | null; published: boolean } | null; sample: string[]; url: string;
};
export type PlaceRef = { destination_id: string; name: string; country_iso2?: string | null; country?: string | null };
/** `live`: the photos of the label that are shown on a tour travellers can see, and those tours (at most three named). */
export type LabelItem = {
  country: string; country_iso2: string; live: { photos: number; tours: string[]; tour_count: number };
  kind: "place" | "no_place" | "wrong_country"; label_key: string; label: string | null; photos: number;
  suggestion: PlaceRef | null; found_country: string | null; reason: string | null; candidates: PlaceRef[];
  sample: string[]; folders: string[]; folder_count: number; tours: string[];
};
export type ReviewItem = FolderItem | LabelItem;
export type Count = { items: number; photos: number };
export type Counts = Record<ReviewList, Count>;
export type ReviewPage = { kind: ReviewList; total: number; items: ReviewItem[]; counts: Counts };

export const NO_COUNTS: Counts = {
  folder: { items: 0, photos: 0 }, place: { items: 0, photos: 0 }, country: { items: 0, photos: 0 },
};

export const isFolder = (item: ReviewItem): item is FolderItem => "drive_folder_id" in item;
export const itemKey = (item: ReviewItem): string =>
  isFolder(item) ? item.drive_folder_id : `${item.country}|${item.kind}|${item.label_key}`;
export const openItems = (counts: Counts | null): number => REVIEW_LISTS.reduce((n, k) => n + (counts?.[k].items ?? 0), 0);

/** The list a link asks for (?list=), else the first one. */
export function listOf(value: string | null): ReviewList {
  return REVIEW_LISTS.find((k) => k === value) ?? "folder";
}

// ── what is said about a candidate ────────────────────────────────────────────────────────────────────────────────
export type EvidenceKey = "nameExact" | "nameSame" | "nameHead" | "nameFuzzy" | "nameSku" | "lengthSame" | "lengthOff" |
  "supplierSame" | "supplierOther" | "placesFound";
export type Evidence = { key: EvidenceKey; args: number[] };
const NAME_KEY: Record<string, EvidenceKey> = {
  exact: "nameExact", same: "nameSame", head: "nameHead", fuzzy: "nameFuzzy", sku: "nameSku",
};

/** Why this tour is offered, the strongest first: its name, its length, the supplier, the places in the photos. What is
 *  not known is not said. */
export function evidence(c: Candidate): Evidence[] {
  const out: Evidence[] = [];
  if (NAME_KEY[c.rule]) out.push({ key: NAME_KEY[c.rule], args: [] });
  if (c.days_off === 0) out.push({ key: "lengthSame", args: [] });
  else if (c.days_off) out.push({ key: "lengthOff", args: [c.days_off] });
  if (c.supplier !== "unknown") out.push({ key: c.supplier === "same" ? "supplierSame" : "supplierOther", args: [] });
  if (c.places) out.push({ key: "placesFound", args: [c.places.found, c.places.of] });
  return out;
}

// ── decisions ─────────────────────────────────────────────────────────────────────────────────────────────────────
export type FolderAction = "link" | "library" | "no_tour" | "reject_candidate";
export type LabelAction = "accept" | "set" | "dismiss" | "reject";
export type Decision = { url: string; body: Record<string, unknown> };

export function folderDecision(item: FolderItem, action: FolderAction, tourId?: string): Decision {
  return {
    url: `/api/admin/photos/folders/${encodeURIComponent(item.drive_folder_id)}/decision`,
    body: { action, version: item.version, ...(tourId ? { tour_id: tourId } : {}) },
  };
}

/** `destinationId`: the place to set. An accept names the suggestion that was on screen, so a suggestion that changed
 *  meanwhile is refused (409), not accepted unseen. */
export function labelDecision(item: LabelItem, action: LabelAction, destinationId?: string): Decision {
  const place = action === "accept" ? item.suggestion?.destination_id : action === "set" ? destinationId : undefined;
  return {
    url: "/api/admin/photos/review/places/decision",
    body: { country: item.country, kind: item.kind, label_key: item.label_key, action, expected: item.photos,
            ...(place ? { destination_id: place } : {}) },
  };
}

/** The photos leave a tour that travellers can see: ask first. `tourId`: the tour to link, or the one that is ruled out
 *  (a folder only loses its photos when that is the tour it has). */
export function leavesPublishedTour(item: FolderItem, action: FolderAction, tourId?: string): boolean {
  if (!item.tour?.published) return false;
  const same = item.tour.id === tourId;
  return action === "reject_candidate" ? same : action !== "link" || !same;
}

/** The same for a photo name: rejected photos leave every tour, and photos of another country leave each tour that does not
 *  go there (the server knows which). Hidden photos (a wrong country) are on no tour. `place`: the one to set. */
export function labelLeavesPublishedTour(item: LabelItem, action: LabelAction, place?: PlaceRef): boolean {
  if (!item.live.photos || action === "dismiss") return false;
  const chosen = action === "accept" ? item.suggestion : place;
  return action === "reject" || chosen?.country_iso2 !== item.country_iso2;
}

/** The places offered as one click each: the candidates, without the suggestion (it has its own button). */
export function otherPlaces(item: LabelItem): PlaceRef[] {
  return item.candidates.filter((c) => c.destination_id !== item.suggestion?.destination_id);
}
