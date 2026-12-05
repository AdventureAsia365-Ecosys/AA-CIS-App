// frontend/lib/passwordRules.ts
// AA-1366 follow-up (S304, tech lead while guiding the business owner through MFA) — the password rules of the
// Security page, as pure functions (no imports: testable with node --test, used by the BFF and the page).
//
// - The rules themselves are the WORKFORCE pool's, read at run time: the CIS API answers them on the Security page
//   check (POST /auth/staff-security `password_policy`, api/core/password_policy.py, DescribeUserPool once per
//   process). Nothing here knows a number: no rule, no length is written in this file or in the page.
// - `checkPassword` ticks each rule as the person types; `validatePasswordForm` gives the inline error of each field
//   when they press Save (nothing missing is sent to the server); `formErrorsOf` turns a refusal of the BFF into the
//   same inline errors (wrong current password, rules not met, too many attempts, same as the current one).
// - Character classes follow Amazon Cognito's password policy: uppercase A-Z, lowercase a-z, digits 0-9, and the
//   symbols Cognito counts (^ $ * . [ ] { } ( ) ? - " ! @ # % & / \ , > < ' : ; | _ ~ ` + = and a space that is
//   neither the first nor the last character). Cognito stays the judge: a password the checklist accepts but Cognito
//   refuses comes back as `password_rules` with the rules it named (`rulesFromCognitoMessage`).

/** The pool's password rules (camelCase view of the CIS API's `password_policy`). */
export interface PasswordPolicy {
  minLength: number;
  requireUppercase: boolean;
  requireLowercase: boolean;
  requireNumbers: boolean;
  requireSymbols: boolean;
}

export type PasswordRule = "length" | "uppercase" | "lowercase" | "number" | "symbol";
/** A rule Cognito may name on a refusal: the policy rules plus "history" (a password used before). */
export type RefusedRule = PasswordRule | "history";

/** The rules of the CIS API answer (`password_policy`, snake_case), or null when absent or malformed. */
export function parsePasswordPolicy(raw: unknown): PasswordPolicy | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const p = raw as Record<string, unknown>;
  const length = p.min_length;
  if (typeof length !== "number" || !Number.isInteger(length) || length < 1) return null;
  return {
    minLength: length,
    requireUppercase: p.require_uppercase === true,
    requireLowercase: p.require_lowercase === true,
    requireNumbers: p.require_numbers === true,
    requireSymbols: p.require_symbols === true,
  };
}

/** The same rules when they reach the page inside the status answer (already camelCase), or null. */
export function readPasswordPolicy(raw: unknown): PasswordPolicy | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const p = raw as Record<string, unknown>;
  return parsePasswordPolicy({
    min_length: p.minLength, require_uppercase: p.requireUppercase, require_lowercase: p.requireLowercase,
    require_numbers: p.requireNumbers, require_symbols: p.requireSymbols,
  });
}

/** The rules of a policy, in the order the checklist shows them (length first, then the classes it requires). */
export function policyRules(policy: PasswordPolicy): PasswordRule[] {
  const rules: PasswordRule[] = ["length"];
  if (policy.requireUppercase) rules.push("uppercase");
  if (policy.requireLowercase) rules.push("lowercase");
  if (policy.requireNumbers) rules.push("number");
  if (policy.requireSymbols) rules.push("symbol");
  return rules;
}

const SYMBOLS = new Set("^$*.[]{}()?-\"!@#%&/\\,><':;|_~`+=");

function hasSymbol(password: string): boolean {
  const chars = [...password];
  return chars.some((c, i) => SYMBOLS.has(c) || (c === " " && i > 0 && i < chars.length - 1));
}

const CLASS_TESTS: Readonly<Record<Exclude<PasswordRule, "length">, (password: string) => boolean>> = {
  uppercase: (pw) => /[A-Z]/.test(pw),
  lowercase: (pw) => /[a-z]/.test(pw),
  number: (pw) => /[0-9]/.test(pw),
  symbol: hasSymbol,
};

/** True when `password` meets `rule` of `policy` (length in characters, not UTF-16 units). */
export function ruleMet(rule: PasswordRule, password: string, policy: PasswordPolicy): boolean {
  if (rule === "length") return [...password].length >= policy.minLength;
  return CLASS_TESTS[rule](password);
}

/** Every rule of the policy with whether `password` meets it (the live checklist). */
export function checkPassword(policy: PasswordPolicy, password: string): { rule: PasswordRule; met: boolean }[] {
  return policyRules(policy).map((rule) => ({ rule, met: ruleMet(rule, password, policy) }));
}

/** The rules `password` does not meet yet. */
export function unmetRules(policy: PasswordPolicy | null, password: string): PasswordRule[] {
  return policy ? checkPassword(policy, password).filter((c) => !c.met).map((c) => c.rule) : [];
}

// Cognito's InvalidPasswordException message names the first rule it found broken ("Password did not conform with
// policy: Password not long enough", "... must have uppercase characters", "... must have symbol characters").
const MESSAGE_RULES: readonly [RegExp, PasswordRule][] = [
  [/not long enough|too short|minimum length/i, "length"],
  [/upper\s*case/i, "uppercase"],
  [/lower\s*case/i, "lowercase"],
  [/numeric|number|digit/i, "number"],
  [/symbol|special/i, "symbol"],
];

/** The rules a Cognito password refusal message names (empty when it names none we know). */
export function rulesFromCognitoMessage(message: unknown): PasswordRule[] {
  if (typeof message !== "string") return [];
  return MESSAGE_RULES.filter(([re]) => re.test(message)).map(([, rule]) => rule);
}

/**
 * The rules a refused new password broke (BFF, pure): what the pool's rules say about it, plus what Cognito's own
 * message names (it names one at a time), plus "history" for a password used before. Policy order, no duplicates.
 */
export function refusedRules(
  policy: PasswordPolicy | null, password: string, cognitoMessage?: string | null, cognitoError?: string | null,
): RefusedRule[] {
  if (cognitoError === "PasswordHistoryPolicyViolationException") return ["history"];
  const found = new Set<PasswordRule>([...unmetRules(policy, password), ...rulesFromCognitoMessage(cognitoMessage)]);
  const order: PasswordRule[] = ["length", "uppercase", "lowercase", "number", "symbol"];
  return order.filter((r) => found.has(r));
}

/** The refused rules of a BFF answer (`failedRules`), keeping only known names. */
export function readRefusedRules(raw: unknown): RefusedRule[] {
  const known: RefusedRule[] = ["length", "uppercase", "lowercase", "number", "symbol", "history"];
  return Array.isArray(raw) ? known.filter((r) => raw.includes(r)) : [];
}

// ── The form ───────────────────────────────────────────────────────────────────────────────────────────────────────
/** What an inline error says (the page maps each to its message). */
export type FieldErrorKey =
  | "currentNeeded" | "currentWrong" | "passwordUnknown"
  | "newNeeded" | "rulesMissing" | "rulesRefused" | "reused" | "sameAsCurrent"
  | "againNeeded" | "mismatch" | "rateLimited" | "fixFields";

export interface FieldError { key: FieldErrorKey; rules?: RefusedRule[] }

/** The inline errors of the password form: per field, and one for the whole form (next to the Save button). */
export interface PasswordFormErrors { current?: FieldError; next?: FieldError; again?: FieldError; form?: FieldError }

export interface PasswordFormInput {
  current: string;
  next: string;
  again: string;
  /** The change-password form needs the current password; the authenticator set-up asks for it only if there is one. */
  currentRequired: boolean;
}

function nextError(input: PasswordFormInput, policy: PasswordPolicy | null): FieldError | undefined {
  if (!input.next) return { key: "newNeeded" };
  const missing = unmetRules(policy, input.next);
  if (missing.length) return { key: "rulesMissing", rules: missing };
  if (input.current && input.current === input.next) return { key: "sameAsCurrent" };
  return undefined;
}

function againError(input: PasswordFormInput): FieldError | undefined {
  if (!input.again) return input.next ? { key: "againNeeded" } : undefined;
  return input.again === input.next ? undefined : { key: "mismatch" };
}

/** Every inline error of the form before it is sent (pure); an empty object means it may be sent. */
export function validatePasswordForm(input: PasswordFormInput, policy: PasswordPolicy | null): PasswordFormErrors {
  const out: PasswordFormErrors = {};
  if (input.currentRequired && !input.current) out.current = { key: "currentNeeded" };
  const next = nextError(input, policy);
  if (next) out.next = next;
  const again = againError(input);
  if (again) out.again = again;
  return out;
}

export function hasFormErrors(errors: PasswordFormErrors): boolean {
  return !!(errors.current || errors.next || errors.again || errors.form);
}

/** Refusal reasons of the BFF that are about a field of the form, and where they go. */
const REFUSAL_ERRORS: Readonly<Record<string, PasswordFormErrors>> = {
  current_password_wrong: { current: { key: "currentWrong" } },
  password_unknown: { current: { key: "passwordUnknown" } },
  password_same: { next: { key: "sameAsCurrent" } },
  password_needed: { next: { key: "newNeeded" } },
  rate_limited: { form: { key: "rateLimited" } },
};

/**
 * The inline errors of a refusal of the BFF (`reason`, and `failedRules` for `password_rules`), or null when the
 * refusal is not about the form (session ended, CIS did not answer, ...): the page shows those as a notice.
 */
export function formErrorsOf(reason: unknown, failedRules?: unknown): PasswordFormErrors | null {
  if (reason === "password_rules") {
    const rules = readRefusedRules(failedRules);
    if (rules.includes("history")) return { next: { key: "reused" } };
    return { next: rules.length ? { key: "rulesMissing", rules } : { key: "rulesRefused" } };
  }
  return typeof reason === "string" && Object.hasOwn(REFUSAL_ERRORS, reason) ? REFUSAL_ERRORS[reason] : null;
}
