// frontend/lib/contentWorkspaceImages.test.mjs
// AA-1181 (f) — the image helpers of the content workspace (lib/contentWorkspace.ts). Checks:
//   1. the cover and the day photos round-trip through the form and the API body (no cover = null, an older tour
//      without picks loads with empty lists);
//   2. a duplicated day copies its photos as a new list;
//   3. the photo library URL carries the search, the country and at most 12 day places;
//   4. a photo is added once, at the end, only while the day has room;
//   5. what the editor knows about photo ids merges the API picks with the library results;
//   6. the caption names the place (or label) and the credit;
//   7. S300 (O8): the tour's country rides along as near_country; a library distance shows from 1 km, rounded;
//   8. AA-1414: an empty library says whether the country has no photo or the search found none.
// Run: node --test --experimental-strip-types lib/contentWorkspaceImages.test.mjs (CI: Frontend Lint / Build lists).

import assert from "node:assert/strict";
import { test } from "node:test";
import {
  addPhoto, bodyOf, duplicateDay, emptyDay, emptyForm, formKey, formOf, libraryNone, mergePhotoInfo, photoCaption, photoDistanceKm,
  photosUrl,
} from "./contentWorkspace.ts";

const P1 = "aaaaaaaa-0000-4000-8000-000000000001";
const P2 = "aaaaaaaa-0000-4000-8000-000000000002";
const P3 = "aaaaaaaa-0000-4000-8000-000000000003";
const photo = (id, extra = {}) => ({
  id, path: `/content/photos/${id}`, url_small: `https://x/content/photos/${id}?size=small`,
  url_large: `https://x/content/photos/${id}?size=large`, available: true, place_label: "Zz pier", place: "Quillmoor",
  country: "Vietnam", credit: "Zz Studio", width: 1600, height: 1067, ...extra,
});

test("1. the cover and the day photos round-trip through the form and the body", () => {
  const form = formOf({ name: "Zz", cover_photo: P1, days: [{ title: "A", photos: [P2, P3] }, { title: "B" }] });
  assert.equal(form.cover_photo, P1);
  assert.deepEqual(form.days.map((d) => d.photos), [[P2, P3], []]);
  const body = bodyOf(form);
  assert.equal(body.cover_photo, P1);
  assert.deepEqual(body.days[0].photos, [P2, P3]);
  const bare = bodyOf(formOf({ name: "Zz", days: [{ title: "A" }] }));
  assert.equal(bare.cover_photo, null);
  assert.deepEqual(bare.days[0].photos, []);
  assert.equal(bodyOf(emptyForm()).cover_photo, null);
  assert.deepEqual(emptyDay().photos, []);
  // the saved form and the loaded form compare equal (no false "unsaved" on open)
  assert.equal(formKey(formOf({ name: "Zz", days: [{ title: "A" }] })), formKey(formOf({ name: "Zz", days: [{ title: "A", photos: [] }] })));
});

test("2. a duplicated day copies its photos as a new list", () => {
  const days = [{ ...emptyDay(), title: "A", photos: [P1] }];
  const out = duplicateDay(days, 0);
  assert.deepEqual(out[1].photos, [P1]);
  assert.notEqual(out[1].photos, out[0].photos);
});

test("3. the photo library URL carries the search, the country and at most 12 places", () => {
  assert.equal(photosUrl("", "", []), "/api/admin/content-workspace/photos?");
  const url = new URL(`https://x${photosUrl(" pier ", "VN", ["Hội An", "Quillmoor"])}`);
  assert.equal(url.searchParams.get("q"), "pier");
  assert.equal(url.searchParams.get("country"), "VN");
  assert.deepEqual(url.searchParams.getAll("place"), ["Hội An", "Quillmoor"]);
  const many = new URL(`https://x${photosUrl("", "", Array.from({ length: 15 }, (_, i) => `P${i}`))}`);
  assert.equal(many.searchParams.getAll("place").length, 12);
});

test("4. a photo is added once, at the end, only while the day has room", () => {
  assert.deepEqual(addPhoto([P1], P2, 3), [P1, P2]);
  assert.deepEqual(addPhoto([P1, P2], P1, 3), [P1, P2]);
  assert.deepEqual(addPhoto([P1, P2], P3, 2), [P1, P2]);
  assert.deepEqual(addPhoto([], P1, 0), [P1]);            // the setting not loaded yet: no cap in the page
});

test("5. what the editor knows merges the API picks with the library results", () => {
  const api = { [P1]: photo(P1, { available: false }) };
  const seen = mergePhotoInfo({}, api);
  assert.equal(seen[P1].available, false);
  const more = mergePhotoInfo(seen, [photo(P2)]);
  assert.deepEqual(Object.keys(more).sort(), [P1, P2]);
  assert.equal(mergePhotoInfo(more, []), more);          // nothing new: the same object (no re-render)
  assert.equal(mergePhotoInfo(more, null), more);
});

test("6. the caption names the place (or label) and the credit", () => {
  assert.equal(photoCaption(photo(P1), "Photo"), "Quillmoor · Photo: Zz Studio");
  assert.equal(photoCaption(photo(P1, { place: null, credit: null }), "Photo"), "Zz pier");
  assert.equal(photoCaption(undefined, "Photo"), "");
});

test("7. the tour's country rides along as near_country; a distance shows from 1 km, rounded", () => {
  const off = new URL(`https://x${photosUrl("", "", ["Doi Suthep"], "TH")}`);
  assert.equal(off.searchParams.get("country"), null);   // "only this country" off: every country is listed
  assert.equal(off.searchParams.get("near_country"), "TH");
  assert.equal(new URL(`https://x${photosUrl("", "VN", [])}`).searchParams.get("near_country"), null);
  assert.equal(photoDistanceKm(photo(P1, { distance_km: 372.4 })), 372);
  assert.equal(photoDistanceKm(photo(P1, { distance_km: 0 })), null);      // a photo of the place itself
  assert.equal(photoDistanceKm(photo(P1, { distance_km: null })), null);
  assert.equal(photoDistanceKm(photo(P1)), null);                          // describe() rows carry none
  assert.equal(photoDistanceKm(undefined), null);
});

test("8. why the library is empty", () => {
  const none = (over) => libraryNone({ known: true, items: 0, country: "NP", query: "", ...over });
  assert.equal(none({}), "country");
  assert.equal(none({ query: "lake" }), "search");
  assert.equal(none({ country: "" }), "search");                 // every country is shown
  assert.equal(none({ items: 3 }), null);
  assert.equal(none({ known: false }), null);                    // still reading, or the library is down
});
