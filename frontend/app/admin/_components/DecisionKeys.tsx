"use client";
// app/admin/_components/DecisionKeys.tsx — AA-1294: A and R in a review. They move the focus to the approve and the reject
// control, and Enter then does what a click does: no key takes a decision (AA-1303). A control that is off gives the focus
// to what unlocks it. A page leaves out a control this person or record does not have, and its key is not registered.
// Compliance and Supply copy show the keys beside the controls (<DecisionKeys>); the Review Queue bar uses the hook.

import type { RefObject } from "react";
import { K, TYPE, useIsPhone, useShortcuts, useT, type Shortcut } from "../../_kit";
import { RP } from "./reviewPanel.messages";

export interface DecisionControl {
  /** The words on the button. */
  label: string;
  button: RefObject<HTMLButtonElement | null>;
  /** Where the focus goes while the button is off. */
  unlock?: () => HTMLElement | null | undefined;
}

export interface DecisionKeysProps { approve?: DecisionControl | null; reject?: DecisionControl | null; /** A decision or a move runs: the keys wait. */ busy?: boolean }

function focusControl({ button, unlock }: DecisionControl) {
  const off = !button.current || button.current.disabled;
  (off ? unlock?.() : button.current)?.focus();
}

export function useDecisionKeys({ approve, reject, busy = false }: DecisionKeysProps): void {
  const t = useT(RP);
  // `inDialog`: a control in a drawer has the keys while its drawer is on top, one on a page while no dialog is open.
  const key = (keys: string, control: DecisionControl | null | undefined): Shortcut[] => (control && !busy ? [{
    id: `review.${keys}`, keys, label: t("goTo", control.label), group: t("group"), inDialog: control.button,
    run: () => focusControl(control),
  }] : []);
  useShortcuts([...key("a", approve), ...key("r", reject)]);
}

/** The keys and, on a wide screen, the line that names them. */
export function DecisionKeys(props: DecisionKeysProps) {
  const t = useT(RP);
  const phone = useIsPhone();
  useDecisionKeys(props);
  const { approve, reject } = props;
  const words = [approve && t("keyGoesTo", "A", approve.label), reject && t("keyGoesTo", "R", reject.label)].filter(Boolean);
  if (phone || words.length === 0) return null;
  return <span style={{ fontSize: TYPE.caption, color: K.muted }}>{words.join(" · ")}</span>;
}
