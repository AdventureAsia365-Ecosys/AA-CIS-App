// frontend/lib/telemetryNoise.test.mjs
// AA-1008 — which console lines the visual and smoke runs ignore as "the error report did not reach Sentry".
// Run: node --test --experimental-strip-types --no-warnings lib/telemetryNoise.test.mjs (npm run test:unit).
// Hosts and keys are invented.
import assert from "node:assert/strict";
import { test } from "node:test";

import { isTelemetryNoise } from "../../tests/e2e/helpers/telemetryNoise.ts";

const INGEST = "https://o1.ingest.us.sentry.io/api/2/envelope/?sentry_key=k";
const APP = "https://admin.example.test";
const cors = (url) => `Access to fetch at '${url}' from origin '${APP}' has been blocked by CORS policy: No header.`;

test("a report Sentry did not take is ignored, in both lines the browser logs", () => {
  assert.equal(isTelemetryNoise(cors(INGEST), `${APP}/admin/upload`), true);
  assert.equal(isTelemetryNoise("Failed to load resource: net::ERR_FAILED", INGEST), true);
  assert.equal(isTelemetryNoise("Failed to load resource: net::ERR_FAILED", "https://o1.ingest.sentry.io/api/2/"), true);
});

test("the app's own failures still count", () => {
  assert.equal(isTelemetryNoise(cors(`${APP}/api/x`), INGEST), false);
  assert.equal(isTelemetryNoise("Failed to load resource: the server responded with a status of 500 ()", `${APP}/api/x`), false);
  assert.equal(isTelemetryNoise("Failed to load resource: net::ERR_FAILED", undefined), false);
  assert.equal(isTelemetryNoise(`TypeError: x is undefined (${INGEST})`, INGEST), false);
});

test("a CSP refusal of Sentry and a look-alike host still count", () => {
  assert.equal(isTelemetryNoise(`Refused to connect to '${INGEST}' because it violates the Content Security Policy`, INGEST), false);
  assert.equal(isTelemetryNoise("Failed to load resource: net::ERR_FAILED", "https://o1.ingest.us.sentry.io.example.test/"), false);
  assert.equal(isTelemetryNoise("Failed to load resource: net::ERR_FAILED", "http://o1.ingest.us.sentry.io/api/2/"), false);
});
