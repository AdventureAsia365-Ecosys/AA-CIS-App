"use client";
// app/admin/tours/CountriesTable.tsx — AA-1316: the countries of Tours missing data, most gaps first (by the chosen
// item when one is chosen). The country name opens its tours.

import { useMemo } from "react";
import { Badge, DataTable, KitLink, SPACE, Section, useT, type ColumnDef } from "../../_kit";
import {
  NO_COUNTRY, itemsById, kindTone, listClaim, topItems, toursMissingHref, type CountryGaps, type ToursMissing,
} from "@/lib/toursMissing";
import { TMD } from "./messages";

const TOP = 3;   // technical-constant: badges that fit one line of the table

export function CountriesTable({ data, item }: { data: ToursMissing | undefined; item: string | undefined }) {
  const t = useT(TMD);
  const items = useMemo(() => itemsById(data), [data]);
  const columns = useMemo<ColumnDef<CountryGaps, unknown>[]>(() => {
    const number = (id: string, header: string, value: (c: CountryGaps) => number | null, priority: number):
      ColumnDef<CountryGaps, unknown> => ({
      id, header, accessorFn: value, meta: { align: "right", priority },
      cell: ({ row }) => value(row.original) ?? t("notKnown"),
    });
    return [
      { id: "country", header: t("country"), accessorFn: (c) => c.country, meta: { priority: 1 },
        cell: ({ row: { original: c } }) => (
          <KitLink look="inline" href={toursMissingHref({ country: c.country, item })}
            aria-label={t("openCountry", countryName(c.country, t("noCountry")))} data-testid="tours-missing-country">
            {countryName(c.country, t("noCountry"))}
          </KitLink>
        ) },
      number("live", t("colLive"), (c) => c.live, 2),
      number("with_gap", t("colWithGap"), (c) => c.with_gap, 3),
      item ? number("item", t("colThisItem"), (c) => c.missing[item] ?? null, 4)
        : number("gaps", t("colGaps"), (c) => c.gaps, 4),
      { id: "top", header: t("colTop"), enableSorting: false,
        accessorFn: (c) => topItems(c, items, TOP).map((x) => `${x.item.label} ${x.count}`).join("; "),
        cell: ({ row: { original: c } }) => (
          <span style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs }}>
            {topItems(c, items, TOP).map(({ item: i, count }) => (
              <Badge key={i.id} tone={kindTone(i.kind)} dot={false}>{`${i.label} · ${count}`}</Badge>
            ))}
          </span>
        ) },
    ];
  }, [t, item, items]);
  const noTour = t(listClaim(items.get(item ?? "")).accepted > 0 ? "onlyAccepted" : "noMatch");
  return (
    <Section title={t("countriesTitle")}>
      <DataTable<CountryGaps> tableId="tours-missing-countries" caption={t("countriesTitle")} data={data?.countries ?? []}
        columns={columns} getRowId={(c) => c.country} loading={!data} searchable={false} compact pageSize={10}
        pageSizeOptions={[10, 25, 50]} emptyTitle={item ? noTour : t("none")} emptyDescription="" />
    </Section>
  );
}

export function countryName(country: string, none: string): string {
  return country === NO_COUNTRY ? none : country;
}
