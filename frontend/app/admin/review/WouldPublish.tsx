"use client";
// app/admin/review/WouldPublish.tsx — AA-1410 follow-up (S312). With the auto-publish switch in shadow, a held S1 run
// that passed every check is marked "would have published" by the API (`would_publish` on the row, the same
// expression as Today's "Decided for you" and the batch approve: services/content_generation/s1_custom_role_auto
// would_publish_sql). The Review Queue shows a badge, a filter (?would_publish=1, Today's link) and, for a person who
// may approve, "Approve N" on the ticked rows that would have published (shown only when there is one) (POST /admin/review-queue/approve-batch: one
// approve per row, the same checks as Approve; a refused row says why on its own page).

import { useMutation } from "@tanstack/react-query";
import { CheckCircle } from "lucide-react";
import type { CSSProperties } from "react";
import { Badge, Button, Select, useT, type useToast } from "../../_kit";
import { approveReviewBatch } from "./reviewApi";
import { WP } from "./wouldPublish.messages";

/** The badge in the Reasons cell (nothing on any other row). */
export function WouldPublishBadge({ on }: { on: boolean }) {
  const t = useT(WP);
  if (!on) return null;
  return <span title={t("badgeTitle")} data-testid="review-would-publish"><Badge tone="success">{t("badge")}</Badge></span>;
}

/** The toolbar filter: every row, or only the rows that would have published (the facet count). */
export function WouldPublishFilter({ on, facets, onChange, selectStyle }: {
  on: boolean; facets: { would_publish?: number } | undefined; onChange: (on: boolean) => void;
  selectStyle: CSSProperties;
}) {
  const t = useT(WP);
  const count = facets?.would_publish ?? 0;
  if (!on && count === 0) return null;
  return (
    <Select value={on ? "1" : "all"} onChange={(e) => onChange(e.target.value === "1")} style={selectStyle}
      aria-label={t("filterAria")}>
      <option value="all">{t("filterAll")}</option>
      <option value="1">{t("filterOn", count)}</option>
    </Select>
  );
}

/** The bulk action: approve the ticked rows that would have published. Hidden for a role whose approval goes to
 *  someone else (the API refuses the batch for it anyway), and hidden while none of the ticked rows would have
 *  published, so a selection for Assign or Regenerate keeps its short bulk bar (the kit bar does not wrap at 390). */
export function ApproveWouldPublish({ rows, hidden, toast, onDone }: {
  rows: { id: string; wouldPublish: boolean }[]; hidden: boolean; toast: ReturnType<typeof useToast>;
  onDone: () => void;
}) {
  const t = useT(WP);
  const ids = rows.filter((r) => r.wouldPublish).map((r) => r.id);
  const m = useMutation({
    mutationFn: () => approveReviewBatch(ids),
    onSuccess: (r) => {
      const notLive = r.not_live ?? 0;
      if (r.approved > notLive) toast.success(t("approved", r.approved - notLive));
      if (notLive > 0) toast.error(t("notLive", notLive));
      if (r.refused > 0) toast.info(t("refused", r.refused));
      onDone();
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : t("failed")),
  });
  if (hidden || ids.length === 0) return null;
  return (
    <Button variant="primary" size="sm" disabled={m.isPending} title={t("approveTitle", ids.length)}
      aria-label={t("approveTitle", ids.length)} onClick={() => m.mutate()} testId="review-approve-would-publish">
      <CheckCircle size={12} /> {t("approveSelected", ids.length)}
    </Button>
  );
}
