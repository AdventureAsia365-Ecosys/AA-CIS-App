// frontend/lib/placeCover.ts
// AA-1452 — the cover photo staff choose for a place from its own photos, and the undo. Plain data and pure helpers
// (no React), shared by app/admin/_components/PlaceCoverPicker.tsx, app/admin/places/CoversTab.tsx and
// lib/placeCover.test.mjs. Same pattern as the tour cover (lib/tourCover.ts).
//
// API (CIS BFF /api/admin → api/routers/admin_place_cover.py, logic services/photos/place_cover.py):
//   GET  /admin/photos/places/covers?country=&q=&chosen=&page=&page_size=   places with photos and their cover, one page
//   GET  /admin/photos/places/{id}/cover   the place's matched photos (the chosen one first), who chose and the cover shown now
//   POST /admin/photos/places/{id}/cover   {photo_id | null}: choose (null = the automatic cover again);
//                                   undo = {photo_id: previous, expected_photo_id: the photo it replaces}
//                                   (409 cover_changed when someone chose another one since; 409 merged)

export interface PlacePhoto {
  photo_id: string; file_name: string; place_label: string | null; chosen: boolean; served: boolean;
  url_small: string | null;
}
export interface PlaceCover {
  destination_id: string; name: string; country: string; merged: boolean;
  chosen_photo_id: string | null; chosen_by: string | null; chosen_at: string | null;
  stored_cover_url: string | null; cover: { photo_id: string; url: string } | null; photos: PlacePhoto[];
}
export interface PlaceCoverChosen {
  destination_id: string; chosen_photo_id: string | null; previous_photo_id: string | null; changed: boolean;
  purge_job_id: string | null; sync_check_job_id: string | null; place: PlaceCover;
}
export interface PlaceCoverRow {
  destination_id: string; name: string; country: string; photos: number; cover_url_small: string | null;
  has_stored_cover: boolean; chosen: boolean; chosen_by: string | null; chosen_at: string | null;
}
export interface PlaceCoverList { page: number; page_size: number; total: number; places: PlaceCoverRow[] }
export interface PlaceCoverBody { photo_id: string | null; expected_photo_id?: string | null }

export const placeCoverUrl = (id: string): string => `/api/admin/photos/places/${encodeURIComponent(id)}/cover`;
export const placeCoverQueryKey = (id: string) => ["place-cover", id] as const;

/** The list URL of one page of the Covers tab (1-based page on the server, 0-based in the table). */
export function placeCoversUrl(f: { country: string; q: string; chosen: boolean; pageIndex: number; pageSize: number }): string {
  const qs = new URLSearchParams();
  if (f.country) qs.set("country", f.country);
  const words = f.q.trim();
  if (words) qs.set("q", words);
  if (f.chosen) qs.set("chosen", "true");
  qs.set("page", String(f.pageIndex + 1));
  qs.set("page_size", String(f.pageSize));
  return `/api/admin/photos/places/covers?${qs}`;
}

/** The body of a choice: a plain choice names only the photo. */
export function placeChooseBody(photoId: string | null): PlaceCoverBody {
  return { photo_id: photoId };
}

/** The body of the undo of ``done``: the previous photo back, refused when someone has chosen again since. */
export function placeUndoBody(done: Pick<PlaceCoverChosen, "chosen_photo_id" | "previous_photo_id">): PlaceCoverBody {
  return { photo_id: done.previous_photo_id, expected_photo_id: done.chosen_photo_id };
}

/** What a photo tile shows: the "Cover" badge on the cover shown now, and "Set as cover" on a served photo of a place
 * that was not merged away, unless it is already the choice (the automatic cover keeps the button, so staff can pin
 * the photo they see). */
export function placeTileView(place: Pick<PlaceCover, "merged" | "chosen_photo_id" | "cover">, photo: PlacePhoto,
  writer: boolean): { badge: boolean; button: boolean } {
  return {
    badge: place.cover?.photo_id === photo.photo_id,
    button: writer && !place.merged && photo.served && place.chosen_photo_id !== photo.photo_id,
  };
}

/** "chosen" when a person chose the cover, "automatic" when the first photo shows, "none" without one. */
export function placeCoverState(place: Pick<PlaceCover, "chosen_photo_id" | "cover">): "chosen" | "automatic" | "none" {
  if (place.chosen_photo_id && place.cover?.photo_id === place.chosen_photo_id) return "chosen";
  return place.cover ? "automatic" : "none";
}
