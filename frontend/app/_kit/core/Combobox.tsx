// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/Combobox.tsx
// AA-1243 (S300 UI audit P2-10) — pick one thing by typing its name: a text box with a list under it that the page's own
// search fills (ARIA 1.2 combobox). For a list that is loaded and short, use Select.
//
//   <Field label="Tour">
//     <Combobox value={tour} onChange={setTour} search={findTours} getKey={(x) => x.id} getLabel={(x) => x.name} />
//   </Field>
//
// - value is the picked option, or null. Changing the text after a pick sends null, so a page never acts on an option
//   the box no longer names.
// - search(term, signal) returns the options. It runs `debounceMs` after the last key; an older answer is dropped, and
//   `signal` tells the search to stop. A rejected search shows Retry.
// - The list opens on typing, a press in the box or an arrow key, never on focus alone. The arrows wrap, Enter picks,
//   Escape closes the list and stops there, so a Drawer around it stays open. (A kit Modal hears Escape first and closes.)
// - The list opens above the box when the room under it is too small.
// - The rules are in combobox.ts.

import {
  useEffect, useId, useImperativeHandle, useRef, useState,
  type CSSProperties, type KeyboardEvent, type ReactNode, type Ref, type RefObject,
} from "react";
import { Button } from "./Buttons";
import { HiddenFieldNote, Input, useNameId, type ControlSize } from "./FormControls";
import { COMBOBOX_MESSAGES } from "./combobox.messages";
import { comboStatus, keyAction, moveActive, opensAbove, searchTerm, type ComboPhase } from "./combobox";
import { K, RADIUS, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

const DEBOUNCE_MS = 300;   // technical-constant: the pause after typing before a search starts, UI only
const LIST_MAX_PX = 320;   // technical-constant: the list is at most this high, or half the screen

/** Test ids of the parts (each on its own element). */
export type ComboboxTestIds = { box?: string; list?: string; status?: string; option?: string };

export type ComboboxProps<T> = {
  value: T | null;
  /** The picked option, or null once the text no longer names it. */
  onChange: (value: T | null) => void;
  search: (term: string, signal: AbortSignal) => Promise<readonly T[]>;
  getKey: (option: T) => string;
  /** The text of a picked option in the box. */
  getLabel: (option: T) => string;
  /** The option in the list (phrasing content only: the Field is a <label>); the label by default. */
  renderOption?: (option: T) => ReactNode;
  /** Letters needed before a search starts (default 0: an empty box lists the first options). */
  minChars?: number;
  debounceMs?: number;
  /** The most letters the box takes and a search sends (the API's own limit). */
  maxLength?: number;
  placeholder?: string;
  disabled?: boolean;
  invalid?: boolean;
  size?: ControlSize;
  id?: string;
  "aria-label"?: string;
  "aria-labelledby"?: string;
  "aria-describedby"?: string;
  testIds?: ComboboxTestIds;
  /** The box with its list (layout: width, flex). */
  wrapperStyle?: CSSProperties;
  wrapperClassName?: string;
  ref?: Ref<HTMLInputElement>;
};

type Found<T> = { phase: ComboPhase; options: readonly T[]; active: number };
const NOTHING = { options: [], active: -1 };

/** The latest search and its answer. A new one, or an unmount, drops the one before. */
function useOptionSearch<T>(search: ComboboxProps<T>["search"], minChars: number) {
  const [found, setFound] = useState<Found<T>>({ phase: "idle", ...NOTHING });
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const request = useRef<AbortController | null>(null);
  const latest = useRef(search);
  useEffect(() => {
    latest.current = search;
  }, [search]);
  useEffect(() => () => {
    clearTimeout(timer.current);
    request.current?.abort();
  }, []);

  function stop() {
    clearTimeout(timer.current);
    request.current?.abort();
    request.current = null;
  }

  async function run(term: string) {
    const mine = new AbortController();
    request.current = mine;
    try {
      const options = await latest.current(term, mine.signal);
      if (request.current === mine) setFound({ phase: "ready", options, active: options.length ? 0 : -1 });
    } catch {
      if (request.current === mine) setFound({ phase: "failed", ...NOTHING });
    }
  }

  return {
    found,
    /** Search after `wait` ms (0: at once). The options of the older words go now, so no key can pick one of them. */
    ask(term: string, wait: number) {
      stop();
      if (term.length < minChars) {
        setFound({ phase: "short", ...NOTHING });
        return;
      }
      setFound({ phase: "busy", ...NOTHING });
      if (wait > 0) timer.current = setTimeout(() => void run(term), wait);
      else void run(term);
    },
    forget() {
      stop();
      setFound({ phase: "idle", ...NOTHING });
    },
    setActive(active: number) {
      setFound((f) => (f.active === active ? f : { ...f, active }));
    },
  };
}

/** Is there too little room for a full list under the box, and more above it? The phone's bottom bar takes room too. */
function roomIsAbove(box: HTMLElement): boolean {
  const { top, bottom } = box.getBoundingClientRect();
  const bar = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--kit-bottom-inset")) || 0;
  return opensAbove(top, window.innerHeight - bar - bottom, Math.min(LIST_MAX_PX, window.innerHeight / 2));
}

type Logic<T> = Pick<ComboboxProps<T>, "value" | "onChange" | "search" | "maxLength"> & {
  minChars: number; debounceMs: number; disabled: boolean; optionId: (i: number) => string;
  box: RefObject<HTMLInputElement | null>;
};

/** The state behind the box: what is typed, whether the list is open, and what a key or a press does. */
function useCombobox<T>({ value, onChange, search, maxLength, minChars, debounceMs, disabled, optionId, box }: Logic<T>) {
  const [draft, setDraft] = useState("");
  const [wanted, setWanted] = useState(false);
  const [above, setAbove] = useState(false);
  const { found, ask, forget, setActive } = useOptionSearch(search, minChars);
  const count = found.options.length;
  const open = wanted && !disabled && found.phase !== "idle";
  const term = value === null ? searchTerm(draft, maxLength) : "";

  function openList() {
    if (!wanted && box.current) setAbove(roomIsAbove(box.current));   // chosen once, so the list does not jump
    setWanted(true);
  }

  function type(text: string) {
    setDraft(text);
    if (value !== null) onChange(null);
    openList();
    ask(searchTerm(text, maxLength), debounceMs);
  }

  function show() {
    // A picked option keeps its box quiet when there is nothing to list without letters.
    if (value !== null && minChars > 0) return;
    if (found.phase !== "ready" && found.phase !== "busy") ask(term, 0);
    openList();
  }

  function choose(option: T) {
    forget();
    setDraft("");
    setWanted(false);
    onChange(option);
  }

  function move(key: string) {
    const next = moveActive(found.active, key, count);
    setActive(next);
    document.getElementById(optionId(next))?.scrollIntoView({ block: "nearest" });
  }

  function retry() {
    box.current?.focus();   // the Retry button goes with the message
    ask(term, 0);
  }

  function onKeyDown(e: KeyboardEvent<HTMLElement>) {
    // An input method (Vietnamese, Japanese) uses Enter, Escape and the arrows for its own text.
    if (e.nativeEvent.isComposing || (e.target !== box.current && e.key !== "Escape")) return;
    const action = keyAction(e.key, open, { phase: found.phase, count, active: found.active });
    if (!action) return;
    e.preventDefault();
    e.stopPropagation();
    const run = {
      open: show,
      move: () => move(e.key),
      choose: () => choose(found.options[found.active]),
      retry,
      hold: () => {},
      close: () => {
        box.current?.focus();
        setWanted(false);
      },
    };
    run[action]();
  }

  return {
    found, open, above, type, show, choose, retry, setActive, onKeyDown,
    text: (label: (option: T) => string) => (value === null ? draft : label(value)),
    leave: () => setWanted(false),
  };
}

export function Combobox<T>({
  value, onChange, search, getKey, getLabel, renderOption = getLabel, minChars = 0, debounceMs = DEBOUNCE_MS, maxLength,
  disabled = false, testIds = {}, wrapperStyle, wrapperClassName, ref, "aria-labelledby": labelledBy, ...input
}: ComboboxProps<T>) {
  const id = useId();
  const listId = `${id}-list`;
  const optionId = (i: number) => `${id}-option-${i}`;
  const nameId = useNameId(labelledBy, input["aria-label"]);
  const box = useRef<HTMLInputElement | null>(null);
  useImperativeHandle(ref, () => box.current as HTMLInputElement, []);
  const { found, open, above, type, show, choose, retry, setActive, onKeyDown, text, leave } = useCombobox({
    value, onChange, search, maxLength, minChars, debounceMs, disabled, optionId, box,
  });
  const count = found.options.length;

  return (
    <span
      data-kit-field="combobox"
      className={wrapperClassName}
      style={{ position: "relative", display: "block", minWidth: 0, ...wrapperStyle }}
      onKeyDown={onKeyDown}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) leave();
      }}
    >
      <Input
        {...input}
        {...listAria(open && count > 0, listId, found.active, optionId)}
        ref={box}
        type="text"
        role="combobox"
        autoComplete="off"
        spellCheck={false}
        disabled={disabled}
        maxLength={maxLength}
        aria-labelledby={nameId}
        aria-autocomplete="list"
        data-testid={testIds.box}
        value={text(getLabel)}
        onChange={(e) => type(e.target.value)}
        // A press, not a click: a press on the Field's label focuses the box and must not open the list.
        onMouseDown={show}
        // A picked name is replaced as a whole.
        onClick={(e) => value !== null && e.currentTarget.select()}
        style={{ width: "100%" }}
      />
      <ComboStatusLine id={`${id}-status`} phase={open ? found.phase : "idle"} count={count} minChars={minChars}
        testId={testIds.status} />
      {open && (
        <ComboPanel above={above}>
          {count === 0 ? <PanelNote phase={found.phase} minChars={minChars} onRetry={retry} /> : (
            <span id={listId} role="listbox" aria-label={input["aria-label"]} aria-labelledby={nameId}
              data-testid={testIds.list} style={{ display: "block" }}>
              {found.options.map((option, i) => (
                <OptionRow key={getKey(option)} id={optionId(i)} active={i === found.active} testId={testIds.option}
                  onHover={() => setActive(i)} onPick={() => choose(option)}>
                  {renderOption(option)}
                </OptionRow>
              ))}
            </span>
          )}
        </ComboPanel>
      )}
    </span>
  );
}

/** What the box says about its list. */
function listAria(shown: boolean, listId: string, active: number, optionId: (i: number) => string) {
  if (!shown) return { "aria-expanded": false };
  return { "aria-expanded": true, "aria-controls": listId, "aria-activedescendant": active >= 0 ? optionId(active) : undefined };
}

/** The box under (or above) the text box: over the page, never wider than the text box, scrolling inside itself. */
function ComboPanel({ above, children }: { above: boolean; children: ReactNode }) {
  const side: CSSProperties = above
    ? { bottom: "100%", marginBottom: SPACE["2xs"] } : { top: "100%", marginTop: SPACE["2xs"] };
  return (
    <span
      data-kit-combobox-panel=""
      // The press keeps the focus in the text box, so the list does not close under the pointer.
      onMouseDown={(e) => e.preventDefault()}
      style={{
        position: "absolute", zIndex: 50, left: 0, right: 0, ...side, display: "block",
        boxSizing: "border-box", maxHeight: `min(${LIST_MAX_PX}px, 50vh)`, overflowY: "auto", padding: SPACE.xs, background: K.card,
        border: `1px solid ${K.line2}`, borderRadius: RADIUS.md, boxShadow: K.shadowMd,
      }}
    >
      {children}
    </span>
  );
}

/** What the list says, as text. */
function useStatusText(phase: ComboPhase, count: number, minChars: number): string {
  const t = useT(COMBOBOX_MESSAGES);
  const status = comboStatus(phase, count);
  if (status === null) return "";
  if (status === "short") return t("short", minChars);
  return status === "results" ? t("results", count) : t(status);
}

/** For screen readers: always there, so a change of its text is announced. */
function ComboStatusLine({ id, phase, count, minChars, testId }: {
  id: string; phase: ComboPhase; count: number; minChars: number; testId?: string;
}) {
  const text = useStatusText(phase, count, minChars);
  return (
    <span role="status" data-testid={testId} style={{ position: "absolute" }}>
      <HiddenFieldNote id={id}>{text}</HiddenFieldNote>
    </span>
  );
}

/** The panel without options: too few letters, searching, nothing found, or a failed search with Retry. */
function PanelNote({ phase, minChars, onRetry }: { phase: ComboPhase; minChars: number; onRetry: () => void }) {
  const t = useT(COMBOBOX_MESSAGES);
  const text = useStatusText(phase, 0, minChars);
  const failed = phase === "failed";
  return (
    <span style={{
      display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm, padding: SPACE.sm, fontSize: TYPE.small,
      color: failed ? K.danger : K.muted,
    }}>
      <span aria-hidden="true">{text}</span>
      {failed && <Button size="sm" variant="secondary" onClick={onRetry}>{t("retry")}</Button>}
    </span>
  );
}

function OptionRow({ id, active, testId, onHover, onPick, children }: {
  id: string; active: boolean; testId?: string; onHover: () => void; onPick: () => void; children: ReactNode;
}) {
  return (
    <span
      id={id}
      role="option"
      aria-selected={active}
      data-testid={testId}
      // On the press: a click would come after the box has lost the focus. Only the main button picks.
      onMouseDown={(e) => e.button === 0 && onPick()}
      // Not mouseenter: scrolling with the arrows moves options under a resting pointer.
      onMouseMove={onHover}
      style={{
        display: "block", padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: RADIUS.sm, cursor: "pointer",
        fontSize: TYPE.small, color: K.ink, overflowWrap: "anywhere", background: active ? K.panel : "transparent",
        outline: active ? `1px solid ${K.borderInput}` : "none", outlineOffset: -1,
      }}
    >
      {children}
    </span>
  );
}
