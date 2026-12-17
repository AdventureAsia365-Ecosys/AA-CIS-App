"use client";
// app/admin/review/PlainFields.tsx — AA-1376 (S305 UX rework): the "Other fields" tab of the Review Queue workspace
// (name, subtitle, SEO title, summary, description, mobile card, SEO meta, highlights, keywords), each with its
// findings listed under it in full words and, AA-1428, marked in its text like a day's (one editor, HighlightTextarea).
// The field ids (`rf-<field>`) let the finding navigation focus a field without a marked place.

import { K, RADIUS, SPACE, TYPE, Textarea, mono, useT } from "../../_kit";
import { FIELD, M } from "./messages";
import { FindingRows, locate, marksOf, useSevLabel, type EditorLinks } from "./DayEditor";
import { HighlightTextarea } from "./HighlightTextarea";
import { inMetaBand } from "@/lib/qualityThresholds";
import { useSeoBands } from "../_components/useQualityThresholds";
import { AREA_FIELDS, LIST_FIELDS, TEXT_FIELDS } from "./reviewModel";
import type { ReviewWorkspace } from "@/lib/reviewDays";
import { fieldText } from "@/lib/reviewWorkspace";
import { fieldSpan } from "@/lib/sourceCheck";

const KEYWORDS: React.CSSProperties = {
  width: "100%", boxSizing: "border-box", fontFamily: mono, fontSize: TYPE.caption, color: K.body, padding: SPACE.sm,
  borderRadius: RADIUS.md, background: K.card, lineHeight: 1.6, border: `1px solid ${K.line}`, resize: "vertical",
};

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

const WIDE = new Set<string>(["seo_title", ...AREA_FIELDS]);
const MIN_ROWS: Record<string, number> = { aa_summary: 4, aa_description: 4, aa_highlights: 5 };

/** One field: its label, one editor with the findings marked in it, and the findings under it. */
function PlainField({ f, ws, value, readOnly, links, onChange }: {
  f: string; ws: ReviewWorkspace; value: string; readOnly: boolean; links: EditorLinks; onChange: (v: string) => void;
}) {
  const tm = useT(M);
  const fieldName = useT(FIELD);
  const sev = useSevLabel();
  const mine = ws.findings.filter((x) => x.field === f);
  const blocked = mine.some((x) => x.severity === "block");
  const list = locate(mine, fieldText(ws.fields[f]), value, links.keyOf, (x) => fieldSpan(ws, x));
  const isList = (LIST_FIELDS as readonly string[]).includes(f);
  return (
    <div style={{ gridColumn: WIDE.has(f) ? "1 / -1" : "auto", minWidth: 0 }}>
      <label htmlFor={`rf-${f}`} style={{ display: "block", fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase",
        letterSpacing: "0.1em", color: blocked ? K.danger : K.neutralFg, marginBottom: SPACE.xs }}>
        {f in FIELD.en ? fieldName(f as keyof typeof FIELD.en) : f}
      </label>
      {f === "seo_keywords_used" ? (
        <Textarea id={`rf-${f}`} value={value} readOnly={readOnly} onChange={(e) => onChange(e.target.value)} rows={5}
          placeholder={tm("onePerLine")} style={KEYWORDS} />
      ) : (
        <HighlightTextarea id={`rf-${f}`} value={value} readOnly={readOnly} onChange={onChange} invalid={blocked}
          singleLine={(TEXT_FIELDS as readonly string[]).includes(f)} minRows={MIN_ROWS[f] ?? 2}
          marks={marksOf(list, links.activeKey, sev)} textareaRef={(el) => links.register(`field:${f}`, el)} />
      )}
      {isList && <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"] }}>{tm("onePerLine")}</div>}
      {f === "seo_meta" && <MetaBand n={value.length} />}
      <FindingRows ws={ws} list={list} kept={(ws.kept ?? []).filter((x) => x.field === f)} links={links} />
    </div>
  );
}

export function PlainFields({ ws, plain, readOnly, links, onChange }: {
  ws: ReviewWorkspace; plain: Record<string, string>; readOnly: boolean; links: EditorLinks;
  onChange: (f: string, v: string) => void;
}) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 320px), 1fr))", gap: `${SPACE.lg} ${SPACE.xl}` }}>
      {[...TEXT_FIELDS, ...AREA_FIELDS, ...LIST_FIELDS].map((f) => (
        <PlainField key={f} f={f} ws={ws} value={plain[f] ?? ""} readOnly={readOnly} links={links}
          onChange={(v) => onChange(f, v)} />
      ))}
    </div>
  );
}
