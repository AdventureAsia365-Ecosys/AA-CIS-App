// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/PageNotFound.tsx
// S300 UI audit P2-06 — the one 404 page of every app: an <h1> that says what happened (the audit found a Booking 404
// with no heading at all), one sentence, and a way back. An app's `app/not-found.tsx`:
//
//   import { PageNotFound } from "@/app/_kit/core/PageNotFound";
//   export default function NotFound() {
//     return <PageNotFound homeHref="/" />;
//   }
//
// `homeHref` is the app's start page (the primary button); `back` an extra link to the list a stale link came from.
// `frame` wraps it in the kit PageFrame, for a not-found that renders inside the app shell (the shell's main="page").
// It also names the browser tab ("Page not found · <app>") through the h1 hooks the kit ShellFrame reads.

import { FileQuestion } from "lucide-react";
import { KitLink } from "./KitLink";
import { NAV_PATTERN_MESSAGES } from "./navPatterns.messages";
import { PageFrame } from "./PageFrame";
import { type PageBack, titleHooks } from "./PageHeaderParts";
import { K, TYPE, RADIUS, sans, serif, SPACE, space } from "./tokens";
import { useT } from "./useI18n";

export type PageNotFoundProps = {
  /** The app's start page (default "/"). */
  homeHref?: string;
  /** The start page button's words (default "Go to the start page"). */
  homeLabel?: string;
  /** A second way back: the list a stale link most likely came from. */
  back?: PageBack;
  /** Replaces the kit sentence (say what was not found: "This tour does not exist or was removed."). */
  message?: string;
  /** Wrap in the kit PageFrame (inside an app shell that leaves the frame to the page). */
  frame?: boolean;
  testId?: string;
};

export function PageNotFound({ homeHref = "/", homeLabel, back, message, frame = false, testId = "kit-page-not-found" }: PageNotFoundProps) {
  const t = useT(NAV_PATTERN_MESSAGES);
  const title = t("notFoundTitle");
  const body = (
    <div
      data-testid={testId}
      data-kit-not-found=""
      style={{
        display: "flex", flexDirection: "column", alignItems: "center", textAlign: "center", gap: SPACE.md,
        maxWidth: 520, margin: "0 auto", padding: `${space(10)} ${SPACE.lg}`, fontFamily: sans, boxSizing: "border-box",
      }}
    >
      <FileQuestion size={36} aria-hidden="true" style={{ color: K.muted2 }} />
      <h1 {...titleHooks(title)} style={{ margin: 0, fontFamily: serif, fontSize: TYPE.h1, fontWeight: 600, color: K.ink }}>
        {title}
      </h1>
      <p style={{ margin: 0, fontSize: TYPE.body, color: K.body, lineHeight: 1.55 }}>{message ?? t("notFoundBody")}</p>
      <div style={{ display: "flex", gap: SPACE.md, flexWrap: "wrap", justifyContent: "center", alignItems: "center", marginTop: SPACE.sm }}>
        <KitLink
          href={homeHref}
          data-testid={`${testId}-home`}
          style={{
            display: "inline-flex", alignItems: "center", padding: `${SPACE.sm} ${space(5)}`, borderRadius: RADIUS.pill,
            border: `1px solid ${K.line}`, background: K.card, color: K.ink, fontSize: TYPE.small, fontWeight: 600,
            textDecoration: "none", boxShadow: K.elev1,
          }}
        >
          {homeLabel ?? t("notFoundHome")}
        </KitLink>
        {back && (
          <KitLink href={back.href} data-testid={`${testId}-back`}
            style={{ fontSize: TYPE.small, color: K.body, textDecoration: "underline", textUnderlineOffset: 2 }}>
            {t("backTo", back.label)}
          </KitLink>
        )}
      </div>
    </div>
  );
  return frame ? <PageFrame>{body}</PageFrame> : body;
}
