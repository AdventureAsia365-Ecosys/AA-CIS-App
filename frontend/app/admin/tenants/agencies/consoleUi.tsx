"use client";
// app/admin/tenants/agencies/consoleUi.tsx
// AA-941 (S-01) — small building blocks shared by the agency list and the agency drawer: form field + label, drawer
// section, and WriteModal, the one confirm dialog every L1 write goes through (it asks for the ticket reference,
// the CRM refuses a write without one, and shows the CRM's refusal inline, code included).

import { AlertTriangle } from "lucide-react";
import { useState } from "react";
import { Button, K, Modal, sans, useT, useUnsavedClose, Input, SPACE, TYPE, Callout, Field } from "../../../_kit";
import { anyOf } from "@/lib/capTighten";
import { isTicket, type WriteResult } from "@/lib/crmConsole";
import { AGENCIES } from "./messages";

/** The body of a drawer section: its lines stacked with the small gap. */
export const sectionBody: React.CSSProperties = { display: "flex", flexDirection: "column", gap: SPACE.sm };

export const noteStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.5, fontFamily: sans };

/** The confirm dialog of every L1 write: what will happen, the action's own fields, the ticket reference. */
export function WriteModal<T>({
  open, onClose, title, children, confirmLabel, destructive = false, canSubmit = true, changed,
  ticketLabel, ticketHint, submit, onDone,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children?: React.ReactNode;
  confirmLabel: string;
  destructive?: boolean;
  canSubmit?: boolean;
  /** The action's own fields hold something typed (the ticket reference is counted here). */
  changed?: boolean;
  ticketLabel?: string;
  ticketHint?: string;
  submit: (ticketRef: string) => Promise<WriteResult<T>>;
  onDone: (result: Extract<WriteResult<T>, { ok: true }>) => void;
}) {
  const t = useT(AGENCIES);
  const [ticket, setTicket] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ticketOk = isTicket(ticket);

  const { ifClean, unsavedDialog } = useUnsavedClose(anyOf(changed, ticket.trim()), { saving: busy, open });
  const close = () => {
    if (busy) return;
    ifClean(() => {
      setTicket("");
      setError(null);
      onClose();
    });
  };

  const go = async () => {
    if (!ticketOk || !canSubmit || busy) return;
    setBusy(true);
    setError(null);
    const result = await submit(ticket.trim());
    setBusy(false);
    if (!result.ok) {
      setError(result.message);
      return;
    }
    setTicket("");
    onDone(result as Extract<WriteResult<T>, { ok: true }>);
  };

  return (
    <Modal open={open} onClose={close} width={500}
      title={destructive ? (
        <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm }}>
          <AlertTriangle size={17} style={{ color: K.danger }} /> {title}
        </span>
      ) : title}
      footer={
        <>
          <Button variant="ghost" onClick={close} disabled={busy}>{t("cancel")}</Button>
          <Button variant={destructive ? "danger" : "primary"} onClick={() => void go()}
            disabled={!ticketOk || !canSubmit || busy}>
            {busy ? t("working") : confirmLabel}
          </Button>
        </>
      }>
      <form onSubmit={(e) => { e.preventDefault(); void go(); }}
        style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
        {children}
        <Field label={ticketLabel ?? t("ticketLabel")}
          hint={ticket && !ticketOk ? t("ticketBad") : ticketHint ?? t("ticketHint")}>
          <Input id="crm-write-ticket" data-testid="crm-write-ticket" type="text" autoComplete="off" value={ticket}
            maxLength={27} placeholder="SUP-1024" onChange={(e) => setTicket(e.target.value)}
            aria-invalid={!!ticket && !ticketOk} />
        </Field>
        {error && <Callout tone="danger" role="alert">{error}</Callout>}
      </form>
      {unsavedDialog}
    </Modal>
  );
}
