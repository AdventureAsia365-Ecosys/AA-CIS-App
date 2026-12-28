"use client";
// app/admin/platform/staff/AddLockPanel.tsx — AA-1110 (root ADR 0006a A16): the account panel of the business owner, who
// may lock and unlock ordinary staff, lock an administrator who is not a platform owner, send the invitation again and
// repeat the sign-in update, and nothing else (no roles, presets, sign-out, sign-in reset or business-owner marker). lib/staffAddLock.ts picks the controls; the
// backend (api/services/staff_delegate.py) re-checks each one. Kit components only.

import { Mail, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Button, ConfirmModal, K, RADIUS, SPACE, TYPE, sans, useT } from "../../../_kit";
import { addLockActions, type DelegateRoles } from "@/lib/staffAddLock";
import { ADD_LOCK, MANAGE } from "./messages";
import {
  Note, STAFF_API, staffWrite, useRefreshStaff, useWriteWords, type Outcome, type StaffAccount,
} from "./StaffManage";

export function AddLockPanel({ staff, selfId, delegateRoles, onOutcome }: {
  staff: StaffAccount;
  selfId: string | null;
  delegateRoles: DelegateRoles;
  onOutcome: (o: Outcome) => void;
}) {
  const m = useT(MANAGE);
  const t = useT(ADD_LOCK);
  const w = useWriteWords();
  const refresh = useRefreshStaff();
  const [busy, setBusy] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const { lock, restore, why } = addLockActions(staff, selfId, delegateRoles);
  const base = `${STAFF_API}/${encodeURIComponent(staff.id)}`;

  const run = async (op: "disable" | "enable" | "invite" | "sync", ok: string) => {
    setBusy(op);
    const outcome = await staffWrite("POST", `${base}/${op}`, ok, w);
    setBusy(null);
    setAsking(false);
    await refresh();
    // A lock that did not finish is repeated as a lock: she may not sync an account with a role outside her list.
    onOutcome(outcome.kind === "pending" && op === "disable" ? { ...outcome, retry: "disable" } : outcome);
  };

  return (
    <section data-testid="staff-add-lock" aria-label={m("manageAria")} style={{
      display: "flex", flexDirection: "column", gap: SPACE.md, padding: SPACE.md, border: `1px solid ${K.line}`,
      borderRadius: RADIUS.lg, background: K.card, fontFamily: sans,
    }}>
      <div style={{ fontSize: TYPE.small, fontWeight: 700, color: K.ink }}>{m("manageAccess")}</div>
      {why && <Note>{t(why)}</Note>}
      <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
        {lock && staff.is_active && (
          <Button size="sm" variant="danger" testId="staff-lock" title={m("disableTitle")} disabled={!!busy}
            onClick={() => setAsking(true)}>
            {m("disable")}
          </Button>
        )}
        {lock && !restore && !staff.is_active && (
          <Button size="sm" variant="secondary" testId="staff-lock-again" title={t("lockAgainTitle")} disabled={!!busy}
            onClick={() => void run("disable", m("disabledDone"))}>
            <RefreshCw size={12} /> {t("lockAgain")}
          </Button>
        )}
        {restore && <RestoreButtons staff={staff} busy={busy} onRun={(op, ok) => void run(op, ok)} />}
      </div>
      <ConfirmModal open={asking} onClose={() => setAsking(false)} destructive busy={busy === "disable"}
        title={m("disableQ")} confirmLabel={m("disable")}
        body={<><strong>{staff.display_name || staff.username}</strong> {restore ? m("disableBody") : t("lockOnlyBody")}</>}
        onConfirm={() => void run("disable", m("disabledDone"))} />
    </section>
  );
}

/** Enable, invite again and repeat the sign-in update: only for an account whose roles she may hand out. */
function RestoreButtons({ staff, busy, onRun }: {
  staff: StaffAccount;
  busy: string | null;
  onRun: (op: "enable" | "invite" | "sync", ok: string) => void;
}) {
  const m = useT(MANAGE);
  return (
    <>
      {!staff.is_active && (
        <Button size="sm" variant="secondary" testId="staff-unlock" disabled={!!busy}
          onClick={() => onRun("enable", m("enabled"))}>
          {busy === "enable" ? m("enabling") : m("enable")}
        </Button>
      )}
      {staff.email && staff.is_active && (
        <Button size="sm" variant="ghost" title={m("inviteTitle")} disabled={!!busy}
          onClick={() => onRun("invite", m("inviteQueued", staff.email ?? ""))}>
          <Mail size={12} /> {busy === "invite" ? m("sending") : staff.invite_status ? m("resendInvite") : m("sendInviteBtn")}
        </Button>
      )}
      {staff.email && (
        <Button size="sm" variant="ghost" title={m("syncTitle")} disabled={!!busy}
          onClick={() => onRun("sync", m("inSync"))}>
          <RefreshCw size={12} /> {busy === "sync" ? m("syncing") : m("retrySync")}
        </Button>
      )}
    </>
  );
}
