"use client";
// app/admin/review/ActionBar.tsx
// AA-1376 (S305 UX rework) — the sticky bottom bar of the Review Queue workspace, in step order: the four steps
// (Fix -> Save draft -> Confirm -> Publish) with their state, "Why you edited" at full width, Save draft, then
// "Review and publish", which opens the confirm step (PublishDialog). When a step is not done the button that follows
// it stays disabled and the reason is written next to it (never a silent grey button). The A key moves to "Review and
// publish" and, while it is off, to the step before it (AA-1294); there is no reject here, so no R.

import { useRef, type RefObject } from "react";
import { useDecisionKeys } from "../_components/DecisionKeys";
import { ApprovalNote } from "../_components/ApprovalNote";
import { Check, Save, Send } from "lucide-react";
import { Button, Input, K, RADIUS, SPACE, Spinner, TYPE, useIsPhone, useT, type Translator } from "../../_kit";
import { S } from "./sourceCheck.messages";
import { W } from "./workspace.messages";
import type { Busy } from "./useReviewActions";
import type { PublishBlock, StepState } from "@/lib/reviewWorkspace";
import { useReasonRule } from "../_components/usePageLimits";

type T = Translator<typeof W.en>;

export const SR_ONLY = {
  position: "absolute", width: 1, height: 1, overflow: "hidden", clip: "rect(0 0 0 0)", whiteSpace: "nowrap",
} as const;

type Steps = { fix: StepState; save: StepState; confirm: StepState; publish: StepState };

const STEP_TONE: Record<StepState, { bg: string; fg: string }> = {
  done: { bg: K.successSoft, fg: K.success },
  current: { bg: K.accentTint, fg: K.accentDeep },
  todo: { bg: K.neutralBg, fg: K.muted },
};
const STEP_WORD = { done: "stepDone", current: "stepCurrent", todo: "stepTodo" } as const;

function Step({ n, label, state }: { n: number; label: string; state: StepState }) {
  const t = useT(W);
  const tone = STEP_TONE[state];
  return (
    <li aria-current={state === "current" ? "step" : undefined}
      style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.caption,
        fontWeight: state === "current" ? 700 : 500, color: state === "todo" ? K.muted : K.ink }}>
      <span aria-hidden style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", width: 20,
        height: 20, borderRadius: RADIUS.pill, background: tone.bg, color: tone.fg, fontWeight: 700 }}>
        {state === "done" ? <Check size={12} /> : n}
      </span>
      {label}
      <span style={SR_ONLY}>({t(STEP_WORD[state])})</span>
    </li>
  );
}

function StepList({ steps, attest }: { steps: Steps; attest: boolean }) {
  const t = useT(W);
  const items: [keyof Steps, string][] = [
    ["fix", t("stepFix")], ["save", t("stepSave")], ["confirm", attest ? t("stepConfirm") : t("stepConfirmChecks")],
    ["publish", t("stepPublish")],
  ];
  return (
    <ol aria-label={t("stepsAria")} style={{ display: "flex", flexWrap: "wrap", gap: `${SPACE["2xs"]} ${SPACE.md}`,
      listStyle: "none", margin: 0, padding: 0 }}>
      {items.map(([k, label], i) => <Step key={k} n={i + 1} label={label} state={steps[k]} />)}
    </ol>
  );
}

const BLOCK_KEY = {
  unsaved: "blockUnsaved", noDraft: "blockNoDraft", confirm: "blockConfirmBar", attestOff: "blockAttestOff",
} as const;

/** The line next to "Review and publish": why it is not ready yet, or that it is. */
export function barReason(t: T, block: PublishBlock, mustFix: number): string {
  if (block === "mustFix") return t("blockMustFix", mustFix);
  return block ? t(BLOCK_KEY[block]) : t("readyToPublish");
}

/** The save state: unsaved changes, the saved draft, or nothing edited yet. */
function saveStatus(t: T, dirtyCount: number, draftVersion: number | null): string {
  if (dirtyCount > 0) return t("unsaved", dirtyCount);
  return draftVersion != null ? t("savedAs", draftVersion) : t("noEdits");
}

/** "Review and publish" opens once only the confirm step (or the checks) is left. */
function reviewOpens(block: PublishBlock): boolean {
  return block === null || block === "confirm" || block === "attestOff";
}

function WhyField({ field, reason, reasonOk, onReason }: {
  field: RefObject<HTMLInputElement | null>; reason: string; reasonOk: boolean; onReason: (v: string) => void;
}) {
  const t = useT(W);
  return (
    <div style={{ flex: "1 1 320px", minWidth: 0 }}>
      <label htmlFor="rv-why" style={{ display: "block", fontSize: TYPE.caption, fontWeight: 600, color: K.ink,
        marginBottom: SPACE["2xs"] }}>{t("whyLabel")}</label>
      <Input ref={field} id="rv-why" value={reason} invalid={!reasonOk} maxLength={500} aria-describedby="rv-why-help"
        onChange={(e) => onReason(e.target.value)} style={{ width: "100%" }} />
    </div>
  );
}

function SaveButton({ button, primary, busy, canSave, onSave }: {
  button: RefObject<HTMLButtonElement | null>; primary: boolean; busy: Busy; canSave: boolean; onSave: () => void;
}) {
  const t = useT(W);
  const saving = busy === "save";
  return (
    <Button ref={button} variant={primary ? "primary" : "secondary"} disabled={!canSave} onClick={onSave}>
      {saving ? <Spinner size={12} color="currentColor" /> : <Save size={13} />}
      {saving ? t("saving") : t("saveDraft")}
    </Button>
  );
}

function StatusLine({ line, phone, reasonOk, status, dirty, reason }: {
  line: RefObject<HTMLSpanElement | null>; phone: boolean; reasonOk: boolean; status: string; dirty: boolean; reason: string | null;
}) {
  const t = useT(W);
  const rule = useReasonRule();
  // On a phone the help is read by screen readers only (the bar keeps to three short rows), unless it is wrong.
  const helpStyle = phone && reasonOk ? SR_ONLY : { color: reasonOk ? K.muted : K.danger };
  return (
    <div style={{ display: "flex", gap: SPACE.md, flexWrap: "wrap", fontSize: TYPE.caption }}>
      <span id="rv-why-help" style={helpStyle}>{t("whyHelp", rule.range)}</span>
      <span style={{ color: dirty ? K.ink : K.muted, fontWeight: dirty ? 600 : 400 }}>{status}</span>
      {reason != null && <span ref={line} id="rv-bar-why" role="status" tabIndex={-1} style={{ color: K.ink }}>{reason}</span>}
    </div>
  );
}

/** "Review and publish", or (AA-1407) who approves when the API would refuse the publish. */
function PublishSlot({ button, mayPublish, primary, disabled, onReview, refusal, refusalMessage }: {
  button: RefObject<HTMLButtonElement | null>; mayPublish: boolean; primary: boolean; disabled: boolean; onReview: () => void;
  refusal: string | null; refusalMessage: string | null;
}) {
  const t = useT(W);
  if (!mayPublish) return <ApprovalNote code={refusal} serverMessage={refusalMessage} testId="review-approval-note" />;
  return (
    <Button ref={button} variant={primary ? "primary" : "secondary"} disabled={disabled} onClick={onReview}
      aria-describedby="rv-bar-why">
      <Send size={13} /> {t("reviewPublish")}
    </Button>
  );
}

/** What stands before "Review and publish": saving the edits (or why they cannot be saved yet), else the line that says it. */
function stepBefore(saveFirst: boolean, canSave: boolean, reasonOk: boolean): "save" | "why" | "line" {
  if (saveFirst && canSave) return "save";
  return saveFirst && !reasonOk ? "why" : "line";
}

export function ActionBar({
  steps, attest, reason, reasonOk, onReason, dirtyCount, draftVersion, busy, canSave, onSave, mayPublish, block,
  mustFix, onReview, refusal = null, refusalMessage = null, answered = false,
}: {
  steps: Steps; attest: boolean; reason: string; reasonOk: boolean; onReason: (v: string) => void;
  dirtyCount: number; draftVersion: number | null; busy: Busy; canSave: boolean; onSave: () => void;
  mayPublish: boolean; block: PublishBlock; mustFix: number; onReview: () => void;
  /** AA-1407: the server's publish refusal: who approves is shown in place of "Review and publish". */
  refusal?: string | null; refusalMessage?: string | null;
  /** AA-1428: every doubt is answered by a Keep and nothing was edited: there is no draft to ask for. */
  answered?: boolean;
}) {
  const t = useT(W);
  const ts = useT(S);
  const phone = useIsPhone();
  const why = answered ? ts("allAnswered") : barReason(t, block, mustFix);
  const saveFirst = steps.save === "current";
  const publishButton = useRef<HTMLButtonElement>(null);
  const saveButton = useRef<HTMLButtonElement>(null);
  const whyField = useRef<HTMLInputElement>(null);
  const whyLine = useRef<HTMLSpanElement>(null);
  const before = stepBefore(saveFirst, canSave, reasonOk);
  useDecisionKeys({ busy: busy !== null, approve: mayPublish ? {
    label: t("reviewPublish"), button: publishButton,
    unlock: () => ({ save: saveButton, why: whyField, line: whyLine })[before].current,
  } : null });
  return (
    <div role="region" aria-label={t("stepsAria")} data-testid="review-action-bar"
      style={{ position: "sticky", bottom: 0, zIndex: 4, background: K.card, borderTop: `1px solid ${K.line}`,
        boxShadow: K.shadowMd, padding: phone ? SPACE.md : `${SPACE.md} ${SPACE.xl}`, display: "grid", gap: SPACE.sm }}>
      {!phone && <StepList steps={steps} attest={attest} />}
      <div style={{ display: "flex", alignItems: "flex-end", gap: SPACE.sm, flexWrap: "wrap" }}>
        <WhyField field={whyField} reason={reason} reasonOk={reasonOk} onReason={onReason} />
        <SaveButton button={saveButton} primary={saveFirst} busy={busy} canSave={canSave} onSave={onSave} />
        <PublishSlot button={publishButton} mayPublish={mayPublish} primary={!saveFirst} disabled={busy !== null || !reviewOpens(block)}
          onReview={onReview} refusal={refusal} refusalMessage={refusalMessage} />
      </div>
      <StatusLine line={whyLine} phone={phone} reasonOk={reasonOk} status={saveStatus(t, dirtyCount, draftVersion)} dirty={dirtyCount > 0}
        reason={mayPublish ? why : null} />
    </div>
  );
}
