"use client";
// app/admin/spend/AwsBillInvoice.tsx — the Invoice panel of the Monthly bills drawer (AI & spend › Spend ›
// Monthly bills): a reseller invoice recorded as the month's official AWS bill. Shows the linked invoice (number, date,
// amount, the Cost Explorer estimate and the difference, its PDF), the open proposal with Approve / Reject (Withdraw for
// one's own; maker-checker: self-approval only while two-person approval is off, recorded), the earlier invoices, and
// "Record invoice" (administrator, a past month, no open proposal).
//
// API (same-origin BFF, lib/rbac.ts "aws-bills"): GET /api/admin/aws-bills/{account}/{month}/invoices,
// GET .../invoices/{id}/pdf (JSON + base64), POST .../invoices, POST .../invoices/{id}/approve | reject (admin, Cognito).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, FilePlus, FileText, Undo2, X } from "lucide-react";
import { useState } from "react";
import {
  formatUsd, Badge, Button, ConfirmModal, ErrorState, Field, Input, K, Modal, RADIUS, Textarea, WriteOnly, apiGet, apiSend,
  sans, useAdminIdentity, useFormat, useLang, useT, useUnsavedClose, SPACE, TYPE, DateField,
} from "../../_kit";
import { draftChanged } from "@/lib/draftChanged";
import {
  base64ToBytes, bytesToBase64, canRecordInvoice, decisionsFor, deltaShare, invoiceFormErrors,
  invoicePath, todayUtc, type BillInvoice, type InvoiceForm, type InvoiceStatus, type InvoicesResp,
  type LinkedInvoice,
} from "@/lib/awsBillInvoices";
import { monthText, type BillDetail } from "@/lib/awsBills";
import { INVOICE } from "./awsBillInvoice.messages";

const noteStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, fontFamily: sans, lineHeight: 1.5 };
const cardStyle: React.CSSProperties = {
  background: K.card, border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, padding: `${SPACE.sm} ${SPACE.md}`,
  fontFamily: sans, fontSize: TYPE.small, color: K.ink, minWidth: 0, display: "flex", flexDirection: "column", gap: SPACE.xs,
};
const tabular: React.CSSProperties = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" };
const STATUS_KEY: Record<InvoiceStatus, "statusProposed" | "statusApproved" | "statusRejected" | "statusWithdrawn"
  | "statusSuperseded"> = {
  proposed: "statusProposed", approved: "statusApproved", rejected: "statusRejected", withdrawn: "statusWithdrawn",
  superseded: "statusSuperseded",
};
const STATUS_TONE: Record<InvoiceStatus, "warning" | "success" | "neutral" | "danger"> = {
  proposed: "warning", approved: "success", rejected: "danger", withdrawn: "neutral", superseded: "neutral",
};

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : "";
}

export function invoicesKey(account: string, month: string) {
  return ["aws-bill-invoices", account, month] as const;
}

/** The drawer section. `onChanged`: refetch the bill and the list after a write. */
export default function InvoicePanel({ b, onChanged }: { b: BillDetail; onChanged: () => void }) {
  const t = useT(INVOICE);
  const [recording, setRecording] = useState(false);
  const list = useQuery({
    queryKey: invoicesKey(b.account_key, b.month),
    queryFn: () => apiGet<InvoicesResp>(invoicePath(b.account_key, b.month)),
    retry: false,
  });
  return (
    <section data-testid="aws-bill-invoice" aria-label={t("title")}
      style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
      <PanelHeader b={b} data={list.data} onRecord={() => setRecording(true)} />
      {list.isError
        ? <ErrorState message={errorText(list.error) || t("loadError")} onRetry={() => list.refetch()} />
        : <PanelBody b={b} data={list.data} onChanged={onChanged} />}
      {recording && <RecordModal b={b} onClose={() => setRecording(false)}
        onDone={() => { setRecording(false); onChanged(); }} />}
    </section>
  );
}

function PanelHeader({ b, data, onRecord }: { b: BillDetail; data: InvoicesResp | undefined; onRecord: () => void }) {
  const t = useT(INVOICE);
  const { role } = useAdminIdentity();
  const open = (data?.invoices ?? []).some((i) => i.status === "proposed");
  const canRecord = !!data && !open && canRecordInvoice(role, b.month, todayUtc());
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center", justifyContent: "space-between" }}>
      <div style={{ fontWeight: 600, fontSize: TYPE.body, fontFamily: sans }}>{t("title")}</div>
      {canRecord && (
        <WriteOnly>
          <Button variant="secondary" size="sm" onClick={onRecord}><FilePlus size={13} /> {t("record")}</Button>
        </WriteOnly>
      )}
    </div>
  );
}

function PanelBody({ b, data, onChanged }: { b: BillDetail; data: InvoicesResp | undefined; onChanged: () => void }) {
  const t = useT(INVOICE);
  const invoices = data?.invoices ?? [];
  const open = invoices.find((i) => i.status === "proposed");
  const earlier = invoices.filter((i) => i.status !== "proposed" && !i.current);
  return (
    <>
      {b.invoice ? <Official b={b} inv={b.invoice} /> : <div style={noteStyle}>{t("none")}</div>}
      {open && data && <Proposal b={b} inv={open} resp={data} onChanged={onChanged} />}
      {earlier.length > 0 && <Earlier b={b} invoices={earlier} />}
      {!b.invoice && !open && <div style={noteStyle}>{t("intro")}</div>}
    </>
  );
}

function Official({ b, inv }: { b: BillDetail; inv: LinkedInvoice }) {
  const t = useT(INVOICE);
  const share = deltaShare(inv.delta_usd, inv.estimate_usd);
  const rows: [string, string][] = [
    [t("invoiceNumber"), inv.invoice_number],
    [t("invoiceDate"), inv.invoice_date],
    [t("amount"), formatUsd(inv.amount_usd)],
    [t("estimate"), inv.estimate_usd === null ? t("noEstimate") : formatUsd(inv.estimate_usd)],
    [t("difference"), share ? `${formatUsd(inv.delta_usd, { signed: true })} (${share})` : formatUsd(inv.delta_usd, { signed: true })],
  ];
  return (
    <div data-testid="aws-bill-invoice-official" style={cardStyle}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center", justifyContent: "space-between" }}>
        <Badge tone="success">{t("official")}</Badge>
        <PdfButton b={b} id={inv.invoice_id} />
      </div>
      <dl style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) auto", gap: `${SPACE.xs} ${SPACE.md}`, margin: 0 }}>
        {rows.map(([k, v]) => (
          <div key={k} style={{ display: "contents" }}>
            <dt style={noteStyle}>{k}</dt>
            <dd style={{ ...tabular, margin: 0, textAlign: "right", fontWeight: k === t("amount") ? 700 : 500 }}>{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function PdfButton({ b, id }: { b: BillDetail; id: number }) {
  const t = useT(INVOICE);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const download = async () => {
    setError(null);
    setBusy(true);
    try {
      const got = await apiGet<{ filename: string; content_base64: string; match: boolean }>(
        invoicePath(b.account_key, b.month, { id, action: "pdf" }));
      if (!got.match) setError(t("pdfMismatch"));
      const url = URL.createObjectURL(new Blob([base64ToBytes(got.content_base64) as BlobPart],
        { type: "application/pdf" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = got.filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <span style={{ display: "inline-flex", flexDirection: "column", alignItems: "flex-end", gap: SPACE["2xs"] }}>
      <Button variant="ghost" size="sm" onClick={download} disabled={busy} title={t("pdfTitle")}>
        <FileText size={13} /> {t("pdfButton")}
      </Button>
      {error && <span style={{ ...noteStyle, color: K.danger }}>{error}</span>}
    </span>
  );
}

type Decision = "approve" | "reject" | "withdraw";

function Proposal({ b, inv, resp, onChanged }: {
  b: BillDetail; inv: BillInvoice; resp: InvoicesResp; onChanged: () => void;
}) {
  const t = useT(INVOICE);
  const { role } = useAdminIdentity();
  const { formatDateTime } = useFormat();
  const [ask, setAsk] = useState<Decision | null>(null);
  const can = decisionsFor(role, inv, resp.two_person_approval);
  const delta = resp.estimate_usd === null ? null : Math.round((inv.amount_usd - resp.estimate_usd) * 100) / 100;
  return (
    <div data-testid="aws-bill-invoice-proposal" style={{ ...cardStyle, borderColor: K.amber }}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center", justifyContent: "space-between" }}>
        <Badge tone="warning">{t("pending")}</Badge>
        <PdfButton b={b} id={inv.invoice_id} />
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: `${SPACE.xs} ${SPACE.lg}` }}>
        <span><b>{inv.invoice_number}</b> · {inv.invoice_date}</span>
        <span style={{ ...tabular, fontWeight: 700 }}>{formatUsd(inv.amount_usd)}</span>
        <span style={noteStyle}>{t("estimate")}: {resp.estimate_usd === null ? t("noEstimate") : formatUsd(resp.estimate_usd)}
          {" · "}{t("difference")}: {formatUsd(delta, { signed: true })}</span>
      </div>
      <div style={noteStyle}>{t("proposedBy", formatDateTime(inv.proposed_at))}{inv.note ? ` · ${inv.note}` : ""}</div>
      {inv.mine && resp.two_person_approval && <div style={noteStyle}>{t("secondPerson")}</div>}
      <WriteOnly>
        <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, justifyContent: "flex-end" }}>
          {can.withdraw && <Button variant="ghost" size="sm" onClick={() => setAsk("withdraw")}>
            <Undo2 size={13} /> {t("withdraw")}</Button>}
          {can.reject && <Button variant="secondary" size="sm" onClick={() => setAsk("reject")}>
            <X size={13} /> {t("reject")}</Button>}
          {can.approve && <Button variant="primary" size="sm" onClick={() => setAsk("approve")}>
            <Check size={13} /> {t("approve")}</Button>}
        </div>
      </WriteOnly>
      <DecisionDialog b={b} inv={inv} ask={ask} onCancel={() => setAsk(null)}
        onDone={() => { setAsk(null); onChanged(); }} />
    </div>
  );
}

function DecisionDialog({ b, inv, ask, onCancel, onDone }: {
  b: BillDetail; inv: BillInvoice; ask: Decision | null; onCancel: () => void; onDone: () => void;
}) {
  const t = useT(INVOICE);
  const lang = useLang();
  const qc = useQueryClient();
  const decide = useMutation({
    mutationFn: (note: string) => apiSend<BillInvoice>(
      invoicePath(b.account_key, b.month, { id: inv.invoice_id, action: ask === "approve" ? "approve" : "reject" }),
      { method: "POST", body: note.trim() ? { note: note.trim() } : {} }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: invoicesKey(b.account_key, b.month) });
      onDone();
    },
  });
  const approving = ask === "approve";
  const title = approving ? t("approveTitle", inv.invoice_number)
    : ask === "reject" ? t("rejectTitle", inv.invoice_number) : t("withdrawTitle", inv.invoice_number);
  const body = approving ? (
    <>
      {t("approveBody", formatUsd(inv.amount_usd), monthText(b.month, lang))}
      {inv.mine && <div style={{ ...noteStyle, marginTop: SPACE.xs }}>{t("approveSelf")}</div>}
    </>
  ) : undefined;
  return (
    <ConfirmModal
      open={ask !== null}
      onClose={() => { decide.reset(); onCancel(); }}
      onConfirm={(note) => decide.mutate(note)}
      title={title}
      body={body}
      confirmLabel={approving ? t("approve") : ask === "reject" ? t("reject") : t("withdraw")}
      destructive={ask === "reject"}
      reason={approving ? undefined : ask === "reject"
        ? { label: t("rejectReason"), required: true, maxLength: 1000 }
        : { label: t("withdrawReason"), maxLength: 1000 }}
      busy={decide.isPending}
      error={decide.isError ? t("decideFailed", errorText(decide.error)) : null}
      testId="aws-bill-invoice-decide"
    />
  );
}

function Earlier({ b, invoices }: { b: BillDetail; invoices: BillInvoice[] }) {
  const t = useT(INVOICE);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      <div style={noteStyle}>{t("history")}</div>
      {invoices.map((i) => (
        <div key={i.invoice_id} style={{ ...cardStyle, flexDirection: "row", flexWrap: "wrap", alignItems: "center",
          justifyContent: "space-between", padding: `${SPACE.xs} ${SPACE.sm}` }}>
          <span style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center", minWidth: 0 }}>
            <Badge tone={STATUS_TONE[i.status]}>{t(STATUS_KEY[i.status])}</Badge>
            <span style={{ overflowWrap: "anywhere" }}>{i.invoice_number}</span>
            <span style={tabular}>{formatUsd(i.amount_usd)}</span>
            {i.self_approved && <span style={noteStyle}>{t("selfApproved")}</span>}
            {i.status === "approved" && <span style={noteStyle}>{t("earlierRevision")}</span>}
            {i.decision_note && <span style={noteStyle}>{i.decision_note}</span>}
          </span>
          <PdfButton b={b} id={i.invoice_id} />
        </div>
      ))}
    </div>
  );
}

const EMPTY_FORM: InvoiceForm = { invoice_number: "", invoice_date: "", amount_usd: "", file: null, note: "" };

// Mounted only while it is open, so what was typed for one bill never shows for the next.
function RecordModal({ b, onClose, onDone }: {
  b: BillDetail; onClose: () => void; onDone: () => void;
}) {
  const t = useT(INVOICE);
  const lang = useLang();
  const qc = useQueryClient();
  const [form, setForm] = useState<InvoiceForm>(EMPTY_FORM);
  const [file, setFile] = useState<File | null>(null);
  const [touched, setTouched] = useState(false);
  const errors = invoiceFormErrors(form, b.month, todayUtc());
  const save = useMutation({
    mutationFn: async () => apiSend<BillInvoice>(invoicePath(b.account_key, b.month), {
      method: "POST",
      body: { invoice_number: form.invoice_number.trim(), invoice_date: form.invoice_date,
        amount_usd: form.amount_usd.trim(), pdf_filename: file?.name ?? "invoice.pdf",
        pdf_base64: bytesToBase64(new Uint8Array(await file!.arrayBuffer())), note: form.note.trim() || null },
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: invoicesKey(b.account_key, b.month) });
      onDone();
    },
  });
  const set = (k: keyof InvoiceForm, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const err = (k: keyof InvoiceForm) => (touched && errors[k] ? t(ERROR_KEY[errors[k]!]) : undefined);
  const submit = () => {
    setTouched(true);
    if (Object.keys(errors).length === 0) save.mutate();
  };
  const { ifClean, unsavedDialog } = useUnsavedClose(file !== null || draftChanged(form, EMPTY_FORM), { saving: save.isPending });
  const close = () => ifClean(onClose);
  return (
    <Modal open onClose={save.isPending ? () => {} : close} width={480}
      title={t("recordTitle", monthText(b.month, lang))} testId="aws-bill-invoice-record" pinFooter
      footer={(
        <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, justifyContent: "flex-end" }}>
          <Button variant="secondary" size="sm" onClick={close} disabled={save.isPending}>{t("cancel")}</Button>
          <Button variant="primary" size="sm" onClick={submit} disabled={save.isPending}>
            {save.isPending ? t("saving") : t("save")}
          </Button>
        </div>
      )}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
        <div style={noteStyle}>{t("recordHint")}</div>
        <Field label={t("fieldNumber")} required error={err("invoice_number")}>
          <Input value={form.invoice_number} maxLength={64} onChange={(e) => set("invoice_number", e.target.value)} />
        </Field>
        <Field label={t("fieldDate")} required error={err("invoice_date")}>
          <DateField value={form.invoice_date} min={`${b.month}-01`} max={todayUtc()}
            onChange={(v) => set("invoice_date", v)} />
        </Field>
        <Field label={t("fieldAmount")} required error={err("amount_usd")}>
          <Input inputMode="decimal" value={form.amount_usd} placeholder="0.00"
            onChange={(e) => set("amount_usd", e.target.value)} />
        </Field>
        <Field label={t("fieldFile")} required error={err("file")}>
          <Input type="file" accept="application/pdf,.pdf" onChange={(e) => {
            const f = e.target.files?.[0] ?? null;
            setFile(f);
            setForm((x) => ({ ...x, file: f ? { name: f.name, size: f.size, type: f.type } : null }));
          }} />
        </Field>
        <Field label={t("fieldNote")} error={err("note")}>
          <Textarea rows={2} maxLength={500} value={form.note} onChange={(e) => set("note", e.target.value)} />
        </Field>
        {save.isError && <div style={{ ...noteStyle, color: K.danger }}>{t("saveFailed", errorText(save.error))}</div>}
      </div>
      {unsavedDialog}
    </Modal>
  );
}

const ERROR_KEY = {
  numberRequired: "errNumberRequired", numberTooLong: "errNumberTooLong", dateInvalid: "errDateInvalid",
  dateRange: "errDateRange", amountInvalid: "errAmountInvalid", amountRange: "errAmountRange",
  fileRequired: "errFileRequired", fileTooBig: "errFileTooBig", fileNotPdf: "errFileNotPdf",
  noteTooLong: "errNoteTooLong",
} as const;
