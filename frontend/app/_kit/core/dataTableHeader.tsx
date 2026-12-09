// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/dataTableHeader.tsx
// AA-1230 (S300 UI audit P1-07, axe empty-table-header) — the words of a DataTable column header. A column whose
// header is "" or blank (an actions column) gets a visually hidden "Actions" (kit message actionsColumn), a column
// with no header at all its id, so no <th> is ever empty for a screen reader. The column menu and the phone card use
// the same words (columnLabel).

import type { CSSProperties, ReactNode } from "react";

/** Visually hidden, read by a screen reader. */
const SR_ONLY: CSSProperties = {
  position: "absolute", width: 1, height: 1, padding: 0, margin: 0, overflow: "hidden", clip: "rect(0, 0, 0, 0)",
  whiteSpace: "nowrap", border: 0,
};

/** The words of a column: its string header; a blank header (an actions column) reads `actionsWord`; else its id. */
export function columnLabel(header: unknown, id: string, actionsWord: string): string {
  if (typeof header !== "string") return id;
  return header.trim() ? header : actionsWord;
}

/** A header with nothing to show: none at all, or a blank string. */
export function isBlankHeader(header: unknown): boolean {
  return header === undefined || (typeof header === "string" && !header.trim());
}

/** The content of a <th>: the rendered header, or the hidden words when the header is blank. */
export function HeaderContent({ header, id, actionsWord, render }: {
  header: unknown; id: string; actionsWord: string; render: () => ReactNode;
}) {
  if (!isBlankHeader(header)) return <>{render()}</>;
  return <span style={SR_ONLY}>{columnLabel(header, id, actionsWord)}</span>;
}
