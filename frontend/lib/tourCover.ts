// frontend/lib/tourCover.ts
// AA-1435 — the cover photo staff choose for a tour from its own Drive photos, and the undo. Plain data and pure
// helpers (no React), shared by app/admin/_components/TourCoverPicker.tsx (tour editor, Content › Photos › Tours) and
// lib/tourCover.test.mjs.
//
// API (CIS BFF /api/admin → api/routers/admin_photos.py, logic services/photos/tour_cover.py):
//   GET  /admin/photos/tours/{id}/cover   the tour's matched photos (the chosen one first) and the cover shown now
//   POST /admin/photos/tours/{id}/cover   {photo_id | null}: choose (null = the automatic cover again);
//                                         undo = {photo_id: previous, expected_photo_id: the photo it replaces}
//                                         (409 cover_changed when someone chose another one since; 409 hand_made;
//                                         422 country_cover: the photo is the country's cover, changed in the sheet)

/** The role the photo import sheet gave the photo (null: none). A choice keeps an article photo's role for the undo. */
export type PhotoKind = "country_cover" | "tour_cover" | "body" | null;
export interface CoverPhoto {
  photo_id: string; file_name: string; place_label: string | null; kind: PhotoKind; chosen: boolean; served: boolean;
  url_small: string | null;
}
export interface TourCover {
  tour_id: string; name: string | null; country: string | null; hand_made: boolean;
  chosen_photo_id: string | null; cover: { photo_id: string; url: string } | null; photos: CoverPhoto[];
}
export interface CoverChosen {
  tour_id: string; chosen_photo_id: string | null; previous_photo_id: string | null; changed: boolean;
  purge_job_id: string | null; sync_check_job_id: string | null; tour: TourCover;
}
export interface CoverBody { photo_id: string | null; expected_photo_id?: string | null }

export const coverUrl = (tourId: string): string => `/api/admin/photos/tours/${encodeURIComponent(tourId)}/cover`;
export const coverQueryKey = (tourId: string) => ["tour-cover", tourId] as const;

/** The body of a choice: a plain choice names only the photo. */
export function chooseBody(photoId: string | null): CoverBody {
  return { photo_id: photoId };
}

/** The body of the undo of ``done``: the previous photo back, refused when someone has chosen again since. */
export function undoBody(done: Pick<CoverChosen, "chosen_photo_id" | "previous_photo_id">): CoverBody {
  return { photo_id: done.previous_photo_id, expected_photo_id: done.chosen_photo_id };
}

/** May this photo be chosen now: a served photo of a sheet tour that is not already the choice and not the country's
 * cover (that role is changed in the photo import sheet). */
export function canChoose(tour: Pick<TourCover, "hand_made" | "chosen_photo_id">, photo: CoverPhoto): boolean {
  return !tour.hand_made && photo.served && photo.kind !== "country_cover" && tour.chosen_photo_id !== photo.photo_id;
}

/** What a photo tile shows under its thumbnail. The cover shown now gets the "Cover" badge; when nobody chose it (the
 * automatic cover, first photo by file name) it also keeps "Set as cover", so staff can make the photo they see a
 * lasting choice that a new or hidden photo no longer moves. The country's cover gets its note instead of the button. */
export interface TileView { badge: boolean; countryNote: boolean; button: boolean }
export function tileView(tour: Pick<TourCover, "hand_made" | "chosen_photo_id" | "cover">, photo: CoverPhoto,
  writer: boolean): TileView {
  const badge = tour.cover?.photo_id === photo.photo_id;
  return {
    badge,
    countryNote: !badge && photo.kind === "country_cover",
    button: writer && canChoose(tour, photo),
  };
}

/** "chosen" when a person chose the cover, "automatic" when the first photo by file name shows, "none" without one. */
export function coverState(tour: Pick<TourCover, "chosen_photo_id" | "cover">): "chosen" | "automatic" | "none" {
  if (tour.chosen_photo_id && tour.cover?.photo_id === tour.chosen_photo_id) return "chosen";
  return tour.cover ? "automatic" : "none";
}
