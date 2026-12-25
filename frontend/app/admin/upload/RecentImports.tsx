"use client";
// app/admin/upload/RecentImports.tsx — the latest imports (GET /admin/upload-history), a sortable kit DataTable
// (AA-1307; was "Upload history" in page.tsx). Search and the time window live in the URL (AA-1235).

import { Copy, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { TableInset } from "../_components/TableInset";
import {
  Badge, DataTable, DateText, FilterBar, IconButton, K, LinkButton, SPACE, Section, TYPE, mono, serif, space, useIsPhone, useT,
  useToast, useUrlFilters, type ColumnDef, type Translator,
} from "../../_kit";
import { phoneCardColumns } from "@/lib/tableSort";
import { uploadFileName } from "@/lib/uploadFileName";
import { inWindow, type ImportWindow } from "./importWindow";
import { UP } from "./messages";

const PAGE_SIZE = 10;
const SEARCH_KEY = "upload_q";
const WHEN_KEY = "uploaded";

interface UploadHistoryItem {
  id: string;
  filename: string;
  file_size_kb: number | null;
  // AA-344: row_count is the PARSED count; rows_landed is what reached raw_tours (rows_dropped = parsed - landed). Both
  // are null for a source ingested before migration 091.
  row_count: number | null;
  rows_landed: number | null;
  rows_dropped: number | null;
  parsed_at: string | null;
  parse_error_count: number;
  batch_id: string | null;
}

/** The rows; a failed read is an error with a retry, never an empty list. */
function useHistoryRows(refreshKey: number) {
  const t = useT(UP);
  const [rows, setRows] = useState<UploadHistoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => fetch("/api/admin/upload-history")
    .then(async (r) => { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
    .then((d) => { setRows(d.sources || []); setError(null); })
    .catch(() => setError(t("historyFailed")))
    .finally(() => setLoading(false)), [t]);
  useEffect(() => { void load(); }, [load, refreshKey]);
  return { rows, loading, error, load };
}

function CountBadge({ n, text }: { n: number | null; text: (n: number) => string }) {
  if (n) return <Badge tone="danger">{text(n)}</Badge>;
  return <span style={{ color: K.muted }}>{n === 0 ? "0" : "—"}</span>;
}

function columnsOf(t: Translator<(typeof UP)["en"]>, onCopy: (id: string) => void): ColumnDef<UploadHistoryItem, unknown>[] {
  const muted = { color: K.muted };
  return [
    { id: "file", header: t("colFileName"), accessorFn: (h) => uploadFileName(h.filename).toLowerCase(),
      cell: ({ row: { original: h } }) => <span style={{ fontWeight: 500, overflowWrap: "anywhere" }}>{uploadFileName(h.filename)}</span> },
    { id: "uploaded", header: t("colUploadedAt"), accessorFn: (h) => h.parsed_at ?? "", meta: { priority: 1 },
      cell: ({ row: { original: h } }) => <DateText value={h.parsed_at} relative style={muted} /> },
    { id: "parsed", header: t("colParsed"), accessorFn: (h) => h.row_count ?? -1, meta: { align: "right", priority: 2 },
      cell: ({ row: { original: h } }) => h.row_count ?? "—" },
    { id: "landed", header: t("colLanded"), accessorFn: (h) => h.rows_landed ?? -1, meta: { align: "right", priority: 3 },
      cell: ({ row: { original: h } }) => h.rows_landed ?? "—" },
    { id: "dropped", header: t("colDropped"), accessorFn: (h) => h.rows_dropped ?? -1, meta: { align: "right", priority: 4 },
      cell: ({ row: { original: h } }) => <CountBadge n={h.rows_dropped} text={(n) => t("droppedN", n)} /> },
    { id: "errors", header: t("colParseErrors"), accessorKey: "parse_error_count", meta: { align: "right", priority: 5 },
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
  ];
}

export function RecentImports({ refreshKey }: { refreshKey: number }) {
  const t = useT(UP);
  const toast = useToast();
  const isPhone = useIsPhone();
  const { rows, loading, error, load } = useHistoryRows(refreshKey);
  const { get, setMany } = useUrlFilters();
  const search = get(SEARCH_KEY).toLowerCase();
  const when = get(WHEN_KEY);
  // The time the filter compares against: read once (an impure call is not allowed while rendering).
  const [now] = useState(() => Date.now());
  const shown = rows.filter((h) => uploadFileName(h.filename).toLowerCase().includes(search)
    && inWindow(h.parsed_at, when as ImportWindow, now));
  const copy = (id: string) => void navigator.clipboard.writeText(id)
    .then(() => toast.success(t("batchCopied"))).catch(() => toast.error(t("copyFailed")));

  return (
    <Section padded={false} style={{ marginTop: SPACE["2xl"] }}>
      <div style={{ padding: `${SPACE.md} ${space(5)}`, borderBottom: `1px solid ${K.line}`,
        display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <h2 style={{ margin: 0, fontFamily: serif, fontSize: TYPE.h3, fontWeight: 500, color: K.ink }}>{t("uploadHistory")}</h2>
        <IconButton variant="plain" size="sm" onClick={() => void load()} label={t("refresh")}><RefreshCw size={14} /></IconButton>
      </div>
      {rows.length > 0 && (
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
      <TableInset>
        <DataTable<UploadHistoryItem>
          tableId="upload-history"
          data={shown}
          getRowId={(h) => h.id}
          loading={loading}
          error={error}
          onRetry={() => void load()}
          searchable={false}
          pageSize={PAGE_SIZE}
          compact
          caption={t("uploadHistory")}
          emptyTitle={t("noUploads")}
          filtered={Boolean(search || when)}
          noMatchTitle={t("noUploadsMatch")}
          onClearFilters={() => setMany({ [SEARCH_KEY]: null, [WHEN_KEY]: null })}
          columns={phoneCardColumns(columnsOf(t, copy), "file", isPhone)}
        />
      </TableInset>
    </Section>
  );
}
