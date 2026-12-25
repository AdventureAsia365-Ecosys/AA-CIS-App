"use client";
// app/admin/review/useDraftSave.tsx — AA-1428: the save of a review's edits when another person saved in the meantime.
// Every field is sent with the hash of the text it was edited on. The API refuses a field that changed since (409
// stale_fields) and saves nothing; the page then reads the new text and puts my edits on it. Different days or fields:
// saved together, and the page says so. The same place, or a day that cannot be found for certain: both texts side by
// side, my edits stay in the page.

import { useState } from "react";
import { ApiError, Button, K, Modal, RADIUS, SPACE, TYPE, sans, useT, useToast } from "../../_kit";
import { useReasonRule } from "../_components/usePageLimits";
import { D } from "./days.messages";
import { useBoxName } from "./SentenceCutDialog";
import { fetchReviewFindings } from "./reviewApi";
import { C } from "./sentenceCut.messages";
import type { useReviewActions } from "./useReviewActions";
import type { WorkspaceEdits } from "./useWorkspaceEdits";
import { draftFields, type ReviewWorkspace } from "@/lib/reviewDays";
import { bothTexts, columnValue, rebase, type Clash, type CutNote, type Rebased } from "@/lib/sentenceCut";

/** `texts`: what the person reads side by side; `rebased` null: nothing can be saved. */
type Stale = { now: ReviewWorkspace; who: string; rebased: Rebased | null; texts: Clash[] };

/** `cuts`: the sentences "Remove this sentence" took out of the text being saved (named in the save's audit row);
 * `saved` is called once they are in a saved draft. */
export function useDraftSave(ws: ReviewWorkspace, ed: WorkspaceEdits, act: ReturnType<typeof useReviewActions>,
  cut: { cuts: CutNote[]; saved: () => void } = { cuts: [], saved: () => {} }) {
  const t = useT(C);
  const td = useT(D);
  const rule = useReasonRule();
  const toast = useToast();
  const [stale, setStale] = useState<Stale | null>(null);
  const plain = () => Object.fromEntries(ed.changedPlain.map((f) => [f, columnValue(f, ed.plain[f])]));
  const done = (ok: boolean) => {
    if (ok) cut.saved();
    return ok;
  };

  /** The save met another person's: put mine on their text; ask only when both changed the same place. */
  async function meet(e: ApiError) {
    const who = (e.detail as { by_name?: string | null } | null)?.by_name ?? t("someone");
    const now = await fetchReviewFindings(ws.review_id);
    const rebased = rebase(ws, now, plain(), ed.bodies, ed.heads);
    if (!rebased || rebased.clashes.length) {
      setStale({ now, who, rebased, texts: rebased?.clashes ?? bothTexts(now, ws, plain(), ed.bodies, ed.heads) });
      return;
    }
    if (done(await act.save(rebased.fields, ed.reason.trim(), now.field_shas, undefined, cut.cuts))) toast.success(t("merged", who));
  }

  async function save() {
    if (!ed.reasonOk) {
      toast.error(td("reasonShort", rule.range));
      return;
    }
    done(await act.save(draftFields(ws, ed.bodies, plain(), ed.heads), ed.reason.trim(), ws.field_shas, meet, cut.cuts));
  }

  async function saveMine() {
    if (stale?.rebased && done(await act.save(stale.rebased.fields, ed.reason.trim(), stale.now.field_shas, meet, cut.cuts))) setStale(null);
  }

  return { save, stale, saveMine, closeStale: () => setStale(null) };
}

function Text({ label, text }: { label: string; text: string }) {
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, marginBottom: SPACE["2xs"] }}>{label}</div>
      <div style={{ fontFamily: sans, fontSize: TYPE.small, lineHeight: 1.7, color: K.body, whiteSpace: "pre-wrap",
        overflowWrap: "anywhere", background: K.bg, border: `1px solid ${K.line}`, borderRadius: RADIUS.md,
        padding: `${SPACE.sm} ${SPACE.md}` }}>{text}</div>
    </div>
  );
}

export function StaleDialog({ draft, busy }: { draft: ReturnType<typeof useDraftSave>; busy: boolean }) {
  const t = useT(C);
  const name = useBoxName();
  const { stale, closeStale, saveMine } = draft;
  if (!stale) return null;
  const footer = (
    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm, width: "100%" }}>
      <span style={{ flex: "1 1 200px", fontSize: TYPE.caption, color: K.muted }}>{stale.rebased && t("staleMineHelp")}</span>
      <Button variant="primary" onClick={closeStale}>{t("staleBack")}</Button>
      {stale.rebased && <Button variant="secondary" disabled={busy} onClick={saveMine}>{t("staleMine")}</Button>}
    </div>
  );
  return (
    <Modal open onClose={closeStale} title={t(stale.rebased ? "staleTitle" : "staleLostTitle")} width={880} pinFooter initialFocus footer={footer} testId="stale-dialog">
      <div style={{ display: "grid", gap: SPACE.lg }}>
        <p style={{ margin: 0, fontSize: TYPE.small, color: K.ink }}>{stale.rebased ? t("staleHelp", stale.who) : t("staleLost", stale.who)}</p>
        {stale.texts.map((c, i) => (
          <section key={i} aria-label={name(c)} style={{ display: "grid", gap: SPACE.xs }}>
            <h3 style={{ margin: 0, fontSize: TYPE.small, color: K.ink }}>{name(c)}</h3>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 260px), 1fr))", gap: SPACE.sm }}>
              <Text label={t("theirs", stale.who)} text={c.theirs} />
              <Text label={t("mine")} text={c.mine} />
            </div>
          </section>
        ))}
      </div>
    </Modal>
  );
}
