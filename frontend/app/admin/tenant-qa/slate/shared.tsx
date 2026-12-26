"use client";
// app/admin/tenant-qa/slate/shared.tsx — AA-1309: the shapes of GET /admin/dashboard/slate and what the list and the
// drawer both draw.

import { Badge, useT, type Tone } from "../../../_kit";
import type { SeedInfo } from "../../_components/SeedLine";
import type { SeedBrief } from "../quality/SeedCell";
import { SLATE_STATES } from "@/lib/tenantQa";
import { useLookup } from "../quality/useCqText";
import { SLATE_PAGE, SLATE_STATE, SLATE_STATE_HINT } from "./messages";

export type SlateState = (typeof SLATE_STATES)[number];

export interface SlateRow {
  subject_id: string; channel: string; state: SlateState; score: number | null;
  segment_id: string | null; route_id: string | null; created_at: string;
  canonical_place: string | null; canonical_action: string | null; hub_name: string | null;
  /** The first tour by name, and how many tours the topic comes from. */
  tour_name: string; tour_count: number; segment_count: number | null;
  seed: SeedBrief | null;
}

/** One proposal read by its id: every tour and the whole seed. */
export interface SlateProposal extends Omit<SlateRow, "seed"> { tour_names: string[]; seed: SeedInfo | null }

export interface SlatePage { data: SlateRow[]; total: number; by_state: Record<SlateState, number> }

const TONES: Record<SlateState, Tone> = { proposed: "neutral", picked: "info", used: "success", cut: "danger" };

export function StateBadge({ state }: { state: SlateState }) {
  const name = useLookup(SLATE_STATE);
  const hint = useLookup(SLATE_STATE_HINT);
  return <span title={hint(state)}><Badge tone={TONES[state] ?? "neutral"}>{name(state)}</Badge></span>;
}

/** The topic as the tenant reads it in its own slate. */
export function useTopic(): (r: SlateRow | SlateProposal) => string {
  const t = useT(SLATE_PAGE);
  return (r) => r.route_id ? (r.hub_name ?? t("untitledJourney"))
    : [r.canonical_place, r.canonical_action].filter(Boolean).join(" — ") || t("untitledMoment");
}

/** A Route's score is an average of ranks (1392.333…): one decimal is enough. */
export function useScore(): (n: number | null) => string {
  return (n) => (n == null ? "—" : Number(n).toLocaleString(undefined, { maximumFractionDigits: 1 }));
}
