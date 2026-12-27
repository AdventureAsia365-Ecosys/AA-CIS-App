// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/SettingsPage.tsx
// AA-1238 (S300 UI audit P2-05 / M7) — the frame of a settings page and its sections.
//
// SettingsPage: one column at the kit's narrow width (tokens of PageFrame, 880px) with a sticky footer that holds the
// page's only Save (and Discard). The footer shows while a section's form has unsaved changes and takes its own room in
// the page, so it never lies over the last field; a focused control under it is scrolled clear.
// SettingsSection: a kit Section; with `form` (core/useKitForm.ts) its fields belong to the page's Save, and it shows the
// form's result. An action that is not a save (send an invitation, connect, test, remove) keeps its own button in a
// section without `form`.
//
// One Save, several sections: every changed form is checked first and nothing is sent while one has an error; then each
// is sent on its own, top to bottom, so each section says what became of its own call. Enter in a field saves the page.
//
// An app with a bar fixed to the bottom of the phone screen sets `--kit-bottom-inset` to its height (globals.css).

import {
  createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState,
  type CSSProperties, type FormEvent, type KeyboardEvent, type MouseEvent, type ReactNode, type RefObject,
} from "react";
import { Button } from "./Buttons";
import { FORM_MESSAGES } from "./form.messages";
import { FRAME_MAX } from "./PageFrame";
import { PageHeader } from "./primitives";
import { useReadOnly } from "./ReadOnly";
import { Section } from "./Section";
import { K, RADIUS, SPACE, TYPE, sans } from "./tokens";
import { useT } from "./useI18n";
import type { KitFormHandle, KitFormMessage } from "./useKitForm";

type FormStatus = { dirty: boolean; submitting: boolean; refused: boolean };
type PageForms = {
  /** The latest handle of a section's form (null when it is gone). */
  hold: (id: string, form: KitFormHandle | null) => void;
  report: (id: string, status: FormStatus | null) => void;
  save: () => void;
};
const PageFormsContext = createContext<PageForms | null>(null);

const FOOT_ROOM = "--kit-settings-foot";
const PAGE_CSS =
  `[data-kit-settings] :is(input,select,textarea,button,a,[data-kit-form-message]){scroll-margin-bottom:calc(var(${FOOT_ROOM},0px) + ${SPACE.xl})}`;
const SR_ONLY: CSSProperties = {
  position: "absolute", width: 1, height: 1, margin: -1, padding: 0, overflow: "hidden", clip: "rect(0 0 0 0)", whiteSpace: "nowrap", border: 0,
};

/** A press on a button leaves the focus in the field. Else the field is left before the click: its error appears, the page
 *  grows, the button moves from under the pointer and the click is lost. */
const keepFocus = (e: MouseEvent) => e.preventDefault();

/** The forms in page order. */
function inOrder(forms: Iterable<KitFormHandle>): KitFormHandle[] {
  return [...forms].sort((a, b) => {
    const [x, y] = [document.getElementById(a.formId), document.getElementById(b.formId)];
    return x && y && x.compareDocumentPosition(y) & Node.DOCUMENT_POSITION_PRECEDING ? 1 : -1;
  });
}

/** Checks every changed form, then sends them one by one; the focus goes to the first thing to correct. */
async function saveForms(forms: KitFormHandle[]): Promise<boolean> {
  const checked = forms.map((form) => ({ form, invalid: form.validateAll() }));
  const wrong = checked.find((c) => c.invalid.length > 0);
  if (wrong) {
    wrong.form.focusFirst(wrong.invalid);
    return false;
  }
  let ok = true;
  for (const form of forms) ok = (await form.submit({ focus: ok })) && ok;
  return ok;
}

/** `readOnly`: nothing is sent, also not by Enter in a field. */
function usePageForms(readOnly: boolean) {
  const handles = useRef(new Map<string, KitFormHandle>());
  const saving = useRef(false);
  const landing = useRef("");
  const [status, setStatus] = useState<Record<string, FormStatus>>({});
  const hold = useCallback((id: string, form: KitFormHandle | null) => {
    if (form) handles.current.set(id, form);
    else handles.current.delete(id);
  }, []);
  const report = useCallback((id: string, next: FormStatus | null) => {
    setStatus((all) => {
      const rest = { ...all };
      delete rest[id];
      return next ? { ...rest, [id]: next } : rest;
    });
  }, []);
  const changed = useCallback(() => inOrder(handles.current.values()).filter((f) => f.dirty), []);
  const save = useCallback(() => {
    if (readOnly || saving.current) return;
    saving.current = true;
    const forms = changed();
    landing.current = forms[0]?.formId ?? "";
    void saveForms(forms).finally(() => {
      saving.current = false;
    });
  }, [changed, readOnly]);
  const discard = useCallback(() => {
    const forms = changed();
    landing.current = forms[0]?.formId ?? "";
    forms.forEach((f) => f.discard());
  }, [changed]);
  const context = useMemo<PageForms>(() => ({ hold, report, save }), [hold, report, save]);
  return { context, discard, landing, status: Object.values(status) };
}

/** The height the stuck footer takes from the bottom of what scrolls it: its own, its `bottom`, and the bottom padding of
 *  the scrolling frame (a sticky element stops above that padding; the page frames have one). */
function footerRoom(foot: HTMLElement): number {
  let frame = foot.parentElement;
  while (frame && frame !== document.body && !/auto|scroll|hidden/.test(getComputedStyle(frame).overflowY)) frame = frame.parentElement;
  const padding = frame && frame !== document.body ? getComputedStyle(frame).paddingBottom : "0";
  return foot.offsetHeight + (parseFloat(getComputedStyle(foot).bottom) || 0) + (parseFloat(padding) || 0);
}

/** Keeps what has the focus (a control, or a form's message) clear of the footer: when the footer appears or changes its
 *  size (a longer text wraps), and when the focus moves. */
function useClearOfFooter(shown: boolean, landing: RefObject<string>) {
  const page = useRef<HTMLDivElement>(null);
  const footer = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const root = page.current;
    const foot = footer.current;
    if (!shown || !root || !foot) return;
    const clear = () => {
      root.style.setProperty(FOOT_ROOM, `${footerRoom(foot)}px`);
      const el = document.activeElement;
      if (!(el instanceof HTMLElement) || !root.contains(el) || foot.contains(el)) return;
      if (el === root || el instanceof HTMLFormElement) return; // focused as a place, not as a thing to read
      const { top, bottom } = el.getBoundingClientRect();
      const edge = foot.getBoundingClientRect().top;
      if (bottom > edge && top < window.innerHeight) el.scrollIntoView({ block: "nearest" });
    };
    clear();
    const grown = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(clear);
    grown?.observe(foot);
    root.addEventListener("focusin", clear);
    window.addEventListener("resize", clear);
    return () => {
      grown?.disconnect();
      root.style.removeProperty(FOOT_ROOM);
      root.removeEventListener("focusin", clear);
      window.removeEventListener("resize", clear);
    };
  }, [shown]);
  // The footer goes away with the button that was pressed: the focus moves to the section it saved, else to the page.
  const wasShown = useRef(false);
  useEffect(() => {
    if (wasShown.current && !shown && document.activeElement === document.body) {
      (document.getElementById(landing.current) ?? page.current)?.focus({ preventScroll: true });
    }
    wasShown.current = shown;
  }, [shown, landing]);
  return { page, footer };
}

function footerText(status: FormStatus[]): "saving" | "notSaved" | "unsaved" | null {
  if (status.some((s) => s.submitting)) return "saving";
  if (!status.some((s) => s.dirty)) return null;
  return status.some((s) => s.dirty && s.refused) ? "notSaved" : "unsaved";
}

export type SettingsPageProps = {
  /** Draws the kit PageHeader; leave both out when the page's frame draws it, or pass `header`. */
  title?: ReactNode;
  description?: ReactNode;
  /** The app's own heading, in place of the kit PageHeader. */
  header?: ReactNode;
  children?: ReactNode;
  testId?: string;
  style?: CSSProperties;
};

export function SettingsPage({ title, description, header, children, testId, style }: SettingsPageProps) {
  const t = useT(FORM_MESSAGES);
  const readOnly = useReadOnly();
  const { context, discard, landing, status } = usePageForms(readOnly);
  const text = footerText(status);
  const shown = text !== null && !readOnly;
  const { page, footer } = useClearOfFooter(shown, landing);
  const busy = text === "saving";
  return (
    <PageFormsContext.Provider value={context}>
      <style href="aa-kit-settings-page" precedence="default">{PAGE_CSS}</style>
      <div ref={page} tabIndex={-1} data-kit-settings="" data-testid={testId}
        style={{
          position: "relative", display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.md, minWidth: 0,
          width: "100%", maxWidth: FRAME_MAX.narrow, fontFamily: sans, outline: "none", ...style,
        }}>
        {header ?? (title != null && <PageHeader title={title} description={description} />)}
        {children}
        <span role="status" style={SR_ONLY}>{text ? t(text) : ""}</span>
        {shown && (
          <div ref={footer} role="group" aria-label={t("saveBar")} data-kit-settings-footer="" data-testid="kit-settings-footer"
            onMouseDown={keepFocus}
            style={{
              position: "sticky", bottom: "var(--kit-bottom-inset, 0px)", zIndex: 5, display: "flex", flexWrap: "wrap",
              alignItems: "center", justifyContent: "space-between", gap: SPACE.sm, padding: `${SPACE.md} ${SPACE.lg}`,
              background: K.card, border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, boxShadow: K.elev2,
            }}>
            <span aria-hidden="true" style={{ fontSize: TYPE.small, color: text === "notSaved" ? K.danger : K.body, minWidth: 0 }}>
              {t(text)}
            </span>
            <span style={{ display: "flex", gap: SPACE.sm, marginLeft: "auto" }}>
              <Button size="sm" variant="ghost" disabled={busy} onClick={discard} testId="kit-settings-discard">{t("discard")}</Button>
              <Button size="sm" variant="primary" disabled={busy} onClick={context.save} testId="kit-settings-save">
                {t(busy ? "saving" : "save")}
              </Button>
            </span>
          </div>
        )}
      </div>
    </PageFormsContext.Provider>
  );
}

function FormResult({ message }: { message: KitFormMessage | null }) {
  if (!message) return null;
  const danger = message.tone === "danger";
  return (
    <p data-kit-form-message="" tabIndex={-1} role={danger ? "alert" : "status"}
      style={{ margin: 0, fontSize: TYPE.small, color: danger ? K.danger : K.success, overflowWrap: "anywhere", outline: "none" }}>
      {message.content}
    </p>
  );
}

/** Enter in a one-line field, which submits a native form with a submit button (the page's Save is outside this one). */
function entersSave(e: KeyboardEvent): boolean {
  return e.key === "Enter" && !e.nativeEvent.isComposing && !e.defaultPrevented
    && e.target instanceof HTMLInputElement && !["button", "submit", "reset", "file"].includes(e.target.type);
}

function SectionForm({ form, label, children }: { form: KitFormHandle; label: string; children: ReactNode }) {
  const page = useContext(PageFormsContext);
  if (!page) throw new Error("SettingsSection with a form needs a SettingsPage around it (it holds the Save)");
  const id = useId();
  const { hold, report, save } = page;
  const { dirty, submitting } = form;
  const refused = form.message?.tone === "danger";
  useEffect(() => hold(id, form)); // every render: the Save calls the newest submit
  useEffect(() => report(id, { dirty, submitting, refused }), [report, id, dirty, submitting, refused]);
  useEffect(() => () => {
    hold(id, null);
    report(id, null);
  }, [hold, report, id]);
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    save();
  };
  const onKeyDown = (e: KeyboardEvent) => {
    if (!entersSave(e)) return;
    e.preventDefault();
    save();
  };
  return (
    <form id={form.formId} noValidate tabIndex={-1} aria-label={label} onSubmit={onSubmit} onKeyDown={onKeyDown}
      style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.lg, outline: "none" }}>
      {children}
      <FormResult message={form.message} />
      {form.leaveDialog}
    </form>
  );
}

export type SettingsSectionProps = {
  title: string;
  description?: ReactNode;
  /** Buttons at the right of the title that are not a save. */
  actions?: ReactNode;
  /** The section's form: the page's Save sends it. */
  form?: KitFormHandle;
  children?: ReactNode;
  testId?: string;
};

export function SettingsSection({ title, description, actions, form, children, testId }: SettingsSectionProps) {
  return (
    <Section title={title} description={description} actions={actions} testId={testId}>
      {form ? <SectionForm form={form} label={title}>{children}</SectionForm> : children}
    </Section>
  );
}
