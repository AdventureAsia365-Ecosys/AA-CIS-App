"use client";

// app/admin/_components/ApprovalNote.tsx — AA-1407: who approves, in place of a publish / approve / promote /
// unpublish button the API would refuse (the server's `publish_refusal`, lib/publishRefusal.ts). Calm and muted, not
// an error: the work is saved and waits for an approver. Rendered for a read-only session too, so an owner's View-as
// session shows what the role would see. The test id sits on the wrapper span (never on a kit component).

import { K, SPACE, TYPE, useT } from "../../_kit";
import { refusalKey } from "@/lib/publishRefusal";
import { AN } from "./ApprovalNote.messages";

export function ApprovalNote({ code, serverMessage, unpublish = false, short = false, testId = "approval-note" }: {
  code: string | null | undefined;
  /** The API's own message for this code (the fallback for a code this page does not know). */
  serverMessage?: string | null;
  /** The note of an Unpublish (supply content), not a publish. */
  unpublish?: boolean;
  /** A table cell: a short label, the full note as its tooltip. */
  short?: boolean;
  testId?: string;
}) {
  const t = useT(AN);
  if (!code) return null;
  const key = unpublish ? "unpublishApproval" : refusalKey(code);
  const text = key ? t(key) : (serverMessage || t("waitingForApprover"));
  return (
    <span data-testid={testId} role="note" title={short ? text : undefined}
      style={{ display: "inline-block", fontSize: TYPE.caption, color: K.muted, padding: `${SPACE.xs} 0` }}>
      {short ? t("approverPublishes") : text}
    </span>
  );
}
