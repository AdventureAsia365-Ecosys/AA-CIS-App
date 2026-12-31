// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/CommandPalette.tsx
// AA-1293 — the one command palette (Ctrl K / ⌘K) of the staff and agency apps: actions, pages and what the app's sources
// find, in one list. The app gives it its pages and sources, already without what the person may not open; actions come
// from the page through `usePaletteActions` (useShortcuts.tsx). "Keyboard shortcuts" is built in.
//
//   <ShellFrame palette={(c) => (
//     <CommandPalette open={c.paletteOpen} onClose={c.closePalette} pages={pages} sources={sources}
//       minChars={MIN} debounceMs={WAIT} onNavigate={(row) => router.push(row.href)} words={{ placeholder, label }} />
//   )} … />
//
// Combobox pattern: the focus stays in the text box, the arrows move the marked row (they wrap), Enter opens it. Rows of
// earlier words are never shown, so Enter never opens one. A row or an action closes the palette first, then acts.

import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Search } from "lucide-react";
import { keyAction, moveActive, searchTerm } from "./combobox";
import { COMBOBOX_MESSAGES } from "./combobox.messages";
import {
  activeIndex, askSource, flattenGroups, NO_ANSWERS, paletteGroups, paletteNotes, paletteStatus, searches, withAnswer,
  type PaletteAction, type PaletteAnswers, type PaletteGroup, type PaletteItem, type PaletteNote, type PaletteRow,
  type PaletteSource, type PaletteStatus,
} from "./commandPalette";
import { HiddenFieldNote } from "./FormControls";
import { KIT_MESSAGES } from "./kit.messages";
import { Modal } from "./Modal";
import { useShell } from "./ShellFrame";
import { KeyCaps } from "./ShortcutHelp";
import { K, negSpace, RADIUS, SPACE, TYPE } from "./tokens";
import { useDialogFocus } from "./useDialogFocus";
import { useT } from "./useI18n";
import { useShownActions } from "./useShortcuts";

export type { PaletteAction, PaletteAnswer, PaletteRow, PaletteSource } from "./commandPalette";

export interface PaletteTestIds {
  dialog?: string;
  input?: string;
  /** On every row; a function names it by the row. */
  row?: string | ((row: PaletteRow) => string);
  status?: string;
  /** The line of a refused or failed search. */
  refusal?: string;
  notice?: string;
}

export interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  pages: readonly PaletteRow[];
  sources: readonly PaletteSource[];
  /** From how many letters the sources are asked. Actions and pages match from the first. */
  minChars: number;
  /** How long the typing pauses before the sources are asked. */
  debounceMs: number;
  maxLength?: number;
  /** Opens a row that has an `href` (the app's router, or a full page load for `external`). */
  onNavigate: (row: PaletteRow & { href: string }) => void;
  /** `label` names the dialog, its box and its list. */
  words: { placeholder: string; label: string };
  testIds?: PaletteTestIds;
}

/** Closed it is not on the page, so every opening starts empty. */
export function CommandPalette({ open, ...props }: CommandPaletteProps) {
  return open ? <PaletteDialog {...props} /> : null;
}

/** The answers of the sources to these words, asked once the typing pauses. */
function useAnswers(term: string, { sources, minChars, debounceMs }: Pick<CommandPaletteProps, "sources" | "minChars" | "debounceMs">) {
  const [answers, setAnswers] = useState<PaletteAnswers>(NO_ANSWERS);
  const latest = useRef(sources);
  useEffect(() => {
    latest.current = sources;
  });
  const ids = sources.map((s) => s.id).join("\n");   // a new array of the same sources asks nothing again
  useEffect(() => {
    if (!ids || !searches(term, minChars)) return;
    const request = new AbortController();
    const timer = setTimeout(() => {
      for (const source of latest.current) {
        void askSource(source, term, request.signal).then((state) => {
          if (state) setAnswers((prev) => withAnswer(prev, term, source.id, state));
        });
      }
    }, debounceMs);
    return () => {
      clearTimeout(timer);
      request.abort();
    };
  }, [term, ids, minChars, debounceMs]);
  return answers;
}

/** The page's actions and the built-in one, and how to run what a row stands for. */
function useActions(onNavigate: CommandPaletteProps["onNavigate"]) {
  const t = useT(KIT_MESSAGES);
  const shell = useShell();
  const { shown, latest } = useShownActions();
  const help: PaletteAction | null = shell && {
    id: "kit.shortcuts", label: t("shortcutsTitle"), shortcut: "?", run: shell.openShortcuts,
  };
  function act({ row, action }: PaletteItem) {
    const run = action ? (latest(action.id) ?? action).run : row.run;
    if (run) run();
    else if (row.href) onNavigate({ ...row, href: row.href });
  }
  return { actions: help ? [...shown, help] : shown, act };
}

function PaletteDialog(props: Omit<CommandPaletteProps, "open">) {
  const { onClose, pages, sources, minChars, maxLength, onNavigate, words, testIds = {} } = props;
  const t = useT(KIT_MESSAGES);
  const id = useId();
  const box = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [marked, setMarked] = useState<string | null>(null);
  const term = searchTerm(text, maxLength);
  const answers = useAnswers(term, props);
  const { actions, act } = useActions(onNavigate);
  useDialogFocus(box);

  const groups = paletteGroups({
    term, actions, pages, sources, answers, words: { actions: t("paletteActions"), pages: t("palettePages") },
  });
  const items = flattenGroups(groups);
  const active = activeIndex(items, marked);
  const optionId = (i: number) => `${id}-option-${i}`;

  function choose(item: PaletteItem) {
    onClose();
    act(item);
  }

  function onKeyDown(e: KeyboardEvent) {
    if (e.nativeEvent.isComposing) return;   // the input method's own Enter and arrows
    const action = keyAction(e.key, true, { phase: "ready", count: items.length, active });
    if (!action || action === "close") return;   // Escape is the Modal's
    e.preventDefault();
    if (action === "choose") choose(items[active]);
    if (action !== "move" || items.length === 0) return;
    const next = moveActive(active, e.key, items.length);
    setMarked(items[next].key);
    document.getElementById(optionId(next))?.scrollIntoView({ block: "nearest" });
  }

  return (
    <Modal open onClose={onClose} width={600} ariaLabel={words.label} testId={testIds.dialog} initialFocus>
      <div style={{ margin: `${negSpace(4)} ${negSpace(5)}` }}>
        <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, padding: `${SPACE.md} ${SPACE.lg}`, borderBottom: `1px solid ${K.line}` }}>
          <Search size={18} aria-hidden style={{ color: K.muted2, flexShrink: 0 }} />
          <input
            ref={box}
            type="text"
            role="combobox"
            aria-label={words.label}
            aria-autocomplete="list"
            aria-expanded={items.length > 0}
            aria-controls={items.length > 0 ? `${id}-list` : undefined}
            aria-activedescendant={active >= 0 ? optionId(active) : undefined}
            autoComplete="off"
            spellCheck={false}
            value={text}
            maxLength={maxLength}
            placeholder={words.placeholder}
            onChange={(e) => {
              setText(e.target.value);
              setMarked(null);
            }}
            onKeyDown={onKeyDown}
            data-testid={testIds.input}
            // 16px: a phone zooms into a smaller box. The dialog holds this one box, so its caret is the focus mark.
            style={{ flex: 1, minWidth: 0, border: "none", outline: "none", background: "transparent", fontSize: TYPE.h3, color: K.ink, fontFamily: "inherit" }}
          />
        </div>
        {/* A fixed height: the dialog does not jump while the answers arrive. */}
        <div style={{ height: "min(400px, 55vh)", overflowY: "auto", padding: SPACE.sm }}>
          <StatusLine status={paletteStatus({ term, minChars, sources, answers, count: items.length })}
            count={items.length} minChars={minChars} testId={testIds.status} />
          <Notes notes={paletteNotes(sources, answers, term)} testIds={testIds} />
          {items.length > 0 && (
            <ResultList id={`${id}-list`} label={words.label} groups={groups} optionId={optionId} active={active}
              onMark={setMarked} onChoose={choose} testId={testIds.row} />
          )}
        </div>
        <div aria-hidden="true" style={{ display: "flex", flexWrap: "wrap", gap: SPACE.md, padding: `${SPACE.sm} ${SPACE.lg}`, borderTop: `1px solid ${K.line}`, fontSize: TYPE.caption, color: K.muted }}>
          <span>{t("paletteMove")}</span>
          <span>{t("paletteOpen")}</span>
          <span>{t("paletteClose")}</span>
        </div>
      </div>
    </Modal>
  );
}

const LINE = { padding: `${SPACE.xs} ${SPACE.sm}`, fontSize: TYPE.small, color: K.muted } as const;

/** Always on the page, so a change is read out. The number of results is only read, the list shows it. */
function StatusLine({ status, count, minChars, testId }: {
  status: PaletteStatus | null; count: number; minChars: number; testId?: string;
}) {
  const t = useT(COMBOBOX_MESSAGES);
  const id = useId();
  let content: ReactNode = null;
  if (status === "results") content = <HiddenFieldNote id={id}>{t("results", count)}</HiddenFieldNote>;
  else if (status) content = <div style={LINE}>{status === "short" ? t("short", minChars) : t(status)}</div>;
  return <div role="status" data-testid={testId} style={{ position: "relative" }}>{content}</div>;
}

function Notes({ notes, testIds }: { notes: readonly PaletteNote[]; testIds: PaletteTestIds }) {
  const t = useT(KIT_MESSAGES);
  return notes.map((n) => (
    <div key={n.key} role={n.kind === "notice" ? "note" : "alert"}
      data-testid={n.kind === "notice" ? testIds.notice : testIds.refusal}
      style={{ ...LINE, color: n.kind === "notice" ? K.muted : K.ink }}>
      {n.text ?? t("paletteFailed", n.source)}
    </div>
  ));
}

function ResultList({ id, label, groups, optionId, active, onMark, onChoose, testId }: {
  id: string; label: string; groups: readonly PaletteGroup[]; optionId: (i: number) => string; active: number;
  onMark: (key: string) => void; onChoose: (item: PaletteItem) => void; testId: PaletteTestIds["row"];
}) {
  const starts = groups.map((_, g) => groups.slice(0, g).reduce((n, x) => n + x.items.length, 0));
  return (
    <div id={id} role="listbox" aria-label={label}
      // The press keeps the focus in the box, so closing gives it back to the opener.
      onMouseDown={(e) => e.preventDefault()}>
      {groups.map((group, g) => (
        <div key={group.id} role="group" aria-label={group.title} style={{ marginBottom: SPACE.xs }}>
          <div aria-hidden="true" style={{ ...LINE, fontSize: TYPE.caption, fontWeight: 600 }}>{group.title}</div>
          {group.items.map((item, i) => (
            <ResultRow key={item.key} id={optionId(starts[g] + i)} item={item} active={starts[g] + i === active}
              onMark={() => onMark(item.key)} onChoose={() => onChoose(item)}
              testId={typeof testId === "function" ? testId(item.row) : testId} />
          ))}
        </div>
      ))}
    </div>
  );
}

const CUT = { display: "block", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } as const;

function ResultRow({ id, item, active, onMark, onChoose, testId }: {
  id: string; item: PaletteItem; active: boolean; onMark: () => void; onChoose: () => void; testId?: string;
}) {
  const { row, action } = item;
  return (
    <div
      id={id}
      role="option"
      aria-selected={active}
      data-testid={testId}
      onClick={onChoose}
      // Not mouseenter: scrolling with the arrows moves rows under a resting pointer.
      onMouseMove={() => !active && onMark()}
      style={{
        display: "flex", alignItems: "center", gap: SPACE.sm, minHeight: 40, boxSizing: "border-box",
        padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: RADIUS.sm, cursor: "pointer",
        background: active ? K.panel : "transparent", outline: active ? `1px solid ${K.borderInput}` : "none", outlineOffset: -1,
      }}
    >
      {row.icon && <span aria-hidden="true" style={{ display: "flex", flexShrink: 0, color: K.muted }}>{row.icon}</span>}
      <span style={{ flex: 1, minWidth: 0 }}>
        <span style={{ ...CUT, color: K.ink }}>{row.label}</span>
        {row.sub && <span style={{ ...CUT, fontSize: TYPE.caption, color: K.muted }}>{row.sub}</span>}
      </span>
      {action?.shortcut && <span aria-hidden="true"><KeyCaps keys={action.shortcut} /></span>}
    </div>
  );
}
