// AA-1404 (S311, tech lead scope change): an elephant-riding policy row is rewording work for the content writer. The
// row shows the detector's matches in the version's page text (server-computed `policyReview.passages`, a little text
// around each, the match marked) and the hint of what to reword (`policyReview.hint`, the setting
// cis.content.review.policy_reword_hint, in the UI language); the review page highlights every match in the full
// text. No model call. Once reworded in an edited copy the row says so (Approve is refused: publish the copy).

import { Badge, K, SPACE, TYPE, useLang, useT } from "../../_kit";
import { M } from "./messages";
import { policyEvidenceText, type PolicyPassage, type PolicyReview, type RewordedCopy } from "./reviewModel";

/** The Reasons cell part of a policy row (AA-1049 badge and hold; AA-1404 the passages of a pending row). */
export function PolicyCell({ pr, pending }: { pr: PolicyReview; pending: boolean }) {
  const t = useT(M);
  const passages = pending ? pr.passages ?? [] : [];
  return (
    <>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs, alignItems: "center" }}
        title={`${t("policyEvidence", policyEvidenceText(pr))}. ${t("policyHint")}`}>
        <Badge tone="warning">{t("policyBadge")}</Badge>
        {pr.held && <Badge tone="danger" dot={false}>{t("policyHeld")}</Badge>}
      </div>
      {passages.length > 0 && <PolicyPassages passages={passages} hint={pr.hint} />}
    </>
  );
}

/** AA-1404: the line of a row reworded in an edited copy (nothing for any other row). */
export function RewordedCopyNote({ rc }: { rc: RewordedCopy | null }) {
  const t = useT(M);
  if (!rc) return null;
  const copy = rc.draft_version_num != null ? `v${rc.draft_version_num}` : "";
  return (
    // A sentence, not a short label: it wraps inside the row at 390 px (it pushed the page sideways, S314 deploy check).
    <span data-testid="review-reworded-copy" title={t("rewordedCopyTitle")} style={{ display: "block", maxWidth: "100%", minWidth: 0 }}>
      <Badge tone="info" dot={false} style={{ whiteSpace: "normal" }}>{t("rewordedCopy", copy)}</Badge>
    </span>
  );
}

export function PolicyPassages({ passages, hint }: { passages: PolicyPassage[]; hint?: Record<string, string> }) {
  const t = useT(M);
  const lang = useLang();
  const line = hint?.[lang] ?? hint?.en;
  return (
    <div data-testid="review-policy-passages"
      style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], maxWidth: 360 }}>
      {passages.map((p, i) => (
        <span key={`${p.field}-${i}`} style={{ fontSize: TYPE.caption, color: K.body, lineHeight: 1.5 }}>
          <span style={{ color: K.muted }}>{t("policyPassageIn", p.label)} </span>
          {p.before}
          <mark style={{ background: K.amberSoft, color: K.ink, borderRadius: 3, padding: `0 ${SPACE["2xs"]}` }}>{p.match}</mark>
          {p.after}
        </span>
      ))}
      {line && <span style={{ fontSize: TYPE.caption, color: K.muted, lineHeight: 1.4 }}>{line}</span>}
    </div>
  );
}
