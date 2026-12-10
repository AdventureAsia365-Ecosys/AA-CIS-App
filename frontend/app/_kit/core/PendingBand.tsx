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

export function PendingBand({
  items, title, objectLabel, onWithdraw, onApprove, onReject, consequences, max = 3, busyId = null, error,
  testId = "pending-band",
}: PendingBandProps) {
  const t = useT(PROPOSE_MESSAGES);
  const { confirm, confirmDialog } = useConfirm();
  const [expanded, setExpanded] = useState(false);
  const [running, setRunning] = useState<string | null>(null);
  if (items.length === 0) return confirmDialog;
  const shown = visiblePending(items, max, expanded);
  const wired = { withdraw: !!onWithdraw, approve: !!onApprove, reject: !!onReject };

  const run = async (item: PendingItem, action: () => void | Promise<unknown>) => {
    setRunning(item.id);
    try {
      await action();
    } finally {
      setRunning(null);
    }
  };
  const ask = async (item: PendingItem, kind: "withdraw" | "approve" | "reject") => {
    const common = { object: item.title, objectLabel, testId: `${testId}-confirm` };
    if (kind === "withdraw" && onWithdraw) {
      const ok = await confirm({ ...common, title: t("withdrawTitle"), consequence: consequences?.withdraw ?? t("withdrawConsequence"),
        confirmLabel: t("withdraw") });
      if (ok) await run(item, () => onWithdraw(item));
    } else if (kind === "approve" && onApprove) {
      const ok = await confirm({ ...common, title: t("approveTitle"),
        consequence: consequences?.approve ?? t("approveConsequence"), confirmLabel: t("approve") });
      if (ok) await run(item, () => onApprove(item));
    } else if (kind === "reject" && onReject) {
      const ok = await confirm({ ...common, title: t("rejectTitle"), consequence: consequences?.reject ?? t("rejectConsequence"),
        confirmLabel: t("reject"), destructive: true, reason: { label: t("rejectReason"), required: true } });
      if (ok) await run(item, () => onReject(item, ok.reason));
    }
  };

  return (
    <>
      <Callout tone="warning" role="status" testId={testId} title={title ? title(items.length) : t("bandTitle", items.length)}
        actions={items.length > max ? (
          <LinkButton onClick={() => setExpanded((v) => !v)} testId={`${testId}-more`} aria-expanded={expanded}>
            {expanded ? t("showFewer") : t("showAll", items.length)}
          </LinkButton>
        ) : undefined}>
        <ul style={{ listStyle: "none", margin: `${SPACE.xs} 0 0`, padding: 0, display: "flex", flexDirection: "column", gap: SPACE.sm }}>
          {shown.map((item) => (
            <PendingRow key={item.id} item={item} actions={pendingActions(item, wired)} testId={`${testId}-row`}
              busy={busyId === item.id || running === item.id} onAction={(kind) => void ask(item, kind)} />
          ))}
        </ul>
        {error != null && error !== false && error !== "" && (
          <p role="alert" style={{ margin: `${SPACE.sm} 0 0`, color: K.danger }}>{error}</p>
        )}
      </Callout>
      {confirmDialog}
    </>
  );
}

function PendingRow({ item, actions, busy, onAction, testId }: {
  item: PendingItem;
  actions: { withdraw: boolean; approve: boolean; reject: boolean };
  busy: boolean;
  onAction: (kind: "withdraw" | "approve" | "reject") => void;
  testId: string;
}) {
  const t = useT(PROPOSE_MESSAGES);
  const who = item.mine ? t("byYou") : item.by ? t("by", item.by) : null;
  const waits = item.approver ? t("waitingFor", item.approver) : t("waitingAnyone");
  const any = actions.withdraw || actions.approve || actions.reject || !!item.onOpen;
  return (
    <li data-testid={testId} data-pending-id={item.id} style={{
      display: "flex", flexWrap: "wrap", alignItems: "center", gap: `${SPACE.xs} ${SPACE.md}`, minWidth: 0,
      paddingTop: SPACE.sm, borderTop: `1px solid ${K.line}`,
    }}>
      <div style={{ flex: "1 1 260px", minWidth: 0 }}>
        <div style={{ fontWeight: 600, color: K.ink, overflowWrap: "anywhere" }}>{item.title}</div>
        <div style={{ fontSize: TYPE.caption, color: K.muted, display: "flex", flexWrap: "wrap", gap: `0 ${SPACE.sm}` }}>
          {who && <span>{who}</span>}
          {item.at && <DateText value={item.at} withTime />}
          <span>{waits}</span>
        </div>
        {item.reason && (
          <div style={{ fontSize: TYPE.caption, color: K.body, overflowWrap: "anywhere" }}>{t("reasonLine", item.reason)}</div>
        )}
      </div>
      {any && (
        <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
          {item.onOpen && <LinkButton onClick={item.onOpen}>{t("open")}</LinkButton>}
          <WriteOnly>
            {actions.withdraw && (
              <Button size="sm" variant="secondary" disabled={busy} onClick={() => onAction("withdraw")}
                testId={`${testId}-withdraw`}>{t("withdraw")}</Button>
            )}
            {actions.reject && (
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => onAction("reject")}
                testId={`${testId}-reject`}>{t("reject")}</Button>
            )}
            {actions.approve && (
              <Button size="sm" variant="primary" disabled={busy} onClick={() => onAction("approve")}
                testId={`${testId}-approve`}>{t("approve")}</Button>
            )}
          </WriteOnly>
        </div>
      )}
    </li>
  );
}
