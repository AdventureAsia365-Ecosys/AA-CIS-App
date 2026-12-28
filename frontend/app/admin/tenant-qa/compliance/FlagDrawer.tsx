"use client";
// app/admin/tenant-qa/compliance/FlagDrawer.tsx — one flag: what was found, what the tenant reads, the release of a held
// text (POST …/{flag_id}/release, its reason between the lengths of Platform settings) and, AA-1309, how a resolved flag
// was resolved: the outcome, who, when and the reason.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  Button, Drawer, Field, K, SPACE, TYPE, Textarea, apiSend, mono, useFormat, useT, useUnsavedClose, Callout,
} from "../../../_kit";
import { useReasonRule } from "../../_components/usePageLimits";
import { DrawerSection, ERROR_GAP } from "../quality/pieceParts";
import { COMPLIANCE } from "./messages";
import type { FlagRow } from "./shared";

const list: React.CSSProperties = { margin: `${SPACE.xs} 0 0 ${SPACE.lg}`, padding: 0 };

function Findings({ flag }: { flag: FlagRow }) {
  const t = useT(COMPLIANCE);
  const links = flag.detail.refused_links ?? [];
  return (
    <>
      <DrawerSection title={t("drawerFindings")}>
        <ul style={list}>{flag.codes.map((c) => <li key={c}>{t(`code_${c}` as "code_no_aa_subject")}</li>)}</ul>
        <div style={{ color: K.muted, marginTop: SPACE.xs }}>{t("drawerStage")}: {t(`stage_${flag.stage}`)}</div>
        {flag.tour_name && <div>{t("drawerTour")}: {flag.tour_name}</div>}
        {flag.external_url && (
          <div style={{ overflowWrap: "anywhere" }}>
            {t("drawerPost")}: <a href={flag.external_url} target="_blank" rel="noreferrer">{flag.external_url}</a>
          </div>
        )}
      </DrawerSection>
      {links.length > 0 && (
        <DrawerSection title={t("drawerLinks")}>
          <ul style={{ ...list, fontFamily: mono, fontSize: TYPE.caption }}>
            {links.map((u) => <li key={u} style={{ overflowWrap: "anywhere" }}>{u}</li>)}
          </ul>
        </DrawerSection>
      )}
      {flag.detail.draft_error && <Callout tone="danger" role="alert" style={ERROR_GAP}>{t("draftError", String(flag.detail.draft_error))}</Callout>}
      <DrawerSection title={t("colTenantSees")}>
        <div style={{ background: K.bg, borderRadius: 8, padding: SPACE.md }}>{flag.tenant_message}</div>
      </DrawerSection>
    </>
  );
}

function useResolver(): (flag: FlagRow) => string {
  const t = useT(COMPLIANCE);
  return (flag) => {
    if (flag.resolved_by_name) return flag.resolved_by_name;
    return flag.resolved_by?.startsWith("admin") ? t("byAdmin") : t("bySystem");
  };
}

function Resolution({ flag }: { flag: FlagRow }) {
  const t = useT(COMPLIANCE);
  const { formatDateTime } = useFormat();
  const by = useResolver();
  const facts: [string, string][] = [
    [t("resolvedWhat"), flag.resolution ? t(`resolution_${flag.resolution}`) : "—"],
    [t("resolvedBy"), by(flag)],
    [t("resolvedAt"), formatDateTime(flag.resolved_at)],
    [t("resolvedWhy"), flag.detail.release_reason || t("noReason")],
  ];
  return (
    <div data-testid="compliance-resolution">
      <DrawerSection title={t("resolvedTitle")}>
        <dl style={{ display: "grid", gridTemplateColumns: "max-content minmax(0, 1fr)", gap: `${SPACE.xs} ${SPACE.md}`, margin: 0 }}>
          {facts.map(([name, value]) => (
            <div key={name} style={{ display: "contents" }}>
              <dt style={{ color: K.muted }}>{name}</dt><dd style={{ margin: 0, overflowWrap: "anywhere" }}>{value}</dd>
            </div>
          ))}
        </dl>
      </DrawerSection>
    </div>
  );
}

export function FlagDrawer({ flag, onClose }: { flag: FlagRow; onClose: () => void }) {
  const t = useT(COMPLIANCE);
  const rule = useReasonRule();
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const held = flag.kind === "subject_gate" && flag.state === "open";
  const release = useMutation({
    mutationFn: () =>
      // the hash of the text the check read: the API refuses (409) when the tenant changed the text since
      apiSend(`/api/admin/tenant-qa/compliance/${flag.flag_id}/release`, {
        body: { reason: reason.trim(), content_sha256: flag.detail.content_sha256 ?? "" },
      }),
    onSuccess: () => { onClose(); void qc.invalidateQueries({ queryKey: ["tenant-qa-compliance"] }); },
  });
  const { ifClean, unsavedDialog } = useUnsavedClose(!!reason.trim(), { saving: release.isPending });
  const footer = held ? (
    <Button variant="primary" disabled={!rule.ok(reason) || release.isPending} onClick={() => release.mutate()}>
      {release.isPending ? t("releasing") : t("releaseButton")}
    </Button>
  ) : undefined;
  return (
    <Drawer open onClose={() => ifClean(onClose)} title={flag.piece_title || t("noTitle")} footer={footer}>
      <div style={{ fontSize: TYPE.small }}>
        {flag.state === "resolved" && <Resolution flag={flag} />}
        <Findings flag={flag} />
        {held && (
          <Field label={t("releaseReason")} hint={`${t("releaseHelp")} ${rule.range}`}>
            <Textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} maxLength={rule.max} />
          </Field>
        )}
        {release.isError && <Callout tone="danger" role="alert" style={ERROR_GAP}>{release.error.message}</Callout>}
        {unsavedDialog}
      </div>
    </Drawer>
  );
}
