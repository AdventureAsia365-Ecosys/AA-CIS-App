"use client";
// app/admin/platform/alerts/parts.tsx — AA-1311: the pieces the On call cards, the table and the details share.
import { ExternalLink } from "lucide-react";
import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";
import { Badge, K, SPACE, TYPE, useT, type Tone } from "../../../_kit";
import { receiversOf, type CatalogueRow, type Receivers } from "@/lib/alertsCatalogue";
import { CATALOGUE } from "./catalogue.messages";

export const small: CSSProperties = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.45 };

const STATES: Record<string, { tone: Tone; key: "st_alarm" | "st_ok" | "st_enabled" | "st_disabled" | "st_no_data" | "notLive" }> = {
  ALARM: { tone: "danger", key: "st_alarm" },
  OK: { tone: "success", key: "st_ok" },
  ENABLED: { tone: "success", key: "st_enabled" },
  DISABLED: { tone: "warning", key: "st_disabled" },
  INSUFFICIENT_DATA: { tone: "warning", key: "st_no_data" },
  not_live: { tone: "neutral", key: "notLive" },
};

/** The live state in a word, never wrapped or cut; a state this page does not know shows as sent. */
export function StateBadge({ state }: { state: string | null }) {
  const t = useT(CATALOGUE);
  const known = STATES[state ?? "not_live"];
  return (
    <span style={{ whiteSpace: "nowrap" }}>
      <Badge tone={known?.tone ?? "neutral"}>{known ? t(known.key) : state}</Badge>
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: CatalogueRow["severity"] }) {
  const t = useT(CATALOGUE);
  const tone: Tone = severity === "page" ? "danger" : severity === "ticket" ? "info" : "warning";
  return <Badge tone={tone} dot={false}>{t(`sev_${severity ?? "untagged"}` as "sev_page")}</Badge>;
}

/** A link inside the admin, or to another site in a new tab. */
export function GoLink({ href, children, testId }: { href: string; children: ReactNode; testId?: string }) {
  const style: CSSProperties = {
    color: K.accentDeep, fontWeight: 600, fontSize: TYPE.small, display: "inline-flex", alignItems: "center", gap: SPACE.xs,
  };
  return href.startsWith("https://")
    ? <a href={href} target="_blank" rel="noreferrer" style={style} data-testid={testId}>{children} <ExternalLink size={12} aria-hidden /></a>
    : <Link href={href} style={style} data-testid={testId}>{children}</Link>;
}

/** The runbook and the place where the condition itself is seen. */
export function CauseLinks({ r }: { r: CatalogueRow }) {
  const t = useT(CATALOGUE);
  return (
    <>
      {r.runbook ? <GoLink href={r.runbook} testId="alert-runbook">{t("runbook")}</GoLink>
        : <span style={small}>{t("noRunbook")}</span>}
      {r.open_href && <GoLink href={r.open_href} testId="alert-open">
        {r.open_href.startsWith("https://") ? t("openAws") : t("openPage")}</GoLink>}
    </>
  );
}

/** Who gets the alert: the confirmed addresses, else the channel's name when only that is known. */
export function WhoGets({ r, receivers }: { r: CatalogueRow; receivers: Receivers | undefined }) {
  const t = useT(CATALOGUE);
  if (r.channel.length === 0) return <span style={{ color: K.danger }}>{t("noChannel")}</span>;
  const who = receiversOf(r, receivers);
  if (who === null) return <span>{t("whoUnknown", r.channel.join(", "))}</span>;
  if (who.length === 0) return <span style={{ color: K.danger }}>{t("nobody")}</span>;
  return <span style={{ overflowWrap: "anywhere" }}>{who.join(", ")}</span>;
}
