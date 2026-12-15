"use client";

// app/admin/_components/HandOver.tsx — AA-1406 / AA-1407 PR 3: the hand-over of a content draft to an approver.
//
// - <HandOver> (for whoever may edit but whose Publish the API would refuse): Send for approval, Withdraw while a mark
//   exists, and the note under them (sent on <date> / changed since you sent it / why Send is off). POST to the
//   draft's send or withdraw route (lib/handOver handOverUrl); the API decides (409 checks_not_passed, not_sent).
// - <SentWarning> (for an approver who may publish the draft): "this is the text that was sent", or, when the draft
//   changed since it was sent, a warning before Publish.
// The rules are pure (lib/handOver.ts); kit components only; test ids on wrapper spans (kit buttons take none).

import { useState } from "react";
import { Button, K, useFormat, useT, useToast, SPACE, TYPE } from "../../_kit";
import {
  handOverUrl, problemText, publishWarning, sendBlock, showWithdraw, type DraftKind, type SendProblem, type SentMark,
} from "@/lib/handOver";
import { HO } from "./handOver.messages";

type Ids = Parameters<typeof handOverUrl>[2];

const NOTE = { display: "block", fontSize: TYPE.caption, marginBottom: SPACE.sm } as const;

async function post(url: string): Promise<{ ok: boolean; body: Record<string, unknown> }> {
  const r = await fetch(url, { method: "POST" });
  const body = await r.json().catch(() => ({}));
  return { ok: r.ok, body: body as Record<string, unknown> };
}

function errorText(body: Record<string, unknown>, fallback: string): string {
  const detail = body.detail as unknown;
  if (detail && typeof detail === "object" && typeof (detail as { message?: unknown }).message === "string") {
    return (detail as { message: string }).message;
  }
  if (typeof detail === "string") return detail;
  return typeof body.message === "string" ? body.message : fallback;
}

/** The note under the buttons: sent on <date> / changed since you sent it, then why Send is off. */
function HandOverNotes({ mark, why, checks, testId }: {
  mark: SentMark | null | undefined; why: string | null; checks: boolean; testId: string;
}) {
  const t = useT(HO);
  const { formatDateTime } = useFormat();
  const tone = mark?.current ? K.muted : K.amber;
  return (
    <>
      {mark && (
        <span role="note" data-testid={`${testId}-note`} style={{ ...NOTE, color: tone }}>
          {mark.current ? t("sentOn", formatDateTime(mark.at ?? null)) : t("sentChanged")}
        </span>
      )}
      {checks && (
        <span role="note" data-testid={`${testId}-why`} style={{ ...NOTE, color: K.muted }}>
          {why ? t("checksWhy", why) : t("needsChecks")}
        </span>
      )}
    </>
  );
}

/** One POST to the draft's send or withdraw route, the toast, then ``onDone`` with the answer. */
function useHandOverCall(kind: DraftKind, ids: Ids, onDone: (body: Record<string, unknown>) => void) {
  const t = useT(HO);
  const toast = useToast();
  const [busy, setBusy] = useState<"" | "send" | "withdraw">("");
  const run = async (action: "send" | "withdraw") => {
    setBusy(action);
    try {
      const out = await post(handOverUrl(kind, action, ids));
      if (!out.ok) { toast.error(errorText(out.body, t("failed")), 6000); return; }
      toast.success(action === "send" ? t("sentToast") : t("withdrawnToast"), 4000);
      onDone(out.body);
    } finally { setBusy(""); }
  };
  return { busy, run };
}

/** The writer's controls. `problem`: the API's send_problem (or a text for the wording's own checks); `onDone`:
 *  reload the draft after a send or a withdraw (the response body is passed on). */
export function HandOver({ kind, ids, mark, problem, canSend, dirty, idle = true, onDone, testId }: {
  kind: DraftKind; ids: Ids; mark: SentMark | null | undefined; problem: SendProblem | string | null | undefined;
  canSend: boolean; dirty: boolean; idle?: boolean; onDone: (body: Record<string, unknown>) => void; testId: string;
}) {
  const t = useT(HO);
  const { busy, run } = useHandOverCall(kind, ids, onDone);
  if (!canSend) return null;
  const block = sendBlock({ mark, problem, dirty, idle: idle && busy === "" });
  const why = problemText(problem);
  return (
    <div data-testid={testId} style={{ display: "grid", gap: SPACE.xs, marginBottom: SPACE.sm, minWidth: 0 }}>
      <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
        <span data-testid={`${testId}-send`}>
          <Button variant="primary" onClick={() => void run("send")} disabled={block !== null}
            title={blockTitle(block, why, t)}>
            {busy === "send" ? t("sending") : t("send")}
          </Button>
        </span>
        {showWithdraw(canSend, mark) && (
          <span data-testid={`${testId}-withdraw`}>
            <Button variant="secondary" onClick={() => void run("withdraw")} disabled={busy !== "" || !idle}>
              {busy === "withdraw" ? t("withdrawing") : t("withdraw")}
            </Button>
          </span>
        )}
      </div>
      <HandOverNotes mark={mark} why={why} checks={block === "checks"} testId={testId} />
    </div>
  );
}

function blockTitle(block: ReturnType<typeof sendBlock>, why: string | null,
  t: (k: "needsSave" | "alreadySent" | "needsChecks") => string): string | undefined {
  if (block === "dirty") return t("needsSave");
  if (block === "sent") return t("alreadySent");
  if (block === "checks") return why ?? t("needsChecks");
  return undefined;
}

/** The approver's line before Publish (nothing when the draft was never sent or the viewer does not publish). */
export function SentWarning({ mark, canPublish, testId }: {
  mark: SentMark | null | undefined; canPublish: boolean; testId: string;
}) {
  const t = useT(HO);
  const { formatDateTime } = useFormat();
  const state = publishWarning(canPublish, mark);
  if (!state || !mark) return null;
  const when = formatDateTime(mark.at ?? null);
  return (
    <span role={state === "changed" ? "alert" : "note"} data-testid={testId}
      style={{ ...NOTE, color: state === "changed" ? K.danger : K.muted }}>
      {state === "changed" ? t("changedWarning", when) : t("sentInfo", when)}
    </span>
  );
}
