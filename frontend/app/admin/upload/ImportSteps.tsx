"use client";
// app/admin/upload/ImportSteps.tsx — the step row of the import flow.
// AA-1006 (S264): five labelled pills in one nowrap row were ~675 px wide, so at 390 px the stepper ran off the right
// edge and widened the page frame. The row wraps (never wider than its container), and on a phone only the current step
// shows its label: the other steps are numbered dots that keep their label for screen readers and as a tooltip, so all
// five fit on one line (lib/uploadStepper.test.mjs).

import { K, KX, SPACE, TYPE, useIsPhone, useT } from "../../_kit";
import type { FlowStep } from "./importFiles";
import { UP } from "./messages";

type PillState = "active" | "done" | "next";
const PILL: Record<PillState, { fill: string; dot: string; dotText: string; text: string }> = {
  active: { fill: K.accent, dot: KX.onSolid, dotText: K.accentDeep, text: KX.onAccent },
  done: { fill: K.successSoft, dot: K.success, dotText: KX.onSolid, text: K.success },
  next: { fill: K.line2, dot: K.muted, dotText: KX.onSolid, text: K.muted },
};

function Pill({ n, label, state, isPhone }: { n: number; label: string; state: PillState; isPhone: boolean }) {
  const look = PILL[state];
  const showLabel = state === "active" || !isPhone;
  return (
    <div style={{
      display: "flex", alignItems: "center", gap: SPACE.sm, minWidth: 0,
      padding: isPhone ? `${SPACE.sm} ${SPACE.sm}` : `${SPACE.sm} ${SPACE.md}`, borderRadius: 20,
      background: look.fill,
    }}>
      <div aria-hidden={showLabel ? undefined : true} style={{
        width: 20, height: 20, borderRadius: "50%", flexShrink: 0,
        display: "flex", alignItems: "center", justifyContent: "center",
        background: look.dot, color: look.dotText, fontSize: TYPE.caption, fontWeight: 700,
      }}>
        {state === "done" ? "✓" : n}
      </div>
      {showLabel && (
        <span style={{ fontSize: TYPE.caption, fontWeight: 600, whiteSpace: "nowrap", minWidth: 0, color: look.text }}>
          {label}
        </span>
      )}
    </div>
  );
}

const stateOf = (n: number, step: number): PillState => (n === step ? "active" : n < step ? "done" : "next");

export function StepIndicator({ step }: { step: FlowStep }) {
  const t = useT(UP);
  const isPhone = useIsPhone();
  const STEPS = [t("stepSelect"), t("stepUpload"), t("stepParse"), t("stepCommit"), t("stepDup")]
    .map((label, i) => ({ n: i + 1, label, state: stateOf(i + 1, step) }));
  return (
    <ol
      data-testid="upload-stepper"
      style={{
        display: "flex", flexWrap: "wrap", alignItems: "center", rowGap: SPACE.sm,
        minWidth: 0, maxWidth: "100%", margin: `0 0 ${SPACE.xl}`, padding: 0, listStyle: "none",
      }}
    >
      {STEPS.map((s, i) => {
        const showLabel = s.state === "active" || !isPhone;
        return (
          <li
            key={s.n}
            aria-current={s.state === "active" ? "step" : undefined}
            aria-label={showLabel ? undefined : s.label}
            title={showLabel ? undefined : s.label}
            style={{ display: "flex", alignItems: "center", minWidth: 0 }}
          >
            <Pill n={s.n} label={s.label} state={s.state} isPhone={isPhone} />
            {i < STEPS.length - 1 && (
              <div aria-hidden style={{ width: isPhone ? 8 : 20, height: 1, flexShrink: 0, background: K.line }} />
            )}
          </li>
        );
      })}
    </ol>
  );
}
