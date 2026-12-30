"use client";
// app/admin/upload/ReviewCells.tsx — AA-1491: the parts of one Duplicate Review row, used by the table, its phone card and
// the comparison.

import type { ReactNode } from "react";
import { Badge, K, SPACE, Select, TYPE, sans, useT } from "../../_kit";
import { NoteLine } from "../_components/StaffNote";
import { DR } from "./DuplicateReview.messages";
import { UP } from "./messages";
import type { RowResult } from "./reviewRows";
import { decisionLabels, type Decision, type StagingItem } from "./stagingDecisions";

const muted = { fontSize: TYPE.caption, color: K.muted, overflowWrap: "anywhere" } as const;

function TourLines({ name, facts, children }: { name: string; facts: (string | null | undefined)[]; children?: ReactNode }) {
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ fontWeight: 600, fontSize: TYPE.small, color: K.ink, overflowWrap: "anywhere" }}>{name}</div>
      <div style={muted}>{facts.filter(Boolean).join(" · ")}</div>
      {children}
    </div>
  );
}

const badges = { display: "flex", flexWrap: "wrap", gap: SPACE.xs, marginTop: SPACE["2xs"] } as const;

export function NewTour({ item }: { item: StagingItem }) {
  const t = useT(DR);
  const u = useT(UP);
  const r = item.incoming;
  return (
    <TourLines name={r.src_name || "—"} facts={[r.sku || t("noSku"), r.duration || t("noDays"), r.provider, t("words", item.incoming_words ?? 0)]}>
      {item.twice_in_file && <div style={badges}><Badge tone="warning">{u("twiceInFile")}</Badge></div>}
      <NoteLine note={item.staff_note} />
    </TourLines>
  );
}

export function SaleBadge({ item }: { item: StagingItem }) {
  const t = useT(DR);
  if (item.matched_deleted) return <Badge tone="danger">{t("deleted")}</Badge>;
  return item.existing.on_sale ? <Badge tone="success">{t("onSale")}</Badge> : <Badge tone="neutral">{t("notOnSale")}</Badge>;
}

export function OldTour({ item }: { item: StagingItem }) {
  const t = useT(DR);
  const r = item.existing;
  if (!item.matched_tour_id) return <span style={muted}>{t("otherRow")}</span>;
  return (
    <TourLines name={r.src_name || "—"} facts={[r.sku || t("noSku"), r.duration || t("noDays"), r.provider, t("words", item.existing_words ?? 0)]}>
      <div style={badges}><SaleBadge item={item} /></div>
    </TourLines>
  );
}

export function Likeness({ item }: { item: StagingItem }) {
  const t = useT(DR);
  if (!item.matched_tour_id) return <span style={muted}>—</span>;
  return (
    <div>
      {typeof item.likeness === "number"
        ? <span style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>{Math.round(item.likeness * 100)}%</span>
        : <span style={muted}>{t("noCompare")}</span>}
      <div style={badges}>
        {item.low_likeness && <Badge tone="warning">{t("low")}</Badge>}
        {item.is_copy && (item.likeness ?? 0) < 1 && <Badge tone="info">{t("copy")}</Badge>}
        {item.much_shorter && <Badge tone="warning">{t("shorter")}</Badge>}
      </div>
    </div>
  );
}

/** The decision of one row; once it was sent, what became of it. */
export function DecisionCell({ item, decision, result, disabled, needsReason, onDecision }: {
  item: StagingItem; decision: Decision | undefined; result: RowResult | undefined; disabled: boolean; needsReason: boolean;
  onDecision: (d: Decision | undefined) => void;
}) {
  const t = useT(UP);
  const d = useT(DR);
  if (result?.ok) return <Badge tone="success">{d(`s_${result.decision}`)}</Badge>;
  return (
    <div style={{ minWidth: 0 }}>
      <Select
        aria-label={t("decisionFor", item.incoming.src_name || "—")}
        value={decision ?? ""}
        disabled={disabled}
        onChange={(e) => onDecision((e.target.value || undefined) as Decision | undefined)}
        style={{ width: "100%", minWidth: 0, fontSize: TYPE.caption, fontFamily: sans, textOverflow: "ellipsis" }}
      >
        <option value="">{t("decLater")}</option>
        {Object.entries(decisionLabels(item)).map(([val, label]) => <option key={val} value={val}>{t(label)}</option>)}
      </Select>
      {needsReason && <div style={{ ...muted, color: K.amberDeep }}>{d("needsReason")}</div>}
      {result && (
        <div role="alert" style={{ marginTop: SPACE["2xs"], fontSize: TYPE.caption, color: K.danger, overflowWrap: "anywhere" }}>
          <b>{d("failed")}:</b> {result.text}
        </div>
      )}
    </div>
  );
}
