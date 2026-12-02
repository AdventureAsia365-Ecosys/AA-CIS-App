// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/undoable.ts
// AA-1217 — the once-only commit / undo pair behind `undoableToast` (core/Toast.tsx), without React so it is unit
// tested on its own: whichever comes first (Undo, the toast closing, the page being left) wins and the other two do
// nothing. Leaving the page (`pagehide`) commits, so an undoable change is never lost silently.

/** AA-1217: an undoable change. `onCommit` stores it (the toast closed without Undo); `onUndo` puts the page back. */
export type UndoableOptions = {
  onCommit: () => void | Promise<void>;
  onUndo?: () => void;
  /** How long Undo is offered, in ms (default 6000). */
  duration?: number;
  /** The button text (default "Undo", in the UI language). */
  undoLabel?: string;
  tone?: "success" | "info";
};

type PageEvents = Pick<Window, "addEventListener" | "removeEventListener">;

/** The commit / undo pair of one undoable change. `win` is `window` in a browser, null on the server or in a test. */
export function undoableHandle(options: UndoableOptions, win: PageEvents | null) {
  let settled = false;
  const onHide = () => commit();
  const finish = () => {
    settled = true;
    win?.removeEventListener("pagehide", onHide);
  };
  function commit() {
    if (settled) return;
    finish();
    void options.onCommit();
  }
  function undo() {
    if (settled) return;
    finish();
    options.onUndo?.();
  }
  win?.addEventListener("pagehide", onHide);
  return { commit, undo, settled: () => settled };
}
