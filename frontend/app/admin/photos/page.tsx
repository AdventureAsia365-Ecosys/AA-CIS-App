"use client";
// app/admin/photos/page.tsx — AA-708 AA marketing photos for the whole system (Drive CON folders →
// S3 → shared.place_photo). Tabs: Overview (system KPIs + per-country coverage, incl. countries with
// no photos yet), Tours (photos per active tour, gaps first), Folders (each Drive folder, its tour,
// sample photos, folder-level assign), Gallery (every photo, any status). API: /admin/photos/*.
// Places (destinations) are matched only with "Match places + covers", per country, after its rerun
// tours are re-extracted; a photo is compared only with the places on its own tour's itinerary.
// AA-1217 (S300 audit P0-07): Sync asks in the kit ConfirmModal; Reject shows the photo rejected at once with an Undo
// toast and is stored when the toast closes (kit undoableToast: the reject API clears the photo's tour and place, so
// there is no lossless reverse call to undo with).
// AA-1367: tab Import sheet (PhotoImportPanel): the folder rename report (tour SKU) and the photo import sheet.
// AA-1393: the content roles open this page (photos.write: assign / reject one photo or a folder); Sync, Match places
// and the Import sheet tab are bulk jobs (photos.bulk: admin, content_lead), hidden without it (the backend refuses too).
// AA-1254 (S309 UAT D1): ?tab= opens a tab, and ?cover=missing (Today's "Live tours without a cover photo") opens the
// Tours tab on the live tours without a cover (GET /admin/photos/tour-coverage?cover=missing), with their number, the
// tile's own (same served set and cover test as its count). Read with useSearchParams, so a client-side click from
// Today filters as a typed address does.
// AA-1413 (CIS 541): tab Sources (SourcesPanel): the Google Drive folders the sync reads, added by pasting a link (no
// deploy); the daily sync is one job per source, so the daily line lists sources; a file deleted in Drive is "gone".
// AA-1414: tab Review (ReviewPanel): the folders, places and countries the photo match is not sure about, with the number
// that waits in the tab label; ?tab=review&list=folder|place|country opens one list. On Overview, CoveragePanel: where each
// live tour gets its cover, and how far each Drive source is matched; a country without photos says so (NoPhotosYet).

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { RefreshCw, HardDrive, Map as MapIcon, Images, AlertTriangle, CheckCircle2 } from "lucide-react";
import {
  Button, DataTable, Tabs, PageFrame, PageHeader, useFormat, useT, type ColumnDef, Checkbox, Select,
  K, sans, mono, Section, Eyebrow, Badge, LoadingScreen, KpiTile,
  LinkButton, undoableToast, useConfirm, useToast, Callout,
  type Tone, SPACE, TYPE, useCanWrite,
} from "../../_kit";
import { PH } from "./messages";
import { openItems } from "@/lib/photoReview";
import { CoveragePanel } from "./CoveragePanel";
import { CoverDrawer, type CoverTour } from "./CoverDrawer";
import { NoPhotosYet } from "./NoPhotosYet";
import { PhotoImportPanel } from "./PhotoImportPanel";
import { Thumbs } from "./PhotoThumbs";
import { ReviewPanel } from "./ReviewPanel";
import { SourcesPanel } from "./SourcesPanel";
import { useReviewCounts } from "./usePhotoReview";

type CountryRow = {
  country: string; photos: number; with_file: number; with_tour: number; with_destination: number;
  unmatched: number; rejected: number; errors: number; tour_folders: number; tours_covered: number;
  active_tours: number; destinations: number; destinations_with_cover: number; source_bytes: number;
  manual: number; last_synced: string | null; has_drive_folder: boolean;
};
type Totals = Record<"photos" | "with_file" | "with_tour" | "unmatched" | "rejected" | "errors" | "tours_covered" |
  "active_tours" | "source_bytes" | "destinations" | "destinations_with_cover" | "manual" | "tour_folders", number>;
type LastJob = { id: string; status: string; error: string | null; created_at: string | null; finished_at: string | null };
// AA-844: the daily scheduled sync, latest UTC day it ran. AA-1413: one entry per Drive source (label + country).
type ScheduledCountry = {
  source_id?: string; label?: string; country: string; status: string | null; errors: number | null;
  job_id: string | null; finished_at: string | null;
  // AA-1458: the counts of that source's job (null for a job older than the counts)
  started_at?: string | null; folders_seen?: number | null; folders_matched?: number | null;
};
// AA-1458: the marker of the night's run (time and counts over that day's scheduled jobs)
type ScheduledRun = {
  started_at: string | null; finished_at: string | null; sources: number; folders_seen: number | null;
  folders_matched: number | null; images: number | null; downloaded: number | null;
};
type LastScheduled = { day: string; countries: ScheduledCountry[]; all_ok: boolean; run?: ScheduledRun };
type Photo = {
  id: string; country: string; folder_path: string; tour_folder: string | null; file_name: string;
  place_label: string | null; tour_id: string | null; tour_name: string | null; destination_name: string | null;
  match_source: string; status: string; width: number | null; height: number | null; error: string | null;
  url_small: string | null; url_large: string | null;
};
type Folder = {
  country: string; folder_path: string; tour_folder: string | null; photos: number; unmatched: number;
  errors: number; matched: number; tour_name: string | null; tour_id: string | null; manual: boolean; sample: string[];
};
type TourCov = { tour_id: string; src_name: string; country: string; duration: string | null; published: boolean; photos: number; sample: string[] };
type Option = { id: string; name: string };

const STATUS_COLOR: Record<string, Tone> = {
  matched: "success", unmatched: "warning", rejected: "neutral", error: "danger", gone: "neutral",
};
const PAGE = 120;
// Tab labels and photo status words are message keys (messages.ts); the status filter value stays the API code.
const TABS = [
  { key: "overview", label: "tabOverview" }, { key: "review", label: "tabReview" }, { key: "tours", label: "tabTours" },
  { key: "folders", label: "tabFolders" }, { key: "gallery", label: "tabGallery" },
  { key: "sources", label: "tabSources" }, { key: "import", label: "tabImport" },
] as const;
const STATUS_LABEL: Record<string, "statusMatched" | "statusUnmatched" | "statusRejected" | "statusError" | "statusGone"> = {
  matched: "statusMatched", unmatched: "statusUnmatched", rejected: "statusRejected", error: "statusError",
  gone: "statusGone",
};

// AA-1393: the Import sheet tab and the Sync / Match places controls are bulk jobs (photos.bulk).
const tabsFor = (bulk: boolean) => TABS.filter((x) => bulk || x.key !== "import");
function BulkOnly({ show, children }: { show: boolean; children: React.ReactNode }) {
  return show ? <>{children}</> : null;
}
/** The picked country has no photo at all (the list below is then not a filter that found nothing). */
const hasNoPhotos = (countries: CountryRow[], country: string) =>
  !!country && !countries.find((c) => c.country === country)?.photos;
const isRunning = (job: LastJob | null) => !!job && ["queued", "running"].includes(job.status);
const fmtMB = (b: number) => b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : `${(b / 1e6).toFixed(1)} MB`;
const pct = (a: number, b: number) => b ? Math.round((a / b) * 100) : 0;
const countOrDash = (n: number | null | undefined) => (n == null ? "—" : String(n));

function Bar({ value, total, color = K.accent }: { value: number; total: number; color?: string }) {
  const p = pct(value, total);
  return (
    <div style={{ minWidth: 120 }}>
      <div style={{ fontSize: TYPE.caption, fontFamily: mono }}>{value}/{total} · {p}%</div>
      <div style={{ height: 5, background: K.line2, borderRadius: 3, overflow: "hidden", marginTop: SPACE["2xs"] }}>
        <div style={{ width: `${p}%`, height: "100%", background: color }} />
      </div>
    </div>
  );
}

/** The tabs that are panels of their own: Review, Import sheet, Sources. */
function PanelTab({ tab, country, mayBulk, review }: {
  tab: string; country: string; mayBulk: boolean; review: Omit<React.ComponentProps<typeof ReviewPanel>, "country">;
}) {
  if (tab === "review") return <ReviewPanel country={country} {...review} />;
  if (tab === "import") return <BulkOnly show={mayBulk}><PhotoImportPanel country={country} /></BulkOnly>;
  return tab === "sources" ? <SourcesPanel mayBulk={mayBulk} country={country} /> : null;
}

// A link inside running text is underlined, not told apart by its colour alone (axe link-in-text-block, WCAG 1.4.1).
const inTextLink = { color: K.accentDeep, textDecoration: "underline", textUnderlineOffset: 2 } as const;
const selectStyle = { padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: 8, border: `1px solid ${K.line}`, fontFamily: sans, fontSize: TYPE.small };

// AA-1006: the per-country table is a kit DataTable too; a click on a row opens that country's tours (the Tours tab
// names the country, so the old highlight of the picked row is not needed).
function CountriesTable({ countries, onPick }: { countries: CountryRow[]; onPick: (country: string) => void }) {
  const t = useT(PH);
  const { formatDateTime } = useFormat();
  const fmtTime = (s: string | null) => (s ? formatDateTime(s) : "—");
  const num = (v: React.ReactNode, color?: string) => <span style={{ fontFamily: mono, color }}>{v}</span>;
  const columns = useMemo<ColumnDef<CountryRow, unknown>[]>(() => [
    { id: "country", header: t("colCountry"), accessorKey: "country",
      cell: ({ row }) => <span style={{ fontWeight: 600 }}>{row.original.country}</span> },
    { id: "drive", header: t("colDriveFolder"), accessorKey: "has_drive_folder",
      cell: ({ row }) => row.original.has_drive_folder ? <Badge tone="success">{t("linked")}</Badge> : <Badge tone="neutral">{t("none")}</Badge> },
    { id: "photos", header: t("colPhotos"), accessorKey: "photos", cell: ({ row }) => num(row.original.photos) },
    { id: "inS3", header: t("colInS3"), accessorKey: "with_file", cell: ({ row }) => num(row.original.with_file) },
    { id: "toursCovered", header: t("colToursWithPhotos"), accessorKey: "tours_covered",
      cell: ({ row }) => <Bar value={row.original.tours_covered} total={row.original.active_tours} color={K.success} /> },
    { id: "matched", header: t("colMatched"), accessorKey: "with_tour", cell: ({ row }) => num(row.original.with_tour) },
    { id: "unmatched", header: t("colUnmatched"), accessorKey: "unmatched",
      cell: ({ row }) => num(row.original.unmatched, row.original.unmatched ? K.amber : undefined) },
    { id: "errors", header: t("colErrors"), accessorKey: "errors",
      cell: ({ row }) => num(row.original.errors, row.original.errors ? K.danger : undefined) },
    { id: "covers", header: t("colPlaceCovers"), accessorKey: "destinations_with_cover",
      cell: ({ row }) => num(`${row.original.destinations_with_cover}/${row.original.destinations}`) },
    { id: "size", header: t("colSize"), accessorKey: "source_bytes",
      cell: ({ row }) => num(row.original.source_bytes ? fmtMB(row.original.source_bytes) : "—") },
    { id: "lastSynced", header: t("colLastSynced"), accessorKey: "last_synced", cell: ({ row }) => fmtTime(row.original.last_synced) },
  // eslint-disable-next-line react-hooks/exhaustive-deps -- fmtTime only reads formatDateTime
  ], [t, formatDateTime]);
  return (
    <DataTable<CountryRow>
      tableId="photos-countries"
      data={countries}
      columns={columns}
      getRowId={(c) => c.country}
      onRowClick={(c) => onPick(c.country)}
      searchable={false}
      paginate={false}
      compact
    />
  );
}

/** The Tours tab's bar: "only tours without photos" and the count, or (?cover=missing) the cover filter's bar. */
function ToursBar({ coverMissing, total, tours, country, onlyMissing, setOnlyMissing, onShowAll }: {
  coverMissing: boolean; total: number | null; tours: TourCov[]; country: string; onlyMissing: boolean;
  setOnlyMissing: (v: boolean) => void; onShowAll: () => void;
}) {
  const t = useT(PH);
  if (coverMissing) return <CoverMissingBar total={total} country={country} onShowAll={onShowAll} />;
  return (
    <div style={{ display: "flex", gap: SPACE.md, alignItems: "center", marginBottom: SPACE.md, flexWrap: "wrap" }}>
      <label style={{ fontSize: TYPE.small, display: "flex", gap: SPACE.xs, alignItems: "center" }}>
        <Checkbox checked={onlyMissing} onChange={e => setOnlyMissing(e.target.checked)} /> {t("onlyMissing")}
      </label>
      <span style={{ fontSize: TYPE.small, color: K.muted }}>
        {t("toursHavePhotos", tours.filter(x => x.photos).length, tours.length, country ? t("inCountry", country) : "")}
      </span>
    </div>
  );
}

/** AA-1254 (S309 UAT D1): the Tours tab opened on the live tours without a cover: their number (the Today tile's)
 *  and the way back to every tour. */
function CoverMissingBar({ total, country, onShowAll }: { total: number | null; country: string; onShowAll: () => void }) {
  const t = useT(PH);
  return (
    <div data-testid="photos-cover-missing" style={{ display: "flex", gap: SPACE.md, alignItems: "baseline",
      flexWrap: "wrap", marginBottom: SPACE.md }}>
      <span style={{ fontSize: TYPE.body, fontWeight: 600, color: K.ink }} data-testid="photos-cover-missing-total">
        {total === null ? "…" : t("withoutCover", total, country ? t("inCountry", country) : "")}
      </span>
      <span style={{ fontSize: TYPE.small, color: K.muted, flex: "1 1 240px", minWidth: 0 }}>{t("withoutCoverHint")}</span>
      <LinkButton tone="muted" weight="regular" onClick={onShowAll}>{t("showEveryTour")}</LinkButton>
    </div>
  );
}

// AA-994 S6b: the tour coverage list is a kit DataTable (was a raw table with the legacy TH / TD styles). Every row
// shows, as before (no pager). AA-1435: a click on a row opens the tour's cover picker ("Set as cover", with undo).
function ToursTable({ tours }: { tours: TourCov[] }) {
  const t = useT(PH);
  const [cover, setCover] = useState<CoverTour | null>(null);   // AA-1435: a row opens the tour's cover picker
  const columns = useMemo<ColumnDef<TourCov, unknown>[]>(() => [
    { id: "tour", header: t("colTour"), accessorKey: "src_name", cell: ({ row }) => <span style={{ fontWeight: 600, display: "inline-block", maxWidth: 360 }}>{row.original.src_name}</span> },
    { id: "country", header: t("colCountry"), accessorKey: "country" },
    { id: "duration", header: t("colDuration"), accessorKey: "duration", cell: ({ row }) => row.original.duration ?? "—" },
    {
      id: "published", header: t("colPublished"), accessorKey: "published",
      cell: ({ row }) => row.original.published ? <Badge tone="success">{t("yes")}</Badge> : <Badge tone="neutral">{t("no")}</Badge>,
    },
    {
      id: "photos", header: t("colPhotos"), accessorKey: "photos",
      cell: ({ row }) => <span style={{ fontFamily: mono, color: row.original.photos ? undefined : K.amber }}>{row.original.photos}</span>,
    },
    { id: "sample", header: t("colSample"), enableSorting: false, cell: ({ row }) => <Thumbs urls={row.original.sample} h={40} /> },
  ], [t]);
  return (
    <>
      <DataTable<TourCov>
        data={tours} columns={columns} tableId="photos-tours" getRowId={tc => tc.tour_id}
        searchable={false} paginate={false} stickyHeader={false} emptyTitle={t("noTours")}
        onRowClick={(tc) => setCover({ id: tc.tour_id, name: tc.src_name })}
      />
      <CoverDrawer tour={cover} onClose={() => setCover(null)} />
    </>
  );
}

// The tabs a link may open (?tab=); the Import sheet tab is opened by hand only.
const LINK_TABS = ["overview", "review", "tours", "folders", "gallery", "sources"];

/** The tab and the cover filter a link asks for (?tab=, ?cover=missing). */
function usePhotosLink() {
  const params = useSearchParams();
  const coverMissing = params.get("cover") === "missing";
  const asked = params.get("tab") ?? "";
  return { coverMissing, tab: coverMissing ? "tours" : LINK_TABS.includes(asked) ? asked : "overview" };
}

export default function PhotosRoute() {
  // useSearchParams (usePhotosLink): a Suspense boundary for `next build`.
  return (
    <Suspense>
      <PhotosPage />
    </Suspense>
  );
}

/** The Tours list read: the country, and either the cover filter (the Today tile's list) or "only without photos". */
function tourCoverageUrl(country: string, coverMissing: boolean, onlyMissing: boolean): string {
  const qs = new URLSearchParams();
  if (country) qs.set("country", country);
  if (coverMissing) qs.set("cover", "missing");
  else if (onlyMissing) qs.set("only_missing", "true");
  return `/api/admin/photos/tour-coverage?${qs}`;
}

function PhotosPage() {
  const t = useT(PH);
  const { formatDateTime: fmtTime } = useFormat();
  const statusLabel = (s: string) => (STATUS_LABEL[s] ? t(STATUS_LABEL[s]) : s);
  // The loaders read the translator through a ref, so a language switch does not refetch.
  const tRef = useRef(t);
  useEffect(() => { tRef.current = t; }, [t]);
  const link = usePhotosLink();
  const coverMissing = link.coverMissing;
  const router = useRouter();
  const pathname = usePathname();
  const [tab, setTab] = useState(link.tab);
  const mayBulk = useCanWrite("photos.bulk");   // AA-1393: Sync, Match places, the Import sheet tab
  const [countries, setCountries] = useState<CountryRow[] | null>(null);
  const [totals, setTotals] = useState<Totals | null>(null);
  const [lastJob, setLastJob] = useState<LastJob | null>(null);
  const [lastScheduled, setLastScheduled] = useState<LastScheduled | null>(null);
  const [country, setCountry] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [reviewCounts, setReviewCounts] = useReviewCounts(country, refreshKey);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [matchPlaces, setMatchPlaces] = useState(false);
  // Tours tab
  const [tours, setTours] = useState<TourCov[]>([]);
  // null until the list has loaded (the cover filter's number is shown only once it is known)
  const [toursTotal, setToursTotal] = useState<number | null>(null);
  const [onlyMissing, setOnlyMissing] = useState(false);
  // Folders tab
  const [folders, setFolders] = useState<Folder[]>([]);
  const [folderFilter, setFolderFilter] = useState("all");
  const [assignFolder, setAssignFolder] = useState<Folder | null>(null);
  const [tourOpts, setTourOpts] = useState<Option[]>([]);
  const [pickTour, setPickTour] = useState("");
  // Gallery tab
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [total, setTotal] = useState(0);
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const { confirm, confirmDialog } = useConfirm();
  const toast = useToast();

  const loadSummary = useCallback(async () => {
    const r = await fetch("/api/admin/photos/summary");
    if (!r.ok) { setError(tRef.current("summaryFailed", r.status)); return; }
    const body = await r.json();
    setCountries(body.countries); setTotals(body.totals); setLastJob(body.last_job);
    setLastScheduled(body.last_scheduled ?? null);
  }, []);

  const loadTours = useCallback(async () => {
    const r = await fetch(tourCoverageUrl(country, coverMissing, onlyMissing));
    const body: { tours: TourCov[]; total: number } | null = r.ok ? await r.json() : null;
    setTours(body?.tours ?? []);
    setToursTotal(body?.total ?? null);
  }, [country, onlyMissing, coverMissing]);

  const loadFolders = useCallback(async () => {
    const r = await fetch(`/api/admin/photos/folders${country ? `?country=${encodeURIComponent(country)}` : ""}`);
    setFolders(r.ok ? (await r.json()).folders : []);
  }, [country]);

  const loadPhotos = useCallback(async () => {
    const qs = new URLSearchParams({ limit: String(PAGE), offset: String(offset) });
    if (country) qs.set("country", country);
    if (status) qs.set("status", status);
    const r = await fetch(`/api/admin/photos?${qs}`);
    if (!r.ok) { setError(tRef.current("photosFailed", r.status)); return; }
    const body = await r.json();
    setPhotos(body.photos); setTotal(body.total);
  }, [country, status, offset]);

  /* eslint-disable react-hooks/set-state-in-effect -- fetch on mount / tab / filter change, same pattern as every admin page */
  useEffect(() => { loadSummary(); }, [loadSummary]);
  useEffect(() => { if (tab === "tours") loadTours(); }, [tab, loadTours]);
  useEffect(() => { if (tab === "folders") loadFolders(); }, [tab, loadFolders]);
  useEffect(() => { if (tab === "gallery") loadPhotos(); }, [tab, loadPhotos]);
  /* eslint-enable react-hooks/set-state-in-effect */

  function refresh() {
    loadSummary();
    setRefreshKey((n) => n + 1);       // the Review tab and its number
    if (tab === "tours") loadTours();
    if (tab === "folders") loadFolders();
    if (tab === "gallery") loadPhotos();
  }

  async function syncNow() {
    const ok = await confirm({
      title: t("confirmSync"), objectLabel: t("syncObject"), object: country || t("allConFolders"),
      body: matchPlaces ? t("matchExtra") : undefined, consequence: t("syncConsequence"), confirmLabel: t("syncAction"),
    });
    if (!ok) return;
    setBusy("sync");
    try {
      const r = await fetch("/api/admin/photos/sync", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ countries: country ? [country] : null, match_destinations: matchPlaces }),
      });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) setError(t("syncFailed", String(body.detail ?? r.status)));
      await loadSummary();
    } finally { setBusy(null); }
  }

  async function openAssign(f: Folder) {
    setAssignFolder(f);
    setPickTour(f.tour_id ?? "");
    const r = await fetch(`/api/admin/photos/tours?country=${encodeURIComponent(f.country)}`);
    setTourOpts(r.ok ? (await r.json()).tours : []);
  }

  async function assignFolderTo(f: Folder) {
    // Folder-level assign: the API applies it to every photo in the folder (whole_folder).
    const first = await fetch(`/api/admin/photos?country=${encodeURIComponent(f.country)}&folder_path=${encodeURIComponent(f.folder_path)}&limit=1`);
    const p = first.ok ? (await first.json()).photos[0] : null;
    if (!p) { setError(t("folderNoPhoto")); return; }
    setBusy(f.folder_path);
    try {
      const r = await fetch(`/api/admin/photos/${p.id}/assign`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tour_id: pickTour, whole_folder: true }),
      });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) { setError(t("assignFailed", String(body.detail ?? r.status))); return; }
      setAssignFolder(null);
      await Promise.all([loadFolders(), loadSummary()]);
    } finally { setBusy(null); }
  }

  function setPhotoStatus(id: string, next: string) {
    setPhotos(prev => prev.map(x => (x.id === id ? { ...x, status: next } : x)));
  }

  function reject(p: Photo) {
    // Shown as rejected at once; stored when the Undo toast closes (or the page is left); Undo puts it back.
    setPhotoStatus(p.id, "rejected");
    undoableToast(toast, t("photoRejected", p.place_label || p.file_name), {
      onUndo: () => setPhotoStatus(p.id, p.status),
      onCommit: async () => {
        const r = await fetch(`/api/admin/photos/${p.id}/assign`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reject: true }),
          keepalive: true,
        }).catch(() => null);
        if (!r || !r.ok) toast.error(t("rejectFailed", r ? r.status : 0));
        await Promise.all([loadPhotos(), loadSummary()]);
      },
    });
  }

  if (!countries || !totals) return <PageFrame><LoadingScreen message={t("loading")} /></PageFrame>;
  const jobRunning = isRunning(lastJob);
  const tabItems = tabsFor(mayBulk).map((x) => ({
    key: x.key, label: x.key === "review" ? t("tabReviewCount", openItems(reviewCounts)) : t(x.label),
  }));
  const shownFolders = folders.filter(f => folderFilter === "all" || (folderFilter === "unmatched" ? !f.tour_id : !!f.tour_id));

  return (
      <PageFrame>
        {confirmDialog}
        <PageHeader
          description={t("description")}
          actions={
            <>
              <Select aria-label={t("countryFilter")} value={country} onChange={e => { setCountry(e.target.value); setOffset(0); }} style={selectStyle}>
                <option value="">{t("allCountries")}</option>
                {countries.map(c => <option key={c.country} value={c.country}>{c.country}</option>)}
              </Select>
              <Button onClick={refresh} size="sm"><RefreshCw size={13} /> {t("refresh")}</Button>
              <BulkOnly show={mayBulk}>
                <label style={{ fontSize: TYPE.small, color: K.body, display: "flex", gap: SPACE.xs, alignItems: "center" }}
                       title={t("matchTitle")}>
                  <Checkbox checked={matchPlaces} onChange={e => setMatchPlaces(e.target.checked)} />
                  {t("matchPlaces")}
                </label>
                <Button onClick={syncNow} variant="primary" size="sm" disabled={busy === "sync" || !!jobRunning}>
                  {jobRunning ? t("syncRunning") : country ? t("syncCountry", country) : t("syncAll")}
                </Button>
              </BulkOnly>
            </>
          }
        />

        {error && (
          <Callout tone="danger" role="alert" onDismiss={() => setError(null)} style={{ marginBottom: SPACE.lg }}>{error}</Callout>
        )}

        <div style={{ marginBottom: SPACE.lg }}><Tabs tabs={tabItems} active={tab} onChange={setTab} urlParam="tab" /></div>

        {tab === "overview" && (
          <>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: SPACE.md, marginBottom: SPACE.lg }}>
              <KpiTile label={t("photosSynced")} value={String(totals.photos)} icon={<Images size={16} />}
                        hint={t("syncedSub", totals.with_file, totals.tour_folders)} />
              <KpiTile label={t("toursWithPhotos")} value={`${pct(totals.tours_covered, totals.active_tours)}%`} icon={<CheckCircle2 size={16} />}
                        hintTone="success" hint={t("toursSub", totals.tours_covered, totals.active_tours)} />
              <KpiTile label={t("matchedToTour")} value={String(totals.with_tour)} icon={<MapIcon size={16} />}
                        hint={t("matchedSub", totals.manual, totals.unmatched)} />
              <KpiTile label={t("placeCovers")} value={`${totals.destinations_with_cover}`} icon={<MapIcon size={16} />}
                        hint={t("coversSub", totals.destinations)} />
              <KpiTile label={t("errors")} value={String(totals.errors)} icon={<AlertTriangle size={16} />}
                        hintTone={totals.errors ? "danger" : "neutral"} hint={t("rejectedSub", totals.rejected)} />
              <KpiTile label={t("sourceSize")} value={fmtMB(totals.source_bytes)} icon={<HardDrive size={16} />}
                        hint={t("sizeSub")} />
            </div>

            <Section style={{ marginBottom: SPACE.lg }}>
              <Eyebrow>{t("dailySync")}</Eyebrow>
              {lastScheduled ? (
                <div style={{ fontSize: TYPE.small, color: K.body }}>
                  <div style={{ marginBottom: SPACE.sm }}>
                    {lastScheduled.day} {t("utc")} ·{" "}
                    <Badge tone={lastScheduled.all_ok ? "success" : "warning"}>{lastScheduled.all_ok ? t("allClean") : t("needsLook")}</Badge>
                  </div>
                  {lastScheduled.run && (
                    <div data-testid="photo-sync-run" style={{ marginBottom: SPACE.sm }}>
                      <div>{t("runTimes", fmtTime(lastScheduled.run.started_at),
                                lastScheduled.run.finished_at ? fmtTime(lastScheduled.run.finished_at) : t("runRunning"))}</div>
                      <div style={{ fontFamily: mono, fontSize: TYPE.caption }}>
                        {t("runCounts", countOrDash(lastScheduled.run.folders_seen), countOrDash(lastScheduled.run.folders_matched),
                           countOrDash(lastScheduled.run.images), countOrDash(lastScheduled.run.downloaded))}
                      </div>
                    </div>
                  )}
                  <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm }}>
                    {lastScheduled.countries.map(c => (
                      <span key={c.source_id ?? c.country} style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, padding: `${SPACE.xs} ${SPACE.sm}`,
                                                     border: `1px solid ${K.line}`, borderRadius: 8, maxWidth: "100%" }}>
                        {c.label ?? c.country}
                        <Badge tone={c.status === "succeeded" ? (c.errors ? "warning" : "success") : c.status === "failed" ? "danger" : c.status ? "warning" : "neutral"}>
                          {c.status ?? t("notRun")}
                        </Badge>
                        {c.errors != null && <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{t("errShort", c.errors)}</span>}
                        {c.folders_seen != null && c.folders_matched != null && (
                          <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{t("folderShort", c.folders_matched, c.folders_seen)}</span>
                        )}
                        {c.job_id && <a href={`/admin/jobs?job=${c.job_id}`} style={{ ...inTextLink, fontSize: TYPE.caption }}>{t("job")}</a>}
                      </span>
                    ))}
                  </div>
                </div>
              ) : <div style={{ fontSize: TYPE.small, color: K.muted }}>{t("noScheduled")}</div>}
            </Section>

            <Section style={{ marginBottom: SPACE.lg }}>
              <Eyebrow>{t("lastJob")}</Eyebrow>
              {lastJob ? (
                <div style={{ fontSize: TYPE.small, color: K.body }}>
                  <Badge tone={lastJob.status === "succeeded" ? "success" : lastJob.status === "failed" ? "danger" : "warning"}>{lastJob.status}</Badge>{" "}
                  {t("jobTimes", fmtTime(lastJob.created_at), fmtTime(lastJob.finished_at))}{" "}
                  <a href={`/admin/jobs?job=${lastJob.id}`} style={inTextLink}>{t("jobId", lastJob.id.slice(0, 8))}</a>
                  {lastJob.error && <div style={{ color: K.danger, marginTop: SPACE.xs, fontFamily: mono, fontSize: TYPE.caption }}>{lastJob.error}</div>}
                </div>
              ) : <div style={{ fontSize: TYPE.small, color: K.muted }}>{t("noSync")}</div>}
            </Section>

            <CountriesTable countries={countries} onPick={(c) => { setCountry(c); setTab("tours"); }} />
            <div style={{ marginTop: SPACE.lg }}><CoveragePanel country={country} refreshKey={refreshKey} /></div>
          </>
        )}

        {tab === "tours" && (
          <>
            <ToursBar coverMissing={coverMissing} total={toursTotal} tours={tours} country={country}
              onlyMissing={onlyMissing} setOnlyMissing={setOnlyMissing}
              onShowAll={() => router.replace(`${pathname}?tab=tours`, { scroll: false })} />
            {hasNoPhotos(countries, country) && <div style={{ marginBottom: SPACE.md }}><NoPhotosYet country={country} /></div>}
            <ToursTable tours={tours} />
          </>
        )}

        {tab === "folders" && (
          <>
            <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", marginBottom: SPACE.md }}>
              <Select aria-label={t("folderFilter")} value={folderFilter} onChange={e => setFolderFilter(e.target.value)} style={selectStyle}>
                <option value="all">{t("allFolders", folders.length)}</option>
                <option value="unmatched">{t("notMatchedFolders", folders.filter(f => !f.tour_id).length)}</option>
                <option value="matched">{t("matchedFolders", folders.filter(f => !!f.tour_id).length)}</option>
              </Select>
              <span style={{ fontSize: TYPE.small, color: K.muted }}>{t("assignHint")}</span>
            </div>
            <div style={{ display: "grid", gap: SPACE.md }}>
              {shownFolders.map(f => (
                <Section bodyStyle={{ padding: `${SPACE.md} ${SPACE.lg}` }} key={`${f.country}|${f.folder_path}`}>
                  <div style={{ display: "flex", gap: SPACE.lg, alignItems: "center", flexWrap: "wrap" }}>
                    <Thumbs urls={f.sample} />
                    <div style={{ flex: 1, minWidth: 260 }}>
                      <div style={{ fontWeight: 600, color: K.ink, fontSize: TYPE.body }}>{f.folder_path || t("countryRoot")}</div>
                      <div style={{ fontSize: TYPE.small, color: K.muted }}>
                        {t("folderLine", f.country, f.photos, f.errors ? t("folderErrors", f.errors) : "")}
                      </div>
                      <div style={{ fontSize: TYPE.small, marginTop: SPACE.xs }}>
                        {f.tour_id
                          ? <>{t("tourLabel")} <b>{f.tour_name}</b> {f.manual && <Badge tone="info">{t("manual")}</Badge>}</>
                          : <Badge tone="warning">{t("noTour")}</Badge>}
                      </div>
                    </div>
                    {assignFolder && assignFolder.folder_path === f.folder_path && assignFolder.country === f.country ? (
                      <div style={{ display: "flex", gap: SPACE.xs, alignItems: "center" }}>
                        <Select aria-label={t("tourPicker")} value={pickTour} onChange={e => setPickTour(e.target.value)} style={{ ...selectStyle, maxWidth: 320 }}>
                          <option value="">{t("chooseTour")}</option>
                          {tourOpts.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}
                        </Select>
                        <Button size="sm" variant="primary" disabled={!pickTour || busy === f.folder_path} onClick={() => assignFolderTo(f)}>{t("save")}</Button>
                        <Button size="sm" onClick={() => setAssignFolder(null)}>{t("cancel")}</Button>
                      </div>
                    ) : (
                      <Button size="sm" onClick={() => openAssign(f)}>{f.tour_id ? t("changeTour") : t("assignTour")}</Button>
                    )}
                  </div>
                </Section>
              ))}
              {shownFolders.length === 0 && <div style={{ color: K.muted, fontSize: TYPE.small }}>{t("noFolders")}</div>}
            </div>
          </>
        )}

        <PanelTab tab={tab} country={country} mayBulk={mayBulk} review={{ refreshKey, counts: reviewCounts, onCounts: setReviewCounts }} />

        {tab === "gallery" && (
          <>
            <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", marginBottom: SPACE.md, flexWrap: "wrap" }}>
              <Select aria-label={t("statusFilter")} value={status} onChange={e => { setStatus(e.target.value); setOffset(0); }} style={selectStyle}>
                <option value="">{t("allStatuses")}</option>
                {Object.keys(STATUS_COLOR).map(s => <option key={s} value={s}>{statusLabel(s)}</option>)}
              </Select>
              <span style={{ fontSize: TYPE.small, color: K.muted }}>{t("photosCount", total)}</span>
              <div style={{ flex: 1 }} />
              <Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>{t("prev")}</Button>
              <Button size="sm" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>{t("next")}</Button>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))", gap: SPACE.md }}>
              {photos.map(p => (
                <Section padded={false} style={{ overflow: "hidden" }} key={p.id}>
                  {p.url_small
                    // eslint-disable-next-line @next/next/no-img-element -- public redirect URL, sized thumbnails
                    ? <a href={p.url_large ?? undefined} target="_blank" rel="noreferrer"><img src={p.url_small} alt={p.place_label ?? p.file_name} loading="lazy" style={{ width: "100%", height: 135, objectFit: "cover", display: "block", background: K.line2 }} /></a>
                    : <div style={{ height: 135, display: "grid", placeItems: "center", background: K.line2, color: K.muted, fontSize: TYPE.caption }}>{t("notStored")}</div>}
                  <div style={{ padding: `${SPACE.sm} ${SPACE.md}`, fontSize: TYPE.small }}>
                    <div style={{ display: "flex", gap: SPACE.xs, alignItems: "center", marginBottom: SPACE.xs }}>
                      <Badge tone={STATUS_COLOR[p.status] ?? "neutral"}>{statusLabel(p.status)}</Badge>
                      {p.match_source === "manual" && <Badge tone="info">{t("manual")}</Badge>}
                      {p.width && <span style={{ color: K.muted, fontFamily: mono, fontSize: TYPE.caption }}>{p.width}×{p.height}</span>}
                    </div>
                    <div style={{ fontWeight: 600, color: K.ink }} title={p.file_name}>{p.place_label || p.file_name}</div>
                    <div style={{ color: K.muted }} title={p.folder_path}>{p.country} · {p.tour_folder ?? t("countryRoot")}</div>
                    <div style={{ color: K.body, marginTop: SPACE.xs }}>{t("tourValue", p.tour_name ?? "—")}</div>
                    {p.destination_name && <div style={{ color: K.body }}>{t("placeValue", p.destination_name)}</div>}
                    {p.error && <div style={{ color: K.danger, fontFamily: mono, fontSize: TYPE.caption, marginTop: SPACE.xs }}>{p.error}</div>}
                    {p.status !== "rejected" && (
                      <div style={{ marginTop: SPACE.sm }}>
                        <Button size="sm" variant="ghost" disabled={busy === p.id} onClick={() => reject(p)}>{t("reject")}</Button>
                      </div>
                    )}
                  </div>
                </Section>
              ))}
            </div>
            {photos.length === 0 && <div style={{ color: K.muted, fontSize: TYPE.small }}>{t("noPhotos")}</div>}
          </>
        )}
      </PageFrame>
  );
}
