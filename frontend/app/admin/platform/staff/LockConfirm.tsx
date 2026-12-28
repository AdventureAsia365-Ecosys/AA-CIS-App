"use client";
// app/admin/platform/staff/LockConfirm.tsx — AA-1110: the question before an account is locked or unlocked, shared by the
// platform owner's panel (StaffManage) and the business owner's (AddLockPanel). Unlocking asks too: it gives access back.

import { ConfirmModal, useT } from "../../../_kit";
import { MANAGE } from "./messages";
import type { StaffAccount } from "./StaffManage";

export type LockOp = "disable" | "enable";

export function LockConfirm({ ask, staff, busy, lockBody, onClose, onRun }: {
  ask: LockOp | null;
  staff: StaffAccount;
  busy: string | null;
  /** The lock question's text when it is not the ordinary one (she cannot unlock this account herself). */
  lockBody?: string;
  onClose: () => void;
  onRun: (op: LockOp, ok: string) => void;
}) {
  const m = useT(MANAGE);
  const who = <strong>{staff.display_name || staff.username}</strong>;
  return (
    <>
      <ConfirmModal open={ask === "disable"} onClose={onClose} destructive busy={busy === "disable"}
        title={m("disableQ")} confirmLabel={m("disable")} body={<>{who} {lockBody ?? m("disableBody")}</>}
        onConfirm={() => onRun("disable", m("disabledDone"))} />
      <ConfirmModal open={ask === "enable"} onClose={onClose} busy={busy === "enable"}
        title={m("enableQ")} confirmLabel={m("enable")} body={<>{who} {m("enableBody")}</>}
        onConfirm={() => onRun("enable", m("enabled"))} />
    </>
  );
}
