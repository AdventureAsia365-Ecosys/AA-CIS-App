"use client";
// app/admin/platform/settings/SettingPropose.tsx — the change dialog of Platform › Settings (moved out of
// SettingsRegistry.tsx in the AA-1096 S280 UX fix round).
//
// The guide, the scope (platform or one tenant), the value in force at that scope, the new value (by value type, the
// unit in the label), the reason, the evidence link, "Effective from" (never in the past: the input's min is now and
// the form and the API refuse an older time) and "approve it now" when allowed: always while two-person approval is
// off, and for a single-approval key also while it is on (the server checks the second person for maker_checker keys
// only). The form says before sending when the scope already has an open proposal (one per key and scope) and when an
// approved change is scheduled for the scope (approving this one cancels it: the newest decision wins). The form's
// problems are worded in the page's language (useSettingWords). AA-963 / AA-970 (S282): a CRM agency key is changed
// for the platform or for one agency (SettingScope AgencyScopeFields; the body names the agency: proposalBody).
// AA-1311: "approve it now" starts unticked for a maker_checker key (lib approvesByDefault), and each problem is shown at
// its own field.

import { useState } from "react";
import { Button, Checkbox, Field, Input, K, Modal, Select, Textarea, mono, useT, useToast, useUnsavedClose, SPACE, TYPE } from "../../../_kit";
import {
  approvesByDefault, boundsText, canApplyAtOnce, draftProblems, draftText, effectiveInPast, localMinute, loosens, openProposal, parseDraft,
  initialScope, proposalBody, proposalPath, scheduledOf, scopeReady, scopeTarget, scopeTenant, type ProposalDraft, type ScopeChoice,
  type SettingItem, type ValueOf,
} from "@/lib/settingsRegistry";
import { SETTINGS } from "./messages";
import { DraftNow, GuideDetails } from "./SettingGuide";
import { draftChanged } from "@/lib/draftChanged";
import { ScopeCurrent, ScopeFields } from "./SettingScope";
import { post } from "./settingsApi";
import { useSettingWords } from "./useSettingWords";
import { useReasonRule } from "../../_components/usePageLimits";

const small = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.45 } as const;

/** The value input of the change dialog, by value type. */
function ValueInput({ item, text, error, onText }: {
  item: SettingItem; text: string; error: string | null; onText: (text: string) => void;
}) {
  const t = useT(SETTINGS);
  const { words } = useSettingWords();
  const label = item.unit && item.value_type !== "bool" && item.value_type !== "enum"
    ? `${t("newValue")} (${words.unit(item.unit)})` : t("newValue");
  if (item.value_type === "bool") {
    return (
      <Field label={label} error={error}>
        <Select value={text} onChange={(e) => onText(e.target.value)}
          options={[{ value: "on", label: t("on") }, { value: "off", label: t("off") }]} />
      </Field>
    );
  }
  if (item.value_type === "enum") {
    return (
      <Field label={label} error={error}>
        <Select value={text} onChange={(e) => onText(e.target.value)}
          options={(item.allowed_values ?? []).map((v) => ({ value: String(v), label: String(v) }))} />
      </Field>
    );
  }
  if (item.value_type === "json" || item.value_type === "list") {
    return (
      <Field label={label} hint={t("jsonHint")} error={error}>
        <Textarea rows={7} value={text} onChange={(e) => onText(e.target.value)}
          style={{ fontFamily: mono, fontSize: TYPE.caption }} />
      </Field>
    );
  }
  return (
    <Field label={label} hint={boundsText(item, words) || undefined} error={error}>
      <Input inputMode="decimal" value={text} onChange={(e) => onText(e.target.value)}
        data-testid="settings-propose-value" />
    </Field>
  );
}

/** What the form warns about before sending: an open proposal of the scope (sending is refused), a scheduled change
 *  of the scope (approving cancels it). */
function ScopeNotes({ item, tenant, effectiveFrom }: { item: SettingItem; tenant: string | null; effectiveFrom: string }) {
  const t = useT(SETTINGS);
  const pending = openProposal(item, tenant);
  const scheduled = scheduledOf(item, tenant).length > 0;
  const later = !!effectiveFrom && !effectiveInPast(effectiveFrom);
  return (
    <>
      {pending && <div role="alert" style={{ ...small, color: K.danger }} data-testid="settings-propose-pending">
        {t("pendingScope")}</div>}
      {scheduled && <div style={{ ...small, color: K.body }} data-testid="settings-propose-scheduled">
        {later ? t("scheduledWarnLater") : t("scheduledWarnNow")}</div>}
    </>
  );
}

function ApplyChoice({ item, twoPerson, loosening, apply, onApply }: {
  item: SettingItem; twoPerson: boolean; loosening: boolean; apply: boolean; onApply: (apply: boolean) => void;
}) {
  const t = useT(SETTINGS);
  // AA-1410: a raise of a money limit always goes to a second administrator (the API refuses a self-approval)
  if (loosening) return <div style={small} data-testid="settings-propose-second-person">{t("applySecondPerson")}</div>;
  if (!canApplyAtOnce(item, twoPerson)) return <div style={small}>{t("applyTwoPerson")}</div>;
  return (
    <div style={{ display: "grid", gap: SPACE.xs }}>
      <Checkbox checked={apply} onChange={(e) => onApply(e.target.checked)}
        label={item.approval === "maker_checker" ? t("applySelf") : t("applyNow")} />
      {!apply && <div style={small} data-testid="settings-propose-other">{t("applyOther")}</div>}
    </div>
  );
}

/** The change form's state and what follows from it: the problem, the scope's target, whether it can be sent. */
function useProposeForm(item: SettingItem, twoPerson: boolean, canWrite: boolean) {
  const rule = useReasonRule("high_impact", 2000);
  // AA-963 / AA-970 (S282): an agency feature switch off by default opens on One agency (lib initialScope).
  const [scope, setScope] = useState<ScopeChoice>(() => initialScope(item));
  const [draft, setDraft] = useState<ProposalDraft>({
    text: draftText(item, item.value), reason: "", evidence: "", effectiveFrom: "",
    apply: approvesByDefault(item, twoPerson),
  });
  const [busy, setBusy] = useState(false);
  const problems = draftProblems(item, draft, rule);
  const tenant = scopeTenant(scope);
  const target = scopeTarget(item, tenant);
  const blocked = Object.keys(problems).length > 0 || busy || !canWrite || !scopeReady(scope) || !!openProposal(item, tenant);
  const { text, reason, evidence, effectiveFrom } = draft;
  const unsaved = draftChanged({ text, reason, evidence, effectiveFrom },
    { text: draftText(item, target.value), reason: "", evidence: "", effectiveFrom: "" });
  const touched = !!draft.reason || !!draft.effectiveFrom || draft.text !== draftText(item, target.value);
  // AA-1410: a raise of a key whose raise needs a second person is sent as a proposal, never approved here
  const loosening = loosens(item, target.value, parseDraft(item, draft.text).value);
  const sent = loosening ? { ...draft, apply: false } : draft;
  const set = (patch: Partial<ProposalDraft>) => setDraft((d) => ({ ...d, ...patch }));
  // AA-1096 (S280): the form starts from the value in force at the picked scope.
  const pickScope = (c: ScopeChoice) => {
    setScope(c);
    set({ text: draftText(item, scopeTarget(item, scopeTenant(c)).value) });
  };
  return { rule, draft: sent, set, scope, pickScope, busy, setBusy, problems: touched ? problems : {}, tenant, target, blocked, loosening,
    unsaved };
}

export function ProposeModal({ item, twoPerson, canWrite, valueOf, onClose, onDone }: {
  item: SettingItem; twoPerson: boolean; canWrite: boolean; valueOf: ValueOf; onClose: () => void; onDone: () => void;
}) {
  const t = useT(SETTINGS);
  const toast = useToast();
  const { problem: problemText } = useSettingWords();
  const { rule, draft, set, scope, pickScope, busy, setBusy, problems, tenant, target, blocked, loosening, unsaved } =
    useProposeForm(item, twoPerson, canWrite);
  const [error, setError] = useState<string | null>(null);
  const submit = async () => {
    if (blocked) return;
    setBusy(true);
    setError(null);
    const out = await post(proposalPath(item.key), proposalBody(item, target, draft, tenant),
      { network: t("network"), failed: (s) => t("failed", s), readOnly: t("readOnly") });
    setBusy(false);
    if (!out.ok) {
      setError(out.message);
      return;
    }
    toast.success(draft.apply ? t("applied", item.label) : t("proposed", item.label), 6000);
    onDone();
  };
  const { ifClean, unsavedDialog } = useUnsavedClose(unsaved, { saving: busy });
  const close = () => ifClean(onClose);
  return (
    <Modal open onClose={close} title={t("proposeTitle", item.label)} width={560} pinFooter testId="settings-propose"
      footer={<>
        <Button variant="secondary" onClick={close}>{t("cancel")}</Button>
        <Button variant="primary" disabled={blocked} onClick={() => void submit()} testId="settings-propose-submit">
          {busy ? t("saving") : draft.apply ? t("proposeApply") : t("propose")}
        </Button>
      </>}>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.md }}>
        <div style={{ border: `1px solid ${K.line}`, borderRadius: 8, padding: SPACE.sm, background: K.bg }}>
          <GuideDetails item={item} testId="settings-propose-guide" valueOf={valueOf} />
        </div>
        <ScopeFields item={item} value={scope} onChange={pickScope} />
        <ScopeCurrent item={item} scope={scope} />
        <ScopeNotes item={item} tenant={tenant} effectiveFrom={draft.effectiveFrom} />
        <ValueInput item={item} text={draft.text} error={problemText(problems.value)} onText={(text) => set({ text })} />
        <DraftNow item={item} text={draft.text} valueOf={valueOf} />
        <Field label={t("reason")} required hint={t("reasonHint", rule.range)} error={problemText(problems.reason)}>
          <Textarea rows={3} value={draft.reason} onChange={(e) => set({ reason: e.target.value })}
            data-testid="settings-propose-reason" />
        </Field>
        <Field label={t("evidence")} required={item.evidence_required}
          hint={item.evidence_required ? t("evidenceHint") : t("evidenceOptional")} error={problemText(problems.evidence)}>
          <Input value={draft.evidence} onChange={(e) => set({ evidence: e.target.value })} />
        </Field>
        <Field label={t("effectiveFrom")} hint={t("effectiveHint")} error={problemText(problems.effectiveFrom)}>
          <Input type="datetime-local" min={localMinute()} value={draft.effectiveFrom}
            onChange={(e) => set({ effectiveFrom: e.target.value })} data-testid="settings-propose-effective" />
        </Field>
        <ApplyChoice item={item} twoPerson={twoPerson} loosening={loosening} apply={draft.apply}
          onApply={(apply) => set({ apply })} />
        {error && <div role="alert" style={{ ...small, color: K.danger }}>{error}</div>}
      </div>
      {unsavedDialog}
    </Modal>
  );
}
