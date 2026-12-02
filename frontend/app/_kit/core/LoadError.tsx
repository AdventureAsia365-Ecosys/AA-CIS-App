// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/LoadError.tsx
// AA-1221 (S300 UI audit P0-11 / P2-06): a card-level "could not load" with Retry. A card, panel or table section
// whose read failed renders this in place of its content, so a failed read never looks like "nothing here" or
// "all clear". The route-level states (a whole page failed) are RouteStates; this is one section of a page.
//
//   {state === "error" ? <LoadError what={t("todaysNumbers")} onRetry={reload} /> : …}
//
// `what` names the thing in the reader's words ("today's numbers") and fills the kit sentence "Could not load
// today's numbers. Check your connection and try again."; `message` replaces the whole sentence. `detail` is an
// optional muted line under the sentence (the caller's own text, e.g. the kit DataTable's `error`); the sentence
// always stays, so a raw "Failed to fetch" never stands alone. `onRetry` adds a Retry button; without it the card
// still says what failed (a server-rendered section passes an app wrapper that refreshes the route).
// `bare` drops the card frame for a section that already sits inside a card.
import type { CSSProperties } from "react";
import { AlertTriangle } from "lucide-react";
import { Button } from "./Buttons";
import { KIT_MESSAGES } from "./kit.messages";
import { K, TYPE, RADIUS, sans, SPACE } from "./tokens";
import { useT } from "./useI18n";

export type LoadErrorProps = {
  /** What could not load, in the reader's words; fills the kit sentence. */
  what?: string;
  /** The whole sentence instead of the kit one. */
  message?: string;
  /** A muted line under the sentence (never in place of it). */
  detail?: string;
  /** Adds a Retry button. */
  onRetry?: () => void;
  /** Retry is running: the button is disabled. */
  retrying?: boolean;
  /** No card frame (the section is already inside a card). */
  bare?: boolean;
  /** Sets `data-testid` on the wrapper (the default is "kit-load-error"). */
  testId?: string;
  style?: CSSProperties;
};

export function LoadError({ what, message, detail, onRetry, retrying = false, bare = false, testId, style }: LoadErrorProps) {
  const t = useT(KIT_MESSAGES);
  const text = message ?? (what ? t("loadErrorWhat", what) : t("loadErrorGeneric"));
  const frame: CSSProperties = bare
    ? {}
    : { background: K.card, border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, padding: "14px 16px" };
  return (
    <div
      role="alert"
      data-kit-load-error=""
      data-testid={testId ?? "kit-load-error"}
      style={{
        display: "flex",
        alignItems: "center",
        gap: SPACE.md,
        flexWrap: "wrap",
        fontFamily: sans,
        fontSize: TYPE.small,
        color: K.ink,
        ...frame,
        ...style,
      }}
    >
      <AlertTriangle size={16} color={K.danger} aria-hidden="true" style={{ flexShrink: 0 }} />
      <span style={{ flex: 1, minWidth: 180, lineHeight: 1.5 }}>
        {text}
        {detail && detail !== text && (
          <span data-kit-load-error-detail="" style={{ display: "block", fontSize: TYPE.caption, color: K.muted, overflowWrap: "anywhere" }}>
            {detail}
          </span>
        )}
      </span>
      {onRetry && (
        <Button size="sm" variant="secondary" onClick={onRetry} disabled={retrying} style={{ whiteSpace: "nowrap" }}>
          {t("retry")}
        </Button>
      )}
    </div>
  );
}
