"use client";
// app/admin/photos/PhotoImportPanel.tsx — AA-1367 (business owner D6 / D7 / D13): the "Import sheet" tab of Content ›
// Photos. Two parts:
//   1. Folder names: per country, how many Drive tour folders the last sync matched by the tour SKU, by the tour name
//      only (still to rename), by hand or not at all, and the active tours without a SKU (GET /admin/photos/sku-report).
//   2. Photo import sheet: download the prefilled template of the chosen country, then check a filled file (DRY RUN,
//      nothing saved) and import it (refused while a row has an error; importing the same file again changes nothing).
//      API: GET /admin/photos/import/template, POST /admin/photos/import (JSON + base64: the API Gateway is not binary
//      safe, like the reference prices import).

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Badge, Button, DataTable, Eyebrow, Input, K, Section, SPACE, TYPE, mono, useT, useToast, type ColumnDef, type Tone,
} from "../../_kit";
import { errorMessage, fromBase64, toBase64 } from "../../../lib/referencePrices";
import { PI } from "./PhotoImportPanel.messages";

type CountryReport = {
  country: string; tours: number; tours_with_sku: number; tours_without_sku: number; folders_sku: number;
  folders_name: number; folders_manual: number; folders_unmatched: number; folders_sku_duplicate: number;
  folders_sku_conflict?: number;
};
type RenameFolder = {
  country: string; folder_path: string; folder: string | null; photos: number; rule: string; tour_name: string | null;
  tour_sku: string | null; folder_sku: string | null; folder_skus?: string[];
};
type NoSkuTour = { tour_id: string; name: string; country: string };
type Report = {
  countries: CountryReport[]; folders_to_rename: RenameFolder[]; folders_to_rename_total: number;
  tours_without_sku: NoSkuTour[]; tours_without_sku_total: number; duplicate_skus: { sku: string; tours: number }[];
};
type ImportRow = {
  line: number; country: string | null; kind: string | null; sku: string | null; file_name: string | null;
  action: "update" | "unchanged" | "skipped" | "error"; errors: string[]; warnings: string[]; replaces: string | null;
};
type ImportSummary = { rows: number; changes: number; unchanged: number; skipped: number; errors: number; warnings: number };
type ImportResult = { dry_run: boolean; applied: number; summary: ImportSummary; rows: ImportRow[] };

const BASE = "/api/admin/photos";
const MAX_FILE = 5 * 1024 * 1024;   // technical-constant: the API Gateway request size
const RULE_TONE: Record<string, Tone> = { name: "warning", unmatched: "neutral", sku_duplicate: "danger", sku_conflict: "danger" };
const ACTION_TONE: Record<string, Tone> = { update: "info", unchanged: "neutral", skipped: "neutral", error: "danger" };
const RULE_LABEL: Record<string, "ruleName" | "ruleUnmatched" | "ruleDuplicate" | "ruleConflict"> = {
  name: "ruleName", unmatched: "ruleUnmatched", sku_duplicate: "ruleDuplicate", sku_conflict: "ruleConflict",
};
const ACTION_LABEL: Record<string, "actUpdate" | "actUnchanged" | "actSkipped" | "actError"> = {
  update: "actUpdate", unchanged: "actUnchanged", skipped: "actSkipped", error: "actError",
};

async function call<T>(method: string, path: string, body?: unknown):
  Promise<{ ok: true; body: T } | { ok: false; message: string; detail?: unknown }> {
  try {
    const r = await fetch(`${BASE}${path}`, {
      method, headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    const json = await r.json().catch(() => null);
    if (r.ok) return { ok: true, body: json as T };
    const detail = (json as { detail?: unknown } | null)?.detail;
    return { ok: false, message: errorMessage(detail, r.status), detail };
  } catch (e) {
    return { ok: false, message: (e as Error).message || "Network error" };
  }
}

function RenameReport({ country }: { country: string }) {
  const t = useT(PI);
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    const r = await call<Report>("GET", `/sku-report${country ? `?country=${encodeURIComponent(country)}` : ""}`);
    if (r.ok) { setReport(r.body); setError(null); } else setError(r.message);
  }, [country]);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount / country change, like the page's tabs
  useEffect(() => { void load(); }, [load]);

  const countryColumns = useMemo<ColumnDef<CountryReport, unknown>[]>(() => [
    { id: "country", header: t("colCountry"), accessorKey: "country" },
    { id: "sku", header: t("colToursWithSku"), accessorKey: "tours_with_sku",
      cell: ({ row }) => <span style={{ fontFamily: mono }}>{row.original.tours_with_sku}/{row.original.tours}</span> },
    { id: "bySku", header: t("colBySku"), accessorKey: "folders_sku" },
    { id: "byName", header: t("colByName"), accessorKey: "folders_name",
      cell: ({ row }) => <span style={{ color: row.original.folders_name ? K.amber : undefined }}>{row.original.folders_name}</span> },
    { id: "manual", header: t("colByHand"), accessorKey: "folders_manual" },
    { id: "none", header: t("colNotMatched"), accessorKey: "folders_unmatched" },
    { id: "dup", header: t("colDuplicate"), accessorKey: "folders_sku_duplicate",
      cell: ({ row }) => <span style={{ color: row.original.folders_sku_duplicate ? K.danger : undefined }}>{row.original.folders_sku_duplicate}</span> },
    { id: "conflict", header: t("colConflict"), accessorKey: "folders_sku_conflict",
      cell: ({ row }) => <span style={{ color: row.original.folders_sku_conflict ? K.danger : undefined }}>{row.original.folders_sku_conflict ?? 0}</span> },
  ], [t]);
  const folderColumns = useMemo<ColumnDef<RenameFolder, unknown>[]>(() => [
    { id: "folder", header: t("colFolder"), accessorKey: "folder_path",
      cell: ({ row }) => <span style={{ overflowWrap: "anywhere" }}>{row.original.folder_path}</span> },
    { id: "country", header: t("colCountry"), accessorKey: "country" },
    { id: "rule", header: t("colMatch"), accessorKey: "rule",
      cell: ({ row }) => (
        <span>
          <Badge tone={RULE_TONE[row.original.rule] ?? "neutral"}>{RULE_LABEL[row.original.rule] ? t(RULE_LABEL[row.original.rule]) : row.original.rule}</Badge>
          {row.original.folder_skus && row.original.folder_skus.length > 0 && (
            <span style={{ fontFamily: mono, marginLeft: SPACE.xs }}>{row.original.folder_skus.join(" / ")}</span>
          )}
        </span>
      ) },
    { id: "tour", header: t("colTourNow"), enableSorting: false,
      cell: ({ row }) => row.original.tour_name ?? "—" },
    { id: "newName", header: t("colRenameTo"), enableSorting: false,
      cell: ({ row }) => row.original.tour_sku
        ? <span style={{ fontFamily: mono }}>{row.original.tour_sku}</span>
        : <span style={{ color: K.muted }}>{t("noSkuYet")}</span> },
    { id: "photos", header: t("colPhotos"), accessorKey: "photos" },
  ], [t]);

  if (error) return <div role="alert" style={{ color: K.danger, fontSize: TYPE.small }}>{error}</div>;
  if (!report) return <div style={{ color: K.muted, fontSize: TYPE.small }}>{t("loading")}</div>;
  return (
    <div style={{ display: "grid", gap: SPACE.md }}>
      <p style={{ margin: 0, fontSize: TYPE.small, color: K.body, lineHeight: 1.5 }}>{t("renameIntro")}</p>
      <DataTable<CountryReport> tableId="photos-sku-countries" data={report.countries} columns={countryColumns}
        getRowId={(c) => c.country} searchable={false} paginate={false} compact />
      <Eyebrow>{t("toRename", report.folders_to_rename_total)}</Eyebrow>
      <DataTable<RenameFolder> tableId="photos-sku-rename" data={report.folders_to_rename} columns={folderColumns}
        getRowId={(f) => `${f.country}|${f.folder_path}`} paginate={false} maxBodyHeight={360} compact
        emptyTitle={t("allRenamed")} />
      <div style={{ fontSize: TYPE.small, color: K.body }}>
        {t("toursWithoutSku", report.tours_without_sku_total)}
        {report.duplicate_skus.length > 0 && (
          <span style={{ color: K.danger }}> {t("duplicateSkus", report.duplicate_skus.map((d) => d.sku).join(", "))}</span>
        )}
      </div>
    </div>
  );
}

function ImportSheet({ country }: { country: string }) {
  const t = useT(PI);
  const toast = useToast();
  const [file, setFile] = useState<{ name: string; b64: string } | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);

  const download = async () => {
    setBusy("template");
    const r = await call<{ filename: string; content_base64: string; content_type: string }>(
      "GET", `/import/template?country=${encodeURIComponent(country)}`);
    setBusy(null);
    if (!r.ok) { toast.error(r.message); return; }
    const url = URL.createObjectURL(new Blob([fromBase64(r.body.content_base64) as BlobPart], { type: r.body.content_type }));
    const a = document.createElement("a");
    a.href = url;
    a.download = r.body.filename;
    a.click();
    URL.revokeObjectURL(url);
  };
  const pick = async (f: File | undefined) => {
    setResult(null);
    setError(null);
    if (!f) { setFile(null); return; }
    if (f.size > MAX_FILE) { setFile(null); setError(t("fileTooBig")); return; }
    setFile({ name: f.name, b64: toBase64(new Uint8Array(await f.arrayBuffer())) });
  };
  const send = async (dryRun: boolean) => {
    if (!file) return;
    setBusy(dryRun ? "check" : "apply");
    setError(null);
    const r = await call<ImportResult>("POST", "/import", { file_base64: file.b64, dry_run: dryRun });
    setBusy(null);
    if (!r.ok) {
      const d = r.detail as { summary?: ImportSummary; rows?: ImportRow[] } | undefined;
      if (d?.rows && d.summary) setResult({ dry_run: true, applied: 0, summary: d.summary, rows: d.rows });
      setError(r.message);
      return;
    }
    setResult(r.body);
    if (!dryRun) toast.success(t("importDone", r.body.applied));
  };

  return (
    <div style={{ display: "grid", gap: SPACE.md, fontSize: TYPE.small, color: K.body }}>
      <p style={{ margin: 0, lineHeight: 1.5 }}>{t("importIntro")}</p>
      <ImportActions country={country} busy={busy} hasFile={!!file} canApply={canApplyImport(result, busy)}
        onTemplate={() => void download()} onPick={(f) => void pick(f)} onSend={(dry) => void send(dry)} />
      {result && <ImportResultView result={result} />}
      {error && <span role="alert" style={{ color: K.danger }}>{error}</span>}
    </div>
  );
}

type Busy = "template" | "check" | "apply" | null;

/** Import is offered only after a clean check that would change something. */
function canApplyImport(result: ImportResult | null, busy: Busy): boolean {
  return !!result && result.dry_run && result.summary.errors === 0 && result.summary.changes > 0 && !busy;
}

function ImportActions({ country, busy, hasFile, canApply, onTemplate, onPick, onSend }: {
  country: string; busy: Busy; hasFile: boolean; canApply: boolean; onTemplate: () => void;
  onPick: (f: File | undefined) => void; onSend: (dryRun: boolean) => void;
}) {
  const t = useT(PI);
  const templateLabel = busy === "template" ? t("preparing") : country ? t("downloadTemplate", country) : t("pickCountry");
  return (
    <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
      <Button size="sm" onClick={onTemplate} disabled={!country || !!busy} testId="photo-import-template">
        {templateLabel}
      </Button>
      <Input type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        onChange={(e) => onPick(e.target.files?.[0])} disabled={!!busy} aria-label={t("chooseFile")} />
      <Button size="sm" variant="secondary" onClick={() => onSend(true)} disabled={!hasFile || !!busy}
        testId="photo-import-check">{busy === "check" ? t("checking") : t("dryRun")}</Button>
      <Button size="sm" variant="primary" onClick={() => onSend(false)} disabled={!canApply}
        testId="photo-import-apply">{busy === "apply" ? t("applying") : t("applyImport")}</Button>
    </div>
  );
}

/** The rows worth reading: changes, errors and any row with a warning (not the skipped / unchanged ones). */
function rowsToShow(rows: ImportRow[]): ImportRow[] {
  return rows.filter((r) => (r.action !== "skipped" && r.action !== "unchanged") || r.warnings.length > 0);
}

function ResultCell({ row }: { row: ImportRow }) {
  const t = useT(PI);
  return (
    <div style={{ display: "grid", gap: SPACE["2xs"] }}>
      <span><Badge tone={ACTION_TONE[row.action] ?? "neutral"}>{t(ACTION_LABEL[row.action] ?? "actError")}</Badge>
        {row.replaces && <span style={{ color: K.muted }}> {t("replacesCover")}</span>}</span>
      {row.errors.map((e) => <span key={e} style={{ color: K.danger }}>{e}</span>)}
      {row.warnings.map((w) => <span key={w} style={{ color: K.amber }}>{w}</span>)}
    </div>
  );
}

function ImportResultView({ result }: { result: ImportResult }) {
  const t = useT(PI);
  const shown = useMemo(() => rowsToShow(result.rows), [result]);
  const columns = useMemo<ColumnDef<ImportRow, unknown>[]>(() => [
    { id: "line", header: t("colLine"), accessorKey: "line" },
    { id: "file", header: t("colFile"), enableSorting: false,
      cell: ({ row }) => <span style={{ overflowWrap: "anywhere" }}>{row.original.file_name ?? "—"}</span> },
    { id: "sku", header: t("colSku"), accessorKey: "sku", cell: ({ row }) => row.original.sku ?? "—" },
    { id: "result", header: t("colResult"), enableSorting: false, cell: ({ row }) => <ResultCell row={row.original} /> },
  ], [t]);
  const s = result.summary;
  return (
    <div role="status" style={{ display: "grid", gap: SPACE.sm }}>
      <strong style={{ color: K.ink }}>
        {result.dry_run ? t("checkSummary", s.rows, s.changes, s.unchanged, s.skipped, s.errors) : t("importDone", result.applied)}
      </strong>
      {s.errors > 0 && <span style={{ color: K.danger }}>{t("fixErrors")}</span>}
      {shown.length > 0 && (
        <DataTable<ImportRow> tableId="photos-import-rows" data={shown} columns={columns}
          getRowId={(r) => String(r.line)} paginate={false} maxBodyHeight={360} compact />
      )}
    </div>
  );
}

export function PhotoImportPanel({ country }: { country: string }) {
  const t = useT(PI);
  return (
    <div style={{ display: "grid", gap: SPACE.lg }}>
      <Section>
        <Eyebrow>{t("renameTitle")}</Eyebrow>
        <RenameReport country={country} />
      </Section>
      <Section>
        <Eyebrow>{t("importTitle")}</Eyebrow>
        <ImportSheet country={country} />
      </Section>
    </div>
  );
}
