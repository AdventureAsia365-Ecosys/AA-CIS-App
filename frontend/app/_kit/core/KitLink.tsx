// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitLink.tsx
// AA-1234 — the link a kit component renders when it opens another page (a NeedsYouNow row, a KpiTile with `href`).
// The core imports no router, so by default it is a plain <a href>. An app sets its router link once for every kit
// link with <KitLinkProvider component={NextLink}> (client navigation, prefetch), and a single component can still
// take its own with `linkAs`. Either way it stays a real link: open in a new tab and the status bar keep working.

import { createContext, createElement, useContext, type ComponentType, type CSSProperties, type ReactNode } from "react";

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
  "data-testid"?: string;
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

/** A kit link: renders `linkAs`, else the provider's component, else a plain <a>. Kit components render this (never
 *  a component taken from a hook during render). */
export function KitLink({ linkAs, ...props }: KitLinkProps & { linkAs?: KitLinkComponent }) {
  return createElement(useKitLink(linkAs), props);
}
