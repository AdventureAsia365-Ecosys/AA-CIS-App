// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/Callout.tsx
// S300 UI audit P2-06 — the one in-page notice of every app ("Coverage failed (502)", "This tour is held by policy",
// "Imports run nightly"). Pages used to hand-build it (a Section with danger colours and a Dismiss link); now:
//
//   <Callout tone="danger" role="alert" onDismiss={() => setError(null)}>{error}</Callout>
//   <Callout tone="warning" title="Held by policy" actions={<Button size="sm">Open the rule</Button>}>…</Callout>
//   <Callout>Imports run every night at 02:00.</Callout>          info, a quiet note
//
// tone: the kit tone vocabulary (Badge TONE: info, success, warning, danger, neutral, accent); the colours follow the
// theme. role: what a screen reader does with it. "note" (default) is read in place; "status" announces a change
// politely (a save result); "alert" interrupts (an error that just happened). Use "alert" only for a notice that appears
// after an action or a failed read, never for one that is on the page from the start.
// `onDismiss` adds a close button (named "Dismiss"); `actions` sit after the text (one or two kit buttons or links).
// Not for a failed card read (LoadError, with Retry) or a whole route (RouteError).

import type { CSSProperties, ReactNode } from "react";
import { CircleAlert, CircleCheck, Info, TriangleAlert, X } from "lucide-react";
import { K, TYPE, RADIUS, negSpace, sans, SPACE } from "./tokens";
import { TONE, type Tone } from "./Badge";
import { IconButton } from "./Buttons";
import { NAV_PATTERN_MESSAGES } from "./navPatterns.messages";
import { useT } from "./useI18n";

export type CalloutTone = Exclude<Tone, "purple">;
export type CalloutRole = "note" | "status" | "alert";

const ICON: Record<CalloutTone, typeof Info> = {
  info: Info,
  neutral: Info,
  accent: Info,
  success: CircleCheck,
  warning: TriangleAlert,
  danger: CircleAlert,
};

export type CalloutProps = {
  children?: ReactNode;
  tone?: CalloutTone;
  role?: CalloutRole;
  /** A short bold first line ("Held by policy"); the children are the sentence under it. */
  title?: ReactNode;
  /** One or two kit buttons or links after the text. */
  actions?: ReactNode;
  /** Adds a close button; the page removes the notice. */
  onDismiss?: () => void;
  testId?: string;
  /** Spacing only (margins, flex basis); never the colours. */
  style?: CSSProperties;
};

export function Callout({ children, tone = "info", role = "note", title, actions, onDismiss, testId = "kit-callout", style }: CalloutProps) {
  const t = useT(NAV_PATTERN_MESSAGES);
  const look = TONE[tone];
  const Icon = ICON[tone];
  return (
    <div
      role={role}
      data-kit-callout={tone}
      data-testid={testId}
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: SPACE.sm,
        padding: `${SPACE.sm} ${SPACE.md}`,
        borderRadius: RADIUS.md,
        border: `1px solid ${look.border}`,
        borderLeft: `4px solid ${look.solid}`,
        background: look.bg,
        color: K.body,
        fontFamily: sans,
        fontSize: TYPE.small,
        lineHeight: 1.5,
        minWidth: 0,
        ...style,
      }}
    >
      <Icon size={16} aria-hidden="true" style={{ color: look.fg, flexShrink: 0, marginTop: SPACE["2xs"] }} />
      <div style={{ flex: "1 1 auto", minWidth: 0, overflowWrap: "anywhere" }}>
        {title != null && <div style={{ fontWeight: 600, color: K.ink }}>{title}</div>}
        {children != null && <div>{children}</div>}
      </div>
      {actions && (
        <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexShrink: 0, flexWrap: "wrap" }}>{actions}</div>
      )}
      {onDismiss && (
        <IconButton label={t("calloutDismiss")} variant="plain" size="sm" onClick={onDismiss} style={{ flexShrink: 0, marginTop: negSpace(1) }}>
          <X size={14} />
        </IconButton>
      )}
    </div>
  );
}
