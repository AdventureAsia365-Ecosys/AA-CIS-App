"use client";
// app/admin/s1-rewrite/StageProgressBar.tsx — the four steps of a running rewrite (moved out of page.tsx, AA-1307).

import React from "react";
import { Badge, K, SPACE, TYPE, useT } from "../../_kit";
import { M } from "./messages";

// ── Stage progress bar (AA-250 B2) ──────────────────────────────────────────────
// Maps the 7 real LangGraph node names (services/content_generation/graph.py::build_graph,
// confirmed via STEP 0 code read) down to 4 user-facing steps. validate/llm_judge/
// increment_retry collapse to one step because they're the retry loop the user perceives as
// a single "scoring" phase; brand_audit/flag_fix collapse likewise.
const STAGE_STEPS = [
  { step: 1, label: "stageGenerating" },
  { step: 2, label: "stageValidating" },
  { step: 3, label: "stageBrandAudit" },
  { step: 4, label: "stageFinal" },
] as const;

const STAGE_TO_STEP: Record<string, number> = {
  generate:        1,
  validate:        2,
  llm_judge:       2,
  increment_retry: 2,
  brand_audit:     3,
  grounding:       3,
  hitl_exit:       3, // S271 W0: the hitl exit now runs the checks (brand audit, grounding, final checks)
  flag_fix:        3,
  revalidate:      4,
};

export function StageProgressBar({ stage, isRetry }: { stage: string | null | undefined; isRetry: boolean }) {
  const t = useT(M);
  const rawStep = stage ? (STAGE_TO_STEP[stage] ?? 1) : 0;
  // A job that has looped generate -> validate -> llm_judge -> increment_retry -> generate is
  // still conceptually "in the validate-retry loop", not starting over — pin the bar at step 2
  // instead of jumping back to step 1 on re-entering generate (spec: don't regress the step).
  const step = isRetry && rawStep === 1 ? 2 : rawStep;

  return (
    <div style={{ display: "flex", alignItems: "center", gap: SPACE.xs, marginTop: SPACE["2xs"] }}>
      {STAGE_STEPS.map((s, i) => (
        <React.Fragment key={s.step}>
          <div
            title={t(s.label)}
            style={{
              width: 7, height: 7, borderRadius: "50%", flexShrink: 0,
              background: step > s.step ? K.success : step === s.step ? K.amber : K.line,
            }}
          />
          {i < STAGE_STEPS.length - 1 && (
            <div style={{ width: 12, height: 2, background: step > s.step ? K.success : K.line, flexShrink: 0 }} />
          )}
        </React.Fragment>
      ))}
      <span style={{ fontSize: TYPE.caption, color: K.muted, marginLeft: SPACE.xs, whiteSpace: "nowrap" as const }}>
        {step > 0 ? t(STAGE_STEPS[step - 1].label) : t("queued")}
      </span>
      {isRetry && step === 2 && <Badge tone="warning">{t("retry")}</Badge>}
    </div>
  );
}
