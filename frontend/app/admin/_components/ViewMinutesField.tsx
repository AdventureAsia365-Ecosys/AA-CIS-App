"use client";
// AA-1255 — the length of a "view as" session (Tenant 360 › View as partner, Roles & permissions › View as). The choices
// and the preselected one come from Platform settings (GET /admin/page-limits). Until they load the list is off and the
// form sends no length: the API then uses its default.
import { Field, Select } from "../../_kit";
import { minuteChoices, type PageLimits } from "@/lib/pageLimits";

export function ViewMinutesField({ view, value, onChange, label, option, error }: {
  view: PageLimits["view_as"] | undefined; value: number | null; onChange: (minutes: number) => void;
  label: string; option: (minutes: number) => string; error?: string;
}) {
  const shown = value ?? view?.default_minutes ?? "";
  return (
    <Field label={label} error={error}>
      <Select value={String(shown)} disabled={!view} onChange={(e) => onChange(Number(e.target.value))}
        options={minuteChoices(view).map((n) => ({ value: String(n), label: option(n) }))} />
    </Field>
  );
}
