"use client";
// app/admin/upload/ParsedTours.tsx — the tours of one file that Save writes (moved out of page.tsx, AA-1307). AA-1006: a
// kit DataTable; a click on a row shows that tour's source fields under the table.

import { ChevronDown, ChevronUp } from "lucide-react";
import React, { useState } from "react";
import { Badge, DataTable, Fact, FactList, K, SPACE, TYPE, space, useIsPhone, useT, type ColumnDef } from "../../_kit";
import { phoneCardColumns } from "@/lib/tableSort";
import type { TourPreview } from "./importFiles";
import { UP } from "./messages";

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
  // An empty field is left out: the preview shows what the file holds.
  const facts: [string, string | null | undefined][] = [
    [t("fSubtitle"), tour.src_subtitle], [t("fHighlights"), tour.src_highlights],
    [t("fSummary"), tour.src_summary], [t("fActivities"), tour.activities],
    [t("fDescription"), tour.src_description], [t("fIncludes"), tour.inclusions],
    [t("fBestTime"), tour.best_time_to_go], [t("fExcludes"), tour.exclusions],
    [t("fFeature"), tour.feature], [t("fItinerary"), itinPreview], [t("fLinks"), tour.links],
  ];
  return (
    <div style={{ padding: `${SPACE.lg} ${space(5)} ${SPACE.lg}`, background: K.bg, borderTop: `1px solid ${K.line}`, borderBottom: `1px solid ${K.line}` }}>
      <div style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink, marginBottom: SPACE.sm }}>{tour.src_name || "—"}</div>
      <FactList minColumn={260}>
        {facts.map(([label, value]) => value && <Fact key={label} label={label}>{value}</Fact>)}
      </FactList>
    </div>
  );
}
