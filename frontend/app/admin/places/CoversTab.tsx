"use client";
// app/admin/places/CoversTab.tsx — AA-1452: Content › Places › Covers. The places that have at least one photo, one
// server page at a time (country, name search, only covers chosen by staff), with the cover shown now and who chose
// it. A row opens the place's cover picker in a drawer (PlaceCoverPicker: "Set as cover" with undo); a cover chosen
// there is kept by the automatic photo refill. API: GET /admin/photos/places/covers (lib/placeCover.ts).

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import {
  Badge, Button, Checkbox, DataTable, Drawer, Input, K, Select, SPACE, TYPE, apiGet, useT,
} from "../../_kit";
import { PlaceCoverPicker } from "../_components/PlaceCoverPicker";
import { PLACE_COVER_MSG } from "../_components/PlaceCoverPicker.messages";
import { placeCoversUrl, type PlaceCoverList, type PlaceCoverRow } from "@/lib/placeCover";

const PAGE_SIZE = 50;   // rows of one page (layout; the API caps a page)
const THUMB = { w: 60, h: 40 };   // px, layout only

function CoverThumb({ row }: { row: PlaceCoverRow }) {
  const t = useT(PLACE_COVER_MSG);
  if (row.cover_url_small) {
    // eslint-disable-next-line @next/next/no-img-element -- public redirect URL, small thumbnails
    return <img src={row.cover_url_small} alt={t("photoAlt", row.name)} loading="lazy"
      style={{ width: THUMB.w, height: THUMB.h, objectFit: "cover", borderRadius: 4, background: K.line2 }} />;
  }
  return <span style={{ fontSize: TYPE.caption, color: K.muted }}>{row.has_stored_cover ? t("otherImage") : t("none")}</span>;
}

const errorText = (e: unknown, fallback: string): string => (e instanceof Error && e.message ? e.message : fallback);

function Filters({ countries, country, q, chosen, onCountry, onQ, onChosen }: {
  countries: string[]; country: string; q: string; chosen: boolean;
  onCountry: (v: string) => void; onQ: (v: string) => void; onChosen: (v: boolean) => void;
}) {
  const t = useT(PLACE_COVER_MSG);
  return (
    <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
      <Select size="sm" aria-label={t("colCountry")} value={country} placeholder={t("allCountries")}
        options={countries.map((c) => ({ value: c, label: c }))} onChange={(e) => onCountry(e.target.value)} />
      <Input size="sm" type="search" aria-label={t("search")} placeholder={t("search")} value={q}
        onChange={(e) => onQ(e.target.value)} />
      <Checkbox label={t("onlyChosen")} checked={chosen} onChange={(e) => onChosen(e.target.checked)} />
    </div>
  );
}

export default function CoversTab({ countries }: { countries: string[] }) {
  const t = useT(PLACE_COVER_MSG);
  const qc = useQueryClient();
  const [country, setCountry] = useState("");
  const [q, setQ] = useState("");
  const [chosen, setChosen] = useState(false);
  const [page, setPage] = useState({ index: 0, size: PAGE_SIZE });
  const [open, setOpen] = useState<PlaceCoverRow | null>(null);
  const url = placeCoversUrl({ country, q, chosen, pageIndex: page.index, pageSize: page.size });
  const list = useQuery({ queryKey: ["place-covers", url], queryFn: () => apiGet<PlaceCoverList>(url) });
  const filter = <V,>(set: (v: V) => void) => (v: V) => { set(v); setPage((p) => ({ ...p, index: 0 })); };

  const columns = useMemo<ColumnDef<PlaceCoverRow, unknown>[]>(() => [
    { id: "cover", header: t("colCover"), cell: ({ row }) => <CoverThumb row={row.original} /> },
    { accessorKey: "name", header: t("colPlace") },
    { accessorKey: "country", header: t("colCountry") },
    { accessorKey: "photos", header: t("colPhotos") },
    { id: "state", header: t("colState"), cell: ({ row }) => (
      <Badge tone={row.original.chosen ? "success" : "neutral"}>
        {row.original.chosen ? t("stateChosen") : t("stateAuto")}
      </Badge>) },
    { id: "open", header: "", cell: ({ row }) => (
      <Button size="sm" variant="secondary" onClick={() => setOpen(row.original)}
        ariaLabel={`${t("choose")}: ${row.original.name}`}>{t("choose")}</Button>) },
  ], [t]);

  return (
    <div style={{ display: "grid", gap: SPACE.md }} data-testid="places-covers">
      <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{t("tabHint")}</p>
      <DataTable<PlaceCoverRow>
        tableId="admin-places-covers" data={list.data?.places ?? []} columns={columns}
        getRowId={(r) => r.destination_id} loading={list.isLoading} onRetry={() => void list.refetch()}
        error={list.isError ? errorText(list.error, t("loadFailed", 0)) : null}
        emptyTitle={t("empty")} tableMinWidth={720} searchable={false}
        serverPagination={{ pageIndex: page.index, pageSize: page.size, total: list.data?.total ?? 0,
          onChange: (index, size) => setPage({ index, size }) }}
        toolbarExtra={<Filters countries={countries} country={country} q={q} chosen={chosen}
          onCountry={filter(setCountry)} onQ={filter(setQ)} onChosen={filter(setChosen)} />}
      />
      <Drawer open={!!open} onClose={() => setOpen(null)} title={open?.name ?? ""} width={560} testId="places-cover-drawer">
        {open && <PlaceCoverPicker key={open.destination_id} placeId={open.destination_id} bare
          onChanged={() => void qc.invalidateQueries({ queryKey: ["place-covers"] })} />}
      </Drawer>
    </div>
  );
}
