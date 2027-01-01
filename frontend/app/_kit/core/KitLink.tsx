// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitLink.tsx
// AA-1234 — the link a kit component renders when it opens another page (a NeedsYouNow row, a KpiTile with `href`).
// The core imports no router, so by default it is a plain <a href>. An app sets its router link once for every kit
// link with <KitLinkProvider component={NextLink}> (client navigation, prefetch), and a single component can still
// take its own with `linkAs`. Either way it stays a real link: open in a new tab and the status bar keep working.

//
// `look` gives the link one of the kit's three text looks; without it the link has no style of its own (a tab, a row):
//   inline    a link in text or a fact value: the accent colour, underlined
//   back      the way back to a list: a left arrow, quiet ("Back to Suppliers", the PageHeader `back`)
//   external  the inline look with an arrow; opens in a new tab and says so to a screen reader. Always a plain <a>.

import {
  createContext, createElement, useContext, type ComponentType, type CSSProperties, type MouseEvent, type ReactNode,
} from "react";
import { ArrowLeft, ExternalLink } from "lucide-react";
import { RECORD_MESSAGES } from "./record.messages";
import { K, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

export type KitLinkProps = {
  href: string;
  children?: ReactNode;
  className?: string;
  style?: CSSProperties;
  title?: string;
  "aria-label"?: string;
  "aria-describedby"?: string;
  /** The current page or step of a set of links (Tabs variant="links"). */
  "aria-current"?: "page" | "step" | "true";
  /** A link in a menu (the account menu). */
  role?: "menuitem";
  "data-testid"?: string;
  /** Runs beside the navigation, never instead of it (closing a phone drawer). */
  onClick?: (e: MouseEvent<HTMLAnchorElement>) => void;
  [data: `data-${string}`]: string | undefined;
};

export type KitLinkComponent = ComponentType<KitLinkProps>;

function PlainLink({ href, children, ...rest }: KitLinkProps) {
  return <a href={href} {...rest}>{children}</a>;
}

const KitLinkContext = createContext<KitLinkComponent>(PlainLink);

/** Sets the link every kit component inside renders (e.g. next/link's Link). */
export function KitLinkProvider({ component, children }: { component: KitLinkComponent; children: ReactNode }) {
  return <KitLinkContext.Provider value={component}>{children}</KitLinkContext.Provider>;
}

/** The link component to render: the component's own `linkAs`, else the provider's, else a plain <a>. */
export function useKitLink(override?: KitLinkComponent): KitLinkComponent {
  const fromContext = useContext(KitLinkContext);
  return override ?? fromContext;
}

export type KitLinkLook = "inline" | "back" | "external";

const INLINE_LOOK: CSSProperties = {
  color: K.accentDeep, textDecoration: "underline", textUnderlineOffset: 2, overflowWrap: "anywhere",
};
const LOOK: Record<KitLinkLook, CSSProperties> = {
  inline: INLINE_LOOK,
  external: INLINE_LOOK,
  back: { display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.caption, color: K.muted, textDecoration: "none" },
};

/** An external link: a new tab without access to this window, an arrow, and the words a screen reader needs. */
function OutsideLink({ children, "aria-label": name, ...props }: KitLinkProps) {
  const t = useT(RECORD_MESSAGES);
  const note = t("newTab");
  return (
    <a {...props} target="_blank" rel="noopener noreferrer" aria-label={name ? `${name} ${note}` : undefined}>
      {children}
      <ExternalLink size={12} role="img" aria-label={note} aria-hidden={name ? true : undefined}
        style={{ display: "inline", marginLeft: SPACE.xs, verticalAlign: "baseline" }} />
    </a>
  );
}

/** A kit link: renders `linkAs`, else the provider's component, else a plain <a>. Kit components render this (never
 *  a component taken from a hook during render). `look` styles it (see the top of the file); `style` still wins. */
export function KitLink({ linkAs, look, ...props }: KitLinkProps & { linkAs?: KitLinkComponent; look?: KitLinkLook }) {
  const component = useKitLink(linkAs);
  if (!look) return createElement(component, props);
  const styled = { ...props, style: { ...LOOK[look], ...props.style } };
  if (look === "external") return <OutsideLink {...styled} />;
  if (look === "back") styled.children = <><ArrowLeft size={13} aria-hidden="true" />{props.children}</>;
  return createElement(component, styled);
}
