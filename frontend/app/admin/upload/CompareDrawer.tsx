"use client";
// app/admin/upload/CompareDrawer.tsx — AA-1491: one row of Duplicate Review in full: the new tour and the tour in CIS side
// by side with both itineraries, why it waits, its decision, and the choices of a merge.

import { useState, type ReactNode } from "react";
import { Button, Callout, DateText, Drawer, K, SPACE, TYPE, useT } from "../../_kit";
import { StaffNote } from "../_components/StaffNote";
import { DR } from "./DuplicateReview.messages";
import { MatchNote } from "./MatchNote";
import { MergeSlot, type MergeChoice } from "./MergePanel";
import { UP } from "./messages";
import { Likeness, SaleBadge } from "./ReviewCells";
import { saveStagingNote } from "./sendDecision";
import type { StagingItem } from "./stagingDecisions";

const label = { fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em", color: K.muted,
  marginBottom: SPACE["2xs"] } as const;

function Side({ title, tone, testId, fields }: { title: string; tone: string; testId: string; fields: [string, ReactNode][] }) {
  return (
    <section data-testid={testId} aria-label={title} style={{ minWidth: 0, overflowWrap: "anywhere" }}>
      <div style={{ ...label, color: tone, marginBottom: SPACE.sm }}>{title}</div>
      {fields.filter(([, value]) => value).map(([name, value]) => (
        <div key={name} style={{ marginBottom: SPACE.sm }}>
          <div style={label}>{name}</div>
          <div style={{ fontSize: TYPE.small, color: K.body, whiteSpace: "pre-line" }}>{value}</div>
        </div>
      ))}
    </section>
  );
}

function Warnings({ item }: { item: StagingItem }) {
  const t = useT(DR);
  return (
    <>
      {item.low_likeness && !item.matched_deleted && <Callout tone="warning">{t("lowNote")}</Callout>}
      {item.much_shorter && (
        <Callout tone="warning">{t("shorterNote", item.incoming_words ?? 0, item.existing_words ?? 0)}</Callout>
      )}
    </>
  );
}

/** `children`: the decision of the row (the table's own control). */
export function CompareDrawer({ item, merging, merge, canNote, onNoted, onMerge, onClose, children }: {
  item: StagingItem | undefined; merging: boolean; merge: MergeChoice | undefined; onMerge: (c: MergeChoice) => void;
  onClose: () => void; children: ReactNode; canNote: boolean; onNoted: (id: string, note: string) => void;
}) {
  const t = useT(UP);
  const d = useT(DR);
  const [notes, setNotes] = useState<Record<string, string | null>>({});   // the notes typed, kept while the drawer is closed
  if (!item) return null;
  const { incoming, existing } = item;
  return (
    <Drawer open onClose={onClose} width={960} title={incoming.src_name || "—"} testId="compare-drawer"
      footer={<Button variant="secondary" onClick={onClose}>{d("close")}</Button>}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
        {item.matched_tour_id && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.lg }}>
            <div><div style={label}>{d("colOld")}</div><SaleBadge item={item} /></div>
            <div><div style={label}>{d("colLikeness")}</div><Likeness item={item} /></div>
          </div>
        )}
        <StaffNote key={item.staging_id} note={item.staff_note} canEdit={canNote} draft={notes[item.staging_id] ?? null}
          onDraft={(text) => setNotes((prev) => ({ ...prev, [item.staging_id]: text }))}
          onSave={async (note) => {
            await saveStagingNote(item.staging_id, note);
            onNoted(item.staging_id, note);
          }} />
        <MatchNote item={item} />
        <Warnings item={item} />
        {children}
        <MergeSlot stagingId={item.staging_id} open={merging} done={false} saved={merge} onChange={onMerge} />
        <div style={{ display: "grid", gap: SPACE.lg, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 300px), 1fr))" }}>
          <Side title={t("incoming")} tone={K.accentDeep} testId="compare-new" fields={[
            [t("lName"), incoming.src_name], [t("colSku"), incoming.sku], [t("colDuration"), incoming.duration],
            [t("lCountry"), incoming.country], [t("lProvider"), incoming.provider], [t("lPrice"), incoming.price_raw],
            [t("lSummary"), incoming.src_summary], [d("itinerary"), incoming.src_itineraries || d("noItinerary")],
          ]} />
          {item.matched_tour_id && (
            <Side title={t("existing")} tone={K.muted} testId="compare-old" fields={[
              [t("lName"), existing.src_name], [t("colSku"), existing.sku], [t("colDuration"), existing.duration],
              [t("lCountry"), existing.country], [t("lProvider"), existing.provider], [t("lPrice"), existing.price_raw],
              [t("lSummary"), existing.src_summary], [d("itinerary"), existing.src_itineraries || d("noItinerary")],
              [t("lIngested"), existing.ingest_at ? <DateText value={existing.ingest_at} relative /> : null],
            ]} />
          )}
        </div>
      </div>
    </Drawer>
  );
}
