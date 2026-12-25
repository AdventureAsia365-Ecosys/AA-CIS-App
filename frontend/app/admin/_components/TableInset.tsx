"use client";
// app/admin/_components/TableInset.tsx — AA-1006 follow-up (S263 F2): a kit DataTable inside a flush card
// (`Section padded={false}`) sits at the card's 20 px inset, the same as the header and filter rows: flush, its toolbar's
// Columns button touched the card border. Used by Import tours and by the ready list of Rewrite (AA-1307).

import type { ReactNode } from "react";
import { SPACE, space } from "../../_kit";

export function TableInset({ children }: { children: ReactNode }) {
  return <div data-testid="upload-table-inset" style={{ padding: `${SPACE.sm} ${space(5)} ${SPACE.lg}`, minWidth: 0 }}>{children}</div>;
}
