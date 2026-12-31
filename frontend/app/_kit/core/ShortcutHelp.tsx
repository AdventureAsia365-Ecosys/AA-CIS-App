// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/ShortcutHelp.tsx
// AA-1294 — the list of keyboard shortcuts (`?`, or "Keyboard shortcuts" in the command palette): what works on this page
// right now, by group, and the person's switch for the single keys. ShellFrame renders it; `useShell()?.openShortcuts()`
// opens it.

import { useRef, type CSSProperties } from "react";
import { Switch } from "./Buttons";
import { KIT_MESSAGES } from "./kit.messages";
import { Modal } from "./Modal";
import { keyCaps, shortcutGroups, type Shortcut } from "./shortcuts";
import { setSingleKeys, useSingleKeys } from "./singleKeyStore";
import { K, RADIUS, SPACE, TYPE } from "./tokens";
import { useDialogFocus } from "./useDialogFocus";
import { useT } from "./useI18n";
import { useShownShortcuts } from "./useShortcuts";

const CAP: CSSProperties = {
  display: "inline-block", minWidth: 24, boxSizing: "border-box", padding: `${SPACE["2xs"]} ${SPACE.xs}`, textAlign: "center",
  fontFamily: "inherit", fontSize: TYPE.caption, lineHeight: 1.4, color: K.body, background: K.panel,
  border: `1px solid ${K.line2}`, borderRadius: RADIUS.sm,
};

/** The keys of a shortcut. Drawn only in a dialog somebody opened, so it may ask the browser which keyboard it is. */
export function KeyCaps({ keys }: { keys: string }) {
  const mac = typeof navigator !== "undefined" && /mac|iphone|ipad/i.test(navigator.userAgent);
  return (
    <span style={{ display: "inline-flex", flexShrink: 0, gap: SPACE["2xs"] }}>
      {keyCaps(keys, mac).map((cap) => <kbd key={cap} style={CAP}>{cap}</kbd>)}
    </span>
  );
}

export function ShortcutHelp({ open, onClose, own }: { open: boolean; onClose: () => void; own: readonly Shortcut[] }) {
  return open ? <HelpDialog onClose={onClose} own={own} /> : null;
}

function HelpDialog({ onClose, own }: { onClose: () => void; own: readonly Shortcut[] }) {
  const t = useT(KIT_MESSAGES);
  const body = useRef<HTMLDivElement>(null);
  const groups = shortcutGroups([...useShownShortcuts(), ...own]);
  useDialogFocus(body);
  return (
    <Modal open onClose={onClose} title={t("shortcutsTitle")} width={480} initialFocus testId="kit-shortcuts">
      <div ref={body} style={{ display: "grid", gap: SPACE.lg }}>
        <SingleKeySwitch />
        {groups.map((g) => (
          <section key={g.title} aria-label={g.title}>
            <h2 style={{ margin: `0 0 ${SPACE.xs}`, fontSize: TYPE.small, fontWeight: 600, color: K.muted }}>{g.title}</h2>
            <dl style={{ margin: 0 }}>
              {g.items.map((s) => (
                <div key={s.id} data-testid="kit-shortcut" style={{
                  display: "flex", justifyContent: "space-between", alignItems: "center", gap: SPACE.md,
                  padding: `${SPACE.xs} 0`, borderTop: `1px solid ${K.line}`,
                }}>
                  <dt style={{ minWidth: 0, color: K.ink, overflowWrap: "anywhere" }}>{s.label}</dt>
                  <dd style={{ margin: 0 }}><KeyCaps keys={s.keys} /></dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </Modal>
  );
}

function SingleKeySwitch() {
  const t = useT(KIT_MESSAGES);
  const on = useSingleKeys();
  return (
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: SPACE.md }}>
      <span style={{ minWidth: 0 }}>
        <span style={{ display: "block", color: K.ink, fontWeight: 600 }}>{t("shortcutsSingle")}</span>
        <span style={{ display: "block", fontSize: TYPE.small, color: K.muted }}>{t(on ? "shortcutsSingleOn" : "shortcutsSingleOff")}</span>
      </span>
      <Switch checked={on} onChange={setSingleKeys} label={t("shortcutsSingle")} testId="kit-single-keys" />
    </div>
  );
}
