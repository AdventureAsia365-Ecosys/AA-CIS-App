"use client";
// app/admin/review/ClaimChecks.tsx
// AA-845 — "Source check" for one review row: every grounded sentence of the version (subtitle,
// summary, highlights, itinerary) with the automated source check's confidence (Jev
// a1_claim_supported). A reviewer marks a sentence the source does not support; that one mark is the
// ground truth the check is calibrated on. Approving the version never undoes a mark, and rejecting
// the version labels nothing (a reject judges the whole version, not each sentence).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldAlert, Undo2 } from "lucide-react";
import { useState } from "react";
import { K, Button, Badge, Spinner, useT, type Tone, type Translator, SPACE, TYPE } from "../../_kit";
import { FIELD, M } from "./messages";
import { fetchReviewClaims, type ReviewClaim } from "./reviewApi";
import type { SourceActions } from "./useSourceAnswers";

type T = Translator<typeof M.en>;

function verdictBadge(c: ReviewClaim, t: T): { tone: Tone; text: string } {
  const v = c.verdict;
  if (!v) return { tone: "neutral", text: t("notChecked") };
  const p = v.probability == null ? "" : ` ${Math.round(v.probability * 100)}%`;
  if (v.zone === "accept") return { tone: "success", text: t("supported", p) };
  if (v.zone === "reject") return { tone: "danger", text: t("notSupported", p) };
  if (v.zone === "grey") return { tone: "warning", text: t("unsure", p) };
  return { tone: "neutral", text: v.zone };
}

function fieldName(c: ReviewClaim, t: T, field: Translator<typeof FIELD.en>): string {
  const k = `aa_${c.field}`;
  const base = k in FIELD.en ? field(k as keyof typeof FIELD.en) : c.field;
  return c.day != null ? t("day", base, c.day) : base;
}

/** The reviewer's own answer about the sentence, when there is one. */
function AnswerBadge({ c, t }: { c: ReviewClaim; t: T }) {
  if (c.marked_unsupported) return <Badge tone="danger" dot={false}>{t("markedUnsupported")}</Badge>;
  return c.kept ? <Badge tone="success" dot={false}>{t("keptAnswer")}</Badge> : null;
}

export function ClaimChecks({ reviewId, canLabel, onAnswer }: {
  reviewId: string; canLabel: boolean;
  /** AA-1428: stores the answer and shows it on the sentence's card too; asks before it replaces another person's. */
  onAnswer: SourceActions["answer"];
}) {
  const qc = useQueryClient();
  const t = useT(M);
  const fieldT = useT(FIELD);
  const [showAll, setShowAll] = useState(false);
  const key = ["review-claims", reviewId];
  const { data, isLoading, isError, error } = useQuery({
    queryKey: key,
    queryFn: () => fetchReviewClaims(reviewId),
    staleTime: 30_000,
  });
  const label = useMutation({
    mutationFn: (v: { subjectKey: string; unsupported: boolean }) =>
      onAnswer([v.subjectKey], { unsupported: v.unsupported }),
    onSettled: () => qc.invalidateQueries({ queryKey: key }),
  });

  const claims = data?.claims ?? [];
  // Sentences the check already calls supported are hidden by default; the reviewer's attention
  // belongs on the unsure / not-supported ones (and anything already marked).
  const visible = showAll
    ? claims
    : claims.filter((c) => c.marked_unsupported || !c.verdict || c.verdict.zone !== "accept");
  const ordered = [...visible].sort(
    (a, b) => (a.verdict?.probability ?? 2) - (b.verdict?.probability ?? 2),
  );

  return (
    <section
      aria-label={t("sourceCheck")}
      style={{ border: `1px solid ${K.line}`, borderRadius: 8, background: K.card, padding: `${SPACE.md} ${SPACE.md}`, marginBottom: SPACE.lg }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap", marginBottom: SPACE.xs }}>
        <ShieldAlert size={14} color={K.ink} />
        <strong style={{ fontSize: TYPE.small, color: K.ink }}>{t("sourceCheck")}</strong>
        {data && (
          <span style={{ fontSize: TYPE.caption, color: K.muted }}>
            {t("checkedCount", data.with_verdict, claims.length, data.marked_unsupported)}
          </span>
        )}
        <div style={{ flex: 1 }} />
        {claims.length > 0 && (
          <Button variant="ghost" size="sm" onClick={() => setShowAll((s) => !s)}>
            {showAll ? t("hideSupported") : t("showAll", claims.length)}
          </Button>
        )}
      </div>
      <p style={{ fontSize: TYPE.caption, color: K.muted, margin: `0 0 ${SPACE.sm}`, lineHeight: 1.5 }}>
        {t("sourceHelp")}
      </p>

      {isLoading && (
        <div style={{ fontSize: TYPE.caption, color: K.muted, display: "flex", gap: SPACE.xs, alignItems: "center" }}>
          <Spinner size={12} color="currentColor" /> {t("loadingSentences")}
        </div>
      )}
      {isError && (
        <div style={{ fontSize: TYPE.caption, color: K.danger }}>
          {error instanceof Error ? error.message : t("sourceLoadFailed")}
        </div>
      )}
      {data && ordered.length === 0 && (
        <div style={{ fontSize: TYPE.caption, color: K.muted }}>
          {claims.length === 0 ? t("noSentences") : t("allSupported")}
        </div>
      )}

      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: SPACE.sm }}>
        {ordered.map((c) => {
          const b = verdictBadge(c, t);
          const busy = label.isPending && label.variables?.subjectKey === c.subject_key;
          const noVerdict = !c.verdict;
          return (
            <li
              key={c.subject_key}
              style={{
                display: "flex",
                gap: SPACE.sm,
                alignItems: "flex-start",
                flexWrap: "wrap",
                padding: `${SPACE.sm} ${SPACE.sm}`,
                borderRadius: 6,
                border: `1px solid ${c.marked_unsupported ? K.dangerBorder : K.line}`,
                background: c.marked_unsupported ? K.dangerSoft : K.bg,
              }}
            >
              <div style={{ flex: "1 1 260px", minWidth: 0 }}>
                <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap", marginBottom: SPACE.xs }}>
                  <span style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.08em", color: K.muted }}>
                    {fieldName(c, t, fieldT)}
                  </span>
                  <Badge tone={b.tone}>{b.text}</Badge>
                  <AnswerBadge c={c} t={t} />
                </div>
                <div style={{ fontSize: TYPE.small, color: K.body, lineHeight: 1.55, overflowWrap: "anywhere" }}>{c.sentence}</div>
              </div>
              {canLabel && (
                <div style={{ flex: "0 0 auto" }}>
                  {c.marked_unsupported ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={busy}
                      onClick={() => label.mutate({ subjectKey: c.subject_key, unsupported: false })}
                    >
                      {busy ? <Spinner size={12} color="currentColor" /> : <Undo2 size={12} />} {t("undo")}
                    </Button>
                  ) : (
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={busy || noVerdict}
                      title={noVerdict ? t("changedAfter") : undefined}
                      onClick={() => label.mutate({ subjectKey: c.subject_key, unsupported: true })}
                    >
                      {busy ? <Spinner size={12} color="currentColor" /> : <ShieldAlert size={12} />} {t("markUnsupported")}
                    </Button>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
