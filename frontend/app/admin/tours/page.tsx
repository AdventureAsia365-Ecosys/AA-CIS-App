"use client";
// app/admin/tours/page.tsx — AA-1316: AA Catalogue › Tours missing data: which live tours miss what, by country, most
// gaps first; each row opens the tour's workspace (/admin/tours/<catalog key>, AA-1436), which lists the same items.
//
// API: GET /api/admin/tours-missing-data (BFF → api/routers/admin_tours_missing.py): the counts, the countries and one
// page of the tours for the filter. The filter (country, item) and the page are in the URL, so a filtered list can be
// linked (the Data coverage rows do). Loaded on open and on Refresh: no polling. An item whose source could not be read
// says "not known", never 0. The time of the count is shown under the totals. Who: lib/rbac.ts PAGE_RULES /admin/tours (content.read); the reference price items come
// only for a role that may read it.

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Download, RefreshCw } from "lucide-react";
import { useMemo, useState } from "react";
import {
  Button, Callout, ErrorState, FilterBar, KpiTile, PageFrame, PageHeader, SPACE, TYPE, K, apiGet, downloadCsv, toCsv,
  useFormat, useT, useToast, useUrlFilters,
} from "../../_kit";
import {
  PAGE_SIZE, allTours, csvColumns, itemsById, pageOf, toursMissingApi, unknownItems, type Filter, type ToursMissing,
} from "@/lib/toursMissing";
import { CountriesTable } from "./CountriesTable";
import { ToursTable } from "./ToursTable";
import { TMD } from "./messages";

const read = (url: string) => apiGet<ToursMissing>(url);

export default function ToursMissingPage() {
  const t = useT(TMD);
  const { get, setMany } = useUrlFilters();
  const filter: Filter = { country: get("country"), item: get("item") };
  const [size, setSize] = useState(PAGE_SIZE);
  const url = toursMissingApi(filter, pageOf(get("page")), size);
  const query = useQuery({
    queryKey: ["tours-missing-data", url], queryFn: () => read(url), placeholderData: keepPreviousData, retry: false,
    refetchOnWindowFocus: false,
  });
  const data = query.error ? undefined : query.data;
  const items = useMemo(() => itemsById(query.data), [query.data]);

  return (
    <PageFrame>
      <PageHeader
        description={t("description")}
        actions={
          <>
            <Button variant="secondary" size="sm" onClick={() => void query.refetch()} disabled={query.isFetching}>
              <RefreshCw size={13} /> {t("refresh")}
            </Button>
            <ExportButton filter={filter} items={items} disabled={!data?.tours.total} />
          </>
        }
      />
      <Filters data={query.data} />
      {query.error ? (
        <div data-testid="tours-missing-error" style={{ marginTop: SPACE.lg }}>
          <ErrorState message={(query.error as Error).message || t("loadError")} onRetry={() => void query.refetch()} />
        </div>
      ) : (
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.lg, marginTop: SPACE.lg }}>
          <Totals data={data} />
          {data && <Notices data={data} />}
          {!filter.country && <CountriesTable data={data} item={filter.item} />}
          <ToursTable data={data} items={items} item={items.get(filter.item ?? "")} filtered={!!(filter.country || filter.item)}
            onClearFilters={() => setMany({ country: null, item: null })}
            onPage={(index, nextSize) => {
              setSize(nextSize);
              setMany({ page: index > 0 && nextSize === size ? String(index + 1) : null });
            }} />
        </div>
      )}
    </PageFrame>
  );
}

function ExportButton({ filter, items, disabled }: {
  filter: Filter; items: ReturnType<typeof itemsById>; disabled: boolean;
}) {
  const t = useT(TMD);
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      const rows = await allTours(filter, read);
      downloadCsv("tours-missing-data", toCsv(rows, csvColumns(items, {
        country: t("country"), tour: t("colTour"), key: t("colKey"), gaps: t("colGaps"), missing: t("colMissing"),
        unknown: t("colUnknown"),
      })));
    } catch {
      toast.error(t("exportFailed"));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button variant="secondary" size="sm" onClick={() => void run()} disabled={disabled || busy} title={t("exportTitle")}
      testId="tours-missing-csv">
      <Download size={13} /> {busy ? t("exporting") : t("exportCsv")}
    </Button>
  );
}

function Filters({ data }: { data: ToursMissing | undefined }) {
  const t = useT(TMD);
  return (
    <FilterBar testId="tours-missing-filters" selects={[
      { key: "country", label: t("country"), allLabel: t("allCountries"), width: 180,
        options: (data?.country_names ?? []).map((c) => ({ value: c, label: c })) },
      { key: "item", label: t("item"), allLabel: t("allItems"), width: 300,
        options: (data?.items ?? []).map((i) => ({ value: i.id, label: `${i.label} (${i.missing ?? t("notKnown")})` })) },
    ]} />
  );
}

function Totals({ data }: { data: ToursMissing | undefined }) {
  const t = useT(TMD);
  const { formatDateTime } = useFormat();
  const pct = data?.live ? Math.round((100 * data.with_gap) / data.live) : 0;
  return (
    <div style={{ display: "grid", gap: SPACE.sm }}>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 220px))", gap: SPACE.md }}>
        <KpiTile size="sm" label={t("live")} value={data?.live} reserveHint testId="tours-missing-live" />
        <KpiTile size="sm" label={t("withGap")} value={data?.with_gap} hint={data && t("withGapHint", pct)} reserveHint
          valueTone={data?.with_gap ? "warning" : "neutral"} testId="tours-missing-with-gap" />
      </div>
      <span style={{ fontSize: TYPE.caption, color: K.muted }} data-testid="tours-missing-as-of">
        {data ? t("asOf", formatDateTime(data.as_of)) : "\u00a0"}
      </span>
    </div>
  );
}

function Notices({ data }: { data: ToursMissing }) {
  const t = useT(TMD);
  const { formatDateTime } = useFormat();
  const unknown = unknownItems(data);
  return (
    <>
      {data.stale && <Callout role="status" testId="tours-missing-stale">{t("stale", formatDateTime(data.as_of))}</Callout>}
      {unknown.length > 0 && (
        <Callout tone="warning" title={t("unknownTitle")} testId="tours-missing-unknown">
          {t("unknownText", unknown.map((i) => i.label).join(", "))}
        </Callout>
      )}
    </>
  );
}
