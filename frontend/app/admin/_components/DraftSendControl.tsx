"use client";

// app/admin/_components/DraftSendControl.tsx — AA-1406: "Send for approval" on a tour's wording draft, for a role whose
// Publish goes to an approver (the API's publish_refusal, never a client role check). POST
// /api/admin/tours/{id}/draft/send marks the saved draft and audits it; it never publishes. The note says when it was
// sent, or that a later save took it back. The note shows in a read-only session too (View-as); the button needs a
// session that may write (useCanWrite, the caller passes canEdit).

import { Button, K, useFormat, SPACE, TYPE, type Translator } from "../../_kit";
import type { D } from "./tourDraft.messages";

export interface SentMark { by?: string | null; at?: string | null; current: boolean }

/** Whoever may edit but whose Publish of this draft the API would refuse hands it over (the server's
 *  publish_refusal decides; no client role check). */
export function mayHandOver(canEdit: boolean, canPublish: boolean, refusal: string | null | undefined): boolean {
  return canEdit && !canPublish && !!refusal;
}

/** The draft's mark, or null without a draft. */
export function sentMarkOf(draft: { sent_for_approval?: SentMark | null } | null): SentMark | null {
  return draft?.sent_for_approval ?? null;
}

/** The note under the draft's actions: sent (and when), changed since sent, or nothing. */
export function SentNote({ mark, t }: { mark: SentMark | null | undefined; t: Translator<typeof D.en> }) {
  const { formatDateTime } = useFormat();
  if (!mark) return null;
  const text = mark.current ? t("sentOn", formatDateTime(mark.at ?? null)) : t("sentChanged");
  return (
    <span data-testid="draft-sent-note" role="note"
      style={{ display: "block", fontSize: TYPE.caption, color: mark.current ? K.muted : K.amber,
        marginBottom: SPACE.md }}>
      {text}
    </span>
  );
}

/** The button: disabled while the form has unsaved changes, while another call runs, or when already sent. */
export function SendButton({ draft, canSend, idle, dirty, sending, onSend, t }: {
  draft: { sent_for_approval?: SentMark | null } | null; canSend: boolean; idle: boolean; dirty: boolean;
  sending: boolean; onSend: () => void; t: Translator<typeof D.en>;
}) {
  if (!draft || !canSend) return null;
  const sent = sentMarkOf(draft)?.current === true;
  return (
    <span data-testid="draft-send-for-approval">
      <Button variant="primary" onClick={onSend} disabled={!idle || dirty || sent}
        title={dirty ? t("sendNeedsSave") : undefined}>
        {sending ? t("sending") : t("sendForApproval")}
      </Button>
    </span>
  );
}
