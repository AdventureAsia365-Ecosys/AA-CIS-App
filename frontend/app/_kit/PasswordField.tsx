"use client";
// app/_kit/PasswordField.tsx
// AA-1366 follow-up (S303, tech lead feedback on the Security page) — a labelled password field with a show / hide
// control, so a person can check what they typed. CIS-local (not kit core: core is the portable copy the other apps
// vendor byte for byte); it composes the core `Field`, `Input` and `IconButton`.
//
//   <PasswordField label={t("newPassword")} required autoComplete="new-password" value={pw} onChange={...} />
//
// - The control is one native input whose `type` switches between "password" and "text": the same element, so the
//   value, the caret and the password manager's autoComplete hint stay as they are.
// - The toggle is an icon button (eye / eye-off) inside the input's right edge: a real <button type="button">, so Tab
//   reaches it and Enter / Space press it; its accessible name says what it does next ("Show password" / "Hide
//   password", English and Vietnamese) and aria-pressed says whether the password is shown. Disabled with the input.
// - The kit Field is a <label>, and a label's text would take in the button's name too ("Current password Show
//   password"), so the input is named by `aria-label` = the field label (a plain string here for that reason).
// - While shown, spell check, auto-capitalise and auto-correct stay off (the password is not sent to a spelling
//   service, and a phone does not change what the person types).

import { useState, type ReactNode } from "react";
import { Eye, EyeOff } from "lucide-react";
import { Field, Input, type InputProps } from "./core/FormControls";
import { IconButton } from "./core/Buttons";
import { useT } from "./core/useI18n";
import { space } from "./core/tokens";
import { PASSWORD_FIELD_MESSAGES } from "./passwordField.messages";

/** What the input and the toggle show for a state: the input type, the toggle's name key and aria-pressed. */
export function passwordToggle(shown: boolean): { type: "text" | "password"; label: "show" | "hide"; pressed: boolean } {
  return shown ? { type: "text", label: "hide", pressed: true } : { type: "password", label: "show", pressed: false };
}

export type PasswordFieldProps = Omit<InputProps, "type" | "aria-label"> & {
  /** The field label; also the input's accessible name (see the header). */
  label: string;
  required?: boolean;
  hint?: ReactNode;
  error?: ReactNode;
  /** data-testid of the input; the toggle gets `<testId>-toggle`. */
  testId?: string;
};

export function PasswordField({ label, required, hint, error, testId, disabled, style, ...input }: PasswordFieldProps) {
  const t = useT(PASSWORD_FIELD_MESSAGES);
  const [shown, setShown] = useState(false);
  const view = passwordToggle(shown);
  return (
    <Field label={label} required={required} hint={hint} error={error}>
      <span data-kit-password="" style={{ position: "relative", display: "flex", minWidth: 0 }}>
        <Input
          {...input}
          type={view.type}
          aria-label={label}
          disabled={disabled}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          data-testid={testId}
          // 40 px on the right (space 8): the 28 px toggle, its 6 px inset and a small gap before the text
          style={{ flex: "1 1 auto", width: "100%", paddingRight: space(8), ...style }}
        />
        <IconButton
          variant="plain"
          size="sm"
          label={t(view.label)}
          pressed={view.pressed}
          disabled={disabled}
          testId={testId ? `${testId}-toggle` : undefined}
          onClick={() => setShown((s) => !s)}
          style={{ position: "absolute", right: 6, top: "50%", transform: "translateY(-50%)" }}
        >
          {shown ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
        </IconButton>
      </span>
    </Field>
  );
}
