"use client";
// app/admin/tenant-qa/compliance/FlagDrawer.tsx — one flag: what was found, what the tenant reads, the release of a held
// text (POST …/{flag_id}/release, its reason between the lengths of Platform settings) and, AA-1309, how a resolved flag
// was resolved: the outcome, who, when and the reason. AA-1303: shown in the review panel Supply copy uses too, with
// Previous / Next (J / K) through the rows of the page; a typed reason is asked about before every move.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type RefObject } from "react";
import {
  Button, Field, K, SPACE, TYPE, Textarea, apiSend, mono, useCanWrite, useFormat, useT, useUnsavedClose, Callout, type Translator,
} from "../../../_kit";
import { DecisionKeys } from "../../_components/DecisionKeys";
import { EvidenceTarget, ReviewPanel, type EvidenceLink } from "../../_components/ReviewPanel";
import { useReasonRule } from "../../_components/usePageLimits";
import { DrawerSection, ERROR_GAP } from "../quality/pieceParts";
import { COMPLIANCE } from "./messages";
import { useOutcome, type FlagRow } from "./shared";

const list: React.CSSProperties = { margin: `${SPACE.xs} 0 0 ${SPACE.lg}`, padding: 0, listStyle: "disc" };

const LINKS_ID = "flag-links";
const TENANT_READS_ID = "flag-tenant-reads";

/** The finding codes in words, then what happens to the piece. */
function Why({ flag }: { flag: FlagRow }) {
  const t = useT(COMPLIANCE);
  const outcome = useOutcome();
  return (
    <>
      {flag.codes.length > 0 && <ul style={list}>{flag.codes.map((c) => <li key={c}>{t(`code_${c}` as "code_no_aa_subject")}</li>)}</ul>}
      <div style={{ marginTop: SPACE.xs }}>{outcome(flag)}</div>
    </>
  );
}

function Findings({ flag }: { flag: FlagRow }) {
  const t = useT(COMPLIANCE);
  const links = flag.detail.refused_links ?? [];
  return (
    <>
      <DrawerSection title={t("drawerPiece")}>
        <div style={{ color: K.muted }}>{t("drawerStage")}: {t(`stage_${flag.stage}`)}</div>
        {flag.tour_name && <div>{t("drawerTour")}: {flag.tour_name}</div>}
        {flag.external_url && (
          <div style={{ overflowWrap: "anywhere" }}>
            {t("drawerPost")}: <a href={flag.external_url} target="_blank" rel="noreferrer">{flag.external_url}</a>
          </div>
        )}
      </DrawerSection>
      {links.length > 0 && (
        <EvidenceTarget id={LINKS_ID} name={t("drawerLinks")}>
          <DrawerSection title={t("drawerLinks")}>
            <ul style={{ ...list, fontFamily: mono, fontSize: TYPE.caption }}>
              {links.map((u) => <li key={u} style={{ overflowWrap: "anywhere" }}>{u}</li>)}
            </ul>
          </DrawerSection>
        </EvidenceTarget>
      )}
      {flag.detail.draft_error && <Callout tone="danger" role="alert" style={ERROR_GAP}>{t("draftError", String(flag.detail.draft_error))}</Callout>}
      <EvidenceTarget id={TENANT_READS_ID} name={t("colTenantSees")}>
        <DrawerSection title={t("colTenantSees")}>
          <div style={{ background: K.bg, borderRadius: 8, padding: SPACE.md }}>{flag.tenant_message}</div>
        </DrawerSection>
      </EvidenceTarget>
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

function evidenceOf(flag: FlagRow, t: Translator<typeof COMPLIANCE.en>): EvidenceLink[] {
  const links = flag.detail.refused_links?.length ? [{ label: t("drawerLinks"), targetId: LINKS_ID }] : [];
  return [...links, { label: t("colTenantSees"), targetId: TENANT_READS_ID }];
}

/** The release of a held text; `error` stays with the typed reason. */
function useRelease(flag: FlagRow, reason: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      // the hash of the text the check read: the API refuses (409) when the tenant changed the text since
      apiSend(`/api/admin/tenant-qa/compliance/${flag.flag_id}/release`, {
        body: { reason: reason.trim(), content_sha256: flag.detail.content_sha256 ?? "" },
      }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["tenant-qa-compliance"] }); },
  });
}

/** Release, off until the reason has its length: A then moves to the reason. */
function ReleaseButton({ ready, busy, reason, onRelease }: {
  ready: boolean; busy: boolean; reason: RefObject<HTMLTextAreaElement | null>; onRelease: () => void;
}) {
  const t = useT(COMPLIANCE);
  const button = useRef<HTMLButtonElement>(null);
  return (
    <>
      <Button ref={button} variant="primary" size="sm" disabled={!ready || busy} onClick={onRelease}>
        {busy ? t("releasing") : t("releaseButton")}
      </Button>
      <DecisionKeys approve={{ label: t("releaseButton"), button, unlock: () => reason.current }} busy={busy} />
    </>
  );
}

export function FlagDrawer({ flag, notice, position, onPrev, onNext, onReleased, onClose }: {
  flag: FlagRow;
  /** What the decision before this one did, when it opened this flag. */
  notice?: string | null;
  position: { index: number; total: number };
  /** Null at the end of the list. */
  onPrev: (() => void) | null;
  onNext: (() => void) | null;
  /** After a successful release, while this flag is still the open one. */
  onReleased: () => void;
  onClose: () => void;
}) {
  const t = useT(COMPLIANCE);
  const rule = useReasonRule();
  const [reason, setReason] = useState("");
  const reasonField = useRef<HTMLTextAreaElement>(null);
  const mayWrite = useCanWrite("quality.write", { e2eAllowlisted: true });
  const mayRelease = flag.kind === "subject_gate" && flag.state === "open" && mayWrite;
  const release = useRelease(flag, reason);
  const { ifClean, unsavedDialog } = useUnsavedClose(!!reason.trim(), { saving: release.isPending });
  const asked = (go: (() => void) | null) => go && (() => ifClean(go));   // a typed reason is asked about first
  // onReleased is given to mutate(), not to the mutation: it does not run for a drawer closed in the meantime
  const decisions = mayRelease ? (
    <ReleaseButton ready={rule.ok(reason)} busy={release.isPending} reason={reasonField}
      onRelease={() => release.mutate(undefined, { onSuccess: onReleased })} />
  ) : undefined;
  return (
    <ReviewPanel frame="drawer" title={flag.piece_title || t("noTitle")} reasons={<Why flag={flag} />} evidence={evidenceOf(flag, t)}
      position={position} onPrev={asked(onPrev)} onNext={asked(onNext)}
      decisions={decisions} busy={release.isPending} onClose={() => ifClean(onClose)}>
      <div style={{ fontSize: TYPE.small }}>
        {notice && <Callout tone="success" role="status" style={ERROR_GAP}>{notice}</Callout>}
        {flag.state === "resolved" && <Resolution flag={flag} />}
        <Findings flag={flag} />
        {mayRelease && (
          <Field label={t("releaseReason")} hint={`${t("releaseHelp")} ${rule.range}`}>
            <Textarea ref={reasonField} value={reason} onChange={(e) => setReason(e.target.value)} rows={3} maxLength={rule.max} />
          </Field>
        )}
        {release.isError && <Callout tone="danger" role="alert" style={ERROR_GAP}>{release.error.message}</Callout>}
        {unsavedDialog}
      </div>
    </ReviewPanel>
  );
}
