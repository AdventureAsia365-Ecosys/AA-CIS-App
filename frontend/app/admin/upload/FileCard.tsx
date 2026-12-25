"use client";
// app/admin/upload/FileCard.tsx — AA-1307: one card per file for the whole import: what was read, what is or will be
// saved, what waits for Duplicate Review, what is skipped, what failed. The card and its open preview stay while the
// file is saved; a failed file shows its reason at once with a Try again button.

import { ChevronDown, ChevronUp, FileText, RotateCcw } from "lucide-react";
import type { ReactNode } from "react";
import { TableInset } from "../_components/TableInset";
import {
  Badge, Button, Callout, K, LinkButton, SPACE, Section, Spinner, TYPE, space, useT, type Translator,
} from "../../_kit";
import { cardCounts, nothingNew, overTourLimit, type FileStatus, type ImportFile } from "./importFiles";
import { UP } from "./messages";
import { ParsedTours } from "./ParsedTours";
import { PreviewBadges, PreviewOutcome } from "./PreviewOutcome";
import { TENANT_ID } from "./importApi";
import { WorkbookTabsPanel } from "./WorkbookTabsPanel";
import type { ImportState } from "./useImport";

type UpT = Translator<(typeof UP)["en"]>;
const STATUS: Record<FileStatus, { label: keyof (typeof UP)["en"]; tone: "neutral" | "info" | "success" | "danger" }> = {
  pending: { label: "stPending", tone: "neutral" }, uploading: { label: "stUploading", tone: "info" },
  parsing: { label: "stParsing", tone: "info" }, parsed: { label: "stReady", tone: "success" },
  "blocked-file": { label: "stBlocked", tone: "danger" }, committing: { label: "stSaving", tone: "info" },
  done: { label: "stSaved", tone: "success" }, error: { label: "stError", tone: "danger" },
};
const BUSY: FileStatus[] = ["uploading", "parsing", "committing"];

function StatusBadge({ file, t }: { file: ImportFile; t: UpT }) {
  const s = STATUS[file.status];
  if (nothingNew(file)) return <Badge tone="info">{t("noNewAllDups")}</Badge>;
  return (
    <span role="status" style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
      {BUSY.includes(file.status) && <Spinner size={13} />}
      <Badge tone={s.tone}>{String(t(s.label as "stReady"))}</Badge>
    </span>
  );
}

function Counts({ file, t }: { file: ImportFile; t: UpT }) {
  const c = cardCounts(file);
  if (!c) return null;
  const saved = file.commitResult !== undefined;
  const cells: [string, number, string][] = [
    [t("cParsed"), c.parsed, K.ink],
    [saved ? t("cLanded") : t("cToSave"), c.landed, K.success],
    [t("cReview"), c.review, c.review ? K.accentDeep : K.muted],
    [t("cDropped"), c.dropped, c.dropped ? K.danger : K.muted],
    [t("cErrors"), c.failed, c.failed ? K.danger : K.muted],
  ];
  return (
    <dl data-testid="import-file-counts" style={{ display: "grid", gap: SPACE.sm, margin: 0, padding: `${SPACE.md} ${space(5)}`,
      gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 96px), 1fr))" }}>
      {cells.map(([label, value, color]) => (
        <div key={label}>
          <dt style={{ fontSize: TYPE.caption, color: K.muted }}>{label}</dt>
          <dd style={{ margin: 0, fontSize: TYPE.h3, fontWeight: 600, fontVariantNumeric: "tabular-nums", color }}>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Note({ tone, children, actions }: { tone: "danger" | "info"; children: ReactNode; actions?: ReactNode }) {
  return (
    <div style={{ padding: `0 ${space(5)} ${SPACE.md}` }}>
      <Callout tone={tone} role={tone === "danger" ? "alert" : "note"} actions={actions}>{children}</Callout>
    </div>
  );
}

/** A file that was read: over the limit of one save, or only partly checked by the preview. */
function ReadNote({ file, maxTours, t }: { file: ImportFile; maxTours: number; t: UpT }) {
  const found = file.parseResult?.tours_found ?? 0;
  const checked = file.parseResult?.tours_checked ?? found;
  if (overTourLimit(file, maxTours)) return <Note tone="danger">{t("overLimit", found, maxTours)}</Note>;
  return found > checked ? <Note tone="info">{t("partlyChecked", found, checked)}</Note> : null;
}

/** What a person must know about the file, always in view (not inside the details). */
function Notes({ file, maxTours, onRetry, t }: { file: ImportFile; maxTours: number; onRetry: () => void; t: UpT }) {
  switch (file.status) {
    case "error":
      return (
        <Note tone="danger" actions={<Button size="sm" onClick={onRetry}><RotateCcw size={12} /> {t("retryFile")}</Button>}>
          {file.commitError ?? file.parseError ?? t("uploadFailed")}
        </Note>
      );
    case "blocked-file":
      return <Note tone="danger">{file.parseResult?.message ?? t("fileBlocked")}</Note>;
    case "parsed":
      return <ReadNote file={file} maxTours={maxTours} t={t} />;
    default:
      return null;
  }
}

function CardHead({ file, flow, hasPreview, t }: { file: ImportFile; flow: ImportState; hasPreview: boolean; t: UpT }) {
  return (
    <div style={{ padding: `${SPACE.md} ${space(5)}`, display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap" }}>
      <FileText size={14} aria-hidden style={{ color: K.muted, flexShrink: 0 }} />
      <span style={{ flex: "1 1 160px", minWidth: 0, fontWeight: 600, fontSize: TYPE.body, color: K.ink, overflowWrap: "anywhere" }}>
        {file.file.name}
      </span>
      {file.status === "parsed" && <PreviewBadges result={file.parseResult} />}
      <StatusBadge file={file} t={t} />
      {hasPreview && (
        <LinkButton size="sm" aria-expanded={file.expanded} aria-controls={file.expanded ? `import-details-${file.id}` : undefined}
          onClick={() => flow.update(file.id, { expanded: !file.expanded })}>
          {file.expanded ? <>{t("hideDetails")} <ChevronUp size={14} /></> : <>{t("showDetails")} <ChevronDown size={14} /></>}
        </LinkButton>
      )}
    </div>
  );
}

function Details({ file, flow, t }: { file: ImportFile; flow: ImportState; t: UpT }) {
  const tours = file.parseResult?.tours ?? [];
  return (
    <div id={`import-details-${file.id}`} style={{ borderTop: `1px solid ${K.line}` }}>
      <WorkbookTabsPanel file={file} maxTours={flow.maxTours} tenantId={TENANT_ID} onUpdate={flow.update} onFailed={() => void flow.retryLimits()} />
      {tours.length > 0 && (
        <div>
          <div style={{ padding: `${SPACE.sm} ${space(5)} ${SPACE.xs}`, fontSize: TYPE.caption, fontWeight: 700,
            textTransform: "uppercase", letterSpacing: "0.12em", color: K.muted }}>{t("readyTours")}</div>
          <TableInset>
            <ParsedTours tours={tours} />
          </TableInset>
        </div>
      )}
      <PreviewOutcome result={file.parseResult} />
    </div>
  );
}

const failed = (f: ImportFile) => f.status === "error" || f.status === "blocked-file";

export function FileCard({ file, flow }: { file: ImportFile; flow: ImportState }) {
  const t = useT(UP);
  const hasPreview = file.parseResult?.status === "parsed";
  return (
    <Section padded={false} style={failed(file) ? { border: `1px solid ${K.danger}` } : undefined}>
      <div data-testid="import-file-card">
        <CardHead file={file} flow={flow} hasPreview={hasPreview} t={t} />
        <Counts file={file} t={t} />
        <Notes file={file} maxTours={flow.limits?.max_tours ?? 0} onRetry={() => flow.retry(file)} t={t} />
        {hasPreview && file.expanded && <Details file={file} flow={flow} t={t} />}
      </div>
    </Section>
  );
}
