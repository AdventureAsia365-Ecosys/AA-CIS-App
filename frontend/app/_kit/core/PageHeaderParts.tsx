// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/PageHeaderParts.tsx — parts of the kit PageHeader (primitives.tsx), kept apart for the size budget of
// primitives.tsx (AA-1199): the breadcrumb row and the tab title hooks of the h1 (data-kit-page-title /
// data-kit-page-section, read by the ShellFrame of an app that passes `appName`).
// PageHeader v2 (S300 UI audit P2-06, K-7): the page's name in the app's information architecture (the nav label of the
// route) through PageIaProvider, so the nav, the top bar crumb and the h1 say the same words; and the `back` link of a
// detail page.
import { createContext, useContext, type ReactNode } from "react";
import { KitLink } from "./KitLink";
import { NAV_PATTERN_MESSAGES } from "./navPatterns.messages";
import type { Lang } from "./i18n";
import { K, SPACE, TYPE } from "./tokens";
import { useLang, useT } from "./useI18n";

export type Crumb = { label: string; href?: string };

/** The plain text of a title node (a string or a number), else "". */
export function plainTitle(title: React.ReactNode): string {
  return typeof title === "string" || typeof title === "number" ? String(title).trim() : "";
}

export function HeaderCrumbs({ items }: { items: Crumb[] }) {
  return (
    <div
      style={{
        display: "flex",
        gap: 6,
        fontSize: TYPE.caption,
        color: K.muted2,
        marginBottom: 6,
        // S252 — a long last crumb (a tour title) wraps instead of widening the page.
        flexWrap: "wrap",
        minWidth: 0,
        overflowWrap: "anywhere",
      }}
    >
      {items.map((b, i) => (
        <span key={i} style={{ display: "inline-flex", gap: 6, minWidth: 0 }}>
          {b.href ? (
            <a href={b.href} style={{ color: K.muted, textDecoration: "none" }}>
              {b.label}
            </a>
          ) : (
            <span>{b.label}</span>
          )}
          {i < items.length - 1 && <span>/</span>}
        </span>
      ))}
    </div>
  );
}

/** The tab title hooks of the h1: the page name, and the section unless it repeats the page. */
export function titleHooks(title: React.ReactNode, documentTitle?: string, section?: string, breadcrumbs?: Crumb[]) {
  const page = documentTitle ?? plainTitle(title);
  const sec = section ?? breadcrumbs?.[0]?.label;
  return {
    "data-kit-page-title": page || undefined,
    "data-kit-page-section": sec && sec !== page ? sec : undefined,
  };
}

/** The current page in the app's information architecture: its nav label and its nav group, in the UI language. */
export type PageIa = { title: string; section?: string | null };

/** What the shell hands down: the entry itself, or how to name it in a language. A shell with a language switch passes
 *  the function: a page part inside <Suspense> hydrates after the shell has switched, so a ready-made translated title
 *  would differ from that part's server HTML (React error 418). Keep the function stable (useCallback). */
export type PageIaValue = PageIa | null | ((lang: Lang) => PageIa | null);

const PageIaContext = createContext<PageIaValue>(null);

/** Set by the app shell for the current route (the nav entry it highlights). A PageHeader without `title` shows
 *  `title`; the tab title's section defaults to `section`. Null outside the nav (the page passes its own title). */
export function PageIaProvider({ value, children }: { value: PageIaValue; children: ReactNode }) {
  return <PageIaContext.Provider value={value}>{children}</PageIaContext.Provider>;
}

/** The current page's IA entry, or null (no provider, or a route outside the nav). */
export function usePageIa(): PageIa | null {
  const value = useContext(PageIaContext);
  const lang = useLang();
  return typeof value === "function" ? value(lang) : value;
}

/** The header's title and tab section: the page's own, else (no `title` passed) the route's IA entry. An explicit
 *  title never borrows the IA section. */
export function useHeaderTitle(title: ReactNode | undefined, section: string | undefined): { title: ReactNode; section?: string } {
  const ia = usePageIa();
  if (title !== undefined) return { title, section };
  return { title: ia?.title ?? "", section: section ?? ia?.section ?? undefined };
}

/** A detail page's way back to its list: "← Back to <label>" above the title. */
export type PageBack = { href: string; label: string };

export function HeaderBack({ back }: { back: PageBack }) {
  const t = useT(NAV_PATTERN_MESSAGES);
  return (
    <KitLink look="back" href={back.href} data-testid="kit-page-back" style={{ marginBottom: SPACE.xs }}>
      {t("backTo", back.label)}
    </KitLink>
  );
}
