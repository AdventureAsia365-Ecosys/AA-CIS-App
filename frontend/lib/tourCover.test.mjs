// AA-1435: choosing a tour's cover photo and its undo (lib/tourCover.ts). Invented ids only.
import { test } from "node:test";
import assert from "node:assert/strict";
import { canChoose, chooseBody, coverState, coverUrl, tileView, undoBody } from "./tourCover.ts";

const photo = (id, extra = {}) => ({ photo_id: id, file_name: `${id}.jpg`, place_label: null, kind: null, chosen: false,
  served: true, url_small: null, ...extra });

test("the route names the tour", () => {
  assert.equal(coverUrl("zz 1"), "/api/admin/photos/tours/zz%201/cover");
});

test("a choice names the photo only; the undo names the photo it replaces", () => {
  assert.deepEqual(chooseBody("p2"), { photo_id: "p2" });
  assert.deepEqual(undoBody({ chosen_photo_id: "p2", previous_photo_id: "p1" }), { photo_id: "p1", expected_photo_id: "p2" });
  assert.deepEqual(undoBody({ chosen_photo_id: "p2", previous_photo_id: null }), { photo_id: null, expected_photo_id: "p2" });
});

test("only a served photo of a sheet tour that is not the choice can be chosen", () => {
  const tour = { hand_made: false, chosen_photo_id: "p1" };
  assert.equal(canChoose(tour, photo("p2")), true);
  assert.equal(canChoose(tour, photo("p1")), false);
  assert.equal(canChoose(tour, photo("p3", { served: false })), false);
  assert.equal(canChoose(tour, photo("p4", { kind: "country_cover" })), false);
  assert.equal(canChoose(tour, photo("p5", { kind: "body" })), true);
  assert.equal(canChoose({ ...tour, hand_made: true }, photo("p2")), false);
});

test("the cover state says whether a person chose it", () => {
  assert.equal(coverState({ chosen_photo_id: "p1", cover: { photo_id: "p1", url: "u" } }), "chosen");
  assert.equal(coverState({ chosen_photo_id: "p1", cover: { photo_id: "p2", url: "u" } }), "automatic");
  assert.equal(coverState({ chosen_photo_id: null, cover: { photo_id: "p2", url: "u" } }), "automatic");
  assert.equal(coverState({ chosen_photo_id: null, cover: null }), "none");
});

test("the automatic cover keeps Set as cover beside its badge; the chosen cover shows the badge alone", () => {
  const auto = { hand_made: false, chosen_photo_id: null, cover: { photo_id: "p1", url: "u" } };
  assert.deepEqual(tileView(auto, photo("p1"), true), { badge: true, countryNote: false, button: true });
  assert.deepEqual(tileView(auto, photo("p2"), true), { badge: false, countryNote: false, button: true });
  assert.deepEqual(tileView(auto, photo("p1"), false), { badge: true, countryNote: false, button: false });
  const chosen = { hand_made: false, chosen_photo_id: "p2", cover: { photo_id: "p2", url: "u" } };
  assert.deepEqual(tileView(chosen, photo("p2"), true), { badge: true, countryNote: false, button: false });
  assert.deepEqual(tileView(chosen, photo("p1"), true), { badge: false, countryNote: false, button: true });
  // A choice not served yet: the automatic cover still shows, and it can be chosen instead.
  const pending = { hand_made: false, chosen_photo_id: "p3", cover: { photo_id: "p1", url: "u" } };
  assert.deepEqual(tileView(pending, photo("p1"), true), { badge: true, countryNote: false, button: true });
  assert.deepEqual(tileView(auto, photo("p4", { kind: "country_cover" }), true), { badge: false, countryNote: true, button: false });
  assert.deepEqual(tileView({ ...auto, cover: { photo_id: "p4", url: "u" } }, photo("p4", { kind: "country_cover" }), true),
    { badge: true, countryNote: false, button: false });
});
