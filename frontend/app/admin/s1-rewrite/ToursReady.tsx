"use client";
// app/admin/s1-rewrite/ToursReady.tsx — the imported tours that wait for a rewrite, with their trash and restore. Moved
// from the import page (AA-1307): same routes, same actions, same URL filters (ready_country, ready_file: an old link of
// the import page is redirected here, next.config.ts). "Rewrite" selects the tour in the run list of this page.

import { ArrowRight, RefreshCw, RotateCcw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { TableInset } from "../_components/TableInset";
import {
  Badge, Button, DataTable, DateText, FilterBar, IconButton, K, SPACE, Section, TYPE, serif, space, useConfirm, useIsPhone,
  useT, useToast, useUrlFilters, type ColumnDef, type Translator,
} from "../../_kit";
import { phoneCardColumns } from "@/lib/tableSort";
import { uploadFileName } from "@/lib/uploadFileName";
import { anchorScroll, type AnchorScroll } from "./anchorScroll";
import { TR } from "./toursReady.messages";

const PAGE_SIZE = 10;
const COUNTRY_KEY = "ready_country";
const FILE_KEY = "ready_file";
export const READY_ANCHOR = "tours-ready";

interface TourReadyItem {
  tour_id: string;
  src_name: string;
  country: string | null;
  ingest_at: string | null;
  filename: string | null;
  deleted_at?: string | null;
}
type T = Translator<(typeof TR)["en"]>;
type Column = ColumnDef<TourReadyItem, unknown>;

/** One list of tours: its rows, a loader and an error with a retry (a failed read is never an empty list). */
function useTourList(path: string, failed: string) {
  const [tours, setTours] = useState<TourReadyItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => fetch(path)
    .then(async (r) => { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
    .then((d) => { setTours(d.tours || []); setError(null); })
    .catch(() => setError(failed))
    .finally(() => setLoading(false)), [path, failed]);
  useEffect(() => { void load(); }, [load]);
  return { tours, loading, error, load };
}

/** PATCH /admin/tours/{id}/trash or /restore; a refusal shows the server's reason. True when it worked. */
function useMove(onMoved: () => void) {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const move = async (tourId: string, action: "trash" | "restore", failed: string) => {
    setBusy(tourId);
    try {
      const r = await fetch(`/api/admin/tours/${tourId}/${action}`, { method: "PATCH" });
      if (r.ok) { onMoved(); return; }
      const err = await r.json().catch(() => ({}));
      toast.error(typeof err.detail === "string" ? err.detail : failed);
    } catch {
      toast.error(failed);
    } finally { setBusy(null); }
  };
  return { busy, move };
}

const name = (t: T): Column => ({
  id: "name", header: t("colTourName"), accessorFn: (r) => (r.src_name || "").toLowerCase(),
  cell: ({ row: { original: r } }) => <span style={{ fontWeight: 600, color: K.ink, overflowWrap: "anywhere" }}>{r.src_name || "—"}</span>,
});
const country = (t: T): Column => ({
  id: "country", header: t("colCountry"), accessorFn: (r) => r.country ?? "", cell: ({ row: { original: r } }) => r.country || "—",
});
const when = (id: string, header: string, at: (r: TourReadyItem) => string | null | undefined): Column => ({
  id, header, accessorFn: (r) => at(r) ?? "",
  cell: ({ row: { original: r } }) => <DateText value={at(r)} relative style={{ color: K.muted }} />,
});

function readyColumns(t: T, busy: string | null, onRewrite: (id: string) => boolean, onTrash: (r: TourReadyItem) => void): Column[] {
  return [
    name(t), country(t),
    { id: "file", header: t("colSourceFile"), accessorFn: (r) => uploadFileName(r.filename).toLowerCase(),
      cell: ({ row: { original: r } }) => <span style={{ color: K.muted, overflowWrap: "anywhere" }}>{uploadFileName(r.filename)}</span> },
    when("ingested", t("colIngestedAt"), (r) => r.ingest_at),
    { id: "action", header: t("colAction"), enableSorting: false, meta: { hideLabelOnCard: true }, cell: ({ row: { original: r } }) => (
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.md }}>
        <a href={`/admin/s1-rewrite?tour_id=${r.tour_id}`}
          onClick={(e) => {
            if (e.ctrlKey || e.metaKey || e.shiftKey) return;   // a new tab opens the deep link
            if (onRewrite(r.tour_id)) e.preventDefault();       // else the link opens the page on this tour
          }}
          style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.accentDeep, display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
          {t("rewrite")} <ArrowRight size={11} aria-hidden />
        </a>
        <Button size="sm" variant="danger" onClick={() => onTrash(r)} disabled={busy === r.tour_id} title={t("trashTitle")}>
          <Trash2 size={11} /> {t("trash")}
        </Button>
      </div>) },
  ];
}

/** The trash: read when it is opened. */
function Trashed({ t, onRestored }: { t: T; onRestored: () => void }) {
  const isPhone = useIsPhone();
  const list = useTourList("/api/admin/tours-trashed", t("trashedFailed"));
  const { busy, move } = useMove(() => { void list.load(); onRestored(); });
  const columns: Column[] = [
    name(t), country(t), when("trashedAt", t("colTrashedAt"), (r) => r.deleted_at),
    { id: "restore", header: t("colAction"), enableSorting: false, meta: { hideLabelOnCard: true }, cell: ({ row: { original: r } }) => (
      <Button size="sm" variant="ghost" onClick={() => void move(r.tour_id, "restore", t("restoreFailed"))}
        disabled={busy === r.tour_id} title={t("restoreTitle")}>
        <RotateCcw size={11} /> {t("restore")}
      </Button>) },
  ];
  return (
    <div style={{ borderTop: `2px dashed ${K.dangerBorder}` }}>
      <h3 style={{ margin: 0, padding: `${SPACE.sm} ${space(5)}`, background: K.dangerTint, display: "flex", alignItems: "center",
        gap: SPACE.sm, fontSize: TYPE.caption, fontWeight: 600, color: K.danger }}>
        <Trash2 size={13} aria-hidden /> {t("trashedTours")} {!list.loading && `(${list.tours.length})`}
      </h3>
      <TableInset>
        <DataTable<TourReadyItem> tableId="upload-trashed" data={list.tours} getRowId={(r) => r.tour_id} loading={list.loading}
          error={list.error} onRetry={() => void list.load()} searchable={false} pageSize={PAGE_SIZE} compact
          caption={t("trashedTours")} emptyTitle={t("noTrashed")} columns={phoneCardColumns(columns, "name", isPhone)} />
      </TableInset>
    </div>
  );
}

const distinct = (values: (string | null)[]) => Array.from(new Set(values.filter((v): v is string => Boolean(v)))).sort();

/** Lands the link of the import result on this section (anchorScroll.ts). The run list above is loaded before this
 * section is drawn, so only its own rows are waited for. */
function useAnchorScroll(loaded: boolean) {
  const section = useRef<HTMLDivElement>(null);
  const scroll = useRef<AnchorScroll | null>(null);
  useEffect(() => {
    const own = anchorScroll(window, READY_ANCHOR);
    scroll.current = own;
    return () => own.cancel();
  }, []);
  useEffect(() => { scroll.current?.to(section.current, loaded); }, [loaded]);
  return section;
}

export function ToursReady({ onRewrite, onChanged }: {
  onRewrite: (tourId: string) => boolean;   // select the tour in the run list; false = the page cannot, follow the link
  onChanged: () => void;                 // a tour left or came back: the run list reads its rows again
}) {
  const t = useT(TR);
  const isPhone = useIsPhone();
  const list = useTourList("/api/admin/tours-ready", t("readyFailed"));
  const anchor = useAnchorScroll(!list.loading);
  const [showTrashed, setShowTrashed] = useState(false);
  const [trashKey, setTrashKey] = useState(0);
  const reload = () => { void list.load(); onChanged(); };
  const { busy, move } = useMove(() => { reload(); setTrashKey((k) => k + 1); });
  const { confirm, confirmDialog } = useConfirm();
  const { get, setMany } = useUrlFilters();
  const byCountry = get(COUNTRY_KEY);
  const byFile = get(FILE_KEY);
  const shown = list.tours.filter((r) => (!byCountry || r.country === byCountry) && (!byFile || r.filename === byFile));

  async function trash(r: TourReadyItem) {
    const ok = await confirm({ title: t("confirmTrash"), objectLabel: t("tourObject"), object: r.src_name || t("thisTour"),
      consequence: t("trashConsequence"), confirmLabel: t("trashAction"), destructive: true });
    if (ok) await move(r.tour_id, "trash", t("trashFailed"));
  }

  return (
    <div ref={anchor} id={READY_ANCHOR} data-testid="tours-ready">
      <Section padded={false} style={{ marginTop: SPACE.xl }}>
        {confirmDialog}
        <div style={{ padding: `${SPACE.md} ${space(5)}`, borderBottom: `1px solid ${K.line}`, display: "flex", flexWrap: "wrap",
          alignItems: "center", justifyContent: "space-between", gap: SPACE.md }}>
          <div style={{ minWidth: 0, flex: "1 1 240px" }}>
            <h2 style={{ margin: 0, display: "flex", alignItems: "center", gap: SPACE.sm, fontFamily: serif, fontSize: TYPE.h3,
              fontWeight: 500, color: K.ink }}>
              {t("toursReady")} {!list.loading && <Badge tone="accent">{shown.length}</Badge>}
            </h2>
            <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("intro")}</div>
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.md }}>
            <Button size="sm" variant={showTrashed ? "danger" : "ghost"} aria-pressed={showTrashed} onClick={() => setShowTrashed(!showTrashed)}>
              {showTrashed ? t("hideTrashed") : t("showTrashed")}
            </Button>
            <IconButton variant="plain" size="sm" onClick={() => void list.load()} label={t("refresh")}><RefreshCw size={14} /></IconButton>
            <a href="/admin/upload" style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.accentDeep }}>{t("goToImport")}</a>
          </div>
        </div>
        {list.tours.length > 0 && (
          <div style={{ padding: `${SPACE.sm} ${space(5)}`, borderBottom: `1px solid ${K.line}` }}>
            <FilterBar
              testId="upload-ready-filters"
              selects={[
                { key: COUNTRY_KEY, label: t("colCountry"), allLabel: t("allCountries"),
                  options: distinct(list.tours.map((r) => r.country)).map((c) => ({ value: c, label: c })) },
                { key: FILE_KEY, label: t("colSourceFile"), allLabel: t("allFiles"), width: 220,
                  options: distinct(list.tours.map((r) => r.filename)).map((f) => ({ value: f, label: uploadFileName(f) })) },
              ]}
            />
          </div>
        )}
        <TableInset>
          <DataTable<TourReadyItem> tableId="upload-tours-ready" data={shown} getRowId={(r) => r.tour_id} loading={list.loading}
            error={list.error} onRetry={() => void list.load()} searchable={false} pageSize={PAGE_SIZE} compact
            caption={t("toursReady")} emptyTitle={t("noToursReady")} filtered={Boolean(byCountry || byFile)}
            noMatchTitle={t("noToursMatch")} onClearFilters={() => setMany({ [COUNTRY_KEY]: null, [FILE_KEY]: null })}
            columns={phoneCardColumns(readyColumns(t, busy, onRewrite, trash), "name", isPhone)} />
        </TableInset>
        {showTrashed && <Trashed key={trashKey} t={t} onRestored={reload} />}
      </Section>
    </div>
  );
}
