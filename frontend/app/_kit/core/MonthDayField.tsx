// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/MonthDayField.tsx
// AA-1243 (S300 UI audit P2-10) — a day of the year without a year (a season start, a yearly cut-off): a month select
// and a day select limited to that month's days. Pure rules: core/numberFields.ts.
//
//   <Field label="High season starts"><MonthDayField value={start} onChange={setStart} /></Field>
//
// - value is "MM-DD" or "" (empty). 29 February can be chosen; what it means in a common year is the page's rule.
// - onChange fires only when both parts are chosen or both are cleared. With one part chosen the empty one is marked
//   invalid: until then the page still holds its old value. A month that has no such day clears the day.
// - A stored value that is not a day ("02-30") stays visible, "02-30 (not a day)", and is marked invalid.
// - disabled, size, invalid and the aria of the Field reach both selects; data-*, id and style go to the group. With a
//   `name`, a hidden input holds the page's value for a native form.
// - Month names only after hydration, like CountrySelect: the server's ICU and the browser's may differ.

import { useId, useState, type HTMLAttributes } from "react";
import { HiddenFieldNote, Select, useNameId, type ControlSize } from "./FormControls";
import { daysInMonth, monthDayText, parseMonthDay } from "./numberFields";
import { SPACE } from "./tokens";
import { TYPED_FIELD_MESSAGES } from "./typedFields.messages";
import { useHydrated } from "./useHydrated";
import { useLang, useT } from "./useI18n";

const LOCALE = { en: "en-GB", vi: "vi-VN" } as const;
const MONTHS = Array.from({ length: 12 }, (_, i) => i + 1);

/** The month's name on its own, with a capital ("March", "Tháng 3"). */
function monthName(month: number, lang: "en" | "vi"): string {
  const name = new Intl.DateTimeFormat(LOCALE[lang] ?? "en-GB", { month: "long", timeZone: "UTC" })
    .format(new Date(Date.UTC(2024, month - 1, 1)));
  return name.charAt(0).toUpperCase() + name.slice(1);
}

type Parts = { month: string; day: string };

const NO_PARTS: Parts = { month: "", day: "" };

export type MonthDayFieldProps = Omit<HTMLAttributes<HTMLSpanElement>, "onChange" | "defaultValue" | "children" | "role"> & {
  value: string;
  onChange: (value: string) => void;
  size?: ControlSize;
  invalid?: boolean;
  disabled?: boolean;
  name?: string;
};

/** What the two selects show, and how a pick becomes a value. */
function useMonthDay(value: string, onChange: (value: string) => void) {
  // One part chosen so far; null = show the page's value.
  const [draft, setDraft] = useState<Parts | null>(null);
  // A new value from outside drops the pending part (state adjusted during render, no effect).
  const [seen, setSeen] = useState(value);
  if (seen !== value) {
    setSeen(value);
    setDraft(null);
  }
  const stored = parseMonthDay(value);
  const parts = draft ?? (stored ? { month: String(stored.month), day: String(stored.day) } : NO_PARTS);

  function pick(change: Partial<Parts>) {
    const { month, day: picked } = { ...parts, ...change };
    const day = Number(picked) > daysInMonth(Number(month)) ? "" : picked;
    if (!month !== !day) {
      setDraft({ month, day });
      return;
    }
    setDraft(null);
    const text = month ? monthDayText(Number(month), Number(day)) : "";
    if (text !== value) onChange(text);
  }

  return { parts, pick, partial: draft !== null, unreadable: !draft && !stored && value !== "" };
}

/** The twelve months by name; before hydration by number. */
function MonthOptions() {
  const lang = useLang();
  const hydrated = useHydrated();
  return MONTHS.map((m) => (
    <option key={m} value={String(m)}>{hydrated ? monthName(m, lang) : String(m).padStart(2, "0")}</option>
  ));
}

export function MonthDayField({
  value, onChange, size, invalid, disabled, name, style, "aria-describedby": describedBy, "aria-invalid": ariaInvalid,
  "aria-required": ariaRequired, "aria-label": ariaLabel, "aria-labelledby": labelledBy, ...rest
}: MonthDayFieldProps) {
  const t = useT(TYPED_FIELD_MESSAGES);
  const noteId = useId();
  const nameId = useNameId(labelledBy, ariaLabel);
  const { parts, pick, partial, unreadable } = useMonthDay(value, onChange);
  const describe = [describedBy, partial && noteId].filter(Boolean).join(" ") || undefined;
  const control = {
    size, disabled, "aria-required": ariaRequired, "aria-invalid": ariaInvalid, "aria-describedby": describe,
  };
  // undefined leaves the answer to the Field around it.
  const wrong = (part: string) => invalid || unreadable || (partial && !part) || undefined;

  return (
    <span
      {...rest}
      role="group"
      data-kit-field="month-day"
      aria-label={ariaLabel}
      aria-labelledby={nameId}
      style={{ position: "relative", display: "flex", gap: SPACE.sm, minWidth: 0, ...style }}
    >
      <Select
        {...control}
        aria-label={t("month")}
        placeholder={t("month")}
        invalid={wrong(parts.month)}
        value={unreadable ? value : parts.month}
        onChange={(e) => pick({ month: e.target.value })}
        style={{ flex: "2 1 0" }}
      >
        <MonthOptions />
        {unreadable && <option value={value} disabled>{t("notADay", value)}</option>}
      </Select>
      <Select
        {...control}
        aria-label={t("day")}
        placeholder={t("day")}
        invalid={wrong(parts.day)}
        value={parts.day}
        onChange={(e) => pick({ day: e.target.value })}
        style={{ flex: "1 1 0" }}
      >
        {Array.from({ length: daysInMonth(Number(parts.month)) }, (_, i) => String(i + 1)).map((d) => (
          <option key={d} value={d}>{d}</option>
        ))}
      </Select>
      {name && <input type="hidden" name={name} value={value} disabled={disabled} />}
      {partial && <HiddenFieldNote id={noteId}>{t("choosePart")}</HiddenFieldNote>}
    </span>
  );
}
