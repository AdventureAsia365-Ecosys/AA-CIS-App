// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/dataTablePager.tsx
// AA-1236 — the DataTable footer, moved out of DataTable.tsx (AA-1097 size ratchet): "1–25 of 120", the named
// page-size select (AA-1131, `data-kit-page-size`, the 3:1 input border of S308 v2) and the previous / next buttons.
// The toolbar button look is shared with the DataTable toolbar.

import { ChevronLeft, ChevronRight } from "lucide-react";
import type { CSSProperties } from "react";
import { pageSizeChoices } from "./dataTableView";
import { K, TYPE, RADIUS, sans, SPACE } from "./tokens";

export const toolbarBtn: CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  gap: 6,
  padding: "7px 12px",
  borderRadius: RADIUS.pill,
  border: `1px solid ${K.line}`,
  background: K.card,
  color: K.ink3,
  fontSize: TYPE.caption,
  fontWeight: 600,
  cursor: "pointer",
  fontFamily: sans,
};

export function DataTablePager({ rangeText, pageText, pageSize, pageSizeOptions, perPage, labels, onPageSize, canPrev,
  canNext, onPrev, onNext }: {
  rangeText: string;
  pageText: string;
  pageSize: number;
  pageSizeOptions: number[];
  perPage: (n: number) => string;
  labels: { rowsPerPage: string; previous: string; next: string };
  onPageSize: (n: number) => void;
  canPrev: boolean;
  canNext: boolean;
  onPrev: () => void;
  onNext: () => void;
}) {
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: SPACE.md,
        marginTop: SPACE.md,
        flexWrap: "wrap",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 10, fontSize: TYPE.caption, color: K.muted }}>
        <span>{rangeText}</span>
        <select
          aria-label={labels.rowsPerPage} data-kit-page-size=""
          value={pageSize}
          onChange={(e) => onPageSize(Number(e.target.value))}
          style={{ padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: RADIUS.sm, border: `1px solid ${K.borderInput}`,
            fontSize: TYPE.caption, fontFamily: sans, color: K.ink3, cursor: "pointer" }}
        >
          {pageSizeChoices(pageSizeOptions, pageSize).map((n) => (
            <option key={n} value={n}>
              {perPage(n)}
            </option>
          ))}
        </select>
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
        <button
          style={{ ...toolbarBtn, padding: "6px 10px", opacity: canPrev ? 1 : 0.4 }}
          onClick={onPrev}
          disabled={!canPrev}
          aria-label={labels.previous}
        >
          <ChevronLeft size={14} />
        </button>
        <span style={{ fontSize: TYPE.caption, color: K.muted, minWidth: 70, textAlign: "center" }}>{pageText}</span>
        <button
          style={{ ...toolbarBtn, padding: "6px 10px", opacity: canNext ? 1 : 0.4 }}
          onClick={onNext}
          disabled={!canNext}
          aria-label={labels.next}
        >
          <ChevronRight size={14} />
        </button>
      </div>
    </div>
  );
}
