// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/PageFrame.tsx
// PageFrame — the one content frame every page renders inside its app shell (S252 as `AdminMain`; renamed in AA-994
// S1a, root ADR 0016 decision 1). `AdminMain`, `AdminPaneHeader` and `AdminPaneBody` stay as aliases, so pages that
// use the old names do not change. In CIS every page under app/admin renders it exactly once (guarded by
// lib/adminFrame.test.mjs); no page hand-writes <main className="aa-admin-main" style={...}>.
//
// variant "page" (default): the standard padding (tokens.ts FRAME_PADDING: 28px, the 36px FRAME_INSET, 56px on
// desktop; the `.aa-admin-main` phone rule in globals.css makes it 16px with room for the BottomNav), its own
// vertical scroll and `minWidth: 0` so wide tables scroll inside their card, never the page.
//
// variant "split": for pages with a fixed/sticky header band over a body (Social Content, Content Trace, Master
// Content, S1 Rewrite, Jev Decisions, A4 Quality). The frame itself has no side padding; the page puts
// PageFrameHeader (the band) and PageFrameBody (the content) inside it, which carry the same 36px desktop inset
// (FRAME_INSET) and the same 16px phone inset, so the header band can run edge to edge with its border while the
// text lines up with every other page. The split frame keeps the 84px phone gap above the BottomNav.
//
// `width` and the header props (AA-994 S4a, upstreamed from AA-Booking `ui/booking/PageFrame.tsx`): a "page" frame
// may centre its content in a column ("wide" 1440px, "narrow" 880px for forms and settings) and draw the kit
// PageHeader on top (`title`, `description`, `actions`, `breadcrumbs`). With either set, the children stack in a
// flex column with a 20px gap, so sections need no margins of their own. Without them (the default, "full") the
// frame renders its children as before, so existing pages do not change.
//
// AA-1131 (S283 UI audit, batch K1): the <main> of both variants is `position: relative`, so it is the containing block
// of anything absolutely positioned inside the page (an `sr-only` file input, a popover): such an element now scrolls
// and clips with the frame instead of making the document taller (Booking service page at 390 px: two scroll bars).
//
// `band` (S308 visual refresh v2, direction A+): a soft header band behind the top of a "page" frame, a gradient from
// the warm --aa-band-top into the page canvas over the first 220px; it scrolls with the page. Opt in (the Today and
// other landing pages), so the existing pages do not all grow a band at once. Text on it keeps 4.5:1
// (lib/tokensContrast.test.mjs: ink, body, muted on --aa-band-top).
//
// `data-kit-frame` marks the frame for the automated visual job (root ADR 0016 decision 9: a page without it fails).
import type { CSSProperties, ReactNode } from "react";
import { PageHeader } from "./primitives";
import { FRAME_INSET, FRAME_PADDING, K, space } from "./tokens";

type FrameProps = { children: ReactNode; style?: CSSProperties; testId?: string; className?: string };

/** "full": no column (the content uses the frame's width); "wide": centred, at most 1440px; "narrow": at most 880px;
 *  a number: at most that many px. */
export type PageFrameWidth = "full" | "wide" | "narrow" | number;

export const FRAME_MAX: Record<"wide" | "narrow", number> = { wide: 1440, narrow: 880 };

type PageHeaderProps = {
  /** Draws the kit PageHeader at the top of the column. */
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  breadcrumbs?: { label: string; href?: string }[];
  /** The browser tab's page name when `title` is not plain text (AA-1199; see PageHeader). */
  documentTitle?: string;
  /** The browser tab's section (default the first breadcrumb). */
  section?: string;
};

/** The header band of a landing page: the warm gradient into the page canvas (scrolls with the content). */
const BAND: CSSProperties = {
  backgroundImage: `linear-gradient(180deg, ${K.bandTop}, transparent 220px)`,
  backgroundRepeat: "no-repeat",
  backgroundAttachment: "local",
};

/** The page frame's band hook and style (the band only when asked for; the caller's style last). */
function bandProps(band: boolean | undefined, style: CSSProperties | undefined) {
  return {
    "data-kit-frame-band": band ? "" : undefined,
    style: {
      flex: 1, minWidth: 0, minHeight: 0, overflowY: "auto", position: "relative", padding: FRAME_PADDING,
      ...(band ? BAND : null), ...style,
    } as CSSProperties,
  };
}

export function PageFrame({
  children, style, testId, className, variant = "page", width = "full", title, description, actions, breadcrumbs,
  documentTitle, section, band,
}: FrameProps & PageHeaderProps & { variant?: "page" | "split"; width?: PageFrameWidth; band?: boolean }) {
  if (variant === "split") {
    return (
      <main className="aa-admin-split" data-testid={testId} data-kit-frame="split"
        style={{ flex: 1, minWidth: 0, minHeight: 0, display: "flex", flexDirection: "column", overflowY: "auto", position: "relative", ...style }}>
        {children}
      </main>
    );
  }
  const column = width !== "full" || title != null;
  const maxWidth = typeof width === "number" ? width : width === "full" ? undefined : FRAME_MAX[width];
  return (
    <main className={`aa-admin-main${className ? ` ${className}` : ""}`} data-testid={testId} data-kit-frame="page"
      {...bandProps(band, style)}>
      {column ? (
        <div data-kit-frame-column="" style={{
          display: "flex", flexDirection: "column", gap: space(5), minWidth: 0, maxWidth, margin: "0 auto", width: "100%",
        }}>
          {title != null && (
            <PageHeader title={title} description={description} actions={actions} breadcrumbs={breadcrumbs}
              documentTitle={documentTitle} section={section} />
          )}
          {children}
        </div>
      ) : children}
    </main>
  );
}

/** The header band of a split page: page background, bottom rule, 28px 36px 16px (phone: 16px sides). Pass
 *  `sticky` when the frame itself scrolls and the band should stay on top. */
export function PageFrameHeader({ children, style, testId, className, sticky }: FrameProps & { sticky?: boolean }) {
  return (
    <div className={`aa-admin-pane aa-admin-pane-head${className ? ` ${className}` : ""}`} data-testid={testId}
      style={{
        flexShrink: 0, minWidth: 0, background: K.bg, borderBottom: `1px solid ${K.line}`,
        padding: `28px ${FRAME_INSET} 16px`,
        ...(sticky ? { position: "sticky" as const, top: 0, zIndex: 5 } : {}),
        ...style,
      }}>
      {children}
    </div>
  );
}

/** The body of a split page: 20px 36px 56px (phone: 16px sides). Pass `scroll` when the body, not the frame, is
 *  the scroll region (the header band then never moves). */
export function PageFrameBody({ children, style, testId, className, scroll }: FrameProps & { scroll?: boolean }) {
  return (
    <div className={`aa-admin-pane aa-admin-pane-body${className ? ` ${className}` : ""}`} data-testid={testId}
      style={{
        minWidth: 0, padding: `20px ${FRAME_INSET} 56px`,
        ...(scroll ? { flex: 1, minHeight: 0, overflowY: "auto" as const } : {}),
        ...style,
      }}>
      {children}
    </div>
  );
}

/** The S252 names, kept so existing pages do not change (CIS admin renders `<AdminMain>`). */
export const AdminMain = PageFrame;
export const AdminPaneHeader = PageFrameHeader;
export const AdminPaneBody = PageFrameBody;
