// app/admin/upload/importStore.ts — AA-1488: which import jobs this browser tab started, so a reload finds them again.
// Names and ids only: the rows of a file, with the supplier's prices, stay on the server.

import type { ImportFile } from "./importFiles";
import type { MatchPair } from "./reviewRows";

const KEY = "aa.import-tours.jobs";

/** A check of a file that already has a preview: its job, with the tabs and the match list it reads. */
export interface NextPreview { previewJob: string; tabs?: string[]; matches?: MatchPair[] }

export interface KeptImport {
  id: string;
  name: string;
  size: number;
  s3Key: string;
  tabs?: string[];
  matches?: MatchPair[];
  previewJob?: string;
  next?: NextPreview;      // the last good preview stays until this one is there
  saveJob?: string;
  reviewed?: boolean;      // its Duplicate Review was closed
}

export function keptImports(): KeptImport[] {
  try {
    const kept: unknown = JSON.parse(window.sessionStorage.getItem(KEY) ?? "[]");
    return Array.isArray(kept) ? kept.filter((k) => k?.id && k?.s3Key && (k?.previewJob || k?.saveJob)) : [];
  } catch {
    return [];
  }
}

function write(kept: KeptImport[]) {
  try { window.sessionStorage.setItem(KEY, JSON.stringify(kept)); } catch { /* a private window: no way back after a reload */ }
}

export function keepImport(f: ImportFile, change: Partial<KeptImport>) {
  const kept = keptImports();
  const before = kept.find((k) => k.id === f.id)
    ?? { id: f.id, name: f.file.name, size: f.file.size, s3Key: f.s3Key ?? "", tabs: f.tabs, matches: f.matches };
  write([...kept.filter((k) => k.id !== f.id), { ...before, ...change }]);
}

/** The next preview of a file is there and takes the place of the last one, or (`good` false) it ended without an answer. */
export function endNextPreview(id: string, previewJob: string, good: boolean) {
  write(keptImports().map((k) => {
    if (k.id !== id || k.next?.previewJob !== previewJob) return k;
    const { next, ...last } = k;
    return good ? { ...last, previewJob, tabs: next.tabs, matches: next.matches } : last;
  }));
}

export const forgetImport = (id: string) => write(keptImports().filter((k) => k.id !== id));
export const forgetImports = () => write([]);

export function markReviewed(saveJobs: string[]) {
  write(keptImports().map((k) => (k.saveJob && saveJobs.includes(k.saveJob) ? { ...k, reviewed: true } : k)));
}

/** The card of a kept import while its job is asked for: a save when one was started, else the preview. */
export function restoredFile(k: KeptImport): ImportFile {
  return { id: k.id, file: { name: k.name, size: k.size }, status: k.saveJob ? "committing" : "parsing", s3Key: k.s3Key,
    tabs: k.tabs, matches: k.matches, expanded: false };
}
