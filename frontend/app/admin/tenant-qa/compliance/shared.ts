// app/admin/tenant-qa/compliance/shared.ts — the shapes of GET /admin/tenant-qa/compliance and the sentence that says
// what happens to a flag.

import { useFormat, useT } from "../../../_kit";
import { COMPLIANCE } from "./messages";

export type FlagKind = "subject_gate" | "tour_retired";
type Resolution = "passed" | "released" | "restored" | "unpublished" | "drafted" | "superseded";

export interface FlagRow {
  flag_id: string;
  tenant_name: string | null;
  kind: FlagKind;
  stage: "write" | "publish" | "retirement";
  tour_name: string | null;
  channel: string | null;
  external_url: string | null;
  codes: string[];
  detail: {
    refused_links?: string[]; draft_error?: string; release_reason?: string; content_sha256?: string;
    [k: string]: unknown;
  };
  tenant_message: string;
  action: "none" | "draft_after_notice" | "notice_only";
  draft_due_at: string | null;
  state: "open" | "resolved";
  resolution: Resolution | null;
  resolved_at: string | null;
  resolved_by: string | null;
  /** The staff member's name; null for the system or a staff id the directory does not know. */
  resolved_by_name?: string | null;
  created_at: string | null;
  piece_title: string | null;
}

export interface FlagList { data: FlagRow[]; total: number; open_counts: Record<FlagKind, number> }

/** What happens (or happened) to the flagged piece. */
export function useOutcome(): (r: FlagRow) => string {
  const t = useT(COMPLIANCE);
  const { formatDate } = useFormat();
  return (r) => {
    if (r.state === "resolved" && r.resolution) return t("resolvedAs", t(`resolution_${r.resolution}`));
    if (r.kind === "subject_gate") return t("actionHeld");
    if (r.action === "draft_after_notice" && r.draft_due_at) return t("actionDraft", formatDate(r.draft_due_at));
    return t("actionNotice");
  };
}
