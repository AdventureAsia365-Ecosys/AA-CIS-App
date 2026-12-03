"use client";
// app/admin/tenant-qa/quality/Severity.tsx — AA-924 PR2. The per-violation severity badge and finding list of the
// Content Quality drawers. Severity rules: lib/gateSeverity.ts (findings when the entry has them, else the entry's
// own `blocking`).

import { K, mono, Badge, useT, SPACE, TYPE } from "../../../_kit";
import { SEVERITY_TONE, findingsOf, type LedgerEntryLike, type Severity } from "@/lib/gateSeverity";
import { D } from "./drawer.messages";
import { useCqText } from "./useCqText";

/** "blocking" (danger) or "warning" (warning) — the kit Badge, no dot. */
export function SeverityBadge({ severity }: { severity: Severity }) {
  const { severityLabel } = useCqText();
  return (
    <span data-testid="cq-severity" data-severity={severity} style={{ flexShrink: 0, display: "inline-flex" }}>
      <Badge tone={SEVERITY_TONE[severity]} dot={false}>{severityLabel(severity)}</Badge>
    </span>
  );
}

/** The source gate inside a merged entry ("found by Cliché / banned phrase (retired) · F2_banned_patterns"). */
export function SourceNote({ source }: { source: string | null | undefined }) {
  const t = useT(D);
  const { gateLabel } = useCqText();
  if (!source) return null;
  return (
    <span style={{ fontSize: TYPE.caption, color: K.muted }} title={source}>
      {t("foundBy")} {gateLabel(source)} <span style={{ fontFamily: mono }}>{source}</span>
    </span>
  );
}

/** One line per finding of a failed ledger entry: severity badge, text, and the source gate when it differs. */
export function FindingList({ entry }: { entry: LedgerEntryLike }) {
  const t = useT(D);
  const findings = findingsOf(entry);
  if (findings.length === 0) return <span style={{ color: K.muted }}>{t("failedNoDetail")}</span>;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      {findings.map((f, j) => (
        <div key={j} data-testid="cq-finding" style={{ display: "flex", gap: SPACE.xs, alignItems: "baseline", flexWrap: "wrap", minWidth: 0 }}>
          <SeverityBadge severity={f.severity} />
          <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>{f.text}</span>
          <SourceNote source={f.source} />
        </div>
      ))}
    </div>
  );
}
