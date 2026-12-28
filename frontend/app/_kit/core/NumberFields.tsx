// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/NumberFields.tsx
// AA-1243 (S300 UI audit P2-10) — the kit number fields: a text box with minus and plus buttons. Pure rules:
// core/numberFields.ts.
//
//   <Field label="Free cancellation"><NumberStepper value={d} onChange={setD} min={0} max={limits.max} unit="days" /></Field>
//   <Field label="Deposit"><PercentField value={p} onChange={setP} min={0} max={limits.maxPercent} /></Field>
//
// - value / onChange are strings ("" when empty), so a page swaps <Input> without touching its state. Every other
//   input prop (size, disabled, name, data-*, aria-*, ref…) passes through to the text box.
// - What is typed is passed up as typed. Text that is no number, has too many decimals or is out of range is marked
//   invalid and says why; it is never changed. The page checks it with parseNumberText before it saves.
// - min, max and step come from the page (its settings or API), never from here.
// - ArrowUp / ArrowDown and the buttons step by `step`, exact in decimals, inside min / max.
// - PercentField holds the percentage as typed ("12.5"), never a fraction; the page converts.
// - A text input, not type="number": the wheel never changes a value, and text that is no number stays visible.
// - The buttons come after the box in the DOM: the Field is a <label>, and a click on it goes to the first control.

import { useId, type CSSProperties, type KeyboardEvent } from "react";
import { Minus, Plus } from "lucide-react";
import { IconButton } from "./Buttons";
import { HiddenFieldNote, Input, useNameId, type InputProps } from "./FormControls";
import { parseNumberText, stepValue, type NumberLimit } from "./numberFields";
import { K, SPACE, TYPE } from "./tokens";
import { TYPED_FIELD_MESSAGES } from "./typedFields.messages";
import { useT } from "./useI18n";

export type NumberStepperProps = Omit<InputProps, "value" | "defaultValue" | "onChange" | "type" | "min" | "max" | "step"> & {
  value: string;
  onChange: (value: string) => void;
  min?: NumberLimit;
  max?: NumberLimit;
  /** What one press adds or takes away, above 0 (default 1). */
  step?: number | string;
  /** The digits accepted after the point (default 0: whole numbers). */
  decimals?: number;
  /** Shown after the box and read with it ("days"). */
  unit?: string;
  /** The row of box, unit and buttons (layout in a flex row or grid). */
  wrapperStyle?: CSSProperties;
  wrapperClassName?: string;
};

/** Why the text is not accepted, in the UI language; nothing when it is fine or empty. */
function useNumberError(value: string, min: NumberLimit, max: NumberLimit, decimals: number): string | null {
  const t = useT(TYPED_FIELD_MESSAGES);
  const read = parseNumberText(value, { min, max, decimals });
  if (!read || !("error" in read)) return null;
  switch (read.error) {
    case "belowMin": return t("belowMin", String(min));
    case "aboveMax": return t("aboveMax", String(max));
    case "tooManyDecimals": return t("tooManyDecimals", decimals);
    default: return t("notNumber");
  }
}

/** The value and its limits for role="spinbutton"; a number outside the limits is still a number. */
function spinAria(value: string, min: NumberLimit, max: NumberLimit) {
  const read = parseNumberText(value, { decimals: Infinity });
  return {
    role: "spinbutton",
    "aria-valuenow": read && "value" in read ? Number(read.value) : undefined,
    "aria-valuetext": value.trim() || undefined,
    "aria-valuemin": numberOrNone(min),
    "aria-valuemax": numberOrNone(max),
  };
}

/** The mark and the tooltip of a value that is not accepted; without one the Field around it decides. */
function noteAria(error: string | null, own: { invalid?: boolean; title?: string }) {
  return { invalid: own.invalid || !!error || undefined, title: own.title ?? error ?? undefined };
}

/** The phone keypad: with or without a decimal mark. */
function keypad(decimals: number): "decimal" | "numeric" {
  return decimals > 0 ? "decimal" : "numeric";
}

function joinIds(...ids: (string | null | undefined)[]): string | undefined {
  return ids.filter(Boolean).join(" ") || undefined;
}

/** +1 for ArrowUp, -1 for ArrowDown, 0 for every other key and for a key with a modifier. */
function arrowOf(e: KeyboardEvent): 1 | -1 | 0 {
  if (e.altKey || e.ctrlKey || e.metaKey) return 0;
  return e.key === "ArrowUp" ? 1 : e.key === "ArrowDown" ? -1 : 0;
}

/** One of the two buttons. The press keeps the focus where it is (a button that is disabled at the limit would lose it).
 *  Not a Tab stop: the arrow keys do the same from the box. */
function StepButton({ part, id, nameId, ariaLabel, small, disabled, onStep }: {
  part: "increase" | "decrease";
  id: string;
  nameId?: string;
  ariaLabel?: string;
  small: boolean;
  disabled: boolean;
  onStep: () => void;
}) {
  const t = useT(TYPED_FIELD_MESSAGES);
  const Icon = part === "increase" ? Plus : Minus;
  return (
    <IconButton
      id={id}
      label={ariaLabel ? `${t(part)}: ${ariaLabel}` : t(part)}
      aria-labelledby={nameId ? `${id} ${nameId}` : undefined}
      size={small ? "md" : "lg"}
      tabIndex={-1}
      disabled={disabled}
      onMouseDown={(e) => e.preventDefault()}
      onClick={onStep}
    >
      <Icon size={14} aria-hidden="true" />
    </IconButton>
  );
}

function numberOrNone(limit: NumberLimit): number | undefined {
  return limit == null || !Number.isFinite(Number(limit)) ? undefined : Number(limit);
}

export function NumberStepper({
  value, onChange, min, max, step = 1, decimals = 0, unit, size = "md", invalid, style, wrapperStyle, wrapperClassName,
  onKeyDown, "aria-describedby": describedBy, "aria-label": ariaLabel, "aria-labelledby": labelledBy, title, ...rest
}: NumberStepperProps) {
  const id = useId();
  const error = useNumberError(value, min, max, decimals);
  const nameId = useNameId(labelledBy, ariaLabel);
  const locked = [rest.disabled, rest.readOnly].some(Boolean);
  const up = stepValue(value, step, min, max);
  const down = stepValue(value, `-${step}`, min, max);
  const button = { nameId, ariaLabel, small: size === "sm" };

  function onArrow(e: KeyboardEvent<HTMLInputElement>) {
    onKeyDown?.(e);
    const arrow = arrowOf(e);
    if (e.defaultPrevented || locked || !arrow) return;
    e.preventDefault(); // the caret stays where it is
    const next = arrow > 0 ? up : down;
    if (next !== value) onChange(next);
  }

  return (
    <span
      data-kit-field="number"
      className={wrapperClassName}
      style={{ position: "relative", display: "flex", alignItems: "center", gap: SPACE.xs, minWidth: 0, ...wrapperStyle }}
    >
      <Input
        autoComplete="off"
        inputMode={keypad(decimals)}
        {...rest}
        type="text"
        {...spinAria(value, min, max)}
        size={size}
        value={value}
        {...noteAria(error, { invalid, title })}
        aria-label={ariaLabel}
        aria-labelledby={nameId}
        aria-describedby={joinIds(describedBy, unit && `${id}-unit`, error && `${id}-error`)}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onArrow}
        style={{ flex: "1 1 auto", width: "100%", fontVariantNumeric: "tabular-nums", ...style }}
      />
      {unit && (
        <span id={`${id}-unit`} style={{ flexShrink: 0, fontSize: TYPE.small, color: K.muted, whiteSpace: "nowrap" }}>{unit}</span>
      )}
      <StepButton {...button} part="decrease" id={`${id}-less`} disabled={locked || down === value} onStep={() => onChange(down)} />
      <StepButton {...button} part="increase" id={`${id}-more`} disabled={locked || up === value} onStep={() => onChange(up)} />
      {error && <HiddenFieldNote id={`${id}-error`}>{error}</HiddenFieldNote>}
    </span>
  );
}

export type PercentFieldProps = Omit<NumberStepperProps, "unit">;

/** A percentage as typed: "12.5" is 12.5 %, never 0.125. */
export function PercentField({ decimals = 2, ...rest }: PercentFieldProps) {
  return <NumberStepper {...rest} decimals={decimals} unit="%" />;
}
