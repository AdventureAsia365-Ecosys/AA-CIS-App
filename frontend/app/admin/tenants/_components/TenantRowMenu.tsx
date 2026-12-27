"use client";
// app/admin/tenants/_components/TenantRowMenu.tsx
// AA-1308: the actions of one tenant in one kit menu: Open, Suspend or Resume, Offboard or Restore. The dialogs are
// those of the row buttons and the status pill before it (AA-797, AA-1217): the same confirm, the same reasons, the
// same calls. Which entries a role gets: lib/tenantDirectory.ts tenantRowActions.

import { useState } from "react";
import { Ban, ChevronRight, Loader2, Pause, Play, RotateCcw } from "lucide-react";
import { Button, Field, K, Modal, RowMenu, SPACE, TYPE, Textarea, useConfirm, useT, useUnsavedClose, type RowMenuItem } from "../../../_kit";
import { tenantRowActions, type TenantDirectoryControls, type TenantRowAction } from "@/lib/tenantDirectory";
import { TEN } from "../messages";
import type { Tenant } from "./tenantRow";
import { tenantStatus } from "./TenantStatus";

const spin = <Loader2 size={13} style={{ animation: "spin 1s linear infinite" }} />;

async function errorDetail(res: Response, fallback: string): Promise<string> {
  const body = await res.json().catch(() => ({}));
  return typeof body?.detail === "string" ? body.detail : fallback;
}

// AA-797 — Offboard needs a reason (offboarding audit trail): the account becomes offboarding (no studio sign-in)
// and queued jobs are cancelled. Data and settings are kept, so Restore can bring the tenant back.
function OffboardModal({ tenant, onClose, onDone }: { tenant: Tenant; onClose: () => void; onDone: () => void }) {
  const t = useT(TEN);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState("");
  const { ifClean, unsavedDialog } = useUnsavedClose(!!reason.trim(), { saving: busy });
  const close = () => { if (!busy) ifClean(onClose); };
  async function submit() {
    if (!reason.trim()) { setMissing(true); return; }
    setBusy(true); setError("");
    try {
      const res = await fetch(`/api/admin/tenants/${tenant.tenant_id}/offboard`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: reason.trim() }),
      });
      if (!res.ok) { setError(await errorDetail(res, t("offboardFailed"))); return; }
      onDone();
    } catch { setError(t("connectionError")); } finally { setBusy(false); }
  }
  return (
    <Modal open onClose={close} title={t("offboardTitle", tenant.name)} testId="tenant-offboard-modal"
      footer={
        <>
          <Button variant="secondary" onClick={close} disabled={busy}>{t("cancel")}</Button>
          <Button variant="danger" onClick={submit} disabled={busy}>{busy && spin} {t("offboard")}</Button>
        </>
      }>
      <p style={{ margin: `0 0 ${SPACE.md}`, fontSize: TYPE.small, color: K.muted }}>{t("offboardBody")}</p>
      <Field label={t("reason")} required error={missing && !reason.trim() ? t("reasonRequired") : undefined}>
        <Textarea value={reason} rows={3} disabled={busy} onChange={(e) => setReason(e.target.value)} />
      </Field>
      {error && <p role="alert" style={{ margin: `${SPACE.sm} 0 0`, fontSize: TYPE.small, color: K.danger }}>{error}</p>}
      {unsavedDialog}
    </Modal>
  );
}

export interface RestoreResult {
  tenant_id: string; tenant_name: string;
  cancelled_jobs: { id: string; kind: string }[];
}

// AA-797 — Restore (tech lead decision, 14/10/2026): offboarded -> active with the same plan, brand rules,
// config and content; jobs the offboard cancelled are not re-run. AA-1036: no API key is issued.
function RestoreModal({ tenant, onClose, onDone }: {
  tenant: Tenant; onClose: () => void; onDone: (r: RestoreResult) => void;
}) {
  const t = useT(TEN);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit() {
    setBusy(true); setError("");
    try {
      const res = await fetch(`/api/admin/tenants/${tenant.tenant_id}/restore`, { method: "POST" });
      if (!res.ok) { setError(await errorDetail(res, t("restoreFailed"))); return; }
      onDone(await res.json());
    } catch { setError(t("connectionError")); } finally { setBusy(false); }
  }
  return (
    <Modal open onClose={busy ? () => {} : onClose} title={t("restoreTitle", tenant.name)} testId="tenant-restore-modal"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>{t("cancel")}</Button>
          <Button variant="primary" onClick={submit} disabled={busy}>{busy && spin} {t("restore")}</Button>
        </>
      }>
      <p style={{ margin: `0 0 ${SPACE.sm}`, fontSize: TYPE.small, color: K.muted }}>{t("restoreBody")}</p>
      <ul style={{ margin: `0 0 ${SPACE.xs}`, paddingLeft: SPACE.lg, fontSize: TYPE.small, color: K.muted }}>
        <li>{t("restoreSignIn")}</li>
        <li>{t("restoreJobsA")} <strong style={{ color: K.ink }}>{t("restoreJobsB")}</strong>{t("restoreJobsC")}</li>
      </ul>
      {error && <p role="alert" style={{ margin: `${SPACE.sm} 0 0`, fontSize: TYPE.small, color: K.danger }}>{error}</p>}
    </Modal>
  );
}

/** Suspend (reason required) or resume (optional note), after a confirm that names the tenant and the consequence
 *  (AA-1217); the API writes the reason into the status audit row. */
function useStatusChange(tenant: Tenant, onChanged: () => void, onError: (message: string) => void) {
  const t = useT(TEN);
  const [busy, setBusy] = useState(false);
  const { confirm, confirmDialog } = useConfirm();
  async function change(suspending: boolean) {
    const answer = await confirm({
      title: t(suspending ? "suspendTitle" : "resumeTitle"),
      objectLabel: t("tenantObject"),
      object: tenant.name,
      consequence: t(suspending ? "suspendConsequence" : "resumeConsequence"),
      confirmLabel: t(suspending ? "suspendAction" : "resumeAction"),
      destructive: suspending,
      reason: { label: t(suspending ? "suspendReason" : "resumeReason"), required: suspending, maxLength: 2000 },
      testId: "tenant-status-confirm",
    });
    if (!answer) return;
    setBusy(true); onError("");
    try {
      const res = await fetch(`/api/admin/tenants/${tenant.tenant_id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_active: !suspending, ...(answer.reason ? { reason: answer.reason } : {}) }),
      });
      if (!res.ok) { onError(`${tenant.name}: ${await errorDetail(res, t("statusUpdateFailed"))}`); return; }
      onChanged();
    } catch { onError(`${tenant.name}: ${t("connectionError")}`); } finally { setBusy(false); }
  }
  return { change, busy, confirmDialog };
}

export function TenantRowMenu({ tenant, controls, onOpen, onChanged, onRestored, onError }: {
  tenant: Tenant;
  controls: TenantDirectoryControls;
  onOpen: (tenantId: string) => void;
  onChanged: () => void;
  onRestored: (r: RestoreResult) => void;
  /** A refused status change, "" when a new try starts: the page shows it above the list. */
  onError: (message: string) => void;
}) {
  const t = useT(TEN);
  const [dialog, setDialog] = useState<"offboard" | "restore" | null>(null);
  const { change, busy, confirmDialog } = useStatusChange(tenant, onChanged, onError);
  const entry: Record<TenantRowAction, RowMenuItem> = {
    open: { label: t("open"), icon: <ChevronRight size={14} />, onSelect: () => onOpen(tenant.tenant_id) },
    suspend: { label: t("suspendMenu"), icon: <Pause size={14} />, disabled: busy, divider: true, onSelect: () => change(true) },
    resume: { label: t("resumeMenu"), icon: <Play size={14} />, disabled: busy, divider: true, onSelect: () => change(false) },
    offboard: { label: t("offboardMenu"), icon: <Ban size={14} />, danger: true, onSelect: () => setDialog("offboard") },
    restore: { label: t("restoreMenu"), icon: <RotateCcw size={14} />, divider: true, onSelect: () => setDialog("restore") },
  };
  const actions = tenantRowActions({ ...tenant, status: tenantStatus(tenant) }, controls);
  const close = () => setDialog(null);
  return (
    <div onClick={(e) => e.stopPropagation()} style={{ display: "inline-flex" }}>
      <RowMenu label={t("actionsFor", tenant.name)} testId="tenant-row-menu" items={actions.map((a) => entry[a])} />
      {confirmDialog}
      {dialog === "offboard" && (
        <OffboardModal tenant={tenant} onClose={close} onDone={() => { close(); onChanged(); }} />
      )}
      {dialog === "restore" && (
        <RestoreModal tenant={tenant} onClose={close} onDone={(r) => { close(); onRestored(r); }} />
      )}
    </div>
  );
}
