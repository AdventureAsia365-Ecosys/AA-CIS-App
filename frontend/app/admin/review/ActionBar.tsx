"use client";
// app/admin/review/ActionBar.tsx
// AA-1376 (S305 UX rework) — the sticky bottom bar of the Review Queue workspace, in step order: the four steps
// (Fix -> Save draft -> Confirm -> Publish) with their state, "Why you edited" at full width, Save draft, then
// "Review and publish", which opens the confirm step (PublishDialog). When a step is not done the button that follows
// it stays disabled and the reason is written next to it (never a silent grey button).

import { Check, Save, Send } from "lucide-react";
import { Button, Input, K, RADIUS, SPACE, Spinner, TYPE, useIsPhone, useT } from "../../_kit";
import { W } from "./workspace.messages";
import type { Busy } from "./useReviewActions";
import type { PublishBlock, StepState } from "@/lib/reviewWorkspace";

const SR_ONLY = { position: "absolute", width: 1, height: 1, overflow: "hidden", clip: "rect(0 0 0 0)", whiteSpace: "nowrap" } as const;

type Steps = { fix: StepState; save: StepState; confirm: StepState; publish: StepState };

function StepList({ steps, attest }: { steps: Steps; attest: boolean }) {
  const t = useT(W);
  const items: [keyof Steps, string][] = [
    ["fix", t("stepFix")], ["save", t("stepSave")], ["confirm", attest ? t("stepConfirm") : t("stepConfirmChecks")],
    ["publish", t("stepPublish")],
  ];
  const stateWord = (s: StepState) => (s === "done" ? t("stepDone") : s === "current" ? t("stepCurrent") : t("stepTodo"));
  return (
    <ol aria-label={t("stepsAria")} style={{ display: "flex", flexWrap: "wrap", gap: `${SPACE["2xs"]} ${SPACE.md}`,
      listStyle: "none", margin: 0, padding: 0 }}>
      {items.map(([k, label], i) => {
        const s = steps[k];
        const tone = s === "done" ? { bg: K.successSoft, fg: K.success } : s === "current" ? { bg: K.accentTint, fg: K.accentDeep }
          : { bg: K.neutralBg, fg: K.muted };
        return (
          <li key={k} aria-current={s === "current" ? "step" : undefined}
            style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.caption,
              fontWeight: s === "current" ? 700 : 500, color: s === "todo" ? K.muted : K.ink }}>
            <span aria-hidden style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", width: 20,
              height: 20, borderRadius: RADIUS.pill, background: tone.bg, color: tone.fg, fontWeight: 700 }}>
              {s === "done" ? <Check size={12} /> : i + 1}
            </span>
            {label}
            <span style={SR_ONLY}>
              ({stateWord(s)})
            </span>
          </li>
        );
      })}
    </ol>
  );
}

export function ActionBar({
  steps, attest, reason, reasonOk, onReason, dirtyCount, draftVersion, busy, canSave, onSave, mayPublish, block,
  mustFix, onReview,
}: {
  steps: Steps; attest: boolean; reason: string; reasonOk: boolean; onReason: (v: string) => void;
  dirtyCount: number; draftVersion: number | null; busy: Busy; canSave: boolean; onSave: () => void;
  mayPublish: boolean; block: PublishBlock; mustFix: number; onReview: () => void;
}) {
  const t = useT(W);
  const phone = useIsPhone();
  const status = dirtyCount > 0 ? t("unsaved", dirtyCount) : draftVersion != null ? t("savedAs", draftVersion) : t("noEdits");
  const reviewOpen = block === null || block === "confirm" || block === "attestOff";
  const why = block === "unsaved" ? t("blockUnsaved") : block === "noDraft" ? t("blockNoDraft")
    : block === "mustFix" ? t("blockMustFix", mustFix) : block === "confirm" ? t("blockConfirmBar")
      : block === "attestOff" ? t("blockAttestOff") : t("readyToPublish");
  return (
    <div role="region" aria-label={t("stepsAria")} data-testid="review-action-bar"
      style={{ position: "sticky", bottom: 0, zIndex: 4, background: K.card, borderTop: `1px solid ${K.line}`,
        boxShadow: K.shadowMd, padding: phone ? SPACE.md : `${SPACE.md} ${SPACE.xl}`,
        display: "grid", gap: SPACE.sm }}>
      {!phone && <StepList steps={steps} attest={attest} />}
      <div style={{ display: "flex", alignItems: "flex-end", gap: SPACE.sm, flexWrap: "wrap" }}>
        <div style={{ flex: "1 1 320px", minWidth: 0 }}>
          <label htmlFor="rv-why" style={{ display: "block", fontSize: TYPE.caption, fontWeight: 600, color: K.ink,
            marginBottom: SPACE["2xs"] }}>{t("whyLabel")}</label>
          <Input id="rv-why" value={reason} invalid={!reasonOk} maxLength={500} aria-describedby="rv-why-help"
            onChange={(e) => onReason(e.target.value)} style={{ width: "100%" }} />
        </div>
        <Button variant={steps.save === "current" ? "primary" : "secondary"} disabled={!canSave} onClick={onSave}>
          {busy === "save" ? <Spinner size={12} color="currentColor" /> : <Save size={13} />}
          {busy === "save" ? t("saving") : t("saveDraft")}
        </Button>
        {mayPublish && (
          <Button variant={steps.save === "current" ? "secondary" : "primary"} disabled={busy !== null || !reviewOpen}
            onClick={onReview} aria-describedby="rv-bar-why">
            <Send size={13} /> {t("reviewPublish")}
          </Button>
        )}
      </div>
      <div style={{ display: "flex", gap: SPACE.md, flexWrap: "wrap", fontSize: TYPE.caption }}>
        {/* on a phone the help is read by screen readers only (the bar keeps to three short rows) */}
        <span id="rv-why-help" style={phone && reasonOk ? SR_ONLY : { color: reasonOk ? K.muted : K.danger }}>{t("whyHelp")}</span>
        <span style={{ color: dirtyCount > 0 ? K.ink : K.muted, fontWeight: dirtyCount > 0 ? 600 : 400 }}>{status}</span>
        {mayPublish && <span id="rv-bar-why" role="status" style={{ color: K.ink }}>{why}</span>}
      </div>
    </div>
  );
}
