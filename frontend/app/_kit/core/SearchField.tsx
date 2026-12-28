// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/SearchField.tsx
// AA-1243 (S300 UI audit P2-10) — the kit search box: a search icon, a clear button and an optional debounced search.
//
//   <SearchField aria-label="Search suppliers" value={q} onChange={setQ} />                      // filter what is loaded
//   <SearchField aria-label="Search tours" value={q} onChange={setQ} onSearch={loadTours} />     // ask the API
//
// - value / onChange are strings. onChange fires on every key; onSearch(term) fires `debounceMs` after the last one,
//   and at once on Enter and on clear. It gets the value the page holds at that moment.
// - Escape clears when there is text and stops there, so a drawer around it stays open; an empty box lets Escape
//   through. (A kit Modal hears Escape first and closes.)
// - Every other input prop passes through to the box. A list page's filter row keeps the search of FilterBar.

import { useEffect, useRef, type ChangeEvent, type CSSProperties, type KeyboardEvent } from "react";
import { Search, X } from "lucide-react";
import { IconButton } from "./Buttons";
import { Input, type InputProps } from "./FormControls";
import { K, SPACE } from "./tokens";
import { TYPED_FIELD_MESSAGES } from "./typedFields.messages";
import { useT } from "./useI18n";

const DEBOUNCE_MS = 300;   // technical-constant: the pause after typing before a search starts, UI only

// The browser's own clear button goes: the kit one has a name and a theme colour.
const SEARCH_CSS = ".aa-kit-search::-webkit-search-cancel-button{display:none}";

export type SearchFieldProps = Omit<InputProps, "value" | "defaultValue" | "onChange" | "type"> & {
  value: string;
  onChange: (value: string) => void;
  /** Called with the term once typing pauses, on Enter and on clear. */
  onSearch?: (term: string) => void;
  debounceMs?: number;
  /** The box with its icon and button (layout in a flex row or grid). */
  wrapperStyle?: CSSProperties;
  wrapperClassName?: string;
};

/** `later()` runs the search after the pause, `now(term)` at once; an unmount drops a waiting one. */
function useSearchTimer(value: string, onSearch: ((term: string) => void) | undefined, debounceMs: number) {
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const latest = useRef({ value, onSearch });
  useEffect(() => {
    latest.current = { value, onSearch };
  }, [value, onSearch]);
  useEffect(() => () => clearTimeout(timer.current), []);
  return {
    later() {
      clearTimeout(timer.current);
      timer.current = setTimeout(() => latest.current.onSearch?.(latest.current.value), debounceMs);
    },
    now(term: string) {
      clearTimeout(timer.current);
      onSearch?.(term);
    },
  };
}

export function SearchField({
  value, onChange, onSearch, debounceMs = DEBOUNCE_MS, size = "md", className, style, wrapperStyle, wrapperClassName,
  onKeyDown, ref, ...rest
}: SearchFieldProps) {
  const t = useT(TYPED_FIELD_MESSAGES);
  const box = useRef<HTMLInputElement | null>(null);
  const search = useSearchTimer(value, onSearch, debounceMs);
  const canClear = value !== "" && !rest.disabled && !rest.readOnly;

  function setBox(el: HTMLInputElement | null) {
    box.current = el;
    if (typeof ref === "function") ref(el);
    else if (ref) ref.current = el;
  }

  function type(e: ChangeEvent<HTMLInputElement>) {
    onChange(e.target.value);
    search.later();
  }

  function clear() {
    onChange("");
    search.now("");
  }

  function onKey(e: KeyboardEvent<HTMLInputElement>) {
    onKeyDown?.(e);
    // A Vietnamese or other input method uses Enter and Escape for its own text.
    if (e.defaultPrevented || e.nativeEvent.isComposing) return;
    if (e.key === "Enter") {
      search.now(value);
    } else if (e.key === "Escape" && canClear) {
      e.preventDefault();
      e.stopPropagation();
      clear();
    }
  }

  return (
    <span
      data-kit-field="search"
      className={wrapperClassName}
      style={{ position: "relative", display: "flex", minWidth: 0, ...wrapperStyle }}
    >
      <style href="aa-kit-search" precedence="default">{SEARCH_CSS}</style>
      <Search
        size={15}
        aria-hidden="true"
        color={K.muted}
        style={{ position: "absolute", left: 12, top: "50%", transform: "translateY(-50%)", pointerEvents: "none" }}
      />
      <Input
        autoComplete="off"
        {...rest}
        ref={setBox}
        type="search"
        size={size}
        value={value}
        onChange={type}
        onKeyDown={onKey}
        className={["aa-kit-search", className].filter(Boolean).join(" ")}
        style={{ flex: "1 1 auto", width: "100%", ...style, paddingLeft: SPACE["3xl"], paddingRight: SPACE["3xl"] }}
      />
      {canClear && (
        <IconButton
          label={t("clearSearch")}
          variant="plain"
          size="sm"
          onClick={() => {
            clear();
            box.current?.focus(); // the button goes with the text
          }}
          style={{ position: "absolute", right: 4, top: "50%", transform: "translateY(-50%)" }}
        >
          <X size={14} aria-hidden="true" />
        </IconButton>
      )}
    </span>
  );
}
