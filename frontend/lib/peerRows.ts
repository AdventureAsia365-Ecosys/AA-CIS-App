// frontend/lib/peerRows.ts
// AA-1390 (root ADR 0025 decision 6) — what the CIS Today and the sidebar's Apps list show from GET /admin/today/peers:
// the queues of Booking that wait for the signed-in person, counted by Booking. Pure, tested in lib/peerRows.test.mjs.
// The twin of AA-Booking frontend/lib/peerRows.ts (same states, same rules).
//
// Rules:
// - The owning app counts; nothing is recounted or guessed. A number that is not known is never 0: a queue without a
//   number is a row "not available", an app that did not answer is a source in error, so the page never says "all clear".
// - Only `none` (no access there) and `disabled` (relay off) are silent. A state the person can act on (link_required,
//   mfa_required) or that stops the count (view_as) is one row that says so, and the source counts as not answered.
// - Queues with nothing waiting are left out; a key this copy of the registry does not know is dropped (the contract).
// - Booking already leaves out the queues whose page the person's Booking tabs hide: nothing is filtered by role here.

import type { NeedsQueue, NeedsSource } from "../app/_kit/core/needsYouNow.ts";
import { needsTotal } from "../app/_kit/core/needsYouNow.ts";
import { appPageUrl } from "./apps.ts";
import { bandFor } from "./openItems.ts";

/** The BFF path of GET /admin/today/peers (api/routers/admin_today.py). */
export const TODAY_PEERS_API = "/api/admin/today/peers";

/** One queue of another app, as that app counted it. */
export interface PeerQueue {
  key: string;
  band: string;
  /** null: the owning app could not count it (never shown as 0). */
  counted: number | null;
  late: number | null;
  due_today: number | null;
  available: boolean;
}

export interface PeerCounts {
  app: string;
  /** ok, partial, stale, unavailable, rate_limited, none, link_required, mfa_required, view_as, disabled. */
  state: string;
  /** When CIS last got an answer (ISO). */
  checked_at: string | null;
  age_s: number | null;
  queues: PeerQueue[];
}

export interface TodayPeers {
  peers: PeerCounts[];
}

export interface PeerQueueSpec {
  /** Path and query in Booking admin. */
  path: string;
  countsTowardTotal: boolean;
}

/** The Booking block of docs/contracts/rules/workqueue.registry.v1.json, in its order (lib/peerRows.test.mjs keeps the
 *  two in step; the names are in app/admin/today/peers.messages.ts). The CRM block has no keys yet: no source here. */
export const BOOKING_QUEUES = {
  my_open_cases: { path: "/cases?tab=mine", countsTowardTotal: true },
  trip_checks_overdue: { path: "/trip-checks?due=overdue&owner=me", countsTowardTotal: true },
  trip_checks_unassigned: { path: "/trip-checks?due=overdue&owner=none", countsTowardTotal: true },
  b2b_on_request: { path: "/b2b-desk", countsTowardTotal: true },
  supplier_bills_overdue: { path: "/billing?bill_status=open&bill_due=overdue", countsTowardTotal: true },
  supplier_bills_due_soon: { path: "/billing?bill_status=open&bill_due=soon", countsTowardTotal: true },
  agency_invoices_overdue: { path: "/agency-billing?status=overdue", countsTowardTotal: true },
  contracts_ending_soon: { path: "/suppliers?contracts=ending", countsTowardTotal: false },
  supplier_bills_to_approve: { path: "/billing?bill_status=received&approvable=me", countsTowardTotal: true },
  supplier_bills_to_pay: { path: "/billing?bill_status=approved&approvable=me", countsTowardTotal: true },
  agency_payments_to_approve: { path: "/agency-billing?tab=payments&approvable=me", countsTowardTotal: true },
  stop_sales_to_review: { path: "/stop-sales?review=me", countsTowardTotal: true },
  suppliers_to_activate: { path: "/suppliers?status=pending&approvable=me", countsTowardTotal: true },
  billing_changes_to_approve: { path: "/agency-billing?tab=settings&approvable=me", countsTowardTotal: true },
  supplier_bank_to_approve: { path: "/suppliers?bank=pending&approvable=me", countsTowardTotal: true },
  price_versions_to_approve: { path: "/pricing/workbench?pending_versions=me", countsTowardTotal: true },
  addons_to_publish: { path: "/add-ons?approvable=me", countsTowardTotal: true },
  season_changes_to_approve: { path: "/pricing/seasons?approvable=me", countsTowardTotal: true },
  holiday_events_to_approve: { path: "/pricing/holiday-events?approvable=me", countsTowardTotal: true },
  owner_self_approvals: { path: "/audit-log?owner_self_approved=true", countsTowardTotal: false },
  cancellations_contract_mismatch: {
    path: "/audit-log?action=b2b_cancellation.contract_mismatch", countsTowardTotal: false,
  },
} as const satisfies Record<string, PeerQueueSpec>;

export type BookingQueueKey = keyof typeof BOOKING_QUEUES;
export type BlockedState = "view_as" | "link_required" | "mfa_required";

/** What the browser holds of the read (the parts of a react-query result this file needs). */
export interface PeersRead {
  data: TodayPeers | undefined;
  isError: boolean;
  isFetching: boolean;
}

/** loading; hidden (no source at all); fresh; old (the last counts, with their time); blocked (one row says why);
 *  failed (no counts). */
export type PeerStatus = "loading" | "hidden" | "fresh" | "old" | "blocked" | "failed";

const STATUS: Partial<Record<string, PeerStatus>> = {
  ok: "fresh",
  partial: "fresh",
  none: "hidden",
  disabled: "hidden",
  view_as: "blocked",
  link_required: "blocked",
  mfa_required: "blocked",
};

export function bookingPeer(read: PeersRead): PeerCounts | undefined {
  return read.data?.peers.find((p) => p.app === "booking");
}

/** The state of Booking on this page. A missing entry or a state this page does not know reads as "did not answer". */
export function bookingStatus(read: PeersRead): PeerStatus {
  if (!read.data) return read.isError && !read.isFetching ? "failed" : "loading";
  const peer = bookingPeer(read);
  if (!peer) return "failed";
  const status = STATUS[peer.state] ?? (peer.checked_at ? "old" : "failed");
  // CIS's own read failed on a refresh: what is on screen is the answer of before.
  return read.isError && status === "fresh" ? "old" : status;
}

function hasNumber(q: PeerQueue): boolean {
  return q.available && q.counted !== null;
}

/** The queues of Booking the page shows, in the registry's order: something waiting, or no number. */
function shownQueues(read: PeersRead): (PeerQueue & { key: BookingQueueKey })[] {
  const status = bookingStatus(read);
  if (status !== "fresh" && status !== "old") return [];
  const sent = new Map((bookingPeer(read)?.queues ?? []).map((q) => [q.key, q]));
  return (Object.keys(BOOKING_QUEUES) as BookingQueueKey[])
    .flatMap((key) => { const q = sent.get(key); return q ? [{ ...q, key }] : []; })
    .filter((q) => !hasNumber(q) || q.counted !== 0);
}

export interface PeerWords {
  /** The row's name in the UI language ("Booking: On-request lines"). */
  label: (key: BookingQueueKey) => string;
  /** The words of a state that stops the count, in the UI language. */
  blocked: (state: BlockedState) => string;
  open: string;
}

/** The Booking rows of the kit list. */
export function bookingRows(read: PeersRead, words: PeerWords): NeedsQueue[] {
  const state = bookingPeer(read)?.state;
  if (state && bookingStatus(read) === "blocked") {
    return [{
      kind: "queue", id: `booking:${state}`, source: "booking", band: "do", label: words.blocked(state as BlockedState),
      count: null, available: false, href: appPageUrl("booking", "/today"), actionLabel: words.open,
    }];
  }
  return shownQueues(read).map((q) => ({
    kind: "queue", id: `booking:${q.key}`, source: "booking", band: bandFor(q.band, null), label: words.label(q.key),
    count: hasNumber(q) ? q.counted : null, available: hasNumber(q),
    countsTowardTotal: BOOKING_QUEUES[q.key].countsTowardTotal,
    href: appPageUrl("booking", BOOKING_QUEUES[q.key].path), actionLabel: words.open,
  }));
}

/** Booking as a source of the kit list; none when the person has nothing to do with it (hidden). */
export function bookingSource(read: PeersRead, onRetry: () => void): NeedsSource[] {
  const status = bookingStatus(read);
  if (status === "hidden") return [];
  const counted = status === "fresh" || status === "old";
  return [{
    id: "booking", label: "Booking", state: status === "loading" ? "loading" : status === "fresh" ? "ok" : "error",
    checkedAt: counted ? (bookingPeer(read)?.checked_at ?? null) : null, onRetry,
  }];
}

const NO_WORDS: PeerWords = { label: (key) => key, blocked: (state) => state, open: "" };

/** The number beside Booking in the sidebar's Apps list: the kit total of the same rows Today shows, never a second sum.
 *  null = not known (shown as "–", never 0): still loading, no fresh answer, or a shown queue without a number.
 *  undefined = nothing to show: Today has not asked in this tab, or Booking is no source for this person. */
export function bookingTotal(read: PeersRead): number | null | undefined {
  if (!read.data && !read.isError) return undefined;
  const status = bookingStatus(read);
  if (status === "hidden") return undefined;
  return status === "fresh" && shownQueues(read).every(hasNumber) ? needsTotal(bookingRows(read, NO_WORDS)).total : null;
}
