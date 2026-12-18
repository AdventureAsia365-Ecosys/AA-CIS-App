"use client";
// app/admin/review/SentenceCutDialog.tsx — AA-1428: the preview of "Remove this sentence": before / after of every text
// that changes, the next sentence that may be about the one that goes, the other places with the same sentence, number
// or name (a copy is ticked, anything else never), and the fields to read again, because the search finds words and not
// meaning: their text opens inside the preview, so no tick is lost. "Put into the text" changes the page only; nothing is
// saved here.

import { AlertTriangle } from "lucide-react";
import { useState } from "react";
import {
  Button, Callout, Checkbox, ChipButton, K, Modal, SPACE, Spinner, TYPE, useT,
} from "../../_kit";
import { ChangeBlock } from "./ChangeBlock";
import { D } from "./days.messages";
import { FIELD } from "./messages";
import { C, CP, CS } from "./sentenceCut.messages";
import type { SentenceCut } from "./useSentenceCut";
import { wordDiff } from "@/lib/reviewWorkspace";
import { askedFor, asksTwice, footerState, textWithCuts, type CutChange, type CutPlace, type CutPlan, type CutResult } from "@/lib/sentenceCut";

const NOTE = { fontSize: TYPE.caption, color: K.muted, margin: 0, lineHeight: 1.5 } as const;
/** The fields a person reads again after a cut: the source check never reads the last two. */
const REREAD = ["aa_summary", "aa_highlights", "seo_meta", "mobile_card_text"] as const;

/** "Day 5", "Title of Day 5", "Before Day 1", "Summary": the name of a text box. */
export function useBoxName() {
  const t = useT(C);
  const td = useT(D);
  const field = useT(FIELD);
  return (p: Pick<CutPlace, "field" | "day" | "part">): string => {
    if (p.field === "aa_itineraries" && p.part !== "all") {
      if (p.day == null) return t("beforeDay1");
      const day = td("dayLabel", p.day, p.day);
      return p.part === "heading" ? t("titleOf", day) : day;
    }
    return p.field in FIELD.en ? field(p.field as keyof typeof FIELD.en) : p.field;
  };
}

function useSensitive() {
  const s = useT(CS);
  return (codes: string[]) => codes.filter((c) => c in CS.en).map((c) => s(c as keyof typeof CS.en)).join(", ");
}

function Results({ plan }: { plan: CutPlan }) {
  const t = useT(C);
  const name = useBoxName();
  if (!plan.results.length) return null;
  return (
    <section aria-labelledby="rv-cut-after" style={{ display: "grid", gap: SPACE.md }}>
      <h3 id="rv-cut-after" style={{ margin: 0, fontSize: TYPE.h3, color: K.ink }}>{t("after")}</h3>
      {plan.results.map((r) => (
        <div key={[r.field, r.day_index, r.item].join(":")} style={{ display: "grid", gap: SPACE.sm }}>
          <ChangeBlock title={name(r)} pieces={wordDiff(r.before, r.after)} emptyAfter={t("removedItem")} />
          {r.half.map((s) => <Callout key={s} tone="warning">{t("half", s)}</Callout>)}
          {r.leaning.map((l) => <Callout key={l.start} tone="warning">{t("leaning", l.text)}</Callout>)}
        </div>
      ))}
    </section>
  );
}

function Other({ c, ticked, byHand, onTick, onHand }: {
  c: CutChange; ticked: boolean; byHand: boolean; onTick: (on: boolean) => void; onHand: () => void;
}) {
  const t = useT(C);
  const problem = useT(CP);
  const about = useSensitive();
  const where = useBoxName()(c);
  return (
    <li style={{ display: "grid", gap: SPACE.xs, borderTop: `1px solid ${K.line}`, paddingTop: SPACE.sm }}>
      <p style={NOTE}>
        <strong style={{ color: K.ink }}>{where}</strong> · {c.match === "same" ? t("same") : t("fact", c.shared.join(", "))}
      </p>
      <p style={{ margin: 0, fontSize: TYPE.small, color: K.body, lineHeight: 1.6, overflowWrap: "anywhere" }}>{c.old}</p>
      {c.sensitive.length > 0 && <p style={{ ...NOTE, color: K.ink }}>{t("sensitive", about(c.sensitive))}</p>}
      {c.problem && <p style={NOTE}>{problem(c.problem)}</p>}
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.md }}>
        <Checkbox checked={ticked} disabled={c.problem !== null} label={t("cutHere", where)}
          onChange={(e) => onTick(e.target.checked)} />
        {!ticked && <ChipButton size="sm" selected={byHand} onClick={onHand}>{t("handHere", where)}</ChipButton>}
      </div>
    </li>
  );
}

/** The fields to read again, opened in place with the ticked cuts in them: leaving the preview would lose the ticks. */
function Reread({ fields, results }: { fields: Record<string, unknown>; results: CutResult[] }) {
  const t = useT(C);
  const field = useT(FIELD);
  const texts = REREAD.map((f) => [f, textWithCuts(fields, results, f)] as const).filter(([, text]) => text.trim());
  if (!texts.length) return null;
  return (
    <div style={{ display: "grid", gap: SPACE.xs }}>
      <p style={{ margin: 0, fontSize: TYPE.small, color: K.ink }}>{t("reread")}</p>
      {texts.map(([f, text]) => (
        <details key={f}>
          <summary style={{ cursor: "pointer", fontSize: TYPE.small, fontWeight: 600, color: K.ink, padding: `${SPACE.xs} 0` }}>{field(f)}</summary>
          <p style={{ margin: 0, padding: `${SPACE.xs} ${SPACE.md}`, fontSize: TYPE.small, lineHeight: 1.6, color: K.body,
            whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{text}</p>
        </details>
      ))}
    </div>
  );
}

function Others({ plan, fields, ticked, byHand, onTick, onHand }: {
  plan: CutPlan; fields: Record<string, unknown>; ticked: string[]; byHand: Set<string>;
  onTick: (id: string, on: boolean) => void; onHand: (id: string) => void;
}) {
  const t = useT(C);
  const { known, results } = plan;
  const list = plan.changes.slice(1);
  return (
    <section aria-labelledby="rv-cut-others" style={{ display: "grid", gap: SPACE.sm }}>
      <h3 id="rv-cut-others" style={{ margin: 0, fontSize: TYPE.h3, color: K.ink }}>{t("others")}</h3>
      {list.length === 0 && <p style={{ margin: 0, fontSize: TYPE.small, color: K.ink }}>{t("othersNone")}</p>}
      {known.length > 0 && <p style={{ margin: 0, fontSize: TYPE.small, color: K.ink }}>{t("known", known.join(", "))}</p>}
      {list.some((c) => c.match === "fact") && <p style={NOTE}>{t("factHelp")}</p>}
      {list.length > 0 && (
        <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: SPACE.sm }}>
          {list.map((c) => <Other key={c.id} c={c} ticked={ticked.includes(c.id)} byHand={byHand.has(c.id)} onTick={(on) => onTick(c.id, on)}
            onHand={() => onHand(c.id)} />)}
        </ul>
      )}
      <Reread fields={fields} results={results} />
    </section>
  );
}

/** The sentence itself: why it cannot go, or the second question about a text a traveller may need (this sentence or
 * any other ticked one). */
function Target({ plan, sure, onSure }: { plan: CutPlan; sure: boolean; onSure: (on: boolean) => void }) {
  const t = useT(C);
  const problem = useT(CP);
  const about = useSensitive();
  const c = plan.changes[0];
  if (c.problem) return <Callout tone="warning">{problem(c.problem)}</Callout>;
  if (!asksTwice(plan)) return null;
  const codes = [...new Set(plan.changes.filter((x) => x.ticked).flatMap((x) => x.sensitive))];
  return (
    <Callout tone="warning" title={t(codes.every((x) => c.sensitive.includes(x)) ? "sensitive" : "sensitiveTicked", about(codes))}>
      <Checkbox checked={sure} onChange={(e) => onSure(e.target.checked)} label={t("sensitiveOk")} />
    </Callout>
  );
}

function flipped(s: Set<string>, id: string): Set<string> {
  const next = new Set(s);
  if (!next.delete(id)) next.add(id);
  return next;
}

/** Why "Put into the text" is not ready, or how many sentences go. */
function useFooterLine(plan: CutPlan | undefined, sure: boolean): { line: string; ready: boolean } {
  const t = useT(C);
  const problem = useT(CP);
  if (!plan) return { line: "", ready: false };
  const { kind, n } = footerState(plan, sure);
  if (kind === "blocked") return { line: problem(plan.changes[0].problem!), ready: false };
  if (kind === "nothing") return { line: t("nothing"), ready: false };
  return kind === "confirm" ? { line: t("confirmFirst"), ready: false } : { line: t("applyCount", n), ready: true };
}

function Body({ cut }: { cut: SentenceCut }) {
  const t = useT(C);
  const [byHand, setByHand] = useState<Set<string>>(new Set());
  // the "yes" to the second question, for the set of ticked sensitive sentences it was given for
  const [sureFor, setSureFor] = useState<string | null>(null);
  const { data: plan, isError, isFetching } = cut.plan;
  const asked = plan ? askedFor(plan) : "";
  const sure = sureFor === asked;
  const { line, ready } = useFooterLine(plan, sure);
  const footer = (
    <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap", width: "100%" }}>
      <span id="rv-cut-why" role="status" style={{ flex: "1 1 200px", minWidth: 0, fontSize: TYPE.caption, color: K.ink }}>{line}</span>
      <Button variant="ghost" onClick={cut.close}>{t("cancel")}</Button>
      <Button variant="primary" disabled={!ready || isFetching} onClick={() => cut.apply(byHand)} aria-describedby="rv-cut-why">
        {t("apply")}
      </Button>
    </div>
  );
  return (
    <Modal open onClose={cut.close} title={t("title")} width={880} pinFooter initialFocus footer={footer} testId="sentence-cut-dialog">
      <div style={{ display: "grid", gap: SPACE.xl }}>
        <p style={NOTE}>{t("help")}</p>
        {isError && <Callout tone="danger" role="alert">{t("loadFailed")}</Callout>}
        {!plan && !isError && (
          <p role="status" style={{ ...NOTE, display: "flex", gap: SPACE.sm, alignItems: "center" }}><Spinner size={14} /> {t("loading")}</p>
        )}
        {plan && !isError && (
          <>
            <Target plan={plan} sure={sure} onSure={(on) => setSureFor(on ? asked : null)} />
            <Results plan={plan} />
            <Others plan={plan} fields={cut.fields} ticked={cut.ticked} byHand={byHand} onTick={cut.tick}
              onHand={(id) => setByHand((s) => flipped(s, id))} />
          </>
        )}
      </div>
    </Modal>
  );
}

export function SentenceCutDialog({ cut }: { cut: SentenceCut }) {
  return cut.asking ? <Body cut={cut} /> : null;
}

/** After "Put into the text": not saved yet, Undo, and what every removal so far left to edit by hand. It takes the focus
 * when a removal comes or goes. */
export function CutBanner({ cut }: { cut: SentenceCut }) {
  const t = useT(C);
  const name = useBoxName();
  const { removed, todo } = cut;
  if (!removed) return null;
  return (
    <div ref={focusOnce} tabIndex={-1} key={removed}>
      <Callout tone="warning" role="status" title={t("applied", removed)} testId="sentence-cut-banner"
        actions={<Button variant="secondary" size="sm" onClick={cut.undo}>{t("undo")}</Button>}>
        {t("appliedNote")}
        {todo.length > 0 && (
          <span style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm, marginTop: SPACE.xs }}>
            <AlertTriangle size={13} aria-hidden /> {t("todo")}
            {todo.map((x, i) => (
              <Button key={i} variant="ghost" size="sm" title={x.words} onClick={() => cut.goTo(x.place, x.words)}>{name(x.place)}</Button>
            ))}
          </span>
        )}
      </Callout>
    </div>
  );
}

function focusOnce(el: HTMLDivElement | null) {
  el?.focus();
}
