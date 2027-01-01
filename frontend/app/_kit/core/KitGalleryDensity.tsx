// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitGalleryDensity.tsx
// AA-1295 — the gallery entry "density": the DensitySwitch over a table that follows the density and one with an explicit
// `compact`, which does not move. The switch sets `data-density` on the demo box only, so the gallery shows the same
// picture whatever the person chose for the app. The compact look is the state `density-compact` of the pixel baselines.

import { useMemo, useState, type ReactNode } from "react";
import { DataTable, type ColumnDef } from "./DataTable";
import type { Density } from "./density";
import { DensitySwitch } from "./DensitySwitch";
import { GALLERY_MESSAGES } from "./kitGallery.messages";
import { GALLERY_DENSITY_MESSAGES } from "./kitGalleryDensity.messages";
import { DEMO_TRIPS, type DemoTrip } from "./kitGalleryTables";
import { StatusBadge } from "./primitives";
import { K, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

type EntryFrame = (p: { id: string; title: string; children: ReactNode }) => ReactNode;

// The demo is 280 px high in both densities (the comfortable one needs 264), so nothing below it moves on a switch. The
// entry sits just above the palette, whose dialogs are captured over the foot of the page: with this height their round
// corners stay over the plain gap between two entries. Another height can move the baseline `shortcuts-open`.
const MIN_HEIGHT = 280; // technical-constant: layout of the gallery demo

function DensityDemo() {
  const t = useT(GALLERY_DENSITY_MESSAGES);
  const tg = useT(GALLERY_MESSAGES);
  const [density, setDensity] = useState<Density>("comfortable");
  const columns = useMemo<ColumnDef<DemoTrip, unknown>[]>(() => [
    { id: "name", header: tg("colTrip"), accessorKey: "name" },
    { id: "days", header: tg("colDays"), accessorKey: "days" },
    { id: "status", header: tg("colStatus"), accessorKey: "status", cell: (c) => <StatusBadge status={c.row.original.status} /> },
  ], [tg]);
  const table = (id: string, caption: string, compact?: boolean) => (
    <div data-testid={id} style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
      <span style={{ fontSize: TYPE.small, color: K.muted }}>{caption}</span>
      <DataTable<DemoTrip> data={DEMO_TRIPS.slice(0, 3)} columns={columns} tableId={id} getRowId={(r) => r.id}
        searchable={false} caption={caption} compact={compact} />
    </div>
  );
  return (
    <div data-kit-gallery-state="density-compact" data-density={density} data-testid="kit-gallery-density"
      style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0, minHeight: MIN_HEIGHT }}>
      <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: SPACE.md }}>
        <DensitySwitch density={density} onChange={setDensity} testId="kit-gallery-density-switch" />
        <span style={{ fontSize: TYPE.small, color: K.muted }}>{t("hint")}</span>
      </div>
      <div style={{ display: "grid", gap: SPACE.lg, gridTemplateColumns: "repeat(auto-fit, minmax(min(320px, 100%), 1fr))" }}>
        {table("kit-gallery-density-follows", t("follows"))}
        {table("kit-gallery-density-fixed", t("fixed"), true)}
      </div>
    </div>
  );
}

export function DensityEntry({ Entry }: { Entry: EntryFrame }) {
  const t = useT(GALLERY_DENSITY_MESSAGES);
  return (
    <Entry id="density" title={t("title")}>
      <DensityDemo />
    </Entry>
  );
}
