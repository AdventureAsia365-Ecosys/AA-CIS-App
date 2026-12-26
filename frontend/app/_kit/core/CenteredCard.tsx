// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/CenteredCard.tsx
// S300 UI audit P2-11: one card in the middle of its area, for the pages that are a single message or a short form:
// sign-in, an error, an empty first page. A logo or icon, the h1, a sentence, the content, the buttons, a footer line.
//
//   <CenteredCard fullPage logo={<Logo />} title="Sign in" description="Use your work account.">
//     <SignInForm />
//   </CenteredCard>
//
// `fullPage` fills the window (a page outside the app shell); without it the card sits in the page's own frame. The kit
// 404 stays PageNotFound; a list with no rows stays EmptyState. "use client" because it calls titleHooks, which a server
// component cannot call; a server page can still render the card.

import type { ReactNode } from "react";
import { titleHooks } from "./PageHeaderParts";
import { K, RADIUS, sans, serif, SPACE, space, TYPE } from "./tokens";

export type CenteredCardProps = {
  title: string;
  description?: ReactNode;
  /** Above the title: the brand logo of a sign-in page, or an icon (decorative: give an image its own alt). */
  logo?: ReactNode;
  /** The form or the message. */
  children?: ReactNode;
  /** Kit buttons or links under the content. */
  actions?: ReactNode;
  /** A quiet last line: help, legal text. */
  footer?: ReactNode;
  /** start (default) for a form, center for a message. */
  align?: "start" | "center";
  /** Fill the window: a page outside the app shell. */
  fullPage?: boolean;
  /** The card's largest width in px. */
  maxWidth?: number;
  testId?: string;
};

export function CenteredCard({
  title, description, logo, children, actions, footer, align = "start", fullPage = false, maxWidth = 420, testId,
}: CenteredCardProps) {
  return (
    <div
      data-testid={testId}
      style={{
        display: "grid", placeItems: "center", boxSizing: "border-box", minWidth: 0, fontFamily: sans,
        padding: `${SPACE["2xl"]} ${SPACE.lg}`, ...(fullPage ? { minHeight: "100dvh", background: K.bg } : {}),
      }}
    >
      <div
        style={{
          display: "flex", flexDirection: "column", gap: SPACE.lg, width: "100%", maxWidth, minWidth: 0, boxSizing: "border-box",
          padding: SPACE.xl, borderRadius: RADIUS.xl, border: `1px solid ${K.line}`, background: K.card, boxShadow: K.elev1,
          color: K.body, fontSize: TYPE.small, textAlign: align, alignItems: align === "center" ? "center" : "stretch",
        }}
      >
        {logo}
        <div style={{ minWidth: 0 }}>
          <h1 {...titleHooks(title)} style={{ margin: 0, fontFamily: serif, fontSize: TYPE.h2, fontWeight: 600, color: K.ink, overflowWrap: "anywhere" }}>
            {title}
          </h1>
          {description != null && <div style={{ marginTop: space(1), color: K.muted }}>{description}</div>}
        </div>
        {children}
        {actions != null && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, justifyContent: align }}>{actions}</div>
        )}
        {footer != null && (
          <div style={{ borderTop: `1px solid ${K.line2}`, paddingTop: SPACE.md, fontSize: TYPE.caption, color: K.muted }}>{footer}</div>
        )}
      </div>
    </div>
  );
}
