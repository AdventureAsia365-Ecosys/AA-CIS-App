"use client";
// app/admin/tenants/agencies/consoleUi.tsx
// AA-941 (S-01) — small building blocks shared by the agency list and the agency drawer: form field + label, drawer
// section, and WriteModal, the one confirm dialog every L1 write goes through (it asks for the ticket reference,
// the CRM refuses a write without one, and shows the CRM's refusal inline, code included).

import { AlertTriangle } from "lucide-react";
import { useState } from "react";
import { Button, K, Modal, RADIUS, sans, useT, Input, SPACE, TYPE } from "../../../_kit";
import { isTicket, type WriteResult } from "@/lib/crmConsole";
import { AGENCIES } from "./messages";

export const fieldStyle: React.CSSProperties = {
  fontSize: TYPE.body, padding: `${SPACE.sm} ${SPACE.sm}`, border: `1px solid ${K.line}`, borderRadius: RADIUS.sm, background: K.card,
  color: K.ink, width: "100%", boxSizing: "border-box", fontFamily: sans, minHeight: 36,
};

export const noteStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.5, fontFamily: sans };

export function Field({ label, htmlFor, hint, children }: {
  label: string; htmlFor: string; hint?: React.ReactNode; children: React.ReactNode;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, minWidth: 0 }}>
      <label htmlFor={htmlFor} style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink3 }}>{label}</label>
      {children}
      {hint && <span style={{ fontSize: TYPE.caption, color: K.muted }}>{hint}</span>}
    </div>
  );
}

export function Section({ title, aside, children, testId }: {
  title: string; aside?: React.ReactNode; children: React.ReactNode; testId?: string;
}) {
  return (
    <section data-testid={testId} style={{
      border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, padding: `${SPACE.md} ${SPACE.md}`, display: "flex",
      flexDirection: "column", gap: SPACE.sm, minWidth: 0,
    }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: SPACE.sm, flexWrap: "wrap" }}>
        <h3 style={{ margin: 0, fontSize: TYPE.body, fontWeight: 700, color: K.ink, fontFamily: sans }}>{title}</h3>
        {aside}
      </div>
      {children}
    </section>
  );
}

export function InlineError({ message }: { message: string }) {
  return (
    <div role="alert" style={{
      display: "flex", gap: SPACE.sm, alignItems: "flex-start", padding: `${SPACE.sm} ${SPACE.sm}`, borderRadius: RADIUS.md,
      background: K.dangerSoft, color: K.danger, fontSize: TYPE.small, lineHeight: 1.45, fontFamily: sans,
    }}>
      <AlertTriangle size={14} style={{ flexShrink: 0, marginTop: SPACE["2xs"] }} />
      <span style={{ color: K.ink, overflowWrap: "anywhere" }}>{message}</span>
    </div>
  );
}

/** The confirm dialog of every L1 write: what will happen, the action's own fields, the ticket reference. */
export function WriteModal<T>({
  open, onClose, title, children, confirmLabel, destructive = false, canSubmit = true, ticketLabel, ticketHint, submit, onDone,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children?: React.ReactNode;
  confirmLabel: string;
  destructive?: boolean;
  canSubmit?: boolean;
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

  const close = () => {
    if (busy) return;
    setTicket("");
    setError(null);
    onClose();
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
        <Field label={ticketLabel ?? t("ticketLabel")} htmlFor="crm-write-ticket"
          hint={ticket && !ticketOk ? t("ticketBad") : ticketHint ?? t("ticketHint")}>
          <Input id="crm-write-ticket" data-testid="crm-write-ticket" type="text" autoComplete="off" value={ticket}
            maxLength={27} placeholder="SUP-1024" onChange={(e) => setTicket(e.target.value)} style={fieldStyle}
            aria-invalid={!!ticket && !ticketOk} />
        </Field>
        {error && <InlineError message={error} />}
      </form>
    </Modal>
  );
}
