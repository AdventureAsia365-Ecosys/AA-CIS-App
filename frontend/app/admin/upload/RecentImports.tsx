"use client";
// app/admin/upload/RecentImports.tsx — the imports (GET /admin/upload-history), a kit DataTable (AA-1307). AA-1494: the
// server pages, searches and filters them; each names its tabs and its person, and offers its report (CSV) and its undo.
// Search and the time window live in the URL (AA-1235); a column sort orders the page shown.

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Copy, Download, RefreshCw, Undo2 } from "lucide-react";
import { useState } from "react";
import { TableInset } from "../_components/TableInset";
import {
  Badge, Button, DataTable, DateText, FilterBar, IconButton, K, LinkButton, SPACE, Section, TYPE, apiGet, mono, serif, space,
  useCanWrite, useIsPhone, useT, useToast, useUrlFilters, type ColumnDef, type Translator,
} from "../../_kit";
import { downloadFile } from "@/lib/awsBills";
import { phoneCardColumns } from "@/lib/tableSort";
import { uploadFileName } from "@/lib/uploadFileName";
import { IH } from "./ImportHistory.messages";
import { canUndo, historyUrl, reportUrl, type ImportHistory, type ImportRow } from "./importHistory";
import { sinceOf } from "./importWindow";
import { UP } from "./messages";
import { UndoImport } from "./UndoImport";

const PAGE_SIZE = 20;
const SEARCH_KEY = "upload_q";
const WHEN_KEY = "uploaded";

/** One page of the history. `refreshKey` changes when an import was saved; a new filter starts on the first page. */
function useHistoryPage(refreshKey: number, search: string, when: string) {
  const filter = `${search}|${when}`;
  const [at, setAt] = useState({ filter, index: 0, size: PAGE_SIZE });
  // The time the filter compares against: read once (an impure call is not allowed while rendering).
  const [now] = useState(() => Date.now());
  const index = at.filter === filter ? at.index : 0;
  const url = historyUrl({ index, size: at.size, search, since: sinceOf(when, now) });
  const list = useQuery({ queryKey: ["upload-history", url, refreshKey], queryFn: () => apiGet<ImportHistory>(url),
    placeholderData: keepPreviousData });
  return { list, index, size: at.size, move: (i: number, size: number) => setAt({ filter, index: i, size }) };
}

function CountBadge({ n, text }: { n: number | null; text: (n: number) => string }) {
  if (n) return <Badge tone="danger">{text(n)}</Badge>;
  return <span style={{ color: K.muted }}>{n === 0 ? "0" : "—"}</span>;
}

function FileCell({ h }: { h: ImportRow }) {
  const t = useT(IH);
  return (
    <div style={{ overflowWrap: "anywhere" }}>
      <div style={{ fontWeight: 500 }}>{uploadFileName(h.filename)}</div>
      {!!h.tabs?.length && <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("tabs", h.tabs.join(", "))}</div>}
      {h.undo?.state === "undone" && <Badge tone="neutral">{t("undone", h.undo.removed ?? 0)}</Badge>}
    </div>
  );
}

function RowActions({ h, onUndo }: { h: ImportRow; onUndo: (h: ImportRow) => void }) {
  const t = useT(IH);
  const toast = useToast();
  const canWrite = useCanWrite("content.write");
  const name = [uploadFileName(h.filename), ...(h.tabs ?? [])].join(", ");
  const batch = h.batch_id;
  if (!batch || (!h.report && !canUndo(h))) return <span style={{ color: K.muted }}>—</span>;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs, justifyContent: "flex-end" }}>
      {h.report && (
        <Button size="sm" variant="secondary" aria-label={t("reportFor", name)}
          onClick={() => void downloadFile(reportUrl(batch), `import-${batch.slice(0, 8)}.csv`).catch(() => toast.error(t("reportFailed")))}>
          <Download size={12} aria-hidden /> {t("report")}
        </Button>
      )}
      {canWrite && canUndo(h) && (
        <Button size="sm" variant="secondary" aria-label={t("undoFor", name)} onClick={() => onUndo(h)}>
          <Undo2 size={12} aria-hidden /> {t("undo")}
        </Button>
      )}
    </div>
  );
}

type Words = { t: Translator<(typeof UP)["en"]>; h: Translator<(typeof IH)["en"]> };

function columnsOf({ t, h: words }: Words, onCopy: (id: string) => void,
  onUndo: (h: ImportRow) => void): ColumnDef<ImportRow, unknown>[] {
  const muted = { color: K.muted };
  return [
    { id: "file", header: t("colFileName"), accessorFn: (h) => uploadFileName(h.filename).toLowerCase(),
      cell: ({ row: { original: h } }) => <FileCell h={h} /> },
    { id: "person", header: words("colPerson"), accessorFn: (h) => (h.imported_by ?? "").toLowerCase(), meta: { priority: 2 },
      cell: ({ row: { original: h } }) => h.imported_by ?? <span style={muted}>—</span> },
    { id: "uploaded", header: t("colUploadedAt"), accessorFn: (h) => h.parsed_at ?? "", meta: { priority: 1 },
      cell: ({ row: { original: h } }) => <DateText value={h.parsed_at} relative style={muted} /> },
    { id: "parsed", header: t("colParsed"), accessorFn: (h) => h.row_count ?? -1, meta: { align: "right", priority: 3 },
      cell: ({ row: { original: h } }) => h.row_count ?? "—" },
    { id: "landed", header: t("colLanded"), accessorFn: (h) => h.rows_landed ?? -1, meta: { align: "right", priority: 4 },
      cell: ({ row: { original: h } }) => h.rows_landed ?? "—" },
    { id: "dropped", header: t("colDropped"), accessorFn: (h) => h.rows_dropped ?? -1, meta: { align: "right", priority: 5 },
      cell: ({ row: { original: h } }) => <CountBadge n={h.rows_dropped} text={(n) => t("droppedN", n)} /> },
    { id: "errors", header: t("colParseErrors"), accessorKey: "parse_error_count", meta: { align: "right", priority: 6 },
      cell: ({ row: { original: h } }) => <CountBadge n={h.parse_error_count} text={(n) => t("errorsN", n)} /> },
    { id: "size", header: t("colFileSize"), accessorFn: (h) => h.file_size_kb ?? -1, meta: { align: "right" },
      cell: ({ row: { original: h } }) => <span style={muted}>{h.file_size_kb ? `${h.file_size_kb.toFixed(0)} KB` : "—"}</span> },
    { id: "batch", header: t("colBatchId"), enableSorting: false, meta: { align: "right" },
      cell: ({ row: { original: h } }) => h.batch_id ? (
        <LinkButton tone="muted" size="sm" weight="regular" onClick={() => onCopy(h.batch_id!)} title={t("copyBatch")}
          style={{ gap: SPACE.xs, fontFamily: mono, fontSize: TYPE.caption }}>
          {h.batch_id.slice(0, 8)}… <Copy size={10} aria-hidden />
        </LinkButton>
      ) : "—" },
    { id: "actions", header: words("colActions"), enableSorting: false, meta: { align: "right", priority: 7, hideLabelOnCard: true },
      cell: ({ row: { original: h } }) => <RowActions h={h} onUndo={onUndo} /> },
  ];
}

/** The title, the refresh button and the filters. */
function HistoryHead({ showFilter, onRefresh }: { showFilter: boolean; onRefresh: () => void }) {
  const t = useT(UP);
  return (
    <>
      <div style={{ padding: `${SPACE.md} ${space(5)}`, borderBottom: `1px solid ${K.line}`,
        display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <h2 style={{ margin: 0, fontFamily: serif, fontSize: TYPE.h3, fontWeight: 500, color: K.ink }}>{t("uploadHistory")}</h2>
        <IconButton variant="plain" size="sm" onClick={onRefresh} label={t("refresh")}><RefreshCw size={14} /></IconButton>
      </div>
      {showFilter && (
        <div style={{ padding: `${SPACE.sm} ${space(5)}`, borderBottom: `1px solid ${K.line}` }}>
          <FilterBar
            testId="upload-history-filters"
            search={{ key: SEARCH_KEY, placeholder: t("searchFilename") }}
            segments={[{
              key: WHEN_KEY, label: t("uploadedWhen"),
              options: [{ value: "", label: t("allTime") }, { value: "today", label: t("today") }, { value: "week", label: t("last7") }],
            }]}
          />
        </div>
      )}
    </>
  );
}

/** `onUndone`: an import was undone (its rows left Duplicate Review). */
export function RecentImports({ refreshKey, onUndone }: { refreshKey: number; onUndone: () => void }) {
  const t = useT(UP);
  const toast = useToast();
  const isPhone = useIsPhone();
  const words = useT(IH);
  const { get, setMany } = useUrlFilters();
  const search = get(SEARCH_KEY);
  const when = get(WHEN_KEY);
  const { list, index, size, move } = useHistoryPage(refreshKey, search, when);
  const [undoing, setUndoing] = useState<ImportRow | null>(null);
  const filtered = Boolean(search || when);
  const total = list.data?.total ?? 0;
  const copy = (id: string) => void navigator.clipboard.writeText(id)
    .then(() => toast.success(t("batchCopied"))).catch(() => toast.error(t("copyFailed")));

  return (
    <Section padded={false} style={{ marginTop: SPACE["2xl"] }}>
      <HistoryHead showFilter={filtered || total > 0} onRefresh={() => void list.refetch()} />
      <TableInset>
        <DataTable<ImportRow>
          tableId="upload-history"
          data={list.data?.sources ?? []}
          getRowId={(h) => h.id}
          loading={list.isPending}
          error={list.isError ? t("historyFailed") : null}
          onRetry={() => void list.refetch()}
          searchable={false}
          serverPagination={{ pageIndex: index, pageSize: size, total, onChange: move }}
          compact
          caption={t("uploadHistory")}
          emptyTitle={t("noUploads")}
          filtered={filtered}
          noMatchTitle={t("noUploadsMatch")}
          onClearFilters={() => setMany({ [SEARCH_KEY]: null, [WHEN_KEY]: null })}
          columns={phoneCardColumns(columnsOf({ t, h: words }, copy, setUndoing), "file", isPhone)}
        />
      </TableInset>
      {undoing && <UndoImport key={undoing.id} row={undoing} onClose={() => setUndoing(null)}
        onUndone={() => { setUndoing(null); onUndone(); }} />}
    </Section>
  );
}
