"use client";
// app/admin/tenants/data-erasure/erasureUi.tsx — AA-839: small layout pieces of the Data erasure page (kit tokens only).

import { Copy } from "lucide-react";
import { useState } from "react";
import { Badge, Button, K, RADIUS, mono, sans, useLang, useT, SPACE, TYPE } from "../../../_kit";
import { ERASURE_WORDS_MESSAGES, ACTION_HELP_MESSAGES } from "@/lib/dataErasure.messages";
import { actionTone, orderedTotals, type ErasureWords } from "@/lib/dataErasure";
import { ER } from "./messages";

/** The lib/dataErasure.ts helper words in the UI language (AA-994). */
export function useErasureWords(): ErasureWords {
  return ERASURE_WORDS_MESSAGES[useLang()];
}

function useActionHelp(): Record<string, string> {
  return ACTION_HELP_MESSAGES[useLang()];
}

/** The gap under a card of the page, and under a notice inside a card. */
export const SECTION_GAP: React.CSSProperties = { marginBottom: SPACE.lg };
export const NOTICE_GAP: React.CSSProperties = { marginBottom: SPACE.md };

export function ActionBadge({ action }: { action: string }) {
  const help = useActionHelp();
  const base = action.split(":", 1)[0];
  return (
    <span title={help[base] ?? action}>
      <Badge tone={actionTone(action)} dot={false}>{action}</Badge>
    </span>
  );
}

/** Totals per action as badges with counts. */
export function TotalsRow({ totals, testId }: { totals: Record<string, number> | undefined; testId?: string }) {
  const t = useT(ER);
  const help = useActionHelp();
  const entries = orderedTotals(totals);
  if (!entries.length) return <span style={{ fontSize: TYPE.small, color: K.muted }}>{t("noRows")}</span>;
  return (
    <div data-testid={testId} style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm }}>
      {entries.map(([k, n]) => (
        <span key={k} style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs }} title={help[k] ?? k}>
          <Badge tone={actionTone(k)} dot={false}>{k}</Badge>
          <span style={{ fontFamily: mono, fontSize: TYPE.small, color: K.ink }}>{n.toLocaleString("en-US")}</span>
        </span>
      ))}
    </div>
  );
}

export function Fingerprint({ value }: { value: string }) {
  const t = useT(ER);
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard refused: the value stays selectable */
    }
  };
  return (
    <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap", minWidth: 0 }}>
      <code
        data-testid="erasure-fingerprint"
        style={{ fontFamily: mono, fontSize: TYPE.small, color: K.ink, overflowWrap: "anywhere", wordBreak: "break-all", minWidth: 0 }}
      >
        <strong>{value.slice(0, 8)}</strong>{value.slice(8)}
      </code>
      <Button size="sm" variant="ghost" onClick={copy} ariaLabel={t("copyFingerprint")}>
        <Copy size={12} /> {copied ? t("copied") : t("copy")}
      </Button>
    </div>
  );
}

export const inputStyle: React.CSSProperties = {
  padding: `${SPACE.sm} ${SPACE.sm}`, borderRadius: RADIUS.md, border: `1px solid ${K.line}`, background: K.card, color: K.ink,
  fontSize: TYPE.small, fontFamily: sans, fontWeight: 400, minWidth: 0, width: "100%", boxSizing: "border-box",
};

export const labelStyle: React.CSSProperties = {
  display: "flex", flexDirection: "column", gap: SPACE.xs, fontSize: TYPE.small, fontWeight: 600, color: K.ink3, minWidth: 0,
};

export const hintStyle: React.CSSProperties = { fontSize: TYPE.caption, fontWeight: 400, color: K.muted, lineHeight: 1.45 };
