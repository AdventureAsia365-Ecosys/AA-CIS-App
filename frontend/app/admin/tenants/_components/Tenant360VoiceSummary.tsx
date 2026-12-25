"use client";
// app/admin/tenants/_components/Tenant360VoiceSummary.tsx — AA-921 WM-28 (S300): the tenant's voice summary per writer
// on Tenant 360 › Brand & voice (tech lead S265: summaries live here, not on the Writing memory page). Reads the same
// GET /admin/writing-memory/tenants/{id}/voice as the Voice memory card (`summaries`, `eligibility`, `preference`).
//
//   per writer   its usable edits and pieces against the thresholds (settings, CIS 510), the newest summary with its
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
import { Badge, Button, ErrorState, Field, Input, K, Spinner, apiGet, mono, useFormat, useT, useToast, SPACE, TYPE, space } from "../../../_kit";
import {
  PREF_SETTINGS_HREF, RELEASES_HREF, SUMMARY_WRITERS, WM_API, draftBlock, summaryTone,
  runOutcome, type DraftBlock, type RunQueued, type SummaryEligibility, type SummaryWriter, type VoiceMemory, type VoiceSummary,
} from "@/lib/writingMemory";
import { useWmAdmin } from "../../lab/writing-memory/useWmAdmin";
import { Tenant360VoiceMemory } from "./Tenant360VoiceMemory";
import { useWmText } from "../../lab/writing-memory/useWmText";
import type { Translator } from "../../../_kit/core/i18n";
import { VS, checkKey } from "./voiceSummary.messages";
import { useReasonRule } from "../../_components/usePageLimits";

type T = Translator<typeof VS.en>;
const row: React.CSSProperties = { display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" };

function RowHead({ t, writer, s, elig }: {
  t: T; writer: SummaryWriter; s?: VoiceSummary; elig?: SummaryEligibility;
}) {
  const badge = s
    ? <Badge tone={summaryTone(s.shown_status)} dot={false}>{t(`status_${s.shown_status}` as const)}</Badge>
    : <Badge tone="neutral" dot={false}>{t("noSummary")}</Badge>;
  return (
    <div style={row}>
      <span style={{ fontFamily: mono, fontSize: TYPE.caption, fontWeight: 600 }}>{t(`writer_${writer}` as const)}</span>
      {badge}
      <span style={{ fontSize: TYPE.caption, color: K.muted }}>
        {elig ? t("edits", elig.signals, elig.pieces, elig.need_signals, elig.need_pieces) : t("editsUnknown")}
      </span>
    </div>
  );
}

function SummaryBody({ t, s }: { t: T; s: VoiceSummary }) {
  const { formatDateTime } = useFormat();
  const why = s.status === "rejected" && s.rejected_reason ? ` · ${t("rejectedWhy", s.rejected_reason)}` : "";
  const next = s.status === "candidate" ? ` · ${t("candidateNext")}` : "";
  return (
    <>
      <div style={{ fontSize: TYPE.small, lineHeight: 1.55, color: K.ink2, overflowWrap: "anywhere" }}>{s.rule_text}</div>
      {s.failed_checks.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: SPACE.lg, fontSize: TYPE.caption, color: K.danger }}>
          {s.failed_checks.map((c) => (
            <li key={c.check}>{t(checkKey(c.check))}{c.detail ? `: ${c.detail}` : ""}</li>
          ))}
        </ul>
      )}
      <div style={{ fontSize: TYPE.caption, color: K.muted2 }}>
        {t("drafted", s.created_at ? formatDateTime(s.created_at) : "—", s.support_signals ?? 0, s.support_pieces ?? 0)}
        {why}{next}
      </div>
    </>
  );
}

function BlockNote({ t, block }: { t: T; block: DraftBlock | null }) {
  if (!block || block === "no_permission") return null;
  return (
    <span style={{ fontSize: TYPE.caption, color: K.muted }}>
      {block === "off" ? <>{t("blockOff")} <Link href={PREF_SETTINGS_HREF}
        style={{ color: K.accentDeep }}>{t("openSetting")}</Link></> : t(`block_${block}` as const)}
    </span>
  );
}

function RejectForm({ t, busy, onReject, onCancel }: {
  t: T; busy: boolean; onReject: (reason: string) => void; onCancel: () => void;
}) {
  const rule = useReasonRule();
  const [reason, setReason] = useState("");
  return (
    <div style={{ display: "grid", gap: SPACE.xs, maxWidth: 480 }}>
      <Field label={t("reasonLabel")} required hint={t("reasonHint", rule.range)}>
        <Input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
      </Field>
      <div style={{ display: "flex", gap: SPACE.sm }}>
        <Button size="sm" variant="danger" disabled={!rule.ok(reason) || busy}
          onClick={() => onReject(reason.trim())}>{t("confirmReject")}</Button>
        <Button size="sm" variant="secondary" onClick={onCancel}>{t("cancel")}</Button>
      </div>
    </div>
  );
}

function useSummaryActions(tenantId: string, writer: SummaryWriter, t: T) {
  const toast = useToast();
  const qc = useQueryClient();
  const wm = useWmText();
  const [busy, setBusy] = useState(false);
  const report = (r: { ok: boolean; message?: string }, done: string) => {
    if (r.ok) toast.success(done);
    else toast.error(r.message ?? "");
  };
  const draft = async () => {
    setBusy(true);
    const r = await wm.send<RunQueued>("/run", "POST", { kind: "preference_summary", tenant_id: tenantId, writer });
    setBusy(false);
    report(r, r.ok && runOutcome(r.data) === "already_queued" ? t("alreadyQueued") : t("queued"));
  };
  const reject = async (ruleId: string, reason: string) => {
    setBusy(true);
    const r = await wm.send(`/candidates/${ruleId}/reject`, "POST", { reason });
    setBusy(false);
    report(r, t("rejected"));
    if (r.ok) qc.invalidateQueries({ queryKey: ["tenant360", tenantId, "voice"] });
    return r.ok;
  };
  return { busy, draft, reject };
}

function RowActions({ t, tenantId, writer, s, block }: {
  t: T; tenantId: string; writer: SummaryWriter; s?: VoiceSummary; block: DraftBlock | null;
}) {
  const { busy, draft, reject } = useSummaryActions(tenantId, writer, t);
  const [rejecting, setRejecting] = useState(false);
  const candidate = s?.status === "candidate";
  return (
    <>
      <div style={row}>
        <Button size="sm" variant="secondary" disabled={!!block || busy} onClick={draft}
          testId={`voice-summary-draft-${writer}`}>{t("draft")}</Button>
        <BlockNote t={t} block={block} />
        {candidate && !rejecting && (
          <Button size="sm" variant="ghost" onClick={() => setRejecting(true)}>{t("reject")}</Button>
        )}
        {candidate && <Link href={RELEASES_HREF} style={{ fontSize: TYPE.caption, color: K.accentDeep }}>{t("openReleases")}</Link>}
      </div>
      {rejecting && s && (
        <RejectForm t={t} busy={busy} onCancel={() => setRejecting(false)}
          onReject={async (reason) => { if (await reject(s.rule_id, reason)) setRejecting(false); }} />
      )}
    </>
  );
}

function WriterRow({ tenantId, writer, data, canWrite }: {
  tenantId: string; writer: SummaryWriter; data: VoiceMemory; canWrite: boolean;
}) {
  const t = useT(VS);
  const elig = data.eligibility?.[writer];
  const s = data.summaries?.find((x) => x.writer === writer);
  const block = draftBlock(data.preference, elig, s, canWrite);
  return (
    <div data-testid={`voice-summary-${writer}`} style={{ border: `1px solid ${K.line}`, borderRadius: 8, padding: SPACE.md,
      display: "grid", gap: SPACE.sm, minWidth: 0 }}>
      <RowHead t={t} writer={writer} s={s} elig={elig} />
      {s && <SummaryBody t={t} s={s} />}
      {canWrite && <RowActions t={t} tenantId={tenantId} writer={writer} s={s} block={block} />}
    </div>
  );
}

export function Tenant360VoiceSummary({ tenantId }: { tenantId: string }) {
  const t = useT(VS);
  const canWrite = useWmAdmin();
  const q = useQuery({ queryKey: ["tenant360", tenantId, "voice"],
    queryFn: () => apiGet<VoiceMemory>(`${WM_API}/tenants/${tenantId}/voice`) });
  return (
    <section style={{ minWidth: 0, marginTop: space(5) }} data-testid="tenant360-voice-summary">
      <div style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em", color: K.muted,
        margin: `${SPACE.lg} 0 ${SPACE.sm}` }}>{t("title")}</div>
      <div style={{ fontSize: TYPE.small, color: K.muted, marginBottom: SPACE.sm }}>{t("help")}</div>
      {q.isLoading ? (
        <div style={{ fontSize: TYPE.caption, color: K.muted, display: "flex", gap: SPACE.xs, alignItems: "center" }}>
          <Spinner size={12} /> {t("loading")}</div>
      ) : q.isError || !q.data ? (
        <ErrorState message={t("loadError", (q.error as Error)?.message ?? "")} onRetry={() => q.refetch()} />
      ) : (
        <div style={{ display: "grid", gap: SPACE.sm }}>
          <div style={{ fontSize: TYPE.caption, color: q.data.preference.enabled ? K.success : K.muted }}>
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

/** Brand & voice tab, below the brand identity: the voice summary per writer, then the Voice memory card. */
export function Tenant360VoiceSections({ tenantId }: { tenantId: string }) {
  return (
    <>
      <Tenant360VoiceSummary tenantId={tenantId} />
      <Tenant360VoiceMemory tenantId={tenantId} />
    </>
  );
}
