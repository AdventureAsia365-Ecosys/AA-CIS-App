"use client";
// app/admin/overview/_status/Assist.tsx — AA-1154: the assistant panel of the Ecosystem status page. "Analyse" on a
// Needs-attention row (and on a signal the assistant sees that the list does not show yet) opens a kit Drawer: the
// rule-made action cards at once (GET .../cards, no AI call, A0), then the same cards ranked and explained by the AI
// gateway (POST .../analyse, stage ops_assist, its own month cap, A1); "Deep analysis" asks Sonnet, "Analyse again"
// skips the answer saved for the card lifetime. The model has no tools and no button here runs an action: each card
// names the API a person would call. The business owner gets the Summary only (the API answers audience "summary").
// While the page is open it asks the server to analyse each open incident of an automatic severity once (POST
// .../auto; cis.ops.assist_auto_severities). A read-only session (a viewer, view-as, the Dev E2E identity) sends no AI
// request at all (the API refuses every POST of it): the rule-made cards still show, the AI buttons are hidden, and the
// answer carries the model's part saved within the card lifetime when there is one (no new call). A2: each card shows
// what is checked after it is done and its checks (AssistOutcome); every request gives up after FETCH_TIMEOUT_MS with
// a "try again" message (the API answers 503 assistant_timeout itself before that).

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { PageLink } from "../../../_kit/PageLink";
import {
  formatUsd, Badge, Button, Drawer, ErrorState, K, LoadingScreen, Tabs, WriteOnly, apiGet, apiSend, useFormat,
  useT, type Tone, SPACE, TYPE, Fact, FactList,
} from "../../../_kit";
import {
  FETCH_TIMEOUT_MS, SIGNALS_PATH, analysePath, autoPath, callText, cardsPath, citedEvidence, confidenceTone, expired,
  explanationEvidence, extraSignals, llmNotice, ranked, riskTone, withTimeout,
  type ActionCard, type AssistAnswer, type AssistRun, type Depth, type Evidence, type LlmMeta, type LlmNoticeKey,
  type SignalsAnswer,
} from "@/lib/opsAssist";
import { levelTone } from "@/lib/opsStatus";
import { ASSIST } from "../assist.messages";
import { CardOutcome, useRuns } from "./AssistOutcome";
import { useMayAsk } from "./useMayAsk";
import { rowWrap, small } from "./ui";

function useAT() {
  return useT(ASSIST);
}

const CONF_KEY = {
  code: "confcode", measured: "confmeasured", history: "confhistory", not_enough_data: "confnot_enough_data",
} as const;

const code = { fontFamily: "monospace", fontSize: TYPE.caption, overflowWrap: "anywhere" } as const;

function EvidenceLinks({ items }: { items: Evidence[] }) {
  return (
    <ul style={{ margin: 0, paddingLeft: SPACE.lg, display: "grid", gap: SPACE["2xs"] }}>
      {items.map((e) => (
        <li key={e.id} style={small}>
          <PageLink href={e.href} fallback={e.label} style={{ color: K.accentDeep, fontWeight: 600 }}>{e.label}</PageLink>: {e.value}
        </li>
      ))}
    </ul>
  );
}

function Predictions({ card }: { card: ActionCard }) {
  const t = useAT();
  return (
    <ul style={{ margin: 0, paddingLeft: SPACE.lg, display: "grid", gap: SPACE.xs }}>
      {card.predictions.map((p, i) => (
        <li key={i}>
          <Badge tone={confidenceTone(p.confidence)} dot={false}>{t(CONF_KEY[p.confidence])}</Badge>{" "}
          {p.text} <span style={small}>({p.basis})</span>
        </li>
      ))}
    </ul>
  );
}

function Approval({ card }: { card: ActionCard }) {
  const t = useAT();
  const min = card.approval.needs_reason ? card.approval.reason_min_chars : null;
  return (
    <Fact wide label={t("approves")}>
      {card.approval.who}
      {min !== null && <div style={small}>{t("needsReason", min)}</div>}
    </Fact>
  );
}

function Precondition({ card }: { card: ActionCard }) {
  const t = useAT();
  if (!card.precondition) return null;
  return (
    <Fact wide label={t("precondition")}>
      {!card.precondition_met && <Badge tone="warning" dot={false}>{t("preconditionOpen")}</Badge>}{" "}
      {card.precondition}
    </Fact>
  );
}

/** The API the card names (never called from here in A0), or the runbook and text of a copy-only step. */
function CallInfo({ card }: { card: ActionCard }) {
  const t = useAT();
  if (card.copy_only) {
    return (
      <Fact wide label={t("copyOnly")}>
        {card.runbook && <PageLink href={card.runbook} style={{ color: K.accentDeep, fontWeight: 600 }}>{t("runbook")}</PageLink>}
        {card.copy_text && <div style={{ ...code, marginTop: SPACE.xs }} data-testid={`assist-copy-${card.action}`}>
          {card.copy_text}</div>}
      </Fact>
    );
  }
  if (!card.call) return null;
  return (
    <Fact wide label={t("call")}>
      <div style={code}>{callText(card.call)}</div>
      {card.dry_run && <div style={small}>{t("dryRun")}: <span style={code}>{callText(card.dry_run)}</span></div>}
    </Fact>
  );
}

/** Where a card sits (A2): the item and range it was built for, the item's runs and the card lifetime they are matched
 * with; none for a replay. */
type At = { itemId: string; range: string; runs: AssistRun[]; ttlMin: number } | null;

function Card({ card, evidence, now, at }: { card: ActionCard; evidence: Evidence[]; now: Date; at: At }) {
  const t = useAT();
  const { formatDateTime } = useFormat();
  const cost = card.cost.usd === null ? t("costUnknown") : `${card.cost.usd} USD`;
  return (
    <div data-testid={`assist-card-${card.action}`} role="listitem"
      style={{ display: "grid", gap: SPACE.sm, padding: SPACE.md, border: `1px solid ${K.line}`, borderRadius: 8, background: K.card,
        opacity: card.precondition_met ? 1 : 0.85, minWidth: 0 }}>
      <div style={rowWrap}>
        <Badge tone="neutral" dot={false}>{t("rank", card.rank)}</Badge>
        {card.rule_rank !== undefined && card.rule_rank !== card.rank && (
          <span style={small}>{t("ruleRank", card.rule_rank)}</span>)}
        <Badge tone={riskTone(card.risk.level)}>{card.risk.level}</Badge>
        <span style={{ fontWeight: 700, color: K.ink, overflowWrap: "anywhere", minWidth: 0 }}>{card.title}</span>
      </div>
      <span style={small}>{card.risk.why.join(" ")}</span>
      {card.explanation && (
        <div data-testid={`assist-why-${card.action}`}
          style={{ display: "grid", gap: SPACE.xs, padding: SPACE.sm, borderRadius: 6, background: K.accentSoft, minWidth: 0 }}>
          <FactList><Fact wide label={t("whyNow")}>{card.explanation.text}</Fact></FactList>
          <EvidenceLinks items={explanationEvidence(card, evidence)} />
        </div>
      )}
      <FactList>
        <Fact wide label={t("reason")}>{card.reason}</Fact>
        <Fact wide label={t("evidence")}><EvidenceLinks items={citedEvidence(card, evidence)} /></Fact>
        <Fact wide label={t("predicted")}><Predictions card={card} /></Fact>
        <Fact wide label={t("ifNothing")}>{card.if_nothing}</Fact>
        <Fact wide label={t("wayBack")}>
          {card.way_back.text}
          {card.way_back.call && <div style={code}>{callText(card.way_back.call)}</div>}
        </Fact>
        <Fact wide label={t("cost")}>{cost} <span style={small}>({card.cost.basis})</span></Fact>
        <Approval card={card} />
        <Precondition card={card} />
        <CallInfo card={card} />
      </FactList>
      <span style={{ ...small, color: expired(card, now) ? K.danger : K.muted }}>
        {t("expires", formatDateTime(card.expires_at))}</span>
      {at && <CardOutcome card={card} itemId={at.itemId} range={at.range} runs={at.runs}
        ttlMin={at.ttlMin} />}
    </div>
  );
}

function Summary({ answer }: { answer: AssistAnswer }) {
  const t = useAT();
  const ai = answer.ai_summary;
  return (
    <div data-testid="assist-summary" style={{ display: "grid", gap: SPACE.sm }}>
      <span style={{ fontWeight: 700, color: K.ink }}>{answer.summary.headline}</span>
      {ai?.owner_text && (
        <FactList><Fact wide label={t("ownerAi")}><span data-testid="assist-owner-ai">{ai.owner_text}</span></Fact></FactList>)}
      {answer.summary.lines.slice(1).map((l, i) => <p key={i} style={{ margin: 0, fontSize: TYPE.small }}>{l}</p>)}
    </div>
  );
}

type AT = ReturnType<typeof useAT>;

/** The words of each notice (one small function per case keeps each one simple). */
const LLM_TEXT: Record<LlmNoticeKey, (t: AT, llm: LlmMeta, when: string) => string> = {
  llmUsed: (t, l, w) => t("llmUsed", l.model ?? "AI", formatUsd(l.cost_usd ?? 0, { form: "unit" }), w),
  llmCached: (t, l, w) => t("llmCached", l.model ?? "AI", w),
  llmFailed: (t, l) => t("llmFailed", l.error ?? "error"),
  llmOff: (t) => t("llmOff"),
  llmBudget: (t) => t("llmBudget"),
  llmNotSet: (t) => t("llmNotSet"),
  llmNone: (t) => t("noLlm"),
};

/** What the model did: its model, cost and time, a saved answer, or why the cards keep the rules' order. */
function LlmLine({ answer, running }: { answer: AssistAnswer; running: boolean }) {
  const t = useAT();
  const { formatDateTime } = useFormat();
  const llm = answer.llm ?? { used: false, calls: 0 };
  const when = llm.analysed_at ? formatDateTime(llm.analysed_at) : "";
  const text = running ? t("aiRunning") : LLM_TEXT[llmNotice(llm)](t, llm, when);
  const fallback = !running && llm.deep_fallback ? ` ${t("deepFallback", llm.deep_model ?? "")}` : "";
  return <span style={small} data-testid="assist-llm">{text}{fallback}</span>;
}

function EvidenceTab({ answer }: { answer: AssistAnswer }) {
  const t = useAT();
  return (
    <div style={{ display: "grid", gap: SPACE.xs }} data-testid="assist-evidence">
      <EvidenceLinks items={answer.evidence} />
      {answer.evidence.filter((e) => e.untrusted_detail).map((e) => (
        <div key={e.id} style={small}><b>{t("untrusted")}:</b> {e.untrusted_detail}</div>
      ))}
    </div>
  );
}

function CardsTab({ answer, cards, now, at }: { answer: AssistAnswer; cards: ActionCard[]; now: Date; at: At }) {
  const t = useAT();
  return (
    <div role="list" style={{ display: "grid", gap: SPACE.sm }} data-testid="assist-cards">
      {cards.map((c) => <Card key={c.id} card={c} evidence={answer.evidence} now={now} at={at} />)}
      {cards.length === 0 && <span style={small}>{t("noCards")}</span>}
      {answer.not_proposed.length > 0 && (
        <details data-testid="assist-not-proposed">
          <summary style={{ ...small, cursor: "pointer" }}>{t("notProposed")}</summary>
          <ul style={{ margin: `${SPACE.xs} 0 0`, paddingLeft: SPACE.lg, ...small }}>
            {answer.not_proposed.map((n) => <li key={n.action}><b>{n.title}</b>: {n.why}</li>)}
          </ul>
        </details>
      )}
    </div>
  );
}

/** The notes above the tabs: what the AI did, sources not read, cards past their time limit. */
function Notices({ answer, stale, running, onRefresh }: {
  answer: AssistAnswer; stale: boolean; running: boolean; onRefresh: () => void;
}) {
  const t = useAT();
  const missing = Object.keys(answer.unavailable ?? {});
  return (
    <>
      <LlmLine answer={answer} running={running} />
      {missing.length > 0 && <span style={small}>{t("unavailable", missing.join(", "))}</span>}
      {stale && !answer.replay && (
        <div style={rowWrap}>
          <Badge tone="warning">{t("expired")}</Badge>
          <Button size="sm" variant="ghost" onClick={onRefresh}>{t("refresh")}</Button>
        </div>
      )}
    </>
  );
}

/** The tech lead's AI summary (the business owner reads the plain-words paragraph on the Summary tab). */
function AiSummary({ answer }: { answer: AssistAnswer }) {
  const t = useAT();
  const text = answer.ai_summary?.text;
  if (!text) return null;
  return (
    <FactList>
      <Fact wide label={t("aiSummary")}><span data-testid="assist-ai-summary">{text}</span></Fact>
    </FactList>
  );
}

/** "Deep analysis" and "Analyse again" (each one AI call within the stage's month cap). */
function AiButtons({ depth, busy, onAsk }: { depth: Depth; busy: boolean; onAsk: (d: Depth, fresh: boolean) => void }) {
  const t = useAT();
  return (
    <div style={rowWrap}>
      {depth === "quick" && (
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => onAsk("deep", false)}
          testId="assist-deep">{t("deep")}</Button>)}
      <Button size="sm" variant="ghost" disabled={busy} onClick={() => onAsk(depth, true)}
        testId="assist-again">{t("again")}</Button>
    </div>
  );
}

export function Body({ answer, running, depth, onAsk, onRefresh, at }: {
  answer: AssistAnswer; running: boolean; depth: Depth; onAsk: (d: Depth, fresh: boolean) => void;
  onRefresh: () => void; at: At;
}) {
  const t = useAT();
  const [tab, setTab] = useState<string>("cards");
  const now = new Date();
  const cards = ranked(answer.cards);
  if (answer.audience === "summary") return <Summary answer={answer} />;
  return (
    <div style={{ display: "grid", gap: SPACE.md }}>
      <Notices answer={answer} stale={cards.some((c) => expired(c, now))} running={running} onRefresh={onRefresh} />
      {!answer.replay && <WriteOnly><AiButtons depth={depth} busy={running} onAsk={onAsk} /></WriteOnly>}
      <AiSummary answer={answer} />
      <Tabs ariaLabel={t("actions")} active={tab} onChange={setTab} testId="assist-tabs"
        tabs={[{ key: "cards", label: t("tabCards"), count: cards.length }, { key: "summary", label: t("tabSummary") },
          { key: "evidence", label: t("tabEvidence"), count: answer.evidence.length }]} variant="underline" />
      {tab === "summary" && <Summary answer={answer} />}
      {tab === "evidence" && <EvidenceTab answer={answer} />}
      {tab === "cards" && <CardsTab answer={answer} cards={cards} now={now} at={answer.replay ? null : at} />}
    </div>
  );
}

/** The rule-made cards at once (GET, no AI call) and the AI's ranking of them (POST) for one open drawer. */
function useAnalysis(itemId: string, range: string, open: boolean) {
  const t = useAT();
  const [ask, setAsk] = useState<{ depth: Depth; fresh: boolean; n: number }>({ depth: "quick", fresh: false, n: 0 });
  const mayAsk = useMayAsk();
  const rules = useQuery({
    queryKey: ["ops-assist", itemId, range],
    queryFn: () => withTimeout(apiGet<AssistAnswer>(cardsPath(itemId, range), { admin: true }), FETCH_TIMEOUT_MS,
      t("timeout")),
    enabled: open,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const ai = useQuery({
    queryKey: ["ops-assist-ai", itemId, range, ask.depth, ask.fresh, ask.n],
    queryFn: () => withTimeout(apiSend<AssistAnswer>(analysePath(itemId, range, ask.depth, ask.fresh),
      { method: "POST", admin: true }), FETCH_TIMEOUT_MS, t("timeout")),
    enabled: open && mayAsk,
    placeholderData: (prev) => prev,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const onAsk = (depth: Depth, fresh: boolean) => setAsk((a) => ({ depth, fresh, n: a.n + 1 }));
  const answer = ai.data ?? rules.data;
  return {
    answer, depth: ask.depth, running: ai.isFetching, onAsk,
    loading: !answer && (rules.isLoading || ai.isLoading),
    failed: !answer && rules.isError && (ai.isError || !mayAsk) ? (rules.error as Error) : null,
    refresh: () => { rules.refetch(); if (mayAsk) onAsk(ask.depth, true); },
    retry: () => rules.refetch(),
  };
}

/** The drawer for one item; fetches only while open: the rule-made cards at once, the AI's ranking when it answers. */
export function AssistDrawer({ itemId, title, range, open, onClose }: {
  itemId: string; title: string; range: string; open: boolean; onClose: () => void;
}) {
  const t = useAT();
  const a = useAnalysis(itemId, range, open);
  const runs = useRuns(itemId, open);
  return (
    <Drawer open={open} onClose={onClose} title={t("analyseFor", title)} width={560} testId="assist-drawer">
      {a.loading && <LoadingScreen message={t("loading")} />}
      {a.failed && <ErrorState message={a.failed.message || t("failed")} onRetry={a.retry} />}
      {a.answer && <Body answer={a.answer} running={a.running} depth={a.depth} onAsk={a.onAsk}
        onRefresh={a.refresh}
        at={{ itemId, range, runs: runs.data?.runs ?? [], ttlMin: runs.data?.card_ttl_min ?? 0 }} />}
    </Drawer>
  );
}

/** "Analyse" on a Needs-attention row. */
export function AssistButton({ itemId, title, range }: { itemId: string; title: string; range: string }) {
  const t = useAT();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size="sm" variant="ghost" onClick={() => setOpen(true)} testId={`status-att-${itemId}-actions`}>
        {t("analyse")}</Button>
      {open && <AssistDrawer itemId={itemId} title={title} range={range} open={open} onClose={() => setOpen(false)} />}
    </>
  );
}

/** While the page is open, the server analyses each open incident of an automatic severity once (it keeps the
 * "once"); never for a read-only session. */
function useAutoAnalysis(range: string) {
  const qc = useQueryClient();
  const mayAsk = useMayAsk();
  useQuery({
    queryKey: ["ops-assist-auto", range],
    queryFn: async () => {
      const r = await apiSend<{ analysed: string[] }>(autoPath(range), { method: "POST", admin: true });
      if (r.analysed?.length) qc.invalidateQueries({ queryKey: ["ops-assist-ai"] });
      return r;
    },
    enabled: mayAsk,
    staleTime: 240_000,
    refetchInterval: 300_000,
    refetchOnWindowFocus: false,
    retry: false,
  });
}

/** What the assistant sees that the Needs-attention list does not show yet (an AI connection refusing, a spend jump):
 *  a closed line with their number (AA-1300: the Now tab fits one screen), nothing when there is none. The automatic
 *  analysis runs from here, so while Now is open. */
export function AssistSignals({ attentionIds, range }: { attentionIds: string[]; range: string }) {
  const t = useAT();
  useAutoAnalysis(range);
  const res = useQuery({
    queryKey: ["ops-assist-signals"],
    queryFn: () => withTimeout(apiGet<SignalsAnswer>(SIGNALS_PATH, { admin: true }), FETCH_TIMEOUT_MS, t("timeout")),
    staleTime: 60_000,
    refetchInterval: 120_000,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const extra = extraSignals(res.data?.signals ?? [], attentionIds);
  if (extra.length === 0) return null;
  return (
    <details data-testid="assist-signals">
      <summary style={{ ...small, cursor: "pointer", fontWeight: 600, color: K.ink }}>
        {t("signalsCount", extra.length)}</summary>
      <div style={{ display: "grid", gap: SPACE.xs, marginTop: SPACE.xs }}>
        {extra.map((s) => (
          <div key={s.id} style={{ ...rowWrap, padding: `${SPACE.xs} ${SPACE.md}`, border: `1px dashed ${K.line}`, borderRadius: 8 }}
            data-testid={`assist-signal-${s.id}`}>
            <Badge tone={levelTone(s.severity) as Tone}>{s.severity.toUpperCase()}</Badge>
            <span style={{ fontWeight: 600, color: K.ink, overflowWrap: "anywhere", minWidth: 0 }}>{s.title}</span>
            <span style={small}>{s.detail}</span>
            <span style={{ marginLeft: "auto" }}><AssistButton itemId={s.id} title={s.title} range={range} /></span>
          </div>
        ))}
      </div>
    </details>
  );
}
