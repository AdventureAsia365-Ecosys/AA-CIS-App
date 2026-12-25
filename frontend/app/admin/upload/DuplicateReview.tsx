"use client";
// app/admin/upload/DuplicateReview.tsx — the last step of the import: one decision per row that looks like a tour already
// in CIS (moved out of page.tsx, AA-1307; the decisions and their rules are unchanged: stagingDecisions.ts, MatchNote.tsx,
// MergePanel.tsx).

import { ArrowRight } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  Badge, Button, Callout, DateText, Eyebrow, K, SPACE, Section, Select, Spinner, TYPE, sans, space, useT, useToast,
} from "../../_kit";
import { LoadError } from "../../_kit/core/LoadError";
import { MatchNote } from "./MatchNote";
import { MergeSlot, type MergeChoice } from "./MergePanel";
import { UP } from "./messages";
import { readStaged, sendDecision } from "./sendDecision";
import { canConfirm, decisionLabels, type Decision, type StagingItem } from "./stagingDecisions";

const SUMMARY_CHARS = 200;
const shorten = (s: string | null | undefined) => (s && s.length > SUMMARY_CHARS ? `${s.slice(0, SUMMARY_CHARS)}…` : s);

function Side({ title, tone, fields, divider }: {
  title: string; tone: string; fields: [string, React.ReactNode][]; divider?: boolean;
}) {
  return (
    <div style={{ padding: `${SPACE.md} ${SPACE.lg}`, borderRight: divider ? `1px solid ${K.line}` : undefined, minWidth: 0,
      overflowWrap: "anywhere" }}>
      <div style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.12em", color: tone,
        marginBottom: SPACE.sm }}>{title}</div>
      {fields.filter(([, value]) => value).map(([label, value]) => (
        <div key={label} style={{ marginBottom: SPACE.xs }}>
          <div style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em",
            color: K.muted, marginBottom: SPACE["2xs"] }}>{label}</div>
          <div style={{ fontSize: TYPE.caption, color: K.body }}>{value}</div>
        </div>
      ))}
    </div>
  );
}

function StagedRow({ item, decision, done, onDecision, onMerge }: {
  item: StagingItem; decision: Decision; done: boolean;
  onDecision: (d: Decision) => void; onMerge: (c: MergeChoice) => void;
}) {
  const t = useT(UP);
  const { incoming, existing } = item;
  const name = incoming.src_name || "—";
  return (
    <div style={{ border: `1px solid ${done ? K.success : K.line}`, borderRadius: 10, overflow: "hidden" }}>
      <div style={{ padding: `${SPACE.sm} ${SPACE.lg}`, background: K.bg, borderBottom: `1px solid ${K.line}`,
        display: "flex", alignItems: "center", justifyContent: "space-between", gap: SPACE.sm }}>
        <span style={{ fontWeight: 600, fontSize: TYPE.small, color: K.ink, minWidth: 0, overflowWrap: "anywhere" }}>{name}</span>
        {done && <Badge tone="success">{t("done")}</Badge>}
      </div>
      <MatchNote item={item} />
      <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))" }}>
        <Side divider title={t("incoming")} tone={K.accentDeep} fields={[
          [t("lName"), incoming.src_name], [t("lCountry"), incoming.country], [t("lPrice"), incoming.price_raw],
          [t("lProvider"), incoming.provider], [t("lSummary"), shorten(incoming.src_summary)],
        ]} />
        <Side title={t("existing")} tone={K.muted} fields={[
          [t("lName"), existing.src_name], [t("lCountry"), existing.country], [t("lPrice"), existing.price_raw],
          [t("lProvider"), existing.provider],
          [t("lIngested"), existing.ingest_at ? <DateText value={existing.ingest_at} relative /> : null],
          [t("lSummary"), shorten(existing.src_summary)],
        ]} />
      </div>
      {!done && (
        <div style={{ padding: `${SPACE.sm} ${SPACE.lg}`, borderTop: `1px solid ${K.line}`,
          display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.md }}>
          <span aria-hidden style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, flexShrink: 0 }}>{t("decision")}</span>
          <Select
            aria-label={t("decisionFor", name)}
            value={decision}
            onChange={(e) => onDecision(e.target.value as Decision)}
            style={{ padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: 6, border: `1px solid ${K.line}`, fontSize: TYPE.caption,
              fontFamily: sans, background: K.card, flex: "1 1 200px", minWidth: 0 }}
          >
            {Object.entries(decisionLabels(item)).map(([val, label]) => <option key={val} value={val}>{t(label)}</option>)}
          </Select>
        </div>
      )}
      <MergeSlot stagingId={item.staging_id} open={decision === "merge"} done={done} onChange={onMerge} />
    </div>
  );
}

/** The staged rows of the imports; a failed read is an error with a retry, never "no duplicates". */
function useStaged(batchIds: string[]) {
  const [items, setItems] = useState<StagingItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const key = batchIds.join(",");
  const load = useCallback(() => readStaged(key.split(","))
    .then((rows) => { setItems(rows); setFailed(false); })
    .catch(() => setFailed(true)), [key]);
  useEffect(() => { void load(); }, [load]);
  return { items, failed, load };
}

export function DuplicateReview({ batchIds, onDone }: { batchIds: string[]; onDone: () => void }) {
  const t = useT(UP);
  const { items, failed, load } = useStaged(batchIds);
  if (failed) return <LoadError message={t("dupsLoadFailed")} onRetry={load} />;
  if (!items) {
    return (
      <Section>
        <div role="status" style={{ display: "flex", alignItems: "center", gap: SPACE.sm, color: K.muted, fontSize: TYPE.small }}>
          <Spinner size={16} /> {t("loadingDups")}
        </div>
      </Section>
    );
  }
  if (items.length === 0) {
    return <Callout tone="success" title={t("noDups")} actions={<Button size="sm" onClick={onDone}>{t("seeResult")}</Button>} />;
  }
  return <Decisions key={items.map((i) => i.staging_id).join(",")} items={items} onDone={onDone} />;
}

function Decisions({ items, onDone }: { items: StagingItem[]; onDone: () => void }) {
  const t = useT(UP);
  const toast = useToast();
  const [decisions, setDecisions] = useState<Record<string, Decision>>({});   // a row nobody touched is "bypass"
  const [merges, setMerges] = useState<Record<string, MergeChoice>>({});
  const [submitted, setSubmitted] = useState<Record<string, boolean>>({});
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const decisionOf = (id: string): Decision => decisions[id] ?? "bypass";

  async function confirmAll() {
    setSubmitting(true);
    setError("");
    const results: Record<string, boolean> = {};
    const failures: string[] = [];
    for (const item of items.filter((i) => !submitted[i.staging_id])) {
      const sent = await sendDecision(item, decisionOf(item.staging_id), merges[item.staging_id], t("handMadeMatch"));
      results[item.staging_id] = sent.ok;
      if (sent.notice) toast.info(sent.notice, 0);
      if (sent.failure) failures.push(sent.failure);
    }
    setSubmitted((prev) => ({ ...prev, ...results }));
    setSubmitting(false);
    if (Object.values(results).every(Boolean)) {
      toast.success(t("allApplied"));
      onDone();
    } else {
      setError(failures.length ? t("someFailedList", failures.join("; ")) : t("someFailed"));
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg }}>
      <Section>
        <Eyebrow>{t("dupTitle", items.length)}</Eyebrow>
        <p style={{ fontSize: TYPE.caption, color: K.muted, margin: `0 0 ${SPACE.lg}` }}>{t("dupIntro")}</p>
        {error && <Callout tone="danger" role="alert" style={{ marginBottom: SPACE.md }}>{error}</Callout>}
        <div style={{ display: "flex", flexDirection: "column", gap: space(5) }}>
          {items.map((item) => (
            <StagedRow key={item.staging_id} item={item} decision={decisionOf(item.staging_id)} done={!!submitted[item.staging_id]}
              onDecision={(d) => setDecisions((prev) => ({ ...prev, [item.staging_id]: d }))}
              onMerge={(c) => setMerges((prev) => ({ ...prev, [item.staging_id]: c }))} />
          ))}
        </div>
      </Section>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.md }}>
        <Button variant="secondary" disabled={submitting} onClick={onDone}>{t("skipLater")}</Button>
        <Button variant="primary" disabled={!canConfirm(submitting, items, decisions, merges)} onClick={confirmAll}>
          {submitting ? <><Spinner size={13} /> {t("saving")}</> : <>{t("confirmDecisions", items.length)} <ArrowRight size={14} /></>}
        </Button>
      </div>
    </div>
  );
}
