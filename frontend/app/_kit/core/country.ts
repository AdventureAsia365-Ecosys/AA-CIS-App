// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/country.ts
// AA-1242 (S300 UI audit P2-09, Q12, journey J-13) — countries, one rule for every app. Before it a country was free
// text ("3 letters", a name that had to match exactly). A country is stored as its ISO 3166-1 alpha-2 code ("VN") and
// shown by name in the UI language (the browser's own Intl.DisplayNames, no name table to keep). The kit
// `CountrySelect` (core/CountrySelect.tsx) offers every country, or only the ones a field accepts (`allowed`: a list
// the app reads from its own settings or API, e.g. the destinations a module covers); a stored value it does not offer
// stays visible as a last, disabled option, never silently replaced.
// This file is the pure part: no React, no import, so unit tests load it with Node's type stripping.

/** Every officially assigned ISO 3166-1 alpha-2 code (249), in code order. A data table, not a setting: which of them a
 *  field accepts is the app's `allowed` list. */
export const COUNTRY_CODES: readonly string[] = Object.freeze(
  (
    "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ " +
    "BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ " +
    "CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ " +
    "DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR " +
    "GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU " +
    "ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ " +
    "LA LB LC LI LK LR LS LT LU LV LY " +
    "MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ " +
    "NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA " +
    "RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ " +
    "TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW"
  ).split(" "),
);

const KNOWN = new Set(COUNTRY_CODES);
const LOCALE = { en: "en-GB", vi: "vi-VN" } as const;
type Lang = keyof typeof LOCALE;

/** One alpha-2 code, upper-cased and trimmed; "" when it is not two letters. (Not a check that the code is assigned.) */
export function countryCode(value: unknown): string {
  const code = typeof value === "string" ? value.trim().toUpperCase() : "";
  return /^[A-Z]{2}$/.test(code) ? code : "";
}

/** True for an officially assigned code ("vn" too). */
export function isCountryCode(value: unknown): boolean {
  return KNOWN.has(countryCode(value));
}

const namers = new Map<string, Intl.DisplayNames | null>();

function namer(lang: Lang): Intl.DisplayNames | null {
  if (!namers.has(lang)) {
    let n: Intl.DisplayNames | null = null;
    try {
      n = new Intl.DisplayNames([LOCALE[lang] ?? "en-GB"], { type: "region", fallback: "none" });
    } catch {
      n = null;
    }
    namers.set(lang, n);
  }
  return namers.get(lang) ?? null;
}

/** The country's name in the UI language ("VN" -> "Vietnam" / "Việt Nam"); the code itself when it has no name. */
export function countryName(code: string | null | undefined, lang: Lang = "en"): string {
  const c = countryCode(code);
  if (!c) return "";
  try {
    return namer(lang)?.of(c) || c;
  } catch {
    return c;
  }
}

export interface CountryChoice {
  code: string;
  name: string;
  /** False for the stored value kept on screen although it is not offered. */
  selectable: boolean;
  /** Why a kept value is not selectable: `not_offered` (a real country this field does not take) or `unknown` (not an
   *  assigned code: an old free-text value). Absent on a selectable choice. */
  reason?: "not_offered" | "unknown";
}

/**
 * The options of a country picker, sorted by name in the UI language: every country, or only `allowed` (codes the
 * app's settings or API serve; unknown codes in it are dropped). The `current` value is kept as a last, not selectable
 * option when it is not offered, so a stored value is shown as it is and never silently replaced.
 */
export function countryChoices(
  lang: Lang = "en",
  options: { allowed?: readonly unknown[] | null; current?: string | null } = {},
): CountryChoice[] {
  const allowed = options.allowed ? new Set(options.allowed.map(countryCode).filter((c) => KNOWN.has(c))) : null;
  const offered = allowed ? COUNTRY_CODES.filter((c) => allowed.has(c)) : COUNTRY_CODES;
  const collator = new Intl.Collator(LOCALE[lang] ?? "en-GB");
  const out: CountryChoice[] = offered
    .map((code) => ({ code, name: countryName(code, lang), selectable: true }))
    .sort((a, b) => collator.compare(a.name, b.name) || a.code.localeCompare(b.code));
  const kept = keptChoice(options.current, offered, lang);
  if (kept) out.push(kept);
  return out;
}

/** The stored value as a last, not selectable choice when the picker does not offer it; null otherwise. */
function keptChoice(value: string | null | undefined, offered: readonly string[], lang: Lang): CountryChoice | null {
  const raw = typeof value === "string" ? value.trim() : "";
  const current = countryCode(raw) || raw;
  if (!current || offered.includes(current)) return null;
  if (KNOWN.has(current)) return { code: current, name: countryName(current, lang), selectable: false, reason: "not_offered" };
  return { code: current, name: current, selectable: false, reason: "unknown" };
}
