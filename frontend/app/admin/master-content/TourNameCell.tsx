"use client";
// app/admin/master-content/TourNameCell.tsx — the Tour Name cell of the Master content table: the tour name and
// (AA-1436) the link to the tour's one page, the workspace. The link stops the click so the row click still opens
// the drawer.

import { K, serif, TYPE, useT } from "../../_kit";
import { workspaceHref } from "@/lib/tourWorkspace";
import { M } from "./messages";

export function TourNameCell({ name, tourId, trashed }: { name: string; tourId: string | null; trashed: boolean }) {
  const t = useT(M);
  return (
    <div style={{ minWidth: 0 }}>
      <span style={{ fontWeight: 600, color: K.ink, fontFamily: serif, opacity: trashed ? 0.7 : 1 }}>{name}</span>
      {tourId && (
        <div><a href={workspaceHref(tourId)} onClick={(e) => e.stopPropagation()} data-testid="tour-workspace-link"
          style={{ fontSize: TYPE.caption, color: K.accentDeep }}>{t("openWorkspace")}</a></div>
      )}
    </div>
  );
}
