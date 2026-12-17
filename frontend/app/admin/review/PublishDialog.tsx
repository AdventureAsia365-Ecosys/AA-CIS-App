"use client";
// app/admin/review/PublishDialog.tsx
// AA-1376 (S305 UX rework) — the confirm step of the Review Queue workspace: before Publish to Master the reviewer sees
// what changes (each changed day and field, before / after with the removed words struck through and the added ones
// marked, so a word typed by mistake is caught here), ticks the confirmations listed with where each finding sits,
// then publishes. With publishing on a person's confirmation switched off, the step runs the saved draft's checks
// instead. The before side is the version the review is about (the queue row); the after side is the saved draft.

import { Send, ShieldCheck } from "lucide-react";
import {
  Button, Callout, Checkbox, K, Modal, RADIUS, SPACE, Spinner, TYPE, sans, useIsPhone, useT, type Translator,
} from "../../_kit";
import { D, CONFIRM_KEYS } from "./days.messages";
import { FIELD } from "./messages";
import { S } from "./sourceCheck.messages";
import { W } from "./workspace.messages";
import type { Busy } from "./useReviewActions";
import type { ReviewFinding, ReviewWorkspace } from "@/lib/reviewDays";
import type { DayChange, FieldChange, PublishBlock, WordPiece } from "@/lib/reviewWorkspace";

const DIFF_STYLE = {
  del: { background: K.dangerSoft, color: K.ink, textDecoration: "line-through", borderRadius: 3 },
  add: { background: K.successSoft, color: K.ink, borderRadius: 3, boxShadow: `inset 0 -2px 0 ${K.success}` },
} as const;

function Side({ pieces, side, label, empty }: { pieces: WordPiece[]; side: "before" | "after"; label: string; empty?: string }) {
  const keep = pieces.filter((p) => p.kind === "same" || (side === "before" ? p.kind === "del" : p.kind === "add"));
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, marginBottom: SPACE["2xs"] }}>{label}</div>
      <div style={{ fontFamily: sans, fontSize: TYPE.small, lineHeight: 1.7, color: K.body, whiteSpace: "pre-wrap",
        overflowWrap: "anywhere", background: K.bg, border: `1px solid ${K.line}`, borderRadius: RADIUS.md,
        padding: `${SPACE.sm} ${SPACE.md}` }}>
        {keep.length === 0 && empty ? <span style={{ color: K.muted }}>{empty}</span> : keep.map((p, i) =>
          p.kind === "same" ? <span key={i}>{p.text}</span>
            : p.kind === "del" ? <del key={i} style={DIFF_STYLE.del}>{p.text}</del>
              : <ins key={i} style={{ ...DIFF_STYLE.add, textDecoration: "none" }}>{p.text}</ins>)}
      </div>
    </div>
  );
}

function ChangeBlock({ title, pieces, emptyAfter }: { title: string; pieces: WordPiece[]; emptyAfter?: string }) {
  const t = useT(W);
  const phone = useIsPhone();
  return (
    <div style={{ display: "grid", gap: SPACE.xs }}>
      <div style={{ fontSize: TYPE.small, fontWeight: 700, color: K.ink }}>{title}</div>
      <div style={{ display: "grid", gridTemplateColumns: phone ? "minmax(0, 1fr)" : "minmax(0, 1fr) minmax(0, 1fr)", gap: SPACE.sm }}>
        <Side pieces={pieces} side="before" label={t("diffBefore")} />
        <Side pieces={pieces} side="after" label={t("diffAfter")} empty={emptyAfter} />
      </div>
    </div>
  );
}

function Changes({ days, fields }: { days: DayChange[] | null; fields: FieldChange[] }) {
  const t = useT(W);
  const fieldName = useT(FIELD);
  return (
    <section aria-labelledby="rv-diff-h" style={{ display: "grid", gap: SPACE.md }}>
      <div>
        <h3 id="rv-diff-h" style={{ margin: 0, fontSize: TYPE.h3, color: K.ink }}>{t("diffTitle")}</h3>
        <p style={{ margin: `${SPACE["2xs"]} 0 0`, fontSize: TYPE.caption, color: K.muted }}>{t("diffHelp")} {t("diffLegend")}</p>
      </div>
      {days == null ? (
        <p role="status" style={{ margin: 0, fontSize: TYPE.small, color: K.ink, background: K.amberSoft, borderRadius: RADIUS.md,
          padding: `${SPACE.sm} ${SPACE.md}` }}>{t("diffUnavailable")}</p>
      ) : days.length === 0 && fields.length === 0 ? (
        <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{t("diffNone")}</p>
      ) : null}
      {(days ?? []).map((c) => (
        <ChangeBlock key={`d-${c.key}`} title={c.key === "before" ? t("diffBeforeDay1") : c.label} pieces={c.pieces}
          emptyAfter={t("diffDayRemoved")} />
      ))}
      {fields.map((c) => (
        <ChangeBlock key={`f-${c.field}`} pieces={c.pieces}
          title={c.field in FIELD.en ? fieldName(c.field as keyof typeof FIELD.en) : c.field} />
      ))}
    </section>
  );
}

/** Where the findings of one confirm code sit ("Day 2, Day 4", "SEO meta"). */
function places(findings: ReviewFinding[], code: string, dayLabel: (a: number, b: number) => string,
  field: (f: string) => string, days: ReviewWorkspace["days"]): string {
  const out: string[] = [];
  for (const f of findings) {
    if (f.code !== code || f.severity !== "confirm") continue;
    let p: string;
    if (f.field !== "aa_itineraries") p = field(f.field);
    else if (f.day_index != null) {
      const d = days.find((x) => x.index === f.day_index);
      p = d ? dayLabel(d.day, d.last_day) : dayLabel(f.day ?? 0, f.day ?? 0);
    } else p = field("aa_itineraries");
    if (!out.includes(p)) out.push(p);
  }
  return out.join(", ");
}

function ConfirmList({ ws, codes, ticked, onTick }: {
  ws: ReviewWorkspace; codes: string[]; ticked: Set<string>; onTick: (code: string, on: boolean) => void;
}) {
  const t = useT(W);
  const td = useT(D);
  const fieldName = useT(FIELD);
  const field = (f: string) => (f in FIELD.en ? fieldName(f as keyof typeof FIELD.en) : f);
  const label = (c: string) => (c in CONFIRM_KEYS ? td(CONFIRM_KEYS[c as keyof typeof CONFIRM_KEYS]) : c);
  return (
    <fieldset style={{ border: "none", margin: 0, padding: 0, display: "grid", gap: SPACE.sm }}>
      <legend style={{ fontSize: TYPE.h3, fontWeight: 600, color: K.ink, marginBottom: SPACE.sm, padding: 0 }}>{t("confirmTitle")}</legend>
      {codes.map((c) => (
        <div key={c} style={{ display: "grid", gap: SPACE["2xs"] }}>
          <Checkbox checked={ticked.has(c)} onChange={(e) => onTick(c, e.target.checked)} label={label(c)} />
          <span style={{ fontSize: TYPE.caption, color: K.muted, paddingLeft: SPACE.xl }}>
            {t("confirmWhere", places(ws.findings, c, (a, b) => td("dayLabel", a, b), field, ws.days))}
          </span>
        </div>
      ))}
    </fieldset>
  );
}

const DIALOG_BLOCK_KEY = { attestOff: "blockAttestOff", unsaved: "blockUnsaved", noDraft: "blockNoDraft" } as const;

/** The footer line: why Publish to Master is not ready yet, or what it does. */
function dialogReason(ws: ReviewWorkspace, block: PublishBlock, missing: number, t: Translator<typeof W.en>,
  td: Translator<typeof D.en>): string {
  if (block === "confirm") return t("blockConfirm", missing);
  if (block === "mustFix") return t("blockMustFix", ws.findings.filter((f) => f.severity === "block").length);
  return block ? t(DIALOG_BLOCK_KEY[block]) : td("publishHelp");
}

function PublishFooter({ reason, blocked, busy, attest, onClose, onPublish }: {
  reason: string; blocked: boolean; busy: Busy; attest: boolean; onClose: () => void; onPublish: () => void;
}) {
  const t = useT(W);
  const td = useT(D);
  const publishing = busy === "publish";
  return (
    <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap", width: "100%" }}>
      <span id="rv-publish-why" role="status" style={{ flex: "1 1 220px", minWidth: 0, fontSize: TYPE.caption,
        color: blocked ? K.ink : K.muted }}>{reason}</span>
      <Button variant="ghost" onClick={onClose}>{t("cancel")}</Button>
      <Button variant="primary" disabled={busy !== null || blocked} onClick={onPublish} aria-describedby="rv-publish-why">
        {publishing ? <Spinner size={12} color="currentColor" /> : <Send size={12} />}
        {publishing ? td("publishing") : td(attest ? "publish" : "publishChecked")}
      </Button>
    </div>
  );
}

function ChecksStep({ ws, busy, onChecks }: { ws: ReviewWorkspace; busy: Busy; onChecks: (draftId: string) => void }) {
  const t = useT(W);
  const td = useT(D);
  const running = busy === "checks";
  return (
    <section style={{ display: "grid", gap: SPACE.sm }}>
      <h3 style={{ margin: 0, fontSize: TYPE.h3, color: K.ink }}>{t("checksTitle")}</h3>
      <div>
        <Button variant="secondary" disabled={busy !== null || !ws.draft} onClick={() => ws.draft && onChecks(ws.draft.id)}>
          {running ? <Spinner size={12} color="currentColor" /> : <ShieldCheck size={12} />}
          {running ? td("checksRunning") : td("runChecks")}
        </Button>
      </div>
    </section>
  );
}

export function PublishDialog({
  open, onClose, ws, days, fields, codes, ticked, onTick, block, busy, onPublish, onChecks,
}: {
  open: boolean; onClose: () => void; ws: ReviewWorkspace;
  /** null: the before text could not be loaded. */
  days: DayChange[] | null; fields: FieldChange[];
  codes: string[]; ticked: Set<string>; onTick: (code: string, on: boolean) => void;
  block: PublishBlock; busy: Busy; onPublish: () => void; onChecks: (draftId: string) => void;
}) {
  const t = useT(W);
  const td = useT(D);
  const ts = useT(S);
  const attest = ws.human_attest_publish;
  const missing = codes.filter((c) => !ticked.has(c)).length;
  const footer = (
    <PublishFooter reason={dialogReason(ws, block, missing, t, td)} blocked={block !== null} busy={busy} attest={attest}
      onClose={onClose} onPublish={onPublish} />
  );
  return (
    <Modal open={open} onClose={onClose} title={t("dialogTitle")} width={960} pinFooter moreLabel={t("dialogMore")}
      footer={footer} testId="review-publish-dialog">
      <div style={{ display: "grid", gap: SPACE.xl }}>
        <Changes days={days} fields={fields} />
        {(ws.kept?.length ?? 0) > 0 && <Callout tone="info">{ts("publishKept", ws.kept!.length)}</Callout>}
        {attest && codes.length > 0 && <ConfirmList ws={ws} codes={codes} ticked={ticked} onTick={onTick} />}
        {!attest && <ChecksStep ws={ws} busy={busy} onChecks={onChecks} />}
      </div>
    </Modal>
  );
}
