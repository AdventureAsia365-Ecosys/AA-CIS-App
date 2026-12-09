// frontend/lib/roleGuide.test.mjs
// AA-1392: the "Your job here" link of Today (lib/roleGuide.ts, lib/roleGuide.vi.ts).
// Run: npm run test:unit (node --test with --experimental-strip-types).

import assert from "node:assert/strict";
import { test } from "node:test";

import { slugify } from "./docsReader.ts";
import { ROLE_GUIDE, roleGuideHref, roleGuideSection } from "./roleGuide.ts";
import { ROLE_GUIDE_VI } from "./roleGuide.vi.ts";

const SECTIONS = ["tech_lead", "business_owner", "content_b2b", "other"];

test("the section follows what the person may do, the business owner marker first", () => {
  const f = (businessOwner, admin, contentWorker) => roleGuideSection({ businessOwner, admin, contentWorker });
  assert.equal(f(true, true, true), "business_owner");
  assert.equal(f(false, true, true), "tech_lead");
  assert.equal(f(false, false, true), "content_b2b");
  assert.equal(f(false, false, false), "other");
});

test("every anchor is the docs reader's slug of the heading it names, in both languages", () => {
  for (const doc of [ROLE_GUIDE, ROLE_GUIDE_VI]) {
    assert.deepEqual(Object.keys(doc.anchors).sort(), [...SECTIONS].sort());
    for (const s of SECTIONS) assert.equal(doc.anchors[s], slugify(doc.headings[s]), `${doc.path} ${s}`);
  }
});

test("the English link opens the guide in the reader at the role's heading", () => {
  assert.equal(
    roleGuideHref(ROLE_GUIDE, "tech_lead"),
    "/admin/docs?path=docs%2Fguides%2Froles-who-does-what.md#doc-tech-lead-admin",
  );
  assert.equal(
    roleGuideHref(ROLE_GUIDE, "content_b2b"),
    "/admin/docs?path=docs%2Fguides%2Froles-who-does-what.md#doc-content--b2b-staff-member",
  );
});

test("the Vietnamese link opens the .vi.md copy at its own heading, URL-encoded", () => {
  const href = roleGuideHref(ROLE_GUIDE_VI, "business_owner");
  assert.ok(href.startsWith("/admin/docs?path=docs%2Fguides%2Froles-who-does-what.vi.md#doc-"));
  assert.equal(decodeURIComponent(href.split("#doc-")[1]), ROLE_GUIDE_VI.anchors.business_owner);
});
