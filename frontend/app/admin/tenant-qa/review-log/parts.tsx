"use client";
// app/admin/tenant-qa/review-log/parts.tsx — AA-1309: what the review log's sections share.

import { K, SPACE, Section, TYPE, mono, serif } from "../../../_kit";

/** A badge or label holding one long name: it may break anywhere and never outgrows its row (390 px, AA-1127). */
export const tokenBadge: React.CSSProperties = { maxWidth: "100%", overflowWrap: "anywhere", whiteSpace: "normal" };
const tokenText: React.CSSProperties = { minWidth: 0, overflowWrap: "anywhere" };

export function LogSection({ title, intro, testId, children }: {
  title: string; intro: React.ReactNode; testId: string; children: React.ReactNode;
}) {
  return (
    <Section style={{ marginBottom: SPACE.xl }}>
      <div data-testid={testId} style={{ minWidth: 0 }}>
        <h2 style={{ fontFamily: serif, fontSize: TYPE.h3, fontWeight: 500, color: K.ink, margin: `0 0 ${SPACE.xs}` }}>{title}</h2>
        <div style={{ fontSize: TYPE.caption, color: K.muted, maxWidth: 720, marginBottom: SPACE.lg }}>{intro}</div>
        {children}
      </div>
    </Section>
  );
}

export function SubTitle({ children }: { children: React.ReactNode }) {
  return <h3 style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink3, margin: `${SPACE.lg} 0 ${SPACE.sm}` }}>{children}</h3>;
}

export interface Bar { key: string; label: React.ReactNode; title: string; count: number; warning?: boolean }

/** A short bar list: name, bar, number. */
export function Bars({ rows }: { rows: Bar[] }) {
  const max = Math.max(1, ...rows.map((r) => r.count));
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      {rows.map((r) => (
        <div key={r.key} style={{ display: "flex", alignItems: "center", gap: SPACE.sm, fontSize: TYPE.caption }}>
          <div title={r.title} style={{ ...tokenText, width: "45%", maxWidth: 320, flexShrink: 0, color: K.body }}>{r.label}</div>
          <div aria-hidden style={{ flex: 1, background: K.bg, borderRadius: 4, height: 12, overflow: "hidden" }}>
            <div style={{ height: "100%", background: r.warning ? K.amber : K.danger, width: `${Math.max(2, (r.count / max) * 100)}%` }} />
          </div>
          <div style={{ minWidth: 32, textAlign: "right", fontFamily: mono, color: K.muted }}>{r.count}</div>
        </div>
      ))}
    </div>
  );
}
