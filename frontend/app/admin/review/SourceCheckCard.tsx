"use client";
// app/admin/review/SourceCheckCard.tsx — AA-1428: one doubtful sentence of a tour as a card: the sentence (a click
// shows it in the text), what the supplier wrote about it, "Correct, keep it" and "Remove this sentence" (by code, with
// a preview: SentenceCutDialog). Most of these sentences have no
// missing number or name: the card reads well without one. A kept sentence folds to one line with who and when; it is
// never hidden. The computer's doubt is optional work (the blue badge says so): nothing here blocks publishing.

import { Check, FileText, Scissors, Undo2 } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";
import {
  Badge, Button, ChipButton, K, ListButton, RADIUS, SPACE, Spinner, TYPE, sans, useFormat, useIsPhone, useT,
} from "../../_kit";
import { FIELD } from "./messages";
import { C, CP } from "./sentenceCut.messages";
import { S } from "./sourceCheck.messages";
import { useSourceName } from "./SourcePanel";
import type { SourceActions } from "./useSourceAnswers";
import type { ReviewFinding, ReviewWorkspace, SourceCheck, SourcePassage } from "@/lib/reviewDays";
import { sameSentence } from "@/lib/sourceCheck";

const LABEL = { fontSize: TYPE.caption, fontWeight: 600, color: K.muted, margin: 0 } as const;
const TEXT = {
  fontFamily: sans, fontSize: TYPE.small, lineHeight: 1.6, color: K.body, margin: 0, whiteSpace: "pre-wrap",
  overflowWrap: "anywhere",
} as const;
const NOTE = { fontSize: TYPE.caption, color: K.muted, margin: 0, lineHeight: 1.5 } as const;

/** "Day 5" or "Summary": where a sentence of the tour stands. */
function usePlaceName() {
  const t = useT(S);
  const field = useT(FIELD);
  return (f: ReviewFinding): string => {
    if (f.field === "aa_itineraries" && f.day != null) return t("day", f.day);
    return f.field in FIELD.en ? field(f.field as keyof typeof FIELD.en) : f.field;
  };
}

/** The strongest reason in plain words, with who said it when a person did. */
function useReason() {
  const t = useT(S);
  const { formatDate } = useFormat();
  return (check: SourceCheck): string => {
    const code = check.codes[0];
    if (code === "MARKED_UNSUPPORTED") {
      const a = check.answer;
      return a?.by_name ? t("markedBy", a.by_name, formatDate(a.at)) : t("marked");
    }
    return code === "CLAIM_UNCERTAIN" ? t("unsure") : t("notFound");
  };
}

/** Takes the focus once when the card of the sentence answered last changes shape (its old button is gone). */
function useTakeFocus(take: boolean) {
  const ref = useRef<HTMLDivElement>(null);
  const first = useRef(take);
  useEffect(() => {
    if (first.current) ref.current?.focus({ preventScroll: true });
  }, []);
  return ref;
}

function Quote({ passage, children }: { passage: SourcePassage; children: ReactNode }) {
  return (
    <div style={{ display: "grid", gap: SPACE["2xs"] }}>
      <p style={NOTE}>{children}</p>
      <blockquote style={{ ...TEXT, borderLeft: `3px solid ${K.line}`, paddingLeft: SPACE.sm, maxHeight: 220,
        overflowY: "auto" }} tabIndex={passage.whole ? 0 : undefined}>
        {passage.text}
      </blockquote>
    </div>
  );
}

function Supplier({ check, openSource }: { check: SourceCheck; openSource: SourceActions["openSource"] }) {
  const t = useT(S);
  const name = useSourceName();
  const { passage, elsewhere } = check;
  const where = [...new Set(check.compared.map(name))].join(", ");
  return (
    <div style={{ display: "grid", gap: SPACE.sm, alignContent: "start", minWidth: 0 }}>
      <p style={LABEL}>{t("supplier")}{passage && ` · ${t("field", name(passage))}`}</p>
      {passage
        ? <Quote passage={passage}>{passage.whole ? t("wholePart") : t("closest")}</Quote>
        : <p style={TEXT}>{t("noPassage", where)}</p>}
      {elsewhere?.day != null && <Quote passage={elsewhere}>{t("elsewhere", elsewhere.day)}</Quote>}
      <div>
        <Button variant="ghost" size="sm" onClick={() => openSource((elsewhere ?? passage)?.at ?? null)}>
          <FileText size={12} aria-hidden /> {t("showAll")}
        </Button>
      </div>
    </div>
  );
}

function Sentence({ check, title, onSelect }: { check: SourceCheck; title: string; onSelect: () => void }) {
  const t = useT(S);
  return (
    <div style={{ display: "grid", gap: SPACE.sm, alignContent: "start", minWidth: 0 }}>
      <p style={LABEL}>{t("sentence")}</p>
      <ListButton onClick={onSelect} title={title} style={{ alignItems: "flex-start" }}>
        <span style={{ ...TEXT, color: K.ink }}>{check.sentence}</span>
      </ListButton>
      {check.missing.length > 0 && (
        <p style={{ ...NOTE, color: K.ink, fontWeight: 600 }}>{t("missing", check.missing.join(", "))}</p>
      )}
    </div>
  );
}

/** "Correct, keep it", or why it cannot be stored. */
function Keep({ check, source, wide }: { check: SourceCheck; source: SourceActions; wide: React.CSSProperties | undefined }) {
  const t = useT(S);
  const hintId = useId();
  if (!source.canAnswer) return null;
  if (check.blocked || !check.subject_key) return <p style={{ ...NOTE, flex: "1 1 240px" }}>{t("notLogged")}</p>;
  const key = check.subject_key;
  const busy = source.busy === key;
  return (
    <>
      <Button variant="secondary" disabled={source.busy !== null} aria-describedby={hintId}
        onClick={() => source.answer(key, { kept: true })} style={wide}>
        {busy ? <Spinner size={12} color="currentColor" /> : <Check size={13} aria-hidden />}
        {busy ? t("saving") : t("keep")}
      </Button>
      <p id={hintId} style={{ ...NOTE, order: 1, flex: "1 1 100%" }}>{t("keepHint")}</p>
    </>
  );
}

/** "Remove this sentence"; when code cannot cut it, the reason and the way to edit it by hand. */
function Remove({ f, source, wide, onSelect }: {
  f: ReviewFinding; source: SourceActions; wide: React.CSSProperties | undefined; onSelect: () => void;
}) {
  const t = useT(C);
  const why = useT(CP);
  const whyId = useId();
  const problem = f.check!.cut_problem;
  if (!source.canRemove) return null;
  return (
    <>
      <Button variant="ghost" disabled={!!problem} aria-describedby={problem ? whyId : undefined} style={wide}
        onClick={() => source.onRemove(f)}><Scissors size={13} aria-hidden /> {t("remove")}</Button>
      {problem && <Button variant="ghost" onClick={onSelect} style={wide}>{t("byHand")}</Button>}
      {problem && <p id={whyId} style={{ ...NOTE, order: 2, flex: "1 1 100%" }}>{why(problem)}</p>}
    </>
  );
}

/** What the person can do about the sentence, or why it is not answered here. */
function Answer({ f, gone, source, onSelect }: {
  f: ReviewFinding; gone: boolean; source: SourceActions; onSelect: () => void;
}) {
  const t = useT(S);
  const phone = useIsPhone();
  if (gone) return <p style={NOTE}>{t("edited")}</p>;
  const wide = phone ? { width: "100%", minHeight: 44 } : undefined;
  const riding = f.check!.blocked === "policy";
  return (
    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm }}>
      {riding ? (
        <>
          <p style={NOTE}>{t("policy")}</p>
          <Button variant="secondary" size="sm" onClick={() => source.goToRiding(f)}>{t("policyGo")}</Button>
        </>
      ) : (
        <>
          <Keep check={f.check!} source={source} wide={wide} />
          <Remove f={f} source={source} wide={wide} onSelect={onSelect} />
        </>
      )}
    </div>
  );
}

export function SourceCheckCard({ f, active, gone, selectTitle, source, onSelect }: {
  f: ReviewFinding; active: boolean; gone: boolean; selectTitle: string; source: SourceActions; onSelect: () => void;
}) {
  const t = useT(S);
  const reason = useReason();
  const { formatDate } = useFormat();
  const check = f.check!;
  const ref = useTakeFocus(source.last !== null && source.last === check.subject_key);
  const a = check.answer;
  return (
    <div ref={ref} tabIndex={-1} role="group" aria-label={`${t("badge")}: ${check.sentence}`} data-testid="source-check-card"
      style={{ border: `1px solid ${active ? K.info : K.line}`, boxShadow: active ? `0 0 0 1px ${K.info}` : undefined,
        borderRadius: RADIUS.md, background: K.card, padding: SPACE.md, display: "grid", gap: SPACE.md, minWidth: 0 }}>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: `${SPACE["2xs"]} ${SPACE.sm}` }}>
        <Badge tone="info">{t("badge")}</Badge>
        <span style={{ fontSize: TYPE.small, color: K.ink }}>{reason(check)}</span>
      </div>
      {check.asked_again && a && (
        <p style={{ ...NOTE, color: K.ink }}>{t("again", a.by_name ?? t("someone"), formatDate(a.at))}</p>
      )}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 240px), 1fr))", gap: SPACE.lg }}>
        <Sentence check={check} title={selectTitle} onSelect={onSelect} />
        <Supplier check={check} openSource={source.openSource} />
      </div>
      <Answer f={f} gone={gone} source={source} onSelect={onSelect} />
    </div>
  );
}

const BASES = [["in_source", "inSource"], ["background", "background"]] as const;

/** The optional "where does it come from": two chips, a second press takes the choice back. */
function Basis({ check, source }: { check: SourceCheck; source: SourceActions }) {
  const t = useT(S);
  const now = check.answer?.basis ?? null;
  const key = check.subject_key!;
  return (
    <div role="group" aria-label={t("basisAsk")} style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm }}>
      <span style={NOTE}>{t("basisAsk")}</span>
      {BASES.map(([value, label]) => (
        <ChipButton key={value} size="sm" selected={now === value} disabled={source.busy !== null}
          onClick={() => source.answer(key, { kept: true, basis: now === value ? null : value })}>{t(label)}</ChipButton>
      ))}
      <span style={NOTE}>{t("backgroundHint")}</span>
    </div>
  );
}

/** The same words on another day are another question: asked one by one, never kept along. */
function Also({ ws, f, source }: { ws: ReviewWorkspace; f: ReviewFinding; source: SourceActions }) {
  const t = useT(S);
  const place = usePlaceName();
  return (
    <>
      {sameSentence(ws, f).map((other) => (
        <div key={other.check!.subject_key} style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm }}>
          <p style={NOTE}>{t("alsoOne", place(other))}</p>
          <Button variant="ghost" size="sm" disabled={source.busy !== null}
            onClick={() => source.answer(other.check!.subject_key!, { kept: true })}>{t("alsoKeep", place(other))}</Button>
        </div>
      ))}
    </>
  );
}

function KeptRow({ ws, f, source }: { ws: ReviewWorkspace; f: ReviewFinding; source: SourceActions }) {
  const t = useT(S);
  const { formatDate } = useFormat();
  const check = f.check!;
  const a = check.answer!;
  const ref = useTakeFocus(source.last === check.subject_key);
  return (
    <div ref={ref} tabIndex={-1} role="group" aria-label={t("keptAria", check.sentence)} data-testid="source-kept-row"
      style={{ borderLeft: `3px solid ${K.success}`, background: K.bg, borderRadius: RADIUS.sm,
        padding: `${SPACE.sm} ${SPACE.md}`, display: "grid", gap: SPACE.xs, minWidth: 0 }}>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm }}>
        <Check size={13} color={K.success} aria-hidden />
        <span style={{ fontSize: TYPE.small, color: K.ink, fontWeight: 600 }}>
          {t("keptBy", a.by_name ?? t("someone"), formatDate(a.at))}
        </span>
        {source.canAnswer && (
          <Button variant="ghost" size="sm" disabled={source.busy !== null}
            onClick={() => source.answer(check.subject_key!, { kept: false })}><Undo2 size={12} aria-hidden /> {t("undo")}</Button>
        )}
      </div>
      <p style={TEXT}>{check.sentence}</p>
      {source.canAnswer && <Basis check={check} source={source} />}
      {source.canAnswer && <Also ws={ws} f={f} source={source} />}
    </div>
  );
}

/** The kept sentences of one field or day, under its open cards. */
export function KeptRows({ ws, list, source }: { ws: ReviewWorkspace; list: ReviewFinding[]; source: SourceActions }) {
  if (!list.length) return null;
  return (
    <div style={{ display: "grid", gap: SPACE.xs, marginTop: SPACE.sm }}>
      {list.map((f) => <KeptRow key={`${f.check!.subject_key}:${f.day_index}:${f.item}:${f.start}`} ws={ws} f={f} source={source} />)}
    </div>
  );
}
