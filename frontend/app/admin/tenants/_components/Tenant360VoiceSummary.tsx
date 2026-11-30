"use client";
// app/admin/tenants/_components/Tenant360VoiceSummary.tsx — AA-921 WM-28 (S300): the tenant's voice summary per writer
// on Tenant 360 › Brand & voice (tech lead S265: summaries live here, not on the Writing memory page). Reads the same
// GET /admin/writing-memory/tenants/{id}/voice as the Voice memory card (`summaries`, `eligibility`, `preference`).
//
//   per writer   its usable edits and pieces against the thresholds (settings, CIS 509), the newest summary with its
//                status (a quarantined draft shows the check that stopped it), and for an admin who may write:
//                Draft summary   POST /admin/writing-memory/run {kind: preference_summary, tenant_id, writer} (one paid
//                                judge-route call, in the learning-loop caps); disabled with the reason when the switch
//                                is off, the writer lacks edits or a summary is still open
//                Reject          POST /admin/writing-memory/candidates/{id}/reject {reason} (a candidate)
//   A summary reaches the writers only through a tenant release (Writing memory › Releases): its approval click
//   approves the summary. Admin only; the tenant never sees any of it.

import Link from "next/link";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge, Button, ErrorState, Field, Input, K, Spinner, apiGet, mono, useFormat, useT, useToast } from "../../../_kit";
import {
  PREF_SETTINGS_HREF, RELEASES_HREF, SUMMARY_WRITERS, WM_API, draftBlock, summaryTone,
  type SummaryWriter, type VoiceMemory, type VoiceSummary,
} from "@/lib/writingMemory";
import { useWmAdmin } from "../../lab/writing-memory/useWmAdmin";
import { useWmText } from "../../lab/writing-memory/useWmText";
import { VS, checkKey } from "./voiceSummary.messages";

function WriterRow({ tenantId, writer, data, canWrite }: {
  tenantId: string; writer: SummaryWriter; data: VoiceMemory; canWrite: boolean;
}) {
  const t = useT(VS);
  const { formatDateTime } = useFormat();
  const toast = useToast();
  const qc = useQueryClient();
  const wm = useWmText();
  const [busy, setBusy] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const elig = data.eligibility?.[writer];
  const s: VoiceSummary | undefined = data.summaries?.find((x) => x.writer === writer);
  const block = draftBlock(data.preference, elig, s, canWrite);

  async function draft() {
    setBusy(true);
    const r = await wm.send<{ job_id: string }>("/run", "POST",
      { kind: "preference_summary", tenant_id: tenantId, writer });
    setBusy(false);
    if (r.ok) toast.success(t("queued"));
    else toast.error(r.message);
  }
  async function reject() {
    if (!s) return;
    setBusy(true);
    const r = await wm.send(`/candidates/${s.rule_id}/reject`, "POST", { reason: reason.trim() });
    setBusy(false);
    if (r.ok) {
      toast.success(t("rejected"));
      setRejecting(false); setReason("");
      qc.invalidateQueries({ queryKey: ["tenant360", tenantId, "voice"] });
    } else toast.error(r.message);
  }

  return (
    <div data-testid={`voice-summary-${writer}`} style={{ border: `1px solid ${K.line}`, borderRadius: 8, padding: 12,
      display: "grid", gap: 8, minWidth: 0 }}>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <span style={{ fontFamily: mono, fontSize: 12, fontWeight: 600 }}>{t(`writer_${writer}` as const)}</span>
        {s ? <Badge tone={summaryTone(s.shown_status)} dot={false}>{t(`status_${s.shown_status}` as const)}</Badge>
          : <Badge tone="neutral" dot={false}>{t("noSummary")}</Badge>}
        <span style={{ fontSize: 11.5, color: K.muted }}>
          {elig ? t("edits", elig.signals, elig.pieces, elig.need_signals, elig.need_pieces) : t("editsUnknown")}
        </span>
      </div>
      {s && (
        <div style={{ fontSize: 12.5, lineHeight: 1.55, color: K.ink2, overflowWrap: "anywhere" }}>{s.rule_text}</div>
      )}
      {s && s.failed_checks.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 18, fontSize: 11.5, color: K.danger }}>
          {s.failed_checks.map((c) => (
            <li key={c.check}>{t(checkKey(c.check))}{c.detail ? `: ${c.detail}` : ""}</li>
          ))}
        </ul>
      )}
      {s && (
        <div style={{ fontSize: 11, color: K.muted2 }}>
          {t("drafted", s.created_at ? formatDateTime(s.created_at) : "—", s.support_signals ?? 0, s.support_pieces ?? 0)}
          {s.rejected_reason && s.status === "rejected" ? ` · ${t("rejectedWhy", s.rejected_reason)}` : ""}
          {s.status === "candidate" ? ` · ${t("candidateNext")}` : ""}
        </div>
      )}
      {canWrite && (
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <Button size="sm" variant="secondary" disabled={!!block || busy} onClick={draft}
            data-testid={`voice-summary-draft-${writer}`}>
            {busy ? <Spinner size={12} /> : null} {t("draft")}
          </Button>
          {block && block !== "no_permission" && (
            <span style={{ fontSize: 11.5, color: K.muted }}>
              {block === "off" ? <>{t("blockOff")} <Link href={PREF_SETTINGS_HREF}
                style={{ color: K.accentDeep }}>{t("openSetting")}</Link></> : t(`block_${block}` as const)}
            </span>
          )}
          {s?.status === "candidate" && !rejecting && (
            <Button size="sm" variant="ghost" onClick={() => setRejecting(true)}>{t("reject")}</Button>
          )}
          {s?.status === "candidate" && (
            <Link href={RELEASES_HREF} style={{ fontSize: 12, color: K.accentDeep }}>{t("openReleases")}</Link>
          )}
        </div>
      )}
      {rejecting && (
        <div style={{ display: "grid", gap: 6, maxWidth: 480 }}>
          <Field label={t("reasonLabel")} required hint={t("reasonHint")}>
            <Input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
          </Field>
          <div style={{ display: "flex", gap: 8 }}>
            <Button size="sm" variant="danger" disabled={reason.trim().length < 3 || busy} onClick={reject}>
              {t("confirmReject")}</Button>
            <Button size="sm" variant="secondary" onClick={() => { setRejecting(false); setReason(""); }}>
              {t("cancel")}</Button>
          </div>
        </div>
      )}
    </div>
  );
}

export function Tenant360VoiceSummary({ tenantId }: { tenantId: string }) {
  const t = useT(VS);
  const canWrite = useWmAdmin();
  const q = useQuery({ queryKey: ["tenant360", tenantId, "voice"],
    queryFn: () => apiGet<VoiceMemory>(`${WM_API}/tenants/${tenantId}/voice`) });
  return (
    <section style={{ minWidth: 0, marginTop: 22 }} data-testid="tenant360-voice-summary">
      <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em", color: K.muted,
        margin: "18px 0 8px" }}>{t("title")}</div>
      <div style={{ fontSize: 12.5, color: K.muted, marginBottom: 10 }}>{t("help")}</div>
      {q.isLoading ? (
        <div style={{ fontSize: 12, color: K.muted, display: "flex", gap: 6, alignItems: "center" }}>
          <Spinner size={12} /> {t("loading")}</div>
      ) : q.isError || !q.data ? (
        <ErrorState message={t("loadError", (q.error as Error)?.message ?? "")} onRetry={() => q.refetch()} />
      ) : (
        <div style={{ display: "grid", gap: 10 }}>
          <div style={{ fontSize: 12, color: q.data.preference.enabled ? K.success : K.muted }}>
            {q.data.preference.enabled ? t("switchOn") : t("switchOff")}
          </div>
          {SUMMARY_WRITERS.map((w) => (
            <WriterRow key={w} tenantId={tenantId} writer={w} data={q.data} canWrite={canWrite} />
          ))}
        </div>
      )}
    </section>
  );
}
