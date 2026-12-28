"use client";
// app/admin/_components/useUnsavedParts.ts — AA-1484: an editor whose typed text lives in its parts (a tab, a form in a
// drawer, a table row) learns which of them hold something that is not saved, to ask with the kit's useUnsavedClose.
//
// The editor: `const { parts, report } = useUnsavedParts(); useUnsavedClose(parts.size > 0);`, and hands `report` down.
// A part: `useReportUnsaved(report, "label", typed)`. A part that leaves the page holds nothing any more.

import { useCallback, useLayoutEffect, useState } from "react";

export type ReportUnsaved = (part: string, unsaved: boolean) => void;

export function useUnsavedParts(): { parts: ReadonlySet<string>; report: ReportUnsaved } {
  const [parts, setParts] = useState<ReadonlySet<string>>(() => new Set());
  const report = useCallback<ReportUnsaved>((part, unsaved) => setParts((s) => {
    if (s.has(part) === unsaved) return s;
    const next = new Set(s);
    if (unsaved) next.add(part); else next.delete(part);
    return next;
  }), []);
  return { parts, report };
}

/** A layout effect, so an Escape right after a key already asks. */
export function useReportUnsaved(report: ReportUnsaved | undefined, part: string, unsaved: boolean) {
  useLayoutEffect(() => {
    if (!report || !unsaved) return;
    report(part, true);
    return () => report(part, false);
  }, [report, part, unsaved]);
}
