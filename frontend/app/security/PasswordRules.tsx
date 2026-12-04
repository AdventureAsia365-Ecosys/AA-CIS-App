"use client";
// app/security/PasswordRules.tsx — AA-1366 follow-up (S304, tech lead while guiding the business owner through MFA):
// the password rules shown BEFORE the person types, ticked live, and clear inline errors on Save.
//
// - The rules are the WORKFORCE pool's own (status answer `passwordPolicy`, read by the CIS API from Cognito); this file
//   holds no rule and no number. Without them (the read failed) a fallback sentence replaces the checklist and Cognito
//   still judges the password on Save.
// - The checklist is linked to the new-password input (aria-describedby); each rule says "done" / "still needed" in
//   text for screen readers and shows a different icon, so the state is never colour only. One polite live region
//   announces what is still needed when that changes (not every key press).
// - `PasswordFields` is the current / new / again trio of both password forms of the page (change password, and the
//   password step of the authenticator set-up); the forms keep their own submit logic (SecurityPanel.tsx).
// Kit parts only (ADR 0016); page-local on purpose, like the rest of the Security page.
import { useId, useState, type CSSProperties } from "react";
import { CheckCircle2, Circle } from "lucide-react";
import { useT } from "../_kit/core/useI18n";
import { K, SPACE, TYPE } from "../_kit";
import { PasswordField } from "../_kit/PasswordField";
import {
  checkPassword, formErrorsOf, hasFormErrors, validatePasswordForm, type FieldError, type FieldErrorKey,
  type PasswordFormErrors, type PasswordPolicy, type RefusedRule,
} from "@/lib/passwordRules";
import { SECURITY_MESSAGES as M, type SecurityMessageKey } from "./messages";

const SR_ONLY: CSSProperties = {
  position: "absolute", width: 1, height: 1, padding: 0, margin: 0, overflow: "hidden",
  clip: "rect(0, 0, 0, 0)", whiteSpace: "nowrap", border: 0,
};

type Translate = ReturnType<typeof useT<typeof M.en>>;

const RULE_KEYS: Readonly<Record<Exclude<RefusedRule, "length">, SecurityMessageKey>> = {
  uppercase: "ruleUppercase",
  lowercase: "ruleLowercase",
  number: "ruleNumber",
  symbol: "ruleSymbol",
  history: "errReused",
};

/** The label of one rule ("At least N characters", "A symbol, ..."); N comes from the pool's rules. */
export function ruleLabel(t: Translate, rule: RefusedRule, policy: PasswordPolicy | null): string {
  if (rule === "length") return policy ? t("ruleLength", policy.minLength) : t("ruleLonger");
  return (t as unknown as (k: string) => string)(RULE_KEYS[rule]);
}

/** "at least N characters, a symbol, ..." for a sentence (first letter of each label lower-cased). */
export function ruleList(t: Translate, rules: RefusedRule[], policy: PasswordPolicy | null): string {
  return rules.map((r) => ruleLabel(t, r, policy)).map((s) => s.charAt(0).toLowerCase() + s.slice(1)).join(", ");
}

const ERROR_KEYS: Readonly<Record<Exclude<FieldErrorKey, "rulesMissing">, SecurityMessageKey>> = {
  currentNeeded: "errCurrentNeeded",
  currentWrong: "errCurrentPassword",
  passwordUnknown: "errPasswordUnknown",
  newNeeded: "errNewNeeded",
  rulesRefused: "errRulesRefused",
  reused: "errReused",
  sameAsCurrent: "errSameAsCurrent",
  againNeeded: "errAgainNeeded",
  mismatch: "errPasswordMismatch",
  rateLimited: "errRateLimited",
  fixFields: "errFixFields",
};

/** The message of an inline error (undefined = no error). */
export function errorText(t: Translate, error: FieldError | undefined, policy: PasswordPolicy | null): string | undefined {
  if (!error) return undefined;
  if (error.key === "rulesMissing") return t("errRulesMissing", ruleList(t, error.rules ?? [], policy));
  return (t as unknown as (k: string) => string)(ERROR_KEYS[error.key]);
}

/** The live checklist under the new-password field (or the fallback sentence when the rules are unknown). */
export function PasswordRulesChecklist({ id, policy, password }: { id: string; policy: PasswordPolicy | null; password: string }) {
  const t = useT(M);
  if (!policy) {
    return (
      <p id={id} data-testid="security-rules-unavailable" style={{ margin: 0, fontSize: TYPE.caption, color: K.muted }}>
        {t("rulesUnavailable")}
      </p>
    );
  }
  const checks = checkPassword(policy, password);
  const missing = checks.filter((c) => !c.met).map((c) => c.rule);
  return (
    <div id={id} data-testid="security-rules" style={{ position: "relative", fontSize: TYPE.caption }}>
      <p style={{ margin: `0 0 ${SPACE.xs}`, color: K.ink, fontWeight: 500 }}>{t("rulesTitle")}</p>
      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: SPACE.xs }}>
        {checks.map((c) => (
          <li key={c.rule} data-rule={c.rule} data-met={c.met ? "true" : "false"}
            style={{ display: "flex", alignItems: "center", gap: SPACE.xs, color: c.met ? K.ink : K.muted }}>
            {c.met
              ? <CheckCircle2 size={14} aria-hidden="true" color={K.success} style={{ flex: "none" }} />
              : <Circle size={14} aria-hidden="true" style={{ flex: "none" }} />}
            <span>{ruleLabel(t, c.rule, policy)}</span>
            <span style={SR_ONLY}>{`: ${c.met ? t("ruleMet") : t("ruleMissing")}`}</span>
          </li>
        ))}
      </ul>
      <span aria-live="polite" data-testid="security-rules-live" style={SR_ONLY}>
        {password ? (missing.length ? t("rulesStillNeeded", ruleList(t, missing, policy)) : t("rulesAllMet")) : ""}
      </span>
    </div>
  );
}

export interface PasswordValues { current: string; next: string; again: string }

/** Current / new (+ checklist) / again, each with its inline error. */
export function PasswordFields({ form, value, onChange, errors, policy, disabled, currentLabel, currentHint, currentRequired }: {
  /** Test id prefix: security-<form>-current / -new / -again. */
  form: "password" | "totp";
  value: PasswordValues;
  onChange: (field: keyof PasswordValues, v: string) => void;
  errors: PasswordFormErrors;
  policy: PasswordPolicy | null;
  disabled?: boolean;
  currentLabel: string;
  currentHint?: string;
  currentRequired: boolean;
}) {
  const t = useT(M);
  const rulesId = useId();
  return (
    <>
      <PasswordField label={currentLabel} hint={currentHint} required={currentRequired} testId={`security-${form}-current`}
        error={errorText(t, errors.current, policy)} autoComplete="current-password" disabled={disabled}
        value={value.current} onChange={(e) => onChange("current", e.target.value)} />
      <PasswordField label={t("newPassword")} required error={errorText(t, errors.next, policy)} testId={`security-${form}-new`}
        autoComplete="new-password" disabled={disabled} aria-describedby={rulesId}
        value={value.next} onChange={(e) => onChange("next", e.target.value)} />
      <PasswordRulesChecklist id={rulesId} policy={policy} password={value.next} />
      <PasswordField label={t("repeatPassword")} required error={errorText(t, errors.again, policy)} testId={`security-${form}-again`}
        autoComplete="new-password" disabled={disabled}
        value={value.again} onChange={(e) => onChange("again", e.target.value)} />
    </>
  );
}

/** The error next to the Save button (too many attempts, or "check the fields above"), announced as an alert. */
export function FormError({ error, policy, testId }: { error: FieldError | undefined; policy: PasswordPolicy | null; testId: string }) {
  const t = useT(M);
  const text = errorText(t, error, policy);
  if (!text) return null;
  return <p role="alert" data-testid={testId} style={{ margin: 0, fontSize: TYPE.small, color: K.danger }}>{text}</p>;
}

const EMPTY: PasswordValues = { current: "", next: "", again: "" };

/** Server errors override the live ones field by field (until that field is edited). */
function mergeErrors(live: PasswordFormErrors, server: PasswordFormErrors): PasswordFormErrors {
  const out: PasswordFormErrors = { ...live };
  for (const key of ["current", "next", "again", "form"] as const) if (server[key]) out[key] = server[key];
  return out;
}

/**
 * The state of a password form: values, inline errors and the two moments they are set. Nothing is shown while the
 * person types for the first time (the checklist guides them); after a Save every field says what is missing and
 * the message updates as they fix it. A refusal of the BFF about a field (wrong current password, rules, same as the
 * current one, too many attempts) shows next to that field until it is edited.
 */
export function usePasswordForm(policy: PasswordPolicy | null, currentRequired: boolean) {
  const [value, setValue] = useState<PasswordValues>(EMPTY);
  const [submitted, setSubmitted] = useState(false);
  const [server, setServer] = useState<PasswordFormErrors>({});
  const live = submitted ? validatePasswordForm({ ...value, currentRequired }, policy) : {};
  return {
    value,
    errors: mergeErrors(live, server),
    onChange: (field: keyof PasswordValues, v: string) => {
      setValue((prev) => ({ ...prev, [field]: v }));
      setServer((prev) => ({ ...prev, [field]: undefined, form: undefined }));
    },
    /** Save pressed: true when the form may be sent; otherwise every field shows its error. */
    check: (): boolean => {
      setSubmitted(true);
      const ok = !hasFormErrors(validatePasswordForm({ ...value, currentRequired }, policy));
      setServer(ok ? {} : { form: { key: "fixFields" } });
      return ok;
    },
    /** A refusal of the BFF: true when it was about the form (now shown inline), false for a page notice. */
    refused: (reason: unknown, failedRules?: unknown): boolean => {
      const inline = formErrorsOf(reason, failedRules);
      if (inline) setServer(inline);
      return inline !== null;
    },
    reset: () => { setValue(EMPTY); setSubmitted(false); setServer({}); },
  };
}
