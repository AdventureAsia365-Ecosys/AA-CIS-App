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
// - A stored value written another way ("vn", " VN ") selects its country: the select gets the option's own value (the
//   canonical code), not the raw text, which would match no option and fall back to the empty placeholder (an
//   uncontrolled form would then submit "" and wipe the stored country).
// - The first option has the empty value: `placeholder` (default "Choose a country"), so an empty record and a filter
//   with no country both read as a sentence.
// - Every native <select> prop passes through to the kit `Select` (value, onChange, name, disabled, aria-*, size…).
// - Names only after hydration: the server's ICU and the browser's do not name every country the same ("Hong Kong SAR
//   China" in Node, "Hong Kong" in Chromium), and a text mismatch makes React drop the server HTML (error 418: the
//   theme set before paint was lost with it). The server HTML and the hydrating render hold the placeholder and the
//   stored value by its code only; the names and the full list come in the next client render.

import { countryChoices, countryCode } from "./country";
import { COUNTRY_MESSAGES } from "./country.messages";
import { Select, type SelectProps } from "./FormControls";
import { useHydrated } from "./useHydrated";
import { useLang, useT } from "./useI18n";

export type CountrySelectProps = Omit<SelectProps, "options" | "children"> & {
  /** The codes this field accepts (from the app's settings or API); default: every country. */
  allowed?: readonly string[] | null;
};

export function CountrySelect({ allowed, value, defaultValue, placeholder, ...rest }: CountrySelectProps) {
  const t = useT(COUNTRY_MESSAGES);
  const lang = useLang();
  const current = typeof value === "string" ? value : typeof defaultValue === "string" ? defaultValue : null;
  const hydrated = useHydrated();
  const all = countryChoices(lang, { allowed, current });
  const offered = all.some((c) => c.selectable);
  const stored = optionValue(current ?? "");
  // Before hydration: the stored value only, named by its code (identical on the server and the client).
  const choices = hydrated ? all : all.filter((c) => c.code === stored);
  const name = (c: (typeof all)[number]) => (hydrated ? c.name : c.code);
  return (
    <Select
      {...rest}
      value={typeof value === "string" ? optionValue(value) : value}
      defaultValue={typeof defaultValue === "string" ? optionValue(defaultValue) : defaultValue}
      placeholder={offered ? (placeholder ?? t("choose")) : t("noneOffered")}
      options={choices.map((c) => ({
        value: c.code,
        label: c.selectable ? name(c) : c.reason === "unknown" ? t("unknownOption", c.code) : t("notOfferedOption", name(c)),
        disabled: !c.selectable,
      }))}
    />
  );
}

/** The option value a stored value selects: its canonical code ("vn" -> "VN"), else the trimmed text (the value of the
 *  kept "not a country code" option, built the same way in country.ts keptChoice). */
function optionValue(value: string): string {
  return countryCode(value) || value.trim();
}
