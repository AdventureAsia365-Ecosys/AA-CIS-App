// frontend/lib/tourIds.test.mjs
// AA-1243 — lib/tourIds.ts: the two edits the tour list picker makes to a page's text of ids, and the calls that ask for
// the names. Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";

import { appliesFromForm } from "./aaContent.ts";
import { BATCH_DRAFT, batchSendBody } from "./aiGateway.ts";
import { askable, nameCalls, withId, withoutId } from "./tourIds.ts";

const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const TOKENS = /[\s,;]+/;
const LINES = /\r?\n/;

test("a pick goes on its own line and leaves what was typed", () => {
  assert.equal(withId("", id(1)), id(1));
  assert.equal(withId(`${id(1)}, not-an-id \n`, id(2)), `${id(1)}, not-an-id\n${id(2)}`);
});

test("a chip taken off leaves the others, also the ids that are not valid", () => {
  assert.equal(withoutId(`${id(1)}, ${id(2)};not-an-id`, id(1), TOKENS), `${id(2)}\nnot-an-id`);
  assert.equal(withoutId("AB-1\nAn old key\n", "ab-1", LINES), "An old key", "an old AA content key may hold a space");
  assert.equal(withoutId(id(1), id(1), LINES), "");
});

test("the text a pick writes is what the pages send", () => {
  const text = withId(withId("", id(1)), id(2));
  assert.deepEqual(batchSendBody({ ...BATCH_DRAFT, tours: text, cap: "5" }).tour_ids, [id(1), id(2)]);
  assert.deepEqual(appliesFromForm({ country_codes: [], tours_text: text }).tours.map((t) => t.source_id), [id(1), id(2)]);
});

test("names are asked for UUIDs only, each once, in calls the web ACL lets through", () => {
  assert.deepEqual(askable([id(2), "T-1", id(1), ` ${id(2).toUpperCase()} `, ""]), [id(1), id(2)]);
  assert.deepEqual(nameCalls([]), []);
  const calls = nameCalls(Array.from({ length: 81 }, (_, n) => id(n)));
  const asked = calls.map((url) => new URL(url, "http://x").searchParams.getAll("ids"));
  assert.deepEqual(asked.map((ids) => ids.length), [40, 40, 1]);
  assert.equal(asked[2][0], id(80));
  for (const url of calls) assert.ok(new URL(url, "http://x").search.length <= 2048, `${url.length} characters`);
  assert.ok(calls[0].startsWith("/api/admin/tour-options?ids="));
});
