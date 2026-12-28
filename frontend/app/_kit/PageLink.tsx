"use client";
// app/_kit/PageLink.tsx
// AA-1110 — a link to another admin page that shows only when the person's menu has that page (role and tabs, the rule
// of the sidebar and the page gate): a link that ends on "Page not available" helps nobody. `fallback` is what shows
// instead (nothing by default).
// An address the server sends goes through here too: the page cannot know where it leads. An address outside this app
// always shows.

import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";
import { canSeePage } from "@/lib/rbac";
import { useAdminIdentity } from "./useAdminIdentity";
import { useRoleTabs } from "./useRoleTabs";

export function PageLink({ href, style, fallback = null, children }: {
  href: string; style?: CSSProperties; fallback?: ReactNode; children: ReactNode;
}) {
  const { role } = useAdminIdentity();
  const tabs = useRoleTabs();
  if (href.startsWith("/") && !canSeePage(role, href.split(/[?#]/)[0], tabs)) return <>{fallback}</>;
  return <Link href={href} style={style}>{children}</Link>;
}
