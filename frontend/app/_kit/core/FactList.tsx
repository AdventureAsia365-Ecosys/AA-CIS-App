// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/FactList.tsx
// S300 UI audit P2-11: the read-only label / value rows of a record (a <dl>), for the many local `Fact` / `Row` / <dt>
// helpers of the apps.
//
//   <FactList>                                   // "grid": label above value, as many columns as fit
//     <Fact label="Country">{s.country}</Fact>   // null, undefined, "" = a muted dash read as "Not set"
//     <Fact label="Code" mono copy={s.code}>{s.code}</Fact>
//     <Fact label="Notes" wide>{s.notes}</Fact>
//   </FactList>
//
// layout "rows": label left, value right (a drawer, a side column); "inline": "Label value" one after the other, wrapped
// (the phone strip of RecordLayout). A long value (an address, a URL, an id) wraps inside its cell, never past it.

import { Children, useEffect, useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";
import { IconButton } from "./Buttons";
import { RECORD_MESSAGES } from "./record.messages";
import { K, TYPE, mono as monoFont, sans, SPACE } from "./tokens";
import { useT } from "./useI18n";

export type FactListLayout = "grid" | "rows" | "inline";

const FACTS_CSS =
  `.aa-kit-facts{margin:0;min-width:0;font-family:${sans};font-size:${TYPE.small}}` +
  `.aa-kit-facts>div{min-width:0}` +
  `.aa-kit-facts dt{color:${K.muted};font-size:${TYPE.caption}}` +
  `.aa-kit-facts dd{margin:0;min-width:0;color:${K.ink};overflow-wrap:anywhere}` +
  `.aa-kit-facts--grid{display:grid;gap:${SPACE.lg} ${SPACE.xl};` +
  `grid-template-columns:repeat(auto-fit,minmax(min(100%,var(--aa-kit-fact-min)),1fr))}` +
  `.aa-kit-facts--grid>[data-wide]{grid-column:1/-1}` +
  `.aa-kit-facts--grid dd{margin-top:${SPACE["2xs"]}}` +
  `.aa-kit-facts--rows>div{display:flex;gap:${SPACE.md};padding:${SPACE.sm} 0;border-bottom:1px solid ${K.line2}}` +
  `.aa-kit-facts--rows>div:first-child{padding-top:0}` +
  `.aa-kit-facts--rows>div:last-child{padding-bottom:0;border-bottom:none}` +
  `.aa-kit-facts--rows dt{flex:0 0 min(38%,180px);overflow-wrap:anywhere}` +
  `.aa-kit-facts--rows dd{flex:1 1 0}` +
  `.aa-kit-facts--rows>[data-wide]{display:block}` +
  `.aa-kit-facts--inline{display:flex;flex-wrap:wrap;gap:${SPACE.xs} ${SPACE.lg}}` +
  `.aa-kit-facts--inline>div{display:flex;flex-wrap:wrap;align-items:baseline;gap:0 ${SPACE.xs}}`;

const HIDDEN_TEXT: React.CSSProperties = {
  position: "absolute", width: 1, height: 1, padding: 0, margin: 0, overflow: "hidden", clip: "rect(0, 0, 0, 0)",
  whiteSpace: "nowrap", border: 0,
};

/** True when a fact has nothing to show: no children, only null / undefined / booleans, or an empty string. 0 is a value. */
export function isEmptyFact(value: ReactNode): boolean {
  return Children.toArray(value).every((c) => typeof c === "string" && c.trim() === "");
}

export function FactList({ children, layout = "grid", minColumn = 200, testId, className }: {
  /** `Fact` rows. */
  children: ReactNode;
  layout?: FactListLayout;
  /** grid: the narrowest column in px before the list drops one. */
  minColumn?: number;
  testId?: string;
  className?: string;
}) {
  return (
    <>
      <style href="aa-kit-facts" precedence="default">{FACTS_CSS}</style>
      <dl
        data-testid={testId}
        className={`aa-kit-facts aa-kit-facts--${layout}${className ? ` ${className}` : ""}`}
        style={layout === "grid" ? ({ "--aa-kit-fact-min": `${minColumn}px` } as React.CSSProperties) : undefined}
      >
        {children}
      </dl>
    </>
  );
}

export type FactProps = {
  label: string;
  /** The value. Empty (null, undefined, "") shows a muted dash read as "Not set". */
  children?: ReactNode;
  /** The whole width of the list: notes, an address, a list. */
  wide?: boolean;
  /** Monospace value: a code, an id. */
  mono?: boolean;
  /** The text a "Copy <label>" button after the value puts on the clipboard; no button when empty. */
  copy?: string | null;
  testId?: string;
};

export function Fact({ label, children, wide, mono, copy, testId }: FactProps) {
  const t = useT(RECORD_MESSAGES);
  const empty = isEmptyFact(children);
  return (
    <div data-wide={wide ? "" : undefined} data-testid={testId}>
      <dt>{label}</dt>
      <dd style={mono && !empty ? { fontFamily: monoFont } : undefined}>
        {empty ? (
          <>
            <span aria-hidden="true" style={{ color: K.muted }}>—</span>
            <span style={HIDDEN_TEXT}>{t("notSet")}</span>
          </>
        ) : children}
        {copy && !empty && <CopyFact label={label} text={copy} />}
      </dd>
    </div>
  );
}

const COPIED_MS = 2000;

/** The copy button of a fact: the icon turns into a tick and the result is announced. */
function CopyFact({ label, text }: { label: string; text: string }) {
  const t = useT(RECORD_MESSAGES);
  const [result, setResult] = useState<"copied" | "copyFailed" | null>(null);
  useEffect(() => {
    if (result !== "copied") return;
    const timer = setTimeout(() => setResult(null), COPIED_MS);
    return () => clearTimeout(timer);
  }, [result]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setResult("copied");
    } catch {
      setResult("copyFailed"); // no permission, or a page not served over https
    }
  }

  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, marginLeft: SPACE.xs, verticalAlign: "middle", fontFamily: sans }}>
      <IconButton label={t("copy", label)} variant="plain" size="sm" onClick={copy}>
        {result === "copied" ? <Check size={14} style={{ color: K.success }} /> : <Copy size={14} />}
      </IconButton>
      <span role="status" style={result === "copyFailed" ? { fontSize: TYPE.caption, color: K.danger } : HIDDEN_TEXT}>
        {result ? t(result) : ""}
      </span>
    </span>
  );
}
