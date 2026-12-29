"use client";
// app/admin/platform/apps/_app/parts.tsx — AA-1300: the small pieces the four app bodies share (links, the commit link,
// label / value rows with a tooltip that says where the value comes from, problems). Moved out of AppsBoard.tsx (AA-884).

import { AlertTriangle, ExternalLink, GitCommitHorizontal } from "lucide-react";
import { Badge, K, SPACE, TYPE, mono, sans, useT } from "../../../../_kit";
import { APP_REGISTRY, isPlatformAppId, type PlatformAppId } from "@/lib/apps";
import { APP_MESSAGES } from "@/lib/apps.messages";
import { APP_STATUS_LABEL, shortSha, type AppCard } from "@/lib/platform";
import { APP_STATUS_MESSAGES } from "@/lib/platform.messages";
import { APPS } from "../messages";

export const APPS_PATH = "/api/admin/platform/apps";

export const noteStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, fontFamily: sans, lineHeight: 1.5 };
export const mutedStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted };

const linkStyle: React.CSSProperties = {
  display: "inline-flex", alignItems: "center", gap: SPACE.xs, color: K.accentDeep, fontWeight: 600,
  textDecoration: "none", fontSize: TYPE.small, whiteSpace: "nowrap",
};

/** The admin link label of a registered app in the UI language (lib/apps.messages.ts). */
export function useAdminLabel(): (id: PlatformAppId) => string {
  const t = useT(APP_MESSAGES);
  return (id) => t(`${id}Admin`);
}

/** The app's one status in words: the badge next to its name (card) or first in the drawer. */
export function StatusBadge({ card }: { card: AppCard }) {
  const status = useT(APP_STATUS_MESSAGES);
  const code = Object.hasOwn(APP_STATUS_LABEL, card.status) ? card.status : "unknown";
  return <Badge tone={APP_STATUS_LABEL[code].tone}>{status(code)}</Badge>;
}

export function ExtLink({ href, children, title }: { href: string; children: React.ReactNode; title?: string }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" title={title} style={linkStyle}>
      {children} <ExternalLink size={11} />
    </a>
  );
}

/** Short SHA linked to its GitHub commit (the backend's commit_url, else the frontend registry). */
export function ShaLink({ appId, sha, commitUrl }: {
  appId: string; sha: string | null | undefined; commitUrl?: string | null;
}) {
  const t = useT(APPS);
  const href = commitUrl ?? (isPlatformAppId(appId) ? APP_REGISTRY[appId].commitUrl(sha) : null);
  const text = shortSha(sha);
  if (!href) {
    return <span style={{ fontFamily: mono, color: K.muted }} title={sha ?? t("noCommit")}>{text}</span>;
  }
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" title={t("openCommit", sha ?? "")}
      style={{ ...linkStyle, fontFamily: mono, fontWeight: 500 }}>
      <GitCommitHorizontal size={12} /> {text}
    </a>
  );
}

export function Fields({ children }: { children: React.ReactNode }) {
  return (
    <dl style={{ display: "grid", gridTemplateColumns: "max-content minmax(0, 1fr)", gap: `${SPACE.sm} ${SPACE.md}`, margin: 0 }}>
      {children}
    </dl>
  );
}

export function Field({ label, children, title }: { label: string; children: React.ReactNode; title?: string }) {
  return (
    <>
      <dt style={{ color: K.muted, fontSize: TYPE.small }} title={title}>{label}</dt>
      <dd style={{ margin: 0, minWidth: 0, overflowWrap: "anywhere", display: "flex", flexWrap: "wrap", gap: SPACE.xs, alignItems: "center" }}>
        {children}
      </dd>
    </>
  );
}

export function Problems({ items }: { items: string[] }) {
  if (!items.length) return null;
  return (
    <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      {items.map((p) => (
        <li key={p} style={{ display: "flex", gap: SPACE.xs, alignItems: "flex-start", color: K.amber, fontSize: TYPE.small }}>
          <AlertTriangle size={13} style={{ flexShrink: 0, marginTop: SPACE["2xs"] }} /> <span>{p}</span>
        </li>
      ))}
    </ul>
  );
}
