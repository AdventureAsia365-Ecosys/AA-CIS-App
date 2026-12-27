"use client";
// app/admin/tenant-qa/quality/pieceParts.tsx — AA-1309: the small parts the piece drawer's tabs share.

import { K, SPACE, TYPE, Eyebrow } from "../../../_kit";

/** The gap under a failed-read notice of the drawer. */
export const ERROR_GAP: React.CSSProperties = { marginBottom: SPACE.md };

export function DrawerSection({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div style={{ marginBottom: SPACE.lg }}>
      <Eyebrow as="h3" style={{ marginBottom: SPACE.xs }}>{title}</Eyebrow>
      {children}
    </div>
  );
}

/** A stored text in a scrolling box, reachable by keyboard. */
export function Pre({ text, label }: { text: string; label: string }) {
  return (
    <pre tabIndex={0} role="region" aria-label={label} style={{ whiteSpace: "pre-wrap", wordBreak: "break-word", fontSize: TYPE.caption, lineHeight: 1.55, background: K.bg, border: `1px solid ${K.line}`, borderRadius: 8, padding: `${SPACE.sm} ${SPACE.md}`, margin: 0, color: K.body, maxHeight: 320, overflow: "auto" }}>{text}</pre>
  );
}

export function Muted({ children }: { children: React.ReactNode }) {
  return <div style={{ fontSize: TYPE.caption, color: K.muted }}>{children}</div>;
}

