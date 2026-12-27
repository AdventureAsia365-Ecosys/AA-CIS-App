"use client";
// app/admin/tours/ToursTable.tsx — AA-1316: the tours of the filter, most gaps first (the API's order), each with the
// items it misses. The name opens the tour's workspace. Paged by the server.

import { useMemo } from "react";
import { Badge, DataTable, K, KitLink, SPACE, Section, TYPE, useT, type ColumnDef } from "../../_kit";
import { kindTone, type ItemMap, type TourGaps, type ToursMissing } from "@/lib/toursMissing";
import { workspaceHref } from "@/lib/tourWorkspace";
import { countryName } from "./CountriesTable";
import { TMD } from "./messages";

function MissingCell({ tour, items }: { tour: TourGaps; items: ItemMap }) {
  const t = useT(TMD);
  const label = (id: string) => items.get(id)?.label ?? id;
  return (
    <span style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs }}>
      {tour.items.map((id) => (
        <Badge key={id} tone={kindTone(items.get(id)?.kind ?? "info")} dot={false}>{label(id)}</Badge>
      ))}
      {tour.unknown.length > 0 && (
        <span title={tour.unknown.map(label).join(", ")} style={{ fontSize: TYPE.caption, color: K.muted }}>
          {t("unknownCount", tour.unknown.length)}
        </span>
      )}
    </span>
  );
}

/** The page before the first answer: no rows, and the table shows its loading state. */
const NO_PAGE: ToursMissing["tours"] = { rows: [], total: 0, page: 1, page_size: 50 };

export function ToursTable({ data, items, filtered, onClearFilters, onPage }: {
  data: ToursMissing | undefined;
  items: ItemMap;
  filtered: boolean;
  onClearFilters: () => void;
  onPage: (index: number, size: number) => void;
}) {
  const t = useT(TMD);
  const columns = useMemo<ColumnDef<TourGaps, unknown>[]>(() => [
    { id: "tour", header: t("colTour"), enableSorting: false, meta: { priority: 1 },
      cell: ({ row: { original: r } }) => (
        <span style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], minWidth: 0 }}>
          <KitLink look="inline" href={workspaceHref(r.catalog_key)} data-testid="tours-missing-open">
            {r.name || t("unnamed")}
          </KitLink>
          <span style={{ fontSize: TYPE.caption, color: K.muted }}>{countryName(r.country, t("noCountry"))}</span>
        </span>
      ) },
    { id: "gaps", header: t("colGaps"), enableSorting: false, meta: { align: "right", priority: 2 },
      cell: ({ row }) => row.original.gaps },
    { id: "missing", header: t("colMissing"), enableSorting: false, meta: { priority: 3 },
      cell: ({ row }) => <MissingCell tour={row.original} items={items} /> },
  ], [t, items]);
  const loaded = data?.tours;
  const page = loaded ?? NO_PAGE;
  return (
    <Section title={loaded ? `${t("toursTitle")} · ${t("toursCount", page.total)}` : t("toursTitle")}>
      <DataTable<TourGaps> tableId="tours-missing-tours" caption={t("toursTitle")} data={page.rows}
        columns={columns} getRowId={(r) => r.tour_id} rowTestId={() => "tours-missing-row"} loading={!loaded}
        searchable={false} compact filtered={filtered} noMatchTitle={t("noMatch")} noMatchDescription={t("noMatchText")}
        onClearFilters={onClearFilters} emptyTitle={t("none")} emptyDescription={t("noneText")}
        serverPagination={{ pageIndex: page.page - 1, pageSize: page.page_size, total: page.total, onChange: onPage }}
        pageSizeOptions={[25, 50, 100, 200]} />
    </Section>
  );
}
