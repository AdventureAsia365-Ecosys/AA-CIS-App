"use client";

// app/admin/_components/MakeCurrentButton.tsx — AA-1407: "Make current" of the tour detail panel is a publish (the
// promote route: content.publish or review.act, then the publish gate). Its history rows carry no per-version flag,
// so the session's publish mode (GET /admin/session content_publish) decides: a role whose promote the API refuses
// sees who approves instead (ApprovalNote; an owner's View-as session sees the note too). A missing mode (an older
// API) keeps the button; the API refuses with its message.

import type { ReactNode } from "react";
import { Button, useAdminIdentity, useCanWrite } from "../../_kit";
import { useContentPublishMode } from "../../_kit/useSessionAccess";
import { holdsPublishCap, modeRefusal, noteRefusal, showPublish } from "@/lib/publishRefusal";
import { ApprovalNote } from "./ApprovalNote";

export function MakeCurrentButton({ variant, disabled, onClick, short = false, testId, children }: {
  variant: "primary" | "secondary"; disabled?: boolean; onClick: (e: React.MouseEvent) => void; short?: boolean;
  testId: string; children: ReactNode;
}) {
  const { role } = useAdminIdentity();
  const mode = useContentPublishMode();
  const refusal = mode === undefined ? undefined : modeRefusal(mode);
  const may = showPublish(useCanWrite(["content.publish", "review.act"]), refusal);
  if (!may) return <ApprovalNote code={noteRefusal(holdsPublishCap(role), refusal)} short={short} testId={testId} />;
  return <Button size="sm" variant={variant} disabled={disabled} onClick={onClick}>{children}</Button>;
}
