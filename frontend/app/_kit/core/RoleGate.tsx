// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/RoleGate.tsx
// AA-1240 (S300 UI audit P2-07, CRM batch 7 X-2) — the one "only <role> can …" state of every app. Before it the CRM
// said "owner only" five ways (a muted line, a body line, a centred empty state, a replaced subtitle, a note in a
// panel) and the Content studio said it not at all: a viewer saw every write button and got a refusal code back.
//
//   <RoleGate allowed={isOwner} role="the agency owner" holder={ownerName}>…the settings form…</RoleGate>
//   <RoleGate allowed={isOwner} need="see" role="the agency owner" action={{ href: "/settings" }}>…</RoleGate>
//
// need="change" (default): a page the person may read but not change. One lock note on top ("Only the agency owner
//   can change this. You can read it.", who holds the role, one action), then the content with every field disabled
//   and its values still visible (a native <fieldset disabled>), and the write controls wrapped in <WriteOnly> hidden
//   (ReadOnlyProvider). `fields="live"` keeps the fields usable (a page whose filters must still work) and only hides
//   the WriteOnly controls.
// need="see": the content is not for this person. One locked panel in its place (icon, the sentence, who holds the
//   role, one action: "Ask the owner" or a link to the readable view).
// allowed null / undefined: the role is not known yet. need="change" renders the content read-only with no note (no
//   write button flashes before the answer); need="see" renders nothing (the page shows its own loading state).
// need="change" keeps one element tree in every state (the wrapper, the provider, a fieldset that is only disabled when
//   locked), so the content is not remounted when the role answer arrives (effects do not run twice, typed text stays).
//
// SECURITY: RoleGate is a display rule only, never an access decision. It hides and disables controls so a person is
// not invited to do what the server will refuse; the API stays the authority and must refuse every write (and every
// read) the role does not allow, whatever the page renders. Never use RoleGate to keep data out of the browser:
// content the person may not see must not be fetched for them at all.

import type { CSSProperties, ReactNode } from "react";
import { Lock } from "lucide-react";
import { LinkButton } from "./Buttons";
import { KitLink } from "./KitLink";
import { ReadOnlyProvider, useReadOnly } from "./ReadOnly";
import type { Translator } from "./i18n";
import { ROLE_GATE_MESSAGES } from "./roleGate.messages";
import { K, RADIUS, SPACE, TEXT, TYPE, sans } from "./tokens";
import { useT } from "./useI18n";

export type RoleGateNeed = "see" | "change";

/** The one way forward the note offers: a link (`href`, e.g. a mailto or the readable view) or a button (`onClick`, e.g.
 *  open a request form). `label` defaults to "Ask <holder>" or "Ask the owner". */
export type RoleGateAction = { label?: string; href?: string; onClick?: () => void };

export type RoleGateProps = {
  /** True when the signed-in person's role may do this; null / undefined while the role is not known yet. */
  allowed: boolean | null | undefined;
  /** "change" (default): readable, not changeable; "see": not readable. */
  need?: RoleGateNeed;
  /** Who may do it, in the reader's words and language: "the agency owner", "an owner or editor". */
  role: string;
  /** The person who holds that role today, when the app knows ("Lan Pham"); named in the note. */
  holder?: string | null;
  /** One way forward (see RoleGateAction); none when null. */
  action?: RoleGateAction | null;
  /** need="change": "disabled" (default) disables every field; "live" keeps them usable and only hides WriteOnly. */
  fields?: "disabled" | "live";
  children?: ReactNode;
  testId?: string;
};

// A fieldset that draws nothing: only its `disabled` matters.
const FIELDSET: CSSProperties = { border: 0, margin: 0, padding: 0, minWidth: 0 };

export function RoleGate({
  allowed, need = "change", role, holder, action, fields = "disabled", children, testId = "role-gate",
}: RoleGateProps) {
  const state = gateState(allowed);
  if (need === "see") {
    if (state === "open") return <>{children}</>;
    return state === "locked" ? <RoleLockNote need="see" role={role} holder={holder} action={action} testId={testId} /> : null;
  }
  // need="change": ONE element tree for every state (pending, locked, open) and both `fields` values. Only props
  // change (the note slot, readOnly, disabled), so when the role answer arrives React keeps the children mounted:
  // no second run of their effects, no reset of a typed value.
  const locked = state !== "open";
  return (
    <div data-testid={testId} data-role-gate={state} style={{ minWidth: 0 }}>
      {state === "locked" && <RoleLockNote need="change" role={role} holder={holder} action={action} testId={`${testId}-note`} />}
      <GateReadOnly locked={locked}>
        <fieldset disabled={locked && fields === "disabled"} style={FIELDSET}>
          {children}
        </fieldset>
      </GateReadOnly>
    </div>
  );
}

/** open: the role may do it; locked: it may not; pending: not known yet. */
function gateState(allowed: boolean | null | undefined): "open" | "locked" | "pending" {
  if (allowed === true) return "open";
  return allowed === false ? "locked" : "pending";
}

/** Read-only inside a locked gate; an open gate keeps the app's own hint (a read-only session stays read-only). */
function GateReadOnly({ locked, children }: { locked: boolean; children: ReactNode }) {
  const outer = useReadOnly();
  return <ReadOnlyProvider readOnly={outer || locked}>{children}</ReadOnlyProvider>;
}

/** The lock note on its own: a band above readable content (need="change") or a centred panel in place of hidden
 *  content (need="see"). RoleGate renders it; a page that draws its own read-only view renders it directly. */
export function RoleLockNote({
  need = "change", role, holder, action, testId = "role-lock-note",
}: {
  need?: RoleGateNeed;
  role: string;
  holder?: string | null;
  action?: RoleGateAction | null;
  testId?: string;
}) {
  const t = useT(ROLE_GATE_MESSAGES);
  const name = holder?.trim() || "";
  const parts = {
    testId,
    sentence: t(need === "see" ? "onlySee" : "onlyChange", role),
    who: name ? t("holder", name) : "",
    action: action ? <RoleGateActionLink action={action} label={actionLabel(t, action, name)} /> : null,
  };
  return need === "see" ? <LockedPanel {...parts} /> : <LockedBand {...parts} />;
}

type NoteParts = { testId: string; sentence: string; who: string; action: ReactNode };

function actionLabel(t: Translator<typeof ROLE_GATE_MESSAGES.en>, action: RoleGateAction, name: string): string {
  if (action.label) return action.label;
  return name ? t("askHolder", name) : t("askOwner");
}

/** need="see": a centred panel in place of the content. */
function LockedPanel({ testId, sentence, who, action }: NoteParts) {
  return (
    <div
      data-testid={testId}
      data-role-gate="hidden"
      role="note"
      style={{
        display: "flex", flexDirection: "column", alignItems: "center", textAlign: "center", gap: SPACE.sm,
        padding: `${SPACE["3xl"]} ${SPACE.xl}`, fontFamily: sans, color: K.muted,
      }}
    >
      <Lock size={28} aria-hidden="true" style={{ color: K.muted2 }} />
      <p style={{ margin: 0, ...TEXT.h3, fontWeight: 600, color: K.ink }}>{sentence}</p>
      {who && <p style={{ margin: 0, ...TEXT.small, maxWidth: 420 }}>{who}</p>}
      {action && <div style={{ marginTop: SPACE.xs }}>{action}</div>}
    </div>
  );
}

/** need="change": one band above the readable content. */
function LockedBand({ testId, sentence, who, action }: NoteParts) {
  const t = useT(ROLE_GATE_MESSAGES);
  return (
    <div
      data-testid={testId}
      role="note"
      style={{
        display: "flex", alignItems: "center", flexWrap: "wrap", gap: `${SPACE.xs} ${SPACE.sm}`,
        marginBottom: SPACE.md, padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: RADIUS.md,
        border: `1px solid ${K.line}`, background: K.panel, fontFamily: sans, fontSize: TYPE.small, color: K.body,
      }}
    >
      <Lock size={15} aria-hidden="true" style={{ color: K.muted, flex: "none" }} />
      <span style={{ minWidth: 0 }}>
        <strong style={{ fontWeight: 600, color: K.ink }}>{sentence}</strong> {t("youCanRead")}
        {who ? ` ${who}` : ""}
      </span>
      {action && <span style={{ marginLeft: "auto" }}>{action}</span>}
    </div>
  );
}

function RoleGateActionLink({ action, label }: { action: RoleGateAction; label: string }) {
  if (action.href) {
    return (
      <KitLink
        href={action.href}
        data-testid="role-gate-action"
        style={{ color: K.accentDeep, fontWeight: 600, fontSize: TYPE.small, textDecoration: "underline" }}
      >
        {label}
      </KitLink>
    );
  }
  return (
    <LinkButton testId="role-gate-action" onClick={action.onClick}>
      {label}
    </LinkButton>
  );
}
