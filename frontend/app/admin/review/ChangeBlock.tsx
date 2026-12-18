"use client";
// app/admin/review/ChangeBlock.tsx — AA-1376: one changed text, before and after side by side, the removed words struck
// through and the added ones marked. Used by the confirm step (PublishDialog) and, AA-1428, by "Remove this sentence"
// (SentenceCutDialog).

import { K, RADIUS, SPACE, TYPE, sans, useIsPhone, useT } from "../../_kit";
import { W } from "./workspace.messages";
import type { WordPiece } from "@/lib/reviewWorkspace";

const DIFF_STYLE = {
  del: { background: K.dangerSoft, color: K.ink, textDecoration: "line-through", borderRadius: 3 },
  add: { background: K.successSoft, color: K.ink, borderRadius: 3, boxShadow: `inset 0 -2px 0 ${K.success}` },
} as const;

function Side({ pieces, side, label, empty }: { pieces: WordPiece[]; side: "before" | "after"; label: string; empty?: string }) {
  const keep = pieces.filter((p) => p.kind === "same" || (side === "before" ? p.kind === "del" : p.kind === "add"));
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, marginBottom: SPACE["2xs"] }}>{label}</div>
      <div style={{ fontFamily: sans, fontSize: TYPE.small, lineHeight: 1.7, color: K.body, whiteSpace: "pre-wrap",
        overflowWrap: "anywhere", background: K.bg, border: `1px solid ${K.line}`, borderRadius: RADIUS.md,
        padding: `${SPACE.sm} ${SPACE.md}` }}>
        {keep.length === 0 && empty ? <span style={{ color: K.muted }}>{empty}</span> : keep.map((p, i) =>
          p.kind === "same" ? <span key={i}>{p.text}</span>
            : p.kind === "del" ? <del key={i} style={DIFF_STYLE.del}>{p.text}</del>
              : <ins key={i} style={{ ...DIFF_STYLE.add, textDecoration: "none" }}>{p.text}</ins>)}
      </div>
    </div>
  );
}

export function ChangeBlock({ title, pieces, emptyAfter }: { title: string; pieces: WordPiece[]; emptyAfter?: string }) {
  const t = useT(W);
  const phone = useIsPhone();
  return (
    <div style={{ display: "grid", gap: SPACE.xs }}>
      <div style={{ fontSize: TYPE.small, fontWeight: 700, color: K.ink }}>{title}</div>
      <div style={{ display: "grid", gridTemplateColumns: phone ? "minmax(0, 1fr)" : "minmax(0, 1fr) minmax(0, 1fr)", gap: SPACE.sm }}>
        <Side pieces={pieces} side="before" label={t("diffBefore")} />
        <Side pieces={pieces} side="after" label={t("diffAfter")} empty={emptyAfter} />
      </div>
    </div>
  );
}
