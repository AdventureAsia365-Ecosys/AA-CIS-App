// frontend/lib/kitUrlFilters.test.mjs
// AA-1243 — the query a filtered list shows while its URL is on the way (app/_kit/core/urlFilters.ts): a second quick
// change builds on the first, a click back to the value still in the URL counts, and back / forward wins. Also
// lib/keepWhileSorting.ts (the rows a server-sorted list keeps). Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";
import { changedQuery, pendingQueryStore, shownQuery, stillPending, withWrite } from "../app/_kit/core/urlFilters.ts";
import { keepWhileSorting } from "./keepWhileSorting.ts";

const P = "/list";
const write = (p, url, changes) => withWrite(p, P, url, changedQuery(shownQuery(p, P, url), changes));

test("changedQuery: an empty value removes its key; a change drops the page unless it sets it", () => {
  assert.equal(changedQuery("status=draft&page=3", { country: "vl" }), "status=draft&country=vl");
  assert.equal(changedQuery("status=draft&page=3", { status: null }), "");
  assert.equal(changedQuery("status=draft", { page: "2" }), "status=draft&page=2");
});

test("two quick changes of different keys keep both", () => {
  const url = "page=2";
  const one = write(null, url, { status: "draft" });
  const two = write(one, url, { country: "vl" });
  assert.equal(shownQuery(two, P, url), "status=draft&country=vl");
});

test("All, then at once back to the value still in the URL: the list shows that value", () => {
  const url = "status=draft";
  const all = write(null, url, { status: null });
  assert.equal(shownQuery(all, P, url), "");
  const back = write(all, url, { status: "draft" });
  assert.equal(shownQuery(back, P, url), "status=draft");
});

test("the last write shows while the URL passes through an earlier one, and ends when the URL has it", () => {
  const p = write(write(null, "", { a: "1" }), "", { a: "2" });
  assert.equal(shownQuery(p, P, "a=1"), "a=2");
  assert.equal(stillPending(p, P, "a=1"), p);
  assert.equal(stillPending(p, P, "a=2"), null);
});

test("another query or another path in the URL wins", () => {
  const p = write(null, "", { a: "1" });
  assert.equal(shownQuery(p, P, "b=9"), "b=9");
  assert.equal(shownQuery(p, "/other", ""), "");
  assert.equal(stillPending(p, "/other", ""), null);
});

test("back / forward drops the pending query, and so does the last list leaving the page", () => {
  const events = new EventTarget();
  const store = pendingQueryStore(() => events);
  let told = 0;
  const leave = store.subscribe(() => { told += 1; });
  const leaveToo = store.subscribe(() => {});
  store.put(write(null, "", { a: "1" }));
  events.dispatchEvent(new Event("popstate"));
  assert.equal(store.get(), null);
  assert.equal(told, 2);
  store.put(write(null, "", { a: "1" }));
  leave();
  assert.notEqual(store.get(), null);
  leaveToo();
  assert.equal(store.get(), null);
});

test("keepWhileSorting: the rows stay for a sort or a page, never for another filter", () => {
  const rows = { data: [1] };
  const from = (request) => ({ queryKey: ["list", request] });
  const keep = keepWhileSorting("tenant_id=t1&sort=name&sort_dir=asc&limit=50&offset=0");
  assert.equal(keep(rows, from("tenant_id=t1&sort=days&sort_dir=desc&limit=50&offset=50")), rows);
  assert.equal(keep(rows, from("tenant_id=t2&sort=name&sort_dir=asc&limit=50&offset=0")), undefined);
  assert.equal(keep(undefined, undefined), undefined);
  assert.equal(keepWhileSorting("/api/x/query?sort=cost")(rows, from("/api/x/query")), rows);
  assert.equal(keepWhileSorting("/api/x/query?group=model")(rows, from("/api/x/query")), undefined);
});
