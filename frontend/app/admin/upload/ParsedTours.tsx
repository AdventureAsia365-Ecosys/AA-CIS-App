"use client";
// app/admin/upload/ParsedTours.tsx — the tours of one file that Save writes (moved out of page.tsx, AA-1307). AA-1006: a
// kit DataTable; a click on a row shows that tour's source fields under the table.

import { ChevronDown, ChevronUp } from "lucide-react";
import React, { useState } from "react";
import { Badge, DataTable, K, SPACE, TYPE, space, useIsPhone, useT, type ColumnDef } from "../../_kit";
import { phoneCardColumns } from "@/lib/tableSort";
import type { TourPreview } from "./importFiles";
import { UP } from "./messages";

const DL_LABEL: React.CSSProperties = {
  fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase",
  letterSpacing: "0.12em", color: K.muted, marginBottom: SPACE["2xs"],
};
const DL_VAL: React.CSSProperties = {
  fontSize: TYPE.caption, color: K.body, lineHeight: 1.6, marginBottom: SPACE.sm,
};

function DetailField({ label, value }: { label: string; value: string | null | undefined }) {
  if (!value) return null;
  return (
    <div>
      <div style={DL_LABEL}>{label}</div>
      <div style={DL_VAL}>{value}</div>
    </div>
  );
}

export function ParsedTours({ tours }: { tours: TourPreview[] }) {
  const t = useT(UP);
  const [expanded, setExpanded] = useState<string | null>(null);
  const open = tours.find(x => x.tour_id === expanded) ?? null;
  const rows = tours.map((tour, i) => ({ tour, idx: i + 1 }));
  const text = (v: string | null | undefined) => v || "—";
  const isPhone = useIsPhone();
  return (
    <>
      <DataTable<{ tour: TourPreview; idx: number }>
        tableId="upload-parsed-ready"
        data={rows}
        getRowId={(r) => r.tour.tour_id}
        onRowClick={(r) => setExpanded((prev) => (prev === r.tour.tour_id ? null : r.tour.tour_id))}
        searchable={false}
        paginate={false}
        compact
        // On a phone the tour name is the card title (the row number stays first on a desktop).
        columns={phoneCardColumns<ColumnDef<{ tour: TourPreview; idx: number }, unknown>>([
          { id: "idx", header: "#", enableSorting: false, cell: ({ row }) => <span style={{ color: K.muted2 }}>{row.original.idx}</span> },
          { id: "name", header: t("colTourName"), enableSorting: false, cell: ({ row: { original: { tour } } }) => (
            <span style={{ fontWeight: 600, color: K.ink }}>
              {tour.src_name || "—"}
              {(tour.jev_notes ?? []).map(n => (
                <span key={n} style={{ display: "block", fontSize: TYPE.caption, fontWeight: 400, color: K.amber, marginTop: SPACE["2xs"] }}>{n}</span>
              ))}
            </span>
          ) },
          { id: "country", header: t("colCountry"), enableSorting: false, cell: ({ row }) => text(row.original.tour.country) },
          { id: "duration", header: t("colDuration"), enableSorting: false, cell: ({ row }) => text(row.original.tour.duration) },
          { id: "price", header: t("colPrice"), enableSorting: false, cell: ({ row }) => text(row.original.tour.price_raw) },
          { id: "group", header: t("colGroupSize"), enableSorting: false, cell: ({ row }) => text(row.original.tour.group_size) },
          { id: "period", header: t("colPeriod"), enableSorting: false, cell: ({ row }) => text(row.original.tour.period) },
          { id: "provider", header: t("colProvider"), enableSorting: false, cell: ({ row }) => text(row.original.tour.provider) },
          { id: "sku", header: t("colSku"), enableSorting: false, cell: ({ row }) => text(row.original.tour.sku) },
          { id: "status", header: t("colStatus"), enableSorting: false, cell: ({ row }) => (
            <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm }}>
              <Badge tone="success">{t("ready")}</Badge>
              {expanded === row.original.tour.tour_id
                ? <ChevronUp size={13} style={{ color: K.muted2 }} />
                : <ChevronDown size={13} style={{ color: K.muted2 }} />}
            </div>
          ) },
        ], "name", isPhone)}
      />
      {open && <TourDetail tour={open} />}
    </>
  );
}

function TourDetail({ tour }: { tour: TourPreview }) {
  const t = useT(UP);
  const itinPreview = tour.src_itineraries
    ? (tour.src_itineraries.length > 200
        ? tour.src_itineraries.slice(0, 200) + "..."
        : tour.src_itineraries)
    : null;
  return (
    <div style={{ padding: `${SPACE.lg} ${space(5)} ${SPACE.lg}`, background: K.bg, borderTop: `1px solid ${K.line}`, borderBottom: `1px solid ${K.line}` }}>
      <div style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink, marginBottom: SPACE.sm }}>{tour.src_name || "—"}</div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 260px), 1fr))", gap: `0 ${SPACE["2xl"]}` }}>
        <div>
          <DetailField label={t("fSubtitle")}    value={tour.src_subtitle} />
          <DetailField label={t("fSummary")}     value={tour.src_summary} />
          <DetailField label={t("fDescription")} value={tour.src_description} />
          <DetailField label={t("fBestTime")}    value={tour.best_time_to_go} />
          <DetailField label={t("fFeature")}     value={tour.feature} />
        </div>
        <div>
          <DetailField label={t("fHighlights")} value={tour.src_highlights} />
          <DetailField label={t("fActivities")} value={tour.activities} />
          <DetailField label={t("fIncludes")}   value={tour.inclusions} />
          <DetailField label={t("fExcludes")}   value={tour.exclusions} />
          <DetailField label={t("fItinerary")}  value={itinPreview} />
          <DetailField label={t("fLinks")}      value={tour.links} />
        </div>
      </div>
    </div>
  );
}
