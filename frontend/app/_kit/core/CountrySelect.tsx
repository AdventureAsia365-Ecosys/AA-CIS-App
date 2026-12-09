// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/CountrySelect.tsx
// AA-1242 (S300 UI audit P2-09) — the one country picker of every app (before it: a free-text box for "2 letters" or a
// name that had to match exactly). The value is the ISO 3166-1 alpha-2 code ("VN"), the options show names in the UI
// language, sorted by name. Pure rules: core/country.ts.
//
//   <Field label="Nationality"><CountrySelect value={c} onChange={(e) => setC(e.target.value)} /></Field>
//   <CountrySelect name="country" defaultValue={saved.country} allowed={settings.destinations} />   // uncontrolled
//   <CountrySelect value={f} onChange={…} placeholder="All countries" />                               // a filter
//
// - Offers every country, or only `allowed` when the field accepts fewer (a list from the app's own settings or API,
//   never a literal array in a page).
// - A stored value that is not offered stays on screen as a last, disabled option: "Japan (not offered here)", or "VNM
//   (not a country code)" for an old free-text value. Nothing is relabelled silently.
// - The first option has the empty value: `placeholder` (default "Choose a country"), so an empty record and a filter
//   with no country both read as a sentence.
// - Every native <select> prop passes through to the kit `Select` (value, onChange, name, disabled, aria-*, size…).

import { countryChoices } from "./country";
import { COUNTRY_MESSAGES } from "./country.messages";
import { Select, type SelectProps } from "./FormControls";
import { useLang, useT } from "./useI18n";

export type CountrySelectProps = Omit<SelectProps, "options" | "children"> & {
  /** The codes this field accepts (from the app's settings or API); default: every country. */
  allowed?: readonly string[] | null;
};

export function CountrySelect({ allowed, value, defaultValue, placeholder, ...rest }: CountrySelectProps) {
  const t = useT(COUNTRY_MESSAGES);
  const lang = useLang();
  const current = typeof value === "string" ? value : typeof defaultValue === "string" ? defaultValue : null;
  const choices = countryChoices(lang, { allowed, current });
  const offered = choices.some((c) => c.selectable);
  return (
    <Select
      {...rest}
      value={value}
      defaultValue={defaultValue}
      placeholder={offered ? (placeholder ?? t("choose")) : t("noneOffered")}
      options={choices.map((c) => ({
        value: c.code,
        label: c.selectable ? c.name : c.reason === "unknown" ? t("unknownOption", c.code) : t("notOfferedOption", c.name),
        disabled: !c.selectable,
      }))}
    />
  );
}
