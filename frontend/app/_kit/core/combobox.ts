// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/combobox.ts
// AA-1243 — the rules of the kit Combobox (Combobox.tsx), without React: what a key does, the next active option, the
// words to search and the line a screen reader hears. Ported from the CRM's proposal tour picker (AA-1332).

/** idle: nothing asked. short: too few letters to search. busy, ready, failed: the state of the latest search. */
export type ComboPhase = "idle" | "short" | "busy" | "ready" | "failed";

export type ComboList = { phase: ComboPhase; count: number; active: number };

/** hold: the key is taken and does nothing (Enter must not send the form around an open list). */
export type ComboKeyAction = "open" | "move" | "choose" | "retry" | "hold" | "close";

/** What a key does; null = the key stays the text box's own. */
export function keyAction(key: string, open: boolean, list: ComboList): ComboKeyAction | null {
  if (key === "ArrowDown" || key === "ArrowUp") return open ? "move" : "open";
  if (!open) return null;
  if (key === "Escape") return "close";
  return key === "Enter" ? enterAction(list) : null;
}

function enterAction({ phase, count, active }: ComboList): ComboKeyAction {
  if (phase === "failed") return "retry";
  return phase === "ready" && active >= 0 && active < count ? "choose" : "hold";
}

/** The next active option (wraps at both ends); -1 = none. */
export function moveActive(active: number, key: string, count: number): number {
  if (count === 0) return -1;
  if (key === "ArrowDown") return active < 0 || active >= count - 1 ? 0 : active + 1;
  return active <= 0 ? count - 1 : active - 1;
}

/** Whether a list of `height` opens above its box: only when it does not fit under it and there is more room above. */
export function opensAbove(roomAbove: number, roomBelow: number, height: number): boolean {
  return roomBelow < height && roomAbove > roomBelow;
}

/** The words a search sends: trimmed, and never longer than the box accepts (a picked label may be longer). */
export function searchTerm(text: string, maxLength?: number): string {
  return text.trim().slice(0, maxLength).trim();
}

export type ComboStatus = "short" | "searching" | "none" | "results" | "failed";

/** What the list says about itself; null = nothing. */
export function comboStatus(phase: ComboPhase, count: number): ComboStatus | null {
  if (phase === "ready") return count === 0 ? "none" : "results";
  if (phase === "busy") return "searching";
  return phase === "idle" ? null : phase;
}
