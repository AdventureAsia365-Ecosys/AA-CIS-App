// frontend/lib/signInReturn.test.mjs
// AA-1254 (root ADR 0025 decision 9: deep links survive sign-in) — lib/staffSession.ts signInReturnPath and
// loginNextFor, and the wiring that carries the page through the sealed OAuth transaction (lib/cognito.ts,
// lib/cognitoRoutes.ts, proxy.ts, app/login). Checks: only same-site /admin pages come back; every other value (another
// host, an API route, dot segments, encoded separators, control characters, an over-long value) falls back to the
// default landing (the retired dashboard, which the proxy sends to the role's landing page).
// Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { POST_LOGIN_PATH, loginNextFor, returnWithHash, signInHrefFor, signInReturnPath } from "./staffSession.ts";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const read = (rel) => readFileSync(join(FRONTEND, rel), "utf8");

test("an admin page asked for comes back with its query string", () => {
  assert.equal(signInReturnPath("/admin/today"), "/admin/today");
  assert.equal(signInReturnPath("/admin/review?policy=none&tour_id=t-1"), "/admin/review?policy=none&tour_id=t-1");
  assert.equal(signInReturnPath("/admin/platform/settings?app=cis&key=cis.today.sla_hours_review_waiting"),
    "/admin/platform/settings?app=cis&key=cis.today.sla_hours_review_waiting");
});

test("anything else lands on the default", () => {
  for (const bad of [null, undefined, "", "https://evil.example/admin", "//evil.example/admin/x", "/\\evil",
    "/api/admin/my-work/summary", "/login", "/security", "/admin/../api/auth/refresh", "/admin/./x/..",
    "/admin/%2e%2e/api", "/admin%2fx", "/admin/x%5cy", "/admin/x\u0000", "/admins", `/admin/${"a".repeat(2100)}`]) {
    assert.equal(signInReturnPath(bad), POST_LOGIN_PATH, String(bad).slice(0, 40));
  }
});

test("S309 UAT F9: a docs reader link keeps its page (an encoded / in the query is a value) and its heading", () => {
  const docs = "/admin/docs?path=docs%2Fguides%2Froles-who-does-what.md&lang=en";
  assert.equal(signInReturnPath(docs), docs);
  assert.equal(loginNextFor("/admin/docs", "?path=docs%2Fguides%2Froles-who-does-what.md&lang=en"), docs);
  assert.equal(signInReturnPath(`${docs}#doc-tech-lead-admin`), `${docs}#doc-tech-lead-admin`);
  // the path itself still may not carry dot segments or encoded separators, whatever the query holds
  for (const bad of ["/admin/%2e%2e/api?x=1", "/admin%2fapi?path=a%2Fb", "/admin/../api?path=a%2Fb",
    "/admin/x/..#doc-a"]) {
    assert.equal(signInReturnPath(bad), POST_LOGIN_PATH, bad);
  }
  // the sign-in page adds its own heading hash (the proxy never sees it), only a heading and only once
  assert.equal(returnWithHash(docs, "#doc-tech-lead-admin"), `${docs}#doc-tech-lead-admin`);
  assert.equal(returnWithHash(docs, "#doc-tech-lead-qu%E1%BA%A3n-tr%E1%BB%8B"), `${docs}#doc-tech-lead-qu%E1%BA%A3n-tr%E1%BB%8B`);
  for (const hash of ["", null, "#", "#a b", "#<x>", `#${"a".repeat(300)}`]) assert.equal(returnWithHash(docs, hash), docs);
  assert.equal(returnWithHash(POST_LOGIN_PATH, "#doc-a"), POST_LOGIN_PATH);
  assert.equal(returnWithHash(`${docs}#doc-a`, "#doc-b"), `${docs}#doc-a`);
  assert.equal(signInHrefFor(POST_LOGIN_PATH), "/api/auth/signin/cognito");
  assert.equal(signInHrefFor(`${docs}#doc-a`),
    `/api/auth/signin/cognito?next=${encodeURIComponent(`${docs}#doc-a`)}`.replace(/%20/g, "+"));
});

test("the proxy's next value: none for the default landing", () => {
  assert.equal(loginNextFor("/admin/today", ""), "/admin/today");
  assert.equal(loginNextFor("/admin/review", "?tour_id=t-1"), "/admin/review?tour_id=t-1");
  assert.equal(loginNextFor("/admin", ""), null);
  assert.equal(loginNextFor("/admin/dashboard", ""), null);
  assert.equal(loginNextFor("/login", ""), null);
});

test("wiring: proxy → /login?next → sign-in start → sealed transaction → callback", () => {
  const proxy = read("proxy.ts");
  assert.match(proxy, /loginNextFor\(request\.nextUrl\.pathname, request\.nextUrl\.search\)/);
  const login = read("app/login/page.tsx");
  assert.match(login, /signInReturnPath\(typeof params\.next === "string"/);
  const routes = read("lib/cognitoRoutes.ts");
  assert.match(routes, /const returnTo = next \? signInReturnPath\(next\) : undefined;/);
  assert.match(routes, /new URL\(signInReturnPath\(tokens\.returnTo\), origin\)/, "re-checked at the callback");
  const cognito = read("lib/cognito.ts");
  assert.match(cognito, /if \(purpose === "signin" && returnTo\) tx\.r = returnTo\.slice\(0, 2048\);/);
  assert.match(cognito, /hasTxReturn\(o\)/, "a forged transaction with a non-string return is refused");
  assert.match(read("app/login/LoginForm.tsx"), /window\.location\.href = returnTo;/, "the form lands on returnTo");
});

test("My work redirects to Today with its query string (307)", () => {
  assert.match(read("next.config.ts"),
    /\{ source: "\/admin\/my-work", destination: "\/admin\/today", permanent: false \}/);
});
