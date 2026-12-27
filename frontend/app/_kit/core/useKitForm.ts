// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/useKitForm.ts
// AA-1238 (S300 UI audit P2-05 / M7) — the state of one form: values, errors, touched, submitting, unsaved.
//
//   const form = useKitForm({
//     initial: { host: view.host },
//     validate: (v) => ({ host: v.host.trim() ? undefined : t("hostNeeded") }),
//     onSubmit: async (v) => {
//       const res = await save(v);
//       return res.ok ? { ok: true, message: t("saved") } : { ok: false, errors: { host: t("hostRefused") } };
//     },
//   });
//   <SettingsSection title="Mail server" form={form}>
//     <Field label="Server" required error={form.errors.host}><Input {...form.field("host")} /></Field>
//   </SettingsSection>
//
// - A field is checked when it is left, every field on submit. A submit with an error sends nothing and moves the focus
//   to the first invalid field in page order (the controls are found by their `name`, which `field()` sets).
// - The server's refusal of a field comes back as `errors` and shows at that field until it changes; `message` is for
//   what belongs to no field. An `onSubmit` that throws or rejects is a refusal too, with the kit's own message.
// - A read-only session (core/ReadOnly.tsx) sends nothing, whatever asks for the submit.
// - After a save the sent values are the saved ones (or `values`, when the server or the page changes them: an empty
//   object of fields for a one-shot form such as an invitation). What was typed during the save stays, unsaved.
// - A new `initial` (the page refreshed) reaches the fields the person has not changed.
// - Leaving the page with unsaved changes asks first (core/useLeaveGuard.tsx). SettingsSection draws the dialog; a
//   form drawn by hand spreads `formProps` on its <form> and renders `leaveDialog` in it.

import {
  useEffect, useId, useRef, useState, type ChangeEvent, type FormEvent, type MouseEvent, type ReactNode,
} from "react";
import {
  invalidNames, isUnsaved, moveUntouched, shownErrors, type FieldErrors, type FieldName,
} from "./formState";
import { FORM_MESSAGES } from "./form.messages";
import { useReadOnly } from "./ReadOnly";
import { useT } from "./useI18n";
import { useLeaveGuard } from "./useLeaveGuard";

export type KitFormResult<V> =
  | { ok: true; values?: V; message?: ReactNode }
  | { ok: false; errors?: FieldErrors<V>; message?: ReactNode };

export interface KitFormOptions<V extends object> {
  /** The saved values. */
  initial: V;
  /** The error of each field, undefined or "" when it is right. Pure: it runs on every render. */
  validate?: (values: V) => FieldErrors<V>;
  /** Sends the values; `saved` is what they are compared with (an API that takes only the changed fields). */
  onSubmit: (values: V, saved: V) => Promise<KitFormResult<V>>;
  /** What counts as unsaved (default: any field that differs from the saved values). */
  isDirty?: (values: V, saved: V) => boolean;
}

export interface KitFormMessage { tone: "success" | "danger"; content: ReactNode }

type NamesOf<V, T> = { [K in FieldName<V>]: V[K] extends T ? K : never }[FieldName<V>];
type TextControl = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;

/** What a SettingsPage needs from a form, whatever its values. */
export interface KitFormHandle {
  /** The id of its <form> element (an id, not a ref: page code reads this object while it renders). */
  formId: string;
  dirty: boolean;
  submitting: boolean;
  message: KitFormMessage | null;
  /** Shows every field's error and returns the invalid names. */
  validateAll: () => string[];
  focusFirst: (names: string[]) => void;
  /** Validates, sends and answers whether it was saved. `focus: false` leaves the focus where it is. */
  submit: (options?: { focus?: boolean }) => Promise<boolean>;
  /** Back to the saved values. */
  discard: () => void;
  leaveDialog: ReactNode;
}

export interface KitForm<V extends object> extends KitFormHandle {
  values: V;
  /** The errors to show now, by field. */
  errors: FieldErrors<V>;
  set: <K extends FieldName<V>>(name: K, value: V[K]) => void;
  /** Checks a field as if it was left (for a control that is not a native one). */
  touch: (name: FieldName<V>) => void;
  /** The props of a text-like control (Input, Select, Textarea). */
  field: <K extends NamesOf<V, string>>(name: K) => {
    name: K; value: string; onChange: (e: ChangeEvent<TextControl>) => void; onBlur: () => void;
  };
  /** The props of a Checkbox. */
  check: <K extends NamesOf<V, boolean>>(name: K) => {
    name: K; checked: boolean; onChange: (e: ChangeEvent<HTMLInputElement>) => void; onBlur: () => void;
  };
  formProps: { id: string; noValidate: true; onSubmit: (e: FormEvent) => void; onMouseDown: (e: MouseEvent) => void };
}

/** Focus on the first control in page order whose name is in `names`, else on the form's message. */
function focusIn(formId: string, names: string[]) {
  const form = document.getElementById(formId);
  const controls = [...(form?.querySelectorAll<HTMLElement>("[name]:not([disabled])") ?? [])];
  const target = controls.find((el) => names.includes(el.getAttribute("name") ?? ""))
    ?? form?.querySelector<HTMLElement>("[data-kit-form-message]");
  target?.focus();
}

/** The values and the saved ones, kept in step with a new `initial` (state adjusted during render, no effect). */
function useFormValues<V extends object>(initial: V) {
  const [state, setState] = useState({ values: initial, saved: initial });
  const [seen, setSeen] = useState(initial);
  if (isUnsaved(initial, seen)) { // by content: a page may write `initial={{ … }}`, a new object on every render
    setSeen(initial);
    setState((s) => ({ values: moveUntouched(s.values, s.saved, initial), saved: initial }));
  }
  return [state, setState] as const;
}

export function useKitForm<V extends object>({ initial, validate, onSubmit, isDirty = isUnsaved }: KitFormOptions<V>): KitForm<V> {
  const [{ values, saved }, setState] = useFormValues(initial);
  const [touched, setTouched] = useState<ReadonlySet<string>>(new Set());
  const [refused, setRefused] = useState<FieldErrors<V>>({});
  const [message, setMessage] = useState<KitFormMessage | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [focusOn, setFocusOn] = useState<string[] | null>(null);
  const formId = useId();
  const sending = useRef(false);
  const readOnly = useReadOnly();
  const t = useT(FORM_MESSAGES);

  const own = validate?.(values) ?? {};
  const dirty = isDirty(values, saved);
  const leaveDialog = useLeaveGuard(dirty);

  // After the render that shows the errors, so a control that was disabled during the save can take the focus.
  useEffect(() => {
    if (focusOn) focusIn(formId, focusOn);
  }, [formId, focusOn]);

  const touch = (name: FieldName<V>) => setTouched((s) => (s.has(name) ? s : new Set(s).add(name)));
  const set = <K extends FieldName<V>>(name: K, value: V[K]) => {
    setState((s) => ({ ...s, values: { ...s.values, [name]: value } }));
    setRefused((r) => (r[name] ? { ...r, [name]: undefined } : r));
    setMessage(null);
  };
  const validateAll = () => {
    setTouched(new Set(Object.keys(values)));
    return invalidNames(own);
  };
  const focusFirst = (names: string[]) => setFocusOn([...names]);

  function settle(result: KitFormResult<V>, focus: boolean) {
    setMessage(result.message == null ? null : { tone: result.ok ? "success" : "danger", content: result.message });
    if (result.ok) {
      const next = result.values ?? values;
      setState((s) => ({ values: moveUntouched(s.values, values, next), saved: next }));
      setTouched(new Set());
      return;
    }
    setRefused(result.errors ?? {});
    if (focus) focusFirst(invalidNames(result.errors ?? {}));
  }

  async function submit({ focus = true }: { focus?: boolean } = {}): Promise<boolean> {
    if (readOnly || sending.current) return false;
    const invalid = validateAll();
    if (invalid.length > 0) {
      if (focus) focusFirst(invalid);
      return false;
    }
    sending.current = true;
    setSubmitting(true);
    setMessage(null);
    setRefused({});
    try {
      const result = await onSubmit(values, saved);
      settle(result, focus);
      return result.ok;
    } catch (error) {
      console.error(error);
      settle({ ok: false, message: t("failed") }, focus);
      return false;
    } finally {
      sending.current = false;
      setSubmitting(false);
    }
  }

  function discard() {
    setState((s) => ({ ...s, values: s.saved }));
    setTouched(new Set());
    setRefused({});
    setMessage(null);
  }

  return {
    values, errors: shownErrors(own, touched, refused), dirty, submitting, message, formId, leaveDialog,
    set, touch, validateAll, focusFirst, submit, discard,
    field: (name) => ({
      name, value: values[name] as string,
      onChange: (e) => set(name, e.target.value as V[typeof name]),
      onBlur: () => touch(name),
    }),
    check: (name) => ({
      name, checked: values[name] as boolean,
      onChange: (e) => set(name, e.target.checked as V[typeof name]),
      onBlur: () => touch(name),
    }),
    formProps: {
      id: formId,
      noValidate: true,
      onSubmit: (e) => {
        e.preventDefault();
        void submit();
      },
      // A press on the submit button leaves the focus in the field: else the error that shows when the field is left can
      // move the button from under the pointer, and the click is lost.
      onMouseDown: (e) => {
        if (e.target instanceof Element && e.target.closest("button[type=submit]")) e.preventDefault();
      },
    },
  };
}
