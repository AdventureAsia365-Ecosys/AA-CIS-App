"use client";
// app/admin/tenant-qa/quality/pieceTrace.ts — AA-1309: one piece's request, source and publish record, from
// GET /admin/a4/content-log?piece_id= (the read of the former Content Trace page). It needs tenant_content.read; a
// reader of its own book only (customer success) never asks for it.

import { useQuery } from "@tanstack/react-query";
import { can } from "@/lib/rbac";
import { apiGet, useAdminIdentity } from "../../../_kit";

export interface AngleOption {
  option_id: string; name: string; why_it_works: string; recommended: boolean; chosen: boolean;
}
export type ContentSource =
  | { kind: "segment"; place: string | null; action: string | null }
  | { kind: "route"; hub_name: string | null; first_day: number | null; last_day: number | null }
  | { kind: "direct_atom" };

export interface PieceTrace {
  goal: string | null; cta: string | null; angles: AngleOption[];
  atom: { text: string } | null;
  tour: { name: string; destination: string | null } | null;
  source: ContentSource;
  is_buffer_retry: boolean; sibling_piece_count: number;
  publish_status: "published" | "pending_publish" | "n/a";
  /** publish_log's own row, which "Mark unpublished in AA" addresses; null when nothing is published. */
  publish_id: string | null;
  publish_external_url: string | null; publish_published_at: string | null;
  job_id: string | null;
}

export const pieceTraceKey = (pieceId: string) => ["cq-piece-trace", pieceId];

export function usePieceTrace(pieceId: string) {
  const allowed = can(useAdminIdentity().role, "tenant_content.read");
  const q = useQuery({
    queryKey: pieceTraceKey(pieceId),
    enabled: allowed,
    queryFn: () => apiGet<{ data: PieceTrace[] }>(`/api/admin/a4/content-log?piece_id=${encodeURIComponent(pieceId)}`,
      { admin: true }).then((d) => d.data[0] ?? null),
  });
  return { allowed, trace: q.data ?? null, loading: allowed && q.isPending,
    error: q.isError ? (q.error instanceof Error ? q.error.message : String(q.error)) : null, retry: () => { void q.refetch(); } };
}
