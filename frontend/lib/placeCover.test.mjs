// AA-1452: choosing a place's cover photo and its undo (lib/placeCover.ts). Invented ids only.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  placeChooseBody, placeCoverState, placeCoverUrl, placeCoversUrl, placeTileView, placeUndoBody,
} from "./placeCover.ts";

const photo = (id, extra = {}) => ({ photo_id: id, file_name: `${id}.jpg`, place_label: null, chosen: false,
  served: true, url_small: null, ...extra });

test("the routes name the place and the page", () => {
  assert.equal(placeCoverUrl("zz 1"), "/api/admin/photos/places/zz%201/cover");
  assert.equal(placeCoversUrl({ country: "Vietnam", q: " cove ", chosen: true, pageIndex: 1, pageSize: 50 }),
    "/api/admin/photos/places/covers?country=Vietnam&q=cove&chosen=true&page=2&page_size=50");
  assert.equal(placeCoversUrl({ country: "", q: "", chosen: false, pageIndex: 0, pageSize: 50 }),
    "/api/admin/photos/places/covers?page=1&page_size=50");
});

test("a choice names the photo only; the undo names the photo it replaces", () => {
  assert.deepEqual(placeChooseBody("p2"), { photo_id: "p2" });
  assert.deepEqual(placeUndoBody({ chosen_photo_id: "p2", previous_photo_id: "p1" }), { photo_id: "p1", expected_photo_id: "p2" });
  assert.deepEqual(placeUndoBody({ chosen_photo_id: null, previous_photo_id: "p1" }), { photo_id: "p1", expected_photo_id: null });
});

test("the button: a served photo of a live place that is not the choice, for a writer", () => {
  const place = { merged: false, chosen_photo_id: "p1", cover: { photo_id: "p1", url: "u" } };
  assert.deepEqual(placeTileView(place, photo("p1"), true), { badge: true, button: false });
  assert.deepEqual(placeTileView(place, photo("p2"), true), { badge: false, button: true });
  assert.deepEqual(placeTileView(place, photo("p2"), false), { badge: false, button: false });
  assert.deepEqual(placeTileView(place, photo("p3", { served: false }), true), { badge: false, button: false });
  assert.deepEqual(placeTileView({ ...place, merged: true }, photo("p2"), true), { badge: false, button: false });
  const auto = { merged: false, chosen_photo_id: null, cover: { photo_id: "p1", url: "u" } };
  assert.deepEqual(placeTileView(auto, photo("p1"), true), { badge: true, button: true });
});

test("the state line", () => {
  assert.equal(placeCoverState({ chosen_photo_id: "p1", cover: { photo_id: "p1", url: "u" } }), "chosen");
  assert.equal(placeCoverState({ chosen_photo_id: null, cover: { photo_id: "p1", url: "u" } }), "automatic");
  assert.equal(placeCoverState({ chosen_photo_id: null, cover: null }), "none");
});
