"use client";
// app/admin/places/cards/verdicts.tsx — AA-1314: verify / reject on both views of the Place cards page, one card or the
// selected cards of the loaded page. Each card is one PATCH /place-cards/{id}, one after another, so the audit row and
// the re-check of the pieces that cite the card stay per card. The rules (which cards are sent, what a request
// carries) are in lib/placeCardsView.ts.

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useRef, useState } from "react";
import { apiSend, Button, ConfirmModal, Radio, SPACE, useCanWrite, useT, useToast } from "../../../_kit";
import {
  needsErrorKind, verdictBody, verdictTargets, type ErrorKind, type JudgedCard, type SampleRef, type Verdict,
} from "@/lib/placeCardsView";
import type { PlaceCard } from "./shared";
import { PC, PV } from "./messages";

const VERDICT_CAPS = ["quality.write", "place_cards.review"] as const;
export const CARDS_KEY = "cq-cards";
export const SAMPLE_KEY = "cq-sample";

type Ask = { cards: JudgedCard[]; verdict: Verdict; bulk: boolean };
/** `handled`: the cards that need no more work, `failed`: how many were refused, `error`: the last refusal. */
type Outcome = { handled: string[]; failed: number; error: string };

async function sendAll(ask: Ask, sample: SampleRef, kind: ErrorKind | null): Promise<Outcome & { saved: number }> {
  const targets = verdictTargets(ask.cards, ask.verdict, sample);
  const bad = new Set<string>();
  let error = "";
  for (const c of targets) {
    try {
      await apiSend(`/api/admin/content-quality/place-cards/${c.card_id}`,
        { method: "PATCH", body: verdictBody(ask.verdict, sample, kind), admin: true });
    } catch (e) {
      bad.add(c.card_id);
      error = e instanceof Error ? e.message : String(e);
    }
  }
  return { handled: ask.cards.map((c) => c.card_id).filter((id) => !bad.has(id)), saved: targets.length - bad.size,
    failed: bad.size, error };
}

export type Verdicts = ReturnType<typeof useVerdicts>["verdicts"];

/** The verdicts of one view. `sample`: the weekly sample they are recorded on, null for a plain verdict. */
export function useVerdicts(sample: SampleRef) {
  const v = useT(PV);
  const toast = useToast();
  const qc = useQueryClient();
  const allowed = useCanWrite(VERDICT_CAPS);
  const running = useRef(false);
  const [busy, setBusy] = useState(false);
  const [asked, setAsked] = useState<Ask | null>(null);
  // The kit table keeps a tick by row id. A handled card gets a new row id, so only the cards that failed stay ticked.
  const [turns, setTurns] = useState<Record<string, number>>({});

  const send = useCallback(async (ask: Ask, kind: ErrorKind | null) => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    try {
      const out = await sendAll(ask, sample, kind);
      // Before the refresh: the table reads the row ids again only when its rows change.
      setTurns((all) => ({ ...all, ...Object.fromEntries(out.handled.map((id) => [id, (all[id] ?? 0) + 1])) }));
      await Promise.all([CARDS_KEY, SAMPLE_KEY].map((key) => qc.invalidateQueries({ queryKey: [key] })));
      if (out.failed) toast.error(ask.bulk ? v("savedAndFailed", out.saved, out.failed, out.error) : v("couldNotSave", out.error));
      else if (ask.bulk) toast.success(v("saved", out.saved));
    } finally {
      running.current = false;
      setBusy(false);
      setAsked(null);
    }
  }, [qc, sample, toast, v]);

  /** One card: at once, unless a reject has to say what is wrong. Several cards: after a confirm. */
  const judge = useCallback((cards: JudgedCard[], verdict: Verdict, bulk: boolean) => {
    const ask = { cards, verdict, bulk };
    if (bulk || needsErrorKind(verdict, sample)) setAsked(ask);
    else void send(ask, null);
  }, [sample, send]);

  // Stable between renders: the tables build their columns from it.
  const verdicts = useMemo(() => ({ allowed, busy, sample, judge, rowId: (c: JudgedCard) => `${c.card_id}:${turns[c.card_id] ?? 0}` }),
    [allowed, busy, sample, judge, turns]);
  return { verdicts, dialog: asked && <VerdictDialog ask={asked} sample={sample} busy={busy} onClose={() => setAsked(null)} onSend={send} /> };
}

function VerdictDialog({ ask, sample, busy, onClose, onSend }: {
  ask: Ask; sample: SampleRef; busy: boolean; onClose: () => void; onSend: (ask: Ask, kind: ErrorKind | null) => void;
}) {
  const v = useT(PV);
  const [kind, setKind] = useState<ErrorKind | null>(null);
  const [missing, setMissing] = useState(false);
  const n = verdictTargets(ask.cards, ask.verdict, sample).length;
  const asksKind = needsErrorKind(ask.verdict, sample);
  const reject = ask.verdict === "rejected";
  const confirm = () => (asksKind && !kind ? setMissing(true) : onSend(ask, kind));
  return (
    <ConfirmModal open onClose={onClose} onConfirm={confirm} busy={busy} destructive={reject} testId="card-verdict-dialog"
      title={reject ? v("rejectTitle", n) : v("verifyTitle", n)}
      body={asksKind && <KindChoice kind={kind} disabled={busy} onPick={(k) => { setKind(k); setMissing(false); }} />}
      consequence={reject ? v("rejectConsequence") : v("verifyConsequence")}
      confirmLabel={reject ? v("rejectN", n) : v("verifyN", n)}
      error={missing ? v("kindMissing") : null} />
  );
}

function KindChoice({ kind, disabled, onPick }: { kind: ErrorKind | null; disabled: boolean; onPick: (k: ErrorKind) => void }) {
  const v = useT(PV);
  return (
    <div role="radiogroup" aria-label={v("whatIsWrong")} style={{ display: "grid", gap: SPACE.sm }}>
      <span>{v("whatIsWrong")}</span>
      {(["identity", "fact"] as const).map((k) => (
        <label key={k} style={{ display: "flex", gap: SPACE.sm, alignItems: "center" }}>
          <Radio name="card-error-kind" checked={kind === k} disabled={disabled} onChange={() => onPick(k)} />
          {v(k)}
        </label>
      ))}
    </div>
  );
}

/** The bulk buttons of a view, over the selected cards. The number is what would be sent. */
export function BulkVerdicts({ cards, verdicts }: { cards: JudgedCard[]; verdicts: Verdicts }) {
  const v = useT(PV);
  const count = (verdict: Verdict) => verdictTargets(cards, verdict, verdicts.sample).length;
  const toVerify = count("verified");
  const toReject = count("rejected");
  return (
    <>
      <Button size="sm" disabled={verdicts.busy || !toVerify} onClick={() => verdicts.judge(cards, "verified", true)}>{v("verifyN", toVerify)}</Button>
      <Button size="sm" variant="danger" disabled={verdicts.busy || !toReject} onClick={() => verdicts.judge(cards, "rejected", true)}>{v("rejectN", toReject)}</Button>
    </>
  );
}

/** AA-1393: one card's status buttons (quality.write or place_cards.review) and, in All cards, its facts editor
 *  (quality.write). */
export function CardActions({ card, verdicts, onFacts }: {
  card: PlaceCard | JudgedCard; verdicts: Verdicts; onFacts?: () => void;
}) {
  const t = useT(PC);
  const full = useCanWrite("quality.write");
  const off = (verdict: Verdict) => verdicts.busy || !verdictTargets([card], verdict, verdicts.sample).length;
  return (
    <div style={{ display: "flex", gap: SPACE.xs }} onClick={(e) => e.stopPropagation()}>
      {verdicts.allowed && <Button size="sm" disabled={off("verified")} onClick={() => verdicts.judge([card], "verified", false)}>{t("verify")}</Button>}
      {verdicts.allowed && <Button size="sm" variant="danger" disabled={off("rejected")} onClick={() => verdicts.judge([card], "rejected", false)}>{t("reject")}</Button>}
      {full && onFacts && <Button size="sm" variant="secondary" onClick={onFacts}>{t("facts")}</Button>}
    </div>
  );
}
