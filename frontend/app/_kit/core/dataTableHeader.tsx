// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/dataTableHeader.tsx
// AA-1230 (S300 UI audit P1-07, axe empty-table-header) — the words of a DataTable column header. A column whose
// header is "" or blank (an actions column) gets a visually hidden "Actions" (kit message actionsColumn), a column
// with no header at all its id, so no <th> is ever empty for a screen reader. The column menu and the phone card use
// the same words (columnLabel).
//
// AA-1243 — the header cell (HeaderCell), with the sort on the keyboard. A sortable column whose header is a string
// draws its words and arrow in a <button>; a header that is a function may hold a button of its own (an InfoTip), so it
// is drawn as it is, followed by a small sort button named "Sort by ...". The one click handler stays on the <th>: a
// press on the button bubbles to it (one press = one toggle, Shift adds a second sort), a click beside the words still
// sorts, and a click on any other button of the header does not.

import { flexRender, type Header } from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import type { CSSProperties, MouseEvent, ReactNode } from "react";
import type { CellPadding } from "./density";
import { KIT_MESSAGES } from "./kit.messages";
import { K, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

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

/** The sort button has the look of the plain header text around it; the focus ring is the kit's (focus.css). */
const SORT_BUTTON: CSSProperties = {
  display: "inline-flex", alignItems: "center", gap: SPACE.xs, margin: 0, padding: 0, border: "none", borderRadius: 4,
  background: "transparent", font: "inherit", letterSpacing: "inherit", color: "inherit", whiteSpace: "inherit",
  cursor: "pointer",
};

/** The icon button after a function header: a 24 px target that does not make the row higher. */
const SORT_ICON_BUTTON: CSSProperties = {
  ...SORT_BUTTON, justifyContent: "center", minWidth: 24, minHeight: 24, marginBlock: `calc(-1 * ${SPACE.xs})`,
};

/** Does a click on `target` inside a sortable header sort? Not on another control of the header, nor on its tip. */
export function headerClickSorts(target: { closest(selector: string): Element | null }): boolean {
  const control = target.closest('button, [role="tooltip"]');
  return !control || control.hasAttribute("data-kit-sort");
}

type Sorted = false | "asc" | "desc";
const ARIA_SORT = { asc: "ascending", desc: "descending" } as const;

function SortArrow({ sorted, idle = false }: { sorted: Sorted; idle?: boolean }) {
  if (sorted === "asc") return <ArrowUp size={12} />;
  if (sorted === "desc") return <ArrowDown size={12} />;
  return idle ? <ArrowUpDown size={12} /> : null;
}

function HeaderWords<T>({ header, direction }: { header: Header<T, unknown>; direction: CSSProperties["flexDirection"] }) {
  const t = useT(KIT_MESSAGES);
  const { column } = header;
  const own = column.columnDef.header;
  const actionsWord = t("actionsColumn");
  const words = (
    <HeaderContent header={own} id={column.id} actionsWord={actionsWord} render={() => flexRender(own, header.getContext())} />
  );
  const sorted = column.getIsSorted();
  if (!column.getCanSort() || isBlankHeader(own)) return <>{words}<SortArrow sorted={sorted} /></>;
  if (typeof own === "string") {
    return (
      <button type="button" data-kit-sort="" style={{ ...SORT_BUTTON, flexDirection: direction }}>
        {words}<SortArrow sorted={sorted} />
      </button>
    );
  }
  return (
    <>
      {words}
      <button type="button" data-kit-sort="" aria-label={t("sortBy", columnLabel(own, column.id, actionsWord))}
        style={SORT_ICON_BUTTON}>
        <SortArrow sorted={sorted} idle />
      </button>
    </>
  );
}

/** One <th> of the column header row. */
export function HeaderCell<T>({ header, align, pad, position }: {
  header: Header<T, unknown>;
  align: "left" | "right";
  /** The table's cell padding (density.ts cellPadding). */
  pad: CellPadding;
  /** Sticky or not (the table decides). */
  position: CSSProperties;
}) {
  const canSort = header.column.getCanSort();
  const sorted = header.column.getIsSorted();
  const toggle = header.column.getToggleSortingHandler();
  const direction = align === "right" ? "row-reverse" : "row";
  const onClick = (e: MouseEvent<HTMLElement>) => {
    if (headerClickSorts(e.target as Element)) toggle?.(e);
  };
  return (
    <th
      aria-sort={sorted ? ARIA_SORT[sorted] : undefined}
      onClick={canSort ? onClick : undefined}
      style={{
        padding: `${pad.headY} ${pad.x}`,
        fontSize: TYPE.caption,
        // S308 v2: a sunken header band in sentence case (no upper case tracking).
        fontWeight: 600,
        color: K.muted,
        textAlign: align,
        background: K.surfaceSunken,
        borderBottom: `1px solid ${K.line}`,
        cursor: canSort ? "pointer" : "default",
        userSelect: "none",
        ...position,
        whiteSpace: "nowrap",
      }}
    >
      <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, flexDirection: direction }}>
        <HeaderWords header={header} direction={direction} />
      </span>
    </th>
  );
}
