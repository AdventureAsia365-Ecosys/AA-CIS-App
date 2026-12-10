// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/PendingBand.tsx
// AA-1241 (S300 UI audit P2-08, Booking batch B5 P1, decision D4) — the "waiting for approval" band: one per section,
// on top of it, listing the proposals of that section that a second person has not decided yet. The companion of
// ProposeDrawer (core/ProposeDrawer.tsx): the drawer makes a proposal, the band shows it until it is decided.
//
//   <PendingBand items={pending.map((r) => ({ id: r.id, title: ruleSummary(r), by: r.created_by?.name, at: r.created_at,
//     reason: r.note, mine: r.can_withdraw, canApprove: r.can_approve }))}
//     objectLabel="Pricing rule" onWithdraw={(i) => withdraw(i.id)} onApprove={(i) => approve(i.id)}
//     onReject={(i, why) => reject(i.id, why)} />
//
// Each row: what is proposed, who proposed it and when, the reason, and who it waits for. Actions follow the safe-write
// rule "confirm what cannot be undone": Withdraw (the maker's own proposal), Approve and Reject (a second person; Reject
// asks for a reason) each open the kit confirm naming the proposal, and they are write controls (hidden in a read-only
// session). A row shows only the actions the app wires AND the viewer may take (`mine`, `canApprove`): the API stays the
// authority and refuses the rest. Nothing is drawn when there is no pending item. More than `max` rows fold behind
// "Show all n" so the band never pushes the section down a whole screen.

import { useState, type ReactNode } from "react";
import { Button, LinkButton } from "./Buttons";
import { Callout } from "./Callout";
import { DateText } from "./DateText";
import { useConfirm } from "./Modal";
import { WriteOnly } from "./ReadOnly";
import type { Translator } from "./i18n";
import { PROPOSE_MESSAGES } from "./propose.messages";
import { K, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

/** One proposal waiting for a decision. */
export type PendingItem = {
  id: string;
  /** What is proposed, in words ("B2B margin 18 % from 1 Jan 2027"). */
  title: ReactNode;
  /** Who proposed it (a name); with `mine` the band says "Proposed by you". */
  by?: string | null;
  /** When it was proposed (an ISO instant). */
  at?: string | null;
  reason?: string | null;
  /** The person it waits for, when the maker named one; else "a second person". */
  approver?: string | null;
  /** The viewer proposed it: Withdraw is offered (with `onWithdraw`). */
  mine?: boolean;
  /** The viewer may approve or reject it (the API's own answer, e.g. `can_approve`). */
  canApprove?: boolean;
  /** Opens the proposal (its drawer or row). */
  onOpen?: () => void;
};

export type PendingBandProps = {
  items: PendingItem[];
  /** Default "Waiting for approval (n)". */
  title?: (count: number) => ReactNode;
  /** The kind of object, named in the confirm ("Pricing rule"). */
  objectLabel?: string;
  onWithdraw?: (item: PendingItem) => void | Promise<unknown>;
  onApprove?: (item: PendingItem) => void | Promise<unknown>;
  /** Reject asks for a reason (required) and passes it. */
  onReject?: (item: PendingItem, reason: string) => void | Promise<unknown>;
  /** The consequence line of each confirm, when the app's rule differs from the kit's sentence ("Its day stays taken"). */
  consequences?: { withdraw?: ReactNode; approve?: ReactNode; reject?: ReactNode };
  /** Rows shown before "Show all n" (default 3: a display fold, not a business limit). */
  max?: number;
  /** The id whose action is running (the app's mutation); its buttons are off. */
  busyId?: string | null;
  /** The last action's error, under the rows. */
  error?: ReactNode;
  testId?: string;
};

/** The rows to draw: every row when open, else the first `max`. Pure. */
export function visiblePending<T>(items: T[], max: number, expanded: boolean): T[] {
  return expanded || items.length <= max ? items : items.slice(0, Math.max(0, max));
}

/** Which actions a row offers, from what the viewer may do and what the app wired. Pure. */
export function pendingActions(item: Pick<PendingItem, "mine" | "canApprove">, wired: {
  withdraw: boolean; approve: boolean; reject: boolean;
}): { withdraw: boolean; approve: boolean; reject: boolean } {
  const decide = !!item.canApprove && !item.mine;
  return { withdraw: !!item.mine && wired.withdraw, approve: decide && wired.approve, reject: decide && wired.reject };
}

type PendingKind = "withdraw" | "approve" | "reject";

const CONFIRM_KEYS = {
  withdraw: { title: "withdrawTitle", consequence: "withdrawConsequence" },
  approve: { title: "approveTitle", consequence: "approveConsequence" },
  reject: { title: "rejectTitle", consequence: "rejectConsequence" },
} as const;

/** The confirm of one row action: its title, consequence (the app's sentence first), label, and for Reject the
 *  required reason field. */
function confirmFor(kind: PendingKind, t: Translator<typeof PROPOSE_MESSAGES.en>, own: PendingBandProps["consequences"]) {
  const keys = CONFIRM_KEYS[kind];
  const base = { title: t(keys.title), consequence: own?.[kind] ?? t(keys.consequence), confirmLabel: t(kind) };
  return kind === "reject" ? { ...base, destructive: true, reason: { label: t("rejectReason"), required: true } } : base;
}

export function PendingBand(props: PendingBandProps) {
  const { items, objectLabel, testId = "pending-band" } = props;
  const t = useT(PROPOSE_MESSAGES);
  const { confirm, confirmDialog } = useConfirm();
  const [expanded, setExpanded] = useState(false);
  const [running, setRunning] = useState<string | null>(null);
  if (items.length === 0) return confirmDialog;
  const max = props.max ?? 3;
  const handlers = { withdraw: props.onWithdraw, approve: props.onApprove, reject: props.onReject };
  const wired = { withdraw: !!handlers.withdraw, approve: !!handlers.approve, reject: !!handlers.reject };

  const ask = async (item: PendingItem, kind: PendingKind) => {
    const ok = await confirm({ ...confirmFor(kind, t, props.consequences), object: item.title, objectLabel,
      testId: `${testId}-confirm` });
    if (!ok) return;
    setRunning(item.id);
    try {
      await (kind === "reject" ? props.onReject?.(item, ok.reason) : handlers[kind]?.(item));
    } finally {
      setRunning(null);
    }
  };

  return (
    <>
      <Callout tone="warning" role="status" testId={testId} title={props.title ? props.title(items.length) : t("bandTitle", items.length)}
        actions={items.length > max ? (
          <MoreLink expanded={expanded} count={items.length} onToggle={() => setExpanded((v) => !v)} testId={`${testId}-more`} />
        ) : undefined}>
        <ul style={{ listStyle: "none", margin: `${SPACE.xs} 0 0`, padding: 0, display: "flex", flexDirection: "column", gap: SPACE.sm }}>
          {visiblePending(items, max, expanded).map((item) => (
            <PendingRow key={item.id} item={item} actions={pendingActions(item, wired)} testId={`${testId}-row`}
              busy={props.busyId === item.id || running === item.id} onAction={(kind) => void ask(item, kind)} />
          ))}
        </ul>
        <ErrorLine error={props.error} />
      </Callout>
      {confirmDialog}
    </>
  );
}

function MoreLink({ expanded, count, onToggle, testId }: { expanded: boolean; count: number; onToggle: () => void; testId: string }) {
  const t = useT(PROPOSE_MESSAGES);
  return (
    <LinkButton onClick={onToggle} testId={testId} aria-expanded={expanded}>
      {expanded ? t("showFewer") : t("showAll", count)}
    </LinkButton>
  );
}

function ErrorLine({ error }: { error: ReactNode }) {
  if (error == null || error === false || error === "") return null;
  return <p role="alert" style={{ margin: `${SPACE.sm} 0 0`, color: K.danger }}>{error}</p>;
}

type RowActions = { withdraw: boolean; approve: boolean; reject: boolean };

function PendingRow({ item, actions, busy, onAction, testId }: {
  item: PendingItem;
  actions: RowActions;
  busy: boolean;
  onAction: (kind: PendingKind) => void;
  testId: string;
}) {
  return (
    <li data-testid={testId} data-pending-id={item.id} style={{
      display: "flex", flexWrap: "wrap", alignItems: "center", gap: `${SPACE.xs} ${SPACE.md}`, minWidth: 0,
      paddingTop: SPACE.sm, borderTop: `1px solid ${K.line}`,
    }}>
      <PendingRowText item={item} />
      <PendingRowActions item={item} actions={actions} busy={busy} onAction={onAction} testId={testId} />
    </li>
  );
}

/** What is proposed, who proposed it and when, who it waits for, the reason. */
function PendingRowText({ item }: { item: PendingItem }) {
  const t = useT(PROPOSE_MESSAGES);
  const who = item.mine ? t("byYou") : item.by ? t("by", item.by) : null;
  return (
    <div style={{ flex: "1 1 260px", minWidth: 0 }}>
      <div style={{ fontWeight: 600, color: K.ink, overflowWrap: "anywhere" }}>{item.title}</div>
      <div style={{ fontSize: TYPE.caption, color: K.muted, display: "flex", flexWrap: "wrap", gap: `0 ${SPACE.sm}` }}>
        {who && <span>{who}</span>}
        {item.at && <DateText value={item.at} withTime />}
        <span>{item.approver ? t("waitingFor", item.approver) : t("waitingAnyone")}</span>
      </div>
      {item.reason && (
        <div style={{ fontSize: TYPE.caption, color: K.body, overflowWrap: "anywhere" }}>{t("reasonLine", item.reason)}</div>
      )}
    </div>
  );
}

const ORDER: { kind: PendingKind; variant: "secondary" | "ghost" | "primary" }[] = [
  { kind: "withdraw", variant: "secondary" },
  { kind: "reject", variant: "ghost" },
  { kind: "approve", variant: "primary" },
];

/** Open (a link, for everyone), then the write controls the viewer may use (hidden in a read-only session). */
function PendingRowActions({ item, actions, busy, onAction, testId }: {
  item: PendingItem; actions: RowActions; busy: boolean; onAction: (kind: PendingKind) => void; testId: string;
}) {
  const t = useT(PROPOSE_MESSAGES);
  const shown = ORDER.filter((a) => actions[a.kind]);
  if (!shown.length && !item.onOpen) return null;
  return (
    <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
      {item.onOpen && <LinkButton onClick={item.onOpen}>{t("open")}</LinkButton>}
      <WriteOnly>
        {shown.map((a) => (
          <Button key={a.kind} size="sm" variant={a.variant} disabled={busy} onClick={() => onAction(a.kind)}
            testId={`${testId}-${a.kind}`}>{t(a.kind)}</Button>
        ))}
      </WriteOnly>
    </div>
  );
}
