"use client";
// app/admin/review/AssignControls.tsx — AA-1368. The Review Queue toolbar's reviewer controls: the reviewer filter
// (all, assigned to me, unassigned, and for the pending status late / due today: lib/reviewPolicy.ts) and the
// "Assign unassigned" button, shown only where the view can hold unassigned pending rows.

import { UserCheck } from "lucide-react";
import type { CSSProperties } from "react";
import { Button, Select, useT } from "../../_kit";
import { assignFiltersFor, canAssignUnassigned } from "@/lib/reviewPolicy";
import { A } from "./assign.messages";

const LABEL = { all: "filterAll", me: "filterMe", none: "filterNone", late: "filterLate", today: "filterToday" } as const;

export function AssignControls({ status, value, onChange, canAct, onAssignUnassigned, selectStyle }: {
  status: string;
  value: string;
  onChange: (v: string) => void;
  canAct: boolean;
  onAssignUnassigned: () => void;
  selectStyle: CSSProperties;
}) {
  const t = useT(A);
  return (
    <>
      <Select value={value} onChange={(e) => onChange(e.target.value)} style={selectStyle} aria-label={t("filterAria")}>
        {assignFiltersFor(status).map((v) => (
          <option key={v} value={v}>{t(LABEL[v as keyof typeof LABEL])}</option>
        ))}
      </Select>
      {canAct && canAssignUnassigned(status, value) && (
        <Button variant="ghost" size="sm" title={t("assignUnassignedTitle")} onClick={onAssignUnassigned}>
          <UserCheck size={12} /> {t("assignUnassigned")}
        </Button>
      )}
    </>
  );
}
