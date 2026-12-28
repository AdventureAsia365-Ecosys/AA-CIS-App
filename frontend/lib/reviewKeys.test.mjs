// frontend/lib/reviewKeys.test.mjs — AA-1303: J / K and the neighbours of a record. Run: npm run test:unit
import assert from "node:assert/strict";
import { test } from "node:test";
import { inTextField, navKey, neighbours } from "./reviewKeys.ts";

const key = (k, over = {}) => ({ key: k, altKey: false, ctrlKey: false, metaKey: false, defaultPrevented: false, ...over });
const BODY = { tagName: "BODY" };

test("J is next and K is previous, in either case; no other key moves", () => {
  assert.equal(navKey(key("j"), BODY), 1);
  assert.equal(navKey(key("J"), BODY), 1);
  assert.equal(navKey(key("k"), BODY), -1);
  assert.equal(navKey(key("K"), null), -1);
  for (const k of ["a", "p", "r", "Enter", " ", "ArrowDown", "Escape"]) assert.equal(navKey(key(k), BODY), null, k);
});

test("a key typed in a text field belongs to the field", () => {
  for (const tagName of ["INPUT", "TEXTAREA", "SELECT"]) {
    assert.equal(inTextField({ tagName }), true, tagName);
    assert.equal(navKey(key("j"), { tagName }), null, tagName);
  }
  assert.equal(navKey(key("k"), { tagName: "DIV", isContentEditable: true }), null);
  assert.equal(navKey(key("j"), { tagName: "BUTTON", isContentEditable: false }), 1);
  assert.equal(inTextField(null), false);
});

test("a shortcut of the browser, or a key somebody already handled, does not move", () => {
  for (const over of [{ altKey: true }, { ctrlKey: true }, { metaKey: true }, { defaultPrevented: true }]) {
    assert.equal(navKey(key("j", over), BODY), null, JSON.stringify(over));
  }
});

test("neighbours follow the list and stop at its ends", () => {
  const ids = ["a", "b", "c"];
  assert.deepEqual(neighbours(ids, "a"), { index: 0, prev: null, next: "b" });
  assert.deepEqual(neighbours(ids, "b"), { index: 1, prev: "a", next: "c" });
  assert.deepEqual(neighbours(ids, "c"), { index: 2, prev: "b", next: null });
  assert.deepEqual(neighbours(["a"], "a"), { index: 0, prev: null, next: null });
});

test("a record that is not in the list goes to the first one; an empty list goes nowhere", () => {
  assert.deepEqual(neighbours(["a", "b"], "x"), { index: -1, prev: null, next: "a" });
  assert.deepEqual(neighbours([], "x"), { index: -1, prev: null, next: null });
});
