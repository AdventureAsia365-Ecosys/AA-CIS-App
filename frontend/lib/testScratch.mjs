// lib/testScratch.mjs — a scratch folder for the tests that compile kit files and import the result. It sits inside
// frontend/, so `react` resolves, and under test-results/, which git and the kit copy check skip: a scratch folder at the
// top of frontend/ made that check read files another test was deleting when the whole suite ran at once.

import { mkdirSync, mkdtempSync } from "node:fs";
import { join } from "node:path";

export function scratchDir(frontend, prefix) {
  const parent = join(frontend, "test-results");
  mkdirSync(parent, { recursive: true });
  return mkdtempSync(join(parent, prefix));
}
