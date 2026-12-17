"use client";
// app/admin/s1-rewrite/DailyLimitLine.tsx — AA-1410 follow-up (S312): before a run starts, a role the daily AI limit
// covers (a custom staff role; AA-1429: any role without content.publish) reads what is left today:
// GET /api/admin/s1/daily-limit?tours=<n> (the same decision the S1 routes apply; the caller's own usage). Nothing
// for a role the limit does not cover (`applies` false) or when the read fails (the routes still refuse over the
// limit). Display only.

import { useQuery } from "@tanstack/react-query";
import { K, SPACE, TYPE, apiGet, useFormat, useT } from "../../_kit";
import { DL } from "./dailyLimit.messages";

export interface DailyLimit {
  applies: boolean; allowed: boolean; message?: string | null; resets_at?: string | null;
  tours_left: number; tours_max: number; usd_used: number; usd_max: number;
}

/** ``enabled``: read only while the confirm dialog is open (the count of the ticked tours is final then). */
export function DailyLimitLine({ tours, enabled }: { tours: number; enabled: boolean }) {
  const t = useT(DL);
  const { formatDateTime, formatUsd } = useFormat();
  const q = useQuery({
    queryKey: ["s1-daily-limit", tours],
    queryFn: () => apiGet<DailyLimit>(`/api/admin/s1/daily-limit?tours=${Math.max(0, tours)}`, { admin: true }),
    retry: false,
    enabled,
  });
  const d = q.data;
  if (!enabled || !d || !d.applies) return null;
  return (
    <div data-testid="s1-daily-limit" role="note"
      style={{ marginTop: SPACE.md, fontSize: TYPE.caption, color: d.allowed ? K.muted : K.danger }}>
      {t("left", d.tours_left, d.tours_max, formatUsd(d.usd_used), formatUsd(d.usd_max), formatDateTime(d.resets_at ?? null))}
      {!d.allowed && <div>{d.message || t("over")}</div>}
    </div>
  );
}
