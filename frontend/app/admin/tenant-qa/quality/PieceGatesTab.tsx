"use client";
// app/admin/tenant-qa/quality/PieceGatesTab.tsx — AA-1309: the drawer's Gates tab: every gate of the final attempt with
// its findings, the attempts before it and why each was sent back, and the cost by stage.

import { Fragment, useState } from "react";
import { Badge, K, LinkButton, SPACE, TYPE, formatUsd, mono, useT } from "../../../_kit";
import { SEVERITY_TONE, entrySeverity, findingsOf, severityCounts } from "@/lib/gateSeverity";
import { D } from "./drawer.messages";
import { DrawerSection, Muted, Pre } from "./pieceParts";
import { FindingList } from "./Severity";
import type { Gate, PieceDetail } from "./shared";
import { useCqText } from "./useCqText";
import { W } from "./workspace.messages";

/** AA-791 — one line per failed attempt: the blocking / warning gates that failed in that attempt,
 *  from the trimmed ledger the T9 loop keeps in each repair_log entry (absent on older pieces). */
function AttemptLedgers({ log }: { log: Record<string, unknown>[] }) {
  const t = useT(D);
  const { gateLabel, severityLabel, counts: countsLabel } = useCqText();
  const rows = log.filter((e) => Array.isArray(e.gate_ledger));
  if (!rows.length) return null;
  return (
    <div data-testid="cq-attempt-ledgers" style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, marginBottom: SPACE.sm }}>
      {rows.map((e, i) => {
        const failed = (e.gate_ledger as Gate[]).filter((g) => !g.passed);
        return (
          <div key={i} style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap", alignItems: "center", fontSize: TYPE.caption }}>
            <span style={{ fontWeight: 600, color: K.ink, minWidth: 74 }}>{t("attempt", String(e.attempt ?? i + 1))}</span>
            {failed.length === 0 ? <span style={{ color: K.muted }}>{t("noGateFailed")}</span> : failed.map((g) => (
              <span key={g.gate} data-testid="cq-attempt-gate"
                    title={findingsOf(g).map((f) => `[${severityLabel(f.severity)}] ${f.text}`).join(" | ")}>
                <Badge tone={SEVERITY_TONE[entrySeverity(g) ?? "block"]} dot={false}>
                  {gateLabel(g.gate)}{g.findings ? ` · ${countsLabel(severityCounts(g))}` : ""}
                </Badge>
              </span>
            ))}
            <span style={{ color: K.muted }}>{t("gatesRan", (e.gate_ledger as Gate[]).length)}</span>
          </div>
        );
      })}
    </div>
  );
}

/** AA-924 — one row per gate; a failed gate lists every finding with its own severity badge. The row tint follows
 *  the entry's worst severity. */
function GateTable({ gates }: { gates: Gate[] }) {
  const t = useT(D);
  const { gateLabel, counts: countsLabel } = useCqText();
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      {gates.map((g, i) => {
        const sev = entrySeverity(g);
        const counts = countsLabel(severityCounts(g));
        return (
          <div key={`${g.gate}-${i}`} data-testid="cq-gate-row" data-severity={sev ?? "passed"}
               style={{ display: "grid", gridTemplateColumns: "minmax(0, 190px) minmax(0, 1fr)", gap: SPACE.sm, fontSize: TYPE.caption, padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: 6, background: sev === null ? "transparent" : (sev === "warn" ? K.amberSoft : K.dangerSoft) }}>
            <div style={{ minWidth: 0 }}>
              <div style={{ fontWeight: 600, color: K.ink }}>{gateLabel(g.gate)}</div>
              <div style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.muted, overflowWrap: "anywhere" }}>{g.gate}{sev === "warn" ? t("warnSuffix") : ""}</div>
              {sev !== null && counts && <div style={{ fontSize: TYPE.caption, color: K.muted }}>{counts}</div>}
            </div>
            <div style={{ color: sev === null ? K.muted : K.body, minWidth: 0 }}>
              {sev === null ? t("passed") : <FindingList entry={g} />}
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Why each earlier attempt was sent back to the writer (the text of that attempt is not kept, only the reason). */
function RetryRounds({ rounds }: { rounds: Record<string, unknown>[] }) {
  const w = useT(W);
  const { gateLabel } = useCqText();
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, marginBottom: SPACE.sm }}>
      {rounds.map((r, i) => {
        const reasons = Array.isArray(r.violations) ? r.violations.map(String) : [];
        const gate = typeof r.gate_targeted === "string" ? gateLabel(r.gate_targeted) : "";
        return (
          <div key={i} style={{ fontSize: TYPE.caption, color: K.body, border: `1px solid ${K.line}`, borderRadius: 8, padding: SPACE.sm }}>
            <div style={{ fontWeight: 600, marginBottom: SPACE["2xs"] }}>{w("round", Number(r.attempt ?? i + 1), gate)}</div>
            {reasons.length ? (
              <ul style={{ margin: 0, paddingLeft: SPACE.lg, color: K.muted, overflowWrap: "anywhere" }}>
                {reasons.map((v, j) => <li key={j}>{v}</li>)}
              </ul>
            ) : <Muted>{w("noViolation")}</Muted>}
          </div>
        );
      })}
    </div>
  );
}

function Attempts({ piece: p }: { piece: PieceDetail }) {
  const t = useT(D);
  const w = useT(W);
  const [showDiscarded, setShowDiscarded] = useState(false);
  const [showRecord, setShowRecord] = useState(false);
  return (
    <DrawerSection title={t("attempts")}>
      {(p.repair_log || []).length === 0 ? <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("firstAttempt")}</div> : (
        <>
          <AttemptLedgers log={p.repair_log} />
          <RetryRounds rounds={p.repair_log} />
          <LinkButton size="sm" weight="regular" aria-expanded={showRecord} onClick={() => setShowRecord((v) => !v)}>
            {showRecord ? w("hideRecord") : w("showRecord")}
          </LinkButton>
          {showRecord && <Pre label={w("showRecord")} text={JSON.stringify(p.repair_log, null, 2)} />}
        </>
      )}
      {(p.discarded_attempts || []).length > 0 && (
        <div style={{ marginTop: SPACE.sm }}>
          <LinkButton size="sm" weight="regular" aria-expanded={showDiscarded} onClick={() => setShowDiscarded((v) => !v)}>
            {showDiscarded ? t("hideDiscarded") : t("showDiscarded")}
          </LinkButton>
          {showDiscarded && p.discarded_attempts.map((d) => (
            <div key={d.attempt_number} style={{ marginTop: SPACE.xs }}>
              <div style={{ fontSize: TYPE.caption, fontWeight: 600 }}>{t("attempt", String(d.attempt_number))}</div>
              <Pre label={t("attempt", String(d.attempt_number))} text={d.content_text} />
            </div>
          ))}
        </div>
      )}
    </DrawerSection>
  );
}

function CostByStage({ piece: p }: { piece: PieceDetail }) {
  const t = useT(D);
  return (
    <DrawerSection title={t("costByStage")}>
      {p.cost_by_stage.length === 0 ? <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("noCallsPiece")}</div> : (
        <div style={{ display: "grid", gridTemplateColumns: "1fr auto auto", gap: `${SPACE.xs} ${SPACE.lg}`, fontSize: TYPE.caption }}>
          {p.cost_by_stage.map((c) => (
            <Fragment key={`${c.stage}-${c.role}`}><span style={{ fontFamily: mono }}>{c.stage} · {c.role}</span><span>{t("calls", c.calls)}</span><span style={{ fontFamily: mono }}>{formatUsd(c.cost_usd)}</span></Fragment>
          ))}
        </div>
      )}
    </DrawerSection>
  );
}

export function PieceGatesTab({ piece: p }: { piece: PieceDetail }) {
  const t = useT(D);
  const w = useT(W);
  const ledger = p.gate_ledger || [];
  const otherFlags = (p.flags || []).filter((f) => !ledger.find((g) => g.gate === f.gate));
  return (
    <>
      <DrawerSection title={w("gatesPassed", ledger.filter((g) => g.passed).length, ledger.length)}>
        {ledger.length ? <GateTable gates={ledger} /> : <Muted>{w("noGates")}</Muted>}
      </DrawerSection>
      {otherFlags.length > 0 && (
        <DrawerSection title={t("otherFlags")}>
          <GateTable gates={otherFlags} />
        </DrawerSection>
      )}
      <Attempts piece={p} />
      <CostByStage piece={p} />
    </>
  );
}
