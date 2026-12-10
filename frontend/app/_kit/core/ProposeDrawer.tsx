// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/ProposeDrawer.tsx
// AA-1241 (S300 UI audit P2-08, Booking batch B5 P1, decision D4) — the one way to propose a change that a second
// person approves (maker-checker). Before it Booking pricing said "a second person approves this" five ways: "Save as
// pending", "Save" + a "Submit for approval now" checkbox, "Propose", "Create" and "Ask to change".
//
//   <ProposeDrawer open={open} onClose={close} title="Propose a pricing rule" objectLabel="Channel" object="B2B"
//     change={{ before: inForce, after: draft, fieldLabels }} reason={{ required: true }}
//     onSubmit={({ reason, approver }) => create.mutate({ ...draft, note: reason })} busy={create.isPending}
//     error={errorText} dirty={dirty}>
//     …the fields of the change…
//   </ProposeDrawer>
//
// What it draws, top to bottom: the title ("Propose …"), the object band (what the change is on), the fields
// (children), the preview of the change ("What changes": a kit ChangeDiff of `change`, or the page's own `preview`
// node), the reason field, who approves (a select of `approvers` when the app names them, else the "who can approve"
// line), the error, and a fixed footer "Cancel / Submit for approval" ("Save as draft" too when the API keeps drafts:
// `onSaveDraft`). Closing with typed changes (`dirty` or a typed
// reason) asks first with the kit confirm, never `window.confirm`.
//
// Built on the safe-write layer (AA-1240): `gate` wraps the body in a RoleGate (need="change": readable, not
// changeable), and the submit button is a write control, so it is gone while the gate is locked or pending and in a
// read-only session (WriteOnly). Like RoleGate this is a display rule only: the API stays the authority and refuses a
// proposal from a role that may not make one, and an approval by the person who proposed it.
//
// The kit holds no list of roles or people: `approvers`, `whoCanApprove` and the gate's `role` come from the app.

import { useId, useRef, useState, type ReactNode } from "react";
import { UsersRound } from "lucide-react";
import { Button } from "./Buttons";
import { ChangeDiff, type ChangeDiffProps } from "./ChangeDiff";
import { Drawer } from "./Drawer";
import { Field, Select, Textarea, type SelectOption } from "./FormControls";
import { useConfirm } from "./Modal";
import { useReadOnly } from "./ReadOnly";
import { RoleGate, type RoleGateAction } from "./RoleGate";
import { PROPOSE_MESSAGES } from "./propose.messages";
import { K, RADIUS, SPACE, TYPE, sans } from "./tokens";
import { useT } from "./useI18n";

/** One person (or group) who may approve, when the app lets the maker name one. */
export type ProposeApprover = { value: string; label: string; disabled?: boolean };

/** The reason field. Shown by default (optional); `false` hides it (the page has its own note field). */
export type ProposeReason = {
  label?: string;
  required?: boolean;
  placeholder?: string;
  /** Default 500. */
  maxLength?: number;
  /** The text the field starts with each time the drawer opens. */
  initial?: string;
};

/** What the maker submitted with the fields: the trimmed reason ("" when none) and the named approver (null = anyone). */
export type ProposeAnswer = { reason: string; approver: string | null };

/** The RoleGate of the drawer body (AA-1240): who may propose. A display rule only (see the file header). */
export type ProposeGate = { allowed: boolean | null | undefined; role: string; holder?: string | null; action?: RoleGateAction | null };

export type ProposeDrawerProps = {
  open: boolean;
  onClose: () => void;
  /** "Propose a pricing rule", "Propose a new discount": what is proposed. */
  title: string;
  /** The object the change is on ("B2B", "Lantern Travel"), shown in its own band under the title. */
  object?: ReactNode;
  /** The kind of object, a label before it ("Channel", "Agency"). */
  objectLabel?: string;
  /** One sentence under the band (what the change does). */
  intro?: ReactNode;
  /** The fields of the change. */
  children?: ReactNode;
  /** The preview as a before / after table (the kit ChangeDiff). */
  change?: ChangeDiffProps;
  /** The page's own preview (a price example, a calendar strip); drawn under "What changes" after `change`. */
  preview?: ReactNode;
  reason?: ProposeReason | false;
  /** The people the maker may pick; without it the drawer shows `whoCanApprove`. */
  approvers?: ProposeApprover[];
  /** With `approvers`: the maker must pick one (else "Anyone who may approve" is offered). */
  approverRequired?: boolean;
  /** Who can approve, in the app's words ("Another pricing manager or the business owner"); a kit default otherwise. */
  whoCanApprove?: ReactNode;
  onSubmit: (answer: ProposeAnswer) => void;
  /** When the API keeps drafts: a "Save as draft" button beside Submit (same answer; nothing goes to an approver). */
  onSaveDraft?: (answer: ProposeAnswer) => void;
  /** Default "Save as draft". */
  draftLabel?: string;
  /** Default "Submit for approval". */
  submitLabel?: string;
  busy?: boolean;
  /** The API's answer, under the form (role="alert"). */
  error?: ReactNode;
  /** True when the fields hold unsent changes: closing asks first. A typed reason counts too. */
  dirty?: boolean;
  gate?: ProposeGate;
  width?: number;
  testId?: string;
  initialFocusRef?: React.RefObject<HTMLElement | null>;
};

/** True when the submit button is shown: the gate (when any) is open and the session may write. Pure. */
export function proposeWritable(gate: ProposeGate | undefined, readOnly: boolean): boolean {
  if (readOnly) return false;
  return gate ? gate.allowed === true : true;
}

/** Submit is off while busy, while a required reason is empty and while a required approver is not picked. Pure. */
export function proposeBlocked(opts: {
  busy: boolean; reason: ProposeReason | false | undefined; text: string; approverRequired: boolean; approver: string;
}): boolean {
  if (opts.busy) return true;
  if (opts.reason && opts.reason.required && !opts.text.trim()) return true;
  return opts.approverRequired && !opts.approver;
}

/** The approver options: the app's list, with "Anyone who may approve" first unless one is required. Pure. */
export function approverOptions(approvers: ProposeApprover[], required: boolean, anyLabel: string): SelectOption[] {
  const list = approvers.map((a) => ({ value: a.value, label: a.label, disabled: a.disabled }));
  return required ? list : [{ value: "", label: anyLabel }, ...list];
}

/** The reason field's settings: on (optional) unless the page passes `reason={false}`. Pure. */
export function reasonOf(reason: ProposeReason | false | undefined): ProposeReason | null {
  return reason === false ? null : (reason ?? {});
}

/** True when the maker typed a reason beyond its starting text (closing would lose it). Pure. */
function reasonTyped(why: ProposeReason | null, text: string): boolean {
  return !!why && text.trim() !== (why.initial ?? "").trim();
}

/** The picked approver, or null for "anyone" (and when the app offers no list). Pure. */
function pickedApprover(approvers: ProposeApprover[] | undefined, picked: string): string | null {
  return approvers && picked ? picked : null;
}

/** The drawer's state: the reason and approver typed since it opened, whether Submit shows and is on, and the close
 *  that asks first when something typed would be lost (one question at a time: Escape while it is open). */
function useProposeState(p: ProposeDrawerProps) {
  const t = useT(PROPOSE_MESSAGES);
  const why = reasonOf(p.reason);
  const writable = proposeWritable(p.gate, useReadOnly());
  const { confirm, confirmDialog } = useConfirm();
  const [text, setText] = useOpenState(p.open, why?.initial ?? "");
  const [approver, setApprover] = useOpenState(p.open, "");
  const asking = useRef(false);
  const busy = !!p.busy;
  const blocked = proposeBlocked({ busy, reason: why ?? false, text, approverRequired: !!p.approverRequired && !!p.approvers, approver });
  const answer = (): ProposeAnswer => ({ reason: text.trim(), approver: pickedApprover(p.approvers, approver) });
  const submit = () => {
    if (writable && !blocked) p.onSubmit(answer());
  };
  const lose = (!!p.dirty || reasonTyped(why, text)) && writable;
  const close = async () => {
    if (busy || asking.current) return;
    if (lose) {
      asking.current = true;
      const ok = await confirm({
        title: t("discardTitle"), consequence: t("discardBody"), confirmLabel: t("discard"),
        cancelLabel: t("keepEditing"), destructive: true, testId: `${p.testId ?? "propose-drawer"}-discard`,
      });
      asking.current = false;
      if (!ok) return;
    }
    p.onClose();
  };
  return { why, writable, blocked, busy, text, setText, approver, setApprover, answer, submit, close, confirmDialog };
}

type ProposeState = ReturnType<typeof useProposeState>;

export function ProposeDrawer(props: ProposeDrawerProps) {
  const s = useProposeState(props);
  const testId = props.testId ?? "propose-drawer";
  const close = () => void s.close();
  return (
    <>
      <Drawer open={props.open} onClose={close} title={props.title} width={props.width ?? 520} testId={testId}
        initialFocusRef={props.initialFocusRef}
        footer={<ProposeFooter p={props} s={s} testId={testId} onCancel={close} />}>
        <ProposeContent p={props} s={s} testId={testId} />
      </Drawer>
      {s.confirmDialog}
    </>
  );
}

/** The fixed footer: Cancel, then the write controls (Save as draft when the API keeps drafts, Submit for approval). */
function ProposeFooter({ p, s, testId, onCancel }: { p: ProposeDrawerProps; s: ProposeState; testId: string; onCancel: () => void }) {
  const t = useT(PROPOSE_MESSAGES);
  const onDraft = s.writable ? p.onSaveDraft : undefined;
  return (
    <>
      <Button variant="ghost" onClick={onCancel} disabled={s.busy}>{t("cancel")}</Button>
      {onDraft && (
        <Button variant="secondary" onClick={() => onDraft(s.answer())} disabled={s.busy} testId={`${testId}-draft`}>
          {p.draftLabel ?? t("saveDraft")}
        </Button>
      )}
      {s.writable && (
        <Button variant="primary" onClick={s.submit} disabled={s.blocked} testId={`${testId}-submit`}>
          {s.busy ? t("submitting") : (p.submitLabel ?? t("submit"))}
        </Button>
      )}
    </>
  );
}

/** The body: the object band, the intro, then the form (inside the RoleGate when the page gives one). */
function ProposeContent({ p, s, testId }: { p: ProposeDrawerProps; s: ProposeState; testId: string }) {
  const form = <ProposeForm p={p} s={s} />;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md, minWidth: 0 }}>
      {p.object != null && <ObjectBand label={p.objectLabel}>{p.object}</ObjectBand>}
      {p.intro != null && <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{p.intro}</p>}
      {p.gate ? (
        <RoleGate allowed={p.gate.allowed} role={p.gate.role} holder={p.gate.holder} action={p.gate.action} testId={`${testId}-gate`}>
          {form}
        </RoleGate>
      ) : form}
    </div>
  );
}

/** The form: the fields, "What changes", the reason, who approves, the API error. */
function ProposeForm({ p, s }: { p: ProposeDrawerProps; s: ProposeState }) {
  const t = useT(PROPOSE_MESSAGES);
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        s.submit();
      }}
      style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, fontFamily: sans, minWidth: 0 }}
    >
      {p.children}
      {(p.change || p.preview) && <ProposePreview change={p.change} preview={p.preview} label={t("preview")} />}
      {s.why && <ReasonField why={s.why} text={s.text} onText={s.setText} />}
      <ApproverField p={p} value={s.approver} onPick={s.setApprover} />
      <ErrorNote error={p.error} />
      {/* Enter in a one-line field submits; the footer button calls submit itself (it sits outside the form). */}
      <button type="submit" hidden aria-hidden="true" tabIndex={-1} />
    </form>
  );
}

function ReasonField({ why, text, onText }: { why: ProposeReason; text: string; onText: (v: string) => void }) {
  const t = useT(PROPOSE_MESSAGES);
  return (
    <Field label={why.label ?? t("reason")} required={why.required}>
      <Textarea value={text} onChange={(e) => onText(e.target.value)} rows={2} maxLength={why.maxLength ?? 500}
        placeholder={why.placeholder ?? t("reasonPlaceholder")} data-kit-propose="reason" />
    </Field>
  );
}

/** Who approves: a select of the app's `approvers`, else the "who can approve" line. */
function ApproverField({ p, value, onPick }: { p: ProposeDrawerProps; value: string; onPick: (v: string) => void }) {
  const t = useT(PROPOSE_MESSAGES);
  if (!p.approvers) return <WhoCanApprove>{p.whoCanApprove ?? t("whoCanApprove")}</WhoCanApprove>;
  const required = !!p.approverRequired;
  return (
    <Field label={t("approver")} required={required}>
      <Select value={value} onChange={(e) => onPick(e.target.value)} data-kit-propose="approver"
        options={approverOptions(p.approvers, required, t("anyApprover"))}
        placeholder={required ? t("approver") : undefined} />
    </Field>
  );
}

/** The API's answer under the form; nothing when there is none. */
function ErrorNote({ error }: { error: ReactNode }) {
  if (error == null || error === false || error === "") return null;
  return (
    <div role="alert" data-kit-propose="error" style={{
      padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: RADIUS.md, border: `1px solid ${K.line}`,
      borderLeft: `4px solid ${K.danger}`, background: K.dangerSoft, color: K.danger, fontSize: TYPE.small,
      overflowWrap: "anywhere",
    }}>{error}</div>
  );
}

/** A value that starts from `initial` each time the drawer opens (state adjusted during render, no effect). */
function useOpenState(open: boolean, initial: string): [string, (v: string) => void] {
  const [value, setValue] = useState(open ? initial : "");
  const [wasOpen, setWasOpen] = useState(open);
  if (wasOpen !== open) {
    setWasOpen(open);
    if (open) setValue(initial);
  }
  return [value, setValue];
}

/** The object of the change, in a band under the title (the ConfirmModal look). */
function ObjectBand({ label, children }: { label?: string; children: ReactNode }) {
  return (
    <div data-kit-propose="object" style={{
      padding: `${SPACE.xs} ${SPACE.md}`, borderRadius: RADIUS.md, background: K.panel, border: `1px solid ${K.line}`,
      fontSize: TYPE.body, color: K.ink, fontWeight: 600, overflowWrap: "anywhere",
    }}>
      {label && <span style={{ fontWeight: 400, color: K.muted, marginRight: SPACE.xs }}>{label}</span>}
      {children}
    </div>
  );
}

/** "What changes": the ChangeDiff of `change`, then the page's own preview. */
function ProposePreview({ change, preview, label }: { change?: ChangeDiffProps; preview?: ReactNode; label: string }) {
  const id = useId();
  return (
    <section aria-labelledby={id} data-kit-propose="preview" style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
      <div id={id} style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink }}>{label}</div>
      {change && <ChangeDiff {...change} ariaLabel={change.ariaLabel ?? label} />}
      {preview}
    </section>
  );
}

/** The "who can approve" line. */
function WhoCanApprove({ children }: { children: ReactNode }) {
  return (
    <p data-kit-propose="who" style={{
      display: "flex", alignItems: "flex-start", gap: SPACE.sm, margin: 0, fontSize: TYPE.small, color: K.muted,
    }}>
      <UsersRound size={15} aria-hidden="true" style={{ flex: "none", marginTop: SPACE["2xs"], color: K.muted2 }} />
      <span style={{ minWidth: 0 }}>{children}</span>
    </p>
  );
}
