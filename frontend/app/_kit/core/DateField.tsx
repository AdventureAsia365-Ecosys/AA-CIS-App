// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/DateField.tsx
// AA-994 S4a — the kit date field, upstreamed from AA-Booking `ui/booking/DateField.tsx` (the FilterBar date range
// needs it). A native <input type="date"> draws its text in the browser's locale ("10/28/2026" on an en-US machine);
// this field always shows the kit day format ("28 Oct 2026", core/format.ts formatDay, in the UI language) while
// keeping the native value contract, so a page swaps one for the other without touching its state:
//   value / onChange: "YYYY-MM-DD" or "" (empty)
//
// A text box (type "28/10/2026", "28 Oct 2026" or ISO; day first, never US order) plus a calendar button that opens
// the browser's own date picker through a hidden native input (showPicker), so there is no home-made calendar.
// `min` / `max` are honoured by both. What is on screen is always what the page holds:
//   - a real day outside min / max is passed up (as the native input does) and the box is marked invalid, so the
//     page's own range checks and the API see it and block the save;
//   - text that is not a day ("31/11/2026") is marked invalid while the field has focus; on blur it is dropped and
//     the box shows the page's value again;
//   - when the page's value changes from outside (Reset filters, a form reset), any pending text goes.
// The text box may shrink to its wrapper (min-width 0, a page's `style` can still set one): a flex item keeps its
// intrinsic width otherwise, so a field in a narrower wrapper drew over the controls next to it (AA-1135, the
// Platform › Delivery custom range covered its Apply button).
// The time field stays in Booking until the kit form controls (AA-994 S6a).
// AA-1242 (S300 UI audit P2-09):
//   - read-back: while the person types, a line under the box reads the day back in words in the UI language
//     ("Reads as Tue, 3 Nov 2026"), or says why the text is not a day, so "03/11" is never taken for 11 March
//     unnoticed. It is announced politely (aria-live) and tied to the box (aria-describedby); it goes on blur / Enter.
//   - the text box grows to its wrapper (flex 1 1 auto): the wrapper is a full-width flex row, and a box that kept its
//     own width left the calendar button at the far right of the row, away from the box (Booking pricing drawers). A
//     page sets the field's width on `wrapperStyle` / `wrapperClassName`; a width on `style` still applies as before.
//   - the kit control look by default, like the kit Input: without a `className` the text box takes controlStyle(size)
//     (40 px, or 36 px at size "sm"), the control states (focus, invalid, disabled) and the aria of the Field around it
//     (hint / error, required); `style` merges over it. A Tailwind app passes `className` and keeps its own look
//     (Booking `FormDateField`).

import { useId, useRef, useState, type CSSProperties } from "react";
import { CalendarDays } from "lucide-react";
import { formatDay, parseDayInput } from "./format";
import { K, SPACE, TYPE } from "./tokens";
import { CONTROL_CLASS, ControlStyle, controlStyle, useFieldAria, type ControlSize } from "./FormControls";
import { KIT_MESSAGES } from "./kit.messages";
import { useLang, useT } from "./useI18n";

// Colour lives in the stylesheet, not the inline style, so the :hover rule can win (an inline style always would).
const PICK_CSS = `.aa-kit-datefield-pick{color:${K.muted}}.aa-kit-datefield-pick:not(:disabled):hover{color:${K.accentDeep}}`;

function inRange(day: string, min?: string, max?: string): boolean {
  return (!min || day >= min) && (!max || day <= max);
}

const READ_BACK_LOCALE = { en: "en-GB", vi: "vi-VN" } as const;

/** What the read-back line says for the text being typed: the day in words, why it is not a day, or nothing (no
 *  pending text, or an empty box). Pure, for the field and its tests. */
export function dateReadBack(
  draft: string | null,
  lang: "en" | "vi" = "en",
  min?: string,
  max?: string,
): { day: string; words: string } | { error: "invalidDate" | "invalidDateRange" } | null {
  if (draft === null || draft.trim() === "") return null;
  const day = parseDayInput(draft);
  if (!day) return { error: "invalidDate" };
  if (!inRange(day, min, max)) return { error: "invalidDateRange" };
  const [y, m, d] = day.split("-").map(Number);
  const words = new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(READ_BACK_LOCALE[lang] ?? "en-GB", {
    weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
  });
  return { day, words };
}

export type DateFieldProps = {
  value: string | null | undefined;
  onChange: (value: string) => void;
  min?: string;
  max?: string;
  /** The text box (border, height, width), as for a native input. */
  style?: CSSProperties;
  /** For Tailwind apps (Booking): the text box classes; without it the box takes the kit control look. */
  className?: string;
  /** The kit control look's height (no effect with `className`): "md" 40 px (default), "sm" 36 px. */
  size?: ControlSize;
  /** The wrapper (layout in a flex row or grid). */
  wrapperStyle?: CSSProperties;
  wrapperClassName?: string;
  placeholder?: string;
  disabled?: boolean;
  id?: string;
  name?: string;
  required?: boolean;
  "aria-label"?: string;
};

/** The typed text and its rules: what the box shows, whether it is invalid, the read-back, and how a draft ends. */
function useDayDraft(value: string | null | undefined, onChange: (value: string) => void, min?: string, max?: string) {
  const lang = useLang();
  // What the person is typing; null = show the formatted value.
  const [draft, setDraft] = useState<string | null>(null);
  // A new value from outside drops the pending text (state adjusted during render, no effect).
  const [seen, setSeen] = useState(value);
  if (seen !== value) {
    setSeen(value);
    setDraft(null);
  }
  const stored = value ?? "";
  const parsed = draft === null ? stored : parseDayInput(draft);

  /** Enter keeps unreadable text in the box to fix; blur drops it. A readable day is always passed up. */
  function commit(onBlur: boolean) {
    if (draft === null) return;
    const day = parseDayInput(draft);
    if (day === null) {
      if (onBlur) setDraft(null);
      return;
    }
    setDraft(null);
    if (day !== stored) onChange(day);
  }

  return {
    draft,
    setDraft,
    commit,
    shown: draft ?? (stored ? formatDay(stored, lang) : ""),
    invalid: parsed === null || (!!parsed && !inRange(parsed, min, max)),
    readBack: dateReadBack(draft, lang, min, max),
  };
}

/** The text box style: the kit control look (unless the app styles it with a class), the page's style, room for the
 *  calendar button and the invalid border. */
function boxStyle(kitLook: boolean, size: ControlSize, style: CSSProperties | undefined, invalid: boolean): CSSProperties {
  return {
    ...(kitLook ? controlStyle(size) : null), minWidth: 0, flex: "1 1 auto", ...style, paddingRight: 34,
    ...(invalid ? { borderColor: K.danger } : null),
  };
}

export function DateField({
  value, onChange, min, max, style, className, wrapperStyle, wrapperClassName, placeholder, disabled, id, name,
  required, size = "md", "aria-label": ariaLabel,
}: DateFieldProps) {
  const t = useT(KIT_MESSAGES);
  const d = useDayDraft(value, onChange, min, max);
  const readBackId = useId();
  const field = useFieldAria({});
  const invalid = d.invalid || !!field["aria-invalid"];
  const kitLook = className === undefined;
  const describedBy = [field["aria-describedby"], d.readBack ? readBackId : ""].filter(Boolean).join(" ");

  return (
    <span
      className={wrapperClassName}
      data-kit-field="date"
      style={{ position: "relative", display: "flex", minWidth: 0, ...wrapperStyle }}
    >
      <style href="aa-kit-datefield" precedence="default">{PICK_CSS}</style>
      {kitLook && <ControlStyle />}
      <input
        id={id}
        name={name}
        required={required}
        aria-label={ariaLabel}
        type="text"
        inputMode="text"
        autoComplete="off"
        value={d.shown}
        placeholder={placeholder ?? t("datePlaceholder")}
        disabled={disabled}
        aria-invalid={invalid || undefined}
        aria-required={field["aria-required"]}
        aria-describedby={describedBy || undefined}
        title={invalid ? t(min || max ? "invalidDateRange" : "invalidDate") : undefined}
        onChange={(e) => d.setDraft(e.target.value)}
        onBlur={() => d.commit(true)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            d.commit(false);
          } else if (e.key === "Escape" && d.draft !== null) {
            d.setDraft(null);
          }
        }}
        className={kitLook ? CONTROL_CLASS : className}
        style={boxStyle(kitLook, size, style, invalid)}
      />
      <DayPicker
        value={value}
        min={min}
        max={max}
        disabled={disabled}
        ariaLabel={ariaLabel}
        onPick={(day) => {
          d.setDraft(null);
          onChange(day);
        }}
      />
      {d.readBack && <ReadBackLine id={readBackId} readBack={d.readBack} />}
    </span>
  );
}

/** The calendar button and the browser's own picker behind it (a hidden native input, opened with showPicker). */
function DayPicker({
  value, min, max, disabled, ariaLabel, onPick,
}: {
  value: string | null | undefined;
  min?: string;
  max?: string;
  disabled?: boolean;
  ariaLabel?: string;
  onPick: (day: string) => void;
}) {
  const t = useT(KIT_MESSAGES);
  const picker = useRef<HTMLInputElement>(null);

  function openPicker() {
    const el = picker.current;
    if (!el) return;
    try {
      el.showPicker();
    } catch {
      el.focus();
      el.click();
    }
  }

  return (
    <>
      <button
        type="button"
        tabIndex={-1}
        disabled={disabled}
        onClick={openPicker}
        aria-label={ariaLabel ? t("pickDateFor", ariaLabel) : t("pickDate")}
        className="aa-kit-datefield-pick"
        style={{
          position: "absolute",
          right: 4,
          top: "50%",
          transform: "translateY(-50%)",
          display: "grid",
          placeItems: "center",
          width: 28,
          height: 28,
          padding: 0,
          border: "none",
          borderRadius: 4,
          background: "transparent",
          cursor: disabled ? "not-allowed" : "pointer",
          opacity: disabled ? 0.5 : 1,
        }}
      >
        <CalendarDays size={15} />
      </button>
      {/* The browser's picker only: never visible, never focused by Tab; its locale text is never shown. */}
      <input
        ref={picker}
        type="date"
        tabIndex={-1}
        aria-hidden="true"
        value={value ?? ""}
        min={min}
        max={max}
        disabled={disabled}
        onChange={(e) => onPick(e.target.value)}
        style={{
          position: "absolute", bottom: 0, right: 0, width: 1, height: 1, opacity: 0, pointerEvents: "none",
          border: 0, padding: 0,
        }}
      />
    </>
  );
}

/** The read-back line under the box while a day is being typed: the day in words, or why the text is not a day. */
function ReadBackLine({ id, readBack }: { id: string; readBack: NonNullable<ReturnType<typeof dateReadBack>> }) {
  const t = useT(KIT_MESSAGES);
  const error = "error" in readBack ? readBack.error : null;
  return (
    <span
      id={id}
      data-testid="date-read-back"
      aria-live="polite"
      style={{
        position: "absolute", top: "100%", left: 0, zIndex: 2, marginTop: SPACE["2xs"], padding: `${SPACE["2xs"]} ${SPACE.sm}`,
        borderRadius: 4, border: `1px solid ${error ? K.dangerBorder : K.line}`, background: K.card,
        boxShadow: K.shadowSm, fontSize: TYPE.caption, whiteSpace: "nowrap", pointerEvents: "none",
        color: error ? K.danger : K.body,
      }}
    >
      {error ? t(error) : t("dateReadsAs", (readBack as { words: string }).words)}
    </span>
  );
}
