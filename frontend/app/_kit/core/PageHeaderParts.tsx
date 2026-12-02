// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/PageHeaderParts.tsx — parts of the kit PageHeader (primitives.tsx), kept apart for the size budget of
// primitives.tsx (AA-1199): the breadcrumb row and the tab title hooks of the h1 (data-kit-page-title /
// data-kit-page-section, read by the ShellFrame of an app that passes `appName`).
import { K, TYPE } from "./tokens";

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
