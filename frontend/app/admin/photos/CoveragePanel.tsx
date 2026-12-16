"use client";
// app/admin/photos/CoveragePanel.tsx — AA-1414 (AA-1315): two tables on Content › Photos › Overview. Per country: every live
// tour by where its cover photo comes from (its own photos, a place on it, a place nearby, any photo of the country, none),
// the chain the tour pool serves. Per Drive source: its folders (with a tour, to review, no tour, places) and photos (with
// a place, flagged as another country's). Both export as CSV. API: GET /admin/photos/coverage?country=.

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { DataTable, K, mono, Section, SPACE, TableSkeleton, TYPE, formatNumber, useLang, useT, type ColumnDef, type Translator } from "../../_kit";
import { LoadError } from "../../_kit/core/LoadError";
import { CV } from "./CoveragePanel.messages";

type Tours = { live: number; tour: number; place: number; nearby: number; country: number; none: number };
type SourceRow = {
  source_id: string; label: string; kind: string; country: string; matched: boolean; folders: number; folders_linked: number;
  folders_waiting: number; folders_unlinked: number; folders_places: number; photos: number; photos_with_place: number;
  photos_flagged: number;
};
type CountryRow = { country: string; tours: Tours; sources: SourceRow[] };
type T = Translator<typeof CV.en>;

function useCoverage(country: string, refreshKey: number) {
  const [rows, setRows] = useState<CountryRow[] | null>(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback(async () => {
    const r = await fetch(`/api/admin/photos/coverage${country ? `?${new URLSearchParams({ country })}` : ""}`).catch(() => null);
    setFailed(!r?.ok);
    setRows(r?.ok ? ((await r.json()) as { countries: CountryRow[] }).countries : []);
  }, [country]);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount / country change, as every admin page
  useEffect(() => { void load(); }, [load, refreshKey]);
  return { rows, failed, load };
}

/** A number column: 0 is grey, a number that needs work is amber. */
function numberColumn<R>(id: string, header: string, value: (r: R) => number, say: (n: number) => string, work = false): ColumnDef<R, unknown> {
  return { id, header, accessorFn: value, cell: ({ row }) => {
    const n = value(row.original);
    return <span style={{ fontFamily: mono, color: !n ? K.muted : work ? K.amberDeep : undefined }}>{say(n)}</span>;
  } };
}

function CountryTable({ rows, t, say }: { rows: CountryRow[]; t: T; say: (n: number) => string }) {
  const columns = useMemo<ColumnDef<CountryRow, unknown>[]>(() => [
    { id: "country", header: t("colCountry"), accessorKey: "country", cell: ({ row }) => <span style={{ fontWeight: 600 }}>{row.original.country}</span> },
    numberColumn<CountryRow>("live", t("colLive"), (r) => r.tours.live, say),
    numberColumn<CountryRow>("tour", t("colTour"), (r) => r.tours.tour, say),
    numberColumn<CountryRow>("place", t("colPlace"), (r) => r.tours.place, say),
    numberColumn<CountryRow>("nearby", t("colNearby"), (r) => r.tours.nearby, say),
    numberColumn<CountryRow>("anyCountry", t("colCountryPhoto"), (r) => r.tours.country, say),
    numberColumn<CountryRow>("none", t("colNone"), (r) => r.tours.none, say, true),
  ], [t, say]);
  return (
    <DataTable<CountryRow> tableId="photos-coverage-country" data={rows} columns={columns} getRowId={(r) => r.country}
      searchable={false} paginate={false} compact enableCsv csvFilename="photo-coverage-countries" emptyTitle={t("noTours")} />
  );
}

function SourceTable({ rows, t, say }: { rows: SourceRow[]; t: T; say: (n: number) => string }) {
  const columns = useMemo<ColumnDef<SourceRow, unknown>[]>(() => [
    { id: "label", header: t("colSource"), accessorKey: "label", cell: ({ row }) => (
      <div>
        <div style={{ fontWeight: 600 }}>{row.original.label}</div>
        {!row.original.matched && <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("notMatched")}</div>}
      </div>
    ) },
    { id: "country", header: t("colCountry"), accessorKey: "country" },
    numberColumn<SourceRow>("folders", t("colFolders"), (r) => r.folders, say),
    numberColumn<SourceRow>("linked", t("colLinked"), (r) => r.folders_linked, say),
    numberColumn<SourceRow>("waiting", t("colWaiting"), (r) => r.folders_waiting, say, true),
    numberColumn<SourceRow>("unlinked", t("colUnlinked"), (r) => r.folders_unlinked, say),
    numberColumn<SourceRow>("places", t("colPlaces"), (r) => r.folders_places, say),
    numberColumn<SourceRow>("photos", t("colPhotos"), (r) => r.photos, say),
    numberColumn<SourceRow>("withPlace", t("colWithPlace"), (r) => r.photos_with_place, say),
    numberColumn<SourceRow>("flagged", t("colFlagged"), (r) => r.photos_flagged, say, true),
  ], [t, say]);
  return (
    <DataTable<SourceRow> tableId="photos-coverage-source" data={rows} columns={columns} getRowId={(r) => r.source_id}
      searchable={false} paginate={false} compact enableCsv csvFilename="photo-coverage-sources" emptyTitle={t("noSources")} />
  );
}

export function CoveragePanel({ country, refreshKey }: { country: string; refreshKey: number }) {
  const t = useT(CV);
  const lang = useLang();
  const say = useCallback((n: number) => formatNumber(n, lang), [lang]);
  const { rows, failed, load } = useCoverage(country, refreshKey);
  if (failed) return <Section title={t("title")}><LoadError what={t("what")} onRetry={load} testId="photo-coverage-error" /></Section>;
  if (!rows) return <Section title={t("title")}><div role="status" aria-label={t("loading")}><TableSkeleton rows={4} cols={6} /></div></Section>;
  const sources = rows.flatMap((r) => r.sources);
  return (
    <div style={{ display: "grid", gap: SPACE.lg }} data-testid="photo-coverage">
      <Section title={t("title")} description={t("description")}>
        <CountryTable rows={rows.filter((r) => r.tours.live > 0)} t={t} say={say} />
      </Section>
      <Section title={t("sourcesTitle")} description={t("sourcesDescription")}
        actions={sources.some((s) => s.folders_waiting + s.photos_flagged > 0)
          ? <Link href="/admin/photos?tab=review" style={{ color: K.accentDeep, textDecoration: "underline", fontSize: TYPE.small }}>{t("openReview")}</Link>
          : undefined}>
        <SourceTable rows={sources} t={t} say={say} />
      </Section>
    </div>
  );
}
