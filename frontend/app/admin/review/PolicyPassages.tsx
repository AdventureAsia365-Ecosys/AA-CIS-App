// AA-1404 (S311, tech lead scope change): an elephant-riding policy row is rewording work for the content writer. The
// row shows the detector's matches in the version's page text (server-computed `policyReview.passages`, a little text
// around each, the match marked) and a short plain hint of what to reword; the review page highlights every match in
// the full text. No model call.

import { Badge, K, SPACE, TYPE, useT } from "../../_kit";
import { M } from "./messages";
import { policyEvidenceText, type PolicyPassage, type PolicyReview } from "./reviewModel";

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
      {passages.length > 0 && <PolicyPassages passages={passages} />}
    </>
  );
}

export function PolicyPassages({ passages }: { passages: PolicyPassage[] }) {
  const t = useT(M);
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
      <span style={{ fontSize: TYPE.caption, color: K.muted, lineHeight: 1.4 }}>{t("policyRewordHint")}</span>
    </div>
  );
}
