"use client";
// app/admin/platform/staff/ResetSignIn.tsx — AA-1373 (root ADR 0006e): "Reset sign-in" in the Staff page's manage panel.
// For a person who lost the phone with their authenticator app: an owner (another one than the person) gives a reason;
// the CIS API turns the authenticator off and signs the person out everywhere (POST …/reset-sign-in,
// api/services/staff_sign_in_reset.py), writes one audit row and queues an e-mail notice. The person then signs in
// with the e-mail code and sets up a new authenticator on /security. The rules live in lib/staffResetSignIn.ts.
// Kit components only.

import { KeyRound } from "lucide-react";
import { useState } from "react";
import { Button, Field, K, Modal, RADIUS, Textarea, useT, useUnsavedClose, SPACE, TYPE } from "../../../_kit";
import {
  REASON_MAX, cleanReason, postReset, reasonOk, resetBlockedWhy, type ResetResult, type ResetTarget,
} from "@/lib/staffResetSignIn";
import { RESET } from "./reset.messages";
import type { Outcome } from "./StaffManage";
import { useReasonRule } from "../../_components/usePageLimits";

type Target = ResetTarget & { display_name: string | null; username: string };

const BLOCK_KEYS = { self: "blockedSelf", inactive: "blockedInactive", no_email: "blockedNoEmail" } as const;

export function ResetSignIn({ staff, selfId, busy, onDone }: {
  staff: Target;
  selfId: string | null;
  busy: boolean;
  onDone: (outcome: Outcome) => Promise<void>;
}) {
  const t = useT(RESET);
  const [open, setOpen] = useState(false);
  const blocked = resetBlockedWhy(staff, selfId);
  if (blocked === "breakglass") return null;
  const title = blocked ? t(BLOCK_KEYS[blocked]) : t("buttonTitle");
  return (
    <>
      <Button size="sm" variant="ghost" testId="staff-reset-sign-in" disabled={busy || !!blocked} title={title}
        onClick={() => setOpen(true)}>
        <KeyRound size={12} /> {t("button")}
      </Button>
      {open && <ResetDialog staff={staff} onClose={() => setOpen(false)} onDone={onDone} />}
    </>
  );
}

function useResultWords(range: string) {
  const t = useT(RESET);
  return (r: ResetResult, email: string): Outcome => {
    switch (r.key) {
      case "done": return { kind: "ok", message: t("done", email) };
      case "doneNoMail": return { kind: "ok", message: t("doneNoMail", email) };
      case "reasonShort": return { kind: "error", message: t("reasonShort", range) };
      case "error": return { kind: "error", message: r.detail || t("error") };
      default: return { kind: "error", message: t(r.key) };
    }
  };
}

function ResetDialog({ staff, onClose, onDone }: {
  staff: Target;
  onClose: () => void;
  onDone: (outcome: Outcome) => Promise<void>;
}) {
  const t = useT(RESET);
  const rule = useReasonRule("high_impact", REASON_MAX);
  const words = useResultWords(rule.range);
  const [reason, setReason] = useState("");
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const name = staff.display_name || staff.username;
  const email = staff.email ?? "";
  const length = cleanReason(reason).length;

  const { ifClean, unsavedDialog } = useUnsavedClose(length > 0, { saving: working });
  const close = () => { if (!working) ifClean(onClose); };

  const submit = async () => {
    if (!reasonOk(reason, rule)) { setError(t("reasonShort", rule.range)); return; }
    setWorking(true);
    setError(null);
    const outcome = words(await postReset(staff.id, reason), email);
    setWorking(false);
    if (outcome.kind === "error") { setError(outcome.message); return; }
    onClose();
    await onDone(outcome);
  };

  return (
    <Modal open onClose={close} title={t("title", name)} width={560} testId="staff-reset-modal"
      pinFooter initialFocus
      footer={<>
        <Button variant="ghost" onClick={close} disabled={working}>{t("cancel")}</Button>
        <Button variant="danger" testId="staff-reset-confirm" onClick={() => void submit()}
          disabled={working || !reasonOk(reason, rule)}>
          {working ? t("working") : t("confirm")}
        </Button>
      </>}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md, fontSize: TYPE.small, lineHeight: 1.5 }}>
        <p style={{ margin: 0 }}>{t("intro")}</p>
        <div>
          <div style={{ fontWeight: 600, color: K.ink3, marginBottom: SPACE["2xs"] }}>{t("whatHappens")}</div>
          <ul style={{ margin: 0, paddingLeft: SPACE.lg }}>
            <li>{t("step1")}</li>
            <li>{t("step2")}</li>
            <li>{t("step3")}</li>
            <li>{t("step4", email)}</li>
          </ul>
        </div>
        <p style={{ margin: 0, color: K.muted }}>{t("next")}</p>
        <p style={{ margin: 0, padding: `${SPACE.sm} ${SPACE.sm}`, background: K.amberSoft, color: K.ink3,
          borderRadius: RADIUS.sm }}>{t("checkFirst")}</p>
        <Field label={t("reasonLabel")} required hint={length > 0 && !reasonOk(reason, rule)
          ? t("reasonShortNow", length, rule.range) : t("reasonHint", rule.range)}>
          <Textarea value={reason} maxLength={REASON_MAX} rows={3} data-testid="staff-reset-reason"
            onChange={(e) => setReason(e.target.value)} />
        </Field>
        {error && <p role="alert" style={{ margin: 0, color: K.danger }}>{error}</p>}
        {unsavedDialog}
      </div>
    </Modal>
  );
}
