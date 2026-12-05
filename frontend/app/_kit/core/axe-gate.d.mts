// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/axe-gate.d.mts — types of axe-gate.mjs for the TypeScript smoke specs that import it (AA-1201).

export interface AxeEntry {
  rule: string;
  impact?: string;
  hash: string;
  selector?: string;
}
export interface AxeRecord {
  page: string;
  entries: AxeEntry[];
}
export interface AxeBaseline {
  _about?: string;
  version: number;
  impacts: string[];
  pages: Record<string, AxeEntry[]>;
}
export interface AxeComparison {
  checked: number;
  regressions: (AxeEntry & { page: string })[];
  fixed: (AxeEntry & { page: string })[];
  unseeded: AxeRecord[];
  unchecked: string[];
  strict: boolean;
  /** --strict only: the findings of unseeded pages (they fail the check). */
  unseededFailures: (AxeEntry & { page: string })[];
}
/** The axe run options every smoke passes to AxeBuilder.options(): the WCAG A/AA tags + ancestry. */
export interface AxeRunOptions {
  ancestry: true;
  runOnly: { type: "tag"; values: string[] };
}
/** The part of an axe run (@axe-core/playwright `analyze()`) the gate reads. */
export interface AxeRunLike {
  violations?: {
    id: string;
    impact?: string | null;
    nodes?: { target: unknown; ancestry?: unknown; impact?: string | null }[];
  }[];
}

export const AXE_TAGS: string[];
export const GATED_IMPACTS: string[];
export const BASELINE_VERSION: number;
export const BASELINE_ABOUT: string;
export function axeRunOptions(): AxeRunOptions;
export function pageKey(urlOrPath: string, variant?: string): string;
export function normalizeSelector(target: unknown): string;
export function normalizeAncestry(ancestry: unknown): string;
export function nodeKeySource(node: { target?: unknown; ancestry?: unknown }): string;
export function selectorHash(selector: string): string;
export function entriesFromAxe(axeResults: AxeRunLike): AxeEntry[];
export function recordFileName(page: string): string;
export function writeAxeRecord(dir: string, page: string, axeResults: AxeRunLike): AxeRecord;
export function readResults(dir: string): Map<string, AxeEntry[]>;
export function emptyBaseline(): AxeBaseline;
export function readBaseline(path: string): AxeBaseline;
export function baselineText(baseline: AxeBaseline): string;
export function compare(
  baseline: AxeBaseline,
  results: Map<string, AxeEntry[]>,
  options?: { strict?: boolean },
): AxeComparison;
export function updatedBaseline(baseline: AxeBaseline, results: Map<string, AxeEntry[]>): AxeBaseline;
export function shrinkProblems(base: AxeBaseline, head: AxeBaseline): string[];
export function baselineCounts(baseline: AxeBaseline): {
  pages: number;
  clean: number;
  findings: number;
  perRule: Record<string, number>;
};
export function reportMarkdown(cmp: AxeComparison): string;
export function main(argv: string[]): number;
