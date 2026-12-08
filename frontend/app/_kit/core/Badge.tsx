// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/Badge.tsx
// The kit tone vocabulary and the status chip (moved out of primitives.tsx by the S308 visual refresh v2, direction A+;
// primitives.tsx re-exports both, so no import changes).
//
// TONE: one entry per tone, read from the status role tokens of tokens.css ("Visual refresh v2"): the text colour (on
// card and on the soft fill, 4.5:1 and more in both themes, lib/tokensContrast.test.mjs), the soft fill, a 1px chip
// border, a solid colour (a KPI tone edge, a bar) and an icon. `bg` / `fg` keep their names for the pages that read
// TONE[tone].fg as a text colour.
//
// Badge (the status chip): a light fill, a 1px border in the tone and an icon per tone in front of the label, so a
// status never rests on colour alone (WCAG 1.4.1). It replaces the 5 px dot of v1. Neutral and accent chips are
// labels, not statuses: they have no icon. `dot={false}` hides the icon (a role or a count chip); `icon` gives another
// icon or none (`icon={null}`).
// AA-1199 (S300 audit Q11): sentence case by default ("Ready", "Needs review"), as the text is written; `caps` turns on
// the brand upper case with tracking, for public pages only. A plain lower-case machine token as the child
// ("held_volume", "ingested") is shown through enumLabel ("Held volume", "Ingested"), as the upper case used to hide it.
// One line (nowrap), never wider than its container: a text label that does not fit ends in an ellipsis and keeps its
// full text as the tooltip. A page whose long machine tokens should break passes `style={{ whiteSpace: "normal" }}`.
//
// No hooks, no "use client": a server component may render it.

import type { CSSProperties, ReactNode } from "react";
import { CircleAlert, CircleCheck, Clock, Info, Sparkles, type LucideIcon } from "lucide-react";
import { K, LEADING, TYPE, RADIUS, sans, SPACE } from "./tokens";
import { enumLabel } from "./format";

export type Tone =
  | "neutral"
  | "accent"
  | "success"
  | "warning"
  | "danger"
  | "info"
  | "purple";

export type ToneStyle = {
  /** The soft fill. */
  bg: string;
  /** The text colour (on card and on `bg`). */
  fg: string;
  /** The 1px chip border. */
  border: string;
  /** The saturated colour of a tone edge or a bar (not a text colour). */
  solid: string;
  /** The status icon; none for the label tones (neutral, accent). */
  icon: LucideIcon | null;
};

const v = (name: string) => `var(--aa-${name})`;

export const TONE: Record<Tone, ToneStyle> = {
  neutral: { bg: K.neutralBg, fg: K.neutralFg, border: v("neutral-border"), solid: v("neutral-solid"), icon: null },
  accent: { bg: K.accentTint, fg: K.accentDeep, border: K.accentBorder, solid: K.accent, icon: null },
  success: { bg: K.successSoft, fg: K.success, border: v("success-border"), solid: v("success-solid"), icon: CircleCheck },
  warning: { bg: K.amberSoft, fg: K.amber, border: v("warning-border"), solid: v("warning-solid"), icon: Clock },
  danger: { bg: v("danger-soft"), fg: v("danger-text"), border: v("danger-border"), solid: v("danger-solid"), icon: CircleAlert },
  info: { bg: K.infoSoft, fg: K.info, border: v("info-border"), solid: v("info-solid"), icon: Info },
  purple: { bg: K.purpleSoft, fg: K.purple, border: v("discovery-border"), solid: v("discovery-solid"), icon: Sparkles },
};

/** The icon in front of the label: the caller's (`null` = none), else the tone's when `dot` is on. */
function chipIcon(tone: Tone, dot: boolean, icon: ReactNode | null | undefined): ReactNode {
  if (icon !== undefined) return icon;
  const Icon = dot ? TONE[tone].icon : null;
  return Icon ? <Icon size={12} strokeWidth={2.2} aria-hidden="true" style={{ flexShrink: 0 }} data-kit-badge-icon="" /> : null;
}

export function Badge({
  children,
  tone = "neutral",
  dot = true,
  icon,
  caps = false,
  style,
}: {
  children: ReactNode;
  tone?: Tone;
  /** The tone's icon in front of the label (default on; neutral and accent have none). */
  dot?: boolean;
  /** Another icon in front of the label, or `null` for none (wins over `dot`). */
  icon?: ReactNode | null;
  /** Upper case with tracking (public pages); default sentence case. */
  caps?: boolean;
  style?: CSSProperties;
}) {
  const t = TONE[tone];
  const label = typeof children === "string" ? enumLabel(children) : null;
  return (
    <span
      title={label ?? undefined}
      data-kit-badge={tone}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: SPACE.xs,
        whiteSpace: "nowrap", maxWidth: "100%", minWidth: 0, // one line, never wider than its container (AA-1111)
        fontSize: TYPE.caption,
        lineHeight: LEADING.caption,
        fontWeight: 600,
        padding: `${SPACE["2xs"]} ${SPACE.sm}`,
        borderRadius: RADIUS.sm,
        border: `1px solid ${t.border}`,
        ...(caps ? { letterSpacing: "0.04em", textTransform: "uppercase" as const } : {}),
        background: t.bg,
        color: t.fg,
        fontFamily: sans,
        ...style,
      }}
    >
      {chipIcon(tone, dot, icon)}
      {label !== null ? <span style={{ overflow: "hidden", textOverflow: "ellipsis", minWidth: 0 }}>{label}</span> : children}
    </span>
  );
}
