"use client";
// app/admin/review/PlainFields.tsx — AA-1376 (S305 UX rework): the "Other fields" tab of the Review Queue workspace
// (name, subtitle, SEO title, summary, description, mobile card, SEO meta, highlights, keywords), each with its
// findings listed under its label in full words. Moved from the old drawer editor; the field ids (`rf-<field>`) let the
// finding navigation focus a field.

import { K, SPACE, TYPE, Input, Textarea, mono, sans, useT } from "../../_kit";
import { FIELD, M } from "./messages";
import { FindingRows } from "./DayEditor";
import { inMetaBand } from "@/lib/qualityThresholds";
import { useSeoBands } from "../_components/useQualityThresholds";
import { AREA_FIELDS, LIST_FIELDS, TEXT_FIELDS } from "./reviewModel";
import type { ReviewFinding, ReviewWorkspace } from "@/lib/reviewDays";

function boxStyle(failed: boolean): React.CSSProperties {
  return {
    width: "100%", boxSizing: "border-box", fontFamily: sans, fontSize: TYPE.small, color: K.body,
    padding: `${SPACE.sm} ${SPACE.sm}`, borderRadius: 6, background: K.card, lineHeight: 1.6,
    border: `1px solid ${failed ? K.dangerBorder : K.line}`, outline: "none", resize: "vertical",
  };
}

function MetaBand({ n }: { n: number }) {
  const tm = useT(M);
  const seo = useSeoBands();
  const inBand = inMetaBand(n, seo);
  if (!seo || inBand == null) return null;   // the band in force has not loaded yet
  return (
    <div style={{ fontSize: TYPE.caption, marginTop: SPACE["2xs"], color: inBand ? K.success : K.danger, fontFamily: mono }}>
      {tm("metaBand", n, seo.meta.min, seo.meta.max)}
    </div>
  );
}

export function PlainFields({ ws, plain, readOnly, keyOf, activeKey, onSelect, onChange }: {
  ws: ReviewWorkspace; plain: Record<string, string>; readOnly: boolean; keyOf: Map<ReviewFinding, string>;
  activeKey: string | null; onSelect: (key: string) => void; onChange: (f: string, v: string) => void;
}) {
  const tm = useT(M);
  const fieldName = useT(FIELD);
  const byField = (f: string) => ws.findings.filter((x) => x.field === f)
    .map((finding) => ({ finding, key: keyOf.get(finding) ?? "", span: null, gone: false }));
  const blocked = (f: string) => ws.findings.some((x) => x.field === f && x.severity === "block");
  const label = (f: string) => (
    <label htmlFor={`rf-${f}`} style={{ display: "block", fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase",
      letterSpacing: "0.1em", color: blocked(f) ? K.danger : K.neutralFg, marginBottom: SPACE.xs }}>
      {f in FIELD.en ? fieldName(f as keyof typeof FIELD.en) : f}
    </label>
  );
  const rows = (f: string) => <FindingRows list={byField(f)} activeKey={activeKey} onSelect={onSelect} />;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 320px), 1fr))", gap: `${SPACE.lg} ${SPACE.xl}` }}>
      {TEXT_FIELDS.map((f) => (
        <div key={f} style={{ gridColumn: f === "seo_title" ? "1 / -1" : "auto", minWidth: 0 }}>
          {label(f)}
          <Input id={`rf-${f}`} value={plain[f]} readOnly={readOnly} onChange={(e) => onChange(f, e.target.value)} style={boxStyle(blocked(f))} />
          {rows(f)}
        </div>
      ))}
      {AREA_FIELDS.map((f) => (
        <div key={f} style={{ gridColumn: "1 / -1", minWidth: 0 }}>
          {label(f)}
          <Textarea id={`rf-${f}`} value={plain[f]} readOnly={readOnly} onChange={(e) => onChange(f, e.target.value)}
            rows={f === "aa_summary" || f === "aa_description" ? 4 : 2} style={boxStyle(blocked(f))} />
          {f === "seo_meta" && <MetaBand n={plain.seo_meta.length} />}
          {rows(f)}
        </div>
      ))}
      {LIST_FIELDS.map((f) => (
        <div key={f} style={{ minWidth: 0 }}>
          {label(f)}
          <Textarea id={`rf-${f}`} value={plain[f]} readOnly={readOnly} onChange={(e) => onChange(f, e.target.value)} rows={5}
            placeholder={tm("onePerLine")} style={{ ...boxStyle(false), fontFamily: mono, fontSize: TYPE.caption }} />
          <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"] }}>{tm("onePerLine")}</div>
          {rows(f)}
        </div>
      ))}
    </div>
  );
}
