// lib/photoReview.test.mjs — AA-1414: the pure part of Content › Photos › Review (lib/photoReview.ts): what is said about a
// candidate tour, the body of each decision (an accept names the suggestion that was on screen), when taking photos off a
// tour asks first, and that every reason the matcher sends to a person is worded on the page. Invented names only.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { evidence, folderDecision, isFolder, itemKey, labelDecision, labelLeavesPublishedTour, leavesPublishedTour, listOf, NO_COUNTS, openItems,
  otherPlaces } from "./photoReview.ts";

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");
const CANDIDATE = { tour_id: "t1", name: "Copper Loop", days: 4, country: "ZZ", score: 0.9, rule: "exact", name_score: 1,
  days_off: 0, supplier: "same", places: { found: 5, of: 9 } };
const FOLDER = { drive_folder_id: "folder 1", folder_path: "A › B", folder_name: "B", photos: 3, state: "confirm", reason: "close_second",
  candidates: [CANDIDATE], version: 4, country: "Zalm", country_iso2: "ZZ", source: "Zalm", sample: [], url: "",
  tour: { id: "t1", name: "Copper Loop", duration: "4 days", published: true } };
const LABEL = { country: "Zalm", country_iso2: "ZZ", live: { photos: 2, tours: ["Copper Loop"], tour_count: 1 }, kind: "place", label_key: "road to velmora", label: "Road to Velmora", photos: 2,
  suggestion: { destination_id: "d1", name: "Velmora", country_iso2: "ZZ" }, found_country: null, reason: "route", sample: [], folders: [], folder_count: 0,
  candidates: [{ destination_id: "d1", name: "Velmora" }, { destination_id: "d2", name: "Khelavash" }], tours: [] };

test("the evidence of a tour, in words, without what is not known", () => {
  assert.deepEqual(evidence(CANDIDATE).map((e) => [e.key, ...e.args]),
    [["nameExact"], ["lengthSame"], ["supplierSame"], ["placesFound", 5, 9]]);
  assert.deepEqual(evidence({ ...CANDIDATE, rule: "fuzzy", days_off: 2, supplier: "other", places: null }).map((e) => [e.key, ...e.args]),
    [["nameFuzzy"], ["lengthOff", 2], ["supplierOther"]]);
  assert.deepEqual(evidence({ ...CANDIDATE, rule: "none", days_off: null, supplier: "unknown", places: null }), []);
});

test("a folder decision carries the version that was on screen", () => {
  assert.deepEqual(folderDecision(FOLDER, "link", "t2"),
    { url: "/api/admin/photos/folders/folder%201/decision", body: { action: "link", version: 4, tour_id: "t2" } });
  assert.deepEqual(folderDecision(FOLDER, "library").body, { action: "library", version: 4 });
});

test("a label decision carries the number of photos and the suggestion that were on screen", () => {
  const body = (...a) => labelDecision(LABEL, ...a).body;
  const base = { country: "Zalm", kind: "place", label_key: "road to velmora", expected: 2 };
  assert.deepEqual(body("accept"), { ...base, action: "accept", destination_id: "d1" });
  assert.deepEqual(body("set", "d2"), { ...base, action: "set", destination_id: "d2" });
  assert.deepEqual(body("dismiss", "d2"), { ...base, action: "dismiss" });
  assert.deepEqual(labelDecision({ ...LABEL, suggestion: null }, "accept").body, { ...base, action: "accept" });
});

test("only photos that leave a published tour ask first", () => {
  const leaves = (...a) => leavesPublishedTour(FOLDER, ...a);
  assert.deepEqual([leaves("link", "t1"), leaves("link", "t2"), leaves("library"), leaves("no_tour")], [false, true, true, true]);
  assert.deepEqual([leaves("reject_candidate", "t1"), leaves("reject_candidate", "t2")], [true, false]);
  assert.equal(leavesPublishedTour({ ...FOLDER, tour: { ...FOLDER.tour, published: false } }, "no_tour"), false);
  assert.equal(leavesPublishedTour({ ...FOLDER, tour: null }, "link", "t2"), false);
});

test("a photo name asks first when its photos leave a published tour", () => {
  const leaves = (...a) => labelLeavesPublishedTour(LABEL, ...a);
  const here = { destination_id: "d2", name: "Khelavash", country_iso2: "ZZ" }, abroad = { ...here, country_iso2: "QQ" };
  assert.deepEqual([leaves("reject"), leaves("dismiss"), leaves("accept"), leaves("set", here), leaves("set", abroad)],
    [true, false, false, false, true]);
  assert.equal(leaves("set", { destination_id: "d3", name: "Nowhere", country_iso2: null }), true);          // not known: ask
  assert.equal(labelLeavesPublishedTour({ ...LABEL, suggestion: abroad }, "accept"), true);
  const hidden = { ...LABEL, kind: "wrong_country", suggestion: abroad, live: { photos: 0, tours: [], tour_count: 0 } };
  assert.deepEqual(["reject", "accept", "dismiss"].map((a) => labelLeavesPublishedTour(hidden, a)), [false, false, false]);
});

test("keys, lists and counts", () => {
  assert.ok(isFolder(FOLDER) && !isFolder(LABEL));
  assert.equal(itemKey(FOLDER), "folder 1");
  assert.notEqual(itemKey(LABEL), itemKey({ ...LABEL, kind: "wrong_country" }));
  assert.deepEqual([listOf("country"), listOf("nonsense"), listOf(null)], ["country", "folder", "folder"]);
  assert.equal(openItems({ ...NO_COUNTS, folder: { items: 2, photos: 9 }, country: { items: 1, photos: 1 } }), 3);
  assert.deepEqual(otherPlaces(LABEL).map((p) => p.name), ["Khelavash"]);
});

test("every reason a person may be shown has its words", () => {
  const messages = readFileSync(join(FRONTEND, "app", "admin", "photos", "ReviewPanel.messages.ts"), "utf8");
  const worded = new Set([...messages.slice(messages.indexOf("REASONS = [")).matchAll(/"([a-z_]+)"/g)].map((m) => m[1]));
  const py = (name) => readFileSync(join(FRONTEND, "..", "services", "photos", name), "utf8");
  const codes = (src) => [...src.matchAll(/^R_[A-Z_, R]+ = (.+)$/gm)].flatMap((m) => [...m[1].matchAll(/"([a-z_]+)"/g)].map((x) => x[1]));
  const rules = new Set(["exact", "core", "compact", "name_in_label", "folder_place"]);                     // how, not why
  const never = new Set(["place_library", "place_folder", "several_same_name", "no_tours", "below_review_min",
    "not_in_catalogue", "name_match_off"]);                                                                // not in the review list
  const asked = [...codes(py("folder_score.py")), ...codes(py("place_match.py"))].filter((c) => !rules.has(c) && !never.has(c));
  assert.ok(asked.length >= 18);
  assert.deepEqual(asked.filter((c) => !worded.has(c)), []);
});
