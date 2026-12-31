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
import type { JobProgress } from "./importJob";
import { MatchListPanel } from "./MatchListPanel";
import { UP } from "./messages";
import { ParsedTours } from "./ParsedTours";
import { PreviewBadges, PreviewOutcome } from "./PreviewOutcome";
import { WorkbookTabsPanel } from "./WorkbookTabsPanel";
import type { ImportState } from "./useImport";

type UpT = Translator<(typeof UP)["en"]>;
const STATUS: Record<FileStatus, { label: keyof (typeof UP)["en"]; tone: "neutral" | "info" | "success" | "danger" }> = {
  pending: { label: "stPending", tone: "neutral" }, uploading: { label: "stUploading", tone: "info" },
  parsing: { label: "stParsing", tone: "info" }, parsed: { label: "stReady", tone: "success" },
  "blocked-file": { label: "stBlocked", tone: "danger" }, committing: { label: "stSaving", tone: "info" },
  done: { label: "stSaved", tone: "success" }, error: { label: "stError", tone: "danger" },
};
function progressText({ phase, done, total }: JobProgress, t: UpT): string {
  switch (phase) {
    case "reading": return t("runReading");
    case "checking": return t("runChecking", done, total);
    case "comparing": return t("runComparing", done, total);
    case "saving": return t("runSaving");
    default: return t("runWaiting");
  }
}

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

/** AA-1488: what the running preview or save is doing. Not announced: the badge is, and this text changes every second. */
function Progress({ file, t }: { file: ImportFile; t: UpT }) {
  const p = file.progress;
  if (!p) return null;
  return (
    <div data-testid="import-file-progress" style={{ padding: `0 ${space(5)} ${SPACE.md}`, fontSize: TYPE.small, color: K.muted }}>
      {progressText(p, t)} {t("keepsRunning")}
    </div>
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

function Note({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  return (
    <div style={{ padding: `0 ${space(5)} ${SPACE.md}` }}>
      <Callout tone="danger" role="alert" actions={actions}>{children}</Callout>
    </div>
  );
}

function LimitNote({ file, maxTours, t }: { file: ImportFile; maxTours: number; t: UpT }) {
  if (!overTourLimit(file, maxTours)) return null;
  return <Note>{t("overLimit", file.parseResult?.tours_found ?? 0, maxTours)}</Note>;
}

/** What a person must know about the file, always in view (not inside the details). */
function Notes({ file, maxTours, onRetry, t }: { file: ImportFile; maxTours: number; onRetry: () => void; t: UpT }) {
  switch (file.status) {
    case "error":
      return (
        <Note actions={<Button size="sm" onClick={onRetry}><RotateCcw size={12} /> {t("retryFile")}</Button>}>
          {file.commitError ?? file.parseError ?? t("uploadFailed")}
        </Note>
      );
    case "blocked-file":
      return <Note>{file.parseResult?.message ?? t("fileBlocked")}</Note>;
    case "parsed":
      return <LimitNote file={file} maxTours={maxTours} t={t} />;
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
      <WorkbookTabsPanel file={file} preview={(tabs) => flow.previewAgain(file, { tabs })} onUpdate={flow.update} onFailed={() => void flow.retryLimits()} />
      <MatchListPanel file={file} preview={(matches) => flow.previewAgain(file, { matches })} onUpdate={flow.update} />
      {tours.length > 0 && (
        <div>
          <div style={{ padding: `${SPACE.sm} ${space(5)} ${SPACE.xs}`, fontSize: TYPE.caption, fontWeight: 700,
            textTransform: "uppercase", letterSpacing: "0.12em", color: K.muted }}>{t("readyTours")}</div>
          <TableInset>
            <ParsedTours tours={tours} />
          </TableInset>
        </div>
      )}
      {/* Once saved, the skipped rows and the rows to check are the save's own lists below the counts. */}
      <PreviewOutcome result={file.commitResult ? { ...file.parseResult, blocked_tours: [], check_tours: [] } : file.parseResult} />
    </div>
  );
}

const failed = (f: ImportFile) => f.status === "error" || f.status === "blocked-file";

/** A parsed file, or a workbook whose tabs can still be chosen, has details to open. */
const canPreview = (f: ImportFile) => f.parseResult?.status === "parsed" || (f.parseResult?.tabs ?? []).length > 1;

export function FileCard({ file, flow }: { file: ImportFile; flow: ImportState }) {
  const t = useT(UP);
  const hasPreview = canPreview(file);
  return (
    <Section padded={false} style={failed(file) ? { border: `1px solid ${K.danger}` } : undefined}>
      <div data-testid="import-file-card">
        <CardHead file={file} flow={flow} hasPreview={hasPreview} t={t} />
        <Progress file={file} t={t} />
        <Counts file={file} t={t} />
        <Notes file={file} maxTours={flow.limits?.max_tours ?? 0} onRetry={() => flow.retry(file)} t={t} />
        {/* AA-1488, AA-1490: every row that was not saved and every row to check, always in view. */}
        <PreviewOutcome result={{ blocked_tours: file.commitResult?.skipped_rows, check_tours: file.commitResult?.check_rows }} />
        {hasPreview && file.expanded && <Details file={file} flow={flow} t={t} />}
      </div>
    </Section>
  );
}
