// frontend/lib/roleTabs.test.mjs
// AA-1431 — standard roles, each role sees only its tabs (lib/roleTabs.ts, lib/rbac.ts, lib/roleTabsEditor.ts):
//   1. every navigation entry is a tab except Today, the person's Security page and the hidden slot; ids are unique;
//   2. tabOf maps sub-pages to their tab (the longest route wins) and pages outside the menu to none;
//   3. the tabs narrow canSeePage / canSeeNavItem, never widen; null tabs narrow nothing; admin is never narrowed by
//      the matrix the setting stores (tabsForRole);
//   4. hiddenByTabs: the page the capabilities open and the tabs hide (the proxy's not-allowed page), and the
//      not-allowed page itself is open to every staff role and is never a tab;
//   5. the cis_tabs cookie round trip ("*" = no narrowing, a missing cookie narrows nothing, unknown ids dropped);
//   6. the session hint wins over the cookie once the API answers (null included);
//   7. the editor: rows in menu order, locked boxes for pages the permissions do not open, the PUT body drops locked
//      boxes and carries the version;
//   8. the seed of the setting (backend api/core/role_tabs.py, compiled defaults) only lists tabs each role's
//      capabilities open, never admin;
//   9. AA-1110: the business owner's session carries an admin list (the API puts it there): the hidden technical pages
//      leave her menu and refuse a direct link, the rest stays; the seed hides eight known tabs;
//  10. AA-1110: Ecosystem status shows an address the server sends only through PageLink (a page outside the person's
//      menu gets no link).

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { ADMIN_IA } from "./adminIa.ts";
import { NOT_ALLOWED_PAGE, STAFF_ROLES, canSeeNavItem, canSeePage, hiddenByTabs } from "./rbac.ts";
import {
  TAB_IDS, itemTabShown, parseTabsCookie, tabIdOf, tabOf, tabShown, tabsCookieValue, tabsForRole,
} from "./roleTabs.ts";
import { capsOpenTab, roleTabsBody, tabRows, tabsChanged, toggleTab } from "./roleTabsEditor.ts";
import { sessionTabs } from "./sessionAccess.ts";

const ITEMS = ADMIN_IA.flatMap((g) => g.items);

test("1. every menu entry is a tab but Today, Security, the pages that follow a tab and the hidden slot; ids unique", () => {
  const untabbed = ITEMS.filter((i) => tabIdOf(i) === null).map((i) => i.href).sort();
  const hidden = ITEMS.filter((i) => i.hidden).map((i) => i.href);
  const following = ITEMS.filter((i) => i.withTab).map((i) => i.href);   // AA-1316: shows with another page's tab
  assert.deepEqual(untabbed, ["/admin/today", "/security", ...following, ...hidden].sort());
  assert.equal(new Set(TAB_IDS).size, TAB_IDS.length);
  assert.ok(TAB_IDS.includes("review") && TAB_IDS.includes("platform/staff") && TAB_IDS.includes("booking/b2b-desk"));
  assert.ok(TAB_IDS.includes("booking"), "the Booking admin entry (href /) is the tab 'booking'");
});

test("2. tabOf: sub-pages belong to their tab, the longest route wins, pages outside the menu to none", () => {
  assert.equal(tabOf("/admin/review"), "review");
  assert.equal(tabOf("/admin/review/abc-123"), "review");
  assert.equal(tabOf("/admin/places/cards/7"), "places/cards");
  assert.equal(tabOf("/admin/places"), "places");
  assert.equal(tabOf("/admin/upload/reconcile"), "upload/reconcile");
  assert.equal(tabOf("/admin/tenants/view-as"), "tenants");
  assert.equal(tabOf("/admin/today"), null);
  assert.equal(tabOf("/admin/notifications"), null);
  assert.equal(tabOf(NOT_ALLOWED_PAGE), null);
  assert.equal(tabOf("/admin/reviewers"), null, "a sibling path is never a sub-page");
});

test("3. the tabs narrow, never widen; null narrows nothing", () => {
  const tabs = ["review", "master-content"];
  assert.equal(canSeePage("content", "/admin/review", tabs), true);
  assert.equal(canSeePage("content", "/admin/photos", tabs), false);
  assert.equal(canSeePage("content", "/admin/photos", null), true);
  assert.equal(canSeePage("content", "/admin/today", tabs), true, "Today is never a tab");
  assert.equal(canSeePage("content", "/admin/jobs", ["jobs"]), false, "a listed tab the capabilities do not open");
  assert.equal(canSeePage({ role: "content", capabilities: [], tabs }, "/admin/photos"), false, "a session's own tabs");
  assert.equal(canSeePage({ role: "content", tabs: null }, "/admin/photos"), true);
  const security = ITEMS.find((i) => i.personal);
  assert.equal(canSeeNavItem("content", security, []), true, "the person's Security page always shows");
  const b2b = ITEMS.find((i) => i.external && i.href === "/b2b-desk");
  assert.equal(canSeeNavItem("finance", b2b, null), true);
  assert.equal(canSeeNavItem("finance", b2b, ["booking"]), false);
  assert.equal(canSeeNavItem("finance", b2b, ["booking/b2b-desk"]), true);
  assert.equal(itemTabShown(["x"], { href: "https://elsewhere.example/b2b-desk", external: true }), false);
  assert.equal(itemTabShown(["booking/b2b-desk"], { href: "https://elsewhere.example/b2b-desk", external: true,
    tab: "booking/b2b-desk" }), true);
  assert.equal(tabShown(undefined, "/admin/jobs"), true);
  const matrix = { content: ["review"], admin: ["review"] };
  assert.deepEqual(tabsForRole(matrix, "content"), ["review"]);
  assert.equal(tabsForRole(matrix, "support"), null, "a role the matrix does not list is not narrowed");
  assert.deepEqual(tabsForRole({ content: ["review", "nope"] }, "content"), ["review"], "unknown ids dropped");
  assert.equal(tabsForRole(null, "content"), null);
});

test("4. hiddenByTabs and the not-allowed page", () => {
  const s = { role: "content", tabs: ["review"] };
  assert.equal(hiddenByTabs(s, "/admin/photos"), true);
  assert.equal(hiddenByTabs(s, "/admin/review"), false);
  assert.equal(hiddenByTabs(s, "/admin/jobs"), false, "a page the capabilities refuse is not a tab matter");
  for (const role of STAFF_ROLES) {
    assert.equal(canSeePage({ role, tabs: [] }, NOT_ALLOWED_PAGE), true, role);
  }
});

test("5. the cis_tabs cookie", () => {
  assert.equal(tabsCookieValue(null), "*");
  assert.equal(parseTabsCookie("*"), null);
  assert.equal(parseTabsCookie(null), null);
  assert.deepEqual(parseTabsCookie(""), []);
  assert.deepEqual(parseTabsCookie(tabsCookieValue(["review", "places/cards"])), ["review", "places/cards"]);
  assert.deepEqual(parseTabsCookie(encodeURIComponent("review,places/cards,nope")), ["review", "places/cards"]);
});

test("6. the session hint wins over the cookie once it answers", () => {
  assert.deepEqual(sessionTabs(undefined, ["review"]), ["review"]);
  assert.deepEqual(sessionTabs({ role: "content", read_only: false, reason: null }, ["review"]), ["review"],
    "an older API without tabs");
  assert.equal(sessionTabs({ role: "admin", read_only: false, reason: null, tabs: null }, ["review"]), null);
  assert.deepEqual(sessionTabs({ role: "content", read_only: false, reason: null, tabs: ["photos"] }, null),
    ["photos"]);
});

test("7. the editor helpers", () => {
  const view = { tabs: [...TAB_IDS], roles: ["content", "support"], matrix: { content: ["review"], support: [] },
    defaults: { content: ["review"], support: ["tenants"] }, version: 3, stored: true, available: true,
    can_edit: true };
  const rows = tabRows(view);
  assert.deepEqual(rows.map((r) => r.id), [...TAB_IDS]);
  assert.equal(rows.find((r) => r.id === "review").group, "AA Catalogue");
  assert.equal(capsOpenTab("content", "review"), true);
  assert.equal(capsOpenTab("content", "jobs"), false);
  assert.equal(capsOpenTab("support", "tenants"), true);
  const draft = toggleTab(toggleTab(view.matrix, "content", "photos"), "content", "jobs");
  assert.equal(tabsChanged(draft, view.matrix, view.roles), true);
  assert.equal(tabsChanged({ content: ["review"], support: [] }, view.matrix, view.roles), false);
  assert.deepEqual(roleTabsBody(view, draft), { tabs: { content: ["review", "photos"], support: [] }, base_version: 3 });
});

test("8. the seed only lists tabs the role's capabilities open, never admin", () => {
  const compiled = JSON.parse(readFileSync(new URL("../../shared/settings/compiled_defaults.json", import.meta.url)));
  const def = compiled.definitions.find((d) => d.key === "cis.platform.role_tabs");
  assert.ok(def, "the setting is compiled");
  assert.equal("admin" in def.default_value, false);
  // AA-1309: Content Trace is part of Content quality now. The compiled default is a migration's and still names the old
  // tab, which the menu ignores (tabsForRole) and the API drops (role_tabs.RETIRED_TABS).
  const retired = ["tenant-qa/trace", "platform/apps"];   // AA-1300: App health, a drawer of the overview tab
  for (const tab of retired) assert.equal(TAB_IDS.includes(tab), false, tab);
  for (const [role, tabs] of Object.entries(def.default_value)) {
    for (const tab of tabs.filter((x) => !retired.includes(x))) {
      assert.ok(TAB_IDS.includes(tab), `${role}: ${tab} is a tab`);
      assert.ok(capsOpenTab(role, tab), `${role}: ${tab} is opened by the role's capabilities`);
    }
  }
});

test("9. the business owner's admin list hides the technical pages", () => {
  const compiled = JSON.parse(readFileSync(new URL("../../shared/settings/compiled_defaults.json", import.meta.url)));
  const hidden = compiled.definitions.find((d) => d.key === "cis.platform.business_owner_hidden_tabs").default_value;
  assert.equal(hidden.length, 8);
  assert.deepEqual(hidden.filter((t) => !TAB_IDS.includes(t)), []);
  const tabs = tabsForRole({ content: ["review"], admin: TAB_IDS.filter((t) => !hidden.includes(t)) }, "admin");
  for (const item of ITEMS) {
    const id = tabIdOf(item);
    if (id !== null) assert.equal(itemTabShown(tabs, item), !hidden.includes(id), id);
  }
  assert.equal(tabShown(tabs, "/admin/jobs"), false);
  assert.equal(tabShown(tabs, "/admin/platform/staff"), true);
  assert.equal(tabShown(tabs, "/admin/platform/settings"), true);
  assert.equal(tabsForRole({ content: ["review"] }, "admin"), null, "every other administrator sees every page");
});

test("10. Ecosystem status links an address of the server through PageLink", () => {
  const dir = new URL("../app/admin/overview/_status/", import.meta.url);
  const bare = readdirSync(dir).filter((f) => f.endsWith(".tsx") && /<Link\b[^>]*\bhref=\{/.test(readFileSync(new URL(f, dir), "utf8")));
  assert.deepEqual(bare, []);
});
