"use client";
// app/admin/upload/SelectFiles.tsx — AA-1307: the first step of the import: the files and the options. Every limit on
// screen is the API's answer (GET /admin/upload-limits, Platform › Settings).

import { ArrowRight, FileText, Upload, XCircle } from "lucide-react";
import { useRef, useState } from "react";
import {
  Button, Callout, Eyebrow, IconButton, Input, K, SPACE, Section, TYPE, sans, space, useT,
} from "../../_kit";
import { LoadError } from "../../_kit/core/LoadError";
import type { ImportFile, UploadLimits } from "./importFiles";
import { UP } from "./messages";
import type { ImportState } from "./useImport";

function DropZone({ limits, onFiles }: { limits: UploadLimits | null; onFiles: (files: File[]) => void }) {
  const t = useT(UP);
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  return (
    <div
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => { e.preventDefault(); setDragging(false); onFiles(Array.from(e.dataTransfer.files)); }}
      style={{
        border: `2px dashed ${dragging ? K.accent : K.line}`, borderRadius: 10, padding: `${SPACE["2xl"]} ${SPACE.lg}`,
        textAlign: "center", marginBottom: SPACE.lg, background: dragging ? K.accentTint : K.bg,
      }}
    >
      <input ref={input} type="file" accept=".xlsx" multiple aria-label={t("chooseFiles")} data-testid="import-file-input"
        style={{ display: "none" }}
        onChange={(e) => { onFiles(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
      <Upload size={26} aria-hidden style={{ color: K.muted2, marginBottom: SPACE.sm }} />
      <div style={{ fontSize: TYPE.body, fontWeight: 600, color: K.ink, marginBottom: SPACE.sm }}>{t("dropHere")}</div>
      <Button size="sm" disabled={!limits} onClick={() => input.current?.click()}>{t("chooseFiles")}</Button>
      <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE.sm }}>
        {limits ? t("supported", limits.max_file_mb) : t("loading")}
      </div>
    </div>
  );
}

function ChosenFiles({ files, onRemove }: { files: ImportFile[]; onRemove: (id: string) => void }) {
  const t = useT(UP);
  return (
    <div style={{ marginBottom: SPACE.lg, display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      {files.map((f) => (
        <div key={f.id} style={{ display: "flex", alignItems: "center", gap: SPACE.sm, background: K.bg, borderRadius: 8,
          padding: `${SPACE.sm} ${SPACE.md}`, border: `1px solid ${K.line}` }}>
          <FileText size={14} aria-hidden style={{ color: K.muted2, flexShrink: 0 }} />
          <span title={f.file.name} style={{ fontSize: TYPE.small, color: K.ink, flex: 1, minWidth: 0,
            overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{f.file.name}</span>
          <span style={{ fontSize: TYPE.caption, color: K.muted, flexShrink: 0 }}>{(f.file.size / 1024).toFixed(0)} KB</span>
          <IconButton variant="plain" size="xs" onClick={() => onRemove(f.id)} label={t("removeFile", f.file.name)}>
            <XCircle size={14} />
          </IconButton>
        </div>
      ))}
    </div>
  );
}

function MaxTours({ limits, value, onChange }: { limits: UploadLimits; value: number; onChange: (n: number) => void }) {
  const t = useT(UP);
  return (
    <div style={{ marginBottom: space(5) }}>
      {/* AA-1230 (axe "label"): the visible label names the input and the hint describes it. */}
      <label htmlFor="upload-max-tours" style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, display: "block", marginBottom: SPACE.xs }}>
        {t("maxTours")}
      </label>
      <Input id="upload-max-tours" aria-describedby="upload-max-tours-hint" type="number" min={1} max={limits.max_tours} value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        style={{ width: 90, padding: `${SPACE.sm} ${SPACE.sm}`, borderRadius: 7, border: `1px solid ${K.line}`,
          background: K.card, fontSize: TYPE.small, color: K.ink, fontFamily: sans }} />
      <span id="upload-max-tours-hint" style={{ fontSize: TYPE.caption, color: K.muted, display: "block", marginTop: SPACE.xs }}>
        {t("minMax", limits.max_tours)}
      </span>
    </div>
  );
}

export function SelectFiles({ flow }: { flow: ImportState }) {
  const t = useT(UP);
  const { files, limits } = flow;
  return (
    <div style={{ maxWidth: 620 }}>
      <Section>
        <Eyebrow>{t("sourceFiles")}</Eyebrow>
        {flow.limitsError && <LoadError message={flow.limitsError} onRetry={flow.retryLimits} />}
        <DropZone limits={limits} onFiles={flow.add} />
        {flow.refused && <Callout tone="danger" role="alert" style={{ marginBottom: SPACE.md }}>{flow.refused}</Callout>}
        {files.length > 0 && <ChosenFiles files={files} onRemove={flow.remove} />}
        {limits && <MaxTours limits={limits} value={flow.maxTours} onChange={flow.setMaxTours} />}
        <Button variant="primary" disabled={!limits || files.length === 0} onClick={flow.start}>
          {t("uploadFiles")} <ArrowRight size={14} />
        </Button>
      </Section>
    </div>
  );
}
